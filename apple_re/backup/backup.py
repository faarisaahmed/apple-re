"""Read iPhone and iPad backups made by Finder, iTunes, libimobiledevice or pymobiledevice3."""
import atexit
import fnmatch
import hashlib
import os
import plistlib
import re
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from ..common.output import safe_name
from ..common.util import Blocked, open_db
from .keybag import Keybag

MAC_FOLDER = Path("~/Library/Application Support/MobileSync/Backup").expanduser()
FILE = 1


@dataclass
class Entry:
    file_id: str
    domain: str
    path: str
    size: int
    modified: datetime
    key: bytes


def discover(root=None):
    """Backup folders inside root, or root itself."""
    root = Path(root).expanduser() if root else MAC_FOLDER
    try:
        if (root / "Manifest.plist").exists():
            return [root]
        if root.exists():
            os.listdir(root)                                 # glob hides permission errors
        return sorted(p.parent for p in root.glob("*/Manifest.plist"))
    except PermissionError:
        raise Blocked("macOS is blocking access to your backups. Give your terminal Full Disk Access "
                      "(System Settings > Privacy & Security), or copy the backup elsewhere in Finder.")


def _sweep():
    """Remove working copies left by a run that was killed outright."""
    if not hasattr(os, "getuid"):                            # Windows, where os.kill(pid, 0) would end the process
        return
    for folder in Path(tempfile.gettempdir()).glob("apple-re-*-*"):
        pid = folder.name.split("-")[2]
        try:
            if folder.is_symlink() or folder.stat().st_uid != os.getuid() or not pid.isdigit():
                continue
            os.kill(int(pid), 0)
        except ProcessLookupError:
            shutil.rmtree(folder, ignore_errors=True)
        except (OSError, OverflowError):
            continue


class Backup:
    def __init__(self, path, password=None):
        self.path = Path(path).expanduser()
        try:
            self.manifest = plistlib.loads((self.path / "Manifest.plist").read_bytes())
        except FileNotFoundError:
            raise FileNotFoundError(f"{self.path} is not an iPhone backup (no Manifest.plist)")
        except PermissionError:
            raise Blocked(f"macOS is blocking access to {self.path}")
        except OSError:
            raise
        except Exception as e:                               # broken XML raises expat's own error
            raise ValueError(f"damaged Manifest.plist: {e}")
        lock = self.manifest.get("Lockdown", {})
        self.device, self.model, self.ios = (lock.get(k, "unknown") for k in
                                             ("DeviceName", "ProductType", "ProductVersion"))
        self.date = self.manifest.get("Date")
        self.encrypted = bool(self.manifest.get("IsEncrypted"))
        self._password, self._db, self._bag = password, None, None
        self._tmp = None

    @property
    def tmp(self):
        """Private folder for decrypted working copies, removed on exit."""
        if self._tmp is None:
            _sweep()
            self._tmp = tempfile.TemporaryDirectory(prefix=f"apple-re-{os.getpid()}-")
            atexit.register(self._tmp.cleanup)
        return Path(self._tmp.name)

    @property
    def db(self):
        if self._db is None:
            source = self.path / "Manifest.db"
            if not source.exists():
                raise ValueError("no Manifest.db: backups from iOS 9 and older are not supported")
            if self.encrypted:
                password = self._password() if callable(self._password) else self._password
                if not password:
                    raise ValueError("this backup is encrypted; a password is needed")
                self._bag = Keybag(self.manifest["BackupKeyBag"])
                self._bag.unlock(password)
                plain = self.tmp / "Manifest.db"
                self._decrypt(source, plain, self._bag.unwrap(self.manifest["ManifestKey"]))
                self._db = open_db(plain, private_copy=True)
            else:
                self._db = open_db(source)
            try:
                self._db.execute("select fileID, domain, relativePath, flags, file from Files limit 1").fetchone()
            except sqlite3.DatabaseError as e:
                raise ValueError(f"cannot read the backup's file list: {e}")
        return self._db

    def _entry(self, row):
        """The `file` column is an NSKeyedArchiver plist describing one file."""
        size, when, key = None, None, None
        try:
            objects = plistlib.loads(row["file"])["$objects"]
            info = objects[1]
            size = info["Size"]
        except Exception:                                    # plistlib raises many kinds; save() reports it
            return Entry(row["fileID"], row["domain"], row["relativePath"], size, when, key)
        try:
            when = datetime.fromtimestamp(info["LastModified"], timezone.utc)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            pass
        try:
            blob = objects[info["EncryptionKey"].data]
            key = blob["NS.data"] if isinstance(blob, dict) else blob
        except (KeyError, IndexError, TypeError, AttributeError):
            pass
        return Entry(row["fileID"], row["domain"], row["relativePath"], size, when, key)

    def files(self, domain="*", path="*"):
        """Files whose domain and path match shell-style patterns."""
        for row in self.db.execute("select * from Files where flags = ? order by domain, relativePath", (FILE,)):
            if fnmatch.fnmatchcase(row["domain"], domain) and fnmatch.fnmatchcase(row["relativePath"], path):
                yield self._entry(row)

    def find(self, domain, path):
        # The id is derived from the name, which makes this a primary key lookup instead of a scan.
        file_id = hashlib.sha1(f"{domain}-{path}".encode("utf-8", "replace")).hexdigest()
        row = self.db.execute("select * from Files where fileID = ? and flags = ?", (file_id, FILE)).fetchone()
        return self._entry(row) if row and (row["domain"], row["relativePath"]) == (domain, path) else None

    def _decrypt(self, src, dst, key, size=None):
        cipher = Cipher(algorithms.AES(key), modes.CBC(bytes(16))).decryptor()
        with open(src, "rb") as i, open(dst, "wb", opener=lambda p, f: os.open(p, f, 0o600)) as o:
            left = os.path.getsize(src) & ~15
            while left:
                chunk = i.read(min(1 << 20, left))
                if not chunk:
                    raise ValueError(f"{src} ended early")
                left -= len(chunk)
                o.write(cipher.update(chunk))
            if size is not None:
                if o.tell() < size:
                    raise ValueError(f"{src} is shorter than the backup says")
                o.truncate(size)                             # drops the block padding

    def save(self, entry, dst):
        """Write one file, decrypted, to dst."""
        if not re.fullmatch(r"[0-9a-f]{40}", entry.file_id):
            raise ValueError("bad file id in backup")
        src, dst = self.path / entry.file_id[:2] / entry.file_id, Path(dst)
        if not src.exists():
            raise FileNotFoundError(f"backup is missing the data for {entry.domain}/{entry.path}")
        if self.encrypted and not entry.key and entry.size != 0:
            raise ValueError(f"no usable key for {entry.domain}/{entry.path}")
        dst.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        part = dst.with_name(dst.name + ".part")
        try:
            if self.encrypted and entry.key:
                self._decrypt(src, part, self._bag.unwrap(entry.key), entry.size)
            else:
                with open(src, "rb") as i, open(part, "wb", opener=lambda p, f: os.open(p, f, 0o600)) as o:
                    while chunk := i.read(1 << 20):
                        o.write(chunk)
            os.replace(part, dst)
        finally:
            if part.exists():
                part.unlink()
        if entry.modified:
            os.utime(dst, (entry.modified.timestamp(),) * 2)
        return dst

    def working_copy(self, domain, path):
        """Decrypted private copy of a database (with its log files), or None."""
        entry = self.find(domain, path)
        if entry is None:
            return None
        dst = self.tmp / safe_name(domain) / entry.file_id / safe_name(os.path.basename(path))
        if not dst.exists():
            for suffix in ("-wal", "-shm"):
                extra = self.find(domain, path + suffix)
                if extra:
                    self.save(extra, str(dst) + suffix)
            self.save(entry, dst)
        return dst

"""Where a service's data comes from: this Mac, or an iPhone backup on any computer."""
import getpass
import glob
import os
import posixpath
import shutil
import sys
from pathlib import Path

from .backup.backup import Backup, discover
from .common.util import Blocked, open_db

GROUPS = "~/Library/Group Containers/"
# service: (path on this Mac, [(domain, path) in a backup, newest location first])
LOCATIONS = {
    "messages": ("~/Library/Messages/chat.db", [("HomeDomain", "Library/SMS/sms.db")]),
    "notes": (GROUPS + "group.com.apple.notes/NoteStore.sqlite",
              [("AppDomainGroup-group.com.apple.notes", "NoteStore.sqlite")]),
    "contacts": ("~/Library/Application Support/AddressBook/{Sources/*/,}AddressBook-v22.abcddb",
                 [("HomeDomain", "Library/AddressBook/AddressBook.sqlitedb")]),
    "calls": ("~/Library/Application Support/CallHistoryDB/CallHistory.storedata",
              [("HomeDomain", "Library/CallHistoryDB/CallHistory.storedata")]),
    "reminders": (GROUPS + "group.com.apple.reminders/Container_v1/Stores/Data-*.sqlite",
                  [("AppDomainGroup-group.com.apple.reminders", "Container_v1/Stores/Data-*.sqlite")]),
    "safari-history": ("~/Library/Safari/History.db",
                       [("AppDomain-com.apple.mobilesafari", "Library/Safari/History.db"),
                        ("HomeDomain", "Library/Safari/History.db")]),
    "safari-bookmarks": ("~/Library/Safari/Bookmarks.plist", [("HomeDomain", "Library/Safari/Bookmarks.db")]),
    "voice-memos": (GROUPS + "group.com.apple.VoiceMemos.shared/Recordings/CloudRecordings.db",
                    [("AppDomainGroup-group.com.apple.VoiceMemos.shared", "Recordings/CloudRecordings.db"),
                     ("MediaDomain", "Media/Recordings/CloudRecordings.db")]),
    "photos": ("~/Pictures/*.photoslibrary/database/Photos.sqlite",
               [("CameraRollDomain", "Media/PhotoData/Photos.sqlite")]),
}


class LocalFile:
    """A file that can be copied somewhere. BackupFile is the same thing inside a backup."""

    def __init__(self, path):
        self.path = Path(path)
        self.name, self.suffix = self.path.name, self.path.suffix
        info = self.path.stat()
        self.size, self.modified = info.st_size, info.st_mtime

    def save(self, target):
        part = target.with_name(target.name + ".part")
        try:
            shutil.copyfile(self.path, part)
            os.chmod(part, 0o600)
            os.replace(part, target)
        finally:
            if part.exists():
                part.unlink()


class BackupFile:
    def __init__(self, backup, entry):
        self.backup, self.entry = backup, entry
        self.name = posixpath.basename(entry.path)
        self.suffix = posixpath.splitext(self.name)[1]
        self.size, self.modified = entry.size, entry.modified.timestamp() if entry.modified else 0

    def save(self, target):
        self.backup.save(self.entry, target)         # decrypts straight to the destination


class MacSource:
    is_backup = False
    name = "this Mac"

    def paths(self, service):
        pattern = os.path.expanduser(LOCATIONS[service][0])
        both = [pattern.replace("{Sources/*/,}", x) for x in ("Sources/*/", "")] if "{" in pattern else [pattern]
        found = sorted(f for p in both for f in glob.glob(p))
        if not found:
            parent = os.path.dirname(both[-1].split("*")[0].rstrip("/"))
            try:
                os.listdir(parent)
            except PermissionError:
                raise Blocked(f"macOS is blocking access to your {service}. Give your terminal Full Disk Access "
                              "(System Settings > Privacy & Security), or use --backup DIR.")
            except FileNotFoundError:
                pass
            raise FileNotFoundError(f"no {service} data on this computer; use --backup DIR to read an iPhone backup")
        return found

    def dbs(self, service):
        return [open_db(p) for p in self.paths(service)]

    def beside(self, service, relative, index=0):
        """A file stored near a service's database (the index-th one, if there are several), or None."""
        base = Path(self.paths(service)[index]).parent
        root = (base.parent if service == "photos" else base).resolve()     # Photos keeps originals beside its database folder
        path = (base / relative).resolve()
        return LocalFile(path) if path.is_file() and root in path.parents else None

    def attachment(self, filename):
        """A Messages attachment from its stored ~/Library/... path, or None."""
        root = Path("~/Library/Messages").expanduser().resolve()
        path = Path(os.path.expanduser(filename)).resolve()
        return LocalFile(path) if path.is_file() and root in path.parents else None


class BackupSource:
    is_backup = True

    def __init__(self, backup):
        self.backup, self.name = backup, f"backup of {backup.device}"
        self._base = {}

    def paths(self, service):
        for domain, pattern in LOCATIONS[service][1]:
            hits = [e.path for e in self.backup.files(domain, pattern)] if "*" in pattern else [pattern]
            copies = [c for c in (self.backup.working_copy(domain, p) for p in hits) if c]
            if copies:
                self._base[service] = (domain, posixpath.dirname(hits[0]))
                return copies
        raise FileNotFoundError(f"this backup has no {service}" + (
            "" if self.backup.encrypted else "; iPhones only include some data in encrypted backups"))

    def dbs(self, service):
        return [open_db(p, private_copy=True) for p in self.paths(service)]

    def _file(self, domain, path):
        entry = self.backup.find(domain, path)
        return BackupFile(self.backup, entry) if entry else None

    def beside(self, service, relative, index=0):
        if service not in self._base:
            self.paths(service)
        domain, base = self._base[service]
        return self._file(domain, posixpath.normpath(posixpath.join(base, relative)))

    def attachment(self, filename):
        path = filename.replace("/var/mobile/", "~/", 1)
        return self._file("MediaDomain", path[2:]) if path.startswith("~/") else None


def password():
    """From APPLE_BACKUP_PASSWORD or a hidden prompt; never from the command line."""
    value = os.environ.get("APPLE_BACKUP_PASSWORD")
    if value is None and sys.stdin.isatty():
        value = getpass.getpass("Backup password: ")
    return value


def add_arguments(parser):
    parser.add_argument("--backup", metavar="DIR", default=os.environ.get("APPLE_BACKUP"),
                        help="read an iPhone backup folder instead of this Mac (or set APPLE_BACKUP)")


def from_args(args):
    if not args.backup:
        return MacSource()
    found = discover(args.backup)
    if not found:
        raise FileNotFoundError(f"no iPhone backup in {args.backup}")
    if len(found) > 1:
        raise ValueError("several backups here; pass one of:\n  " + "\n  ".join(map(str, found)))
    return BackupSource(Backup(found[0], password))

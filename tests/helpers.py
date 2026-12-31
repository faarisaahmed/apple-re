"""Builds fake iPhone backups, encrypted the way iOS does it, and fills Apple-schema databases."""
import hashlib
import os
import plistlib
import sqlite3
import struct
from datetime import datetime
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import aes_key_wrap

from apple_re.source import LocalFile

HERE = Path(__file__).parent
CLASS = 3


def fixture(name):
    return (HERE / "fixtures" / name).read_bytes()


def database(path, schema, rows):
    """rows: [(table, {column: value})]"""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript((HERE / "schemas" / f"{schema}.sql").read_text())
    for table, values in rows:
        db.execute(f'insert into "{table}" ({", ".join(values)}) values ({", ".join("?" * len(values))})', list(values.values()))
    db.commit()
    db.close()
    return Path(path)


def _tlv(tag, value):
    value = value if isinstance(value, bytes) else struct.pack(">I", value)
    return tag.encode() + struct.pack(">I", len(value)) + value


def _cbc(key, data):
    pad = 16 - len(data) % 16
    c = Cipher(algorithms.AES(key), modes.CBC(bytes(16))).encryptor()
    return c.update(data + bytes([pad]) * pad) + c.finalize()


def backup(folder, files, password=None):
    """files: {(domain, path): bytes}"""
    folder = Path(folder)
    folder.mkdir(parents=True)
    class_key, bag = os.urandom(32), b""
    if password is not None:
        salt, salt2 = os.urandom(20), os.urandom(20)
        k = hashlib.pbkdf2_hmac("sha256", password.encode(), salt2, 1000, 32)
        k = hashlib.pbkdf2_hmac("sha1", k, salt, 100, 32)
        bag = b"".join([_tlv("VERS", 5), _tlv("TYPE", 1), _tlv("UUID", os.urandom(16)), _tlv("HMCK", os.urandom(40)),
                        _tlv("WRAP", 1), _tlv("SALT", salt), _tlv("ITER", 100), _tlv("DPWT", 0), _tlv("DPIC", 1000),
                        _tlv("DPSL", salt2)])
        for number, key in ((1, os.urandom(32)), (CLASS, class_key)):
            bag += _tlv("UUID", os.urandom(16)) + _tlv("CLAS", number) + _tlv("WRAP", 2) + _tlv("KTYP", 0) + \
                _tlv("WPKY", aes_key_wrap(k, key))

    db_path = folder / "plain.db"
    db = sqlite3.connect(db_path)
    db.execute("create table Files (fileID text primary key, domain text, relativePath text, flags integer, file blob)")
    for (domain, path), data in files.items():
        file_id = hashlib.sha1(f"{domain}-{path}".encode()).hexdigest()
        info = {"Size": len(data), "LastModified": 1700000000, "ProtectionClass": CLASS}
        objects = ["$null", info]
        if password is not None:
            key = os.urandom(32)
            info["EncryptionKey"] = plistlib.UID(2)
            objects.append({"NS.data": struct.pack("<I", CLASS) + aes_key_wrap(class_key, key)})
            data = _cbc(key, data)
        blob = plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": plistlib.UID(1)},
                               "$objects": objects}, fmt=plistlib.FMT_BINARY)
        db.execute("insert into Files values (?, ?, ?, 1, ?)", (file_id, domain, path, blob))
        (folder / file_id[:2]).mkdir(exist_ok=True)
        (folder / file_id[:2] / file_id).write_bytes(data)
    db.execute("insert into Files values (?, 'HomeDomain', 'Library', 2, null)", ("0" * 40,))
    db.commit()
    db.close()
    manifest = {"IsEncrypted": password is not None, "Date": datetime(2026, 1, 2, 3, 4),
                "Lockdown": {"DeviceName": "Test iPhone", "ProductType": "iPhone12,5", "ProductVersion": "18.4"}}
    raw = db_path.read_bytes()
    db_path.unlink()
    if password is not None:
        key = os.urandom(32)
        manifest.update(BackupKeyBag=bag, ManifestKey=struct.pack("<I", CLASS) + aes_key_wrap(class_key, key))
        raw = _cbc(key, raw)
    (folder / "Manifest.db").write_bytes(raw)
    (folder / "Manifest.plist").write_bytes(plistlib.dumps(manifest))
    return folder


class Fake:
    """A source whose databases and files are given directly."""
    is_backup = False
    name = "test"

    def __init__(self, dbs=None, files=None):
        self._dbs, self._files = dbs or {}, files or {}

    def dbs(self, service):
        from apple_re.common.util import open_db
        if service not in self._dbs:
            raise FileNotFoundError(f"no {service}")
        return [open_db(self._dbs[service])]

    def paths(self, service):
        if service not in self._dbs:
            raise FileNotFoundError(f"no {service}")
        return [self._dbs[service]]

    def beside(self, service, relative, index=0):
        path = self._files.get(relative)
        return LocalFile(path) if path else None

    def attachment(self, filename):
        return self.beside(None, filename)

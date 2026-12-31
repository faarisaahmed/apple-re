"""Helpers shared by every service."""
import errno
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

COCOA = datetime(2001, 1, 1, tzinfo=timezone.utc)


class Blocked(OSError):
    """macOS privacy protection refused access."""


def cocoa_date(value):
    """Seconds, or nanoseconds in newer Messages databases, since 2001."""
    if not value:
        return None
    if abs(value) > 1e11:
        value = value / 1e9
    try:
        return COCOA + timedelta(seconds=value)
    except OverflowError:
        return None


def iso(date):
    return date.strftime("%Y-%m-%dT%H:%M:%SZ") if date else None


def local(date, fmt="%Y-%m-%d %H:%M"):
    return date.astimezone().strftime(fmt) if date else "unknown date"


def open_db(path, private_copy=False):
    """Open a database without ever writing to the original."""
    path = Path(path)
    try:
        if not path.exists():
            raise FileNotFoundError(f"{path} does not exist")
        # A private copy may need its write-ahead log replayed, so it is opened normally.
        db = sqlite3.connect(str(path)) if private_copy else \
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        db.text_factory = lambda b: b.decode("utf-8", "replace")
        db.execute("select count(*) from sqlite_master").fetchone()
        return db
    except (sqlite3.DatabaseError, PermissionError) as e:
        if isinstance(e, PermissionError) or "authorization denied" in str(e) or "unable to open" in str(e):
            raise Blocked(f"macOS is blocking access to {path.name}. Either give your terminal Full Disk Access "
                          "(System Settings > Privacy & Security), or read an iPhone backup with --backup DIR.")
        raise ValueError(f"{path} is not a readable database: {e}")


def columns(db, table):
    return {r[1] for r in db.execute(f'pragma table_info("{table}")')}


def select(db, table, wanted, tail=""):
    """Select columns that may not exist in every OS version; absent ones are None."""
    have = columns(db, table)
    if not have:
        raise ValueError(f"this database has no {table} table")
    return db.execute("select " + ", ".join(
        (f'"{c}"' if c in have else "null") + f' as "{c}"' for c in wanted) + f' from "{table}" {tail}')


def check_disk(error):
    """Errors that make carrying on pointless are raised again; anything else affects one item only."""
    if isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.EDQUOT, errno.EROFS):
        raise error


def human(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1000


def phone_key(value):
    """Comparable form of a phone number or email address."""
    value = (value or "").strip()
    if "@" in value:
        return value.casefold()
    digits = re.sub(r"\D", "", value)
    return digits[-10:] if len(digits) >= 7 else value.casefold()

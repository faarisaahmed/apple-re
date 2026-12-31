"""An export folder that never loses anything.

Every exported item has a stable id (a photo's UUID, a note's id). A small log in the
folder remembers which file belongs to which id, so running an export again updates the
right files, and no item can ever take another item's name. The log is only appended to,
so an interrupted export can simply be started again.
"""
import json
import os
import re
import unicodedata
from pathlib import Path

LOG = ".apple-re.jsonl"
LIMIT = 180                                         # bytes per name, below every common file system's limit


def safe_name(name, fallback="untitled", limit=LIMIT):
    """One path component that is valid on macOS, Linux and Windows. Keeps the extension when shortening."""
    name = re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|]', "_", (name or "").encode("utf-8", "replace").decode()).strip(" .")
    stem, ext = split(name)
    while len((stem + ext).encode("utf-8")) > limit:
        stem = stem[:-1]
    name = (stem.rstrip(" .") if ext else stem.strip(" .")) + ext
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = "_" + name
    return name or fallback


def split(name):
    m = re.fullmatch(r"(.+)(\.[A-Za-z0-9]{1,12})", name, re.S)
    return (m.group(1), m.group(2)) if m else (name, "")


def same(path):
    """Names that are equal here are the same file on a Mac or Windows disk."""
    return unicodedata.normalize("NFC", str(path)).casefold()


def write_text(path, text):
    """Replace a file in one step, readable only by the user."""
    part = f"{path}.part"
    with open(part, "w", encoding="utf-8", errors="replace", newline="", opener=lambda p, f: os.open(p, f, 0o600)) as f:
        f.write(text)
    os.replace(part, path)


class Export:
    def __init__(self, path, reserved=()):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.items, self.taken, self.stems, self.next, self.folders = {}, {}, {}, {}, {}
        try:
            for line in (self.path / LOG).read_text("utf-8").splitlines():
                try:
                    r = json.loads(line)
                    self.items[r["key"]] = r
                except (ValueError, KeyError, TypeError):
                    continue                        # the last line of an interrupted run
        except FileNotFoundError:
            pass
        for r in self.items.values():
            self._take(r["path"], r["key"])
            self._folder(Path(r["path"]).parts[:-1])
        for name in reserved:
            self._take(name, "")
        self.log = open(self.path / LOG, "a", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.log.close()

    def _take(self, path, key):
        self.taken[same(path)] = key
        self.stems[same(split(path)[0])] = key

    def _record(self, r):
        self.items[r["key"]] = r
        self.log.write(json.dumps(r, ensure_ascii=False) + "\n")
        self.log.flush()

    def _folder(self, parts):
        """'work' and 'Work' are one folder; the first spelling wins."""
        out = ""
        for part in parts:
            out = self.folders.setdefault(same(f"{out}{part}/"), f"{out}{part}/")
        return out

    def claim(self, name, key, folder=(), own_stem=False):
        """The file for item `key`, ideally called `name`. own_stem also keeps the name without its
        extension unique, for items with companion files."""
        folder = self._folder([safe_name(p) for p in folder])
        name = safe_name(name)
        want, old = folder + name, self.items.get(key)
        if old and old["want"] == want:
            target = self.path / old["path"]
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            return target
        stem, ext = split(name)
        n = self.next.get(same(want), 1)
        while True:
            path = folder + (name if n == 1 else f"{stem} ({n}){ext}")
            free = self.taken.get(same(path), key) == key and not (
                own_stem and self.stems.get(same(split(path)[0]), key) != key)
            if free and not os.path.lexists(self.path / path):
                break
            n += 1
        self.next[same(want)] = n + 1
        target = self.path / path
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if old:                                     # renamed or moved since last time: move our file along
            self.taken.pop(same(old["path"]), None)
            self.stems.pop(same(split(old["path"])[0]), None)
            if (self.path / old["path"]).is_file():
                os.replace(self.path / old["path"], target)
        self._take(path, key)
        self._record({"key": key, "want": want, "path": path, "seen": old.get("seen") if old else None})
        return target

    def put(self, file, name, key, folder=(), date=None, own_stem=False):
        """Copy a source file. Returns (path, whether anything was written)."""
        target = self.claim(name, key, folder, own_stem)
        seen = [file.size, int(file.modified or 0)]
        record = self.items[key]
        if record.get("seen") == seen and target.is_file() and target.stat().st_size == file.size:
            return target, False
        file.save(target)
        if date:
            os.utime(target, (date.timestamp(),) * 2)
        self._record({**record, "seen": seen})
        return target, True

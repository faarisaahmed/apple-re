"""Read-only decoder for Music.app's Library.musicdb. Layout: docs/music/FORMAT.md."""
import glob
import os
import plistlib
import struct
import zlib
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

# Constant used by every iTunes/Music install, long published by library-parser projects.
# It covers library metadata only and has nothing to do with audio DRM.
KEY = b"BHUILuilfghuila3"
EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)

STRINGS = {0x02: "title", 0x03: "album", 0x04: "artist", 0x05: "genre", 0x06: "kind",
           0x08: "comment", 0x0B: "location", 0x0C: "composer", 0x1B: "album_artist"}
SECTIONS = {b"hsma", b"hfma", b"plma", b"lama", b"iama", b"lAma", b"iAma", b"Lsma",
            b"isma", b"ltma", b"itma", b"lPma", b"lpma", b"LPma"}


class FormatError(ValueError):
    pass


def default_library():
    found = glob.glob(os.path.expanduser("~/Music/Music/*.musiclibrary/Library.musicdb"))
    if not found:
        raise FileNotFoundError("no Music library in ~/Music/Music; pass --library PATH")
    return max(found, key=os.path.getmtime)


def _u32(b, off):
    return struct.unpack_from("<I", b, off)[0]


def _pid(b, off):
    return "%016X" % struct.unpack_from("<Q", b, off)[0]


def decode(raw):
    """Return (header info, inflated section stream)."""
    if len(raw) < 92 or raw[:4] != b"hfma":
        raise FormatError("not a Music library (missing hfma signature)")
    head, total, crypt = _u32(raw, 4), _u32(raw, 8), _u32(raw, 84)
    if total != len(raw) or not 92 <= head <= total:
        raise FormatError("library is truncated or still being written")
    body = raw[head:]
    n = min(crypt, len(body)) & ~15
    aes = Cipher(algorithms.AES(KEY), modes.ECB()).decryptor()
    try:
        data = zlib.decompress(aes.update(body[:n]) + aes.finalize() + body[n:])
    except zlib.error as e:
        raise FormatError(f"could not decompress the library: {e}")
    return {"version": raw[16:48].split(b"\0")[0].decode("ascii", "replace"),
            "library_id": _pid(raw, 48),
            "utc_offset": struct.unpack_from("<i", raw, 88)[0]}, data


def sections(data):
    off = 0
    while off < len(data):
        if off + 16 > len(data):
            raise FormatError(f"trailing bytes at {off}")
        sig = data[off:off + 4]
        size = _u32(data, off + (8 if sig == b"boma" else 4))
        if size < 16 or off + size > len(data) or (sig != b"boma" and sig not in SECTIONS):
            raise FormatError(f"bad section {sig!r} (size {size}) at {off}")
        yield sig, data[off:off + size]
        off += size


def _string(atom):
    encoding, size = struct.unpack_from("<II", atom, 20)
    return atom[36:36 + size].decode("utf-16-le" if encoding == 1 else "utf-8", "replace")


def _plist(atom):
    try:
        value = plistlib.loads(atom[20:])
    except Exception:  # plistlib raises many types on malformed input
        return {}
    return value if isinstance(value, dict) else {}


def parse(raw):
    info, data = decode(raw)
    shift = timedelta(seconds=info["utc_offset"])

    def date(value):
        return (EPOCH + timedelta(seconds=value) - shift).strftime("%Y-%m-%dT%H:%M:%SZ") if value else None

    def new_track(b):
        return {"id": _pid(b, 16), "compilation": bool(b[38]), "like": b[62], "rating": b[65],
                "disc": _u32(b, 84), "track": _u32(b, 160), "year": _u32(b, 168)}

    def new_playlist(b):
        parent = _pid(b, 50)
        return {"id": _pid(b, 30), "name": "", "system_kind": b[79], "smart": False,
                "master": False, "parent": None if parent in ("0" * 16, info["library_id"]) else parent,
                "expected": _u32(b, 16), "items": []}

    tracks, playlists, cur, seen = [], [], None, set()
    for sig, b in sections(data):
        if sig == b"itma":
            cur, seen = new_track(b), set()
            tracks.append(cur)
        elif sig == b"lpma":
            cur = new_playlist(b)
            playlists.append(cur)
        elif sig != b"boma":
            cur = None
        elif cur is None:
            continue
        else:
            sub = _u32(b, 12)
            if "items" in cur:
                if sub == 0xC8:
                    cur["name"] = _string(b)
                elif sub == 0xC9:
                    cur["smart"] = True
                elif sub == 0xCE:      # items of the whole-library playlist
                    cur["master"] = True
                    cur["items"].append(_pid(b, 40))
                elif sub == 0xDA:      # items of every other playlist
                    cur["items"].append(_pid(b, 36))
                elif sub == 0xCD:
                    p = _plist(b)
                    cur["cloud_id"] = p.get("universal-library-id")
                    cur["url"] = p.get("subscribed-container-url")
                continue
            if sub in seen:            # some atoms repeat; the first is the live one
                continue
            seen.add(sub)
            if sub in STRINGS:
                cur[STRINGS[sub]] = _string(b)
            elif sub == 0x01:
                cur.update(cloud=bool(b[54]), sample_rate=int(struct.unpack_from("<f", b, 80)[0]),
                           bitrate=_u32(b, 108), added=date(_u32(b, 112)), modified=date(_u32(b, 148)),
                           released=_u32(b, 160), duration_ms=_u32(b, 176), size=_u32(b, 316))
                # Unlike the other dates, release dates are stored in UTC.
                cur["released"] = ((EPOCH + timedelta(seconds=cur["released"])).strftime("%Y-%m-%d")
                                   if cur["released"] else None)
            elif sub == 0x17:
                cur.update(last_played=date(_u32(b, 28)), plays=_u32(b, 32),
                           last_skipped=date(_u32(b, 48)), skips=_u32(b, 52))
            elif sub == 0x36:
                p = _plist(b)
                cur["cloud_album_id"], cur["cloud_artist_id"] = p.get("cloud-album-id"), p.get("cloud-artist-id")
            elif sub == 0x38:          # Apple's own key is misspelled "libray"
                cur["cloud_id"] = _plist(b).get("cloud-universal-libray-id")
    for p in playlists:
        want = p.pop("expected")
        if want != len(p["items"]):
            raise FormatError(f"playlist {p['id']}: expected {want} items, decoded {len(p['items'])}")
    return {**info, "tracks": tracks, "playlists": playlists}


def load(path=None):
    with open(path or default_library(), "rb") as f:
        return parse(f.read())

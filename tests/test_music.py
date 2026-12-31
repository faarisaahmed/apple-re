"""All data here is synthetic; no test reads a real library."""
import copy
import json
import os
import plistlib
import stat
import struct
import zlib

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from apple_re.cli import main
from apple_re.music import musicdb, snapshot

OFFSET = -18000
LIB = 0xABCDEF0123456789


def put(buf, off, fmt, value):
    struct.pack_into(fmt, buf, off, value)


def section(sig, size):
    b = bytearray(size)
    b[:4] = sig
    put(b, 4, "<I", size)
    return b


def atom(sub, payload, size=None):
    b = bytearray(size or 20 + len(payload))
    b[:4] = b"boma"
    struct.pack_into("<III", b, 4, 0x14, len(b), sub)
    b[20:20 + len(payload)] = payload
    return b


def text(sub, s, encoding=1):
    raw = s.encode("utf-16-le" if encoding == 1 else "utf-8")
    return atom(sub, struct.pack("<IIII", encoding, len(raw), 0, 0) + raw)


def track(pid, title, artist="Artist", plays=0):
    h = section(b"itma", 376)
    put(h, 16, "<Q", pid); h[38] = 1; h[65] = 80
    put(h, 84, "<I", 2); put(h, 160, "<I", 7); put(h, 168, "<I", 2020)
    n = atom(1, b"", 384)
    n[54] = 1; put(n, 80, "<f", 44100.0); put(n, 108, "<I", 256)
    put(n, 112, "<I", 86400 + OFFSET); put(n, 160, "<I", 86400); put(n, 176, "<I", 1234); put(n, 316, "<I", 999)
    second = atom(1, b"", 384)
    put(second, 176, "<I", 1)
    st = atom(0x17, b"", 72)
    put(st, 32, "<I", plays); put(st, 52, "<I", 3)
    cloud = atom(0x38, plistlib.dumps({"cloud-universal-libray-id": f"i.{pid}"}, fmt=plistlib.FMT_BINARY))
    return bytes(h + n + second + st + text(2, title) + text(4, artist) + text(0xB, "file:///a%20b.m4a", 2) + cloud)


def playlist(pid, name, items, master=False, claim=None):
    h = section(b"lpma", 368)
    put(h, 16, "<I", len(items) if claim is None else claim); put(h, 30, "<Q", pid); put(h, 50, "<Q", LIB)
    out = bytes(h + text(0xC8, name))
    for i in items:
        a = atom(0xCE, b"", 88) if master else atom(0xDA, b"", 52)
        put(a, 40 if master else 36, "<Q", i)
        out += bytes(a)
    return out


def build(tracks, playlists=()):
    data = bytes(section(b"hsma", 56)) + b"".join(tracks) + b"".join(playlists)
    body = zlib.compress(data)
    crypt = 64                         # leaves a clear tail, like real files
    n = min(crypt, len(body)) & ~15
    enc = Cipher(algorithms.AES(musicdb.KEY), modes.ECB()).encryptor()
    head = section(b"hfma", 160)
    put(head, 8, "<I", 160 + len(body)); head[16:24] = b"1.7.3.22"
    put(head, 48, "<Q", LIB); put(head, 84, "<I", crypt); put(head, 88, "<i", OFFSET)
    return bytes(head) + enc.update(body[:n]) + body[n:]


def sample():
    return build([track(1, "Un"), track(2, "Dós ♫", plays=4)],
                 [playlist(10, "lib", [1, 2], master=True), playlist(11, "Mix", [2, 1, 2])])


def test_decodes_every_field():
    lib = musicdb.parse(sample())
    assert lib["version"] == "1.7.3.22" and lib["library_id"] == "ABCDEF0123456789"
    t = lib["tracks"][1]
    assert t["id"] == "0000000000000002" and t["title"] == "Dós ♫" and t["plays"] == 4 and t["skips"] == 3
    assert (t["disc"], t["track"], t["year"], t["rating"], t["compilation"]) == (2, 7, 2020, 80, True)
    assert t["duration_ms"] == 1234, "a repeated numeric atom must not override the first"
    assert t["location"] == "file:///a%20b.m4a" and t["cloud_id"] == "i.2"
    assert t["added"] == "1904-01-02T00:00:00Z", "stored in local time"
    assert t["released"] == "1904-01-02", "stored in UTC"
    assert t["last_played"] is None


def test_playlists_keep_order_and_duplicates():
    master, mix = musicdb.parse(sample())["playlists"]
    assert master["master"] and not mix["master"] and mix["parent"] is None
    assert [int(i, 16) for i in mix["items"]] == [2, 1, 2]


def test_rejects_damaged_input():
    good = sample()
    for bad in (b"", b"nope" * 50, good[:-1], good[:170], good[:200] + b"\0" * (len(good) - 200)):
        with pytest.raises(musicdb.FormatError):
            musicdb.parse(bad)
    with pytest.raises(musicdb.FormatError, match="expected 5 items"):
        musicdb.parse(build([track(1, "a")], [playlist(11, "Mix", [1], claim=5)]))


def test_diff():
    old = musicdb.parse(build([track(1, "Keep"), track(2, "Gone"), track(3, "Again")],
                              [playlist(11, "Mix", [1, 2, 1]), playlist(12, "Order", [1, 3]), playlist(13, "Dead", [])]))
    new = musicdb.parse(build([track(1, "Keep", plays=1), track(4, "New"), track(5, "AGAIN")],
                              [playlist(11, "Mix!", [1, 4]), playlist(12, "Order", [3, 1]), playlist(14, "Born", [])]))
    new["tracks"][0]["duration_ms"] = 5
    new["tracks"][0]["genre"] = "Pop"
    d = snapshot.diff(old, new)
    assert [t["title"] for t in d["removed"]] == ["Gone"] and [t["title"] for t in d["added"]] == ["New"]
    assert [(a["title"], b["title"]) for a, b in d["replaced"]] == [("Again", "AGAIN")]
    assert d["swapped"][0][1] == {"duration_ms": (1234, 5)}
    assert d["edited"][0][1] == {"genre": (None, "Pop")} and d["activity"][0][1] == {"plays": (0, 1)}
    mix, order = d["playlists"]
    assert mix["changes"] == {"name": ("Mix", "Mix!")}
    assert mix["removed"] == ["Gone - Artist", "Keep - Artist"] and mix["added"] == ["New - Artist"]
    assert order["reordered"]
    assert [p["name"] for p in d["playlists_added"]] == ["Born"]
    assert [p["name"] for p in d["playlists_removed"]] == ["Dead"]
    assert "Playlist changed: Mix!" in snapshot.render(d)
    assert snapshot.render(snapshot.diff(old, copy.deepcopy(old))) == ""


def test_cli_snapshot_then_diff(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(snapshot, "HOME", str(tmp_path / "snaps"))
    db = tmp_path / "Library.musicdb"
    db.write_bytes(sample())
    before = db.read_bytes()
    lib = ["--library", str(db)]
    assert main(["music", "diff", *lib]) == 1                       # nothing saved yet
    assert main(["music", "snapshot", *lib]) == 0
    path = snapshot.saved()[0]
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert main(["music", "snapshot", "--out", path, *lib]) == 1    # refuses to overwrite
    capsys.readouterr()
    assert main(["music", "diff", *lib]) == 0
    assert "No changes" in capsys.readouterr().out
    assert db.read_bytes() == before
    db.write_bytes(build([track(1, "Un")]))
    assert main(["music", "diff", "--json", *lib]) == 0
    assert json.loads(capsys.readouterr().out)["removed"][0]["title"] == "Dós ♫"


def test_watch_survives_a_partial_write(tmp_path, monkeypatch, capsys):
    db = tmp_path / "Library.musicdb"
    db.write_bytes(sample())
    steps = iter([lambda: db.write_bytes(sample()[:300]),
                  lambda: db.write_bytes(build([track(1, "Un"), track(2, "Dós ♫", plays=4), track(3, "Tres")]))])

    def tick(_):
        try:
            next(steps)()
        except StopIteration:
            raise KeyboardInterrupt
    monkeypatch.setattr("apple_re.music.cli.time.sleep", tick)
    assert main(["music", "watch", "--library", str(db)]) == 130
    assert "+ Tres - Artist" in capsys.readouterr().out

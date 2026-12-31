import sqlite3
import stat

import pytest

from apple_re.backup.backup import Backup, Entry, discover
from apple_re.backup.keybag import WrongPassword
from apple_re.cli import main
from apple_re.common.output import Export
from helpers import backup

FILES = {("HomeDomain", "Library/a.txt"): b"hello", ("HomeDomain", "Library/empty"): b"",
         ("CameraRollDomain", "Media/DCIM/block.bin"): bytes(range(256)) * 8193,      # crosses the 1 MB read size
         ("AppDomain-x", "Documents/sixteen"): b"0123456789abcdef"}


@pytest.mark.parametrize("password", [None, "pässword 1"])
def test_every_file_comes_back_exactly(tmp_path, password):
    b = Backup(backup(tmp_path / "b", FILES, password), password)
    assert (b.device, b.ios, b.encrypted) == ("Test iPhone", "18.4", password is not None)
    entries = list(b.files())
    assert {(e.domain, e.path) for e in entries} == set(FILES)
    for n, e in enumerate(entries):
        out = b.save(e, tmp_path / f"out{n}")
        assert out.read_bytes() == FILES[(e.domain, e.path)] and e.size == len(FILES[(e.domain, e.path)])
        assert out.stat().st_mtime == 1700000000 and stat.S_IMODE(out.stat().st_mode) == 0o600


def test_encrypted_data_is_really_encrypted(tmp_path):
    folder = backup(tmp_path / "b", FILES, "pw")
    assert not any(b"hello" in p.read_bytes() for p in folder.rglob("*") if p.is_file())
    with pytest.raises(WrongPassword):
        list(Backup(folder, "nope").files())
    with pytest.raises(ValueError, match="password is needed"):
        list(Backup(folder, None).files())


def test_working_copy_keeps_the_write_ahead_log(tmp_path):
    db = sqlite3.connect(tmp_path / "x.db")
    db.execute("pragma journal_mode=wal")
    db.execute("pragma wal_autocheckpoint=0")
    db.execute("create table t (v)")
    db.execute("insert into t values ('only in the log')")
    db.commit()
    files = {("HomeDomain", "x.db" + s): (tmp_path / ("x.db" + s)).read_bytes() for s in ("", "-wal")}
    db.close()
    b = Backup(backup(tmp_path / "b", files, "pw"), "pw")
    copy = b.working_copy("HomeDomain", "x.db")
    assert sqlite3.connect(copy).execute("select v from t").fetchone() == ("only in the log",)
    assert b.working_copy("HomeDomain", "missing") is None


def test_hostile_paths_stay_inside_the_output_folder(tmp_path):
    nasty = [("../..", "../../etc/passwd"), ("/abs", "/etc/passwd"), ("a", "x/../../../y"), ("..", ".."), ("a", "")]
    with Export(tmp_path / "e") as out:
        for n, (domain, path) in enumerate(nasty):
            target = out.claim(path, str(n), [domain, *path.split("/")])
            assert tmp_path / "e" in target.parents and ".." not in target.parts
    backup(tmp_path / "bad", {k: b"x" for k in nasty})
    assert main(["backup", "extract", "--backup", str(tmp_path / "bad"), "--out", str(tmp_path / "in" / "o")]) == 0
    assert sum(p.is_file() and p.name[0] != "." for p in (tmp_path / "in" / "o").rglob("*")) == len(nasty)
    assert [p.name for p in (tmp_path / "in").iterdir()] == ["o"]
    b = Backup(backup(tmp_path / "b", FILES))
    with pytest.raises(ValueError, match="bad file id"):
        b.save(Entry("../../secret", "d", "p", 0, None, None), tmp_path / "x")


def test_damage_is_reported_and_leaves_no_partial_file(tmp_path):
    folder = backup(tmp_path / "b", FILES, "pw")
    b = Backup(folder, "pw")
    e = b.find("CameraRollDomain", "Media/DCIM/block.bin")
    data = folder / e.file_id[:2] / e.file_id
    data.write_bytes(data.read_bytes()[:4096])
    with pytest.raises(ValueError, match="shorter"):
        b.save(e, tmp_path / "out" / "x")
    assert list((tmp_path / "out").iterdir()) == []
    data.unlink()
    with pytest.raises(FileNotFoundError):
        b.save(e, tmp_path / "x")


def test_commands(tmp_path, monkeypatch, capsys):
    backup(tmp_path / "all" / "one", FILES, "pw")
    monkeypatch.setenv("APPLE_BACKUP_PASSWORD", "pw")
    where = ["--backup", str(tmp_path / "all")]
    assert main(["backup", "list", *where]) == 0 and "encrypted" in capsys.readouterr().out
    assert main(["backup", "info", *where]) == 0 and "4 files" in capsys.readouterr().out
    assert main(["backup", "extract", "*.txt", "--out", str(tmp_path / "o"), *where]) == 0
    assert (tmp_path / "o/HomeDomain/Library/a.txt").read_bytes() == b"hello"
    backup(tmp_path / "all" / "two", FILES)
    assert len(discover(tmp_path / "all")) == 2 and main(["backup", "info", *where]) == 1
    assert main(["backup", "info", "--backup", str(tmp_path / "nothing")]) == 1

"""The headline feature: an encrypted iPhone backup in, open formats out, through the real command."""
import os
import stat

import pytest

from apple_re.cli import main
from content import CALLS, MESSAGES, NOTES, REMINDERS, photos
from helpers import backup, database


@pytest.fixture
def phone(tmp_path):
    made = tmp_path / "made"

    def db(name, schema, rows):
        return database(made / name, schema, rows).read_bytes()
    return {
        ("HomeDomain", "Library/SMS/sms.db"): db("sms.db", "messages", MESSAGES),
        ("MediaDomain", "Library/SMS/Attachments/aa/pic.png"): b"\x89PNG",
        ("AppDomainGroup-group.com.apple.notes", "NoteStore.sqlite"): db("n.sqlite", "notes", NOTES),
        ("HomeDomain", "Library/CallHistoryDB/CallHistory.storedata"): db("c.db", "calls", CALLS),
        ("AppDomainGroup-group.com.apple.reminders", "Container_v1/Stores/Data-1.sqlite"): db("r.db", "reminders", REMINDERS),
        ("CameraRollDomain", "Media/PhotoData/Photos.sqlite"): db("p.db", "photos", photos("DCIM/100APPLE")),
        ("CameraRollDomain", "Media/DCIM/100APPLE/IMG_1.HEIC"): b"photo one",
        ("CameraRollDomain", "Media/DCIM/100APPLE/IMG_2.JPG"): b"photo two!",
    }


@pytest.mark.parametrize("password", [None, "pw"])
def test_everything_from_a_backup(tmp_path, phone, password, monkeypatch, capsys):
    backup(tmp_path / "b", phone, password)
    monkeypatch.setenv("APPLE_BACKUP_PASSWORD", password or "")
    out = tmp_path / "out"
    assert main(["export", "--backup", str(tmp_path / "b"), "--out", str(out)]) == 1, "some services are absent"
    text = capsys.readouterr().out
    for line in ("messages: 2 conversations", "1 attachments (1 not on this device)", "notes: 2 notes", "photos: 2 photos and videos",
                 "calls: 2 calls", "reminders: 2 reminders", "contacts: skipped", "safari: skipped", "voice-memos: skipped"):
        assert line in text
    assert (out / "messages/attachments/pic.png").read_bytes() == b"\x89PNG"
    assert (out / "photos/2023/03/IMG_1.HEIC").read_bytes() == b"photo one"
    assert (out / "notes/Work/Plans/My Title 👋.md").exists()
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o700
    assert main(["export", "--backup", str(tmp_path / "b"), "--out", str(out), "--only", "calls,notes"]) == 0
    assert main(["export", "--backup", str(tmp_path / "b"), "--only", "nonsense"]) == 1


def test_wrong_password_stops_before_writing(tmp_path, phone, monkeypatch, capsys):
    backup(tmp_path / "b", phone, "pw")
    monkeypatch.setenv("APPLE_BACKUP_PASSWORD", "bad")
    assert main(["export", "--backup", str(tmp_path / "b"), "--out", str(tmp_path / "out")]) == 1
    assert "wrong backup password" in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_search_and_list_commands(tmp_path, phone, monkeypatch, capsys):
    where = ["--backup", str(backup(tmp_path / "b", phone, "pw"))]
    monkeypatch.setenv("APPLE_BACKUP_PASSWORD", "pw")
    assert main(["messages", "search", "SCRIPT", *where]) == 0 and "alert(1)" in capsys.readouterr().out
    assert main(["messages", "search", "zzz", *where]) == 1
    assert main(["messages", "chats", *where]) == 0 and "Trip <3" in capsys.readouterr().out
    assert main(["notes", "list", *where]) == 0 and "Work/Plans: My Title 👋 [pinned]" in capsys.readouterr().out
    assert main(["photos", "info", *where]) == 0 and "4 items" in capsys.readouterr().out

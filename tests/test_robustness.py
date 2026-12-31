"""Real libraries are large, odd and slightly damaged. Nothing may be lost, mixed up or left behind."""
import asyncio
import os
import plistlib
import signal
import sqlite3
import struct
import subprocess
import sys
import time
from dataclasses import replace
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import pytest

from apple_re.backup.backup import Backup
from apple_re.cli import main
from apple_re.common.output import Export, safe_name
from apple_re.messages import store
from apple_re.notes import cli as notes_cli
from apple_re.phone import link
from apple_re.phone import protocol as p
from apple_re.photos import library, shared
from apple_re.records import cli as records_cli
from apple_re.records.contacts import Directory
from content import CALLS, MESSAGES, NOTES, asset, photos, thing
from helpers import Fake, backup, database


class Blob:
    suffix, id = ".png", "x"

    def __init__(self, data, modified=1):
        self.data, self.size, self.modified = data, len(data), modified

    def save(self, target):
        target.write_bytes(self.data)


def names(folder):
    return sorted(str(f.relative_to(folder)) for f in folder.rglob("*") if f.is_file() and f.name[0] != ".")


# --- names and repeated exports

def test_names_keep_their_extension():
    for name in ("漢" * 100 + ".md", "👋" * 60 + ".html", "a" * 400 + ".pdf"):
        short = safe_name(name)
        assert len(short.encode()) <= 180 and short.endswith(name[name.rindex("."):])
    assert safe_name("a/b:c?.txt") == "a_b_c_.txt" and safe_name("CON.txt") == "_CON.txt"
    assert safe_name("..") == safe_name("") == "untitled"


def test_equal_looking_names_stay_separate(tmp_path):
    with Export(tmp_path) as out:
        for n, name in enumerate(("Todo", "todo", "Caf\u00e9", "Cafe\u0301", "a:b", "a?b", "x" * 300, "x" * 301)):
            out.claim(name, str(n), ["Work" if n % 2 else "work"]).write_text(str(n))
    assert sorted((tmp_path / n).read_text() for n in names(tmp_path)) == [str(n) for n in range(8)]


def test_many_equal_names_are_fast(tmp_path):
    start = time.monotonic()
    with Export(tmp_path) as out:
        for n in range(16000):
            out.claim("image0.jpeg", str(n))
    assert time.monotonic() - start < 10


def test_second_export_never_replaces_another_item(tmp_path):
    one, two = Blob(b"1111"), Blob(b"2222")
    with Export(tmp_path) as out:
        assert [out.put(b, "IMG_1.png", k)[1] for b, k in ((one, "a"), (two, "b"))] == [True, True]
    with Export(tmp_path) as out:                   # "a" was deleted from the phone; "c" is new
        kept, new = out.put(two, "IMG_1.png", "b")
        assert kept.name == "IMG_1 (2).png" and not new
        out.put(Blob(b"3333"), "IMG_1.png", "c")
    assert [(tmp_path / n).read_bytes() for n in names(tmp_path)] == [b"2222", b"3333", b"1111"]
    with Export(tmp_path) as out:                   # changed since last time, then renamed
        assert out.put(Blob(b"9999", 2), "IMG_1.png", "b") == (kept, True)
        assert out.put(Blob(b"9999", 2), "Beach.png", "b") == (tmp_path / "Beach.png", False)
    assert not kept.exists() and (tmp_path / "Beach.png").read_bytes() == b"9999"


def test_interrupted_log_and_files_we_did_not_make(tmp_path):
    (tmp_path / "Mine.txt").write_text("mine")
    with Export(tmp_path) as out:
        out.claim("Mine.txt", "k").write_text("theirs")
    with open(tmp_path / ".apple-re.jsonl", "a") as f:
        f.write('{"key": "z", "pa')
    with Export(tmp_path) as out:
        assert out.claim("Mine.txt", "k").name == "Mine (2).txt"
    assert (tmp_path / "Mine.txt").read_text() == "mine"


# --- damaged and odd backups

def rewrite(folder, change):
    db = sqlite3.connect(folder / "Manifest.db")
    change(db)
    db.commit()
    db.close()


def phone(tmp_path, **more):
    def db(name, schema, rows):
        return database(tmp_path / "made" / name, schema, rows).read_bytes()
    return {("HomeDomain", "Library/SMS/sms.db"): db("sms.db", "messages", MESSAGES),
            ("MediaDomain", "Library/SMS/Attachments/aa/pic.png"): b"\x89PNG" * 40,
            ("HomeDomain", "Library/CallHistoryDB/CallHistory.storedata"): db("c.db", "calls", CALLS),
            ("CameraRollDomain", "Media/PhotoData/Photos.sqlite"): db("p.db", "photos", photos("DCIM/100APPLE")),
            ("CameraRollDomain", "Media/DCIM/100APPLE/IMG_1.HEIC"): b"photo one" * 40,
            ("CameraRollDomain", "Media/DCIM/100APPLE/IMG_2.JPG"): b"photo two" * 40, **more}


def blob(b, domain, path):
    e = b.find(domain, path)
    return b.path / e.file_id[:2] / e.file_id


def test_one_unreadable_file_costs_only_itself(tmp_path, monkeypatch, capsys):
    folder = backup(tmp_path / "b", phone(tmp_path), "pw")
    monkeypatch.setenv("APPLE_BACKUP_PASSWORD", "pw")
    b = Backup(folder, "pw")
    blob(b, "CameraRollDomain", "Media/DCIM/100APPLE/IMG_1.HEIC").unlink()
    blob(b, "MediaDomain", "Library/SMS/Attachments/aa/pic.png").write_bytes(b"x" * 16)
    out = tmp_path / "out"
    assert main(["export", "--backup", str(folder), "--out", str(out), "--only", "messages,photos,calls"]) == 0
    text = capsys.readouterr().out
    assert "2 conversations" in text and "1 unreadable" in text and "calls: 2 calls" in text
    # The name IMG_1 stays reserved for the unreadable photo, in case a later run can read it.
    assert (out / "photos/2023/03/IMG_1 (2).JPG").read_bytes() == b"photo two" * 40


def test_damaged_database_does_not_stop_other_services(tmp_path, capsys):
    files = phone(tmp_path)
    data = files["HomeDomain", "Library/SMS/sms.db"]
    files["HomeDomain", "Library/SMS/sms.db"] = data[:4096] + b"\xff" * (len(data) - 4096)
    files["HomeDomain", "Library/AddressBook/AddressBook.sqlitedb"] = b"SQLite format 3\0" + b"\xff" * 5000
    where = ["--backup", str(backup(tmp_path / "b", files)), "--out", str(tmp_path / "o")]
    assert main(["export", *where, "--only", "messages,calls,contacts"]) == 1
    text = capsys.readouterr().out
    assert "messages: skipped" in text and "contacts: skipped" in text and "calls: 2 calls" in text


def test_encrypted_bytes_are_never_passed_off_as_content(tmp_path):
    b = Backup(backup(tmp_path / "b", {("D", "date"): b"hello", ("D", "key"): b"hello", ("D", "wrapped"): b"hello"}, "pw"), "pw")
    b.db.execute("select 1")
    entry = b.find("D", "date")
    row = dict(b.db.execute("select * from Files where fileID = ?", (entry.file_id,)).fetchone())
    archive = plistlib.loads(row["file"])
    archive["$objects"][1]["LastModified"] = 2**45
    odd = b._entry({**row, "file": plistlib.dumps(archive, fmt=plistlib.FMT_BINARY)})
    assert odd.modified is None and b.save(odd, tmp_path / "x").read_bytes() == b"hello"
    del archive["$objects"][1]["EncryptionKey"]
    for bad in (b._entry({**row, "file": plistlib.dumps(archive, fmt=plistlib.FMT_BINARY)}), b._entry({**row, "file": b"junk"}),
                replace(entry, key=entry.key[:4] + bytes(40))):
        with pytest.raises(ValueError, match="key"):
            b.save(bad, tmp_path / "y")
    assert not (tmp_path / "y").exists()


def test_lookups_do_not_scan(tmp_path):
    folder = backup(tmp_path / "b", {("D", "real"): b"x"})

    def fill(db):
        db.executemany("insert into Files values (?, 'D', ?, 1, null)", ((f"{n:040x}", f"f{n}") for n in range(1, 100_001)))
        db.execute("create index i on Files (flags)")
    rewrite(folder, fill)
    b = Backup(folder)
    b.find("D", "real")
    start = time.monotonic()
    assert all(b.find("D", "real") for _ in range(2000)) and time.monotonic() - start < 3


def test_media_is_not_duplicated_in_the_temp_folder(tmp_path):
    from apple_re.source import BackupSource
    src = BackupSource(Backup(backup(tmp_path / "b", phone(tmp_path), "pw"), "pw"))
    library.export(src, tmp_path / "o", log=lambda _: None)
    assert not [f for f in src.backup.tmp.rglob("IMG_*")]


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="POSIX only")
@pytest.mark.parametrize("how", ["SIGTERM", "SIGHUP", "SIGKILL"])
def test_decrypted_copies_do_not_outlive_us(tmp_path, how):
    folder, temp = backup(tmp_path / "b", {("D", "a"): b"x"}, "pw"), tmp_path / "t"
    temp.mkdir()
    code = ("import sys, time, apple_re.cli as c\n"
            "from apple_re.backup.backup import Backup\n"
            "def wait(args):\n x = Backup(sys.argv[1], 'pw'); x.db; print('ready', flush=True); time.sleep(30)\n"
            "import signal\nfor s in ('SIGTERM', 'SIGHUP'): signal.signal(getattr(signal, s), c._stop)\nwait(None)")
    env = {**os.environ, "TMPDIR": str(temp)}
    child = subprocess.Popen([sys.executable, "-c", code, str(folder)], stdout=subprocess.PIPE, env=env)
    assert child.stdout.readline() == b"ready\n" and len(list(temp.glob("apple-re-*"))) == 1
    child.send_signal(getattr(signal, how))
    child.wait(10)
    child.stdout.close()
    if how == "SIGKILL":                            # nothing can clean up after this one, so the next run does
        again = "import sys; from apple_re.backup.backup import Backup; Backup(sys.argv[1], 'pw').db"
        subprocess.run([sys.executable, "-c", again, str(folder)], env=env, check=True, timeout=20)
    assert not list(temp.glob("apple-re-*"))


def test_command_installs_the_signal_handlers():
    code = "import signal, apple_re.cli as c\ntry: c.main(['--version'])\nexcept SystemExit: pass\n" \
           "print(signal.getsignal(signal.SIGTERM) is c._stop, signal.getsignal(signal.SIGHUP) is c._stop)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20).stdout
    assert out.splitlines()[-1] == "True True"


def test_one_broken_backup_does_not_hide_the_others(tmp_path, capsys):
    backup(tmp_path / "all/good", {("D", "a"): b"x"})
    for name, data in (("empty", b""), ("cut", b'<?xml version="1.0"?><plist><dict><key>a')):
        (tmp_path / "all" / name).mkdir()
        (tmp_path / "all" / name / "Manifest.plist").write_bytes(data)
    assert main(["backup", "list", "--backup", str(tmp_path / "all")]) == 0
    text = capsys.readouterr().out
    assert "Test iPhone" in text and text.count("unreadable") == 2


# --- people

def person(name, *values):
    return {"name": name, "phones": [("", v) for v in values], "emails": []}


def test_people_with_the_same_name_are_not_mixed_up(tmp_path):
    rows = [("handle", {"ROWID": i, "id": f"+1555000000{i}", "service": "iMessage"}) for i in (1, 2, 3)]
    for i in (1, 2, 3):
        rows += [("chat", {"ROWID": i, "guid": f"c{i}", "style": 45, "chat_identifier": f"+1555000000{i}"}),
                 ("chat_handle_join", {"chat_id": i, "handle_id": i}),
                 ("message", {"ROWID": i, "guid": f"m{i}", "text": f"from {i}", "handle_id": i, "date": i * 10**18 // 2}),
                 ("chat_message_join", {"chat_id": i, "message_id": i})]
    people = Directory([person("John", "+15550000001"), person("John", "+15550000002", "+15550000003"),
                        person("John", "+15550000003"), person("Plumber", " ")])
    found = store.load(Fake({"messages": database(tmp_path / "m.db", "messages", rows)}), people)
    assert sorted((c.name, [m.text for m in c.messages]) for c in found) == [
        ("John (+15550000001)", ["from 1"]), ("John (+15550000002)", ["from 2", "from 3"])]
    assert people.name("") is None and people.name(None) is None


# --- photos

def test_companions_of_photos_with_equal_names(tmp_path):
    rows = asset(1, "AAA", "AAA.heic", "IMG_1.HEIC", ZKINDSUBTYPE=2, ZADJUSTMENTSSTATE=2) + \
        asset(2, "BBB", "BBB.jpeg", "IMG_1.JPG", ZKINDSUBTYPE=2, ZADJUSTMENTSSTATE=2, ) + \
        asset(3, "CCC", "CCC.jpeg", "odd zone.jpg", ZKINDSUBTYPE=2)
    rows[5][1]["ZTIMEZONEOFFSET"] = 86400
    content = {}
    for name in ("originals/A/AAA.heic", "originals/A/AAA_3.mov", "originals/A/AAA_4.dng", "resources/renders/A/AAA_1_201_a.jpeg",
                 "originals/B/BBB.jpeg", "originals/B/BBB_3.mov", "resources/renders/B/BBB_1_201_a.jpeg", "originals/C/CCC.jpeg"):
        content["../" + name] = tmp_path / name.replace("/", "-")
        content["../" + name].write_text(name)
    src = Fake({"photos": database(tmp_path / "P.sqlite", "photos", rows)}, content)
    result = library.export(src, tmp_path / "o", sidecars=False, log=lambda _: None)
    assert (result["files copied"], result["edits or Live videos missing"]) == (8, 1)
    got = {n: (tmp_path / "o" / n).read_text() for n in names(tmp_path / "o")}
    assert len(got) == 8 and got["2023/03/IMG_1.live.mov"].endswith("AAA_3.mov") and got["2023/03/IMG_1.raw.dng"]
    assert got["2023/03/IMG_1 (2).live.mov"].endswith("BBB_3.mov") and got["2023/03/IMG_1 (2).edited.jpeg"].startswith("resources/renders/B")


def test_captions_with_control_characters():
    a = library.Asset("U", "", "", "x\x0b", datetime(2024, 1, 1, tzinfo=timezone.utc), 0, False, False, False, False, False, 1,
                      caption="a\x0bb\x00 <é👋>", keywords=["\x1f"])
    ET.fromstring(library.xmp(a).split("?>\n", 1)[1].rsplit("\n<?xpacket", 1)[0])


def test_every_photo_library_is_exported(tmp_path):
    from apple_re.common.util import open_db
    paths = [database(tmp_path / f"{n}.sqlite", "photos", asset(1, n * 3, n * 3 + ".png", "same.png")) for n in "AB"]

    class Two(Fake):
        def dbs(self, service):
            return [open_db(x) for x in paths]

        def beside(self, service, relative, index=0):
            return Blob(b"AB"[index:index + 1]) if relative == f"../originals/{'AB'[index]}/{'AB'[index] * 3}.png" else None
    assert library.export(Two(), tmp_path / "o", sidecars=False)["photos and videos"] == 2
    assert [(tmp_path / "o" / n).read_bytes() for n in names(tmp_path / "o")] == [b"B", b"A"]


def test_shared_album_survives_a_failed_batch(tmp_path, monkeypatch):
    info = {"photos": [{"id": f"{n:02}", "date": None, "checksum": str(n), "size": 1, "caption": "c", "by": None} for n in range(60)]}

    def urls(_, batch):
        if batch[0]["id"] == "25":
            raise OSError("503")
        return {q["checksum"]: f"https://x/{q['id']}.jpg" for q in batch}
    monkeypatch.setattr(shared, "_urls", urls)
    monkeypatch.setattr(shared, "_fetch", lambda url, target, q: target.write_bytes(b"1"))
    assert shared.download(info, tmp_path, lambda _: None) == {"downloaded": 35, "already there": 0, "failed": 25}
    assert (tmp_path / "captions.json").exists()


# --- notes and tables

def test_notes_that_cannot_be_exported_are_counted(tmp_path):
    rows = NOTES + [thing(40, 12, ZIDENTIFIER="N9", ZTITLE1="Cloud", ZFOLDER=2)] + \
        [thing(41, 12, ZIDENTIFIER="NA", ZTITLE1="Broken", ZFOLDER=2), ("ZICNOTEDATA", {"Z_PK": 41, "ZNOTE": 41, "ZDATA": b"junk"})]
    log = []
    text = notes_cli.run_export(Fake({"notes": database(tmp_path / "n", "notes", rows)}), tmp_path / "o", log=log.append)
    assert text == ("2 notes (1 locked, saved as placeholders; 1 failed; 1 in Recently Deleted skipped; "
                    "1 never downloaded to this device)") and "Broken" in log[0]


def test_spreadsheet_formulas_are_defused():
    assert records_cli._cell('=HYPERLINK("http://evil")') == "'=HYPERLINK(\"http://evil\")"
    assert [records_cli._cell(v) for v in ("+1 (555) 123-4567", "-5", 7, None, "ok", "@x")] == ["+1 (555) 123-4567", "-5", 7, None, "ok", "'@x"]


# --- iPhone link

class SlowPhone:
    """Answers the first question too late."""

    def __init__(self):
        self.notify, self.asked = {}, 0

    async def start_notify(self, uuid, callback):
        self.notify[uuid] = callback

    async def write_gatt_char(self, uuid, data, response):
        uid = struct.unpack_from("<I", data, 1)[0]
        text = f"note {uid}".encode()
        answer = data[:5] + b"".join(struct.pack("<BH", a, len(text)) + text for a in p.WANTED)
        self.asked += 1
        asyncio.get_running_loop().call_later(0.15 if self.asked == 1 else 0.1, self.notify[p.DATA_SOURCE], None, answer)


def test_late_answers_are_not_shown_as_another_notification():
    async def run():
        fake = SlowPhone()
        phone = link.Phone(fake)
        await fake.start_notify(p.DATA_SOURCE, phone._data)
        with pytest.raises(asyncio.TimeoutError):
            await phone._ask(p.request(1), 1, len(p.WANTED), timeout=0.1)
        return [await phone._ask(p.request(n), n, len(p.WANTED), timeout=2) for n in (2, 3)]
    assert [set(a.values()) for a in asyncio.run(run())] == [{"note 2"}, {"note 3"}]


def test_reconnects_when_the_link_drops_but_reports_real_errors(monkeypatch):
    exc = pytest.importorskip("bleak.exc")
    log, state = [], {"tries": 0}

    class Client:
        def __init__(self, address, disconnected_callback, timeout):
            self.drop = disconnected_callback

        async def connect(self):
            state["tries"] += 1
            if state["tries"] == 1:
                raise exc.BleakError("not found")

        async def disconnect(self):
            pass
    monkeypatch.setattr(link, "_imports", lambda: (type("B", (), {"BleakClient": Client}), None))

    async def use(phone):
        if state["tries"] == 2:
            phone.client.drop(None)
            raise exc.BleakError("disconnected")
        if state["tries"] == 3:
            return "done"
    assert asyncio.run(link.connect(use, "AA", log=log.append, pause=0)) == "done" and state["tries"] == 3
    assert log == ["Waiting for the iPhone to come in range...", "Connected again.", "The iPhone disconnected.", "Connected again."]

    async def refused(phone):
        raise exc.BleakError("characteristic not found")

    async def pipe(phone):
        raise BrokenPipeError
    with pytest.raises(ValueError, match="Share System Notifications"):
        asyncio.run(link.connect(refused, "AA", log=log.append, pause=0))
    with pytest.raises(BrokenPipeError):
        asyncio.run(link.connect(pipe, "AA", log=log.append, pause=0))

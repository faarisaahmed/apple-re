import json
import random
from html.parser import HTMLParser

import pytest

from apple_re.common.typedstream import attributed_string, load
from apple_re.messages import cli, render, store
from apple_re.records.contacts import Directory
from content import MESSAGES
from helpers import Fake, database, fixture

NAMES = Directory([{"name": n, "phones": [("", v)], "emails": []} for n, v in (("Ana", "+1 (555) 123-4567"), ("Bo", "bo@example.com"))])


@pytest.fixture
def source(tmp_path):
    (tmp_path / "pic.png").write_bytes(b"\x89PNG")
    return Fake({"messages": database(tmp_path / "sms.db", "messages", MESSAGES)},
                {"~/Library/SMS/Attachments/aa/pic.png": tmp_path / "pic.png"})


def test_rich_text_written_by_apple():
    text, runs = attributed_string(fixture("message.typedstream"))
    assert text == "Hi é 👋 see \ufffc end"
    assert [r[:2] for r in runs] == [(0, 2), (2, 10), (12, 1), (13, 4)]          # UTF-16 units
    assert runs[0][2]["__kIMLinkAttributeName"] == "https://example.com/a"
    assert runs[2][2] == {"__kIMFileTransferGUIDAttributeName": "at_0_GUID", "__kIMMessagePartAttributeName": 0}
    assert attributed_string(fixture("values.typedstream"))[1][0][2] == {
        "data": b"abc\x86\x84", "double": 1.5, "big": -2**40, "unsigned": 2**63 + 5, "neg": -120, "mid": 200,
        "int": 70000, "yes": 1}
    assert attributed_string(fixture("long.typedstream"))[0] == "x" * 300 + "é" * 40000


def test_damaged_rich_text_never_crashes():
    good, r = fixture("message.typedstream"), random.Random(1)
    for cut in range(len(good)):
        with pytest.raises(ValueError):
            attributed_string(good[:cut])
    for _ in range(3000):
        bad = bytearray(good)
        for _ in range(r.randint(1, 4)):
            bad[r.randrange(len(bad))] = r.randrange(256)
        try:
            attributed_string(bytes(bad))
        except ValueError:
            pass
    with pytest.raises(ValueError):
        load(b"\x04\x0bstreamtyped\x81\xe8\x03" + b"\x84\x01@\x84\x84\x84\x01X\x00\x85" * 200)


def test_conversations(source):
    trip, ana = sorted(store.load(source, NAMES), key=lambda c: c.name != "Trip <3")
    assert ana.name == "Ana" and not ana.group and trip.people == ["Ana", "Bo"] and trip.group
    m = {x.guid: x for x in ana.messages}
    assert "G10" in m, "SMS and iMessage threads with one person are merged"
    assert m["G2"].text == "Hi é 👋 see  end", "text that exists only as rich text"
    assert m["G3"].reply_to == "G1" and m["G3"].from_me and m["G3"].reactions == [("🦊", "Ana")]
    assert m["G1"].reactions == [("😂", "Me")], "the removed heart is gone"
    assert m["G8"].edited and m["G8"].earlier == ["Hi é 👋 see \ufffc end"]
    assert m["G9"].unsent and not m["G9"].edited
    assert not {"G4", "G5", "G6", "G7"} & set(m), "reactions are not messages"
    assert [x.text for x in trip.messages] == ['Bo named the conversation "Trip <3"', "Bo added Ana", "", "[pigeon app message]"]
    assert [a.name for a in trip.messages[2].attachments] == ["pic.png", "gone.mov"]


def test_html_is_well_formed_and_cannot_run_code(source, tmp_path):
    out = tmp_path / "out"
    summary = cli.run_export(source, store.load(source, NAMES), out)
    assert summary == "2 conversations, 10 messages, 1 attachments (1 not on this device)"
    page = (out / "Ana.html").read_text()
    assert "<script" not in page and "&lt;script&gt;" in page and "Content-Security-Policy" in page
    assert '<a href="https://example.com/a?b=1&amp;c=2" rel="noreferrer">' in page
    assert (out / "attachments/pic.png").read_bytes() == b"\x89PNG"
    trip = (out / "Trip _3.html").read_text()
    assert 'src="attachments/pic.png"' in trip and "gone.mov: not included" in trip
    assert "Trip%20_3.html" in (out / "index.html").read_text()

    class Balance(HTMLParser):
        stack = []

        def handle_starttag(self, tag, attrs):
            if tag not in ("meta", "img", "br"):
                self.stack.append(tag)

        def handle_endtag(self, tag):
            assert self.stack.pop() == tag
    for text in (page, trip):
        parser = Balance()
        parser.feed(text)
        assert parser.stack == []


def test_other_formats(source):
    ana = next(c for c in store.load(source, NAMES) if c.name == "Ana")
    rows = [json.loads(x) for x in render.to_jsonl(ana, {}).splitlines()]
    assert len(rows) == len(ana.messages) and rows[0]["reactions"] == [{"emoji": "😂", "from": "Me"}]
    assert "Me: (unsent)" in render.to_text(ana, {})


def test_older_databases_without_newer_columns(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "old.db")
    db.executescript("""create table handle (ROWID integer primary key, id text);
        create table chat (ROWID integer primary key, chat_identifier text, style integer);
        create table message (ROWID integer primary key, guid text, text text, handle_id integer, date integer, is_from_me integer);
        create table attachment (ROWID integer primary key, filename text);
        create table chat_message_join (chat_id, message_id); create table chat_handle_join (chat_id, handle_id);
        create table message_attachment_join (message_id, attachment_id);
        insert into message values (1, 'g', 'hey', 0, 400000000, 1);""")
    db.commit()
    c, = store.load(Fake({"messages": tmp_path / "old.db"}))
    assert c.name == "Not in any conversation" and c.messages[0].date.year == 2013, "old dates are in seconds"


def test_check_compares_both_copies(tmp_path):
    both = [("message", {"guid": "1", "text": "Hi é 👋 see \ufffc end", "attributedBody": fixture("message.typedstream")}),
            ("message", {"guid": "2", "text": "different", "attributedBody": fixture("message.typedstream")}),
            ("message", {"guid": "3", "attributedBody": fixture("message.typedstream")}),
            ("message", {"guid": "4", "attributedBody": b"junk"})]
    assert store.check(Fake({"messages": database(tmp_path / "m.db", "messages", both)})) == (1, 2, 1, 1)

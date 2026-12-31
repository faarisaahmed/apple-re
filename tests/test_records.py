import plistlib
import sqlite3

from apple_re.records import calls, cli, contacts, reminders, safari
from content import CALLS, CONTACTS, REMINDERS, T
from helpers import Fake, database


def test_contacts_and_vcards(tmp_path):
    src = Fake({"contacts": database(tmp_path / "c.db", "contacts", CONTACTS)})
    ana, bo = contacts.load(src)
    assert ana["name"] == "Ana Lee; Jr" and ana["phones"] == [("Mobile", "(555) 123-4567")] and ana["note"] == "likes\nfoxes"
    people = contacts.directory(src)
    assert people.name("+15551234567") == "Ana Lee; Jr" and people.name("BO@example.com") == bo["name"]
    assert people.name("nobody") is None and people.name("") is None and people.name(None) is None
    card = contacts.vcard(ana)
    assert "N:Lee\\; Jr;Ana;;;\r\n" in card and "ORG:Acme\\, Inc;\r\n" in card and "TEL;TYPE=CELL:(555) 123-4567" in card
    assert "ADR;TYPE=HOME:;;1 A St\\nApt 2;Town;;;\r\n" in card and "NOTE:likes\\nfoxes" in card
    assert "BDAY;X-APPLE-OMIT-YEAR=1604:1604-" in card
    other = contacts.vcard(bo)
    assert all(len(x.encode()) <= 75 for x in other.split("\r\n")) and "é" * 60 in other.replace("\r\n ", "")
    assert "item1.EMAIL:Bo@Example.com\r\nitem1.X-ABLabel:Support" in other


def test_iphone_contacts(tmp_path):
    db = sqlite3.connect(tmp_path / "ab.db")
    db.executescript("""create table ABPerson (ROWID integer primary key, First text, Last text, Organization text, Birthday text);
        create table ABMultiValue (UID integer primary key, record_id integer, property integer, identifier integer, label integer, value text);
        create table ABMultiValueLabel (value text); create table ABMultiValueEntry (parent_id integer, key integer, value text);
        create table ABMultiValueEntryKey (value text);
        insert into ABPerson values (1, 'Ana', null, null, '0');
        insert into ABMultiValueLabel values ('_$!<Home>!$_');
        insert into ABMultiValue values (1, 1, 3, 0, 1, '+1 555 123 4567'), (2, 1, 4, 0, null, 'a@b.c'), (3, 1, 5, 0, 1, null);
        insert into ABMultiValueEntryKey values ('Street'), ('ZIP');
        insert into ABMultiValueEntry values (3, 1, '1 A St'), (3, 2, '123');""")
    db.commit()
    c, = contacts.load(Fake({"contacts": tmp_path / "ab.db"}))
    assert c["phones"] == [("Home", "+1 555 123 4567")] and c["emails"] == [("", "a@b.c")] and c["birthday"] == "2001-01-01"
    assert c["addresses"][0][1]["street"] == "1 A St" and c["addresses"][0][1]["zip"] == "123"


def test_calls(tmp_path):
    missed, made = calls.load(Fake({"calls": database(tmp_path / "c.db", "calls", CALLS)}), contacts.Directory([{"name": "Ana", "phones": [("", "5551234567")], "emails": []}]))
    assert (made["name"], made["direction"], made["answered"], made["seconds"], made["type"]) == ("Ana", "outgoing", True, 61, "phone")
    assert (missed["number"], missed["answered"], missed["type"]) == ("bo@example.com", False, "FaceTime video")


def test_reminders(tmp_path):
    lists = reminders.load(Fake({"reminders": database(tmp_path / "r.db", "reminders", REMINDERS)}))
    assert [x["name"] for x in lists] == ["Home"] and len(lists[0]["items"]) == 1
    text, cal = reminders.markdown(lists), reminders.ics(lists)
    assert "- [ ] Milk, eggs (due 2023-03-08) (flagged)\n  2%\n  fresh\n  - [x] Sub\n" in text
    assert "SUMMARY:Milk\\, eggs" in cal and "DUE;VALUE=DATE:20230308" in cal and "RELATED-TO:R1" in cal and "PRIORITY:1" in cal
    assert cal.count("BEGIN:VTODO") == cal.count("END:VTODO") == 2 and "Deleted" not in cal


def test_safari_on_iphone_and_mac(tmp_path):
    db = sqlite3.connect(tmp_path / "b.db")
    db.executescript("""create table bookmarks (id integer primary key, parent integer, type integer, title text, url text,
        deleted integer default 0, order_index integer);
        insert into bookmarks values (0, null, 1, 'Root', null, 0, 0), (1, 0, 1, 'BookmarksBar', null, 0, 0),
        (2, 1, 0, 'A & B', 'https://a.b/?x=1&y="', 0, 1), (3, 0, 0, 'Top', 'https://t', 0, 1), (4, 1, 0, 'Gone', 'https://g', 1, 2);""")
    db.commit()
    src = Fake({"safari-bookmarks": tmp_path / "b.db"})
    src.is_backup = True
    tree = safari.bookmarks(src)
    page = safari.bookmarks_html(tree)
    assert safari.count(tree) == 2 and "Gone" not in page and "Root" not in page and "<H3>Favorites</H3>" in page
    assert 'HREF="https://a.b/?x=1&amp;y=&quot;">A &amp; B</A>' in page
    leaf = {"WebBookmarkType": "WebBookmarkTypeLeaf", "URLString": "https://m", "URIDictionary": {"title": "Mac"}}
    (tmp_path / "B.plist").write_bytes(plistlib.dumps({"WebBookmarkType": "WebBookmarkTypeList", "Children": [
        {"WebBookmarkType": "WebBookmarkTypeList", "Title": "com.apple.ReadingList", "Children": [leaf]},
        {"WebBookmarkType": "WebBookmarkTypeProxy", "Title": "History"}]}))
    assert safari.bookmarks(Fake({"safari-bookmarks": tmp_path / "B.plist"})) == [
        {"title": "Reading List", "children": [{"title": "Mac", "url": "https://m"}]}]

    db = sqlite3.connect(tmp_path / "h.db")
    db.executescript(f"""create table history_items (id integer primary key, url text);
        create table history_visits (id integer primary key, history_item integer, visit_time real, title text);
        insert into history_items values (1, 'https://a'); insert into history_visits values (1, 1, {T}, 'Say "hi", ok');""")
    db.commit()
    src = Fake({"safari-history": tmp_path / "h.db"})
    assert cli.run_safari(src, str(tmp_path / "o")).startswith("1 page visits (skipped")
    assert (tmp_path / "o/history.csv").read_text() == 'date,title,url\n2023-03-08T20:26:40Z,"Say ""hi"", ok",https://a\n'

"""Regenerate tests/fixtures and tests/schemas with Apple's own code (macOS only).

    uv pip install pyobjc-framework-Cocoa pyobjc-framework-CoreData
    python tools/make_fixtures.py

All content is made up here. No personal database is opened: schemas come from the
Core Data models that ship inside macOS.
"""
import os
import sqlite3
import tempfile
from pathlib import Path

import objc
from CoreData import NSManagedObjectModel, NSPersistentStoreCoordinator, NSSQLiteStoreType
from Foundation import (NSURL, NSUUID, NSArchiver, NSAttributedString, NSBundle, NSData, NSMutableAttributedString,
                        NSNumber)

ROOT = Path(__file__).resolve().parent.parent / "tests"
FRAMEWORKS = "/System/Library/PrivateFrameworks/"
REPLICA = NSUUID.alloc().initWithUUIDString_("11111111-2222-3333-4444-555555555555")
MODELS = {
    "notes": ("NotesShared.framework/Versions/A/Resources/NoteData.mom",
              ["ZICCLOUDSYNCINGOBJECT", "ZICNOTEDATA", "Z_PRIMARYKEY"]),
    "calls": ("CallHistory.framework/Versions/A/Resources/CallHistory.momd", ["ZCALLRECORD"]),
    "contacts": ("ContactsPersistence.framework/Versions/A/Resources/ABAddressBook.momd",
                 ["ZABCDRECORD", "ZABCDPHONENUMBER", "ZABCDEMAILADDRESS", "ZABCDPOSTALADDRESS", "ZABCDURLADDRESS",
                  "ZABCDNOTE"]),
    "reminders": ("ReminderKit.framework/Versions/A/Resources/ReminderData.momd",
                  ["ZREMCDREMINDER", "ZREMCDBASELIST"]),
    "photos": ("PhotoLibraryServices.framework/Versions/A/Resources/photos.momd",
               ["ZASSET", "ZADDITIONALASSETATTRIBUTES", "ZGENERICALBUM", "ZASSETDESCRIPTION", "ZKEYWORD",
                "Z_1KEYWORDS", "Z_*ASSETS"]),
}


def save(name, data):
    (ROOT / "fixtures" / name).write_bytes(bytes(data))


def attributed(parts):
    out = NSMutableAttributedString.alloc().init()
    for text, attributes in parts:
        out.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_(text, attributes))
    return out


def typedstreams():
    n = NSNumber.numberWithInt_
    part = {"__kIMMessagePartAttributeName": n(0)}
    link = {**part, "__kIMLinkAttributeName": NSURL.URLWithString_("https://example.com/a")}
    file = {**part, "__kIMFileTransferGUIDAttributeName": "at_0_GUID"}
    save("message.typedstream", NSArchiver.archivedDataWithRootObject_(
        attributed([("Hi", link), (" é 👋 see ", part), ("\ufffc", file), (" end", part)])))
    values = {"data": NSData.dataWithBytes_length_(b"abc\x86\x84", 5), "double": NSNumber.numberWithDouble_(1.5),
              "big": NSNumber.numberWithLongLong_(-2**40), "unsigned": NSNumber.numberWithUnsignedLongLong_(2**63 + 5),
              "neg": n(-120), "mid": n(200), "int": n(70000), "yes": NSNumber.numberWithBool_(True)}
    save("values.typedstream", NSArchiver.archivedDataWithRootObject_(attributed([("v", values)])))
    save("long.typedstream", NSArchiver.archivedDataWithRootObject_(attributed([("x" * 300 + "é" * 40000, part)])))


def notes():
    NSBundle.bundleWithPath_(FRAMEWORKS + "NotesShared.framework").load()
    cls = objc.lookUpClass

    def style(number, indent=0, done=None, quote=0):
        p = cls("ICTTParagraphStyle").alloc().init()
        p.setStyle_(number)
        p.setIndent_(indent)
        if quote:
            p.setBlockQuoteLevel_(quote)
        if done is not None:
            p.setTodo_(cls("ICTTTodo").alloc().initWithIdentifier_done_(NSUUID.UUID(), done))
        return {"TTStyle": p}

    body = style(3)
    attachment = cls("ICTTAttachment").alloc().init()
    attachment.setAttachmentIdentifier_("ATT-1")
    attachment.setAttachmentUTI_("com.apple.notes.table")
    text = attributed([
        ("My Title 👋\n", style(0)), ("Heading\n", style(1)), ("Sub\n", style(2)),
        ("plain ", body), ("bold", {**body, "TTHints": 1}), (" ", body), ("italic", {**body, "TTHints": 2}),
        (" ", body), ("both", {**body, "TTHints": 3}), (" ", body), ("under", {**body, "TTUnderline": 1}),
        (" ", body), ("gone", {**body, "TTStrikethrough": 1}), (" ", body),
        ("link", {**body, "NSLink": NSURL.URLWithString_("https://example.com/")}), ("\n", body),
        ("dot\n", style(100)), ("nested\n", style(100, 1)), ("dash\n", style(101)), ("one\n", style(102)),
        ("two\n", style(102)), ("todo\n", style(103, done=False)), ("done\n", style(103, done=True)),
        ("code()\n", style(4)), ("quoted\n", style(3, quote=1)),
        ("\ufffc", {**body, "NSAttachment": attachment}), ("\nend", body)])
    document = cls("ICTTMergeableStringVersionedDocument").alloc().initWithData_replicaID_(None, REPLICA)
    document.mergeableString().insertAttributedString_atIndex_(text, 0)
    save("note.pb.gz", document.serialize())

    def table(edit=None):
        doc = cls("ICTableVersionedDocument").alloc().initWithData_replicaID_(None, REPLICA)
        t = doc.table()
        for i in range(3):
            t.insertColumnAtIndex_(i)
        for i in range(3):
            t.insertRowAtIndex_(i)
        for r in range(3):
            for c in range(3):
                if (r, c) != (1, 1):
                    t.setAttributedString_columnIndex_rowIndex_(
                        NSAttributedString.alloc().initWithString_(f"r{r}c{c} é👋"), c, r)
        if edit:
            edit(t)
        shown = [[str(t.stringForColumnIndex_rowIndex_(c, r).string()) for c in range(t.columnCount())]
                 for r in range(t.rowCount())]
        return doc.serialize(), shown

    def edits(t):
        t.moveColumnAtIndex_toIndex_(2, 0)
        t.moveRowAtIndex_toIndex_(0, 2)
        t.removeColumnAtIndex_(1)
        t.removeRowAtIndex_(0)

    for name, edit in (("table", None), ("table-edited", edits)):
        data, shown = table(edit)
        save(name + ".pb.gz", data)
        print(name, shown)


def schemas():
    for name, (path, tables) in MODELS.items():
        model = NSManagedObjectModel.alloc().initWithContentsOfURL_(NSURL.fileURLWithPath_(FRAMEWORKS + path)).mutableCopy()
        for entity in model.entities():
            entity.setManagedObjectClassName_("NSManagedObject")
        with tempfile.TemporaryDirectory() as tmp:
            file = os.path.join(tmp, "x.sqlite")
            c = NSPersistentStoreCoordinator.alloc().initWithManagedObjectModel_(model)
            store, error = c.addPersistentStoreWithType_configuration_URL_options_error_(
                NSSQLiteStoreType, None, NSURL.fileURLWithPath_(file), None, None)
            if store is None:
                raise SystemExit(f"{name}: {error}")
            db = sqlite3.connect(file)
            out = []
            for t in tables:
                out += [sql.strip() + ";" for sql, in db.execute(
                    "select sql from sqlite_master where type = 'table' and name glob ? order by name", (t,))]
            if "Z_PRIMARYKEY" in tables:
                out += ["insert into Z_PRIMARYKEY values (%d, '%s', %d, 0);" % r for r in
                        db.execute("select Z_ENT, Z_NAME, Z_SUPER from Z_PRIMARYKEY")]
            (ROOT / "schemas" / (name + ".sql")).write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    (ROOT / "fixtures").mkdir(exist_ok=True)
    (ROOT / "schemas").mkdir(exist_ok=True)
    typedstreams()
    notes()
    schemas()

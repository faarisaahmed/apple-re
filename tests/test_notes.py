import random

import pytest

from apple_re.notes import cli, decode
from apple_re.notes.store import Store
from content import ATTACHMENT, INLINE, MEDIA, NOTES, thing
from helpers import Fake, database, fixture

E = " é👋"


@pytest.fixture
def source(tmp_path):
    return Fake({"notes": database(tmp_path / "NoteStore.sqlite", "notes", NOTES)})


def test_note_written_by_apple():
    text = decode.markdown(fixture("note.pb.gz"))
    assert text == """# My Title 👋

## Heading

### Sub

plain **bold** *italic* ***both*** <u>under</u> ~~gone~~ [link](<https://example.com/>)

- dot
    - nested
- dash
1. one
2. two
- [ ] todo
- [x] done

```
code()
```

> quoted

[com.apple.notes.table]

end
"""


def test_tables_written_by_apple():
    assert decode.table(fixture("table.pb.gz")) == [
        ["r0c0" + E, "r0c1" + E, "r0c2" + E], ["r1c0" + E, "", "r1c2" + E], ["r2c0" + E, "r2c1" + E, "r2c2" + E]]
    # after moving a column, moving a row, deleting a column and deleting a row
    assert decode.table(fixture("table-edited.pb.gz")) == [["r2c2" + E, "r2c1" + E], ["r0c2" + E, "r0c1" + E]]
    assert decode.table_markdown([["a|b", "c\nd"], ["*", ""]]) == "| a\\|b | c<br>d |\n| --- | --- |\n| \\* |  |"


def test_damaged_notes_raise_only_value_errors():
    import zlib
    r = random.Random(2)
    for name, read in (("note", decode.markdown), ("table", decode.table)):
        good = decode.inflate(fixture(name + ".pb.gz"))
        with pytest.raises(ValueError):
            read(b"junk")
        for _ in range(1500):
            bad = bytearray(good)
            bad[r.randrange(len(bad))] = r.randrange(256)
            try:
                read(zlib.compress(bytes(bad)))
            except ValueError:
                pass


def test_folders_locked_and_deleted(source):
    notes = {n.id: n for n in Store(source).notes}
    assert set(notes) == {"N1", "N2", "N3"}
    assert notes["N1"].folder == "Work/Plans" and notes["N1"].pinned and notes["N1"].created.year == 2023
    assert notes["N2"].locked and notes["N2"].data is None and notes["N3"].deleted


def test_export(source, tmp_path):
    out = tmp_path / "out"
    assert cli.run_export(source, out) == "2 notes (1 locked, saved as placeholders; 1 in Recently Deleted skipped)"
    text = (out / "Work/Plans/My Title 👋.md").read_text()
    assert text.startswith('---\ntitle: "My Title 👋"\ncreated: "2023-') and "| r2c2 é👋 | r2c1 é👋 |" in text
    assert "locked" in (out / "Work/Secret.md").read_text()
    assert not (out / "Recently Deleted").exists()


def test_every_kind_of_attachment(tmp_path):
    picture, drawing = tmp_path / "p.png", tmp_path / "FallbackImage.png"
    picture.write_bytes(b"1")
    drawing.write_bytes(b"22")
    rows = NOTES + [
        thing(30, MEDIA, ZIDENTIFIER="M1", ZFILENAME="cat.png", ZGENERATION1="G1"),
        thing(31, ATTACHMENT, ZIDENTIFIER="A1", ZTYPEUTI="public.png", ZMEDIA=30),
        thing(32, ATTACHMENT, ZIDENTIFIER="A2", ZTYPEUTI="com.apple.paper", ZFALLBACKIMAGEGENERATION="G2"),
        thing(33, ATTACHMENT, ZIDENTIFIER="A3", ZTYPEUTI="com.apple.notes.gallery"),
        thing(34, ATTACHMENT, ZIDENTIFIER="A4", ZTYPEUTI="public.jpeg", ZMEDIA=30, ZPARENTATTACHMENT=33),
        thing(35, ATTACHMENT, ZIDENTIFIER="A5", ZTYPEUTI="public.url", ZURLSTRING="https://a.b/c", ZTITLE="Site [1]"),
        thing(36, INLINE, ZIDENTIFIER="A6", ZTYPEUTI1="x", ZALTTEXT="#tag"),
        thing(37, MEDIA, ZIDENTIFIER="M2", ZFILENAME="gone.pdf"),
        thing(38, ATTACHMENT, ZIDENTIFIER="A7", ZTYPEUTI="com.adobe.pdf", ZMEDIA=37)]
    s = Store(Fake({"notes": database(tmp_path / "n.sqlite", "notes", rows)}, {
        "Accounts/ACC/Media/M1/G1/cat.png": picture, "Accounts/ACC/FallbackImages/A2/G2/FallbackImage.png": drawing}))

    def md(identifier, uti):
        return s.attachment(identifier, uti, lambda name, path: "files/" + name)
    assert md("A1", "public.png") == "![cat.png](<files/cat.png>)"
    assert md("A2", "com.apple.paper") == "![drawing.png](<files/drawing.png>)"
    assert md("A3", "com.apple.notes.gallery") == "![cat.png](<files/cat.png>)"
    assert md("A5", "public.url") == "[Site \\[1\\]](<https://a.b/c>)"
    assert md("A6", "com.apple.notes.inlinetextattachment.hashtag") == "#tag"
    assert "not downloaded: gone.pdf" in md("A7", "com.adobe.pdf") and "missing" in md("nope", "public.png")

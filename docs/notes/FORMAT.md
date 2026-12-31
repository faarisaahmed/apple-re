# Notes

Field numbers start from [apple_cloud_notes_parser](https://github.com/threeplanetssoftware/apple_cloud_notes_parser) and were checked against notes and tables written by Apple's NotesShared code (`tools/make_fixtures.py`).

**Body:** `ZICNOTEDATA.ZDATA` is gzipped protobuf. Path `2.3` is the note: field 2 the text, field 5 the formatting runs, whose lengths count UTF-16 units. In a run: 2 paragraph style, 5 weight (1 bold, 2 italic, 3 both), 6 underline, 7 strikethrough, 9 link, 12 attachment.

**Paragraph style:** 0 title, 1 heading, 2 subheading, 4 monospaced, 100 dotted, 101 dashed, 102 numbered, 103 checklist. Body text is style 3, and Apple writes it by *leaving the field out*, so missing must not be read as 0 (title).

**Tables** are a replicated document: a list of objects that refer to each other by position.
- Key and identity numbers count from 0.
- The root object holds `crRows`, `crColumns` and `cellColumns`.
- Order comes from the ordering list. Each identity there maps through the ordering's dictionary to the one used by the cells.
- Only identities also present in the set's own dictionary are still alive. Deleted rows and columns are not.

**Files:** `Accounts/<account>/Media/<id>/[<generation>/]<name>`; drawings have a rendered copy under `FallbackImages`.

Locked notes are encrypted with their own password and exported as placeholders.

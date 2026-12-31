# Messages

`chat.db` on a Mac and `sms.db` on an iPhone share a layout. The main tables were extracted from macOS itself; newer columns follow published parsers.

**Text.** Newer systems often leave `message.text` empty and store only `attributedBody`, a *typedstream* (NSArchiver) archive. Our decoder is in `apple_re/common/typedstream.py`, written against archives made by Apple's encoder:

| Lead byte | Meaning |
|---|---|
| `0x81`, `0x82`, `0x87` | 16, 32 or 64-bit little-endian integer follows |
| `0x83` | float or double follows, sized by its type |
| `0x84` | a new item follows (string, class or object) |
| `0x85`, `0x86` | nil, end of object |
| `0x92` and up | reference to item number `byte - 0x92` |

Run lengths count UTF-16 units. An attachment sits where the text has U+FFFC.

**Dates** are nanoseconds since 2001, or seconds in old databases.

**Reactions** are rows with `associated_message_type` 2000-2007 (added) or 3000-3007 (removed): heart, thumbs up, thumbs down, laugh, exclamation, question, emoji, sticker. `associated_message_guid` is `p:<part>/<guid>` or `bp:<guid>`.

**Edits:** `message_summary_info` is a plist; `ec` holds each part's versions and `rp` lists unsent parts. From published descriptions, not confirmed on real edits.

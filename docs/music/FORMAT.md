# Library.musicdb

Checked on one library (macOS 27.3, format 1.7.3.22, 535 songs) by comparing every song with Apple's public iTunesLibrary framework. Run `apple music verify` to repeat it on yours. Integers are little-endian.

Starting point: the [amlx](https://github.com/TwinvisPR/amlx) format notes (Windows, format 1.6.4.90). **New** marks what those notes lack or have differently.

## Envelope (`hfma`)

| Offset | Type | Meaning |
|---|---|---|
| 4 | u32 | header size (160) |
| 8 | u32 | file size |
| 16 | char[32] | format version |
| 48 | u64 | library ID. **New**: the notes say 28. The `sentinel` file holds the same bytes reversed |
| 84 | u32 | maximum number of encrypted bytes |
| 88 | i32 | UTC offset in seconds. **New** |

The payload is zlib data. Its first `min(max, length)` bytes, rounded down to 16, are AES-128-ECB with a constant key shared by every install.

## Sections

Most are `signature, u32 size`. A `boma` atom is `signature, u32 0x14, u32 size, u32 subtype` and belongs to the last item opened.

**Dates** are seconds since 1904-01-01 in *local* time; subtract the header's UTC offset (**new**). Release date is the exception and is UTC.

### Song (`itma`)

| Offset | Meaning | Checked |
|---|---|---|
| 16 u64 | persistent ID | 535/535 |
| 38 u8 | compilation | 535/535 |
| 62 u8 | like status | not checked: the framework doesn't expose it |
| 65 u8 | rating, 0 to 100 | not checked: this library has no ratings |
| 84 u32 | disc number (**new**) | 535/535 |
| 160 u32 | track number | 535/535 |
| 168 u32 | year | 535/535 |

### Song atoms

| Subtype | Contents |
|---|---|
| `0x01` | +54 u8 cloud-only (**new**), +80 f32 sample rate (**new**), +108 bitrate, +112 added, +148 modified, +160 released (**new**), +176 duration in ms, +316 size. Can repeat; the first one is live |
| `0x17` | +28 last played, +32 plays, +48 last skipped (**new**), +52 skips (**new**) |
| `0x02`-`0x06`, `0x08`, `0x0B`, `0x0C`, `0x1B` | title, album, artist, genre, kind, comment, file URL, composer, album artist |
| `0x36` | plist: `cloud-album-id`, `cloud-artist-id`, artwork token and colors (**new**) |
| `0x38` | plist: `cloud-universal-libray-id` (Apple's spelling), `redownload-params` (**new**) |

String atoms: +20 u32 encoding (1 = UTF-16LE, 2 = UTF-8), +24 u32 byte length, +36 text.

### Playlist (`lpma`)

| Where | Meaning |
|---|---|
| +16 u32 | item count |
| +30 u64, +50 u64 | persistent ID, parent ID (parent not checked: no folders here) |
| +79 u8 | nonzero for built-in playlists. Not the same numbers the framework reports |
| `0xC8`, `0xC9` | name, smart rules |
| `0xCD` | plist: `universal-library-id`, `subscribed-container-url` (**new**) |
| `0xCE` | item of the whole-library playlist, song ID at +40 |
| `0xDA` | item of any other playlist, song ID at +36 (**new**) |

## Unknown

Sections `Lsma`, `isma`, `LPma`; song atoms `0x12`, `0x2E`, `0x42`; the `0x320` and `0x1F4` ranges; where the store catalog ID lives.

# Bluetooth broadcasts

Apple manufacturer data (company 0x004C) is a list of `type, length, payload`.

**AirPods (type 0x07, 25 bytes, first byte 1).** Source: OpenPods and furiousMAC/continuity.

| Byte | Meaning |
|---|---|
| 1-2 | model, big-endian (0x1420 is AirPods Pro 2) |
| 3 | bit 0x20: which bud is reporting. In-ear bits: 0x02 and 0x08 |
| 4 | battery nibbles in tenths, 15 is unknown. Bit 0x20 set: low nibble is left; clear: high nibble is left |
| 5 | high nibble: charging bits. Low nibble: case battery |

A 17-byte form starting with 6 also appears. We don't know its layout; it may be encrypted.

**Find My (type 0x12).** Source: AirGuard. 25 bytes when away from the owner, 2 bytes when near.

| Bits of the first byte | Meaning |
|---|---|
| 4-5 | 0 Apple device, 1 AirTag, 2 other accessory, 3 AirPods |
| 6-7 | battery: full, medium, low, very low |

The next 22 bytes are part of the tracker's public key. We use them to recognize it, since macOS hides Bluetooth addresses.

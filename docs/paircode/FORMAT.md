# The code in Apple's pairing cloud

When you set up an Apple Watch or a new iPhone, it shows a swirling cloud and you point another iPhone at it. The cloud carries text, drawn as faint color noise that changes ten times a second. This is how it works, worked out from the `VisualPairing` framework in macOS 27.3.1.

`codec.py` implements this page. It draws the same message cells as Apple's code (every cell of all 32 frames, 19 texts), and the fixed waves to within rounding.

## Layers

```
text, at most 110 bytes, padded with zeros
 + CRC-32                                       114 bytes
 -> 15 random mixes of all 114 bytes            15 bytes, different in each frame
 + frame number (5 bits, lowest first)          125 bits
 + CRC-24                                       149 bits
 -> tail-biting convolutional code              924 bits
 + fixed start pattern (100 bits, in front)     1024 bits
 XOR fixed key                                  1024 bits
 -> each bit drawn in 16 scattered cells        128 x 128 cells
 + 64 fixed waves                               what the camera uses to find it
```

Bytes are sent highest bit first.

**Checksums.** Plain CRCs, starting at zero, nothing inverted.
- CRC-32: x³² + x¹⁵ + x¹³ + x¹² + x⁹ + x⁸ + x⁷ + x⁶ + x⁵ + 1
- CRC-24: x²⁴ + x²³ + x¹⁴ + x¹² + x⁸ + 1

**Mixes.** Each mixed byte is the sum of all 114 bytes, each multiplied by a random factor, in GF(256) with polynomial 0x11D. The factors come from `state = state * 214013 + 2531011`, taking bits 16-23. The state starts at the frame number and runs on through all 15 bytes. Eight different frames give 120 equations for 114 unknown bytes, so any eight normally do.

**Fewer frames.** The padding is known to be zero. A text of *n* bytes has only *n* + 4 unknown bytes, so a reader that uses this needs (n + 4) / 15 frames, rounded up. A code of up to 11 characters fits in one frame. Apple's reader waited for at least 8 in every test we ran.

**Convolutional code.** Constraint length 9, rate 1/6, polynomials 473 513 671 765 657 745 (octal), newest bit on top. It starts in the state it will end in. That gives 894 bits; 30 of them, spread evenly, are sent twice to reach 924.

**Cells.** Four 12-bit shift registers assign cells to bits. Two take turns every 64 cells in the top half, two in the bottom half. Of each value, the low 10 bits choose the bit and the next one says whether to flip it. See `cells()`.

**Waves.** 64 cosines, 0.112 high, each with a whole number of cycles across the tile and a fixed phase. Their sum is rounded to two decimals. In the spectrum of a camera picture they are 64 spots, which give size, rotation and slant; their phases give the position.

## On the screen

- value = 19 x waves + 14.25 x (+1 or -1)
- red gets +0.3, green -0.5 and blue +0.2 of it, on a 0-255 scale. The color shifts while the brightness hardly changes, so people barely notice.
- A cell is 2 x 2 pixels and the tile repeats. Frames 0-31 are shown in order, 0.1 s each.

## Earlier work

- [apple_watch_connector](https://github.com/LordixDemon/apple_watch_connector) pairs an Apple Watch with Android by scanning this cloud. Its [notes from October 2026](https://github.com/LordixDemon/apple_watch_connector/blob/main/docs/live-20261006-optical-pairing/RESULT.md) already describe the header, mask, convolutional code, both checksums and the GF(256) mixes. We found it after finishing ours and used none of it. For the step from camera picture to bits it runs Apple's own firmware code, and says its portable version isn't finished.
- [VisualPairingHack](https://github.com/insidegui/VisualPairingHack) calls Apple's framework to show and scan text.
- Apple's patent [US 9,022,291](https://patents.google.com/patent/US9022291B1/en) covers the general idea of hiding a label in color changes.

What we haven't seen elsewhere: a complete reader that needs none of Apple's code, a generator whose clouds Apple's reader accepts, and reading short texts from fewer than eight frames.

## What we don't know

- Whether this reads a real Apple Watch. The notes above say its text holds a 32-byte key plus version details. That is too long for one frame, so expect about eight. **A real cloud contains a pairing secret: don't share pictures of one while setup is open.**
- Colors other than the default, and the framework's `flags`.

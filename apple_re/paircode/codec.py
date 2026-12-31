"""The code hidden in Apple's pairing cloud: text <-> frames. Pure Python, no Apple code.

text -> 110 bytes + CRC-32 -> per frame: 15 random mixes over GF(256) -> frame number + mixes + CRC-24
     -> tail-biting convolutional code -> 1024 bits, scrambled -> 128 x 128 tile of +1/-1, plus 64 fixed waves
"""
import math
from functools import lru_cache

SIZE = 128                  # the tile is SIZE x SIZE cells and repeats in both directions
FRAMES = 32
MAX_BYTES = 110
MESSAGE_BYTES = MAX_BYTES + 4
MIXES = 15                  # mixed bytes carried by one frame
PACKET_BITS = 5 + 8 * MIXES
CODED_BITS = 924
MEMORY = 9                  # constraint length of the convolutional code
POLYNOMIALS = (0o473, 0o513, 0o671, 0o765, 0o657, 0o745)
CRC24 = (0, 8, 12, 14, 23)
CRC32 = (0, 5, 6, 7, 8, 9, 12, 13, 15)
FIXED = tuple(0x3fffffe00000003ffe000 >> (99 - i) & 1 for i in range(100))      # start of every frame
KEY = tuple(int(
    "68b6c8ebb21b7690792c8bf1b632b8d1bc38408040ddf7a78b39ef2b687e5b9928ad9bebe4c4915d3276c989713faeae"
    "b955c7cdec5e46b4a1afb1c22cfa4ac9be15fda969c8854d5cb82a665a69a75c0d48b98c823d43ffe43cfb6152f3883f"
    "acaa10e687ecc16f437966b6862f6f077033f73d848412eda21f3f6c5c8b2815", 16) >> (1023 - i) & 1 for i in range(1024))

# The waves a reader uses to find the tile: cycles across the tile (x, y) and phase in 1/65536 turns.
# Each line gives two waves: (x, y) and (-x, y).
WAVE_HEIGHT = 0.112
_WAVES = (
    (4, 50, 27697, 1787), (4, 30, 6, 8274), (6, 34, -15118, 12461), (6, 22, -8074, 13474),
    (9, 28, -30114, 15792), (9, 40, 3700, 9363), (11, 24, -15031, 20681), (16, 31, 20171, 20315),
    (15, 37, 3416, 26517), (18, 14, 25621, 15465), (19, 23, -23927, 3784), (17, 45, -22153, 9158),
    (22, 8, 6757, 4274), (21, 27, -30253, 18815), (21, 33, -1036, 10745), (22, 38, 5387, 24169),
    (26, 15, -14306, 14126), (26, 26, -23291, 6578), (30, 14, -17700, 26665), (31, 20, 6198, 25828),
    (29, 32, 14160, 11609), (32, 7, -629, 18578), (33, 28, 1481, 29171), (32, 46, -20017, 14210),
    (36, 33, 15304, 5515), (38, 12, -20268, 15969), (39, 16, 29282, 26789), (42, 5, -19281, 11659),
    (45, 8, 26241, 9941), (42, 22, 16309, 1341), (48, 13, -4211, 26855), (45, 32, 22629, 10960))
WAVES = tuple(w for x, y, a, b in _WAVES for w in ((x, y, 2 * math.pi * a / 65536), (-x, y, 2 * math.pi * b / 65536)))

# How a cell is drawn: added to the picture's red, green and blue (0-255), so that brightness hardly changes.
WAVE_STRENGTH = 19.0
BIT_STRENGTH = 14.25
COLOR = (0.3, -0.5, 0.2)


def _field():
    exp, log, x = [0] * 510, [0] * 256, 1
    for i in range(255):
        exp[i] = exp[i + 255] = x
        log[x] = i
        x = x << 1 ^ (0x11d if x & 0x80 else 0)
    return exp, log


EXP, LOG = _field()


def multiply(a, b):
    return EXP[LOG[a] + LOG[b]] if a and b else 0


def _crc(bits, taps, size):
    taps = sum(1 << t for t in taps)
    top, mask, r = 1 << size - 1, (1 << size) - 1, 0
    for bit in list(bits) + [0] * size:
        r = ((r << 1 & mask) | bit) ^ (taps if r & top else 0)
    return [r >> i & 1 for i in range(size - 1, -1, -1)]


def to_bits(data):
    return [b >> i & 1 for b in data for i in range(7, -1, -1)]


def to_bytes(bits):
    return bytes(sum(bit << 7 - j for j, bit in enumerate(bits[i:i + 8])) for i in range(0, len(bits), 8))


def message(text):
    data = text.encode() if isinstance(text, str) else bytes(text)
    if len(data) > MAX_BYTES:
        raise ValueError(f"the text is {len(data)} bytes; a pairing code holds at most {MAX_BYTES}")
    if not data:
        raise ValueError("there is no text to hide")
    if b"\0" in data:
        raise ValueError("the text can't contain a zero byte: that marks its end")
    data = data.ljust(MAX_BYTES, b"\0")
    return data + to_bytes(_crc(to_bits(data), CRC32, 32))


@lru_cache(maxsize=None)
def mixing(frame):
    """MIXES rows of MESSAGE_BYTES factors, from the classic 214013/2531011 random generator."""
    state, rows = frame, []
    for _ in range(MIXES):
        row = []
        for _ in range(MESSAGE_BYTES):
            state = (state * 214013 + 2531011) & 0xffffffff
            row.append(state >> 16 & 0xff)
        rows.append(tuple(row))
    return tuple(rows)


def packet(data, frame):
    """The 149 bits one frame carries: its number, the mixed bytes, and a checksum."""
    mixed = []
    for row in mixing(frame):
        value = 0
        for factor, byte in zip(row, data):
            value ^= multiply(factor, byte)
        mixed.append(value)
    bits = [frame >> i & 1 for i in range(5)] + to_bits(mixed)
    return bits + _crc(bits, CRC24, 24)


def open_packet(bits):
    """(frame number, mixed bytes), or None if the checksum is wrong."""
    body = list(bits[:PACKET_BITS])
    if _crc(body, CRC24, 24) != list(bits[PACKET_BITS:]):
        return None
    return sum(bit << i for i, bit in enumerate(body[:5])), to_bytes(body[5:])


@lru_cache(maxsize=None)
def repeats(count=PACKET_BITS + 24):
    """How often each coded bit is sent: once, with the few left-over places spread out evenly."""
    total = CODED_BITS // count * count
    step = ((CODED_BITS << 16) + 0x8000 - (total << 16)) // total
    out, acc = [], 0
    for _ in range(total):
        twice = acc >= 0x10000
        acc += step - (0x10000 if twice else 0)
        out.append(2 if twice else 1)
    out[-1] += CODED_BITS - sum(out)
    return tuple(out)


def convolve(bits):
    state = 0
    for bit in bits[:-MEMORY - 1:-1]:           # start where the end will finish, so there is no seam
        state = state << 1 | bit
    out, times = [], iter(repeats(len(bits)))
    for bit in bits:
        state = bit << MEMORY - 1 | state >> 1
        for poly in POLYNOMIALS:
            out += [bin(state & poly).count("1") & 1] * next(times)
    return out


@lru_cache(maxsize=None)
def cells():
    """For each cell of the tile, row by row: (which of the 1024 bits it shows, whether it is flipped)."""
    states, taps = [0xfff, 0x920, 0x958, 0x124], (0x1053, 0x120d, 0x10d1, 0x1407)
    out, half = [(0, 0)] * (SIZE * SIZE), SIZE * SIZE // 2
    for i in range(1, SIZE * SIZE - 1):
        if i in (half - 1, half):
            continue
        r = (i >> 6 & 1) + (2 if i > half else 0)
        value = states[r] >> 1
        states[r] <<= 1
        if states[r] & 0x1000:
            states[r] ^= taps[r]
        out[i] = value & 1023, value >> 10
    return tuple(out)


def tile(data, frame):
    """The +1/-1 cells of one frame, row by row."""
    bits = [a ^ b for a, b in zip(FIXED + tuple(convolve(packet(data, frame))), KEY)]
    return [-1 if bits[index] ^ flip else 1 for index, flip in cells()]


@lru_cache(maxsize=None)
def waves():
    """The fixed waves, row by row."""
    angle = 2 * math.pi / SIZE
    cosine = [math.cos(angle * i) for i in range(SIZE)]
    sine = [math.sin(angle * i) for i in range(SIZE)]
    parts = [(x, y, WAVE_HEIGHT * math.cos(p), WAVE_HEIGHT * math.sin(p)) for x, y, p in WAVES]
    out = []
    for row in range(SIZE):
        for col in range(SIZE):
            total = 0.0
            for x, y, c, s in parts:
                i = (x * col + y * row) % SIZE
                total += c * cosine[i] - s * sine[i]
            out.append(round(total, 2))
    return tuple(out)


def frames(text):
    """All 32 frames: for each, SIZE*SIZE values to add to the picture, scaled by COLOR (0-255 range)."""
    data = message(text)
    base = [WAVE_STRENGTH * w for w in waves()]
    return [[w + BIT_STRENGTH * b for w, b in zip(base, tile(data, n))] for n in range(FRAMES)]


class Collector:
    """Puts frames back together, in any order. Short texts need fewer frames."""

    def __init__(self):
        self.packets = {}

    def add(self, frame, mixed):
        """Add one frame. Returns the text (bytes) once it is certain, otherwise None."""
        if self.packets.get(frame, mixed) != mixed:
            self.packets = {}                   # the code on the screen changed
        self.packets[frame] = mixed
        found = self.solve()
        if found is None and MIXES * len(self.packets) >= MESSAGE_BYTES + MIXES:
            self.packets = {frame: mixed}       # frames of two different codes got mixed
        return found

    def solve(self):
        # Unused places in the text are zero, so with k unknown bytes about k/15 frames are enough.
        rows = [[*row, value] for n, mixed in self.packets.items() for row, value in zip(mixing(n), mixed)]
        checksum = range(MAX_BYTES, MESSAGE_BYTES)
        done = 0
        for column in checksum:
            if not _eliminate(rows, done, column):
                return None
            done += 1
        for length in range(1, MAX_BYTES + 1):              # never empty: a blank picture could pass for that
            if not _eliminate(rows, done, length - 1):
                return None
            done += 1
            if len(rows) < done or any(row[-1] for row in rows[done:]):
                continue
            text = bytes(rows[4 + i][-1] for i in range(length))
            if b"\0" not in text and message(text)[MAX_BYTES:] == bytes(rows[i][-1] for i in range(4)):
                return text
        return None


def _eliminate(rows, done, column):
    """One step of Gauss-Jordan elimination over GF(256)."""
    pivot = next((i for i in range(done, len(rows)) if rows[i][column]), None)
    if pivot is None:
        return False
    rows[done], rows[pivot] = rows[pivot], rows[done]
    scale = 255 - LOG[rows[done][column]]
    top = rows[done] = [EXP[LOG[v] + scale] if v else 0 for v in rows[done]]
    for i, row in enumerate(rows):
        if i != done and row[column]:
            f = LOG[row[column]]
            rows[i] = [v ^ EXP[LOG[t] + f] if t else v for v, t in zip(row, top)]
    return True

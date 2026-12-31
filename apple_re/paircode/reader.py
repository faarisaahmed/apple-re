"""Finds the hidden code in a camera picture and reads it. Needs numpy.

1. The fixed waves show up as 64 spots in the picture's spectrum: their layout gives size, rotation and slant.
2. Their phases give the position; checking small patches gives the perspective.
3. The picture is flattened into cells, the 16 cells of each bit are added up, and the errors are corrected.
"""
from functools import lru_cache

import numpy as np

from . import codec

SIZE = codec.SIZE
WINDOW = 512
CELL_RANGE = (1.3, 9.0)             # size of one cell in picture pixels that we look for
K = np.array([(x, y) for x, y, _ in codec.WAVES], float)
PHASE = np.array([p for _, _, p in codec.WAVES])
INDEX = np.array([i for i, _ in codec.cells()])
SIGN = np.array([1 - 2 * f for _, f in codec.cells()], float)
KEY = np.array(codec.KEY)
FIXED = np.array(codec.FIXED)


def signal(rgb):
    """The colour direction the code is drawn in. Grey, whatever its brightness, gives zero."""
    s = np.asarray(rgb, np.float32)[..., :3] @ np.array(codec.COLOR, np.float32)
    return s - _blur(s, 9)


def _blur(a, r):
    for axis in (0, 1):
        pad = [(r + 1, r) if i == axis else (0, 0) for i in (0, 1)]
        c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
        n = 2 * r + 1
        a = (np.take(c, range(n, c.shape[axis]), axis) - np.take(c, range(c.shape[axis] - n), axis)) / n
    return a.astype(np.float32)


@lru_cache(maxsize=8)
def _layouts(squash, slant):
    """Where the 64 spots fall in the spectrum for every size and rotation, for one amount of slant."""
    sizes = np.geomspace(*CELL_RANGE, 170)
    turns = np.radians(np.arange(0, 180, 0.6))
    c, s = np.cos(slant), np.sin(slant)
    stretch = np.array([[c, -s], [s, c]]) @ np.diag([1 / squash, 1]) @ np.array([[c, s], [-s, c]])
    rot = np.array([[np.cos(turns), -np.sin(turns)], [np.sin(turns), np.cos(turns)]]).transpose(2, 0, 1)
    maps = np.einsum("ij,tjk->tik", stretch, rot)[None] / sizes[:, None, None, None] / SIZE
    maps = maps.reshape(-1, 2, 2)
    spots = np.rint(maps @ K.T * WINDOW).astype(np.int32)
    inside = (np.abs(spots) < WINDOW // 2 - 1).all(1)
    flat = (spots[:, 1] % WINDOW) * WINDOW + spots[:, 0] % WINDOW
    return maps, np.where(inside, flat, 0).astype(np.int32), inside


def _spectrum(patch):
    w = np.hanning(WINDOW).astype(np.float32)
    f = np.abs(np.fft.fft2(patch * w[:, None] * w[None]))
    level = np.fft.fftshift(f)                              # compare each spot with its surroundings
    level = np.fft.ifftshift(_blur(level, 8)) + 1e-6
    f = np.minimum(f / level, 6)
    f[:4, :4] = f[-3:, :4] = f[:4, -3:] = f[-3:, -3:] = 0
    wide = np.maximum.reduce([np.roll(f, (y, x), (0, 1)) for y in (-1, 0, 1) for x in (-1, 0, 1)])
    return f, wide.astype(np.float32)


def _best_layout(wide, squash=1.0, slant=0.0):
    maps, flat, inside = _layouts(squash, slant)
    score = (wide.ravel()[flat] * inside).mean(1)
    i = int(score.argmax())
    return float(score[i]), maps[i]


def _sharpen(f, a):
    """Moves the layout onto the exact spots."""
    for radius in (3, 2, 2, 1, 1):
        want = K @ a.T * WINDOW
        ok = (np.abs(want) < WINDOW // 2 - radius - 2).all(1)
        around = np.arange(-radius, radius + 1)
        x, y = np.rint(want[:, 0]).astype(int), np.rint(want[:, 1]).astype(int)
        box = f[(y[:, None, None] + around[None, :, None]) % WINDOW, (x[:, None, None] + around[None, None, :]) % WINDOW]
        box = np.maximum(box - 1.2, 0) ** 2
        mass = box.sum((1, 2))
        ok &= mass > 0
        if ok.sum() < 12:
            return a
        gx = (box * around[None, None, :]).sum((1, 2))[ok] / mass[ok] + x[ok]
        gy = (box * around[None, :, None]).sum((1, 2))[ok] / mass[ok] + y[ok]
        w = np.sqrt(np.minimum(mass[ok], 40))[:, None]
        a = np.linalg.lstsq(K[ok] * w, np.stack([gx, gy], 1) * w / WINDOW, rcond=None)[0].T
    return a


def _waves_at(patch, a, origin):
    """Strength and phase of each wave in the picture."""
    f = K @ a.T
    h, w = patch.shape
    ex = np.exp(-2j * np.pi * np.outer(f[:, 0], np.arange(w) + origin[0])) * np.hanning(w)
    ey = np.exp(-2j * np.pi * np.outer(f[:, 1], np.arange(h) + origin[1])) * np.hanning(h)
    return np.einsum("ky,kx,yx->k", ey, ex, patch, optimize=True)


def _position(z):
    """The shift of the tile, in cells, that lines all waves up, and how well they agree (0 to 1)."""
    fine = 4
    grid = np.zeros((SIZE * fine, SIZE * fine), complex)
    unit = z / (np.abs(z) + 1e-9) * np.exp(-1j * PHASE)
    grid[K[:, 1].astype(int) % (SIZE * fine), K[:, 0].astype(int) % (SIZE * fine)] = unit
    m = np.fft.fft2(grid).real / len(K)                     # exp(-2 pi i k.shift / 128)
    y, x = np.unravel_index(m.argmax(), m.shape)
    return np.array([x, y]) / fine, float(m[y, x])


def _sample(s, h, cols, rows, smooth):
    """Picture values at cell positions, averaged over each cell."""
    offsets = (np.arange(smooth) + 0.5) / smooth - 0.5
    total = 0
    for dy in offsets:
        for dx in offsets:
            x, y = cols + dx, rows + dy
            w = h[2, 0] * x + h[2, 1] * y + h[2, 2]
            px, py = (h[0, 0] * x + h[0, 1] * y + h[0, 2]) / w, (h[1, 0] * x + h[1, 1] * y + h[1, 2]) / w
            x0, y0 = np.floor(px).astype(int), np.floor(py).astype(int)
            fx, fy = px - x0, py - y0
            ok = (x0 >= 0) & (y0 >= 0) & (x0 < s.shape[1] - 1) & (y0 < s.shape[0] - 1) & (w > 0)
            x0, y0 = np.where(ok, x0, 0), np.where(ok, y0, 0)
            v = (s[y0, x0] * (1 - fx) + s[y0, x0 + 1] * fx) * (1 - fy) + (s[y0 + 1, x0] * (1 - fx) + s[y0 + 1, x0 + 1] * fx) * fy
            total = total + np.where(ok, v, np.nan)
    return total / smooth ** 2


def _homography(cell, pixel, weight):
    """Least-squares perspective map from cells to pixels."""
    c0, p0 = cell.mean(0), pixel.mean(0)
    cs, ps = np.abs(cell - c0).mean() + 1e-9, np.abs(pixel - p0).mean() + 1e-9
    (x, y), (u, v) = ((cell - c0) / cs).T, ((pixel - p0) / ps).T
    one, zero = np.ones_like(x), np.zeros_like(x)
    rows = np.concatenate([np.stack([x, y, one, zero, zero, zero, -u * x, -u * y], 1),
                           np.stack([zero, zero, zero, x, y, one, -v * x, -v * y], 1)])
    w = np.concatenate([weight, weight])
    sol = np.linalg.lstsq(rows * w[:, None], np.concatenate([u, v]) * w, rcond=None)[0]
    m = np.append(sol, 1).reshape(3, 3)
    return np.array([[ps, 0, p0[0]], [0, ps, p0[1]], [0, 0, 1]]) @ m @ np.array([[1 / cs, 0, -c0[0] / cs], [0, 1 / cs, -c0[1] / cs], [0, 0, 1]])


def _project(h, points):
    q = np.c_[points, np.ones(len(points))] @ h.T
    return q[:, :2] / q[:, 2:]


PATCH = 32
_edge = np.hanning(PATCH + 2)[1:-1]


def _patches(cells):
    """For each patch of cells: how far it is from where it should be, and how clearly the waves show."""
    fine = 4
    centres, shifts, quality = [], [], []
    base = np.arange(PATCH)
    ex = np.exp(-2j * np.pi * np.outer(K[:, 0], base) / SIZE) * _edge
    ey = np.exp(-2j * np.pi * np.outer(K[:, 1], base) / SIZE) * _edge
    reach = np.arange(-3, 3 + 1e-9, 1 / fine)
    sx = np.exp(-2j * np.pi * np.outer(reach, K[:, 0]) / SIZE)
    sy = np.exp(-2j * np.pi * np.outer(reach, K[:, 1]) / SIZE)
    for r in range(0, cells.shape[0] - PATCH + 1, PATCH // 2):
        for c in range(0, cells.shape[1] - PATCH + 1, PATCH // 2):
            p = cells[r:r + PATCH, c:c + PATCH]
            bad = np.isnan(p)
            if bad.mean() > 0.2:
                continue
            p = np.where(bad, 0, p)
            z = ((ey @ p) * ex).sum(1) * np.exp(-1j * PHASE)
            z = z / (np.sqrt((np.abs(z) ** 2).mean()) + 1e-9)
            here = np.exp(-2j * np.pi * (K[:, 0] * c + K[:, 1] * r) / SIZE)
            m = np.einsum("yk,xk,k->yx", sy.conj(), sx.conj(), z * here).real / len(K)
            y, x = np.unravel_index(m.argmax(), m.shape)
            centres.append((c + PATCH / 2 - 0.5, r + PATCH / 2 - 0.5))
            shifts.append((_peak(m[y], x) / fine - 3, _peak(m[:, x], y) / fine - 3))
            quality.append(m[y, x])
    return np.array(centres), np.array(shifts), np.array(quality)


def _peak(line, i):
    if 0 < i < len(line) - 1:
        a, b, c = line[i - 1:i + 2]
        if a + c < 2 * b:
            return i + (a - c) / (2 * (a - 2 * b + c))
    return float(i)


SPAN = 256                          # cells looked at in each direction
FOUND = 0.35                        # waves this well aligned are really there


def _flatten(s, a, centre, shift):
    """Follows the perspective outwards from the middle and returns the picture as cells."""
    m = np.linalg.inv(a * SIZE).T                           # how far one cell reaches, in pixels
    h = np.eye(3)
    h[:2, :2] = m
    middle = np.linalg.solve(m, np.asarray(centre, float)) + shift
    start = np.floor((middle - SPAN / 2) / SIZE) * SIZE
    h[:2, 2] = m @ (start - shift)
    size = np.sqrt(abs(np.linalg.det(m)))
    smooth = int(np.clip(np.ceil(size), 1, 4))
    cols, rows = np.meshgrid(np.arange(SPAN + SIZE, dtype=float), np.arange(SPAN + SIZE, dtype=float))
    cells, score = None, 0
    for reach in (40, 70, 110, 200, 400, 400):
        cells = _sample(s, h, cols, rows, 1)                # rough is enough while still lining up
        centres, shifts, quality = _patches(cells)
        if not len(centres):
            return None, 0, h
        away = np.abs(centres - (middle - start)).max(1)
        good = (quality > 0.3) & (away < reach) & (np.abs(shifts) < 2.9).all(1)
        if good.sum() < 6:
            if reach < 110:
                continue
            break
        h = _homography(centres[good], _project(h, centres[good] + shifts[good]), quality[good])
        score = float(np.sort(quality)[-8:].mean())
    cells = _sample(s, h, cols, rows, smooth)
    return cells, score, h


def _soft_bits(cells):
    """Adds up all the cells that show the same bit."""
    centres, _, quality = _patches(cells)
    trust = np.zeros_like(cells)
    count = np.zeros_like(cells) + 1e-9
    for (x, y), q in zip(centres, quality):
        r, c = int(y - PATCH / 2 + 1), int(x - PATCH / 2 + 1)
        trust[r:r + PATCH, c:c + PATCH] += max(q - 0.15, 0) ** 2
        count[r:r + PATCH, c:c + PATCH] += 1
    trust = np.where(np.isnan(cells), 0, trust / count)
    v = np.nan_to_num(cells)
    spread = np.sqrt(np.maximum(_blur((v * v).astype(np.float32), 8), 0)) + 1e-3
    v = np.clip(v / spread, -2.5, 2.5) * trust
    folded = v.reshape(v.shape[0] // SIZE, SIZE, v.shape[1] // SIZE, SIZE).sum((0, 2))
    n = trust.reshape(trust.shape[0] // SIZE, SIZE, trust.shape[1] // SIZE, SIZE).sum((0, 2))
    folded = folded - (folded * WAVE_TILE).sum() / (n * WAVE_TILE ** 2).sum().clip(1e-9) * n * WAVE_TILE
    bits = np.bincount(INDEX, folded.ravel() * SIGN, 1024)      # positive means 0 after unscrambling
    return bits * (1 - 2 * KEY)


WAVE_TILE = np.array(codec.waves()).reshape(SIZE, SIZE)


@lru_cache(maxsize=1)
def _trellis():
    states = np.arange(256)
    out = np.empty((256, 2, 6))
    for bit in (0, 1):
        full = bit << 8 | states
        for j, poly in enumerate(codec.POLYNOMIALS):
            out[:, bit, j] = [1 - 2 * (bin(v & poly).count("1") & 1) for v in full]
    # the new state is full >> 1, so state n is reached from (n << 1 & 255) and the same + 1, with bit n >> 7
    before = np.stack([(states << 1) & 255, (states << 1 & 255) | 1], 1)
    return out, before, states >> 7


def _correct(soft):
    """Most likely 149 bits behind the received values (Viterbi, going round the loop three times)."""
    count = codec.PACKET_BITS + 24
    summed = np.add.reduceat(soft, np.r_[0, np.cumsum(codec.repeats())[:-1]]).reshape(count, 6)
    out, before, bit = _trellis()
    gain = np.einsum("nj,sbj->nsb", summed, out)
    gain = gain[:, before, bit[:, None]]                    # step, new state, which of the two old states
    score = np.zeros(256)
    choice = np.empty((3 * count, 256), np.int8)
    every = np.arange(256)
    for step in range(3 * count):
        options = score[before] + gain[step % count]
        choice[step] = pick = options.argmax(1)
        score = options[every, pick]
        score -= score.max()
    state, bits = int(score.argmax()), np.empty(3 * count, int)
    for step in range(3 * count - 1, -1, -1):
        bits[step] = state >> 7
        state = before[state, choice[step, state]]
    return bits[count:2 * count].tolist()


class Found:
    """Where a code is in the picture, and what its frame says (packet is None if it couldn't be read)."""

    def __init__(self, packet, score, layout):
        self.packet, self.score, self.layout = packet, score, layout


def _spots(shape):
    h, w = shape
    ys = np.unique(np.linspace(0, h - WINDOW, max(1, int(np.ceil((h - WINDOW) / 256)) + 1)).astype(int))
    xs = np.unique(np.linspace(0, w - WINDOW, max(1, int(np.ceil((w - WINDOW) / 256)) + 1)).astype(int))
    return sorted(((x, y) for y in ys for x in xs), key=lambda p: abs(p[0] + WINDOW / 2 - w / 2) + abs(p[1] + WINDOW / 2 - h / 2))


SLANTS = [(q, np.radians(d)) for q in (0.88, 0.76) for d in range(0, 180, 30)]


def read(rgb, hint=None, thorough=True):
    """Looks for a code in one picture (height x width x 3). hint: the Found of the frame before."""
    s = signal(rgb)
    if min(s.shape) < WINDOW:
        s = np.pad(s, [(0, max(0, WINDOW - n)) for n in s.shape])
    places = _spots(s.shape)
    if hint is not None:
        near = tuple(int(np.clip(c - WINDOW / 2, 0, n - WINDOW)) for c, n in zip(hint.layout[1], s.shape[::-1]))
        found = _try(s, near, _spectrum(s[near[1]:near[1] + WINDOW, near[0]:near[0] + WINDOW])[0], hint.layout[0])
        if found and found.packet:
            return found
    options = []
    for x, y in places:
        f, wide = _spectrum(s[y:y + WINDOW, x:x + WINDOW])
        score, a = _best_layout(wide)
        options.append((score, (x, y), f, wide, a))
    options.sort(key=lambda o: -o[0])
    best = None
    for score, place, f, wide, a in options[:3]:
        found = _try(s, place, f, a)
        if found and found.packet:
            return found
        best = found or best
    if thorough:
        for score, place, f, wide, a in options[:2]:
            slanted = sorted((_best_layout(wide, *slant) for slant in SLANTS), key=lambda o: -o[0])
            for score, a in slanted[:2]:
                found = _try(s, place, f, a)
                if found and found.packet:
                    return found
                best = best or found
    return best


def _try(s, place, f, a):
    x, y = place
    a = _sharpen(f, a)
    if not np.isfinite(a).all() or abs(np.linalg.det(a)) < 1e-9:
        return None
    patch = s[y:y + WINDOW, x:x + WINDOW]
    z = _waves_at(patch, a, (x, y))
    (one, agree), (two, agree2) = _position(z), _position(z.conj())     # a picture can't tell a wave from its reverse
    if agree2 > agree:
        a, one, agree = -a, two, agree2
    if agree < FOUND:
        return None
    centre = (x + WINDOW / 2, y + WINDOW / 2)
    cells, score, h = _flatten(s, a, centre, one)
    layout = (a, centre)
    if cells is None:
        return Found(None, agree, layout)
    soft = _soft_bits(cells)
    if (np.sign(soft[:100]) == 1 - 2 * FIXED).mean() < 0.55:
        return Found(None, score, layout)
    return Found(codec.open_packet(_correct(soft[100:])), score, layout)

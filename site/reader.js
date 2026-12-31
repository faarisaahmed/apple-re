// Finds the hidden code in a camera picture and reads it. Port of apple_re/paircode/reader.py.
import { CELLS, FIXED, KEY, POLYNOMIALS, REPEATS, SIZE, WAVES, WAVE_TILE, openPacket, parity } from "./codec.js";

const N = 512, K = WAVES.length, TAU = 2 * Math.PI, FOUND = 0.35;
const kx = Float64Array.from(WAVES, w => w[0]), ky = Float64Array.from(WAVES, w => w[1]);
const phaseCos = Float64Array.from(WAVES, w => Math.cos(w[2])), phaseSin = Float64Array.from(WAVES, w => Math.sin(w[2]));
const HANN = Float64Array.from({ length: N }, (_, i) => 0.5 - 0.5 * Math.cos(TAU * i / (N - 1)));
const mod = (v, n) => (v % n + n) % n;

// ---- small tools ----

const twiddleCos = Float64Array.from({ length: N / 2 }, (_, i) => Math.cos(TAU * i / N));
const twiddleSin = Float64Array.from({ length: N / 2 }, (_, i) => -Math.sin(TAU * i / N));
const reversed = Uint16Array.from({ length: N }, (_, i) => { let r = 0; for (let b = 0; b < 9; b++) r |= (i >> b & 1) << 8 - b; return r; });
const lineRe = new Float64Array(N), lineIm = new Float64Array(N);

function fftLine(re, im, start, stride) {
  for (let i = 0; i < N; i++) { const j = start + reversed[i] * stride; lineRe[i] = re[j]; lineIm[i] = im[j]; }
  for (let size = 2; size <= N; size *= 2) {
    const half = size / 2, step = N / size;
    for (let k = 0; k < half; k++) {
      const c = twiddleCos[k * step], s = twiddleSin[k * step];
      for (let a = k; a < N; a += size) {
        const b = a + half, x = lineRe[b] * c - lineIm[b] * s, y = lineRe[b] * s + lineIm[b] * c;
        lineRe[b] = lineRe[a] - x; lineIm[b] = lineIm[a] - y; lineRe[a] += x; lineIm[a] += y;
      }
    }
  }
  for (let i = 0; i < N; i++) { re[start + i * stride] = lineRe[i]; im[start + i * stride] = lineIm[i]; }
}

function fft2(re, im) {
  for (let y = 0; y < N; y++) fftLine(re, im, y * N, 1);
  for (let x = 0; x < N; x++) fftLine(re, im, x, N);
}

// Average over (2r+1) x (2r+1). Past the border: repeat the edge, or wrap around.
function blur(a, w, h, r, wrap) {
  const mid = new Float32Array(w * h), out = new Float32Array(w * h), n = 2 * r + 1;
  const at = wrap ? mod : (i, size) => Math.min(Math.max(i, 0), size - 1);
  for (let y = 0; y < h; y++) {
    let sum = 0;
    for (let i = -r; i <= r; i++) sum += a[y * w + at(i, w)];
    for (let x = 0; x < w; x++) { mid[y * w + x] = sum / n; sum += a[y * w + at(x + r + 1, w)] - a[y * w + at(x - r, w)]; }
  }
  const sums = new Float64Array(w);
  for (let i = -r; i <= r; i++) for (let x = 0, o = at(i, h) * w; x < w; x++) sums[x] += mid[o + x];
  for (let y = 0; y < h; y++) {
    const next = at(y + r + 1, h) * w, old = at(y - r, h) * w;
    for (let x = 0; x < w; x++) { out[y * w + x] = sums[x] / n; sums[x] += mid[next + x] - mid[old + x]; }
  }
  return out;
}

function solve(m, v) {                                  // Gaussian elimination
  const n = v.length;
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(m[r][c]) > Math.abs(m[p][c])) p = r;
    if (Math.abs(m[p][c]) < 1e-12) return null;
    [m[c], m[p]] = [m[p], m[c]]; [v[c], v[p]] = [v[p], v[c]];
    for (let r = c + 1; r < n; r++) {
      const f = m[r][c] / m[c][c];
      for (let k = c; k < n; k++) m[r][k] -= f * m[c][k];
      v[r] -= f * v[c];
    }
  }
  for (let c = n - 1; c >= 0; c--) {
    for (let k = c + 1; k < n; k++) v[c] -= m[c][k] * v[k];
    v[c] /= m[c][c];
  }
  return v;
}

const times = (a, b) => [0, 1, 2].map(r => [0, 1, 2].map(c => a[r][0] * b[0][c] + a[r][1] * b[1][c] + a[r][2] * b[2][c]));

// ---- 1. size, rotation and slant ----

// The colour direction the code is drawn in. Grey gives zero, whatever its brightness.
function signal(rgba, w, h) {
  const W = Math.max(w, N), H = Math.max(h, N), s = new Float32Array(W * H);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = (y * w + x) * 4;
    s[y * W + x] = 0.3 * rgba[i] - 0.5 * rgba[i + 1] + 0.2 * rgba[i + 2];
  }
  const low = blur(s, W, H, 9);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) s[y * W + x] -= low[y * W + x];
  return { s, w: W, h: H };
}

function spectrum({ s, w }, x0, y0) {
  const re = new Float64Array(N * N), im = new Float64Array(N * N), f = new Float32Array(N * N);
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) re[y * N + x] = s[(y + y0) * w + x + x0] * HANN[y] * HANN[x];
  fft2(re, im);
  for (let i = 0; i < f.length; i++) f[i] = Math.hypot(re[i], im[i]);
  const level = blur(f, N, N, 8, true);
  for (let i = 0; i < f.length; i++) f[i] = Math.min(f[i] / (level[i] + 1e-6), 6);
  for (let y = -3; y < 4; y++) for (let x = -3; x < 4; x++) f[mod(y, N) * N + mod(x, N)] = 0;
  const rows = new Float32Array(N * N), wide = new Float32Array(N * N), m = N - 1;
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) rows[y * N + x] = Math.max(f[y * N + (x - 1 & m)], f[y * N + x], f[y * N + (x + 1 & m)]);
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) wide[y * N + x] = Math.max(rows[(y - 1 & m) * N + x], rows[y * N + x], rows[(y + 1 & m) * N + x]);
  return { f, wide };
}

const SCALES = Float64Array.from({ length: 170 }, (_, i) => N / (SIZE * 1.3 * (9 / 1.3) ** (i / 169)));

// a maps waves per tile to cycles per pixel: [a00, a01, a10, a11]
function bestLayout(wide, squash = 1, slant = 0) {
  const c = Math.cos(slant), s = Math.sin(slant), q = 1 / squash;
  const m00 = q * c * c + s * s, m01 = (q - 1) * c * s, m11 = q * s * s + c * c;
  const x = new Float64Array(K), y = new Float64Array(K);
  let best = { score: -1, a: null };
  for (let t = 0; t < 300; t++) {
    const turn = t * 0.6 * Math.PI / 180, ct = Math.cos(turn), st = Math.sin(turn);
    const a = [m00 * ct + m01 * st, -m00 * st + m01 * ct, m01 * ct + m11 * st, -m01 * st + m11 * ct];
    for (let k = 0; k < K; k++) { x[k] = a[0] * kx[k] + a[1] * ky[k]; y[k] = a[2] * kx[k] + a[3] * ky[k]; }
    for (let i = 0; i < SCALES.length; i++) {
      const scale = SCALES[i];
      let sum = 0;
      for (let k = 0; k < K; k++) {
        const px = Math.round(x[k] * scale), py = Math.round(y[k] * scale);
        if (px > -255 && px < 255 && py > -255 && py < 255) sum += wide[(py & 511) << 9 | px & 511];
      }
      if (sum > best.score) best = { score: sum, a: a.map(v => v * scale / N) };
    }
  }
  return best;
}

function sharpen(f, a) {
  for (const radius of [3, 2, 2, 1, 1]) {
    let xx = 0, xy = 0, yy = 0, ux = 0, uy = 0, vx = 0, vy = 0, used = 0;
    for (let k = 0; k < K; k++) {
      const wx = (a[0] * kx[k] + a[1] * ky[k]) * N, wy = (a[2] * kx[k] + a[3] * ky[k]) * N;
      if (Math.max(Math.abs(wx), Math.abs(wy)) >= N / 2 - radius - 2) continue;
      const cx = Math.round(wx), cy = Math.round(wy);
      let mass = 0, gx = 0, gy = 0;
      for (let dy = -radius; dy <= radius; dy++) for (let dx = -radius; dx <= radius; dx++) {
        const v = Math.max(f[(cy + dy & 511) << 9 | cx + dx & 511] - 1.2, 0) ** 2;
        mass += v; gx += v * dx; gy += v * dy;
      }
      if (!mass) continue;
      used++;
      const w = Math.min(mass, 40), u = (cx + gx / mass) / N, v = (cy + gy / mass) / N;
      xx += w * kx[k] * kx[k]; xy += w * kx[k] * ky[k]; yy += w * ky[k] * ky[k];
      ux += w * u * kx[k]; uy += w * u * ky[k]; vx += w * v * kx[k]; vy += w * v * ky[k];
    }
    const det = xx * yy - xy * xy;
    if (used < 12 || Math.abs(det) < 1e-9) return a;
    a = [(ux * yy - uy * xy) / det, (uy * xx - ux * xy) / det, (vx * yy - vy * xy) / det, (vy * xx - vx * xy) / det];
  }
  return a;
}

// ---- 2. position ----

function wavesAt({ s, w }, a, x0, y0) {
  const outRe = new Float64Array(K), outIm = new Float64Array(K), c = new Float64Array(N), d = new Float64Array(N);
  for (let k = 0; k < K; k++) {
    const fx = a[0] * kx[k] + a[1] * ky[k], fy = a[2] * kx[k] + a[3] * ky[k];
    for (let x = 0; x < N; x++) { const p = -TAU * fx * (x + x0); c[x] = Math.cos(p) * HANN[x]; d[x] = Math.sin(p) * HANN[x]; }
    let sumRe = 0, sumIm = 0;
    for (let y = 0; y < N; y++) {
      let r = 0, i = 0;
      for (let x = 0, o = (y + y0) * w + x0; x < N; x++) { const v = s[o + x]; r += v * c[x]; i += v * d[x]; }
      const p = -TAU * fy * (y + y0), cp = Math.cos(p) * HANN[y], sp = Math.sin(p) * HANN[y];
      sumRe += r * cp - i * sp; sumIm += r * sp + i * cp;
    }
    outRe[k] = sumRe; outIm[k] = sumIm;
  }
  return [outRe, outIm];
}

// The shift, in cells, that lines all waves up, and how well they agree (0 to 1)
function position(re, im, sign) {
  const gr = new Float64Array(N * N), gi = new Float64Array(N * N);
  for (let k = 0; k < K; k++) {
    const size = Math.hypot(re[k], im[k]) + 1e-9, r = re[k] / size, i = sign * im[k] / size, o = mod(ky[k], N) * N + mod(kx[k], N);
    gr[o] = r * phaseCos[k] + i * phaseSin[k]; gi[o] = i * phaseCos[k] - r * phaseSin[k];
  }
  fft2(gr, gi);
  let best = 0;
  for (let i = 1; i < gr.length; i++) if (gr[i] > gr[best]) best = i;
  return { shift: [(best & 511) / 4, (best >> 9) / 4], agree: gr[best] / K };
}

// ---- 3. perspective ----

const GRID = 384, PATCH = 32, REACH = 25;               // cells looked at, patch size, shifts tried (-3 to 3 by 1/4)
const EDGE = Float64Array.from({ length: PATCH }, (_, i) => 0.5 - 0.5 * Math.cos(TAU * (i + 1) / (PATCH + 1)));
const table = (freq, n, value, edge) => {
  const c = new Float64Array(K * n), s = new Float64Array(K * n);
  for (let k = 0; k < K; k++) for (let i = 0; i < n; i++) {
    const p = -TAU * freq[k] * value(i) / SIZE, e = edge ? EDGE[i] : 1;
    c[k * n + i] = Math.cos(p) * e; s[k * n + i] = Math.sin(p) * e;
  }
  return [c, s];
};
const [exC, exS] = table(kx, PATCH, i => i, true), [eyC, eyS] = table(ky, PATCH, i => i, true);
const [sxC, sxS] = table(kx, REACH, i => i / 4 - 3), [syC, syS] = table(ky, REACH, i => i / 4 - 3);

function sample({ s, w, h }, m, smooth, middle, reach) {
  const out = new Float32Array(GRID * GRID).fill(NaN);
  const from = c => Math.max(0, Math.floor(c - reach)), to = c => Math.min(GRID, Math.ceil(c + reach));
  for (let r = from(middle[1]); r < to(middle[1]); r++) for (let c = from(middle[0]); c < to(middle[0]); c++) {
    let total = 0;
    for (let j = 0; j < smooth; j++) for (let i = 0; i < smooth; i++) {
      const x = c + (i + 0.5) / smooth - 0.5, y = r + (j + 0.5) / smooth - 0.5, z = m[2][0] * x + m[2][1] * y + m[2][2];
      const px = (m[0][0] * x + m[0][1] * y + m[0][2]) / z, py = (m[1][0] * x + m[1][1] * y + m[1][2]) / z;
      if (!(z > 0 && px >= 0 && py >= 0 && px < w - 1 && py < h - 1)) { total = NaN; continue; }
      const x0 = px | 0, y0 = py | 0, fx = px - x0, fy = py - y0, o = y0 * w + x0;
      total += (s[o] * (1 - fx) + s[o + 1] * fx) * (1 - fy) + (s[o + w] * (1 - fx) + s[o + w + 1] * fx) * fy;
    }
    out[r * GRID + c] = total / (smooth * smooth);
  }
  return out;
}

const zr = new Float64Array(K), zi = new Float64Array(K), curve = new Float64Array(REACH * REACH);
const peak = (a, b, c, i) => a + c < 2 * b ? i + (a - c) / (2 * (a - 2 * b + c)) : i;

// For each patch: how far it is from where it should be, and how clearly the waves show
function patches(cells) {
  const out = [], p = new Float64Array(PATCH * PATCH);
  for (let r = 0; r + PATCH <= GRID; r += PATCH / 2) for (let c = 0; c + PATCH <= GRID; c += PATCH / 2) {
    let bad = 0;
    for (let y = 0; y < PATCH; y++) for (let x = 0; x < PATCH; x++) {
      const v = cells[(r + y) * GRID + c + x];
      if (v !== v) { bad++; p[y * PATCH + x] = 0; } else p[y * PATCH + x] = v;
    }
    if (bad > 0.2 * PATCH * PATCH) continue;
    let power = 0;
    for (let k = 0; k < K; k++) {
      const o = k * PATCH;
      let re = 0, im = 0;
      for (let y = 0; y < PATCH; y++) {
        let a = 0, b = 0;
        for (let x = 0; x < PATCH; x++) { const v = p[y * PATCH + x]; a += v * exC[o + x]; b += v * exS[o + x]; }
        re += a * eyC[o + y] - b * eyS[o + y]; im += a * eyS[o + y] + b * eyC[o + y];
      }
      power += re * re + im * im;
      const turn = -TAU * ((kx[k] * c + ky[k] * r) % SIZE) / SIZE - WAVES[k][2], ct = Math.cos(turn), st = Math.sin(turn);
      zr[k] = re * ct - im * st; zi[k] = re * st + im * ct;
    }
    const scale = 1 / ((Math.sqrt(power / K) + 1e-9) * K);
    curve.fill(0);
    for (let k = 0; k < K; k++) for (let y = 0; y < REACH; y++) {
      const cy = syC[k * REACH + y], sy = -syS[k * REACH + y], a = (zr[k] * cy - zi[k] * sy) * scale, b = (zr[k] * sy + zi[k] * cy) * scale;
      for (let x = 0; x < REACH; x++) curve[y * REACH + x] += a * sxC[k * REACH + x] + b * sxS[k * REACH + x];
    }
    let best = 0;
    for (let i = 1; i < curve.length; i++) if (curve[i] > curve[best]) best = i;
    const x = best % REACH, y = best / REACH | 0, v = curve[best];
    const sx = x > 0 && x < REACH - 1 ? peak(curve[best - 1], v, curve[best + 1], x) : x;
    const sy = y > 0 && y < REACH - 1 ? peak(curve[best - REACH], v, curve[best + REACH], y) : y;
    out.push({ r, c, x: c + PATCH / 2 - 0.5, y: r + PATCH / 2 - 0.5, dx: sx / 4 - 3, dy: sy / 4 - 3, quality: v });
  }
  return out;
}

const project = (m, x, y) => { const z = m[2][0] * x + m[2][1] * y + m[2][2]; return [(m[0][0] * x + m[0][1] * y + m[0][2]) / z, (m[1][0] * x + m[1][1] * y + m[1][2]) / z]; };

function homography(points) {                           // points: { x, y } in cells, { u, v } in pixels, weight
  const mean = f => points.reduce((sum, p) => sum + f(p), 0) / points.length;
  const x0 = mean(p => p.x), y0 = mean(p => p.y), u0 = mean(p => p.u), v0 = mean(p => p.v);
  const cs = mean(p => Math.abs(p.x - x0) + Math.abs(p.y - y0)) / 2 + 1e-9, ps = mean(p => Math.abs(p.u - u0) + Math.abs(p.v - v0)) / 2 + 1e-9;
  const m = Array.from({ length: 8 }, () => new Float64Array(8)), b = new Float64Array(8);
  for (const p of points) {
    const x = (p.x - x0) / cs, y = (p.y - y0) / cs, u = (p.u - u0) / ps, v = (p.v - v0) / ps, w = p.weight ** 2;
    for (const [row, value] of [[[x, y, 1, 0, 0, 0, -u * x, -u * y], u], [[0, 0, 0, x, y, 1, -v * x, -v * y], v]]) {
      for (let i = 0; i < 8; i++) { b[i] += w * row[i] * value; for (let j = 0; j < 8; j++) m[i][j] += w * row[i] * row[j]; }
    }
  }
  const h = solve(m, b);
  return h && times(times([[ps, 0, u0], [0, ps, v0], [0, 0, 1]], [[h[0], h[1], h[2]], [h[3], h[4], h[5]], [h[6], h[7], 1]]),
    [[1 / cs, 0, -x0 / cs], [0, 1 / cs, -y0 / cs], [0, 0, 1]]);
}

function flatten(picture, a, centre, shift) {
  const det = (a[0] * a[3] - a[1] * a[2]) * SIZE, m = [a[3] / det, -a[2] / det, -a[1] / det, a[0] / det];   // pixels per cell
  const back = m[0] * m[3] - m[1] * m[2];
  const mx = (centre[0] * m[3] - centre[1] * m[1]) / back + shift[0], my = (centre[1] * m[0] - centre[0] * m[2]) / back + shift[1];
  const sx = Math.floor((mx - 128) / SIZE) * SIZE, sy = Math.floor((my - 128) / SIZE) * SIZE, middle = [mx - sx, my - sy];
  const ox = sx - shift[0], oy = sy - shift[1];
  let h = [[m[0], m[1], m[0] * ox + m[1] * oy], [m[2], m[3], m[2] * ox + m[3] * oy], [0, 0, 1]], score = 0;
  for (const reach of [40, 70, 110, 200, 400]) {
    const all = patches(sample(picture, h, 1, middle, reach + PATCH));
    const good = all.filter(p => p.quality > 0.3 && Math.max(Math.abs(p.x - middle[0]), Math.abs(p.y - middle[1])) < reach &&
      Math.max(Math.abs(p.dx), Math.abs(p.dy)) < 2.9);
    if (good.length < 6) { if (reach < 110) continue; break; }
    const next = homography(good.map(p => { const [u, v] = project(h, p.x + p.dx, p.y + p.dy); return { x: p.x, y: p.y, u, v, weight: p.quality }; }));
    if (!next) break;
    h = next;
    const top = all.map(p => p.quality).sort((x, y) => y - x).slice(0, 8);
    score = top.reduce((x, y) => x + y) / top.length;
  }
  const smooth = Math.min(Math.max(Math.ceil(Math.sqrt(Math.abs(back))), 1), 4);
  return { cells: sample(picture, h, smooth, middle, 1000), score };
}

// ---- 4. bits ----

function softBits(cells) {
  const trust = new Float32Array(GRID * GRID), count = new Float32Array(GRID * GRID), square = new Float32Array(GRID * GRID);
  for (const { r, c, quality } of patches(cells)) {
    const q = Math.max(quality - 0.15, 0) ** 2;
    for (let y = r; y < r + PATCH; y++) for (let x = c; x < c + PATCH; x++) { trust[y * GRID + x] += q; count[y * GRID + x]++; }
  }
  for (let i = 0; i < cells.length; i++) if (cells[i] === cells[i]) square[i] = cells[i] ** 2;
  const spread = blur(square, GRID, GRID, 8), sum = new Float64Array(SIZE * SIZE), n = new Float64Array(SIZE * SIZE);
  for (let y = 0; y < GRID; y++) for (let x = 0; x < GRID; x++) {
    const i = y * GRID + x, o = (y % SIZE) * SIZE + x % SIZE;
    if (!count[i] || cells[i] !== cells[i]) continue;
    const t = trust[i] / count[i], v = cells[i] / (Math.sqrt(Math.max(spread[i], 0)) + 1e-3);
    sum[o] += Math.min(Math.max(v, -2.5), 2.5) * t; n[o] += t;
  }
  let a = 0, b = 1e-9;
  for (let i = 0; i < sum.length; i++) { a += sum[i] * WAVE_TILE[i]; b += n[i] * WAVE_TILE[i] ** 2; }
  const bits = new Float64Array(1024);                  // positive means 0
  for (let i = 0; i < sum.length; i++) bits[CELLS[i] & 1023] += (sum[i] - a / b * n[i] * WAVE_TILE[i]) * (CELLS[i] >> 10 ? -1 : 1);
  return bits.map((v, i) => KEY[i] ? -v : v);
}

const COUNT = REPEATS.length / 6;
const SIGNS = Array.from({ length: 512 }, (_, state) => POLYNOMIALS.map(poly => 1 - 2 * parity(state & poly)));

function correct(soft) {                                // Viterbi, going round the loop three times
  const received = new Float64Array(COUNT * 6);
  for (let i = 0, o = 100; i < received.length; i++) for (let n = REPEATS[i]; n > 0; n--) received[i] += soft[o++];
  let score = new Float64Array(256), next = new Float64Array(256);
  const choice = new Uint8Array(3 * COUNT * 256), gain = new Float64Array(512);
  for (let step = 0; step < 3 * COUNT; step++) {
    const at = step % COUNT * 6;
    for (let v = 0; v < 512; v++) { let g = 0; for (let j = 0; j < 6; j++) g += received[at + j] * SIGNS[v][j]; gain[v] = g; }
    for (let state = 0; state < 256; state++) {
      const bit = state >> 7, a = state << 1 & 255, x = score[a] + gain[bit << 8 | a], y = score[a | 1] + gain[bit << 8 | a | 1];
      next[state] = Math.max(x, y); choice[step * 256 + state] = y > x ? 1 : 0;
    }
    [score, next] = [next, score];
  }
  let state = score.indexOf(Math.max(...score));
  const bits = new Array(3 * COUNT);
  for (let step = 3 * COUNT - 1; step >= 0; step--) { bits[step] = state >> 7; state = state << 1 & 255 | choice[step * 256 + state]; }
  return bits.slice(COUNT, 2 * COUNT);
}

// ---- everything together ----

function attempt(picture, x, y, f, a) {
  a = sharpen(f, a);
  const [re, im] = wavesAt(picture, a, x, y);
  let place = position(re, im, 1);
  const turned = position(re, im, -1);                  // a picture can't tell a wave from its reverse
  if (turned.agree > place.agree) { place = turned; a = a.map(v => -v); }
  if (place.agree < FOUND) return null;
  const centre = [x + N / 2, y + N / 2], { cells, score } = flatten(picture, a, centre, place.shift);
  const soft = softBits(cells), start = FIXED.filter((bit, i) => soft[i] < 0 === (bit === 1)).length;
  return { packet: start < 55 ? null : openPacket(correct(soft)), score, a, centre };
}

const steps = size => { const n = Math.ceil((size - N) / 256) + 1; return Array.from({ length: n }, (_, i) => n > 1 ? Math.floor(i * (size - N) / (n - 1)) : 0); };

// Looks for a code in one picture. hint: the result for the picture before. quick: skip the slow search for slanted views.
// Returns null, or { packet, score, ... } where packet is null if something was found but not readable.
export function read(rgba, width, height, { hint = null, quick = false } = {}) {
  const picture = signal(rgba, width, height), { w, h } = picture;
  if (hint) {
    const x = Math.round(Math.min(Math.max(hint.centre[0] - N / 2, 0), w - N)), y = Math.round(Math.min(Math.max(hint.centre[1] - N / 2, 0), h - N));
    const found = attempt(picture, x, y, spectrum(picture, x, y).f, hint.a);
    if (found?.packet) return found;
  }
  const options = [];
  for (const y of steps(h)) for (const x of steps(w)) { const { f, wide } = spectrum(picture, x, y); options.push({ x, y, f, wide, ...bestLayout(wide) }); }
  options.sort((p, q) => q.score - p.score);
  let best = null;
  for (const o of options.slice(0, quick ? 2 : 3)) {
    const found = attempt(picture, o.x, o.y, o.f, o.a);
    if (found?.packet) return found;
    best = found ?? best;
  }
  if (!quick) for (const o of options.slice(0, 2)) {
    const slanted = [];
    for (const squash of [0.88, 0.76]) for (let d = 0; d < 180; d += 30) slanted.push(bestLayout(o.wide, squash, d * Math.PI / 180));
    slanted.sort((p, q) => q.score - p.score);
    for (const { a } of slanted.slice(0, 2)) {
      const found = attempt(picture, o.x, o.y, o.f, a);
      if (found?.packet) return found;
      best = best ?? found;
    }
  }
  return best;
}

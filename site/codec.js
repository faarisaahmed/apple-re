// The code hidden in Apple's pairing cloud: text <-> frames. Port of apple_re/paircode/codec.py;
// the format is described in docs/paircode/FORMAT.md.
export const SIZE = 128, FRAMES = 32, MAX_BYTES = 110;
const MESSAGE_BYTES = MAX_BYTES + 4, MIXES = 15, PACKET_BITS = 125, COUNT = PACKET_BITS + 24, CODED_BITS = 924;
export const POLYNOMIALS = [0o473, 0o513, 0o671, 0o765, 0o657, 0o745];
const CRC24 = [0, 8, 12, 14, 23], CRC32 = [0, 5, 6, 7, 8, 9, 12, 13, 15];
const hexBits = hex => [...hex].flatMap(c => [3, 2, 1, 0].map(i => parseInt(c, 16) >> i & 1));
export const FIXED = hexBits("00003fffffe00000003ffe000");
export const KEY = hexBits(
  "68b6c8ebb21b7690792c8bf1b632b8d1bc38408040ddf7a78b39ef2b687e5b9928ad9bebe4c4915d3276c989713faeae" +
  "b955c7cdec5e46b4a1afb1c22cfa4ac9be15fda969c8854d5cb82a665a69a75c0d48b98c823d43ffe43cfb6152f3883f" +
  "acaa10e687ecc16f437966b6862f6f077033f73d848412eda21f3f6c5c8b2815");
// Cycles across the tile (x, y) and phases of the waves (x, y) and (-x, y), in 1/65536 turns
export const WAVES = [
  [4, 50, 27697, 1787], [4, 30, 6, 8274], [6, 34, -15118, 12461], [6, 22, -8074, 13474],
  [9, 28, -30114, 15792], [9, 40, 3700, 9363], [11, 24, -15031, 20681], [16, 31, 20171, 20315],
  [15, 37, 3416, 26517], [18, 14, 25621, 15465], [19, 23, -23927, 3784], [17, 45, -22153, 9158],
  [22, 8, 6757, 4274], [21, 27, -30253, 18815], [21, 33, -1036, 10745], [22, 38, 5387, 24169],
  [26, 15, -14306, 14126], [26, 26, -23291, 6578], [30, 14, -17700, 26665], [31, 20, 6198, 25828],
  [29, 32, 14160, 11609], [32, 7, -629, 18578], [33, 28, 1481, 29171], [32, 46, -20017, 14210],
  [36, 33, 15304, 5515], [38, 12, -20268, 15969], [39, 16, 29282, 26789], [42, 5, -19281, 11659],
  [45, 8, 26241, 9941], [42, 22, 16309, 1341], [48, 13, -4211, 26855], [45, 32, 22629, 10960],
].flatMap(([x, y, a, b]) => [[x, y, 2 * Math.PI * a / 65536], [-x, y, 2 * Math.PI * b / 65536]]);
export const WAVE_STRENGTH = 19, BIT_STRENGTH = 14.25, COLOR = [0.3, -0.5, 0.2];

const EXP = new Uint8Array(510), LOG = new Uint8Array(256);
for (let i = 0, x = 1; i < 255; i++) {
  EXP[i] = EXP[i + 255] = x; LOG[x] = i;
  x = x << 1 ^ (x & 0x80 ? 0x11d : 0);
}
const multiply = (a, b) => a && b ? EXP[LOG[a] + LOG[b]] : 0;

function crc(bits, taps, size) {
  const r = new Uint8Array(size);
  for (let n = 0; n < bits.length + size; n++) {
    const top = r[size - 1];
    r.copyWithin(1, 0);
    r[0] = n < bits.length ? bits[n] : 0;
    if (top) for (const t of taps) r[t] ^= 1;
  }
  return Array.from(r).reverse();
}
const toBits = bytes => Array.from(bytes).flatMap(b => [7, 6, 5, 4, 3, 2, 1, 0].map(i => b >> i & 1));
function toBytes(bits) {
  const out = new Uint8Array(bits.length / 8);
  bits.forEach((bit, i) => { out[i >> 3] |= bit << 7 - (i & 7); });
  return out;
}
const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);

export function message(text) {
  const bytes = typeof text === "string" ? new TextEncoder().encode(text) : text;
  if (bytes.length > MAX_BYTES) throw new RangeError(`That's ${bytes.length} bytes; a cloud holds ${MAX_BYTES}.`);
  if (!bytes.length) throw new RangeError("There's no text to hide.");
  if (bytes.includes(0)) throw new RangeError("The text can't contain a zero byte.");
  const out = new Uint8Array(MESSAGE_BYTES);
  out.set(bytes);
  out.set(toBytes(crc(toBits(out.subarray(0, MAX_BYTES)), CRC32, 32)), MAX_BYTES);
  return out;
}

const mixes = [];
function mixing(frame) {
  if (mixes[frame]) return mixes[frame];
  let state = frame;
  return mixes[frame] = Array.from({ length: MIXES }, () => Uint8Array.from({ length: MESSAGE_BYTES }, () => {
    state = Math.imul(state, 214013) + 2531011 | 0;
    return state >>> 16 & 255;
  }));
}

export function packet(data, frame) {
  const mixed = mixing(frame).map(row => row.reduce((sum, factor, i) => sum ^ multiply(factor, data[i]), 0));
  const bits = [0, 1, 2, 3, 4].map(i => frame >> i & 1).concat(toBits(mixed));
  return bits.concat(crc(bits, CRC24, 24));
}

export function openPacket(bits) {
  const body = bits.slice(0, PACKET_BITS);
  if (!same(crc(body, CRC24, 24), bits.slice(PACKET_BITS))) return null;
  return { frame: body.slice(0, 5).reduce((n, bit, i) => n | bit << i, 0), mixed: toBytes(body.slice(5)) };
}

export const parity = v => { v ^= v >> 8; v ^= v >> 4; v ^= v >> 2; return (v ^ v >> 1) & 1; };

// How often each coded bit is sent
export const REPEATS = (() => {
  const total = COUNT * 6, step = Math.floor((CODED_BITS * 65536 + 0x8000 - total * 65536) / total), out = [];
  for (let i = 0, acc = 0; i < total; i++) {
    const twice = acc >= 65536;
    acc += step - (twice ? 65536 : 0);
    out.push(twice ? 2 : 1);
  }
  out[total - 1] += CODED_BITS - out.reduce((a, b) => a + b);
  return out;
})();

function convolve(bits) {
  let state = 0, k = 0;
  const out = [];
  for (let i = 0; i < 9; i++) state = state << 1 | bits[bits.length - 1 - i];
  for (const bit of bits) {
    state = bit << 8 | state >> 1;
    for (const poly of POLYNOMIALS) for (let n = REPEATS[k++]; n > 0; n--) out.push(parity(state & poly));
  }
  return out;
}

// For each cell: which bit it shows (low 10 bits) and whether it is flipped (bit 10)
export const CELLS = (() => {
  const states = [0xfff, 0x920, 0x958, 0x124], taps = [0x1053, 0x120d, 0x10d1, 0x1407];
  const total = SIZE * SIZE, half = total / 2, out = new Uint16Array(total);
  for (let i = 1; i < total - 1; i++) {
    if (i === half - 1 || i === half) continue;
    const r = (i >> 6 & 1) + (i > half ? 2 : 0);
    out[i] = states[r] >> 1;
    states[r] <<= 1;
    if (states[r] & 0x1000) states[r] ^= taps[r];
  }
  return out;
})();

export function tile(data, frame) {
  const bits = FIXED.concat(convolve(packet(data, frame))).map((b, i) => b ^ KEY[i]);
  return Int8Array.from(CELLS, c => bits[c & 1023] ^ c >> 10 ? -1 : 1);
}

export const WAVE_TILE = (() => {
  const out = new Float32Array(SIZE * SIZE);
  for (let y = 0; y < SIZE; y++) for (let x = 0; x < SIZE; x++) {
    let v = 0;
    for (const [fx, fy, p] of WAVES) v += Math.cos(2 * Math.PI * ((fx * x + fy * y) % SIZE) / SIZE + p);
    out[y * SIZE + x] = Math.round(v * 11.2) / 100;
  }
  return out;
})();

export function frames(text) {
  const data = message(text);
  return Array.from({ length: FRAMES }, (_, n) => {
    const cells = tile(data, n);
    return Float32Array.from(WAVE_TILE, (w, i) => w * WAVE_STRENGTH + cells[i] * BIT_STRENGTH);
  });
}

// Puts frames back together in any order. Unused places are zero, so short texts need fewer frames.
export class Collector {
  packets = new Map();

  add({ frame, mixed }) {
    if (this.packets.has(frame) && !same(this.packets.get(frame), mixed)) this.packets.clear();
    this.packets.set(frame, mixed);
    const found = this.solve();
    if (found === null && MIXES * this.packets.size >= MESSAGE_BYTES + MIXES) {
      this.packets.clear();
      this.packets.set(frame, mixed);
    }
    return found;
  }

  solve() {
    const rows = [];
    for (const [frame, mixed] of this.packets) {
      mixing(frame).forEach((row, i) => rows.push(Uint8Array.of(...row, mixed[i])));
    }
    let done = 0;
    for (; done < 4; done++) if (!eliminate(rows, done, MAX_BYTES + done)) return null;
    for (let length = 1; length <= MAX_BYTES; length++) {
      if (!eliminate(rows, done++, length - 1)) return null;
      if (rows.slice(done).some(row => row[MESSAGE_BYTES])) continue;
      const text = Uint8Array.from({ length }, (_, i) => rows[4 + i][MESSAGE_BYTES]);
      if (!text.includes(0) && message(text).slice(MAX_BYTES).every((v, i) => v === rows[i][MESSAGE_BYTES])) return text;
    }
    return null;
  }
}

function eliminate(rows, done, column) {
  const pivot = rows.findIndex((row, i) => i >= done && row[column]);
  if (pivot < 0) return false;
  [rows[done], rows[pivot]] = [rows[pivot], rows[done]];
  const scale = 255 - LOG[rows[done][column]];
  const top = rows[done] = rows[done].map(v => v ? EXP[LOG[v] + scale] : 0);
  rows.forEach((row, i) => {
    if (i === done || !row[column]) return;
    const f = LOG[row[column]];
    for (let j = 0; j < row.length; j++) if (top[j]) row[j] ^= EXP[LOG[top[j]] + f];
  });
  return true;
}

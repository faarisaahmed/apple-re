// Draws a moving cloud with text hidden in it.
import { COLOR, FRAMES, SIZE, frames } from "./codec.js";

const W = 512, CELL = 2;
const DOTS = Array.from({ length: 170 }, (_, i) => ({
  angle: i * 2.399963, far: 58 * Math.sqrt((i + 0.5) / 170), size: 5 + i * 7 % 9, hue: 195 + i * 37 % 95, speed: 0.12 + (i * 13 % 10) / 45,
}));

export class Cloud {
  #codes = null; #step = -1; #ctx; #soft; #still = matchMedia("(prefers-reduced-motion: reduce)");

  constructor(canvas) {
    canvas.width = canvas.height = W;
    this.#ctx = canvas.getContext("2d", { willReadFrequently: true });
    const small = document.createElement("canvas");
    small.width = small.height = 128;
    this.#soft = small.getContext("2d");
    const tick = ms => { this.#draw(ms); requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  }

  set text(value) {                                     // throws if the text doesn't fit
    this.#codes = value ? frames(value) : null;
    this.#step = -1;
  }

  #dots(t) {
    const c = this.#soft;
    c.fillStyle = "rgb(58,62,84)";
    c.fillRect(0, 0, 128, 128);
    for (const d of DOTS) {
      const a = d.angle + t * d.speed * 0.35, r = d.far + 4 * Math.sin(t * d.speed * 3 + d.angle);
      const x = 64 + r * Math.cos(a), y = 64 + r * Math.sin(a), g = c.createRadialGradient(x, y, 0, x, y, d.size);
      g.addColorStop(0, `hsla(${d.hue},60%,70%,.55)`);
      g.addColorStop(1, `hsla(${d.hue},60%,60%,0)`);
      c.fillStyle = g;
      c.fillRect(x - d.size, y - d.size, 2 * d.size, 2 * d.size);
    }
    this.#ctx.imageSmoothingQuality = "high";
    this.#ctx.drawImage(c.canvas, 0, 0, W, W);
  }

  #draw(ms) {
    const step = Math.floor(ms / 100);                  // ten codes a second, like Apple's
    if (step === this.#step) return;
    this.#step = step;
    this.#dots(this.#still.matches ? 20 : ms / 1000 + 20);
    if (!this.#codes) return;
    const image = this.#ctx.getImageData(0, 0, W, W), px = image.data, code = this.#codes[step % FRAMES];
    for (let y = 0, i = 0; y < W; y++) {
      const row = (y / CELL | 0) % SIZE * SIZE;
      for (let x = 0; x < W; x++, i += 4) {
        const v = code[row + (x / CELL | 0) % SIZE];
        px[i] += v * COLOR[0]; px[i + 1] += v * COLOR[1]; px[i + 2] += v * COLOR[2];
      }
    }
    this.#ctx.putImageData(image, 0, 0);
  }
}

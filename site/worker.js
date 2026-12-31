import { Collector } from "./codec.js";
import { read } from "./reader.js";

let collector = new Collector(), hint = null;

onmessage = ({ data: { id, fresh, rgba, width, height, quick } }) => {
  if (fresh) { collector = new Collector(); hint = null; }
  const found = read(new Uint8ClampedArray(rgba), width, height, { hint, quick });
  hint = found?.packet ? found : null;
  const text = found?.packet ? collector.add(found.packet) : null;
  postMessage({ id, seen: !!found, frames: collector.packets.size, text: text && new TextDecoder().decode(text) });
};

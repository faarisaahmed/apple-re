import { Cloud } from "./cloud.js";
import { MAX_BYTES } from "./codec.js";

const $ = id => document.getElementById(id);
const START = "You found it!";

// ---- make ----

const cloud = new Cloud($("cloud")), input = $("text");
const bytes = text => new TextEncoder().encode(text).length;

function update() {
  const text = input.value, left = MAX_BYTES - bytes(text), fits = left >= 0;
  $("left").textContent = !text ? "Type something to hide it." : fits ? `${left} left` : `${-left} too long`;
  $("left").classList.toggle("bad", !fits);
  $("full").disabled = $("copy").disabled = !text || !fits;
  if (fits) cloud.text = text;
}
input.addEventListener("input", update);

const link = () => `${location.origin}${location.pathname}#cloud=${encodeURIComponent(input.value)}`;

$("copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(link()); $("copied").textContent = "Copied. Open it on another phone or screen."; }
  catch { $("copied").textContent = link(); }
});

let awake = null;                                       // keeps the phone's screen on while a cloud is showing
async function stayAwake() {
  const on = document.body.classList.contains("only-cloud") && document.visibilityState === "visible";
  try {
    if (on && (!awake || awake.released)) awake = await navigator.wakeLock?.request("screen");
    else if (!on) { await awake?.release(); awake = null; }
  } catch { /* not allowed right now: the screen just dims as usual */ }
}
document.addEventListener("visibilitychange", stayAwake);

function fullScreen(on) {
  document.body.classList.toggle("only-cloud", on);
  stayAwake();
  (on ? $("close") : $("full")).focus({ preventScroll: true });
}
$("full").addEventListener("click", () => fullScreen(true));
$("close").addEventListener("click", () => { history.replaceState(null, "", location.pathname); fullScreen(false); });
addEventListener("keydown", e => { if (e.key === "Escape" && document.body.classList.contains("only-cloud")) $("close").click(); });

function fromLink() {
  const match = location.hash.match(/^#cloud=(.+)$/);
  if (!match) return false;
  try { input.value = decodeURIComponent(match[1]); } catch { return false; }
  update();
  if ($("full").disabled) return false;
  stop();
  fullScreen(true);
  return true;
}
addEventListener("hashchange", fromLink);

// ---- read ----

let worker = null, job = 0, stream = null, run = 0;
const video = $("video"), status = text => { $("status").textContent = text; };
const canvas = document.createElement("canvas"), ctx = canvas.getContext("2d", { willReadFrequently: true });

function ask(source, [sx, sy, sw, sh], [w, h], fresh, quick) {
  worker ??= new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
  canvas.width = w; canvas.height = h;
  ctx.drawImage(source, sx, sy, sw, sh, 0, 0, w, h);
  const rgba = ctx.getImageData(0, 0, w, h).data.buffer, id = ++job;
  return new Promise((resolve, reject) => {
    worker.onmessage = ({ data }) => { if (data.id === id) resolve(data); };
    worker.onerror = () => { worker = null; reject(new Error("The reader couldn't start in this browser.")); };
    worker.postMessage({ id, fresh, rgba, width: w, height: h, quick }, [rgba]);
  });
}

function show(text) {
  const box = $("message");
  box.textContent = "";
  let url = null;
  try { url = new URL(text); } catch { /* not a link */ }
  if (url && /^https?:$/.test(url.protocol)) {
    const a = document.createElement("a");
    a.href = url.href; a.textContent = text; a.rel = "noopener noreferrer"; a.target = "_blank";
    box.append(a);
  } else box.textContent = text;
  $("result").hidden = false;
  status("");
}

function stop() {
  run++;
  stream?.getTracks().forEach(track => track.stop());
  stream = null;
  video.pause();
  video.srcObject = null;
  $("viewer").hidden = true;
  $("camera").textContent = "Use the camera";
}

$("camera").addEventListener("click", async () => {
  if (stream) { stop(); status("Stopped."); return; }
  stop();
  const mine = run;
  $("result").hidden = true;
  if (!navigator.mediaDevices?.getUserMedia) { status("This browser can't use the camera here. Choose a photo or video instead."); return; }
  status("Starting the camera…");
  let opened;
  try {
    opened = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } } });
  } catch (e) {
    status(e.name === "NotAllowedError" ? "The camera is blocked for this site. Allow it in your browser's settings, or choose a photo or video." : "No camera found. Choose a photo or video instead.");
    return;
  }
  if (mine !== run) { opened.getTracks().forEach(track => track.stop()); return; }
  stream = opened;
  $("camera").textContent = "Stop the camera";
  $("viewer").hidden = false;
  video.srcObject = stream;
  try {
    await video.play();
    status("Fill the square with the cloud.");
    for (let first = true, misses = 0; mine === run; first = false) {
      const { videoWidth: w, videoHeight: h } = video, side = Math.min(w, h);
      if (!side) { await new Promise(requestAnimationFrame); continue; }
      const answer = await ask(video, [(w - side) / 2, (h - side) / 2, side, side], [720, 720], first, true);
      if (mine !== run) return;
      if (answer.text !== null) { stop(); show(answer.text); return; }
      misses = answer.seen ? 0 : misses + 1;
      if (answer.frames) status(`Got it. Hold still: ${answer.frames} ${answer.frames === 1 ? "piece" : "pieces"} so far.`);
      else if (answer.seen) status("I see a cloud. Hold still, or move a little closer.");
      else if (misses > 8) status("No cloud yet. Move closer, avoid reflections, and turn up the other screen.");
    }
  } catch (e) { if (mine === run) { stop(); status(e.message); } }
});

$("file").addEventListener("change", async e => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  stop();
  const mine = run;
  $("result").hidden = true;
  status("Looking…");
  try {
    const answer = file.type.startsWith("video/") ? await fromVideo(file, mine) : await fromPhoto(file);
    if (mine !== run) return;
    if (answer.text !== null) show(answer.text);
    else if (answer.frames) status(`Found a cloud and read ${answer.frames} of its pieces, but this message needs more. ${file.type.startsWith("video/") ? "Try a longer video." : "Use a video or the camera."}`);
    else status("No readable cloud in there. It should fill most of the picture and be sharp.");
  } catch (error) { if (mine === run) status(error.message); }
});

async function fromPhoto(file) {
  let image;
  try { image = await createImageBitmap(file); } catch { throw new Error("This browser can't open that file."); }
  const scale = Math.min(1, 1600 / Math.max(image.width, image.height));
  return ask(image, [0, 0, image.width, image.height], [Math.round(image.width * scale), Math.round(image.height * scale)], true, false);
}

async function fromVideo(file, mine) {
  const clip = document.createElement("video"), url = URL.createObjectURL(file);
  clip.muted = clip.playsInline = true;
  clip.src = url;
  const wait = name => new Promise((resolve, reject) => {
    clip.addEventListener(name, resolve, { once: true });
    clip.addEventListener("error", () => reject(new Error("This browser can't open that video.")), { once: true });
  });
  try {
    await wait("loadeddata");
    const { videoWidth: w, videoHeight: h } = clip, scale = Math.min(1, 1280 / Math.max(w, h)), size = [Math.round(w * scale), Math.round(h * scale)];
    const end = Number.isFinite(clip.duration) ? Math.min(clip.duration, 12) : 6;
    let answer = { text: null, frames: 0 };
    for (let t = 0.03; t < end && mine === run; t += 0.1) {
      const seeked = wait("seeked");
      clip.currentTime = t;
      await seeked;
      answer = await ask(clip, [0, 0, w, h], size, t < 0.1, true);
      if (answer.text !== null) break;
      status(answer.frames ? `Reading: ${answer.frames} pieces so far…` : "Looking…");
    }
    return answer;
  } finally { URL.revokeObjectURL(url); }
}

addEventListener("pagehide", stop);
if (!fromLink()) { input.value = START; update(); }

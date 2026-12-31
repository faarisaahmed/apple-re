"""`apple paircode`: make and read the code hidden in Apple's pairing cloud."""
import json
import os
import shutil
import subprocess
import sys
import time

from . import codec


def register(services):
    p = services.add_parser("paircode", help="Hide text in a glowing cloud, like Apple's setup animation, and read it back")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")
    c = sub.add_parser("show", help="Make a web page with your text hidden in a moving cloud")
    c.add_argument("text", help=f"up to {codec.MAX_BYTES} bytes, for example a link")
    c.add_argument("--out", default="paircode.html", help="the page to write (default: %(default)s)")
    c.set_defaults(run=show)
    c = sub.add_parser("read", help="Read the code in photos, screenshots or videos")
    c.add_argument("files", nargs="+")
    c.set_defaults(run=read)
    c = sub.add_parser("scan", help="Read a code with this computer's camera (needs ffmpeg)")
    c.add_argument("--camera", default="0", help="camera number (default: %(default)s)")
    c.add_argument("--seconds", type=int, default=60, help="give up after this long (default: %(default)s)")
    c.set_defaults(run=scan)


def page(text):
    import base64
    data = codec.message(text)
    packed = b"".join(codec.to_bytes([(v + 1) // 2 for v in codec.tile(data, n)]) for n in range(codec.FRAMES))
    with open(os.path.join(os.path.dirname(__file__), "cloud.html"), encoding="utf-8") as f:
        html = f.read()
    settings = {"tiles": base64.b64encode(packed).decode(), "waves": codec.WAVES, "waveHeight": codec.WAVE_HEIGHT,
                "wave": codec.WAVE_STRENGTH, "bit": codec.BIT_STRENGTH, "color": codec.COLOR}
    return html.replace("/*SETTINGS*/null", json.dumps(settings))


def show(args):
    html = page(args.text)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {args.out}. Open it on any screen, then read it with: apple paircode scan")


def _reader():
    try:
        from . import reader
    except ImportError:
        raise ValueError("reading codes needs two extra packages: pip install 'apple-re[paircode]'") from None
    return reader


def _ffmpeg(source, extra=()):
    if not shutil.which("ffmpeg"):
        raise ValueError("this needs ffmpeg (https://ffmpeg.org)")
    size = 1280, 720
    fit = f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease,pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2"
    process = subprocess.Popen(["ffmpeg", "-nostdin", "-loglevel", "error", *source, *extra, "-vf", fit,
                                "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    return process, size


def pictures(source, extra=()):
    """Pictures from ffmpeg, as arrays."""
    import numpy as np
    process, (w, h) = _ffmpeg(source, extra)
    try:
        while True:
            raw = process.stdout.read(w * h * 3)
            if len(raw) < w * h * 3:
                return
            yield np.frombuffer(raw, np.uint8).reshape(h, w, 3)
    finally:
        process.kill()
        process.stdout.close()
        process.wait()


def follow(images, deadline=None):
    """Reads pictures until the text is complete. Returns (text or None, pictures looked at, frames read)."""
    reader = _reader()
    collector, hint, seen = codec.Collector(), None, 0
    for image in images:
        seen += 1
        found = reader.read(image, hint, thorough=hint is None)
        hint = found if found and found.packet else None
        if hint:
            text = collector.add(*found.packet)
            if text is not None:
                return text, seen, len(collector.packets)
        if deadline and time.monotonic() > deadline:
            break
    return None, seen, len(collector.packets)


def printable(text):
    """The text, with control characters made visible so a hostile code can't mess with the terminal."""
    shown = text.decode("utf-8", "replace")
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in shown)


def read(args):
    _reader()
    failed = 0
    for path in args.files:
        if not os.path.isfile(path):
            raise ValueError(f"no such file: {path}")
        text, seen, got = follow(_open(path))
        if text is None:
            failed += 1
            why = f"read {got} different frames, but this text needs more" if got else "no code found"
            print(f"{path}: {why}", file=sys.stderr)
        else:
            print(f"{path}: {printable(text)}" if len(args.files) > 1 else printable(text))
    return 1 if failed else 0


def _open(path):
    import numpy as np
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        with Image.open(path) as image:
            if getattr(image, "n_frames", 1) == 1:
                image = ImageOps.exif_transpose(image).convert("RGB")
                image.thumbnail((2000, 2000))
                return [np.asarray(image)]
    except UnidentifiedImageError:
        pass
    return pictures(["-i", "file:" + os.path.abspath(path)])


def scan(args):
    _reader()
    if sys.platform == "darwin":
        source = ["-f", "avfoundation", "-framerate", "30", "-video_size", "1280x720", "-i", f"{int(args.camera)}:none"]
    else:
        source = ["-f", "v4l2", "-framerate", "30", "-video_size", "1280x720", "-i", f"/dev/video{int(args.camera)}"]
    print("Point the camera at the cloud, filling most of the picture. Ctrl-C to stop.", file=sys.stderr)
    # Reading is slower than the camera, so only take a few pictures a second.
    text, seen, got = follow(pictures(source, ["-r", "4"]), time.monotonic() + args.seconds)
    if text is None:
        print(f"No complete code found in {seen} pictures ({got} frames read).", file=sys.stderr)
        return 1
    print(printable(text))

"""The hidden code in Apple's pairing cloud."""
import base64
import ctypes
import hashlib
import json
import random
import re
import sys

import pytest

from apple_re.cli import main
from apple_re.paircode import cli, codec

FRAMEWORK = "/System/Library/PrivateFrameworks/VisualPairing.framework/VisualPairing"


def test_draws_exactly_what_apple_draws():
    # Fingerprint of the message cells in the 32 frames Apple's VPPresenterView made for this text (macOS 27.3.1)
    data = codec.message("Hello, world")
    drawn = hashlib.sha256()
    for n in range(codec.FRAMES):
        drawn.update(codec.to_bytes([(v + 1) // 2 for v in codec.tile(data, n)]))
    assert drawn.hexdigest() == "52d221d7741e3e1e72ae8c1ab296154631acaf964498c225cb5e059d08f11957"


@pytest.mark.parametrize("length, needed", [(1, 1), (6, 1), (11, 1), (12, 2), (110, 8)])
def test_any_frames_in_any_order(length, needed):
    pick = random.Random(length)
    text = "".join(pick.choice("abc019-/") for _ in range(length))
    data = codec.message(text)
    collector = codec.Collector()
    for count, n in enumerate(pick.sample(range(32), 10), 1):
        got = collector.add(*codec.open_packet(codec.packet(data, n)))
        if got is not None:
            break
    assert (got.decode(), count) == (text, needed)


def test_damaged_frames_are_refused():
    bits = codec.packet(codec.message("123456"), 9)
    for i in range(len(bits)):
        broken = list(bits)
        broken[i] ^= 1
        assert codec.open_packet(broken) is None


def test_a_new_code_replaces_the_old_one():
    collector, texts = codec.Collector(), ["a" * 60, "b" * 60]
    for text in texts:
        data = codec.message(text)
        got = [collector.add(*codec.open_packet(codec.packet(data, n))) for n in range(12)]
        assert got[-1] == text.encode()


@pytest.mark.parametrize("text", ["", "x" * 111, "é" * 56, "a\0b"])
def test_text_that_does_not_fit(text, tmp_path, capsys):
    assert main(["paircode", "show", text, "--out", str(tmp_path / "x.html")]) == 1
    assert "error:" in capsys.readouterr().err and not list(tmp_path.iterdir())


def test_page_holds_the_frames(tmp_path):
    out = tmp_path / "cloud.html"
    assert main(["paircode", "show", "</script>", "--out", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    settings = json.loads(re.search(r"const S = (\{.*\});", html)[1])
    tiles = base64.b64decode(settings["tiles"])
    assert len(tiles) == 32 * 2048 and html.count("</script>") == 1
    assert tiles[2048 * 5:2048 * 6] == codec.to_bytes([(v + 1) // 2 for v in codec.tile(codec.message("</script>"), 5)])


def test_control_characters_do_not_reach_the_terminal():
    assert cli.printable(b"a\x1b[2Jb") == "a\\x1b[2Jb"


def picture(text, frame, width=1280, height=720, zoom=1.5, turn=0, tilt=0, noise=3, quality=85):
    """A screen showing one frame, seen by a camera."""
    import io
    import numpy as np
    from PIL import Image
    side = 400
    cells = np.array(codec.tile(codec.message(text), frame), float) * codec.BIT_STRENGTH + np.array(codec.waves()) * codec.WAVE_STRENGTH
    cells = np.tile(cells.reshape(128, 128), (2, 2)).repeat(2, 0).repeat(2, 1)[:side, :side]
    screen = np.clip(110 + cells[..., None] * np.array(codec.COLOR), 0, 255).astype("u1")
    a, t = np.radians([turn, tilt])
    spin = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    lean = np.array([[1, 0, 0], [0, np.cos(t), -np.sin(t)], [0, np.sin(t), np.cos(t)]])
    pose = lean @ spin
    view = np.array([[1400, 0, width / 2], [0, 1400, height / 2], [0, 0, 1]]) @ np.c_[pose[:, 0], pose[:, 1], [0, 0, 1400 / zoom]]
    back = np.linalg.inv(view @ np.array([[1, 0, -side / 2], [0, 1, -side / 2], [0, 0, 1]]))
    seen = Image.fromarray(screen).transform((width, height), Image.PERSPECTIVE, tuple((back / back[2, 2]).ravel()[:8]), Image.BILINEAR)
    grainy = np.asarray(seen, float) + np.random.default_rng(frame).normal(0, noise, (height, width, 3))
    file = io.BytesIO()
    Image.fromarray(np.clip(grainy, 0, 255).astype("u1")).save(file, "JPEG", quality=quality)
    return file.getvalue()


VIEWS = [{}, {"turn": 35}, {"turn": 190, "tilt": 30}, {"tilt": 40, "zoom": 2}, {"zoom": 1.0}, {"noise": 10, "quality": 60}]


@pytest.mark.parametrize("view", VIEWS, ids=str)
def test_reads_a_short_code_from_one_photo(view, tmp_path, capsys):
    pytest.importorskip("numpy"), pytest.importorskip("PIL")
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(picture("482913", 13, **view))
    assert main(["paircode", "read", str(photo)]) == 0
    assert capsys.readouterr().out == "482913\n"


def test_says_when_there_is_no_code_or_too_little(tmp_path, capsys):
    np = pytest.importorskip("numpy")
    Image = pytest.importorskip("PIL.Image")
    grain = np.random.default_rng(1).integers(0, 255, (600, 800, 3)).astype("u1")
    Image.fromarray(grain).save(tmp_path / "none.png")
    assert main(["paircode", "read", str(tmp_path / "none.png")]) == 1
    assert "no code found" in capsys.readouterr().err
    (tmp_path / "part.jpg").write_bytes(picture("a longer text than one frame can hold", 2))
    assert main(["paircode", "read", str(tmp_path / "part.jpg")]) == 1
    assert "read 1 different frames, but this text needs more" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != "darwin", reason="needs Apple's own reader")
@pytest.mark.parametrize("text", ["482913", "https://example.com/" + "x" * 90])
def test_apples_own_reader_accepts_our_code(text):
    np = pytest.importorskip("numpy")
    Image = pytest.importorskip("PIL.Image")
    import io
    try:
        ctypes.CDLL(FRAMEWORK)
    except OSError:
        pytest.skip("this macOS has no VisualPairing framework")
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    video = ctypes.CDLL("/System/Library/Frameworks/CoreVideo.framework/CoreVideo")
    P, Z = ctypes.c_void_p, ctypes.c_size_t
    objc.objc_getClass.restype = objc.sel_registerName.restype = P
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]

    def send(target, name, *args, result=P):
        kind = ctypes.CFUNCTYPE(result, P, P, *[P] * len(args))
        return kind(("objc_msgSend", objc))(target, objc.sel_registerName(name), *args)

    video.CVPixelBufferCreate.argtypes = [P, Z, Z, ctypes.c_uint32, P, P]
    video.CVPixelBufferGetBaseAddressOfPlane.restype, video.CVPixelBufferGetBaseAddressOfPlane.argtypes = P, [P, Z]
    video.CVPixelBufferGetBytesPerRowOfPlane.restype, video.CVPixelBufferGetBytesPerRowOfPlane.argtypes = Z, [P, Z]
    video.CVPixelBufferLockBaseAddress.argtypes = video.CVPixelBufferUnlockBaseAddress.argtypes = [P, ctypes.c_uint64]
    video.CVPixelBufferRelease.argtypes = [P]
    if not objc.objc_getClass(b"VPWatermarkReader"):
        pytest.skip("this macOS has no VPWatermarkReader")
    reader = send(send(objc.objc_getClass(b"VPWatermarkReader"), b"alloc"), b"init")
    answer = None
    for n in range(12):
        rgb = Image.open(io.BytesIO(picture(text, n, zoom=2, turn=20, tilt=15)))
        planes = [np.asarray(p) for p in rgb.convert("YCbCr").split()]
        color = np.stack([p.reshape(360, 2, 640, 2).mean((1, 3)) for p in planes[1:]], -1).round().astype("u1")
        buffer = P()
        assert video.CVPixelBufferCreate(None, 1280, 720, int.from_bytes(b"420f", "big"), None, ctypes.byref(buffer)) == 0
        video.CVPixelBufferLockBaseAddress(buffer, 0)
        for i, plane in enumerate((planes[0], color.reshape(360, 1280))):
            start, step = video.CVPixelBufferGetBaseAddressOfPlane(buffer, i), video.CVPixelBufferGetBytesPerRowOfPlane(buffer, i)
            for y, row in enumerate(plane):
                ctypes.memmove(start + y * step, row.tobytes(), len(row))
        video.CVPixelBufferUnlockBaseAddress(buffer, 0)
        found = send(reader, b"readWatermarkInPixelBuffer:error:", buffer, None)
        video.CVPixelBufferRelease(buffer)
        if found:
            answer = send(found, b"UTF8String", result=ctypes.c_char_p).decode()
            break
    assert answer == text

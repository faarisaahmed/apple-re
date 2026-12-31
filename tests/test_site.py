"""The website has its own copy of the cloud code in JavaScript. It must agree with the Python one."""
import io
import json
import os
import re
import shutil
import subprocess

import pytest

from apple_re.paircode import codec
from test_paircode import picture

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(os.path.dirname(HERE), "site")


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_website_agrees_with_python(tmp_path):
    np, Image = pytest.importorskip("numpy"), pytest.importorskip("PIL.Image")
    text = "é世界 / 0123456789"
    (tmp_path / "text").write_text(text, encoding="utf-8")
    views = [{}, {"turn": 190, "tilt": 30}, {"tilt": 40, "zoom": 2}, {"noise": 10, "quality": 60}]
    for i, view in enumerate(views):
        image = Image.open(io.BytesIO(picture("482913", i * 5, **view))).convert("RGBA")
        (tmp_path / f"{i}.rgba").write_bytes(np.asarray(image).tobytes())
    (tmp_path / "blank.rgba").write_bytes(bytes(1280 * 720 * 4))
    done = subprocess.run(["node", os.path.join(HERE, "site_check.mjs"), SITE, str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["tiles"] == [codec.tile(codec.message(text), n) for n in (0, 7, 31)]
    assert result["waves"] == pytest.approx(codec.waves(), abs=1e-6)
    assert result["pictures"] == {**{f"{i}.rgba": "482913" for i in range(len(views))}, "blank.rgba": None}


def test_website_contacts_nobody():
    with open(os.path.join(SITE, "index.html"), encoding="utf-8") as f:
        html = f.read()
    assert "default-src 'none'" in html and "connect-src" not in html
    assert not re.findall(r'(?:src|href)="(?:https?:)?//[^"]+"[^>]*(?:rel="stylesheet"|type="module")', html)

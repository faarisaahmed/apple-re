import io
import json
import urllib.error
import xml.etree.ElementTree as ET

import pytest

from apple_re.photos import library, shared
from content import photos
from helpers import Fake, database


def files(tmp_path, names):
    out = {}
    for n, name in enumerate(names):
        path = tmp_path / f"f{n}{name[name.rindex('.'):]}"
        path.write_bytes(name.encode())
        out[name] = path
    return out


@pytest.fixture
def mac(tmp_path):
    return Fake({"photos": database(tmp_path / "P.sqlite", "photos", photos())}, files(tmp_path, [
        "../originals/A/AAA.heic", "../originals/A/AAA_3.mov", "../resources/renders/A/AAA_1_201_a.jpeg",
        "../originals/B/BBB.jpeg", "../originals/C/CCC.png", "../originals/D/DDD.png"]))


def tree(path):
    return sorted(str(p.relative_to(path)) for p in path.rglob("*") if p.is_file() and p.name[0] != ".")


def test_export_by_date_and_rerun(mac, tmp_path):
    out, log = tmp_path / "out", []
    assert library.export(mac, out, log=log.append) == {
        "photos and videos": 2, "files copied": 4, "already there": 0, "not on this device": 1, "unreadable": 0,
        "edits or Live videos missing": 0, "hidden skipped (use --hidden)": 1}
    assert tree(out) == ["2023/03/IMG_1 (2).jpeg", "2023/03/IMG_1 (2).jpeg.xmp", "2023/03/IMG_1.edited.jpeg",
                         "2023/03/IMG_1.heic", "2023/03/IMG_1.heic.xmp", "2023/03/IMG_1.live.mov"]
    assert (out / "2023/03/IMG_1.heic").read_bytes() == b"../originals/A/AAA.heic" and "cloud only.png" in log[0]
    assert library.export(mac, out, log=log.append)["files copied"] == 0


def test_albums_and_hidden(mac, tmp_path):
    out = tmp_path / "out"
    library.export(mac, out, by="album", hidden=True, sidecars=False, log=lambda _: None)
    assert tree(out) == ["2023/03/IMG_1.jpeg", "2023/03/hidden.png", "Albums/Sea_Sun/IMG_1.edited.jpeg",
                         "Albums/Sea_Sun/IMG_1.heic", "Albums/Sea_Sun/IMG_1.live.mov"]


def test_iphone_layout(tmp_path):
    src = Fake({"photos": database(tmp_path / "P.sqlite", "photos", photos("DCIM/100APPLE"))}, files(tmp_path, [
        "../DCIM/100APPLE/IMG_1.HEIC", "../DCIM/100APPLE/IMG_1.MOV",
        "Mutations/DCIM/100APPLE/IMG_1/Adjustments/FullSizeRender.jpg"]))
    src.is_backup = True
    assert set(library.files(src, library.load(src)[0])) == {"original", "live", "edited"}


def test_metadata(mac):
    a, b = library.load(mac)[:2]
    assert (a.latitude, a.longitude, a.albums, a.keywords, a.caption) == (-33.5, 151.25, ["Sea/Sun"], ["beach"], "x < y")
    assert b.latitude is None, "Photos stores -180 for no location"
    text = library.xmp(a)
    ET.fromstring(text.split("?>\n", 1)[1].rsplit("\n<?xpacket", 1)[0])
    for part in ("33,30.000000S", "151,15.000000E", "2023-03-08T15:26:41-05:00", "A &amp; B", "x &lt; y", "<rdf:li>beach</rdf:li>"):
        assert part in text


TOKEN = "B0z5qAGN1JIFd3y"
STREAM = {"streamName": "Trip", "userFirstName": "Ana", "userLastName": "Lee", "photos": [
    {"photoGuid": "1", "dateCreated": "2024-05-06T07:08:09Z", "caption": "Hi", "contributorFullName": "Bo", "derivatives": {
        "100": {"checksum": "small", "fileSize": "2"}, "2000": {"checksum": "big", "fileSize": "5"}}},
    {"photoGuid": "2", "dateCreated": "2024-05-07T07:08:09Z", "mediaAssetType": "video", "derivatives": {
        "PosterFrame": {"checksum": "poster", "fileSize": "9999"}, "720p": {"checksum": "vid", "fileSize": "5"}}},
    {"photoGuid": "3", "derivatives": {"1": {"checksum": "evil", "fileSize": "5"}}}]}


class Server:
    def __init__(self, redirect="p99-sharedstreams.icloud.com", body=b"12345"):
        self.redirect, self.body, self.calls = redirect, body, []

    def open(self, request, timeout):
        url = request.full_url
        self.calls.append(url)
        if url.startswith("https://p61-") or url.startswith("https://" + shared.host(TOKEN)):
            raise urllib.error.HTTPError(url, 330, "", {}, io.BytesIO(json.dumps({"X-Apple-MMe-Host": self.redirect}).encode()))
        if url.endswith("webstream"):
            return io.BytesIO(json.dumps(STREAM).encode())
        if url.endswith("webasseturls"):
            def item(host, name):
                return {"url_location": host, "url_path": f"/S/{name}?o=x"}
            return io.BytesIO(json.dumps({"items": {"big": item("cvws.icloud-content.com", "IMG%201.JPG"),
                                                    "vid": item("cvws.icloud-content.com", "..%2F..%2FIMG 1.JPG"),
                                                    "evil": item("evil.example", "x.jpg")}}).encode())
        return io.BytesIO(self.body)


def test_shared_album(tmp_path, monkeypatch):
    server = Server()
    monkeypatch.setattr(shared, "_opener", server)
    info = shared.album(f"https://www.icloud.com/sharedalbum/#{TOKEN};x")
    assert (info["name"], info["owner"], [p["checksum"] for p in info["photos"]]) == ("Trip", "Ana Lee", ["big", "vid", "evil"])
    log = []
    assert shared.download(info, tmp_path / "o", log.append) == {"downloaded": 2, "already there": 0, "failed": 1}
    assert not any("evil.example" in c for c in server.calls), "only Apple's download servers are contacted"
    names = tree(tmp_path / "o")
    assert "IMG 1.JPG" in names and len(names) == 3 and not list(tmp_path.glob("*.JPG"))
    assert shared.download(info, tmp_path / "o", log.append)["already there"] == 2
    server.body = b"123"
    assert shared.download(info, tmp_path / "cut", log.append)["failed"] == 3 and tree(tmp_path / "cut") == ["captions.json"]


def test_shared_album_errors(monkeypatch):
    monkeypatch.setattr(shared, "_opener", Server(redirect="evil.example"))
    with pytest.raises(ValueError, match="unexpected server"):
        shared.album(TOKEN)
    for bad in ("https://example.com", "short", "https://www.icloud.com/sharedalbum/"):
        with pytest.raises(ValueError, match="not a shared album"):
            shared.token(bad)

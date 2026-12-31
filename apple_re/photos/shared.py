"""Download a public iCloud Shared Album from its link. No Apple account needed.

An album link ends in #TOKEN. The token's first characters name a server; if that is
the wrong one, the server answers with status 330 and the right host. `webstream`
lists the photos, `webasseturls` gives short-lived download addresses.
"""
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import unquote, urlsplit

from ..common.output import Export, write_text
from ..common.util import check_disk

DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
AGENT = "Mozilla/5.0 (compatible; apple-re)"


def token(link):
    m = re.search(r"#([A-Za-z0-9]{10,40})(?:$|[;?&])", link) or re.fullmatch(r"([A-Za-z0-9]{10,40})", link.strip())
    if not m:
        raise ValueError("that is not a shared album link (expected https://www.icloud.com/sharedalbum/#...)")
    return m.group(1)


def host(tok):
    code = tok[1:2] if tok[0] == "A" else tok[1:3]
    number = 0
    for ch in code:
        number = number * 62 + DIGITS.index(ch)
    return f"p{number:02d}-sharedstreams.icloud.com"


def _allowed(name, domains):
    name = (name or "").lower()
    return any(name == d or name.endswith("." + d) for d in domains)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _post(server, tok, what, body):
    """Returns (server that answered, response)."""
    for _ in range(4):
        request = urllib.request.Request(f"https://{server}/{tok}/sharedstreams/{what}", json.dumps(body).encode(),
                                         {"Content-Type": "application/json", "User-Agent": AGENT})
        try:
            with _opener.open(request, timeout=30) as r:
                return server, json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 330:
                raise ValueError("no such shared album, or its public website is turned off" if e.code in (400, 404)
                                 else f"iCloud answered with error {e.code}")
            try:
                payload = json.load(e)
            except ValueError:
                payload = {}
            server = payload.get("X-Apple-MMe-Host") or e.headers.get("X-Apple-MMe-Host")
            if not _allowed(server, ["icloud.com"]):
                raise ValueError("iCloud redirected to an unexpected server")
    raise ValueError("too many redirects from iCloud")


def _best(photo):
    """The largest real version; videos also list a poster frame."""
    options = [d for k, d in photo.get("derivatives", {}).items() if k != "PosterFrame" and d.get("checksum")]
    return max(options, key=lambda d: int(d.get("fileSize", 0)), default=None)


def album(link):
    tok = token(link)
    server, stream = _post(host(tok), tok, "webstream", {"streamCtag": None})
    photos = []
    for p in stream.get("photos", []):
        best = _best(p)
        if best:
            photos.append({"id": p["photoGuid"], "checksum": best["checksum"], "size": int(best.get("fileSize", 0)),
                           "date": p.get("dateCreated") or p.get("batchDateCreated"), "caption": p.get("caption") or "",
                           "by": p.get("contributorFullName") or "", "video": p.get("mediaAssetType") == "video"})
    owner = " ".join(x for x in (stream.get("userFirstName"), stream.get("userLastName")) if x)
    return {"name": stream.get("streamName") or "Shared Album", "owner": owner, "photos": photos,
            "_server": server, "_token": tok}


def _urls(info, photos):
    _, answer = _post(info["_server"], info["_token"], "webasseturls", {"photoGuids": [p["id"] for p in photos]})
    out = {}
    for checksum, item in answer.get("items", {}).items():
        if _allowed(item.get("url_location"), ["icloud-content.com", "icloud.com"]):
            out[checksum] = f"https://{item['url_location']}{item['url_path']}"
    return out


def download(info, out, log=print):
    done, captions = {"downloaded": 0, "already there": 0, "failed": 0}, []
    photos = sorted(info["photos"], key=lambda p: (p["date"] or "", p["id"]))
    with Export(out, reserved=["captions.json"]) as folder:
        for start in range(0, len(photos), 25):     # addresses expire, so ask for a few at a time
            batch = photos[start:start + 25]
            try:
                urls = _urls(info, batch)
            except (OSError, ValueError) as e:
                urls = {}
                log(f"iCloud gave no addresses for {len(batch)} items: {e}")
            for p in batch:
                url = urls.get(p["checksum"])
                if not url:
                    done["failed"] += 1
                    log(f"no address for {p['id']}")
                    continue
                try:
                    target = folder.claim(unquote(os.path.basename(urlsplit(url).path)) or p["id"], p["checksum"])
                    if p["caption"] or p["by"]:
                        captions.append({"file": target.name, "caption": p["caption"], "by": p["by"], "date": p["date"]})
                    if target.exists() and p["size"] and target.stat().st_size == p["size"]:
                        done["already there"] += 1
                        continue
                    _fetch(url, target, p)
                    done["downloaded"] += 1
                except (OSError, ValueError) as e:
                    check_disk(e)
                    done["failed"] += 1
                    log(f"{p['id']}: {e}")
        if captions:
            write_text(folder.path / "captions.json", json.dumps(captions, ensure_ascii=False, indent=1) + "\n")
    return done


def _fetch(url, target, p):
    part = target.with_name(target.name + ".part")
    try:
        with _opener.open(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=60) as r, open(part, "wb") as f:
            while chunk := r.read(1 << 18):
                f.write(chunk)
        if p["size"] and part.stat().st_size != p["size"]:
            raise ValueError(f"incomplete download ({part.stat().st_size} of {p['size']} bytes)")
        if p["date"]:
            when = datetime.fromisoformat(p["date"].replace("Z", "+00:00")).timestamp()
            os.utime(part, (when, when))
        os.replace(part, target)
    finally:
        if part.exists():
            part.unlink()

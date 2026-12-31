"""Read a Photos library on a Mac, or the camera roll inside an iPhone backup."""
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape as _escape
from xml.sax.saxutils import quoteattr

from ..common.output import Export, split, write_text
from ..common.util import check_disk, cocoa_date, columns, select

USER_ALBUM = 2
LIVE_PHOTO = 2
RAW = ("dng", "cr2", "cr3", "nef", "arw", "raf", "rw2", "orf", "srw", "pef")


@dataclass
class Asset:
    uuid: str
    directory: str
    filename: str
    name: str                                       # what the file was called when it was taken or imported
    date: datetime
    offset: int                                     # seconds from UTC where it was taken
    video: bool
    live: bool
    edited: bool
    favorite: bool
    hidden: bool
    size: int
    latitude: float = None
    longitude: float = None
    title: str = None
    caption: str = None
    albums: list = field(default_factory=list)
    keywords: list = field(default_factory=list)
    library: int = 0                                # which library, when there are several

    @property
    def taken(self):
        """Local time where the photo was taken."""
        try:
            zone = timezone(timedelta(seconds=self.offset))
        except (ValueError, OverflowError):
            zone = timezone.utc
        return self.date.astimezone(zone) if self.date else None


def _joins(db, kind, left):
    """Join tables are numbered differently in every version: find the one linking `left` to `kind`."""
    for r in db.execute("select name from sqlite_master where type = 'table' and name glob ?", (f"Z_*{kind}",)):
        cols = columns(db, r["name"])
        a = [c for c in cols if re.fullmatch(rf"Z_\d+{left}", c)]
        b = [c for c in cols if re.fullmatch(rf"Z_\d+{kind}\d*", c)]
        if a and b:
            return f'select "{a[0]}" as a, "{b[0]}" as b from "{r["name"]}"'
    return None


def load(source):
    return [a for i, db in enumerate(source.dbs("photos")) for a in _load(db, i)]


def _load(db, library):
    table = "ZASSET" if columns(db, "ZASSET") else "ZGENERICASSET"      # renamed in iOS 14
    extra, by_extra = {}, {}
    for r in select(db, "ZADDITIONALASSETATTRIBUTES", ["Z_PK", "ZASSET", "ZORIGINALFILENAME", "ZTITLE",
                                                       "ZTIMEZONEOFFSET", "ZORIGINALFILESIZE"]):
        extra[r["ZASSET"]] = r
        by_extra[r["Z_PK"]] = r["ZASSET"]
    captions = {}
    if columns(db, "ZASSETDESCRIPTION"):
        for r in select(db, "ZASSETDESCRIPTION", ["ZASSETATTRIBUTES", "ZLONGDESCRIPTION"]):
            captions[by_extra.get(r["ZASSETATTRIBUTES"])] = r["ZLONGDESCRIPTION"]

    assets = {}
    for r in select(db, table, ["Z_PK", "ZUUID", "ZDIRECTORY", "ZFILENAME", "ZDATECREATED", "ZKIND", "ZKINDSUBTYPE",
                                "ZADJUSTMENTSSTATE", "ZHASADJUSTMENTS", "ZFAVORITE", "ZHIDDEN", "ZTRASHEDSTATE",
                                "ZLATITUDE", "ZLONGITUDE"], "order by ZDATECREATED, Z_PK"):
        if r["ZTRASHEDSTATE"] or not r["ZFILENAME"]:
            continue
        x = extra.get(r["Z_PK"])
        lat, lon = r["ZLATITUDE"], r["ZLONGITUDE"]
        located = lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon < 180 and (lat, lon) != (0, 0)
        assets[r["Z_PK"]] = Asset(
            r["ZUUID"], r["ZDIRECTORY"] or "", r["ZFILENAME"], (x and x["ZORIGINALFILENAME"]) or r["ZFILENAME"],
            cocoa_date(r["ZDATECREATED"]), (x and x["ZTIMEZONEOFFSET"]) or 0, r["ZKIND"] == 1,
            r["ZKINDSUBTYPE"] == LIVE_PHOTO, bool(r["ZADJUSTMENTSSTATE"] or r["ZHASADJUSTMENTS"]), bool(r["ZFAVORITE"]),
            bool(r["ZHIDDEN"]), (x and x["ZORIGINALFILESIZE"]) or 0, lat if located else None, lon if located else None,
            x and x["ZTITLE"], captions.get(r["Z_PK"]), library=library)

    albums = {r["Z_PK"]: r["ZTITLE"] or "Untitled album" for r in
              select(db, "ZGENERICALBUM", ["Z_PK", "ZTITLE", "ZKIND", "ZTRASHEDSTATE"])
              if r["ZKIND"] == USER_ALBUM and not r["ZTRASHEDSTATE"]}
    query = _joins(db, "ASSETS", "ALBUMS")
    for r in db.execute(query) if query else ():
        if r["a"] in albums and r["b"] in assets:
            assets[r["b"]].albums.append(albums[r["a"]])
    words = {r["Z_PK"]: r["ZTITLE"] for r in select(db, "ZKEYWORD", ["Z_PK", "ZTITLE"])} if columns(db, "ZKEYWORD") else {}
    query = _joins(db, "KEYWORDS", "ASSETATTRIBUTES")
    for r in db.execute(query) if query else ():
        if by_extra.get(r["a"]) in assets and words.get(r["b"]):
            assets[by_extra[r["a"]]].keywords.append(words[r["b"]])
    return list(assets.values())


def _first(source, a, candidates):
    for c in candidates:
        path = source.beside("photos", c, a.library)
        if path:
            return path
    return None


def files(source, a):
    """{"original": file, "live": file, "edited": file, "raw": file}. A piece that should exist but
    isn't on this device is None."""
    stem, _ = os.path.splitext(a.filename)
    out = {}
    if source.is_backup:                            # database is in Media/PhotoData
        base, edits = f"../{a.directory}/", f"Mutations/{a.directory}/{stem}/Adjustments/FullSizeRender"
        out["original"] = _first(source, a, [base + a.filename])
        if a.live:
            out["live"] = _first(source, a, [f"{base}{stem}.MOV", f"{base}{stem}.mov"])
        raws = [f"{base}{stem}.{e}" for r in RAW for e in (r.upper(), r)]
        renders = [edits + e for e in ((".mov", ".MOV") if a.video else (".jpg", ".JPG", ".heic", ".HEIC"))]
    else:                                           # database is in <library>/database
        base, u = f"../originals/{a.directory}/", a.uuid
        out["original"] = _first(source, a, [base + a.filename])
        if a.live:
            out["live"] = _first(source, a, [f"{base}{u}_3.mov"])
        raws = [f"{base}{u}_4.{e}" for e in RAW]
        r = f"../resources/renders/{u[:1]}/{u}"
        renders = [r + "_2_0_a.mov"] if a.video else [r + "_1_201_a.jpeg", r + "_1_201_a.heic"]
    if a.edited:
        out["edited"] = _first(source, a, renders)
    raw = _first(source, a, [r for r in raws if r != base + a.filename])
    if raw:                                         # the other half of a RAW+JPEG pair
        out["raw"] = raw
    return out


def xmp(a):
    """Sidecar understood by digiKam, darktable, Immich, Lightroom and others."""
    def escape(text):                               # XML has no way to hold control characters
        return _escape(re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text))

    attrs, body = [], []
    if a.taken:
        when = a.taken.isoformat(timespec="seconds")
        attrs += [("exif:DateTimeOriginal", when), ("photoshop:DateCreated", when)]
    if a.latitude is not None:
        def dms(v, pos, neg):
            d, m = divmod(abs(v) * 60, 60)
            return f"{int(d)},{m:.6f}{pos if v >= 0 else neg}"
        attrs += [("exif:GPSLatitude", dms(a.latitude, "N", "S")), ("exif:GPSLongitude", dms(a.longitude, "E", "W"))]
    if a.favorite:
        attrs.append(("xmp:Rating", "5"))
    for tag, value in (("dc:title", a.title), ("dc:description", a.caption)):
        if value:
            body.append(f'<{tag}><rdf:Alt><rdf:li xml:lang="x-default">{escape(value)}</rdf:li></rdf:Alt></{tag}>')
    if a.keywords:
        body.append("<dc:subject><rdf:Bag>" + "".join(f"<rdf:li>{escape(k)}</rdf:li>" for k in a.keywords)
                    + "</rdf:Bag></dc:subject>")
    return ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n<rdf:Description rdf:about=""\n'
            ' xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:exif="http://ns.adobe.com/exif/1.0/"\n'
            ' xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" xmlns:xmp="http://ns.adobe.com/xap/1.0/"'
            + "".join(f"\n {k}={quoteattr(v)}" for k, v in attrs) + ">\n" + "\n".join(body)
            + '\n</rdf:Description>\n</rdf:RDF>\n</x:xmpmeta>\n<?xpacket end="w"?>\n')


def export(source, out, by="date", hidden=False, sidecars=True, log=print):
    """Copy everything into folders. Returns counts. Safe to run again: finished files are skipped."""
    done = dict.fromkeys(["photos and videos", "files copied", "already there", "not on this device", "unreadable",
                          "edits or Live videos missing", "hidden skipped (use --hidden)"], 0)
    with Export(out) as folder:
        for a in load(source):
            if a.hidden and not hidden:
                done["hidden skipped (use --hidden)"] += 1
                continue
            try:
                found = files(source, a)
                if not found["original"]:
                    done["not on this device"] += 1
                    log(f"not on this device (iCloud only?): {a.name}")
                    continue
                albums = list(dict.fromkeys(a.albums)) if by == "album" else []
                dated = a.taken.strftime("%Y/%m").split("/") if a.taken else ["undated"]
                for album in albums or [None]:
                    place = ["Albums", album] if album else dated
                    key = f"{a.uuid}:{album or ''}"
                    # Keep the name it was taken with but the real file's type; companions are named after it.
                    name = split(a.name)[0] + found["original"].suffix
                    target, new = folder.put(found["original"], name, key, place, a.date, own_stem=True)
                    done["files copied" if new else "already there"] += 1
                    for kind in ("live", "edited", "raw"):
                        if found.get(kind):
                            companion = f"{target.stem}.{kind}{found[kind].suffix.lower()}"
                            _, new = folder.put(found[kind], companion, f"{key}:{kind}", place, a.date)
                            done["files copied" if new else "already there"] += 1
                    if sidecars:
                        write_text(folder.claim(target.name + ".xmp", f"{key}:xmp", place), xmp(a))
                done["photos and videos"] += 1
                done["edits or Live videos missing"] += sum(v is None for v in found.values())
            except (OSError, ValueError) as e:
                check_disk(e)
                done["unreadable"] += 1
                log(f"could not export {a.name}: {e}")
    return done

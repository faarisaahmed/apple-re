"""Check our decoder against Apple's public iTunesLibrary framework (macOS)."""
from datetime import timezone

FRAMEWORK = "/System/Library/Frameworks/iTunesLibrary.framework"


def _apple():
    try:
        import objc
    except ImportError:
        raise ValueError("verify needs pyobjc: pip install -e '.[verify]'")
    from datetime import datetime
    ns = {}
    objc.loadBundle("iTunesLibrary", ns, bundle_path=FRAMEWORK)
    objc.registerMetaDataForSelector(b"ITLibrary", b"initWithAPIVersion:error:",
                                     {"arguments": {3: {"type": b"o^@"}}})
    lib, err = ns["ITLibrary"].alloc().initWithAPIVersion_error_("1.0", None)
    if lib is None:
        raise ValueError(f"Apple's framework could not open the library: {err}")

    def pid(o):
        return "%016X" % o.persistentID().unsignedLongLongValue()

    def date(d):
        return datetime.fromtimestamp(int(d.timeIntervalSince1970()), timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ") if d else None

    tracks = {}
    for m in lib.allMediaItems():
        al, ar = m.album(), m.artist()
        tracks[pid(m)] = {
            "title": m.title(), "artist": ar and ar.name(), "album": al and al.title(),
            "album_artist": al and al.albumArtist(), "genre": m.genre(), "composer": m.composer(),
            "kind": m.kind(), "location": str(m.location()) if m.location() else None,
            "disc": al.discNumber() if al else 0, "track": m.trackNumber(), "year": m.year(),
            "compilation": bool(al and al.isCompilation()), "cloud": bool(m.isCloud()),
            "duration_ms": m.totalTime(), "size": m.fileSize(), "bitrate": m.bitrate(),
            "sample_rate": m.sampleRate(), "plays": m.playCount(), "skips": m.skipCount(),
            "rating": 0 if m.isRatingComputed() else m.rating(),
            "added": date(m.addedDate()), "modified": date(m.modifiedDate()),
            "last_played": date(m.lastPlayedDate())}
    playlists = {pid(p): [pid(i) for i in p.items()] for p in lib.allPlaylists()}
    return tracks, playlists


def compare(ours):
    """Yield (what, matches, total, nonempty values seen)."""
    tracks, playlists = _apple()
    mine = {t["id"]: t for t in ours["tracks"]}
    both = [i for i in mine if i in tracks]
    yield "track ids", len(both), len(mine.keys() | tracks.keys()), len(both)
    for f in next(iter(tracks.values()), {}):
        pairs = [(mine[i].get(f) or None, tracks[i][f] or None) for i in both]
        yield f, sum(a == b for a, b in pairs), len(pairs), sum(b is not None for _, b in pairs)
    pl = [p for p in ours["playlists"] if p["id"] in playlists]
    yield "playlist contents and order", sum(p["items"] == playlists[p["id"]] for p in pl), len(pl), \
        sum(bool(p["items"]) for p in pl)

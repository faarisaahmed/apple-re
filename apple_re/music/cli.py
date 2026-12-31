import json
import os
import sys
import time

from . import musicdb, snapshot


def register(services):
    music = services.add_parser("music", help="Music.app library: snapshot, diff, watch")
    sub = music.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, fn, help):
        p = sub.add_parser(name, help=help)
        p.set_defaults(run=fn)
        p.add_argument("--library", metavar="PATH", help="a Library.musicdb (default: your current library)")
        return p

    add("info", info, "summarize the library")
    p = add("snapshot", take, "save the whole library state to a readable file")
    p.add_argument("--out", metavar="FILE", help="where to write it (default: ~/.apple-re/music/snapshots)")
    add("snapshots", history, "list saved snapshots")
    p = add("diff", compare, "show what changed since a snapshot")
    p.add_argument("old", nargs="?", help="snapshot file (default: the latest)")
    p.add_argument("new", nargs="?", help="second snapshot (default: the library now)")
    p.add_argument("--activity", action="store_true", help="list play and skip changes too")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p = add("watch", watch, "print changes live as Music writes them")
    p.add_argument("--every", type=float, default=2, metavar="SEC", help="how often to check (default 2)")
    add("verify", verify, "check the decoder against Apple's own framework")


def info(args):
    lib = musicdb.load(args.library)
    t, own = lib["tracks"], [p for p in lib["playlists"] if not p["master"] and not p["system_kind"]]
    print(f"Music library format {lib['version']}")
    print(f"{len(t)} songs: {sum(x.get('cloud', False) for x in t)} in the cloud only, "
          f"{sum('location' in x for x in t)} with a local file")
    print(f"{len(own)} playlists, {sum(x.get('plays', 0) for x in t)} plays, {sum(x.get('skips', 0) for x in t)} skips")


def take(args):
    lib = musicdb.load(args.library)
    path = snapshot.save(lib, args.out)
    print(f"Saved {len(lib['tracks'])} songs and {len(lib['playlists'])} playlists to {path}")


def history(args):
    for path in snapshot.saved():
        doc = snapshot.read(path)
        print(f"{doc['taken']}  {len(doc['tracks']):>6} songs  {path}")


def compare(args):
    old = args.old
    if old is None:
        saved = snapshot.saved()
        if not saved:
            raise ValueError("no snapshots yet; run `apple music snapshot` first")
        old = saved[-1]
    a = snapshot.read(old)
    b = snapshot.read(args.new) if args.new else musicdb.load(args.library)
    if a["library_id"] != b["library_id"]:
        print("note: these come from two different libraries", file=sys.stderr)
    d = snapshot.diff(a, b)
    if args.json:
        json.dump(d, sys.stdout, ensure_ascii=False, indent=1)
        print()
    else:
        print(snapshot.render(d, args.activity) or f"No changes since {a['taken']}.")


def watch(args):
    path = args.library or musicdb.default_library()

    def stamp():
        s = os.stat(path)
        return s.st_mtime_ns, s.st_size, s.st_ino

    seen, last = stamp(), musicdb.load(path)
    print(f"Watching {len(last['tracks'])} songs. Ctrl-C to stop.", flush=True)
    while True:
        time.sleep(args.every)
        try:
            now = stamp()
            if now == seen:
                continue
            lib = musicdb.load(path)
        except (FileNotFoundError, musicdb.FormatError):
            continue                   # caught mid-write; try again next tick
        text = snapshot.render(snapshot.diff(last, lib), activity=True)
        print(time.strftime("[%H:%M:%S] ") + (text or "library rewritten, nothing we decode changed"), flush=True)
        seen, last = now, lib


def verify(args):
    from .verify import compare as check
    if args.library:
        raise ValueError("verify only works on the current library")
    bad = 0
    for what, ok, total, seen in check(musicdb.load()):
        bad += ok != total
        print(f"{'ok  ' if ok == total else 'FAIL'} {what}: {ok}/{total}" + ("" if seen else "  (all empty, proves nothing)"))
    return 1 if bad else 0

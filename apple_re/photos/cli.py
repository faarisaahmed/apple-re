from .. import source
from ..common.util import human
from . import library, shared


def register(services):
    top = services.add_parser("photos", help="Photos library, camera roll and public shared albums")
    sub = top.add_subparsers(dest="command", required=True, metavar="command")
    p = sub.add_parser("info", help="summarize the library")
    p.set_defaults(run=info)
    source.add_arguments(p)
    p = sub.add_parser("export", help="copy originals, edits and Live Photo videos into folders, with metadata sidecars")
    p.set_defaults(run=export)
    source.add_arguments(p)
    p.add_argument("--out", default="apple-export/photos", metavar="DIR")
    p.add_argument("--by", choices=["date", "album"], default="date")
    p.add_argument("--hidden", action="store_true", help="include the Hidden album")
    p.add_argument("--no-sidecars", action="store_true", help="don't write .xmp files")
    p = sub.add_parser("shared", help="download a public iCloud Shared Album from its link, without an account")
    p.set_defaults(run=download)
    p.add_argument("link")
    p.add_argument("--out", metavar="DIR", help="default: a folder named after the album")
    p.add_argument("--list", action="store_true", help="only show what's in it")


def info(args):
    a = library.load(source.from_args(args))
    print(f"{len(a)} items: {sum(not x.video for x in a)} photos, {sum(x.video for x in a)} videos, {human(sum(x.size for x in a))}")
    print(f"{sum(x.live for x in a)} Live Photos, {sum(x.edited for x in a)} edited, {sum(x.favorite for x in a)} favorites, "
          f"{sum(x.hidden for x in a)} hidden, {sum(x.latitude is not None for x in a)} with a location, "
          f"{len({n for x in a for n in x.albums})} albums")


def summary(done):
    return ", ".join(f"{n} {what}" for what, n in done.items() if n) or "nothing to export"


def export(args):
    done = library.export(source.from_args(args), args.out, args.by, args.hidden, not args.no_sidecars)
    print(f"{summary(done)} in {args.out}")


def download(args):
    info = shared.album(args.link)
    photos = info["photos"]
    print(f"{info['name']}" + (f" by {info['owner']}" if info["owner"] else "") + f": {len(photos)} items, "
          f"{human(sum(p['size'] for p in photos))}")
    if args.list:
        return 0
    from ..common.output import safe_name
    out = args.out or safe_name(info["name"], "Shared Album")
    done = shared.download(info, out)
    print(f"{summary(done)} in {out}")
    return 1 if done["failed"] else 0

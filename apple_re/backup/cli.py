from .. import source
from ..common.output import Export
from ..common.util import check_disk, human
from .backup import MAC_FOLDER, Backup, discover


def register(services):
    top = services.add_parser("backup", help="iPhone backups, encrypted or not: list, browse, extract")
    sub = top.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, fn, help):
        p = sub.add_parser(name, help=help)
        p.set_defaults(run=fn)
        source.add_arguments(p)
        return p

    add("list", show, f"find backups (default place on a Mac: {MAC_FOLDER.name})")
    add("info", info, "unlock a backup and summarize it")
    p = add("files", files, "list files inside")
    p.add_argument("path", nargs="?", default="*", help="shell-style pattern, for example '*.jpg'")
    p.add_argument("--domain", default="*", help="for example CameraRollDomain or 'AppDomain-*'")
    p = add("extract", extract, "decrypt files into a folder")
    p.add_argument("path", nargs="?", default="*", help="shell-style pattern (default: everything)")
    p.add_argument("--domain", default="*")
    p.add_argument("--out", required=True, metavar="DIR")


def _open(args):
    found = discover(args.backup)
    if not found:
        raise FileNotFoundError(f"no iPhone backup in {args.backup or MAC_FOLDER}")
    if len(found) > 1:
        raise ValueError("several backups; pick one with --backup:\n  " + "\n  ".join(map(str, found)))
    return Backup(found[0], source.password)


def show(args):
    found = discover(args.backup)
    for path in found:
        try:
            b = Backup(path)
        except (OSError, ValueError) as e:
            print(f"unreadable: {e}\n    {path}")
            continue
        when = b.date.strftime("%Y-%m-%d %H:%M") if b.date else "unknown date"
        print(f"{when}  {b.device} ({b.model}, iOS {b.ios})  {'encrypted' if b.encrypted else 'not encrypted'}\n    {path}")
    if not found:
        print("No backups found.")


def info(args):
    b = _open(args)
    totals = {}
    for e in b.files():
        t = totals.setdefault(e.domain, [0, 0])
        t[0] += 1
        t[1] += e.size or 0
    print(f"{b.device} ({b.model}, iOS {b.ios}), {'encrypted' if b.encrypted else 'not encrypted'}")
    print(f"{sum(t[0] for t in totals.values())} files, {human(sum(t[1] for t in totals.values()))}\n")
    for domain, (count, size) in sorted(totals.items(), key=lambda x: -x[1][1])[:20]:
        print(f"{human(size):>10}  {count:>7} files  {domain}")


def files(args):
    for e in _open(args).files(args.domain, args.path):
        print(f"{human(e.size or 0):>10}  {e.domain}/{e.path}")


def extract(args):
    b, done, failed = _open(args), 0, 0
    with Export(args.out) as out:
        for e in b.files(args.domain, args.path):
            try:
                # Paths come from the phone: every part is cleaned, so nothing can land outside the folder.
                *folders, name = [p for p in e.path.split("/") if p not in ("", ".", "..")] or ["unnamed"]
                b.save(e, out.claim(name, e.file_id, [e.domain, *folders]))
                done += 1
            except (OSError, ValueError) as error:
                check_disk(error)
                failed += 1
                print(f"skipped {e.domain}/{e.path}: {error}")
    print(f"Extracted {done} files to {args.out}" + (f"; {failed} could not be read" if failed else ""))
    return 1 if failed or not done else 0

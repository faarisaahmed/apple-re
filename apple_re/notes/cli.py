import json
import os

from .. import source
from ..common.output import Export, write_text
from ..common.util import check_disk, iso, local
from .store import Store


def register(services):
    top = services.add_parser("notes", help="Apple Notes: list, or export as Markdown with images and tables")
    sub = top.add_subparsers(dest="command", required=True, metavar="command")
    p = sub.add_parser("list", help="list notes, newest first")
    p.set_defaults(run=show)
    source.add_arguments(p)
    p = sub.add_parser("export", help="save every note as Markdown")
    p.set_defaults(run=export)
    source.add_arguments(p)
    p.add_argument("--out", default="apple-export/notes", metavar="DIR")
    p.add_argument("--deleted", action="store_true", help="include Recently Deleted")


def show(args):
    for n in Store(source.from_args(args)).notes:
        flags = "".join(f" [{w}]" for w, on in (("locked", n.locked), ("deleted", n.deleted), ("pinned", n.pinned)) if on)
        print(f"{local(n.modified)}  {n.folder}: {n.title}{flags}")


def run_export(src, out, deleted=False, log=print):
    store = Store(src)
    done = locked = failed = trashed = 0
    with Export(out) as folder:
        for n in store.notes:
            if n.deleted and not deleted:
                trashed += 1
                continue
            place = n.folder.split("/")

            def save(name, file):
                target, _ = folder.put(file, name, f"file:{n.id}:{file.id}", [*place, "files"])
                return f"files/{target.name}"

            try:
                body = store.markdown(n, save)
                head = "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in (
                    ("title", n.title), ("created", iso(n.created)), ("modified", iso(n.modified)), ("pinned", n.pinned)) if v)
                target = folder.claim(n.title + ".md", f"note:{n.id}", place)
                write_text(target, f"---\n{head}---\n\n{body}")
                if n.modified:
                    os.utime(target, (n.modified.timestamp(),) * 2)
            except (OSError, ValueError) as e:
                check_disk(e)
                failed += 1
                log(f"could not export '{n.title}': {e}")
                continue
            done, locked = done + 1, locked + n.locked
    notes = [text for count, text in ((locked, f"{locked} locked, saved as placeholders"), (failed, f"{failed} failed"),
                                      (trashed, f"{trashed} in Recently Deleted skipped"),
                                      (store.empty, f"{len(store.empty)} never downloaded to this device")) if count]
    return f"{done} notes" + (f" ({'; '.join(notes)})" if notes else "")


def export(args):
    print(run_export(source.from_args(args), args.out, args.deleted) + f" saved to {args.out}")

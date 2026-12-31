from .. import source
from ..common.output import Export, write_text
from ..common.util import check_disk, local
from ..records import contacts
from . import render, store


def register(services):
    top = services.add_parser("messages", help="iMessage and SMS: list, search, export with attachments")
    sub = top.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, fn, help):
        p = sub.add_parser(name, help=help)
        p.set_defaults(run=fn)
        source.add_arguments(p)
        return p

    add("chats", chats, "list conversations, newest first")
    p = add("search", search, "find messages containing some text")
    p.add_argument("text")
    p = add("export", export, "save conversations as web pages, text or JSON Lines")
    p.add_argument("--out", default="apple-export/messages", metavar="DIR")
    p.add_argument("--format", choices=sorted(render.FORMATS), default="html")
    p.add_argument("--with", dest="who", metavar="NAME", help="only conversations whose name or people contain NAME")
    p.add_argument("--no-attachments", action="store_true")
    add("verify", verify, "check the rich-text decoder against your own messages (prints only counts)")


def _load(args):
    src = source.from_args(args)
    return src, store.load(src, contacts.directory(src))


def _matches(c, who):
    return who is None or any(who.casefold() in x.casefold() for x in [c.name, *c.people])


def chats(args):
    for c in _load(args)[1]:
        print(f"{local(c.messages[-1].date)}  {len(c.messages):>6}  {c.name}")


def search(args):
    want, hits = args.text.casefold(), 0
    for c in _load(args)[1]:
        for m in c.messages:
            if want in m.text.casefold():
                hits += 1
                print(f"[{local(m.date)}] {c.name} | {m.sender}: {' '.join(m.text.split())}")
    return 0 if hits else 1


def run_export(src, conversations, out, fmt="html", attachments=True):
    saved, missing, unreadable, index = {}, 0, 0, []
    with Export(out, reserved=["index.html"]) as folder:
        for c in conversations:
            for a in (a for m in c.messages for a in m.attachments):
                if not attachments or a.path in saved:
                    continue
                saved[a.path] = None
                try:
                    file = src.attachment(a.path) if a.path else None
                    if file is None:
                        missing += 1
                        continue
                    target, _ = folder.put(file, a.name, f"attachment:{a.path}", ["attachments"])
                    saved[a.path] = target.relative_to(folder.path).as_posix()
                except (OSError, ValueError) as e:
                    check_disk(e)
                    unreadable += 1
            target = folder.claim(f"{c.name}.{fmt}", f"{fmt}:{c.id}")
            write_text(target, render.FORMATS[fmt](c, saved))
            index.append((c, target.name))
        if fmt == "html" and index:
            write_text(folder.path / "index.html", render.index(index))
    notes = [f"{n} {what}" for n, what in ((missing, "not on this device"), (unreadable, "unreadable")) if n]
    return (f"{len(index)} conversations, {sum(len(c.messages) for c, _ in index)} messages, "
            f"{sum(v is not None for v in saved.values())} attachments" + (f" ({', '.join(notes)})" if notes else ""))


def export(args):
    src, conversations = _load(args)
    conversations = [c for c in conversations if _matches(c, args.who)]
    if not conversations:
        raise ValueError("no conversation matches")
    print(run_export(src, conversations, args.out, args.format, not args.no_attachments) + f" saved to {args.out}")


def verify(args):
    same, total, only, bad = store.check(source.from_args(args))
    print(f"{same}/{total} messages decode to exactly the text Messages stored beside them")
    print(f"{only} messages exist only as rich text and were decoded; {bad} could not be decoded")
    return 1 if bad or same != total else 0

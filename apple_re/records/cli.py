"""Contacts, calls, reminders, Safari and voice memos: each one command that exports to open formats."""
import csv
import io
import json
import os
import re
import sqlite3

from .. import source
from ..common.output import Export, write_text
from ..common.util import check_disk, iso
from . import calls, contacts, reminders, safari, voicememos


def _cell(value):
    """Web page titles come from strangers. Spreadsheets run cells that look like formulas, so mark those as text."""
    if isinstance(value, str) and value[:1] in tuple("=+-@\t\r") and not re.fullmatch(r"[+-]?[\d\s().-]+", value):
        return "'" + value
    return value


def _csv(rows, fields):
    f = io.StringIO()
    w = csv.DictWriter(f, fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: _cell(v) for k, v in {**r, "date": iso(r["date"])}.items()})
    return f.getvalue()


def _folder(out):
    os.makedirs(out, mode=0o700, exist_ok=True)
    return out


def run_contacts(src, out):
    people = contacts.load(src)
    write_text(os.path.join(_folder(out), "contacts.vcf"), "".join(map(contacts.vcard, people)))
    write_text(os.path.join(out, "contacts.json"), json.dumps(people, ensure_ascii=False, indent=1) + "\n")
    return f"{len(people)} contacts"


def run_calls(src, out):
    rows = calls.load(src, contacts.directory(src))
    write_text(os.path.join(_folder(out), "calls.csv"), _csv(rows, ["date", "name", "number", "direction", "answered",
                                                                    "seconds", "type", "location"]))
    return f"{len(rows)} calls"


def run_reminders(src, out):
    lists = reminders.load(src)
    write_text(os.path.join(_folder(out), "reminders.md"), reminders.markdown(lists))
    write_text(os.path.join(out, "reminders.ics"), reminders.ics(lists))
    return f"{sum(len(x['items']) + sum(len(i['children']) for i in x['items']) for x in lists)} reminders in {len(lists)} lists"


def run_safari(src, out):
    parts, errors = [], []
    _folder(out)
    try:
        tree = safari.bookmarks(src)
        write_text(os.path.join(out, "bookmarks.html"), safari.bookmarks_html(tree))
        parts.append(f"{safari.count(tree)} bookmarks")
    except (OSError, ValueError, sqlite3.Error) as e:
        errors.append(e)
    try:
        rows = safari.history(src)
        write_text(os.path.join(out, "history.csv"), _csv(rows, ["date", "title", "url"]))
        parts.append(f"{len(rows)} page visits")
    except (OSError, ValueError, sqlite3.Error) as e:
        errors.append(e)
    if not parts:
        raise errors[0]
    return ", ".join(parts) + "".join(f" (skipped: {e})" for e in errors)


def run_voicememos(src, out):
    n = missing = unreadable = 0
    with Export(out) as folder:
        for r in voicememos.load(src):
            try:
                file = src.beside("voice-memos", r["file"])
                if file is None:
                    missing += 1
                    continue
                folder.put(file, r["title"] + os.path.splitext(r["file"])[1], r["file"], date=r["date"])
                n += 1
            except (OSError, ValueError) as e:
                check_disk(e)
                unreadable += 1
    return f"{n} recordings" + (f" ({missing} not on this device)" if missing else "") + \
        (f" ({unreadable} unreadable)" if unreadable else "")


SERVICES = {
    "contacts": (run_contacts, "export contacts as vCard and JSON"),
    "calls": (run_calls, "export call history as CSV"),
    "reminders": (run_reminders, "export reminders as Markdown and iCalendar"),
    "safari": (run_safari, "export bookmarks (importable by any browser) and history"),
    "voice-memos": (run_voicememos, "export recordings, named after their titles"),
}


def register(services):
    for name, (fn, help) in SERVICES.items():
        p = services.add_parser(name, help=help)
        source.add_arguments(p)
        p.add_argument("--out", default=f"apple-export/{name}", metavar="DIR")
        p.set_defaults(run=lambda args, fn=fn: print(f"{fn(source.from_args(args), args.out)} saved to {args.out}"))

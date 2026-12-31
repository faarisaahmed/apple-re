"""`apple export`: everything we can read, from this Mac or an iPhone backup, in open formats."""
import os

from . import source
from .common.util import check_disk
from .messages import cli as messages
from .messages import store
from .notes import cli as notes
from .photos import cli as photos_cli
from .photos import library
from .records import cli as records
from .records import contacts


def _messages(src, out):
    return messages.run_export(src, store.load(src, contacts.directory(src)), out)


def _photos(src, out, hidden=False):
    return photos_cli.summary(library.export(src, out, hidden=hidden, log=lambda _: None))


JOBS = {"contacts": records.run_contacts, "messages": _messages, "notes": notes.run_export, "photos": _photos,
        "calls": records.run_calls, "reminders": records.run_reminders, "safari": records.run_safari,
        "voice-memos": records.run_voicememos}


def register(services):
    p = services.add_parser("export", help="export everything at once: messages, notes, photos, contacts, calls and more")
    source.add_arguments(p)
    p.add_argument("--out", default="apple-export", metavar="DIR")
    p.add_argument("--only", metavar="LIST", help=f"comma-separated: {', '.join(JOBS)}")
    p.add_argument("--hidden", action="store_true", help="include the Hidden photo album")
    p.set_defaults(run=run)


def run(args):
    chosen = args.only.split(",") if args.only else list(JOBS)
    unknown = set(chosen) - set(JOBS)
    if unknown:
        raise ValueError(f"unknown service: {', '.join(sorted(unknown))}")
    src = source.from_args(args)
    if src.is_backup:
        src.backup.db                               # ask for the password, and fail, before anything else
    os.makedirs(args.out, mode=0o700, exist_ok=True)
    print(f"Exporting {src.name} to {args.out}")
    good = 0
    for name in chosen:
        try:
            options = {"hidden": args.hidden} if name == "photos" else {}
            result = JOBS[name](src, os.path.join(args.out, name), **options)
            good += 1
            print(f"  {name}: {result}", flush=True)
        except BrokenPipeError:
            raise
        except Exception as e:                      # damage in one service must not cost the others
            check_disk(e)
            print(f"  {name}: skipped, {e or type(e).__name__}", flush=True)
    return 0 if good == len(chosen) else 1

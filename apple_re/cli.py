"""`apple <service> <command>`. Each service lives in its own subpackage."""
import argparse
import os
import signal
import sqlite3
import sys
import threading

from . import __version__, export
from .backup import cli as backup
from .messages import cli as messages
from .music import cli as music
from .nearby import cli as nearby
from .notes import cli as notes
from .paircode import cli as paircode
from .phone import cli as phone
from .photos import cli as photos
from .records import cli as records


def _stop(number, _):
    raise SystemExit(128 + number)                  # a normal exit, so decrypted working copies get removed


def main(argv=None):
    if threading.current_thread() is threading.main_thread():
        for name in ("SIGTERM", "SIGHUP"):
            if hasattr(signal, name) and signal.getsignal(getattr(signal, name)) == signal.SIG_DFL:
                signal.signal(getattr(signal, name), _stop)
    p = argparse.ArgumentParser(prog="apple", description="Your own Apple data and devices, without needing Apple's apps.")
    p.add_argument("--version", action="version", version=__version__)
    services = p.add_subparsers(dest="service", required=True, metavar="service")
    for module in (export, backup, messages, notes, photos, music, records, nearby, phone, paircode):
        module.register(services)
    args = p.parse_args(argv)
    try:
        return args.run(args) or 0
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (OSError, ValueError, sqlite3.DatabaseError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

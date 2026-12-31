import asyncio
import shutil
import socket

from . import link
from . import protocol as p


def register(services):
    top = services.add_parser("phone", help="iPhone notifications and music control on Linux, over Bluetooth")
    sub = top.add_subparsers(dest="command", required=True, metavar="command")
    s = sub.add_parser("pair", help="pair an iPhone (once)")
    s.set_defaults(run=pair)
    s.add_argument("--name", default=socket.gethostname(), help="what the iPhone sees")
    s = sub.add_parser("notifications", help="show the iPhone's notifications here as they arrive")
    s.set_defaults(run=notifications)
    s.add_argument("--existing", action="store_true", help="also show ones already on the phone")
    s.add_argument("--no-desktop", action="store_true", help="print only, no desktop pop-ups")
    s = sub.add_parser("music", help="show or control what's playing on the iPhone")
    s.set_defaults(run=music)
    s.add_argument("action", nargs="?", choices=sorted(p.COMMANDS), help="leave out to follow what's playing")


def pair(args):
    print(f"On the iPhone, open Settings > Bluetooth and tap '{args.name}'. Then allow notifications when asked.")

    def confirm(code):
        return input(f"Does the iPhone show {code}? [y/N] ").strip().lower() in ("y", "yes")
    address, name = asyncio.run(link.pair(args.name, confirm))
    print(f"Paired with {name} ({address}). Try: apple phone notifications")


def clean(text):
    """Notification text comes from strangers: drop control characters before printing it."""
    return "".join(c if c.isprintable() else " " for c in text or "").strip()


def notifications(args):
    desktop = None if args.no_desktop else shutil.which("notify-send")

    async def show(event, a, app, phone):
        title = " - ".join(x for x in (clean(a.get(p.TITLE)), clean(a.get(p.SUBTITLE))) if x)
        body = clean(a.get(p.MESSAGE))
        print(f"{clean(app)}: {title}" + (f": {body}" if body else ""), flush=True)
        if desktop and not event.flags & p.SILENT:
            process = await asyncio.create_subprocess_exec(
                desktop, "--app-name", clean(app) or "iPhone", "--urgency", "critical" if event.category == "Incoming call" else "normal",
                "--", title or clean(app) or "iPhone", body.replace("&", "&amp;").replace("<", "&lt;"))
            await process.wait()

    asyncio.run(link.connect(lambda phone: phone.notifications(show, args.existing)))


def music(args):
    async def follow(phone):
        await phone.now_playing(lambda state: print(clean(str(state)), flush=True))
        await asyncio.Event().wait()
    if args.action:
        asyncio.run(link.connect(lambda phone: phone.command(args.action), stay=False))
    else:
        asyncio.run(link.connect(follow))

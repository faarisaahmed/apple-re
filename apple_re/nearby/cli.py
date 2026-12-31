import asyncio
import time

from . import ble, lan, trackers


def register(services):
    top = services.add_parser("nearby", help="Apple devices around you: network, AirPods battery, trackers")
    sub = top.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, fn, help, seconds):
        p = sub.add_parser(name, help=help)
        p.set_defaults(run=fn)
        p.add_argument("--seconds", type=float, default=seconds, help=f"how long to listen (default {seconds})")
        return p

    add("devices", devices, "Apple TVs, HomePods, Macs and what they offer on your network", 6)
    add("airpods", airpods, "battery levels of AirPods and Beats in range", 15)
    p = add("trackers", scan, "AirTags and Find My items that are away from their owner", 20)
    p.add_argument("--place", help="name where you are now; a tracker seen in two places gets flagged")
    p = add("find", find, "signal meter to locate one tracker from the list", 120)
    p.add_argument("id", help="the id shown by `trackers`")


def devices(args):
    for d in lan.browse(args.seconds):
        model = lan.MODELS.get(d["model"], d["model"])
        print(f"{d['name'] or d['host'] or 'unnamed'}" + (f"  ({model}{', ' + d['os'] if d['os'] else ''})" if model else ""))
        print(f"    {', '.join(sorted(a for a in d['addresses'] if ':' not in a)) or 'no IPv4 address'}  "
              f"{', '.join(sorted(d['services']))}")
        if d["features"]:
            print(f"    AirPlay: {', '.join(d['features'])}")


def airpods(args):
    found = {}

    def seen(address, name, signal, parts):
        pods = ble.pods(parts[7]) if 7 in parts else None
        if pods:
            best = found.get(pods.model)
            if best is None or signal >= best[1] - 6:       # keep following the closest set
                found[pods.model] = (pods, signal)
    asyncio.run(ble.scan(seen, args.seconds))
    for pods, signal in found.values():
        print(f"{pods.model}: {pods.describe()}  ({signal} dBm)")
    if not found:
        print("No battery broadcasts heard. AirPods send them when the case opens or while in use nearby.")
        return 1


def scan(args):
    found, attended = asyncio.run(trackers.scan(args.seconds, args.place))
    for key, (t, s) in sorted(found.items(), key=lambda x: -x[1][1]["best"]):
        first = time.strftime("%b %d %H:%M", time.localtime(s["first"]))
        why = trackers.concern(s)
        print(f"{key[:8]}  {t.kind}, battery {t.battery}, {trackers.nearness(s['best'])} ({s['best']} dBm), "
              f"first seen {first}" + (f"  << {why}" if why else ""))
    print(f"{len(found)} away from their owner, {attended} near theirs.")
    if found and not args.place:
        print("One sighting is normal. Run this again elsewhere with --place NAME to spot one that travels with you.")


def find(args):
    last = 0.0

    def seen(address, name, signal, parts):
        nonlocal last
        key = trackers.identity(parts.get(0x12, b""))
        if key and key.startswith(args.id.lower()) and time.monotonic() - last > 0.4:
            last = time.monotonic()
            print(f"{'#' * max(1, min(40, (signal + 100) * 2 // 3)):<40} {signal} dBm, {trackers.nearness(signal)}", flush=True)
    if len(args.id) < 4:
        raise ValueError("give at least the first 4 characters of the id")
    print("Move around slowly; longer bars are closer. Ctrl-C to stop.")
    asyncio.run(ble.scan(seen, args.seconds))
    if not last:
        print("Not heard. It may be out of range or have changed identity.")
        return 1

"""Notice a Find My tracker that stays with you.

A tracker away from its owner keeps one Bluetooth identity for up to a day. Seeing the
same one in two of your places, or for a long time while you move, is the warning
sign. Macs hide real Bluetooth addresses, but the broadcast itself carries part of the
tracker's public key, which identifies it on any system.
"""
import json
import os
import time
from pathlib import Path

from . import ble

LOG = Path("~/.apple-re/nearby/trackers.json").expanduser()
KEEP = 48 * 3600                                    # identities change daily, so older sightings are useless


def identity(payload):
    return payload[1:23].hex() if len(payload) == 25 else None


class History:
    def __init__(self, path=LOG, now=time.time):
        self.path, self.now = Path(path), now
        try:
            data = json.loads(self.path.read_text())
        except (FileNotFoundError, ValueError):
            data = {}
        self.seen = {k: v for k, v in data.items() if now() - v["last"] < KEEP}

    def add(self, key, kind, signal, place):
        t = self.now()
        s = self.seen.setdefault(key, {"kind": kind, "first": t, "last": t, "best": signal, "places": []})
        s["last"], s["best"] = t, max(s["best"], signal)
        if place and place not in s["places"]:
            s["places"].append(place)
        return s

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        part = self.path.with_suffix(".part")
        with open(part, "w", opener=lambda p, f: os.open(p, f, 0o600)) as f:
            json.dump(self.seen, f)
        os.replace(part, self.path)


def concern(sighting):
    """Why a tracker deserves attention, or None."""
    if len(sighting["places"]) > 1:
        return "seen in " + " and ".join(sighting["places"])
    return None


def nearness(signal):
    return "very close" if signal > -50 else "close" if signal > -65 else "in the area" if signal > -80 else "far"


async def scan(seconds, place=None, history=None):
    """{identity: (Tracker, sighting)} for separated trackers, plus a count of ones near their owner."""
    history = history or History()
    found, attended = {}, set()

    def seen(address, name, signal, parts):
        payload = parts.get(0x12)
        t = ble.tracker(payload) if payload else None
        if t is None:
            return
        if not t.separated:
            attended.add(address)
            return
        key = identity(payload)
        found[key] = (t, history.add(key, t.kind, signal, place))

    await ble.scan(seen, seconds)
    history.save()
    return found, len(attended)

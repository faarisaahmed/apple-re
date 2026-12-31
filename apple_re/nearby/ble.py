"""Decode what Apple devices broadcast over Bluetooth.

Only listens; never connects to or contacts a device. Layouts come from published
research: furiousMAC/continuity, OpenPods (AirPods) and AirGuard (Find My).
"""
from dataclasses import dataclass

APPLE = 0x004C
PODS = {0x0220: "AirPods", 0x0F20: "AirPods 2", 0x1320: "AirPods 3", 0x0E20: "AirPods Pro", 0x1420: "AirPods Pro 2",
        0x2420: "AirPods Pro 2", 0x2720: "AirPods Pro 3", 0x0520: "BeatsX", 0x1020: "Beats Flex",
        0x0620: "Beats Solo3", 0x0320: "Powerbeats3"}
SINGLE = {0xA: "AirPods Max", 0xB: "Powerbeats Pro", 0x9: "Beats Studio3"}
ACTIVITY = {0x1: "activity reporting off", 0x3: "idle or locked", 0x5: "playing audio, screen off", 0x7: "in use",
            0x9: "playing video", 0xA: "watch on wrist", 0xB: "in use", 0xD: "driving", 0xE: "on a call"}
TRACKERS = {0: "Apple device", 1: "AirTag", 2: "Find My accessory", 3: "AirPods"}
BATTERY = ["full", "medium", "low", "very low"]


def messages(data):
    """Split manufacturer data into (type, payload)."""
    i = 0
    while i + 2 <= len(data):
        kind, size = data[i], data[i + 1]
        payload = data[i + 2:i + 2 + size]
        if len(payload) < size:
            return
        yield kind, payload
        i += 2 + size


@dataclass
class Pods:
    model: str
    left: int = None                                # percent, None when not connected
    right: int = None
    case: int = None
    charging: tuple = (False, False, False)         # left, right, case
    in_ear: tuple = (False, False)
    single: bool = False

    def describe(self):
        def part(name, level, charging):
            return f"{name} {level}%" + (" charging" if charging else "") if level is not None else None
        if self.single:
            return part("battery", self.left, self.charging[0]) or "battery unknown"
        return ", ".join(x for x in (part("left", self.left, self.charging[0]), part("right", self.right, self.charging[1]),
                                     part("case", self.case, self.charging[2])) if x) or "battery unknown"


def pods(p):
    """Proximity pairing (type 7). Only the 25-byte form starting with 1 carries readable battery levels."""
    if len(p) != 25 or p[0] != 1:
        return None

    def level(n):
        return n * 10 if n <= 10 else None

    model, status, batteries, flags = int.from_bytes(p[1:3], "big"), p[3], p[4], p[5]
    high, low, charge = batteries >> 4, batteries & 15, flags >> 4
    if model not in PODS and p[1] & 15 in SINGLE:
        return Pods(SINGLE[p[1] & 15], level(low), charging=(bool(charge & 1), False, False), single=True)
    swapped = not status & 0x20                     # which bud is reporting decides the order
    left, right = (high, low) if swapped else (low, high)
    l_bit, r_bit = (2, 1) if swapped else (1, 2)
    l_ear, r_ear = (8, 2) if swapped else (2, 8)
    return Pods(PODS.get(model, f"AirPods or Beats ({model:#06x})"), level(left), level(right), level(flags & 15),
                (bool(charge & l_bit), bool(charge & r_bit), bool(charge & 4)),
                (bool(status & l_ear), bool(status & r_ear)))


@dataclass
class Tracker:
    kind: str
    battery: str
    separated: bool                                 # away from its owner's devices


def tracker(p):
    """Find My (type 0x12): 25 bytes when away from the owner, 2 bytes when near."""
    if len(p) not in (2, 25):
        return None
    return Tracker(TRACKERS[p[0] >> 4 & 3], BATTERY[p[0] >> 6], len(p) == 25)


def activity(p):
    return ACTIVITY.get(p[0] & 15) if p else None


def airplay_address(p):
    """AirPlay receivers broadcast their local IP address (type 9)."""
    return ".".join(map(str, p[2:6])) if len(p) >= 6 else None


async def scan(callback, seconds=None):
    """callback(address, name, signal, {type: payload}) for every Apple broadcast."""
    import asyncio
    try:
        from bleak import BleakScanner
        from bleak.exc import BleakError
    except ImportError:
        raise ValueError("Bluetooth needs bleak: pip install 'apple-re[nearby]'")

    def seen(device, ad):
        data = ad.manufacturer_data.get(APPLE)
        if data:
            callback(device.address, ad.local_name or device.name, ad.rssi, dict(messages(data)))
    try:
        async with BleakScanner(seen):
            await (asyncio.sleep(seconds) if seconds else asyncio.Event().wait())
    except BleakError as e:
        raise ValueError(f"Bluetooth is not available: {e}")

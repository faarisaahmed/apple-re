"""Apple Notification Center Service and Apple Media Service: byte formats.

Both are documented by Apple for Bluetooth accessories. This file has no Bluetooth in
it, so all of it can be tested without hardware.
"""
import struct
from dataclasses import dataclass

ANCS = "7905f431-b5ce-4e99-a40f-4b1e122d00d0"
NOTIFICATION_SOURCE = "9fbf120d-6301-42d9-8c58-25e699a21dbd"
CONTROL_POINT = "69d1d8f3-45e1-49a8-9821-9bbdfdaad9d9"
DATA_SOURCE = "22eac6e9-24d6-4bb5-be44-b36ace7c7bfb"
AMS = "89d3502b-0f36-433a-8ef4-c502ad55f8dc"
REMOTE_COMMAND = "9b3c81d8-57b1-4a8a-b8df-0e56f7ca51c2"
ENTITY_UPDATE = "2f7cabce-808d-411f-9a0c-bb92ba96c102"

ADDED, MODIFIED, REMOVED = 0, 1, 2
CATEGORIES = ["Other", "Incoming call", "Missed call", "Voicemail", "Social", "Schedule", "Email", "News", "Health",
              "Finance", "Location", "Entertainment"]
SILENT, IMPORTANT, PRE_EXISTING, POSITIVE, NEGATIVE = 1, 2, 4, 8, 16
APP, TITLE, SUBTITLE, MESSAGE, MESSAGE_SIZE, DATE, POSITIVE_LABEL, NEGATIVE_LABEL = range(8)
LIMITS = {TITLE: 256, SUBTITLE: 256, MESSAGE: 2048}
WANTED = [APP, TITLE, SUBTITLE, MESSAGE, DATE, POSITIVE_LABEL, NEGATIVE_LABEL]
COMMANDS = {"play": 0, "pause": 1, "toggle": 2, "next": 3, "previous": 4, "volume-up": 5, "volume-down": 6, "repeat": 7,
            "shuffle": 8, "forward": 9, "back": 10, "like": 11, "dislike": 12, "bookmark": 13}


@dataclass
class Event:
    kind: int
    flags: int
    category: str
    uid: int


def event(data):
    kind, flags, category, _count, uid = struct.unpack("<BBBBI", data[:8])
    return Event(kind, flags, CATEGORIES[category] if category < len(CATEGORIES) else "Other", uid)


def request(uid, attributes=WANTED):
    """Ask for a notification's text."""
    out = struct.pack("<BI", 0, uid)
    for a in attributes:
        out += bytes([a]) + (struct.pack("<H", LIMITS[a]) if a in LIMITS else b"")
    return out


def app_request(app):
    return b"\x01" + app.encode() + b"\0\0"


def action(uid, positive):
    return struct.pack("<BIB", 2, uid, 0 if positive else 1)


class Responses:
    """Reassembles answers, which arrive split into Bluetooth-sized pieces with no framing.

    An answer only says which notification or app it is about, and is complete once every
    attribute that was asked for has arrived. Requests stay listed after we stop waiting
    for them, so a late answer is recognized and can't be mistaken for the next one."""

    def __init__(self):
        self.buffer, self.pending = b"", []

    def expect(self, subject, count):
        self.pending.append((subject, count))

    def feed(self, piece):
        """Returns finished answers: [(uid or app id, {attribute: text})]"""
        self.buffer += piece
        out = []
        while self.buffer:
            answer = self._next()
            if answer is None:
                break
            out.append(answer)
        return out

    def _next(self):
        b = self.buffer
        if b[0] == 0:
            if len(b) < 5:
                return None
            subject, i = struct.unpack_from("<I", b, 1)[0], 5
        elif b[0] == 1:
            end = b.find(b"\0", 1)
            if end < 0:
                return None
            subject, i = b[1:end].decode("utf-8", "replace"), end + 1
        else:
            subject, i = None, 0
        place = next((n for n, (s, _) in enumerate(self.pending) if s == subject), None)
        if place is None:
            self.buffer = b""
            raise ValueError("unexpected data from the phone")
        out = {}
        for _ in range(self.pending[place][1]):
            if i + 3 > len(b):
                return None
            attribute, size = b[i], struct.unpack_from("<H", b, i + 1)[0]
            if i + 3 + size > len(b):
                return None
            out[attribute] = b[i + 3:i + 3 + size].decode("utf-8", "replace")
            i += 3 + size
        self.buffer = b[i:]
        del self.pending[:place + 1]                # answers come in order: older ones were never sent
        return subject, out


# --- media ---------------------------------------------------------------------
PLAYER, QUEUE, TRACK = 0, 1, 2
SUBSCRIPTIONS = [bytes([PLAYER, 0, 1, 2]), bytes([TRACK, 0, 1, 2, 3])]
STATES = {"0": "paused", "1": "playing", "2": "rewinding", "3": "fast-forwarding"}
FIELDS = {(PLAYER, 0): "app", (PLAYER, 2): "volume", (TRACK, 0): "artist", (TRACK, 1): "album", (TRACK, 2): "title",
          (TRACK, 3): "duration"}


class NowPlaying:
    def __init__(self):
        self.info = {}

    def feed(self, data):
        """Apply one Entity Update. Returns True if something visible changed."""
        if len(data) < 3:
            return False
        value, key = data[3:].decode("utf-8", "replace"), (data[0], data[1])
        if key == (PLAYER, 1):
            state, _, rest = value.partition(",")
            new = {"state": STATES.get(state, "stopped"), "elapsed": rest.partition(",")[2]}
        elif key in FIELDS:
            new = {FIELDS[key]: value}
        else:
            return False
        changed = any(self.info.get(k) != v for k, v in new.items() if k != "elapsed")
        self.info.update(new)
        return changed

    def __str__(self):
        i = self.info
        if not i.get("title"):
            return "nothing playing"
        by = " - ".join(x for x in (i["title"], i.get("artist"), i.get("album")) if x)
        try:
            s = round(float(i.get("duration") or 0))
        except ValueError:
            s = 0
        return f"[{i.get('state', '?')}] {by}" + (f" ({s // 60}:{s % 60:02d})" if s else "")

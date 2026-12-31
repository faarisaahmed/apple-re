import asyncio
import struct

import pytest

from apple_re.phone import cli, link
from apple_re.phone import protocol as p


class FakePhone:
    """Behaves like an iPhone's notification and media services, sending 20-byte pieces."""

    def __init__(self):
        self.notify, self.writes = {}, []
        self.notes = {7: {0: "com.chat", 1: "Ana", 2: "", 3: "Hé 👋 " + "x" * 60, 5: "20260102T030405", 6: "Reply", 7: "Clear"}}

    async def start_notify(self, uuid, callback):
        self.notify[uuid] = callback

    def send(self, uuid, data, size=20):
        for i in range(0, len(data), size):
            self.notify[uuid](None, bytearray(data[i:i + size]))

    async def write_gatt_char(self, uuid, data, response):
        self.writes.append((uuid, bytes(data)))
        if uuid == p.CONTROL_POINT and data[0] == 0:
            uid = struct.unpack_from("<I", data, 1)[0]
            if uid not in self.notes:
                raise RuntimeError("Protocol Error 0xA2")
            wanted, i = [], 5
            while i < len(data):
                wanted.append(data[i])
                i += 3 if data[i] in (1, 2, 3) else 1
            out = data[:5]
            for a in wanted:
                v = self.notes[uid][a].encode()
                out += struct.pack("<BH", a, len(v)) + v
            self.send(p.DATA_SOURCE, out)
        elif uuid == p.CONTROL_POINT and data[0] == 1:
            app = data[1:data.index(b"\0", 1)]
            self.send(p.DATA_SOURCE, b"\x01" + app + b"\0\0" + struct.pack("<H", 4) + b"Chat")


def test_notifications_end_to_end():
    async def run():
        phone, shown = FakePhone(), []

        async def show(event, a, app, link_):
            shown.append((event.category, app, a[p.TITLE], a[p.MESSAGE]))
            await link_.act(event.uid, positive=False)
        task = asyncio.ensure_future(link.Phone(phone).notifications(show))
        await asyncio.sleep(0.01)
        for kind, flags, uid in ((p.ADDED, p.PRE_EXISTING, 7), (p.REMOVED, 0, 7), (p.ADDED, 0, 99), (p.ADDED, p.NEGATIVE, 7)):
            phone.send(p.NOTIFICATION_SOURCE, struct.pack("<BBBBI", kind, flags, 4, 1, uid))
        await asyncio.sleep(0.05)
        task.cancel()
        return phone, shown
    phone, shown = asyncio.run(run())
    assert shown == [("Social", "Chat", "Ana", "Hé 👋 " + "x" * 60)], "old, removed and vanished ones are skipped"
    assert phone.writes[-1] == (p.CONTROL_POINT, b"\x02\x07\0\0\0\x01")


def test_answers_split_at_every_size():
    whole = b"\0" + struct.pack("<I", 5) + b"".join(struct.pack("<BH", a, len(v)) + v for a, v in ((0, b"id"), (1, "é".encode()), (3, b"")))
    for size in range(1, len(whole) + 1):
        r = p.Responses()
        r.expect(5, 3)
        results = [r.feed(whole[i:i + size]) for i in range(0, len(whole), size)]
        assert results[:-1] == [[]] * (len(results) - 1) and results[-1] == [(5, {0: "id", 1: "é", 3: ""})]
    r = p.Responses()
    for junk in (b"late", b"\x09"):
        with pytest.raises(ValueError):
            r.feed(junk)


def test_requests():
    assert p.request(1, [p.APP, p.TITLE]) == b"\0\x01\0\0\0\0\x01\0\x01"
    assert p.app_request("a.b") == b"\x01a.b\0\0" and p.event(b"\0\x08\x01\x02\x04\0\0\0").category == "Incoming call"


def test_now_playing():
    s = p.NowPlaying()
    assert str(s) == "nothing playing"
    assert s.feed(b"\x02\x02\x00Song") and s.feed(b"\x02\x00\x00Ana") and s.feed(b"\x02\x03\x00125.4")
    assert s.feed(b"\x00\x01\x001,1.0,3.2") and not s.feed(b"\x00\x01\x001,1.0,9.9"), "elapsed time alone is not news"
    assert str(s) == "[playing] Song - Ana (2:05)" and not s.feed(b"\x02")


def test_text_from_strangers_is_cleaned():
    assert cli.clean("hi\x1b[2J\nthere\x07 é👋") == "hi [2J there  é👋"


def test_clear_message_when_not_on_linux(monkeypatch):
    monkeypatch.setattr(link.sys, "platform", "darwin")
    with pytest.raises(ValueError, match="needs Linux"):
        link._imports()


def test_pairing_against_a_simulated_bluez(monkeypatch):
    dbus = pytest.importorskip("dbus_fast")
    V, calls, exported = dbus.Variant, [], {}
    phone = {"Paired": V("b", False), "Address": V("s", "AA:BB"), "Alias": V("s", "iPhone"), "UUIDs": V("as", [p.ANCS.upper()])}
    tree = {"/org/bluez/hci0": {"org.bluez.LEAdvertisingManager1": {}}, "/org/bluez/hci0/dev": {"org.bluez.Device1": phone}}

    class Bus:
        def export(self, path, interface):
            exported[path] = interface

        def disconnect(self):
            calls.append("disconnect")

    class Interface:
        def __getattr__(self, name):
            async def call(*args):
                calls.append((name, *args))
                if name == "call_register_advertisement":
                    phone["Paired"] = V("b", True)      # the user taps Pair on the iPhone
                return False
            return call

    async def bus():
        return Bus()

    async def objects(_):
        return tree

    async def interface(*_):
        return Interface()
    monkeypatch.setattr(link, "_imports", lambda: None)
    monkeypatch.setattr(link, "_bus", bus)
    monkeypatch.setattr(link, "_objects", objects)
    monkeypatch.setattr(link, "_interface", interface)
    assert asyncio.run(link.pair("desk", lambda code: True, 3)) == ("AA:BB", "iPhone")
    assert exported[link.PATH + "/ad"].SolicitUUIDs == [p.ANCS] and exported[link.PATH + "/ad"].LocalName == "desk"
    names = [c[0] for c in calls if c != "disconnect"]
    assert "set_trusted" in names and names[-3:] == ["call_unregister_advertisement", "call_unregister_agent", "set_pairable"]
    assert calls[-2] == ("set_pairable", False) and calls[-1] == "disconnect", "the adapter is left as it was"
    phone["Paired"] = V("b", False)
    assert asyncio.run(link.phones()) == []
    phone["Paired"] = V("b", True)
    assert asyncio.run(link.phones()) == [("AA:BB", "iPhone")]

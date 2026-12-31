from apple_re.nearby import ble, lan, trackers


def pods(status, batteries, flags, model=0x1420):
    return bytes([1]) + model.to_bytes(2, "big") + bytes([status, batteries, flags]) + bytes(19)


def test_airpods_battery():
    # reported by one bud, then by the other: the same state must come out
    a = ble.pods(pods(0x22, 0x8A, 0x15))
    b = ble.pods(pods(0x08, 0xA8, 0x25))
    assert (a.left, a.right, a.case, a.charging, a.in_ear) == (100, 80, 50, (True, False, False), (True, False))
    assert (b.left, b.right, b.case, b.charging, b.in_ear) == (100, 80, 50, (True, False, False), (True, False))
    assert a.model == "AirPods Pro 2" and a.describe() == "left 100% charging, right 80%, case 50%"
    assert ble.pods(pods(0x20, 0xFF, 0x0F)).describe() == "battery unknown"
    m = ble.pods(pods(0, 0xF7, 0x1F, 0x0A20))
    assert m.single and m.describe() == "battery 70% charging"
    assert ble.pods(bytes([6]) + bytes(16)) is None and ble.pods(b"") is None


def test_messages_and_trackers():
    data = bytes([0x10, 2, 0x47, 0, 0x12, 2, 0x10, 0, 0x12, 25, 1])
    assert [k for k, _ in ble.messages(data)] == [0x10, 0x12], "a truncated message ends parsing"
    assert ble.activity(b"\x47") == "in use"
    t = ble.tracker(bytes([0x50]) + bytes(24))
    assert (t.kind, t.battery, t.separated) == ("AirTag", "medium", True)
    assert not ble.tracker(b"\x20\x00").separated and ble.tracker(b"\x00" * 7) is None
    assert ble.airplay_address(bytes.fromhex("1348c00002071b58")) == "192.0.2.7"


def test_tracker_history(tmp_path):
    clock = [1000.0]
    path = tmp_path / "x" / "t.json"
    h = trackers.History(path, lambda: clock[0])
    assert trackers.concern(h.add("k", "AirTag", -70, "home")) is None
    h.save()
    clock[0] += 3600
    h = trackers.History(path, lambda: clock[0])
    s = h.add("k", "AirTag", -60, "work")
    assert trackers.concern(s) == "seen in home and work" and s["best"] == -60 and s["first"] == 1000
    h.save()
    clock[0] += trackers.KEEP + 1
    assert trackers.History(path, lambda: clock[0]).seen == {}
    payload = bytes([0x10]) + bytes(range(24))
    assert trackers.identity(payload) == bytes(range(22)).hex() and trackers.identity(b"\x10\x00") is None


def test_network_devices_are_merged():
    found = [("_raop._tcp.local.", "AABBCC@Living Room", "tv.local.", ["10.0.0.2"], {"am": "AppleTV14,1", "ov": "27.2"}),
             ("_airplay._tcp.local.", "Living Room", "tv.local.", ["10.0.0.2", "fe80::1"],
              {"model": "AppleTV14,1", "osvers": "27.2", "features": "0x281,0x10000"}),
             ("_sleep-proxy._udp.local.", "70-35-60-63 x", "TV.local.", [], {}),
             ("_hap._tcp.local.", "Lamp", "lamp.local.", ["10.0.0.3"], {"md": "L1"})]
    lamp, tv = lan.merge(found)
    assert (tv["name"], tv["model"], tv["os"], len(tv["services"]), len(tv["addresses"])) == ("Living Room", "AppleTV14,1", "27.2", 3, 2)
    assert tv["features"] == ["video", "screen mirroring", "audio", "transient pairing"] and lamp["model"] == "L1"
    assert lan.features("junk") == []

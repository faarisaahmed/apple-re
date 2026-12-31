"""Apple devices and services announced on the local network (Bonjour). Listens; doesn't connect."""
import time

SERVICES = {"_airplay._tcp.local.": "AirPlay", "_raop._tcp.local.": "AirPlay audio", "_companion-link._tcp.local.": "Companion",
            "_hap._tcp.local.": "HomeKit", "_homekit._tcp.local.": "Home hub", "_sleep-proxy._udp.local.": "Sleep proxy",
            "_apple-mobdev2._tcp.local.": "iPhone Wi-Fi sync", "_airport._tcp.local.": "AirPort",
            "_rfb._tcp.local.": "Screen Sharing", "_smb._tcp.local.": "File Sharing", "_ssh._tcp.local.": "SSH"}
MODELS = {"AppleTV5,3": "Apple TV HD", "AppleTV6,2": "Apple TV 4K (1st gen)", "AppleTV11,1": "Apple TV 4K (2nd gen)",
          "AppleTV14,1": "Apple TV 4K (3rd gen)", "AudioAccessory1,1": "HomePod", "AudioAccessory1,2": "HomePod",
          "AudioAccessory5,1": "HomePod mini", "AudioAccessory6,1": "HomePod (2nd gen)"}
FEATURES = {0: "video", 1: "photos", 7: "screen mirroring", 9: "audio", 40: "buffered audio", 41: "multi-room (PTP)",
            46: "HomeKit pairing", 48: "transient pairing"}


def features(text):
    """'0x4A7FCFD5,0x174FDE' (low word first) to a list of names."""
    try:
        low, _, high = text.partition(",")
        bits = int(low, 16) | (int(high, 16) << 32 if high else 0)
    except ValueError:
        return []
    return [name for bit, name in FEATURES.items() if bits >> bit & 1]


def merge(found):
    """found: [(service type, instance name, host, [addresses], {txt})] to one record per device."""
    devices = {}
    for service, name, host, addresses, txt in found:
        d = devices.setdefault(host.lower() or name, {"name": "", "host": host.rstrip("."), "addresses": set(),
                                                      "model": "", "os": "", "services": set(), "features": []})
        d["addresses"].update(addresses)
        d["services"].add(SERVICES.get(service, service))
        # "AABBCCDDEEFF@Kitchen" for AirPlay audio, numbers for sleep proxies
        label = name.partition("@")[2] if service.startswith("_raop") else name
        if not d["name"] or service.startswith("_airplay"):
            if not service.startswith("_sleep-proxy"):
                d["name"] = label
        d["model"] = d["model"] or txt.get("model") or txt.get("rpmd") or txt.get("am") or txt.get("md") or ""
        d["os"] = d["os"] or txt.get("osvers") or txt.get("ov") or ""
        if service.startswith("_airplay") and txt.get("features"):
            d["features"] = features(txt["features"])
    return sorted(devices.values(), key=lambda d: (d["name"] or d["host"]).casefold())


def browse(seconds):
    try:
        from zeroconf import ServiceBrowser, ServiceListener, Zeroconf
    except ImportError:
        raise ValueError("network discovery needs zeroconf: pip install 'apple-re[nearby]'")
    names = set()

    class Listener(ServiceListener):
        def add_service(self, zc, kind, name):
            names.add((kind, name))

        def update_service(self, zc, kind, name):
            pass

        def remove_service(self, zc, kind, name):
            names.discard((kind, name))

    zc, found = Zeroconf(), []
    try:
        ServiceBrowser(zc, list(SERVICES), Listener())
        time.sleep(seconds)
        for kind, name in sorted(names):
            info = zc.get_service_info(kind, name, 1500)
            if info is None:
                continue
            txt = {k.decode("utf-8", "replace").lower(): (v or b"").decode("utf-8", "replace")
                   for k, v in info.properties.items()}
            found.append((kind, name[:-len(kind) - 1], info.server or "", info.parsed_addresses(), txt))
    finally:
        zc.close()
    return merge(found)

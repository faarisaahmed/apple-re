"""Bluetooth side of the iPhone link. Linux only: macOS hides these services from apps."""
import asyncio
import sys

from . import protocol as p

PATH = "/re/apple"
BLUEZ = "org.bluez"


def _imports():
    if not sys.platform.startswith("linux"):
        raise ValueError("this needs Linux: macOS doesn't let apps use an iPhone's notification service")
    try:
        import bleak
        import dbus_fast
    except ImportError:
        raise ValueError("this needs bleak: pip install 'apple-re[nearby]'")
    return bleak, dbus_fast


async def _bus():
    from dbus_fast import BusType
    from dbus_fast.aio import MessageBus
    return await MessageBus(bus_type=BusType.SYSTEM).connect()


async def _objects(bus):
    node = await bus.introspect(BLUEZ, "/")
    manager = bus.get_proxy_object(BLUEZ, "/", node).get_interface("org.freedesktop.DBus.ObjectManager")
    return await manager.call_get_managed_objects()


async def _interface(bus, path, name):
    return bus.get_proxy_object(BLUEZ, path, await bus.introspect(BLUEZ, path)).get_interface(name)


async def pair(name, confirm, seconds=120):
    """Advertise as an accessory that wants notifications, and wait for an iPhone to bond."""
    _imports()
    from dbus_fast import Variant
    from dbus_fast.constants import PropertyAccess
    from dbus_fast.errors import DBusError
    from dbus_fast.service import ServiceInterface, dbus_property, method

    class Advertisement(ServiceInterface):
        def __init__(self):
            super().__init__("org.bluez.LEAdvertisement1")

        @method()
        def Release(self):
            pass

        @dbus_property(access=PropertyAccess.READ)
        def Type(self) -> "s":  # noqa: F821
            return "peripheral"

        @dbus_property(access=PropertyAccess.READ)
        def SolicitUUIDs(self) -> "as":  # noqa: F722
            return [p.ANCS]                         # tells the iPhone why we want to connect

        @dbus_property(access=PropertyAccess.READ)
        def LocalName(self) -> "s":  # noqa: F821
            return name

        @dbus_property(access=PropertyAccess.READ)
        def Discoverable(self) -> "b":  # noqa: F821
            return True

    class Agent(ServiceInterface):
        def __init__(self):
            super().__init__("org.bluez.Agent1")

        @method()
        def Release(self):
            pass

        @method()
        async def RequestConfirmation(self, device: "o", passkey: "u"):  # noqa: F821
            if not await asyncio.to_thread(confirm, f"{passkey:06d}"):
                raise DBusError("org.bluez.Error.Rejected", "code did not match")

        @method()
        def RequestAuthorization(self, device: "o"):  # noqa: F821
            raise DBusError("org.bluez.Error.Rejected", "pairing without a code is not accepted")

        @method()
        def Cancel(self):
            pass

    bus = await _bus()
    objects = await _objects(bus)
    adapter = next((path for path, i in objects.items() if "org.bluez.LEAdvertisingManager1" in i), None)
    if adapter is None:
        raise ValueError("no Bluetooth adapter that can advertise")
    before = {path for path, i in objects.items() if i.get("org.bluez.Device1", {}).get("Paired", Variant("b", False)).value}
    bus.export(PATH + "/ad", Advertisement())
    bus.export(PATH + "/agent", Agent())
    settings = await _interface(bus, adapter, "org.bluez.Adapter1")
    was_pairable = await settings.get_pairable()
    agents = await _interface(bus, "/org/bluez", "org.bluez.AgentManager1")
    ads = await _interface(bus, adapter, "org.bluez.LEAdvertisingManager1")
    await agents.call_register_agent(PATH + "/agent", "DisplayYesNo")
    try:
        await agents.call_request_default_agent(PATH + "/agent")
        await settings.set_pairable(True)
        await ads.call_register_advertisement(PATH + "/ad", {})
        for _ in range(seconds):
            await asyncio.sleep(1)
            for path, i in (await _objects(bus)).items():
                device = i.get("org.bluez.Device1")
                if device and path not in before and device["Paired"].value:
                    trust = await _interface(bus, path, "org.bluez.Device1")
                    await trust.set_trusted(True)   # lets the phone reconnect by itself
                    return device["Address"].value, device["Alias"].value
        raise ValueError("no iPhone paired in time")
    finally:
        for undo in (lambda: ads.call_unregister_advertisement(PATH + "/ad"),
                     lambda: agents.call_unregister_agent(PATH + "/agent"),
                     lambda: settings.set_pairable(was_pairable)):
            try:
                await undo()
            except DBusError:
                pass                                # never registered, or BlueZ already dropped it
        bus.disconnect()


async def phones():
    """[(address, name)] of paired devices that offer Apple's notification service."""
    _imports()
    bus = await _bus()
    try:
        out = []
        for i in (await _objects(bus)).values():
            d = i.get("org.bluez.Device1")
            if d and d["Paired"].value and p.ANCS in [u.lower() for u in d["UUIDs"].value]:
                out.append((d["Address"].value, d["Alias"].value))
        return out
    finally:
        bus.disconnect()


def _errors():
    """bleak's own exception, if it is installed."""
    try:
        from bleak.exc import BleakError
        return (BleakError,)
    except ImportError:
        return ()


class Phone:
    """Notifications and media control over an existing pairing."""

    def __init__(self, client):
        self.client, self.responses, self.lock = client, p.Responses(), asyncio.Lock()
        self.waiting, self.apps = (None, None), {}  # (subject, future)

    async def _ask(self, payload, subject, count, timeout=10):
        async with self.lock:
            answer = asyncio.get_running_loop().create_future()
            self.waiting = subject, answer
            self.responses.expect(subject, count)
            await self.client.write_gatt_char(p.CONTROL_POINT, payload, response=True)
            return await asyncio.wait_for(answer, timeout)

    def _data(self, _, piece):
        subject, answer = self.waiting
        try:
            done = self.responses.feed(bytes(piece))
        except ValueError as e:
            if answer and not answer.done():
                answer.set_exception(e)
            return
        for about, attributes in done:
            if about == subject and not answer.done():
                answer.set_result(attributes)

    async def app_name(self, app):
        if app not in self.apps:
            try:
                self.apps[app] = (await self._ask(p.app_request(app), app, 1)).get(0) or app
            except (asyncio.TimeoutError, ValueError, *_errors()):  # the app may be gone; its id will do
                self.apps[app] = app
        return self.apps[app]

    async def notifications(self, show, existing=False, log=print):
        """await show(event, attributes, app name, phone) for each notification, forever."""
        queue = asyncio.Queue()
        await self.client.start_notify(p.DATA_SOURCE, self._data)
        await self.client.start_notify(p.NOTIFICATION_SOURCE, lambda _, d: queue.put_nowait(p.event(bytes(d))))
        while True:
            e = await queue.get()
            if e.kind == p.REMOVED or (e.flags & p.PRE_EXISTING and not existing):
                continue
            try:
                attributes = await self._ask(p.request(e.uid), e.uid, len(p.WANTED))
            except (asyncio.TimeoutError, ValueError) as error:
                log(f"missed one {e.category.lower()} notification: {str(error) or 'no answer from the iPhone'}")
                continue
            except Exception as error:
                if "0xa2" in str(error).lower():    # dismissed before we could read it
                    continue
                raise
            await show(e, attributes, await self.app_name(attributes.get(p.APP, "")), self)

    async def act(self, uid, positive):
        async with self.lock:
            await self.client.write_gatt_char(p.CONTROL_POINT, p.action(uid, positive), response=True)

    async def now_playing(self, show):
        state = p.NowPlaying()
        await self.client.start_notify(p.ENTITY_UPDATE, lambda _, d: state.feed(bytes(d)) and show(state))
        for s in p.SUBSCRIPTIONS:
            await self.client.write_gatt_char(p.ENTITY_UPDATE, s, response=True)
        return state

    async def command(self, name):
        await self.client.start_notify(p.REMOTE_COMMAND, lambda *_: None)
        await self.client.write_gatt_char(p.REMOTE_COMMAND, bytes([p.COMMANDS[name]]), response=True)


async def connect(use, address=None, stay=True, log=print, pause=5):
    """Run `await use(Phone)` against a paired iPhone. With stay, reconnect whenever it comes back in range."""
    bleak, _ = _imports()
    if address is None:
        known = await phones()
        if not known:
            raise ValueError("no paired iPhone; run `apple phone pair` first")
        address = known[0][0]
    told = False
    while True:
        gone = asyncio.Event()
        client = bleak.BleakClient(address, disconnected_callback=lambda _: gone.set(), timeout=30)
        try:
            await client.connect()
        except (*_errors(), asyncio.TimeoutError, OSError) as e:
            if not stay:
                raise ValueError(f"could not reach the iPhone: {e or 'no answer'}")
            if not told:
                log("Waiting for the iPhone to come in range...")
                told = True
            await asyncio.sleep(pause)
            continue
        if told:
            log("Connected again.")
            told = False
        work, lost = asyncio.ensure_future(use(Phone(client))), asyncio.ensure_future(gone.wait())
        try:
            await asyncio.wait({work, lost}, return_when=asyncio.FIRST_COMPLETED)
            await asyncio.sleep(0)                  # let a disconnect that caused an error be noticed
            if work.done() and not gone.is_set():
                try:
                    return work.result()
                except _errors() as e:
                    raise ValueError(f"the iPhone refused: {e}. Check Settings > Bluetooth > (i) next to this computer "
                                     "> Share System Notifications.")
            if not stay:
                raise ValueError("the iPhone disconnected")
        finally:
            work.cancel()
            lost.cancel()
            await asyncio.gather(work, lost, return_exceptions=True)
            try:
                await client.disconnect()
            except (*_errors(), OSError):
                pass
        log("The iPhone disconnected.")
        told = True
        await asyncio.sleep(pause)

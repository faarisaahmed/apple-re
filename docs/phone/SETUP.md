# iPhone notifications on Linux

**Not yet tried on real hardware.** The protocol code is tested against a simulated phone and a simulated Bluetooth system.

You need Linux with BlueZ 5.50 or newer, a Bluetooth 4.0+ adapter, and `notify-send` for pop-ups.

```
apple phone pair              # then on the iPhone: Settings > Bluetooth, tap this computer
apple phone notifications     # leave running
apple phone music             # follow what's playing
apple phone music next        # or play, pause, volume-up, ...
```

If the iPhone asks to share notifications, allow it. The switch is also under Settings > Bluetooth > (i) next to the computer.

This uses two services Apple documents for accessories, the same ones smartwatches use: Apple Notification Center Service and Apple Media Service. macOS hides both from apps, so it can't run on a Mac.

If something fails, `bluetoothctl info <address>` should list UUID `7905f431-b5ce-4e99-a40f-4b1e122d00d0`, and `btmon` shows the traffic.

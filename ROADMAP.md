# Ideas, ranked

Everything we could think of that would make an iPhone or Mac less necessary, and what happened to it.

## Built
AirDrop · encrypted backups · Messages · Notes · Photos · public shared albums · contacts · calls · reminders · Safari · voice memos · Music library history · AirPods battery · tracker detection · network device list · iPhone notifications and music control on Linux (needs a hardware test) · the hidden code in the pairing cloud ([format](docs/paircode/FORMAT.md))

## Next: worth doing, looks possible

| Idea | Why it's good | What's in the way |
|---|---|---|
| Try a real encrypted iPhone backup | Proves the headline feature | Needs a phone and a cable |
| Try `apple paircode scan` on a real Apple Watch or iPhone in setup | Shows what the devices really send | Needs one that is being set up |
| Try `apple phone` on real Linux | Notifications on a PC, like a watch | Needs a Linux machine with Bluetooth, such as the Raspberry Pi |
| Music sync protocol | Nobody has documented it | Can we see the decrypted traffic? See [notes](docs/music/SYNC.md) |
| Health data as CSV | Years of steps, sleep and heart rate | In encrypted backups; layout to work out |
| Wallet passes | Boarding passes and tickets anywhere | In backups; passes are zip files with JSON |
| WhatsApp and other apps from a backup | The same trick, other apps | Each app has its own database |
| Locked notes, with the password | Completes Notes | Needs a sample made by Apple's code |
| Shortcuts to readable text | Back up and review automations | File wrapper is signed |
| Live iCloud data (Photos, Drive, Notes) | No cable needed | Real sign-in with two-factor; may not work with Advanced Data Protection |
| Universal Clipboard and Handoff on Linux | Copy on the phone, paste on a PC | Keys sync through iCloud Keychain |
| NameDrop | Fun | Needs raw Bluetooth captures; see airdrop-re |

## Already done well by others: use theirs

| Want | Use |
|---|---|
| Show an iPhone screen on Linux (AirPlay) | UxPlay |
| Stream audio to Linux | shairport-sync |
| Apple TV remote, send to HomePod | pyatv |
| Full AirPods control | LibrePods |
| Locate your own AirTags | FindMy.py |
| iMessage on other systems | OpenBubbles (its docs say Apple hardware is needed to activate) |
| iCloud from Python | pyicloud |

## Probably out of reach
- **Apple Pay:** card keys never leave a secure chip.
- **Playing Apple Music in our own client:** FairPlay DRM, which we don't touch.
- **FaceTime:** joining from a browser link already works.

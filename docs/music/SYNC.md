# iCloud Music Library sync

What we know so far. **No sync traffic has been captured yet.** This comes from the config Apple serves to every Mac (cached by `itunescloudd`) and from strings in Music.app.

- **It appears to be DAAP**, the old iTunes sharing protocol, over HTTPS. The config section `library-daap` names database 1 "iCloud Library" at `https://librarydaap.itunes.apple.com/WebObjects/MZDaap.woa/daap`. Purchases use `purchase-daap` on another host.
- **Requests the config names:** databases, items, containers, groups, edit, update, cloudAdd, addFavorite, pins, collaboration, process, getgeniusitems, cloudArtworkInfo, cloudLyricsInfo.
- **Signing:** all of those are listed under `sign-sap-request`, so the client signs them with FairPlay code. Not known: whether the server rejects unsigned ones. We don't reimplement the signing.
- **Polling:** `update-polling-frequency-secs` is 900. Music.app logs a `cloudMusicLastDAAPServerRevision`, which suggests incremental sync.
- **Edit commands in Music.app:** `eAddLibraryTrack`, `eRemoveTrack`, `eAddPlaylistItem`, `eMovePlaylistItem`, `eRemovePlaylistItem`, `eSetName`, `eSetDescription`, `eSetReactionOnItem` and others.

## Next experiment

Run `apple music watch`, make one edit at a time on another device, and note which fields change and how long it takes.

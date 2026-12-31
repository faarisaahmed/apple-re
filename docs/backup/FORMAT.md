# iPhone backups

Follows the publicly documented scheme. Checked with backups our tests encrypt the same way, not yet with a real phone.

- `Manifest.plist`: device details, `IsEncrypted`, `BackupKeyBag`, `ManifestKey`.
- `Manifest.db`: SQLite table `Files(fileID, domain, relativePath, flags, file)`. Flags 1 is a file, 2 a folder. In an encrypted backup the database itself is encrypted with `ManifestKey`.
- `fileID` is `SHA1("<domain>-<relativePath>")`, so one file can be found by primary key. Searching by name instead can scan the whole table.
- Data: `<first two characters of fileID>/<fileID>`.
- `file`: an archived plist with `Size`, `LastModified` and, when encrypted, `EncryptionKey`.

**Keys.** The key bag is a list of `tag, u32 big-endian length, value`. The second `UUID` tag starts the per-class list.

1. `k1 = PBKDF2-SHA256(password, DPSL, DPIC rounds)`, then `k2 = PBKDF2-SHA1(k1, SALT, ITER rounds)`.
2. Each class key `WPKY` is unwrapped (RFC 3394) with `k2`.
3. A file key is `u32 little-endian class` followed by 40 wrapped bytes, unwrapped with that class key.
4. Contents are AES-256-CBC with a zero IV, cut to `Size`.

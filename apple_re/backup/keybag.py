"""Unlock the key bag of an encrypted iPhone backup.

The bag is a list of 4-letter tags with 32-bit big-endian lengths. The password is
stretched twice (PBKDF2-SHA256, then PBKDF2-SHA1) into a key that unwraps one key
per protection class (RFC 3394). Each file's own key is wrapped by its class key.
"""
import hashlib
import struct

from cryptography.hazmat.primitives.keywrap import InvalidUnwrap, aes_key_unwrap

WRAPPED_BY_PASSWORD = 2


class WrongPassword(ValueError):
    pass


class Keybag:
    def __init__(self, data):
        self.header, self.classes, self.keys = {}, {}, {}
        current, i = None, 0
        while i + 8 <= len(data):
            tag, size = data[i:i + 4].decode("ascii", "replace"), struct.unpack_from(">I", data, i + 4)[0]
            value = data[i + 8:i + 8 + size]
            if len(value) != size:
                raise ValueError("truncated key bag")
            i += 8 + size
            if tag == "UUID" and "UUID" in self.header:      # the second UUID starts the class list
                current = {}
            if current is None:
                self.header[tag] = value
            elif tag == "CLAS":
                self.classes[int.from_bytes(value, "big")] = current
            else:
                current[tag] = value

    def _int(self, tag):
        return int.from_bytes(self.header[tag], "big")

    def unlock(self, password):
        key = password.encode("utf-8")
        try:
            if "DPSL" in self.header:                        # iOS 10.2 and newer
                key = hashlib.pbkdf2_hmac("sha256", key, self.header["DPSL"], self._int("DPIC"), 32)
            key = hashlib.pbkdf2_hmac("sha1", key, self.header["SALT"], self._int("ITER"), 32)
        except KeyError as e:
            raise ValueError(f"key bag is missing {e}")
        for number, c in self.classes.items():
            if int.from_bytes(c.get("WRAP", b"\0"), "big") & WRAPPED_BY_PASSWORD and "WPKY" in c:
                try:
                    self.keys[number] = aes_key_unwrap(key, c["WPKY"])
                except InvalidUnwrap:
                    raise WrongPassword("wrong backup password")
        if not self.keys:
            raise ValueError("key bag has no password-protected keys")

    def unwrap(self, blob):
        """blob: little-endian class number, then the wrapped file key."""
        number = struct.unpack_from("<I", blob)[0]
        if number not in self.keys:
            raise ValueError(f"no key for protection class {number}")
        try:
            return aes_key_unwrap(self.keys[number], bytes(blob[4:]))
        except (InvalidUnwrap, ValueError):
            raise ValueError("a file's key is damaged")

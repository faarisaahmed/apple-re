"""A small schema-less protobuf reader: enough to walk Apple's messages."""


class Message:
    """Fields by number. get() returns the first value, all() every value."""

    def __init__(self, data):
        self.fields = {}
        i, end = 0, len(data)
        while i < end:
            key, i = _varint(data, i)
            number, wire = key >> 3, key & 7
            if number == 0:
                raise ValueError("bad protobuf field number")
            if wire == 0:
                value, i = _varint(data, i)
            elif wire in (1, 5):
                size = 8 if wire == 1 else 4
                value, i = data[i:i + size], i + size
            elif wire == 2:
                size, i = _varint(data, i)
                value, i = data[i:i + size], i + size
            else:
                raise ValueError(f"unsupported protobuf wire type {wire}")
            if i > end:
                raise ValueError("truncated protobuf message")
            self.fields.setdefault(number, []).append(value)

    def all(self, number):
        return self.fields.get(number, [])

    def get(self, number, default=None):
        return self.fields[number][0] if number in self.fields else default

    def int(self, number, default=0):
        """Signed 32/64-bit integer field."""
        v = self.get(number, default)
        if not isinstance(v, int):
            raise ValueError(f"field {number} is not an integer")
        return v - (1 << 64) if v >= 1 << 63 else v

    def text(self, number, default=""):
        v = self.get(number)
        return v.decode("utf-8", "replace") if isinstance(v, bytes) else default

    def message(self, number):
        v = self.get(number)
        return Message(v if isinstance(v, bytes) else b"")

    def messages(self, number):
        return [Message(v) for v in self.all(number) if isinstance(v, bytes)]

    def __contains__(self, number):
        return number in self.fields


def _varint(data, i):
    value = shift = 0
    while True:
        if i >= len(data) or shift > 63:
            raise ValueError("truncated protobuf varint")
        byte = data[i]
        i += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, i
        shift += 7

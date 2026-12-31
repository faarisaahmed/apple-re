"""Reader for NeXT/Apple "typedstream" archives (NSArchiver).

Messages stores rich text this way in `attributedBody`. Written against samples
made with Apple's own NSArchiver; see tools/make_fixtures.py.

Every value is preceded by a type string. Type strings, objects and C strings are
written once and then referred to by index. Lead bytes: 0x81/0x82 = 16/32-bit
integer follows, 0x83 = float, 0x84 = new item, 0x85 = nil, 0x86 = end of object,
0x87 = 64-bit integer; anything else is a small integer or, from 0x92 up, a reference.
"""
import struct

NEW, NIL, END = 0x84, 0x85, 0x86
MAX_DEPTH = 64


class Obj:
    """An archived object of a class we don't convert."""

    def __init__(self, cls=None):
        self.cls, self.contents, self.value = cls, [], None

    def __repr__(self):
        return f"<{self.cls} {self.contents}>"


class _Reader:
    def __init__(self, data):
        self.d, self.i, self.strings, self.objects, self.depth = data, 0, [], [], 0

    def take(self, n):
        if n < 0 or self.i + n > len(self.d):
            raise ValueError("truncated typedstream")
        out = self.d[self.i:self.i + n]
        self.i += n
        return out

    def byte(self):
        return self.take(1)[0]

    def integer(self, signed=True, head=None):
        head = self.byte() if head is None else head
        if head == 0x81:
            return struct.unpack("<h" if signed else "<H", self.take(2))[0]
        if head == 0x82:
            return struct.unpack("<i" if signed else "<I", self.take(4))[0]
        if head == 0x87:
            return struct.unpack("<q" if signed else "<Q", self.take(8))[0]
        if 0x83 <= head <= 0x91:
            raise ValueError(f"unexpected typedstream tag {head:#x}")
        return head - 256 if signed and head > 127 else head

    def reference(self, table, head):
        index = self.integer(True, head) + 110
        if not 0 <= index < len(table):
            raise ValueError("bad typedstream reference")
        return table[index]

    def string(self):
        head = self.byte()
        if head == NIL:
            return None
        if head != NEW:
            return self.reference(self.strings, head)
        s = self.take(self.integer(False))
        self.strings.append(s)
        return s

    def cls(self):
        head = self.byte()
        if head == NIL:
            return None
        if head != NEW:
            return self.reference(self.objects, head)
        name = (self.string() or b"").decode("ascii", "replace")
        self.integer()                               # class version
        chain = [name]
        self.objects.append(chain)
        chain += self.cls() or []                    # superclass
        return chain

    def object(self):
        head = self.byte()
        if head == NIL:
            return None
        if head != NEW:
            return self.reference(self.objects, head)
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ValueError("typedstream is nested too deeply")
        o = Obj()
        self.objects.append(o)
        o.cls = self.cls() or [""]
        while self.d[self.i:self.i + 1] != bytes([END]):
            o.contents += self.group()
        self.i += 1
        self.depth -= 1
        _convert(o)
        return o

    def group(self):
        types = (self.string() or b"").decode("latin-1")
        out, pos = [], 0
        while pos < len(types):
            value, pos = self.value(types, pos)
            out.append(value)
        return out

    def value(self, types, pos):
        t = types[pos]
        if t in "cCB":
            v = self.byte()
            return (v - 256 if t == "c" and v > 127 else v), pos + 1
        if t in "silq":
            return self.integer(True), pos + 1
        if t in "SILQ":
            return self.integer(False), pos + 1
        if t in "fd":
            head = self.byte()
            if head == 0x83:
                return struct.unpack("<f" if t == "f" else "<d", self.take(4 if t == "f" else 8))[0], pos + 1
            return float(self.integer(True, head)), pos + 1
        if t == "@":
            return self.object(), pos + 1
        if t == "#":
            return self.cls(), pos + 1
        if t == "+":
            return self.take(self.integer(False)), pos + 1
        if t == ":":
            return self.string(), pos + 1
        if t == "*":
            head = self.byte()
            if head == NIL:
                return None, pos + 1
            if head != NEW:
                return self.reference(self.objects, head), pos + 1
            s = self.string()
            self.objects.append(s)
            return s, pos + 1
        if t == "[":
            end = pos + 1
            while types[end:end + 1].isdigit():
                end += 1
            count = int(types[pos + 1:end] or 0)
            if types[end:end + 1] in ("c", "C"):
                value, end = self.take(count), end + 1
            else:
                value, after = [], end
                for _ in range(count):
                    v, after = self.value(types, end)
                    value.append(v)
                end = after
            return value, end + 1
        if t == "{":
            end = types.index("=", pos) + 1
            value = []
            while types[end] != "}":
                v, end = self.value(types, end)
                value.append(v)
            return value, end + 1
        raise ValueError(f"unknown typedstream type {t!r}")


def _plain(v):
    return v.value if isinstance(v, Obj) and v.value is not None else v


def _convert(o):
    """Give Foundation value classes a Python value."""
    names, c = o.cls, o.contents
    if "NSString" in names and c and isinstance(c[0], bytes):
        o.value = c[0].decode("utf-8", "replace")
    elif "NSDictionary" in names:
        items = [_plain(v) for v in c[1:]]
        o.value = {k: v for k, v in zip(items[::2], items[1::2]) if isinstance(k, str)}
    elif "NSArray" in names or "NSSet" in names:
        o.value = [_plain(v) for v in c[1:]]
    elif "NSNumber" in names or "NSDate" in names:
        o.value = c[-1] if c else None
    elif "NSURL" in names:
        o.value = next((_plain(v) for v in reversed(c) if isinstance(_plain(v), str)), None)
    elif "NSData" in names:
        o.value = next((v for v in c if isinstance(v, bytes)), b"")


def load(data):
    """Return the root values of an archive."""
    r = _Reader(bytes(data))
    if r.byte() != 4 or r.take(r.byte()) != b"streamtyped":
        raise ValueError("not a little-endian typedstream")
    r.integer()                                      # system version
    out = []
    while r.i < len(r.d):
        out += r.group()
    return out


def attributed_string(data):
    """Return (text, [(start, length, attributes)]). Offsets count UTF-16 units."""
    try:
        root = load(data)[0]
        if not isinstance(root, Obj) or "NSAttributedString" not in root.cls:
            raise ValueError("archive does not hold an attributed string")
        text = _plain(root.contents[0])
        rest, runs, known, start, i = root.contents[1:], [], [], 0, 0
        while i + 1 < len(rest):
            index, length = rest[i], rest[i + 1]
            i += 2
            if index == len(known) + 1:              # first use of an attribute set
                known.append(_plain(rest[i]) or {})
                i += 1
            runs.append((start, length, known[index - 1]))
            start += length
        return text, runs
    except (IndexError, TypeError, struct.error) as e:
        raise ValueError(f"malformed attributed string: {e}")

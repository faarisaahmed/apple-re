"""Decode a note's body and its tables into Markdown.

Bodies are gzipped protobuf. Tables are a separate conflict-free replicated
document. Field numbers follow apple_cloud_notes_parser's published schema and were
checked against notes and tables made with Apple's own NotesShared code.
"""
import re
import zlib

from ..common.protobuf import Message

TITLE, HEADING, SUBHEADING, MONOSPACED, DOTTED, DASHED, NUMBERED, CHECKBOX = 0, 1, 2, 4, 100, 101, 102, 103
LISTS = {DOTTED, DASHED, NUMBERED, CHECKBOX}
BODY = 3                                            # what a missing style means


def inflate(data, limit=1 << 28):
    d = zlib.decompressobj(47)                      # gzip or zlib
    try:
        out = d.decompress(bytes(data), limit)
    except zlib.error as e:
        raise ValueError(f"note data is not compressed as expected: {e}")
    if d.unconsumed_tail:
        raise ValueError("note is implausibly large")
    return out


class Run:
    __slots__ = ("text", "style", "indent", "done", "quote", "weight", "underline", "strike", "link", "attachment")

    def __init__(self, text, m):
        p = m.message(2)
        self.text = text
        self.style = p.int(1, BODY)
        self.indent = p.int(4)
        self.done = bool(p.message(5).int(2)) if 5 in p else False
        self.quote = p.int(8)
        self.weight, self.underline, self.strike = m.int(5), bool(m.int(6)), bool(m.int(7))
        self.link = m.text(9)
        a = m.message(12)
        self.attachment = (a.text(1), a.text(2)) if 12 in m else None


def runs(data):
    """Note body to a list of formatted runs."""
    note = Message(inflate(data)).message(2).message(3)
    raw = note.text(2).encode("utf-16-le", "surrogatepass")     # run lengths count UTF-16 units
    out, i = [], 0
    for m in note.messages(5):
        size = m.int(1) * 2
        if size < 0:
            raise ValueError("bad run length")
        out.append(Run(raw[i:i + size].decode("utf-16-le", "replace"), m))
        i += size
    if i < len(raw):
        out.append(Run(raw[i:].decode("utf-16-le", "replace"), Message(b"")))
    return out


def _escape(text):
    return re.sub(r"([\\`*_\[\]<>])", r"\\\1", text)


def _span(run, attachment):
    if run.attachment:
        return attachment(*run.attachment)
    text = run.text.replace("\u2028", "  \n").replace("\ufffc", "")
    core = text.strip()
    if not core or run.style == MONOSPACED:
        return text
    lead, trail = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
    core = _escape(core)
    if run.strike:
        core = f"~~{core}~~"
    if run.underline and not run.link:
        core = f"<u>{core}</u>"
    core = {1: "**{}**", 2: "*{}*", 3: "***{}***"}.get(run.weight, "{}").format(core)
    if run.link:
        core = f"[{core}](<{run.link.replace('>', '%3E')}>)"
    return lead + core + trail


def markdown(data, attachment=lambda identifier, uti: f"[{uti}]"):
    """attachment(identifier, type) returns the Markdown for an embedded object."""
    paragraphs, current = [], []
    for run in runs(data):
        pieces = run.text.split("\n")
        for n, piece in enumerate(pieces):
            if piece:
                part = Run.__new__(Run)
                for k in Run.__slots__:
                    setattr(part, k, getattr(run, k))
                part.text = piece
                current.append(part)
            if n < len(pieces) - 1:
                paragraphs.append((run if not current else current[0], current))
                current = []
    if current:
        paragraphs.append((current[0], current))

    out, counters, code, previous = [], {}, False, None
    for first, parts in paragraphs:
        text = "".join(_span(p, attachment) for p in parts)
        style, depth = first.style, max(0, first.indent)
        if (style == MONOSPACED) != code:
            if not code and out and out[-1]:
                out.append("")
            out.append("```")
            code = not code
            if not code:
                out.append("")
        if style == NUMBERED:
            counters = {k: v for k, v in counters.items() if k <= depth}
            counters[depth] = counters.get(depth, 0) + 1
        elif style not in LISTS or depth == 0:
            counters = {}
        if code:
            line = text
        elif not text.strip():
            line = ""
        elif style in (TITLE, HEADING, SUBHEADING):
            line = "#" * (style + 1) + " " + text
        elif style in LISTS:
            mark = {NUMBERED: f"{counters.get(depth, 1)}.", CHECKBOX: f"- [{'x' if first.done else ' '}]"}.get(style, "-")
            line = "    " * depth + f"{mark} {text}"
        else:
            # A body line that would otherwise turn into a heading or list
            line = re.sub(r"^(\s*)([#+-]|\d+[.)])(?=\s)", r"\1\\\2", text) if not parts[0].attachment else text
        if first.quote > 0 and not code:
            line = "> " * first.quote + line
        if previous is not None and not code and line and out and out[-1] and \
                not (style in LISTS and previous in LISTS):
            out.append("")                          # Markdown needs a blank line between blocks
        out.append(line)
        previous = style
    if code:
        out.append("```")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip("\n") + "\n"


def table(data):
    """Table document to a list of rows of cell text, in the order Notes shows them."""
    doc = Message(inflate(data)).message(2).message(3)
    objects = doc.messages(3)
    keys = [b.decode("utf-8", "replace") for b in doc.all(4)]
    types = [b.decode("utf-8", "replace") for b in doc.all(5)]
    uuids = doc.all(6)

    def obj(ref):
        """Follow an object reference (field 6 holds the object's position)."""
        i = ref.int(6, -1)
        if not 0 <= i < len(objects):
            raise ValueError("table refers to a missing object")
        return objects[i]

    def uuid_index(ref):
        for entry in obj(ref).message(13).messages(3):
            value = entry.message(2)
            if 2 in value:
                return value.int(2)
        raise ValueError("table identity has no index")

    def pairs(dictionary):
        return [(e.message(1), e.message(2)) for e in dictionary.messages(1)]

    def name(entry):
        k = entry.int(1)
        return keys[k] if 0 <= k < len(keys) else ""

    root = None
    for o in objects:
        if 13 in o:
            fields = {name(e): e.message(2) for e in o.message(13).messages(3)}
            if {"crRows", "crColumns", "cellColumns"} <= fields.keys():
                root = fields
                break
    if root is None:
        raise ValueError(f"no table found (types: {', '.join(types[:5])})")

    def order(ref):
        """{identity used by the cells: position}"""
        ordered = obj(ref).message(16)
        ordering = ordered.message(1)
        alias = {uuid_index(k): uuid_index(v) for k, v in pairs(ordering.message(2))}
        alive = {uuid_index(k) for k, _ in pairs(ordered.message(2))}
        out = {}
        for item in ordering.message(1).messages(2):
            identity = item.get(2)
            if identity in uuids and uuids.index(identity) in alive:
                i = uuids.index(identity)
                out[alias.get(i, i)] = len(out)
        return out

    rows, cols = order(root["crRows"]), order(root["crColumns"])
    grid = [[""] * len(cols) for _ in rows]
    for col, cells in pairs(obj(root["cellColumns"]).message(6)):
        c = cols.get(uuid_index(col))
        if c is None:
            continue
        for row, cell in pairs(obj(cells).message(6)):
            r = rows.get(uuid_index(row))
            if r is not None:
                grid[r][c] = obj(cell).message(10).text(2)
    direction = b"".join(v for o in objects if 13 in o for e in o.message(13).messages(3)
                         if name(e) == "self" for v in e.all(2) if isinstance(v, bytes))
    if b"RightToLeft" in direction:
        grid = [r[::-1] for r in grid]
    return grid


def table_markdown(grid):
    if not grid or not grid[0]:
        return ""
    lines = ["| " + " | ".join(_escape(c).replace("|", "\\|").replace("\n", "<br>") for c in row) + " |" for row in grid]
    return "\n".join([lines[0], "|" + " --- |" * len(grid[0])] + lines[1:])

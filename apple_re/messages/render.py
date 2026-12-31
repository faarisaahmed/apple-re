"""Write a conversation as HTML, plain text or JSON Lines."""
import html
import json
import re
from urllib.parse import quote

from ..common.util import iso, local

CSS = """
:root{color-scheme:light dark;--bg:#fff;--fg:#111;--them:#e9e9eb;--me:#0a7cff;--sms:#2fb457;--dim:#6b6b70}
@media(prefers-color-scheme:dark){:root{--bg:#111;--fg:#f2f2f2;--them:#2c2c2e;--dim:#98989f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.35 -apple-system,system-ui,sans-serif}
main{max-width:720px;margin:auto;padding:16px}h1{font-size:20px;margin:8px 0 0}.meta,.day,.event,.who,.note{color:var(--dim);font-size:12px}
.day,.event{text-align:center;margin:18px 0 8px}.m{display:flex;flex-direction:column;align-items:flex-start;margin:3px 0}
.m.me{align-items:flex-end}.b{max-width:78%;padding:8px 12px;border-radius:18px;background:var(--them);overflow-wrap:anywhere;white-space:pre-wrap}
.me .b{background:var(--me);color:#fff}.me.sms .b{background:var(--sms)}.me .b a{color:#fff}.who{margin:8px 12px 2px}
.quote{max-width:78%;font-size:13px;color:var(--dim);border-left:3px solid var(--dim);padding-left:8px;margin:6px 4px 2px}
.note{margin:1px 12px}img,video{max-width:min(100%,360px);border-radius:14px;display:block;margin:2px 0}details{font-size:13px;color:var(--dim)}
"""
LINK = re.compile(r"https?://[^\s<>\"]+")
INLINE = {"image/jpeg", "image/png", "image/gif", "image/webp"}


def _linked(text):
    out, last = [], 0
    for m in LINK.finditer(text):
        url = m.group().rstrip(".,;:!?)'")
        out += [html.escape(text[last:m.start()]), f'<a href="{html.escape(url)}" rel="noreferrer">{html.escape(url)}</a>']
        last = m.start() + len(url)
    return "".join(out) + html.escape(text[last:])


def _attachment(a, saved):
    name = html.escape(a.name)
    if saved is None:
        return f'<div class="note">[{name}: not included]</div>'
    src = html.escape(quote(saved))
    if a.mime in INLINE:
        return f'<a href="{src}"><img src="{src}" alt="{name}" loading="lazy"></a>'
    if a.mime.startswith("video/"):
        return f'<video controls preload="none" src="{src}"></video><div class="note"><a href="{src}">{name}</a></div>'
    if a.mime.startswith("audio/"):
        return f'<audio controls preload="none" src="{src}"></audio>'
    return f'<div class="b"><a href="{src}">{name}</a></div>'


def _marks(m):
    out = []
    if m.reactions:
        out.append("  ".join(f"{e} {who}" for e, who in m.reactions))
    if m.edited:
        out.append("edited")
    return " · ".join(out)


def to_html(c, saved):
    """saved maps an attachment's stored path to its exported relative path."""
    title, by_guid = html.escape(c.name), {m.guid: m for m in c.messages}
    out = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           # Nothing in an exported chat may run code or load from the network.
           "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src 'self' file:; "
           "media-src 'self' file:; style-src 'unsafe-inline'\">",
           f"<title>{title}</title><style>{CSS}</style></head><body><main>", f"<h1>{title}</h1>",
           f'<div class="meta">{len(c.messages)} messages · {html.escape(", ".join(c.people))}</div>']
    day = previous = None
    for m in c.messages:
        today = local(m.date, "%A, %B %d, %Y")
        if today != day:
            out.append(f'<div class="day">{today}</div>')
            day, previous = today, None
        if m.event:
            out.append(f'<div class="event">{html.escape(m.text)}</div>')
            previous = None
            continue
        cls = "m" + (" me" if m.from_me else "") + (" sms" if m.service and m.service != "iMessage" else "")
        out.append(f'<div class="{cls}" title="{local(m.date)}">')
        if c.group and not m.from_me and m.sender != previous:
            out.append(f'<div class="who">{html.escape(m.sender)}</div>')
        previous = m.sender
        original = by_guid.get(m.reply_to)
        if original:
            preview = original.text or (original.attachments[0].name if original.attachments else "")
            out.append(f'<div class="quote">{html.escape(original.sender)}: {html.escape(preview[:140])}</div>')
        out += [_attachment(a, saved.get(a.path)) for a in m.attachments]
        if m.unsent:
            out.append('<div class="note">unsent a message</div>')
        elif m.text:
            out.append(f'<div class="b">{_linked(m.text)}</div>')
        if m.earlier:
            out.append("<details><summary>earlier versions</summary>" +
                       "".join(f"<div>{html.escape(e)}</div>" for e in m.earlier) + "</details>")
        if _marks(m):
            out.append(f'<div class="note">{html.escape(_marks(m))}</div>')
        out.append("</div>")
    return "\n".join(out + ["</main></body></html>"]) + "\n"


def index(entries):
    """A front page linking every exported conversation."""
    rows = "\n".join(f'<p><a href="{html.escape(quote(file))}">{html.escape(c.name)}</a><br><span class="meta">'
                     f'{len(c.messages)} messages, last {local(c.messages[-1].date)}</span></p>' for c, file in entries)
    return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>Messages</title><style>{CSS}</style></head>'
            f"<body><main><h1>Messages</h1>\n{rows}\n</main></body></html>\n")


def to_text(c, saved):
    out = [c.name, "=" * len(c.name), ""]
    for m in c.messages:
        if m.event:
            out.append(f"[{local(m.date)}] * {m.text}")
            continue
        parts = ["(unsent)"] if m.unsent else [m.text] if m.text else []
        parts += [f"[{a.name}: {saved.get(a.path) or 'not included'}]" for a in m.attachments]
        out.append(f"[{local(m.date)}] {m.sender}: " + "\n    ".join("\n".join(parts).split("\n"))
                   + (f"  ({_marks(m)})" if _marks(m) else ""))
    return "\n".join(out) + "\n"


def to_jsonl(c, saved):
    rows = []
    for m in c.messages:
        rows.append(json.dumps({
            "id": m.guid, "date": iso(m.date), "conversation": c.name, "sender": m.sender, "from_me": m.from_me,
            "text": m.text, "service": m.service, "event": m.event, "reply_to": m.reply_to, "edited": m.edited,
            "unsent": m.unsent, "earlier": m.earlier, "reactions": [{"emoji": e, "from": w} for e, w in m.reactions],
            "attachments": [{"name": a.name, "type": a.mime, "file": saved.get(a.path)} for a in m.attachments],
        }, ensure_ascii=False))
    return "\n".join(rows) + "\n"


FORMATS = {"html": to_html, "txt": to_text, "jsonl": to_jsonl}

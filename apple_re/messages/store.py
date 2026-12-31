"""Read iMessage and SMS history from chat.db (Mac) or sms.db (iPhone backup)."""
import plistlib
from dataclasses import dataclass, field
from datetime import datetime

from ..common.typedstream import attributed_string
from ..common.util import cocoa_date, columns, select
from ..records.contacts import Directory

REACTIONS = {0: "❤️", 1: "👍", 2: "👎", 3: "😂", 4: "‼️", 5: "❓"}
PLACEHOLDER = "\ufffc"                             # marks where an attachment sits in the text
WANTED = ["ROWID", "guid", "text", "attributedBody", "handle_id", "other_handle", "date", "is_from_me", "service",
          "subject", "item_type", "group_title", "group_action_type", "balloon_bundle_id", "associated_message_guid",
          "associated_message_type", "associated_message_emoji", "thread_originator_guid", "date_edited",
          "date_retracted", "message_summary_info", "is_audio_message"]


@dataclass
class Attachment:
    name: str
    mime: str
    path: str                                      # as stored, for example ~/Library/SMS/Attachments/...
    size: int
    sticker: bool = False


@dataclass
class Message:
    guid: str
    date: datetime
    from_me: bool
    sender: str
    text: str
    service: str
    event: bool = False                            # "Ana named the conversation..." and the like
    reply_to: str = None
    edited: bool = False
    unsent: bool = False
    earlier: list = field(default_factory=list)    # versions before an edit
    attachments: list = field(default_factory=list)
    reactions: list = field(default_factory=list)  # (emoji, who)


@dataclass
class Conversation:
    id: str
    name: str
    people: list
    group: bool
    messages: list = field(default_factory=list)


def _body(row):
    """Newer systems leave `text` empty and only store the archived rich text."""
    if row["text"]:
        return row["text"]
    if row["attributedBody"]:
        try:
            return attributed_string(row["attributedBody"])[0] or ""
        except ValueError:
            return "[unreadable message]"
    return ""


def _history(blob):
    """(earlier versions, was anything unsent) from message_summary_info."""
    try:
        info = plistlib.loads(blob)
        earlier = []
        for part in info.get("ec", {}).values():
            for version in part[:-1]:              # the last one is the current text
                earlier.append(attributed_string(version["t"])[0])
        return earlier, bool(info.get("rp"))
    except (plistlib.InvalidFileException, ValueError, KeyError, TypeError, AttributeError):
        return [], False


def _event(row, sender, other):
    kind, action = row["item_type"], row["group_action_type"]
    if kind == 1:
        return f"{sender} {'removed' if action else 'added'} {other or 'someone'}"
    if kind == 2:
        return f'{sender} named the conversation "{row["group_title"]}"' if row["group_title"] else \
            f"{sender} removed the conversation name"
    if kind == 3:
        return f"{sender} " + {0: "left the conversation", 1: "changed the group photo",
                               2: "removed the group photo"}.get(action, "changed the conversation")
    if kind == 4:
        return f"{sender} changed location sharing"
    if kind == 6:
        return f"{sender} started SharePlay"
    return None


def _target(guid):
    """'p:0/GUID', 'bp:GUID' or 'GUID'"""
    return (guid or "").rsplit("/", 1)[-1].removeprefix("bp:")


def load(source, directory=None):
    directory = directory or Directory()
    db = source.dbs("messages")[0]
    handles = {r["ROWID"]: r["id"] for r in db.execute("select ROWID, id from handle")}

    def who(value):
        return directory.name(value) or value or "Unknown"

    files = {}
    for r in select(db, "attachment", ["ROWID", "filename", "mime_type", "transfer_name", "total_bytes", "is_sticker"]):
        path = r["filename"] or ""
        files[r["ROWID"]] = Attachment(r["transfer_name"] or path.rsplit("/", 1)[-1] or "attachment", r["mime_type"] or "",
                                       path, r["total_bytes"] or 0, bool(r["is_sticker"]))
    attached = {}
    for r in db.execute("select message_id, attachment_id from message_attachment_join order by attachment_id"):
        if r["attachment_id"] in files:
            attached.setdefault(r["message_id"], []).append(files[r["attachment_id"]])

    members = {}
    for r in db.execute("select chat_id, handle_id from chat_handle_join"):
        if r["handle_id"] in handles:
            members.setdefault(r["chat_id"], []).append(handles[r["handle_id"]])
    chats, merged = {}, {}
    for r in select(db, "chat", ["ROWID", "guid", "chat_identifier", "display_name", "style"], "order by ROWID"):
        raw = members.get(r["ROWID"]) or [r["chat_identifier"] or "Unknown"]
        people = sorted({who(p) for p in raw}, key=str.casefold)
        group = r["style"] == 43 or len(people) > 1
        # One person's iMessage and SMS threads are separate rows; show them as one conversation.
        key = ("group", r["ROWID"]) if group else ("one", directory.person(raw[0]))
        if key not in merged:
            merged[key] = Conversation(r["guid"] or f"chat-{r['ROWID']}", r["display_name"] or ", ".join(people), people, group)
        chats[r["ROWID"]] = merged[key]
    lost = Conversation("none", "Not in any conversation", [], False)
    home = {r["message_id"]: r["chat_id"] for r in db.execute("select message_id, chat_id from chat_message_join")}

    by_guid, reactions, seen = {}, [], set()
    for r in select(db, "message", WANTED, "order by date, ROWID"):
        if r["guid"] in seen:
            continue
        seen.add(r["guid"])
        sender = "Me" if r["is_from_me"] else who(handles.get(r["handle_id"]))
        kind = r["associated_message_type"] or 0
        if 1000 <= kind < 4000:
            reactions.append((r, kind, sender))
            continue
        event = _event(r, sender, who(handles.get(r["other_handle"])) if r["other_handle"] in handles else None)
        text = event or ("[voted in a poll]" if kind == 4000 else _body(r).replace(PLACEHOLDER, "").strip())
        if r["subject"] and not event:
            text = f"{r['subject']}\n{text}".strip()
        earlier, unsent = _history(r["message_summary_info"]) if r["date_edited"] or r["date_retracted"] else ([], False)
        if not text and not event and r["balloon_bundle_id"]:
            text = f"[{r['balloon_bundle_id'].rsplit(':', 1)[-1].rsplit('.', 1)[-1]} app message]"
        m = Message(r["guid"], cocoa_date(r["date"]), bool(r["is_from_me"]), sender, text, r["service"] or "",
                    bool(event), r["thread_originator_guid"], bool(r["date_edited"]) and not unsent,
                    bool(r["date_retracted"]) or (unsent and not text), earlier, attached.get(r["ROWID"], []))
        by_guid[m.guid] = m
        chats.get(home.get(r["ROWID"]), lost).messages.append(m)

    current = {}                                   # a person's latest change wins, in date order
    for r, kind, sender in reactions:
        target = by_guid.get(_target(r["associated_message_guid"]))
        if target is None:
            continue
        code = kind % 1000
        if kind == 1000:
            target.attachments += [a for a in attached.get(r["ROWID"], []) if a not in target.attachments]
            continue
        emoji = REACTIONS.get(code) or (r["associated_message_emoji"] if code == 6 else None) or "sticker"
        slot = (target.guid, sender, code if code != 6 else emoji)
        if kind < 3000:
            current[slot] = (target, emoji, sender)
        else:
            current.pop(slot, None)
    for target, emoji, sender in current.values():
        target.reactions.append((emoji, sender))

    out = list(merged.values()) + [lost]
    for c in out:
        c.messages.sort(key=lambda m: m.date.timestamp() if m.date else 0)
    return sorted((c for c in out if c.messages), key=lambda c: c.messages[-1].date.timestamp()
                  if c.messages[-1].date else 0, reverse=True)


def check(source):
    """Compare decoded rich text with the plain text column wherever a row has both."""
    db = source.dbs("messages")[0]
    if "attributedBody" not in columns(db, "message"):
        raise ValueError("this database predates rich-text messages")
    same = total = only = bad = 0
    for r in db.execute("select text, attributedBody from message where attributedBody is not null"):
        try:
            text = attributed_string(r["attributedBody"])[0]
        except ValueError:
            bad += 1
            continue
        if r["text"]:
            total += 1
            same += text == r["text"]
        else:
            only += 1
    return same, total, only, bad

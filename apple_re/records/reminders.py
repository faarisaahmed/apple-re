"""Reminders, exported as Markdown and as iCalendar tasks other apps can import."""
from ..common.util import cocoa_date, columns, select
from .contacts import _escape, _fold


def load(source):
    lists = []
    for db in source.dbs("reminders"):
        if not columns(db, "ZREMCDREMINDER") or not columns(db, "ZREMCDBASELIST"):
            continue
        found = {r["Z_PK"]: {"name": r["ZNAME"] or "Untitled", "items": []}
                 for r in select(db, "ZREMCDBASELIST", ["Z_PK", "ZNAME", "ZMARKEDFORDELETION"])
                 if not r["ZMARKEDFORDELETION"]}
        items = {}
        for r in select(db, "ZREMCDREMINDER", ["Z_PK", "ZTITLE", "ZNOTES", "ZCOMPLETED", "ZDUEDATE", "ZALLDAY",
                                               "ZCOMPLETIONDATE", "ZCREATIONDATE", "ZPRIORITY", "ZFLAGGED", "ZLIST",
                                               "ZPARENTREMINDER", "ZMARKEDFORDELETION", "ZCKIDENTIFIER"],
                        "order by ZCREATIONDATE, Z_PK"):
            if r["ZMARKEDFORDELETION"]:
                continue
            items[r["Z_PK"]] = {
                "id": r["ZCKIDENTIFIER"] or f"reminder-{r['Z_PK']}", "title": r["ZTITLE"] or "", "notes": r["ZNOTES"] or "",
                "done": bool(r["ZCOMPLETED"]), "due": cocoa_date(r["ZDUEDATE"]), "all_day": bool(r["ZALLDAY"]),
                "completed": cocoa_date(r["ZCOMPLETIONDATE"]), "created": cocoa_date(r["ZCREATIONDATE"]),
                "priority": r["ZPRIORITY"] or 0, "flagged": bool(r["ZFLAGGED"]),
                "list": r["ZLIST"], "parent": r["ZPARENTREMINDER"], "children": []}
        for item in items.values():
            parent = items.get(item["parent"])
            if parent is not None and parent is not item and parent["parent"] is None:
                parent["children"].append(item)
            else:
                found.setdefault(item["list"], {"name": "No list", "items": []})["items"].append(item)
        lists += [x for x in found.values() if x["items"]]
    return lists


def _due(item):
    if not item["due"]:
        return ""
    # All-day dates are kept in UTC so that they don't shift by a day.
    return item["due"].strftime("%Y-%m-%d") if item["all_day"] else item["due"].astimezone().strftime("%Y-%m-%d %H:%M")


def markdown(lists):
    out = []

    def add(item, depth):
        due = _due(item)
        out.append("  " * depth + f"- [{'x' if item['done'] else ' '}] {item['title']}" + (f" (due {due})" if due else "")
                   + (" (flagged)" if item["flagged"] else ""))
        out.extend("  " * (depth + 1) + line for line in item["notes"].splitlines())
        for child in item["children"]:
            add(child, depth + 1)

    for x in lists:
        out += [f"## {x['name']}", ""]
        for item in x["items"]:
            add(item, 0)
        out.append("")
    return "\n".join(out)


def ics(lists):
    def stamp(d):
        return d.strftime("%Y%m%dT%H%M%SZ")

    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//apple-re//reminders//EN"]

    def add(item, name, parent=None):
        lines.extend(["BEGIN:VTODO", f"UID:{_escape(item['id'])}",
                      f"DTSTAMP:{stamp(item['created']) if item['created'] else '19700101T000000Z'}",
                      f"SUMMARY:{_escape(item['title'])}", f"CATEGORIES:{_escape(name)}",
                      f"STATUS:{'COMPLETED' if item['done'] else 'NEEDS-ACTION'}"])
        if item["notes"]:
            lines.append(f"DESCRIPTION:{_escape(item['notes'])}")
        if item["due"]:
            lines.append(f"DUE;VALUE=DATE:{item['due'].strftime('%Y%m%d')}" if item["all_day"] else f"DUE:{stamp(item['due'])}")
        if item["done"] and item["completed"]:
            lines.append(f"COMPLETED:{stamp(item['completed'])}")
        if 0 < item["priority"] < 10:
            lines.append(f"PRIORITY:{item['priority']}")
        if parent:
            lines.append(f"RELATED-TO:{_escape(parent)}")
        lines.append("END:VTODO")
        for child in item["children"]:
            add(child, name, item["id"])

    for x in lists:
        for item in x["items"]:
            add(item, x["name"])
    return "\r\n".join(_fold(x) for x in lines + ["END:VCALENDAR"]) + "\r\n"

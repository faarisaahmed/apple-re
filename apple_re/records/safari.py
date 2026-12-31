"""Safari bookmarks, reading list and history."""
import html
import plistlib

from ..common.util import Blocked, cocoa_date, select


def history(source):
    out = []
    for db in source.dbs("safari-history"):
        for r in db.execute("select v.visit_time, v.title, i.url from history_visits v "
                            "join history_items i on i.id = v.history_item order by v.visit_time"):
            out.append({"date": cocoa_date(r["visit_time"]), "title": r["title"] or "", "url": r["url"]})
    return out


def _from_plist(node):
    kind = node.get("WebBookmarkType")
    if kind == "WebBookmarkTypeLeaf":
        return {"title": node.get("URIDictionary", {}).get("title") or node.get("URLString", ""),
                "url": node.get("URLString", "")}
    if kind == "WebBookmarkTypeList":
        name = {"BookmarksBar": "Favorites", "BookmarksMenu": "Bookmarks Menu", "com.apple.ReadingList": "Reading List"}
        title = node.get("Title", "")
        return {"title": name.get(title, title), "children": [c for c in map(_from_plist, node.get("Children", [])) if c]}
    return None


def bookmarks(source):
    """A tree of {title, url} and {title, children}."""
    if not source.is_backup:
        try:
            with open(source.paths("safari-bookmarks")[0], "rb") as f:
                return _from_plist(plistlib.load(f))["children"]
        except PermissionError:
            raise Blocked("macOS is blocking access to Safari. Give your terminal Full Disk Access.")
    db = source.dbs("safari-bookmarks")[0]
    nodes, order = {}, []
    names = {"BookmarksBar": "Favorites", "com.apple.ReadingList": "Reading List", "BookmarksMenu": "Bookmarks Menu"}
    for r in select(db, "bookmarks", ["id", "parent", "type", "title", "url", "deleted"], "order by order_index, id"):
        if r["deleted"]:
            continue
        title = names.get(r["title"], r["title"] or r["url"] or "")
        nodes[r["id"]] = {"title": title, "children": []} if r["type"] == 1 else {"title": title, "url": r["url"] or ""}
        order.append((r["id"], r["parent"]))
    top = []
    for i, parent in order:
        home = nodes.get(parent)
        if home is not None and parent != i and "children" in home and nodes[parent]["title"] != "Root":
            home["children"].append(nodes[i])
        elif nodes[i]["title"] != "Root":
            top.append(nodes[i])
    return top


def bookmarks_html(tree):
    """The bookmark file format every browser imports."""
    out = ["<!DOCTYPE NETSCAPE-Bookmark-file-1>", '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
           "<TITLE>Bookmarks</TITLE>", "<H1>Bookmarks</H1>", "<DL><p>"]

    def add(node, depth):
        pad = "    " * depth
        if "children" in node:
            out.append(f"{pad}<DT><H3>{html.escape(node['title'])}</H3>")
            out.append(f"{pad}<DL><p>")
            for c in node["children"]:
                add(c, depth + 1)
            out.append(f"{pad}</DL><p>")
        else:
            out.append(f'{pad}<DT><A HREF="{html.escape(node["url"])}">{html.escape(node["title"])}</A>')

    for n in tree:
        add(n, 1)
    return "\n".join(out + ["</DL><p>"]) + "\n"


def count(tree):
    return sum(count(n["children"]) if "children" in n else 1 for n in tree)

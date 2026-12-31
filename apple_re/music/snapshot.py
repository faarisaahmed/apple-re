"""Save library states and compare them."""
import json
import os
from datetime import datetime, timezone

FORMAT = 1
HOME = os.path.expanduser("~/.apple-re/music/snapshots")
# Playing a song changes these, so they are reported apart from edits.
ACTIVITY = ("plays", "skips", "last_played", "last_skipped")
# Same library entry, different audio behind it.
AUDIO = ("kind", "duration_ms", "size", "bitrate", "sample_rate", "cloud", "cloud_id")
IGNORED = ("id", "modified")


def save(library, path=None):
    now = datetime.now(timezone.utc)
    doc = {"format": FORMAT, "taken": now.strftime("%Y-%m-%dT%H:%M:%SZ"), **library}
    doc["tracks"] = sorted(library["tracks"], key=lambda t: t["id"])
    if path is None:
        os.makedirs(HOME, mode=0o700, exist_ok=True)
        path = os.path.join(HOME, now.strftime("%Y%m%dT%H%M%S.%fZ") + ".snapshot.json")
    # "x": never overwrite an existing snapshot. 0600: it lists your whole library.
    with open(path, "x", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as f:
        json.dump(doc, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
    return path


def read(path):
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise ValueError(f"{path} is not a version {FORMAT} snapshot")
    return doc


def saved():
    if not os.path.isdir(HOME):
        return []
    return [os.path.join(HOME, n) for n in sorted(os.listdir(HOME)) if n.endswith(".snapshot.json")]


def label(t):
    return f"{t.get('title') or '(untitled)'} - {t.get('artist') or 'unknown artist'}"


def _same_song(t):
    return tuple((t.get(k) or "").casefold() for k in ("title", "artist"))


def _changes(a, b, skip=()):
    return {k: (a.get(k), b.get(k)) for k in sorted(a.keys() | b.keys())
            if k not in skip and a.get(k) != b.get(k)}


def diff(old, new):
    a, b = ({t["id"]: t for t in lib["tracks"]} for lib in (old, new))
    removed = [a[i] for i in a if i not in b]
    added = [b[i] for i in b if i not in a]
    replaced = []
    for t in list(removed):            # deleted and re-added under a new id
        match = next((n for n in added if _same_song(n) == _same_song(t)), None)
        if match:
            replaced.append((t, match))
            removed.remove(t)
            added.remove(match)
    edited, swapped, activity = [], [], []
    for i in a:
        if i not in b:
            continue
        c = _changes(a[i], b[i], IGNORED)
        for out, keys in ((activity, [k for k in c if k in ACTIVITY]),
                          (swapped, [k for k in c if k in AUDIO]),
                          (edited, [k for k in c if k not in ACTIVITY + AUDIO])):
            if keys:
                out.append((b[i], {k: c[k] for k in keys}))

    names = {i: label(t) for i, t in {**a, **b}.items()}
    pa, pb = ({p["id"]: p for p in lib["playlists"] if not p["master"]} for lib in (old, new))
    playlists = []
    for i in pa:
        if i not in pb:
            continue
        x, y = pa[i]["items"], pb[i]["items"]
        gone, came = _minus(x, y), _minus(y, x)
        c = _changes(pa[i], pb[i], ("id", "items"))
        if c or x != y:
            playlists.append({"name": pb[i]["name"], "changes": c,
                              "removed": [names.get(t, t) for t in gone],
                              "added": [names.get(t, t) for t in came],
                              "reordered": x != y and not gone and not came})
    return {"added": added, "removed": removed, "replaced": replaced, "swapped": swapped,
            "edited": edited, "activity": activity, "playlists": playlists,
            "playlists_added": [pb[i] for i in pb if i not in pa],
            "playlists_removed": [pa[i] for i in pa if i not in pb]}


def _minus(x, y):
    """Items of x not in y, respecting duplicates."""
    left = {}
    for i in y:
        left[i] = left.get(i, 0) + 1
    out = []
    for i in x:
        if left.get(i):
            left[i] -= 1
        else:
            out.append(i)
    return out


def render(d, activity=False):
    out = []

    def fields(c):
        return ", ".join(f"{k}: {x!r} -> {y!r}" for k, (x, y) in c.items())

    for title, mark, rows in (("Removed songs", "-", d["removed"]), ("Added songs", "+", d["added"])):
        if rows:
            out += [f"{title} ({len(rows)})"] + [f"  {mark} {label(t)}" for t in rows]
    if d["replaced"]:
        out += [f"Removed and re-added ({len(d['replaced'])})"] + [f"  ~ {label(n)}" for _, n in d["replaced"]]
    for title, rows in (("Different audio behind the same entry", d["swapped"]), ("Edited songs", d["edited"])):
        if rows:
            out += [f"{title} ({len(rows)})"] + [f"  ~ {label(t)}: {fields(c)}" for t, c in rows]
    out += [f"Playlist removed: {p['name']} ({len(p['items'])} songs)" for p in d["playlists_removed"]]
    out += [f"Playlist added: {p['name']} ({len(p['items'])} songs)" for p in d["playlists_added"]]
    for p in d["playlists"]:
        out.append(f"Playlist changed: {p['name']}" + (" (reordered)" if p["reordered"] else ""))
        if p["changes"]:
            out.append(f"  ~ {fields(p['changes'])}")
        out += [f"  - {t}" for t in p["removed"]] + [f"  + {t}" for t in p["added"]]
    if d["activity"]:
        if activity:
            out += [f"Played or skipped ({len(d['activity'])})"]
            out += [f"  ~ {label(t)}: {fields(c)}" for t, c in d["activity"]]
        else:
            out.append(f"Played or skipped: {len(d['activity'])} songs (--activity to list)")
    return "\n".join(out)

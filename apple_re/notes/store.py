"""Find notes, folders and attachments in NoteStore.sqlite."""
from dataclasses import dataclass, field
from datetime import datetime

from ..common.util import check_disk, cocoa_date, select
from . import decode

TRASH = 1                                           # ZFOLDERTYPE of Recently Deleted
CREATED = ["ZCREATIONDATE3", "ZCREATIONDATE2", "ZCREATIONDATE1", "ZCREATIONDATE"]
GENERATIONS = ["ZGENERATION", "ZGENERATION1", "ZFALLBACKIMAGEGENERATION", "ZFALLBACKPDFGENERATION", "ZPAPERBUNDLEGENERATION"]
WANTED = ["Z_PK", "Z_ENT", "ZIDENTIFIER", "ZTITLE", "ZTITLE1", "ZTITLE2", "ZNAME", "ZFOLDER", "ZPARENT", "ZFOLDERTYPE",
          "ZMARKEDFORDELETION", "ZISPASSWORDPROTECTED", "ZISPINNED", "ZMODIFICATIONDATE1", "ZTYPEUTI", "ZTYPEUTI1",
          "ZALTTEXT", "ZMEDIA", "ZFILENAME", "ZURLSTRING", "ZMERGEABLEDATA1", "ZMERGEABLEDATA", "ZPARENTATTACHMENT",
          "ZPARENTATTACHMENT1", "ZUSERTITLE", *CREATED, *GENERATIONS]


@dataclass
class Note:
    id: str
    title: str
    folder: str
    created: datetime
    modified: datetime
    pinned: bool = False
    locked: bool = False
    deleted: bool = False
    data: bytes = field(default=None, repr=False)


class Store:
    def __init__(self, source):
        self.source = source
        db = self.db = source.dbs("notes")[0]
        kinds = {r["Z_ENT"]: r["Z_NAME"] for r in db.execute("select Z_ENT, Z_NAME from Z_PRIMARYKEY")}
        self.rows, self.by_id, self.children = {}, {}, {}
        for r in select(db, "ZICCLOUDSYNCINGOBJECT", WANTED):
            self.rows[r["Z_PK"]] = r
            if r["ZIDENTIFIER"]:
                self.by_id[r["ZIDENTIFIER"]] = r
            for parent in {r["ZPARENTATTACHMENT"], r["ZPARENTATTACHMENT1"]} - {None}:
                self.children.setdefault(parent, []).append(r)
        self.accounts = [r["ZIDENTIFIER"] for r in self.rows.values() if kinds.get(r["Z_ENT"]) == "ICAccount"]
        bodies = {r["ZNOTE"]: r["ZDATA"] for r in db.execute("select ZNOTE, ZDATA from ZICNOTEDATA")}
        self.notes, self.empty = [], []
        for r in self.rows.values():
            if kinds.get(r["Z_ENT"]) != "ICNote" or r["ZMARKEDFORDELETION"]:
                continue
            folder, trashed = self._folder(r["ZFOLDER"])
            locked = bool(r["ZISPASSWORDPROTECTED"])
            if not locked and not bodies.get(r["Z_PK"]):
                self.empty.append(r["ZTITLE1"] or "Untitled")     # listed by iCloud, never downloaded
                continue
            self.notes.append(Note(r["ZIDENTIFIER"], r["ZTITLE1"] or "Untitled", folder,
                                   cocoa_date(next((r[c] for c in CREATED if r[c]), None)), cocoa_date(r["ZMODIFICATIONDATE1"]),
                                   bool(r["ZISPINNED"]), locked, trashed, None if locked else bodies[r["Z_PK"]]))
        self.notes.sort(key=lambda n: n.modified.timestamp() if n.modified else 0, reverse=True)

    def _folder(self, pk):
        parts, trashed = [], False
        while pk in self.rows and len(parts) < 32:
            r = self.rows[pk]
            trashed |= r["ZFOLDERTYPE"] == TRASH
            parts.insert(0, r["ZTITLE2"] or "Notes")
            pk = r["ZPARENT"]
        return "/".join(p.replace("/", "_") for p in parts) or "Notes", trashed

    def _file(self, kind, r, names):
        """Media lives in Accounts/<account>/<kind>/<id>/[<generation>/]<name>, or without the account part."""
        folders = [g + "/" for g in (r[c] for c in GENERATIONS) if g] + [""]
        for base in [f"Accounts/{a}/" for a in self.accounts] + [""]:
            for g in folders:
                for name in names:
                    path = self.source.beside("notes", f"{base}{kind}/{r['ZIDENTIFIER']}/{g}{name}")
                    if path:
                        path.id = r["ZIDENTIFIER"]
                        return path
            if kind == "FallbackImages":
                for ext in ("png", "jpg", "jpeg"):
                    path = self.source.beside("notes", f"{base}{kind}/{r['ZIDENTIFIER']}.{ext}")
                    if path:
                        path.id = r["ZIDENTIFIER"]
                        return path
        return None

    def files(self, r):
        """(name, path) for everything stored behind an attachment. Path is None if missing."""
        media = self.rows.get(r["ZMEDIA"])
        if media is not None:
            name = media["ZFILENAME"] or "attachment"
            return [(name, self._file("Media", media, [name]))]
        fallback = self._file("FallbackImages", r, ["FallbackImage.png", "FallbackImage.jpg"])
        if fallback:                                # drawings and scans keep a rendered picture
            return [((r["ZTITLE"] or "drawing") + fallback.suffix, fallback)]
        return [f for c in self.children.get(r["Z_PK"], []) if c["ZTYPEUTI"] for f in self.files(c)]

    def attachment(self, identifier, uti, save):
        """Markdown for one embedded object. save(name, path) returns a relative link."""
        r = self.by_id.get(identifier)
        if r is None:
            return f"*[missing attachment: {uti}]*"
        if uti.startswith("com.apple.notes.inlinetextattachment"):
            return decode._escape(r["ZALTTEXT"] or "")
        if uti == "com.apple.notes.table":
            blob = r["ZMERGEABLEDATA1"] or r["ZMERGEABLEDATA"]
            try:
                return decode.table_markdown(decode.table(blob)) if blob else "*[empty table]*"
            except ValueError as e:
                return f"*[unreadable table: {e}]*"
        if uti == "public.url" and r["ZURLSTRING"]:
            title = r["ZUSERTITLE"] or r["ZTITLE"] or r["ZURLSTRING"]
            return f"[{decode._escape(title)}](<{r['ZURLSTRING'].replace('>', '%3E')}>)"
        out = []
        for name, path in self.files(r):
            if path is None:
                out.append(f"*[not downloaded: {name}]*")
                continue
            try:
                link = save(name, path)
            except (OSError, ValueError) as e:
                check_disk(e)
                out.append(f"*[unreadable: {name}]*")
                continue
            image = name.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".tiff"))
            out.append(f"{'!' if image else ''}[{decode._escape(name)}](<{link}>)")
        return "\n\n".join(out) or f"*[{r['ZTITLE'] or uti}: no file stored]*"

    def markdown(self, note, save=lambda name, path: name):
        if note.locked:
            return "*This note is locked. Unlock it in Notes to export it.*\n"
        return decode.markdown(note.data, lambda i, uti: self.attachment(i, uti, save))

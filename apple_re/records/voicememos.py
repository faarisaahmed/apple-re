"""Voice Memos: the recordings themselves, named after their titles."""
import os

from ..common.util import cocoa_date, select


def load(source):
    out = []
    for db in source.dbs("voice-memos"):
        for r in select(db, "ZCLOUDRECORDING", ["ZPATH", "ZENCRYPTEDTITLE", "ZCUSTOMLABEL", "ZDATE", "ZDURATION"],
                        "order by ZDATE"):
            if r["ZPATH"]:
                name = os.path.basename(r["ZPATH"])
                out.append({"file": name, "title": r["ZENCRYPTEDTITLE"] or r["ZCUSTOMLABEL"] or os.path.splitext(name)[0],
                            "date": cocoa_date(r["ZDATE"]), "seconds": round(r["ZDURATION"] or 0)})
    return out

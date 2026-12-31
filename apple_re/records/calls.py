"""Call history."""
from ..common.util import cocoa_date, select

TYPES = {1: "phone", 8: "FaceTime video", 16: "FaceTime audio"}


def load(source, people):
    out = []
    for db in source.dbs("calls"):
        for r in select(db, "ZCALLRECORD", ["ZDATE", "ZDURATION", "ZADDRESS", "ZNAME", "ZORIGINATED", "ZANSWERED",
                                            "ZCALLTYPE", "ZLOCATION", "ZSERVICE_PROVIDER"]):
            who = r["ZADDRESS"]
            who = who.decode("utf-8", "replace") if isinstance(who, bytes) else who or ""
            out.append({"date": cocoa_date(r["ZDATE"]), "number": who,
                        "name": people.name(who) or r["ZNAME"] or "",
                        "direction": "outgoing" if r["ZORIGINATED"] else "incoming",
                        "answered": bool(r["ZANSWERED"]) or bool(r["ZORIGINATED"] and r["ZDURATION"]),
                        "seconds": round(r["ZDURATION"] or 0),
                        "type": TYPES.get(r["ZCALLTYPE"], r["ZSERVICE_PROVIDER"] or "other"),
                        "location": r["ZLOCATION"] or ""})
    return sorted(out, key=lambda c: c["date"].timestamp() if c["date"] else 0)

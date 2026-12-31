"""Contacts from macOS (AddressBook) or an iPhone backup, and vCard export."""
import re
import sqlite3
from datetime import timedelta

from ..common.util import COCOA, columns, phone_key, select

PHONE, EMAIL, ADDRESS, URL = 3, 4, 5, 22        # iPhone ABMultiValue.property


def _label(value):
    """Built-in labels are stored like _$!<Mobile>!$_"""
    m = re.fullmatch(r"_\$!<(.*)>!\$_", value or "")
    return (m.group(1) if m else value or "").strip()


def _name(c):
    return " ".join(x for x in (c["first"], c["middle"], c["last"]) if x) or c["organization"] or c["nickname"] or ""


def _blank(**k):
    c = {"first": None, "middle": None, "last": None, "nickname": None, "organization": None, "department": None,
         "title": None, "birthday": None, "note": None, "phones": [], "emails": [], "addresses": [], "urls": []}
    c.update(k)
    return c


def _birthday(value):
    try:
        d = COCOA + timedelta(seconds=float(value))  # zero is a real date here: 1 January 2001
    except (TypeError, ValueError, OverflowError):
        return None
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}"


def _mac(db):
    people = {}
    for r in select(db, "ZABCDRECORD", ["Z_PK", "ZFIRSTNAME", "ZMIDDLENAME", "ZLASTNAME", "ZNICKNAME", "ZORGANIZATION",
                                        "ZDEPARTMENT", "ZJOBTITLE", "ZBIRTHDAY"]):
        people[r["Z_PK"]] = _blank(first=r["ZFIRSTNAME"], middle=r["ZMIDDLENAME"], last=r["ZLASTNAME"],
                                   nickname=r["ZNICKNAME"], organization=r["ZORGANIZATION"],
                                   department=r["ZDEPARTMENT"], title=r["ZJOBTITLE"], birthday=_birthday(r["ZBIRTHDAY"]))

    def each(table, wanted):
        if columns(db, table):
            for r in select(db, table, ["ZOWNER", "ZLABEL", *wanted], "order by ZORDERINGINDEX, Z_PK"):
                if r["ZOWNER"] in people:
                    yield people[r["ZOWNER"]], _label(r["ZLABEL"]), r

    for p, label, r in each("ZABCDPHONENUMBER", ["ZFULLNUMBER"]):
        p["phones"].append((label, r["ZFULLNUMBER"]))
    for p, label, r in each("ZABCDEMAILADDRESS", ["ZADDRESS"]):
        p["emails"].append((label, r["ZADDRESS"]))
    for p, label, r in each("ZABCDURLADDRESS", ["ZURL"]):
        p["urls"].append((label, r["ZURL"]))
    for p, label, r in each("ZABCDPOSTALADDRESS", ["ZSTREET", "ZCITY", "ZSTATE", "ZZIPCODE", "ZCOUNTRYNAME"]):
        p["addresses"].append((label, {"street": r["ZSTREET"], "city": r["ZCITY"], "state": r["ZSTATE"],
                                       "zip": r["ZZIPCODE"], "country": r["ZCOUNTRYNAME"]}))
    if columns(db, "ZABCDNOTE"):
        for r in select(db, "ZABCDNOTE", ["ZCONTACT", "ZTEXT"]):
            if r["ZCONTACT"] in people:
                people[r["ZCONTACT"]]["note"] = r["ZTEXT"]
    return people.values()


def _iphone(db):
    people = {}
    for r in select(db, "ABPerson", ["ROWID", "First", "Middle", "Last", "Nickname", "Organization", "Department",
                                     "JobTitle", "Birthday", "Note"]):
        people[r["ROWID"]] = _blank(first=r["First"], middle=r["Middle"], last=r["Last"], nickname=r["Nickname"],
                                    organization=r["Organization"], department=r["Department"], title=r["JobTitle"],
                                    birthday=_birthday(r["Birthday"]), note=r["Note"])
    parts = {}
    if columns(db, "ABMultiValueEntry"):
        for r in db.execute("select e.parent_id, k.value as name, e.value from ABMultiValueEntry e "
                            "join ABMultiValueEntryKey k on k.ROWID = e.key"):
            parts.setdefault(r["parent_id"], {})[(r["name"] or "").lower()] = r["value"]
    for r in db.execute("select v.UID, v.record_id, v.property, v.value, l.value as label from ABMultiValue v "
                        "left join ABMultiValueLabel l on l.ROWID = v.label order by v.UID"):
        p, label = people.get(r["record_id"]), _label(r["label"])
        if p is None:
            continue
        for number, field in ((PHONE, "phones"), (EMAIL, "emails"), (URL, "urls")):
            if r["property"] == number and r["value"]:
                p[field].append((label, r["value"]))
        if r["property"] == ADDRESS and r["UID"] in parts:
            p["addresses"].append((label, {k: parts[r["UID"]].get(k) for k in
                                           ("street", "city", "state", "zip", "country")}))
    return people.values()


def load(source):
    out = []
    for db in source.dbs("contacts"):
        out += _mac(db) if columns(db, "ZABCDRECORD") else _iphone(db)
    for c in out:
        c["name"] = _name(c)
    out = [c for c in out if c["name"] or any(c[k] for k in ("phones", "emails", "urls", "addresses", "note"))]
    return sorted(out, key=lambda c: c["name"].casefold())


class Directory:
    """Looks up people by phone number or email address."""

    def __init__(self, people=()):
        self.by_key, owners = {}, {}
        for number, c in enumerate(people):
            keys = {k for k in (phone_key(v) for _, v in c["phones"] + c["emails"]) if k}
            if not c["name"] or not keys:
                continue
            # The same person is often stored in two accounts: same name and a number in common.
            known = [self.by_key[k][0] for k in keys if k in self.by_key and self.by_key[k][1] == c["name"]]
            person = known[0] if known else number
            owners.setdefault(c["name"], set()).add(person)
            for k in keys:
                self.by_key.setdefault(k, (person, c["name"]))
        self.shared = {name for name, ids in owners.items() if len(ids) > 1}

    def name(self, value):
        """The contact's name, with the number added if several contacts have that name. None if unknown."""
        found = self.by_key.get(phone_key(value))
        return found and (f"{found[1]} ({value})" if found[1] in self.shared else found[1])

    def person(self, value):
        """Something that is equal for every number and address of one person."""
        found = self.by_key.get(phone_key(value))
        return found[0] if found else phone_key(value)


def directory(source):
    """Everyone in the address book; empty if contacts can't be read."""
    try:
        return Directory(load(source))
    except (OSError, ValueError, sqlite3.Error):
        return Directory()


def _escape(value):
    return re.sub(r"([\\;,])", r"\\\1", value or "").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")


def _fold(line):
    """vCard lines are at most 75 bytes; continuations start with a space."""
    out, current = [], ""
    for ch in line:
        if len((current + ch).encode("utf-8")) > (75 if not out else 74):
            out.append(current)
            current = ""
        current += ch
    return "\r\n ".join(out + [current])


def vcard(c):
    e = _escape
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"N:{e(c['last'])};{e(c['first'])};{e(c['middle'])};;",
             f"FN:{e(c['name'] or next((v for _, v in c['phones'] + c['emails'] + c['urls']), 'Unnamed'))}"]
    if c["organization"] or c["department"]:
        lines.append(f"ORG:{e(c['organization'])};{e(c['department'])}")
    for field, tag in (("nickname", "NICKNAME"), ("title", "TITLE"), ("note", "NOTE")):
        if c[field]:
            lines.append(f"{tag}:{e(c[field])}")
    if c["birthday"]:
        # Apple stores 1604 when the year was left out.
        omit = ";X-APPLE-OMIT-YEAR=1604" if c["birthday"].startswith("1604-") else ""
        lines.append(f"BDAY{omit}:{c['birthday']}")
    n = 0

    def item(tag, label, value):
        nonlocal n
        known = {"mobile": "CELL", "iphone": "CELL", "home": "HOME", "work": "WORK", "main": "MAIN"}
        if not label or label.lower() in known:
            lines.append(tag + (f";TYPE={known[label.lower()]}" if label else "") + ":" + value)
        else:
            n += 1
            lines.extend([f"item{n}.{tag}:{value}", f"item{n}.X-ABLabel:{e(label)}"])

    for label, v in c["phones"]:
        item("TEL", label, e(v))
    for label, v in c["emails"]:
        item("EMAIL", label, e(v))
    for label, v in c["urls"]:
        item("URL", label, e(v))
    for label, a in c["addresses"]:
        item("ADR", label, ";;" + ";".join(e(a[k]) for k in ("street", "city", "state", "zip", "country")))
    return "\r\n".join(_fold(x) for x in lines + ["END:VCARD"]) + "\r\n"

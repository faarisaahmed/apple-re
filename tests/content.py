"""Made-up people and data shared by the service tests and the end-to-end backup test."""
import plistlib

from helpers import fixture

T = 700_000_000                                     # seconds since 2001
NS = 10**9
EDITED = plistlib.dumps({"ec": {"0": [{"d": 1.0, "t": fixture("message.typedstream")}, {"d": 2.0, "t": b""}]}},
                        fmt=plistlib.FMT_BINARY)
UNSENT = plistlib.dumps({"rp": [0]}, fmt=plistlib.FMT_BINARY)


def message(i, text, me=0, handle=1, **more):
    return ("message", {"ROWID": i, "guid": f"G{i}", "text": text, "is_from_me": me, "handle_id": 0 if me else handle,
                        "date": (T + i * 60) * NS, "service": "iMessage", **more})


MESSAGES = [
    ("handle", {"ROWID": 1, "id": "+15551234567", "service": "iMessage"}),
    ("handle", {"ROWID": 2, "id": "+15551234567", "service": "SMS"}),
    ("handle", {"ROWID": 3, "id": "bo@example.com", "service": "iMessage"}),
    ("chat", {"ROWID": 1, "guid": "a", "style": 45, "chat_identifier": "+15551234567"}),
    ("chat", {"ROWID": 2, "guid": "b", "style": 45, "chat_identifier": "+15551234567"}),
    ("chat", {"ROWID": 3, "guid": "c", "style": 43, "chat_identifier": "chat9", "display_name": "Trip <3"}),
    *[("chat_handle_join", {"chat_id": c, "handle_id": h}) for c, h in ((1, 1), (2, 2), (3, 1), (3, 3))],
    message(1, "hello <script>alert(1)</script> https://example.com/a?b=1&c=2."),
    message(2, None, attributedBody=fixture("message.typedstream")),
    message(3, "reply", me=1, thread_originator_guid="G1"),
    message(4, None, me=1, associated_message_type=2000, associated_message_guid="p:0/G1"),
    message(5, None, me=1, associated_message_type=3000, associated_message_guid="p:0/G1"),
    message(6, None, me=1, associated_message_type=2003, associated_message_guid="bp:G1"),
    message(7, None, associated_message_type=2006, associated_message_emoji="🦊", associated_message_guid="G3"),
    message(8, "new words", date_edited=T * NS, message_summary_info=EDITED),
    message(9, None, me=1, date_edited=T * NS, message_summary_info=UNSENT),
    message(10, "old sms", handle=2, service="SMS"),
    message(11, None, handle=3, item_type=2, group_title="Trip <3"),
    message(12, None, handle=3, item_type=1, other_handle=1),
    message(13, "\ufffc", handle=3),
    message(14, None, handle=3, balloon_bundle_id="com.apple.messages.MSMessageExtensionBalloonPlugin:0:com.game.pigeon"),
    *[("chat_message_join", {"chat_id": 1, "message_id": i}) for i in range(1, 10)],
    ("chat_message_join", {"chat_id": 2, "message_id": 10}),
    *[("chat_message_join", {"chat_id": 3, "message_id": i}) for i in (11, 12, 13, 14)],
    ("attachment", {"ROWID": 1, "guid": "x", "filename": "~/Library/SMS/Attachments/aa/pic.png", "mime_type": "image/png",
                    "transfer_name": "pic.png", "total_bytes": 4}),
    ("attachment", {"ROWID": 2, "guid": "y", "filename": "~/Library/SMS/Attachments/bb/gone.mov",
                    "mime_type": "video/quicktime", "transfer_name": "gone.mov"}),
    *[("message_attachment_join", {"message_id": 13, "attachment_id": i}) for i in (1, 2)],
]


def thing(pk, ent, **more):
    return ("ZICCLOUDSYNCINGOBJECT", {"Z_PK": pk, "Z_ENT": ent, **more})


ATTACHMENT, MEDIA, NOTE, ACCOUNT, FOLDER, INLINE = 5, 11, 12, 14, 15, 9
NOTES = [
    thing(1, ACCOUNT, ZIDENTIFIER="ACC", ZNAME="iCloud"),
    thing(2, FOLDER, ZIDENTIFIER="F1", ZTITLE2="Work"),
    thing(3, FOLDER, ZIDENTIFIER="F2", ZTITLE2="Plans", ZPARENT=2),
    thing(4, FOLDER, ZIDENTIFIER="F3", ZTITLE2="Recently Deleted", ZFOLDERTYPE=1),
    thing(10, NOTE, ZIDENTIFIER="N1", ZTITLE1="My Title 👋", ZFOLDER=3, ZCREATIONDATE3=T, ZMODIFICATIONDATE1=T + 60, ZISPINNED=1),
    thing(11, NOTE, ZIDENTIFIER="N2", ZTITLE1="Secret", ZFOLDER=2, ZMODIFICATIONDATE1=T, ZISPASSWORDPROTECTED=1),
    thing(12, NOTE, ZIDENTIFIER="N3", ZTITLE1="Old", ZFOLDER=4, ZMODIFICATIONDATE1=T),
    thing(13, NOTE, ZIDENTIFIER="N4", ZTITLE1="Tombstone", ZFOLDER=2, ZMARKEDFORDELETION=1),
    thing(20, ATTACHMENT, ZIDENTIFIER="ATT-1", ZTYPEUTI="com.apple.notes.table", ZMERGEABLEDATA1=fixture("table-edited.pb.gz")),
    *[("ZICNOTEDATA", {"Z_PK": n, "ZNOTE": n, "ZDATA": fixture("note.pb.gz")}) for n in (10, 11, 12, 13)],
]

CONTACTS = [
    ("ZABCDRECORD", {"Z_PK": 1, "ZFIRSTNAME": "Ana", "ZLASTNAME": "Lee; Jr", "ZORGANIZATION": "Acme, Inc",
                     "ZBIRTHDAY": -12_500_000_000.0}),
    ("ZABCDRECORD", {"Z_PK": 2, "ZORGANIZATION": "Bo's Café " + "é" * 60}),
    ("ZABCDRECORD", {"Z_PK": 3}),
    ("ZABCDPHONENUMBER", {"Z_PK": 1, "ZOWNER": 1, "ZLABEL": "_$!<Mobile>!$_", "ZFULLNUMBER": "(555) 123-4567"}),
    ("ZABCDEMAILADDRESS", {"Z_PK": 1, "ZOWNER": 2, "ZLABEL": "Support", "ZADDRESS": "Bo@Example.com"}),
    ("ZABCDPOSTALADDRESS", {"Z_PK": 1, "ZOWNER": 1, "ZLABEL": "_$!<Home>!$_", "ZSTREET": "1 A St\nApt 2", "ZCITY": "Town"}),
    ("ZABCDNOTE", {"Z_PK": 1, "ZCONTACT": 1, "ZTEXT": "likes\nfoxes"}),
]
CALLS = [
    ("ZCALLRECORD", {"Z_PK": 1, "ZDATE": T, "ZDURATION": 61.4, "ZADDRESS": "+15551234567", "ZORIGINATED": 1, "ZCALLTYPE": 1}),
    ("ZCALLRECORD", {"Z_PK": 2, "ZDATE": T - 5, "ZDURATION": 0, "ZADDRESS": b"bo@example.com", "ZORIGINATED": 0,
                     "ZANSWERED": 0, "ZCALLTYPE": 8}),
]
REMINDERS = [
    ("ZREMCDBASELIST", {"Z_PK": 1, "ZNAME": "Home"}),
    ("ZREMCDBASELIST", {"Z_PK": 2, "ZNAME": "Gone", "ZMARKEDFORDELETION": 1}),
    ("ZREMCDREMINDER", {"Z_PK": 1, "ZLIST": 1, "ZTITLE": "Milk, eggs", "ZNOTES": "2%\nfresh", "ZDUEDATE": T, "ZALLDAY": 1,
                        "ZCREATIONDATE": 1, "ZCKIDENTIFIER": "R1", "ZPRIORITY": 1, "ZFLAGGED": 1}),
    ("ZREMCDREMINDER", {"Z_PK": 2, "ZLIST": 1, "ZTITLE": "Sub", "ZPARENTREMINDER": 1, "ZCOMPLETED": 1,
                        "ZCOMPLETIONDATE": T, "ZCREATIONDATE": 2}),
    ("ZREMCDREMINDER", {"Z_PK": 3, "ZLIST": 1, "ZTITLE": "Deleted", "ZMARKEDFORDELETION": 1}),
]


def asset(pk, uuid, name, original, **more):
    return [("ZASSET", {"Z_PK": pk, "Z_ENT": 3, "ZUUID": uuid, "ZDIRECTORY": more.pop("directory", uuid[0]),
                        "ZFILENAME": name, "ZDATECREATED": T + pk, "ZKIND": 0, "ZTRASHEDSTATE": 0, "ZHIDDEN": 0, **more}),
            ("ZADDITIONALASSETATTRIBUTES", {"Z_PK": pk + 100, "ZASSET": pk, "ZORIGINALFILENAME": original,
                                            "ZTIMEZONEOFFSET": -18000, "ZTITLE": "A & B" if pk == 1 else None})]


def photos(directory=None):
    d = {"directory": directory} if directory else {}
    return [
        *asset(1, "AAA", "AAA.heic" if not directory else "IMG_1.HEIC", "IMG_1.HEIC", ZKINDSUBTYPE=2, ZFAVORITE=1,
               ZLATITUDE=-33.5, ZLONGITUDE=151.25, ZADJUSTMENTSSTATE=2, **d),
        *asset(2, "BBB", "BBB.jpeg" if not directory else "IMG_2.JPG", "IMG_1.HEIC", ZLATITUDE=-180.0, ZLONGITUDE=-180.0, **d),
        *asset(3, "CCC", "CCC.png" if not directory else "IMG_3.PNG", "hidden.png", ZHIDDEN=1, **d),
        *asset(4, "DDD", "DDD.png" if not directory else "IMG_4.PNG", "trash.png", ZTRASHEDSTATE=1, **d),
        *asset(5, "EEE", "EEE.png" if not directory else "IMG_5.PNG", "cloud only.png", **d),
        ("ZGENERICALBUM", {"Z_PK": 1, "ZKIND": 2, "ZTITLE": "Sea/Sun", "ZTRASHEDSTATE": 0}),
        ("ZGENERICALBUM", {"Z_PK": 2, "ZKIND": 1505, "ZTITLE": "System", "ZTRASHEDSTATE": 0}),
        ("Z_35ASSETS", {"Z_35ALBUMS": 1, "Z_3ASSETS": 1}), ("Z_35ASSETS", {"Z_35ALBUMS": 2, "Z_3ASSETS": 1}),
        ("ZKEYWORD", {"Z_PK": 1, "ZTITLE": "beach"}), ("Z_1KEYWORDS", {"Z_1ASSETATTRIBUTES": 101, "Z_54KEYWORDS": 1}),
        ("ZASSETDESCRIPTION", {"Z_PK": 1, "ZASSETATTRIBUTES": 101, "ZLONGDESCRIPTION": "x < y"}),
    ]

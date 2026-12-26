"""Build a synthetic old Windows drive. Every file, name and address in it is made up."""
import ctypes
import json
import os
import sqlite3
import struct
import subprocess
import time
import zlib

CHROME = r"AppData\Local\Google\Chrome\User Data\Default"
FIREFOX = r"AppData\Roaming\Mozilla\Firefox\Profiles\abc.default"
DEEP = "\\".join("a rather long folder name %02d" % i for i in range(12))
PHOTOS = 75


def png(r, g, b, n=64):
    rows = b"".join(b"\0" + bytes((r, g, (b + y * 3) % 256)) * n for y in range(n))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def exif(latitude, longitude, when, maker="Samsung", model="SM-G960F", order="<"):
    """The block a phone writes: date, camera and position."""
    def directory(entries, start):
        head, tail = struct.pack(order + "H", len(entries)), b""
        for tag, kind, count, data in entries:
            if len(data) > 4:
                where = start + 6 + 12 * len(entries) + len(tail)
                tail, data = tail + data, struct.pack(order + "I", where)
            head += struct.pack(order + "HHI", tag, kind, count) + data.ljust(4, b"\0")
        return head + b"\0\0\0\0" + tail

    def text(tag, value):
        return tag, 2, len(value) + 1, value.encode() + b"\0"

    def degrees(tag, value):
        seconds = round(abs(value) * 360000)
        return tag, 5, 3, struct.pack(order + "6I", seconds // 360000, 1, seconds // 6000 % 60, 1, seconds % 6000, 100)

    def main(details, position):
        return directory([text(0x10F, maker), text(0x110, model), (0x8769, 4, 1, struct.pack(order + "I", details)),
                          (0x8825, 4, 1, struct.pack(order + "I", position))], 8)
    details_at = 8 + len(main(0, 0))
    details = directory([text(0x9003, when)], details_at)
    position = directory([text(1, "N" if latitude >= 0 else "S"), degrees(2, latitude),
                          text(3, "E" if longitude >= 0 else "W"), degrees(4, longitude)], details_at + len(details))
    return ((b"II*\0" if order == "<" else b"MM\0*") + struct.pack(order + "I", 8)
            + main(details_at, details_at + len(details)) + details + position)


def jpeg_with(block, picture):
    """Insert an EXIF block at the start of a JPEG."""
    block = b"Exif\0\0" + block
    return picture[:2] + b"\xff\xe1" + struct.pack(">H", len(block) + 2) + block + picture[2:]


def snss_page(command, tab, index, url, title):
    raw = url.encode()
    body = struct.pack("<iii", tab, index, len(raw)) + raw.ljust((len(raw) + 3) // 4 * 4, b"\0")
    body += struct.pack("<i", len(title)) + title.encode("utf-16-le")
    body = struct.pack("<I", len(body)) + body
    return struct.pack("<HB", len(body) + 1, command) + body


def lz4_literals_and_run(text, at, run):
    """Compress as: literals, one overlapping match of `run` bytes, literals."""
    def sequence(literals, match=None):
        def extended(value):
            return b"\xff" * (value // 255) + bytes([value % 255])
        out = bytes([min(len(literals), 15) << 4 | (min(match - 4, 15) if match else 0)])
        out += extended(len(literals) - 15) if len(literals) >= 15 else b""
        out += literals
        if match:
            out += struct.pack("<H", 1) + (extended(match - 19) if match >= 19 else b"")
        return out
    return sequence(text[:at], run) + sequence(text[at + run:])


def has_offreg():
    try:
        ctypes.WinDLL("offreg.dll")
        return True
    except OSError:
        return False


def write_hive(path, keys):
    dll, handle = ctypes.WinDLL("offreg.dll"), ctypes.c_void_p
    dll.ORCreateHive.argtypes = [handle]
    dll.ORCreateKey.argtypes = [handle, ctypes.c_wchar_p, handle, ctypes.c_uint32, handle, handle, handle]
    dll.ORSetValue.argtypes = [handle, ctypes.c_wchar_p, ctypes.c_uint32, handle, ctypes.c_uint32]
    dll.ORSaveHive.argtypes = [handle, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    hive = handle()
    dll.ORCreateHive(ctypes.byref(hive))
    for key, values in keys.items():
        current = hive
        for part in key.split("\\"):
            child = handle()
            dll.ORCreateKey(current, part, None, 0, None, ctypes.byref(child), None)
            current = child
        for name, value in values.items():
            data = (value + "\0").encode("utf-16-le") if isinstance(value, str) else struct.pack("<I", value)
            dll.ORSetValue(current, name, 1 if isinstance(value, str) else 4, data, len(data))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    code = dll.ORSaveHive(hive, path, 6, 1)
    if code:
        raise OSError(code, "ORSaveHive")


def build(root):
    root = os.path.abspath(root)
    home = os.path.join(root, "Users", "olduser")

    def put(rel, data=None, year=2020, base=home):
        path = "\\\\?\\" + os.path.join(base, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(rel.encode() * 40 if data is None else data)
        when = time.mktime((year, 6, 15, 12, 0, 0, 0, 0, -1))
        os.utime(path, (when, when))

    def database(rel, *statements):
        path = os.path.join(home, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        db = sqlite3.connect(path)
        for sql, *values in statements:
            db.execute(sql, values)
        db.commit()
        db.close()

    # personal files
    for i in range(PHOTOS):
        put(r"Pictures\Holidays\photo %03d.png" % i, png(i * 3, 120, 90), 2018 + i % 4)
    put("Pictures\\però #1 & 100% 'sì' 日本 😀.png", png(200, 40, 40), 2021)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sign.jpg"), "rb") as f:
        put(r"Pictures\trip.jpg", jpeg_with(exif(44.4949, 11.3426, "2019:08:10 17:45:00"), f.read()))
    put(DEEP + r"\at the bottom.jpg", png(1, 200, 1))
    for rel in (r"Pictures\IMG_0001.HEIC", r"Videos\sea.mp4", r"Music\song.mp3", r"Documents\thesis.docx",
                r"Documents\Outlook Files\mail.pst", r"Documents\vault.kdbx", r".ssh\id_rsa",
                r"Desktop\project.psd", r"Desktop\game.sav", r"Downloads\setup_vlc.exe",
                r"AppData\Roaming\.minecraft\saves\World\level.dat",
                r"AppData\Roaming\.minecraft\saves\World\region\r.0.0.mca"):
        put(rel)
    put(r"Documents\empty.txt", b"")
    # mail is recovered, the password store next to it is not
    mail = r"AppData\Roaming\Thunderbird\Profiles\x.default"
    for rel in (mail + r"\Mail\Inbox", mail + r"\key4.db", mail + r"\logins.json", r"Desktop\old profile\Login Data"):
        put(rel)
    # things that must be left out
    for rel in (r"Desktop\Chrome.lnk", r"Desktop\desktop.ini", r"Desktop\site\node_modules\a\index.js",
                r"AppData\Local\Temp\rubbish.jpg"):
        put(rel)
    # outside the user profile
    put(r"More photos\granny.jpg", png(9, 9, 200), base=root)
    put(r"More photos\unknown.xyz", base=root)
    put(r"Windows\System32\wallpaper.jpg", base=root)
    put(r"Program Files\VLC\vlc.exe", base=root)
    put(r"Windows.old\Users\older\Pictures\ancient.png", png(120, 0, 120), 2014, base=root)
    put(r"Program Files (x86)\Steam\steamapps\appmanifest_400.acf",
        b'"AppState"\n{\n"appid" "400"\n"name"\t\t"Portal"\n}', base=root)
    put(r"Work\code\main.py", base=root)          # a project outside the user profile
    put(r"Tools\editor\core.dll", base=root)     # an installed program: its data is left out
    put(r"Tools\editor\data\cache.pak", base=root)
    put(r"Games\steamapps\common\intro.mp4", base=root)
    put(r"Documents\ends with a dot.\aux.txt", b"names Windows itself refuses")
    # a junction to the PC in use today: it must never be followed
    today = root + "_todays_pc"
    os.makedirs(today, exist_ok=True)
    with open(os.path.join(today, "DO_NOT_COPY.jpg"), "w") as f:
        f.write("x")
    subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(home, "My Documents"), today],
                   check=True, capture_output=True)

    # recycle bin: one deleted file (format 2) and one deleted folder (format 1)
    deleted = "C:\\Users\\olduser\\Desktop\\thrown away.png"
    bin_folder = "$Recycle.Bin\\S-1-5-21-1\\"
    put(bin_folder + "$IABC123.png", struct.pack("<qqqi", 2, 100, 0, len(deleted) + 1)
        + (deleted + "\0").encode("utf-16-le"), base=root)
    put(bin_folder + "$RABC123.png", png(250, 250, 0), 2019, base=root)
    put(bin_folder + "$IDEF456", struct.pack("<qqq", 1, 100, 0)
        + "C:\\Users\\olduser\\Old papers".encode("utf-16-le").ljust(520, b"\0"), base=root)
    put(bin_folder + r"$RDEF456\inside\letter.pdf", base=root)

    # Chrome
    put(CHROME + r"\Preferences", json.dumps({
        "profile": {"name": "Person 1"}, "account_info": [{"email": "olduser@example.com"}]}).encode())
    put(CHROME + r"\Bookmarks", json.dumps({"roots": {"bookmark_bar": {"name": "Bar", "type": "folder", "children": [
        {"type": "url", "name": "Recipes </script><img src=x onerror=alert(1)>", "url": "https://example.com/recipes"},
        {"type": "folder", "name": "School", "children": [
            {"type": "url", "name": "Register", "url": "https://example.org/r?a=1&b=2"},
            {"type": "url", "name": "bookmarklet", "url": "javascript:alert(1)"}]}]}}}).encode())
    when = (1600000000 + 11644473600) * 10**6
    database(CHROME + r"\History",
             ("create table urls(id integer primary key, url, title, visit_count, last_visit_time)",),
             ("insert into urls values(1, 'https://example.com/a', 'Page à', 7, ?)", when),
             ("insert into urls values(2, 'https://example.com/b', '', 1, ?)", when - 10**12))
    database(CHROME + r"\Login Data",
             ("create table logins(origin_url, username_value, password_value, date_created, blacklisted_by_user)",),
             ("insert into logins values('https://forum.example.com/', 'old_nick', ?, ?, 0)", b"ENCRYPTED-SECRET", when),
             ("insert into logins values('https://never.example.com/', '', x'', ?, 1)", when))
    put(CHROME + r"\Sessions\Session_1", b"SNSS" + struct.pack("<i", 3)
        + snss_page(6, 1, 0, "https://example.com/one", "One") + snss_page(6, 1, 1, "https://example.com/two", "Twò")
        + struct.pack("<HBii", 9, 7, 1, 0) + snss_page(6, 2, 0, "https://example.com/three", "Three"))
    # Firefox, Internet Explorer, Sticky Notes, a Store app
    database(FIREFOX + r"\places.sqlite",
             ("create table moz_places(id integer primary key, url, title, visit_count, last_visit_date)",),
             ("create table moz_bookmarks(id integer primary key, type, fk, parent, title)",),
             ("insert into moz_places values(1, 'https://example.net/ff', 'FF', 3, 1500000000000000)",),
             ("insert into moz_bookmarks values(1, 2, null, 0, 'Menu')",),
             ("insert into moz_bookmarks values(2, 1, 1, 1, 'FF bookmark')",))
    put(FIREFOX + r"\logins.json", json.dumps({"logins": [{
        "hostname": "https://shop.example.net", "encryptedUsername": "xx", "timeCreated": 1500000000000}]}).encode())
    session = json.dumps({"windows": [{"tabs": [{"index": 2, "entries": [
        {"url": "https://a.example", "title": "A"}, {"url": "https://b.example", "title": "a" * 50}]}]}]}).encode()
    put(FIREFOX + r"\sessionstore.jsonlz4", b"mozLz40\0" + struct.pack("<I", len(session))
        + lz4_literals_and_run(session, session.index(b"a" * 50) + 1, 49))
    put(r"Favorites\Links\Old site.url", b"[InternetShortcut]\r\nURL=https://example.edu/\r\n")
    database(r"AppData\Local\Packages\Microsoft.MicrosoftStickyNotes_8wekyb3d8bbwe\LocalState\plum.sqlite",
             ("create table Note(Text)",),
             ("insert into Note values('\\id=12345678-1234-1234-1234-123456789012 buy milk')",))
    os.makedirs(os.path.join(home, r"AppData\Local\Packages\SpotifyAB.SpotifyMusic_zpd"))

    if has_offreg():
        uninstall = r"Microsoft\Windows\CurrentVersion\Uninstall" + "\\"
        write_hive(os.path.join(root, r"Windows\System32\config\SOFTWARE"), {
            uninstall + "VLC": {"DisplayName": "VLC media player", "DisplayVersion": "3.0.8",
                                "Publisher": "VideoLAN", "InstallDate": "20200301"},
            uninstall + "Hidden": {"DisplayName": "Component", "SystemComponent": 1},
            r"Microsoft\Windows NT\CurrentVersion": {"ProductName": "Windows 10 Home", "ReleaseId": "2009"}})
        write_hive(os.path.join(home, "NTUSER.DAT"), {
            "Software\\" + uninstall + "Discord": {"DisplayName": "Discord", "DisplayVersion": "1.0"}})
    return root

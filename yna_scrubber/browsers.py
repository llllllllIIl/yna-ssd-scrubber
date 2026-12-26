"""Read bookmarks, history, open tabs and account names left by old browsers.

Saved passwords and cookies are encrypted with the old Windows account. They are
never decrypted, copied or shown.
"""
import json
import os
import re
import shutil
import sqlite3
import struct
import tempfile

from .paths import is_dir, is_file, list_dir, log_error, long, read_file, read_text, walk_files

CHROMIUM = [
    ("Chrome", r"AppData\Local\Google\Chrome\User Data"),
    ("Edge", r"AppData\Local\Microsoft\Edge\User Data"),
    ("Brave", r"AppData\Local\BraveSoftware\Brave-Browser\User Data"),
    ("Vivaldi", r"AppData\Local\Vivaldi\User Data"),
    ("Chromium", r"AppData\Local\Chromium\User Data"),
    ("Yandex", r"AppData\Local\Yandex\YandexBrowser\User Data"),
    ("Opera", r"AppData\Roaming\Opera Software\Opera Stable"),
    ("Opera GX", r"AppData\Roaming\Opera Software\Opera GX Stable"),
]
FIREFOX = r"AppData\Roaming\Mozilla\Firefox\Profiles"
STICKY_NOTES = "Microsoft.MicrosoftStickyNotes_"


def query(path, sql):
    """Run a query on a temporary copy, so the original database is never touched."""
    if not is_file(path):
        return []
    tmp = tempfile.mkdtemp(prefix="yna_")
    try:
        copy = os.path.join(tmp, "db")
        for suffix in ("", "-wal", "-journal"):
            if is_file(path + suffix):
                shutil.copyfile(long(path + suffix), copy + suffix)
        db = sqlite3.connect(copy)
        db.text_factory = lambda b: b.decode("utf-8", "replace")
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()
    except (OSError, sqlite3.Error) as e:
        log_error(path, e)
        return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def read_json(path):
    text = read_text(path)
    if not text:
        return {}
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except ValueError as e:
        log_error(path, e)
        return {}


def chrome_time(microseconds):
    """Chrome counts microseconds from 1601; convert to a Unix timestamp."""
    return max(0, int((microseconds or 0) / 1e6 - 11644473600))


def parse_snss(data, is_tab_file):
    """Return (url, title) of the tabs saved in a Chromium SNSS session file."""
    if data[:4] != b"SNSS" or len(data) < 8 or struct.unpack_from("<i", data, 4)[0] not in (1, 3):
        return []
    navigation, selection = (1, 4) if is_tab_file else (6, 7)
    tabs, selected, pos = {}, {}, 8
    while pos + 3 <= len(data):
        size = struct.unpack_from("<H", data, pos)[0]
        if size == 0 or pos + 2 + size > len(data):
            break
        command, body = data[pos + 2], data[pos + 3:pos + 2 + size]
        pos += 2 + size
        try:
            if command == navigation:
                tab, index, url_size = struct.unpack_from("<iii", body, 4)
                url = body[16:16 + url_size].decode("utf-8", "replace")
                at = 16 + (url_size + 3) // 4 * 4
                title_size = struct.unpack_from("<i", body, at)[0]
                title = body[at + 4:at + 4 + title_size * 2].decode("utf-16-le", "replace")
                tabs.setdefault(tab, {})[index] = (url, title)
            elif command == selection:
                tab, index = struct.unpack_from("<ii", body, 0)
                selected[tab] = index
        except struct.error:
            continue
    return [pages.get(selected.get(tab), pages[max(pages)]) for tab, pages in tabs.items()]


def lz4_decompress(src):
    """Decompress one raw LZ4 block, the format used by Firefox session files."""
    out, i = bytearray(), 0

    def extended(length):
        nonlocal i
        if length == 15:
            while True:
                byte = src[i]
                i += 1
                length += byte
                if byte != 255:
                    break
        return length

    while i < len(src):
        token = src[i]
        i += 1
        literals = extended(token >> 4)
        out += src[i:i + literals]
        i += literals
        if i >= len(src):
            break
        distance = src[i] | src[i + 1] << 8
        i += 2
        length = extended(token & 15) + 4
        start = len(out) - distance
        if distance == 0 or start < 0:
            raise ValueError("damaged session file")
        for k in range(length):
            out.append(out[start + k])
    return bytes(out)


class BrowserData:
    def __init__(self):
        self.sources, self.bookmarks, self.history, self.tabs, self.accounts = [], [], [], [], []

    def collect(self, users):
        for user, home in users:
            for browser, sub in CHROMIUM:
                if is_dir(os.path.join(home, sub)):
                    self._chromium(user, browser, os.path.join(home, sub))
            if is_dir(os.path.join(home, FIREFOX)):
                self._firefox(user, os.path.join(home, FIREFOX))
            self._internet_explorer(user, home)
        self.history.sort(key=lambda row: -row[4])
        return self

    def as_dict(self):
        return dict(vars(self))

    def _source(self, name):
        self.sources.append(name)
        return len(self.sources) - 1

    def _add_tabs(self, source, pages):
        seen = set()
        for url, title in pages:
            if url.startswith(("http://", "https://")) and url not in seen:
                seen.add(url)
                self.tabs.append([source, title, url])

    def _chromium(self, user, browser, base):
        profiles = [path for _, path, _, is_directory in list_dir(base) if is_directory] + [base]
        for profile in profiles:
            if not any(is_file(os.path.join(profile, f)) for f in ("History", "Bookmarks", "Login Data")):
                continue
            preferences = read_json(os.path.join(profile, "Preferences"))
            label = (preferences.get("profile") or {}).get("name") or os.path.basename(profile)
            source = self._source("%s, %s (%s)" % (browser, label, user))
            for account in preferences.get("account_info") or []:
                if isinstance(account, dict) and account.get("email"):
                    self.accounts.append([source, browser, account["email"], 0])

            roots = read_json(os.path.join(profile, "Bookmarks")).get("roots") or {}
            for root in roots.values():
                if isinstance(root, dict):
                    self._chromium_folder(source, root, root.get("name", ""))

            for url, title, visits, last in query(
                    os.path.join(profile, "History"),
                    "SELECT url, title, visit_count, last_visit_time FROM urls"):
                self.history.append([source, title or "", url or "", visits or 0, chrome_time(last)])
            # Site and user name only: the password column is never read.
            for site, name, created in query(
                    os.path.join(profile, "Login Data"),
                    "SELECT origin_url, username_value, date_created FROM logins "
                    "WHERE blacklisted_by_user = 0"):
                self.accounts.append([source, site or "", name or "", chrome_time(created)])

            pages = []
            for name in ("Current Session", "Last Session", "Current Tabs", "Last Tabs"):
                pages += parse_snss(read_file(os.path.join(profile, name)) or b"", name.endswith("Tabs"))
            sessions = os.path.join(profile, "Sessions")
            if is_dir(sessions):
                for name, path, _, _ in list_dir(sessions):
                    if name.startswith(("Session_", "Tabs_")):
                        pages += parse_snss(read_file(path) or b"", name.startswith("Tabs_"))
            self._add_tabs(source, pages)

    def _chromium_folder(self, source, node, folder):
        for child in node.get("children") or []:
            if child.get("type") == "folder":
                name = child.get("name", "")
                self._chromium_folder(source, child, folder + " / " + name if folder else name)
            elif child.get("url"):
                self.bookmarks.append([source, folder, child.get("name", ""), child["url"]])

    def _firefox(self, user, base):
        for name, profile, _, is_directory in list_dir(base):
            places = os.path.join(profile, "places.sqlite")
            if not is_directory or not is_file(places):
                continue
            source = self._source("Firefox, %s (%s)" % (name, user))
            for url, title, visits, last in query(
                    places, "SELECT url, title, visit_count, last_visit_date FROM moz_places "
                            "WHERE visit_count > 0"):
                self.history.append([source, title or "", url or "", visits or 0, int((last or 0) / 1e6)])
            for folder, title, url in query(
                    places, "SELECT f.title, b.title, p.url FROM moz_bookmarks b "
                            "JOIN moz_places p ON b.fk = p.id LEFT JOIN moz_bookmarks f ON b.parent = f.id "
                            "WHERE b.type = 1 AND p.url NOT LIKE 'place:%'"):
                self.bookmarks.append([source, folder or "", title or "", url or ""])
            for login in read_json(os.path.join(profile, "logins.json")).get("logins") or []:
                self.accounts.append([source, login.get("hostname", ""), "",
                                      int((login.get("timeCreated") or 0) / 1000)])
            pages = []
            for session in ("sessionstore.jsonlz4", r"sessionstore-backups\recovery.jsonlz4",
                            r"sessionstore-backups\previous.jsonlz4"):
                path = os.path.join(profile, session)
                data = read_file(path)
                if not data or data[:8] != b"mozLz40\0":
                    continue
                try:
                    state = json.loads(lz4_decompress(data[12:]).decode("utf-8", "replace"))
                    for window in state.get("windows", []):
                        for tab in window.get("tabs", []):
                            entries = tab.get("entries") or []
                            if entries:
                                page = entries[min(max(tab.get("index", 1) - 1, 0), len(entries) - 1)]
                                pages.append((page.get("url", ""), page.get("title", "")))
                except (ValueError, IndexError) as e:
                    log_error(path, e)
            self._add_tabs(source, pages)

    def _internet_explorer(self, user, home):
        base = os.path.join(home, "Favorites")
        if not is_dir(base):
            return
        found = []
        for path, _ in walk_files(base):
            if path.lower().endswith(".url"):
                url = re.search(r"^URL=(\S+)", read_text(path), re.M)
                if url:
                    folder = os.path.relpath(os.path.dirname(path), base)
                    found.append(["" if folder == "." else folder, os.path.basename(path)[:-4], url.group(1)])
        if found:
            source = self._source("Internet Explorer (%s)" % user)
            self.bookmarks += [[source] + row for row in found]


def sticky_notes(users):
    """Return [user, text] for every note of the Windows Sticky Notes app."""
    notes = []
    for user, home in users:
        packages = os.path.join(home, r"AppData\Local\Packages")
        if not is_dir(packages):
            continue
        for name, path, _, _ in list_dir(packages):
            if name.startswith(STICKY_NOTES):
                for (text,) in query(os.path.join(path, "LocalState", "plum.sqlite"), "SELECT Text FROM Note"):
                    text = re.sub(r"\\id=[0-9a-fA-F-]{36} ?", "", text or "").strip()
                    if text:
                        notes.append([user, text])
    return notes

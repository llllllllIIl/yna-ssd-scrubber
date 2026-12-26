"""The guided program: menus, questions and the order of the steps."""
import ctypes
import os
import re
import shutil
import subprocess
import sys
import traceback

from . import console as ui
from . import packages
from .browsers import BrowserData, sticky_notes
from .i18n import LANGUAGES, language, set_language, t, windows_language
from .paths import errors, human, long, write_text
from .programs import list_programs
from .report import write_report
from .scanner import CATEGORIES, NEW, Scanner, user_folders

FOLDER = "YNA-SSD-Scrubber"
UPLOAD_SITE = "https://www.swisstransfer.com/%s"
REMOVABLE, FIXED = 2, 3


class Stop(Exception):
    """Ends the run with a message for the user."""


def show(target):
    """Open a file, folder or site through Explorer, so it never runs as administrator."""
    if sys.stdin.isatty() and (target.startswith("https://") or os.path.exists(target)):
        subprocess.run(["explorer.exe", target])


def drives():
    kernel = ctypes.windll.kernel32
    kernel.SetErrorMode(1)  # no "insert a disk" windows for empty card readers
    system, mask, found = os.environ.get("SystemDrive", "C:").upper(), kernel.GetLogicalDrives(), []
    for i in range(26):
        letter = chr(65 + i) + ":"
        kind = kernel.GetDriveTypeW(letter + "\\") if mask >> i & 1 else 0
        if kind not in (REMOVABLE, FIXED):
            continue
        name, fs = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
        ok = bool(kernel.GetVolumeInformationW(letter + "\\", name, 261, None, None, None, fs, 261))
        windows = ok and os.path.isdir(letter + r"\Windows\System32")
        found.append({
            "letter": letter, "ok": ok, "name": name.value or t("unnamed"), "fs": fs.value,
            "usage": shutil.disk_usage(letter + "\\") if ok else None,
            "removable": kind == REMOVABLE, "system": letter == system,
            "users": [u for u, _ in user_folders(letter + "\\") if u.lower() != "public"] if windows else []})
    return found


def ask_source():
    others = [d for d in drives() if not d["system"]]
    if not others:
        raise Stop(t("no_drives"))
    ui.heading(t("drives"))
    for d in others:
        ui.line("%s  %s" % (d["letter"], t("drive_line", d["name"], human(d["usage"].used), human(d["usage"].total))
                            if d["ok"] else t("drive_locked")))
        if d["users"]:
            ui.line("    " + t("drive_users", ", ".join(d["users"])))
    while True:
        answer = ui.ask(t("ask_source")).upper().rstrip(":\\")
        chosen = next((d for d in others if d["letter"] == answer + ":"), None)
        if chosen is None:
            ui.warn(t("not_listed"))
        elif not chosen["ok"]:
            ui.warn(t("unlock_first"))
            others = [d for d in drives() if not d["system"]] or others
        else:
            return chosen["letter"] + "\\"


def ask_target(source):
    ui.heading(t("where_save"))
    usable = [d for d in drives() if d["ok"] and d["letter"] != source[:2].upper()]
    for d in usable:
        ui.line("%s  %s" % (d["letter"], t("free", d["name"], human(d["usage"].free))))
        if d["fs"] == "FAT32":
            ui.line("    " + t("fat32"))
    # Prefer a USB stick: on somebody else's PC nothing should stay behind.
    stick = next((d["letter"] for d in usable if d["removable"] and not d["system"]
                  and d["usage"].free > 2 * packages.RESERVE), None)
    default = (stick or os.environ.get("SystemDrive", "C:")) + "\\" + FOLDER
    while True:
        answer = ui.ask(t("ask_target"), default)
        if re.fullmatch(r"[A-Za-z]:?\\?", answer):
            answer = answer[0].upper() + ":\\" + FOLDER
        answer = os.path.abspath(answer)
        if os.path.splitdrive(answer)[0].upper() == source[:2].upper():
            ui.warn(t("target_is_source"))
            continue
        try:
            os.makedirs(long(answer), exist_ok=True)
            return answer
        except OSError as e:
            ui.warn(t("cannot_write", e.strerror))


def show_categories(entries):
    ui.heading(t("found"))
    for number, category in enumerate(CATEGORIES, 1):
        group = [e for e in entries if e.category == category]
        if group:
            ui.line("%2d  %-12s %18s %12s" % (number, t("cat_" + category), t("items", len(group)),
                                              human(sum(e.size for e in group))))
    ui.line("    %-12s %18s %12s" % (t("total"), t("items", len(entries)), human(sum(e.size for e in entries))))


def ask_categories(entries, space):
    """space is the usable number of bytes, or None when there is no limit."""
    while True:
        answer = ui.ask(t("what")).lower()
        if answer == "n":
            return []
        try:
            chosen = [CATEGORIES[int(n) - 1] for n in answer.split(",") if 1 <= int(n) <= len(CATEGORIES)] \
                if answer else CATEGORIES
        except ValueError:
            chosen = []
        needed = sum(e.size for e in entries if e.category in chosen)
        if not chosen:
            ui.warn(t("not_understood"))
        elif space is not None and needed > space:
            ui.warn(t("too_big", human(needed), human(max(0, space))))
        else:
            return chosen


def ask_limit():
    """Largest total size of the packages in bytes, or None."""
    while True:
        answer = ui.ask(t("ask_limit")).lower().replace("gb", "").replace(",", ".").strip()
        if not answer:
            return None
        try:
            limit = float(answer)
        except ValueError:
            limit = 0
        if 0 < limit < 100000:
            ui.line(t("limit_note"))
            return int(limit * 10**9)
        ui.warn(t("not_understood"))


def recover():
    source = ask_source()
    try:
        os.listdir(source)
    except OSError as e:
        raise Stop("%s: %s" % (source, e.strerror)) from e

    print()
    progress = ui.Progress()
    ui.step(t("scan"))
    scanner = Scanner(source, lambda n: progress.update(t("scan_count", n))).run()
    progress.clear()
    ui.good(t("scan_count", len(scanner.entries)))
    ui.step(t("scan_browsers"))
    browsers = BrowserData().collect(scanner.users)
    notes = sticky_notes(scanner.users)
    ui.good(t("found_browsers", len(browsers.bookmarks), len(browsers.history),
              len(browsers.tabs), len(browsers.accounts)))
    ui.step(t("scan_programs"))
    programs = list_programs(scanner.root, scanner.users)
    ui.good(t("found_programs", len(programs["installed"])))

    available = [e for e in scanner.entries if e.status == NEW]
    show_categories(available)
    online = ui.menu(t("how"), [t("how_drive"), t("how_online")]) == 2
    target = ask_target(source)
    space = packages.free_space(target) - packages.RESERVE
    chosen = ask_categories(available, None if online else space)
    limit = ask_limit() if online and chosen else None
    order = packages.IMPORTANCE if limit else CATEGORIES
    entries = sorted((e for e in available if e.category in chosen), key=lambda e: order.index(e.category))

    def report(folder):
        write_report(folder, scanner, browsers, notes, programs)

    print()
    if online:
        send(entries, target, report, progress, limit)
    else:
        copy(entries, target, report, progress)
    if errors:
        ui.warn(t("unreadable", len(errors)))
    if target[:2].upper() == os.environ.get("SystemDrive", "C:").upper():
        ui.warn(t("clean_up", target))


def copy(entries, target, report, progress):
    report(target)  # the catalogue exists even if the copy is interrupted
    if entries:
        ui.step(t("copying"))
        try:
            finished = packages.copy_entries(entries, target, lambda done, total: progress.update(
                t("of", human(done), human(total)), done / total))
            progress.clear()
            if not finished:
                ui.warn(t("stop_space"))
        except KeyboardInterrupt:
            progress.clear()
            ui.warn(t("interrupted_copy"))
        ui.good(t("copied", sum(e.status == "c" for e in entries)))
    report(target)
    print()
    ui.good(t("done_copy", target))
    show(os.path.join(target, t("file_catalog")))


def send(entries, target, report, progress, limit):
    folder, n = os.path.join(target, t("to_send")), 2
    while os.path.exists(folder):
        folder, n = os.path.join(target, "%s %d" % (t("to_send"), n)), n + 1
    os.makedirs(folder)
    password = packages.new_password()
    write_text(os.path.join(target, t("password_file", os.path.basename(folder))),
               "%s\n\n%s\n" % (password, t("password_text")))

    def wait_for_space(needed):
        progress.clear()
        ui.warn(t("space_out", human(needed)))
        ready = packages.ready_packages(folder)
        if ready:
            ui.line(t("space_upload", len(ready), folder))
        return ui.ask(t("space_ask")).lower() not in ("f", "s")

    ui.step(t("packing"))
    fat32 = any(d["letter"] == target[:2].upper() and d["fs"] == "FAT32" for d in drives())
    result = packages.pack_entries(
        entries, folder, password, wait_for_space,
        lambda i, done, total: progress.update(t("packing_part", i, human(done), human(total)), done / total),
        limit=limit and int(limit * 0.99),  # the rest is for the catalogue
        max_file=packages.FAT32_FILE if fat32 else None)
    progress.clear()
    if result.interrupted:
        ui.warn(t("interrupted_pack"))
    if result.left_out:
        ui.warn(t("left_out", result.left_out))
    packages.pack_catalog(folder, password, result.packages, report)

    sizes = [os.path.getsize(os.path.join(folder, name)) for name in packages.ready_packages(folder)]
    ui.good(t("done_pack", len(sizes), human(sum(sizes)), folder))
    print("\n    PASSWORD  " + ui.paint(ui.INVERSE, " %s " % password))
    ui.line(t("send_password"))
    print()
    ui.line(t("send_how"))
    transfers = -(-sum(sizes) // packages.TRANSFER_LIMIT)
    if transfers > 1:
        ui.line(t("send_many", transfers))
    if ui.ask(t("open_site")).lower() != "n":
        show(folder)
        show(UPLOAD_SITE % language())


def open_received():
    here = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else sys.argv[0]))
    downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    default = next((f for f in (here, downloads) if packages.find_packages(f)), downloads)
    while True:
        folder = ui.ask(t("ask_packages"), default)
        found = packages.find_packages(folder)
        if found:
            break
        ui.warn(t("no_packages"))
    ui.good(t("packages_found", len(found)))
    while True:
        password = ui.ask(t("password"))
        try:
            packages.check_password(found[min(found)], password)
            break
        except packages.WrongPassword:
            ui.warn(t("password_wrong"))
        except packages.Damaged as e:
            raise Stop(t("damaged", e)) from e
    target = os.path.abspath(ui.ask(t("ask_open_to"), os.path.join(folder, FOLDER)))
    ui.step(t("opening"))
    progress = ui.Progress()
    try:
        manifest, missing, damaged = packages.open_packages(
            found, password, target, lambda n: progress.update("%s %02d" % (t("package"), n), n / (max(found) or 1)))
    except packages.NoSpace as e:
        raise Stop(t("no_space_open", e)) from e
    progress.clear()
    if manifest is None:
        ui.warn(t("no_catalog"))
    for key, numbers in (("missing", missing), ("broken", damaged)):
        if numbers:
            ui.warn(t(key, ", ".join("%02d" % n for n in numbers)))
    ui.good(t("done_open", target))
    # The name comes from a received file: accept only an HTML page inside the folder.
    catalog = os.path.basename(str((manifest or {}).get("catalog", "")))
    show(os.path.join(target, catalog) if catalog.endswith(".html") else target)


def run_as_administrator():
    """Restart with administrator rights; True when the new window has opened."""
    arguments = "--recover --lang " + language()
    if not getattr(sys, "frozen", False):
        arguments = '"%s" %s' % (os.path.abspath(sys.argv[0]), arguments)
    ui.step(t("elevate"))
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, arguments, None, 1) > 32


def main():
    arguments = sys.argv[1:]
    restarted = "--recover" in arguments
    ui.setup()
    set_language(windows_language())
    try:
        ui.intro(animate=not restarted)
        if "--lang" in arguments and arguments[-1] in LANGUAGES:
            set_language(arguments[-1])
        else:
            default = LANGUAGES.index(language()) + 1
            set_language(LANGUAGES[ui.menu("Lingua / Language", ["Italiano", "English"], str(default)) - 1])
        ui.about()
        choice = 1 if restarted else ui.menu(t("menu"), [t("menu_recover"), t("menu_open")])
        if choice == 1 and not restarted and not ctypes.windll.shell32.IsUserAnAdmin():
            if run_as_administrator():
                return
            ui.warn(t("not_elevated"))
        recover() if choice == 1 else open_received()
    except Stop as e:
        print()
        ui.warn(str(e))
    except (KeyboardInterrupt, EOFError):
        print("\n" + t("closed"))
    except Exception:
        traceback.print_exc()
        ui.warn(t("crash"))
    if sys.stdin.isatty():
        input("\n" + t("press_enter"))

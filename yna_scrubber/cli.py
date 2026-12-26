"""The guided program: menus, questions and the order of the steps."""
import ctypes
import os
import re
import subprocess
import sys
import traceback

from . import console as ui
from . import drives, packages, photos
from .browsers import BrowserData, sticky_notes
from .i18n import LANGUAGES, STRINGS, language, set_language, t, windows_language
from .paths import enable_backup_privilege, errors, human, long, write_text
from .programs import list_programs
from .report import package_page, write_report
from .scanner import CATEGORIES, COPIED, NEW, Scanner

FOLDER = "YNA-SSD-Scrubber"
UPLOAD_SITE = "https://www.swisstransfer.com/%s"


class Stop(Exception):
    """Ends the run with a message for the user."""


def show(target):
    """Open a file, folder or site through Explorer, so it never runs as administrator."""
    if sys.stdin.isatty() and (target.startswith("https://") or os.path.exists(target)):
        subprocess.run(["explorer.exe", target])


# ------------------------------------------------------------------ questions

def ask_source():
    """Let the user pick a physical disk; return the partitions that can be read."""
    while True:
        disks = drives.old_disks(drives.partitions())
        if disks:
            break
        ui.warn(t("no_drives"))
        ui.line(t("no_drives_help"))
        if ui.ask(t("try_again")).lower() == "n":
            raise Stop(t("closed"))
    ui.heading(t("drives"))
    options = []
    for disk in disks:
        lines = [disk[0]["model"] or t("disk")]
        for part in disk:
            lines.append("       %s  %s" % (part["letter"], t(
                "drive_line", part["name"] or t("unnamed"), human(part["usage"].used), human(part["usage"].total))
                if part["ok"] else t("drive_locked")))
            if part["users"]:
                lines.append("           " + t("drive_users", ", ".join(part["users"])))
        options.append("\n".join(lines))
    chosen = {part["letter"] for part in disks[ui.menu(t("ask_source"), options) - 1]}
    while True:
        parts = [part for part in drives.partitions() if part["letter"] in chosen]
        locked = [part["letter"] for part in parts if not part["ok"]]
        if not locked:
            break
        ui.warn(t("unlock_first", ", ".join(locked)))
        ui.line(t("unlock_help"))
        if ui.ask(t("unlock_ask")).lower() == "s":
            break
    parts = [part for part in parts if part["ok"]]
    if not parts:
        raise Stop(t("nothing_readable"))
    return parts


def ask_target(source_letters):
    ui.heading(t("where_save"))
    usable = [d for d in drives.partitions() if d["ok"] and d["letter"] not in source_letters]
    for d in usable:
        ui.line("%s  %s" % (d["letter"], t("free", d["name"] or t("unnamed"), human(d["usage"].free))))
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
        if os.path.splitdrive(answer)[0].upper() in source_letters:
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


def ask_limit(size):
    """Return (largest total size in bytes or None, use the strongest compression)."""
    while True:
        answer = ui.ask(t("ask_limit")).lower().replace("gb", "").replace(",", ".").strip()
        if not answer:
            return None, False
        try:
            limit = float(answer)
        except ValueError:
            limit = 0
        if 0 < limit < 100000:
            break
        ui.warn(t("not_understood"))
    limit = int(limit * 10**9)
    if size <= limit:
        return limit, False  # everything fits already: no need to be slow
    ui.line(t("limit_over", human(size)))
    return limit, ui.menu(t("speed"), [t("speed_fast"), t("speed_small")], "1") == 2


def ask_size(total, fat32):
    """Return the approximate size in bytes of each package."""
    names = [t("size_small"), t("size_medium"), t("size_large")]
    size = packages.PACKAGE_SIZES[ui.menu(t("ask_size"), names, "2") - 1]
    if fat32 and size > packages.FAT32_FILE:
        ui.warn(t("size_fat32"))
        size = packages.FAT32_FILE
    ui.line(t("size_count", max(1, -(-total // size))))
    return size


# ------------------------------------------------------------------ recover

def recover():
    if enable_backup_privilege():
        ui.good(t("protected"))
    parts = ask_source()
    letters = {part["letter"] for part in parts}

    print()
    progress = ui.Progress()
    ui.step(t("scan"))
    scanner = Scanner([letter + "\\" for letter in sorted(letters)],
                      lambda n: progress.update(t("scan_count", n))).run()
    progress.clear()
    ui.good(t("scan_count", len(scanner.entries)))
    ui.step(t("scan_browsers"))
    browsers = BrowserData().collect(scanner.users)
    notes = sticky_notes(scanner.users)
    ui.good(t("found_browsers", len(browsers.bookmarks), len(browsers.history),
              len(browsers.tabs), len(browsers.accounts)))
    ui.step(t("scan_programs"))
    programs = list_programs(scanner.roots, scanner.users)
    ui.good(t("found_programs", len(programs["installed"])))

    available = [e for e in scanner.entries if e.status == NEW]
    show_categories(available)
    online = ui.menu(t("how"), [t("how_drive"), t("how_online")]) == 2
    target = ask_target(letters)
    space = packages.free_space(target) - packages.RESERVE
    chosen = ask_categories(available, None if online else space)
    # The most important files first, in case there is no time to finish.
    entries = sorted((e for e in available if e.category in chosen),
                     key=lambda e: packages.IMPORTANCE.index(e.category))
    limit, strong = ask_limit(sum(e.size for e in entries)) if online and entries else (None, False)

    def report(folder):
        write_report(folder, scanner, browsers, notes, programs)

    def page(number, group):
        return package_page(scanner, number, group)

    try:
        if online:
            send(entries, target, report, page, limit, strong)
        else:
            copy(entries, target, report)
    except packages.TargetLost as e:
        raise Stop(t("target_lost", e)) from e
    if errors:
        ui.warn(t("unreadable", len(errors)))
    if target[:2].upper() == os.environ.get("SystemDrive", "C:").upper():
        ui.warn(t("clean_up", target))


def copy(entries, target, report):
    print()
    report(target)  # the catalogue exists even if the copy is interrupted
    if entries:
        ui.step(t("copying"))
        progress = ui.Progress()
        try:
            finished = packages.copy_entries(entries, target, lambda done, total: progress.update(
                t("of", human(done), human(total)), done / total))
            progress.clear()
            if not finished:
                ui.warn(t("stop_space"))
        except KeyboardInterrupt:
            progress.clear()
            ui.warn(t("interrupted_copy"))
        ui.good(t("copied", sum(e.status == COPIED for e in entries)))
    report(target)
    print()
    ui.good(t("done_copy", target))
    show(os.path.join(target, t("file_catalog")))


def send(entries, target, report, page, limit, strong):
    fat32 = any(d["letter"] == target[:2].upper() and d["fs"] == "FAT32" for d in drives.partitions())
    size = ask_size(min(sum(e.size for e in entries), limit or 10**18), fat32)
    print()
    folder, n = os.path.join(target, t("to_send")), 2
    while os.path.exists(folder):
        folder, n = os.path.join(target, "%s %d" % (t("to_send"), n)), n + 1
    os.makedirs(folder)
    password = packages.new_password()
    write_text(os.path.join(target, t("password_file", os.path.basename(folder))),
               "%s\n\n%s\n" % (password, t("password_text")))
    progress = ui.Progress()

    def wait_for_space(needed):
        progress.clear()
        ui.warn(t("space_out", human(needed)))
        ready = packages.ready_packages(folder)
        if ready:
            ui.line(t("space_upload", len(ready), folder))
        return ui.ask(t("space_ask")).lower() not in ("f", "s")

    ui.step(t("packing"))
    ui.line(t("finishing"))
    packages.pack_catalog(folder, password, 0, report)  # a safety net if the PC is switched off
    result = packages.pack_entries(
        entries, folder, password, wait_for_space,
        lambda i, done, total: progress.update(t("packing_part", i, human(done), human(total)), done / total),
        limit=limit and int(limit * 0.99),  # the rest is for the catalogue
        max_file=packages.FAT32_FILE if fat32 else None, strong=strong, size=size, page=page)
    progress.clear()
    if result.interrupted:
        ui.warn(t("interrupted_pack"))
    if result.left_out:
        ui.warn(t("left_out", result.left_out))
    packages.pack_catalog(folder, password, result.packages, report)

    sizes = {number: os.path.getsize(path) for number, path in packages.find_packages(folder).items()}
    ui.good(t("done_pack", len(sizes), human(sum(sizes.values())), folder))
    print("\n    PASSWORD  " + ui.paint(ui.INVERSE, " %s " % password))
    ui.line(t("send_password"))
    if ui.ask(t("ask_verify")).lower() != "n":
        ui.step(t("verifying"))
        progress = ui.Progress()
        damaged = packages.verify_packages(folder, password, lambda i: progress.update(
            "%s %02d" % (t("package"), i), i / len(sizes)))
        progress.clear()
        if damaged:
            ui.warn(t("verify_failed", packages.numbers_text(damaged)))
        else:
            ui.good(t("verified"))
    print()
    ui.line(t("send_how"))
    transfers = packages.split_transfers(sizes)
    for number, group in enumerate(transfers, 1):
        if len(transfers) > 1:
            ui.line(t("transfer", number, packages.numbers_text(group)))
    if ui.ask(t("open_site")).lower() != "n":
        show(folder)
        show(UPLOAD_SITE % language())


# ------------------------------------------------------------------ open packages, photo report

def _first_folder(test):
    """The program's own folder or Downloads, whichever passes the test."""
    here = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else sys.argv[0]))
    downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    return next((folder for folder in (here, downloads) if test(folder)), downloads)


def open_received():
    default = _first_folder(packages.find_packages)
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
    delete = ui.ask(t("ask_delete_each")).lower() in ("s", "y")
    ui.step(t("opening"))
    progress, opened, before, damaged, missing, waiting = ui.Progress(), [], [], [], [], []
    for index, (number, path) in enumerate(sorted(found.items())):
        progress.update("%s %02d" % (t("package"), number), index / len(found))
        if number and packages.is_open(target, number):
            before.append(number)
        else:
            try:
                manifest, absent, broken = packages.open_packages({number: path}, password, target)
            except packages.NoSpace:
                waiting = [n for n in sorted(found) if n >= number]
                break
            if broken:
                damaged.append(number)
                continue
            opened.append(number)
            if manifest:
                missing = [n for n in absent if n not in found and not packages.is_open(target, n)]
        if delete:
            os.remove(long(path))
    progress.clear()
    # Packages can arrive a few at a time: an earlier run may already have opened the catalogue.
    catalog = next((name for name in STRINGS["file_catalog"] if os.path.isfile(long(os.path.join(target, name)))), None)
    if catalog is None:
        ui.warn(t("no_catalog"))
    for key, numbers in (("already_open", before), ("missing", missing), ("broken", damaged), ("waiting", waiting)):
        if numbers:
            ui.warn(t(key, packages.numbers_text(numbers)))
    ui.good(t("done_open", target))
    ui.line(t("opened_note"))
    parts = [path for path in (packages.open_folder(target, number) for number in opened if number) if path]
    if len(parts) == 1:
        show(packages.page_of(parts[0]))
    else:
        show(os.path.join(target, catalog) if catalog else target)
    with_photos = [path for path in parts or [target] if photos.find_photos(path)]
    if with_photos and ui.ask(t("ask_photos_now")).lower() != "n":
        for path in with_photos:
            photo_report(path, len(with_photos) == 1)


def photo_report(folder=None, open_page=True):
    default = _first_folder(lambda f: os.path.isdir(os.path.join(f, FOLDER)))
    while True:
        folder = os.path.abspath(folder or ui.ask(t("ask_photo_folder"), os.path.join(default, FOLDER)))
        found = photos.find_photos(folder)
        if found:
            break
        ui.warn(t("no_photos"))
        folder = None
    ui.good(t("photos_found", len(found)))
    if not photos.can_read_text():
        ui.warn(t("no_ocr"))
    ui.step(t("photo_step"))
    progress = ui.Progress()
    rows = photos.analyse(folder, found, lambda n: progress.update(t("photo_progress", n, len(found)), n / len(found)))
    progress.clear()
    if len(rows) < len(found):
        ui.warn(t("photo_stopped", len(rows), len(found)))
    unread = sum(row["unread"] for row in rows)
    if unread:
        ui.warn(t("photo_unread", unread))
    page = photos.write_page(folder, rows)
    ui.good(t("photo_done", len(rows), sum(bool(r["place"]) for r in rows), sum(bool(r["text"]) for r in rows)))
    ui.good(page)
    if open_page:
        show(page)


# ------------------------------------------------------------------ start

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
        choice = 1 if restarted else ui.menu(t("menu"), [t("menu_recover"), t("menu_open"), t("menu_photos")])
        if choice == 1 and not restarted and not ctypes.windll.shell32.IsUserAnAdmin():
            if run_as_administrator():
                return
            ui.warn(t("not_elevated"))
        ui.keep_awake()
        (recover, open_received, photo_report)[choice - 1]()
    except Stop as e:
        print()
        ui.warn(str(e))
    except (KeyboardInterrupt, EOFError):
        print("\n" + t("closed"))
    except Exception:
        traceback.print_exc()
        ui.warn(t("crash"))
    finally:
        ui.keep_awake(False)
    if sys.stdin.isatty():
        input("\n" + t("press_enter"))

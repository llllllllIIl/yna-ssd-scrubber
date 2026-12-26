"""Copy recovered files, or pack them into AES-256 zips that can be sent and reopened."""
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import tempfile
import time
import zlib

import pyzipper

from .i18n import STRINGS, t
from .paths import below, log_error, long, open_read, write_text
from .scanner import COPIED, FAILED, folder_files

RESERVE = 2 * 1024**3        # space always left free on the destination
PACKAGE_SIZES = [500 * 10**6, 5 * 10**9, 20 * 10**9]  # approximate; a larger file gets a package of its own
TRANSFER_LIMIT = 49 * 10**9  # SwissTransfer takes 50 GB at a time for free: stay just below
IN_MEMORY = 64 * 1024**2     # files up to this size are read whole before packing
ALREADY_COMPRESSED = {"photos", "videos", "audio", "archives"}
FAT32_FILE = 4 * 1024**3 - 64 * 1024**2  # largest single file that still fits in a zip on FAT32
# What goes in first when there is a size limit.
IMPORTANCE = ["documents", "sensitive", "photos", "projects", "mail", "app_data", "audio", "other",
              "archives", "videos"]
PACKAGE_NAME = re.compile(r"(?:Package|Pacchetto) (\d+)\b.*\.zip$", re.I)
PACKAGE_FOLDER = re.compile(r"(?:Package|Pacchetto) \d+$", re.I)
MANIFEST = "manifest.json"
PARTIAL = ".partial"


class WrongPassword(Exception):
    pass


class Damaged(Exception):
    pass


class NoSpace(Exception):
    pass


class TargetLost(Exception):
    """The destination went away, for example because the USB stick was unplugged."""


def _transfer(source, target, on_bytes):
    while block := source.read(4 * 1024**2):
        target.write(block)
        on_bytes(len(block))


def free_space(folder):
    return shutil.disk_usage(folder).free


def _files_of(entry):
    """(source, path inside the recovery folder, size) of an entry, expanding folders."""
    if not entry.is_folder:
        return [(entry.src, entry.target, entry.size)]
    return [(path, os.path.join(entry.target, below(path, entry.src)), st.st_size)
            for path, st in folder_files(entry.src)]


# ------------------------------------------------------------------ plain copy

def copy_file(src, dst, on_bytes=lambda size: None):
    """Copy one file; an identical copy already there is kept, so a run can resume."""
    dst = long(dst)
    try:
        with open_read(src) as f:
            st = os.fstat(f.fileno())
            if os.path.isfile(dst):
                old = os.stat(dst)
                if old.st_size == st.st_size and abs(old.st_mtime - st.st_mtime) <= 2:
                    return
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst + PARTIAL, "wb") as g:
                _transfer(f, g, on_bytes)
        if os.path.getsize(dst + PARTIAL) != st.st_size:
            raise OSError("incomplete copy")
        os.utime(dst + PARTIAL, (st.st_atime, st.st_mtime))
        os.replace(dst + PARTIAL, dst)
    except BaseException:
        try:
            os.remove(dst + PARTIAL)
        except OSError:
            pass
        raise


def copy_entries(entries, target, on_progress=lambda done, total: None):
    """Copy everything; return False when it stopped because the destination is full."""
    total, done, inside = sum(e.size for e in entries) or 1, 0, 0

    def moved(size):
        nonlocal inside
        inside += size
        on_progress(min(done + inside, total), total)

    for entry in entries:
        inside = 0
        moved(0)
        failed = False
        for src, rel, size in _files_of(entry):
            dst = os.path.join(target, rel)
            if free_space(target) < size + RESERVE and not os.path.exists(long(dst)):
                return False
            try:
                copy_file(src, dst, moved)
            except OSError as e:
                if not os.path.isdir(target):
                    raise TargetLost(target) from e
                log_error(src, e)
                failed = True
        entry.status = FAILED if failed else COPIED
        done += entry.size
    return True


# ------------------------------------------------------------------ packing

def package_name(number):
    return "%s %02d" % (t("package"), number)


def new_password():
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"  # no characters that look alike
    return "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(4))


def create_zip(path, password):
    archive = pyzipper.AESZipFile(long(path), "w", encryption=pyzipper.WZ_AES)
    archive.setpassword(password.encode())
    return archive


def add_file(archive, src, name, compress, strong=False, on_bytes=lambda size: None):
    with open_read(src) as f:
        st = os.fstat(f.fileno())
        date = min(max(time.localtime(max(0, st.st_mtime))[:6], (1980, 1, 1, 0, 0, 0)), (2107, 12, 31, 0, 0, 0))
        info = archive.zipinfo_cls(name.replace("\\", "/"), date_time=tuple(date))
        info.compress_type = (pyzipper.ZIP_BZIP2 if strong else pyzipper.ZIP_DEFLATED) if compress \
            else pyzipper.ZIP_STORED
        info.file_size = st.st_size
        if st.st_size <= IN_MEMORY:
            data = f.read()  # read first: a failure leaves no half file in the archive
            archive.writestr(info, data)
        else:
            with archive.open(info, "w", force_zip64=st.st_size > 2**31 - 1) as g:
                _transfer(f, g, on_bytes)


def ready_packages(folder):
    return [name for name in os.listdir(long(folder)) if name.endswith(".zip")]


def find_duplicates(entries):
    """Point every exact copy to the first entry with the same content."""
    by_size = {}
    for entry in entries:
        if not entry.is_folder and entry.size:
            by_size.setdefault(entry.size, []).append(entry)
    for group in by_size.values():
        seen = {}
        for entry in group if len(group) > 1 else ():
            digest = hashlib.sha256()
            try:
                with open_read(entry.src) as f:
                    while block := f.read(1024**2):
                        digest.update(block)
            except OSError:
                continue  # packing will meet the same error and log it
            entry.same_as = seen.get(digest.digest())
            seen.setdefault(digest.digest(), entry)


class SoftStop:
    """The first Ctrl+C lets the current package be completed; the second one stops at once."""

    def __init__(self):
        self.asked, self.before = False, None

    def _pressed(self, *_):
        if self.asked:
            raise KeyboardInterrupt
        self.asked = True

    def __enter__(self):
        self.before = signal.signal(signal.SIGINT, self._pressed)
        return self

    def __exit__(self, *_):
        signal.signal(signal.SIGINT, self.before)

    def ask(self, question, *arguments):
        """While a question is on the screen Ctrl+C works as usual."""
        signal.signal(signal.SIGINT, self.before)
        try:
            return question(*arguments)
        finally:
            signal.signal(signal.SIGINT, self._pressed)


def split_transfers(sizes):
    """Group package numbers into uploads that fit the limit: {number: size} to lists of numbers."""
    groups, room = [], 0
    for number, size in sorted(sizes.items()):
        if not groups or size > room:
            groups.append([])
            room = TRANSFER_LIMIT
        groups[-1].append(number)
        room -= size
    return groups


class PackResult:
    def __init__(self):
        self.packages, self.left_out, self.interrupted = 0, 0, False


def pack_entries(entries, folder, password, wait_for_space, on_progress=lambda number, done, total: None,
                 limit=None, max_file=None, strong=False, size=PACKAGE_SIZES[0], page=None):
    """Write independent zips of about `size` bytes, each with one folder inside.

    page(number, entries) returns the (name, HTML) that describes a package; it is stored
    last, so its presence also shows that a package was opened completely.

    With a limit in bytes, exact copies are stored once and entries that do not fit are
    left out, in the order given. strong takes about four times longer on documents,
    for smaller zips.
    wait_for_space(bytes) is called when the disk is full; it returns False to stop.
    max_file is the largest file the destination accepts (FAT32), or None.
    """
    result = PackResult()
    total, done, sent, before, inside = sum(e.size for e in entries) or 1, 0, 0, 0, 0
    failed, packed, archive, path = set(), [], None, None
    if limit is not None:
        find_duplicates(entries)

    def moved(size):
        nonlocal inside
        inside += size
        on_progress(result.packages + 1, min(before + inside, total), total)

    def finish():
        nonlocal archive, sent
        here = list({id(entry): entry for entry in packed}.values())
        for entry in here:
            entry.status = COPIED
            entry.packages = [(entry.packages or [result.packages + 1])[0], result.packages + 1]
        if page:
            name, text = page(result.packages + 1, here)
            archive.writestr("%s/%s" % (package_name(result.packages + 1), name), text.encode("utf-8", "replace"),
                             pyzipper.ZIP_DEFLATED)
        archive.close()
        archive = None
        sent += os.path.getsize(long(path + PARTIAL))
        os.replace(long(path + PARTIAL), long(path))
        result.packages += 1
        packed.clear()

    stop = SoftStop()
    try:
        with stop:
            for entry in entries:
                if stop.asked:
                    result.interrupted = True
                    break
                before, inside = done, 0
                moved(0)
                done += entry.size
                if entry.same_as:
                    continue
                used = sent + (archive.fp.tell() if archive else 0)
                if limit is not None and used + entry.size > limit:
                    result.left_out += 1
                    continue
                for src, name, length in _files_of(entry):
                    if max_file is not None and length > max_file:
                        log_error(src, "FAT32: > 4 GB")
                        failed.add(id(entry))
                        continue
                    if archive and archive.fp.tell() + length > size:
                        finish()
                    if archive is None:
                        needed = max(length, min(size, total - done + entry.size)) + RESERVE
                        while free_space(folder) < needed:
                            if not stop.ask(wait_for_space, needed):
                                result.interrupted = True
                                return result
                        path = os.path.join(folder, package_name(result.packages + 1) + ".zip")
                        archive = create_zip(path + PARTIAL, password)
                    try:
                        add_file(archive, src, os.path.join(package_name(result.packages + 1), name),
                                 entry.category not in ALREADY_COMPRESSED, strong, moved)
                        packed.append(entry)
                    except OSError as e:
                        if not os.path.isdir(folder):
                            raise TargetLost(folder) from e
                        log_error(src, e)
                        failed.add(id(entry))
            if archive:
                finish()
            return result
    except KeyboardInterrupt:
        result.interrupted = True
        return result
    finally:
        if archive is not None:
            try:
                archive.close()
                os.remove(long(path + PARTIAL))
            except OSError:
                pass  # the destination is gone
        for entry in entries:
            if id(entry) in failed:
                entry.status = FAILED
        for entry in entries:
            if entry.same_as:
                entry.status, entry.packages = entry.same_as.status, entry.same_as.packages


def pack_catalog(folder, password, number, write_report):
    """Write package 00: first as a safety net, then again when every outcome is known."""
    path, tmp = os.path.join(folder, package_name(0) + ".zip"), tempfile.mkdtemp(prefix="yna_")
    try:
        write_report(tmp)
        write_text(os.path.join(tmp, MANIFEST), json.dumps(
            {"packages": number, "catalog": t("file_catalog")}))
        with create_zip(path + PARTIAL, password) as archive:
            for name in sorted(os.listdir(tmp)):
                add_file(archive, os.path.join(tmp, name), name, True)
        os.replace(long(path + PARTIAL), long(path))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def verify_packages(folder, password, on_progress=lambda number: None):
    """Read every package back; return the numbers of the damaged ones."""
    damaged = []
    for number, path in sorted(find_packages(folder).items()):
        on_progress(number)
        try:
            with pyzipper.AESZipFile(long(path)) as archive:
                archive.setpassword(password.encode())
                if archive.testzip() is not None:
                    damaged.append(number)
        except (pyzipper.BadZipFile, RuntimeError, OSError, zlib.error, EOFError, ValueError):
            damaged.append(number)
    return damaged


# ------------------------------------------------------------------ opening

def find_packages(folder):
    """Return {number: path} of the packages in a folder, in either language."""
    try:
        names = sorted(os.listdir(long(folder)))
    except OSError:
        return {}
    found = {}
    for name in names:
        match = PACKAGE_NAME.match(name)
        if match:
            found.setdefault(int(match.group(1)), os.path.join(folder, name))
    return found


def open_folder(target, number):
    """The folder of an opened package, in either language, or None."""
    return next((path for path in (os.path.join(target, "%s %02d" % (name, number)) for name in STRINGS["package"])
                 if os.path.isdir(long(path))), None)


def page_of(folder):
    return os.path.join(folder, os.path.basename(folder).upper() + ".html")


def is_open(target, number):
    """Whether a package was already opened to the end: its page is the last thing written."""
    folder = open_folder(target, number)
    return bool(folder) and os.path.isfile(long(page_of(folder)))


def numbers_text(numbers):
    """[1, 2, 3, 7] as "01-03, 07"."""
    groups = []
    for number in sorted(numbers):
        if groups and number == groups[-1][1] + 1:
            groups[-1][1] = number
        else:
            groups.append([number, number])
    return ", ".join("%02d" % a if a == b else "%02d-%02d" % (a, b) for a, b in groups)


def check_password(path, password):
    try:
        with pyzipper.AESZipFile(long(path)) as archive:
            archive.setpassword(password.encode())
            with archive.open(archive.infolist()[0]) as f:
                f.read(1)
    except RuntimeError as e:
        raise WrongPassword from e
    except (pyzipper.BadZipFile, IndexError) as e:
        raise Damaged(os.path.basename(path)) from e


def open_packages(packages, password, target, on_progress=lambda number: None):
    """Extract all packages. Returns (manifest or None, missing numbers, damaged numbers)."""
    target = os.path.abspath(target)
    os.makedirs(long(target), exist_ok=True)
    manifest, damaged = None, []
    for number, path in sorted(packages.items()):
        on_progress(number)
        try:
            with pyzipper.AESZipFile(long(path)) as archive:
                archive.setpassword(password.encode())
                if sum(i.file_size for i in archive.infolist()) + RESERVE // 4 > free_space(target):
                    raise NoSpace(target)
                for info in archive.infolist():
                    if info.filename == MANIFEST:
                        manifest = json.loads(archive.read(info))
                        continue
                    parts = info.filename.replace("\\", "/").split("/")
                    if any(part in ("", ".", "..") or ":" in part for part in parts):
                        continue  # never write outside the chosen folder
                    dst = os.path.join(target, *parts)
                    os.makedirs(os.path.dirname(long(dst)), exist_ok=True)
                    with archive.open(info) as f, open(long(dst), "wb") as g:
                        shutil.copyfileobj(f, g, 1024**2)
                    date = time.mktime(info.date_time + (0, 0, -1))
                    os.utime(long(dst), (date, date))
        except (pyzipper.BadZipFile, RuntimeError, OSError, zlib.error, EOFError, ValueError):
            damaged.append(number)
    expected = manifest["packages"] if manifest else 0
    return manifest, [n for n in range(1, expected + 1) if n not in packages], damaged

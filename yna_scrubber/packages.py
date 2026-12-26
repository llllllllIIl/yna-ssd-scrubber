"""Copy recovered files, or pack them into AES-256 zips that can be sent and reopened."""
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import time
import zlib

import pyzipper

from .i18n import t
from .paths import log_error, long, walk_files, write_text
from .scanner import COPIED, FAILED

RESERVE = 2 * 1024**3        # space always left free on the destination
PACKAGE_SIZE = 2 * 1024**3   # approximate size of each package
TRANSFER_LIMIT = 50 * 10**9  # free limit of a single SwissTransfer upload
IN_MEMORY = 64 * 1024**2     # files up to this size are read whole before packing
ALREADY_COMPRESSED = {"photos", "videos", "audio", "archives"}
FAT32_FILE = 4 * 1024**3 - 64 * 1024**2  # largest single file that still fits in a zip on FAT32
# What goes in first when there is a size limit.
IMPORTANCE = ["documents", "sensitive", "photos", "projects", "mail", "app_data", "audio", "other",
              "archives", "videos"]
PACKAGE_NAME = re.compile(r"(?:Package|Pacchetto) (\d+)\b.*\.zip$", re.I)
MANIFEST = "manifest.json"
PARTIAL = ".partial"


class WrongPassword(Exception):
    pass


class Damaged(Exception):
    pass


class NoSpace(Exception):
    pass


def free_space(folder):
    return shutil.disk_usage(folder).free


def _files_of(entry):
    """(source, path inside the recovery folder, size) of an entry, expanding folders."""
    if not entry.is_folder:
        return [(entry.src, entry.target, entry.size)]
    return [(path, os.path.join(entry.target, os.path.relpath(path, entry.src)), st.st_size)
            for path, st in walk_files(entry.src)]


# ------------------------------------------------------------------ plain copy

def copy_file(src, dst):
    """Copy one file; an identical copy already there is kept, so a run can resume."""
    src, dst = long(src), long(dst)
    st = os.stat(src)
    if os.path.isfile(dst):
        old = os.stat(dst)
        if old.st_size == st.st_size and abs(old.st_mtime - st.st_mtime) <= 2:
            return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        shutil.copyfile(src, dst + PARTIAL)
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
    total, done = sum(e.size for e in entries) or 1, 0
    for entry in entries:
        on_progress(done, total)
        failed = False
        for src, rel, size in _files_of(entry):
            dst = os.path.join(target, rel)
            if free_space(target) < size + RESERVE and not os.path.exists(long(dst)):
                return False
            try:
                copy_file(src, dst)
            except OSError as e:
                log_error(src, e)
                failed = True
        entry.status = FAILED if failed else COPIED
        done += entry.size
    return True


# ------------------------------------------------------------------ packing

def new_password():
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"  # no characters that look alike
    return "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(4))


def create_zip(path, password):
    archive = pyzipper.AESZipFile(long(path), "w", encryption=pyzipper.WZ_AES)
    archive.setpassword(password.encode())
    return archive


def add_file(archive, src, name, compress, strong=False):
    st = os.stat(long(src))
    date = min(max(time.localtime(st.st_mtime)[:6], (1980, 1, 1, 0, 0, 0)), (2107, 12, 31, 0, 0, 0))
    info = archive.zipinfo_cls(name.replace("\\", "/"), date_time=tuple(date))
    info.compress_type = (pyzipper.ZIP_LZMA if strong else pyzipper.ZIP_DEFLATED) if compress \
        else pyzipper.ZIP_STORED
    info.file_size = st.st_size
    with open(long(src), "rb") as f:
        if st.st_size <= IN_MEMORY:
            data = f.read()  # read first: a failure leaves no half file in the archive
            archive.writestr(info, data)
        else:
            with archive.open(info, "w", force_zip64=st.st_size > 2**31 - 1) as g:
                shutil.copyfileobj(f, g, 1024**2)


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
                with open(long(entry.src), "rb") as f:
                    while block := f.read(1024**2):
                        digest.update(block)
            except OSError:
                continue  # packing will meet the same error and log it
            entry.same_as = seen.get(digest.digest())
            seen.setdefault(digest.digest(), entry)


class PackResult:
    def __init__(self):
        self.packages, self.left_out, self.interrupted = 0, 0, False


def pack_entries(entries, folder, password, wait_for_space, on_progress=lambda number, done, total: None,
                 limit=None, max_file=None):
    """Write independent zips of about PACKAGE_SIZE, so a failed upload repeats only one.

    With a limit in bytes the zips use the strongest compression, exact copies are
    stored once, and entries that do not fit are left out in the order given.
    wait_for_space(bytes) is called when the disk is full; it returns False to stop.
    max_file is the largest file the destination accepts (FAT32), or None.
    """
    result = PackResult()
    total, done, sent = sum(e.size for e in entries) or 1, 0, 0
    failed, packed, archive, path = set(), [], None, None
    if limit is not None:
        find_duplicates(entries)

    def finish():
        nonlocal archive, sent
        archive.close()
        archive = None
        sent += os.path.getsize(long(path + PARTIAL))
        os.replace(long(path + PARTIAL), long(path))
        result.packages += 1
        for entry in packed:
            entry.status = COPIED
        packed.clear()

    try:
        for entry in entries:
            on_progress(result.packages + 1, done, total)
            done += entry.size
            if entry.same_as:
                continue
            used = sent + (archive.fp.tell() if archive else 0)
            if limit is not None and used + entry.size > limit:
                result.left_out += 1
                continue
            for src, name, size in _files_of(entry):
                if max_file is not None and size > max_file:
                    log_error(src, "FAT32: > 4 GB")
                    failed.add(id(entry))
                    continue
                if archive and archive.fp.tell() + size > PACKAGE_SIZE:
                    finish()
                if archive is None:
                    needed = max(size, min(PACKAGE_SIZE, total - done + entry.size)) + RESERVE
                    while free_space(folder) < needed:
                        if not wait_for_space(needed):
                            result.interrupted = True
                            return result
                    path = os.path.join(folder, "%s %02d.zip" % (t("package"), result.packages + 1))
                    archive = create_zip(path + PARTIAL, password)
                try:
                    add_file(archive, src, name, entry.category not in ALREADY_COMPRESSED, strong=limit is not None)
                    packed.append(entry)
                except OSError as e:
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
            archive.close()
            os.remove(long(path + PARTIAL))
        for entry in entries:
            if id(entry) in failed:
                entry.status = FAILED
        for entry in entries:
            if entry.same_as:
                entry.status = entry.same_as.status


def pack_catalog(folder, password, number, write_report):
    """Package 00 is written last, so its catalogue knows how every file ended up."""
    tmp = tempfile.mkdtemp(prefix="yna_")
    try:
        write_report(tmp)
        write_text(os.path.join(tmp, MANIFEST), json.dumps(
            {"packages": number, "catalog": t("file_catalog")}))
        with create_zip(os.path.join(folder, "%s 00.zip" % t("package")), password) as archive:
            for name in sorted(os.listdir(tmp)):
                add_file(archive, os.path.join(tmp, name), name, True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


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
    inside = os.path.join(target, "").lower()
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
                    dst = os.path.abspath(os.path.join(target, info.filename.replace("/", os.sep)))
                    if not dst.lower().startswith(inside):
                        continue  # never write outside the chosen folder
                    os.makedirs(os.path.dirname(long(dst)), exist_ok=True)
                    with archive.open(info) as f, open(long(dst), "wb") as g:
                        shutil.copyfileobj(f, g, 1024**2)
                    date = time.mktime(info.date_time + (0, 0, -1))
                    os.utime(long(dst), (date, date))
        except (pyzipper.BadZipFile, RuntimeError, OSError, zlib.error, EOFError, ValueError):
            damaged.append(number)
    expected = manifest["packages"] if manifest else 0
    return manifest, [n for n in range(1, expected + 1) if n not in packages], damaged

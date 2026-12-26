"""Reading a drive safely: odd paths, protected folders, and a log of what failed."""
import ctypes
import msvcrt
import os
import re
import stat
from ctypes import wintypes
from types import SimpleNamespace

JUNCTION_TAGS = {0xA0000003, 0xA000000C}  # mount point / junction, symbolic link
DIRECTORY, REPARSE_POINT = 0x10, 0x400

errors = []


def log_error(path, error):
    errors.append("%s  ->  %s" % (short(path), getattr(error, "strerror", None) or error))


def long(path):
    """Add the prefix that turns off Windows path rules.

    It allows paths over 260 characters and names Windows itself refuses, such as
    "notes." or "aux.txt", so an absolute path must not be normalised first.
    """
    if path.startswith("\\\\?\\"):
        return path
    if re.match(r"[A-Za-z]:[\\/]", path):
        return "\\\\?\\" + path.replace("/", "\\")
    path = os.path.abspath(path)
    return "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path


def short(path):
    path = str(path)
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    return path[4:] if path.startswith("\\\\?\\") else path


def below(path, base):
    """Like os.path.relpath, but keeps names ending in dots or spaces intact."""
    return path[len(base):].lstrip("\\")


# ------------------------------------------------------------ protected files
# Folders of the old user can deny access even to administrators. Backup programs
# may read them anyway with the "backup" privilege, which administrators can turn on.

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateFileW.restype = wintypes.HANDLE
_kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
_INVALID = wintypes.HANDLE(-1).value
_backup = False


def enable_backup_privilege():
    """Return True when protected files can be read (administrators only)."""
    global _backup
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel.GetCurrentProcess.restype = wintypes.HANDLE
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.AdjustTokenPrivileges.argtypes = [wintypes.HANDLE, wintypes.BOOL, wintypes.LPVOID, wintypes.DWORD,
                                             wintypes.LPVOID, wintypes.LPVOID]

    class Privilege(ctypes.Structure):
        _pack_ = 4
        _layout_ = "ms"
        _fields_ = [("count", wintypes.DWORD), ("luid", ctypes.c_int64), ("attributes", wintypes.DWORD)]

    token, luid = wintypes.HANDLE(), ctypes.c_int64()
    if not advapi.OpenProcessToken(_kernel.GetCurrentProcess(), 0x28, ctypes.byref(token)):
        return False
    try:
        if advapi.LookupPrivilegeValueW(None, "SeBackupPrivilege", ctypes.byref(luid)):
            wanted = Privilege(1, luid.value, 2)
            ctypes.set_last_error(0)
            done = advapi.AdjustTokenPrivileges(token, False, ctypes.byref(wanted), 0, None, None)
            _backup = bool(done) and ctypes.get_last_error() == 0
    finally:
        _kernel.CloseHandle(token)
    return _backup


def _open_backup(path, access):
    handle = _kernel.CreateFileW(long(path), access, 7, None, 3, 0x02000000, None)
    if handle == _INVALID:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def open_read(path):
    """Open a file for reading, also when only a backup program could."""
    try:
        return open(long(path), "rb")
    except PermissionError:
        if not _backup:
            raise
        handle = _open_backup(path, 0x80000000)
        return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb")


def _list_backup(folder):
    handle, buffer = _open_backup(folder, 1), ctypes.create_string_buffer(65536)
    try:
        while _kernel.GetFileInformationByHandleEx(handle, 14, buffer, len(buffer)):  # FileFullDirectoryInfo
            at = 0
            while True:
                def number(offset, size):
                    return int.from_bytes(buffer.raw[at + offset:at + offset + size], "little")
                following, attributes, name_size = number(0, 4), number(56, 4), number(60, 4)
                name = buffer.raw[at + 68:at + 68 + name_size].decode("utf-16-le", "surrogatepass")
                if name not in (".", ".."):
                    yield name, SimpleNamespace(
                        st_size=number(40, 8), st_mtime=max(0, number(24, 8) / 1e7 - 11644473600),
                        st_mode=stat.S_IFDIR if attributes & DIRECTORY else stat.S_IFREG,
                        st_file_attributes=attributes,
                        st_reparse_tag=number(64, 4) if attributes & REPARSE_POINT else 0)
                if not following:
                    break
                at += following
    finally:
        _kernel.CloseHandle(handle)


def _is_kind(path, directory):
    try:
        return stat.S_ISDIR(os.stat(long(path)).st_mode) == directory
    except PermissionError:
        if not _backup:
            return False
        name = os.path.basename(path).lower()
        try:
            return any(n.lower() == name and stat.S_ISDIR(st.st_mode) == directory
                       for n, st in _list_backup(os.path.dirname(path)))
        except OSError:
            return False
    except (OSError, ValueError):
        return False


def is_dir(path):
    return _is_kind(path, True)


def is_file(path):
    return _is_kind(path, False)


def list_dir(folder):
    """Yield (name, path, stat, is_directory) without ever following links.

    Junctions on an old Windows drive point to C:\\..., which is now the drive of
    the PC running this program. Following them would mix in somebody else's files.
    """
    items = []
    try:
        with os.scandir(long(folder)) as it:
            for item in it:
                try:
                    items.append((item.name, item.stat(follow_symlinks=False)))
                except OSError as e:
                    log_error(item.path, e)
    except OSError as e:
        try:
            if not (_backup and isinstance(e, PermissionError)):
                raise
            items = list(_list_backup(folder))
        except OSError as problem:
            log_error(folder, problem)  # keep whatever was listed before the failure
    for name, st in items:
        if getattr(st, "st_reparse_tag", 0) in JUNCTION_TAGS or stat.S_ISLNK(st.st_mode):
            continue
        yield name, os.path.join(folder, name), st, stat.S_ISDIR(st.st_mode)


def walk_files(folder):
    """Yield (path, stat) for every file below a folder."""
    stack = [folder]
    while stack:
        for _, path, st, is_directory in list_dir(stack.pop()):
            if is_directory:
                stack.append(path)
            else:
                yield path, st


def read_file(path, size=-1):
    """Return the bytes of a file, or None when it is missing or unreadable."""
    try:
        with open_read(path) as f:
            return f.read(size)
    except FileNotFoundError:
        return None
    except OSError as e:
        log_error(path, e)
        return None


def read_text(path):
    return (read_file(path) or b"").decode("utf-8", "replace")


def copy_plain(src, dst):
    """Copy content only; raises OSError."""
    with open_read(src) as f, open(long(dst), "wb") as g:
        while block := f.read(4 * 1024**2):
            g.write(block)


def write_text(path, text):
    with open(long(path), "w", encoding="utf-8", errors="replace") as f:
        f.write(text)


def human(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return ("%d %s" if unit == "B" else "%.1f %s") % (size, unit)
        size /= 1024
    return "%.1f TB" % size

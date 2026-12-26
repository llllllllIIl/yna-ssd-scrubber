"""Find the drives of this PC and group their partitions by physical disk."""
import ctypes
import os
import shutil
import struct
from ctypes import wintypes

from .scanner import user_folders

REMOVABLE, FIXED = 2, 3
DEVICE_NUMBER, QUERY_PROPERTY = 0x2D1080, 0x2D1400

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateFileW.restype = wintypes.HANDLE
_kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
_kernel.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
                                    wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def _physical_disk(letter):
    """(disk number, model) behind a drive letter; (None, "") when Windows will not say."""
    handle = _kernel.CreateFileW("\\\\.\\" + letter, 0, 3, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        return None, ""

    def ask(code, question=b""):
        answer, size = ctypes.create_string_buffer(1024), wintypes.DWORD()
        ok = _kernel.DeviceIoControl(handle, code, question or None, len(question), answer, len(answer),
                                     ctypes.byref(size), None)
        return answer.raw[:size.value] if ok else b""
    try:
        number, details = ask(DEVICE_NUMBER), ask(QUERY_PROPERTY, bytes(12))
    finally:
        _kernel.CloseHandle(handle)
    if len(number) < 12:
        return None, ""
    model = ""
    if len(details) >= 20:
        parts = [details[at:].split(b"\0")[0] for at in struct.unpack_from("<II", details, 12) if at]
        model = " ".join(b" ".join(parts).decode("ascii", "replace").split())
    return struct.unpack_from("<I", number, 4)[0], model


def partitions():
    """Every drive letter of a local or removable drive, with what is known about it."""
    _kernel.SetErrorMode(1)  # no "insert a disk" windows for empty card readers
    system, mask, found = os.environ.get("SystemDrive", "C:").upper(), _kernel.GetLogicalDrives(), []
    for i in range(26):
        letter = chr(65 + i) + ":"
        kind = _kernel.GetDriveTypeW(letter + "\\") if mask >> i & 1 else 0
        if kind not in (REMOVABLE, FIXED):
            continue
        name, fs = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
        ok = bool(_kernel.GetVolumeInformationW(letter + "\\", name, 261, None, None, None, fs, 261))
        try:
            usage = shutil.disk_usage(letter + "\\") if ok else None
        except OSError:
            ok, usage = False, None
        windows = ok and os.path.isdir(letter + r"\Windows\System32")
        number, model = _physical_disk(letter)
        found.append({
            "letter": letter, "ok": ok, "name": name.value, "fs": fs.value, "usage": usage,
            "removable": kind == REMOVABLE, "system": letter == system, "disk": number, "model": model,
            "users": [u for u, _ in user_folders(letter + "\\") if u.lower() != "public"] if windows else []})
    return found


def group_by_disk(found):
    """Lists of partitions on the same physical disk; unknown disks stay on their own."""
    groups = {}
    for part in found:
        groups.setdefault(part["letter"] if part["disk"] is None else part["disk"], []).append(part)
    return list(groups.values())


def old_disks(found):
    """The disks that could be the old one: every disk except the one running this Windows."""
    return [group for group in group_by_disk(found) if not any(part["system"] for part in group)]

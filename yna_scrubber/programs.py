"""List the programs of the old Windows by reading its registry offline."""
import ctypes
import os
import re
import shutil
import struct
import subprocess
import tempfile

from .i18n import t
from .paths import copy_plain, is_dir, is_file, list_dir, log_error, read_text

UNINSTALL = r"Microsoft\Windows\CurrentVersion\Uninstall"
STEAM = (r"Program Files (x86)\Steam\steamapps", r"Program Files\Steam\steamapps",
         r"SteamLibrary\steamapps", r"Steam\steamapps")


class OfflineHive:
    """Read a registry file with Microsoft's offreg.dll; no administrator rights needed."""

    def __init__(self, path):
        dll = self.dll = ctypes.WinDLL("offreg.dll")
        handle, text, dword = ctypes.c_void_p, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)
        dll.OROpenHive.argtypes = [text, ctypes.POINTER(handle)]
        dll.OROpenKey.argtypes = [handle, text, ctypes.POINTER(handle)]
        dll.OREnumKey.argtypes = [handle, ctypes.c_uint32, text, dword, handle, handle, handle]
        dll.ORGetValue.argtypes = [handle, text, text, dword, handle, dword]
        dll.ORCloseKey.argtypes = [handle]
        dll.ORCloseHive.argtypes = [handle]
        self.hive = handle()
        code = dll.OROpenHive(path, ctypes.byref(self.hive))
        if code:
            raise OSError(code, ctypes.FormatError(code))

    def _open(self, path):
        key = ctypes.c_void_p()
        return key if self.dll.OROpenKey(self.hive, path, ctypes.byref(key)) == 0 else None

    def subkeys(self, path):
        key, names = self._open(path), []
        while key:
            name, size = ctypes.create_unicode_buffer(512), ctypes.c_uint32(512)
            if self.dll.OREnumKey(key, len(names), name, ctypes.byref(size), None, None, None):
                self.dll.ORCloseKey(key)
                break
            names.append(name.value)
        return names

    def value(self, path, name):
        key = self._open(path)
        if not key:
            return None
        kind, size = ctypes.c_uint32(), ctypes.c_uint32(65536)
        buffer = ctypes.create_string_buffer(65536)
        code = self.dll.ORGetValue(key, None, name, ctypes.byref(kind), buffer, ctypes.byref(size))
        self.dll.ORCloseKey(key)
        if code:
            return None
        if kind.value in (1, 2):  # REG_SZ, REG_EXPAND_SZ
            return buffer.raw[:size.value].decode("utf-16-le", "replace").split("\0")[0]
        return struct.unpack("<I", buffer.raw[:4])[0] if kind.value == 4 else None

    def close(self):
        self.dll.ORCloseHive(self.hive)


class LoadedHive:
    """Fallback through reg.exe: needs administrator rights, but repairs unclean files."""

    def __init__(self, path):
        import winreg
        self.winreg, self.name = winreg, "YNA_SCRUBBER_%d" % os.getpid()
        if subprocess.run(["reg", "load", "HKLM\\" + self.name, path], capture_output=True).returncode:
            raise OSError("the registry file cannot be read")

    def _open(self, path):
        return self.winreg.OpenKey(self.winreg.HKEY_LOCAL_MACHINE, self.name + "\\" + path)

    def subkeys(self, path):
        try:
            with self._open(path) as key:
                return [self.winreg.EnumKey(key, i) for i in range(self.winreg.QueryInfoKey(key)[0])]
        except OSError:
            return []

    def value(self, path, name):
        try:
            with self._open(path) as key:
                return self.winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    def close(self):
        subprocess.run(["reg", "unload", "HKLM\\" + self.name], capture_output=True)


def with_hive(path, action):
    """Copy a registry file to a temporary folder and run action(hive) on the copy."""
    if not is_file(path):
        return
    tmp = tempfile.mkdtemp(prefix="yna_")
    try:
        copy = os.path.join(tmp, os.path.basename(path))
        for suffix in ("", ".LOG1", ".LOG2"):
            if is_file(path + suffix):
                copy_plain(path + suffix, copy + suffix)
        problem = None
        for kind in (OfflineHive, LoadedHive):
            try:
                hive = kind(copy)
            except (OSError, AttributeError) as e:
                problem = e
                continue
            try:
                action(hive)
            finally:
                hive.close()
            return
        log_error(path, problem)
    except OSError as e:
        log_error(path, e)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def list_programs(roots, users):
    installed, windows = {}, []

    def read_uninstall(hive, base, owner):
        for name in hive.subkeys(base):
            key = base + "\\" + name
            title = hive.value(key, "DisplayName")
            if not title or hive.value(key, "SystemComponent") == 1 or hive.value(key, "ParentKeyName"):
                continue
            version = str(hive.value(key, "DisplayVersion") or "")
            date = str(hive.value(key, "InstallDate") or "")
            date = "%s-%s-%s" % (date[:4], date[4:6], date[6:]) if re.fullmatch(r"\d{8}", date) else ""
            installed.setdefault((str(title).lower(), version), [
                str(title), version, str(hive.value(key, "Publisher") or ""), date, owner])

    def read_machine(hive):
        read_uninstall(hive, UNINSTALL, t("all_users"))
        read_uninstall(hive, "WOW6432Node\\" + UNINSTALL, t("all_users"))
        key = r"Microsoft\Windows NT\CurrentVersion"
        windows.extend(str(v) for v in (
            hive.value(key, "ProductName"),
            hive.value(key, "DisplayVersion") or hive.value(key, "ReleaseId")) if v)

    for root in roots:
        with_hive(os.path.join(root, r"Windows\System32\config\SOFTWARE"), read_machine)
    for user, home in users:
        with_hive(os.path.join(home, "NTUSER.DAT"),
                  lambda hive, owner=user: read_uninstall(hive, "Software\\" + UNINSTALL, owner))

    folders, games, store = [], [], []
    places = [os.path.join(root, name) for root in roots for name in ("Program Files", "Program Files (x86)")]
    places += [os.path.join(home, r"AppData\Local\Programs") for _, home in users]
    for place in filter(is_dir, places):
        folders += [[name, place] for name, _, _, is_directory in list_dir(place)
                    if is_directory]
    for place in filter(is_dir, (os.path.join(root, sub) for root in roots for sub in STEAM)):
        for name, path, _, _ in list_dir(place):
            game = re.search(r'"name"\s+"([^"]+)"', read_text(path)) if name.startswith("appmanifest_") else None
            if game:
                games.append(["Steam", game.group(1)])
    for user, home in users:
        packages = os.path.join(home, r"AppData\Local\Packages")
        if is_dir(packages):
            store += [[name.split("_")[0], user] for name, _, _, is_directory in list_dir(packages)
                      if is_directory
                      and not name.lower().startswith(("microsoft.", "windows.", "microsoftwindows."))]
    return {"windows": " ".join(windows),
            "installed": sorted(installed.values(), key=lambda r: r[0].lower()),
            "games": sorted(games, key=lambda r: r[1].lower()),
            "store": sorted(store, key=lambda r: r[0].lower()),
            "folders": sorted(folders, key=lambda r: r[0].lower())}

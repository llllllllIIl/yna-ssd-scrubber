"""Shared helpers: temporary folders, substituted drive letters, scripted answers."""
import contextlib
import ctypes
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from tests import fake_ssd
from yna_scrubber import cli, i18n, paths
from yna_scrubber import console


class DriveTest(unittest.TestCase):
    """Gives each test class its own fake drive and a scratch folder."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="yna_test_"))
        cls.addClassCleanup(subprocess.run, ["cmd", "/c", "rmdir", "/s", "/q", "\\\\?\\" + cls.tmp],
                            capture_output=True)
        cls.ssd = fake_ssd.build(os.path.join(cls.tmp, "ssd"))

    def setUp(self):
        paths.errors.clear()
        i18n.set_language("en")

    def folder(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path, exist_ok=True)
        return path


@contextlib.contextmanager
def drive_letter(folder, preferred):
    """Show a folder as a drive, the way a real old SSD would appear."""
    used = ctypes.windll.kernel32.GetLogicalDrives()
    letter = next(c for c in preferred if not used >> (ord(c) - 65) & 1) + ":"
    subprocess.run(["subst", letter, folder], check=True)
    try:
        yield letter
    finally:
        subprocess.run(["subst", letter, "/D"], check=True)


def run(action, answers, letters=None):
    """Run the program with scripted answers (text, or a function called when asked)."""
    queue, real, out = iter(answers), cli.drives.partitions, io.StringIO()

    def answer(prompt=""):
        reply = next(queue)
        return reply() if callable(reply) else reply

    def only_ours():
        return [d for d in real() if letters is None or d["system"] or d["letter"] in letters]
    with mock.patch("builtins.input", answer), mock.patch.object(cli.drives, "partitions", only_ours), \
            mock.patch.object(cli, "show"), mock.patch.object(console, "setup"), \
            mock.patch("sys.stdin", io.StringIO()), contextlib.redirect_stdout(out):
        action()
    return out.getvalue()


def hold_open(path):
    """Open a file so that nobody else can read it, like a damaged area of a disk."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                   ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    for _ in range(50):  # an antivirus may still be looking at a file just written
        handle = kernel.CreateFileW(path, 0x80000000, 0, None, 3, 0, None)
        if handle != ctypes.c_void_p(-1).value:
            return lambda: kernel.CloseHandle(ctypes.c_void_p(handle))
        time.sleep(0.1)
    raise ctypes.WinError(ctypes.get_last_error())


def fingerprints(folder):
    """{relative path: (content hash, date)} without following junctions."""
    result = {}
    for path, st in paths.walk_files(folder):
        with paths.open_read(path) as f:
            result[paths.below(path, folder)] = (hashlib.sha1(f.read()).hexdigest(), int(st.st_mtime) // 2)
    return result


def recovered(folder):
    """Fingerprints of the recovered files, without the 'files/<category>' prefix."""
    return {name.split(os.sep, 2)[2]: value for name, value in fingerprints(folder).items()
            if name.startswith("files" + os.sep)}


def page(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as f:
        text = f.read()
    return text, json.loads(re.search(r"^const D = (.*), T = D\.t;$", text, re.M).group(1))

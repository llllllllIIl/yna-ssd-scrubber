"""Shared helpers: temporary folders, substituted drive letters, scripted answers."""
import contextlib
import ctypes
import hashlib
import io
import json
import msvcrt
import os
import re
import subprocess
import tempfile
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


@contextlib.contextmanager
def bad_sector(path, at):
    """Make one byte of a file impossible to read, like a damaged area of a disk."""
    with open(path, "r+b") as f:
        f.seek(at)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            f.seek(at)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def fingerprints(folder):
    """{relative path: (content hash, date)} without following junctions."""
    result = {}
    for path, st in paths.walk_files(folder):
        with paths.open_read(path) as f:
            result[paths.below(path, folder)] = (hashlib.sha1(f.read()).hexdigest(), int(st.st_mtime) // 2)
    return result


def recovered(folder):
    """Fingerprints of the recovered files, without the '[package/]files/<category>' prefix."""
    found = {}
    for name, value in fingerprints(folder).items():
        match = re.match(r"(?:(?:Package|Pacchetto) \d+\\)?files\\[^\\]+\\(.+)", name)
        if match:
            assert match.group(1) not in found, "recovered twice: " + name
            found[match.group(1)] = value
    return found


def page(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as f:
        text = f.read()
    return text, json.loads(re.search(r"^const D = (.*), T = D\.t;$", text, re.M).group(1))

"""Attach a real virtual disk with two partitions, like an old SSD on somebody else's PC.

Needs administrator rights, so it only runs when YNA_DISK=1: that is what GitHub Actions does.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

from tests.support import fingerprints, page
from yna_scrubber import drives, paths


def set_permissions(folder, user):
    """Leave access to one user only, given as a security identifier."""
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "$ErrorActionPreference = 'Stop'; $a = New-Object Security.AccessControl.DirectorySecurity;"
                    "$a.SetSecurityDescriptorSddlForm('D:P(A;OICI;FA;;;%s)', 'Access');"
                    "[IO.Directory]::SetAccessControl('%s', $a)" % (user, folder)], check=True)


@unittest.skipUnless(os.environ.get("YNA_DISK"), "creates a virtual disk: set YNA_DISK=1 as administrator")
class RealDiskTest(unittest.TestCase):
    letters = "RS"

    def script(self, *lines):
        done = subprocess.run(["diskpart"], input="\n".join(lines) + "\nexit\n", capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yna_disk_")
        self.image = os.path.join(self.tmp, "old.vhdx")
        self.script('create vdisk file="%s" maximum=600 type=expandable' % self.image, "attach vdisk", "convert gpt",
                    "create partition primary size=250", "format fs=ntfs quick label=OLD", "assign letter=R",
                    "create partition primary", "format fs=ntfs quick label=DATA", "assign letter=S")
        self.addCleanup(self.script, 'select vdisk file="%s"' % self.image, "detach vdisk")

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def test_whole_disk_with_a_protected_profile(self):
        os.makedirs(r"R:\Windows\System32")
        private = r"R:\Users\olduser\Documents\private.txt"
        self.write(private, b"only for the old user")
        self.write(r"R:\Users\olduser\Pictures\cat.png", b"picture")
        self.write(r"S:\Backup\film.mp4", b"film" * 1000)
        # Permissions of a user this PC does not know: nobody else may open the profile.
        set_permissions(r"R:\Users\olduser", "S-1-5-21-1-2-3-1001")
        with self.assertRaises(PermissionError):
            os.listdir(r"R:\Users\olduser")

        disk = next(g for g in drives.old_disks(drives.partitions()) if any(p["letter"] == "R:" for p in g))
        self.assertEqual(sorted(p["letter"] for p in disk), ["R:", "S:"])
        self.assertNotIn(os.environ["SystemDrive"], [p["letter"] for g in drives.old_disks(drives.partitions()) for p in g])

        program = [os.path.abspath(os.environ["YNA_EXE"])] if os.environ.get("YNA_EXE") else [sys.executable, "run.py"]

        def execute(*answers):
            return subprocess.run([*program, "--recover", "--lang", "en"], input="\n".join(answers) + "\n", timeout=100,
                                  capture_output=True, encoding="utf-8", errors="replace").stdout
        menu = execute()
        number = re.search(r"\[(\d+)\](?:(?!\[\d+\]).)*?R:", menu, re.S).group(1)
        out = execute(number, "1", os.path.join(self.tmp, "out"), "")
        self.assertIn("olduser", out)
        saved = fingerprints(os.path.join(self.tmp, "out", "files"))
        names = {os.path.basename(name) for name in saved}
        self.assertEqual(names, {"private.txt", "cat.png", "film.mp4"}, out)
        _, data = page(os.path.join(self.tmp, "out"), "CATALOG.html")
        self.assertEqual({row[4] for row in data["files"]}, {"c"})
        self.assertTrue(paths.enable_backup_privilege())
        copied = next(name for name in saved if name.endswith("private.txt"))
        with open(os.path.join(self.tmp, "out", "files", copied), "rb") as f:
            self.assertEqual(f.read(), b"only for the old user")


if __name__ == "__main__":
    unittest.main()

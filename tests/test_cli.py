import glob
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

from tests.support import DriveTest, drive_letter, fingerprints, page, recovered, run
from yna_scrubber import cli, i18n, packages


def main_with(*arguments):
    def action():
        with mock.patch.object(sys, "argv", ["run.py", *arguments]):
            cli.main()
    return action


class GuidedTest(DriveTest):
    def test_send_and_open_in_both_languages(self):
        for language, sent, password_file, catalog in (
                ("it", "Da inviare", "PASSWORD di Da inviare.txt", "CATALOGO.html"),
                ("en", "To send", "PASSWORD for To send.txt", "CATALOG.html")):
            with self.subTest(language), drive_letter(self.ssd, "XYWV") as letter:
                target, opened = self.folder("send_" + language), self.folder("open_" + language)
                out = run(main_with("--recover", "--lang", language),
                          ["C", letter[0], "2", letter + r"\inside", target, "abc", "", "zero", "50", "n"], [letter])
                password = re.search(r"PASSWORD  +(\S+)", out).group(1)
                with open(os.path.join(target, password_file), encoding="utf-8") as f:
                    self.assertIn(password, f.read())
                number = str(i18n.LANGUAGES.index(language) + 1)
                run(main_with(), [number, "2", self.tmp, os.path.join(target, sent), "nope", password, opened])
                _, data = page(opened, catalog)
                self.assertEqual({row[4] for row in data["files"]}, {"c"})
                stored = [row for row in data["files"] if len(row) < 8]  # rows with a link are exact copies
                self.assertEqual(len(recovered(opened)), len(stored) + 1)  # one entry is a folder of two

    def test_copy_only_some_categories(self):
        before = fingerprints(self.ssd)
        with drive_letter(self.ssd, "UTSR") as letter:
            target = self.folder("some")
            out = run(main_with("--recover", "--lang", "en"), [letter[0], "1", target, "1,3"], [letter])
        self.assertIn("olduser", out)  # the drive list shows whose Windows it is
        self.assertEqual(set(os.listdir(os.path.join(target, "files"))), {"Photos", "Documents"})
        self.assertEqual(fingerprints(self.ssd), before)

    def test_no_drive_and_locked_drive(self):
        self.assertIn("Connect the old drive", run(main_with("--recover", "--lang", "en"), [], []))
        locked = {"letter": "Q:", "ok": False, "system": False, "users": [], "name": "", "usage": None,
                  "fs": "", "removable": False}

        def give_up():
            raise KeyboardInterrupt
        with mock.patch.object(cli, "drives", lambda: [locked]):
            real = cli.drives
            with mock.patch("tests.support.cli.drives", real):
                out = run(main_with("--recover", "--lang", "en"), ["Q", give_up], ["Q:"])
        self.assertIn("BitLocker recovery key", out)

    def test_too_big_asks_again(self):
        with drive_letter(self.ssd, "PONM") as letter, \
                mock.patch.object(packages, "free_space", lambda _: packages.RESERVE + 10):
            out = run(main_with("--recover", "--lang", "en"), [letter[0], "1", self.folder("big"), "", "n"], [letter])
        self.assertIn("larger drive", out)


@unittest.skipUnless(os.environ.get("YNA_EXE"), "set YNA_EXE to the path of the executable")
class ExecutableTest(DriveTest):
    def execute(self, answers, *arguments):
        done = subprocess.run([os.path.abspath(os.environ["YNA_EXE"]), *arguments], timeout=100,
                              input="\n".join(answers) + "\n", capture_output=True, encoding="utf-8", errors="replace")
        return done.stdout + done.stderr

    def test_whole_trip(self):
        before = fingerprints(self.ssd)
        with drive_letter(self.ssd, "KJIH") as letter:
            out = self.execute([letter[0], "2", self.folder("exe"), "", "70", "n"], "--recover", "--lang", "en")
            packed = os.path.join(self.tmp, "exe", "To send")
            self.assertEqual(sorted(os.listdir(packed)), ["Package 00.zip", "Package 01.zip"], out)
            password = re.search(r"PASSWORD  +(\S+)", out).group(1)
            out = self.execute(["2", "2", packed, password, self.folder("exe_open")])
        self.assertTrue(glob.glob(os.path.join(self.tmp, "exe_open", "CATALOG.html")), out)
        _, data = page(os.path.join(self.tmp, "exe_open"), "CATALOG.html")
        self.assertEqual({row[4] for row in data["files"]}, {"c"})
        stored = [row for row in data["files"] if len(row) < 8]
        self.assertEqual(len(recovered(os.path.join(self.tmp, "exe_open"))), len(stored) + 1)
        self.assertEqual(fingerprints(self.ssd), before)


if __name__ == "__main__":
    unittest.main()

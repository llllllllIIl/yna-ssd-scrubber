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
        for language, sent, password_file, catalog, photo_page, part in (
                ("it", "Da inviare", "PASSWORD di Da inviare.txt", "CATALOGO.html", "FOTO.html", "Pacchetto 01"),
                ("en", "To send", "PASSWORD for To send.txt", "CATALOG.html", "PHOTOS.html", "Package 01")):
            with self.subTest(language), drive_letter(self.ssd, "XYWV") as letter:
                target, opened = self.folder("send_" + language), self.folder("open_" + language)
                out = run(main_with("--recover", "--lang", language),
                          ["7", "1", "2", letter + r"\inside", target, "abc", "", "zero", "50", "", "", "n"], [letter])
                password = re.search(r"PASSWORD  +(\S+)", out).group(1)
                with open(os.path.join(target, password_file), encoding="utf-8") as f:
                    self.assertIn(password, f.read())
                number = str(i18n.LANGUAGES.index(language) + 1)
                run(main_with(), [number, "2", self.tmp, os.path.join(target, sent), "nope", password, opened, "s", ""])
                self.assertEqual(os.listdir(os.path.join(target, sent)), [])
                self.assertIn("granny.jpg", page(os.path.join(opened, part), photo_page)[0])
                _, data = page(opened, catalog)
                self.assertEqual({row[4] for row in data["files"]}, {"c"})
                stored = [row for row in data["files"] if not row[7]]  # rows with a link are exact copies
                self.assertEqual({tuple(row[8]) for row in data["files"]}, {(1, 1)})
                self.assertEqual(len(recovered(opened)), len(stored) + 1)  # one entry is a folder of two

    def test_copy_only_some_categories(self):
        before = fingerprints(self.ssd)
        with drive_letter(self.ssd, "UTSR") as letter:
            target = self.folder("some")
            out = run(main_with("--recover", "--lang", "en"), ["1", "1", target, "1,3"], [letter])
        self.assertIn("olduser", out)  # the drive list shows whose Windows it is
        self.assertEqual(set(os.listdir(os.path.join(target, "files"))), {"Photos", "Documents"})
        self.assertEqual(fingerprints(self.ssd), before)

    def test_no_drive_and_locked_drive(self):
        self.assertIn("Disk Management", run(main_with("--recover", "--lang", "en"), ["", "n"], []))
        locked = {"letter": "Q:", "ok": False, "system": False, "users": [], "name": "", "usage": None,
                  "fs": "", "removable": False, "disk": 7, "model": "Old SSD"}
        with mock.patch.object(cli.drives, "partitions", lambda: [locked]):
            out = run(main_with("--recover", "--lang", "en"), ["1", "", "s"], ["Q:"])
        self.assertIn("Old SSD", out)
        self.assertIn("BitLocker recovery key", out)
        self.assertIn("Nothing on this disk can be read", out)

    def test_download_a_few_packages_at_a_time(self):
        with drive_letter(self.ssd, "GFED") as letter, mock.patch.object(packages, "PACKAGE_SIZES", [3000, 5000, 9000]):
            sent, opened = self.folder("few"), self.folder("few_open")
            out = run(main_with("--recover", "--lang", "en"), ["1", "2", sent, "", "", "1", "n", "n"], [letter])
        password = re.search(r"PASSWORD  +(\S+)", out).group(1)
        sent = os.path.join(sent, "To send")
        waiting = self.folder("not_yet")
        for name in os.listdir(sent):
            if name != "Package 00.zip":
                os.rename(os.path.join(sent, name), os.path.join(waiting, name))
        out = run(main_with(), ["2", "2", sent, password, opened, "y"])  # only the catalogue: no photos to report on
        self.assertRegex(out, r"Packages not downloaded yet: 01-\d\d")
        _, data = page(opened, "CATALOG.html")
        wanted = next(row for row in data["files"] if row[1].endswith("granny.jpg"))
        name = "Package %02d.zip" % wanted[8][0]
        os.rename(os.path.join(waiting, name), os.path.join(sent, name))
        out = run(main_with(), ["2", "2", sent, password, opened, "y", "n"])
        self.assertNotIn("catalogue, is missing", out)
        self.assertTrue(os.path.isfile(os.path.join(opened, name[:-4], name[:-4].upper() + ".html")))
        self.assertTrue(any(n.endswith("granny.jpg") for n in recovered(opened)))
        self.assertEqual(os.listdir(sent), [])

        # Everything has arrived, but there is room for only two more packages.
        for name in os.listdir(waiting):
            os.rename(os.path.join(waiting, name), os.path.join(sent, name))
        left, room = len(os.listdir(sent)), iter([10**12] * 2)
        with mock.patch.object(packages, "free_space", lambda _: next(room, 0)):
            out = run(main_with(), ["2", "2", sent, password, opened, "y", "n"])
        self.assertRegex(out, r"Still to open: \d\d")
        self.assertEqual(len(os.listdir(sent)), left - 2)
        out = run(main_with(), ["2", "2", sent, password, opened, "", "n"])  # start again, keeping the zips
        self.assertEqual(len(os.listdir(sent)), left - 2)
        out = run(main_with(), ["2", "2", sent, password, opened, "y", "y"])
        self.assertIn("Already open: ", out)
        self.assertEqual(os.listdir(sent), [])
        stored = [row for row in page(opened, "CATALOG.html")[1]["files"] if not row[7]]
        self.assertEqual(len(recovered(opened)), len(stored) + 1)

    def test_photo_report_alone(self):
        folder, empty = os.path.join(self.ssd, r"Users\olduser\Pictures"), self.folder("no_photos")
        self.addCleanup(lambda: [os.remove(os.path.join(folder, n)) for n in ("PHOTOS.html", ".yna-photos.json")])
        out = run(main_with(), ["2", "3", empty, folder])
        self.assertIn("There are no photos", out)
        self.assertIn("with a place", out)
        _, data = page(folder, "PHOTOS.html")
        self.assertEqual([p["place"]["name"] for p in data["photos"] if p["place"]], ["Bologna"])

    def test_too_big_asks_again(self):
        with drive_letter(self.ssd, "PONM") as letter, \
                mock.patch.object(packages, "free_space", lambda _: packages.RESERVE + 10):
            out = run(main_with("--recover", "--lang", "en"), ["1", "1", self.folder("big"), "", "n"], [letter])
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
            # Real PCs have other disks: find ours in the numbered list.
            menu = self.execute([], "--recover", "--lang", "en")
            number = re.search(r"\[(\d+)\](?:(?!\[\d+\]).)*?" + letter, menu, re.S).group(1)
            out = self.execute([number, "2", self.folder("exe"), "", "70", "", "", "n"], "--recover", "--lang", "en")
            packed = os.path.join(self.tmp, "exe", "To send")
            self.assertEqual(sorted(os.listdir(packed)), ["Package 00.zip", "Package 01.zip"], out)
            self.assertIn("All packages are intact", out)
            password = re.search(r"PASSWORD  +(\S+)", out).group(1)
        opened = self.folder("exe_open")
        out = self.execute(["2", "2", packed, password, opened, "", ""])
        _, data = page(opened, "CATALOG.html")
        self.assertEqual({row[4] for row in data["files"]}, {"c"}, out)
        stored = [row for row in data["files"] if not row[7]]
        self.assertEqual(len(recovered(opened)), len(stored) + 1)
        self.assertEqual(fingerprints(self.ssd), before)
        _, data = page(os.path.join(opened, "Package 01"), "PHOTOS.html")
        trip = next(p for p in data["photos"] if p["file"].endswith("trip.jpg"))
        self.assertEqual((trip["place"]["name"], trip["date"]), ("Bologna", "2019-08-10 17:45"), out)
        if "text recognition is missing" not in out:
            self.assertIn("PIZZERIA", trip["text"])


if __name__ == "__main__":
    unittest.main()

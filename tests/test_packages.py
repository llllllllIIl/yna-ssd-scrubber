import collections
import os
import signal
import unittest
from unittest import mock

from tests.support import DriveTest, bad_sector, fingerprints, page, recovered
from yna_scrubber import packages
from yna_scrubber.paths import errors
from yna_scrubber.report import package_page
from yna_scrubber.scanner import COPIED, FAILED, Scanner

Usage = collections.namedtuple("Usage", "total used free")


def expected(scanner):
    """What must come out, from the original files."""
    original = {}
    for entry in scanner.entries:
        if entry.is_folder:
            original.update({os.path.join(entry.rel, k): v for k, v in fingerprints(entry.src).items()
                             if os.path.basename(k) not in ("key4.db", "logins.json")})
        else:
            name = os.path.basename(entry.src)
            original[entry.rel] = fingerprints(os.path.dirname(entry.src))[name]
    return original


def names_in(path):
    with packages.pyzipper.AESZipFile(path) as archive:
        return archive.namelist()


class PackageTest(DriveTest):
    def test_numbers(self):
        self.assertEqual(packages.numbers_text([7, 1, 2, 3, 120]), "01-03, 07, 120")
        self.assertEqual(packages.numbers_text([]), "")

    def pack(self, name, password="right", size=3000, wait=lambda needed: False):
        scanner, folder = Scanner(self.ssd).run(), self.folder(name)
        number = packages.pack_entries(
            scanner.entries, folder, password, wait, size=size,
            page=lambda n, entries: package_page(scanner, n, entries)).packages
        packages.pack_catalog(folder, password, number, lambda tmp: open(
            os.path.join(tmp, "CATALOG.html"), "w").close())
        return scanner, folder, number

    def test_round_trip(self):
        scanner, folder, number = self.pack("round")
        self.assertGreater(number, 5)
        self.assertEqual({e.status for e in scanner.entries}, {COPIED})
        for entry in scanner.entries:  # the catalogue must name the right package
            first, last = entry.packages
            where = [n for n, path in packages.find_packages(folder).items() if n and any(
                name.split("/", 1)[1].startswith(entry.target.replace("\\", "/")) for name in names_in(path))]
            self.assertEqual((min(where), max(where)), (first, last), entry.rel)
        found, target = packages.find_packages(folder), self.folder("round_open")
        manifest, missing, damaged = packages.open_packages(found, "right", target)
        self.assertEqual((manifest["packages"], missing, damaged), (number, [], []))
        self.assertEqual(recovered(target), expected(scanner))
        self.assertFalse([n for n in recovered(target) if "key4" in n or "logins" in n])

    def test_wrong_password(self):
        _, folder, _ = self.pack("wrong", size=10**9)
        with self.assertRaises(packages.WrongPassword):
            packages.check_password(packages.find_packages(folder)[0], "wrong")
        packages.check_password(packages.find_packages(folder)[0], "right")

    def test_one_package_at_a_time(self):
        scanner, folder, number = self.pack("single")
        target = self.folder("single_open")
        for n, path in packages.find_packages(folder).items():  # download, open, delete, next
            self.assertFalse(packages.is_open(target, n))
            packages.open_packages({n: path}, "right", target)
            os.remove(path)
            self.assertEqual(packages.is_open(target, n), n > 0)
        self.assertEqual(recovered(target), expected(scanner))

    def test_every_package_describes_itself(self):
        scanner, folder, number = self.pack("pages")
        target, seen = self.folder("pages_open"), []
        for n, path in packages.find_packages(folder).items():
            with packages.pyzipper.AESZipFile(path) as archive:
                self.assertTrue(all(i.flag_bits & 1 for i in archive.infolist()), "something is not encrypted")
            if not n:
                continue
            alone = os.path.join(target, str(n))  # opened with no other package around
            packages.open_packages({n: path}, "right", alone)
            part = packages.open_folder(alone, n)
            self.assertEqual(names_in(path)[-1], "Package %02d/PACKAGE %02d.html" % (n, n))
            _, data = page(part, os.path.basename(packages.page_of(part)))
            self.assertEqual(data["part"], n)
            for row in data["files"]:
                self.assertEqual(row[4], COPIED)
                inside = os.path.join(part, "files", data["categories"][row[0]], row[1])
                self.assertTrue(os.path.exists("\\\\?\\" + os.path.normpath(inside)), inside)
                seen.append(row[1])
        self.assertEqual(set(seen), {e.rel.replace("\\", "/") for e in scanner.entries})

    def test_stopping_keeps_the_current_package(self):
        scanner, folder = Scanner(self.ssd).run(), self.folder("stop")
        pressed = []

        def press(number, done, total):
            if number == 3 and not pressed:
                pressed.append(done)
                signal.raise_signal(signal.SIGINT)
        before = signal.getsignal(signal.SIGINT)
        result = packages.pack_entries(scanner.entries, folder, "right", lambda n: False, press, size=3000)
        self.assertTrue(result.interrupted)
        self.assertEqual(result.packages, 3)
        self.assertEqual(sorted(os.listdir(folder)), ["Package 01.zip", "Package 02.zip", "Package 03.zip"])
        self.assertEqual(packages.verify_packages(folder, "right"), [])
        self.assertEqual({e.status for e in scanner.entries}, {COPIED, "n"})
        self.assertIs(signal.getsignal(signal.SIGINT), before)

    def test_transfers_fit_the_limit(self):
        gb = 10**9
        self.assertEqual(packages.split_transfers({n: 20 * gb for n in range(1, 5)}), [[1, 2], [3, 4]])
        self.assertEqual(packages.split_transfers({0: gb, 1: 60 * gb, 2: gb}), [[0], [1], [2]])
        self.assertEqual(packages.split_transfers({0: 1, 1: 5 * gb}), [[0, 1]])

    def test_missing_and_damaged(self):
        _, folder, _ = self.pack("damaged")
        found = packages.find_packages(folder)
        os.remove(found.pop(2))
        with open(found[3], "r+b") as f:
            f.seek(os.path.getsize(found[3]) // 3)
            byte = f.read(1)
            f.seek(-1, 1)
            f.write(bytes([byte[0] ^ 255]))
        _, missing, damaged = packages.open_packages(found, "right", self.folder("damaged_open"))
        self.assertEqual((missing, damaged), ([2], [3]))

    def test_strongest_compression(self):
        scanner, folder = Scanner(self.ssd).run(), self.folder("strong")
        steps = []
        with mock.patch.object(packages, "IN_MEMORY", 100):  # also covers files read in blocks
            packages.pack_entries(scanner.entries, folder, "right", lambda n: False,
                                  lambda number, done, total: steps.append((done, total)), strong=True)
        self.assertEqual(steps, sorted(steps))
        self.assertLessEqual(max(done for done, _ in steps), steps[0][1])
        target = self.folder("strong_open")
        packages.open_packages(packages.find_packages(folder), "right", target)
        self.assertEqual(recovered(target), expected(scanner))

    def test_check_after_packing(self):
        _, folder, _ = self.pack("check")
        self.assertEqual(packages.verify_packages(folder, "right"), [])
        with open(packages.find_packages(folder)[2], "r+b") as f:
            f.truncate(500)
        self.assertEqual(packages.verify_packages(folder, "right"), [2])

    def test_stick_unplugged(self):
        folder = self.folder("stick")
        with mock.patch.object(packages, "add_file", side_effect=OSError), \
                mock.patch.object(packages.os.path, "isdir", return_value=False), \
                self.assertRaises(packages.TargetLost):
            packages.pack_entries(Scanner(self.ssd).run().entries, folder, "right", lambda n: False)

    def test_hostile_package_stays_inside(self):
        folder = self.folder("hostile")
        with packages.create_zip(os.path.join(folder, "Package 00.zip"), "right") as archive:
            archive.writestr("fine.txt", b"a")
            for name in ("../../escaped.txt", "..\\escaped.txt", "C:/escaped.txt", "a.txt:hidden"):
                archive.writestr(name, b"x")
        packages.open_packages(packages.find_packages(folder), "right", os.path.join(folder, "a", "b"))
        self.assertTrue(os.path.exists(os.path.join(folder, "a", "b", "fine.txt")))
        self.assertFalse(os.path.exists(os.path.join(folder, "escaped.txt")))

    def test_full_disk_waits_and_resumes(self):
        state = {"calls": 0, "freed": False}

        def usage(_):
            state["calls"] += 1
            full = state["calls"] > 4 and not state["freed"]
            return Usage(10**13, 0, 1000 if full else 10**12)

        def wait(needed):
            state["freed"] = True
            return True
        with mock.patch.object(packages.shutil, "disk_usage", usage):
            scanner, _, _ = self.pack("full", wait=wait)
        self.assertTrue(state["freed"])
        self.assertEqual({e.status for e in scanner.entries}, {COPIED})

    def test_limit_keeps_important_files_and_one_of_each_copy(self):
        documents = os.path.join(self.ssd, r"Users\olduser\Documents")
        with open(os.path.join(documents, "long.txt"), "w") as f:
            f.write("the same words again and again\n" * 40000)
        content = os.urandom(300000)
        copies = [os.path.join(self.ssd, r"Users\olduser\Videos", n) for n in ("clip.mp4", "clip copy.mp4", "other.mp4")]
        self.addCleanup(lambda: [os.remove(p) for p in copies + [os.path.join(documents, "long.txt")]])
        for path, data in zip(copies, (content, content, os.urandom(1100000))):
            with open(path, "wb") as f:
                f.write(data)
        scanner, folder = Scanner(self.ssd).run(), self.folder("limit")
        entries = sorted(scanner.entries, key=lambda e: packages.IMPORTANCE.index(e.category))
        limit = 1300000  # long.txt alone is 1.2 MB before compression
        result = packages.pack_entries(entries, folder, "right", lambda n: False, limit=limit)
        self.assertLessEqual(sum(os.path.getsize(p) for p in packages.find_packages(folder).values()), limit)
        status = {os.path.basename(e.rel): e.status for e in entries}
        self.assertEqual([status[n] for n in ("long.txt", "clip.mp4", "clip copy.mp4", "other.mp4")],
                         [COPIED, COPIED, COPIED, "n"])
        self.assertEqual(result.left_out, 1)
        target = self.folder("limit_open")
        packages.open_packages(packages.find_packages(folder), "right", target)
        names = [os.path.basename(n) for n in recovered(target)]
        self.assertEqual(sum(n in ("clip.mp4", "clip copy.mp4") for n in names), 1)
        self.assertIn("long.txt", names)

    def test_damaged_area_of_the_disk(self):
        song = os.path.join(self.ssd, r"Users\olduser\Music\song.mp3")
        for name, in_memory in (("small", packages.IN_MEMORY), ("large", 100)):
            with self.subTest(name), bad_sector(song, 300), mock.patch.object(packages, "IN_MEMORY", in_memory):
                errors.clear()
                scanner, folder, _ = self.pack("sector_" + name)
                self.assertEqual([e.rel[-8:] for e in scanner.entries if e.status == FAILED], ["song.mp3"])
                self.assertEqual(len(errors), 1)
                self.assertEqual(packages.verify_packages(folder, "right"), [])
                target = self.folder("sector_open_" + name)
                packages.open_packages(packages.find_packages(folder), "right", target)
            wanted = {n: v for n, v in expected(scanner).items() if not n.endswith("song.mp3")}
            self.assertEqual({n: v for n, v in recovered(target).items() if not n.endswith("song.mp3")}, wanted)
        with bad_sector(song, 300):
            errors.clear()
            scanner = Scanner(self.ssd).run()
            self.assertTrue(packages.copy_entries(scanner.entries, self.folder("sector_copy")))
            self.assertEqual([e.rel[-8:] for e in scanner.entries if e.status == FAILED], ["song.mp3"])

    def test_copy_and_resume(self):
        scanner, target = Scanner(self.ssd).run(), self.folder("copy")
        self.assertTrue(packages.copy_entries(scanner.entries, target))
        self.assertEqual(recovered(target), expected(scanner))
        kept = os.path.join(target, r"files\Photos\More photos\granny.jpg")
        lost = os.path.join(target, r"files\Videos\Users\olduser\Videos\sea.mp4")
        inode = os.stat(kept).st_ino
        os.remove(lost)
        packages.copy_entries(scanner.entries, target)
        self.assertTrue(os.path.exists(lost))
        self.assertEqual(os.stat(kept).st_ino, inode)

    def test_copy_stops_when_full(self):
        with mock.patch.object(packages.shutil, "disk_usage", lambda _: Usage(10**12, 0, 1000)):
            self.assertFalse(packages.copy_entries(Scanner(self.ssd).run().entries, self.folder("tiny")))


@unittest.skipUnless(os.environ.get("YNA_LARGE"), "writes 4.4 GB: set YNA_LARGE=1 to run it")
class LargeFileTest(DriveTest):
    def test_file_over_4_gb(self):
        source, size = os.path.join(self.tmp, "huge.mp4"), 4400 * 1024**2
        with open(source, "wb") as f:
            f.seek(size - 4)
            f.write(b"END!")
        archive_path = os.path.join(self.tmp, "huge.zip")
        with packages.create_zip(archive_path, "right") as archive:
            packages.add_file(archive, source, "huge.mp4", False)
        os.remove(source)
        with packages.pyzipper.AESZipFile(archive_path) as archive:
            archive.setpassword(b"right")
            total = 0
            with archive.open("huge.mp4") as f:
                while block := f.read(1024**2):
                    total, last = total + len(block), block
        self.assertEqual((total, last[-4:]), (size, b"END!"))


if __name__ == "__main__":
    unittest.main()

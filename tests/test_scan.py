import os
import unittest

from tests import fake_ssd
from tests.support import DriveTest, fingerprints, page
from yna_scrubber import i18n
from yna_scrubber.browsers import BrowserData, sticky_notes
from yna_scrubber.programs import list_programs
from yna_scrubber.report import write_report
from yna_scrubber.scanner import Scanner


class ScanTest(DriveTest):
    def scan(self, language="en"):
        i18n.set_language(language)
        before = fingerprints(self.ssd)
        scanner = Scanner(self.ssd).run()
        browsers = BrowserData().collect(scanner.users)
        notes, programs = sticky_notes(scanner.users), list_programs(scanner.roots, scanner.users)
        out = self.folder("report_" + language)
        write_report(out, scanner, browsers, notes, programs)
        self.assertEqual(fingerprints(self.ssd), before, "the source drive must not change")
        return scanner, browsers, notes, programs, out

    def test_files(self):
        scanner, *_ = self.scan()
        names = {e.rel for e in scanner.entries}
        count = {c: sum(e.category == c for e in scanner.entries) for c in {e.category for e in scanner.entries}}
        self.assertEqual(count, {"photos": fake_ssd.PHOTOS + 7, "videos": 1, "audio": 1, "documents": 4, "mail": 1,
                                 "projects": 1, "app_data": 2, "sensitive": 2, "other": 3})
        self.assertIn(r"Recycle Bin\Users\olduser\Desktop\thrown away.png", names)
        self.assertIn(r"Recycle Bin\Users\olduser\Old papers\inside\letter.pdf", names)
        self.assertIn(r"Windows.old\Users\older\Pictures\ancient.png", names)
        self.assertIn(r"Work\code\main.py", names)
        self.assertIn(r"Users\olduser\Documents\ends with a dot.\aux.txt", names)
        for left_out in ("DO_NOT_COPY", "rubbish", "wallpaper", "node_modules", ".lnk", ".pak", "intro.mp4", "Login Data"):
            self.assertFalse([n for n in names if left_out in n], left_out)
        self.assertEqual([i[0] for i in scanner.installers], [r"Users\olduser\Downloads\setup_vlc.exe"])

    def test_every_partition(self):
        second = self.folder("second")
        with open(os.path.join(second, "film.mp4"), "wb") as f:
            f.write(b"film")
        scanner = Scanner([self.ssd, second]).run()
        names = {os.path.basename(e.rel): e for e in scanner.entries}
        self.assertEqual(names["film.mp4"].src, os.path.join(second, "film.mp4"))
        self.assertEqual(len(names["film.mp4"].rel.split(os.sep)), 2)  # drive letter, then the file
        self.assertIn("granny.jpg", names)

    def test_browsers(self):
        _, browsers, notes, _, _ = self.scan()
        tabs = {(title, url) for _, title, url in browsers.tabs}
        self.assertEqual(tabs, {("One", "https://example.com/one"), ("Three", "https://example.com/three"),
                                ("a" * 50, "https://b.example")})
        self.assertEqual(len(browsers.bookmarks), 5)
        self.assertEqual([row[2] for row in browsers.history],
                         ["https://example.com/a", "https://example.com/b", "https://example.net/ff"])
        self.assertEqual({(site, name) for _, site, name, _ in browsers.accounts},
                         {("Chrome", "olduser@example.com"), ("https://forum.example.com/", "old_nick"),
                          ("https://shop.example.net", "")})
        self.assertEqual(notes, [["olduser", "buy milk"]])

    @unittest.skipUnless(fake_ssd.has_offreg(), "offreg.dll is needed to build the test registry")
    def test_programs(self):
        *_, programs, _ = self.scan()
        self.assertEqual([p[0] for p in programs["installed"]], ["Discord", "VLC media player"])
        self.assertEqual(programs["installed"][1][1:4], ["3.0.8", "VideoLAN", "2020-03-01"])
        self.assertEqual(programs["windows"], "Windows 10 Home 2009")
        self.assertEqual(programs["games"], [["Steam", "Portal"]])
        self.assertEqual(programs["store"], [["SpotifyAB.SpotifyMusic", "olduser"]])

    def test_pages(self):
        for language, catalog, photos in (("en", "CATALOG.html", "Photos"), ("it", "CATALOGO.html", "Foto")):
            *_, out = self.scan(language)
            text, data = page(out, catalog)
            self.assertEqual(data["categories"][0], photos)
            self.assertIn('<html lang="%s">' % language, text)
            self.assertNotIn("</script><img", text)
            self.assertNotIn("SECRET", text)
            self.assertNotIn("{{", text.split("const D")[0])


if __name__ == "__main__":
    unittest.main()

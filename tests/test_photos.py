import os
import shutil
import unittest
from unittest import mock

from tests import fake_ssd
from tests.support import DriveTest, page
from yna_scrubber import i18n, photos, places

SIGN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sign.jpg")


class PlaceTest(unittest.TestCase):
    def test_nearest(self):
        for latitude, longitude, name, country in (
                (44.4949, 11.3426, "Bologna", "IT"), (41.8902, 12.4922, "Rome", "IT"), (48.8584, 2.2945, None, "FR"),
                (-33.8568, 151.2153, "Sydney", "AU"), (-16.79, -179.99, None, "FJ"), (69.6492, 18.9553, "Tromsø", "NO")):
            found = places.nearest(latitude, longitude)
            self.assertEqual(found["country"], country, found)
            if name:
                self.assertEqual(found["name"], name)
        self.assertIsNone(places.nearest(35, -45))  # in the Atlantic

    def test_italian_names(self):
        rows, _ = places._load()
        known = {part for row in rows for part in (row[1], row[2])}
        self.assertEqual([name for name in places.ITALIAN if name not in known], [])
        regions = {row[1] for row in rows if row[0] == "IT"}
        self.assertEqual(len(regions - {""}), 20)
        english = {"Lombardy", "Tuscany", "Sicily", "Sardinia", "Piedmont", "Apulia", "The Marches"}
        self.assertLessEqual(english, regions & set(places.ITALIAN))

    def test_towns_in_text(self):
        self.assertEqual(places.mentioned("BENVENUTI A ROMA\nCento metri\nUscita Reggio Emilia"), ["Rome", "Reggio nell'Emilia"])
        self.assertEqual(places.mentioned("prezzo milano"), [])


class ReadingTest(unittest.TestCase):
    def test_camera_data(self):
        for order in "<>":
            for latitude, longitude in ((44.4949, 11.3426), (-33.8568, 151.2153), (40.7, -74.01)):
                block = fake_ssd.exif(latitude, longitude, "2019:08:10 17:45:00", order=order)
                for data in (fake_ssd.jpeg_with(block, b"\xff\xd8rest"), block, b"ftypheic....Exif\0\0" + block,
                             b"\x89PNG....eXIf" + block, b"RIFF....WEBPEXIF\x10\0\0\0" + block):
                    found = photos.read_exif(data)
                    self.assertAlmostEqual(found["lat"], latitude, 4)
                    self.assertAlmostEqual(found["lon"], longitude, 4)
                    self.assertEqual((found["date"], found["camera"]), ("2019-08-10 17:45", "Samsung SM-G960F"))

    def test_damaged_data_never_stops_the_report(self):
        block = fake_ssd.jpeg_with(fake_ssd.exif(44.4949, 11.3426, "2019:08:10 17:45:00"), b"\xff\xd8")
        for cut in range(len(block)):
            photos.read_exif(block[:cut])
        for at in range(12, len(block)):
            for value in (0, 255):
                photos.read_exif(block[:at] + bytes([value]) + block[at + 1:])
        self.assertNotIn("lat", photos.read_exif(fake_ssd.exif(0, 0, "0000:00:00 00:00:00")))

    def test_dates_in_names(self):
        for name, expected in (("IMG_20190810_174500.jpg", "2019-08-10 17:45"), ("IMG-20180102-WA0003.jpg", "2018-01-02"),
                               ("WhatsApp Image 2020-05-06 at 12.30.01.jpeg", "2020-05-06 12:30"),
                               ("Screenshot_2021-03-04-10-11-12.png", "2021-03-04 10:11"), ("20191399_1.jpg", None),
                               ("DSC01234.jpg", None), ("123420190810.jpg", None), ("photo 003.png", None)):
            self.assertEqual(photos.date_in_name(name), expected, name)

    def test_only_real_words(self):
        self.assertEqual(photos.clean_text("PIZZERIA\n,. ;:\nl I\n~a-b.c~\nDa Mario"), "PIZZERIA\nDa Mario")


class ReportTest(DriveTest):
    def make(self, name):
        folder = self.folder(name)
        shutil.copy(os.path.join(self.ssd, r"Users\olduser\Pictures\trip.jpg"), folder)
        shutil.copy(SIGN, os.path.join(folder, "IMG-20180102-WA0003.jpg"))
        with open(os.path.join(folder, "broken.jpg"), "wb") as f:
            f.write(b"\xff\xd8 not really a photo")
        return folder

    def test_page(self):
        folder = self.make("report")
        rows = photos.analyse(folder, photos.find_photos(folder))
        self.assertEqual(len(rows), 3)
        i18n.set_language("it")
        photos.write_page(folder, rows)
        text, data = page(folder, "FOTO.html")
        trip = next(p for p in data["photos"] if p["file"] == "trip.jpg")
        self.assertEqual(trip["place"], {"name": "Bologna", "region": "Emilia-Romagna", "country": "IT",
                                         "km": trip["place"]["km"]})
        self.assertLess(trip["place"]["km"], 3)
        self.assertTrue(100 < len(data["dots"]) < 25000, len(data["dots"]))
        self.assertNotIn("{{", text.split("const D")[0])

    @unittest.skipUnless(photos.can_read_text(), "this PC has no Windows text recognition")
    def test_text_on_signs(self):
        folder = self.make("signs")
        rows = {row["file"]: row for row in photos.analyse(folder, photos.find_photos(folder))}
        self.assertIn("PIZZERIA", rows["trip.jpg"]["text"])
        self.assertEqual((rows["broken.jpg"]["text"], rows["broken.jpg"]["unread"]), ("", 1))

    @unittest.skipUnless(photos.can_read_text(), "this PC has no Windows text recognition")
    def test_many_photos_together(self):
        folder = self.folder("many")
        for i in range(25):
            shutil.copy(SIGN, os.path.join(folder, "%02d.jpg" % i))
        rows = photos.analyse(folder, photos.find_photos(folder))
        self.assertEqual({row["text"] for row in rows}, {"PIZZERIA\nDA MARIO"})

    def test_interrupted_run_resumes(self):
        folder = self.make("resume")
        found = photos.find_photos(folder)

        def stop(number):
            raise KeyboardInterrupt
        with mock.patch.object(photos, "AT_ONCE", 1):
            self.assertEqual(len(photos.analyse(folder, found, stop)), 1)
        real, calls = photos._describe, []

        async def counted(*arguments):
            calls.append(arguments)
            return await real(*arguments)
        with mock.patch.object(photos, "_describe", counted):
            self.assertEqual(len(photos.analyse(folder, found)), 3)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()

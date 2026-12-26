"""Rebuild yna_scrubber/data/places.tsv.xz from GeoNames (https://www.geonames.org, CC BY 4.0).

Usage: python tools/make_places.py FOLDER
FOLDER holds cities1000.zip and admin1CodesASCII.txt from https://download.geonames.org/export/dump/
"""
import lzma
import os
import sys
import zipfile

folder = sys.argv[1]
target = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "yna_scrubber", "data", "places.tsv.xz")

with open(os.path.join(folder, "admin1CodesASCII.txt"), encoding="utf-8") as f:
    regions = {code: name for code, name, *_ in (line.rstrip("\n").split("\t") for line in f)}

rows = []
with zipfile.ZipFile(os.path.join(folder, "cities1000.zip")) as archive:
    for line in archive.read("cities1000.txt").decode("utf-8").splitlines():
        cell = line.split("\t")
        name, latitude, longitude, kind, country, region, people = (cell[i] for i in (1, 4, 5, 7, 8, 10, 14))
        if kind in ("PPLX", "PPLH", "PPLQ", "PPLW"):  # districts, abandoned and destroyed places
            continue
        rows.append((country, regions.get(country + "." + region, ""), name, round(float(latitude) * 1000),
                     round(float(longitude) * 1000), int(people or 0) // 1000))

rows.sort()
text = "".join("%s\t%s\t%s\t%d\t%d\t%d\n" % row for row in rows)
with lzma.open(target, "wb", preset=9 | lzma.PRESET_EXTREME) as f:
    f.write(text.encode("utf-8"))
print("%d places, %d bytes" % (len(rows), os.path.getsize(target)))

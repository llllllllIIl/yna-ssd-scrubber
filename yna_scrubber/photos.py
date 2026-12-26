"""Report on recovered photos: when, where, with which camera, and any text in them.

Everything happens on this PC. Text comes from the recognition built into Windows.
"""
import asyncio
import contextlib
import json
import os
import re
import struct
import time
from datetime import datetime

from . import places
from .i18n import STRINGS, t
from .packages import PACKAGE_FOLDER
from .paths import below, list_dir, log_error, long, read_file, walk_files, write_text
from .report import render_page
from .scanner import CATEGORY_OF

NOTEBOOK = ".yna-photos.json"  # what is already known, so an interrupted run can resume
VERSION = 1
AT_ONCE = 6                    # photos read together
LARGEST = 80 * 1024**2         # bigger files are listed without reading their text
LONG_SIDE = 3200               # pixels; larger photos are reduced before reading text

_TIFF = re.compile(rb"(?:Exif\0\0|eXIf|EXIF.{4}(?:Exif\0\0)?)(II\*\0|MM\0\*)", re.S)
_NAME_DATE = re.compile(r"(?<!\d)((?:19|20)\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)"
                        r"(?:(?:[-_ T]| at )([01]\d|2[0-3])[-_.]?([0-5]\d)[-_.]?([0-5]\d))?")


# ------------------------------------------------------------------ data written by the camera

def _directory(tiff, at, order):
    """One EXIF directory as {tag: value}; damaged entries are left out."""
    found = {}
    if not 0 < at <= len(tiff) - 2:
        return found
    for i in range(min(struct.unpack_from(order + "H", tiff, at)[0], 500)):
        entry = at + 2 + i * 12
        if entry + 12 > len(tiff):
            break
        tag, kind, count = struct.unpack_from(order + "HHI", tiff, entry)
        size = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}.get(kind, 0) * count
        if not 0 < size <= 1000:
            continue
        start = entry + 8 if size <= 4 else struct.unpack_from(order + "I", tiff, entry + 8)[0]
        raw = tiff[start:start + size]
        if len(raw) < size:
            continue
        if kind == 2:
            found[tag] = raw.split(b"\0")[0].decode("utf-8", "replace").strip()
        elif kind in (3, 4, 9):
            found[tag] = struct.unpack(order + {3: "H", 4: "I", 9: "i"}[kind] * count, raw)[0]
        elif kind in (5, 10):
            numbers = struct.unpack(order + ("I" if kind == 5 else "i") * (2 * count), raw)
            found[tag] = [a / b if b else None for a, b in zip(numbers[::2], numbers[1::2])]
    return found


def _degrees(values, sign):
    if not isinstance(values, list) or not values or None in values[:1]:
        return None
    parts = [v or 0 for v in values] + [0, 0]
    value = parts[0] + parts[1] / 60 + parts[2] / 3600
    return -value if sign in ("S", "W") else value


def read_exif(data):
    """{"date", "camera", "lat", "lon"} written in a photo, each only when valid."""
    if data[:4] in (b"II*\0", b"MM\0*"):
        tiff = data
    else:
        match = _TIFF.search(data)
        if not match:
            return {}
        tiff = data[match.start(1):]
    order, result = "<" if tiff[:1] == b"I" else ">", {}
    main = _directory(tiff, struct.unpack_from(order + "I", tiff, 4)[0] if len(tiff) >= 8 else 0, order)

    def sub(tag):
        return _directory(tiff, main[tag], order) if isinstance(main.get(tag), int) else {}
    details, gps = sub(0x8769), sub(0x8825)
    for stamp in (details.get(0x9003), details.get(0x9004), main.get(0x0132)):
        try:
            when = datetime.strptime(str(stamp)[:19], "%Y:%m:%d %H:%M:%S")
        except ValueError:
            continue
        if 1980 <= when.year <= datetime.now().year + 1:
            result["date"] = when.strftime("%Y-%m-%d %H:%M")
            break
    maker, model = (str(main.get(tag, "")).strip() for tag in (0x010F, 0x0110))
    camera = model if maker and model.lower().startswith(maker.split()[0].lower()) else (maker + " " + model).strip()
    if camera:
        result["camera"] = camera[:80]
    latitude, longitude = _degrees(gps.get(2), gps.get(1)), _degrees(gps.get(4), gps.get(3))
    if latitude is not None and longitude is not None and abs(latitude) <= 90 and abs(longitude) <= 180 \
            and (abs(latitude) > 0.001 or abs(longitude) > 0.001):  # 0, 0 means "no signal"
        result["lat"], result["lon"] = round(latitude, 6), round(longitude, 6)
    return result


def date_in_name(name):
    """Phones and WhatsApp write the date in the file name."""
    match = _NAME_DATE.search(name)
    if not match:
        return None
    numbers = [int(n) if n else 0 for n in match.groups()]
    try:
        when = datetime(*numbers)
    except ValueError:
        return None
    if not 1990 <= when.year <= datetime.now().year + 1:
        return None
    return when.strftime("%Y-%m-%d %H:%M" if match.group(4) else "%Y-%m-%d")


# ------------------------------------------------------------------ text recognition

_reader = None   # (engines, imaging, streams), or False when this PC has no text recognition


def can_read_text():
    """Prepare the text recognition of Windows; False when this PC does not have it."""
    global _reader
    if _reader is None:
        try:
            import winrt.windows.foundation  # noqa: F401  needed at run time by the two below
            import winrt.windows.foundation.collections  # noqa: F401
            import winrt.windows.globalization  # noqa: F401  (languages)
            from winrt.windows.graphics import imaging
            from winrt.windows.media.ocr import OcrEngine
            from winrt.windows.storage import streams

            def engine():
                found = OcrEngine.try_create_from_user_profile_languages()
                if found is None and len(OcrEngine.available_recognizer_languages):
                    found = OcrEngine.try_create_from_language(OcrEngine.available_recognizer_languages[0])
                return found
            # An engine refuses a second photo while it reads one, so each place in a group has its own.
            engines = [engine() for _ in range(AT_ONCE)]
            _reader = (engines, imaging, streams) if all(engines) else False
        except (ImportError, OSError, AttributeError, RuntimeError):
            _reader = False
    return bool(_reader)


@contextlib.contextmanager
def _quiet():
    """Windows' own JPEG reader prints complaints about damaged photos: keep them off the screen."""
    kept, nowhere = os.dup(2), os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 2)
    try:
        yield
    finally:
        os.dup2(kept, 2)
        os.close(kept)
        os.close(nowhere)


async def _recognise(data, number=0):
    engines, imaging, streams = _reader
    stream = streams.InMemoryRandomAccessStream()
    writer = streams.DataWriter(stream)
    writer.write_bytes(data)
    await writer.store_async()
    writer.detach_stream()
    stream.seek(0)
    decoder = await imaging.BitmapDecoder.create_async(stream)
    width, height = decoder.pixel_width, decoder.pixel_height
    if min(width, height) < 40:  # the engine refuses tiny pictures, and icons hold no signs
        return ""
    transform, scale = imaging.BitmapTransform(), min(1, LONG_SIDE / max(width, height))
    if scale < 1:
        transform.scaled_width, transform.scaled_height = round(width * scale), round(height * scale)
        transform.interpolation_mode = imaging.BitmapInterpolationMode.FANT
    bitmap = await decoder.get_software_bitmap_async(
        imaging.BitmapPixelFormat.BGRA8, imaging.BitmapAlphaMode.PREMULTIPLIED, transform,
        imaging.ExifOrientationMode.RESPECT_EXIF_ORIENTATION, imaging.ColorManagementMode.DO_NOT_COLOR_MANAGE)
    result = await engines[number].recognize_async(bitmap)
    return "\n".join(line.text for line in result.lines)


def clean_text(text):
    """Keep lines with real words; leaves and bricks often look like stray letters."""
    kept = []
    for line in text.splitlines():
        line = " ".join(line.split())
        solid = [c for c in line if not c.isspace()]
        if re.search(r"[^\W\d_]{3}", line) and sum(c.isalnum() for c in solid) >= 0.7 * len(solid):
            kept.append(line)
    return "\n".join(kept)[:3000]


# ------------------------------------------------------------------ the report

def find_photos(folder):
    """[(path, stat)] of the photos in a folder, or only its photo category after a recovery."""
    if not os.path.isdir(long(folder)):
        return []
    parts = [folder] + [path for name, path, _, is_folder in list_dir(folder) if is_folder and PACKAGE_FOLDER.match(name)]
    recovered = [path for path in (os.path.join(part, "files", name) for part in parts for name in STRINGS["cat_photos"])
                 if os.path.isdir(long(path))]
    return [(path, st) for place in recovered or [folder] for path, st in walk_files(place)
            if CATEGORY_OF.get(os.path.splitext(path)[1].lower()) == "photos"]


async def _describe(number, path, name, st):
    data = read_file(path, LARGEST)
    if data is None:
        data = b""
    row = {"file": name.replace("\\", "/"), "size": st.st_size, "date": None, "guess": 0, "camera": "",
           "lat": None, "lon": None, "place": None, "text": "", "towns": [], "unread": 0}
    row.update(read_exif(data))
    if row["date"] is None:
        row["date"] = date_in_name(os.path.basename(path))
    if row["date"] is None and st.st_mtime > 0:
        row["date"], row["guess"] = time.strftime("%Y-%m-%d", time.localtime(st.st_mtime)), 1
    if row["lat"] is not None:
        row["place"] = places.nearest(row["lat"], row["lon"])
    if _reader and data and st.st_size <= LARGEST:
        try:
            row["text"] = clean_text(await _recognise(data, number))
        except (OSError, RuntimeError, ValueError) as e:
            log_error(path, e)  # damaged, or a format this Windows cannot open: the rest still counts
            row["unread"] = 1
        row["towns"] = places.mentioned(row["text"]) if row["text"] else []
    return row


def analyse(folder, found, on_progress=lambda number: None):
    """Describe every photo; after Ctrl+C return those done so far."""
    notebook, reads_text = os.path.join(folder, NOTEBOOK), can_read_text()
    try:
        known = json.loads(read_file(notebook) or b"{}")
        known = known["photos"] if known.get("version") == VERSION and known.get("text") >= reads_text else {}
    except (ValueError, KeyError, TypeError, AttributeError):
        known = {}
    rows, notes, saved = [], {}, time.time()

    def save():
        try:
            write_text(notebook, json.dumps({"version": VERSION, "text": reads_text,
                                             "photos": dict(known, **notes)}, ensure_ascii=False))
        except OSError as e:
            log_error(notebook, e)

    async def together(group):
        return await asyncio.gather(*(_describe(number, *photo) for number, photo in enumerate(group)))

    try:
        waiting = []
        for number, (path, st) in enumerate(found, 1):
            name = below(path, folder)
            old = known.get(name)
            if old and old[:2] == [st.st_size, int(st.st_mtime)]:
                rows.append(old[2])
            else:
                waiting.append((path, name, st))
            if len(waiting) == AT_ONCE or (waiting and number == len(found)):
                with _quiet():
                    described = asyncio.run(together(waiting))
                for (_, done, stat), row in zip(waiting, described):
                    rows.append(row)
                    notes[done] = [stat.st_size, int(stat.st_mtime), row]
                waiting = []
                if time.time() - saved > 20:
                    save()
                    saved = time.time()
            on_progress(number)
    except KeyboardInterrupt:
        pass
    save()
    return rows


def write_page(folder, rows):
    rows = sorted(rows, key=lambda row: row["date"] or "", reverse=True)
    shown = []
    for row in rows:
        row = dict(row, towns=[places.in_language(town) for town in row["towns"]])
        if row["place"]:
            row["place"] = dict(row["place"], name=places.in_language(row["place"]["name"]),
                                region=places.in_language(row["place"]["region"]))
        shown.append(row)
    path = os.path.join(folder, t("file_photos"))
    pages = [t("file_catalog"), os.path.basename(folder).upper() + ".html"]  # the catalogue, or the page of a package
    write_text(path, render_page("photos.html", t("p_photos"), {
        "photos": shown, "back": next((page for page in pages if os.path.isfile(long(os.path.join(folder, page)))), ""),
        "dots": places.dots([(row["lat"], row["lon"]) for row in rows if row["lat"] is not None])}))
    return path

```
██╗   ██╗███╗   ██╗ █████╗    ███████╗███████╗██████╗
╚██╗ ██╔╝████╗  ██║██╔══██╗   ██╔════╝██╔════╝██╔══██╗
 ╚████╔╝ ██╔██╗ ██║███████║   ███████╗███████╗██║  ██║
  ╚██╔╝  ██║╚██╗██║██╔══██║   ╚════██║╚════██║██║  ██║
   ██║   ██║ ╚████║██║  ██║   ███████║███████║██████╔╝
   ╚═╝   ╚═╝  ╚═══╝╚═╝  ╚═╝   ╚══════╝╚══════╝╚═════╝
███████╗ ██████╗██████╗ ██╗   ██╗██████╗ ██████╗ ███████╗██████╗
██╔════╝██╔════╝██╔══██╗██║   ██║██╔══██╗██╔══██╗██╔════╝██╔══██╗
███████╗██║     ██████╔╝██║   ██║██████╔╝██████╔╝█████╗  ██████╔╝
╚════██║██║     ██╔══██╗██║   ██║██╔══██╗██╔══██╗██╔══╝  ██╔══██╗
███████║╚██████╗██║  ██║╚██████╔╝██████╔╝██████╔╝███████╗██║  ██║
╚══════╝ ╚═════╝╚═╝  ╚═╝ ╚═════╝ ╚═════╝ ╚═════╝ ╚══════╝╚═╝  ╚═╝
```

[Italiano](README.it.md)

YNA SSD Scrubber recovers the files of an old Windows drive and turns them into a
catalogue you can search in the browser, with a report of where and when the photos were
taken and what their signs say. It is a single `.exe` with nothing to install, for 64-bit
Windows 10 and 11, in English and Italian.

**It never erases anything.** Despite the name, the old drive is only read.

![The catalogue, with made-up data](docs/catalog.jpg)

![The photo report with its offline map, with made-up data](docs/photos.jpg)

## Use it

1. Download `YNA-SSD-Scrubber.exe` from the [latest release](../../releases/latest).
   The file is not signed, so Windows may show "Windows protected your PC": choose
   *More info*, then *Run anyway*. You can compare it with `SHA256.txt`, or build it yourself.
   If an antivirus blocks it, `YNA-SSD-Scrubber-folder.zip` holds the same program as a folder.
2. Connect the old drive. If Windows offers to format or initialise it, say **no**.
   If it is locked by BitLocker, open it in File Explorer with the recovery key,
   which is usually saved in the [Microsoft account](https://account.microsoft.com/devices/recoverykey)
   used on that PC. Without the key the data cannot be read.
3. Start the program, choose your language, then option 1.
4. Pick the old disk. The list shows its model and whose Windows is on it. All of its
   partitions are read together.
5. Choose how to take the files with you:
   - **as they are**, on a USB stick or external drive;
   - **compressed**, in AES-256 packages of about 500 MB, 5 GB or 20 GB with a generated password,
     to carry on a stick or upload yourself. You can set a maximum total, such as 50 GB: exact
     copies are stored once, and documents and photos go in first.

To open the packages, start the same program and choose option 2, or use 7-Zip.

**Short on space?** Each package opens on its own, into its own folder with its own page, so you can
download one, look at it, delete it and go on to the next. Start with package 00: its catalogue says
which package holds each file. Opening a package takes about twice its size. A single file larger
than the chosen size gets a package of its own.

Option 3 makes the photo report for any folder.
Nothing is ever uploaded by the program.

## What you get

| File | Content |
| --- | --- |
| `CATALOG.html` | Photos with previews, videos, documents, mail, projects, recycle bin, plus bookmarks, history, open tabs, account names and sticky notes |
| `PROGRAMS.html` | Installed programs, Steam games and Store apps of the old Windows |
| `bookmarks_to_import.html` | Bookmarks ready for Chrome, Edge or Firefox |
| `PHOTOS.html` | Date, camera, nearest town and recognised text of every photo, on an offline map |
| `files\` | The files, sorted by type |
| `log.txt` | What could not be read and what was left out |

## What it does not do

- It does not read, decrypt or copy the password stores and cookies of browsers and Thunderbird.
  It lists sites and user names, so you know which accounts to recover.
- It does not bring back files deleted from the recycle bin.
- It does not take everything from `AppData`: only browsers, sticky notes, Thunderbird, Outlook,
  iPhone backups and Minecraft worlds.
- File names inside the packages stay visible without the password; the contents do not.

- The photo report only knows the place of photos that carry coordinates. Town names read on
  signs are listed as mentions, not as locations.
- Text recognition uses the languages installed in Windows.

Use it only on drives that are yours, or with the owner's permission.

## How it works

| Module | Job |
| --- | --- |
| `drives.py`, `paths.py` | Groups partitions by physical disk; reads protected folders with the Windows backup privilege |
| `scanner.py` | Walks the drive and sorts files, without following junctions that lead back to the current PC |
| `browsers.py` | Reads Chromium and Firefox profiles from temporary copies, including SNSS and LZ4 session files |
| `programs.py` | Reads the old registry offline through `offreg.dll` |
| `packages.py` | Resumable copy, AES zips, size limit, duplicate detection, safe extraction |
| `photos.py`, `places.py` | EXIF, Windows text recognition and town lookup, all offline |
| `report.py`, `templates/` | Self-contained HTML pages |
| `console.py`, `cli.py`, `i18n.py` | Terminal look, guided menus, both languages |

## Build and test

Windows 10 or later, Python 3.10 or later:

```powershell
python -m pip install -r requirements.txt
python -m unittest discover
.\build.bat
```

The tests build a synthetic old drive, recover it and compare every file with the original.
Set `YNA_LARGE=1` to include a 4.4 GB file, or `YNA_DISK=1` as administrator to recover a real
virtual disk with two partitions. Pushing a `v*` tag builds, tests and publishes a release.

## Credits and license

Town names come from [GeoNames](https://www.geonames.org) under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); `tools/make_places.py` rebuilds the file.
The code is released under the [MIT license](LICENSE).

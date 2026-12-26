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
catalogue you can search in the browser. It is a single `.exe` with nothing to install,
in English and Italian.

**It never erases anything.** Despite the name, the old drive is only read.

![The catalogue, with made-up data](docs/catalog.jpg)

## Use it

1. Download `YNA-SSD-Scrubber.exe` from the [latest release](../../releases/latest).
   The file is not signed, so Windows may show "Windows protected your PC": choose
   *More info*, then *Run anyway*. You can compare it with `SHA256.txt`, or build it yourself.
2. Connect the old drive. If Windows offers to format or initialise it, say **no**.
   If it is locked by BitLocker, open it in File Explorer with the recovery key.
3. Start the program, choose your language, then option 1.
4. Pick the old drive. The list shows whose Windows is on each one.
5. Choose how to take the files with you:
   - **as they are**, on a USB stick or external drive;
   - **compressed**, in AES-256 packages of about 2 GB with a generated password, to carry on a
     stick or upload yourself. You can set a maximum size, such as 50 GB.

To open the packages, start the same program and choose option 2, or use 7-Zip.
Nothing is ever uploaded by the program.

## What you get

| File | Content |
| --- | --- |
| `CATALOG.html` | Photos with previews, videos, documents, mail, projects, recycle bin, plus bookmarks, history, open tabs, account names and sticky notes |
| `PROGRAMS.html` | Installed programs, Steam games and Store apps of the old Windows |
| `bookmarks_to_import.html` | Bookmarks ready for Chrome, Edge or Firefox |
| `files\` | The files, sorted by type |
| `log.txt` | What could not be read and what was left out |

## What it does not do

- It does not read, decrypt or copy saved passwords and cookies. It lists sites and user
  names, so you know which accounts to recover.
- It does not bring back files deleted from the recycle bin.
- It does not take everything from `AppData`: only browsers, sticky notes, Thunderbird, Outlook,
  iPhone backups and Minecraft worlds.
- File names inside the packages stay visible without the password; the contents do not.

Use it only on drives that are yours, or with the owner's permission.

## How it works

| Module | Job |
| --- | --- |
| `scanner.py` | Walks the drive and sorts files, without following junctions that lead back to the current PC |
| `browsers.py` | Reads Chromium and Firefox profiles from temporary copies, including SNSS and LZ4 session files |
| `programs.py` | Reads the old registry offline through `offreg.dll` |
| `packages.py` | Resumable copy, AES zips, size limit, duplicate detection, safe extraction |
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
Set `YNA_LARGE=1` to include a 4.4 GB file. Pushing a `v*` tag builds, tests and publishes a release.

## License

[MIT](LICENSE)

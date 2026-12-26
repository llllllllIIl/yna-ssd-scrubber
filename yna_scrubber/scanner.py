"""Find the personal files on a drive and sort them into categories."""
import os
import re

from .i18n import t
from .paths import below, is_dir, list_dir, log_error, open_read, walk_files

CATEGORIES = ["photos", "videos", "documents", "audio", "mail", "projects",
              "archives", "app_data", "sensitive", "other"]

_EXTENSIONS = {
    "photos": "jpg jpeg jpe jfif png gif bmp webp tif tiff heic heif avif svg raw cr2 cr3 nef arw "
              "dng orf rw2 raf srw pef",
    "videos": "mp4 mov avi mkv wmv flv webm m4v mpg mpeg 3gp 3g2 mts m2ts vob ogv divx",
    "audio": "mp3 wav flac m4a aac ogg opus wma aif aiff mid midi amr",
    "documents": "pdf doc docx docm dot dotx rtf odt xls xlsx xlsm xlsb ods csv ppt pptx pps ppsx "
                 "odp txt md epub mobi azw3 pages numbers key one xps vcf ics",
    "mail": "pst ost eml msg mbox dbx",
    "projects": "psd psb ai indd eps xcf kra clip prproj aep drp veg blend c4d max fbx obj stl 3mf "
                "skp dwg dxf step stp f3d als flp cpr logicx ptx aup aup3 sesx cdr afphoto "
                "afdesign sketch fig",
    "archives": "zip rar 7z tar gz bz2 xz iso img vhd vhdx bak",
    "sensitive": "kdbx kdb pem ppk p12 pfx ovpn",
}
CATEGORY_OF = {"." + e: c for c, names in _EXTENSIONS.items() for e in names.split()}
INSTALLERS = {".exe", ".msi", ".msix", ".appx", ".msixbundle", ".appxbundle"}
JUNK_EXTENSIONS = {".lnk", ".tmp", ".dll", ".sys", ".ini", ".db-wal", ".db-shm", ".crdownload",
                   ".part", ".url"}
JUNK_NAMES = {"desktop.ini", "thumbs.db", ".ds_store", "pagefile.sys", "hiberfil.sys",
              "swapfile.sys", "iconcache.db"}

# Where browsers and Thunderbird keep saved passwords, their keys and cookies: never copied.
SECRET_STORES = {"login data", "login data for account", "logins.json", "logins-backup.json", "key3.db", "key4.db",
                 "signons.sqlite", "cookies", "cookies.sqlite", "local state"}

# Folders in the root of a Windows drive that never hold personal files.
SYSTEM_FOLDERS = {
    "windows", "program files", "program files (x86)", "programdata", "perflogs", "recovery",
    "system volume information", "msocache", "$windows.~bt", "$windows.~ws", "$winreagent",
    "config.msi", "boot", "efi", "intel", "amd", "nvidia", "onedrivetemp", "$sysreset",
    "$getcurrent"}
USER_ROOTS = ("users", "documents and settings")  # the second one is Windows XP
# Game libraries: huge, and downloaded again from the same store.
GAME_FOLDERS = {"steamapps", "epic games", "riot games", "xboxgames", "windowsapps", "origin games", "ea games",
                "gog games", "battle.net"}
REBUILDABLE_FOLDERS = {"node_modules", "__pycache__", "site-packages", ".gradle", ".m2", ".nuget", ".npm",
                       ".cache", ".cargo", ".rustup", ".conda", "anaconda3", "miniconda3", ".vscode", ".android"}
SENSITIVE_FOLDERS = {".ssh", ".gnupg", ".aws"}
FAKE_USERS = {"default", "all users", "default user", "defaultapppool", "wdagutilityaccount"}

# App data inside a user profile, recovered as whole folders.
APP_FOLDERS = [
    r"AppData\Roaming\Thunderbird\Profiles",
    r"AppData\Roaming\Apple Computer\MobileSync\Backup",
    r"Apple\MobileSync\Backup",
    r"AppData\Roaming\.minecraft\saves",
    r"AppData\Roaming\.minecraft\screenshots",
    r"AppData\Roaming\Microsoft\Signatures",
]
# Photos and files received in WhatsApp for Windows.
WHATSAPP = r"AppData\Local\Packages\5319275A.WhatsAppDesktop_cv1g1gvanyjgm\LocalState\shared\transfers"

# OneDrive placeholders: listed on the drive, but the content is only in the cloud.
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000  # offline, recall on open, recall on data access

NEW, COPIED, CLOUD, FAILED = "n", "c", "o", "e"


class Entry:
    __slots__ = ("category", "rel", "src", "size", "mtime", "status", "is_folder", "same_as", "packages")

    def __init__(self, category, rel, src, size, mtime, status=NEW, is_folder=False):
        self.category, self.rel, self.src = category, rel, src
        self.size, self.mtime, self.status, self.is_folder = size, mtime, status, is_folder
        self.same_as = None  # the identical file that was kept instead of this one
        self.packages = None  # [first, last] package that holds it

    @property
    def target(self):
        """Where the file goes, relative to the recovery folder."""
        return os.path.join("files", t("cat_" + self.category), self.rel)


def folder_files(folder):
    """(path, stat) of the files recovered from an app folder."""
    return [(path, st) for path, st in walk_files(folder)
            if os.path.basename(path).lower() not in SECRET_STORES]


def user_folders(root):
    """List (name, path) of the real user profiles on a drive."""
    return [(name, path) for top, folder, _, is_folder in list_dir(root) if is_folder and top.lower() in USER_ROOTS
            for name, path, _, is_directory in list_dir(folder)
            if is_directory and name.lower() not in FAKE_USERS]


class Scanner:
    """Scans every partition of a disk; roots are their folders, such as ["E:\\\\", "F:\\\\"]."""

    def __init__(self, roots, on_progress=lambda count: None):
        self.roots = [os.path.abspath(root) for root in ([roots] if isinstance(roots, str) else roots)]
        self.root = self.roots[0]
        self.on_progress = on_progress
        self.entries, self.installers, self.skipped, self.users = [], [], [], []
        self.ignored = 0

    def run(self):
        for self.root in self.roots:
            self._scan_root(self.root)
        self.entries.sort(key=lambda e: -e.mtime)
        return self

    def _rel(self, path):
        return self._shown(below(path, self.root))

    def _shown(self, rel):
        """With several partitions, keep their files apart by drive letter."""
        return os.path.join(self.root[0], rel) if len(self.roots) > 1 else rel

    def _scan_root(self, base):
        for name, path, st, is_directory in list_dir(base):
            key = name.lower()
            if not is_directory:
                self._add(path, self._rel(path), st, personal=False)
            elif key in USER_ROOTS:
                for user, home in user_folders(base):
                    if os.path.dirname(home).lower() == path.lower():
                        self._scan_user(user, home)
            elif key == "$recycle.bin":
                self._scan_recycle_bin(path)
            elif key.startswith("windows.old"):
                self._scan_root(path)
            elif key in SYSTEM_FOLDERS or key in GAME_FOLDERS:
                self.skipped.append(self._rel(path))
            else:
                self._walk(path, personal=False)

    def _scan_user(self, name, home):
        self.users.append((name, home))
        skip = {os.path.join(home, name).lower() for name in ("AppData", "Application Data", "Local Settings")}
        for sub in APP_FOLDERS:
            folder = os.path.join(home, sub)
            if is_dir(folder):
                self._add_folder(folder)
                skip.add(folder.lower())
        outlook = os.path.join(home, r"AppData\Local\Microsoft\Outlook")
        if is_dir(outlook):
            for file_name, path, st, _ in list_dir(outlook):
                if file_name.lower().endswith((".pst", ".ost")):
                    self._add(path, self._rel(path), st, personal=True)
        if is_dir(os.path.join(home, WHATSAPP)):
            self._walk(os.path.join(home, WHATSAPP), personal=True)
        self._walk(home, personal=True, skip=skip)

    def _walk(self, folder, personal, skip=(), shown_as=None):
        """shown_as replaces the real path of the folder; used for deleted folders.

        Outside the user profiles, a folder with libraries is an installed program:
        from there only recognised file types are taken.
        """
        stack = [(folder, False, False)]
        while stack:
            here, sensitive, program = stack.pop()
            items = list(list_dir(here))
            program = program or not personal and any(name.lower().endswith(".dll") for name, *_ in items)
            for name, path, st, is_directory in items:
                if not is_directory:
                    rel = self._rel(path) if shown_as is None else \
                        os.path.join(shown_as, below(path, folder))
                    self._add(path, rel, st, not program, sensitive)
                elif path.lower() in skip:
                    continue
                elif name.lower() in REBUILDABLE_FOLDERS or not personal and name.lower() in GAME_FOLDERS:
                    self.skipped.append(self._rel(path))
                else:
                    stack.append((path, sensitive or name.lower() in SENSITIVE_FOLDERS, program))

    def _add(self, src, rel, st, personal, sensitive=False):
        name = os.path.basename(rel).lower()
        ext = os.path.splitext(name)[1]
        if name in JUNK_NAMES or name in SECRET_STORES or name.startswith(("ntuser.", "~$")) or ext in JUNK_EXTENSIONS:
            self.ignored += 1
            return
        if ext in INSTALLERS:
            if personal:
                self.installers.append([rel, st.st_size, int(st.st_mtime)])
            return
        category = CATEGORY_OF.get(ext)
        if ext == ".ts" and st.st_size > 5 * 1024**2:  # a video stream, not TypeScript
            category = "videos"
        if sensitive or name == "wallet.dat":
            category = "sensitive"
        if category is None:
            if not personal:
                self.ignored += 1
                return
            category = "other"
        cloud = getattr(st, "st_file_attributes", 0) & CLOUD_ONLY
        self.entries.append(Entry(category, rel, src, st.st_size, int(st.st_mtime),
                                  CLOUD if cloud else NEW))
        self.on_progress(len(self.entries))

    def _add_folder(self, folder):
        files = [st for _, st in folder_files(folder)]
        if files:
            self.entries.append(Entry("app_data", self._rel(folder), folder,
                                      sum(st.st_size for st in files),
                                      int(max(st.st_mtime for st in files)), is_folder=True))

    def _scan_recycle_bin(self, folder):
        """Pair each $I file (original name) with its $R file (the content)."""
        seen = set()
        for _, sid, _, is_directory in list_dir(folder):
            if not is_directory:
                continue
            items = {name.upper(): (name, path, st, folder) for name, path, st, folder in list_dir(sid)}
            for key, (name, path, _, _) in items.items():
                if not key.startswith("$I") or "$R" + key[2:] not in items:
                    continue
                _, content, st, content_is_folder = items["$R" + key[2:]]
                try:
                    with open_read(path) as f:
                        data = f.read(70000)
                    raw = data[28:] if data[0] == 2 else data[24:]
                except (OSError, IndexError) as e:
                    log_error(path, e)
                    continue
                original = raw.decode("utf-16-le", "replace").split("\0")[0]
                clean = re.sub(r'[<>:"|?*]', "_", re.sub(r"^[A-Za-z]:\\", "", original))
                parts = [p for p in clean.split("\\") if p not in ("", ".", "..")]
                if not parts:
                    continue
                rel = self._shown(os.path.join(t("recycle_bin"), *parts))
                if rel.lower() in seen:
                    base, ext = os.path.splitext(rel)
                    rel = "%s (%s)%s" % (base, os.path.splitext(name)[0][2:], ext)
                seen.add(rel.lower())
                if content_is_folder:
                    self._walk(content, personal=True, shown_as=rel)
                else:
                    self._add(content, rel, st, personal=True)

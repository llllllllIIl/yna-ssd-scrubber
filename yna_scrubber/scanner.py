"""Find the personal files on a drive and sort them into categories."""
import os
import re
import stat

from .i18n import t
from .paths import is_dir, list_dir, log_error, long, walk_files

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

# Folders in the root of a Windows drive that never hold personal files.
SYSTEM_FOLDERS = {
    "windows", "program files", "program files (x86)", "programdata", "perflogs", "recovery",
    "system volume information", "msocache", "$windows.~bt", "$windows.~ws", "$winreagent",
    "config.msi", "boot", "efi", "intel", "amd", "nvidia", "onedrivetemp", "$sysreset",
    "$getcurrent", "documents and settings"}
REBUILDABLE_FOLDERS = {"node_modules", "__pycache__", ".gradle", ".nuget", ".npm", ".cache"}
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

# OneDrive placeholders: listed on the drive, but the content is only in the cloud.
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000  # offline, recall on open, recall on data access

NEW, COPIED, CLOUD, FAILED = "n", "c", "o", "e"


class Entry:
    __slots__ = ("category", "rel", "src", "size", "mtime", "status", "is_folder", "same_as")

    def __init__(self, category, rel, src, size, mtime, status=NEW, is_folder=False):
        self.category, self.rel, self.src = category, rel, src
        self.size, self.mtime, self.status, self.is_folder = size, mtime, status, is_folder
        self.same_as = None  # the identical file that was kept instead of this one

    @property
    def target(self):
        """Where the file goes, relative to the recovery folder."""
        return os.path.join("files", t("cat_" + self.category), self.rel)


def user_folders(root):
    """List (name, path) of the real user profiles on a drive."""
    users = os.path.join(root, "Users")
    return [(name, path) for name, path, _, is_directory in list_dir(users)
            if is_directory and name.lower() not in FAKE_USERS] if is_dir(users) else []


class Scanner:
    def __init__(self, root, on_progress=lambda count: None):
        self.root = os.path.abspath(root)
        self.on_progress = on_progress
        self.entries, self.installers, self.skipped, self.users = [], [], [], []
        self.ignored = 0

    def run(self):
        self._scan_root(self.root)
        self.entries.sort(key=lambda e: -e.mtime)
        return self

    def _rel(self, path):
        return os.path.relpath(path, self.root)

    def _scan_root(self, base):
        for name, path, st, is_directory in list_dir(base):
            key = name.lower()
            if not is_directory:
                self._add(path, self._rel(path), st, personal=False)
            elif key == "users":
                for user, home in user_folders(base):
                    self._scan_user(user, home)
            elif key == "$recycle.bin":
                self._scan_recycle_bin(path)
            elif key.startswith("windows.old"):
                self._scan_root(path)
            elif key in SYSTEM_FOLDERS:
                self.skipped.append(self._rel(path))
            else:
                self._walk(path, personal=False)

    def _scan_user(self, name, home):
        self.users.append((name, home))
        skip = {os.path.join(home, "AppData").lower()}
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
        self._walk(home, personal=True, skip=skip)

    def _walk(self, folder, personal, skip=(), shown_as=None):
        """shown_as replaces the real path of the folder; used for deleted folders."""
        stack = [(folder, False)]
        while stack:
            here, sensitive = stack.pop()
            for name, path, st, is_directory in list_dir(here):
                if not is_directory:
                    rel = self._rel(path) if shown_as is None else \
                        os.path.join(shown_as, os.path.relpath(path, folder))
                    self._add(path, rel, st, personal, sensitive)
                elif path.lower() in skip:
                    continue
                elif name.lower() in REBUILDABLE_FOLDERS:
                    self.skipped.append(self._rel(path))
                else:
                    stack.append((path, sensitive or name.lower() in SENSITIVE_FOLDERS))

    def _add(self, src, rel, st, personal, sensitive=False):
        name = os.path.basename(rel).lower()
        ext = os.path.splitext(name)[1]
        if name in JUNK_NAMES or name.startswith(("ntuser.", "~$")) or ext in JUNK_EXTENSIONS:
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
        files = [st for _, st in walk_files(folder)]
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
            for name, path, _, _ in list_dir(sid):
                if not name.upper().startswith("$I"):
                    continue
                content = os.path.join(sid, "$R" + name[2:])
                try:
                    with open(long(path), "rb") as f:
                        data = f.read(70000)
                    raw = data[28:] if data[0] == 2 else data[24:]
                    st = os.lstat(long(content))
                except FileNotFoundError:
                    continue
                except (OSError, IndexError) as e:
                    log_error(path, e)
                    continue
                original = raw.decode("utf-16-le", "replace").split("\0")[0]
                clean = re.sub(r'[<>:"|?*]', "_", re.sub(r"^[A-Za-z]:\\", "", original))
                parts = [p for p in clean.split("\\") if p not in ("", ".", "..")]
                if not parts:
                    continue
                rel = os.path.join(t("recycle_bin"), *parts)
                if rel.lower() in seen:
                    base, ext = os.path.splitext(rel)
                    rel = "%s (%s)%s" % (base, os.path.splitext(name)[0][2:], ext)
                seen.add(rel.lower())
                if stat.S_ISDIR(st.st_mode):
                    self._walk(content, personal=True, shown_as=rel)
                else:
                    self._add(content, rel, st, personal=True)

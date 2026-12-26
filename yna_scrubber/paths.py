"""Windows path helpers and a shared log of everything that could not be read."""
import os
import stat

JUNCTION_TAGS = {0xA0000003, 0xA000000C}  # mount point / junction, symbolic link

errors = []


def log_error(path, error):
    errors.append("%s  ->  %s" % (short(path), getattr(error, "strerror", None) or error))


def long(path):
    """Add the prefix that lets Windows handle paths longer than 260 characters."""
    if path.startswith("\\\\?\\"):
        return path
    path = os.path.abspath(path)
    return "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path


def short(path):
    path = str(path)
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    return path[4:] if path.startswith("\\\\?\\") else path


def is_dir(path):
    return os.path.isdir(long(path))


def is_file(path):
    return os.path.isfile(long(path))


def list_dir(folder):
    """Yield (name, path, stat, is_directory) without ever following links.

    Junctions on an old Windows drive point to C:\\..., which is now the drive of
    the PC running this program. Following them would mix in somebody else's files.
    """
    try:
        with os.scandir(long(folder)) as it:
            items = list(it)
    except OSError as e:
        log_error(folder, e)
        return
    for item in items:
        try:
            st = item.stat(follow_symlinks=False)
        except OSError as e:
            log_error(item.path, e)
            continue
        if getattr(st, "st_reparse_tag", 0) in JUNCTION_TAGS or stat.S_ISLNK(st.st_mode):
            continue
        yield item.name, short(item.path), st, stat.S_ISDIR(st.st_mode)


def walk_files(folder):
    """Yield (path, stat) for every file below a folder."""
    stack = [folder]
    while stack:
        for _, path, st, is_directory in list_dir(stack.pop()):
            if is_directory:
                stack.append(path)
            else:
                yield path, st


def read_file(path):
    """Return the bytes of a file, or None when it is missing or unreadable."""
    try:
        with open(long(path), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None
    except OSError as e:
        log_error(path, e)
        return None


def read_text(path):
    return (read_file(path) or b"").decode("utf-8", "replace")


def write_text(path, text):
    with open(long(path), "w", encoding="utf-8", errors="replace") as f:
        f.write(text)


def human(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return ("%d %s" if unit == "B" else "%.1f %s") % (size, unit)
        size /= 1024
    return "%.1f TB" % size

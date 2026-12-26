"""Green-on-black terminal look: banner, start animation, messages and progress."""
import ctypes
import msvcrt
import random
import shutil
import sys
import time

from . import APP_NAME, __version__
from .i18n import t

GLYPHS = {
    "Y": ["██╗   ██╗", "╚██╗ ██╔╝", " ╚████╔╝ ", "  ╚██╔╝  ", "   ██║   ", "   ╚═╝   "],
    "N": ["███╗   ██╗", "████╗  ██║", "██╔██╗ ██║", "██║╚██╗██║", "██║ ╚████║", "╚═╝  ╚═══╝"],
    "A": [" █████╗ ", "██╔══██╗", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
    "S": ["███████╗", "██╔════╝", "███████╗", "╚════██║", "███████║", "╚══════╝"],
    "D": ["██████╗ ", "██╔══██╗", "██║  ██║", "██║  ██║", "██████╔╝", "╚═════╝ "],
    "C": [" ██████╗", "██╔════╝", "██║     ", "██║     ", "╚██████╗", " ╚═════╝"],
    "R": ["██████╗ ", "██╔══██╗", "██████╔╝", "██╔══██╗", "██║  ██║", "╚═╝  ╚═╝"],
    "U": ["██╗   ██╗", "██║   ██║", "██║   ██║", "██║   ██║", "╚██████╔╝", " ╚═════╝ "],
    "B": ["██████╗ ", "██╔══██╗", "██████╔╝", "██╔══██╗", "██████╔╝", "╚═════╝ "],
    "E": ["███████╗", "██╔════╝", "█████╗  ", "██╔══╝  ", "███████╗", "╚══════╝"],
    " ": ["   "] * 6,
}


def banner_lines():
    """The name in block letters, on two rows so it fits an 80-column window."""
    return ["".join(GLYPHS[c][row] for c in word).rstrip()
            for word in ("YNA SSD", "SCRUBBER") for row in range(6)]


BRIGHT, GREEN, DIM, WHITE, RESET = "\x1b[38;5;120m", "\x1b[38;5;46m", "\x1b[38;5;28m", "\x1b[38;5;194m", "\x1b[0m"
INVERSE = "\x1b[38;5;16;48;5;46m"
fancy = False  # colours and animation; off when the output is not a real console


def setup():
    global fancy
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    if not sys.stdout.isatty():
        return
    kernel = ctypes.windll.kernel32
    kernel.GetStdHandle.restype = ctypes.c_void_p
    handle, mode = ctypes.c_void_p(kernel.GetStdHandle(-11)), ctypes.c_uint32()
    if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        fancy = bool(kernel.SetConsoleMode(handle, mode.value | 4))  # understand escape codes
    kernel.SetConsoleTitleW(APP_NAME)
    # A click in the window would otherwise select text and freeze the program.
    keyboard = ctypes.c_void_p(kernel.GetStdHandle(-10))
    if kernel.GetConsoleMode(keyboard, ctypes.byref(mode)):
        kernel.SetConsoleMode(keyboard, mode.value & ~0x40 | 0x80)


def keep_awake(active=True):
    """Stop the PC from going to sleep during a long copy."""
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if active else 0x80000000)


def paint(colour, text):
    return colour + text + RESET if fancy else text


def _pause(seconds):
    """Wait, but return True as soon as a key is pressed."""
    end = time.time() + seconds
    while time.time() < end:
        if msvcrt.kbhit():
            while msvcrt.kbhit():
                msvcrt.getwch()
            return True
        time.sleep(0.01)
    return False


def _rain(seconds=1.8):
    columns, rows = shutil.get_terminal_size()
    drops = [random.randint(-rows, 0) for _ in range(columns - 1)]
    letters = "0123456789ABCDEF#$%&*+=<>/|"
    end = time.time() + seconds
    while time.time() < end:
        frame = []
        for x, y in enumerate(drops):
            for row, colour in ((y, WHITE), (y - 1, GREEN), (y - 5, DIM)):
                if 0 <= row < rows:
                    frame.append("\x1b[%d;%dH%s%s" % (row + 1, x + 1, colour, random.choice(letters)))
            if 0 <= y - 14 < rows:
                frame.append("\x1b[%d;%dH " % (y - 13, x + 1))
            drops[x] = y + 1 if y - 14 < rows else random.randint(-10, 0)
        sys.stdout.write("".join(frame))
        sys.stdout.flush()
        if _pause(0.035):
            return


def intro(animate=True):
    if fancy:
        sys.stdout.write("\x1b[?25l\x1b[2J")
        try:
            if animate:
                _rain()
        finally:
            sys.stdout.write("\x1b[2J\x1b[H" + RESET)
        skip = not animate
        if shutil.get_terminal_size().columns >= 68:
            for line in banner_lines():
                print(" " + paint(GREEN, line))
                skip = skip or _pause(0.045)
        else:
            print(paint(GREEN, APP_NAME))
        sys.stdout.write("\x1b[?25h")
    else:
        print(APP_NAME)
    print(paint(DIM, " v%s" % __version__))


def about():
    print("\n " + paint(BRIGHT, t("tagline")))
    print(" " + paint(DIM, t("readonly")))


def heading(text):
    print("\n" + paint(GREEN, "── " + text + " " + "─" * max(3, 60 - len(text))))


def step(text):
    print(paint(GREEN, "[*] ") + text)


def good(text):
    print(paint(BRIGHT, "[+] " + text))


def warn(text):
    print(paint(INVERSE, "[!]") + " " + text)


def line(text=""):
    print("    " + text.replace("\n", "\n    ") if text else "")


def ask(question, default=None):
    """Ask on its own prompt line; ENTER returns the default."""
    hint = " (%s)" % t("enter_is", default) if default else ""
    print("\n" + paint(BRIGHT, question + hint))
    return input(paint(GREEN, "yna> ") if fancy else "yna> ").strip().strip('"') or default or ""


def menu(question, options, default=None):
    print("\n" + paint(BRIGHT, question))
    for number, text in enumerate(options, 1):
        print("  %s %s" % (paint(GREEN, "[%d]" % number), text))
    while True:
        answer = ask(t("choose") + " 1-%d" % len(options), default)
        if answer in [str(n) for n in range(1, len(options) + 1)]:
            return int(answer)
        warn(t("not_understood"))


class Progress:
    """One line that redraws itself, with the time left; silent when not a console."""

    def __init__(self):
        self.last = 0
        self.start = time.time()

    def _time_left(self, fraction):
        elapsed = time.time() - self.start
        if elapsed < 8 or fraction < 0.01:
            return ""
        minutes = elapsed * (1 - fraction) / fraction / 60
        return "  " + (t("left_hours", minutes / 60) if minutes >= 90 else t("left_minutes", max(1, round(minutes))))

    def update(self, text, fraction=None):
        if not fancy or time.time() - self.last < 0.1:
            return
        self.last = time.time()
        bar = ""
        if fraction is not None:
            full = int(30 * min(1, fraction))
            text += self._time_left(min(1, fraction))
            bar = GREEN + "█" * full + DIM + "░" * (30 - full) + RESET + " %3d%%  " % (100 * min(1, fraction))
        sys.stdout.write("\r    " + bar + text + "\x1b[K")
        sys.stdout.flush()

    def clear(self):
        if fancy:
            sys.stdout.write("\r\x1b[K")

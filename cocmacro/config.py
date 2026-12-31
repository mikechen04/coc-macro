"""Settings, saved as readable JSON. Each emulator copy has its own settings and preset."""

import copy
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import time

DEFAULTS = {
    "mode": "home",                                  # "home" or "builder": one village per session
    "preset": {"home": "th12-main", "builder": "bh9-babies"},
    "attack": {"home": True, "builder": True},
    "collect_hours": 6,                              # collects 6 to 8 hours after the last time, also between runs
    "loot": {
        "gold": [1_000_000, 0], "elixir": [1_000_000, 0], "dark": [10_000, 0],     # [min, max], max 0 = no limit
        "match": "all",                              # all / few (two of them) / one
        "relax_after": 30,                           # minimums drop 10% after this many skips, 0 = never
        "leave_early": True, "end_percent": 10, "stall_seconds": 45, "need_star": False,
    },
    "simple": True,                                  # weaker attacks: one plain line, and they leave earlier
    "drop_siege": True,                              # False keeps the siege machine and the clan's troops in it
    "attack_full": False,                            # goes on attacking when the storages are full, for trying things out
    "drop_ms": 700,                                  # the pause after every tap in an attack
    "hero_low": 40,                                  # percent health at which a hero uses its ability
    "stop_after": 240,                               # minutes. 8 hours is the hard maximum
    "walls": {"home": True, "builder": True, "pay": "both", "keep_gold": 0, "keep_elixir": 0, "max_batch": 20,
              "start_at": 90,                      # percent full before walls are bought
              "min_spend_home": 1_000_000, "min_spend_builder": 200_000},
    "setup_done": False,                             # the "what have you unlocked" list was answered
    "built": False,                                  # show the armies calculated from the ticks
    # The names that armies get when the macro saves them in the game. Which one is used depends on the troops, not the name.
    "armies": {"main": "Sakura 1", "backup": "Sakura 2", "backup_preset": ""},       # "" = calculated, of the other kind
    "locked": {"home": [], "builder": []},           # units you do not have yet
    # Space this account has at home. -1 = everything its Town Hall allows.
    "space": {"troops": -1, "spells": -1, "cc_troops": -1, "cc_spells": -1, "cc_sieges": -1},
    "request_troops": False,
    "full": {"home": {"gold": 0, "elixir": 0, "dark": 0}, "builder": {"gold": 0, "elixir": 0}},     # 0 = notice by itself
    "safety": {"max_failures": 3, "max_bad": 3, "bad_share": 20,   # other army (then stop) when more than max_bad in a row take less
               "other_device_wait": 5, "break_shield": True},
}
LIMITS = {
    "troops": (-1, 400), "spells": (-1, 20), "cc_troops": (-1, 100), "cc_spells": (-1, 10), "cc_sieges": (-1, 5),
    "stop_after": (30, 480), "collect_hours": (1, 24), "relax_after": (0, 500), "end_percent": (1, 50), "stall_seconds": (0, 180),
    "max_batch": (1, 100), "start_at": (5, 100), "max_bad": (0, 50), "bad_share": (1, 90), "hero_low": (5, 90), "drop_ms": (500, 2000), "max_failures": (1, 20), "other_device_wait": (1, 240),
}
CHOICES = {"mode": ("home", "builder"), "match": ("all", "few", "one"),
           "pay": ("gold", "elixir", "both")}


def merge(base, new, name=""):
    """Copies known settings of the right type from new onto base. Unknown ones are ignored."""
    out = copy.deepcopy(base)
    if not isinstance(new, dict):
        return out
    for k, v in base.items():
        if k not in new:
            continue
        n = new[k]
        if isinstance(v, dict):
            out[k] = merge(v, n, k)
        elif isinstance(v, bool):
            out[k] = bool(n)
        elif isinstance(v, int):
            if isinstance(n, (int, float)) and not isinstance(n, bool):
                lo, hi = LIMITS.get(k, (0, 2_000_000_000))
                out[k] = int(max(lo, min(hi, n)))
        elif isinstance(v, list):
            if name == "locked":
                out[k] = [str(i)[:40] for i in n][:80] if isinstance(n, list) else v
            elif isinstance(n, list) and len(n) == 2 and all(isinstance(i, (int, float)) for i in n):
                out[k] = [max(0, int(i)) for i in n]
        elif isinstance(v, str) and isinstance(n, str) and (k not in CHOICES or n in CHOICES[k]):
            out[k] = n
    return out


def writable(folder):
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def data_dir():
    if os.environ.get("COCMACRO_DATA"):
        d = os.environ["COCMACRO_DATA"]
    elif getattr(sys, "frozen", False):              # the .exe: next to the program
        d = os.path.join(os.path.dirname(sys.executable), "data")
        if not writable(os.path.dirname(d)):         # for example unzipped into Program Files
            d = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SakuraMacro", "data")
        elif not os.path.exists(d):
            carry_over(d)
    else:
        d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    os.makedirs(d, exist_ok=True)
    return d


def pictures(units):
    """Finds your own troop pictures in data/pictures. "Rage Spell" matches rage.png, Rage_Spell_info.png and so
    on. The macro ships without any: the game's art belongs to Supercell. Returns {unit: file name}."""
    def key(name):
        return "".join(c for c in name.lower() if c.isalnum())
    folder = os.path.join(data_dir(), "pictures")
    os.makedirs(folder, exist_ok=True)
    files = {}
    for f in sorted(os.listdir(folder)):
        stem, ext = os.path.splitext(f)
        if ext.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            words = [w for w in stem.replace("_", " ").replace("-", " ").split() if w.lower() not in ("avatar", "info", "icon")]
            files.setdefault(key(" ".join(words)).removesuffix("spell"), f)
    return {u: files[k] for u in units if (k := key(u).removesuffix("spell")) in files}


def carry_over(new):
    """A new version was unzipped into its own folder: copies the settings of the old one next to it. With more
    than one, the one that was used last. The old folders stay as they are. Returns its path."""
    old = old_folders(new)
    if not old:
        return None
    last = max(old, key=lambda d: os.path.getmtime(os.path.join(d, "settings.json")))
    part = new + ".copying"
    try:
        shutil.rmtree(part, ignore_errors=True)
        shutil.copytree(last, part, ignore=shutil.ignore_patterns("screens", "log-*", "*.tmp", "*.broken", "*.lock"))
        os.replace(part, new)
    except OSError:                                      # start fresh rather than with half of the files
        shutil.rmtree(part, ignore_errors=True)
        return None
    return last


def old_folders(data):
    """The data folders of other versions of the macro, next to this one."""
    here = os.path.dirname(data)
    around = os.path.dirname(here)
    try:
        old = [os.path.join(around, n, "data") for n in sorted(os.listdir(around))]
    except OSError:
        return []
    return [d for d in old if os.path.normcase(os.path.dirname(d)) != os.path.normcase(here)
           and os.path.isfile(os.path.join(d, "settings.json"))
           and any(os.path.isfile(os.path.join(os.path.dirname(d), n + ".exe")) for n in ("SakuraMacro", "ClashMacro"))]


def patient(do, tries=20):
    """Virus scanners and OneDrive can hold a file for a moment, so a refused file is tried again for 2 seconds."""
    for left in range(tries - 1, -1, -1):
        try:
            return do()
        except PermissionError:
            if not left:
                raise
            time.sleep(0.1)


class Store:
    """One JSON file, written safely (a crash never leaves half a file). `empty` also says which parts must be
    there and of what kind: a damaged part is replaced, the rest is kept."""

    def __init__(self, name, empty):
        self.path = os.path.join(data_dir(), name)
        self.lock = threading.RLock()
        try:
            self.data = json.loads(patient(self._read))
            if not isinstance(self.data, dict):
                raise ValueError("not a settings file")
        except FileNotFoundError:
            self.data = {}
        except ValueError:
            patient(lambda: os.replace(self.path, self.path + ".broken"))
            self.data = {}
        for k, v in empty.items():
            if not isinstance(self.data.get(k), type(v)):
                self.data[k] = copy.deepcopy(v)

    def _read(self):
        with open(self.path, encoding="utf-8-sig") as fh:      # Notepad can put a mark at the start
            return fh.read()

    def save(self):
        """Never raises: a run must not end because its settings could not be written this time."""
        with self.lock:
            tmp = self.path + ".tmp"
            try:
                text = self._text()
                with open(tmp, "w", encoding="utf-8") as fh:
                    fh.write(text)
                    fh.flush()
                    os.fsync(fh.fileno())                # really on the disk before the old file goes
                patient(lambda: os.replace(tmp, self.path))
            except OSError as e:
                logging.getLogger("coc").warning("Could not save %s: %s", os.path.basename(self.path), e)

    def _text(self):
        for _ in range(5):
            try:
                return json.dumps(self.data, indent=2)
            except RuntimeError:                         # another thread changed it just now
                time.sleep(0.02)
        return json.dumps(self.data, indent=2)


_held = []


def hold(path):
    """Keeps a lock file until the program ends. None if another program has it."""
    fh = open(path, "a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def only_one():
    """False if the macro is already open, also when that is another version in a folder next to this one: closing
    its window only hides it, and two of them would play on the same emulator."""
    if getattr(sys, "frozen", False):                    # before data_dir copies settings that may still change
        for d in old_folders(os.path.join(os.path.dirname(sys.executable), "data")):
            path = os.path.join(d, "open.lock")
            try:
                if not os.path.isfile(path):
                    continue
                fh = hold(path)
                if not fh:
                    return False
                fh.close()                               # only a look
            except OSError:                              # a folder that may not be used says nothing
                continue
    fh = hold(os.path.join(data_dir(), "open.lock"))
    if fh:
        _held.append(fh)                                 # Windows lets go of it when the program ends
    return bool(fh)

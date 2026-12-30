"""Settings, saved as readable JSON. Each emulator copy has its own settings and preset."""

import copy
import json
import os
import shutil
import sys
import threading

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
    "hero_low": 40,                                  # percent health at which a hero uses its ability
    "stop_after": 240,                               # minutes. 8 hours is the hard maximum
    "walls": {"home": True, "builder": True, "pay": "both", "keep_gold": 0, "keep_elixir": 0, "max_batch": 20,
              "start_at": 90,                      # percent full before walls are bought
              "min_spend_home": 1_000_000, "min_spend_builder": 200_000},
    "setup_done": False,                             # the "what have you unlocked" list was answered
    "built": False,                                  # show the armies calculated from the ticks
    # The names of your two saved armies in the game. The second one is tried when the first does badly.
    "armies": {"main": "Main", "backup": "Backup", "backup_preset": ""},       # "" = calculated, of the other kind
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
    "max_batch": (1, 100), "start_at": (5, 100), "max_bad": (0, 50), "bad_share": (1, 90), "hero_low": (5, 90), "max_failures": (1, 20), "other_device_wait": (1, 240),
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


def data_dir():
    if os.environ.get("COCMACRO_DATA"):
        d = os.environ["COCMACRO_DATA"]
    elif getattr(sys, "frozen", False):              # the .exe: next to the program
        d = os.path.join(os.path.dirname(sys.executable), "data")
        if not os.path.exists(d):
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
    """A new version was unzipped into its own folder: copies the settings of the old one next to it. Only when
    there is exactly one old folder, so the settings of two separate copies are never mixed. Returns its path."""
    here = os.path.dirname(new)
    around = os.path.dirname(here)
    try:
        old = [os.path.join(around, n, "data") for n in sorted(os.listdir(around))]
    except OSError:
        return None
    old = [d for d in old if os.path.normcase(os.path.dirname(d)) != os.path.normcase(here)
           and os.path.isfile(os.path.join(d, "settings.json"))
           and any(os.path.isfile(os.path.join(os.path.dirname(d), n + ".exe")) for n in ("SakuraMacro", "ClashMacro"))]
    if len(old) != 1:
        return None
    part = new + ".copying"
    try:
        shutil.rmtree(part, ignore_errors=True)
        shutil.copytree(old[0], part, ignore=shutil.ignore_patterns("screens", "log-*", "*.tmp", "*.broken"))
        os.replace(part, new)
    except OSError:                                      # start fresh rather than with half of the files
        shutil.rmtree(part, ignore_errors=True)
        return None
    return old[0]


class Store:
    """One JSON file, written safely (a crash never leaves half a file)."""

    def __init__(self, name, empty):
        self.path = os.path.join(data_dir(), name)
        self.lock = threading.RLock()
        try:
            with open(self.path, encoding="utf-8") as fh:
                self.data = json.load(fh)
        except FileNotFoundError:
            self.data = empty
        except (OSError, ValueError):
            os.replace(self.path, self.path + ".broken")
            self.data = empty

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, indent=2)
            os.replace(tmp, self.path)

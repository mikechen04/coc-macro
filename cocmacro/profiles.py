"""One profile per game account: its settings, armies, unlocks, stats and Teach pictures. An emulator uses one
profile at a time. The macro picks it by itself once it knows the account."""

import base64
import copy
import os
import re
import shutil

import cv2
import numpy as np

from . import config, presets
from .account import same_hall, similar
from .vision import Taught, key


def pack(img):
    return base64.b64encode(cv2.imencode(".png", img)[1]).decode()


def unpack(text):
    return cv2.imdecode(np.frombuffer(base64.b64decode(text), np.uint8), cv2.IMREAD_COLOR)


def level_of(preset_id):
    return (presets.original(preset_id) or {}).get("level")


class Profiles:
    def __init__(self, settings, totals):
        self.store = settings
        d = settings.data
        self.all, self.uses = d.setdefault("accounts", {}), d.setdefault("uses", {})
        old = d.pop("profiles", {})                      # one set of settings for each emulator, from before profiles
        names = {e["id"]: e["name"] for e in d.get("last", [])}
        for wid, prof in old.items():
            pid = self.add(names.get(wid, "My account"), prof, auto=True)
            self.all[pid].update(stats=totals.get(wid, {}), next_collect=d.get("next_collect", {}).get(wid, {}),
                                 on_backup=bool(d.get("on_backup", {}).get(wid)))
            for f in self.pictures(""):                  # what was taught so far
                shutil.copy2(f, self.folder(pid))
            self.uses[wid] = pid
        if old:
            d.pop("next_collect", None)
            d.pop("on_backup", None)
            settings.save()

    # --- files
    def folder(self, pid):
        path = os.path.join(config.data_dir(), "taught", pid)
        os.makedirs(path, exist_ok=True)
        return path

    def pictures(self, pid):
        top = self.folder(pid)
        return [os.path.join(top, f) for f in os.listdir(top) if f.endswith(".png")]

    def taught(self, wid):
        return Taught(self.folder(self.of(wid)["id"]))

    # --- which one
    def of(self, wid, name="My account"):
        """The profile this emulator uses. A new emulator gets a blank one."""
        if self.uses.get(wid) not in self.all:
            self.uses[wid] = self.add(name, {}, auto=True)
        return self.all[self.uses[wid]]

    def add(self, name, settings, auto=False):
        n = 1 + max([int(p[1:]) for p in self.all] or [0])
        pid = f"p{n}"
        self.all[pid] = {"id": pid, "name": clean(name), "auto": auto, "names": [], "tag": "", "settings": copy.deepcopy(settings),
                         "stats": {}, "next_collect": {}, "on_backup": False}
        return pid

    def view(self):
        return [{"id": p["id"], "name": p["name"], "tag": p["tag"], "th": p.get("home", {}).get("level", 0),
                 "bh": p.get("builder", {}).get("level", 0)} for p in self.all.values()]

    def change(self, wid, do, pid, name, running, others):
        """The buttons of the Profiles page. others = the profiles that other emulators use."""
        if do in ("new", "copy", "rename") and not clean(name):
            raise ValueError("Give the profile a name")
        if do != "new" and pid not in self.all:
            raise ValueError("That profile is gone")
        if do in ("new", "copy", "pick") and running:
            raise ValueError("Press Stop first")
        if do == "rename":
            self.all[pid].update(name=clean(name), auto=False)
        elif do == "delete":
            if len(self.all) == 1:
                raise ValueError("This is the last profile, so it stays")
            if pid in others or pid == self.uses.get(wid):
                raise ValueError("An emulator uses this profile. Pick another one there first.")
            del self.all[pid]
            self.uses.update({w: None for w, p in self.uses.items() if p == pid})
            shutil.rmtree(self.folder(pid), ignore_errors=True)
        elif do == "pick":
            self.uses[wid] = pid
        elif do == "new":
            self.uses[wid] = self.add(name, {})
        elif do == "copy":
            self.uses[wid] = new = self.add(name, self.all[pid]["settings"])
            for f in self.pictures(pid):
                shutil.copy2(f, self.folder(new))
        else:
            raise ValueError("Unknown action")
        self.store.save()


def clean(name):
    return re.sub(r"[<>]", "", str(name or "")).strip()[:40]


class Accounts:
    """What the bot asks while it plays: whose village is this, and are these its settings?"""

    def __init__(self, m, wid):
        self.m, self.wid, self.p = m, wid, m.profiles

    def ready(self, prof, where, seen):
        """This profile was set up for exactly this level."""
        v = prof.get(where, {})
        if not v.get("ok"):
            return False
        if where == "builder":                           # its attack is the same on every level
            return True
        s = config.merge(config.DEFAULTS, prof["settings"])
        return bool(s["setup_done"] and same_hall(unpack(v["hall"]), seen.hall) and level_of(s["preset"]["home"]) == v["level"])

    def known(self, where, seen):
        """The profile of this account, if its name was read exactly like this before."""
        mine = self.p.of(self.wid)
        for prof in [mine] + [p for p in self.p.all.values() if p is not mine]:
            if key(seen.name) in prof["names"] and key(seen.name) and self.ready(prof, where, seen):
                return prof
        return None

    def mine(self):
        return self.p.of(self.wid)

    def find(self, tag, seen):
        """By the tag. Without one, by a name that only one profile comes close to."""
        if tag:
            hit = next((p for p in self.p.all.values() if p["tag"] == tag), None)
            if hit:
                return hit
        close = [p for p in self.p.all.values() if not (tag and p["tag"]) and any(similar(n, key(seen.name)) for n in p["names"])]
        return close[0] if len(close) == 1 else None

    def open(self, prof, seen=None):
        """Plays with this profile from now on."""
        if seen and key(seen.name) not in prof["names"]:
            prof["names"] = [*prof["names"], key(seen.name)][-8:]
        w = self.m.workers.get(self.wid)
        if self.p.uses.get(self.wid) != prof["id"]:
            if w and w.bot:                              # what this run did so far belongs to the last one
                w.bank()
            mode = self.m.profile(self.wid)["mode"]
            self.p.uses[self.wid] = prof["id"]
            self.m.set_profile(self.wid, {"mode": mode})
            if w and w.bot:
                w.wire(w.bot)
                w.log.info("Loaded the profile %s", prof["name"])
        self.p.store.save()

    def use(self, where, tag, seen, level, space, prof):
        """The answer of the setup. prof = the known profile of this account, or None: then the open one is used if
        no account belongs to it yet, or a new one is made."""
        if prof is None:
            mine = self.p.of(self.wid)
            prof = mine if not mine["names"] else self.p.all[self.p.add(seen.name or "New account", {}, auto=True)]
        self.open(prof, seen)
        if prof["auto"] and seen.name:
            prof.update(name=clean(seen.name) or prof["name"], auto=False)
        prof["tag"] = tag or prof["tag"]
        prof[where] = {"level": level, "hall": pack(seen.hall), "ok": False}
        change, now = {}, self.m.profile(self.wid)
        if level_of(now["preset"][where]) != level:
            best = next(p["id"] for p in presets.BUILTIN if p["village"] == where and p["level"] == level)
            change = {"preset": {where: best}, **({"setup_done": False} if where == "home" else {})}
        top = space.get("troops")
        if where == "home" and any(now["loot"][r] != v for r, v in presets.loot_for(level)["loot"].items()) and \
                any(all(now["loot"][r] == v for r, v in presets.loot_for(th)["loot"].items()) for th in presets.TROOP_SPACE):
            change.update(presets.loot_for(level))       # only when you never set limits yourself
        if where == "home" and top and top * 2 >= presets.TROOP_SPACE[level]:
            change["space"] = {"troops": top if top < presets.TROOP_SPACE[level] else -1}
        self.m.set_profile(self.wid, change)

    def confirm(self, where):
        self.p.of(self.wid)[where]["ok"] = True
        self.p.store.save()

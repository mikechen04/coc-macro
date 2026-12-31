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
from .account import LEVELS, dark, fold, nice, same_hall, same_name, similar
from .vision import Taught, key


def pack(img):
    return base64.b64encode(cv2.imencode(".png", img)[1]).decode()


def unpack(text):
    return cv2.imdecode(np.frombuffer(base64.b64decode(text), np.uint8), cv2.IMREAD_COLOR)


def level_of(preset_id):
    return (presets.original(preset_id) or {}).get("level")


def best_army(where, level):
    return next(p["id"] for p in presets.BUILTIN if p["village"] == where and p["level"] == level)


def numbers(d):
    """Only the entries that are numbers."""
    return {k: v for k, v in d.items() if isinstance(v, (int, float))} if isinstance(d, dict) else {}


def blank(pid, name=""):
    return {"id": pid, "name": name, "auto": False, "typed": False, "names": [], "pictures": [], "tag": "", "settings": {}, "stats": {}, "next_collect": {},
            "on_backup": False, "picked": {}}


def mended(pid, saved):
    """A profile from the file. Damaged parts start blank again, the rest is kept."""
    p = {**blank(pid, "My account"), **saved, "id": pid}
    for k, v in blank(pid, "My account").items():
        if not isinstance(p[k], type(v)):
            p[k] = v
    armies = p["settings"].get("armies")
    if isinstance(armies, dict):                         # the names that were the standard ones before
        p["settings"]["armies"] = {k: v for k, v in armies.items() if (k, v) not in (("main", "Main"), ("backup", "Backup"))}
    p["names"] = [n for n in p["names"] if isinstance(n, str)]
    try:
        p["pictures"] = [t for t in p["pictures"] if unpack(t).shape[0] == 52]
    except (TypeError, ValueError, AttributeError, cv2.error):
        p["pictures"] = []
    p["stats"], p["next_collect"] = numbers(p["stats"]), numbers(p["next_collect"])
    p["picked"] = {k: v for k, v in p["picked"].items() if v in LEVELS.get(k, ())}
    for where in ("home", "builder"):                    # without it, the setup simply asks again
        try:
            if where in p and (unpack(p[where]["hall"]) is None or not isinstance(p[where]["level"], int)):
                del p[where]
        except (TypeError, KeyError, ValueError, cv2.error):
            del p[where]
    return p


class Profiles:
    def __init__(self, settings, totals):
        self.store = settings
        d = settings.data
        for part in ("accounts", "uses", "next_collect", "on_backup", "profiles"):
            if not isinstance(d.get(part, {}), dict):
                del d[part]
        d["accounts"] = {pid: mended(pid, p) for pid, p in d.get("accounts", {}).items()
                         if isinstance(p, dict) and re.fullmatch(r"p\d+", pid)}
        self.all, self.uses = d["accounts"], d.setdefault("uses", {})
        totals = {k: numbers(v) for k, v in totals.items()}
        old = d.pop("profiles", {})                      # one set of settings for each emulator, from before profiles
        names = {e["id"]: e["name"] for e in d.get("last", [])}
        for wid, prof in old.items():
            pid = self.add(names.get(wid, "My account"), prof, auto=True)
            self.all[pid].update(stats=totals.get(wid, {}), next_collect=numbers(d.get("next_collect", {}).get(wid, {})),
                                 on_backup=bool(d.get("on_backup", {}).get(wid)))
            for f in self.pictures(""):                  # what was taught so far
                shutil.copy2(f, self.folder(pid))
            self.uses[wid] = pid
        if old:
            d.pop("next_collect", None)
            d.pop("on_backup", None)
            settings.save()
        for p in self.all.values():                      # names were kept as they were read before
            if not own_name(p):
                p["name"] = nice(p["name"])
        self.join()

    def join(self):
        """Puts profiles together that are surely the same account, which misread names have made."""
        for a in list(self.all.values()):
            for b in list(self.all.values()):
                if a is b or a["id"] not in self.all or b["id"] not in self.all or not same_account(a, b):
                    continue
                used = [p["id"] in self.uses.values() for p in (a, b)]
                if all(used) or own_name(a) and own_name(b):
                    continue
                keep, gone = sorted((a, b), key=lambda p: (own_name(p), sum(p.get(w, {}).get("ok", False) for w in ("home", "builder")),
                                                          p["id"] in self.uses.values(), p["stats"].get("attacks", 0)), reverse=True)
                for k, v in gone["stats"].items():
                    keep["stats"][k] = keep["stats"].get(k, 0) + v
                keep["names"] = list(dict.fromkeys(gone["names"] + keep["names"]))[-8:]
                keep["pictures"] = list(dict.fromkeys(gone["pictures"] + keep["pictures"]))[-4:]
                keep["tag"] = keep["tag"] or gone["tag"]
                for where in ("home", "builder"):
                    if where not in keep and where in gone:
                        keep[where] = {**gone[where], "ok": where == "builder" and gone[where].get("ok", False)}
                have = {os.path.basename(f) for f in self.pictures(keep["id"])}
                for f in self.pictures(gone["id"]):
                    if os.path.basename(f) not in have:
                        shutil.copy2(f, self.folder(keep["id"]))
                self.uses.update({w: keep["id"] for w, p in self.uses.items() if p == gone["id"]})
                del self.all[gone["id"]]
                shutil.rmtree(self.folder(gone["id"]), ignore_errors=True)
                self.store.save()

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
        self.all[pid] = {**blank(pid, clean(name)), "auto": auto, "settings": copy.deepcopy(settings)}
        return pid

    def view(self):
        return [{"id": p["id"], "name": p["name"], "tag": p["tag"], "th": p.get("home", {}).get("level") or p["picked"].get("home", 0),
                 "bh": p.get("builder", {}).get("level") or p["picked"].get("builder", 0)} for p in self.all.values()]

    def change(self, wid, do, pid, name, running, others, levels=None):
        """The buttons of the Profiles page. others = the profiles that other emulators use. levels = the Town Hall
        and Builder Hall of a new one: {"home": 12, "builder": 9}."""
        if do in ("new", "copy", "rename") and not clean(name):
            raise ValueError("Give the profile a name")
        if do != "new" and pid not in self.all:
            raise ValueError("That profile is gone")
        if do in ("new", "copy", "pick") and running:
            raise ValueError("Press Stop first")
        if do == "rename":
            self.all[pid].update(name=clean(name), auto=False, typed=True)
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
            picked = {k: v for k, v in (levels or {}).items() if v in LEVELS.get(k, ())}
            start = {"preset": {k: best_army(k, v) for k, v in picked.items()}}
            if "home" in picked:
                start.update(presets.loot_for(picked["home"]))
            self.uses[wid] = new = self.add(name, start)
            own = clean(name) != "New account"           # otherwise it gets the name from the game
            self.all[new].update(picked=picked, typed=own, auto=not own)
        elif do == "copy":
            self.uses[wid] = new = self.add(name, self.all[pid]["settings"])
            for f in self.pictures(pid):
                shutil.copy2(f, self.folder(new))
        else:
            raise ValueError("Unknown action")
        self.store.save()


def clean(name):
    return re.sub(r"[<>]", "", str(name or "")).strip()[:40]


def own_name(p):
    """The person gave it this name. Otherwise it is what the macro read in the game."""
    return p["typed"] or fold(p["name"]) not in [fold(n) for n in p["names"]]


def same_account(a, b):
    """Only when it is sure: the same tag, or the same name letter for letter and nothing that differs."""
    if a["tag"] and b["tag"]:
        return a["tag"] == b["tag"]
    both = [w for w in ("home", "builder") if w in a and w in b]
    if any(a[w]["level"] != b[w]["level"] or not same_hall(unpack(a[w]["hall"]), unpack(b[w]["hall"])) for w in both):
        return False
    if not any(similar(m, n) for m in a["names"] for n in b["names"]):
        return False
    if a["pictures"] and b["pictures"]:
        return any(same_name(cv2.cvtColor(unpack(p), cv2.COLOR_BGR2GRAY), strip_of(q)) for p in a["pictures"] for q in b["pictures"])
    return bool(both) and any(fold(m) == fold(n) for m in a["names"] for n in b["names"])


def strip_of(picture):
    """The picture of a name back in the middle of an empty strip."""
    img = cv2.cvtColor(unpack(picture), cv2.COLOR_BGR2GRAY)
    return cv2.copyMakeBorder(img, 0, 0, 20, 20, cv2.BORDER_CONSTANT, value=0)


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
        """The profile whose name looks exactly like this. One without a picture yet goes by how its name was read."""
        mine = self.p.of(self.wid)
        all_ = [mine] + [p for p in self.p.all.values() if p is not mine]
        hits = [p for p in all_ if self.looks(p, seen)]
        if not hits:
            hits = [p for p in all_ if not p["pictures"] and seen.name and fold(seen.name) in [fold(n) for n in p["names"]]]
        return hits[0] if len(hits) == 1 and self.ready(hits[0], where, seen) else None

    def village_of(self, hall):
        """'home' or 'builder' if this Town Hall or Builder Hall was seen before. None if it is new, or if it was
        saved for both by mistake."""
        found = {where for p in self.p.all.values() for where in ("home", "builder") if where in p and same_hall(unpack(p[where]["hall"]), hall)}
        return found.pop() if len(found) == 1 else None

    def not_the(self, where, hall):
        """This picture was saved for the wrong village: the setup asks for it again."""
        for p in self.p.all.values():
            if where in p and same_hall(unpack(p[where]["hall"]), hall):
                del p[where]

    def picked(self, where):
        """The level you gave a new profile that no account belongs to yet, or None."""
        mine = self.p.of(self.wid)
        return None if mine["names"] else mine["picked"].get(where)

    def set_space(self, change):
        self.m.set_profile(self.wid, {"space": change})

    def looks(self, prof, seen):
        return any(same_name(cv2.cvtColor(unpack(t), cv2.COLOR_BGR2GRAY), seen.strip) for t in prof["pictures"])

    def alike(self, where, seen):
        """Profiles that could be this account: set up for a village that looks just like it, but with another name."""
        return [p for p in self.p.all.values() if self.ready(p, where, seen) and same_hall(unpack(p[where]["hall"]), seen.hall)]

    def mine(self):
        return self.p.of(self.wid)

    def find(self, tag, seen):
        """By the tag. Without one, by a name that only one profile comes close to."""
        if tag:
            hit = next((p for p in self.p.all.values() if p["tag"] == tag), None)
            if hit:
                return hit
        looks = [p for p in self.p.all.values() if not (tag and p["tag"]) and self.looks(p, seen)]
        if len(looks) == 1:
            return looks[0]
        close = [p for p in self.p.all.values() if not (tag and p["tag"]) and any(similar(n, key(seen.name)) for n in p["names"])]
        return close[0] if len(close) == 1 else None

    def open(self, prof, seen=None):
        """Plays with this profile from now on."""
        if seen and fold(seen.name) and fold(seen.name) not in [fold(n) for n in prof["names"]]:
            prof["names"] = [*prof["names"], key(seen.name)][-8:]
        if seen and seen.picture is not None and not self.looks(prof, seen):
            prof["pictures"] = [*prof["pictures"], pack(seen.picture)][-4:]
        for v in (prof.get(w, {}) for w in ("home", "builder")):       # saved while a window lay over it
            if seen and v and dark(unpack(v["hall"])) and not dark(seen.hall) and same_hall(unpack(v["hall"]), seen.hall):
                v["hall"] = pack(seen.hall)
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
            change = {"preset": {where: best_army(where, level)}, **({"setup_done": False} if where == "home" else {})}
        top = space.get("troops")
        if where == "home" and any(now["loot"][r] != v for r, v in presets.loot_for(level)["loot"].items()) and \
                any(all(now["loot"][r] == v for r, v in presets.loot_for(th)["loot"].items()) for th in presets.TROOP_SPACE):
            change.update(presets.loot_for(level))       # only when you never set limits yourself
        if where == "home":
            room, most = dict(space.get("all", {}).get(level, {})), presets.limits(level)
            if top and top * 2 >= most["troops"]:
                room["troops"] = min(top, most["troops"])
            change["space"] = {k: n if n < most[k] else -1 for k, n in room.items()}
        self.m.set_profile(self.wid, change)

    def confirm(self, where):
        self.p.of(self.wid)[where]["ok"] = True
        self.p.join()
        self.p.store.save()

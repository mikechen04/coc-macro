"""Runs one bot per emulator copy, each in its own thread, and keeps their stats and logs."""

import base64
import collections
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import time

import cv2

from . import adb, config, presets, update
from .bot import Bot, Fatal, Stopped
from .profiles import Accounts, Profiles, pack
from .screens import classify, village
from .shell import HOTKEYS, Hotkeys
from .vision import TEACHABLE, Screen

COUNTED = ("attacks", "searches", "walls", "gold", "elixir", "dark", "restarts", "gem_offers_closed")


def notify(title, text):
    """A Windows notification. Does nothing on other systems."""
    if sys.platform != "win32":
        return
    script = ("Add-Type -AssemblyName System.Windows.Forms;$n=New-Object System.Windows.Forms.NotifyIcon;"
              "$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=$true;[System.Media.SystemSounds]::Exclamation.Play();"
              "$n.ShowBalloonTip(10000,$env:COC_T,$env:COC_M,'Info');Start-Sleep 11;$n.Dispose()")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
                         env={**os.environ, "COC_T": title, "COC_M": text}, creationflags=adb.NO_WINDOW)
    except OSError as e:                              # blocked on this PC: the log has it too
        logging.getLogger("coc").warning("No notification: %s", e)


class ListHandler(logging.Handler):
    def __init__(self, lines):
        super().__init__(logging.INFO)
        self.lines = lines

    def emit(self, r):
        self.lines.append({"t": r.created, "level": r.levelname.lower(), "text": r.getMessage()})


class Worker:
    def __init__(self, emu, manager):
        self.emu, self.m = emu, manager
        self.lines = collections.deque(maxlen=400)
        self.log = logging.getLogger(f"coc.{emu['id']}")
        self.log.setLevel(logging.DEBUG)
        for old in self.log.handlers:                 # Windows cannot rename a file that is still open
            old.close()
        self.log.handlers = [ListHandler(self.lines)]
        try:
            fh = logging.handlers.RotatingFileHandler(os.path.join(config.data_dir(), f"log-{emu['id']}.txt"),
                                                      maxBytes=2_000_000, backupCount=1, encoding="utf-8")
            fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            self.log.addHandler(fh)
        except OSError as e:                          # the file is locked: the window still shows the log
            self.log.warning("The log is not saved: %s", e)
        self.log.propagate = False
        self.bot = self.thread = None
        self.lock = threading.RLock()                 # the window, the hotkeys and the tray can all press at once
        self.state, self.error, self.banked = "stopped", "", {}      # banked = what is already in the profile's totals

    def device(self):
        s = self.m.settings.data["app"]
        return self.m.make_device(self.emu["serial"], s.get("adb", ""), s.get("ld_dir", ""), self.emu.get("ld_index"))

    def connected(self):
        """For the buttons in the window: says that LDPlayer is closed instead of what ADB says about it."""
        dev = self.device()
        dev.connect()
        return dev

    def start(self):
        with self.lock:
            if self.state != "stopped":
                if self.state == "paused":
                    self.state = "running"
                    if self.bot:
                        self.bot.pause_flag = False
                return
            self.bot, self.error, self.state = None, "", "running"
            self.thread = threading.Thread(target=self._run, daemon=True, name=self.emu["id"])
            self.thread.start()

    def _run(self):
        name = self.emu["name"]
        try:
            bot = Bot(self.device(), self.m.profile(self.emu["id"]), self.m.preset_for(self.emu["id"]),
                      self.m.profiles.taught(self.emu["id"]), self.log, os.path.join(config.data_dir(), "screens"))
            with self.lock:                           # Stop or Pause can have been pressed while it was made
                self.bot = bot
                bot.stop_flag, bot.pause_flag = self.state == "stopping", self.state == "paused"
            self.bot.alert = self.alert
            self.bot.backup_of = lambda: self.m.backup_for(self.emu["id"])
            self.banked = {}
            self.wire(self.bot)
            self.bot.collected = self.m.settings.save
            self.bot.accounts = Accounts(self.m, self.emu["id"])
            self.bot.run()
            notify("Sakura Macro finished", f"{name}: {self.bot.done or self.bot.action}")
        except Stopped:
            self.log.info("Stopped")
        except (Fatal, adb.DeviceError) as e:
            self.error = str(e)
            self.log.error("%s", e)
            notify("Sakura Macro stopped", f"{name}: {e}")
        except Exception as e:                        # a bug: say so instead of dying silently
            self.error = f"Unexpected error: {e}"
            self.log.exception("Unexpected error")
            notify("Sakura Macro stopped", f"{name}: {self.error}")
        finally:
            try:
                if self.bot:
                    if self.bot.looks[0] > 20:
                        self.log.info("%s", self.bot.speed())
                    self.bank()
                    self.m.settings.save()
                    self.bot.ended = time.time()
            finally:
                with self.lock:
                    self.state = "stopped"

    def wire(self, bot):
        """Gives the bot what belongs to the account."""
        prof = self.m.profiles.of(self.emu["id"])
        bot.on_backup, bot.next_collect = prof["on_backup"], prof["next_collect"]
        bot.taught = self.m.profiles.taught(self.emu["id"])

    def bank(self):
        """Adds what this run did since the last time to the profile's totals."""
        prof, now = self.m.profiles.of(self.emu["id"]), {k: self.bot.stats.get(k, 0) for k in COUNTED}
        now["seconds"] = time.time() - self.bot.stats["started"]
        for k, v in now.items():
            prof["stats"][k] = prof["stats"].get(k, 0) + v - self.banked.get(k, 0)
        self.banked, prof["on_backup"] = now, self.bot.on_backup

    def alert(self, text):
        self.log.warning("%s", text)
        notify("Sakura Macro", f"{self.emu['name']}: {text}")

    def answer(self, question, answer):
        ask = self.bot.question if self.bot else None
        if ask and ask["id"] == question:
            ask["answer"] = int(answer) if ask["kind"] == "level" else bool(answer)

    def pause(self):
        with self.lock:
            if self.state == "running":
                self.state = "paused"
                if self.bot:
                    self.bot.pause_flag = True

    def stop(self):
        with self.lock:
            if self.state != "stopped":
                self.state = "stopping"
                if self.bot:
                    self.bot.stop_flag = True

    def view(self):
        b, live = self.bot, self.state != "stopped"
        stats = dict(b.stats) if b else {}
        prof = self.m.profiles.of(self.emu["id"], self.emu["name"])
        total = dict(prof["stats"])
        run_time = (time.time() if live else getattr(b, "ended", time.time())) - stats["started"] if stats else 0
        if live and stats:                            # finished runs are already in the totals
            for k in COUNTED:
                total[k] = total.get(k, 0) + stats.get(k, 0) - self.banked.get(k, 0)
            total["seconds"] = total.get("seconds", 0) + run_time - self.banked.get("seconds", 0)
        ask = b.question if b and live else None
        if ask:
            picture = ask["picture"]
            if picture is not None:
                picture = "data:image/png;base64," + pack(cv2.resize(picture, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
            ask = {**{k: ask[k] for k in ("id", "text", "kind", "levels", "guess")}, "image": picture}
        return {**self.emu, "profile": prof["id"], "question": ask, "state": self.state, "error": self.error, "done": b.done if b and not live else "",
                "action": b.action if b and live else "",
                "stats": stats, "seconds": run_time, "total": total, "log": list(self.lines)[-120:]}


class Manager:
    def __init__(self, make_device=adb.Device, discover=adb.discover):
        self.make_device, self.discover = make_device, discover
        self.settings = config.Store("settings.json", {"app": {"adb": "", "ld_dir": ""}, "last": []})
        app = self.settings.data["app"]
        app.update({k: app[k] if isinstance(app.get(k), str) else "" for k in ("adb", "ld_dir")})
        self.settings.data["last"] = [{"serial": "", "kind": "Android", **e} for e in self.settings.data["last"]
                                      if isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("id", "name"))]
        self.edits = config.Store("presets.json", {})
        self.edits.data = presets.good_edits(self.edits.data)
        self.profiles = Profiles(self.settings, config.Store("stats.json", {}).data)
        self.workers, self.lock = {}, threading.RLock()
        self.shots, self.ui = {}, {}
        self.update = update.Updater()
        self.current = None                           # the tab that is open: hotkeys act on it
        self.hotkeys = Hotkeys(self.press)
        for emu in self.settings.data.get("last", []):
            self.workers[emu["id"]] = Worker({**emu, "online": False, "running": False}, self)

    # --- emulators
    def scan(self, probe=False, keep=False):
        """keep: the window looks by itself every few seconds, and one bad look must not remove anything."""
        def known():
            return [(w.emu["id"], w.emu["name"], w.emu.get("size")) for w in self.workers.values()]
        s = self.settings.data["app"]
        found = self.discover(s.get("adb", ""), s.get("ld_dir", ""), probe)
        with self.lock:
            before = known()
            for emu in found:
                if emu["id"] in self.workers:
                    self.workers[emu["id"]].emu.update(emu)
                else:
                    self.workers[emu["id"]] = Worker(emu, self)
            ids = {e["id"] for e in found}
            for i, w in list(self.workers.items()):
                if i not in ids:
                    w.emu["online"] = w.emu["running"] = False
                    if w.state == "stopped" and not keep:
                        del self.workers[i]
            self.settings.data["last"] = [w.emu for w in self.workers.values()]
            if known() != before or not keep:
                self.settings.save()
        return found

    def worker(self, wid):
        w = self.workers.get(wid)
        if not w:
            raise ValueError("That emulator is not in the list. Press Refresh on the Emulators page.")
        return w

    def wait(self, seconds=5):
        """Before quitting: lets stopped runs save their totals."""
        end = time.time() + seconds
        for w in list(self.workers.values()):
            if w.thread:
                w.thread.join(max(0, end - time.time()))

    # --- hotkeys and the tray menu
    def set_hotkeys(self, new=None):
        app = self.settings.data["app"]
        saved = app.get("hotkeys") if isinstance(app.get("hotkeys"), dict) else {}
        try:
            self.hotkeys.set({**HOTKEYS, **saved, **(new or {})})
        except ValueError:
            if new:
                raise                                 # shown in the window
            self.hotkeys.set(HOTKEYS)                 # damaged settings must not keep the macro from opening
        app["hotkeys"] = dict(self.hotkeys.keys)
        self.settings.save()

    def press(self, what):
        w = self.workers.get(self.current) or next(iter(self.workers.values()), None)
        if w:
            {"start": w.start, "stop": w.stop, "pause": w.start if w.state == "paused" else w.pause}[what]()

    # --- settings
    def profile(self, wid):
        return config.merge(config.DEFAULTS, self.profiles.of(wid)["settings"])

    def set_profile(self, wid, new):
        self.profiles.of(wid)["settings"] = config.merge(self.profile(wid), new)
        self.settings.save()
        w = self.workers.get(wid)
        if w and w.bot and w.state != "stopped":      # settings apply right away; the village needs a restart
            mode = w.bot.cfg["mode"]
            w.bot.cfg = {**self.profile(wid), "mode": mode}

    def preset_for(self, wid):
        def pick(where):
            prof = self.profile(wid)
            chosen = presets.get(self.edits.data, prof["preset"][where], prof["locked"], prof["space"])
            if not chosen or chosen["village"] != where:
                # Gone, for example a calculated army whose main troop was unticked: the best one of that level.
                old = presets.original(prof["preset"][where]) or {}
                level = old.get("level") if old.get("village") == where else None
                every = presets.all_presets(self.edits.data, prof["locked"], prof["space"])
                chosen = next((p for p in every if p["village"] == where and p["level"] == level), None) or \
                    next(p for p in every if p["id"] == config.DEFAULTS["preset"][where])
            return chosen
        return pick

    def backup_for(self, wid):
        prof = self.profile(wid)
        return presets.backup(self.edits.data, self.preset_for(wid)("home"), prof["armies"]["backup_preset"],
                              prof["locked"], prof["space"])

    def edit_preset(self, pid, edit):
        base = presets.original(pid)
        if not base:
            raise ValueError("Unknown preset")
        if edit is None:
            self.edits.data.pop(pid, None)
        else:
            self.edits.data[pid] = {**self.edits.data.get(pid, {}), **presets.clean_edit(edit, base)}
        self.edits.save()

    def change_profile(self, wid, do, pid="", name="", levels=None):
        w = self.worker(wid)
        self.profiles.change(wid, do, pid, name, w.state != "stopped",
                             [self.profiles.uses.get(i) for i in self.workers if i != wid], levels)

    # --- looking at the screen
    def grab(self, wid):
        img = self.worker(wid).connected().screenshot()
        self.shots[wid] = img
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 82])
        return {"image": "data:image/jpeg;base64," + base64.b64encode(jpg).decode(), "w": img.shape[1],
                "h": img.shape[0]}

    def inspect(self, wid):
        """What the macro sees right now, for finding problems."""
        out = self.grab(wid)
        sc = Screen(self.shots[wid], ui=self.ui.get(wid, 1.0))
        state = classify(sc)
        if state == "village" and sc.ui_size():
            self.ui[wid] = sc.ui_size()
            sc = Screen(self.shots[wid], ui=self.ui[wid])
        out["state"] = state
        out["village"] = village(sc) if state == "village" else None
        out["texts"] = [{"t": t.raw, "x": t.x, "y": t.y, "w": t.w, "h": t.h} for t in sc.texts]
        out["marks"] = [{"t": k, "x": p[0], "y": p[1]} for k, p in sc.bubbles().items()] if state == "village" else []
        if state in ("scouting", "prepare", "battle"):
            xs = sc.cards()
            counts = sc.card_counts(xs)
            out["marks"] += [{"t": f"card x{counts.get(x, '-')}", "x": x, "y": sc.space.y(1000)} for x in xs]
        return out

    def teach(self, wid, name, box):
        if wid not in self.shots:
            raise ValueError("Take a screenshot first")
        self.profiles.taught(wid).save(name, self.shots[wid], box)

    def view(self):
        with self.lock:
            return {"workers": [w.view() for w in self.workers.values()], "profiles": self.profiles.view(),
                    "taught": self.profiles.taught(self.current).have() if self.current in self.workers else [],
                    "teachable": TEACHABLE, "hotkeys_busy": self.hotkeys.failed, "update": self.update.view()}

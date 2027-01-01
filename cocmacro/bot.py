"""One bot plays one emulator: look at the screen, decide, tap, check that it worked."""

import logging
import os
import random
import re
import time

import cv2
import numpy as np

from . import account, battle, walls
from .presets import DARK_FROM
from .adb import DeviceError
from .screens import GEM_WORDS, NEVER, RISKY_WORDS, SAFE_BUTTONS, classify, costs, tap_hint, village
from .vision import Known, Reader, Screen

BUILD_BUTTON = (1815, 975)
CART_EVERY = 10                                  # Builder Base attacks between two looks into the Elixir Cart
LOW_GOLD = 2_000                                         # a search costs 1,800 at most (Town Hall 19)
SAFE_SPOT = {"home": (1850, 650), "builder": (1640, 470), None: (1850, 650)}   # empty forest: deselects things
BOAT_SPOT = {"home": (420, 945), "builder": (1530, 130)}                       # usual place when zoomed out


class Stopped(Exception):
    """The user pressed Stop."""


class TimeUp(Exception):
    """The auto-stop time is over."""


class Stuck(Exception):
    """Could not get to the wanted screen. The run tries again after a restart."""


class WrongArmy(Exception):
    """The troops on the bar are clearly not the chosen army. Nothing was dropped yet."""


class Fatal(Exception):
    """Something only the user can fix."""


SIZES = {}                                       # how big each emulator draws the buttons, also until then
ZOOMS = set()                                    # emulators where the zoom gesture works, until the macro is closed


class Bot:
    def __init__(self, device, cfg, preset_of, taught, log=None, shots_dir=None, clock=time):
        self.dev, self.cfg, self.preset_of, self.taught = device, cfg, preset_of, taught
        self.mine = False                                # the battle on screen was started by the macro
        self.cancels = 0                                 # searches in a row that found nothing
        self.log = log or logging.getLogger("coc")
        device.log = self.log                             # so that what it says about the touch panel lands in the log file
        self.shots_dir, self.clock = shots_dir, clock
        self.ticks = getattr(clock, "monotonic", clock.time)     # does not jump when the PC's clock is changed
        self.began, self.empty = self.ticks(), 0         # empty = tries in a row without a battle
        self.stop_flag = self.pause_flag = False
        self.action = "Starting"
        self.screen, self.known = None, Known()
        self.looks, self.read_before = [0, 0.0], tuple(Reader.spent)      # screenshots and the seconds they took
        self.acts = {"tap": [0, 0.0], "pinch": [0, 0.0]}      # the same for what it does
        self.failures = self.refused = self.backed = 0
        self.seen_at = None
        self.counted = None                              # when the storages were read last, and what was in them
        self.ui, self.zoomed, self.told, self.no_walls, self.wall_fails = 1.0, False, 0, {}, {}
        self.wall_single = False                     # pick only one wall the next time
        self.wall_low = {}                           # (village, resource): the cheapest wall in the Build list that it can pay
        self.since_cart = 0                          # Builder Base attacks since the Elixir Cart was checked
        self.switch_failed = False                       # a saved army could not be loaded at the first try
        self.broke = self.told_broke = False             # there is not enough gold to search for a base
        self.lost = 0                                    # connection problems since the last attack
        self.low = False                                 # a home village without dark elixir, so below Town Hall 7
        self.next_collect, self.collected = {}, lambda: None      # when to collect next, kept between runs
        self.notes = set()
        self.stats = {"started": clock.time(), "attacks": 0, "searches": 0, "walls": 0,
                      "gold": 0, "elixir": 0, "dark": 0, "restarts": 0, "gem_offers_closed": 0, "heroes": None}
        self.most_heroes = 0
        self.backup_of = None                        # gives the second army, set by the manager
        self.on_backup, self.want = False, None      # which army is loaded, and which one to load next
        self.army_short = False
        self.bar, self.loaded_for, self.reloaded = None, None, False     # the troop bar, checked against which army
        self.saved_as = set()                        # names that this run gave to a new saved army
        self.drop_out = 1.05                        # how far from the base troops land, learned from drops that worked
        self.new_slot = False                       # an army link just saved an army in an empty place
        self.listed, self.imported = False, False    # looked through the saved armies; opened the army's link
        self.question, self.questions = None, 0          # waits for an answer in the window
        self.accounts = None                         # which accounts are known, set by the manager
        self.zoom_works = getattr(device, "serial", None) in ZOOMS - {None}      # proven in an earlier run
        self.sizes = SIZES.get(getattr(device, "serial", None), {})      # the button sizes measured in this window size
        self.ui = self.sizes.get("ui", 1.0)
        self.bb_half = {}                            # how wide the platform is in each stage when zoomed all the way out
        self.space_read = False                      # the army space was compared with the game
        self.bonus, self.bonus_at = 0, -999          # gold from the star bonus since the last attack, and when it was counted
        self.bb_seen = set()                         # stages with a saved picture in this run
        self.bb_unsure = set()                       # stages where the zoom could not be confirmed, also with a picture
        self.share = None                            # how well the loaded army fits the plan, when it was checked last
        self.picked = False                          # a saved army that fits was loaded just now
        self.sure = False                            # the chosen army was seen on the army screen
        self.bb_down = []                            # Builder Base: the cards whose troops are out
        self.bb_hero = None                          # and the hero's card, once the hero is out
        self.bb_slots = []                           # and where all cards of this stage are
        self.bb_ready, self.bb_icons = False, None   # Builder Base: army checked, pictures of its cards
        self.waited = self.waiting_since = -999      # when it last had to wait for something
        self.done = ""                               # why the run ended, when nothing went wrong
        self.alert = self.log.warning                # the manager also shows a Windows notification

    def army(self, where):
        return (self.backup_of() if where == "home" and self.on_backup and self.backup_of else None) or \
            self.preset_of(where)

    # ------------------------------------------------------------------ basics
    def check(self):
        while self.pause_flag and not self.stop_flag:
            self.clock.sleep(0.3)
        if self.stop_flag:
            raise Stopped
        if self.time_left() <= 0:
            raise TimeUp

    def time_left(self):
        """Seconds until the auto-stop. Never more than 8 hours after the start, whatever the settings say."""
        return min(self.cfg["stop_after"], 480) * 60 - max(self.clock.time() - self.stats["started"], self.ticks() - self.began)

    def near(self, pt):
        """The point, kept on the screen."""
        w, h = (self.screen.space.w, self.screen.space.h) if self.screen else (99999, 99999)
        x, y = (int(round(v)) for v in pt)
        return max(0, min(w - 1, x)), max(0, min(h - 1, y))

    def pace(self, least=0.0):
        """The pause after every tap in an attack: the game does not take troops faster than that."""
        self.sleep(max(least, self.cfg["drop_ms"] / 1000))

    def sleep(self, seconds):
        end = self.clock.time() + seconds
        while True:
            self.check()
            left = end - self.clock.time()
            if left <= 0:
                return
            self.clock.sleep(min(0.5, left))

    def saw_heroes(self, n):
        """Remembers how many heroes joined. Fewer than before means one is probably upgrading."""
        if n < self.most_heroes and n != self.stats["heroes"]:
            self.log.info("%d of %d heroes joined. The missing one is probably upgrading.", n, self.most_heroes)
        elif n != self.stats["heroes"]:
            self.log.info("%d hero%s joined the attack", n, "" if n == 1 else "es")
        self.most_heroes = max(self.most_heroes, n)
        self.stats["heroes"] = n

    def do(self, text, quiet=False):
        if text != self.action:
            self.action, self.told = text, self.clock.time()
            self.log.log(logging.DEBUG if quiet else logging.INFO, "%s", text)

    def waiting(self, what, sc, state):
        """Never quiet for long: every 15 seconds, says what it waits for and what is on the screen."""
        now = self.clock.time()
        if now - self.waited > 15:
            self.waiting_since = now
        self.waited = now
        if now - self.told < 15:
            return
        words = ", ".join(t.raw for t in sc.texts if len(t.key) > 2)[:200] or "nothing"
        if words != "nothing" or now - self.waiting_since > 4:       # an empty one that just came up is only sliding in
            self.told = now
            self.log.info("Waiting for %s. The screen looks like: %s. Words on it: %s", what, state, words)
        if self.dev.other_app():
            raise Stuck("The game closed")

    def once(self, tag, text):
        if tag not in self.notes:
            self.notes.add(tag)
            self.log.warning("%s", text)

    def shot(self):
        self.check()
        begin = time.perf_counter()
        self.screen = Screen(self.dev.screenshot(), ui=self.ui, known=self.known)
        self.looks[0] += 1
        self.looks[1] += time.perf_counter() - begin
        if self.looks[0] == 60:                          # early, so it is in the log also when the macro runs on
            self.log.info("%s", self.speed())
        self.seen_at = self.clock.time()
        return self.screen

    def recent(self):
        """The last picture if nothing was pressed since and it is less than a second old, else a new one. On a real PC
        a picture takes half a second."""
        self.check()
        fresh = self.screen is not None and self.seen_at is not None and self.clock.time() - self.seen_at < 0.8
        return self.screen if fresh else self.shot()

    def timed(self, what, act, *args):
        self.seen_at = None                              # a tap or a pinch: the last picture is old now
        begin = time.perf_counter()
        try:
            return act(*args)
        finally:
            self.acts[what][0] += 1
            self.acts[what][1] += time.perf_counter() - begin

    def until(self, done, seconds, every=0.2):
        """Looks until done(screen) is true, this many seconds at most. True when it was."""
        end = self.clock.time() + seconds
        while self.clock.time() < end:
            self.sleep(every)
            if done(self.shot()):
                return True
        return False

    def look(self, ok, seconds=1.5):
        """After a tap: a new picture as soon as ok(screen) is true, or the last one after this many seconds."""
        if not self.until(ok, seconds, 0.35):
            self.log.debug("Did not see what was expected after a tap")
        return self.screen

    def press(self, t, seconds):
        """Taps a button that leads to another screen, and waits only until it is gone. False if it was not tapped. The
        picture that shows this is new enough to go on with, see recent()."""
        box = (max(0, t.x - t.h), max(0, t.y - t.h // 2), t.x + t.w + t.h, t.y + t.h * 3 // 2)
        before = self.screen.patch(box).astype(np.int16)
        if not self.tap_text(t):
            return False
        self.until(lambda sc: float(np.abs(sc.patch(box) - before).mean()) > 15, seconds, 0.35)
        return True

    def speed(self):
        """For the log: what looking at the game costs on this PC."""
        n, took = self.looks
        reads, reading = (now - was for now, was in zip(Reader.spent, self.read_before))
        acts = ", ".join(f"a {k} {s / c:.2f} s" for k, (c, s) in self.acts.items() if c)
        ways = self.dev.picture_ways() if hasattr(self.dev, "picture_ways") else ""
        return (f"Speed on this PC: a screenshot takes {took / max(1, n):.2f} s{ways}, reading {reading / max(1, n):.2f} s ({n} screenshots, "
                f"{reads} pieces read by {Reader.engine}){', ' if acts else ''}{acts}")

    def measure(self, sc):
        """Learns how big this emulator draws the game's buttons. Returns the village screen to go on with."""
        if self.sizes.get("window") != (sc.w, sc.h):
            self.sizes = {"window": (sc.w, sc.h), "seen": []}
        seen = self.sizes["seen"]
        ui = sc.ui_size() if len(seen) < 5 else None     # the buttons keep their size, only the measuring is a bit off
        if ui is None:
            return sc
        seen.append(ui)
        ui = sorted(seen)[(len(seen) - 1) // 2]
        if abs(ui - self.ui) < 0.03:
            return sc
        self.ui = ui
        self.sizes["ui"] = ui                            # the next start begins with it
        if getattr(self.dev, "serial", None):
            SIZES[self.dev.serial] = self.sizes
        self.log.debug("Button size: %.2f", ui)
        return self.shot()

    def bar_shot(self):
        """A look at a battle, with the button size corrected if the troop bar shows that it was measured wrong."""
        sc = self.shot()
        if self.sizes.get("window") == (sc.w, sc.h) and self.sizes["seen"]:
            return sc                                    # measured in the village, and the buttons never change their size
        ui = sc.bar_size()
        if ui:
            self.log.info("The troop bar shows a button size of %.2f, not %.2f", ui, self.ui)
            self.ui, self.sizes = ui, {}                 # only about right, so the next village measures it again
            self.screen = sc = Screen(sc.img, ui=ui, known=self.known)
        return sc

    def tap(self, pt, closing=False):
        """Every single tap goes through here. The resource list at the top right is off limits
        because its + buttons open the gem shop."""
        self.check()
        sp = self.screen.space
        if not closing and sp.in_list(*pt):
            self.log.debug("Blocked a tap on the resource list")
            return False
        self.timed("tap", self.dev.tap, *self.near(pt))
        return True

    def tap_ref(self, x, y, anchor=None):
        return self.tap(self.screen.space.pt(x, y, anchor))

    def tap_text(self, t):
        if t.key in NEVER:                           # clears an obstacle or costs something
            self.log.warning('Did not press "%s"', t.raw)
            return False
        return self.tap((t.cx, t.cy))

    def confirm(self, text, picture, kind="yesno", levels=(), guess=None, done=lambda: None):
        """Asks something in the macro's window and waits for the answer. `done` answers it another way, for
        example by a change on the Attacks page. kind: yesno, level, army or attacks."""
        self.questions += 1
        self.question = {"id": self.questions, "text": text, "picture": picture, "kind": kind, "levels": list(levels),
                         "guess": guess, "answer": None}
        self.do("Waiting for your answer")
        self.alert(text)
        try:
            while self.question["answer"] is None:
                self.sleep(1)
                other = done()
                if other:
                    return other
            return self.question["answer"]
        finally:
            self.question = None

    def save_shot(self, tag, sc=None):
        """Keeps the last 40 confusing screens so they can be looked at later."""
        if not self.shots_dir or (sc or self.screen) is None:
            return
        try:
            self._save_shot(tag, sc or self.screen)
        except OSError as e:                             # one is open in a viewer, or the disk is full
            self.once("shots", f"Could not save a picture of the screen: {e}")

    def _save_shot(self, tag, sc):
        os.makedirs(self.shots_dir, exist_ok=True)
        old = sorted(os.listdir(self.shots_dir))
        for f in old[:-39]:
            os.remove(os.path.join(self.shots_dir, f))
        name = f"{int(self.clock.time())}-{tag}.jpg"
        with open(os.path.join(self.shots_dir, name), "wb") as fh:
            fh.write(cv2.imencode(".jpg", sc.img)[1].tobytes())

    # ------------------------------------------------------------------ popups and getting home
    def close_window(self, sc):
        x = sc.close_button()
        t = None if x else sc.find("Cancel", "No", "Close", "Later", "No thanks", "Not now")
        if x:
            self.tap(x, closing=True)
        elif t:
            self.tap_text(t)
        else:
            self.back()
        self.sleep(0.4)

    def back(self):
        self.backed, self.seen_at = self.clock.time(), None
        self.dev.back()

    def handle(self, state, sc, tries=0):
        """Deals with any screen that is in the way."""
        if state in ("dialog", "window", "unknown", "chest", "results", "gem_offer") and self.dev.other_app():
            self.log.info("Another app is in front, so nothing is pressed. Going back to the game.")
            self.dev.start_game()
            self.sleep(8)
        elif state == "exit":
            self.log.info("The game asked if you want to quit. Pressed Cancel.")
            t = sc.find("Cancel", "No")
            self.tap_text(t) if t else self.dev.back()
            self.sleep(0.5)
        elif state in ("wall_question", "builder_menu", "attack_menu", "army", "build_panel", "window"):
            self.close_window(sc)
        elif state == "gem_offer":
            self.stats["gem_offers_closed"] += 1
            self.log.info("Closed a gem or shop offer without buying")
            self.close_window(sc)
        elif state == "update":
            raise Fatal("The game needs an update. Update it in the Play Store, then press Start.")
        elif state == "maintenance":
            self.do("Waiting: the game is down for maintenance")
            self.log.info("Maintenance break. Checking again in 10 minutes.")
            self.sleep(600)
            self.restart_game("maintenance", count=False)
        elif state == "break":
            self.do("Waiting: the game asks for a break")
            self.log.info("The game asks for a break. Waiting 10 minutes.")
            self.sleep(600)
            self.restart_game("break", count=False)
        elif state == "other_device":
            minutes = self.cfg["safety"]["other_device_wait"]
            self.do(f"Waiting {minutes} min: you are playing on another device")
            self.log.info("Someone opened this account on another device. Waiting %d min.", minutes)
            self.sleep(minutes * 60)
            sc = self.shot()
            t = sc.find("Reload", "Reload game", "Try again")
            self.tap_text(t) if t else self.restart_game("other device", count=False)
            self.sleep(8)
        elif state == "reload":
            t = sc.find("Try again", "Reload game", "Reload")
            self.log.info("Connection lost or idle. Reloading.")
            self.tap_text(t) if t else self.restart_game("reload", count=False)
            self.sleep(8)
        elif state == "under_attack":
            self.do("Waiting: your village is being attacked")
            self.sleep(20)
        elif state == "chest":
            self.do("Opening a chest")
            spots, hint = [(960, 560), (960, 420), (1180, 620), (740, 620)], tap_hint(sc)
            if hint and tries % 2 == 0 and ("continue" in hint.key or "close" in hint.key or "anywhere" in hint.key):
                self.tap_text(hint)
            else:
                self.tap_ref(*spots[tries % 4], "c")
            self.sleep(0.6)
        elif state == "results":
            t = sc.find("Claim Reward", "Return Home") or sc.find("Return", "Home", box=sc.space.box(560, 700, 800, 380))
            if t:
                self.tap_text(t)
            self.sleep(0.8)
        elif state in ("prepare", "battle") and not self.mine:
            self.do("Waiting: a battle is running that the macro did not start")
            self.once("not-mine", "A battle is running that the macro did not start, so it is left alone until it ends")
            self.sleep(10)
        elif state in ("scouting", "prepare", "battle"):
            battle.leave(self, sc)
        elif state == "loading":
            self.sleep(0.4)
        elif state == "dialog":
            if sc.says("star bonus") and self.clock.time() - self.bonus_at > 30:      # not again if Okay was missed
                self.bonus_at, got = self.clock.time(), battle.star_bonus(self, sc)
                for r, n in got.items():
                    self.stats[r] += n
                self.bonus += got.get("gold", 0)
                if any(got.values()):
                    self.log.info("Star bonus: %s", ", ".join(f"+{n:,} {'dark elixir' if r == 'dark' else r}" for r, n in got.items() if n))
            self.press_safe(sc)
        else:
            self.unknown(sc, tries)

    def press_safe(self, sc):
        if sc.says(*RISKY_WORDS):
            self.close_window(sc)
            return
        t = sc.find(*SAFE_BUTTONS, box=sc.space.box(330, 380, 1260, 660, "cc"))
        if t and self.clock.time() - self.backed < 15:   # Back can open the quit question, and its title can be missed
            self.backed = 0
            no = sc.find("Cancel", "No")
            self.tap_text(no) if no else self.dev.back()
            self.sleep(0.5)
            return
        if t and costs(sc, t):
            self.log.info('Closed a window because its "%s" button shows a price', t.raw)
            t = None
        if t:
            self.tap_text(t)
            self.sleep(0.5)
        else:
            self.close_window(sc)

    def unknown(self, sc, tries):
        """Gentle first, rougher later: wait, tap empty forest (talking characters), Back, restart. Never the
        middle of the screen, because a building or a wall may be there."""
        if tries in (1, 4) and not self.dev.game_in_front():
            self.log.info("The game is not open. Starting it.")
            self.dev.start_game()
            self.sleep(12)
        elif tries < 3:
            self.until(lambda new: classify(new) != "unknown", 1.5)
        elif tries % 3 == 0:
            self.tap_ref(*SAFE_SPOT[None])
            self.sleep(1)
        elif tries % 3 == 1:
            self.back()
            self.sleep(1)
        else:
            self.sleep(2)

    def go_village(self, timeout=100):
        """Gets back to a village from anywhere. Returns 'home', 'builder' or None (not sure)."""
        start, tries, last = self.clock.time(), 0, None
        while self.clock.time() - start < timeout:
            sc = self.recent()
            state = classify(sc)
            if state == "village":
                self.mine = False
                return self.which(self.measure(sc))
            self.zoomed = False
            if state in ("unknown", "loading"):
                self.waiting("your village", sc, state)
            if state in ("maintenance", "break", "other_device", "under_attack") or \
                    state in ("prepare", "battle") and not self.mine:
                self.handle(state, sc)
                start = self.clock.time()            # waiting is not being stuck
                continue
            tries = tries + 1 if state == last else 0
            last = state
            self.do("Closing a popup" if state not in ("unknown", "loading") else "Looking for the village")
            if tries in (4, 14):
                self.save_shot(state)
            if tries > 5 and state in ("window", "dialog", "gem_offer", "exit"):
                self.back()                      # its button does nothing: try the Back key
                self.sleep(1)
                continue
            self.handle(state, sc, tries)
        self.save_shot("stuck")
        raise Stuck(f"Could not get back to the village (last screen: {last})")

    def which(self, sc):
        """Which village this is: 'home', 'builder' or None (not sure). By the hall at the top left if it was seen
        before, and by the resource list. When the two do not agree, it is not sure."""
        listed = village(sc)
        if listed == "builder" and self.low:
            listed = "home"
        hall = self.accounts.village_of(account.hall_picture(sc)) if self.accounts else None
        return None if hall and listed and hall != listed else hall or listed

    def cancel_search(self, sc, since):
        """Presses Cancel when a search has found nothing for a minute. True if it was pressed: search again then."""
        if self.clock.time() - since < battle.SEARCH_LIMIT or not sc.says("searching for"):
            return False
        t = sc.find("Cancel")
        if not t or sc.says(*GEM_WORDS):
            return False
        if self.cancels >= 5:
            raise Stuck("Five searches in a row found no match")
        self.cancels += 1
        self.log.info("No match after a minute. Cancelling and searching again")
        self.mine = False
        self.press(t, 3)
        return True

    def restart_game(self, why, count=True):
        if count:
            self.failures += 1
            limit = self.cfg["safety"]["max_failures"]
            if self.failures > limit:
                raise Fatal(f"Stopped after {limit} failed restarts in a row ({why}). Check that the game is in English.")
            self.log.warning("Restarting the game (%d of %d): %s", self.failures, limit, why)
        self.stats["restarts"] += 1
        self.zoomed = False
        self.dev.stop_game()
        self.sleep(2)
        self.dev.start_game()
        self.started()

    def started(self):
        """Waits until the game shows something that can be read, 20 seconds at most."""
        end = self.clock.time() + 20
        self.sleep(4)
        while self.clock.time() < end and classify(self.shot()) == "unknown":
            self.sleep(1)

    def recovered(self):
        self.failures = self.lost = 0

    # ------------------------------------------------------------------ village chores
    def zoom_out_battle(self, stage):
        """All the way out before troops are dropped. The game moves the view itself when a battle opens and ignores
        fingers meanwhile. It counts when the view stands still and the whole platform is on the screen, as small as before."""
        def seen():
            self.sleep(0.25)
            img = self.shot().img
            return cv2.resize(img[:int(img.shape[0] * 0.8)], (96, 54), interpolation=cv2.INTER_AREA).astype(np.int16)
        was, still = seen(), 0
        for _ in range(4):                               # until the game's own movement is over
            now = seen()
            calm, was = float(np.abs(now - was).mean()) < 4, now
            if calm:
                break
        end, n = self.clock.time() + 30, -1              # the game gives about a minute before a battle starts by itself
        while self.clock.time() < end:
            n += 1
            self.dev.gentle = n % 4 > 1                  # two quick ones, two slow ones: the game misses a finger now and then
            if not self.timed("pinch", self.dev.zoom_out, 1):
                self.dev.gentle = False
                self.zoom_out()                          # says what to do by hand
                return
            now = seen()
            still = still + 1 if float(np.abs(now - was).mean()) < 4 else 0
            was = now
            floor = battle.floor(self.screen) if still else None
            if floor:
                half = floor[2] / self.screen.space.map
                least = self.bb_half.get(stage)
                if half < max(725, least * 1.08 if least else 760):    # measured 625 to 701 when all the way out
                    self.bb_half[stage] = min(half, least or half)
                    self.dev.gentle = False
                    self.log.debug("Zoomed out after %d pinches, the platform is %d wide", n + 1, 2 * half)
                    return
            if floor and still >= 8:                     # the whole platform is on the screen, and it does not get smaller
                break
        self.dev.gentle = False
        self.log.info("Not sure that it is zoomed all the way out")
        if not battle.floor(self.screen):
            self.once("battle-zoom", "Could not zoom out in a battle. In LDPlayer, hold Ctrl and scroll down once.")
        if stage not in self.bb_unsure:
            self.bb_unsure.add(stage)
            self.save_shot(f"builder-zoom-{stage}")

    def zoom_out(self, quick=False):
        """All the way out: pinches until the picture stops changing. quick = two pinches without looking, once
        it is proven that the game reacts to them. Each pinch covers the whole zoom range."""
        def small():
            self.sleep(0.3)
            return cv2.resize(self.shot().img, (96, 54), interpolation=cv2.INTER_AREA).astype(np.int16)

        def moved(a, b):
            return float(np.abs(a - b).mean()) >= 5

        def until_still(was):
            """The last picture, and if anything moved. None if the gesture could not be sent."""
            any_move = False
            for _ in range(6):
                if not self.timed("pinch", self.dev.zoom_out, 2):
                    return None, False
                now = small()
                if not moved(now, was):
                    return now, any_move
                was, any_move = now, True
            return was, any_move
        if quick and self.zoom_works:
            self.timed("pinch", self.dev.zoom_out, 2)
            return True
        while True:
            now, any_move = until_still(small())
            if now is None:
                break
            if not any_move and not self.zoom_works:     # already at the limit, or the game ignores the gesture?
                self.dev.zoom_in()
                near = small()
                until_still(near)                        # and all the way out again
                if not moved(near, now):
                    if self.dev.other_zoom():
                        continue
                    break
            if not self.zoom_works:
                self.log.info("Zoomed all the way out")
            self.zoom_works = True
            ZOOMS.add(getattr(self.dev, "serial", None))
            return True
        self.once("zoom", "Could not zoom out: the game does not react to the zoom gesture. Zoom out once by hand "
                          "(LDPlayer: hold Ctrl and scroll down).")
        return False

    def village_zoom(self):
        """Once after each arrival in a village."""
        if not self.zoomed:
            self.zoomed = True
            self.zoom_out(quick=True)

    def resources(self, where, sc=None):
        """{'gold': n, 'elixir': n, 'dark': n}. Read twice, because the numbers count up."""
        prev = None
        for _ in range(3):
            sc = sc or (self.shot() if prev is not None else self.recent())
            s, now = sc.space.s, {}
            for y, v in sc.numbers(sc.space.box(1590, 20, 260, 240, "r")):
                name = "gold" if y < 80 * s else "elixir" if y < 140 * s else "dark" if y < 205 * s else None
                if name and not (name == "dark" and (where == "builder" or self.low)):
                    now.setdefault(name, v)
            if now == prev:
                break
            prev, sc = now, None
            self.sleep(0.1)
        return prev or {}

    def free_builders(self, sc):
        """The first of the counters above the Build button (the second one is for the laboratory helpers)."""
        area = sc.space.box(1715, 825, 195, 85, "r")
        for grow in (1.5, 2.0, 1.0):
            for t in sorted(sc.region(area, max(grow, grow * 1080 / sc.h)), key=lambda t: t.x):
                m = re.search(r"([\dOo])\s*[/|l1I]\s*(\d)", t.raw)
                if m and t.x < sc.space.x(1800):
                    return int(m.group(1).replace("O", "0").replace("o", "0"))
        return None

    def collect(self, where):
        self.do("Collecting resources")
        self.village_zoom()
        def in_the_way(spot):
            """A button that must never be pressed is where the bubble is: the last tap selected something."""
            sc, d = self.recent(), int(230 * self.screen.space.s)
            x, y = spot
            return any(t.key in NEVER for t in sc.near((max(0, x - d), max(0, y - d), min(sc.w, x + d), min(sc.h, y + d))))
        spots = self.recent().bubbles()
        for spot in spots.values():
            if in_the_way(spot):                         # let go of it first
                self.tap_ref(*SAFE_SPOT[where])
                self.sleep(0.8)
                if in_the_way(spot):
                    break
            self.tap(spot)
            self.sleep(0.3)
        extras = {"home": (("loot_cart", "Collect"),),
                  "builder": (("elixir_cart", "Collect"), ("clock_tower", "Boost"))}[where]
        for name, button in extras:
            self.use_extra(name, button)
        self.since_cart = 0
        self.tap_ref(*SAFE_SPOT[where])
        hours = random.uniform(0, 2) + self.cfg["collect_hours"]
        self.next_collect[where] = self.clock.time() + hours * 3600
        self.collected()
        self.log.info("Collectors checked. Next time in %.1f hours.", hours)
        if spots:
            self.log.info("Collected %s", ", ".join(k if k != "dark" else "dark elixir" for k in spots))
        self.go_village()

    def find_gold(self, where):
        """The game wanted gems for a search: empties the collectors, and waits for them when that brings nothing."""
        before = self.resources(where).get("gold", 0)
        self.log.info("Not enough gold to search for a base, so the collectors are emptied")
        self.collect(where)
        if self.resources(where).get("gold", 0) > before:
            return
        if not self.told_broke:
            self.told_broke = True
            self.alert("There is no gold to search for a base, and the collectors are empty. Trying again every 5 minutes.")
        self.do("Waiting 5 minutes: no gold to search for a base")
        self.sleep(300)

    def use_extra(self, name, button):
        """Taps something the macro knows by its picture, then its free button. Never a button with gems on it."""
        spot = self.taught.find(name, self.recent())
        if not spot:
            if name == "elixir_cart":
                self.log.info("The Elixir Cart was not found")
                self.save_shot("no-cart")
            return
        self.tap(spot)
        self.sleep(1.2)
        sc = self.shot()
        t, s = sc.find(button), sc.space.s
        cart = name == "elixir_cart" and sc.find("Defense Rewards")
        if cart and not t:                               # a lone button is easily missed, so look at it up close
            sc.add(sc.region((int(cart.cx + 200 * s), int(cart.cy - 30 * s), int(cart.cx + 660 * s), int(cart.cy + 120 * s))))
            t = sc.find(button)
        if not t or sc.says("gems"):
            if name == "elixir_cart":
                self.log.info("The Elixir Cart had no Collect button")
                self.save_shot("cart")
            return
        around = (int(t.cx - 58 * s), int(t.y - 105 * s), int(t.cx + 58 * s), int(t.y - 2 * s))
        priced = any(ch.isdigit() for n in sc.region(around, max(1.5, 1620 / sc.h)) for ch in n.raw)
        if priced or not cart and sc.price_colour(around) == "gems":          # a gem price always has a number
            self.log.info("Skipped the %s button because it shows gems", button)
            return
        waits = battle.cart_elixir(sc) if name == "elixir_cart" else None
        self.tap_text(t)
        self.sleep(1.0)
        if name == "elixir_cart":
            left = battle.cart_elixir(self.shot())       # with full storages some of it stays in the cart
            took = max(0, (waits or 0) - (left or 0))
            self.stats["elixir"] += took
            if took:
                self.log.info("Collected %s elixir from the Elixir Cart", f"{took:,}")
            self.go_village()

    def level_of_home(self):
        """The Town Hall, or 0 when nobody said it yet."""
        return self.preset_of("home")["level"] if self.cfg["setup_done"] else 0

    def battle_menu(self):
        """What the Battle button opens: 'attack_menu' at home, 'builder_menu' in the Builder Base, or None."""
        for _ in range(2):
            battle.open_menu(self)
            for _ in range(4):
                state = classify(self.shot())
                if state in ("attack_menu", "builder_menu"):
                    self.go_village()
                    return state
                self.sleep(0.4)
            self.go_village()
        return None

    def travel(self, to, here=None):
        """Makes sure that the game is in this village, and sails there if it is not. True when there. here = the
        village it is in, if that is known for sure."""
        if here is None:
            self.low = False
            here = self.locate(to)
        else:
            self.go_village()
            self.village_zoom()
        if here == to:
            return True
        return self.sail(here, to)

    def locate(self, to):
        """Which village this is. If the screen does not say it, the Battle button does: its menu is another one in
        each village."""
        here = self.go_village()
        self.village_zoom()
        for _ in range(2):
            if here not in (to, None):
                self.sleep(1)
                here = self.go_village()
        if here == "builder" and (to == "home" or self.level_of_home() < DARK_FROM) and self.battle_menu() == "attack_menu":
            here, self.low = "home", True                # no dark elixir yet, so its resource list looks the same
        if here is None:
            here = {"attack_menu": "home", "builder_menu": "builder"}.get(self.battle_menu())
            self.low = here == "home" and village(self.screen) == "builder"
            if here and self.accounts:                   # the hall was once saved for the wrong village
                self.accounts.not_the("builder" if here == "home" else "home", account.hall_picture(self.screen))
        if here is None:
            self.save_shot("which-village")
            raise Fatal("Could not tell if this is the home village or the Builder Base. Go to the right one by hand, then press Start.")
        return here

    def sail(self, here, to):
        """Taps the boat. True when the other village is there."""
        self.log.info("The game is in the %s", "home village" if here == "home" else "Builder Base")
        self.do("Sailing to the Builder Base" if to == "builder" else "Sailing home")
        name = "boat_" + here
        pans = [None, ((1250, 300), (650, 750)), ((650, 750), (1250, 300)), ((650, 750), (1250, 300)),
                ((650, 300), (1250, 750)), ((1250, 750), (650, 300))]
        if not self.taught.knows(name):
            pans = pans[:1]                              # nothing to look for, so do not drag the village around
        for pan in pans:
            sc = self.shot()
            if classify(sc) != "village":
                self.go_village()
                sc = self.shot()
            if pan:
                self.dev.swipe(sc.space.pt(*pan[0], "c"), sc.space.pt(*pan[1], "c"), 600)
                self.sleep(0.8)
                sc = self.shot()
            spot = self.taught.find(name, sc)
            if spot is None and pan is None:
                spot = sc.space.pt(*BOAT_SPOT[here])
            if spot is None:
                continue
            hall = account.hall_picture(sc)
            self.tap(spot)
            end, same = self.clock.time() + 14, 0
            while self.clock.time() < end and same < 3:
                self.sleep(1.2)
                sc = self.shot()
                state = classify(sc)
                if state == "village":
                    if self.which(sc) == to:
                        return True
                    if account.same_hall(hall, account.hall_picture(sc)):
                        same += 1                        # still here: the boat was not hit
                        continue
                    menu = self.battle_menu()
                    if menu == ("attack_menu" if to == "home" else "builder_menu"):
                        self.low = to == "home" and village(self.screen) == "builder"
                        return True
                elif state not in ("unknown", "loading"):
                    self.handle(state, sc)
        self.once("boat", "Could not find the boat. Teach it on the Teach page so the macro can switch villages.")
        return False

    # ------------------------------------------------------------------ the main loop
    def is_full(self, where, res, gained, before):
        """Full when the amount you set is reached, or when loot came in but the storage did not grow."""
        if self.cfg["attack_full"]:
            return False
        caps = self.cfg["full"][where]
        names = ["gold", "elixir"] + (["dark"] if where == "home" and not self.low else [])
        out, bars = [], [self.screen.storage_share(i) for i in range(len(names))]
        for n, share in zip(names, bars):
            if share is not None and n in res:           # read right after the resources, on the same screen
                out.append(share >= 0.985)
            elif caps.get(n):
                out.append(res.get(n, 0) >= caps[n])
            elif n != "dark" and n in res and any(b is not None for b in bars[:2]):
                out.append(False)                        # the other bar is seen, so this one is nearly empty
            elif where == "builder":                     # attacks only bring gold there, and a lost one brings none
                out.append(res[n] <= before[n] if n == "gold" and gained.get(n, 0) > 0 and n in res and n in before else None)
            elif n in res and n in before and gained.get(n, 0) > (300 if n == "dark" else 5000):
                out.append(res[n] - before[n] < 0.1 * gained[n])
            else:
                out.append(None)
        if all(v is None for v in out):
            return None
        return all(v for v in out if v is not None)

    def walls_done(self, where):
        """True when the Build list had no walls two times in a row: all of them are maxed."""
        return self.no_walls.get(where, 0) >= 2

    def round(self, where):
        """Collect, walls, one attack. Returns True if the storages are full."""
        cfg = self.cfg
        if self.go_village() == where:
            self.village_zoom()
        due = self.next_collect.get(where, 0)
        if self.clock.time() >= due or due - self.clock.time() > (cfg["collect_hours"] + 2) * 3600:
            self.collect(where)
            self.counted = None
        elif where == "builder" and self.since_cart >= CART_EVERY:
            self.do("Checking the Elixir Cart")
            self.village_zoom()
            self.use_extra("elixir_cart", "Collect")
            self.since_cart, self.counted = 0, None
        if self.go_village() not in (where, None) and not self.travel(where):
            raise Fatal("The game is in the other village and the boat was not found.")
        counted, self.counted = self.counted, None       # right after an attack they are known already
        res = counted[1] if counted and self.clock.time() - counted[0] < 15 else self.resources(where)
        if cfg["walls"][where] and not self.walls_done(where) and walls.upgrade(self, where, res):
            self.go_village()
            res = self.resources(where)
            self.full_hits = 0
        if where == "home" and cfg["attack"][where] and res.get("gold", LOW_GOLD) < LOW_GOLD:
            self.log.info("Too little gold to search for a base, so the collectors are emptied")
            self.collect(where)
            res = self.resources(where)
        # Known to be full before attacking (from the bars or the amounts you set).
        if self.is_full(where, res, {}, {}):
            return True
        if not cfg["attack"][where]:
            return False
        if self.time_left() < 300:
            raise TimeUp                             # no time left for a whole attack
        attack = battle.home_attack if where == "home" else battle.builder_attack
        self.bonus = 0
        self.broke = False
        gained = attack(self, self.army(where))
        self.go_village()
        if gained is None and self.broke:
            self.empty = 0
            self.find_gold(where)
            return False
        if gained is None:
            self.empty += 1
            if self.empty >= 3:
                self.empty = 0
                raise Stuck("No battle started 3 times in a row")
            return False
        self.empty = 0
        self.recovered()
        if where == "home":
            share = cfg["safety"]["bad_share"]
            self.bad = self.bad + 1 if gained["worth"] < share / 100 else 0
            limit = cfg["safety"]["max_bad"]
            if limit and self.bad > limit:
                why = f"{self.bad} attacks in a row took less than {share}% of the loot"
                if self.on_backup or not (self.backup_of and self.backup_of()):
                    raise Fatal(f"Stopped: {why}{' with the backup army too' if self.on_backup else ''}. "
                                "Check that the right army is loaded.")
                self.bad, self.want = 0, "backup"
                self.alert(f"{why}, so the macro switches to your backup army.")
        after = self.resources(where)
        self.counted = (self.clock.time(), after)
        if where == "builder":
            self.since_cart += 1
            if "gold" not in gained:                     # the result screen could not be read
                gained = {"gold": max(0, after.get("gold", 0) - res.get("gold", 0) - self.bonus)}
            self.stats["gold"] += gained["gold"]
            self.log.info("Builder Base attack %d done. Gold +%s", self.stats["attacks"], f"{gained['gold']:,}")
        # Two attacks in a row that did not fill anything mean the storages are full.
        self.full_hits = self.full_hits + 1 if self.is_full(where, after, gained, res) else 0
        return self.full_hits >= 2

    def open_emulator(self):
        """Connects. An LDPlayer copy that is closed gets opened first. Gives up with the reason, never hangs."""
        def reason():
            """Why it is not ready yet, or "" when it is."""
            try:
                self.dev.connect()
                return "" if self.dev.booted() else "Android inside LDPlayer did not finish starting."
            except DeviceError as e:
                return str(e)
        self.check()
        why = reason()
        if not why:
            return
        for restart in (False, True):
            self.check()
            did = self.dev.launch(restart)
            if not did:
                raise DeviceError(why)
            what, seconds = did
            self.do(what)
            end = self.clock.time() + seconds
            while self.clock.time() < end:
                self.sleep(4)
                why = reason()
                if not why:
                    self.sleep(8)
                    return
            self.log.warning("%s", self.dev.report())
            if seconds > 45 or "Allow USB" in why:       # already opened fresh, or it only needs a tap from you
                break
        raise Fatal(f"Could not connect to LDPlayer. {why}")

    def run(self):
        """Plays one village only. The two are never mixed in one session."""
        where, self.full_hits, self.bad = self.cfg["mode"], 0, 0
        if where == "home":
            self.want = "main"                       # whatever army is in the game now, start with the chosen one
        self.open_emulator()
        self.log.info("Started in %s mode", "Home Village" if where == "home" else "Builder Base")
        arrived = opened = False
        problem = None                                   # what went wrong in the last round
        while True:
            try:
                last, problem = problem, None
                if isinstance(last, Stuck):
                    self.restart_game(str(last))
                elif last:
                    self.sleep(20)
                    self.open_emulator()
                if not opened:
                    if not self.dev.game_in_front():
                        self.do("Opening the game")
                        self.dev.start_game()
                        self.started()
                    opened = True
                if not arrived:
                    if not self.travel(where):
                        raise Fatal("Could not switch villages. Sail there by hand or teach the boat on the Teach page.")
                    arrived = True
                account.check(self, where)
                full = self.round(where)
                if full and (not self.cfg["walls"][where] or self.walls_done(where)):
                    self.do("Finished: storages are full")
                    self.done = (f"Finished: your storages are full and {'no walls to upgrade were found' if self.cfg['walls'][where] else 'wall upgrades are off'}. "
                                 "To attack anyway, turn on Attack with full storages.")
                    self.log.info("%s", self.done)
                    return
                if full or not self.cfg["attack"][where]:
                    self.recovered()
                    self.do("Waiting 5 minutes: " + ("storages are full" if full else "attacks are off"))
                    self.sleep(300)
            except TimeUp:
                hours = f"{self.cfg['stop_after'] / 60:g}"
                self.do(f"Finished: the auto-stop of {hours} hours was reached")
                self.done = self.action + "."
                self.log.info("The auto-stop of %s hours was reached, so the macro stops here. The game stays open.", hours)
                return
            except Stuck as e:                           # handled above, where a second problem is caught too
                problem, arrived = e, False
            except DeviceError as e:
                self.lost += 1
                if self.lost > (15 if opened else 3):    # five minutes, or one when it never worked
                    raise Fatal(str(e)) from e
                self.log.warning("Emulator problem: %s Trying again in 20 s.", e)
                problem = e

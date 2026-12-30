"""Hours of pretend farming in a few minutes, with everything going wrong now and then. Not part of the test run:

    python tests/long_run.py [home|builder] [hours] [seed] [trouble]

The words on the screen come straight from the drawing, so only finding and deciding is tested, not the text reader."""

import collections
import logging
import os
import random
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [here, os.path.dirname(here)]

from cocmacro import config, presets, vision  # noqa: E402
from cocmacro.adb import DeviceError  # noqa: E402
from cocmacro.bot import Bot, Fatal, Stopped  # noqa: E402
from fakegame import Clock, FakeGame  # noqa: E402

POPUPS = ["raided", "daily", "offer", "gems", "news", "star", "pack", "gemchest", "talk", "reload", "device"]


class Chaos(FakeGame):
    """The pretend game on a bad day."""

    def __init__(self, clock, luck, trouble=1.0, **k):
        super().__init__(clock, **k)
        self.luck, self.trouble, self.seen = luck, trouble, collections.Counter()
        self.trees = True
        self.blind = self.offline = self.frozen = 0
        self.next_popup = self.next_blind = self.next_offline = self.next_frozen = self.next_wrong = self.next_kick = 0
        self.right = list(self.army)

    def later(self, minutes):
        return self.clock.time() + self.luck.expovariate(1 / (minutes * 60 / self.trouble))

    def due(self, name, minutes):
        """True now and then, on average every so many minutes."""
        at = getattr(self, "next_" + name) or self.later(minutes)
        fire = self.clock.time() >= at
        setattr(self, "next_" + name, self.later(minutes) if fire else at)
        self.seen[name] += fire
        return fire

    def screenshot(self):
        now = self.clock.time()
        if self.state == "village" and not self.popups and self.due("popup", 12):
            self.popups.append(self.luck.choice(POPUPS))
            self.pack = 0
        if self.due("blind", 25):
            self.blind = now + self.luck.uniform(1, 20)
        if self.due("offline", 90):
            self.offline = now + self.luck.uniform(1, 60)
        if self.due("frozen", 120):
            self.frozen = now + self.luck.uniform(20, 200)
        if self.due("kick", 100) and self.state != "closed":         # the game crashes or loads again
            self.stop_game() if self.luck.random() < 0.5 else self.start_game()
        if self.state == "village" and self.due("wrong", 200):       # somebody changed the army by hand
            self.army = [(5, "t"), (9, "t"), (None, "h"), (7, "p")]
        if self.luck.random() < 0.01:
            self.builders = self.luck.choice([0, 0, 1, 2])
            self.full_bubbles = self.luck.random() < 0.5
        if now < self.offline:
            self.clock.now += 1
            raise DeviceError("emulator-5554 is offline.")
        im = super().screenshot()
        if now < self.blind:
            keep = self.luck.random()
            self.words = [t for t in self.words if self.luck.random() < keep]
        return im

    def start_base(self):
        r = self.luck
        self.bases = [{"gold": int(r.lognormvariate(13.6, 0.7)), "elixir": int(r.lognormvariate(13.6, 0.7)),
                       "dark": int(r.lognormvariate(8.8, 0.8))}]
        super().start_base()

    def tap(self, x, y):
        if self.clock.time() < self.offline:
            raise DeviceError("emulator-5554 is offline.")
        if self.clock.time() >= self.frozen:                 # a frozen game ignores taps
            super().tap(x, y)

    def back(self):
        if self.clock.time() >= self.frozen:
            super().back()

    def stop_game(self):
        self.frozen = 0
        super().stop_game()


def know_the_words(game):
    """The reader sees what was drawn."""
    def words(self):
        if not hasattr(self, "drawn"):
            self.drawn = list(game.words)
        return [vision.Text(t, x0, y0, x1 - x0, y1 - y0, 1.0) for t, x0, y0, x1, y1, _ in self.drawn]

    def texts(self):
        if self._texts is None:
            self._texts = words(self)
        return self._texts

    def region(self, box, scale=1.0):
        return [t for t in words(self) if box[0] <= t.cx <= box[2] and box[1] <= t.cy <= box[3]]
    init = vision.Screen.__init__

    def start(self, *a, **k):
        init(self, *a, **k)
        self.drawn = list(game.words)
    vision.Screen.__init__, vision.Screen.texts, vision.Screen.region = start, property(texts), region


def play(where="home", hours=8, seed=1, trouble=1.0, log=None, game_args=None, **settings):
    """One session, started again by its owner after every stop that has a good reason. Returns (game, bot, stops)."""
    luck, clock = random.Random(seed), Clock()
    random.seed(seed)
    game = Chaos(clock, luck, trouble, **{"place": where, "cap": 60_000_000, "gold": 4_000_000, "elixir": 4_000_000,
                                          "walls": ((1_500_000, 300), (2_000_000, 300)), **(game_args or {})})
    know_the_words(game)
    cfg = config.merge(config.DEFAULTS, {"mode": where, "stop_after": 480, **settings})
    log = log or logging.getLogger("long")
    stops, end, folder = [], clock.time() + hours * 3600, tempfile.mkdtemp()
    total = collections.Counter()
    while clock.time() < end:
        taught = vision.Taught(folder)
        bot = Bot(game, cfg, lambda w: presets.get({}, cfg["preset"][w]), taught, log, None, clock)
        bot.confirm = lambda *a, **k: True
        shot = bot.shot

        def limited(*a, **k):
            if clock.time() > end:
                bot.stop_flag = True
            return shot(*a, **k)
        bot.shot = limited
        began = clock.time()
        try:
            bot.run()
            stops.append((round((clock.time() - began) / 60), "finished: " + bot.action))
        except Stopped:
            pass
        except (Fatal, DeviceError) as e:
            stops.append((round((clock.time() - began) / 60), str(e)))
        total.update({k: v for k, v in bot.stats.items() if isinstance(v, (int, float)) and k != "started"})
        game.army = list(game.right)                         # its owner looks at it and presses Start again
        clock.now += 60
    return game, bot, stops, total


if __name__ == "__main__":
    where = sys.argv[1] if len(sys.argv) > 1 else "home"
    hours = float(sys.argv[2]) if len(sys.argv) > 2 else 8
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    trouble = float(sys.argv[4]) if len(sys.argv) > 4 else 1
    logging.basicConfig(level=logging.INFO, format="%(message)s", filename=f"/tmp/long-{where}-{seed}.log", filemode="w")
    t = time.time()
    game, bot, stops, total = play(where, hours, seed, trouble)
    print(where, seed, f"{time.time() - t:.0f}s", dict(total))
    print("  trouble:", dict(game.seen), "walls", game.walls_done)
    print("  BAD:", {k: v for k, v in (("gems", game.gems_spent), ("obstacles", game.obstacles_removed), ("quits", game.quits),
                                       ("ranked", game.ranked_started)) if v} or "none")
    for why, n in collections.Counter(why for _, why in stops).most_common(12):
        print(f"  {n} x {why[:260]}")

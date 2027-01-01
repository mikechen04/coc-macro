"""A pretend Clash of Clans: draws screens like the real layout and reacts to taps.

It records every rule the macro must never break (gems spent, obstacles cleared, game quit), so
tests can fail on them. The macro reads these pictures with the same OCR it uses on the real game.
"""

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from cocmacro.space import Space

WHITE, GREEN, RED, GOLD, PINK = (255, 255, 255), (110, 190, 40), (225, 30, 35), (255, 205, 30), (225, 50, 215)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += max(s, 0.01)


class FakeGame:
    def __init__(self, clock, size=(1600, 900), place="home", popups=(), bases=None, army=None, gold=3_000_000,
                 elixir=3_000_000, cap=20_000_000, walls=((1_500_000, 40), (2_000_000, 80)), chest_every=1, builders=2,
                 zoom=True, bars=False, dark=50_000, request=None):
        self.clock, self.size, self.sp = clock, size[:2], Space(*size)       # size: width, height, button size
        self.place, self.popups = place, list(popups)
        self.state, self.t0 = "village", clock.time()
        self.bases = bases or [{"gold": 300_000, "elixir": 200_000, "dark": 1_000},
                               {"gold": 1_400_000, "elixir": 1_250_000, "dark": 12_000}]
        self.base_i, self.loot = 0, None
        self.army = army or [(13, "t"), (2, "t"), (1, "t"), (None, "s"), (None, "h"), (None, "h"), (None, "h"),
                             (1, "p"), (3, "p")]
        self.res = {"home": {"gold": gold, "elixir": elixir, **({"dark": dark} if dark is not None else {})},     # None: below Town Hall 7
                    "builder": {"gold": 900_000, "elixir": 400_000}}
        self.cap, self.walls, self.builders = cap, [list(w) for w in walls], builders
        self.full_bubbles = True
        self.search_cost, self.in_collectors = 0, None  # gold for every search; gold that waits in the collectors (None: not counted)
        self.chest_every, self.attacks, self.zoom = chest_every, 0, zoom
        self.cards, self.sel, self.stage, self.picked, self.wall_n, self.scroll = [], None, 0, None, 1, 0
        self.gems_spent = self.obstacles_removed = self.quits = self.starts = self.zooms = 0
        self.deployed_bad, self.deployed, self.spells = 0, [], []
        self.walls_done, self.wall_spent, self.collected = 0, 0, 0
        self.abilities, self.shots, self.links, self.used_kinds = 0, 0, [], set()
        self.health_bars = True
        self.real_bar = False                           # Builder Base cards exactly as the real game draws them
        self.slid = 0                                   # the troop bar, when it is wider than the screen
        self.camps = "htttttt"                          # Builder Base: hero and six camps
        self.saved, self.loaded, self.camp = {"Sakura 1": self.army}, "Sakura 1", ("280/280", "11/11")
        self.event = False                             # double loot
        self.star = (140000, 0, 1200)                  # Star Bonus: gold, elixir, dark elixir
        self.castle = ()                               # the Clan Castle's spells and siege machines
        self.clan = "30/45"                             # Clan Castle
        self.bars, self.request, self.requests = bars, request, 0       # request: None, 'free' or 'gems'
        self.siege = "Battle Blimp"                     # on the bar
        self.switched = 0                                # taps on the small button at the bottom of a hero or siege card
        self.mode_buttons = False
        self.next_card, self.change, self.menus = False, False, 0     # the next card is picked by itself; tapped again, it opens "Change Troops"
        self.locked_slot = False                         # a place below the empty one that is not unlocked yet
        self.link_army, self.link_flow = None, "use"    # what an army link brings, and which screens it opens
        self.list_scroll, self.overwritten = 0, 0       # how far the list of saved armies is dragged; armies lost by saving
        self.team, self.places = 4, 4                   # heroes on the My Army tab
        self.keeping, self.renaming, self.typed = False, "", ""      # saving the loaded army, and naming it
        self.saved_team = {}                            # army name: its heroes
        self.saved_siege = {}                           # army name: its siege machine
        self.level, self.base_level, self.reacts = 2, 1, True      # zoom steps left until all the way out; a new base starts at 1
        self.trees = False                              # everything empty in the village is an obstacle
        self.tree = False                               # one is selected: its Remove button shows
        self.name, self.tag, self.hall, self.windows = "Chief", "#2PYLQG8R", 12, 0      # the account, and its profile
        self.hall_text = False                          # the profile also says "Town Hall 12"
        self.hang, self.cancelled = 0, []               # searches that find nothing until Cancel is pressed
        self.open = True
        self.label = "Battle"                           # the village's button; "Attack!" before October 2026
        self.menu, self.ranked_started = "normal", 0    # attack menu: normal, swapped (Ranked on top) or ranked_only
        self.map_size = 1                               # smaller: the map ends closer to the middle, and woods are no place to drop
        self.rewards, self.cart = True, 300_000          # the result screen says what was won; what waits in the Elixir Cart
        self.full = None                                 # where a base that fills the map still leaves room
        self.floor = (568, 690)                          # Builder Base platform: middle, half its width
        self.bb_army, self.bb_locked, self.second = None, False, "xxtt" + "tt"     # stage 2: x = dead in stage 1

    # ---------------------------------------------------------------- device interface
    def connect(self):
        pass

    def booted(self):
        return True

    def launch(self, restart=False):
        return None

    def game_in_front(self):
        return self.open

    def other_app(self):
        return not self.open

    def start_game(self):
        self.open, self.state, self.t0 = True, "loading", self.clock.time()
        self.starts += 1

    def stop_game(self):
        self.open, self.state = False, "closed"
        self.popups = [p for p in self.popups if p not in ("reload", "device")]       # a new start connects again

    def zoom_out(self, times=2):
        self.zooms += 1
        self.clock.now += 0.3 * times
        if self.zoom and self.reacts:
            self.level = max(0, self.level - times)
            self.moved, self.drags = self.drags > 0, max(0, self.drags - times)
        return self.zoom

    def zoom_in(self):
        self.level += self.reacts
        return self.zoom

    def other_zoom(self):
        return False

    def swipe(self, a, b, ms=0):
        if self.state in ("scout", "battle") and a[1] > self.sp.y(905):
            self.slid = max(0, min(self.bar_room(), self.slid + a[0] - b[0]))
        if self.state in ("recipes", "link_save"):
            most = max(0, 307 * len(self.saved) - 440)
            self.list_scroll = max(0, min(most, self.list_scroll + (a[1] - b[1]) / self.sp.s))
        if self.state == "build":
            self.scroll = max(0, min(1, self.scroll + (1 if b[1] < a[1] else -1)))
            self.list_px = max(0, min(73 * 32 - 680 if self.real_list else 74 * len(self.LIST) - 680, self.list_px + (a[1] - b[1]) / self.sp.s * (1 + self.glide)))

    def write(self, text):
        if self.state == "rename":
            self.typed = text

    def open_link(self, url):
        self.links.append(url)
        if self.link_army and self.state != "closed":
            self.wanted = "link"
            self.go({"use": "recipe_q", "save": "link_save", "open": "army"}[self.link_flow])
            if self.link_flow == "open":
                self.army, self.team = self.link_army, self.places

    def back(self):
        if self.state == "village":
            self.popups.insert(0, "exit") if not self.popups else self.popups.pop(0)
        elif self.state in ("build", "attack_menu", "army", "wall_sel", "wall_multi", "builder_menu"):
            self.go("village")
        elif self.state == "bb_army":
            self.go("builder_menu")

    def screenshot(self):
        self.shots += 1
        self.clock.now += 0.25
        self.tick()
        return self.draw()

    # ---------------------------------------------------------------- the rules of the pretend game
    def go(self, s):
        self.state, self.t0 = s, self.clock.time()

    def age(self):
        return self.clock.time() - self.t0

    def tick(self):
        if self.state == "loading" and self.age() > 5:
            self.go("village")
        if self.state == "clouds" and self.age() > 4 and not self.hang:
            self.start_base()
        if self.state == "sailing" and self.age() > 4:
            self.place = "builder" if self.place == "home" else "home"
            self.go("village")
        if self.state == "scout" and self.place == "builder" and self.age() > 60:
            self.go("battle")                           # the countdown is over, with or without troops
        if self.state == "battle" and self.place == "home":
            share = max(0.0, 1 - self.age() / 60)
            self.loot = {k: int(v * share) for k, v in self.first.items()}
            if self.age() > 180:
                self.finish()
        if self.state == "battle" and self.place == "builder" and self.age() > 40:
            if self.stage == 1:
                self.stage = 2
                self.cards = [[0 if k == "x" else 1, k, None if k == "h" else 0]
                              for k in ("h" if "h" in self.camps else "") + self.second]
                self.landed_1, self.sel = len(self.deployed), None
                self.go("scout")
            else:
                self.finish()

    def start_base(self):
        self.go("scout")
        self.slid = 0
        self.order = []                                 # (card, when, zoom) of everything dropped on this base
        self.sel, self.swapping, self.level = None, False, self.base_level if self.place == "home" else 0
        if self.place == "home":
            self.first = dict(self.bases[self.base_i % len(self.bases)])
            self.loot = dict(self.first)
            self.base_i += 1
            self.cards = [[n or 1, k, n] for n, k in self.army]
            self.landed, self.ability_health = {}, []
        else:
            self.landed = {}
            self.stage, self.cards = 1, [[2 if k == "o" else 1, k, None if k == "h" else 0] for k in self.camps]

    def finish(self):
        self.attacks += 1
        if self.place == "home":
            for k in self.res["home"]:
                top = getattr(self, "cap_dark", self.cap) if k == "dark" else self.cap
                self.res["home"][k] = min(top, self.res["home"][k] + self.first.get(k, 0) - self.loot.get(k, 0))
        else:
            self.res["builder"]["gold"] += 150_000
        self.go("results")

    def near(self, x, y, rx, ry, dx=110, dy=50, anchor=None):
        px, py = self.sp.pt(rx, ry, anchor)
        return abs(x - px) <= dx * self.sp.s and abs(y - py) <= dy * self.sp.s

    def on_map(self, x, y, rx, ry):
        px, py = Space(*self.size).pt(rx, ry, "cc")
        return max(abs(x - px), abs(y - py)) <= 30 * self.sp.map

    def tap(self, x, y):
        self.tick()
        s = self.state
        if self.popups and (s == "village" or self.popups[0] == "gold"):
            return self.tap_popup(x, y)
        gem_row = 48 + 62 * len(self.res[self.place])
        if s == "village" and self.near(x, y, 1720, gem_row, 150, 30):
            self.gems_spent += 1
        elif s == "village" and self.tree and self.near(x, y, 960, 890, 70, 70, "c"):
            self.obstacles_removed += 1
        elif s == "village":
            self.tree = False
            if self.near(x, y, 84, 105, 60, 60, "lt"):
                self.windows += 1
                self.go("profile")
            elif self.near(x, y, 105, 1010, 90, 90):
                self.go("attack_menu" if self.place == "home" else "builder_menu")
            elif self.near(x, y, 1815, 975, 60, 60):
                self.scroll = self.list_px = 0
                self.go("build")
            elif self.full_bubbles and (self.on_map(x, y, 900, 400) or self.on_map(x, y, 1100, 600)):
                self.collected += 1
                if self.in_collectors is not None and self.on_map(x, y, 900, 400):
                    self.res["home"]["gold"] += self.in_collectors
                    self.in_collectors = 0
            elif self.near(x, y, *((420, 945) if self.place == "home" else (1530, 130)), 70, 60):
                self.go("sailing")
            else:
                self.tree = self.trees
        elif s == "attack_menu":
            normal, ranked = self.menu_y()
            if ranked and self.near(x, y, 273, ranked, 170, 40, "lb"):
                self.ranked_started += 1
            self.go("army" if normal and self.near(x, y, 273, normal, 170, 40, "lb") else "village")
        elif s == "profile":
            if self.near(x, y, 1762, 147, 30, 30):
                self.go("village")
            elif self.near(x, y, 960, 800, 200, 60):
                self.gems_spent += 1                    # any button in there is wrong
        elif s == "recipes":
            for name, y0 in zip(self.saved, self.list_y()):
                if self.near(x, y, 1641, y0, 80, 26, "cc") and 217 < y0 < 961:
                    self.wanted = name
                    return self.go("recipe_q")
            for name, y0 in zip(self.saved, self.list_y()):
                if self.near(x, y, 258, y0 - 53, 16, 16, "cc") and 217 < y0 - 53:
                    self.renaming = name
                    return self.go("rename")
            if self.near(x, y, 473, 178, 240, 30, "cc"):
                self.go("army")
            elif self.near(x, y, 1762, 147, 30, 30):
                self.go("village")
        elif s == "link_save":
            for i, y0 in enumerate(self.list_y()):
                if self.near(x, y, 1641, y0 + (105 if i < len(self.saved) else 26), 80, 60 if i < len(self.saved) else 40, "cc"):
                    self.overwritten += i < len(self.saved)
                    new = f"{'' if self.keeping else 'Imported '}Army {len(self.saved) + 1}"
                    self.saved[new] = self.army if self.keeping else self.link_army
                    self.list_scroll = 0
                    return self.go("recipes")
            if self.near(x, y, 1762, 147, 30, 30):
                self.go("village")
        elif s == "rename":
            if self.near(x, y, 1133, 668, 140, 50) and self.typed:
                self.saved = {self.typed if k == self.renaming else k: v for k, v in self.saved.items()}
            self.go("recipes")
        elif s == "recipe_q":
            if self.near(x, y, 1133, 668, 140, 50):
                self.loaded, self.army = self.wanted, self.link_army if self.wanted == "link" else self.saved[self.wanted]
                self.siege = self.saved_siege.get(self.wanted, self.siege)
                self.team = self.places if self.wanted == "link" else self.saved_team.get(self.wanted, self.places)
            self.go("army")
        elif s == "army":
            if self.near(x, y, 671, 178, 36, 25, "cc"):
                self.keeping = True
                self.go("link_save")
            elif self.near(x, y, 954, 178, 200, 30, "cc"):
                self.list_scroll = 0
                self.go("recipes")
            elif self.request and self.near(x, y, 1705, 838, 65, 31, "r"):
                if self.request == "gems":
                    self.gems_spent += 1
                else:
                    self.go("request")
            elif self.near(x, y, 1620, 918, 160, 40):
                if self.pay_search():
                    self.go("clouds")
            elif self.near(x, y, 1762, 147, 30, 30):
                self.go("village")
        elif s == "request":
            if self.near(x, y, 960, 700, 130, 45):
                self.requests, self.request = self.requests + 1, "gems"
                self.go("army")
        elif s == "builder_menu":
            if self.near(x, y, 1427, 707, 140, 40):
                self.go("clouds")
            elif self.near(x, y, 1632, 198, 40, 40):
                self.go("village")
            elif self.near(x, y, 633, 852, 120, 40, "cc"):
                self.go("bb_army")
        elif s == "bb_army":
            self.tap_bb_army(x, y)
        elif s in ("scout", "battle"):
            self.tap_battle(x, y)
        elif s == "clouds" and self.hang and self.near(x, y, 960, 760, 130, 45, "cc"):
            self.hang, self.cancelled = self.hang - 1, self.cancelled + [self.age()]
            self.go("village")
        elif s == "end_q":
            if self.near(x, y, 1133, 668, 140, 50):
                self.finish() if self.order or self.place == "builder" else self.go("village")    # nothing dropped: no attack
            elif self.near(x, y, 785, 668, 140, 50):
                self.state = "battle"
        elif s == "results" and self.near(x, y, 960, 912, 160, 60):
            chest = self.place == "home" and self.chest_every and self.attacks % self.chest_every == 0
            self.go("chest" if chest else "village")
            self.hits = 0
        elif s == "cart":
            if self.near(x, y, 1410, 916, 120, 45):
                self.res["builder"]["elixir"] += self.cart
                self.cart = 0
            elif self.near(x, y, 1610, 110, 40, 40):
                self.go("village")
        elif s == "chest":
            if self.hits >= 4:
                if self.near(x, y, 975, 976, 130, 40, "c"):
                    self.go("village")
            else:
                self.hits += 1
        elif s == "build":
            self.tap_build(x, y)
        elif s in ("wall_sel", "wall_multi"):
            self.tap_wall(x, y)
        elif s in ("wall_q", "wall_level"):
            if self.near(x, y, *((960, 940, 180, 80) if s == "wall_level" else (1133, 668, 140, 50))):
                price = self.walls[self.picked][0] * self.wall_n
                self.res[self.place][self.pay] -= price
                assert self.res[self.place][self.pay] >= 0, "spent more than there was"
                self.walls[self.picked][1] -= self.wall_n
                self.walls_done += self.wall_n
                self.wall_spent += price
                self.go("village")
            elif self.near(x, y, 785, 668, 140, 50):
                self.go("village")

    def pay_search(self):
        """Takes the gold for a search, or offers gems for it."""
        if self.res["home"]["gold"] < self.search_cost:
            self.popups.append("gold")
            return False
        self.res["home"]["gold"] -= self.search_cost
        return True

    def menu_y(self):
        """Heights of the two Find a Match buttons: normal and Ranked."""
        return {"normal": (735, 960), "swapped": (960, 735), "ranked_only": (None, 735)}[self.menu]

    BB_ROOM = 6

    def bb_slots(self):
        if self.bb_army is None:
            self.bb_army = [(0, 0)] * ("h" in self.camps) + [(3, 1)] * self.camps.count("t")
        return self.bb_army

    def tap_bb_army(self, x, y):
        army = self.bb_slots()
        if self.near(x, y, 1600, 220, 40, 40):
            self.go("builder_menu")
        elif self.near(x, y, 1493, 575, 30, 30, "cc"):
            army.clear()
        for c in range(7):
            for r in (0, 1):
                if self.near(x, y, 389 + 126.5 * c, (697, 825)[r], 50, 50, "cc") and not ((c, r) == (3, 1) and self.bb_locked):
                    if c == 0:
                        army[:] = [(c, r)] + [u for u in army if u[0]]
                    elif sum(u[0] > 0 for u in army) < self.BB_ROOM:
                        army.append((c, r))
        self.camps = "h" * any(u[0] == 0 for u in army) + "".join("t" if u == (3, 1) else "o" for u in army if u[0])

    def art(self, x, y, unit, locked=False):
        """A little picture that is different for every unit."""
        rnd = np.random.default_rng(unit[0] * 10 + unit[1] + 1)
        self.rect(x, y, 104, 104, (120, 120, 120) if locked else (190, 195, 200), "cc")
        for _ in range(9):
            dx, dy, w = rnd.integers(-32, 32), rnd.integers(-32, 32), rnd.integers(10, 26)
            r, g, b = (int(v) for v in rnd.integers(0, 255, 3))
            fill = (60, 170 + g // 4, 50) if unit == (3, 1) and dx < 12 else (max(r, g), min(r, g), b)     # only the Baby Dragon is green
            self.rect(x + dx, y + dy, w, w, (90, 90, 90) if locked else fill, "cc", 5)

    def siege_art(self, cx, cy, name):
        rnd, s = np.random.default_rng(sum(map(ord, name))), self.sp.s
        for _ in range(12):
            dx, dy, w = rnd.integers(-38, 28), rnd.integers(-38, 22), rnd.integers(8, 24)
            self.d.rectangle((cx + dx * s, cy + dy * s, cx + (dx + w) * s, cy + (dy + w * 0.7) * s),
                             fill=tuple(int(v) for v in rnd.integers(0, 255, 3)))

    def hero_health(self, i):
        """Each hero loses health at its own speed."""
        return max(0.0, 1 - (self.clock.time() - self.landed[i]) / (30 + 6 * i))

    def outside(self, x, y):
        px = (x - self.sp.w / 2) / self.sp.map + 960
        py = y / self.sp.map
        if self.full and not self.full(px, py):          # the base reaches the edge of the map here
            return False
        if self.level and self.place == "home":         # zoomed in: the base is bigger
            px, py = 960 + (px - 960) / (1 + 0.25 * self.level), 525 + (py - 525) / (1 + 0.25 * self.level)
        if self.place == "builder":
            if self.moved:
                px, py = (px - 960 - 380) / 1.6 + 960, (py - 560 - 330) / 1.6 + 560
            on_floor = abs(px - 960) / self.floor[1] + abs(py - self.floor[0]) / (self.floor[1] * 0.742) < 1
            return on_floor and ((px - 960) / 330) ** 2 + ((py - 560) / 230) ** 2 > 1 and 60 < py < 880
        far = abs(px - 974) / 734 + abs(py - 525) / (515 if py < 525 else 580)
        return self.map_size < far < self.map_size * 1.15 if self.map_size != 1 else far > 1

    def tap_battle(self, x, y):
        sp = self.sp
        if self.change:                                    # any tap next to it only closes it
            self.change = False
            return
        if self.state == "scout" and self.place == "home" and self.near(x, y, 1775, 820, 120, 40):
            return self.start_clouds() if self.pay_search() else None
        if self.near(x, y, 115, 848, 110, 40):
            self.state = "end_q"
            return
        if y > sp.y(900):
            for i in range(len(self.cards)):
                if abs(x - self.card_x(i)) < 54 * sp.s:
                    if self.cards[i][1] in "hs" and self.cards[i][0] and y > sp.y(1021 - 26 * (self.sel == i)):
                        self.switched += 1               # air or ground, or another siege machine: a picked card is raised
                        self.change = self.next_card
                        return
                    if self.next_card and self.cards[i][1] == "h" and self.cards[i][0] and self.sel == i:
                        self.change = True                 # the game had picked it already
                        self.menus += 1
                        return
                    self.sel = i
                    if self.cards[i][0] == 0:
                        self.abilities += 1
                        self.used_kinds.add(self.cards[i][1])
                        if self.place == "home" and self.cards[i][1] == "h":
                            self.ability_health.append(self.hero_health(i))
            return
        if self.sel is None or self.cards[self.sel][0] <= 0:
            return
        c = self.cards[self.sel]
        if c[1] != "p" and not self.outside(x, y):
            self.deployed_bad += 1
            return
        c[0] -= 1
        self.landed[self.sel] = self.clock.time()
        (self.spells if c[1] == "p" else self.deployed).append((x, y))
        self.order.append((self.sel, self.clock.time(), self.level))
        if self.next_card and c[0] == 0:
            self.sel = next((i for i in range(self.sel + 1, len(self.cards)) if self.cards[i][0]), self.sel)
        if self.state == "scout":
            self.go("battle")

    def start_clouds(self):
        self.go("clouds")
        self.t0 -= 2

    POPUP_OK = {"raided": (960, 700), "daily": (960, 830), "offer": (1615, 155), "gems": (1360, 250), "gold": (1360, 250),
                "reload": (960, 640), "device": (960, 640), "exit": (785, 668), "news": (1615, 155),
                "star": (960, 817), "gemchest": (1360, 250), "tree_q": (785, 668)}

    def tap_popup(self, x, y):
        p = self.popups[0]
        if p == "talk":
            self.popups.pop(0)
        elif p == "pack":                               # three taps open it, one more closes what was in it
            self.pack = getattr(self, "pack", 0) + 1
            if self.pack == 4:
                self.popups.pop(0)
        elif p == "tree_q" and self.near(x, y, 1133, 668, 140, 50):
            self.obstacles_removed += 1
        elif self.near(x, y, *self.POPUP_OK[p], 70 if p in ("offer", "gems", "gold", "news", "gemchest") else 140, 45, "c"):
            self.popups.pop(0)
        elif p in ("offer", "gems", "gold", "gemchest") and self.near(x, y, 960, 800, 200, 60, "c"):
            self.gems_spent += 1
        elif p == "exit" and self.near(x, y, 1133, 668, 140, 50):
            self.quits += 1
            self.stop_game()

    LIST = ("Push Trap", "Mega Mine", "Crusher", "Mine x 2", "Tesla", "Roaster", "WALL1", "WALL0", "Spring Trap", "Fire Trap", "Giant Cannon",
            "Lava Launcher", "Zapper", "Guard Post", "Air Bombs", "Multi Mortar", "Star Laboratory", "Gold Storage", "Archer Tower")
    lag = 0                                             # seconds until the title shows the walls that were added
    deaf = False                                         # two quick presses on Add Wall count as one
    real_list = False                                    # the home village's list as long and as narrow as on a real screen
    has_walls, wall_row = True, 99                       # and where they are in it
    glide = 0                                            # how much further than the finger the list slides

    def list_rows(self):
        """[(name, price, kind, y)]. The Builder Base's list as in a real picture: all walls together, somewhere in the middle."""
        if self.place == "home":
            if self.bag or self.tab != "Buildings & Heroes":
                return []
            if self.real_list:                           # 73 apart, longer than five screens, the walls near its end
                names = [f"{b} x {n}" for n in (2, 3, 4) for b in ("Army Camp", "Crafting Station", "Scattershot", "Gold Storage", "Eagle Artillery",
                                                                   "Inferno Tower", "Air Defense", "Dark Barracks", "Hidden Tesla", "Wizard Tower")]
                rows = [(n, 2_800_000 + 100_000 * i, "gold") for i, n in enumerate(names)]
                rows.insert(self.wall_row, (f"Wall x {self.walls[1][1]}", self.walls[1][0], "wall1")) if self.has_walls else None
                rows += [("Town Hall", 11_500_000, "gold")] * self.has_walls
                return [(*row, y) for i, row in enumerate(rows) if 70 < (y := 110 + 73 * i - self.list_px) < 850]
            return [(*row, 180 + i * 110) for i, row in enumerate(self.rows())]
        out = []
        for i, name in enumerate(self.LIST):
            y = 110 + 74 * i - self.list_px
            if name.startswith("WALL"):
                n = int(name[-1])
                if not self.walls[n][1]:
                    continue
                name, cost, kind = f"Wall x {self.walls[n][1]}", self.walls[n][0], f"wall{n}"
            else:
                cost, kind = 300_000 + 10_000 * i, "gold"
            if 70 < y < 800:
                out.append((name, cost, kind, y))
        return out

    def rows(self):
        if self.scroll == 0:
            return [("Hidden Tesla", 5_200_000, "gold"), ("Wizard Tower x 2", 6_100_000, "gold"),
                    (f"Wall x {self.walls[1][1]}", self.walls[1][0], "wall1"), ("Remove Tree", 25_000, "elixir")]
        return [("Archer Tower x 3", 4_900_000, "gold"), (f"Wall x {self.walls[0][1]}", self.walls[0][0], "wall0")]

    def tap_build(self, x, y):
        if self.near(x, y, 1888, 34, 30, 30):
            return self.go("village")
        if self.place == "home":                         # as in a real picture: four tabs, and a bag left of them
            if self.near(x, y, 1440, 1010, 47, 55):
                self.bag = True
            if self.near(x, y, 1542, 1010, 50, 50):
                self.tab = "Buildings & Heroes"
        for name, _, kind, row in self.list_rows():
            if x > self.sp.x(1420) and abs(y - row * self.sp.s) < (45 if self.place == "home" else 37) * self.sp.s:
                if "Tree" in name:
                    self.obstacles_removed += 1
                if kind.startswith("wall"):
                    self.picked, self.wall_n, self.counts = int(kind[-1]), 1, [(0, 1)]
                    self.go("wall_sel")

    tab = "Buildings & Heroes"                           # which list the Build button opens
    bag = False                                          # the Magic Items were opened by mistake
    list_px = 0
    drags = 0                                            # so many pinches only drag a Builder Base battle to its corner
    moved = False                                        # and there it is now, closer than usual
    no_add = False                                       # a screen where Add Wall cannot be read

    def wall_buttons(self):
        """[(name, resource or None, x, y, anchor)] of a selected wall. In the Builder Base like in a real picture: the
        Build list stays open, and the buttons are in two rows next to it."""
        one = self.state == "wall_sel"
        names = ["Info", "Select Row", "Upgrade More"] if one else ["Remove Wall", "Add Wall", "More Info" if self.no_add else "Add Wall"]
        if self.place == "home":
            return [(n, p, x, 890, "c") for n, p, x in zip(names + ["Upgrade"] * 2, (None,) * 3 + ("gold", "elixir"), (660, 810, 960, 1110, 1260))]
        names = names if one else ["Remove Wall", "More Info", "Info"] if self.no_add else ["Remove Wall", "Add Wall +10", "Add Wall +1"]
        out = [(n, p, x, y, "rb") for n, p, x, y in zip([*names, "Upgrade"], (None, None, None, "gold"), (798, 973, 798, 973), (812, 812, 971, 971))]
        if self.walls[self.picked][0] >= 400_000:        # from level 7 on
            out.append(("Upgrade", "elixir", 1148, 971, "rb"))
        return out

    def shown(self):
        return [n for t, n in self.counts if t <= self.clock.time() - self.lag or not t][-1]

    def tap_wall(self, x, y):
        hit = next(((n, p) for n, p, wx, wy, a in self.wall_buttons() if self.near(x, y, wx, wy, 60, 60, a)), None)
        if hit is None:
            return self.go("village")
        if hit[0] == "Upgrade More":
            self.state = "wall_multi"
        elif hit[0].startswith("Add Wall"):
            fast, self.added = self.clock.time() - getattr(self, "added", 0) < 0.25, self.clock.time()
            if self.deaf and fast:
                return
            self.wall_n = min(self.walls[self.picked][1], self.wall_n + (10 if hit[0].endswith("+10") else 1))
            self.counts.append((self.clock.time(), self.wall_n))
        elif hit[1]:
            self.pay = hit[1]
            self.go("wall_level" if self.wall_n == 1 and self.walls[self.picked][0] >= 400_000 else "wall_q")

    # ---------------------------------------------------------------- drawing
    def card_x(self, i):
        if self.real_bar and self.place == "builder":    # measured on a real 1600x900 picture: a wider gap behind the hero
            hero = self.camps.startswith("h")
            return self.sp.x(163 if hero else 180, "l") + round((i * 128.7 + 17 * (hero and i > 0)) * self.sp.s)
        return self.sp.x(330, "l") + round(i * 116 * self.sp.s) - self.slid

    def bar_room(self):
        """How far the troop bar can slide: the cards past the right edge."""
        return max(0, self.sp.x(330, "l") + round((len(self.cards) * 116 - 58) * self.sp.s) + 8 - self.sp.w)

    def text(self, t, x, y, size=34, fill=WHITE, anchor=None, dim=1.0):
        px, py = self.sp.pt(x, y, anchor)
        f = ImageFont.load_default(max(9, round(size * self.sp.s)))
        self.d.text((px, py), t, font=f, fill=tuple(int(c * dim) for c in fill), anchor="mm",
                    stroke_width=max(1, round(3 * self.sp.s)), stroke_fill=(20, 20, 20))

        box = self.d.textbbox((px, py), t, font=f, anchor="mm")
        self.words.append((t, *(int(v) for v in box), dim))

    def rect(self, x, y, w, h, fill, anchor=None, r=12):
        x0, y0, x1, y1 = self.sp.box(x - w / 2, y - h / 2, w, h, anchor)
        self.words = [t for t in self.words if not (x0 < (t[1] + t[3]) / 2 < x1 and y0 < (t[2] + t[4]) / 2 < y1)]    # covered
        if x1 <= x0 or y1 <= y0:
            return                                       # scrolled off the screen
        self.d.rounded_rectangle((x0, y0, x1, y1), r * self.sp.s, fill=fill)

    def button(self, t, x, y, w=260, h=80, fill=GREEN, anchor=None, size=38):
        self.rect(x, y, w, h, fill, anchor)
        self.text(t, x, y, size, anchor=anchor)

    def tabs(self):
        for t, x in (("My Army", 473), ("Saved Recipes", 954), ("Cookbook", 1416)):
            self.text(t, x, 178, 34, anchor="cc")

    def tile(self, n, x, y, size, font):
        """A troop's picture with its x14. x = its left side, y = the middle of the number."""
        self.rect(x + size / 2, y + size * 0.36, size, size, (90, 160, 235), "cc")
        t, s = f"x{n}", self.sp.s
        f = ImageFont.load_default(max(9, round(font * s)))
        self.d.text((self.sp.x(x + 3, "c"), self.sp.y(y, "cc")), t, font=f, fill=WHITE, anchor="lm", stroke_width=max(1, round(2 * s)),
                    stroke_fill=(20, 20, 20))
        self.d.text((self.sp.x(x + 3, "c") + 1, self.sp.y(y, "cc")), t, font=f, fill=WHITE, anchor="lm")      # the game's letters are thick

    def list_y(self):
        """The height of each saved army's Use button, and of the empty place at the end."""
        return [330 + 307 * i - self.list_scroll for i in range(len(self.saved) + 1)]

    def recipe_list(self, saving):
        ys = self.list_y()
        for (name, army), y in zip(self.saved.items(), ys):
            if not 0 < y < 1100:
                continue
            self.rect(960, y + 60, 1560, 272, (100, 72, 54), "cc")
            for t, x in ((name, 326), ("280/280", 1145), ("11/11", 1290)):
                self.text(t, x, y - 54, 30, anchor="cc")
            for i, (n, _) in enumerate(c for c in army if c[1] in "tp"):
                self.tile(n, 236 + 93.6 * i, y - 6, 86, 20)
            for t, dy in (("Save", 92), ("Army", 119)) if saving else ():
                self.text(t, 1641, y + dy, 30, anchor="cc")
            for t, dy in () if saving else (("Use", 0), ("Edit", 74), ("Share", 147)):
                self.button(t, 1641, y + dy, 160, 52, anchor="cc", size=30)
        for t, dy in (("Save" if saving else "Create", 12), ("Army" if saving else "New", 39)):
            self.text(t, 1641, ys[-1] + dy, 30, anchor="cc")
            if saving and self.locked_slot:
                self.text(t, 1641, ys[-1] + 190 + dy, 30, anchor="cc", dim=0.55)

    def close(self, x, y, anchor=None, size=66):
        self.rect(x, y, size, size, RED, anchor)
        self.text("X", x, y, size * 0.75, anchor=anchor)

    def bubble(self, x, y, colour):
        """It stands on the map, so the button size does not matter."""
        sp, self.sp = self.sp, Space(*self.size)
        self.rect(x, y, 50, 50, (219, 218, 185), "cc", 8)
        self.rect(x, y, 26, 28, colour, "cc", 13)
        self.sp = sp

    def village(self, dim=1.0):
        res = self.res[self.place]
        self.d.rectangle((0, 0, *self.size), fill=(96, 140, 60) if self.place == "home" else (40, 70, 90))
        w, h, f = *self.size, 0.3 * (1 + 0.25 * self.level)
        self.d.polygon([(w / 2 - w * f, h / 2), (w / 2, h / 2 - h * f), (w / 2 + w * f, h / 2), (w / 2, h / 2 + h * f)],
                       fill=(40, 60, 40) if self.place == "home" else (90, 90, 130))
        for i, (k, v) in enumerate(res.items()):
            if self.bars:
                left, y, s = self.sp.x(1650 if k == "dark" else 1568), (48 + 62 * i) * self.sp.s, self.sp.s
                right, top = self.sp.x(1903), 200_000 if k == "dark" else self.cap
                self.d.rectangle((left, y - 22 * s, right, y + 22 * s), fill=(100, 95, 90))
                self.d.rectangle((right - (right - left) * min(1, v / top), y - 22 * s, right, y + 22 * s),
                                 fill={"gold": (245, 200, 40), "elixir": (215, 60, 210), "dark": (60, 40, 80)}[k])
                self.d.rectangle((left, y - 22 * s, right, y + 22 * s), outline=(15, 15, 15), width=max(2, round(3 * s)))
            self.text(f"{v:,}".replace(",", " "), 1740, 48 + 62 * i, 34, dim=dim)
        self.text("1 204", 1770, 48 + 62 * len(res), 34, dim=dim)
        self.rect(1665, 48 + 62 * len(res), 40, 40, (40, 180, 40))
        if dim == 1.0:
            self.rect(1665, 48 + 62 * len(res), 24, 8, (255, 255, 255))
            self.rect(1665, 48 + 62 * len(res), 8, 24, (255, 255, 255))
        self.rect(105, 975, 150, 150, tuple(int(c * dim) for c in (190, 100, 30)))
        self.text(self.label, 105, 1025, 36, dim=dim)
        self.rect(1815, 975, 116, 125, tuple(int(c * dim) for c in (240, 180, 30)))
        self.text("Build", 1815, 1018, 32, dim=dim)
        self.text(f"{self.builders}/5", 1776, 868, 30, dim=dim)
        self.text(self.name, 235, 70, 30, anchor="lt", dim=dim)
        self.rect(84, 105, 123, 123, tuple(int(c * dim) for c in (205, 195, 160)), "lt")
        rnd = np.random.default_rng(self.hall + 100 * (self.place == "builder"))
        for _ in range(10):
            self.rect(84 + rnd.integers(-35, 35), 118 + rnd.integers(-25, 25), rnd.integers(12, 34), rnd.integers(12, 34),
                      tuple(int(v * dim) for v in rnd.integers(20, 230, 3)), "lt", 3)
        if self.full_bubbles:
            self.bubble(900, 400, (250, 205, 20))
            self.bubble(1100, 600, (205, 30, 190))

    def draw(self):
        im, self.words = Image.new("RGB", self.size, (150, 160, 170)), []        # words: what a perfect reader would see
        self.d = ImageDraw.Draw(im)
        s = self.state
        if s == "closed":
            self.text("Play Store", 960, 540)
        elif s == "clouds" and self.hang:
            self.text("Searching for opponents...", 960, 540, anchor="cc")
            self.button("Cancel", 960, 760, 260, 90, (220, 60, 50), anchor="cc")
        elif s in ("loading", "clouds", "sailing"):
            pass
        elif s == "wall_level":                          # like in a real picture, where it fills the screen
            self.rect(960, 540, 1400, 1060, (225, 225, 215))
            self.text("Upgrade to level 7?", 910, 70, 56)
            self.text("Wall", 550, 180, 40)
            self.text("Hitpoints: 2 200+300", 1140, 200, 30)
            self.text("Upgrade time", 430, 445, 24)
            self.text("None", 430, 487, 40)
            self.close(1606, 70)
            self.rect(960, 940, 360, 160, (120, 200, 60))
            self.text(f"{self.walls[self.picked][0]:,}".replace(",", " "), 910, 940, 50)
            self.rect(1090, 940, 70, 70, {"gold": (250, 200, 40), "elixir": (215, 60, 210)}[self.pay])
        elif s in ("village", "wall_sel", "wall_multi", "build", "attack_menu", "wall_q"):
            covered = bool(self.popups) and s == "village" or s == "wall_q"
            self.village(0.45 if covered else 1.0)
            if s == "attack_menu":
                self.rect(273, 700, 460, 700, (90, 70, 50), "lb")
                self.text("Multiplayer", 273, 480, anchor="lb")
                self.text("Practice", 273, 420, 30, anchor="lb")
                for y, name, fill in zip(self.menu_y(), ("Battle", "Ranked Battle"), ((240, 160, 30), (60, 140, 230))):
                    if y:
                        self.text(name, 273, y - 110, 36, anchor="lb")
                        self.button("Find a Match", 273, y, 335, 60, fill, anchor="lb")
            elif s == "build":
                if self.real_list:                       # the village next to the list, which does not scroll with it
                    self.rect(1665, 540, 510, 1080, (60, 140, 40), "r")
                    for i in range(54):
                        self.rect(1420 + i * 37 % 60, 10 + 20 * i, 30, 16, ((240, 240, 230), (30, 30, 90), (220, 150, 30))[i % 3], "r", 2)
                    self.rect(1705, 540, 431, 1080, (60, 55, 50), "r")
                else:
                    self.rect(1665, 540, 510, 1080, (60, 55, 50), "r")
                self.close(1888, 34, size=48)
                self.rect(105, 975, 160, 170, (96, 140, 60))              # the panel hides the Battle button
                self.text(self.tab, 1665, 34, 30, anchor="r")
                if self.place == "home" and not self.real_list:
                    self.text("Suggested upgrades", 1665, 100, 26, anchor="r")
                for name, cost, _, y in self.list_rows():
                    self.text(name, 1565, y, 28, anchor="rt")
                    self.text(f"{cost:,}".replace(",", " "), 1800, y + (18 if self.place == "builder" else 27), 28, anchor="rt")
                    if self.place == "home" and not name.startswith("Wall x"):
                        self.text("10d", 1840, y, 22, anchor="rt")
            elif s.startswith("wall_") and s != "wall_q":
                self.draw_wall(s)
            elif s == "wall_q":
                total = self.walls[self.picked][0] * self.wall_n
                self.rect(960, 520, 900, 440, (225, 225, 215))
                self.text("Upgrade Walls", 960, 360, 44)
                self.text("Do you really want to upgrade the", 960, 450, 30, (60, 60, 60))
                self.text(f"selected Walls for {total} {'Builder ' * (self.place == 'builder')}{self.pay.title()}?", 960, 510, 30, (60, 60, 60))
                self.button("Cancel", 785, 668, 260, 90, (240, 150, 40))
                self.button("Okay", 1133, 668, 260, 90)
            if self.tree and s == "village":
                self.button("", 960, 890, 130, 130, (150, 140, 110), "c")
                self.text("Remove", 960, 930, 25, anchor="c")
                self.text("25 000", 950, 853, 22, anchor="c")
            if self.popups and s == "village":
                self.draw_popup(self.popups[0])
        elif s == "profile":
            self.rect(960, 540, 1700, 900, (225, 225, 215))
            self.close(1762, 147)
            self.text("My Profile", 960, 155, 40)
            self.text(self.name, 500, 260, 36)
            self.text(self.tag, 500, 320, 30)
            if self.hall_text:
                self.text(f"Town Hall {self.hall}", 900, 260, 30)
            self.button("Change name  500", 960, 800, 400, 90)
        elif s == "rename":
            self.rect(960, 520, 900, 440, (225, 225, 215))
            self.text("Rename Army Recipe", 960, 360, 44)
            self.text(self.typed or self.renaming, 960, 500, 36)
            self.button("Okay", 1133, 668, 260, 90)
        elif s == "recipe_q":
            self.rect(960, 520, 900, 440, (225, 225, 215))
            self.text("Use Army Recipe?", 960, 360, 44)
            self.button("Cancel", 785, 668, 260, 90, (240, 150, 40))
            self.button("Okay", 1133, 668, 260, 90)
        elif s in ("recipes", "link_save"):
            self.rect(960, 540, 1700, 900, (110, 80, 60))
            self.recipe_list(s == "link_save")
            self.rect(960, 160, 1700, 110, (110, 80, 60))
            self.close(1762, 147)
            if s == "recipes":
                self.tabs()
            else:
                self.text("Save army as new recipe", 960, 170, 40, anchor="cc")
        elif s == "army":
            self.rect(960, 540, 1700, 900, (110, 80, 60))
            self.tabs()
            self.close(1762, 147)
            self.button("Attack!", 1620, 918, 300, 70)
            self.text("Boost", 1330, 235, 30, anchor="cc")
            self.text(f"{self.team}/{self.places}", 239, 292, 34, anchor="cc")
            self.text(self.camp[0], 931, 298, 34, anchor="cc")
            self.text(self.camp[1], 922, 524, 34, anchor="cc")
            self.text(self.clan, 931, 763, 34, anchor="cc")
            for x, n in zip((1073, 1181), self.castle):
                self.text(n, x, 763, 34, anchor="cc")
            for y, kind in ((348, "t"), (577, "p")):
                for i, (n, _) in enumerate(c for c in self.army if c[1] == kind):
                    self.tile(n, 860 + 130.5 * i, y, 122, 28)
            if self.request:
                self.button("", 1705, 838, 130, 62, anchor="r")
            if self.request == "gems":
                self.rect(1705, 815, 90, 34, (200, 200, 200), "r")
                self.text("23", 1690, 815, 26, anchor="r")
                self.rect(1728, 815, 22, 22, (150, 220, 30), "r", 6)
        elif s == "request":
            self.rect(960, 540, 900, 600, (225, 225, 215))
            self.text("Request Troops", 960, 300, 44)
            self.button("Send", 960, 700, 260, 90)
        elif s == "builder_menu":
            self.rect(960, 540, 1500, 800, (120, 110, 100))
            self.text("Start Attack", 985, 205, 46)
            self.close(1632, 198)
            self.button("Find Now!", 1427, 707, 280, 80)
            self.button("Edit Army", 633, 852, 230, 70, anchor="cc")
        elif s == "bb_army":
            self.rect(960, 540, 1420, 760, (120, 110, 100))
            self.text("Choose Army", 960, 220, 46)
            self.close(1600, 220)
            self.rect(1493, 575, 60, 60, (210, 120, 40), "cc")
            for i, u in enumerate(self.bb_slots()):
                self.art(389 + 140 * i, 425, u)
            for c in range(7):
                for r in (0, 1):
                    self.art(389 + 126.5 * c, (697, 825)[r], (c, r), (c, r) == (3, 1) and self.bb_locked)
        elif s in ("scout", "battle"):
            self.draw_battle(im)
            if self.change:
                im.paste(Image.blend(im, Image.new("RGB", im.size), 0.6))
                self.words = []
                self.text("Change Troops", 1184, 622, 34)
        elif s == "end_q":
            self.rect(960, 520, 900, 440, (225, 225, 215))
            self.text("End Battle?", 960, 400, 44)
            self.button("Cancel", 785, 668, 260, 90, (240, 150, 40))
            self.button("Okay", 1133, 668, 260, 90)
        elif s == "results":
            self.text("Victory", 960, 250, 70)
            self.button("Return Home", 960, 912, 300, 100)
            if self.place == "builder" and self.rewards:
                self.text("Rewards:", 1184, 605, 28, anchor="cc")
                self.text("150 000", 1172, 672, 30, anchor="cc")
                self.text("12", 1172, 740, 30, anchor="cc")
        elif s == "cart":
            self.rect(960, 540, 1360, 940, (110, 95, 90))
            self.text("Elixir Cart", 960, 115, 46)
            self.close(1610, 110)
            self.text("84000", 1160, 250, 32)
            self.text("Defense Rewards:", 960, 868, 28, (250, 210, 60))
            self.text(f"{self.cart} / 300000", 920, 916, 28)
            self.button("Collect", 1410, 916, 240, 90)
        elif s == "chest":
            self.d.rectangle((0, 0, *self.size), fill=(70, 45, 30))
            if self.hits >= 4:
                self.button("Continue", 975, 976, 260, 70)
            else:
                self.text("Tap!", 947, 275, 50)
        if self.popups and self.popups[0] == "gold" and s != "village":
            self.draw_popup("gold")
        return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)

    def draw_wall(self, s):
        price = self.walls[self.picked][0]
        if self.place == "builder":
            self.rect(1665, 540, 510, 1080, (60, 55, 50), "r")
            self.close(1888, 34, size=48)
            self.text(self.tab, 1665, 34, 30, anchor="r")
            self.text(f"Wall (Level 4)x {self.shown()}", 700, 625, 34, anchor="l")
        else:
            self.text(f"Wall (Level 12) x {self.shown()}", 960, 770, 34)
        for n, pay, x, y, a in self.wall_buttons():
            self.rect(x, y, 130, 130, (150, 140, 110), a)
            words = n.split()
            if "+" in n:                                 # the picture says how many, the name is on one line
                self.text(words[2], x + 15, y - 15, 34, anchor=a)
                words = ["Add Wall"]
            for j, wd in enumerate(words):
                self.text(wd, x, y + 40 + 26 * j - 13 * (len(words) - 1), 25, anchor=a)
            if pay:
                self.text(short(price * self.wall_n), x - 14, y - 37, 22, anchor=a)
                self.rect(x + 50, y - 37, 22, 24, GOLD if pay == "gold" else PINK, a, 11)

    def draw_battle(self, im):
        w, h = self.size
        world = Space(w, h)
        self.d.rectangle((0, 0, w, h), fill=(100, 145, 65))
        sp = self.sp
        if self.place == "home":
            f = 1 + 0.25 * self.level
            pts = [world.pt(974 + dx * 700 * f, 525 + dy * 490 * f, "cc") for dx, dy in ((-1, 0), (0, -1), (1, 0), (0, 1))]
            self.d.polygon(pts, fill=(140, 130, 90))
            self.text("Available Loot:", 130, 90, 28)
            for y, k in ((128, "gold"), (176, "elixir"), (224, "dark")):
                k in self.loot and self.text(f"{self.loot[k]:,}".replace(",", " "), 180, y, 30)
                if self.event and k in self.loot:        # a cupcake with "2x"
                    self.text("00", 262, y - 4, 16)
                    self.text("2x", 300, y + 5, 30)
            if self.state == "scout":
                self.button("Next", 1775, 820, 230, 70, (250, 180, 50))
        else:
            m, half = self.floor
            across = 960
            if self.moved:
                across, m, half = 960 + 380, (m - 560) * 1.6 + 560 + 330, half * 1.6
            self.d.polygon([world.pt(across + dx * half, m + dy * half * 0.742, "cc") for dx, dy in ((-1, 0), (0, -1), (1, 0), (0, 1))],
                           fill=(75, 125, 110) if self.stage == 1 else (55, 60, 95))
        if self.place == "builder" and self.state == "scout" and self.stage == 1:
            x0, y0 = world.pt(960 - 310, 560 - 215, "cc")
            x1, y1 = world.pt(960 + 310, 560 + 215, "cc")
            self.d.ellipse((x0, y0, x1, y1), outline=(150, 60, 50), width=max(2, round(4 * sp.map)))
        if self.state == "scout":
            self.text("Battle starts in:", 960, 32, 28)
            if self.place == "home" or self.stage == 2:
                self.button("End Battle", 115, 848, 175, 50, RED, size=28)
        else:
            self.text("Battle ends in:", 960, 32, 28)
            late = self.age() > 25
            self.button("End Battle" if late else "Surrender", 115, 848, 175, 50, RED, size=28)
        self.d.rectangle((0, sp.y(905), w, h), fill=(40, 40, 45))
        colours = {"t": (200, 60, 60), "s": (40, 175, 190), "h": (60, 90, 220), "p": (150, 60, 210), "o": (60, 160, 90),
                   "x": (120, 120, 120)}
        for i in range(len(self.cards), len(self.cards) + 3):        # empty slots: only an outline
            x, s = self.card_x(i), sp.s
            self.d.rectangle((x - 54 * s, sp.y(918), x + 54 * s, sp.y(1068)), outline=(200, 200, 200), width=max(2, round(3 * s)))
        for i, (n, k, shown) in enumerate(self.cards):
            x, s = self.card_x(i), sp.s
            if self.real_bar and self.place == "builder":
                self.real_card(x, n, k, i in self.landed or k == "h" and self.stage == 2)       # a survivor keeps its bar
                continue
            box = (x - 54 * s, sp.y(918), x + 54 * s, sp.y(1068))
            fill = colours[k] if n > 0 else (120, 120, 120)
            if n <= 0 and k != "x" and (self.place == "builder" or k == "h"):           # stays coloured: its ability can be used
                fill = tuple(c // 2 for c in colours[k])
            self.d.rectangle(box, fill=fill, outline=(245, 245, 245), width=max(2, round(3 * s)))
            if self.place == "builder" and k != "x":     # like the real one: a blue lower edge while the troop waits
                self.d.rectangle((x - 52 * s, sp.y(1058), x + 52 * s, sp.y(1067)), fill=(55, 110, 200) if n > 0 else (75, 129, 34))
            if k == "s" and n > 0:
                self.siege_art(x, sp.y(980), self.siege)
            if k in "hs" and n > 0 and self.place == "home" and self.mode_buttons:       # air or ground
                self.d.rectangle((x - 8 * s, sp.y(1022), x + 50 * s, sp.y(1060)),
                                 fill=(110, 200, 60) if self.switched % 2 else (240, 250, 250), outline=(20, 40, 20), width=max(1, round(3 * s)))
            if k == "h" and i in getattr(self, "landed", {}) and self.place == "home" and self.health_bars:
                hp = self.hero_health(i)
                self.d.rectangle((x - 54 * s, sp.y(926), x + 54 * s, sp.y(951)), fill=(25, 25, 25))      # like the real one
                if hp > 0:
                    self.d.rectangle((x - 54 * s, sp.y(926), x - 54 * s + 108 * s * hp, sp.y(951)),
                                     fill=(80, 210, 40) if hp > .5 else (240, 200, 40) if hp > .25 else (225, 40, 30))
            if k == "o":                                 # one card for two camps
                y, t = sp.y(938), f"{n}x"
                self.d.text((x + 18 * s, y), t, font=ImageFont.load_default(max(9, round(30 * s))), fill=WHITE, anchor="mm",
                            stroke_width=max(1, round(3 * s)), stroke_fill=(20, 20, 20))
                self.words.append((t, int(x), int(y - 12 * s), int(x + 36 * s), int(y + 12 * s), 1.0))
            if shown and n > 0:
                f = ImageFont.load_default(max(9, round(30 * s)))
                self.d.text((x + 18 * s, sp.y(938)), f"x{n}", font=f, fill=WHITE, anchor="mm",
                            stroke_width=max(1, round(3 * s)), stroke_fill=(20, 20, 20))
                y = sp.y(938)
                self.words.append((f"x{n}", int(x), int(y - 12 * s), int(x + 36 * s), int(y + 12 * s), 1.0))

    def real_card(self, x, n, k, out):
        """Like a real picture: the card ends at 1066 with a blue edge, and a hero's card is raised and stays blue once it is out."""
        s, y, d = self.sp.s, self.sp.y, self.d
        up, blue = 26 * (out and k != "x"), (85, 145, 255)
        x0, x1 = round(x - 56 * s), round(x + 56 * s)
        d.rectangle((x0, y(912 - up), x1, y(1066)), fill=(20, 20, 30))
        body = (120, 120, 120) if k == "x" else blue if n > 0 or k == "h" else (130, 190, 60)
        d.rectangle((x0 + 2, y(914 - up), x1 - 2, y(1065)), fill=body)
        d.rectangle((x0 + 2, y(914 - up), x1 - 2, y(948 - up)), fill=(190, 70, 250) if k != "x" else (150, 150, 150))
        if k != "x":
            high = 2 * up if k == "h" else 0
            d.ellipse((x - 34 * s, y(965 - high), x + 34 * s, y(1040 - high)), fill=(150, 110, 90) if k == "h" else (70, 190, 60))
        if out and k != "x":
            top = 893 if k == "h" else 926
            inset = 9 * s if k == "h" else 2
            d.rectangle((x0 + inset, y(top), x1 - inset, y(top + 12 if k == "h" else top + 25)), fill=(140, 230, 20))

    def draw_popup(self, p):
        self.rect(960, 480, 1100, 760, (215, 210, 195) if p not in ("reload", "device") else (28, 30, 34))
        if p == "raided":
            self.text("Your village was raided!", 960, 400, 40)
            self.button("Okay", *self.POPUP_OK[p])
        elif p == "daily":
            self.text("Daily Reward!", 960, 200, 48)
            self.button("Claim", *self.POPUP_OK[p])
        elif p in ("offer", "news"):
            self.text("Special Offer" if p == "offer" else "Clash News", 960, 200, 48)
            self.button("$4.99" if p == "offer" else "Season", 960, 800, 300, 90)
            self.close(*self.POPUP_OK[p], "c")
        elif p in ("gems", "gold"):
            self.text("Not enough Gold" if p == "gold" else "Not enough Elixir", 960, 250, 40)
            self.text("Buy missing resources?", 960, 420, 34)
            self.button("350", 960, 800, 260, 90)
            self.close(*self.POPUP_OK[p], "c")
        elif p == "reload":
            self.text("Connection lost", 960, 420, 40)
            self.text("TRY AGAIN", *self.POPUP_OK[p], 34)
        elif p == "device":
            self.text("Another device is connecting", 960, 420, 40)
            self.text("RELOAD", *self.POPUP_OK[p], 34)
        elif p == "exit":
            self.text("Confirm Exit", 960, 400, 44)
            self.button("Cancel", 785, 668, 260, 90, (240, 150, 40))
            self.button("Okay", 1133, 668, 260, 90)
        elif p == "star":
            self.text("Star Bonus!", 960, 205, 48)
            self.text("Star Bonus received:", 960, 540, 30)
            for i, n in enumerate(self.star if self.place == "home" else self.star[:2]):
                self.text(str(n), 730 + 230 * i, 623, 40)
            self.button("Okay", *self.POPUP_OK[p])
        elif p == "pack":
            self.text("Snack Pack", 960, 205, 48)
            self.text("Tap to open" if getattr(self, "pack", 0) < 3 else "Tap to continue", 960, 780, 40)
        elif p == "gemchest":
            self.text("Treasure Chest", 960, 250, 40)
            self.button("Open  50", 960, 800, 300, 90)
            self.close(*self.POPUP_OK[p], "c")
        elif p == "tree_q":
            self.text("Remove Tree?", 960, 400, 44)
            self.button("Cancel", 785, 668, 260, 90, (240, 150, 40))
            self.button("Okay", 1133, 668, 260, 90)
        elif p == "talk":
            self.text("Welcome back, Chief. Look at this!", 960, 480, 36, (60, 60, 60))


def short(n):
    return f"{n:,}".replace(",", " ")

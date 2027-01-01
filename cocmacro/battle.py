"""Finding a base, dropping the army, and leaving once the loot is gone."""

import re

import cv2
import numpy as np

from . import account, presets, recipes
from .presets import SPELL_SPACE, TROOP_SPACE, TROOPS, in_order, kind_of, role
from .screens import attack_button, blue_button, classify, end_button, normal_match, read_screen, timer
from .vision import to_number

LONG_WAITS = ("maintenance", "break", "other_device", "under_attack")      # they do not count as being stuck
LOOT = ("gold", "elixir", "dark")
SEARCH_LIMIT = 60        # seconds without a match, then the search is cancelled and started again
DARK_WORTH = 60          # 1 dark elixir counts like 60 gold when loot is added up
# The buildable diamond when fully zoomed out, on the 1920x1080 reference screen.
MID, HALF_W, TOP, BOTTOM = (974, 525), 734, 515, 580
# Parts of the battle screen covered by buttons.
COVERED = [(0, 0, 340, 270), (1575, 0, 345, 280), (810, 0, 310, 105), (0, 750, 480, 200), (1600, 700, 320, 210),
           (0, 890, 1920, 190)]
SIDES = {"top left": ("left", "top"), "top right": ("top", "right"), "bottom right": ("right", "bottom"),
         "bottom left": ("bottom", "left")}
SIDE_ORDER = ("top right", "top left", "bottom right", "bottom left")      # one side = always the top right


# ---------------------------------------------------------------------- loot
def read_loot(sc):
    """The three numbers in the top left corner. The rows sit lower when the player's name takes more room, so they are
    counted from the words above them."""
    s = sc.space.s
    texts = sc.region(sc.space.box(0, 40, 330, 262, "l"), max(1.0, 1080 / sc.h))
    label = next((t for t in texts if "loot" in t.key), None)
    top = label.cy if label else 88 * s
    x0, _, x1, _ = sc.space.box(74, 100, 250, 200, "l")
    rows = [(y, v) for y, v in _loot_rows([t for t in texts if x0 - 4 * s <= t.x and t.cx < x1 and t.y > top + 6 * s], s) if y > top + 15 * s]
    if len(rows) >= 3:
        return dict(zip(LOOT, (v for _, v in rows)))
    out = {}
    for y, v in rows:
        d = (y - top) / s
        out.setdefault("gold" if d < 64 else "elixir" if d < 116 else "dark", v)
    return out


def _loot_rows(texts, s):
    """[(y, number)], each row from its left end. A loot event draws a cupcake and "2x" behind the number."""
    lines = []
    for t in sorted(texts, key=lambda t: t.cy):
        if lines and abs(lines[-1][0].cy - t.cy) < 14 * s:
            lines[-1].append(t)
        else:
            lines.append([t])
    out = []
    for line in lines:
        line.sort(key=lambda t: t.x)
        while line and to_number(line[0].raw) is None:
            line.pop(0)
        if not line:
            continue
        raw, end = line[0].raw, line[0].x + line[0].w
        for t in line[1:]:                               # "1 435" and "336": only whole thousands belong to it
            if t.x - end > 45 * s or to_number(t.raw) is None or len(re.sub(r"\W", "", t.raw)) % 3:
                break
            raw, end = raw + t.raw, t.x + t.w
        v = to_number(raw)
        if v is not None:
            out.append((line[0].cy, v))
    return out


def builder_gold(bot, sc):
    """The gold on a Builder Base result screen: the first row under Rewards. It counts up, so it is read until it
    stays the same. None if it could not be read."""
    was = None
    for _ in range(6):
        title, s = sc.find("Rewards:"), sc.space.s
        rows = sc.numbers((int(title.cx - 125 * s), int(title.cy + 38 * s), int(title.cx + 68 * s), int(title.cy + 92 * s))) if title else []
        now = rows[0][1] if rows else None
        if now is not None and now == was:
            break
        was = now
        bot.sleep(0.4)
        sc = bot.shot()
        if classify(sc) != "results":
            break
    return was


def star_bonus(bot, sc):
    """What the Star Bonus window gives, as {'gold': 140000, 'elixir': 0}. Two looks have to agree."""
    was = None
    for _ in range(4):
        title, s, now = sc.find("Star Bonus received"), sc.space.s, []
        if not title:
            return {}
        for t in sorted(sc.region((max(0, int(title.cx - 440 * s)), int(title.cy + 48 * s), int(title.cx + 440 * s), int(title.cy + 122 * s)),
                                  max(1.0, 1080 / sc.h)), key=lambda t: t.x):
            if not re.fullmatch(r"[\dOo ,.]+", t.raw.strip()):
                continue
            if now and t.x - now[-1][1] < 30 * s:         # "1 400" and "000"
                now[-1] = (now[-1][0] + t.raw, t.x + t.w)
            else:
                now.append((t.raw, t.x + t.w))
        now = [to_number(raw) for raw, _ in now]
        if now and now == was:
            break
        was = now
        bot.sleep(0.3)
        sc = bot.shot()
    names = ("gold", "elixir") if bot.cfg["mode"] == "builder" else LOOT
    return dict(zip(names, was)) if was and len(was) == len(names) and None not in was else {}


def cart_elixir(sc):
    """What waits in the Elixir Cart, from its window: the first number of "300000 / 300000", or None."""
    title, s = sc.find("Defense Rewards"), sc.space.s
    if not title:
        return None
    for t in sc.region((int(title.cx - 220 * s), int(title.cy + 15 * s), int(title.cx + 220 * s), int(title.cy + 65 * s)), max(1.0, 1080 / sc.h)):
        m = re.match(r"([\dOo ,.]+)/([\dOo ,.]+)$", t.raw.strip())
        now, most = (to_number(g) for g in m.groups()) if m else (None, None)
        if now is not None and most:
            if now > most:                               # the drop beside it was read as a digit
                now %= 10 ** len(str(most))
            return now if now <= most else None
    return None


def worth(loot):
    return loot.get("gold", 0) + loot.get("elixir", 0) + DARK_WORTH * loot.get("dark", 0)


def loot_ok(loot, rules, skipped=0):
    """How many of your minimums must be met: 'all', 'few' (two of them) or 'one'. Minimums drop by 10%
    after each `relax_after` skipped bases, so it never searches forever. 0 as maximum = no limit."""
    ease = 0.9 ** (skipped // rules["relax_after"]) if rules["relax_after"] else 1.0
    checks = []
    for r in LOOT:
        lo, hi = rules[r]
        if lo <= 0 and hi <= 0:
            continue
        v = loot.get(r)
        if v is None:
            checks.append(False)
            continue
        if hi > 0 and v > hi:
            return False
        if lo > 0:
            checks.append(v >= lo * ease)
    if not checks:
        return True
    need = {"all": len(checks), "few": min(2, len(checks)), "one": 1}[rules["match"]]
    return sum(checks) >= need


# ---------------------------------------------------------------------- where to drop
def covered(x, y, sp):
    """x, y in real pixels."""
    for bx, by, bw, bh in COVERED:
        x0, y0, x1, y1 = sp.box(bx, by, bw, bh)
        if (bw == 1920 or x0 <= x <= x1) and y0 <= y <= y1:
            return True
    return False


def corner(space, name, out):
    x, y = MID
    dx, dy = {"left": (-HALF_W, 0), "right": (HALF_W, 0), "top": (0, -TOP), "bottom": (0, BOTTOM)}[name]
    return np.array([space.w / 2 + (x + dx * out - 960) * space.map, (y + dy * out) * space.map])


def side_points(space, side, n, out=1.05):
    """n points along one side of the base, just outside the buildable area."""
    a, b = (corner(space, c, out) for c in SIDES[side])
    line = [a + (b - a) * t for t in np.linspace(0.04, 0.96, 60)]
    ok = [p for p in line if 12 < p[0] < space.w - 12 and 12 < p[1] < space.h and not covered(*p, space)]
    if not ok:
        return []
    idx = np.linspace(0, len(ok) - 1, n).round().astype(int) if n > 1 else [len(ok) // 2]
    return [(int(ok[i][0]), int(ok[i][1])) for i in idx]


STEPS = 72
BB_MID_Y, BB_HALF = 568, (690, 514)                      # the Builder Base platform, if it cannot be measured
BB_SLOPE = 0.742
BB_FLOORS = (((72, 50, 70), (92, 135, 140)), ((100, 20, 70), (150, 135, 170)),      # green in stage 1, purple in stage 2
             ((104, 70, 70), (116, 150, 135)))      # blue stone in a cave, where the rocks around it are only a stronger blue
BATTLE_BUTTON = (105, 975)
CARD_Y = 975                                             # where a card is tapped: above the button that changes its mode or troop, also when a picked card is raised


def floor(sc):
    """(middle x, middle y, half width, half height) in real pixels of the floor of a Builder Base. None if it cannot be seen
    as a whole: the view is not zoomed out, or too much stands on it. Tall grass and trees can cut it into pieces."""
    sp, z = sc.space, 540 / sc.h
    hsv = cv2.cvtColor(cv2.GaussianBlur(cv2.resize(sc.img, None, fx=z, fy=z, interpolation=cv2.INTER_AREA), (0, 0), 2.4), cv2.COLOR_BGR2HSV)
    best = None
    for low, high in BB_FLOORS:
        mask = cv2.morphologyEx(cv2.inRange(hsv, low, high), cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
        _, marks, st, _ = cv2.connectedComponentsWithStats(mask)
        if len(st) < 2:
            continue
        most = int(st[1:, 4].max())
        ys, xs = np.nonzero(np.isin(marks, [n for n in range(1, len(st)) if st[n, 4] > most * 0.08]))
        br, tr, bl, tl = (float(np.percentile(v, 99.8)) for v in (BB_SLOPE * xs + ys, BB_SLOPE * xs - ys, ys - BB_SLOPE * xs, -BB_SLOPE * xs - ys))
        left, right = -(bl + tl) / 2 / BB_SLOPE / z, (br + tr) / 2 / BB_SLOPE / z       # where its four sides meet
        ly, ry = (bl - tl) / 2 / z, (br - tr) / 2 / z
        half, mid = (right - left) / 2, (left + right) / 2
        off, lean = abs(mid - sp.w / 2) / sp.map, abs(ly - ry) / sp.map
        share = len(xs) / z / z / (2 * half * half * BB_SLOPE)
        # when both sides agree this well, much of it may be built over and a corner may be hidden
        real = 560 < half / sp.map < 960 and (off < 90 and lean < 40 and share > 0.3 or off < 150 and lean < 8 and share > 0.2)
        if real and (best is None or len(xs) > best[0]):
            best = (len(xs), (mid, (ly + ry) / 2, half, half * BB_SLOPE))
    return best[1] if best else None


def platform(sc):
    """floor(), or where it usually is. Troops can only be dropped on it, and how big it is on the screen differs."""
    sp = sc.space
    return floor(sc) or (sp.w / 2, BB_MID_Y * sp.map, BB_HALF[0] * sp.map, BB_HALF[1] * sp.map)


def ring(sc):
    """72 evenly spaced points around a Builder Base, near the edge of its platform. None where a button is.
    The red line is often only partly visible, so it can push a point further out but never pull it in."""
    sp, hull, turn = sc.space, sc.deploy_line(), np.linspace(0, 2 * np.pi, 361)[:-1]
    x, y, half_w, half_h = platform(sc)
    mid = np.array([x, y])
    edge = 1 / (np.abs(np.cos(turn)) / half_w + np.abs(np.sin(turn)) / half_h)       # the diamond
    far = edge * 0.91
    if hull is not None:
        line = np.concatenate([a + (b - a) * np.linspace(0, 1, 60)[:, None]
                               for a, b in zip(hull.astype(float), np.roll(hull, -1, axis=0))]) - mid
        where = np.round(np.degrees(np.arctan2(line[:, 1], line[:, 0]))).astype(int) % 360
        red = np.zeros(360)
        np.maximum.at(red, where, np.linalg.norm(line, axis=1) + 40 * sp.map)
        far = np.clip(red, far, edge * 0.96)
    loop = [mid + r * np.array([np.cos(a), np.sin(a)]) for a, r in zip(turn, far)]
    loop = np.array([*loop, loop[0]])
    dist = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(loop, axis=0), axis=1))])
    pts = [(int(np.interp(d, dist, loop[:, 0])), int(np.interp(d, dist, loop[:, 1])))
           for d in np.linspace(0, dist[-1], STEPS, endpoint=False)]
    return [p if 12 < p[0] < sp.w - 12 and sp.y(65) < p[1] < sp.y(868) and not covered(*p, sp) else None
            for p in pts]


def shape(points, n):
    """n places spread evenly around the ring: 4 make a square, 5 a pentagon and so on. The shape is turned so
    that its corners miss the buttons. Each place is a list: the corner first, then spots right next to it."""
    size = len(points)
    free = [i for i, p in enumerate(points) if p]
    if not free or n < 1:
        return []

    def off(a, b):
        return min((a - b) % size, (b - a) % size)
    best = None
    hole, after = max(((b - a) % size or size, b) for a, b in zip(free, free[1:] + free[:1]))
    if n > 1 and hole > size / n:                        # the troop bar hides a corner: spread over what is left
        ends = np.linspace(0, size - hole, n)
        best = (0, [min(free, key=lambda i: off(i, (after + w) % size)) for w in ends])
    for turn in np.arange(0, size / n, 0.5) if best is None else ():
        want = [(turn + k * size / n) % size for k in range(n)]
        got = [min(free, key=lambda i: off(i, w)) for w in want]
        cost = max(off(g, w) for g, w in zip(got, want))
        if best is None or cost < best[0]:
            best = (cost, got)
    return [[points[(i + d) % size] for d in (0, 1, -1, 2, -2) if points[(i + d) % size]] for i in best[1]]


# ---------------------------------------------------------------------- which card is what
def name_cards(xs, counts, army, sieges=None):
    """Matches the cards on the troop bar with the preset. The bar always goes troops, siege, heroes,
    spells; heroes and siege machines have no number. sieges = the cards that look like a siege machine.
    Returns [{'x','unit','kind','count'}]."""
    plain = [i for i, x in enumerate(xs) if x not in counts]
    first, last = (plain[0], plain[-1]) if plain else (len(xs), len(xs))
    troops = {u: n for u, n in army.items() if kind_of(u) == "troop"}
    spells = {u: n for u, n in army.items() if kind_of(u) == "spell"}
    siege = [u for u in army if kind_of(u) == "siege"]
    cards = []
    for i, x in enumerate(xs):
        n = counts.get(x)
        if n is None and first <= i <= last:
            cards.append({"x": x, "unit": "", "kind": "hero", "count": 1})
            continue
        if not plain:                                       # no heroes: spells start where troops run out
            group = "spell" if i >= len(xs) - len(spells) else "troop"
        else:
            group = "troop" if i < first else "spell"
        cards.append({"x": x, "unit": "", "kind": group, "count": n or 1})
    for group, wanted in (("troop", dict(troops)), ("spell", dict(spells))):
        mine = [c for c in cards if c["kind"] == group]
        for c in mine:                                      # exact counts first
            u = next((u for u, n in wanted.items() if n == c["count"]), None)
            if u:
                c["unit"] = u
                wanted.pop(u)
        for c in mine:                                      # then whatever is left, in order
            if not c["unit"] and wanted:
                c["unit"] = next(iter(wanted))
                wanted.pop(c["unit"])
    first_hero = next((c for c in cards if c["kind"] == "hero"), None)
    if sieges is not None:
        for c in cards:
            if c["x"] in sieges:
                c.update(unit=siege[0] if siege else "", kind="siege", count=1)
    elif siege and first_hero:
        first_hero.update(unit=siege[0], kind="siege")
    return cards


# ---------------------------------------------------------------------- is it the right army?
def slide(bot, sc, right):
    """Drags the troop bar to its right or left end. Many kinds of troops do not fit on a narrow screen."""
    y, a, b = sc.space.y(1000), int(sc.w * 0.88), int(sc.w * 0.12)
    bot.check()
    bot.dev.swipe((a, y) if right else (b, y), (b, y) if right else (a, y), 500)
    bot.sleep(0.5)


def shifted(sc, xs, far):
    """How far the bar moved between two pictures, 0 if that is not clear. Compares everything that both of them
    show, with the numbers, because single cards can look the same."""
    s = sc.space.s
    left, right, y0, y1 = int(xs[0] - 50 * s), sc.w, sc.space.y(915), sc.space.y(1060)
    a, b = (cv2.resize(p.img[y0:y1], (sc.w, 24), interpolation=cv2.INTER_AREA).astype(np.int16) for p in (sc, far))
    least, best = int(3 * 116 * s), (14, 0)              # at least three cards must be in both
    for m in range(0, right - left - least):
        off = float(np.abs(a[:, left + m:right] - b[:, left:right - m]).mean())
        best = min(best, (off, m))
    return best[1]


def hidden_cards(bot, sc, xs):
    """The cards past the right edge, as ([x], {x: number}, {siege x}, {x: picture}, how far the bar moves). Their x
    goes on counting to the right of the screen."""
    s = sc.space.s
    if len(xs) < 7 or xs[-1] + 170 * s < sc.w:           # there would have been room for one more
        return [], {}, set(), {}, 0
    slide(bot, sc, True)
    far = bot.shot()
    move = shifted(sc, xs, far)
    new = [x for x in far.cards() if x + move > xs[-1] + 60 * s] if move > 20 * s else []
    counts = far.card_counts(new, careful=True) if new else {}
    out = ([x + move for x in new], {x + move: n for x, n in counts.items()}, {x + move for x in new if far.is_siege(x)},
           {x + move: far.patch(far.card_box(x)).copy() for x in new}, move if new else 0)
    slide(bot, sc, False)
    return out


def read_bar(bot, preset, again=False):
    """The cards on the troop bar, named after the preset. Reading the small numbers is slow, and the bar stays the
    same from base to base, so it is only read again when it looks different."""
    sc = bot.bar_shot()
    xs, plan = sc.cards(), (preset["id"], dict(preset["army"]))
    looks = [cv2.resize(sc.patch(sc.card_box(x)), (24, 24), interpolation=cv2.INTER_AREA).astype(np.int16) for x in xs]
    old = bot.bar
    if not again and old and old["plan"] == plan and len(old["xs"]) == len(xs) and \
            all(abs(a - b) < 6 for a, b in zip(old["xs"], xs)) and \
            all(np.abs(a - b).mean() < 14 for a, b in zip(old["looks"], looks)):
        return sc, [dict(c) for c in old["cards"]]
    more, numbers, sieges, pictures, move = hidden_cards(bot, sc, xs)
    cards = name_cards(xs + more, sc.card_counts(xs, careful=True) | numbers, preset["army"],
                       {x for x in xs if sc.is_siege(x)} | sieges)
    bot.bar = {"plan": plan, "xs": xs, "looks": looks, "cards": [dict(c) for c in cards], "pictures": pictures, "move": move}
    bot.log.debug("Cards: %s", [(c["unit"] or c["kind"], c["count"]) for c in cards])
    return sc, cards


def mismatch(cards, army):
    """Why these cards are clearly another army, or "". Only your own troops count. Spells, the siege machine and the Clan
    Castle never stop an attack, and neither does a small difference."""
    plan = {u: n for u, n in army.items() if kind_of(u) == "troop"}
    seen = [c["count"] for c in cards if c["kind"] == "troop"]
    left, right = list(seen), 0
    size = {u: n * TROOPS[u][0] for u, n in plan.items()}
    for u in sorted(plan, key=lambda u: -size[u]):
        hit = min((n for n in left if abs(n - plan[u]) <= max(1, plan[u] // 5)), key=lambda n: abs(n - plan[u]), default=None)
        if hit is not None:
            left.remove(hit)
            right += size[u]
    if right >= 0.5 * sum(size.values()):
        return ""
    return f"the troops on the bar are {', '.join(map(str, seen)) or 'missing'}, but it needs " \
           f"{', '.join(f'{n} {u}' for u, n in plan.items())}"


def check_army(bot, preset):
    """Returns the cards if the army on the troop bar is the chosen one. Otherwise raises WrongArmy, before
    anything is dropped."""
    from .bot import Stuck, WrongArmy
    sc, cards = read_bar(bot, preset)
    why = mismatch(cards, preset["army"])
    if why:                                              # one bad look must not stop the farming
        bot.sleep(0.5)
        sc, cards = read_bar(bot, preset, again=True)
        why = mismatch(cards, preset["army"])
    if not cards:
        bot.save_shot("no-cards")
        leave(bot, bot.shot())
        raise Stuck("The troop bar could not be read")
    if why and bot.sure:                                 # it was compared on the army screen, where the numbers are clearer
        bot.log.info("The troop bar was not read well: %s", why)
    elif why:
        raise WrongArmy(why)
    return cards


def fix_army(bot, preset, problem):
    """After WrongArmy: leaves the base, then asks, loads the saved army once more, or stops."""
    from .bot import Fatal
    bot.save_shot("wrong-army")
    bot.log.info("Not attacking with %s: %s", preset["name"], problem)
    bot.go_village()
    bot.bar = None
    if not bot.reloaded:                                 # another saved army, or the link, can bring the right one
        bot.reloaded, bot.listed = True, False
        bot.want = "backup" if bot.on_backup else "main"
        return
    if bot.imported and preset["link"]:
        bot.dev.open_link(preset["link"])
    raise Fatal(f"Stopped before attacking: {preset['name']} is not the army in the game, because {problem}. The macro "
                "opened the right army in the game. Load it there, then press Start.")


# ---------------------------------------------------------------------- home village
def home_attack(bot, preset):
    """One attack from village to results. Returns the loot taken, or None if there was no battle."""
    from .bot import WrongArmy
    while True:
        plan = bot.army("home")
        if bot.loaded_for not in (None, (plan["id"], plan["army"])) and not bot.want:
            bot.want = "backup" if bot.on_backup else "main"     # you picked or edited another army in between
            bot.reloaded = bot.imported = bot.listed = False
        if not start_search(bot):
            return None
        preset = bot.army("home")                        # it can have changed on the army screen
        bot.loaded_for = (preset["id"], preset["army"])
        try:
            loot = search(bot)
            if loot is None:
                return None
            start = bot.clock.time()
            drop_army(bot, preset)
            bot.reloaded = bot.imported = bot.listed = False
            break
        except WrongArmy as e:
            fix_army(bot, preset, e)
    taken = watch(bot, loot, start, preset)
    bot.stats["attacks"] += 1
    for r in LOOT:
        bot.stats[r] += taken.get(r, 0)
    bot.log.info("Attack %d done. Took %s gold, %s elixir, %s dark elixir", bot.stats["attacks"],
                 *(f"{taken.get(r, 0):,}" for r in LOOT))
    return taken


def open_menu(bot):
    """Presses the village's Battle button."""
    bot.village_zoom()
    sc = bot.recent()
    t = attack_button(sc)
    if not t:                                            # the menu itself, badly read, has the Ranked button near here
        sc.add(sc.region(sc.space.box(0, 380, 560, 700, "l")))
        t = attack_button(sc)
        if not t and (sc.find("Find a Match", "Multiplayer", "Join Tournament") or sc.says("ranked") or blue_button(sc, BATTLE_BUTTON)):
            return bot.sleep(1)
    if t:
        return bot.press(t, 1.2)
    bot.tap_ref(*BATTLE_BUTTON)
    bot.sleep(1.2)


def wait_battle(bot, t):
    """Presses the button that starts a search, then looks for only the words over the battle's clock, which is much quicker
    than reading whole screens. Gives up after a few seconds: the caller looks at everything then."""
    bot.press(t, 3)
    for _ in range(3):
        if bot.until(timer, 2) or classify(bot.screen) not in ("unknown", "loading"):
            return


def start_search(bot):
    from .bot import Fatal, Stuck
    bot.do("Opening the attack menu")
    end, army_taps, normal, unsure, lost, switches = bot.clock.time() + 100, 0, False, 0, 0, 0
    since = None                                         # when the search began
    while bot.clock.time() < end:
        sc = bot.recent()
        state = classify(sc)
        if state == "scouting" or state == "prepare" and bot.mine:
            bot.refused = bot.cancels = 0
            return True
        if state == "village":
            normal = False
            open_menu(bot)
        elif state == "builder_menu":                    # only the Builder Base has this one
            if not bot.travel("home", here="builder"):
                raise Fatal("The game is in the Builder Base, and the macro could not sail home. Sail there by hand, then press Start.")
            end = bot.clock.time() + 100
        elif state == "attack_menu":
            t = normal_match(sc)
            if t:
                normal = bot.press(t, 1.5)
                continue
            unsure += 1
            if unsure < 3 and not sc.find("Find a Match") and sc.find("Multiplayer"):
                bot.tap_text(sc.find("Multiplayer"))     # the menu can open on another tab
            if unsure > 3:
                bot.save_shot("attack-menu")
                raise Fatal("Stopped: could not tell the normal Find a Match button from Ranked. Ranked is never started.")
            bot.sleep(1)
        elif state == "army" and (not normal or sc.says("ranked", "legend league")):
            unsure += 1                                  # not opened from the normal button: do not start it
            if unsure > 3:
                bot.save_shot("army-screen")
                raise Fatal("Stopped: could not tell if this army screen is for a normal battle. Ranked is never started.")
            bot.close_window(sc)
        elif state == "army":
            if not bot.space_read:                       # once per run
                bot.space_read, plan = True, bot.army("home")
                if account.fit_space(bot, plan["level"]) and bot.army("home")["army"] != plan["army"] and not bot.want:
                    bot.want = "backup" if bot.on_backup else "main"     # an army that was made for the other size
            if not bot.want and not army_taps and not still_loaded(bot, sc):
                bot.log.info("Another army is loaded in the game now")
                bot.want, bot.reloaded, bot.imported, bot.listed = "backup" if bot.on_backup else "main", False, False, False
            if bot.want:
                switches += 1
                if switches > 8:
                    raise Fatal("Stopped: the chosen army could not be loaded in the game. Load it there, then press Start.")
                bot.sure = False
                switch_army(bot, sc)
                end = bot.clock.time() + 100             # going through the list and loading takes long
                continue
            army_taps += 1
            if army_taps == 1:
                check_full(bot, sc)
            if army_taps == 1 and bot.cfg["request_troops"]:
                request_troops(bot, sc)
                continue
            if army_taps > 4:
                bot.refused += 1                         # a game that hangs ignores the button too
                if bot.refused < 2:
                    raise Stuck("The game would not start a battle")
                raise Fatal("The game would not start a battle. Check that your army is full, then press Start.")
            bot.mine = True
            bot.do("Searching for a base")
            since = bot.clock.time()
            end = since + SEARCH_LIMIT + 15              # a minute for the search itself
            wait_battle(bot, sc.find("Attack!", box=sc.space.box(1350, 780, 570, 260)))
        elif state == "dialog" and sc.says("shield", "guard"):
            t = sc.find("Okay", "Attack", "Continue")
            if bot.cfg["safety"]["break_shield"] and t:
                bot.log.info("Attacking with a shield on, so the shield ends")
                bot.tap_text(t)
                bot.sleep(2)
            else:
                raise Fatal("Your shield is on and 'Attack with a shield' is off.")
        elif sc.says("train an army", "army is empty", "no troops"):
            raise Fatal("Your army is empty. Load the preset's army on the Attacks page first.")
        elif state in ("unknown", "loading"):
            bot.waiting("a base to show up", sc, state)
            if since is not None and bot.cancel_search(sc, since):
                since, end = bot.clock.time() - SEARCH_LIMIT + 10, bot.clock.time() + 100    # pressed again if it stays
                army_taps = min(army_taps, 1)
                continue
            lost = lost + 1 if state == "unknown" and not bot.mine else 0
            if lost > 3:                                 # nothing was searched yet, so these are not the clouds
                bot.handle(state, sc, lost)
            else:
                bot.sleep(0.5)                           # clouds while searching
        else:
            before = bot.clock.time()
            bot.handle(state, sc)
            if state == "gem_offer" and army_taps:       # the game offers gems for the gold that a search costs
                bot.broke = True
                return False
            if state in LONG_WAITS:
                end += bot.clock.time() - before
    raise Stuck("The search did not start")


def check_full(bot, sc):
    """Tells you when the army is not full. The camps are the "x/y" with a big y, your spells the one of 11."""
    from .bot import Fatal
    level = bot.army("home")["level"]
    camps = account.camps(sc, level).get("troops", 0)
    if camps > TROOP_SPACE[level]:
        raise Fatal(f"Stopped: your camps hold {camps} troops, but the army is for Town Hall {level}. Pick your Town Hall's army "
                    "on the Attacks page.")
    short = []
    for have, top in account.counters(sc):
        name = "troops" if top == camps > 0 else "spells" if top == SPELL_SPACE[level] else ""
        if name and have < top:
            short.append(f"{name} {have} of {top}")
    if short and not bot.army_short:
        bot.alert(f"Your army is not full: {', '.join(short)}. Fix it in the game. The macro keeps attacking with what is there.")
    bot.army_short = bool(short)


ALMOST = set()                                           # armies that this account cannot have exactly as planned


def still_loaded(bot, sc):
    """False if the army on the army screen is not the one from the last attack any more."""
    share = recipes.fit(recipes.loaded(sc), bot.army("home")["army"])
    return bot.share is None or share is None or share >= bot.share - 0.08


def switch_army(bot, sc):
    """Makes sure that the right army is loaded, from the army screen: the one that is there, one of your saved ones, or
    else the army's own link. Loading an army is free."""
    from .bot import Fatal
    back = bot.want == "main"
    name, plan = bot.cfg["armies"][bot.want], bot.preset_of("home") if back else bot.backup_of() if bot.backup_of else None
    army = plan["army"] if plan else None
    share = recipes.fit(recipes.loaded(sc), army) if army else None
    picked, bot.picked = bot.picked, False               # one of your saved armies with the right numbers was loaded just now
    for _ in range(3 if picked else 0):
        if share is not None and share >= recipes.EXACT:
            break
        bot.log.debug("The army screen reads %s, %s of the plan", recipes.loaded(sc), share)
        bot.sleep(0.7)                                   # its numbers can still be changing
        sc = bot.shot()
        share = recipes.fit(recipes.loaded(sc), army) if army else None
    known = (getattr(bot.dev, "serial", id(bot.dev)), tuple(sorted(army.items()))) if army else None
    if bot.imported and share is not None and share >= recipes.CLOSE:
        ALMOST.add(known)                                # it came from the link, so this is as close as it gets
    least = recipes.CLOSE if known in ALMOST or not (plan and plan["link"]) else recipes.EXACT
    ready = share is not None and share >= least or picked and (share is None or share >= recipes.FITS)
    team = recipes.heroes(sc) if ready else None
    link = plan and plan["link"] and not bot.imported
    if ready and team and not team[0] and "=h" in plan["link"]:
        if link:                                         # saved armies can have no heroes, the link brings them
            bot.log.info("The army has no heroes")
            bot.imported = True
            recipes.import_army(bot, plan)
            return
        bot.alert("No heroes are picked in the game. Add them on the army screen. The macro attacks without them until then.")
    if ready and bot.imported and name not in bot.saved_as:      # it came from the link: saved under its own name, once
        bot.saved_as.add(name)
        recipes.keep(bot, name, army)
        return
    if ready and not bot.reloaded:
        bot.log.info("%s is loaded in the game", plan["name"])
    elif not bot.listed:
        bot.listed = True
        bot.do("Looking through your saved armies")
        if not ready and share is not None:
            bot.log.info("The army in the game is not %s", plan["name"])
        if recipes.use_saved(bot, sc, name, army, least):
            bot.picked = bool(army)
            if not army:
                loaded_now(bot, back)
            elif classify(bot.screen) != "army":         # the army screen without its Attack! button
                bot.go_village()
        elif link:                                       # no way around it, so right from here
            bot.imported, bot.listed = True, False       # some screens only save it, so then it is on the list
            recipes.import_army(bot, plan)
        else:
            bot.go_village()
        return
    elif link:
        bot.imported, bot.listed = True, False           # some screens only save it, so then it is on the list
        recipes.import_army(bot, plan)
        return
    elif not back and not ready:
        raise Fatal(f'Stopped: the attacks took too little loot, and a saved army called "{name}" could not be loaded. '
                    "Save your second army in the game under that name.")
    elif back and share is not None and not ready:
        raise Fatal(f"Stopped before attacking: none of the armies in the game is {plan['name']}, and it could not be imported. "
                    "Press Send army to game on the Attacks page, load that army in the game, then press Start.")
    bot.share, bot.sure = share, ready
    loaded_now(bot, back)                                # the troop bar is checked before the attack as well


def loaded_now(bot, back):
    bot.want, bot.on_backup, bot.listed = None, not back, False


def request_troops(bot, sc):
    """Asks the clan for troops. While the request is recharging, that same button costs gems and
    shows a number, so it is only pressed when nothing at all is written on or near it."""
    sp = sc.space
    area = sp.box(1590, 780, 240, 105, "r")
    if any(ch.isdigit() for t in sc.region(area, max(1.5, 1620 / sc.h)) for ch in t.raw) or \
            sc.has_gem(area):
        return
    p = cv2.cvtColor(sc.patch(sp.box(1640, 805, 130, 62, "r")), cv2.COLOR_BGR2HSV)
    if float(((p[..., 0] > 32) & (p[..., 0] < 50) & (p[..., 1] > 110)).mean()) < 0.25:
        return                                           # not the green button (already asked, or no clan)
    bot.tap_ref(1705, 838, "r")
    sc = bot.look(lambda s: s.find("Send"))
    send = sc.find("Send")
    if send and sc.says("request") and not sc.says("gems"):
        bot.tap_text(send)
        bot.log.info("Asked the clan for troops")
        bot.sleep(1)
    elif classify(sc) != "army":
        bot.close_window(sc)


def next_button(bot, sc, spot):
    """The middle of the Next button, or None. Its words are read once. After that, looking the same is enough."""
    if spot and np.abs(sc.patch(spot["box"]).astype(np.int16) - spot["looks"]).mean() < 12:
        return spot
    t = next((t for t in sc.region(sc.space.box(1500, 720, 420, 190, "r")) if t.key == "next"), None)
    if not t:
        return None
    box = (t.x, t.y, t.x + t.w, t.y + t.h)
    return {"text": t, "box": box, "looks": sc.patch(box).astype(np.int16)}


def search(bot):
    """Presses Next until a base has enough loot. Before that decision, only the three loot numbers are read."""
    from .bot import Fatal, Stuck
    rules, skipped, blank, spot, last, tapped = bot.cfg["loot"], 0, bot.clock.time(), None, None, -99
    unread, broke = 0, False

    def skip():
        nonlocal skipped, blank, last, tapped
        skipped += 1
        bot.tap_text(button["text"])
        blank = tapped = bot.clock.time()
        last = loot
        bot.sleep(0.5)
    while True:
        sc = bot.shot()
        button, now = next_button(bot, sc, spot), bot.clock.time()
        loot = read_loot(sc) if button else {}
        if now - tapped < 5 and (not button or "gold" not in loot or loot == last):
            bot.sleep(0.15)                              # the clouds, or still the base before
            continue
        if button and "gold" not in loot and now - blank > 10:
            bot.log.info("Could not read this base's loot, so it is skipped")
            bot.save_shot("loot")
            unread += 1
            if unread >= 8:                              # every Next costs gold
                raise Stuck("The loot of 8 bases in a row could not be read")
            skip()
            continue
        if not button or "gold" not in loot:
            state = classify(sc)
            loot = loot or read_loot(sc)
            if state == "prepare" and loot and now - blank > 18:
                bot.save_shot("no-next")
                raise Fatal("Stopped: this battle has no Next button, so it may not be a normal one. Nothing was dropped.")
            if state in ("unknown", "loading", "scouting", "prepare"):
                if bot.cancel_search(sc, blank):
                    return None
                if now - blank > SEARCH_LIMIT + 5:
                    bot.save_shot("search")
                    raise Stuck("No base showed up")
                bot.waiting("a base with a Next button and readable loot", sc, state)
                bot.sleep(0.4)
                continue
            if state == "village":
                return None
            if state == "battle":                        # the 30 seconds ran out
                return loot if loot and spot else None
            if now - blank > 90:
                bot.save_shot("search")
                raise Stuck("Something stays open in front of the bases")
            bot.handle(state, sc)
            if state == "gem_offer" and last:
                broke = True
            continue
        if loot == last and not broke and read_screen(sc) == "gem_offer":       # Next did nothing: no gold for it
            broke = True
            bot.handle("gem_offer", sc)
            continue
        unread, spot = 0, button                         # only normal battles have a Next button
        good = broke or loot_ok(loot, rules, skipped)
        if not good or any(rules[r][1] for r in LOOT):   # numbers count up when a base appears, so a no is read twice
            again = read_loot(bot.shot())
            if again != loot:
                continue
        bot.stats["searches"] += 1
        bot.do(f"Looking at base {skipped + 1}: {loot.get('gold', 0):,} gold, {loot.get('elixir', 0):,} elixir, "
               f"{loot.get('dark', 0):,} dark elixir")
        if good:
            if broke:
                bot.log.info("No gold left for another search, so this base is attacked")
            bot.log.info("Attacking a base with %s gold, %s elixir, %s dark elixir",
                         *(f"{loot.get(r, 0):,}" for r in LOOT))
            bot.zoom_out(quick=True)
            return loot
        skip()


def _changed(a, b):
    return a.shape != b.shape or float(np.abs(a.astype(np.int16) - b).mean()) > 7


def _new_bar(before, sc, x):
    """Did this card get a health bar, or another picture? A card that is only selected moves up a little."""
    s = sc.space.s
    core = before[2:int(52 * s), 2:-2]                   # without the button at the bottom: it changes when it is pressed
    x0, y0, x1, y1 = sc.card_box(x)
    after = sc.patch((max(0, int(x0 - 5 * s)), int(y0 - 34 * s), int(x1 + 5 * s), min(sc.h, int(y1 + 8 * s))))
    if after.shape[0] < core.shape[0] or after.shape[1] < core.shape[1]:
        return True
    _, _, (dx, dy), _ = cv2.minMaxLoc(cv2.matchTemplate(after, core, cv2.TM_SQDIFF))
    rows = np.abs(after[dy:dy + core.shape[0], dx:dx + core.shape[1]].astype(np.int16) - core).mean(axis=(1, 2))
    k = max(3, int(6 * s))                               # a bar is a few rows that changed a lot
    return float(np.convolve(rows, np.ones(k) / k, "valid").max()) > 28


class Drop:
    """Drops one army, card by card, and checks that the troops really came out."""

    def __init__(self, bot, preset):
        self.bot, self.preset = bot, preset
        self.cards = check_army(bot, preset)
        sc = bot.screen
        self.space = sc.space
        if not bot.cfg["drop_siege"]:                    # its card stays on the bar
            self.cards = [c for c in self.cards if c["kind"] != "siege"]
        bar = bot.bar or {"pictures": {}, "move": 0}
        self.move, self.at = bar["move"], 0              # how far the bar can slide, and where it is now
        self.start = {c["x"]: bar["pictures"].get(c["x"], sc.patch(sc.card_box(c["x"]))).copy() for c in self.cards}
        # Cards that look like they have a health bar already, or that are past the edge, where that is not known.
        self.green = {c["x"] for c in self.cards if c["x"] > sc.w - 50 * self.space.s or sc.health_bar(c["x"])}
        self.light = float(sc.img.mean())
        self.sides = SIDE_ORDER[:preset["sides"]]
        self.out, self.proved, self.over = bot.drop_out, False, False      # how far out, does that work, did the battle end
        self.heroes_at = None                            # when the first hero came out
        self.bars, self.used, self.down, self.moved = {}, set(), set(), set()     # hero cards: health bars, abilities used, dropped

    def plain(self):
        """Cards without a number: heroes and the siege machine. Only heroes have a health bar."""
        return [c for c in self.cards if c["kind"] in ("hero", "siege")]

    def heroes(self):
        """The heroes that came along. One that is upgrading is simply not on the troop bar."""
        named = [c for c in self.cards if c["kind"] == "hero"]
        return [c for c in self.plain() if c["x"] in self.bars or c in named and c["x"] in self.used] or named

    def seen(self, card):
        """Where a card is on the screen now, or None if it is past an edge."""
        x, half = card["x"] - self.at, 50 * self.space.s
        return x if half < x < self.space.w - half else None

    def show(self, card):
        """Slides the bar when this card is past an edge. Returns its place on the screen."""
        if self.seen(card) is None and self.move:
            slide(self.bot, self.bot.screen, not self.at)
            self.at = 0 if self.at else self.move
        return card["x"] - self.at

    def check_heroes(self, sc):
        """Uses a hero's ability when its health gets low."""
        if self.at != self.move:                         # their health bars are remembered where they end up
            return
        low = self.bot.cfg["hero_low"] / 100
        for c in self.plain():
            x = c["x"]
            if x not in self.down or x in self.used:
                continue
            if x not in self.bars:
                bar = sc.health_bar(self.seen(c)) if self.seen(c) else None
                if bar:
                    self.bars[x] = bar
                    self.agree()
                continue
            health = sc.health(self.bars[x])
            self.moved |= {x} if health < 0.95 else set()
            if 0.02 < health <= low:
                self.ability(c)
                self.bot.log.info("Used a hero's ability at %.0f%% health", health * 100)

    def agree(self):
        """All bars sit at the same height, so one that does not was something else."""
        mid = sorted(y for y, _, _ in self.bars.values())[len(self.bars) // 2]
        self.bars = {x: b for x, b in self.bars.items() if abs(b[0] - mid) <= 8 * self.space.s}

    def ability(self, card):
        self.used.add(card["x"])
        self.select(card)
        self.bot.pace()

    def wait(self, seconds):
        """Waits between steps, with an eye on the heroes that are already fighting."""
        end = self.bot.clock.time() + seconds
        while self.bot.clock.time() < end:
            if self.down - self.used:
                self.check_heroes(self.bot.shot())
            self.bot.sleep(max(0.05, min(0.7, end - self.bot.clock.time())))

    def select(self, card):
        self.bot.tap(self.spot(card))

    def menu(self, sc):
        """True if the "Change Troops" window is open. It opens when a card that is picked already is tapped again, and
        the game picks the next card by itself. Everything behind it is dark."""
        return float(sc.img.mean()) < 0.75 * self.light and \
            any("changetroop" in t.key for t in sc.region((0, sc.space.y(560), sc.w, sc.space.y(720))))

    def close_menu(self, sc, p=None):
        """A tap on the map closes it and drops nothing. The card stays picked."""
        if not self.menu(sc):
            return False
        p = p or next(iter(self.points("middle", 1, self.out)), None)
        if p:
            self.bot.log.debug("Closed the window that changes a troop")
            self.bot.tap(p, closing=True)
            self.bot.pace()
        return bool(p)

    def place(self, card, pts):
        """Picks the card and drops one at each point, with a pause after every tap. Looks at the screen every few
        seconds: a hero can need its ability, and nothing may be tapped once the battle is over. False if it is."""
        bot, looked = self.bot, self.bot.clock.time()
        if card["kind"] == "hero" and pts and self.heroes_at is None:
            self.heroes_at = looked
        self.select(card)
        bot.pace()
        if card["kind"] in ("hero", "siege") and pts:
            self.close_menu(bot.shot(), pts[0])
        for p in pts:
            if bot.clock.time() - looked > 3:
                sc = self.look()
                if not sc:
                    return False
                looked, used = bot.clock.time(), len(self.used)
                self.check_heroes(sc)
                if len(self.used) > used:                # that picked the hero's card
                    self.select(card)
                    bot.pace()
            bot.tap(p, closing=True)                     # in a battle there is no resource list with + buttons
            bot.pace()
        return True

    def points(self, how, n, out):
        per = [max(1, n // len(self.sides) + (i < n % len(self.sides))) for i in range(len(self.sides))]
        pts = []
        for side, k in zip(self.sides, per):
            line = side_points(self.space, side, max(k, 9), out)
            if not line:
                continue
            if how == "middle":
                pts += [line[len(line) // 2]] * k
            elif how == "ends":
                pts += [line[1] if i % 2 == 0 else line[-2] for i in range(k)]
            else:
                pts += [line[round(i * (len(line) - 1) / max(1, k - 1))] if k > 1 else line[len(line) // 2]
                        for i in range(k)]
        return pts[:n]

    def look(self):
        """A new screenshot, or None when the troop bar is gone. Then nothing may be tapped any more: in the
        village those same spots are something else."""
        for _ in range(3):
            sc = self.bot.shot()
            if self.close_menu(sc):
                continue
            seen = sc.cards()
            if any(abs(x - c["x"] + self.at) < 12 * self.space.s for x in seen for c in self.cards):
                return sc
            self.bot.sleep(0.3)
        self.over = True
        self.bot.log.info("The troop bar is gone, so nothing more is dropped")
        return None

    def spot(self, card):
        return self.show(card), self.space.y(CARD_Y)

    def out_now(self, sc, card):
        """True if a card without a number looks used or different than before the battle."""
        x = card["x"] - self.at
        return bool(sc.card_used(x) or _new_bar(self.start[card["x"]], sc, x) or card["x"] not in self.green and sc.health_bar(x))

    def drop(self, card, how, count=None):
        """Drops `count` (or all) of a card. If nothing comes out, moves further out and retries."""
        bot = self.bot
        want = min(count or card["count"], card["count"])
        mine, outs = self.sides, tuple(dict.fromkeys((self.out, 1.05, 1.12, 1.2, 0.97, 0.9)))      # maps are not the same size on every screen
        other = [[s] for s in SIDE_ORDER if s not in mine]                  # the base can leave no room on this side
        for sides, out in [(mine, o) for o in outs] + [(s, o) for o in (self.out, 1.12) for s in other]:
            self.sides = sides
            pts = self.points(how, want, out)
            bot.check()
            if not pts:
                continue
            if not self.place(card, pts):
                return False
            if self.proved and want < card["count"]:      # only a part of them: the rest follows and is checked
                card["count"] -= want
                return True
            sc = self.look()
            if not sc:
                return False
            if sc.card_used(card["x"] - self.at):
                card["count"] = 0
                self.down.add(card["x"])
                self.out = bot.drop_out = out                # the next base is the same size
                self.proved = True
                return True
            if card["kind"] in ("hero", "siege"):
                self.down.add(card["x"])
                if self.out_now(sc, card):
                    card["count"] = 0
                    return True
                continue
            now = sc.count_of(card["x"] - self.at)
            if now is None and want < card["count"]:      # not readable: more of them now would come out too early
                card["count"] -= want
                return True
            if now is not None and now < card["count"]:
                left_of_want = want - (card["count"] - now)
                card["count"] = now
                self.out = bot.drop_out = out                # the next base is the same size
                self.proved = True
                if left_of_want <= 0:
                    return True
                want = left_of_want                      # some landed on a bad spot: do the rest again
        if card["count"]:
            self.sides = mine
        return card["count"] == 0

    def drop_heroes(self):
        """The siege machine and all heroes in one go, then one look at all of them."""
        todo = [c for c in self.cards if c["kind"] in ("siege", "hero") and c["count"]]
        todo.sort(key=lambda c: c["kind"] == "hero")
        if todo:
            self.show(todo[-1])
        if any(self.seen(c) is None for c in todo):      # not all on the screen together: one by one
            for c in todo:
                self.drop(c, "line" if c["kind"] == "hero" else "middle")
            return
        for c in todo:
            if not self.place(c, self.points("line" if c["kind"] == "hero" else "middle", 1, self.out)):
                return
        sc = self.look() if todo else None
        for c in todo if sc else ():
            self.down.add(c["x"])
            if self.out_now(sc, c):
                c["count"] = 0
        for c in todo:
            if c["count"] and not self.over:
                self.drop(c, "line" if c["kind"] == "hero" else "middle")
        if todo and not self.over and "heroes" not in self.bot.bb_seen:
            self.bot.bb_seen.add("heroes")
            self.bot.save_shot("heroes-out")             # how their cards really look once they are out
        late = [c for c in todo if c["count"]]
        if late and not self.over:
            self.bot.log.info("%d of %d heroes and siege machines did not come out", len(late), len(todo))
            self.bot.save_shot("hero-not-out")

    def rest(self):
        """Troops without a step of their own: tanks first, fragile ones last."""
        for c in sorted((c for c in self.cards if c["kind"] == "troop" and c["count"]), key=lambda c: role(c["unit"])):
            if not self.over:
                self.drop(c, "line")

    def spell(self, card, count, depth, spread, aim=None):
        n = min(count, card["count"])
        spot = self.bot.taught.find(aim, self.bot.shot()) if aim else None
        if spot and spot[1] < self.space.y(880):        # a defence taught on the Teach page
            self.place(card, [spot] * n)
            card["count"] -= n
            return
        mid = np.array(corner(self.space, "left", 0))
        pts = []
        for i in range(n):
            side = self.sides[i % len(self.sides)]
            line = side_points(self.space, side, 9)
            if not line:
                continue
            a, b = np.array(line[0], float), np.array(line[-1], float)
            along = 0.5 + spread * ((i + 1) / (n + 1) - 0.5) if n > 1 else 0.5
            p = a + (b - a) * along
            p = p + (mid - p) * depth
            pts.append((int(p[0]), int(p[1])))
        if pts:
            self.place(card, pts)
            card["count"] -= len(pts)

    def run(self):
        for step in in_order(self.preset["steps"], self.preset["army"]):
            self.bot.check()
            if self.over:
                return
            do = step["do"]
            if do == "wait":
                self.wait(step["s"])
            elif do == "heroes":
                self.drop_heroes()
            elif do == "rest":
                self.rest()
            else:
                for c in [c for c in self.cards if c["unit"] == step["unit"] and c["count"] > 0]:
                    if do == "deploy":
                        self.drop(c, step["how"], step.get("count"))
                    elif self.look():
                        self.spell(c, step["count"], step["depth"], step["spread"], step.get("aim"))
        if not self.over:
            self.rest()                                  # nothing stays behind (bonus and event troops too)
        if not self.over:
            self.drop_heroes()
        if not self.over and self.at != self.move:       # where the heroes and their health bars are
            slide(self.bot, self.bot.screen, True)
            self.at = self.move


def drop_army(bot, preset):
    t = bot.clock.time()
    bot.do("Dropping the army")
    if bot.cfg["simple"]:
        preset = {**preset, "steps": presets.plain_steps(preset["army"])}
    d = Drop(bot, preset)
    bot.log.info("Lined up in %.1f seconds", bot.clock.time() - t)
    bot.drop = d
    d.run()
    bot.log.info("The army was down after %.0f seconds", bot.clock.time() - t)
    bot.ability_at = (d.heroes_at or bot.clock.time()) + preset["ability_after"]


def watch(bot, first, start, preset):
    """Watches the fight and leaves once the loot left is below your limit."""
    from .bot import Stuck
    rules = bot.cfg["loot"]
    first = dict(first)
    left, last_change = dict(first), bot.clock.time()
    limit = max(rules["end_percent"], 30 if bot.cfg["simple"] else 0) / 100
    timer_done = False
    while True:
        sc = bot.shot()
        state = classify(sc)
        now = bot.clock.time()
        if state in ("results", "village", "chest"):
            break
        if now - start > 300:
            raise Stuck("The battle did not end")
        if state not in ("battle", "prepare", "scouting", "unknown", "loading"):
            bot.handle(state, sc)
            continue
        if state == "unknown":
            bot.waiting("the battle to go on", sc, state)
        if state == "battle":
            seen = read_loot(sc)
            for r in seen.keys() - left.keys():          # it could not be read when the battle started
                first[r] = left[r] = seen[r]
            seen = {r: v for r, v in seen.items() if v <= left[r]}       # loot only goes down
            if any(v < left[r] for r, v in seen.items()):
                last_change = now
            left.update(seen)
        share = worth(left) / worth(first) if worth(first) else 1
        bot.do(f"Fighting: {share:.0%} of the loot is left", quiet=True)
        if state == "battle":
            d = bot.drop
            if d.close_menu(sc):
                continue
            d.check_heroes(sc)
            if not timer_done and now >= bot.ability_at:
                timer_done = True
                for c in [c for c in d.cards if c["kind"] == "hero" and c["count"]]:
                    d.drop(c, "line")                    # one more try, its card is not for an ability yet
                for c in d.plain():                      # health bar not found: use the timer instead
                    if c["kind"] == "hero" and not c["count"] and c["x"] not in d.bars and c["x"] not in d.used:
                        d.ability(c)
                        bot.once("hero-bar", "Could not see a hero's health bar, so its ability went off on the timer")
                bot.saw_heroes(len(d.heroes()))
            if now >= bot.ability_at + 60:               # a bar that never moves is not a health bar
                for c in d.heroes():
                    if not c["count"] and c["x"] not in d.moved | d.used:
                        d.ability(c)
        end = end_button(sc)                             # it says Surrender until you have a star
        has_star = end is not None and not sc.find("Surrender", box=sc.space.box(0, 700, 420, 220))
        may_leave = rules["leave_early"] and (has_star or not rules["need_star"])
        if state == "battle" and may_leave:
            why = ""
            if share <= limit:
                why = f"Only {share:.0%} of the loot is left"
            elif rules["stall_seconds"] and now - last_change > rules["stall_seconds"]:
                why = f"No new loot for {rules['stall_seconds']} seconds"
            if why and leave(bot, sc):                   # not left: keep watching and try again
                bot.log.info("%s, so the battle ends here", why)
                break
        d = bot.drop
        if state == "battle" and d.down - d.used:         # a hero can drop fast, so look once more in between
            bot.sleep(0.5)
            d.check_heroes(bot.shot())
            bot.sleep(0.5)
        else:
            bot.sleep(1.2)
    return {r: max(0, first.get(r, 0) - left.get(r, 0)) for r in LOOT} | {"worth": 1 - worth(left) / max(1, worth(first))}


def leave(bot, sc):
    """Surrender or End Battle, then its Okay. This Okay is only pressed right after that button.
    Returns True once the battle is left."""
    t = end_button(sc)
    if not t:
        bot.sleep(1)
        return False
    bot.tap_text(t)
    for _ in range(4):
        bot.sleep(0.5)
        sc = bot.shot()
        ok = sc.find("Okay", "Yes")
        if ok and not sc.says("gems"):
            bot.tap_text(ok)
            bot.sleep(0.8)
            return True
        if classify(sc) in ("results", "village"):
            return True
    return False


# ---------------------------------------------------------------------- Builder Base
MOST_CORNERS = 8
# "Choose Army" window: heroes in the first column, then the troops in two rows, always in the same place.
# Locked ones are grey. The chosen army is in a row of slots above them.
TILE_X, TILE_Y, TILE_COLUMNS = 389, (697, 825), 7
HERO_TILES = ((0, 0), (0, 1))
SLOTS = (310, 330, 1300, 190)


def _tile(sc, col, row, w=72, h=50):
    """Picture of one unit in the list, or None if it is locked or there is nothing."""
    p = sc.patch(sc.space.box(TILE_X + 126.5 * col - w / 2, TILE_Y[row] - h / 2, w, h, "cc"))
    if p.size == 0 or p.std() < 8 or cv2.cvtColor(p, cv2.COLOR_BGR2HSV)[..., 1].mean() < 40:
        return None
    return p


def _in_slots(sc, picture):
    """How many slots of the chosen army show this unit."""
    if picture is None:
        return 0
    area = sc.patch(sc.space.box(*SLOTS, "cc"))
    score = cv2.matchTemplate(area, picture, cv2.TM_CCOEFF_NORMED)
    n, h, w = 0, *picture.shape[:2]
    while True:
        _, best, _, (x, y) = cv2.minMaxLoc(score)
        if best < 0.8:
            return n
        n += 1
        score[max(0, y - h):y + h, max(0, x - w):x + w] = -1


def baby_green(p):
    """How much of a picture is the green of a Baby Dragon. No other Builder Base troop is green."""
    if p is None or p.size == 0:
        return 0.0
    hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV)
    return float(((hsv[..., 0] > 44) & (hsv[..., 0] < 76) & (hsv[..., 1] > 110) & (hsv[..., 2] > 70)).mean())


def fill_builder_army(bot):
    """Makes every camp a Baby Dragon and keeps the chosen hero. Changing this army is free. It only touches anything
    if it is sure which picture is the Baby Dragon. Starts at the Start Attack window."""
    bot.do("Checking the Builder Base army")
    bot.bb_ready = True                                  # once per run is enough
    t = bot.screen.find("Edit Army")
    if not t:                                            # never tap where the button only might be
        bot.log.info("No Edit Army button here, so the Builder Base army stays as it is")
        return
    bot.tap_text(t)
    sc = bot.look(lambda s: s.says("choose army"), 2)
    if not sc.says("choose army"):
        bot.save_shot("builder-army")
        bot.log.info("Could not open the Builder Base army, so it stays as it is")
        return
    tiles = {(c, r): p for c in range(1, TILE_COLUMNS) for r in (0, 1) if (p := _tile(sc, c, r)) is not None}
    green = sorted(tiles, key=lambda k: -baby_green(tiles[k]))
    sure = green and baby_green(tiles[green[0]]) > 0.15 and (len(green) < 2 or baby_green(tiles[green[0]]) > 3 * baby_green(tiles[green[1]]))
    if not sure:
        bot.save_shot("builder-army")
        bot.log.info("Not sure which card is the Baby Dragon, so the Builder Base army stays as it is")
    elif any(_in_slots(sc, p) for k, p in tiles.items() if k != green[0]):
        col, row = green[0]
        heroes = [h for h in HERO_TILES if _tile(sc, *h) is not None]
        hero = next((h for h in heroes if _in_slots(sc, _tile(sc, *h))), heroes[0] if heroes else None)
        slots = sc.patch(sc.space.box(*SLOTS, "cc")).copy()
        bot.tap_ref(1493, 575, "cc")                      # empties the army
        bot.sleep(0.8)
        sc = bot.shot()
        if sc.says("choose army") and _changed(slots, sc.patch(sc.space.box(*SLOTS, "cc"))):
            if hero:
                bot.tap_ref(TILE_X + 126.5 * hero[0], TILE_Y[hero[1]], "cc")
                bot.sleep(0.4)
            for _ in range(8):                           # each tap fills one empty slot, a full army ignores it
                bot.tap_ref(TILE_X + 126.5 * col, TILE_Y[row], "cc")
                bot.sleep(0.3)
            sc = bot.shot()
            bot.log.info("Put %d Baby Dragons in your Builder Base army", _in_slots(sc, tiles[green[0]]))
            if not _in_slots(sc, tiles[green[0]]):
                bot.save_shot("builder-army")
                bot.alert("Could not put Baby Dragons in the Builder Base army. Please check it in the game.")
        else:
            bot.save_shot("builder-army")
            bot.log.info("The army did not change, so it stays as it is")
    if sc.says("choose army"):
        bot.close_window(sc)


def builder_attack(bot, preset):
    """One Builder Base attack, always played to the end of both stages."""
    from .bot import Fatal, Stuck
    bot.do("Opening the Builder Base attack menu")
    start, stage, fighting_since, hero, last_ability, lost, again = bot.clock.time(), 0, 0, None, 0, 0, 0
    opened, moved, since = 0, 0, None                    # since: when the search began
    bot.bb_icons = gold = None
    while bot.clock.time() - start < 480:
        sc = bot.recent()
        state = classify(sc)
        now = bot.clock.time()
        if state == "village":
            if stage:
                break
            opened += 1
            if opened > 5:
                bot.save_shot("builder-menu")
                raise Stuck("The Battle button did not open the Builder Base menu")
            open_menu(bot)
        elif state == "attack_menu":                     # only the home village has this one
            moved += 1
            if moved > 2 or not bot.travel("builder", here="home"):
                raise Fatal("The game is in the home village, and the macro could not sail to the Builder Base. Sail there by hand, then press Start.")
            opened = 0
        elif state == "builder_menu":
            if not bot.bb_ready:
                fill_builder_army(bot)
                continue
            if sc.says("train an army", "army is empty"):
                raise Fatal("Your Builder Base army is empty. Fill it once in the game, then press Start.")
            bot.mine = True
            bot.do("Searching for a Builder Base")
            since = bot.clock.time()
            wait_battle(bot, sc.find("Find Now!"))
        elif state in ("battle", "prepare") and (not stage or state == "prepare" and stage < 2 and now - fighting_since > 15):
            bot.cancels = 0
            stage += 1                                   # the countdown comes back when stage 2 opens
            bot.do(f"Builder Base stage {stage}: dropping troops")
            bot.bb_down, bot.bb_hero, again = [], None, 0
            hero = drop_builder(bot, stage)
            fighting_since = last_ability = bot.clock.time()
        elif state == "prepare" and now - fighting_since > 5:      # still the countdown, so nothing landed
            bot.do(f"Builder Base stage {stage}: dropping troops again")
            bot.bb_down, bot.bb_hero = [], None
            hero = drop_builder(bot, stage) or hero
            fighting_since = last_ability = bot.clock.time()
        elif state in ("battle", "prepare") and again < 5 and still_there(bot, sc) and (rest := missed(bot)):
            again += 1                                   # a card was missed, so its troop still waits on the bar
            bot.log.debug("Cards that still wait: %s, hero %s, dropped %s", rest, bot.bb_hero, bot.bb_down)
            if "rest" not in bot.bb_seen:
                bot.bb_seen.add("rest")
                bot.save_shot("builder-rest")
            bot.do(f"Builder Base stage {stage}: dropping the rest")
            hero = drop_builder(bot, stage) or hero
        elif state in ("battle", "prepare"):
            bot.do(f"Builder Base stage {stage}: fighting")
            if hero and now - last_ability >= max(preset["ability_every"], 3) and \
                    now - fighting_since >= preset["ability_after"] and not sc.card_used(hero):
                last_ability = now
                bot.tap((hero, sc.space.y(CARD_Y)))  # only the hero's ability, never the dragons'
            bot.sleep(0.8)
        elif state == "results":
            gold = builder_gold(bot, sc)
            bot.handle(state, bot.screen)
            break
        elif state in ("unknown", "loading"):
            bot.waiting("the Builder Base battle", sc, state)
            if not stage and since is not None:
                if bot.cancel_search(sc, since):
                    start, opened = bot.clock.time(), 0
                    since = start - SEARCH_LIMIT + 10    # pressed again if it stays
                    continue
                if now - since > SEARCH_LIMIT + 15:
                    raise Stuck("The search for a Builder Base found nothing")
            lost = lost + 1 if state == "unknown" and not bot.mine else 0
            if lost > 6:
                bot.handle(state, sc, lost)
            else:
                bot.sleep(0.5)
        else:
            bot.handle(state, sc)
            if state in LONG_WAITS:
                start += bot.clock.time() - now
    else:
        raise Stuck("The Builder Base battle did not end")
    bot.stats["attacks"] += 1
    return {} if gold is None else {"gold": gold}


def _icon(sc, x):
    p = sc.patch((int(x - 34 * sc.space.s), sc.space.y(976), int(x + 34 * sc.space.s), sc.space.y(1036)))
    return cv2.resize(p, (24, 24), interpolation=cv2.INTER_AREA).astype(np.int16) if p.size else np.zeros((24, 24, 3), np.int16)


def find_hero(bot, sc, live):
    """The card that is not a Baby Dragon. In stage 1 it is the first card, if that one looks unlike all the
    others. Its picture is kept, so it is also found in stage 2, where cards of dead troops can be missing."""
    def diff(a, b):
        return float(np.abs(a - b).mean())
    icons = {x: _icon(sc, x) for x in live}
    if bot.bb_icons is None:
        if len(live) < 3:
            return None
        first, *rest = [icons[x] for x in live]
        alike = float(np.median([diff(rest[0], r) for r in rest[1:]]))
        if min(diff(first, r) for r in rest) <= max(12.0, 2 * alike):
            return None
        bot.bb_icons = (first, rest[0], live[0])
        return live[0]
    hero, dragon, place = bot.bb_icons
    found = next((x for x in live if diff(icons[x], hero) < min(25.0, diff(icons[x], dragon))), None)
    if found is None:                                    # a hero that survived has a raised card with a health bar, in the same place
        found = next((x for x in live if abs(x - place) < 30 * sc.space.s and diff(icons[x], hero) < diff(icons[x], dragon)), None)
    return found


def _art(sc, x):
    """The upper part of a card: under its number, above the level and the button that swaps the troop."""
    s = sc.space.s
    return sc.patch((int(x - 48 * s), sc.space.y(916), int(x + 48 * s), sc.space.y(996))).copy()


def _camps(sc, xs):
    """{card x: 2} for the cards that stand for more than one camp. They say 2x, other cards show their place."""
    s, out, known = sc.space.s, {}, set()

    def look(a, b):
        for t in sc.region((max(0, int(a - 58 * s)), sc.space.y(895), min(sc.w, int(b + 62 * s)), sc.space.y(960)), max(1.5, 2200 / sc.h)):
            m = re.match(r"(\d{1,2})\s*[x×X]|[x×X]\s*(\d{1,2})", t.raw.strip())
            x = min(xs, key=lambda c: abs(c - t.cx))
            if abs(x - t.cx) < 62 * s:
                known.add(x)
                if m:
                    out[x] = max(1, min(12, int(m.group(1) or m.group(2))))
    if xs:
        look(xs[0], xs[-1])
        for x in xs:                                     # small numbers are easily missed in a long strip
            if x not in known:
                look(x, x)
    return out


def _waits(sc, x):
    """True if this card's troop is surely still to be dropped: the card's lower edge is blue. It is green or grey once
    the troop is out. That edge stays in place when a card is picked or moves up, and no troop's picture reaches it."""
    s = sc.space.s
    rim = sc.patch((max(0, int(x - 36 * s)), sc.space.y(1058), int(x + 36 * s), sc.space.y(1076)))
    if not rim.size:
        return False
    h, sat, v = cv2.split(cv2.cvtColor(rim, cv2.COLOR_BGR2HSV))
    return float(((h > 98) & (h < 126) & (sat > 110) & (v > 140)).mean()) > 0.15


def _came_out(before, sc, x):
    """Did this card's troop land? Then it gets a health bar or turns grey. A selected card only moves a little."""
    if _waits(sc, x):
        return False
    s, core = sc.space.s, before[4:-4, 4:-4]
    after = sc.patch((max(0, int(x - 54 * s)), sc.space.y(898), int(x + 54 * s), sc.space.y(1008)))
    if after.shape[0] < core.shape[0] or after.shape[1] < core.shape[1]:
        return True
    score = cv2.matchTemplate(after, core, cv2.TM_SQDIFF)
    _, _, (x, y), _ = cv2.minMaxLoc(score)
    return float(np.abs(after[y:y + core.shape[0], x:x + core.shape[1]].astype(np.int16) - core).mean()) > 9


def still_there(bot, sc):
    """The cards on the bar that are neither grey nor known to be out."""
    s, hero = sc.space.s, bot.bb_hero                    # its card only holds the ability now, so it never waits again
    xs = [x for x in sc.cards() if hero is None or abs(x - hero) > 50 * s]
    seen = [x for x in xs if not sc.card_used(x) and (_waits(sc, x) or all(abs(x - d) > 50 * s for d in bot.bb_down))]
    known = sorted(set(bot.bb_slots) | set(xs))          # a card's edges are easily missed, so its place is looked at too
    gaps = [b - a for a, b in zip(known, known[1:]) if 100 * s < b - a < 145 * s]
    if known:                                            # from the last card, because the gap next to the hero is wider
        gap = float(np.median(gaps)) if gaps else 131 * s
        known += [round(known[-1] + gap * i) for i in range(-12, 13)]
    for x in known:
        if (hero is None or abs(x - hero) > 50 * s) and 40 * s < x < sc.w - 40 * s and all(abs(x - o) > 50 * s for o in seen) and _waits(sc, x):
            seen.append(x)
    return sorted(seen)


def missed(bot):
    """A second look, a moment later: a card that only flashes, like the hero's when its ability is ready, does not wait."""
    first = still_there(bot, bot.screen)
    bot.sleep(0.5)
    return [x for x in still_there(bot, bot.shot()) if any(abs(x - o) < 50 * bot.screen.space.s for o in first)]


def builder_bar(bot):
    """(screen, all cards), once two looks in a row show the same cards: they slide in when a stage starts."""
    was = None
    for _ in range(8):
        sc = bot.bar_shot()
        xs = sc.cards()
        if xs and was and len(xs) == len(was) and all(abs(a - b) < 8 for a, b in zip(xs, was)):
            break
        was = xs
        bot.sleep(0.25)
    return sc, xs


# Where a refused troop goes next: how many places along the ring, and how far out compared to it. Outward first, then
# further and further to both sides, because some bases reach the edge of the platform in many places. In between closer
# to the base, in case the platform was measured too big. None = next to a troop that did land.
BB_TRIES = ((0, 1.06), (3, 1.0), (-3, 1.0), (0, 0.9), None, (7, 1.06), (-7, 1.06), (12, 1.0), (-12, 1.0), (0, 0.82),
            None, (18, 1.06), (-18, 1.06), (25, 1.0), (-25, 1.0), (0, 0.74), (36, 1.06))


BB_GAP = 1.0                                             # seconds between two Builder Base troops


def drop_builder(bot, stage):
    """The hero first, then one camp each second, each at its own corner of a shape around the whole
    base. Every card on the bar is dropped, whatever troop it is. Cards of dead troops are grey, so in stage 2
    only survivors and reinforcements count. Returns the hero's card, if there is one."""
    first = not bot.bb_down
    if first:
        bot.zoom_out_battle(stage)
        bot.bb_slots = []
    sc, xs = builder_bar(bot)
    live = still_there(bot, sc)
    xs = sorted({*xs, *(x for x in live if all(abs(x - o) > 50 * sc.space.s for o in xs))})
    if first:
        bot.bb_slots = xs
    if not xs and first:                                 # drop blindly: a tap on an empty place does nothing
        bot.save_shot("builder-no-cards")
        bot.once("bb-cards", "The Builder Base troop bar could not be read, so every place on it is tried")
        corners = shape(ring(sc), 8)
        if corners:
            for p in [p for i, c in enumerate(corners) for p in (sc.space.pt(195 + 129 * i, 978, "lb"), c[0], c[0])]:
                bot.tap(p, closing=True)
                bot.pace()
        return None
    if not live:
        return None
    counts = _camps(sc, xs)
    around = ring(sc)
    corners = shape(around, min(len(live) + len(bot.bb_down), MOST_CORNERS))[-len(live):]
    if not corners:
        return None
    hero = find_hero(bot, sc, [x for x in live if x not in counts])
    live.sort(key=lambda x: x != hero)
    if stage == 2 and first:
        bot.log.info("Second stage: %d to drop, survivors and reinforcements together", len(live))
        if "ready" not in bot.bb_seen:                   # how the survivors look before they are dropped
            bot.bb_seen.add("ready")
            bot.save_shot("builder-stage-2-ready")
    mid = platform(sc)[:2]
    y = sc.space.y(CARD_Y)
    before = {x: _art(sc, x) for x in live}
    hurt = hero is not None and sc.health_bar(hero)      # a hero that came back from stage 1 can have a bar already

    def came_out(sc, x):
        if x == hero and (bar := sc.health_bar(x)) and (not hurt or bar[0] < hurt[0] - 10 * sc.space.s):
            return True                                  # a new bar, or the card was raised
        return sc.card_used(x) or _came_out(before[x], sc, x)
    place = {x: around.index(corners[i % len(corners)][0]) for i, x in enumerate(live)}
    last, landed, beside = {}, [], [0]                                # where each card was tried last, and where troops came out

    def spot(x, to):
        if to is None:
            along, near = landed[live.index(x) % len(landed)] if landed else (place[x], 0.95)
            along += (1 + beside[0] // 2) * (1 - 2 * ((live.index(x) + beside[0]) % 2))      # not on the very same tile
        else:
            along, near = place[x] + to[0], to[1]
        along = next(along + d for i in range(STEPS) for d in (i, -i) if around[(along + d) % STEPS])      # not on a button
        last[x] = along, near
        px, py = around[along % STEPS]
        return int(mid[0] + (px - mid[0]) * near), int(mid[1] + (py - mid[1]) * near)

    def drop(cards, to):
        """One troop at a time, at least a second between two. Nothing is selected when a battle starts, so each card is tapped first."""
        for i, (x, card) in enumerate((x, n == 0) for x in cards for n in range(counts.get(x, 1))):
            if i:
                bot.pace(0 if card else BB_GAP)
            if card:
                bot.tap((x, y))
                bot.pace()
            bot.tap(spot(x, to), closing=True)
        bot.pace()
    drop(live, (0, 1.0))
    left = live
    for i, to in enumerate((*BB_TRIES, "look")):
        bot.sleep(0.3)
        sc = bot.shot()
        refused = [x for x in left if not came_out(sc, x)]
        if hero in refused and i > (1 if hurt else 4) and len(refused) == 1:
            last[hero] = place[hero], 1.0                # every other troop is out, so the hero is too: its card was misread
            refused = []
        landed += [last[x] for x in left if x not in refused]
        left = refused
        if not left or to == "look" or classify(sc) not in ("battle", "prepare", "unknown"):
            break                                        # the last look only counts, or the battle is over
        drop(left, to)
        if landed and i and to is not None:          # there is room next to a troop that did land
            beside[0] += 1
            bot.sleep(0.3)
            sc = bot.shot()
            out = [x for x in left if came_out(sc, x)]
            landed += [last[x] for x in out]
            left = [x for x in left if x not in out]
            drop(left, None)
    bot.bb_down += [x for x in live if x not in left]
    if hero in bot.bb_down:
        bot.bb_hero = hero
    if stage not in bot.bb_seen:                         # one picture of each stage, to check afterwards if they really came out
        bot.bb_seen.add(stage)
        bot.save_shot(f"builder-stage-{stage}")
    bot.log.info("Dropped %d of %d cards", len(live) - len(left), len(live))
    if left:
        bot.save_shot("builder-left")
    return hero

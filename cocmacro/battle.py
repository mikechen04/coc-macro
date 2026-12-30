"""Finding a base, dropping the army, and leaving once the loot is gone."""

import re

import cv2
import numpy as np

from . import account
from .presets import SPELL_SPACE, TROOP_SPACE, TROOPS, in_order, kind_of, role
from .screens import attack_button, blue_button, classify, end_button, normal_match
from .vision import key

LONG_WAITS = ("maintenance", "break", "other_device", "under_attack")      # they do not count as being stuck
LOOT = ("gold", "elixir", "dark")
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
    """The rows sit lower when the player's name takes more room, so they are counted from the words above them."""
    s, label = sc.space.s, sc.find("Available Loot:", box=sc.space.box(0, 40, 420, 130, "l"))
    top = label.cy if label else 88 * s
    rows = [(y, v) for y, v in sc.numbers(sc.space.box(74, 100, 250, 200, "l")) if y > top + 15 * s]
    if len(rows) >= 3:
        return dict(zip(LOOT, (v for _, v in rows)))
    out = {}
    for y, v in rows:
        d = (y - top) / s
        out.setdefault("gold" if d < 64 else "elixir" if d < 116 else "dark", v)
    return out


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
BB_MID_Y, BB_HALF = 600, (795, 590)                      # the Builder Base platform, fully zoomed out
BATTLE_BUTTON = (105, 975)


def ring(sc):
    """72 evenly spaced points around a Builder Base, near the edge of its platform. None where a button is.
    The red line is often only partly visible, so it can push a point further out but never pull it in."""
    sp, hull, turn = sc.space, sc.deploy_line(), np.linspace(0, 2 * np.pi, 361)[:-1]
    mid = np.array([sp.w / 2, BB_MID_Y * sp.map])
    edge = sp.map / (np.abs(np.cos(turn)) / BB_HALF[0] + np.abs(np.sin(turn)) / BB_HALF[1])     # the diamond
    far = edge * 0.94
    if hull is not None:
        line = np.concatenate([a + (b - a) * np.linspace(0, 1, 60)[:, None]
                               for a, b in zip(hull.astype(float), np.roll(hull, -1, axis=0))]) - mid
        where = np.round(np.degrees(np.arctan2(line[:, 1], line[:, 0]))).astype(int) % 360
        red = np.zeros(360)
        np.maximum.at(red, where, np.linalg.norm(line, axis=1) + 40 * sp.map)
        far = np.clip(red, far, edge * 0.99)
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
    sc = bot.shot()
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
    """Why these cards are not this army, or "". Compares the numbers on the cards with the plan's."""
    for kind, share in (("troop", 0.75), ("spell", 0.5)):
        plan = {u: n for u, n in army.items() if kind_of(u) == kind}
        seen = [c["count"] for c in cards if c["kind"] == kind]
        left, right = list(seen), 0
        size = {u: n * (TROOPS[u][0] if kind == "troop" else 1) for u, n in plan.items()}
        for u in sorted(plan, key=lambda u: -size[u]):
            hit = next((n for n in left if abs(n - plan[u]) <= plan[u] // 10), None)
            if hit is not None:
                left.remove(hit)
                right += size[u]
        if plan and (right < share * sum(size.values()) or len(left) > 3):      # the clan's troops add a card or so
            return f"the {kind}s on the bar are {', '.join(map(str, seen)) or 'missing'}, " \
                   f"but it needs {', '.join(f'{n} {u}' for u, n in plan.items())}"
    siege = next((u for u in army if kind_of(u) == "siege"), None)
    if siege and not any(c["kind"] == "siege" for c in cards):
        return f"there is no siege machine on the bar, but it needs a {siege}"
    return ""


def check_siege(bot, sc, cards, army):
    """Makes sure that the siege machine is the planned one. Its card has no words, so its picture is confirmed
    once by you and compared from then on."""
    want = next((u for u in army if kind_of(u) == "siege"), None)
    card = next((c for c in cards if c["kind"] == "siege"), None)
    if not want or not card:
        return
    x, away = card["x"], card["x"] + 54 * sc.space.s > sc.w
    if away:
        slide(bot, sc, True)
        sc, x = bot.shot(), x - bot.bar["move"]
    try:
        siege_right(bot, sc, x, want)
    finally:
        if away:
            slide(bot, sc, False)


def siege_right(bot, sc, x, want):
    from .bot import WrongArmy
    picture = sc.siege_picture(x)
    got = bot.taught.which_siege(picture, want)
    if got == want:
        return
    button = sc.swap_button(x)                           # yours or the clan's: pick the right one, which is free
    if button and swap_siege(bot, button, want, x):
        bot.log.info("Switched the siege machine to %s", want)
        bot.bar = None
        return
    if got:
        raise WrongArmy(f"the siege machine is {'another one' if got == 'other' else 'a ' + got}, but it needs a {want}")
    raise WrongArmy(f"it is not sure that the siege machine is a {want}", picture)


def swap_siege(bot, button, want, x):
    """Opens the choice on the siege card and picks the wanted one by its confirmed picture."""
    known = [p for n, p in bot.taught.sieges() if n == want]
    if not known:
        return False
    bot.tap(button)
    bot.sleep(0.6)
    sc = bot.shot()
    x0, y0, x1, y1 = sc.space.box(0, 560, 1920, 335)
    area, best = sc.img[y0:y1, x0:x1], (0.7, None)
    for p in known:
        for zoom in (0.7, 0.8, 0.9, 1.0, 1.15, 1.3):
            t = cv2.resize(p[7:-7, 7:-7], None, fx=zoom * sc.space.s, fy=zoom * sc.space.s)
            _, score, _, (px, py) = cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))
            if score > best[0]:
                best = (score, (x0 + px + t.shape[1] // 2, y0 + py + t.shape[0] // 2))
    bot.tap(best[1] or button)                           # not there: the same button closes the choice again
    bot.sleep(0.6)
    return bool(best[1]) and bot.taught.which_siege(bot.shot().siege_picture(x), want) == want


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
    if why:
        raise WrongArmy(why)
    check_siege(bot, sc, cards, preset["army"])
    return cards


def fix_army(bot, preset, problem):
    """After WrongArmy: leaves the base, then asks, loads the saved army once more, or stops."""
    from .bot import Fatal
    bot.save_shot("wrong-army")
    bot.log.info("Not attacking with %s: %s", preset["name"], problem)
    bot.go_village()
    bot.bar = None
    siege = next((u for u in preset["army"] if kind_of(u) == "siege"), "")
    if problem.picture is not None:
        yes = bot.confirm(f"Is this your {siege}? The macro checks it before every attack.", problem.picture)
        bot.taught.add_siege(siege if yes else "other", problem.picture)
        if yes:
            return
    if not bot.reloaded:
        bot.reloaded, bot.want = True, "backup" if bot.on_backup else "main"
        return
    name = bot.cfg["armies"]["backup" if bot.on_backup else "main"]
    if preset["link"]:
        bot.dev.open_link(preset["link"])
    raise Fatal(f"Stopped before attacking: {preset['name']} is not the army in the game, because {problem}. The macro "
                f'opened the right army in the game. Save it there as "{name}", then press Start.')


# ---------------------------------------------------------------------- home village
def home_attack(bot, preset):
    """One attack from village to results. Returns the loot taken, or None if there was no battle."""
    from .bot import WrongArmy
    while True:
        plan = bot.army("home")
        if bot.loaded_for not in (None, (plan["id"], plan["army"])) and not bot.want:
            bot.want = "backup" if bot.on_backup else "main"     # you picked or edited another army in between
        if not start_search(bot):
            return None
        preset = bot.army("home")                        # it can have changed on the army screen
        bot.loaded_for = (preset["id"], preset["army"])
        try:
            loot = search(bot, preset)
            if loot is None:
                return None
            start = bot.clock.time()
            drop_army(bot, preset)
            bot.reloaded = False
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
    sc = bot.shot()
    t = attack_button(sc)
    if not t:                                            # the menu itself, badly read, has the Ranked button near here
        sc.add(sc.region(sc.space.box(0, 380, 560, 700, "l")))
        t = attack_button(sc)
        if not t and (sc.find("Find a Match", "Multiplayer", "Join Tournament") or sc.says("ranked") or blue_button(sc, BATTLE_BUTTON)):
            return bot.sleep(1)
    bot.tap_text(t) if t else bot.tap_ref(*BATTLE_BUTTON)
    bot.sleep(1.2)


def start_search(bot):
    from .bot import Fatal, Stuck
    bot.do("Opening the attack menu")
    end, army_taps, normal, unsure, lost = bot.clock.time() + 100, 0, False, 0, 0
    while bot.clock.time() < end:
        sc = bot.shot()
        state = classify(sc)
        if state == "scouting" or state == "prepare" and bot.mine:
            bot.refused = 0
            return True
        if state == "village":
            normal = False
            open_menu(bot)
        elif state == "attack_menu":
            t = normal_match(sc)
            if t:
                normal = bot.tap_text(t)
                bot.sleep(1.5)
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
            if bot.want:
                switch_army(bot, sc)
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
            bot.tap_text(sc.find("Attack!", box=sc.space.box(1350, 780, 570, 260)))
            bot.do("Searching for a base")
            bot.sleep(3)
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
            lost = lost + 1 if state == "unknown" and not bot.mine else 0
            if lost > 3:                                 # nothing was searched yet, so these are not the clouds
                bot.handle(state, sc, lost)
            else:
                bot.sleep(1.5)                           # clouds while searching
        else:
            before = bot.clock.time()
            bot.handle(state, sc)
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
    for t in sc.texts:
        m = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})(?!\d)", t.raw)
        if not m:
            continue
        have, top = int(m.group(1)), int(m.group(2))
        name = "troops" if top == camps > 0 else "spells" if top == SPELL_SPACE[level] else ""
        if name and have < top:
            short.append(f"{name} {have} of {top}")
    if short and not bot.army_short:
        bot.alert(f"Your army is not full: {', '.join(short)}. Fix it in the game. The macro keeps attacking with what is there.")
    bot.army_short = bool(short)


def switch_army(bot, sc):
    """Loads one of your saved armies: Saved Recipes arrow, its name, then the game's Okay. Loading an army is
    free, so any window that talks about gems, buying or boosting is closed instead."""
    from .bot import Fatal
    name, back = bot.cfg["armies"][bot.want], bot.want == "main"
    bot.do(f"Loading your saved army {name}")
    bot.tap_ref(1140, 155, "cc")
    bot.sleep(1.0)
    sc = bot.shot()
    row = next((t for t in sc.region(sc.space.box(865, 210, 550, 560, "cc"), max(1.0, 1080 / sc.h))
                if key(name) and key(t.raw) == key(name)), None)
    done = False
    if row:
        bot.tap_text(row)
        for _ in range(5):
            bot.sleep(1.0)
            sc = bot.shot()
            ok, title = sc.find("Okay"), sc.find("My Army")
            if not ok and title and not sc.dimmed(title) and classify(sc) == "army":
                done = True
                break
            if sc.says("gems", "buy", "boost", "not enough", "shop"):
                bot.close_window(sc)
                break
            if ok and sc.says("recipe", "army"):
                bot.tap_text(ok)
    if not done and not bot.switch_failed:               # one bad look at the list is not a missing army
        bot.switch_failed = True
        bot.go_village()
        return
    bot.switch_failed, bot.reloaded = False, True        # loading it again would not change anything
    if done:
        bot.want, bot.on_backup = None, not back
        bot.log.info("Loaded your saved army %s", name)
        return
    bot.save_shot("saved-armies")
    if back:                                             # what is loaded now is checked on the troop bar
        bot.want = None
        bot.log.info('There is no saved army called "%s" in the game, so the army that is loaded now gets checked', name)
        if bot.on_backup:
            bot.alert(f'Could not load a saved army called "{name}", so the backup army stays in use.')
        bot.go_village()
        return
    raise Fatal(f'Stopped: the attacks took too little loot, and a saved army called "{name}" could not be loaded. '
                "Save your second army in the game under that name.")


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
    bot.sleep(1.2)
    sc = bot.shot()
    send = sc.find("Send")
    if send and sc.says("request") and not sc.says("gems"):
        bot.tap_text(send)
        bot.log.info("Asked the clan for troops")
        bot.sleep(1)
    elif classify(sc) != "army":
        bot.close_window(sc)


def search(bot, preset=None):
    from .bot import Fatal, Stuck
    checked = preset is None
    rules, skipped, blank, normal, fresh = bot.cfg["loot"], 0, bot.clock.time(), False, True
    while True:
        sc = bot.shot()
        next_btn = next((t for t in sc.region(sc.space.box(1500, 720, 420, 190, "r")) if t.key == "next"), None)
        if next_btn and fresh:                           # a new base: all the way out before anything else
            bot.zoom_out(quick=True)
            fresh = False
            if not checked:                              # the troop bar is already there, so check the army right away
                check_army(bot, preset)
                checked = True
            continue
        loot = read_loot(sc)
        if next_btn and "gold" not in loot and bot.clock.time() - blank > 10:
            bot.log.info("Could not read this base's loot, so it is skipped")
            bot.save_shot("loot")
            skipped += 1
            bot.tap_text(next_btn)
            blank, fresh = bot.clock.time(), True
            bot.sleep(1.8)
            continue
        if not next_btn or "gold" not in loot:
            state = classify(sc)
            if state == "prepare" and loot and bot.clock.time() - blank > 18:
                bot.save_shot("no-next")
                raise Fatal("Stopped: this battle has no Next button, so it may not be a normal one. Nothing was dropped.")
            if state in ("unknown", "loading", "scouting", "prepare"):
                if bot.clock.time() - blank > 60:
                    bot.save_shot("search")
                    raise Stuck("No base showed up")
                bot.waiting("a base with a Next button and readable loot", sc, state)
                bot.sleep(0.8)
                continue
            if state == "village":
                return None
            if state == "battle":                        # the 30 seconds ran out
                return loot if loot and normal else None
            if bot.clock.time() - blank > 90:
                bot.save_shot("search")
                raise Stuck("Something stays open in front of the bases")
            bot.handle(state, sc)
            continue
        normal = True                                    # only normal battles have a Next button
        bot.sleep(0.3)
        again = read_loot(bot.shot())                    # numbers count up when a base appears
        if again != loot:
            continue
        bot.stats["searches"] += 1
        bot.do(f"Looking at base {skipped + 1}: {loot.get('gold', 0):,} gold, {loot.get('elixir', 0):,} elixir")
        if loot_ok(loot, rules, skipped):
            bot.log.info("Attacking a base with %s gold, %s elixir, %s dark elixir",
                         *(f"{loot.get(r, 0):,}" for r in LOOT))
            return loot
        skipped += 1
        bot.tap_text(next_btn)
        blank, fresh = bot.clock.time(), True
        bot.sleep(1.8)


def _changed(a, b):
    return a.shape != b.shape or float(np.abs(a.astype(np.int16) - b).mean()) > 7


class Drop:
    """Drops one army, card by card, and checks that the troops really came out."""

    def __init__(self, bot, preset):
        self.bot, self.preset = bot, preset
        self.cards = check_army(bot, preset)
        sc = bot.screen
        self.space = sc.space
        bar = bot.bar or {"pictures": {}, "move": 0}
        self.move, self.at = bar["move"], 0              # how far the bar can slide, and where it is now
        self.start = {c["x"]: bar["pictures"].get(c["x"], sc.patch(sc.card_box(c["x"]))).copy() for c in self.cards}
        self.sides = SIDE_ORDER[:preset["sides"]]
        self.out, self.proved, self.over = 1.05, False, False      # how far out, does that work, did the battle end
        self.bars, self.used, self.down, self.moved = {}, set(), set(), set()     # hero cards: health bars, abilities used, dropped

    def plain(self):
        """Cards without a number: heroes and the siege machine. Only heroes have a health bar."""
        return [c for c in self.cards if c["kind"] in ("hero", "siege")]

    def heroes(self):
        """The heroes that came along. One that is upgrading is simply not on the troop bar."""
        return [c for c in self.plain() if c["x"] in self.bars] or [c for c in self.cards if c["kind"] == "hero"]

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
        self.bot.sleep(0.15)

    def wait(self, seconds):
        """Waits between steps, with an eye on the heroes that are already fighting."""
        end = self.bot.clock.time() + seconds
        while self.bot.clock.time() < end:
            if self.down - self.used:
                self.check_heroes(self.bot.shot())
            self.bot.sleep(max(0.05, min(0.7, end - self.bot.clock.time())))

    def select(self, card):
        self.bot.tap(self.spot(card))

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
            seen = sc.cards()
            if any(abs(x - c["x"] + self.at) < 12 * self.space.s for x in seen for c in self.cards):
                return sc
            self.bot.sleep(0.3)
        self.over = True
        self.bot.log.info("The troop bar is gone, so nothing more is dropped")
        return None

    def spot(self, card):
        return self.show(card), self.space.y(1000)

    def out_now(self, sc, card):
        """True if a card without a number looks used or different than before the battle."""
        x = card["x"] - self.at
        return sc.card_used(x) or _changed(self.start[card["x"]], sc.patch(sc.card_box(x)))

    def drop(self, card, how, count=None):
        """Drops `count` (or all) of a card. If nothing comes out, moves further out and retries."""
        bot = self.bot
        want = min(count or card["count"], card["count"])
        for out in (self.out, 1.12, 0.97, 1.2):
            pts = self.points(how, want, out)
            bot.check()
            if not pts:
                return False
            bot.taps([self.spot(card), *pts], gap=0.03)
            if self.proved and want < card["count"]:      # only a part of them: the rest follows and is checked
                card["count"] -= want
                return True
            bot.sleep(0.2)
            sc = self.look()
            if not sc:
                return False
            if sc.card_used(card["x"] - self.at):
                card["count"] = 0
                self.down.add(card["x"])
                self.out, self.proved = out, True
                return True
            if card["kind"] in ("hero", "siege"):
                self.down.add(card["x"])
                if self.out_now(sc, card):
                    card["count"] = 0
                    return True
                continue
            now = sc.count_of(card["x"] - self.at)
            if now is not None and now < card["count"]:
                left_of_want = want - (card["count"] - now)
                card["count"] = now
                self.out, self.proved = out, True
                if left_of_want <= 0:
                    return True
                want = left_of_want                      # some landed on a bad spot: do the rest again
        return card["count"] == 0

    def drop_heroes(self):
        """The siege machine and all heroes in one go, then one look at all of them."""
        todo = [c for c in self.cards if c["kind"] in ("siege", "hero") and c["count"]]
        todo.sort(key=lambda c: c["kind"] == "hero")
        taps = []
        if todo:
            self.show(todo[-1])
        if any(self.seen(c) is None for c in todo):      # not all on the screen together: one by one
            for c in todo:
                self.drop(c, "line" if c["kind"] == "hero" else "middle")
            return
        for c in todo:
            pts = self.points("line" if c["kind"] == "hero" else "middle", 1, self.out)
            taps += [self.spot(c), *pts] if pts else []
        if not taps:
            return
        self.bot.taps(taps, gap=0.05)
        self.bot.sleep(0.3)
        sc = self.look()
        for c in todo if sc else ():
            self.down.add(c["x"])
            if self.out_now(sc, c):
                c["count"] = 0
        for c in todo:
            if c["count"] and not self.over:
                self.drop(c, "line" if c["kind"] == "hero" else "middle")

    def rest(self):
        """Troops without a step of their own: tanks first, fragile ones last."""
        for c in sorted((c for c in self.cards if c["kind"] == "troop" and c["count"]), key=lambda c: role(c["unit"])):
            if not self.over:
                self.drop(c, "line")

    def spell(self, card, count, depth, spread, aim=None):
        n = min(count, card["count"])
        spot = self.bot.taught.find(aim, self.bot.shot()) if aim else None
        if spot and spot[1] < self.space.y(880):        # a defence taught on the Teach page
            self.bot.taps([self.spot(card), *[spot] * n], gap=0.12)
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
            self.bot.taps([self.spot(card), *pts], gap=0.12)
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
    d = Drop(bot, preset)
    bot.log.info("Lined up in %.1f seconds", bot.clock.time() - t)
    bot.drop = d
    d.run()
    bot.log.info("The army was down after %.0f seconds", bot.clock.time() - t)
    bot.ability_at = bot.clock.time() + preset["ability_after"]


def watch(bot, first, start, preset):
    """Watches the fight and leaves once the loot left is below your limit."""
    from .bot import Stuck
    rules = bot.cfg["loot"]
    first = dict(first)
    left, last_change = dict(first), bot.clock.time()
    limit = rules["end_percent"] / 100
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
            d.check_heroes(sc)
            if not timer_done and now >= bot.ability_at:
                timer_done = True
                for c in d.plain():                      # health bar not found: use the timer instead
                    if c["kind"] == "hero" and c["x"] not in d.bars and c["x"] not in d.used:
                        d.ability(c)
                        bot.once("hero-bar", "Could not see a hero's health bar, so its ability went off on the timer")
                bot.saw_heroes(len(d.heroes()))
            if now >= bot.ability_at + 60:               # a bar that never moves is not a health bar
                for c in d.heroes():
                    if c["x"] not in d.moved | d.used:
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
        bot.sleep(0.8)
        sc = bot.shot()
        ok = sc.find("Okay", "Yes")
        if ok and not sc.says("gems"):
            bot.tap_text(ok)
            bot.sleep(1.5)
            return True
        if classify(sc) in ("results", "village"):
            return True
    return False


# ---------------------------------------------------------------------- Builder Base
MOST_CORNERS = 8
# "Choose Army" window: heroes in the first column, then the troops in two rows, always in the same place.
# Locked ones are grey. The chosen army is in a row of slots above them.
TILE_X, TILE_Y, TILE_COLUMNS = 389, (697, 825), 7
HERO_TILES, BABY_TILE = ((0, 0), (0, 1)), (3, 1)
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


def fill_builder_army(bot):
    """Makes every camp a Baby Dragon and keeps the chosen hero. Changing this army is free. Starts at the
    Start Attack window and ends wherever closing the army window leads."""
    bot.do("Checking the Builder Base army")
    bot.bb_ready = True                                  # once per run is enough
    t = bot.screen.find("Edit Army")
    bot.tap_text(t) if t else bot.tap_ref(633, 852, "cc")
    bot.sleep(1.5)
    sc = bot.shot()
    if not sc.says("choose army"):
        bot.save_shot("builder-army")
        bot.alert("Could not open the Builder Base army, so it is used as it is.")
        return
    baby = _tile(sc, *BABY_TILE)
    if baby is None:
        bot.alert("Baby Dragon is not unlocked in your Builder Base yet, so your army is used as it is.")
    else:
        others = [_tile(sc, c, r) for c in range(1, TILE_COLUMNS) for r in (0, 1) if (c, r) != BABY_TILE]
        if any(_in_slots(sc, p) for p in others):
            heroes = [h for h in HERO_TILES if _tile(sc, *h) is not None]
            hero = next((h for h in heroes if _in_slots(sc, _tile(sc, *h))), heroes[0] if heroes else None)
            bot.tap_ref(1493, 575, "cc")                  # empties the army
            bot.sleep(0.8)
            if hero:
                bot.tap_ref(TILE_X + 126.5 * hero[0], TILE_Y[hero[1]], "cc")
                bot.sleep(0.4)
            bot.log.info("Put Baby Dragons in your Builder Base army")
        for _ in range(8):                               # each tap fills one empty slot, a full army ignores it
            bot.tap_ref(TILE_X + 126.5 * BABY_TILE[0], TILE_Y[BABY_TILE[1]], "cc")
            bot.sleep(0.3)
        sc = bot.shot()
        if sc.says("choose army") and not _in_slots(sc, baby):
            bot.save_shot("builder-army")
            bot.alert("Could not put Baby Dragons in the Builder Base army. Please check it in the game.")
    bot.close_window(sc)


def builder_attack(bot, preset):
    """One Builder Base attack, always played to the end of both stages."""
    from .bot import Fatal, Stuck
    bot.do("Opening the Builder Base attack menu")
    start, stage, fighting_since, hero, last_ability, lost = bot.clock.time(), 0, 0, None, 0, 0
    bot.bb_icons = None
    while bot.clock.time() - start < 480:
        sc = bot.shot()
        state = classify(sc)
        now = bot.clock.time()
        if state == "village":
            if stage:
                break
            open_menu(bot)
        elif state == "builder_menu":
            if not bot.bb_ready:
                fill_builder_army(bot)
                continue
            if sc.says("train an army", "army is empty"):
                raise Fatal("Your Builder Base army is empty. Fill it once in the game, then press Start.")
            bot.mine = True
            bot.tap_text(sc.find("Find Now!"))
            bot.do("Searching for a Builder Base")
            bot.sleep(3)
        elif state in ("battle", "prepare") and (not stage or state == "prepare" and stage < 2 and now - fighting_since > 15):
            stage += 1                                   # the countdown comes back when stage 2 opens
            bot.do(f"Builder Base stage {stage}: dropping troops")
            hero = drop_builder(bot, stage)
            fighting_since = last_ability = bot.clock.time()
        elif state == "prepare" and now - fighting_since > 5:      # still the countdown, so nothing landed
            bot.do(f"Builder Base stage {stage}: dropping troops again")
            hero = drop_builder(bot, stage) or hero
            fighting_since = last_ability = bot.clock.time()
        elif state in ("battle", "prepare"):
            bot.do(f"Builder Base stage {stage}: fighting")
            if hero and now - last_ability >= max(preset["ability_every"], 3) and \
                    now - fighting_since >= preset["ability_after"] and not sc.card_used(hero):
                last_ability = now
                bot.tap((hero, sc.space.y(1000)))  # only the hero's ability, never the dragons'
            bot.sleep(1.5)
        elif state == "results":
            bot.handle(state, sc)
            break
        elif state in ("unknown", "loading"):
            bot.waiting("the Builder Base battle", sc, state)
            lost = lost + 1 if state == "unknown" and not bot.mine else 0
            if lost > 3:
                bot.handle(state, sc, lost)
            else:
                bot.sleep(1.5)
        else:
            bot.handle(state, sc)
            if state in LONG_WAITS:
                start += bot.clock.time() - now
    else:
        raise Stuck("The Builder Base battle did not end")
    bot.stats["attacks"] += 1
    return {}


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
        bot.bb_icons = (first, rest[0])
        return live[0]
    hero, dragon = bot.bb_icons
    return next((x for x in live if diff(icons[x], hero) < min(25.0, diff(icons[x], dragon))), None)


def drop_builder(bot, stage):
    """The hero first, then every camp quickly after it, each at its own corner of a shape around the whole
    base. Cards of dead troops are grey, so in stage 2 only survivors and reinforcements count.
    Returns the hero's card, if there is one."""
    if stage == 1:
        bot.zoom_out()
    else:
        bot.sleep(1.5)                                   # the new cards slide in
    sc = bot.shot()
    xs = sc.cards()
    live = [x for x in xs if not sc.card_used(x)]
    counts = sc.card_counts(xs)
    corners = shape(ring(sc), min(len(live), MOST_CORNERS))
    if not live or not corners:
        bot.save_shot("builder-no-cards")
        bot.once("bb-cards", "The Builder Base troop bar could not be read")
        return None
    hero = find_hero(bot, sc, live)
    live.sort(key=lambda x: x != hero)
    if stage == 2:
        bot.log.info("Second stage: %d to drop, survivors and reinforcements together", len(live))
    y = sc.space.y(1000)
    before = {x: sc.patch(sc.card_box(x)).copy() for x in live}
    place = {x: corners[i % len(corners)] for i, x in enumerate(live)}

    def drop(cards, attempt):
        pts = []
        for x in cards:
            pts += [(x, y)] + [place[x][attempt]] * max(1, counts.get(x, 1))
        bot.taps(pts, gap=0.08)
    drop(live, 0)
    for attempt in range(1, 5):                          # a spot can be blocked: try right next to it
        bot.sleep(0.4)
        sc = bot.shot()
        left = [x for x in live if attempt < len(place[x]) and not _changed(before[x], sc.patch(sc.card_box(x)))]
        if not left:
            break
        drop(left, attempt)
    return hero

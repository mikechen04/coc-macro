"""Your armies in the game: what is loaded now, the Saved Recipes list, and loading an army from its link.
Nothing here ever overwrites or deletes a saved army."""

import re

import cv2
import numpy as np

from .presets import TROOPS, kind_of
from .screens import RISKY_WORDS, classify, costs
from .vision import key, reader

# What the game writes on its buttons after an army link is not known for sure, so every likely one is listed.
YES = ("Okay", "Confirm", "Continue", "Yes")
USE = ("Save and Use", "Save & Use", "Use Army Recipe", "Use Recipe", "Use Army", "Use", "Apply", "Load Army", "Load", "Copy Army", "Copy")
EXACT = 0.97                                             # the army that you picked, not one that looks like it
CLOSE = 0.95                                             # the army from the link, when the game could not take all of it
FITS = 0.65                                              # how much of the army must be right
SAVE_SCREEN = "Save army as new"                         # "... recipe", which can be read in two pieces


def _letters(light, level):
    """(how many letters, a picture of just those) from the corner of a tile."""
    ink = (light > level).astype(np.uint8)
    n, marks, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    low = st[:, 1] + st[:, 3]
    keep = [i for i in range(1, n) if 24 <= st[i, 3] <= 72 and st[i, 2] <= 60 and st[i, 0] + st[i, 2] < 173
            and low[i] < 98 and st[i, 4] > 90]           # letters, not the frame or the drawing
    keep = [i for i in keep if any(abs(low[i] - low[k]) < 9 for k in keep if k != i)]       # on one line
    if not any(st[i, 0] < 45 for i in keep):             # a tile starts with its x
        return 0, None
    count, top, end = len(keep), min(st[i, 1] for i in keep) - 5, max(low[i] for i in keep) + 5
    for i in sorted(range(1, n), key=lambda i: st[i, 0]):       # a thin 3 can fall into two pieces, so pieces on the line count too
        if i not in keep and st[i, 1] >= top and low[i] <= end and st[i, 3] >= 8 and 5 < st[i, 2] <= 45 and st[i, 4] > 50 \
                and any(-30 < st[i, 0] - st[k, 0] - st[k, 2] < 14 for k in keep):
            keep.append(i)
    return count, np.where(np.isin(marks, keep), 0, 255).astype(np.uint8)


def numbers(sc, spots, s=None):
    """The x14 kind of numbers that stand in the top left corner of the tiles at these spots: [14, 3, ...]."""
    s, tiles = s or sc.space.s, []
    for x, y in spots:
        tile = sc.patch((round(x), round(y), round(x + 58 * s), round(y + 33 * s)))
        if tile.size == 0:
            continue
        light = cv2.resize(tile, (174, 99), interpolation=cv2.INTER_CUBIC).min(axis=2)
        best = max((_letters(light, level) for level in (185, 160, 215)), key=lambda b: b[0])       # the first of the best
        if best[0]:
            tiles.append(best[1])
    if not tiles:
        return []
    gap = np.full((99, 70), 255, np.uint8)
    out = []
    for i in range(0, len(tiles), 6):                    # next to each other on white, so the reader sees nothing else
        line = np.hstack([gap] + [p for t in tiles[i:i + 6] for p in (t, gap)])
        line = cv2.copyMakeBorder(line, 100, 100, 0, 0, cv2.BORDER_CONSTANT, value=255)
        read = " ".join(t.raw for t in sorted(reader.read(cv2.cvtColor(line, cv2.COLOR_GRAY2BGR)), key=lambda t: t.x))
        read = re.sub(r"(?<=[x×\d])\s*[il|]", "1", read.lower()).replace("o", "0")
        out += [int(n) for n in re.findall(r"[x×]\s*(\d{1,3})(?!\d)", read)]
    return out


def fit(seen, army):
    """How much of the plan is there, 0 to 1. None if the numbers could not be read. Big parts of the army count more, a
    small difference is fine, and the siege machine does not count. seen = the numbers in their order, or
    (troops, spells) if it is known which is which."""
    if isinstance(seen, tuple):
        return _fit(*seen, army) if any(seen) else None
    return max(_fit(seen[:i], seen[i:], army) for i in range(len(seen) + 1)) if seen else None       # troops come first


def _fit(troops, spells, army):
    space = in_space = count = parts = extra = 0
    for kind, left in (("troop", list(troops)), ("spell", list(spells))):
        plan = sorted(((n * (TROOPS[u][0] if kind == "troop" else 1), n) for u, n in army.items() if kind_of(u) == kind), reverse=True)
        for size, n in plan:
            near = min((k for k in left if abs(k - n) <= n // 5), key=lambda k: abs(k - n), default=None)
            space, parts = space + size, parts + 1
            if near is not None:
                left.remove(near)
                good = 1 - abs(near - n) / n
                in_space, count = in_space + size * good, count + good
        extra += len([k for k in left if k > 1])         # a single 1 can be the siege machine
    return 0.6 * in_space / max(1, space) + 0.4 * count / max(1, parts, count + extra)


def loaded(sc):
    """(troops, spells): the numbers on the My Army tab, without the siege machine and the Clan Castle."""
    first, last = sc.find("My Army"), sc.find("Cookbook")       # the size of the buttons, exactly, from the tabs
    s = (last.cx - first.cx) / 943 if first and last else 0
    if not 0.9 < s / sc.space.s < 1.1:
        s = sc.space.s

    def row(y, n):
        return numbers(sc, [(sc.w / 2 + (858 + 130.5 * i - 960) * s, sc.h / 2 + (y - 540) * s) for i in range(n)], s)
    return row(332, 7), row(560, 4)


def heroes(sc):
    """(picked, places) of the heroes on the My Army tab, or None."""
    box = sc.space.box(180, 252, 125, 76, "cc")
    m = next((m for t in sc.region(box, max(1.5, 1620 / sc.h)) if (m := re.search(r"(\d)\s*/\s*(\d)", t.raw))), None)
    return (int(m.group(1)), int(m.group(2))) if m else None


class Card:
    """One army of the Saved Recipes list that can be seen now."""

    def __init__(self, sc, use):
        sp, y = sc.space, use.cy
        s = (use.cx - sc.w / 2) / 682                    # the size of the buttons, exactly
        s = s if 0.9 < s / sp.s < 1.1 else sp.s

        def x(ref):
            return round(sc.w / 2 + (ref - 960) * s)
        box = (x(274), max(0, round(y - 76 * s)), x(1040), max(1, round(y - 30 * s)))
        words = sorted((t for t in sc.region(box, max(1.5, 2160 / sc.h)) if t.key and not re.search(r"\d/\d", t.raw)), key=lambda t: t.x)
        self.name = " ".join(t.raw.strip() for t in words)
        self.numbers = numbers(sc, [(x(234 + 93.6 * i), y - 22 * s) for i in range(13)], s)
        self.pencil = x(258), round(y - 53 * s)
        self.use = use
        self.id = (tuple(self.numbers), key(self.name) if y > sp.y(300, "cc") else "")     # the top one's name can be cut off


def cards(bot, sc=None):
    sc = sc or bot.shot()
    return [Card(sc, t) for t in sorted(sc.texts, key=lambda t: t.cy) if t.key == "use" and t.cx > sc.space.x(1500, "c")
            and not sc.dimmed(t)], sc


def scroll(bot, down):
    """Drags the list by about one army, away from the buttons and from the handle that changes the order."""
    sp = bot.screen.space
    a, b = sp.pt(1000, 760, "cc"), sp.pt(1000, 460, "cc")
    bot.dev.swipe(*((a, b) if down else (b, a)), 900)
    bot.sleep(0.6)


def open_list(bot, tab):
    """Opens the Saved Recipes tab. Its first picture."""
    bot.tap_text(tab) if tab else bot.tap_ref(954, 177, "cc")
    return bot.look(lambda s: any(t.key == "use" for t in s.texts) or s.says("create"), 2)


def find(bot, name, army, least=FITS, sc=None):
    """Goes through the open list and picks the army with the right troops. Among equals, or if the numbers cannot be
    read, the name decides. None if nothing is right."""
    best, rank, seen, last = None, 0, set(), None
    for _ in range(25):
        now, sc = cards(bot, sc)
        new = [c for c in now if c.id not in seen]
        for c in new:
            seen.add(c.id)
            named, share = key(c.name) == key(name), fit(c.numbers, army) if army else None
            score = 0.5 if share is None and named else share + 0.01 * named if share and share >= least else 0
            if score > rank:
                best, rank = c, score
        where = [(t.key, t.cy) for t in sc.texts if t.key]
        still = last is not None and len(set(where) & set(last)) > 0.6 * len(where)
        if rank > 1.005 or (still and not new) or sc.says("create"):        # one that is only half on the screen has no Use yet
            break
        last, sc = where, None
        scroll(bot, True)
    bot.log.info("Looked at %d saved armies%s", len(seen), f": {best.name or 'one without a readable name'} fits" if best else ", none fits")
    for _ in range(25 if best else 0):                   # back to where it was
        now, _ = cards(bot)
        hit = next((c for c in now if c.id == best.id), None)
        if hit:
            return hit
        scroll(bot, False)
    return None


def use_saved(bot, sc, name, army, least=FITS):
    """Loads the right army from the Saved Recipes tab. True if it is loaded."""
    tab = sc.find("Saved Recipes")
    card = find(bot, name, army, least, open_list(bot, tab))
    if not card:
        bot.save_shot("saved-armies")
        return False
    return use(bot, card)


def use(bot, card):
    """Presses Use on this army of the open list. True if it is loaded."""
    bot.do(f"Loading your saved army {card.name}")
    if not bot.tap((card.use.cx, card.use.cy), closing=True):
        return False                                     # closing: the list lies over the resources, so this is no + button
    for _ in range(8):
        bot.sleep(0.6)
        sc = bot.shot()
        mine = sc.find("My Army") and sc.find("Cookbook") and not any(t.key == "use" for t in sc.texts)
        if classify(sc) == "army" or mine and any(loaded(sc)):      # opened by an army link, it has no Attack! button
            bot.log.info("Loaded your saved army %s", card.name)
            return True
        ok = next((t for t in sc.texts if sc.same(t, "Okay") and not sc.dimmed(t)), None)
        lit = " ".join(t.key for t in sc.texts if not sc.dimmed(t))
        if any(w in lit for w in ("gems", "buy", "notenough", "shop")):
            bot.close_window(sc)
            return False
        if ok and sc.says("recipe", "army") and not costs(sc, ok):
            bot.tap_text(ok)
        elif not ok and sc.find("My Army") and sc.find("Cookbook"):
            bot.tap_text(sc.find("My Army"))             # it stayed on the list
    return False


def empty_slot(sc):
    """The Save Army button of the empty place on the "Save army as new recipe" screen. The others would overwrite
    one of your armies: their cards show an army above the button."""
    s = sc.space.s
    for t in sorted((t for t in sc.texts if t.key in ("save", "savearmy") and t.cx > sc.space.x(1500, "c")
                     and not sc.dimmed(t)), key=lambda t: -t.cy):       # a dark one below it is a place that is not unlocked yet
        box = (sc.space.x(200, "c"), max(0, round(t.cy - 139 * s)), sc.space.x(1545, "c"), min(sc.h, round(t.cy + 60 * s)))
        hsv = cv2.cvtColor(sc.patch(box), cv2.COLOR_BGR2HSV)
        tiles = ((hsv[..., 0] > 35) & (hsv[..., 0] < 165) & (hsv[..., 1] > 70) & (hsv[..., 2] > 110)).sum() > 150 * s * s
        card = tiles or [o for o in sc.region(box, max(1.0, 1620 / sc.h)) if re.search(r"\d\s*/\s*\d|[x×]\d", o.raw) or len(o.key) > 3]
        whole = t.cy - 139 * s > sc.space.y(180, "cc")   # nothing of this card is scrolled away at the top
        return t if whole and not card else None         # only the last one can be the empty one
    return None


def import_army(bot, preset):
    """Opens the army's own link in the game and presses its free buttons until the army is in. True if that seems to
    have worked: the army is checked again before the next attack anyway."""
    if not preset["link"]:
        return False
    bot.go_village()
    bot.do(f"Loading {preset['name']} into the game")
    bot.dev.open_link(preset["link"])
    begin, pressed, tried, quiet, again, shown = bot.clock.time(), [], {}, 0, False, False
    while bot.clock.time() - begin < 90 and quiet < 12:
        bot.sleep(0.7)
        sc = bot.shot()
        state = classify(sc)
        if state == "village":
            if pressed or shown:
                break
            if not again and bot.clock.time() - begin > 20:      # the game was busy when the link came
                again = True
                bot.dev.open_link(preset["link"])
            continue
        if state == "gem_offer" or sc.says(*RISKY_WORDS, "overwrite", "discard", "replace"):
            bot.log.info("The game asks for something that can cost or delete, so the army is not loaded this way")
            break
        if not sc.says("army", "recipe"):
            if state in ("unknown", "loading"):
                quiet += state == "unknown"
            else:
                bot.handle(state, sc)
            continue
        if not shown:
            bot.save_shot("import")
        shown = True
        if state == "army" and (pressed or (fit(loaded(sc), preset["army"]) or 0) >= FITS):
            break                                        # it is on the My Army tab already
        if pressed and sc.find("Cookbook") and any(t.key == "use" for t in sc.texts):
            card = find(bot, "", preset["army"], CLOSE)         # the game only saved it: it is on the list, mostly as the last one
            if card and use(bot, card):
                return True
            break
        if sc.says(SAVE_SCREEN):
            t = to_empty(bot) if sum(t.key.startswith("save") for t in pressed) < 3 else None
            if not t:
                bot.log.info("The army could not be saved in an empty place in the game")
                break
            bot.new_slot = True
        else:
            single = [t for t in sc.texts if t.key in ("save", "saverecipe", "savearmyrecipe")]
            listed = sc.find("Cookbook")                 # there, each Use belongs to another saved army
            t = next((t for label in (YES if listed else YES + USE) for t in sc.texts if sc.same(t, label) and "?" not in t.raw
                      and not sc.dimmed(t) and tried.get((t.key, t.cy // 20), 0) < 2 and not costs(sc, t)), None)
            if not t and not listed and len(single) == 1 and tried.get((single[0].key, single[0].cy // 20), 0) < 2 and not costs(sc, single[0]):
                t = single[0]
        if not t:
            quiet += 1
            continue
        quiet = 0
        bot.save_shot("import")
        bot.log.info('Loading the army: pressed "%s"', t.raw)
        tried[(t.key, t.cy // 20)] = tried.get((t.key, t.cy // 20), 0) + 1
        pressed.append(t)
        bot.tap_text(t)
    if classify(bot.screen) not in ("village", "army"):
        bot.save_shot("import")
        bot.log.info("The army screen after that says: %s", ", ".join(t.raw for t in bot.screen.texts[:25]) or "nothing")
    if not shown:
        bot.log.info("The game did not open the army link")
    bot.go_village()
    return shown


def to_empty(bot):
    """Scrolls the "Save army as new recipe" screen to its empty place. Its button, or None if all places are taken."""
    last = None
    for _ in range(25):
        sc = bot.shot()
        if not sc.says(SAVE_SCREEN):
            return None
        t = empty_slot(sc)
        place = [w.cy for w in sc.texts if w.key == "save"]
        if t or place == last:
            return t
        last = place
        scroll(bot, True)
    return None


def keep(bot, name, army):
    """Saves the army on the My Army tab in an empty place, under this name. If that does not work, the army is still
    loaded, so nothing stops."""
    bot.do(f"Saving the army in the game as {name}")
    sc = bot.screen
    tab = sc.find("Saved Recipes")
    if tab:
        card = find(bot, name, army, sc=open_list(bot, tab))
        if card:                                         # it is there already, so no second copy
            if bot.new_slot and key(card.name) != key(name):
                rename(bot, name, army)
            return bot.go_village()
        tab = bot.screen.find("My Army")
    if tab:
        bot.tap_text(tab)
        bot.sleep(0.6)
    if classify(bot.shot()) != "army":
        return bot.go_village()
    bot.tap_ref(671, 178, "cc")                          # the save button on the My Army tab
    bot.look(lambda s: s.says(SAVE_SCREEN), 2)
    t = to_empty(bot)
    if not t:
        bot.save_shot("keep")
        bot.log.info("There was no empty place to save the army in the game, so it is only loaded")
        return bot.go_village()
    bot.tap_text(t)
    bot.sleep(1.2)
    if not rename(bot, name, army):
        bot.save_shot("keep")
        bot.log.info('Saved the army, but could not name it. You can call it "%s" in the game yourself', name)
    bot.go_village()


def rename(bot, name, army):
    """Names the last army of the list, which is the new one, with the pencil next to its name."""
    sc = bot.shot()
    if not sc.find("Cookbook"):                          # it went somewhere else after saving
        bot.save_shot("keep")
        return False
    tab = sc.find("Saved Recipes")
    if not tab:
        return False
    open_list(bot, tab)
    last, now = None, []
    for _ in range(25):
        now, sc = cards(bot)
        if sc.says("create") or [c.id for c in now] == last:
            break
        last = [c.id for c in now]
        scroll(bot, True)
    if not now or (fit(now[-1].numbers, army) or 0) < FITS or not re.search(r"army\d*$", key(now[-1].name)):
        return False                                     # not surely the new one
    bot.tap(now[-1].pencil)
    bot.sleep(1.0)
    sc = bot.shot()
    bot.save_shot("rename")
    if sc.says(*RISKY_WORDS, "gem"):
        return False
    bot.dev.write(name)
    bot.sleep(1.0)
    for _ in range(2):
        sc = bot.shot()
        ok = next((t for label in (*YES, "Save", "Done") for t in sc.texts if sc.same(t, label) and not sc.dimmed(t)), None)
        if not ok or sc.says(*RISKY_WORDS, "gem") or costs(sc, ok):
            break
        bot.tap_text(ok)
        bot.sleep(0.9)
    if any(key(c.name) == key(name) for c in cards(bot)[0]):
        bot.log.info("Saved the army in the game as %s", name)
        return True
    return False

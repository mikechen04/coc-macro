"""Which account is open, and which Town Hall it has. Checked before anything else, so that one account never
plays with the settings of another."""

import difflib
import re

import cv2
import numpy as np

from .presets import TROOP_SPACE, limits, room
from .screens import classify, normal_match
from .vision import key

LEVELS = {"home": list(TROOP_SPACE), "builder": list(range(4, 11))}
HALL = {"home": "Town Hall", "builder": "Builder Hall"}
TAG = re.compile(r"#\s*([0-9A-Z]{6,11})\b")
TAG_FIX = str.maketrans("OBSIZ", "08512")                # letters that no tag has, and what they were


def nice(name):
    """The name as it is shown, in lower case. The game's small l looks like a capital I, so that is what gets read."""
    return re.sub(r"(?<=\w)I", "l", name.strip()).lower()


def fold(name):
    """A name for comparing: letters and digits that look the same count as the same."""
    return key(name).translate(str.maketrans("i10", "llo"))


def hall_picture(sc):
    """The Town Hall or Builder Hall at the top left of a village."""
    return cv2.resize(sc.patch(sc.space.box(42, 88, 95, 70, "l")), (95, 70), interpolation=cv2.INTER_AREA)


def dark(hall):
    """A window lies over the village: the light background behind the hall is only half as bright."""
    return float(np.percentile(hall, 95)) < 145


class Seen:
    """What the top left corner of the village shows: the name, a picture of the name, and one of the Town Hall."""

    def __init__(self, sc):
        box = sc.space.box(135, 45, 430, 52, "l")
        self.hall = hall_picture(sc)
        reads = []
        for grow in (1.5, 1.0, 2.2):                     # the reader gets letters wrong, so the best of three counts
            words = sorted((t for t in sc.region(box, max(grow, grow * 1080 / sc.h)) if t.key), key=lambda t: t.x)
            if words:
                reads.append(words[0])                   # anything further right is the village
        same = lambda t: sum(r.key == t.key for r in reads)
        best = max(reads, key=lambda t: (same(t), t.score), default=None)
        self.name = nice(best.raw) if best else ""
        # The white letters themselves. They look the same every time, however they are read.
        self.strip = cv2.resize((sc.patch(box).min(axis=2) > 200).astype(np.uint8) * 255, (430, 52), interpolation=cv2.INTER_AREA)
        self.picture = None
        if best:
            x0, x1 = ((v - box[0]) * 430 / (box[2] - box[0]) for v in (best.x, best.x + best.w))
            ink = np.flatnonzero(self.strip[:, max(0, int(x0) - 4):int(x1) + 5].any(axis=0))
            if len(ink) > 12:
                x0 = max(0, int(x0) - 4)
                self.picture = self.strip[:, x0 + ink[0]:x0 + ink[-1] + 1]


def same_name(picture, strip):
    """Is this picture of a name in the strip, letter for letter and with nothing right behind it?"""
    h, w = picture.shape
    if w + 8 > strip.shape[1] or h != strip.shape[0]:
        return False
    part = picture[6:-6]                                 # it can sit a little higher or lower
    _, top, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(strip, part, cv2.TM_CCOEFF_NORMED))
    if top < 0.85:
        return False
    here = strip[y:y + part.shape[0], x:x + w]
    for a in range(0, w, 12):                            # one other letter is another name
        a = min(a, w - 12)
        p, q = part[:, a:a + 12].astype(float), here[:, a:a + 12].astype(float)
        if np.abs(p - q).mean() > 0.45 * max(p.mean(), q.mean(), 20):
            return False
    beside = strip[8:-8, x + w + 2:x + w + 30], strip[8:-8, max(0, x - 14):max(0, x - 2)]
    return all(p.size == 0 or float(p.mean()) < 12 for p in beside)


def similar(a, b):
    """The same name with a letter or two misread. Other digits make it another name, like mike1 and mike2."""
    return bool(a and b) and (fold(a) == fold(b) or re.sub(r"\D", "", a) == re.sub(r"\D", "", b) and
                              difflib.SequenceMatcher(None, fold(a), fold(b)).ratio() >= 0.75)


def same_hall(a, b):
    """The same drawing. It stands still on its own background, so only its level changes it."""
    if a.std() < 4 or b.std() < 4:
        return False
    if dark(a) != dark(b):                               # older versions could save it while a chest lay over it
        a, b = (cv2.convertScaleAbs(p, alpha=2) if dark(p) else p for p in (a, b))
    return float(cv2.matchTemplate(a, b[4:-4, 4:-4], cv2.TM_CCOEFF_NORMED).max()) > 0.85 and \
        float(np.abs(cv2.resize(a, (19, 14)).astype(int) - cv2.resize(b, (19, 14))).mean()) < 25


def look(bot):
    """The top left corner of an open village. A chest or popup that just came up over it is dealt with first: the
    name shines through, but everything is darker, so the account would look like a new one."""
    for _ in range(4):
        sc = bot.shot()
        if classify(sc) == "village":
            seen = Seen(sc)
            if not dark(seen.hall):
                break
        else:
            seen = None
            bot.go_village()
        bot.sleep(0.5)
    return seen or Seen(bot.shot())


def read_tag(texts):
    for t in texts:
        m = TAG.search(t.raw.upper())
        if m:
            tag = m.group(1).translate(TAG_FIX)
            if re.fullmatch(r"[0289CGJLPQRUVY]{6,11}", tag):
                return "#" + tag
    return ""


def read_profile(bot, where):
    """Opens the profile with the button at the top left and closes it again. (tag, level), what could not be read
    is "" or None. Nothing in it is pressed."""
    sc = bot.shot()
    bot.tap(sc.space.pt(84, 105, "l"))
    sc = bot.look(lambda s: classify(s) != "village", 2)
    if classify(sc) == "village":
        return "", None
    tag = read_tag(sc.texts) or read_tag(sc.region((0, 0, sc.w, sc.h // 2), max(1.0, 1620 / sc.h)))
    words = " ".join(t.raw for t in sc.texts)
    m = re.search(HALL[where].replace(" ", r"\s*") + r"\W*(?:level|lvl|lv)?\W*(\d{1,2})\b", words, re.I)
    level = int(m.group(1)) if m and int(m.group(1)) in LEVELS[where] else None
    bot.go_village()
    return tag, level


def counters(sc):
    """[(240, 280), ...]: the "240/280" kind of numbers on the army screen, your own troops and spells first. They
    are small, so that part is read up close."""
    found = [re.search(r"(\d{1,3})\s*/\s*(\d{1,3})(?!\d)", t.raw)
             for t in sc.region(sc.space.box(830, 260, 900, 300, "cc"), max(1.0, 1080 / sc.h)) + sc.texts]
    return list(dict.fromkeys((int(m.group(1)), int(m.group(2))) for m in found if m))


def camps(sc, level=None):
    """{'troops': 280, 'spells': 11}: the most that fits, from the army screen."""
    tops = [top for _, top in counters(sc)]
    out = {}
    if tops and max(TROOP_SPACE.get(level, 0) / 2, 20) <= max(tops) <= 400:      # not the Clan Castle, which holds less
        out["troops"] = max(tops)
    spells = next((n for n in tops if n in (2, 4, 6, 7, 8, 9, 10, 11)), None)      # the first: heroes say 0/4 too
    if spells:
        out["spells"] = spells
    return out


# Where the army screen says how full everything is.
SPACE_NAMES = {"troops": "troops", "spells": "spells", "cc_troops": "Clan Castle troops", "cc_spells": "Clan Castle spells",
               "cc_sieges": "Clan Castle siege machines"}
SPACE_AT = {"troops": (931, 298), "spells": (922, 524), "cc_troops": (931, 763), "cc_spells": (1073, 763), "cc_sieges": (1181, 763)}


def spaces(sc, level):
    """{'troops': 280, 'cc_troops': 45, ...}: the room this account has, by where each number stands on the army
    screen. Only what is possible at this level."""
    out, top, s = {}, limits(level), sc.space.s
    for t in sc.region(sc.space.box(830, 260, 900, 540, "cc"), max(1.0, 1080 / sc.h)) + sc.texts:
        m = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})(?!\d)", t.raw)
        if not m or int(m.group(1)) > int(m.group(2)):
            continue
        n = int(m.group(2))
        for k, at in SPACE_AT.items():
            x, y = sc.space.pt(*at, "cc")
            if abs(t.cx - x) < 55 * s and abs(t.cy - y) < 30 * s and max(1, top[k] / 3 if "troops" in k else 1) <= n <= top[k]:
                out[k] = n
    return out


def fit_space(bot, level):
    """Corrects the army space in the settings when the game shows other numbers. True if something changed."""
    if not bot.accounts:
        return False
    have, off = room(level, bot.cfg["space"]), {}
    for _ in range(2):                                   # a misread number does not look the same twice
        was, off = off, {k: n for k, n in spaces(bot.screen, level).items() if n != have[k]}
        if not off or was == off:
            break
        bot.shot()
    if not off or was != off:
        return False
    bot.log.info("Army space changed to what the game shows: %s", ", ".join(f"{SPACE_NAMES[k]} {n}" for k, n in off.items()))
    top = limits(level)
    bot.accounts.set_space({k: -1 if n == top[k] else n for k, n in off.items()})
    return True


def read_camps(bot):
    """Looks at the army screen without starting anything."""
    from . import battle
    end = bot.clock.time() + 25
    while bot.clock.time() < end:
        sc = bot.shot()
        state = classify(sc)
        if state == "village":
            battle.open_menu(bot)
        elif state == "attack_menu" and normal_match(sc):
            bot.press(normal_match(sc), 1.5)
        elif state == "army":
            found = camps(sc)
            found["all"] = {level: spaces(sc, level) for level in TROOP_SPACE}      # the level is only known later
            bot.go_village()
            return found
        else:
            break
    bot.go_village()
    return {}


def check(bot, where):
    """Makes sure that the settings belong to this account and its level. Asks you when it is not sure."""
    if not bot.accounts:
        return
    for _ in range(2):                                   # one bad look is not another account
        seen = look(bot)
        prof = bot.accounts.known(where, seen)
        if prof:
            return bot.accounts.open(prof, seen)
        bot.sleep(1)
    bot.do("Looking at your account")
    tag, level = read_profile(bot, where)
    prof = bot.accounts.find(tag, seen) or (bot.accounts.mine() if not tag and not seen.name else None)
    if prof and bot.accounts.ready(prof, where, seen):   # only its name was read a little differently
        return bot.accounts.open(prof, seen)
    if not prof and not tag:                             # never a second profile only because of a misread name
        for old in bot.accounts.alike(where, seen):
            if bot.confirm(f"Is this your account {old['name']}?", seen.hall):
                return bot.accounts.open(old, seen)
    setup(bot, where, seen, tag, level, prof)


def setup(bot, where, seen, tag, level, prof):
    from .bot import Fatal
    hall, who = HALL[where], seen.name or "this account"
    old = dict(prof.get(where, {})) if prof else {}
    bot.log.info("Setup: %s is new here, or its %s or army changed", who, hall)
    space = read_camps(bot) if where == "home" else {}
    fits = [th for th, top in TROOP_SPACE.items() if top == space.get("troops")]
    picked = bot.accounts.picked(where) if prof is None else None       # you said it when you made this profile
    wrong = where == "home" and picked and space.get("troops", 0) > TROOP_SPACE[picked]
    guess = level or not wrong and picked or (fits[0] if len(fits) == 1 else None)
    if not picked or level not in (None, picked) or wrong:
        level = bot.confirm(f"Which {hall} does {who} have?", seen.hall, kind="level", levels=LEVELS[where], guess=guess)
    else:
        level = picked
    if level not in LEVELS[where]:
        raise Fatal(f"Stopped: the macro has no attacks for this {hall}, only for {LEVELS[where][0]} to {LEVELS[where][-1]}.")
    if where == "home" and space.get("troops", 0) > TROOP_SPACE[level]:
        raise Fatal(f"Stopped: your camps hold {space['troops']} troops, more than Town Hall {level} can have. Press Start and "
                    "pick the right Town Hall.")
    bot.accounts.use(where, tag, seen, level, space, prof)
    same = old.get("ok") and old["level"] == level and bot.cfg["setup_done"]       # its army was confirmed before
    if where == "home" and not (same and bot.preset_of(where)["level"] == level):
        if not bot.cfg["setup_done"]:
            bot.confirm("On the Attacks page, untick what you haven't unlocked. Then press Done there.", None,
                        kind="attacks", done=lambda: bot.cfg["setup_done"])
        while True:
            army = bot.preset_of(where)
            if army["level"] != level:
                bot.confirm(f"{army['name']} is for Town Hall {army['level']}, but {who} has {level}. Pick another army.", None,
                            kind="attacks", done=lambda: bot.preset_of(where)["level"] == level)
                continue
            units = ", ".join(f"{n} {u}" for u, n in army["army"].items())
            yes = bot.confirm(f"Attack with {army['name']}? {units}.", None, kind="army",
                              done=lambda a=army: bot.preset_of(where) != a and "changed")
            if yes is True:
                break
            if yes is False:
                bot.confirm("Press Use on another army.", None, kind="attacks",
                            done=lambda a=army: bot.preset_of(where) != a)
    bot.accounts.confirm(where)
    bot.log.info("Setup done: %s, %s %d", who, hall, level)
    bot.go_village()

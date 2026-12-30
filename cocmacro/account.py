"""Which account is open, and which Town Hall it has. Checked before anything else, so that one account never
plays with the settings of another."""

import difflib
import re

import cv2
import numpy as np

from .presets import TROOP_SPACE
from .screens import classify, normal_match

LEVELS = {"home": list(TROOP_SPACE), "builder": list(range(4, 11))}
HALL = {"home": "Town Hall", "builder": "Builder Hall"}
TAG = re.compile(r"#\s*([0-9A-Z]{6,11})\b")
TAG_FIX = str.maketrans("OBSIZ", "08512")                # letters that no tag has, and what they were


class Seen:
    """What the top left corner of the village shows: the name, and a picture of the Town Hall."""

    def __init__(self, sc):
        box = sc.space.box(135, 45, 430, 52, "l")
        self.name = ""
        for grow in (1.5, 1.0, 2.2):
            words = sorted((t for t in sc.region(box, max(grow, grow * 1080 / sc.h)) if t.key), key=lambda t: t.x)
            if words:
                self.name = words[0].raw.strip()         # anything further right is the village
                break
        hall = sc.patch(sc.space.box(42, 88, 95, 70, "l"))
        self.hall = cv2.resize(hall, (95, 70), interpolation=cv2.INTER_AREA)


def similar(a, b):
    """The same name with a letter or two misread. Other digits make it another name, like mike1 and mike2."""
    return bool(a and b) and re.sub(r"\D", "", a) == re.sub(r"\D", "", b) and \
        difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def same_hall(a, b):
    """The same drawing. It stands still on its own background, so only its level changes it."""
    if a.std() < 4 or b.std() < 4:
        return False
    return float(cv2.matchTemplate(a, b[4:-4, 4:-4], cv2.TM_CCOEFF_NORMED).max()) > 0.85 and \
        float(np.abs(cv2.resize(a, (19, 14)).astype(int) - cv2.resize(b, (19, 14))).mean()) < 25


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
    bot.sleep(1.5)
    sc = bot.shot()
    if classify(sc) == "village":
        return "", None
    tag = read_tag(sc.texts) or read_tag(sc.region((0, 0, sc.w, sc.h // 2), max(1.0, 1620 / sc.h)))
    words = " ".join(t.raw for t in sc.texts)
    m = re.search(HALL[where].replace(" ", r"\s*") + r"\W*(?:level|lvl|lv)?\W*(\d{1,2})\b", words, re.I)
    level = int(m.group(1)) if m and int(m.group(1)) in LEVELS[where] else None
    bot.go_village()
    return tag, level


def camps(sc, level=None):
    """{'troops': 280, 'spells': 11}: the most that fits, from the army screen."""
    tops = [int(m.group(1)) for t in sc.texts if (m := re.search(r"\d{1,3}\s*/\s*(\d{1,3})(?!\d)", t.raw))]
    out = {}
    if tops and max(TROOP_SPACE.get(level, 0) / 2, 20) <= max(tops) <= 400:      # not the Clan Castle, which holds less
        out["troops"] = max(tops)
    out.update({"spells": n for n in tops if n in (2, 4, 6, 7, 8, 9, 10, 11)})
    return out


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
            bot.tap_text(normal_match(sc))
            bot.sleep(1.5)
        elif state == "army":
            found = camps(sc)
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
        seen = Seen(bot.shot())
        prof = bot.accounts.known(where, seen)
        if prof:
            return bot.accounts.open(prof)
        bot.sleep(1)
    bot.do("Looking at your account")
    tag, level = read_profile(bot, where)
    prof = bot.accounts.find(tag, seen) or (bot.accounts.mine() if not tag and not seen.name else None)
    if prof and bot.accounts.ready(prof, where, seen):   # only its name was read a little differently
        return bot.accounts.open(prof, seen)
    setup(bot, where, seen, tag, level, prof)


def setup(bot, where, seen, tag, level, prof):
    from .bot import Fatal
    hall, who = HALL[where], seen.name or "this account"
    bot.log.info("Setup: %s is new here, or its %s or army changed", who, hall)
    space = read_camps(bot) if where == "home" else {}
    fits = [th for th, top in TROOP_SPACE.items() if top == space.get("troops")]
    guess = level or (fits[0] if len(fits) == 1 else None)
    level = bot.confirm(f"Which {hall} does {who} have?", seen.hall, kind="level", levels=LEVELS[where], guess=guess)
    if level not in LEVELS[where]:
        raise Fatal(f"Stopped: the macro has no attacks for this {hall}, only for {LEVELS[where][0]} to {LEVELS[where][-1]}.")
    if where == "home" and space.get("troops", 0) > TROOP_SPACE[level]:
        raise Fatal(f"Stopped: your camps hold {space['troops']} troops, more than Town Hall {level} can have. Press Start and "
                    "pick the right Town Hall.")
    bot.accounts.use(where, tag, seen, level, space, prof)
    if where == "home":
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

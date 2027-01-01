"""Decides which screen the game is on. The order matters: windows on top come first."""

import re

import cv2

from .vision import Screen

# Words that only appear when the game wants gems or real money.
GEM_WORDS = ("enter shop", "not enough gems", "missing resources", "buy missing", "get more gems", "buy gems",
             "use gems", "spend gems", "gems?", "for gems", "buy resources", "not enough gold",
             "not enough elixir", "need more gold", "need more elixir")
# An "Okay" next to these could cost or remove something, so it is never pressed.
RISKY_WORDS = ("gems", "buy", "purchase", "are you sure", "do you really", "surrender", "remove", "leave clan",
               "quit", "cancel upgrade", "spend", "delete", "log out", "disconnect", "clear obstacle", "finish now",
               "speed up", "instantly")
SAFE_BUTTONS = ("Return Home", "Claim Reward", "Claim All", "Claim", "Collect All", "Continue", "Okay", "I Understand",
                "Got it", "Later", "Not now", "No thanks", "Skip", "Collect", "Open Chest", "Open")
# Buttons that are never pressed, whatever the screen is.
NEVER = {"remove", "removeobstacle", "clear", "clearobstacle", "buy", "buynow", "purchase", "finishnow", "speedup"}
# "Tap!" on a chest, "Tap to continue" under its rewards.
TAP_WORDS = re.compile(r"tap(to(open|continue|claim|collect|reveal|close)|thechest.*|anywhere.*|chest.*)?")


FULL_SCREENS = {
    "update": ("new version", "update available", "update required", "please update"),
    "maintenance": ("maintenance",),
    "break": ("personal break", "take a break", "been online for too long", "been playing too long"),
}


def attack_button(sc: Screen):
    """The village's own button, bottom left, only if nothing dims it. Since October 2026 it says Battle."""
    t = sc.find("Battle", "Attack!", "Attack", box=sc.space.box(0, 860, 270, 220, "l"))
    return t if t and not sc.dimmed(t) else None


def tap_hint(sc: Screen):
    """The game's own words asking for a tap: on a chest or snack pack, or under what was in it."""
    x0, y0, x1, y1 = sc.space.box(500, 100, 920, 950, "c")
    return next((t for t in sc.texts if TAP_WORDS.fullmatch(t.key) and x0 <= t.cx <= x1 and y0 <= t.cy <= y1), None)


def costs(sc: Screen, t):
    """True if a number stands on this button: a price. Free buttons have none."""
    pad = int(1.2 * t.h)
    area = (max(0, t.x - 2 * pad), max(0, t.y - pad), min(sc.w, t.x + t.w + 2 * pad), min(sc.h, t.y + t.h + pad))
    return any(ch.isdigit() for n in sc.region(area, max(1.0, 1080 / sc.h)) for ch in n.raw)


def village_shown(sc: Screen):
    """The Battle button, or else the Build button in the other corner, in case one of them cannot be read."""
    return bool(attack_button(sc) or build_button(sc))


def end_button(sc: Screen):
    """Surrender or End Battle, bottom left. The two words are sometimes read as two pieces."""
    if not hasattr(sc, "end_seen"):                      # asked several times about the same picture
        area = sc.space.box(0, 700, 420, 220)
        end = sc.find("End", box=area)
        sc.end_seen = sc.find("Surrender", "End Battle", box=area) or (end if end and sc.find("Battle", box=area) else None)
    return sc.end_seen


def blue_button(sc: Screen, spot):
    """True if this place is as blue as the Ranked button. The village's Battle button is yellow."""
    x, y = sc.space.pt(*spot, "l")
    d = int(30 * sc.space.s)
    hsv = cv2.cvtColor(sc.patch((x - d, y - d, x + d, y + d)), cv2.COLOR_BGR2HSV)
    return float(((hsv[..., 1] > 90) & (hsv[..., 2] > 110) & (hsv[..., 0] > 85) & (hsv[..., 0] < 130)).mean()) > 0.2


def normal_match(sc: Screen):
    """The Find a Match button of the normal Battle card, or None if there is any doubt. Ranked has its own
    card in the same menu: its title says Ranked and its button is blue, the normal one is yellow."""
    s, sure = sc.space.s, []
    ranked = [t for t in sc.texts if "ranked" in t.key or "legendleague" in t.key]
    for t in sc.texts:
        if not sc.same(t, "Find a Match"):
            continue
        if any(0 <= t.cy - r.cy < 420 * s and abs(t.cx - r.cx) < 300 * s for r in ranked):
            continue
        hsv = cv2.cvtColor(sc.patch((t.x - t.h // 2, t.y - t.h // 3, t.x + t.w + t.h // 2, t.y + t.h * 4 // 3)),
                           cv2.COLOR_BGR2HSV)
        strong = (hsv[..., 1] > 90) & (hsv[..., 2] > 110)
        yellow = float((strong & (hsv[..., 0] > 8) & (hsv[..., 0] < 36)).mean())
        blue = float((strong & (hsv[..., 0] > 85) & (hsv[..., 0] < 130)).mean())
        if yellow > 0.2 and yellow > 2 * blue:
            sure.append(t)
    return sure[0] if len(sure) == 1 else None


def village(sc: Screen):
    """'home' or 'builder', from the resource list at the top right: only the home village has dark
    elixir, which pushes the gem counter with its green + down to a fourth row. None = not sure. A number that
    could not be read never counts as proof of the Builder Base."""
    rows, plus, size = sc.list_rows()
    if size is None:
        return None

    def nth(y):                                          # 0 is the first row
        return round((y / size - 48) / 62.4)
    if plus:
        return {2: "builder", 3: "home"}.get(nth(plus[0]))
    return "home" if any(nth(y) == 3 for y in rows) else None


def build_button(sc: Screen):
    t = sc.find("Build", box=sc.space.box(1700, 940, 220, 140, "r"))
    return t if t and not sc.dimmed(t) else None


def panel_open(sc: Screen):
    """The list behind the Build button: its X is in the corner, and the buttons stay bright."""
    x = sc.close_button()
    return bool(x and x[0] > sc.space.x(1840) and x[1] < sc.h * 0.08)


def timer(sc: Screen):
    """'prepare' or 'battle' from the words over the clock, top middle. None if they are not there or a window is on top."""
    t = sc.find("Battle starts in:", "Battle ends in:", box=sc.space.box(560, 0, 800, 120, "c"))
    if not t or sc.dimmed(t):
        return None
    return "prepare" if sc.same(t, "Battle starts in:") else "battle"


def recognize(sc: Screen):
    """The village or a battle, from buttons seen before. None = not one of them, or not sure."""
    if sc.known.sees("Battle", sc) and sc.known.sees("Build", sc):
        return "build_panel" if panel_open(sc) else "village"
    if sc.known.sees("End", sc):
        if sc.find("Next", box=sc.space.box(1450, 700, 470, 230)):
            return "scouting"
        return "prepare" if sc.find("Battle starts in:", box=sc.space.box(560, 0, 800, 120, "c")) else "battle"
    if sc.known.last in ("prepare", "battle"):           # the Builder Base has moments without that button
        return timer(sc)
    return None


def classify(sc: Screen) -> str:
    if not sc.known:
        return read_screen(sc)
    state = recognize(sc)
    if not state:
        state = read_screen(sc)
        if state in ("village", "build_panel"):
            for name, t in (("Battle", attack_button(sc)), ("Build", build_button(sc))):
                if t:
                    sc.known.learn(name, sc, t)
        elif state in ("scouting", "prepare", "battle"):
            t = end_button(sc)
            if t and not sc.dimmed(t):
                sc.known.learn("End", sc, t)
    sc.known.last = state
    return state


def on_table(sc):
    """A reward on the wooden table that fills the screen, without a word on it. It waits for taps in the middle."""
    if len([t for t in sc.texts if len(t.key) > 2]) > 2:
        return False
    hsv = cv2.cvtColor(cv2.resize(sc.img, (192, 108), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
    wood = (hsv[..., 0] > 4) & (hsv[..., 0] < 22) & (hsv[..., 1] > 70)
    return min(wood[11:97, 44:59].mean(), wood[11:97, 136:146].mean()) > 0.88


def read_screen(sc: Screen) -> str:
    says, find, box = sc.says, sc.find, sc.space.box
    if says("confirm exit", "quit the game", "exit the game", "leave the game"):
        return "exit"
    if says("upgrade walls") and find("Okay"):
        return "wall_question"
    full = next((state for state, words in FULL_SCREENS.items() if says(*words)), None)
    if full and not sc.close_button():                   # a news window can have the same words, but it has an X
        return full
    if says("another device", "other device"):
        return "other_device"
    if says("anyone there") or find("Try again", "Reload game", "Reload"):
        return "reload"
    if says("live replay", "village is under attack", "being attacked"):
        return "under_attack"
    if tap_hint(sc):
        return "chest"
    if says("fense rewards"):                          # the Elixir Cart: Collect does not close it, the X does
        return "window"
    if find("Claim Reward") or find("Return Home") or (find("Return") and find("Home")):
        return "results"
    if (find("Find a Match") or find("Multiplayer") and find("Single Player", "Practice")) and not says(*GEM_WORDS):
        return "attack_menu"
    if village_shown(sc):
        return "build_panel" if panel_open(sc) else "village"
    if says(*GEM_WORDS):
        return "gem_offer"
    title = find("Buildings & Heroes", "Suggested upgrades", "Other upgrades")
    if title and not sc.dimmed(title) and sc.close_button():
        return "build_panel"
    if find("Next", box=box(1450, 700, 470, 230)):
        return "scouting"
    if find("Battle starts in:", box=box(560, 0, 800, 120, "c")):
        return "prepare"                             # the Builder Base's first stage has no End Battle button
    if end_button(sc) or timer(sc) == "battle":
        return "battle"
    if find("Find Now!"):
        return "builder_menu"
    if find("My Army") and find("Attack!", box=box(1350, 780, 570, 260)):
        return "army"
    if says("searching for", "finding opponent", "loading"):
        return "loading"
    if find(*SAFE_BUTTONS, box=box(330, 380, 1260, 660, "cc")):
        return "dialog"
    if on_table(sc):
        return "chest"
    # A lone small button is easily missed when reading a whole screen, so look at it up close.
    corner = box(0, 780, 420, 130, "l")
    if not any(corner[0] <= t.cx <= corner[2] and corner[1] <= t.cy <= corner[3] for t in sc.texts):
        sc.add(sc.region(corner))
        if end_button(sc):
            return "battle"
    sc.add(sc.region(box(520, 560, 880, 480, "cc")))     # Claim, Continue and Tap below a chest
    if tap_hint(sc):
        return "chest"
    if find("Claim Reward", "Return Home"):
        return "results"
    if find(*SAFE_BUTTONS, box=box(330, 380, 1260, 660, "cc")):
        return "dialog"
    if sc.close_button():
        return "window"
    for area in (box(0, 860, 270, 220, "l"), box(1700, 940, 220, 140, "r")):
        sc.add(sc.region(area, max(1.0, 1080 / sc.h)))
        if village_shown(sc):
            return "village"
    return "unknown"

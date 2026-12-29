"""Decides which screen the game is on. The order matters: windows on top come first."""

from .vision import Screen

# Words that only appear when the game wants gems or real money.
GEM_WORDS = ("enter shop", "not enough gems", "missing resources", "buy missing", "get more gems", "buy gems",
             "use gems", "spend gems", "gems?", "for gems", "buy resources", "not enough gold",
             "not enough elixir", "need more gold", "need more elixir")
# An "Okay" next to these could cost or remove something, so it is never pressed.
RISKY_WORDS = ("gems", "buy", "purchase", "are you sure", "do you really", "surrender", "remove", "leave clan",
               "quit", "cancel upgrade", "spend", "delete", "log out", "disconnect")
SAFE_BUTTONS = ("Return Home", "Claim Reward", "Claim", "Continue", "Okay", "I Understand", "Got it", "Later",
                "Not now", "No thanks", "Skip", "Collect")


def attack_button(sc: Screen):
    """The village's own Attack! button, bottom left, only if nothing dims it."""
    t = sc.find("Attack!", "Attack", box=sc.space.box(0, 860, 270, 220, "l"))
    return t if t and not sc.dimmed(t) else None


def village(sc: Screen):
    """'home' or 'builder', from the resource list at the top right: only the home village has dark
    elixir, which pushes the gem counter down to a fourth row."""
    s = sc.space.s
    ys = [y / s for y, _ in sc.numbers(sc.space.box(1590, 20, 260, 240, "r"))]
    if any(205 <= y <= 260 for y in ys):
        return "home"
    if any(140 <= y < 205 for y in ys):
        return "builder"
    return None


def classify(sc: Screen) -> str:
    says, find, box = sc.says, sc.find, sc.space.box
    if says("confirm exit", "quit the game", "exit the game", "leave the game"):
        return "exit"
    if says("upgrade walls") and find("Okay"):
        return "wall_question"
    if says("new version", "update available", "update required", "please update"):
        return "update"
    if says("maintenance"):
        return "maintenance"
    if says("personal break", "take a break", "been online for too long", "been playing too long"):
        return "break"
    if says("another device", "other device"):
        return "other_device"
    if says("anyone there") or find("Try again", "Reload game", "Reload"):
        return "reload"
    if says("live replay", "village is under attack", "being attacked"):
        return "under_attack"
    if find("Tap!", "Tap", "Tap to open", box=box(500, 100, 920, 600)):
        return "chest"
    if find("Claim Reward") or find("Return Home") or (find("Return") and find("Home")):
        return "results"
    if attack_button(sc):
        x = sc.close_button()
        if x and x[0] > sc.space.x(1840) and x[1] < sc.h * 0.08:
            return "build_panel"
        return "village"
    if says(*GEM_WORDS):
        return "gem_offer"
    if find("Next", box=box(1450, 700, 470, 230)):
        return "scouting"
    if find("Surrender", "End Battle", box=box(0, 700, 420, 220)):
        return "prepare" if says("battle starts in") else "battle"
    if find("Find Now!"):
        return "builder_menu"
    if find("Find a Match"):
        return "attack_menu"
    if find("My Army") and find("Attack!", box=box(1350, 780, 570, 260)):
        return "army"
    if says("searching for", "finding opponent", "loading"):
        return "loading"
    if find(*SAFE_BUTTONS, box=box(330, 380, 1260, 660, "c")):
        return "dialog"
    # A lone small button is easily missed when reading a whole screen, so look at it up close.
    corner = box(0, 780, 420, 130, "l")
    if not any(corner[0] <= t.cx <= corner[2] and corner[1] <= t.cy <= corner[3] for t in sc.texts):
        sc.add(sc.region(corner))
        if find("Surrender", "End Battle", box=corner):
            return "battle"
    if sc.close_button():
        return "window"
    return "unknown"

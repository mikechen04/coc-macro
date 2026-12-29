"""Built-in armies and how each one is dropped.

`source` says where an army comes from. Armies marked "adapted" were changed so they work without
a human aiming spells at single buildings. Every number can be edited on the Attacks page; edits
are stored in data/presets.json and never touch this file.
"""

import copy
import re

# name: (housing space, id used in the game's army links)
TROOPS = {
    "Barbarian": (1, 0), "Archer": (1, 1), "Goblin": (1, 2), "Giant": (5, 3), "Wall Breaker": (2, 4),
    "Balloon": (5, 5), "Wizard": (4, 6), "Healer": (14, 7), "Dragon": (20, 8), "P.E.K.K.A": (25, 9),
    "Minion": (2, 10), "Hog Rider": (5, 11), "Valkyrie": (8, 12), "Golem": (30, 13), "Witch": (12, 15),
    "Lava Hound": (30, 17), "Bowler": (6, 22), "Baby Dragon": (10, 23), "Miner": (6, 24),
    "Super Barbarian": (5, 26), "Super Archer": (12, 27), "Super Wall Breaker": (8, 28), "Super Giant": (10, 29),
    "Yeti": (18, 53), "Sneaky Goblin": (3, 55), "Rocket Balloon": (8, 57), "Ice Golem": (15, 58),
    "Electro Dragon": (30, 59), "Inferno Dragon": (15, 63), "Dragon Rider": (25, 65), "Super Witch": (40, 66),
    "Ice Hound": (40, 76), "Super Bowler": (30, 80), "Super Dragon": (40, 81), "Headhunter": (6, 82),
    "Super Wizard": (10, 83), "Super Minion": (12, 84), "Electro Titan": (32, 95), "Root Rider": (20, 110),
    "Druid": (16, 123), "Thrower": (16, 132),
}
SIEGES = {
    "Wall Wrecker": (1, 51), "Battle Blimp": (1, 52), "Stone Slammer": (1, 62), "Siege Barracks": (1, 75),
    "Log Launcher": (1, 87), "Flame Flinger": (1, 91), "Battle Drill": (1, 92),
}
SPELLS = {
    "Lightning Spell": (1, 0), "Healing Spell": (2, 1), "Rage Spell": (2, 2), "Jump Spell": (2, 3),
    "Freeze Spell": (1, 5), "Poison Spell": (1, 9), "Earthquake Spell": (1, 10), "Haste Spell": (1, 11),
    "Clone Spell": (3, 16), "Skeleton Spell": (1, 17), "Bat Spell": (1, 28), "Invisibility Spell": (1, 35),
    "Recall Spell": (2, 53), "Overgrowth Spell": (2, 70), "Revive Spell": (2, 98), "Totem Spell": (1, 120),
}
TROOP_SPACE = {12: 280, 13: 300, 14: 300, 15: 320, 16: 320, 17: 340, 18: 352, 19: 352}
SPELL_SPACE = 11
# Clan Castle room for (troops, spells, siege machines) at each Town Hall's best castle.
# From houseofclashers.com/home-village/army-buildings/clan-castle
CASTLE = {12: (40, 2, 1), 13: (45, 2, 1), 14: (45, 3, 1), 15: (50, 3, 1), 16: (50, 3, 2), 17: (55, 3, 2),
          18: (55, 4, 2), 19: (60, 4, 2)}
CP = "https://clashprogress.com/army/th"


def kind_of(unit):
    return "troop" if unit in TROOPS else "siege" if unit in SIEGES else "spell" if unit in SPELLS else "hero"


def D(unit, how="line", count=None):
    return {"do": "deploy", "unit": unit, "how": how, **({"count": count} if count else {})}


def W(seconds):
    return {"do": "wait", "s": seconds}


def S(unit, count, depth, spread=0.5):
    """depth 0 = where the troops go in, 1 = middle of the base. spread = how wide apart."""
    return {"do": "spell", "unit": unit, "count": count, "depth": depth, "spread": spread}


HEROES, REST = {"do": "heroes"}, {"do": "rest"}


def _edrag(boost="Rage Spell", hold="Freeze Spell", first=()):
    """E-Drags on the ends to clear the sides, the rest in the middle, spells as they move in."""
    return [D("Electro Dragon", "ends", 2), W(3), *first, D("Electro Dragon"), D("Siege Barracks", "middle"),
            D("Stone Slammer", "middle"), HEROES, D("Balloon"), D("Baby Dragon", "ends"), REST, W(5),
            S(boost, 2, 0.35), W(9), S(boost, 1, 0.7), S(hold, 2, 0.9), W(5), S(hold, 2, 1.0), W(5), S(hold, 9, 1.1)]


GOB_STEPS = [D("Super Wall Breaker"), W(2), D("Sneaky Goblin"), W(4), S("Jump Spell", 2, 0.6), REST, HEROES,
             W(4), S("Rage Spell", 3, 0.7)]


def _goblins(th):
    space = TROOP_SPACE[th]
    breakers = 3 if (space - 24) % 3 == 0 else 2 if (space - 16) % 3 == 0 else 4
    return {"id": f"th{th}-goblins", "village": "home", "level": th, "name": "Sneaky Goblin rush", "sides": 4,
            "army": {"Sneaky Goblin": (space - breakers * 8) // 3, "Super Wall Breaker": breakers,
                     "Jump Spell": 2, "Rage Spell": 3, "Freeze Spell": 1},
            "heroes": "Any", "steps": GOB_STEPS, "ability_after": 6,
            "note": "Fastest for loot. Both troops are Super Troops, so boost them in-game first. "
                    "The macro never does that for you.",
            "source": "Troop choice: trophycoach.com farming guide. Counts: filled to your camp size."}


def _home(th, name, army, steps, heroes, source, note="", sides=1, key="simple"):
    return {"id": f"th{th}-{key}", "village": "home", "level": th, "name": name, "army": army, "steps": steps,
            "heroes": heroes, "source": source, "note": note, "sides": sides, "ability_after": 12}


def _clone_dragons(extra=()):
    """Dragons clear both ends first, the main group goes up the middle, Clones land on it as it
    reaches the first buildings and Rage carries the copies into the core."""
    return [D("Dragon", "ends", 4), D("Baby Dragon", "ends"), W(4), D("Dragon", "middle"), D("Battle Blimp", "middle"),
            D("Siege Barracks", "middle"), D("Stone Slammer", "middle"), HEROES, *extra, D("Balloon", "middle"), REST,
            W(6), S("Clone Spell", 2, 0.30, 0.15), W(2), S("Rage Spell", 1, 0.42, 0.1), W(6),
            S("Clone Spell", 1, 0.62, 0.1)]


def _hydra():
    """Ice Hound in front to take the hits, Dragons on the ends, Dragon Riders behind the middle."""
    return [D("Dragon", "ends", 4), W(3), D("Ice Hound", "middle"), W(1), D("Dragon"), D("Dragon Rider"), HEROES,
            D("Baby Dragon", "ends"), D("Archer", "ends"), REST, W(5), S("Rage Spell", 1, 0.38, 0.1),
            S("Totem Spell", 2, 0.5), W(6), S("Totem Spell", 3, 0.8), S("Freeze Spell", 1, 0.95), W(5),
            S("Overgrowth Spell", 1, 1.15), S("Freeze Spell", 1, 1.0), W(5), S("Revive Spell", 1, 0.8)]


_CLONE_NOTE = "Clone and Rage are timed to land on the dragons as they push in."
_HYDRA_NOTE = "Strong air army with timed spells."
_HYDRA18 = {"Dragon": 8, "Dragon Rider": 6, "Ice Hound": 1, "Minion": 1, "Rage Spell": 1, "Freeze Spell": 2,
            "Revive Spell": 1, "Totem Spell": 5}
_Q = "Queen, Minion Prince, Warden"
_EDRAG_NOTE = "Air army that needs no aiming, so it suits a macro."
_18 = {"Electro Dragon": 10, "Dragon": 2, "Balloon": 2, "Minion": 1, "Siege Barracks": 1,
       "Totem Spell": 10, "Poison Spell": 1}
_18_STEPS = _edrag("Totem Spell", "Totem Spell", first=(D("Dragon", "ends"),))

# The first army of each level is the default: stronger, with timed spells. The second is simpler.
BUILTIN = [
    _home(12, "Clone Dragons", {"Dragon": 13, "Balloon": 2, "Baby Dragon": 1, "Battle Blimp": 1, "Rage Spell": 1,
                                "Clone Spell": 3},
          _clone_dragons(), _Q, CP + "12", _CLONE_NOTE + " Best with a Super Yeti in the Clan Castle.", key="main"),
    _home(13, "Clone Dragons", {"Dragon": 13, "Balloon": 4, "Minion": 2, "Baby Dragon": 1, "Headhunter": 1,
                                "Battle Blimp": 1, "Rage Spell": 1, "Clone Spell": 3},
          _clone_dragons(), _Q + ", Royal Champion", CP + "13", _CLONE_NOTE, key="main"),
    _home(14, "Clone Dragons", {"Dragon": 15, "Siege Barracks": 1, "Rage Spell": 1, "Clone Spell": 3},
          _clone_dragons(), _Q + ", Royal Champion", CP + "14", _CLONE_NOTE, key="main"),
    _home(15, "Clone Dragons", {"Dragon": 15, "Baby Dragon": 2, "Siege Barracks": 1, "Rage Spell": 1,
                                "Clone Spell": 3},
          _clone_dragons(), _Q + ", Royal Champion", CP + "15 (adapted)",
          "The guide walks the Royal Champion with 9 Invisibility Spells. That needs aiming, so it uses Clones instead.",
          key="main"),
    _home(16, "Hydra", {"Dragon": 7, "Dragon Rider": 5, "Ice Hound": 1, "Baby Dragon": 1, "Minion": 2, "Archer": 1,
                        "Rage Spell": 1, "Freeze Spell": 1, "Overgrowth Spell": 1, "Revive Spell": 1,
                        "Totem Spell": 4},
          _hydra(), _Q + ", Dragon Duke", CP + "16", _HYDRA_NOTE, key="main"),
    _home(17, "Hydra", {"Dragon": 8, "Dragon Rider": 5, "Ice Hound": 1, "Baby Dragon": 1, "Minion": 2, "Archer": 1,
                        "Rage Spell": 1, "Freeze Spell": 1, "Overgrowth Spell": 1, "Revive Spell": 1,
                        "Totem Spell": 4},
          _hydra(), _Q + ", Dragon Duke", CP + "17", _HYDRA_NOTE, key="main"),
    _home(18, "Hydra", dict(_HYDRA18), _hydra(), _Q + ", Dragon Duke", CP + "18", _HYDRA_NOTE, key="main"),
    _home(19, "Hydra", dict(_HYDRA18), _hydra(), _Q + ", Dragon Duke", CP + "18 (same troop and spell space)",
          "TH19 is new and has no proven army of its own yet, so this is the TH18 one.", key="main"),
    _home(12, "Electro Dragon spam", {"Electro Dragon": 8, "Balloon": 8, "Stone Slammer": 1, "Rage Spell": 3,
                                      "Freeze Spell": 5},
          _edrag(), "Archer Queen, Minion Prince, Grand Warden", CP + "12", _EDRAG_NOTE),
    _home(13, "Electro Dragon spam", {"Electro Dragon": 9, "Balloon": 6, "Siege Barracks": 1, "Rage Spell": 3,
                                      "Freeze Spell": 5},
          _edrag(), "King, Queen, Warden, Royal Champion", CP + "13 (adapted)",
          "The guide uses 6 Lightning on air defences. That needs aiming, so it is swapped for 3 Rage."),
    _home(14, "Electro Dragon + Balloon", {"Electro Dragon": 8, "Balloon": 10, "Baby Dragon": 1, "Siege Barracks": 1,
                                           "Rage Spell": 3, "Freeze Spell": 4, "Poison Spell": 1},
          _edrag(), "King, Queen, Warden, Royal Champion", CP + "14", _EDRAG_NOTE),
    _home(15, "Electro Dragon + Balloon", {"Electro Dragon": 9, "Balloon": 8, "Baby Dragon": 1, "Siege Barracks": 1,
                                           "Rage Spell": 3, "Freeze Spell": 5},
          _edrag(), "Queen, Warden, Minion Prince, Dragon Duke", CP + "15", _EDRAG_NOTE),
    _home(16, "Electro Dragon + Balloon", {"Electro Dragon": 8, "Balloon": 9, "Baby Dragon": 2, "Super Wall Breaker": 1,
                                           "Headhunter": 1, "Archer": 1, "Stone Slammer": 1, "Rage Spell": 3,
                                           "Freeze Spell": 5},
          _edrag(), "King, Queen, Warden, Royal Champion", CP + "16", _EDRAG_NOTE),
    _home(17, "Clone mass Dragons", {"Dragon": 15, "Balloon": 8, "Siege Barracks": 1, "Rage Spell": 1,
                                     "Clone Spell": 2, "Skeleton Spell": 1, "Overgrowth Spell": 1},
          [D("Dragon", "ends", 4), W(3), D("Dragon"), D("Siege Barracks", "middle"), HEROES, D("Balloon"), REST, W(5),
           S("Clone Spell", 2, 0.35), S("Rage Spell", 1, 0.4), W(9), S("Overgrowth Spell", 1, 1.0),
           S("Skeleton Spell", 1, 0.9)],
          "King, Queen, Warden, Minion Prince", CP + "17"),
    _home(18, "Electro Dragon + Totem", dict(_18), _18_STEPS, "Queen, Warden, Minion Prince, Dragon Duke", CP + "18"),
    _home(19, "Electro Dragon + Totem", dict(_18), _18_STEPS, "Queen, Warden, Minion Prince, Dragon Duke",
          CP + "18 (TH19 has the same troop and spell space)",
          "TH19 is new, so there is no proven TH19-only army yet. This is the TH18 one."),
    *[_goblins(th) for th in range(12, 20)],
]


def _builder(bh, key, name, fill, note, source):
    return {"id": f"bh{bh}-{key}", "village": "builder", "level": bh, "name": name, "army": {}, "fill": fill,
            "sides": 4, "ability_after": 5, "ability_every": 8, "note": note, "source": source}


for _bh in range(4, 11):
    _hero = "" if _bh == 4 else "Battle Machine or Battle Copter, then "
    BUILTIN.append(_builder(
        _bh, "babies", "Spread Baby Dragons" if _bh == 4 else "Hero + spread Baby Dragons",
        _hero + "a Baby Dragon in every camp",
        "Baby Dragons hit harder when no other air troop is near, so they are dropped far apart."
        + (" No hero at this level." if _bh == 4 else ""), "Your own pick"))
for _bh in (9, 10):
    BUILTIN.append(_builder(
        _bh, "tank", "Tanks, then Baby Dragons",
        "In this order: hero, Boxer Giants, Power P.E.K.K.A, then Baby Dragons in every other camp",
        "Tanks go in first and soak up damage, the dragons follow.",
        "https://www.allclash.com/attacking-strategies-for-bh9/"))

EDITABLE = {"army", "sides", "ability_after", "ability_every", "steps", "name"}


def limits(level):
    """The most space there is at a Town Hall."""
    return {"troops": TROOP_SPACE[level], "spells": SPELL_SPACE,
            **dict(zip(("cc_troops", "cc_spells", "cc_sieges"), CASTLE[level]))}


def room(level, space=None):
    """The space this account really has. -1 (or anything above the limit) means everything is maxed."""
    return {k: top if (space or {}).get(k, -1) < 0 else min(top, space[k]) for k, top in limits(level).items()}


def fill(space, units, table):
    """Fills space with units, in this order, as many of each as fit."""
    out = {}
    for u in units:
        n = space // table[u][0]
        if n:
            out[u] = n
            space -= n * table[u][0]
    return out


def fit(preset, have, locked=()):
    """Makes an army small enough. The unit that takes the most space loses one until it fits, then small
    gaps are filled. An army that already fits is left alone."""
    p = copy.deepcopy(preset)
    for table, top, extra in ((TROOPS, have["troops"], SWAPS["troop"]), (SPELLS, have["spells"], SWAPS["spell"])):
        mine = {u: n for u, n in p["army"].items() if u in table}
        used = sum(table[u][0] * n for u, n in mine.items())
        if used <= top:
            continue
        while used > top:
            u = max(mine, key=lambda u: table[u][0] * mine[u])
            mine[u] -= 1
            used -= table[u][0]
        own = sorted((u for u, n in mine.items() if n), key=lambda u: -table[u][0])
        for u, n in fill(top - used, own + [u for u in extra if u not in locked], table).items():
            mine[u] = mine.get(u, 0) + n
        for u in [u for u in p["army"] if u in table]:
            p["army"].pop(u)
        p["army"].update({u: n for u, n in mine.items() if n})
        p["resized"] = True
    p["steps"] = [s for s in p["steps"] if s.get("unit", next(iter(p["army"]), None)) in p["army"]]
    return p


def castle(have):
    """What to ask the clan for: dragons, and spells that help them."""
    return {**fill(have["cc_troops"], ("Dragon", "Baby Dragon", "Balloon"), TROOPS),
            **fill(have["cc_spells"], ("Rage Spell", "Freeze Spell"), SPELLS)}


def all_presets(edits, locked=None, space=None):
    out = []
    for p in BUILTIN:
        q = copy.deepcopy(p)
        q.setdefault("steps", [])
        q["edited"] = bool(edits.get(p["id"]))
        q.update({k: copy.deepcopy(v) for k, v in edits.get(p["id"], {}).items() if k in EDITABLE})
        q = without(q, (locked or {}).get(q["village"], ()))
        q.update(resized=False, room=None, link="", castle={})
        if q["village"] == "home":
            q["room"] = room(q["level"], space)
            q = fit(q, q["room"], (locked or {}).get("home", ()))
            q["castle"] = castle(q["room"])
            q["link"] = army_link(q["army"], q["castle"])
        q["housing"] = housing(q["army"])
        out.append(q)
    return out


def get(edits, preset_id, locked=None, space=None):
    return next((p for p in all_presets(edits, locked, space) if p["id"] == preset_id), None)


# What takes the place of a unit you do not have, best first.
SWAPS = {"troop": ("Dragon", "Electro Dragon", "Balloon", "Baby Dragon", "Minion", "Archer"),
         "spell": ("Rage Spell", "Freeze Spell", "Lightning Spell"), "siege": ()}


def without(preset, locked):
    """The same preset with locked units swapped out and the freed space filled again."""
    p, locked = copy.deepcopy(preset), set(locked)
    p["swapped"] = []
    for u in [u for u in p["army"] if u in locked]:
        kind, n = kind_of(u), p["army"].pop(u)
        table = {"troop": TROOPS, "spell": SPELLS, "siege": SIEGES}[kind]
        left, got = table[u][0] * n, []
        for new in SWAPS[kind]:
            if new in locked or new == u:
                continue
            k = left // table[new][0]
            if k:
                p["army"][new] = p["army"].get(new, 0) + k
                left -= k * table[new][0]
                got.append(new)
        p["swapped"].append([u, got])
        for s in p["steps"]:                             # the substitute goes in at the same moment
            if s.get("unit") == u and got:
                s["unit"] = got[0]
    p["steps"] = [s for s in p["steps"] if s.get("unit", next(iter(p["army"]), None)) in p["army"]]
    return p


def housing(army):
    return {"troops": sum(TROOPS[u][0] * n for u, n in army.items() if u in TROOPS),
            "spells": sum(SPELLS[u][0] * n for u, n in army.items() if u in SPELLS)}


def army_link(army, clan=None):
    """The game's own share link. i and d are the Clan Castle's troops and spells, u and s are yours."""
    code = ""
    for letter, units, tables in (("i", clan or {}, (TROOPS,)), ("d", clan or {}, (SPELLS,)),
                                  ("u", army, (TROOPS, SIEGES)), ("s", army, (SPELLS,))):
        part = [f"{n}x{t[u][1]}" for u, n in units.items() for t in tables if u in t]
        code += letter + "-".join(part) if part else ""
    return f"https://link.clashofclans.com/en?action=CopyArmy&army={code}"


def clean_edit(edit, base):
    """Checks an edit coming from the UI. Raises ValueError with a plain message."""
    out = {}
    if "name" in edit:
        out["name"] = re.sub(r"[<>]", "", str(edit["name"]))[:40].strip() or base["name"]
    if "army" in edit:
        army = {}
        for u, n in dict(edit["army"]).items():
            if u not in TROOPS and u not in SIEGES and u not in SPELLS:
                raise ValueError(f"Unknown unit: {u}")
            if int(n) > 0:
                army[u] = min(int(n), 400)
        used, space = housing(army), TROOP_SPACE.get(base["level"])
        if space and used["troops"] > space:
            raise ValueError(f"Troops use {used['troops']} of {space} space")
        if used["spells"] > SPELL_SPACE:
            raise ValueError(f"Spells use {used['spells']} of {SPELL_SPACE} space")
        out["army"] = army
    for key, lo, hi in (("sides", 1, 4), ("ability_after", 0, 120), ("ability_every", 3, 60)):
        if key in edit:
            out[key] = max(lo, min(hi, int(edit[key])))
    if "steps" in edit:
        steps = []
        for s in list(edit["steps"])[:60]:
            do = s.get("do")
            if do == "wait":
                steps.append(W(max(0.0, min(60.0, float(s["s"])))))
            elif do == "deploy":
                steps.append(D(str(s["unit"]), s.get("how") if s.get("how") in ("line", "ends", "middle") else "line",
                               int(s["count"]) if s.get("count") else None))
            elif do == "spell":
                steps.append(S(str(s["unit"]), max(1, int(s.get("count", 1))), max(0.0, min(1.4, float(s["depth"]))),
                               max(0.0, min(1.0, float(s.get("spread", 0.5))))))
            elif do in ("heroes", "rest"):
                steps.append({"do": do})
        out["steps"] = steps
    return out

"""Built-in armies and how each one is dropped.

`source` says where an army comes from. Armies marked "adapted" were changed so they work without
a human aiming spells at single buildings. Every number can be edited on the Attacks page; edits
are stored in data/presets.json and never touch this file.
"""

import copy
import logging
import re

log = logging.getLogger("coc")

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
# The Town Hall that unlocks each unit, from the building tables on houseofclashers.com (checked December 2026).
# What is not listed is there from the start.
FIRST = {
    "Wall Breaker": 3, "Balloon": 4, "Wizard": 5, "Healer": 6, "Dragon": 7, "P.E.K.K.A": 8, "Baby Dragon": 9, "Miner": 10,
    "Electro Dragon": 11, "Yeti": 12, "Dragon Rider": 13, "Electro Titan": 14, "Root Rider": 15, "Thrower": 16,
    "Minion": 7, "Hog Rider": 7, "Valkyrie": 8, "Golem": 8, "Witch": 9, "Lava Hound": 9, "Bowler": 10, "Ice Golem": 11,
    "Headhunter": 12, "Druid": 14,
    **{u: 11 for u in ("Super Barbarian", "Super Archer", "Super Wall Breaker", "Super Giant", "Sneaky Goblin", "Rocket Balloon",
                       "Inferno Dragon", "Super Witch", "Ice Hound", "Super Bowler", "Super Dragon", "Super Wizard", "Super Minion")},
    "Wall Wrecker": 12, "Battle Blimp": 12, "Stone Slammer": 12, "Siege Barracks": 13, "Log Launcher": 13, "Flame Flinger": 14,
    "Battle Drill": 15,
    "Lightning Spell": 5, "Healing Spell": 6, "Rage Spell": 7, "Freeze Spell": 9, "Jump Spell": 9, "Clone Spell": 10,
    "Invisibility Spell": 11, "Recall Spell": 13, "Revive Spell": 15, "Totem Spell": 16, "Poison Spell": 8,
    "Earthquake Spell": 8, "Haste Spell": 9, "Skeleton Spell": 9, "Bat Spell": 10, "Overgrowth Spell": 12,
}
TROOP_SPACE = {3: 70, 4: 80, 5: 135, 6: 150, 7: 200, 8: 200, 9: 220, 10: 240, 11: 260, 12: 280, 13: 300, 14: 300, 15: 320, 16: 320, 17: 340, 18: 352, 19: 352}
SPELL_SPACE = {th: {3: 0, 4: 0, 5: 2, 6: 4, 7: 6, 8: 7, 9: 9}.get(th, 11) for th in TROOP_SPACE}
DARK_FROM = 7                                            # below this Town Hall there is no dark elixir
# Below Town Hall 12 bases hold much less. About half of what one can lose at most (1337wiki.com, gold storage).
LOOT = {3: 20_000, 4: 50_000, 5: 100_000, 6: 100_000, 7: 180_000, 8: 240_000, 9: 280_000, 10: 300_000, 11: 350_000}
# Clan Castle room for (troops, spells, siege machines) at each Town Hall's best castle.
# From houseofclashers.com/home-village/army-buildings/clan-castle
CASTLE = {3: (10, 0, 0), 4: (15, 0, 0), 5: (15, 0, 0), 6: (20, 0, 0), 7: (20, 0, 0), 8: (25, 1, 0), 9: (30, 1, 0),
          10: (35, 1, 1), 11: (35, 2, 1), 12: (40, 2, 1), 13: (45, 2, 1), 14: (45, 3, 1), 15: (50, 3, 1), 16: (50, 3, 2), 17: (55, 3, 2),
          18: (55, 4, 2), 19: (60, 4, 2)}
CP = "https://clashprogress.com/army/th"


def kind_of(unit):
    return "troop" if unit in TROOPS else "siege" if unit in SIEGES else "spell" if unit in SPELLS else "hero"


def early(level):
    """Units that this Town Hall cannot have yet."""
    return {u for u, th in FIRST.items() if th > level}


def loot_for(level):
    """The minimum loot and the smallest wall budget to start with."""
    n = LOOT.get(level, 1_000_000)
    dark = 10_000 if level >= 12 else 0
    return {"loot": {"gold": [n, 0], "elixir": [n, 0], "dark": [dark, 0]}, "walls": {"min_spend_home": n}}


def D(unit, how="line", count=None):
    return {"do": "deploy", "unit": unit, "how": how, **({"count": count} if count else {})}


def W(seconds):
    return {"do": "wait", "s": seconds}


AIMS = ("air_defense", "big_defense")


def S(unit, count, depth, spread=0.5, aim=None):
    """depth 0 = where the troops go in, 1 = middle of the base. spread = how wide apart. aim = a defence
    taught on the Teach page: if it is on the screen, the spell lands there instead."""
    return {"do": "spell", "unit": unit, "count": count, "depth": depth, "spread": spread, **({"aim": aim} if aim else {})}


HEROES, REST = {"do": "heroes"}, {"do": "rest"}


def _edrag(boost="Rage Spell", hold="Freeze Spell", first=()):
    """E-Drags on the ends to clear the sides, the rest in the middle, spells as they move in."""
    return [D("Electro Dragon", "ends", 2), W(3), *first, D("Electro Dragon"), D("Siege Barracks", "middle"),
            D("Stone Slammer", "middle"), HEROES, D("Balloon"), D("Baby Dragon", "ends"), REST, W(5),
            S(boost, 2, 0.35), S("Poison Spell", 9, 0.5), W(9), S(boost, 1, 0.7), S(hold, 2, 0.9), W(5), S(hold, 2, 1.0), W(5), S(hold, 9, 1.1)]


GOB_STEPS = [D("Super Wall Breaker"), W(2), D("Sneaky Goblin"), W(4), S("Jump Spell", 2, 0.6), REST, HEROES,
             W(4), S("Rage Spell", 3, 0.7), W(4), S("Freeze Spell", 9, 0.9)]


def _goblins(th):
    space = TROOP_SPACE[th]
    breakers = 3 if (space - 24) % 3 == 0 else 2 if (space - 16) % 3 == 0 else 4
    return {"id": f"th{th}-goblins", "village": "home", "level": th, "name": "Sneaky Goblin rush", "sides": 1,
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
    """Dragons clear both ends first, the main group follows along the whole side, Clones land on it as it
    reaches the first buildings and Rage carries the copies into the core."""
    return [D("Dragon", "ends", 4), D("Baby Dragon", "ends"), W(4), D("Dragon"), D("Battle Blimp", "middle"),
            D("Siege Barracks", "middle"), D("Stone Slammer", "middle"), HEROES, *extra, D("Balloon", "middle"), REST,
            W(6), S("Clone Spell", 2, 0.30, 0.8), W(2), S("Rage Spell", 1, 0.42, 0.1), W(6),
            S("Clone Spell", 1, 0.62, 0.1)]


def _farm_dragons():
    """Lightning first, dragons along the whole side, Rage as they reach the first buildings, Freeze further in."""
    return [S("Lightning Spell", 3, 0.45, 0.1, "air_defense"), W(1), D("Dragon", "ends", 4), D("Baby Dragon", "ends"),
            W(4), D("Dragon"), D("Siege Barracks", "middle"), HEROES, REST, W(6), S("Rage Spell", 1, 0.3), W(4),
            S("Rage Spell", 1, 0.5), W(6), S("Rage Spell", 1, 0.75), S("Freeze Spell", 1, 0.95, 0.5, "big_defense"),
            W(5), S("Freeze Spell", 1, 1.0, 0.5, "big_defense")]


def _hydra():
    """Ice Hound in front to take the hits, Dragons on the ends, Dragon Riders behind the middle."""
    return [D("Dragon", "ends", 4), W(3), D("Ice Hound", "middle"), W(1), D("Dragon"), D("Dragon Rider"), HEROES,
            D("Baby Dragon", "ends"), D("Archer", "ends"), REST, W(5), S("Rage Spell", 1, 0.38, 0.1),
            S("Totem Spell", 2, 0.5), W(6), S("Totem Spell", 3, 0.8), S("Freeze Spell", 1, 0.95), W(5),
            S("Overgrowth Spell", 1, 1.15), S("Freeze Spell", 1, 1.0), W(5), S("Revive Spell", 1, 0.8)]


def _march(*spells):
    """Giants take the hits, Wall Breakers open the first wall, everything else follows behind them."""
    return [D("Giant"), W(2), D("Wall Breaker", "middle"), W(1), HEROES, D("Healer", "middle"), D("Balloon"), D("Barbarian"),
            D("Goblin"), D("Wizard"), D("Archer"), REST, W(5), *spells]


def _hogs():
    return [D("Golem", "middle"), W(2), D("Wall Breaker", "middle"), HEROES, D("Hog Rider"), W(2), D("Wizard"), D("Archer"), REST,
            W(4), S("Rage Spell", 1, 0.3), S("Healing Spell", 1, 0.45), W(5), S("Healing Spell", 1, 0.7), W(5),
            S("Healing Spell", 9, 0.95), S("Poison Spell", 9, 0.6)]


def _witches():
    return [D("Golem"), D("Giant"), W(3), D("Wall Breaker", "middle"), D("Witch"), HEROES, REST, W(5), S("Jump Spell", 1, 0.4),
            W(4), S("Rage Spell", 1, 0.4), S("Healing Spell", 1, 0.45), W(7), S("Jump Spell", 1, 0.8), S("Rage Spell", 9, 0.75),
            S("Healing Spell", 9, 0.75), W(4), S("Freeze Spell", 9, 1.0), S("Poison Spell", 9, 0.6)]


def _dragons():
    """Dragons on both ends clear the sides, the others and the Balloons follow, Rage goes with them."""
    return [D("Dragon", "ends", 2), D("Baby Dragon", "ends"), W(3), D("Dragon"), HEROES, D("Balloon"), REST, W(6),
            S("Rage Spell", 1, 0.35), W(5), S("Rage Spell", 1, 0.6), S("Poison Spell", 9, 0.6), W(6), S("Rage Spell", 9, 0.85),
            S("Freeze Spell", 1, 0.9), W(5), S("Freeze Spell", 9, 1.0)]


def _little_goblins(th, giants, breakers, wizards=0, spells=None):
    """The farming army before Sneaky Goblins: Goblins do double damage to storages and collectors."""
    goblins = TROOP_SPACE[th] - giants * 5 - breakers * 2 - wizards * 4
    army = {"Giant": giants, "Wall Breaker": breakers, "Wizard": wizards, "Goblin": goblins, **(spells or {})}
    return _home(th, "Goblins and Giants", {u: n for u, n in army.items() if n},
                 _march(S("Healing Spell", 1, 0.45), S("Rage Spell", 1, 0.5), S("Jump Spell", 1, 0.6), W(6), S("Rage Spell", 9, 0.8),
                        S("Healing Spell", 9, 0.8), S("Lightning Spell", 9, 0.8)),
                 "Any", "Goblins with Giants for loot: 1337wiki.com town hall guides. Counts: filled to your camp size.",
                 "Takes the loot, not the stars.", key="goblins")


WIKI = "Troop choice: 1337wiki.com town hall guides. Counts: filled to your camp size."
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
    _home(3, "Giants and Archers", {"Giant": 6, "Wall Breaker": 4, "Archer": 20, "Barbarian": 12}, _march(), "None yet", WIKI, key="main"),
    _home(4, "Giants and Balloons", {"Giant": 8, "Balloon": 6, "Archer": 10}, _march(), "King", WIKI, key="main"),
    _home(5, "Giants and Wizards", {"Giant": 12, "Wizard": 12, "Wall Breaker": 5, "Archer": 17, "Lightning Spell": 2},
          _march(S("Lightning Spell", 2, 0.6, 0.1)), "King", WIKI, key="main"),
    _home(6, "Giants and Wizards with Healing", {"Giant": 14, "Healer": 2, "Wizard": 10, "Wall Breaker": 6, "Healing Spell": 2},
          _march(S("Healing Spell", 1, 0.45), W(7), S("Healing Spell", 1, 0.8)), "King", WIKI, key="main"),
    _home(7, "Dragons and Balloons", {"Dragon": 9, "Balloon": 4, "Rage Spell": 3}, _dragons(), "King", CP + "7", key="main"),
    _home(8, "Dragons with Rage", {"Dragon": 10, "Rage Spell": 3, "Poison Spell": 1}, _dragons(), "King or Queen", CP + "8 (adapted)",
          "The guide uses 7 Lightning on Air Defenses. That needs aiming, so it is swapped for Rage.", key="main"),
    _home(9, "Dragons and Balloons", {"Dragon": 9, "Balloon": 6, "Baby Dragon": 1, "Rage Spell": 3, "Freeze Spell": 3}, _dragons(),
          "Queen, Minion Prince", CP + "9 (adapted)",
          "The guide uses Lightning and Earthquake on Air Defenses. That needs aiming, so they are swapped for Rage and Freeze.", key="main"),
    _home(10, "Dragons and Balloons", {"Dragon": 10, "Balloon": 4, "Baby Dragon": 2, "Rage Spell": 4, "Freeze Spell": 3}, _dragons(),
          "Queen, Minion Prince", CP + "10 (adapted)",
          "The guide uses Lightning and Earthquake on Air Defenses. That needs aiming, so they are swapped for Rage and Freeze.", key="main"),
    _home(11, "Clone Dragons", {"Dragon": 11, "Balloon": 4, "Baby Dragon": 2, "Rage Spell": 1, "Clone Spell": 3},
          _clone_dragons(), "Queen, Minion Prince, Warden", CP + "11", "Clone and Rage are timed to land on the dragons.", key="main"),
    _home(7, "Hog Riders", {"Hog Rider": 32, "Wizard": 8, "Wall Breaker": 3, "Archer": 2, "Healing Spell": 3}, _hogs(), "King", CP + "7"),
    _home(8, "Hog Riders and Golem", {"Golem": 1, "Hog Rider": 26, "Wizard": 6, "Wall Breaker": 5, "Archer": 6, "Healing Spell": 2,
                                      "Rage Spell": 1, "Poison Spell": 1}, _hogs(), "King or Queen", CP + "8"),
    _home(9, "Witches and Golem", {"Golem": 1, "Giant": 2, "Witch": 15, "Healing Spell": 1, "Rage Spell": 1, "Jump Spell": 2,
                                   "Freeze Spell": 1}, _witches(), "King, Queen", CP + "9"),
    _home(10, "Witches and Golems", {"Golem": 2, "Wall Breaker": 12, "Witch": 13, "Healing Spell": 2, "Rage Spell": 2, "Jump Spell": 1,
                                     "Freeze Spell": 1}, _witches(), "King, Queen", CP + "10 (adapted)",
          "The guide uses Lightning and Earthquake. That needs aiming, so they are swapped for Healing, Rage and Freeze."),
    _home(11, "Electro Dragon spam", {"Electro Dragon": 7, "Balloon": 8, "Baby Dragon": 1, "Rage Spell": 3, "Freeze Spell": 4,
                                      "Poison Spell": 1}, _edrag(), "King, Queen, Warden", CP + "11"),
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
    _home(16, "Dragons with Rage, Freeze, Lightning", {"Dragon": 15, "Baby Dragon": 2, "Siege Barracks": 1,
                                                       "Rage Spell": 3, "Freeze Spell": 2, "Lightning Spell": 3},
          _farm_dragons(), "Any", "Your own army, filled to the TH16 camps",
          "Teach the macro an Air Defense and an Inferno Tower on the Teach page and Lightning and Freeze aim at those. "
          "Without that they land on fixed spots.", key="dragons"),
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
    _little_goblins(3, 4, 3), _little_goblins(4, 5, 4), _little_goblins(5, 8, 5, 5, {"Lightning Spell": 2}),
    _little_goblins(6, 10, 5, 5, {"Healing Spell": 2}), _little_goblins(7, 12, 6, 8, {"Rage Spell": 2, "Healing Spell": 1}),
    _little_goblins(8, 12, 6, 8, {"Rage Spell": 2, "Healing Spell": 1, "Lightning Spell": 1}),
    _little_goblins(9, 12, 6, 8, {"Rage Spell": 2, "Healing Spell": 1, "Jump Spell": 1, "Lightning Spell": 1}),
    _little_goblins(10, 14, 6, 10, {"Rage Spell": 3, "Healing Spell": 1, "Jump Spell": 1, "Lightning Spell": 1}),
    *[_goblins(th) for th in range(11, 20)],
]


def _builder(bh, key, name, fill, note, source):
    return {"id": f"bh{bh}-{key}", "village": "builder", "level": bh, "name": name, "army": {}, "fill": fill,
            "sides": 4, "ability_after": 5, "ability_every": 8, "note": note, "source": source}


for _bh in range(4, 11):
    _hero = "" if _bh == 4 else "Battle Machine or Battle Copter, then "
    BUILTIN.append(_builder(
        _bh, "babies", "Spread Baby Dragons" if _bh == 4 else "Hero + spread Baby Dragons",
        _hero + "a Baby Dragon in every camp",
        "Dropped evenly around the whole base: 4 make a square, 5 a pentagon, and so on up to 8. Baby Dragons hit "
        "harder when no other air troop is near."
        + (" No hero at this level." if _bh == 4 else ""), "Your own pick"))

EDITABLE = {"army", "sides", "ability_after", "ability_every", "steps", "name"}


def limits(level):
    """The most space there is at a Town Hall."""
    return {"troops": TROOP_SPACE[level], "spells": SPELL_SPACE[level],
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


def fit(preset, have, locked=()):                         # locked: also what this Town Hall cannot have
    """Makes an army small enough. The unit that takes the most space loses one until it fits, then small
    gaps are filled. An army that already fits is left alone."""
    p = copy.deepcopy(preset)
    small = SMALL["ground"] if p.get("built") and kind_of_army(p["army"]) == "ground" else SWAPS["troop"]
    for table, top, extra in ((TROOPS, have["troops"], small), (SPELLS, have["spells"], SWAPS["spell"])):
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


# Armies made from what is ticked: one from the air and one on the ground.
# (id, name, main troop, first Town Hall, its share of the camps, the rest). The first one that is unlocked wins.
AIR = [("dragon", "Dragons", "Dragon", 7, 0.9, ("Balloon", "Baby Dragon")),
       ("edrag", "Electro Dragons", "Electro Dragon", 11, 0.85, ("Balloon", "Baby Dragon")),
       ("rider", "Dragon Riders", "Dragon Rider", 13, 0.6, ("Dragon", "Balloon")),
       ("lava", "Lava Hounds and Balloons", "Lava Hound", 9, 0.3, ("Balloon", "Minion")),
       ("baby", "Baby Dragons", "Baby Dragon", 9, 0.9, ("Balloon", "Minion")),
       ("loon", "Balloons", "Balloon", 4, 0.95, ("Minion",))]
# Main troops and tanks of the easy ground armies on clashprogress.com (TH12 Zap Witches, TH16 Root Rider Spam).
GROUND = [("root", "Root Riders and Valkyries", "Root Rider", 15, 0.7, ("Valkyrie",)),
          ("witch", "Witches and Golems", "Witch", 9, 0.6, ("Golem", "Ice Golem", "Giant")),
          ("valk", "Valkyries and Golems", "Valkyrie", 8, 0.6, ("Golem", "Wizard")),
          ("bowler", "Bowlers and Golems", "Bowler", 10, 0.6, ("Golem", "Giant")),
          ("pekka", "P.E.K.K.As and Wizards", "P.E.K.K.A", 8, 0.65, ("Wizard",)),
          ("hog", "Hog Riders", "Hog Rider", 7, 0.9, ("Giant", "Wizard")),
          ("giant", "Giants and Wizards", "Giant", 3, 0.5, ("Wizard",))]
SMALL = {"air": ("Minion", "Archer", "Barbarian"), "ground": ("Archer", "Barbarian", "Goblin")}
SIEGE_ORDER = {"air": (("Battle Blimp", 12), ("Siege Barracks", 13), ("Stone Slammer", 12), ("Wall Wrecker", 12)),
               "ground": (("Wall Wrecker", 12), ("Siege Barracks", 13), ("Log Launcher", 13))}
BUILT_SPELLS = {"clone": {"Clone Spell": 3, "Rage Spell": 1}, "air": {"Rage Spell": 3, "Freeze Spell": 5},
                "ground": {"Jump Spell": 1, "Rage Spell": 2, "Healing Spell": 2, "Freeze Spell": 1}}
FLIES = {"Balloon", "Dragon", "Minion", "Baby Dragon", "Lava Hound", "Electro Dragon", "Inferno Dragon", "Dragon Rider",
         "Ice Hound", "Super Dragon", "Rocket Balloon", "Super Minion"}


# Who goes in first when an army has no step for a troop: tanks take the hits, the fragile ones stay behind them.
TANKS = ("Golem", "Ice Golem", "Lava Hound", "Ice Hound", "Electro Titan", "Super Giant", "Giant", "P.E.K.K.A",
         "Root Rider", "Yeti")
BEHIND = ("Witch", "Super Witch", "Wizard", "Super Wizard", "Bowler", "Super Bowler", "Healer", "Druid", "Thrower",
          "Archer", "Super Archer", "Headhunter")


def role(unit):
    """0 = tank, 1 = in between or unknown, 2 = behind the others."""
    return 0 if unit in TANKS else 2 if unit in BEHIND else 1


def in_order(steps, army):
    """The same steps, with every tank that has no step of its own put in front of the first other ground troop."""
    own = {s.get("unit") for s in steps}
    first = next((i for i, s in enumerate(steps) if s["do"] in ("heroes", "rest") or s["do"] == "deploy" and
                  s["unit"] in TROOPS and s["unit"] not in FLIES and role(s["unit"])), None)
    if first is None or kind_of_army(army) == "air":
        return steps
    extra = [D(u) for u in TANKS if u in army and u not in own]
    return [*steps[:first], *extra, *([W(2.5)] if extra else []), *steps[first:]]


def plain_steps(army):
    """The weaker attack: tanks, then everything else in one line, then all spells at once."""
    tanks = [D(u) for u in TANKS if u in army]
    return [*tanks, *([W(2.5)] if tanks else []), HEROES, REST, W(5), *(S(u, 20, 0.5, 0.8) for u in army if kind_of(u) == "spell")]


def built_units():
    """Every unit a built army can use, for the list of ticks."""
    return {u for c in AIR + GROUND for u in (c[2], *c[5])} | {u for t in SMALL.values() for u in t} | \
        {s for t in SIEGE_ORDER.values() for s, _ in t} | {u for t in BUILT_SPELLS.values() for u in t} | {"Lightning Spell"}


_AID = (S("Healing Spell", 1, 0.45), S("Rage Spell", 1, 0.5), W(7), S("Healing Spell", 9, 0.8), S("Rage Spell", 9, 0.8),
        S("Jump Spell", 1, 0.6), S("Lightning Spell", 9, 0.8), S("Freeze Spell", 9, 0.95))


def _tanks_first(tanks, core, siege):
    """Tanks take the hits, the main troop follows in a line, spells move in with them."""
    return [*(D(t) for t in tanks), D(siege or "", "middle"), W(3), D(core), HEROES, REST, W(4),
            S("Jump Spell", 1, 0.45), W(3), S("Rage Spell", 1, 0.35), S("Healing Spell", 1, 0.45), W(8),
            S("Rage Spell", 9, 0.7), S("Healing Spell", 9, 0.75), S("Freeze Spell", 2, 0.95), W(5),
            S("Freeze Spell", 9, 1.0), S("Lightning Spell", 11, 1.0)]


def build(level, locked=(), every=False):
    """One air and one ground army for a Town Hall from the unlocked units, dragons first. Always fills the camps."""
    out, locked = [], early(level) | set(locked)
    for kind, cores in (("air", AIR), ("ground", GROUND)):
        for key, name, core, first, share, rest in cores:
            if core in locked or level < first:
                continue
            top = TROOP_SPACE[level]
            n = int(top * share) // TROOPS[core][0]
            army = {core: n}
            extra = [u for u in (*rest, *SMALL[kind]) if u not in locked]
            for u, k in fill(top - n * TROOPS[core][0], extra, TROOPS).items():
                army[u] = army.get(u, 0) + k
            tanks = [u for u in rest if u in ("Golem", "Ice Golem", "Giant") and u in army]
            siege = next((s for s, th in SIEGE_ORDER[kind] if s not in locked and level >= th), None)
            if siege:
                army[siege] = 1
            clone = core == "Dragon" and "Clone Spell" not in locked
            spells, left = {}, SPELL_SPACE[level]
            for u, k in BUILT_SPELLS["clone" if clone else kind].items():
                k = min(k, left // SPELLS[u][0])
                if u not in locked and k:
                    spells[u] = k
                    left -= k * SPELLS[u][0]
            for u, k in fill(left, [u for u in SWAPS["spell"] if u not in locked], SPELLS).items():
                spells[u] = spells.get(u, 0) + k
            steps = _clone_dragons() if clone else _march(*_AID) if core == "Giant" else _tanks_first(tanks, core, siege) if kind == "ground" else \
                [D(core, "ends", 2), W(3), D(core), D(siege or "", "middle"), HEROES, D("Balloon"), REST, W(5),
                 S("Rage Spell", 2, 0.35), W(9), S("Rage Spell", 9, 0.7), S("Freeze Spell", 2, 0.9), W(5),
                 S("Freeze Spell", 9, 1.0), S("Lightning Spell", 11, 1.0)]
            out.append({"id": f"th{level}-built-{key}", "village": "home", "level": level,
                        "name": f"{kind.title()}: {name}", "army": {**army, **spells}, "steps": copy.deepcopy(steps),
                        "heroes": "Any", "sides": 1, "ability_after": 12, "built": True,
                        "source": "Calculated from your ticks and your space",
                        "note": "Calculated, not taken from a guide, so try it a few times before you trust it."})
            if not every:
                break
    return out


def kind_of_army(army):
    """'air' or 'ground', whichever takes more of the camps."""
    space = {True: 0, False: 0}
    for u, n in army.items():
        if u in TROOPS:
            space[u in FLIES] += TROOPS[u][0] * n
    return "air" if space[True] >= space[False] else "ground"


def backup(edits, main, wanted="", locked=None, space=None):
    """The army to try when the main one does badly: the one you picked, else a calculated one of the other kind."""
    same = [p for p in all_presets(edits, locked, space)
            if p["village"] == "home" and p["level"] == main["level"] and p["id"] != main["id"]]
    kind = kind_of_army(main["army"])
    return next((p for p in same if p["id"] == wanted), None) or \
        next((p for p in same if p["built"] and kind_of_army(p["army"]) != kind), None) or \
        next((p for p in same if main["level"] < 7 and not p["built"]), None)     # too few troops for an air army there


def all_presets(edits, locked=None, space=None):
    out = []
    mine = [p for th in TROOP_SPACE for p in build(th, (locked or {}).get("home", ()))]
    for p in BUILTIN + mine:
        q = copy.deepcopy(p)
        q.setdefault("steps", [])
        q.setdefault("built", False)
        q["edited"] = bool(edits.get(p["id"]))
        q.update({k: copy.deepcopy(v) for k, v in edits.get(p["id"], {}).items() if k in EDITABLE})
        mine_not = set((locked or {}).get(q["village"], ())) | (early(q["level"]) if q["village"] == "home" else set())
        q = without(q, mine_not)
        q.update(resized=False, room=None, link="", castle={})
        if q["village"] == "home":
            q["room"] = room(q["level"], space)
            q = fit(q, q["room"], mine_not)
            q["castle"] = castle(q["room"])
            air = kind_of_army(q["army"]) == "air"
            heroes = team(q["level"], q["heroes"], air, mine_not)
            q["team"] = [HERO_NAMES[h] for h in heroes]
            q["link"] = army_link(q["army"], q["castle"], hero_code(q["level"], heroes, air))
        q["housing"] = housing(q["army"])
        out.append(q)
    return out


def original(preset_id):
    """A preset before any edits, also a built one that is not one of the two right now."""
    made = [p for th in TROOP_SPACE for p in build(th, every=True)]
    return copy.deepcopy(next((p for p in BUILTIN + made if p["id"] == preset_id), None))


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


# Short name: (its number in links, Town Hall, two pieces of equipment that everyone gets, pet). Numbers: coc.py's
# game data, and real links on clashprogress.com. Dragon Duke is only known from those links.
HEROES_IN_LINKS = {
    "Queen": (1, 8, "2_3", 3), "Minion Prince": (6, 9, "42_43", 8), "Warden": (2, 11, "4_5", 2), "Royal Champion": (4, 13, "6_7", 0),
    "Dragon Duke": (7, 16, "52_53", 4), "King": (0, 4, "0_1", 1),
}


HERO_NAMES = {"King": "Barbarian King", "Queen": "Archer Queen", "Minion Prince": "Minion Prince", "Warden": "Grand Warden",
              "Royal Champion": "Royal Champion", "Dragon Duke": "Dragon Duke"}


def team(level, wanted, air, locked=()):
    """The heroes of an army: its own ones first, then others until all places are taken."""
    order = ["Queen", "Minion Prince", "Warden", "Royal Champion", "King"] if air else \
        ["King", "Queen", "Warden", "Royal Champion", "Minion Prince"]
    order = [h for h in HEROES_IN_LINKS if h in wanted] + [h for h in order if h not in wanted]
    places = 1 if level < 9 else 2 if level < 11 else 3 if level < 13 else 4
    return [h for h in order if HEROES_IN_LINKS[h][1] <= level and HERO_NAMES[h] not in locked][:places]


def hero_code(level, heroes, air):
    """These heroes as the link has them."""
    out = []
    for h in heroes:
        n, _, gear, pet = HEROES_IN_LINKS[h]
        out.append(f"{n}{'m1' if h == 'Warden' and air else ''}{f'p{pet}' if level >= 15 else ''}{f'e{gear}' if level >= 8 else ''}")
    return "h" + "-".join(out) if out else ""


def army_link(army, clan=None, heroes=""):
    """The game's own share link. h are the heroes, i and d the Clan Castle's troops and spells, u and s are yours."""
    code = heroes
    for letter, units, tables in (("i", clan or {}, (TROOPS,)), ("d", clan or {}, (SPELLS,)),
                                  ("u", army, (TROOPS, SIEGES)), ("s", army, (SPELLS,))):
        part = [f"{n}x{t[u][1]}" for u, n in units.items() for t in tables if u in t]
        code += letter + "-".join(part) if part else ""
    return f"https://link.clashofclans.com/en?action=CopyArmy&army={code}"


def good_edits(edits):
    """The saved edits without the damaged ones, so that one bad line does not break every army."""
    out = {}
    for pid, edit in edits.items():
        base = original(pid)
        try:
            clean_edit(edit, base)
            out[pid] = edit
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            log.warning("The changes to the army %s are damaged, so the built-in one is used", pid)
    return out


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
        top = SPELL_SPACE.get(base["level"], 0)
        if used["spells"] > top:
            raise ValueError(f"Spells use {used['spells']} of {top} space")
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
                               max(0.0, min(1.0, float(s.get("spread", 0.5)))), s.get("aim") if s.get("aim") in AIMS else None))
            elif do in ("heroes", "rest"):
                steps.append({"do": do})
        out["steps"] = steps
    return out

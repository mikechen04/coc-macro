import json
import logging
import math
import os
import shutil
import subprocess
import urllib.error
import urllib.request

import cv2
import numpy as np
import pytest

from cocmacro import account, adb, battle, config, presets, profiles, vision, walls
from cocmacro.bot import Bot, Fatal, Stopped
from cocmacro.manager import Accounts, Manager, Worker
from cocmacro.screens import classify, costs, village
from cocmacro.server import make_server
from cocmacro.shell import clean_hotkeys, parse_hotkey
from cocmacro.vision import Screen, Taught, Text, to_number
from cocmacro.walls import parse_question
from fakegame import Clock, FakeGame

REAL_FOLDERS = list(adb.LD_FOLDERS)
SIZES = [(1600, 900), (1280, 720), (1920, 1080), (2160, 1080), (1594, 900, 1.18)]     # the last one draws bigger buttons, like a real LDPlayer 14


def make(tmp_path, game_args=None, stop=None, **settings):
    clock = Clock()
    game = FakeGame(clock, **(game_args or {}))
    cfg = config.merge(config.merge(config.DEFAULTS, {"simple": False}), settings)
    bot = Bot(game, cfg, lambda w: presets.get({}, cfg["preset"][w]), Taught(str(tmp_path / "t")),
              logging.getLogger("test"), None, clock)
    if game.state != "village":                          # it is measured in the village
        bot.ui = game.sp.ui
    bot.asked = []
    bot.confirm = lambda text, picture: bot.asked.append(text) or True      # "Is this your Battle Blimp?" Yes
    if stop:
        real = game.screenshot

        def shot():
            if stop(game, bot):
                bot.stop_flag = True
            return real()
        game.screenshot = shot
    return game, bot


def load(game, bot):
    """Loads bot.want, like start_search does it."""
    for _ in range(4):
        game.go("army")
        battle.switch_army(bot, bot.shot())
        if not bot.want:
            return


def safe(game):
    assert game.gems_spent == 0 and game.obstacles_removed == 0 and game.quits == 0 and game.ranked_started == 0


# ------------------------------------------------------------------ small pieces
def test_numbers():
    assert to_number("1 234 567") == 1234567
    assert to_number("2O 5l0") == 20510
    assert to_number("Next") is None
    assert parse_question("Walls for 4 500 000 Gold?") == (4_500_000, "gold")
    assert parse_question("Walls For 450000 Builder Gold?") == parse_question("Walls For 450000BuildeRGold?") == (450_000, "gold")
    assert parse_question("Buy for 40 gems?")[1] == "gem"
    assert parse_question("Upgrade Walls") == (None, None)


@pytest.mark.parametrize("match,loot,want", [
    ("all", (2e6, 2e6, 2e4), True), ("all", (2e6, 2e6, 1), False), ("few", (2e6, 2e6, 1), True),
    ("few", (2e6, 1, 1), False), ("one", (2e6, 1, 1), True), ("one", (1, 1, 1), False)])
def test_loot_rules(match, loot, want):
    rules = {**config.DEFAULTS["loot"], "match": match}
    assert battle.loot_ok(dict(zip(battle.LOOT, loot)), rules) is want


def test_loot_limits():
    rules = {**config.DEFAULTS["loot"], "gold": [1_000_000, 1_500_000]}
    good = {"gold": 1_200_000, "elixir": 1_100_000, "dark": 12_000}
    assert battle.loot_ok(good, rules)
    assert not battle.loot_ok({**good, "gold": 2_000_000}, rules)
    almost = {**good, "elixir": 920_000}
    assert not battle.loot_ok(almost, rules, 29)
    assert battle.loot_ok(almost, rules, 30)


def test_presets_fit_the_camps():
    everything = presets.all_presets({})
    for p in everything:
        if p["village"] == "home":
            assert p["housing"] == {"troops": p["room"]["troops"], "spells": presets.SPELL_SPACE[p["level"]]}, p["id"]
            assert not p["resized"] and not p["swapped"], p["id"]
            assert not set(p["army"]) & presets.early(p["level"]), p["id"]       # nothing that this Town Hall cannot have
            used = {s["unit"] for s in p["steps"] if "unit" in s}
            assert {u for u in p["army"] if presets.kind_of(u) != "troop"} <= used, p["id"]      # every spell gets cast
    levels = {(p["village"], p["level"]) for p in everything}
    assert {("home", t) for t in range(3, 20)} | {("builder", b) for b in range(4, 11)} == levels
    assert "u13x8" in presets.get({}, "th12-main")["link"]
    with pytest.raises(ValueError):
        presets.clean_edit({"army": {"Dragon": 50}}, presets.get({}, "th12-main"))


def test_armies_fit_any_space():
    for troops, spells in ((100, 1), (240, 7), (255, 9), (279, 10)):
        for p in presets.all_presets({}, {"home": ["Rage Spell"]}, {"troops": troops, "spells": spells}):
            if p["village"] == "home" and p["level"] >= 12:
                used = p["housing"]
                assert troops - 1 <= used["troops"] <= troops and used["spells"] == spells, p["id"]
                assert "Rage Spell" not in p["army"] and p["resized"]
                assert all(n > 0 for n in p["army"].values())
    p = presets.get({}, "th12-main", None, {"cc_troops": 25, "cc_spells": 0, "troops": 9999})
    assert p["castle"] == {"Dragon": 1, "Balloon": 1} and p["army"]["Dragon"] == 13
    assert "i1x8-1x5u13x8" in p["link"]
    assert "i2x8d1x2u13x8" in presets.get({}, "th12-main")["link"]


@pytest.mark.parametrize("locked", [[], ["Dragon"], ["Clone Spell", "Rage Spell", "Balloon"], ["Witch", "Root Rider", "Golem"],
                                    ["Dragon", "Electro Dragon", "Dragon Rider", "Battle Blimp", "Freeze Spell"]])
def test_built_armies_use_only_what_you_have(locked):
    for space in (None, {"troops": 243, "spells": 8}):
        made = [p for p in presets.all_presets({}, {"home": locked}, space) if p["built"]]
        for th in range(12, 20):
            assert [presets.kind_of_army(p["army"]) for p in made if p["level"] == th] == ["air", "ground"]
        for p in made:
            assert not set(p["army"]) & set(locked) and not p["swapped"], p["id"]
            assert p["housing"] == {"troops": p["room"]["troops"], "spells": p["room"]["spells"]}, p["id"]
            assert not set(p["army"]) & presets.early(p["level"]), p["id"]
            assert any(s["do"] == "spell" for s in p["steps"]) or p["level"] < 5
    assert not [p for p in presets.all_presets({}, {"home": [c[2] for c in presets.AIR + presets.GROUND]}) if p["built"]]


def test_backup_army():
    book = {p["id"]: p for p in presets.all_presets({})}
    assert presets.backup({}, book["th12-main"])["id"] == "th12-built-witch"
    assert presets.backup({}, book["th16-dragons"])["id"] == "th16-built-root"
    assert presets.backup({}, book["th16-built-root"])["id"] == "th16-built-dragon"
    assert presets.backup({}, book["th12-main"], "th12-simple")["id"] == "th12-simple"
    assert presets.backup({}, book["th12-main"], "th16-main")["id"] == "th12-built-witch"


def test_ldplayer_list_and_touch():
    rows = adb.parse_list2("0,LDPlayer,1,2,1,300,400,1600,900,240\n1,Alt, TH16,0,0,0,-1,-1,1280,720,240\n"
                           "99999,,0,0,0,0,0,0,0,0\n")
    assert [(r["index"], r["name"], r["running"]) for r in rows] == [(0, "LDPlayer", True), (1, "Alt, TH16", False)]
    out = "add device 1: /dev/input/event2\n  ABS_MT_POSITION_X : value 0, min 0, max 900, fuzz 0\n" \
          "  ABS_MT_POSITION_Y : value 0, min 0, max 1600, fuzz 0\n"
    assert adb.parse_touch(out) == ("/dev/input/event2", 900, 1600)
    assert adb.pinch_script("/dev/input/event2", 900, 1600).count("sendevent") > 60


def test_ldplayer_14_next_to_9(tmp_path, monkeypatch):
    """The open one wins, then the newest, and a folder from Settings beats both."""
    nine, new = tmp_path / "LDPlayer9", tmp_path / "LDPlayer14"
    for d in (nine, new):
        d.mkdir()
        (d / "ldconsole.exe").write_text("")
        (d / "adb.exe").write_text("")
    monkeypatch.setattr(adb, "LD_FOLDERS", [str(new), str(nine)])
    running = set()
    monkeypatch.setattr(adb, "ld_list", lambda d: [{"running": d in running}])
    assert adb.ld_folder() == str(new)
    running.add(str(nine))
    assert adb.ld_folder() == str(nine) and adb.ld_folder(str(new)) == str(new)
    assert {r"C:\LDPlayer\LDPlayer14", r"E:\LDPlayer\LDPlayer9", r"D:\LDPlayer14"} <= set(REAL_FOLDERS)


@pytest.mark.parametrize("config,running,does", [
    (b'{\r\n    "basicSettings.adbDebug": 0,\r\n    "x": "\xc3\xa9"\r\n}', True, ["quit", "launch"]),
    (b'{"x": 1}', False, ["launch"]), (b'{"basicSettings.adbDebug": 1}', True, []),
    (b'{"basicSettings.adbDebug": 2}', False, ["launch"]), (None, True, [])])
def test_turns_on_hidden_adb(tmp_path, monkeypatch, config, running, does):
    """LDPlayer 14 can have ADB off without showing the setting. Changed only while it is closed."""
    for name in ("ldconsole.exe", "adb.exe"):
        (tmp_path / name).write_text("")
    path = tmp_path / "vms" / "config" / "leidian0.config"
    path.parent.mkdir(parents=True)
    if config:
        path.write_bytes(config)
    state, calls = [running], []

    def run(cmd, timeout=15, text=True):
        if cmd[1] in ("quit", "launch"):
            calls.append(cmd[1])
            state[0] = cmd[1] == "launch"
            if cmd[1] == "quit":
                assert path.read_bytes() == config
        out = f"0,LDPlayer,1,2,{int(state[0])},3,4,1600,900,240" if cmd[1] == "list2" else ""
        return subprocess.CompletedProcess(cmd, 0, out, "")
    monkeypatch.setattr(adb, "_run", run)
    monkeypatch.setattr(adb.time, "sleep", lambda s: None)
    dev = adb.Device("emulator-5554", "", str(tmp_path), 0)
    what, seconds = dev.launch()
    assert calls == does and (seconds == 45) == (not does)
    assert "LDPlayer folder" in dev.report()
    if config and b"2}" not in config:
        after = json.loads(path.read_bytes())
        assert after == {**json.loads(config), "basicSettings.adbDebug": 1}


@pytest.mark.parametrize("cure", ["connect", "ld.exe", "reconnect", "kill-server", None])
def test_connects_when_adb_is_offline(tmp_path, monkeypatch, cure):
    """LDPlayer 14 can be listed as offline."""
    exe = tmp_path / "adb.exe"
    exe.write_text("")
    for name in ("ld.exe", "ldconsole.exe"):
        (tmp_path / name).write_text("")
    state, calls = ["offline"], []

    def run(cmd, timeout=15, text=True):
        calls.append(cmd[1])
        if cmd[1] == cure or cure == "ld.exe" and "adb_enabled" in cmd:
            state[0] = "device"
        out = f"List of devices attached\nemulator-5554\t{state[0]}\n\n" if cmd[1] == "devices" else ""
        return subprocess.CompletedProcess(cmd, 0, out, "")
    monkeypatch.setattr(adb, "_run", run)
    monkeypatch.setattr(adb.time, "sleep", lambda s: None)
    dev = adb.Device("127.0.0.1:5555", str(exe), str(tmp_path), 0)
    for _ in range(8):
        try:
            dev.connect()
            break
        except adb.DeviceError as e:
            assert "USB debugging" in str(e)
    assert (dev.serial == "emulator-5554") == bool(cure) and calls.count("kill-server") == (cure in ("kill-server", None))


def test_settings_reject_nonsense():
    c = config.merge(config.DEFAULTS, {"mode": "both", "collect_hours": -5, "loot": {"gold": "x", "end_percent": 999},
                                       "spend_gems": True})
    assert c["mode"] == "home" and c["collect_hours"] == 1 and c["loot"]["end_percent"] == 50
    assert c["loot"]["gold"] == [1_000_000, 0] and "spend_gems" not in c


# ------------------------------------------------------------------ reading screens
@pytest.mark.parametrize("size", SIZES)
def test_reads_screens_at_any_size(size):
    game = FakeGame(Clock(), size=size)
    ui = Screen(game.draw()).ui_size()
    assert abs(ui - game.sp.ui) < 0.03
    sc = Screen(game.draw(), ui=ui)
    assert classify(sc) == "village" and village(sc) == "home"
    assert village(Screen(game.draw())) == "home", "also before the size is known"
    assert set(sc.bubbles()) == {"gold", "elixir"}
    game.place = "builder"
    assert village(Screen(game.draw())) == "builder" == village(Screen(game.draw(), ui=ui))
    game.place, game.base_i = "home", 1
    game.start_base()
    sc = Screen(game.draw(), ui=ui)
    assert classify(sc) == "scouting"
    assert battle.read_loot(sc) == {"gold": 1_400_000, "elixir": 1_250_000, "dark": 12_000}
    xs = sc.cards()
    assert len(xs) == 9
    cards = battle.name_cards(xs, sc.card_counts(xs), presets.get({}, "th12-main")["army"])
    assert [(c["unit"], c["count"]) for c in cards[:4]] == \
        [("Dragon", 13), ("Balloon", 2), ("Baby Dragon", 1), ("Battle Blimp", 1)]
    assert [(c["unit"], c["count"]) for c in cards[-2:]] == [("Rage Spell", 1), ("Clone Spell", 3)]


@pytest.mark.parametrize("popup,state", [
    ("raided", "dialog"), ("daily", "dialog"), ("offer", "window"), ("news", "window"), ("gems", "gem_offer"),
    ("reload", "reload"), ("device", "other_device"), ("exit", "exit"),
    ("star", "dialog"), ("pack", "chest"), ("tree_q", "dialog")])
def test_names_popups(popup, state):
    game = FakeGame(Clock(), popups=[popup])
    assert classify(Screen(game.draw())) == state


# ------------------------------------------------------------------ whole runs
@pytest.mark.parametrize("size", SIZES)
def test_home_attack(tmp_path, size):
    game, bot = make(tmp_path, {"size": size}, lambda g, b: b.stats["attacks"] >= 1, walls={"home": False})
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert game.base_i == 2, "the poor base should be skipped"
    assert bot.stats["gold"] > 1_200_000
    assert game.collected >= 2
    assert all(c[0] == 0 for c in game.cards if c[1] != "p"), "troops were left behind"
    assert len(game.spells) == 4
    assert game.deployed_bad == 0


def test_survives_every_popup(tmp_path):
    popups = ["raided", "gems", "daily", "offer", "talk", "news", "exit", "reload", "device", "gems"]
    game, bot = make(tmp_path, {"popups": popups}, lambda g, b: b.stats["attacks"] >= 1, walls={"home": False})
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert not game.popups and bot.stats["attacks"] == 1 and bot.stats["gem_offers_closed"] >= 2


def test_popup_between_attacks_and_chests(tmp_path):
    game, bot = make(tmp_path, {}, lambda g, b: b.stats["attacks"] >= 2, walls={"home": False})
    done = game.finish

    def finish():
        done()
        game.popups.append("gems" if game.attacks == 1 else "offer")
    game.finish = finish
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert bot.stats["attacks"] == 2


def test_walls_lowest_first_and_reserve(tmp_path):
    game, bot = make(tmp_path, {"gold": 7_000_000, "elixir": 3_100_000}, lambda g, b: b.stats["attacks"] >= 1,
                     walls={"keep_gold": 1_000_000})
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert game.walls_done == bot.stats["walls"] == 6
    assert game.walls[0][1] == 34 and game.walls[1][1] == 80


def test_no_free_builder_keeps_farming(tmp_path):
    game, bot = make(tmp_path, {"gold": 9_000_000, "builders": 0}, lambda g, b: b.stats["attacks"] >= 1)
    with pytest.raises(Stopped):
        bot.run()
    assert game.walls_done == 0 and bot.stats["attacks"] == 1


def test_stops_when_full(tmp_path):
    """Without readable bars: loot came in but the numbers did not grow, twice in a row."""
    full = {"gold": 5_000_000, "elixir": 5_000_000, "dark": 5_000_000, "cap": 5_000_000}
    game, bot = make(tmp_path, full, walls={"home": False})
    bot.run()
    safe(game)
    assert "full" in bot.action and bot.stats["attacks"] == 2


@pytest.mark.parametrize("mode", ["home", "builder"])
def test_can_go_on_attacking_with_full_storages(tmp_path, mode):
    full = {"gold": 5_000_000, "elixir": 5_000_000, "dark": 200_000, "cap": 5_000_000, "bars": True, "place": mode}
    game, bot = make(tmp_path, full, lambda g, b: b.stats["attacks"] >= 3, walls={mode: False}, mode=mode, attack_full=True)
    game.cap_dark = 200_000
    with pytest.raises(Stopped):
        bot.run()
    assert bot.stats["attacks"] == 3
    safe(game)


@pytest.mark.parametrize("dark,attacks", [(200_000, 0), (180_000, 2)])
def test_waits_for_dark_elixir(tmp_path, dark, attacks):
    game, bot = make(tmp_path, {"gold": 5_000_000, "elixir": 5_000_000, "dark": dark, "cap": 5_000_000, "bars": True,
                                "bases": [{"gold": 1_400_000, "elixir": 1_250_000, "dark": 12_000}]},
                     walls={"home": False})
    game.cap_dark = 200_000
    bot.run()
    assert "full" in bot.action and bot.stats["attacks"] == attacks


@pytest.mark.parametrize("size", SIZES)
def test_reads_storage_bars(size):
    for gold, want in ((8_000_000, 0.4), (19_000_000, 0.95), (20_000_000, 1.0)):
        sc = Screen(FakeGame(Clock(), size=size, gold=gold, bars=True).draw(), ui=(*size, 1)[2])
        assert abs(sc.storage_share(0) - want) < 0.03
    assert Screen(FakeGame(Clock(), size=size).draw()).storage_share(0) is None


@pytest.mark.parametrize("kind,asked", [("free", 1), ("gems", 0)])
def test_clan_request_never_costs_gems(tmp_path, kind, asked):
    game, bot = make(tmp_path, {"request": kind}, lambda g, b: b.stats["attacks"] >= 2, walls={"home": False},
                     request_troops=True)
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert game.requests == asked


def test_stops_after_bad_attacks(tmp_path):
    """More than 2 in a row, so the third one stops it."""
    game, bot = make(tmp_path, walls={"home": False}, safety={"max_bad": 2}, loot={"stall_seconds": 5})
    real, game.first = game.tick, {}

    def little_loot():
        real()
        if game.state == "battle":
            game.loot = {k: int(v * 0.85) for k, v in game.first.items()}
    game.tick = little_loot
    with pytest.raises(Fatal, match="3 attacks in a row took less than 20%"):
        bot.run()
    assert bot.stats["attacks"] == 3


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("saved", [True, False])
def test_loads_the_backup_army(tmp_path, size, saved):
    """Only the army screen: opens the list, picks the name, confirms."""
    game, bot = make(tmp_path, {"size": size})
    bot.ui = game.sp.ui
    if saved:
        game.saved["Sakura 2"] = [(14, "t")]
    game.go("army")
    bot.want = "backup"
    if not saved:
        with pytest.raises(Fatal, match='"Sakura 2" could not be loaded'):
            load(game, bot)
        return
    load(game, bot)
    assert game.loaded == "Sakura 2" and bot.on_backup
    bot.want, game.army = "main", [(30, "t"), (2, "p")]
    load(game, bot)
    assert game.loaded == "Sakura 1" and not bot.on_backup
    safe(game)


def test_bad_attacks_switch_then_stop(tmp_path):
    game, bot = make(tmp_path, walls={"home": False}, safety={"max_bad": 1}, loot={"stall_seconds": 5})
    second = presets.get({}, "th12-built-witch")
    game.saved["Sakura 2"] = [(n, "t") for u, n in second["army"].items() if u in presets.TROOPS] + [(None, "s"), (None, "h")] + \
        [(n, "p") for u, n in second["army"].items() if u in presets.SPELLS]
    game.saved_siege = {"Sakura 1": "Battle Blimp", "Sakura 2": "Wall Wrecker"}
    bot.backup_of = lambda: second
    said = []
    bot.alert = said.append
    real, game.first = game.tick, {}

    def little_loot():
        real()
        if game.state == "battle":
            game.loot = {k: int(v * 0.85) for k, v in game.first.items()}
    game.tick = little_loot
    with pytest.raises(Fatal, match="with the backup army too"):
        bot.run()
    assert bot.stats["attacks"] == 4 and game.loaded == "Sakura 2" and len(said) == 1
    safe(game)


@pytest.mark.parametrize("size", SIZES)
def test_says_when_the_army_is_not_full(tmp_path, size):
    game, bot = make(tmp_path, {"size": size})
    bot.ui = game.sp.ui
    said = []
    bot.alert = said.append
    game.go("army")
    battle.check_full(bot, bot.shot())
    assert not said
    game.camp = ("240/280", "9/11")
    battle.check_full(bot, bot.shot())
    battle.check_full(bot, bot.shot())
    assert len(said) == 1 and "troops 240 of 280, spells 9 of 11" in said[0]


@pytest.mark.parametrize("wakes", [True, False])
def test_start_opens_ldplayer(tmp_path, wakes):
    game, bot = make(tmp_path)
    opened = []

    def connect():
        if not (opened and wakes and bot.clock.time() > opened[0] + 20):
            raise adb.DeviceError("not connected")
    game.connect, game.booted = connect, lambda: True
    game.launch = lambda restart: opened.append(bot.clock.time()) or ("Opening LDPlayer", 150)
    game.report = lambda: "report"
    if wakes:
        bot.open_emulator()
    else:
        with pytest.raises(Fatal, match="Could not connect to LDPlayer. not connected"):
            bot.open_emulator()
    assert len(opened) == 1


def test_restarts_ldplayer_that_does_not_answer(tmp_path):
    """Open, ADB on, but silent (the setting was changed without a restart): one restart, then a clear stop."""
    for works in (True, False):
        game, bot = make(tmp_path)
        calls = []

        def connect():
            if not (works and True in calls):
                raise adb.DeviceError("silent")
        game.connect, game.report = connect, lambda: "report"
        game.launch = lambda restart: calls.append(restart) or (("Restarting", 180) if restart else ("Connecting", 45))
        if works:
            bot.open_emulator()
        else:
            with pytest.raises(Fatal, match="silent"):
                bot.open_emulator()
        assert calls == [False, True] and bot.clock.time() - 1000 < 260


def test_connection_lost_at_the_start(tmp_path):
    game, bot = make(tmp_path, None, lambda g, b: b.stats["attacks"] >= 1, walls={"home": False})
    real, lost = game.game_in_front, [1]

    def front():
        if lost:
            raise adb.DeviceError(f"lost {lost.pop()}")
        return real()
    game.game_in_front = front
    with pytest.raises(Stopped):
        bot.run()
    assert bot.stats["attacks"] == 1


def test_android_errors_are_not_a_lost_connection(tmp_path, monkeypatch):
    exe = tmp_path / "adb.exe"
    exe.write_text("")
    answers, sent = {"monkey": (127, "", "/system/bin/sh: monkey: inaccessible or not found"), "pm": (0, "package:/x.apk", ""),
                     "cmd": (0, "priority=0\ncom.supercell.clashofclans/com.x.Game", "")}, []

    def run(cmd, timeout=15, text=True):
        sent.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, *answers.get(cmd[-1].split()[0], (0, "", "")))
    monkeypatch.setattr(adb, "_run", run)
    dev = adb.Device("emulator-5554", str(exe))
    dev.start_game()
    assert sent[-1] == "am start -n com.supercell.clashofclans/com.x.Game"
    answers["pm"] = (1, "", "")
    with pytest.raises(adb.DeviceError, match="not installed"):
        dev.start_game()
    for text in ("error: device 'emulator-5554' not found", "adb.exe: device offline", "adb: no devices/emulators found"):
        answers["wm"] = (1, "", text)
        with pytest.raises(adb.DeviceError, match="was lost"):
            dev.size()


def test_fuller_storage_pays_for_walls(tmp_path):
    """Elixir is the bigger number here, but the gold storage is the fuller one."""
    game, bot = make(tmp_path, {"gold": 1_900_000, "elixir": 3_000_000}, walls={"start_at": 20})
    share = {0: 0.95, 1: 0.5}
    real = bot.shot

    def shot():
        sc = real()
        sc.storage_share = share.get
        return sc
    bot.shot = shot
    paid = []
    walls_batch = walls.one_batch
    walls.one_batch = lambda *a: paid.append(walls_batch(*a)) or (0, 0, None, 0)
    try:
        walls.upgrade(bot, "home", {"gold": 1_900_000, "elixir": 3_000_000})
    finally:
        walls.one_batch = walls_batch
    assert paid[0][2] == "gold" and paid[0][0] == 1


@pytest.mark.parametrize("size", SIZES)
def test_hero_abilities_when_low(tmp_path, monkeypatch, size):
    """Only the battle, with the text reading replaced, so it is quick."""
    game, bot = make(tmp_path, {"size": size}, loot={"leave_early": False})
    bot.ui = game.sp.ui
    game.start_base()
    monkeypatch.setattr(battle, "classify", lambda sc: "battle" if game.state in ("scout", "battle") else game.state)
    monkeypatch.setattr(battle, "read_loot", lambda sc: dict(game.loot))
    monkeypatch.setattr(Screen, "find", lambda *a, **k: None)
    preset, start = presets.get({}, "th12-main"), bot.clock.time()
    game.siege, game.level = "Battle Blimp", 0
    battle.drop_army(bot, preset)
    battle.watch(bot, dict(game.first), start, preset)
    assert len(game.ability_health) == bot.stats["heroes"] == 3
    assert all(0.1 < h <= 0.4 for h in game.ability_health), game.ability_health


def test_hero_timer_without_health_bars(tmp_path):
    game, bot = make(tmp_path, {}, lambda g, b: b.stats["attacks"] >= 1, walls={"home": False})
    game.health_bars = False
    with pytest.raises(Stopped):
        bot.run()
    assert game.abilities >= 2 and "hero-bar" in bot.notes


def test_locked_units_are_swapped():
    p = presets.get({}, "th12-main", {"home": ["Clone Spell", "Battle Blimp"]})
    assert "Clone Spell" not in p["army"] and "Battle Blimp" not in p["army"]
    assert p["housing"] == {"troops": p["room"]["troops"], "spells": presets.SPELL_SPACE[12]}
    assert not any(s.get("unit") in ("Clone Spell", "Battle Blimp") for s in p["steps"])


def test_heroes_upgrading(tmp_path):
    army = [(13, "t"), (2, "t"), (1, "t"), (None, "s"), (1, "p"), (3, "p")]
    game, bot = make(tmp_path, {"army": army}, lambda g, b: b.stats["attacks"] >= 1, walls={"home": False})
    with pytest.raises(Stopped):
        bot.run()
    assert all(c[0] == 0 for c in game.cards if c[1] != "p")


@pytest.mark.parametrize("size", SIZES[:2])
def test_builder_base_full_attack(tmp_path, size):
    game, bot = make(tmp_path, {"size": size}, lambda g, b: b.stats["attacks"] >= 1, mode="builder",
                     walls={"builder": False})
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert game.place == "builder" and game.stage == 2 and game.deployed_bad == 0
    assert len(game.deployed) == 12, "7 cards in stage 1, then the hero, 2 survivors and 2 reinforcements"
    first = game.deployed[:7]
    gaps = [((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5 for i, a in enumerate(first) for b in first[:i]]
    assert min(gaps) > 100 * size[1] / 1080
    assert game.used_kinds == {"h"}, "only the hero's ability"


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("army,locked", [([(0, 1), (1, 0), (2, 1), (3, 1)], False), ([(1, 1)] * 6, False),
                                         ([(0, 1), (1, 0)], True), ([(0, 1)] + [(3, 1)] * 6, False)])
def test_builder_army_swap(tmp_path, size, army, locked):
    """Baby Dragons in every camp, and the hero that was picked stays."""
    game, bot = make(tmp_path, {"size": size, "place": "builder"})
    bot.ui = game.sp.ui
    game.bb_army, game.bb_locked, said = list(army), locked, []
    bot.alert = said.append
    game.go("builder_menu")
    bot.shot()
    battle.fill_builder_army(bot)
    assert game.state == "builder_menu" and not said
    hero = [army[0]] if army[0][0] == 0 else [(0, 0)]
    assert game.bb_army == (army if locked else hero + [(3, 1)] * 6)


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("menu", ["normal", "swapped", "ranked_only"])
def test_never_starts_ranked(tmp_path, size, menu):
    game, bot = make(tmp_path, {"size": size})
    bot.ui = game.sp.ui
    game.menu = menu
    if menu != "normal":                                 # any doubt means no battle at all
        with pytest.raises(Fatal, match="Ranked is never started"):
            battle.start_search(bot)
        assert game.state == "attack_menu"
    else:
        assert battle.start_search(bot) and game.state == "scout"
    safe(game)


def test_leaves_your_own_battles_alone(tmp_path):
    """A battle (it could be Ranked) or an army screen that was already open is not touched."""
    game, bot = make(tmp_path)
    game.start_base()
    game.go("battle")
    assert bot.go_village() == "home" and game.clock.time() - 1000 > 150, "it waited for the end"
    assert not game.deployed
    game.go("army")
    clicks, go = [], game.go
    game.go = lambda s: (clicks.append(s), go(s))
    assert battle.start_search(bot)
    assert clicks[:3] == ["village", "attack_menu", "army"]


def test_stops_by_itself(tmp_path):
    for hours, setting in ((0.5, 30), (8, 9999)):
        game, bot = make(tmp_path, mode="home", attack={"home": False}, walls={"home": True, "builder": False})
        bot.cfg["stop_after"] = setting
        bot.run()
        assert "auto-stop" in bot.action
        assert hours * 3600 - 400 <= game.clock.time() - 1000 <= hours * 3600 + 60


def test_waits_ten_minutes_for_maintenance(tmp_path):
    game, bot = make(tmp_path)
    before = game.clock.time()
    bot.handle("maintenance", bot.shot())
    assert 600 <= game.clock.time() - before < 640 and game.starts == 1


def test_drops_top_right_and_aims_spells(tmp_path):
    game, bot = make(tmp_path, {"army": [(15, "t"), (2, "t"), (None, "s"), (None, "h"), (3, "p"), (2, "p"), (3, "p")]},
                     preset={"home": "th16-dragons"})
    game.start_base()
    spot = (800, 400)
    bot.taught.find = lambda name, sc: spot if name == "air_defense" else None
    game.siege, game.level = "Siege Barracks", 0
    battle.drop_army(bot, presets.get({}, "th16-dragons"))
    assert game.deployed_bad == 0 and all(x > 800 and y < 460 for x, y in game.deployed)
    xs = [x for x, _ in game.deployed]
    assert max(xs) - min(xs) > 400, "spread along the whole side"
    assert len(game.spells) == 8 and all(abs(x - 800) < 6 and abs(y - 400) < 6 for x, y in game.spells[:3])


@pytest.mark.parametrize("size", SIZES)
def test_builder_shapes(tmp_path, size):
    """4 camps make a square, 4 camps and a hero a pentagon, and so on up to 8."""
    for camps in ("tttt", "htttt", "httttt", "htttttt", "httttttt"):
        game, bot = make(tmp_path, {"size": size, "place": "builder"})
        bot.ui = game.sp.ui
        game.camps = camps
        game.start_base()
        battle.drop_builder(bot, 1)
        n = len(camps)
        assert len(game.deployed) == n and game.deployed_bad == 0
        s = size[1] / 1080
        turn = sorted(math.atan2((y / s - battle.BB_MID_Y) / battle.BB_HALF[1], (x - size[0] / 2) / s / battle.BB_HALF[0]) for x, y in game.deployed)
        gaps = [math.degrees((b - a) % (2 * math.pi)) for a, b in zip(turn, turn[1:] + turn[:1])]
        print(size, n, [round(g) for g in gaps])
        # Evenly spread, except that the troop bar hides the platform's bottom corner (about 90 degrees, more with a bigger bar).
        assert min(gaps) > (0.5 if len(size) > 2 else 0.6) * 360 / n and max(gaps) < (145 if len(size) > 2 else 115), (n, gaps)
        assert sorted(gaps)[-2] < 1.35 * 360 / n, (n, gaps)


@pytest.mark.parametrize("floor", [(568, 690), (610, 795), (568, 640)])
def test_builder_drops_whatever_is_on_the_bar(tmp_path, floor):
    """Barbarians for two camps and three dragons, on platforms of any size. Every troop gets its own spot."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18), "place": "builder"})
    bot.ui, game.camps, game.floor = 1.18, "ottt", floor
    game.start_base()
    assert battle.drop_builder(bot, 1) is None, "the odd card is no hero"
    assert all(c[0] == 0 for c in game.cards) and len(game.deployed) == 5 and not game.abilities
    spots = {game.order[i][0]: p for i, p in enumerate(game.deployed)}
    assert min(math.dist(a, b) for i, a in spots.items() for j, b in spots.items() if i < j) > 250


def test_learns_how_far_out_troops_land(tmp_path):
    """A screen that shows a smaller map: the first drop is refused, and the next base already starts at the right spot."""
    game, bot = make(tmp_path, stop=lambda g, b: g.attacks >= 2, walls={"home": False})
    game.map_size, bad, finish = 0.87, [], game.finish
    game.finish = lambda: (bad.append(game.deployed_bad), finish())
    with pytest.raises(Stopped):
        bot.run()
    assert bot.drop_out == 0.97 and bad[0] > 0 and bad[1] == bad[0]


def test_never_switches_village_mid_session(tmp_path):
    game, bot = make(tmp_path, {}, lambda g, b: b.stats["attacks"] >= 2, walls={"home": False})
    seen = set()
    go = game.go
    game.go = lambda s: (seen.add(s), go(s))
    with pytest.raises(Stopped):
        bot.run()
    assert "sailing" not in seen


def test_gives_up_after_three_restarts(tmp_path):
    game, bot = make(tmp_path)
    game.start_game = lambda: setattr(game, "starts", game.starts + 1)      # the game never opens again
    game.stop_game()
    with pytest.raises(Fatal, match="3 failed restarts"):
        bot.run()
    assert game.starts >= 4


# ------------------------------------------------------------------ the program around it
def test_hotkey_rules():
    assert parse_hotkey("F6") == (0, 0x75) and parse_hotkey("Ctrl+Alt+Q") == (3, ord("Q")) and parse_hotkey("") is None
    for bad in ("Q", "Shift+Q", "F12", "Ctrl+", "Hyper+F2"):
        with pytest.raises(ValueError):
            if parse_hotkey(bad) is None:
                raise ValueError
    with pytest.raises(ValueError):
        clean_hotkeys({"start": "F7", "stop": "f7"})


def test_window_server(tmp_path, monkeypatch):
    monkeypatch.setenv("COCMACRO_DATA", str(tmp_path))
    game = FakeGame(Clock())
    m = Manager(lambda *a: game, lambda *a: [{"id": "a", "name": "A", "kind": "LDPlayer", "serial": "x", "online": True}])
    m.set_hotkeys({"start": "Ctrl+Alt+F9", "stop": "Ctrl+Alt+F10", "pause": "Ctrl+Alt+F11"})
    assert m.hotkeys.failed == []
    m.scan()
    srv = make_server(m)

    def call(path, body, token=srv.token, host=None):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/api/{path}", json.dumps(body).encode(),
                                     {"X-Token": token, **({"Host": host} if host else {})})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req) as r:
            return json.load(r)
    assert call("state", {})["workers"][0]["name"] == "A"
    assert call("profile", {"id": "a", "set": {"locked": {"home": ["Clone Spell"]}}})["locked"]["home"] == ["Clone Spell"]
    main = next(p for p in call("presets", {"id": "a"})["presets"] if p["id"] == "th12-main")
    assert "Clone Spell" not in main["army"]
    call("profile", {"id": "a", "set": {"preset": {"home": "th16-built-dragon"}, "locked": {"home": ["Dragon"]}}})
    assert m.preset_for("a")("home")["id"] == "th16-dragons", "an army that is gone falls back within its level"
    call("preset", {"id": "th16-built-edrag", "edit": {"sides": 2}})
    (tmp_path / "pictures" / "dragon.png").write_bytes(b"picture")
    assert call("presets", {"id": "a"})["pictures"] == {"Dragon": "dragon.png"}

    def get(path):
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{srv.server_port}/{path}") as r:
            return r.read()
    assert get("pictures/dragon.png") == b"picture" and b"<html" in get("")
    assert b'data-theme="dark"' in get("")
    assert call("app", {"set": {"theme": "light"}})["theme"] == "light" and b'data-theme="light"' in get("")
    assert call("app", {"set": {"theme": "\"><script>"}})["theme"] == "light"
    for bad in ("pictures/../settings.json", "pictures/%2e%2e/settings.json", "pictures/%2Fetc%2Fpasswd"):
        with pytest.raises(urllib.error.HTTPError):
            get(bad)
    for kw in ({"token": "wrong"}, {"host": "evil.example"}):
        with pytest.raises(urllib.error.HTTPError):
            call("state", {}, **kw)
    srv.shutdown()


# ------------------------------------------------------------------ what went wrong in the real game
@pytest.mark.parametrize("label", ["Battle", "Attack!"])
@pytest.mark.parametrize("place", ["home", "builder"])
def test_knows_the_village_by_its_new_button(place, label):
    game = FakeGame(Clock(), place=place)
    game.label = label
    sc = Screen(game.screenshot())
    assert classify(sc) == "village" and village(sc) == place


def test_unknown_screen_is_logged_and_nothing_in_the_village_is_pressed(tmp_path, caplog):
    """A lost macro used to tap the middle of the village (a wall) and press Back until the quit question came."""
    caplog.set_level(logging.INFO)
    game, bot = make(tmp_path)
    game.label, taps, tap = "Something", [], game.tap
    real = game.village

    def no_build(dim=1.0):                               # neither corner button can be read
        real(dim)
        game.rect(1815, 975, 220, 200, (96, 140, 60))
    game.village = no_build
    game.tap = lambda x, y: (taps.append((x / game.sp.s, y / game.sp.s)), tap(x, y))
    with pytest.raises(Exception, match="Could not get back"):
        bot.go_village()
    safe(game)
    assert taps and all(x > 1700 or y > 600 for x, y in taps)
    assert "Waiting for your village" in caplog.text and "Something" in caplog.text
    assert "Pressed Cancel" in caplog.text


@pytest.mark.parametrize("no_add", [False, True])
@pytest.mark.parametrize("size", [(1600, 900, 1.18), (1920, 1080)])
def test_builder_walls_with_the_list_open(tmp_path, size, no_add):
    """Like in a real picture: the wall's buttons are in two rows, left of the Build list."""
    game, bot = make(tmp_path, {"size": size, "place": "builder", "walls": [(50_000, 53), (90_000, 9)]},
                     mode="builder", walls={"min_spend_builder": 200_000})
    game.no_add, bot.ui = no_add, game.sp.ui
    game.res["builder"].update(gold=484_775, elixir=400_000)
    bot.go_village()
    got = walls.upgrade(bot, "builder", bot.resources("builder"))
    safe(game)
    assert got == game.walls_done == (6 if no_add else 9)
    assert game.res["builder"]["gold"] == 484_775 - got * 50_000 and game.res["builder"]["elixir"] == 400_000


@pytest.mark.parametrize("tab", ["Buildings & Heroes", "Army Upgrades"])
def test_home_walls_from_the_right_tab(tmp_path, tab):
    """The Build list opens on the tab used last, and next to the tabs is the Magic Items bag."""
    game, bot = make(tmp_path, {"gold": 15_000_000, "elixir": 15_000_000}, walls={"start_at": 5})
    game.tab = tab
    bot.go_village()
    got = walls.upgrade(bot, "home", bot.resources("home"))
    safe(game)
    assert got == game.walls_done > 0 and not game.bag


@pytest.mark.parametrize("there", [True, False])
def test_home_walls_near_the_end_of_a_long_list(tmp_path, there, caplog):
    """On a real screen the list jumped back to its top after every page, and then it seemed to have no walls."""
    caplog.set_level(logging.INFO)
    game, bot = make(tmp_path, {"gold": 15_000_000, "elixir": 15_000_000}, walls={"start_at": 5})
    game.real_list, game.has_walls = True, there
    furthest, swipe = [], game.swipe
    game.swipe = lambda *a: (swipe(*a), furthest.append(game.list_px))[0]
    bot.go_village()
    got = walls.upgrade(bot, "home", bot.resources("home"))
    safe(game)
    assert got == game.walls_done and (got > 0) == there
    assert max(furthest) > 1400 and ("No walls to upgrade" in caplog.text) != there


def test_known_walls_are_taken_at_once(tmp_path):
    """The gold walls were found by reading the whole list. The elixir walls are the same row, so the list stops there."""
    game, bot = make(tmp_path, {"gold": 15_000_000, "elixir": 15_000_000}, walls={"start_at": 5})
    game.real_list, game.wall_row, batches = True, 12, []
    swipe, go = game.swipe, game.go
    game.swipe = lambda a, b, ms=0: (swipe(a, b, ms), batches[-1].append(b[1] > a[1]))[0]      # True: back up
    game.go = lambda s: (batches.append([]) if s == "build" else None, go(s))[1]
    bot.go_village()
    walls.upgrade(bot, "home", bot.resources("home"))
    safe(game)
    assert len(batches) > 1 and any(batches[0]) and not any(up for b in batches[1:] for up in b)
    assert len(batches[1]) < len(batches[0])


def test_maxed_walls_are_skipped(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    game, bot = make(tmp_path, {"gold": 15_000_000, "elixir": 15_000_000},
                     lambda g, b: g.attacks >= 3, walls={"start_at": 5})
    game.rows = lambda: [("Hidden Tesla", 5_200_000, "gold"), ("Archer Tower x 3", 4_900_000, "gold")]
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert game.attacks == 3 and game.walls_done == 0
    assert caplog.text.count("No walls to upgrade") == 2 and "Walls are skipped from now on" in caplog.text


def test_wall_without_upgrade_more_is_skipped(tmp_path):
    game, bot = make(tmp_path, {"gold": 15_000_000, "elixir": 15_000_000},
                     lambda g, b: g.attacks >= 3, walls={"start_at": 5})
    opened, real = [], game.draw_wall

    def maxed(s):
        opened.append(game.picked)
        game.text("Wall (Level 19)", 960, 770, 34)
    game.draw_wall = maxed
    assert real
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert game.attacks == 3 and game.walls_done == 0
    assert max(n for n, _ in bot.wall_fails.values()) == 2             # not tried forever


def test_zooms_out_first_everywhere(tmp_path):
    game, bot = make(tmp_path, stop=lambda g, b: g.attacks >= 1)
    did, zoom, tap = [], game.zoom_out, game.tap
    game.zoom_out = lambda times=2: (did.append(("zoom", game.state, 0)), zoom(times))[1]
    game.tap = lambda x, y: (did.append(("tap", game.state, y)), tap(x, y))
    with pytest.raises(Stopped):
        bot.run()
    assert did[0][:2] == ("zoom", "village")
    card = next(i for i, d in enumerate(did) if d[1] == "scout" and d[2] > 765)       # and before the first troop too
    assert ("zoom", "scout", 0) in did[:card]


def test_zoom_tries_other_ways(tmp_path, monkeypatch):
    """Android can keep ADB away from the touch panel. LDPlayer's own ld.exe still works then."""
    touch = "add device 1: /dev/input/event2\n  ABS_MT_POSITION_X : value 0, min 0, max 1920\n" \
            "  ABS_MT_POSITION_Y : value 0, min 0, max 1080\n"
    (tmp_path / "ld.exe").write_text("")
    ran = []

    def fake(cmd, timeout=15, text=True):
        ran.append(" ".join(cmd))
        denied = "ld.exe" not in cmd[0] and "sh /data" in ran[-1]
        out = touch if "getevent" in ran[-1] else "sendevent: /dev/input/event2: Permission denied" if denied else ""
        return subprocess.CompletedProcess(cmd, 0, out, "")
    monkeypatch.setattr(adb, "_run", fake)
    monkeypatch.setattr(adb.time, "sleep", lambda s: None)
    dev = adb.Device.__new__(adb.Device)
    dev.adb, dev.serial, dev.ld_dir, dev.ld_index, dev._pinch = "adb", "emulator-5554", str(tmp_path), 0, None
    dev._touch, dev._sent = {}, set()
    assert dev.zoom_out() and dev._pinch == "ld"
    assert "ld.exe -s 0 sh /data/local/tmp/pinch-out-across-slow.sh" in ran[-1], "this Android has no base64"
    dev.ld_dir, dev._pinch = "", None
    assert dev.zoom_out() is False                       # and it is tried again next time


def test_new_version_takes_over_the_settings(tmp_path):
    def version(name, gold=None):
        (tmp_path / name).mkdir()
        (tmp_path / name / "ClashMacro.exe").write_text("")
        if gold:
            (tmp_path / name / "data" / "taught").mkdir(parents=True)
            (tmp_path / name / "data" / "settings.json").write_text(gold)
        return tmp_path / name / "data"
    old = version("ClashMacro-windows", "main")
    new = version("ClashMacro-windows (1)")
    assert config.carry_over(str(new)) == str(old)
    assert (new / "settings.json").read_text() == "main" and (new / "taught").is_dir() and old.is_dir()
    renamed = tmp_path / "SakuraMacro-windows" / "data"      # the new name still finds a folder with the old one
    renamed.parent.mkdir()
    (renamed.parent / "SakuraMacro.exe").write_text("")
    shutil.rmtree(new.parent)
    assert config.carry_over(str(renamed)) == str(old) and (renamed / "settings.json").read_text() == "main"
    (renamed / "settings.json").write_text("newer")
    os.utime(old / "settings.json", (1, 1))
    third = version("ClashMacro-windows (2)")            # more than one old folder: the one that was used last
    assert config.carry_over(str(third)) == str(renamed) and (third / "settings.json").read_text() == "newer"


def test_collects_every_6_to_8_hours_across_runs(tmp_path):
    kept, seen = {}, []
    for start, due in ((1000, True), (1000 + 3 * 3600, False), (1000 + 9 * 3600, True)):
        game, bot = make(tmp_path, stop=lambda g, b: g.attacks >= 1)
        game.clock.now = bot.stats["started"] = start
        bot.began = bot.ticks()
        bot.next_collect = kept
        with pytest.raises(Stopped):
            bot.run()
        seen.append(game.collected > 0)
        assert seen[-1] is due
        if due:
            assert 6 * 3600 <= kept["home"] - start <= 8.2 * 3600


def test_spell_numbers_are_read_and_spells_are_not_heroes(tmp_path):
    game, bot = make(tmp_path)
    game.army = [(113, "t"), (1, "t"), (None, "s"), (None, "h"), (None, "h"), (None, "h"), (None, "h"), (2, "p"), (7, "p")]
    game.start_base()
    sc = Screen(game.screenshot())
    xs = sc.cards()
    assert len(xs) == 9                                  # and none of the empty slots
    kinds = [(c["kind"], c["count"]) for c in battle.name_cards(xs, sc.card_counts(xs, True), {"dragon": 14})]
    assert kinds == [("troop", 113), ("troop", 1)] + [("hero", 1)] * 5 + [("spell", 2), ("spell", 7)]


def test_opens_the_multiplayer_tab_when_another_one_is_open(tmp_path):
    game, bot = make(tmp_path)
    game.go("attack_menu")
    menu, tap, pressed = game.menu_y, game.tap, []
    game.menu_y = lambda: menu() if pressed else (None, None)

    def press(x, y):
        if not pressed and game.state == "attack_menu" and game.near(x, y, 273, 480, 200, 40):
            return pressed.append(1)
        tap(x, y)
    game.tap = press
    assert battle.start_search(bot) and pressed
    safe(game)


def test_skips_a_base_whose_loot_cannot_be_read(tmp_path, monkeypatch):
    game, bot = make(tmp_path, {"bases": [{"gold": 9_000_000, "elixir": 9_000_000, "dark": 90_000},
                                          {"gold": 1_400_000, "elixir": 1_250_000, "dark": 12_000}]})
    game.go("clouds")
    real = battle.read_loot
    monkeypatch.setattr(battle, "read_loot", lambda sc: {} if game.base_i < 2 else real(sc))
    assert battle.search(bot)["gold"] == 1_400_000 and game.base_i == 2 and not game.deployed


def test_leaves_early_when_end_battle_is_read_as_two_words(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    game, bot = make(tmp_path, walls={"home": False}, loot={"need_star": True})
    button, leave, tries = game.button, battle.leave, []

    def split(text, x, y, w, h, *a, **k):
        button("" if text == "End Battle" else text, x, y, w, h, *a, **k)
        if text == "End Battle":
            game.text("End", x - 60, y, 26)
            game.text("Battle", x + 70, y, 26)
    game.button = split

    def flaky(b, sc):                                    # the first try does not work
        tries.append(1)
        return leave(b, sc) if len(tries) > 1 else False
    monkeypatch.setattr(battle, "leave", flaky)
    bot.go_village()
    battle.home_attack(bot, bot.preset_of("home"))
    assert len(tries) == 2 and "so the battle ends here" in caplog.text
    safe(game)


def test_own_troop_pictures(tmp_path, monkeypatch):
    from cocmacro import config
    monkeypatch.setenv("COCMACRO_DATA", str(tmp_path))
    d = tmp_path / "pictures"
    d.mkdir()
    for f in ("Avatar_Dragon.png", "rage.png", "P.E.K.K.A.png", "Freeze_Spell_info.webp", "notes.txt", "baby-dragon.JPG"):
        (d / f).write_bytes(b"x")
    assert config.pictures([*presets.TROOPS, *presets.SPELLS]) == {
        "Dragon": "Avatar_Dragon.png", "P.E.K.K.A": "P.E.K.K.A.png", "Baby Dragon": "baby-dragon.JPG",
        "Rage Spell": "rage.png", "Freeze Spell": "Freeze_Spell_info.webp"}


# ------------------------------------------------------------------ taking the home village for the Builder Base
def dragged(game):
    """Everything the macro does with its fingers, to check that it leaves the village alone."""
    seen, swipe, tap = [], game.swipe, game.tap
    game.swipe = lambda a, b, ms=500: (seen.append("drag"), swipe(a, b, ms))
    game.tap = lambda x, y: (seen.append("counter") if game.sp.in_list(x, y) and game.state == "village" else None, tap(x, y))
    return seen


@pytest.mark.parametrize("hidden", ["gems", "everything"])
def test_unclear_village_is_told_by_the_battle_button(tmp_path, monkeypatch, hidden):
    """The gem count could not be read, so the home village was taken for the Builder Base: the macro dragged the
    village around looking for a boat and tapped the elixir counter."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18)}, lambda g, b: b.stats["attacks"] >= 1, walls={"home": False})
    seen, numbers = dragged(game), Screen.numbers
    if hidden == "gems":
        monkeypatch.setattr(Screen, "numbers", lambda self, box, *a: numbers(self, box, *a)[:3])
    else:
        monkeypatch.setattr(Screen, "list_rows", lambda self: ([], [], None))
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert game.attacks == 1 and not seen


def test_wrong_village_without_a_boat_picture_is_not_dragged(tmp_path, monkeypatch):
    monkeypatch.setattr(vision, "KNOWN", str(tmp_path))  # not even the pictures that come with the macro
    game, bot = make(tmp_path, {"place": "builder"})
    game.go = lambda s: None                             # the boat is somewhere else
    seen = dragged(game)
    with pytest.raises(Fatal, match="Could not switch villages"):
        bot.run()
    assert not seen


def test_number_behind_the_counter_is_ignored():
    from cocmacro.vision import Text
    sc = Screen(np.zeros((900, 1594, 3), np.uint8))
    sc.region = lambda box, scale=1: [Text("65", 1265, 108, 18, 14, 1.0), Text("11", 1390, 100, 25, 20, 1.0),
                                      Text("774 881", 1425, 100, 92, 20, 1.0)]
    assert [v for _, v in sc.numbers((0, 0, 1, 1))] == [11774881]


def test_a_closed_ldplayer_is_called_closed(tmp_path, monkeypatch):
    (tmp_path / "ldconsole.exe").write_bytes(b"")
    (tmp_path / "adb.exe").write_bytes(b"")
    copies = [{"index": 0, "name": "A", "running": False, "w": 1600, "h": 900, "dpi": 240}]
    monkeypatch.setattr(adb, "ld_list", lambda folder: copies)
    monkeypatch.setattr(adb, "adb_devices", lambda *a, **k: [])
    monkeypatch.setattr(adb, "_run", lambda *a, **k: None)
    dev = adb.Device("emulator-5554", str(tmp_path / "adb.exe"), str(tmp_path), 0)
    with pytest.raises(adb.DeviceError, match="LDPlayer is closed"):
        dev.connect()
    copies[0]["running"] = True
    with pytest.raises(adb.DeviceError, match="does not answer"):
        dev.connect()


# ------------------------------------------------------------------ the right army, in the right order
WITCHES = [(14, "t"), (6, "t"), (3, "t"), (None, "s"), (None, "h"), (2, "p"), (4, "p")]


@pytest.mark.parametrize("size", [(1920, 1080), (1594, 900, 1.18)])
def test_loads_its_own_army_before_the_first_attack(tmp_path, size, caplog):
    """The game still has another army loaded. The chosen one is loaded first, and nothing is asked."""
    caplog.set_level(logging.INFO)
    game, bot = make(tmp_path, {"size": size}, stop=lambda g, b: g.attacks >= 3, walls={"home": False})
    game.army, game.loaded = WITCHES, "?"
    with pytest.raises(Stopped):
        bot.run()
    assert game.loaded == "Sakura 1" and bot.asked == []
    assert "Lined up in" in caplog.text
    safe(game)


def test_never_attacks_with_the_wrong_army(tmp_path):
    game, bot = make(tmp_path, walls={"home": False})
    game.army, game.saved = [(40, "t"), (3, "t"), (None, "h"), (2, "p")], {}
    with pytest.raises(Fatal, match="none of the armies"):
        bot.run()
    assert game.deployed == game.spells == [] and "CopyArmy" in game.links[-1]
    safe(game)


@pytest.mark.parametrize("army", [
    [(13, "t"), (2, "t"), (1, "t"), (None, "s"), (None, "h"), (1, "p"), (3, "p")],      # another siege machine
    [(13, "t"), (2, "t"), (1, "t"), (None, "h"), (1, "p"), (3, "p")]])                  # none at all
def test_small_differences_do_not_stop_the_attack(tmp_path, army):
    game, bot = make(tmp_path, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    game.army, game.siege, game.saved = army, "Wall Wrecker", {}
    with pytest.raises(Stopped):
        bot.run()
    assert bot.asked == []
    safe(game)


def test_button_size_settles(tmp_path, monkeypatch):
    """1.17 before zooming out and 1.21 after it is the same size."""
    game, bot = make(tmp_path)
    bot.ui, left = 1.0, iter([1.17, 1.21, 1.18, 1.21, 1.17, 1.4, 1.4])
    monkeypatch.setattr(Screen, "ui_size", lambda self: next(left))
    seen = []
    for _ in range(9):
        bot.measure(bot.shot())
        seen.append(bot.ui)
    assert set(seen) == {1.17}


def test_tanks_go_first_whatever_the_bar_order_is(tmp_path):
    game, bot = make(tmp_path)
    army = {"Witch": 13, "Bowler": 7, "Ice Golem": 5, "Golem": 1, "Rage Spell": 4}
    game.army = [(13, "t"), (7, "t"), (5, "t"), (1, "t"), (None, "h"), (4, "p")]
    game.start_base()
    for steps in ([presets.D("Witch"), presets.HEROES, presets.REST], [presets.REST], []):
        game.start_base()
        game.level = 0
        battle.drop_army(bot, {**presets.get({}, "th12-main"), "army": army, "steps": steps})
        first = {}
        for card, when, _ in game.order:
            first.setdefault(card, when)
        assert max(first[2], first[3]) < min(first[0], first[1])


def test_every_ground_army_starts_with_its_tanks():
    for p in presets.all_presets({}) + [p for th in range(12, 20) for p in presets.build(th, every=True)]:
        if p["village"] != "home" or presets.kind_of_army(p["army"]) == "air":
            continue
        order = [s["unit"] for s in presets.in_order(p["steps"], p["army"]) if s["do"] == "deploy" and s["unit"] in presets.TROOPS]
        tanks = [u for u in p["army"] if u in presets.TANKS]
        behind = [i for i, u in enumerate(order) if presets.role(u) == 2]
        assert all(u in order and order.index(u) < min(behind, default=99) for u in tanks), p["name"]


def test_drops_fully_zoomed_out_and_fast(tmp_path, monkeypatch):
    game, bot = make(tmp_path, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    game.base_level, picked = 2, []
    real = battle.drop_army

    def drop(b, p):
        picked.append(game.clock.time())
        real(b, p)
        picked.extend(game.order)
    monkeypatch.setattr(battle, "drop_army", drop)
    with pytest.raises(Stopped):
        bot.run()
    start, *order = picked
    assert {level for _, _, level in order} == {0} and game.deployed_bad == 0
    assert order[0][1] - start < 1.5                     # seconds from the choice of a base to the first troop


def test_says_when_the_game_ignores_the_zoom(tmp_path, caplog):
    game, bot = make(tmp_path)
    game.reacts = False
    assert bot.zoom_out() is False and "does not react" in caplog.text
    game, bot = make(tmp_path)                           # already all the way out: that is not the same thing
    game.level = 0
    assert bot.zoom_out() and game.level == 0 and bot.zoom_works


def test_stops_dropping_when_the_battle_is_gone(tmp_path):
    """The game can throw you back to the village in the middle of a drop. Nothing is tapped there."""
    game, bot = make(tmp_path)
    game.start_base()
    game.siege, game.level = "Battle Blimp", 0
    game.trees, real, taps = True, game.tap, []

    def tap(x, y):
        if game.state == "village":
            taps.append((x, y))
        real(x, y)
        if len(game.deployed) == 5:
            game.go("village")
    game.tap = tap
    battle.drop_army(bot, bot.preset_of("home"))
    assert bot.drop.over and len(taps) < 20
    safe(game)


# ------------------------------------------------------------------ never gems, never obstacles
def test_a_forest_full_of_obstacles_is_left_alone(tmp_path):
    """Every empty spot in the village selects a tree here, with its Remove button showing."""
    popups = ["talk", "star", "pack", "gemchest", "tree_q", "gems", "offer", "raided", "daily"]
    for where in ("home", "builder"):
        game, bot = make(tmp_path, {"place": where, "popups": popups}, stop=lambda g, b: g.attacks >= 1, mode=where)
        game.trees = True
        with pytest.raises(Stopped):
            bot.run()
        assert not game.popups
        safe(game)


def test_remove_and_priced_buttons_are_never_pressed(tmp_path):
    game, bot = make(tmp_path)
    bot.shot()
    pressed = []
    game.tap = lambda x, y: pressed.append((x, y))
    for word in ("Remove", "Remove Obstacle", "Buy", "Finish Now"):
        assert bot.tap_text(Text(word, 900, 850, 120, 40, 1.0)) is False
    assert not pressed
    game, bot = make(tmp_path, {"popups": ["gemchest"]})
    sc = Screen(game.draw())
    x0, y0, x1, y1 = sc.space.box(900, 780, 60, 40, "c")
    assert costs(sc, Text("Open", x0, y0, x1 - x0, y1 - y0, 1.0))
    assert bot.go_village() == "home" and not game.popups
    safe(game)


@pytest.mark.parametrize("size", [(1920, 1080), (1594, 900, 1.18)])
@pytest.mark.parametrize("place", ["home", "builder"])
def test_opens_free_chests(tmp_path, size, place):
    game, bot = make(tmp_path, {"size": size, "place": place, "popups": ["star", "pack", "star"]})
    assert bot.go_village() == place and not game.popups and game.pack == 4
    safe(game)


# ------------------------------------------------------------------ whose settings are these?
def setup_world(tmp_path, monkeypatch, answers, **game):
    """A manager with one emulator. answers = what the person says to each kind of question."""
    monkeypatch.setenv("COCMACRO_DATA", str(tmp_path))
    m = Manager(lambda *a, **k: None, lambda *a: [])
    g, b = make(tmp_path, game)
    m.workers["a"] = w = Worker({"id": "a", "name": "A"}, m)
    asked = []

    def run(where="home"):
        """Only the account check, like at the start of a run."""
        b.accounts, b.cfg, b.preset_of, b.confirm = Accounts(m, "a"), m.profile("a"), m.preset_for("a"), confirm
        w.state = "running"
        asked.clear()
        b.go_village()
        account.check(b, where)
        return list(asked)

    def confirm(text, picture, kind="yesno", levels=(), guess=None, done=lambda: None):
        asked.append(kind)
        answers.setdefault("texts", []).append(text)
        if kind == "level":
            return answers.get("level") or guess
        if kind == "attacks":
            m.set_profile("a", {"setup_done": True, **answers.get("pick", {})})
            b.cfg = m.profile("a")
            assert done()
            return done()
        return True
    w.bot = b
    return m, g, run


@pytest.mark.parametrize("size", [(1920, 1080), (1594, 900, 1.18), (1280, 720)])
def test_setup_asks_once_for_each_account(tmp_path, monkeypatch, size):
    m, game, run = setup_world(tmp_path, monkeypatch, answers := {}, size=size)
    assert run() == ["level", "attacks", "army"]         # 280 in the camps: Town Hall 12 is suggested
    assert m.profiles.view() == [{"id": "p1", "name": "chief", "tag": "#2PYLQG8R", "th": 12, "bh": 0}]
    m.set_profile("a", {"loot": {"gold": [777, 0]}, "locked": {"home": ["Dragon Rider"]}})
    assert run() == [] and game.windows == 1             # known: straight on
    m.profiles.taught("a").save("loot_cart", np.zeros((75, 80, 3), np.uint8), (0, 0, 60, 60))
    game.name, game.tag, game.hall, game.camp = "Other One", "#PQ0LYRC2", 16, ("320/320", "11/11")
    answers["level"] = 16                                # 320 fits 15 and 16, so nothing is suggested
    assert run() == ["level", "attacks", "army"]
    prof = m.profile("a")
    assert presets.get({}, prof["preset"]["home"])["level"] == 16 and prof["locked"]["home"] == []
    assert prof["loot"] == config.DEFAULTS["loot"] and m.profiles.taught("a").have() == []
    game.name, game.hall = "Chief", 12                   # and back: its own settings return by themselves
    assert run() == []
    prof = m.profile("a")
    assert prof["preset"]["home"] == "th12-main" and prof["loot"]["gold"] == [777, 0] and prof["locked"]["home"] == ["Dragon Rider"]
    safe(game)


def test_a_misread_name_is_still_the_same_account(tmp_path, monkeypatch):
    """The reader made FRANCE of a name that it had read right before."""
    m, game, run = setup_world(tmp_path, monkeypatch, {})
    game.name = "bramlet"
    run()
    real, wrong = account.Seen.__init__, ["FRANCE"]

    def misread(self, sc):
        real(self, sc)
        self.name = wrong[0]
    monkeypatch.setattr(account.Seen, "__init__", misread)
    game.tag = ""                                        # not even the tag can be read
    assert run() == [] and len(m.profiles.all) == 1 and game.windows == 1
    game.name, wrong[0], game.tag = "bramlex", "bramlet", "#PQ0LYRC2"     # another account that is read as the first one
    assert "level" in run() and len(m.profiles.all) == 2
    game.name, wrong[0] = "bramlet", "bramlex"
    assert run() == [] and m.profiles.uses["a"] == "p1"
    m.profiles.all["p1"]["pictures"].clear()             # saved by an older version: it asks before it makes a new one
    game.name, game.tag, wrong[0] = "bramlet", "", "XQZ"
    assert run() == ["yesno"] and len(m.profiles.all) == 2 and m.profiles.uses["a"] == "p1"


@pytest.mark.parametrize("popup", ["star", "pack", "news"])
def test_a_popup_does_not_make_it_a_new_account(tmp_path, monkeypatch, popup):
    """A chest often comes up right after the village: the name shines through it, but everything is darker."""
    m, game, run = setup_world(tmp_path, monkeypatch, {})
    check = account.check

    def late(bot, where):
        game.popups, game.pack = [popup], 0
        check(bot, where)
    monkeypatch.setattr(account, "check", late)
    assert run() == ["level", "attacks", "army"] and game.windows == 1
    home = m.profiles.all["p1"]["home"]
    assert not account.dark(profiles.unpack(home["hall"]))
    assert run() == [] and run() == [] and game.windows == 1
    dim = cv2.convertScaleAbs(profiles.unpack(home["hall"]), alpha=0.5)
    home["hall"] = profiles.pack(dim)                    # an older version saved it like this
    assert account.dark(dim) and run() == [] and game.windows == 1
    assert not account.dark(profiles.unpack(m.profiles.all["p1"]["home"]["hall"]))
    game.hall, game.name = 13, "Chief"                   # another drawing: only the level is asked
    assert run() == ["level"] and len(m.profiles.all) == 1
    safe(game)


def test_setup_after_a_town_hall_upgrade(tmp_path, monkeypatch):
    m, game, run = setup_world(tmp_path, monkeypatch, {})
    run()
    game.hall, game.camp, game.hall_text = 13, ("300/300", "11/11"), True
    assert run() == ["level", "attacks", "army"]
    assert len(m.profiles.all) == 1 and presets.get({}, m.profile("a")["preset"]["home"])["level"] == 13


def test_another_levels_army_is_never_used(tmp_path, monkeypatch):
    m, game, run = setup_world(tmp_path, monkeypatch, {"pick": {"preset": {"home": "th12-simple"}}})
    run()
    m.set_profile("a", {"preset": {"home": "th16-main"}})       # picked by mistake
    assert "level" in run() and presets.get({}, m.profile("a")["preset"]["home"])["level"] == 12
    m, game, run = setup_world(tmp_path / "2", monkeypatch, {"level": 12})
    game.camp = ("320/320", "11/11")                     # more than Town Hall 12 can have
    with pytest.raises(Fatal, match="more than Town Hall 12"):
        run()
    game, bot = make(tmp_path, {"army": None})
    game.camp = ("320/320", "11/11")
    with pytest.raises(Fatal, match="camps hold 320"):
        bot.run()
    assert game.deployed == []


def test_builder_base_account(tmp_path, monkeypatch):
    m, game, run = setup_world(tmp_path, monkeypatch, {"level": 9}, place="builder")
    assert run("builder") == ["level"] and run("builder") == []
    game.name = "Chief Two"                              # renamed in the game: the tag still tells
    assert run("builder") == [] and len(m.profiles.all) == 1
    game.name, game.tag = "Other One", "#PQ0LYRC2"
    assert run("builder") == ["level"]


def test_answers_reach_the_right_question(tmp_path):
    game, bot = make(tmp_path)
    w = Worker.__new__(Worker)
    w.bot, real = bot, Bot.confirm.__get__(bot)

    def answer(n, value):
        sleep = bot.clock.sleep

        def once(s):
            sleep(s)
            w.answer(n, value)
        bot.clock.sleep = once
    answer(1, True)
    assert real("Is it?", None) is True
    answer(1, True)                                      # a late second click on the old question changes nothing
    left = iter([None, None, "changed"])
    assert real("Attack?", None, kind="army", done=lambda: next(left)) == "changed"
    answer(3, 14)
    assert real("Which?", None, kind="level", levels=[13, 14]) == 14


def test_profiles_page_and_old_settings(tmp_path, monkeypatch):
    """Settings from before profiles become one profile for each emulator. Then every button of the page."""
    monkeypatch.setenv("COCMACRO_DATA", str(tmp_path))
    (tmp_path / "taught").mkdir()
    (tmp_path / "taught" / "loot_cart.png").write_bytes(b"x")
    (tmp_path / "settings.json").write_text(json.dumps({
        "app": {"adb": "", "ld_dir": ""}, "last": [{"id": "a", "name": "LDPlayer"}, {"id": "b", "name": "Alt"}],
        "profiles": {"a": {"loot": {"gold": [777, 0]}}, "b": {"mode": "builder"}}, "next_collect": {"a": {"home": 5}},
        "on_backup": {"b": True}}))
    (tmp_path / "stats.json").write_text(json.dumps({"a": {"attacks": 9}}))
    m = Manager(lambda *a, **k: None, lambda *a: [])
    for m in (m, Manager(lambda *a, **k: None, lambda *a: [])):      # also after a restart
        assert [p["name"] for p in m.profiles.view()] == ["LDPlayer", "Alt"]
        assert m.profile("a")["loot"]["gold"] == [777, 0] and m.profile("b")["mode"] == "builder"
        assert m.profiles.of("a")["stats"] == {"attacks": 9} and m.profiles.of("a")["next_collect"] == {"home": 5}
        assert m.profiles.of("b")["on_backup"] and m.profiles.taught("b").have() == ["loot_cart"]
    m.change_profile("a", "new", name="Friend")
    assert m.profile("a") == config.DEFAULTS and m.profiles.taught("a").have() == []
    m.change_profile("a", "copy", "p1", "Twin")
    assert m.profile("a")["loot"]["gold"] == [777, 0] and m.profiles.of("a")["tag"] == ""
    m.change_profile("a", "rename", "p3", "<Best> friend")
    m.change_profile("a", "pick", "p3")
    assert m.view()["workers"][0]["profile"] == "p3" and m.view()["profiles"][2]["name"] == "Best friend"
    for do, pid, why in (("delete", "p3", "uses this"), ("delete", "p2", "uses this"), ("pick", "p9", "gone"), ("rename", "p1", "name")):
        with pytest.raises(ValueError, match=why):
            m.change_profile("a", do, pid)
    m.workers["a"].state = "running"
    with pytest.raises(ValueError, match="Stop"):
        m.change_profile("a", "pick", "p1")
    m.change_profile("a", "delete", "p1")
    assert len(m.profiles.all) == 3


def test_close_names_do_not_share_a_profile(tmp_path):
    assert account.similar("bramlet", "bramleti") and not account.similar("mike1", "mike2") and not account.similar("", "")
    assert account.read_tag([Text("#2PYLQGBR", 0, 0, 1, 1, 1.0)]) == "#2PYLQG8R" and account.read_tag([Text("#1 Clan", 0, 0, 1, 1, 1.0)]) == ""


# ------------------------------------------------------------------ Town Hall 3 to 11
def low(level, **more):
    """A fake game of this Town Hall with its first built-in army loaded."""
    p = next(p for p in presets.BUILTIN if p["village"] == "home" and p["level"] == level)
    letter = {"troop": "t", "spell": "p", "siege": "s"}
    cards = [(n, letter[presets.kind_of(u)]) for u, n in p["army"].items()]
    heroes = 0 if level < 4 else 1 if level < 9 else 2 if level < 11 else 3
    cards = [c for c in cards if c[1] == "t"] + [(None, "h")] * heroes + [c for c in cards if c[1] == "p"]
    top, spells, clan = presets.TROOP_SPACE[level], presets.SPELL_SPACE[level], presets.CASTLE[level][0]
    has = level >= presets.DARK_FROM
    loot = {"gold": presets.LOOT[level] * 2, "elixir": presets.LOOT[level] * 2, **({"dark": 900} if has else {})}
    game = {"army": cards, "dark": 5_000 if has else None, "bases": [{**loot, "gold": 1_000}, loot], "gold": 30_000, "elixir": 40_000,
            "cap": 40 * presets.LOOT[level], "walls": ((presets.LOOT[level] // 4, 20),), **more}
    texts = (f"{top}/{top}", f"{spells}/{spells}" if spells else ""), f"{clan}/{clan}"
    return p["id"], game, texts


@pytest.mark.parametrize("level", range(3, 12))
def test_low_town_halls_farm(tmp_path, level):
    size = (1920, 1080) if level % 2 else (1594, 900, 1.18)
    pid, args, (camp, clan) = low(level, size=size)
    game, bot = make(tmp_path, args, lambda g, b: b.stats["attacks"] >= 1, preset={"home": pid}, setup_done=True,
                     **{"loot": presets.loot_for(level)["loot"]})
    game.camp, game.clan = camp, clan
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    army = presets.get({}, pid)["army"]
    assert bot.stats["attacks"] == 1 and bot.low == (level < 7) and bot.asked == [] and not bot.army_short
    assert len(game.deployed) >= sum(n for u, n in army.items() if presets.kind_of(u) == "troop")
    assert sum(1 for c in game.cards if c[1] == "p" and c[0]) == 0, game.cards


@pytest.mark.parametrize("level", (3, 6))
def test_low_town_hall_setup_and_travel(tmp_path, monkeypatch, level):
    pid, args, (camp, clan) = low(level)
    m, game, run = setup_world(tmp_path, monkeypatch, {"level": level}, **args)
    game.camp, game.clan = camp, clan
    b = m.workers["a"].bot
    assert b.travel("home") and b.low and game.place == "home"       # not taken for the Builder Base
    assert run() == ["level", "attacks", "army"]
    prof = m.profile("a")
    assert prof["preset"]["home"] == pid and prof["loot"]["gold"] == [presets.LOOT[level], 0] and prof["loot"]["dark"] == [0, 0]
    assert prof["space"]["troops"] == -1 and b.resources("home").keys() == {"gold", "elixir"}
    game.place, game.state = "builder", "village"
    assert b.travel("home") and game.place == "home"
    assert b.travel("builder") and game.place == "builder"
    safe(game)


def test_looking_for_emulators_by_itself_removes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("COCMACRO_DATA", str(tmp_path))
    found = [{"id": "a", "name": "A", "kind": "LDPlayer", "serial": "x", "online": True, "running": True}]
    m = Manager(lambda *a: None, lambda *a: [dict(e) for e in found])
    m.scan()
    saved, worker = [], m.workers["a"]
    monkeypatch.setattr(m.settings, "save", lambda: saved.append(1))
    m.scan(keep=True)
    found.clear()
    m.scan(keep=True)
    assert m.workers["a"] is worker and not worker.emu["online"] and not worker.emu["running"] and saved == []
    m.scan()
    assert m.workers == {} and saved


@pytest.mark.parametrize("size", [(1920, 1080), (1594, 900), (1280, 720)])
@pytest.mark.parametrize("name", sorted(vision.TEACHABLE))
def test_built_in_pictures(tmp_path, size, name):
    """Every picture that comes with the macro is found on other ground and at another zoom, and nowhere else."""
    w, h = size
    img = np.random.default_rng(3).integers(60, 160, (h // 20, w // 20, 3), np.uint8)
    img = cv2.resize(img, (w, h), interpolation=cv2.INTER_CUBIC)
    taught = Taught(str(tmp_path / "t"))
    assert taught.find(name, Screen(img)) is None and taught.have() == []
    pic = cv2.imread(f"{vision.KNOWN}/{name}.png", cv2.IMREAD_UNCHANGED)
    pic = cv2.resize(pic, None, fx=0.87 * h / 1080, fy=0.87 * h / 1080, interpolation=cv2.INTER_AREA)
    x, y, on = w // 3, h // 3, pic[..., 3] > 127
    img[y:y + pic.shape[0], x:x + pic.shape[1]][on] = pic[..., :3][on]
    spot = taught.find(name, Screen(img))
    assert spot and abs(spot[0] - x - pic.shape[1] / 2) < 20 and abs(spot[1] - y - pic.shape[0] / 2) < 25
    mine = np.random.default_rng(4).integers(0, 255, (60, 60, 3), np.uint8)      # taught by hand: goes first
    img[20:80, 500:560] = mine
    taught.save(name, img, (500, 20, 560, 80))
    assert abs(taught.find(name, Screen(img))[0] - 530) < 5


# ---------------------------------------------------------------- Builder Base: the bar, the loot, and names
@pytest.mark.parametrize("wrong", [0.9, 1.0, 1.08])
@pytest.mark.parametrize("camps", ["tttt", "ottt", "httttt"])
def test_builder_bar_with_the_wrong_button_size(tmp_path, wrong, camps):
    """The size was measured wrong in the village: one card of four was seen, and only that one was dropped."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18), "place": "builder"})
    bot.ui, game.camps, bot.bb_ready, bot.zoomed = wrong, camps, True, True
    game.start_base()
    battle.drop_builder(bot, 1)
    assert all(c[0] == 0 for c in game.cards), game.cards
    assert abs(bot.ui - 1.18) < 0.13


@pytest.mark.parametrize("size", [(1594, 900, 1.18), (1920, 1080)])
def test_builder_battle_that_was_dragged_into_a_corner(tmp_path, size, caplog):
    """The game missed the second finger a few times: the view slid to the top left and stood still there."""
    caplog.set_level(logging.INFO)
    game, bot = make(tmp_path, {"size": size, "place": "builder"})
    bot.bb_ready = bot.zoomed = True
    bot.go_village()
    ui = bot.ui
    game.start_base()
    game.drags, game.moved = 5, True
    battle.drop_builder(bot, 1)
    assert not game.moved and "Not sure" not in caplog.text
    assert all(c[0] == 0 for c in game.cards) and not game.deployed_bad
    game.start_base()
    game.drags, game.moved, bot.bb_down = 99, True, []
    bot.zoom_out_battle(1)
    assert "Not sure" in caplog.text
    assert bot.bar_shot() and bot.ui == ui, "the buttons keep their size, whatever the battle looks like"


def test_builder_bar_that_cannot_be_read(tmp_path, monkeypatch):
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18), "place": "builder"})
    bot.ui, game.camps = 1.18, "ottt"
    game.start_base()
    monkeypatch.setattr(Screen, "cards", lambda sc: [])
    battle.drop_builder(bot, 1)
    assert all(c[0] == 0 for c in game.cards), game.cards


def test_builder_card_that_was_missed_is_dropped_later(tmp_path, monkeypatch):
    game, bot = make(tmp_path, {"place": "builder"})
    bot.bb_ready = bot.zoomed = True
    game.camps, cards, left = "tttt", Screen.cards, [12]

    def some(sc):
        xs = cards(sc)
        if len(xs) == 4 and left[0]:
            left[0] -= 1
            return xs[:1]
        return xs
    monkeypatch.setattr(Screen, "bar_size", lambda sc: None)
    monkeypatch.setattr(Screen, "cards", some)
    seen = []
    finish = game.finish
    game.finish = lambda: (seen.append([c[0] for c in game.cards]), finish())
    battle.builder_attack(bot, bot.preset_of("builder"))
    assert len(game.deployed) >= 4 and not game.deployed_bad and seen and not any(seen[0])


@pytest.mark.parametrize("size", SIZES)
def test_builder_loot_comes_from_the_game(tmp_path, size):
    """Gold from the result screen, elixir from the Elixir Cart's window."""
    game, bot = make(tmp_path, {"size": size, "place": "builder"})
    bot.ui, bot.zoomed, bot.bb_ready = game.sp.ui, True, True
    assert battle.builder_attack(bot, bot.preset_of("builder")) == {"gold": 150_000}
    bot.go_village()
    bot.taught.find = lambda name, sc: (5, 5) if name == "elixir_cart" else None
    tap = bot.tap
    bot.tap = lambda pt, **k: game.go("cart") if pt == (5, 5) else tap(pt, **k)
    bot.use_extra("elixir_cart", "Collect")
    assert bot.stats["elixir"] == 300_000 and game.state == "village"
    safe(game)


def test_names_in_lower_case():
    assert {account.nice(n) for n in ("FIora", "fLora", " FLORA", "FIORA")} == {"flora"}
    assert account.nice("Ian") == "ian"
    assert account.fold("Fl0ra") == account.fold("f1ora") == account.fold("FIora")
    assert account.similar("fiora", "flora") and not account.similar("mike1", "mike2") and not account.similar("mike1", "mike0")
    assert not account.similar("mike1", "mike")


def test_double_profiles_are_put_together(tmp_path, monkeypatch):
    from cocmacro.profiles import Profiles, pack
    monkeypatch.setenv("COCMACRO_DATA", str(tmp_path))
    rng = np.random.default_rng(1)
    hall, other = (cv2.resize(rng.integers(0, 255, (7, 9, 3), np.uint8), (95, 70)) for _ in range(2))
    name = (cv2.resize(rng.integers(0, 2, (13, 30), np.uint8) * 255, (120, 52), interpolation=cv2.INTER_NEAREST))
    name[:8] = name[-8:] = 0
    second = np.roll(name, 40, axis=1)

    def prof(shown, names, level=4, view=hall, tag="", pic=name, gold=5, **more):
        return {"name": shown, "names": names, "tag": tag, "pictures": [pack(pic)] if pic is not None else [], "stats": {"gold": gold, "attacks": 1},
                "builder": {"level": level, "hall": pack(view), "ok": True}, **more}

    def joined(*profs, uses=None):
        class Store:
            data = {"accounts": {f"p{i + 1}": p for i, p in enumerate(profs)}, "uses": uses or {}}

            def save(self):
                pass
        return Profiles(Store(), {}).all
    got = joined(prof("FIora", ["fiora"]), prof("FLora", ["flora"]), uses={"a": "p2"})
    assert list(got) == ["p2"] and got["p2"]["name"] == "flora" and got["p2"]["stats"] == {"gold": 10, "attacks": 2}
    assert len(joined(prof("FIora", ["fiora"], pic=None), prof("FLora", ["flora"]))) == 1
    assert len(joined(prof("a", ["a"], tag="#2PYLQG8R"), prof("bbbb", ["bbbb"], tag="#2PYLQG8R", pic=second))) == 1
    # Two real accounts stay apart: another tag, level, village, name, picture, or both of them open right now.
    assert len(joined(prof("FIora", ["fiora"], tag="#2PYLQG8R"), prof("FLora", ["flora"], tag="#8PYLQG8R"))) == 2
    assert len(joined(prof("FIora", ["fiora"]), prof("FLora", ["flora"], level=9))) == 2
    assert len(joined(prof("FIora", ["fiora"]), prof("FLora", ["flora"], view=other))) == 2
    assert len(joined(prof("mike1", ["mike1"]), prof("mike2", ["mike2"]))) == 2
    assert len(joined(prof("mike1", ["mike1"]), prof("mikel", ["mikel"], pic=second))) == 2
    assert len(joined(prof("FIora", ["fiora"]), prof("FLora", ["flora"]), uses={"a": "p1", "b": "p2"})) == 2
    got = joined(prof("My farm", ["fiora"]), prof("FLora", ["flora"]), uses={"a": "p2"})
    assert [p["name"] for p in got.values()] == ["My farm"]
    assert joined(prof("Flora", ["flora"], typed=True))["p1"]["name"] == "Flora"


@pytest.mark.parametrize("camps", ["tttt", "httttttt", "ottt"])
@pytest.mark.parametrize("room", [lambda x, y: x < 560 and y < 560, lambda x, y: x > 1300, lambda x, y: y < 250,
                                  lambda x, y: int(x / 130) % 3 == 0])
def test_builder_base_that_fills_the_platform(tmp_path, camps, room):
    """Buildings up to the edge nearly everywhere: refused troops move on until there is room."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18), "place": "builder"})
    bot.ui, game.camps, game.full = 1.18, camps, room
    game.start_base()
    battle.drop_builder(bot, 1)
    assert all(c[0] == 0 for c in game.cards), (game.cards, game.deployed_bad)
    assert not game.abilities


@pytest.mark.parametrize("room", [lambda x, y: x < 960, lambda x, y: y > 560])
def test_home_base_without_room_on_the_top_right(tmp_path, room):
    game, bot = make(tmp_path)
    game.start_base()
    game.full, game.level = room, 0
    battle.drop_army(bot, bot.preset_of("home"))
    assert not [c for c in game.cards if c[0] and c[1] != "p"], game.cards


# ------------------------------------------------------------------ which village is it?
def test_builder_mode_in_the_home_village_sails(tmp_path, monkeypatch):
    """The home village was taken for the Builder Base: the attack menu opened and closed forever."""
    game, bot = make(tmp_path, {}, lambda g, b: b.stats["attacks"] >= 1, mode="builder", walls={"builder": False})
    first, real, opened = [True], bot.which, []
    monkeypatch.setattr(bot, "which", lambda sc: "builder" if first[0] and game.place == "home" else real(sc))
    go = game.go
    game.go = lambda s: (opened.append(s), go(s))[1]
    with pytest.raises(Stopped):
        bot.run()
    safe(game)
    assert game.place == "builder" and opened.count("attack_menu") <= 2 and game.attacks == 1


def test_village_that_cannot_be_told_stops_with_a_message(tmp_path, monkeypatch):
    game, bot = make(tmp_path, {})
    monkeypatch.setattr(bot, "which", lambda sc: None)
    monkeypatch.setattr(bot, "battle_menu", lambda: None)
    with pytest.raises(Fatal, match="Could not tell if this is the home village"):
        bot.run()
    assert not game.attacks and not game.deployed


def test_the_hall_tells_the_village(tmp_path, monkeypatch):
    m, game, run = setup_world(tmp_path, monkeypatch, {"level": 12})
    run()
    acc = Accounts(m, "a")
    bot = m.workers["a"].bot
    home = account.hall_picture(bot.shot())
    assert acc.village_of(home) == "home" and bot.which(bot.screen) == "home"
    monkeypatch.setattr("cocmacro.bot.village", lambda sc: "builder")
    assert bot.which(bot.screen) is None                 # the two do not agree
    m.profiles.of("a")["builder"] = dict(m.profiles.of("a")["home"])       # saved for both by mistake
    assert acc.village_of(home) is None
    acc.not_the("builder", home)
    assert acc.village_of(home) == "home"


def test_builder_troops_come_one_each_second(tmp_path):
    game, bot = make(tmp_path, {"place": "builder"}, mode="builder")
    game.camps, times, real = "htttt", [], game.tap
    game.tap = lambda x, y: (times.append(bot.clock.time()) if game.state == "battle" else None, real(x, y))
    assert battle.builder_attack(bot, bot.army("builder")) is not None
    gaps = np.diff(times[:8])                            # card, troop, card, troop
    assert (gaps >= 0.69).all() and (gaps[1:] + gaps[:-1] < 2).all()


# ------------------------------------------------------------------ new account, army space, star bonus
def test_new_account_profile(tmp_path, monkeypatch):
    m, game, run = setup_world(tmp_path, monkeypatch, answers := {})
    m.change_profile("a", "new", name="New account", levels={"home": 12, "builder": 9})
    prof = m.profile("a")
    assert presets.original(prof["preset"]["home"])["level"] == 12 and presets.original(prof["preset"]["builder"])["level"] == 9
    assert m.profiles.view()[-1]["th"] == 12 and m.profiles.view()[-1]["bh"] == 9
    game.camp, game.clan, game.castle = ("260/260", "11/11"), "0/35", ("0/1", "0/1")
    assert run() == ["attacks", "army"]                  # the level is not asked again
    assert m.profile("a")["space"] == {"troops": 260, "spells": -1, "cc_troops": 35, "cc_spells": 1, "cc_sieges": -1}
    assert m.profiles.of("a")["name"] == "chief"         # from the game
    m.workers["a"].state = "stopped"
    m.change_profile("a", "new", name="Third", levels={"home": 9, "builder": 5})
    game.name, game.tag, game.hall = "Other One", "#PQ0LYRC2", 12
    answers["level"] = 12
    assert run()[0] == "level"                           # the camps hold more than Town Hall 9 can have


@pytest.mark.parametrize("size", [(1920, 1080), (1594, 900, 1.18)])
def test_space_is_corrected_from_the_army_screen(tmp_path, monkeypatch, size):
    m, game, run = setup_world(tmp_path, monkeypatch, {}, size=size)
    run()
    bot = m.workers["a"].bot
    m.set_profile("a", {"space": {"troops": 200, "cc_spells": -1}})
    game.camp, game.castle = ("240/240", "9/9"), ("2/2", "1/1")
    game.state = "army"
    bot.shot()
    assert account.fit_space(bot, 12)
    assert m.profile("a")["space"] == {"troops": 240, "spells": 9, "cc_troops": presets.limits(12)["cc_troops"] and -1, "cc_spells": -1, "cc_sieges": -1}
    assert not account.fit_space(bot, 12)


@pytest.mark.parametrize("place,want", [("home", (140000, 0, 1200)), ("builder", (140000, 0, 0))])
@pytest.mark.parametrize("size", [(1920, 1080), (1594, 900, 1.18)])
def test_star_bonus_is_income(tmp_path, size, place, want):
    game, bot = make(tmp_path, {"size": size, "place": place, "popups": ["star"]}, mode=place)
    bot.go_village()
    assert tuple(bot.stats[r] for r in ("gold", "elixir", "dark")) == want and not game.popups

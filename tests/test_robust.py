"""What goes wrong on other computers and at bad moments: stopping, lost connections, damaged files, other emulators."""

import json
import logging
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import cv2
import numpy as np
import pytest

from cocmacro import adb, battle, config, manager, server
from cocmacro.bot import BOAT_SPOT, Bot, Fatal, Stopped, Stuck
from cocmacro.manager import Manager
from cocmacro.profiles import Profiles, pack
from cocmacro.screens import attack_button, classify, village
from cocmacro.vision import Known, Screen, Text
from fakegame import Clock, FakeGame
from test_macro import make


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("COCMACRO_DATA", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    return tmp_path / "data"


EMU = {"id": "ld0", "kind": "LDPlayer", "serial": "emulator-5554", "ld_index": 0, "name": "One", "online": True,
       "running": True, "size": None}


def until(what, seconds=5):
    end = time.time() + seconds
    while not what() and time.time() < end:
        time.sleep(0.01)
    return what()


# ------------------------------------------------------------------ Stop, Pause and Start
@pytest.fixture
def slow_start(data, monkeypatch):
    """A manager whose emulator takes a moment to be found, and bots that only wait for Stop."""
    go, made = threading.Event(), []

    class FakeBot(Bot):
        def run(self):
            made.append(self)
            while True:
                self.sleep(0.05)

    def device(*a):
        go.wait(5)
        return FakeGame(Clock())
    monkeypatch.setattr(manager, "Bot", FakeBot)
    monkeypatch.setattr(manager, "notify", lambda *a: None)
    m = Manager(device, lambda *a: [dict(EMU)])
    m.scan()
    yield m.worker("ld0"), go, made
    go.set()
    for b in made:
        b.stop_flag = True


@pytest.mark.parametrize("again", [False, True])
def test_stop_right_after_start(slow_start, again):
    """Stop was lost while the emulator was still being looked up: the macro then played on."""
    w, go, made = slow_start
    if again:                                            # the bot of the last run is still remembered
        go.set()
        w.start()
        assert until(lambda: made)
        w.stop()
        assert until(lambda: w.state == "stopped")
        go.clear()
    w.start()
    w.stop()
    go.set()
    assert until(lambda: w.state == "stopped" and not w.thread.is_alive())


def test_pause_right_after_start(slow_start):
    w, go, made = slow_start
    w.start()
    w.pause()
    go.set()
    assert until(lambda: made)
    assert w.state == "paused" and made[0].pause_flag
    w.start()
    assert w.state == "running" and not made[0].pause_flag


def test_two_starts_make_one_bot(slow_start):
    """The hotkey and the button at the same moment."""
    w, go, made = slow_start
    go.set()
    gate = threading.Barrier(8)
    ts = [threading.Thread(target=lambda: (gate.wait(), w.start())) for _ in range(8)]
    [t.start() for t in ts], [t.join() for t in ts]
    time.sleep(0.3)
    assert len(made) == 1


def test_failed_start_does_not_count_the_last_run_again(slow_start):
    w, go, made = slow_start
    go.set()
    w.start()
    assert until(lambda: made)
    made[0].stats["attacks"] = 5
    w.stop()
    assert until(lambda: not w.thread.is_alive())

    def broken(*a):
        raise adb.DeviceError("adb.exe was not found")
    w.m.make_device = broken
    w.start()
    assert until(lambda: not w.thread.is_alive())
    assert w.view()["total"]["attacks"] == 5 and "adb.exe" in w.error


def test_quitting_keeps_the_totals(slow_start):
    w, go, made = slow_start
    go.set()
    w.start()
    assert until(lambda: made)
    made[0].stats["attacks"] = 3
    w.stop()
    w.m.wait()
    assert Manager(lambda *a: None, lambda *a: []).worker("ld0").view()["total"]["attacks"] == 3


def test_stop_between_many_taps(tmp_path):
    """A big army is dozens of taps. Stop must not wait for all of them."""
    game, bot = make(tmp_path)
    game.start_base()
    real, seen = game.tap, []

    def tap(x, y):
        seen.append((x, y))
        real(x, y)
        bot.stop_flag = len(seen) == 5
    game.tap = tap
    with pytest.raises(Stopped):
        battle.drop_army(bot, bot.preset_of("home"))
    assert len(seen) == 5


@pytest.mark.parametrize("ms", [700, 1500])
def test_a_pause_after_every_tap_in_an_attack(tmp_path, ms):
    game, bot = make(tmp_path, drop_ms=ms)
    game.start_base()
    game.level = 0
    real, times = game.tap, []
    game.tap = lambda x, y: (times.append(bot.clock.time()), real(x, y))
    battle.drop_army(bot, bot.preset_of("home"))
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert len(gaps) > 20 and min(gaps) >= ms / 1000 - 0.01
    assert not [c for c in game.cards if c[0]]


# ------------------------------------------------------------------ the main loop
def scripted(tmp_path, *rounds, **settings):
    """A bot whose rounds are given: an exception to raise, or what the round returns."""
    game, bot = make(tmp_path, **settings)
    todo = list(rounds)

    def one(where):
        r = todo.pop(0) if todo else Stopped()
        if isinstance(r, BaseException):
            raise r
        return r() if callable(r) else r
    bot.travel, bot.round = lambda to: True, one
    return game, bot, todo


def test_connection_lost_while_restarting(tmp_path):
    """Stuck, and then ADB does not answer the restart: that ended the run."""
    game, bot, todo = scripted(tmp_path, Stuck("x"), False, False)
    real, lost = game.stop_game, [1]

    def stop_game():
        if lost:
            lost.pop()
            raise adb.DeviceError("offline")
        real()
    game.stop_game = stop_game
    with pytest.raises(Stopped):
        bot.run()
    assert not todo


def test_connection_lost_for_minutes(tmp_path):
    """Four failed tries, only 80 seconds, ended the night. They also counted as failed restarts."""
    lost = [adb.DeviceError("offline")] * 12
    game, bot, todo = scripted(tmp_path, *lost, Stuck("x"), Stuck("x"), False)
    with pytest.raises(Stopped):
        bot.run()
    assert not todo
    game, bot, todo = scripted(tmp_path, *lost * 5)
    start = bot.clock.time()
    with pytest.raises(Fatal, match="offline"):          # but not for ever
        bot.run()
    assert 280 < bot.clock.time() - start < 500


@pytest.mark.parametrize("why", [Stuck("x"), adb.DeviceError("x")])
def test_time_up_while_recovering(tmp_path, why):
    """The 8 hours end during a restart: a normal finish, not an "Unexpected error"."""
    game, bot = make(tmp_path)

    def one(where):
        bot.clock.now = bot.stats["started"] + 480 * 60 - 1
        raise why
    bot.cfg["stop_after"] = 480
    bot.travel, bot.round = lambda to: True, one
    bot.run()
    assert "auto-stop" in bot.action


def test_8_hours_also_when_the_clock_is_set_back(tmp_path):
    game, bot = make(tmp_path)
    clock, steady = bot.clock, [0.0]
    clock.monotonic = lambda: steady[0]
    bot = Bot(game, {**bot.cfg, "stop_after": 480}, bot.preset_of, bot.taught, bot.log, None, clock)
    steady[0] += 480 * 60 + 1
    clock.now -= 3600                                    # an hour back, 8 hours after the start
    assert bot.time_left() <= 0


@pytest.mark.parametrize("where", ["home", "builder"])
def test_game_that_closes_in_a_battle(tmp_path, monkeypatch, where):
    """The macro waited 5 to 8 minutes for the end of a battle that was gone."""
    from cocmacro import battle
    game, bot = make(tmp_path, {"place": where})
    bot.shot()
    bot.mine = True
    monkeypatch.setattr(battle, "classify", lambda sc: "unknown")
    game.stop_game()
    start = bot.clock.time()
    with pytest.raises(Stuck, match="closed"):
        if where == "home":
            battle.watch(bot, {"gold": 1, "elixir": 1, "dark": 1}, start, bot.preset_of("home"))
        else:
            battle.builder_attack(bot, bot.preset_of("builder"))
    assert bot.clock.time() - start < 60


def test_wall_that_was_paid_behind_a_popup(tmp_path, monkeypatch):
    """A shop offer came up right after a wall was paid. It counted as not paid, so the next one was bought with
    gold that was already gone or that should have been kept."""
    from cocmacro import walls
    game, bot = make(tmp_path, {"gold": 3_000_000}, walls={"pay": "gold", "keep_gold": 1_400_000, "start_at": 5})
    gold, asked = [3_000_000], []
    bot.resources, bot.go_village, bot.free_builders = lambda where: {"gold": gold[0]}, lambda: "home", lambda sc: 1

    def batch(b, where, money, failed, full):
        asked.append(money["gold"])
        if money["gold"] < 1_500_000:
            return 0, 0, None, 0
        gold[0] -= 1_500_000
        return 0, 0, "gold", 1_500_000                   # what a popup makes of it
    monkeypatch.setattr(walls, "one_batch", batch)
    walls.upgrade(bot, "home", {"gold": gold[0]})
    assert asked == [1_600_000, 100_000]


@pytest.mark.parametrize("where", ["home", "builder"])
@pytest.mark.parametrize("popup", ["talk", "device"])
def test_popups_before_the_search(tmp_path, where, popup):
    """A talking character was taken for the clouds of the search, and 5 minutes of waiting for the other device
    used up the time for it. Both ended in a restart."""
    from cocmacro import battle
    game, bot = make(tmp_path, {"place": where, "popups": [popup]})
    game.go("village")
    bot.bb_ready = bot.zoomed = True
    if where == "home":
        assert battle.start_search(bot)
    else:
        battle.builder_attack(bot, bot.preset_of("builder"))
        assert game.attacks == 1
    assert not bot.failures                              # "Reload" can be unreadable, then it starts the game again


def test_builder_troops_are_dropped_again_after_a_freeze(tmp_path):
    """The game hung while the troops were dropped, and the macro then only watched an empty battle."""
    from cocmacro import battle
    game, bot = make(tmp_path, {"place": "builder"})
    bot.bb_ready = bot.zoomed = True
    tap, frozen = game.tap, []

    def slow(x, y):
        if game.state == "scout":
            frozen[:] = frozen or [game.clock.time() + 12]
        if not frozen or game.clock.time() > frozen[0]:
            tap(x, y)
    game.tap = slow
    battle.builder_attack(bot, bot.preset_of("builder"))
    assert game.attacks == 1 and not game.deployed_bad
    assert len(game.deployed) > len(game.camps)          # both stages


def test_a_hang_on_the_army_screen_does_not_end_the_night(tmp_path):
    from cocmacro import battle
    game, bot = make(tmp_path)
    bot.zoomed = True
    tap = game.tap
    game.tap = lambda x, y: None if game.state == "army" else tap(x, y)
    with pytest.raises(Stuck, match="would not start"):
        battle.start_search(bot)
    game.go("village")
    with pytest.raises(Fatal, match="army is full"):     # after a restart it is the army
        battle.start_search(bot)


def test_problems_hours_apart_are_not_in_a_row(tmp_path):
    """With attacks off nothing ever reset the count, so the fourth hiccup of the night ended the run."""
    rounds = [adb.DeviceError("x"), False] * 6
    game, bot, todo = scripted(tmp_path, *rounds, attack={"home": False})
    with pytest.raises(Stopped):
        bot.run()
    assert not todo


def test_gives_up_when_no_battle_ever_starts(tmp_path, monkeypatch):
    """The search ends in the village every time. It has to restart the game and stop in the end."""
    from cocmacro import battle
    game, bot = make(tmp_path, walls={"home": False})
    bot.go_village, bot.resources = lambda: "home", lambda where: {}
    bot.travel, bot.collect = lambda to: True, lambda where: bot.next_collect.update({where: 1e12})
    bot.next_collect = {"home": bot.clock.time() + 1e4}
    bot.is_full = lambda *a: None
    tries = []
    monkeypatch.setattr(battle, "home_attack", lambda *a: (tries.append(1), bot.sleep(5)) and None)
    with pytest.raises(Fatal):
        bot.run()
    assert 6 <= len(tries) <= 20


def test_never_taps_in_another_app(tmp_path):
    """Google Play's payment window also has a Continue button."""
    game, bot = make(tmp_path)
    sc = bot.shot()
    sc._texts, taps = [Text("Google Play", 700, 300, 200, 30), Text("Continue", 700, 560, 200, 30)], []
    game.open = False
    bot.tap = lambda pt, closing=False: taps.append(pt)
    bot.handle("dialog", sc)
    assert not taps and game.starts == 1
    game.open = False
    for tries in range(8):
        bot.handle("unknown", sc, tries)
        game.open = False
    assert not taps


def test_pictures_that_cannot_be_deleted(tmp_path, monkeypatch):
    """Windows does not delete a file that is open in a viewer. That ended the run."""
    game, bot = make(tmp_path)
    bot.shots_dir = str(tmp_path / "shots")
    bot.shot()

    def locked(path):
        raise PermissionError(13, "in use")
    for i in range(45):
        bot.clock.now += 1
        bot.save_shot("x")
    monkeypatch.setattr("cocmacro.bot.os.remove", locked)
    bot.save_shot("x")
    monkeypatch.setattr("cocmacro.bot.os.makedirs", lambda *a, **k: locked(a))
    bot.save_shot("x")


@pytest.mark.parametrize("size", [(960, 540), (1024, 576), (1280, 800), (2400, 1080), (1600, 900, 0.85)])
def test_other_screen_sizes(size):
    """960x540 is one of LDPlayer's own sizes. There a hero's card was read as one troop."""
    game = FakeGame(Clock(), size=size)
    ui = Screen(game.draw()).ui_size()
    sc = Screen(game.draw(), ui=ui)
    assert classify(sc) == "village" and village(sc) == "home" and set(sc.bubbles()) == {"gold", "elixir"}
    game.start_base()
    sc = Screen(game.draw(), ui=ui)
    xs = sc.cards()
    counts = sc.card_counts(xs, careful=True)
    assert [counts.get(x) for x in xs] == [c[2] for c in game.cards]


@pytest.mark.parametrize("words,state", [("After the maintenance break", "maintenance"), ("A new version is here", "update"),
                                         ("Take a break with new skins", "break")])
def test_news_is_not_the_real_thing(words, state):
    """A news window with these words has an X. The real screens have none, and those stop the macro or make it wait."""
    game = FakeGame(Clock(), popups=["news"])
    sc = Screen(game.draw())
    sc.add([Text(words, 500, 400, 400, 30)])
    assert classify(sc) == "window"
    sc = Screen(np.full((900, 1600, 3), 60, np.uint8), [Text(words, 500, 400, 400, 30)])
    assert classify(sc) == state


# ------------------------------------------------------------------ damaged files
@pytest.mark.parametrize("text", ["null", "[]", '"x"', "{", "", "\0\0\0\0", '{"last": 5, "profiles": [], "app": null}', "{}",
                                  '{"last": [{"name": "no id"}, 3], "app": {"hotkeys": {"start": "F99"}}}',
                                  '{"app": {"hotkeys": 7, "adb": null}}', '{"accounts": 3, "uses": []}',
                                  '{"accounts": {"p1": 4, "x": {"id": "x"}, "p2": {"id": "p2"}}, "uses": {"ld0": "p2"}}',
                                  '{"accounts": {"p1": {"id": "p1", "name": 5, "names": 2, "home": 1, "settings": [], "builder": {"level": 9, "hall": "@@", "ok": true}, "stats": {"gold": "x"}, '
                                  '"next_collect": {"home": "soon"}}}, "uses": {"ld0": "p1"}}',
                                  '{"profiles": {"ld0": 3}, "next_collect": 4, "on_backup": []}'])
@pytest.mark.parametrize("name", ["settings.json", "presets.json", "stats.json"])
def test_opens_with_damaged_files(data, name, text):
    (data / name).write_text(text)
    m = Manager(lambda *a: FakeGame(Clock()), lambda *a: [dict(EMU)])
    m.set_hotkeys()
    m.scan()
    m.view()
    assert m.preset_for("ld0")("home")["id"] == "th12-main"
    Manager(lambda *a: None, lambda *a: [])


def test_good_profiles_survive_a_damaged_one(data):
    m = Manager(lambda *a: None, lambda *a: [])
    pid = m.profiles.add("mike", {"mode": "builder"})
    m.profiles.all[pid].update(tag="#2PYL", names=["mike"], stats={"gold": 5, "seconds": 1.5}, next_collect={"home": 9.5},
                               home={"level": 12, "hall": pack(np.zeros((70, 95, 3), np.uint8)), "ok": True})
    good = json.loads(json.dumps(m.profiles.all[pid]))
    m.profiles.all["p9"] = 7
    m.settings.save()
    again = Manager(lambda *a: None, lambda *a: []).profiles
    assert isinstance(again, Profiles) and list(again.all) == [pid] and again.all[pid] == good


def test_settings_saved_by_notepad(data):
    (data / "settings.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(
        {"app": {"adb": "", "ld_dir": "D:\\LD"}, "profiles": {"ld0": {"mode": "builder"}}, "last": []}).encode())
    m = Manager(lambda *a: None, lambda *a: [])
    assert m.settings.data["app"]["ld_dir"] == "D:\\LD" and m.profile("ld0")["mode"] == "builder"


@pytest.mark.parametrize("bad", [{"th12-main": {"army": {"Moon Dragon": 3}}}, {"th12-main": 5},
                                 {"th12-main": {"steps": [{"do": "deploy"}]}}, {"th12-main": {"army": None}}])
def test_damaged_preset_edit_is_dropped(data, bad):
    (data / "presets.json").write_text(json.dumps({**bad, "th13-main": {"name": "Mine"}}))
    m = Manager(lambda *a: None, lambda *a: [])
    assert m.preset_for("x")("home")["army"]["Dragon"] == 13
    assert m.edits.data["th13-main"] == {"name": "Mine"}


def test_saving_waits_for_a_locked_file(data, monkeypatch):
    """Virus scanners and OneDrive hold a file for a moment. That ended the run."""
    store, real, fails = config.Store("x.json", {"a": 1}), config.os.replace, [1, 1, 1]

    def replace(a, b):
        if fails:
            fails.pop()
            raise PermissionError(13, "in use")
        real(a, b)
    monkeypatch.setattr(config.os, "replace", replace)
    store.save()
    assert json.loads((data / "x.json").read_text()) == {"a": 1}
    monkeypatch.setattr(config.time, "sleep", lambda s: None)
    fails += [1] * 1000                                  # never free: keep playing, and say so
    store.save()


def test_program_folder_that_cannot_be_written(tmp_path, monkeypatch):
    """Unzipped into Program Files: the settings go to the user's own folder."""
    monkeypatch.delenv("COCMACRO_DATA", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "SakuraMacro.exe"))
    assert config.data_dir() == str(tmp_path / "data")
    monkeypatch.setattr(config, "writable", lambda d: False)
    assert config.data_dir().startswith(str(tmp_path / "local"))


def test_opened_twice(data):
    """The window hides next to the clock, so people open the program again."""
    ask = "from cocmacro import config; print(config.only_one(), flush=True); input()"
    first = subprocess.Popen([sys.executable, "-c", ask], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert first.stdout.readline().strip() == "True"
    second = subprocess.run([sys.executable, "-c", ask], input="\n", capture_output=True, text=True)
    assert second.stdout.strip() == "False"
    first.communicate("\n")
    assert subprocess.run([sys.executable, "-c", ask], input="\n", capture_output=True, text=True).stdout.strip() == "True"


def test_an_older_version_is_still_open(tmp_path, monkeypatch):
    """Its window was closed, so it hides next to the clock. Both would play on the same emulator."""
    monkeypatch.delenv("COCMACRO_DATA", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    for name in ("old", "new"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "SakuraMacro.exe").write_text("")
    (tmp_path / "old" / "data").mkdir()
    (tmp_path / "old" / "data" / "settings.json").write_text("{}")
    held = config.hold(str(tmp_path / "old" / "data" / "open.lock"))
    monkeypatch.setattr(sys, "executable", str(tmp_path / "new" / "SakuraMacro.exe"))
    assert not config.only_one() and not (tmp_path / "new" / "data").exists()      # nothing copied yet
    held.close()
    assert config.only_one() and (tmp_path / "new" / "data" / "settings.json").exists()


# ------------------------------------------------------------------ Windows
def test_no_notifications_do_not_stop_the_run(monkeypatch):
    def popen(*a, **k):
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "Popen", popen)
    manager.notify("a", "b")


def test_program_that_windows_refuses(monkeypatch):
    def run(*a, **k):
        raise OSError(22, "The requested operation requires elevation")
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(adb.DeviceError, match="elevation"):
        adb._run(["ldconsole.exe"])


def test_ldplayer_settings_that_cannot_be_changed(tmp_path, monkeypatch):
    for name in ("ldconsole.exe", "adb.exe"):
        (tmp_path / name).write_text("")
    path = tmp_path / "vms" / "config" / "leidian0.config"
    path.parent.mkdir(parents=True)
    path.write_text('{"x": 1}')
    monkeypatch.setattr(adb, "_run", lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 0, "", ""))

    def denied(*a):
        raise PermissionError(13, "denied")
    monkeypatch.setattr(adb, "turn_on_adb", denied)
    with pytest.raises(adb.DeviceError, match="ADB debugging"):
        adb.Device("emulator-5554", "", str(tmp_path), 0).launch()


# ------------------------------------------------------------------ other emulators
def fake_adb(monkeypatch, tmp_path, rows, online):
    for name in ("ldconsole.exe", "adb.exe"):
        (tmp_path / name).write_text("")

    def run(cmd, timeout=15, text=True):
        out = "".join(f"{i},LD{i},1,2,{int(on)},3,4,1600,900,240\n" for i, on in rows) if cmd[1] == "list2" else \
            "List of devices attached\n" + "".join(f"{s}\tdevice\n" for s in online) if cmd[1] == "devices" else ""
        return subprocess.CompletedProcess(cmd, 0, out, "")
    monkeypatch.setattr(adb, "_run", run)


def test_closed_ldplayer_is_not_mixed_up_with_bluestacks(tmp_path, monkeypatch):
    """Both use port 5555. The macro played the BlueStacks account with LDPlayer's settings."""
    fake_adb(monkeypatch, tmp_path, [(0, False)], ["127.0.0.1:5555"])
    found = adb.discover("", str(tmp_path))
    assert [(e["kind"], e["online"]) for e in found] == [("LDPlayer", False), ("Android", True)]
    with pytest.raises(adb.DeviceError):
        adb.Device("emulator-5554", "", str(tmp_path), 0).connect()
    fake_adb(monkeypatch, tmp_path, [(0, True)], ["127.0.0.1:5555"])
    assert [e["online"] for e in adb.discover("", str(tmp_path))] == [True]
    adb.Device("emulator-5554", "", str(tmp_path), 0).connect()


def test_one_emulator_is_listed_once(tmp_path, monkeypatch):
    """ADB shows some emulators under two names, which made two tabs for one account."""
    fake_adb(monkeypatch, tmp_path, [], ["emulator-5554", "127.0.0.1:5555", "127.0.0.1:21503"])
    both = adb.discover("", str(tmp_path))
    assert len(both) == 2
    fake_adb(monkeypatch, tmp_path, [], ["emulator-5554"])
    assert adb.discover("", str(tmp_path))[0]["id"] == both[0]["id"], "the same settings under either name"


def test_finds_adb_without_ldplayer(tmp_path, monkeypatch):
    monkeypatch.setattr(adb, "ld_folder", lambda preferred="": "")
    monkeypatch.setattr(adb.shutil, "which", lambda name: None)
    monkeypatch.setattr(adb, "OTHER_ADB", [str(tmp_path / "MuMu*" / "nx_main" / "adb.exe")])
    assert adb.find_adb() == ""
    exe = tmp_path / "MuMuPlayer-12.0" / "nx_main" / "adb.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert adb.find_adb() == str(exe)


def test_server_answers_unexpected_errors(data, monkeypatch):
    m = Manager(lambda *a: None, lambda *a: [])
    srv = server.make_server(m)

    def boom():
        raise RuntimeError("boom")
    m.view = boom
    req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/api/state", b"{}", {"X-Token": srv.token})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    assert "boom" in json.loads(e.value.read())["error"]
    srv.shutdown()


# ------------------------------------------------------------------ speed
class AdbServer:
    """The part of a real ADB server that the macro talks to."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            with c:
                for _ in range(2):
                    want = c.recv(int(c.recv(4), 16)).decode()
                    self.asked.append(want)
                    answer = self.answers.get(want, b"")
                    if answer is None:
                        c.sendall(b"FAIL000edevice offline")
                        break
                    c.sendall(b"OKAY" + answer)


def test_talks_to_the_adb_server_itself(tmp_path, monkeypatch):
    (tmp_path / "adb.exe").write_text("")
    picture = np.random.default_rng(1).integers(0, 255, (90, 160, 4), np.uint8)
    server = AdbServer({"exec:screencap": struct.pack("<IIII", 160, 90, 1, 0) + picture.tobytes(), "shell:wm size": b"Physical size: 160x90\r\n"})
    started = []
    monkeypatch.setattr(adb, "_run", lambda cmd, *a, **k: started.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(adb.Device, "direct", adb.Direct(server.port))
    dev = adb.Device("emulator-5554", str(tmp_path / "adb.exe"))
    assert (dev.screenshot() == picture[..., 2::-1]).all() and dev.size() == (160, 90)
    dev.tap(5, 6)
    assert server.asked[-2:] == ["host:transport:emulator-5554", "shell:input tap 5 6"] and not started
    server.answers["host:transport:emulator-5554"] = None
    with pytest.raises(adb.DeviceError, match="was lost"):
        dev.tap(5, 6)
    monkeypatch.setattr(adb.Device, "direct", adb.Direct(1))       # no server: adb.exe does it, and starts one
    dev.tap(7, 8)
    assert started[-1][-1] == "input tap 7 8"

    def slow(*a, **k):
        raise TimeoutError("timed out")                  # what Windows says when nothing listens
    monkeypatch.setattr(adb.socket, "create_connection", slow)
    monkeypatch.setattr(adb.Device, "direct", adb.Direct(1))
    dev.tap(9, 9)
    assert started[-1][-1] == "input tap 9 9"


def test_a_tap_is_never_sent_twice(tmp_path, monkeypatch):
    """The connection breaks after Android has the tap already."""
    (tmp_path / "adb.exe").write_text("")
    started = []
    monkeypatch.setattr(adb, "_run", lambda cmd, *a, **k: started.append(cmd))

    class Broken:
        sent = [b"OKAY", b"OKAY"]
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def settimeout(self, s): pass
        def sendall(self, b): pass
        def recv(self, n):
            if self.sent:
                return self.sent.pop(0)
            raise ConnectionResetError("reset")
    monkeypatch.setattr(adb.socket, "create_connection", lambda *a, **k: Broken())
    monkeypatch.setattr(adb.Device, "direct", adb.Direct(1))
    with pytest.raises(adb.DeviceError, match="was lost"):
        adb.Device("emulator-5554", str(tmp_path / "adb.exe")).tap(1, 2)
    assert not started


def test_known_buttons_are_not_read_again():
    game, known = FakeGame(Clock()), Known()
    first = Screen(game.draw(), known=known)
    assert classify(first) == "village"
    again = Screen(game.draw(), known=known)
    assert classify(again) == "village" and again._texts is None, "nothing was read the second time"
    game.popups = ["exit"]
    assert classify(Screen(game.draw(), known=known)) == "exit", "a window on top is still seen"
    game.popups, game.state = [], "build"
    assert classify(Screen(game.draw(), known=known)) == "build_panel"


@pytest.mark.parametrize("ui", [1.0, 1.1, 1.18, 1.25])
@pytest.mark.parametrize("size", [(1594, 900), (1280, 720)])
def test_button_size_is_exact(size, ui):
    """A few percent off, and the spots far from the middle of the screen are already missed."""
    assert abs(Screen(FakeGame(Clock(), size=(*size, ui)).draw()).ui_size() - ui) < 0.015


def test_the_clock_tells_a_battle_without_its_red_button():
    game, known = FakeGame(Clock(), place="builder"), Known()
    game.button = lambda *a, **k: None                   # no Surrender, like the start of a Builder Base battle
    game.stage = 1
    game.state = "battle"
    assert classify(Screen(game.draw(), known=known)) == "battle"
    again = Screen(game.draw(), known=known)
    assert classify(again) == "battle" and again._texts is None, "only the clock was read the second time"
    dark = Screen(game.draw() // 3, known=known)
    assert classify(dark) != "battle", "a window on top is still seen"


def test_press_waits_only_until_the_button_is_gone(tmp_path):
    game, bot = make(tmp_path)
    t = attack_button(bot.shot())
    begin = game.clock.time()
    assert bot.press(t, 10) and game.state == "attack_menu" and game.clock.time() - begin < 1.5
    begin, game.tap = game.clock.time(), lambda x, y: None      # the game ignores this one
    t = bot.shot().find("Find a Match")
    assert bot.press(t, 3) and 2.5 < game.clock.time() - begin < 5


def test_storages_are_not_read_twice_between_attacks(tmp_path):
    game, bot = make(tmp_path, walls={"home": False}, stop=lambda g, b: g.attacks >= 2)
    reads, real = [], bot.resources
    bot.resources = lambda *a: (reads.append(1), real(*a))[1]
    with pytest.raises(Stopped):
        bot.run()
    assert len(reads) == 2, "before and after the first attack, not again before the second"


def test_a_boat_off_screen_is_looked_for(tmp_path):
    """Nothing was taught, but the macro comes with a picture of the boat, so it is worth moving the map."""
    game, bot = make(tmp_path, {"place": "builder"})
    go, drags, swipe = game.go, [], game.swipe
    game.go = lambda s: go(s) if s != "sailing" or drags else None
    game.swipe = lambda a, b, ms=500: (drags.append(a), swipe(a, b, ms))
    bot.taught.find = lambda name, sc: game.sp.pt(*BOAT_SPOT["builder"]) if len(drags) >= 2 else None
    assert bot.travel("home") and len(drags) == 2 and game.place == "home"


def test_loot_that_cannot_be_read_does_not_skip_forever(tmp_path, monkeypatch):
    """Every Next costs gold."""
    game, bot = make(tmp_path)
    game.start_base()
    nexts, tap = [], bot.tap_text

    def press(t, **k):
        nexts.append(t)
        assert len(nexts) < 12, "it goes on forever"
        return tap(t, **k)
    bot.tap_text = press
    monkeypatch.setattr(battle, "read_loot", lambda sc: {})
    with pytest.raises(Stuck, match="could not be read"):
        battle.search(bot)
    assert len(nexts) == 7


def test_size_from_the_troop_bar_is_measured_again_in_the_village(tmp_path):
    """The bar only gives about the right size. It was kept for the rest of the run."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18), "place": "builder"})
    bot.ui, game.camps = 1.0, "tttt"
    game.start_base()
    bot.bar_shot()
    assert bot.ui > 1.0
    game.go("village")
    bot.measure(bot.shot())
    assert abs(bot.ui - 1.18) < 0.015


@pytest.mark.parametrize("place", ["home", "builder"])
def test_something_green_near_the_resource_list(place):
    """A tree or a bush that looks like a + moved the measured button size, and hid which village it is."""
    game = FakeGame(Clock(), size=(1594, 900, 1.18), place=place)
    clean = game.draw()
    for y, x in ((285, 1290), (300, 1395), (330, 1340)):
        img = clean.copy()
        img[y - 15:y + 15, x - 15:x + 15] = (60, 190, 60)
        img[y - 10:y + 10, x - 3:x + 3] = img[y - 3:y + 3, x - 10:x + 10] = 255
        sc = Screen(img, ui=1.18)
        assert abs(sc.ui_size() - 1.18) < 0.03
        assert village(sc) in (place, None)


def test_programs_do_not_hold_the_macros_folder():
    """adb's server stays open after the macro, and Windows does not delete a folder that a program was started in."""
    where = adb._run([sys.executable, "-c", "import os; print(os.getcwd())"]).stdout.strip()
    assert os.path.realpath(where) == os.path.realpath(os.path.expanduser("~"))


@pytest.mark.parametrize("size", [(1594, 900, 1.18), (1920, 1080, 1.0), (960, 540, 1.18)])
def test_health_bar_like_the_real_one(tmp_path, size):
    """It is as wide as the card and 25 high. It was taken for grass, so abilities only went off on the timer."""
    game, bot = make(tmp_path, {"size": size})
    game.start_base()
    game.level = 0
    bot.screen = bot.shot()
    d = battle.Drop(bot, bot.preset_of("home"))
    d.run()                                              # ends with the bar where the heroes are
    d.check_heroes(bot.shot())
    assert d.down and all(c["x"] in d.bars for c in d.cards if c["kind"] == "hero")


def test_part_of_a_troop_whose_number_cannot_be_read(tmp_path, monkeypatch):
    """It was dropped again and again, up to 12 times, and at last at the other sides of the base."""
    game, bot = make(tmp_path)
    game.start_base()
    game.level = 0
    bot.screen = bot.shot()
    d = battle.Drop(bot, bot.preset_of("home"))
    card = max((c for c in d.cards if c["kind"] == "troop"), key=lambda c: c["count"])
    monkeypatch.setattr(Screen, "count_of", lambda sc, x: None)
    had = card["count"]
    d.drop(card, "line", 2)
    assert card["count"] == had - 2 and len(game.deployed) == 2


@pytest.mark.parametrize("wide", [True, False])
def test_the_quick_pinch_writes_the_same_as_the_slow_one(tmp_path, wide):
    """Played in a real shell, with a file in place of the touch panel."""
    if sys.platform == "win32":
        pytest.skip("no shell")
    name, dev = str(tmp_path / "pinch.sh"), str(tmp_path / "panel")
    done = subprocess.run(["sh", "-c", adb.quick_pinch(name, dev, 900, 1600, wide) + " 2>&1"], capture_output=True)
    assert not done.stdout
    play = open(name).read()
    subprocess.run(["sh", "-c", play.replace("> ", ">> ")], check=True)
    raw, form = open(dev, "rb").read(), "<qqHHi" if wide else "<iiHHi"
    size = struct.calcsize(form)
    got = [f"sendevent {dev} {t} {c} {v}" for *_, t, c, v in (struct.unpack_from(form, raw, i) for i in range(0, len(raw), size))]
    assert got == adb.pinch_script(dev, 900, 1600).split("; ") and play.count("cat ") == 13


@pytest.mark.parametrize("panel", [(1600, 900), (900, 1600)])
@pytest.mark.parametrize("across", [True, False])
def test_a_pinch_has_two_fingers_that_rest(panel, across):
    steps = adb.pinch_steps(*panel, 9, True, across)
    down = [[v for t, c, v in ev if (t, c) == (3, 57)] for ev, _ in steps]
    assert down[:2] == [[700], [701]] and down[-2:] == [[-1], [-1]] and not any(down[2:-2]), "one after the other"
    assert steps[-3][1] >= 0.1, "no finger leaves while it moves"
    lands = [[v for t, c, v in ev if (t, c) in ((3, 53), (3, 54))] for ev, _ in steps[:2]]
    apart = [abs(a - b) for a, b in zip(*lands)]
    assert apart[panel.index(1600)] == 768 and (apart[panel.index(900)] == 0) == across


def test_the_platform_is_seen_when_a_corner_is_built_over():
    """Two real views that were zoomed out all the way were missed: one was mostly built over, one had its right corner hidden."""
    img = np.full((900, 1600, 3), (70, 40, 40), np.uint8)
    cv2.fillConvexPoly(img, np.array([(228, 400), (800, 400 - 424), (1372, 400), (800, 824)]),
                       cv2.cvtColor(np.uint8([[[85, 110, 100]]]), cv2.COLOR_HSV2BGR)[0, 0].tolist())
    whole = battle.floor(Screen(img, 1.18))
    assert whole and abs(whole[2] - 572) < 15
    img[:, 1190:] = (70, 40, 40)
    hidden = battle.floor(Screen(img, 1.18))
    assert hidden and abs(hidden[2] - 572) < 110
    img[:, 600:] = (70, 40, 40)                          # only half of it, like a view that is dragged away
    assert battle.floor(Screen(img, 1.18)) is None


def test_a_reward_on_the_table_is_opened_like_a_chest():
    """Seen on a real PC after battles: no words at all, so it took 13 seconds until something was pressed."""
    table = np.full((900, 1600, 3), (50, 95, 140), np.uint8)
    table[170:760, 530:1120] = (120, 110, 110)
    table[200:680, 680:970] = (30, 40, 200)
    assert classify(Screen(table, [], 1.18)) == "chest"
    grass = np.full((900, 1600, 3), (60, 145, 100), np.uint8)
    assert classify(Screen(grass, [], 1.18)) == "unknown"


def test_both_fingers_of_a_pinch_press():
    """Seen on a real PC after LDPlayer was opened again: only the first finger counted, so the view was dragged into a corner."""
    for gentle in (False, True):
        slot, press = None, {}
        for step, _ in adb.pinch_steps(1600, 900, 9, True, False, gentle):
            for kind, code, value in step:
                if (kind, code) == (3, 47):
                    slot = value
                if (kind, code) == (3, 58):
                    press[slot] = value
            if step[0] == (3, 47, 1):
                break
        assert press.keys() == {0, 1} and min(press.values()) > 0


def test_a_quick_pinch_without_effect_becomes_the_slow_one(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(adb, "find_adb", lambda *a: "adb")
    monkeypatch.setattr(adb, "ld_folder", lambda *a: "")
    monkeypatch.setattr(adb.time, "sleep", lambda s: None)
    touch = "add device 1: /dev/input/event2\n ABS_MT_POSITION_X : value 0, max 1600\n ABS_MT_POSITION_Y : value 0, max 900\n"
    monkeypatch.setattr(adb.Device, "shell", lambda self, c, timeout=15: (ran.append(c), touch if "getevent" in c else " 02\n" if "od -An" in c else "")[1])
    dev = adb.Device("emulator-5554")
    assert dev.zoom_out(1) and ran[-1].startswith("sh /data/local/tmp/pinch-out-across.sh")
    count = len(ran)
    assert dev.zoom_out(2) and "pinch-out-corners.sh" in ran[-2] and "pinch-out-across.sh" in ran[-1]      # they take turns
    count = len(ran)
    assert dev.zoom_out(2) and len(ran) == count + 2, "prepared only once"
    assert dev.other_zoom() and dev.zoom_out(1) and "pinch-out-corners-slow.sh" in ran[-1]


def test_pictures_take_the_faster_way(tmp_path, monkeypatch):
    """Android sends them over its network when that is quicker than ADB, and ADB takes over when it is not possible."""
    picture = np.random.default_rng(1).integers(0, 255, (90, 160, 4), np.uint8)
    raw, ran = struct.pack("<IIII", 160, 90, 1, 0) + picture.tobytes(), []
    works = [True]

    class Fake(adb.Direct):
        def ask(self, serial, service, timeout, instead=None):
            ran.append(service)
            if service == "shell:ip addr":
                return b"    inet 127.0.0.1/8 scope host lo\n    inet 172.16.1.4/24 brd 172.16.1.255 scope global wlan0\n"
            if "| nc" not in service:
                time.sleep(0.03)
                return raw
            assert " 172.16.1.2 " in service
            if not works[0]:
                raise adb.DeviceError("no answer")

            def send():
                with socket.create_connection(("127.0.0.1", int(service.split()[-1]))) as s:
                    s.sendall(raw)
            threading.Thread(target=send).start()
            return instead()
    monkeypatch.setattr(adb, "find_adb", lambda *a: "adb")
    monkeypatch.setattr(adb, "ld_folder", lambda *a: "")
    monkeypatch.setattr(adb.Device, "direct", Fake())
    dev = adb.Device("emulator-5554")
    for _ in range(12):
        assert (dev.screenshot() == picture[..., 2::-1]).all()
    assert sum("| nc" in r for r in ran) == 8 and "| nc" in ran[-1], "tried 4 times each, then the faster one"
    works[0] = False
    assert (dev.screenshot() == picture[..., 2::-1]).all() and ran[-1] == "exec:screencap"
    dev.screenshot()
    assert "| nc" not in ran[-2], "not tried again"
    dev._picture.close()


def test_says_why_it_finished(tmp_path, caplog):
    """The macro stopped because everything was full and maxed, which looked like it was stuck."""
    caplog.set_level(logging.INFO)
    game, bot = make(tmp_path, {"place": "builder"}, mode="builder", walls={"home": False, "builder": True})
    bot.no_walls["builder"], bot.round = 2, lambda where: True
    bot.run()
    assert "storages are full and no walls to upgrade were found" in bot.done and bot.done in caplog.text


def test_a_short_wait_is_not_reported(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    game, bot = make(tmp_path)
    game.clock.now += 100
    sc = bot.shot()
    sc._texts = []
    for _ in range(3):
        bot.waiting("your village", sc, "unknown")
        game.clock.now += 1
    assert "Waiting for" not in caplog.text
    for _ in range(4):
        game.clock.now += 5
        bot.waiting("your village", sc, "unknown")
    assert "Waiting for your village" in caplog.text


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_the_window_script_can_be_read():
    """One doubled name in it leaves the whole window empty."""
    file = os.path.join(os.path.dirname(server.__file__), "web", "app.js")
    assert subprocess.run(["node", "--check", file], capture_output=True).returncode == 0


def test_a_lost_builder_attack_does_not_mean_full(tmp_path):
    """Two attacks without a star brought no gold, and the macro waited 5 minutes for storages that were nearly empty."""
    game, bot = make(tmp_path, {"place": "builder"})
    bot.shot()
    bars = {}
    bot.screen.storage_share = bars.get
    low = {"gold": 8000, "elixir": 400_000}
    assert not bot.is_full("builder", low, {"gold": 0}, low)
    assert bot.is_full("builder", low, {"gold": 50_000}, low), "gold came in, but the storage did not grow"
    bars[1] = 1.0                                        # elixir is full, and the gold bar is too short to be seen
    assert not bot.is_full("builder", low, {"gold": 0}, low)
    bars[0] = 1.0
    assert bot.is_full("builder", {"gold": 500_000, "elixir": 400_000}, {"gold": 0}, low)


def test_the_platform_in_a_blue_cave():
    """Real colours of a blue scenery: the floor and the rocks around it differ in how strong the blue is, not in its hue."""
    def blue(*hsv):
        return cv2.cvtColor(np.uint8([[hsv]]), cv2.COLOR_HSV2BGR)[0, 0].tolist()
    img = np.full((900, 1600, 3), blue(108, 170, 100), np.uint8)
    corners = [np.array(p) for p in ((258, 470), (800, 470 - 402), (1342, 470), (800, 872))]
    cv2.fillConvexPoly(img, np.array(corners), blue(109, 144, 99))
    cv2.fillConvexPoly(img, np.array([(c + (800, 470)) // 2 for c in corners]), blue(111, 114, 104))
    found = battle.floor(Screen(img, 1.18))
    assert found and abs(found[2] - 542) < 15 and abs(found[0] - 800) < 15


@pytest.mark.parametrize("gold", [0, 1_900])
def test_no_gold_to_search_empties_the_collectors(tmp_path, gold):
    """All gold went into walls. The game then only offered gems for a search, and the macro gave up."""
    game, bot = make(tmp_path, {"gold": gold, "elixir": 500_000}, lambda g, b: g.state == "battle", walls={"home": False})
    game.search_cost, game.in_collectors = 1_200, 50_000
    bot.next_collect["home"] = game.clock.time() + 6 * 3600       # not their time yet
    with pytest.raises(Stopped):
        bot.run()
    assert game.state == "battle" and not game.in_collectors
    assert not bot.failures and not game.gems_spent and not game.starts and not bot.stats["gem_offers_closed"]


def test_unreadable_gold_empties_the_collectors_after_the_gem_offer(tmp_path):
    """The collectors are empty at first: it waits for them instead of giving up, and never buys gold."""
    game, bot = make(tmp_path, {"gold": 0, "elixir": 500_000}, lambda g, b: g.state == "battle", walls={"home": False})
    game.search_cost, game.in_collectors, told, start = 1_200, 0, [], game.clock.time()
    bot.next_collect["home"], bot.alert = start + 6 * 3600, told.append
    read, sleep = bot.resources, bot.sleep
    bot.resources = lambda where, sc=None: {k: v for k, v in read(where, sc).items() if k != "gold" or v}

    def wait(seconds):
        if seconds == 300:
            game.in_collectors = 30_000
        sleep(seconds)
    bot.sleep = wait
    with pytest.raises(Stopped):
        bot.run()
    assert game.state == "battle" and len(told) == 1 and bot.stats["gem_offers_closed"] >= 1
    assert not bot.failures and not game.gems_spent and not game.starts


def test_gold_runs_out_while_searching(tmp_path):
    """No gold for another Next: the base on the screen is attacked, which brings gold."""
    poor = [{"gold": 300_000, "elixir": 200_000, "dark": 1_000}] * 3
    game, bot = make(tmp_path, {"gold": 2_500, "elixir": 500_000, "bases": poor}, lambda g, b: g.state == "battle",
                     walls={"home": False})
    game.search_cost, game.in_collectors = 1_200, 0
    bot.next_collect["home"] = game.clock.time() + 6 * 3600
    with pytest.raises(Stopped):
        bot.run()
    assert game.state == "battle" and not game.gems_spent and not bot.failures and not game.starts


def test_walls_leave_gold_for_searching():
    from cocmacro import config, walls
    assert walls.budget(config.DEFAULTS, "home", {"gold": 14_000_000, "elixir": 14_000_000}) == {"gold": 13_980_000, "elixir": 14_000_000}
    assert walls.budget(config.DEFAULTS, "builder", {"gold": 900_000, "elixir": 0})["gold"] == 900_000


@pytest.mark.parametrize("lag", [1.2, 30])
def test_walls_are_counted_late(tmp_path, lag):
    """The title still showed the old number of walls, so more were added than the gold pays for. The game then asked for
    too much, and after two of those the walls were left out for the whole run."""
    from cocmacro import walls
    game, bot = make(tmp_path, {"gold": 11_800_000, "elixir": 1_000_000, "walls": ((2_000_000, 220), (12_000_000, 20))}, walls={"start_at": 5})
    game.lag = lag
    bot.zoomed = True
    bot.go_village()
    done = walls.upgrade(bot, "home", bot.resources("home"))
    assert done == game.walls_done == (5 if lag < 5 else 3) and not game.gems_spent
    assert not bot.wall_fails


def test_failed_walls_are_tried_again_later(tmp_path):
    from cocmacro import walls
    game, bot = make(tmp_path, {"gold": 5_000_000, "elixir": 1_000_000, "walls": ((2_000_000, 220), (12_000_000, 20))}, walls={"start_at": 5})
    bot.zoomed, bot.wall_fails = True, {(2_000_000, "gold"): (2, bot.clock.time())}
    bot.go_village()
    assert walls.upgrade(bot, "home", bot.resources("home")) == 0
    bot.sleep(walls.FAIL_PAUSE)
    bot.go_village()
    assert walls.upgrade(bot, "home", bot.resources("home")) == 2

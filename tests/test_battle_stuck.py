"""Battles that hang, end early or cannot be read."""

import pytest

from cocmacro import battle, presets
from cocmacro.bot import Stopped, Stuck
from cocmacro.vision import Screen
from test_macro import know_siege, make


def endless(bot, limit=1200):
    """Stops the test when the code under test never gives up by itself."""
    real, end = bot.shot, bot.clock.time() + limit

    def shot():
        if bot.clock.time() > end:
            pytest.fail("still going after 20 minutes")
        return real()
    bot.shot = shot


def test_search_gives_up_on_a_window_that_never_closes(tmp_path, monkeypatch):
    game, bot = make(tmp_path)
    game.start_base()
    monkeypatch.setattr(battle, "classify", lambda sc: "window")
    monkeypatch.setattr(battle, "read_loot", lambda sc: {})
    monkeypatch.setattr(Screen, "region", lambda *a, **k: [])
    bot.handle = lambda *a, **k: bot.sleep(1)
    endless(bot)
    with pytest.raises(Stuck):
        battle.search(bot)


def test_watch_gives_up_on_a_window_that_never_closes(tmp_path, monkeypatch):
    game, bot = make(tmp_path)
    monkeypatch.setattr(battle, "classify", lambda sc: "window")
    bot.handle = lambda *a, **k: bot.sleep(1)
    endless(bot)
    with pytest.raises(Stuck):
        battle.watch(bot, {"gold": 1, "elixir": 1, "dark": 1}, bot.clock.time(), presets.get({}, "th12-main"))


@pytest.mark.parametrize("where", ["home", "builder"])
def test_no_blind_taps_when_the_battle_disappears(tmp_path, monkeypatch, where):
    """The connection drops while troops go out and the game reloads into the village. Every later tap of the drop
    lands there: trees are at the edges, and the Remove button of a selected tree is where the troop bar was."""
    game, bot = make(tmp_path, {"place": where})
    game.start_base()
    bot.mine = True
    monkeypatch.setattr(battle, "check_siege", lambda *a: None, raising=False)
    game.level = 0                                       # already zoomed all the way out
    real, hits, village = game.tap, [], []

    def tap(x, y):
        if game.state == "village":
            hits.append((x, y))
            return
        real(x, y)
        if len(game.deployed) >= 3 and not village:
            village.append(1)
            game.go("village")
    game.tap = tap
    game.taps = lambda pts, gap=0: [tap(*p) for p in pts]
    try:
        battle.drop_army(bot, bot.preset_of("home")) if where == "home" else battle.drop_builder(bot, 1)
    except (Stuck, Stopped):
        pass
    assert village and len(hits) <= 24, f"{len(hits)} taps in the village"      # one batch can be on its way already


def test_collecting_never_hits_a_remove_button(tmp_path, monkeypatch):
    """The first bubble was not one and selected a tree. The second place, low in the middle, is now under the
    tree's Remove button, which has no question before it."""
    game, bot = make(tmp_path)
    sp, picked = game.sp, []
    low = sp.pt(960, 900, "cb")
    monkeypatch.setattr(Screen, "bubbles", lambda self: {"gold": sp.pt(700, 300, "cc"), "elixir": low})
    draw = game.draw

    def picture():
        im = draw()
        if picked and game.state == "village":
            from PIL import Image, ImageDraw
            import numpy as np
            pic = Image.fromarray(im[..., ::-1].copy())
            game.d = ImageDraw.Draw(pic)
            game.rect(960, 890, 130, 130, (150, 140, 110), "c")
            game.text("Remove", 960, 930, 25, anchor="c")
            im = np.array(pic)[..., ::-1].copy()
        return im
    game.draw, real = picture, game.tap

    def tap(x, y):
        if picked and abs(x - low[0]) < 60 * sp.s and abs(y - low[1]) < 70 * sp.s:
            game.obstacles_removed += 1
        picked[:] = [1] if y < 400 * sp.s else []
        real(x, y)
    game.tap = tap
    bot.collect("home")
    assert game.obstacles_removed == 0


def test_badly_read_menu_is_not_the_village(tmp_path, monkeypatch):
    """The Ranked button is close to where the village's Battle button was. Without readable words, only its color tells."""
    game, bot = make(tmp_path, {})
    bot.zoomed = True
    monkeypatch.setattr(Screen, "texts", property(lambda self: []))
    monkeypatch.setattr(Screen, "region", lambda *a, **k: [])
    game.go("attack_menu")
    battle.open_menu(bot)
    assert game.state == "attack_menu" and game.ranked_started == 0
    game.go("village")
    battle.open_menu(bot)
    assert game.state == "attack_menu"


def test_loot_that_was_not_readable_at_the_start(tmp_path, monkeypatch):
    """The battle started by itself before the loot was read: it is read later, and nothing is given up."""
    game, bot = make(tmp_path)
    game.start_base()
    monkeypatch.setattr(Screen, "find", lambda *a, **k: None)
    reads = iter([{}, {}, {"gold": 0, "elixir": 900_000}] + [{"gold": 0, "elixir": 400_000}] * 3)
    monkeypatch.setattr(battle, "read_loot", lambda sc: next(reads, {}))
    monkeypatch.setattr(battle, "classify", lambda sc: "battle" if bot.clock.time() < end else "results")
    left = []
    monkeypatch.setattr(battle, "leave", lambda *a: left.append(1))
    bot.do = lambda what, **k: said.append(what)
    said, end = [], bot.clock.time() + 12
    know_siege(game, bot, "Battle Blimp")
    battle.drop_army(bot, presets.get({}, "th12-main"))
    end = bot.clock.time() + 12
    taken = battle.watch(bot, {}, bot.clock.time(), presets.get({}, "th12-main"))
    assert taken["elixir"] == 500_000 and taken["gold"] == 0 and not left
    assert said[-1].startswith("Fighting: 44%")


@pytest.mark.parametrize("size", [(1440, 1080), (1594, 900, 1.18), (1920, 1080)])
@pytest.mark.parametrize("pid", ["th17-main", "th12-built-witch"])
def test_troop_bar_wider_than_the_screen(tmp_path, size, pid):
    """Many kinds of troops: the last cards are past the right edge until the bar is dragged."""
    kind = {"troop": "t", "spell": "p", "siege": "s"}
    preset = presets.get({}, pid)
    cards = [(n, kind[presets.kind_of(u)]) for u, n in preset["army"].items()]
    army = [c for c in cards if c[1] == "t"] + [(None, "s")] * any(c[1] == "s" for c in cards) + [(None, "h")] * 4 + \
        [c for c in cards if c[1] == "p"]
    game, bot = make(tmp_path, {"size": size, "army": army}, preset={"home": pid}, loot={"leave_early": False})
    bot.ui = game.sp.ui
    siege = next((u for u in preset["army"] if u in presets.SIEGES), None)
    game.start_base()
    game.level = 0
    assert bool(game.bar_room()) == (size != (1920, 1080) or pid == "th17-main")
    if siege:
        game.slid = game.bar_room()
        know_siege(game, bot, siege)
        game.slid = 0
    battle.drop_army(bot, preset)
    assert [c for c in game.cards if c[0]] == [], (game.cards, bot.drop.cards)
    battle.watch(bot, dict(game.first), bot.clock.time(), preset)
    assert bot.stats["heroes"] == 4 and game.abilities >= 4 and game.used_kinds == {"h"}


def test_quit_question_with_an_unread_title(tmp_path, monkeypatch):
    game, bot = make(tmp_path)
    find = Screen.says
    monkeypatch.setattr(Screen, "says", lambda self, *w: False if "confirm exit" in w else find(self, *w))
    bot.back()
    assert game.popups == ["exit"]
    bot.go_village()
    assert game.quits == 0 and not game.popups

"""Battles that hang, end early or cannot be read."""

import os

import cv2
import numpy as np
import pytest

from cocmacro import battle, presets, recipes, vision, walls
from cocmacro.bot import Fatal, Stopped, Stuck
from cocmacro.vision import Screen
from test_macro import load, make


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


@pytest.mark.parametrize("picture", ["elixir_cart", "elixir_cart_2"])
def test_elixir_cart_under_a_cut_off_red_bubble(picture):
    """All the way out the cart is at the top edge, and its bubble is cut off. It is red when the storage is full.
    With little in it the cart itself looks different."""
    from cocmacro.vision import KNOWN
    noise = np.random.default_rng(1).integers(0, 40, (900, 1600, 3))
    img = (noise + (40, 90, 60)).astype(np.uint8)
    assert vision.find_known("elixir_cart", vision.Screen(img)) is None
    cart = cv2.imread(os.path.join(KNOWN, picture + ".png"), -1)
    h, w = cart.shape[:2]
    img[22:22 + h, 900:900 + w][cart[..., 3] > 127] = cart[..., :3][cart[..., 3] > 127]
    img[0:24, 900:900 + w] = (30, 40, 200)
    x, y = vision.find_known("elixir_cart", vision.Screen(img))
    assert abs(x - 900 - w / 2) < 15 and abs(y - 22 - h / 2) < 15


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
    try:
        battle.drop_army(bot, bot.preset_of("home")) if where == "home" else battle.drop_builder(bot, 1)
    except (Stuck, Stopped):
        pass
    assert village and len(hits) <= 16, f"{len(hits)} taps in the village"      # it looks every few seconds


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
    game.siege, game.level = "Battle Blimp", 0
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
    game.start_base()
    game.level = 0
    assert bool(game.bar_room()) == (size != (1920, 1080) or pid == "th17-main")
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


WRONG = [(30, "t"), (2, "t"), (None, "s"), (None, "h"), (2, "p")]
OTHER = [(7, "t"), (9, "t"), (4, "t"), (5, "p"), (1, "p")]


def untouched(game, saved):
    """Nothing was paid, removed or overwritten."""
    assert not (game.gems_spent or game.obstacles_removed or game.quits or game.ranked_started or game.overwritten)
    assert all(game.saved[k] == v for k, v in saved.items())


@pytest.mark.parametrize("size", [(1600, 900), (1594, 900, 1.18)])
@pytest.mark.parametrize("flow", ["use", "save", "open"])
def test_loads_the_army_into_the_game_by_itself(tmp_path, flow, size):
    """None of the saved armies is right: it comes in through its link, once."""
    game, bot = make(tmp_path, {"size": size}, stop=lambda g, b: g.attacks >= 2, walls={"home": False})
    old = {"Main": WRONG, "Army 2": OTHER, "Army 3": OTHER}
    game.link_army, game.link_flow, game.saved, game.army = game.army, flow, dict(old), WRONG
    with pytest.raises(Stopped):
        bot.run()
    assert len(game.links) == 1 and game.army == game.link_army
    assert game.saved["Sakura 1"] == game.army and len(game.saved) <= 5       # saved under its own name
    untouched(game, old)


def test_a_hero_card_is_tapped_above_its_button(tmp_path, monkeypatch):
    """On a real PC the Grand Warden was switched between air and ground: a picked card is raised, and so is its button."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18)}, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    once = battle.Drop.select
    monkeypatch.setattr(battle.Drop, "select", lambda d, card: (once(d, card), once(d, card)))      # like after a drop on a bad spot
    with pytest.raises(Stopped):
        bot.run()
    assert len(game.deployed) > 10 and game.switched == 0


def test_a_hero_that_is_picked_already_is_dropped(tmp_path, monkeypatch):
    """Seen on a real PC: the game picks the next card by itself, and a tap on it then opens "Change Troops", again and again."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18)}, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    game.next_card, left, end = True, [], battle.drop_army
    monkeypatch.setattr(battle, "drop_army", lambda b, p: (end(b, p), left.extend(c for c in game.cards if c[1] in "hs" and c[0])))
    with pytest.raises(Stopped):
        bot.run()
    assert 0 < game.menus <= 4 and not left and not game.change and game.switched == 0 and bot.stats["restarts"] == 0


def test_a_hero_whose_button_was_hit_is_still_dropped(tmp_path, monkeypatch):
    """The button looks different after it was pressed, and that was taken for a hero that is out."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18)}, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    game.mode_buttons, spot, hit, left = True, battle.Drop.spot, set(), []

    def low(d, card):
        x, y = spot(d, card)
        if card["kind"] == "hero" and card["x"] not in hit:
            hit.add(card["x"])
            return x, d.space.y(1045)
        return x, y
    monkeypatch.setattr(battle.Drop, "spot", low)
    end = battle.drop_army
    monkeypatch.setattr(battle, "drop_army", lambda b, p: (end(b, p), left.extend(c for c in game.cards if c[1] in "hs" and c[0])))
    with pytest.raises(Stopped):
        bot.run()
    assert hit and game.switched == len(hit) and not left


def test_a_locked_place_for_an_army_is_not_pressed(tmp_path):
    """Seen on a real PC: below the empty place was a dark one, and its button was pressed for a minute."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18)}, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    old = {"Main": WRONG, "Army 2": OTHER}
    game.link_army, game.link_flow, game.saved, game.army, game.locked_slot = game.army, "save", dict(old), WRONG, True
    with pytest.raises(Stopped):
        bot.run()
    assert game.army == game.link_army and len(game.links) == 1 and bot.stats["restarts"] == 0
    untouched(game, old)


@pytest.mark.parametrize("bad", [1, 99])
def test_a_saved_army_that_was_just_loaded_is_not_imported_again(tmp_path, monkeypatch, bad):
    """The right saved army was loaded, but one number on the army screen was not read."""
    game, bot = make(tmp_path, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    right, game.army = game.army, WRONG
    game.link_army, game.saved = right, {"Army 1": right, "Army 2": OTHER}
    old, left, read = dict(game.saved), [bad], recipes.loaded

    def poor(sc):
        troops, spells = read(sc)
        if game.loaded == "Army 1" and left[0] and bot.want:
            left[0] -= 1
            return troops, spells[:-1]
        return troops, spells
    monkeypatch.setattr(recipes, "loaded", poor)
    with pytest.raises(Stopped):
        bot.run()
    assert game.army == right and game.links == [] and game.saved == old and left[0] < bad


def test_army_link_that_does_nothing_stops_soon(tmp_path):
    game, bot = make(tmp_path, walls={"home": False})
    game.army, game.saved = WRONG, {}
    begin = game.clock.time()
    with pytest.raises(Fatal, match="none of the armies"):
        bot.run()
    assert game.clock.time() - begin < 600 and game.deployed == []


@pytest.mark.parametrize("size", [(1600, 900), (1594, 900, 1.18), (1280, 720), (1920, 1080)])
def test_finds_the_right_saved_army_in_any_slot(tmp_path, size):
    """Nothing is called Main. The right one is the fourth, past the edge of the list."""
    game, bot = make(tmp_path, {"size": size}, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    right = game.army
    game.army, old = WRONG, {"Army 1": WRONG, "Army 2": OTHER, "War": OTHER[1:], "Army 4": right, "Army 5": OTHER}
    game.saved = dict(old)
    with pytest.raises(Stopped):
        bot.run()
    assert game.loaded == "Army 4" and game.links == []
    untouched(game, old)


def test_the_name_decides_between_equal_armies(tmp_path):
    game, bot = make(tmp_path)
    right, game.army = game.army, WRONG
    game.saved = {"Army 1": right, "Army 2": right, "Army 3": OTHER, "Army 4": right}
    for name in ("army 4", "Army 2"):
        bot.cfg["armies"]["main"], bot.want, game.army = name, "main", WRONG
        bot.ui = game.sp.ui
        load(game, bot)
        assert game.loaded.lower() == name.lower()


def test_an_army_without_heroes_gets_them(tmp_path):
    """The right army is loaded, but its hero places are empty."""
    game, bot = make(tmp_path, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    game.link_army, game.link_flow, game.team = game.army, "open", 0
    with pytest.raises(Stopped):
        bot.run()
    assert game.team == 4 and len(game.links) == 1 and "=h1" in game.links[0]


def test_an_army_that_only_looks_like_the_chosen_one_is_replaced(tmp_path):
    """13 Dragons and 2 Healers were taken for 15 Dragons and 2 Balloons, so the chosen army was never loaded."""
    game, bot = make(tmp_path, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    right = game.army
    near = [(max(1, n - n // 6), k) if n else (n, k) for n, k in right]
    assert near != right
    game.link_army, game.link_flow, game.army, game.saved = right, "open", near, {"Army 1": near}
    with pytest.raises(Stopped):
        bot.run()
    assert game.army == right and len(game.links) == 1
    untouched(game, {"Army 1": near})


def test_the_imported_army_is_used_when_the_game_only_saves_it(tmp_path):
    """The link ends on the Saved Recipes list. The new army is the last one there, and the game is not restarted."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18)}, stop=lambda g, b: g.attacks >= 1, walls={"home": False})
    right = game.army
    near = [(max(1, n - n // 6), k) if n else (n, k) for n, k in right]
    game.link_army, game.link_flow, game.army = right, "save", near
    game.saved = {"Army 1": near, "Army 2": OTHER, "Army 3": near, "Army 4": OTHER, "Army 5": near}
    old = dict(game.saved)
    with pytest.raises(Stopped):
        bot.run()
    assert game.army == right and len(game.links) == 1 and bot.stats["restarts"] == 0
    untouched(game, old)


def test_a_wrong_army_is_never_used_for_a_search(tmp_path):
    """The link brings nothing: it stops before a base is searched, although the loaded army is nearly the right one."""
    game, bot = make(tmp_path, walls={"home": False})
    game.army = [(max(1, n - n // 6), k) if n else (n, k) for n, k in game.army]
    game.saved = {"Army 1": game.army}
    with pytest.raises(Fatal, match="none of the armies"):
        bot.run()
    assert game.attacks == 0 and bot.stats["searches"] == 0


def test_another_army_after_the_first_attack_is_noticed(tmp_path):
    game, bot = make(tmp_path, stop=lambda g, b: g.attacks >= 2, walls={"home": False})
    right, done = game.army, []
    game.saved = {"Mine": right, "War": OTHER}
    attack = battle.home_attack

    def after(b, preset):
        if len(done) == 1:
            game.army = OTHER                            # someone picked another one in the game
        done.append(1)
        return attack(b, preset)
    battle.home_attack = after
    try:
        with pytest.raises(Stopped):
            bot.run()
    finally:
        battle.home_attack = attack
    assert game.army == right and game.loaded == "Mine"


def test_armies_have_heroes():
    for p in presets.all_presets({}):
        if p["village"] == "home" and p["level"] >= 4:
            assert p["team"] and "=h" in p["link"], p["id"]
    p = presets.get({}, "th16-dragons", {"home": ["Archer Queen"], "builder": []})
    assert len(p["team"]) == 4 and "Archer Queen" not in p["team"] and "=h1" not in p["link"]


@pytest.mark.parametrize("size", [(1600, 900), (1594, 900, 1.18)])
def test_loot_event_beside_the_numbers(tmp_path, size):
    """A cupcake and "2x" stand behind each number while a loot event runs."""
    game, bot = make(tmp_path, {"size": size})
    game.start_base()
    want, game.event = battle.read_loot(bot.shot()), True
    assert len(want) == 3 and battle.read_loot(bot.shot()) == want


def test_green_troop_that_was_refused_still_waits(tmp_path):
    """The Baby Dragon's green picture was taken for a health bar, so a refused one counted as placed."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18), "place": "builder"})
    bot.ui, game.camps = 1.18, "tttt"
    game.start_base()
    sc = bot.shot()
    x, s = sc.cards()[1], sc.space.s
    before = battle._art(sc, x)
    sc.img[sc.space.y(948):sc.space.y(975), int(x - 45 * s):int(x + 45 * s)] = (70, 190, 90)
    assert sc.health_bar(x) and not battle._came_out(before, sc, x) and x in battle.still_there(bot, sc)


@pytest.mark.parametrize("ui", [1.12, 1.18, 1.25])
def test_waiting_builder_cards_are_found_even_when_counted_as_out(tmp_path, monkeypatch, ui):
    """Seen in a real game: two troops were refused, but the macro was sure that all four were out and left them on the bar."""
    game, bot = make(tmp_path, {"size": (1594, 900, 1.18), "place": "builder"})
    bot.ui, game.camps = 1.18, "tttt"
    game.start_base()
    xs = bot.shot().cards()
    game.cards[1][0] = game.cards[3][0] = 0
    bot.ui, bot.bb_down = ui, list(xs)
    sc = bot.shot()
    monkeypatch.setattr(Screen, "cards", lambda sc: xs[1:3])                 # raised and picked cards are often missed
    assert battle.still_there(bot, sc) == [xs[0], xs[2]]
    bot.bb_slots = xs
    monkeypatch.setattr(Screen, "cards", lambda sc: [])
    assert battle.still_there(bot, sc) == [xs[0], xs[2]]


def test_clan_castle_can_be_kept(tmp_path):
    for keep in (False, True):
        game, bot = make(tmp_path / str(keep), drop_siege=not keep)
        game.start_base()
        game.level = 0
        battle.drop_army(bot, presets.get({}, "th12-main"))
        assert [c[1] for c in game.cards if c[0]] == (["s"] if keep else [])


def test_simple_attack_still_drops_everything(tmp_path):
    game, bot = make(tmp_path, simple=True)
    game.start_base()
    game.level = 0
    battle.drop_army(bot, presets.get({}, "th12-main"))
    assert not [c for c in game.cards if c[0]]


@pytest.mark.parametrize("prices,gold,elixir,want", [
    ([(240_000, 9), (400_000, 20)], 300_000, 4_800_000, {"elixir": 12}),       # level 7 walls take elixir
    ([(150_000, 9), (240_000, 20)], 300_000, 4_800_000, {}),                   # lower ones never do
    ([(150_000, 9), (400_000, 20)], 4_700_000, 4_800_000, {"gold": 9, "elixir": 12})])
def test_builder_base_walls_take_elixir_from_level_7(tmp_path, prices, gold, elixir, want):
    game, bot = make(tmp_path, {"size": (1600, 900, 1.18), "place": "builder", "bars": True, "walls": prices}, mode="builder")
    game.cap, bot.ui = 5_000_000, 1.18
    game.res["builder"].update(gold=gold, elixir=elixir)
    bot.go_village()
    done = walls.upgrade(bot, "builder", bot.resources("builder"))
    left = game.res["builder"]
    assert done == game.walls_done and (elixir - left["elixir"]) // 400_000 == want.get("elixir", 0)
    assert done >= sum(want.values()) and ("gold" in want or left["gold"] == gold)
    lists, one_batch = [], walls.one_batch
    if not want:                                         # not opened again after every attack
        walls.one_batch = lambda *a: lists.append(a) or one_batch(*a)
        try:
            bot.go_village()
            walls.upgrade(bot, "builder", bot.resources("builder"))
        finally:
            walls.one_batch = one_batch
    assert not lists and game.gems_spent == 0


@pytest.mark.parametrize("gold,elixir", [(4_800_000, 300_000), (300_000, 4_800_000)])
def test_last_wall_of_a_level_has_its_own_window(tmp_path, gold, elixir):
    """Seen in a real game: a single wall asks "Upgrade to level 7?" with the price on a green button."""
    game, bot = make(tmp_path, {"size": (1600, 900, 1.18), "place": "builder", "bars": True, "walls": [(400_000, 1), (1_000_000, 0)]}, mode="builder")
    game.cap, bot.ui = 5_000_000, 1.18
    game.res["builder"].update(gold=gold, elixir=elixir)
    bot.go_village()
    assert walls.upgrade(bot, "builder", bot.resources("builder")) == game.walls_done == 1
    assert sum(game.res["builder"].values()) == gold + elixir - 400_000 and game.gems_spent == 0


def test_elixir_cart_is_checked_every_10_attacks(tmp_path, monkeypatch):
    game, bot = make(tmp_path, {"place": "builder"}, mode="builder", walls={"builder": False})
    bot.next_collect = {"builder": bot.clock.time() + 7 * 3600}
    looks, attacks = [], []
    monkeypatch.setattr(battle, "builder_attack", lambda *a: attacks.append(1) or {"gold": 50_000})
    bot.use_extra = lambda name, button: looks.append((len(attacks), name))
    bot.time_left, bot.full_hits = lambda: 9999, 0
    for _ in range(21):
        bot.round("builder")
    assert looks == [(10, "elixir_cart"), (20, "elixir_cart")]


@pytest.mark.parametrize("ui", [1.10, 1.16, 1.18, 1.25])
def test_dragons_after_the_hero(tmp_path, ui):
    """Seen in a real game with a size of 1.16: only the hero's card was found. Once out, its card looked like a
    waiting one, so it was pressed again and again while six Baby Dragons stayed on the bar."""
    game, bot = make(tmp_path, {"size": (1600, 900, 1.18), "place": "builder"})
    game.real_bar, game.camps = True, "htttttt"
    bot.ui, bot.sizes = ui, {"window": (1600, 900), "seen": [ui]}           # measured in the village, so it stays
    game.start_base()
    hero = battle.drop_builder(bot, 1)
    assert abs(hero - game.card_x(0)) < 20
    assert [o[0] for o in game.order] == list(range(7)) and game.abilities == 0
    assert battle.still_there(bot, bot.shot()) == []


def test_whole_builder_battle_at_hall_10(tmp_path, monkeypatch):
    game, bot = make(tmp_path, {"size": (1600, 900, 1.18), "place": "builder"})
    game.real_bar, game.camps, game.second = True, "htttttt", "ttxtxtoo"
    bot.ui, bot.sizes = 1.16, {"window": (1600, 900), "seen": [1.16]}
    game.start_base()
    drops, drop = [], battle.drop_builder
    monkeypatch.setattr(battle, "drop_builder", lambda *a: drops.append(a[1]) or drop(*a))
    battle.builder_attack(bot, presets.get({}, "bh10-babies"))
    assert game.stage == 2 and game.landed_1 == 7 and drops == [1, 2], "the hero that survived was pressed again"
    assert not [c for c in game.cards if c[0] > 0 and c[1] != "x"]


@pytest.mark.parametrize("glide", [0, 0.9])
def test_walls_in_the_middle_of_the_list(tmp_path, glide):
    """Seen in a real game: the list was always read to its end, and walls that were not there were not picked."""
    game, bot = make(tmp_path, {"size": (1600, 900, 1.18), "place": "builder", "walls": [(150_000, 128), (240_000, 51)]}, mode="builder")
    game.glide, game.deaf, bot.ui = glide, bool(glide), 1.18
    game.res["builder"].update(gold=556_028, elixir=938_704)
    swipes, real = [], game.swipe
    game.swipe = lambda a, b, ms=0: (swipes.append(a), real(a, b, ms))
    bot.go_village()
    assert walls.upgrade(bot, "builder", bot.resources("builder")) == game.walls_done == 3
    assert len(swipes) <= 4, "the rest of the list was read for nothing"


def test_no_walls_at_a_tenth_of_the_storage(tmp_path):
    """Seen in a real game: the nearly empty bar could not be measured, so 200 000 gold counted as enough."""
    game, bot = make(tmp_path, {"size": (1600, 900, 1.18), "place": "builder", "bars": True, "walls": [(150_000, 128), (240_000, 51)]}, mode="builder")
    game.cap, bot.ui = 5_000_000, 1.18
    for gold, want in ((556_028, 0), (4_700_000, 20)):
        game.res["builder"].update(gold=gold, elixir=938_704)
        bot.go_village()
        res = bot.resources("builder")
        assert walls.upgrade(bot, "builder", res) >= want and bool(game.walls_done) == bool(want)


@pytest.mark.parametrize("where", ["home", "builder"])
def test_search_that_finds_nothing_is_cancelled(tmp_path, where):
    """Seen in a real game: "Searching for opponents..." stayed for three minutes."""
    game, bot = make(tmp_path, {"place": where}, lambda g, b: b.stats["attacks"] >= 1, mode=where, walls={where: False})
    game.hang = 2
    with pytest.raises(Stopped):
        bot.run()
    assert len(game.cancelled) == 2 and all(55 < s < 75 for s in game.cancelled), game.cancelled
    assert bot.stats["attacks"] == 1 and bot.stats["restarts"] == 0 and game.gems_spent == 0


def test_next_that_finds_nothing_is_cancelled(tmp_path):
    game, bot = make(tmp_path, {}, lambda g, b: b.stats["attacks"] >= 1, walls={"home": False})
    real = game.start_clouds
    game.start_clouds = lambda: (setattr(game, "hang", 0 if game.cancelled else 1), real())
    with pytest.raises(Stopped):
        bot.run()
    assert len(game.cancelled) == 1 and bot.stats["restarts"] == 0


def test_search_that_never_finds_anything_restarts_the_game(tmp_path):
    game, bot = make(tmp_path, {"place": "builder"}, lambda g, b: b.stats["restarts"] >= 1, mode="builder", walls={"builder": False})
    game.hang = 99
    with pytest.raises(Stopped):
        bot.run()
    assert len(game.cancelled) == 5

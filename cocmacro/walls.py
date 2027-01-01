"""Wall upgrades with gold or elixir, in the Builder Base with elixir only from level 7 on. Gems and Wall Rings are never used.

Build panel -> cheapest wall row -> Upgrade More -> pick how many -> Upgrade -> the game asks
"... for 40000 Gold?". Okay is pressed only when that question names the right resource and an
amount inside the budget.
"""

import re

import cv2
import numpy as np

from .screens import classify
from .vision import to_number

MAX_PAGES = 16
BB_GOLD_ONLY = 240_000                                   # Builder Base walls up to level 6 cost this much at most, and only gold
FAIL_PAUSE = 900                                         # seconds until a wall that failed twice is tried again
MATCH_GOLD = 20_000                                     # stays for searching: every search costs a little gold
TAB = {"home": (1542, 1010), "builder": (1530, 1010)}      # the list starts at 1489, and left of it is the Magic Items bag


def budget(cfg, where, res):
    """What walls may cost."""
    w, out = cfg["walls"], {}
    for r in ("gold", "elixir"):
        if where == "builder" or w["pay"] in (r, "both"):
            keep = max(w["keep_" + r], MATCH_GOLD) if where == "home" and r == "gold" else w["keep_" + r]
            out[r] = max(0, res.get(r, 0) - keep)
    return out


def takes(where, r, price):
    """Can a wall with this price be paid with this resource?"""
    return where == "home" or r == "gold" or price > BB_GOLD_ONLY


def wall_rows(sc):
    """[(price, how many, y)] for the wall rows visible in the Build panel."""
    lines = sc.region(sc.space.box(1410, 70, 505, 890, "r"), max(1.0, 1080 / sc.h))
    s, out = sc.space.s, []
    for t in lines:
        k = t.key
        if not re.match(r"wa[l1i]{2}($|x|\d)", k) or "wreck" in k:
            continue
        m = re.search(r"[x×]\s*(\d+)", t.raw)
        # the price is next to the name or up to 27 below it. The next row starts 74 further down.
        nums = [(n.x, n.raw) for n in lines if n is not t and -20 * s < n.cy - t.cy < 42 * s and n.x > t.x + t.w - 5
                and to_number(n.raw) is not None]
        price = to_number("".join(raw for _, raw in sorted(nums)))
        if price and price >= 1000:
            out.append((price, int(m.group(1)) if m else 1, t.cy))
    return sorted(out)


def parse_question(text):
    """'... selected Walls for 40 000 Gold?' -> (40000, 'gold'). The Builder Base says Builder Gold."""
    m = re.search(r"for\s*([\d\s,.OoIl]+?)\s*(?:bu\w{2,4}er\s*)?(gold|elixir|gem|wall ?ring)", text, re.I)
    if not m:
        return None, None
    return to_number(m.group(1)), m.group(2).lower()


def level_window(sc):
    """(price, 'gold' or 'elixir', its button) in the window "Upgrade to level 7?" of a single wall, or None."""
    if not sc.says("upgrade to level") or not any(t.key in ("wall", "walls") for t in sc.texts):
        return None
    for t in sc.texts:
        price = to_number(t.raw)
        if price and price >= 1000 and 0.38 * sc.w < t.cx < 0.62 * sc.w and t.cy > 0.7 * sc.h:
            r = sc.price_colour((t.x + t.w, t.y - t.h // 2, t.x + t.w + 3 * t.h, t.y + t.h * 3 // 2), ("gold", "elixir"))
            return (price, r, t) if r else None          # the coin is right of the number
    return None


def upgrade(bot, where, res):
    """Upgrades as many walls as the budget allows. Returns how many."""
    cfg = bot.cfg["walls"]
    money = budget(bot.cfg, where, res)
    if not money or max(money.values()) <= 0:
        return 0
    sc = bot.recent()
    # Waits for a nearly full storage. Where the bar cannot be read, for a set amount instead.
    ready, full = set(), {}
    for i, r in enumerate(("gold", "elixir")):
        if r not in money:
            continue
        cap, share = bot.cfg["full"][where][r], sc.storage_share(i)
        if share is None and cap:
            share = res.get(r, 0) / cap
        full[r] = share or 0
        if share >= cfg["start_at"] / 100 if share is not None else money[r] >= cfg["min_spend_" + where]:
            ready.add(r)

    def too_dear():
        """The cheapest wall that each one can pay costs more, as seen last time."""
        return all(m < bot.wall_low.get((where, r), 0) for r, m in money.items())
    money = {r: m for r, m in money.items() if r in ready}   # the other storage keeps filling up
    if not money or too_dear():
        return 0
    if classify(sc) != "village":
        return 0
    if bot.free_builders(sc) == 0:
        bot.do("No free builder for walls")
        return 0
    bot.do("Upgrading walls")
    done, failed = 0, set()
    for _ in range(6):
        n, spent, r, price = one_batch(bot, where, money, failed, full)
        if n:
            done += n
            money[r] -= spent
            bot.stats["walls"] += n
            bot.log.info("Upgraded %d wall%s for %s %s", n, "" if n == 1 else "s", f"{spent:,}", r)
        elif r is None:
            break
        elif not bot.wall_single:                        # else: too many were picked, so one alone is tried next
            failed.add((price, r))                       # after two times: not again for a while
            bot.wall_fails[(price, r)] = (bot.wall_fails.get((price, r), (0, 0))[0] + 1, bot.clock.time())
        bot.go_village()
        if n and too_dear():
            break
        if not n:                                        # it can have been paid after all: count again
            money = {r: m for r, m in budget(bot.cfg, where, bot.resources(where)).items() if r in ready}
    return done


def _scroll(bot, sc, pages):
    a, b = sc.space.pt(1650, 780), sc.space.pt(1650, 330)
    for _ in range(abs(pages)):
        bot.dev.swipe(*((a, b) if pages > 0 else (b, a)), 700 if pages > 0 else 200)
        bot.sleep(0.5 if pages > 0 else 0.3)


def _next(bot, sc):
    """Scrolls the list on. A list that slides on by itself can skip rows, so one of the last rows seen must still be
    there. Only the list itself is compared (it starts at 1489): the village next to it stays where it is."""
    rows = [sc.patch(sc.space.box(1500, y, 300, 110, "r")) for y in (620, 540, 460)]
    _scroll(bot, sc, 1)
    sc = bot.shot()
    for _ in range(3):
        part = sc.patch(sc.space.box(1495, 60, 310, 830, "r"))
        if any(row.std() < 8 or float(cv2.matchTemplate(part, row, cv2.TM_CCOEFF_NORMED).max()) > 0.8 for row in rows):
            break
        a, b = sc.space.pt(1650, 400), sc.space.pt(1650, 600)
        bot.dev.swipe(a, b, 700)
        bot.sleep(0.5)
        sc = bot.shot()
    return sc


def _right_tab(sc):
    """The title of the list says Buildings & Heroes."""
    return any("building" in t.key or "heroes" in t.key for t in sc.region(sc.space.box(1480, 0, 440, 64, "r"), max(1.0, 1080 / sc.h)))


def _area(sc):
    """Where the buttons of a selected wall are: low on the screen, next to the Build list. They are in one row or in
    two, and further left while the list is open."""
    return 0, int(sc.h * 0.55), sc.space.x(1485, "r"), sc.h


def _closer(sc):
    """Reads that part again, bigger: small words get lost when a whole screen is read."""
    sc.add(sc.region(_area(sc), max(1.5, 1620 / sc.h)))
    return sc


def _buttons(sc, word):
    x0, y0, x1, y1 = _area(sc)
    return [t for t in sc.texts if t.key == word and x0 <= t.cx <= x1 and y0 <= t.cy <= y1]


def _under(sc, t, word):
    """The second line of a button's name."""
    return next((u for u in _buttons(sc, word) if abs(u.cx - t.cx) < 45 * sc.space.s and 0 < u.cy - t.cy < 50 * sc.space.s), None)


def _more(sc):
    return next((t for t in _buttons(sc, "upgrademore")), None) or \
        next((u for t in _buttons(sc, "upgrade") if (u := _under(sc, t, "more"))), None)


def _adds(sc):
    return _buttons(sc, "addwall") + [t for t in _buttons(sc, "add") if _under(sc, t, "wall")]


def _picked(sc):
    """How many walls are picked: the title over the buttons says "Wall (Level 4) x 3"."""
    found = re.search(r"wall\s*\(.*?\)\s*[x×]\s*(\d+)", " ".join(t.raw for t in _closer(sc).texts), re.I)
    return int(found.group(1)) if found else 0


def _steady(bot):
    """The number of picked walls once it stands still: the game counts quick taps late. 0 = not readable."""
    last = None
    for _ in range(8):
        now = _picked(bot.shot())
        if not now or now == last:
            break
        last = now
        bot.sleep(0.4)
    return now


def _ten(sc, t):
    """This Add Wall button adds ten at once: its picture says +10."""
    s = sc.space.s
    return any("10" in u.raw.replace("O", "0").replace("o", "0") for u in
               sc.region((max(0, int(t.cx - 70 * s)), int(t.y - 75 * s), int(t.cx + 75 * s), int(t.y - 3 * s)), max(1.5, 1620 / sc.h)))


def one_batch(bot, where, money, failed, full):
    """The fuller storage pays first. (walls upgraded, spent, resource, price). resource None = no wall can be paid."""
    from .bot import BUILD_BUTTON
    none = (0, 0, None, 0)
    bot.tap_ref(*BUILD_BUTTON)
    bot.sleep(0.5)                                       # it slides in
    sc = bot.look(_right_tab, 1)
    if not _right_tab(sc):                               # it opens on the tab that was used last
        bot.tap_ref(*TAB[where])
        sc = bot.look(_right_tab, 1.5)
    if not _right_tab(sc) or classify(sc) not in ("build_panel", "window"):
        bot.log.info("The Build list did not open, so no walls this time")
        bot.save_shot("build-list")
        return none
    failed = failed | {k for k, (n, at) in bot.wall_fails.items() if n >= 2 and bot.clock.time() - at < FAIL_PAUSE}

    def payer(price):
        """What pays for it, the fuller storage first, or None."""
        return next((r for r in sorted(money, key=lambda r: (-full.get(r, 0), -money[r])) if
                     money[r] >= price and takes(where, r, price) and (price, r) not in failed), None)

    def here(sc, end):
        """The cheapest wall on this screen that can be paid. The Builder Base lists all walls together, so once
        something else follows below them there is no need to read on."""
        rows = wall_rows(sc)
        pays = [row for row in rows if payer(row[0])]
        under = where == "builder" and max((y for _, _, y in rows), default=0) + 76 * sc.space.s < sc.space.y(800)
        if not pays:
            return None
        price, r = pays[0][0], payer(pays[0][0])
        known = price <= bot.wall_low.get((where, r), 0)     # the whole list was read before: nothing is cheaper
        return (*pays[0], r) if known or price == best(end) or under else None

    def best(end):
        """The cheapest one in the whole list, once all of it was read."""
        return min((p for p in found if payer(p)), default=None) if end else None
    found, seen, pick, back, still, pages, end = [], None, None, 0, 0, [], False
    for _ in range(MAX_PAGES):
        look = sc.patch(sc.space.box(1495, 70, 420, 800, "r"))
        still = still + 1 if seen is not None and float(np.abs(look.astype(int) - seen).mean()) < 2 else 0
        end = still > 1 or still == 1 and bool(found)    # the list did not move. Without any wall that counts twice only
        pages.append(sc)
        found += [price for price, _, _ in wall_rows(sc)]
        pick = here(sc, end)
        if pick or end:
            break
        seen = look
        sc = _next(bot, sc)
    while not pick and best(True) and back < MAX_PAGES:  # further up, so the list is read again on the way back
        _scroll(bot, sc, -1)
        sc, back = bot.shot(), back + 1
        pick = here(sc, True)
    if pick and seen is not None:                        # it may still have been sliding
        sc = bot.shot()
        pick = next(((*row, pick[3]) for row in wall_rows(sc) if row[0] == pick[0]), None)
    bot.no_walls[where] = 0 if found or not end else bot.no_walls.get(where, 0) + 1
    if not found:
        bot.log.info("No walls to upgrade were found in the Build list (%d screens read).%s", len(pages), " Trying again later, because its end was "
                     "not reached." if not end else " Walls are skipped from now on." if bot.walls_done(where) else "")
        for i, page in enumerate(pages[-6:]):
            bot.save_shot(f"no-walls-{i + 1}", page)
        return none
    lows = {r: min((p for p in found if takes(where, r, p)), default=float("inf")) for r in ("gold", "elixir")}
    bot.wall_low.update({(where, r): low for r, low in lows.items()})
    if not pick:
        low = min(lows[r] for r in money)
        if any(m >= lows[r] for r, m in money.items()):
            bot.log.info("There is enough for a wall (%s), but upgrading it did not work, so walls are left out for now", f"{low:,}")
            bot.save_shot("wall-list")
        elif low == float("inf"):
            bot.log.info("Elixir only pays for walls from level 7 on, and there are none to upgrade yet")
        else:
            bot.log.info("No wall that can be paid right now. The cheapest costs %s, and there is %s to spend.", f"{low:,}",
                         " and ".join(f"{m:,} {r}" for r, m in money.items()))
        return none
    price, count, y, r = pick
    fail = (0, 0, r, price)
    bot.tap((sc.space.x(1600), y), closing=True)         # a row inside the panel, not the resource list
    sc = bot.look(lambda now: _more(now), 1.5)
    more = _more(sc) or _more(_closer(sc))
    if not more:
        bot.log.info("Could not find the Upgrade More button of the wall for %s, so it is skipped", f"{price:,}")
        bot.save_shot("wall-buttons")
        return fail
    s = sc.space.s
    spot = (more.cx, int(more.y - 45 * s))
    bot.tap(spot)
    bot.sleep(0.6)
    want = 1 if bot.wall_single else max(1, min(count, money[r] // price, bot.cfg["walls"]["max_batch"]))
    bot.wall_single = False
    if want > 1:
        sc = bot.shot()
        adds = [t for t in _adds(sc) or _adds(_closer(sc)) if not _ten(sc, t)]
        bot.save_shot("wall-add")
        if adds:
            t = min(adds, key=lambda t: abs(t.cx - spot[0]) + abs(t.cy - spot[1]))
            for _ in range(want - 1):
                bot.tap((t.cx, int(t.y - 25 * s)))
                bot.sleep(0.3)
            for _ in range(3):                           # the game misses some of them, so the title is checked
                now = _steady(bot)
                if not now or now >= want:
                    break
                for _ in range(want - now):
                    bot.tap((t.cx, int(t.y - 25 * s)))
                    bot.sleep(0.3)
        else:                                            # never blindly: something else could be there
            bot.log.info("Could not find the Add Wall button, so only one wall at a time")
    bot.sleep(0.4)
    sc = bot.shot()

    def pay_button(sc):
        return next((t for t in _buttons(sc, "upgrade") if not _under(sc, t, "more") and sc.price_colour(
            (int(t.cx - 70 * s), int(t.y - 95 * s), int(t.cx + 75 * s), int(t.y - 45 * s)), ("gold", "elixir")) == r), None)
    button = pay_button(sc) or pay_button(_closer(sc))
    if not button:
        bot.log.info("No %s button for these walls", r)
        bot.save_shot("wall-buttons")
        return fail
    bot.tap((button.cx, int(button.y - 25 * s)))
    sc = bot.look(lambda now: classify(now) == "wall_question" or now.says("upgrade to level"), 2)
    one = level_window(sc)
    if one and one[:2] == (price, r) and price <= money[r]:      # a single wall can get this window instead of the question
        bot.tap_text(one[2])
        sc = bot.look(lambda now: not now.says("upgrade to level"), 2)
        if not sc.says("upgrade to level") and classify(sc) != "gem_offer":
            return 1, price, r, price
    amount, named = parse_question(" ".join(t.raw for t in sc.texts))
    if classify(sc) == "wall_question" and named == r and amount and amount <= money[r]:
        bot.tap_text(sc.find("Okay"))
        sc = bot.look(lambda now: classify(now) != "wall_question", 2)
        if classify(sc) in ("gem_offer", "wall_question"):
            bot.handle(classify(sc), sc)
            return fail
        return max(1, round(amount / price)), amount, r, price
    bot.save_shot("wall-question")
    if want > 1 and amount and amount > money[r]:
        bot.wall_single = True
        bot.log.info("Too many walls were picked: %s %s instead of %s. Trying one wall.", f"{amount:,}", r, f"{want * price:,}")
    bot.close_window(sc)
    return fail

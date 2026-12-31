"""Wall upgrades with gold or elixir, in the Builder Base only with gold. Gems and Wall Rings are never used.

Build panel -> cheapest wall row -> Upgrade More -> pick how many -> Upgrade -> the game asks
"... for 40000 Gold?". Okay is pressed only when that question names the right resource and an
amount inside the budget.
"""

import re

import numpy as np

from .screens import classify
from .vision import to_number

MAX_PAGES = 12
TAB = {"home": (1468, 1010), "builder": (1530, 1010)}


def budget(cfg, where, res):
    """What walls may cost. Builder Base walls only take gold."""
    w = cfg["walls"]
    if where == "builder":
        return {"gold": max(0, res.get("gold", 0) - w["keep_gold"])}
    out = {}
    for r in ("gold", "elixir"):
        if w["pay"] in (r, "both"):
            out[r] = max(0, res.get(r, 0) - w["keep_" + r])
    return out


def wall_rows(sc):
    """[(price, how many, y)] for the wall rows visible in the Build panel."""
    lines = sc.region(sc.space.box(1410, 70, 505, 890, "r"), max(1.0, 1080 / sc.h))
    s, out = sc.space.s, []
    for t in lines:
        k = t.key
        if not re.match(r"wa[l1i]{2}($|x|\d)", k) or "wreck" in k:
            continue
        m = re.search(r"[x×]\s*(\d+)", t.raw)
        nums = [(n.x, n.raw) for n in lines if n is not t and abs(n.cy - t.cy) < 26 * s and n.x > t.x + t.w - 5]
        price = to_number("".join(raw for _, raw in sorted(nums)))
        if price and price >= 1000:
            out.append((price, int(m.group(1)) if m else 1, t.cy))
    return sorted(out)


def parse_question(text):
    """'... selected Walls for 40 000 Gold?' -> (40000, 'gold')."""
    m = re.search(r"for\s*([\d\s,.OoIl]+?)\s*(gold|elixir|gem|wall ?ring)", text, re.I)
    if not m:
        return None, None
    return to_number(m.group(1)), m.group(2).lower()


def upgrade(bot, where, res):
    """Upgrades as many walls as the budget allows. Returns how many."""
    cfg = bot.cfg["walls"]
    money = budget(bot.cfg, where, res)
    if not money or max(money.values()) <= 0:
        return 0
    sc = bot.recent()
    # Waits for a nearly full storage. Where the bar cannot be read, for a set amount instead.
    ready, full = False, {}
    for i, r in enumerate(("gold", "elixir")):
        if r not in money:
            continue
        cap, share = bot.cfg["full"][where][r], sc.storage_share(i)
        if share is None and cap:
            share = res.get(r, 0) / cap
        full[r] = share or 0
        ready |= share >= cfg["start_at"] / 100 if share is not None else money[r] >= cfg["min_spend_" + where]
    if not ready:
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
        else:
            failed.add((price, r))                       # after two times: not again in this run
            bot.wall_fails[(price, r)] = bot.wall_fails.get((price, r), 0) + 1
        bot.go_village()
        if not n:                                        # it can have been paid after all: count again
            money = budget(bot.cfg, where, bot.resources(where))
    return done


def _scroll(bot, sc, pages):
    a, b = sc.space.pt(1650, 780), sc.space.pt(1650, 330)
    for _ in range(abs(pages)):
        bot.dev.swipe(*((a, b) if pages > 0 else (b, a)), 700 if pages > 0 else 200)
        bot.sleep(0.5 if pages > 0 else 0.3)


def one_batch(bot, where, money, failed, full):
    """The fuller storage pays first. (walls upgraded, spent, resource, price). resource None = no wall can be paid."""
    from .bot import BUILD_BUTTON
    none = (0, 0, None, 0)
    bot.tap_ref(*BUILD_BUTTON)
    bot.sleep(0.5)
    bot.tap_ref(*TAB[where])
    bot.sleep(0.4)
    sc = bot.shot()
    if classify(sc) not in ("build_panel", "window"):
        bot.log.info("The Build list did not open, so no walls this time")
        bot.save_shot("build-list")
        return none
    found, seen, scrolled = [], None, 0                               # read the whole list: lowest walls first
    for page in range(MAX_PAGES):
        rows = wall_rows(sc)
        found += [(price, page) for price, _, _ in rows]
        look = sc.patch(sc.space.box(1410, 70, 505, 800, "r"))
        if seen is not None and float(np.abs(look.astype(int) - seen).mean()) < 2:
            break                                        # the list did not move: this is the end
        seen = look
        _scroll(bot, sc, 1)
        scrolled += 1
        sc = bot.shot()
    bot.no_walls[where] = 0 if found else bot.no_walls.get(where, 0) + 1
    if not found:
        bot.log.info("No walls to upgrade in the Build list, so they are probably all maxed.%s",
                     " Walls are skipped from now on." if bot.walls_done(where) else "")
        return none
    failed = failed | {k for k, n in bot.wall_fails.items() if n >= 2}
    pick = None
    for price, page in sorted(found):
        pay = [r for r in sorted(money, key=lambda r: (-full.get(r, 0), -money[r])) if money[r] >= price and (price, r) not in failed]
        if pay:
            _scroll(bot, sc, -min(MAX_PAGES, scrolled + 1))      # back to the top
            _scroll(bot, sc, page)
            sc = bot.shot()
            row = next((x for x in wall_rows(sc) if x[0] == price), None)
            if row:
                pick = (*row, pay[0])
            break
    if not pick:
        bot.log.info("No wall that can be paid right now. The cheapest costs %s.", f"{min(found)[0]:,}")
        return none
    price, count, y, r = pick
    fail = (0, 0, r, price)
    bot.tap((sc.space.x(1600), y), closing=True)         # a row inside the panel, not the resource list
    s = sc.space.s
    area = sc.space.box(250, 780, 1150, 210, "c")
    sc = bot.look(lambda now: now.find("Upgrade More", "More", box=area), 1.2)
    more = sc.find("Upgrade More", "More", box=area)
    if not more:                                         # small words get lost when a whole screen is read
        sc.add(sc.region(area, max(1.5, 1620 / sc.h)))
        more = sc.find("Upgrade More", "More", box=area)
    if not more:
        bot.log.info("The wall for %s has no Upgrade More button, so it is skipped", f"{price:,}")
        bot.save_shot("wall-buttons")
        return fail
    spot = (more.cx, int(more.y - 45 * s))
    bot.tap(spot)
    bot.sleep(0.6)
    want = max(1, min(count, money[r] // price, bot.cfg["walls"]["max_batch"]))
    for _ in range(want - 1):                            # "Add Wall" now sits where Upgrade More was
        bot.tap(spot)
        bot.sleep(0.15)
    bot.sleep(0.4)
    sc = bot.shot()
    if sum(t.key == "upgrade" for t in sc.texts) < 2:
        sc.add(sc.region(area, max(1.5, 1620 / sc.h)))
    labels = [t for t in sc.texts if t.key == "upgrade" and area[0] <= t.cx <= area[2] and area[1] <= t.cy <= area[3]]
    button = next((t for t in labels if sc.price_colour(
        (int(t.cx - 70 * s), int(t.y - 95 * s), int(t.cx + 75 * s), int(t.y - 45 * s)), ("gold", "elixir")) == r), None)
    if not button:
        bot.log.info("No %s button for these walls", r)
        return fail
    bot.tap((button.cx, int(button.y - 25 * s)))
    sc = bot.look(lambda now: classify(now) == "wall_question", 2)
    amount, named = parse_question(" ".join(t.raw for t in sc.texts))
    if classify(sc) == "wall_question" and named == r and amount and amount <= money[r]:
        bot.tap_text(sc.find("Okay"))
        sc = bot.look(lambda now: classify(now) != "wall_question", 2)
        if classify(sc) in ("gem_offer", "wall_question"):
            bot.handle(classify(sc), sc)
            return fail
        return max(1, round(amount / price)), amount, r, price
    bot.save_shot("wall-question")
    bot.close_window(sc)
    return fail

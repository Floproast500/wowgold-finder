"""Paper trading: is the Plan worth following?

Every hour new auction data arrives, the Plan you'd see then ("return on gold", proven tasks
only) is written down as if you had followed it: bought at the planned prices and posted at
the planned price. A day later each trade is checked against what buyers actually paid at the
house it sells into:
  - units sold: buyers who paid at least the planned price in that day (ours would have been
    the cheapest, so they'd have bought ours first), up to the units planned;
  - units still unsold: valued at the market value a day later (never above the planned
    price), after the cut, or at SALVAGE of what they cost when there's no price to go by;
  - vendor sales pay what the vendor pays.
The running number: what those trades made against what the Plan expected, how many made
money and how much sold within the day.
"""
import json
import time
from bisect import bisect_right

from . import config, planner

DAY = 86400
SCORE_AFTER = DAY
MIN_WATCHED = 12             # snapshots at the selling house in that day needed to judge
PRICE_SLACK = 0.98           # a sale-hour averaging within 2% of our price counts
KEEP_DAYS = 30
SUMMARY_DAYS = 7
KINDS = ("flip", "cross", "vendor", "craft")  # trades you can paper-trade (not gathering or disenchanting)


def _sale_of(t):
    """(house label or None for a vendor, item key, qty, price) the task sells, or None."""
    post = [s for s in t.get("steps") or () if s.get("do") == "post"]
    if post:
        s = post[-1]
        return s.get("house") or "home", str(s.get("key") or t.get("key")), int(s.get("qty") or 0), int(s.get("price") or 0)
    if any(s.get("do") == "vendor" for s in t.get("steps") or ()):
        return None, None, int(t.get("units") or 0), 0
    return None


def log_plan(app, user, p, ts=None):
    """Write down this hour's Plan for one profile (once per new snapshot)."""
    houses = config.houses_for(p)
    ts = ts or app._snapshot_ts(p["region"], houses["home"])
    if not ts or app.db.scalar("SELECT 1 FROM plan_log WHERE user=? AND ts=? LIMIT 1", (user, ts)):
        return 0
    plan = app.run_plan(config.for_tab(p, "plan"), "gold")
    rows = []
    for t in plan["tasks"]:
        if t["kind"] not in KINDS:
            continue
        sale = _sale_of(t)
        if not sale:
            continue
        label, key, qty, price = sale
        cut = p["blackwater_cut"] if label == "blackwater" else p["faction_cut"]
        rows.append((user, ts, t["id"], t["kind"], p["region"], houses.get(label) if label else None, key,
                     max(qty, 1), int(t["cost"]), price, cut, int(t["profit"]), int(round(t["expected"]))))
    # a marker row even for an empty plan, so the hour isn't planned twice
    rows = rows or [(user, ts, None, None, p["region"], None, None, 0, 0, 0, 0, 0, 0)]
    with app.db.tx():
        app.db.many("INSERT INTO plan_log(user, ts, task_id, kind, region, sell_house, sell_key, qty, cost, price, cut, "
                    "promised, expected) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    return sum(1 for r in rows if r[2])


def _watched(db, region, house, lo, hi):
    return [r[0] for r in db.q("SELECT DISTINCT ts FROM snapshots WHERE region=? AND house_id=? AND ts>? AND ts<=? "
                               "AND coverage>0 ORDER BY ts", (region, house, lo, hi))]


def _value_later(db, region, house, key, when):
    row = db.one("SELECT market_value FROM price_history WHERE region=? AND house_id=? AND item_key=? AND ts BETWEEN ? AND ? "
                 "AND market_value IS NOT NULL ORDER BY ABS(ts-?) LIMIT 1", (region, house, key, when - 3 * 3600,
                                                                             when + 3 * 3600, when))
    if row:
        return row[0]
    day = when - when % DAY
    return db.scalar("SELECT close FROM price_daily WHERE region=? AND house_id=? AND item_key=? AND day<=? AND day>=? "
                     "ORDER BY day DESC LIMIT 1", (region, house, key, day, day - DAY))


def judge(db, region, house, key, ts, qty, cost, price, cut, watched=None):
    """(result, units sold) a day after a planned trade, or None when the house wasn't watched
    enough that day to tell."""
    end = ts + SCORE_AFTER
    watched = watched if watched is not None else _watched(db, region, house, ts, end)
    if bisect_right(watched, end) - bisect_right(watched, ts) < MIN_WATCHED:
        return None
    sold = 0
    for u, v in db.q("SELECT units, value FROM sales WHERE region=? AND house_id=? AND item_key=? AND ts>? AND ts<=?",
                     (region, house, key, ts, end)):
        if u and v and v / u >= price * PRICE_SLACK:
            sold += u
    sold = min(sold, qty)
    later = _value_later(db, region, house, key, end)
    left = qty - sold
    unsold = left * min(price, later) * (1 - cut) if later else left * cost / qty * planner.SALVAGE
    return round(sold * price * (1 - cut) + unsold - cost), sold


def score(db, now=None):
    now = now or time.time()
    pending = db.q("SELECT id, region, sell_house, sell_key, ts, qty, cost, price, cut, promised FROM plan_log "
                   "WHERE result IS NULL AND task_id IS NOT NULL AND ts<=?", (now - SCORE_AFTER,))
    watched = {}
    for rid, region, house, key, ts, qty, cost, price, cut, promised in pending:
        if house is None:  # sold to a vendor: it pays what it pays
            db.x("UPDATE plan_log SET result=?, sold=? WHERE id=?", (promised, qty, rid))
            continue
        span = (region, house, ts)
        if span not in watched:
            watched[span] = _watched(db, region, house, ts, ts + SCORE_AFTER)
        res = judge(db, region, house, key, ts, qty, cost, price, cut, watched[span])
        if res is not None:
            db.x("UPDATE plan_log SET result=?, sold=? WHERE id=?", (res[0], res[1], rid))
        elif now - ts > SCORE_AFTER + 2 * DAY:
            db.x("UPDATE plan_log SET result=0, sold=NULL WHERE id=?", (rid,))  # no data to judge
    db.x("DELETE FROM plan_log WHERE ts<?", (now - KEEP_DAYS * DAY,))


def summary(db, user, now=None, days=SUMMARY_DAYS):
    """The running number for the Plan tab: the last week's paper trades, judged a day later."""
    now = now or time.time()
    r = db.one("SELECT COUNT(*), COUNT(DISTINCT ts), SUM(cost), SUM(expected), SUM(promised), SUM(result), "
               "SUM(result>0), SUM(sold), SUM(qty) FROM plan_log WHERE user=? AND ts>=? AND task_id IS NOT NULL "
               "AND result IS NOT NULL AND sold IS NOT NULL", (user, now - days * DAY))
    n, plans, cost, expected, promised, result, wins, sold, qty = r
    if not n:
        waiting = db.scalar("SELECT COUNT(*) FROM plan_log WHERE user=? AND task_id IS NOT NULL AND result IS NULL",
                            (user,), 0)
        return {"trades": 0, "waiting": waiting}
    return {"trades": n, "plans": plans, "days": days, "cost": cost, "expected": expected, "promised": promised,
            "result": result, "in_profit": wins, "sold_share": sold / qty if qty else None,
            "vs_expected": result / expected if expected and expected > 0 else None}


def after_refresh(app):
    for user, data in app.db.q("SELECT user, data FROM profiles"):
        p = config.validate_profile(json.loads(data))
        if not p.get("gold"):
            continue
        try:
            log_plan(app, user, p)
        except Exception as e:  # noqa: BLE001 - never break a refresh over this
            app.db.kv_set("papertrade_error", f"{type(e).__name__}: {e}")
    score(app.db)

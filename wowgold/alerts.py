"""Price alerts and the pattern track record. Both run after every refresh that brought new
auction data.

Alerts: per item, "cheapest listing <= X", "market value >= X", "a buy pattern appears",
"listed units <= N". An alert fires when its condition becomes true (not every hour while it
stays true) and is shown in the app (and as a browser notification).

Track record: every buy/sell pattern the Trends tab shows is logged with the price at the
time; a day later it's scored. Buy patterns against real sales: did someone pay 3%+ more than
that price, after the auction house cut, within the day? (A price drifting back up is only
asks moving: in the 5 Dec backtest that made buy patterns look like coin flips.) Sell
patterns: did the market value fall 3%+?
"""
import json
import statistics
import time
from bisect import bisect_right
from collections import defaultdict

from . import config, tracker, trends

SCORE_AFTER = trends.DAY        # judge a pattern this long after it appeared
SCORE_WINDOW = 3 * 3600         # use the price snapshot closest to that, within 3 hours
HIT_MOVE = 0.03                 # a 3% move in the expected direction counts as "worked"
SCORED_TYPES = ("dip", "spike", "oversold", "overbought", "range", "breakout_down", "breakout_up")
BUY_CUT = 0.05                  # patterns are logged at your faction's house: its cut
MIN_WATCHED = 12                # snapshots in the day after a buy pattern needed to judge it
SCORING_VERSION = 2             # 2: buy patterns judged on real sales; "supply drop" retired


def _fmt(c):
    c = int(c or 0)
    return f"{c / 10000:.2f}g" if c >= 10000 else f"{c / 100:.0f}s" if c >= 100 else f"{c}c"


def check_alerts(app, user, p):
    fired = []
    houses = config.houses_for(p, other=True)
    for a in p["alerts"]:
        try:
            m = app.market(p, a["house"])
        except KeyError:
            continue
        key, v = a["key"], a["value"]
        name = a.get("name") or key
        if a["kind"] == "below":
            cur = m.min_price(key)
            hit, text = cur is not None and cur <= v, f"{name}: cheapest listing {_fmt(cur)} (alert at {_fmt(v)} or less)"
        elif a["kind"] == "above":
            cur = m.mv.get(key)
            hit, text = cur is not None and cur >= v, f"{name}: market value {_fmt(cur)} (alert at {_fmt(v)} or more)"
        elif a["kind"] == "supply_below":
            cur = m.quantity(key)
            hit, text = cur <= v, f"{name}: only {cur} listed (alert at {int(v)} or fewer)"
        else:  # buy_signal
            rows = app.run_trends(p, a["house"])["rows"]
            sigs = next((r["signals"] for r in rows if r["key"] == key), [])
            buys = [s for s in sigs if s["tone"] == "buy"]
            hit = bool(buys)
            text = f"{name}: " + "; ".join(s["text"] for s in buys) if buys else ""
        state_key = f"alert_state:{user}:{a['id']}"
        was = app.db.kv_get(state_key, False)
        if hit and not was:
            app.db.x("INSERT INTO alert_events(user, ts, alert_id, item_key, house_id, text, seen) VALUES (?,?,?,?,?,?,0)",
                     (user, int(time.time()), a["id"], key, houses[a["house"]], text))
            fired.append(text)
        if hit != was:
            app.db.kv_set(state_key, hit)
    return fired


def log_signals(app, p):
    """Record today's buy/sell patterns on the user's faction house (once per item+type a day)."""
    hid = config.houses_for(p)["home"]
    d = app.run_trends(p, "home")
    ts = d["ts"]
    if not ts:
        return
    rows = []
    for r in d["rows"]:
        for s in r["signals"]:
            if s["type"] in SCORED_TYPES and s["tone"] in ("buy", "sell") and r.get("price"):
                rows.append((p["region"], hid, r["key"], s["type"], s["tone"], ts, r["price"]))
    with app.db.tx():
        for region, house, key, typ, tone, t, price in rows:
            recent = app.db.scalar("SELECT 1 FROM signal_log WHERE region=? AND house_id=? AND item_key=? AND type=? "
                                   "AND ts>?", (region, house, key, typ, t - trends.DAY))
            if not recent:
                app.db.x("INSERT INTO signal_log(region, house_id, item_key, type, tone, ts, price) VALUES (?,?,?,?,?,?,?)",
                         (region, house, key, typ, tone, t, price))


def _sales_after(db, pending):
    """{(region, house): ({key: sorted [(ts, unit price)]}, sorted watched snapshot times)} for
    the days after the pending buy patterns, loaded once per house."""
    out = {}
    spans = defaultdict(lambda: [float("inf"), 0, set()])
    for _sid, region, house, key, tone, ts, _price in pending:
        if tone == "buy":
            sp = spans[(region, house)]
            sp[0], sp[1] = min(sp[0], ts), max(sp[1], ts + SCORE_AFTER)
            sp[2].add(key)
    for (region, house), (lo, hi, keys) in spans.items():
        sales = defaultdict(list)
        for key, ts, u, v in db.rows("SELECT item_key, ts, units, value FROM sales WHERE region=? AND house_id=? "
                                     "AND ts>? AND ts<=?", (region, house, lo, hi)):
            if key in keys and u and v:
                sales[key].append((ts, v / u))
        for v in sales.values():
            v.sort()
        watched = [r[0] for r in db.q("SELECT DISTINCT ts FROM snapshots WHERE region=? AND house_id=? AND ts>? "
                                      "AND ts<=? AND coverage>0 ORDER BY ts", (region, house, lo, hi))]
        out[(region, house)] = (sales, watched)
    return out


def _judge_buy(sales, watched, key, ts, price):
    """(move, hit) for a buy pattern: the best price a buyer paid within a day, after the cut,
    against the price at the time. None when the house wasn't watched enough to tell."""
    end = ts + SCORE_AFTER
    if bisect_right(watched, end) - bisect_right(watched, ts) < MIN_WATCHED:
        return None
    pts = sales.get(key, [])
    paid = [p for t, p in pts[bisect_right(pts, (ts, float("inf"))):bisect_right(pts, (end, float("inf")))]]
    if not paid:
        return None, 0       # nobody bought anything in a day: it didn't work
    move = max(paid) * (1 - BUY_CUT) / price - 1
    return move, int(move >= HIT_MOVE)


def score_signals(app):
    now = time.time()
    if (app.db.kv_get("signal_scoring_version") or 1) < SCORING_VERSION:
        with app.db.tx():  # judge every buy pattern again, on real sales; drop "supply drop"
            app.db.x("UPDATE signal_log SET outcome=NULL, hit=NULL WHERE tone='buy'")
            app.db.x("DELETE FROM signal_log WHERE type='supply_drop'")
            app.db.kv_set("signal_scoring_version", SCORING_VERSION)
    pending = app.db.q("SELECT id, region, house_id, item_key, tone, ts, price FROM signal_log "
                       "WHERE outcome IS NULL AND hit IS NULL AND ts<=?", (now - SCORE_AFTER,))
    after = _sales_after(app.db, pending)
    for sid, region, house, key, tone, ts, price in pending:
        if tone == "buy":
            res = _judge_buy(*after[(region, house)], key, ts, price) if price else None
            if res is not None:
                app.db.x("UPDATE signal_log SET outcome=?, hit=? WHERE id=?", (res[0], res[1], sid))
            elif now - ts > SCORE_AFTER + 2 * trends.DAY:
                app.db.x("UPDATE signal_log SET outcome=0, hit=NULL WHERE id=?", (sid,))  # no data to judge
            continue
        target = ts + SCORE_AFTER
        row = app.db.one("SELECT market_value FROM price_history WHERE region=? AND house_id=? AND item_key=? "
                         "AND ts BETWEEN ? AND ? ORDER BY ABS(ts-?) LIMIT 1",
                         (region, house, key, target - SCORE_WINDOW, target + SCORE_WINDOW, target))
        if row and row[0] and price:
            move = row[0] / price - 1
            hit = move >= HIT_MOVE if tone == "buy" else move <= -HIT_MOVE
            app.db.x("UPDATE signal_log SET outcome=?, hit=? WHERE id=?", (move, int(hit), sid))
        elif now - ts > SCORE_AFTER + 2 * trends.DAY:
            app.db.x("UPDATE signal_log SET outcome=0, hit=NULL WHERE id=?", (sid,))  # no data to judge
    app.db.x("DELETE FROM signal_log WHERE ts<?", (now - 60 * trends.DAY,))


def track_record(db, region, house):
    """{type: {"n", "hits", "rate", "median_move"}} over the last 60 days. The median, not the
    mean: a few listings at absurd asks (a 4g grey) would make a mean of +100% out of moves
    that are typically a few percent."""
    moves = defaultdict(list)
    hits, n, tone_of = defaultdict(int), defaultdict(int), {}
    for typ, tone, hit, outcome in db.q("SELECT type, tone, hit, outcome FROM signal_log WHERE region=? AND "
                                        "house_id=? AND hit IS NOT NULL", (region, house)):
        if typ not in SCORED_TYPES:
            continue
        n[typ] += 1
        hits[typ] += hit or 0
        tone_of[typ] = tone
        if outcome is not None:  # a buy pattern nobody bought into has no price to report
            moves[typ].append(outcome)
    # buy: "move" is the best resale a real buyer paid within a day, after the cut
    return {typ: {"n": k, "hits": hits[typ], "rate": hits[typ] / k, "tone": tone_of[typ],
                  "median_move": statistics.median(moves[typ]) if moves[typ] else None}
            for typ, k in n.items()}


def after_refresh(app):
    """Run after a refresh: alerts for every profile, then log and score patterns."""
    for user, data in app.db.q("SELECT user, data FROM profiles"):
        p = config.validate_profile(json.loads(data))
        try:
            if p["alerts"]:
                check_alerts(app, user, p)
            log_signals(app, p)
        except Exception as e:  # noqa: BLE001 - never break a refresh over this
            app.db.kv_set("alerts_error", str(e))
        try:  # your auctions in the new listings: undercut or gone (build plan K2)
            tracker.check_auctions(app.db, user)
        except Exception as e:  # noqa: BLE001
            app.db.kv_set("alerts_error", str(e))
    score_signals(app)

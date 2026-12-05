"""Price alerts and the pattern track record. Both run after every refresh that brought new
auction data.

Alerts: per item, "cheapest listing <= X", "market value >= X", "a buy pattern appears",
"listed units <= N". An alert fires when its condition becomes true (not every hour while it
stays true) and is shown in the app (and as a browser notification).

Track record: every buy/sell pattern the Trends tab shows is logged with the price at the
time; a day later it's scored: did the price move the way the pattern suggested (by 3%+)?
"""
import json
import statistics
import time
from collections import defaultdict

from . import config, trends

SCORE_AFTER = trends.DAY        # judge a pattern this long after it appeared
SCORE_WINDOW = 3 * 3600         # use the price snapshot closest to that, within 3 hours
HIT_MOVE = 0.03                 # a 3% move in the expected direction counts as "worked"
SCORED_TYPES = ("dip", "spike", "oversold", "overbought", "range", "supply_drop", "breakout_down", "breakout_up")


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


def score_signals(app):
    now = time.time()
    pending = app.db.q("SELECT id, region, house_id, item_key, tone, ts, price FROM signal_log "
                       "WHERE outcome IS NULL AND ts<=?", (now - SCORE_AFTER,))
    for sid, region, house, key, tone, ts, price in pending:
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
    hits = defaultdict(int)
    for typ, hit, outcome in db.q("SELECT type, hit, outcome FROM signal_log WHERE region=? AND house_id=? "
                                  "AND hit IS NOT NULL", (region, house)):
        moves[typ].append(outcome or 0.0)
        hits[typ] += hit or 0
    return {typ: {"n": len(v), "hits": hits[typ], "rate": hits[typ] / len(v), "median_move": statistics.median(v)}
            for typ, v in moves.items()}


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
    score_signals(app)

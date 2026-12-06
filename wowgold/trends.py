"""Price history analysis: stock-style indicators and pattern signals per item.

Every hourly snapshot stores each item's market value (robust low price), cheapest
price and listed quantity. From that series we compute what a trading app would:
change over 24h/7d, moving averages, RSI, trend slope, breakouts, volatility, and
signals such as dips (buy) and spikes (sell).
"""
import math
import statistics
from collections import defaultdict

HOUR = 3600
DAY = 86400
LOOKBACK_DAYS = 7
MIN_POINTS = 8          # hourly points before any stats are shown
MIN_SIGNAL_POINTS = 12  # ...and before patterns are flagged


def load_series(db, region, house, since, key=None, keys=None, until=None):
    """{item_key: [(ts, min_price, market_value, quantity)]} sorted by time."""
    sql = ("SELECT item_key, ts, min_price, market_value, quantity FROM price_history "
           "WHERE region=? AND house_id=? AND ts>=? AND ts<=?")
    params = [region, house, since, int(until) if until else 2 ** 40]
    if key is not None:
        sql += " AND item_key=?"
        params.append(key)
    by = defaultdict(list)
    for k, t, mn, mv, q in db.rows(sql + " ORDER BY ts", params):
        if keys is None or k in keys:
            by[k].append((t, mn, mv, q))
    return by


def load_daily(db, region, house, key, since=0, until=None):
    return [dict(r) for r in db.q(
        "SELECT day, open, high, low, close, min_low, qty_sum, points, sold FROM price_daily "
        "WHERE region=? AND house_id=? AND item_key=? AND day>=? AND day<=? ORDER BY day",
        (region, house, key, int(since or 0) - int(since or 0) % DAY, int(until) if until else 2 ** 40))]


def load_sales(db, region, house, key, since, until=None):
    """[(ts, units, copper paid)] inferred sales of one item."""
    return [tuple(r) for r in db.rows(
        "SELECT ts, units, value FROM sales WHERE region=? AND house_id=? AND item_key=? AND ts>=? AND ts<=? "
        "ORDER BY ts", (region, house, key, since, int(until) if until else 2 ** 40))]


# ---- indicator math ------------------------------------------------------------------

def _value_at(ts, vals, t):
    """Last value at or before time t (None if the series starts later)."""
    best = None
    for x, v in zip(ts, vals):
        if x <= t:
            best = v
        else:
            break
    return best


def _linreg(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, 0.0
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (my + slope * (x - mx))) ** 2 for x, y in zip(xs, ys))
    r2 = 1 - ss_res / ss_tot if ss_tot else 0.0
    return slope, r2


def rsi(values, period=14):
    if len(values) <= period:
        return None
    gains = losses = 0.0
    for a, b in zip(values[:period], values[1:period + 1]):
        d = b - a
        gains += max(d, 0)
        losses += max(-d, 0)
    avg_g, avg_l = gains / period, losses / period
    for a, b in zip(values[period:], values[period + 1:]):
        d = b - a
        avg_g = (avg_g * (period - 1) + max(d, 0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0)) / period
    if avg_l == 0:
        return 100.0 if avg_g > 0 else 50.0
    return 100 - 100 / (1 + avg_g / avg_l)


def _quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    i = (len(sorted_vals) - 1) * q
    lo, hi = math.floor(i), math.ceil(i)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (i - lo)


def downsample(values, n=40):
    if len(values) <= n:
        return list(values)
    step = len(values) / n
    return [values[min(len(values) - 1, round(i * step))] for i in range(n - 1)] + [values[-1]]


def _near(ts, vals, target, tolerance):
    """Value of the point closest to `target` within `tolerance` seconds, else None."""
    best, gap = None, tolerance + 1
    for t, v in zip(ts, vals):
        d = abs(t - target)
        if d <= tolerance and d < gap:
            best, gap = v, d
    return best


def _mean_between(ts, vals, start, end):
    sel = [v for t, v in zip(ts, vals) if start < t <= end]
    return sum(sel) / len(sel) if sel else None


def _over(st, days):
    """"3 days", or the hours there are while there's less history than that."""
    h = min(days * 24, st.get("span_hours") or 0)
    if h >= days * 24 - 1:
        return f"{days} days" if days > 1 else "24 hours"
    return f"{h / 24:.0f} days" if h >= 48 else f"{h:.0f} hours"


def _span(st, days):
    """"7-day", or "24-hour" while there's only a day of history."""
    words = _over(st, days).split()
    return f"{words[0]}-{words[1].rstrip('s')}"


def analyze(points, now=None, window_days=LOOKBACK_DAYS):
    """Indicators for one item. points: [(ts, min, mv, qty)] oldest first (may extend a day
    past the window, for the 7-day change). Every window is measured in time, not points,
    because snapshots can be irregular or missing (app closed)."""
    allp = [p for p in points if p[2]]
    if not allp:
        return None
    now = now or allp[-1][0]
    pts = [p for p in allp if p[0] >= now - window_days * DAY]
    if len(pts) < MIN_POINTS:
        return None
    ts = [p[0] for p in pts]
    mv = [p[2] for p in pts]
    qty = [p[3] or 0 for p in pts]
    cur, last = mv[-1], ts[-1]
    prior = mv[:-1]
    span_h = (last - ts[0]) / HOUR

    med = statistics.median(prior)
    mad = statistics.median(abs(x - med) for x in prior)
    spread = max(1.4826 * mad, med * 0.02, 1)
    out = {
        "points": len(pts), "span_hours": round(span_h, 1), "window_days": window_days,
        "price": cur, "median": round(med), "z": (cur - med) / spread,
        "vs_median": cur / med - 1 if med else None, "high": max(mv), "low": min(mv),
    }
    all_ts, all_mv = [p[0] for p in allp], [p[2] for p in allp]
    for label, back, tol in (("change_24h", DAY, 90 * 60), ("change_72h", 3 * DAY, 6 * HOUR),
                             ("change_7d", 7 * DAY, 6 * HOUR)):
        then = _near(all_ts, all_mv, last - back, tol)
        out[label] = cur / then - 1 if then else None

    # trend: log-linear regression over the last 72h (needs a day of data), as %/day
    sel = [(t, v) for t, v in zip(ts, mv) if t >= last - 3 * DAY]
    if len(sel) >= MIN_POINTS and (sel[-1][0] - sel[0][0]) >= DAY:
        slope, r2 = _linreg([(t - last) / DAY for t, _ in sel], [math.log(v) for _, v in sel])
        out["trend_per_day"], out["trend_r2"] = math.exp(slope) - 1, r2
    else:
        out["trend_per_day"] = out["trend_r2"] = None

    # RSI only means something when the price has moved both ways a few times; a step-priced
    # thin market (one undercut, nothing else) would read 0 or 100
    recent = mv[-61:]
    ups = sum(1 for a, b in zip(recent, recent[1:]) if b > a)
    downs = sum(1 for a, b in zip(recent, recent[1:]) if b < a)
    out["rsi"] = rsi(recent) if ups >= 3 and downs >= 3 else None

    # moving averages over time windows, and crossovers (vs. 3 hours ago)
    out["sma_short"] = _mean_between(ts, mv, last - 6 * HOUR, last)
    out["sma_long"] = _mean_between(ts, mv, last - DAY, last)
    cross = None
    if span_h >= 30:
        bs, bl = _mean_between(ts, mv, last - 9 * HOUR, last - 3 * HOUR), _mean_between(ts, mv, last - 27 * HOUR, last - 3 * HOUR)
        if bs and bl and out["sma_short"] and out["sma_long"]:
            if bs <= bl and out["sma_short"] > out["sma_long"] * 1.01:
                cross = "golden"
            elif bs >= bl and out["sma_short"] < out["sma_long"] * 0.99:
                cross = "death"
    out["cross"] = cross

    # 72h channel (excluding now) for breakouts; needs a day of data
    window = [(t, v) for t, v in zip(ts[:-1], prior) if t >= last - 3 * DAY]
    ok = window and last - window[0][0] >= DAY
    out["channel_high"] = max(v for _, v in window) if ok else None
    out["channel_low"] = min(v for _, v in window) if ok else None

    # volatility from returns (not price levels, which would count a one-off drop as "swings")
    rets = [math.log(b / a) for a, b in zip(mv, mv[1:]) if a and b]
    out["volatility"] = statistics.pstdev(rets) if len(rets) > 2 else 0
    # range stats over the same 72h as the trend test, and how often price crossed the band
    wv = [v for _, v in sel] or mv
    ws = sorted(wv)
    p20, p80 = _quantile(ws, 0.2), _quantile(ws, 0.8)
    out["p20"], out["p80"] = round(p20), round(p80)
    state, swings = None, 0
    for v in wv:
        nxt = "low" if v <= p20 else "high" if v >= p80 else state
        if state and nxt != state:
            swings += 1
        state = nxt
    out["swings"] = swings

    out["qty"] = qty[-1]
    out["qty_median"] = statistics.median(qty[:-1]) if len(qty) > 1 else qty[-1]
    out["qty_change"] = qty[-1] / out["qty_median"] - 1 if out["qty_median"] else None
    out["spark"] = downsample([v for t, v in zip(ts, mv) if t >= last - 3 * DAY], 40)
    return out


def _walk_cap(m, key, max_price, cap, budget):
    units = cost = 0
    partial = m.feed_of.get(key) == "commodities"
    for p, q in m.ladders.get(key, ()):
        if p > max_price or units >= cap:
            break
        take = min(q, cap - units)
        if cost + p * take > budget:
            take = (budget - cost) // p if partial else 0
        if take <= 0:
            break
        units += take
        cost += p * take
    return units, cost


def signals(st, m, key, s, cut, budget, vendor_price=None):
    """Turn indicators into named patterns. Each signal has a tone (buy / sell / info), a
    0-100 strength that is comparable across types, and buy signals carry the expected
    profit so the list can be ranked by money, not by how dramatic a chart looks."""
    if not st or st["points"] < MIN_SIGNAL_POINTS:
        return []
    out = []
    pct = st["vs_median"] or 0
    z = st["z"]
    qty_med = st["qty_median"] or 0
    evidence = m.evidence(key)
    tr, r2 = st["trend_per_day"], st["trend_r2"]
    falling = tr is not None and r2 is not None and r2 >= 0.5 and tr <= -0.04
    rate = m.rate_lower(key)
    recent = m.recent_sold_price(key)
    # what buyers pay, as every sell price has it (auctions.Market.proven_cap: recent sales, the
    # price trend, floored), so a pattern's resale target never promises more than the item sells for
    sold = m.proven_cap(key) if evidence == "sold" else None

    def add(kind, tone, strength, text, **extra):
        out.append({"type": kind, "tone": tone, "strength": round(max(0, min(100, strength))),
                    "text": text, **extra})

    # Dip: well below its own normal price -> buy and relist when it recovers. Not while a
    # steady downtrend says the "normal" price is gone, and the target is what buyers pay
    # (the sell price's projection, `sold`; never above a vendor's price).
    # Without proven sales the target is capped like a flip's (the ask, never above what anyone
    # has paid at any house); gear nobody has ever bought gets no target: a dip in an ask
    # nobody pays isn't a buy.
    if z <= -2 and pct <= -0.15 and evidence != "no-sales" and not falling:
        target = st["median"]
        if evidence == "sold":
            caps = (sold, vendor_price)
        else:
            ucap = m.unproven_cap(key)
            caps = (ucap, vendor_price) if ucap else ()
            if not ucap:
                target = 0
        for cap_price in caps:
            if cap_price:
                target = min(target, cap_price)
        if target > 0:
            net = target * (1 - cut)
            units, cost = _walk_cap(m, key, net * 0.95, max(1, math.ceil(rate * 3)) if rate
                                    else max(1, int(qty_med * 0.25)), budget)
            profit = units * net - cost
            add("dip", "buy", -pct * 200, f"{-pct:.0%} below its {_span(st, st['window_days'])} median",
                units=units, cost=cost, target=round(target), profit=round(profit) if units else 0,
                verified=evidence == "sold" and bool(recent))
        else:
            add("dip", "info", -pct * 100, f"{-pct:.0%} below its {_span(st, st['window_days'])} median "
                "(nobody has bought it at any house yet: no resale target)")
    if z >= 2.5 and pct >= 0.25:
        add("spike", "sell", pct * 100, f"{pct:.0%} above its {_span(st, st['window_days'])} median: sell into it")

    if tr is not None and r2 is not None and r2 >= 0.5:
        if tr >= 0.04:
            add("uptrend", "info", tr * 500 * r2, f"Rising {tr:.0%}/day over {_over(st, 3)} (fit {r2:.2f})")
        elif tr <= -0.04:
            add("downtrend", "info", -tr * 500 * r2, f"Falling {-tr:.0%}/day over {_over(st, 3)} (fit {r2:.2f})")

    hi, lo, cur = st["channel_high"], st["channel_low"], st["price"]
    if hi and cur > hi * 1.03:
        add("breakout_up", "info", (cur / hi - 1) * 300, f"Broke above its {_span(st, 3)} high")
    if lo and cur < lo * 0.97:
        add("breakout_down", "info", (1 - cur / lo) * 300, f"Broke below its {_span(st, 3)} low")

    r = st["rsi"]
    if r is not None and st["span_hours"] >= 24:
        if r <= 25:
            add("oversold", "buy" if not falling else "info", (30 - r) * 4, f"RSI {r:.0f}: oversold")
        elif r >= 75:
            add("overbought", "sell", (r - 70) * 4, f"RSI {r:.0f}: overbought")

    if st["cross"] == "golden":
        add("golden_cross", "info", 30, "6-hour average crossed above the 24-hour average")
    elif st["cross"] == "death":
        add("death_cross", "info", 30, "6-hour average crossed below the 24-hour average")

    qc = st["qty_change"]
    # (a "supply drop" sell signal was retired on 5 Dec: no predictive value in its track record)
    if qc is not None and qty_med >= 10 and qc >= 1.0:
        add("supply_flood", "info", min(qc, 5) * 20, f"Listed supply up {qc:.0%}: prices may soften")

    # Range: swings back and forth (crossed its 20th/80th percentile band several times in
    # 72h) without trending. Sell target capped by what buyers pay and the competition.
    if st["swings"] >= 3 and (r2 is None or r2 < 0.3) and st["p20"] and evidence != "no-sales":
        comp, _ahead = m.competitor_price(key)
        sell_near = st["p80"]
        proven_cap = sold if evidence == "sold" else m.unproven_cap(key)  # None: nobody ever bought it
        for cap_price in (proven_cap, comp if comp and comp > st["p20"] else None, vendor_price):
            if cap_price:
                sell_near = min(sell_near, cap_price)
        margin = sell_near * (1 - cut) / st["p20"] - 1
        if margin >= 0.2 and proven_cap:
            buy_now = cur <= st["p20"] * 1.05
            units, cost = _walk_cap(m, key, st["p20"] * 1.05, max(1, math.ceil(rate * 3)) if rate
                                    else max(1, int(qty_med * 0.25)), budget) if buy_now else (0, 0)
            add("range", "buy" if buy_now else "info", margin * 100,
                f"Swings between {_g(st['p20'])} and {_g(st['p80'])} ({st['swings']} times in {_over(st, 3)}): "
                f"buy under {_g(st['p20'])}, sell near {_g(sell_near)}",
                buy_below=st["p20"], sell_near=round(sell_near), margin=margin,
                units=units, cost=cost, profit=round(units * sell_near * (1 - cut) - cost) if units else 0,
                verified=evidence == "sold")
    return out


def _g(c):
    c = int(c)
    if c >= 10000:
        return f"{c / 10000:.2f}g"
    if c >= 100:
        return f"{c / 100:.0f}s"
    return f"{c}c"


def hour_profile(series, tz_offset_min=0, min_span=2 * DAY):
    """Typical price at each hour of the day relative to the surrounding 24 hours, across
    items. Each point is compared with the average of the points within 12 hours either side
    (so a trend or a level change doesn't masquerade as a time-of-day effect), using only
    hours with a nearly complete day around them. Hours are in the viewer's local time
    (tz_offset_min as returned by JavaScript's getTimezoneOffset). Returns None, or a
    result with "meaningful": False when the effect is within noise."""
    by_hour = defaultdict(list)
    used = 0
    for pts in series.values():
        pts = [p for p in pts if p[2]]
        if len(pts) < 24 or pts[-1][0] - pts[0][0] < min_span:
            continue
        ts = [p[0] for p in pts]
        mv = [p[2] for p in pts]
        contributed = False
        lo = hi = 0
        for i, t in enumerate(ts):
            while ts[lo] < t - 12 * HOUR:
                lo += 1
            while hi < len(ts) and ts[hi] <= t + 12 * HOUR:
                hi += 1
            if hi - lo < 20:
                continue  # not enough of the surrounding day
            mean = sum(mv[lo:hi]) / (hi - lo)
            local = (t - tz_offset_min * 60) % DAY
            by_hour[int(local // HOUR)].append(mv[i] / mean - 1)
            contributed = True
        used += contributed
    if not used:
        return None
    hours = [statistics.median(by_hour[h]) if by_hour.get(h) else None for h in range(24)]
    # medians of skewed ratios (rare spikes lift the day's mean) can all fall below zero: centred,
    # the cheapest hour is below the day's level and the priciest above it
    known = [x for x in hours if x is not None]
    if known:
        centre = sum(known) / len(known)
        hours = [None if x is None else x - centre for x in hours]
    noise = []
    for h in range(24):
        v = by_hour.get(h) or []
        if len(v) >= 4:
            q = sorted(v)
            noise.append((_quantile(q, 0.75) - _quantile(q, 0.25)) / math.sqrt(len(v)))
    vals = [x for x in hours if x is not None]
    effect = (max(vals) - min(vals)) if vals else 0
    meaningful = bool(vals) and effect >= 0.01 and effect >= 4 * (statistics.median(noise) if noise else 1)
    return {"hours": hours, "items": used, "meaningful": meaningful, "local": True}

"""Price charts as candles of any timeframe (1h, 3h, 12h, 1d, 3d, 1w), built the same way here (the web
app's /api/chart) and in the addon's Chart.lua (a parity test runs both on the same data), and the
compact strings the addon gets in Data.lua.

Two base series per item and auction house:
  hourly rows  one an hour: the hour's last market value, its cheapest listing, the units listed at
               its last snapshot, the units sold in it and the copper paid. An hour with sales but no
               listing is a row of its own with no price (its sales still count).
  daily rows   one a UTC day (price_daily): open, high, low, close, cheapest, average listed, sold.
A row is [index (hour or day number), open, high, low, close, cheapest, listed, sold, copper paid];
close is None for a row with only sales.

A candle of k rows' worth (aggregate): open = the close before it (its own first open when nothing
came before), high and low over its rows and its open, close = its last close, cheapest = the lowest
listing, listed = the average, sold = the sum, paid = copper paid / units sold. A slot with sales but
no listing is a flat candle at the close before it. Days are UTC; weeks start on Tuesday (the reset).

Strings for the addon ("E2"): columns of self-delimiting base-45 varints in a 90-character printable
alphabet (no quote, backslash or brackets), deltas with runs of zeros written once, the columns
separated by spaces. Lossless for prices; the average paid is kept to the copper."""
import math

HOUR, DAY = 3600, 86400
WEEK_OFFSET = 5  # day 0 (1 Jan 1970) was a Thursday: day 5 is a Tuesday, the weekly reset

# name, base series ("h" hourly, "d" daily), base rows a candle, candles in game, slot offset
TIMEFRAMES = (("1h", "h", 1, 72, 0), ("3h", "h", 3, 56, 0), ("12h", "h", 12, 28, 0),
              ("1d", "d", 1, 30, 0), ("3d", "d", 3, 20, 0), ("1w", "d", 7, 8, WEEK_OFFSET))
TF = {t[0]: t for t in TIMEFRAMES}
T12 = 14          # ready-made 12h candles the addon gets before its hourly rows (12h covers 14 days)
WEB_HOURS = 14 * 24   # the web app scrolls back through 14 days of hours ...
WEB_DAYS = 400        # ... and 400 days of days
AUTO_MIN = 12     # Auto: the finest timeframe with at least 12 candles ...
AUTO_SHARE = 3    # ... of which at least a third move or sell


# ---- candles -------------------------------------------------------------------------------------

def hourly_rows(points, sales):
    """[(ts, cheapest, market value, units listed)] and [(ts, units, copper)] -> hourly rows."""
    rec = {}
    for ts, mn, mv, q in points:
        if mv is None:
            continue
        i = int(ts) // HOUR
        m = mn if mn is not None else mv
        r = rec.get(i)
        if r is None or r[4] is None:
            v, pv = (r[7], r[8]) if r else (0, 0)
            rec[i] = [i, mv, mv, mv, mv, m, q or 0, v, pv]
        else:
            r[1] = r[2] = r[3] = r[4] = mv
            r[5] = min(r[5], m)
            r[6] = q or 0
    for ts, units, value in sales:
        if not units:
            continue
        i = int(ts) // HOUR
        r = rec.get(i)
        if r is None:
            r = rec[i] = [i, None, None, None, None, None, 0, 0, 0]
        r[7] += units
        r[8] += value or 0
    return [rec[i] for i in sorted(rec)]


def daily_rows(days):
    """price_daily rows (dicts) -> daily rows (listed = the day's average, to the unit)."""
    out = []
    for d in days:
        c = d.get("close")
        if not c:
            continue
        pts = d.get("points") or 0
        q = int(math.floor((d.get("qty_sum") or 0) / pts + 0.5)) if pts else 0
        lo = d.get("low") or c
        out.append([int(d["day"]) // DAY, d.get("open") or c, d.get("high") or c, lo, c, d.get("min_low") or lo, q,
                    d.get("sold") or 0, d.get("value") or 0])
    return out


def slot_of(i, k, offset=0):
    return (i - offset) // k


def aggregate(rows, k, offset=0):
    """Candles [slot, o, h, l, c, cheapest, listed, sold, paid] of k base rows from rows sorted by index
    (see the module's notes). Chart.lua's ns.Aggregate does the same, step by step."""
    out, prev, cur = [], None, None
    for r in rows:
        s = (r[0] - offset) // k
        if cur is None or s != cur[0]:
            cur = [s, prev, None, None, None, None, 0, 0, 0, 0]  # slot o h l c m qsum qn v pv
            out.append(cur)
        if r[4] is not None:
            if cur[1] is None:
                cur[1] = r[1]
            if cur[4] is None:
                cur[2], cur[3] = max(cur[1], r[2]), min(cur[1], r[3])
            else:
                cur[2], cur[3] = max(cur[2], r[2]), min(cur[3], r[3])
            cur[4] = prev = r[4]
            if r[5]:
                cur[5] = r[5] if cur[5] is None else min(cur[5], r[5])
            cur[6] += r[6]
            cur[7] += 1
        cur[8] += r[7]
        cur[9] += r[8]
    bars = []
    for s, o, h, lo, c, m, qs, qn, v, pv in out:
        if c is None:
            if o is None:
                continue  # sales before any price: nothing to draw them at
            h = lo = c = o
        bars.append([s, o, h, lo, c, m or 0, qs / qn if qn else 0, v, pv / v if v else 0])
    return bars


def window(bars, end, n):
    """The candles of the last n slots up to slot end."""
    return [b for b in bars if end - n < b[0] <= end]


def moves(b):
    return b[2] != b[3] or b[7] > 0


def auto_pick(counts):
    """counts: [(timeframe, candles, candles that move or sell)] finest first -> Auto's timeframe: the
    finest with at least AUTO_MIN candles of which a third move or sell, else the one with the most
    candles (the finer on a tie), or None when there are none at all."""
    for tf, n, mv in counts:
        if n >= AUTO_MIN and mv * AUTO_SHARE >= n:
            return tf
    best = None
    for tf, n, _mv in counts:
        if n and (best is None or n > best[1]):
            best = (tf, n)
    return best and best[0]


# ---- the addon's strings (E2) ----------------------------------------------------------------------

_ALL = [chr(c) for c in range(33, 127) if chr(c) not in '"\\[]']
MORE, LAST = _ALL[:45], _ALL[45:90]
_MORE_V = {ch: i for i, ch in enumerate(MORE)}
_LAST_V = {ch: i for i, ch in enumerate(LAST)}


def uv(n):
    """A whole number >= 0: base-45 digits, most significant first; the last one from LAST."""
    n = int(n)
    s = LAST[n % 45]
    n //= 45
    while n:
        s = MORE[n % 45] + s
        n //= 45
    return s


def sv(n):
    n = int(n)
    return uv(2 * n if n >= 0 else -2 * n - 1)


def zrle(vals):
    """Signed values; a run of zeros is a zero and (run length - 1)."""
    out, i = [], 0
    while i < len(vals):
        if vals[i] == 0:
            j = i
            while j < len(vals) and vals[j] == 0:
                j += 1
            out.append(sv(0) + uv(j - i - 1))
            i = j
        else:
            out.append(sv(vals[i]))
            i += 1
    return "".join(out)


def deltas(vals):
    out, prev = [], 0
    for v in vals:
        out.append(v - prev)
        prev = v
    return out


def runs(idx):
    """Sorted indexes -> alternating run lengths: present, absent, present, ..."""
    out, cur, n = [], idx[0], 0
    for i in idx:
        if i == cur:
            n += 1
            cur += 1
            continue
        out += [n, i - cur]
        n, cur = 1, i + 1
    out.append(n)
    return "".join(uv(r) for r in out)


def _int(x):
    return int(math.floor(x + 0.5))


def enc_hourly(rows, end, full=True):
    """Hourly rows -> "start runs close spread listed sales" (start relative to hour `end`; spread =
    value - cheapest; sales = (hours since the last, units, average paid - the value then) each).
    Lines only (full=False): "start runs close". "" when there's no price."""
    price = [r for r in rows if r[4] is not None]
    if not price:
        return ""
    idx = [r[0] for r in price]
    cols = [sv(idx[0] - end), runs(idx), zrle(deltas([int(r[4]) for r in price]))]
    if not full:
        return " ".join(cols)
    cols.append(zrle(deltas([int(r[4]) - int(r[5]) for r in price])))
    cols.append(zrle(deltas([int(r[6]) for r in price])))
    out, at, j = [], idx[0], 0
    for r in rows:
        if not r[7]:
            continue
        while j + 1 < len(price) and price[j + 1][0] <= r[0]:
            j += 1
        out.append(sv(r[0] - at) + uv(r[7]) + sv(_int(r[8] / r[7]) - int(price[j][4])))
        at = r[0]
    cols.append("".join(out))
    return " ".join(cols)


def enc_bars(bars, end, full=True):
    """Ready-made candles [slot, o, h, l, c, cheapest, listed, sold, paid] -> "open start runs close high
    low cheapest listed sold paid" (open: the first candle's, from its close; high = h - c, low = c - l,
    cheapest = l - cheapest; paid for the candles with sales, from their close). Lines: "start runs close"."""
    if not bars:
        return ""
    idx = [b[0] for b in bars]
    c = [int(b[4]) for b in bars]
    head = [sv(idx[0] - end), runs(idx), zrle(deltas(c))]
    if not full:
        return " ".join(head)
    return " ".join([sv(int(bars[0][1]) - c[0])] + head + [
        zrle([int(b[2]) - x for b, x in zip(bars, c)]), zrle([x - int(b[3]) for b, x in zip(bars, c)]),
        zrle([int(b[3]) - int(b[5]) for b in bars]), zrle(deltas([_int(b[6]) for b in bars])),
        zrle([int(b[7]) for b in bars]), "".join(sv(_int(b[8]) - x) for b, x in zip(bars, c) if b[7])])


def enc_daily(rows, end, full=True):
    """Daily rows -> "open start runs close high low cheapest listed sold" (as enc_bars, no paid)."""
    if not rows:
        return ""
    idx = [r[0] for r in rows]
    c = [int(r[4]) for r in rows]
    head = [sv(idx[0] - end), runs(idx), zrle(deltas(c))]
    if not full:
        return " ".join(head)
    return " ".join([sv(int(rows[0][1]) - c[0])] + head + [
        zrle([int(r[2]) - x for r, x in zip(rows, c)]), zrle([x - int(r[3]) for r, x in zip(rows, c)]),
        zrle([int(r[3]) - int(r[5]) for r in rows]), zrle(deltas([int(r[6]) for r in rows])),
        zrle([int(r[7]) for r in rows])])


# ---- reading them back (the same as Chart.lua; for tests and the parity check) ---------------------

def _uvs(s):
    out, acc = [], 0
    for ch in s:
        d = _LAST_V.get(ch)
        if d is None:
            acc = acc * 45 + _MORE_V[ch]
        else:
            out.append(acc * 45 + d)
            acc = 0
    return out


def _unz(u):
    return u // 2 if u % 2 == 0 else -(u + 1) // 2


def _svs(s):
    return [_unz(u) for u in _uvs(s)]


def _unzrle(s, n, acc=True):
    u, out, i, a = _uvs(s), [], 0, 0
    while i < len(u):
        v = _unz(u[i])
        if v == 0:
            out += [a if acc else 0] * (u[i + 1] + 1)
            i += 2
        else:
            a = a + v if acc else v
            out.append(a)
            i += 1
    return out[:n]


def _index(start, run_s):
    idx, i, present = [], start, True
    for r in _uvs(run_s):
        if present:
            idx += range(i, i + r)
        i += r
        present = not present
    return idx


def dec_hourly(s, end):
    if not s:
        return []
    f = s.split(" ")
    idx = _index(end + _svs(f[0])[0], f[1])
    n = len(idx)
    c = _unzrle(f[2], n)
    if len(f) < 4:
        return [[i, x, x, x, x, 0, 0, 0, 0] for i, x in zip(idx, c)]
    sp, q = _unzrle(f[3], n), _unzrle(f[4], n)
    rows = {i: [i, x, x, x, x, x - d, qq, 0, 0] for i, x, d, qq in zip(idx, c, sp, q)}
    u = _uvs(f[5]) if len(f) > 5 else []
    at, j, k = idx[0], 0, 0
    while k < len(u):
        at += _unz(u[k])
        units, dv = u[k + 1], _unz(u[k + 2])
        k += 3
        while j + 1 < n and idx[j + 1] <= at:
            j += 1
        r = rows.get(at)
        if r is None:
            r = rows[at] = [at, None, None, None, None, None, 0, 0, 0]
        r[7] += units
        r[8] += units * (c[j] + dv)
    return [rows[i] for i in sorted(rows)]


def dec_bars(s, end, k=1):
    """Ready-made candles (or daily rows) -> rows indexed by base unit (slot * k)."""
    if not s:
        return []
    f = s.split(" ")
    full = len(f) > 3
    if full:
        o0, f = _svs(f[0])[0], f[1:]
    idx = _index(end + _svs(f[0])[0], f[1])
    n = len(idx)
    c = _unzrle(f[2], n)
    if not full:
        return [[i * k, x, x, x, x, 0, 0, 0, 0] for i, x in zip(idx, c)]
    h, lo, m = _unzrle(f[3], n, False), _unzrle(f[4], n, False), _unzrle(f[5], n, False)
    q, v = _unzrle(f[6], n), _unzrle(f[7], n, False)
    paid = _svs(f[8]) if len(f) > 8 else None
    rows, pi = [], 0
    for j, i in enumerate(idx):
        x = c[j]
        pv = 0
        if paid is not None and v[j]:
            pv = v[j] * (x + paid[pi])
            pi += 1
        lo_j = x - lo[j]
        rows.append([i * k, x + o0 if j == 0 else x, x + h[j], lo_j, x, lo_j - m[j], q[j], v[j], pv])
    return rows


# ---- one item's series for the addon ---------------------------------------------------------------

def game_windows(end_h, end_d):
    """Where the addon's series start: hourly rows from h0 (a 12h boundary early enough for the 1h and
    3h windows), T12 ready-made 12h candles before that, daily rows from d0 (enough for 1d, 3d, 1w)."""
    starts = []
    for name, base, k, n, off in TIMEFRAMES:
        e = end_h if base == "h" else end_d
        if name != "12h":
            starts.append((base, (slot_of(e, k, off) - n + 1) * k + off))
    h0 = min(s for b, s in starts if b == "h") // 12 * 12
    d0 = min(s for b, s in starts if b == "d")
    return h0, h0 - T12 * 12, d0


def game_series(hourly, daily, end_h, end_d, full=True):
    """One item at one house -> (hourly string, 12h string, daily string) for the addon. Rows from
    before the windows only give the first candle its open (the close before it)."""
    h0, t0, d0 = game_windows(end_h, end_d)
    t12 = [b for b in aggregate([r for r in hourly if r[0] < h0], 12) if b[0] >= t0 // 12]
    days = [r for r in daily if d0 <= r[0] <= end_d]
    before = [r for r in daily if r[0] < d0]
    if days and before:
        days[0] = [days[0][0], before[-1][4]] + days[0][2:]
    return (enc_hourly([r for r in hourly if h0 <= r[0] <= end_h], end_h, full),
            enc_bars(t12, end_h // 12, full), enc_daily(days, end_d, full))


def game_rows(h, t, d, end_h, end_d):
    """The addon's strings back to base rows: (hourly rows with the 12h candles before them, daily rows)."""
    return dec_bars(t, end_h // 12, 12) + dec_hourly(h, end_h), dec_bars(d, end_d)


def build(hourly, daily, tf, end_h, end_d, n=None):
    """The candles of one timeframe in its window (n slots, the game's by default)."""
    name, base, k, n0, off = TF[tf]
    rows, e = (hourly, end_h) if base == "h" else (daily, end_d)
    end = slot_of(e, k, off)
    return window(aggregate(rows, k, off), end, n or n0), end


def auto(hourly, daily, end_h, end_d):
    counts = []
    for name, *_ in TIMEFRAMES:
        bars, _end = build(hourly, daily, name, end_h, end_d)
        counts.append((name, len(bars), sum(1 for b in bars if moves(b))))
    return auto_pick(counts)


def slot_start(tf, slot):
    """The time a candle starts (unix seconds, UTC)."""
    name, base, k, n, off = TF[tf]
    return (slot * k + off) * (HOUR if base == "h" else DAY)

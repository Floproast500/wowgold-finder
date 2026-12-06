"""Auction house snapshots: download, store, and turn into per-item price stats.

Endpoints (dynamic-forever-{region} namespace, community-discovered):
  /data/wow/ruleset/{rid}/auctions/                    index of houses (trailing slash required)
  /data/wow/ruleset/{rid}/auctions/{house}             item auctions (gear etc.), hourly
  /data/wow/ruleset/{rid}/auctions/{house}/commodities stackables (mats, consumables), hourly

Blizzard does not publish sales, so sales are estimated: when an auction that still had
hours left disappears between two hourly snapshots (or its quantity drops), it most likely
sold. Cancelled-and-reposted auctions also count, so treat it as an upper bound.
"""
import math
import statistics
import time
from collections import Counter, defaultdict

from . import config
from .blizzard import ApiError

FEEDS = ("items", "commodities")
MAX_DIFF_GAP = 3 * 3600      # only diff snapshots taken at most 3h apart
# a vanished listing only counts as sold if it was priced within this factor of the market
SOLD_TOLERANCE = {"commodities": 1.15, "items": 1.25}
ANCHOR_FACTOR = 2.5          # ...and within this factor of the same item at another house
MIN_SALES_HOURS = 6          # hours an item must be watched before its sales numbers count
# "sales ✓" needs this many separate auctions sold, in this many different snapshot pairs
MIN_SOLD_AUCTIONS = 3
MIN_SOLD_EVENTS = 2
# single gear items need more: one seller cancelling and re-posting at a higher price looks
# just like a sale on a busy gear market, so require more sales, spread over more hours
MIN_SOLD_AUCTIONS_GEAR = 5
MIN_SOLD_EVENTS_GEAR = 3
# an item listed this long (hours) with no sale at a market price is treated as not selling
NO_SALES_HOURS = {"commodities": 24, "items": 72}
HISTORY_KEEP_DAYS = 14
LIQUID_LISTINGS = 3   # gear needs this many listings to be tracked hourly / analysed for trends
# a lone gear listing with no other house to compare against only counts as sold if it's
# priced like gear actually sells (about the 95th percentile of sale price / vendor price)
LONE_VENDOR_MULTIPLE = 30
THIN_GEAR_LISTINGS = 5      # gear markets this thin get cancel-and-repost checks
BIG_LOT_MIN = 100           # a stack this big (and 5x the usual stack) is a "big lot"
REPOST_SHARE = 0.8          # re-listing this share of a vanished lot means it was cancelled
COMMON_STACKS = {1, 5, 10, 20, 25, 50, 100, 200, 250, 1000}
HIST_MIN_POINTS = 3
HIST_MAX_AGE = 6 * 3600     # the newest history point must be this recent to count
RECENT_HOURS = 6
# The cautious sales rate is meant to be beaten 80% of the time. Measured over every hour of
# 2-5 Dec 2026 (docs/BACKTEST.md): proven gear beat its raw bound only 53% of the time (78%
# at x0.6), Blackwater goods 69% (82% at x0.6); faction goods were fine (87%).
GEAR_RATE = 0.6
BLACKWATER_RATE = 0.6
# Market value is never far above the cheapest listing: past this, buyers paid near the cheapest
# (5 Dec sales: gear above 3x sold near the cheapest 30 of 36 times; goods only past 10x)
MV_CHEAPEST_CAP = {"items": 3, "commodities": 10}
# The sell price follows the price trend down over the hours it takes to sell, but never below this
# share of what buyers paid. Backtest, 3-4 Dec 2026, every 2nd hour, proven items listed then, against
# the next 24 h of sales: with no floor, items the trend cut by over 30% sold within a day 99% of the
# time and buyers paid twice the price (Linen: 15c against 31c paid). Floored at 0.8, they still sold
# 98% of the time (91% over all proven items, as before), 37% more gold per unit listed; 0.9 and no
# trend at all sold 1.4-3 points less often.
PROJECTION_FLOOR = 0.8


def copper(x):
    """Copper as a whole number, halves up: the one rounding for every price the app shows or sends
    (the web app's Math.round and the addon's ns.Copper give the same). None stays None."""
    return None if x is None else int(math.floor(x + 0.5))


def typical_price(weighted, hourly):
    """The lower of the unit-weighted average and the median hour's average price: a single
    hour of unusual sales can't lift the price buyers "usually" pay."""
    if not hourly:
        return weighted
    return min(weighted, statistics.median(hourly))


def proven(feed, events, auctions):
    """Enough real sales for "sales ✓": separate auctions sold, in separate snapshot hours.
    The Market applies it with the single biggest hour left out, so one burst can't prove
    an item on its own."""
    if feed == "items":
        return events >= MIN_SOLD_EVENTS_GEAR and auctions >= MIN_SOLD_AUCTIONS_GEAR
    return events >= MIN_SOLD_EVENTS and auctions >= MIN_SOLD_AUCTIONS


def poisson_lower(k, z=0.8416):
    """80% one-sided lower confidence bound of a Poisson count (Wilson-Hilferty)."""
    if k <= 0:
        return 0.0
    return max(0.0, k * (1 - 1 / (9 * k) - z / (3 * math.sqrt(k))) ** 3)


def make_key(item):
    """Group auctions of the same item. Gear can carry bonus lists (e.g. random
    suffixes), which change its value, so those are kept apart."""
    parts = [str(item["id"])]
    if item.get("bonus_lists"):
        parts.append("b" + ".".join(str(b) for b in sorted(item["bonus_lists"])))
    if item.get("pet_species_id"):
        parts.append(f"p{item['pet_species_id']}")
    return ":".join(parts)


def parse_auctions(rows):
    """-> list of (auction_id, item_id, key, quantity, unit_price, time_left). Bid-only skipped."""
    out = []
    for a in rows or []:
        item = a.get("item") or {}
        iid = item.get("id")
        if not iid:
            continue
        qty = int(a.get("quantity") or 1)
        unit = a.get("unit_price")
        if unit is None and a.get("buyout"):
            unit = math.ceil(a["buyout"] / max(qty, 1))
        if not unit:
            continue
        out.append((int(a["id"]), int(iid), make_key(item), qty, int(unit), a.get("time_left") or ""))
    return out


# ---- price math --------------------------------------------------------------------

def market_value(ladder, feed=None):
    """Robust 'typical cheapest price' from a sorted [(unit_price, qty)] ladder, similar
    to TSM's market value: average the cheapest 15-30% of units, stop at a >20% price
    jump, then drop outliers beyond 1.5 standard deviations. With a feed, capped at a multiple of
    the cheapest listing so a wall of silly asks can't set it. The addon's live scans use the same
    rule (Core.lua ns.MarketValue; a test keeps the two equal)."""
    total = sum(q for _, q in ladder)
    if not total:
        return None
    lo, hi = 0.15 * total, 0.30 * total
    picked, cum, prev = [], 0, None
    for p, q in ladder:
        if picked and cum >= hi:
            break
        if picked and cum >= lo and p > prev * 1.2:
            break
        picked.append((p, q))
        cum += q
        prev = p
    n = sum(q for _, q in picked)
    mean = sum(p * q for p, q in picked) / n
    sd = math.sqrt(sum(q * (p - mean) ** 2 for p, q in picked) / n)
    kept = [(p, q) for p, q in picked if abs(p - mean) <= 1.5 * sd] or picked
    mv = copper(sum(p * q for p, q in kept) / sum(q for _, q in kept))
    return min(mv, MV_CHEAPEST_CAP[feed] * ladder[0][0]) if feed in MV_CHEAPEST_CAP else mv


def build_ladders(rows):
    """rows of (key, qty, unit_price) -> {key: sorted [(price, qty)]} merging equal prices."""
    acc = defaultdict(Counter)
    for key, qty, price in rows:
        acc[key][price] += qty
    return {k: sorted(c.items()) for k, c in acc.items()}


# ---- fetching & ingesting ------------------------------------------------------------

def fetch_house_index(client, ruleset):
    d = client.get_json(f"/data/wow/ruleset/{ruleset}/auctions/", "dynamic")
    return [{"id": h.get("id"), "name": h.get("name")} for h in d.get("auctions", [])]


def _last_ts(db, region, house, feed):
    return db.scalar("SELECT MAX(ts) FROM snapshots WHERE region=? AND house_id=? AND feed=?",
                     (region, house, feed))


def fetch_feed(client, db, region, ruleset, house, feed, last=None):
    """Download one feed if it changed since the newest snapshot in db (or since `last` when
    there's no db: the shared feed's collector). Returns (ts, parsed rows) or None if unchanged."""
    path = f"/data/wow/ruleset/{ruleset}/auctions/{house}"
    if feed == "commodities":
        path += "/commodities"
    if db is not None:
        last = _last_ts(db, region, house, feed)
    try:
        resp = client.get(path, "dynamic", if_modified_since=last)
    except ApiError as e:
        if e.status == 404:
            return None  # e.g. Hardcore houses before Hardcore launched
        raise
    if resp.status == 304:
        return None
    data = resp.data or {}
    rows = data.get("auctions")
    if isinstance(rows, dict):  # a link rather than inline data; houses can also omit it
        rows = []
    ts = resp.last_modified or int(time.time())
    if last and ts <= last:
        return None
    return ts, parse_auctions(rows or [])


def infer_sales(prev, now, feed, coverage, anchor=None, vendor=None, lots=None):
    """Which units in the previous snapshot were most likely bought.

    prev:   [(auction_id, key, qty, unit_price, time_left)] from the previous snapshot
    now:    [(auction_id, item_id, key, qty, unit_price, time_left)] from this snapshot
    anchor: {key: price of the same item at another auction house} (optional)
    vendor: {item_id: vendor sell price} (optional; judges lone gear listings)
    lots:   if a list, (key, qty, price) of vanished listings counted as sold is appended,
            so the next hour can take the sale back if they come back (re-listed)
    Returns {key: [units, copper_paid, auctions]}.

    A listing that disappears was bought, cancelled or expired; only "bought" is wanted.
      - expiry: only listings that still had >=2h left (LONG/VERY_LONG) can count;
      - cheapest-first: buyers take the cheapest of identical goods first (stackable
        goods, and gear with the same bonuses), so if a cheaper identical listing survived
        untouched, a pricier one that vanished was cancelled, not bought;
      - reposts: a listing that vanished while the seller re-listed it (same odd quantity,
        a big lot split into big stacks, or gear on a thin market) was cancelled;
      - overpriced: a listing priced far above the market (judged against this house AND
        another house, so a lone seller can't be their own reference) didn't sell;
      - lone gear: one or two listings with no other house to compare against only count
        when priced like gear really sells (up to 30x vendor price).
    """
    safe = {"VERY_LONG"} if coverage > 2 * 3600 else {"LONG", "VERY_LONG"}
    now_by_id = {a[0]: a for a in now}
    prev_ids = {p[0] for p in prev}
    fresh = defaultdict(list)  # new auctions per key: [qty, price, used]
    for a in now:
        if a[0] not in prev_ids:
            fresh[a[2]].append([a[3], a[4], False])
    by_key = defaultdict(list)
    for p in prev:
        by_key[p[1]].append(p)

    tolerance = SOLD_TOLERANCE[feed]
    out = {}
    for key, rows in by_key.items():
        ref = market_value(build_ladders((key, q, pr) for _a, _k, q, pr, _t in rows)[key])
        if anchor and anchor.get(key):
            ref = min(ref, anchor[key] * ANCHOR_FACTOR)
        # identical listings are bought cheapest-first: anything pricier than a listing that
        # was left untouched was cancelled, not bought
        untouched = [pr for aid, _k, q, pr, _t in rows if aid in now_by_id and now_by_id[aid][3] >= q]
        floor = min(untouched, default=math.inf)
        cheapest_new = min((c[1] for c in fresh.get(key, ())), default=math.inf)
        cheapest_prev = min(pr for _a, _k, _q, pr, _t in rows)
        stacks = sorted(q for _a, _k, q, _p, _t in rows)
        usual = stacks[len(stacks) // 2]
        qty_count = Counter(stacks)
        vanished_at = Counter(pr for aid, _k, _q, pr, _t in rows if aid not in now_by_id)
        lone_gear = feed == "items" and len(rows) <= 2 and not (anchor and anchor.get(key))
        vend = (vendor or {}).get(int(key.split(":")[0])) if vendor is not None else None
        units = value = auctions = 0
        for aid, _k, qty, price, tl in sorted(rows, key=lambda r: r[3]):
            if price > ref * tolerance or price > floor:
                continue
            cur = now_by_id.get(aid)
            if cur is None:
                if tl not in safe:
                    continue
                if lone_gear and vendor is not None and (not vend or price > vend * LONE_VENDOR_MULTIPLE):
                    continue  # nothing to judge a lone listing by: assume cancelled
                if _reposted(feed, key, rows, fresh.get(key, ()), qty, price, usual, qty_count,
                             cheapest_prev, cheapest_new, vanished_at):
                    continue
                sold = qty
                if lots is not None and _watch_lot(feed, key, rows, qty, usual):
                    lots.append((key, qty, price))
            else:
                sold = max(0, qty - cur[3])
            if sold:
                units += sold
                value += sold * price
                auctions += 1
        if units:
            out[key] = [units, value, auctions]
    return out


def _reposted(feed, key, rows, fresh, qty, price, usual, qty_count, cheapest_prev, cheapest_new, vanished_at=Counter()):
    """Did the seller cancel this vanished listing and list it again in the same hour?
    Marks the matching new listings as used."""
    if feed == "items":
        if len(rows) > THIN_GEAR_LISTINGS:
            # busy gear market: others post identical items all the time, so one piece coming
            # back proves nothing. But several vanishing at one price and as many coming back
            # at exactly that price is one seller cancelling and relisting.
            if vanished_at[price] < 2:
                return False
            c = next((c for c in fresh if not c[2] and c[0] == qty and c[1] == price), None)
            if c:
                c[2] = True
                return True
            return False
        # the same item back on a thin market at a similar or lower price (undercut repost)
        c = next((c for c in fresh if not c[2] and c[0] == qty and c[1] <= price * 1.10), None)
        if c:
            c[2] = True
            return True
        return False
    # goods: a big lot split into big stacks at a similar or lower price
    if qty >= max(BIG_LOT_MIN, 5 * usual):
        big = [c for c in fresh if not c[2] and c[1] <= price * 1.05 and c[0] >= qty * 0.25]
        if sum(c[0] for c in big) >= REPOST_SHARE * qty:
            for c in big:
                c[2] = True
            return True
    # the same odd quantity back at a similar or lower price (common stack sizes are ambiguous)
    if qty not in COMMON_STACKS and qty_count[qty] <= 2:
        c = next((c for c in fresh if not c[2] and c[0] == qty and c[1] <= price * 1.05), None)
        if c:
            c[2] = True
            return True
    # the classic undercut: the cheapest stack re-posted as the new cheapest
    if price <= cheapest_prev:
        c = next((c for c in fresh if not c[2] and c[0] == qty and c[1] == cheapest_new and c[1] <= price), None)
        if c:
            c[2] = True
            return True
    return False


def _watch_lot(feed, key, rows, qty, usual):
    """Vanished listings worth checking again next hour for a late re-post."""
    if feed == "items":
        return len(rows) <= THIN_GEAR_LISTINGS
    return qty >= max(BIG_LOT_MIN, 5 * usual)


def retract_reposted(prev_lots, now, prev_ids):
    """Sales booked last hour that came back this hour (cancelled, then re-listed later):
    -> {key: [units, value, auctions]} to take back."""
    fresh = defaultdict(list)
    for a in now:
        if a[0] not in prev_ids:
            fresh[a[2]].append([a[3], a[4], False])
    out = {}
    for key, qty, price in prev_lots:
        cands = fresh.get(key, ())
        if ":" in key or qty == 1:  # gear: the same item back at a similar or lower price
            c = next((c for c in cands if not c[2] and c[0] == qty and c[1] <= price * 1.10), None)
            hit = [c] if c else []
        else:  # goods: most of the lot back in big stacks at a similar or lower price
            hit = [c for c in cands if not c[2] and c[1] <= price * 1.05 and c[0] >= qty * 0.25]
            if sum(c[0] for c in hit) < REPOST_SHARE * qty:
                hit = []
        if hit:
            for c in hit:
                c[2] = True
            r = out.setdefault(key, [0, 0, 0])
            r[0] += qty
            r[1] += qty * price
            r[2] += 1
    return out


def _anchor(db, region, house, ts):
    """The cheapest reference for each item at the other tracked auction houses: its latest
    market value, its cheapest listing right now, or what buyers paid there in the day before
    ts (the snapshot's time, so replaying the same hours later gives the same sales)."""
    anchor = {}

    def take(key, v):
        if v and (key not in anchor or v < anchor[key]):
            anchor[key] = v
    for other, ts in db.q("SELECT house_id, MAX(ts) FROM snapshots WHERE region=? AND house_id<>? "
                          "GROUP BY house_id", (region, house)):
        for key, mv in db.rows("SELECT item_key, market_value FROM price_history WHERE region=? AND "
                               "house_id=? AND ts=?", (region, other, ts)):
            take(key, mv)
    for key, ask in db.rows("SELECT item_key, MIN(unit_price) FROM listings WHERE region=? AND house_id<>? "
                            "GROUP BY item_key", (region, house)):
        take(key, ask)
    since = int(ts) - 86400
    for key, u, v in db.rows("SELECT item_key, SUM(units), SUM(value) FROM sales WHERE region=? AND house_id<>? "
                             "AND ts>=? GROUP BY item_key", (region, house, since)):
        if u:
            take(key, v / u)
    return anchor


def listings_key(region, house, feed):
    """kv key: the snapshot time the stored listings belong to (written with them). Hours can
    arrive from two places (your own checks and the shared feed), so the newest snapshot row
    isn't always the one the listings came from."""
    return f"listings_ts:{region}:{house}:{feed}"


def ingest(db, region, house, feed, ts, parsed, keep=()):
    """Replace the stored listings for this feed, infer sales against the previous
    snapshot and append price history. Sales are only inferred when the stored listings are
    the previous snapshot's: anything else (a gap, listings from another hour) is a fresh start,
    and last hour's vanished lots go with it."""
    prev_ts = _last_ts(db, region, house, feed)
    sold = {}
    coverage = 0
    stored = db.kv_get(listings_key(region, house, feed))  # None: written before 1.12, by this function
    if prev_ts and 0 < ts - prev_ts <= MAX_DIFF_GAP and stored in (None, prev_ts):
        coverage = ts - prev_ts
        prev = [tuple(r) for r in db.q(
            "SELECT auction_id, item_key, quantity, unit_price, time_left FROM listings "
            "WHERE region=? AND house_id=? AND feed=?", (region, house, feed))]
        vendor = {r[0]: r[1] for r in db.rows("SELECT id, sell_price FROM items")}
        lots = []
        sold = infer_sales(prev, parsed, feed, coverage, _anchor(db, region, house, ts), vendor, lots)
        survival = survival_counts(prev, parsed, coverage)
        # sales booked last hour whose goods came back this hour were cancellations
        retract = retract_reposted([tuple(x) for x in (db.kv_get(f"vanished:{region}:{house}:{feed}") or [])],
                                   parsed, {p[0] for p in prev})
        db.kv_set(f"vanished:{region}:{house}:{feed}", lots[:5000])
    else:
        survival, retract = {}, {}
        # a fresh start: lots booked against some older snapshot must not be matched next hour
        db.x("DELETE FROM kv WHERE key=?", (f"vanished:{region}:{house}:{feed}",))
    sales = {k: v[0] for k, v in sold.items()}

    ladders = build_ladders((k, q, p) for _a, _i, k, q, p, _t in parsed)
    counts = Counter(k for _a, _i, k, _q, _p, _t in parsed)
    stats = [(region, house, k, ts, lad[0][0], market_value(lad, feed), sum(q for _, q in lad), counts[k])
             for k, lad in ladders.items()]
    # Hourly history only for markets worth charting: all stackable goods, gear with several
    # listings, and watched items. Single-listing gear (most keys) only gets daily candles.
    history = [h for h in stats if feed == "commodities" or h[7] >= LIQUID_LISTINGS or h[2] in keep]
    day = ts - ts % 86400
    daily = [(region, house, k, day, mv, mv, mv, mv, mn, qty, 1, sales.get(k, 0))
             for (_r, _h, k, _t, mn, mv, qty, _n) in stats]
    # items that sold out completely still need their sales counted
    daily += [(region, house, k, day, None, None, None, None, None, 0, 0, u)
              for k, u in sales.items() if k not in ladders]
    cutoff = ts - HISTORY_KEEP_DAYS * 86400
    with db.tx():
        db.x("DELETE FROM listings WHERE region=? AND house_id=? AND feed=?", (region, house, feed))
        db.many("INSERT INTO listings VALUES (?,?,?,?,?,?,?,?,?)",
                [(region, house, feed, a, i, k, q, p, t) for a, i, k, q, p, t in parsed])
        db.kv_set(listings_key(region, house, feed), ts)
        db.x("INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?,?,?,?)",
             (region, house, feed, ts, int(time.time()), len(parsed), coverage))
        db.many("INSERT OR REPLACE INTO price_history VALUES (?,?,?,?,?,?,?,?)", history)
        db.many("INSERT INTO sales VALUES (?,?,?,?,?,?,?,?)",
                [(region, house, feed, k, ts, u, v, n) for k, (u, v, n) in sold.items()])
        db.many(DAILY_UPSERT, daily)
        if retract and prev_ts:
            for k, (u, v, n) in retract.items():
                db.x("UPDATE sales SET units=units-?, value=value-?, auctions=auctions-? WHERE region=? AND "
                     "house_id=? AND feed=? AND item_key=? AND ts=?", (u, v, n, region, house, feed, k, prev_ts))
                db.x("UPDATE price_daily SET sold=MAX(0, sold-?) WHERE region=? AND house_id=? AND item_key=? AND day=?",
                     (u, region, house, k, prev_ts - prev_ts % 86400))
            db.x("DELETE FROM sales WHERE region=? AND house_id=? AND feed=? AND ts=? AND units<=0",
                 (region, house, feed, prev_ts))
        db.many(SURVIVAL_UPSERT, [(region, house, feed, b, day, n, g, h) for b, (n, g, h) in survival.items()])
        db.x("DELETE FROM survival WHERE region=? AND house_id=? AND day<?", (region, house, cutoff - 86400))
        for table in ("price_history", "sales", "snapshots"):
            db.x(f"DELETE FROM {table} WHERE region=? AND house_id=? AND ts<?", (region, house, cutoff))
        db.x("DELETE FROM price_daily WHERE region=? AND house_id=? AND day<?",
             (region, house, ts - DAILY_KEEP_DAYS * 86400))
        # gear variants (random suffixes etc.) are too many to keep for a year
        db.x("DELETE FROM price_daily WHERE region=? AND house_id=? AND day<? AND item_key LIKE '%:%'",
             (region, house, ts - HISTORY_KEEP_DAYS * 86400))
    return len(parsed)


# ---- how fast cheap listings disappear ("likely gone") ----------------------------------

# discount buckets: listing price / market value below 50%, 70%, 85%, 95%
DISCOUNT_BUCKETS = (0.50, 0.70, 0.85, 0.95)
MIN_SURVIVAL_SEEN = 20  # listings needed before a bucket's disappearance rate is used


def discount_bucket(price, mv):
    if not mv or not price:
        return None
    ratio = price / mv
    for i, limit in enumerate(DISCOUNT_BUCKETS):
        if ratio < limit:
            return i
    return None


def liquidity_tier(listings):
    """0: one or two listings, 1: 3-9, 2: 10-49, 3: 50 or more."""
    return 0 if listings <= 2 else 1 if listings < 10 else 2 if listings < 50 else 3


def survival_counts(prev, now, coverage):
    """For listings priced under market value in the previous snapshot (with hours left, so
    they couldn't simply expire): how many there were and how many were gone (bought or
    pulled) by this one, per liquidity tier and discount bucket (code = tier * 10 + bucket).
    -> {code: (seen, gone, listing-hours watched)}"""
    now_ids = {a[0] for a in now}
    by_key = defaultdict(list)
    for p in prev:
        by_key[p[1]].append(p)
    out = defaultdict(lambda: [0, 0, 0.0])
    gap_h = coverage / 3600
    for key, rows in by_key.items():
        if len(rows) < 2:
            continue  # a lone listing is its own market value
        mv = market_value(build_ladders((key, q, pr) for _a, _k, q, pr, _t in rows)[key])
        tier = liquidity_tier(len(rows))
        for aid, _k, _q, price, tl in rows:
            b = discount_bucket(price, mv)
            if b is None or tl not in ("LONG", "VERY_LONG"):
                continue
            c = out[tier * 10 + b]
            c[0] += 1
            c[1] += aid not in now_ids
            c[2] += gap_h
    return {b: tuple(v) for b, v in out.items()}


SURVIVAL_UPSERT = """
INSERT INTO survival VALUES (?,?,?,?,?,?,?,?)
ON CONFLICT(region, house_id, feed, bucket, day) DO UPDATE SET
    seen = seen + excluded.seen, gone = gone + excluded.gone, gap_h = gap_h + excluded.gap_h
"""


def gone_rates(db, region, house, since):
    """{(feed, code): disappearance rate per hour} from the listings watched since `since`,
    where code = liquidity tier * 10 + discount bucket. Codes with too few listings borrow
    the rate of the same discount bucket over all tiers, then of the whole feed;
    (feed, None) is the whole feed's rate."""
    acc = defaultdict(lambda: [0, 0, 0.0])
    for feed, code, seen, gone, gap_h in db.q(
            "SELECT feed, bucket, SUM(seen), SUM(gone), SUM(gap_h) FROM survival WHERE region=? AND "
            "house_id=? AND day>=? GROUP BY feed, bucket", (region, house, since - since % 86400)):
        for k in ((feed, code), (feed, ("bucket", code % 10)), (feed, None)):
            acc[k][0] += seen or 0
            acc[k][1] += gone or 0
            acc[k][2] += gap_h or 0

    def rate(seen, gone, gap_h):
        if seen < MIN_SURVIVAL_SEEN or not gap_h:
            return None
        frac = min(gone / seen, 0.999)
        return -math.log(1 - frac) / (gap_h / seen)

    rates = {k: rate(*v) for k, v in acc.items()}
    out = {}
    for (feed, code), r in rates.items():
        if isinstance(code, int):
            if r is None:
                r = rates.get((feed, ("bucket", code % 10)))
            if r is None:
                r = rates.get((feed, None))
            out[(feed, code)] = r
        elif code is None:
            out[(feed, None)] = r
    return out


# ---- when Blizzard publishes ---------------------------------------------------------

PUBLISH_SPREAD = 600  # seconds: a house whose snapshots wander more than this has no fixed minute


def publish_offset(stamps):
    """Second within the hour a house publishes at, from its recent snapshot times, or None
    if it hasn't been regular (or there are too few snapshots to tell)."""
    if len(stamps) < 3:
        return None
    offs = sorted(t % 3600 for t in stamps)
    # the offsets may wrap around the hour (e.g. :59 and :01): rotate to the widest gap
    gaps = [(offs[(i + 1) % len(offs)] - offs[i]) % 3600 for i in range(len(offs))]
    start = (gaps.index(max(gaps)) + 1) % len(offs)
    rotated = [(o - offs[start]) % 3600 for o in offs]
    if max(rotated) > PUBLISH_SPREAD:
        return None
    return (offs[start] + statistics.median(rotated)) % 3600


def next_publish(db, houses):
    """Earliest time one of these (region, house) pairs is expected to publish its next
    snapshot, or None when no house publishes regularly. May be in the past (overdue)."""
    best = None
    for region, house in houses:
        stamps = [r[0] for r in db.q("SELECT DISTINCT ts FROM snapshots WHERE region=? AND house_id=? "
                                     "ORDER BY ts DESC LIMIT 12", (region, house))]
        off = publish_offset(stamps)
        if off is None:
            continue
        last = stamps[0]
        due = last - last % 3600 + off
        while due <= last + 1800:
            due += 3600
        best = due if best is None else min(best, due)
    return best


DAILY_KEEP_DAYS = 400
DAILY_UPSERT = """
INSERT INTO price_daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(region, house_id, item_key, day) DO UPDATE SET
    open = COALESCE(open, excluded.open),
    high = MAX(COALESCE(high, excluded.high), COALESCE(excluded.high, high)),
    low = MIN(COALESCE(low, excluded.low), COALESCE(excluded.low, low)),
    close = COALESCE(excluded.close, close),
    min_low = MIN(COALESCE(min_low, excluded.min_low), COALESCE(excluded.min_low, min_low)),
    qty_sum = qty_sum + excluded.qty_sum,
    points = points + excluded.points,
    sold = sold + excluded.sold
"""


def prune_untracked(db, tracked):
    """Drop data for auction houses no profile uses any more (e.g. after changing faction or
    ruleset). Daily candles of plain items are kept in case you switch back."""
    for region, house in db.q("SELECT DISTINCT region, house_id FROM snapshots"):
        if (region, house) in tracked:
            continue
        with db.tx():
            for table in ("listings", "price_history", "sales", "snapshots"):
                db.x(f"DELETE FROM {table} WHERE region=? AND house_id=?", (region, house))
            db.x("DELETE FROM price_daily WHERE region=? AND house_id=? AND item_key LIKE '%:%'",
                 (region, house))
            for feed in FEEDS:
                db.x("DELETE FROM kv WHERE key IN (?, ?)",
                     (listings_key(region, house, feed), f"vanished:{region}:{house}:{feed}"))


def refresh_house(client, db, region, ruleset, house, progress=None, keep=()):
    """Refresh both feeds of one house. A failing feed is recorded (shown in the app) and
    doesn't stop the other feed or the other houses."""
    changed = False
    for feed in FEEDS:
        if progress:
            progress(f"Downloading {feed} for auction house {house}")
        health_key = f"feed:{region}:{house}:{feed}"
        health = db.kv_get(health_key) or {}
        try:
            got = fetch_feed(client, db, region, ruleset, house, feed)
            if got:
                ts, parsed = got
                if progress:
                    progress(f"Saving {len(parsed):,} {feed} auctions for house {house}")
                ingest(db, region, house, feed, ts, parsed, keep)
                changed = True
            health.update(ok_at=int(time.time()), error=None)
        except ApiError as e:
            if e.status in (401, 403):
                raise  # bad credentials: nothing else will work either
            health.update(error=str(e), error_at=int(time.time()))
        db.kv_set(health_key, health)
    return changed


def house_item_ids(db, region, house):
    return [r[0] for r in db.q(
        "SELECT DISTINCT item_id FROM listings WHERE region=? AND house_id=?", (region, house))]


# ---- in-memory market view ------------------------------------------------------------

def listed_points(db, region, house, since, until, until_set=False):
    """{key: snapshots in which it was listed} between since and until. Whole days come from the
    daily candles (cheap); a part day at either end from the hourly points, so the watched time
    starts where the window starts (not at midnight UTC: that overstated it by up to a day and
    understated sold per day)."""
    day0 = since - since % 86400
    lo_full = day0 if since == day0 else day0 + 86400
    if until_set:
        end_day = until - until % 86400
        hi_full = end_day if until >= end_day + 86400 - 1 else end_day - 86400
    else:
        hi_full = until
    out = defaultdict(int)
    if hi_full >= lo_full:
        for key, n in db.rows("SELECT item_key, SUM(points) FROM price_daily WHERE region=? AND house_id=? AND day>=? "
                              "AND day<=? GROUP BY item_key", (region, house, lo_full, hi_full)):
            out[key] += n or 0
    spans = [(since, min(lo_full, until + 1))]
    if until_set:
        spans.append((max(hi_full + 86400, lo_full, since), until + 1))
    for a, b in spans:
        if b > a:
            for key, n in db.rows("SELECT item_key, COUNT(*) FROM price_history WHERE region=? AND house_id=? AND ts>=? "
                                  "AND ts<? GROUP BY item_key", (region, house, a, b)):
                out[key] += n
    return out


OWN_BUY_WINDOW = 2 * 3600   # your purchase shows up as a "sale" in the next snapshot or two


def apply_own_buys(db, now=None):
    """Take your own purchases (saved by the addon) back out of the inferred sales: they vanished
    from the auction house like any sale, but they were your buying, not other people's demand.
    The daily candles' sold counts lose them too, so every chart timeframe counts the same sales."""
    now = now or time.time()
    done = 0
    for region, house, iid, ts, qty in db.q("SELECT region, house_id, item_id, ts, qty FROM own_buys WHERE applied=0"):
        rows = db.q("SELECT rowid, units, value, auctions, item_key, ts FROM sales WHERE region=? AND house_id=? AND ts>? "
                    "AND ts<=? AND (item_key=? OR item_key LIKE ?) ORDER BY ts", (region, house, ts, ts + OWN_BUY_WINDOW,
                                                                                str(iid), f"{iid}:%"))
        if not rows:
            later = db.scalar("SELECT MAX(ts) FROM snapshots WHERE region=? AND house_id=?", (region, house), 0)
            if later > ts + OWN_BUY_WINDOW or now - ts > 2 * 86400:
                db.x("UPDATE own_buys SET applied=1 WHERE region=? AND house_id=? AND item_id=? AND ts=?",
                     (region, house, iid, ts))  # nothing was counted as a sale: nothing to undo
            continue
        left = qty
        with db.tx():
            for rowid, u, v, a, key, sts in rows:
                if left <= 0:
                    break
                take = min(left, u or 0)
                if take >= (u or 0):
                    db.x("DELETE FROM sales WHERE rowid=?", (rowid,))
                else:
                    db.x("UPDATE sales SET units=?, value=?, auctions=? WHERE rowid=?",
                         (u - take, (v or 0) - round((v or 0) * take / u), max(1, (a or 1) - round((a or 1) * take / u)), rowid))
                db.x("UPDATE price_daily SET sold=MAX(0, sold-?) WHERE region=? AND house_id=? AND item_key=? AND day=?",
                     (take, region, house, key, sts - sts % 86400))
                left -= take
            db.x("UPDATE own_buys SET applied=1 WHERE region=? AND house_id=? AND item_id=? AND ts=?",
                 (region, house, iid, ts))
        done += qty - left
    return done


class Market:
    """Current listings for one auction house plus history-derived reference prices."""

    def __init__(self, db, region, house, history_days=3, since=None, until=None):
        """since/until: the date filter (unix times). Sales, history and rates come only from
        snapshots in that range; listings are always the newest snapshot (the only one kept)."""
        self.region, self.house = region, house
        self.blackwater = house in {h["blackwater"] for h in config.HOUSES.values()}
        self.filtered = bool(since or until)
        rows = db.q("SELECT item_key, item_id, feed, quantity, unit_price, time_left FROM listings "
                    "WHERE region=? AND house_id=?", (region, house))
        self.item_of = {}
        self.feed_of = {}
        self.n_listings = Counter()
        self.cheapest_tl = {}   # time left on the cheapest listing (SHORT ones may expire first)
        cheapest = {}
        for r in rows:
            k = r["item_key"]
            self.item_of[k] = r["item_id"]
            self.feed_of[k] = r["feed"]
            self.n_listings[k] += 1
            if k not in cheapest or r["unit_price"] < cheapest[k]:
                cheapest[k] = r["unit_price"]
                self.cheapest_tl[k] = r["time_left"]
        self.ladders = build_ladders((r["item_key"], r["quantity"], r["unit_price"]) for r in rows)
        self.mv = {k: market_value(lad, self.feed_of[k]) for k, lad in self.ladders.items()}
        self.listings_ts = db.scalar("SELECT MAX(ts) FROM snapshots WHERE region=? AND house_id=?",
                                     (region, house))
        U = int(until) if until else 2 ** 40  # newest snapshot time the date filter allows
        self.until = until
        self.ts = db.scalar("SELECT MAX(ts) FROM snapshots WHERE region=? AND house_id=? AND ts<=?",
                            (region, house, U)) or self.listings_ts
        if not since:
            since = (self.ts or time.time()) - history_days * 86400
        self.since = since

        # Reference prices only from snapshots where the item had a real market (3+ listings):
        # a lone listing's price is just one seller's ask. And only while recent.
        by_key = defaultdict(list)
        for key, ts, value in db.rows("SELECT item_key, ts, market_value FROM price_history "
                                      "WHERE region=? AND house_id=? AND ts>=? AND ts<=? AND market_value IS NOT NULL "
                                      "AND num_auctions>=?", (region, house, since, U, LIQUID_LISTINGS)):
            by_key[key].append((ts, value))
        self.snapshot_count = db.scalar(
            "SELECT COUNT(DISTINCT ts / 3600) FROM snapshots WHERE region=? AND house_id=? AND ts>=? AND ts<=?",
            (region, house, since, U), 0)
        self.first_ts = db.scalar("SELECT MIN(ts) FROM snapshots WHERE region=? AND house_id=? AND ts>=? AND ts<=?",
                                  (region, house, since, U))
        newest_ok = (self.ts or time.time()) - HIST_MAX_AGE
        self.hist = {k: statistics.median(v for _t, v in pts) for k, pts in by_key.items()
                     if len(pts) >= HIST_MIN_POINTS and max(t for t, _v in pts) >= newest_ok}
        # price drift: median hourly log change of market value over the last day
        self.drift = {}
        drifts = defaultdict(list)
        day_ago = (self.ts or time.time()) - 86400
        for k, pts in by_key.items():
            pts = sorted(p for p in pts if p[0] >= day_ago and p[1] > 0)
            steps = [math.log(b[1] / a[1]) / ((b[0] - a[0]) / 3600) for a, b in zip(pts, pts[1:]) if b[0] > a[0]]
            if len(steps) >= 5:
                self.drift[k] = statistics.median(steps)
                drifts[self.feed_of.get(k, "items" if ":" in k else "commodities")].append(self.drift[k])
        self.drift_feed = {f: statistics.median(v) for f, v in drifts.items()}

        # How long each item has actually been watched while listed: snapshots in which it
        # was listed (daily candle point counts) x the typical gap between snapshots.
        gaps = {r[0]: (r[1] or 0) / max(1, r[2]) / 3600 for r in db.q(
            "SELECT feed, SUM(coverage), COUNT(*) FROM snapshots WHERE region=? AND house_id=? "
            "AND ts>=? AND ts<=? AND coverage>0 GROUP BY feed", (region, house, since, U))}
        self.coverage_hours = {r[0]: (r[1] or 0) / 3600 for r in db.q(
            "SELECT feed, SUM(coverage) FROM snapshots WHERE region=? AND house_id=? AND ts>=? AND ts<=? "
            "GROUP BY feed", (region, house, since, U))}
        # only snapshots compared with the one before count as watched (sales tracked)
        tracked = {r[0]: (r[1], r[2] or 0) for r in db.q(
            "SELECT feed, COUNT(*), SUM(coverage>0) FROM snapshots WHERE region=? AND house_id=? AND ts>=? AND ts<=? "
            "GROUP BY feed", (region, house, since, U))}
        self.tracked_ts = defaultdict(list)
        for feed, ts in db.q("SELECT feed, ts FROM snapshots WHERE region=? AND house_id=? AND ts>=? AND ts<=? AND coverage>0 "
                             "ORDER BY ts", (region, house, since, U)):
            self.tracked_ts[feed].append(ts)
        self.exposure_h = {}
        for key, points in listed_points(db, region, house, since, U, bool(until)).items():
            feed = self.feed_of.get(key, "items" if ":" in key else "commodities")
            gap = gaps.get(feed, 0)
            total, watched = tracked.get(feed, (0, 0))
            if gap and points and total:
                self.exposure_h[key] = points * gap * watched / total
        first = min((v[0] for v in self.tracked_ts.values() if v), default=None)
        self.data_hours = ((self.ts or 0) - first) / 3600 if first else 0

        self.sold = {}          # key -> {units, value, events, auctions}
        self.sold_per_day = {}  # units/day over the hours the item was watched
        self.sold_price = {}    # what buyers typically paid; only set with enough evidence
        # price per hour of sales, so one unusual hour (a single big buyer, a burst of
        # cancellations) can't set the price: the typical hour counts as much as the busiest
        hourly = defaultdict(list)
        recent_hourly = defaultdict(list)
        six_hourly = defaultdict(list)
        hour_units = defaultdict(list)      # units per sale-hour
        hour_auctions = defaultdict(dict)   # ts -> auctions sold, per key
        recent_since = (self.ts or time.time()) - 86400
        six_since = (self.ts or time.time()) - RECENT_HOURS * 3600
        for key, ts, u, v, a in db.rows("SELECT item_key, ts, units, value, auctions FROM sales WHERE region=? "
                                        "AND house_id=? AND ts>=? AND ts<=?", (region, house, since, U)):
            if u and v:
                hourly[key].append(v / u)
                hour_units[key].append(u)
                hour_auctions[key][ts] = a or 1
                if ts >= recent_since:
                    recent_hourly[key].append(v / u)
                if ts >= six_since:
                    six_hourly[key].append(v / u)
        # Sales come in bursts (one buyer clears several auctions at once), far more than a
        # Poisson process: phi = variance / mean of auctions sold per watched hour, per feed.
        self.phi = {}
        for feed, stamps in self.tracked_ts.items():
            ratios = []
            for key, by_ts in hour_auctions.items():
                if self.feed_of.get(key, "items" if ":" in key else "commodities") != feed or sum(by_ts.values()) < 5:
                    continue
                counts = [by_ts.get(t, 0) for t in stamps]
                mean = sum(counts) / len(counts)
                if mean > 0 and len(counts) >= 3:
                    ratios.append(statistics.pvariance(counts) / mean)
            self.phi[feed] = max(1.0, statistics.median(ratios)) if ratios else 3.0
        # how many independent observations the sales really are (bursts count for less)
        self.n_eff = {}
        for key, units in hour_units.items():
            feed = self.feed_of.get(key, "items" if ":" in key else "commodities")
            kish = sum(units) ** 2 / sum(u * u for u in units)
            self.n_eff[key] = min(sum(hour_auctions[key].values()) / self.phi.get(feed, 3.0), kish)
        # the highest price buyers paid in any hour, at any of your auction houses
        self.max_paid = {key: mx for key, mx in db.rows(
            "SELECT item_key, MAX(value * 1.0 / units) FROM sales WHERE region=? AND ts>=? AND ts<=? AND units>0 "
            "GROUP BY item_key", (region, since, U))}
        for key, u, v, n, a, feed in db.q(
                "SELECT item_key, SUM(units), SUM(value), COUNT(*), SUM(auctions), MAX(feed) FROM sales "
                "WHERE region=? AND house_id=? AND ts>=? AND ts<=? GROUP BY item_key", (region, house, since, U)):
            self.sold[key] = {"units": u, "value": v or 0, "events": n, "auctions": a or 0}
            exp = self.exposure_h.get(key, 0)
            if exp >= MIN_SALES_HOURS:
                self.sold_per_day[key] = u / exp * 24
                # leave-one-hour-out: still proven without its single biggest hour
                top = max(hour_auctions[key].values(), default=0)
                if v and proven(feed or self.feed_of.get(key), n - 1, (a or 0) - top):
                    self.sold_price[key] = typical_price(v / u, hourly.get(key))
        # what buyers paid in the last 24 hours (prices move; a 3-day average can be stale)
        self.sold_recent = {}
        for key, u, v in db.rows("SELECT item_key, SUM(units), SUM(value) FROM sales WHERE region=? "
                                 "AND house_id=? AND ts>=? AND ts<=? GROUP BY item_key",
                                 (region, house, (self.ts or time.time()) - 86400, U)):
            if u and v:
                self.sold_recent[key] = typical_price(v / u, recent_hourly.get(key))
        # what buyers paid in the last few hours, when there were at least two sale-hours
        self.sold_6h = {k: statistics.median(v) for k, v in six_hourly.items() if len(v) >= 2}
        for k in self.ladders:  # watched long enough, never seen selling
            if k not in self.sold and self.exposure_h.get(k, 0) >= MIN_SALES_HOURS:
                self.sold_per_day[k] = 0.0
        self.gone_rates = gone_rates(db, region, house, (self.ts or time.time()) - HISTORY_KEEP_DAYS * 86400)

    def gone_rate(self, key, price, ref=None):
        """How fast (per hour) a listing this far under its value disappears, or None. The
        value is this house's market value, or `ref` (e.g. what it sells for elsewhere)."""
        b = discount_bucket(price, ref or self.mv.get(key))
        if b is None:
            return None
        feed = self.feed_of.get(key, "items" if ":" in key else "commodities")
        code = liquidity_tier(self.n_listings.get(key, 0)) * 10 + b
        return self.gone_rates.get((feed, code), self.gone_rates.get((feed, None)))

    def still_listed(self, key, price, now=None):
        """Chance a listing at this price is still there now (the data is from self.ts)."""
        rate = self.gone_rate(key, price)
        if rate is None or not self.ts:
            return None
        age_h = max(0.0, ((now or time.time()) - (self.listings_ts or self.ts)) / 3600)
        return math.exp(-rate * age_h)

    def recent_sold_price(self, key):
        return self.sold_recent.get(key)

    def covered(self, key):
        """True once this item has been watched long enough for its sales numbers to count."""
        return self.exposure_h.get(key, 0) >= MIN_SALES_HOURS

    def has_sales_data(self):
        return any(h >= MIN_SALES_HOURS for h in self.coverage_hours.values())

    def stale(self, key):
        """Proven once, but nobody has bought it for a day (while it's listed): the proof
        has gone stale, e.g. the price fell away under it."""
        return key in self.sold_price and key in self.ladders and key not in self.sold_recent

    def evidence(self, key):
        """"sold": proven by several real purchases, the latest within a day; "no-sales":
        listed for a long time and nobody bought at a market price; "unproven": not enough
        watching yet, or the proof has gone stale."""
        if key in self.sold_price:
            return "unproven" if self.stale(key) else "sold"
        feed = self.feed_of.get(key, "items" if ":" in key else "commodities")
        if key not in self.sold and self.exposure_h.get(key, 0) >= NO_SALES_HOURS[feed]:
            return "no-sales"
        return "unproven"

    def rate_lower(self, key):
        """A cautious (80% lower-bound) daily sales rate, so a few lucky sales don't size a big
        position. Sales come in bursts, so the bound uses the effective number of independent
        observations (n_eff), not the raw count. Gear and anything at Blackwater are scaled
        down further (GEAR_RATE, BLACKWATER_RATE: measured, see above). None when the item
        hasn't been watched long enough."""
        spd = self.sold_per_day.get(key)
        if spd is None:
            return None
        n = self.n_eff.get(key, 0)
        if not n or not spd:
            return 0.0
        rate = spd * poisson_lower(n) / n
        if self.feed_of.get(key, "items" if ":" in key else "commodities") == "items":
            rate *= GEAR_RATE
        if self.blackwater:
            rate *= BLACKWATER_RATE
        return rate

    def competitor_price(self, key):
        """(price to list at, units listed below it): just under the first competitor that
        buyers won't have cleared within about a day. Tiny cheap listings that will sell
        anyway are skipped; with no sales data, you undercut the cheapest listing."""
        lad = self.ladders.get(key)
        if not lad:
            return None, 0
        day = self.rate_lower(key) or 0
        ahead = 0
        for p, q in lad:
            if ahead + q > day:
                return max(1, p - 1), ahead
            ahead += q
        return None, ahead  # everything listed sells within a day: no competitor to undercut

    def proven_cap(self, key, hours=24):
        """What buyers typically pay (typical_price), no more than in the last few hours, and
        lowered by the price trend over the time it takes to sell (never raised, and never by more
        than PROJECTION_FLOOR allows). The one projection behind every sell price: sale_price (the
        tooltip, Where to sell, Deals, Crafting, Gathering), flips and the Market's patterns."""
        sp = self.sold_price.get(key)
        if not sp:
            return None
        for x in (self.sold_recent.get(key), self.sold_6h.get(key)):
            if x:
                sp = min(sp, x)
        g = self.drift.get(key, self.drift_feed.get(self.feed_of.get(key, "items" if ":" in key else "commodities"), 0.0))
        sp *= max(PROJECTION_FLOOR, min(1.0, math.exp(g * min(hours, 48))))
        if self.stale(key) and self.mv.get(key):
            sp = min(sp, self.mv[key])  # no sale for a day: no more than today's market value
        return sp

    def unproven_cap(self, key):
        """For items without proven sales: the typical ask (current or recent), never above
        the highest price anyone actually paid at any of your auction houses. Gear nobody has
        bought anywhere gets no price at all: its 'value' would just be a seller's ask."""
        smax = self.max_paid.get(key)
        if self.feed_of.get(key, "items" if ":" in key else "commodities") == "items" and not smax:
            return None
        cands = [x for x in (self.mv.get(key), self.hist.get(key)) if x]
        if not cands:
            return None
        price = min(cands)
        return min(price, smax) if smax else price

    def sale_price(self, key, hours=24):
        """(price you can realistically sell at, evidence).

        "sold": what buyers typically paid (proven_cap), no higher than the current market
        value or just under the competition you'd have to beat (competitor_price).
        "unproven": unproven_cap, also capped by the competition. "no-sales": None.
        """
        ev = self.evidence(key)
        if ev == "no-sales":
            return None, ev
        comp, _ahead = self.competitor_price(key)
        price = self.proven_cap(key, hours)
        if price:
            mv = self.mv.get(key)
            if mv:
                price = min(price, mv)
        else:
            price = self.unproven_cap(key)
        if price and comp:
            price = min(price, comp)
        return price, ev

    def queue_ahead(self, key, price):
        """Units listed below a price, which sell before yours."""
        return sum(q for p, q in self.ladders.get(key, ()) if p < price)

    def min_price(self, key):
        lad = self.ladders.get(key)
        return lad[0][0] if lad else None

    def quantity(self, key):
        return sum(q for _, q in self.ladders.get(key, ()))

    def buy_price(self, key):
        """What one unit typically costs right now."""
        return self.mv.get(key)

    def units_available(self, key, max_price):
        return sum(q for p, q in self.ladders.get(key, ()) if p <= max_price)

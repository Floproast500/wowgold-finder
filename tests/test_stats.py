"""The statistics review's fixes: what counts as a sale, reference prices, the cautious sales
rate, sell-price caps and the Plan's expected-profit math."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import math  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

from wowgold import auctions, planner  # noqa: E402
from wowgold.db import DB  # noqa: E402


def temp_db():
    return DB(Path(tempfile.mkdtemp(prefix="wowgold-stats-")) / "t.db")


def now_rows(rows):
    """(auction_id, key, qty, price, time_left) -> the 'now' tuple shape."""
    return [(a, int(k.split(":")[0]), k, q, p, t) for a, k, q, p, t in rows]


class WhatCountsAsASale(unittest.TestCase):
    def test_cheapest_first_applies_to_identical_gear(self):
        prev = [(1, "500", 1, 100_000, "VERY_LONG"), (2, "500", 1, 150_000, "VERY_LONG"), (3, "500", 1, 160_000, "LONG")]
        now = now_rows([(1, "500", 1, 100_000, "VERY_LONG"), (3, "500", 1, 160_000, "LONG")])
        # the 15g one vanished while an identical 10g one stayed: a cancellation
        self.assertEqual(auctions.infer_sales(prev, now, "items", 3600), {})

    def test_busy_gear_relisted_at_one_price_is_a_cancellation(self):
        # 8 identical pieces; 3 vanish at 5g and 3 new ones appear at exactly 5g: one seller relisting
        others = [(i, "700", 1, 60_000 + i, "VERY_LONG") for i in range(10, 15)]
        prev = [(1, "700", 1, 50_000, "VERY_LONG"), (2, "700", 1, 50_000, "VERY_LONG"), (3, "700", 1, 50_000, "VERY_LONG")] + others
        now = now_rows(others + [(21, "700", 1, 50_000, "VERY_LONG"), (22, "700", 1, 50_000, "VERY_LONG"),
                                 (23, "700", 1, 50_000, "VERY_LONG")])
        self.assertEqual(auctions.infer_sales(prev, now, "items", 3600), {})
        # one piece vanishing and another seller's piece appearing at that price still counts as a sale
        prev1 = [(1, "700", 1, 50_000, "VERY_LONG")] + others
        now1 = now_rows(others + [(21, "700", 1, 50_000, "VERY_LONG")])
        self.assertEqual(auctions.infer_sales(prev1, now1, "items", 3600), {"700": [1, 50_000, 1]})

    def test_price_history_compacted_once_with_every_row_kept(self):
        import sqlite3
        path = Path(tempfile.mkdtemp(prefix="wowgold-stats-")) / "old.db"
        c = sqlite3.connect(str(path))
        c.executescript("""CREATE TABLE price_history (region TEXT, house_id INTEGER, item_key TEXT, ts INTEGER,
            min_price INTEGER, market_value INTEGER, quantity INTEGER, num_auctions INTEGER);
            CREATE INDEX price_history_idx ON price_history(region, house_id, ts);
            CREATE INDEX price_history_key ON price_history(region, house_id, item_key, ts);""")
        rows = [("us", 113, str(k), 1_800_000_000 + h * 3600, 90, 100 + h, 50, 5) for k in range(50) for h in range(24)]
        c.executemany("INSERT INTO price_history VALUES (?,?,?,?,?,?,?,?)", rows)
        c.commit()
        c.close()
        db = DB(path)
        self.assertIn("WITHOUT ROWID", db.scalar("SELECT sql FROM sqlite_master WHERE name='price_history'").upper())
        self.assertIsNone(db.one("SELECT 1 FROM sqlite_master WHERE name='price_history_key'"))
        self.assertIsNotNone(db.one("SELECT 1 FROM sqlite_master WHERE name='price_history_idx'"))
        self.assertEqual(sorted(tuple(r) for r in db.q("SELECT * FROM price_history")), sorted(rows))
        DB(path)  # opening again changes nothing
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM price_history"), len(rows))

    def test_your_own_buys_are_not_demand(self):
        db = temp_db()
        t0 = 1_800_000_000
        for h in range(4):
            db.x("INSERT INTO snapshots(region, house_id, feed, ts, fetched_at, n_auctions, coverage) "
                 "VALUES ('us', 113, 'commodities', ?, ?, 10, 3600)", (t0 + h * 3600, t0 + h * 3600))
        db.x("INSERT INTO sales(region, house_id, feed, item_key, ts, units, value, auctions) "
             "VALUES ('us', 113, 'commodities', '2589', ?, 25, 2500, 5)", (t0 + 3600,))
        db.x("INSERT INTO sales(region, house_id, feed, item_key, ts, units, value, auctions) "
             "VALUES ('us', 113, 'items', '15215:b1', ?, 1, 5000, 1)", (t0 + 3600,))
        day = (t0 + 3600) - (t0 + 3600) % 86400
        db.many("INSERT INTO price_daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                [("us", 113, "2589", day, 100, 100, 100, 100, 90, 50, 1, 25),
                 ("us", 113, "15215:b1", day, 5000, 5000, 5000, 5000, 5000, 1, 1, 1)])
        db.many("INSERT INTO own_buys(region, house_id, item_id, ts, qty) VALUES (?,?,?,?,?)",
                [("us", 113, 2589, t0 + 600, 20), ("us", 113, 15215, t0 + 700, 1),
                 ("us", 113, 2592, t0 + 800, 4)])          # bought, but nothing was counted as a sale
        self.assertEqual(auctions.apply_own_buys(db, now=t0 + 4 * 3600), 21)
        self.assertEqual(tuple(db.one("SELECT units, value, auctions FROM sales WHERE item_key='2589'")), (5, 500, 1))
        self.assertIsNone(db.one("SELECT 1 FROM sales WHERE item_key='15215:b1'"))   # the one piece sold was yours
        # the daily candles (the 1d, 3d and 1w charts) count the same sales as the hourly ones
        for key in ("2589", "15215:b1"):
            self.assertEqual(db.scalar("SELECT sold FROM price_daily WHERE item_key=?", (key,)),
                             db.scalar("SELECT COALESCE(SUM(units), 0) FROM sales WHERE item_key=?", (key,)), key)
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM own_buys WHERE applied=0"), 0)
        self.assertEqual(auctions.apply_own_buys(db, now=t0 + 4 * 3600), 0)          # only once

    def test_daily_candles_already_counting_your_buys_are_recounted_once(self):
        # a database from before 1.13: your buys left the sales but stayed in the daily candles
        db = temp_db()
        t0 = 1_800_000_000 - 1_800_000_000 % 86400 + 86400   # midnight: day 1 is the first whole day
        db.many("INSERT INTO sales(region, house_id, feed, item_key, ts, units, value, auctions) VALUES (?,?,?,?,?,?,?,?)",
                [("us", 113, "commodities", "2589", t0 - 3600, 7, 700, 2),            # (day 0: not whole)
                 ("us", 113, "commodities", "2589", t0 + 3600, 5, 500, 1),
                 ("us", 113, "commodities", "2589", t0 + 7200, 3, 300, 1),
                 ("us", 113, "commodities", "2592", t0 + 3600, 4, 400, 1)])
        db.many("INSERT INTO price_daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                [("us", 113, "2589", t0 - 86400, 100, 100, 100, 100, 90, 50, 1, 9),
                 ("us", 113, "2589", t0, 100, 100, 100, 100, 90, 50, 2, 28),       # 20 of them were yours
                 ("us", 113, "2592", t0, 100, 100, 100, 100, 90, 50, 1, 4)])
        db.x("INSERT INTO own_buys(region, house_id, item_id, ts, qty, applied) VALUES ('us', 113, 2589, ?, 20, 1)",
             (t0 + 3000,))
        db.x("DELETE FROM kv WHERE key='daily_sold_own_buys'")
        db2 = DB(db.path)
        self.assertEqual(db2.scalar("SELECT sold FROM price_daily WHERE item_key='2589' AND day=?", (t0,)), 8)
        self.assertEqual(db2.scalar("SELECT sold FROM price_daily WHERE item_key='2589' AND day=?", (t0 - 86400,)), 9)
        self.assertEqual(db2.scalar("SELECT sold FROM price_daily WHERE item_key='2592'"), 4)   # not yours: untouched
        db2.x("UPDATE price_daily SET sold=99 WHERE item_key='2589' AND day=?", (t0,))
        self.assertEqual(DB(db.path).scalar("SELECT sold FROM price_daily WHERE item_key='2589' AND day=?", (t0,)), 99)

    def test_lone_gear_needs_an_anchor_or_a_sane_price(self):
        prev = [(1, "600", 1, 500_000, "VERY_LONG")]  # 50g lone listing, vendor price 1s
        vendor = {600: 100}
        self.assertEqual(auctions.infer_sales(prev, [], "items", 3600, vendor=vendor), {})
        cheap = [(1, "600", 1, 2_000, "VERY_LONG")]  # 20s = 20x vendor: plausible
        self.assertEqual(auctions.infer_sales(cheap, [], "items", 3600, vendor=vendor), {"600": [1, 2_000, 1]})
        # another house sells it around 40g: then 50g is within the normal tolerance
        self.assertEqual(auctions.infer_sales(prev, [], "items", 3600, anchor={"600": 400_000}, vendor=vendor),
                         {"600": [1, 500_000, 1]})

    def test_big_lot_split_into_big_stacks_is_a_repost(self):
        prev = [(1, "3464", 7200, 45, "VERY_LONG")] + [(10 + i, "3464", 200, 46, "VERY_LONG") for i in range(6)]
        now = now_rows([(10 + i, "3464", 200, 46, "VERY_LONG") for i in range(6)]
                       + [(100, "3464", 4499, 45, "VERY_LONG"), (101, "3464", 4411, 45, "VERY_LONG")])
        self.assertEqual(auctions.infer_sales(prev, now, "commodities", 3600), {})

    def test_ordinary_goods_sales_still_count(self):
        # copper: a common 20-stack sold while others post new 20-stacks (new supply, not reposts)
        prev = [(i, "2770", 20, 30 + i, "VERY_LONG") for i in range(10)]
        now = now_rows([(i, "2770", 20, 30 + i, "VERY_LONG") for i in range(1, 10)]
                       + [(100 + i, "2770", 20, 31, "VERY_LONG") for i in range(3)])
        self.assertEqual(auctions.infer_sales(prev, now, "commodities", 3600), {"2770": [20, 600, 1]})

    def test_odd_quantity_back_cheaper_is_a_repost(self):
        prev = [(1, "2449", 137, 40, "VERY_LONG"), (2, "2449", 20, 41, "VERY_LONG"), (3, "2449", 20, 42, "VERY_LONG")]
        now = now_rows([(2, "2449", 20, 41, "VERY_LONG"), (3, "2449", 20, 42, "VERY_LONG"), (9, "2449", 137, 39, "VERY_LONG")])
        self.assertEqual(auctions.infer_sales(prev, now, "commodities", 3600), {})

    def test_thin_gear_reposted_cheaper_is_a_repost(self):
        prev = [(1, "700:b12731", 1, 30_000, "VERY_LONG"), (2, "700:b12731", 1, 35_000, "VERY_LONG")]
        now = now_rows([(2, "700:b12731", 1, 35_000, "VERY_LONG"), (9, "700:b12731", 1, 24_000, "VERY_LONG")])
        self.assertEqual(auctions.infer_sales(prev, now, "items", 3600), {})

    def test_a_lot_that_comes_back_next_hour_is_taken_back(self):
        lots = [("3464", 7200, 45)]
        now = now_rows([(100, "3464", 4563, 43, "VERY_LONG"), (101, "3464", 4408, 43, "VERY_LONG")])
        self.assertEqual(auctions.retract_reposted(lots, now, set()), {"3464": [7200, 7200 * 45, 1]})
        small = now_rows([(100, "3464", 200, 43, "VERY_LONG")])
        self.assertEqual(auctions.retract_reposted(lots, small, set()), {})

    def test_ingest_retracts_last_hours_sale(self):
        db = temp_db()
        base = int(time.time()) // 3600 * 3600 - 3 * 3600
        stacks = [(10 + i, 3464, "3464", 200, 46, "VERY_LONG") for i in range(6)]
        auctions.ingest(db, "us", 116, "commodities", base, stacks + [(1, 3464, "3464", 7200, 45, "VERY_LONG")])
        auctions.ingest(db, "us", 116, "commodities", base + 3600, stacks)  # the lot vanished: "sold"
        self.assertEqual(db.scalar("SELECT SUM(units) FROM sales"), 7200)
        auctions.ingest(db, "us", 116, "commodities", base + 7200,
                        stacks + [(100, 3464, "3464", 4563, 43, "VERY_LONG"), (101, 3464, "3464", 4408, 43, "VERY_LONG")])
        self.assertEqual(db.scalar("SELECT COALESCE(SUM(units), 0) FROM sales"), 0)  # taken back

    def test_replaying_the_same_hours_later_gives_the_same_sales(self):
        """The anchor's "what buyers paid at another house in the last day" counts back from the
        snapshot's own time, not the clock: the same hours replayed a week later give the same sales."""
        from unittest import mock
        base = 1_765_000_800  # a fixed hour
        lone = [(1, 600, "600", 1, 500_000, "VERY_LONG")]  # 50g lone gear, vendor price 1s: needs an anchor

        def replay(clock):
            db = temp_db()
            db.x("INSERT INTO items (id, name, sell_price, source, fetched_at) VALUES (600, 'Gear', 100, 'forever', 0)")
            # another house sold it at 40g two hours before the first snapshot
            db.x("INSERT INTO sales VALUES ('us', 111, 'items', '600', ?, 1, 400000, 1)", (base - 7200,))
            with mock.patch("wowgold.auctions.time.time", return_value=clock):
                auctions.ingest(db, "us", 116, "items", base, lone)
                anchor = auctions._anchor(db, "us", 116, base + 3600)
                auctions.ingest(db, "us", 116, "items", base + 3600, [])  # it vanished: sold, thanks to the anchor
            return anchor, db.q("SELECT house_id, feed, item_key, ts, units, value, auctions FROM sales "
                                "WHERE house_id=116 ORDER BY ts, item_key")

        now = replay(base + 3700)
        later = replay(base + 7 * 86400)
        self.assertEqual(now[0], {"600": 400_000})
        self.assertEqual([tuple(r) for r in now[1]], [(116, "items", "600", base + 3600, 1, 500_000, 1)])
        self.assertEqual(later[0], now[0])
        self.assertEqual([tuple(r) for r in later[1]], [tuple(r) for r in now[1]])


class VendorValue(unittest.TestCase):
    def test_items_vendors_wont_buy_are_never_vendor_flips(self):
        from wowgold import analysis, config, staticdata
        db = temp_db()
        now = int(time.time())
        db.x("INSERT INTO items (id, name, quality, level, required_level, item_class, item_subclass, sell_price, "
             "purchase_price, purchase_quantity, binding, stackable, source, fetched_at) VALUES (5530, 'Blinding Powder', 'COMMON', 34, 0, 'Miscellaneous', 'Junk', 125, 500, 1, "
             "NULL, 1, 'forever', ?)", (now,))
        db.x("INSERT INTO snapshots VALUES ('us', 113, 'commodities', ?, ?, 1, 3600)", (now, now))
        db.x("INSERT INTO listings VALUES ('us', 113, 'commodities', 1, 5530, '5530', 200, 100, 'VERY_LONG')")
        m = auctions.Market(db, "us", 113)
        p = config.validate_profile({"gold": 100})
        self.assertEqual(len(analysis.vendor_flips(m, staticdata.load_items(db), p)), 1)  # before the flag
        db.x("INSERT INTO no_vendor VALUES (5530)")
        items = staticdata.load_items(db)
        self.assertEqual(items[5530]["sell_price"], 0)
        self.assertTrue(items[5530]["no_vendor"])
        self.assertEqual(analysis.vendor_flips(m, items, p), [])


class ReferencePrices(unittest.TestCase):
    def setUp(self):
        self.db = temp_db()
        self.now = int(time.time()) // 3600 * 3600
        for h in range(10):
            for feed in ("items", "commodities"):
                self.db.x("INSERT INTO snapshots VALUES ('us', 113, ?, ?, ?, 10, ?)",
                          (feed, self.now - h * 3600, self.now, 3600 if h < 7 else 0))

    def test_history_ignores_lone_listings_and_stale_points(self):
        db, now = self.db, self.now
        rows = [("lone", now - h * 3600, 500_000, 1) for h in range(5)]          # one seller's ask
        rows += [("old", now - (7 + h) * 3600, 900, 5) for h in range(3)]       # too old
        rows += [("good", now - h * 3600, 1_000 + h, 6) for h in range(4)]
        db.many("INSERT INTO price_history VALUES ('us', 113, ?, ?, 1, ?, 1, ?)", rows)
        m = auctions.Market(db, "us", 113)
        self.assertNotIn("lone", m.hist)
        self.assertNotIn("old", m.hist)
        self.assertIn("good", m.hist)

    def test_exposure_counts_only_watched_hours(self):
        db, now = self.db, self.now
        db.x("INSERT INTO listings VALUES ('us', 113, 'commodities', 1, 2770, '2770', 5, 30, 'LONG')")
        db.x("INSERT INTO price_daily VALUES ('us', 113, '2770', ?, 1, 1, 1, 1, 1, 1, 10, 0)", (now - now % 86400,))
        m = auctions.Market(db, "us", 113)
        self.assertAlmostEqual(m.exposure_h["2770"], 10 * 1 * 7 / 10, places=1)  # 7 of 10 snapshots compared

    def test_unproven_gear_without_any_sale_has_no_price(self):
        db, now = self.db, self.now
        db.x("INSERT INTO listings VALUES ('us', 113, 'items', 1, 800, '800', 1, 4_999_900, 'VERY_LONG')")
        m = auctions.Market(db, "us", 113)
        self.assertEqual(m.sale_price("800"), (None, "unproven"))
        # bought elsewhere at 15s: never valued above that
        db.x("INSERT INTO sales VALUES ('us', 116, 'items', '800', ?, 1, 1500, 1)", (now - 3600,))
        m = auctions.Market(db, "us", 113)
        self.assertEqual(m.sale_price("800")[0], 1500)


class SalesRateAndPrice(unittest.TestCase):
    def market(self, feed, key, sales, mv_points=None, listing_price=100):
        db = temp_db()
        now = int(time.time()) // 3600 * 3600
        for h in range(12):
            db.x("INSERT INTO snapshots VALUES ('us', 113, ?, ?, ?, 10, 3600)", (feed, now - h * 3600, now))
        db.x("INSERT INTO listings VALUES ('us', 113, ?, 1, 1, ?, 5, ?, 'VERY_LONG')", (feed, key, listing_price))
        db.x("INSERT INTO price_daily VALUES ('us', 113, ?, ?, 1, 1, 1, 1, 1, 1, 12, 0)", (key, now - now % 86400))
        if now % 86400 < 12 * 3600:
            db.x("INSERT INTO price_daily VALUES ('us', 113, ?, ?, 1, 1, 1, 1, 1, 1, 12, 0)", (key, now - now % 86400 - 86400))
        for h, units, price, auc in sales:
            db.x("INSERT INTO sales VALUES ('us', 113, ?, ?, ?, ?, ?, ?)", (feed, key, now - h * 3600, units, units * price, auc))
        for h, mv in (mv_points or []):
            db.x("INSERT INTO price_history VALUES ('us', 113, ?, ?, 1, ?, 50, 20)", (key, now - h * 3600, mv))
        return auctions.Market(db, "us", 113)

    def test_bursty_sales_get_a_lower_bound(self):
        steady = self.market("commodities", "a", [(h, 10, 100, 2) for h in range(1, 11)])
        bursty = self.market("commodities", "a", [(1, 90, 100, 18), (5, 10, 100, 2)])
        self.assertAlmostEqual(steady.sold_per_day["a"], bursty.sold_per_day["a"], places=5)
        self.assertLess(bursty.rate_lower("a"), steady.rate_lower("a") * 0.6)
        self.assertLess(steady.rate_lower("a"), steady.sold_per_day["a"])

    def test_gear_and_blackwater_rates_are_scaled_down(self):
        goods = self.market("commodities", "g", [(h, 1, 100, 1) for h in range(1, 9)])
        gear = self.market("items", "g", [(h, 1, 100, 1) for h in range(1, 9)])
        self.assertAlmostEqual(gear.rate_lower("g"), goods.rate_lower("g") * auctions.GEAR_RATE, places=5)
        goods.blackwater = True
        self.assertAlmostEqual(goods.rate_lower("g"), gear.rate_lower("g") / auctions.GEAR_RATE * auctions.BLACKWATER_RATE, places=5)
        self.assertTrue(auctions.Market(temp_db(), "us", 116).blackwater)
        self.assertFalse(auctions.Market(temp_db(), "us", 113).blackwater)

    def test_proof_goes_stale_after_a_day_without_a_sale(self):
        sales = [(30, 5, 200, 2), (29, 5, 200, 2), (28, 5, 200, 2), (27, 5, 200, 2)]
        m = self.market("commodities", "p", sales, listing_price=150)
        self.assertIn("p", m.sold_price)
        self.assertTrue(m.stale("p"))
        self.assertEqual(m.evidence("p"), "unproven")          # no "sales ✓" any more
        self.assertLessEqual(m.proven_cap("p"), m.mv["p"])      # and no more than today's value
        fresh = self.market("commodities", "p", sales + [(2, 5, 200, 2)], listing_price=150)
        self.assertEqual(fresh.evidence("p"), "sold")

    def test_market_value_never_far_above_the_cheapest_listing(self):
        # one piece at 1s under a wall of silly 50g asks: buyers pay near the cheapest
        self.assertEqual(auctions.market_value([(100, 1), (500_000, 40)], "items"), 300)
        self.assertEqual(auctions.market_value([(100, 1), (500_000, 40)], "commodities"), 1000)
        # a lone cheap unit under a real wall of goods is a bargain, not the market (up to 10x)
        self.assertEqual(auctions.market_value([(20, 1), (100, 30), (105, 30)], "commodities"), 100)
        self.assertEqual(auctions.market_value([(100, 50), (110, 50)], "items"), 100)  # normal markets untouched

    def test_sell_price_follows_recent_sales_and_the_trend(self):
        sales = [(10, 5, 200, 2), (9, 5, 200, 2), (8, 5, 200, 2), (3, 5, 120, 2), (1, 5, 120, 2)]
        m = self.market("commodities", "p", sales, listing_price=150)
        self.assertEqual(m.evidence("p"), "sold")
        self.assertLessEqual(m.proven_cap("p"), 120)          # last 6 hours: 120
        self.assertLessEqual(m.sale_price("p")[0], m.mv["p"])   # never above today's market value
        falling = self.market("commodities", "p", sales, mv_points=[(h, 200 - 8 * (10 - h)) for h in range(1, 11)],
                              listing_price=150)
        self.assertLess(falling.proven_cap("p", hours=24), falling.proven_cap("p", hours=1))
        # the trend lowers it, but never below 0.8x of what buyers paid lately (the 24h trend here
        # is x0.3: Linen's tooltip once read 15c while buyers paid 31c)
        self.assertLess(math.exp(falling.drift["p"] * 24), 0.5)
        self.assertAlmostEqual(falling.proven_cap("p", hours=24), 120 * auctions.PROJECTION_FLOOR)
        caps = [x for x in (falling.mv["p"], falling.competitor_price("p")[0]) if x]
        self.assertAlmostEqual(falling.sale_price("p")[0], min([120 * auctions.PROJECTION_FLOOR] + caps))

    def test_one_copper_rounding(self):
        # halves go up, as the web app's Math.round and the addon's ns.Copper (Python's round() goes to even)
        for x, want in ((0.5, 1), (1.5, 2), (2.5, 3), (30.5, 31), (176.49, 176), (-0.5, 0), (-1.5, -1), (7, 7)):
            self.assertEqual(auctions.copper(x), want, x)
        self.assertIsNone(auctions.copper(None))


class PlanMath(unittest.TestCase):
    def test_expected_sold(self):
        self.assertEqual(planner.expected_sold(10, 0, 0, 3, 48), 0)
        self.assertAlmostEqual(planner.expected_sold(5, 0, 1000, 3, 48), 5, places=3)   # plenty of buyers
        self.assertEqual(planner.expected_sold(100, 13_000, 3000, 3, 48), 0)           # stuck behind the queue
        a = planner.expected_sold(10, 0, 5, 1.0, 48)
        b = planner.expected_sold(10, 0, 5, 4.0, 48)
        self.assertGreater(a, b)  # bursty demand sells less of a fixed position
        self.assertLessEqual(planner.expected_sold(10, 3, 5, 2, 48), planner.expected_sold(10, 0, 5, 2, 48))
        self.assertAlmostEqual(planner.expected_sold(5000, 0, 2400, 3, 48), 4800, delta=150)  # normal approx

    def test_deposits_count_against_the_budget(self):
        t = ready(task_dict(1, cost=1000, profit=600, dep=600))
        out = planner.plan([t], 1500, "gold")
        self.assertTrue(out["tasks"][0].get("partial"))
        self.assertLessEqual(out["totals"]["cost"] + out["totals"]["deposits"], 1500)

    def test_unproven_gear_is_never_planned(self):
        t = ready(task_dict(1, cost=100, profit=5000, gear=True, verified=False))
        self.assertFalse(planner.plan([t], 10_000, "gold", include_unproven=True)["tasks"])
        g = ready(task_dict(2, cost=100, profit=50, gear=False, verified=False))
        self.assertTrue(planner.plan([g], 10_000, "gold", include_unproven=True)["tasks"])

    def test_thin_evidence_gets_at_most_half_the_gold(self):
        t = ready(task_dict(1, cost=10_000, profit=3000, n_eff=4))
        out = planner.plan([t], 10_000, "gold")
        self.assertLessEqual(out["totals"]["cost"], 5000)
        solid = ready(task_dict(2, cost=10_000, profit=3000, n_eff=12))
        self.assertEqual(planner.plan([solid], 10_000, "gold")["totals"]["cost"], 10_000)

    def test_gold_mode_caps_huge_returns(self):
        lottery = ready(task_dict(1, cost=10, profit=5000))      # 500x "return"
        solid = ready(task_dict(2, cost=1000, profit=900, hours=2))
        self.assertEqual(lottery["return_per_day"], planner.ROI_CAP)
        self.assertEqual(solid["return_per_day"], 0.9)

    def test_demand_model_is_used_when_rows_have_it(self):
        t = task_dict(1, cost=1000, profit=1500, units=100)
        t["demand"] = {"units": 100, "ahead": 0, "rate": 10, "phi": 3, "net_unit": 25, "dep_loss": 0}
        r = ready(t)
        sold = planner.expected_sold(100, 0, 10, 3, 48)
        self.assertAlmostEqual(r["expected"], sold * 25 + (100 - sold) * 10 * planner.SALVAGE - 1000, places=3)
        self.assertLess(r["expected"], 1500)


def task_dict(i, cost, profit, dep=0, gear=False, verified=True, n_eff=20, units=10, hours=10):
    return {"id": f"t{i}", "kind": "flip", "title": f"t{i}", "detail": "", "cost": cost, "profit": profit,
            "units": units, "play_minutes": 5, "hours_to_sell": hours, "fill": 1.0, "verified": verified,
            "buy": [("home", f"k{i}")], "sell": [("home", f"k{i}")], "scalable": True, "dep": dep, "gear": gear,
            "n_eff": n_eff,
            "steps": [{"do": "buy", "house": "home", "key": f"k{i}", "item_id": i, "qty": units, "max_price": 1}]}


def ready(t):
    """Run the planner's per-task scoring on a hand-made task."""
    planner.score_tasks([t])
    return t


if __name__ == "__main__":
    unittest.main()

"""Fixes from the December data-quality audit: trend targets nobody has paid, the track record's
average, watched hours starting at midnight, and daily candles counting the old inference."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import tempfile
import unittest
from pathlib import Path

from test_trends import StubMarket, kinds, series

from wowgold import alerts, auctions, trends
from wowgold.db import DB

H, D = 3600, 86400
DAY0 = 1_796_000_000 // D * D


class Unproven(StubMarket):
    """An item nobody has bought (cap None) or bought at most `cap`."""

    def __init__(self, cap=None, **kw):
        super().__init__(evidence="unproven", **kw)
        self.cap = cap

    def unproven_cap(self, key):
        return self.cap


class TrendTargets(unittest.TestCase):
    """Buy signals promised resale prices nobody had paid (Mercurial Gauntlets: "sell near 9.99g",
    most ever paid 3g). Without proven sales the target is capped like a flip's."""

    def setUp(self):
        self.dip = trends.analyze(series([10000 + (i % 3) * 50 for i in range(7 * 24)] + [7000]))
        self.swings = trends.analyze(series([10000 if (i // 6) % 2 else 13500 for i in range(72)]))

    def test_dip_target_capped_by_the_most_paid(self):
        sig = [s for s in trends.signals(self.dip, Unproven(cap=8000, ladder=[(7000, 30)]), "1", {}, 0.05, 10**9)
               if s["type"] == "dip"][0]
        self.assertLessEqual(sig["target"], 8000)
        self.assertEqual(sig["tone"], "buy")

    def test_no_buy_when_nobody_ever_paid(self):
        sigs = trends.signals(self.dip, Unproven(cap=None, ladder=[(7000, 30)]), "1", {}, 0.05, 10**9)
        dip = [s for s in sigs if s["type"] == "dip"][0]
        self.assertEqual(dip["tone"], "info")
        self.assertNotIn("profit", dip)
        self.assertNotIn("range", kinds(trends.signals(self.swings, Unproven(cap=None), "1", {}, 0.05, 10**9)))

    def test_range_sell_target_capped(self):
        sigs = trends.signals(self.swings, Unproven(cap=13000, ladder=[(10000, 5), (13500, 5)]), "1", {}, 0.05, 10**9)
        rng = [s for s in sigs if s["type"] == "range"]
        self.assertTrue(rng)
        self.assertLessEqual(rng[0]["sell_near"], 13000)


class TrackRecord(unittest.TestCase):
    def test_median_not_mean(self):
        db = DB(Path(tempfile.mkdtemp()) / "t.db")
        moves = [0.02, 0.03, -0.01, 0.04, 1079.0]  # one bait listing at a silly ask
        for i, m in enumerate(moves):
            db.x("INSERT INTO signal_log(region, house_id, item_key, type, tone, ts, price, outcome, hit) "
                 "VALUES ('us', 1, ?, 'dip', 'buy', ?, 100, ?, ?)", (str(i), DAY0 + i, m, int(m >= 0.03)))
        r = alerts.track_record(db, "us", 1)["dip"]
        self.assertEqual(r["n"], 5)
        self.assertAlmostEqual(r["median_move"], 0.03)
        self.assertEqual(r["hits"], 3)


    def test_buy_patterns_judged_on_real_sales(self):
        import time
        from types import SimpleNamespace
        db = DB(Path(tempfile.mkdtemp()) / "s.db")
        t0 = int(time.time()) - 2 * D
        for h in range(1, 25):  # the house was watched all day after the patterns
            db.x("INSERT INTO snapshots(region, house_id, feed, ts, fetched_at, n_auctions, coverage) "
                 "VALUES ('us', 1, 'commodities', ?, ?, 100, 3600)", (t0 + h * 3600, t0 + h * 3600))
        # a: buyers paid 1s 20c (+14% after the cut); b: 1s 04c (a loss after the cut); c: no buyer
        for key, price in (("a", 120), ("b", 104)):
            db.x("INSERT INTO sales(region, house_id, feed, item_key, ts, units, value, auctions) "
                 "VALUES ('us', 1, 'commodities', ?, ?, 5, ?, 1)", (key, t0 + 5 * 3600, price * 5))
        # the asking price drifted up 10% for every one of them: the old scoring called all hits
        for key in "abc":
            db.x("INSERT INTO price_history(region, house_id, item_key, ts, min_price, market_value, quantity, "
                 "num_auctions) VALUES ('us', 1, ?, ?, 100, 110, 50, 5)", (key, t0 + D))
            db.x("INSERT INTO signal_log(region, house_id, item_key, type, tone, ts, price) "
                 "VALUES ('us', 1, ?, 'dip', 'buy', ?, 100)", (key, t0))
        db.x("INSERT INTO signal_log(region, house_id, item_key, type, tone, ts, price, outcome, hit) "
             "VALUES ('us', 1, 'a', 'supply_drop', 'sell', ?, 100, -0.1, 1)", (t0,))
        alerts.score_signals(SimpleNamespace(db=db))
        got = {k: (o, h) for k, o, h in db.q("SELECT item_key, outcome, hit FROM signal_log WHERE type='dip'")}
        self.assertAlmostEqual(got["a"][0], 0.14)
        self.assertEqual((got["a"][1], got["b"][1], got["c"]), (1, 0, (None, 0)))
        rec = alerts.track_record(db, "us", 1)
        self.assertNotIn("supply_drop", rec)  # retired: no predictive value
        self.assertEqual((rec["dip"]["n"], rec["dip"]["hits"], rec["dip"]["tone"]), (3, 1, "buy"))
        self.assertAlmostEqual(rec["dip"]["median_move"], (0.14 - 0.012) / 2)


class WatchedHours(unittest.TestCase):
    """Watched time starts where the window starts, not at midnight UTC."""

    def setUp(self):
        self.db = DB(Path(tempfile.mkdtemp()) / "w.db")
        start = DAY0 + 10 * H
        per_day = {}
        for h in range(60):
            ts = start + h * H
            self.db.x("INSERT INTO price_history VALUES ('us', 1, 'k', ?, 1, 1, 1, 1)", (ts,))
            per_day[ts - ts % D] = per_day.get(ts - ts % D, 0) + 1
        for day, n in per_day.items():
            self.db.x("INSERT INTO price_daily VALUES ('us', 1, 'k', ?, 1, 1, 1, 1, 1, 1, ?, 0)", (day, n))
        self.start = start

    def test_part_days_count_only_inside_the_window(self):
        since = self.start + 20 * H
        self.assertEqual(auctions.listed_points(self.db, "us", 1, since, 2**40)["k"], 40)
        self.assertEqual(auctions.listed_points(self.db, "us", 1, since, self.start + 50 * H, True)["k"], 31)
        self.assertEqual(auctions.listed_points(self.db, "us", 1, DAY0, 2**40)["k"], 60)
        same_day = auctions.listed_points(self.db, "us", 1, self.start + 1 * H, self.start + 3 * H, True)
        self.assertEqual(same_day["k"], 3)


class DailySoldRecount(unittest.TestCase):
    """The sales migration left the daily candles' sold counts from the old inference."""

    def test_recounted_once_up_to_tracking_start(self):
        path = Path(tempfile.mkdtemp()) / "r.db"
        db = DB(path)
        first = DAY0 + D + 7 * H  # sales tracking started at 07:00 on day 2
        db.x("INSERT INTO snapshots VALUES ('us', 1, 'commodities', ?, ?, 10, 0)", (first - H, first - H))
        db.x("INSERT INTO snapshots VALUES ('us', 1, 'commodities', ?, ?, 10, 3600)", (first, first))
        db.x("INSERT INTO sales VALUES ('us', 1, 'commodities', 'k', ?, 5, 500, 1)", (first + H,))
        db.x("INSERT INTO sales VALUES ('us', 1, 'commodities', 'k', ?, 7, 700, 1)", (DAY0 + 2 * D + H,))
        for day, sold in ((DAY0, 841), (DAY0 + D, 999), (DAY0 + 2 * D, 7)):
            db.x("INSERT INTO price_daily VALUES ('us', 1, 'k', ?, 1, 1, 1, 1, 1, 1, 1, ?)", (day, sold))
        db.x("DELETE FROM kv WHERE key='daily_sold_recounted'")
        db.conn.close()
        db = DB(path)
        sold = dict(db.q("SELECT day, sold FROM price_daily ORDER BY day"))
        self.assertEqual(sold, {DAY0: 0, DAY0 + D: 5, DAY0 + 2 * D: 7})
        db.x("UPDATE price_daily SET sold=123 WHERE day=?", (DAY0,))
        db.conn.close()
        self.assertEqual(DB(path).scalar("SELECT sold FROM price_daily WHERE day=?", (DAY0,)), 123)  # only once


if __name__ == "__main__":
    unittest.main()

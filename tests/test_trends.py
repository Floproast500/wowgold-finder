"""Indicator and pattern correctness (audit findings T1, T2, T4, T7, T8, Q10) and the
storage/speed fixes (T3, E3, E10)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("WOWGOLD_DATA_DIR", tempfile.mkdtemp(prefix="wowgold-trends-"))

from wowgold import auctions, trends  # noqa: E402
from wowgold.db import DB  # noqa: E402

H, D = 3600, 86400
NOW = 1_800_000_000 // H * H


def series(values, step=H, start=None, jitter=0):
    start = start or NOW - step * (len(values) - 1)
    return [(start + i * step + (jitter * ((i * 7919) % 11 - 5) if jitter else 0), v, v, 100)
            for i, v in enumerate(values)]


class StubMarket:
    def __init__(self, ladder=None, evidence="sold", sold=None, recent=None, rate=10):
        self.ladders = {"1": ladder or [(100, 50), (110, 50)]}
        self.feed_of = {"1": "commodities"}
        self.sold_price = {"1": sold} if sold else {}
        self._ev, self._recent, self._rate = evidence, recent, rate

    def evidence(self, key):
        return self._ev

    def rate_lower(self, key):
        return self._rate

    def recent_sold_price(self, key):
        return self._recent

    def proven_cap(self, key):
        # (auctions.Market.proven_cap with no price trend: what buyers paid, no more than lately)
        paid = [x for x in (self.sold_price.get(key), self._recent) if x]
        return min(paid) if paid else None

    def competitor_price(self, key):
        return self.ladders[key][0][0] - 1, 0


def kinds(sigs):
    return {s["type"] for s in sigs}


class Indicators(unittest.TestCase):
    def test_rsi_needs_moves_both_ways(self):
        # a thin gear key: one undercut, otherwise flat -> no RSI (was 0 = "oversold")
        st = trends.analyze(series([1000] * 40 + [950] * 10))
        self.assertIsNone(st["rsi"])
        wiggly = [1000 + (30 if i % 3 == 0 else -20 if i % 3 == 1 else 0) for i in range(60)]
        self.assertIsNotNone(trends.analyze(series(wiggly))["rsi"])

    def test_change_windows_use_time_not_points(self):
        # 8 days of hourly data with jittered timestamps: 7d change must be computed
        vals = [100 + i * 0.1 for i in range(8 * 24 + 1)]
        st = trends.analyze(series(vals, jitter=120))
        self.assertIsNotNone(st["change_7d"])
        self.assertAlmostEqual(st["change_24h"], vals[-1] / vals[-25] - 1, delta=0.01)
        # a 3-day gap: no point within 90 minutes of "24h ago" -> no 24h change (not a stale one)
        gappy = series([100] * 30, start=NOW - 5 * D) + series([150] * 10)
        self.assertIsNone(trends.analyze(gappy)["change_24h"])

    def test_range_not_signalled_for_a_crash(self):
        # 2 days at 2g, then 5 days flat at 1g: not a range, don't buy expecting 2g again
        vals = [20000] * 48 + [10000] * 120
        st = trends.analyze(series(vals))
        self.assertNotIn("range", kinds(trends.signals(st, StubMarket(sold=10000), "1", {}, 0.05, 10**9)))
        # a genuine oscillation is a range
        osc = [10000 if (i // 6) % 2 else 13500 for i in range(72)]
        st = trends.analyze(series(osc))
        sigs = trends.signals(st, StubMarket(sold=13000), "1", {}, 0.05, 10**9)
        self.assertIn("range", kinds(sigs))
        rng = [x for x in sigs if x["type"] == "range"][0]
        self.assertLessEqual(rng["sell_near"], 13000)  # capped by what buyers actually paid

    def test_dip_suppressed_in_steady_downtrend(self):
        falling = [10000 * (0.93 ** (i / 24)) for i in range(7 * 24)] + [6000]
        st = trends.analyze(series(falling))
        self.assertNotIn("dip", kinds(trends.signals(st, StubMarket(), "1", {}, 0.05, 10**9)))
        flat_then_dip = [10000 + (i % 3) * 50 for i in range(7 * 24)] + [7000]
        st = trends.analyze(series(flat_then_dip))
        sigs = trends.signals(st, StubMarket(ladder=[(7000, 30), (9900, 50)], recent=9500), "1", {}, 0.05, 10**9)
        dip = [x for x in sigs if x["type"] == "dip"][0]
        self.assertLessEqual(dip["target"], 9500)  # recent sales, not a stale median
        self.assertGreater(dip["profit"], 0)

    def test_wording_matches_the_history_there_is(self):
        """With one day of history, signals say "24-hour median", not "7-day"."""
        day = [10000 + (i % 3) * 50 for i in range(24)] + [7000]
        sigs = trends.signals(trends.analyze(series(day)), StubMarket(ladder=[(7000, 30)], recent=9500), "1", {}, 0.05, 10**9)
        text = " ".join(x["text"] for x in sigs)
        self.assertIn("24-hour median", text)
        self.assertNotIn("7-day", text)
        week = [10000 + (i % 3) * 50 for i in range(7 * 24)] + [7000]
        sigs = trends.signals(trends.analyze(series(week)), StubMarket(ladder=[(7000, 30)], recent=9500), "1", {}, 0.05, 10**9)
        self.assertIn("7-day median", " ".join(x["text"] for x in sigs))
        osc = [10000 if (i // 6) % 2 else 13500 for i in range(30)]  # about a day of swings
        sigs = trends.signals(trends.analyze(series(osc)), StubMarket(sold=13000), "1", {}, 0.05, 10**9)
        rng = [x["text"] for x in sigs if x["type"] == "range"]
        self.assertTrue(rng and "in 3 days" not in rng[0], rng)

    def test_scores_comparable_and_info_signals_not_ranked(self):
        osc = [10000 if (i // 6) % 2 else 13500 for i in range(72)]
        for s in trends.signals(trends.analyze(series(osc)), StubMarket(sold=13000), "1", {}, 0.05, 10**9):
            self.assertTrue(0 <= s["strength"] <= 100)
            if s["tone"] == "info":
                self.assertNotIn("profit", s)

    def test_hour_profile_ignores_trends(self):
        # a steady trend with no daily pattern must not produce a time-of-day effect
        trend = {"a": series([100 * 1.01 ** (i / 24) for i in range(5 * 24)])}
        prof = trends.hour_profile(trend)
        self.assertFalse(prof["meaningful"], prof)
        # a real daily cycle is found, in local time
        cyc = {"a": series([100 * (1 + 0.05 * math.sin(2 * math.pi * i / 24)) for i in range(5 * 24)])}
        self.assertTrue(trends.hour_profile(cyc)["meaningful"])

    def test_hour_profile_is_centred_when_spikes_skew_it(self):
        """A small daily cycle plus a big spike at a different hour each day: the spikes lift every
        day's mean, so every hour's median ratio is below it. Centred, the cheapest hour is below
        the day's level and the priciest above it (never "priciest around 04 (-0.0%)")."""
        vals = []
        for i in range(6 * 24):
            day, hour = divmod(i, 24)
            v = 100 * (1 + 0.01 * math.sin(2 * math.pi * hour / 24))
            if hour == (day * 7 + 3) % 24:
                v *= 1.6
            vals.append(v)
        hours = [x for x in trends.hour_profile({"a": series(vals)})["hours"] if x is not None]
        self.assertEqual(len(hours), 24)
        self.assertLess(min(hours), 0)
        self.assertGreater(max(hours), 0)
        self.assertAlmostEqual(sum(hours), 0, places=9)


class Screener(unittest.TestCase):
    def test_gainers_need_a_sale_in_the_last_day(self):
        from unittest import mock
        from wowgold import config
        from wowgold.app import App
        with mock.patch.object(config, "DB_PATH", Path(tempfile.mkdtemp()) / "screener.db"):
            app = App()
        rows = [{"key": "1", "name": "Bait", "change_24h": 3.0, "liquid": True, "sold_24h": False},
                {"key": "2", "name": "Real", "change_24h": 0.4, "liquid": True, "sold_24h": True},
                {"key": "3", "name": "Fall", "change_24h": -0.2, "liquid": True, "sold_24h": True}]
        d = {"rows": rows, "liquid": 3, "snapshots": 10}
        p = app.save_profile("local", {"ruleset": 1, "faction": "horde"})
        with mock.patch.object(app, "run_trends", return_value=d):
            self.assertEqual([r["key"] for r in app.run_market(p, "home", chip="gainers")["rows"]], ["2"])
            self.assertEqual([r["key"] for r in app.run_market(p, "home", chip="losers")["rows"]], ["3"])


class Storage(unittest.TestCase):
    def test_single_listing_gear_has_no_hourly_history_and_untracked_houses_are_pruned(self):
        db = DB(Path(tempfile.mkdtemp()) / "t.db")
        LONG = "VERY_LONG"
        parsed = [(1, 5, "5:b1", 1, 900, LONG),                       # lone gear variant
                  (2, 6, "6", 1, 500, LONG), (3, 6, "6", 1, 510, LONG), (4, 6, "6", 1, 520, LONG)]
        auctions.ingest(db, "us", 113, "items", NOW, parsed, keep={"7"})
        keys = {r[0] for r in db.q("SELECT item_key FROM price_history")}
        self.assertEqual(keys, {"6"})                                   # liquid gear only
        self.assertEqual({r[0] for r in db.q("SELECT item_key FROM price_daily")}, {"5:b1", "6"})
        auctions.ingest(db, "us", 111, "items", NOW, parsed)
        auctions.prune_untracked(db, {("us", 113)})
        self.assertEqual({r[0] for r in db.q("SELECT DISTINCT house_id FROM listings")}, {113})


class Speed(unittest.TestCase):
    """A week of hourly history for a realistic number of liquid items must stay fast."""

    def test_trends_week_of_history(self):
        import random
        from unittest import mock
        from wowgold import config
        from wowgold.app import App
        with mock.patch.object(config, "DB_PATH", Path(tempfile.mkdtemp()) / "speed.db"):
            app = App()  # its own database, separate from the other test modules
        rng = random.Random(1)
        keys = [str(100000 + i) for i in range(1500)]          # stackable goods
        gear = [f"{200000 + i}" for i in range(2500)]          # gear with several listings
        LONG = "VERY_LONG"
        aid = 0
        t0 = time.time()
        for h in range(7 * 24 + 1):
            parsed = []
            for k in keys:
                for _ in range(3):
                    aid += 1
                    parsed.append((aid, int(k), k, 10, rng.randint(90, 110), LONG))
            auctions.ingest(app.db, "us", 113, "commodities", NOW - (168 - h) * H, parsed)
            parsed = []
            for k in gear:
                for _ in range(3):
                    aid += 1
                    parsed.append((aid, int(k), k, 1, rng.randint(9000, 11000), LONG))
            auctions.ingest(app.db, "us", 113, "items", NOW - (168 - h) * H, parsed)
        build = time.time() - t0
        p = app.save_profile("local", {"ruleset": 1, "faction": "horde"})
        t = time.time()
        d = app.run_trends(p, "home")
        first = time.time() - t
        t = time.time()
        app.run_trends(p, "home")
        cached = time.time() - t
        t = time.time()
        mk = app.run_market(p, "home", chip="gainers")
        market = time.time() - t
        print(f"\n  [speed] 4,000 liquid items x 169 snapshots: build {build:.0f}s, "
              f"trends {first:.2f}s (cached {cached * 1000:.0f} ms), market {market * 1000:.0f} ms, "
              f"market rows {len(mk['rows'])} of {mk['total']}")
        self.assertLess(first, 8.0)
        self.assertLess(cached, 0.05)
        self.assertLessEqual(len(mk["rows"]), 300)
        self.assertEqual(len(d["rows"]), 4000)


if __name__ == "__main__":
    unittest.main()

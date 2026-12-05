"""Paper trading the Plan: each hour's picks, judged a day later on what buyers actually paid."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from wowgold import config, papertrade
from wowgold.db import DB

H, D = 3600, 86400
T0 = int(time.time()) // H * H - 2 * D


def watched(db, house=113, hours=24, start=T0):
    for h in range(1, hours + 1):
        db.x("INSERT INTO snapshots(region, house_id, feed, ts, fetched_at, n_auctions, coverage) "
             "VALUES ('us', ?, 'commodities', ?, ?, 100, 3600)", (house, start + h * H, start + h * H))


def sale(db, key, hour, units, price, house=113):
    db.x("INSERT INTO sales(region, house_id, feed, item_key, ts, units, value, auctions) "
         "VALUES ('us', ?, 'commodities', ?, ?, ?, ?, 1)", (house, key, T0 + hour * H, units, units * price))


def flip(i, key, qty, cost, price, house="home", kind="flip", expected=None, profit=None):
    return {"id": f"{kind}:{i}", "kind": kind, "key": key, "units": qty, "cost": cost,
            "profit": profit if profit is not None else round(qty * price * 0.95 - cost),
            "expected": expected if expected is not None else round(qty * price * 0.95 - cost) * 0.8,
            "steps": [{"do": "buy", "house": house, "key": key, "qty": qty, "max_price": cost // qty},
                      {"do": "post", "house": house, "key": key, "qty": qty, "price": price}]}


class Judge(unittest.TestCase):
    def setUp(self):
        self.db = DB(Path(tempfile.mkdtemp()) / "p.db")

    def test_only_buyers_paying_our_price_count(self):
        watched(self.db)
        sale(self.db, "a", 3, 4, 120)     # paid 1s 20c: would have bought ours at 1s
        sale(self.db, "a", 5, 10, 80)     # bought someone's cheaper goods: not ours
        sale(self.db, "a", 30, 10, 150)   # after the day: too late
        res, sold = papertrade.judge(self.db, "us", 113, "a", T0, 10, 700, 100, 0.05)
        self.assertEqual(sold, 4)
        # 4 sold at 95c each; the 6 left are valued at what they cost x salvage (no price later)
        self.assertEqual(res, round(4 * 95 + 6 * 70 * 0.7 - 700))

    def test_unsold_valued_at_the_market_a_day_later_never_above_our_price(self):
        watched(self.db)
        self.db.x("INSERT INTO price_history(region, house_id, item_key, ts, min_price, market_value, quantity, "
                  "num_auctions) VALUES ('us', 113, 'a', ?, 85, 90, 50, 5)", (T0 + D,))
        res, sold = papertrade.judge(self.db, "us", 113, "a", T0, 10, 700, 100, 0.05)
        self.assertEqual((res, sold), (round(10 * 90 * 0.95 - 700), 0))

    def test_unwatched_day_waits(self):
        watched(self.db, hours=5)
        self.assertIsNone(papertrade.judge(self.db, "us", 113, "a", T0, 10, 700, 100, 0.05))


class Log(unittest.TestCase):
    def setUp(self):
        self.db = DB(Path(tempfile.mkdtemp()) / "p.db")
        self.p = config.validate_profile({"ruleset": 1, "faction": "horde", "gold": 20})
        tasks = [flip(1, "a", 10, 700, 100), flip(2, "b", 5, 500, 200, house="blackwater"),
                 {"id": "vendor:home:c", "kind": "vendor", "key": "c", "units": 3, "cost": 30, "profit": 60,
                  "expected": 60, "steps": [{"do": "buy", "house": "home", "key": "c", "qty": 3, "max_price": 9},
                                            {"do": "vendor", "item_id": 3, "qty": 3}]},
                 {"id": "route:1", "kind": "gather", "key": None, "units": 1, "cost": 0, "profit": 900,
                  "expected": 900, "steps": [{"do": "gather", "map_id": 1, "zone": "x", "minutes": 60}]}]
        self.app = SimpleNamespace(db=self.db, run_plan=lambda p, mode: {"tasks": tasks},
                                   _snapshot_ts=lambda region, house: T0)

    def test_hourly_plan_written_once_and_scored_a_day_later(self):
        self.assertEqual(papertrade.log_plan(self.app, "local", self.p), 3)   # gathering isn't a trade
        self.assertEqual(papertrade.log_plan(self.app, "local", self.p), 0)   # same snapshot: not again
        bw = self.db.one("SELECT sell_house, cut FROM plan_log WHERE task_id='flip:2'")
        self.assertEqual(tuple(bw), (116, self.p["blackwater_cut"]))
        self.assertEqual(papertrade.summary(self.db, "local"), {"trades": 0, "waiting": 3})

        watched(self.db)
        watched(self.db, house=116)
        sale(self.db, "a", 2, 10, 105)                       # every unit of a sold
        sale(self.db, "b", 2, 5, 150, house=116)             # b's buyers paid less: nothing of ours sold
        papertrade.score(self.db)
        got = {r[0]: (r[1], r[2]) for r in self.db.q("SELECT task_id, result, sold FROM plan_log")}
        self.assertEqual(got["flip:1"], (250, 10))
        self.assertEqual(got["flip:2"][1], 0)
        self.assertLess(got["flip:2"][0], 0)
        self.assertEqual(got["vendor:home:c"], (60, 3))       # a vendor pays what it pays
        s = papertrade.summary(self.db, "local")
        self.assertEqual((s["trades"], s["plans"], s["in_profit"]), (3, 1, 2))
        self.assertAlmostEqual(s["sold_share"], 13 / 18)
        self.assertEqual(s["result"], 250 + got["flip:2"][0] + 60)

    def test_empty_plan_marks_the_hour(self):
        self.app.run_plan = lambda p, mode: {"tasks": []}
        self.assertEqual(papertrade.log_plan(self.app, "local", self.p), 0)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM plan_log"), 1)
        self.assertEqual(papertrade.summary(self.db, "local"), {"trades": 0, "waiting": 0})

    def test_no_data_after_three_days(self):
        papertrade.log_plan(self.app, "local", self.p)
        papertrade.score(self.db, now=T0 + 4 * D)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM plan_log WHERE task_id LIKE 'flip%' AND result=0 "
                                        "AND sold IS NULL"), 2)
        self.assertEqual(papertrade.summary(self.db, "local", now=T0 + 4 * D)["trades"], 1)  # only the vendor one


if __name__ == "__main__":
    unittest.main()

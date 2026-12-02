"""1.5: gathering finder maths and the Plan (task picking, conflicts, budget, modes)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

import fdb_fixture  # noqa: E402
from wowgold import config, foreverdb, gathering, planner  # noqa: E402
from wowgold.db import DB  # noqa: E402


class FakeMarket:
    """Sale prices in copper; rate = units sold per day (None = unknown)."""

    def __init__(self, prices, rates=None, listed=None):
        self.prices, self.rates, self.listed = prices, rates or {}, listed or {}

    def sale_price(self, key):
        p = self.prices.get(key)
        return (p, "sold") if p else (None, "unproven")

    def rate_lower(self, key):
        return self.rates.get(key)

    def quantity(self, key):
        return self.listed.get(key, 0)


def geo_db():
    db = DB(Path(tempfile.mkdtemp(prefix="wowgold-p2-")) / "t.db")
    foreverdb.store(db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
    return db


ITEMS = {2770: {"name": "Copper Ore", "sell_price": 5}, 2771: {"name": "Tin Ore", "sell_price": 6},
         2775: {"name": "Silver Ore", "sell_price": 75}, 2772: {"name": "Iron Ore", "sell_price": 10},
         2318: {"name": "Light Leather", "sell_price": 3}}


def profile(**kw):
    return config.validate_profile(dict({"professions": [{"id": 186, "skill": 130}]}, **kw))


class GatheringMathTest(unittest.TestCase):
    def test_skill_colors_and_skinning_formula(self):
        self.assertEqual(gathering.skill_color("Mining", 125, 130), "orange")
        self.assertEqual(gathering.skill_color("Mining", 125, 160), "yellow")
        self.assertEqual(gathering.skill_color("Herbalism", 100, 160), "yellow")  # Forever: green 15 later
        self.assertEqual(gathering.skill_color("Mining", 100, 160), "green")
        self.assertEqual(gathering.skill_color("Mining", 1, 148), "grey")
        self.assertIsNone(gathering.skill_color("Mining", 155, 148))
        self.assertEqual([gathering.skinning_required(x) for x in (5, 15, 30)], [1, 50, 150])

    def test_family_resolves_same_as_and_scarce(self):
        ooze = gathering.family("Ooze Covered Silver Vein")
        self.assertEqual(ooze, gathering.family("Silver Vein"))
        self.assertIn((249391, gathering.data()["scarce_chance"], 1), gathering.family("Copper Vein"))
        self.assertIsNone(gathering.family("Unknown Thing"))

    def test_loop_order_and_length(self):
        zone = {"w": 1000, "h": 1000}
        pts = [(0, 0), (1000, 1000), (1000, 0), (0, 1000)]
        order, length = gathering.order_loop(pts, zone)
        self.assertAlmostEqual(length, 4000, delta=1)  # the square, not the crossing diagonals
        self.assertEqual(len(order), 4)

    def test_demand_cap(self):
        prices = gathering.Prices(FakeMarket({"2770": 100}, rates={"2770": 10}), ITEMS, 0.0)
        val, proven, capped = prices.capped(2770, 100)   # 200 a session vs 30 that sell in 3 days
        self.assertTrue(capped and proven)
        self.assertAlmostEqual(val, (30 * 100 + 170 * 5) / 200)
        self.assertEqual(prices.capped(2770, 5)[0], 100)

    def test_finder_routes_unlocks_skinning(self):
        geo = gathering.load_geo(geo_db())
        m = FakeMarket({"2770": 30, "2771": 25, "2775": 90, "2772": 40, "2318": 20})
        p = profile(professions=[{"id": 186, "skill": 70}, {"id": 393, "skill": 60}], character={"name": "Mort", "level": 25})
        members = gathering.members_from(p, None, {186: "Mining", 393: "Skinning"})
        out = gathering.finder(m, ITEMS, geo, p, members, 0.05)
        zones = {r["zone"]: r for r in out["routes"]}
        self.assertIn("Westfall", zones)       # copper + tin there
        self.assertNotIn("Badlands", zones)    # iron needs 125
        w = zones["Westfall"]
        self.assertGreater(w["gold_h"], 0)
        self.assertTrue(w["waypoints"])
        # every stop is a real spawn point (the map pin points where a node can be), with how
        # many spots it covers and the main node there; the route's spots are all real too
        real = {(x, y) for _o, x, y in geo["spawns"][w["map_id"]]}
        for stop in w["waypoints"]:
            self.assertIn((stop[0], stop[1]), real)
            self.assertGreaterEqual(stop[2], 1)
            self.assertTrue(stop[3].endswith("Vein"), stop)
        self.assertTrue(w["spots"] and all(tuple(s) in real for s in w["spots"]))
        self.assertGreaterEqual(len(w["spots"]), len(w["waypoints"]))
        self.assertIn("Mining", w["skillups_h"])
        unlocks = [(u["node"], u["skill"], u["points_away"]) for u in out["unlocks"]]
        self.assertEqual(unlocks[0], ("Silver Vein", 75, 5))
        self.assertEqual(out["unlocks"][1]["best_zone"], "Badlands")
        skin = {r["zone"]: r for r in out["skinning"]}
        self.assertNotIn("Westfall", skin)  # too few skinnable creatures in the fixture
        self.assertEqual(out["fishing"], [])  # no Fishing

    def test_party_combines_professions(self):
        geo = gathering.load_geo(geo_db())
        m = FakeMarket({"2770": 30, "2771": 25, "2447": 50})
        p = profile(professions=[{"id": 186, "skill": 70}])
        party = [{"name": "Tessa", "surname": "Ironbrook", "level": 30, "professions": [{"id": 182, "skill": 50}]}]
        solo = gathering.finder(m, ITEMS, geo, p, gathering.members_from(p), 0.05)
        both = gathering.finder(m, ITEMS, geo, p, gathering.members_from(p, party), 0.05)
        elw = lambda out: next(r for r in out["routes"] if r["zone"] == "Elwynn Forest")  # noqa: E731
        self.assertEqual(elw(solo)["professions"], ["Mining"])
        self.assertEqual(elw(both)["professions"], ["Herbalism", "Mining"])
        self.assertGreater(elw(both)["gold_h"], elw(solo)["gold_h"])


def task(i, cost, profit, hours=10, verified=True, buy=None, sell=None, kind="flip", units=10, play=5):
    t = {"id": f"t{i}", "kind": kind, "title": f"task {i}", "detail": "", "cost": cost, "profit": profit,
         "units": units, "play_minutes": play, "hours_to_sell": hours, "fill": 1.0, "verified": verified,
         "buy": buy or [("home", f"k{i}")], "sell": sell or [("home", f"k{i}")], "scalable": units > 1,
         "steps": [{"do": "buy", "house": "home", "key": f"k{i}", "item_id": i, "qty": units, "max_price": 100}]}
    t["expected"] = profit
    t["gold_per_hour"] = profit / play * 60
    t["hours_to_sell_est"] = hours
    t["profit_24h"] = profit * min(1, 24 / hours)
    t["return_per_day"] = profit / cost / max(1, hours / 24) if cost else None
    return t


class PlannerTest(unittest.TestCase):
    def test_budget_and_ranking(self):
        tasks = [task(1, 1000, 500), task(2, 1000, 200), task(3, 1000, 900, hours=96)]
        out = planner.plan(tasks, 2000, "gold")
        # t1 50%/day, t3 90% over 4 days = 22.5%/day, t2 20%/day
        self.assertEqual([t["id"] for t in out["tasks"]], ["t1", "t3"])
        self.assertEqual(out["totals"]["cost"], 2000)

    def test_conflicting_listings_are_used_once(self):
        a = task(1, 1000, 500, buy=[("home", "x")], sell=[("home", "x")])
        b = task(2, 1000, 400, buy=[("blackwater", "x")], sell=[("home", "x")])  # sells into the same buyers
        out = planner.plan([a, b], 10_000, "gold")
        self.assertEqual([t["id"] for t in out["tasks"]], ["t1"])
        self.assertIn("same listings", out["skipped"][0]["why"])

    def test_partial_scaling(self):
        t = task(1, 1000, 500, units=10)
        t["n_eff"] = 20  # solid evidence: may use all the gold left
        out = planner.plan([t], 450, "gold")
        t = out["tasks"][0]
        self.assertTrue(t.get("partial"))
        self.assertEqual((t["units"], t["cost"], t["profit"]), (4, 400, 200))
        self.assertEqual(t["steps"][0]["qty"], 4)

    def test_modes(self):
        gather = task(9, 0, 600, kind="gather", play=60, buy=[], sell=[])
        quick = task(1, 1000, 300, hours=2, play=30)
        slow = task(2, 1000, 900, hours=120, play=5)
        self.assertNotIn("t9", [t["id"] for t in planner.plan([gather, quick, slow], 5000, "gold")["tasks"]])
        hour = planner.plan([gather, quick, slow], 5000, "hour")["tasks"]
        self.assertEqual(hour[0]["id"], "t2")  # 900 in 5 minutes
        quickest = planner.plan([gather, quick, slow], 5000, "quick")["tasks"]
        self.assertEqual(quickest[0]["id"], "t9")  # 600 a day vs 300 vs 180

    def test_unproven_hidden_by_default(self):
        out = planner.plan([task(1, 100, 50, verified=False)], 1000, "gold")
        self.assertFalse(out["tasks"])
        self.assertTrue(planner.plan([task(1, 100, 50, verified=False)], 1000, "gold", include_unproven=True)["tasks"])

    def test_shopping_list_and_assign(self):
        a, b = task(1, 100, 50), task(2, 100, 60)
        b["steps"][0]["key"] = "k1"
        b["buy"], b["sell"] = [("home", "k1b")], [("home", "k2")]
        shop = planner.shopping_list([a, b])
        self.assertEqual(len(shop), 1)
        self.assertEqual(shop[0]["qty"], 20)
        c = dict(task(3, 100, 50, kind="craft"), profession="Blacksmithing")
        members = [{"name": "Mort", "skills": {"Mining": 148}}, {"name": "Tessa", "skills": {"Blacksmithing": 200}}]
        planner.assign([c], members)
        self.assertEqual(c["who"], [{"member": "Tessa", "profession": "Blacksmithing"}])

    def test_one_blackwater_trip(self):
        tasks = [task(i, 100, 80, kind="cross", play=30, buy=[("blackwater", f"k{i}")]) for i in range(3)]
        out = planner.plan(tasks, 1000, "gold")
        self.assertEqual(out["totals"]["play_minutes"], 90 - 2 * planner.BLACKWATER_TRIP)

    def test_calibration_from_quest_results(self):
        self.assertEqual(planner.calibration({"flip": {"n": 2, "estimated": 100, "actual": 50}}), {})
        f = planner.calibration({"flip": {"n": 5, "estimated": 1000, "actual": 600},
                                 "gather": {"n": 4, "estimated": 100, "actual": 1000}})
        self.assertAlmostEqual(f["flip"], 0.6)
        self.assertEqual(f["gather"], planner.CALIBRATE_RANGE[1])  # capped
        t = task(1, 1000, 500)
        planner.calibrate([t], f)
        self.assertAlmostEqual(t["expected"], 300)
        self.assertEqual(t["calibration"], 0.6)

    def test_tasks_from_rows(self):
        rows = {"flips": {"home": [{"key": "2770", "item_id": 2770, "name": "Copper Ore", "units": 10, "buy_up_to": 20,
                                    "sell_price": 30, "cost": 150, "profit": 100, "days_to_sell": 0.5, "min_price": 10,
                                    "verified": True}]},
                "gathering": {"routes": [{"map_id": 1, "zone": "Elwynn Forest", "professions": ["Mining"], "gold_h": 900,
                                          "nodes_h": 40, "loop_minutes": 9, "items": [{"item_id": 2770}], "waypoints": [[1, 2]],
                                          "proven_share": 1.0}]}}
        ts = planner.tasks_from(rows, {"home": None}, time.time())
        kinds = {t["kind"]: t for t in ts}
        self.assertEqual(kinds["flip"]["hours_to_sell"], 12)
        self.assertEqual(kinds["gather"]["cost"], 0)
        self.assertTrue(kinds["gather"]["verified"])


if __name__ == "__main__":
    unittest.main()

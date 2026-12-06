"""1.5: gathering finder maths and the Plan (task picking, conflicts, budget, modes)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

import fdb_fixture  # noqa: E402
from wowgold import bestiary, config, farming, foreverdb, gathering, navigation, planner  # noqa: E402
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

    def test_node_chances_from_forever_db(self):
        """forever-db's 1.12 loot chances replace gathering.json's estimates where it has them;
        quantities, Scarce materials and items it has no rate for stay; its other trade goods
        come in at its chance (D8: Arcane Crystal on Small Thorium), its quest items (Blood
        Shard) and gear rows don't."""
        db = geo_db()
        db.x("INSERT INTO node_loot (object_id, item_id, chance) VALUES (1731, 2836, 0.05), (1731, 12011, 1.0)")
        db.x("INSERT INTO fdb_items (id, name, class_id) VALUES (2836, 'Coarse Stone', 7), (12011, 'Forest Hoop', 4)")
        geo = gathering.load_geo(db)
        loot = geo["loot"]
        self.assertEqual(loot["Copper Vein"], {2770: 1.0, 2835: 0.45, 774: 0.01, 2836: 0.05})
        self.assertNotIn("Tin Vein", loot)  # only "rate unknown" rows
        fam = {i: (c, q) for i, c, q in gathering.family("Copper Vein", loot["Copper Vein"])}
        json_fam = {i: (c, q) for i, c, q in gathering.family("Copper Vein")}
        self.assertEqual(fam[2770], (1.0, 2.0))          # chance from forever-db, quantity from gathering.json
        self.assertEqual(fam[2835], (0.45, 1))           # Rough Stone: 45%, not the json's 60%
        self.assertEqual(fam[774], (0.01, 1))            # Malachite: 1%, not 3%
        self.assertEqual(fam[818], json_fam[818])        # Tigerseye: no rate in forever-db, the json's stays
        self.assertEqual(fam[249391], (gathering.data()["scarce_chance"], 1))  # Pyrite (Scarce): rate unknown there
        self.assertNotIn(5075, fam)                       # Blood Shard: a quest item
        self.assertNotIn(12011, fam)                      # a ring row at 100%: not a node's loot
        self.assertEqual(fam[2836], (0.05, 1))            # Coarse Stone: forever-db's chance, one at a time
        self.assertEqual(set(fam), set(json_fam) | {2836})
        # the finder values nodes with them
        m = FakeMarket({"2770": 30, "2835": 10, "774": 500})
        p = profile(professions=[{"id": 186, "skill": 70}])
        out = gathering.finder(m, ITEMS, geo, p, gathering.members_from(p), 0.0)
        elw = next(r for r in out["routes"] if r["zone"] == "Elwynn Forest")
        stone = next(i for i in elw["items"] if i["item_id"] == 2835)
        ore = next(i for i in elw["items"] if i["item_id"] == 2770)
        self.assertAlmostEqual(stone["units_h"] / ore["units_h"], 0.45 / 2.0, delta=0.02)  # (rounded to 0.1 an hour)

    def test_pristine_counted_once(self):
        """Forever's Pristine Leather: forever-db's measured rate where it has one (already in the
        skinning table), the flat gathering.json estimate only for the other creatures."""
        flat = gathering.data()["skinning"]["pristine"][0]
        geo = {"zones": {1429: {"name": "Elwynn Forest"}},
               "npcs": {1000: {"name": "Young Wolf", "min": 5, "max": 6}, 1001: {"name": "Coyote", "min": 5, "max": 6}},
               "npc_spawns": {1429: {1000: 5, 1001: 5}},
               "skins": {1000: [(2318, 0.5), (249427, 0.03)], 1001: [(2318, 0.4)]}}
        prices = gathering.Prices(FakeMarket({"2318": 100, "249427": 1000}), ITEMS, 0.0)
        mobs = {x["name"]: x for x in gathering.skinning(geo, [None], 100, 1, prices, 40, 10)[0]["mobs"]}
        self.assertEqual(mobs["Young Wolf"]["value_skin"], round(0.5 * 100 + 0.03 * 1000))  # no flat 2% on top
        self.assertEqual(mobs["Coyote"]["value_skin"], round(0.4 * 100 + flat[1] * flat[2] * 1000))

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

    def test_addon_gets_fishing_and_skinning_for_every_skill(self):
        """The addon picks zones by your live skill from what the app sent. The app used to send
        the best 15 at skill 300 only: Fishing 1 found nothing (5 Dec), and a new skinner too."""
        from wowgold import addon

        class Prices:
            def unit(self, iid):
                return (500 if iid == 4304 else 20 if iid == 2934 else 0), None

        zones = {mid: {"map_id": mid, "name": f"High {mid}"} for mid in range(100, 120)}  # 20 rich zones
        zones[1] = {"map_id": 1, "name": "Starter"}
        npcs = {mid: {"id": mid, "name": f"Beast {mid}", "min": 40, "max": 40} for mid in range(100, 120)}
        npcs[1] = {"id": 1, "name": "Boar", "min": 5, "max": 5}
        geo = {"zones": zones, "npcs": npcs, "zone_by_name": {z["name"]: m for m, z in zones.items()},
               "npc_spawns": {mid: {mid: 30} for mid in zones},
               "skins": {**{mid: [(4304, 1.0)] for mid in range(100, 120)}, 1: [(2934, 1.0)]}}
        out = addon.gather_extras({"assumptions": {}, "leveling": {}}, geo, Prices(),
                                  {"kill_rate": 40, "character": {"level": 60}})
        every = {z for tier in gathering.data()["fishing"]["tiers"] for z in tier["zones"]}
        self.assertEqual({r["zone"] for r in out["fishing"]}, every)
        self.assertIn("Durotar", every)
        skin = {r["zone"]: r for r in out["skinning"]}
        self.assertEqual(len(skin), 21)  # every zone with skinnable creatures, the starter zone too
        self.assertEqual([m[5] for m in skin["Starter"]["mobs"]], [1])  # skill needed: 1

    def test_finder_routes_unlocks_skinning(self):
        geo = gathering.load_geo(geo_db())
        m = FakeMarket({"2770": 30, "2771": 25, "2775": 90, "2772": 40, "2318": 20})
        p = profile(professions=[{"id": 186, "skill": 70}, {"id": 393, "skill": 60}], character={"name": "Brumboldt", "level": 25})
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
            self.assertTrue(stop[3] and "Vein" not in stop[3], stop)  # short names: "Tin", "Iron/Gold"
        self.assertTrue(w["spots"] and all(tuple(s[:2]) in real for s in w["spots"]))
        self.assertTrue(all(s[2] > 0 and s[3] for s in w["spots"]))  # each with its value and what's there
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
        # a party member who can't mine doesn't speed the mining up (6 Dec: Saint, a skinner, made
        # every loop 2% faster): the same loops as on your own
        p = profile(professions=[{"id": 186, "skill": 70}], character={"name": "Brumboldt", "level": 30})
        skinner = [{"name": "Saint", "surname": "X", "level": 30, "professions": [{"id": 393, "skill": 250}]}]
        names = {186: "Mining", 393: "Skinning", 182: "Herbalism"}
        solo = gathering.finder(m, ITEMS, geo, p, gathering.members_from(p, None, names), 0.05)
        party = gathering.finder(m, ITEMS, geo, p, gathering.members_from(p, skinner, names), 0.05)
        key = lambda out: [(r["zone"], r["gold_h"], r["nodes_h"], r["loop_minutes"]) for r in out["routes"]]  # noqa: E731
        self.assertTrue(solo["routes"])
        self.assertEqual(key(party), key(solo))
        # ...and a second miner shares the stops: a shorter loop
        miner = [{"name": "Tessa", "surname": "X", "level": 30, "professions": [{"id": 186, "skill": 70}]}]
        two = gathering.finder(m, ITEMS, geo, p, gathering.members_from(p, miner, names), 0.05)
        w2, w1 = (next(r for r in out["routes"] if r["zone"] == "Elwynn Forest") for out in (two, solo))
        self.assertLess(w2["node_s"], w1["node_s"])
        self.assertAlmostEqual(w1["node_s"], gathering.data()["assumptions"]["gather_seconds"])

    def test_next_unlocks_and_zone_counts_from_one_place(self):
        """The next unlock and the zone it grows most in are worked out once (node_families),
        from the spots you can reach, the way routes count them; ties go by name."""
        geo = gathering.load_geo(geo_db())
        prices = gathering.Prices(FakeMarket({"2775": 90, "2772": 40}), ITEMS, 0.05)
        fams = gathering.node_families(geo, prices)
        counts = gathering.zone_spots(geo)
        for name, f in fams.items():
            where = {geo["zones"][mid]["name"]: zc[name] for mid, zc in counts.items() if zc.get(name)}
            if where:
                self.assertEqual(f["best"], sorted(where, key=lambda z: (-where[z], z))[0])
                self.assertEqual(f["best_n"], round(where[f["best"]], 1))
        un = gathering.unlocks(geo, {"Mining": 70}, prices)
        self.assertEqual([(u["node"], u["best_zone"], u["value_node"]) for u in un],
                         [(n, fams[n]["best"], fams[n]["value"]) for n in ("Silver Vein", "Iron Deposit")])
        self.assertEqual([u["points_away"] for u in un], sorted(u["points_away"] for u in un))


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

    def test_scaled_to_whole_units_with_fresh_rates(self):
        """The gold for exactly 250 of 1164 buys 250 (units, steps and shopping list; float maths
        made it 249), and the scaled task's gold an hour and return a day are its own."""
        for units, n in ((250, 1164), (7, 9), (1, 3)):
            t = task(1, n * 37, n * 10, units=n, hours=48)
            t["n_eff"] = 20
            out = planner.plan([t], units * 37, "gold")
            s = out["tasks"][0]
            self.assertEqual((s["units"], s["cost"], s["profit"]), (units, units * 37, units * 10))
            self.assertEqual([st["qty"] for st in s["steps"]], [units])
            self.assertEqual(out["shopping"][0]["qty"], units)
            self.assertIn(f"(scaled to {units} of {n} to fit your gold)", s["detail"])
            self.assertAlmostEqual(s["gold_per_hour"], s["expected"] / s["play_minutes"] * 60)
            self.assertAlmostEqual(s["return_per_day"], min(s["expected"] / s["cost"], planner.ROI_CAP) / 2)
            self.assertLess(s["gold_per_hour"], t["gold_per_hour"])

    def test_minimums_judge_expected_profit(self):
        """D1: the minimums judge what's expected to sell (not "if it all sells"), the return too,
        and a task expected to lose money is never planned."""
        t = task(1, 1000, 1000)
        t["expected"], t["fill"] = 300, 0.3
        planner._rates(t)
        ids = lambda **kw: [x["id"] for x in planner.plan([dict(t)], 10_000, "gold", **kw)["tasks"]]  # noqa: E731
        self.assertEqual(ids(min_profit=500), [])
        self.assertEqual(ids(min_profit=300), ["t1"])
        self.assertEqual(ids(min_roi=0.31), [])
        self.assertEqual(ids(min_roi=0.3), ["t1"])
        self.assertTrue(planner.meets_minimums(t, 300, 0.3))
        self.assertFalse(planner.meets_minimums(dict(t, expected=-1), 0, 0))
        self.assertFalse(planner.meets_minimums(dict(t, expected=0), 0, 0))
        # if it all sells: the trades' full profit, gathering's expected (its gap is how quests went)
        g = task(2, 0, 600, kind="gather", buy=[], sell=[])
        g["expected"] = 480
        out = planner.plan([dict(t), g], 10_000, "hour")
        self.assertEqual((out["totals"]["expected"], out["totals"]["all_sells"]), (780, 1480))
        self.assertEqual((planner.if_all_sells(t), planner.if_all_sells(g)), (1000, None))

    def test_cross_tasks_take_the_real_trip_and_say_big_deposits_only_when_so(self):
        """One argument gives every Cross-AH task the way to Blackwater from where you are (the Plan's
        and the Deals' tasks alike); "(big deposits)" only when the deposits did shorten the posting."""
        row = {"direction": "blackwater_to_home", "key": "7", "item_id": 7, "name": "Iron Ore", "units": 5, "buy_up_to": 100,
               "sell_price": 200, "cost": 400, "profit": 300, "days_to_sell": 1, "verified": True, "post_hours": 8}
        short = dict(row, key="8", item_id=8, direction="home_to_blackwater", short_post=True)
        ts = {t["key"]: t for t in planner.tasks_from({"arbitrage": [row, short], "blackwater_trip": 33.5},
                                                      {"home": None, "blackwater": None}, time.time())}
        self.assertEqual((ts["7"]["trip_minutes"], ts["7"]["play_minutes"]), (33.5, 2 * planner.AH_VISIT + 33.5))
        self.assertIn("about 34 min there and back", ts["7"]["detail"])  # (the one time format: timefmt.minutes_text)
        self.assertNotIn("big deposits", ts["7"]["detail"])  # 8 hours chosen in Settings: not the deposits' doing
        self.assertIn("posting for 8 hours (big deposits)", ts["8"]["detail"])
        flat = planner.tasks_from({"arbitrage": [row]}, {"home": None, "blackwater": None}, time.time())[0]
        self.assertEqual(flat["trip_minutes"], planner.BLACKWATER_TRIP)  # where you are isn't known: a flat guess

    def test_modes(self):
        gather = task(9, 0, 600, kind="gather", play=60, buy=[], sell=[])
        quick = task(1, 1000, 300, hours=2, play=30)
        slow = task(2, 1000, 900, hours=120, play=5)
        self.assertNotIn("t9", [t["id"] for t in planner.plan([gather, quick, slow], 5000, "gold")["tasks"]])
        hour = planner.plan([gather, quick, slow], 5000, "hour")["tasks"]
        self.assertEqual(hour[0]["id"], "t2")  # 900 in 5 minutes
        quickest = planner.plan([gather, quick, slow], 5000, "quick")["tasks"]
        self.assertEqual(quickest[0]["id"], "t9")  # 600 a day vs 300 vs 180

    def test_gold_not_left_idle_after_a_dozen_tasks(self):
        tasks = [task(i, 1000, 300) for i in range(30)]
        out = planner.plan(tasks, 30_000, "gold")
        self.assertEqual(len(out["tasks"]), 30)
        self.assertEqual(out["totals"]["idle_gold"], 0)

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
        members = [{"name": "Brumboldt", "skills": {"Mining": 148}}, {"name": "Tessa", "skills": {"Blacksmithing": 200}}]
        planner.assign([c], members)
        self.assertEqual(c["who"], [{"member": "Tessa", "profession": "Blacksmithing"}])

    def test_one_blackwater_trip(self):
        tasks = [task(i, 100, 80, kind="cross", play=30, buy=[("blackwater", f"k{i}")]) for i in range(3)]
        out = planner.plan(tasks, 1000, "gold")
        self.assertEqual(out["totals"]["play_minutes"], 90 - 2 * planner.BLACKWATER_TRIP)

    def test_calibration_from_quest_results(self):
        self.assertEqual(planner.calibration({"farm": {"n": 2, "estimated": 100, "actual": 50}}), {})
        f = planner.calibration({"farm": {"n": 5, "estimated": 1000, "actual": 600},
                                 "gather": {"n": 4, "estimated": 100, "actual": 1000}})
        self.assertAlmostEqual(f["farm"], 0.6)
        self.assertNotIn("gather", f)  # per profession, in the loops' own gold an hour (gathering.calibration)
        t = task(1, 1000, 500, kind="farm")
        planner.calibrate([t], f)
        self.assertAlmostEqual(t["expected"], 300)
        self.assertEqual(t["calibration"], 0.6)

    def test_trades_are_not_calibrated_by_quest_ends(self):
        """A flip's money arrives after the quest ends (the auction sells later), so its result
        at the end is about 0: that must not scale every flip down to the floor (it did)."""
        self.assertEqual(planner.calibration({"flip": {"n": 5, "estimated": 2465, "actual": 0},
                                              "vendor": {"n": 3, "estimated": 300, "actual": 0}}), {})

    def test_quests_closed_within_minutes_dont_calibrate(self):
        f = gathering.calibration([{"kind": "gather", "task": "route:1:Mining", "est": 1000, "actual": 0, "minutes": 1}] * 5
                                  + [{"kind": "gather", "task": "route:1:Mining", "est": 1000, "actual": 900, "minutes": 60}] * 3)
        self.assertAlmostEqual(f["Mining"]["factor"], 0.9)
        self.assertEqual(f["Mining"]["quests"], 3)

    def test_gathering_calibration_counts_minutes_skips_idle_and_runs_per_profession(self):
        """D8: an hour's estimate is held to the minutes the quest ran (a 15-minute run to a
        quarter), quests left open while you did something else don't count, and a Mining
        loop's results adjust Mining only. Your 6 Dec quests: x0.31 overall before (Alterac about
        1g an hour in the Plan against 3g 26s on Gathering); about x0.56 for Mining now."""
        def q(est, actual, minutes, task="route:1441:Mining", **kw):
            return dict({"kind": "gather", "task": task, "est": est, "actual": actual, "minutes": minutes}, **kw)
        real = [q(51650, 0, 1, "route:1437:Mining"), q(43497, 44439, 63), q(54547, 0, 0, "route:1437:Mining"),
                q(54457, 10233, 36, "route:1437:Mining"), q(27195, 0, 11), q(27195, 0, 448), q(20908, 3405, 32),
                q(20908, 6509, 15), q(13907, 5632, 670), q(18142, 0, 61),
                {"kind": "flip", "task": "flip:home:1", "est": 9000, "actual": 0, "minutes": 30}]
        cal = gathering.calibration(real)
        self.assertEqual(set(cal), {"Mining"})
        m = cal["Mining"]
        self.assertEqual(m["quests"], 6)  # 448 and 670 minutes: left open; 0 and 1: abandoned
        want = 43497 + 54457 * 36 / 60 + 27195 * 11 / 60 + 20908 * 32 / 60 + 20908 * 15 / 60 + 18142
        self.assertEqual(m["estimated"], round(want))
        self.assertEqual(m["actual"], 44439 + 10233 + 3405 + 6509)
        self.assertAlmostEqual(m["factor"], round((44439 + 10233 + 3405 + 6509) / want, 3))
        self.assertAlmostEqual(m["factor"], 0.56, delta=0.01)
        # per profession: pool loops are Fishing, skinning isn't counted (its task lists no items)
        more = (real + [q(10000, 9000, 60, "pools:1446")] * 3 + [q(30000, 0, 60, "skin:1446")] * 3
                + [q(8000, 4000, 60, "route:1:Herbalism+Mining")] * 2)
        cal = gathering.calibration(more)
        self.assertAlmostEqual(cal["Fishing"]["factor"], 0.9)
        self.assertNotIn("Skinning", cal)
        self.assertIsNone(cal["Herbalism+Mining"]["factor"])  # 2 of 3: not yet
        self.assertEqual(cal["Mining"], m)
        # the estimate a quest saved had your earlier factor in it (cal): taken back out
        # (a quest that made what the adjusted number said confirms the factor; it doesn't drift to 1)
        self.assertAlmostEqual(gathering.calibration([q(5000, 5000, 60, cal=0.5)] * 3)["Mining"]["factor"], 0.5)
        self.assertEqual(gathering.calibration([q(5000, 1250, 60, cal=0.5)] * 3)["Mining"]["factor"],
                         planner.CALIBRATE_RANGE[0])  # (0.125: never below the floor)

    def test_one_calibrated_gold_an_hour(self):
        """D8: the Gathering tab's gold an hour is the calibrated one, its leveling list and the
        Plan's task (profit and expected, no second scaling) use the same number."""
        geo = gathering.load_geo(geo_db())
        m = FakeMarket({"2770": 30, "2771": 25, "2775": 90, "2772": 40})
        p = profile(professions=[{"id": 186, "skill": 70}], character={"name": "Brumboldt", "level": 25})
        members = gathering.members_from(p, None, {186: "Mining"})
        raw = gathering.finder(m, ITEMS, geo, p, members, 0.05)
        cal = {"Mining": {"factor": 0.5, "quests": 4, "estimated": 1, "actual": 1, "minutes": 1}}
        out = gathering.finder(m, ITEMS, geo, p, members, 0.05, calibration=cal)
        self.assertTrue(out["routes"])
        for a, b in zip(raw["routes"], out["routes"]):
            self.assertEqual(b["estimate_h"], a["gold_h"])
            self.assertAlmostEqual(b["gold_h"], a["gold_h"] * 0.5, delta=1)
            self.assertEqual(b["calibration"], {"factor": 0.5, "quests": 4})
            self.assertNotIn("calibration", a)
        lv = {x["map_id"]: x["gold_h"] for x in out["leveling"]["Mining"]}
        self.assertEqual(lv, {r["map_id"]: r["gold_h"] for r in out["routes"] if r["skillups_h"].get("Mining")})
        tasks = planner.tasks_from({"gathering": out}, {"home": None}, time.time())
        stats = {"gather": {"n": 9, "estimated": 1000, "actual": 300}}
        planner.calibrate(tasks, planner.calibration(stats))
        by = {t["map_id"]: t for t in tasks}
        for r in out["routes"]:
            t = by[r["map_id"]]
            self.assertEqual((t["profit"], t["expected"], t["calibration"]), (r["gold_h"], r["gold_h"], 0.5))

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


class FarmingTest(unittest.TestCase):
    """Creatures to farm: drop rates (the classic tables corrected by recorded kills), money, kill
    speed, respawns. (These fixtures' classic rates are forever-db's 1.12 'db' rows: _isolate turns
    the shipped classic file off.)"""
    ITEMS = {2589: {"name": "Linen Cloth", "sell_price": 13, "quality": "COMMON", "item_class": "Trade Goods"},
             2770: {"name": "Copper Ore", "sell_price": 5, "quality": "COMMON", "item_class": "Trade Goods"},
             900003: {"name": "Lucky Green Ring", "sell_price": 400, "quality": "UNCOMMON", "item_class": "Armor"},
             900004: {"name": "Golem Plating Belt", "sell_price": 300, "quality": "UNCOMMON", "item_class": "Armor"},
             900005: {"name": "Red Burlap Bandana", "sell_price": 0, "quality": "COMMON", "item_class": "Quest"},
             5000: {"name": "Broken Fang", "sell_price": 50, "quality": "POOR", "item_class": "Miscellaneous"}}

    def setUp(self):
        self.db = geo_db()
        self.data = farming.load(self.db)
        self.geo = gathering.load_geo(self.db)
        self.m = FakeMarket({"2589": 100, "2770": 30})

    def rows(self, faction="horde", level=10, combat=None, **kw):
        p = profile(faction=faction, node_competition=0.5)
        return {r["name"]: r for r in farming.farming(self.m, self.ITEMS, self.data, self.geo, p, level, 0.05,
                                                       combat, creatures=bestiary.load(self.db), **kw)}

    def test_extract_and_filters(self):
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM mobs"), 5)  # the empty record is skipped
        rows = self.rows()
        self.assertIn("Defias Thug", rows)
        self.assertIn("Harvest Golem", rows)   # neutral (AH) creatures can be farmed
        self.assertIn("Stormwind Guard", rows)  # friendly to the Alliance: fair game for the Horde
        self.assertNotIn("Stormwind Guard", self.rows(faction="alliance"))
        self.assertNotIn("Hogger", rows)       # elite
        # 3 recorded kills: listed all the same, as an assumption; the Thug's drops (seen 5+ times) and
        # money (coin from 10+ kills) are verified
        self.assertEqual((rows["Few Records"]["basis"], rows["Defias Thug"]["basis"]), ("assumption", "verified"))
        self.assertIn("Assumption: too little WoW: Forever data yet (3 kills", rows["Few Records"]["basis_tip"])
        self.assertNotIn("Defias Thug", self.rows(level=20))  # 10 levels below: out of the band

    def test_value_of_a_kill(self):
        r = self.rows()["Defias Thug"]
        linen = next(d for d in r["drops"] if d["item_id"] == 2589)
        self.assertAlmostEqual(linen["chance"], 12 / 20)  # verified (seen 5+ times): 12 drops in 20 kills, as it is
        self.assertEqual((linen["src"], linen["basis"]), ("rec", "Verified: seen 12 times in 20 WoW: Forever kills."))
        self.assertAlmostEqual(linen["unit"], 95)        # net of the 5% cut
        fang = next(d for d in r["drops"] if d["item_id"] == 5000)
        self.assertEqual(fang["unit"], 50)               # grey: what a merchant pays
        self.assertFalse(any(d["item_id"] == 900003 for d in r["drops"]))  # a world drop: pooled instead
        self.assertGreater(r["world_value"], 0)  # (its value: the world drops of its level, at a discount)
        # a green that isn't a world drop (the creature's own) keeps its recorded drops: seen 3 times in
        # 30 kills, no estimate has it: an assumption, 3 / (30 + PRIOR_KILLS)
        golem = self.rows()["Harvest Golem"]
        belt = next(d for d in golem["drops"] if d["item_id"] == 900004)
        self.assertAlmostEqual(belt["chance"], 3 / (30 + farming.PRIOR_KILLS), places=4)
        self.assertEqual(belt["src"], "few")
        self.assertEqual(belt["unit"], 300)
        self.assertEqual(r["money"], 40)
        self.assertFalse(r["money_estimated"])
        # money: none recorded in 30 kills means it drops none (verified); with fewer kills, a guess for
        # its level (an assumption)
        self.assertEqual((golem["money"], golem["money_estimated"], golem["money_basis"]), (0, False, ""))
        self.assertEqual(golem["money_tip"], "Verified: no coin in 30 WoW: Forever kills.")
        guard = self.rows()["Stormwind Guard"]  # 10 kills, no money recorded
        self.assertTrue(guard["money_estimated"])
        self.assertGreater(guard["money"], 0)
        self.assertEqual((guard["money_basis"], guard["money_tip"]),
                         ("assumption", "Assumption: no WoW: Forever data yet. A guess for its level."))
        self.assertAlmostEqual(r["value_kill"], round(40 + r["item_value"]), delta=1)

    def test_world_drops_and_quest_items(self):
        self.assertEqual(self.data["world"], {900003: 8})
        # the encyclopedia (and the addon's tooltips): no quest items among a creature's drops
        data = bestiary.load(self.db)
        self.assertEqual({d[0] for d in data["drops"][2000]}, {2589, 900003, 5000})  # Red Burlap Bandana left out
        self.assertIn(2000, data["looted"])
        valuer = bestiary.Valuer(self.m, self.ITEMS, 0.05, self.data)
        loot, _total, world = valuer.loot(data["drops"][2000], 10)
        self.assertEqual({x["item_id"] for x in loot}, {2589, 5000})  # the world drop is pooled
        self.assertTrue(bestiary.has_loot(data, 2000))

    def test_kill_speed_and_respawns(self):
        r = self.rows()["Defias Thug"]
        fight = farming.fight_seconds(10, 10)
        self.assertAlmostEqual(r["fight_s"], round(fight, 1))
        per_kill = (fight + r["handling_s"] + r["walk_s"]) / (1 - farming.REST_SHARE)
        cap = r["spawns_route"] * 3600 / farming.RESPAWN_SECONDS * 0.5
        self.assertAlmostEqual(r["kills_h"], round(min(3600 / per_kill, cap), 1), delta=0.2)
        self.assertGreater(farming.fight_seconds(12, 10), farming.fight_seconds(10, 10))  # harder = longer
        # measured: fights half as long, 10 s between kills -> faster (unless respawns limit it)
        fast = self.rows(combat={"ratio": 0.5, "downtime": 10, "kills": 50})["Defias Thug"]
        self.assertTrue(fast["measured"])
        self.assertGreaterEqual(fast["kills_h"], r["kills_h"])
        few = self.rows(combat={"ratio": 0.5, "downtime": 10, "kills": 3})["Defias Thug"]
        self.assertFalse(few["measured"])  # 3 kills measured isn't enough
        self.assertTrue(r["waypoints"] and r["spots"])
        self.assertAlmostEqual(r["gold_h"], r["value_kill"] * r["kills_h"], delta=r["value_kill"])

    def test_kill_time_follows_each_creatures_spawns(self):
        """M15: Farming -> XP gave every creature of a level the same kill time (91.3 s, the same
        XP an hour). Two causes: spawns were spread over a quarter of the whole zone, so nearly all
        hit the 150-yard cap; and the addon's measured time between kills (which holds the walk
        where you fought) replaced each creature's own walk. A dense camp is now quicker than
        spawns spread over the zone, measured or not."""
        zone = {"name": "Zone", "w": 3000, "h": 3000}
        camp = [(100 + (i % 5) * 8, 100 + (i // 5) * 8) for i in range(40)]           # 2 map squares
        spread = [(25 + (i % 8) * 120, 25 + (i // 8) * 190) for i in range(40)]        # 40 squares
        geo = {"zones": {1: zone}}
        data = {"drops": {}, "spawns": {1: {1: camp}, 2: {1: spread}}, "dungeons": {}, "zone_names": {}, "spells": {}}

        class Valuer:
            def loot(self, drops, lv, kills_h=None, est=None):
                return [], 0.0, 0.0

            def money(self, c, lv):
                return 100, False

            def money_basis(self, c):
                return "rec", 30

            def skin(self, nid, lv):
                return 0.0

        def creature(nid):
            return {"id": nid, "name": f"Mob {nid}", "sub": None, "min": 10, "max": 10, "rank": 0, "type": "Beast",
                    "family": None, "dungeon": None, "respawn": None, "kills": 30, "fac": None}

        p = profile(faction="horde", node_competition=0.0)
        for combat in (None, {"ratio": 1.2, "downtime": 50, "kills": 100}):
            dense, sparse = (bestiary.entry(creature(n), data, Valuer(), geo, p, 10, combat) for n in (1, 2))
            self.assertEqual(dense["fight_s"], sparse["fight_s"])  # same level: same fight
            self.assertLess(dense["walk_s"], sparse["walk_s"])
            self.assertLess(dense["walk_s"] * farming.RUN_YARDS_S, bestiary.MAX_SPACING)  # not capped
            self.assertLess(dense["kill_s"], sparse["kill_s"], combat)
            self.assertGreater(dense["xp_h"], sparse["xp_h"])
        # measured: the time between kills stands in for looting and rest, plus each creature's walk
        m = {"downtime": 50, "kills": 100}
        self.assertAlmostEqual(farming.kill_seconds(30, 3, 2, m), 30 + 50 - farming.MEASURED_WALK_S + 2)
        self.assertAlmostEqual(farming.kill_seconds(30, 3, 9, m) - farming.kill_seconds(30, 3, 2, m), 7)
        self.assertAlmostEqual(farming.kill_seconds(30, 3, 2, {"downtime": 1, "kills": 100}), 35)  # looting at least
        self.assertAlmostEqual(farming.kill_seconds(30, 3, 2), 35 / (1 - farming.REST_SHARE))


def nav_world():
    """Two zones side by side (A: y 0-1000, B: y 1000-2000), one crossing at (500, 1000) and a
    wall across zone A at y=500 from x=300 to x=700."""
    return {
        "zbord": {"1": {"c": 0, "ui": 1001, "w": [[0, 0, 1000, 0, 1000, 1000, 0, 1000]]},
                  "2": {"c": 0, "ui": 1002, "w": [[0, 1000, 1000, 1000, 1000, 2000, 0, 2000]]}},
        "umaa": {"1": [1001, 0, 11, 0, 0, 1, 1, 0, 0, -1e6, 1000, 1000, 1e6],
                 "2": [1002, 0, 12, 0, 0, 1, 1, 0, 1000, -1e6, 1000, 2000, 1e6]},
        "zcross": {"0": {"11-12": [500, 1000]}},
        "walls": {"0": {"w1": {"n": [300, 500, 700, 500]}}},
    }


class NavigationTest(unittest.TestCase):
    """Routes stay in zones, change zone only at a crossing and go around walls."""

    def setUp(self):
        self.nav = navigation.build(nav_world())

    def length(self, r):
        import math
        return sum(math.dist(r[k], r[k + 1]) for k in range(len(r) - 1))

    def test_map_world_round_trip(self):
        c, x, y = navigation.map_to_world(self.nav, 1001, 0.25, 0.75)
        self.assertEqual(c, "0")
        mx, my = navigation.world_to_map(self.nav, 1001, x, y)
        self.assertAlmostEqual(mx, 0.25)
        self.assertAlmostEqual(my, 0.75)

    def test_routes(self):
        cont = navigation.Continent(self.nav["conts"]["0"], self.nav["conts"]["0"]["walls"])
        self.assertEqual(cont.zone(100, 100), 1001)
        self.assertEqual(cont.zone(100, 1500), 1002)
        # same zone, nothing in the way: straight
        self.assertEqual(navigation.route(self.nav, "0", (100, 100), (200, 900)), [(100, 100), (200, 900)])
        # through the wall: around one of its ends
        r = navigation.route(self.nav, "0", (500, 100), (500, 900))
        self.assertGreater(len(r), 2)
        self.assertFalse(any(cont.blocked(r[k], r[k + 1]) for k in range(len(r) - 1)))
        # to the other zone: only through the crossing
        r = navigation.route(self.nav, "0", (100, 100), (100, 1900))
        self.assertIn((500.0, 1000.0), [tuple(p) for p in r])
        self.assertGreater(self.length(r), 1800)

    def test_addon_finds_the_same_routes(self):
        import shutil
        import subprocess
        from wowgold import addon
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        d = Path(tempfile.mkdtemp(prefix="wowgold-nav-"))
        (d / "Nav.lua").write_text(addon.nav_lua(self.nav))
        here = Path(__file__).parent
        for start, goal in (((100, 100), (200, 900)), ((500, 100), (500, 900)), ((100, 100), (100, 1900))):
            out = subprocess.run([lua, str(here / "nav_harness.lua"), str(here.parent / "addon" / "WoWGoldFinder"),
                                  str(d / "Nav.lua"), *map(str, start + goal)], capture_output=True, text=True, timeout=30)
            self.assertIn("OK", out.stdout, out.stdout + out.stderr)
            got = [tuple(float(v) for v in p.split(",")) for p in out.stdout.split("PATH ")[1].split("\n")[0].split()]
            want = navigation.route(self.nav, "0", start, goal)
            self.assertEqual(len(got), len(want), (start, goal, got, want))
            for a, b in zip(got, want):
                self.assertAlmostEqual(a[0], b[0], delta=0.2)
                self.assertAlmostEqual(a[1], b[1], delta=0.2)
            self.assertGreater(int(out.stdout.split("DOTS ")[1].split()[0]), 3)  # a line on the minimap
            self.assertGreater(int(out.stdout.split("MAPDOTS ")[1].split()[0]), 3)  # and on the world map


class StitchedRouteTest(unittest.TestCase):
    def test_zone_to_zone_over_the_ground(self):
        """With ground data for both zones, a route to the next zone goes through the crossing and
        every leg follows the ground (nothing drawn as approximate)."""
        import shutil
        import subprocess
        from wowgold import addon, luaparse, terrain
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        nav = navigation.build(nav_world())
        n = math_ceil = -(-1000 // terrain.Q)  # squares per side
        n = int(n)
        row = "1:" + terrain._b36(n)
        ground = {"q": terrain.Q, "zones": {
            "1001": {"cont": "0", "bounds": [0, 0, 1000, 1000], "rows": n, "cols": n, "data": [row] * n},
            "1002": {"cont": "0", "bounds": [0, 1000, 1000, 2000], "rows": n, "cols": n, "data": [row] * n}}}
        d = Path(tempfile.mkdtemp(prefix="wowgold-stitch-"))
        (d / "Nav.lua").write_text(addon.nav_lua(nav))
        (d / "Ground.lua").write_text("WoWGoldFinderTerrain = " + luaparse.dumps(ground, compact_depth=3))
        here = Path(__file__).parent
        out = subprocess.run([lua, str(here / "nav_harness.lua"), str(here.parent / "addon" / "WoWGoldFinder"),
                              str(d / "Nav.lua"), "100", "100", "100", "1900", str(d / "Ground.lua")],
                             capture_output=True, text=True, timeout=60)
        self.assertIn("OK", out.stdout, out.stdout + out.stderr)
        line = out.stdout.split("GROUND ")[1].split("\n")[0]
        self.assertTrue(line.startswith("true ROUGH 0"), line)
        via = [tuple(float(v) for v in p.split(",")) for p in line.split(" VIA ")[1].split()]
        self.assertTrue(any(abs(x - 500) < 6 and abs(y - 1000) < 6 for x, y in via), via)  # through the crossing


class SpotTest(unittest.TestCase):
    """A spot holds one node at a time: count it once, split by the odds of each kind, and
    don't route a skilled miner to cheap grey nodes."""
    NODES = {1: {"id": 1, "name": "Copper Vein", "profession": "Mining", "skill": 1},
             2: {"id": 2, "name": "Tin Vein", "profession": "Mining", "skill": 65},
             3: {"id": 3, "name": "Silver Vein", "profession": "Mining", "skill": 75},
             4: {"id": 4, "name": "Iron Deposit", "profession": "Mining", "skill": 125},
             5: {"id": 5, "name": "Gold Vein", "profession": "Mining", "skill": 155}}

    def test_spot_odds(self):
        sh = gathering.spot_shares([1, 2, 3, 4, 5], self.NODES)
        self.assertAlmostEqual(sh[3], 0.1)
        self.assertAlmostEqual(sh[5], 0.1)
        for o in (1, 2, 4):
            self.assertAlmostEqual(sh[o], 0.8 / 3)
        self.assertAlmostEqual(sum(sh.values()), 1.0)
        self.assertEqual(gathering.spot_shares([5], self.NODES), {5: 1.0})  # a gold-only spot is gold
        spots = gathering.spots_of([(1, 100, 100), (4, 100, 100), (5, 100, 100), (2, 300, 300)], self.NODES)
        self.assertEqual(len(spots), 2)  # three kinds listed at one place: still one spot

    def test_what_you_saw_counts(self):
        """D8: an empty visit counts as much as it says. A node is up at a spot 7% of the time
        (14% of spots, half taken by others), so two empty visits are what you'd expect and
        barely matter; dozens in a row and the spot is likely one that never has a node."""
        zone = {"w": 3500, "h": 2333}
        p = 0.07
        self.assertEqual(gathering.trust((100, 100), zone, [], [], p), 1.0)
        self.assertEqual(gathering.trust((100, 100), zone, [(101, 100)], [(100, 100)], p), 1.5)  # you've mined there
        two = gathering.trust((100, 100), zone, [], [(100, 100), (101, 101)], p)  # empty twice
        self.assertAlmostEqual(two, 0.93 ** 2 / (0.75 * 0.93 ** 2 + 0.25))
        self.assertGreater(two, 0.95)
        self.assertEqual(gathering.trust((100, 100), zone, [], [(500, 500)], p), 1.0)  # somewhere else
        self.assertLess(gathering.trust((100, 100), zone, [], [(100, 100)] * 60, p), 0.1)
        # the more often a node is up, the more an empty visit says
        self.assertLess(gathering.spot_trust(5, 0.3, 0.25), gathering.spot_trust(5, 0.07, 0.25))
        self.assertEqual(gathering.spot_trust(0, 0.3, 0.25), 1.0)

    def test_skilled_miner_skips_copper(self):
        nodes = dict(self.NODES)
        pts = []
        for k in range(12):  # copper/iron/gold spots in one corner, tin/silver in another
            pts += [(1, 100 + k * 10, 100), (4, 100 + k * 10, 100), (5, 100 + k * 10, 100)]
            pts += [(2, 700 + k * 10, 700), (3, 700 + k * 10, 700)]
        geo = {"zones": {1436: {"map_id": 1436, "name": "Westfall", "w": 3500, "h": 2333}}, "nodes": nodes,
               "spawns": {1436: pts}, "npcs": {}, "skins": {}, "npc_spawns": {}}
        items = {2770: {"name": "Copper Ore", "sell_price": 5}, 2771: {"name": "Tin Ore", "sell_price": 6},
                 2775: {"name": "Silver Ore", "sell_price": 75}, 2772: {"name": "Iron Ore", "sell_price": 10},
                 2776: {"name": "Gold Ore", "sell_price": 100}}
        m = FakeMarket({"2770": 20, "2771": 25, "2775": 90, "2772": 60, "2776": 200})
        p = profile(professions=[{"id": 186, "skill": 164}], character={"name": "Brumboldt", "level": 34})
        members = gathering.members_from(p, None, {186: "Mining"})
        r = gathering.finder(m, items, geo, p, members, 0.05)["routes"][0]
        kinds = {x["node"] for x in r["mix"]}
        self.assertNotIn("Copper Vein", kinds)       # grey at 164 and worth much less: ride past
        self.assertIn("Iron Deposit", kinds)
        self.assertFalse(any("Copper" in (w[3] if len(w) > 3 else "") for w in r["waypoints"]))
        # each spot once: no kind can come out more often than there are spots on the loop
        self.assertLessEqual(sum(x["spawns"] for x in r["mix"]), 24 + 1e-6)
        # a beginner still gets copper
        p2 = profile(professions=[{"id": 186, "skill": 30}], character={"name": "New", "level": 10})
        r2 = gathering.finder(m, items, geo, p2, gathering.members_from(p2, None, {186: "Mining"}), 0.05)["routes"][0]
        self.assertIn("Copper Vein", {x["node"] for x in r2["mix"]})



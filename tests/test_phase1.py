"""1.4 features: community item names (forever-db), "likely gone" listing survival, polling
right after Blizzard publishes, and valuing materials you already own."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import math  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402
from pathlib import Path  # noqa: E402

import fdb_fixture  # noqa: E402
from wowgold import analysis, auctions, config, foreverdb  # noqa: E402
from wowgold.db import DB  # noqa: E402


def temp_db():
    return DB(Path(tempfile.mkdtemp(prefix="wowgold-p1-")) / "t.db")


class Serve:
    """Serves one body (or an error code) on a local port."""

    def __init__(self, body=b"", code=200):
        outer = self
        self.hits = 0

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.hits += 1
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/forever.json.gz"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class ForeverDbTest(unittest.TestCase):
    def test_reads_only_top_level_tables(self):
        t = foreverdb.tables(fdb_fixture.raw())
        self.assertEqual(len(t["item"]), len(fdb_fixture.DATA["item"]))  # not meta.counts.item (2)
        self.assertGreater(len(t["item"]), 2)
        self.assertIn("o1731", t["spz"])         # not meta.counts.spz
        self.assertEqual(t["oskill"]["1735"], ["Mining", 125])

    def test_extract(self):
        rows = foreverdb.extract(foreverdb.tables(fdb_fixture.raw()))
        nodes = {r[0]: r for r in rows["gather_nodes"]}
        self.assertNotIn(35253, nodes)  # "Mining Node Point Check" is a technical object
        self.assertEqual(nodes[1735][1:], ("Iron Deposit", "Mining", 125))
        zones = {r[0]: r for r in rows["zones"]}
        self.assertAlmostEqual(zones[1429][4], 3470, delta=1)  # width in yards
        self.assertAlmostEqual(zones[1429][5], 2314, delta=1)
        self.assertEqual(sum(1 for s in rows["gather_spawns"] if s[0] == 1731), 6)
        self.assertEqual({r[0] for r in rows["npcs"]}, {1000, 1001})  # only skinnable creatures
        self.assertIn((2318, 1000, 0.5), rows["skin_sources"])

    def test_sync_names_items_the_api_lacks(self):
        db = temp_db()
        now = int(time.time())
        db.many("INSERT INTO items (id, name, quality, level, required_level, item_class, item_subclass, sell_price, "
                "purchase_price, purchase_quantity, binding, stackable, source, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            (900001, "Item #900001", "COMMON", None, None, None, None, 0, 0, 1, None, 0, "missing", now),
            (900002, "Item #900002", "COMMON", None, None, None, None, 0, 0, 1, None, 0, "missing", now),
            (2770, "Copper Ore", "COMMON", 10, None, "Trade Goods", None, 5, 0, 1, None, 1, "forever", now)])
        srv = Serve(fdb_fixture.gz())
        try:
            info = foreverdb.sync(db, force=True, url=srv.url)
        finally:
            srv.close()
        self.assertTrue(info and info["counts"]["gather_nodes"] == 5)
        named = {r[0]: tuple(r) for r in db.q("SELECT id, name, quality, source FROM items")}
        self.assertEqual(named[900001][1:], ("Felbloom Sprig", "UNCOMMON", "forever-db"))
        self.assertEqual(named[900002][3], "missing")  # forever-db has no name for it either
        self.assertEqual(named[2770][3], "forever")    # API data is never overwritten
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM gather_spawns"), 18)

    def test_failures_are_recorded_and_retried_a_day_later(self):
        db = temp_db()
        srv = Serve(b"nope", code=500)
        old = foreverdb.URL
        foreverdb.URL = srv.url
        try:
            self.assertTrue(foreverdb.needs_sync(db))
            self.assertIsNone(foreverdb.sync(db))
            self.assertIn("error", db.kv_get("foreverdb_error"))
            self.assertFalse(foreverdb.needs_sync(db))  # not again for a day
            self.assertTrue(foreverdb.needs_sync(db, now=time.time() + 25 * 3600))
        finally:
            foreverdb.URL = old
            srv.close()

    def test_switched_off_in_tests(self):
        self.assertEqual(foreverdb.URL, "")
        self.assertFalse(foreverdb.needs_sync(temp_db()))


class SurvivalTest(unittest.TestCase):
    def test_counts_by_discount_bucket(self):
        # 40 listings at market price (100) and 4 deep discounts (40); 3 of the cheap ones vanish
        prev = [(i, "k", 1, 100, "LONG") for i in range(40)] + [(100 + i, "k", 1, 40, "LONG") for i in range(4)]
        now = [(i, 1, "k", 1, 100, "LONG") for i in range(40)] + [(103, 1, "k", 1, 40, "LONG")]
        out = auctions.survival_counts(prev, now, 3600)
        # 44 listings = liquidity tier 2; bucket 0 = under 50% of market value -> code 20
        self.assertEqual(out[20], (4, 3, 4.0))
        self.assertNotIn(23, out)
        # listings about to expire anyway (SHORT/MEDIUM) don't count
        short = [(i, "k", 1, 100, "LONG") for i in range(40)] + [(100 + i, "k", 1, 40, "SHORT") for i in range(4)]
        self.assertNotIn(20, auctions.survival_counts(short, now, 3600))

    def test_rate_and_still_listed(self):
        db = temp_db()
        ts = int(time.time()) - 1800
        db.x("INSERT INTO snapshots VALUES ('us', 111, 'commodities', ?, ?, 10, 3600)", (ts, ts))
        db.many("INSERT INTO listings VALUES ('us', 111, 'commodities', ?, 1, 'k', 1, ?, 'LONG')",
                [(i, 100) for i in range(10)] + [(99, 40)])
        day = ts - ts % 86400
        # half of the deep-discount listings gone within an hour
        db.x("INSERT INTO survival VALUES ('us', 111, 'commodities', 0, ?, 100, 50, 100)", (day,))
        m = auctions.Market(db, "us", 111)
        rate = m.gone_rate("k", 40)
        self.assertAlmostEqual(rate, math.log(2), places=3)
        self.assertAlmostEqual(m.still_listed("k", 40, now=ts + 3600), 0.5, places=2)
        self.assertIsNone(m.gone_rate("k", 99))  # at market value: no hint
        row = {"gone_rate": analysis._gone(m, "k", 40)}
        self.assertAlmostEqual(row["gone_rate"], 0.6931, places=3)

    def test_thin_buckets_borrow_the_feed_rate(self):
        db = temp_db()
        day = int(time.time()) // 86400 * 86400
        db.x("INSERT INTO survival VALUES ('us', 111, 'items', 0, ?, 5, 5, 5)", (day,))
        db.x("INSERT INTO survival VALUES ('us', 111, 'items', 2, ?, 60, 30, 60)", (day,))
        rates = auctions.gone_rates(db, "us", 111, day)
        self.assertIsNotNone(rates[("items", 0)])  # only 5 seen: uses the whole feed's rate
        self.assertAlmostEqual(rates[("items", 2)], math.log(2), places=3)


class GearProofTest(unittest.TestCase):
    """Single gear items need 5+ sales over 3+ hours for sales ✓; stackable goods 3 over 2."""

    def market_with(self, feed, key, sales):
        db = temp_db()
        now = int(time.time()) // 3600 * 3600
        for h in range(12):  # 12 hourly snapshots: plenty of watching time
            db.x("INSERT INTO snapshots VALUES ('us', 111, ?, ?, ?, 10, 3600)", (feed, now - h * 3600, now))
        db.x("INSERT INTO listings VALUES ('us', 111, ?, 1, 2389, ?, 1, 20000, 'VERY_LONG')", (feed, key))
        day = now - now % 86400
        db.x("INSERT INTO price_daily VALUES ('us', 111, ?, ?, 1, 1, 1, 1, 1, 1, 12, 0)", (key, day))
        if day > now - 86400 * 3:
            db.x("INSERT OR IGNORE INTO price_daily VALUES ('us', 111, ?, ?, 1, 1, 1, 1, 1, 1, 12, 0)", (key, day - 86400))
        for h, n in sales:  # (hours ago, auctions sold that hour)
            db.x("INSERT INTO sales VALUES ('us', 111, ?, ?, ?, ?, ?, ?)", (feed, key, now - h * 3600, n, n * 19900, n))
        return auctions.Market(db, "us", 111)

    def test_gear_needs_five_sales_over_three_hours(self):
        """...not counting its single biggest hour, so one burst can't prove it alone."""
        self.assertEqual(self.market_with("items", "2389", [(1, 1), (3, 1), (8, 1)]).evidence("2389"), "unproven")
        self.assertEqual(self.market_with("items", "2389", [(1, 2), (3, 2)]).evidence("2389"), "unproven")
        self.assertEqual(self.market_with("items", "2389", [(1, 2), (3, 2), (5, 1)]).evidence("2389"), "unproven")
        self.assertEqual(self.market_with("items", "2389", [(1, 2), (3, 2), (5, 2), (7, 1)]).evidence("2389"), "sold")
        self.assertEqual(self.market_with("items", "2389", [(1, 9), (3, 1), (5, 1), (7, 1)]).evidence("2389"), "unproven")

    def test_stackable_goods_keep_the_lighter_rule(self):
        self.assertEqual(self.market_with("commodities", "2770", [(1, 2), (3, 1)]).evidence("2770"), "unproven")
        self.assertEqual(self.market_with("commodities", "2770", [(1, 2), (3, 1), (5, 1), (7, 1)]).evidence("2770"), "sold")

    def test_one_burst_doesnt_set_the_price(self):
        """1,063 crates 'sold' at 2.99s in one hour, then buyers only take 99c ones: the
        price buyers typically pay is 99c, not the 2.83s unit-weighted average."""
        db = temp_db()
        now = int(time.time()) // 3600 * 3600
        key = "250000"
        for h in range(12):
            db.x("INSERT INTO snapshots VALUES ('us', 116, 'commodities', ?, ?, 10, 3600)", (now - h * 3600, now))
        db.x("INSERT INTO listings VALUES ('us', 116, 'commodities', 1, 250000, ?, 542, 99, 'VERY_LONG')", (key,))
        day = now - now % 86400
        for d in (day, day - 86400):
            db.x("INSERT OR IGNORE INTO price_daily VALUES ('us', 116, ?, ?, 1, 1, 1, 1, 1, 1, 12, 0)", (key, d))
        for h, units, price in ((6, 1063, 299), (4, 21, 99), (2, 10, 99), (1, 59, 99)):
            db.x("INSERT INTO sales VALUES ('us', 116, 'commodities', ?, ?, ?, ?, 3)", (key, now - h * 3600, units, units * price))
        m = auctions.Market(db, "us", 116)
        self.assertEqual(m.evidence(key), "sold")
        self.assertEqual(round(m.sold_price[key]), 99)
        self.assertEqual(round(m.recent_sold_price(key)), 99)
        self.assertEqual(auctions.typical_price(150, [100, 200, 300]), 150)  # weighted lower: kept

    def test_rule(self):
        self.assertFalse(auctions.proven("items", 3, 4))
        self.assertTrue(auctions.proven("items", 3, 5))
        self.assertTrue(auctions.proven("commodities", 2, 3))
        self.assertFalse(auctions.proven("commodities", 1, 5))


class PublishTimingTest(unittest.TestCase):
    def test_offset(self):
        base = 1_800_000_000 - 1_800_000_000 % 3600
        self.assertEqual(auctions.publish_offset([base + h * 3600 + 240 for h in range(5)]), 240)
        wrap = [base + 3570, base + 3600 + 20, base + 7200 + 3590, base + 3 * 3600 + 5]
        off = auctions.publish_offset(wrap)
        self.assertTrue(off >= 3560 or off <= 30, off)
        self.assertIsNone(auctions.publish_offset([base + 60, base + 3600 + 1800, base + 7200 + 3000]))
        self.assertIsNone(auctions.publish_offset([base + 240, base + 3840]))  # too few

    def test_scheduler_checks_just_after_publish(self):
        from wowgold.app import App, OVERDUE_RETRY, PUBLISH_GRACE
        # its own database: other test modules may have pointed config.DB_PATH at theirs
        old_db, config.DB_PATH = config.DB_PATH, Path(tempfile.mkdtemp(prefix="wowgold-p1-")) / "app.db"
        try:
            app = App()
        finally:
            config.DB_PATH = old_db
        old = config.REFRESH_MINUTES
        config.REFRESH_MINUTES = 90
        try:
            p = app.profile("local")
            hid = config.houses_for(p)["home"]
            base = int(time.time()) // 3600 * 3600 - 4 * 3600
            for h in range(4):
                for feed in ("items", "commodities"):
                    app.db.x("INSERT INTO snapshots VALUES ('us', ?, ?, ?, ?, 1, 3600)",
                             (hid, feed, base + h * 3600 + 240, base + h * 3600 + 260))
            last = base + 3 * 3600 + 240
            app.last_auto = last + 30
            due = last + 3600
            self.assertEqual(app.next_check_at(now=last + 600), due + PUBLISH_GRACE)
            # the snapshot is late: retry every 2 minutes for a while
            app.last_auto = due + PUBLISH_GRACE
            self.assertEqual(app.next_check_at(now=due + 200), app.last_auto + OVERDUE_RETRY)
            # very late: back to the normal interval
            self.assertEqual(app.next_check_at(now=due + 3000), app.last_auto + 5400)
        finally:
            config.REFRESH_MINUTES = old


class FakeMarket:
    def __init__(self, buy, sell):
        self.buy, self.sell = buy, sell

    def buy_price(self, key):
        return self.buy.get(key)

    def sale_price(self, key):
        return self.sell.get(key), "sold"


class OwnMaterialsTest(unittest.TestCase):
    def test_owned_materials_cost_what_selling_them_raw_nets(self):
        m = FakeMarket({"2770": 35}, {"2770": 30})
        items = {2770: {"sell_price": 5}}
        market = analysis.CostModel(m, items, [], "horde", owned={"2770": 40}, own_value="market", cut=0.05)
        self.assertEqual(market.unit_cost(2770), (30 * 0.95, "Own"))
        free = analysis.CostModel(m, items, [], "horde", owned={"2770": 40}, own_value="free")
        self.assertEqual(free.unit_cost(2770), (0, "Own"))
        none = analysis.CostModel(m, items, [], "horde")
        self.assertEqual(none.unit_cost(2770), (35, "AH"))

    def test_shopping_plan_for_a_craft(self):
        """What a craft quest tells you to get: your own ore first, the rest bought, bars smelted
        from it (their materials before them), a vendor item from the vendor."""
        m = FakeMarket({"2770": 10, "2771": 12, "2840": 100}, {"2770": 9})
        m.ladders = {"2770": [(10, 5), (12, 20), (40, 50)], "2771": [(12, 100)]}
        items = {2770: {"sell_price": 1}, 2771: {"sell_price": 1}, 2840: {"sell_price": 5},
                 2880: {"sell_price": 0, "purchase_price": 100, "purchase_quantity": 1}}
        smelt = {"id": 1, "name": "Smelt Copper", "crafted_item": 2840, "crafted_qty": 1, "reagents": [(2770, 1)]}
        model = analysis.CostModel(m, items, [smelt], "horde", owned={"2770": 8}, own_value="market", cut=0.05)
        model.vendor_ids = {2880}
        steps = model.shopping(2840, 20)
        self.assertEqual(steps, [
            {"do": "have", "item_id": 2770, "qty": 8},                     # your 8 ore first
            {"do": "buy", "item_id": 2770, "qty": 12, "max_price": 12},     # 12 more: 5 at 10c + 7 at 12c
            {"do": "craft", "item_id": 2840, "qty": 20, "recipe": "Smelt Copper"},
        ])
        self.assertEqual(model.shopping(2880, 3), [{"do": "vendor_buy", "item_id": 2880, "qty": 3, "price": 100}])
        self.assertEqual(model.max_price(2770, 500, 10), 15)  # never more than 1.5x the cheapest

    def test_own_first_then_buy_the_rest(self):
        """D7: own 3, need 5: your 3 and 2 bought; the batch's later crafts buy it all. A craft's
        cost counts yours at what selling them raw nets (Own materials: market) or nothing (free)."""
        m = FakeMarket({"2770": 10}, {"2770": 9})
        m.ladders = {"2770": [(10, 100)]}
        items = {2770: {"sell_price": 1}, 2851: {"sell_price": 1}}
        belt = {"id": 2, "name": "Belt", "crafted_item": 2851, "crafted_qty": 1, "reagents": [(2770, 5)]}
        free = analysis.CostModel(m, items, [belt], "horde", owned={"2770": 3}, own_value="free", vendor_ids=set())
        self.assertEqual(free.shopping(2770, 5), [{"do": "have", "item_id": 2770, "qty": 3},
                                                  {"do": "buy", "item_id": 2770, "qty": 2, "max_price": 10}])
        crafts, short = free.batch(belt, 2851, 3)
        self.assertEqual([(c, per[2770][:2]) for c, per, _steps in crafts], [(20, (20, 3)), (50, (50, 0)), (50, (50, 0))])
        self.assertIsNone(short)
        market = analysis.CostModel(m, items, [belt], "horde", owned={"2770": 3}, own_value="market", cut=0.05,
                                    vendor_ids=set())
        self.assertAlmostEqual(market.batch(belt, 2851, 1)[0][0][0], 3 * 9 * 0.95 + 2 * 10)
        # the batch: totals for 1, 2, 3 crafts (each sells for 45): one craft (yours) makes the most
        totals = analysis.craft_totals(crafts, 45, 1, {})
        self.assertEqual([t for t, _lost in totals], [25, 20, 15])
        # deposits of postings that expire: the more you post, the slower they sell, the more you lose
        # (one sells a day, 24h postings: k posted wait k/2 days on average, k x 30c x k/2 lost)
        slow = analysis.craft_totals([(10, {}, [])] * 4, 45, 1, {"post_hours": 24}, dep=30, ahead=0, rate=1)
        self.assertEqual([(round(t), round(lost)) for t, lost in slow], [(20, 15), (10, 60), (-30, 135), (-100, 240)])

    def test_party_crafter(self):
        """D10/F11: the party as one crafter: a recipe counts if anyone knows it; a profession goes by
        known recipes only when everyone who has it was read with their list (else by their skill)."""
        p = {"professions": [{"id": 185, "skill": 120}, {"id": 197, "skill": 50}], "use_known_recipes": True,
             "character": {"name": "Me", "known_recipes": [1, 2], "professions": [185, 197]},
             "party": [{"name": "Saint", "professions": [{"id": 185, "skill": 288}], "known_recipes": None},
                       {"name": "Ann", "professions": [{"id": 197, "skill": 200}, {"id": 171, "skill": 90}],
                        "known_recipes": [7]}]}
        c = analysis.party_crafter(p)
        skills = {x["id"]: x["skill"] for x in c["professions"]}
        # Cooking: Saint has no list, so Cooking goes by his skill (288); yours still counts (1, 2)
        self.assertEqual(skills, {185: 288, 197: 200, 171: 90})
        self.assertEqual(c["character"]["known_recipes"], [1, 2, 7])
        self.assertEqual(c["character"]["professions"], [171, 197])
        recipes = [{"id": i, "profession_id": pid} for i, pid in ((1, 185), (3, 185), (2, 197), (4, 197), (7, 171), (8, 171))]
        th = {i: (1, 300, 310, 0) for i in (3, 4, 8)}  # (3, 4, 8: needing ~275)
        got = {r["id"]: k for r, _req, k in analysis.craftable_recipes(recipes, th, c)[0]}
        self.assertEqual(got, {1: True, 3: None, 2: True, 7: True})  # 3: Saint's skill; 4, 8: no one knows them
        # without a party, nothing changes
        solo = analysis.party_crafter(dict(p, party=[]))
        self.assertEqual({x["id"]: x["skill"] for x in solo["professions"]}, {185: 120, 197: 50})
        self.assertEqual((solo["character"]["known_recipes"], solo["character"]["professions"]), ([1, 2], [185, 197]))
        # stored with the party member (None: not read)
        v = config.validate_profile({"party": [{"name": "A", "known_recipes": [5, "6", "x"]}, {"name": "B"}]})
        self.assertEqual([m["known_recipes"] for m in v["party"]], [[5, 6], None])

    def test_craft_task_buys_every_material_it_buys(self):
        """D10: a craft task's auction house buys are every buy step of its plan (the ore for the bars
        it smelts too), so no two tasks of a plan buy the same thing."""
        from wowgold import planner
        row = {"recipe_id": 7, "recipe": "Copper Chain Belt", "name": "Copper Chain Belt", "item_id": 2851,
               "key": "2851", "crafts": 2, "cost": 100, "total_profit": 300, "sell_to": "AH", "sell_price": 500,
               "out_qty": 1, "verified": True,
               "reagents": [{"item_id": 2840, "qty": 6, "unit_cost": 20, "source": "Craft (Smelt Copper)"},
                            {"item_id": 2589, "qty": 1, "unit_cost": 5, "source": "AH"}],
               "materials": [{"do": "have", "item_id": 2770, "qty": 4}, {"do": "buy", "item_id": 2770, "qty": 8, "max_price": 12},
                             {"do": "buy", "item_id": 2589, "qty": 2, "max_price": 5},
                             {"do": "craft", "item_id": 2840, "qty": 12, "recipe": "Smelt Copper"}]}
        t = planner.tasks_from({"crafting": [row]}, {"home": None, "blackwater": None}, 0)[0]
        self.assertEqual(t["buy"], [("home", "2770"), ("home", "2589")])
        flip = {"kind": "flip", "buy": [("home", "2770")], "sell": [("home", "2770")]}
        self.assertTrue(set(t["buy"]) & set(flip["buy"]))  # (the planner never picks both)

    def test_craft_quest_steps(self):
        from wowgold import planner
        row = {"recipe_id": 7, "recipe": "Copper Chain Belt", "name": "Copper Chain Belt", "item_id": 2851,
               "key": "2851", "crafts": 2, "cost": 100, "total_profit": 300, "sell_to": "AH", "sell_price": 500,
               "out_qty": 1, "verified": True, "known": False, "teach_item": {"item_id": 9000, "price": 2500},
               "reagents": [{"item_id": 2840, "qty": 6, "unit_cost": 20, "source": "Craft (Smelt Copper)"}],
               "materials": [{"do": "have", "item_id": 2770, "qty": 4}, {"do": "buy", "item_id": 2770, "qty": 8, "max_price": 12},
                             {"do": "craft", "item_id": 2840, "qty": 12, "recipe": "Smelt Copper"}]}
        t = planner.tasks_from({"crafting": [row]}, {"home": None, "blackwater": None}, 0)[0]
        self.assertEqual([s["do"] for s in t["steps"]], ["learn", "have", "buy", "craft", "craft", "post"])
        self.assertEqual(t["steps"][0], {"do": "learn", "recipe": "Copper Chain Belt", "house": "home", "item_id": 9000,
                                         "max_price": 2500})
        self.assertEqual(t["steps"][2]["house"], "home")

    def test_raw_value_never_below_vendor(self):
        m = FakeMarket({}, {"9": 2})
        model = analysis.CostModel(m, {9: {"sell_price": 10}}, [], "horde")
        self.assertEqual(model.raw_value(9), 10)

    def test_profile_validation(self):
        p = config.validate_profile({"own_materials": {"2770": "40", "x": 3, "5": -1}, "own_value": "weird"})
        self.assertEqual(p["own_materials"], {"2770": 40})
        self.assertEqual(p["own_value"], "market")


if __name__ == "__main__":
    unittest.main()

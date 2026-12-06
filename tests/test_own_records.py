"""1.12.3: what the addon records in game, used where it beats the shipped data (BUILD_PLAN §7).

- Craft costs: a vendor reagent costs what you saw a merchant charge in game (your reputation
  discount included).
- Money per kill: the copper you looted, shown next to forever-db's coin range, and in gold an
  hour from learned.MONEY_KILLS kills.
- Drop rates: your kills and drops pooled with forever-db's recorded ones (bestiary.load), each
  drop saying how many of the kills are yours.
With no records, or with their record switch off in game, every number stays as it was."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import copy  # noqa: E402
import unittest  # noqa: E402

import test_phase2 as p2  # noqa: E402  (its fixture: forever-db's test creatures, zones and spawns)
from wowgold import analysis, bestiary, farming, gathering, learned  # noqa: E402

THUG = 2000  # Defias Thug: 20 kills recorded in forever-db, Linen Cloth in 12, 40c a kill (10c-80c)


class FakeApp:
    def __init__(self, db):
        self.db = db


class Market:
    def __init__(self, buy):
        self.buy = buy

    def buy_price(self, key):
        return self.buy.get(key)

    def sale_price(self, key):
        return None, None


class VendorPrices(unittest.TestCase):
    """Craft costs use the vendor prices you saw in game."""

    def test_the_price_you_saw_wins(self):
        items = {2880: {"purchase_price": 100, "purchase_quantity": 1}}
        flux = {"id": 1, "name": "Flux Brew", "crafted_item": 9, "crafted_qty": 1, "reagents": [(2880, 2)]}
        listed = analysis.CostModel(Market({"2880": 150}), items, [flux], "horde")
        seen = analysis.CostModel(Market({"2880": 150}), items, [flux], "horde", seen={2880: 80})
        for model in (listed, seen):
            model.vendor_ids = {2880}
        self.assertEqual(listed.unit_cost(2880), (100, "Vendor"))
        self.assertEqual(seen.unit_cost(2880), (80, "Vendor"))
        self.assertEqual(seen.recipe_cost(flux), 160)
        self.assertEqual(seen.shopping(2880, 3), [{"do": "vendor_buy", "item_id": 2880, "qty": 3, "price": 80}])
        # a merchant you saw sell it in game counts, even when no list says merchants sell it (F10)
        unlisted = analysis.CostModel(Market({"2880": 150}), items, [flux], "horde", seen={2880: 80}, vendor_ids=set())
        self.assertEqual(unlisted.unit_cost(2880), (80, "Vendor"))
        # ...and without a record or a list, it's bought on the auction house
        bare = analysis.CostModel(Market({"2880": 150}), items, [flux], "horde", vendor_ids=set())
        self.assertEqual(bare.unit_cost(2880), (150, "AH"))

    def test_prices_from_your_merchant_records(self):
        db = p2.geo_db()
        self.assertEqual(learned.vendor_prices(db), {})  # no records: nothing changes
        db.many("INSERT INTO vendor_seen VALUES (?,?,?,?,?,?)", [
            (1, 2880, 160, 2, 0, 50),   # 80c each (a stack of 2)
            (2, 2880, 90, 1, 0, 60),    # dearer elsewhere
            (3, 2880, 5, 1, 1, 70),     # limited stock: not what you can count on
            (4, 2320, 10, 1, 0, 0)])    # the shipped pack's (time 0): someone else's discount
        self.assertEqual(learned.vendor_prices(db), {2880: 80})
        db.kv_set("records_off", ["recordVendors"])  # switched off in game: its records aren't used
        self.assertEqual(learned.vendor_prices(db), {})

    def test_the_switch_comes_from_the_game(self):
        db = p2.geo_db()
        learned.import_saved(FakeApp(db), {"settings": {"off": {"recordVendors": True, "tipAge": True}}}, 1000)
        self.assertEqual(db.kv_get("records_off"), ["recordVendors"])
        self.assertFalse(learned.record_on(db, "recordVendors"))
        self.assertTrue(learned.record_on(db, "recordLoot"))
        learned.import_saved(FakeApp(db), {"settings": {"off": {}}}, 2000)
        self.assertTrue(learned.record_on(db, "recordVendors"))


class OwnLoot(unittest.TestCase):
    """Money per kill and drop rates from your own loot records."""

    def setUp(self):
        self.db = p2.geo_db()
        self.geo = gathering.load_geo(self.db)
        self.m = p2.FakeMarket({"2589": 100, "2770": 30})

    def farm(self):
        data = farming.load(self.db)
        rows = farming.farming(self.m, p2.FarmingTest.ITEMS, data, self.geo, p2.profile(faction="horde", node_competition=0.5),
                               10, 0.05, creatures=bestiary.load(self.db))
        return {r["npc_id"]: r for r in rows}

    def creature(self, full=True):
        data = bestiary.load(self.db)
        valuer = bestiary.Valuer(self.m, p2.FarmingTest.ITEMS, 0.05, farming.load(self.db))
        return bestiary.entry(data["creatures"][THUG], data, valuer, self.geo, p2.profile(faction="horde"), 10, full=full)

    def record(self, kills, items, money=None, money_kills=0):
        saved = {THUG: {"k": kills, "i": items}}
        if money is not None:
            saved[THUG].update(m=money, mk=money_kills)
        learned.import_saved(FakeApp(self.db), {"loot": saved}, 1000)

    def test_no_records_no_change(self):
        farm, beast, data = self.farm(), self.creature(), bestiary.load(self.db)
        self.assertNotIn("money_yours", beast)
        self.assertNotIn("money_yours", farm[THUG])
        # records with the switch off in game: as if there were none
        self.record(10, {2589: 5, 2770: 2}, money=1500, money_kills=10)
        self.db.kv_set("records_off", ["recordLoot"])
        self.assertEqual(self.farm(), farm)
        self.assertEqual(self.creature(), beast)
        self.assertEqual(bestiary.load(self.db)["drops"], data["drops"])
        self.db.kv_set("records_off", [])
        self.assertNotEqual(self.farm()[THUG], farm[THUG])

    def test_money_you_looted(self):
        self.record(10, {}, money=1350, money_kills=9)  # 1s 50c a kill, but only 9 kills
        before, beast = self.farm()[THUG], self.creature()
        self.assertNotIn("money_yours", before)  # (the creature view's line only)
        self.assertEqual((before["money"], before["money_estimated"]), (40, False))  # too few: forever-db's
        self.assertEqual((beast["money_yours"], beast["money"], beast["money_range"]), ([150, 9], 40, [10, 80]))
        self.record(10, {}, money=1500, money_kills=10)  # the 10th: yours counts
        thug, beast = self.farm()[THUG], self.creature()
        self.assertEqual((thug["money"], thug["money_estimated"]), (150, False))
        self.assertGreater(thug["gold_h"], before["gold_h"])
        self.assertEqual((beast["money"], beast["money_yours"]), (150, [150, 10]))
        self.assertNotIn("money_yours", self.creature(full=False))  # (the detail only)

    def test_drops_pooled_with_forever_dbs(self):
        before = self.farm()[THUG]
        self.record(10, {2589: 5, 2770: 2})  # 10 kills: 5 Linen Cloth, 2 Copper Ore (forever-db has none)
        thug = self.farm()[THUG]
        linen = next(d for d in thug["drops"] if d["item_id"] == 2589)
        ore = next(d for d in thug["drops"] if d["item_id"] == 2770)
        self.assertEqual((linen["seen"], linen["of"], linen["yours"]), (17, 30, 10))  # (12 + 5) in (20 + 10)
        self.assertAlmostEqual(linen["chance"], 17 / 30, places=4)  # (verified: seen 5+ times, the kills' own rate)
        self.assertEqual((ore["seen"], ore["of"], ore["yours"]), (2, 30, 10))
        self.assertEqual((thug["kills_recorded"], thug["kills_yours"], thug["basis"]), (30, 10, "verified"))
        self.assertIn("10 yours", thug["basis_tip"])
        self.assertNotEqual(thug["item_value"], before["item_value"])
        # the creature view: the same pooled counts, each drop saying how many kills are yours
        drops = {x["item_id"]: x for x in self.creature()["drops"]}
        self.assertEqual((drops[2589]["seen"], drops[2589]["of"], drops[2589]["yours"], drops[2589]["src"]), (17, 30, 10, "rec"))
        # (Copper Ore, seen twice and on no list: an assumption, the few drops seen)
        self.assertEqual((drops[2770]["seen"], drops[2770]["of"], drops[2770]["src"]), (2, 30, "few"))
        self.assertEqual(drops[2589]["basis"], "Verified: seen 17 times in 30 WoW: Forever kills (10 yours).")
        self.assertEqual(drops[2770]["basis"], "Assumption: too little WoW: Forever data yet (2 in 30 kills, 10 yours).")
        self.assertAlmostEqual(drops[2589]["chance"], round(17 / 30, 4))

    def test_your_kills_count_where_forever_db_has_many(self):
        """Every recorded kill corrects the estimate: yours count however many forever-db has."""
        self.db.x("UPDATE mobs SET kills=60 WHERE id=?", (THUG,))
        self.db.x("UPDATE mob_drops SET kills=60 WHERE npc_id=?", (THUG,))
        self.db.x("UPDATE creatures SET kills=60 WHERE id=?", (THUG,))
        farm, data = self.farm(), copy.deepcopy(bestiary.load(self.db)["drops"])
        self.record(10, {2589: 5, 2770: 2})
        self.assertNotEqual(self.farm()[THUG]["item_value"], farm[THUG]["item_value"])
        pooled = {d[0]: d for d in bestiary.load(self.db)["drops"][THUG]}
        self.assertEqual(pooled[2770][3:6], (2, 70, 10))  # 2 seen in 60 + 10 kills, 10 of them yours
        self.assertNotEqual(bestiary.load(self.db)["drops"], data)

    def test_export_to_the_addon(self):
        """Bestiary.lua's coin field carries your money (~copper.kills) and a pooled drop your kills
        (an 8th value): both only when there are records."""
        from wowgold import addon

        class App:
            def __init__(s, db, m, geo):
                s.db, s.m, s.geo_ = db, m, geo

            def xp_state(s, p):
                return {"level": 10, "ratio": 1.0}

            def bestiary_data(s):
                return bestiary.load(s.db)

            def _valuer(s, p):
                return bestiary.Valuer(s.m, p2.FarmingTest.ITEMS, 0.05, farming.load(s.db))

            def geo(s):
                return s.geo_

        app = App(self.db, self.m, self.geo)
        p = p2.profile(faction="horde")
        plain = addon.bestiary_lua(app, p)["mobs"][THUG].split("|")
        self.assertEqual(plain[19], "10.80")
        self.assertTrue(all(len(d.split(".")) == 12 for d in plain[12].split(";")))
        self.record(10, {2589: 5}, money=1000, money_kills=10)
        mine = addon.bestiary_lua(app, p)["mobs"][THUG].split("|")
        self.assertEqual(mine[19], "10.80~100.10")
        linen = next(d for d in mine[12].split(";") if d.startswith("2589."))
        self.assertEqual(linen.split(".")[4:], ["17", "30", "0", "10", "", "", "", ""])



class MerchantsThatPriceMaterials(unittest.TestCase):
    """App.vendor_ids: a material counts as sold by merchants (crafting, crates, writs, the item view)
    by the Buy from vendor rule: at least analysis.MIN_VENDORS everyday merchants that trade with you
    carry it. One seasonal stall (the Darkmoon Faire's Flik) or another faction's merchants don't."""

    def test_three_everyday_merchants_of_yours(self):
        import tempfile
        from pathlib import Path
        from wowgold import app as appmod, staticdata
        from wowgold.db import DB
        db = DB(Path(tempfile.mkdtemp(prefix="wowgold-vendors-")) / "w.db")
        npcs = [(1, "H"), (2, "H"), (3, "AH"), (4, "A"), (5, "A"), (6, "A"), (14860, "AH")]
        db.many("INSERT INTO creatures (id, name, min_lv, max_lv, rank, fac) VALUES (?, 'm', 1, 1, 0, ?)", npcs)
        sold = [(100, 1), (100, 2), (100, 3),      # three of yours: counts
                (200, 1), (200, 2), (200, 4),      # two of yours and an Alliance one: doesn't
                (300, 4), (300, 5), (300, 6),      # Alliance only: doesn't
                (18662, 14860),                    # one Darkmoon Faire stall: doesn't
                (400, 1), (400, 2), (400, 3)]      # three, but one of them in limited stock: doesn't
        db.many("INSERT INTO vendor_items (item_id, npc_id) VALUES (?, ?)", sold)

        class Fake:
            cached = staticmethod(lambda key, compute, keep=0: compute())
        fake = Fake()
        fake.db = db
        real = staticdata.vendor_stock, staticdata.vendor_item_ids
        staticdata.vendor_stock, staticdata.vendor_item_ids = (lambda: (set(), {400: {3}})), (lambda: {2880})
        try:
            ids = appmod.App.vendor_ids(fake, "horde")
        finally:
            staticdata.vendor_stock, staticdata.vendor_item_ids = real
        self.assertEqual(analysis.MIN_VENDORS, 3)
        self.assertEqual(set(ids), {2880, 100})

if __name__ == "__main__":
    unittest.main()

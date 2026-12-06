"""Creatures and XP, one number everywhere (BUILD_PLAN §8, D4): drop rates estimated from the classic
1.12 loot tables and corrected by recorded kills, money, the XP formula in the server's whole
numbers, rested XP and the time to level, health and mana, skinning and opened containers."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import gzip  # noqa: E402
import json  # noqa: E402
import unittest  # noqa: E402

import test_phase2 as p2  # noqa: E402  (forever-db's test creatures, zones and spawns)
from wowgold import bestiary, config, farming, gathering, learned, staticdata  # noqa: E402

THUG, GOLEM = 2000, 2001
AIR = 7069


class Classic:
    """The shipped classic table swapped for a test one (staticdata caches it)."""

    def __init__(self, loot=None, nocoin=(), stats=None):
        self.table = {"loot": loot or {}, "nocoin": set(nocoin), "stats": stats or {}}

    def __enter__(self):
        self.keep = staticdata._CLASSIC
        staticdata._CLASSIC = self.table
        return self

    def __exit__(self, *exc):
        staticdata._CLASSIC = self.keep


class FakeApp:
    def __init__(self, db):
        self.db = db


class Blend(unittest.TestCase):
    """rate = (BLEND_KILLS x calibration x classic + seen) / (BLEND_KILLS + kills)."""

    def setUp(self):
        self.db = p2.geo_db()

    def test_estimate_then_correct(self):
        # Linen Cloth on the Thug: classic says 60%; forever-db saw 12 in 20 kills; the Guard (10
        # kills) and Hogger (10) are this item's other recorded creatures: they set its calibration
        with Classic(loot={THUG: {2589: 0.6}, 2002: {2589: 0.5}, 2003: {2589: 0.9}}):
            data = bestiary.load(self.db)
        cal = data["calibration"][2589]
        # seen 12 + 5 + 10 drops where the classic rates expect 0.6*20 + 0.5*10 + 0.9*10, from 0.6 with weight 10
        self.assertAlmostEqual(cal, (27 + bestiary.CAL_START * bestiary.CAL_WEIGHT) / (26 + bestiary.CAL_WEIGHT))
        linen = next(d for d in data["drops"][THUG] if d[0] == 2589)
        self.assertEqual(linen[2:5], ("blend", 12, 20))
        self.assertAlmostEqual(linen[1], (bestiary.BLEND_KILLS * cal * 0.6 + 12) / (bestiary.BLEND_KILLS + 20))
        # no recorded kills: the estimate alone, listed (not hidden) and labelled so
        with Classic(loot={9999: {2589: 0.6}, THUG: {2589: 0.6}}):
            self.db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank) VALUES (9999, 'Nobody Recorded', 10, 10, 0)")
            data = bestiary.load(self.db)
        est = data["drops"][9999][0]
        self.assertEqual((est[0], est[2], est[3], est[4]), (2589, "est", 0, 0))
        self.assertAlmostEqual(est[1], data["calibration"][2589] * 0.6)
        self.assertEqual((bestiary.basis_text(0), bestiary.basis_text(1234)), ("estimate", "1,234 kills"))

    def test_whirlwind_shredder(self):
        """6 Dec, in game: "only 3 Elemental Air after about 20 shredders and rippers", with 85% a kill
        shown. That was the classic table's 84.82% as it stood. Forever's recordings on the other air
        elementals (Ripper 8 in 60 kills, Stormwalker 1 in 61, Thundering Exile 7 in 150) scale
        it to about an eighth; recorded kills of the Shredder itself then take over."""
        rows = [(2762, "Thundering Exile", 150, 0.2643, 7), (11576, "Whirlwind Ripper", 60, 0.7902, 8),
                (11577, "Whirlwind Stormwalker", 61, 0.8366, 1), (11578, "Whirlwind Shredder", 0, 0.8482, 0)]
        for nid, name, kills, _p0, n in rows:
            self.db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank, kills) VALUES (?, ?, 33, 34, 0, ?)",
                      (nid, name, kills))
            if kills:
                self.db.x("INSERT INTO creature_drops (npc_id, item_id, chance, src, n, kills) VALUES (?, ?, ?, 'rec', ?, ?)",
                          (nid, AIR, n / kills, n, kills))
            else:  # (forever-db's drop table: the classic rate where nobody recorded a kill)
                self.db.x("INSERT INTO creature_drops (npc_id, item_id, chance, src) VALUES (?, ?, ?, 'db')", (nid, AIR, _p0))
        loot = {nid: {AIR: p0} for nid, _name, _k, p0, _n in rows}
        with Classic(loot=loot, nocoin=[nid for nid, *_ in rows]):
            data = bestiary.load(self.db)
            cal = data["calibration"][AIR]
            self.assertAlmostEqual(cal, (16 + 6) / (0.2643 * 150 + 0.7902 * 60 + 0.8366 * 61 + 10), places=6)
            air = {nid: next(d for d in data["drops"][nid] if d[0] == AIR) for nid, *_ in rows}
            self.assertAlmostEqual(air[11578][1], cal * 0.8482)           # the estimate: about 13%
            self.assertLess(air[11578][1], 0.15)
            self.assertEqual(air[11578][2], "est")
            self.assertAlmostEqual(air[11576][1], (50 * cal * 0.7902 + 8) / 110)  # recorded kills pull it to 8 in 60
            # the hover says the basis, with the classic table's number it was scaled from
            v = bestiary.Valuer(p2.FakeMarket({str(AIR): 6000}), {AIR: {"name": "Elemental Air", "sell_price": 100}},
                                0.05, None)
            drop = v.loot(data["drops"][11578], 33)[0][0]
            self.assertEqual(drop["basis"], "estimate (84.8% in the classic tables, scaled to what players saw)")
            rip = v.loot(data["drops"][11576], 33)[0][0]
            self.assertEqual(rip["basis"], "estimate (79.0% in the classic tables) corrected by 8 of 60 kills")
            # no money in their loot: none, not an estimate for their level
            self.assertEqual(v.money(data["creatures"][11578], 33), (0, False))
            # your loot records don't count on a creature with no money: a kill that drops nothing
            # leaves no loot to open, so they only show the kills that had something (in game: 3 of 3)
            learned.import_saved(FakeApp(self.db), {"loot": {11578: {"k": 3, "i": {AIR: 3}, "m": 0, "mk": 3}}}, 1000)
            again = bestiary.load(self.db)
        self.assertEqual(again["drops"][11578], data["drops"][11578])
        self.assertEqual((again["creatures"][11578]["kills"], again["creatures"][11578]["yours"]), (0, 0))

    def test_a_classic_rate_the_kills_rule_out(self):
        with Classic(loot={THUG: {2589: 0.6, 2770: 0.3}}):
            data = bestiary.load(self.db)
        # Copper Ore: 30% in classic, never seen in 20 kills (0.7^20 < 1%): left out
        self.assertNotIn(2770, [d[0] for d in data["drops"][THUG]])
        self.assertEqual(data["ruled_out"][(THUG, 2770)], (0.3, 20))

    def test_drop_basis_words(self):
        self.assertEqual(bestiary.drop_basis("rec", 12, 20, 5), "12 of 20 kills, 5 yours")
        self.assertEqual(bestiary.drop_basis("est", 0, 0, 0, 75), "estimate (0.75% in the classic tables, scaled to what players saw)")
        self.assertEqual(bestiary.drop_basis("blend", 3, 1200, 0, 8482),
                         "estimate (84.8% in the classic tables) corrected by 3 of 1,200 kills")
        self.assertIn("1,234 recorded kills (10 yours)", bestiary.basis_tip(1234, 10))
        self.assertIn("estimate", bestiary.basis_tip(0))


class Money(unittest.TestCase):
    def test_coin_rule(self):
        v = bestiary.Valuer(p2.FakeMarket({}), {}, 0.05, None, nocoin={7})
        v.money_lv = {10: 55}
        c = {"id": 1, "gold": 40, "gold_n": 20, "kills": 20, "fdb_kills": 20}
        self.assertEqual(v.money(c, 10), (40, False))                                   # recorded
        self.assertEqual(v.money(dict(c, id=7, gold=None, gold_n=None), 10), (0, False))  # none in its classic loot
        self.assertEqual(v.money(dict(c, gold=None, gold_n=None), 10), (0, False))      # none in 20+ recorded kills
        self.assertEqual(v.money(dict(c, gold=None, gold_n=None, kills=19, fdb_kills=19), 10), (55, True))  # an estimate
        self.assertEqual(v.money(dict(c, mine_money=(150, learned.MONEY_KILLS)), 10), (150, False))  # what you looted
        self.assertTrue(bestiary.no_coin(dict(c, id=7, gold=None), {7}))
        self.assertFalse(bestiary.no_coin(dict(c, id=7), {7}))  # Forever's kills recorded money: it has some


class XP(unittest.TestCase):
    def test_kill_xp_in_whole_numbers(self):
        """The server's integer maths (cMaNGOS): 134 at 3 levels below (not 134.5 rounded to 135)."""
        for mob, lv, rank, want in [(28, 28, 0, 185), (30, 28, 0, 204), (25, 28, 0, 134), (28, 28, 1, 370), (20, 28, 0, 0),
                                    (33, 28, 0, 222), (39, 38, 0, 247), (41, 38, 0, 270), (36, 38, 0, 195), (55, 60, 0, 243)]:
            self.assertEqual(bestiary.kill_xp(mob, lv, rank), want, (mob, lv, rank))
        self.assertEqual([bestiary.scaled_xp(185, r) for r in (1.1, 0.97, 1.0)], [204, 179, 185])

    def test_rested_and_time_to_level(self):
        """The user's example: 49,897 XP to level with 4,580 rested at 10,941 XP an hour is about 4.1
        hours (rested XP counts once, not as a doubled rate), and 184 kills of a 247 XP creature."""
        self.assertAlmostEqual(bestiary.level_hours(49897, 4580, 10941), (49897 - 4580) / 10941)
        self.assertEqual(bestiary.kills_to_level(49897, 4580, 247), 184)
        # a pool over half the way: it covers half (each kill's bonus is at most the kill's own XP)
        self.assertAlmostEqual(bestiary.level_hours(1000, 900, 100), 5.0)
        self.assertEqual(bestiary.kills_to_level(1000, 900, 10), 50)
        rate, minutes = bestiary.rested_rate(10941, 4580)
        self.assertEqual(rate, 21882)
        self.assertAlmostEqual(minutes, 4580 / 10941 * 60)
        self.assertIsNone(bestiary.rested_rate(10941, 0))


class Stats(unittest.TestCase):
    def test_health_estimate_then_yours(self):
        data = {"stats": {"classic": {1561: (40, 41, 1750, 1902, 0, 0)}, "seen": {}}}
        self.assertEqual(bestiary.stats_at(data, 1561, 41), (2473, 0, True))  # 1,902 x 1.3: what the user read in game
        self.assertEqual(bestiary.stats_at(data, 1561, 40), (2275, 0, True))
        data["stats"]["seen"][1561] = {41: (2500, 0)}
        self.assertEqual(bestiary.stats_at(data, 1561, 41), (2500, 0, False))  # yours replaces it
        self.assertEqual(bestiary.stats_at(data, 1561, 40), (round(1750 * 2500 / 1902), 0, True))  # its factor elsewhere
        self.assertIsNone(bestiary.stats_at(data, 5, 10))

    def test_the_shipped_classic_table(self):
        """tools/build_classic_creatures.py's output, as shipped (cMaNGOS classic-db, GPL-3.0)."""
        path = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "wowgold",
                             "classic_creatures.json.gz")
        keep, kept = config.CLASSIC_CREATURES_PATH, staticdata._CLASSIC
        try:
            config.CLASSIC_CREATURES_PATH, staticdata._CLASSIC = path, None
            cl = staticdata.classic_creatures()
        finally:
            config.CLASSIC_CREATURES_PATH, staticdata._CLASSIC = keep, kept
        self.assertAlmostEqual(cl["loot"][11578][AIR], 0.8482)    # Whirlwind Shredder's Elemental Air
        self.assertIn(11578, cl["nocoin"])
        self.assertEqual(cl["stats"][1561], (40, 41, 1750, 1902, 0, 0))  # Bloodsail Raider
        self.assertGreater(len(cl["loot"]), 3000)
        with open(path, "rb") as f:
            self.assertIn("cMaNGOS", json.loads(gzip.decompress(f.read()))["source"])


class SkinningAndContainers(unittest.TestCase):
    def test_one_skinning_value(self):
        prices = gathering.Prices(p2.FakeMarket({"2318": 100, "249427": 1000}), p2.ITEMS, 0.0)
        skins = {1000: [(2318, 0.5), (249427, 0.03)]}
        v = bestiary.Valuer(p2.FakeMarket({"2318": 100, "249427": 1000}), p2.ITEMS, 0.0, None, skins=skins,
                            skinning=100, nocoin=set())
        self.assertEqual(v.skin(1000, 6), gathering.skin_value(skins[1000], prices))
        self.assertEqual(v.skin(1000, 40), 0.0)   # needs more skill than you have
        self.assertEqual(bestiary.Valuer(p2.FakeMarket({}), p2.ITEMS, 0.0, None, skins=skins, nocoin=set()).skin(1000, 6), 0.0)
        self.assertEqual([gathering.party_kills(n) for n in (1, 2, 3)], [1.0, 1.7, 2.4])

    def test_opened_containers_your_class_can_open(self):
        db = p2.geo_db()
        data = farming.load(db)
        self.assertEqual(farming._unit(gathering.Prices(p2.FakeMarket({}), {900030: {"name": "Box", "sell_price": 5}}, 0.0),
                                       {900030: {"name": "Box", "sell_price": 5}}, 900030, data["world"], {900030: 900}),
                         (900, False, "goods"))


if __name__ == "__main__":
    unittest.main()

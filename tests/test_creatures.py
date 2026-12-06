"""Creatures and XP, one number everywhere (BUILD_PLAN §8, D4): drop rates verified by WoW: Forever's
kills or estimated (the classic 1.12 loot tables scaled, similar creatures, Forever's level-wide items)
and corrected by them, money, the XP formula in the server's whole numbers, rested XP and the time to
level, health and mana, skinning and opened containers."""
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
    """The user's rule, 6 Dec: "if it is not a drop rate that is correct and verified in wow forever, it
    needs to be labelled as an assumption and that data for it doesnt exist yet". An item's rate on a
    creature is verified once WoW: Forever players saw it drop VERIFIED_DROPS (5) times there: n of k
    kills, as it is. Any other is an assumption: rate = (BLEND_KILLS x estimate + seen) / (BLEND_KILLS + kills)."""

    def setUp(self):
        self.db = p2.geo_db()

    def test_estimate_then_correct(self):
        # Linen Cloth: classic says 60% on the Thug, 50% on the Guard, 90% on Hogger, 30% on the Golem;
        # forever-db saw 12 in the Thug's 20 kills, 5 in the Guard's 10, 10 in Hogger's 10 and 2 in the
        # Golem's 30: they set its calibration
        with Classic(loot={THUG: {2589: 0.6}, 2002: {2589: 0.5}, 2003: {2589: 0.9}, GOLEM: {2589: 0.3}}):
            data = bestiary.load(self.db)
        cal = data["calibration"][2589]
        self.assertAlmostEqual(cal, (29 + bestiary.CAL_START * bestiary.CAL_WEIGHT) / (35 + bestiary.CAL_WEIGHT))
        self.assertEqual(bestiary.VERIFIED_DROPS, 5)
        drop = {nid: next(d for d in data["drops"][nid] if d[0] == 2589) for nid in (THUG, 2002, GOLEM, 2004)}
        # seen 5+ times: verified, what the kills dropped as it is (the Guard's 5 in 10 too)
        self.assertEqual(drop[THUG][1:5], (12 / 20, "rec", 12, 20))
        self.assertEqual(drop[2002][1:5], (5 / 10, "rec", 5, 10))
        # seen twice in the Golem's 30: an assumption, the classic rate scaled, pulled toward 2 in 30
        self.assertEqual(drop[GOLEM][2:5], ("blend", 2, 30))
        self.assertAlmostEqual(drop[GOLEM][1], (bestiary.BLEND_KILLS * cal * 0.3 + 2) / (bestiary.BLEND_KILLS + 30))
        self.assertEqual(drop[GOLEM][7:], ("classic", cal))
        # on the same creature, one item verified and another an assumption: the Golem's Copper Ore,
        # 9 in 30 (no classic list has it), is what its kills dropped
        ore = next(d for d in data["drops"][GOLEM] if d[0] == 2770)
        self.assertEqual(ore[1:5], (9 / 30, "rec", 9, 30))
        # Few Records (no classic list): what similar creatures in its zone dropped, corrected by its 3 kills
        self.assertEqual((drop[2004][2], drop[2004][7]), ("blend", "similar"))
        self.assertEqual(data["creatures"][2004]["est"]["kind"], "similar")
        # no recorded kills: the estimate alone, listed (not hidden) and labelled so
        with Classic(loot={9999: {2589: 0.6}, THUG: {2589: 0.6}}):
            self.db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank) VALUES (9999, 'Nobody Recorded', 10, 10, 0)")
            data = bestiary.load(self.db)
        est = data["drops"][9999][0]
        self.assertEqual((est[0], est[2], est[3], est[4]), (2589, "est", 0, 0))
        self.assertAlmostEqual(est[1], data["calibration"][2589] * 0.6)
        self.assertEqual(data["creatures"][9999]["est"], {"kind": "classic"})
        self.assertEqual([bestiary.basis_text(s) for s in (0, 0.79, 0.8, 1.0)],
                         ["assumption", "assumption", "verified", "verified"])
        self.assertEqual([bestiary.drop_verified(n) for n in (0, 4, 5, 60)], [False, False, True, True])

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
            self.assertAlmostEqual(air[11578][1], cal * 0.8482)           # the assumption: about 13%
            self.assertLess(air[11578][1], 0.15)
            self.assertEqual(air[11578][2], "est")
            self.assertEqual(air[11576][1:3], (8 / 60, "rec"))  # seen 8 times in the Ripper's 60 kills: verified
            self.assertEqual(air[2762][1:3], (7 / 150, "rec"))
            self.assertEqual(air[11577][2], "blend")             # once in the Stormwalker's 61: an assumption
            # the hover says the basis in the user's words: the Shredder's an assumption, the classic rate
            # and the factor it was scaled by; the Ripper's what its kills dropped
            v = bestiary.Valuer(p2.FakeMarket({str(AIR): 6000}), {AIR: {"name": "Elemental Air", "sell_price": 100}},
                                0.05, None)
            drop = v.loot(data["drops"][11578], 34)[0][0]
            self.assertEqual(drop["basis"], "Assumption: no WoW: Forever data yet. Classic 1.12 rate 84.8%, scaled to what "
                             "WoW: Forever players see of Elemental Air elsewhere (×0.15).")
            rip = v.loot(data["drops"][11576], 34)[0][0]
            self.assertEqual(rip["basis"], "Verified: seen 8 times in 60 WoW: Forever kills.")
            storm = v.loot(data["drops"][11577], 34)[0][0]
            self.assertEqual(storm["basis"], "Assumption: too little WoW: Forever data yet (1 in 61 kills). Classic 1.12 "
                             "rate 83.7%, scaled, corrected by these kills.")
            # no money in their loot: none, not an estimate for their level
            self.assertEqual(v.money(data["creatures"][11578], 33), (0, False))
            # your loot records don't count on a creature with no money: a kill that drops nothing
            # leaves no loot to open, so they only show the kills that had something (in game: 3 of 3)
            learned.import_saved(FakeApp(self.db), {"loot": {11578: {"k": 3, "i": {AIR: 3}, "m": 0, "mk": 3}}}, 1000)
            again = bestiary.load(self.db)
        self.assertEqual(again["drops"][11578], data["drops"][11578])
        self.assertEqual((again["creatures"][11578]["kills"], again["creatures"][11578]["yours"]), (0, 0))

    def test_a_classic_rate_the_kills_rule_out(self):
        """An item the estimate has but RULE_OUT_KILLS+ kills never dropped: left out when the estimate
        would have shown at least once with 99% odds, else kept as an assumption at the (low) blend."""
        for nid, name, kills in ((3100, "Tested Brute", 100), (3101, "Never Drops It", 60), (3102, "Rare Dropper", 50),
                                 (3103, "Few Kills", 20), (3104, "Lonely Oddity", 4)):
            self.db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank, kills) VALUES (?, ?, 20, 20, 0, ?)",
                      (nid, name, kills))
        # the Brute dropped Copper Ore 30 times in 100 kills: its factor is about 0.9 of classic's
        self.db.x("INSERT INTO creature_drops (npc_id, item_id, chance, src, n, kills) VALUES (3100, 2770, 0.3, 'rec', 30, 100)")
        self.db.x("INSERT INTO creature_drops (npc_id, item_id, chance, src, n, kills) VALUES (3104, 4306, 0.5, 'few', 2, 4)")
        with Classic(loot={3100: {2770: 0.3}, 3101: {2770: 0.3}, 3102: {2770: 0.01}, 3103: {2770: 0.3}}):
            data = bestiary.load(self.db)
        cal = data["calibration"][2770]
        rate0 = cal * 0.3
        # 60 kills without one, where about 17% a kill was expected (0.83^60: far under 1%): left out
        self.assertNotIn(2770, [d[0] for d in data["drops"][3101]])
        self.assertEqual(data["ruled_out"][(3101, 2770)], (rate0, 60))
        self.assertLess((1 - rate0) ** 60, bestiary.RULE_OUT_ODDS)
        # 50 kills without a 0.6% item: likely enough (76%), so it stays, an assumption at the blend
        rare = next(d for d in data["drops"][3102] if d[0] == 2770)
        self.assertEqual(rare[2:5], ("blend", 0, 50))
        self.assertAlmostEqual(rare[1], bestiary.BLEND_KILLS * cal * 0.01 / (bestiary.BLEND_KILLS + 50))
        # under RULE_OUT_KILLS kills: never left out, however likely
        few = next(d for d in data["drops"][3103] if d[0] == 2770)
        self.assertEqual(few[2:5], ("blend", 0, 20))
        self.assertNotIn((3103, 2770), data["ruled_out"])
        # no estimate at all (no classic list, nothing similar): the few drops seen, drops / (kills + 5)
        self.assertEqual(data["drops"][3104][0][1:5], (2 / (4 + farming.PRIOR_KILLS), "few", 2, 4))

    def test_drop_basis_words(self):
        """6 Dec, the user: "if it is not a drop rate that is correct and verified in wow forever, it
        needs to be labelled as an assumption and that data for it doesnt exist yet". The hovers he
        gave, word for word."""
        db = bestiary.drop_basis
        self.assertEqual(db("rec", 8, 60), "Verified: seen 8 times in 60 WoW: Forever kills.")
        self.assertEqual(db("rec", 1200, 1234, 5), "Verified: seen 1,200 times in 1,234 WoW: Forever kills (5 yours).")
        self.assertEqual(db("est", 0, 0, 0, "classic", 8482, 150, "Elemental Air", 34),
                         "Assumption: no WoW: Forever data yet. Classic 1.12 rate 84.8%, scaled to what WoW: Forever "
                         "players see of Elemental Air elsewhere (×0.15).")
        self.assertEqual(db("est", 0, 0, 0, "similar", est={"kind": "similar", "names": ["Whirlwind Ripper", "Whirlwind Stormwalker"],
                                                            "kills": 121}),
                         "Assumption: no WoW: Forever data yet. Taken from similar WoW: Forever creatures: Whirlwind Ripper, "
                         "Whirlwind Stormwalker (121 kills).")
        self.assertEqual(db("est", 0, 0, 0, "level", level=33, per10k=17),
                         "Assumption: no WoW: Forever data yet for this creature. Dropped by creatures of every kind around "
                         "level 33: about 1 in 590 kills.")
        self.assertEqual(db("blend", 1, 27, 0, "classic", 16, 600),
                         "Assumption: too little WoW: Forever data yet (1 in 27 kills). Classic 1.12 rate 0.16%, scaled, "
                         "corrected by these kills.")
        self.assertEqual(db("est", 0, 0, 0, "usual", 75, 600), "Assumption: no WoW: Forever data yet. Classic 1.12 rate "
                         "0.75%, scaled by WoW: Forever's usual factor (×0.60).")
        self.assertEqual(db("few", 3, 3), "Assumption: too little WoW: Forever data yet (3 in 3 kills).")
        self.assertEqual([bestiary.one_in(x) for x in (0, 1, 17, 45, 99, 100, 1260, 10000)],
                         ["10,000+", "10,000", "590", "220", "100", "100", "8", "1"])
        self.assertEqual([bestiary.factor_text(x) for x in (150, 42, 1000, 1500)], ["0.15", "0.042", "1.00", "1.50"])
        # a creature: verified when WoW: Forever's data verifies 80% of its value a kill
        self.assertEqual(bestiary.basis_tip(0.93, 1234, 10), "Verified: 93% of its value a kill rests on WoW: Forever "
                                                             "data (1,234 kills, 10 yours).")
        self.assertEqual(bestiary.basis_tip(0, 0, est={"kind": "classic"}), "Assumption: no WoW: Forever data yet. Drop "
                         "rates: the classic 1.12 loot tables, scaled to what WoW: Forever players see.")
        self.assertEqual(bestiary.basis_tip(0.4, 27, est={"kind": "similar", "names": ["Whirlwind Ripper"], "kills": 60}),
                         "Assumption: too little WoW: Forever data yet (27 kills verify 40% of its value a kill). Taken "
                         "from similar WoW: Forever creatures: Whirlwind Ripper (60 kills).")
        self.assertEqual(bestiary.basis_tip(0, 0), "Assumption: no WoW: Forever data yet. Nothing is known of its own "
                         "loot: only what creatures of every kind drop around its level.")

    def test_verified_share(self):
        """A creature's tag: verified when its verified rates and verified money make up VERIFIED_SHARE
        (80%) of its value a kill, else an assumption."""
        loot = [{"src": "rec", "value": 50.0}, {"src": "blend", "value": 30.0}, {"src": "est", "value": 10.0}]
        self.assertEqual(bestiary.verified_share(10, True, loot, 100), 0.6)
        self.assertEqual(bestiary.verified_share(10, False, loot, 100), 0.5)
        self.assertEqual(bestiary.verified_share(40, True, loot[:1], 100), 0.9)
        self.assertEqual(bestiary.verified_share(0, True, [], 0), 0.0)
        self.assertEqual([bestiary.row_verified(s) for s in (0.79, 0.8, 1.0)], [False, True, True])
        self.assertEqual([bestiary.money_verified(h, k) for h, k in (("rec", 9), ("rec", 10), ("mine", 10), ("none", 19),
                                                                    ("none", 20), ("guess", 500), ("similar", 500))],
                         [False, True, True, False, True, False, False])
        # entry: the share, the tag and the hover, the same row everywhere
        db = self.db
        with Classic(loot={THUG: {2589: 0.6}}):
            data = bestiary.load(db)
        v = bestiary.Valuer(p2.FakeMarket({"2589": 100}), p2.ITEMS, 0.0, None, nocoin=set())
        p = p2.profile(faction="alliance")
        e = bestiary.entry(data["creatures"][THUG], data, v, {"zones": {}}, p, 10)
        self.assertEqual(e["verified"], bestiary.row_verified(e["verified_share"]))
        self.assertEqual(e["basis"], bestiary.basis_text(e["verified_share"]))
        self.assertEqual(e["basis_tip"], bestiary.basis_tip(e["verified_share"], e["kills_recorded"], 0, {"kind": "classic"}))

    def test_verified_creatures_rank_first(self):
        """Wherever creatures are ranked by gold, the verified come first, then the assumptions,
        each group by gold (the user's rule, 6 Dec): the Gold list, Enemies by gold an hour or a
        kill."""
        rows = [{"npc_id": 1, "verified": False, "gold_h": 900, "value_kill": 90},
                {"npc_id": 2, "verified": True, "gold_h": 100, "value_kill": 95},
                {"npc_id": 3, "verified": True, "gold_h": 300, "value_kill": 10},
                {"npc_id": 4, "verified": False, "gold_h": 50, "value_kill": 99}]
        self.assertEqual([r["npc_id"] for r in sorted(rows, key=bestiary.rank_key)], [3, 2, 1, 4])
        self.assertEqual([r["npc_id"] for r in sorted(rows, key=lambda r: bestiary.rank_key(r, "value_kill"))], [2, 3, 4, 1])
        self.assertEqual(bestiary.GOLD_SORTS, ("gold_h", "value_kill"))
        # the web's own sorts (/api/farming, /api/xp): by gold, the verified first, each group as asked
        from wowgold import server

        def order(**qs):
            return [r["npc_id"] for r in server._sorted(rows, qs, server.FARMING_SORTS, bestiary.GOLD_SORTS)]
        self.assertEqual(order(sort="gold_h"), [3, 2, 1, 4])
        self.assertEqual(order(sort="value_kill"), [2, 3, 4, 1])
        self.assertEqual(order(sort="gold_h", asc="1"), [2, 3, 4, 1])
        self.assertEqual(order(sort="kills_h"), [1, 2, 3, 4])  # (no value: as they came; other orders don't group)


class Estimate(unittest.TestCase):
    """bestiary.estimate (the research's "R+", 6 Dec): one estimate for every creature before WoW:
    Forever's kills verify it: its classic list scaled; else similar recorded creatures; plus Forever's
    level-wide items."""

    @staticmethod
    def creature(nid, name, lv, kills=0, gold=None, gold_n=None, typ=None):
        return {"id": nid, "name": name, "min": lv, "max": lv, "kills": kills, "fdb_kills": kills, "type": typ,
                "gold": gold, "gold_n": gold_n}

    def test_similar_creatures(self):
        c = self.creature
        creatures = {1: c(1, "Whirlwind Ripper", 34, 60, 300, 40), 2: c(2, "Whirlwind Stormwalker", 35, 61, 500, 40),
                     3: c(3, "Whirlwind Shredder", 34),                      # first name word, within 5 levels
                     4: c(4, "Whirlwind Ripper", 50),                        # the same name: any level
                     5: c(5, "Whirlwind Elder", 45),                         # 10 levels off: no tier finds enough
                     6: c(6, "Sandfury Hexer", 34, 30), 7: c(7, "Sandfury Axe", 34, 25),
                     8: c(8, "Hexed Troll", 36),                             # its zone and type (troll: Humanoid)
                     9: c(9, "Quiet Thing", 34, 3)}                          # 3 kills: can't stand in for others
        recorded = {1: {AIR: (8, 60), 4234: (2, 60)}, 2: {AIR: (1, 61)}, 6: {4306: (6, 30)}, 7: {4306: (3, 25)},
                    9: {AIR: (3, 3)}}
        spawns = {6: {1446: [(1, 1)] * 3}, 7: {1446: [(1, 1)] * 2}, 8: {1446: [(2, 2)]}, 3: {1443: [(3, 3)]}}
        classic = {"loot": {}, "info": {6: (7, 0), 7: (7, 0)}, "words": {"troll": {"Humanoid": 4}}}
        est = bestiary.estimate(creatures, classic, {}, recorded, spawns)
        b = est["basis"]
        self.assertEqual(b[3], {"kind": "similar", "names": ["Whirlwind Stormwalker", "Whirlwind Ripper"], "kills": 121,
                                "tier": "name word"})
        self.assertAlmostEqual(est["rates"][3][AIR][0], 9 / (121 + bestiary.SIMILAR_SHRINK))
        self.assertEqual(est["rates"][3][AIR][1], "similar")
        self.assertEqual(b[4]["tier"], "same name")
        self.assertEqual(b[4]["kills"], 60)
        self.assertIsNone(b[5])
        self.assertEqual(b[8], {"kind": "similar", "names": ["Sandfury Hexer", "Sandfury Axe"], "kills": 55,
                                "tier": "zone and type"})
        self.assertAlmostEqual(est["rates"][8][4306][0], 9 / (55 + bestiary.SIMILAR_SHRINK))
        # Forever's own creatures (not in cMaNGOS): their money is what the similar ones drop (the median)
        self.assertEqual(est["money"][3], 500)
        self.assertNotIn(6, est["money"])
        self.assertEqual(bestiary.infer_type("Hexed Troll", classic["words"]), "Humanoid")

    def test_level_wide_items(self):
        """Forever's own items (ids 200000+) dropped by creatures of many kinds, on no classic list:
        every creature gets them at the rate pooled over recorded kills within 2 levels."""
        c = self.creature
        creatures, recorded = {}, {}
        kinds = ["Beast", "Humanoid", "Undead", "Beast", "Humanoid"]
        for i, kind in enumerate(kinds):
            creatures[10 + i] = c(10 + i, f"Kind{i} Mob{i}", 30 + i % 2, 20, typ=kind)
            recorded[10 + i] = {250000: (1, 20)}
        creatures[20] = c(20, "Nobody Recorded", 31)
        creatures[21] = c(21, "Far Away", 60)
        one_kind = {nid: dict(cr, type="Beast") for nid, cr in creatures.items()}
        est = bestiary.estimate(creatures, {"loot": {}}, {}, recorded, {})
        self.assertEqual(est["level_wide"], {250000})
        self.assertAlmostEqual(est["rates"][20][250000][0], 5 / 100)
        self.assertEqual(est["rates"][20][250000][1], "level")
        self.assertNotIn(21, est["rates"])                     # nobody recorded around level 60
        # one kind of creature only (a race's own item), or on a classic list: not level-wide
        self.assertEqual(bestiary.estimate(one_kind, {"loot": {}}, {}, recorded, {})["level_wide"], set())
        self.assertEqual(bestiary.estimate(creatures, {"loot": {21: {250000: 0.1}}}, {}, recorded, {})["level_wide"], set())

    def test_classic_lists_scaled(self):
        c = self.creature
        creatures = {1: c(1, "Recorded Bear", 20, 100), 2: c(2, "Unrecorded Bear", 20)}
        recorded = {1: {2318: (30, 100)}}
        classic = {"loot": {1: {2318: 0.5}, 2: {2318: 0.4, 4865: 0.02}}}
        est = bestiary.estimate(creatures, classic, {}, recorded, {})
        f = (30 + bestiary.CAL_START * bestiary.CAL_WEIGHT) / (50 + bestiary.CAL_WEIGHT)
        self.assertEqual(est["calibration"], {2318: f})
        self.assertEqual(est["rates"][2][2318], (f * 0.4, "classic", 0.4, f))
        # an item no recorded creature has on its list: the usual factor
        self.assertEqual(est["rates"][2][4865], (bestiary.CAL_START * 0.02, "usual", 0.02, bestiary.CAL_START))
        self.assertEqual(est["basis"][2], {"kind": "classic"})


class MoneyBasis(unittest.TestCase):
    def test_verified_or_an_assumption(self):
        """Money a kill: verified when recorded coin from MONEY_VERIFIED_KILLS (10) kills backs it, or no
        coin in NO_COIN_KILLS (20); else an assumption, in the same words as a drop's."""
        self.assertEqual((bestiary.MONEY_VERIFIED_KILLS, bestiary.NO_COIN_KILLS), (10, 20))
        v = bestiary.Valuer(p2.FakeMarket({}), {}, 0.05, None, nocoin={7})
        c = {"id": 1, "gold": 40, "gold_n": 20, "kills": 20, "fdb_kills": 20}
        similar = {"kind": "similar", "names": ["Whirlwind Ripper"], "kills": 60}
        cases = [
            (c, ("rec", 20), "", "Verified: the average of 20 WoW: Forever kills."),
            (dict(c, gold_n=10), ("rec", 10), "", "Verified: the average of 10 WoW: Forever kills."),
            (dict(c, gold_n=5), ("rec", 5), "assumption",
             "Assumption: too little WoW: Forever data yet (5 kills). The average of those kills."),
            (dict(c, gold=None, gold_n=None), ("none", 20), "", "Verified: no coin in 20 WoW: Forever kills."),
            (dict(c, id=7, gold=None, gold_n=None, kills=0, fdb_kills=0), ("none", 0), "assumption",
             "Assumption: no WoW: Forever data yet. None: its classic 1.12 loot has no coin."),
            (dict(c, gold=None, gold_n=None, kills=19, fdb_kills=19), ("guess", 0), "assumption",
             "Assumption: no WoW: Forever data yet. A guess for its level."),
            (dict(c, gold=None, gold_n=None, kills=0, fdb_kills=0, similar_money=55), ("similar", 0), "assumption",
             "Assumption: no WoW: Forever data yet. What similar WoW: Forever creatures drop: Whirlwind Ripper (60 kills)."),
            (dict(c, mine_money=(150, 25)), ("mine", 25), "", "Verified: what you looted in 25 kills."),
        ]
        for cr, basis, text, tip in cases:
            self.assertEqual(v.money_basis(cr), basis, cr)
            self.assertEqual((bestiary.money_text(*basis), bestiary.money_tip(*basis, est=similar)), (text, tip), cr)
        # a guess for its level, or what similar creatures drop, is never verified, however many kills
        self.assertEqual(bestiary.money_text("guess", 500), "assumption")
        self.assertEqual(bestiary.money_text("similar", 500), "assumption")
        self.assertEqual(v.money(dict(c, gold=None, gold_n=None, kills=0, fdb_kills=0, similar_money=55), 10), (55, True))


class SameWords(unittest.TestCase):
    """Word for word the same in the app and the game (6 Dec): the addon's twins in Mobs.lua say what
    bestiary's wording functions say, for every case (the pipeline test checks them on the data too)."""
    SHARES = [0, 0.29, 0.79, 0.8, 0.81, 1.0]
    KILLS = [0, 1, 9, 10, 19, 20, 27, 1234, 15000]
    ESTS = [None, {"kind": "classic"}, {"kind": "similar", "names": ["Whirlwind Ripper", "Whirlwind Stormwalker"], "kills": 121},
            {"kind": "similar", "names": [], "kills": 60}]
    # (src, seen, of, yours, how, classic, factor, name, level, est, per10k)
    DROPS = [("rec", 8, 60, 0, None, None, None, "Elemental Air", 34, None, 1333),
             ("rec", 1200, 1234, 5, None, None, None, "Linen Cloth", 12, None, 9724),
             ("est", 0, 0, 0, "classic", 8482, 149, "Elemental Air", 34, None, 1260),
             ("est", 0, 0, 0, "classic", 8482, 42, "Elemental Air", 34, None, 356),
             ("est", 0, 0, 0, "usual", 75, 600, "Linen Cloth", 12, None, 45),
             ("est", 0, 0, 0, "similar", None, None, "Bone Chip", 20, 2, 300),
             ("est", 0, 0, 0, "level", None, None, "Forever Token", 33, None, 17),
             ("est", 0, 0, 0, "level", None, None, "Forever Token", 60, None, 0),
             ("est", 0, 0, 0, None, None, None, "Odd Thing", 10, None, 10),
             ("blend", 1, 27, 0, "classic", 16, 600, "Silk Cloth", 30, None, 9),
             ("blend", 0, 19, 3, "usual", 120, 600, "Wool Cloth", 20, None, 99),
             ("blend", 2, 40, 0, "similar", None, None, "Bone Chip", 20, 3, 600),
             ("blend", 1, 30, 0, "level", None, None, "Forever Token", 33, None, 40),
             ("few", 3, 3, 0, None, None, None, "Odd Thing", 10, None, 3750)]
    PER10K = [0, 1, 3, 17, 45, 99, 100, 101, 1260, 9999, 10000]

    @staticmethod
    def lua(value):
        if value is None:
            return "nil"
        if isinstance(value, str):
            return "'" + value.replace("'", "\\'") + "'"
        if isinstance(value, dict):
            return "{" + ", ".join(f"{k} = {SameWords.lua(v)}" for k, v in value.items()) + "}"
        if isinstance(value, (list, tuple)):
            return "{" + ", ".join(SameWords.lua(v) for v in value) + "}"
        return repr(value)

    def test_lua_says_the_same(self):
        import shutil
        import subprocess
        from pathlib import Path
        from test_timefmt import lua_function
        from wowgold import addon
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        root = Path(__file__).resolve().parent.parent / "addon" / "WoWGoldFinder"
        mobs = (root / "Mobs.lua").read_text()
        a, b = mobs.index("-- the rules that verify a number"), mobs.index("-- (score, label): lower is easier")
        rules = addon.verify_model()
        body = (lua_function((root / "UI.lua").read_text(), "ns.Thousands") + "\n" + mobs[a:b])
        calls, want = [], []
        for share in self.SHARES:
            calls.append(f"print(ns.BasisText({share}))")
            want.append(bestiary.basis_text(share))
            for k in self.KILLS:
                for y in (0, 3):
                    for est in self.ESTS:
                        calls.append(f"print(ns.BasisTip({share}, {k}, {y}, {self.lua(est)}))")
                        want.append(bestiary.basis_tip(share, k, y, est))
        for k in self.KILLS:
            for how in bestiary.MONEY_HOW:
                for est in self.ESTS:
                    calls += [f"print(ns.MoneyText('{how}', {k}))", f"print(ns.MoneyTip('{how}', {k}, {self.lua(est)}))",
                              f"print('[' .. ns.MoneyNote('{how}', {k}) .. ']')"]
                    text = bestiary.money_text(how, k)
                    want += [text, bestiary.money_tip(how, k, est), f"[{f' ({text})' if text else ''}]"]
        for src, seen, of, yours, how, classic, factor, name, level, est, per10k in self.DROPS:
            e = self.ESTS[est] if isinstance(est, int) else est
            d = {"src": src, "seen": seen, "of": of, "yours": yours, "how": how, "classic": classic, "factor": factor,
                 "per10k": per10k}
            calls.append(f"print(ns.DropBasis({self.lua(d)}, {self.lua(name)}, {level}, {self.lua(e)}))")
            want.append(bestiary.drop_basis(src, seen, of, yours, how, classic, factor, name, level, e, per10k))
        for x in self.PER10K:
            calls.append(f"print(ns.OneIn({x}))")
            want.append(bestiary.one_in(x))
        for x in (1, 16, 99, 100, 8482, 10000):
            calls += [f"print(ns.ClassicText({x}))", f"print(ns.FactorText({x}))"]
            want += [bestiary.classic_text(x), bestiary.factor_text(x)]
        # the rules: the same constants (one each, sent in Bestiary.lua and Data.lua)
        for n in (0, 4, 5, 60):
            calls.append(f"print(tostring(ns.DropVerified({n})))")
            want.append(str(bestiary.drop_verified(n)).lower())
        for how, k in (("rec", 9), ("rec", 10), ("mine", 10), ("none", 19), ("none", 20), ("guess", 500), ("similar", 99)):
            calls.append(f"print(tostring(ns.MoneyVerified('{how}', {k})))")
            want.append(str(bestiary.money_verified(how, k)).lower())
        prog = ("local ns = { Badge = function(k, t) return t end }\n"
                f"function ns.Bestiary() return {{ model = {self.lua(rules)} }} end\n"
                + body + "\n" + "\n".join(calls))
        out = subprocess.run([lua, "-"], input=prog, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = out.stdout.splitlines()
        self.assertEqual(len(got), len(want))
        for g, w, c in zip(got, want, calls):
            self.assertEqual(g, w, c)
        # files without the rules verify nothing (an older Data.lua): every number an assumption
        old = ("local ns = { Badge = function(k, t) return t end }\nfunction ns.Bestiary() return { model = {} } end\n"
               + body + "\nprint(ns.BasisText(1.0), ns.MoneyText('rec', 500), tostring(ns.DropVerified(500)))")
        out = subprocess.run([lua, "-"], input=old, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.split(), ["assumption", "assumption", "false"])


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
        # greys down to 0.05% (the Raider's reference greys at 0.15%), nothing under it
        self.assertAlmostEqual(cl["loot"][1561][3936], 0.0015)
        self.assertGreaterEqual(min(p for lst in cl["loot"].values() for p in lst.values()), 0.0005)
        # every creature's type and family, and the type each name word says (Forever's own creatures)
        self.assertEqual(cl["info"][11578], (4, 0))                 # an elemental
        self.assertEqual(bestiary.infer_type("Riverglade Stalker Wolf", cl["words"]), "Beast")
        self.assertEqual(bestiary.infer_type("Sandfury Troll Hexer", cl["words"]), "Humanoid")
        # a tie ("tainted": Humanoid 2, Critter 2; "shrubbery": no cMaNGOS name): the more common type
        self.assertEqual(bestiary.infer_type("Tainted Shrubbery", cl["words"]), "Humanoid")
        self.assertGreater(len(cl["info"]), 10000)
        with open(path, "rb") as f:
            self.assertIn("cMaNGOS", json.loads(gzip.decompress(f.read()))["source"])

    def test_the_build_tool(self):
        """tools/build_classic_creatures.py on a tiny dump: greys kept down to 0.05%, anything else
        from 0.5%; every creature's type and family; its name words' votes."""
        _sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "tools"))
        import build_classic_creatures as bcc
        ct = ["Entry", "Name", "MinLevel", "MaxLevel", "MinLevelHealth", "MaxLevelHealth", "MinLevelMana", "MaxLevelMana",
              "MaxLootGold", "LootId", "CreatureType", "Family"]
        loot = ["entry", "item", "ChanceOrQuestChance", "groupid", "mincountOrRef", "maxcount"]
        tables = {
            "creature_template": (ct, [["1", "'Dire Wolf'", "10", "11", "100", "120", "0", "0", "20", "1", "1", "1"],
                                       ["2", "'Kobold Miner'", "5", "5", "80", "80", "0", "0", "0", "2", "7", "0"],
                                       ["3", "'Spirit Totem'", "5", "5", "80", "80", "0", "0", "0", "0", "11", "0"]]),
            "creature_loot_template": (loot, [["1", "100", "40", "0", "1", "1"],        # 40%: kept
                                              ["1", "101", "0.3", "0", "1", "1"],       # 0.3%, a grey: kept
                                              ["1", "102", "0.3", "0", "1", "1"],       # 0.3%, not a grey: left out
                                              ["1", "103", "0.04", "0", "1", "1"],      # a grey under 0.05%: left out
                                              ["2", "100", "-50", "0", "1", "1"]]),      # a quest item: left out
            "reference_loot_template": (loot, []),
            "item_template": (["entry", "Quality"], [["100", "1"], ["101", "0"], ["102", "2"], ["103", "0"]]),
        }
        out = bcc.build(tables)
        self.assertEqual(out["loot"], {"1": {"100": 4000, "101": 30}})
        self.assertEqual(out["nocoin"], [2, 3])
        self.assertEqual(out["info"], {"1": [1, 1], "2": [7, 0], "3": [11, 0]})
        self.assertEqual(out["words"], {"wolf": {"1": 2}, "kobold": {"7": 1}, "miner": {"7": 2}})  # (totems: no vote)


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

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
    """Verified (VERIFIED_KILLS+ recorded kills): the kills' own rate, n / k. An assumption (fewer):
    rate = (BLEND_KILLS x calibration x classic + seen) / (BLEND_KILLS + kills)."""

    def setUp(self):
        self.db = p2.geo_db()

    def test_estimate_then_correct(self):
        # Linen Cloth: classic says 60% on the Thug, 50% on the Guard; forever-db saw 12 in the Thug's
        # 20 kills, 5 in the Guard's 10 and 10 in Hogger's 10: they set its calibration
        with Classic(loot={THUG: {2589: 0.6}, 2002: {2589: 0.5}, 2003: {2589: 0.9}}):
            data = bestiary.load(self.db)
        cal = data["calibration"][2589]
        # seen 12 + 5 + 10 drops where the classic rates expect 0.6*20 + 0.5*10 + 0.9*10, from 0.6 with weight 10
        self.assertAlmostEqual(cal, (27 + bestiary.CAL_START * bestiary.CAL_WEIGHT) / (26 + bestiary.CAL_WEIGHT))
        # the Thug's 20 kills verify it: 12 of 20, as it is, not blended with the classic rate
        self.assertEqual(bestiary.VERIFIED_KILLS, 20)
        linen = next(d for d in data["drops"][THUG] if d[0] == 2589)
        self.assertEqual(linen[1:5], (12 / 20, "rec", 12, 20))
        # the Guard's 10 don't: the classic rate, scaled, pulled toward its 5 in 10
        guard = next(d for d in data["drops"][2002] if d[0] == 2589)
        self.assertEqual(guard[2:5], ("blend", 5, 10))
        self.assertAlmostEqual(guard[1], (bestiary.BLEND_KILLS * cal * 0.5 + 5) / (bestiary.BLEND_KILLS + 10))
        # no recorded kills: the assumption alone, listed (not hidden) and labelled so
        with Classic(loot={9999: {2589: 0.6}, THUG: {2589: 0.6}}):
            self.db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank) VALUES (9999, 'Nobody Recorded', 10, 10, 0)")
            data = bestiary.load(self.db)
        est = data["drops"][9999][0]
        self.assertEqual((est[0], est[2], est[3], est[4]), (2589, "est", 0, 0))
        self.assertAlmostEqual(est[1], data["calibration"][2589] * 0.6)
        self.assertEqual([bestiary.basis_text(k) for k in (0, 19, 20, 1234)],
                         ["assumption", "assumption", "Forever: 20 kills", "Forever: 1,234 kills"])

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
            self.assertEqual(air[11576][1:3], (8 / 60, "rec"))  # the Ripper's 60 kills verify it: 8 of 60
            # the hover says the basis: the Shredder's an assumption, with the classic table's number it was
            # scaled from and what it was scaled to; the Ripper's what its kills dropped
            v = bestiary.Valuer(p2.FakeMarket({str(AIR): 6000}), {AIR: {"name": "Elemental Air", "sell_price": 100}},
                                0.05, None)
            drop = v.loot(data["drops"][11578], 33)[0][0]
            self.assertEqual(drop["basis"], "Assumption: no WoW: Forever data so far (classic 1.12 rate 84.8%, scaled to "
                             + bestiary.classic_text(int(round(round(cal * 0.8482, 4) * 10000))) + ")")
            self.assertIn("scaled to 12.", drop["basis"])
            rip = v.loot(data["drops"][11576], 33)[0][0]
            self.assertEqual(rip["basis"], "WoW: Forever: 8 of 60 kills")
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
        """6 Dec, the user: "if it is not a drop rate that is correct and verified in wow forever, it
        needs to be labelled as an assumption and that data for it doesnt exist yet"."""
        self.assertEqual(bestiary.drop_basis("rec", 12, 20, 5), "WoW: Forever: 12 of 20 kills (5 yours)")
        self.assertEqual(bestiary.drop_basis("rec", 1200, 1234), "WoW: Forever: 1,200 of 1,234 kills")
        self.assertEqual(bestiary.drop_basis("est", 0, 0, 0, 8482, 1260),
                         "Assumption: no WoW: Forever data so far (classic 1.12 rate 84.8%, scaled to 12.6%)")
        self.assertEqual(bestiary.drop_basis("blend", 1, 8, 3, 75, 64),
                         "Assumption: only 8 WoW: Forever kills so far (3 yours), not enough to verify "
                         "(classic 1.12 rate 0.75%, scaled to 0.64%)")
        self.assertEqual(bestiary.drop_basis("rec", 2, 8), "Assumption: only 8 WoW: Forever kills so far, not enough to "
                                                           "verify (2 of them dropped it)")
        self.assertEqual(bestiary.basis_tip(1234, 10), "Drop rates: verified in 1,234 WoW: Forever kills (10 yours).")
        self.assertTrue(bestiary.basis_tip(0).startswith("Assumption: no WoW: Forever data so far."))
        self.assertTrue(bestiary.basis_tip(8).startswith("Assumption: only 8 WoW: Forever kills so far, not enough to verify."))

    def test_verified_creatures_rank_first(self):
        """Wherever creatures are ranked by gold, the verified come first, then the assumptions,
        each group by gold (the user's rule, 6 Dec): the Gold list, Enemies by gold an hour or a
        kill, the item view's droppers."""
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


class MoneyBasis(unittest.TestCase):
    def test_verified_or_an_assumption(self):
        v = bestiary.Valuer(p2.FakeMarket({}), {}, 0.05, None, nocoin={7})
        c = {"id": 1, "gold": 40, "gold_n": 20, "kills": 20, "fdb_kills": 20}
        cases = [
            (c, ("rec", 20), "", "Money: verified in 20 WoW: Forever kills."),
            (dict(c, gold_n=5), ("rec", 5), "assumption",
             "Assumption: only 5 WoW: Forever kills so far, not enough to verify. Money: the average of those kills."),
            (dict(c, gold=None, gold_n=None), ("none", 20), "", "Money: none in 20 WoW: Forever kills."),
            (dict(c, id=7, gold=None, gold_n=None, kills=0, fdb_kills=0), ("none", 0), "assumption",
             "Assumption: no WoW: Forever data so far. Money: none (its classic 1.12 loot has no coin)."),
            (dict(c, gold=None, gold_n=None, kills=19, fdb_kills=19), ("guess", 0), "assumption",
             "Assumption: no WoW: Forever data so far. Money: a guess for its level."),
            (dict(c, mine_money=(150, 25)), ("mine", 25), "", "Money: verified in 25 WoW: Forever kills (yours)."),
            (dict(c, mine_money=(150, 12)), ("mine", 12), "assumption",
             "Assumption: only 12 WoW: Forever kills so far (12 yours), not enough to verify. Money: what you looted."),
        ]
        for cr, basis, text, tip in cases:
            self.assertEqual(v.money_basis(cr), basis, cr)
            self.assertEqual((bestiary.money_text(*basis), bestiary.money_tip(*basis)), (text, tip), cr)
        # a guess for its level is never verified, however many kills
        self.assertEqual(bestiary.money_text("guess", 500), "assumption")


class SameWords(unittest.TestCase):
    """Word for word the same in the app and the game (6 Dec): the addon's twins in Mobs.lua say what
    bestiary's wording functions say, for every case (the pipeline test checks them on the data too)."""
    KILLS = [0, 1, 8, 19, 20, 21, 1234, 15000]
    DROPS = [("rec", 12, 20, 5, None, 600), ("rec", 1200, 1234, 0, None, 9724), ("est", 0, 0, 0, 8482, 1260),
             ("blend", 1, 8, 3, 75, 64), ("blend", 0, 19, 0, 120, 99), ("rec", 2, 8, 0, None, 20), ("rec", 0, 0, 2, None, 0)]

    def test_lua_says_the_same(self):
        import shutil
        import subprocess
        from pathlib import Path
        from test_timefmt import lua_function
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        root = Path(__file__).resolve().parent.parent / "addon" / "WoWGoldFinder"
        mobs = (root / "Mobs.lua").read_text()
        a = mobs.index("local MONEY_WHAT")
        body = "\n".join([lua_function((root / "UI.lua").read_text(), "ns.Thousands")]
                         + [lua_function(mobs, n) for n in ("ns.Verified", "ns.BasisText", "assumed", "ns.BasisTip",
                                                            "ns.ClassicText", "ns.DropBasis")]
                         + [mobs[a:mobs.index("\nend\n", a) + 5]]
                         + [lua_function(mobs, n) for n in ("ns.MoneyTip", "ns.MoneyNote")])
        calls, want = [], []
        for k in self.KILLS:
            for y in (0, 3):
                calls += [f"print(ns.BasisText({k}))", f"print(ns.BasisTip({k}, {y}))"]
                want += [bestiary.basis_text(k), bestiary.basis_tip(k, y)]
            for how in bestiary.MONEY_HOW:
                calls += [f"print(ns.MoneyText('{how}', {k}))", f"print(ns.MoneyTip('{how}', {k}))", f"print('[' .. ns.MoneyNote('{how}', {k}) .. ']')"]
                text = bestiary.money_text(how, k)
                want += [text, bestiary.money_tip(how, k), f"[{f' ({text})' if text else ''}]"]
        for src, seen, of, yours, classic, per10k in self.DROPS:
            calls.append(f"print(ns.DropBasis({{ src = '{src}', seen = {seen}, of = {of}, yours = {yours}, "
                         f"classic = {classic or 'nil'}, per10k = {per10k} }}))")
            want.append(bestiary.drop_basis(src, seen, of, yours, classic, per10k))
        prog = (f"local ns = {{ VerifyKills = function() return {bestiary.VERIFIED_KILLS} end }}\n"
                + body.replace("local function assumed(", "function assumed(") + "\n" + "\n".join(calls))
        out = subprocess.run([lua, "-"], input=prog, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.splitlines(), want)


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

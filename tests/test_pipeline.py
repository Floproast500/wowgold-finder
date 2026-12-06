"""End-to-end test: fake Blizzard API -> refresh jobs -> analyses -> HTTP API.

Run:  python3 -m unittest discover -s tests -v
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HOURS = 72
TMP = tempfile.mkdtemp(prefix="wowgold-test-")
os.environ["WOWGOLD_DATA_DIR"] = TMP
os.environ["WOWGOLD_REFRESH_MINUTES"] = "0"
os.environ.pop("BLIZZARD_CLIENT_ID", None)
os.environ.pop("BLIZZARD_CLIENT_SECRET", None)

import fake_blizzard  # noqa: E402

START = int(time.time()) // 3600 * 3600 - HOURS * 3600
FAKE, SIM = fake_blizzard.start(START, HOURS)
BASE = f"http://127.0.0.1:{FAKE.server_address[1]}"
os.environ["WOWGOLD_API_BASE"] = BASE
os.environ["WOWGOLD_OAUTH_URL"] = BASE + "/token"
os.environ["WOWGOLD_WAGO_BASE"] = BASE

import collections  # noqa: E402

from wowgold import analysis, auctions, config, farming, luaparse, tracker, trends  # noqa: E402
from wowgold.app import App  # noqa: E402

# Other test modules may have imported wowgold.config first (with the real Blizzard URLs and
# the default data folder), so point it at the fake API and a temp folder explicitly.
from pathlib import Path  # noqa: E402
config.API_BASE, config.OAUTH_URL, config.WAGO_BASE = BASE, BASE + "/token", BASE
config.DATA_DIR = Path(TMP)
config.DB_PATH, config.CONFIG_PATH = config.DATA_DIR / "wowgold.db", config.DATA_DIR / "config.json"
config.REFRESH_MINUTES = 0


def wait_job(app, timeout=60):
    t = time.time()
    while app.job.snapshot()["running"]:
        if time.time() - t > timeout:
            raise TimeoutError("job did not finish")
        time.sleep(0.05)
    err = app.job.snapshot()["error"]
    if err:
        raise AssertionError(err)


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config.save_credentials("id", "secret")
        cls.app = App()
        cls.app.save_profile("local", {"region": "us", "ruleset": 2, "faction": "alliance", "gold": 50, "min_profit_gold": 0.1,
                                       "professions": [{"id": 186, "skill": 120}, {"id": 171, "skill": 150}],
                                       "alerts": [
                                           {"id": "t1", "key": "2592", "house": "home", "kind": "below", "value": 95, "name": "Wool Cloth"},
                                           {"id": "t2", "key": "4306", "house": "home", "kind": "above", "value": 550, "name": "Silk Cloth"},
                                           {"id": "t3", "key": "2592", "house": "home", "kind": "buy_signal", "value": 0, "name": "Wool Cloth"},
                                       ]})
        t = time.time()
        for h in range(HOURS):
            SIM.step()
            assert cls.app.start("refresh", cls.app.refresh)
            wait_job(cls.app)
            if h == 0:  # ground truth from here on (the first snapshot has nothing to diff)
                cls.truth0 = (SIM.bought.copy(), SIM.paid.copy())
        cls.elapsed = time.time() - t
        cls.p = cls.app.profile("local")

    @classmethod
    def tearDownClass(cls):
        FAKE.shutdown()
        shutil.rmtree(TMP, ignore_errors=True)

    def test_snapshots_and_history(self):
        db = self.app.db
        n = db.scalar("SELECT COUNT(DISTINCT ts) FROM snapshots WHERE house_id=111")
        self.assertEqual(n, HOURS)
        self.assertGreater(db.scalar("SELECT COUNT(*) FROM price_history"), 1000)
        self.assertGreater(db.scalar("SELECT SUM(units) FROM sales"), 0)
        self.assertGreater(db.scalar("SELECT COUNT(*) FROM price_daily"), 10)
        # second refresh with no new data must be a cheap no-op (304)
        before = db.scalar("SELECT COUNT(*) FROM snapshots")
        self.app.start("refresh", self.app.refresh)
        wait_job(self.app)
        self.assertEqual(before, db.scalar("SELECT COUNT(*) FROM snapshots"))

    def test_items_vendors_wont_buy(self):
        """The client's "no vendor value" flag wins over the sell price the API lists."""
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM no_vendor WHERE item_id=5530"), 1)
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM no_vendor WHERE item_id=2589"), 0)  # sign bit only
        self.assertTrue(self.app.db.kv_get("no_vendor_checked"))

    def test_items_and_fallback(self):
        items = self.app.items()
        self.assertEqual(items[2840]["name"], "Copper Bar")
        self.assertEqual(items[720]["source"], "classic")  # 404 in Forever namespace
        self.assertEqual(items[3371]["purchase_price"], 4)

    def test_flips(self):
        rows = self.app.run_flips(self.p, "home")
        gloves = [r for r in rows if r["item_id"] == 720]
        self.assertTrue(gloves, [r["name"] for r in rows][:10])
        self.assertEqual(gloves[0]["buy_up_to"], 20000)
        self.assertGreater(gloves[0]["profit"], 30000)

    def test_vendor_flips(self):
        p0 = dict(config.for_tab(self.p, "deals"), min_profit_gold=0, min_roi=0)
        rows = self.app.run_vendor(p0, "home")
        linen = [r for r in rows if r["item_id"] == 2589]
        self.assertTrue(linen)
        self.assertEqual(linen[0]["units"], 60)
        self.assertEqual(linen[0]["profit"], 60 * (13 - 5))
        # D1: the expected profit (discounted by the chance the cheap listings are gone) is the
        # one the Deals minimums judge, as in game: 4s 80c is under the 10s minimum
        self.assertLessEqual(linen[0]["expected"], linen[0]["profit"])
        self.assertFalse([r for r in self.app.run_vendor(config.for_tab(self.p, "deals"), "home") if r["item_id"] == 2589])

    def test_arbitrage(self):
        rows = self.app.run_arbitrage(self.p)
        copper = [r for r in rows if r["item_id"] == 2840 and r["direction"] == "blackwater_to_home"]
        self.assertTrue(copper, [(r["name"], r["direction"]) for r in rows])

    def test_overpriced_listings_that_never_sell_are_ignored(self):
        rows = self.app.run_arbitrage(self.p)
        bad = [(r["name"], r["sell_price"]) for r in rows if r["item_id"] in (159, 3818)]
        self.assertFalse(bad, bad)
        bw = self.app.market(self.p, "blackwater")
        self.assertEqual(bw.sale_price("3818")[1], "no-sales")
        self.assertEqual(bw.sold_per_day.get("3818"), 0.0)

    def test_sold_price_is_what_buyers_paid(self):
        home = self.app.market(self.p, "home")
        self.assertTrue(35 <= home.sold_price["2840"] <= 60, home.sold_price["2840"])  # Copper Bar ~45c
        rows = self.app.run_arbitrage(self.p)
        copper = [r for r in rows if r["item_id"] == 2840 and r["direction"] == "blackwater_to_home"][0]
        self.assertTrue(copper["verified"])
        self.assertEqual(copper["price_source"], "sales")

    def truth(self, house, iid):
        units = SIM.bought[(house, iid)] - self.truth0[0][(house, iid)]
        paid = SIM.paid[(house, iid)] - self.truth0[1][(house, iid)]
        return units, (paid / units if units else None)

    def test_inferred_sales_match_what_buyers_really_bought(self):
        home = self.app.market(self.p, "home")
        for iid in (2840, 2447, 765, 2592, 118):
            units, avg = self.truth(111, iid)
            got = home.sold[str(iid)]
            self.assertTrue(0.5 * units <= got["units"] <= 1.1 * units, (iid, units, got))
            self.assertAlmostEqual(home.sold_price[str(iid)], avg, delta=avg * 0.05)
        # the undercut bot cancels and re-posts Briarthorn every hour: never counted as demand
        units, _ = self.truth(111, 2450)
        self.assertLessEqual(home.sold["2450"]["units"], 1.1 * units)

    def test_cancel_and_repost_scams_never_become_proven(self):
        bw = self.app.market(self.p, "blackwater")
        self.assertEqual(bw.evidence("3818"), "no-sales")       # overpriced stack, re-listed every 2h
        self.assertNotEqual(bw.evidence("2075:b9999"), "sold")  # lone overpriced mace, re-listed
        rows = self.app.run_arbitrage(self.p)
        self.assertFalse([r for r in rows if r["key"] in ("3818", "2075:b9999")])
        home = self.app.market(self.p, "home")
        self.assertEqual(home.evidence("2075:b6.1702"), "sold")  # real gear sales still count
        # and the variant is named by its random suffix
        self.app.items()
        self.assertEqual(analysis.variant_name("2075:b6.1702", "Priest's Mace"), "Priest's Mace of the Owl")

    def test_crafting_uses_vendor_prices_seen_in_game(self):
        """1.12.3: a reagent's vendor price is what you saw a merchant charge in game (the hover says
        so); no records, or the record switch off in game: every number as before."""
        db = self.app.db
        p = config.for_tab(config.validate_profile({**self.p, "crafting_min_profit": 0, "crafting_min_roi": 0}), "crafting")
        kept, off = [tuple(r) for r in db.q("SELECT * FROM vendor_seen")], db.kv_get("records_off")
        self.addCleanup(lambda: (db.x("DELETE FROM vendor_seen"), db.many("INSERT INTO vendor_seen VALUES (?,?,?,?,?,?)", kept),
                                 db.kv_set("records_off", off)))
        db.x("DELETE FROM vendor_seen")
        before, _ = self.app.run_crafting(p)
        row, g = next((r, g) for r in before for g in r["reagents"] if g["source"] == "Vendor")
        self.assertNotIn("seen", g)
        it = self.app.items()[g["item_id"]]
        each = it["purchase_price"] / max(1, it.get("purchase_quantity") or 1)
        # you paid half that, a stack of two at a time (your reputation discount and then some)
        db.x("INSERT INTO vendor_seen VALUES (990001, ?, ?, ?, 0, 100)",
             (g["item_id"], it["purchase_price"], 2 * max(1, it.get("purchase_quantity") or 1)))
        after, _ = self.app.run_crafting(p)
        r2 = next(r for r in after if r["recipe_id"] == row["recipe_id"])
        g2 = next(x for x in r2["reagents"] if x["item_id"] == g["item_id"])
        self.assertEqual((g2["source"], g2["seen"], g2["unit_cost"]), ("Vendor", True, round(each / 2)))
        self.assertLess(r2["cost"], row["cost"])
        from wowgold import addon  # the in-game craft's hover: "(Vendor, seen in game)"
        tab = addon.crafting_tab(self.app, self.app.profile("local"))
        self.assertTrue(any(x[0] == g["item_id"] and x[3] == "Vendor, seen in game" for c in tab for x in c["reagents"]))
        db.kv_set("records_off", ["recordVendors"])  # switched off in game: its records aren't used
        self.assertEqual(self.app.run_crafting(p)[0], before)
        db.kv_set("records_off", [])
        db.x("UPDATE vendor_seen SET ts=0")  # the shipped pack's: someone else's discount
        self.assertEqual(self.app.run_crafting(p)[0], before)

    def test_crafting_explains_rows_below_minimums(self):
        strict = config.for_tab(config.validate_profile({**self.p, "crafting_min_profit": 1000}), "crafting")
        rows, meta = self.app.run_crafting(strict)
        self.assertEqual(rows, [])
        self.assertGreater(meta["skipped"].get("below your minimums", 0), 0)
        self.assertTrue(meta["best_below_minimum"]["recipe"])

    def test_own_materials_first_then_bought(self):
        """D7: your own materials first, as many as you have (half the ore a batch needs: yours, then
        the rest bought), the same in the app's row, its quest steps and the addon's row; the craft's
        buys (the Plan's "no two tasks buy the same") are what it buys (D10)."""
        from wowgold import addon
        mins = {**self.p, "crafting_min_profit": 0, "crafting_min_roi": 0}
        rows, _ = self.app.run_crafting(config.for_tab(config.validate_profile(mins), "crafting"))
        r, g = next((r, g) for r in rows for g in r["reagents"] if g["source"] == "AH" and r["crafts"] >= 2)
        own = g["qty"] * r["crafts"] // 2
        p1 = config.for_tab(config.validate_profile({**mins, "own_materials": {str(g["item_id"]): own}, "own_value": "free"}),
                            "crafting")
        r1 = next(x for x in self.app.run_crafting(p1)[0] if x["recipe_id"] == r["recipe_id"])
        g1 = next(x for x in r1["reagents"] if x["item_id"] == g["item_id"])
        need = g1["qty"] * r1["crafts"]
        self.assertEqual((g1["owned"], g1["own_used"]), (own, min(own, need)))
        steps = [s for s in r1["materials"] if s["item_id"] == g["item_id"]]
        self.assertEqual(steps[0], {"do": "have", "item_id": g["item_id"], "qty": min(own, need)})
        if need > own:
            self.assertEqual((steps[1]["do"], steps[1]["qty"]), ("buy", need - own))
        self.assertLess(r1["cost"], r["cost"])  # (yours count as free here)
        self.assertGreater(r1["total_profit"], r["total_profit"])
        # the addon's row (at these settings) is this one: how many are yours, and where the rest is from
        row = next(c for c in addon.crafting_tab(self.app, p1) if c["id"] == f"craft:{r['recipe_id']}")
        rg = next(x for x in row["reagents"] if x[0] == g["item_id"])
        self.assertEqual((rg[5], rg[6], row["per"], row["crafts"]), (own, min(own, need), r1["cost"], r1["crafts"]))
        self.assertEqual(rg[3], f"{min(own, need)} yours + AH" if need > own else "Own")
        self.assertEqual("home:" + str(g["item_id"]) in row["keys"], need > own)

    def test_party_crafts_count_what_anyone_knows(self):
        """F11: the Plan for your party counts a recipe if anyone in it knows it (your list alone
        left out what a member knows); a member read without a list goes by their skill."""
        alch = [r for r in self.app.run_crafting(config.for_tab(config.validate_profile(
            {**self.p, "crafting_min_profit": 0, "crafting_min_roi": 0}), "crafting"))[0] if r["profession"] == "Alchemy"]
        rid = alch[0]["recipe_id"]
        me = {**self.p, "character": {"name": "X", "surname": "Y", "professions": [171], "known_recipes": [999999]},
              "use_known_recipes": True}

        def crafts(party):
            p = config.validate_profile({**me, "party": party})
            return {t["id"] for t in self.app._tasks(p, True)[0] if t["kind"] == "craft"}
        self.assertNotIn(f"craft:{rid}", crafts([]))  # you don't know it
        saint = {"name": "Saint", "surname": "Z", "source": "api", "professions": [{"id": 171, "skill": 150}]}
        self.assertIn(f"craft:{rid}", crafts([dict(saint, known_recipes=[rid])]))  # Saint knows it
        self.assertNotIn(f"craft:{rid}", crafts([dict(saint, known_recipes=[])]))  # Saint doesn't either
        self.assertIn(f"craft:{rid}", crafts([dict(saint, known_recipes=None)]))   # no list: Saint's skill

    def test_coming_up_crafts_and_training(self):
        """Crafting -> Coming up (M17): the in-game Crafting tab's "Coming up" for the app, from the
        same lookahead (addon.lookahead): crafts in your next 50 points, none you can craft now,
        each with the points to go. Training (M6): the next rank, "train now" only with both the
        skill and the level, from the maximum the addon reports when it has."""
        from wowgold import addon
        p = config.for_tab(config.validate_profile({**self.p, "crafting_min_profit": 0.01, "professions": [{"id": 171, "skill": 30}]}), "crafting")
        soon, meta = self.app.run_crafting_soon(p)
        self.assertEqual(meta["lookahead"], addon.CRAFT_LOOKAHEAD)
        now = {r["recipe_id"] for r in self.app.run_crafting(p)[0]}
        ahead = {r["recipe_id"]: r for r in self.app.run_crafting(addon.lookahead(p))[0]}
        self.assertTrue(soon, list(ahead))
        self.assertEqual({r["recipe_id"] for r in soon},
                         {k for k, r in ahead.items() if (r["required_skill"] or 1) > 30 and not r.get("known")})
        for r in soon:
            self.assertNotIn(r["recipe_id"], now)
            self.assertEqual((r["have"], r["away"]), (30, r["required_skill"] - 30))
            self.assertTrue(0 < r["away"] <= addon.CRAFT_LOOKAHEAD)
        # training: Alchemy 30 (Apprentice, up to 75) -> Journeyman from skill 50 and level 10
        db = self.app.db
        xs = db.kv_get("xp_state")  # the addon's level (another test may have left one) beats the profile's
        db.kv_set("xp_state", None)
        try:
            tr = self.app.training(p)[171]
            self.assertEqual((tr["rank"], tr["cap"], tr["skill"], tr["level"], tr["due"], tr["can"]),
                             ("Journeyman", 150, 50, 10, False, False))
            p55 = config.validate_profile({**p, "professions": [{"id": 171, "skill": 55}],
                                           "character": {"name": "X", "surname": "Y", "level": 12}})
            self.assertTrue(self.app.training(p55)[171]["can"])  # skill 55, level 12: train now
            low = config.validate_profile({**p55, "character": {"name": "X", "surname": "Y", "level": 8}})
            self.assertEqual((self.app.training(low)[171]["due"], self.app.training(low)[171]["can"]), (True, False))
            # the addon said the maximum is already 150: Expert next, from 125
            db.kv_set("prof_caps", {"ts": 1, "caps": {"171": 150}})
            tr = self.app.training(p55)[171]
            self.assertEqual((tr["rank"], tr["skill"], tr["due"], tr["max_known"]), ("Expert", 125, False, True))
            # Artisan already: nothing to train
            db.kv_set("prof_caps", {"ts": 1, "caps": {"171": 300}})
            self.assertNotIn(171, self.app.training(p55))
        finally:
            db.kv_set("prof_caps", None)
            db.kv_set("xp_state", xs)

    def test_known_recipes_craft_now_and_unlearnable_ones_stay_out(self):
        """1.12.1: a recipe the character knows is craftable now whatever skill the data says it
        needs (a stale saved skill showed known recipes under Coming up), in the app's Crafting,
        its Coming up and the addon's rows alike. A recipe no one can learn on WoW: Forever ("Not
        on Forever") is left out of Crafting, Coming up and the Plan unless the character knows it."""
        from wowgold import addon
        base = {**self.p, "crafting_min_profit": 0.01, "professions": [{"id": 171, "skill": 30}]}
        p = config.for_tab(config.validate_profile(base), "crafting")
        soon, _ = self.app.run_crafting_soon(p)
        self.assertTrue(soon)
        rid = soon[0]["recipe_id"]  # needs more than 30
        for only_known in (True, False):
            char = {"name": "X", "surname": "Y", "professions": [171], "known_recipes": [rid]}
            pk = config.for_tab(config.validate_profile({**base, "character": char, "use_known_recipes": only_known}), "crafting")
            now = {r["recipe_id"]: r for r in self.app.run_crafting(pk)[0]}
            self.assertIn(rid, now, only_known)
            self.assertTrue(now[rid]["known"] and now[rid]["required_skill"] > 30)
            self.assertNotIn(rid, {r["recipe_id"] for r in self.app.run_crafting_soon(pk)[0]})
            # the addon gets it as known, with the skill the data says (Crafting.lua puts it under Craft now)
            rows = addon.crafting_tab(self.app, pk)
            row = next(c for c in rows if c["id"] == f"craft:{rid}")
            self.assertEqual((row["known"], row["have"]), (True, 30))
            self.assertGreater(row["skill"], row["have"])
            # the parity check: Crafting.lua's Craft now / Coming up on the rows the app sends, at the
            # app's skill, is the app's own rule (known, or skilled enough: now), and has its Coming up.
            # Known recipes only hides unknown recipes under Craft now only: Coming up lists what you'd
            # learn, in the app and the addon alike
            got = self._lua_craft_rows(rows, only_known)
            if got is not None:
                want = {}
                for c in rows:
                    show = "now" if (c.get("known") or c["skill"] <= c["have"]) else "soon"
                    if c["v"][addon.variant_key(20, "market")] and not (only_known and c.get("known") is False and show == "now"):
                        want[c["id"]] = show
                self.assertEqual(got, want)
                self.assertEqual(got[f"craft:{rid}"], "now")
                self.assertLessEqual({f"craft:{r['recipe_id']}" for r in self.app.run_crafting_soon(pk)[0]},
                                     {k for k, v in got.items() if v == "soon"})
        # Known recipes only and a character who knows none of them: Coming up still lists what you'd
        # learn (it was empty), the same with the switch on or off, in the app and the addon
        lists = {}
        for only_known in (True, False):
            char = {"name": "X", "surname": "Y", "professions": [171], "known_recipes": [999999]}
            pk = config.for_tab(config.validate_profile({**base, "character": char, "use_known_recipes": only_known}), "crafting")
            app_soon = {f"craft:{r['recipe_id']}" for r in self.app.run_crafting_soon(pk)[0]}
            self.assertEqual(app_soon, {f"craft:{r['recipe_id']}" for r in soon})
            got = self._lua_craft_rows(addon.crafting_tab(self.app, pk), only_known)
            if got is not None:
                lists[only_known] = {k for k, v in got.items() if v == "soon"}
                self.assertLessEqual(app_soon, lists[only_known])
        if lists:
            self.assertEqual(lists[True], lists[False])
        # "Not on Forever": out of every list unless known
        thresholds, rmeta = self.app.recipe_data()
        gone = dict(rmeta)
        gone[rid] = dict(gone.get(rid) or {}, learn={"how": "missing", "items": [], "skill": None})
        pp = config.validate_profile({**base, "professions": [{"id": 171, "skill": 300}], "gold": 5000})
        with mock.patch.object(self.app, "recipe_data", return_value=(thresholds, gone)):
            rows, meta = self.app.run_crafting(config.for_tab(pp, "crafting"))
            self.assertNotIn(rid, {r["recipe_id"] for r in rows})
            self.assertGreaterEqual(meta["skipped"].get("not on Forever", 0), 1)
            self.assertNotIn(rid, {r["recipe_id"] for r in self.app.run_crafting_soon(p)[0]})
            self.assertNotIn(f"craft:{rid}", {c["id"] for c in addon.crafting_tab(self.app, p)})
            self.assertNotIn(f"craft:{rid}", {t["id"] for t in self.app._tasks(pp, False)[0]})
            char = {"name": "X", "surname": "Y", "professions": [171], "known_recipes": [rid]}
            pk = config.validate_profile({**pp, "character": char, "use_known_recipes": False})
            self.assertIn(rid, {r["recipe_id"] for r in self.app.run_crafting(config.for_tab(pk, "crafting"))[0]})
        with_it, _ = self.app.run_crafting(config.for_tab(pp, "crafting"))
        self.assertIn(rid, {r["recipe_id"] for r in with_it})  # (learnable: there)

    def test_crafting_minimums_on_expected_at_every_setting(self):
        """D1 x D7: at every Max crafts choice and both Own materials, the in-game Crafting tab (Crafting.lua
        on the rows the app sends, Lua 5.1) shows the rows the app's Crafting tab shows at that setting
        and minimums, each with the app's expected profit to the copper; the crafts under the minimums
        are the app's count and its best one is the app's "best below your minimums" (both on expected)."""
        import shutil
        from wowgold import addon
        if not shutil.which("lua5.1"):
            self.skipTest("lua5.1 not installed")
        base = config.for_tab(config.validate_profile({**self.p, "use_known_recipes": False}), "crafting")
        sent = addon.crafting_tab(self.app, base)
        evs = sorted(v["ev"] for c in sent for v in c["vs"])
        self.assertGreater(len(evs), 10)
        compared = under_seen = 0
        for gold, roi in ((evs[len(evs) // 2] / analysis.COPPER_PER_GOLD, 0), (0, 0.25)):
            for mx in addon.MAX_CRAFTS_CHOICES:
                for own in addon.OWN_CHOICES:
                    pa = dict(base, max_crafts=mx, own_value=own, min_profit_gold=gold, min_roi=roi)
                    rows, meta = self.app.run_crafting(pa)
                    got, under, best = self._lua_craft_view(sent, mx, own, gold * analysis.COPPER_PER_GOLD, roi)
                    tag = (mx, own, gold, roi)
                    self.assertEqual(got, {f"craft:{r['recipe_id']}": r["expected"] for r in rows}, tag)
                    self.assertEqual(under, meta["skipped"].get("below your minimums", 0), tag)
                    self.assertEqual(best, (meta.get("best_below_minimum") or {}).get("recipe"), tag)
                    compared += len(rows)
                    under_seen += under
        self.assertGreater(compared, 20)
        self.assertGreater(under_seen, 5)

    def _lua_craft_view(self, rows, max_crafts, own, gold, roi):
        """What Crafting.lua's Craft now shows on the rows the app sends, at a Max crafts and Own
        materials, with minimums (gold in copper) and unproven shown: ({row id: expected profit}, the
        number under the minimums, the best of those)."""
        import subprocess
        from wowgold import luaparse
        src = Path(__file__).resolve().parent.parent / "addon" / "WoWGoldFinder" / "Crafting.lua"
        prog = ("CreateFrame = function() end\n"
                "local D = " + luaparse.dumps({"crafting": rows}) + "\n"
                f"local S = {{ use_known_recipes = false, max_crafts = {max_crafts}, own_value = {own!r} }}\n"
                "local ns = {}\n"
                "assert(loadfile(" + repr(str(src.with_name("Core.lua"))) + "))('WoWGoldFinder', ns)\n"
                "for k, f in pairs({ AddTab = function() end, On = function() end, Data = function() return D end,\n"
                "  AppSetting = function(k) return S[k] end,\n"
                f"  Minimums = function() return {{ gold = {gold!r}, roi = {roi!r} }} end,\n"
                "  ItemName = function() return '' end }) do ns[k] = f end\n"
                "assert(loadfile(" + repr(str(src)) + "))('WoWGoldFinder', ns)\n"
                "local rows, left = ns.CraftRows('now', {}, {}, true)\n"
                "for _, e in ipairs(rows) do print('ROW ' .. e.task.id .. ' ' .. ns.Expected(e.task)) end\n"
                "print('UNDER ' .. left.under .. ' ' .. (left.best and left.best.recipe or ''))\n")
        out = subprocess.run(["lua5.1", "-"], input=prog, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        got, under, best = {}, None, None
        for line in out.stdout.splitlines():
            if line.startswith("ROW "):
                k, v = line[4:].rsplit(" ", 1)
                got[k] = int(v)
            elif line.startswith("UNDER "):
                n, _, name = line[6:].partition(" ")
                under, best = int(n), name or None
        return got, under, best

    def test_crates_and_writs_leave_out_recipes_no_one_can_learn(self):
        """1.12.2: Deals' crates and Craftsman's Writs price crafted materials only through recipes
        the character could use: a "Not on Forever" recipe counts only if the character knows it
        (as in Crafting, Coming up and the Plan), in the app and in what the addon gets."""
        from wowgold import addon, staticdata
        smelt = next(r for r in staticdata.load_recipes(self.app.db, [186]) if r["name"] == "Smelt Copper")
        via = f"Craft ({smelt['name']})"
        ingots, bar = 248703, smelt["crafted_item"]  # Waylaid Crate: Apprentice Ingots wants Copper Bars
        base = config.validate_profile({**self.p, "professions": [{"id": 186, "skill": 150}], "own_materials": {}})

        def seen(p):
            """(the crate's source for the bars in the app, in the addon, the writs' source for one bar)"""
            p = config.for_tab(p, "deals")
            with mock.patch.object(analysis, "writs", wraps=analysis.writs) as writs:
                crate = next(r for r in self.app.run_forever(p)["crates"] if r["item_id"] == ingots)
                model = writs.call_args.args[3]
            game = next(c for c in addon.deals_tab(self.app, p, {})["crates"] if c["item"] == ingots)
            return ({o["item_id"]: o["source"] for o in crate["bundles"]}[bar],
                    {b[0]: b[3] for b in game["bundles"]}[bar], model.unit_cost(bar)[1])

        self.assertEqual(seen(base), (via, via, via))  # learnable: smelting is the cheapest way
        thresholds, rmeta = self.app.recipe_data()
        gone = dict(rmeta)
        gone[smelt["id"]] = dict(gone.get(smelt["id"]) or {}, learn={"how": "missing", "items": [], "skill": None})
        with mock.patch.object(self.app, "recipe_data", return_value=(thresholds, gone)):
            app_src, game_src, writ_src = seen(base)
            self.assertEqual((app_src, game_src, writ_src), ("AH", "AH", "AH"))
            for only_known in (False, True):  # known: it counts again
                char = {"name": "X", "surname": "Y", "professions": [186], "known_recipes": [smelt["id"]]}
                pk = config.validate_profile({**base, "character": char, "use_known_recipes": only_known})
                self.assertEqual(seen(pk), (via, via, via), only_known)

    def test_item_index_leaves_out_recipes_no_one_can_learn(self):
        """1.12.2: the item index's crafting source (the addon's tooltips and item view, the web's
        item drawer) leaves out a "Not on Forever" recipe unless the character knows it, as
        Crafting, crates and writs do."""
        from wowgold import addon, staticdata
        smelt = next(r for r in staticdata.load_recipes(self.app.db, [186]) if r["name"] == "Smelt Copper")
        bar = smelt["crafted_item"]  # Copper Bar: only Smelt Copper makes it
        p = config.validate_profile({**self.p, "own_materials": {}})

        def craft(p):
            """(the addon's index field, the item index line's crafting part, the web drawer's craft)"""
            idx = (addon.item_index(self.app, p, set(), {}, {}).get(bar) or "").split("|")
            return (addon.item_sources(self.app, p).get(bar) or [""] * 6)[1], (idx + [""] * 3)[2], self.app.item_sources(p, bar).get("craft")
        made = craft(p)
        self.assertTrue(made[0] and made[1] == made[0] and made[2], made)  # learnable: smelted
        thresholds, rmeta = self.app.recipe_data()
        gone = dict(rmeta)
        gone[smelt["id"]] = dict(gone.get(smelt["id"]) or {}, learn={"how": "missing", "items": [], "skill": None})
        # (what the app knows about learning recipes changed: a new cache key, as in the app)
        stamp = staticdata.learn_stamp(self.app.db) + ["Smelt Copper: not on Forever"]
        with mock.patch.object(self.app, "recipe_data", return_value=(thresholds, gone)), \
                mock.patch.object(staticdata, "learn_stamp", return_value=stamp):
            self.assertEqual(craft(p), ("", "", None))
            char = {"name": "X", "surname": "Y", "professions": [186], "known_recipes": [smelt["id"]]}
            self.assertEqual(craft(config.validate_profile({**p, "character": char})), made)  # known: it counts

    def _api_numbers(self, user):
        """What the app's API shows, for the harness to compare with the game: each Deals row's
        expected profit (over your Deals minimums), your Deals minimums, and the party Plan
        (Return on gold) for your gold under the Plan's minimums."""
        from wowgold import planner
        prof = self.app.profile(user)
        pd, pp = config.for_tab(prof, "deals"), config.for_tab(prof, "plan")
        deals, vb = {}, {}
        for h in ("home", "blackwater"):
            for kind, run in (("flips", self.app.run_flips), ("vendor", self.app.run_vendor)):
                for r in run(pd, h):
                    deals[planner.task_id(kind, r, h)] = r["expected"]
            for r in self.app.run_vendor_buy(pd, h):
                vb[f"{r['item_id']}:{h}"] = r["expected"]
        for r in self.app.run_arbitrage(pd):
            deals[planner.task_id("arbitrage", r)] = r["expected"]
        for r in self.app.run_forever(pd)["disenchant"]:
            deals[planner.task_id("disenchant", r)] = r["expected"]
        plan = self.app.run_plan(pp, "gold", party=True)
        tot = plan["totals"]
        return {"deals": deals, "vendor_buy": vb, "facts": self._fact_cases(prof),
                "deal_mins": {"gold": pd["min_profit_gold"] * analysis.COPPER_PER_GOLD, "roi": pd["min_roi"]},
                "plan": {"budget": plan["budget"], "gold": pp["min_profit_gold"] * analysis.COPPER_PER_GOLD,
                         "roi": pp["min_roi"], "ids": [t["id"] for t in plan["tasks"]],
                         "units": [t["units"] for t in plan["tasks"]], "ev": [t["expected"] for t in plan["tasks"]],
                         "expected": tot["expected"], "all_sells": tot["all_sells"], "play": tot["play_minutes"],
                         "cost": tot["cost"]}}

    # an item with no game text: its fact line in each of its forms (itemview.fact_line), for the
    # harness to word the same (ns.FactLine)
    FACT_CASES = (
        {}, {"quality": "POOR"}, {"quality": "POOR", "sell": 105},
        {"quality": "UNCOMMON", "cls": "Armor", "sub": "Leather", "slot": "CHEST", "ilvl": 25, "req": 20},
        {"quality": "RARE", "cls": "Armor", "sub": "Miscellaneous", "slot": "FINGER", "ilvl": 40, "req": 35},
        {"quality": "COMMON", "cls": "Armor", "sub": "Cloth", "slot": "CLOAK", "ilvl": 8, "req": 1},
        {"cls": "Armor", "sub": "Plate"}, {"cls": "Armor", "sub": "Miscellaneous"},
        {"quality": "EPIC", "cls": "Weapon", "sub": "Staves", "ilvl": 60, "req": 55, "sell": 99999},
        {"quality": "COMMON", "cls": "Weapon", "sub": "One-Handed Swords", "ilvl": 5}, {"cls": "Weapon"},
        {"cls": "Recipe", "sub": "Tailoring", "sell": 125}, {"cls": "Consumable", "sub": "Potion", "req": 5, "sell": 10},
        {"cls": "Trade Goods", "sub": "Cloth", "uses": 23, "profs": ["Tailoring", "First Aid"]},
        {"cls": "Trade Goods", "sub": "Metal & Stone", "uses": 64,
         "profs": ["Blacksmithing", "Engineering", "Mining", "Jewelcrafting", "Alchemy"]},
        {"cls": "Trade Goods", "sub": "Trade Goods", "uses": 1, "profs": ["Cooking"]}, {"uses": 2, "profs": []},
        {"quality": "COMMON", "cls": "Miscellaneous", "sub": "Junk", "sell": 1234567},
        {"cls": "Trade Goods", "sub": "Other", "sell": 7},
    )

    def _fact_cases(self, p):
        """FACT_CASES and every item the app knows (its own facts), each with the app's words."""
        from wowgold import itemview
        out = []
        for f in list(self.FACT_CASES) + [itemview.item_facts(self.app, p, iid) for iid in sorted(self.app.items())]:
            lf = {k: v for k, v in f.items() if v is not None and k != "quality"}
            if f.get("quality") in itemview.QUALITY_IDS:
                lf["quality"] = itemview.QUALITY_IDS.index(f["quality"])
            lf["want"] = itemview.fact_line(f) or ""
            out.append(lf)
        return out

    def same_item_view(self, out, user):
        """One number everywhere (BUILD_PLAN §8): the item view's Used in and Drops in in game (the
        harness prints what the addon works out from Data.lua and Bestiary.lua) are the app's API's
        (itemview.used_in, drops_in): every row, in order, with its numbers, words and hover."""
        from wowgold import itemview
        p = self.app.profile(user)
        g = "{:g}".format
        seen = collections.Counter()
        self.details_text = {}
        for x in (y.split("\t")[1:] for y in out.splitlines() if y.startswith("ITEMVIEW\t")):
            if x[0] == "facts":  # (the harness checked them: as many as the app sent)
                self.assertEqual(int(x[1]), len(self._fact_cases(p)))
                seen["facts"] += 1
                continue
            iid = int(x[1])
            if x[0].startswith("details-"):
                self._same_details(p, x[0][8:], iid, x[2:], seen)
                continue
            if x[0] == "usedin":
                want = ["|".join(str(v) for v in (
                    r["recipe_id"], r["item_id"] or "", r["name"], g(r["qty"]), r["profession"], str(r["mine"]).lower(),
                    r["skill_text"], r["where"], (r["teach"] or {}).get("item_id") or "",
                    ",".join(f"{o['item_id']}x{g(o['qty'])}" for o in r["others"]), g(r["out_qty"]),
                    "" if r["expected"] is None else int(r["expected"]))) for r in itemview.used_in(self.app, p, iid)]
            else:
                want = ["|".join(str(v) for v in (
                    r["name"], r["kind"], "" if r["per10k"] is None else r["per10k"],
                    "nil" if r["verified"] is None else str(r["verified"]).lower(), r["npc"] or "", r["map"] or "",
                    "~".join(r["tip"]))) for r in itemview.drops_in(self.app, p, iid)]
            self.assertEqual(x[2:], want, (x[0], iid))
            seen[x[0]] += 1 if want else 0
            seen["chest"] += sum(1 for w in want if x[0] == "dropsin" and w.split("|")[1] == "chest")
        self.assertGreaterEqual(seen["chest"], 2, seen)  # (chests Data.lua sends once each, made into rows in game)
        self.assertEqual(seen["facts"], 1)
        self.assertGreaterEqual(seen["usedin"], 5, seen)
        self.assertGreaterEqual(seen["dropsin"], 3, seen)
        # a row's details that shows an item show the same, as drawn: every item, its lists in full
        self.assertEqual(seen["details-usedin"], seen["details-dropsin"])
        self.assertGreaterEqual(seen["details-usedin"], seen["usedin"], seen)
        self.assertGreaterEqual(seen["details-rows"], 10, seen)
        self.assertGreaterEqual(seen["details-game"], 2, seen)

    def _same_details(self, p, part, iid, got, seen):
        """A row's details (UI.lua) for an item, as the harness read them off the rows drawn: Used in
        and Drops in (name | number | tag | hover lines, after "+N more") are the app's API's
        (itemview.used_in, drops_in), worded as the web's item drawer words them; the game's text is
        kept in details_text for after the import (itemview.description)."""
        import math
        from wowgold import itemview
        g = "{:g}".format
        seen[f"details-{part}"] += 1
        if part == "desc":  # (the game's lines: the app has them once it reads what the addon kept)
            if got[0] == "game":
                self.details_text[iid] = got[1:]
                seen["details-game"] += 1
            return
        more, rows = int(got[0]), got[1:]
        if part == "usedin":
            api = itemview.used_in(self.app, p, iid)
            want = []
            for r in api:
                skill = f" {r['skill_text']}" if r["skill_text"] else ""
                tip = [r["name"], f"{r['profession']}{', skill' + skill if skill else ''}"
                       f"{'' if r['mine'] else ': not one of your professions'}", f"Learn it: {r['where']}"]
                if r["others"]:
                    tip.append("Also needs " + ", ".join(f"{g(o['qty'])} {o['name']}" for o in r["others"]))
                if r["out_qty"] != 1:
                    tip.append(f"Makes {g(r['out_qty'])} a craft")
                if r["expected"] is not None:
                    tip.append(f"Crafting's expected profit: {itemview.money_text(math.floor(r['expected'] + 0.5))}")
                want.append("|".join((f"{r['name']}  {r['profession']}{skill}  {r['where']}", f"x{g(r['qty'])}", "",
                                      "~".join(tip))))
        else:
            api = itemview.drops_in(self.app, p, iid)
            want = ["|".join((r["name"], r["chance_text"] or "", r["tag"] or "", "~".join(r["tip"]))) for r in api]
        self.assertEqual(rows, want, (part, iid))
        self.assertEqual(more, max(0, len(api) - itemview.USED_IN_SHOWN), (part, iid))
        seen["details-rows"] += len(rows)

    def _lua_craft_rows(self, rows, only_known):
        """{row id: "now" | "soon"}: Crafting.lua's ns.CraftRows (Lua 5.1) on the rows the app sends,
        at the skill the app has for you, minimums 0 and unproven shown (None without lua5.1)."""
        import shutil
        import subprocess
        from wowgold import luaparse
        lua = shutil.which("lua5.1")
        if not lua:
            return None
        src = Path(__file__).resolve().parent.parent / "addon" / "WoWGoldFinder" / "Crafting.lua"
        prog = ("CreateFrame = function() end\n"
                "local D = " + luaparse.dumps({"crafting": rows}) + "\n"
                "local S = { use_known_recipes = " + ("true" if only_known else "false") + ", max_crafts = 20, own_value = 'market' }\n"
                "local ns = {}\n"
                "assert(loadfile(" + repr(str(src.with_name("Core.lua"))) + "))('WoWGoldFinder', ns)  -- (its money and profit helpers)\n"
                "for k, f in pairs({ AddTab = function() end, On = function() end, Data = function() return D end,\n"
                "  AppSetting = function(k) return S[k] end, Minimums = function() return { gold = 0, roi = 0 } end,\n"
                "  ItemName = function() return '' end }) do ns[k] = f end\n"
                "assert(loadfile(" + repr(str(src)) + "))('WoWGoldFinder', ns)\n"
                "for _, show in ipairs({ 'now', 'soon' }) do\n"
                "  for _, e in ipairs(ns.CraftRows(show, {}, {}, true)) do print(e.task.id .. ' ' .. show) end\n"
                "end\n")
        out = subprocess.run([lua, "-"], input=prog, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = {}
        for line in out.stdout.splitlines():
            k, v = line.rsplit(" ", 1)
            self.assertNotIn(k, got)
            got[k] = v
        return got

    def test_cooldown_recipe_item_and_station(self):
        # one transmute per cooldown is only a few silver here, so lower the minimum profit
        rows, _ = self.app.run_crafting(config.for_tab(config.validate_profile({**self.p, "crafting_min_profit": 0.01}), "crafting"))
        tr = [r for r in rows if r["recipe"] == "Transmute: Tin to Silver"]
        self.assertTrue(tr, [r["recipe"] for r in rows])
        self.assertEqual(tr[0]["crafts"], 1)
        self.assertTrue(tr[0]["limited_by"].startswith("cooldown"), tr[0]["limited_by"])
        self.assertEqual(tr[0]["cooldown_group"], "Transmute - Alchemy")
        self.assertEqual(tr[0]["teach_item"]["item_id"], 9303)
        smelt = [r for r in rows if r["recipe"] == "Smelt Copper"]
        if smelt:
            self.assertEqual(smelt[0]["station"], "Forge")

    def test_alerts_fire_once_when_condition_becomes_true(self):
        events = self.app.db.q("SELECT alert_id, text FROM alert_events WHERE user='local'")
        fired = {}
        for aid, _text in events:
            fired[aid] = fired.get(aid, 0) + 1
        self.assertIn("t1", fired, events)   # Wool Cloth dipped below 95c
        self.assertIn("t2", fired, events)   # Silk Cloth spiked above 5s 50c
        self.assertIn("t3", fired, events)   # a buy pattern appeared on Wool Cloth
        self.assertLessEqual(fired["t1"], 2)  # fires on the change, not every hour
        st = self.app.status("local")
        self.assertTrue(st["alerts"] and not st["alerts"][0]["seen"])

    def test_pattern_track_record(self):
        logged = self.app.db.scalar("SELECT COUNT(*) FROM signal_log")
        scored = self.app.db.scalar("SELECT COUNT(*) FROM signal_log WHERE hit IS NOT NULL")
        self.assertGreater(logged, 0)
        self.assertGreater(scored, 0)  # patterns older than a day have been judged
        rec = self.app.run_trends(self.p, "home")["track_record"]
        self.assertTrue(any(v["n"] for v in rec.values()), rec)

    def test_deposits_are_charged(self):
        rows = self.app.run_arbitrage(self.p)
        self.assertTrue(all("deposit" in r and r["deposit"] >= 0 for r in rows))
        gloves = [r for r in rows if r["item_id"] == 720 and r["direction"] == "home_to_blackwater"]
        if gloves:  # vendor 40s x 300% at Blackwater for a 24h posting
            self.assertGreater(gloves[0]["deposit"], 0)

    def test_crafting(self):
        rows, meta = self.app.run_crafting(self.p)
        names = {r["recipe"]: r for r in rows}
        self.assertIn("Minor Healing Potion", names, meta)
        self.assertNotIn("Elixir of Very High Skill", names)  # yellow 280 > skill 150
        self.assertGreater(meta["skipped"].get("skill too low", 0), 0)
        bronze = names.get("Smelt Bronze")
        self.assertIsNotNone(bronze, list(names))
        mhp = names["Minor Healing Potion"]
        vial = [r for r in mhp["reagents"] if r["item_id"] == 3371][0]
        self.assertEqual(vial["source"], "Vendor")
        lesser = names.get("Lesser Healing Potion")
        if lesser:  # intermediate crafting: potion bought or crafted, whichever is cheaper
            src = [r for r in lesser["reagents"] if r["item_id"] == 118][0]["source"]
            self.assertIn(src, ("AH", "Craft (Minor Healing Potion)"))

    def test_trends_signals(self):
        data = self.app.run_trends(self.p, "home")
        by_item = {}
        for r in data["rows"]:
            by_item.setdefault(r["item_id"], set()).update(s["type"] for s in r["signals"])
        self.assertIn("dip", by_item[2592], by_item[2592])          # Wool Cloth
        self.assertIn("spike", by_item[4306], by_item[4306])        # Silk Cloth
        self.assertIn("uptrend", by_item[2842], by_item[2842])      # Silver Bar
        self.assertIsNotNone(data["profile"])
        hours = data["profile"]["hours"]
        self.assertEqual(len(hours), 24)
        dip = [s for r in data["rows"] if r["item_id"] == 2592 for s in r["signals"] if s["type"] == "dip"][0]
        # its resale target is the one sell price's projection (D2: auctions.Market.proven_cap): buyers
        # paid the dip price these last hours, so it promises no more (a profitable dip: test_trends)
        self.assertEqual(dip["target"], round(self.app.market(self.p, "home").proven_cap("2592")))
        self.assertGreaterEqual(dip["profit"], 0)

    def test_item_detail(self):
        d = self.app.item_detail(self.p, "2842", "home")
        self.assertGreater(len(d["points"]), 60)
        self.assertGreater(len(d["other_points"]), 60)
        self.assertTrue(d["daily"])
        self.assertTrue(d["order_book"])
        self.assertGreater(d["stats"]["trend_per_day"], 0.03)

    def test_item_detail_used_in_drops_in_description(self):
        """The item view's three sections (each with its switch): the recipes an item goes into (yours
        first, what each makes, the profession, the skill and where it's learned), where it drops, and
        its text (else a line of plain facts)."""
        import fdb_fixture
        from wowgold import foreverdb, itemview, staticdata
        if not self.app.db.scalar("SELECT COUNT(*) FROM gather_spawns"):  # (as test_addon_round_trip does)
            foreverdb.store(self.app.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
            self.app.db.kv_set("foreverdb_meta", {"fetched_at": int(time.time()), "test": True})
        d = self.app.item_detail(self.p, "2840", "home")
        used = d["used_in"]
        self.assertTrue(used and d["used_in_shown"] == itemview.USED_IN_SHOWN)
        bronze = next(r for r in used if r["item_id"] == 2841)
        self.assertEqual((bronze["name"], bronze["qty"], bronze["profession"]), ("Bronze Bar", 1, "Mining"))
        self.assertTrue(bronze["mine"] and bronze["skill_text"].lstrip("~").isdigit() and bronze["where"])
        self.assertEqual([r["recipe_id"] for r in used], [r["recipe_id"] for r in sorted(used, key=itemview.used_in_order)])
        self.assertIn(3576, [o["item_id"] for o in bronze["others"]])
        self.assertIsInstance(d["description"]["lines"], list)
        self.assertIn(d["description"]["kind"], ("game", "forever", "classic", "client", "facts"))
        ore = self.app.item_detail(self.p, "2770", "home")["drops_in"]
        self.assertTrue(any(r["kind"] == "mining" and r["tag"] == "assumption" for r in ore), ore)
        self.assertEqual(ore, sorted(ore, key=itemview.drops_order))
        for r in ore:
            self.assertEqual(set(r), {"name", "zone", "kind", "chance", "per10k", "verified", "tag", "npc", "n", "weight",
                                      "map", "tip", "chance_text"})
        # chests: a row a zone, its map the first likeliest chest's; Data.lua sends each chest once
        chest = [r for r in itemview.drops_in(self.app, self.p, 900010) if r["kind"] == "chest"]
        self.assertEqual([(r["name"], r["per10k"], r["weight"], r["map"], r["tag"]) for r in chest],
                         [("Elwynn Forest (chest)", 300, 5, 1429, "assumption"), ("Westfall (chest)", 300, 3, 1436, "assumption")])
        # a chest once a zone, every spot counted: two objects of one name and rate (Elwynn), Westfall's
        # map and a small map of the same name (Westfall)
        self.assertEqual(chest[0]["tip"][1:], [itemview.chest_line("Battered Chest", 300, 2),
                                               itemview.chest_line("Solid Chest", 300, 3)])
        self.assertEqual(chest[1]["tip"][1:], [itemview.chest_line("Battered Chest", 300, 3)])
        # ...and a pool: two of one name and catch in Westfall, one line (then open water's)
        fish = next(r for r in itemview.drops_in(self.app, self.p, 6358) if r["name"] == "Westfall (fishing)")
        self.assertEqual((fish["weight"], fish["tip"][1]), (8, itemview.source_line("Oily Blackmouth School", 8500, "a catch", n=8)))
        self.assertEqual([t for t in fish["tip"] if t.startswith("Oily")], [fish["tip"][1]])
        lua = itemview.drops_in_lua(self.app, self.p)
        self.assertEqual(lua["chestOf"][900010], "2843.300;2844.300;2845.300")
        self.assertFalse(any("|chest|" in s for rs in lua["rows"].values() for s in rs))
        # a world drop: Drops in's one row is what the learn note says (staticdata.world_drop_text)
        world = itemview.drops_in(self.app, self.p, 900003)
        self.assertEqual((world[0]["kind"], world[0]["name"]), ("world", staticdata.world_drop_text(8)))
        where = staticdata.item_sources(self.app.db, {900003}, self.p["faction"], self.app.droppers(self.p["faction"]))
        self.assertEqual(where, {900003: world[0]["name"]})
        self.assertEqual(self.app.item_sources(self.p, 900003)["drops"], [])  # (Sources: its World drop row only)
        # a rare recipe drop only the 1.12 tables list: Sources, Drops in and the learn note say the same
        from wowgold import bestiary
        src = self.app.item_sources(self.p, 900010)["drops"]
        self.assertEqual([(y["npc"], y["chance"], y["verified"], y["tag"], y["basis"]) for y in src],
                         [(2000, 0.003, False, "assumption", bestiary.rare_recipe_basis(30))])
        thug = next(r for r in itemview.drops_in(self.app, self.p, 900010) if r["kind"] == "zone")
        self.assertEqual((thug["npc"], thug["per10k"], thug["tag"]), (2000, 30, "assumption"))
        self.assertIn("Defias Thug: 0.30%, assumption", thug["tip"])
        where = staticdata.item_sources(self.app.db, {900010}, self.p["faction"], self.app.droppers(self.p["faction"]))
        self.assertEqual(where, {900010: "Drops from Defias Thug (0.30%, assumption)"})
        p = dict(self.p, item_used_in=False, item_drops_in=False, item_descriptions=False)
        off = self.app.item_detail(p, "2770", "home")
        self.assertEqual((off["used_in"], off["drops_in"], off["description"]), (None, None, None))
        # what an item view reads stays in the shared cache: the next item works nothing out again
        # (else the tables push each other out and every click takes seconds: itemview.CACHE_KEEP)
        worked, cached = [], self.app.cached

        def spy(key, compute, keep=12):
            return cached(key, lambda: worked.append(key[0]) or compute(), keep)
        self.app.cached = spy
        try:
            self.app.item_detail(self.p, "2589", "home")
            worked.clear()
            self.app.item_detail(self.p, "2840", "home")
        finally:
            del self.app.cached
        self.assertEqual(worked, [])

    def test_item_sources_fresh_when_the_bestiary_changes(self):
        """Where items come from (the item index, Sources) reads the bestiary's creatures and rates: a
        change to them (the moves, facts, health or loot the addon recorded) works it out again."""
        from wowgold import addon
        first = addon.item_sources(self.app, self.p)
        self.assertIs(addon.item_sources(self.app, self.p), first)
        self.app.db.x("INSERT INTO mob_spells (npc_id, spell, n, ts) VALUES (2000, 'Test Strike', 1, ?)", (int(time.time()),))
        try:
            again = addon.item_sources(self.app, self.p)
            self.assertIsNot(again, first)
            self.assertEqual(again, first)  # (nothing here hangs on a move)
        finally:
            self.app.db.x("DELETE FROM mob_spells WHERE spell = 'Test Strike'")

    def test_chart_data(self):
        """GET /api/chart (G2): the candles of a timeframe built like the addon's (charts.build),
        every house, scrolling back 14 days of hours or 400 days of days; Auto when the pick is
        unknown or has nothing in its window; an item never listed says since when."""
        from wowgold import charts
        c = self.app.chart_data(self.p, "2842", "home", "1h")
        self.assertEqual((c["tf"], c["auto"], c["base"], c["k"]), ("1h", False, "h", 1))
        self.assertEqual([t["key"] for t in c["timeframes"]], [t[0] for t in charts.TIMEFRAMES])
        self.assertEqual(c["first"], c["end"] - charts.WEB_HOURS + 1)
        home = c["houses"]["home"]["bars"]
        self.assertEqual(len(home), 72)  # the fixture: 72 hours of snapshots, all in the 14 days
        self.assertTrue(all(c["first"] <= b[0] <= c["end"] and len(b) == 9 for b in home))
        self.assertTrue(all(b[2] >= max(b[1], b[4]) and b[3] <= min(b[1], b[4]) for b in home))
        self.assertTrue(c["houses"]["blackwater"]["bars"])
        self.assertEqual(c["houses"]["home"]["last"][1], home[-1][4])
        auto = self.app.chart_data(self.p, "2842", "home", "nope")
        self.assertTrue(auto["auto"])
        self.assertEqual(auto["tf"], auto["picked"])
        d = self.app.chart_data(self.p, "2842", "blackwater", "1w")
        self.assertEqual((d["house"], d["base"], d["k"], d["first"]), ("blackwater", "d", 7, d["end"] - charts.WEB_DAYS // 7 + 1))
        never = self.app.chart_data(self.p, "424242", "home", "auto")
        self.assertIsNone(never["tf"])
        self.assertFalse(any(t["has"] for t in never["timeframes"]))
        self.assertEqual({h: x["bars"] for h, x in never["houses"].items()}, {"home": [], "other": [], "blackwater": []})
        self.assertIsNotNone(never["since"])

    def test_farming_and_xp_tell_no_data_from_nothing_at_this_level(self):
        """Gold and XP lists with no rows say why: no creature data at all (has_data false), or
        nothing around the level asked for (has_data true): level 80 has no creatures here."""
        import fdb_fixture
        from wowgold import foreverdb
        if not self.app.db.scalar("SELECT COUNT(*) FROM gather_spawns"):
            foreverdb.store(self.app.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
            self.app.db.kv_set("foreverdb_meta", {"fetched_at": int(time.time()), "test": True})
        for run in (self.app.run_farming, self.app.run_xp):
            near = run(self.p, level=10)
            self.assertTrue(near["has_data"], run.__name__)
            self.assertTrue(near["rows"], run.__name__)
            far = run(self.p, level=80)
            self.assertTrue(far["has_data"], run.__name__)
            self.assertEqual(far["rows"], [], run.__name__)

    def test_character_import(self):
        self.app.save_profile("other", {"region": "eu"})  # wrong region: import must find it in US
        p = self.app.import_character("other", "Brumboldt", "Doomlet")
        self.assertEqual(p["region"], "us")
        self.assertEqual({x["id"] for x in p["professions"]}, {186, 171})
        self.assertIn(1600, p["character"]["known_recipes"])
        self.assertEqual((p["character"]["class_id"], p["character"]["race_id"]), (9, 7))  # which quests you can take
        wait_job(self.app)
        rows, _ = self.app.run_crafting(self.app.profile("other"))
        names = {r["recipe"] for r in rows}
        self.assertNotIn("Smelt Silver", names)  # not in the known list
        self.assertNotIn("Elixir of Lion's Strength", names)
        with self.assertRaises(LookupError):
            self.app.import_character("other", "Nobody", "Here")

    def test_party_and_live_character_refresh(self):
        user = "partytest"
        self.app.save_profile(user, {"region": "us"})
        p = self.app.add_party_member(user, "Brumboldt", "Doomlet")
        self.assertEqual(p["party"][0]["name"], "Brumboldt")
        self.assertEqual({x["id"] for x in p["party"][0]["professions"]}, {186, 171})
        with self.assertRaises(LookupError):
            self.app.add_party_member(user, "Nobody", "Here")
        # imported character: skill goes up in game, the app picks it up within 30 minutes
        p = self.app.import_character(user, "Brumboldt", "Doomlet")
        wait_job(self.app)
        self.app.save_profile(user, {"professions": p["professions"] + [{"id": 164, "skill": 5}]})  # added by hand
        old = fake_blizzard.CHARACTER["professions"][186]
        fake_blizzard.CHARACTER["professions"][186] = (old[0] + 12, old[1])
        try:
            self.app.update_characters(now=time.time() + 10)  # just imported: not yet
            self.assertEqual(next(x["skill"] for x in self.app.profile(user)["professions"] if x["id"] == 186), old[0])
            self.app.update_characters(now=time.time() + 31 * 60)
            profs = {x["id"]: x["skill"] for x in self.app.profile(user)["professions"]}
            self.assertEqual(profs[186], old[0] + 12)
            self.assertEqual(profs[164], 5)  # kept
        finally:
            fake_blizzard.CHARACTER["professions"][186] = old
        p = self.app.remove_party_member(user, "Brumboldt", "Doomlet")
        self.assertEqual(p["party"], [])

    def test_gathering_and_plan(self):
        import fdb_fixture
        from wowgold import foreverdb
        foreverdb.store(self.app.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
        self.app.db.kv_set("foreverdb_meta", {"fetched_at": int(time.time()), "test": True})
        p = self.app.profile("local")  # Mining 120, Alchemy 150
        g = self.app.run_gathering(p)
        self.assertTrue(g["has_data"])
        zones = {r["zone"] for r in g["routes"]}
        self.assertIn("Westfall", zones)
        self.assertNotIn("Badlands", zones)  # iron needs 125
        self.assertTrue(all(r["gold_h"] > 0 for r in g["routes"]))
        for mode in ("gold", "hour", "quick"):
            out = self.app.run_plan(p, mode)
            self.assertLessEqual(out["totals"]["cost"], p["gold"] * 10000)
            seen = set()
            for t in out["tasks"]:  # no two tasks share listings or buyers
                keys = {tuple(k) for k in t["buy"] + t["sell"]}
                self.assertFalse(keys & seen, (mode, t["id"]))
                seen |= keys
            self.assertTrue(all(t["verified"] for t in out["tasks"]))
        broke = self.app.run_plan(dict(p, gold=0, min_profit_gold=0), "hour", include_unproven=True)  # no gold: gathering is free
        self.assertTrue(broke["tasks"])
        self.assertEqual({t["kind"] for t in broke["tasks"]}, {"gather"})
        self.assertTrue(broke["tasks"][0]["waypoints"])

    def price_expectations(self, user, data):
        """The consistency audit's prices (D2 and the price bugs): what the app's API says (GET /api/item)
        for a few items, checked against Data.lua here and against what the addon shows in the harness
        (addon_harness.lua, "prices: one number..."): the one sell price, value, cheapest, buyers paid,
        Blackwater's "nobody buys it", a gear variant's own numbers."""
        from wowgold import auctions
        p = self.app.profile(user)
        mk = {h: self.app.market(p, h) for h in ("home", "other", "blackwater")}
        home, bw = mk["home"], mk["blackwater"]
        proven = sorted(k for k in home.sold_price if home.evidence(k) == "sold" and ":" not in k)[:3]
        nobody = sorted(k for k in bw.ladders if bw.evidence(k) == "no-sales" and ":" not in k and k in home.ladders)[:1]
        self.assertTrue(proven and nobody)
        self.assertIn("2075:b9999", bw.ladders)
        self.assertNotEqual(bw.min_price("2075:b9999"), data["bw"][2075][4])  # the item's row is another variant's
        out = {}
        for key in proven + nobody + ["2075:b6.1702", "2075:b9999"]:
            api = self.app.item_detail(p, key, "home", 0)
            x = {}
            for h, m in mk.items():
                if key in m.ladders:
                    x[h] = {"mv": m.mv[key], "min": m.min_price(key), "paid": auctions.copper(m.sold_price.get(key))}
            if "home" in x:
                cur = api["current"]
                self.assertEqual(x["home"], {"mv": cur["price"], "min": cur["min_price"], "paid": auctions.copper(cur["sold_price"])})
                where = api["sell_where"]["home"]
                x["home"]["sale"] = where["price"]
                row = data["prices"][int(key) if key.isdigit() else key]
                # Data.lua carries the API's numbers: value, sells for, evidence, cheapest, listed
                self.assertEqual((row[0], row[1] or None, row[3], row[4], row[5]),
                                 (cur["price"], where["price"], {"sold": 1, "no-sales": 2}.get(cur["evidence"], 0),
                                  cur["min_price"], cur["qty"]), key)
                if ":" not in key:
                    x["sale"], x["proven"] = where["price"], where["evidence"] == "sold"
            b = api["sell_where"].get("blackwater") or {}
            if b.get("evidence") == "no-sales" and ":" not in key:
                x["bw_nobody"] = True
                self.assertEqual(data["bw"][int(key)][3], 2)
            if key in bw.ladders:
                self.assertEqual(data["bw"][key if ":" in key else int(key)][4], bw.min_price(key))  # its own variant
            out[key] = x
        return {"items": out}

    def test_gathering_numbers_are_the_same_in_the_addon(self):
        """Consistency (D8 and the gathering bugs): the addon shows the app's numbers. Data.lua is
        written from the app, then Core.lua / Farming.lua / Gathering.lua run on it (Lua 5.1):
        - each zone's loop, for you alone and for your party (Plan for), is the app's route, and
          at another Competition within 1% of the app's own at that Competition;
        - gold an hour follows your quests (one factor) on the Gathering tab, the Plan's tasks and
          the in-game Plan (which also follows Plan for and Competition);
        - the next unlocks, their "most in" and the zones' spot counts are the app's (reachable spots);
        - an empty visit weighs the same in both (spot_trust);
        - a party member who can't gather changes nothing."""
        import fdb_fixture
        import shutil
        import subprocess
        from wowgold import addon, foreverdb, gathering, luaparse
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        if not self.app.db.scalar("SELECT COUNT(*) FROM gather_spawns"):
            foreverdb.store(self.app.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
            self.app.db.kv_set("foreverdb_meta", {"fetched_at": int(time.time()), "test": True})
        kept = self.app.db.kv_get("quest_results")
        self.addCleanup(self.app.db.kv_set, "quest_results", kept)
        base = self.app.profile("local")  # Mining 120
        first = self.app.run_gathering(base)["routes"][0]
        # empty visits (none to 24 at a spot): they weigh the same at any Competition, so the
        # in-game rework at another Competition is still the app's loop
        misses = [(r["map_id"], s[0], s[1], 0, 7_000_000 + 100 * i + j)
                  for r in self.app.run_gathering(base)["routes"] for i, s in enumerate(r["spots"])
                  for j in range(i % 5 * 6)]
        self.app.db.many("INSERT OR IGNORE INTO stop_visits VALUES (?,?,?,?,?)", misses)
        self.addCleanup(self.app.db.x, "DELETE FROM stop_visits WHERE ts BETWEEN 7000000 AND 7999999")
        self.app.db.kv_set("quest_results", [
            {"kind": "gather", "task": f"route:{first['map_id']}:Mining", "est": 1000, "actual": 600, "minutes": 60,
             "started": i, "finished": i + 3600} for i in range(3)])
        herbalist = {"name": "Tessa", "surname": "Ironbrook", "level": 60, "source": "manual", "imported_at": 1,
                     "professions": [{"id": 182, "skill": 100}]}
        miner = {"name": "Grum", "surname": "Deepdelver", "level": 60, "source": "manual", "imported_at": 1,
                 "professions": [{"id": 186, "skill": 110}]}
        skinner = {"name": "Saint", "surname": "Hide", "level": 60, "source": "manual", "imported_at": 1,
                   "professions": [{"id": 393, "skill": 250}]}
        here = Path(__file__).resolve().parent.parent / "addon" / "WoWGoldFinder"

        def addon_view(p, comp, skills, party_skills):
            data = addon.build_data(self.app, p)
            prog = ("CreateFrame = function() return {} end\n"
                    "WoWGoldFinderData = " + luaparse.dumps(data) + "\n"
                    "local D = WoWGoldFinderData\n"
                    "local ns = {}\n"
                    f"assert(loadfile({str(here / 'Core.lua')!r}))('WoWGoldFinder', ns)\n"
                    f"local S = {{ gathering_competition = {comp} }}\n"
                    "ns.On, ns.AddTab = function() end, function() end\n"
                    "ns.AppSetting = function(k) return S[k] end\n"
                    "ns.db = { settings = {} }\n"
                    f"assert(loadfile({str(here / 'Farming.lua')!r}))('WoWGoldFinder', ns)\n"
                    f"assert(loadfile({str(here / 'Gathering.lua')!r}))('WoWGoldFinder', ns)\n"
                    "local skills, partySkills = " + luaparse.dumps(skills) + ", " + luaparse.dumps(party_skills) + "\n"
                    "for _, party in ipairs({ false, true }) do\n"
                    "  for _, z in ipairs(ns.RankZones(party and partySkills or skills, party)) do\n"
                    "    if z.route then print(string.format('ROUTE\\t%s\\t%d\\t%.6f\\t%.6f\\t%s', party and 'party' or 'solo',\n"
                    "      z.map, z.route.gold_h, z.route.nodes_h, tostring(z.route.cal))) end\n"
                    "  end\n"
                    "end\n"
                    "for _, u in ipairs(ns.NextUnlocks(skills, 12)) do\n"
                    "  print(string.format('UNLOCK\\t%s\\t%s\\t%s\\t%d', u.name, u.best, tostring(u.bestN), u.value)) end\n"
                    "for _, t in ipairs(D.tasks or {}) do if t.kind == 'gather' and t.id:find('^route:') then\n"
                    "  local a, b = ns.GatherTaskAt(t, false), ns.GatherTaskAt(t, true)\n"
                    "  print(string.format('TASK\\t%s\\t%d\\t%d\\t%s\\t%d', t.id, a.ev, b.ev, tostring(a.cal), a.profit)) end end\n"
                    "for _, k in ipairs({ 0, 1, 2, 7, 40 }) do for _, p in ipairs({ 0.07, 0.3 }) do\n"
                    "  print(string.format('TRUST\\t%d\\t%.2f\\t%.9f', k, p, ns.SpotTrust(k, p, D.gather.assume.dead))) end end\n")
            r = subprocess.run([lua, "-"], input=prog, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = {"ROUTE": {}, "UNLOCK": [], "TASK": {}, "TRUST": []}
            for line in r.stdout.splitlines():
                f = line.split("\t")
                if f[0] == "ROUTE":
                    out["ROUTE"][(f[1], int(f[2]))] = (float(f[3]), float(f[4]), f[5])
                elif f[0] == "UNLOCK":
                    out["UNLOCK"].append((f[1], f[2], float(f[3]), int(f[4])))
                elif f[0] == "TASK":
                    out["TASK"][f[1]] = (int(f[2]), int(f[3]), f[4], int(f[5]))
                elif f[0] == "TRUST":
                    out["TRUST"].append((int(f[1]), float(f[2]), float(f[3])))
            return data, out

        def api(p, party, comp=None):
            q = dict(p, gathering_competition=comp) if comp is not None else p
            return self.app.run_gathering(config.for_tab(q, "plan"), party=party)

        user = "gatherparity"
        self.app.save_profile(user, dict(base, party=[miner, herbalist, skinner]))
        p = self.app.profile(user)
        skills = {"Mining": 120}
        party_skills = {"Mining": 120, "Herbalism": 100, "Skinning": 250}
        for comp in (p["gathering_competition"], 0.25):
            data, seen = addon_view(p, comp, skills, party_skills)
            for party, label in ((False, "solo"), (True, "party")):
                rows = api(p, party, comp)["routes"]
                self.assertTrue(rows)
                for r in rows:
                    gold, nodes, cal = seen["ROUTE"][(label, r["map_id"])]
                    if comp == p["gathering_competition"]:  # the app's own route
                        self.assertEqual((round(gold), round(nodes, 1)), (r["gold_h"], r["nodes_h"]), (label, r["zone"]))
                    else:  # reworked live at your Competition: within 1% of the app's own
                        self.assertAlmostEqual(gold, r["gold_h"], delta=max(2, r["gold_h"] * 0.01), msg=(label, r["zone"]))
                    # gold an hour follows your Mining quests (x0.6) on Mining loops only
                    if r["professions"] == ["Mining"]:
                        self.assertEqual((r["calibration"]["factor"], cal), (0.6, "0.6"))
                        self.assertEqual(r["gold_h"], round(r["estimate_h"] * 0.6))
                    else:
                        self.assertEqual(cal, "nil")
                        self.assertNotIn("calibration", r)
            # a second miner shares the stops: the party's loops aren't yours
            self.assertTrue(any(seen["ROUTE"][("party", m)][0] != g for (who, m), (g, _n, _c) in seen["ROUTE"].items()
                                if who == "solo"))
            # the in-game Plan's loops: yours or your party's, at your Competition, as on Gathering
            by_id = lambda out: {f"route:{r['map_id']}:{'+'.join(r['professions'])}": r for r in out["routes"]}  # noqa: E731
            solo, party = by_id(api(p, False, comp)), by_id(api(p, True, comp))
            self.assertTrue(seen["TASK"])
            for tid, (ev_solo, ev_party, cal, _profit) in seen["TASK"].items():
                self.assertAlmostEqual(ev_party, party[tid]["gold_h"], delta=max(2, party[tid]["gold_h"] * 0.01))
                if tid in solo:
                    self.assertAlmostEqual(ev_solo, solo[tid]["gold_h"], delta=max(2, solo[tid]["gold_h"] * 0.01))
                    self.assertEqual(cal, "0.6")
        # an empty visit weighs the same at any Competition: the same spots, each worth the same
        self.assertEqual({r["map_id"]: r["spots"] for r in api(p, False)["routes"]},
                         {r["map_id"]: r["spots"] for r in api(p, False, 0.25)["routes"]})
        # the tasks the app sends are the party's loops with the factor in: profit = expected, no "if it all sells"
        tasks = {t["id"]: t for t in data["tasks"] if t["kind"] == "gather" and t["id"].startswith("route:")}
        for tid, t in tasks.items():
            self.assertEqual(t["profit"], t["ev"])
        # unlocks and zone counts: worked out once
        un = api(p, False)["unlocks"]
        self.assertEqual([(u[0], u[1], u[3]) for u in seen["UNLOCK"]][:len(un)],
                         [(u["node"], u["best_zone"], u["value_node"]) for u in un])
        geo = self.app.geo()
        self.assertEqual({m: z["nodes"] for m, z in data["gather"]["zones"].items()},
                         {m: {k: round(v, 1) for k, v in c.items()} for m, c in gathering.zone_spots(geo).items()
                          if m in geo["zones"]})
        for k, pv, w in seen["TRUST"]:
            self.assertAlmostEqual(w, gathering.spot_trust(k, pv, data["gather"]["assume"]["dead"]), places=7)
        # a party member who can't mine or pick herbs: the same loops as yours, sent once
        self.app.save_profile(user, dict(base, party=[skinner]))
        p = self.app.profile(user)
        self.assertEqual([(r["zone"], r["gold_h"]) for r in api(p, True)["routes"]],
                         [(r["zone"], r["gold_h"]) for r in api(p, False)["routes"]])
        data = addon.build_data(self.app, p)
        self.assertFalse(any(z.get("party") for z in data["gather"]["zones"].values()))
        self.assertNotIn("leveling_party", data["gather"])

    def same_creature_numbers(self, out, user):
        """One number everywhere (BUILD_PLAN §8, D4): what the addon works out from Data.lua and
        Bestiary.lua (the harness prints it, at the app's level with nothing measured) is what the
        app's API shows: the Farming Gold list, each creature (Enemies, the creature view), each drop's
        chance and basis, who drops an item, and the XP and time-to-level formulas."""
        from wowgold import bestiary
        lines = [x.split("\t")[1:] for x in out.splitlines() if x.startswith("CROSS\t")]
        p = self.app.profile(user)
        pf, pe = config.for_tab(p, "farming"), config.for_tab(p, "enemies")
        combat = self.app.db.kv_get("combat_stats")
        measured = bool(combat and (combat.get("kills") or 0) >= 10)  # (the addon had none measured)
        xs = self.app.xp_state(p)
        same_xp = xs["ratio"] == 1.0
        level = {x[0]: int(x[1]) for x in lines if x[0] in ("farmlevel", "moblevel")}
        farm = {r["npc_id"]: r for r in self.app.run_farming(pf, level["farmlevel"], below=farming.EXPORT_BELOW,
                                                             above=farming.EXPORT_ABOVE, top=None)["rows"]}
        seen = collections.Counter()
        details = {}
        for x in lines:
            kind = x[0]
            seen[kind] += 1
            if kind == "farm":
                r = farm[int(x[1])]
                self.assertEqual((int(x[2]), x[5], x[6], x[7], x[8]),
                                 (r["value_kill"], r["basis"], r["money_basis"], r["money_tip"], r["basis_tip"]), x)
                if not measured:
                    self.assertAlmostEqual(float(x[3]), r["kills_h"], delta=0.06, msg=x)
                    self.assertAlmostEqual(float(x[4]), r["gold_h"], delta=max(2.0, r["kills_h"]), msg=x)
            elif kind in ("mob", "drop"):
                nid = int(x[1])
                if nid not in details:
                    details[nid] = self.app.creature_detail(pe, nid, level["moblevel"])
                d = details[nid]
                if kind == "mob":
                    self.assertAlmostEqual(int(x[2]), d["value_kill"], delta=1, msg=x)  # (its parts are rounded)
                    # the same words: its tag, where its drop rates and its money come from
                    self.assertEqual(x[6:10], [d["basis"], d["basis_tip"], d["money_basis"], d["money_tip"]], x)
                    if same_xp:
                        self.assertEqual(int(x[3]), d["xp"], x)
                    if not measured:
                        self.assertAlmostEqual(float(x[4]), d["kills_h"], delta=0.06, msg=x)
                        self.assertAlmostEqual(float(x[5]), d["gold_h"], delta=max(2.0, d["kills_h"]), msg=x)
                else:
                    drop = next(y for y in d["drops"] if y["item_id"] == int(x[2]))
                    self.assertEqual((int(x[3]), x[4]), (int(round(drop["chance"] * 10000)), drop["basis"]), x)
            elif kind == "droppedby":  # (Sources: each creature, its chance and how the web words it)
                api = ",".join(f"{y['npc']}:{int(round(y['chance'] * 10000))}:{bestiary.classic_text(int(round(y['chance'] * 10000)))}"
                               for y in self.app.dropped_by(pe, int(x[1])))
                self.assertEqual(x[2] if len(x) > 2 else "", api, x)
                seen["sources_rare"] += sum(1 for y in self.app.dropped_by(pe, int(x[1])) if y["basis"].endswith("rare recipe."))
            elif kind == "droppedbasis":  # (the item view's hover: where each creature's chance comes from)
                y = next(y for y in self.app.dropped_by(pe, int(x[1])) if y["npc"] == int(x[2]))
                self.assertEqual(x[3], y["basis"], x)
            elif kind == "farmorder":
                self.same_gold_order(x[1], x[2], [n for n in x[3].split(",") if n], pf, level["farmlevel"])
            elif kind == "killxp":
                self.assertEqual(int(x[4]), bestiary.kill_xp(int(x[1]), int(x[2]), int(x[3])), x)
            elif kind == "scaled":
                self.assertEqual(int(x[3]), bestiary.scaled_xp(int(x[1]), float(x[2])), x)
            elif kind == "level":
                to_level, rested, xp_h, xp = int(x[1]), int(x[2]), int(x[3]), int(x[5])
                self.assertAlmostEqual(float(x[4]), bestiary.level_hours(to_level, rested, xp_h), places=5)
                self.assertEqual(int(x[6]), bestiary.kills_to_level(to_level, rested, xp), x)
            elif kind == "rested":
                rr = bestiary.rested_rate(int(x[1]), int(x[2]))
                self.assertEqual(x[3:], [str(rr[0]), f"{rr[1]:.4f}"] if rr else ["", ""])
        self.assertTrue(seen["farm"] and seen["mob"] and seen["drop"] and seen["droppedby"] and seen["droppedbasis"], seen)
        self.assertGreaterEqual(seen["sources_rare"], 1, seen)  # (a rare recipe drop in Sources, as in game)
        self.assertEqual(seen["farmorder"], 4, seen)
        self.assertGreater(seen["killxp"], 250)
        # in the app: a creature's gold an hour is one number on the Gold list, the XP list ("gold too")
        # and its creature view opened from Farming
        xp = {r["npc_id"]: r for r in self.app.run_xp(pf, level["farmlevel"])["rows"]}
        self.assertTrue([nid for nid in farm if nid in xp])
        keys = ("gold_h", "value_kill", "kills_h", "xp_h", "basis")
        for nid in farm:
            view = self.app.creature_detail(pf, nid, level["farmlevel"])
            want = [farm[nid][k] for k in keys]
            self.assertEqual([view[k] for k in keys], want, nid)
            if nid in xp:
                self.assertEqual([xp[nid][k] for k in keys], want, nid)

    def same_gold_order(self, by, band, order, pf, level):
        """The game's Gold list at your level (ns.FarmRows, ns.FarmSorter) is the web's (/api/farming,
        its sorts): the same creatures in the same order with the same gold an hour, the verified first
        (bestiary.rank_key), never hidden; the "easy" band (10 to 3 levels below) as the app lists it."""
        from wowgold import bestiary, server
        below, above = ((farming.EASY_BELOW, -farming.EASY_ABOVE) if band == "easy"
                        else (farming.LEVEL_BELOW, farming.LEVEL_ABOVE))
        rows = self.app.run_farming(pf, level, below=below, above=above, top=server.FARMING_TOP)["rows"]
        web = server._sorted(rows, {"sort": "gold_h" if by == "gold" else "value_kill"}, server.FARMING_SORTS,
                             bestiary.GOLD_SORTS)
        self.assertEqual(order, [f"{r['npc_id']}:{r['gold_h']}" for r in web], (by, band))
        if band == "level" and by == "gold":  # (the web's list as it opens: the same)
            self.assertEqual(order, [f"{r['npc_id']}:{r['gold_h']}" for r in rows])

    def test_addon_round_trip(self):
        """App writes Data.lua -> the addon runs (stubbed WoW, Lua 5.1) -> WoW-style
        SavedVariables -> the app imports skills, zone, gold, materials and quest results."""
        import shutil
        import subprocess
        import fdb_fixture
        from wowgold import addon, bestiary, foreverdb, staticdata
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        # the shipped model table: two display IDs for the Defias Thug, none for the rest, and a classic
        # look-alike for the Harvest Golem (the harness checks SetDisplayInfo, the next ID, SetCreature for
        # creatures without one, and the look-alike last of all)
        keep_displays, keep_alike = staticdata._DISPLAYS, staticdata._LOOKALIKES
        staticdata._DISPLAYS, staticdata._LOOKALIKES = {2000: [4500, 4501]}, {2001: 7700}
        self.addCleanup(setattr, staticdata, "_DISPLAYS", keep_displays)
        self.addCleanup(setattr, staticdata, "_LOOKALIKES", keep_alike)
        if not self.app.db.scalar("SELECT COUNT(*) FROM gather_spawns"):
            foreverdb.store(self.app.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
            self.app.db.kv_set("foreverdb_meta", {"fetched_at": int(time.time()), "test": True})
        wow = Path(tempfile.mkdtemp(prefix="wowgold-wow-")) / "_forever_"
        (wow / "Interface" / "AddOns").mkdir(parents=True)
        sv = wow / "WTF" / "Account" / "123#1" / "SavedVariables"
        sv.mkdir(parents=True)
        old = os.environ.get("WOWGOLD_WOW_DIR")
        os.environ["WOWGOLD_WOW_DIR"] = str(wow)
        user = "addon"
        try:
            base = self.app.profile("local")
            # an alert on the lone overpriced mace at Blackwater: its own variant's prices go to the
            # addon (the cheap one's are the item's for tooltips)
            base = dict(base, alerts=base["alerts"] + [{"id": "v1", "key": "2075:b9999", "house": "blackwater", "kind": "below",
                                                         "value": 1, "name": "Priest's Mace"}])
            self.app.save_profile(user, dict(base, character={"name": "Brumboldt", "surname": "Doomlet", "level": 10,
                                                              "imported_at": 1, "professions": [186]},
                                             party=[{"name": "Gerni", "surname": "Stonebeard", "level": 20, "source": "manual",
                                                     "imported_at": 1_700_000_000, "professions": [{"id": 182, "skill": 50}]}]))
            res = addon.install(self.app.db)
            self.assertTrue(res["first_install"])
            # the forever-db build the data is from (a real download stores it; the fixture is stored directly)
            meta = self.app.db.kv_get("foreverdb_meta") or {}
            self.app.db.kv_set("foreverdb_meta", dict(meta, build="2026-12-01", hash="0123456789abcdef"))
            # money you looted in game: 1s 20c a kill over 5 kills (too few to count in gold an hour), for
            # every creature but the wolves the harness loots; the creature view shows it (the harness checks)
            self.app.db.x("INSERT INTO loot_seen SELECT id, -1, 600, 5, 'mine' FROM creatures WHERE id != 1000")
            n = addon.write_data(self.app, user)
            data_file = wow / "Interface" / "AddOns" / "WoWGoldFinder" / "Data.lua"
            self.assertTrue(n and data_file.exists())
            self.assertLess(n, 2_000_000)
            r = subprocess.run([shutil.which("luac5.1") or "luac", "-p", str(data_file)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            # the Crafting tab gets what you can craft now and what unlocks in the next 50 points
            data = addon.build_data(self.app, self.app.profile(user))
            crafting = data["crafting"]
            self.assertTrue(crafting)
            skills = {x["id"]: x["skill"] for x in self.app.profile(user)["professions"]}
            for c in crafting:
                self.assertLessEqual(c["skill"], skills[c["pid"]] + addon.CRAFT_LOOKAHEAD)
                self.assertEqual(c["have"], skills[c["pid"]])
                self.assertTrue(c["id"].startswith("craft:") and c["steps"] and c["reagents"])
            # worked out at every Max crafts choice and both Own materials: each variant is the app's own
            # row at that setting (the ones under your minimums too; 0: not profitable there), and the
            # row itself is the one at your settings (Crafting.lua ns.CraftAdjust only picks one)
            pc = config.for_tab(self.app.profile(user), "crafting")
            # D1: each variant carries the expected profit the app's Crafting tab shows at that setting (to the
            # copper), and its 24-hour share, so the game judges its minimums on the app's number
            self.assertIn(pc["max_crafts"], addon.MAX_CRAFTS_CHOICES)
            for mx in addon.MAX_CRAFTS_CHOICES:
                for own in addon.OWN_CHOICES:
                    at, _ = self.app.run_crafting(dict(addon.lookahead(pc), min_profit_gold=0, min_roi=0,
                                                       max_crafts=mx, own_value=own))
                    at = {f"craft:{r['recipe_id']}": r for r in at}
                    for c in crafting:
                        i = c["v"][addon.variant_key(mx, own)]
                        if c["id"] not in at:
                            self.assertEqual(i, 0)
                            continue
                        v, r = c["vs"][i - 1], at[c["id"]]
                        self.assertEqual((v["each"], v["crafts"], v["per"], v["total"]),
                                         (int(r["profit"]), r["crafts"], int(r["cost"]), r["total_profit"]))
                        self.assertEqual((v["ev"], v["ev24"]), (r["expected"], r["profit_24h"]), (c["id"], mx, own))
                        self.assertGreater(v["ev"], 0)  # (expected to lose money: no row there, as in the app)
                        self.assertLessEqual(v["crafts"], mx)
                        if (mx, own) == (pc["max_crafts"], pc["own_value"]):
                            self.assertEqual({k: c[k] for k in v}, v)
                            self.assertEqual(c["ev"], r["expected"])
            self.assertTrue(any(len({v["crafts"] for v in c["vs"]}) > 1 for c in crafting))
            self.assertTrue(set(data["deals"]) >= {"flips", "vendor", "cross", "disenchant", "crates", "writs"})
            # farming is never a Plan task, in the app or sent to the game (its creatures' numbers may be
            # assumptions; the harness checks the game's Plan too): you pick a creature on Farming
            app_plan = self.app.run_plan(config.for_tab(self.app.profile(user), "plan"), "gold", party=True, include_unproven=True)
            self.assertFalse([t["id"] for t in data["tasks"] + app_plan["tasks"] if t["kind"] == "farm"])
            self.assertTrue(data["market"]["rows"] and data["names"])
            self.assertEqual(set(data["settings"]), set(addon.ADDON_SETTINGS) | {"date_range", "date_from", "date_to"})
            # 1.10: which days the prices are from, charts for three houses, every hostile creature
            self.assertTrue(data["range"]["to"] and data["range"]["source"])
            self.assertTrue(data["gather"]["fishing"])   # Fishing 1 still lands most fish in starter zones
            self.assertIn("Mining", data["gather"]["leveling"])
            self.assertTrue(data["crafting_meta"]["craftable"])
            # forever-db extras: every quest (the addon picks the ones for your live level), where to
            # train, the holiday calendar
            q = {r[1]: r for r in data["quests"]}
            self.assertIn("The Defias Brotherhood", q)
            self.assertIn("Wild Fires", q)  # a level-60 quest: there when you get there
            # ...with who can take each one, for the addon to check your race, class and done quests
            self.assertEqual((q["After the Defias"][16], q["After the Defias"][18]), ([3000], [3001]))
            self.assertEqual((q["Call of Fire"][15], q["Night Elf Errand"][14], q["Breadcrumb to the Defias"][19]), (64, 8, 3000))
            self.assertNotIn("Salve via Hunting", q)  # a Horde quest
            self.assertNotIn("Second Step", q)        # after a quest you can't pick up before level 15
            self.assertEqual(data["gather"]["trainers"]["Mining"][0][1], "Brant Ironhand")
            # forever-db extras: reward items and turn-ins, containers, zones, mailboxes, the build
            more = data["quest_more"][3000]
            self.assertGreater(more["g"], 0)
            self.assertEqual((more["e"][1], more["e"][2]), ("Stormwind Guard", 1429))
            self.assertIn("$N", more["o"])  # the addon fills in your name
            self.assertEqual((data["containers"][900030]["src"], data["containers"][900030]["n"]), ("rec", 25))
            self.assertEqual((data["zinfo"][1418]["f"], data["zinfo"][1429]["lo"]), ("C", 1))
            self.assertEqual(len(data["mailboxes"]), 3)
            self.assertEqual(data["fdb"], {"build": "2026-12-01", "hash": "0123456789abcdef"})
            # quest times nobody measured are estimated (Lua q[21]), with the objective areas (q[22])
            self.assertTrue(any(r[20] for r in data["quests"]))
            self.assertTrue(any(r[21] for r in data["quests"]))
            self.assertIsNone(q["The Defias Brotherhood"][20])  # measured: no estimate needed
            # the travel table: the Alliance's flight masters only
            self.assertEqual(data["travel"]["faction"], "alliance")
            fly = [n[0] for n in data["travel"]["nodes"] if n[4] == "fly"]
            self.assertIn("Sentinel Hill, Westfall", fly)
            self.assertNotIn("Orgrimmar, Durotar", fly)
            self.assertIsInstance(data["holidays"], list)
            self.assertTrue(data["charts"]["items"])
            first = next(iter(data["charts"]["items"].values()))
            self.assertTrue({"home", "w"} <= set(first))
            self.assertEqual(data["charts"]["fmt"], addon.CHART_FORMAT)
            self.assertTrue(data["charts"]["since"] and "seen" not in data["charts"])
            # G3: where every item comes from (Linen Cloth: in two containers, a quest reward)
            linen = data["iteminfo"][2589].split("|")
            self.assertIn("The Defias Brotherhood", linen[5])
            self.assertTrue(linen[4].startswith("900030,"))
            self.assertTrue(any(v.split("|")[2:3] and v.split("|")[2] for v in data["iteminfo"].values()))  # crafting costs
            bestiary_file = data_file.with_name("Bestiary.lua")
            self.assertTrue(bestiary_file.exists())
            r = subprocess.run([shutil.which("luac5.1") or "luac", "-p", str(bestiary_file)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            ours, bp = bestiary_file.read_text(), self.app.profile(user)
            self.assertIsNone(addon.write_bestiary(self.app, bp))  # nothing changed: not written again
            with mock.patch.object(addon, "code_mark", return_value="a-new-build"):  # an update: written again
                self.assertTrue(addon.write_bestiary(self.app, bp))
            self.assertTrue(addon.write_bestiary(self.app, bp))  # (and back)
            bestiary_file.write_text("WoWGoldFinderBestiary = nil\n")  # replaced by something else
            self.assertTrue(addon.write_bestiary(self.app, bp))
            def same(text):  # the contents, not when it was written ("made": a second later is fine)
                d = luaparse.loads(text)["WoWGoldFinderBestiary"]
                d.pop("made")
                return d
            self.assertEqual(same(bestiary_file.read_text()), same(ours))
            expect = self.price_expectations(user, data)
            (sv.parent / "price_expect.lua").write_text("return " + luaparse.dumps(expect))
            # D1/D3, one number everywhere: what the app's API gives (each Deals row's expected profit,
            # the party Plan for your gold), for the harness to find in game (its 4th argument). At one
            # moment: the odds that cheap listings are still there change by the second.
            with mock.patch("time.time", return_value=time.time()):
                addon.write_data(self.app, user)
                expect_file = wow.parent / "expect.lua"
                expect_file.write_text("return " + luaparse.dumps(self._api_numbers(user)))
            harness = Path(__file__).with_name("addon_harness.lua")
            if os.environ.get("WGF_KEEP_HARNESS_INPUT"):  # for running the harness again by hand
                keep = Path(os.environ["WGF_KEEP_HARNESS_INPUT"])
                shutil.rmtree(keep, ignore_errors=True)
                shutil.copytree(data_file.parent, keep / "addon")
                shutil.copy(expect_file, keep / "expect.lua")
                shutil.copy(sv.parent / "price_expect.lua", keep / "price_expect.lua")
                if (sv / "WoWGoldFinder.lua").exists():  # (the harness writes it: none before the first run)
                    shutil.copy(sv / "WoWGoldFinder.lua", keep / "saved.lua")
            # the app's quest rows at level 10 (the web's), as Data.lua was written: the harness prints each
            # quest row's XP an hour as the addon shows it (row and hover) and its kills' XP
            api_quests = {}
            for qr in self.app.run_quests(config.for_tab(self.app.profile(user), "farming"), level=10)["rows"]:
                api_quests.setdefault(qr["name"], []).append(qr)
            r = subprocess.run([lua, str(harness), str(data_file.parent), str(data_file), str(sv / "WoWGoldFinder.lua"),
                                str(expect_file)], capture_output=True, text=True, timeout=60,
                               env=dict(os.environ, WGF_PRICE_EXPECT=str(sv.parent / "price_expect.lua")))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("HARNESS OK", r.stdout)
            compared, with_kills = 0, 0
            for line in r.stdout.splitlines():
                if not line.startswith("XCHECK quest_xph "):
                    continue
                name, row_xph, tip_xph, kill_xp = line[len("XCHECK quest_xph "):].split("|")
                same = api_quests.get(name) or []
                if len(same) != 1:  # (a name two quests share: not this check's)
                    continue
                want = same[0]
                self.assertEqual((row_xph, tip_xph), (str(want["xp_h"]), str(want["xp_h"])) if want.get("xp_h") else ("", ""), name)
                self.assertEqual(kill_xp, str(want["kill_xp"]) if want.get("xp_h") and want["kill_xp"] > 0 else "", name)
                compared += 1
                with_kills += 1 if want["kill_xp"] > 0 and want.get("xp_h") else 0
            self.assertGreaterEqual(compared, 3)
            self.assertGreaterEqual(with_kills, 1)
            self.same_creature_numbers(r.stdout, user)
            self.same_item_view(r.stdout, user)
            asked = []
            self.app.request_update = lambda: asked.append(1)  # the real one would download and restart
            summary = addon.import_saved(self.app, user)
            self.assertEqual(summary["character"], "Brumboldt-Doomlet")
            self.assertEqual((summary["update"], asked), ("requested", [1]))  # "Update the app" pressed in game
            p = self.app.profile(user)
            profs = {x["id"]: x["skill"] for x in p["professions"]}
            self.assertEqual((profs[186], profs[164]), (150, 110))
            self.assertEqual(p["gold"], 18.5)  # 18g, plus the 50s a finished quest made
            self.assertIsNotNone(p["location"])
            self.assertIn("2770", p["own_materials"])  # Copper Ore from the bags
            self.assertEqual(len(self.app.db.kv_get("quest_results")), 3)
            self.assertEqual(self.app.db.kv_get("combat_stats")["kills"], 13)  # measured kill speed reached the app
            # the quests you've done (read in game): the web's list hides them like the addon's, with the
            # breadcrumb that leads to one (the addon's own copy keeps every quest: it checks live)
            self.assertEqual(self.app.db.kv_get("quests_done")["ids"], [3000])
            # the item text read in game (the tooltip's plain lines; none for an item that has none) is the
            # item view's description, before anything Blizzard's API says; a line the game hid was never kept
            from wowgold import itemview
            self.assertGreaterEqual(summary["texts"], 4)
            seen_text = dict(self.app.db.rows("SELECT item_id, lines FROM item_text_seen WHERE src='mine'"))
            self.assertEqual(json.loads(seen_text[2770]), [[37, '"Raw copper, mined from the earth."']])
            self.assertEqual(json.loads(seen_text[2589]), [])
            self.assertIn(2592, seen_text)  # (read once the game had loaded it)
            # (990005's line was one the game hid: never kept; a row's details later read it with none)
            self.assertEqual(json.loads(seen_text.get(990005, "[]")), [])
            self.assertEqual(itemview.description(self.app, p, 2770),
                             {"lines": ['"Raw copper, mined from the earth."'], "kind": "game", "note": None})
            self.assertEqual(itemview.description(self.app, p, 118)["lines"],
                             ["Use: Restores 70 to 90 health.", '"A fixture flavor line."'])
            # a row's details showed the item's text the item view and the API have
            for iid, lines in self.details_text.items():
                want = itemview.description(self.app, p, iid)
                self.assertEqual((want["kind"], want["lines"][:3]), ("game", lines), iid)
            self.assertNotIn(2770, itemview.untexted(self.app, [2770, 2840]))
            web = self.app.run_quests(config.for_tab(p, "farming"), level=10)
            self.assertTrue(web["done_known"])
            shown = {qr["name"] for qr in web["rows"]}
            self.assertTrue({"The Defias Brotherhood", "Breadcrumb to the Defias"} <= set(api_quests))
            self.assertFalse({"The Defias Brotherhood", "Breadcrumb to the Defias"} & shown, shown)
            self.assertIn(3000, {qr[0] for qr in addon.build_data(self.app, p)["quests"]})
            # the XP list's time to level: at your own level only (planning ahead: you don't have that XP to go)
            xs, pf = self.app.xp_state(p), config.for_tab(p, "farming")
            kept = self.app.db.kv_get("xp_state")
            if xs["xp_max"] is None:  # (the addon's XP is an older level's than the profile's: none to go yet)
                self.assertIsNone(self.app.run_xp(pf)["to_level"])
                self.app.db.kv_set("xp_state", dict(kept or {}, level=xs["level"], xp=1200, xp_max=7000, rested=900))
                xs = self.app.xp_state(p)
            own = self.app.run_xp(pf)
            self.assertEqual(own["to_level"], xs["xp_max"] - xs["xp"])
            self.assertTrue(all(r["level_h"] == bestiary.level_hours(own["to_level"], xs["rested"], r["xp_h"])
                                for r in own["rows"]))
            ahead = self.app.run_xp(pf, xs["level"] + 5)
            self.assertIsNone(ahead["to_level"])
            self.assertTrue(all(r["level_h"] is None for r in ahead["rows"]))
            self.app.db.kv_set("xp_state", kept)
            self.assertEqual((p["character"]["class_id"], p["character"]["race_id"]), (1, 2))  # your class and race in game
            self.assertEqual(self.app.db.scalar("SELECT object_id FROM node_seen"), 1732)  # a node you mined
            # I5: the recipes you know (a profession window), a trainer's and a merchant's lists
            self.assertEqual(summary["recipes"], 2)
            self.assertTrue({3324, 1848} <= set(p["character"]["known_recipes"]))  # Smelt Copper and Tin
            self.assertNotIn(1599, p["character"]["known_recipes"])                # Smelt Silver: not learned
            self.assertEqual(tuple(self.app.db.one("SELECT profession_id, skill, cost, item_id FROM trainer_services "
                                                   "WHERE npc_id=2008 AND name='Smelt Silver'")), (186, 100, 500, 2842))
            from wowgold import staticdata
            learn = staticdata.learn_info(self.app.db)[1599]
            self.assertEqual((learn["how"], learn["skill"], learn["src"]), ("trainer", 100, "game"))
            self.assertEqual(sorted(tuple(r) for r in self.app.db.q("SELECT item_id, price, limited FROM vendor_seen "
                                                                    "WHERE npc_id=2007")),
                             [(159, 25, 0), (2320, 10, 1)])
            # where you talked to NPCs: the innkeeper (a quest giver) and the trainer are pinned there now,
            # not at forever-db's spots (1436 550,550 and 1429 450,650)
            self.assertEqual(summary["npcs_seen"], 2)
            self.assertEqual([tuple(r) for r in self.app.db.q("SELECT npc_id, map_id, x, y FROM npc_seen ORDER BY npc_id")],
                             [(2007, 1436, 610, 450), (2008, 1429, 470, 640)])
            seen = addon.build_data(self.app, p)
            self.assertEqual({r[1]: r for r in seen["quests"]}["The Defias Brotherhood"][10:13], [1436, 610, 450])
            self.assertEqual(seen["gather"]["trainers"]["Mining"][0][1:5], ["Brant Ironhand", 1429, 470, 640])
            was = self.app.db.kv_get("records_off")
            self.app.db.kv_set("records_off", ["recordVendors"])  # the record switch off in game: forever-db's spots
            off = addon.build_data(self.app, p)
            self.assertEqual({r[1]: r for r in off["quests"]}["The Defias Brotherhood"][10:13], [1436, 550, 550])
            self.assertEqual(off["gather"]["trainers"]["Mining"][0][1:5], ["Brant Ironhand", 1429, 450, 650])
            self.app.db.kv_set("records_off", was)
            # I7: what Young Wolves dropped (forever-db has no loot for them): 2 cloth and 1 ore in 3 corpses
            self.assertEqual(sorted(tuple(r) for r in self.app.db.q("SELECT item_id, chance, src, n, kills FROM creature_drops "
                                                                    "WHERE npc_id=1000")),
                             [(2589, 0.66667, "own", 2, 3), (2770, 0.33333, "own", 1, 3)])
            self.assertEqual(self.app.db.scalar("SELECT kills FROM mobs WHERE id=1000"), 3)  # the Farming tab lists it
            # ...and the money on them: 35 copper from 3 corpses (item -1)
            self.assertEqual(tuple(self.app.db.one("SELECT n, kills FROM loot_seen WHERE npc_id=1000 AND item_id=-1")), (35, 3))
            # the flight paths you know, read from your flight map
            self.assertEqual(self.app.db.kv_get("flights"), {"Sentinel Hill, Westfall": True, "Stormwind, Elwynn": False,
                                                             "Lakeshire, Redridge": True, "Darkshire, Duskwood": False})
            # settings and stars changed in game reach the app
            self.assertEqual((p["gathering_competition"], p["kill_rate"]), (0.25, 60))  # set on the Gathering tab
            self.assertEqual((p["crafting_min_profit"], p["deals_min_roi"], p["own_value"]), (0.1, 0.15, "market"))  # set back
            self.assertIn("2770", p["watchlist"])
            self.assertNotIn("2589", p["watchlist"])
            self.assertEqual(summary["settings"], sorted(addon.ADDON_SETTINGS + ("date_range",)))
            self.assertEqual(p["date_range"]["preset"], "7d")       # chosen in game
            self.assertEqual((p["faction_cut"], p["post_hours"], p["track_other_faction"]), (0.06, 24, True))  # Advanced page
            xs = self.app.db.kv_get("xp_state")                       # your XP and rested pool
            self.assertEqual((xs["level"], xs["rested"]), (10, 0))
            self.assertEqual(self.app.db.kv_get("xp_calibration")["kills"], 1)
            self.assertEqual(tuple(self.app.db.one("SELECT spell, n FROM mob_spells WHERE npc_id=2000")), ("Fireball", 1))
            self.assertEqual(self.app.db.scalar("SELECT rank FROM creature_facts WHERE npc_id=2000"), 0)  # seen in game
            # the model of a creature with none (the first such one, targeted in game) reaches the
            # encyclopedia, ahead of any shipped one
            bare = min(n for n, s in luaparse.loads(ours)["WoWGoldFinderBestiary"]["mobs"].items() if s.split("|")[30] == "")
            self.assertEqual(list(self.app.db.rows("SELECT npc_id, display_id FROM creature_models")), [(bare, 6100)])
            self.assertEqual(summary["models"], 1)
            mobs = addon.bestiary_lua(self.app, p)["mobs"]
            self.assertTrue(mobs[bare].split("|")[30] == "6100" and mobs[2000].split("|")[30] == "4500.4501")
            self.assertTrue(mobs[2001].split("|")[30] == "~7700")  # no models of its own, the classic look-alike
            self.assertIn(2770, self.app.db.kv_get("bag_items")["items"])
            # your own auction house buys reached the app (they're taken out of the sales: not demand)
            self.assertEqual(sorted(r[0] for r in self.app.db.q("SELECT item_id FROM own_buys")), [2589, 15215])
            # your play sessions (K1): the one going on and the ones before it, for the Plan's track record
            self.assertGreaterEqual(summary["sessions"], 2)
            self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM sessions WHERE open=1"), 1)
            self.assertIsNotNone(tracker.recent(self.app.db, user))
            # your auctions (K2): the post log, with what the game said about each, at the poster's house
            mine = dict(self.app.db.q("SELECT auction_id, status FROM my_auctions"))
            self.assertEqual((mine[5001], mine[5002], mine[5003], mine[6001], mine[99]), ("cancelled", "sold", "sold", "new", "new"))
            self.assertNotIn(6003, mine)
            self.assertEqual(self.app.db.scalar("SELECT house_id FROM my_auctions WHERE auction_id=6001"),
                             config.houses_for(dict(self.app.profile(user), faction="horde"))["home"])
            # an alert set in game reached the app; the inbox was marked read
            mine = [a for a in p["alerts"] if a["kind"] == "above" and a["value"] == 25000]
            self.assertEqual(len(mine), 1)
            self.assertTrue(mine[0]["id"] and mine[0]["name"].startswith("Copper"))
            self.assertEqual(summary["alerts"], 2)
            # party members forgotten and added by name in game
            self.assertEqual(summary["party_ops"], 3)
            self.assertEqual(summary["party_failed"], ["Nobody Here"])
            self.assertEqual([m["name"] for m in p["party"]], ["Brumboldt"])
            self.assertEqual(addon.build_data(self.app, p)["party_failed"], ["Nobody Here"])
            self.assertIsNone(addon.import_saved(self.app, user))  # nothing new
            # ...but never overwrite a later change made in the web app
            self.app.save_profile(user, {"gathering_competition": 0.9})
            addon.import_saved(self.app, user, force=True)
            self.assertEqual(self.app.profile(user)["gathering_competition"], 0.9)
            self.assertEqual(asked, [1])  # the same press never updates twice
            st = addon.status(self.app.db)
            self.assertEqual(self.app.db.kv_get("addon")["data_app_version"], addon.updater.VERSION)  # see follow_version
            self.assertTrue(st["installed"])
            self.assertFalse(st["outdated"])
            self.assertEqual(st["characters"], ["Brumboldt-Doomlet"])
        finally:
            if old is None:
                os.environ.pop("WOWGOLD_WOW_DIR", None)
            else:
                os.environ["WOWGOLD_WOW_DIR"] = old
            self.app.db.kv_set("addon", None)
            self.app.db.x("DELETE FROM profiles WHERE user=?", (user,))
            self.app.db.x("DELETE FROM creature_models")
            self.app.__dict__.pop("request_update", None)

    def test_learned_models_import(self):
        """Models the addon saw in game (mobModels) reach the app's table, bad entries left out, and
        the encyclopedia is written again with them first."""
        from wowgold import addon, staticdata
        keep_displays, keep_alike = staticdata._DISPLAYS, staticdata._LOOKALIKES
        # (no shipped models: the fixture's creatures are WoW: Forever's own here)
        staticdata._DISPLAYS, staticdata._LOOKALIKES = {}, {}
        self.addCleanup(setattr, staticdata, "_DISPLAYS", keep_displays)
        self.addCleanup(setattr, staticdata, "_LOOKALIKES", keep_alike)
        import fdb_fixture
        from wowgold import foreverdb
        if not self.app.db.scalar("SELECT COUNT(*) FROM gather_spawns"):
            foreverdb.store(self.app.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
            self.app.db.kv_set("foreverdb_meta", {"fetched_at": int(time.time()), "test": True})
        wow = Path(tempfile.mkdtemp(prefix="wowgold-wow-")) / "_forever_"
        (wow / "Interface" / "AddOns" / "WoWGoldFinder").mkdir(parents=True)
        sv = wow / "WTF" / "Account" / "1#1" / "SavedVariables"
        sv.mkdir(parents=True)
        old = os.environ.get("WOWGOLD_WOW_DIR")
        os.environ["WOWGOLD_WOW_DIR"] = str(wow)
        user = "models"
        self.app.db.x("DELETE FROM creature_models")
        try:
            base = self.app.profile("local")
            self.app.save_profile(user, dict(base, character={"name": "Brumboldt", "surname": "Doomlet", "imported_at": 1}))
            p = self.app.profile(user)
            self.assertTrue(addon.write_bestiary(self.app, p, force=True))
            self.assertIsNone(addon.write_bestiary(self.app, p))  # nothing new
            npc = next(n for n, s in addon.bestiary_lua(self.app, p)["mobs"].items() if s.split("|")[30] == "")
            (sv / "WoWGoldFinder.lua").write_text(
                'WoWGoldFinderDB = {chars = {["Brumboldt-Doomlet"] = {name = "Brumboldt", seen = %d}}, mobModels = '
                '{[%d] = 7000, [200006] = true, [200007] = "x", [-1] = 5, [200008] = 0, [200009] = 99999999}}'
                % (int(time.time()), npc))
            summary = addon.import_saved(self.app, user, force=True)
            self.assertEqual(summary["models"], 1)
            self.assertEqual(list(self.app.db.rows("SELECT npc_id, display_id FROM creature_models")), [(npc, 7000)])
            self.assertTrue(addon.write_bestiary(self.app, p))  # a new model: written again
            text = (wow / "Interface" / "AddOns" / "WoWGoldFinder" / addon.BESTIARY_FILE).read_text()
            self.assertTrue(luaparse.loads(text)["WoWGoldFinderBestiary"]["mobs"][npc].split("|")[30] == "7000")
            addon.import_saved(self.app, user, force=True)
            self.assertIsNone(addon.write_bestiary(self.app, p))  # the same model again: nothing new
        finally:
            if old is None:
                os.environ.pop("WOWGOLD_WOW_DIR", None)
            else:
                os.environ["WOWGOLD_WOW_DIR"] = old
            self.app.db.x("DELETE FROM creature_models")
            self.app.db.kv_set("addon", None)
            self.app.db.x("DELETE FROM profiles WHERE user=?", (user,))

    def test_raid_roster_import(self):
        """A raid's roster reaches the app: up to config.PARTY_MAX names (not 4), only names the app
        doesn't know yet, and a name that wasn't found isn't looked up again for a while."""
        from wowgold import addon, config
        wow = Path(tempfile.mkdtemp(prefix="wowgold-wow-")) / "_forever_"
        (wow / "Interface" / "AddOns" / "WoWGoldFinder").mkdir(parents=True)
        sv = wow / "WTF" / "Account" / "1#1" / "SavedVariables"
        sv.mkdir(parents=True)
        old = os.environ.get("WOWGOLD_WOW_DIR")
        os.environ["WOWGOLD_WOW_DIR"] = str(wow)
        user = "raid"
        looked_up = []

        def fetch(region, name, surname, regions=None):
            looked_up.append(name)
            if name.startswith("Ghost"):
                raise LookupError("not found")
            return region, {"name": name, "surname": surname, "level": 20}, [{"id": 186, "skill": 100}], []

        keep_fetch = self.app.fetch_character
        self.app.fetch_character = fetch
        try:
            base = self.app.profile("local")
            self.app.db.kv_set("party_roster_tried", None)
            self.app.save_profile(user, dict(base, party=[], character={"name": "Brumboldt", "surname": "Doomlet", "imported_at": 1}))
            names = [f"Ally{i}" for i in range(1, 38)] + ["Ghostone", "Ghosttwo", "Extraone", "Extratwo"]
            roster = ", ".join('{name = "%s", surname = "Stone"}' % n for n in names)
            (sv / "WoWGoldFinder.lua").write_text(
                'WoWGoldFinderDB = {chars = {["Brumboldt-Doomlet"] = {name = "Brumboldt", seen = %d, party = {%s}}}}'
                % (int(time.time()), roster))
            addon.import_saved(self.app, user, force=True)
            self.assertEqual(config.PARTY_MAX, 39)
            self.assertEqual(len(looked_up), 39)  # the whole raid up to the cap, not the first 4
            party = self.app.profile(user)["party"]
            self.assertEqual(len(party), 37)
            self.assertEqual({m["name"] for m in party}, set(names[:37]))
            self.assertEqual(sorted(self.app.db.kv_get("party_roster_tried")), ["ghostone stone", "ghosttwo stone"])
            # the next import looks nobody up: the rest are known, the two missing ones were just tried
            looked_up.clear()
            addon.import_saved(self.app, user, force=True)
            self.assertEqual(looked_up, [])
            # ...until a while later
            self.app.db.kv_set("party_roster_tried", {k: int(time.time()) - addon.ROSTER_RETRY - 1
                                                      for k in self.app.db.kv_get("party_roster_tried")})
            addon.import_saved(self.app, user, force=True)
            self.assertEqual(sorted(looked_up), ["Ghostone", "Ghosttwo"])
        finally:
            self.app.fetch_character = keep_fetch
            if old is None:
                os.environ.pop("WOWGOLD_WOW_DIR", None)
            else:
                os.environ["WOWGOLD_WOW_DIR"] = old
            self.app.db.kv_set("addon", None)
            self.app.db.kv_set("party_roster_tried", None)
            self.app.db.x("DELETE FROM profiles WHERE user=?", (user,))

    def test_blank_snapshot_keeps_gold_and_materials(self):
        """A snapshot the game left blank (no professions, no bags, no money: a reload on a lift)
        must not set your gold to 0 or empty your materials; a real one updates them."""
        from wowgold import addon
        wow = Path(tempfile.mkdtemp(prefix="wowgold-wow-")) / "_forever_"
        (wow / "Interface" / "AddOns" / "WoWGoldFinder").mkdir(parents=True)
        sv = wow / "WTF" / "Account" / "1#1" / "SavedVariables"
        sv.mkdir(parents=True)
        old = os.environ.get("WOWGOLD_WOW_DIR")
        os.environ["WOWGOLD_WOW_DIR"] = str(wow)
        user = "blank"
        try:
            base = self.app.profile("local")
            self.app.save_profile(user, dict(base, gold=25, own_materials={"2770": 40},
                                             character={"name": "Brumboldt", "surname": "Doomlet", "imported_at": 1}))

            def save(money, profs, bags, seen):
                (sv / "WoWGoldFinder.lua").write_text(
                    "WoWGoldFinderDB = {chars = {[\"Brumboldt-Doomlet\"] = {name = \"Brumboldt\", seen = %d, money = %d, "
                    "profs = {%s}, bags = {%s}}}}" % (seen, money, profs, bags))
                st = os.stat(sv / "WoWGoldFinder.lua")
                os.utime(sv / "WoWGoldFinder.lua", (st.st_atime, seen))
            save(0, "", "", int(time.time()) + 10)
            addon.import_saved(self.app, user, force=True)
            p = self.app.profile(user)
            self.assertEqual(p["gold"], 25)
            self.assertEqual(p["own_materials"], {"2770": 40})
            save(123456, "{id = 186, skill = 150}", "[2770] = 5", int(time.time()) + 20)
            addon.import_saved(self.app, user, force=True)
            p = self.app.profile(user)
            self.assertEqual(p["gold"], 12.3456)   # to the copper
            self.assertEqual(p["own_materials"], {"2770": 5})
        finally:
            if old is None:
                os.environ.pop("WOWGOLD_WOW_DIR", None)
            else:
                os.environ["WOWGOLD_WOW_DIR"] = old
            self.app.db.kv_set("addon", None)
            self.app.db.x("DELETE FROM profiles WHERE user=?", (user,))

    def test_http_api(self):
        from http.server import ThreadingHTTPServer
        import threading
        from wowgold import server
        server.Handler.app = self.app
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            def get(path):
                with urllib.request.urlopen(base + path) as r:
                    return json.loads(r.read())

            st = get("/api/status")
            self.assertTrue(st["has_credentials"])
            self.assertEqual(st["houses"]["home"]["id"], 111)
            self.assertFalse(st["warnings"], st["warnings"])
            self.assertEqual([r[0] for r in st["rulesets"]], [2, 1, 3, 15])  # live list, no Hardcore
            self.assertEqual(st["download_errors"], [])
            soon = get("/api/crafting?view=soon")
            self.assertEqual(soon["view"], "soon")
            self.assertIn("training", soon)
            self.assertIn("training", get("/api/gathering"))
            for path in ("/api/crafting", "/api/flips", "/api/vendor", "/api/arbitrage",
                         "/api/trends?house=blackwater", "/api/item?key=2840", "/api/search?q=bar",
                         "/api/gathering", "/api/gathering?party=1", "/api/plan?mode=hour", "/api/plan?mode=quick&unproven=1",
                         "/api/containers", "/api/quests", "/api/chart?key=2840&house=blackwater&tf=3h"):
                self.assertIsInstance(get(path), dict, path)
            self.assertEqual(get("/api/chart?key=2840&house=nowhere&tf=bogus")["house"], "home")
            # a row's drill-down on the web: the item's own sections alone, the item view's same fields
            own, full = get("/api/item?key=2840&part=own"), get("/api/item?key=2840")
            keys = {"description", "used_in", "drops_in", "used_in_shown"}
            self.assertEqual(set(own) - {"data_range"}, keys)  # (every answer says its data range)
            self.assertEqual({k: own[k] for k in keys}, {k: full[k] for k in keys})
            self.assertTrue(own["used_in"])
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(base + "/api/item?key=x&part=own")
            self.assertEqual(cm.exception.code, 400)
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(base + "/api/chart")
            self.assertEqual(cm.exception.code, 400)
            self.assertEqual(get("/api/quests?sort=gold&level=10")["sort"], "gold")  # most gold, reward items included
            with urllib.request.urlopen(base + "/") as r:
                self.assertIn(b"<title>", r.read())
            # POST without the custom header is rejected
            req = urllib.request.Request(base + "/api/settings", data=b"{}", method="POST")
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 403)
            req = urllib.request.Request(base + "/api/settings", data=json.dumps({"gold": 75}).encode(),
                                         method="POST", headers={"X-WoWGold": "1", "Content-Type": "application/json"})
            with urllib.request.urlopen(req) as r:
                self.assertEqual(json.loads(r.read())["profile"]["gold"], 75)
            # path traversal
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(base + "/../wowgold/config.py")
        finally:
            httpd.shutdown()
            httpd.server_close()


class StubMarket:
    """Just enough of auctions.Market for unit-testing the opportunity math."""

    def __init__(self, ladders, feed="commodities", sold_price=None, rate=None, evidence="sold"):
        self.ladders = ladders
        self.item_of = {k: int(k.split(":")[0]) for k in ladders}
        self.feed_of = {k: feed for k in ladders}
        self.mv = {k: auctions.market_value(v) for k, v in ladders.items()}
        self.hist = {}
        self.sold_price = sold_price or {}
        self.sold_per_day = {k: rate for k in ladders} if rate is not None else {}
        self.sold = {k: {"units": 30, "value": 1, "events": 5, "auctions": 9} for k in ladders}
        self.exposure_h = {k: 72 for k in ladders}
        self._rate, self._ev = rate, evidence

    def evidence(self, key):
        return self._ev

    def rate_lower(self, key):
        return self._rate

    def competitor_price(self, key):
        lad = self.ladders.get(key)
        return (lad[0][0] - 1, 0) if lad else (None, 0)

    def sale_price(self, key):
        return self.sold_price.get(key), self._ev

    def queue_ahead(self, key, price):
        return sum(q for p, q in self.ladders.get(key, ()) if p < price)


class OpportunityMath(unittest.TestCase):
    def profile(self, **kw):
        return config.validate_profile({"gold": 1000, "min_profit_gold": 0.0001, "min_roi": 0.05, **kw})

    def test_flip_respects_demand(self):
        # 300 units dumped below a market that only sells ~9/day: buying 27 of them leaves 273
        # cheaper units in front of you, so there is no flip
        m = StubMarket({"999": [(700, 300), (1000, 50), (1010, 50)]}, sold_price={"999": 1000}, rate=9)
        self.assertEqual(analysis.flips(m, {}, self.profile(), 0.05), [])
        # a small underpriced batch within ~2 days of demand is a flip, relisted no higher than
        # what buyers have actually paid
        m = StubMarket({"999": [(700, 5), (1000, 50), (1010, 50)]}, sold_price={"999": 990}, rate=9)
        rows = analysis.flips(m, {}, self.profile(), 0.05)
        self.assertEqual(rows[0]["units"], 5)
        self.assertEqual(rows[0]["sell_price"], 990)
        # positions are sized to 2 days of cautious demand (the Plan's horizon), not 3
        # (3 days would take all 18 cheap units; 2 days of 6/day stops after the first 12)
        m = StubMarket({"999": [(500, 6), (600, 6), (700, 6), (1000, 500)]}, sold_price={"999": 990}, rate=6)
        row = analysis.flips(m, {}, self.profile(), 0.05)[0]
        self.assertEqual((row["units"], row["sell_price"]), (12, 699))

    def test_crash_guard_goods_never_relisted_above_market_value(self):
        # buyers paid 9.9s, but the market has dropped to 7.5s since: the relist price follows
        # the market down, never what buyers used to pay
        m = StubMarket({"999": [(500, 5), (750, 200), (760, 200)]}, sold_price={"999": 990}, rate=50)
        rows = analysis.flips(m, {}, self.profile(), 0.05)
        self.assertTrue(rows)
        self.assertLessEqual(rows[0]["sell_price"], m.mv["999"])
        # gear isn't capped (its market value is usually just the cheapest piece)
        m = StubMarket({"999": [(700, 1), (1000, 1), (1010, 1)]}, feed="items", sold_price={"999": 990}, rate=2)
        self.assertEqual(analysis.flips(m, {}, self.profile(), 0.05)[0]["sell_price"], 990)

    def test_flip_partial_level_not_relisted_above_leftovers(self):
        # budget runs out inside the 700c level: the rest of it stays listed below any higher price
        m = StubMarket({"999": [(700, 300), (1000, 50), (1010, 50)]}, sold_price={"999": 1000}, rate=500)
        rows = analysis.flips(m, {}, self.profile(gold=1.26), 0.05)
        for r in rows:
            self.assertLessEqual(r["sell_price"], 699, r)

    def test_cross_minimum_return_judged_on_the_row_itself(self):
        """The Cabalist case: one listing (2g 90s 89c) that makes a 30% return once you count the
        deposits that one unit risks gets a Cross-AH row at a 15% minimum. The old rule priced every
        unit with the deposits of the 6 it might have bought (a 1-in-1 posting risk) and made no row,
        while the game planned it."""
        class M(StubMarket):
            def quantity(self, key):
                return sum(q for _p, q in self.ladders.get(key, ()))
        key = "99001:x"
        items = {99001: {"name": "Chestpiece", "sell_price": 20_000}}  # a 1g 20s deposit for 24 hours
        buy = M({key: [(29_089, 1)]}, feed="items")
        sell = M({key: [(45_000, 1)]}, feed="items", sold_price={key: 42_000}, rate=3)  # 6 sell in 2 days
        p = self.profile(min_profit_gold=0.5, min_roi=0.15)
        rows = analysis.arbitrage(buy, sell, items, p, 0.05, "blackwater_to_home")
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["units"], r["cost"]), (1, 29_089))
        self.assertEqual(r["profit"], round(42_000 * 0.95 - 29_089 - 12_000 * (8 / 2 / 24)))  # one unit: an 8-hour wait
        self.assertGreaterEqual(r["roi"], 0.15)
        self.assertFalse(r["short_post"])
        # ...and judged on that same row: a minimum over its return leaves it out
        self.assertEqual(analysis.arbitrage(buy, sell, items, self.profile(min_profit_gold=0.5, min_roi=r["roi"] + 0.01),
                                            0.05, "blackwater_to_home"), [])
        # every unit bought clears the minimum return with the deposits of the units bought: 21 of 50
        # at 1s 70c (each one more waits an hour longer); the old rule (48 units' deposits) bought none
        items = {99002: {"name": "Bar", "sell_price": 50}}  # 30c deposit a posting
        buy = M({"99002": [(170, 50)]})
        sell = M({"99002": [(230, 50)]}, sold_price={"99002": 220}, rate=24)
        r = analysis.arbitrage(buy, sell, items, self.profile(min_roi=0.15), 0.05, "blackwater_to_home")[0]
        self.assertEqual((r["units"], r["cost"]), (21, 21 * 170))
        self.assertGreaterEqual(r["roi"], 0.15)
        # a dearer level whose units don't clear it isn't bought, though the row's total would
        buy = M({"99002": [(100, 10), (190, 10)]})
        r = analysis.arbitrage(buy, sell, {}, self.profile(min_roi=0.15), 0.05, "blackwater_to_home")[0]
        self.assertEqual((r["units"], r["buy_up_to"]), (10, 100))

    def test_vendor_buys_only_everyday_goods(self):
        class M(StubMarket):
            def min_price(self, key):
                return self.ladders[key][0][0]

            def quantity(self, key):
                return sum(q for _p, q in self.ladders[key])

        here = [{"name": f"Vendor {i}", "zone": "Durotar"} for i in range(3)]
        items = {
            10: {"name": "Thread", "item_class": "Trade Goods", "item_subclass": "Cloth", "purchase_price": 10, "purchase_quantity": 1, "sell_price": 2},
            11: {"name": "Kingsblood", "item_class": "Trade Goods", "item_subclass": "Herb", "purchase_price": 120, "purchase_quantity": 1, "sell_price": 30},
            12: {"name": "Pattern", "item_class": "Recipe", "item_subclass": "Leatherworking", "purchase_price": 500, "purchase_quantity": 1, "sell_price": 100},
            13: {"name": "Arrow", "item_class": "Projectile", "item_subclass": "Arrow", "purchase_price": 10, "purchase_quantity": 200, "sell_price": 0},
            14: {"name": "Token thing", "item_class": "Trade Goods", "item_subclass": "Other", "purchase_price": 120, "purchase_quantity": 1, "sell_price": 1},
        }
        ladders = {str(i): [(5000, 10)] for i in items}
        vendors = {10: here, 11: here, 12: here, 13: here, 14: here[:2]}
        p = self.profile()
        rows = analysis.vendor_buys(M(ladders, sold_price={k: 5000 for k in ladders}, rate=10), items, p, vendors, 0.05)
        self.assertEqual([r["name"] for r in rows], ["Thread"])  # no herbs, recipes, sub-copper goods or 1-2 vendor goods
        r = rows[0]
        self.assertEqual((r["vendor_price"], r["sell_price"], r["units"]), (10, 5000, 20))  # two days of demand
        self.assertEqual(r["vendor_count"], 3)
        # nobody has bought it: no row
        self.assertEqual(analysis.vendor_buys(M(ladders, sold_price={k: 5000 for k in ladders}, rate=10, evidence="unproven"),
                                              items, p, vendors, 0.05), [])

    def test_vendor_buys_leave_out_limited_stock(self):
        """Vendor goods sold a few at a time (1.12 stock limits, vendor_stock.json) aren't everyday
        stock, however many vendors carry them; vendors that limit an item others sell freely
        don't count."""
        from wowgold import staticdata

        class M(StubMarket):
            def min_price(self, key):
                return self.ladders[key][0][0]

            def quantity(self, key):
                return sum(q for _p, q in self.ladders[key])

        places = [{"npc": n, "name": f"Vendor {n}", "zone": "Durotar"} for n in range(1, 5)]
        items = {i: {"name": f"Goods {i}", "item_class": "Trade Goods", "item_subclass": "Parts", "purchase_price": 10,
                     "purchase_quantity": 1, "sell_price": 2} for i in (20, 21, 22)}
        ladders = {str(i): [(5000, 10)] for i in items}
        market = M(ladders, sold_price={k: 5000 for k in ladders}, rate=10)
        stock = ({20}, {21: {1, 2}, 22: {1}})
        rows = analysis.vendor_buys(market, items, self.profile(), {i: places for i in items}, 0.05, stock=stock)
        self.assertEqual([r["item_id"] for r in rows], [22])  # 20: limited everywhere; 21: two everyday vendors left
        self.assertEqual((rows[0]["vendor_count"], [v["npc"] for v in rows[0]["vendors"]]), (3, [2, 3, 4]))
        self.assertEqual(len(analysis.vendor_buys(market, items, self.profile(), {i: places for i in items}, 0.05,
                                                  stock=(set(), {}))), 3)
        # the shipped list: Bronze Tube, Strange Dust and Lesser Magic Essence come a few at a time
        limited, _some = staticdata.vendor_stock()
        self.assertTrue({4371, 10940, 10938} <= limited)
        self.assertNotIn(159, limited)  # Refreshing Spring Water: everyday stock

    def test_deposit_math(self):
        items = {5: {"sell_price": 100}}
        p = self.profile()
        self.assertEqual(analysis._deposit(5, items, p, True), 300)   # Blackwater 300% for 24h
        self.assertEqual(analysis._deposit(5, items, p, False), 60)   # faction 60%
        self.assertEqual(analysis._deposit(5, items, self.profile(post_hours=2), False), 5)
        self.assertEqual(analysis._relists(None, p), 1.0)            # unknown speed: one lost posting
        self.assertEqual(analysis._relists(12, p), 0.25)

    def test_infer_sales_rules(self):
        LONG = "VERY_LONG"
        # a lone overpriced stack cancelled (no repost): the other house says it's worth 50c
        prev = [(1, "77", 20, 5000, LONG)]
        self.assertEqual(auctions.infer_sales(prev, [], "commodities", 3600, {"77": 50}), {})
        # cheapest-first: the 200c stack vanished while the 100c stack survived untouched
        prev = [(1, "77", 10, 100, LONG), (2, "77", 10, 200, LONG)]
        now = [(1, 77, "77", 10, 100, LONG)]
        self.assertEqual(auctions.infer_sales(prev, now, "commodities", 3600), {})
        # a real purchase: the cheapest stack partly bought
        now = [(1, 77, "77", 4, 100, LONG), (2, 77, "77", 10, 200, LONG)]
        self.assertEqual(auctions.infer_sales(prev, now, "commodities", 3600), {"77": [6, 600, 1]})
        # undercut repost: cheapest stack cancelled, same amount re-listed 1c cheaper
        prev = [(1, "77", 10, 100, LONG), (2, "77", 10, 120, LONG)]
        now = [(2, 77, "77", 10, 120, LONG), (3, 77, "77", 10, 99, LONG)]
        self.assertEqual(auctions.infer_sales(prev, now, "commodities", 3600), {})
        # listings about to expire anyway don't count
        prev = [(1, "77", 10, 100, "SHORT")]
        self.assertEqual(auctions.infer_sales(prev, [], "commodities", 3600), {})


class Math(unittest.TestCase):
    def test_market_value_ignores_outliers(self):
        lad = [(10, 1), (100, 5), (102, 10), (105, 20), (500, 50)]
        mv = auctions.market_value(lad)
        self.assertTrue(95 <= mv <= 110, mv)

    def test_rsi(self):
        self.assertGreater(trends.rsi(list(range(1, 40))), 90)
        self.assertLess(trends.rsi(list(range(40, 1, -1))), 10)

    def test_walk_budget_partial(self):
        steps = list(analysis._walk([(10, 5), (20, 5)], budget=80, partial_ok=True))
        self.assertEqual(steps[-1][:2], (6, 70))

    def test_profile_validation(self):
        p = config.validate_profile({"gold": "abc", "ruleset": 99, "faction": "x",
                                     "professions": [{"id": "171", "skill": "999999"}, {"id": None}]})
        self.assertEqual(p["gold"], 100)
        self.assertEqual(p["ruleset"], 2)
        self.assertEqual(p["faction"], "alliance")
        self.assertEqual(p["professions"], [{"id": 171, "skill": 1000}])


if __name__ == "__main__":
    unittest.main()

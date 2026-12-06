"""Quest times for quests nobody has timed, fishing pool loops, and travel times in the Plan."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import copy
import tempfile
import time
import unittest
from pathlib import Path

import fdb_fixture

from wowgold import bestiary, farming, foreverdb, gathering, planner, questtime, travel, world
from wowgold.db import DB

ZONES = {1429: "Elwynn Forest", 1436: "Westfall", 1418: "Badlands"}


class QuestTimes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = DB(Path(tempfile.mkdtemp()) / "q.db")
        foreverdb.store(cls.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
        cls.bdata, cls.geo = bestiary.load(cls.db), gathering.load_geo(cls.db)
        cls.qd, cls.tdata = questtime.load(cls.db), travel.load(cls.db)
        cls.qs, cls.reqs = world.load_quests(cls.db), world.load_quest_reqs(cls.db)

    def est(self, combat=None, level=10, faction="alliance"):
        return questtime.Estimator(self.qd, self.bdata, self.geo, travel.Travel(self.tdata, faction, level), level,
                                   combat, 0.5)

    def rows(self, combat=None):
        rows = world.quests(self.qs, self.bdata, ZONES, "alliance", 10, self.reqs)
        return {r["name"]: r for r in questtime.add(rows, self.est(combat), self.qs)}

    def test_measured_times_win_and_the_rest_get_an_estimate(self):
        rows = self.rows()
        defias = rows["The Defias Brotherhood"]
        self.assertEqual((defias["minutes"], defias["est"]), (15.0, False))  # measured
        # its XP an hour counts the Defias Thugs it needs: 10 to kill, then those the bandanas take at
        # their drop rate (the same kills its time counts), each as the XP list counts a kill
        c = self.bdata["creatures"][2000]
        lv = max(1, min(c["max"] or c["min"] or 10, 83))
        self.assertEqual(defias["kills"][0], [lv, c["rank"], 10])
        self.assertEqual([k[:2] for k in defias["kills"]], [[lv, c["rank"]]] * 2)
        n = 10 + defias["kills"][1][2]
        self.assertEqual(defias["kill_xp"], int(n * bestiary.xp_per_kill(lv, 10, c["rank"])))
        self.assertGreater(defias["kill_xp"], 0)
        self.assertEqual(defias["xp_h"], int((defias["xp"] + defias["kill_xp"]) * 60 / 15.0))
        self.assertEqual([questtime.stop_text(s) for s in defias["stops"]],
                         ["Kill 10 Defias Thug", "Collect 5 Red Burlap Bandana (Defias Thug)"])
        self.assertEqual(defias["stops"][0]["zone"], "Westfall")
        wolves = rows["Wolves Across the Border"]
        self.assertTrue(wolves["est"])
        self.assertTrue(2 < wolves["minutes"] < 30, wolves["minutes"])
        self.assertEqual(wolves["xp_h"], int((wolves["xp"] + wolves["kill_xp"]) * 60 / wolves["minutes"]))
        self.assertEqual(questtime.stop_text(wolves["stops"][0]), "Kill 6 Young Wolf")
        self.assertEqual(wolves["stops"][0]["map"], 1429)

    def test_counts_come_from_the_quest_text(self):
        """D9 (F4): forever-db has no count for Forever's own quests (0): the quest text's, before a guess."""
        c = questtime.count_in_text
        self.assertEqual(c("Gather 40 Stolen Ore for Foreman.", "Stolen Ore"), 40)
        text = "Slay 8 Farholde Priests and 12 Farholde Scouts."
        self.assertEqual((c(text, "Farholde Priest"), c(text, "Farholde Scout")), (8, 12))
        self.assertEqual((c("Kill 6 Harpies", "Harpy"), c("Kill 9 Young Wolves", "Young Wolf")), (6, 9))
        self.assertIsNone(c("Bring the Stolen Ore back.", "Stolen Ore"))
        self.assertIsNone(c("Kill 10 Wolf Riders", "Wolf"))  # another name that starts the same
        qd = copy.deepcopy(self.qd)
        qd["info"][3001]["objectives"] = [["c", 1000, 0]]
        qd["info"][3001]["text"] = "Kill 9 Young Wolves near the border."
        e = questtime.Estimator(qd, self.bdata, self.geo, travel.Travel(self.tdata, "alliance", 10), 10, None, 0.5)
        stop = e.estimate(3001, None, ["c2002"])["stops"][0]
        self.assertEqual(stop["n"], 9)
        self.assertFalse(stop.get("guess"))
        qd["info"][3001]["text"] = "Hunt the wolves near the border."  # no count: a guess
        self.assertTrue(e.estimate(3001, None, ["c2002"])["stops"][0]["guess"])

    def test_no_estimate_for_escorts_or_dungeon_quests(self):
        """D9 (F4): an escort or an event (its text says escort or protect), or a quest given only
        inside a dungeon, gets no estimate: a walk-only one would be far too short."""
        qd, bdata = copy.deepcopy(self.qd), copy.deepcopy(self.bdata)
        e = questtime.Estimator(qd, bdata, self.geo, travel.Travel(self.tdata, "alliance", 10), 10, None, 0.5)
        self.assertIsNotNone(e.estimate(3001, None, ["c2002"]))
        qd["info"][3001]["text"] = "Escort Galen out of the swamp."
        self.assertIsNone(e.estimate(3001, None, ["c2002"]))
        qd["info"][3001]["text"] = "Bring 6 Protection Potions to the protectors."  # (not an escort)
        self.assertIsNotNone(e.estimate(3001, None, ["c2002"]))
        bdata["creatures"][2002] = dict(bdata["creatures"][2002], dungeon=722)
        self.assertIsNotNone(e.estimate(3001, None, ["c2002"]))  # a giver in a dungeon with spots outside too
        bdata["spawns"].pop(2002, None)
        self.assertIsNone(e.estimate(3001, None, ["c2002"]))      # only inside a dungeon

    def test_a_measured_time_takes_three_runs_and_the_fights(self):
        """D9 (F7): forever-db's time counts from 3 runs, and never below the quest's fights alone:
        otherwise the estimate (est, no gold an hour, as for every estimated quest)."""
        def defias(seconds, runs):
            qs = copy.deepcopy(self.qs)
            q = next(q for q in qs if q["id"] == 3000)
            q["seconds"], q["runs"] = seconds, runs
            rows = world.quests(qs, self.bdata, ZONES, "alliance", 10, self.reqs)
            return {r["id"]: r for r in questtime.add(rows, self.est(), qs)}[3000]
        r = defias(900.0, 3)
        self.assertEqual((r["minutes"], r["est"]), (15.0, False))
        r = defias(900.0, 2)  # two runs: not enough
        self.assertTrue(r["est"])
        self.assertEqual(r["minutes"], r["est_minutes"])
        r = defias(30.0, 50)  # half a minute for 10 kills and 5 drops: shorter than the fights alone
        self.assertTrue(r["est"])
        self.assertGreater(r["minutes"], 0.5)
        self.assertIsNone(r.get("gold_h"))
        self.assertEqual(r["xp_h"], int((r["xp"] + r["kill_xp"]) * 60 / r["minutes"]))

    def test_quest_open_matches_the_addon(self):
        """F6: the app's quest list hides what the addon's does (ns.QuestOpen, Farming.lua): done,
        earlier quests not done (any of pre, all of pre_all), shut out, a breadcrumb to a done one."""
        base = {"id": 1, "pre": [], "pre_all": [], "exclusive": [], "breadcrumb": None}
        o = world.quest_open
        self.assertTrue(o(base, set()))
        self.assertFalse(o(base, {1}))
        self.assertFalse(o(dict(base, pre=[5, 6]), set()))
        self.assertTrue(o(dict(base, pre=[5, 6]), {6}))
        self.assertFalse(o(dict(base, pre_all=[5, 6]), {6}))
        self.assertTrue(o(dict(base, pre_all=[5, 6]), {5, 6}))
        self.assertFalse(o(dict(base, exclusive=[7]), {7}))
        self.assertFalse(o(dict(base, breadcrumb=8), {8}))
        self.assertTrue(o(dict(base, breadcrumb=8), set()))

    def test_a_known_hand_in_is_kept(self):
        """world.quests found who takes it back (friendly, with an NPC id for the addon's pin): the
        time estimate keeps that one; it only fills in an ender where none was known."""
        rows = world.quests(self.qs, self.bdata, ZONES, "alliance", 10, self.reqs,
                            more={"info": world.load_quest_info(self.db)})
        defias = {r["name"]: r for r in questtime.add(rows, self.est(), self.qs)}["The Defias Brotherhood"]
        self.assertEqual((defias["ender"]["npc"], defias["ender"]["name"]), (2002, "Stormwind Guard"))
        self.assertTrue(defias["stops"])
        bare = self.rows()["The Defias Brotherhood"]  # no ender from world.quests: the estimate's
        self.assertEqual(bare["ender"]["name"], "Stormwind Guard")

    def test_your_kill_speed_counts(self):
        quick = self.rows()["Wolves Across the Border"]["minutes"]
        slow = self.rows({"kills": 50, "ratio": 2.0, "downtime": 60})["Wolves Across the Border"]["minutes"]
        self.assertGreater(slow, quick)

    def test_measured_kills_keep_each_creatures_own_walk(self):
        """With your kills measured, a quest kill still adds the walk to that creature's next spawn: the
        same kill time as Farming and Enemies, not only the downtime between your kills."""
        combat = {"kills": 50, "ratio": 1.0, "downtime": 60}
        e = self.est(combat)
        c = self.bdata["creatures"][2000]  # Defias Thug
        lv = max(1, min(c["max"] or c["min"] or 10, 83))
        fight = farming.fight_seconds(lv, 10, 1.0)
        pts = self.bdata["spawns"][2000][1436]
        walk = bestiary.walk_seconds(e.zones.get(1436), 1436, pts)
        per = e.kill_seconds(c, 1, 1436, len(pts), pts)
        self.assertAlmostEqual(per, farming.kill_seconds(fight, farming.LOOT_SECONDS, walk, combat))
        # the walk comes on top of your downtime, less the walk already inside it
        self.assertAlmostEqual(per, fight + combat["downtime"] - farming.MEASURED_WALK_S + walk)

    def test_a_quest_kill_takes_what_it_takes_on_enemies(self):
        """5c5e781's parity, kept: a quest kill walks between the creature's own spawns, as on the
        Enemies tab and Farming (bestiary.entry), not across the zone's area."""
        class V:
            def loot(self, drops, lv, kills_h=None, est=None):
                return [], 0.0, 0.0

            def money(self, c, lv):
                return 0, False

            def money_basis(self, c):
                return "guess", 0

            def skin(self, nid, lv):
                return 0.0
        from wowgold import config
        p = config.validate_profile({"faction": "alliance"})
        for combat in (None, {"kills": 50, "ratio": 1.3, "downtime": 40}):
            e = self.est(combat)
            for nid in (2000, 2001, 1001):
                c = self.bdata["creatures"][nid]
                row = bestiary.entry(c, self.bdata, V(), self.geo, p, 10, combat)
                pts = self.bdata["spawns"][nid][row["map_id"]]
                self.assertEqual(round(e.kill_seconds(c, 1, row["map_id"], 10 ** 6, pts), 1), row["kill_s"], (nid, combat))

    def test_exploration_and_the_way_to_whoever_takes_it_back(self):
        e = self.est()
        r = e.estimate(3011, {"map": 1436, "x": 550, "y": 550, "name": "Pip Quickwit", "zone": "Westfall"})
        self.assertEqual(r["stops"][0]["do"], "explore")
        self.assertEqual((r["ender"]["name"], r["ender"]["map"]), ("Stormwind Guard", 1429))
        self.assertGreater(r["travel_min"], 1)  # Westfall to Elwynn on foot
        self.assertGreaterEqual(r["minutes"], r["travel_min"])

    def test_counts_nobody_recorded_are_guessed(self):
        e = self.est()
        start = e._world(1436, 550, 550)
        o = e.objective(["c", 2000, 0], start, 1436)  # Defias Thug: 6 spawn points
        self.assertEqual((o["n"], o["guess"]), (6, True))
        self.assertEqual(questtime.stop_text(e._stop(o)), "Kill about 6 Defias Thug")
        self.assertIsNone(e.objective(["c", 2003, 1], start, 1436))  # Hogger is an elite: a group fight

    def test_nothing_to_do_but_talk(self):
        e = self.est()
        giver = {"map": 1436, "x": 550, "y": 550, "name": "Pip Quickwit", "zone": "Westfall"}
        e.q["info"][99001] = {"enders": ["c2007"], "objectives": [], "spots": {}, "src": None}
        self.assertIsNone(e.estimate(99001, giver))  # back to the giver: the data must be missing something
        e.q["info"][99003] = {"enders": ["c2007"], "objectives": [], "spots": {"1436": [[551, 551]]}, "src": None}
        self.assertIsNone(e.estimate(99003, giver))  # a "place" next to the giver: an escort or event, time unknown
        e.q["info"][99002] = {"enders": ["c2002"], "objectives": [], "spots": {}, "src": None}
        r = e.estimate(99002, giver)  # a delivery to Elwynn
        self.assertGreater(r["minutes"], questtime.TALK_SECONDS / 60)
        self.assertEqual(r["stops"], [])

    def test_objects_give_their_items(self):
        e = self.est(faction="horde")
        r = e.estimate(3002, None, ["c2006"])  # For the Horde: orders from a strongbox
        self.assertEqual(r["stops"][0]["do"], "collect")
        self.assertEqual(r["stops"][0]["from"], "Defias Strongbox")


class Pools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db = DB(Path(tempfile.mkdtemp()) / "p.db")
        foreverdb.store(db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
        cls.geo = gathering.load_geo(db)
        items = {6358: {"sell_price": 400}, 3820: {"sell_price": 100}}
        cls.prices = gathering.Prices(None, items, 0.05)

    def test_pool_loops_by_skill(self):
        self.assertEqual(self.geo["pools"][180582]["name"], "Oily Blackmouth School")
        self.assertNotIn(1018, self.geo["pools"][180582]["loot"])  # a test item
        rows = gathering.fishing_pools(self.geo, 150, self.prices, 0.5, 30)
        self.assertEqual([r["zone"] for r in rows], ["Westfall"])
        r = rows[0]
        self.assertEqual((r["skill"], r["catch_rate"], r["pools"]), (75, 1.0, ["Oily Blackmouth"]))
        self.assertGreater(r["gold_h"], 0)
        self.assertGreater(r["pools_h"], 0)
        self.assertEqual(r["items"][0]["name"], "Oily Blackmouth")
        self.assertTrue(r["waypoints"])
        # a loop's parts add up to its gold an hour (the addon redoes this for your live skill)
        self.assertAlmostEqual(r["gold_loop"] * 3600 / (r["loop_travel_s"] + r["loop_fish_s"]), r["gold_h"], delta=r["gold_h"] * 0.02)
        low = gathering.fishing_pools(self.geo, 1, self.prices, 0.5, 30)
        self.assertLess(low[0]["gold_h"], r["gold_h"])  # fish get away: the same catches take longer
        self.assertEqual(gathering.fishing_pools(self.geo, None, self.prices), [])


class PlanTravel(unittest.TestCase):
    def test_gathering_and_blackwater_trips_count_as_play_time(self):
        route = {"map_id": 1436, "zone": "Westfall", "professions": ["Mining"], "items": [{"item_id": 2770}],
                 "nodes_h": 40, "loop_minutes": 9, "gold_h": 20000, "proven_share": 1, "waypoints": [[1, 2, 3]],
                 "trip": {"min": 12.4, "via": "fly Orgrimmar → Crossroads", "steps": []}}
        arb = {"direction": "home_to_blackwater", "key": "2770", "item_id": 2770, "name": "Copper Ore", "units": 5,
               "buy_up_to": 10, "sell_price": 30, "cost": 50, "profit": 80, "days_to_sell": 1, "verified": True}
        tasks = {t["kind"]: t for t in planner.tasks_from({"gathering": {"routes": [route]}, "arbitrage": [arb],
                                                            "blackwater_trip": 7.5}, {}, time.time())}
        self.assertEqual(tasks["gather"]["play_minutes"], planner.GATHER_SESSION + 12.4)
        self.assertIn("about 12 min to get there (fly Orgrimmar → Crossroads)", tasks["gather"]["detail"])
        # F5: the addon gets the session alone and adds the way from where you are now (ns.TaskPlay:
        # the harness's 12.44 min trip -> 72.4, as here), so its rows, hovers and totals say the same
        from wowgold import addon
        self.assertEqual(addon._compact_task(tasks["gather"])["play"], planner.GATHER_SESSION)
        far = {t["kind"]: t for t in planner.tasks_from({"gathering": {"routes": [dict(route, trip=dict(route["trip"], min=12.44))]}},
                                                         {}, time.time())}
        self.assertEqual(far["gather"]["play_minutes"], 72.4)
        self.assertEqual(tasks["cross"]["play_minutes"], planner.AH_VISIT * 2 + 7.5)
        self.assertIn("about 8 min there and back", tasks["cross"]["detail"])
        # without a location: the old flat guesses
        tasks = {t["kind"]: t for t in planner.tasks_from({"gathering": {"routes": [dict(route, trip=None)]},
                                                            "arbitrage": [arb]}, {}, time.time())}
        self.assertEqual(tasks["gather"]["play_minutes"], planner.GATHER_SESSION)
        self.assertEqual(tasks["cross"]["play_minutes"], planner.AH_VISIT * 2 + planner.BLACKWATER_TRIP)

    def test_blackwater_auction_houses(self):
        creatures = {1: {"id": 1, "name": "Auctioneer Beardo", "fac": "AH"}, 2: {"id": 2, "name": "Auctioneer Thathung", "fac": "H"},
                     3: {"id": 3, "name": "Auctioneer Chilton", "fac": "A"}, 4: {"id": 4, "name": "Zelena", "sub": "Auctioneer", "fac": "AH"}}
        spawns = {1: {1446: [(520, 296)]}, 2: {1454: [(559, 627)]}, 3: {1453: [(608, 715)]}, 4: {2521: [(579, 771)]}}
        neutral, own = travel.auction_houses(creatures, spawns, "horde")
        self.assertEqual(neutral, [(1446, 520, 296), (2521, 579, 771)])
        self.assertEqual(own, [(1454, 559, 627)])


if __name__ == "__main__":
    unittest.main()

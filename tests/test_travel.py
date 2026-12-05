"""Travel times (flight paths, boats, zeppelins) and the forever-db tables behind quest times and
fishing pools."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import fdb_fixture

from wowgold import foreverdb, luaparse, travel
from wowgold.db import DB

# map positions (0-1000) near the fixture's flight masters
DUROTAR_ORG = (1411, 450, 100)      # just outside Orgrimmar's flight master
TANARIS_GADGET = (1446, 520, 270)   # next to Gadgetzan
STV_GROMGOL = (1434, 330, 300)      # next to Grom'gol


class Extraction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = foreverdb.extract(foreverdb.tables(fdb_fixture.raw()))

    def test_quest_objectives_enders_and_spots(self):
        info = {r[0]: r for r in self.rows["quest_objectives"]}
        self.assertEqual(json.loads(info[3000][2]), [["c", 2000, 10], ["i", 900005, 5]])
        self.assertEqual(json.loads(info[3000][1]), ["c2002"])  # handed in to the Stormwind Guard
        self.assertEqual(json.loads(info[3001][3]), {"1429": [[400, 410], [420, 420]]})  # where players progressed
        # the letter the giver hands you is no objective
        self.assertEqual(json.loads(info[3006][2]), [])
        self.assertEqual(info[3006][4], 900007)
        self.assertEqual(json.loads(info[3011][3]), {"1436": [[700, 300]]})  # explore a spot
        # quest items: where they drop or which object holds them, with the chance
        src = {(r[0], r[1], r[2]): r[3] for r in self.rows["quest_items"]}
        self.assertEqual(src[(900005, "c", 2000)], 0.8)
        self.assertEqual(src[(900006, "o", 1619)], 1.0)

    def test_fishing_pools_and_their_catch(self):
        loot = {(r[0], r[1]): r[2] for r in self.rows["pool_loot"]}
        self.assertEqual(loot[(180582, 6358)], 0.85)
        self.assertIn((180582, 3820), loot)
        self.assertIn((180582, 20708), loot)      # a container (class 15) is fine...
        self.assertNotIn((180582, 1018), loot)    # ...but no test items
        self.assertFalse([r for r in self.rows["pool_loot"] if r[0] == 19464])  # one spot, rate 0: no pool
        objs = dict(self.rows["objects"])
        self.assertEqual(objs[180582], "Oily Blackmouth School")
        self.assertEqual(objs[1619], "Defias Strongbox")  # holds a quest item
        self.assertEqual(len([s for s in self.rows["object_spawns"] if s[0] == 180582]), 5)

    def test_flight_masters_paths_and_timetables(self):
        nodes = {n[0]: n for n in self.rows["travel_nodes"]}
        self.assertEqual(nodes[23][1:4], ("fly", "Orgrimmar, Durotar", 1))
        self.assertEqual(nodes[39][6], "Alliance")
        self.assertEqual(nodes[63][7], "DRUID")
        docks = {n[0]: n for n in nodes.values() if n[1] == "dock"}
        self.assertEqual(docks[travel.DOCK_ID + 4][2], "Orgrimmar, Durotar")   # named after the flight master
        self.assertEqual(docks[travel.DOCK_ID + 4][4:6], (1405.0, -4605.0))    # where you stand to board
        links = {(lk[0], lk[1], lk[2]): lk for lk in self.rows["travel_links"]}
        self.assertEqual(links[(23, 25, "fly")][3:6], (120.0, 0.0, 1))
        self.assertEqual(links[(40, 25, "fly")][5], 0)                        # estimated, not measured
        zep = links[(travel.DOCK_ID + 4, travel.DOCK_ID + 3, "zeppelin")]
        self.assertEqual(zep[3:5], (80.0, 150.0))  # departs at 260 s, arrives at 40 s of a 300 s loop
        self.assertEqual(zep[6], "Horde")
        self.assertFalse([lk for lk in self.rows["travel_links"] if lk[2] == "lift"])
        bounds = {b[0]: b for b in self.rows["map_bounds"]}
        self.assertEqual(bounds[1446][1], 1)


class Trips(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = DB(Path(tempfile.mkdtemp()) / "t.db")
        foreverdb.store(cls.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
        cls.data = travel.load(cls.db)

    def pt(self, t, where):
        return t.point(*where)

    def test_horde_flies_orgrimmar_to_gadgetzan(self):
        t = travel.Travel(self.data, "horde", 30)
        trip = t.trip(self.pt(t, DUROTAR_ORG), self.pt(t, TANARIS_GADGET))
        kinds = [leg["do"] for leg in trip["legs"]]
        self.assertEqual(kinds, ["walk", "fly", "walk"])
        fly = trip["legs"][1]
        self.assertEqual((fly["from"], fly["to"]), ("Orgrimmar, Durotar", "Gadgetzan, Tanaris"))
        self.assertEqual(fly["ride"], 320)       # two measured flights: 120 + 200 seconds
        self.assertLess(trip["s"], 600)
        self.assertGreater(trip["s"], 320 + 2 * travel.FLIGHT_OVERHEAD)
        self.assertEqual(travel.summary(trip), "fly Orgrimmar → Gadgetzan")
        steps = travel.steps_text(trip)
        self.assertIn("Fly from Orgrimmar to Gadgetzan (about 5 min)", steps)
        self.assertTrue(steps[0].startswith("Walk to the flight master in Orgrimmar"), steps)
        # walking all the way is much slower
        self.assertGreater(t.walk_seconds(self.pt(t, DUROTAR_ORG), self.pt(t, TANARIS_GADGET)), 3 * trip["s"])

    def test_never_the_other_factions_flight_masters(self):
        t = travel.Travel(self.data, "horde", 30)
        names = {(n["name"], n["kind"]) for n in t.nodes}
        self.assertNotIn(("Theramore, Dustwallow Marsh", "fly"), names)
        self.assertNotIn(("Sentinel Hill, Westfall", "fly"), names)
        self.assertNotIn(("Nighthaven, Moonglade", "fly"), names)  # druids only
        ids = [n["id"] for n in t.nodes]
        used = {(ids[i], ids[j]) for i, row in enumerate(t.links) for j, *_ in row}
        self.assertNotIn((25, 32), used)
        self.assertFalse([1 for i, row in enumerate(t.links) for _j, _c, kind, *_ in row if kind == "boat"])
        druid = travel.Travel(self.data, "horde", 30, cls=11)
        self.assertIn("Nighthaven, Moonglade", [n["name"] for n in druid.nodes])
        # the Alliance gets theirs, and none of the Horde's
        a = travel.Travel(self.data, "alliance", 30)
        self.assertNotIn("Orgrimmar, Durotar", [n["name"] for n in a.nodes if n["kind"] == "fly"])
        trip = a.trip(a.point(*DUROTAR_ORG), a.point(*TANARIS_GADGET))
        self.assertNotIn("Orgrimmar, Durotar", json.dumps(trip))
        self.assertNotIn("zeppelin", json.dumps(trip))

    def test_only_known_flight_paths_once_the_addon_saw_them(self):
        known = {"Orgrimmar, Durotar": True, "Crossroads, The Barrens": True, "Gadgetzan, Tanaris": False}
        t = travel.Travel(self.data, "horde", 30, known=known)
        trip = t.trip(t.point(*DUROTAR_ORG), t.point(*TANARIS_GADGET))
        fly = [leg for leg in trip["legs"] if leg["do"] == "fly"]
        self.assertEqual([(f["from"], f["to"]) for f in fly], [("Orgrimmar, Durotar", "Crossroads, The Barrens")])
        # another continent the addon hasn't seen: every flight master there still counts
        self.assertIn("Kargath, Badlands", [n["name"] for n in t.nodes])

    def test_zeppelin_to_another_continent(self):
        t = travel.Travel(self.data, "horde", 45)
        trip = t.trip(t.point(*DUROTAR_ORG), t.point(*STV_GROMGOL))
        zep = [leg for leg in trip["legs"] if leg["do"] == "zeppelin"]
        self.assertEqual(len(zep), 1)
        self.assertEqual((zep[0]["from"], zep[0]["to"]), ("Orgrimmar, Durotar", "Grom'gol, Stranglethorn"))
        self.assertEqual(zep[0]["s"], 80 + 150 + travel.BOARD_OVERHEAD)
        steps = travel.steps_text(trip)
        self.assertTrue(any("Take the zeppelin from Orgrimmar to Grom'gol" in s for s in steps))
        self.assertTrue(steps[0].startswith("Walk to the zeppelin in Orgrimmar"), steps)
        # the Alliance takes their own boat (Theramore), never the Horde's zeppelin
        a = travel.Travel(self.data, "alliance", 45)
        kinds = [leg["do"] for leg in a.trip(a.point(*DUROTAR_ORG), a.point(*STV_GROMGOL))["legs"]]
        self.assertEqual(kinds, ["walk", "boat", "walk"])
        # no boat or zeppelin at all: no way across
        none = travel.Travel(dict(self.data, links=[lk for lk in self.data["links"] if lk[2] == "fly"]), "horde", 45)
        self.assertIsNone(none.trip(none.point(*DUROTAR_ORG), none.point(*STV_GROMGOL)))

    def test_mounted_from_level_40(self):
        a, b = travel.Travel(self.data, "horde", 39), travel.Travel(self.data, "horde", 40)
        s39 = a.walk_seconds(a.point(1446, 400, 400), a.point(1446, 600, 400))
        s40 = b.walk_seconds(b.point(1446, 400, 400), b.point(1446, 600, 400))
        self.assertAlmostEqual(s39 / s40, travel.MOUNT / travel.WALK)
        self.assertIsNone(a.point(99999, 1, 1))

    def test_nearest_goal_and_addon_table(self):
        t = travel.Travel(self.data, "horde", 30)
        here = t.point(*DUROTAR_ORG)
        near = travel.info(t, here, [t.point(*TANARIS_GADGET), t.point(1411, 460, 120)])
        self.assertLess(near["min"], 2)
        self.assertEqual(near["via"], "")
        lua = travel.data_lua(self.data, "horde")
        names = [n[0] if n[4] == "fly" else "dock" for n in lua["nodes"]]
        self.assertNotIn("Theramore, Dustwallow Marsh", names)
        i, j = names.index("Orgrimmar, Durotar") + 1, names.index("Crossroads, The Barrens") + 1
        self.assertIn([i, j, 120 + travel.FLIGHT_OVERHEAD, "fly", 120, 0], lua["links"])


class AddonParity(unittest.TestCase):
    """The addon (Core.lua: ns.TravelPlan) plans the same trips as the app, from Data.lua's table."""

    def test_lua_plans_the_same_trips(self):
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        db = DB(Path(tempfile.mkdtemp()) / "t.db")
        foreverdb.store(db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
        data = travel.load(db)
        f = Path(tempfile.mkdtemp()) / "Data.lua"
        f.write_text("WoWGoldFinderData = " + luaparse.dumps({"travel": travel.data_lua(data, "horde")}) + "\n")
        trips = [DUROTAR_ORG + TANARIS_GADGET + (30,), DUROTAR_ORG + STV_GROMGOL + (45,),
                 (1411, 450, 100, 1411, 470, 130, 30), STV_GROMGOL + DUROTAR_ORG + (20,)]
        here = Path(__file__).parent
        r = subprocess.run([lua, str(here / "travel_harness.lua"), str(here.parent / "addon" / "WoWGoldFinder"), str(f),
                            "Horde"] + [",".join(map(str, t)) for t in trips], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = [ln.split(" ", 2) for ln in r.stdout.splitlines() if ln.startswith("TRIP")]
        self.assertEqual(len(lines), len(trips))
        for (_tag, s, legs), t in zip(lines, trips):
            tr = travel.Travel(data, "horde", t[6])
            want = tr.trip(tr.point(*t[:3]), tr.point(*t[3:6]))
            self.assertAlmostEqual(float(s), want["s"], delta=1.0)
            self.assertEqual(legs, ";".join(f"{leg['do']}:{leg.get('from') or ''}>{leg.get('to') or ''}"
                                             for leg in want["legs"]))
        ms = float(next(ln for ln in r.stdout.splitlines() if ln.startswith("MS")).split()[1])
        self.assertLess(ms, 6)
        # an Alliance character never gets the Horde's table
        r = subprocess.run([lua, str(here / "travel_harness.lua"), str(here.parent / "addon" / "WoWGoldFinder"), str(f),
                            "Alliance", ",".join(map(str, trips[0]))], capture_output=True, text=True, timeout=60)
        self.assertIn("NO DATA", r.stdout)


if __name__ == "__main__":
    unittest.main()

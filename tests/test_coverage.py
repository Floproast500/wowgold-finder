"""Data coverage: the audit tool, dungeon creatures placed at the entrance, classic drop rates the
Forever kills rule out, quest rewards from Blizzard's API, enemy ranks and levels the addon saw in
game, and the item names/prices fallback."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import importlib.util
import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

import fdb_fixture

from wowgold import bestiary, foreverdb, staticdata, world
from wowgold.blizzard import ApiError
from wowgold.db import DB

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("wowgold_coverage_tool", ROOT / "tools" / "coverage.py")
coverage = importlib.util.module_from_spec(_spec)  # (not the coverage.py package: the audit tool)
_spec.loader.exec_module(coverage)

# a dungeon as forever-db has it: the area on its instance map, the entrance in Westfall
DUNGEON = {
    "area": {"1581": ["The Deadmines", 36, 0, 0, 2, 0], "206": ["Westfall", 36, 0, 0, 0, 0],
             "40": ["Westfall", 0, 0, 0, 2]},
    "dng": {"1581": ["The Deadmines", 40, [1436, 425, 717]], "206": ["Utgarde Keep", 495, None]},
}


def fresh_db(name):
    db = DB(Path(tempfile.mkdtemp()) / name)
    foreverdb.store(db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
    return db


class Dungeons(unittest.TestCase):
    def test_instance_map_to_dungeon(self):
        # the 1.12 area table reuses id 206 (Westfall's sub-area there, Utgarde Keep in dng): the
        # area named like the dungeon wins
        self.assertEqual(foreverdb.dungeon_maps(DUNGEON), {36: 1581})
        t = dict(DUNGEON, spw={"c639": [36], "c100": [0], "c7": [0, 36], "c8": [999]})
        self.assertEqual(foreverdb.inside(t, "c639"), 1581)
        self.assertIsNone(foreverdb.inside(t, "c100"))   # the open world
        self.assertIsNone(foreverdb.inside(t, "c7"))     # outside too: not shut in
        self.assertIsNone(foreverdb.inside(t, "c8"))     # an instance with no dungeon known
        self.assertIsNone(foreverdb.inside(t, "c9"))     # nowhere

    def test_the_spw_table_is_cut_to_maps(self):
        slim = foreverdb.SLIM["spw"]({"c639": [[36, -87, -820], [36, 1, 2]], "o5": [[0, 1, 2]], "x": [[1]]})
        self.assertEqual(slim, {"c639": [36], "o5": [0]})

    def test_a_creature_only_inside_a_dungeon_is_kept(self):
        t = dict(DUNGEON, npc={"639": ["Edwin VanCleef", "Defias Kingpin", 21, 21, 1], "640": ["Nowhere", None, 5, 5, 0]},
                 spz={}, spw={"c639": [36]})
        rows = foreverdb.extract_world(t)
        cre = {r[0]: r for r in rows["creatures"]}
        self.assertIn(639, cre)
        self.assertNotIn(640, cre)  # no spot anywhere: still left out
        self.assertEqual(cre[639][15], 1581)  # its dungeon
        self.assertFalse([s for s in rows["creature_spawns"] if s[0] == 639])  # no open-world spawn

    def test_placed_at_the_entrance(self):
        data = {"creatures": {639: {"id": 639, "name": "Edwin VanCleef", "dungeon": 1581, "fac": None}},
                "spawns": {}, "dungeons": {1581: "The Deadmines"}, "entrances": {1581: (1436, 425, 717)}}
        self.assertEqual(world._place(639, data, {1436: "Westfall"}), (1436, 425, 717, "The Deadmines"))
        self.assertIsNone(world._place(639, data, {1429: "Elwynn Forest"}))  # entrance in a zone not in use
        self.assertIsNone(world._place(1, data, {1436: "Westfall"}))

    def test_not_farmable_inside(self):
        db = fresh_db("d.db")
        db.x("INSERT INTO dungeons VALUES (1581, 'The Deadmines', 1436, 425, 717)")
        db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank, dungeon) VALUES (639, 'Edwin VanCleef', 21, 21, 1, 1581)")
        data = bestiary.load(db)
        self.assertEqual(data["entrances"][1581], (1436, 425, 717))

        class V:
            def loot(self, drops, lv, kills_h=None, est=None):
                return [], 5000.0, 0.0

            def money(self, c, lv):
                return 100, True

            def money_basis(self, c):
                return "guess", 0

            def skin(self, nid, lv):
                return 0
        row = bestiary.entry(data["creatures"][639], data, V(), {"zones": {}}, {"faction": "horde"}, 21)
        self.assertEqual(row["kills_h"], 0)
        self.assertEqual(row["gold_h"], 0)
        self.assertEqual(row["limited_by"], "inside a dungeon")
        self.assertEqual(row["dungeon"], "The Deadmines")


class RuledOut(unittest.TestCase):
    def test_a_classic_rate_the_kills_rule_out(self):
        """An item its estimate has but 50+ recorded kills never dropped: left out when the estimate
        would have shown at least once with 99% odds; else kept, an assumption pulled toward none
        (6 Dec: a rate not verified is an assumption, never hidden)."""
        db = fresh_db("r.db")
        db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank, kills) VALUES (2376, 'Torn Fin Oracle', 30, 31, 0, 100)")
        db.many("INSERT INTO creature_drops VALUES (?,?,?,?,?,?)", [
            (2376, 774, 0.45, "db", None, None),     # 45% in classic, about 5% scaled, never in 100 kills: out
            (2376, 3818, 0.02, "db", None, None),    # 2% in classic, 1% scaled: none in 100 has 37% odds, kept
            (2376, 5500, 0.2, "rec", 11, 100),       # seen 11 times: verified, 11 of 100
        ])
        data = bestiary.load(db)
        cal = data["calibration"]
        self.assertEqual(data["ruled_out"], {(2376, 774): (cal[774] * 0.45, 100)})
        drops = {d[0]: d for d in data["drops"][2376]}
        self.assertEqual(sorted(drops), [3818, 5500])
        self.assertEqual(drops[5500][1:3], (11 / 100, "rec"))
        self.assertEqual(drops[3818][2:5], ("blend", 0, 100))
        self.assertAlmostEqual(drops[3818][1], bestiary.BLEND_KILLS * cal[3818] * 0.02 / (bestiary.BLEND_KILLS + 100))

    def test_few_kills_rule_out_nothing(self):
        db = fresh_db("r2.db")
        db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank, kills) VALUES (1, 'Rare Thing', 30, 30, 4, 19)")
        db.x("INSERT INTO creature_drops VALUES (1, 774, 0.45, 'db', NULL, NULL)")
        data = bestiary.load(db)
        self.assertFalse(data["ruled_out"])
        self.assertEqual([d[0] for d in data["drops"][1]], [774])


class SeenInGame(unittest.TestCase):
    def test_rank_and_level_fill_what_forever_db_lacks(self):
        db = fresh_db("f.db")
        db.many("INSERT INTO creatures (id, name, min_lv, max_lv, rank) VALUES (?,?,?,?,?)", [
            (200001, "Riverglade Stalker", None, None, None),  # forever-db knows neither
            (200002, "Known", 20, 21, 0),                       # forever-db's own stay
            (200003, "Not Seen", 30, 30, None)])                # shown as normal till seen
        db.many("INSERT INTO creature_facts VALUES (?,?,?,?,?)", [(200001, 1, 33, 34, 1), (200002, 4, 50, 50, 1)])
        c = bestiary.load(db)["creatures"]
        self.assertEqual((c[200001]["rank"], c[200001]["min"], c[200001]["max"]), (1, 33, 34))
        self.assertEqual((c[200002]["rank"], c[200002]["min"], c[200002]["max"]), (0, 20, 21))
        self.assertEqual(c[200003]["rank"], 0)
        conn = sqlite3.connect(db.path)
        self.addCleanup(conn.close)
        gaps = coverage.audit_creatures(conn).to_dict()["exceptions"]
        marks = gaps["no elite or rare mark in any source (the addon records it in game)"]["examples"]
        self.assertEqual(marks, [200003])  # 200001 was seen in game

    def test_creatures_with_no_3d_model(self):
        """The encyclopedia's creatures: a model shipped, noted in game or a classic look-alike's counts;
        the rest are a named gap. (A creature placed nowhere isn't in the encyclopedia.)"""
        db = fresh_db("m.db")
        db.many("INSERT INTO creatures (id, name, min_lv, max_lv, rank) VALUES (?,?,?,?,?)",
                [(n, f"Creature {n}", 30, 30, 0) for n in (200001, 200002, 200003, 200004)])
        db.many("INSERT INTO creature_spawns VALUES (?, 1429, 400, 300)", [(n,) for n in (200001, 200002, 200003)])
        db.x("INSERT INTO creature_models VALUES (200001, 6100, 1)")
        keep = staticdata._DISPLAYS, staticdata._LOOKALIKES
        staticdata._DISPLAYS, staticdata._LOOKALIKES = {2000: [4500]}, {200002: 7700}
        try:
            conn = sqlite3.connect(db.path)
            self.addCleanup(conn.close)
            rep = coverage.audit_creatures(conn).to_dict(examples=100)
        finally:
            staticdata._DISPLAYS, staticdata._LOOKALIKES = keep
        none = rep["exceptions"]["no 3D model in any source (the addon records it in game)"]
        self.assertIn(200003, none["examples"])
        self.assertFalse({2000, 200001, 200002, 200004} & set(none["examples"]))
        self.assertTrue(none["why"])
        models = next(n for n in rep["notes"] if "3D models of the encyclopedia's creatures" in n)["3D models of the encyclopedia's creatures"]
        self.assertEqual((models["shipped"], models["noted in game"], models["classic look-alike"]), (1, 1, 1))
        self.assertEqual(models["none"], none["n"])


class QuestsStartedByItems(unittest.TestCase):
    def test_objects_containers_and_quest_rewards_place_the_start(self):
        db = fresh_db("s.db")
        db.many("INSERT INTO quest_starters VALUES (?,?)", [(4098, 594), (9250, 2876), (6775, 1642), (18422, 7490)])
        db.x("INSERT INTO quest_items VALUES (4098, 'o', 2560, 0.25)")            # a bottle on the beach
        db.x("INSERT INTO objects VALUES (2560, 'Half-Buried Bottle')")
        db.many("INSERT INTO object_spawns VALUES (2560, 1434, ?, ?)", [(300, 700), (310, 720)])
        db.x("INSERT INTO container_loot VALUES (9276, 9250, 1.0, 'db', NULL, NULL)")  # in a footlocker...
        db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank, fac) VALUES (7856, 'Southsea Freebooter', 45, 46, 0, NULL)")
        db.x("INSERT INTO creature_drops VALUES (7856, 9276, 0.04, 'db', NULL, NULL)")   # ...pirates drop
        db.x("INSERT INTO creature_spawns VALUES (7856, 1446, 700, 200)")
        db.x("INSERT INTO quest_rewards VALUES (1641, 6775, 0)")                       # an earlier quest's reward
        db.x("INSERT INTO quest_info VALUES (1641, '[\"c6171\"]', NULL)")
        src = world.load_starter_sources(db)
        self.assertEqual(src[4098], [("o", 2560, 0.25)])
        self.assertEqual(src[9250], [("c", 7856, 0.04)])
        self.assertEqual(src[6775], [("q", 1641, 1.0)])
        self.assertNotIn(18422, src)  # the Head of Onyxia: no source says where it drops
        data = bestiary.load(db)
        zones = {1434: "Stranglethorn Vale", 1446: "Tanaris", 1429: "Elwynn Forest"}
        objs = {2560: ("Half-Buried Bottle", {1434: [(300, 700), (310, 720)]})}
        at = world.starter_place(4098, src[4098], data, zones, objects=objs.get)
        self.assertEqual((at["map"], at["x"], at["y"], at.get("npc")), (1434, 300, 700, None))
        self.assertEqual(at["name"], "Item #4098 (from Half-Buried Bottle)")
        at = world.starter_place(9250, src[9250], data, zones, lambda i: "Ship Schedule")
        self.assertEqual((at["npc"], at["zone"], at["name"]), (7856, "Tanaris", "Ship Schedule (from Southsea Freebooter)"))
        ender = {"npc": 6171, "name": "Duthorian Rall", "map": 1429, "x": 400, "y": 300, "zone": "Elwynn Forest"}
        at = world.starter_place(6775, src[6775], data, zones, ender_of={1641: ender}.get)
        self.assertEqual((at["npc"], at["map"], at["from"]), (6171, 1429, "Duthorian Rall"))
        self.assertIsNone(world.starter_place(6775, src[6775], data, zones))  # no way to tell who takes it back


class FirstStart(unittest.TestCase):
    def test_an_unsaved_profile_uses_the_bundled_houses(self):
        from unittest import mock
        from wowgold import config
        from wowgold.app import App
        tmp = Path(tempfile.mkdtemp(prefix="wowgold-first-"))
        with mock.patch.object(config, "DB_PATH", tmp / "db.sqlite"):
            app = App()
            self.assertEqual(app.profile("local")["ruleset"], config.PROFILE_DEFAULTS["ruleset"])  # nothing bundled
            app._unsaved = None
            # the history that came with the app: PvP houses (Alliance, Horde, Blackwater)
            app.db.many("INSERT INTO snapshots (region, house_id, ts) VALUES (?,?,?)",
                        [("us", 110, 1), ("us", 113, 1), ("us", 116, 1)])
            p = app.profile("local")
            self.assertEqual((p["region"], p["ruleset"]), ("us", 1))
            self.assertEqual(config.houses_for(p)["home"], 110)   # the Market shows it from the start
            self.assertEqual(app.active_profiles()[0]["ruleset"], 1)
            app.save_profile("local", {"gold": 50})             # saved once: it stays
            app.db.x("DELETE FROM snapshots")
            app._unsaved = None
            self.assertEqual(app.profile("local")["ruleset"], 1)
            app.save_profile("local", {"ruleset": 2})          # and you choose your own
            self.assertEqual(app.profile("local")["ruleset"], 2)


class FakeClient:
    """get_json / get_many like BlizzardClient, from a dict of answers (404 for the rest)."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def get_json(self, path, kind, **kw):
        self.asked.append((path, kind))
        qid = int(path.rsplit("/", 1)[1])
        if qid not in self.answers:
            raise ApiError(404, "not found")
        return self.answers[qid]

    def get_many(self, jobs, fn, workers=12, progress=None):
        out = {}
        for j in jobs:
            try:
                out[j] = fn(j)
            except Exception as e:  # noqa: BLE001
                out[j] = e
        return out


class QuestRewardsFromTheApi(unittest.TestCase):
    def test_quests_with_no_xp_get_the_apis(self):
        db = fresh_db("q.db")
        db.many("INSERT INTO quests (id, name, level, min_level, xp, money, givers) VALUES (?,?,?,?,?,?,?)", [
            (95646, "Horrors in the Highland", 31, 28, None, None, '["c2007"]'),
            (254, "Digging Through the Dirt", 35, 30, 0, None, "[]"),
            (99999, "Gone", 10, 8, None, None, "[]"),
        ])
        client = FakeClient({
            95646: {"rewards": {"experience": 6150, "money": {"value": 350},
                                "items": {"choice_of": [{"item": {"id": 271667}}], "items": [{"item": {"id": 2589}}]}}},
            254: {"rewards": {}},
        })
        self.assertEqual(staticdata.sync_quest_rewards(client, db), 3)
        asked = {p for p, _k in client.asked}
        self.assertNotIn("/data/wow/quest/3000", asked)  # forever-db has its XP: not asked
        qs = {q["id"]: q for q in world.load_quests(db)}
        self.assertEqual((qs[95646]["xp"], qs[95646]["money"]), (6150, 350))
        self.assertEqual(qs[254]["xp"], 0)          # the API agrees: none
        self.assertIsNone(qs[99999]["xp"])          # the API doesn't know it
        self.assertEqual(qs[3000]["xp"], 1200)      # forever-db's own stays
        rw = world.load_quest_rewards(db)
        self.assertEqual(sorted(rw[95646]), [(2589, False), (271667, True)])
        self.assertIn(271667, staticdata.referenced_item_ids(db))  # its names come from the API too
        # asked once: nothing again until a week has passed for the unknown one
        client.asked.clear()
        self.assertEqual(staticdata.sync_quest_rewards(client, db), 0)
        self.assertFalse(client.asked)


class CraftNames(unittest.TestCase):
    def test_a_craft_nobody_names_is_named_like_its_recipe(self):
        db = fresh_db("n.db")
        db.x("INSERT INTO items (id, name, source) VALUES (250326, 'Item #250326', 'missing')")  # the API: 404
        db.x("INSERT INTO recipes (id, profession_id, name, crafted_item, reagents) VALUES "
             "(54533, 171, 'Revealing Draught', 250326, '[]')")
        it = staticdata.load_items(db)[250326]
        self.assertEqual((it["name"], it["source"]), ("Revealing Draught", "recipe"))
        self.assertNotIn(250326, staticdata.load_item_facts(db, staticdata.load_items(db)))  # no price: read in game


class Audit(unittest.TestCase):
    def test_audit_on_the_fixture(self):
        db = fresh_db("a.db")
        items = staticdata.load_items(db)
        conn = sqlite3.connect(str(db.path))
        self.addCleanup(conn.close)
        rep = coverage.report(coverage.audit(conn, items))
        for cls in ("items", "creatures", "drops", "quests", "zones", "places", "pathing", "gathering", "professions"):
            self.assertIn(cls, rep)
            r = rep[cls]
            self.assertLessEqual(r["complete"], r["total"])
            for reason, g in r["exceptions"].items():
                self.assertTrue(g["why"], reason)  # every named exception says why
        # items only forever-db names have no vendor price until seen in game: a named exception
        self.assertIn("vendor price unknown until seen in game", rep["items"]["exceptions"])
        text = coverage.text(rep)
        self.assertIn("quests", text)
        json.dumps(rep)  # the --json report

    def test_the_tool_never_writes_the_database(self):
        db = fresh_db("w.db")
        before = Path(db.path).read_bytes()
        out = Path(tempfile.mkdtemp()) / "rep.json"
        res = subprocess.run([_sys.executable, str(ROOT / "tools" / "coverage.py"), "--db", str(db.path),
                              "--no-exports", "--json", str(out)], capture_output=True, text=True,
                             env=dict(_os.environ), timeout=300)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        self.assertEqual(Path(db.path).read_bytes(), before)
        self.assertIn("items", json.loads(out.read_text()))


if __name__ == "__main__":
    unittest.main()

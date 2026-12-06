"""Block I: what the addon learns in game and what ships with the app.

I2  without an API import the profile takes your character (name, faction, level, class, race,
    professions) from the addon, and follows the one you played last.
I3  the static pack of facts learned in game: made from a database copy without anything personal,
    merged at start when newer, shipped in every package and the update zip.
I5  where each recipe is learned (a trainer at a skill, a quest, with the profession, any of its recipe
    items, or not on Forever); the recipes you know, trainer and merchant lists read in game.
I7  creature loot recorded in game fills the creatures no source has loot for."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import gzip  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import sqlite3  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
import zipfile  # noqa: E402
from pathlib import Path  # noqa: E402

import fdb_fixture  # noqa: E402
from wowgold import addon, config, foreverdb, learned, staticdata  # noqa: E402
from wowgold.db import DB  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def tool(name):
    spec = importlib.util.spec_from_file_location(f"wowgold_tool_{name}", ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fresh_db():
    return DB(Path(tempfile.mkdtemp(prefix="wowgold-learned-")) / "w.db")


def creature(db, nid, name, lv=10):
    db.x("INSERT INTO creatures (id, name, min_lv, max_lv, rank, fac) VALUES (?,?,?,?,0,'H')", (nid, name, lv, lv))
    db.x("INSERT INTO creature_spawns VALUES (?, 1429, 500, 500)", (nid,))


class FakeApp:
    def __init__(self, db):
        self.db = db


class Loot(unittest.TestCase):
    """I7: corpses looted in game -> loot_seen -> the app's loot data (creature_drops, mobs)."""

    def setUp(self):
        self.db = fresh_db()
        creature(self.db, 1000, "Young Wolf")
        creature(self.db, 2000, "Defias Thug")
        creature(self.db, 3000, "Forever's Own Beast", 40)
        # forever-db has loot for the thug: that stays as it is
        self.db.x("INSERT INTO creature_drops VALUES (2000, 2589, 0.6, 'rec', 12, 20)")

    def test_import_fills_creatures_without_loot(self):
        saved = {"loot": {1000: {"k": 4, "i": {2589: 2, 2770: 1}}, 2000: {"k": 3, "i": {2589: 3}},
                          3000: {"k": 2}, 4000: {"k": 5, "i": {2589: 1}},  # 3000: money only; 4000: unknown creature
                          "bad": {"k": 1}, 5000: {"k": 0, "i": {2589: 1}}}}
        out = learned.import_saved(FakeApp(self.db), saved, 1000)
        self.assertEqual(out["loot"], 1)  # only the wolf: the thug has forever-db loot, 3000 dropped only money
        rows = sorted(tuple(r) for r in self.db.q("SELECT item_id, chance, src, n, kills FROM creature_drops "
                                                   "WHERE npc_id=1000"))
        self.assertEqual(rows, [(2589, 0.5, "own", 2, 4), (2770, 0.25, "own", 1, 4)])
        self.assertEqual(self.db.scalar("SELECT kills FROM mobs WHERE id=1000"), 4)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM mob_spawns WHERE npc_id=1000"), 1)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM creature_drops WHERE npc_id=2000"), 1)  # untouched
        self.assertEqual(self.db.scalar("SELECT src FROM creature_drops WHERE npc_id=2000"), "rec")
        # the addon keeps counting: bigger totals replace the old ones, and the rows are rebuilt, not doubled
        learned.import_saved(FakeApp(self.db), {"loot": {1000: {"k": 8, "i": {2589: 4, 2770: 1}}}}, 2000)
        self.assertEqual(self.db.scalar("SELECT chance FROM creature_drops WHERE npc_id=1000 AND item_id=2589"), 0.5)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM creature_drops WHERE npc_id=1000"), 2)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM mobs WHERE id=1000"), 1)
        # a fresh SavedVariables (smaller counts) doesn't throw the records away
        learned.import_saved(FakeApp(self.db), {"loot": {1000: {"k": 1, "i": {2589: 1}}}}, 3000)
        self.assertEqual(self.db.scalar("SELECT kills FROM creature_drops WHERE npc_id=1000 AND item_id=2589"), 8)

    def test_forever_db_download_keeps_own_loot(self):
        learned.import_saved(FakeApp(self.db), {"loot": {1000: {"k": 4, "i": {2589: 2}}}}, 1000)
        foreverdb.store(self.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))  # wipes creature_drops
        # the fixture's Young Wolf (1000) has no loot in forever-db: the addon's comes back
        self.assertEqual(self.db.scalar("SELECT src FROM creature_drops WHERE npc_id=1000"), "own")
        self.assertEqual(self.db.scalar("SELECT kills FROM mobs WHERE id=1000"), 4)

    def test_trainer_and_merchant_lists(self):
        self.db.x("INSERT INTO professions (id, name) VALUES (186, 'Mining')")
        saved = {"trainers": {2008: {"ts": 50, "s": [["Smelt Silver", "Mining", 100, 500, 2842],
                                                     ["Journeyman Mining", "", 0, 500, 0], ["", "Mining", 1, 1, 1]]}},
                 "vendors": {2007: {"ts": 60, "i": [[159, 25, 1, -1], [2320, 10, 1, 5], [0, 1, 1, -1]]}}}
        out = learned.import_saved(FakeApp(self.db), saved, 1000)
        self.assertEqual((out["trainers"], out["vendors"]), (2, 2))
        self.assertEqual(tuple(self.db.one("SELECT profession_id, skill, cost, item_id, ts FROM trainer_services "
                                           "WHERE name='Smelt Silver'")), (186, 100, 500, 2842, 50))
        self.assertEqual(tuple(self.db.one("SELECT profession_id, item_id FROM trainer_services "
                                           "WHERE name='Journeyman Mining'")), (None, None))
        self.assertEqual(sorted(tuple(r) for r in self.db.q("SELECT item_id, price, stack, limited FROM vendor_seen")),
                         [(159, 25, 1, 0), (2320, 10, 1, 1)])


class Pack(unittest.TestCase):
    """I3: the pack: game facts only, merged when newer, your own records kept."""

    def source(self):
        db = fresh_db()
        creature(db, 1000, "Young Wolf")
        db.x("INSERT INTO items (id, name, quality, sell_price, binding, source) VALUES "
             "(900500, 'Forever Trinket', 'RARE', 1234, 'ON_EQUIP', 'addon')")
        db.x("INSERT INTO items (id, name, source) VALUES (2589, 'Linen Cloth', 'api')")  # not the addon's: not packed
        db.x("INSERT INTO creature_facts VALUES (3000, 1, 40, 42, 1700000000)")
        db.x("INSERT INTO mob_spells VALUES (3000, 'Fireball', 3, 1700000000)")
        db.x("INSERT INTO professions (id, name) VALUES (186, 'Mining')")
        learned.import_saved(FakeApp(db), {"loot": {1000: {"k": 4, "i": {2589: 2}}},
                                           "trainers": {2008: {"ts": 1700000001, "s": [["Smelt Silver", "Mining", 100, 500, 2842]]}},
                                           "vendors": {2007: {"ts": 1700000002, "i": [[159, 25, 1, -1]]}}}, 1000)
        # personal things that must never reach the pack
        db.x("INSERT INTO profiles (user, data) VALUES ('local', ?)",(json.dumps({"character": {"name": "Secretname"}}),))
        db.kv_set("addon", {"wow_dir": "/home/someone/wow"})
        return db

    def test_make_write_read_merge(self):
        src = self.source()
        conn = sqlite3.connect(Path(src.path).resolve().as_uri() + "?mode=ro", uri=True)
        pack = learned.make_pack(conn)
        conn.close()
        self.assertEqual(pack["items"], [[900500, "Forever Trinket", "RARE", 1234, "ON_EQUIP"]])
        self.assertEqual(pack["creature_facts"], [[3000, 1, 40, 42]])
        self.assertEqual(pack["mob_spells"], [[3000, "Fireball", 3]])
        self.assertEqual(pack["loot"], [[1000, 4, [[2589, 2]]]])
        self.assertEqual(pack["trainers"], [[2008, 186, "Smelt Silver", 100, 500, 2842]])
        self.assertEqual(pack["vendors"], [[2007, 159, 25, 1, 0]])
        text = json.dumps(pack)
        for personal in ("Secretname", "someone", "1700000001", "1700000002", "1700000000"):
            self.assertNotIn(personal, text)
        path = Path(tempfile.mkdtemp()) / "learned.json.gz"
        size = learned.write_pack(pack, path)
        self.assertEqual(size, path.stat().st_size)
        self.assertEqual(learned.read_pack(path), pack)
        # a new install: everything arrives, and the wolf gets its loot
        db = fresh_db()
        creature(db, 1000, "Young Wolf")
        out = learned.merge_pack(db, path)
        self.assertEqual((out["items"], out["loot"], out["trainers"], out["vendors"], out["loot_filled"]), (1, 1, 1, 1, 1))
        self.assertEqual(db.scalar("SELECT name FROM items WHERE id=900500"), "Forever Trinket")
        self.assertEqual(db.scalar("SELECT src FROM creature_drops WHERE npc_id=1000"), "own")
        self.assertEqual(db.scalar("SELECT ts FROM trainer_services"), 0)
        self.assertIsNone(learned.merge_pack(db, path))  # the same pack again: nothing to do
        # your own records stay: a trainer list you read, a creature you looted more often
        db.x("UPDATE trainer_services SET skill=110, ts=99")
        learned.import_saved(FakeApp(db), {"loot": {1000: {"k": 9, "i": {2589: 9}}}}, 1000)
        newer = dict(pack, made=pack["made"] + 10)
        learned.write_pack(newer, path)
        learned.merge_pack(db, path)
        self.assertEqual(db.scalar("SELECT skill FROM trainer_services"), 110)
        self.assertEqual(db.scalar("SELECT kills FROM creature_drops WHERE npc_id=1000"), 9)
        self.assertIsNone(learned.read_pack(Path(tempfile.mkdtemp()) / "none.gz"))

    def test_build_tool_refuses_the_live_database_and_builds_from_a_copy(self):
        src = self.source()
        out = Path(tempfile.mkdtemp()) / "pack.json.gz"
        pack, size = tool("build_learned_pack").build(src.path, out)
        self.assertTrue(size > 0 and out.exists())
        self.assertEqual(json.loads(gzip.decompress(out.read_bytes()))["v"], learned.PACK_VERSION)
        self.assertEqual(len(pack["loot"]), 1)

    def test_the_app_merges_the_pack_at_start(self):
        from wowgold import app as appmod
        path = Path(tempfile.mkdtemp()) / "learned.json.gz"
        learned.write_pack({"v": learned.PACK_VERSION, "made": 1234, "items": [], "creature_facts": [[7, 1, 5, 6]],
                            "mob_spells": [], "loot": [], "trainers": [], "vendors": []}, path)
        keep = (config.DB_PATH, os.environ.get("WOWGOLD_LEARNED_PACK"))
        config.DB_PATH = Path(tempfile.mkdtemp()) / "start.db"
        os.environ["WOWGOLD_LEARNED_PACK"] = str(path)
        try:
            a = appmod.App()
            self.assertEqual(a.db.scalar("SELECT max_lv FROM creature_facts WHERE npc_id=7"), 6)
            self.assertEqual(a.db.kv_get("learned_pack")["made"], 1234)
        finally:
            config.DB_PATH = keep[0]
            if keep[1] is None:
                os.environ.pop("WOWGOLD_LEARNED_PACK", None)
            else:
                os.environ["WOWGOLD_LEARNED_PACK"] = keep[1]
        # tests never merge the shipped pack by themselves
        config.DB_PATH = Path(tempfile.mkdtemp()) / "start2.db"
        try:
            self.assertIsNone(appmod.App().db.kv_get("learned_pack"))
        finally:
            config.DB_PATH = keep[0]

    def test_shipped_with_the_app_and_the_update(self):
        if str(ROOT / "tools") not in _sys.path:
            _sys.path.insert(0, str(ROOT / "tools"))
        import build_portable
        rels = {rel for _src, rel in build_portable.app_files()}
        self.assertTrue({"wowgold/recipe_learn.json", "wowgold/learned.json.gz", "wowgold/learned.py"} <= rels)
        self.assertIsNotNone(learned.read_pack())  # the shipped pack reads
        self.assertTrue(staticdata.recipe_learn_table().get("trainer"))
        out = Path(tempfile.mkdtemp())
        names = zipfile.ZipFile(build_portable.build_update(out)).namelist()
        for need in ("wowgold/recipe_learn.json", "wowgold/learned.json.gz"):
            self.assertIn(f"{build_portable.TOP}/{need}", names)


class Recipes(unittest.TestCase):
    """I5: where each recipe is learned, the exact skill, every recipe item, not on Forever."""

    def setUp(self):
        self.keep = staticdata._LEARN
        staticdata._LEARN = {"made": "2026-12-05", "trainer": {"5001": 125, "5006": 150}, "quest": {"5002": 200},
                             "auto": [5003]}
        db = self.db = fresh_db()
        db.x("INSERT INTO professions (id, name) VALUES (164, 'Blacksmithing')")
        recipes = [(1, "Trainer Recipe"), (2, "Quest Recipe"), (3, "Basic Recipe"), (4, "Item Recipe"),
                   (5, "Gone Recipe"), (6, "Forever Trainer Recipe"), (7, "Unknown Recipe")]
        for rid, name in recipes:
            db.x("INSERT INTO recipes (id, profession_id, name, reagents) VALUES (?, 164, ?, '[]')", (rid, name))
            db.x("INSERT INTO skill_thresholds VALUES (?, 164, ?, 1, 175, 200)", (rid, 5000 + rid))
        db.x("INSERT INTO recipe_meta (recipe_id, teach_item, teach_items) VALUES (4, 9001, '[9001, 9002]')")
        db.x("INSERT INTO recipe_meta (recipe_id, teach_item, teach_items) VALUES (5, 9003, '[9003]')")
        for iid in (9002, 2589):
            db.x("INSERT INTO client_items (id, name) VALUES (?, 'x')", (iid,))  # 9001 and 9003: not in the client
        # a recipe item that needs Blacksmithing 165, one with no skill (0), and one for a trainer recipe
        db.x("INSERT INTO recipes (id, profession_id, name, reagents) VALUES (8, 164, 'Ranked Item Recipe', '[]')")
        db.x("INSERT INTO skill_thresholds VALUES (8, 164, 5008, 1, 175, 200)")
        db.x("INSERT INTO recipe_meta (recipe_id, teach_item, teach_items) VALUES (8, 9004, '[9004, 9005]')")
        db.x("INSERT INTO client_items (id, name, skill_rank) VALUES (9004, 'x', 0), (9005, 'x', 165)")
        db.x("INSERT INTO recipe_meta (recipe_id, teach_item, teach_items) VALUES (1, 9006, '[9006]')")
        db.x("INSERT INTO client_items (id, name, skill_rank) VALUES (9006, 'x', 90)")
        creature(db, 77, "Pip Quickwit")
        db.x("INSERT INTO vendor_seen VALUES (77, 9002, 5000, 1, 0, 10)")      # seen at a merchant in game
        db.x("INSERT INTO trainer_services VALUES (88, 164, 'Forever Trainer Recipe', 140, 900, 0, 10)")

    def tearDown(self):
        staticdata._LEARN = self.keep

    def test_learn_info(self):
        info = staticdata.learn_info(self.db)
        # D6: the Forever client (here its recipe item, needing 90) before classic's trainer (125)
        self.assertEqual((info[1]["how"], info[1]["skill"], info[1]["src"], info[1]["exact"]), ("trainer", 90, "item", True))
        # classic's quest at 200, only up to Forever's yellow (175): an estimate
        self.assertEqual((info[2]["how"], info[2]["skill"], info[2]["src"], info[2]["exact"]), ("quest", 175, "cmangos", False))
        self.assertEqual((info[3]["how"], info[3]["skill"], info[3]["src"]), ("auto", 1, "client"))
        # every recipe item counts, not only the first: 9001 isn't on Forever, 9002 is (and a merchant sells it)
        self.assertEqual((info[4]["how"], info[4]["item"], info[4]["items"], info[4]["where"]),
                         ("item", 9002, [9002], "Sold by Pip Quickwit"))
        self.assertEqual(info[5]["how"], "missing")
        self.assertEqual((info[6]["how"], info[6]["skill"], info[6]["src"]), ("trainer", 140, "game"))  # in game wins
        self.assertIsNone(info[7]["how"])
        # an item recipe with no exact skill: the recipe item's own required skill (a trainer's still wins)
        self.assertEqual((info[8]["how"], info[8]["skill"], info[8]["src"]), ("item", 165, "item"))
        self.assertEqual((info[4]["skill"], info[1]["skill"]), (None, 90))
        words = {rid: staticdata.learn_text(i) for rid, i in info.items()}
        self.assertEqual(words, {1: "From a trainer at 90", 2: "From a quest at ~175", 3: "Learned with the profession",
                                 4: None, 5: "Not on Forever", 6: "From a trainer at 140", 7: None, 8: None})
        # the exact skill replaces the estimate (yellow - 25) where it's known
        th = staticdata.load_thresholds(self.db, info)
        self.assertEqual(staticdata.estimated_required_skill(th[1]), 90)
        self.assertEqual(staticdata.estimated_required_skill(th[3]), 1)
        self.assertEqual(staticdata.estimated_required_skill(th[4]), 150)  # an item with no skill: the estimate
        self.assertEqual(staticdata.estimated_required_skill(th[8]), 165)  # the recipe item's own skill
        meta = staticdata.load_recipe_meta(self.db, info)
        self.assertEqual((meta[4]["teach_items"], meta[1]["learn"]["how"]), ([9001, 9002], "trainer"))

    def test_required_skill_one_rule(self):
        """D6: the game's trainer lists, then the Forever client, then classic only up to Forever's yellow."""
        rs = staticdata.required_skill
        self.assertEqual(rs(140, False, 90, 120, 125, 175, in_game=True), {"skill": 140, "src": "game", "exact": True})
        self.assertEqual(rs(0, False, None, None, None, 175, in_game=True)["skill"], 1)  # a trainer teaching it at 0
        self.assertEqual(rs(None, True, 90, 120, 125, 175), {"skill": 1, "src": "client", "exact": True})
        self.assertEqual(rs(None, False, 90, 120, 125, 175), {"skill": 90, "src": "item", "exact": True})
        # the client's minimum rank, never above the recipe's yellow (Heavy Sharpening Stone: 125, above even its grey)
        self.assertEqual(rs(None, False, None, 125, 125, 100), {"skill": 100, "src": "client", "exact": False})
        self.assertEqual(rs(None, False, None, 95, 125, 100), {"skill": 95, "src": "client", "exact": False})
        # classic, only up to Forever's yellow (Heavy Bronze Mace: classic 130)
        self.assertEqual(rs(None, False, None, 1, 130, 110), {"skill": 110, "src": "cmangos", "exact": False})
        self.assertEqual(rs(None, False, None, 1, 100, 110), {"skill": 100, "src": "cmangos", "exact": False})
        self.assertEqual(rs(None, False, None, None, 130, None)["skill"], 130)  # no colours known: classic's
        self.assertIsNone(rs(None, False, None, 1, None, 110)["skill"])  # nothing: estimated from the colours
        # the client's minimum rank is capped the same way when it's the estimate's basis
        self.assertEqual(staticdata.estimated_required_skill((125, 100, 115, 164)), 100)

    def test_item_sources_rare_drops_and_chests(self):
        self.db.x("INSERT INTO objects (id, name) VALUES (5, 'Battered Chest')")
        self.db.x("INSERT INTO recipe_sources VALUES (9100, 'c', 77, 0.003)")
        self.db.x("INSERT INTO recipe_sources VALUES (9101, 'o', 5, 0.2)")
        where = staticdata.item_sources(self.db, {9100, 9101, 9102})
        self.assertEqual(where, {9100: "Drops from Pip Quickwit (0.3%)", 9101: "In a Battered Chest"})

    def test_item_sources_your_faction_and_how_sure_a_drop_is(self):
        """PvP: a merchant of the other faction won't trade with you, so isn't where to get it. A drop
        is its likeliest creature as Enemies has it, with the bestiary's label (verified / assumption)."""
        self.assertEqual(staticdata.item_sources(self.db, {9002}, faction="horde"), {9002: "Sold by Pip Quickwit"})
        self.assertEqual(staticdata.item_sources(self.db, {9002}, faction="alliance"), {})
        self.db.x("INSERT INTO vendor_items (npc_id, item_id) VALUES (77, 9002)")
        self.assertEqual(staticdata.item_sources(self.db, {9002}, faction="alliance"), {})  # (not "Sold by a merchant")
        drops = {9002: [(0.25, 77, True, None)]}
        self.assertEqual(staticdata.item_sources(self.db, {9002}, "alliance", drops),
                         {9002: "Drops from Pip Quickwit (25.0%, verified)"})
        self.assertEqual(staticdata.item_sources(self.db, {9002}, "alliance", {9002: [(0.003, 77, False, None)]}),
                         {9002: "Drops from Pip Quickwit (0.30%, assumption)"})
        self.assertEqual(staticdata.learn_info(self.db, "alliance", drops)[4]["where"],
                         "Drops from Pip Quickwit (25.0%, verified)")
        self.assertEqual(staticdata.learn_info(self.db)[4]["where"], "Sold by Pip Quickwit")  # (no faction: as before)

    def test_a_world_drop_is_one_in_the_learn_note_as_in_drops_in(self):
        """One source per fact: an item any creature from a level up can drop is a world drop in the
        learn note, as Drops in says it (staticdata.world_drop_text), not one creature's rate; a
        merchant who trades with you still comes first."""
        drops = {9002: [(0.011, 77, False, None)]}
        self.db.x("INSERT INTO world_drops (item_id, min_level) VALUES (9002, 5)")
        self.assertEqual(staticdata.item_sources(self.db, {9002}, "alliance", drops), {9002: "World drop, level 5+"})
        self.assertEqual(staticdata.learn_info(self.db, "alliance", drops)[4]["where"], "World drop, level 5+")
        self.assertEqual(staticdata.item_sources(self.db, {9002}, "horde", drops), {9002: "Sold by Pip Quickwit"})
        self.db.x("UPDATE world_drops SET min_level = NULL")  # (no level: Drops in lists the creatures)
        self.assertEqual(staticdata.item_sources(self.db, {9002}, "alliance", drops),
                         {9002: "Drops from Pip Quickwit (1.1%, assumption)"})

    def test_known_recipes_from_the_profession_window(self):
        known = addon.known_recipes(self.db, {164: [5001, 5004, 99999, "x"], 0: [5002]})
        self.assertEqual(known, {164: [1, 2, 4]})
        self.assertEqual(addon.known_recipes(self.db, None), {})

    def test_recipe_learn_tool(self):
        mod = tool("build_recipe_learn")
        dump = {
            "npc_trainer": (["entry", "spell", "reqskillvalue"], [["1", "20001", "125"], ["2", "5003", "0"]]),
            "npc_trainer_template": (["entry", "spell", "reqskillvalue"], [["9", "5009", "40"]]),
            "spell_template": (["Id", "Effect1", "EffectTriggerSpell1", "Effect2", "EffectTriggerSpell2", "Effect3",
                                "EffectTriggerSpell3"], [["20001", "36", "5001", "0", "0", "0", "0"]]),
            "quest_template": (["entry", "RewSpell", "RewSpellCast", "RequiredSkillValue"], [["7", "0", "5002", "200"]]),
        }
        sla = {"5001": [[164, 0, 0, 0, 0]], "5002": [[164, 0, 0, 0, 0]], "5003": [[164, 0, 0, 0, 1]],
               "5004": [[164, 0, 0, 0, 1]], "5009": [[999, 0, 0, 0, 0]]}  # 5009: not a profession recipe
        out = mod.build(dump, {"sla": sla})
        self.assertEqual(out, {"trainer": {"5001": 125, "5003": 1}, "quest": {"5002": 200}, "auto": [5004]})
        # the shipped table: built from cMaNGOS classic-db and the client, with its sources named
        shipped = json.loads((ROOT / "wowgold" / "recipe_learn.json").read_text())
        self.assertIn("cMaNGOS", shipped["sources"]["cmangos"])
        self.assertGreater(len(shipped["trainer"]), 400)


class RecipeSources(unittest.TestCase):
    """I5: rare recipe drops (under the drop table's cut-off) and chests are kept for recipe items."""

    def test_extract(self):
        t = foreverdb.tables(fdb_fixture.raw())
        t["item"]["900100"] = ["Pattern: Rare Thing", 2, None, 20, 9, 0, 0, 1, None]
        t["drop"]["900100"] = [[2000, 30], [2001, 4000], [999999, 10]]  # rare / common (in creature_drops) / no spot
        t.setdefault("odrop", {})["900100"] = [[1731, 2500]]
        t["item"]["900101"] = ["Formula: Only Rare", 2, None, 20, 9, 0, 0, 1, None]
        t["drop"]["900101"] = [[2000, 30]]
        t["drop"]["2770"] = [[2000, 30]]  # not a recipe item: left to the drop table's rules
        rows, objs = foreverdb.extract_recipe_sources(t)
        self.assertEqual(sorted(rows), [(900010, "c", 2000, 0.003),  # (the fixture's rare drop and chests)
                                        (900010, "o", 2843, 0.03), (900010, "o", 2844, 0.03),
                                        (900010, "o", 2845, 0.03), (900100, "c", 2000, 0.003),
                                        (900100, "o", 1731, 0.25), (900101, "c", 2000, 0.003)])
        self.assertEqual(objs, {1731, 2843, 2844, 2845})
        db = fresh_db()
        foreverdb.store(db, foreverdb.extract(t))
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM recipe_sources WHERE item_id=900100"), 2)
        where = staticdata.item_sources(db, {900100, 900101})
        self.assertEqual(where, {900100: "Drops from Harvest Golem (40.0%)",  # the likeliest source first
                                 900101: "Drops from Defias Thug (0.3%)"})    # under the cut-off, still a source


class Keyless(unittest.TestCase):
    """I2: no API key: the addon fills in your character."""

    def setUp(self):
        from wowgold import app as appmod
        self.tmp = Path(tempfile.mkdtemp(prefix="wowgold-keyless-"))
        self.keep = (config.DB_PATH, os.environ.get("WOWGOLD_WOW_DIR"))
        config.DB_PATH = self.tmp / "keyless.db"
        os.environ["WOWGOLD_WOW_DIR"] = str(self.tmp / "wow")
        self.sv = self.tmp / "wow" / "WTF" / "Account" / "1#1" / "SavedVariables"
        self.sv.mkdir(parents=True)
        self.app = appmod.App()

    def tearDown(self):
        config.DB_PATH = self.keep[0]
        if self.keep[1] is None:
            os.environ.pop("WOWGOLD_WOW_DIR", None)
        else:
            os.environ["WOWGOLD_WOW_DIR"] = self.keep[1]

    def write(self, chars):
        body = ", ".join(
            '["%s-Doomlet"] = {name = "%s", surname = "Doomlet", faction = "%s", level = %d, class = %d, race = %d, '
            'seen = %d, profs = {%s}}' % (c[0], c[0], c[1], c[2], c[3], c[4], c[5], ", ".join(
                "{id = %d, name = \"x\", skill = %d, max = 150}" % p for p in c[6])) for c in chars)
        (self.sv / "WoWGoldFinder.lua").write_text("WoWGoldFinderDB = {chars = {%s}}\n" % body)

    def test_the_character_you_play(self):
        now = int(time.time())
        self.write([("Oldtimer", "Alliance", 20, 1, 1, now - 5000, [(186, 60)]),
                    ("Grimtusk", "Horde", 33, 8, 2, now - 10, [(186, 120), (164, 80), (171, 1)])])
        summary = addon.import_saved(self.app, "local", force=True)
        self.assertEqual(summary["character"], "Grimtusk-Doomlet")
        p = self.app.profile("local")
        c = p["character"]
        self.assertEqual((c["name"], c["level"], c["class_id"], c["race_id"], c["faction"]), ("Grimtusk", 33, 8, 2, "horde"))
        self.assertEqual(p["faction"], "horde")
        self.assertEqual({x["id"]: x["skill"] for x in p["professions"]}, {186: 120, 164: 80, 171: 1})
        self.assertIsNone(c.get("imported_at"))
        self.assertEqual(self.app.xp_state(p)["level"], 33)  # the Farming tab's level, not 1
        # you log on to another character: the profile follows
        self.write([("Oldtimer", "Alliance", 21, 1, 1, now + 50, [(186, 70)]),
                    ("Grimtusk", "Horde", 33, 8, 2, now - 10, [(186, 120)])])
        addon.import_saved(self.app, "local", force=True)
        p = self.app.profile("local")
        self.assertEqual((p["character"]["name"], p["character"]["level"], p["faction"]), ("Oldtimer", 21, "alliance"))
        self.assertEqual((p["character"]["class_id"], p["character"]["race_id"]), (1, 1))
        self.assertEqual(p["professions"], [{"id": 186, "skill": 70}])  # not the other character's

    def test_an_imported_character_stays(self):
        now = int(time.time())
        p = self.app.profile("local")
        self.app.save_profile("local", dict(p, faction="alliance", character={
            "name": "Oldtimer", "surname": "Doomlet", "level": 20, "imported_at": now - 100, "professions": [186]}))
        self.write([("Oldtimer", "Alliance", 22, 1, 1, now - 5, [(186, 75)]),
                    ("Grimtusk", "Horde", 33, 8, 2, now, [(186, 120)])])
        addon.import_saved(self.app, "local", force=True)
        p = self.app.profile("local")
        self.assertEqual((p["character"]["name"], p["character"]["level"], p["faction"]), ("Oldtimer", 22, "alliance"))
        self.assertTrue(p["character"]["imported_at"])


if __name__ == "__main__":
    unittest.main()

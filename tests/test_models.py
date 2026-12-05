"""Creature 3D models (build plan L): the shipped display-ID table (tools/build_creature_displays.py,
cMaNGOS classic-db checked against the WoW: Forever client) and what reaches the addon."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import contextlib  # noqa: E402
import gzip  # noqa: E402
import importlib.util  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

from wowgold import addon, config, db, staticdata  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("wowgold_build_creature_displays", ROOT / "tools" / "build_creature_displays.py")
builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(builder)

# a cMaNGOS-style dump: the columns the builder reads, one creature per kind of row
DUMP = """-- MySQL dump
CREATE TABLE `creature_template` (
  `Entry` mediumint unsigned NOT NULL DEFAULT '0',
  `Name` char(100) NOT NULL DEFAULT '',
  `ModelId1` mediumint unsigned NOT NULL DEFAULT '0',
  `ModelId2` mediumint unsigned NOT NULL DEFAULT '0',
  `ModelId3` mediumint unsigned NOT NULL DEFAULT '0',
  `ModelId4` mediumint unsigned NOT NULL DEFAULT '0',
  PRIMARY KEY (`Entry`)
) ENGINE=MyISAM;
INSERT INTO `creature_template` VALUES (100,'Kobold, the (Vermin)',500,0,0,0),(101,'Twin',600,601,600,0),\
(102,'Gone',900,0,0,0),(103,'Half Gone',900,700,0,0),(104,'Nothing',0,0,0,0),(105,'Twin',600,0,0,0),\
(106,'Murloc',500,0,0,0),(107,'Murloc',700,0,0,0),(108,'Gnoll\\'s Pup',601,0,0,0),(109,'Unseen',900,0,0,0);
CREATE TABLE `npc_vendor` (
  `entry` mediumint unsigned NOT NULL DEFAULT '0'
) ENGINE=MyISAM;
INSERT INTO `npc_vendor` VALUES (1);
"""
# the client's CreatureDisplayInfo: 900 isn't in it
CDI = "ID,ModelID,SoundID\n500,1,0\n600,2,0\n601,3,0\n700,4,0\n"
# forever-db's creatures: WoW: Forever's own (from 200000) named like classic ones, and a classic one
FDB = {"npc": {"105": ["Twin", None, 1, 1, 0], "200000": ["Twin", None, 1, 1, 0],
               "200001": ["Murloc", None, 1, 1, 0], "200002": ["Gnoll's Pup", "Pet", 1, 1, 0],
               "200003": ["Unseen", None, 1, 1, 0], "200004": ["Somebody New", None, 1, 1, 0],
               "200005": ["Kobold, the (Vermin)", None, 1, 1, 0]}}


class BuilderTest(unittest.TestCase):
    def test_table_from_a_dump_and_the_client(self):
        """Only display IDs the client has, each once, in classic-db's order; a creature with none
        left out; one ID as a number, several as a list."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "dump.sql.gz").write_bytes(gzip.compress(DUMP.encode()))
            (d / "cdi.csv").write_text(CDI)
            (d / "fdb.json.gz").write_bytes(gzip.compress(json.dumps(FDB, separators=(",", ":")).encode()))
            out = d / "out.json.gz"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(builder.main(["--dump", str(d / "dump.sql.gz"), "--displays", str(d / "cdi.csv"),
                                               "--build", "1.60.1.71309", "--fdb", str(d / "fdb.json.gz"),
                                               "--out", str(out)]), 0)
            data = json.loads(gzip.decompress(out.read_bytes()))
        self.assertEqual(data["displays"], {"100": 500, "101": [600, 601], "103": 700, "105": 600, "106": 500,
                                            "107": 700, "108": 601})
        # look-alikes: only WoW: Forever's own, named like classic creatures that all start with the same
        # model (both Twins start with 600; the two Murlocs differ; Unseen has none the client has)
        self.assertEqual(data["lookalikes"], {"200000": 600, "200002": 601, "200005": 500})
        self.assertEqual(data["client"], "1.60.1.71309")
        self.assertIn("classic-db", data["source"])
        self.assertIn("GPL-3.0", data["_about"])

    def test_dropped_ids_are_counted(self):
        tables = builder.read_tables(DUMP.splitlines(), ("creature_template",))
        found, dropped = builder.displays(tables, builder.valid_ids(CDI))
        self.assertEqual(dropped, {900})
        self.assertNotIn(104, found)

    def test_loader_reads_the_table_and_survives_a_broken_file(self):
        keep_path, keep, keep_alike = config.CREATURE_DISPLAYS_PATH, staticdata._DISPLAYS, staticdata._LOOKALIKES
        try:
            with tempfile.TemporaryDirectory() as d:
                f = Path(d) / "t.json.gz"
                f.write_bytes(gzip.compress(json.dumps({"displays": {"7": 70, "8": [80, 81]},
                                                        "lookalikes": {"200001": 70}}).encode()))
                config.CREATURE_DISPLAYS_PATH, staticdata._DISPLAYS, staticdata._LOOKALIKES = f, None, None
                self.assertEqual(staticdata.creature_displays(), {7: [70], 8: [80, 81]})
                self.assertEqual(staticdata.creature_lookalikes(), {200001: 70})
                f.write_bytes(gzip.compress(json.dumps({"displays": {"7": 70}}).encode()))  # (an older table)
                staticdata._DISPLAYS, staticdata._LOOKALIKES = None, None
                self.assertEqual((staticdata.creature_lookalikes(), staticdata.creature_displays()), ({}, {7: [70]}))
                f.write_bytes(b"not gzip")
                staticdata._DISPLAYS, staticdata._LOOKALIKES = None, None
                self.assertEqual((staticdata.creature_displays(), staticdata.creature_lookalikes()), ({}, {}))
                config.CREATURE_DISPLAYS_PATH, staticdata._DISPLAYS = Path(d) / "missing.json.gz", None
                self.assertEqual(staticdata.creature_displays(), {})
        finally:
            config.CREATURE_DISPLAYS_PATH, staticdata._DISPLAYS, staticdata._LOOKALIKES = keep_path, keep, keep_alike


class ShippedTableTest(unittest.TestCase):
    def test_the_shipped_table(self):
        """Prebuilt and small: every classic creature's model, checked against the Forever client."""
        path = config.CREATURE_DISPLAYS_PATH
        self.assertTrue(path.exists(), "wowgold/creature_displays.json.gz ships with the app")
        self.assertLess(path.stat().st_size, 100_000)
        data = json.loads(gzip.decompress(path.read_bytes()))
        self.assertIn("classic-db", data["source"])
        self.assertTrue(data["client"].startswith("1."))
        keep, keep_alike = staticdata._DISPLAYS, staticdata._LOOKALIKES
        staticdata._DISPLAYS, staticdata._LOOKALIKES = None, None
        try:
            table, alike = staticdata.creature_displays(), staticdata.creature_lookalikes()
        finally:
            staticdata._DISPLAYS, staticdata._LOOKALIKES = keep, keep_alike
        self.assertGreater(len(table), 10_000)
        for npc, ids in table.items():
            self.assertTrue(0 < npc < config.FOREVER_CREATURES, npc)  # (Forever's own creatures are learned in game)
            self.assertTrue(ids and all(isinstance(i, int) and i > 0 for i in ids), npc)
            self.assertEqual(len(ids), len(set(ids)), npc)
        # the look-alikes: Forever's own creatures only, each a model some classic creature has
        self.assertGreater(len(alike), 100)
        shipped = {i for ids in table.values() for i in ids}
        for npc, d in alike.items():
            self.assertTrue(npc >= config.FOREVER_CREATURES and d in shipped, npc)


class ExportTest(unittest.TestCase):
    def test_learned_models_come_first(self):
        """A model the addon saw in game leads; the shipped ones follow, without repeats."""
        keep = staticdata._DISPLAYS
        staticdata._DISPLAYS = {10: [100, 101], 11: [110]}
        try:
            d = db.DB(Path(tempfile.mkdtemp()) / "t.db")
            d.many("INSERT INTO creature_models VALUES (?,?,?)", [(11, 111, 1), (200001, 5000, 1), (10, 101, 1)])
            models = addon.creature_models(d)
            d.conn.close()
        finally:
            staticdata._DISPLAYS = keep
        self.assertEqual(models[10], [101, 100])
        self.assertEqual(models[11], [111, 110])
        self.assertEqual(models[200001], [5000])
        self.assertEqual(staticdata._DISPLAYS, keep)


if __name__ == "__main__":
    unittest.main()

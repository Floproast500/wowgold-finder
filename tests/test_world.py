"""Quests at your level, profession trainers and the holiday calendar (forever-db)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import calendar
import tempfile
import unittest
from pathlib import Path

import fdb_fixture

from wowgold import bestiary, foreverdb, world
from wowgold.db import DB

ZONES = {1429: "Elwynn Forest", 1436: "Westfall", 1418: "Badlands"}


class WorldData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = DB(Path(tempfile.mkdtemp()) / "w.db")
        foreverdb.store(cls.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
        cls.data = bestiary.load(cls.db)

    def test_quest_xp_falls_off_above_the_quest(self):
        self.assertEqual(world.quest_xp(1000, 10, 15), 1000)
        self.assertEqual(world.quest_xp(1000, 10, 16), 800)
        self.assertEqual(world.quest_xp(1000, 10, 19), 200)
        self.assertEqual(world.quest_xp(1000, 10, 30), 100)
        self.assertEqual(world.quest_xp(None, 10, 10), 0)

    def test_quests_for_your_faction_and_level(self):
        qs = world.load_quests(self.db)
        rows = world.quests(qs, self.data, ZONES, "alliance", 10)
        names = [r["name"] for r in rows]
        self.assertNotIn("For the Horde", names)       # only a Horde grunt gives it
        self.assertNotIn("Much Later", names)          # level 25 needed
        self.assertNotIn("Wild Fires", names)          # a level-60 quest anyone can pick up
        self.assertIn("The Coastal Menace", names)     # an object starts it
        self.assertIn("Wolves Across the Border", names)
        top = rows[0]
        self.assertEqual(top["name"], "The Defias Brotherhood")
        self.assertEqual((top["xp"], top["money"], top["minutes"], top["xp_h"]), (1200, 600, 15.0, 4800))
        self.assertEqual(top["giver"]["name"], "Pip Quickwit")
        self.assertEqual(top["giver"]["zone"], "Westfall")
        self.assertIn("For the Horde", [r["name"] for r in world.quests(qs, self.data, ZONES, "horde", 10)])
        # quests you can pick up soon are listed last, marked
        soon = world.quests(qs, self.data, ZONES, "alliance", 8)
        later = [r for r in soon if r["later"]]
        self.assertEqual([r["name"] for r in later], ["The Defias Brotherhood", "The Coastal Menace"])
        self.assertTrue(soon[-1]["later"])
        # no level-12 quest at level 7 (more than 4 above you), and none without a known giver
        self.assertNotIn("The Defias Brotherhood", [r["name"] for r in world.quests(qs, self.data, ZONES, "alliance", 7)])
        base = next(q for q in qs if q["name"] == "The Defias Brotherhood")
        self.assertTrue(world.quests([base], self.data, ZONES, "alliance", 10))
        loose = [dict(base, id=9999, name="Battleground Errand", givers=[])]
        self.assertEqual(world.quests(loose, self.data, ZONES, "alliance", 10), [])

    def test_trainers_friendly_to_you(self):
        t = world.trainers(world.load_trainers(self.db), self.data, ZONES, "alliance", {186})
        self.assertEqual([x["name"] for x in t[186]], ["Brant Ironhand"])
        self.assertEqual(t[186][0]["zone"], "Elwynn Forest")
        h = world.trainers(world.load_trainers(self.db), self.data, ZONES, "horde", {186, 182})
        self.assertEqual([x["name"] for x in h[186]], ["Gorak"])
        self.assertNotIn(182, h)

    def test_next_rank(self):
        self.assertEqual(world.next_rank(60, 75), (150, 10))
        self.assertEqual(world.next_rank(140, 150), (225, 20))
        self.assertIsNone(world.next_rank(290, 300))

    def test_holidays_coming_up(self):
        hs = world.load_holidays(self.db)
        dec5 = calendar.timegm((2026, 12, 5, 12, 0, 0))
        up = world.holidays(hs, now=dec5)
        self.assertEqual([h["name"] for h in up], ["Feast of Winter Veil"])  # dated 2025 Faire and unnamed rows left out
        self.assertEqual(up[0]["start"], calendar.timegm((2026, 12, 15, 6, 0, 0)))
        self.assertEqual(up[0]["end"] - up[0]["start"], 432 * 3600)
        self.assertFalse(up[0]["now"])
        # on now in late December, and still on in the first days of January
        self.assertTrue(world.holidays(hs, now=calendar.timegm((2026, 12, 20, 0, 0, 0)))[0]["now"])
        jan1 = world.holidays(hs, now=calendar.timegm((2027, 1, 1, 0, 0, 0)))
        self.assertTrue(jan1 and jan1[0]["now"])
        self.assertEqual(world.holidays(hs, now=calendar.timegm((2026, 6, 1, 0, 0, 0))), [])

    def test_unpack_time(self):
        self.assertEqual(world.unpack_time(531872128), (None, 12, 15, 6, 0))
        self.assertEqual(world.unpack_time(419526912), (2025, 1, 6, 4, 0))
        self.assertIsNone(world.unpack_time(2 ** 29 - 1))


if __name__ == "__main__":
    unittest.main()

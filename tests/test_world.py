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

    def test_quests_you_cant_take_are_left_out(self):
        qs, reqs = world.load_quests(self.db), world.load_quest_reqs(self.db)

        def names(faction="alliance", level=10, cls=None, race=None):
            return {r["name"] for r in world.quests(qs, self.data, ZONES, faction, level, reqs, cls, race)}
        a, h = names(), names("horde")
        self.assertNotIn("Salve via Hunting", a)       # a Horde quest a neutral innkeeper gives
        self.assertIn("Salve via Hunting", h)
        self.assertIn("Night Elf Errand", a)           # race unknown: any race of your faction may take it
        self.assertNotIn("Night Elf Errand", h)
        self.assertNotIn("Night Elf Errand", names(race=1))  # a Human can't
        self.assertIn("Night Elf Errand", names(race=4))
        self.assertIn("Call of Fire", a)               # class unknown: shown (the addon checks yours)
        self.assertNotIn("Call of Fire", names(cls=1))  # a Warrior can't take a Shaman quest
        self.assertIn("Call of Fire", names("horde", cls=7))
        # earlier quests: hidden when you can't have done them yet (needs level 15)...
        self.assertNotIn("Second Step", a)
        self.assertIn("Second Step", names(level=16))
        # ...shown when you may have (the app can't tell which quests you've done: the addon can)
        self.assertIn("After the Defias", a)
        self.assertIn("Breadcrumb to the Defias", a)
        # never implemented in Forever, and the quests after it: never stored
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM quests WHERE id IN (3012, 3013)"), 0)
        self.assertEqual(len(world.quests(qs, self.data, ZONES, "alliance", 10)),
                         len(world.quests(qs, self.data, ZONES, "alliance", 10, {})))  # no limits known: as before
        # what the addon gets to check your race, class and the quests you've done
        rows = {r["name"]: r for r in world.quests(qs, self.data, ZONES, "alliance", 10, reqs)}
        self.assertEqual((rows["After the Defias"]["pre"], rows["After the Defias"]["exclusive"]), ([3000], [3001]))
        self.assertEqual(rows["Breadcrumb to the Defias"]["breadcrumb"], 3000)
        self.assertEqual((rows["Night Elf Errand"]["races"], rows["Call of Fire"]["classes"]), (8, 64))
        self.assertEqual((rows["The Defias Brotherhood"]["races"], rows["The Defias Brotherhood"]["classes"]), (0, 0))

    def test_race_and_class_masks(self):
        alliance, horde = 77 | (1 << 32), 178 | (1 << 33)
        self.assertTrue(world.race_ok(alliance, "alliance") and not world.race_ok(alliance, "horde"))
        self.assertTrue(world.race_ok(1 << 33, "horde") and not world.race_ok(1 << 33, "alliance"))  # Forever's bit alone
        self.assertTrue(world.race_ok(3 << 32, "alliance") and world.race_ok(3 << 32, "horde"))
        self.assertTrue(world.race_ok(horde, "horde", race=5) and world.race_ok(0, "alliance", race=1))
        self.assertFalse(world.race_ok(32, "alliance"))       # Tauren only
        self.assertFalse(world.race_ok(32, "horde", race=2))  # ...not an Orc
        self.assertEqual((world.own_races(alliance, "alliance"), world.own_races(8, "alliance"),
                          world.own_races(1 << 33, "horde"), world.own_races((1 << 33) | 170, "horde")), (0, 8, 0, 162))
        self.assertTrue(world.class_ok(1247, 1) and not world.class_ok(1247, 9) and world.class_ok(64, None))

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

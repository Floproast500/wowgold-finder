"""Your character in the app: Blizzard's copy and the addon's, the newest wins per field (D11),
materials you add by hand (D12), gold to the copper and your party's levels (BUILD_PLAN §8)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import os  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

from wowgold import addon, analysis, config  # noqa: E402
from wowgold import app as appmod  # noqa: E402

NOW = int(time.time())


def lua(v):
    """A Python value as Lua (enough for SavedVariables)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return '"%s"' % v
    if isinstance(v, list):
        return "{" + ", ".join(lua(x) for x in v) + "}"
    return "{" + ", ".join(f"[{lua(k)}] = {lua(x)}" for k, x in v.items()) + "}"


def main(seen=NOW - 60, level=38, mining=183, **extra):
    c = {"name": "Main", "surname": "Realm", "faction": "Horde", "level": level, "class": 1, "race": 5, "seen": seen,
         "money": 183683, "profs": [{"id": 186, "name": "Mining", "skill": mining, "max": 225}]}
    c.update(extra)
    return c


class CharacterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wowgold-char-"))
        self.keep = (config.DB_PATH, os.environ.get("WOWGOLD_WOW_DIR"))
        config.DB_PATH = self.tmp / "char.db"
        os.environ["WOWGOLD_WOW_DIR"] = str(self.tmp / "wow")
        self.sv = self.tmp / "wow" / "WTF" / "Account" / "1#1" / "SavedVariables"
        self.sv.mkdir(parents=True)
        self.app = appmod.App()
        self.stamp = NOW - 3000

    def tearDown(self):
        config.DB_PATH = self.keep[0]
        if self.keep[1] is None:
            os.environ.pop("WOWGOLD_WOW_DIR", None)
        else:
            os.environ["WOWGOLD_WOW_DIR"] = self.keep[1]

    def save(self, chars, **top):
        """Write the addon's SavedVariables (a newer file each time) and import it."""
        self.stamp += 10
        f = self.sv / "WoWGoldFinder.lua"
        f.write_text("WoWGoldFinderDB = " + lua(dict(top, chars=chars)) + "\n")
        os.utime(f, (self.stamp, self.stamp))
        return addon.import_saved(self.app, "local")

    def imported(self, level=37, mining=175, last_login=NOW - 7200, recipes=(1,)):
        """The character as Blizzard's API has it: a copy from its last logout."""
        prof = {"name": "Main", "surname": "Realm", "level": level, "faction": {"type": "HORDE"},
                "ruleset": {"id": 1, "name": "PvP"}, "character_class": {"id": 1}, "race": {"id": 5}}
        if last_login:
            prof["last_login_timestamp"] = last_login * 1000
        self.app.fetch_character = lambda region, name, surname, regions=None: (
            region, prof, [{"id": 186, "skill": mining}], list(recipes))

    def mining(self):
        return next(x["skill"] for x in self.app.profile("local")["professions"] if x["id"] == 186)

    def test_the_hourly_check_never_turns_newer_skills_back(self):
        """F1: imported at Mining 175 / level 37; a /reload in game reads 183 / 38; the API check 31
        minutes later still has the last logout's copy: the profile stays at 183 / 38, the recipes read
        in game stay, and every level the app shows is the same."""
        self.imported()
        self.app.import_character("local", "Main", "Realm")
        self.assertEqual((self.mining(), self.app.profile("local")["character"]["level"]), (175, 37))
        self.save({"Main-Realm": main(recipes={"Mining": [2657]},
                                      xp={"level": 38, "xp": 100, "max": 80800, "rested": 0, "ts": NOW - 60})})
        p = self.app.profile("local")
        self.assertEqual((self.mining(), p["character"]["level"]), (183, 38))
        self.app.update_characters(now=NOW + 31 * 60)
        p = self.app.profile("local")
        self.assertEqual((self.mining(), p["character"]["level"]), (183, 38))
        self.assertEqual(self.app.xp_state(p)["level"], p["character"]["level"])
        self.assertIn(1, p["character"]["known_recipes"])  # Blizzard's and...
        self.assertEqual(p["character"]["imported_at"], NOW + 31 * 60)
        # ...the import again by hand: the same
        self.app.import_character("local", "Main", "Realm")
        self.assertEqual((self.mining(), self.app.profile("local")["character"]["level"]), (183, 38))
        # gold from a save that lands just after the check: the check doesn't make it look old
        self.save({"Main-Realm": main(seen=NOW + 31 * 60 + 5, money=200000)})
        self.assertEqual(self.app.profile("local")["gold"], 20.0)

    def test_a_newer_copy_from_blizzard_wins(self):
        """Played since without the addon (Blizzard's copy is from a later login): its numbers win."""
        self.imported()
        self.app.import_character("local", "Main", "Realm")
        self.save({"Main-Realm": main()})
        self.imported(level=40, mining=190, last_login=NOW + 3600)
        self.app.update_characters(now=NOW + 2 * 3600)
        self.assertEqual((self.mining(), self.app.profile("local")["character"]["level"]), (190, 40))
        # the addon's read from before that copy changes nothing now
        self.save({"Main-Realm": main(seen=NOW + 100)})
        self.assertEqual((self.mining(), self.app.profile("local")["character"]["level"]), (190, 40))

    def test_no_login_time_from_blizzard_counts_as_older(self):
        self.imported(last_login=None)
        self.app.import_character("local", "Main", "Realm")
        self.save({"Main-Realm": main()})
        self.app.update_characters(now=NOW + 31 * 60)
        self.assertEqual((self.mining(), self.app.profile("local")["character"]["level"]), (183, 38))

    def test_kill_speed_and_xp_are_the_followed_characters(self):
        """F2: an alt played last keeps its own kill speed and XP; the app follows the imported main."""
        self.imported(level=38, mining=183)
        self.app.import_character("local", "Main", "Realm")
        mine = {"combat": {"kills": 140, "ratio": 1.5, "downtime": 46, "ts": NOW - 70},
                "xp": {"level": 38, "xp": 30903, "max": 80800, "rested": 4580, "ts": NOW - 60},
                "xpCal": {"kills": 12, "ratio": 0.98}}
        alt = {"name": "Alt", "surname": "Realm", "faction": "Horde", "level": 12, "seen": NOW, "money": 5, "profs": [],
               "combat": {"kills": 30, "ratio": 0.7, "downtime": 10, "ts": NOW},
               "xp": {"level": 12, "xp": 5, "max": 9000, "rested": 0, "ts": NOW}}
        self.save({"Main-Realm": main(**mine), "Alt-Realm": alt})
        p = self.app.profile("local")
        self.assertEqual(self.app.db.kv_get("combat_stats")["kills"], 140)
        self.assertEqual(self.app.db.kv_get("xp_calibration")["kills"], 12)
        xs = self.app.xp_state(p)
        self.assertEqual((xs["level"], xs["xp"], xs["rested"]), (38, 30903, 4580))
        self.assertEqual(p["character"]["level"], xs["level"])
        # an addon from before 1.13 saved them for the whole account: those are used
        self.save({"Main-Realm": main()}, combat={"kills": 77, "ratio": 1.2, "downtime": 30},
                  xp={"level": 38, "xp": 5, "max": 80800, "rested": 0})
        self.assertEqual(self.app.db.kv_get("combat_stats")["kills"], 77)

    def test_without_an_import_the_played_character_brings_its_own(self):
        """No import: the app follows the character you play; one with no fights of its own has no
        measured kill speed (not another character's)."""
        mine = {"combat": {"kills": 140, "ratio": 1.5, "downtime": 46}}
        self.save({"Main-Realm": main(**mine)})
        self.assertEqual(self.app.db.kv_get("combat_stats")["kills"], 140)
        alt = {"name": "Alt", "surname": "Realm", "faction": "Horde", "level": 12, "seen": NOW + 50, "money": 5,
               "profs": [{"id": 186, "skill": 20}], "xp": {"level": 12, "xp": 5, "max": 9000, "rested": 0}}
        self.save({"Main-Realm": main(**mine), "Alt-Realm": alt})
        p = self.app.profile("local")
        self.assertEqual(p["character"]["name"], "Alt")
        self.assertIsNone(self.app.db.kv_get("combat_stats"))
        self.assertEqual((self.app.xp_state(p)["level"], p["character"]["level"]), (12, 12))

    def test_party_levels_newest_wins(self):
        """F10: a party member's level is the newest of Blizzard's (their last logout) and what the game
        showed when your party was saved; it never goes down."""
        self.app.save_profile("local", {"party": [{"name": "Gerni", "surname": "Stonebeard", "level": 20,
                                                   "source": "api", "imported_at": NOW - 7 * 3600, "professions": []}]})
        self.save({"Main-Realm": main(party=[{"name": "Gerni", "surname": "Stonebeard", "level": 22}], partyAt=NOW)})
        self.assertEqual(self.app.profile("local")["party"][0]["level"], 22)
        self.app.fetch_character = lambda region, name, surname, regions=None: (
            region, {"name": "Gerni", "surname": "Stonebeard", "level": 21}, [], [])
        self.app.update_characters(now=NOW + 60)
        self.assertEqual(self.app.profile("local")["party"][0]["level"], 22)

    def test_gold_to_the_copper(self):
        """F7: 18g 36s 83c in game is 18g 36s 83c to the app (not 18g 37s): the Plan's budget, the
        addon's, the header."""
        self.save({"Main-Realm": main()})
        p = self.app.profile("local")
        self.assertEqual(analysis.gold_copper(p), 183683)
        self.assertEqual(analysis.gold_copper({"gold": 18.3683}), 183683)  # (x 10000 is 183682.99999...)

    def test_materials_added_by_hand_stay_until_the_addon_sees_them(self):
        """D12: an item added (or changed) in My Character stays through the addon's imports until the
        addon sees that item in your bags or bank; from then on its count is the one."""
        self.save({"Main-Realm": main(bags={2770: 5})})
        self.assertEqual(self.app.profile("local")["own_materials"], {"2770": 5})
        self.app.save_profile("local", {"own_materials": {"2770": 5, "3575": 10}})  # as My Character saves it
        p = self.app.profile("local")
        self.assertEqual(set(p["own_manual"]), {"3575"})
        self.save({"Main-Realm": main(bags={2770: 7})})
        self.assertEqual(self.app.profile("local")["own_materials"], {"2770": 7, "3575": 10})
        self.save({"Main-Realm": main(bags={2770: 7}, bank={3575: 4})})  # the addon sees it: its count
        p = self.app.profile("local")
        self.assertEqual((p["own_materials"], p["own_manual"]), ({"2770": 7, "3575": 4}, {}))
        self.save({"Main-Realm": main(bags={2770: 7})})  # gone from your bags: gone
        self.assertEqual(self.app.profile("local")["own_materials"], {"2770": 7})
        # removed by hand: no longer kept
        self.app.save_profile("local", {"own_materials": {"2770": 7, "3575": 3}})
        self.app.save_profile("local", {"own_materials": {"2770": 7}})
        self.assertEqual(self.app.profile("local")["own_manual"], {})

    def test_kill_speed_is_measured_from_ten_kills_everywhere(self):
        """Bug list: "measured" kill speed takes 10 timed kills in the app, on the web and in the addon
        (the web said "measured" from 1)."""
        import json
        import shutil
        import subprocess
        from test_web import js_function
        from wowgold import farming
        src = (Path(__file__).resolve().parent.parent / "addon" / "WoWGoldFinder" / "Farming.lua").read_text()
        self.assertIn("local MIN_KILLS_MEASURED = %d\n" % farming.MEASURED_KILLS, src)
        self.assertEqual(farming.MEASURED_KILLS, 10)
        three, ten = {"kills": 3, "ratio": 1.4, "downtime": 30}, {"kills": 10, "ratio": 1.4, "downtime": 30}
        self.assertEqual((farming.combat_view(three)["measured"], farming.combat_view(ten)["measured"]), (False, True))
        self.assertIsNone(farming.combat_view(None))
        p = config.for_tab(self.app.profile("local"), "farming")
        self.app.db.kv_set("combat_stats", three)
        self.assertFalse(self.app.run_xp(p)["combat"]["measured"])
        self.assertFalse(self.app.run_quests(p)["combat"]["measured"])
        self.app.db.kv_set("combat_stats", ten)
        self.assertTrue(self.app.run_xp(p)["combat"]["measured"])
        if not shutil.which("node"):
            return
        code = "\n".join(js_function(n) for n in ("num", "xpInfo"))
        code += (f"\nconsole.log(JSON.stringify([xpInfo(null, {json.dumps(farming.combat_view(three))}),"
                 f" xpInfo(null, {json.dumps(farming.combat_view(ten))})]));")
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        few, enough = json.loads(out.stdout)
        self.assertIn("until the addon has measured 10 of your fights (3 of 10)", few)
        self.assertIn("from your recent fights (10 kills timed)", enough)

    def test_xp_to_the_next_level_only_at_your_level(self):
        """F2: planning ahead (another level typed in) shows no "N XP to level L+1": that's yours."""
        self.save({"Main-Realm": main(level=38, xp={"level": 38, "xp": 1000, "max": 80000, "rested": 0, "ts": NOW})})
        p = config.for_tab(self.app.profile("local"), "farming")
        self.assertEqual(self.app.run_xp(p)["to_level"], 79000)
        self.assertIsNone(self.app.run_xp(p, level=43)["to_level"])
        self.assertEqual(self.app.run_quests(p)["to_level"], 79000)
        self.assertIsNone(self.app.run_quests(p, level=43)["to_level"])


if __name__ == "__main__":
    unittest.main()

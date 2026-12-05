"""The in-game addon: Lua files compile, the SavedVariables parser is safe, folder detection
never finds the real WoW folder during tests."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

from wowgold import addon, luaparse  # noqa: E402

ADDON = Path(__file__).resolve().parent.parent / "addon" / "WoWGoldFinder"
LUAC = shutil.which("luac5.1") or shutil.which("luac")


class LuaParseTest(unittest.TestCase):
    def test_round_trip(self):
        v = {"chars": {"Brumboldt-Doomlet": {"level": 34, "profs": [{"id": 186, "skill": 148}],
                                                "zone": {"map": 1437, "x": 0.25, "name": 'Wet"lands\n'}}},
             "names": {287013: "Krol'dok Warplate Legplates"}, "ok": True, "none": None, "neg": -5}
        out = luaparse.loads("WoWGoldFinderDB = " + luaparse.dumps(v))["WoWGoldFinderDB"]
        v.pop("none")
        self.assertEqual(out, v)

    def test_wow_style_file(self):
        text = '''
WoWGoldFinderDB = {
\t["chars"] = {
\t\t["A-B"] = {
\t\t\t["money"] = 180000,
\t\t\t["bags"] = {
\t\t\t\t[2770] = 40,
\t\t\t},
\t\t},
\t},
\t["results"] = {
\t\t{
\t\t\t["est"] = 1.5e3,
\t\t}, -- [1]
\t},
\t["s"] = "a\\065\\nb",
\t[ [[long]] ] = [==[x]]y]==],
}
Other = nil
'''
        d = luaparse.loads(text)
        db = d["WoWGoldFinderDB"]
        self.assertEqual(db["chars"]["A-B"]["bags"][2770], 40)
        self.assertEqual(db["results"][0]["est"], 1500)
        self.assertEqual(db["s"], "aA\nb")
        self.assertEqual(db["long"], "x]]y")
        self.assertIsNone(d["Other"])

    def test_hostile_input_is_rejected_not_run(self):
        for text in ('X = os.execute("rm -rf /")', "X = loadstring('x')()", "X = {a = function() end}",
                     'X = "unterminated', "X = " + "{" * 200 + "}" * 200, "X = 1 .. 2", "X = {[{}] = 1}"):
            with self.assertRaises(luaparse.ParseError, msg=text):
                luaparse.loads(text)


@unittest.skipUnless(LUAC, "Lua 5.1 compiler not installed")
class AddonFilesTest(unittest.TestCase):
    def test_every_file_compiles_with_lua51(self):
        for f in ADDON.glob("*.lua"):
            r = subprocess.run([LUAC, "-p", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{f.name}: {r.stderr}")

    def test_no_forbidden_apis(self):
        """WoW: Forever's client blocks addons from the combat log (an "only available to the
        Blizzard UI" warning in game): the addon must never touch it."""
        for f in ADDON.glob("*.lua"):
            text = f.read_text()
            for name in ("CombatLogGetCurrentEventInfo", "COMBAT_LOG_EVENT"):
                self.assertNotIn(name, text, f"{f.name} uses {name}")

    def test_no_values_lost_to_and(self):
        """`local a, b = x and f()` keeps only f()'s first value (an `and` gives one value): b
        was always nil. It hid a crash on the Market tab, a full scan stuck at 0% and route dots
        missing on other maps. Assign under an `if` instead."""
        def top_level(s):
            """the expression with everything inside brackets left out"""
            out, depth = [], 0
            for ch in s:
                depth -= ch in ")}]"
                out.append(ch if depth == 0 else " ")
                depth += ch in "({["
            return "".join(out)
        pat = re.compile(r"^\s*local\s+\w+\s*,[\w\s,]*=\s*(.+?)\s*(--.*)?$")
        bad = []
        for f in ADDON.glob("*.lua"):
            for i, line in enumerate(f.read_text().splitlines(), 1):
                m = pat.match(line)
                if not m:
                    continue
                top = top_level(m.group(1))
                if "," not in top and re.search(r"\b(and|or)\b", top) and m.group(1).endswith(")"):
                    bad.append(f"{f.name}:{i}: {line.strip()}")
        self.assertEqual(bad, [])

    def test_tocs_list_existing_files_and_match(self):
        tocs = sorted(ADDON.glob("*.toc"))
        self.assertGreaterEqual(len(tocs), 2)
        texts = {t.read_text() for t in tocs}
        self.assertEqual(len(texts), 1, "all TOC variants should be identical")
        text = texts.pop()
        self.assertIn("## Interface: 16001", text)
        self.assertIn("## SavedVariables: WoWGoldFinderDB", text)
        for line in text.splitlines():
            if line.endswith(".lua"):
                self.assertTrue((ADDON / line).exists(), line)
        from wowgold import server
        self.assertEqual(addon.bundled_version(), server.VERSION)  # addon and app ship together


class FolderDetectionTest(unittest.TestCase):
    def test_tests_never_see_the_real_wow_folder(self):
        self.assertTrue(os.environ.get("WOWGOLD_TESTING"))
        for c in addon.candidates():
            self.assertNotIn("Games", str(c))
        old = os.environ["WOWGOLD_WOW_DIR"]
        try:
            os.environ["WOWGOLD_WOW_DIR"] = "/definitely/not/here"
            self.assertEqual(addon.candidates(), [])
        finally:
            os.environ["WOWGOLD_WOW_DIR"] = old


if __name__ == "__main__":
    unittest.main()

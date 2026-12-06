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


class KillTimeParityTest(unittest.TestCase):
    """J8: the addon's kill time is the app's (farming.kill_seconds): the fight, then the larger of
    looting and your measured time between kills less the app's walk, plus each creature's own walk."""

    def test_lua_kill_seconds_matches_python(self):
        from wowgold import farming
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        src = (ADDON / "Core.lua").read_text()
        a = src.index("function ns.KillSeconds(")
        body = src[a:src.index("\nend\n", a) + 5]
        cases = [(20.0, 3, 5, None), (20.0, 5, 12, None), (14.5, 3, 4, {"downtime": 30}),
                 (14.5, 5, 9, {"downtime": 7}), (30.0, 3, 0, {"downtime": 0}), (9.0, 5, 20, {"downtime": 15.5})]
        calls = []
        for fight, handling, walk, m in cases:
            measured = "nil" if m is None else "{downtime = %r}" % m["downtime"]
            calls.append(f"print(string.format('%.6f', ns.KillSeconds({fight}, {handling}, {walk}, {measured}, "
                         f"{farming.REST_SHARE}, {farming.MEASURED_WALK_S})))")
        prog = "local ns = {}\nlocal floor, max, min = math.floor, math.max, math.min\n" + body + "\n".join(calls)
        out = subprocess.run([lua, "-"], input=prog, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = [float(x) for x in out.stdout.split()]
        want = [farming.kill_seconds(f, h, w, m) for f, h, w, m in cases]
        self.assertEqual(len(got), len(want))
        for g, w in zip(got, want):
            self.assertAlmostEqual(g, w, places=4)


class PriceRuleParityTest(unittest.TestCase):
    """The addon's live scan values an item as the app does (auctions.market_value: the cheapest 15-30%,
    trimmed at 1.5 standard deviations, capped at 3x / 10x the cheapest), and rounds copper the same
    way (auctions.copper, halves up)."""

    def lua(self, calls):
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        prog = (f"local ns = {{}}\nloadfile({str(ADDON / 'Core.lua')!r})('WoWGoldFinder', ns)\n" + "\n".join(calls))
        out = subprocess.run([lua, "-"], input=prog, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.split()

    def test_live_market_value_is_the_apps(self):
        import random
        from wowgold import auctions
        rnd = random.Random(7)
        ladders = [[(100, 1), (500_000, 40)], [(20, 1), (100, 30), (105, 30)], [(100, 50), (110, 50)],
                   [(3, 1), (4, 1)], [(15, 2), (16, 1)], [(99, 1)], [(10, 3), (11, 3), (40, 2), (41, 9)]]
        for _ in range(300):
            p, lad = rnd.randint(1, 50_000), {}
            for _ in range(rnd.randint(1, 60)):
                p = max(1, int(p * rnd.choice((1, 1, 1.01, 1.05, 1.2, 1.5, 3))))
                lad[p] = lad.get(p, 0) + rnd.choice((1, 1, 2, 5, 20, 200))
            ladders.append(sorted(lad.items()))
        cases = [(lad, feed) for lad in ladders for feed in ("items", "commodities", None)]
        calls = ["print(ns.MarketValue({%s}, %s))" % (",".join("{%d,%d}" % x for x in lad),
                                                        "nil" if feed is None else repr(feed)) for lad, feed in cases]
        got = [int(x) for x in self.lua(calls)]
        want = [auctions.market_value(lad, feed) for lad, feed in cases]
        self.assertEqual(len(got), len(want))
        diff = [(lad[:4], feed, g, w) for (lad, feed), g, w in zip(cases, got, want) if g != w]
        self.assertEqual(diff, [])

    def test_one_copper_rounding(self):
        from wowgold import auctions
        xs = [0.5, 1.5, 2.5, 30.5, 176.49, 176.5, 24.999, -0.5, -1.5, -2.5, 7, 10049.5, 0.4999]
        got = [int(x) for x in self.lua([f"print(ns.Copper({x!r}))" for x in xs])]
        self.assertEqual(got, [auctions.copper(x) for x in xs])
        from wowgold import planner  # (the Plan's name for the same helper)
        self.assertEqual([planner.copper(x) for x in xs], [auctions.copper(x) for x in xs])
        self.assertEqual(self.lua(['print(ns.Money(30.5, true), ns.Money(17624.5, true))']), ["31c", "1g", "76s"])


class CraftVariantsTest(unittest.TestCase):
    """D7: the app works each craft out at every Max crafts choice and both Own materials; the
    choices it works out are the ones the addon's and the web's Max crafts step through."""

    def test_max_crafts_choices_match_the_settings(self):
        lua = re.search(r'max_crafts = \{ "Max crafts:", \{ ([\d, ]+) \}', (ADDON / "Settings.lua").read_text())
        web = re.search(r"max_crafts: \['Max crafts', \[([\d, ]+)\]", (ADDON.parent.parent / "web" / "app.js").read_text())
        for m in (lua, web):
            self.assertEqual(tuple(int(x) for x in m.group(1).split(",")), addon.MAX_CRAFTS_CHOICES)
        self.assertEqual(addon.OWN_CHOICES, ("market", "free"))
        self.assertEqual((addon.variant_key(20, "market"), addon.variant_key(5, "free")), ("20m", "5f"))
        self.assertIn('(get("own_value") == "free" and "f" or "m")', (ADDON / "Crafting.lua").read_text())


class PlanParityTest(unittest.TestCase):
    """D3: the in-game Plan is the app's Plan. Core.lua's ns.Plan, on the tasks Data.lua carries
    (addon._compact_task), picks the same tasks in the same order as planner.plan for the same
    gold, mode and minimums, scales them to the same whole units (steps too: 250 of 1164, never
    249), and gets the same expected profit (to the copper), cost, "if it all sells" and play
    time (one Blackwater trip for every Cross-AH task). Its shopping list is planner.shopping_list."""

    @staticmethod
    def tasks(seed):
        import random
        from wowgold import planner
        rng = random.Random(seed)
        trip = rng.choice([20, 23.5, 41.25])
        out = []
        for i in range(48):
            kind = rng.choice(["flip", "flip", "cross", "cross", "craft", "vendor", "gather"])
            if kind == "gather":
                out.append({"id": f"gather:{i}", "kind": kind, "title": f"Loop {i}", "detail": "", "cost": 0,
                            "profit": rng.randint(2_000, 90_000), "units": 1, "play_minutes": 60,
                            "hours_to_sell": 0, "fill": 1.0, "verified": True, "buy": [], "sell": [],
                            "scalable": False, "steps": [{"do": "gather", "zone": "Durotar", "map_id": 1411}]})
                continue
            units = rng.choice([1, 2, 5, 20, 60, 250, 1164])
            each = rng.randint(20, 9_000)
            cost = units * each
            profit = int(cost * rng.uniform(-0.1, 1.6))
            house = "blackwater" if kind == "cross" else rng.choice(["home", "blackwater"])
            key = f"{rng.randint(1, 30)}"
            t = {"id": f"{kind}:{i}", "kind": kind, "title": f"Task {i}", "detail": "", "cost": cost, "profit": profit,
                 "units": units, "play_minutes": 5 + (10 + trip if kind == "cross" else 0),
                 "hours_to_sell": rng.choice([None, 0.5, 2, 12, 30, 96]),
                 "fill": rng.choice([1.0, round(rng.uniform(0.3, 1), 4)]),  # (planner._fill: 4 places)
                 "verified": rng.random() > 0.15, "gear": rng.random() < 0.1, "dep": rng.choice([0, 0, units * rng.randint(1, 60)]),
                 "n_eff": rng.choice([0, 3, 12, 40]), "scalable": units > 1, "item_id": 1000 + int(key),
                 "buy": [(house, key)], "sell": [("home" if kind == "cross" else house, key)],
                 "steps": [{"do": "buy", "house": house, "item_id": 1000 + int(key), "key": key, "qty": units, "max_price": each},
                           {"do": "post", "house": "home", "item_id": 1000 + int(key), "key": key, "qty": units,
                            "price": each * 2}]}
            if kind == "cross":
                t["trip_minutes"] = trip
            if rng.random() < 0.7:
                n = units * rng.choice([1, 1, 5]) if kind == "craft" else units
                # (as planner._row_extras makes it from a finder row)
                t["demand"] = {"units": n, "ahead": rng.choice([0, 3, 40, 400]), "rate": round(rng.uniform(0.02, 300), 4),
                               "phi": rng.choice([1.0, 3.0, 6.47]), "net_unit": round((cost + profit) / n, 2),
                               "dep_loss": rng.randint(0, 400)}
            out.append(t)
        planner.score_tasks(out)
        planner.calibrate(out, {"craft": 0.85, "gather": 1.2})
        return out

    def test_lua_plan_is_the_apps_plan(self):
        import json
        from wowgold import planner
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        rules = {"roi_cap": planner.ROI_CAP, "concentration": planner.CONCENTRATION, "solid": planner.SOLID_EVIDENCE,
                 "salvage": planner.SALVAGE, "demand_h": planner.DEMAND_HOURS, "quick_h": planner.QUICK_HOURS,
                 "max": planner.MAX_TASKS, "trip": planner.BLACKWATER_TRIP}
        cases, want = [], []
        lines = ["CreateFrame = function() end",
                 "WoWGoldFinderData = { plan_rules = " + luaparse.dumps(rules) + " }",
                 "local ns = {}",
                 "assert(loadfile(" + json.dumps(str(ADDON / "Core.lua")) + "))('WoWGoldFinder', ns)",
                 "local function run(tasks, mode, budget, gold, roi, tag)",
                 "  local chosen, tot = ns.Plan(tasks, mode, { budget = budget, gold = gold, roi = roi })",
                 "  for _, t in ipairs(chosen) do",
                 "    local q = {}",
                 "    for _, st in ipairs(t.steps or {}) do q[#q + 1] = st.qty or 0 end",
                 "    print(string.format('T %s %s %d %d %d %d %s', tag, t.id, t.units, t.cost, ns.Expected(t), t.ev24 or 0, table.concat(q, ',')))",
                 "  end",
                 "  for _, s in ipairs(ns.PlanShopping(chosen)) do",
                 "    print(string.format('B %s %s:%d %d %d', tag, s.house, s.item, s.qty, s.max or 0))",
                 "  end",
                 "  print(string.format('S %s %d %d %d %.4f %d %s', tag, tot.cost, tot.profit, tot.promised, tot.play, tot.left, (ns.Minutes(tot.play):gsub(' ', '_'))))",
                 "end"]
        for seed in (1, 2, 3, 4):
            tasks = self.tasks(seed)
            lines.append(f"local tasks{seed} = " + luaparse.dumps([addon._compact_task(t) for t in tasks]))
            for mode in planner.MODES:
                for budget in (4_000, 60_000, 700_000, 9_000_000, 400_000_000):
                    for gold, roi in ((0, 0), (2_000, 0), (0, 0.15), (5_000, 0.3)):
                        tag = f"{seed}/{mode}/{budget}/{gold}/{roi}"
                        cases.append(tag)
                        want.append(planner.plan([dict(t) for t in tasks], budget, mode, False, gold, min_roi=roi))
                        lines.append(f"run(tasks{seed}, {json.dumps(mode)}, {budget}, {gold}, {roi}, {json.dumps(tag)})")
        out = subprocess.run([lua, "-"], input="\n".join(lines) + "\n", capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = {tag: {"tasks": [], "shop": [], "totals": None} for tag in cases}
        for line in out.stdout.splitlines():
            f = line.split()
            if f[0] == "T":
                got[f[1]]["tasks"].append((f[2], int(f[3]), int(f[4]), int(f[5]), int(f[6]), [int(x) for x in f[7].split(",") if x]))
            elif f[0] == "B":
                got[f[1]]["shop"].append((f[2], int(f[3]), int(f[4])))
            elif f[0] == "S":
                got[f[1]]["totals"] = (int(f[2]), int(f[3]), int(f[4]), float(f[5]), int(f[6]), f[7].replace("_", " "))
        scaled = crosses = 0
        for tag, plan in zip(cases, want):
            g = got[tag]
            self.assertEqual([x[0] for x in g["tasks"]], [t["id"] for t in plan["tasks"]], tag)
            for (tid, units, cost, ev, ev24, qty), t in zip(g["tasks"], plan["tasks"]):
                self.assertEqual((units, cost), (t["units"], t["cost"]), (tag, tid))
                self.assertEqual(qty, [st.get("qty", 0) for st in t["steps"]], (tag, tid))
                self.assertEqual((ev, ev24), (planner.copper(t["expected"]), planner.copper(t["profit_24h"])), (tag, tid))
                scaled += bool(t.get("partial"))
            self.assertEqual(g["shop"], [(f"{s['house']}:{s['item_id']}", s["qty"], s["max_price"]) for s in plan["shopping"]], tag)
            cost, expected, promised, play, left, minutes = g["totals"]
            tot = plan["totals"]
            self.assertEqual((cost, left, expected, promised), (tot["cost"], tot["idle_gold"], tot["expected"], tot["all_sells"]), tag)
            # play time (one Blackwater trip for all): the same minutes, so the same "about X an hour"
            self.assertAlmostEqual(play, tot["play_minutes"], places=6, msg=tag)
            m = tot["play_minutes"]  # (web/app.js minutesText)
            web = f"{int(m // 60)}h {int(m % 60 + 0.5)}m" if m >= 60 else f"{int(m + 0.5)} min"
            self.assertEqual(minutes, web, tag)
            crosses += sum(t["kind"] == "cross" for t in plan["tasks"]) > 1
        self.assertGreater(scaled, 20)  # the scaling is exercised, not just whole tasks
        self.assertGreater(crosses, 10)  # and plans with several Cross-AH tasks (one trip)

    def test_a_loss_reads_as_one(self):
        """A task expected to lose money shows "-64s 24c" in red (it showed "+-64s 24c"), a gain
        "+1g 20s" in green; under the minimums whatever "if it all sells" says."""
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        prog = ("CreateFrame = function() end\nlocal ns = {}\n"
                f"assert(loadfile({str(ADDON / 'Core.lua')!r}))('WoWGoldFinder', ns)\n"
                "print(ns.TaskNumber({ ev = -6424, profit = 49684 }))\n"
                "print(ns.TaskNumber({ ev = 12000 }))\n"
                "print(ns.SignedMoney(-6424, true), ns.SignedMoney(0, true))\n"
                "print(ns.TaskNumber({ ev = -6424, play = 30 }, 'hour'))\n"
                "print(ns.UnderMins({ ev = -6424, profit = 49684, cost = 10000 }, 0, 0),"
                " ns.UnderMins({ ev = 2000, profit = 9000, cost = 10000 }, 0, 0.15),"
                " ns.UnderMins({ ev = 2000, profit = 9000, cost = 10000 }, 0, 0.21))\n")
        out = subprocess.run([lua, "-"], input=prog, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        loss, gain, plain, hour, under = out.stdout.splitlines()
        self.assertTrue(loss.startswith("|cffff6060-64"), loss)
        self.assertEqual(re.sub(r"\|c\w{8}|\|r", "", loss), "-64s 24c")
        self.assertTrue(gain.startswith("|cff40ff40+1"), gain)
        self.assertEqual(plain, "-64s 24c\t+0c")
        self.assertEqual(re.sub(r"\|c\w{8}|\|r", "", hour), "-1g 28s/h")
        self.assertEqual(under, "true\tfalse\ttrue")


class PlainTextTest(unittest.TestCase):
    """F4: what a player reads never asks for a manual step or a wait: no "/reload", "Setup ->",
    "Settings ->", "check back", "restart WoW", "later" or "yet" in the addon's strings (the harness
    lints what it shows too). Chart.lua is the chart builder's (block G)."""
    BAD = re.compile(r"/reload|setup ->|settings ->|check back|restart wow|\blater\b|\byet\b", re.I)
    ALLOW = ("Restart WoW once to load the addon's new files", "/reload after the app updates", "a day later",
             "nothing bought yet", "nothing posted yet", "No answer from the auction house yet",
             "The game hasn't loaded this item yet", "/wgf reload")
    STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
    # the user's own words for a number WoW: Forever's data doesn't verify (6 Dec: "labelled as an
    # assumption and that data for it doesnt exist yet"): these two phrases only, taken out before the
    # check (bestiary.NO_DATA, TOO_LITTLE; Mobs.lua's twins)
    USER_WORDS = ("too little WoW: Forever data yet", "no WoW: Forever data yet")

    def test_no_manual_steps_or_waits_in_addon_text(self):
        bad = []
        for f in sorted(ADDON.glob("*.lua")):
            if f.name in ("Chart.lua", "Data.lua", "Bestiary.lua", "Nav.lua"):
                continue
            for i, line in enumerate(f.read_text().splitlines(), 1):
                if line.strip().startswith("--"):
                    continue
                for s in self.STRING.findall(line):
                    for w in self.USER_WORDS:
                        s = s.replace(w, "")
                    if self.BAD.search(s) and not any(a in s for a in self.ALLOW) and s != "later":  # ("later": a tag colour)
                        bad.append(f"{f.name}:{i}: {s}")
        self.assertEqual(bad, [])

    def test_the_users_words_are_the_apps(self):
        """The two phrases the lints let through are the app's, word for word."""
        from wowgold import bestiary
        self.assertEqual(self.USER_WORDS, (bestiary.TOO_LITTLE, bestiary.NO_DATA))
        mobs = (ADDON / "Mobs.lua").read_text()
        for w in self.USER_WORDS:
            self.assertIn(f'"{w}"', mobs)


class GoldRowsTest(unittest.TestCase):
    def test_each_bands_best_for_your_level_and_the_next_three(self):
        """addon.gold_rows: the Gold list rows Data.lua carries, each band's best GOLD_TOP (the app's
        order) at your level and up to 3 more, so the game's list is the web's at each of them."""
        from wowgold import farming
        rows = [{"npc_id": lv * 100 + i, "max_level": lv, "min_level": lv} for lv in range(1, 60) for i in range(4)]
        keep = {r["npc_id"] for r in addon.gold_rows(rows, 30, top=2)}
        for lv in range(30, 30 + farming.EXPORT_LEVELS):
            for lo, hi in ((lv - farming.LEVEL_BELOW, lv + farming.LEVEL_ABOVE), (lv - farming.EASY_BELOW, lv - farming.EASY_ABOVE)):
                band = [r["npc_id"] for r in rows if lo <= r["max_level"] <= hi]
                self.assertTrue(set(band[:2]) <= keep, (lv, lo, hi))
        self.assertNotIn(3002, keep)  # the 3rd at level 30: in no band's best 2
        self.assertEqual([r["npc_id"] for r in addon.gold_rows(rows, 30, top=2)], sorted(keep))  # in the app's order
        self.assertEqual(len(addon.gold_rows(rows, 30, top=1000)), len([r for r in rows if 20 <= r["max_level"] <= 35]))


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

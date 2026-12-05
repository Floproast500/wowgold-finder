"""Small checks of the web page's own JavaScript helpers (run with node when it's installed)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

APP_JS = Path(__file__).resolve().parent.parent / "web" / "app.js"


def js_function(name):
    """The source of one top-level `function name(...) {...}` (or `async function`) in app.js."""
    src = APP_JS.read_text()
    m = re.search(r"^(?:async )?function %s\(.*?^}" % re.escape(name), src, re.S | re.M)
    if not m:
        raise AssertionError(f"{name} not found in app.js")
    return m.group(0)


def js_const(name):
    """The source of one top-level `const name = ...;` in app.js (it may span lines)."""
    src = APP_JS.read_text()
    m = re.search(r"^const %s = .*?;$" % re.escape(name), src, re.S | re.M)
    if not m:
        raise AssertionError(f"const {name} not found in app.js")
    return m.group(0)


def js_code(*names):
    """Several functions ("function name") and consts ("name") from app.js, in the order given."""
    return "\n".join(js_function(n[9:]) if n.startswith("function ") else js_const(n) for n in names)


# just enough of a page for the helpers: $('#id') hands back the same fake element every time
FAKE_DOM = r"""
const els = {};
function fakeEl(sel) {
  const set = new Set();
  return { sel, innerHTML: '', textContent: '', hidden: false, className: '', dataset: {},
    classList: { add: (c) => set.add(c), remove: (c) => set.delete(c), contains: (c) => set.has(c),
                 toggle: (c, on) => { if (on === undefined) on = !set.has(c); if (on) set.add(c); else set.delete(c); } } };
}
const $ = (s) => els[s] || (els[s] = fakeEl(s));
const $$ = () => [];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WebHelpers(unittest.TestCase):
    def run_js(self, code):
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def test_drop_chances_show_for_farming_and_the_encyclopedia(self):
        """Farming sends each drop's chance as `rate`, the encyclopedia as `chance`: both show
        a percentage, never NaN%."""
        farming = {"drops": [{"name": "Linen Cloth", "rate": 0.25}, {"name": "Rare Ring", "rate": 0.004}]}
        bestiary = {"drops": [{"name": "Wool Cloth", "chance": 0.5, "quality": "COMMON"}]}
        code = ("const esc = (s) => String(s);\n" + js_function("dropsText") +
                f"\nconsole.log(dropsText({json.dumps(farming)}));\nconsole.log(dropsText({json.dumps(bestiary)}));")
        farm_line, best_line = self.run_js(code).splitlines()
        self.assertNotIn("NaN", farm_line + best_line)
        self.assertIn("Linen Cloth</span> <span class=\"muted small\">25%", farm_line)
        self.assertIn("0.4%", farm_line)
        self.assertIn("50%", best_line)

    def test_empty_date_range_never_says_1970(self):
        """A custom date range with no snapshots in it: the data bar and the not-live banner
        say so, instead of "No auction data yet" and "between 1 Jan 1970 and 1 Jan 1970"."""
        now = 1_800_000_000
        dr = {"from": None, "to": None, "newest": now - 5 * 3600, "live": False, "houses": {},
              "filter": {"preset": "custom", "from": now - 30 * 86400, "to": now - 29 * 86400}}
        code = (FAKE_DOM + "const state = { status: null };\n"
                + js_code("function ago", "fmtWhen", "fmtDay", "function rangeSpan", "function rangeText", "function renderDataRange")
                + f"\nrenderDataRange({json.dumps(dr)});"
                + "\nconsole.log(JSON.stringify([$('#data-range-text').innerHTML, $('#stale-banner').innerHTML, $('#stale-banner').hidden,"
                + f" rangeText({json.dumps(dr)}, true)]));")
        bar, banner, hidden, short = json.loads(self.run_js(code))
        self.assertFalse(hidden)
        for text in (bar, banner, short):
            self.assertNotIn("1970", text)
            self.assertNotIn("1969", text)
        self.assertIn("No snapshots between", bar)
        self.assertNotIn("No auction data yet", bar)
        self.assertIn("no snapshots in it", banner)
        self.assertEqual(short, "No snapshots in your date range")

    def test_filter_that_hides_every_row_says_so(self):
        """A filter box that hides every row shows 'Nothing matches "…"', not the view's
        "nothing exists" text; the unproven count only counts rows the filter lets through."""
        rows = [{"name": "Copper Ore", "key": "1", "verified": True}, {"name": "Tin Ore", "key": "2", "verified": True},
                {"name": "Silk Cloth", "key": "3", "verified": False}, {"name": "Iron Ore", "key": "4", "verified": False}]
        code = (FAKE_DOM
                + "const state = { filters: {}, sort: {}, limit: {}, expanded: new Set(), showUnproven: false,"
                + " status: { houses: { home: { snapshots: 50 } } } };\n"
                + js_code("function matchesFilter", "function table", "function provenOnly")
                + f"\nconst rows = {json.dumps(rows)};"
                + "\nconst cols = [{ k: 'name', label: 'Item' }];"
                + "\nconst out = {};"
                + "\nstate.filters.flips = 'zzzzqq';"
                + "\ntable('flips', rows.filter((r) => r.verified), cols, { empty: 'No proven flips right now.' });"
                + "\nout.filtered = $('#flips-table').innerHTML;"
                + "\nstate.filters.flips = '';"
                + "\ntable('flips', [], cols, { empty: 'No proven flips right now.' });"
                + "\nout.empty = $('#flips-table').innerHTML;"
                + "\nstate.filters.market = 'zzzzqq';"
                + "\ntable('market', [], cols, { serverFiltered: true, empty: 'No items match.' });"
                + "\nout.server = $('#market-table').innerHTML;"
                + "\nstate.filters.flips = 'ore';"
                + "\nout.oreNote = provenOnly('flips', rows).note;"
                + "\nstate.filters.flips = 'zzzzqq';"
                + "\nout.noneNote = provenOnly('flips', rows).note;"
                + "\nconsole.log(JSON.stringify(out));")
        out = json.loads(self.run_js(code))
        self.assertIn('Nothing matches "zzzzqq"', out["filtered"])
        self.assertIn("see all 2", out["filtered"])
        self.assertNotIn("No proven flips", out["filtered"])
        self.assertIn("No proven flips right now.", out["empty"])
        self.assertIn("No items match.", out["server"])
        self.assertIn("<b>1</b> more opportunity is hidden", out["oreNote"])  # Iron Ore, not Silk Cloth
        self.assertEqual(out["noneNote"], "")

    def test_gathering_and_forever_show_loading_and_errors(self):
        """Gathering and Forever have no #<tab>-table: their spinner and errors go in the
        routes and crates tables, and the cards under them hide while there's no data."""
        code = (FAKE_DOM + "const state = { tab: 'gathering', data: {} };\n"
                + "const loaders = { gathering: async () => { throw new Error('Server exploded'); } };\n"
                + "let answer; const api = () => new Promise((r) => { answer = r; });\n"
                + js_code("TAB_TABLE", "tabTable", "SUB_CARDS", "function hideSubCards", "function loadTab", "function cached")
                + "\n(async () => {"
                + "\n  await loadTab();"
                + "\n  const out = { gathering: $('#routes-table').innerHTML, gatherCards: SUB_CARDS.gathering.map((s) => $(s).hidden) };"
                + "\n  state.tab = 'forever';"
                + "\n  const pending = cached('forever', 'forever', false);"
                + "\n  out.forever = $('#crates-table').innerHTML;"
                + "\n  out.foreverCards = SUB_CARDS.forever.map((s) => $(s).hidden);"
                + "\n  out.wrong = ['#gathering-table', '#forever-table'].map((s) => $(s).innerHTML);"
                + "\n  answer({ ok: 1 }); await pending;"
                + "\n  console.log(JSON.stringify(out));"
                + "\n})();")
        out = json.loads(self.run_js(code))
        self.assertIn("Server exploded", out["gathering"])
        self.assertTrue(all(out["gatherCards"]))
        self.assertIn("spinner", out["forever"])
        self.assertTrue(all(out["foreverCards"]))
        self.assertEqual(out["wrong"], ["", ""])

    def test_item_drawer_never_shows_another_items_numbers(self):
        """Opening an item empties the drawer until its numbers arrive; a failed load says so
        and keeps nothing from before; a late answer for an item no longer open is dropped."""
        code = (FAKE_DOM + "let chart = null; const TZ = 0; const store = () => null; const document = { body: { style: {} } };\n"
                + "const state = { drawer: null };\n"
                + "const rendered = []; function renderDrawer() { rendered.push([state.drawer.key, state.drawer.data.name]); }\n"
                + "const answers = {}; const api = (path) => new Promise((ok, no) => { answers[path.split('&')[0]] = { ok, no }; });\n"
                + js_code("function openItem", "function clearDrawer", "function loadDrawer")
                + "\n(async () => {"
                + "\n  $('#d-stats').innerHTML = 'Cheapest now 9g (the last item)';"
                + "\n  const a = openItem('111');"
                + "\n  const out = { loadingTitle: $('#d-name').textContent, loadingStats: $('#d-stats').innerHTML };"
                + "\n  const b = openItem('222');"
                + "\n  answers['item?key=222'].ok({ name: 'B' }); await b;"
                + "\n  answers['item?key=111'].ok({ name: 'A' }); await a;"
                + "\n  out.rendered = rendered;"
                + "\n  $('#d-stats').innerHTML = 'Cheapest now 1g (item B)';"
                + "\n  const c = openItem('333');"
                + "\n  answers['item?key=333'].no(new Error('unknown item')); await c;"
                + "\n  out.failTitle = $('#d-name').textContent; out.failSub = $('#d-sub').textContent; out.failStats = $('#d-stats').innerHTML;"
                + "\n  console.log(JSON.stringify(out));"
                + "\n})();")
        out = json.loads(self.run_js(code))
        self.assertEqual((out["loadingTitle"], out["loadingStats"]), ("Loading…", ""))
        self.assertEqual(out["rendered"], [["222", "B"]])  # item A's late answer never rendered
        self.assertEqual(out["failTitle"], "Couldn't load this item.")
        self.assertEqual(out["failSub"], "unknown item")
        self.assertEqual(out["failStats"], "")

    def test_header_says_when_the_app_stops_answering(self):
        """Two failed polls in a row: the header stops showing a frozen "Prices from 5 min ago"
        and a warning says the app isn't answering; a sign-in prompt isn't a failure; the next
        answer puts everything back."""
        status = {"houses": {"home": {"last_ts": 1}, "blackwater": {"last_ts": 1}}, "job": {"running": False, "finished_at": 0},
                  "items_cached": 1}
        code = (FAKE_DOM + "const setTimeout = () => 0; const clearTimeout = () => {};\n"
                + f"const state = {{ status: {json.dumps(status)}, data: {{}} }};\n"
                + "let mode = 'up';\n"
                + "async function api() { if (mode === 'down') throw new TypeError('Failed to fetch');"
                + " if (mode === 'login') { const e = new Error('Sign in first.'); e.login = true; throw e; } return state.status; }\n"
                + "function renderStatus() { $('#data-age').textContent = 'Prices from 5 min ago'; $('#warnings').innerHTML = ''; }\n"
                + "function loadTab() {}\n"
                + "let pollTimer = null, wasRunning = false, dataStamp = null;\n"
                + js_code("function loadStatus", "function stampOf", "function poll", "function serverLost")
                + "\n(async () => {"
                + "\n  await loadStatus(); const out = {};"
                + "\n  mode = 'down'; await poll(); out.one = [$('#data-age').textContent, $('#warnings').innerHTML];"
                + "\n  await poll(); out.two = [$('#data-age').textContent, $('#warnings').innerHTML];"
                + "\n  mode = 'up'; await poll(); out.back = [$('#data-age').textContent, $('#warnings').innerHTML];"
                + "\n  mode = 'login'; await poll(); await poll(); out.login = [$('#data-age').textContent, $('#warnings').innerHTML];"
                + "\n  console.log(JSON.stringify(out));"
                + "\n})();")
        out = json.loads(self.run_js(code))
        self.assertEqual(out["one"], ["Prices from 5 min ago", ""])  # one miss can be a restart
        self.assertTrue(out["two"][0].startswith("Last heard from the app at "), out["two"][0])
        self.assertIn("Can't reach WoW Gold Finder", out["two"][1])
        self.assertEqual(out["back"], ["Prices from 5 min ago", ""])
        self.assertEqual(out["login"], ["Prices from 5 min ago", ""])

    def test_farming_empty_text_follows_has_data(self):
        """Gold and XP with no rows: "no creature data" only when there is none; otherwise
        nothing around the level asked for."""
        code = (FAKE_DOM + js_function("farmEmpty")
                + "\nconsole.log(JSON.stringify([farmEmpty({ has_data: false, level: 80 }), farmEmpty({ has_data: true, level: 80 })]));")
        none, empty = json.loads(self.run_js(code))
        self.assertIn("No creature data yet", none)
        self.assertNotIn("No creature data", empty)
        self.assertIn("level 80", empty)


if __name__ == "__main__":
    unittest.main()


class VersionsInStep(unittest.TestCase):
    def test_page_app_and_addon_say_the_same_version(self):
        """The page compares its own version with the app's and offers a restart when they
        differ, so a release that forgets to bump one shows a false "restart" banner."""
        from wowgold.version import VERSION
        root = APP_JS.parent.parent
        ui = re.search(r"^const UI_VERSION = '([^']+)'", APP_JS.read_text(), re.M)
        core = re.search(r'^ns\.version = "([^"]+)"', (root / "addon" / "WoWGoldFinder" / "Core.lua").read_text(), re.M)
        self.assertEqual(ui and ui.group(1), VERSION, "web/app.js UI_VERSION")
        self.assertEqual(core and core.group(1), VERSION, "addon Core.lua ns.version")
        for toc in (root / "addon" / "WoWGoldFinder").glob("*.toc"):
            self.assertIn(f"## Version: {VERSION}\n", toc.read_text(), toc.name)

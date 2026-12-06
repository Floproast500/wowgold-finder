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
    m = re.search(r"^(?:const|let) %s = .*?;$" % re.escape(name), src, re.S | re.M)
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
  const attrs = {};
  return { sel, innerHTML: '', textContent: '', hidden: false, className: '', dataset: {}, value: '', style: {},
    setAttribute: (k, v) => { attrs[k] = String(v); }, getAttribute: (k) => (k in attrs ? attrs[k] : null),
    classList: { add: (c) => set.add(c), remove: (c) => set.delete(c), contains: (c) => set.has(c),
                 toggle: (c, on) => { if (on === undefined) on = !set.has(c); if (on) set.add(c); else set.delete(c); } } };
}
const $ = (s) => els[s] || (els[s] = fakeEl(s));
const $$ = () => [];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
"""


def table_rows(html):
    """The rows of a table() as [(row attributes, [(cell class, hover text, cell html)])], the
    drill-down rows left out."""
    rows = []
    for attrs, body in re.findall(r'<tr data-row="[^"]*"([^>]*)>(.*?)</tr>', html, re.S):
        cells = re.findall(r'<td class="([^"]*)"(?: title="([^"]*)")?>(.*?)</td>', body, re.S)
        rows.append((attrs, cells))
    return rows


def visible_text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", "", html)).strip()


# the kit (icons, badges, info popups, state panels) and the number formats most views use
KIT = ("icon", "function iconButton", "function badge", "infoSeq", "function infoButton", "STATE_ICON",
       "function stateBlock", "function facts")
FORMAT = ("function money", "function moneyText", "function pct", "function num", "function perDay", "function days",
          "function ago", "fmtWhen", "fmtDay", "fmtTime", "function houseName", "function houseSwatch")
TABLE = ("function matchesFilter", "GLANCE_LONG", "function plainText", "function closeTag", "function topLines", "function glance",
         "function drillFacts", "isPhone", "function firstTag", "function selectHtml", "PAGE_SIZE", "function pager", "function table",
         "function goldText", "pctText", "function minsText")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WebHelpers(unittest.TestCase):
    def run_js(self, code):
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def js(self, names, body, pre=""):
        """Run `body` with the named app.js definitions on the fake page; body sets `out`."""
        code = (FAKE_DOM + pre + "\nif (typeof store === 'undefined') globalThis.store = () => null;\n" + js_code(*names)
                + "\nlet out = {};\n(async () => {\n" + body + "\nconsole.log(JSON.stringify(out));\n})();")
        return json.loads(self.run_js(code))

    def test_drop_chances_show_for_farming_and_the_encyclopedia(self):
        """Farming sends each drop's chance as `rate`, Enemies as `chance`: both show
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
        status = {"has_credentials": True, "houses": {"home": {"last_ts": now - 5 * 3600}}, "job": {"running": False},
                  "background": {"supported": True, "enabled": True}}
        out = self.js(KIT + FORMAT + ("function rangeSpan", "function rangeText", "function rangeDetails", "function rangeChip",
                                     "PRESET_LABEL", "function bannerFor", "function renderBanners", "function renderDataRange"),
                      f"renderDataRange({json.dumps(dr)});"
                      "\nout = [$('#data-range-text').innerHTML, $('#stale-banner').innerHTML, $('#stale-banner').hidden,"
                      f" rangeText({json.dumps(dr)}, true)];",
                      pre=f"const state = {{ status: {json.dumps(status)} }};")
        bar, banner, hidden, short = out
        self.assertFalse(hidden)
        for text in (bar, banner, short):
            self.assertNotIn("1970", text)
            self.assertNotIn("1969", text)
        self.assertIn("No snapshots between", bar)
        self.assertNotIn("No auction data yet", bar)
        self.assertIn("no snapshots in it", banner)
        self.assertEqual(short, "No snapshots in your date range")

    def test_filter_that_hides_every_row_says_so(self):
        """A filter box that hides every row shows 'Nothing matches "…"' with a Clear button,
        not the view's "nothing exists" text; the unproven count only counts rows the filter
        lets through."""
        rows = [{"name": "Copper Ore", "key": "1", "verified": True}, {"name": "Tin Ore", "key": "2", "verified": True},
                {"name": "Silk Cloth", "key": "3", "verified": False}, {"name": "Iron Ore", "key": "4", "verified": False}]
        out = self.js(KIT + TABLE + ("function provenOnly",),
                      f"const rows = {json.dumps(rows)};"
                      "\nconst cols = [{ k: 'name', label: 'Item' }];"
                      "\nstate.filters.flips = 'zzzzqq';"
                      "\ntable('flips', rows.filter((r) => r.verified), cols, { empty: 'No proven flips right now.' });"
                      "\nout.filtered = $('#flips-table').innerHTML;"
                      "\nstate.filters.flips = '';"
                      "\ntable('flips', [], cols, { empty: 'No proven flips right now.' });"
                      "\nout.empty = $('#flips-table').innerHTML;"
                      "\nstate.filters.market = 'zzzzqq';"
                      "\ntable('market', [], cols, { serverFiltered: true, empty: 'No items match.' });"
                      "\nout.server = $('#market-table').innerHTML;"
                      "\nstate.filters.flips = 'ore';"
                      "\nout.oreNote = provenOnly('flips', rows).note;"
                      "\nout.oreHidden = provenOnly('flips', rows).hidden;"
                      "\nstate.filters.flips = 'zzzzqq';"
                      "\nout.noneNote = provenOnly('flips', rows).note;",
                      pre="const state = { filters: {}, sort: {}, limit: {}, expanded: new Set(), showUnproven: false };")
        self.assertIn('Nothing matches "zzzzqq"', out["filtered"])
        self.assertIn("see all 2", out["filtered"])
        self.assertIn('data-act="clear-filter" data-arg="flips"', out["filtered"])
        self.assertNotIn("No proven flips", out["filtered"])
        self.assertIn("No proven flips right now.", out["empty"])
        self.assertIn("No items match.", out["server"])
        self.assertIn("<b>1</b> unproven hidden", out["oreNote"])  # Iron Ore, not Silk Cloth
        self.assertEqual(out["oreHidden"], 1)
        self.assertEqual(out["noneNote"], "")

    def test_gathering_and_deals_show_loading_and_errors(self):
        """Gathering and the Deals sections have no #<tab>-table: their spinner and errors go
        in the routes table and the open deal kind's table, and the cards under them hide
        while there's no data."""
        out = self.js(KIT + ("DEALS", "TAB_TABLE", "tabTable", "SUB_CARDS", "SUB_TEXT", "AUCTION_TABS", "function tabBlocked",
                             "function hideSubCards", "function loadTab", "function cached"),
                      "await loadTab();"
                      "\nout = { gathering: $('#routes-table').innerHTML, gatherCards: SUB_CARDS.gathering.map((s) => $(s).hidden) };"
                      "\nstate.tab = 'deals'; state.opts.deal = 'crates';"
                      "\nconst pending = cached('forever', 'forever', false);"
                      "\nout.crates = $('#crates-table').innerHTML;"
                      "\nout.dealCards = SUB_CARDS.deals.map((s) => $(s).hidden);"
                      "\nout.wrong = ['#gathering-table', '#deals-table', '#forever-table'].map((s) => $(s).innerHTML);"
                      "\nanswer({ ok: 1 }); await pending;",
                      pre="const state = { tab: 'gathering', data: {}, opts: { deal: 'flips' } };\n"
                          "const loaders = { gathering: async () => { throw new Error('Server exploded'); } };\n"
                          "let answer; const api = () => new Promise((r) => { answer = r; });")
        self.assertIn("Server exploded", out["gathering"])
        self.assertIn('data-act="reload-tab"', out["gathering"])
        self.assertTrue(all(out["gatherCards"]))
        self.assertIn("spinner", out["crates"])
        self.assertTrue(all(out["dealCards"]))
        self.assertEqual(out["wrong"], ["", "", ""])

    def test_a_slow_view_never_draws_over_the_one_you_switched_to(self):
        """Switching Craft now -> Coming up (or tabs) while the first is still downloading: the
        late answer is kept for later but doesn't draw over the newer view, and its errors are
        not shown either."""
        out = self.js(KIT + ("DEALS", "TAB_TABLE", "tabTable", "SUB_CARDS", "SUB_TEXT", "AUCTION_TABS", "function tabBlocked",
                             "function hideSubCards", "function loadTab", "function cached"),
                      "const first = loadTab();"
                      "\nstate.opts.craftView = 'soon'; const second = loadTab();"
                      "\nanswers['crafting?view=soon']('soon rows'); await second;"
                      "\nanswers.crafting('now rows'); await first;"
                      "\nout = { table: $('#crafting-table').innerHTML, kept: state.data.crafting };"
                      "\nstate.opts.craftView = 'now'; const third = loadTab(true);"
                      "\nstate.tab = 'plan'; state.opts.craftView = 'soon'; const fourth = loadTab();"
                      "\nfails.crafting(new Error('Server exploded')); await third;"
                      "\nout.afterError = $('#crafting-table').innerHTML;",
                      pre="const state = { tab: 'crafting', data: {}, opts: { craftView: 'now' } };\n"
                          "const answers = {}, fails = {};\n"
                          "const api = (path) => new Promise((ok, no) => { answers[path] = ok; fails[path] = no; });\n"
                          "const loaders = { plan: async () => {}, crafting: async (force) => { const soon = state.opts.craftView === 'soon';"
                          " const d = await cached(soon ? 'crafting:soon' : 'crafting', soon ? 'crafting?view=soon' : 'crafting', force);"
                          " $('#crafting-table').innerHTML = d; } };")
        self.assertEqual(out["table"], "soon rows")
        self.assertEqual(out["kept"], "now rows")
        self.assertNotIn("Server exploded", out["afterError"])

    def test_item_drawer_never_shows_another_items_numbers(self):
        """Opening an item empties the drawer until its numbers arrive; a failed load says so
        and keeps nothing from before; a late answer for an item no longer open is dropped."""
        out = self.js(("TF_KEYS", "function openItem", "function clearDrawer", "function loadDrawer"),
                      "$('#d-lines').innerHTML = 'Cheapest now 9g (the last item)';"
                      "\nconst a = openItem('111');"
                      "\nout = { loadingTitle: $('#d-name').textContent, loadingStats: $('#d-lines').innerHTML };"
                      "\nconst b = openItem('222');"
                      "\nanswers['item?key=222'].ok({ name: 'B' }); await b;"
                      "\nanswers['item?key=111'].ok({ name: 'A' }); await a;"
                      "\nout.rendered = rendered;"
                      "\n$('#d-lines').innerHTML = 'Cheapest now 1g (item B)';"
                      "\nconst c = openItem('333');"
                      "\nanswers['item?key=333'].no(new Error('unknown item')); await c;"
                      "\nout.failTitle = $('#d-name').textContent; out.failSub = $('#d-sub').textContent; out.failStats = $('#d-lines').innerHTML;",
                      pre="let chart = null; const TZ = 0; const document = { body: { style: {} } };\n"
                          "const state = { drawer: null };\n"
                          "const rendered = []; function renderDrawer() { rendered.push([state.drawer.key, state.drawer.data.name]); }\n"
                          "const answers = {}; const api = (path) => new Promise((ok, no) => { answers[path.split('&')[0]] = { ok, no }; });")
        self.assertEqual((out["loadingTitle"], out["loadingStats"]), ("Loading…", ""))
        self.assertEqual(out["rendered"], [["222", "B"]])  # item A's late answer never rendered
        self.assertEqual(out["failTitle"], "Couldn't load this item.")
        self.assertEqual(out["failSub"], "unknown item")
        self.assertEqual(out["failStats"], "")

    def test_drawer_houses_switch_drops_old_numbers_and_late_answers(self):
        """One Houses toggle row: the first house picked draws the candles and the numbers.
        Making another house first empties the numbers at once and reloads; an answer for the
        house shown before is dropped. Adding or removing a compare house doesn't reload."""
        out = self.js(FORMAT + KIT + ("function clearDrawer", "function drawerLoading", "function loadDrawer",
                                      "function renderHouseToggles", "function toggleDrawerHouse"),
                      "state.drawer = { key: '2840', house: 'home', houses: ['home', 'blackwater'], bookHouse: 'home', data: { name: 'old', house_names: {} }, req: 0 };"
                      "\n$('#d-price').innerHTML = '9g';"
                      "\nconst first = loadDrawer();"
                      "\ntoggleDrawerHouse('other');"
                      "\nout.calls = calls.slice(); out.houses = state.drawer.houses.slice();"
                      "\ntoggleDrawerHouse('home');"
                      "\nout.after = { house: state.drawer.house, houses: state.drawer.houses.slice(), price: $('#d-price').innerHTML, data: state.drawer.data, calls: calls.slice() };"
                      "\nout.toggles = $('#d-houses').innerHTML;"
                      "\nanswers[0]({ name: 'home answer' }); answers[1]({ name: 'blackwater answer' }); await first; await new Promise((r) => setTimeout(r, 0));"
                      "\nout.rendered = rendered;",
                      pre="let chart = null; const TZ = 0;\n"
                          "const state = { drawer: null, status: { profile: { faction: 'horde' } } };\n"
                          "const rendered = []; function renderDrawer() { rendered.push(state.drawer.data.name); }\n"
                          "function renderChart() {} function renderBookFor() {}\n"
                          "const calls = [], answers = []; const api = (path) => { calls.push(path.split('&')[1]); return new Promise((ok) => answers.push(ok)); };")
        self.assertEqual(out["calls"], ["house=home"])  # adding a compare house: no reload
        self.assertEqual(out["houses"], ["home", "blackwater", "other"])
        self.assertEqual(out["after"]["house"], "blackwater")
        self.assertEqual(out["after"]["houses"], ["blackwater", "other"])
        self.assertIn("Loading", out["after"]["price"])
        self.assertIsNone(out["after"]["data"])
        self.assertEqual(out["after"]["calls"], ["house=home", "house=blackwater"])
        self.assertIn('data-dhouse="blackwater" aria-pressed="true"', out["toggles"])
        self.assertIn('data-dhouse="home" aria-pressed="false"', out["toggles"])
        self.assertEqual(out["rendered"], ["blackwater answer"])  # the home answer came too late

    CHART_FNS = ("TF_KEYS", "TF_LABEL", "function spanText", "function lastListedText", "function tfButtons",
                 "function pickTimeframe", "function renderChart", "function loadChart", "function drawChart")

    def chart_answer(self, now, has):
        tfs = [{"key": k, "has": k in has, "candles": 5 if k in has else 0, "shown": n, "span": span}
               for k, n, span in (("1h", 72, 72 * 3600), ("3h", 56, 168 * 3600), ("12h", 28, 14 * 86400),
                                  ("1d", 30, 30 * 86400), ("3d", 20, 60 * 86400), ("1w", 8, 56 * 86400))]
        return {"key": "2589", "house": "home", "tf": None, "auto": True, "picked": None, "timeframes": tfs,
                "house_names": {"home": "Horde AH", "other": "Alliance AH", "blackwater": "Blackwater AH"},
                "since": now - 90 * 86400, "houses": {"home": {"last": [now - 40 * 86400 - now % 86400, 1234], "bars": []},
                                                      "other": {"last": None, "bars": []}, "blackwater": {"last": None, "bars": []}}}

    def test_item_chart_timeframes_greyed_remembered_and_late_answers(self):
        """The item chart's timeframes (G2): Auto first; one with nothing in its window greyed,
        saying when the item was last listed; picking a greyed one does nothing; a pick is
        remembered; a chart answer for an earlier pick is dropped."""
        now = 1_800_000_000
        base = self.chart_answer(now, ("1d", "3d", "1w"))
        out = self.js(KIT + FORMAT + self.CHART_FNS,
                      f"const base = {json.dumps(base)};"
                      "\nstate.drawer = { key: '2589', house: 'home', houses: ['home'], tf: 'auto', data: {}, chart: null };"
                      "\nrenderChart();"
                      "\nanswers[0]({ ...base, tf: '1d', picked: '1d' }); await tick();"
                      "\nout.buttons = $('#d-interval').innerHTML; out.drawn = drawn.slice();"
                      "\npickTimeframe('1h');"
                      "\nout.afterGreyed = [calls.length, state.drawer.tf, store('wowgold.tf')];"
                      "\npickTimeframe('3d'); pickTimeframe('1w');"
                      "\nout.calls = calls.slice(); out.stored = store('wowgold.tf');"
                      "\nanswers[2]({ ...base, tf: '1w', auto: false }); answers[1]({ ...base, tf: '3d', auto: false }); await tick();"
                      "\nout.shown = state.drawer.chart.tf; out.buttons2 = $('#d-interval').innerHTML;"
                      "\nrenderChart(); out.cached = calls.length;",
                      pre="let chart = null; const tzShift = (t) => t;\n"
                          "const state = { drawer: null, status: { profile: { faction: 'horde' } } };\n"
                          "const stored = {}; function store(k, v) { if (v === undefined) return stored[k] ?? null; stored[k] = v; return null; }\n"
                          "const drawn = []; function renderLines() { drawn.push('lines'); }\n"
                          "const calls = [], answers = []; const api = (path) => { calls.push(path); return new Promise((ok) => answers.push(ok)); };\n"
                          "const tick = () => new Promise((r) => setTimeout(r, 0));")
        buttons = dict(re.findall(r'data-v="(\w+)" class="([^"]*)"', out["buttons"]))
        self.assertEqual(list(buttons), ["auto", "1h", "3h", "12h", "1d", "3d", "1w"])
        self.assertEqual(buttons["auto"], "on")
        self.assertEqual([k for k, c in buttons.items() if "greyed" in c], ["1h", "3h", "12h"])
        self.assertIn('aria-disabled="true" title="Not listed in the last 3 days; last listed', out["buttons"])
        self.assertIn("Candles of a day (24h, UTC): 30 in view, the last 30 days", out["buttons"])
        self.assertIn("Candles of a week, from the Tuesday reset: 8 in view, the last 8 weeks", out["buttons"])
        self.assertIn("The finest candles that show this item&#39;s moves: 1d now.", out["buttons"])
        self.assertEqual(out["afterGreyed"], [1, "auto", None])  # greyed: no request, nothing stored
        self.assertEqual(out["calls"], ["chart?key=2589&house=home&tf=auto", "chart?key=2589&house=home&tf=3d",
                                        "chart?key=2589&house=home&tf=1w"])
        self.assertEqual(out["stored"], "1w")
        self.assertEqual(out["shown"], "1w")  # the 3d answer came after the 1w pick: dropped
        self.assertIn('data-v="1w" class="on"', out["buttons2"])
        self.assertEqual(out["cached"], 3)  # drawing again uses the chart it has

    def test_item_chart_with_nothing_to_draw_says_when_it_was_listed(self):
        """No candles in any timeframe: the chart says when each house last listed the item, or
        since when it was never listed (and that it binds when picked up); never "check back"."""
        now = 1_800_000_000
        seen = self.chart_answer(now, ())
        never = self.chart_answer(now, ())
        never["houses"]["home"]["last"] = None
        out = self.js(KIT + FORMAT + self.CHART_FNS,
                      "for (const [k, c, bop] of [['seen', seen, false], ['never', never, false], ['bop', never, true]]) {"
                      "\n  state.drawer = { key: '2589', house: 'home', houses: ['home', 'blackwater'], tf: 'auto', data: { sources: { bop } }, chart: { ...c, ask: 'auto' } };"
                      "\n  renderChart(); out[k] = $('#d-chart').innerHTML; }"
                      "\nout.calls = calls.length;",
                      pre=f"let chart = null; const tzShift = (t) => t; const seen = {json.dumps(seen)}, never = {json.dumps(never)};\n"
                          "const state = { drawer: null, status: { profile: { faction: 'horde' } } };\n"
                          "const calls = []; const api = (path) => { calls.push(path); return new Promise(() => {}); };")
        self.assertEqual(out["calls"], 0)
        self.assertIn("Not listed at any auction house in the last 60 days", out["seen"])
        self.assertRegex(visible_text(out["seen"]), r"Horde AH: last listed .+ at 12s 34c")
        self.assertIn("Never listed at an auction house since", out["never"])
        self.assertNotIn("Binds when picked up", out["never"])
        self.assertIn("Binds when picked up", out["bop"])
        for html in out.values():
            self.assertNotIn("check back", str(html).lower())

    def test_chart_carries_the_last_price_through_gaps(self):
        """Hours with no listing keep their place on the time axis with the last close carried
        forward, from the candle before the gap; a candle between two gaps doesn't jump."""
        out = self.js(("function carryLine",),
                      "const bars = [[10, 0, 0, 0, 1], [11, 0, 0, 0, 2], [14, 0, 0, 0, 3], [16, 0, 0, 0, 4]];"
                      "\nout = carryLine([10, 11, 12, 13, 14, 15, 16], new Map(bars.map((b) => [b[0], b])));")
        self.assertEqual(out, [None, 2, 2, 2, None, 3, None])

    def test_item_drawer_top_lines_and_sources(self):
        """The drawer's top follows the addon's item view (F10): the item's facts on one line,
        a line a house (value, cheapest, buyers paid, sold a day, listed; a house not listing it
        says when it last did), how sure; Sources as rows that open creatures and containers."""
        now = 1_800_000_000
        d = {"key": "2589", "variant": False, "house_names": {"home": "Horde AH", "other": "Alliance AH", "blackwater": "Blackwater AH"},
             "item": {"id": 2589, "name": "Linen Cloth", "quality": "COMMON", "item_class": "Trade Goods", "item_subclass": "Cloth",
                      "level": 5, "binding": None, "stackable": 1, "sell_price": 13},
             "current": {"price": 1500, "evidence": "sold", "recent_sold": 1450},
             "compare": {"home": {"current": {"price": 1500, "min_price": 1400, "qty": 220, "sold_per_day": 31.5, "sold_price": 1480, "listings": 12, "exposure_h": 80}},
                         "other": {"current": {"price": None, "min_price": None, "qty": 0}},
                         "blackwater": {"current": {"price": 2000, "min_price": 1900, "qty": 5, "sold_per_day": None, "exposure_h": 30}}},
             "sources": {"bop": False, "vendor": {"name": "Bob the Vendor", "price": 1500}, "craft": {"profession": "Tailoring", "skill": 75, "cost": 2500},
                         "world": 10, "drops": [{"npc": 3, "name": "Flesh Eater", "chance": 0.25}],
                         "containers": [{"id": 900030, "name": "Sack", "chance": 0.055}], "quests": ["The Defias Brotherhood"]}}
        out = self.js(KIT + FORMAT + ("function lastListedText", "BIND_TEXT", "grey", "function itemFactsLine", "function renderLines",
                                      "function sectionRow", "function renderSources"),
                      f"const d = {json.dumps(d)};"
                      f"\nstate.drawer = {{ key: '2589', house: 'home', chart: {{ houses: {{ other: {{ last: [{now - 3 * 86400 - now % 86400}, 990] }} }} }} }};"
                      "\nout.facts = itemFactsLine(d); renderLines(d); out.lines = $('#d-lines').innerHTML;"
                      "\nrenderSources(d); out.sources = $('#d-sources').innerHTML;"
                      "\nd.sources.craft.skill_exact = false; renderSources(d); out.est = $('#d-sources').innerHTML;"
                      "\nrenderSources({ sources: { bop: true } }); out.none = $('#d-sources').innerHTML;",
                      pre="const state = { drawer: null, status: { profile: { faction: 'horde' } } };")
        self.assertEqual(visible_text(out["facts"]), "Common · Trade Goods, Cloth · item level 5 · stacks · a merchant pays 13c · item 2589")
        lines = [visible_text(x) for x in re.findall(r'<div class="d-line[^"]*"[^>]*>(.*?)</div>', out["lines"])]
        self.assertEqual(lines[0], "Horde AH value 15s · cheapest 14s · buyers paid 14s 80c · 32 sold a day · 220 listed")
        self.assertRegex(lines[1], r"^Alliance AH not listed now; last listed .+ at 9s 90c$")
        self.assertEqual(lines[2], "Blackwater AH value 20s · cheapest 19s · no sales in 30h · 5 listed")
        self.assertEqual(lines[3], "Proven: sales seen at Horde AH")
        self.assertIn('class="d-line main" title="Horde AH&#10;12 prices listed', out["lines"].replace("\n", "&#10;"))
        rows = [(visible_text(a), visible_text(b)) for a, b in re.findall(
            r'<div class="row-item"[^>]*><div class="row-main">(.*?)</div><span class="row-num">(.*?)</span></div>', out["sources"])]
        self.assertEqual(rows, [("Bob the Vendor sells it", "15s"), ("Tailoring 75 crafts it", "25s"), ("Flesh Eater drops it", "25.0%"),
                                ("World drop from creatures of level 10 and up", ""), ("Sack holds it", "5.5%"),
                                ("The Defias Brotherhood quest reward", "")])
        self.assertIn("Tailoring ~75 crafts it", visible_text(out["est"]))  # (an estimated skill, as in the addon)
        self.assertIn('data-creature="3" data-creature-name="Flesh Eater"', out["sources"])
        self.assertIn('data-item="900030"', out["sources"])
        self.assertIn("Binds when picked up", out["none"])

    def test_item_drawer_used_in_drops_in_description(self):
        """The item view's three sections, as the addon has them (its words, its order, from the API):
        Used in rows show all of it (the item made, the profession, the skill, where to learn it, the
        amount), five then "+N more"; Drops in rows a zone, its chance and its label; the item's text
        (flavor gold, Use: lines green, a fact line grey), three lines then the rest on hover; a section
        switched off isn't there."""
        used = [{"recipe_id": 10 + i, "item_id": 2996 if i else None, "name": "Bolt of Linen Cloth" if i else "Enchant Bracer",
                 "qty": 2, "profession": "Tailoring" if i else "Enchanting", "mine": bool(i), "skill_text": f"~{i * 10 + 1}",
                 "where": "Trainer: Someone, Stormwind City", "others": [{"item_id": 2320, "name": "Coarse Thread", "qty": 1}] if i == 1 else [],
                 "out_qty": 1, "expected": 1250 if i == 1 else None} for i in (1, 2, 3, 4, 5, 6, 0)]  # (the API's order)
        drops = [{"name": "Westfall", "kind": "zone", "npc": 2003, "verified": True, "tag": "verified", "chance_text": "100.0%",
                  "tip": ["Westfall", "Hogger: 100.0%, verified"]},
                 {"name": "Elwynn Forest (mining)", "kind": "mining", "npc": None, "verified": False, "tag": "assumption",
                  "chance_text": "45.0%", "tip": ["Elwynn Forest (mining)", "Copper Vein: 45.0% a node, 5 here"]},
                 {"name": "World drop, level 20+", "kind": "world", "npc": None, "verified": None, "tag": None, "chance_text": "",
                  "tip": ["World drop, level 20+"]}]
        d = {"used_in": used, "used_in_shown": 5, "drops_in": drops,
             "description": {"lines": ['"Old."', "Use: Heals.", "Equip: Shines.", "Chance on hit: Burns."], "kind": "game", "note": None}}
        out = self.js(KIT + FORMAT + ("grey", "function sectionRow", "function moreRow", "function descriptionHtml",
                                      "function renderDescription", "function renderUsedIn", "function usedInHtml",
                                      "function renderDropsIn", "function dropsInHtml"),
                      f"const d = {json.dumps(d)};"
                      "\nrenderUsedIn(d); out.used = $('#d-usedin').innerHTML; out.usedHidden = $('#d-usedin-sec').hidden;"
                      "\nstate.drawer.more = { usedin: true }; renderUsedIn(d); out.all = $('#d-usedin').innerHTML;"
                      "\nrenderDropsIn(d); out.drops = $('#d-dropsin').innerHTML;"
                      "\nrenderDescription(d); out.desc = $('#d-desc').innerHTML;"
                      "\nrenderDescription({ description: { lines: ['Cloth. Merchants pay 13c.'], kind: 'facts' } }); out.facts = $('#d-desc').innerHTML;"
                      "\nrenderUsedIn({ used_in: null }); out.off = $('#d-usedin-sec').hidden;"
                      "\nrenderDropsIn({ drops_in: [] }); out.none = $('#d-dropsin').innerHTML;",
                      pre="const state = { drawer: { key: '2589' }, status: { profile: {} } };")
        rows = re.findall(r'<div class="row-item"( title="[^"]*")?><div class="row-main"><span>(.*?)</span></div>(.*?)<span class="row-num">(.*?)</span></div>',
                          out["used"])
        self.assertEqual([(visible_text(r[1]), r[3]) for r in rows][:2],
                         [("Bolt of Linen Cloth Tailoring ~11 Trainer: Someone, Stormwind City", "x2"),
                          ("Bolt of Linen Cloth Tailoring ~21 Trainer: Someone, Stormwind City", "x2")])
        self.assertEqual(len(rows), 5)
        self.assertIn("+2 more", out["used"])
        self.assertFalse(out["usedHidden"])
        self.assertIn("Also needs 1 Coarse Thread&#10;Crafting&#39;s expected profit: 12s 50c".replace("&#39;", "'"),
                      out["used"].replace("\n", "&#10;").replace("&#39;", "'"))
        self.assertIn('data-item="2996"', out["used"])
        self.assertNotIn("+2 more", out["all"])
        self.assertIn("Enchant Bracer Enchanting ~1", visible_text(out["all"]))
        self.assertIn(": not one of your professions", out["all"])
        drop_rows = re.findall(r'<div class="row-main"><span>(.*?)</span></div>(.*?)<span class="row-num">(.*?)</span>', out["drops"])
        self.assertEqual([(visible_text(a), visible_text(b), c) for a, b, c in drop_rows],
                         [("Westfall", "verified", "100.0%"), ("Elwynn Forest (mining)", "assumption", "45.0%"),
                          ("World drop, level 20+", "", "")])
        self.assertIn('data-creature="2003"', out["drops"])
        self.assertIn('data-act="go" data-arg="gathering"', out["drops"])
        self.assertIn('<div class="flavor">"Old."</div><div class="spell">Use: Heals.</div><div class="spell">Equip: Shines.</div>',
                      out["desc"].replace("&quot;", '"'))
        self.assertNotIn("Burns", visible_text(out["desc"]))
        self.assertIn("Chance on hit: Burns.", out["desc"])  # (on hover)
        self.assertIn('<div class="muted">Cloth. Merchants pay 13c.</div>', out["facts"])
        self.assertTrue(out["off"])
        self.assertIn("It drops nowhere the app knows of.", out["none"])

    def test_an_item_rows_drill_down_shows_its_text_used_in_and_drops_in(self):
        """A row's drill-down that shows an item (a deal, a craft, a market row) shows the item's own
        under the row's, as the addon's details do: its text, Used in and Drops in, from the item's API
        answer and the drawer's own renderers (the same rows); "+N more" shows a list in full there; a
        section switched off isn't there, and a row that isn't an item has none."""
        used = [{"recipe_id": 10 + i, "item_id": 2996, "name": "Bolt of Linen Cloth", "qty": 2, "profession": "Tailoring",
                 "mine": True, "skill_text": f"~{i * 10 + 1}", "where": "Trainer: Someone, Stormwind City", "others": [],
                 "out_qty": 1, "expected": None} for i in range(7)]
        drops = [{"name": "Westfall", "kind": "zone", "npc": 2003, "verified": True, "tag": "verified", "chance_text": "100.0%",
                  "tip": ["Westfall", "Hogger: 100.0%, verified"]}]
        d = {"used_in": used, "used_in_shown": 5, "drops_in": drops,
             "description": {"lines": ['"Old."', "Use: Heals."], "kind": "game", "note": None}}
        rows = [{"key": "2589", "name": "Linen Cloth", "profit": 500, "why": "a long reason " * 3},
                {"key": "x", "name": "A task", "profit": 100, "why": "short"}]
        cols = ("[{ k: 'name', label: 'Item', fmt: (r) => r.key === 'x' ? r.name : `<span class=\"item\" data-item=\"${r.key}\">${r.name}</span>` },"
                " { k: 'profit', label: 'Profit', num: true }, { k: 'why', label: 'Why' }]")
        out = self.js(KIT + FORMAT + TABLE + ("grey", "function sectionRow", "function moreRow", "function descriptionHtml",
                                              "function renderDescription", "function renderUsedIn", "function usedInHtml",
                                              "function renderDropsIn", "function dropsInHtml", "DRILL_KEEP_MS", "drillItems",
                                              "function drillItemHtml", "function fillDrillItems", "function drillMore"),
                      f"const d = {json.dumps(d)}; const rows = {json.dumps(rows)}; const cols = {cols};"
                      "\n$('#d-usedin-sec .section-head').outerHTML = '<div class=\"section-head\"><h3>Used in</h3></div>';"
                      "\n$('#d-dropsin-sec .section-head').outerHTML = '<div class=\"section-head\"><h3>Drops in</h3></div>';"
                      "\nstate.expanded.add('t:2589'); state.expanded.add('t:x'); table('t', rows, cols, {}); out.open = $('#t-table').innerHTML;"
                      "\nanswer = d; const box = { dataset: { drillItem: '2589' }, innerHTML: '' };"
                      "\nconst root = { querySelectorAll: () => [box] };"
                      "\nawait fillDrillItems(root); out.drill = box.innerHTML; out.asked = asked.slice();"
                      "\nawait fillDrillItems(root); out.askedAgain = asked.length;"
                      "\nstate.drawer = { more: {} }; renderUsedIn(d); out.drawerUsed = $('#d-usedin').innerHTML;"
                      "\nrenderDropsIn(d); out.drawerDrops = $('#d-dropsin').innerHTML; renderDescription(d); out.drawerDesc = $('#d-desc').innerHTML;"
                      "\ndrillMore({ dataset: { arg: 'usedin' }, closest: () => box }); out.more = box.innerHTML;"
                      "\ndrillItems.clear(); answer = { ...d, used_in: null, description: null }; await fillDrillItems(root); out.off = box.innerHTML;",
                      pre="const state = { filters: {}, sort: {}, expanded: new Set(), drawer: null, status: { profile: {} } };\n"
                          "const TZ = 0; const asked = []; let answer = null;\n"
                          "async function api(path) { asked.push(path); return answer; }")
        # the item row's drill-down has a place for the item's own; the row that isn't an item has none
        self.assertEqual(out["open"].count('data-drill-item="2589"'), 1)
        self.assertEqual(out["open"].count("data-drill-item="), 1)
        self.assertEqual(out["asked"], ["item?key=2589&part=own"])
        self.assertEqual(out["askedAgain"], 1)  # (kept a few minutes: opening it again asks nothing)
        # the drawer's rows, word for word: the text, Used in (five, then "+2 more"), Drops in
        self.assertIn(out["drawerDesc"], out["drill"])
        self.assertIn(out["drawerUsed"].replace('data-act="more"', 'data-act="drill-more"'), out["drill"])
        self.assertIn(out["drawerDrops"], out["drill"])
        self.assertIn("<h3>Used in</h3>", out["drill"])
        self.assertIn("<h3>Drops in</h3>", out["drill"])
        self.assertIn('data-act="drill-more" data-arg="usedin"', out["drill"])
        self.assertLess(out["drill"].index("Used in"), out["drill"].index("Drops in"))
        self.assertNotIn("+2 more", out["more"])
        self.assertEqual(out["more"].count('class="row-item"'), 8)  # (7 recipes and the 1 zone)
        # switched off (the API sends none): not there
        self.assertNotIn("Used in", out["off"])
        self.assertNotIn("Old.", out["off"])
        self.assertIn("Drops in", out["off"])

    def test_header_says_when_the_app_stops_answering(self):
        """Two failed polls in a row: the data bar says when the app was last heard from and a
        banner says it isn't answering, with Try again; a sign-in prompt isn't a failure; the
        next answer puts everything back."""
        status = {"houses": {"home": {"last_ts": 1}, "blackwater": {"last_ts": 1}}, "job": {"running": False, "finished_at": 0},
                  "items_cached": 1}
        out = self.js(KIT + ("function loadStatus", "function stampOf", "function poll", "function serverLost"),
                      "await loadStatus();"
                      "\nconst seen = () => [$('#data-heard').hidden, $('#data-heard').textContent, $('#warnings').innerHTML];"
                      "\nmode = 'down'; await poll(); out.one = seen();"
                      "\nawait poll(); out.two = seen();"
                      "\nmode = 'up'; await poll(); out.back = seen();"
                      "\nmode = 'login'; await poll(); await poll(); out.login = seen();",
                      pre="const setTimeout = () => 0; const clearTimeout = () => {};\n"
                          f"const state = {{ status: {json.dumps(status)}, data: {{}} }};\n"
                          "let mode = 'up';\n"
                          "async function api() { if (mode === 'down') throw new TypeError('Failed to fetch');"
                          " if (mode === 'login') { const e = new Error('Sign in first.'); e.login = true; throw e; } return state.status; }\n"
                          "function renderStatus() { $('#data-heard').hidden = true; $('#warnings').innerHTML = ''; }\n"
                          "function loadTab() {}\n"
                          "let pollTimer = null, wasRunning = false, dataStamp = null;")
        self.assertEqual(out["one"], [True, "", ""])  # one miss can be a restart
        self.assertFalse(out["two"][0])
        self.assertTrue(out["two"][1].startswith("Last heard from the app at "), out["two"][1])
        self.assertIn("Can't reach WoW Gold Finder", out["two"][2])
        self.assertIn('data-act="retry"', out["two"][2])
        self.assertEqual(out["back"][0], True)
        self.assertEqual(out["back"][2], "")
        self.assertEqual(out["login"][0], True)
        self.assertEqual(out["login"][2], "")

    def test_farming_empty_text_follows_has_data(self):
        """Gold and XP with no rows: "no creature data" only when there is none; otherwise
        nothing around the level asked for."""
        code = (FAKE_DOM + js_function("farmEmpty")
                + "\nconsole.log(JSON.stringify([farmEmpty({ has_data: false, level: 80 }), farmEmpty({ has_data: true, level: 80 })]));")
        none, empty = json.loads(self.run_js(code))
        self.assertIn("No creature data", none)
        self.assertNotIn("No creature data", empty)
        self.assertIn("level 80", empty)

    def test_not_live_banner_is_worded_by_its_cause(self):
        """One banner, worded by why prices aren't live (STATES.md STALE / SAMPLE_DATA): no key
        (Open Settings; on a phone, "on your PC"), downloads failing (Details lists them), catching
        up, only collecting while the app runs, Blizzard late. Live again says so once. Fresh
        bundled data without a key still asks for the key."""
        now = 1_800_000_000
        old = {"from": now - 3 * 86400, "to": now - 5 * 3600, "newest": now - 5 * 3600, "live": False, "filter": {"preset": "all"}}
        base = {"has_credentials": True, "houses": {"home": {}}, "job": {"running": False}, "next_check_at": now + 600,
                "background": {"supported": True, "enabled": True}, "last_refresh": now - 60}
        cases = {
            "nokey": dict(base, has_credentials=False),
            "phone": dict(base, has_credentials=False, remote_session=True),
            "failing": dict(base, download_errors=[{"house": "Blackwater AH", "feed": "auctions", "error": "HTTP 503", "at": now - 300}]),
            "catching": dict(base, job={"running": True, "message": "Downloading Horde AH"}),
            "bgoff": dict(base, background={"supported": True, "enabled": False}, last_refresh=now - 6 * 3600),
            "late": base,
        }
        live = dict(old, live=True, newest=now - 600)
        out = self.js(KIT + FORMAT + ("function bannerFor", "function renderBanners"),
                      f"const cases = {json.dumps(cases)};"
                      f"\nfor (const [k, st] of Object.entries(cases)) out[k] = bannerFor(st, {json.dumps(old)});"
                      f"\nout.live = bannerFor(cases.late, {json.dumps(live)});"
                      f"\nout.liveNoKey = bannerFor(cases.nokey, {json.dumps(live)});"
                      f"\nstate.status = cases.late; state.dataRange = {json.dumps(old)}; renderBanners();"
                      f"\nstate.dataRange = {json.dumps(live)}; renderBanners(); out.again = $('#stale-banner').innerHTML;"
                      "\nrenderBanners(); out.againStill = $('#stale-banner').innerHTML;"
                      "\nstate.liveAgain = false; renderBanners(); out.dismissed = $('#stale-banner').hidden;",
                      pre="const state = {}; const kv = {}; const store = (k, v) => { if (v === undefined) return kv[k] ?? null; kv[k] = v; return null; };")
        self.assertEqual(out["nokey"]["title"], "Prices from the snapshot that came with the app")
        self.assertIn("Add your API key for current prices.", out["nokey"]["body"])
        self.assertEqual(out["nokey"]["action"]["act"], "setup")
        self.assertIsNone(out["phone"]["action"])
        self.assertIn("on your PC", out["phone"]["body"])
        self.assertIn("Downloads from Blizzard are failing", out["failing"]["body"])
        self.assertIn("Blackwater AH", out["failing"]["details"])
        self.assertIn("HTTP 503", out["failing"]["details"])
        self.assertIn("Catching up now", out["catching"]["body"])
        self.assertIn("only collected while the app runs", out["bgoff"]["body"])
        self.assertEqual(out["bgoff"]["action"]["act"], "setup")
        self.assertIn("Blizzard hasn't published a newer snapshot", out["late"]["body"])
        self.assertIn("checks again at", out["late"]["body"])
        self.assertNotIn("Add your", out["late"]["body"])  # a saved key never gets "add your key"
        for k in ("failing", "catching", "bgoff", "late"):
            self.assertTrue(out[k]["title"].startswith("Not live: newest snapshot"), k)
        self.assertIsNone(out["live"])
        # bundled data that is still fresh: no "not live", but the key is still needed for newer prices
        self.assertEqual(out["liveNoKey"]["title"], "Add your Blizzard API key")
        self.assertIn("download newer snapshots", out["liveNoKey"]["body"])
        self.assertEqual(out["liveNoKey"]["action"]["act"], "setup")
        self.assertIn("Live again", out["again"])
        self.assertIn("Live again", out["againStill"])
        self.assertTrue(out["dismissed"])

    def test_bundled_data_shows_without_a_key(self):
        """H7: with no API key but snapshots on disk every tab shows them (the banner says
        they aren't live); only with no data at all do the tabs ask for the key. The app
        lands on Plan, or on Settings when there's no key and no data (L11)."""
        st_data = {"has_credentials": False, "houses": {"home": {"last_ts": 1_700_000_000}}, "job": {"running": False}}
        st_none = {"has_credentials": False, "houses": {"home": {"last_ts": None}}, "job": {"running": False}}
        out = self.js(KIT + ("function rangeSpan", "fmtWhen", "function feedBanner", "function noData", "AUCTION_TABS", "function tabBlocked",
                             "TABS", "OLD_TABS", "function landingTab"),
                      f"state.status = {json.dumps(st_data)};"
                      "\nout.withData = ['plan', 'market', 'deals', 'farming'].map(tabBlocked);"
                      "\nout.landData = landingTab(state.status, '');"
                      f"\nstate.status = {json.dumps(st_none)};"
                      "\nout.noData = tabBlocked('plan'); out.farmingNoData = tabBlocked('farming');"
                      "\nout.landNone = landingTab(state.status, 'market');"
                      f"\nout.stored = landingTab({json.dumps(dict(st_data, has_credentials=True))}, 'crafting');"
                      f"\nout.old = landingTab({json.dumps(dict(st_data, has_credentials=True))}, 'trends');"
                      f"\nout.junk = landingTab({json.dumps(dict(st_data, has_credentials=True))}, 'nonsense');",
                      pre="const state = {};")
        self.assertEqual(out["withData"], [None, None, None, None])
        self.assertIn("Add your Blizzard API key", out["noData"])
        self.assertIn('data-act="setup"', out["noData"])
        self.assertIsNone(out["farmingNoData"])
        self.assertEqual(out["landData"], "plan")
        self.assertEqual(out["landNone"], "setup")
        self.assertEqual(out["stored"], "crafting")
        self.assertEqual(out["old"], "trends")  # showTab maps it to Patterns
        self.assertEqual(out["junk"], "plan")

    def test_shared_prices_without_a_key(self):
        """E: with no key and the shared prices on, nothing asks for a key while they keep the prices
        live; the banners say what the shared prices are doing. Off, or not shared for your ruleset:
        the key banners as before. Settings and the Data table say "last hour HH:MM"."""
        now = 1_800_000_000
        old = {"from": now - 3 * 86400, "to": now - 5 * 3600, "newest": now - 5 * 3600, "live": False, "filter": {"preset": "all"}}
        live = dict(old, live=True, newest=now - 1800, shared=now - 1800)
        f = {"on": True, "available": True, "covered": True, "newest": now - 1800, "next_at": now + 600, "checked_at": now - 60}
        base = {"has_credentials": False, "houses": {"home": {}}, "job": {"running": False}, "next_check_at": None,
                "background": {"supported": True, "enabled": True}, "last_refresh": now - 60, "feed": f}
        cases = {
            "first": dict(base, job={"running": True, "message": "Shared prices: downloading the past 7 days"}),
            "offline": dict(base, feed=dict(f, error="HTTP 503", newest=None)),
            "soon": dict(base, feed=dict(f, newest=None, checked_at=None)),
        }
        out = self.js(KIT + FORMAT + ("function feedBanner", "function bannerFor", "function rangeSpan", "function noData",
                                      "function feedLine", "function renderFeed"),
                      f"const cases = {json.dumps(cases)};"
                      "\nfor (const [k, st] of Object.entries(cases)) out[k] = bannerFor(st, null);"
                      f"\nout.live = bannerFor(cases.soon, {json.dumps(live)});"
                      f"\nout.stale = bannerFor(cases.soon, {json.dumps(old)});"
                      f"\nout.staleOffline = bannerFor(cases.offline, {json.dumps(old)});"
                      f"\nout.off = bannerFor(dict(cases.soon, {{feed: {json.dumps(dict(f, on=False))}}}), {json.dumps(old)});"
                      f"\nout.notCovered = bannerFor(dict(cases.soon, {{feed: {json.dumps(dict(f, covered=False))}}}), {json.dumps(dict(live, shared=None))});"
                      "\nstate.status = cases.first; out.noData = noData();"
                      f"\nout.line = feedLine({json.dumps(f)}); out.lineOff = feedLine({json.dumps(dict(f, on=False))});"
                      f"\nrenderFeed({json.dumps(f)}); out.card = $('#feed-msg').innerHTML; out.cardHidden = $('#feed-card').hidden;"
                      f"\nrenderFeed({json.dumps(dict(f, available=False))}); out.unavailable = $('#feed-card').hidden;",
                      pre="const state = {}; const dict = (a, b) => Object.assign({}, a, b);")
        self.assertEqual(out["first"]["title"], "Downloading the past 7 days of prices")
        self.assertEqual(out["offline"]["title"], "Can't reach the shared prices")
        self.assertEqual(out["offline"]["action"]["act"], "refresh")
        self.assertEqual(out["soon"]["title"], "Getting the shared prices")
        self.assertIsNone(out["live"])  # live from the shared prices: no key nag
        self.assertIn("The shared prices have no newer hour yet", out["stale"]["body"])
        self.assertIn("Can't reach the shared prices", out["staleOffline"]["body"])
        for k in ("first", "offline", "soon", "stale", "staleOffline"):
            self.assertNotIn("API key", json.dumps(out[k]), k)
        self.assertIn("API key", out["off"]["body"])  # switched off: as before
        self.assertEqual(out["notCovered"]["title"], "Add your Blizzard API key")
        self.assertIn("Downloading the past 7 days of prices", out["noData"])
        self.assertRegex(out["line"], r"^last hour \d\d:\d\d · next check \d\d:\d\d$")
        self.assertEqual(out["lineOff"], "off")
        self.assertRegex(out["card"], r"^Last hour \d\d:\d\d")
        self.assertFalse(out["cardHidden"])
        self.assertTrue(out["unavailable"])

    def test_old_tab_names_lead_to_the_new_tabs(self):
        """Bookmarks and stored tabs from before the regrouping still work."""
        out = self.js(("OLD_TABS",), "out = OLD_TABS;")
        self.assertEqual(out["trends"], ["patterns"])
        self.assertEqual(out["bestiary"], ["enemies"])
        self.assertEqual(out["flips"], ["deals", "flips"])
        self.assertEqual(out["arbitrage"], ["deals", "cross"])
        self.assertEqual(out["vendor"], ["deals", "vendor"])
        self.assertEqual(out["forever"], ["deals", "crates"])

    def test_empty_date_range_shows_nothing_between_with_show_all_dates(self):
        """A date range with no snapshots: every auction-data tab, Market included, says
        "Nothing between {from} and {to}" with Show all dates, instead of loading."""
        now = 1_800_000_000
        dr = {"from": None, "to": None, "newest": now - 3600, "live": True,
              "filter": {"preset": "custom", "from": now - 30 * 86400, "to": now - 29 * 86400}}
        st = {"has_credentials": True, "houses": {"home": {"last_ts": now - 3600}}, "job": {"running": False}}
        out = self.js(KIT + ("function rangeSpan", "fmtWhen", "function feedBanner", "function noData", "AUCTION_TABS", "function tabBlocked",
                             "DEALS", "TAB_TABLE", "tabTable", "SUB_CARDS", "SUB_TEXT", "function hideSubCards", "function loadTab"),
                      "$('#market-meta').innerHTML = 'showing 300 of 8,447';"
                      "\nawait loadTab(); out.market = $('#market-table').innerHTML; out.called = called; out.meta = $('#market-meta').innerHTML;"
                      "\nout.blocked = AUCTION_TABS.map((t) => !!tabBlocked(t)); out.farming = tabBlocked('farming');",
                      pre=f"const state = {{ tab: 'market', status: {json.dumps(st)}, dataRange: {json.dumps(dr)}, opts: {{ deal: 'flips' }} }};\n"
                          "let called = false; const loaders = { market: async () => { called = true; } };\n"
                          "function showDealKind() {}")
        self.assertIn("Nothing between", out["market"])
        self.assertIn('data-act="all-dates"', out["market"])
        self.assertNotIn("1970", out["market"])
        self.assertFalse(out["called"])
        self.assertEqual(out["meta"], "")  # no counts left over from the data that was on screen
        self.assertTrue(all(out["blocked"]))
        self.assertIsNone(out["farming"])

    def test_likely_gone_rows_sort_below_the_rest(self):
        """M2: deals whose cheap listings are probably gone (by the measured gone rate and the
        snapshot's age) are listed after the others, whatever column you sort by."""
        now = 1_800_000_000
        rows = [{"key": "1", "name": "Gone Big", "profit": 900, "gone_rate": 3.0},
                {"key": "2", "name": "Stays Mid", "profit": 500, "gone_rate": 0.01},
                {"key": "3", "name": "Stays Low", "profit": 100},
                {"key": "4", "name": "Gone Small", "profit": 50, "gone_rate": 2.0}]
        out = self.js(KIT + TABLE + ("function stillListed", "likelyGone"),
                      f"const rows = {json.dumps(rows)};"
                      "\nconst cols = [{ k: 'name', label: 'Item' }, { k: 'profit', label: 'Profit', num: true }];"
                      "\nconst order = () => [...$('#flips-table').innerHTML.matchAll(/data-row=\"(\\d)\"/g)].map((m) => m[1]);"
                      "\ntable('flips', rows, cols, { defaultSort: { k: 'profit', asc: false }, sinkLast: (r) => likelyGone(r) }); out.byProfit = order();"
                      "\nstate.sort.flips = { k: 'profit', asc: true };"
                      "\ntable('flips', rows, cols, { defaultSort: { k: 'profit', asc: false }, sinkLast: (r) => likelyGone(r) }); out.ascending = order();",
                      pre=f"Date.now = () => {now * 1000};\n"
                          f"const state = {{ filters: {{}}, sort: {{}}, limit: {{}}, expanded: new Set(), status: {{ houses: {{ home: {{ last_ts: {now - 2 * 3600} }} }} }} }};")
        self.assertEqual(out["byProfit"], ["2", "3", "1", "4"])
        self.assertEqual(out["ascending"], ["3", "2", "4", "1"])

    def test_plan_lists_tasks_in_plan_order(self):
        """H1/M4/L4: the Plan's table is in the order to do the tasks ("Order" 1, 2, 3) even when
        a later task has a bigger profit; Who only shows in party mode; task titles link the
        item; the Shopping list hides when empty; Left out is its own folded card; expected
        profit keeps "if it all sells" next to it."""
        d = {"mode": "gold", "budget": 5_000_000, "members": [{"name": "Me", "skills": {}}],
             "totals": {"cost": 100000, "expected": 50000, "profit": 80000, "all_sells": 75000, "profit_24h": 40000, "play_minutes": 30,
                        "slowest_hours": 5, "idle_gold": 0, "deposits": 0},
             "available": {"tasks": 10, "verified": 7},
             "tasks": [{"id": "a", "kind": "flip", "title": "Flip Copper Ore", "name": "Copper Ore", "key": "2770", "quality": "COMMON",
                        "detail": "Buy 20", "expected": 1000, "profit": 1000, "fill": 1, "verified": True, "steps": [], "who": [{"member": "Me"}]},
                       {"id": "b", "kind": "craft", "title": "Craft 2 × Bronze Bar", "name": "Bronze Bar", "key": "2841",
                        "detail": "Smelt", "expected": 9000, "profit": 12000, "fill": 1, "verified": True, "steps": [], "who": []},
                       {"id": "c", "kind": "gather", "title": "Mining loop in Durotar", "name": "Durotar", "key": "z",
                        "detail": "Loop", "expected": 5000, "profit": 5000, "fill": 1, "verified": False, "steps": [], "who": []}],
             "shopping": [], "skipped": [{"id": "x", "title": "Flip Silk Cloth", "why": "not enough gold left"}],
             "quest_stats": {"flip": {"n": 4, "actual": 90, "estimated": 100}}, "paper": None,
             "sessions": {"n": 3, "days": 7, "minutes": 150, "gold": 125000, "xp": 9000, "gold_h": 50000, "xp_h": 3600}}
        names = KIT + FORMAT + TABLE + ("KIND", "function taskTitle", "function questRecord", "function paperText",
                                        "function sessionText", "function itemCell", "function minutesText", "function hoursText", "function membersText",
                                        "function stepText", "function routeSvg", "function loadPlan")
        body = ("await loadPlan(); out.solo = { table: $('#plan-table').innerHTML, summary: $('#plan-summary').innerHTML,"
                " shopping: $('#shopping-card').hidden, left: $('#plan-left-out').hidden, leftTable: $('#leftout-table').innerHTML };"
                "\nstate.opts.party = '1'; await loadPlan(); out.party = $('#plan-table').innerHTML;")
        pre = (f"const D = {json.dumps(d)}; const cached = async () => D;\n"
               "const state = { opts: { planMode: 'gold', party: '0' }, showUnproven: false, filters: {}, sort: {}, limit: {}, expanded: new Set(),"
               " dataRange: { live: true }, status: { profile: { faction: 'horde' }, professions: [] } };")
        out = self.js(names, body, pre=pre)
        rows = re.findall(r'data-row="(\w)"', out["solo"]["table"])
        self.assertEqual(rows, ["a", "b", "c"])  # plan order, not by profit (b first)
        self.assertNotIn(">Order<", out["solo"]["table"])  # the plan's own order, each with its expected profit
        self.assertIn(">Profit<", out["solo"]["table"])
        self.assertNotIn("data-sort-by", out["solo"]["table"])  # no Sort: the order is the plan
        self.assertNotIn("Who: ", out["solo"]["table"])
        self.assertIn("Who: Me", out["party"])              # on the row's hover in party mode
        self.assertIn('data-item="2770"', out["solo"]["table"])  # Copper Ore is a link
        self.assertNotIn('data-item="z"', out["solo"]["table"])  # a zone isn't an item
        self.assertIn("if it all sells", out["solo"]["summary"])
        self.assertIn("Your quests so far", out["solo"]["summary"])  # in the Expected profit popup
        # K1: your sessions in game against the Plan's gold an hour (50000 in 30 minutes: 10g an hour)
        self.assertRegex(out["solo"]["summary"], r"Your sessions, last 7 days:</b> 3, 2h 30m of play, .*5.*an hour and 3,600 XP an hour"
                                                 r" \(the Plan: about .*10.* an hour\)")
        self.assertTrue(out["solo"]["shopping"])
        self.assertFalse(out["solo"]["left"])
        self.assertIn("not enough gold left", out["solo"]["leftTable"])

    def test_money_typed_like_the_game(self):
        """L3: alert prices can be typed as 5s, 1g 20s, 35c or plain gold; nonsense is refused."""
        out = self.js(("function parseMoney", "function moneyInput"),
                      "out.parsed = ['5s', '1g 20s', '1g20s', '35c', '1.5', '2', ' 3G ', 'abc', '5x', '', '1g abc'].map(parseMoney);"
                      "\nout.typed = [120000, 500, 35, 10000, 10035].map(moneyInput);")
        self.assertEqual(out["parsed"], [500, 12000, 12000, 35, 15000, 20000, 30000, None, None, None, None])
        self.assertEqual(out["typed"], ["12g", "5s", "35c", "1g", "1g"])

    def test_alerts_panel_lists_your_alerts_and_hides_mark_read(self):
        """L13: the bell's panel lists the alerts you set as well as those that went off, and
        "Mark read" only shows when something is unread; while prices aren't live it says the
        alerts are paused."""
        prof = {"faction": "horde", "alerts": [{"id": "a1", "key": "2770", "house": "home", "kind": "below", "value": 500, "name": "Copper Ore"}]}
        out = self.js(KIT + FORMAT + ("ALERT_LABEL", "function alertText", "function renderAlerts"),
                      "renderAlerts([{ id: 1, seen: 1, item_key: '2770', text: 'Copper Ore is cheap', ts: 1 }]);"
                      "\nout.read = { mark: $('#btn-alerts-read').hidden, count: $('#bell-count').hidden, mine: $('#alerts-mine').innerHTML, paused: $('#alerts-paused').innerHTML };"
                      "\nrenderAlerts([{ id: 2, seen: 0, item_key: '2770', text: 'Copper Ore is cheap', ts: 1 }]);"
                      "\nout.unread = { mark: $('#btn-alerts-read').hidden, count: $('#bell-count').textContent, list: $('#alerts-list').innerHTML };",
                      pre=f"const state = {{ status: {{ profile: {json.dumps(prof)} }}, dataRange: {{ newest: 1700000000, live: false }} }};\n"
                          "const window = {};")
        self.assertTrue(out["read"]["mark"])
        self.assertTrue(out["read"]["count"])
        self.assertIn("Copper Ore", out["read"]["mine"])
        self.assertIn("Cheapest at or below", out["read"]["mine"])
        self.assertIn('data-alert-id="a1"', out["read"]["mine"])
        self.assertIn("Paused", out["read"]["paused"])
        self.assertFalse(out["unread"]["mark"])
        self.assertEqual(out["unread"]["count"], 1)
        self.assertIn("badge new", out["unread"]["list"])

    def test_crafting_coming_up_and_train_now(self):
        """M17/M6: Crafting's Coming up view lists crafts by the skill they need and how far
        away it is; "Where to train" on Crafting shows the crafting professions with Train now,
        Gathering's shows only gathering professions."""
        d = {"rows": [{"recipe_id": 1, "key": "3385", "name": "Lesser Mana Potion", "recipe": "Lesser Mana Potion", "profession": "Alchemy",
                       "required_skill": 120, "skill_exact": False, "away": 20, "have": 100, "cost": 100, "sell_price": 300, "profit": 150, "total_profit": 1500,
                       "verified": True, "reagents": [], "out_qty": 1, "limited_by": "demand"}],
             "meta": {"lookahead": 50, "has_thresholds": True, "professions_pending": []},
             "trainers": {"171": [{"name": "Yelmak", "zone": "Orgrimmar", "x": 560, "y": 330}]},
             "training": {"171": {"rank": "Expert", "cap": 225, "skill": 125, "level": 20, "due": True, "can": True},
                          "186": {"rank": "Journeyman", "cap": 150, "skill": 50, "level": 10, "due": True, "can": False}}}
        st = {"profile": {"professions": [{"id": 171, "skill": 100}, {"id": 186, "skill": 60}], "faction": "horde", "own_value": "market"},
              "professions": [{"id": 171, "name": "Alchemy"}, {"id": 186, "name": "Mining"}]}
        names = KIT + FORMAT + TABLE + ("function provenOnly", "function itemCell", "function sellCell", "function depositCell",
                                        "GATHER_IDS", "function trainList", "function craftReagents", "function profitCell", "function ifAllSellsFact",
                                        "function craftExpand", "function craftEmpty", "function hideSubCards", "SUB_CARDS", "SUB_TEXT",
                                        "function loadCrafting")
        out = self.js(names,
                      "await loadCrafting(); out.title = $('#crafting-title').textContent; out.table = $('#crafting-table').innerHTML;"
                      "\nout.train = $('#craft-trainers').innerHTML; out.trainHidden = $('#craft-train').hidden; out.path = asked;"
                      "\nout.gather = trainList(D, true);",
                      pre=f"const D = {json.dumps(d)}; let asked = null; const cached = async (k, p) => {{ asked = p; return D; }};\n"
                          f"const state = {{ opts: {{ craftView: 'soon' }}, showUnproven: false, filters: {{}}, sort: {{}}, limit: {{}}, expanded: new Set(), status: {json.dumps(st)} }};")
        self.assertEqual(out["path"], "crafting?view=soon")
        self.assertTrue(out["title"].startswith("Coming up"))
        self.assertIn("~120", out["table"])
        self.assertIn("+20 from 100", out["table"])
        self.assertFalse(out["trainHidden"])
        self.assertIn("Alchemy", out["train"])
        self.assertIn("Train now", out["train"])
        self.assertIn("Yelmak", out["train"])
        self.assertNotIn("Mining", out["train"])  # gathering trainers stay on Gathering
        self.assertIn("Mining", out["gather"])
        self.assertNotIn("Alchemy", out["gather"])
        self.assertNotIn("Train now", out["gather"])  # level 10 isn't enough yet: "at level"

    def test_crafting_empty_text_follows_the_state(self):
        """M13/F4: an empty Crafting list says why in a few words and offers the fix: Show them
        (the Crafting minimums to none), include unproven, or that prices aren't live."""
        out = self.js(KIT + FORMAT + ("function goldText", "pctText", "function minsText", "function craftEmpty"),
                      "out.below = craftEmpty({ meta: { skipped: { 'below your minimums': 3 } } }, { hidden: 0 });"
                      "\nout.unproven = craftEmpty({ meta: { skipped: {} } }, { hidden: 4 });"
                      "\nstate.dataRange = { newest: 1700000000, live: false }; out.stale = craftEmpty({ meta: {} }, { hidden: 0 });"
                      "\nstate.dataRange = { newest: 1700000000, live: true }; out.live = craftEmpty({ meta: {} }, { hidden: 0 });",
                      pre="const state = { status: { profile: { crafting_min_profit: 1, crafting_min_roi: 0.15 } } };")
        self.assertIn('data-act="minimums-none" data-arg="crafting"', out["below"])  # one click: Show them
        self.assertIn("3 crafts under your 1g / 15% minimums.", out["below"])
        self.assertIn('data-act="unproven"', out["unproven"])
        self.assertIn("in the snapshot from", out["stale"])
        self.assertNotIn("check back after the next snapshot", out["stale"].lower())
        self.assertIn("No profitable crafts right now", out["live"])

    def test_farming_xp_wording_and_hidden_columns(self):
        """M15/M8: XP state wording depends on whether the addon was ever heard from; "To level"
        is hidden when the XP to the next level is unknown; quest columns with no values on any
        row are hidden, and quest givers are shown with "Show giver in game"."""
        xp = {"level": 37, "rows": [{"npc_id": 1, "name": "Boar", "zone": "Z", "spawns": 4, "min_level": 37, "max_level": 37, "xp": 300,
                                     "kills_h": 40, "kill_s": 90, "xp_h": 12000, "gold_h": 100}], "to_level": None,
              "xp_state": {"level": 37}, "combat": {"kills": 0}}
        quests = {"level": 37, "has_data": True, "to_level": 5000, "xp_state": {"level": 37, "ts": 1},
                  "rows": [{"id": 9, "name": "Kill boars", "level": 37, "min_level": 30, "xp": 2000, "xp_full": 2000,
                            "giver": {"npc": 5, "name": "Grunt", "zone": "Z", "x": 100, "y": 200}}]}
        names = KIT + FORMAT + TABLE + ("function addonHeard", "function xpStateText", "function xpInfo", "function creatureButton", "function trackButton",
                                        "function farmEmpty", "function dropsText", "function basisTag", "function moneyNote", "function restedText", "function minutesText", "function hoursText", "function tripCols", "function zoneFlag", "function mailText", "mapPos", "function questStopsText", "function questDetail", "function loadFarming")
        out = self.js(names,
                      "out.never = xpStateText({ level: 37 });"
                      "\nstate.status.addon = { imported_at: 1, saved_at: 1 }; out.heard = xpStateText({ level: 37 });"
                      "\nstate.opts.farmMode = 'xp'; await loadFarming(); out.xp = $('#farming-table').innerHTML;"
                      "\nstate.opts.farmMode = 'quests'; await loadFarming(); out.quests = $('#farming-table').innerHTML;",
                      pre=f"const DATA = {{ xp: {json.dumps(xp)}, quests: {json.dumps(quests)} }};\n"
                          "const cached = async (k, path) => DATA[path.split('?')[0]];\n"
                          "const state = { opts: {}, filters: {}, sort: {}, limit: {}, page: {}, pageSig: {}, expanded: { has: () => true }, status: { profile: {} } };")
        self.assertIn("log in with it once", out["never"])
        self.assertIn("hasn't sent your XP", out["heard"])
        self.assertNotIn("To level", out["xp"])
        self.assertIn("XP / hour", out["xp"])
        self.assertNotIn(">Money<", out["quests"])
        self.assertNotIn("Took players", out["quests"])
        self.assertIn("Show giver in game", out["quests"])   # in the quest's drill-down
        self.assertNotIn("Track in game", out["quests"])
        self.assertIn("Track in game", out["xp"])

    def assert_glance(self, html, where):
        """Glance, hover, click: no grey second lines or small grey notes in a row, at most one
        tag, no cell over GLANCE_LONG characters unless it's cut short (the name, the first
        column that isn't a number, may be longer), and every row opens something when clicked."""
        rows = table_rows(html)
        self.assertTrue(rows, where)
        for attrs, cells in rows:
            self.assertIn("clickable", attrs, where)
            self.assertLessEqual(sum(c[2].count('class="badge') + c[2].count('class="sig') for c in cells), 1, (where, cells))
            data = [c for c in cells if "chev" not in c[0]]
            name = next(i for i, c in enumerate(data) if "num" not in c[0].split())
            for i, (cls, title, inner) in enumerate(data):
                self.assertNotIn('class="sub"', inner, where)
                self.assertNotIn('muted small', inner, where)
                if i != name and not inner.startswith('<span class="clip">'):
                    self.assertLessEqual(len(visible_text(inner)), 48, (where, inner))

    def test_table_cells_glance_hover_and_click(self):
        """The user's layering (F5): a row shows its name, one number (the one it's sorted by) and
        one tag; a cell's grey lines and small notes go to its hover text; the other columns go to
        the row's hover and its drill-down, in full; Sort picks the number; a row with nothing
        more opens its item."""
        rows = [{"key": "1", "name": "Copper Ore", "profit": 500,
                 "note": "<b>5g</b> <span class=\"muted small\" title=\"Chance it's still listed\">62%</span><span class=\"sub\">+9g if it all sells</span>",
                 "tags": "<b>Ore</b><span class=\"badge warn\" title=\"Scaled to your gold\">partial</span><span class=\"badge unproven\">unproven</span>",
                 "list": "Copper Vein<br>Tin Vein<br>Silver Vein", "why": "x" * 80, "small": 3},
                {"key": "2", "name": "Tin Ore", "profit": 100, "note": "<b>1g</b>", "tags": "<b>Ore</b>", "list": "Tin Vein", "why": "short", "small": 4}]
        cols = ("[{ k: 'name', label: 'Item', fmt: (r) => `<span class=\"item\" data-item=\"${r.key}\" data-house=\"home\">${r.name}</span>` },"
                " { k: 'profit', label: 'Profit', num: true, fmt: (r) => r.note }, { k: 'tags', label: 'Kind', fmt: (r) => r.tags },"
                " { k: 'list', label: 'Nodes', fmt: (r) => r.list }, { k: 'why', label: 'Why' }, { k: 'small', label: 'Small', num: true, minor: true }]")
        out = self.js(KIT + TABLE,
                      f"const rows = {json.dumps(rows)}; const cols = {cols};"
                      "\ntable('t', rows, cols, { defaultSort: { k: 'profit', asc: false } }); out.glance = $('#t-table').innerHTML;"
                      "\nstate.expanded.add('t:1'); table('t', rows, cols, { defaultSort: { k: 'profit', asc: false } }); out.open = $('#t-table').innerHTML;"
                      "\nstate.sort.t = { k: 'small', asc: false }; table('t', rows, cols, { defaultSort: { k: 'profit', asc: false } }); out.bySmall = $('#t-table').innerHTML;"
                      "\nphone = true; table('t', rows, cols, { defaultSort: { k: 'profit', asc: false } }); out.phone = $('#t-table').innerHTML;"
                      "\ntable('two', rows, [{ k: 'name', label: 'Item', fmt: (r) => `<span class=\"item\" data-item=\"${r.key}\">${r.name}</span>` }, { k: 'small', label: 'Small', num: true }]);"
                      "\nout.two = $('#two-table').innerHTML;",
                      pre="const state = { filters: {}, sort: {}, expanded: new Set() };\n"
                          "let phone = false; globalThis.matchMedia = () => ({ matches: phone });")
        (a1, c1), (a2, c2) = table_rows(out["glance"])
        # cells: the drill-down's chevron, Item, Profit: nothing else at a glance
        self.assertEqual(len(c1), 3)
        self.assertIn(">Item<", out["glance"])
        self.assertIn(">Profit<", out["glance"])
        for gone in (">Kind<", ">Nodes<", ">Why<", ">Small<"):
            self.assertNotIn(gone, out["glance"].split("<tbody>")[0].split("</select>")[-1])
        self.assertEqual(visible_text(c1[2][2]), "5g")
        self.assertIn("62% (Chance it", c1[2][1])
        self.assertIn("+9g if it all sells", c1[2][1])
        self.assertIn("partial", c1[1][2])                         # the row's one tag, from a column it doesn't show
        self.assertNotIn("unproven", c1[1][2])
        self.assertIn("Kind: Ore partial unproven", a1)            # the other columns on the row's hover
        self.assertIn("Nodes: Copper Vein, Tin Vein, Silver Vein", a1)
        self.assertIn("x" * 80, a1)
        self.assert_glance(out["glance"], "table")
        self.assertIn('class="chev"', out["glance"])
        self.assertIn('data-sort-by="t"', out["glance"])          # Sort: every column it could show
        # the drill-down: everything in full
        drill = out["open"].split('<tr class="expand">')[1]
        for text in ("+9g if it all sells", "unproven", "Silver Vein", "x" * 80, ">Small<", "Chart and details"):
            self.assertIn(text, drill)
        # sorted by Small, the row shows Small
        head = out["bySmall"].split("<tbody>")[0].split("</select>")[-1]
        self.assertIn(">Small<", head)
        self.assertNotIn(">Profit<", head)
        self.assertEqual(len(table_rows(out["phone"])[0][1]), 3)  # phones: the same three columns
        # a row that hides nothing opens its item's chart instead of an empty drill-down
        self.assertIn('data-open-item="1"', out["two"])
        self.assertNotIn('class="chev"', out["two"])
        # a line break inside a hint isn't a list
        two = self.js(KIT + TABLE, "out.g = glance('<b>+5g</b><span class=\"sub\">Buy 3<br>Sell 4</span>');")["g"]
        self.assertEqual((two["html"], two["tips"]), ("<b>+5g</b>", ["Buy 3, Sell 4"]))

    def test_long_lists_come_in_pages(self):
        """F8: a list longer than a page shows a pager under it ("◀ 101–200 of 250 ▶", the page
        number on hover), keeps its page when drawn again, and goes back to page 1 when the filter
        or the sort changes; a list the server pages says the server's numbers."""
        rows = [{"key": str(i), "name": f"Item {i:03d}", "n": i} for i in range(250)]
        out = self.js(KIT + FORMAT + TABLE,
                      f"const rows = {json.dumps(rows)}; const cols = [{{ k: 'name', label: 'Item' }}, {{ k: 'n', label: 'N', num: true }}];"
                      "\nconst o = { defaultSort: { k: 'n', asc: true } };"
                      "\nconst ids = () => [...$('#t-table').innerHTML.matchAll(/data-row=\"(\\d+)\"/g)].map((m) => Number(m[1]));"
                      "\ntable('t', rows, cols, o); out.first = ids(); out.html1 = $('#t-table').innerHTML;"
                      "\nstate.page.t = 100; table('t', rows, cols, o); out.second = ids(); out.html2 = $('#t-table').innerHTML;"
                      "\ntable('t', rows, cols, o); out.kept = ids()[0];"
                      "\nstate.filters.t = 'item 1'; table('t', rows, cols, o); out.filtered = ids()[0]; out.filteredHtml = $('#t-table').innerHTML;"
                      "\nstate.filters.t = ''; table('t', rows, cols, o); state.page.t = 200; table('t', rows, cols, o); out.third = ids().length;"
                      "\nstate.sort.t = { k: 'n', asc: false }; table('t', rows, cols, o); out.resorted = ids()[0];"
                      "\ntable('b', rows.slice(80, 160), cols, { serverFiltered: true, sorts: false, page: { total: 6011, offset: 80, limit: 80, go: (x) => { out.went = x; } } });"
                      "\nout.server = $('#b-table').innerHTML;"
                      "\ntable('c', rows.slice(0, 5), cols, o); out.short = $('#c-table').innerHTML;"
                      # a list the server sorts too (Farming): its page as it came, Sort asks for page 1
                      "\nconst cols3 = cols.concat([{ k: 'm', label: 'M', num: true }]);"
                      "\nconst fo = { defaultSort: { k: 'n', asc: false }, page: { total: 160, offset: 40, limit: 40, sorts: true,"
                      " note: 'The app keeps its best 160 creatures around your level; Enemies lists every one.', go: (x) => { out.fwent = x; } } };"
                      "\nconst fids = () => [...$('#f-table').innerHTML.matchAll(/data-row=\"(\\d+)\"/g)].map((m) => Number(m[1]));"
                      "\ntable('f', rows.slice(40, 80), cols3, fo); out.fOrder = fids().slice(0, 2); out.fHtml = $('#f-table').innerHTML;"
                      "\n$('#f-table').onchange({ target: { closest: () => ({ value: 'm' }) } }); out.fSort = state.sort.f;"
                      "\ntable('b', rows.slice(80, 160), cols3, { page: { total: 6011, offset: 80, limit: 80, go: () => {} } }); out.unsorted = $('#b-table').innerHTML;",
                      pre="const state = { filters: {}, sort: {}, expanded: new Set(), page: {}, pageSig: {} };")
        self.assertEqual((out["first"][0], len(out["first"])), (0, 100))
        self.assertIn("1–100 of 250", out["html1"])
        self.assertIn('title="Page 1 of 3"', out["html1"])
        self.assertIn('data-page="0" aria-label="Previous page" disabled', out["html1"])
        self.assertEqual((out["second"][0], len(out["second"])), (100, 100))
        self.assertIn("101–200 of 250", out["html2"])
        self.assertIn('title="Page 2 of 3"', out["html2"])
        self.assertEqual(out["kept"], 100)                          # drawn again: the same page
        self.assertEqual(out["filtered"], 100)                      # a new filter: page 1 ("Item 100" first)
        self.assertNotIn('class="pager"', out["filteredHtml"])     # Item 100-199: one page
        self.assertEqual(out["third"], 50)
        self.assertEqual(out["resorted"], 249)                      # a new sort: page 1
        self.assertIn("81–160 of 6,011", out["server"])
        self.assertIn('title="Page 2 of 76"', out["server"])
        self.assertNotIn('class="pager"', out["short"])            # one page: no pager
        self.assertEqual(out["fOrder"], [40, 41])                   # the server's order, not this page re-sorted
        self.assertIn('data-sort-by="f"', out["fHtml"])
        self.assertIn('title="Page 2 of 4&#10;The app keeps its best 160 creatures around your level; Enemies lists every one."', out["fHtml"])
        self.assertEqual((out["fwent"], out["fSort"]), (0, {"k": "m", "asc": False}))  # a new order: page 1 from the server
        self.assertNotIn("data-sort-by", out["unsorted"])           # pages the server doesn't sort: no Sort

    def test_every_view_glances(self):
        """The rule on real views: Flips, Plan, Crafting (now and coming up), Farming (gold, XP,
        quests), with every row's drill-down drawn."""
        plan = {"mode": "gold", "budget": 5_000_000, "members": [{"name": "Me", "skills": {}}, {"name": "Gerni", "skills": {}}],
                "totals": {"cost": 100000, "expected": 50000, "profit": 80000, "play_minutes": 30, "slowest_hours": 5, "idle_gold": 0, "deposits": 0},
                "available": {"tasks": 10, "verified": 7},
                "tasks": [{"id": "a", "kind": "flip", "title": "Flip Copper Ore", "name": "Copper Ore", "key": "2770", "quality": "COMMON",
                           "detail": "Buy 20 at 12c, relist at 30c", "expected": 1000, "profit": 4000, "fill": 0.6, "calibration": 0.9,
                           "verified": False, "partial": True, "hours_to_sell": 30, "sell_through": 0.7, "steps": [],
                           "who": [{"member": "Me", "profession": "Mining"}, {"member": "Gerni"}]}],
                "shopping": [{"key": "2770", "item_id": 2770, "house": "home", "qty": 20, "max_price": 12}],
                "skipped": [{"id": "x", "title": "Flip Silk Cloth", "why": "needs more gold than is left after the tasks above it in the plan"}],
                "quest_stats": {}, "paper": None}
        craft = {"rows": [{"recipe_id": 1, "key": "3385", "name": "Lesser Mana Potion", "recipe": "Lesser Mana Potion", "profession": "Alchemy",
                           "category": "Potion", "required_skill": 120, "away": 20, "have": 100, "cost": 100, "sell_price": 300, "profit": 150,
                           "total_profit": 1500, "crafts": 10, "verified": True, "reagents": [], "out_qty": 2, "limited_by": "demand",
                           "cooldown_h": 48, "variant": True, "days_to_sell": 2}],
                 "meta": {"lookahead": 50, "has_thresholds": True, "professions_pending": [], "craftable": 3, "skipped": {}},
                 "trainers": {}, "training": {}}
        trip = {"min": 7, "via": "flight from Orgrimmar", "steps": ["Fly to Crossroads", "Walk"]}
        mob = {"npc_id": 2, "name": "Plainstrider", "sub": "Beast", "zone": "The Barrens", "zone_flag": "contested", "spawns": 40,
               "kills_recorded": 30, "mailbox": {"zone": "The Barrens", "x": 520, "y": 300, "yards": 400}, "min_level": 12, "max_level": 14,
               "value_kill": 500, "money": 200, "money_estimated": True, "kills_h": 40, "kill_s": 90, "measured": True,
               "limited_by": "kill speed", "gold_h": 20000, "xp": 150, "xp_h": 6000, "rested_xp_h": 12000, "rested_min": 25,
               "level_h": 0.7, "level_kills": 27, "basis": "Forever: 30 kills", "verified": True,
               "basis_tip": "Drop rates: verified in 30 WoW: Forever kills.", "money_basis": "assumption",
               "money_tip": "Assumption: only 2 WoW: Forever kills so far, not enough to verify. Money: a guess for its level.",
               "drops": [{"name": "Plainstrider Meat", "rate": 0.5}, {"name": "Feather", "rate": 0.3}], "trip": trip}
        quests = {"level": 37, "has_data": True, "to_level": 5000, "xp_state": {"level": 37, "ts": 1},
                  "rows": [{"id": 9, "name": "Kill boars", "level": 37, "min_level": 30, "later": True, "xp": 1500, "xp_full": 2000,
                            "gold": 5000, "money": 2000, "items_value": 3000, "minutes": 12, "est": True, "travel_min": 4,
                            "xp_h": 9000, "gold_h": 25000, "trip": trip,
                            "stops": [{"do": "kill", "n": 10, "what": "Boar", "zone": "Durotar", "x": 400, "y": 500}],
                            "giver": {"npc": 5, "name": "Grunt", "zone": "Durotar", "x": 100, "y": 200, "flag": "contested"},
                            "ender": {"npc": 6, "name": "Thrall", "zone": "Orgrimmar", "x": 300, "y": 400}}]}
        flip = {"key": "5", "name": "Iron Ore", "quality": "COMMON", "units": 20, "listings": 3, "buy_up_to": 100, "sell_price": 200,
                "profit": 1500, "days_to_sell": 1, "verified": True, "market_share": 0.4, "gone_rate": 3.0, "cost": 2000, "roi": 0.5,
                "price_source": "sales", "sales_seen": 4}
        data = {"flips": {"rows": [flip]}, "plan": plan, "crafting": craft, "farming": {"level": 13, "rows": [mob], "combat": {"kills": 0}},
                "xp": {"level": 13, "rows": [mob], "to_level": 4000, "xp_state": {"level": 13}, "combat": {"kills": 0}}, "quests": quests}
        st = {"profile": {"professions": [{"id": 171, "skill": 100}], "faction": "horde", "own_value": "market"},
              "professions": [{"id": 171, "name": "Alchemy"}], "houses": {"home": {"last_ts": 1}}}
        names = KIT + FORMAT + TABLE + (
            "KIND", "function taskTitle", "function questRecord", "function paperText", "function sessionText", "function itemCell",
            "function minutesText",
            "function hoursText", "function membersText", "function stepText", "function routeSvg", "function loadPlan",
            "function provenOnly", "function sellCell", "function depositCell", "GATHER_IDS", "function trainList", "function craftReagents",
            "function profitCell", "function ifAllSellsFact", "function craftExpand", "function craftEmpty", "function hideSubCards", "SUB_CARDS", "SUB_TEXT", "function loadCrafting",
            "function addonHeard", "function xpStateText", "function xpInfo", "function creatureButton", "function trackButton", "function farmEmpty",
            "function dropsText", "function basisTag", "function moneyNote", "function restedText", "function tripCols", "function zoneFlag", "function mailText",
            "mapPos", "function questStopsText", "function questDetail", "function loadFarming", "function stillListed", "function goneTag", "likelyGone", "PRICE_SOURCE",
            "function sourceCell", "function dealExpand", "function loadFlips")
        body = ("await loadFlips(); out.flips = $('#flips-table').innerHTML;"
                "\nawait loadPlan(); out.plan = $('#plan-table').innerHTML; out.shopping = $('#shopping-table').innerHTML; out.leftout = $('#leftout-table').innerHTML;"
                "\nawait loadCrafting(); out.craftNow = $('#crafting-table').innerHTML;"
                "\nstate.opts.craftView = 'soon'; await loadCrafting(); out.craftSoon = $('#crafting-table').innerHTML;"
                "\nfor (const m of ['gold', 'xp', 'quests']) { state.opts.farmMode = m; await loadFarming(); out['farm_' + m] = $('#farming-table').innerHTML; }")
        pre = (f"const DATA = {json.dumps(data)};\n"
               "const cached = async (k, path) => DATA[path.split('?')[0]];\n"
               "const state = { opts: { planMode: 'gold', party: '1', craftView: 'now' }, house: { deals: 'home' }, showUnproven: true, filters: {}, sort: {}, limit: {},"
               " expanded: { has: () => true, add() {}, delete() {} }, dataRange: { live: true },"
               f" status: {json.dumps(st)} }};")
        out = self.js(names, body, pre=pre)
        for where, html in out.items():
            self.assert_glance(html, where)
            if where not in ("shopping",):  # every row's drill-down drawn (shopping rows open the item)
                self.assertEqual(html.count('<tr class="expand">'), len(table_rows(html)), where)
        self.assertIn("Grunt · Durotar", out["farm_quests"])       # the giver: on hover and in the drill-down
        self.assertIn("Drops, spawns and more", out["farm_gold"])    # the creature's page, from its drill-down
        # verified drop rates (its tag), an assumed money a kill (said after it, why on hover)
        self.assertIn("Forever: 30 kills", out["farm_gold"])
        self.assertIn('title="Assumption: only 2 WoW: Forever kills so far, not enough to verify. Money: a guess for its level.">(assumption)',
                      out["farm_gold"])
        self.assertIn("Track in game", out["farm_xp"])
        self.assertIn("needs more gold than is left", out["leftout"])
        self.assertIn("likely gone", out["flips"])
        self.assertIn("big share", out["flips"])                    # the second tag, on hover

    def test_tab_settings_save_only_their_own_key(self):
        """F5: each tab's own settings show like the addon's ("Min profit 1g", "Kills an hour
        Yours") and a change saves only that key at once (never the old shared min_profit_gold,
        min_roi or node_competition, which the app spreads over every tab) and redoes the list."""
        names = KIT + FORMAT + ("function goldText", "pctText", "TAB_SETTING_KINDS", "settingKind", "function selectHtml",
                                "function toggleHtml", "function tabSetting", "function saveTabSetting")
        out = self.js(names,
                      "out.profit = tabSetting('crafting_min_profit', 1); out.odd = tabSetting('deals_min_profit', 3);"
                      "\nout.kills = tabSetting('kill_rate', 0); out.own = tabSetting('own_value', 'free');"
                      "\nout.comp = tabSetting('enemies_competition', 0.5); out.known = tabSetting('use_known_recipes', true);"
                      "\nawait saveTabSetting({ crafting_min_profit: 0 }); out.posted = posted; out.reloaded = reloaded; out.data = state.data;",
                      pre="let posted = []; let reloaded = null; const state = { data: { crafting: 1 }, status: { profile: {} } };\n"
                          "const api = async (path, body) => { posted.push([path, body]); return { profile: { crafting_min_profit: 0 } }; };\n"
                          "const loadTab = (force) => { reloaded = force; }; const alertMsg = () => {};\n"
                          "const renderTabSettings = () => {};")
        self.assertIn('data-setting="crafting_min_profit"', out["profit"])
        self.assertIn(">Min profit<", out["profit"])
        self.assertIn('<option value="1" selected>1g</option>', out["profit"])
        self.assertIn('<option value="3" selected>3g</option>', out["odd"])   # a value set elsewhere is kept
        self.assertIn('<option value="0" selected>Yours</option>', out["kills"])
        self.assertIn('<option value="free" selected>Free</option>', out["own"])
        self.assertIn(">Competition<", out["comp"])
        self.assertIn('data-setting-toggle="use_known_recipes" aria-pressed="true"', out["known"])
        self.assertEqual(out["posted"], [["settings", {"crafting_min_profit": 0}]])
        self.assertEqual((out["reloaded"], out["data"]), (True, {}))

    def test_global_options_save_at_once(self):
        """1.12.1: Settings' Auction house costs and Estimates (the addon's Advanced page) show the
        app's values (shares as %), save one key as soon as it changes (no Save bar), say "Saved."
        in their card, never write under your typing, and an emptied box goes back to its value."""
        code = (r"""
const esc = (s) => String(s ?? '');
const els = [];
function el(id, key, scale, type = 'number') {
  const msg = { innerHTML: '' };
  const e = { id, type, value: '', checked: false, dataset: { global: key, ...(scale ? { scale } : {}) }, msg,
    closest: (s) => (s === '.card' ? { querySelector: () => msg } : null) };
  els.push(e);
  return e;
}
const $$ = (sel) => (sel === '[data-global]' ? els : []);
const document = { activeElement: null };
const posted = [];
let reloaded = 0;
const state = { data: { plan: 1 }, status: { profile: { faction_cut: 0.05, blackwater_cut: 0.15, deposit_faction: 0.6,
  deposit_blackwater: 3, post_hours: 24, history_days: 3, track_other_faction: true } } };
const api = async (path, body) => {  // the app keeps every value in range
  posted.push([path, body]);
  const p = { ...state.status.profile, ...body };
  p.history_days = Math.min(14, p.history_days);
  return { profile: p };
};
const alertMsg = () => {};
const renderTabSettings = () => {};
const loadTab = () => { reloaded += 1; };
""" + js_code("function saveTabSetting", "function fillGlobalSettings", "function saveGlobalSetting") + r"""
const cut = el('f-faction-cut', 'faction_cut', '100'), dep = el('f-dep-bw', 'deposit_blackwater', '100');
const days = el('f-hist-days', 'history_days'), hours = el('f-post-hours', 'post_hours');
const other = el('f-other', 'track_other_faction', null, 'checkbox');
(async () => {
  const out = {};
  fillGlobalSettings(state.status.profile);
  out.filled = [cut.value, dep.value, days.value, hours.value, other.checked];
  cut.value = '7.5'; await saveGlobalSetting(cut);
  out.msg = cut.msg.innerHTML;
  days.value = '30'; document.activeElement = days; await saveGlobalSetting(days);
  out.days = days.value;
  other.checked = false; await saveGlobalSetting(other);
  dep.value = ' '; await saveGlobalSetting(dep);
  out.dep = dep.value;
  document.activeElement = cut; cut.value = '9'; fillGlobalSettings(state.status.profile);
  out.typing = cut.value;
  Object.assign(out, { posted, reloaded, data: state.data, other: other.checked });
  console.log(JSON.stringify(out));
})();
""")
        out = json.loads(self.run_js(code))
        self.assertEqual(out["filled"], ["5", "300", "3", "24", True])
        self.assertEqual(out["posted"], [["settings", {"faction_cut": 0.075}], ["settings", {"history_days": 30}],
                                         ["settings", {"track_other_faction": False}]])   # one key each; emptied: none
        self.assertIn("Saved.", out["msg"])
        self.assertEqual(out["days"], "14")          # what the app kept, even in the box you typed in
        self.assertEqual(out["dep"], "300")          # emptied: the saved value back
        self.assertEqual(out["typing"], "9")         # a refresh never writes under your typing
        self.assertEqual((out["reloaded"], out["data"], out["other"]), (3, {}, False))

    def test_market_pattern_picker(self):
        """1.12.1: the Market's views in the addon's order and names, and on Patterns the addon's
        pattern picker: "All patterns (n)" first (the default), then each pattern items show now,
        in the legend's order ("Dip (3)"); the picked one stays listed, its meaning on hover. The
        app filters and pages the list; a row's number and tag are the picked pattern's."""
        dip = {"type": "dip", "tone": "buy", "text": "Dip", "units": 4, "cost": 4000, "target": 1500, "profit": 1800, "verified": True}
        spike = {"type": "spike", "tone": "sell", "text": "Spike"}
        rng = {"type": "range", "tone": "buy", "text": "Range", "units": 2, "cost": 100, "sell_near": 9000, "profit": 9000, "verified": True}
        row = {"key": "1", "name": "Iron Ore", "price": 1000, "min_price": 900, "change_24h": 0.1, "change_7d": 0.2, "spark": [1, 2, 3],
               "qty": 10, "sold_per_day": 2, "sold_price": 950, "signals": [spike, rng, dip], "strength": 50}
        first = {"rows": [row], "total": 1, "offset": 0, "limit": 60, "snapshots": 50, "holidays": [],
                 "sig_counts": {"dip": 3, "spike": 1, "range": 1}, "sig_all": 4}
        none = {**first, "rows": [], "total": 0, "sig_counts": {"dip": 3}, "sig_all": 3}
        names = KIT + FORMAT + TABLE + ("function itemCell", "function starCell", "function sparkline", "function holidayChip", "SIGNALS",
                                        "function sigBadge", "function signalOpportunity", "MARKET_CHIPS", "MARKET_NUMBER",
                                        "function patternOptions", "function patternPicker", "function loadMarket")
        body = ("await loadMarket(); Object.assign(out, { path: paths.at(-1), pick: $('#mkt-pattern').innerHTML, hidden: $('#mkt-pattern').hidden,"
                " tip: $('#mkt-pattern').title, chips: $('#market-chips').innerHTML, table: $('#market-table').innerHTML,"
                " dip: money(1800), range: money(9000) });"
                f"\nNEXT = {json.dumps(none)}; state.marketSignal = 'uptrend'; await loadMarket();"
                " out.pick2 = $('#mkt-pattern').innerHTML; out.empty = $('#market-table').innerHTML;"
                f"\nNEXT = {json.dumps(first)}; state.marketFilter = 'gainers'; await loadMarket();"
                " Object.assign(out, { path3: paths.at(-1), pick3: $('#mkt-pattern').innerHTML, hidden3: $('#mkt-pattern').hidden });")
        pre = (f"let NEXT = {json.dumps(first)}; const paths = [];\n"
               "const cached = async (k, path) => { paths.push(path); return NEXT; };\n"
               "const TZ = 0; const openItem = () => {}; const loadTab = () => {};\n"
               "const state = { house: { market: 'home' }, marketFilter: 'patterns', marketSignal: 'dip', filters: {}, sort: {}, limit: {},"
               " page: {}, pageSig: {}, expanded: { has: () => true, add() {}, delete() {} }, dataRange: { live: true },"
               " status: { profile: { watchlist: [], faction: 'horde' } } };")
        out = self.js(names, body, pre=pre)
        self.assertEqual(re.findall(r'data-mkt="(\w+)"', out["chips"]), ["patterns", "gainers", "losers", "sellers", "all", "watch"])
        self.assertIn("sig=dip", out["path"])
        self.assertFalse(out["hidden"])
        self.assertIn('data-mkt-sig aria-label="Pattern"', out["pick"])
        self.assertEqual(re.findall(r"<option[^>]*>([^<]*)</option>", out["pick"]),
                         ["All patterns (4)", "Dip (3)", "Spike (1)", "Range (1)"])
        self.assertIn('<option value="dip" selected>', out["pick"])
        self.assertTrue(out["tip"].startswith("Price is far below its own 7-day median"))
        self.assert_glance(out["table"], "market")
        self.assertEqual(re.search(r'class="sig sig-\w+"[^>]*>([^<]+)<', out["table"]).group(1), "Dip")  # the picked one's tag
        self.assertIn(out["dip"], out["table"])                                      # and its profit,
        self.assertNotIn(out["range"], out["table"])                                 # not another pattern's
        self.assertIn("Uptrend (0)", out["pick2"])                                   # picked: listed with none
        self.assertIn("No items show Uptrend right now.", out["empty"])
        self.assertIn("sig=all", out["path3"])                                       # other views: no picker
        self.assertEqual((out["pick3"], out["hidden3"]), ("", True))

    def test_patterns_tab_pattern_picker(self):
        """1.12.2: the Patterns tab picks the pattern type with the Market's drop-down, not chips:
        the same helper, names, order and counts (items showing each pattern), "All patterns (n)"
        first and picked by default, what the picked pattern means on hover. It sits in the
        toolbar after the filter, as the Market's sits after its search."""
        dip = {"type": "dip", "tone": "buy", "text": "Dip", "units": 4, "cost": 4000, "target": 1500, "profit": 1800, "verified": True}
        spike = {"type": "spike", "tone": "sell", "text": "Spike"}
        rng = {"type": "range", "tone": "buy", "text": "Range", "units": 2, "cost": 100, "sell_near": 9000, "profit": 9000, "verified": True}
        up = {"type": "uptrend", "tone": "info", "text": "Uptrend"}

        def row(key, name, sigs):
            return {"key": key, "name": name, "price": 1000, "change_24h": 0.1, "change_7d": 0.2, "change_72h": 0.1, "spark": [1, 2, 3],
                    "qty": 10, "sold_per_day": 2, "signals": sigs, "strength": 50, "rank": 0}
        d = {"rows": [row("1", "Iron Ore", [spike, rng, dip]), row("2", "Copper Ore", [dip]), row("3", "Tin Ore", [up])],
             "snapshots": 50, "liquid": 3, "first_ts": None, "window_days": 7, "track_record": {},
             "profile": {"hours": [0] * 24, "meaningful": False, "items": 0}}
        names = KIT + FORMAT + TABLE + ("function itemCell", "function starCell", "function sparkline", "function hourProfile", "SIGNALS",
                                        "function sigBadge", "function signalOpportunity", "function patternOptions",
                                        "function patternPicker", "function loadTrends")
        body = ("await loadTrends(); Object.assign(out, { pick: $('#trends-pattern').innerHTML, hidden: $('#trends-pattern').hidden,"
                " tip: $('#trends-pattern').title, table: $('#trends-table').innerHTML,"
                " market: selectHtml('data-trends-sig aria-label=\"Pattern\"', patternOptions({ dip: 2, spike: 1, uptrend: 1, range: 1 }, 3, 'all'), 'all') });"
                "\nstate.signalFilter = 'dip'; await loadTrends();"
                " Object.assign(out, { pick2: $('#trends-pattern').innerHTML, tip2: $('#trends-pattern').title, table2: $('#trends-table').innerHTML });"
                "\nstate.signalFilter = 'oversold'; await loadTrends();"
                " Object.assign(out, { pick3: $('#trends-pattern').innerHTML, empty: $('#trends-table').innerHTML });")
        pre = (f"const D = {json.dumps(d)};\n"
               "const cached = async () => D;\n"
               "const TZ = 0; const openItem = () => {};\n"
               "const state = { house: { trends: 'home' }, signalFilter: 'all', filters: {}, sort: {}, limit: {},"
               " page: {}, pageSig: {}, expanded: { has: () => true, add() {}, delete() {} }, dataRange: { live: true },"
               " status: { profile: { watchlist: [], faction: 'horde' } } };")
        out = self.js(names, body, pre=pre)
        # the Market's picker: same helper, names, order, counts and default
        self.assertEqual(out["pick"], out["market"])
        self.assertEqual(re.findall(r"<option[^>]*>([^<]*)</option>", out["pick"]),
                         ["All patterns (3)", "Dip (2)", "Spike (1)", "Uptrend (1)", "Range (1)"])
        self.assertIn('<option value="all" selected>', out["pick"])
        self.assertFalse(out["hidden"])
        self.assertEqual(out["tip"], "Pattern")
        self.assertEqual(len(table_rows(out["table"])), 3)
        self.assert_glance(out["table"], "patterns")
        # a pattern picked: its items only, its meaning on hover
        self.assertIn('<option value="dip" selected>', out["pick2"])
        self.assertTrue(out["tip2"].startswith("Price is far below its own 7-day median"))
        self.assertEqual(len(table_rows(out["table2"])), 2)
        self.assertNotIn("Tin Ore", out["table2"])
        self.assertIn('<option value="oversold" selected>Oversold (0)</option>', out["pick3"])  # picked: listed with none
        self.assertIn("No items show Oversold right now.", out["empty"])
        # the chips it replaces are gone; one picker, built in one place, used by both lists
        html = (APP_JS.parent / "index.html").read_text()
        js = APP_JS.read_text()
        self.assertNotIn("signal-chips", html + js)
        self.assertNotIn("data-sig=", js)
        self.assertEqual(js.count('aria-label="Pattern"'), 1)
        self.assertIn('aria-label="Pattern"', js_function("patternPicker"))
        for loader in ("loadMarket", "loadTrends"):
            self.assertIn("patternPicker(", js_function(loader), loader)
        self.assertIn("$('#trends-pattern').onchange", js)
        # in the toolbar after the filter, as the Market's after its search; the other filters stay
        tab = html[html.index('id="tab-patterns"'):html.index('id="tab-character"')]
        toolbar = tab[tab.index('<div class="toolbar">'):tab.index('id="hour-card"')]
        self.assertLess(toolbar.index('data-house="trends"'), toolbar.index('data-filter="trends"'))
        self.assertLess(toolbar.index('data-filter="trends"'), toolbar.index('id="trends-pattern"'))
        self.assertIn('<span class="toolbar-group" id="trends-pattern" hidden></span>', toolbar)
        self.assertIn('<span class="toolbar-group" id="mkt-pattern" hidden></span>', html)

    def test_patterns_tab_rows_show_the_picked_pattern(self):
        """1.12.2: with a pattern picked, a Patterns tab row's tag and profit are that pattern's (as
        the Market's since 1.12.1), and the list sorts by that profit. With All patterns, as before:
        the first pattern's tag and the best profit of any, sorted by the best buy profit."""
        dip = {"type": "dip", "tone": "buy", "text": "Dip", "units": 4, "cost": 4000, "target": 1500, "profit": 1800, "verified": True}
        spike = {"type": "spike", "tone": "sell", "text": "Spike"}
        rng = {"type": "range", "tone": "buy", "text": "Range", "units": 2, "cost": 100, "sell_near": 9000, "profit": 9000, "verified": True}
        dip2 = dict(dip, profit=5000)

        def row(key, name, sigs, rank):
            return {"key": key, "name": name, "price": 1000, "change_24h": 0.1, "change_7d": 0.2, "change_72h": 0.1, "spark": [1, 2, 3],
                    "qty": 10, "sold_per_day": 2, "signals": sigs, "strength": 50, "rank": rank}
        d = {"rows": [row("2", "Copper Ore", [dip2], 5000), row("1", "Iron Ore", [spike, rng, dip], 9000)],
             "snapshots": 50, "liquid": 2, "first_ts": None, "window_days": 7, "track_record": {},
             "profile": {"hours": [0] * 24, "meaningful": False, "items": 0}}
        names = KIT + FORMAT + TABLE + ("function itemCell", "function starCell", "function sparkline", "function hourProfile", "SIGNALS",
                                        "function sigBadge", "function signalOpportunity", "function patternOptions",
                                        "function patternPicker", "function loadTrends")
        body = ("await loadTrends(); out.all = $('#trends-table').innerHTML;"
                "\nstate.signalFilter = 'dip'; await loadTrends(); out.dip = $('#trends-table').innerHTML;"
                "\nout.m = [money(9000), money(5000), money(1800)];")
        pre = (f"const D = {json.dumps(d)};\n"
               "const cached = async () => D;\n"
               "const TZ = 0; const openItem = () => {};\n"
               "const state = { house: { trends: 'home' }, signalFilter: 'all', filters: {}, sort: {}, limit: {},"
               " page: {}, pageSig: {}, expanded: { has: () => true, add() {}, delete() {} }, dataRange: { live: true },"
               " status: { profile: { watchlist: [], faction: 'horde' } } };")
        out = self.js(names, body, pre=pre)
        m9000, m5000, m1800 = out["m"]

        def shown(html):
            """[(name, its tag, its row html)] in the order the table lists them"""
            res = []
            for _attrs, cells in table_rows(html):
                text = "".join(c[2] for c in cells)
                name = re.search(r"(Iron|Copper) Ore", text).group(0)
                res.append((name, re.search(r'class="sig sig-\w+"[^>]*>([^<]+)<', text).group(1), text))
            return res
        before = shown(out["all"])
        self.assert_glance(out["all"], "patterns")
        self.assertEqual([(n, t) for n, t, _ in before], [("Iron Ore", "Spike"), ("Copper Ore", "Dip")])  # as before
        self.assertIn(m9000, before[0][2])                                     # the best profit of any pattern
        picked = shown(out["dip"])
        self.assert_glance(out["dip"], "patterns")
        self.assertEqual([(n, t) for n, t, _ in picked], [("Copper Ore", "Dip"), ("Iron Ore", "Dip")])  # by the dip's profit
        self.assertIn(m5000, picked[0][2])
        self.assertIn(m1800, picked[1][2])                                     # the dip's profit,
        self.assertNotIn(m9000, picked[1][2])                                  # not the range's

    def test_time_of_day_plural(self):
        """L2: "Based on 1 item that sells regularly", not "1 items"."""
        out = self.js(FORMAT + ("function hourProfile",),
                      "const p = (n) => ({ hours: Array.from({ length: 24 }, (_, h) => (h - 12) / 100), meaningful: true, items: n });"
                      "\nhourProfile($('#a'), p(1), ''); out.one = $('#a').innerHTML;"
                      "\nhourProfile($('#b'), p(5), ''); out.five = $('#b').innerHTML;")
        self.assertIn("Based on 1 item that sells regularly", out["one"])
        self.assertIn("Based on 5 items that sell regularly", out["five"])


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


class PageMarkup(unittest.TestCase):
    def test_settings_form_always_reaches_save(self):
        """The browser's own form checks must never block Save: gold from the addon has
        silver in it (22.22), and an invalid field inside the closed Assumptions card can't
        show its message, so Save silently did nothing. The server clamps every value."""
        html = (APP_JS.parent / "index.html").read_text()
        form = re.search(r'<form id="profile-form"[^>]*>', html).group(0)
        self.assertIn("novalidate", form)
        gold = re.search(r'<input[^>]*id="f-gold"[^>]*>', html).group(0)
        self.assertIn('step="any"', gold)

    def tab_html(self, tab):
        html = (APP_JS.parent / "index.html").read_text()
        start = html.index(f'id="tab-{tab}"')
        end = html.find('<section class="panel', start + 10)
        return html[start:end if end > 0 else html.index("</main>")]

    def test_web_layout_sweep(self):
        """The web's layout rules, checked on the page itself:
        - each tab's own settings sit in its toolbar (F5), and none is left in My Character;
        - Settings, not Setup, in everything you read;
        - every drawer opens with the arrow back left of its title, the actions on the right,
          and no text "Back" button anywhere (F9);
        - the creature drawer is built from the shared detail layout (F10);
        - lists that show part of their rows have the pager (F8);
        - the page never posts the old shared settings;
        - no "check back", "check often" or "/reload" in what you read (install messages and the
          item chart, block G, aside)."""
        html = (APP_JS.parent / "index.html").read_text()
        js = APP_JS.read_text()
        css = (APP_JS.parent / "style.css").read_text()
        want = {"plan": ["plan_min_profit plan_min_roi"], "deals": ["deals_min_profit deals_min_roi"],
                "crafting": ["crafting_min_profit crafting_min_roi max_crafts own_value use_known_recipes"],
                "gathering": ["gathering_competition", "kill_rate"], "farming": ["farming_competition"],
                "enemies": ["enemies_competition"]}
        for tab, sets in want.items():
            for keys in sets:
                self.assertIn(f'data-settings="{keys}"', self.tab_html(tab), tab)
        self.assertIn('id="f-gold"', self.tab_html("plan"))                       # Spend, on the Plan
        mine = self.tab_html("character")
        for gone in ("f-gold", "f-min-profit", "f-min-roi", "f-max-crafts", "f-competition", "f-kill-rate", "f-own-value", "f-known"):
            self.assertFalse(f'id="{gone}"' in mine, gone)
            if gone != "f-gold":  # (Spend, on the Plan)
                self.assertFalse(f"'#{gone}'" in js, gone)
        self.assertFalse("Assumptions" in js, "a link to fields that moved")
        # Settings, not Setup
        visible = re.sub(r"<[^>]*>", " ", re.sub(r"<(script|style)[^>]*>.*?</\1>", "", html, flags=re.S))
        self.assertNotIn("Setup", visible)
        self.assertNotIn("Setup", " ".join(re.findall(r'(?:title|aria-label)="([^"]*)"', html)))
        code = "\n".join(line for line in js.splitlines() if not line.strip().startswith("//"))
        # (in the code's strings, what a page can show; not its names, such as the first start's openSetup)
        shown = [s for s in re.findall(r"'[^'\n]*'|\"[^\"\n]*\"|`[^`]*`", code) if re.search(r"\bSetup\b", s)]
        self.assertFalse(shown, shown[:3])
        # one drawer header: the arrow back, the title, the actions
        heads = re.findall(r'<div class="drawer-head">(.*?)\n  </div>', html, re.S)
        self.assertEqual(len(heads), 2)
        for head in heads:
            parts = re.findall(r'class="(icon-btn back|d-title|d-actions)"', head)
            self.assertEqual(parts, ["icon-btn back", "d-title", "d-actions"], head)
            self.assertIn('href="#i-back"', head.split('class="d-title"')[0])
            self.assertNotIn("#i-close", head)
        self.assertFalse(">Back<" in html + js, "a text Back button")
        creature = js_function("renderCreature")
        for part in ("detailTop(portrait(", "detailSection('Drops'"):
            self.assertIn(part, creature)
        # pages
        self.assertIn('class="pager"', js_function("pager"))
        self.assertIn(".pager {", css)
        for loader in ("loadBestiary", "loadMarket"):
            src = js_function(loader)
            self.assertIn("offset=${off}", src, loader)
            self.assertIn("page: { total: d.total", src, loader)
        farm = js_function("loadFarming")
        for part in ("params.set('offset'", "page: {", "sorts: true", "Enemies lists every one"):
            self.assertIn(part, farm)
        # the Market opens on Patterns, its first section (as the addon's)
        self.assertIn("marketFilter: 'patterns'", js)
        self.assertTrue(js_const("MARKET_CHIPS").split("{", 1)[1].strip().startswith("patterns: 'Patterns'"))
        self.assertIn('<h3 id="market-title">Patterns</h3>', html)
        # the old shared settings are never sent
        for legacy in ("min_profit_gold", "min_roi:", "node_competition:", "kill_rate:"):
            self.assertNotIn(legacy, js_function("saveProfile"), legacy)
        self.assertFalse("min_profit_gold" in js, "the old shared Min profit")
        # plain text: nothing to do by hand, no "check back"
        allowed = ("Restart WoW once", "Type /reload in game to load the new addon.", "Click Update addon, then /reload in game.",
                   "Updated. Type /reload in game.", "so check back in a few hours")
        for phrase in ("check back", "check often", "/reload"):
            for line in (html + "\n" + js).splitlines():
                if phrase in line and not line.strip().startswith("//") and not any(a in line for a in allowed):
                    self.fail(f"{phrase!r} in: {line.strip()[:160]}")

    def test_global_options_live_in_settings(self):
        """1.12.1: the auction house cuts and deposits, the auction length, price memory and the
        other faction's AH are global options: they're in Settings (Advanced), with the addon's
        headings and names in its order, each saved at once; My Character and its Save keep none."""
        html = (APP_JS.parent / "index.html").read_text()
        js = APP_JS.read_text()
        settings, mine = self.tab_html("setup"), self.tab_html("character")
        self.assertNotIn("Assumptions", html + js)
        keys = ("faction_cut", "blackwater_cut", "deposit_faction", "deposit_blackwater", "post_hours", "history_days", "track_other_faction")
        from wowgold import config
        for key in keys:
            self.assertEqual(settings.count(f'data-global="{key}"'), 1, key)
            self.assertNotIn(key, mine, key)
            self.assertNotIn(key, js_function("saveProfile") + js_function("fillProfile"), key)
            self.assertIn(key, config.PROFILE_DEFAULTS, key)
        for gone in ("f-faction-cut", "f-bw-cut", "f-dep-faction", "f-dep-bw", "f-post-hours", "f-hist-days", "f-other"):
            self.assertIn(f'id="{gone}"', settings, gone)
            self.assertNotIn(f'id="{gone}"', mine, gone)
        self.assertIn("$$('[data-global]').forEach((el) => { el.onchange = () => saveGlobalSetting(el); });", js)
        # the addon's Settings -> Advanced: its headings, then its names in its order
        lua = (APP_JS.parent.parent / "addon" / "WoWGoldFinder" / "Settings.lua").read_text()
        adv = re.search(r"^local function buildAdvanced.*?^end", lua, re.S | re.M).group(0)
        addon_heads = re.findall(r'heading\(a, "([^"\\]+)"', adv)[:2]
        addon_names = [n.rstrip(":") for n in re.findall(r'(?:numberBox|ns\.Choice|ns\.Switch)\(a, "([^"]+)"', adv)]
        self.assertEqual(addon_heads, ["Auction house costs", "Estimates"])
        group = settings[settings.index('<h3 class="group-title">Advanced</h3>'):settings.index('id="region-card"')]
        self.assertEqual(re.findall(r'<div class="section-head"[^>]*><h3>([^<]+)</h3>', group), addon_heads)
        labels = [visible_text(re.sub(r"<select.*?</select>", "", lab, flags=re.S))
                  for lab in re.findall(r"<label\b[^>]*>(.*?)</label>", group, re.S) if "data-global" in lab]
        self.assertEqual(labels, addon_names)

    def test_market_views_and_patterns_match_the_addon(self):
        """1.12.1: the Market's views have the addon's names in its order (its Alerts are the
        web's bell), and the pattern picker's types are the addon's, in its order, with its names
        (UI_REVIEW 1.3: the app draws a breakout's direction as an arrow, the addon as a word)."""
        lua = (APP_JS.parent.parent / "addon" / "WoWGoldFinder" / "Market.lua").read_text()
        chips = re.search(r"^local CHIPS = \{(.*?)^\}", lua, re.S | re.M).group(1)
        addon_views = [n for n in re.findall(r'label = "([^"]+)"', chips) if n != "Alerts"]
        self.assertEqual(re.findall(r"\w+: '([^']+)'", js_const("MARKET_CHIPS")), addon_views)
        types = re.search(r"^ns\.SIGNAL_TYPES = \{(.*?)^\}", lua, re.S | re.M).group(1)
        addon_types = re.findall(r'\{ "(\w+)", "([^"]+)"', types)
        web_types = re.findall(r"^  (\w+): \['([^']+)'", js_const("SIGNALS"), re.M)
        self.assertEqual([(k, n.replace(" ↑", " up").replace(" ↓", "")) for k, n in web_types], addon_types)
        # the picker sits with the list's other controls, after Find (the addon's order: find, pattern, thin items)
        market = self.tab_html("market")
        self.assertLess(market.index('data-filter="market"'), market.index('id="mkt-pattern"'))
        self.assertLess(market.index('id="mkt-pattern"'), market.index('id="mkt-thin"'))

    def test_code_calls_the_page_settings(self):
        """1.12.1: comments and docstrings call the page Settings, as the page does (its route
        and function names stay)."""
        root = APP_JS.parent.parent
        for f in sorted((root / "wowgold").glob("*.py")) + [root / "tests" / "test_token_rotation.py"]:
            for n, line in enumerate(f.read_text().splitlines(), 1):
                self.assertNotRegex(line, r"\bSetup\b", f"{f.name}:{n}")


class ServerPages(unittest.TestCase):
    """F8: the Enemies, Market and Farming lists come from the app a page at a time: `offset` and
    `limit` in, the page and the list's `total` out."""

    def setUp(self):
        import threading
        from http.server import ThreadingHTTPServer
        from wowgold import config, server

        class StubApp:
            def __init__(self):
                self.p = config.validate_profile({})
                self.market_limits, self.market_chips, self.farming_tops = [], [], []
                self.xp_tops = []

            def profile(self, user):
                return self.p

            def provenance(self, p):
                return {}

            def run_bestiary(self, p, *args, **kw):
                return {"rows": [{"npc_id": i} for i in range(200)], "total": 200, "level": 10}

            def run_market(self, p, house, tz, chip, q, thin, limit=300):
                self.market_limits.append(limit)
                self.market_chips.append(chip)
                # every third shows a pattern (a dip or a range, with a profit), every ninth a spike too
                rows = [{"key": str(i), "strength": i,
                         "signals": [{"type": "range" if i % 2 else "dip", "profit": i % 7}] + ([{"type": "spike"}] if i % 9 == 0 else [])
                         if i % 3 == 0 else []} for i in range(130)]
                return {"rows": rows[:limit], "total": len(rows), "liquid": 1, "snapshots": 1}

            def run_farming(self, p, level=None, top=40):
                self.farming_tops.append(top)
                rows = [{"npc_id": i, "name": f"Mob {i}", "gold_h": 1000 - i, "kills_h": i % 50,
                         "trip": {"min": i} if i % 2 else None} for i in range(top)]
                return {"rows": rows, "level": 10, "has_data": True}

            def run_xp(self, p, level=None, top=30):
                self.xp_tops.append(top)
                rows = [{"npc_id": i, "name": f"Mob {i}", "xp_h": 5000 - i, "xp": i % 7, "kills_h": i % 50,
                         "level_h": 9000 / (5000 - i), "gold_h": i, "trip": {"min": i} if i % 2 else None}
                        for i in range(min(top, 130))]
                return {"rows": rows, "level": 10, "has_data": True, "to_level": 9000}

            def run_holidays(self):
                return []

        self.server = server
        self.kept = server.Handler.app
        server.Handler.app = self.stub = StubApp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.server.Handler.app = self.kept

    def get(self, path):
        import urllib.request
        with urllib.request.urlopen(self.base + path) as r:
            return json.loads(r.read())

    def test_offset_limit_and_total(self):
        first = self.get("/api/bestiary")
        self.assertEqual((first["total"], first["offset"], first["limit"], len(first["rows"])), (200, 0, 80, 80))
        second = self.get("/api/bestiary?offset=80")
        self.assertEqual((second["rows"][0]["npc_id"], len(second["rows"])), (80, 80))
        last = self.get("/api/bestiary?offset=160")
        self.assertEqual(len(last["rows"]), 40)
        self.assertEqual(self.get("/api/bestiary?offset=9999")["offset"], 199)  # past the end: the last row
        self.assertEqual(len(self.get("/api/bestiary?limit=10&offset=5")["rows"]), 10)
        m = self.get("/api/market?offset=60")
        self.assertEqual((m["total"], m["offset"], m["limit"], m["rows"][0]["key"], len(m["rows"])), (130, 60, 60, "60", 60))
        self.assertEqual(self.stub.market_limits[-1], None)  # the whole list, then the page
        self.assertEqual(len(self.get("/api/market?offset=120")["rows"]), 10)

    def test_market_pattern_picker(self):
        """1.12.1: the Market's Patterns for one pattern type (`sig`, as the addon's picker): only
        the items showing it, best profit of that type first, then the strongest; the picker's
        counts are always the whole list's."""
        d = self.get("/api/market?chip=patterns")
        self.assertEqual((d["total"], d["sig_all"], d["sig_counts"]), (44, 44, {"dip": 22, "range": 22, "spike": 15}))
        spike = self.get("/api/market?chip=patterns&sig=spike")
        self.assertEqual((spike["total"], spike["sig_all"], spike["sig_counts"]), (15, 44, d["sig_counts"]))
        self.assertTrue(all(any(s["type"] == "spike" for s in r["signals"]) for r in spike["rows"]))
        self.assertEqual([r["key"] for r in spike["rows"][:3]], ["126", "117", "108"])  # no spike profit: the strongest
        dips = self.get("/api/market?chip=patterns&sig=dip")["rows"]
        self.assertEqual(len(dips), 22)
        profits = [r["signals"][0]["profit"] for r in dips]
        self.assertEqual(profits, sorted(profits, reverse=True))
        self.assertEqual(self.get("/api/market?chip=patterns&sig=uptrend")["total"], 0)
        self.assertEqual(self.get("/api/market?chip=patterns&sig=")["total"], 44)  # empty: all of them

    def test_market_patterns(self):
        """The Market's Patterns: the items showing a pattern, best profit first, then the strongest."""
        d = self.get("/api/market?chip=patterns")
        self.assertEqual(self.stub.market_chips[-1], "all")
        self.assertEqual(d["total"], 44)                                       # every third of 130
        self.assertTrue(all(r["signals"] for r in d["rows"]))
        profits = [r["signals"][0]["profit"] for r in d["rows"]]
        self.assertEqual(profits, sorted(profits, reverse=True))
        self.assertEqual([r["key"] for r in d["rows"][:2]], ["111", "90"])     # profit 6: strength 111 before 90
        self.assertEqual(self.get("/api/market?chip=patterns&offset=40")["rows"][-1]["signals"][0]["profit"], 0)

    def test_farming_pages(self):
        """Farming: the app's best 160 creatures, 40 a page, in the order the page asks."""
        first = self.get("/api/farming")
        self.assertEqual(self.stub.farming_tops[-1], 160)
        self.assertEqual((first["total"], first["offset"], first["limit"], len(first["rows"]), first["top"]), (160, 0, 40, 40, 160))
        self.assertEqual(first["rows"][0]["npc_id"], 0)                        # the app's order: gold an hour
        page3 = self.get("/api/farming?offset=80")
        self.assertEqual((page3["rows"][0]["npc_id"], len(page3["rows"])), (80, 40))
        self.assertEqual(self.get("/api/farming?offset=9999")["offset"], 159)
        self.assertEqual(len(self.get("/api/farming?limit=10&offset=5")["rows"]), 10)
        kills = self.get("/api/farming?sort=kills_h")["rows"]
        self.assertEqual([r["kills_h"] for r in kills[:4]], [49, 49, 49, 48])  # highest first
        trip = self.get("/api/farming?sort=trip&asc=1")
        self.assertEqual([r["npc_id"] for r in trip["rows"][:2]], [1, 3])      # nearest first
        last = self.get("/api/farming?sort=trip&asc=1&offset=120")["rows"]
        self.assertTrue(all(r["trip"] is None for r in last))                  # no way known: last
        self.assertEqual(self.get("/api/farming?sort=bogus")["rows"][0]["npc_id"], 0)

    def test_xp_pages(self):
        """1.12.1: the XP list is the app's best 160 creatures (not 30), 40 a page, in the order the
        page asks; the pager's hover says how many the app keeps."""
        first = self.get("/api/xp")
        self.assertEqual(self.stub.xp_tops[-1], 160)
        self.assertEqual((first["total"], first["offset"], first["limit"], len(first["rows"]), first["top"]), (130, 0, 40, 40, 160))
        self.assertEqual((first["rows"][0]["npc_id"], first["to_level"]), (0, 9000))  # the app's order: XP an hour
        last = self.get("/api/xp?offset=120")
        self.assertEqual((last["rows"][0]["npc_id"], len(last["rows"])), (120, 10))
        kills = self.get("/api/xp?sort=kills_h")["rows"]
        self.assertEqual([r["kills_h"] for r in kills[:3]], [49, 49, 48])     # highest first
        quick = self.get("/api/xp?sort=to_level&asc=1")["rows"]                 # soonest to level first
        self.assertEqual([r["npc_id"] for r in quick[:2]], [0, 1])
        slow = self.get("/api/xp?sort=to_level")["rows"]
        self.assertEqual(slow[0]["npc_id"], 129)
        trip = self.get("/api/xp?sort=trip&asc=1&offset=80")["rows"]
        self.assertTrue(all(r["trip"] is None for r in trip[-10:]))           # no way known: last
        js = (Path(__file__).resolve().parent.parent / "web" / "app.js").read_text()
        self.assertIn("The app keeps the ${num(d.top)} creatures giving the most XP around your level", js)

"""Candles of any timeframe (wowgold/charts.py): the base rows, sales in hours with no listing (G4),
open = the close before, lossless strings for the addon, the addon's windows, Auto, and the same
candles from Chart.lua in Lua 5.1 (the parity test)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wowgold import addon, charts  # noqa: E402

H, D = charts.HOUR, charts.DAY
END_TS = 20_000 * D + 13 * H + 1234   # a Thursday afternoon (UTC)
END_H, END_D = END_TS // H, END_TS // D


def made_up(seed, hours=20 * 24, days=70):
    """An item's random history: hourly snapshots (some hours twice, some not at all), sales (some in
    hours with no listing), and daily rows with gaps."""
    rng = random.Random(seed)
    points, sales = [], []
    price = rng.randint(50, 50_000)
    for i in range(END_H - hours, END_H + 1):
        if rng.random() < 0.3:
            pass  # nothing listed this hour
        else:
            for _ in range(rng.choice((1, 1, 2))):
                price = max(1, price + rng.randint(-price // 20 - 1, price // 20 + 1))
                points.append((i * H + rng.randint(0, H - 1), max(1, price - rng.randint(0, price // 10)), price,
                               rng.randint(0, 400)))
        if rng.random() < 0.25:
            units = rng.randint(1, 20)
            sales.append((i * H + rng.randint(0, H - 1), units, units * (price + rng.randint(-price // 10, price // 10))))
    points.sort()
    sales.sort()
    daily = []
    p = rng.randint(50, 50_000)
    for d in range(END_D - days, END_D + 1):
        if rng.random() < 0.15:
            continue
        o = p
        c = max(1, p + rng.randint(-p // 10 - 1, p // 10 + 1))
        hi, lo = max(o, c) + rng.randint(0, p // 20), max(1, min(o, c) - rng.randint(0, p // 20))
        n = rng.randint(1, 24)
        daily.append({"day": d * D, "open": o, "high": hi, "low": lo, "close": c, "min_low": max(1, lo - rng.randint(0, 5)),
                      "qty_sum": rng.randint(0, 500 * n), "points": n, "sold": rng.choice((0, 0, rng.randint(1, 90)))})
        p = c
    return charts.hourly_rows(points, sales), charts.daily_rows(daily)


def same_candles(test, got, want, what):
    test.assertEqual(len(got), len(want), what)
    for g, w in zip(got, want):
        test.assertEqual(g[:6], w[:6], what)              # slot, open, high, low, close, cheapest: exact
        test.assertLessEqual(abs(g[6] - w[6]), 0.5 + 1e-9, what)  # listed: an average, to the unit (the ready-made 12h)
        test.assertEqual(g[7], w[7], what)                # sold
        test.assertLessEqual(abs(g[8] - w[8]), 0.5 + 1e-9, what)  # paid: the average, to the copper


class Candles(unittest.TestCase):
    def test_sales_in_hours_with_no_listing_count(self):
        """G4: a sale in an hour with no listing point is a row of its own and counts in its candle;
        sales before any price have nothing to be drawn at."""
        rows = charts.hourly_rows([(10 * H + 5, 90, 100, 3), (10 * H + 900, 95, 104, 2)],
                                  [(9 * H + 1, 4, 400), (11 * H + 7, 2, 210), (11 * H + 99, 1, 100)])
        self.assertEqual([r[0] for r in rows], [9, 10, 11])
        self.assertEqual(rows[1][1:7], [104, 104, 104, 104, 90, 2])  # the hour's last value, its cheapest, last listed
        self.assertEqual(rows[2][4], None)
        self.assertEqual((rows[2][7], rows[2][8]), (3, 310))
        hourly = charts.aggregate(rows, 1)
        self.assertEqual([b[0] for b in hourly], [10, 11])   # hour 9: sales before any price
        self.assertEqual(hourly[1][1:5], [104, 104, 104, 104])  # a flat candle at the close before
        self.assertEqual(hourly[1][7], 3)
        three = charts.aggregate(rows, 3)                  # hours 9-11 in one candle
        self.assertEqual(len(three), 1)
        self.assertEqual(three[0][7], 7)
        self.assertAlmostEqual(three[0][8], 710 / 7)

    def test_open_is_the_close_before(self):
        rows = [[0, 10, 12, 9, 11, 9, 5, 1, 10], [1, 11, 15, 11, 14, 10, 7, 0, 0], [2, 14, 14, 8, 8, 7, 3, 2, 20],
                [3, 8, 9, 7, 9, 0, 1, 0, 0], [7, 9, 30, 9, 20, 18, 2, 0, 0]]
        bars = charts.aggregate(rows, 3)
        self.assertEqual([b[0] for b in bars], [0, 1, 2])
        s0, s1, s2 = bars
        self.assertEqual(s0[1:6], [10, 15, 8, 8, 7])   # its own first open; high max, low min, close the last
        self.assertEqual(s0[7], 3)
        self.assertAlmostEqual(s0[6], 5)
        self.assertAlmostEqual(s0[8], 10)
        self.assertEqual(s1[1:5], [8, 9, 7, 9])        # open = the close before (8), not its row's own open
        self.assertEqual(s1[5], 0)                     # no cheapest known
        self.assertEqual(s2[1:5], [9, 30, 9, 20])      # after a gap: still the close before
        # the window: the last n slots up to the end
        self.assertEqual([b[0] for b in charts.window(bars, 2, 2)], [1, 2])

    def test_weeks_start_at_the_tuesday_reset(self):
        # 1 Jan 1970 was a Thursday, so day 5 was a Tuesday; every Tuesday starts a new weekly slot
        import datetime
        tue = next(d for d in range(20_000, 20_007) if (d - charts.WEEK_OFFSET) % 7 == 0)
        self.assertEqual(datetime.datetime.fromtimestamp(tue * D, datetime.timezone.utc).weekday(), 1)  # Tuesday
        self.assertEqual(charts.slot_of(tue, 7, charts.WEEK_OFFSET), charts.slot_of(tue + 6, 7, charts.WEEK_OFFSET))
        self.assertEqual(charts.slot_of(tue, 7, charts.WEEK_OFFSET) - 1, charts.slot_of(tue - 1, 7, charts.WEEK_OFFSET))
        self.assertEqual(charts.slot_start("1w", charts.slot_of(tue + 3, 7, charts.WEEK_OFFSET)), tue * D)

    def test_auto(self):
        self.assertEqual(charts.auto_pick([("1h", 72, 30), ("3h", 56, 40)]), "1h")
        self.assertEqual(charts.auto_pick([("1h", 72, 10), ("3h", 56, 30)]), "3h")  # 1h: too few move
        self.assertEqual(charts.auto_pick([("1h", 3, 3), ("3h", 2, 2), ("1d", 5, 1), ("1w", 5, 5)]), "1d")  # most, finer on a tie
        self.assertIsNone(charts.auto_pick([("1h", 0, 0), ("1d", 0, 0)]))


class Strings(unittest.TestCase):
    def test_varints(self):
        rng = random.Random(1)
        vals = [0, 1, 44, 45, 2024, -1, -45, 10 ** 9, -(10 ** 9)] + [rng.randint(-10 ** 7, 10 ** 7) for _ in range(500)]
        s = "".join(charts.sv(v) for v in vals)
        self.assertEqual(charts._svs(s), vals)
        self.assertFalse(set(s) & set('"\\[] '))
        zs = [0, 0, 0, 5, 0, -3, 0, 0]
        self.assertEqual(charts._unzrle(charts.zrle(zs), len(zs), acc=False), zs)

    def test_lossless(self):
        """The addon's strings give back the same rows: prices exact, the average paid to the copper."""
        for seed in range(12):
            hourly, daily = made_up(seed)
            h = [r for r in hourly if r[0] >= END_H - 100]
            back = charts.dec_hourly(charts.enc_hourly(h, END_H), END_H)
            self.assertEqual([r[:8] for r in back], [r[:8] for r in h])
            for b, r in zip(back, h):
                if r[7]:
                    self.assertLessEqual(abs(b[8] / b[7] - r[8] / r[7]), 0.5 + 1e-9)
            d = [r for r in daily if r[0] >= END_D - 30]
            back = charts.dec_bars(charts.enc_daily(d, END_D), END_D)
            # (a day's own open isn't kept: a candle opens at the close before it; the first keeps its own)
            self.assertEqual([r[:1] + r[2:8] for r in back], [r[:1] + r[2:8] for r in d])
            self.assertEqual(back[0][1], d[0][1])
            # the other houses: close prices only
            back = charts.dec_hourly(charts.enc_hourly(h, END_H, full=False), END_H)
            self.assertEqual([(r[0], r[4]) for r in back], [(r[0], r[4]) for r in h if r[4] is not None])

    def test_game_series_give_every_timeframe(self):
        """7 days of hours, 14 ready-made 12h candles and 60 days of days rebuild each timeframe's
        candles (and Auto's pick) exactly as from the full history."""
        for seed in range(30):
            hourly, daily = made_up(seed)
            h, t, d = charts.game_series(hourly, daily, END_H, END_D)
            gh, gd = charts.game_rows(h, t, d, END_H, END_D)
            for name, base, k, n, off in charts.TIMEFRAMES:
                want, end = charts.build(hourly, daily, name, END_H, END_D)
                got, end2 = charts.build(gh, gd, name, END_H, END_D)
                self.assertEqual(end, end2)
                self.assertLessEqual(len(want), n)
                same_candles(self, got, want, f"seed {seed} {name}")
            self.assertEqual(charts.auto(gh, gd, END_H, END_D), charts.auto(hourly, daily, END_H, END_D))

    def test_windows(self):
        h0, t0, d0 = charts.game_windows(END_H, END_D)
        self.assertEqual(h0 % 12, 0)
        self.assertEqual(h0 - t0, 14 * 12)
        self.assertLessEqual(h0, END_H - 7 * 24 + 1)        # 3h: 56 candles = 7 days of hours
        self.assertLessEqual(t0, END_H - 14 * 24 + 1)       # 12h: 14 days
        self.assertLessEqual(d0, END_D - 59)                 # 3d: 60 days
        self.assertGreaterEqual(d0, END_D - 66)

    def test_data_lua_chunks(self):
        """A thousand charts (and index entries) to a Lua function: each well under Lua 5.1's 262143
        constants (two a chart)."""
        items = {str(i): {"home": {"h": "", "t": "", "dd": "", "b": "", "n": 0, "u": 0, "s": []}} for i in range(2500)}
        info = {i: "||Tailoring,75,2500" for i in range(1, 2300)}
        text = addon.data_lua({"charts": {"items": items}, "iteminfo": info})
        funcs = text.split("do local function ")[1:]
        self.assertEqual(len(funcs), 3 + 3)
        self.assertTrue(all(f.count("\nI[") <= addon.CHART_CHUNK for f in funcs))
        luac = shutil.which("luac5.1")
        if luac:
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / "Data.lua"
                p.write_text(text)
                r = subprocess.run([luac, "-p", str(p)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)


# Chart.lua's decoders and candles, run by Lua 5.1 on the app's packed strings
DRIVER = r"""
local chart, eh, ed = ...
local ns = {}
function ns.Split(s, sep)
  local out, i = {}, 1
  if not s or s == "" then return out end
  while true do
    local j = s:find(sep, i, true)
    if not j then out[#out + 1] = s:sub(i) return out end
    out[#out + 1] = s:sub(i, j - 1)
    i = j + 1
  end
end
local items = {}
for line in io.lines() do
  local k, v = line:match("^(%S+) (.*)$")
  items[k] = v:gsub("\\n", "\n"):gsub("\\t", "\t"):gsub("\\\\", "\\")
end
local data = { charts = { fmt = 2, eh = tonumber(eh), ed = tonumber(ed), items = items } }
function ns.Data() return data end
assert(loadfile(chart))("WoWGoldFinder", ns)
local keys = {}
for k in pairs(items) do keys[#keys + 1] = k end
table.sort(keys)
for _, k in ipairs(keys) do
  local e = ns.ChartEntry(k)
  io.write(k, " auto ", tostring(ns.ChartAuto(e)), "\n")
  for _, h in ipairs({ "home", "other" }) do
    for _, t in ipairs(ns.TIMEFRAMES) do
      local bars = ns.ChartCandles(e, h, t.key)
      local out = {}
      for _, b in ipairs(bars) do
        out[#out + 1] = string.format("%d,%.17g,%.17g,%.17g,%.17g,%.17g,%.17g,%.17g,%.17g", b.s, b.o, b.h, b.l, b.c, b.m, b.q, b.v, b.p)
      end
      io.write(k, " ", h, " ", t.key, " ", table.concat(out, ";"), "\n")
    end
  end
end
"""


class Parity(unittest.TestCase):
    def test_lua_builds_the_same_candles(self):
        """Chart.lua (in game) and charts.py (the web app) build the same candles for every
        timeframe from the same strings: your house in full, another as close prices."""
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        want, packed = {}, {}
        for seed in range(16):
            key = str(1000 + seed)
            hourly, daily = made_up(seed)
            oh, od = made_up(seed + 100)
            entry = {}
            for house, (hr, dr, full) in (("home", (hourly, daily, True)), ("other", (oh, od, False))):
                h, t, d = charts.game_series(hr, dr, END_H, END_D, full=full)
                entry[house] = {"h": h, "t": t, "dd": d, "b": "", "n": 0, "u": 0, "s": []}
                gh, gd = charts.game_rows(h, t, d, END_H, END_D)
                for name, *_ in charts.TIMEFRAMES:
                    want[(key, house, name)] = charts.build(gh, gd, name, END_H, END_D)[0]
                if house == "home":
                    want[(key, "auto")] = charts.auto(gh, gd, END_H, END_D)
            packed[key] = addon.pack_chart(entry)
        with tempfile.TemporaryDirectory() as tmp:
            drv = Path(tmp) / "driver.lua"
            drv.write_text(DRIVER)
            stdin = "".join(f"{k} " + v.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t") + "\n"
                            for k, v in packed.items())
            r = subprocess.run([lua, str(drv), str(ROOT / "addon" / "WoWGoldFinder" / "Chart.lua"), str(END_H), str(END_D)],
                               input=stdin, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        seen = 0
        for line in r.stdout.splitlines():
            parts = line.split(" ")
            if parts[1] == "auto":
                self.assertEqual(parts[2], str(want[(parts[0], "auto")]), line)
                continue
            key, house, tf = parts[0], parts[1], parts[2]
            got = [[float(x) for x in c.split(",")] for c in (parts[3] if len(parts) > 3 else "").split(";") if c]
            got = [[int(c[0])] + c[1:6] + [c[6], int(c[7]), c[8]] for c in got]
            exp = want[(key, house, tf)]
            self.assertEqual(len(got), len(exp), line[:80])
            for g, w in zip(got, exp):
                self.assertEqual(g[:6], [w[0]] + [float(x) for x in w[1:6]], f"{key} {house} {tf}")
                self.assertAlmostEqual(g[6], w[6], places=6)
                self.assertEqual(g[7], w[7])
                self.assertAlmostEqual(g[8], w[8], places=6)
            seen += len(got)
        self.assertGreater(seen, 1000)


if __name__ == "__main__":
    unittest.main()

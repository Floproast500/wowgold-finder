"""One time format (BUILD_PLAN §8): how long and how long ago read the same in the app
(wowgold/timefmt.py), the addon (Core.lua: ns.Minutes, ns.Hours, ns.Ago) and the web page
(app.js: minutesText, hoursText, ago). "1h 60m" is gone."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

from test_web import js_function  # noqa: E402
from wowgold import timefmt  # noqa: E402

CORE = Path(__file__).resolve().parent.parent / "addon" / "WoWGoldFinder" / "Core.lua"
MINUTES = [0, 0.4, 0.5, 1, 44.6, 59.4, 59.5, 59.6, 60, 72.4, 119.4, 119.5, 119.6, 600, 1439.6]
HOURS = [0, 0.5, 1, 5.4, 5.5, 47.4, 47.6, 50, 100]
NOW = 1_800_000_000
AGO = [0, 30, 59, 60, 119, 3599, 3600, 3 * 3600 + 3599, 172799, 172800, 9 * 86400 + 5]


def lua_function(src, name):
    a = src.index(f"function {name}(")
    return src[a:src.index("\nend\n", a) + 5]


class TimeFormatTest(unittest.TestCase):
    def want(self):
        return ([timefmt.minutes_text(m) for m in MINUTES], [timefmt.hours_text(h) for h in HOURS],
                [timefmt.ago_text(NOW - s, NOW) for s in AGO])

    def test_python(self):
        m, h, a = self.want()
        self.assertEqual(m[MINUTES.index(59.6)], "1h 0m")    # never "60 min"
        self.assertEqual(m[MINUTES.index(119.6)], "2h 0m")   # never "1h 60m"
        self.assertEqual(m[MINUTES.index(72.4)], "1h 12m")
        self.assertEqual(m[MINUTES.index(44.6)], "45 min")
        self.assertEqual(h[HOURS.index(5.4)], "~5h")
        self.assertEqual(a[AGO.index(30)], "just now")
        self.assertEqual(a[AGO.index(3 * 3600 + 3599)], "3h ago")  # 3h 59m: hours gone by, not rounded up
        self.assertEqual(a[AGO.index(9 * 86400 + 5)], "9 days ago")

    def test_lua_says_the_same(self):
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        src = CORE.read_text()
        body = "\n".join(lua_function(src, n) for n in ("ns.Ago", "ns.Minutes", "ns.Hours"))
        calls = [f"print(ns.Minutes({m}))" for m in MINUTES] + [f"print(ns.Hours({h}))" for h in HOURS] + \
                [f"print(ns.Ago({NOW - s}, {NOW}))" for s in AGO]
        prog = "local ns = {}\nlocal floor, max, min = math.floor, math.max, math.min\n" + body + "\n" + "\n".join(calls)
        out = subprocess.run([lua, "-"], input=prog, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        m, h, a = self.want()
        self.assertEqual(out.stdout.splitlines(), m + h + a)

    def test_web_says_the_same(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        code = "\n".join(js_function(n) for n in ("minutesText", "hoursText", "ago"))
        code += (f"\nconst out = [...{json.dumps(MINUTES)}.map(minutesText), ...{json.dumps(HOURS)}.map(hoursText),"
                 f" ...{json.dumps(AGO)}.map((s) => ago({NOW} - s, {NOW}))];\nconsole.log(JSON.stringify(out));")
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        m, h, a = self.want()
        self.assertEqual(json.loads(out.stdout), m + h + a)


if __name__ == "__main__":
    unittest.main()

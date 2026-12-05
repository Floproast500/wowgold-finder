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
    """The source of one top-level `function name(...) {...}` in app.js."""
    src = APP_JS.read_text()
    m = re.search(r"^function %s\(.*?^}" % re.escape(name), src, re.S | re.M)
    if not m:
        raise AssertionError(f"{name} not found in app.js")
    return m.group(0)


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

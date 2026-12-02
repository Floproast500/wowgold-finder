"""The installer (installer/install.py): app files, shortcuts, the addon in WoW: Forever, an
existing install's data kept on update, and the uninstaller. Runs in a throwaway home folder."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
INSTALLER = ROOT / "installer" / "install.py"


@unittest.skipIf(sys.platform == "win32", "Linux layout")
class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="wowgold-inst-"))
        self.wow = self.home / "Games" / "World of Warcraft" / "_forever_"
        (self.wow / "WTF").mkdir(parents=True)
        # what a package brings in its data/ folder (a stand-in: never your real data)
        self.package_data = self.home / "pkgdata"
        self.package_data.mkdir()
        (self.package_data / "node_spots.json").write_text('{"items": []}')
        (self.package_data / "config.json").write_text('{"client_secret": "not this"}')

    def run_installer(self, *args, wow_env=None):
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "WOWGOLD_TESTING": "1",
               "WOWGOLD_SERVICE_NAME": "wowgold-installer-test", "WOWGOLD_WOW_DIR": wow_env or str(self.home / "none"),
               "WOWGOLD_PACKAGE_DATA": str(self.package_data)}
        r = subprocess.run([sys.executable, str(INSTALLER), *args], env=env, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_install_update_uninstall(self):
        prefix = self.home / ".local/share/wowgold-finder"
        out = self.run_installer("--yes", "--no-start", wow_env=str(self.wow))  # found automatically
        self.assertIn("in-game addon is installed", out)
        for f in ("run.py", "WoWGold.sh", "wowgold/server.py", "web/index.html", "installer/install.py"):
            self.assertTrue((prefix / f).exists(), f)
        addon_dir = self.wow / "Interface/AddOns/WoWGoldFinder"
        self.assertTrue((addon_dir / "WoWGoldFinder_Forever.toc").exists())
        self.assertEqual((prefix / "wow_dir.txt").read_text(), str(self.wow))
        self.assertTrue((self.home / ".local/share/applications/wowgold-finder.desktop").exists())
        cmd = (self.home / ".local/bin/wowgold-finder").read_text()
        self.assertIn(str(prefix / "WoWGold.sh"), cmd)
        # the package's starting node spots come along; nothing else from its data/ does
        self.assertTrue((prefix / "data" / "node_spots.json").exists())
        self.assertFalse((prefix / "data" / "config.json").exists())
        (prefix / "data" / "node_spots.json").write_text('{"items": [1]}')  # yours, refreshed since
        # the addon's price file and the user's data survive an update
        (addon_dir / "Data.lua").write_text("WoWGoldFinderData = {prices = {}}\n")
        (prefix / "data" / "config.json").write_text("{}")
        self.run_installer("--yes", "--no-start", "--wow-dir", str(self.wow.parent))  # the WoW folder works too
        self.assertIn("prices", (addon_dir / "Data.lua").read_text())
        self.assertTrue((prefix / "data" / "config.json").exists())
        self.assertIn("[1]", (prefix / "data" / "node_spots.json").read_text())  # an update never replaces yours
        self.assertTrue((prefix / "private" / "nodes.py").exists() or not (ROOT / "private" / "nodes.py").exists())
        out = self.run_installer("--uninstall", "--yes", "--prefix", str(prefix))
        self.assertIn("uninstalled", out)
        self.assertFalse((prefix / "wowgold").exists())
        self.assertTrue((prefix / "data" / "config.json").exists())  # kept unless --purge
        self.assertFalse(addon_dir.exists())
        self.assertFalse((self.home / ".local/bin/wowgold-finder").exists())

    def test_no_wow_found_skips_the_addon(self):
        out = self.run_installer("--yes", "--no-start")
        self.assertIn("wasn't found", out)
        self.assertFalse((self.home / ".local/share/wowgold-finder/wow_dir.txt").exists())

    def test_a_wrong_folder_is_refused(self):
        out = self.run_installer("--yes", "--no-start", "--wow-dir", str(self.home / "Documents"))
        self.assertIn("doesn't look like a WoW: Forever folder", out)


if __name__ == "__main__":
    unittest.main()

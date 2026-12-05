"""The installer (installer/install.py): app files, shortcuts, the addon in WoW: Forever, an
existing install's data kept on update, and the uninstaller. Runs in a throwaway home folder.
Also: nothing is asked when WoW is found, a new install switches background collection on (an
existing one never changes), and Battle.net's own install records (product.db,
Battle.net.config) are read safely from fixture files."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import builtins  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import random  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
INSTALLER = ROOT / "installer" / "install.py"

# a stand-in for systemctl: never the real one (it would reach your real background entry). It
# logs every call; "enabled" is a marker file in the throwaway home.
FAKE_SYSTEMCTL = """#!/bin/sh
echo "$*" >> "$HOME/systemctl.log"
case "$*" in
  *show-environment*) exit 0 ;;
  *is-enabled*) if [ -f "$HOME/bg-enabled" ]; then echo enabled; exit 0; fi; echo disabled; exit 1 ;;
  *"enable --now"*) echo on > "$HOME/bg-enabled"; exit 0 ;;
  *disable*) rm -f "$HOME/bg-enabled"; exit 0 ;;
esac
exit 0
"""
# dialogs (kdialog / zenity) that note they were opened: the installer must not need any
SPY_DIALOG = """#!/bin/sh
echo "$0 $*" >> "$HOME/prompts.log"
exit 1
"""


@unittest.skipIf(sys.platform == "win32", "Linux layout")
class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="wowgold-inst-"))
        self.wow = self.home / "Games" / "World of Warcraft" / "_forever_"
        (self.wow / "WTF").mkdir(parents=True)
        self.bin = self.home / "fakebin"
        self.bin.mkdir()
        for name, text in (("systemctl", FAKE_SYSTEMCTL), ("kdialog", SPY_DIALOG), ("zenity", SPY_DIALOG)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        self.prefix = self.home / ".local/share/wowgold-finder"

    def run_installer(self, *args, wow_env=None):
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.home), "WOWGOLD_TESTING": "1",
               "WOWGOLD_SERVICE_NAME": "wowgold-installer-test", "WOWGOLD_WOW_DIR": wow_env or str(self.home / "none"),
               "WOWGOLD_SYSTEMCTL": str(self.bin / "systemctl"), "XDG_CONFIG_HOME": str(self.home / ".config")}
        r = subprocess.run([sys.executable, str(INSTALLER), *args], env=env, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def systemctl_calls(self):
        log = self.home / "systemctl.log"
        return log.read_text().splitlines() if log.exists() else []

    def unit(self):
        return self.home / ".config/systemd/user/wowgold-installer-test.service"

    def test_install_update_uninstall(self):
        prefix = self.prefix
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
        self.assertEqual(sorted(p.name for p in (prefix / "data").iterdir()), [])  # a package brings no data
        self.assertFalse((prefix / "private").exists())
        # the addon's price file and the user's data survive an update; what older versions
        # shipped and this one doesn't (the private/ folder) is removed
        (addon_dir / "Data.lua").write_text("WoWGoldFinderData = {prices = {}}\n")
        (prefix / "data" / "config.json").write_text("{}")
        (prefix / "data" / "node_spots.json").write_text('{"items": [1]}')
        (prefix / "private").mkdir()
        (prefix / "private" / "nodes.py").write_text("")
        self.run_installer("--yes", "--no-start", "--wow-dir", str(self.wow.parent))  # the WoW folder works too
        self.assertIn("prices", (addon_dir / "Data.lua").read_text())
        self.assertTrue((prefix / "data" / "config.json").exists())
        self.assertIn("[1]", (prefix / "data" / "node_spots.json").read_text())  # data/ is never touched
        self.assertFalse((prefix / "private").exists())
        out = self.run_installer("--uninstall", "--yes", "--prefix", str(prefix))
        self.assertIn("uninstalled", out)
        self.assertFalse((prefix / "wowgold").exists())
        self.assertTrue((prefix / "data" / "config.json").exists())  # kept unless --purge
        self.assertFalse(addon_dir.exists())
        self.assertFalse((self.home / ".local/bin/wowgold-finder").exists())

    def test_found_wow_asks_nothing_and_a_new_install_collects_in_the_background(self):
        out = self.run_installer("--no-start", wow_env=str(self.wow))  # no --yes: it must not need one
        self.assertFalse((self.home / "prompts.log").exists(), "a dialog was opened")
        self.assertTrue((self.wow / "Interface/AddOns/WoWGoldFinder/WoWGoldFinder_Forever.toc").exists())
        self.assertIn("background", out)
        # switched on through the installed copy: its startup entry starts that copy
        self.assertIn("--user enable --now wowgold-installer-test.service", self.systemctl_calls())
        self.assertIn(f"WorkingDirectory={self.prefix}", self.unit().read_text())
        # you switch it off; an update never switches it back on
        (self.home / "bg-enabled").unlink()
        n = len(self.systemctl_calls())
        self.run_installer("--no-start", wow_env=str(self.wow))
        self.assertFalse(any("enable --now" in c for c in self.systemctl_calls()[n:]))
        self.assertFalse((self.home / "bg-enabled").exists())
        self.assertFalse((self.home / "prompts.log").exists())

    def test_existing_data_or_entry_is_never_changed(self):
        # an earlier install's data (uninstalled, data kept): not a new install
        (self.prefix / "data").mkdir(parents=True)
        (self.prefix / "data" / "wowgold.db").write_bytes(b"")
        out = self.run_installer("--yes", "--no-start")
        self.assertNotIn("background", out)
        self.assertFalse(any("enable --now" in c for c in self.systemctl_calls()))
        # a new folder, but a background entry already exists (another copy's): left as it is
        (self.home / "bg-enabled").write_text("on")
        self.run_installer("--yes", "--no-start", "--prefix", str(self.home / "second"))
        self.assertFalse(any("enable --now" in c for c in self.systemctl_calls()))
        self.assertFalse(self.unit().exists())
        # --no-background: a new install that leaves it off
        (self.home / "bg-enabled").unlink()
        self.run_installer("--yes", "--no-start", "--no-background", "--prefix", str(self.home / "third"))
        self.assertFalse(any("enable --now" in c for c in self.systemctl_calls()))

    def test_no_wow_found_skips_the_addon(self):
        out = self.run_installer("--yes", "--no-start")
        self.assertIn("wasn't found", out)
        self.assertFalse((self.home / ".local/share/wowgold-finder/wow_dir.txt").exists())

    def test_a_wrong_folder_is_refused(self):
        out = self.run_installer("--yes", "--no-start", "--wow-dir", str(self.home / "Documents"))
        self.assertIn("doesn't look like a WoW: Forever folder", out)


def _installer_module():
    spec = importlib.util.spec_from_file_location("wowgold_installer", INSTALLER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class NoQuestionsTest(unittest.TestCase):
    def test_choose_wow_asks_nothing_when_found(self):
        install = _installer_module()
        wow = Path(tempfile.mkdtemp(prefix="wowgold-found-")) / "_forever_"
        (wow / "Interface").mkdir(parents=True)

        class NoAsking:
            yes = False

            def __getattr__(self, name):
                raise AssertionError(f"the installer asked something ({name}) although WoW was found")

        def no_input(*_a, **_k):
            raise AssertionError("input() called although WoW was found")

        keep_env, keep_input = os.environ.get("WOWGOLD_WOW_DIR"), builtins.input
        os.environ["WOWGOLD_WOW_DIR"] = str(wow)
        builtins.input = no_input
        try:
            self.assertEqual(install.choose_wow(NoAsking(), None), wow)
        finally:
            builtins.input = keep_input
            if keep_env is None:
                os.environ.pop("WOWGOLD_WOW_DIR", None)
            else:
                os.environ["WOWGOLD_WOW_DIR"] = keep_env


# ---- Battle.net's install records ------------------------------------------------------------

def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _field(num, value):
    """One protobuf field: bytes/str/messages are length-delimited, ints are varints."""
    if isinstance(value, int):
        return _varint(num << 3) + _varint(value)
    if isinstance(value, str):
        value = value.encode()
    return _varint(num << 3 | 2) + _varint(len(value)) + value


def _product(uid, code, path, family):
    settings = _field(1, path) + _field(2, "us") + _field(3, "enUS")
    state = _field(1, _field(1, 1) + _field(2, 100))  # some nested state with numbers
    return _field(1, uid) + _field(2, code) + _field(3, settings) + _field(4, state) + _field(6, family)


def product_db(entries):
    """A product.db laid out the way the Battle.net agent writes it (Database: repeated
    ProductInstall = 1, each with uid, product code, settings {install path, region, language},
    state, family), plus other kinds of fields."""
    out = b"".join(_field(1, _product(*e)) for e in entries)
    return out + _field(5, _field(1, 1)) + _varint(7 << 3 | 5) + b"\x01\x02\x03\x04"


class BattleNetRecordsTest(unittest.TestCase):
    def setUp(self):
        from wowgold import battlenet
        self.bn = battlenet
        self.tmp = Path(tempfile.mkdtemp(prefix="wowgold-bnet-"))
        # a Wine prefix: C: is drive_c, D: a linked folder (dosdevices/d:)
        self.drive_c = self.tmp / "pfx" / "drive_c"
        self.drive_c.mkdir(parents=True)
        self.d_drive = self.tmp / "ddrive"
        (self.drive_c.parent / "dosdevices").mkdir()
        (self.drive_c.parent / "dosdevices" / "d:").symlink_to(self.d_drive, target_is_directory=True)
        (self.d_drive / "Games" / "World of Warcraft" / "_forever_" / "WTF").mkdir(parents=True)
        # (Battle.net's D:/Games/... as seen through the prefix)
        self.forever = self.drive_c.parent / "dosdevices" / "d:" / "Games" / "World of Warcraft" / "_forever_"
        retail = self.drive_c / "Program Files (x86)" / "World of Warcraft"
        (retail / "_retail_").mkdir(parents=True)
        (retail / "_forever_" / "Interface").mkdir(parents=True)
        self.retail_forever = retail / "_forever_"
        self.db = self.tmp / "product.db"
        self.db.write_bytes(product_db([
            ("battle.net", "bna", "C:/Program Files (x86)/Battle.net", "agent"),
            ("wow", "wow", "C:/Program Files (x86)/World of Warcraft/_retail_", "wow"),
            ("wow_forever", "wowf", "D:/Games/World of Warcraft", "wow"),
            ("diablo3", "d3", "C:/Program Files (x86)/Diablo III", "diablo3"),
        ]))

    @unittest.skipIf(sys.platform == "win32", "Wine prefix layout")
    def test_product_db_finds_forever_first(self):
        paths = self.bn.product_paths(self.db.read_bytes())
        self.assertEqual(paths[0], ("D:/Games/World of Warcraft", 2))  # Forever's own entry
        self.assertIn(("C:/Program Files (x86)/World of Warcraft/_retail_", 1), paths)  # another WoW flavour
        self.assertEqual(self.bn.install_dirs(product_db=self.db, config_files=[], drive_c=self.drive_c),
                         [self.forever, self.retail_forever])

    @unittest.skipIf(sys.platform == "win32", "Wine prefix layout")
    def test_battlenet_config(self):
        cfg = self.tmp / "Battle.net.config"
        cfg.write_text("\ufeff" + json.dumps({  # (Battle.net writes a byte order mark)
            "Client": {"Install": {"DefaultInstallPath": "C:/Program Files (x86)/"}, "Language": "enUS"},
            "Games": {"wow_forever": {"InstallPath": "D:\\Games\\World of Warcraft"}, "wow": {"Resumable": "true"}}}),
            encoding="utf-8")
        self.assertEqual(self.bn.config_paths(cfg.read_text(encoding="utf-8-sig"))[0],
                         ("D:\\Games\\World of Warcraft", 2))
        self.assertEqual(self.bn.install_dirs(product_db=self.tmp / "absent.db", config_files=[cfg],
                                              drive_c=self.drive_c),
                         [self.forever, self.retail_forever])

    @unittest.skipIf(sys.platform == "win32", "Wine prefix layout")
    def test_records_where_battlenet_keeps_them_in_a_prefix(self):
        agent = self.drive_c / "ProgramData" / "Battle.net" / "Agent"
        agent.mkdir(parents=True)
        (agent / "product.db").write_bytes(self.db.read_bytes())
        self.assertEqual(self.bn.install_dirs(drive_c=self.drive_c)[0], self.forever)
        # ...and the app's search finds the D: folder only Battle.net knows about
        from wowgold import addon
        home = self.tmp / "home"
        (home / "Games").mkdir(parents=True)
        (home / "Games" / "battlenet").symlink_to(self.drive_c.parent, target_is_directory=True)
        found = addon._usable(addon._search(home))
        self.assertEqual(found[0].resolve(), self.forever.resolve())
        self.assertIn(self.retail_forever.resolve(), [f.resolve() for f in found])

    def test_bad_files_find_nothing_and_never_fail(self):
        good = self.db.read_bytes()
        rng = random.Random(7)
        bad = [b"", b"\xff" * 64, bytes(rng.randrange(256) for _ in range(4096)), good[:len(good) // 2],
               good[:-3], _varint(1 << 3 | 2) + _varint(10 ** 12), b"\n" * 5000,
               b"".join(_field(1, b"") for _ in range(100))]
        nested = b"C:/deep/path"
        for _ in range(500):  # nested far deeper than any real record
            nested = _field(1, nested)
        bad.append(nested)
        for data in bad:
            self.assertIsInstance(self.bn.product_paths(data), list)
            f = self.tmp / "bad.db"
            f.write_bytes(data)
            self.assertIsInstance(self.bn.install_dirs(product_db=f, config_files=[f], drive_c=self.drive_c), list)
        # a cut-off file keeps the entries before the cut
        cut = good[:good.index(b"wow_forever") + 40]
        self.assertTrue(self.bn.product_paths(cut))
        for text in ("", "{", "[1, 2]", "null", '"C:/x"', json.dumps({"a": {"InstallPath": 5}})):
            self.assertEqual(self.bn.config_paths(text), [])
        # absent files, a folder where a file should be, a prefix with nothing in it
        self.assertEqual(self.bn.install_dirs(product_db=self.tmp / "nope.db", config_files=[self.tmp / "nope"],
                                              drive_c=self.drive_c), [])
        self.assertEqual(self.bn.install_dirs(product_db=self.tmp, config_files=[self.tmp], drive_c=self.drive_c), [])
        self.assertEqual(self.bn.install_dirs(drive_c=self.tmp / "no-prefix"), [])

    @unittest.skipIf(sys.platform == "win32", "Windows paths are used as they are")
    def test_paths_map_into_the_prefix(self):
        self.assertEqual(self.bn.host_path("C:\\Program Files\\WoW", self.drive_c),
                         self.drive_c / "Program Files" / "WoW")
        self.assertEqual(self.bn.host_path("d:/Games", self.drive_c),
                         self.drive_c.parent / "dosdevices" / "d:" / "Games")
        self.assertIsNone(self.bn.host_path("C:/Games", None))  # no prefix: a Windows path means nothing here
        self.assertEqual(self.bn.host_path("/opt/wow", None), Path("/opt/wow"))
        self.assertIsNone(self.bn.host_path("relative/path", self.drive_c))


if __name__ == "__main__":
    unittest.main()

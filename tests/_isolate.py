"""Imported first by every test module: tests must never read or write the real data/ folder
(your API key, profile and price history). Points the app at a throwaway folder and sets
WOWGOLD_TESTING, which makes the app refuse to touch the real folder at all."""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if not os.environ.get("WOWGOLD_TESTING"):
    TMP = tempfile.mkdtemp(prefix="wowgold-tests-")
    # every temp folder a test (or an app it starts) makes goes inside TMP, and TMP is removed
    # when the run ends: test databases used to pile up in /tmp (17 GB of RAM disk)
    tempfile.tempdir = TMP
    os.environ["TMPDIR"] = TMP
    atexit.register(shutil.rmtree, TMP, True)
    os.environ["WOWGOLD_TESTING"] = "1"
    os.environ["WOWGOLD_DATA_DIR"] = TMP
    os.environ["WOWGOLD_CONFIG"] = os.path.join(TMP, "config.json")
    os.environ["WOWGOLD_REFRESH_MINUTES"] = "0"
    for k in ("BLIZZARD_CLIENT_ID", "BLIZZARD_CLIENT_SECRET"):
        os.environ.pop(k, None)
    os.environ["WOWGOLD_FOREVERDB_URL"] = ""  # never download community data in tests
    os.environ["WOWGOLD_TERRAIN_BUNDLE"] = ""  # tests bring their own terrain
    os.environ["WOWGOLD_CLASSIC_CREATURES"] = ""  # nor classic creature tables (forever-db's fixture rows stand in)
    os.environ["WOWGOLD_FEED_API"] = ""  # never ask the real GitHub for shared prices
    os.environ["WOWGOLD_FEED_BUNDLE"] = ""  # nor read a bundled starter base
    os.environ["WOWGOLD_WOW_DIR"] = os.path.join(TMP, "no-wow-here")  # never touch your real WoW folder
    # never touch your real "collect in the background" entry (systemd unit, autostart file,
    # Windows Run key): a test service name, a systemctl that doesn't exist, a scratch config
    # folder. Apps the tests start inherit all of this.
    os.environ["WOWGOLD_SERVICE_NAME"] = "wowgold-finder-test"
    os.environ["WOWGOLD_SYSTEMCTL"] = os.path.join(TMP, "no-systemctl")
    os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, "xdg-config")

if "wowgold.config" in sys.modules:  # imported before us: re-point it
    cfg = sys.modules["wowgold.config"]
    cfg.DATA_DIR = Path(os.environ["WOWGOLD_DATA_DIR"])
    cfg.DB_PATH = cfg.DATA_DIR / "wowgold.db"
    cfg.CONFIG_PATH = Path(os.environ["WOWGOLD_CONFIG"])
if "wowgold.foreverdb" in sys.modules:
    sys.modules["wowgold.foreverdb"].URL = os.environ.get("WOWGOLD_FOREVERDB_URL", "")
if "wowgold.feed" in sys.modules:
    sys.modules["wowgold.feed"].API = os.environ.get("WOWGOLD_FEED_API", "")
if "wowgold.config" in sys.modules:
    sys.modules["wowgold.config"].CLASSIC_CREATURES_PATH = os.environ.get("WOWGOLD_CLASSIC_CREATURES", "")
if "wowgold.terrain" in sys.modules:
    sys.modules["wowgold.terrain"].BUNDLE_PATH = os.environ.get("WOWGOLD_TERRAIN_BUNDLE", "")

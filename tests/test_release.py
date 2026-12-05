"""tools/release.py: the version is set in all six places at once, and publishing can never use
the feed's tag."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release", ROOT / "tools" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class Release(unittest.TestCase):
    def copy(self):
        tmp = Path(tempfile.mkdtemp())
        for rel, _, _ in release.PLACES:
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, tmp / rel)
        return tmp

    def test_every_place_agrees_now(self):
        self.assertEqual(len(set(release.versions().values())), 1, release.versions())

    def test_bump_sets_all_six_places(self):
        root = self.copy()
        old = release.current(root)
        major, minor, _ = map(int, old.split("."))
        new = f"{major}.{minor + 1}.0"
        self.assertEqual(release.bump(new, root), old)
        self.assertEqual(set(release.versions(root).values()), {new})
        self.assertEqual(len(release.versions(root)), 6)

    def test_bump_refuses_bad_or_older_versions(self):
        root = self.copy()
        with self.assertRaises(ValueError):
            release.bump("1.12", root)
        with self.assertRaises(ValueError):
            release.bump("0.1.0", root)
        with self.assertRaises(ValueError):
            release.bump(release.current(root), root)

    def test_publish_uploads_every_package_and_never_the_feed_tag(self):
        cmds = release.publish_cmds("1.12.0", Path("notes.md"), Path("dist"))
        gh = cmds[-1]
        self.assertEqual(gh[:4], ["gh", "release", "create", "v1.12.0"])
        self.assertIn("--latest", gh)
        self.assertNotIn("--prerelease", gh)
        for kind in ("windows-installer.zip", "linux-installer.run", "linux-x64.tar.gz", "source.zip",
                     "update.zip"):
            self.assertIn(str(Path("dist") / f"WoWGold-Finder-1.12.0-{kind}"), gh)
        self.assertIn(str(Path("dist") / "SHA256SUMS.txt"), gh)
        with self.assertRaises(ValueError):
            release.publish_cmds("feed", Path("notes.md"), Path("dist"))


if __name__ == "__main__":
    unittest.main()

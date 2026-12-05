"""The in-app updater: finds a newer release on (a fake) GitHub, refuses damaged or unsafe
packages and versions that don't start, swaps the new files in without touching your data,
installs the new addon, and tells the app and the addon about it."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_portable  # noqa: E402

from wowgold import addon, remote, updater  # noqa: E402
from wowgold.db import DB  # noqa: E402
from wowgold.version import VERSION  # noqa: E402

NEW = "9.9.9"
TOP = updater.TOP


def shipped():
    """(source, relative path) of every file an update package carries."""
    return [(src, rel) for src, rel in build_portable.app_files() if not rel.startswith("snapshot/")]


def package(version=NEW, extra=None, broken=False, evil=False):
    """An update zip like tools/build_portable.py makes, of this very code at another version."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for src, rel in shipped():
            data = src.read_bytes()
            if rel == "wowgold/version.py":
                data = f'VERSION = "{version}"\n'.encode()
            if broken and rel == "wowgold/server.py":
                data += b"\nthis is not python (\n"
            z.writestr(f"{TOP}/{rel}", data)
        for rel, data in (extra or {}).items():
            z.writestr(f"{TOP}/{rel}", data)
        if evil:
            z.writestr(f"{TOP}/../evil.txt", b"outside")
    return buf.getvalue()


class FakeGitHub:
    """api.github.com's latest-release endpoint plus the release's downloads."""

    def __init__(self):
        self.release = None   # {"tag": ..., "files": {name: bytes}, "notes": ...}
        self.status = 200
        self.requests = []
        gh = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                gh.requests.append(self.path)
                base = f"http://127.0.0.1:{self.server.server_address[1]}"
                if self.path == f"/repos/{updater.REPO}/releases/latest":
                    if gh.status != 200 or not gh.release:
                        return self._send(gh.status if gh.status != 200 else 404, b'{"message": "Not Found"}')
                    body = json.dumps({"tag_name": gh.release["tag"], "body": gh.release.get("notes", ""),
                                       "html_url": f"{base}/release", "published_at": "2026-12-06T00:00:00Z",
                                       "assets": [{"name": n, "browser_download_url": f"{base}/dl/{n}"}
                                                  for n in gh.release["files"]]}).encode()
                    return self._send(200, body)
                name = self.path.rsplit("/", 1)[-1]
                if self.path.startswith("/dl/") and gh.release and name in gh.release["files"]:
                    return self._send(200, gh.release["files"][name])
                return self._send(404, b"")

            def _send(self, code, body):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = f"http://127.0.0.1:{self.server.server_address[1]}"

    def publish(self, version=NEW, zip_bytes=None, sums=None, notes="New: an update button."):
        name = updater.ASSET.format(version=version)
        z = zip_bytes if zip_bytes is not None else package(version)
        self.release = {"tag": f"v{version}", "notes": notes,
                        "files": {name: z, updater.SUMS: (sums or f"{hashlib.sha256(z).hexdigest()}  {name}\n").encode()}}

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Install:
    """An installed copy of the app in a temp folder: the shipped files, your data, the bundled
    Python, a leftover private/ folder from an older version, and WoW with the addon in it."""

    def __init__(self):
        self.base = Path(tempfile.mkdtemp(prefix="wowgold-upd-"))
        self.root = self.base / "WoWGold-Finder"
        for src, rel in shipped():
            dest = self.root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        self.data = self.root / "data"
        self.data.mkdir()
        (self.data / "config.json").write_text('{"client_secret": "yours"}')
        (self.data / "wowgold.db").write_bytes(b"your price history")
        (self.root / "wow_dir.txt").write_text("/your/wow")
        (self.root / "python").mkdir()
        (self.root / "python" / "python3").write_text("the bundled python")
        (self.root / "private").mkdir()
        (self.root / "private" / "nodes.py").write_text("old")
        self.wow = self.base / "wow" / "_forever_"
        addon.install_files(self.wow, self.root / "addon" / "WoWGoldFinder")
        (addon.addon_dir(self.wow) / "Data.lua").write_text("WoWGoldFinderData = {prices = {1}}\n")
        self.db = DB(self.base / "state.db")

    def version(self):
        return (self.root / "wowgold" / "version.py").read_text()

    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()}


class UpdaterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gh = FakeGitHub()

    @classmethod
    def tearDownClass(cls):
        cls.gh.close()

    def setUp(self):
        self.gh.status = 200
        self.gh.requests.clear()
        self.gh.publish()
        self.patch = mock.patch.object(updater, "API", self.gh.api)
        self.patch.start()
        self.inst = Install()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.inst.base, ignore_errors=True)

    def install(self, **kw):
        return updater.install(self.inst.db, root=self.inst.root, data_dir=self.inst.data, **kw)

    # ---- checking -----------------------------------------------------------------------
    def test_check_finds_a_newer_release_once_a_day(self):
        st = updater.check(self.inst.db, force=True)
        self.assertEqual(st["latest"], NEW)
        self.assertIsNone(st["error"])
        s = updater.status(self.inst.db, root=self.inst.root)
        self.assertTrue(s["available"])
        self.assertEqual((s["current"], s["notes"]), (VERSION, "New: an update button."))
        n = len(self.gh.requests)
        updater.check(self.inst.db)  # checked a moment ago: no new request
        self.assertEqual(len(self.gh.requests), n)
        self.gh.publish(version=VERSION)  # the same version: nothing to do
        updater.check(self.inst.db, force=True)
        self.assertFalse(updater.status(self.inst.db)["available"])

    def test_check_without_a_release_says_so(self):
        self.gh.release = None
        st = updater.check(self.inst.db, force=True)
        self.assertIn("No release", st["error"])
        self.assertFalse(updater.status(self.inst.db)["available"])

    def test_versions(self):
        self.assertTrue(updater.newer("1.10.1", "1.10.0"))
        self.assertTrue(updater.newer("v1.11.0", "1.10.9"))
        self.assertFalse(updater.newer("1.9.9", "1.10.0"))  # numbers, not text
        self.assertFalse(updater.newer("garbage", "1.0.0"))

    def test_plain_http_only_to_this_pc(self):
        with self.assertRaises(updater.UpdateError):
            updater._open("http://example.com/x")

    # ---- installing ---------------------------------------------------------------------
    def test_install_swaps_the_app_keeps_your_data_and_installs_the_addon(self):
        self.gh.publish(zip_bytes=package(extra={"addon/WoWGoldFinder/NewThing.lua": "-- new\n"}))
        before = self.inst.snapshot()
        res = self.install(wow_root=self.inst.wow)
        self.assertEqual((res["from"], res["to"]), (VERSION, NEW))
        self.assertIn(f'"{NEW}"', self.inst.version())
        # never touched: your data, the WoW folder pointer, the bundled Python
        for rel in ("data/config.json", "data/wowgold.db", "wow_dir.txt", "python/python3"):
            self.assertEqual((self.inst.root / rel).read_bytes(), before[rel], rel)
        self.assertFalse((self.inst.root / "private").exists())  # older versions' leftovers go
        self.assertTrue((self.inst.root / "run.py").stat().st_mode & 0o100)
        # the old version is kept for a manual roll-back; the download is cleaned up
        self.assertIn(VERSION, (self.inst.data / "updates" / "previous" / "wowgold" / "version.py").read_text())
        self.assertFalse((self.inst.data / "updates" / NEW).exists())
        # the new addon is in WoW (a new file: WoW must restart), its prices kept
        dest = addon.addon_dir(self.inst.wow)
        self.assertTrue((dest / "NewThing.lua").exists())
        self.assertIn("{1}", (dest / "Data.lua").read_text())
        self.assertEqual((res["addon"], res["addon_new_files"]), ("restart", ["NewThing.lua"]))
        self.assertEqual(self.inst.db.kv_get("update_result")["to"], NEW)

    def test_an_addon_without_new_files_needs_only_a_reload(self):
        self.assertEqual(self.install(wow_root=self.inst.wow)["addon"], "reload")

    def assertUnchanged(self, before):
        self.assertEqual(self.inst.snapshot(), before)

    def test_a_damaged_download_changes_nothing(self):
        name = updater.ASSET.format(version=NEW)
        self.gh.publish(sums=f"{'0' * 64}  {name}\n")
        before = self.inst.snapshot()
        with self.assertRaisesRegex(updater.UpdateError, "damaged"):
            self.install(wow_root=self.inst.wow)
        self.assertUnchanged(before)

    def test_a_version_that_does_not_start_changes_nothing(self):
        self.gh.publish(zip_bytes=package(broken=True))
        before = self.inst.snapshot()
        with self.assertRaisesRegex(updater.UpdateError, "didn't start"):
            self.install(wow_root=self.inst.wow)
        self.assertUnchanged(before)

    def test_a_package_with_the_wrong_version_inside_changes_nothing(self):
        self.gh.publish(zip_bytes=package(version="9.9.8"))  # released as 9.9.9
        before = self.inst.snapshot()
        with self.assertRaisesRegex(updater.UpdateError, "9.9.8"):
            self.install()
        self.assertUnchanged(before)

    def test_a_package_reaching_outside_its_folder_is_refused(self):
        self.gh.publish(zip_bytes=package(evil=True))
        before = self.inst.snapshot()
        with self.assertRaisesRegex(updater.UpdateError, "unexpected file"):
            self.install()
        self.assertUnchanged(before)
        self.assertFalse((self.inst.data / "updates" / "evil.txt").exists())

    def test_nothing_newer_nothing_done(self):
        self.gh.publish(version=VERSION)
        with self.assertRaisesRegex(updater.UpdateError, "newest"):
            self.install()

    def test_swap_puts_the_old_files_back_if_it_fails_half_way(self):
        new_root = self.inst.base / "new"
        (new_root / "wowgold").mkdir(parents=True)
        (new_root / "wowgold" / "version.py").write_text('VERSION = "9.9.9"\n')
        (new_root / "web").mkdir()
        before = self.inst.snapshot()
        real_move = shutil.move
        calls = {"in": 0}

        def flaky(src, dst):
            if str(src).startswith(str(new_root)):
                calls["in"] += 1
                if calls["in"] == 2:
                    raise OSError("disk full")
            return real_move(src, dst)
        with mock.patch.object(updater.shutil, "move", flaky):
            with self.assertRaises(OSError):
                updater.swap(self.inst.root, new_root, self.inst.data / "updates" / "previous")
        self.assertUnchanged(before)


class UpdateWiring(unittest.TestCase):
    def test_phones_cannot_update(self):
        self.assertIn(("POST", "/api/update"), remote.PC_ONLY)

    def test_tests_never_call_github_by_themselves(self):
        self.assertFalse(updater.auto_check_allowed())

    def test_the_addon_hears_about_updates(self):
        db = DB(Path(tempfile.mkdtemp(prefix="wowgold-upd-")) / "s.db")
        self.assertEqual(addon.update_export(db)["have"], VERSION)
        self.assertNotIn("latest", addon.update_export(db))
        db.kv_set("update_check", {"checked_at": 1, "latest": NEW, "notes": "x" * 1000})
        out = addon.update_export(db)
        self.assertEqual(out["latest"], NEW)
        self.assertEqual(len(out["notes"]), 400)
        self.assertTrue(out["can"])  # a git copy updates with git
        db.kv_set("update_result", {"from": VERSION, "to": NEW, "ts": 1000, "addon": "restart"})
        self.assertEqual(addon.update_export(db, now=1000 + 3600)["done"]["addon"], "restart")
        self.assertNotIn("done", addon.update_export(db, now=1000 + 30 * 86400))

    def test_the_app_restarts_after_installing(self):
        from wowgold import app as appmod
        a = appmod.App.__new__(appmod.App)
        a.db = DB(Path(tempfile.mkdtemp(prefix="wowgold-upd-")) / "s.db")
        a.job = appmod.Job()
        restarted = threading.Event()
        a.restart_hook = restarted.set
        with mock.patch.object(updater, "install", return_value={"to": NEW}) as inst, \
                mock.patch.object(addon, "status", return_value={"installed": True, "path": "/wow"}):
            a.install_update()
        self.assertEqual(inst.call_args.kwargs["wow_root"], "/wow")
        self.assertTrue(restarted.wait(5))

    def test_the_update_package_carries_the_app_and_addon_only(self):
        out = Path(tempfile.mkdtemp(prefix="wowgold-upd-"))
        z = build_portable.build_update(out)
        names = zipfile.ZipFile(z).namelist()
        for need in updater.NEEDED:
            self.assertTrue(any(n.startswith(f"{TOP}/{need}") for n in names), need)
        self.assertFalse([n for n in names if "/snapshot/" in n or "/private/" in n or "/data/" in n or "/python/" in n])
        build_portable.write_sums(out)
        self.assertIn(z.name, (out / "SHA256SUMS.txt").read_text())


def git(cwd, *args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "init.defaultBranch=main",
                        *args], cwd=str(cwd), capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(f"git {args}: {r.stderr}")
    return r.stdout.strip()


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class GitCopy(unittest.TestCase):
    """A copy running from git updates with git: only to what the remote really has, only as a
    fast-forward, never over uncommitted work, and only after the remote's code has started."""

    @classmethod
    def setUpClass(cls):
        cls.gh = FakeGitHub()

    @classmethod
    def tearDownClass(cls):
        cls.gh.close()

    def setUp(self):
        self.patch = mock.patch.object(updater, "API", self.gh.api)
        self.patch.start()
        self.base = Path(tempfile.mkdtemp(prefix="wowgold-git-"))
        self.remote = self.base / "remote.git"
        git(self.base, "init", "--bare", "-q", str(self.remote))
        self.seed = self.base / "seed"
        for src, rel in shipped():
            dest = self.seed / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        (self.seed / ".gitignore").write_text("data/\n")
        git(self.seed, "init", "-q")
        git(self.seed, "add", "-A")
        git(self.seed, "commit", "-qm", "this version")
        git(self.seed, "remote", "add", "origin", str(self.remote))
        git(self.seed, "push", "-q", "-u", "origin", "main")
        self.root = self.base / "WoWGold-Finder"
        git(self.base, "clone", "-q", str(self.remote), str(self.root))
        self.data = self.base / "data"
        self.wow = self.base / "wow" / "_forever_"
        addon.install_files(self.wow, self.root / "addon" / "WoWGoldFinder")
        self.db = DB(self.base / "s.db")
        self.gh.publish()  # 9.9.9 is out

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.base, ignore_errors=True)

    def push_new(self, version=NEW, broken=False):
        (self.seed / "wowgold" / "version.py").write_text(f'VERSION = "{version}"\n')
        (self.seed / "addon" / "WoWGoldFinder" / "NewThing.lua").write_text("-- new\n")
        if broken:
            with open(self.seed / "wowgold" / "server.py", "a") as f:
                f.write("\nthis is not python (\n")
        git(self.seed, "add", "-A")
        git(self.seed, "commit", "-qm", f"version {version}")
        git(self.seed, "push", "-q")

    def install(self):
        return updater.install(self.db, root=self.root, data_dir=self.data, wow_root=self.wow)

    def head(self):
        return git(self.root, "rev-parse", "HEAD")

    def test_fast_forwards_to_the_remote_and_installs_the_addon(self):
        self.push_new()
        res = self.install()
        self.assertEqual(self.head(), git(self.remote, "rev-parse", "main"))
        self.assertIn(NEW, (self.root / "wowgold" / "version.py").read_text())
        self.assertEqual((res["to"], res["via"], res["addon"], res["addon_new_files"]), (NEW, "git", "restart", ["NewThing.lua"]))
        self.assertTrue((addon.addon_dir(self.wow) / "NewThing.lua").exists())
        self.assertFalse((self.data / "updates" / NEW).exists())  # cleaned up

    def assertNothingChanged(self, head, pattern):
        with self.assertRaisesRegex(updater.UpdateError, pattern):
            self.install()
        self.assertEqual(self.head(), head)
        self.assertFalse((addon.addon_dir(self.wow) / "NewThing.lua").exists())

    def test_never_over_uncommitted_work(self):
        self.push_new()
        (self.root / "README.md").write_text("my own notes")
        self.assertNothingChanged(self.head(), "committed")
        self.assertEqual((self.root / "README.md").read_text(), "my own notes")

    def test_never_a_merge(self):
        self.push_new()
        (self.root / "mine.txt").write_text("x")
        git(self.root, "add", "mine.txt")
        git(self.root, "commit", "-qm", "my own commit")
        self.assertNothingChanged(self.head(), "merge by hand")

    def test_only_what_the_remote_really_has(self):
        self.assertNothingChanged(self.head(), "your git remote has")  # released, but not pushed yet

    def test_a_remote_version_that_does_not_start_changes_nothing(self):
        self.push_new(broken=True)
        self.assertNothingChanged(self.head(), "didn't start")


class AddonFollowsTheApp(unittest.TestCase):
    """However the app was updated (the updater, the installer, git pull, a new folder), its next
    start puts the matching addon into WoW and rewrites the addon's data."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="wowgold-follow-"))
        self.wow = self.base / "_forever_"
        addon.install_files(self.wow)
        self.dest = addon.addon_dir(self.wow)
        (self.dest / "Data.lua").write_text("WoWGoldFinderData = {prices = {1}}\n")
        self.db = DB(self.base / "s.db")
        self.patch = mock.patch.object(addon, "wow_dir", return_value=self.wow)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.base, ignore_errors=True)

    def set_installed(self, version):
        for toc in self.dest.glob("*.toc"):
            toc.write_text(re.sub(r"## Version: \S+", f"## Version: {version}", toc.read_text()))

    def test_an_older_addon_is_replaced_by_the_apps(self):
        self.set_installed("1.0.0")
        (self.dest / "Settings.lua").unlink()  # a file the old addon didn't have
        res = addon.follow_app(self.db, now=1000)
        self.assertEqual(addon.installed_version(self.wow), VERSION)
        self.assertTrue((self.dest / "Settings.lua").exists())
        self.assertIn("{1}", (self.dest / "Data.lua").read_text())  # its prices kept
        self.assertEqual({k: res[k] for k in ("from", "to", "ts", "addon", "addon_new_files")},
                         {"from": "1.0.0", "to": VERSION, "ts": 1000, "addon": "restart", "addon_new_files": ["Settings.lua"]})
        self.assertEqual(self.db.kv_get("update_result")["to"], VERSION)  # the app and the addon say so
        self.assertEqual(addon.update_export(self.db, now=1000)["done"]["addon"], "restart")
        self.assertIsNone(addon.follow_app(self.db))  # once

    def test_finishes_what_the_updater_could_not(self):
        self.set_installed("1.0.0")
        self.db.kv_set("update_result", {"from": "1.0.0", "to": VERSION, "ts": 5, "addon": "failed: locked", "notes": "n"})
        res = addon.follow_app(self.db, now=1000)
        self.assertEqual((res["from"], res["ts"], res["addon"], res["notes"]), ("1.0.0", 5, "reload", "n"))

    def test_never_older_never_mismatched_never_uninvited(self):
        self.set_installed("99.0.0")  # a newer addon (from a newer copy of the app)
        self.assertIsNone(addon.follow_app(self.db))
        self.assertEqual(addon.installed_version(self.wow), "99.0.0")
        self.set_installed("1.0.0")
        with mock.patch.object(addon, "bundled_version", return_value="99.9.9"):  # new files, app not restarted
            self.assertIsNone(addon.follow_app(self.db))
        self.assertEqual(addon.installed_version(self.wow), "1.0.0")
        shutil.rmtree(self.dest)  # not installed: the app doesn't install it by itself
        self.assertIsNone(addon.follow_app(self.db))
        self.assertFalse(self.dest.exists())

    def test_the_app_rewrites_the_addons_data_after_a_version_change(self):
        from wowgold import app as appmod
        a = appmod.App.__new__(appmod.App)
        a.db = self.db
        a.sync_addon = mock.Mock()
        self.assertIsNone(a.follow_version())  # a new install: the addon gets its data right away
        a.sync_addon.assert_called_once_with()
        a.sync_addon.reset_mock()
        self.db.kv_set("addon", {"data_written_at": 1, "data_app_version": "1.0.0"})
        a.follow_version()  # written by the old version
        a.sync_addon.assert_called_once_with()
        self.db.kv_set("addon", {"data_written_at": 1, "data_app_version": VERSION})
        a.sync_addon.reset_mock()
        a.follow_version()
        a.sync_addon.assert_not_called()
        self.set_installed("1.0.0")
        self.assertEqual(a.follow_version()["to"], VERSION)  # addon replaced, so its data too
        a.sync_addon.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()

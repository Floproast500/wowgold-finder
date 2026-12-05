"""Network faults: truncated downloads are retried, and one failing auction house doesn't
stop the others (audit finding E8)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_blizzard  # noqa: E402
from wowgold import blizzard, config  # noqa: E402


class TestTempFolders(unittest.TestCase):
    def test_a_test_run_leaves_no_temp_folders_behind(self):
        """Every test run used to leave its databases in /tmp: 10,559 folders and 17 GB of RAM
        disk by 5 Dec. A run's temp folders now sit inside one folder that goes when it ends."""
        import subprocess
        env = {k: v for k, v in os.environ.items() if k != "WOWGOLD_TESTING"}
        outer = tempfile.mkdtemp(prefix="outer-")
        env["TMPDIR"] = outer
        code = ("import sys, tempfile; sys.path.insert(0, %r); import _isolate; "
                "d = tempfile.mkdtemp(); open(d + '/t.db', 'w').write('x'); print(d)"
                % str(Path(__file__).resolve().parent))
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        made = Path(out.stdout.strip())
        self.assertIn("wowgold-tests-", str(made))  # nested in the run's own folder
        self.assertFalse(made.exists())
        self.assertEqual(os.listdir(outer), [])  # and that folder is gone too


class SharedCache(unittest.TestCase):
    def test_a_small_keep_never_throws_out_other_results(self):
        """App.cached is shared: run_quests keeps 4, the map and bestiary 16. A call asking for 4
        once emptied the cache down to 4, so the map was rebuilt on the next request."""
        import collections
        import threading
        from wowgold.app import App
        c = types.SimpleNamespace(_cache=collections.OrderedDict(), _cache_lock=threading.Lock(),
                                  _inflight={}, _cache_keep=0)
        built = []
        def make(k):
            return lambda: built.append(k) or k
        for i in range(10):
            App.cached(c, ("big", i), make(i), keep=16)
        App.cached(c, "small", make("small"), keep=4)
        for i in range(10):
            self.assertEqual(App.cached(c, ("big", i), make(i), keep=16), i)
        self.assertEqual(built, list(range(10)) + ["small"])  # nothing built twice
        for i in range(10, 30):
            App.cached(c, ("big", i), make(i), keep=16)
        self.assertEqual(len(c._cache), 16)  # still bounded


class NetworkFaults(unittest.TestCase):
    def setUp(self):
        start = int(time.time()) // 3600 * 3600 - 5 * 3600
        self.fake, self.sim = fake_blizzard.start(start, 5)
        fake_blizzard.FakeHandler.TOKEN_TTL = 86399
        fake_blizzard.FakeHandler.VALID_CLIENTS = None
        base = f"http://127.0.0.1:{self.fake.server_address[1]}"
        tmp = Path(tempfile.mkdtemp(prefix="wowgold-faults-"))
        self.patches = [mock.patch.object(config, k, v) for k, v in {
            "DB_PATH": tmp / "db.sqlite", "CONFIG_PATH": tmp / "config.json", "API_BASE": base,
            "OAUTH_URL": base + "/token", "WAGO_BASE": base}.items()]
        # instant retries inside the API client only (patching time.sleep globally would make
        # the test's own wait loop spin and starve the app's threads)
        fast_time = types.SimpleNamespace(sleep=lambda s: None, time=time.time, monotonic=time.monotonic,
                                          strftime=time.strftime)
        self.patches.append(mock.patch.object(blizzard, "time", fast_time))
        for p in self.patches:
            p.start()
        config.save_credentials("id", "secret")
        from wowgold.app import App
        self.app = App()

    def tearDown(self):
        fake_blizzard.FakeHandler.faults = {}
        for p in self.patches:
            p.stop()
        self.fake.shutdown()
        self.fake.server_close()

    def refresh(self):
        self.sim.step()
        self.app.start("refresh", self.app.refresh)
        while self.app.job.snapshot()["running"]:
            time.sleep(0.02)
        return self.app.job.snapshot()

    def test_token_rotated_before_it_expires(self):
        """Blizzard hands back the same token while it's valid; the client must revoke it ~30 min
        before the real expiry (read from check_token) to get a genuinely new one."""
        H = fake_blizzard.FakeHandler
        c = blizzard.BlizzardClient("id", "secret", "us")
        t1 = c.token()
        self.assertGreater(c._token_exp - time.time(), 80000)        # real expiry learned
        self.assertEqual(c.token(), t1)                               # reused while fresh
        c._token_exp = time.time() + c._margin / 2                    # inside the rotation window
        revoked = H.revoked
        t2 = c.token()
        self.assertNotEqual(t1, t2)
        self.assertEqual(H.revoked, revoked + 1)
        self.assertNotIn(t1, H.tokens)                                # the old one is dead
        # and a request with the new token works
        self.assertTrue(c.get_json("/data/wow/ruleset/index", "dynamic")["rulesets"])

    def test_truncated_download_is_retried(self):
        fake_blizzard.FakeHandler.faults = {"/auctions/111/commodities": ["truncate", 2]}
        job = self.refresh()
        self.assertIsNone(job["error"], job)
        n = self.app.db.scalar("SELECT COUNT(*) FROM snapshots WHERE house_id=111 AND feed='commodities'")
        self.assertEqual(n, 1)

    def test_one_failing_house_does_not_block_the_others(self):
        fake_blizzard.FakeHandler.faults = {"/auctions/117": ["500", 999]}
        job = self.refresh()
        self.assertIsNone(job["error"], job)  # the refresh itself finished
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM snapshots WHERE house_id=111"), 2)
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM snapshots WHERE house_id=117"), 0)
        # the page's not-live banner names the house that fails (no raw "home"/"blackwater" labels)
        errors = self.app.status("local")["download_errors"]
        self.assertTrue(any(e["house"] == "Blackwater AH" and e["error"] for e in errors), errors)
        self.assertGreater(self.app.db.scalar("SELECT COUNT(*) FROM items"), 0)  # item names still synced


if __name__ == "__main__":
    unittest.main()

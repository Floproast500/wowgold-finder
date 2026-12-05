"""Access-token renewal through the background (service) path, end to end.

A real `run.py --background` process (what the "collect prices in the background" switch
starts at log in) runs against the fake Blizzard API, whose access tokens expire every
4 seconds instead of every 24 hours. While the simulated market keeps publishing new
hourly snapshots, the test checks the background copy keeps collecting through:
  1. many token expiries (renewed before they run out),
  2. Blizzard revoking every token at once (renewed on the 401),
  3. the user replacing their client secret in Settings while it runs (old secret rejected,
     the error is shown, then collection resumes with the new secret).
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_blizzard  # noqa: E402

TTL = 4


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TokenRotationViaService(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        start = int(time.time()) // 3600 * 3600 - 48 * 3600
        cls.fake, cls.sim = fake_blizzard.start(start, hours_total=10_000)
        H = fake_blizzard.FakeHandler
        H.TOKEN_TTL = TTL
        H.VALID_CLIENTS = {("my-client", "secret-1")}
        cls.H = H
        base = f"http://127.0.0.1:{cls.fake.server_address[1]}"
        cls.data = Path(tempfile.mkdtemp(prefix="wowgold-token-"))
        (cls.data / "config.json").write_text(json.dumps({"client_id": "my-client", "client_secret": "secret-1"}))
        cls.port = free_port()
        env = {**os.environ, "WOWGOLD_DATA_DIR": str(cls.data), "WOWGOLD_CONFIG": str(cls.data / "config.json"),
               "WOWGOLD_PORT": str(cls.port),
               "WOWGOLD_REFRESH_MINUTES": "0.03", "WOWGOLD_API_BASE": base,
               "WOWGOLD_OAUTH_URL": base + "/token", "WOWGOLD_WAGO_BASE": base}
        for k in ("BLIZZARD_CLIENT_ID", "BLIZZARD_CLIENT_SECRET"):
            env.pop(k, None)
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "run.py"), "--background"], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait()
        cls.fake.shutdown()
        cls.fake.server_close()

    def status(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/status", timeout=5) as r:
            return json.loads(r.read())

    def snapshots(self):
        try:
            return self.status()["houses"]["home"]["snapshots"]
        except OSError:
            return 0

    def advance_until(self, cond, timeout=40, what=""):
        """Publish a new hourly snapshot every ~2.5s until cond() holds."""
        t = time.time()
        while time.time() - t < timeout:
            if cond():
                return
            self.sim.step()
            time.sleep(2.5)
        self.fail(f"timed out waiting for: {what}")

    def test_background_copy_survives_token_expiry_revocation_and_new_secret(self):
        H = self.H
        # 1. tokens expire every 4s (and, like Blizzard, asking early returns the same token):
        # the app must rotate them before they expire (revoke + new) and keep collecting
        rejected0 = H.rejected
        self.advance_until(lambda: self.snapshots() >= 6, what="6 snapshots")
        first_tokens = len(H.issued)
        self.assertGreaterEqual(first_tokens, 3, "token should have been rotated several times")
        # the app knows the real expiry, so it never sends an expired token (the exact
        # revoke-before-expiry step is unit-tested in test_robustness)
        self.assertLessEqual(H.rejected - rejected0, 1, "rotation should happen on time, not via 401s")
        st = self.status()
        self.assertIsNone(st["job"]["error"], st["job"])
        self.assertIsNotNone(st["token"])
        self.assertGreaterEqual(st["token"]["renewals"], 2)
        self.assertLessEqual(st["token"]["expires_at"] - st["token"]["issued_at"], TTL + 1)

        # 2. Blizzard revokes a still-valid token: the next request gets 401 and a new token is
        # fetched. (Use long-lived tokens here so early renewal can't sidestep the revocation.)
        H.TOKEN_TTL = 600
        issued = len(H.issued)
        self.advance_until(lambda: len(H.issued) > issued, what="a long-lived token")
        before = self.snapshots()
        rejected = H.rejected
        H.revoke_all()
        self.advance_until(lambda: self.snapshots() >= before + 2, what="collection after revocation")
        self.assertGreater(H.rejected, rejected, "the revoked token should have been rejected once")

        # 3. the user regenerates their secret on develop.battle.net: the old one stops working...
        H.TOKEN_TTL = TTL
        H.VALID_CLIENTS = {("my-client", "secret-2")}
        H.revoke_all()
        self.advance_until(lambda: "failed" in (self.status()["job"]["error"] or "").lower(),
                           what="login failure shown in the app")
        stalled = self.snapshots()
        # ...and they paste the new secret into Settings, which goes to the background copy
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/credentials", method="POST",
            data=json.dumps({"client_id": "my-client", "client_secret": "secret-2"}).encode(),
            headers={"X-WoWGold": "1", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            self.assertTrue(json.loads(r.read())["ok"])
        self.advance_until(lambda: self.snapshots() >= stalled + 2, what="collection with the new secret")
        self.assertIsNone(self.status()["job"]["error"])
        self.assertEqual(json.loads((self.data / "config.json").read_text())["client_secret"], "secret-2")

        log = (self.data / "wowgold.log").read_text()
        self.assertGreaterEqual(log.count("Blizzard access token"), 4, log[-2000:])
        self.assertIsNone(self.proc.poll(), "background copy should still be running")


if __name__ == "__main__":
    unittest.main()

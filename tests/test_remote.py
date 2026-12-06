"""Phone access (Tailscale + password): hashing, sessions, lockout, and what a phone may do."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import http.client  # noqa: E402
import json  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
from pathlib import Path  # noqa: E402

from wowgold import config, remote  # noqa: E402

TS_HOST = "gold-pc.tail1234.ts.net"


class RemoteTestBase(unittest.TestCase):
    def setUp(self):
        # own config file and database: other test modules may have re-pointed config
        self.tmp = Path(tempfile.mkdtemp(prefix="wowgold-remote-"))
        self.saved = (config.CONFIG_PATH, config.DB_PATH)
        config.CONFIG_PATH, config.DB_PATH = self.tmp / "config.json", self.tmp / "app.db"
        remote._tries.clear()

    def tearDown(self):
        config.CONFIG_PATH, config.DB_PATH = self.saved


class PasswordAndSessions(RemoteTestBase):
    def test_hashing(self):
        h = remote.hash_password("correct horse")
        self.assertTrue(h.startswith("pbkdf2_sha256$200000$"))
        self.assertTrue(remote.verify_password("correct horse", h))
        self.assertFalse(remote.verify_password("wrong", h))
        self.assertFalse(remote.verify_password("x", "garbage"))
        self.assertNotEqual(h, remote.hash_password("correct horse"))  # salted

    def test_setup_rules(self):
        with self.assertRaises(ValueError):
            remote.set_enabled(True)  # no password yet
        with self.assertRaises(ValueError):
            remote.set_password("short")
        remote.set_password("long enough pw")
        remote.set_enabled(True)
        self.assertTrue(remote.enabled())
        self.assertNotIn("long enough pw", (self.tmp / "config.json").read_text())

    def test_login_logout_and_password_change(self):
        remote.set_password("long enough pw")
        remote.set_enabled(True)
        token = remote.login("long enough pw", "phone")
        self.assertTrue(remote.check(token))
        self.assertNotIn(token, (self.tmp / "config.json").read_text())  # only a hash is stored
        remote.logout(token)
        self.assertFalse(remote.check(token))
        token = remote.login("long enough pw", "phone")
        remote.set_password("a new password")
        self.assertFalse(remote.check(token))  # a new password signs everyone out
        token = remote.login("a new password", "phone")
        remote.set_enabled(False)
        self.assertFalse(remote.check(token))  # switched off: nothing gets in
        self.assertFalse(remote.check(token, now=time.time()))

    def test_sessions_expire(self):
        remote.set_password("long enough pw")
        remote.set_enabled(True)
        token = remote.login("long enough pw", "phone")
        self.assertFalse(remote.check(token, now=time.time() + 31 * 86400))

    def test_lockout(self):
        remote.set_password("long enough pw")
        remote.set_enabled(True)
        now = time.time()
        for _ in range(remote.MAX_TRIES):
            with self.assertRaises(PermissionError):
                remote.login("guess", "attacker", now=now)
        with self.assertRaises(PermissionError) as cm:
            remote.login("long enough pw", "attacker", now=now + 1)  # even the right one, for now
        self.assertIn("Too many", str(cm.exception))
        self.assertTrue(remote.login("long enough pw", "someone-else", now=now + 1))
        self.assertTrue(remote.login("long enough pw", "attacker", now=now + 3600))

    def test_cookie(self):
        c = remote.cookie_header("abc")
        for part in ("HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
            self.assertIn(part, c)
        self.assertEqual(remote.token_from("x=1; wgf_session=abc; y=2"), "abc")
        self.assertIsNone(remote.token_from(""))


class HttpTest(RemoteTestBase):
    def setUp(self):
        super().setUp()
        from wowgold import server
        from wowgold.app import App
        server.Handler.app = App()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def req(self, method, path, host=TS_HOST, body=None, cookie=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": host}
        if body is not None:
            headers.update({"Content-Type": "application/json", "X-WoWGold": "1"})
        if cookie:
            headers["Cookie"] = cookie
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        try:
            data = json.loads(data)
        except ValueError:
            pass
        return r.status, data, r.getheader("Set-Cookie")

    def test_phone_flow(self):
        # off: the tailnet name isn't even answered
        self.assertEqual(self.req("GET", "/api/status")[0], 403)
        remote.set_password("long enough pw")
        remote.set_enabled(True)
        status, data, _ = self.req("GET", "/api/status")
        self.assertEqual((status, data.get("login_required")), (401, True))
        self.assertEqual(self.req("GET", "/")[0], 200)  # the page itself (no data) loads
        self.assertEqual(self.req("POST", "/api/login", body={"password": "nope"})[0], 403)
        status, _, cookie = self.req("POST", "/api/login", body={"password": "long enough pw"})
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", cookie)
        jar = cookie.split(";")[0]
        status, data, _ = self.req("GET", "/api/status", cookie=jar)
        self.assertEqual(status, 200)
        self.assertTrue(data["remote_session"])
        # PC-only settings are refused from the phone
        for path, body in (("/api/credentials", {"client_id": "x", "client_secret": "y"}), ("/api/background", {"on": True}),
                           ("/api/app", {"action": "quit"}), ("/api/remote", {"action": "enable", "on": False}),
                           ("/api/addon", {"action": "install"})):
            self.assertEqual(self.req("POST", path, body=body, cookie=jar)[0], 403, path)
        # but ordinary use works
        self.assertEqual(self.req("POST", "/api/watchlist", body={"key": "2770", "on": True}, cookie=jar)[0], 200)
        status, _, cleared = self.req("POST", "/api/logout", body={}, cookie=jar)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", cleared)
        self.assertEqual(self.req("GET", "/api/status", cookie=jar)[0], 401)

    def test_local_use_needs_no_password(self):
        remote.set_password("long enough pw")
        remote.set_enabled(True)
        status, data, _ = self.req("GET", "/api/status", host="127.0.0.1")
        self.assertEqual(status, 200)
        self.assertFalse(data["remote_session"])
        self.assertEqual(self.req("GET", "/api/remote", host="127.0.0.1")[0], 200)
        # any other Host name is still refused (DNS rebinding)
        self.assertEqual(self.req("GET", "/api/status", host="evil.example.com")[0], 403)


class ClientDisconnectTest(unittest.TestCase):
    def test_a_closed_connection_is_not_an_error(self):
        """A browser that hangs up mid-response used to log a double traceback (and a 500)."""
        from wowgold import server

        class Gone:
            def write(self, _b):
                raise BrokenPipeError(32, "Broken pipe")

        h = server.Handler.__new__(server.Handler)
        h.wfile, h.headers, h.request_version = Gone(), {"Host": "127.0.0.1:8650"}, "HTTP/1.1"
        h.requestline, h.command, h.client_address = "GET /api/status HTTP/1.1", "GET", ("127.0.0.1", 1)
        h.close_connection = False
        h._send(200, {"ok": True})  # must not raise
        self.assertTrue(h.close_connection)

    def test_a_connection_reset_before_the_request_is_not_logged(self):
        """A browser that hangs up while its request is still arriving (e.g. during a restart) logged a
        traceback from the server's own error handler; any other error still does."""
        import contextlib
        import io
        from wowgold import server
        srv = server.Server.__new__(server.Server)
        for exc, logged in ((ConnectionResetError(104, "Connection reset by peer"), False),
                            (BrokenPipeError(32, "Broken pipe"), False), (ValueError("a real bug"), True)):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                try:
                    raise exc
                except Exception:  # noqa: BLE001 - what socketserver does before calling handle_error
                    srv.handle_error(None, ("127.0.0.1", 1))
            self.assertEqual("a real bug" in err.getvalue(), logged, type(exc).__name__)
            self.assertEqual(bool(err.getvalue()), logged, type(exc).__name__)


if __name__ == "__main__":
    unittest.main()

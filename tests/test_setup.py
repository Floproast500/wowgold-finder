"""I8: the first-start setup. A new profile is asked its ruleset (PvP first) and faction, then gets
the API key guide with a Skip button, and lands on the Plan. Existing profiles never see it; the
faction comes prefilled from the addon's SavedVariables; the key is never sent back."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import http.client  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import sqlite3  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
from pathlib import Path  # noqa: E402

import test_web as tw  # noqa: E402  (app.js helpers: js_code, the fake page)
from wowgold import config  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CLIENT_ID, SECRET = "my-client-id-77", "my-very-secret-secret-88"


def saved_variables(wow, chars):
    """A WoW folder whose addon has seen these characters (as Export.lua saves them)."""
    sv = wow / "WTF" / "Account" / "1#1" / "SavedVariables"
    sv.mkdir(parents=True, exist_ok=True)
    body = ", ".join('["%s-%s"] = {name = "%s", surname = "%s", faction = "%s", level = %d, seen = %d}'
                     % (c["name"], c["surname"], c["name"], c["surname"], c["faction"], c["level"], c["seen"])
                     for c in chars)
    (sv / "WoWGoldFinder.lua").write_text("WoWGoldFinderDB = {chars = {%s}}\n" % body)


class SetupServer(unittest.TestCase):
    """The app's side: who needs the setup, what it's prefilled with, saving, the key."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wowgold-setup-"))
        self.saved = (config.CONFIG_PATH, config.DB_PATH)
        config.CONFIG_PATH, config.DB_PATH = self.tmp / "config.json", self.tmp / "app.db"
        self.old_wow = os.environ.get("WOWGOLD_WOW_DIR")
        os.environ["WOWGOLD_WOW_DIR"] = str(self.tmp / "no-wow")
        self.httpd = None

    def tearDown(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
        config.CONFIG_PATH, config.DB_PATH = self.saved
        if self.old_wow is None:
            os.environ.pop("WOWGOLD_WOW_DIR", None)
        else:
            os.environ["WOWGOLD_WOW_DIR"] = self.old_wow

    def start(self):
        from wowgold import server
        from wowgold.app import App
        self.app = App()
        self.app.request_refresh = lambda: None  # a saved key would start a real download
        server.Handler.app = self.app
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.raw = []  # every response body, as sent

    def req(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=10)
        headers = {"Host": "127.0.0.1"}
        if body is not None:
            headers.update({"Content-Type": "application/json", "X-WoWGold": "1"})
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        self.raw.append(data.decode())
        self.assertEqual(r.status, 200, data)
        return json.loads(data)

    def test_new_profile_sets_up_once(self):
        """Fresh install: the setup shows; PvP comes first and is picked; ruleset and faction save
        through the usual path (region us); once done or skipped it never shows again."""
        self.start()
        st = self.req("GET", "/api/status")
        self.assertTrue(st["setup_needed"])
        info = self.req("GET", "/api/setup")
        self.assertEqual(info["rulesets"][0], [1, "PvP"])
        self.assertEqual(info["ruleset"], 1)
        self.assertIsNone(info["faction"])  # no addon, no import: the player picks
        self.assertEqual(info["shared"], [1])
        self.assertNotIn("region", info)  # Forever has no regions to pick
        self.req("POST", "/api/settings", {"region": "us", "ruleset": 2, "faction": "horde"})
        st = self.req("GET", "/api/status")
        self.assertTrue(st["setup_needed"])  # not finished yet: the key step is still open
        self.assertEqual((st["profile"]["region"], st["profile"]["ruleset"], st["profile"]["faction"]), ("us", 2, "horde"))
        self.req("POST", "/api/settings", {"setup_done": True})  # Skip
        st = self.req("GET", "/api/status")
        self.assertFalse(st["setup_needed"])
        self.assertTrue(st["profile"]["setup_done"])
        # ...and stays done after a restart
        self.httpd.shutdown()
        self.httpd.server_close()
        self.start()
        self.assertFalse(self.req("GET", "/api/status")["setup_needed"])

    def test_existing_profiles_never_see_it(self):
        """A profile saved before the setup existed is marked set up when the database opens; an
        install that has a key but never saved a profile isn't new either."""
        conn = sqlite3.connect(config.DB_PATH)
        conn.execute("CREATE TABLE profiles (user TEXT PRIMARY KEY, data TEXT, updated_at INTEGER)")
        old = dict(config.PROFILE_DEFAULTS, ruleset=1, faction="horde")
        old.pop("setup_done")
        conn.execute("INSERT INTO profiles VALUES ('local', ?, 1)", (json.dumps(old),))
        conn.commit()
        conn.close()
        self.start()
        st = self.req("GET", "/api/status")
        self.assertFalse(st["setup_needed"])
        self.assertTrue(st["profile"]["setup_done"])
        self.assertEqual(st["profile"]["faction"], "horde")  # nothing else changed
        # a profile saved after the migration keeps its own answer (a new one is still new)
        self.app.save_profile("friend", {"faction": "alliance"})
        from wowgold.db import DB
        DB(config.DB_PATH)  # the migration runs again on every start
        self.assertFalse(self.app.profile("friend")["setup_done"])
        # a key saved, no profile ever saved: an existing install
        self.app.db.x("DELETE FROM profiles")
        config.save_credentials(CLIENT_ID, SECRET)
        self.assertFalse(self.req("GET", "/api/status")["setup_needed"])

    def test_prefill_from_the_addon(self):
        """The faction of the character the addon saw last fills in the setup (still shown to
        confirm); the ruleset stays PvP (the addon can't tell)."""
        wow = self.tmp / "wow" / "_forever_"
        now = int(time.time())
        saved_variables(wow, [{"name": "Brumboldt", "surname": "Doomlet", "faction": "Alliance", "level": 9, "seen": now - 999},
                              {"name": "Grukka", "surname": "Bonesaw", "faction": "Horde", "level": 23, "seen": now}])
        os.environ["WOWGOLD_WOW_DIR"] = str(wow)
        self.start()
        self.assertTrue(self.req("GET", "/api/status")["setup_needed"])
        info = self.req("GET", "/api/setup")
        self.assertEqual((info["faction"], info["character"], info["ruleset"]), ("horde", "Grukka", 1))

    def test_key_is_tested_and_never_sent_back(self):
        """Save & test checks the key with Blizzard: a plain error or ok. Neither the ID nor the
        secret ever comes back in a response."""
        from wowgold import server
        from wowgold.blizzard import ApiError, AuthError
        answers = []

        class FakeClient:
            def __init__(self, cid, secret, region):
                self.args = (cid, secret, region)

            def token(self, force=False):
                a = answers.pop(0)
                if a:
                    raise a
                return "token"

        keep = server.BlizzardClient
        server.BlizzardClient = FakeClient
        try:
            self.start()
            answers[:] = [AuthError(401, config.OAUTH_URL, "- check your client ID and secret"),
                          ApiError(0, config.OAUTH_URL, "(no route)"), None]
            bad = self.req("POST", "/api/credentials", {"client_id": CLIENT_ID, "client_secret": SECRET})
            self.assertEqual(bad, {"ok": False, "error": "Blizzard didn't accept this Client ID and Client Secret. Copy both again."})
            offline = self.req("POST", "/api/credentials", {"client_id": CLIENT_ID, "client_secret": SECRET})
            self.assertIn("Couldn't reach Blizzard", offline["error"])
            self.assertFalse(self.req("GET", "/api/status")["has_credentials"])
            ok = self.req("POST", "/api/credentials", {"client_id": CLIENT_ID, "client_secret": SECRET})
            self.assertEqual(ok, {"ok": True})
            st = self.req("GET", "/api/status")
            self.assertTrue(st["has_credentials"])
            self.req("GET", "/api/setup")
            self.req("POST", "/api/settings", {"setup_done": True})
        finally:
            server.BlizzardClient = keep
        for body in self.raw:
            self.assertNotIn(SECRET, body)
            self.assertNotIn(CLIENT_ID, body)
        self.assertEqual(json.loads(config.CONFIG_PATH.read_text())["client_secret"], SECRET)  # kept on this PC


SETUP_JS = ("RULESET_TIPS", "rulesetList", "function openSetup", "function setupNote", "function renderSetup",
            "function setupAction", "function saveSetupKey", "function finishSetup")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SetupPage(unittest.TestCase):
    """The page's side, on a fake page: the steps, their buttons and what they save."""

    def walk(self, setup, credentials, body, status=None):
        guide = re.search(r'<div id="key-guide">(.*?)</div>', (ROOT / "web" / "index.html").read_text(), re.S).group(1)
        status = status or {"mode": "local", "remote_session": False, "rulesets": [[2, "Normal"], [1, "PvP"]]}
        pre = (f"const STATUS = {json.dumps(status)}; const SETUP = {json.dumps(setup)};"
               f" const CREDS = {json.dumps(credentials)};"
               "\nconst calls = []; let tab = null;"
               "\nasync function api(path, b) { calls.push([path, b === undefined ? null : b]);"
               " if (path === 'setup') return SETUP; if (path === 'credentials') return CREDS.shift(); return {}; }"
               "\nasync function loadStatus() {} function showTab(t) { tab = t; } function poll() {}"
               "\nconst state = { status: STATUS };"
               f"\n$('#key-guide').innerHTML = {json.dumps(guide)};"
               "\nconst page = () => ({ title: $('#fs-title').textContent, step: $('#fs-step').textContent,"
               " body: $('#fs-body').innerHTML, msg: $('#fs-msg').innerHTML, actions: $('#fs-actions').innerHTML,"
               " shown: !$('#first-setup').hidden });")
        code = (tw.FAKE_DOM + pre + "\n" + tw.js_code(*tw.KIT, *SETUP_JS)
                + "\nlet out = {};\n(async () => {\n" + body
                + "\nout.calls = calls; out.tab = tab; out.end = page();\nconsole.log(JSON.stringify(out));\n})();")
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_ruleset_faction_skip_then_plan(self):
        out = self.walk({"ruleset": 1, "faction": None, "character": None, "shared": [1],
                         "rulesets": [[1, "PvP"], [2, "Normal"], [3, "Roleplay"], [15, "Roleplay PvP"]]}, [],
                        "await openSetup(); out.one = page();"
                        "\nstate.setup.ruleset = 2; renderSetup(); out.normal = page(); state.setup.ruleset = 1; renderSetup();"
                        "\nawait setupAction('next'); out.two = page();"
                        "\nstate.setup.faction = 'horde'; renderSetup(); out.picked = page();"
                        "\nawait setupAction('next'); out.three = page();"
                        "\nawait setupAction('skip');")
        one, two, three = out["one"], out["two"], out["three"]
        # 1. the ruleset: PvP first and picked; nothing about regions
        self.assertTrue(one["shown"])
        self.assertEqual((one["title"], one["step"]), ("Your ruleset", "1 of 3"))
        buttons = re.findall(r'data-v="(\d+)" aria-pressed="(\w+)"[^>]*>([^<]+)<', one["body"])
        self.assertEqual(buttons[0], ("1", "true", "PvP"))
        self.assertEqual([b[1] for b in buttons[1:]], ["false"] * 3)
        self.assertNotIn("region", one["body"].lower())
        self.assertNotIn("Shared prices", one["body"])
        # another ruleset: told plainly it needs a key
        self.assertIn("Shared prices cover PvP. Add your key to get prices for Normal.", out["normal"]["body"])
        # 2. the faction: Next waits for a pick
        self.assertEqual((two["title"], two["step"]), ("Your faction", "2 of 3"))
        self.assertIn('data-fs="next" disabled', two["actions"])
        self.assertIn('data-v="horde" aria-pressed="true"', out["picked"]["body"])
        self.assertNotIn("disabled", out["picked"]["actions"])
        # 3. the key guide, with a clear Skip
        self.assertEqual(three["step"], "3 of 3")
        for words in ("price check every hour", "shared prices fill in", "stays on this PC", "API Access",
                      "Create New Client", "Redirect URIs", "Service URL", "leave them empty", "Client ID", "Client Secret"):
            self.assertIn(words, three["body"])
        self.assertIn('data-fs="skip">Skip<', three["actions"])
        self.assertIn('id="fs-secret" type="password"', three["body"])
        # saved through the usual path, marked done, then the Plan
        self.assertEqual(out["calls"], [["setup", None], ["settings", {"region": "us", "ruleset": 1, "faction": "horde"}],
                                        ["settings", {"setup_done": True}]])
        self.assertEqual(out["tab"], "plan")
        self.assertFalse(out["end"]["shown"])

    def test_prefilled_from_the_addon_and_the_key_checked(self):
        """The addon's faction is picked (shown to confirm); a key Blizzard refuses says so plainly
        and stays on the step; one it accepts shows a tick, then Done lands on the Plan."""
        out = self.walk({"ruleset": 1, "faction": "alliance", "character": "Brumboldt", "shared": [1],
                         "rulesets": [[1, "PvP"], [2, "Normal"]]},
                        [{"ok": False, "error": "Blizzard didn't accept this Client ID and Client Secret. Copy both again."},
                         {"ok": True}],
                        "await openSetup(); await setupAction('next'); out.two = page();"
                        "\nawait setupAction('next');"
                        "\n$('#fs-cid').value = ''; $('#fs-secret').value = ''; await setupAction('save'); out.empty = page();"
                        f"\n$('#fs-cid').value = {json.dumps(CLIENT_ID)}; $('#fs-secret').value = {json.dumps(SECRET)};"
                        "\nawait setupAction('save'); out.refused = page();"
                        "\nawait setupAction('save'); out.ok = page();"
                        "\nawait setupAction('done');")
        self.assertIn('data-v="alliance" aria-pressed="true"', out["two"]["body"])
        self.assertIn("From your addon", out["two"]["body"])
        self.assertIn("Brumboldt", out["two"]["body"])
        self.assertNotIn("disabled", out["two"]["actions"])
        self.assertIn("Fill in both boxes", out["empty"]["msg"])
        self.assertIn("accept this Client ID and Client Secret", out["refused"]["msg"])
        self.assertEqual(out["refused"]["step"], "3 of 3")
        self.assertIn("Key works", out["ok"]["body"])
        self.assertIn('data-fs="done"', out["ok"]["actions"])
        self.assertEqual([c[0] for c in out["calls"]], ["setup", "settings", "credentials", "credentials", "settings"])
        self.assertEqual(out["calls"][-1], ["settings", {"setup_done": True}])
        self.assertEqual(out["tab"], "plan")

    def test_no_key_step_where_the_key_cant_be_set(self):
        """A phone (Phone access) or a shared server can't set the key: two steps, then the Plan."""
        out = self.walk({"ruleset": 1, "faction": "horde", "character": None, "shared": [1], "rulesets": [[1, "PvP"]]}, [],
                        "await openSetup(); out.one = page(); await setupAction('next'); out.two = page();"
                        "\nawait setupAction('next');",
                        status={"mode": "local", "remote_session": True, "rulesets": [[1, "PvP"]]})
        self.assertEqual(out["one"]["step"], "1 of 2")
        self.assertIn(">Done<", out["two"]["actions"])
        self.assertEqual([c[0] for c in out["calls"]], ["setup", "settings", "settings"])
        self.assertEqual(out["tab"], "plan")


class SetupLayout(unittest.TestCase):
    def test_phone_width(self):
        """At phone width the setup is one column: the card fits the screen, the choices and
        buttons wrap, the two key boxes stack (the phone rule turns .grid2 into one column)."""
        css = (ROOT / "web" / "style.css").read_text()
        self.assertRegex(css, r"\.first-setup > \.card \{ width: min\(\d+px, 100%\)")
        self.assertRegex(css, r"\.first-setup \{[^}]*overflow-y: auto")
        self.assertRegex(css, r"\.first-setup \.choices \{[^}]*flex-wrap: wrap")
        self.assertRegex(css, r"\.actions \{[^}]*flex-wrap: wrap")
        phone = css[css.index("@media (max-width: 760px)"):]
        self.assertRegex(phone, r"\.grid2, \.grid3 \{ grid-template-columns: 1fr; \}")
        html = (ROOT / "web" / "index.html").read_text()
        self.assertIn('id="first-setup" hidden', html)
        # the same guide sits by the key boxes in Settings
        self.assertLess(html.index('id="key-guide"'), html.index('id="cred-form"'))


if __name__ == "__main__":
    unittest.main()

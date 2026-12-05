"""AGENTS.md tells other people's AI agents how to install and use the app. Keep its facts in step
with the code: every API route, installer option and /wgf command it names must exist."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "AGENTS.md").read_text(encoding="utf-8")


class AgentsMd(unittest.TestCase):
    def test_every_api_route_named_exists(self):
        server = (ROOT / "wowgold" / "server.py").read_text(encoding="utf-8")
        routes = set(re.findall(r'"(/api/[a-z_\-/]+)"', server))
        named = set(re.findall(r"(/api/[a-z_\-]+)", DOC))
        self.assertTrue(named)
        self.assertEqual(sorted(named - routes), [], "AGENTS.md names API routes the server doesn't have")

    def test_every_installer_option_named_exists(self):
        inst = (ROOT / "installer" / "install.py").read_text(encoding="utf-8")
        opts = set(re.findall(r'add_argument\("(--[a-z\-]+)"', inst))
        named = {o for o in re.findall(r"(?<![\w-])(--[a-z][a-z\-]+)", DOC)
                 if o not in ("--port", "--no-browser", "--background", "--ff-only", "--bg")}  # run.py, git, tailscale
        self.assertTrue(named)
        self.assertEqual(sorted(named - opts), [], "AGENTS.md names installer options install.py doesn't have")

    def test_run_py_options_exist(self):
        server = (ROOT / "wowgold" / "server.py").read_text(encoding="utf-8")  # run.py hands over to it
        for opt in ("--port", "--no-browser", "--background"):
            self.assertIn('add_argument("%s"' % opt, server)

    def test_every_slash_command_named_exists(self):
        ui = (ROOT / "addon" / "WoWGoldFinder" / "UI.lua").read_text(encoding="utf-8")
        tabs = set(re.findall(r"(\w+) = \"\w+\"", ui[ui.index("local TAB_COMMANDS"):ui.index("ns.TAB_COMMANDS")]))
        handled = set(re.findall(r'msg == "(\w+)"', ui)) | set(re.findall(r'msg:find\("\^(\w+)"\)', ui))
        handled.add("help")  # anything else prints the help text
        named = set(re.findall(r"/wgf (\w+)", DOC)) | set(re.findall(r"`(\w+)`", DOC.split("Tabs: ", 1)[1].split("\n", 1)[0]))
        self.assertTrue(named)
        self.assertEqual(sorted(named - tabs - handled), [], "AGENTS.md names /wgf commands the addon doesn't have")

    def test_rulesets_match_the_app(self):
        from wowgold import config
        for name in config.RULESETS.values():
            self.assertIn(name, DOC)

    def test_the_secret_rule_and_private_data_rule_are_there(self):
        self.assertIn("Never ask the user to paste the Blizzard Client Secret into your chat", DOC)
        self.assertIn("`data/` is private", DOC)
        self.assertIn("Redirect URLs: leave empty", DOC)
        self.assertIn("Service URL: leave empty", DOC)


if __name__ == "__main__":
    unittest.main()

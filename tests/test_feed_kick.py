"""tools/feed_kick.py: starts the shared prices workflow only when nothing ran it in the last 25 minutes."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import calendar
import importlib.util
import json
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("feed_kick", ROOT / "tools" / "feed_kick.py")
kick = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kick)
NOW = calendar.timegm((2026, 12, 6, 21, 17, 0))


def stamp(minutes_ago):
    return {"createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - minutes_ago * 60)),
            "event": "schedule", "status": "completed"}


class FeedKick(unittest.TestCase):
    def test_due_only_when_nothing_ran_lately(self):
        self.assertTrue(kick.due([], NOW))
        self.assertFalse(kick.due([stamp(10)], NOW))
        self.assertTrue(kick.due([stamp(30), stamp(90)], NOW))
        self.assertFalse(kick.due([stamp(90), stamp(24)], NOW))

    def _run(self, runs, argv=()):
        calls = []

        def fake(cmd, **kw):
            calls.append(cmd)
            out = json.dumps(runs) if cmd[1:3] == ["run", "list"] else ""
            return mock.Mock(returncode=0, stdout=out, stderr="")
        with mock.patch.object(kick.subprocess, "run", fake), mock.patch.object(kick.time, "time", return_value=NOW), \
                mock.patch("builtins.print"):
            self.assertEqual(kick.main(list(argv)), 0)
        return [c[1:3] for c in calls]

    def test_starts_a_run_only_when_due(self):
        self.assertEqual(self._run([stamp(5)]), [["run", "list"]])
        self.assertEqual(self._run([stamp(40)]), [["run", "list"], ["workflow", "run"]])
        self.assertEqual(self._run([stamp(40)], ["--dry-run"]), [["run", "list"]])


spec2 = importlib.util.spec_from_file_location("feed_next", ROOT / "tools" / "feed_next.py")
nxt = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(nxt)


class FeedNext(unittest.TestCase):
    """tools/feed_next.py: each run starts the next one, but never back to back."""

    def test_starts_the_next_run_only_after_the_wait(self):
        start = nxt.started("2026-12-05T21:06:00Z")
        self.assertEqual(start, calendar.timegm((2026, 12, 5, 21, 6, 0)))
        self.assertTrue(nxt.should_start(start, start + 20 * 60))
        self.assertFalse(nxt.should_start(start, start + 60))  # the wait timer didn't apply: stop

    def _main(self, started_ago_min):
        calls = []

        def fake(cmd, **kw):
            calls.append(cmd[1:3])
            out = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - started_ago_min * 60)) if cmd[1] == "api" else ""
            return mock.Mock(returncode=0, stdout=out, stderr="")
        env = {"GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "1"}
        with mock.patch.object(nxt.subprocess, "run", fake), mock.patch.object(nxt.time, "time", return_value=NOW), \
                mock.patch.dict(_os.environ, env), mock.patch("builtins.print"):
            code = nxt.main()
        return code, calls

    def test_main(self):
        self.assertEqual(self._main(21), (0, [["api", "repos/o/r/actions/runs/1"], ["workflow", "run"]]))
        self.assertEqual(self._main(1)[1], [["api", "repos/o/r/actions/runs/1"]])


if __name__ == "__main__":
    unittest.main()

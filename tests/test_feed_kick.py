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


if __name__ == "__main__":
    unittest.main()

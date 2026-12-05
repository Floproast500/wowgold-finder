#!/usr/bin/env python3
"""Maintainer fallback for the shared prices (.github/workflows/feed.yml).

GitHub's scheduler may start scheduled runs late or not at all (Dec 2026: it never fired this workflow's schedule).
This starts the workflow when nothing has run it in the last 25 minutes, so no hour is lost. Once GitHub's own
schedule runs, it finds a recent run and does nothing.

    python3 tools/feed_kick.py            start a run if none started in the last 25 minutes
    python3 tools/feed_kick.py --dry-run  only say what it would do

On the maintainer's PC it can run from a systemd user timer, hourly at :17 (after the houses publish at :04):
    cp tools/systemd/wowgold-feed-kick.* ~/.config/systemd/user/
    systemctl --user daemon-reload && systemctl --user enable --now wowgold-feed-kick.timer
    remove with: systemctl --user disable --now wowgold-feed-kick.timer
Needs the gh command, logged in with the workflow scope. Prints nothing secret.
"""
import argparse
import calendar
import json
import shutil
import subprocess
import sys
import time

REPO = "Floproast500/wowgold-finder"
WORKFLOW = "feed.yml"
RECENT = 25 * 60


def last_started(runs):
    """The newest run's start (epoch seconds) from `gh run list --json createdAt`, or None."""
    stamps = [calendar.timegm(time.strptime(r["createdAt"], "%Y-%m-%dT%H:%M:%SZ")) for r in runs if r.get("createdAt")]
    return max(stamps) if stamps else None


def due(runs, now):
    started = last_started(runs)
    return started is None or now - started >= RECENT


def main(argv=None):
    ap = argparse.ArgumentParser(description="Start the shared prices workflow if nothing ran it lately")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    gh = shutil.which("gh") or "/usr/bin/gh"
    r = subprocess.run([gh, "run", "list", "--repo", REPO, "--workflow", WORKFLOW, "--limit", "5",
                        "--json", "createdAt,event,status"], capture_output=True, text=True, timeout=60)
    if r.returncode:
        print("feed kick: can't list runs:", (r.stderr or r.stdout).strip()[:300])
        return 1
    runs = json.loads(r.stdout or "[]")
    now = time.time()
    if not due(runs, now):
        newest = max(runs, key=lambda x: x["createdAt"])
        print(f"feed kick: a {newest['event']} run started {int((now - last_started(runs)) / 60)} min ago; nothing to do")
        return 0
    if a.dry_run:
        print("feed kick: would start a run")
        return 0
    r = subprocess.run([gh, "workflow", "run", WORKFLOW, "--repo", REPO], capture_output=True, text=True, timeout=60)
    print("feed kick: started a run" if r.returncode == 0 else "feed kick: couldn't start a run: " + (r.stderr or "").strip()[:300])
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())

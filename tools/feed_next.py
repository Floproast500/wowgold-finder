#!/usr/bin/env python3
"""Start the next run of the shared prices workflow (.github/workflows/feed.yml, the "next" job).

GitHub's scheduler may never start a workflow's schedule (Dec 2026: it never fired this one), so each run
starts the next one itself. The "next" job waits in the `feed-wait` environment, whose wait timer holds it
without a runner, then runs this. Guard: if this run started less than MIN_GAP ago, the wait timer wasn't
applied, so it starts nothing (the chain stops rather than running back to back).

Stop the chain with the repository variable FEED_CHAIN=off, or by disabling the workflow.
Needs GH_TOKEN (the job's token, actions: write), GITHUB_REPOSITORY and GITHUB_RUN_ID. Prints nothing secret.
"""
import calendar
import os
import subprocess
import sys
import time

WORKFLOW = "feed.yml"
MIN_GAP = 15 * 60


def started(text):
    """'2026-12-05T21:06:00Z' -> epoch seconds."""
    return calendar.timegm(time.strptime(text.strip(), "%Y-%m-%dT%H:%M:%SZ"))


def should_start(run_started, now):
    return now - run_started >= MIN_GAP


def main():
    repo, run_id = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_RUN_ID"]
    r = subprocess.run(["gh", "api", f"repos/{repo}/actions/runs/{run_id}", "--jq", ".run_started_at"],
                       capture_output=True, text=True, timeout=60)
    if r.returncode or not r.stdout.strip():
        print("next run: can't read this run's start; starting nothing")
        return 1
    begun, now = started(r.stdout), time.time()
    if not should_start(begun, now):
        print(f"next run: this run started only {int((now - begun) / 60)} min ago (the wait timer didn't apply); "
              "starting nothing")
        return 1
    r = subprocess.run(["gh", "workflow", "run", WORKFLOW, "--repo", repo], capture_output=True, text=True, timeout=60)
    print(f"next run: started ({int((now - begun) / 60)} min after this one)" if r.returncode == 0
          else "next run: couldn't start: " + (r.stderr or "").strip()[:300])
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())

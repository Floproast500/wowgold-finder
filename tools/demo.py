"""Run the app against the fake Blizzard API with 3 days of simulated market history.

    python3 tools/demo.py            # opens the browser on a throwaway data folder
    python3 tools/demo.py --no-browser --port 8700

Useful for trying the UI without an API key. Prices are simulated, not real.
"""
import argparse
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))


def demo_env(data_dir):
    """A scratch copy of the app that can't reach anything of yours: not your data folder or
    API key, not your WoW folder (it would write simulated prices into the addon), not your
    "collect in the background" startup entry (it once pointed it at a demo). WOWGOLD_TESTING
    with the real service name makes the background switch refuse to change anything."""
    j = os.path.join
    return {"WOWGOLD_TESTING": "1", "WOWGOLD_DATA_DIR": data_dir, "WOWGOLD_CONFIG": j(data_dir, "config.json"),
            "WOWGOLD_REFRESH_MINUTES": "0", "WOWGOLD_WOW_DIR": j(data_dir, "no-wow-here"),
            "WOWGOLD_SERVICE_NAME": "wowgold-finder", "BLIZZARD_CLIENT_ID": "", "BLIZZARD_CLIENT_SECRET": ""}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8700)
    ap.add_argument("--hours", type=int, default=72)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    data_dir = tempfile.mkdtemp(prefix="wowgold-demo-")
    os.environ.pop("WOWGOLD_SYSTEMCTL", None)  # with a fake systemctl a copy may manage its own entry
    os.environ.update(demo_env(data_dir))

    import fake_blizzard
    start = int(time.time()) // 3600 * 3600 - args.hours * 3600
    fake, sim = fake_blizzard.start(start, args.hours)
    base = f"http://127.0.0.1:{fake.server_address[1]}"
    os.environ["WOWGOLD_API_BASE"] = base
    os.environ["WOWGOLD_OAUTH_URL"] = base + "/token"
    os.environ["WOWGOLD_WAGO_BASE"] = base

    from wowgold import config, server
    from wowgold.app import App
    config.save_credentials("demo", "demo")
    app = App()
    app.save_profile("local", {"gold": 50, "min_profit_gold": 0.1,
                               "professions": [{"id": 186, "skill": 120}, {"id": 171, "skill": 150}]})
    print(f"Simulating {args.hours} hours of auction history in {data_dir} ...", flush=True)
    for _ in range(args.hours):
        sim.step()
        app.start("refresh", app.refresh)
        while app.job.snapshot()["running"]:
            time.sleep(0.02)
        if app.job.snapshot()["error"]:
            sys.exit(app.job.snapshot()["error"])
    argv = ["--port", str(args.port)] + (["--no-browser"] if args.no_browser else [])
    server.main(argv)


if __name__ == "__main__":
    main()

"""Make the price-history snapshot that ships with the app (snapshot/ in the repo and packages).

    python3 tools/make_snapshot.py [--db data/wowgold.db] [--out snapshot]

The database is opened read-only (safe while the app runs). The snapshot never includes
data/config.json (your API key) - only the database. See wowgold/snapshot.py.

No longer refreshed: new installs download the past 7 days of shared prices (wowgold/feed.py), and
packages carry the feed's newest daily file for a first start without internet. snapshot/ stays in
git as the last fallback (a git checkout's first start without internet).
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wowgold import config, snapshot  # noqa: E402
from wowgold.server import VERSION  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(config.DB_PATH))
    ap.add_argument("--out", default=str(snapshot.SNAPSHOT_DIR))
    ap.add_argument("--preset", type=int, default=6, help="xz level 0-9")
    args = ap.parse_args()
    snapshot.make(args.db, args.out, version=VERSION, preset=args.preset)


if __name__ == "__main__":
    main()

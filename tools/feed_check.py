"""Check the shared prices (wowgold/feed.py) against your own copy's data, or replay them into a
scratch database. Nothing is uploaded, and your own database is only ever read.

    python3 tools/feed_check.py check --db data/wowgold.db [--hour YYYYMMDDHH]
        The newest hour file (or that hour's) against the same snapshots (same Last-Modified) in the
        database, opened read-only: auction counts, the price history the hour gives, and every
        listing when the database's current listings are that snapshot's.

    python3 tools/feed_check.py replay --db /tmp/scratch.db
        The past 7 days into a new database, the way a new install gets them (never your own
        database). Prints what it got and how long it took.

--api picks another listing address (default: the app's, or WOWGOLD_FEED_API).
"""
import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wowgold import auctions, config, feed  # noqa: E402
from wowgold.db import DB  # noqa: E402

LISTING_COLS = "auction_id, item_id, item_key, quantity, unit_price, time_left"
HISTORY_COLS = "item_key, min_price, market_value, quantity, num_auctions"


def _read_only(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise SystemExit(f"no database at {path}")
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def _pick(assets, hour):
    hours = sorted((feed.parse(a["name"])[3], a) for a in assets if feed.parse(a["name"])[0] == "ah")
    if not hours:
        raise SystemExit("the shared prices have no hour files")
    if hour:
        want = time.strftime("%Y%m%d%H", time.strptime(hour, "%Y%m%d%H"))
        hits = [a for _ts, a in hours if want in a["name"]]
        if not hits:
            raise SystemExit(f"no hour file for {hour}")
        return hits[0]
    return hours[-1][1]


def check(args):
    asset = _pick(feed.list_files(None, api=args.api), args.hour)
    tmp = Path(tempfile.mkdtemp(prefix="wowgold-feedcheck-"))
    try:
        return _check(args, asset, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _check(args, asset, tmp):
    path = feed.download(asset, tmp / asset["name"], feed.MAX_HOUR_FILE)
    region, ruleset, sections = feed.decode_hour(path.read_bytes())
    print(f"{asset['name']}: {len(sections)} snapshot(s), {path.stat().st_size / 1e6:.2f} MB")
    # the price history the hour gives on its own (no earlier listings: no sales, same history)
    scratch = DB(tmp / "scratch.db")
    for house, kind, ts, rows in sorted(sections, key=feed.section_order):
        auctions.ingest(scratch, region, house, kind, ts, rows)
    mine = _read_only(args.db)
    compared = bad = 0
    for house, kind, ts, rows in sorted(sections, key=feed.section_order):
        label = f"  house {house} {kind:<11} {time.strftime('%d %b %H:%M', time.gmtime(ts))} UTC"
        n = mine.execute("SELECT n_auctions FROM snapshots WHERE region=? AND house_id=? AND feed=? AND ts=?",
                         (region, house, kind, ts)).fetchone()
        if not n:
            print(f"{label}: not in your data (that hour missed, or another Last-Modified)")
            continue
        compared += 1
        notes = []
        if n[0] != len(rows):
            notes.append(f"auctions {len(rows)} vs yours {n[0]}")
        theirs = {r[0]: r for r in scratch.rows(f"SELECT {HISTORY_COLS} FROM price_history WHERE region=? AND "
                                                 "house_id=? AND ts=?", (region, house, ts))}
        yours = {r[0]: r for r in mine.execute(f"SELECT {HISTORY_COLS} FROM price_history WHERE region=? AND "
                                               "house_id=? AND ts=?", (region, house, ts))}
        differ = sum(1 for k, r in theirs.items() if tuple(yours.get(k) or ()) != tuple(r))
        if differ:
            notes.append(f"{differ} of {len(theirs)} price history rows differ")
        stored = mine.execute("SELECT value FROM kv WHERE key=?", (auctions.listings_key(region, house, kind),)).fetchone()
        listings = "listings not compared (yours are a newer snapshot's)"
        if stored and stored[0] == str(ts):
            have = sorted(mine.execute(f"SELECT {LISTING_COLS} FROM listings WHERE region=? AND house_id=? AND feed=?",
                                       (region, house, kind)))
            if have != sorted(rows):
                notes.append("listings differ")
            listings = f"all {len(rows)} listings identical" if have == sorted(rows) else ""
        bad += bool(notes)
        print(f"{label}: " + ("; ".join(notes) if notes else f"same ({len(rows)} auctions, {len(theirs)} price rows"
                                                                 f"{', ' + listings if listings else ''})"))
    mine.close()
    if not compared:
        print("Nothing to compare: your data has none of these snapshots.")
        return 2
    print(f"{compared - bad} of {compared} snapshot(s) the same as yours.")
    return 1 if bad else 0


def replay(args):
    path = Path(args.db).resolve()
    if path == config.DB_PATH.resolve() or path == (config.ROOT / "data" / "wowgold.db").resolve():
        raise SystemExit("replay only fills a new scratch database, never your own")
    if path.exists():
        raise SystemExit(f"{path} exists: replay fills a new database")
    db = DB(path)
    last = [""]

    def say(msg):
        if msg != last[0]:
            last[0] = msg
            print(" ", msg, flush=True)
    t = time.time()
    added = feed.sync(db, None, has_key=False, api=args.api, bundled=False, progress=say,
                      folder=path.parent / (path.name + "-download"))
    took = time.time() - t
    st = feed.status(db)
    if st.get("error"):
        print(f"Failed: {st['error']}")
        return 1
    for region, house, n, lo, hi in db.rows("SELECT region, house_id, COUNT(*), MIN(ts), MAX(ts) FROM snapshots "
                                            "GROUP BY region, house_id"):
        print(f"  {region} house {house}: {n} snapshots, {time.strftime('%d %b %H:%M', time.gmtime(lo))} to "
              f"{time.strftime('%d %b %H:%M', time.gmtime(hi))} UTC")
    for t_ in ("sales", "price_daily", "survival", "recipes", "quest_api", "items"):
        print(f"  {t_}: {db.scalar(f'SELECT COUNT(*) FROM {t_}', default=0)} rows")
    mb = (st.get("filled") or {}).get("mb")
    print(f"{added} snapshots in {took:.0f} s{f', {mb} MB downloaded' if mb is not None else ''}; "
          f"database {os.path.getsize(path) / 1e6:.0f} MB")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check or replay the shared prices")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="the newest hour file vs your database (read-only)")
    c.add_argument("--db", default=str(config.DB_PATH))
    c.add_argument("--hour", help="YYYYMMDDHH (UTC) instead of the newest")
    r = sub.add_parser("replay", help="the past 7 days into a new scratch database")
    r.add_argument("--db", required=True)
    for p in (c, r):
        p.add_argument("--api", default=feed.API or None, help="the feed release's listing address")
    args = ap.parse_args(argv)
    if not args.api:
        raise SystemExit("the shared prices are off (WOWGOLD_FEED_API is empty): pass --api")
    try:
        return check(args) if args.cmd == "check" else replay(args)
    except feed.FeedError as e:
        print(f"Failed: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

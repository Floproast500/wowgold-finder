"""Collect the shared prices (runs on GitHub Actions: .github/workflows/feed.yml). See wowgold/feed.py.

Each run, for each shared ruleset (FEED_RULESETS, default "us:1": us ruleset 1, houses 110/113/116):
  1. lists the `feed` release's files;
  2. asks Blizzard for every house's two feeds with If-Modified-Since = the newest snapshot already
     published, so a run with nothing new downloads nothing;
  3. adds each new snapshot, unchanged, to its hour's file (ah-us-r1-YYYYMMDDHH.tsv.xz) and uploads it;
  4. once a day, when the base is about to turn 7 days old (or there is none): replays the newer hours
     into it, looks up vendor prices of new items and, once a week, the game data (every profession's
     recipes, quest rewards), keeps the market from the next midnight on, and uploads it as
     base-us-r1-YYYYMMDD.db.xz (the day it is for: its market starts 6 days before) in place of the old one;
  5. deletes hour files and the base that would turn 7 days old before the next run.

    python3 tools/collect_feed.py --out DIR          a dry run: DIR stands in for the release
    python3 tools/collect_feed.py --gh OWNER/REPO    the real release (gh, with GH_TOKEN)

Blizzard credentials come only from BLIZZARD_CLIENT_ID and BLIZZARD_CLIENT_SECRET in the environment,
never from the app's config.json. Nothing secret is printed; on GitHub Actions the access token is
masked in the log.
"""
import argparse
import json
import lzma
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wowgold import auctions, config, feed, snapshot, staticdata  # noqa: E402
from wowgold.blizzard import ApiError, BlizzardClient  # noqa: E402
from wowgold.db import DB  # noqa: E402

PRUNE_MARGIN = 1800      # delete what would pass 7 days before the next run (runs are 20 minutes apart)
RUN_BUDGET = 8 * 60      # the job has 10 minutes: optional work stops here
ITEMS_PER_RUN = 2000     # item lookups a day (40 a second: under a minute)
RELEASE_TITLE = "Shared prices (WoW Gold Finder)"
RELEASE_NOTES = ("Hourly WoW: Forever auction house snapshots from Blizzard's API, for WoW Gold Finder. "
                 "The app downloads them by itself: nothing to do here.\n\n"
                 "- ah-<region>-r<ruleset>-YYYYMMDDHH.tsv.xz: one hour's snapshots, kept 7 days.\n"
                 "- base-<region>-r<ruleset>-YYYYMMDD.db.xz: the same days in one file, for new installs.\n\n"
                 "Auction data: Blizzard Entertainment. Never more than 7 days old.")


def log(msg):
    print(msg, flush=True)


# ---- where the files go: a folder (dry runs, tests) or the GitHub release ---------------------

class DirStore:
    """A folder standing in for the release."""

    def __init__(self, folder):
        self.folder = Path(folder)

    def ensure(self):
        self.folder.mkdir(parents=True, exist_ok=True)

    def list(self):
        out = []
        for p in sorted(self.folder.iterdir()):
            if p.is_file() and feed.parse(p.name):
                st = p.stat()
                out.append({"name": p.name, "size": st.st_size,
                            "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(st.st_mtime))})
        return out

    def fetch(self, name, dest):
        shutil.copyfile(self.folder / name, dest)
        return Path(dest)

    def put(self, path):
        tmp = self.folder / (Path(path).name + ".part")
        shutil.copyfile(path, tmp)
        tmp.replace(self.folder / Path(path).name)

    def delete(self, name):
        (self.folder / name).unlink(missing_ok=True)


class GhStore:
    """The prerelease tagged `feed` (never "latest", so the updater never sees it), through gh."""

    def __init__(self, repo, tag=feed.TAG, gh="gh"):
        self.repo, self.tag, self.gh = repo, tag, gh

    def _run(self, *args, check=True):
        r = subprocess.run([self.gh, *args, "--repo", self.repo], capture_output=True, text=True, timeout=600)
        if check and r.returncode != 0:
            raise RuntimeError(f"gh {args[0]} {args[1]} failed: {(r.stderr or r.stdout).strip()[:500]}")
        return r

    def ensure(self):
        if self._run("release", "view", self.tag, "--json", "tagName", check=False).returncode != 0:
            self._run("release", "create", self.tag, "--prerelease", "--latest=false",
                      "--title", RELEASE_TITLE, "--notes", RELEASE_NOTES)

    def list(self):
        rel = json.loads(self._run("release", "view", self.tag, "--json", "assets").stdout or "{}")
        return [{"name": a["name"], "size": a.get("size") or 0, "updated": a.get("updatedAt") or ""}
                for a in rel.get("assets") or [] if feed.parse(a.get("name"))]

    def fetch(self, name, dest):
        dest = Path(dest)
        self._run("release", "download", self.tag, "--pattern", name, "--dir", str(dest.parent), "--clobber")
        if dest.name != name:
            (dest.parent / name).replace(dest)
        return dest

    def put(self, path):
        self._run("release", "upload", self.tag, str(path), "--clobber")

    def delete(self, name):
        self._run("release", "delete-asset", self.tag, name, "--yes")


# ---- Blizzard ----------------------------------------------------------------------------

class MaskedClient(BlizzardClient):
    """Masks every access token in the GitHub Actions log (secrets are masked by GitHub; a token the
    job gets at run time isn't)."""

    def token(self, force=False):
        tok = super().token(force)
        if os.environ.get("GITHUB_ACTIONS") == "true" and tok and tok != getattr(self, "_masked", None):
            print(f"::add-mask::{tok}", flush=True)
            self._masked = tok
        return tok


def make_client(region):
    cid = os.environ.get("BLIZZARD_CLIENT_ID", "").strip()
    secret = os.environ.get("BLIZZARD_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        raise SystemExit("BLIZZARD_CLIENT_ID and BLIZZARD_CLIENT_SECRET are not set.")
    return MaskedClient(cid, secret, region, locale="en_US")


# ---- each run: new hours -----------------------------------------------------------------------

def _group(assets, kind, region, ruleset):
    out = {}
    for a in assets:
        p = feed.parse(a["name"])
        if p and p[0] == kind and p[1:3] == (region, ruleset):
            out[p[3]] = a
    return out


def published(store, assets, region, ruleset, work, houses):
    """The newest snapshot already published for each (house, feed), read from the newest hour files."""
    last = {}
    want = {(h, f) for h in houses for f in auctions.FEEDS}
    for hour in sorted(_group(assets, "ah", region, ruleset), reverse=True)[:48]:
        name = feed.hour_name(region, ruleset, hour)
        path = store.fetch(name, work / name)
        for s in feed.read_toc(path.read_bytes())[2]:
            c = (s["house"], s["feed"])
            last[c] = max(last.get(c, 0), s["ts"])
        path.unlink(missing_ok=True)
        if want <= set(last):
            break
    return last


def collect_hours(store, assets, region, ruleset, client, now, work):
    """Fetch what's new for one ruleset and add it to the hour files. -> names uploaded."""
    houses = sorted(config.HOUSES[ruleset].values())
    last = published(store, assets, region, ruleset, work, houses)
    new = []
    for house in houses:
        for f in auctions.FEEDS:
            try:
                got = auctions.fetch_feed(client, None, region, ruleset, house, f, last=last.get((house, f)))
            except ApiError as e:
                if e.status in (401, 403):
                    raise
                log(f"house {house} {f}: {e}")
                continue
            if got and got[0] > now - feed.KEEP_HOURS * 3600 + PRUNE_MARGIN:
                new.append((house, f, got[0], got[1]))
    if not new:
        log(f"{region} ruleset {ruleset}: nothing new")
        return []
    hours = _group(assets, "ah", region, ruleset)
    by_hour = {}
    for s in new:
        by_hour.setdefault(s[2] - s[2] % 3600, []).append(s)
    uploaded = []
    for hour, secs in sorted(by_hour.items()):
        name = feed.hour_name(region, ruleset, hour)
        sections = []
        if hour in hours:  # a house published late in the hour: the same file, with it added
            path = store.fetch(name, work / name)
            sections = feed.decode_hour(path.read_bytes())[2]
        seen = {(h, f, ts) for h, f, ts, _r in sections}
        sections += [s for s in secs if s[:3] not in seen]
        path = work / name
        path.write_bytes(feed.encode_hour(region, ruleset, sections))
        store.put(path)
        uploaded.append(name)
        log(f"{name}: {len(sections)} snapshots, {sum(len(s[3]) for s in sections):,} auctions, "
            f"{path.stat().st_size / 1e6:.1f} MB")
        path.unlink(missing_ok=True)
    return uploaded


def prune(store, assets, now):
    """Nothing on GitHub may be 7 days old: hour files from before then, and a base once its first
    day is (it is replaced every day)."""
    gone = []
    for a in assets:
        kind, _region, _rs, ts = feed.parse(a["name"])
        start = ts if kind == "ah" else ts - feed.BASE_DAYS * 86400
        if start < now - feed.KEEP_HOURS * 3600 + PRUNE_MARGIN:
            store.delete(a["name"])
            gone.append(a["name"])
    if gone:
        log(f"deleted {len(gone)} file(s) older than 7 days")
    return gone


# ---- once a day: the base -------------------------------------------------------------------

def _snapshot_db(snapshot_dir, work):
    """The snapshot that ships in the repository (snapshot/), unpacked into the work folder and brought
    to today's schema (as a first start does: the snapshot can be older than the code). -> path or None"""
    snap = work / "snapshot.db"
    if not snap.exists():
        if not snapshot.restore_if_missing(snap, snapshot_dir, log=lambda m: None):
            return None
        DB(snap).conn.close()
    return snap


def _seed_from_snapshot(db, snapshot_dir, work, tables):
    """Copy game data tables from the snapshot that ships in the repository (snapshot/)."""
    snap = _snapshot_db(snapshot_dir, work)
    if snap is None:
        return False
    con = db.conn
    with db.lock:
        con.execute("ATTACH DATABASE ? AS snap", (str(snap),))
        try:
            have = {r[0] for r in con.execute("SELECT name FROM snap.sqlite_master WHERE type='table'")}
            for t in tables:
                if t in have:
                    cols = [r[1] for r in con.execute(f"PRAGMA snap.table_info({t})")]
                    mine = {r[1] for r in con.execute(f"PRAGMA main.table_info({t})")}
                    cols = ",".join(c for c in cols if c in mine)
                    con.execute(f"INSERT OR IGNORE INTO main.{t} ({cols}) SELECT {cols} FROM snap.{t}")
        finally:
            con.execute("DETACH DATABASE snap")
    return True


class _Rows:
    """referenced_item_ids() reads from an object with .rows(): the repository's snapshot."""

    def __init__(self, path):
        self.con = sqlite3.connect(str(path))

    def rows(self, sql, params=()):
        return self.con.execute(sql, params)


def sync_static(db, client, work, snapshot_dir, deadline, houses, region, now):
    """Vendor prices for new items every day; every profession's recipes and the quest rewards weekly
    (as far as the time allows: the next day goes on)."""
    weekly = (db.kv_get("feed_static_at") or 0) < now - 7 * 86400
    if weekly:
        _seed_from_snapshot(db, snapshot_dir, work, ("quests",))
        try:
            staticdata.sync_professions(client, db)
            for p in staticdata.professions(db):
                if time.time() > deadline:
                    weekly = False
                    break
                staticdata.sync_recipes(client, db, p["id"])
            if time.time() < deadline:
                staticdata.sync_quest_rewards(client, db)
            else:
                weekly = False
        except ApiError as e:
            if e.status in (401, 403):
                raise
            log(f"game data: {e}")
            weekly = False
    ids = set(staticdata.vendor_item_ids())
    for h in houses:
        ids.update(auctions.house_item_ids(db, region, h))
    for r in staticdata.load_recipes(db, [p["id"] for p in staticdata.professions(db)]):
        ids.update(x for x in (r["crafted_item"], r["alliance_item"], r["horde_item"]) if x)
        ids.update(rid for rid, _q in r["reagents"])
    snap = _snapshot_db(snapshot_dir, work)
    if snap is not None:
        ids |= staticdata.referenced_item_ids(_Rows(snap))
    ids |= staticdata.referenced_item_ids(db)
    if time.time() < deadline:
        try:  # at most ITEMS_PER_RUN a day, so a run always ends in time (the rest come the next day)
            n = staticdata.sync_items(client, db, staticdata.missing_item_ids(db, ids)[:ITEMS_PER_RUN])
            if n:
                log(f"looked up {n} items")
            # what's left of the day's lookups: the item text older answers didn't keep (copies without
            # a key get it with the base's items)
            if time.time() < deadline and n < ITEMS_PER_RUN:
                staticdata.backfill_item_text(client, db, ids, limit=ITEMS_PER_RUN - n, log=log)
        except ApiError as e:
            if e.status in (401, 403):
                raise
            log(f"items: {e}")
    if weekly:
        db.kv_set("feed_static_at", int(now))
        log("game data refreshed (professions, recipes, quest rewards)")


# besides feed.BASE_KV: when the game data was last synced, and the marks that the database is at
# today's schema (without them, opening the next day's copy with DB() would start sales over)
COLLECTOR_KV = ("feed_static_at", "daily_sold_recounted")


def export_base(src, dest):
    """Only the allowlisted tables: the market and the game data. No profiles, settings or keys."""
    dest = Path(dest)
    dest.unlink(missing_ok=True)
    con = sqlite3.connect(str(dest))
    con.execute("ATTACH DATABASE ? AS src", (str(src),))
    con.execute(f"PRAGMA main.user_version={int(con.execute('PRAGMA src.user_version').fetchone()[0])}")
    sql = dict(con.execute("SELECT name, sql FROM src.sqlite_master WHERE type='table'").fetchall())
    for t in feed.MARKET_TABLES + tuple(feed.STATIC_TABLES) + ("kv",):
        con.execute(sql[t])
        if t == "kv":
            for pat in feed.BASE_KV + COLLECTOR_KV:
                con.execute("INSERT OR REPLACE INTO kv SELECT * FROM src.kv WHERE key LIKE ?", (pat,))
        else:
            con.execute(f"INSERT INTO main.{t} SELECT * FROM src.{t}")
    con.commit()
    con.execute("DETACH DATABASE src")
    con.execute("VACUUM")
    con.close()
    return dest


def base_start(now):
    """Where a base made now starts: the first midnight that stays within 7 days until the next run."""
    limit = now - feed.KEEP_HOURS * 3600 + PRUNE_MARGIN
    return -(-limit // 86400) * 86400


def base_due(assets, region, ruleset, now):
    """No base, or the newest would turn 7 days old before the next run (it is deleted this run)."""
    bases = _group(assets, "base", region, ruleset)
    return not bases or max(bases) - feed.BASE_DAYS * 86400 < now - feed.KEEP_HOURS * 3600 + PRUNE_MARGIN


def build_base(store, assets, region, ruleset, client, now, work, snapshot_dir, deadline):
    """The last base + the hours since, from the next midnight within 7 days on, plus the game data.
    Built from the last one (before it is deleted), so its first hour's sales are counted too."""
    houses = sorted(config.HOUSES[ruleset].values())
    start = base_start(now)
    day = start + feed.BASE_DAYS * 86400
    bases = _group(assets, "base", region, ruleset)
    path = work / f"base-{region}-{ruleset}.db"
    path.unlink(missing_ok=True)
    prev = max(bases) if bases else None
    if prev is not None:
        packed = store.fetch(bases[prev]["name"], work / bases[prev]["name"])
        feed._unxz(packed, path)
        packed.unlink()
    db = DB(path)
    if not db.scalar("SELECT COUNT(*) FROM items", default=0):
        _seed_from_snapshot(db, snapshot_dir, work, tuple(feed.STATIC_TABLES))
    hours = _group(assets, "ah", region, ruleset)
    replayed = 0
    for hour in sorted(hours):
        if hour + 3600 <= start:
            continue
        if time.time() > deadline - 60:  # a real hour takes about 4 s: a base made from scratch
            log("base: out of time; the next one replays the rest")  # can't finish in one run
            break
        last = {(h, f): db.scalar("SELECT MAX(ts) FROM snapshots WHERE region=? AND house_id=? AND feed=?",
                                  (region, h, f)) or 0 for h in houses for f in auctions.FEEDS}
        if all(v >= hour + 3600 for v in last.values()):
            continue
        name = feed.hour_name(region, ruleset, hour)
        p = store.fetch(name, work / name)
        _r, _rs, sections = feed.decode_hour(p.read_bytes())
        p.unlink()
        for house, f, ts, rows in sorted(sections, key=feed.section_order):
            if (house, f) in last and ts > last[(house, f)] and ts >= start:
                auctions.ingest(db, region, house, f, ts, rows)
                replayed += 1
    sync_static(db, client, work, snapshot_dir, deadline, houses, region, now)
    with db.tx():  # the market from `start` on: never 7 days old while this is the newest base
        for t in ("snapshots", "price_history", "sales"):
            db.x(f"DELETE FROM {t} WHERE ts<?", (start,))
        for t in ("price_daily", "survival"):
            db.x(f"DELETE FROM {t} WHERE day<?", (start,))
    db.conn.close()
    out = export_base(path, work / "base-export.db")
    name = feed.base_name(region, ruleset, day)
    packed = work / name
    with open(out, "rb") as f, open(packed, "wb") as w:
        comp = lzma.LZMACompressor(preset=6)
        for block in iter(lambda: f.read(4 << 20), b""):
            w.write(comp.compress(block))
        w.write(comp.flush())
    store.put(packed)
    log(f"{name}: {replayed} snapshots replayed, {out.stat().st_size / 1e6:.0f} MB, "
        f"{packed.stat().st_size / 1e6:.1f} MB packed")
    for d, a in bases.items():
        if d != day:
            store.delete(a["name"])
    for p in (path, out, packed):
        p.unlink(missing_ok=True)
    return name


# ---- a run ------------------------------------------------------------------------------------

def parse_rulesets(text):
    out = []
    for part in (text or "us:1").replace(",", " ").split():
        region, _, rs = part.partition(":")
        rs = int(rs)
        if region not in config.REGIONS or rs not in config.HOUSES:
            raise SystemExit(f"Unknown region or ruleset: {part}")
        out.append((region, rs))
    return out


def run(store, rulesets, now=None, work=None, base="auto", snapshot_dir=None, clients=None):
    """One collector run. -> {"uploaded": [...], "deleted": [...], "bases": [...]}"""
    started = time.time()
    now = int(now or time.time())
    deadline = started + RUN_BUDGET
    work = Path(work or tempfile.mkdtemp(prefix="wowgold-feed-"))
    work.mkdir(parents=True, exist_ok=True)
    clients = clients if clients is not None else {}
    out = {"uploaded": [], "deleted": [], "bases": []}
    try:
        store.ensure()
        assets = store.list()
        for region, rs in rulesets:
            client = clients.get(region) or clients.setdefault(region, make_client(region))
            out["uploaded"] += collect_hours(store, assets, region, rs, client, now, work)
        assets = store.list()
        for region, rs in rulesets:  # before the prune: a new base is built on the one it replaces
            if base == "force" or (base == "auto" and base_due(assets, region, rs, now)):
                if not _group(assets, "ah", region, rs):
                    continue
                out["bases"].append(build_base(store, assets, region, rs, clients[region], now, work,
                                               snapshot_dir or snapshot.SNAPSHOT_DIR, deadline))
        out["deleted"] = prune(store, store.list(), now)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Collect the shared prices")
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--out", help="a folder standing in for the release (a dry run)")
    where.add_argument("--gh", metavar="OWNER/REPO", help="publish to this repository's `feed` release")
    ap.add_argument("--rulesets", default=os.environ.get("FEED_RULESETS", "us:1"),
                    help='"region:ruleset" list, e.g. "us:1 us:2" (default: FEED_RULESETS or us:1)')
    ap.add_argument("--base", choices=("auto", "force", "skip"), default="auto",
                    help="the daily base: when due (auto), now (force) or not (skip)")
    ap.add_argument("--snapshot", help="the snapshot folder to take game data from (default: snapshot/)")
    ap.add_argument("--now", type=int, help=argparse.SUPPRESS)  # tests: a fixed clock
    args = ap.parse_args(argv)
    store = DirStore(args.out) if args.out else GhStore(args.gh)
    res = run(store, parse_rulesets(args.rulesets), now=args.now, base=args.base, snapshot_dir=args.snapshot)
    log(f"done: {len(res['uploaded'])} hour file(s) uploaded, {len(res['deleted'])} deleted, "
        f"{len(res['bases'])} base(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""The shared prices (wowgold/feed.py, tools/collect_feed.py, .github/workflows/feed.yml): the collector
against the fake Blizzard API, publishing into a folder that the fake GitHub serves as the `feed`
release; the app filling a new install, gaps and the newest hours from it; the installer; the workflow.

The fake release spans 7 days and 14 hours of simulated auctions ending two days ago (sales anchors
look at the clock: replayed data must be over a day old). The collector runs once the day before
(the first base) and once "today" at 10:10 UTC (the next base, built on the first, and the 7-day prune).
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import contextlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import sqlite3  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fake_blizzard  # noqa: E402
import fake_github  # noqa: E402
from wowgold import auctions, config, feed, staticdata, updater  # noqa: E402
from wowgold.blizzard import BlizzardClient  # noqa: E402
from wowgold.db import DB  # noqa: E402
import collect_feed as cf  # noqa: E402

REGION, RS = "us", 2
HOUSES = sorted(config.HOUSES[RS].values())          # 111, 114, 117
TRACKED = {REGION: {(RS, h) for h in HOUSES}}
DAY = (int(time.time()) // 86400 - 2) * 86400         # the collector's "today": two days ago (UTC)
NOW = DAY + 10 * 3600 + 600                           # its last run: 10:10
LAST = NOW - 360                                      # the newest snapshot: 10:04
FIRST = LAST - 182 * 3600                             # 7 days and 14 hours before it
NOW1 = DAY - 86400 + 2 * 3600 + 600                   # its first run: the day before, 02:10
SLOT = NOW + 180                                      # the app's check at :13
MARKET = ("snapshots", "sales", "price_daily", "survival", "price_history", "listings")
ORDER = {"snapshots": "region,house_id,feed,ts", "sales": "region,house_id,feed,item_key,ts",
         "price_daily": "region,house_id,item_key,day", "survival": "region,house_id,feed,bucket,day",
         "price_history": "region,house_id,item_key,ts", "listings": "region,house_id,feed,auction_id"}

S = {}


def market(db, since=0):
    """The market tables (no download times), from `since` on."""
    out = {}
    for t in MARKET:
        cols = [r[1] for r in db.q(f"PRAGMA table_info({t})") if r[1] != "fetched_at"]
        where = "" if t == "listings" else f"WHERE {'day' if t in ('price_daily', 'survival') else 'ts'}>=?"
        out[t] = [tuple(r) for r in db.q(f"SELECT {','.join(cols)} FROM {t} {where} ORDER BY {ORDER[t]}",
                                         () if t == "listings" else (since,))]
    return out


def ingest_files(db, names, skip=()):
    """Your own checks, straight: every hour file in `names` but those in `skip`, in order."""
    for name in sorted(names):
        if name in skip:
            continue
        for house, kind, ts, rows in feed.decode_hour((S["rel"] / name).read_bytes())[2]:
            auctions.ingest(db, REGION, house, kind, ts, rows)


def hour_files(folder=None):
    return sorted(p.name for p in (folder or S["rel"]).iterdir() if p.name.startswith("ah-"))


def name_at(ts):
    return feed.hour_name(REGION, RS, ts - ts % 3600)


def make_fake_snapshot(tmp):
    """A snapshot/ folder like the repository's: forever-db's quests (the collector asks the API for
    the ones without XP) and one old auction snapshot (the last fallback of a first start offline)."""
    db = DB(tmp / "snapsrc.db")
    with db.tx():
        db.many("INSERT INTO quests (id, name, level, min_level, xp) VALUES (?,?,?,?,?)",
                [(7001, "Bring the wool", 10, 5, 0), (7002, "Lost to time", 12, 8, 0)])
        db.x("INSERT INTO snapshots VALUES (?,?,?,?,?,?,?)", (REGION, 111, "commodities", FIRST - 30 * 86400, 0, 1, 0))
    out = tmp / "snapshot"
    from wowgold import snapshot
    snapshot.make(tmp / "snapsrc.db", out, version="test", log=lambda m: None, preset=0)
    return out


def setUpModule():
    S["saved"] = (config.API_BASE, config.OAUTH_URL, config.DATA_DIR, config.DB_PATH, config.CONFIG_PATH, feed.API,
                  updater.API, fake_blizzard.FakeHandler.sim)
    tmp = S["tmp"] = Path(tempfile.mkdtemp(prefix="wowgold-feed-"))
    srv, sim = fake_blizzard.start(FIRST - 3600, 200)
    S["blizzard"] = srv
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    config.API_BASE, config.OAUTH_URL = base, base + "/token"
    rel = S["rel"] = tmp / "release"
    rel.mkdir()
    S["snapshot"] = make_fake_snapshot(tmp)
    clients = {REGION: BlizzardClient("id", "secret", REGION)}
    store = cf.DirStore(rel)

    def direct(until):  # hours published by earlier runs (quicker than a collector run each)
        while sim.ts + 3600 <= until:
            sim.step()
            secs = [(h, f, sim.ts, auctions.parse_auctions(sim.auctions(h, f == "commodities")))
                    for h in HOUSES for f in auctions.FEEDS]
            (rel / name_at(sim.ts)).write_bytes(feed.encode_hour(REGION, RS, secs))

    t = time.time()
    with contextlib.redirect_stdout(io.StringIO()):
        direct(NOW1 - 360 - 3600)
        sim.step()
        S["run1"] = cf.run(store, [(REGION, RS)], now=NOW1, work=tmp / "w1", clients=clients, snapshot_dir=str(S["snapshot"]))
        direct(LAST - 3600)
        sim.step()
        assert sim.ts == LAST, (sim.ts, LAST)
        S["run2"] = cf.run(store, [(REGION, RS)], now=NOW, work=tmp / "w2", clients=clients, snapshot_dir=str(S["snapshot"]))
        S["requests"] = fake_blizzard.FakeHandler.requests
        S["run3"] = cf.run(store, [(REGION, RS)], now=NOW + 1200, work=tmp / "w3", clients=clients, snapshot_dir=str(S["snapshot"]))
        S["requests3"] = fake_blizzard.FakeHandler.requests - S["requests"]
    S["collect_s"] = time.time() - t
    S["github"], S["api"] = fake_github.start(rel)
    # your own checks of every published hour: what the shared prices must reproduce
    S["straight"] = DB(tmp / "straight.db")
    ingest_files(S["straight"], hour_files())


def tearDownModule():
    (config.API_BASE, config.OAUTH_URL, config.DATA_DIR, config.DB_PATH, config.CONFIG_PATH, feed.API,
     updater.API, fake_blizzard.FakeHandler.sim) = S["saved"]
    fake_github.Handler.offline = False
    for k in ("blizzard", "github"):
        if k in S:
            S[k].shutdown()
    shutil.rmtree(S["tmp"], ignore_errors=True)


def sync(db, tracked=TRACKED, **kw):
    kw.setdefault("bundled", False)
    kw.setdefault("folder", S["tmp"] / "download")
    return feed.sync(db, tracked, api=S["api"], now=kw.pop("now", SLOT), **kw)


class HourFiles(unittest.TestCase):
    def test_round_trip_is_lossless(self):
        rows = [(1000, 2589, "2589", 20, 13, "SHORT"), (1003, 2075, "2075:1702:6", 1, 990, "VERY_LONG"),
                (999, 82800, "82800::p:1", 1, 50000, "LONG"), (5000, 7, "odd-key", 3, 1, "WEIRD"),
                (5001, 8, "8", 1, 2, "")]
        secs = [(117, "commodities", 1_800_003_840, rows[:1]), (111, "items", 1_800_003_845, rows[1:]),
                (111, "commodities", 1_800_003_850, [])]
        data = feed.encode_hour("us", 1, secs)
        region, ruleset, back = feed.decode_hour(data)
        self.assertEqual((region, ruleset), ("us", 1))
        self.assertEqual(back, sorted(secs, key=feed.section_order))  # houses in order, items first
        self.assertEqual([s["rows"] for s in feed.read_toc(data)[2]], [4, 0, 1])
        for bad in (b"junk", data[:len(data) // 2], feed.encode_hour("us", 1, [])[:-4] + b"\0\0\0\0"):
            with self.assertRaises(feed.FeedError):
                feed.decode_hour(bad)

    def test_names(self):
        self.assertEqual(feed.hour_name("us", 1, 1_800_000_000), "ah-us-r1-2027011508.tsv.xz")
        self.assertEqual(feed.parse("ah-us-r1-2027011508.tsv.xz"), ("ah", "us", 1, 1_800_000_000 - 1_800_000_000 % 3600))
        self.assertEqual(feed.parse(feed.base_name("eu", 15, DAY)), ("base", "eu", 15, DAY))
        for bad in ("ah-us-r1-2027011508.tsv", "base-us-r1-2027011508.db.xz", "../ah-us-r1-2027011508.tsv.xz", None):
            self.assertIsNone(feed.parse(bad))

    def test_ingest_never_diffs_against_another_hours_listings(self):
        """Hours come from your checks and from the feed: when the newest snapshot row isn't the one
        the stored listings belong to, the next hour starts fresh (no invented sales), and last hour's
        vanished lots go with it."""
        db = DB(S["tmp"] / "mix.db")
        names = hour_files()[-6:]
        secs = [feed.decode_hour((S["rel"] / n).read_bytes())[2] for n in names]
        c = (111, "commodities")
        hour = [{(h, f): (ts, rows) for h, f, ts, rows in s} for s in secs]
        auctions.ingest(db, REGION, *c, *hour[0][c])
        auctions.ingest(db, REGION, *c, *hour[1][c])
        self.assertTrue(db.kv_get(f"vanished:{REGION}:111:commodities") is not None)
        # a snapshot row arrives without its listings (as a merge would): the next hour can't diff
        db.x("INSERT INTO snapshots VALUES (?,?,?,?,?,?,?)", (REGION, *c, hour[2][c][0], 0, 1, 0))
        auctions.ingest(db, REGION, *c, *hour[3][c])
        self.assertEqual(db.scalar("SELECT coverage FROM snapshots WHERE house_id=111 AND feed='commodities' AND ts=?",
                                   (hour[3][c][0],)), 0)
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM sales WHERE ts=?", (hour[3][c][0],)), 0)
        self.assertIsNone(db.kv_get(f"vanished:{REGION}:111:commodities"))
        auctions.ingest(db, REGION, *c, *hour[4][c])  # and the hour after diffs again
        self.assertEqual(db.scalar("SELECT coverage FROM snapshots WHERE house_id=111 AND feed='commodities' AND ts=?",
                                   (hour[4][c][0],)), 3600)


    def test_snapshots_never_carry_this_copys_shared_state(self):
        from wowgold import snapshot
        db = DB(S["tmp"] / "kv.db")
        feed.set_enabled(db, False)
        db.kv_set(feed.K_STATE, {"ok_at": 1})
        db.kv_set("listings_ts:us:111:items", 5)
        snapshot.make(S["tmp"] / "kv.db", S["tmp"] / "kv-snap", log=lambda m: None, preset=0)
        snapshot.restore_if_missing(S["tmp"] / "kv-restored.db", S["tmp"] / "kv-snap", log=lambda m: None)
        con = sqlite3.connect(str(S["tmp"] / "kv-restored.db"))
        try:
            self.assertEqual([r[0] for r in con.execute("SELECT key FROM kv WHERE key LIKE 'shared:%'")], [])
            self.assertEqual(con.execute("SELECT value FROM kv WHERE key='listings_ts:us:111:items'").fetchone(), ("5",))
        finally:
            con.close()


class Collector(unittest.TestCase):
    def test_runs_publish_new_hours_and_one_base(self):
        self.assertEqual(S["run1"]["uploaded"], [name_at(NOW1)])
        self.assertEqual(S["run1"]["bases"], [feed.base_name(REGION, RS, DAY - 86400)])
        self.assertEqual(S["run2"]["uploaded"], [name_at(NOW)])
        self.assertEqual(S["run2"]["bases"], [feed.base_name(REGION, RS, DAY)])
        names = sorted(p.name for p in S["rel"].iterdir())
        self.assertEqual([n for n in names if n.startswith("base-")], [feed.base_name(REGION, RS, DAY)])  # keep 1
        self.assertFalse([n for n in names if not feed.parse(n)])  # nothing half-written left behind
        for n in hour_files():
            toc = feed.read_toc((S["rel"] / n).read_bytes())
            hour = feed.parse(n)[3]
            self.assertEqual(toc[:2], (REGION, RS))
            self.assertEqual(sorted((s["house"], s["feed"]) for s in toc[2]),
                             sorted((h, f) for h in HOUSES for f in auctions.FEEDS), n)
            self.assertTrue(all(hour <= s["ts"] < hour + 3600 for s in toc[2]), n)

    def test_nothing_new_downloads_nothing(self):
        """If-Modified-Since: a run with no new snapshot gets 304s and uploads nothing."""
        self.assertEqual(S["run3"]["uploaded"], [])
        self.assertEqual(S["run3"]["bases"], [])
        self.assertLessEqual(S["requests3"], 2 * len(HOUSES) + 2)  # one 304 per feed (and maybe a token)

    def test_github_never_holds_more_than_7_days(self):
        for n in sorted(p.name for p in S["rel"].iterdir()):
            kind, _r, _rs, ts = feed.parse(n)
            start = ts if kind == "ah" else ts - feed.BASE_DAYS * 86400
            self.assertGreaterEqual(start, NOW + 1200 - 7 * 86400, n)
            # ...and still not 7 days old at the next run
            self.assertGreaterEqual(start, NOW + 1200 + 1200 - 7 * 86400, n)
        self.assertTrue(S["run2"]["deleted"])
        self.assertEqual(len(hour_files()), 168)

    def test_base_holds_only_the_market_and_game_data(self):
        raw = S["tmp"] / "base-check.db"
        feed._unxz(S["rel"] / feed.base_name(REGION, RS, DAY), raw)
        con = sqlite3.connect(str(raw))
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(tables, set(feed.MARKET_TABLES) | set(feed.STATIC_TABLES) | {"kv"})
            for (key,) in con.execute("SELECT key FROM kv"):
                self.assertTrue(re.match(r"(listings_ts|vanished):|quest_api_at$|feed_static_at$|daily_sold_recounted$", key), key)
            # the schema version goes along: the next day's base opens it without starting sales over
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0],
                             S["straight"].conn.execute("PRAGMA user_version").fetchone()[0])
            self.assertEqual(con.execute("SELECT COUNT(*) FROM snapshots WHERE coverage=0").fetchone()[0], 0)
            lo = con.execute("SELECT MIN(ts) FROM snapshots").fetchone()[0]
            self.assertGreaterEqual(lo, DAY - feed.BASE_DAYS * 86400)
            self.assertLess(lo, DAY - feed.BASE_DAYS * 86400 + 3600)
            self.assertEqual(con.execute("SELECT MAX(ts) FROM snapshots").fetchone()[0], LAST)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM professions").fetchone()[0], len(fake_blizzard.PROFESSIONS))
            self.assertGreater(con.execute("SELECT COUNT(*) FROM recipes").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT found, xp, money FROM quest_api WHERE quest_id=7001").fetchone(), (1, 1250, 900))
            self.assertEqual(con.execute("SELECT found FROM quest_api WHERE quest_id=7002").fetchone(), (0,))
            self.assertGreater(con.execute("SELECT COUNT(*) FROM items WHERE sell_price>0").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM snapshots WHERE ts<?", (FIRST,)).fetchone()[0], 0)
        finally:
            con.close()
            raw.unlink()

    def test_the_release_is_a_prerelease_never_latest(self):
        calls = []
        store = cf.GhStore("owner/repo")

        def run(*args, check=True):
            calls.append(args)
            return subprocess.CompletedProcess(args, 1 if args[1] == "view" else 0, "", "")
        with mock.patch.object(store, "_run", run):
            store.ensure()
        create = next(c for c in calls if c[:2] == ("release", "create"))
        self.assertIn("--prerelease", create)
        self.assertIn("--latest=false", create)
        self.assertIn("Blizzard", cf.RELEASE_NOTES)
        # the updater's "latest release" never returns a prerelease (GitHub's rule, and the fake's)
        updater.API = S["api"].split("/repos/")[0]
        self.assertEqual(updater.latest()["version"], "1.11.0")

    def test_access_token_is_masked_only_on_github_actions(self):
        c = cf.MaskedClient("id", "secret", "us")
        with mock.patch.object(BlizzardClient, "token", return_value="tok-123"):
            for env, want in (({"GITHUB_ACTIONS": "true"}, "::add-mask::tok-123\n"), ({"GITHUB_ACTIONS": ""}, "")):
                c._masked = None
                out = io.StringIO()
                with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
                    c.token()
                    c.token()  # once per token
                self.assertEqual(out.getvalue(), want)
        with mock.patch.dict(os.environ, {"BLIZZARD_CLIENT_ID": "", "BLIZZARD_CLIENT_SECRET": ""}):
            with self.assertRaises(SystemExit):
                cf.make_client("us")

    def test_an_older_snapshot_is_brought_to_todays_schema_first(self):
        # the repository's snapshot/ can predate a column the code reads (the first real run met
        # recipe_meta without teach_items): the collector reads it as a first start would, migrated
        tmp = Path(tempfile.mkdtemp(dir=S["tmp"]))
        db = DB(tmp / "old.db")
        with db.tx():
            db.x("INSERT INTO quests (id, name, level, min_level, xp) VALUES (7001, 'Bring the wool', 10, 5, 0)")
        db.conn.execute("ALTER TABLE recipe_meta DROP COLUMN teach_items")
        db.conn.commit()
        db.conn.close()
        from wowgold import snapshot
        snapshot.make(tmp / "old.db", tmp / "snapshot", version="old", log=lambda m: None, preset=0)
        work = tmp / "work"
        work.mkdir()
        raw = tmp / "raw.db"  # as it ships: reading it unmigrated is what failed
        snapshot.restore_if_missing(raw, str(tmp / "snapshot"), log=lambda m: None)
        with self.assertRaises(sqlite3.OperationalError):
            staticdata.referenced_item_ids(cf._Rows(raw))
        snap = cf._snapshot_db(str(tmp / "snapshot"), work)
        self.assertIsNotNone(snap)
        self.assertIsInstance(staticdata.referenced_item_ids(cf._Rows(snap)), set)
        target = DB(tmp / "target.db")
        self.assertTrue(cf._seed_from_snapshot(target, str(tmp / "snapshot"), work, ("quests",)))
        self.assertEqual(target.scalar("SELECT COUNT(*) FROM quests"), 1)
        target.conn.close()

    def test_workflow(self):
        text = (ROOT / ".github" / "workflows" / "feed.yml").read_text()
        self.assertIn('cron: "9,29,49 * * * *"', text)
        self.assertIn("workflow_dispatch:", text)
        for bad in ("pull_request", "set -x", "echo", "secrets.GITHUB_TOKEN", "actions/cache"):
            self.assertNotIn(bad, text)
        self.assertRegex(text, r"permissions:\n  contents: write")
        self.assertRegex(text, r"concurrency:\n  group: feed\n  cancel-in-progress: false")
        self.assertIn("timeout-minutes: 10", text)
        self.assertIn("persist-credentials: false", text)
        # the key only through GitHub's secrets, into the environment, never on a command line
        self.assertEqual(sorted(re.findall(r"\$\{\{\s*secrets\.(\w+)\s*\}\}", text)),
                         ["BLIZZARD_CLIENT_ID", "BLIZZARD_CLIENT_SECRET"])
        for line in text.splitlines():
            if "secrets." in line:
                self.assertRegex(line.strip(), r"^BLIZZARD_CLIENT_(ID|SECRET): \$\{\{ secrets\.BLIZZARD_CLIENT_\1 \}\}$")
        self.assertIn('run: python3 tools/collect_feed.py --gh "$GITHUB_REPOSITORY"', text)
        # GitHub pauses schedules after 60 days without commits: each scheduled run switches it on again,
        # in a step that never sees the Blizzard key
        keep = text[text.index("- name: Keep the schedule on"):text.index("\n  next:")]
        self.assertIn("actions: write", text)
        self.assertIn('actions/workflows/feed.yml/enable', keep)
        self.assertNotIn("secrets.", keep)
        # GitHub's scheduler may never fire: each run starts the next after the feed-wait environment's wait
        # timer, without making a deployment, and never sees the Blizzard key
        nxt = text[text.index("\n  next:"):]
        self.assertIn("needs: collect", nxt)
        self.assertIn("vars.FEED_CHAIN != 'off'", nxt)
        self.assertRegex(nxt, r"environment:\n      name: feed-wait\n      deployment: false")
        self.assertIn("run: python3 tools/feed_next.py", nxt)
        self.assertNotIn("secrets.", nxt)


class Client(unittest.TestCase):
    def setUp(self):
        fake_github.Handler.offline = False
        fake_github.Handler.folder = S["rel"]
        fake_github.reset_log()

    def test_new_install_gets_exactly_the_past_7_days(self):
        db = DB(S["tmp"] / "fresh.db")
        t = time.time()
        added = sync(db)
        took = time.time() - t
        hours = {feed.parse(n)[3] for n in hour_files()}
        got = {r[0] - r[0] % 3600 for r in db.q("SELECT DISTINCT ts FROM snapshots")}
        self.assertEqual(got, hours)  # every hour on GitHub, nothing older
        self.assertGreaterEqual(min(got), NOW - 7 * 86400)
        self.assertEqual(added, len(hours) * len(HOUSES) * 2)
        # the base, then only the hours from before it starts (and its first: a house may publish late in it)
        downloads = fake_github.downloads()
        self.assertEqual(downloads[0], feed.base_name(REGION, RS, DAY))
        early = [n for n in hour_files() if feed.parse(n)[3] <= DAY - feed.BASE_DAYS * 86400]
        self.assertEqual(sorted(downloads[1:]), early)
        self.assertEqual(len(fake_github.api_calls()), 1)
        # the same market as your own checks of every hour
        a, b = market(S["straight"]), market(db)
        for t_ in MARKET:
            self.assertEqual(a[t_], b[t_], t_)
        st = feed.status(db, {"region": REGION, "ruleset": RS}, now=SLOT)
        self.assertEqual((st["on"], st["covered"], st["newest"], st["error"]), (True, True, LAST, None))
        self.assertEqual(st["covers"], [[REGION, RS]])
        # the game data came with it: every profession's recipes and the quest rewards
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM professions"), len(fake_blizzard.PROFESSIONS))
        base_recipes = self._base_count("recipes")
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM recipes"), base_recipes)
        self.assertEqual(tuple(db.q("SELECT found, xp FROM quest_api WHERE quest_id=7001")[0]), (1, 1250))
        self.assertIsNotNone(db.kv_get("quest_api_at"))
        S["fresh_s"] = took
        # a second check with nothing new: one listing call, no downloads
        fake_github.reset_log()
        self.assertEqual(sync(db, now=SLOT + 1200), 0)
        self.assertEqual(fake_github.downloads(), [])
        self.assertEqual(len(fake_github.api_calls()), 1)

    def _base_count(self, table):
        raw = S["tmp"] / f"base-{table}.db"
        feed._unxz(S["rel"] / feed.base_name(REGION, RS, DAY), raw)
        con = sqlite3.connect(str(raw))
        try:
            return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            con.close()
            raw.unlink()

    def test_a_gap_in_the_middle_is_filled_as_if_you_had_checked(self):
        """Your own checks with the PC off for 4 hours one morning: the next check fills them, and
        sales, daily candles and survival come out as if you had never missed them."""
        names = hour_files()
        hole = [name_at(DAY - 86400 + h * 3600) for h in range(5, 9)]
        db = DB(S["tmp"] / "gap.db")
        ingest_files(db, names, skip=hole)
        self.assertNotEqual(market(db)["sales"], market(S["straight"])["sales"])
        fake_github.reset_log()
        added = sync(db, has_key=True)
        self.assertEqual(added, (len(names) - names.index(name_at(DAY - 86400))) * len(HOUSES) * 2)  # that day on
        downloads = fake_github.downloads()
        self.assertNotIn(feed.base_name(REGION, RS, DAY), downloads)  # not a new install: hours only
        self.assertEqual(len(downloads), len(set(downloads)))           # each file once
        self.assertTrue(set(hole) <= set(downloads))
        self.assertTrue(all(n >= name_at(DAY - 86400 - 3600) for n in downloads))  # from the hole's day on
        a, b = market(S["straight"]), market(db)
        for t_ in MARKET:
            self.assertEqual(a[t_], b[t_], t_)
        self.assertNoDuplicateHours(db)
        fake_github.reset_log()  # covered now: nothing to download
        self.assertEqual(sync(db, has_key=True, now=SLOT + 1200), 0)
        self.assertEqual(fake_github.downloads(), [])

    def assertNoDuplicateHours(self, db):
        for h, f, n, hours in db.q("SELECT house_id, feed, COUNT(*), COUNT(DISTINCT ts / 3600) FROM snapshots "
                                   "GROUP BY 1, 2"):
            self.assertEqual(n, hours, (h, f))

    def test_your_newer_hours_are_appended_and_a_covered_copy_downloads_nothing(self):
        """A keyed copy that was off for the last 5 hours: only those hours are downloaded."""
        names = hour_files()
        db = DB(S["tmp"] / "behind.db")
        ingest_files(db, names[:-5])
        fake_github.reset_log()
        self.assertEqual(sync(db, has_key=True), 5 * len(HOUSES) * 2)
        self.assertEqual(sorted(fake_github.downloads()), names[-5:])
        a, b = market(S["straight"]), market(db)
        for t_ in MARKET:
            self.assertEqual(a[t_], b[t_], t_)
        fake_github.reset_log()
        self.assertEqual(sync(db, has_key=True), 0)
        self.assertEqual(fake_github.downloads(), [])
        self.assertEqual(len(fake_github.api_calls()), 1)

    def test_hours_only_you_have_keep_their_prices(self):
        """The feed missed one house's hour that your own check got: a gap filled the same day keeps it."""
        rel2 = S["tmp"] / "release-missing"
        if rel2.exists():
            shutil.rmtree(rel2)
        shutil.copytree(S["rel"], rel2)
        mine = name_at(DAY - 86400 + 12 * 3600)
        region, rs, secs = feed.decode_hour((rel2 / mine).read_bytes())
        own = next(s for s in secs if s[:2] == (111, "items"))
        (rel2 / mine).write_bytes(feed.encode_hour(region, rs, [s for s in secs if s[:2] != (111, "items")]))
        fake_github.Handler.folder = rel2
        names = hour_files()
        hole = [name_at(DAY - 86400 + h * 3600) for h in (3, 4)]
        db = DB(S["tmp"] / "own.db")
        ingest_files(db, names, skip=hole)
        before = [tuple(r) for r in db.q("SELECT * FROM price_history WHERE house_id=111 AND ts=?", (own[2],))]
        self.assertTrue(before)
        sync(db, has_key=True)
        self.assertEqual(db.scalar("SELECT coverage FROM snapshots WHERE house_id=111 AND feed='items' AND ts=?", (own[2],)), 0)
        self.assertEqual([tuple(r) for r in db.q("SELECT * FROM price_history WHERE house_id=111 AND ts=?", (own[2],))], before)
        for n in hole:
            self.assertTrue(db.scalar("SELECT COUNT(*) FROM snapshots WHERE ts>=? AND ts<?",
                                      (feed.parse(n)[3], feed.parse(n)[3] + 3600)))
        self.assertNoDuplicateHours(db)
        fake_github.reset_log()
        self.assertEqual(sync(db, has_key=True, now=SLOT + 1200), 0)
        self.assertEqual(fake_github.downloads(), [])

    def test_game_data_merges_only_when_newer(self):
        """A keyed copy's own fresher downloads win; older rows and rows it lacks come from the base."""
        raw = S["tmp"] / "static.db"
        feed._unxz(S["rel"] / feed.base_name(REGION, RS, DAY), raw)
        con = sqlite3.connect(str(raw))
        (r1, n1), (r2, _n2) = con.execute("SELECT id, name FROM recipes ORDER BY id LIMIT 2").fetchall()
        missing = con.execute("SELECT id FROM items WHERE source='missing' LIMIT 1").fetchone()
        con.close()
        db = DB(S["tmp"] / "keyed-static.db")
        future = int(time.time()) + 10 ** 6
        with db.tx():
            db.x("INSERT INTO recipes (id, name, fetched_at) VALUES (?,?,?)", (r1, "Mine, newer", future))
            db.x("INSERT INTO recipes (id, name, fetched_at) VALUES (?,?,?)", (r2, "Mine, older", 1))
            if missing:
                db.x("INSERT INTO items (id, name, sell_price, source, fetched_at) VALUES (?,?,?,?,?)",
                     (missing[0], "Known here", 5, "api", 1))
        self.assertGreater(feed.merge_static(db, raw), 0)
        self.assertEqual(db.scalar("SELECT name FROM recipes WHERE id=?", (r1,)), "Mine, newer")
        self.assertNotEqual(db.scalar("SELECT name FROM recipes WHERE id=?", (r2,)), "Mine, older")
        if missing:
            self.assertEqual(db.scalar("SELECT name FROM items WHERE id=?", (missing[0],)), "Known here")
        self.assertEqual(feed.merge_static(db, raw), 0)  # nothing newer the second time
        self.assertNotEqual(n1, "Mine, newer")
        raw.unlink()

    def test_offline_new_install_uses_the_copy_that_came_with_the_app(self):
        bundle = S["tmp"] / "bundle"
        bundle.mkdir(exist_ok=True)
        shutil.copy(S["rel"] / feed.base_name(REGION, RS, DAY), bundle)
        fake_github.Handler.offline = True
        try:
            db = DB(S["tmp"] / "offline.db")
            self.assertEqual(sync(db, bundled=False), 0)  # nothing, and no exception
            self.assertTrue(feed.status(db)["error"])
            added = sync(db, None, bundled=bundle)
            self.assertGreater(added, 0)
            self.assertEqual(db.scalar("SELECT MIN(ts) FROM snapshots") - DAY, -feed.BASE_DAYS * 86400 + 240)
            self.assertGreater(db.scalar("SELECT COUNT(*) FROM recipes"), 0)
            # no bundled base either (a git checkout): the older snapshot/ copy
            db2 = DB(S["tmp"] / "offline2.db")
            with mock.patch.dict(os.environ, {"WOWGOLD_SNAPSHOT_DIR": str(S["snapshot"])}):
                self.assertEqual(sync(db2, None, bundled=S["tmp"] / "no-bundle"), 1)
            self.assertEqual(db2.scalar("SELECT COUNT(*) FROM quests"), 2)
        finally:
            fake_github.Handler.offline = False
        # online again: nothing to add (that copy was today's); the part-day before it isn't refilled
        # (a rebuild there would start without the hour before it)
        fake_github.reset_log()
        self.assertEqual(sync(db), 0)
        self.assertEqual(fake_github.downloads(), [])
        self.assertEqual({r[0] - r[0] % 3600 for r in db.q("SELECT DISTINCT ts FROM snapshots")},
                         {feed.parse(n)[3] for n in hour_files() if feed.parse(n)[3] >= DAY - feed.BASE_DAYS * 86400})


class AppWithoutKey(unittest.TestCase):
    """A new install with no API key: the shared prices are its only source, and Blizzard is never asked."""

    @classmethod
    def setUpClass(cls):
        from wowgold.app import App
        fake_github.Handler.offline = False
        fake_github.Handler.folder = S["rel"]
        data = S["tmp"] / "appdata"
        data.mkdir()
        config.DATA_DIR, config.DB_PATH, config.CONFIG_PATH = data, data / "wowgold.db", data / "config.json"
        feed.API = S["api"]
        cls.app = App()
        before = fake_blizzard.FakeHandler.requests
        fake_github.reset_log()
        cls.app.refresh()
        cls.blizzard_requests = fake_blizzard.FakeHandler.requests - before

    def test_prices_without_a_key(self):
        app = self.app
        self.assertEqual(self.blizzard_requests, 0)
        self.assertGreater(app.db.scalar("SELECT COUNT(*) FROM snapshots"), 0)
        p = app.profile("local")
        self.assertEqual((p["region"], p["ruleset"]), (REGION, RS))
        st = app.status("local")
        self.assertFalse(st["has_credentials"])
        self.assertEqual((st["feed"]["on"], st["feed"]["covered"], st["feed"]["newest"]), (True, True, LAST))
        self.assertEqual(app.provenance(p)["shared"], LAST)  # the addon's "Shared prices: last hour"
        self.assertGreaterEqual(app.db.kv_get("last_refresh"), int(time.time()) - 600)
        self.assertGreater(app.db.scalar("SELECT COUNT(*) FROM recipes"), 0)

    def test_switched_off_asks_nothing(self):
        app = self.app
        feed.set_enabled(app.db, False)
        try:
            fake_github.reset_log()
            self.assertEqual(app.sync_feed(), 0)
            self.assertEqual(fake_github.api_calls(), [])
            self.assertFalse(app.status("local")["feed"]["on"])
            self.assertIsNone(app.provenance(app.profile("local"))["shared"])
        finally:
            feed.set_enabled(app.db, True)

    def test_settings_switch_is_pc_only(self):
        from wowgold import remote
        self.assertIn(("POST", "/api/feed"), remote.PC_ONLY)


@unittest.skipIf(sys.platform == "win32", "Linux layout")
class Installer(unittest.TestCase):
    def test_new_install_downloads_the_past_7_days(self):
        fake_github.Handler.offline = False
        fake_github.Handler.folder = S["rel"]
        home = S["tmp"] / "home"
        data = S["tmp"] / "install-data"
        env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "WOWGOLD_TESTING": "1", "WOWGOLD_FEED_API": S["api"],
               "WOWGOLD_DATA_DIR": str(data), "WOWGOLD_SERVICE_NAME": "wowgold-installer-test",
               "WOWGOLD_WOW_DIR": str(home / "none")}
        r = subprocess.run([sys.executable, str(ROOT / "installer" / "install.py"), "--yes", "--no-start", "--no-addon"],
                           env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Downloading the past 7 days of prices", r.stdout)
        self.assertIn("Prices downloaded", r.stdout)
        db = DB(data / "wowgold.db")
        self.assertEqual({row[0] - row[0] % 3600 for row in db.q("SELECT DISTINCT ts FROM snapshots")},
                         {feed.parse(n)[3] for n in hour_files()})


if __name__ == "__main__":
    unittest.main()

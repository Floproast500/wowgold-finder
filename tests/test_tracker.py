"""Build plan K: your play sessions (K1) and your auctions away from the auction house (K2), from
the in-game addon's saved data."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from wowgold import alerts, config, tracker
from wowgold.db import DB

H = 3600
NOW = int(time.time())
HORDE, ALLIANCE, BW = 113, 110, 116  # PvP houses
P = config.validate_profile({"region": "us", "ruleset": 1, "faction": "horde"})


def session(start, active, gold, xp=0, **more):
    return dict({"start": start, "stop": start + active + 60, "active": active, "afk": 0, "gold": gold, "xp": xp,
                 "bags": 0, "by": {"loot": gold}, "level0": 20, "level": 20}, **more)


class Sessions(unittest.TestCase):
    def setUp(self):
        self.db = DB(Path(tempfile.mkdtemp()) / "t.db")

    def test_import_and_track_record(self):
        """The addon's finished sessions and the one going on come in; the track record is the last
        week's gold and XP an hour; importing again doesn't count anything twice."""
        old = session(NOW - 30 * 86400, 3600, 999999)                 # a month ago: not in the week
        done = [session(NOW - 2 * 86400, 3600, 50000, 6000), session(NOW - 86400, 1800, 10000, 3000)]
        cur = {"start": NOW - 1200, "active": 1200, "afk": 300, "gold": 20000, "xp": 3000, "bags": 500,
               "by": {"loot": 15000, "vendor": 7000, "transfer": 90000, "bogus": 1}, "last": NOW, "level0": 20, "level": 21}
        chars = {"Brumboldt-Doomlet": {"sessions": [old] + done, "session": cur}}
        self.assertEqual(tracker.import_sessions(self.db, "local", chars), 4)
        self.assertEqual(tracker.import_sessions(self.db, "local", chars), 4)  # again: replaced, not added
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM sessions"), 4)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM sessions WHERE open=1"), 1)
        src = json.loads(self.db.scalar("SELECT sources FROM sessions WHERE open=1"))
        self.assertEqual(src, {"loot": 15000, "vendor": 7000, "transfer": 90000})  # unknown kinds left out
        r = tracker.recent(self.db, "local", NOW)
        self.assertEqual((r["n"], r["days"], r["minutes"]), (3, 7, 110.0))
        self.assertEqual((r["gold"], r["xp"]), (80000, 12000))
        self.assertEqual(r["gold_h"], round(80000 * 3600 / 6600))
        self.assertEqual(r["xp_h"], round(12000 * 3600 / 6600))
        self.assertEqual(r["sessions"][0]["gold"], 20000)  # the newest first
        # the session going on ends: the next import has it finished, the new one open
        cur2 = dict(cur, stop=NOW + 60)
        tracker.import_sessions(self.db, "local", {"Brumboldt-Doomlet": {"sessions": [old] + done + [cur2],
                                                                         "session": session(NOW + 2000, 60, 0)}})
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM sessions"), 5)
        self.assertEqual(self.db.scalar("SELECT start FROM sessions WHERE open=1"), NOW + 2000)
        # nothing played yet: no track record
        self.assertIsNone(tracker.recent(self.db, "nobody", NOW))

    def test_lua_tables_with_number_keys(self):
        """Saved data read as tables with number keys works like lists."""
        chars = {"A-B": {"sessions": {1: session(NOW - 7200, 3600, 100), 2: session(NOW - 3000, 600, 200)}}}
        self.assertEqual(tracker.import_sessions(self.db, "local", chars), 2)


def snapshot(db, ts, house=HORDE, feeds=("items", "commodities")):
    for feed in feeds:
        db.x("INSERT INTO snapshots(region, house_id, feed, ts, fetched_at, n_auctions, coverage) VALUES ('us', ?, ?, ?, ?, 1, 3600)",
             (house, feed, ts, ts))


def listings(db, rows, house=HORDE, feed="commodities"):
    """rows: (auction id, item, quantity, unit price); the newest listings replace the last ones."""
    db.x("DELETE FROM listings WHERE region='us' AND house_id=? AND feed=?", (house, feed))
    db.many("INSERT INTO listings(region, house_id, feed, auction_id, item_id, item_key, quantity, unit_price, time_left) "
            "VALUES ('us', ?, ?, ?, ?, ?, ?, ?, 'LONG')", [(house, feed, a, i, str(i), q, u) for a, i, q, u in rows])


def post(aid, item, qty, price, ts, hours=24, **more):
    return dict({"id": aid, "item": item, "qty": qty, "price": price, "ts": ts, "ends": ts + hours * H, "house": "home",
                 "char": "Brumboldt-Doomlet", "faction": "Horde"}, **more)


class Auctions(unittest.TestCase):
    def setUp(self):
        self.db = DB(Path(tempfile.mkdtemp()) / "t.db")
        self.db.x("INSERT INTO items(id, name) VALUES (2770, 'Copper Ore'), (2589, 'Linen Cloth')")

    def status(self, aid):
        return self.db.scalar("SELECT status FROM my_auctions WHERE auction_id=?", (aid,))

    def alerts(self):
        return [r[0] for r in self.db.q("SELECT text FROM alert_events WHERE user='local' ORDER BY id")]

    def test_undercut_and_gone_away_from_the_auction_house(self):
        """Each hourly snapshot: your auction still listed with cheaper units ahead is undercut (one
        alert); gone before it ends is sold or cancelled (one alert); gone at its end ran out
        (no alert); too new for the snapshot waits; other houses are their own."""
        t0 = NOW - 10 * H
        saved = {"chars": {"Brumboldt-Doomlet": {"faction": "Horde"}, "Alty-Doomlet": {"faction": "Alliance"}},
                 "posts": [post(1001, 2770, 20, 500, t0), post(1002, 2589, 5, 300, t0, hours=2),
                           post(1003, 2770, 10, 450, t0, house="blackwater"),
                           post(1004, 2589, 1, 90, t0, char="Alty-Doomlet", faction=None),
                           post(1005, 2770, 5, 480, NOW - 60),  # posted a minute ago
                           {"id": "x"}, {"id": 1006, "item": 2770, "qty": 0, "price": 5}]}  # nonsense: skipped
        self.assertEqual(tracker.import_posts(self.db, "local", P, saved), 5)
        houses = dict(self.db.q("SELECT auction_id, house_id FROM my_auctions"))
        self.assertEqual(houses, {1001: HORDE, 1002: HORDE, 1003: BW, 1004: ALLIANCE, 1005: HORDE})
        # an hour after posting: 1001 has 30 units cheaper ahead of it (others'; 1005 is yours)
        snapshot(self.db, t0 + H)
        listings(self.db, [(1001, 2770, 20, 500), (1005, 2770, 5, 480), (7001, 2770, 30, 400), (7002, 2770, 50, 600),
                           (1002, 2589, 5, 300), (7003, 2589, 9, 310)])
        fired = tracker.check_auctions(self.db, "local", NOW)
        self.assertEqual(fired, ["Copper Ore x20: undercut, 30 cheaper (lowest 4s)"])
        self.assertEqual((self.status(1001), self.status(1002), self.status(1005)), ("undercut", "listed", "new"))
        self.assertEqual(self.db.one("SELECT ahead, lowest FROM my_auctions WHERE auction_id=1001")[:], (30, 400))
        self.assertEqual(self.status(1003), "new")  # Blackwater: no snapshot of it yet
        row = self.db.one("SELECT house_id, item_key, seen FROM alert_events")
        self.assertEqual(tuple(row), (HORDE, "2770", 0))
        # the next snapshot, same listings: no second alert
        self.assertEqual(tracker.check_auctions(self.db, "local", NOW), [])
        # later: 1001 left early (sold or cancelled), 1002 ran out at its end
        snapshot(self.db, t0 + 3 * H)
        listings(self.db, [(1005, 2770, 5, 480), (7002, 2770, 50, 600)])
        fired = tracker.check_auctions(self.db, "local", NOW)
        self.assertEqual(fired, ["Copper Ore x20: gone from the auction house before it ended (sold or cancelled)"])
        self.assertEqual((self.status(1001), self.status(1002), self.status(1005)), ("gone", "ended", "new"))
        # a snapshot after the newest post: it's listed (and it's the cheapest)
        snapshot(self.db, NOW + H)
        self.assertEqual(tracker.check_auctions(self.db, "local", NOW), [])
        self.assertEqual(self.status(1005), "listed")
        self.assertEqual(len(self.alerts()), 2)
        # the addon's log comes in: it was cancelled
        saved["posts"][0]["cancelled"] = NOW
        tracker.import_posts(self.db, "local", P, saved)
        self.assertEqual(self.status(1001), "cancelled")

    def test_one_alert_per_item(self):
        """Several of your auctions of one item undercut at once: one alert says how many."""
        t0 = NOW - 5 * H
        tracker.import_posts(self.db, "local", P, {"posts": [post(1, 2589, 1, 300, t0), post(2, 2589, 1, 320, t0)]})
        snapshot(self.db, t0 + H)
        listings(self.db, [(1, 2589, 1, 300), (2, 2589, 1, 320), (9, 2589, 4, 250), (10, 2589, 2, 310)], feed="items")
        self.assertEqual(tracker.check_auctions(self.db, "local", NOW),
                         ["Linen Cloth: 2 of your auctions undercut, 6 cheaper (lowest 2s 50c)"])

    def test_a_twin_when_the_ids_differ(self):
        """If the game's auction IDs aren't the API's, the same item, quantity and price stands in
        (only until an ID has ever matched)."""
        t0 = NOW - 5 * H
        tracker.import_posts(self.db, "local", P, {"posts": [post(1, 2770, 20, 500, t0)]})
        snapshot(self.db, t0 + H)
        listings(self.db, [(88001, 2770, 20, 500), (88002, 2770, 10, 450)])
        self.assertEqual(tracker.check_auctions(self.db, "local", NOW), ["Copper Ore x20: undercut, 10 cheaper (lowest 4s 50c)"])
        self.assertEqual(self.db.scalar("SELECT api_id FROM my_auctions WHERE auction_id=1"), 88001)
        # never seen: no alert, just marked
        tracker.import_posts(self.db, "local", P, {"posts": [post(2, 2589, 3, 100, t0)]})
        tracker.check_auctions(self.db, "local", NOW)
        self.assertEqual(self.status(2), "missed")

    def test_switched_off_in_game(self):
        """The undercut watch switched off in game: the auctions still open are dropped, nothing new."""
        t0 = NOW - 5 * H
        tracker.import_posts(self.db, "local", P, {"posts": [post(1, 2770, 20, 500, t0)]})
        n = tracker.import_posts(self.db, "local", P, {"posts": [post(2, 2770, 5, 500, t0)], "settings": {"off": {"undercut": True}}})
        self.assertEqual(n, 0)
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM my_auctions"), 0)

    def test_alert_raised_after_a_refresh(self):
        """The check runs with the app's alerts after each refresh, for every profile."""
        t0 = NOW - 5 * H
        self.db.x("INSERT INTO profiles(user, data, updated_at) VALUES ('local', ?, 0)", (json.dumps(P),))
        tracker.import_posts(self.db, "local", P, {"posts": [post(1, 2770, 20, 500, t0)]})
        snapshot(self.db, t0 + H)
        listings(self.db, [(1, 2770, 20, 500), (9, 2770, 3, 499)])
        app = SimpleNamespace(db=self.db, run_trends=lambda p, house: {"ts": None, "rows": []})
        alerts.after_refresh(app)
        self.assertEqual(self.alerts(), ["Copper Ore x20: undercut, 3 cheaper (lowest 4s 99c)"])
        self.assertIsNone(self.db.kv_get("alerts_error"))


if __name__ == "__main__":
    unittest.main()

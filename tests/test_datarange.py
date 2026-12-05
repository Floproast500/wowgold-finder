"""Date stamps, the date filter and the bundled price-history snapshot (1.10): old data must never
pass for live prices, and every view can be limited to a date range. Also the Horde / Alliance /
Blackwater comparison ("where to sell")."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wowgold import analysis, auctions, config, snapshot
from wowgold.db import DB

H, D = 3600, 86400
T0 = 1_796_000_000 // H * H


def fill(db, hid=113, hours=72, key="2589", sale_every=3, price=100):
    """Hourly snapshots with a listed item, its price history and a sale every few hours."""
    for h in range(hours):
        ts = T0 + h * H
        db.x("INSERT INTO snapshots VALUES ('us',?,?,?,?,?,?)", (hid, "commodities", ts, ts, 10, H if h else 0))
        db.x("INSERT INTO price_history VALUES ('us',?,?,?,?,?,?,?)", (hid, key, ts, price, price + h, 500, 5))
        if h and h % sale_every == 0:
            db.x("INSERT INTO sales VALUES ('us',?,?,?,?,?,?,?)", (hid, "commodities", key, ts, 10, 10 * (price + h), 2))
    for d in range(hours // 24 + 1):
        db.x("INSERT OR REPLACE INTO price_daily VALUES ('us',?,?,?,?,?,?,?,?,?,?,?)",
             (hid, key, (T0 // D + d) * D, price, price, price, price, price, 500, 24, 0))
    for i in range(5):
        db.x("INSERT INTO listings VALUES ('us',?,?,?,?,?,?,?,?)",
             (hid, "commodities", 1000 + i, int(key.split(":")[0]), key, 100, price + i, "LONG"))


class DateFilter(unittest.TestCase):
    def setUp(self):
        self.db = DB(Path(tempfile.mkdtemp()) / "t.db")
        fill(self.db)

    def test_until_keeps_later_sales_and_history_out_but_listings_stay_newest(self):
        full = auctions.Market(self.db, "us", 113, history_days=7)
        cut = T0 + 36 * H
        early = auctions.Market(self.db, "us", 113, history_days=7, since=T0, until=cut)
        self.assertEqual(full.ts, T0 + 71 * H)
        self.assertEqual(early.ts, cut)                       # stats end at the filter
        self.assertEqual(early.listings_ts, T0 + 71 * H)      # listings: only the newest are kept
        self.assertTrue(early.filtered)
        self.assertLess(early.sold["2589"]["units"], full.sold["2589"]["units"])
        self.assertEqual(early.sold["2589"]["units"], 10 * len(range(3, 37, 3)))
        self.assertEqual(early.snapshot_count, 37)
        self.assertEqual(early.first_ts, T0)
        self.assertIn("2589", early.ladders)

    def test_since_limits_the_window(self):
        last_day = auctions.Market(self.db, "us", 113, history_days=7, since=T0 + 48 * H)
        self.assertEqual(last_day.snapshot_count, 24)
        self.assertEqual(last_day.sold["2589"]["units"], 10 * len(range(48, 72, 3)))

    def test_profile_validation(self):
        p = config.validate_profile({"date_range": {"preset": "custom", "from": 200, "to": 100}})
        self.assertEqual(p["date_range"], {"preset": "custom", "from": 100, "to": 200})
        self.assertEqual(config.validate_profile({"date_range": {"preset": "bogus"}})["date_range"]["preset"], "all")
        self.assertEqual(config.validate_profile({"date_range": {"preset": "custom"}})["date_range"]["preset"], "all")
        self.assertEqual(config.validate_profile({})["date_range"], {"preset": "all", "from": None, "to": None})


class Provenance(unittest.TestCase):
    """Every view says which snapshots (dates) its numbers come from, and old data is 'not live'."""

    def setUp(self):
        from wowgold.app import App
        with mock.patch.object(config, "DB_PATH", Path(tempfile.mkdtemp()) / "app.db"):
            self.app = App()
        fill(self.app.db, 113)
        fill(self.app.db, 116, hours=48)
        self.p = self.app.save_profile("local", {"ruleset": 1, "faction": "horde"})

    def test_range_and_age(self):
        newest = T0 + 71 * H
        pr = self.app.provenance(self.p, now=newest + 10 * 60)
        self.assertEqual((pr["from"], pr["to"], pr["newest"]), (T0, newest, newest))
        self.assertTrue(pr["live"])
        self.assertEqual(pr["houses"]["home"]["snapshots"], 72)
        self.assertEqual(pr["houses"]["blackwater"]["snapshots"], 48)
        old = self.app.provenance(self.p, now=newest + 5 * D)   # a copy downloaded days later
        self.assertFalse(old["live"])
        self.assertEqual(old["age_s"], 5 * D)

    def test_presets_count_back_from_the_newest_snapshot(self):
        p = self.app.save_profile("local", {"date_range": {"preset": "24h"}})
        pr = self.app.provenance(p, now=T0 + 400 * D)           # long after: still shows the last day
        self.assertEqual(pr["houses"]["home"]["snapshots"], 25)
        self.assertEqual(pr["houses"]["home"]["from"], T0 + 47 * H)
        m = self.app.market(p, "home")
        self.assertTrue(m.filtered)
        self.assertEqual(m.since, T0 + 47 * H)
        p = self.app.save_profile("local", {"date_range": {"preset": "custom", "from": T0, "to": T0 + 10 * H}})
        self.assertEqual(self.app.market(p, "home").ts, T0 + 10 * H)

    def test_item_detail_compares_houses_within_the_filter(self):
        p = self.app.save_profile("local", {"date_range": {"preset": "custom", "from": T0, "to": T0 + 23 * H}})
        d = self.app.item_detail(p, "2589", "home")
        self.assertEqual(set(d["compare"]), {"home", "other", "blackwater"})
        self.assertEqual(d["house_names"]["home"], "Horde AH")
        self.assertEqual(len(d["compare"]["home"]["points"]), 24)
        self.assertTrue(all(t <= T0 + 23 * H for t, *_ in d["points"]))
        self.assertTrue(all(t <= T0 + 23 * H for t, *_ in d["sales"]))
        self.assertEqual(d["compare"]["home"]["book"][0], (100, 100))
        self.assertIn("verdict", d["sell_where"])
        self.assertEqual(d["data_range"]["filter"]["preset"], "custom")


class Stub:
    """Just enough of a Market for the where-to-sell comparison."""

    def __init__(self, price, rate, evidence="sold", listed=10, exposure=48.0):
        self._price, self._rate, self._ev = price, rate, evidence
        self.feed_of, self.phi = {"1": "commodities"}, {"commodities": 1.0}
        self.ladders = {"1": [(price, listed)]} if price else {}
        self.sold_per_day = {"1": rate} if rate is not None else {}
        self.sold_price = {"1": price} if evidence == "sold" else {}
        self.sold = {"1": {"events": 12, "units": 30}} if rate else {}
        self.exposure_h = {"1": exposure}
        self.mv = {"1": price}

    def sale_price(self, key, hours=24):
        return (None if self._ev == "no-sales" else self._price), self._ev

    def rate_lower(self, key):
        return self._rate

    def queue_ahead(self, key, price):
        return 0

    def quantity(self, key):
        return sum(q for _p, q in self.ladders.get(key, ()))

    def min_price(self, key):
        return self._price

    def evidence(self, key):
        return self._ev


class WhereToSell(unittest.TestCase):
    S = dict(config.PROFILE_DEFAULTS)
    ITEMS = {1: {"sell_price": 100}}

    def test_blackwater_wins_when_it_really_sells_there(self):
        w = analysis.sell_where({"home": Stub(10000, 0.0), "blackwater": Stub(9000, 5.0)}, self.ITEMS, self.S, "1")
        self.assertEqual(w["tone"], "good")
        self.assertIn("Blackwater", w["verdict"])

    def test_faction_house_when_blackwater_never_sells(self):
        w = analysis.sell_where({"home": Stub(10000, 5.0), "blackwater": Stub(None, None, "no-sales", exposure=60)},
                                self.ITEMS, self.S, "1")
        self.assertEqual(w["tone"], "bad")
        self.assertIn("nobody bought", w["verdict"])

    def test_cheaper_faction_house_still_better_when_it_sells_too(self):
        w = analysis.sell_where({"home": Stub(10000, 5.0), "blackwater": Stub(10000, 5.0)}, self.ITEMS, self.S, "1",
                                faction_name="Horde")
        self.assertIn("Sell at the Horde auction house", w["verdict"])
        self.assertGreater(w["home"]["value"], w["blackwater"]["value"])   # 5% vs 15% cut, bigger deposit

    def test_money_text(self):
        self.assertEqual(analysis.money_text(12345), "1g 23s 45c")
        self.assertEqual(analysis.money_text(29), "29c")
        self.assertEqual(analysis.money_text(10000), "1g")


class BundledSnapshot(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.src = self.tmp / "src.db"
        db = DB(self.src)
        fill(db)
        db.kv_set("wdt:0:1", {"cache": 1})
        db.kv_set("feed:us:113:commodities", {"keep": 1})
        db.x("INSERT INTO terrain_tiles VALUES (0,1,1,'b',x'00')")
        # yours: must not ship
        db.x("INSERT INTO profiles(user, data) VALUES ('local', '{\"character\": {\"name\": \"Brumboldt\"}}')")
        db.kv_set("addon", {"characters": ["Brumboldt-Doomlet"]})
        db.kv_set("alert_state:local:a1", {"hit": True})
        db.kv_set("xp_state", {"level": 10})
        db.kv_set("update_check", {"latest": "9.9.9"})                   # the app's own update check
        db.kv_set("update_result", {"from": "1.10.0", "to": "1.11.0"})   # "Updated from ..." for a week
        db.kv_set("flights", {"Sentinel Hill, Westfall": True})
        db.kv_set("prof_caps", {"caps": {"186": 150}})
        db.kv_set("party_roster_tried", {"ghostone stone": 1})          # other players' names
        db.x("INSERT INTO node_seen VALUES (1429, 10, 10, 1731, 1)")
        db.x("INSERT INTO npc_seen VALUES (2007, 1436, 610, 450, 1)")  # where you talked to an NPC
        db.conn.close()

    def test_make_and_restore_round_trip_in_parts(self):
        out = self.tmp / "snap"
        with mock.patch.object(snapshot, "PART_BYTES", 4000):
            m = snapshot.make(self.src, out, version="9.9", log=lambda *_: None)
        self.assertGreater(len(m["parts"]), 1)                 # cut into parts (GitHub's file limit)
        self.assertEqual((m["from"], m["to"]), (T0, T0 + 71 * H))
        self.assertEqual(json.loads((out / "manifest.json").read_text())["sha256"], m["sha256"])
        dest = self.tmp / "data" / "wowgold.db"
        got = snapshot.restore_if_missing(dest, out, log=lambda *_: None)
        self.assertIsNotNone(got)
        db = DB(dest)
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM price_history"), 72)
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM terrain_tiles"), 0)       # caches left out
        self.assertIsNone(db.kv_get("wdt:0:1"))
        self.assertEqual(db.kv_get("feed:us:113:commodities"), {"keep": 1})        # state kept
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM profiles"), 0)            # nothing of yours
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM node_seen"), 0)
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM npc_seen"), 0)
        for k in ("addon", "alert_state:local:a1", "xp_state", "update_check", "update_result", "flights", "prof_caps",
                  "party_roster_tried"):
            self.assertIsNone(db.kv_get(k), k)
        self.assertIn("price_history_idx", {r[0] for r in db.q("SELECT name FROM sqlite_master WHERE type='index'")})
        # price history keeps its (house, item, time) order: the table is its own per-item index
        self.assertIn("WITHOUT ROWID", db.scalar("SELECT sql FROM sqlite_master WHERE name='price_history'").upper())

    def test_never_overwrites_and_rejects_damage(self):
        out = self.tmp / "snap"
        snapshot.make(self.src, out, log=lambda *_: None)
        dest = self.tmp / "d2" / "wowgold.db"
        dest.parent.mkdir()
        dest.write_bytes(b"mine")
        self.assertIsNone(snapshot.restore_if_missing(dest, out, log=lambda *_: None))
        self.assertEqual(dest.read_bytes(), b"mine")
        m = json.loads((out / "manifest.json").read_text())
        m["sha256"] = "0" * 64
        (out / "manifest.json").write_text(json.dumps(m))
        dest2 = self.tmp / "d3" / "wowgold.db"
        self.assertIsNone(snapshot.restore_if_missing(dest2, out, log=lambda *_: None))
        self.assertFalse(dest2.exists())

    def test_no_config_or_key_in_the_snapshot(self):
        out = self.tmp / "snap"
        snapshot.make(self.src, out, log=lambda *_: None)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["manifest.json", "wowgold.db.xz.001"])


class KvKeysClassified(unittest.TestCase):
    """Every key the code writes to the kv table is classed as market (kept in a shipped snapshot),
    cache or personal (both stripped), so a new key can't leak your data into a snapshot unseen."""

    @staticmethod
    def _like(pattern, key):
        import re
        return re.fullmatch(".*".join(re.escape(p) for p in pattern.split("%")), key) is not None

    def written_keys(self):
        """{key pattern ('%' for a part filled in at run time): where} from every kv_set call and
        INSERT INTO kv statement in the app's code."""
        import ast
        import re

        def pattern(node, scope):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return node.value
            if isinstance(node, ast.JoinedStr):
                return "".join(v.value if isinstance(v, ast.Constant) else "%" for v in node.values)
            if isinstance(node, ast.Name):  # a variable: what it was set to in the same function
                for n in ast.walk(scope):
                    if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == node.id for t in n.targets):
                        got = pattern(n.value, scope)
                        if got:
                            return got
                for n in module[0].body:  # or a constant of the module, e.g. feed.K_STATE
                    if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == node.id for t in n.targets):
                        got = pattern(n.value, scope)
                        if got:
                            return got
            if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
                # a helper that makes the key, e.g. auctions.listings_key(): what it returns
                name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
                for fn in helpers.get(name, ()):
                    for r in ast.walk(fn):
                        if isinstance(r, ast.Return) and r.value is not None:
                            got = pattern(r.value, fn)
                            if got:
                                return got
            return None

        out = {}
        root = Path(snapshot.__file__).resolve().parent
        helpers = {}
        for path in sorted(root.glob("*.py")):
            for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(n, ast.FunctionDef) and n.name.endswith("_key"):
                    helpers.setdefault(n.name, []).append(n)
        module = [None]
        for path in sorted(root.glob("*.py")):
            tree = module[0] = ast.parse(path.read_text(encoding="utf-8"))
            for scope in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
                for n in ast.walk(scope):
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "kv_set" and n.args:
                        if path.name == "db.py" and scope.name == "kv_set":
                            continue  # the helper itself
                        key = pattern(n.args[0], scope)
                        self.assertIsNotNone(key, f"{path.name}:{n.lineno}: can't tell which kv key this writes")
                        out.setdefault(key, f"{path.name}:{n.lineno}")
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and "INTO kv" in n.value:
                    for key in re.findall(r"VALUES \('([^']+)'", n.value):
                        out.setdefault(key, f"{path.name}:{n.lineno}")
        return out

    def test_every_kv_key_is_market_cache_or_personal(self):
        keys = self.written_keys()
        for k in ("update_check", "alert_state:%:%", "daily_sold_recounted", "feed:%:%:%", "listings_ts:%:%:%",
                  "shared:state"):
            self.assertIn(k, keys)  # the scan finds them: plain, f-string, raw SQL and through a variable
        classes = {"market": snapshot.MARKET_KV, "cache": snapshot.CACHE_KV, "personal": snapshot.PERSONAL_KV}
        for key, where in sorted(keys.items()):
            sample = key.replace("%", "x")
            hits = [c for c, pats in classes.items() if any(self._like(p, sample) for p in pats)]
            self.assertEqual(len(hits), 1, f"kv key {key!r} ({where}) is in {hits or 'no class'}: add it to exactly "
                                           "one of snapshot.MARKET_KV, CACHE_KV or PERSONAL_KV")

    def test_the_new_personal_keys_are_stripped(self):
        for k in ("update_check", "update_result", "flights", "prof_caps", "party_roster_tried"):
            self.assertIn(k, snapshot.PERSONAL_KV)


if __name__ == "__main__":
    unittest.main()

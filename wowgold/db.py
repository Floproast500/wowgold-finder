"""SQLite storage: cached game data, the latest auction snapshot and price history."""
import json
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS profiles (user TEXT PRIMARY KEY, data TEXT, updated_at INTEGER);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY, name TEXT, quality TEXT, level INTEGER, required_level INTEGER,
    item_class TEXT, item_subclass TEXT, sell_price INTEGER, purchase_price INTEGER,
    purchase_quantity INTEGER, binding TEXT, stackable INTEGER, source TEXT, fetched_at INTEGER);

CREATE TABLE IF NOT EXISTS professions (
    id INTEGER PRIMARY KEY, name TEXT, type TEXT, tiers TEXT, fetched_at INTEGER);

CREATE TABLE IF NOT EXISTS profession_sync (
    profession_id INTEGER PRIMARY KEY, synced_at INTEGER, recipe_count INTEGER);

CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY, profession_id INTEGER, tier_id INTEGER, name TEXT, category TEXT,
    crafted_item INTEGER, alliance_item INTEGER, horde_item INTEGER, crafted_qty REAL,
    reagents TEXT, fetched_at INTEGER);

CREATE TABLE IF NOT EXISTS skill_thresholds (
    recipe_id INTEGER PRIMARY KEY, skill_line INTEGER, spell_id INTEGER,
    min_rank INTEGER, yellow INTEGER, gray INTEGER);

-- per-recipe facts from the game client: cooldown (hours, and the shared cooldown group),
-- the crafting station it needs, and the recipe item that teaches it
CREATE TABLE IF NOT EXISTS recipe_meta (
    recipe_id INTEGER PRIMARY KEY, cooldown_h REAL, cooldown_group TEXT, station TEXT,
    teach_item INTEGER);

-- alerts that fired (shown in the app until seen)
CREATE TABLE IF NOT EXISTS alert_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user TEXT, ts INTEGER, alert_id TEXT, item_key TEXT,
    house_id INTEGER, text TEXT, seen INTEGER);

-- every buy/sell pattern shown, and (a day later) whether the price moved as suggested
CREATE TABLE IF NOT EXISTS signal_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, region TEXT, house_id INTEGER, item_key TEXT, type TEXT,
    tone TEXT, ts INTEGER, price INTEGER, outcome REAL, hit INTEGER);
CREATE INDEX IF NOT EXISTS signal_log_idx ON signal_log(region, house_id, item_key, type, ts);

-- gear the game won't let you disenchant (enchanter-made wands, some PvP gear...)
CREATE TABLE IF NOT EXISTS no_disenchant (item_id INTEGER PRIMARY KEY);

-- items vendors won't buy ("The merchant doesn't want that item"), whatever sell price the
-- API lists: the game client's "no vendor value" flag
CREATE TABLE IF NOT EXISTS no_vendor (item_id INTEGER PRIMARY KEY);

-- random-suffix names for gear bonus ids ("of the Owl"), from the game client
CREATE TABLE IF NOT EXISTS bonus_names (bonus_id INTEGER PRIMARY KEY, suffix TEXT);

CREATE TABLE IF NOT EXISTS snapshots (
    region TEXT, house_id INTEGER, feed TEXT, ts INTEGER, fetched_at INTEGER,
    n_auctions INTEGER, coverage INTEGER, PRIMARY KEY (region, house_id, feed, ts));

CREATE TABLE IF NOT EXISTS listings (
    region TEXT, house_id INTEGER, feed TEXT, auction_id INTEGER, item_id INTEGER,
    item_key TEXT, quantity INTEGER, unit_price INTEGER, time_left TEXT);
CREATE INDEX IF NOT EXISTS listings_house ON listings(region, house_id, feed);

CREATE TABLE IF NOT EXISTS price_history (
    region TEXT, house_id INTEGER, item_key TEXT, ts INTEGER, min_price INTEGER,
    market_value INTEGER, quantity INTEGER, num_auctions INTEGER);
CREATE INDEX IF NOT EXISTS price_history_idx ON price_history(region, house_id, ts);
CREATE INDEX IF NOT EXISTS price_history_key ON price_history(region, house_id, item_key, ts);

-- one candle per item per UTC day, kept much longer than the hourly points
CREATE TABLE IF NOT EXISTS price_daily (
    region TEXT, house_id INTEGER, item_key TEXT, day INTEGER, open INTEGER, high INTEGER,
    low INTEGER, close INTEGER, min_low INTEGER, qty_sum INTEGER, points INTEGER, sold INTEGER,
    PRIMARY KEY (region, house_id, item_key, day));

-- units = estimated units sold since the previous snapshot, value = copper paid for them,
-- auctions = how many separate auctions those units came from
CREATE TABLE IF NOT EXISTS sales (
    region TEXT, house_id INTEGER, feed TEXT, item_key TEXT, ts INTEGER, units INTEGER, value INTEGER,
    auctions INTEGER);
CREATE INDEX IF NOT EXISTS sales_idx ON sales(region, house_id, ts);

-- how often listings at a given discount to market value are gone by the next snapshot
-- (bought or pulled): one row per house, feed, discount bucket and UTC day
CREATE TABLE IF NOT EXISTS survival (
    region TEXT, house_id INTEGER, feed TEXT, bucket INTEGER, day INTEGER, seen INTEGER,
    gone INTEGER, gap_h REAL, PRIMARY KEY (region, house_id, feed, bucket, day));

-- community game data (forever-db, GPL-3.0), downloaded weekly: item names the API lacks,
-- gathering nodes and where they spawn, zones, and which creatures can be skinned for what
CREATE TABLE IF NOT EXISTS fdb_items (
    id INTEGER PRIMARY KEY, name TEXT, quality INTEGER, req_level INTEGER, item_level INTEGER,
    class_id INTEGER, subclass_id INTEGER);
CREATE TABLE IF NOT EXISTS gather_nodes (
    object_id INTEGER PRIMARY KEY, name TEXT, profession TEXT, skill INTEGER);
CREATE TABLE IF NOT EXISTS gather_spawns (object_id INTEGER, map_id INTEGER, x INTEGER, y INTEGER);
CREATE INDEX IF NOT EXISTS gather_spawns_map ON gather_spawns(map_id);
CREATE TABLE IF NOT EXISTS zones (
    map_id INTEGER PRIMARY KEY, name TEXT, parent INTEGER, type INTEGER, width_yd REAL, height_yd REAL);
CREATE TABLE IF NOT EXISTS skin_sources (item_id INTEGER, npc_id INTEGER, chance REAL);
CREATE TABLE IF NOT EXISTS npcs (id INTEGER PRIMARY KEY, name TEXT, min_lv INTEGER, max_lv INTEGER);
CREATE TABLE IF NOT EXISTS npc_spawns (npc_id INTEGER, map_id INTEGER, x INTEGER, y INTEGER);
CREATE TABLE IF NOT EXISTS mobs (id INTEGER PRIMARY KEY, name TEXT, min_lv INTEGER, max_lv INTEGER, rank INTEGER,
                                 fac TEXT, gold_avg REAL, gold_min INTEGER, gold_max INTEGER, gold_n INTEGER,
                                 kills INTEGER);
CREATE TABLE IF NOT EXISTS mob_drops (npc_id INTEGER, item_id INTEGER, count INTEGER, kills INTEGER);
CREATE TABLE IF NOT EXISTS mob_spawns (npc_id INTEGER, map_id INTEGER, x INTEGER, y INTEGER);
CREATE TABLE IF NOT EXISTS node_seen (map_id INTEGER, x INTEGER, y INTEGER, object_id INTEGER, ts INTEGER,
                                      PRIMARY KEY (map_id, x, y, object_id));
CREATE TABLE IF NOT EXISTS stop_visits (map_id INTEGER, x INTEGER, y INTEGER, hit INTEGER, ts INTEGER,
                                        PRIMARY KEY (map_id, x, y, ts));
CREATE TABLE IF NOT EXISTS terrain_tiles (cont INTEGER, row INTEGER, col INTEGER, build TEXT, grid BLOB,
                                          PRIMARY KEY (cont, row, col));
CREATE INDEX IF NOT EXISTS npc_spawns_map ON npc_spawns(map_id);
"""


SALES_VERSION = 4  # bump when the way sales are inferred changes incompatibly


class DB:
    """One SQLite connection per thread (WAL mode): readers never wait for each other or for
    a running download; writes are serialised with a lock and run as IMMEDIATE transactions."""

    def __init__(self, path):
        from . import config
        config.guard(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._local = threading.local()
        self.lock = threading.RLock()  # serialises writes within this process
        conn = self.conn
        with self.lock:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            self._migrate()

    @property
    def conn(self):
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=60)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=60000")
            self._local.conn = c
        return c

    def _migrate(self):
        conn = self.conn
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        cols = {r[1] for r in conn.execute("PRAGMA table_info(sales)")}
        if version < SALES_VERSION or "auctions" not in cols:
            # Earlier versions counted cancelled/reposted listings as sales. Start sales
            # tracking fresh rather than mix old and new numbers.
            conn.execute("DROP TABLE IF EXISTS sales")
            conn.executescript(SCHEMA)
            conn.execute("UPDATE snapshots SET coverage=0")
            conn.execute("DELETE FROM survival")
            conn.execute("DELETE FROM kv WHERE key LIKE 'vanished:%'")
            conn.execute(f"PRAGMA user_version={SALES_VERSION}")

    def q(self, sql, params=()):
        return self.conn.execute(sql, params).fetchall()

    def rows(self, sql, params=()):
        """Plain tuples, streamed: much lighter than sqlite3.Row for big reads."""
        cur = self.conn.cursor()
        cur.row_factory = None
        return cur.execute(sql, params)

    def one(self, sql, params=()):
        return self.conn.execute(sql, params).fetchone()

    def scalar(self, sql, params=(), default=None):
        row = self.one(sql, params)
        return default if row is None or row[0] is None else row[0]

    def x(self, sql, params=()):
        with self.lock:
            self.conn.execute(sql, params)

    def many(self, sql, rows):
        with self.lock:
            self.conn.executemany(sql, rows)

    @contextmanager
    def tx(self):
        with self.lock:
            conn = self.conn
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield self
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    def kv_get(self, key, default=None):
        v = self.scalar("SELECT value FROM kv WHERE key=?", (key,))
        return default if v is None else json.loads(v)

    def kv_set(self, key, value):
        self.x("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (key, json.dumps(value)))

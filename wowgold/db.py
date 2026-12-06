"""SQLite storage: cached game data, the latest auction snapshot and price history."""
import json
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS profiles (user TEXT PRIMARY KEY, data TEXT, updated_at INTEGER);

-- text: the game text Blizzard's answer carries (staticdata.item_text: flavor, Use/Equip lines, the slot),
-- JSON; NULL: asked before the app kept it (staticdata.backfill_item_text asks again)
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY, name TEXT, quality TEXT, level INTEGER, required_level INTEGER,
    item_class TEXT, item_subclass TEXT, sell_price INTEGER, purchase_price INTEGER,
    purchase_quantity INTEGER, binding TEXT, stackable INTEGER, source TEXT, fetched_at INTEGER, text TEXT);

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

-- your own auction house purchases (saved by the addon): taken back out of the sales, since your
-- buying isn't other people's demand. applied: 1 once the sales were corrected (or nothing to do)
CREATE TABLE IF NOT EXISTS own_buys (
    region TEXT, house_id INTEGER, item_id INTEGER, ts INTEGER, qty INTEGER, applied INTEGER DEFAULT 0,
    PRIMARY KEY (region, house_id, item_id, ts));

-- your play sessions in game (the addon's session tracker, build plan K1): gold by where it came
-- from (sources: JSON), XP, seconds played and AFK. open: 1 for the session still going
CREATE TABLE IF NOT EXISTS sessions (
    user TEXT, char TEXT, start INTEGER, stop INTEGER, active INTEGER, afk INTEGER, gold INTEGER,
    xp INTEGER, bags INTEGER, level0 INTEGER, level INTEGER, sources TEXT, open INTEGER,
    PRIMARY KEY (user, char, start));

-- your auctions (the addon's post log, build plan K2), checked against each hourly snapshot.
-- status: new (not looked for yet), listed, undercut, gone (left before it ended), sold, cancelled,
-- ended, missed (never found). api_id: its ID in the API's listings when only a twin matched
CREATE TABLE IF NOT EXISTS my_auctions (
    user TEXT, auction_id INTEGER, char TEXT, region TEXT, house_id INTEGER, item_id INTEGER, qty INTEGER,
    price INTEGER, posted INTEGER, ends INTEGER, status TEXT, api_id INTEGER, ahead INTEGER, lowest INTEGER,
    checked INTEGER, PRIMARY KEY (user, auction_id));

-- paper trading: each hour's Plan as if you had followed it, and (a day later) how it went
CREATE TABLE IF NOT EXISTS plan_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user TEXT, ts INTEGER, task_id TEXT, kind TEXT, region TEXT,
    sell_house INTEGER, sell_key TEXT, qty INTEGER, cost INTEGER, price INTEGER, cut REAL, promised INTEGER,
    expected INTEGER, result INTEGER, sold INTEGER);
CREATE INDEX IF NOT EXISTS plan_log_idx ON plan_log(user, ts);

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

-- stored in (house, item, time) order: the table is its own per-item index (1.11.1: about a
-- fifth of the database was a separate index holding the same thing)
CREATE TABLE IF NOT EXISTS price_history (
    region TEXT, house_id INTEGER, item_key TEXT, ts INTEGER, min_price INTEGER,
    market_value INTEGER, quantity INTEGER, num_auctions INTEGER,
    PRIMARY KEY (region, house_id, item_key, ts)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS price_history_idx ON price_history(region, house_id, ts);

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
-- one item's sales (its chart, the item view) without reading every item's
CREATE INDEX IF NOT EXISTS sales_item ON sales(region, house_id, item_key, ts);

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
-- what a gathering node gives (1.12 loot tables): chance per node, known rates only
CREATE TABLE IF NOT EXISTS node_loot (object_id INTEGER, item_id INTEGER, chance REAL);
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
-- every creature with a spawn point (forever-db): fac 'A'/'H' = friendly to that faction,
-- 'AH' = friendly to both, NULL = hostile; drops: src 'rec' = Forever recordings (20+ kills),
-- 'few' = recordings of fewer kills, 'db' = 1.12 server databases
CREATE TABLE IF NOT EXISTS creatures (id INTEGER PRIMARY KEY, name TEXT, sub TEXT, min_lv INTEGER, max_lv INTEGER,
    rank INTEGER, fac TEXT, type TEXT, family TEXT, gold_avg REAL, gold_min INTEGER, gold_max INTEGER,
    gold_n INTEGER, kills INTEGER, respawn_s INTEGER, dungeon INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS creature_spawns (npc_id INTEGER, map_id INTEGER, x INTEGER, y INTEGER);
CREATE INDEX IF NOT EXISTS creature_spawns_npc ON creature_spawns(npc_id);
-- the spots of friendly creatures (those with more than one) that the game server's own spawn table
-- agrees with (forever-db's world spawn points): where such an NPC really stands (places.py)
CREATE TABLE IF NOT EXISTS npc_homes (npc_id INTEGER, map_id INTEGER, x INTEGER, y INTEGER);
CREATE INDEX IF NOT EXISTS npc_homes_npc ON npc_homes(npc_id);
CREATE TABLE IF NOT EXISTS creature_drops (npc_id INTEGER, item_id INTEGER, chance REAL, src TEXT, n INTEGER,
    kills INTEGER);
CREATE INDEX IF NOT EXISTS creature_drops_npc ON creature_drops(npc_id);
CREATE TABLE IF NOT EXISTS world_drops (item_id INTEGER PRIMARY KEY, min_level INTEGER);
CREATE TABLE IF NOT EXISTS quests (id INTEGER PRIMARY KEY, name TEXT, level INTEGER, min_level INTEGER, xp INTEGER,
    money INTEGER, seconds REAL, runs INTEGER, givers TEXT);
-- who can take a quest (QuestieDB via forever-db; only quests with a limit): race and class
-- masks, prerequisites (any one of pre_single, all of pre_group, JSON lists), quests that shut
-- it out (exclusive) and the quest it's a breadcrumb for
CREATE TABLE IF NOT EXISTS quest_reqs (quest_id INTEGER PRIMARY KEY, races INTEGER, classes INTEGER,
    pre_single TEXT, pre_group TEXT, exclusive TEXT, breadcrumb_for INTEGER);
-- what a quest gives (forever-db qrw, plus rew for rewards only recorded in game): choice=1 when you
-- pick one of several (rewards seen in game but not in the quest data count as a choice too)
CREATE TABLE IF NOT EXISTS quest_rewards (quest_id INTEGER, item_id INTEGER, choice INTEGER);
CREATE INDEX IF NOT EXISTS quest_rewards_quest ON quest_rewards(quest_id);
-- who a quest is handed in to (enders: JSON list of "c<npc>" / "o<object>") and what it asks of you
CREATE TABLE IF NOT EXISTS quest_info (quest_id INTEGER PRIMARY KEY, enders TEXT, objective TEXT);
-- what a container (clam, trunk, lockbox) holds: chance per opening. src 'db' = 1.12 loot tables,
-- 'rec' = WoW: Forever recordings of 20+ openings (n of opens); chance 0 = rate unknown
CREATE TABLE IF NOT EXISTS container_loot (container_id INTEGER, item_id INTEGER, chance REAL, src TEXT, n INTEGER,
    opens INTEGER);
-- zones: whose land it is (A / H, C = contested), the level range, continent and world bounds (yards)
CREATE TABLE IF NOT EXISTS zone_info (map_id INTEGER PRIMARY KEY, faction TEXT, min_level INTEGER, max_level INTEGER,
    cont INTEGER, min_x REAL, min_y REAL, max_x REAL, max_y REAL);
-- mailboxes (map position 0-1000 and world yards)
CREATE TABLE IF NOT EXISTS mailboxes (id INTEGER PRIMARY KEY, map_id INTEGER, x INTEGER, y INTEGER, cont INTEGER,
    wx REAL, wy REAL, faction TEXT);
-- the game client's item table (wago.tools ItemSparse): vendor price, binding and lock for items the
-- auction house never showed (quest rewards, what containers hold), the profession skill an item
-- needs (a recipe item: the skill it's learned at), its flavor text and its slot (InventoryType)
CREATE TABLE IF NOT EXISTS client_items (id INTEGER PRIMARY KEY, name TEXT, quality TEXT, sell_price INTEGER,
    binding TEXT, locked INTEGER, skill_rank INTEGER, description TEXT, inv_type INTEGER);
CREATE TABLE IF NOT EXISTS vendor_items (item_id INTEGER, npc_id INTEGER);
CREATE INDEX IF NOT EXISTS vendor_items_item ON vendor_items(item_id);
CREATE TABLE IF NOT EXISTS taxi_nodes (id INTEGER PRIMARY KEY, name TEXT, cont INTEGER, x REAL, y REAL,
    horde INTEGER, alliance INTEGER);
CREATE TABLE IF NOT EXISTS dungeons (area_id INTEGER PRIMARY KEY, name TEXT, map_id INTEGER, x INTEGER, y INTEGER);
CREATE TABLE IF NOT EXISTS trainers (npc_id INTEGER PRIMARY KEY, skill_line INTEGER);
-- the game's holiday calendar: hours = durations, dates = packed calendar times (year 31 = every year)
CREATE TABLE IF NOT EXISTS holidays (id INTEGER PRIMARY KEY, name TEXT, hours TEXT, dates TEXT);
-- moves the addon saw creatures cast (spellcast events; the combat log is off limits to addons)
-- enemies' elite / rare mark (0 normal, 1 elite, 2 rare elite, 3 boss, 4 rare) and levels the addon saw in
-- game: forever-db has neither for many of WoW: Forever's own creatures
CREATE TABLE IF NOT EXISTS creature_facts (npc_id INTEGER PRIMARY KEY, rank INTEGER, min_lv INTEGER, max_lv INTEGER,
    ts INTEGER);
CREATE TABLE IF NOT EXISTS mob_spells (npc_id INTEGER, spell TEXT, n INTEGER, ts INTEGER, PRIMARY KEY (npc_id, spell));
-- enemies' health and mana the addon read in game (UnitHealthMax / UnitPowerMax out of combat), by level:
-- they replace the classic estimate (classic_creatures.json.gz x bestiary.FOREVER_HP)
CREATE TABLE IF NOT EXISTS creature_stats (npc_id INTEGER, level INTEGER, hp INTEGER, mp INTEGER, ts INTEGER,
    PRIMARY KEY (npc_id, level));
-- the 3D model (display ID) the addon saw on creatures you targeted or moused over, for the ones the
-- shipped table (creature_displays.json.gz) has none for: WoW: Forever's own creatures
CREATE TABLE IF NOT EXISTS creature_models (npc_id INTEGER PRIMARY KEY, display_id INTEGER, ts INTEGER);
-- what a quest asks for (quest time estimates): enders and objectives ([kind c/o/i, id, count]) as
-- JSON, objective spots {map: [[x, y]]}, the item the giver hands you (not an objective)
CREATE TABLE IF NOT EXISTS quest_objectives (quest_id INTEGER PRIMARY KEY, enders TEXT, objectives TEXT, spots TEXT,
    source_item INTEGER);
-- where quest objective items come from: kind 'c' creature / 'o' object, chance 0 = rate unknown
CREATE TABLE IF NOT EXISTS quest_items (item_id INTEGER, kind TEXT, source_id INTEGER, chance REAL);
CREATE INDEX IF NOT EXISTS quest_items_item ON quest_items(item_id);
-- quests an item starts (looted or handed to you): where that item drops is where the quest begins
CREATE TABLE IF NOT EXISTS quest_starters (item_id INTEGER, quest_id INTEGER);
-- what Blizzard's API says a quest gives, for quests forever-db has no XP for (found 0 = the API
-- doesn't know it): XP, money and reward items as JSON [[item, choice 0/1]]
CREATE TABLE IF NOT EXISTS quest_api (quest_id INTEGER PRIMARY KEY, found INTEGER, xp INTEGER, money INTEGER,
    items TEXT, fetched_at INTEGER);
-- objects quests use (givers, enders, objectives, item sources) and fishing pools, with spawn points
CREATE TABLE IF NOT EXISTS objects (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS object_spawns (object_id INTEGER, map_id INTEGER, x INTEGER, y INTEGER);
CREATE INDEX IF NOT EXISTS object_spawns_obj ON object_spawns(object_id);
-- what a fishing pool gives per catch (1.12 loot tables; quest, test and never-implemented items left out)
CREATE TABLE IF NOT EXISTS pool_loot (object_id INTEGER, item_id INTEGER, chance REAL);
-- travel: world bounds of each map, flight masters and boat/zeppelin docks, and the links between
-- them (flight paths with measured seconds, boats and zeppelins with their average wait)
CREATE TABLE IF NOT EXISTS map_bounds (map_id INTEGER PRIMARY KEY, cont INTEGER, min_x REAL, min_y REAL,
    max_x REAL, max_y REAL);
CREATE TABLE IF NOT EXISTS travel_nodes (id INTEGER PRIMARY KEY, kind TEXT, name TEXT, cont INTEGER, x REAL, y REAL,
    faction TEXT, class TEXT);
CREATE TABLE IF NOT EXISTS travel_links (a INTEGER, b INTEGER, kind TEXT, seconds REAL, wait REAL, measured INTEGER,
    faction TEXT);
-- where recipe items come from beyond the usual drops: every creature drop however rare (kind 'c')
-- and chests and other objects (kind 'o'), from forever-db; chance 0 = rate unknown
CREATE TABLE IF NOT EXISTS recipe_sources (item_id INTEGER, kind TEXT, source_id INTEGER, chance REAL);
CREATE INDEX IF NOT EXISTS recipe_sources_item ON recipe_sources(item_id);
-- learned in game by the addon (src 'mine') or shipped with the app (src 'pack', made from the same
-- recordings): a forever-db download never wipes these. Loot: item n times in `kills` looted corpses
-- (item 0 holds the kills of a creature that only dropped money); what trainers teach and merchants
-- sell, as the game showed them
CREATE TABLE IF NOT EXISTS loot_seen (npc_id INTEGER, item_id INTEGER, n INTEGER, kills INTEGER, src TEXT,
    PRIMARY KEY (npc_id, item_id, src));
CREATE TABLE IF NOT EXISTS trainer_services (npc_id INTEGER, profession_id INTEGER, name TEXT, skill INTEGER,
    cost INTEGER, item_id INTEGER, ts INTEGER, PRIMARY KEY (npc_id, name));
CREATE TABLE IF NOT EXISTS vendor_seen (npc_id INTEGER, item_id INTEGER, price INTEGER, stack INTEGER,
    limited INTEGER, ts INTEGER, PRIMARY KEY (npc_id, item_id));
-- where you saw each NPC: the addon notes where you stand when you talk to one (map units 0-1000).
-- It beats forever-db's spots for that NPC everywhere (places.py)
CREATE TABLE IF NOT EXISTS npc_seen (npc_id INTEGER PRIMARY KEY, map_id INTEGER, x INTEGER, y INTEGER, ts INTEGER);
-- an item's text as the game showed it (the addon reads the tooltip: flavor, Use, Equip, Chance on hit,
-- Teaches): lines JSON [[line type, text]...] ([] = the game has none); src 'mine' (your addon) or 'pack'
CREATE TABLE IF NOT EXISTS item_text_seen (item_id INTEGER PRIMARY KEY, lines TEXT, ts INTEGER, src TEXT);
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
            conn.execute("UPDATE price_daily SET sold=0")  # the daily candles counted them the old way too
            conn.execute("DELETE FROM survival")
            conn.execute("DELETE FROM kv WHERE key LIKE 'vanished:%'")
            conn.execute(f"PRAGMA user_version={SALES_VERSION}")
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES ('daily_sold_recounted', 'true')")
        if not conn.execute("SELECT 1 FROM kv WHERE key='daily_sold_recounted'").fetchone():
            self._recount_daily_sold()
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES ('daily_sold_recounted', 'true')")
        if not conn.execute("SELECT 1 FROM kv WHERE key='daily_sold_own_buys'").fetchone():
            self._recount_own_buy_days()
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES ('daily_sold_own_buys', 'true')")
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='price_history'").fetchone()
        if sql and "WITHOUT ROWID" not in sql[0].upper():
            self._compact_price_history()
        # 1.12: every item that teaches a recipe, not only the first (filled by the next client-table load)
        if "teach_items" not in {r[1] for r in conn.execute("PRAGMA table_info(recipe_meta)")}:
            conn.execute("ALTER TABLE recipe_meta ADD COLUMN teach_items TEXT")
        # 1.12.1: the skill a recipe item needs (filled by the next client-table load)
        if "skill_rank" not in {r[1] for r in conn.execute("PRAGMA table_info(client_items)")}:
            conn.execute("ALTER TABLE client_items ADD COLUMN skill_rank INTEGER")
        # 1.13: an item's flavor text and slot (the next client-table load), and the game text Blizzard's
        # item answer carries (new answers; staticdata.backfill_item_text asks again for the older ones)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(client_items)")}
        for col, kind in (("description", "TEXT"), ("inv_type", "INTEGER")):
            if col not in cols:
                conn.execute(f"ALTER TABLE client_items ADD COLUMN {col} {kind}")
        if "text" not in {r[1] for r in conn.execute("PRAGMA table_info(items)")}:
            conn.execute("ALTER TABLE items ADD COLUMN text TEXT")
        # 1.12: the first-start setup is for new profiles only. Every profile saved before it existed
        # is set up (a profile saved since always carries the flag, so this touches old ones only).
        for user, data in conn.execute("SELECT user, data FROM profiles WHERE data NOT LIKE '%\"setup_done\"%'").fetchall():
            try:
                p = json.loads(data)
            except (TypeError, ValueError):
                continue
            if isinstance(p, dict):
                p["setup_done"] = True
                conn.execute("UPDATE profiles SET data=? WHERE user=?", (json.dumps(p), user))

    def _compact_price_history(self):
        """Once (1.11.1): price history in (house, item, time) order, without the separate
        per-item index that held the same thing again. The same rows; the database gets smaller."""
        conn = self.conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DROP TABLE IF EXISTS price_history_new")
            conn.execute("CREATE TABLE price_history_new (region TEXT, house_id INTEGER, item_key TEXT, ts INTEGER, "
                         "min_price INTEGER, market_value INTEGER, quantity INTEGER, num_auctions INTEGER, "
                         "PRIMARY KEY (region, house_id, item_key, ts)) WITHOUT ROWID")
            conn.execute("INSERT OR REPLACE INTO price_history_new SELECT region, house_id, item_key, ts, min_price, "
                         "market_value, quantity, num_auctions FROM price_history")
            conn.execute("DROP TABLE price_history")   # and its two indexes
            conn.execute("ALTER TABLE price_history_new RENAME TO price_history")
            conn.execute("CREATE INDEX price_history_idx ON price_history(region, house_id, ts)")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        conn.execute("VACUUM")  # hand the freed space back to the disk

    def _recount_daily_sold(self):
        """Once (1.10): the sales migration started the sales table fresh but left the daily
        candles' "sold" counts from the old inference (cancelled and reposted listings counted
        as sales). Recount the days up to the start of sales tracking from the sales table: the
        hours before tracking started count nothing, as they have no proven sales."""
        conn = self.conn
        starts = conn.execute("SELECT region, house_id, MIN(ts) FROM snapshots WHERE coverage>0 "
                              "GROUP BY region, house_id").fetchall()
        for region, house, first in starts:
            last_day = first - first % 86400
            conn.execute("DROP TABLE IF EXISTS temp.daysold")
            conn.execute("CREATE TEMP TABLE daysold AS SELECT item_key, ts - ts % 86400 AS day, SUM(units) AS u "
                         "FROM sales WHERE region=? AND house_id=? AND ts<? GROUP BY item_key, day",
                         (region, house, last_day + 86400))
            conn.execute("CREATE INDEX temp.daysold_key ON daysold(item_key, day)")
            conn.execute("UPDATE price_daily SET sold=COALESCE((SELECT u FROM daysold d WHERE d.item_key=price_daily.item_key "
                         "AND d.day=price_daily.day), 0) WHERE region=? AND house_id=? AND day<=?",
                         (region, house, last_day))
            conn.execute("DROP TABLE temp.daysold")

    def _recount_own_buy_days(self):
        """Once (1.13): your own purchases left the sales table but stayed in the daily candles' "sold"
        counts, so the 1d, 3d and 1w charts counted more sales than the 1h, 3h and 12h ones. Recount
        the days of the items you bought, while the sales table still has the whole day."""
        conn = self.conn
        for region, house, iid in conn.execute("SELECT DISTINCT region, house_id, item_id FROM own_buys "
                                               "WHERE applied=1").fetchall():
            first = conn.execute("SELECT MIN(ts) FROM sales WHERE region=? AND house_id=?", (region, house)).fetchone()[0]
            if first is None:
                continue
            day0 = first - first % 86400 + 86400  # the first whole day the sales table holds
            conn.execute("UPDATE price_daily SET sold=COALESCE((SELECT SUM(s.units) FROM sales s WHERE s.region=? "
                         "AND s.house_id=? AND s.item_key=price_daily.item_key AND s.ts>=price_daily.day AND "
                         "s.ts<price_daily.day+86400), 0) WHERE region=? AND house_id=? AND day>=? AND "
                         "(item_key=? OR item_key LIKE ?)", (region, house, region, house, day0, str(iid), f"{iid}:%"))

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

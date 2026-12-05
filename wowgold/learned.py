"""What the addon learns in game, and the small pack of it that ships with the app.

The addon records (each behind its own switch in the in-game Settings):
  loot      what each creature dropped, per looted corpse (LOOT_OPENED + GetLootSourceInfo, like the
            gathering nodes): WoW: Forever's own creatures mostly have no loot in any database
  trainers  what a trainer teaches, the skill and the cost (the trainer window)
  vendors   what a merchant sells and for how much (the merchant window)
  npcAt     where an NPC stands: where you were when you talked to it (any merchant, trainer, flight
            master, quest, gossip, bank or auction window; recordVendors' switch). It beats
            forever-db's spots for that NPC everywhere (places.py)
The app keeps them in loot_seen, trainer_services, vendor_seen and npc_seen, which a forever-db download
never wipes. Loot fills the creatures forever-db has no loot for (creature_drops with src 'own', and the
Farming tab's mobs and mob_drops), again after every forever-db download. Where you saw NPCs is yours
alone: it never goes into the pack.

The static pack (learned.json.gz, tools/build_learned_pack.py) carries the same facts from the
maintainer's copy, without anything personal (no names, bags, gold, places or times), plus item facts
(GetItemInfo: quality, vendor price, binding), creature levels and elite marks, and enemy moves. It
ships in every package and the update zip; on start the app merges it when it's newer than the one
merged last. Your own trainer and merchant lists win over the pack's; for loot, whichever counted more
corpses.
"""
import gzip
import json
import time
from pathlib import Path

PACK_PATH = Path(__file__).with_name("learned.json.gz")
PACK_VERSION = 1
MAX_NPCS = 5000         # creatures / trainers / merchants read from one SavedVariables file
MAX_ITEMS_PER_NPC = 80
OWN_SRC = "own"         # creature_drops rows made from loot_seen (the web and the addon label them)
MONEY_ITEM = -1         # loot_seen's item -1: the copper you looted (n) from `kills` corpses
BLEND_BELOW = 50        # forever-db's recordings under this many kills: your own loot is pooled in
MONEY_KILLS = 10        # your kills with money counted before your average replaces forever-db's
SWITCHES = ("recordLoot", "recordVendors")  # the in-game record switches: off, their records aren't used


# ---- loot -> the app's loot data ------------------------------------------------------------

def apply_loot(db):
    """Fill the creatures forever-db has no loot for with the loot recorded in game (yours, else the
    pack's: whichever counted more corpses). Run after every import and forever-db download.
    Returns how many creatures it filled."""
    with db.tx():
        ours = [r[0] for r in db.q(f"SELECT DISTINCT npc_id FROM creature_drops WHERE src='{OWN_SRC}'")]
        db.x(f"DELETE FROM creature_drops WHERE src='{OWN_SRC}'")
        for nid in ours:  # creatures filled last time (forever-db had nothing for them)
            for table, col in (("mobs", "id"), ("mob_drops", "npc_id"), ("mob_spawns", "npc_id")):
                db.x(f"DELETE FROM {table} WHERE {col}=?", (nid,))
        best = {}
        for nid, src, kills in db.q("SELECT npc_id, src, MAX(kills) FROM loot_seen GROUP BY npc_id, src"):
            if kills and (kills > best.get(nid, (None, 0))[1] or (kills == best[nid][1] and src == "mine")):
                best[nid] = (src, kills)
        if not best:
            return 0
        looted = {r[0] for r in db.q("SELECT DISTINCT npc_id FROM creature_drops")}
        looted |= {r[0] for r in db.q("SELECT id FROM mobs")}
        creatures = {r[0]: r for r in db.q("SELECT id, name, min_lv, max_lv, rank, fac, gold_avg, gold_min, gold_max, "
                                           "gold_n FROM creatures")}
        filled = 0
        for nid, (src, kills) in best.items():
            c = creatures.get(nid)
            rows = [(i, n) for i, n in db.q("SELECT item_id, n FROM loot_seen WHERE npc_id=? AND src=? AND item_id>0",
                                            (nid, src)) if n]
            if nid in looted or not c or not rows:  # (only money: nothing to list)
                continue
            db.many("INSERT INTO creature_drops VALUES (?,?,?,?,?,?)",
                    [(nid, i, round(min(1.0, n / kills), 5), OWN_SRC, n, kills) for i, n in rows])
            db.x("INSERT OR REPLACE INTO mobs VALUES (?,?,?,?,?,?,?,?,?,?,?)", (*tuple(c), kills))
            db.many("INSERT INTO mob_drops VALUES (?,?,?,?)", [(nid, i, n, kills) for i, n in rows])
            db.x("INSERT INTO mob_spawns SELECT npc_id, map_id, x, y FROM creature_spawns WHERE npc_id=?", (nid,))
            filled += 1
    return filled


# ---- your own records: crafting costs, money per kill and drop rates ------------------------

def record_on(db, key):
    """Whether an in-game record switch (recordLoot, recordVendors) is on. Switched off in game,
    its records aren't used either."""
    kv = getattr(db, "kv_get", None)  # (tools/coverage.py reads a copy without the settings)
    return key not in ((kv("records_off") if kv else None) or ())


def loot_stamp(db):
    """Changes when your loot records (or their switch) change: part of the loot caches' keys."""
    return [db.scalar("SELECT COUNT(*) || ':' || COALESCE(SUM(n), 0) || ':' || COALESCE(SUM(kills), 0) "
                      "FROM loot_seen WHERE src='mine'", default="0"), record_on(db, "recordLoot")]


def own_loot(db):
    """Your own loot records: {npc: {"kills", "items": {item: corpses that had it}, "money": copper,
    "money_kills": corpses it was counted over}}. {} with recordLoot switched off."""
    if not record_on(db, "recordLoot"):
        return {}
    out = {}
    for nid, iid, n, kills in db.q("SELECT npc_id, item_id, n, kills FROM loot_seen WHERE src='mine'"):
        r = out.setdefault(nid, {"kills": 0, "items": {}, "money": 0, "money_kills": 0})
        if iid == MONEY_ITEM:
            r["money"], r["money_kills"] = n or 0, kills or 0
            continue
        r["kills"] = max(r["kills"], kills or 0)
        if iid > 0 and n:
            r["items"][iid] = n
    return out


def money_looted(rec):
    """(copper a kill, kills) from one creature's own_loot record, or None."""
    if not rec or not rec.get("money_kills"):
        return None
    return rec["money"] / rec["money_kills"], rec["money_kills"]


def vendor_prices(db):
    """{item: copper each} you pay at a merchant, as seen in game: the cheapest everyday price (it
    may include your reputation discount). Your own records only: the shipped pack's (time 0) carry
    someone else's discount. {} with recordVendors switched off."""
    if not record_on(db, "recordVendors"):
        return {}
    out = {}
    for iid, price, stack in db.q("SELECT item_id, price, stack FROM vendor_seen WHERE ts>0 AND limited=0 AND price>0"):
        each = price / max(1, stack or 1)
        if iid not in out or each < out[iid]:
            out[iid] = each
    return out


# ---- SavedVariables -> the database ------------------------------------------------------------

def _int(v, lo=0, hi=10 ** 9):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None


def import_saved(app, saved, mtime):
    """Loot, trainer and merchant lists from the addon's SavedVariables -> {what: how many}."""
    out, db = {}, app.db
    sets = saved.get("settings")  # the record switches: off in game, their records aren't used
    off = sets.get("off") if isinstance(sets, dict) else None
    off = sorted(k for k in SWITCHES if isinstance(off, dict) and off.get(k))
    if off != (db.kv_get("records_off") or []):
        db.kv_set("records_off", off)
    loot = saved.get("loot")  # {npc: {k = corpses looted, i = {item: how many}, m = copper from mk corpses}}
    if isinstance(loot, dict):
        rows = []
        for nid, rec in list(loot.items())[:MAX_NPCS]:
            kills = _int((rec or {}).get("k"), 1) if isinstance(rec, dict) else None
            if not _int(nid, 1) or not kills:
                continue
            rows.append((nid, 0, 0, kills))
            mk = _int(rec.get("mk"), 1, kills)  # (counted since 1.12.3: fewer corpses than k)
            if mk:
                rows.append((nid, MONEY_ITEM, _int(rec.get("m")) or 0, mk))
            items = rec.get("i") if isinstance(rec.get("i"), dict) else {}
            for iid, n in list(items.items())[:MAX_ITEMS_PER_NPC]:
                if _int(iid, 1) and _int(n, 1):
                    rows.append((nid, iid, int(n), kills))
        if rows:
            # the addon keeps counting: its totals replace ours unless they went down (a fresh SavedVariables)
            db.many("INSERT INTO loot_seen VALUES (?,?,?,?,'mine') ON CONFLICT(npc_id, item_id, src) DO UPDATE SET "
                    "n=MAX(n, excluded.n), kills=MAX(kills, excluded.kills)", rows)
            out["loot"] = apply_loot(db)
    trainers = saved.get("trainers")  # {npc: {ts, s = {{name, skill line name, skill, cost, item}}}}
    if isinstance(trainers, dict):
        profs = {name.lower(): pid for pid, name in db.q("SELECT id, name FROM professions")}
        rows = []
        for nid, rec in list(trainers.items())[:MAX_NPCS]:
            if not _int(nid, 1) or not isinstance(rec, dict) or not isinstance(rec.get("s"), list):
                continue
            ts = _int(rec.get("ts"), 1) or mtime
            for s in rec["s"][:400]:
                if not isinstance(s, list) or len(s) < 4 or not isinstance(s[0], str) or not s[0]:
                    continue
                pid = profs.get(str(s[1] or "").lower())
                rows.append((nid, pid, s[0][:80], _int(s[2], 0, 1000), _int(s[3]), _int(s[4], 1) if len(s) > 4 else None,
                             ts))
        if rows:
            db.many("INSERT OR REPLACE INTO trainer_services VALUES (?,?,?,?,?,?,?)", rows)
            out["trainers"] = len(rows)
    vendors = saved.get("vendors")  # {npc: {ts, i = {{item, price, stack, available}}}}
    if isinstance(vendors, dict):
        rows = []
        for nid, rec in list(vendors.items())[:MAX_NPCS]:
            if not _int(nid, 1) or not isinstance(rec, dict) or not isinstance(rec.get("i"), list):
                continue
            ts = _int(rec.get("ts"), 1) or mtime
            for x in rec["i"][:200]:
                if isinstance(x, list) and len(x) >= 2 and _int(x[0], 1) and _int(x[1]) is not None:
                    avail = _int(x[3], -1, 10 ** 6) if len(x) > 3 else None
                    rows.append((nid, int(x[0]), int(x[1]), _int(x[2], 1, 1000) if len(x) > 2 else None,
                                 1 if avail is not None and avail >= 0 else 0, ts))
        if rows:
            db.many("INSERT OR REPLACE INTO vendor_seen VALUES (?,?,?,?,?,?)", rows)
            out["vendors"] = len(rows)
    seen = saved.get("npcAt")  # {npc: {map, x, y (map units 0-1000), ts}}: where you talked to it
    if isinstance(seen, dict):
        rows = []
        for nid, rec in list(seen.items())[:MAX_NPCS]:
            if not _int(nid, 1) or not isinstance(rec, list) or len(rec) < 3:
                continue
            mid, x, y = _int(rec[0], 1, 10 ** 6), _int(rec[1], 0, 1000), _int(rec[2], 0, 1000)
            if mid and x is not None and y is not None:
                rows.append((nid, mid, x, y, (_int(rec[3], 1) if len(rec) > 3 else None) or mtime))
        if rows:
            # the newest sighting of each NPC stays
            db.many("INSERT INTO npc_seen VALUES (?,?,?,?,?) ON CONFLICT(npc_id) DO UPDATE SET map_id=excluded.map_id, "
                    "x=excluded.x, y=excluded.y, ts=excluded.ts WHERE excluded.ts >= npc_seen.ts", rows)
            out["npcs_seen"] = len(rows)
    return out


# ---- the static pack ------------------------------------------------------------------------

def make_pack(conn):
    """The pack from a database (a read-only sqlite3 connection to a copy): facts the game told the
    addon, nothing personal. -> dict."""
    def q(sql):
        try:
            return [list(r) for r in conn.execute(sql)]
        except Exception:  # noqa: BLE001 - an older database without the table
            return []
    # loot: per creature, the bigger of your records and an older pack's
    best = {}
    for nid, src, kills in q("SELECT npc_id, src, MAX(kills) FROM loot_seen GROUP BY npc_id, src"):
        if kills and kills > best.get(nid, (None, 0))[1]:
            best[nid] = (src, kills)
    loot = []
    for nid, (src, kills) in sorted(best.items()):
        items = {i: n for i, n, s in q(f"SELECT item_id, n, src FROM loot_seen WHERE npc_id={int(nid)}")
                 if s == src and i > 0 and n}
        loot.append([nid, kills, sorted([i, n] for i, n in items.items())])
    return {
        "v": PACK_VERSION, "made": int(time.time()),
        # GetItemInfo's answers for items the API and the client tables lack: name, quality, vendor price, binding
        "items": q("SELECT id, name, quality, sell_price, binding FROM items WHERE source='addon' ORDER BY id"),
        "creature_facts": q("SELECT npc_id, rank, min_lv, max_lv FROM creature_facts ORDER BY npc_id"),
        "mob_spells": q("SELECT npc_id, spell, n FROM mob_spells ORDER BY npc_id, spell"),
        "loot": loot,
        "trainers": q("SELECT npc_id, profession_id, name, skill, cost, item_id FROM trainer_services "
                      "ORDER BY npc_id, name"),
        "vendors": q("SELECT npc_id, item_id, price, stack, limited FROM vendor_seen ORDER BY npc_id, item_id"),
    }


def write_pack(pack, path=PACK_PATH):
    raw = json.dumps(pack, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    with gzip.GzipFile(filename="", mode="wb", fileobj=open(path, "wb"), mtime=0) as f:
        f.write(raw)
    return Path(path).stat().st_size


def read_pack(path=PACK_PATH):
    try:
        pack = json.loads(gzip.decompress(Path(path).read_bytes()))
    except (OSError, ValueError, EOFError):
        return None
    return pack if isinstance(pack, dict) and pack.get("v") == PACK_VERSION else None


def merge_pack(db, path=PACK_PATH, force=False):
    """On start: merge the shipped pack when it's newer than the one merged last. Your own records
    are never replaced. -> {what: rows} or None when there was nothing new."""
    pack = read_pack(path)
    if not pack:
        return None
    done = db.kv_get("learned_pack") or {}
    if not force and (done.get("made") or 0) >= (pack.get("made") or 0):
        return None
    from . import foreverdb
    out = {}
    with db.tx():
        rows = [r[:5] for r in pack.get("items") or () if isinstance(r, list) and len(r) >= 5 and isinstance(r[0], int)]
        n = 0
        for iid, name, quality, sell, binding in rows:
            if db.scalar("SELECT 1 FROM items WHERE id=? AND source NOT IN ('missing', 'forever-db')", (iid,)):
                continue  # the API's (or your addon's) answer stays
            f = db.one("SELECT item_level, req_level, class_id FROM fdb_items WHERE id=?", (iid,))
            db.x("INSERT OR REPLACE INTO items (id, name, quality, level, required_level, item_class, sell_price, "
                 "binding, source, fetched_at) VALUES (?,?,?,?,?,?,?,?,'addon',?)",
                 (iid, name, quality, f[0] if f else None, f[1] if f else None,
                  foreverdb.ITEM_CLASS.get(f[2]) if f else None, sell, binding, int(pack["made"])))
            n += 1
        out["items"] = n
        facts = [r for r in pack.get("creature_facts") or () if isinstance(r, list) and len(r) >= 4]
        db.many("INSERT INTO creature_facts VALUES (?,?,?,?,?) ON CONFLICT(npc_id) DO UPDATE SET "
                "min_lv=MIN(min_lv, excluded.min_lv), max_lv=MAX(max_lv, excluded.max_lv)",
                [(*r[:4], 0) for r in facts])
        out["creature_facts"] = len(facts)
        spells = [r for r in pack.get("mob_spells") or () if isinstance(r, list) and len(r) >= 3]
        db.many("INSERT INTO mob_spells VALUES (?,?,?,?) ON CONFLICT(npc_id, spell) DO UPDATE SET n=MAX(n, excluded.n)",
                [(*r[:3], 0) for r in spells])
        out["mob_spells"] = len(spells)
        db.x("DELETE FROM loot_seen WHERE src='pack'")
        rows = []
        for r in pack.get("loot") or ():
            if isinstance(r, list) and len(r) >= 3 and isinstance(r[1], int) and r[1] > 0:
                rows.append((r[0], 0, 0, r[1]))
                rows += [(r[0], i, n, r[1]) for i, n in r[2] if isinstance(i, int) and isinstance(n, int)]
        db.many("INSERT OR REPLACE INTO loot_seen VALUES (?,?,?,?,'pack')", rows)
        out["loot"] = len(pack.get("loot") or ())
        # trainer and merchant lists: yours (newer, with a time) stay; the pack fills the rest
        db.many("INSERT OR IGNORE INTO trainer_services VALUES (?,?,?,?,?,?,0)",
                [tuple(r[:6]) for r in pack.get("trainers") or () if isinstance(r, list) and len(r) >= 6])
        db.many("INSERT OR IGNORE INTO vendor_seen VALUES (?,?,?,?,?,0)",
                [tuple(r[:5]) for r in pack.get("vendors") or () if isinstance(r, list) and len(r) >= 5])
        out["trainers"], out["vendors"] = len(pack.get("trainers") or ()), len(pack.get("vendors") or ())
        db.kv_set("learned_pack", {"made": pack["made"], "merged_at": int(time.time())})
    out["loot_filled"] = apply_loot(db)
    return out

"""The price-history snapshot that ships with the app (snapshot/ in the repo and the packages).

A fresh install has no auction data until the background collector has run for days. So the
packages carry a copy of the database: a consistent backup without caches, compressed and cut
into parts under GitHub's 100 MB file limit, with a manifest saying which days of the market it
covers. On first start, when there's no database yet, the app restores it. An existing database
is never touched.

Every number restored this way keeps its original timestamps, so the app shows it as
"pulled from the auction house API between 2 and 5 December", never as live prices.
"""
import hashlib
import json
import lzma
import os
import sqlite3
import time
from pathlib import Path

from . import config

SNAPSHOT_DIR = Path(os.environ.get("WOWGOLD_SNAPSHOT_DIR", config.ROOT / "snapshot"))
MANIFEST = "manifest.json"
PART_BYTES = 90 * 1024 * 1024        # GitHub refuses files over 100 MB
CACHE_TABLES = ("terrain_tiles",)    # rebuilt or shipped separately: not worth the space
# Every key the app writes to the kv table is in exactly one of these three lists (a test checks the
# code for new keys): kept in the snapshot (the market and the game data it goes with), a cache
# (rebuilt, or an error worth retrying), or yours.
MARKET_KV = ("rulesets:%", "house_index:%", "last_refresh", "last_refresh:%", "feed:%", "vanished:%",
             "listings_ts:%",
             "daily_sold_recounted", "daily_sold_own_buys", "signal_scoring_version", "thresholds_meta", "no_vendor_checked", "quest_api_at",
             "foreverdb_meta", "nav")
# (learned_pack: which pack of in-game facts was merged; a fresh install merges the shipped one again)
CACHE_KV = ("wdt:%", "terrain:%", "terrain_error", "terrain_wanted", "foreverdb_error", "thresholds_error",
            "nav_error", "recipe_meta_error", "bonus_names_error", "item_sparse_error", "papertrade_error",
            "learned_pack", "item_text_logged",
            "shared:%")  # this copy's shared-prices state (switch, downloads, checks)
# yours, not the market's: your profile (character, gold, where you are, party), alerts, quest
# results, kill speed, XP, bags, the spots you gathered, your Plan's paper trades, your play sessions
# and your auctions, the app's own update checks, the flight paths you know, your skill caps and the
# names of players in your party or raid. A fresh install starts without them. What your addon
# recorded at trainers, merchants and corpses (with when) is yours too: the shipped pack
# (learned.json.gz) carries the same facts, timeless. So is where you saw each NPC (npc_seen):
# the places you've been, never shipped, and the item text it read in game (item_text_seen).
PERSONAL_TABLES = ("profiles", "alert_events", "node_seen", "stop_visits", "plan_log", "own_buys",
                   "loot_seen", "trainer_services", "vendor_seen", "sessions", "my_auctions", "npc_seen",
                   "item_text_seen")
PERSONAL_KV = ("addon", "alert_state:%", "alerts_stamp", "alerts_error", "quest_results", "combat_stats", "xp_state",
               "xp_calibration", "bag_items", "chart_wanted", "update_check", "update_result", "flights", "prof_caps",
               "party_roster_tried", "my_auctions_ids:%", "records_off", "quests_done")


def _summary(conn):
    """Which days of the market the database covers, per auction house."""
    houses = {}
    for region, hid, lo, hi, n in conn.execute(
            "SELECT region, house_id, MIN(ts), MAX(ts), COUNT(DISTINCT ts / 3600) FROM snapshots GROUP BY region, house_id"):
        houses[f"{region}:{hid}"] = {"from": lo, "to": hi, "snapshots": n}
    lo = min((h["from"] for h in houses.values()), default=None)
    hi = max((h["to"] for h in houses.values()), default=None)
    return {"from": lo, "to": hi, "houses": houses,
            "price_points": conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0],
            "sales_rows": conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]}


def make(src, out_dir, version="", log=print, preset=6):
    """Back up `src` (opened read-only, so a running app is never disturbed), drop caches,
    compact, compress and split into out_dir. Returns the manifest."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / "snapshot.tmp.db"
    if tmp.exists():
        tmp.unlink()
    s = sqlite3.connect(f"file:{Path(src).resolve()}?mode=ro", uri=True)
    d = sqlite3.connect(str(tmp))
    s.backup(d)
    s.close()
    for t in CACHE_TABLES + PERSONAL_TABLES:
        d.execute(f"DELETE FROM {t}")
    for pat in CACHE_KV + PERSONAL_KV:
        d.execute("DELETE FROM kv WHERE key LIKE ?", (pat,))
    # indexes are rebuilt by the schema on first open: no need to ship them
    for (name,) in d.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall():
        d.execute(f"DROP INDEX {name}")
    d.commit()
    summary = _summary(d)
    d.execute("VACUUM")
    d.close()
    raw = tmp.stat().st_size
    log(f"database copy: {raw / 1e6:.0f} MB, compressing…")
    for old in out_dir.glob("wowgold.db.xz.*"):
        old.unlink()
    h = hashlib.sha256()
    parts, part, written = [], None, 0
    comp = lzma.LZMACompressor(preset=preset)

    def emit(chunk):
        nonlocal part, written
        while chunk:
            if part is None or written >= PART_BYTES:
                if part:
                    part.close()
                name = f"wowgold.db.xz.{len(parts) + 1:03d}"
                parts.append(name)
                part, written = open(out_dir / name, "wb"), 0
            take = chunk[:PART_BYTES - written]
            part.write(take)
            written += len(take)
            chunk = chunk[len(take):]

    with open(tmp, "rb") as f:
        while True:
            block = f.read(4 * 1024 * 1024)
            if not block:
                break
            h.update(block)
            emit(comp.compress(block))
    emit(comp.flush())
    part.close()
    tmp.unlink()
    manifest = {"made": int(time.time()), "app_version": version, "bytes": raw, "sha256": h.hexdigest(),
                "parts": parts, "compressed": sum((out_dir / p).stat().st_size for p in parts),
                "source": "Blizzard auction house API (hourly snapshots collected by WoW Gold Finder)", **summary}
    (out_dir / MANIFEST).write_text(json.dumps(manifest, indent=1))
    log(f"snapshot: {len(parts)} part(s), {manifest['compressed'] / 1e6:.0f} MB, covers "
        f"{time.strftime('%d %b %H:%M', time.localtime(summary['from']))} → "
        f"{time.strftime('%d %b %H:%M', time.localtime(summary['to']))}" if summary["from"] else "snapshot: empty")
    return manifest


def manifest(snapshot_dir=None):
    try:
        return json.loads((Path(snapshot_dir or SNAPSHOT_DIR) / MANIFEST).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def restore_if_missing(db_path, snapshot_dir=None, log=print):
    """First start: no database yet and a snapshot ships with the app -> restore it. Returns
    the manifest when it did, else None. Never overwrites an existing database."""
    db_path = Path(db_path)
    snap = Path(snapshot_dir or SNAPSHOT_DIR)
    m = manifest(snap)
    if db_path.exists() or not m or not m.get("parts"):
        return None
    config.guard(db_path)
    if any(not (snap / p).exists() for p in m["parts"]):
        log("The bundled price history is incomplete (a part is missing): starting with an empty database.")
        return None
    when = (f" ({time.strftime('%d %b', time.localtime(m['from']))} – {time.strftime('%d %b %Y', time.localtime(m['to']))})"
            if m.get("from") else "")
    log(f"First start: unpacking the bundled price history{when}…")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".restore.tmp")
    dec, h = lzma.LZMADecompressor(), hashlib.sha256()
    with open(tmp, "wb") as out:
        for p in m["parts"]:
            with open(snap / p, "rb") as f:
                while True:
                    block = f.read(4 * 1024 * 1024)
                    if not block:
                        break
                    data = dec.decompress(block)
                    h.update(data)
                    out.write(data)
    if h.hexdigest() != m["sha256"]:
        tmp.unlink()
        log("The bundled price history is damaged (checksum mismatch): starting with an empty database.")
        return None
    tmp.replace(db_path)
    log(f"Restored {m.get('price_points', 0):,} price points from {len(m.get('houses', {}))} auction houses. "
        "They are history, not live prices: the app shows their dates.")
    return m

"""Coverage audit: is every item, creature, quest, place, path, gathering node and recipe the app knows
complete, and does it reach the web app and the in-game addon?

    python3 tools/coverage.py [--db data/wowgold.db] [--no-exports] [--json FILE] [--examples N]

The database is never written: it's copied (SQLite backup of a read-only connection) into a temporary
folder first, and the app's exports (Data.lua, Bestiary.lua, Nav.lua, the web API's answers) are built
from that copy in memory. Nothing is written into WoW.

For each class the report gives: total, complete, and the gaps by reason. A reason listed in
EXCEPTIONS is a named exception: a gap no source can fill, with why. Everything else is a gap to fix.
"""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# gaps no source can fill (named exceptions), with the reason shown in the report
EXCEPTIONS = {
    "items: vendor price unknown until seen in game":
        "a WoW: Forever item that Blizzard's API answers 404 for and the game client's item table lacks: "
        "the addon reads it from the game the first time it's shown (GetItemInfo)",
    "items: no name until seen in game":
        "WoW: Forever's newest items (made by its new recipes, rewards of its new quests): forever-db has no "
        "name, Blizzard's API answers 404 and the client table lacks them; the addon reads the name in game "
        "and the web app shows it after the next sync",
    "creatures: no spawn point in any source":
        "summoned or scripted creatures (quest events, totems, wards): forever-db has no place for them",
    "quests: objective creature or object has no spawn point":
        "summoned for an escort or event: forever-db has no place for it",
    "quests: objective item only from summoned creatures or objects":
        "it drops from a creature or object an event or script summons (a gong, a ritual): no spot in any source",
    "quests: objective item made by a script or spell":
        "made by using another item or talking to someone (a sample, a whistle, a ticket): no loot table lists it",
    "creatures: no level in any source (the addon records it in game)":
        "WoW: Forever's own creatures that forever-db gives no level (Blizzard's API answers 404 for creatures): "
        "the addon saves it the first time you target, mouse over or see the creature's nameplate",
    "creatures: no elite or rare mark in any source (the addon records it in game)":
        "mostly WoW: Forever's own creatures (ids from 200000): forever-db has no rank and Blizzard's API answers "
        "404; shown as normal until the addon saves the mark the first time you target, mouse over or see it",
    "creatures: only a rough spot on the whole continent's map":
        "creatures a script summons (Serpentbloom Snake and Cloned Ectoplasm in Wailing Caverns, Mistress "
        "Natalia Mar'alith in Silithus): forever-db marks them only on the Kalimdor map, and no quest needs them",
    "creatures: only in a battleground":
        "Alterac Valley, Arathi Basin and Warsong Gulch creatures: the app never sends you into a battleground",
    "creatures: no loot recorded or in the 1.12 tables":
        "nobody recorded a kill and the 1.12 loot tables list nothing (wards, totems, event creatures)",
    "creatures: no 3D model in any source (the addon records it in game)":
        "creatures cMaNGOS classic-db lacks (WoW: Forever's own, ids from 200000, and a few it took from later "
        "expansions) and that aren't named like a classic creature with one model: the Enemies tab asks the game "
        "to draw it by creature, and the addon saves its model the first time you target or mouse over it",
    "quests: no giver in any source":
        "started by an event, an escort or a server script: forever-db (QuestieDB) names no giver or item",
    "places: vendor has no spawn point":
        "a summoned or event vendor: forever-db has no place for it",
    "places: trainer has no spawn point":
        "a trainer forever-db has no place for",
    "quests: giver has no spawn point":
        "the giver is summoned by an event or script: forever-db has no spot for it (dungeon ones are "
        "placed at the dungeon's entrance)",
    "quests: starts from an item no source says where to get":
        "no giver, and forever-db names no creature, object, container or quest for the item that starts it "
        "(raid and dungeon trophies such as the Head of Onyxia, items from removed events)",
    "quests: starts from an item whose source has no spot":
        "the item that starts it comes from a creature, object or quest ender forever-db has no spot for",
    "quests: no ender in any source":
        "event, gossip (<CHANGE TO GOSSIP>) or removed quests: forever-db (QuestieDB) names no one to hand them in to",
    "quests: a turn-in: nothing to do but talk to someone":
        "giver and ender are known, and no source lists an objective: letters, reports and follow-ups you "
        "hand straight in",
    "quests: no objectives in any source":
        "never offered on WoW: Forever (no giver and no ender either): no source describes it",
    "quests: ender has no spawn point":
        "handed in to a summoned or scripted creature forever-db has no spot for",
    "quests: no reward recorded":
        "neither forever-db nor Blizzard's API lists a reward: quests that give only reputation or a follow-up",
    "quests: gives no XP (Blizzard's API agrees)":
        "turn-ins, festivals, crafting writs, reputation and level-60 quests with no money either: the quest "
        "list ranks by XP or gold, so quests that give neither aren't in it",
    "quests: no XP in forever-db, and Blizzard's API doesn't know the quest":
        "neither source has the quest's rewards (removed or never-implemented quests)",
    "quests: for another race or class than this character":
        "the addon and the web app are built for this character; your other characters get theirs",
    "quests: needs an earlier quest this character can't take":
        "its earlier quest is another race's or class's, or opens only above level 60",
    "quests: needs an earlier quest above this character's level (sent once you reach it)":
        "its earlier quest opens only at a higher level: the app sends it to the addon once the addon reports "
        "that level",
    "quests: only a hostile or other-faction creature gives it":
        "you can't talk to the giver on this faction",
    "drops: classic rate ruled out by the Forever kills":
        "forever-db's 1.12 table gives a rate the creature's own recorded kills rule out (never seen in "
        "20+ kills where that rate would show it with 99% odds): left out of its loot and gold an hour",
    "zones: a second map id for a zone (its data is under the other id)":
        "WoW: Forever's Zephras Isle has two map ids with the same ground; every spawn, level and faction "
        "is under the first",
    "zones: no level range (city or battleground)":
        "capitals and battlegrounds have no level range in the game",
    "pathing: city (buildings, not terrain)":
        "capital cities' streets and halls are buildings: the game's terrain files don't hold them",
    "pathing: instanced map":
        "battlegrounds and instanced maps: the app never sends you there on foot",
    "gathering: node kind never spawns in the world":
        "an unused or dungeon-only node kind: forever-db has no spawn point for it",
    "gathering: zone has no water to fish":
        "no fishable water in the zone",
    "gathering: a quest object: gives only its quest item":
        "Serpentbloom (Wailing Caverns) and the Beached Sea Creatures (Darkshore): an herb lock with no skill "
        "that hands out a quest item, not loot",
    "gathering: no catch table in any source":
        "Moonglade's lake: forever-db has no fishing tables, and no community source gives its catch",
    "gathering: skinnable creature with no spawn point":
        "forever-db has no spot for them, not even inside a dungeon (Deviate Moccasin, Hakkari Bloodkeeper and a "
        "few of WoW: Forever's own creatures)",
    "gathering: skinnable only inside a dungeon":
        "skinning routes are open-world loops; the creature is in the encyclopedia with its dungeon",
    "professions: recipe item with no known source":
        "the recipe item isn't sold, dropped or rewarded in any source (removed or event recipes)",
    "professions: learned from a trainer":
        "no recipe item: trainers teach it (cMaNGOS classic-db, or a trainer list the addon read)",
    "professions: learned from a quest":
        "no recipe item: a quest teaches it (cMaNGOS classic-db)",
    "professions: learned with the profession":
        "no recipe item: you know it once you learn the profession (the client's SkillLineAbility)",
    "professions: every recipe item is missing from the Forever client":
        "only Classic Era or Season of Discovery data has the recipe item: it can't be learned on WoW: Forever "
        "(the app says \"Not on Forever\")",
}

CITIES = {1453, 1454, 1455, 1456, 1457, 1458}
INSTANCED_TYPES = {6}  # battlegrounds, instanced maps
CRAFTING = {164, 165, 171, 185, 186, 197, 202, 333, 129, 755}  # crafting skill lines (smelting under Mining)
DRY_ZONES = {1427, 1430}  # Searing Gorge (lava), Deadwind Pass: no fishable water
NO_CATCH_TABLE = {1450}   # Moonglade: a lake, but no source gives its fishing level or catch


class Cls:
    """One entity class: total, complete, gaps by reason (with a few example ids)."""

    def __init__(self, name):
        self.name, self.total, self.complete = name, 0, 0
        self.gaps = defaultdict(list)  # reason -> ids
        self.notes = []

    def check(self, eid, missing):
        """missing: the reasons this entity isn't complete ([] = complete)."""
        self.total += 1
        if not missing:
            self.complete += 1
        for r in dict.fromkeys(missing):
            self.gaps[r].append(eid)

    def to_dict(self, examples=5):
        out = {"total": self.total, "complete": self.complete, "gaps": {}, "exceptions": {}}
        for reason, ids in sorted(self.gaps.items(), key=lambda kv: -len(kv[1])):
            key = f"{self.name}: {reason}"
            into = out["exceptions"] if key in EXCEPTIONS else out["gaps"]
            into[reason] = {"n": len(ids), "examples": ids[:examples]}
            if key in EXCEPTIONS:
                into[reason]["why"] = EXCEPTIONS[key]
        if self.notes:
            out["notes"] = self.notes
        return out


def _ids(conn, sql, params=()):
    return {r[0] for r in conn.execute(sql, params) if r[0] is not None}


def _rows(conn, sql, params=()):
    return conn.execute(sql, params).fetchall()


def _maybe_ids(conn, sql):
    """_ids, or nothing when an older database lacks the table."""
    try:
        return _ids(conn, sql)
    except sqlite3.OperationalError:
        return set()


def _gathering_json():
    return json.loads((ROOT / "wowgold" / "gathering.json").read_text())


def _terrain_zones():
    """Zone ids with a walkable-ground grid: the bundle that ships with the app."""
    from wowgold import terrain
    return {int(k) for k in (terrain.bundled().get("zones") or {}) if str(k).isdigit()}


# ---- the classes ---------------------------------------------------------------------------------

def item_universe(conn):
    """{source group: {item ids}}: every item the app shows anywhere."""
    out = {"auction house": _ids(conn, "SELECT DISTINCT CAST(item_key AS INTEGER) FROM price_history")
           | _ids(conn, "SELECT DISTINCT item_id FROM listings")}
    rec = set()
    for ci, ai, hi, rg in _rows(conn, "SELECT crafted_item, alliance_item, horde_item, reagents FROM recipes"):
        rec |= {x for x in (ci, ai, hi) if x}
        rec |= {r[0] for r in json.loads(rg or "[]") if r and r[0]}
    # (the game client's recipe table also lists other seasons' recipes: only the ones Forever has)
    rec |= _ids(conn, "SELECT teach_item FROM recipe_meta WHERE teach_item IS NOT NULL "
                      "AND recipe_id IN (SELECT id FROM recipes)")
    out["recipes"] = rec
    out["quest rewards"] = _ids(conn, "SELECT item_id FROM quest_rewards")
    try:
        out["quest rewards"] |= _ids(conn, "SELECT item_id FROM quest_starters")
    except sqlite3.Error:
        pass
    out["loot"] = _ids(conn, "SELECT item_id FROM creature_drops") | _ids(conn, "SELECT item_id FROM mob_drops")
    out["containers"] = (_ids(conn, "SELECT container_id FROM container_loot")
                         | _ids(conn, "SELECT item_id FROM container_loot"))
    out["vendors"] = _ids(conn, "SELECT item_id FROM vendor_items")
    g = _gathering_json()
    gath = (_ids(conn, "SELECT item_id FROM node_loot") | _ids(conn, "SELECT item_id FROM pool_loot")
            | _ids(conn, "SELECT item_id FROM skin_sources"))
    for n in (g.get("nodes") or {}).values():
        gath |= {int(y[0]) for y in n.get("yield") or () if y}
    for tier in (g.get("fishing") or {}).get("tiers") or ():
        gath |= {int(c[0]) for c in tier.get("catch") or ()}
    out["gathering"] = gath
    return out


def audit_items(conn, items, exports=None):
    """Every item: a name (not "Item #N"), quality, vendor price, and price history and a chart where
    it trades. items: the app's item lookup (staticdata.load_items)."""
    c = Cls("items")
    groups = item_universe(conn)
    every = set().union(*groups.values())
    traded = groups["auction house"]
    charts = None
    if exports and exports.get("charts") is not None:
        charts = exports["charts"]
    history = defaultdict(set)  # item -> keys with history in the chart window
    charted = set()  # items with a chart (a gear variant without its own opens the item's chart)
    if charts is not None:
        for k, in _rows(conn, "SELECT DISTINCT item_key FROM price_history WHERE ts>=?", (exports["chart_since"],)):
            history[int(k.split(":")[0])].add(k)
        charted = {int(k.split(":")[0]) for k in charts if k.split(":")[0].isdigit()}
    by_group = {g: Cls(g) for g in groups}
    asked = set(((exports or {}).get("data") or {}).get("unknown") or ())  # the addon reads these in game
    for iid in sorted(every):
        it = items.get(iid) or {}
        miss = []
        name = it.get("name")
        if not name or name.startswith("Item #"):
            miss.append("no name until seen in game" if iid in asked else "no name")
        if not it.get("quality"):
            miss.append("no quality")
        if it.get("sell_price") is None or it.get("source") in (None, "missing", "forever-db", "recipe"):
            miss.append("vendor price unknown until seen in game" if it.get("name") else "vendor price unknown")
        if iid in traded and charts is not None:
            if history.get(iid) and iid not in charted:
                miss.append("chart doesn't reach the addon")
        c.check(iid, miss)
        for g, ids in groups.items():
            if iid in ids:
                by_group[g].check(iid, miss)
    c.notes.append({g: {"total": x.total, "complete": x.complete} for g, x in by_group.items()})
    return c


def _entrances(conn):
    """{creature: entrance map} for creatures only inside a dungeon with a known entrance."""
    at = {r[0]: r[1] for r in _rows(conn, "SELECT area_id, map_id FROM dungeons WHERE map_id IS NOT NULL AND x IS NOT NULL")}
    return {nid: at[d] for nid, d in _rows(conn, "SELECT id, dungeon FROM creatures WHERE dungeon IS NOT NULL") if d in at}


def audit_creatures(conn, exports=None, zones=None, items=None):
    """Every creature: name, level, elite/rare, faction or hostility, spawn points (zone + spot) or
    the dungeon it's in, loot (creatures you fight), skinning (skinnable ones)."""
    from wowgold import bestiary, farming
    c = Cls("creatures")
    zones = zones or {}
    items = items or {}
    cre = {r[0]: r for r in _rows(conn, "SELECT id, name, min_lv, max_lv, rank, fac, kills, gold_n FROM creatures")}
    # rank and levels the addon saw in game fill what forever-db lacks
    for nid, rank, lo, hi in _rows(conn, "SELECT npc_id, rank, min_lv, max_lv FROM creature_facts"):
        if nid in cre:
            r = cre[nid]
            cre[nid] = (r[0], r[1], r[2] if r[2] is not None or r[3] is not None else lo,
                        r[3] if r[2] is not None or r[3] is not None else hi, r[4] if r[4] is not None else rank) + r[5:]
    spawns = defaultdict(lambda: defaultdict(int))
    for nid, mid, n in _rows(conn, "SELECT npc_id, map_id, COUNT(*) FROM creature_spawns GROUP BY npc_id, map_id"):
        spawns[nid][mid] = n
    entrance = _entrances(conn)
    continents = _ids(conn, "SELECT map_id FROM zones WHERE type=2")
    battlegrounds = {m for m, t in _rows(conn, "SELECT map_id, type FROM zones") if t in INSTANCED_TYPES}
    # the drops the encyclopedia shows: no quest items, no classic rate the Forever kills rule out,
    # no random world drops (valued per level instead; greys a merchant buys stay)
    bdata = bestiary.load(_DBShim(conn))
    world = farming.load_world(_DBShim(conn))
    drops = {nid: sum(1 for d in ds if d[0] not in world or (items.get(d[0]) or {}).get("quality") == "POOR")
             for nid, ds in bdata["drops"].items()}
    looted = _ids(conn, "SELECT npc_id FROM creature_drops")
    skin = _ids(conn, "SELECT npc_id FROM skin_sources")
    # creatures the app refers to elsewhere: quest givers / enders / objectives, vendors, trainers,
    # skinnable creatures, creatures with recorded loot
    ref = set()
    for (g,) in _rows(conn, "SELECT givers FROM quests"):
        ref |= {int(x[1:]) for x in json.loads(g or "[]") if x[:1] == "c" and x[1:].isdigit()}
    for (e,) in _rows(conn, "SELECT enders FROM quest_info"):
        ref |= {int(x[1:]) for x in json.loads(e or "[]") if x[:1] == "c" and x[1:].isdigit()}
    for (o,) in _rows(conn, "SELECT objectives FROM quest_objectives"):
        ref |= {x[1] for x in json.loads(o or "[]") if x and x[0] == "c"}
    ref |= _ids(conn, "SELECT npc_id FROM vendor_items") | _ids(conn, "SELECT npc_id FROM trainers") | skin
    ref |= _ids(conn, "SELECT id FROM mobs")
    bmobs = (exports or {}).get("bestiary")
    # 3D models: shipped (classic-db), noted by the addon in game, or a classic look-alike's
    from wowgold import staticdata
    shipped, alike = staticdata.creature_displays(), staticdata.creature_lookalikes()
    try:
        learned = _ids(conn, "SELECT npc_id FROM creature_models WHERE display_id > 0")
    except sqlite3.Error:
        learned = set()
    models = Counter()
    hostile_n = 0
    for nid in sorted(set(cre) | ref):
        r = cre.get(nid)
        if r is None:
            c.check(nid, ["no spawn point in any source"])
            continue
        _id, name, lo, hi, rank, fac, kills, gold_n = r
        miss = []
        if not name:
            miss.append("no name")
        if lo is None and hi is None:
            miss.append("no level in any source (the addon records it in game)")
        placed = {m: n for m, n in spawns.get(nid, {}).items() if not zones or m in zones}
        inside = entrance.get(nid) in zones if zones else nid in entrance
        if not spawns.get(nid) and not inside:
            miss.append("no spawn point in any source")
        elif zones and not placed and not inside:
            miss.append("only a rough spot on the whole continent's map" if set(spawns[nid]) <= continents
                        else "only in a battleground" if set(spawns[nid]) <= battlegrounds
                        else "spawns only on maps the app has no size for")
        fight = bestiary.hostile({"fac": fac, "sub": None, "kills": kills, "gold_n": gold_n}, "horde", nid in looted) or \
            bestiary.hostile({"fac": fac, "sub": None, "kills": kills, "gold_n": gold_n}, "alliance", nid in looted)
        if fight and not fac:
            hostile_n += 1
            if rank is None:
                miss.append("no elite or rare mark in any source (the addon records it in game)")
            if not drops.get(nid) and nid not in looted:
                miss.append("no loot recorded or in the 1.12 tables")
        # the encyclopedia's creatures (its model box): the ones it got, or any placed one you can fight
        if (nid in bmobs) if bmobs is not None else (fight and (spawns.get(nid) or inside)):
            model =("noted in game" if nid in learned else "shipped" if nid in shipped
                     else "classic look-alike" if nid in alike else "none")
            models[model] += 1
            if model == "none":
                miss.append("no 3D model in any source (the addon records it in game)")
        if nid in skin and not placed and not inside:
            miss.append("skinnable but not placed")
        if bmobs is not None and fight and not fac and nid not in bmobs and (spawns.get(nid) or inside):
            miss.append("doesn't reach the addon's encyclopedia")
        if bmobs is not None and nid in bmobs:
            fields = bmobs[nid].split("|")
            sent_drops = len([x for x in fields[12].split(";") if x]) if len(fields) > 12 else 0
            if sent_drops < drops.get(nid, 0):
                miss.append("drops cut short in the addon")
            sent_spots = len([x for x in (fields[13].split(":", 1)[1] if ":" in fields[13] else "").split(".") if x]) // 2 \
                if len(fields) > 13 else 0
            main = max(placed.values()) if placed else 0
            if sent_spots < main:
                miss.append("spawn points cut short in the addon")
        c.check(nid, miss)
    c.notes.append({"hostile": hostile_n, "skinnable": len(skin), "inside a dungeon (placed at its entrance)":
                    sum(1 for n in entrance if not spawns.get(n))})
    c.notes.append({"3D models of the encyclopedia's creatures": dict(models)})
    return c


def audit_drop_rates(conn):
    """Every creature drop (not quest items): a rate from Forever's kill recordings, or the 1.12
    table's rate where the creature's own recorded kills don't rule it out. Also checks forever-db's
    45% classic rates (the app agent found 41 rows): see the notes."""
    from wowgold import bestiary, farming
    c = Cls("drops")
    bdata = bestiary.load(_DBShim(conn))
    quest_items = _ids(conn, farming.QUEST_ITEMS)
    names = {r[0]: r[1] for r in _rows(conn, "SELECT id, name FROM creatures")}
    inames = dict(_rows(conn, "SELECT id, name FROM fdb_items"))
    at45 = Counter()
    for nid, iid, ch, src, kills in _rows(conn, "SELECT npc_id, item_id, chance, src, kills FROM creature_drops"):
        if src == "db" and abs((ch or 0) - 0.45) < 1e-6:
            at45["quest item (drops only on the quest)" if iid in quest_items else
                 "ruled out by the Forever kills" if (nid, iid) in bdata["ruled_out"] else "kept (no recordings say otherwise)"] += 1
        if iid in quest_items:
            continue
        if (nid, iid) in bdata["ruled_out"]:
            ch0, k = bdata["ruled_out"][(nid, iid)]
            c.check(f"{names.get(nid, nid)} -> {inames.get(iid, iid)} ({ch0:.0%}, 0 of {k} kills)",
                    ["classic rate ruled out by the Forever kills"])
        else:
            c.check(f"{nid}:{iid}", [])
    c.notes.append({"classic 45% rows": dict(at45)})
    return c


def _placed(ref, cre_maps, obj_maps, zones):
    kind, gid = ref[:1], ref[1:]
    if not gid.isdigit():
        return False
    maps = (cre_maps if kind == "c" else obj_maps if kind == "o" else {}).get(int(gid)) or ()
    return any(m in zones for m in maps)


def audit_quests(conn, zones, exports=None, faction=None):
    """Every quest: level, who can take it, giver and ender with their places, objectives with places,
    rewards; and whether it reaches the web app and the addon."""
    from wowgold import world
    c = Cls("quests")
    cre_maps = defaultdict(set)
    for nid, mid in _rows(conn, "SELECT DISTINCT npc_id, map_id FROM creature_spawns"):
        cre_maps[nid].add(mid)
    for nid, mid in _entrances(conn).items():  # inside a dungeon: placed at its entrance
        cre_maps[nid].add(mid)
    obj_maps = defaultdict(set)
    for oid, mid in _rows(conn, "SELECT DISTINCT object_id, map_id FROM object_spawns"):
        obj_maps[oid].add(mid)
    for oid, mid in _rows(conn, "SELECT DISTINCT object_id, map_id FROM gather_spawns"):
        obj_maps[oid].add(mid)
    item_src = defaultdict(set)  # quest item -> "c123" / "o45"
    for iid, kind, sid in _rows(conn, "SELECT item_id, kind, source_id FROM quest_items"):
        item_src[iid].add(f"{kind}{sid}")
    for nid, iid in _rows(conn, "SELECT npc_id, item_id FROM creature_drops"):
        item_src[iid].add(f"c{nid}")
    for nid, iid in _rows(conn, "SELECT npc_id, item_id FROM vendor_items"):
        item_src[iid].add(f"c{nid}")  # bought from a vendor
    for oid, iid in _rows(conn, "SELECT object_id, item_id FROM node_loot"):
        item_src[iid].add(f"o{oid}")  # gathered
    for oid, iid in _rows(conn, "SELECT object_id, item_id FROM pool_loot"):
        item_src[iid].add(f"o{oid}")  # fished from a pool
    # crafted, or bought at the auction house: no walk to a spot, but you can get it
    # (or handed to you by another quest, or found in a container you get)
    obtainable = (_ids(conn, "SELECT crafted_item FROM recipes")
                  | _ids(conn, "SELECT DISTINCT CAST(item_key AS INTEGER) FROM price_history")
                  | _ids(conn, "SELECT item_id FROM quest_rewards") | _ids(conn, "SELECT item_id FROM container_loot"))
    for (its,) in _rows(conn, "SELECT items FROM quest_api WHERE items IS NOT NULL"):
        obtainable |= {x[0] for x in json.loads(its)}
    starters = defaultdict(set)  # quest -> items that start it
    try:
        for iid, qid in _rows(conn, "SELECT item_id, quest_id FROM quest_starters"):
            starters[qid].add(iid)
    except sqlite3.OperationalError:
        pass
    races = {r[0]: r[1] for r in _rows(conn, "SELECT quest_id, races FROM quest_reqs")}
    info = {r[0]: (json.loads(r[1] or "[]"), r[2]) for r in _rows(conn, "SELECT quest_id, enders, objective FROM quest_info")}
    objs = {r[0]: (json.loads(r[1] or "[]"), json.loads(r[2] or "{}") if r[2] else {})
            for r in _rows(conn, "SELECT quest_id, objectives, spots FROM quest_objectives")}
    rewarded = _ids(conn, "SELECT quest_id FROM quest_rewards") | _ids(conn, "SELECT quest_id FROM quest_api WHERE items IS NOT NULL")
    api = {r[0]: r[1:] for r in _rows(conn, "SELECT quest_id, found, xp FROM quest_api")}
    reach_web = (exports or {}).get("web_quests")
    reach_addon = (exports or {}).get("addon_quests")
    why_not = _why_not_listed(conn, faction, (exports or {}).get("char") or (None, None),
                              (exports or {}).get("level")) if faction else None
    for q in sorted(world.load_quests(_DBShim(conn)), key=lambda q: q["id"]):
        qid, name, level, min_level, xp, money = q["id"], q["name"], q["level"], q["min"], q["xp"], q["money"]
        givers = json.dumps(q["givers"])
        miss = []
        if not name:
            miss.append("no name")
        elif name.startswith("<") or "UNUSED" in name:
            miss.append("a placeholder quest (<UNUSED>, <TXT>, <TEST>) listed as a quest")
        if not level:
            miss.append("no level")
        g = [x for x in json.loads(givers or "[]") if isinstance(x, str)]
        if not g and not starters.get(qid):
            miss.append("no giver in any source")
        elif g and not any(_placed(x, cre_maps, obj_maps, zones) for x in g) and not starters.get(qid):
            miss.append("giver has no spawn point")
        enders, objective = info.get(qid, ([], None))
        if not enders:
            miss.append("no ender in any source")
        elif not any(_placed(x, cre_maps, obj_maps, zones) for x in enders):
            miss.append("ender has no spawn point")
        ob, spots = objs.get(qid, ([], {}))
        if not ob and not objective:
            miss.append("a turn-in: nothing to do but talk to someone" if (g or starters.get(qid)) and enders else
                        "no objectives in any source")
        for o in ob:
            kind, oid = o[0], o[1]
            if kind in ("c", "o"):
                ok = _placed(f"{kind}{oid}", cre_maps, obj_maps, zones)
            else:
                ok = oid in obtainable or any(_placed(s, cre_maps, obj_maps, zones) for s in item_src.get(oid, ()))
            if not ok and not any(int(m) in zones for m in spots if str(m).isdigit()):
                if kind in ("c", "o"):
                    miss.append("objective creature or object has no spawn point")
                elif item_src.get(oid):
                    miss.append("objective item only from summoned creatures or objects")
                else:
                    miss.append("objective item made by a script or spell")
                break
        if not xp and not money and qid not in rewarded:
            miss.append("no reward recorded")
        if not xp and not money:  # (money and no XP: a turn-in to repeat, listed by gold)
            a = api.get(qid)
            miss.append("gives no XP (Blizzard's API agrees)" if a and a[0] else
                        "no XP in forever-db, and Blizzard's API doesn't know the quest" if a else
                        "no XP in forever-db (Blizzard's API not asked yet)")
        if faction and world.race_ok(races.get(qid), faction):
            web_miss = reach_web is not None and qid not in reach_web
            addon_miss = reach_addon is not None and qid not in reach_addon
            if web_miss or addon_miss:
                reason = why_not(q)
                if reason is not None:
                    if reason:
                        miss.append(reason)  # the quest list leaves it out on purpose, for this reason
                else:
                    if web_miss:
                        miss.append("doesn't reach the web app")
                    if addon_miss:
                        miss.append("doesn't reach the addon")
        c.check(qid, miss)
    c.notes.append({"level estimated (no source has it: the level you can pick it up at)": len(_ids(
        conn, "SELECT id FROM quests WHERE COALESCE(level, 0) = 0 AND min_level > 0"))})
    return c


def _why_not_listed(conn, faction, char, level=None):
    """f(quest) -> why the quest list leaves a quest of your faction out on purpose (the same checks
    as world.quests), or None when it should be listed."""
    from wowgold import bestiary, world
    cls, race = char
    shim = _DBShim(conn)
    qs = world.load_quests(shim)
    reqs = world.load_quest_reqs(shim)
    starters = world.load_quest_starters(shim)
    starter_src = world.load_starter_sources(shim)
    data = bestiary.load(shim)
    shut = world.prereq_check({q["id"]: q for q in qs}, reqs, faction, cls, race)

    def why(q):
        r = reqs.get(q["id"]) or {}
        if not world.race_ok(r.get("races"), faction, race) or not world.class_ok(r.get("classes"), cls):
            return "for another race or class than this character"
        if not q["name"] or not q["level"] or not (q["xp"] or q["money"]):
            return ""  # counted already ("no name", "no level", the XP reasons): the list ranks by XP or gold
        if r and shut(r, max(60, q["min"] or 1), frozenset({q["id"]})):
            return "needs an earlier quest this character can't take"
        if r and level and shut(r, max(level, q["min"] or 1), frozenset({q["id"]})):
            return "needs an earlier quest above this character's level (sent once you reach it)"
        if q["givers"] and not any(g[:1] == "o" or (g[1:].isdigit() and world.friendly(
                (data["creatures"].get(int(g[1:])) or {}).get("fac"), faction)) for g in q["givers"]):
            return "only a hostile or other-faction creature gives it"
        if not q["givers"] and not starters.get(q["id"]):
            return ""  # counted already ("no giver in any source")
        if not q["givers"] and not any(starter_src.get(i) for i in starters[q["id"]]):
            return "starts from an item no source says where to get"
        if not q["givers"]:
            return "starts from an item whose source has no spot"
        return None
    return why


def audit_locations(conn, exports=None):
    """Every map: name, parent, bounds, whose land and level range (zones); and mailboxes, flight
    masters, trainers, vendors and auction houses, each with a place."""
    c = Cls("zones")
    bounds = {r[0]: r for r in _rows(conn, "SELECT map_id, cont, min_x, min_y, max_x, max_y FROM map_bounds")}
    zinfo = {r[0]: r for r in _rows(conn, "SELECT map_id, faction, min_level, max_level, cont, min_x FROM zone_info")}
    sizes = {r[0]: (r[1], r[2]) for r in _rows(conn, "SELECT map_id, width_yd, height_yd FROM zones")}
    addon_z = (exports or {}).get("zinfo")
    with_info = {}  # zone name -> the map id its data is under
    for mid, name, _p, _t in _rows(conn, "SELECT map_id, name, parent, type FROM zones ORDER BY map_id"):
        z = zinfo.get(mid)
        if z and (z[1] or z[2]):
            with_info.setdefault(name, mid)
    for mid, name, parent, typ in _rows(conn, "SELECT map_id, name, parent, type FROM zones ORDER BY map_id"):
        if with_info.get(name, mid) != mid and not (zinfo.get(mid) or (None, None, None))[1]:
            c.check(mid, ["a second map id for a zone (its data is under the other id)"])
            continue
        miss = []
        if not name:
            miss.append("no name")
        if parent is None:
            miss.append("no parent")
        if mid not in bounds:
            miss.append("no bounds")
        if typ == 3:
            w, h = sizes.get(mid, (None, None))
            if not w or not h:
                miss.append("no size in yards (left out of routes, quests and farming)")
            z = zinfo.get(mid)
            if not z or not z[1]:
                miss.append("no faction")
            if not z or not z[2] or not z[3]:
                miss.append("no level range (city or battleground)" if mid in CITIES else "no level range")
            if addon_z is not None and mid not in addon_z and (z and (z[1] or z[2])):
                miss.append("doesn't reach the addon")
        c.check(mid, miss)
    # places: each needs a map position in a zone the app can use
    places = Cls("places")
    zones_ok = {m for m, (w, h) in sizes.items() if w and h}
    cre_maps = defaultdict(set)
    for nid, mid in _rows(conn, "SELECT DISTINCT npc_id, map_id FROM creature_spawns"):
        cre_maps[nid].add(mid)
    for mid, x, y in _rows(conn, "SELECT map_id, x, y FROM mailboxes"):
        places.check(f"mailbox {mid}:{x},{y}", [] if mid in zones_ok else ["mailbox in a zone the app can't use"])
    for nid, kind, name, cont, x, y in _rows(conn, "SELECT id, kind, name, cont, x, y FROM travel_nodes"):
        places.check(f"{kind} {name}", [] if x is not None and y is not None else ["no world position"])
    for (nid,) in _rows(conn, "SELECT npc_id FROM trainers"):
        places.check(f"trainer {nid}", [] if cre_maps.get(nid, set()) & zones_ok else
                     ["trainer has no spawn point" if not cre_maps.get(nid) else "trainer in a zone the app can't use"])
    for (nid,) in _rows(conn, "SELECT DISTINCT npc_id FROM vendor_items"):
        places.check(f"vendor {nid}", [] if cre_maps.get(nid, set()) & zones_ok else
                     ["vendor has no spawn point" if not cre_maps.get(nid) else "vendor in a zone the app can't use"])
    for nid, name in _rows(conn, "SELECT id, name FROM creatures WHERE sub='Auctioneer' OR name LIKE 'Auctioneer %'"):
        places.check(f"auctioneer {name}", [] if cre_maps.get(nid, set()) & zones_ok else ["auctioneer in a zone the app can't use"])
    return c, places


def audit_pathing(conn, nav=None, terrain_zones=None, travel_factions=("horde", "alliance")):
    """Walkable ground (terrain grids) for every zone the app sends you to, the zone route network,
    flight paths, boats and zeppelins, and a trip between any two zones."""
    from wowgold import travel
    c = Cls("pathing")
    typ = {r[0]: (r[1], r[2]) for r in _rows(conn, "SELECT map_id, type, name FROM zones")}
    sizes = {r[0] for r in _rows(conn, "SELECT map_id FROM zones WHERE width_yd > 0 AND height_yd > 0")}
    sent = set()  # zones the app sends you to
    sent |= _ids(conn, "SELECT DISTINCT map_id FROM gather_spawns")
    sent |= _ids(conn, "SELECT DISTINCT map_id FROM creature_spawns")
    sent |= _ids(conn, "SELECT DISTINCT map_id FROM object_spawns")
    sent |= _ids(conn, "SELECT DISTINCT map_id FROM mailboxes")
    sent = {m for m in sent if m in typ}
    terrain_zones = _terrain_zones() if terrain_zones is None else terrain_zones
    nav_maps = {int(k) for k in ((nav or {}).get("maps") or {})}
    for mid in sorted(sent):
        t, _name = typ[mid]
        miss = []
        if t in INSTANCED_TYPES:
            miss.append("instanced map")
        elif t != 3:
            continue
        else:
            if mid not in terrain_zones:
                miss.append("city (buildings, not terrain)" if mid in CITIES else "no walkable-ground grid")
            if nav is not None and mid not in nav_maps:
                miss.append("not in the zone route network")
            if mid not in sizes:
                miss.append("no size in yards")
        c.check(f"zone {mid}", miss)
    links = _rows(conn, "SELECT a, b, kind, seconds, measured FROM travel_links")
    nodes = {r[0] for r in _rows(conn, "SELECT id FROM travel_nodes")}
    for a, b, kind, seconds, measured in links:
        miss = []
        if a not in nodes or b not in nodes:
            miss.append("link to an unknown flight master or dock")
        if not seconds:
            miss.append("no travel time")
        c.check(f"{kind} {a}->{b}", miss)
    data = travel.load(_DBShim(conn))
    zones3 = sorted(m for m, (t, _n) in typ.items() if t == 3 and m in data["bounds"])
    center = {m: (500, 500) for m in zones3}
    for faction in travel_factions:
        tr = travel.Travel(data, faction, 60)
        pts = {m: tr.point(m, *center[m]) for m in zones3}
        for a in zones3:
            f = tr.trips_from(pts[a])
            bad = [b for b in zones3 if b != a and not f(pts[b])]
            c.check(f"{faction} trips from {a}", [f"no way to {len(bad)} zone(s)"] if bad else [])
    return c


class _DBShim:
    """Enough of wowgold.db.DB over a plain sqlite3 connection for the load functions."""

    def __init__(self, conn):
        self.conn = conn

    def q(self, sql, params=()):
        return self.conn.execute(sql, params).fetchall()

    def rows(self, sql, params=()):
        return self.conn.execute(sql, params)


def audit_gathering(conn, zones):
    """Every node kind (spawns, skill, what it gives), fishing in every zone, skinning for every
    skinnable creature."""
    c = Cls("gathering")
    g = _gathering_json()
    spawns = defaultdict(int)
    for oid, mid, n in _rows(conn, "SELECT object_id, map_id, COUNT(*) FROM gather_spawns GROUP BY object_id, map_id"):
        if mid in zones:
            spawns[oid] += n
    any_spawn = defaultdict(int)
    for oid, n in _rows(conn, "SELECT object_id, COUNT(*) FROM gather_spawns GROUP BY object_id"):
        any_spawn[oid] = n
    loot = _ids(conn, "SELECT object_id FROM node_loot")
    have_names = set()
    for oid, name, prof, skill in _rows(conn, "SELECT object_id, name, profession, skill FROM gather_nodes"):
        have_names.add(name)
        miss = []
        if not any_spawn.get(oid):
            c.check(f"node {name} ({oid})", ["node kind never spawns in the world"])
            continue
        if not spawns.get(oid):
            miss.append("node with no spawn point in a usable zone")
        if not skill and prof != "Herbalism" or skill is None:
            miss.append("no skill")
        if oid not in loot and name not in (g.get("nodes") or {}):
            miss.append("a quest object: gives only its quest item" if not skill else "no yield")
        c.check(f"node {name} ({oid})", miss)
    for name in (g.get("nodes") or {}):
        if name not in have_names:
            c.check(f"node {name}", ["node kind with no skill or spawns in forever-db"])
    tiers = {}
    for t in (g.get("fishing") or {}).get("tiers") or ():
        for z in t.get("zones") or ():
            tiers[z] = t["skill"]
    pools = _ids(conn, "SELECT DISTINCT map_id FROM object_spawns WHERE object_id IN (SELECT object_id FROM pool_loot)")
    for mid, name, typ in _rows(conn, "SELECT map_id, name, type FROM zones WHERE type=3 ORDER BY map_id"):
        miss = []
        if name not in tiers and mid not in pools:
            miss.append("zone has no water to fish" if mid in DRY_ZONES else
                        "no catch table in any source" if mid in NO_CATCH_TABLE else "no fishing data for the zone")
        c.check(f"fishing {name}", miss)
    placed = _ids(conn, "SELECT DISTINCT npc_id FROM npc_spawns")
    inside = _ids(conn, "SELECT id FROM creatures WHERE dungeon IS NOT NULL")
    for nid, n in _rows(conn, "SELECT npc_id, COUNT(*) FROM skin_sources GROUP BY npc_id"):
        c.check(f"skinning {nid}", [] if nid in placed else
                ["skinnable only inside a dungeon" if nid in inside else "skinnable creature with no spawn point"])
    return c


def audit_professions(conn):
    """Every recipe of every profession: reagents, the skill it needs and where it's learned."""
    from wowgold import staticdata
    c = Cls("professions")
    profs = {r[0]: r[1] for r in _rows(conn, "SELECT id, name FROM professions")}
    listed = {r[0]: r[1] for r in _rows(conn, "SELECT profession_id, recipe_count FROM profession_sync")}
    stored = defaultdict(int)
    for (pid,) in _rows(conn, "SELECT profession_id FROM recipes"):
        stored[pid] += 1
    sla = defaultdict(int)
    for (sl,) in _rows(conn, "SELECT skill_line FROM skill_thresholds"):
        sla[sl] += 1
    for pid, name in sorted(profs.items()):
        if pid not in CRAFTING:
            continue
        if pid not in listed:
            c.check(f"profession {name}", [f"recipes never downloaded (about {sla.get(pid, 0)} abilities)"])
        elif stored[pid] < listed[pid]:
            c.check(f"profession {name}", [f"{listed[pid] - stored[pid]} recipes failed to download"])
        else:
            c.check(f"profession {name}", [])
    thresholds = {r[0]: r for r in _rows(conn, "SELECT recipe_id, min_rank, yellow FROM skill_thresholds")}
    sourced = (_ids(conn, "SELECT item_id FROM vendor_items") | _ids(conn, "SELECT item_id FROM creature_drops")
               | _ids(conn, "SELECT item_id FROM quest_rewards") | _ids(conn, "SELECT item_id FROM container_loot")
               | _ids(conn, "SELECT DISTINCT CAST(item_key AS INTEGER) FROM price_history")
               | _ids(conn, "SELECT item_id FROM world_drops")      # drops anywhere around its level
               | _maybe_ids(conn, "SELECT item_id FROM recipe_sources")  # rare drops and chests
               | _maybe_ids(conn, "SELECT item_id FROM vendor_seen"))    # merchants the addon read
    for (its,) in _rows(conn, "SELECT items FROM quest_api WHERE items IS NOT NULL"):
        sourced |= {x[0] for x in json.loads(its)}
    # where each recipe is learned: a trainer, a quest, with the profession, an item (any of the ones that
    # teach it), or nowhere on Forever (wowgold/recipe_learn.json and the client's item table)
    try:
        learn = staticdata.learn_info(_DBShim(conn))
    except sqlite3.OperationalError:  # an older database: the first teach item only
        learn = {r[0]: {"how": "item", "items": [r[1]]} for r in _rows(
            conn, "SELECT recipe_id, teach_item FROM recipe_meta WHERE teach_item IS NOT NULL")}
    ways = {"trainer": "learned from a trainer", "quest": "learned from a quest",
            "auto": "learned with the profession", "missing": "every recipe item is missing from the Forever client"}
    for rid, pid, name, crafted, reagents in _rows(
            conn, "SELECT id, profession_id, name, crafted_item, reagents FROM recipes ORDER BY id"):
        miss = []
        if not json.loads(reagents or "[]"):
            miss.append("no reagents")
        if rid not in thresholds:
            miss.append("no skill level")
        how = (learn.get(rid) or {}).get("how")
        if how in ways:
            miss.append(ways[how])  # named exceptions: nothing to find
        elif how == "item" and not set(learn[rid].get("items") or ()) & sourced:
            miss.append("recipe item with no known source")
        c.check(f"recipe {name} ({rid})", miss)
    return c


# ---- exports: what reaches the web app and the addon ----------------------------------------------

def collect_exports(app, p):
    """What reaches the user: the addon's Data.lua, Bestiary.lua and Nav.lua as the app would write
    them (built in memory), and the web API's quest lists at every level."""
    from wowgold import addon
    out = {}
    data = addon.build_data(app, p)
    out["data"] = data
    charts = dict((data.get("charts") or {}).get("items") or {})
    out["charts"] = charts
    out["chart_since"] = (app.market(p, "home").ts or time.time()) - addon.CHART_DAYS * 86400
    out["zinfo"] = {int(k) for k in (data.get("zinfo") or {})}
    out["bestiary"] = addon.bestiary_lua(app, p)["mobs"]
    out["addon_quests"] = {q[0] for q in data.get("quests") or ()}
    allq = data.get("quest_all")
    if isinstance(allq, dict):
        out["addon_quests"] |= {int(k) for k in allq}
    web = set()
    for level in range(1, 61):
        web |= {r["id"] for r in app.run_quests(p, level)["rows"]}
        web |= {r["id"] for r in app.run_quests(p, level, sort="gold")["rows"] if r.get("repeat")}  # money, no XP
    out["web_quests"] = web
    out["nav"] = app.db.kv_get("nav")
    char = p.get("character") or {}
    out["char"] = (char.get("class_id"), char.get("race_id"))
    out["level"] = app.xp_state(p)["level"]  # the level the addon's quest list is made for
    return out


def audit(conn, items, exports=None, faction=None):
    """{class: report} for a database (sqlite3 connection) and the app's item lookup."""
    zones = {r[0] for r in _rows(conn, "SELECT map_id FROM zones WHERE type=3 AND width_yd > 0 AND height_yd > 0")}
    out = {}
    out["items"] = audit_items(conn, items, exports)
    out["creatures"] = audit_creatures(conn, exports, zones, items)
    out["drops"] = audit_drop_rates(conn)
    out["quests"] = audit_quests(conn, zones, exports, faction)
    out["zones"], out["places"] = audit_locations(conn, exports)
    out["pathing"] = audit_pathing(conn, (exports or {}).get("nav"))
    out["gathering"] = audit_gathering(conn, zones)
    out["professions"] = audit_professions(conn)
    return out


def report(res, examples=5):
    return {k: v.to_dict(examples) for k, v in res.items()}


def text(rep):
    lines = []
    for name, r in rep.items():
        lines.append(f"{name:12s} total {r['total']:6d}  complete {r['complete']:6d}  gaps {r['total'] - r['complete']:6d}")
        for reason, g in r["gaps"].items():
            lines.append(f"    GAP  {g['n']:6d}  {reason}   e.g. {g['examples']}")
        for reason, g in r["exceptions"].items():
            lines.append(f"    EXC  {g['n']:6d}  {reason}   e.g. {g['examples']}")
        for n in r.get("notes") or ():
            lines.append(f"    note {json.dumps(n)}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "wowgold.db"))
    ap.add_argument("--no-exports", action="store_true", help="only the database, not what reaches the user")
    ap.add_argument("--json", help="also write the full report here")
    ap.add_argument("--examples", type=int, default=5)
    ap.add_argument("--user", default="local")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="wowgold-coverage-"))
    try:
        src = sqlite3.connect(f"file:{Path(args.db).resolve()}?mode=ro", uri=True)
        dst = sqlite3.connect(str(tmp / "wowgold.db"))
        src.backup(dst)
        dst.close()
        src.close()
        # the app runs on the copy only: never the real data folder, never WoW, no downloads
        os.environ.update({"WOWGOLD_DATA_DIR": str(tmp), "WOWGOLD_CONFIG": str(tmp / "config.json"),
                           "WOWGOLD_TESTING": "1", "WOWGOLD_REFRESH_MINUTES": "0", "WOWGOLD_FOREVERDB_URL": "",
                           "WOWGOLD_WOW_DIR": str(tmp / "no-wow")})
        sys.path.insert(0, str(ROOT))
        from wowgold import staticdata
        from wowgold.db import DB
        db = DB(tmp / "wowgold.db")
        items = staticdata.load_items(db)
        exports, faction = None, None
        if not args.no_exports:
            from wowgold.app import App
            app = App()
            p = app.profile(args.user)
            faction = p["faction"]
            exports = collect_exports(app, p)
        conn = sqlite3.connect(str(tmp / "wowgold.db"))
        rep = report(audit(conn, items, exports, faction), args.examples)
        print(text(rep))
        if args.json:
            Path(args.json).write_text(json.dumps(rep, indent=1))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()

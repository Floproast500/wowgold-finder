"""Community game data for WoW: Forever from forever-db (github.com/Woulve/forever-db, GPL-3.0).

forever-db merges the Forever game client with Questie, AllTheThings, vmangos/cmangos and
pfQuest data, and is rebuilt daily. The app downloads it once a week (about 20 MB) and keeps
only what it uses:
  - names for items Blizzard's API doesn't know (most new Forever items 404 there),
  - gathering nodes (required Mining/Herbalism skill), every spot they can spawn and what
    each one gives (1.12 loot chances),
  - zone names and sizes in yards (for routes),
  - which creatures can be skinned for which leather, their levels and where they live,
  - creatures, their drops, quests (and who can take them), vendors and trainers.

The full file is about 85 MB of JSON, mostly quest/locale text. Parsing all of it would need
~700 MB of memory, so only the needed top-level tables are decoded, straight from the text.
"""
import gzip
import json
import os
import re
import time
import urllib.request

URL = os.environ.get("WOWGOLD_FOREVERDB_URL",
                     "https://github.com/Woulve/forever-db/releases/latest/download/forever.json.gz")
REFRESH_DAYS = 7
DATA_VERSION = 6  # bump when extract() keeps more: the next start downloads again
# 5: who can take a quest (qx), never-implemented quests (nyi), node loot chances (odrop)
# 6: quest objectives and enders (quest times), fishing pools, travel (flight paths, boats, map bounds)
MIN_DB_CHANCE = 50  # 1.12 drop rates under 0.5% (per 10000) are left out: random world drops
RETRY_HOURS = 24
MAX_BYTES = 400 * 1024 * 1024

QUALITY = {0: "POOR", 1: "COMMON", 2: "UNCOMMON", 3: "RARE", 4: "EPIC", 5: "LEGENDARY", 6: "ARTIFACT",
           7: "HEIRLOOM"}
ITEM_CLASS = {0: "Consumable", 1: "Container", 2: "Weapon", 3: "Gem", 4: "Armor", 5: "Reagent",
              6: "Projectile", 7: "Trade Goods", 9: "Recipe", 11: "Quiver", 12: "Quest", 13: "Key",
              15: "Miscellaneous", 16: "Glyph"}
ZONE_TYPE = 3  # uiMap type "zone"


def needs_sync(db, now=None):
    if not URL:
        return False  # switched off (WOWGOLD_FOREVERDB_URL="")
    now = now or time.time()
    meta = db.kv_get("foreverdb_meta") or {}
    if meta.get("fetched_at", 0) > now - REFRESH_DAYS * 86400 and meta.get("v", 1) >= DATA_VERSION:
        return False
    return (db.kv_get("foreverdb_error") or {}).get("at", 0) < now - RETRY_HOURS * 3600


def download(url=URL, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": "wowgold-local/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("forever-db download is unexpectedly large")
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return data


# ---- decoding selected tables ----------------------------------------------------------

def _decode_at(raw, pos):
    """Decode the JSON value starting at byte offset pos (the text is ASCII-escaped JSON)."""
    window = 4 << 20
    dec = json.JSONDecoder()
    while True:
        chunk = raw[pos:pos + window].decode("utf-8", "replace")
        try:
            return dec.raw_decode(chunk)[0]
        except json.JSONDecodeError:
            if pos + window >= len(raw):
                raise
            window *= 4


def _valid(name, v):
    if not isinstance(v, dict) or not v:
        return False
    k, x = next(iter(v.items()))
    if name == "spz":
        return k[:1] in ("c", "o") and isinstance(x, dict)
    if name == "zbord":
        return isinstance(x, dict) and "ui" in x
    if name == "world":
        return k.isdigit() and isinstance(x, int)
    if name in ("oskill", "umap", "item", "npc", "obj", "skin", "gold", "umaa", "drop", "ctype",
                "quest", "qrw", "qwk", "qg", "vend", "taxi", "dng", "hol", "qx", "odrop", "qcount", "qe"):
        return k.lstrip("-").isdigit() and isinstance(x, list)
    if name == "qsp":
        return k.isdigit() and isinstance(x, dict)
    if name == "nyi":
        return k[:1] in ("i", "q") and k[1:].isdigit()
    if name == "seen":
        return k[:1] == "c" and isinstance(x, dict)
    if name == "nfac":
        return k.isdigit() and isinstance(x, str)
    if name in ("resp", "ind", "note"):
        return k[:1] in ("c", "o")
    if name in ("walls", "zcross", "zcrossDel"):
        return k.isdigit() and isinstance(x, dict)
    if name == "spf":
        return isinstance(v.get("Zones"), dict) and isinstance(v.get("ZoneCells"), dict)
    return True


# tables only some features need: missing ones are empty (the rest still works)
OPTIONAL = ("seen", "gold", "nfac", "spf", "walls", "zcross", "zcrossDel", "umaa",
            "drop", "ctype", "resp", "ind", "dng", "world", "quest", "qrw", "qwk", "qg", "vend", "taxi", "note", "hol",
            "qx", "nyi", "odrop", "qcount", "qe", "qsp")


def tables(raw, names=("item", "oskill", "obj", "spz", "umap", "zbord", "skin", "npc"), optional=OPTIONAL):
    """{name: decoded table} for top-level tables of the forever-db JSON. The same key can
    also appear nested (e.g. meta counts), so every candidate is checked and the biggest
    valid one wins."""
    out = {}
    for name in tuple(names) + tuple(optional):
        best = None
        for m in re.finditer(b'"' + name.encode() + b'":\\{', raw):
            try:
                v = _decode_at(raw, m.end() - 1)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if _valid(name, v) and (best is None or len(v) > len(best)):
                best = v
        if best is None:
            if name in optional:
                out[name] = {}
                continue
            raise ValueError(f"forever-db has no '{name}' table (format changed?)")
        out[name] = best
    return out


def _pairs(coords):
    return list(zip(coords[0::2], coords[1::2]))


def zone_sizes(zbord):
    """{uiMap id: (width, height) in yards} from zone borders, which forever-db stores in both
    map (0-1000 per axis) and world (yards) coordinates. Map x runs along world -y."""
    out = {}
    for v in zbord.values():
        ui, m, w = v.get("ui"), v.get("m"), v.get("w")
        if not ui or not m or not w:
            continue
        mx = [x for poly in m for x in poly[0::2]]
        my = [y for poly in m for y in poly[1::2]]
        wx = [x for poly in w for x in poly[0::2]]
        wy = [y for poly in w for y in poly[1::2]]
        if not mx or not wx or max(mx) == min(mx) or max(my) == min(my):
            continue
        width = (max(wy) - min(wy)) / (max(mx) - min(mx)) * 1000
        height = (max(wx) - min(wx)) / (max(my) - min(my)) * 1000
        if width > 0 and height > 0:
            out[int(ui)] = (round(width, 1), round(height, 1))
    return out


def extract(t):
    """Rows for the app's tables from decoded forever-db tables."""
    items = []
    for k, v in t["item"].items():
        if not k.isdigit() or not v:
            continue
        name = v[0] if isinstance(v[0], str) and v[0] else None
        get = lambda i: v[i] if len(v) > i and isinstance(v[i], int) else None  # noqa: E731
        items.append((int(k), name, get(1), get(2), get(3), get(4), get(5)))

    nodes = []
    for oid, val in t["oskill"].items():
        prof, skill = val[0], val[1]
        name = ((t["obj"].get(oid) or [None])[0]) or f"Node {oid}"
        if "Point Check" in name or "should not" in name.lower():
            continue
        nodes.append((int(oid), name, prof, int(skill or 0)))
    node_ids = {n[0] for n in nodes}

    sizes = zone_sizes(t["zbord"])
    zones = []
    for mid, v in t["umap"].items():
        if not mid.isdigit():
            continue
        w, h = sizes.get(int(mid), (None, None))
        zones.append((int(mid), v[0], v[1] if len(v) > 1 else None, v[2] if len(v) > 2 else None, w, h))

    spawns = []
    for key, by_map in t["spz"].items():
        if key[:1] != "o" or not key[1:].isdigit() or int(key[1:]) not in node_ids:
            continue
        for mid, coords in by_map.items():
            spawns += [(int(key[1:]), int(mid), x, y) for x, y in _pairs(coords)]
    # what each gathering node gives (1.12 loot tables, chance x 10000; 0 = rate unknown: left out)
    node_loot = []
    for iid, rows in (t.get("odrop") or {}).items():
        if not iid.isdigit() or not isinstance(rows, list):
            continue
        for r in rows:
            if isinstance(r, list) and len(r) >= 2 and r[0] in node_ids and isinstance(r[1], int) and r[1] > 0:
                node_loot.append((r[0], int(iid), min(10000, r[1]) / 10000))

    skin, skinnable = [], set()
    for iid, rows in t["skin"].items():
        for npc, chance in rows:
            skin.append((int(iid), int(npc), chance / 10000))
            skinnable.add(int(npc))
    npcs = []
    for nid in skinnable:
        v = t["npc"].get(str(nid))
        if v:
            npcs.append((nid, v[0], v[2] if len(v) > 2 else None, v[3] if len(v) > 3 else None))
    npc_spawns = []
    for nid in skinnable:
        for mid, coords in (t["spz"].get(f"c{nid}") or {}).items():
            npc_spawns += [(nid, int(mid), x, y) for x, y in _pairs(coords)]
    # creatures with recorded loot (WoW Forever kill recordings): who drops what, how often
    mobs, mob_drops, mob_spawns = [], [], []
    gold, nfac = t.get("gold") or {}, t.get("nfac") or {}
    for key, loot in (t.get("seen") or {}).items():
        if key[:1] != "c" or not key[1:].isdigit() or not isinstance(loot, dict) or not loot:
            continue
        nid = int(key[1:])
        v = t["npc"].get(str(nid))
        if not v or not isinstance(v[0], str) or "[UNUSED]" in v[0]:
            continue
        get = lambda i: v[i] if len(v) > i and isinstance(v[i], int) else None  # noqa: E731
        kills = max((c[1] for c in loot.values() if isinstance(c, list) and len(c) > 1 and isinstance(c[1], int)), default=0)
        g = gold.get(str(nid))
        g = g if isinstance(g, list) and len(g) >= 4 else [None] * 4
        fac = nfac.get(str(nid))
        mobs.append((nid, v[0], get(2), get(3), get(4), fac if isinstance(fac, str) else None,
                     g[0], g[1], g[2], g[3], kills))
        for iid, c in loot.items():
            if iid.isdigit() and isinstance(c, list) and len(c) >= 2 and isinstance(c[0], int) and c[1]:
                mob_drops.append((nid, int(iid), c[0], c[1]))
        for mid, coords in (t["spz"].get(f"c{nid}") or {}).items():
            if mid.isdigit():
                mob_spawns += [(nid, int(mid), x, y) for x, y in _pairs(coords)]
    out = {"fdb_items": items, "gather_nodes": nodes, "zones": zones, "gather_spawns": spawns,
           "node_loot": node_loot, "skin_sources": skin, "npcs": npcs, "npc_spawns": npc_spawns,
           "mobs": mobs, "mob_drops": mob_drops, "mob_spawns": mob_spawns}
    out.update(extract_world(t))
    detail, quest_objs = extract_quest_detail(t)
    pools, pool_objs = extract_pools(t)
    out.update(detail)
    out.update(pools)
    out.update(extract_objects(t, quest_objs | pool_objs))
    from . import travel
    out.update(travel.extract(t))
    return out


# ---- quest objectives, fishing pools and the objects they use --------------------------

MAX_SPOTS = 40          # objective spots kept per quest and map
MAX_SOURCES = 25        # creatures / objects kept per quest item (the likeliest ones)
MAX_OBJECT_SPAWNS = 400  # spawn points kept per object and map
POOL_WORDS = ("School", "Swarm", "Floating Wreckage", "Floating Debris", "Oil Spill", "Patch of Elemental Water")
MIN_POOL_SPOTS = 3      # fewer: a quest pool or a one-off (School of Fish -> Peacebloom)


def _ref_ids(refs, kind):
    return {int(r[1:]) for r in refs or () if isinstance(r, str) and r[:1] == kind and r[1:].isdigit()}


def _spots(by_map, into):
    """{map: [x, y, ...]} -> into {map: [[x, y]]} (a few per map)."""
    for mid, coords in (by_map or {}).items():
        if str(mid).isdigit() and isinstance(coords, list):
            pts = into.setdefault(str(mid), [])
            for x, y in _pairs(coords):
                if _num(x, y) and len(pts) < MAX_SPOTS:
                    pts.append([int(x), int(y)])


def _num(*vs):
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vs)


def extract_quest_detail(t):
    """What each quest asks for (QuestieDB via forever-db): objectives with counts (qcount, else the
    creature/object/item lists of qx), objective spots (exploration, extra spots, where players
    progressed: qsp), enders (qe) and the item the giver hands you. Plus where quest items drop
    (1.12 loot tables, including the quest-only rates other views leave out). -> rows, object ids"""
    qx, qc, qe, qsp = t.get("qx") or {}, t.get("qcount") or {}, t.get("qe") or {}, t.get("qsp") or {}
    spz, qg = t.get("spz") or {}, t.get("qg") or {}
    info, items, objs = [], set(), set()
    for k in t.get("quest") or {}:
        if not k.isdigit():
            continue
        row = qx.get(k) if isinstance(qx.get(k), list) else []
        get = lambda i: row[i - 1] if len(row) >= i else None  # noqa: E731  (QuestieDB fields are 1-based)
        src = get(18) if isinstance(get(18), int) else None
        objectives = []
        for o in qc.get(k) or ():
            if (isinstance(o, list) and len(o) >= 3 and o[0] in ("c", "o", "i") and isinstance(o[1], int)
                    and isinstance(o[2], int) and o[2] > 0 and not (o[0] == "i" and o[1] == src)):
                objectives.append([o[0], o[1], min(o[2], 250)])
        if not objectives:  # no counts recorded (0: how many isn't known)
            for kind, i in (("c", 8), ("o", 9), ("i", 10)):
                objectives += [[kind, x, 0] for x in get(i) or () if isinstance(x, int) and not (kind == "i" and x == src)]
        spots = {}
        for by_map in (get(16), get(22), qsp.get(k)):
            if isinstance(by_map, dict):
                _spots(by_map, spots)
        enders = [x for x in qe.get(k) or () if isinstance(x, str)][:4]
        if not objectives and not spots and not enders:
            continue
        info.append((int(k), json.dumps(enders), json.dumps(objectives), json.dumps(spots) if spots else None, src))
        items |= {o[1] for o in objectives if o[0] == "i"}
        objs |= {o[1] for o in objectives if o[0] == "o"} | _ref_ids(enders, "o") | _ref_ids(qg.get(k), "o")
    sources = []
    for kind, table in (("c", t.get("drop") or {}), ("o", t.get("odrop") or {})):
        for iid in items:
            rows = [r for r in table.get(str(iid)) or () if isinstance(r, list) and len(r) >= 2 and isinstance(r[0], int)
                    and spz.get(f"{kind}{r[0]}") and _num(r[1])]
            rows.sort(key=lambda r: -r[1])
            for r in rows[:MAX_SOURCES]:
                sources.append((iid, kind, r[0], min(10000, max(0, r[1])) / 10000))
                if kind == "o":
                    objs.add(r[0])
    return {"quest_info": info, "quest_items": sources}, objs


def _bad_item(t, iid):
    """Loot no one fishes for: quest items, test and deprecated items, items never in Forever."""
    v = (t.get("item") or {}).get(str(iid)) or []
    name = v[0] if v and isinstance(v[0], str) else ""
    return ((len(v) > 4 and v[4] == 12) or "(Test)" in name or "Deprecated" in name or name.startswith("[")
            or f"i{iid}" in (t.get("nyi") or {}))


def extract_pools(t):
    """Fishing pools (schools, swarms, floating wreckage): what a catch gives (1.12 loot tables;
    rates of 0 mean unknown and are left out) -> rows, pool object ids."""
    obj, spz = t.get("obj") or {}, t.get("spz") or {}
    pools = set()
    for k, v in obj.items():
        name = v[0] if isinstance(v, list) and v and isinstance(v[0], str) else ""
        if k.isdigit() and any(w in name for w in POOL_WORDS) and "(Test)" not in name:
            n = sum(len(c) // 2 for c in (spz.get(f"o{k}") or {}).values() if isinstance(c, list))
            if n >= MIN_POOL_SPOTS:
                pools.add(int(k))
    loot = []
    for iid, rows in (t.get("odrop") or {}).items():
        if not iid.isdigit() or _bad_item(t, int(iid)):
            continue
        for r in rows if isinstance(rows, list) else ():
            if isinstance(r, list) and len(r) >= 2 and r[0] in pools and _num(r[1]) and r[1] > 0:
                loot.append((r[0], int(iid), min(10000, r[1]) / 10000))
    pools = {o for o, _i, _c in loot}
    return {"pool_loot": loot}, pools


def extract_objects(t, ids):
    """Names and spawn points of the objects quests and fishing use."""
    obj, spz = t.get("obj") or {}, t.get("spz") or {}
    names, spawns = [], []
    for oid in sorted(ids):
        v = obj.get(str(oid))
        names.append((oid, v[0] if isinstance(v, list) and v and isinstance(v[0], str) else None))
        for mid, coords in (spz.get(f"o{oid}") or {}).items():
            if str(mid).isdigit() and isinstance(coords, list):
                spawns += [(oid, int(mid), x, y) for x, y in _pairs(coords)[:MAX_OBJECT_SPAWNS] if _num(x, y)]
    return {"objects": names, "object_spawns": spawns}


def extract_world(t):
    """Every creature with a spawn point (for the encyclopedia, tooltips and XP), what it drops,
    plus quests, vendors, flight masters and dungeons."""
    npc, spz, nfac, gold = t["npc"], t["spz"], t.get("nfac") or {}, t.get("gold") or {}
    seen, ctype, resp = t.get("seen") or {}, t.get("ctype") or {}, t.get("resp") or {}
    ind, notes = t.get("ind") or {}, t.get("note") or {}
    creatures, spawns = [], []
    for k, v in npc.items():
        sp = spz.get(f"c{k}")
        if not k.isdigit() or not sp or not v or not isinstance(v[0], str):
            continue
        name = v[0]
        if "[UNUSED]" in name or "(Only GM" in name or name.startswith("[DNT]"):
            continue
        get = lambda i: v[i] if len(v) > i and isinstance(v[i], int) else None  # noqa: E731
        g = gold.get(k)
        g = g if isinstance(g, list) and len(g) >= 4 else [None] * 4
        loot = seen.get(f"c{k}") or {}
        kills = max((c[1] for c in loot.values() if isinstance(c, list) and len(c) > 1 and isinstance(c[1], int)),
                    default=0)
        typ = ctype.get(k) or []
        dungeon = (ind.get(f"c{k}") or [None])[0]
        creatures.append((int(k), name, v[1] if len(v) > 1 and isinstance(v[1], str) else None, get(2), get(3), get(4),
                          nfac.get(k) if isinstance(nfac.get(k), str) else None,
                          typ[0] if typ else None, typ[1] if len(typ) > 1 else None,
                          g[0], g[1], g[2], g[3], kills, resp.get(f"c{k}") if isinstance(resp.get(f"c{k}"), int) else None,
                          dungeon if isinstance(dungeon, int) else None, notes.get(f"c{k}") if isinstance(notes.get(f"c{k}"), str) else None))
        for mid, coords in sp.items():
            if mid.isdigit():
                spawns += [(int(k), int(mid), x, y) for x, y in _pairs(coords)]
    ids = {c[0] for c in creatures}
    # drops: forever-db's merged table (Forever recordings win after 20 kills, else the 1.12 rate)
    recorded = {}
    for key, loot in seen.items():
        if key[:1] == "c" and key[1:].isdigit() and isinstance(loot, dict):
            for iid, c in loot.items():
                if iid.isdigit() and isinstance(c, list) and len(c) >= 2 and isinstance(c[0], int) and c[1]:
                    recorded[(int(key[1:]), int(iid))] = (c[0], c[1])
    drops = {}
    for iid, rows in (t.get("drop") or {}).items():
        if not iid.isdigit():
            continue
        for r in rows:
            if isinstance(r, list) and len(r) >= 2 and isinstance(r[0], int) and r[0] in ids and (r[1] or 0) >= MIN_DB_CHANCE:
                drops[(r[0], int(iid))] = (r[1] / 10000, "db", None, None)
    for (nid, iid), (n, kills) in recorded.items():
        if nid in ids:
            drops[(nid, iid)] = (n / kills, "rec" if kills >= 20 else "few", n, kills)
    creature_drops = [(nid, iid, round(ch, 5), src, n, k) for (nid, iid), (ch, src, n, k) in drops.items()]
    world = [(int(k), v) for k, v in (t.get("world") or {}).items() if k.isdigit() and isinstance(v, int)]
    quests, quest_reqs = [], []
    qrw, qwk, qg, qx = t.get("qrw") or {}, t.get("qwk") or {}, t.get("qg") or {}, t.get("qx") or {}
    closed = never_open(qx, t.get("nyi") or {})
    for k, v in (t.get("quest") or {}).items():
        if not k.isdigit() or not v or not isinstance(v[0], str) or int(k) in closed:
            continue
        req = quest_req(int(k), qx.get(k))
        if req:
            quest_reqs.append(req)
        r = qrw.get(k) or []
        w = qwk.get(k) or []
        givers = [x for x in (qg.get(k) or []) if isinstance(x, str)]
        quests.append((int(k), v[0], v[1] if len(v) > 1 and isinstance(v[1], int) else None,
                       v[2] if len(v) > 2 and isinstance(v[2], int) else None,
                       r[1] if len(r) > 1 and isinstance(r[1], int) else None,
                       r[0] if r and isinstance(r[0], int) else None,
                       w[0] if w and isinstance(w[0], (int, float)) else None, w[1] if len(w) > 1 else None,
                       json.dumps(givers[:6])))
    vendors = [(int(i), int(n)) for i, ns in (t.get("vend") or {}).items() if i.isdigit()
               for n in (ns if isinstance(ns, list) else []) if isinstance(n, int)]
    taxi = [(int(k), v[0], v[1], v[2], v[3], v[6] if len(v) > 6 else None, v[7] if len(v) > 7 else None)
            for k, v in (t.get("taxi") or {}).items() if k.isdigit() and isinstance(v, list) and len(v) >= 4]
    dungeons = []
    for k, v in (t.get("dng") or {}).items():
        if k.isdigit() and isinstance(v, list) and v and isinstance(v[0], str):
            at = v[2] if len(v) > 2 and isinstance(v[2], list) and len(v[2]) >= 3 else [None, None, None]
            dungeons.append((int(k), v[0], at[0], at[1], at[2]))
    # profession trainers (npc -> skill line) and the game's holiday calendar
    trainers = [(int(k), v) for k, v in ((t.get("spf") or {}).get("ProfessionTrainers") or {}).items()
                if k.isdigit() and isinstance(v, int)]
    holidays = []
    for k, v in (t.get("hol") or {}).items():
        if k.isdigit() and isinstance(v, list) and v and isinstance(v[0], str):
            hours = [x for x in (v[6] if len(v) > 6 and isinstance(v[6], list) else []) if isinstance(x, int)]
            dates = [x for x in (v[7] if len(v) > 7 and isinstance(v[7], list) else []) if isinstance(x, int)]
            holidays.append((int(k), v[0], json.dumps(hours[:8]), json.dumps(dates[:16])))
    return {"creatures": creatures, "creature_spawns": spawns, "creature_drops": creature_drops,
            "world_drops": world, "quests": quests, "quest_reqs": quest_reqs, "vendor_items": vendors,
            "taxi_nodes": taxi, "dungeons": dungeons, "trainers": trainers, "holidays": holidays}


def _ids(v):
    return sorted({x for x in v if isinstance(x, int)}) if isinstance(v, list) else []


def quest_req(qid, row):
    """Who can take a quest (QuestieDB's details in forever-db's qx): (quest, race mask, class mask,
    any-of prerequisites, all-of prerequisites, quests that shut it out, the quest it's a
    breadcrumb for), or None when anyone can take it any time."""
    if not isinstance(row, list):
        return None
    get = lambda i: row[i] if len(row) > i else None  # noqa: E731
    races = get(0) if isinstance(get(0), int) and get(0) > 0 else None
    classes = get(1) if isinstance(get(1), int) and get(1) > 0 else None
    single, group, excl = _ids(get(2)), _ids(get(3)), _ids(get(4))
    crumb = get(5) if isinstance(get(5), int) and get(5) > 0 else None
    if not (races or classes or single or group or excl or crumb):
        return None
    return (qid, races, classes, json.dumps(single) if single else None, json.dumps(group) if group else None,
            json.dumps(excl) if excl else None, crumb)


def never_open(qx, nyi):
    """Quests nobody can take in WoW: Forever: never implemented there (forever-db's nyi), or
    one that needs such a quest first (every one of its any-of prerequisites, or one of its
    all-of prerequisites)."""
    closed = {int(k[1:]) for k in nyi if isinstance(k, str) and k[:1] == "q" and k[1:].isdigit()}
    grew = True
    while grew:
        grew = False
        for k, row in qx.items():
            if not k.isdigit() or int(k) in closed or not isinstance(row, list):
                continue
            single = _ids(row[2]) if len(row) > 2 else []
            group = _ids(row[3]) if len(row) > 3 else []
            if (single and all(q in closed for q in single)) or any(q in closed for q in group):
                closed.add(int(k))
                grew = True
    return closed


def store(db, rows):
    with db.tx():
        for table, data in rows.items():
            db.x(f"DELETE FROM {table}")
            if data:
                db.many(f"INSERT OR REPLACE INTO {table} VALUES ({','.join('?' * len(data[0]))})", data)
    apply_item_names(db)


def apply_item_names(db):
    """Give items Blizzard's API doesn't know a name (and quality/class) from forever-db."""
    with db.tx():
        for iid, name, q, req, ilvl, cls, _sub in db.q(
                "SELECT f.id, f.name, f.quality, f.req_level, f.item_level, f.class_id, f.subclass_id "
                "FROM fdb_items f JOIN items i ON i.id=f.id WHERE i.source='missing' AND f.name IS NOT NULL"):
            db.x("UPDATE items SET name=?, quality=?, level=?, required_level=?, item_class=?, source='forever-db' "
                 "WHERE id=?", (name, QUALITY.get(q, "COMMON"), ilvl, req, ITEM_CLASS.get(cls), iid))


def sync(db, force=False, url=None):
    """Download and store forever-db data if it's a week old (or force). Errors are recorded
    (shown in Setup) and retried a day later; the rest of the app works without this data."""
    url = URL if url is None else url
    if not url or (not force and not needs_sync(db)):
        return None
    try:
        raw = download(url)
        t = tables(raw)
        del raw
        rows = extract(t)
        try:
            from . import navigation
            nav = navigation.build(t)
        except Exception as e:  # noqa: BLE001 - map lines are optional
            nav = None
            db.kv_set("nav_error", f"{type(e).__name__}: {e}")
        del t
        store(db, rows)
        db.kv_set("nav", nav)
    except Exception as e:  # noqa: BLE001 - optional data source
        db.kv_set("foreverdb_error", {"at": int(time.time()), "error": f"{type(e).__name__}: {e}"})
        return None
    info = {"fetched_at": int(time.time()), "v": DATA_VERSION, "counts": {k: len(v) for k, v in rows.items()}}
    db.kv_set("foreverdb_meta", info)
    db.kv_set("foreverdb_error", None)
    return info

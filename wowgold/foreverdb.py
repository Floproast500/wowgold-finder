"""Community game data for WoW: Forever from forever-db (github.com/Woulve/forever-db, GPL-3.0).

forever-db merges the Forever game client with Questie, AllTheThings, vmangos/cmangos and
pfQuest data, and is rebuilt daily. The app downloads it once a week (about 20 MB) and keeps
only what it uses:
  - names for items Blizzard's API doesn't know (most new Forever items 404 there),
  - gathering nodes (required Mining/Herbalism skill), every spot they can spawn and what
    each one gives (1.12 loot chances),
  - zone names and sizes in yards (for routes),
  - which creatures can be skinned for which leather, their levels and where they live,
  - creatures, their drops, quests (and who can take them), vendors and trainers,
  - what quests give and who they're handed in to, what clams, trunks and lockboxes hold,
    whose land each zone is and its levels, mailboxes, and the data's build date.

The full file is about 85 MB of JSON, mostly quest/locale text. Parsing all of it would need
~700 MB of memory, so only the needed top-level tables are decoded, straight from the text.
"""
import gzip
import json
import math
import os
import re
import time
import urllib.request
from collections import defaultdict

URL = os.environ.get("WOWGOLD_FOREVERDB_URL",
                     "https://github.com/Woulve/forever-db/releases/latest/download/forever.json.gz")
REFRESH_DAYS = 7
DATA_VERSION = 9  # bump when extract() keeps more: the next start downloads again
# 5: who can take a quest (qx), never-implemented quests (nyi), node loot chances (odrop)
# 6: quest reward items (qrw, rew), quest enders and objectives (qe, qtext), container contents
#    (idrop), zone faction and levels (area, spf Zones), mailboxes (spf), extra creature spots (spm),
#    the build date (meta); quest objective counts and spots (qcount, qsp: quest times), fishing
#    pools, travel (flight paths, boats, map bounds)
# 7: zone sizes from the game's map bounds where the zone borders lack them (Arathi, Hillsbrad, the
#    Hinterlands, Alterac, Western Plaguelands, Ironforge, Undercity were left out of everything),
#    placeholder quests (<UNUSED>, <TXT>, <TEST>) dropped, quests an item starts (start), objective
#    items' sources from every known spot (spm too), zone levels from the creatures living there
#    where Shortest Path Forever has none, quest objectives whole (were cut at 400 characters)
# 8: where recipe items come from: rare drops (under MIN_DB_CHANCE) and chests (recipe_sources)
# 9: the spots of friendly creatures the game server's spawn table agrees with (npc_homes, from spw)
MIN_DB_CHANCE = 50  # 1.12 drop rates under 0.5% (per 10000) are left out: random world drops (recipe
                    # items keep theirs in recipe_sources: a rare pattern is still where you learn it)
MIN_OPENS = 20      # container recordings replace the 1.12 rates from the first opening: trusted from 20
SPOT_NEAR = 15      # extra creature spots (spm) closer than this to a known one (map units) add nothing
HOME_YARDS = 12     # a friendly creature's spot this close to one of its own world spawn points is a home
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
    if name in ("world", "start"):
        return k.isdigit() and isinstance(x, int)
    if name in ("oskill", "umap", "item", "npc", "obj", "skin", "gold", "umaa", "drop", "ctype",
                "quest", "qrw", "qwk", "qg", "vend", "taxi", "dng", "hol", "qx", "odrop", "rew", "qe", "idrop",
                "area", "qcount"):
        return k.lstrip("-").isdigit() and isinstance(x, list)
    if name == "spm":
        return k[:1] in ("c", "o") and isinstance(x, dict)
    if name == "spw":
        return k[:1] in ("c", "o") and isinstance(x, list)
    if name in ("qtext", "qsp"):
        return k.isdigit() and isinstance(x, dict)
    if name == "meta":
        return isinstance(v.get("build"), str)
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
            "qx", "nyi", "odrop", "rew", "qe", "qtext", "idrop", "area", "spm", "meta", "qcount", "qsp", "start",
            "spw")
# big tables cut down to what's used as soon as they're decoded (quest text: the objectives only;
# world spawn points: only which maps a creature stands on, so one inside a dungeon is known)
SLIM = {"qtext": lambda v: {k: x["o"] for k, x in v.items() if isinstance(x, dict) and isinstance(x.get("o"), str)},
        "spw": lambda v: {k: sorted({p[0] for p in x if isinstance(p, list) and p and isinstance(p[0], int)})
                          for k, x in v.items() if k[:1] in ("c", "o") and isinstance(x, list)}}
# ...and kept a second way first: the world spawn points of creatures friendly to someone (nfac, read
# before spw), for the spots the game server agrees with (npc_homes)
ALSO = {"spw": ("spw_at", lambda v, out: {k: x for k, x in v.items()
                                          if k[:1] == "c" and k[1:] in (out.get("nfac") or {}) and isinstance(x, list)})}
CONTINENTS = (0, 1)  # Eastern Kingdoms, Kalimdor: the open world (every other map is an instance)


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
        if name in ALSO:
            also, keep = ALSO[name]
            out[also] = keep(best, out)
        out[name] = SLIM[name](best) if name in SLIM else best
    return out


def _pairs(coords):
    return list(zip(coords[0::2], coords[1::2]))


def spots(t, key):
    """{map: [x, y, ...]} where a creature ("c<npc>") can be: forever-db's spawn points (spz), plus
    the places it was seen that those lack (spm: Drop Tables kill spots, in-game recordings and
    hand fixes), each at least SPOT_NEAR from every point already known (most spm points sit on
    a known spawn: counting them again would make a creature look twice as common)."""
    base = t["spz"].get(key) or {}
    extra = (t.get("spm") or {}).get(key)
    if not isinstance(extra, dict) or not extra:
        return base
    out = dict(base)
    near = SPOT_NEAR * SPOT_NEAR
    for mid, coords in extra.items():
        if not mid.isdigit() or not isinstance(coords, list):
            continue
        have = _pairs(out.get(mid) or [])
        added = []
        for x, y in _pairs(coords):
            if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                continue
            if all((x - a) * (x - a) + (y - b) * (y - b) >= near for a, b in have):
                have.append((x, y))
                added += [x, y]
        if added:
            out[mid] = list(out.get(mid) or []) + added
    return out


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


def bound_sizes(t):
    """{uiMap: (width, height) in yards} from the game's map bounds (umaa: world yards), for zones
    whose borders forever-db doesn't have. Map x runs along world -y, map y along world -x."""
    out = {}
    for v in (t.get("umaa") or {}).values():
        if isinstance(v, list) and len(v) >= 12 and _num(v[0], v[7], v[8], v[10], v[11]):
            w, h = v[11] - v[8], v[10] - v[7]
            if w > 0 and h > 0 and int(v[0]) not in out:
                out[int(v[0])] = (round(w, 1), round(h, 1))
    return out


def placeholder_quest(name):
    """Quest rows that were never real quests: '<UNUSED>', '<TXT> No Reward', '<TEST> ...', '<NYI> ...'."""
    return not name or name.lstrip().startswith("<") or "UNUSED" in name


def estimated_nodes():
    """{node name: (profession, skill)} for nodes gathering.json gives an estimated skill (forever-db
    has their spawns but no skill)."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gathering.json"), encoding="utf-8") as f:
        g = json.load(f)
    return {name: (n["profession"], int(n["skill_estimate"])) for name, n in (g.get("nodes") or {}).items()
            if isinstance(n, dict) and n.get("skill_estimate") and n.get("profession")}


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
    # WoW: Forever's own nodes forever-db has spawns for but no skill: gathering.json's estimate
    estimated = estimated_nodes()
    for oid, v in t["obj"].items():
        name = v[0] if isinstance(v, list) and v and isinstance(v[0], str) else None
        if name in estimated and oid.isdigit() and oid not in t["oskill"] and t["spz"].get(f"o{oid}"):
            nodes.append((int(oid), name, *estimated[name]))
    node_ids = {n[0] for n in nodes}

    sizes = zone_sizes(t["zbord"])
    sizes.update({k: v for k, v in bound_sizes(t).items() if k not in sizes})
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
        for mid, coords in spots(t, f"c{nid}").items():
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
        for mid, coords in spots(t, f"c{nid}").items():
            if mid.isdigit():
                mob_spawns += [(nid, int(mid), x, y) for x, y in _pairs(coords)]
    out = {"fdb_items": items, "gather_nodes": nodes, "zones": zones, "gather_spawns": spawns,
           "node_loot": node_loot, "skin_sources": skin, "npcs": npcs, "npc_spawns": npc_spawns,
           "mobs": mobs, "mob_drops": mob_drops, "mob_spawns": mob_spawns}
    out.update(extract_world(t))
    detail, quest_objs = extract_quest_detail(t)
    pools, pool_objs = extract_pools(t)
    recipe_sources, recipe_objs = extract_recipe_sources(t)
    out.update(detail)
    out.update(pools)
    out["recipe_sources"] = recipe_sources
    out.update(extract_objects(t, quest_objs | pool_objs | recipe_objs))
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
    qg = t.get("qg") or {}
    info, items, objs = [], set(), set()
    starters = quest_starters(t)
    items |= {iid for iid, _q in starters}
    for k, v in (t.get("quest") or {}).items():
        if not k.isdigit() or not isinstance(v, list) or not v or placeholder_quest(v[0] if isinstance(v[0], str) else ""):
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
        where = {}
        for by_map in (get(16), get(22), qsp.get(k)):
            if isinstance(by_map, dict):
                _spots(by_map, where)
        enders = [x for x in qe.get(k) or () if isinstance(x, str)][:4]
        if not objectives and not where and not enders:
            continue
        info.append((int(k), json.dumps(enders), json.dumps(objectives), json.dumps(where) if where else None, src))
        items |= {o[1] for o in objectives if o[0] == "i"}
        objs |= {o[1] for o in objectives if o[0] == "o"} | _ref_ids(enders, "o") | _ref_ids(qg.get(k), "o")
    sources, maps = [], dungeon_maps(t)
    for kind, table in (("c", t.get("drop") or {}), ("o", t.get("odrop") or {})):
        for iid in items:
            rows = [r for r in table.get(str(iid)) or () if isinstance(r, list) and len(r) >= 2 and isinstance(r[0], int)
                    and (spots(t, f"{kind}{r[0]}") or inside(t, f"{kind}{r[0]}", maps)) and _num(r[1])]
            rows.sort(key=lambda r: -r[1])
            for r in rows[:MAX_SOURCES]:
                sources.append((iid, kind, r[0], min(10000, max(0, r[1])) / 10000))
                if kind == "o":
                    objs.add(r[0])
    return {"quest_objectives": info, "quest_items": sources, "quest_starters": starters}, objs


MAX_RECIPE_SOURCES = 10  # creatures / objects kept per recipe item (the likeliest ones)


def extract_recipe_sources(t):
    """Where recipe items (item class 9) come from that the drop table leaves out: creature drops
    under MIN_DB_CHANCE (a rare pattern is still the only way to learn it) and chests and other
    objects. Only sources with a known spot (or inside a dungeon). -> rows, object ids."""
    item, nyi = t.get("item") or {}, t.get("nyi") or {}
    recipes = {k for k, v in item.items() if isinstance(v, list) and len(v) > 4 and v[4] == 9 and f"i{k}" not in nyi}
    out, objs, maps = [], set(), dungeon_maps(t)
    for kind, table in (("c", t.get("drop") or {}), ("o", t.get("odrop") or {})):
        for iid, rows in table.items():
            if iid not in recipes or not isinstance(rows, list):
                continue
            keep = [r for r in rows if isinstance(r, list) and len(r) >= 2 and isinstance(r[0], int) and _num(r[1])
                    and (kind == "o" or r[1] < MIN_DB_CHANCE)
                    and (spots(t, f"{kind}{r[0]}") or inside(t, f"{kind}{r[0]}", maps))]
            keep.sort(key=lambda r: -r[1])
            for r in keep[:MAX_RECIPE_SOURCES]:
                out.append((int(iid), kind, r[0], min(10000, max(0, r[1])) / 10000))
                if kind == "o":
                    objs.add(r[0])
    return out, objs


def quest_starters(t):
    """(item, quest) for quests an item starts (looted or given: forever-db's start table), so a quest
    no NPC gives still has somewhere to begin: where the item drops."""
    quest = t.get("quest") or {}
    out = []
    for iid, q in (t.get("start") or {}).items():
        if iid.isdigit() and isinstance(q, int) and str(q) in quest:
            out.append((int(iid), q))
    return sorted(set(out))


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
    """Names and spawn points of the objects quests and fishing use (one only inside a dungeon: at
    the dungeon's entrance)."""
    obj, spz, dng = t.get("obj") or {}, t.get("spz") or {}, t.get("dng") or {}
    maps = dungeon_maps(t)
    names, spawns = [], []
    for oid in sorted(ids):
        v = obj.get(str(oid))
        names.append((oid, v[0] if isinstance(v, list) and v and isinstance(v[0], str) else None))
        by_map = spz.get(f"o{oid}") or {}
        for mid, coords in by_map.items():
            if str(mid).isdigit() and isinstance(coords, list):
                spawns += [(oid, int(mid), x, y) for x, y in _pairs(coords)[:MAX_OBJECT_SPAWNS] if _num(x, y)]
        if not by_map:
            aid = inside(t, f"o{oid}", maps)
            at = (dng.get(str(aid)) or [None, None, None])[2] if aid else None
            if isinstance(at, list) and len(at) >= 3 and _num(at[0], at[1], at[2]):
                spawns.append((oid, at[0], at[1], at[2]))
    return {"objects": names, "object_spawns": spawns}


def dungeon_maps(t):
    """{instance map: dungeon area id}: each dungeon (dng) by the map its area is on, so a creature
    forever-db only knows by a spot inside an instance gets its dungeon (and the entrance). An area
    named like the dungeon wins (the 1.12 area table reuses some ids), then one with an entrance."""
    area, dng = t.get("area") or {}, t.get("dng") or {}
    names = {}
    for k, v in dng.items():
        if k.isdigit() and isinstance(v, list) and v and isinstance(v[0], str):
            names.setdefault(v[0], []).append(int(k))
    best = {}
    for k, v in area.items():
        if not k.isdigit() or not isinstance(v, list) or len(v) < 2 or not isinstance(v[1], int) or v[1] in CONTINENTS:
            continue
        for aid in ([int(k)] if k in dng else []) + names.get(v[0], []):
            d = dng.get(str(aid)) or []
            score = (d[:1] == [v[0]], len(d) > 2 and isinstance(d[2], list), -aid)
            if v[1] not in best or score > best[v[1]][0]:
                best[v[1]] = (score, aid)
    return {m: aid for m, (_s, aid) in best.items()}


def inside(t, key, maps=None):
    """The dungeon a creature or object stands in when forever-db places it only inside instances
    (never in the open world), else None."""
    maps = dungeon_maps(t) if maps is None else maps
    on = (t.get("spw") or {}).get(key) or ()
    if not on or any(m in CONTINENTS for m in on):
        return None
    return next((maps[m] for m in on if m in maps), None)


def extract_world(t):
    """Every creature with a spawn point (for the encyclopedia, tooltips and XP), or inside a
    dungeon (placed at its entrance), what it drops, plus quests, vendors, flight masters and dungeons."""
    npc, nfac, gold = t["npc"], t.get("nfac") or {}, t.get("gold") or {}
    seen, ctype, resp = t.get("seen") or {}, t.get("ctype") or {}, t.get("resp") or {}
    ind, notes = t.get("ind") or {}, t.get("note") or {}
    maps = dungeon_maps(t)
    creatures, spawns = [], []
    for k, v in npc.items():
        if not k.isdigit() or not v or not isinstance(v[0], str):
            continue
        sp = spots(t, f"c{k}")
        within = inside(t, f"c{k}", maps)
        if not sp and not within:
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
        dungeon = dungeon if isinstance(dungeon, int) else within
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
    quests, quest_reqs, quest_rewards, quest_info = [], [], [], []
    qrw, qwk, qg, qx = t.get("qrw") or {}, t.get("qwk") or {}, t.get("qg") or {}, t.get("qx") or {}
    qe, qtext = t.get("qe") or {}, t.get("qtext") or {}
    nyi = t.get("nyi") or {}
    closed = never_open(qx, nyi)
    nyi_items = {int(k[1:]) for k in nyi if isinstance(k, str) and k[:1] == "i" and k[1:].isdigit()}
    recorded_rewards = defaultdict(set)  # rewards seen in game (rew): quest -> items
    for iid, qs in (t.get("rew") or {}).items():
        if iid.isdigit() and isinstance(qs, list):
            for q in qs:
                if isinstance(q, int):
                    recorded_rewards[q].add(int(iid))
    for k, v in (t.get("quest") or {}).items():
        if not k.isdigit() or not v or not isinstance(v[0], str) or int(k) in closed or placeholder_quest(v[0]):
            continue
        req = quest_req(int(k), qx.get(k))
        if req:
            quest_reqs.append(req)
        r = qrw.get(k) or []
        quest_rewards += reward_rows(int(k), r, recorded_rewards.get(int(k)), nyi_items)
        enders = [x for x in (qe.get(k) or []) if isinstance(x, str)][:4]
        objective = quest_objective(qtext.get(k))
        if enders or objective:
            quest_info.append((int(k), json.dumps(enders), objective))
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
    zones = zone_info(t)
    return {"creatures": creatures, "creature_spawns": spawns, "npc_homes": npc_homes(t, creatures, spawns),
            "creature_drops": creature_drops, "world_drops": world, "quests": quests, "quest_reqs": quest_reqs, "vendor_items": vendors,
            "taxi_nodes": taxi, "dungeons": dungeons, "trainers": trainers, "holidays": holidays,
            "quest_rewards": quest_rewards, "quest_info": quest_info, "container_loot": container_loot(t),
            "zone_info": zones,
            "mailboxes": mailbox_towns(mailboxes(t, zones), spawns, {c[0]: c[6] for c in creatures}, zones)}


def npc_homes(t, creatures, spawns):
    """(npc, map, x, y): the spots of friendly creatures with more than one spot that sit on one of
    the creature's own world spawn points (spw_at: the game server's spawn table, world yards), where
    it really stands. forever-db's spots also hold places players recorded, and some are another
    NPC's (Farmer Saldean listed at Goldshire and at Farmer Furlbrow's farm) or a point nobody stands
    at (Nixxrax Fillamug across Booty Bay). places.py picks these first."""
    from . import travel
    world, bounds = t.get("spw_at") or {}, travel.map_bounds(t)
    friendly = {c[0] for c in creatures if c[6]}
    by = defaultdict(list)
    for nid, mid, x, y in spawns:
        if nid in friendly and f"c{nid}" in world:
            by[nid].append((mid, x, y))
    out = []
    for nid, pts in by.items():
        if len(pts) < 2:
            continue
        server = [(g[0], g[i], g[i + 1]) for g in world[f"c{nid}"] if isinstance(g, list) and g
                  for i in range(1, len(g) - 1, 2) if _num(g[0], g[i], g[i + 1])]
        for mid, x, y in pts:
            b = bounds.get(mid)
            if not b or not _num(x, y):
                continue
            _m, cont, min_x, min_y, max_x, max_y = b
            wx, wy = max_x - y / 1000 * (max_x - min_x), max_y - x / 1000 * (max_y - min_y)
            near = max(HOME_YARDS, 2 * max(max_x - min_x, max_y - min_y) / 1000)  # (map units are whole numbers)
            if any(c == cont and (wx - a) ** 2 + (wy - b2) ** 2 <= near * near for c, a, b2 in server):
                out.append((nid, mid, x, y))
    return out


def reward_rows(qid, qrw_row, recorded=None, nyi_items=()):
    """(quest, item, choice) rows: qrw's fixed rewards (choice 0) and its choices (1), plus items only
    recorded as rewards in game (rew), counted as a choice: whether you get all of them isn't known."""
    choice = _ids(qrw_row[2]) if len(qrw_row) > 2 else []
    fixed = [i for i in (_ids(qrw_row[3]) if len(qrw_row) > 3 else []) if i not in choice]
    extra = sorted(set(recorded or ()) - set(choice) - set(fixed))
    return ([(qid, i, 0) for i in fixed if i not in nyi_items]
            + [(qid, i, 1) for i in choice + extra if i not in nyi_items])


def quest_objective(text):
    """A quest's objective text, one line ($B line breaks as spaces), whole. The $N / $C / $R / $G
    name, class, race and gender tokens are kept: whoever shows it fills them in."""
    if not isinstance(text, str) or not text.strip():
        return None
    return re.sub(r"\s+", " ", re.sub(r"\$[Bb]", " ", text)).strip()


def container_loot(t):
    """What containers (clams, trunks, lockboxes...) hold: (container, item, chance, src, n, opens).
    forever-db's container table (idrop) has the 1.12 rates, but a recorded opening in WoW: Forever
    replaces an item's rate from the very first one (one lockbox opened: its green at 100%). So
    containers opened MIN_OPENS times or more use the recordings alone ('rec'); the others use the
    1.12 rates of the items nobody recorded ('db'). Chance 0 = in the loot table, rate unknown."""
    by = defaultdict(list)
    for iid, rows in (t.get("idrop") or {}).items():
        if not iid.isdigit() or not isinstance(rows, list):
            continue
        for r in rows:
            if isinstance(r, list) and len(r) >= 2 and isinstance(r[0], int):
                by[r[0]].append((int(iid), r[1] if isinstance(r[1], int) and r[1] > 0 else 0))
    seen = t.get("seen") or {}
    out = []
    for c, rows in by.items():
        rec = {int(i): v for i, v in (seen.get(f"i{c}") or {}).items()
               if i.isdigit() and isinstance(v, list) and len(v) >= 2 and isinstance(v[0], int) and isinstance(v[1], int)}
        opens = max((v[1] for v in rec.values()), default=0)
        if opens >= MIN_OPENS:
            out += [(c, i, round(min(1.0, v[0] / opens), 5), "rec", v[0], opens) for i, v in rec.items() if v[0] > 0]
        else:
            out += [(c, i, min(10000, ch) / 10000, "db", None, None) for i, ch in rows if i not in rec]
    return out


FACTION_MASK = {0: "C", 2: "A", 4: "H"}  # the game's area faction groups (0: contested)


def zone_info(t):
    """(map, whose land: 'A' / 'H' / 'C' contested / None, lowest and highest level, continent, world
    bounds min x, min y, max x, max y) for every zone: faction from the game's area table (area,
    joined through umaa), levels from Shortest Path Forever's zone list (spf Zones)."""
    area, levels = t.get("area") or {}, (t.get("spf") or {}).get("Zones") or {}
    by_ui = {}
    for v in (t.get("umaa") or {}).values():
        if isinstance(v, list) and len(v) >= 12 and isinstance(v[0], int):
            by_ui.setdefault(v[0], v)
    out = []
    derived = None
    for mid, v in (t.get("umap") or {}).items():
        if not mid.isdigit() or not isinstance(v, list) or len(v) < 3 or v[2] != ZONE_TYPE:
            continue
        a = by_ui.get(int(mid))
        row = area.get(str(a[2])) if a and a[2] else None
        mask = row[4] if isinstance(row, list) and len(row) > 4 else None
        z = levels.get(mid) if isinstance(levels.get(mid), dict) else {}
        lo, hi = z.get("low"), z.get("high")
        if not (isinstance(lo, int) and isinstance(hi, int)) and not (row and _city(row)):
            if derived is None:
                derived = creature_levels(t)
            lo, hi = derived.get(int(mid), (None, None))
        out.append((int(mid), FACTION_MASK.get(mask), lo if isinstance(lo, int) else None,
                    hi if isinstance(hi, int) else None,
                    a[1] if a else None, a[7] if a else None, a[8] if a else None, a[10] if a else None,
                    a[11] if a else None))
    return out


def _city(area_row):
    """A capital city (the area table's capital flag): no level range in the game."""
    return isinstance(area_row, list) and len(area_row) > 5 and isinstance(area_row[5], int) and bool(area_row[5] & 0x100)


LEVEL_SPREAD = (0.1, 0.9)  # a zone's level range: the 10th to 90th percentile of its hostile creatures' levels


def creature_levels(t):
    """{uiMap: (low, high)} for zones Shortest Path Forever gives no levels: the levels of the hostile
    creatures that live there (10th to 90th percentile, one per spawn point)."""
    nfac = t.get("nfac") or {}
    by = defaultdict(list)
    for k, v in (t.get("npc") or {}).items():
        if not k.isdigit() or k in nfac or not isinstance(v, list) or len(v) < 4:
            continue
        lv = v[3] if isinstance(v[3], int) else v[2] if isinstance(v[2], int) else None
        if not lv:
            continue
        for mid, coords in ((t.get("spz") or {}).get(f"c{k}") or {}).items():
            if str(mid).isdigit() and isinstance(coords, list):
                by[int(mid)] += [lv] * (len(coords) // 2)
    out = {}
    for mid, lvs in by.items():
        if len(lvs) >= 20:
            lvs.sort()
            out[mid] = (lvs[int(len(lvs) * LEVEL_SPREAD[0])], lvs[min(len(lvs) - 1, int(len(lvs) * LEVEL_SPREAD[1]))])
    return out


def _inside(poly, x, y):
    pts = _pairs(poly)
    inside = False
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return inside


def mailboxes(t, zones):
    """(id, map, x, y, continent, world x, world y) for every mailbox in the open world (Shortest Path
    Forever's list, world yards): in the smallest zone whose border holds it (a city inside a zone
    wins), else whose map rectangle does; map position from the zone's world bounds."""
    bounds = {z[0]: z for z in zones if z[5] is not None and z[7] != z[5] and z[8] != z[6]}
    borders = defaultdict(list)  # continent -> [(area, map, loop)]
    for v in (t.get("zbord") or {}).values():
        if isinstance(v, dict) and v.get("ui") in bounds and isinstance(v.get("w"), list):
            for loop in v["w"]:
                if isinstance(loop, list) and len(loop) >= 6:
                    pts = _pairs(loop)
                    area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2
                    borders[v.get("c")].append((area, v["ui"], loop))
    out = []
    for k, m in ((t.get("spf") or {}).get("Mailboxes") or {}).items():
        if not k.isdigit() or not isinstance(m, dict):
            continue
        cont, x, y = m.get("map"), m.get("x"), m.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            continue
        # the smallest zone whose border holds it, then (cities have no border) the smallest zone
        # rectangle; the first whose map really covers the spot
        hits = sorted((a, ui) for a, ui, loop in borders.get(cont, ()) if _inside(loop, x, y))
        hits += sorted(((b[7] - b[5]) * (b[8] - b[6]), ui) for ui, b in bounds.items()
                       if b[4] == cont and b[5] <= x <= b[7] and b[6] <= y <= b[8])
        for _a, ui in hits:
            b = bounds[ui]
            mx = round((b[8] - y) / (b[8] - b[6]) * 1000)
            my = round((b[7] - x) / (b[7] - b[5]) * 1000)
            if 0 <= mx <= 1000 and 0 <= my <= 1000:
                out.append((int(k), ui, mx, my, cont, round(x, 1), round(y, 1)))
                break
    return out


TOWN_YARDS = 80  # a mailbox's town: the creatures standing within this many yards of it


def mailbox_towns(mail, spawns, facs, zones):
    """Whose town each mailbox stands in, from the creatures around it (guards, vendors,
    innkeepers): 'A' / 'H' when mostly that faction's, '' when neutral (Booty Bay, Ratchet,
    Gadgetzan) or unknown in a contested zone; with no creatures around, the zone's own faction.
    -> the mailbox rows with that appended."""
    z = {r[0]: r for r in zones}
    by_map = defaultdict(list)
    for nid, mid, x, y in spawns:
        if facs.get(nid):
            by_map[mid].append((nid, x, y))
    out = []
    for m in mail:
        mid, x, y = m[1], m[2], m[3]
        zr = z.get(mid)
        near = {"A": set(), "H": set(), "AH": set()}
        if zr and None not in zr[5:9]:
            sx, sy = (zr[8] - zr[6]) / 1000, (zr[7] - zr[5]) / 1000  # yards per map unit
            for nid, px, py in by_map.get(mid, ()):
                f = facs[nid]
                if f in near and math.hypot((px - x) * sx, (py - y) * sy) <= TOWN_YARDS:
                    near[f].add(nid)
        a, h = len(near["A"]), len(near["H"])
        if a >= 3 and a > 3 * h:
            f = "A"
        elif h >= 3 and h > 3 * a:
            f = "H"
        elif a + h + len(near["AH"]) >= 3:
            f = ""
        else:
            f = zr[1] if zr and zr[1] in ("A", "H") else ""
        out.append(tuple(m) + (f,))
    return out


def build_info(t):
    """The forever-db build (its date) and hash: what the app's data comes from."""
    meta = t.get("meta") or {}
    return {k: meta[k] for k in ("build", "hash") if isinstance(meta.get(k), str)}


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
    from . import learned
    learned.apply_loot(db)  # loot recorded in game, for the creatures this download has none for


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
    (shown in Settings) and retried a day later; the rest of the app works without this data."""
    url = URL if url is None else url
    if not url or (not force and not needs_sync(db)):
        return None
    try:
        raw = download(url)
        t = tables(raw)
        del raw
        rows = extract(t)
        build = build_info(t)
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
    info = {"fetched_at": int(time.time()), "v": DATA_VERSION, "counts": {k: len(v) for k, v in rows.items()},
            **build}
    db.kv_set("foreverdb_meta", info)
    db.kv_set("foreverdb_error", None)
    return info

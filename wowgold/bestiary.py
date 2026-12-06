"""The encyclopedia of creatures: every creature with a spawn point in WoW: Forever (forever-db),
what it drops and how often, what a kill is worth to you, how long a kill takes at your level,
the XP it gives (rested or not) and where it lives.

Drop rates: WoW: Forever kill recordings where 20+ kills were recorded ("recorded"), smaller
recordings ("few kills"), else the 1.12 server databases ("classic"). A classic rate the creature's
own recorded kills rule out (20+ kills, never seen, and that rate would have shown it with 99%
odds) is left out: forever-db's 1.12 table has a few such rows (Torn Fin Oracle: eight gems, herbs
and recipes at 45% each, none in 53 recorded kills). Values use the same rules as
the Farming tab (auction prices with demand caps, merchants for greys, world drops at a
discount). Kill time is a level-based model the addon replaces with your measured fights.

XP per kill is the Classic formula (WoW: Forever uses it): (5 x your level + 45) for a creature of
your level, +5% per level above you (up to 4), less below you down to zero at the "zero
difference", nothing for grey creatures; elites give double. Rested XP doubles kill XP until the
rested pool runs out. The addon measures what your kills really give and scales the formula.
"""
import math
from collections import defaultdict

from . import farming, gathering, learned

RANKS = {0: "Normal", 1: "Elite", 2: "Rare elite", 3: "Boss", 4: "Rare"}
ELITE = {1, 2, 3}
ELITE_HP = 3.0                 # an elite takes about three times as long to kill
RESPAWN_SECONDS = farming.RESPAWN_SECONDS
RARE_RESPAWN_SECONDS = 3 * 3600  # rares (and rare elites) come back after hours, not minutes
RARE = {2, 4}
DOUBT_KILLS = 20     # recorded kills enough to rule out a classic rate the item never showed up in
DOUBT_ODDS = 0.01    # ...when that rate would have dropped it at least once with 99% odds
MIN_SPACING, MAX_SPACING = 15.0, 150.0  # yards between spawns you fight
SORTS = ("ease", "gold_h", "xp_h", "level", "name", "value_kill")
XP_TOP = 160         # the XP list: the app's best this many creatures around your level (the addon gets their loops)


def zero_difference(level):
    for top, zd in ((7, 5), (9, 6), (11, 7), (15, 8), (19, 9), (29, 11), (39, 12), (44, 13), (49, 14), (54, 15),
                    (59, 16)):
        if level <= top:
            return zd
    return 17


def grey_level(level):
    """Creatures at or below this level give no XP (Classic)."""
    if level <= 5:
        return 0
    if level <= 39:
        return level - level // 10 - 5
    if level <= 59:
        return level - level // 5 - 1
    return level - 9


def kill_xp(mob_level, level, rank=0):
    """XP for one kill at your level (Classic formula), before rested bonus."""
    if not mob_level or not level:
        return 0
    if mob_level <= grey_level(level):
        return 0
    base = level * 5 + 45
    if mob_level >= level:
        xp = base * (1 + 0.05 * min(4, mob_level - level))
    else:
        xp = base * (1 - (level - mob_level) / zero_difference(level))
    xp = max(0.0, xp)
    if rank in ELITE:
        xp *= 2
    return int(round(xp))


def xp_per_kill(mob_level, level, rank=0, ratio=1.0):
    """XP a kill gives you: the formula times what your kills really give against it (ratio, from
    the addon). One rule for the XP list, Enemies and a quest's kills (Mobs.lua: ns.KillXPNow)."""
    return int(round(kill_xp(mob_level, level, rank) * (ratio or 1.0)))


def xp_with_rest(xp_h, rested):
    """XP an hour when a rested pool of `rested` XP doubles kill XP until it runs out."""
    return xp_h + min(rested or 0, xp_h)


def ease(mob_level, level, rank, fight_s):
    """(score, label): lower is easier. Level gap and elite status matter most, then fight time."""
    gap = (mob_level or level) - level
    score = fight_s * (ELITE_HP if rank in ELITE else 1.0) * (1.25 ** max(0, gap))
    if rank in (3,):
        return score * 3, "Boss"
    if rank in ELITE or gap >= 4:
        return score, "Very hard"
    if gap >= 2:
        return score, "Hard"
    if gap >= -2:
        return score, "Fair"
    return score, "Easy"


def load(db):
    """Creatures, drops and spawns from the database: loaded once per forever-db download."""
    creatures, no_rank = {}, set()
    for r in db.rows("SELECT id, name, sub, min_lv, max_lv, rank, fac, type, family, gold_avg, gold_min, gold_max, "
                     "gold_n, kills, respawn_s, dungeon, note FROM creatures"):
        creatures[r[0]] = {"id": r[0], "name": r[1], "sub": r[2], "min": r[3], "max": r[4], "rank": r[5] or 0,
                           "fac": r[6], "type": r[7], "family": r[8], "gold": r[9], "gold_min": r[10],
                           "gold_max": r[11], "gold_n": r[12], "kills": r[13] or 0, "respawn": r[14],
                           "dungeon": r[15], "note": r[16]}
        if r[5] is None:
            no_rank.add(r[0])
    # rank and levels the addon saw in game, for creatures forever-db has none for
    for nid, rank, lo, hi in db.rows("SELECT npc_id, rank, min_lv, max_lv FROM creature_facts"):
        c = creatures.get(nid)
        if c is None:
            continue
        if nid in no_rank:
            c["rank"] = rank
        if c["min"] is None and c["max"] is None:
            c["min"], c["max"] = lo, hi
    drops, looted, ruled_out = defaultdict(list), set(), {}
    quest_items = {r[0] for r in db.rows(farming.QUEST_ITEMS)}
    for nid, iid, ch, src, n, k in db.rows("SELECT npc_id, item_id, chance, src, n, kills FROM creature_drops"):
        looted.add(nid)
        if iid in quest_items:  # quest items only drop while you're on the quest: not loot
            continue
        kills = (creatures.get(nid) or {}).get("kills") or 0
        if src == "db" and kills >= DOUBT_KILLS and (1 - min(1.0, ch or 0)) ** kills < DOUBT_ODDS:
            ruled_out[(nid, iid)] = (ch, kills)  # the classic rate is wrong for this creature
            continue
        drops[nid].append((iid, ch, src, n, k))
    _blend_own(db, creatures, drops, quest_items)
    spawns = defaultdict(lambda: defaultdict(list))
    for nid, mid, x, y in db.rows("SELECT npc_id, map_id, x, y FROM creature_spawns"):
        spawns[nid][mid].append((x, y))
    spells = defaultdict(list)
    for nid, spell, n in db.rows("SELECT npc_id, spell, n FROM mob_spells ORDER BY n DESC"):
        spells[nid].append((spell, n))
    dungeons, entrances = {}, {}
    for aid, name, mid, x, y in db.rows("SELECT area_id, name, map_id, x, y FROM dungeons"):
        dungeons[aid] = name
        if mid and x is not None and y is not None:
            entrances[aid] = (mid, x, y)
    zone_names = {r[0]: r[1] for r in db.rows("SELECT map_id, name FROM zones")}
    return {"creatures": creatures, "drops": drops, "looted": looted, "spawns": spawns, "spells": spells,
            "dungeons": dungeons, "entrances": entrances, "zone_names": zone_names, "ruled_out": ruled_out}


RECORDED = ("rec", "few")  # forever-db's kill recordings (n of k kills)


def _blend_own(db, creatures, drops, quest_items):
    """Your own loot records (learned.own_loot), like the Farming tab's (farming.blend_own): money
    you looted on every creature ("mine_money"); for one with forever-db loot recordings of under
    learned.BLEND_BELOW kills, your kills and drops pooled with them. A pooled drop carries your
    kills as a sixth value."""
    own = learned.own_loot(db)
    for nid, rec in own.items():
        c = creatures.get(nid)
        if not c:
            continue
        money = learned.money_looted(rec)
        if money:
            c["mine_money"] = money
        k0, mine, ds = c["kills"], rec["kills"], drops.get(nid) or []
        if not mine or not 0 < k0 < learned.BLEND_BELOW or not any(d[2] in RECORDED for d in ds) \
                or any(d[2] == learned.OWN_SRC for d in ds):
            continue
        have = {d[0] for d in ds}
        drops[nid] = [(iid, ch, src, (n or 0) + rec["items"].get(iid, 0), (k or k0) + mine, mine) if src in RECORDED
                      else (iid, ch, src, n, k) for iid, ch, src, n, k in ds]
        drops[nid] += [(iid, 0, learned.OWN_SRC, n, k0 + mine, mine) for iid, n in sorted(rec["items"].items())
                       if iid not in have and iid not in quest_items]
        c["kills"], c["yours"] = k0 + mine, mine


def has_loot(data, nid):
    """Anything at all drops from it (quest items too): people fight it."""
    return nid in data.get("looted", ()) or bool(data["drops"].get(nid))


def hostile(c, faction, has_drops=False):
    """Creatures you can fight. forever-db's faction mark is who a creature is friendly to: none
    = hostile to everyone; 'A' / 'H' = that faction's own (your own faction's are friends; the
    other faction's are fair game: Hillsbrad Farmers, Kul Tiras Sailors, guards); 'AH' = hostile
    to neither: neutral creatures you attack first (Mottled Boars, Snapjaws) but also town folk
    friendly to everyone, so those count only when people really fight them (recorded kills,
    money or loot). Vendors, trainers and other titled service NPCs are never prey."""
    fac = c.get("fac")
    if not fac:
        return True
    if fac == ("A" if faction == "alliance" else "H") or c.get("sub"):
        return False
    if fac == "AH":
        return bool(c.get("kills") or c.get("gold_n") or has_drops)
    return True


def reaction(c, faction):
    """How it meets you: 'hostile', 'neutral' (won't attack first) or the faction it fights for."""
    fac = c.get("fac")
    if not fac:
        return "hostile"
    if fac == "AH":
        return "neutral"
    return "Alliance" if fac == "A" else "Horde"


class Valuer:
    """Value of one kill's loot, with the Farming tab's rules."""

    def __init__(self, m, items, cut, data_farm, opened=None):
        self.items = items
        self.prices = gathering.Prices(m, items, cut)
        self.opened = opened or {}  # {container: copper inside}
        self.money_lv = farming._money_by_level(data_farm["mobs"]) if data_farm else {}
        self.world_lv = farming._world_by_level(data_farm, self.prices, items, self.opened) if data_farm else {}
        self.world = (data_farm or {}).get("world") or {}
        self._unit = {}

    def unit(self, iid):
        if iid not in self._unit:
            self._unit[iid] = farming._unit(self.prices, self.items, iid, self.world, self.opened)
        return self._unit[iid]

    def loot(self, drops, lv):
        out, total, world = [], 0.0, 0.0
        for d in drops:
            iid, ch, src, n, k = d[:5]
            unit, proven, kind = self.unit(iid)
            it = self.items.get(iid) or {}
            if kind == "world":  # a random world drop: one creature's rate for one piece says nothing
                continue
            if src in ("rec", "few", "own") and k:  # (own: looted in game, recorded by the addon)
                ch = (n or 0) / (k + farming.PRIOR_KILLS)  # shrunk like the Farming tab
            v = ch * unit
            total += v
            out.append({"item_id": iid, "name": it.get("name") or f"Item #{iid}", "quality": it.get("quality"),
                        "chance": round(ch, 4), "unit": round(unit), "value": round(v, 1), "proven": proven,
                        "grey": kind == "grey", "src": src, "seen": n, "of": k})
            if len(d) > 5:
                out[-1]["yours"] = d[5]  # of the kills, yours (_blend_own)
        w = self.world_lv.get(lv)
        if w:
            world = w[0]
            total += world
        out.sort(key=lambda x: -x["value"])
        return out, total, world

    def money(self, c, lv):
        mine = c.get("mine_money")
        if mine and mine[1] >= learned.MONEY_KILLS:
            return mine[0], False  # what you looted, over enough of your kills
        if c["gold"] and (c["gold_n"] or 0) >= 3:
            return c["gold"], False
        return self.money_lv.get(lv, 0), True


def _zone_of(c, spawns, geo):
    best, pts = None, []
    for mid, xy in (spawns.get(c["id"]) or {}).items():
        if len(xy) > len(pts):
            best, pts = mid, xy
    zone = (geo.get("zones") or {}).get(best) if best else None
    return best, pts, zone


def _spacing(zone, n, pts=None):
    """Yards between neighbouring spawns. With the spawn points: n spawns over the map squares they
    occupy (the Farming tab's cells), so a dense camp reads as dense; spreading them over a share
    of the whole zone made nearly every creature hit MAX_SPACING, so every creature of a level got
    the same kill time."""
    if not zone or not n:
        return 60.0
    if pts:
        cells = {(int(x // farming.CELL_PERMILLE), int(y // farming.CELL_PERMILLE)) for x, y in pts}
        return min(MAX_SPACING, max(MIN_SPACING, farming._spacing(zone, len(cells), len(pts))))
    area = zone["w"] * zone["h"] * 0.25  # creatures live in part of a zone
    return min(MAX_SPACING, max(MIN_SPACING, 0.5 * math.sqrt(area / n)))


def entry(c, data, valuer, geo, p, level, combat=None, xp_ratio=1.0, rested=0, full=False):
    """One creature at your level: value per kill, kill time, gold and XP an hour, ease."""
    lv = max(1, min(c["max"] or c["min"] or 1, 83))
    loot, item_value, world = valuer.loot(data["drops"].get(c["id"], ()), lv)
    money, money_est = valuer.money(c, lv)
    value = money + item_value
    mid, pts, zone = _zone_of(c, data["spawns"], geo)
    measured = combat if combat and (combat.get("kills") or 0) >= 10 else None
    ratio = (measured or {}).get("ratio") or 1.0
    fight = farming.fight_seconds(lv, level, ratio) * (ELITE_HP if c["rank"] in ELITE else 1.0)
    walk = _spacing(zone, len(pts), pts) / farming.RUN_YARDS_S
    handling = farming.LOOT_SECONDS
    per_kill = farming.kill_seconds(fight, handling, walk, measured)
    respawn = c["respawn"] or (RARE_RESPAWN_SECONDS if c["rank"] in RARE else RESPAWN_SECONDS)
    by_spawns = len(pts) * 3600 / respawn * (1 - p.get("node_competition", 0.5)) if pts else 0
    kills_h = min(3600 / per_kill, by_spawns) if pts else 3600 / per_kill
    shut_in = not data["spawns"].get(c["id"]) and bool(c["dungeon"])  # only inside a dungeon: not farmable
    if shut_in:
        kills_h = 0
    xp = xp_per_kill(lv, level, c["rank"], xp_ratio)
    xp_h = xp * kills_h
    score, label = ease(lv, level, c["rank"], fight)
    row = {"npc_id": c["id"], "name": c["name"], "sub": c["sub"], "min_level": c["min"], "max_level": c["max"],
           "rank": c["rank"], "rank_name": RANKS.get(c["rank"], "Normal"), "type": c["type"], "family": c["family"],
           "map_id": mid, "zone": zone["name"] if zone else data.get("zone_names", {}).get(mid), "spawns": len(pts),
           "dungeon": data["dungeons"].get(c["dungeon"]) if c["dungeon"] else None,
           "reaction": reaction(c, p["faction"]),
           "money": round(money), "money_estimated": money_est, "item_value": round(item_value),
           "value_kill": round(value), "fight_s": round(fight, 1), "walk_s": round(walk, 1), "kill_s": round(per_kill, 1),
           "kills_h": round(kills_h, 1),
           "limited_by": "inside a dungeon" if shut_in else "respawns" if pts and by_spawns < 3600 / per_kill else "kill speed",
           "gold_h": round(value * kills_h), "xp": xp, "xp_h": round(xp_h),
           "xp_h_rested": round(xp_with_rest(xp_h, rested)), "ease": round(score, 1), "ease_label": label,
           "kills_recorded": c["kills"], "measured": bool(measured),
           # (a list row previews its 4 best drops; the creature's page has them all)
           "drops": loot if full else loot[:4], "world_value": round(world, 1)}
    if full:
        row.update({"money_range": [c["gold_min"], c["gold_max"]] if not money_est else None,
                    "respawn_s": c["respawn"], "note": c["note"], "fac": c["fac"],
                    "zones": sorted(([m, (geo.get("zones") or {}).get(m, {}).get("name")
                                      or data.get("zone_names", {}).get(m) or f"Map {m}", len(xy)]
                                     for m, xy in (data["spawns"].get(c["id"]) or {}).items()), key=lambda z: -z[2]),
                    "spots": {str(m): [[x, y] for x, y in xy] for m, xy in (data["spawns"].get(c["id"]) or {}).items()},
                    "spells": [[s, n] for s, n in data["spells"].get(c["id"], [])]})
        mine = c.get("mine_money")
        if mine:  # the money you looted, next to forever-db's coin range
            row["money_yours"] = [round(mine[0]), mine[1]]
            if c["gold_min"] is None:
                row["money_range"] = None
    return row


def browse(data, valuer, geo, p, level, q="", lo=None, hi=None, rank=None, zone=None, kind=None, sort="ease",
           then="gold_h", combat=None, xp_ratio=1.0, rested=0, limit=None, has_drops=False):
    """The encyclopedia list: hostile creatures matching the filters, sorted by ease (then gold or
    XP an hour), by gold or XP an hour, by level or by name."""
    q = (q or "").strip().lower()
    rows = []
    for c in data["creatures"].values():
        if not hostile(c, p["faction"], has_loot(data, c["id"])):
            continue
        lv = c["max"] or c["min"] or 0
        if lo is not None and lv < lo or hi is not None and (c["min"] or lv) > hi:
            continue
        if q and q not in c["name"].lower() and q not in (c["sub"] or "").lower():
            continue
        if rank is not None and c["rank"] != rank:
            continue
        if kind and (c["type"] or "").lower() != kind.lower():
            continue
        if zone and zone not in (data["spawns"].get(c["id"]) or {}):
            continue
        if has_drops and not data["drops"].get(c["id"]):
            continue
        rows.append(entry(c, data, valuer, geo, p, level, combat, xp_ratio, rested))
    total = len(rows)
    sort = sort if sort in SORTS else "ease"
    then = then if then in ("gold_h", "xp_h") else "gold_h"
    if sort == "ease":
        # easy first; among similar ease (same label), the best by gold or XP an hour
        order = {"Easy": 0, "Fair": 1, "Hard": 2, "Very hard": 3, "Boss": 4}
        rows.sort(key=lambda r: (order.get(r["ease_label"], 5), -(r[then] or 0)))
    elif sort == "name":
        rows.sort(key=lambda r: r["name"])
    elif sort == "level":
        rows.sort(key=lambda r: (r["max_level"] or 0, r["name"]))
    else:
        rows.sort(key=lambda r: -(r[sort] or 0))
    return {"rows": rows[:limit], "total": total, "level": level}


def xp_farm(data, valuer, geo, p, level, combat=None, xp_ratio=1.0, rested=0, top=XP_TOP):
    """The XP view (like the Gathering tab): the best `top` normal creatures around your level by
    XP an hour, each with a loop through its densest spawns to follow."""
    rows = []
    for c in data["creatures"].values():
        lv = c["max"] or c["min"] or 0
        if not hostile(c, p["faction"], has_loot(data, c["id"])) or c["rank"] not in (0, None) or c["dungeon"]:
            continue
        if not (level - farming.LEVEL_BELOW <= lv <= level + 3) or kill_xp(lv, level) <= 0:
            continue
        mid, pts, zone = _zone_of(c, data["spawns"], geo)
        if not zone or len(pts) < 4:
            continue
        rows.append(entry(c, data, valuer, geo, p, level, combat, xp_ratio, rested))
    rows.sort(key=lambda r: -r["xp_h"])
    rows = rows[:top]
    for r in rows:
        zone = geo["zones"][r["map_id"]]
        pts = data["spawns"][r["npc_id"]][r["map_id"]]
        route = gathering.plan_route(zone, [(r["npc_id"], x, y) for x, y in pts], lambda _o: 1.0,
                                     cell=farming.CELL_PERMILLE, max_cells=farming.MAX_STOPS,
                                     name_of=lambda _o, n=r["name"]: n)
        if route:
            r["waypoints"], r["loop_yards"] = route["waypoints"], route["loop_yards"]
    return rows

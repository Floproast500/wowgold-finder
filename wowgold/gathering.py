"""Gathering finder: the most profitable Mining, Herbalism, Skinning and Fishing a character
(or a party) can do at their skill levels, where to do it, and a route through each zone.

Data: node skill requirements, spawn points, zone sizes and skinnable creatures come from
forever-db (see foreverdb.py); what each node yields comes from gathering.json (the items and
how many of each), with forever-db's 1.12 loot chances where it knows them; prices come from
your auction house (what buyers actually pay, after the cut, capped by demand).

The gold-per-hour numbers are estimates: they depend on how many nodes other players take,
your mount and your route. Treat them as a ranking, not a promise.
"""
import json
import math
from collections import defaultdict
from pathlib import Path

from . import planner, terrain, world

PATH = Path(__file__).with_name("gathering.json")
NODE_PROFESSIONS = ("Mining", "Herbalism")
SKILLUP_CHANCE = {"orange": 1.0, "yellow": 0.7, "green": 0.25, "grey": 0.0}
SESSION_HOURS = 2       # demand check: what a 2-hour session gathers must sell within ~3 days
DEMAND_DAYS = 3
RESPAWN_SECONDS = 600   # a spawn point visited sooner than this is usually still empty
PARTY_SPLIT_BONUS = 0.3  # a second gatherer of the same kind finds ~30% more nodes, not 100%
PARTY_KILL_BONUS = 0.7   # each extra party member adds ~70% to the kill rate
PRISTINE = (249427, 249428, 249429)  # Forever's Pristine Leather, Hide and Scale
TRADE_GOODS_CLASS = 7    # forever-db's item class for ore, stone, gems, herbs and the like
IDLE_MINUTES = 90        # a gathering quest open longer than this was left running: it says nothing
# empty visits are weighed at the usual Competition (others take half the nodes): the same weight
# whatever Competition you set, so a zone's loop stays the same loop (the addon reworks it live)
TRUST_COMPETITION = 0.5

_DATA = None


def data():
    global _DATA
    if _DATA is None:
        _DATA = json.loads(PATH.read_text())
    return _DATA


def gatherable_item_ids():
    ids = set()
    for fam in data()["nodes"].values():
        ids.update(y[0] for y in fam.get("yield", ()))
    for tier in data()["fishing"]["tiers"]:
        ids.update(c[0] for c in tier["catch"])
    for y in data()["skinning"]["pristine"]:
        ids.add(y[0])
    return ids


def family(name, loot=None):
    """Yields [(item id, chance, avg qty)] for a node name (resolving "same_as"). loot: {item:
    chance} forever-db knows for this kind of node (geo["loot"][name]): its chances replace the
    estimates in gathering.json (which keeps the quantities, and the chances forever-db lacks:
    Forever's Scarce materials); the materials gathering.json leaves out come from it too, one at
    a time (Arcane Crystal from Small Thorium)."""
    nodes = data()["nodes"]
    fam = nodes.get(name)
    seen = set()
    while fam and "same_as" in fam and fam["same_as"] not in seen:
        seen.add(fam["same_as"])
        fam = nodes.get(fam["same_as"])
    if not fam:
        return None
    scarce = data()["scarce_chance"]
    loot = loot or {}
    out = [(iid, loot.get(iid) or (scarce if chance == "scarce" else chance), qty) for iid, chance, qty in fam["yield"]]
    have = {iid for iid, _c, _q in out}
    return out + [(iid, chance, 1) for iid, chance in sorted(loot.items()) if iid not in have]


def skill_color(profession, required, skill):
    y, g, grey = data()["colors"].get(profession, (25, 50, 100))
    if skill < required:
        return None
    d = skill - required
    return "orange" if d < y else "yellow" if d < g else "green" if d < grey else "grey"


def skinning_required(level):
    """Skinning skill needed for a creature of this level (Classic formula, unchanged in Forever)."""
    if level is None:
        return None
    if level <= 10:
        return 1
    if level <= 20:
        return (level - 10) * 10
    return level * 5


# ---- geography (loaded once per forever-db download) ------------------------------------

def load_geo(db):
    zones = {}
    for mid, name, parent, typ, w, h in db.q("SELECT map_id, name, parent, type, width_yd, height_yd FROM zones"):
        if typ == 3 and w and h:
            zones[mid] = {"map_id": mid, "name": name, "parent": parent, "w": w, "h": h}
    nodes = {r[0]: {"id": r[0], "name": r[1], "profession": r[2], "skill": r[3]}
             for r in db.q("SELECT object_id, name, profession, skill FROM gather_nodes")}
    spawns = defaultdict(list)  # map -> [(object, x, y)]
    for oid, mid, x, y in db.rows("SELECT object_id, map_id, x, y FROM gather_spawns"):
        if mid in zones and oid in nodes:
            spawns[mid].append((oid, x, y))
    npcs = {r[0]: {"id": r[0], "name": r[1], "min": r[2], "max": r[3]}
            for r in db.q("SELECT id, name, min_lv, max_lv FROM npcs")}
    skins = defaultdict(list)  # npc -> [(item, chance)]
    for iid, nid, chance in db.q("SELECT item_id, npc_id, chance FROM skin_sources"):
        skins[nid].append((iid, chance))
    npc_spawns = defaultdict(lambda: defaultdict(int))  # map -> npc -> count
    for nid, mid, _x, _y in db.rows("SELECT npc_id, map_id, x, y FROM npc_spawns"):
        if mid in zones:
            npc_spawns[mid][nid] += 1
    by_name = {z["name"]: mid for mid, z in zones.items()}
    pools, pool_spawns = load_pools(db, zones)
    return {"zones": zones, "nodes": nodes, "spawns": spawns, "npcs": npcs, "skins": skins,
            "npc_spawns": npc_spawns, "zone_by_name": by_name, "loot": node_loot(db, nodes, spawns),
            "zinfo": world.load_zone_info(db), "mailboxes": world.load_mailboxes(db),
            "pools": pools, "pool_spawns": pool_spawns}


def load_pools(db, zones):
    """Fishing pools (forever-db): {pool: {name, loot: {item: chance}}}, {map: [(pool, x, y)]}."""
    pools = {}
    for oid, iid, ch in db.q("SELECT object_id, item_id, chance FROM pool_loot"):
        pools.setdefault(oid, {"id": oid, "name": None, "loot": {}})["loot"][iid] = ch
    for oid, name in db.q("SELECT id, name FROM objects WHERE id IN (SELECT object_id FROM pool_loot)"):
        if oid in pools:
            pools[oid]["name"] = name
    names = {iid: name for iid, name in db.q("SELECT id, name FROM fdb_items WHERE id IN (SELECT item_id FROM pool_loot)")}
    for p in pools.values():
        p["names"] = {iid: names.get(iid) for iid in p["loot"]}
    spawns = defaultdict(list)
    for oid, mid, x, y in db.rows("SELECT object_id, map_id, x, y FROM object_spawns "
                                  "WHERE object_id IN (SELECT object_id FROM pool_loot)"):
        if mid in zones and oid in pools:
            spawns[mid].append((oid, x, y))
    return pools, dict(spawns)


def node_loot(db, nodes, spawns):
    """{node name: {item: chance}} from forever-db's node loot: for each kind, the node object
    with the most spawn points that has loot data (the same kind can have several objects).
    Items gathering.json doesn't list for that kind count only when they're trade goods (ore,
    stone, gems, herbs): the tables also hold quest items that drop only while you're on the
    quest (Blood Shard, Tainted Vitriol) and rings at 100% on some herbs, not a node's loot."""
    trade = {r[0] for r in db.q("SELECT id FROM fdb_items WHERE class_id=?", (TRADE_GOODS_CLASS,))}
    trade |= {r[0] for r in db.q("SELECT id FROM items WHERE item_class='Trade Goods'")}
    count = defaultdict(int)
    for pts in spawns.values():
        for oid, _x, _y in pts:
            count[oid] += 1
    by_obj = defaultdict(dict)
    for oid, iid, chance in db.q("SELECT object_id, item_id, chance FROM node_loot"):
        if oid in nodes and chance:
            by_obj[oid][iid] = chance
    out = {}
    for oid in sorted(by_obj, key=lambda o: (-count.get(o, 0), o)):
        name = nodes[oid]["name"]
        if name not in out:
            known = {iid for iid, _c, _q in family(name) or ()}
            out[name] = {iid: ch for iid, ch in by_obj[oid].items() if iid in known or iid in trade}
    return out


# ---- prices --------------------------------------------------------------------------

class Prices:
    """Net value of one unit you gather: what buyers pay on your auction house after the cut
    (the asking price when nothing has been seen selling yet), never below a vendor's price.
    Units beyond what sells in a few days are only worth the vendor price."""

    def __init__(self, m, items, cut):
        self.m, self.items, self.cut = m, items, cut

    def unit(self, iid):
        key = str(iid)
        sell, ev = self.m.sale_price(key) if self.m else (None, None)
        net = sell * (1 - self.cut) if sell else 0
        vendor = (self.items.get(iid) or {}).get("sell_price") or 0
        return max(net, vendor), ev == "sold"

    def demand_cap(self, iid):
        """Units the market takes within DEMAND_DAYS, or None if unknown."""
        if not self.m:
            return None
        key = str(iid)
        rate = self.m.rate_lower(key)
        if rate:
            return rate * DEMAND_DAYS
        listed = self.m.quantity(key)
        return max(5, listed * 0.25) if listed else None

    def capped(self, iid, units_per_hour, price=None):
        """Average value per unit when gathering units_per_hour for a session. price: what one is
        worth to you, when it isn't the auction price (a container's contents, if you open it)."""
        unit, proven = self.unit(iid)
        price = unit if price is None else price
        cap = self.demand_cap(iid)
        session = units_per_hour * SESSION_HOURS
        if cap is None or session <= cap or session <= 0:
            return price, proven, False
        vendor = (self.items.get(iid) or {}).get("sell_price") or 0
        return (cap * price + (session - cap) * vendor) / session, proven, True


# ---- routes ---------------------------------------------------------------------------

def _dist(a, b, zone):
    return math.hypot((a[0] - b[0]) / 1000 * zone["w"], (a[1] - b[1]) / 1000 * zone["h"])


def order_loop(points, zone, start=None):
    """Nearest-neighbour tour through the points, improved with 2-opt. -> (order, yards)."""
    n = len(points)
    if n <= 1:
        return list(range(n)), 0.0
    first = 0
    if start:
        first = min(range(n), key=lambda i: _dist(points[i], start, zone))
    tour, left = [first], set(range(n)) - {first}
    while left:
        last = points[tour[-1]]
        nxt = min(left, key=lambda i: _dist(points[i], last, zone))
        tour.append(nxt)
        left.remove(nxt)
    improved = True
    while improved:
        improved = False
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                a, b = points[tour[i - 1]], points[tour[i]]
                c, d = points[tour[j]], points[tour[(j + 1) % n]]
                if _dist(a, c, zone) + _dist(b, d, zone) < _dist(a, b, zone) + _dist(c, d, zone) - 1e-6:
                    tour[i:j + 1] = reversed(tour[i:j + 1])
                    improved = True
    length = sum(_dist(points[tour[i]], points[tour[(i + 1) % n]], zone) for i in range(n))
    return tour, length


MAX_ROUTE_SPOTS = 240  # spawn points shown on the in-game map per route


def plan_route(zone, points, value_of, cell=60, max_cells=14, start=None, name_of=None):
    """points: [(object id, x, y)] you can gather; value_of(object) -> value per node.
    Groups spawn points into cells, keeps the most valuable ones and loops through them.
    Every stop is a real spawn point (the one nearest the middle of its cell's value), so the
    map pin points at a place where a node can be, not at empty ground between them.
    -> {waypoints: [[x, y, spots here, main node]], spots: [[x, y]], loop_yards,
        covered: {object: spawn points on the route}} or None"""
    cells = defaultdict(list)
    for oid, x, y in points:
        cells[(x // cell, y // cell)].append((oid, x, y))
    scored = []
    for key, pts in cells.items():
        val = sum(value_of(o) for o, _x, _y in pts)
        if val > 0:
            w = [max(value_of(o), 1e-9) for o, _x, _y in pts]
            cx = sum(wi * x for wi, (_o, x, _y) in zip(w, pts)) / sum(w)
            cy = sum(wi * y for wi, (_o, _x, y) in zip(w, pts)) / sum(w)
            _o, sx, sy = min(pts, key=lambda p: (p[1] - cx) ** 2 + (p[2] - cy) ** 2)
            scored.append((val, (sx, sy), pts))
    if not scored:
        return None
    scored.sort(key=lambda s: -s[0])
    top = scored[0][0]
    chosen = [s for s in scored[:max_cells] if s[0] >= top * 0.15]
    centers = [c for _v, c, _p in chosen]
    tour, length = order_loop(centers, zone, start)
    covered = defaultdict(int)
    for _v, _c, pts in chosen:
        for oid, _x, _y in pts:
            covered[oid] += 1
    if len(chosen) == 1:  # one hot spot: circle it
        length = 2 * math.pi * cell / 1000 * min(zone["w"], zone["h"]) / 2
    def stop(i):
        _v, (x, y), pts = chosen[i]
        names = defaultdict(int)
        for o, _x, _y in pts:
            names[(name_of(o) if name_of else None) or ""] += 1
        main = max(names, key=names.get)
        return [x, y, len(pts), main] if main else [x, y, len(pts)]
    spots = sorted({(x, y) for _v, _c, pts in chosen for _o, x, y in pts})
    if len(spots) > MAX_ROUTE_SPOTS:
        spots = spots[::len(spots) // MAX_ROUTE_SPOTS + 1]
    return {"waypoints": [stop(i) for i in tour], "spots": [list(s) for s in spots],
            "loop_yards": round(length), "covered": dict(covered)}


# ---- spots: one node at a time, several possible kinds -----------------------------------

def _pools():
    return data().get("pools") or {}


def spot_shares(objects, nodes):
    """{object: share of the spot's spawns} for a spot that can hold these node kinds. Rare
    kinds (silver, gold, truesilver) take a small share; the common kinds split the rest."""
    pool = _pools()
    rare_names, rs = pool.get("rare", []), pool.get("rare_share", 0.1)
    named = [o for o in objects if o in nodes]
    rares = [o for o in named if any(r in nodes[o]["name"] for r in rare_names)]
    commons = [o for o in named if o not in rares]
    if not commons:
        return {o: 1 / len(rares) for o in rares} if rares else {}
    r_total = min(0.5, rs * len(rares))
    out = {o: r_total / len(rares) for o in rares}
    out.update({o: (1 - r_total) / len(commons) for o in commons})
    return out


def spots_of(points, nodes):
    """Distinct spots of a zone: [(x, y, {object: share})] (a spot is one place, one profession)."""
    by = defaultdict(list)
    for o, x, y in points:
        node = nodes.get(o)
        if node:
            key = (x, y, node["profession"])
            if o not in by[key]:
                by[key].append(o)
    return [(x, y, spot_shares(objs, nodes)) for (x, y, _p), objs in by.items()]


def spot_trust(misses, p, dead):
    """How much a spot still counts after `misses` empty visits (and none with a node): a node is
    up at a spot only `p` of the time, so an empty visit is what you'd expect most times; many in a
    row say the spot may be one that never has one (`dead`: how many spawn points are like that, a
    guess). -> the chance it's a real spot after those visits, against the chance before (1: no
    visits). The addon's ns.SpotTrust is the same sum."""
    if misses <= 0 or not p or p <= 0:
        return 1.0
    stay = (1 - min(p, 0.999)) ** misses
    return stay / ((1 - dead) * stay + dead)


def trust(spot, zone, confirmed, misses, p, dead=None):
    """How much to count a spot from what you saw there: gathered at = 1.5x (seen_bonus); came by
    and found nothing: spot_trust (p: the chance a visit finds a node up), so spots that never
    have anything fade out of the loops, and a few unlucky visits don't."""
    if any(_dist(spot, q, zone) < 15 for q in confirmed):
        return _pools().get("seen_bonus", 1.0)
    k = sum(1 for q in misses if _dist(spot, q, zone) < 25)
    return spot_trust(k, p, _pools().get("dead_share", 0.25) if dead is None else dead)


def short_name(name):
    for cut in (" Mineral Vein", " Vein", " Deposit"):
        name = name.replace(cut, "")
    return name.replace("Ooze Covered ", "Ooze ")


def zone_spots(geo):
    """{map: {node kind: spots}}: where each kind grows, counted the way routes count them: each
    spot once (it holds one node at a time), split by the odds of each kind, and only spots you
    can walk to (not up a mesa). The Gathering tab's zone counts and "most in" both use it."""
    if "_zone_spots" not in geo:
        out = {}
        for mid, pts in geo["spawns"].items():
            zc = {}
            for x, y, shares in spots_of(pts, geo["nodes"]):
                if not terrain.reachable(mid, x, y):
                    continue
                for oid, share in shares.items():
                    name = geo["nodes"][oid]["name"]
                    if family(name):
                        zc[name] = zc.get(name, 0) + share
            if zc:
                out[mid] = zc
        geo["_zone_spots"] = out
    return geo["_zone_spots"]


def node_families(geo, prices):
    """{node kind: {prof, skill, value (copper a node, to you), items, best (the zone with the most
    spots of it you can reach), best_n (its spots)}} for every kind that spawns in the open world:
    the one source for the Gathering tab's next unlocks, the addon's zone lists and its "most in"."""
    counts = zone_spots(geo)
    out = {}
    for mid, pts in geo["spawns"].items():
        for oid in {o for o, _x, _y in pts}:
            node = geo["nodes"][oid]
            fam = family(node["name"], (geo.get("loot") or {}).get(node["name"]))
            if not fam:
                continue
            f = out.get(node["name"])
            if f is None:
                f = out[node["name"]] = {
                    "prof": node["profession"], "skill": node["skill"],
                    "value": round(sum(c * q * prices.unit(i)[0] for i, c, q in fam)),
                    "items": [i for i, _c, _q in fam], "best": None, "best_n": 0}
            f["skill"] = min(f["skill"], node["skill"])
    for name, f in out.items():
        where = sorted((-zc[name], geo["zones"][mid]["name"]) for mid, zc in counts.items()
                       if zc.get(name) and mid in geo["zones"])
        if where:
            f["best"], f["best_n"] = where[0][1], round(-where[0][0], 1)
    return out


# ---- your own results: how gathering quests actually went ------------------------------

def quest_professions(task_id):
    """What a finished gathering quest measured: "Mining" for a Mining loop, "Herbalism+Mining"
    for both, "Fishing" for a pool loop; None when its result isn't counted (a skinning task lists
    no items, so what you skinned never shows in its result)."""
    parts = str(task_id or "").split(":")
    if parts[0] == "route" and len(parts) >= 3 and parts[2]:
        return parts[2]
    if parts[0] == "pools":
        return "Fishing"
    return None


def calibration(results):
    """How your gathering quests went against their estimates, per profession (a Mining loop's
    results adjust Mining loops only): {professions: {factor, quests, estimated, actual, minutes}}.
    A quest's estimate is an hour's gold; one that ran 15 minutes is held to a quarter of it, one
    left open past IDLE_MINUTES (you did something else) doesn't count, nor one closed within
    minutes. factor (None until CALIBRATE_MIN quests) is actual / estimated, within
    CALIBRATE_RANGE. The estimate is the model's own: quests save the factor their number had
    (cal), so it's taken back out and results never feed on themselves."""
    out = {}
    session = planner.GATHER_SESSION
    for r in results or ():
        if not isinstance(r, dict) or r.get("kind") != "gather":
            continue
        key = quest_professions(r.get("task"))
        minutes = float(r.get("minutes") or 0)
        if not key or minutes < planner.CALIBRATE_MIN_MINUTES or minutes > IDLE_MINUTES:
            continue
        est = float(r.get("est") or 0) / (float(r.get("cal") or 0) or 1.0)
        s = out.setdefault(key, {"quests": 0, "estimated": 0.0, "actual": 0.0, "minutes": 0.0})
        s["quests"] += 1
        s["estimated"] += est * min(minutes, session) / session
        s["actual"] += float(r.get("actual") or 0)
        s["minutes"] += minutes
    lo, hi = planner.CALIBRATE_RANGE
    for s in out.values():
        s["factor"] = (round(min(hi, max(lo, s["actual"] / s["estimated"])), 3)
                       if s["quests"] >= planner.CALIBRATE_MIN and s["estimated"] > 0 else None)
        s["estimated"], s["actual"], s["minutes"] = round(s["estimated"]), round(s["actual"]), round(s["minutes"])
    return out


def _cal_note(c):
    """What a calibrated row says about it: {factor, quests}."""
    return {"factor": round(c["factor"], 2), "quests": c["quests"]}


# ---- the finder ----------------------------------------------------------------------

def _speed(level, a):
    sp = a["speed_yards_per_sec"]
    if not level or level >= 40:
        return sp["mount60"]
    return sp["walk"]


def members_from(profile, party=None, professions_by_id=None):
    """[{name, level, skills: {"Mining": 148, "Blacksmithing": 109, ...}}] for you (and your
    party). professions_by_id ({id: name}) names the non-gathering professions too."""
    name_of = {v: k for k, v in data()["professions"].items()}
    name_of.update({k: v for k, v in (professions_by_id or {}).items() if k not in name_of})

    def skills(profs):
        return {name_of[p["id"]]: p["skill"] for p in profs if p["id"] in name_of}

    char = profile.get("character") or {}
    me = {"name": char.get("name") or "You", "level": char.get("level"), "skills": skills(profile["professions"]),
          "you": True}
    out = [me]
    for m in party or []:
        out.append({"name": m.get("name") or "?", "level": m.get("level"), "skills": skills(m.get("professions") or []),
                    "you": False})
    return out


def finder(m, items, geo, profile, members, cut, current_map=None, current_pos=None, seen=None, empty=None,
           calibration=None):
    """seen: {map: [(x, y)]} spots where the addon saw you gather (they count for more);
    empty: {map: [(x, y)]} stops where you found nothing (spot_trust: spots that never have
    anything fade out of the loops); calibration: gathering.calibration() of your quests (each
    loop's gold an hour follows how your quests of its professions went)."""
    d = data()
    cal = calibration or {}
    pool = d.get("pools") or {}
    a = d["assumptions"]
    prices = Prices(m, items, cut)
    competition = profile.get("node_competition", 0.5)
    p_visit = a["node_active_share"] * (1 - competition)
    p_trust = a["node_active_share"] * (1 - TRUST_COMPETITION)  # (what an empty visit is weighed by)
    level = min([x["level"] for x in members if x.get("level")] or [None]) if members else None
    speed = _speed(level, a)
    names = {iid: (items.get(iid) or {}).get("name") or f"Item #{iid}" for iid in gatherable_item_ids()}
    for loot in (geo.get("loot") or {}).values():  # (materials only forever-db lists)
        names.update({iid: (items.get(iid) or {}).get("name") or f"Item #{iid}" for iid in loot if iid not in names})

    # who can gather what
    best_skill = {}
    count_with = defaultdict(int)
    for mem in members:
        for prof, sk in mem["skills"].items():
            best_skill[prof] = max(best_skill.get(prof, 0), sk)
            count_with[prof] += 1

    def node_value(oid):
        """Uncapped value per node (used to pick route cells), or 0 if nobody can gather it."""
        node = geo["nodes"].get(oid)
        if not node or node["profession"] not in best_skill or node["skill"] > best_skill[node["profession"]]:
            return 0.0
        fam = family(node["name"], (geo.get("loot") or {}).get(node["name"]))
        if not fam:
            return 0.0
        return sum(chance * qty * prices.unit(iid)[0] for iid, chance, qty in fam)

    node_vals = {oid: node_value(oid) for oid in geo["nodes"]}

    routes = []
    for mid, pts in geo["spawns"].items():
        zone = geo["zones"][mid]
        here = {o for o, _x, _y in pts if node_vals.get(o)}
        if not here:
            continue

        def grey(o):
            node = geo["nodes"][o]
            return skill_color(node["profession"], node["skill"], best_skill.get(node["profession"], 0)) == "grey"
        # grey kinds (no more skill points) aren't worth stopping for: copper for a 160 miner
        skip_grey = bool(pool.get("skip_grey"))

        def worth(o, skip_grey=skip_grey):
            """What stopping for this kind is worth to you here (0: ride past it)."""
            v = node_vals.get(o) or 0.0
            if v and skip_grey and grey(o):
                return 0.0
            return v
        confirmed = (seen or {}).get(mid) or []
        misses = (empty or {}).get(mid) or []
        spots = []
        for x, y, shares in spots_of(pts, geo["nodes"]):
            ev = sum(s * worth(o) for o, s in shares.items())
            if ev <= 0:
                continue
            if not terrain.reachable(mid, x, y):  # up a mesa (bridges only) or the like: never a stop
                continue
            ev *= trust((x, y), zone, confirmed, misses, p_trust)
            spots.append((x, y, shares, ev))
        if len(spots) < 3:
            continue

        def label(k, spots=spots, worth=worth):
            kinds = sorted(((s * worth(o), o) for o, s in spots[k][2].items() if worth(o)), reverse=True)
            return "/".join(short_name(geo["nodes"][o]["name"]) for _v, o in kinds[:2])
        start = current_pos if current_map == mid else None
        r = plan_route(zone, [(k, x, y) for k, (x, y, _s, _e) in enumerate(spots)], lambda k: spots[k][3],
                       cell=a["route_cell_permille"], max_cells=a["route_max_cells"], start=start, name_of=label)
        if not r:
            continue
        # nodes of each kind you'd find on the loop: each spot counts once, split by its odds
        covered = defaultdict(float)
        for k in r["covered"]:
            for o, s in spots[k][2].items():
                if worth(o):
                    covered[o] += s
        r["covered"] = dict(covered)
        travel_s = max(60.0, r["loop_yards"] / speed)
        availability = min(1.0, travel_s / RESPAWN_SECONDS)
        by_prof = defaultdict(float)
        for oid, n in r["covered"].items():
            by_prof[geo["nodes"][oid]["profession"]] += n
        found = {oid: n * p_visit * availability * (1 + PARTY_SPLIT_BONUS * (count_with[geo["nodes"][oid]["profession"]] - 1))
                 for oid, n in r["covered"].items()}
        per_loop = sum(found.values())
        # the gathering itself, shared by whoever in the party has the profession (a party member
        # who can't mine doesn't make the mining go faster)
        gather_s = sum(f * a["gather_seconds"] / max(1, count_with[geo["nodes"][oid]["profession"]])
                       for oid, f in found.items())
        loop_s = travel_s + gather_s
        loops_h = 3600 / loop_s
        nodes_h = per_loop * loops_h
        # what the route yields per hour, item by item, with demand caps
        units_h = defaultdict(float)
        mix = []
        skillups = defaultdict(float)
        for oid, f in found.items():
            node = geo["nodes"][oid]
            for iid, chance, qty in family(node["name"], (geo.get("loot") or {}).get(node["name"])) or ():
                units_h[iid] += f * loops_h * chance * qty
            color = skill_color(node["profession"], node["skill"], best_skill.get(node["profession"], 0))
            skillups[node["profession"]] += f * loops_h * SKILLUP_CHANCE.get(color, 0)
            mix.append({"node": node["name"], "profession": node["profession"], "spawns": round(r["covered"][oid], 1),
                        "skill": node["skill"], "color": color, "value_node": round(node_vals[oid])})
        item_rows, gold_h, proven_h = [], 0.0, 0.0
        for iid, u in units_h.items():
            val, proven, capped = prices.capped(iid, u)
            gold_h += u * val
            proven_h += u * val if proven else 0
            item_rows.append({"item_id": iid, "name": names.get(iid) or f"Item #{iid}", "units_h": round(u, 1),
                              "value_h": round(u * val), "unit_value": round(val), "proven": proven,
                              "demand_capped": capped})
        item_rows.sort(key=lambda x: -x["value_h"])
        proven_share = round(proven_h / gold_h, 2) if gold_h else 0
        c = cal.get("+".join(sorted(by_prof))) or {}
        estimate_h = gold_h
        if c.get("factor"):
            gold_h *= c["factor"]  # how your quests of these professions actually went
        merged = {}
        for x in mix:
            k = x["node"]
            if k in merged:
                merged[k]["spawns"] += x["spawns"]
            else:
                merged[k] = dict(x)
        routes.append({
            "map_id": mid, "zone": zone["name"], "professions": sorted(by_prof),
            "gold_h": round(gold_h), "nodes_h": round(nodes_h, 1),
            "value_node": round(gold_h / nodes_h) if nodes_h else 0,
            "skillups_h": {k: round(v, 1) for k, v in skillups.items()},
            "loop_yards": r["loop_yards"], "loop_minutes": round(loop_s / 60, 1),
            # a loop's seconds on the way and gathering each node found (the addon reworks the loop
            # for another Competition from them)
            "loop_travel_s": round(travel_s, 1),
            "node_s": round(gather_s / per_loop, 3) if per_loop else a["gather_seconds"],
            **({"estimate_h": round(estimate_h), "calibration": _cal_note(c)} if c.get("factor") else {}),
            "waypoints": r["waypoints"],
            # every spot worth checking in the zone, for the addon to lead you to the nearest one
            # worth the walk: [x, y, value for you (copper per visit), what's likely there]
            "spots": [[x, y, round(ev), label(k)] for k, (x, y, _s, ev)
                      in sorted(enumerate(spots), key=lambda e: -e[1][3])],
            "mix": sorted(merged.values(), key=lambda x: -x["spawns"]),
            "items": item_rows, "proven_share": proven_share,
            "here": mid == current_map,
        })
    routes.sort(key=lambda r: -r["gold_h"])

    leveling = {}
    for prof in NODE_PROFESSIONS:
        if prof in best_skill:
            rows = [r for r in routes if r["skillups_h"].get(prof)]
            rows.sort(key=lambda r: -r["skillups_h"][prof])
            leveling[prof] = [{"zone": r["zone"], "map_id": r["map_id"], "skillups_h": r["skillups_h"][prof],
                               "gold_h": r["gold_h"]} for r in rows]

    return {
        "members": members, "routes": routes, "leveling": leveling,
        "unlocks": unlocks(geo, best_skill, prices),
        "calibration": cal,
        "skinning": skinning(geo, members, best_skill.get("Skinning"), count_with.get("Skinning", 0), prices,
                             (profile.get("kill_rate") or 40), level),
        "fishing": fishing(geo, best_skill.get("Fishing"), prices),
        "pools": fishing_pools(geo, best_skill.get("Fishing"), prices, competition, level, current_map, current_pos,
                               {iid: (items.get(iid) or {}).get("name") for p in (geo.get("pools") or {}).values()
                                for iid in p["loot"]}, cal.get("Fishing")),
        "assumptions": {"node_competition": competition, "speed_yards_per_sec": speed,
                        # what an empty visit is weighed by: a visit finds a node up this often at the usual
                        # Competition (and the guess at spots that never have one)
                        "node_chance": round(p_trust, 4), "dead_share": pool.get("dead_share", 0.25),
                        "gather_seconds": a["gather_seconds"], "kill_rate": (profile.get("kill_rate") or 40),
                        "casts_per_hour": a["fishing_casts_per_hour"],
                        "pool_catches": d["fishing"].get("pool_catches"),
                        "pool_active_share": d["fishing"].get("pool_active_share")},
    }


def unlocks(geo, best_skill, prices):
    """The next few node types each gathering profession opens up (3 each, nearest first; ties by
    name), and the zone with the most spots of each you can reach (node_families)."""
    fams = node_families(geo, prices)
    out = []
    for prof in NODE_PROFESSIONS:
        if prof not in best_skill:
            continue
        skill = best_skill[prof]
        # (a kind with no spot you can reach in the open world isn't listed: quest veins and the like)
        nxt = sorted((f["skill"], name) for name, f in fams.items()
                     if f["prof"] == prof and f["skill"] > skill and f["best"])
        for need, name in nxt[:3]:
            f = fams[name]
            out.append({"profession": prof, "node": name, "skill": need, "points_away": need - skill,
                        "value_node": f["value"], "best_zone": f["best"], "spawns": f["best_n"]})
    out.sort(key=lambda u: (u["points_away"], u["node"]))
    return out


def skin_value(skins, prices):
    """What one skin is worth (skins: [(item, chance)], forever-db's): the same number on the
    Gathering tab, Farming, Enemies and the addon. Forever's Pristine materials: forever-db's
    measured rate for the creature if it has one, else the flat estimate from gathering.json."""
    per = sum(ch * prices.unit(iid)[0] for iid, ch in skins)
    if not any(iid in PRISTINE for iid, _ch in skins):
        per += sum(ch * q * prices.unit(iid)[0] for iid, ch, q in data()["skinning"]["pristine"])
    return per


def party_kills(members):
    """Kills an hour a party of this many makes, against one player (the addon has the same rule)."""
    return 1 + PARTY_KILL_BONUS * (max(1, members or 1) - 1)


def skinning(geo, members, skill, skinners, prices, kill_rate, level):
    if not skill:
        return []
    kills_h = kill_rate * party_kills(len(members))
    rows = []
    for mid, counts in geo["npc_spawns"].items():
        mobs, total, value = [], 0, 0.0
        for nid, n in counts.items():
            npc = geo["npcs"].get(nid)
            if not npc:
                continue
            lv = npc["max"] or npc["min"]
            req = skinning_required(lv)
            if req is None or req > skill or (level and lv and lv > level + 3):
                continue
            per_skin = skin_value(geo["skins"].get(nid, ()), prices)
            mobs.append({"name": npc["name"], "level": lv, "spawns": n, "value_skin": round(per_skin),
                         "color": skill_color("Skinning", req, skill), "npc_id": nid, "required": req})
            total += n
            value += n * per_skin
        if not mobs or total < 5:
            continue
        avg = value / total
        mobs.sort(key=lambda x: -x["spawns"] * x["value_skin"])
        rows.append({"map_id": mid, "zone": geo["zones"][mid]["name"], "value_skin": round(avg),
                     "kills_h": round(kills_h), "gold_h": round(avg * kills_h), "mobs": mobs,
                     "skinners": skinners})
    rows.sort(key=lambda r: -r["gold_h"])
    return rows


def fishing(geo, skill, prices, limit=None):
    if skill is None:
        return []
    casts = data()["assumptions"]["fishing_casts_per_hour"]
    rows = []
    for tier in data()["fishing"]["tiers"]:
        per_catch = sum(share * prices.unit(iid)[0] for iid, share in tier["catch"])
        land = min(1.0, max(0.0, (skill - tier["skill"] + 100) / 100))  # getaways below the zone's skill
        if land <= 0.25:
            continue
        for zname in tier["zones"]:
            rows.append({"zone": zname, "map_id": geo["zone_by_name"].get(zname), "skill": tier["skill"],
                         "catch_rate": round(land, 2), "value_catch": round(per_catch),
                         "gold_h": round(per_catch * casts * land),
                         "catches": [{"item_id": i, "share": s} for i, s in tier["catch"]]})
    rows.sort(key=lambda r: -r["gold_h"])
    return rows[:limit] if limit else rows


def pool_name(name):
    """'Firefin Snapper School' -> 'Firefin Snapper'; 'Floating Wreckage' stays."""
    for cut in (" School", " Swarm"):
        name = (name or "").replace(cut, "")
    return name


def fishing_pools(geo, skill, prices, competition=0.5, level=None, current_map=None, current_pos=None, names=None,
                  calibration=None):
    """Loops through each zone's fishing pools (schools, floating wreckage): like a gathering
    route, but each pool you find gives a few catches (pool_catches) of its own fish, at your
    auction house's prices (demand-capped like gathering). Below the zone's fishing skill some
    fish get away: the same catches take longer. Estimates: how many pools are up at a time
    (pool_active_share) isn't published for Forever. calibration: how your pool loops went
    (gathering.calibration()["Fishing"]): gold follows it."""
    if skill is None or not geo.get("pools"):
        return []
    d = data()
    a, f = d["assumptions"], d["fishing"]
    cast_s = 3600 / a["fishing_casts_per_hour"]
    catches = f.get("pool_catches", 4)
    share = f.get("pool_active_share", 0.25) * (1 - competition)
    tier_of = {z: t["skill"] for t in f["tiers"] for z in t["zones"]}
    speed = _speed(level, a)
    names = {iid: n for p in geo["pools"].values() for iid, n in (p.get("names") or {}).items() if n} | {
        k: v for k, v in (names or {}).items() if v}
    rows = []
    for mid, pts in (geo.get("pool_spawns") or {}).items():
        zone = geo["zones"].get(mid)
        zskill = tier_of.get((zone or {}).get("name"))
        if not zone or zskill is None:
            continue
        land = min(1.0, max(0.0, (skill - zskill + 100) / 100))
        if land <= 0.25:
            continue
        # what one catch from each kind of pool is worth (shares of its loot table)
        per_catch, shares = {}, {}
        for oid in {o for o, _x, _y in pts}:
            loot = geo["pools"][oid]["loot"]
            total = sum(loot.values())
            norm = 1 / total if total > 1 else 1.0
            shares[oid] = {iid: ch * norm for iid, ch in loot.items()}
            per_catch[oid] = sum(s * prices.unit(iid)[0] for iid, s in shares[oid].items())
        if not any(per_catch.values()):
            continue

        def label(k, pts=pts):
            return pool_name(geo["pools"][pts[k][0]]["name"])
        start = current_pos if current_map == mid else None
        r = plan_route(zone, [(k, x, y) for k, (_o, x, y) in enumerate(pts)],
                       lambda k, pts=pts, per_catch=per_catch: per_catch[pts[k][0]] * catches,
                       cell=a["route_cell_permille"], max_cells=a["route_max_cells"], start=start, name_of=label)
        if not r:
            continue
        covered = defaultdict(float)
        for k, n in r["covered"].items():
            covered[pts[k][0]] += n
        travel_s = max(60.0, r["loop_yards"] / speed)
        found = {oid: n * share * min(1.0, travel_s / RESPAWN_SECONDS) for oid, n in covered.items()}
        per_loop = sum(found.values())
        loop_s = travel_s + per_loop * catches * cast_s / land
        loops_h = 3600 / loop_s
        units_h = defaultdict(float)
        for oid, n in found.items():
            for iid, s in shares[oid].items():
                units_h[iid] += n * loops_h * catches * s
        items, gold_h = [], 0.0
        for iid, u in units_h.items():
            val, proven, capped = prices.capped(iid, u)
            gold_h += u * val
            items.append({"item_id": iid, "name": names.get(iid) or f"Item #{iid}", "units_h": round(u, 1),
                          "value_h": round(u * val), "unit_value": round(val), "proven": proven, "demand_capped": capped})
        items.sort(key=lambda x: -x["value_h"])
        catches_h = sum(units_h.values())
        estimate_h = gold_h
        if (calibration or {}).get("factor"):
            gold_h *= calibration["factor"]
        rows.append({"map_id": mid, "zone": zone["name"], "skill": zskill, "catch_rate": round(land, 2),
                     "gold_h": round(gold_h), "pools_h": round(per_loop * loops_h, 1), "catches_h": round(catches_h),
                     "value_catch": round(gold_h / catches_h) if catches_h else 0,
                     "loop_minutes": round(loop_s / 60, 1), "loop_yards": r["loop_yards"],
                     # a loop: seconds on the way, seconds fishing (at full skill), gold (the addon redoes
                     # the sums for your live skill)
                     "loop_travel_s": round(travel_s), "loop_fish_s": round(per_loop * catches * cast_s),
                     "gold_loop": round(gold_h * loop_s / 3600),
                     "pools": sorted({pool_name(geo["pools"][o]["name"]) for o in covered}),
                     "waypoints": r["waypoints"], "spots": r["spots"], "items": items,
                     "here": mid == current_map,
                     **({"estimate_h": round(estimate_h), "calibration": _cal_note(calibration)}
                        if (calibration or {}).get("factor") else {})})
    rows.sort(key=lambda r: -r["gold_h"])
    return rows  # every zone with pools (14 on real data)

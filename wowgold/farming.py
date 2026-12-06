"""Where to farm: the creatures around your level that make the most gold an hour.

Per creature (from forever-db's WoW Forever kill recordings):
  value of a kill = money it drops (recorded average) + for every item: how often it dropped
                    x what one is worth to you (net auction price with demand caps; greys and
                    anything the auction house doesn't want: what a merchant pays)
  kills an hour   = time per kill (fight + loot + walk to the next one, plus resting) or how fast
                    its spawns come back, whichever is slower
Drop rates come from small samples (often 5-30 recorded kills), so every rate is shrunk toward
zero by PRIOR_KILLS pseudo-kills: one lucky drop in three kills doesn't top the list.

Time to kill isn't in any database (creature health isn't), so it starts from a level-based model
and the in-game addon measures yours (fight length and the time between kills) to replace it."""
import math
from collections import defaultdict

from . import gathering, learned, terrain

LEVEL_BELOW, LEVEL_ABOVE = 6, 2    # creatures this far below / above your level are listed
EXPORT_BELOW, EXPORT_ABOVE = 10, 5  # sent to the addon (it filters by your live level)
MIN_KILLS = 5                      # fewer recorded kills: too little to go on
PRIOR_KILLS = 5                    # drop-rate shrinkage (pseudo-kills with no drop)
RESPAWN_SECONDS = 300              # normal creatures in Classic: about 5 minutes
LOOT_SECONDS = 3
SKIN_SECONDS = 2
RUN_YARDS_S = 7.0                  # you walk between the creatures you fight
REST_SHARE = 0.25                  # eating and drinking, until the addon has measured yours
MEASURED_KILLS = 10                # fights the addon has timed before your kill speed counts as measured
# the addon measures the time between your kills (looting, eating and drinking, and the walk to
# the next creature where you fought): this much of it is taken as that walk, and each creature
# adds its own walk instead, so dense spawns stay quicker than sparse ones
MEASURED_WALK_S = 6.0
FIGHT_BASE, FIGHT_PER_LEVEL = 12.0, 0.25   # seconds for a same-level creature: 12 + level / 4
LEVEL_STEP = 1.12                  # each level above you: 12% longer fights (below: shorter)
CELL_PERMILLE = 50                 # spawn clusters for the farming loop
MAX_STOPS = 10
NORMAL_RANKS = (0, None)           # elites (1, 2), bosses (3) and rares (4) are left out
# world drops (forever-db's list: items in the loot tables many creatures share) are random: a
# creature's recorded rate for one specific piece says nothing, so they count at the vendor
# price (or half of what buyers really paid), pooled over every kill at that level. A creature's
# own drops (a named mob's or a boss's gear) keep their recorded rate.
WORLD_DROP_HAIRCUT = 0.5
# quest items (and quest-only drops) aren't loot you can sell: never listed as drops
QUEST_ITEMS = "SELECT id FROM fdb_items WHERE class_id=12 UNION SELECT id FROM items WHERE item_class='Quest'"


def fight_seconds(mob_level, level, ratio=1.0):
    """Model: how long a fight with a creature of mob_level takes at your level."""
    gap = max(-20, min(20, (mob_level or level) - level))  # forever-db has a few placeholder levels (9999)
    rel = min(2.5, max(0.4, LEVEL_STEP ** gap))
    return (FIGHT_BASE + FIGHT_PER_LEVEL * level) * rel * (ratio or 1.0)


def kill_seconds(fight, handling, walk, measured=None):
    """Seconds per kill: the fight, looting (and skinning), the walk to the next creature and rest.
    measured: what the addon measured ({"downtime": seconds between your kills, ...}); without it,
    REST_SHARE of your time goes on eating and drinking."""
    if measured:
        between = max(handling, (measured.get("downtime") or 0) - MEASURED_WALK_S)
        return fight + between + walk
    return (fight + handling + walk) / (1 - REST_SHARE)


def load_world(db):
    """{item: lowest creature level} for forever-db's world drops."""
    return dict(db.q("SELECT item_id, min_level FROM world_drops"))


def load(db):
    """Creatures with recorded loot: {id: mob}, drops {id: [(item, count, kills)]} (no quest
    items), spawns {id: {map: [(x, y)]}}, world drops {item: lowest level}."""
    mobs = {}
    for r in db.q("SELECT id, name, min_lv, max_lv, rank, fac, gold_avg, gold_min, gold_max, gold_n, kills FROM mobs"):
        mobs[r[0]] = {"id": r[0], "name": r[1], "min": r[2], "max": r[3], "rank": r[4], "fac": r[5],
                      "gold": r[6], "gold_min": r[7], "gold_max": r[8], "gold_n": r[9], "kills": r[10] or 0}
    drops = defaultdict(list)
    for nid, iid, count, kills in db.q("SELECT npc_id, item_id, count, kills FROM mob_drops "
                                       "WHERE item_id NOT IN (" + QUEST_ITEMS + ")"):
        drops[nid].append((iid, count, kills))
    blend_own(db, mobs, drops)
    spawns = defaultdict(lambda: defaultdict(list))
    for nid, mid, x, y in db.rows("SELECT npc_id, map_id, x, y FROM mob_spawns"):
        spawns[nid][mid].append((x, y))
    return {"mobs": mobs, "drops": drops, "spawns": spawns, "world": load_world(db)}


def blend_own(db, mobs, drops):
    """Your own loot records (learned.own_loot) in the creatures forever-db recorded: money you
    looted on every one ("mine_money": (copper a kill, kills)); for one with under
    learned.BLEND_BELOW recorded kills, your kills and drops pooled with forever-db's
    ((its drops + yours) / (its kills + yours); "yours": your kills). Creatures filled from your
    records alone (learned.apply_loot) already are yours."""
    own = learned.own_loot(db)
    if not own:
        return
    filled = {r[0] for r in db.q("SELECT DISTINCT npc_id FROM creature_drops WHERE src=?", (learned.OWN_SRC,))}
    quest = {r[0] for r in db.q(QUEST_ITEMS)}
    for nid, rec in own.items():
        mob = mobs.get(nid)
        if not mob:
            continue
        money = learned.money_looted(rec)
        if money:
            mob["mine_money"] = money
        k0, mine = mob["kills"], rec["kills"]
        if nid in filled or not mine or not 0 < k0 < learned.BLEND_BELOW:
            continue
        have = {iid for iid, _c, _k in drops.get(nid, ())}
        drops[nid] = [(iid, count + rec["items"].get(iid, 0), (k or k0) + mine) for iid, count, k in drops.get(nid, ())]
        drops[nid] += [(iid, n, k0 + mine) for iid, n in sorted(rec["items"].items()) if iid not in have and iid not in quest]
        mob["kills"], mob["yours"] = k0 + mine, mine


def _friendly(fac, faction):
    """forever-db: 'A' / 'H' = friendly to that faction, 'AH' = neutral to both (attackable)."""
    me = "A" if faction == "alliance" else "H"
    return fac == me


def _money_by_level(mobs):
    """Average money a kill drops, by creature level (for creatures nobody recorded money for)."""
    by = defaultdict(list)
    for m in mobs.values():
        if m["gold"] and (m["gold_n"] or 0) >= 5 and m["max"]:
            by[m["max"]].append(m["gold"])
    out = {}
    for lv in range(1, 64):
        near = [g for d in (0, -1, 1, -2, 2) for g in by.get(lv + d, ())]
        if near:
            near.sort()
            out[lv] = near[len(near) // 2]
    return out


def _unit(prices, items, iid, world=(), opened=None):
    """(value of one, proven, kind): kind "grey" (a merchant buys it), "world" (in forever-db's
    world drops: random, level-based) or "goods". opened: {container: copper inside} - a clam,
    trunk or lockbox is worth the better of selling it and opening it (containers.py)."""
    it = items.get(iid) or {}
    vendor = it.get("sell_price") or 0
    if it.get("quality") == "POOR":
        return vendor, True, "grey"
    inside = (opened or {}).get(iid) or 0
    if iid in world:
        sale, sold = prices.unit(iid)
        return max(inside, max(vendor, sale * WORLD_DROP_HAIRCUT) if sold else vendor), True, "world"
    unit, proven = prices.unit(iid)
    if inside > unit:
        return inside, False, "goods"  # an estimate of what's inside: not a price anyone paid
    return unit, proven, "goods"


def _world_by_level(data, prices, items, opened=None):
    """World drops per kill, pooled over every recorded kill of normal creatures within 2 levels
    (one creature's few kills can't tell which random piece it drops)."""
    value, kills = defaultdict(float), defaultdict(int)
    for nid, mob in data["mobs"].items():
        lv = mob["max"] or mob["min"]
        if not lv or mob["rank"] not in NORMAL_RANKS or not mob["kills"]:
            continue
        kills[lv] += mob["kills"]
        for iid, count, _k in data["drops"].get(nid, ()):
            unit, _p, kind = _unit(prices, items, iid, data.get("world") or (), opened)
            if kind == "world":
                value[lv] += count * unit
    out = {}
    for lv in range(1, 64):
        k = sum(kills.get(lv + d, 0) for d in range(-2, 3))
        if k >= 50:
            out[lv] = (sum(value.get(lv + d, 0.0) for d in range(-2, 3)) / k, k)
    return out


def _spacing(zone, cells, spawns_in_cells):
    """Average walk between neighbouring spawns (yards) in the chosen clusters."""
    if not spawns_in_cells:
        return 60.0
    cell_yd2 = (CELL_PERMILLE / 1000 * zone["w"]) * (CELL_PERMILLE / 1000 * zone["h"])
    density = spawns_in_cells / max(1.0, cells * cell_yd2)
    return 0.5 / math.sqrt(density)


def farming(m, items, data, geo, p, level, cut, combat=None, skinning_skill=0,
            below=LEVEL_BELOW, above=LEVEL_ABOVE, top=40, opened=None):
    """The best creatures to farm at this level. combat: what the addon measured
    {"ratio": fight length vs the model, "downtime": seconds between kills, "kills": n}.
    opened: {container: copper inside} (containers.opened_values)."""
    level = int(level or 1)
    prices = gathering.Prices(m, items, cut)
    competition = p.get("node_competition", 0.5)
    money_lv = _money_by_level(data["mobs"])
    world_lv = _world_by_level(data, prices, items, opened)
    measured = combat if combat and (combat.get("kills") or 0) >= MEASURED_KILLS else None
    ratio = (measured or {}).get("ratio") or 1.0
    skins = geo.get("skins") or {}
    rows = []
    for nid, mob in data["mobs"].items():
        lv = mob["max"] or mob["min"]
        if not lv or mob["rank"] not in NORMAL_RANKS or _friendly(mob["fac"], p["faction"]):
            continue
        if not (level - below <= lv <= level + above) or mob["kills"] < MIN_KILLS:
            continue
        kills = mob["kills"]
        # items: recorded drops, shrunk toward zero
        loot, world_seen = [], []
        for iid, count, k in data["drops"].get(nid, ()):
            unit, proven, kind = _unit(prices, items, iid, data.get("world") or (), opened)
            it = items.get(iid) or {}
            if kind == "world":
                world_seen.append(it.get("name") or f"Item #{iid}")
                continue
            rate = count / ((k or kills) + PRIOR_KILLS)
            if unit <= 0:
                continue
            loot.append({"item_id": iid, "name": it.get("name") or f"Item #{iid}", "rate": rate, "unit": unit,
                         "proven": proven, "grey": kind == "grey", "seen": count, "of": k or kills})
            if mob.get("yours"):
                loot[-1]["yours"] = mob["yours"]  # of the kills, yours (learned.BLEND_BELOW)
        world_value, world_kills = world_lv.get(lv, (0.0, 0))
        money = mob["gold"] if mob["gold"] and (mob["gold_n"] or 0) >= 3 else None
        money_est = money is None
        mine = mob.get("mine_money")
        if mine and mine[1] >= learned.MONEY_KILLS:
            money, money_est = mine[0], False  # what you looted, over enough of your kills
        if money_est:
            money = money_lv.get(lv, 0)
        skin = 0.0
        if skinning_skill and nid in skins and (gathering.skinning_required(lv) or 999) <= skinning_skill:
            skin = sum(ch * prices.unit(iid)[0] for iid, ch in skins[nid])
        # where: the zone with the most spawns, and a loop through its densest clusters
        best_map, pts = None, []
        for mid, xy in (data["spawns"].get(nid) or {}).items():
            if mid not in geo["zones"]:
                continue
            xy = [(x, y) for x, y in xy if terrain.reachable(mid, x, y)]  # spots you can walk to
            if len(xy) > len(pts):
                best_map, pts = mid, xy
        if not best_map or len(pts) < 4:
            continue
        zone = geo["zones"][best_map]
        route = gathering.plan_route(zone, [(nid, x, y) for x, y in pts], lambda _o: 1.0,
                                     cell=CELL_PERMILLE, max_cells=MAX_STOPS, name_of=lambda _o: mob["name"])
        if not route:
            continue
        on_route = sum(w[2] for w in route["waypoints"])
        walk = _spacing(zone, len(route["waypoints"]), on_route) / RUN_YARDS_S
        fight = fight_seconds(lv, level, ratio)
        handling = LOOT_SECONDS + (SKIN_SECONDS if skin else 0)
        per_kill = kill_seconds(fight, handling, walk, measured)
        by_speed = 3600 / per_kill
        by_spawns = on_route * 3600 / RESPAWN_SECONDS * (1 - competition)
        kills_h = min(by_speed, by_spawns)
        # value with demand caps at this many kills an hour
        item_value, proven_value = 0.0, 0.0
        for x in loot:
            if x["grey"]:
                val = x["unit"]
            else:
                val, _pr, _capped = prices.capped(x["item_id"], x["rate"] * kills_h)
            x["value"] = val * x["rate"]
            item_value += x["value"]
            proven_value += x["value"] if x["proven"] else 0
        item_value += world_value
        proven_value += world_value
        value = money + item_value + skin
        loot.sort(key=lambda x: -x["value"])
        if mine:
            extra = {"money_yours": [round(mine[0]), mine[1]]}
            if mob["gold_min"] is None:
                extra["money_range"] = None  # (forever-db has no coin range)
        else:
            extra = {}
        rows.append({
            "npc_id": nid, "name": mob["name"], "min_level": mob["min"], "max_level": mob["max"],
            "map_id": best_map, "zone": zone["name"], "spawns": len(pts), "spawns_route": on_route,
            "kills_recorded": kills, "money": round(money), "money_estimated": money_est,
            "money_range": [mob["gold_min"], mob["gold_max"]] if not money_est else None,
            "item_value": round(item_value), "skin_value": round(skin), "value_kill": round(value),
            "fight_s": round(fight, 1), "walk_s": round(walk, 1), "handling_s": handling,
            "rest_share": 0 if measured else REST_SHARE, "measured": bool(measured),
            "kills_h": round(kills_h, 1), "limited_by": "respawns" if by_spawns < by_speed else "kill speed",
            "kills_h_spawns": round(by_spawns, 1),
            "gold_h": round(value * kills_h),
            "proven_share": round((money + proven_value + skin) / value, 2) if value else 0,
            "drops": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in x.items()} for x in loot],
            "world_value": round(world_value, 1), "world_kills": world_kills, "world_seen": world_seen,
            "waypoints": route["waypoints"], "spots": [[x, y] for x, y in pts][::len(pts) // gathering.MAX_ROUTE_SPOTS + 1],
            "loop_yards": route["loop_yards"], **extra,
        })
    rows.sort(key=lambda r: -r["gold_h"])
    return rows[:top]


def combat_view(combat):
    """Your measured kill speed as the pages show it: the addon's record with "measured" (true from
    MEASURED_KILLS fights, the same rule as every estimate and the addon's) or None."""
    if not combat:
        return None
    return dict(combat, measured=(combat.get("kills") or 0) >= MEASURED_KILLS)

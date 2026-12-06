"""Travel times: how long it takes to get from one place to another, on foot (mounted from level
40), by flight path, boat or zeppelin. From forever-db: Shortest Path Forever's flight masters and
flight paths (266 of 288 with measured seconds), the boat and zeppelin timetables, and the game
client's map bounds, which put every zone on its continent.

Only flight masters of your faction and neutral ones are used, never the other faction's; once
the addon has seen your flight map on a continent, only the flight paths you know there. Walking
is the straight line plus a detour allowance, so these are estimates: good for "fly or walk?",
for "fly to X" steps and for comparing a far zone with a near one. The addon does the same sums
in Lua (Core.lua: ns.TravelPlan) from the same numbers.

World coordinates as in forever-db: x runs north, y runs west (yards). Map positions are 0-1000."""
import math

from .timefmt import minutes_text

DETOUR = 1.3             # walking: the straight line plus this much for roads, hills and rivers
WALK, MOUNT = 7.0, 11.2  # yards a second on foot, and on a level-40 mount (as gathering.json)
MOUNT_LEVEL = 40
FLIGHT_OVERHEAD = 15     # seconds per flight path: the flight master, take-off, landing
BOARD_OVERHEAD = 10      # seconds per boat or zeppelin: getting on and off
ROUTE_KINDS = ("boat", "zeppelin")
DOCK_ID = 100000         # dock ids are kept apart from flight master ids
NAME_RADIUS = 600        # a dock takes the name of a flight master this close (else its zone's)
CLASSES = {11: "DRUID"}  # class-only flight masters (Nighthaven): class id -> forever-db's name
FACTIONS = {"horde": "Horde", "alliance": "Alliance"}


# ---- from forever-db ------------------------------------------------------------------

def _num(*vs):
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vs)


def map_bounds(t):
    """{map: (map, continent, min x, min y, max x, max y)}: where each map sits in the world (yards),
    from the game client's map assignments (forever-db's umaa)."""
    bounds = {}
    for v in (t.get("umaa") or {}).values():
        if isinstance(v, list) and len(v) >= 12 and _num(v[0], v[1], v[7], v[8], v[10], v[11]):
            bounds.setdefault(int(v[0]), (int(v[0]), int(v[1]), float(v[7]), float(v[8]), float(v[10]), float(v[11])))
    return bounds


def extract(t):
    """Rows for map_bounds, travel_nodes and travel_links from decoded forever-db tables."""
    spf = t.get("spf") or {}
    bounds = map_bounds(t)
    nodes, links = [], []
    for k, v in (spf.get("TaxiNodes") or {}).items():
        if str(k).isdigit() and isinstance(v, dict) and _num(v.get("x"), v.get("y")) and isinstance(v.get("map"), int):
            fac = v.get("faction") if v.get("faction") in ("Horde", "Alliance") else None
            cls = v.get("class") if isinstance(v.get("class"), str) else None
            nodes.append((int(k), "fly", str(v.get("name") or f"Flight master {k}"), v["map"], float(v["x"]),
                          float(v["y"]), fac, cls))
    fly = {n[0]: n for n in nodes}
    for v in (spf.get("TaxiPaths") or {}).values():
        if (isinstance(v, dict) and v.get("from") in fly and v.get("to") in fly and v["from"] != v["to"]
                and _num(v.get("seconds")) and v["seconds"] > 0):
            links.append((v["from"], v["to"], "fly", float(v["seconds"]), 0.0, 0 if v.get("estimated") else 1, None))
    docks, used = spf.get("Docks") or {}, set()
    for v in (spf.get("Routes") or {}).values():
        if not isinstance(v, dict) or v.get("kind") not in ROUTE_KINDS or not _num(v.get("period")) or v["period"] <= 0:
            continue
        stops = [s for _k, s in sorted((v.get("stops") or {}).items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0)
                 if isinstance(s, dict) and isinstance(docks.get(str(s.get("dock"))), dict) and _num(s.get("arrive"), s.get("depart"))]
        if len(stops) < 2:
            continue
        period = float(v["period"])
        fac = v.get("faction") if v.get("faction") in ("Horde", "Alliance") else None
        for i, a in enumerate(stops):
            for j, b in enumerate(stops):
                if i != j and a["dock"] != b["dock"]:
                    ride = (b["arrive"] - a["depart"]) % period  # timetables are in milliseconds
                    links.append((DOCK_ID + a["dock"], DOCK_ID + b["dock"], v["kind"], round(ride / 1000, 1),
                                  round(period / 2000, 1), 1, fac))  # you wait half a crossing on average
            used.add(a["dock"])
    names = {int(k): v[0] for k, v in (t.get("umap") or {}).items() if str(k).isdigit() and v and isinstance(v[0], str)}
    zone_types = {int(k): v[2] for k, v in (t.get("umap") or {}).items() if str(k).isdigit() and isinstance(v, list) and len(v) > 2}
    for dock in sorted(used):
        d = docks[str(dock)]
        at = d.get("walk") if isinstance(d.get("walk"), dict) else d  # where you stand to board
        if not isinstance(at.get("map"), int) or not _num(at.get("x"), at.get("y")):
            continue
        cont, x, y = at["map"], float(at["x"]), float(at["y"])
        near = min((n for n in nodes if n[3] == cont), key=lambda n: math.hypot(n[4] - x, n[5] - y), default=None)
        if near and math.hypot(near[4] - x, near[5] - y) <= NAME_RADIUS:
            name = near[2]
        else:  # the smallest zone it's in
            inside = [b for b in bounds.values() if b[1] == cont and zone_types.get(b[0]) == 3
                      and b[2] <= x <= b[4] and b[3] <= y <= b[5]]
            best = min(inside, key=lambda b: (b[4] - b[2]) * (b[5] - b[3]), default=None)
            name = names.get(best[0]) if best else None
        nodes.append((DOCK_ID + dock, "dock", name or f"Dock {dock}", cont, x, y, None, None))
    have = {n[0] for n in nodes}
    links = [lk for lk in links if lk[0] in have and lk[1] in have]
    return {"map_bounds": sorted(bounds.values()), "travel_nodes": nodes, "travel_links": links}


def load(db):
    """The travel tables as plain data (cached by the app per forever-db download)."""
    return {"bounds": {r[0]: tuple(r[1:]) for r in db.q("SELECT map_id, cont, min_x, min_y, max_x, max_y FROM map_bounds")},
            "nodes": [tuple(r) for r in db.q("SELECT id, kind, name, cont, x, y, faction, class FROM travel_nodes ORDER BY id")],
            "links": [tuple(r) for r in db.q("SELECT a, b, kind, seconds, wait, measured, faction FROM travel_links "
                                             "ORDER BY a, b, kind")]}


def short(name):
    """'Orgrimmar, Durotar' -> 'Orgrimmar'."""
    return (name or "").split(",")[0].strip()


# ---- getting from A to B -----------------------------------------------------------------

class Travel:
    """Fastest way between two places for one character: faction, level (walking or mounted),
    class (Nighthaven is druids only) and, when the addon has seen them, known flight paths
    ({flight master name: known?})."""

    def __init__(self, data, faction, level=None, cls=None, known=None):
        self.bounds = data.get("bounds") or {}
        self.speed = MOUNT if (level or 0) >= MOUNT_LEVEL else WALK
        self.faction = FACTIONS.get(faction)
        known = known or {}
        cls_name = CLASSES.get(cls)
        # a continent where the addon has seen your flight map: only the flight masters you know
        seen_on = {n[3] for n in data.get("nodes") or () if n[1] == "fly" and n[2] in known}
        self.nodes = []
        for nid, kind, name, cont, x, y, fac, ncls in data.get("nodes") or ():
            if kind == "fly":
                if fac not in (None, self.faction) or (ncls and ncls != cls_name):
                    continue  # the other faction's flight masters (or another class's)
                if cont in seen_on and not known.get(name):
                    continue
            self.nodes.append({"id": nid, "kind": kind, "name": name, "cont": cont, "x": x, "y": y})
        idx = {n["id"]: i for i, n in enumerate(self.nodes)}
        self.links = [[] for _ in self.nodes]
        for a, b, kind, seconds, wait, measured, fac in data.get("links") or ():
            if a not in idx or b not in idx or fac not in (None, self.faction):
                continue
            cost = seconds + (FLIGHT_OVERHEAD if kind == "fly" else wait + BOARD_OVERHEAD)
            self.links[idx[a]].append((idx[b], cost, kind, seconds, wait, measured))
        n = len(self.nodes)
        self.walks = [[self._walk_xy(self.nodes[i], self.nodes[j]) for j in range(n)] for i in range(n)]

    def _walk_xy(self, a, b):
        if a["cont"] != b["cont"]:
            return None
        return math.hypot(a["x"] - b["x"], a["y"] - b["y"]) * DETOUR / self.speed

    def point(self, map_id, x, y):
        """A map position (0-1000) -> {cont, x, y} in world yards, or None for an unknown map."""
        b = self.bounds.get(map_id)
        if not b or x is None or y is None:
            return None
        cont, min_x, min_y, max_x, max_y = b
        return {"cont": cont, "x": max_x - y / 1000 * (max_x - min_x), "y": max_y - x / 1000 * (max_y - min_y)}

    def walk_seconds(self, a, b):
        return self._walk_xy(a, b) if a and b else None

    def reach(self, start):
        """Seconds from start to every flight master and dock (Dijkstra), and how you got there."""
        n = len(self.nodes)
        inf = float("inf")
        dist, prev, done = [inf] * n, [None] * n, [False] * n
        for i, node in enumerate(self.nodes):
            w = self._walk_xy(start, node)
            if w is not None:
                dist[i], prev[i] = w, ("walk", None)
        for _ in range(n):
            k, best = -1, inf
            for i in range(n):
                if not done[i] and dist[i] < best:
                    k, best = i, dist[i]
            if k < 0:
                break
            done[k] = True
            for j, cost, kind, seconds, wait, _m in self.links[k]:
                if best + cost < dist[j]:
                    dist[j], prev[j] = best + cost, (kind, k, seconds, wait)
            row = self.walks[k]
            for j in range(n):
                w = row[j]
                if w is not None and not done[j] and best + w < dist[j]:
                    dist[j], prev[j] = best + w, ("walk", k)
        return dist, prev

    def trip(self, start, goal, reach=None):
        """The fastest way: {"s": seconds, "legs": [{do: walk/fly/boat/zeppelin, from, to, s, wait}]}
        or None when there's no way (another continent with no boat you can take)."""
        if not start or not goal:
            return None
        dist, prev = reach or self.reach(start)
        best, via = self._walk_xy(start, goal), None
        for i, node in enumerate(self.nodes):
            if dist[i] < float("inf") and node["cont"] == goal["cont"]:
                s = dist[i] + self._walk_xy(node, goal)
                if best is None or s < best - 1e-9:
                    best, via = s, i
        if best is None:
            return None
        legs, k = [], via
        tail = self._walk_xy(self.nodes[via], goal) if via is not None else best
        while k is not None:
            p = prev[k]
            if p[0] == "walk":
                legs.append({"do": "walk", "to": self.nodes[k]["name"],
                             "s": dist[k] - (dist[p[1]] if p[1] is not None else 0)})
                k = p[1]
            else:
                kind, j, seconds, wait = p
                legs.append({"do": kind, "from": self.nodes[j]["name"], "to": self.nodes[k]["name"],
                             "s": dist[k] - dist[j], "ride": seconds, "wait": wait})
                k = j
        legs.reverse()
        legs.append({"do": "walk", "to": None, "s": tail})
        return {"s": best, "legs": _merge(legs)}

    def summary(self, trip):
        """'fly Orgrimmar -> Gadgetzan' (the first ride of a trip), or '' when you just walk."""
        return summary(trip)

    def trips_from(self, start):
        """f(goal) -> {"min", "via", "steps"} or None, for many goals from one start (one search)."""
        if not start:
            return lambda goal: None
        reach = self.reach(start)

        def f(goal):
            t = self.trip(start, goal, reach)
            return t and {"min": round(t["s"] / 60, 1), "via": summary(t), "steps": steps_text(t)}
        return f

    def to_map(self, start, map_id, x, y):
        """The trip from start to a map position as {"min", "via", "steps"}, or None."""
        return self.trips_from(start)(self.point(map_id, x, y))


def _merge(legs):
    """Chained flights are one flight; walks next to each other are one walk; tiny walks go."""
    out = []
    for leg in legs:
        if out and leg["do"] == out[-1]["do"] and leg["do"] in ("walk", "fly"):
            out[-1] = dict(out[-1], to=leg["to"], s=out[-1]["s"] + leg["s"])
            if leg["do"] == "fly":
                out[-1]["ride"] += leg["ride"]
        else:
            out.append(dict(leg))
    for leg in out:
        for k in ("s", "ride", "wait"):
            if k in leg:
                leg[k] = round(leg[k], 1)
    return [leg for k, leg in enumerate(out) if leg["do"] != "walk" or leg["s"] >= 1 or k == len(out) - 1]


RIDES = {"fly": "fly", "boat": "boat", "zeppelin": "zeppelin"}


def summary(trip):
    if not trip:
        return ""
    parts = [f"{RIDES[leg['do']]} {short(leg['from'])} → {short(leg['to'])}" for leg in trip["legs"] if leg["do"] in RIDES]
    return ", ".join(parts)


def steps_text(trip):
    """Plain steps for a trip: 'Fly from Orgrimmar to Gadgetzan (about 4 min)'."""
    out = []
    legs = (trip or {}).get("legs") or ()
    for k, leg in enumerate(legs):
        m = minutes_text(max(1, leg["s"] / 60))  # (timefmt: the addon's ns.TravelStepText says the same)
        if leg["do"] == "walk":
            nxt = legs[k + 1]["do"] if k + 1 < len(legs) else None
            to = (f"the flight master in {short(leg['to'])}" if nxt == "fly" else
                  f"the {nxt} in {short(leg['to'])}" if nxt in RIDES else leg.get("to"))
            out.append(f"Walk to {to} (about {m})" if leg.get("to") else f"Walk there (about {m})")
        elif leg["do"] == "fly":
            out.append(f"Fly from {short(leg['from'])} to {short(leg['to'])} (about {minutes_text(max(1, leg['ride'] / 60))})")
        else:
            out.append(f"Take the {leg['do']} from {short(leg['from'])} to {short(leg['to'])} "
                       f"(about {minutes_text(max(1, leg['ride'] / 60))}, plus up to "
                       f"{minutes_text(max(1, 2 * (leg.get('wait') or 0) / 60))} waiting)")
    return out


def auction_houses(creatures, spawns, faction, places=None):
    """Where the auctioneers stand: Blackwater's (neutral) and your faction's, every place an
    auctioneer really stands (places.Places.npc_spots: your sighting, else the spots the server
    agrees with, else its best spot on each map) -> ([(map, x, y)], [(map, x, y)])."""
    from .places import Places
    places = places or Places(spawns, creatures)
    mine = {"horde": "H", "alliance": "A"}.get(faction)
    neutral, own = [], []
    for c in creatures.values():
        if not ((c.get("name") or "").startswith("Auctioneer ") or c.get("sub") == "Auctioneer"):
            continue
        into = neutral if c.get("fac") == "AH" else own if c.get("fac") == mine else None
        if into is None:
            continue
        into += places.npc_spots(c["id"])
    return sorted(set(neutral)), sorted(set(own))


def info(travel, here, goals):
    """The fastest trip from here to the nearest of several goals: {"min", "via", "legs"} or None.
    goals: [{cont, x, y}]."""
    if not travel or not here:
        return None
    reach = travel.reach(here)
    best = None
    for g in goals:
        t = travel.trip(here, g, reach)
        if t and (best is None or t["s"] < best["s"]):
            best = t
    if not best:
        return None
    return {"min": round(best["s"] / 60, 1), "via": summary(best), "legs": best["legs"]}


def data_lua(data, faction, cls=None, known=None):
    """The travel network for the addon (Core.lua: ns.TravelPlan): the flight masters and docks
    you can use and the links between them, with the same numbers as here."""
    t = Travel(data, faction, None, cls, known)
    links = []
    for i, row in enumerate(t.links):
        for j, cost, kind, seconds, wait, _m in row:
            links.append([i + 1, j + 1, round(cost, 1), kind, round(seconds, 1), round(wait, 1)])
    return {"faction": faction, "nodes": [[n["name"], n["cont"], round(n["x"], 1), round(n["y"], 1), n["kind"]]
                                           for n in t.nodes],
            "links": links, "walk": WALK, "mount": MOUNT, "mount_level": MOUNT_LEVEL, "detour": DETOUR,
            # every map's place in the world: [continent, min x, min y, max x, max y]
            "bounds": {mid: [b[0]] + [round(v, 2) for v in b[1:]] for mid, b in (data.get("bounds") or {}).items()}}

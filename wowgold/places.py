"""Where an NPC or an object stands: the one spot every pin, trip and "where" line uses (vendors,
trainers, quest givers and turn-ins, auctioneers).

forever-db lists every spot a creature was ever placed at: its spawn table plus what players
recorded. Some of those spots are wrong: a merchant's second point across the bay where nobody
stands (Nixxrax Fillamug in Booty Bay), quest givers listed at each other's farms (Farmer Saldean
at Goldshire, Guard Thomas's bridge and Farmer Furlbrow's farm). Spots are never blended into one
(that made up a place no NPC stands at); one of them is picked:

  1. where you saw it yourself: the addon notes where you stand when you talk to an NPC (you're
     within reach of it then);
  2. a spot the game server's own spawn table agrees with (forever-db's world spawn points,
     kept as npc_homes);
  3. the place listed most often: a city spot is drawn on the city's map and on its zone's
     (High Overlord Saurfang in Orgrimmar, not his one-off spot at a Silithus event);
  4. the spot with the most other friendly NPCs around it: a town, not a stray point;
  5. the map with the most of its spots, then its first spot there.
Hostile creatures skip 3 and 4: they stand anywhere.
"""
from collections import Counter, defaultdict

COMPANY_YARDS = 50    # friendly NPCs this close to a spot make it a town
SAME_YARDS = 30       # two spots this close are one place (a city spot drawn on its zone's map too)
YARDS_PER_UNIT = 4.0  # a map unit (1/1000 of the map) when the map's size isn't known
CELL = 25             # map units per grid cell of the friendly-NPC index
FRIENDLY = ("A", "H", "AH")


class Places:
    """spawns: {id: {map: [(x, y)]}} (map units 0-1000); creatures: {id: {"fac", ...}}; homes:
    {id: {(map, x, y)}} (spots the server's spawn table agrees with); seen: {id: (map, x, y)}
    (your own sightings); bounds: {map: (continent, min x, min y, max x, max y)} (world yards)."""

    def __init__(self, spawns, creatures=None, homes=None, seen=None, bounds=None):
        self.spawns = spawns or {}
        self.creatures = creatures or {}
        self.homes = homes or {}
        self.seen = seen or {}
        self.bounds = bounds or {}
        self._index = None
        self._company = {}

    @classmethod
    def of(cls, data):
        """From bestiary data alone (no homes, no sightings): for callers that weren't given one."""
        return cls(data.get("spawns"), data.get("creatures"))

    # ---- one creature ------------------------------------------------------------------
    def friendly(self, nid):
        return (self.creatures.get(nid) or {}).get("fac") in FRIENDLY

    def npc(self, nid, maps=None):
        """(map, x, y) where a creature stands, on one of `maps` (None: any), or None."""
        s = self.seen.get(nid)
        if s and (maps is None or s[0] in maps):
            return s
        best = self.rank(self.spawns.get(nid) or {}, maps, self.homes.get(nid), nid if self.friendly(nid) else None)
        return best[0] if best else None

    def npc_spots(self, nid, maps=None):
        """Every place a creature really stands, one per map: your sighting; else the spots the
        server's spawn table agrees with; else its best spot on each map it's on."""
        s = self.seen.get(nid)
        if s and (maps is None or s[0] in maps):
            return [s]
        homes = self.homes.get(nid)
        by_map = self.spawns.get(nid) or {}
        if homes:
            confirmed = defaultdict(list)
            for mid, xy in by_map.items():
                confirmed[mid] += [p for p in xy if (mid, p[0], p[1]) in homes]
            if any(confirmed.values()):
                by_map = {m: xy for m, xy in confirmed.items() if xy}
        out = []
        for mid in by_map:
            best = self.rank({mid: by_map[mid]}, maps, homes, nid if self.friendly(nid) else None)
            if best:
                out.append(best[0])
        return out

    # ---- an object (a quest giver's book, a chest) ------------------------------------
    def obj(self, by_map, maps=None):
        """(map, x, y) of an object's spots {map: [(x, y)]} on one of `maps` (None: any), or None."""
        best = self.rank(by_map or {}, maps, None, 0)
        return best[0] if best else None

    # ---- ranking -------------------------------------------------------------------------
    def rank(self, by_map, maps=None, homes=None, me=None):
        """by_map's spots on `maps`, best first: (map, x, y). me: whose spots they are when other
        friendly NPCs around them count (a friendly creature's id, 0 for an object), None when
        they don't (a hostile creature)."""
        pts = [(mid, x, y) for mid, xy in by_map.items() if maps is None or mid in maps for x, y in xy]
        if len(pts) < 2:
            return pts
        per_map = Counter(p[0] for p in pts)
        homes = homes or ()
        every = [(mid, x, y) for mid, xy in by_map.items() for x, y in xy]  # other maps' copies count too

        def key(i):
            p = pts[i]
            if me is None:
                return (p not in homes, -per_map[p[0]], i)
            return (p not in homes, -self.listed(p, every), -self.company(me, *p), -per_map[p[0]], i)
        return [pts[i] for i in sorted(range(len(pts)), key=key)]

    def listed(self, p, every):
        """How many of `every` spot are the same place as p (within SAME_YARDS, on any map)."""
        wp, n = self.world(*p), 0
        for q in every:
            wq = self.world(*q) if wp else None
            if wp and wq:
                n += wq[0] == wp[0] and (wq[1] - wp[1]) ** 2 + (wq[2] - wp[2]) ** 2 <= SAME_YARDS ** 2
            elif q[0] == p[0]:
                yx, yy = self._yards(p[0])
                n += ((q[1] - p[1]) * yx) ** 2 + ((q[2] - p[2]) * yy) ** 2 <= SAME_YARDS ** 2
        return n

    def world(self, mid, x, y):
        """(continent, world x, world y) of a map spot, or None when the map's place isn't known."""
        b = self.bounds.get(mid)
        if not b or not (b[3] > b[1] and b[4] > b[2]):
            return None
        return b[0], b[3] - y / 1000 * (b[3] - b[1]), b[4] - x / 1000 * (b[4] - b[2])

    def company(self, me, mid, x, y):
        """How many other friendly NPCs stand within COMPANY_YARDS of a spot (forever-db's spots)."""
        k = (me, mid, x, y)
        if k in self._company:
            return self._company[k]
        yx, yy = self._yards(mid)
        cells = self._cells().get(mid)
        n = 0
        if cells:
            rx, ry = COMPANY_YARDS / yx, COMPANY_YARDS / yy
            near = set()
            for cx in range(int((x - rx) // CELL), int((x + rx) // CELL) + 1):
                for cy in range(int((y - ry) // CELL), int((y + ry) // CELL) + 1):
                    for o, a, b in cells.get((cx, cy), ()):
                        if o != me and ((a - x) * yx) ** 2 + ((b - y) * yy) ** 2 <= COMPANY_YARDS ** 2:
                            near.add(o)
            n = len(near)
        self._company[k] = n
        return n

    def _yards(self, mid):
        """Yards per map unit along x and along y (map x runs along the world's -y)."""
        b = self.bounds.get(mid)
        if b and b[3] > b[1] and b[4] > b[2]:
            return (b[4] - b[2]) / 1000, (b[3] - b[1]) / 1000
        return YARDS_PER_UNIT, YARDS_PER_UNIT

    def _cells(self):
        """{map: {(cell x, cell y): [(npc, x, y)]}}: every friendly creature's spots."""
        if self._index is None:
            index = defaultdict(lambda: defaultdict(list))
            for nid, by_map in self.spawns.items():
                if not self.friendly(nid):
                    continue
                for mid, xy in by_map.items():
                    for x, y in xy:
                        index[mid][(int(x // CELL), int(y // CELL))].append((nid, x, y))
            self._index = index
        return self._index


# ---- from the database -----------------------------------------------------------------

def load_homes(db):
    """{npc: {(map, x, y)}}: the spots the game server's spawn table agrees with (forever-db)."""
    out = defaultdict(set)
    for nid, mid, x, y in db.rows("SELECT npc_id, map_id, x, y FROM npc_homes"):
        out[nid].add((mid, x, y))
    return dict(out)


def load_seen(db, maps=None):
    """{npc: (map, x, y)}: where you saw each NPC (the addon), on maps the app knows. {} with the
    record switch (recordVendors) off in game."""
    from . import learned
    if not learned.record_on(db, "recordVendors"):
        return {}
    return {nid: (mid, x, y) for nid, mid, x, y in db.rows("SELECT npc_id, map_id, x, y FROM npc_seen")
            if maps is None or mid in maps}


def seen_stamp(db):
    """Changes when your sightings (or their switch) change: part of the place caches' keys."""
    from . import learned
    return [db.scalar("SELECT COUNT(*) || ':' || COALESCE(MAX(ts), 0) FROM npc_seen", default="0"),
            learned.record_on(db, "recordVendors")]

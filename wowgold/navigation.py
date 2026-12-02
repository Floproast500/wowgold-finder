"""Walking routes for the in-game addon's map lines, from forever-db (Shortest Path Forever data):
  - zone borders: which zone each 33-yard square of a continent belongs to (from the borders)
  - zone crossings: the passes, roads and tunnels between neighbouring zones
  - walls: hand-mapped cliffs and ridges you can't walk through
A route stays inside zones, changes zone only at a crossing, and goes around walls. The app
builds a network once (wall corners + crossings, linked where nothing blocks the way) and the
addon joins your live position and the destination to it and finds the shortest way.

World coordinates as in forever-db: x runs north, y runs west (yards)."""
import math
from collections import defaultdict

CELL = 100 / 3          # yards per zone cell
WALL_OFFSET = 25        # route corners sit this far beside a wall's corner
LINK_WALL = 1500        # longest link that touches a wall corner (yards)
LINK_CROSS = 6000       # longest link between two crossings
SAMPLE = 40             # zone checks along a link (yards)
NEAR_END = 70           # within this of an end, that end's zones are fine too
BUCKET = 200            # wall lookup grid (yards)
KEEP_LINKS = 10         # nearest links kept per wall corner (crossings keep all of theirs)


def _area(poly):
    pts = list(zip(poly[0::2], poly[1::2]))
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2


def zone_grid(borders):
    """borders: [(zone id, [polygon x,y,...])] for one continent -> {i0, j0, columns: {i: "zone n ..."}}.
    Bigger zones first, so cities inside them win."""
    if not borders:
        return None
    xs = [v for _z, poly in borders for v in poly[0::2]]
    ys = [v for _z, poly in borders for v in poly[1::2]]
    i0, i1 = math.floor(min(xs) / CELL), math.floor(max(xs) / CELL)
    j0, j1 = math.floor(min(ys) / CELL), math.floor(max(ys) / CELL)
    rows = j1 - j0 + 1
    order = sorted(borders, key=lambda b: -_area(b[1]))
    columns = {}
    for i in range(i0, i1 + 1):
        x = (i + 0.5) * CELL
        col = [0] * rows
        for z, poly in order:
            pts = list(zip(poly[0::2], poly[1::2]))
            ys_at = []
            for a, b in zip(pts, pts[1:] + pts[:1]):
                if (a[0] > x) != (b[0] > x):
                    ys_at.append(a[1] + (x - a[0]) * (b[1] - a[1]) / (b[0] - a[0]))
            ys_at.sort()
            for lo, hi in zip(ys_at[0::2], ys_at[1::2]):
                for j in range(max(0, math.ceil(lo / CELL - 0.5) - j0), min(rows, math.floor(hi / CELL - 0.5) - j0 + 1)):
                    col[j] = z
        if any(col):
            runs, k = [], 0
            while k < rows:
                m = k
                while m < rows and col[m] == col[k]:
                    m += 1
                runs += [col[k], m - k]
                k = m
            columns[str(i - i0)] = " ".join(map(str, runs))
    return {"i0": i0, "j0": j0, "columns": columns}


class Continent:
    """Zone lookup and wall checks for one continent (shared by the builder and the tests)."""

    def __init__(self, cells, walls):
        self.i0, self.j0 = cells["i0"], cells["j0"]
        self.columns = {}
        for col, rle in (cells.get("columns") or {}).items():
            parts = [int(v) for v in str(rle).split()]
            rows = []
            for z, n in zip(parts[0::2], parts[1::2]):
                rows += [z] * n
            self.columns[int(col)] = rows
        self.segments = []
        for line in walls:
            pts = list(zip(line[0::2], line[1::2]))
            self.segments += [(pts[k], pts[k + 1]) for k in range(len(pts) - 1)]
        self.grid = defaultdict(list)
        for s in self.segments:
            for key in self._buckets(s[0], s[1]):
                self.grid[key].append(s)

    def zone(self, x, y):
        rows = self.columns.get(math.floor(x / CELL) - self.i0)
        if not rows:
            return None
        j = math.floor(y / CELL) - self.j0
        z = rows[j] if 0 <= j < len(rows) else 0
        return z or None

    @staticmethod
    def _buckets(a, b):
        x0, x1 = sorted((a[0], b[0]))
        y0, y1 = sorted((a[1], b[1]))
        for i in range(math.floor(x0 / BUCKET), math.floor(x1 / BUCKET) + 1):
            for j in range(math.floor(y0 / BUCKET), math.floor(y1 / BUCKET) + 1):
                yield i, j

    def blocked(self, a, b):
        seen = set()
        for key in self._buckets(a, b):
            for s in self.grid.get(key, ()):
                if id(s) in seen:
                    continue
                seen.add(id(s))
                if _cross(a, b, s[0], s[1]):
                    return True
        return False

    def zones_ok(self, a, za, b, zb):
        """Walking from a (zones za) to b (zones zb) stays in zones they share, except near
        either end (a crossing sits on the border)."""
        shared = za & zb
        if not shared:
            return False
        length = math.dist(a, b)
        n = max(1, int(length // SAMPLE))
        for k in range(1, n):
            t = k / n
            x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
            z = self.zone(x, y)
            if z in shared:
                continue
            if t * length < NEAR_END and z in za:
                continue
            if (1 - t) * length < NEAR_END and z in zb:
                continue
            return False
        return True

    def link_ok(self, a, za, b, zb):
        return self.zones_ok(a, za, b, zb) and not self.blocked(a, b)


def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _cross(p1, p2, q1, q2):
    """Proper intersection of segments p1-p2 and q1-q2 (touching ends don't count)."""
    d1, d2 = _orient(q1, q2, p1), _orient(q1, q2, p2)
    d3, d4 = _orient(p1, p2, q1), _orient(p1, p2, q2)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 and d2 and d3 and d4


def _wall_corners(walls):
    """Points beside each wall corner (both sides) and past each wall end."""
    out = []
    for line in walls:
        pts = list(zip(line[0::2], line[1::2]))
        if len(pts) < 2:
            continue
        for k, p in enumerate(pts):
            prev = pts[k - 1] if k > 0 else None
            nxt = pts[k + 1] if k + 1 < len(pts) else None
            dirs = []
            for q in (prev, nxt):
                if q:
                    d = math.dist(p, q) or 1
                    dirs.append(((q[0] - p[0]) / d, (q[1] - p[1]) / d))
            if len(dirs) == 1:  # a wall end: step past it, and to both sides
                dx, dy = dirs[0]
                out.append((p[0] - dx * WALL_OFFSET, p[1] - dy * WALL_OFFSET))
                nx, ny = -dy, dx
            else:
                bx, by = dirs[0][0] + dirs[1][0], dirs[0][1] + dirs[1][1]
                norm = math.hypot(bx, by)
                if norm < 1e-6:  # straight: the normal of the wall
                    bx, by = -dirs[0][1], dirs[0][0]
                    norm = 1
                nx, ny = bx / norm, by / norm
            out.append((p[0] + nx * WALL_OFFSET, p[1] + ny * WALL_OFFSET))
            out.append((p[0] - nx * WALL_OFFSET, p[1] - ny * WALL_OFFSET))
    return out


def build(t):
    """The route network from decoded forever-db tables, or None if they're missing."""
    walls, zcross, umaa = t.get("walls") or {}, t.get("zcross") or {}, t.get("umaa") or {}
    by_cont = defaultdict(list)
    for v in (t.get("zbord") or {}).values():
        if isinstance(v, dict) and v.get("ui") and isinstance(v.get("w"), list):
            for poly in v["w"]:
                if len(poly) >= 6:
                    by_cont[str(v.get("c"))].append((v["ui"], poly))
    cells = {c: zone_grid(b) for c, b in by_cont.items() if c in ("0", "1")}
    if not cells or not umaa:
        return None
    area_ui = {}
    maps = {}
    for v in umaa.values():
        if isinstance(v, list) and len(v) >= 12:
            ui, cont, area = v[0], v[1], v[2]
            if area:
                area_ui[area] = ui
            maps[ui] = [cont, round(v[7], 2), round(v[8], 2), round(v[10], 2), round(v[11], 2)]
    removed = t.get("zcrossDel") or {}
    conts = {}
    for c, zc in cells.items():
        lines = [w["n"] for w in (walls.get(c) or {}).values() if isinstance(w, dict) and len(w.get("n") or []) >= 4]
        cont = Continent(zc, lines)
        nodes, zones = [], []
        # crossings between zones (area ids -> zone ids)
        drop = (removed.get(c) or {})
        for key, coords in (zcross.get(c) or {}).items():
            a, _, b = key.partition("-")
            if key in drop and not drop[key]:
                continue
            za, zb = area_ui.get(int(a)) if a.isdigit() else None, area_ui.get(int(b)) if b.isdigit() else None
            if not za or not zb:
                continue
            gone = set(zip(drop.get(key, [])[0::2], drop.get(key, [])[1::2]))
            for x, y in zip(coords[0::2], coords[1::2]):
                if (x, y) not in gone:
                    nodes.append((float(x), float(y)))
                    zones.append({za, zb})
        n_cross = len(nodes)
        for p in _wall_corners(lines):
            z = cont.zone(*p)
            if z is not None and not any(math.dist(p, q) < 15 for q in nodes[n_cross:][-40:]):
                nodes.append(p)
                zones.append({z})
        # links: anything that can see the other without leaving its zones
        edges = [[] for _ in nodes]
        grid = defaultdict(list)
        for k, p in enumerate(nodes):
            grid[(math.floor(p[0] / LINK_WALL), math.floor(p[1] / LINK_WALL))].append(k)
        for k, p in enumerate(nodes):
            cands = set()
            gi, gj = math.floor(p[0] / LINK_WALL), math.floor(p[1] / LINK_WALL)
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    cands.update(grid.get((gi + di, gj + dj), ()))
            if k < n_cross:
                cands.update(range(n_cross))
            for m in cands:
                if m <= k:
                    continue
                d = math.dist(p, nodes[m])
                limit = LINK_CROSS if (k < n_cross and m < n_cross) else LINK_WALL
                if d > limit or not cont.link_ok(p, zones[k], nodes[m], zones[m]):
                    continue
                edges[k] += [m, round(d)]
                edges[m] += [k, round(d)]
        # keep each corner's nearest links (and every link of a crossing): far fewer, same routes
        keep = set()
        for k, e in enumerate(edges):
            pairs = sorted(zip(e[0::2], e[1::2]), key=lambda x: x[1])
            for m, _d in (pairs if k < n_cross else pairs[:KEEP_LINKS]):
                keep.add((min(k, m), max(k, m)))
        edges = [[] for _ in nodes]
        for k, m in sorted(keep):
            d = round(math.dist(nodes[k], nodes[m]))
            edges[k] += [m, d]
            edges[m] += [k, d]
        conts[c] = {"i0": zc["i0"], "j0": zc["j0"], "columns": zc.get("columns") or {},
                    "walls": lines, "nodes": [[round(x, 1), round(y, 1)] for x, y in nodes],
                    "zones": [sorted(z) for z in zones], "edges": edges, "crossings": n_cross}
    return {"cell": CELL, "conts": conts, "maps": {str(k): v for k, v in maps.items()}}


# ---- using the network (the addon does the same in Lua) --------------------------------

def map_to_world(nav, ui, mx, my):
    """Zone map position (0-1) -> (continent, x, y) in world yards."""
    m = (nav.get("maps") or {}).get(str(ui))
    if not m:
        return None
    cont, min_x, min_y, max_x, max_y = m
    return str(cont), max_x - my * (max_x - min_x), max_y - mx * (max_y - min_y)


def world_to_map(nav, ui, x, y):
    m = (nav.get("maps") or {}).get(str(ui))
    if not m:
        return None
    _cont, min_x, min_y, max_x, max_y = m
    return (max_y - y) / (max_y - min_y), (max_x - x) / (max_x - min_x)


def route(nav, cont, start, goal, continent=None):
    """Shortest walk from start to goal (world yards) on one continent: [points] or None."""
    import heapq
    c = nav["conts"].get(str(cont))
    if not c:
        return None
    cn = continent or Continent(c, c["walls"])
    zs, zg = cn.zone(*start), cn.zone(*goal)
    za, zb = {zs} if zs is not None else set(), {zg} if zg is not None else set()
    if za and za == zb and cn.link_ok(start, za, goal, zb):
        return [start, goal]
    nodes, zones = c["nodes"], [set(z) for z in c["zones"]]

    def links(p, zp):
        out = []
        for k, q in enumerate(nodes):
            d = math.dist(p, q)
            limit = LINK_CROSS if k < c["crossings"] else LINK_WALL
            if d <= limit and zp & zones[k] and cn.link_ok(p, zp, tuple(q), zones[k]):
                out.append((k, d))
        return out
    from_start = links(start, za)
    to_goal = dict(links(goal, zb))
    best = {}
    heap = []
    for k, d in from_start:
        best[k] = (d, None)
        heapq.heappush(heap, (d + math.dist(nodes[k], goal), d, k))
    end = None
    while heap:
        _f, g, k = heapq.heappop(heap)
        if g > best[k][0]:
            continue
        if end and g >= end[0]:
            break
        if k in to_goal and (not end or g + to_goal[k] < end[0]):
            end = (g + to_goal[k], k)
        e = c["edges"][k]
        for m, d in zip(e[0::2], e[1::2]):
            ng = g + d
            if m not in best or ng < best[m][0]:
                best[m] = (ng, k)
                heapq.heappush(heap, (ng + math.dist(nodes[m], goal), ng, m))
    if not end:
        return None
    path, k = [goal], end[1]
    while k is not None:
        path.append(tuple(nodes[k]))
        k = best[k][1]
    path.append(start)
    return path[::-1]

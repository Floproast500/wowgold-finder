"""Walkable ground from the game's own terrain, for map lines that never send you up a cliff.

WoW's terrain comes in 533-yard tiles (ADT files) of 16x16 chunks, each with a height every
4.2 yards. The app downloads the tiles of the zones you use from wago.tools (the WoW: Forever
client files, once, then cached), and marks every 4.2-yard square walkable when its slopes are
gentle enough to walk (or it's water you can swim). The addon finds paths over those squares.

Not in the terrain: buildings, bridges and lifts (they're separate models), so a route can't
use a rope bridge between two mesas; it finds the way around on the ground instead.

World coordinates: x runs north, y runs west (yards)."""
import csv
import gzip
import io
import json
import math
import os
import struct
import time
import urllib.request
import zlib

TILE = 1600 / 3          # yards per terrain tile
CHUNK = TILE / 16
Q = CHUNK / 8            # yards per square (the height grid)
MAX_SLOPE = 1.1          # rise over run you can still walk up (about 48 degrees)
SWIM_DEPTH = 1.0         # water deeper than this over the ground: swim instead
MIN_AREA = 150           # walkable patches smaller than this many squares are dropped (ledges)
MAX_ZONE_YARDS = 11000   # bigger "zones" are continents or world maps: no grid for those
KEEP_ZONES = 12          # zones read on demand sent to the addon (the most recently wanted)
BUNDLE_NAME = "terrain_grids.json.gz"  # every zone, prebuilt (tools/build_terrain.py), ships with the app
# where the prebuilt grids are ("" = none, e.g. in tests)
BUNDLE_PATH = os.environ.get("WOWGOLD_TERRAIN_BUNDLE", str(os.path.join(os.path.dirname(__file__), BUNDLE_NAME)))
_bundle = None


def bundled():
    """The prebuilt walk grids that ship with the app: {"q", "build", "made", "zones": {map: zone}}."""
    global _bundle
    if _bundle is None or _bundle[0] != BUNDLE_PATH:
        data = {"zones": {}}
        if BUNDLE_PATH and os.path.exists(BUNDLE_PATH):
            try:
                with gzip.open(BUNDLE_PATH, "rt", encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {"zones": {}}
        _bundle = (BUNDLE_PATH, data)
    return _bundle[1]
USER_AGENT = "wowgold-local/1.0"


def _chunks(b, start=0, end=None):
    i, end = start, end if end is not None else len(b)
    while i + 8 <= end:
        tag = b[i:i + 4][::-1]
        size = struct.unpack_from("<I", b, i + 4)[0]
        yield tag, i + 8, size
        i += 8 + size


def wdt_tiles(wdt):
    """{(row, col): root ADT file id} from a map's WDT (row from world x, col from world y)."""
    for tag, off, size in _chunks(wdt):
        if tag == b"MAID":
            ids = struct.unpack_from(f"<{size // 4}I", wdt, off)
            per = len(ids) // 4096
            return {(k // 64, k % 64): ids[k * per] for k in range(4096) if ids[k * per]}
    return {}


def _liquid(adt, off, size):
    """Water per chunk: {chunk index: (8x8 list of surface heights or None)}."""
    out = {}
    for k in range(256):
        inst_off, layers, _attr = struct.unpack_from("<3I", adt, off + k * 12)
        if not inst_off or not layers:
            continue
        cells = [None] * 64
        for n in range(layers):
            p = off + inst_off + n * 24
            if p + 24 > off + size:
                break
            _type, _lvf, lo, hi, xo, yo, w, h, ofs_bits, _ofs_v = struct.unpack_from("<2H2f4B2I", adt, p)
            bits = None
            if ofs_bits:
                nbytes = (w * h + 7) // 8
                bits = adt[off + ofs_bits:off + ofs_bits + nbytes]
            for r in range(h):
                for c in range(w):
                    idx = r * w + c
                    if bits is not None and not (bits[idx // 8] >> (idx % 8)) & 1:
                        continue
                    rr, cc = yo + r, xo + c
                    if rr < 8 and cc < 8:
                        cells[rr * 8 + cc] = max(cells[rr * 8 + cc] or -1e9, hi)
        out[k] = cells
    return out


def adt_walkable(adt):
    """128x128 squares of one tile: bytearray, 1 = walkable (or swimmable), 0 = not.
    Square (row, col): row runs from the tile's north edge south (x falling), col from its
    west edge east (y falling)."""
    grid = bytearray(128 * 128)
    water = {}
    mcnks = []
    for tag, off, size in _chunks(adt):
        if tag == b"MH2O":
            water = _liquid(adt, off, size)
        elif tag == b"MCNK":
            mcnks.append((off, size))
    half = Q * math.sqrt(2) / 2
    for k, (off, size) in enumerate(mcnks):
        flags, ix, iy = struct.unpack_from("<3I", adt, off)
        if flags & 0x10000:
            holes = struct.unpack_from("<Q", adt, off + 0x14)[0]
            hole = lambda i, j: (holes >> (i * 8 + j)) & 1  # noqa: E731
        else:
            lo = struct.unpack_from("<H", adt, off + 0x3C)[0]
            hole = lambda i, j: (lo >> ((i // 2) * 4 + j // 2)) & 1  # noqa: E731
        base = struct.unpack_from("<3f", adt, off + 0x68)[2]
        h = None
        for tag, o, s in _chunks(adt, off + 128, off + size):
            if tag == b"MCVT":
                h = struct.unpack_from("<145f", adt, o)
                break
        if h is None:
            continue
        wet = water.get(iy * 16 + ix) or water.get(k)
        for i in range(8):
            for j in range(8):
                row, col = iy * 8 + i, ix * 8 + j
                corners = (h[i * 17 + j], h[i * 17 + j + 1], h[(i + 1) * 17 + j], h[(i + 1) * 17 + j + 1])
                mid = h[i * 17 + 9 + j]
                if wet and wet[i * 8 + j] is not None and wet[i * 8 + j] > base + min(corners) + SWIM_DEPTH:
                    grid[row * 128 + col] = 1  # swim
                    continue
                if hole(i, j):
                    continue
                steep = max(abs(c - mid) for c in corners) / half
                edges = max(abs(corners[0] - corners[1]), abs(corners[2] - corners[3]),
                            abs(corners[0] - corners[2]), abs(corners[1] - corners[3])) / Q
                if max(steep, edges) <= MAX_SLOPE:
                    grid[row * 128 + col] = 1
    return grid


def tile_of(x, y):
    return math.floor(32 - x / TILE), math.floor(32 - y / TILE)


def zone_box(bounds):
    """(min_x, min_y, max_x, max_y) -> (rows, cols) of squares covering it."""
    min_x, min_y, max_x, max_y = bounds
    return math.ceil((max_x - min_x) / Q), math.ceil((max_y - min_y) / Q)


def tiles_for(bounds):
    min_x, min_y, max_x, max_y = bounds
    r0, c0 = tile_of(max_x, max_y)
    r1, c1 = tile_of(min_x + 0.01, min_y + 0.01)
    return [(r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)]


def zone_walkable(bounds, tile_grid):
    """Squares over a zone's box: list of row strings ("1" walkable, "0" not, "0" where no
    terrain was loaded). tile_grid(row, col) -> 128*128 bytearray or None."""
    min_x, min_y, max_x, max_y = bounds
    rows, cols = zone_box(bounds)
    cache = {}
    out = []
    for r in range(rows):
        x = max_x - (r + 0.5) * Q
        tr = math.floor(32 - x / TILE)
        lr = min(127, int(((32 - tr) * TILE - x) / Q))
        line = bytearray(b"0" * cols)
        for c in range(cols):
            y = max_y - (c + 0.5) * Q
            tc = math.floor(32 - y / TILE)
            key = (tr, tc)
            if key not in cache:
                cache[key] = tile_grid(tr, tc)
            g = cache[key]
            if g is None:
                continue
            lc = min(127, int(((32 - tc) * TILE - y) / Q))
            if g[lr * 128 + lc]:
                line[c] = 49  # "1"
        out.append(line.decode())
    return out


def components(rows, min_area=MIN_AREA):
    """Label connected walkable areas (squares sharing an edge). Areas smaller than min_area
    become unwalkable. -> list of rows of labels (0 = can't walk there)."""
    nr, nc = len(rows), len(rows[0]) if rows else 0
    lab = [[0] * nc for _ in range(nr)]
    sizes = [0]
    for r0 in range(nr):
        row = rows[r0]
        for c0 in range(nc):
            if row[c0] != "1" or lab[r0][c0]:
                continue
            n = len(sizes)
            lab[r0][c0] = n
            stack, members = [(r0, c0)], []
            while stack:
                r, c = stack.pop()
                members.append((r, c))
                for r2, c2 in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                    if 0 <= r2 < nr and 0 <= c2 < nc and not lab[r2][c2] and rows[r2][c2] == "1":
                        lab[r2][c2] = n
                        stack.append((r2, c2))
            if len(members) < min_area:
                for r, c in members:
                    lab[r][c] = 0
                sizes.append(0)
            else:
                sizes.append(len(members))
    # renumber the kept areas 1..n (shorter labels)
    new = {}
    for row in lab:
        for c, v in enumerate(row):
            if v:
                row[c] = new.setdefault(v, len(new) + 1)
    return lab


def _b36(n):
    s = ""
    while True:
        n, d = divmod(n, 36)
        s = "0123456789abcdefghijklmnopqrstuvwxyz"[d] + s
        if not n:
            return s


def encode(labels):
    """Rows of labels -> strings of runs: "n" = n squares you can't walk, "a:n" = n squares
    of walkable area a (base 36)."""
    out = []
    for row in labels:
        runs, cur, n = [], row[0] if row else 0, 0
        for v in row:
            if v == cur:
                n += 1
            else:
                runs.append(_b36(n) if not cur else f"{_b36(cur)}:{_b36(n)}")
                cur, n = v, 1
        runs.append(_b36(n) if not cur else f"{_b36(cur)}:{_b36(n)}")
        out.append(",".join(runs))
    return out


def decode(lines):
    out = []
    for line in lines:
        row = []
        for tok in line.split(","):
            if ":" in tok:
                a, n = tok.split(":")
                row += [int(a, 36)] * int(n, 36)
            elif tok:
                row += [0] * int(tok, 36)
        out.append(row)
    return out


# ---- paths over the squares (the addon does the same in Lua) ------------------------------

LIFT_COST = 60  # squares (about 250 yards): waiting for and riding a lift


def find_path(labels, start, goal, limit=400000, links=None):
    """A* over walkable squares ((row, col) -> (row, col)), 8 directions, no cutting corners,
    riding lifts (links: [[r1, c1, r2, c2, kind]]). If the goal's area can't be reached on foot
    or by lift, heads for the nearest square you can reach instead.
    -> (corners [(row, col)], reached, rides {corner index: True}) or None."""
    import heapq
    nr, nc = len(labels), len(labels[0]) if labels else 0

    def ok(r, c):
        return 0 <= r < nr and 0 <= c < nc and labels[r][c] > 0
    parent, jumps = {}, {}

    def find(a):
        while parent.get(a, a) != a:
            a = parent[a]
        return a
    for l in links or []:
        a1, a2 = (r1, c1), (r2, c2) = (l[0], l[1]), (l[2], l[3])
        jumps.setdefault(a1, []).append(a2)
        jumps.setdefault(a2, []).append(a1)
        if ok(r1, c1) and ok(r2, c2):
            parent[find(labels[r1][c1])] = find(labels[r2][c2])
    start = _nearest(labels, start, lambda v: v > 0)
    goal = _nearest(labels, goal, lambda v: v > 0)
    if not start or not goal:
        return None
    reached = True
    home = find(labels[start[0]][start[1]])
    if find(labels[goal[0]][goal[1]]) != home:
        goal = _nearest(labels, goal, lambda v: v > 0 and find(v) == home, reach=150)
        reached = False
        if not goal:
            return None
    s2 = math.sqrt(2)

    def hfun(r, c):
        dr, dc = abs(r - goal[0]), abs(c - goal[1])
        return (dr + dc) + (s2 - 2) * min(dr, dc)
    best = {start: 0.0}
    came, rode = {}, set()
    heap = [(hfun(*start), 0.0, start)]
    seen = 0
    while heap:
        _f, g, cur = heapq.heappop(heap)
        if cur == goal:
            break
        if g > best.get(cur, math.inf):
            continue
        seen += 1
        if seen > limit:
            return None
        r, c = cur
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            r2, c2 = r + dr, c + dc
            if not ok(r2, c2) or (dr and dc and not (ok(r + dr, c) and ok(r, c + dc))):
                continue
            ng = g + (s2 if dr and dc else 1.0)
            if ng < best.get((r2, c2), math.inf):
                best[(r2, c2)] = ng
                came[(r2, c2)] = cur
                heapq.heappush(heap, (ng + hfun(r2, c2), ng, (r2, c2)))
        for other in jumps.get(cur, ()):  # a lift: ride it to the other end
            ng = g + LIFT_COST
            if ng < best.get(other, math.inf):
                best[other] = ng
                came[other] = cur
                rode.add(other)
                heapq.heappush(heap, (ng + hfun(*other), ng, other))
    if goal not in best:
        return None
    path = [goal]
    while path[-1] != start:
        path.append(came[path[-1]])
    corners, rides = simplify(labels, path[::-1], rode)
    return corners, reached, rides


def _nearest(labels, p, want, reach=12):
    r0, c0 = p
    nr, nc = len(labels), len(labels[0]) if labels else 0
    for d in range(reach + 1):
        for r in range(r0 - d, r0 + d + 1):
            for c in range(c0 - d, c0 + d + 1):
                if max(abs(r - r0), abs(c - c0)) == d and 0 <= r < nr and 0 <= c < nc and want(labels[r][c]):
                    return (r, c)
    return None


def line_clear(labels, a, b):
    """Every square on the straight line from a to b is walkable."""
    (r0, c0), (r1, c1) = a, b
    n = max(abs(r1 - r0), abs(c1 - c0))
    nr, nc = len(labels), len(labels[0])
    for k in range(n + 1):
        t = k / n if n else 0
        r, c = r0 + (r1 - r0) * t, c0 + (c1 - c0) * t
        for rr, cc in ((math.floor(r + 0.5), math.floor(c + 0.5)), (math.floor(r), math.floor(c)),
                       (math.ceil(r), math.ceil(c))):
            if not (0 <= rr < nr and 0 <= cc < nc) or labels[rr][cc] <= 0:
                return False
    return True


def simplify(labels, path, rode=frozenset()):
    """Keep only the corners: from each corner, go straight as far as the ground allows; a lift
    ride is its own segment. -> (corners, rides {index of the corner where a ride starts: True})"""
    out, rides = [path[0]], {}
    anchor = path[0]
    prev = path[0]
    for p in path[1:]:
        if p in rode:
            if prev != anchor:
                out.append(prev)        # walk to the lift
            rides[len(out) - 1] = True
            out.append(p)               # ride it
            anchor = p
        elif not line_clear(labels, anchor, p):
            anchor = prev
            out.append(anchor)
        prev = p
    if prev != anchor or len(out) < 2:
        out.append(prev)
    return out, rides


# ---- downloading (wago.tools serves the client's files by id) -----------------------------

def _get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


PAUSE = 0.3  # seconds between files: one at a time, it's a free community service


def fetch_file(base, fdid, version):
    data = _get(f"{base}/api/casc/{int(fdid)}?version={version}")
    time.sleep(PAUSE)
    return data


def _version(base, product):
    return json.loads(_get(f"{base}/api/builds"))[product][0]["version"]


def _wdt(db, base, version, cont):
    key = f"wdt:{cont}:{version}"
    have = db.kv_get(key)
    if have:
        return {tuple(int(v) for v in k.split(",")): f for k, f in have.items()}
    maps = list(csv.DictReader(io.StringIO(_get(f"{base}/db2/Map/csv?build={version}", 120).decode("utf-8-sig"))))
    fdid = next((int(r["WdtFileDataID"]) for r in maps if r.get("ID") == str(cont) and r.get("WdtFileDataID")), 0)
    if not fdid:
        return {}
    tiles = wdt_tiles(fetch_file(base, fdid, version))
    db.kv_set(key, {f"{r},{c}": f for (r, c), f in tiles.items()})
    return tiles


def build_zone(db, ui, bounds, cont, base, version, progress=None):
    """Download what's missing of one zone's terrain and store its walk grid."""
    tiles = _wdt(db, base, version, cont)
    need = [t for t in tiles_for(bounds) if t in tiles]
    for k, (r, c) in enumerate(need):
        if db.scalar("SELECT 1 FROM terrain_tiles WHERE cont=? AND row=? AND col=? AND build=?", (cont, r, c, version)):
            continue
        if progress:
            progress(k, len(need))
        grid = adt_walkable(fetch_file(base, tiles[(r, c)], version))
        db.x("INSERT OR REPLACE INTO terrain_tiles VALUES (?,?,?,?,?)", (cont, r, c, version, zlib.compress(bytes(grid), 9)))

    def tile_grid(r, c):
        b = db.scalar("SELECT grid FROM terrain_tiles WHERE cont=? AND row=? AND col=? AND build=?", (cont, r, c, version))
        return zlib.decompress(b) if b else None
    rows = zone_walkable(bounds, tile_grid)
    labels = components(rows)
    info = {"build": version, "cont": str(cont), "bounds": [round(v, 2) for v in bounds],
            "rows": len(rows), "cols": len(rows[0]) if rows else 0, "data": encode(labels), "at": int(time.time())}
    db.kv_set(f"terrain:{ui}", info)
    return info


def sync(db, wanted, nav_maps, base, product, max_zones=2, progress=None):
    """Walk grids for the wanted zone maps (most wanted first) that aren't built for the
    current client build yet; at most max_zones per run. -> [zone maps built]"""
    have_built = bundled().get("zones") or {}
    wanted = [ui for ui in wanted if str(ui) not in have_built]  # shipped with the app already
    if not wanted:
        return []
    version = _version(base, product)
    built = []
    for ui in wanted:
        m = nav_maps.get(str(ui))
        if not m:
            continue
        cont, min_x, min_y, max_x, max_y = m
        if str(cont) not in ("0", "1") or max_x - min_x > MAX_ZONE_YARDS or max_y - min_y > MAX_ZONE_YARDS:
            continue
        have = db.kv_get(f"terrain:{ui}")
        if have and have.get("build") == version:
            continue
        build_zone(db, ui, (min_x, min_y, max_x, max_y), int(cont), base, version,
                   progress=(lambda k, n, ui=ui: progress(ui, k, n)) if progress else None)
        built.append(ui)
        if len(built) >= max_zones:
            break
    return built


# ---- what's reachable on foot (for choosing route stops) ----------------------------------

class Ground:
    """One zone's walkable areas from the prebuilt grids, read lazily (rows decoded on use).
    Areas joined by a lift (or bridge) link count as one group: reachable from each other."""

    def __init__(self, zone):
        self.z = zone
        self.rows, self.cols = zone["rows"], zone["cols"]
        self.min_x, self.min_y, self.max_x, self.max_y = zone["bounds"]
        self._runs = {}
        self._group = None
        self._main = None

    def _row(self, r):
        runs = self._runs.get(r)
        if runs is None:
            ends, areas, pos = [], [], 0
            for tok in (self.z["data"][r] if 0 <= r < len(self.z["data"]) else "").split(","):
                if not tok:
                    continue
                a, _, n = tok.partition(":")
                if n:
                    pos += int(n, 36)
                    areas.append(int(a, 36))
                else:
                    pos += int(a, 36)
                    areas.append(0)
                ends.append(pos)
            runs = self._runs[r] = (ends, areas)
        return runs

    def area(self, r, c):
        if not (0 <= r < self.rows and 0 <= c < self.cols):
            return 0
        import bisect
        ends, areas = self._row(r)
        k = bisect.bisect_right(ends, c)
        return areas[k] if k < len(areas) else 0

    def square_of_map(self, mx, my):
        """A point of the zone's map (0-1) -> (row, col)."""
        x = self.max_x - my * (self.max_x - self.min_x)
        y = self.max_y - mx * (self.max_y - self.min_y)
        return int((self.max_x - x) / Q), int((self.max_y - y) / Q)

    def sizes(self):
        out = {}
        for line in self.z["data"]:
            for tok in line.split(","):
                a, _, n = tok.partition(":")
                if n:
                    out[int(a, 36)] = out.get(int(a, 36), 0) + int(n, 36)
        return out

    def group(self, a):
        if self._group is None:
            parent = {}

            def find(x):
                while parent.get(x, x) != x:
                    x = parent[x]
                return x
            for link in self.z.get("links") or []:
                a1, a2 = self.area(link[0], link[1]), self.area(link[2], link[3])
                if a1 and a2:
                    parent[find(a1)] = find(a2)
            self._group = {k: find(k) for k in set(parent) | set(parent.values())}
        return self._group.get(a, a)

    def main(self):
        """The zone's main ground (the biggest area, with everything linked to it)."""
        if self._main is None:
            sizes = self.sizes()
            self._main = self.group(max(sizes, key=sizes.get)) if sizes else 0
        return self._main

    def reachable(self, mx, my, reach=4):
        """Can you walk to this map point from the zone's main ground (lifts included)?"""
        r0, c0 = self.square_of_map(mx, my)
        for d in range(reach + 1):
            for r in range(r0 - d, r0 + d + 1):
                cs = range(c0 - d, c0 + d + 1) if r in (r0 - d, r0 + d) else (c0 - d, c0 + d)
                for c in cs:
                    a = self.area(r, c)
                    if a:
                        return self.group(a) == self.main()
        return False


_grounds = {}


def ground(map_id):
    """The prebuilt Ground of a zone map, or None (no grid for it)."""
    key = (BUNDLE_PATH, str(map_id))
    if key not in _grounds:
        z = (bundled().get("zones") or {}).get(str(map_id))
        _grounds[key] = Ground(z) if z else None
    return _grounds[key]


def reachable(map_id, x, y):
    """A spot (zone map permille) you can walk to from the zone's main ground; True when there's
    no ground data for the zone (nothing to judge by)."""
    g = ground(map_id)
    return True if g is None else g.reachable(x / 1000, y / 1000)

"""Walkable ground from the game's own terrain, for map lines that never send you up a cliff.

WoW's terrain comes in 533-yard tiles (ADT files) of 16x16 chunks, each with a height every
4.2 yards. Every 4.2-yard square is walkable when its slopes are gentle enough to walk (or it's
water you can swim). The addon finds paths over those squares.

Bridges, tunnels, docks and piers are separate models (WMOs) placed on the terrain. The prebuilt
grids (tools/build_terrain.py) read their floors too: the faces the game collides with that are
gentle enough to stand on. A square can then have several levels (a road under a bridge); it
shows the one reached first walking out from the zone's ground, and a level it can't show that
still joins two places (the road under the bridge, a tunnel under a hill) becomes a "walk" link.
Lifts are game objects, not floors: forever-db's lift objects join the areas they connect.
Not drawn: upper floors of buildings. Zones the app reads on demand (the capitals) have terrain
only.

World coordinates: x runs north, y runs west (yards)."""
import collections
import csv
import gzip
import heapq
import io
import json
import math
import os
import struct
import time
import urllib.request
import zlib
from array import array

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
    """{(row, col): (root ADT file id, obj0 file id)} from a map's WDT (row from world x, col from
    world y). obj0 holds the tile's model placements (0: none)."""
    for tag, off, size in _chunks(wdt):
        if tag == b"MAID":
            ids = struct.unpack_from(f"<{size // 4}I", wdt, off)
            per = len(ids) // 4096
            return {(k // 64, k % 64): (ids[k * per], ids[k * per + 1] if per > 1 else 0)
                    for k in range(4096) if ids[k * per]}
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
    return adt_surfaces(adt)[0]


GROUND, WATER, HOLE = 1, 2, 3  # kinds of terrain square (0: too steep, or no terrain)


def adt_surfaces(adt):
    """The 128x128 squares of one tile (index row * 128 + col, as adt_walkable):
    (walk bytearray 1 = walk or swim, lo, hi (height range of the square in yards; water: its
    surface), kind bytearray (GROUND, WATER you swim, HOLE in the terrain, 0 too steep))."""
    grid = bytearray(128 * 128)
    kind = bytearray(128 * 128)
    lo = array("f", bytes(4 * 128 * 128))
    hi = array("f", bytes(4 * 128 * 128))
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
            low = struct.unpack_from("<H", adt, off + 0x3C)[0]
            hole = lambda i, j: (low >> ((i // 2) * 4 + j // 2)) & 1  # noqa: E731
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
                q = row * 128 + col
                corners = (h[i * 17 + j], h[i * 17 + j + 1], h[(i + 1) * 17 + j], h[(i + 1) * 17 + j + 1])
                mid = h[i * 17 + 9 + j]
                lo[q], hi[q] = base + min(min(corners), mid), base + max(max(corners), mid)
                if wet and wet[i * 8 + j] is not None and wet[i * 8 + j] > base + min(corners) + SWIM_DEPTH:
                    grid[q], kind[q] = 1, WATER  # swim (on the water's surface)
                    lo[q] = hi[q] = wet[i * 8 + j]
                    continue
                if hole(i, j):
                    kind[q] = HOLE
                    continue
                steep = max(abs(c - mid) for c in corners) / half
                edges = max(abs(corners[0] - corners[1]), abs(corners[2] - corners[3]),
                            abs(corners[0] - corners[2]), abs(corners[1] - corners[3])) / Q
                if max(steep, edges) <= MAX_SLOPE:
                    grid[q], kind[q] = 1, GROUND
    return grid, lo, hi, kind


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


def label(nr, nc, ok, min_area=MIN_AREA):
    """Connected walkable areas over squares numbered r * nc + c (ok: bytes, 1 = walkable;
    squares sharing an edge join). Areas smaller than min_area get 0, the rest 1..n in reading
    order of their first square. -> array of labels"""
    todo = bytearray(ok)
    lab = array("i", bytes(4 * nr * nc))
    n, s, total = 0, 0, nr * nc
    while True:
        s = todo.find(1, s)
        if s < 0:
            break
        todo[s] = 0
        stack, members = [s], []
        while stack:
            p = stack.pop()
            members.append(p)
            c = p % nc
            for q in ((p - nc) if p >= nc else -1, (p + nc) if p + nc < total else -1,
                      (p - 1) if c else -1, (p + 1) if c + 1 < nc else -1):
                if q >= 0 and todo[q]:
                    todo[q] = 0
                    stack.append(q)
        if len(members) >= min_area:
            n += 1
            for p in members:
                lab[p] = n
    return lab


def components(rows, min_area=MIN_AREA):
    """Label connected walkable areas (squares sharing an edge). Areas smaller than min_area
    become unwalkable. -> list of rows of labels (0 = can't walk there)."""
    nr, nc = len(rows), len(rows[0]) if rows else 0
    lab = label(nr, nc, "".join(rows).encode().replace(b"0", b"\0").replace(b"1", b"\1"), min_area)
    return [lab[r * nc:(r + 1) * nc].tolist() for r in range(nr)]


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


# ---- the models' floors: bridges, tunnels, docks (WMOs placed on the terrain) ----------------
# Read as TrinityCore's vmap extractor does (the server's own collision): build 1.60.1.71309.

MID = 32 * TILE           # the world's centre in the files' own coordinates (17066.67 yards)
NZ_MIN = 1 / math.sqrt(1 + MAX_SLOPE ** 2)  # a floor's up-normal at the steepest slope you can walk (0.673)
SKIP_GROUP = 0x80 | 0x4000000  # model groups the game never collides with (unreachable, antiportal)
SUB = 3                   # floor samples per square side


def obj0_wmos(obj0):
    """A tile's WMO placements (its obj0 file's MODF): [(unique id, WMO file id, pos (3), rot (3,
    degrees), scale, extents (6))]. This client names every model by file id (flag 0x8); a
    placement named by path instead is left out."""
    out = []
    for tag, off, size in _chunks(obj0):
        if tag == b"MODF":
            for k in range(size // 64):
                v = struct.unpack_from("<2I3f3f6f4H", obj0, off + k * 64)
                if v[14] & 0x8:
                    scale = (v[17] or 1024) / 1024 if v[14] & 0x4 else 1.0
                    out.append((v[1], v[0], v[2:5], v[5:8], scale, v[8:14]))
    return out


def wmo_root(b):
    """A WMO's root file -> its groups' file ids (GFID: the first MOHD group count are full detail)."""
    n, gfid = 0, []
    for tag, off, size in _chunks(b):
        if tag == b"MOHD":
            n = struct.unpack_from("<I", b, off + 4)[0]
        elif tag == b"GFID":
            gfid = list(struct.unpack_from(f"<{size // 4}I", b, off))
    return gfid[:n]


def wmo_group(b):
    """A WMO group file -> (MOGP flags, vertices (x, y, z, ...), triangles (a, b, c, ...), face flags)."""
    for tag, off, size in _chunks(b):
        if tag != b"MOGP":
            continue
        flags = struct.unpack_from("<I", b, off + 8)[0]
        verts, tris, faces = (), (), b""
        for t2, o2, s2 in _chunks(b, off + 0x44, off + size):
            if t2 == b"MOPY":    # 2 bytes a face: flags, material
                faces = b[o2:o2 + s2:2]
            elif t2 == b"MPY2":  # newer files: uint16 flags, uint16 material
                faces = bytes(v & 0xFF for v in struct.unpack_from(f"<{s2 // 4 * 2}H", b, o2)[::2])
            elif t2 == b"MOVI":
                tris = struct.unpack_from(f"<{s2 // 2}H", b, o2)
            elif t2 == b"MOVX":  # newer files: 32-bit indices
                tris = struct.unpack_from(f"<{s2 // 4}I", b, o2)
            elif t2 == b"MOVT":
                verts = struct.unpack_from(f"<{s2 // 4}f", b, o2)
        return flags, verts, tris, faces
    return 0, (), (), b""


def collides(flags):
    """The game collides with a face (TrinityCore's rule): a collision face (0x08), or a drawn face
    (0x20) that isn't detail (0x04)."""
    return bool(flags & 0x08) or (flags & 0x24) == 0x20


def wmo_mesh(groups):
    """The faces the game collides with in one WMO, in the model's own coordinates. groups: its
    groups as wmo_group gives them. -> (vertices array("f") x, y, z, ..., triangles array("I"))"""
    verts, tris = array("f"), array("I")
    for flags, v, t, faces in groups:
        if flags & SKIP_GROUP:
            continue
        index, nv = {}, len(v) // 3
        for k in range(min(len(faces), len(t) // 3)):
            abc = t[3 * k:3 * k + 3]
            if not collides(faces[k]) or max(abc) >= nv:
                continue
            for a in abc:
                if a not in index:
                    index[a] = len(verts) // 3
                    verts.extend(v[3 * a:3 * a + 3])
                tris.append(index[a])
    return verts, tris


def placement_matrix(rot):
    """A placement's rotation (degrees, as MODF has it) -> 3x3 rows: Rz(rot.y) Ry(rot.x) Rx(rot.z)."""
    ax, ay, az = (math.radians(v) for v in rot)
    rz = ((math.cos(ay), -math.sin(ay), 0.0), (math.sin(ay), math.cos(ay), 0.0), (0.0, 0.0, 1.0))
    ry = ((math.cos(ax), 0.0, math.sin(ax)), (0.0, 1.0, 0.0), (-math.sin(ax), 0.0, math.cos(ax)))
    rx = ((1.0, 0.0, 0.0), (0.0, math.cos(az), -math.sin(az)), (0.0, math.sin(az), math.cos(az)))

    def mul(a, b):
        return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))
    return mul(mul(rz, ry), rx)


def to_world(verts, pos, rot, scale):
    """A placed model's vertices (x, y, z, ...) -> [(x north, y west, z up)] in the world."""
    (a, b, c), (d, e, f), (g, h, i) = placement_matrix(rot)
    px, py, pz = pos[2], pos[0], pos[1]
    out = []
    for k in range(0, len(verts) - 2, 3):
        x, y, z = verts[k] * scale, verts[k + 1] * scale, verts[k + 2] * scale
        out.append((MID - (px + a * x + b * y + c * z), MID - (py + d * x + e * y + f * z), pz + g * x + h * y + i * z))
    return out


def placed_floors(mesh, pos, rot, scale):
    """One placed WMO's faces gentle enough to stand on, in the world: [(A, B, C)] (corners x, y, z).
    (The world flips x and y: a half turn, so the faces' up side stays up.)"""
    verts, tris = mesh
    w = to_world(verts, pos, rot, scale)
    out = []
    for k in range(0, len(tris) - 2, 3):
        A, B, C = w[tris[k]], w[tris[k + 1]], w[tris[k + 2]]
        ux, uy, uz = B[0] - A[0], B[1] - A[1], B[2] - A[2]
        vx, vy, vz = C[0] - A[0], C[1] - A[1], C[2] - A[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        n = math.sqrt(nx * nx + ny * ny + nz * nz)
        if n > 1e-9 and nz / n >= NZ_MIN:
            out.append((A, B, C))
    return out


def rasterise(tris, max_x, max_y, rows, cols, out=None):
    """Floors on a zone's squares: each square sampled SUB x SUB times; a sample inside a floor face
    records its height. -> {square r * cols + c: [heights]}"""
    out = {} if out is None else out
    step = Q / SUB
    nu, nv = rows * SUB - 1, cols * SUB - 1
    for A, B, C in tris:
        pa = ((max_x - A[0]) / step, (max_y - A[1]) / step)
        pb = ((max_x - B[0]) / step, (max_y - B[1]) / step)
        pc = ((max_x - C[0]) / step, (max_y - C[1]) / step)
        u0 = max(0, math.floor(min(pa[0], pb[0], pc[0]) - 0.5))
        u1 = min(nu, math.ceil(max(pa[0], pb[0], pc[0]) - 0.5))
        v0 = max(0, math.floor(min(pa[1], pb[1], pc[1]) - 0.5))
        v1 = min(nv, math.ceil(max(pa[1], pb[1], pc[1]) - 0.5))
        if u0 > u1 or v0 > v1:
            continue
        den = (pb[1] - pc[1]) * (pa[0] - pc[0]) + (pc[0] - pb[0]) * (pa[1] - pc[1])
        if abs(den) < 1e-12:
            continue
        for u in range(u0, u1 + 1):
            px = u + 0.5
            for v in range(v0, v1 + 1):
                py = v + 0.5
                l1 = ((pb[1] - pc[1]) * (px - pc[0]) + (pc[0] - pb[0]) * (py - pc[1])) / den
                l2 = ((pc[1] - pa[1]) * (px - pc[0]) + (pa[0] - pc[0]) * (py - pc[1])) / den
                l3 = 1 - l1 - l2
                if l1 < -1e-6 or l2 < -1e-6 or l3 < -1e-6:
                    continue
                out.setdefault((u // SUB) * cols + v // SUB, []).append(l1 * A[2] + l2 * B[2] + l3 * C[2])
    return out


class Surface:
    """A zone's terrain over its squares (index r * cols + c): walk (1 = walk or swim), lo/hi (the
    square's height range; water: its surface) and kind, as adt_surfaces gives them per tile."""

    def __init__(self, rows, cols):
        n = rows * cols
        self.rows, self.cols = rows, cols
        self.walk, self.kind = bytearray(n), bytearray(n)
        self.lo, self.hi = array("f", bytes(4 * n)), array("f", bytes(4 * n))

    def at(self, s):
        return self.walk[s], self.lo[s], self.hi[s], self.kind[s]


def zone_surface(bounds, tile_surface):
    """The terrain over a zone's box (square by square as zone_walkable). tile_surface(row, col)
    -> adt_surfaces(...) of that tile, or None."""
    _min_x, _min_y, max_x, max_y = bounds
    rows, cols = zone_box(bounds)
    out = Surface(rows, cols)
    runs = []  # zone columns whose squares follow on in one tile: [c0, c1, tile col, its first square col]
    for c in range(cols):
        y = max_y - (c + 0.5) * Q
        tc = math.floor(32 - y / TILE)
        lc = min(127, int(((32 - tc) * TILE - y) / Q))
        if runs and runs[-1][2] == tc and runs[-1][3] + c - runs[-1][0] == lc:
            runs[-1][1] = c + 1
        else:
            runs.append([c, c + 1, tc, lc])
    cache = {}
    for r in range(rows):
        x = max_x - (r + 0.5) * Q
        tr = math.floor(32 - x / TILE)
        lr = min(127, int(((32 - tr) * TILE - x) / Q))
        for c0, c1, tc, lc in runs:
            if (tr, tc) not in cache:
                cache[(tr, tc)] = tile_surface(tr, tc)
            t = cache[(tr, tc)]
            if t is None:
                continue
            a, b = r * cols + c0, lr * 128 + lc
            n = c1 - c0
            out.walk[a:a + n], out.lo[a:a + n], out.hi[a:a + n], out.kind[a:a + n] = (
                t[0][b:b + n], t[1][b:b + n], t[2][b:b + n], t[3][b:b + n])
    return out


# ---- levels: one walk grid from the ground and the floors over it --------------------------

CLEAR = 2.0   # floors closer than this (yards) in one square are one level: no room to stand between
MERGE = 2.0   # a floor this close to the terrain is the terrain's own level (a floor on the ground)
STEP = 1.5    # levels of neighbouring squares join when their heights come this close
OTHER_COST = 10 ** 5  # ground away from the zone's main ground starts the flood this late
HIDE_COST = 10 ** 6   # ground under a floor shows only where no floor above it is reached
ENTERED = 10 ** 8     # a cave reached only through levels the grid doesn't show (its mouth under a hillside)
UNREACHED = 10 ** 9   # the flood never got there (a roof, a cave nothing leads into)
MIN_END = 8   # a walk link joins areas of at least this many squares


def square_levels(t, floors):
    """The levels you can stand on in one square. t = (walk, lo, hi, kind) of its terrain (or None),
    floors = heights of the floor samples in it. -> sorted [(lo, hi, ground, floor)]: ground = the
    terrain (or water) is part of it, floor = a model's floor is."""
    out, cl = [], []
    for z in sorted(floors or ()):
        if cl and z - cl[-1][1] <= CLEAR:
            cl[-1][1] = z
        else:
            cl.append([z, z])
    tl = [t[1], t[2], True, False] if t and t[0] else None
    for lo, hi in cl:
        if tl and lo <= tl[1] + MERGE and hi >= tl[0] - MERGE:
            tl[0], tl[1], tl[3] = min(tl[0], lo), max(tl[1], hi), True
        else:
            out.append([lo, hi, False, True])
    if tl:
        out.append(tl)
    return [tuple(v) for v in sorted(out)]


def joined(a, b):
    """Levels of neighbouring squares join: ground to ground always (as the terrain alone), else
    when their heights come within STEP."""
    return (a[2] and b[2]) or max(0.0, b[0] - a[1], a[0] - b[1]) <= STEP


class _UF:
    def __init__(self):
        self.p = {}

    def find(self, a):
        p = self.p
        root = a
        while p.get(root, root) != root:
            root = p[root]
        while p.get(a, a) != root:
            p[a], a = root, p[a]
        return root

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[a] = b


LAND = bytes(0 if k == WATER else 1 for k in range(256))  # Surface.kind.translate(LAND): 1 = not water


def biggest(lab, land=None, among=None):
    """The area with the most land (squares where land[s] is 1; every square when None), of those
    in among (None: all); 0: none. Water doesn't count: a sea the zone's cliffs cut off (the
    Blasted Lands', Teldrassil's) can be bigger than the zone's own ground."""
    sizes = collections.Counter(lab if land is None else (a for a, k in zip(lab, land) if k))
    sizes.pop(0, None)
    if among is not None:
        sizes = {a: n for a, n in sizes.items() if a in among}
    return max(sizes, key=sizes.get) if sizes else 0


def main_areas(lab, links, land=None, spots=()):
    """The zone's main ground: the areas links join into one group (lifts, walk links), the group
    most of the zone's spawn spots stand on (spots: squares of its creatures and objects, from
    forever-db); without spots, the group of the area with the most land. A zone's map box can
    hold more of a neighbour's ground than its own (Felwood's holds Darkshore and its sea, behind
    the mountains), so the biggest ground isn't always the zone's. -> set of labels"""
    uf = _UF()
    for a, b in links:
        if a and b:
            uf.union(a, b)
    votes = collections.Counter(uf.find(lab[s]) for s in spots if lab[s])
    if votes:
        top = votes.most_common(1)[0][0]
    else:
        top = biggest(lab, land)
        if not top:
            return set()
        top = uf.find(top)
    return {a for a in set(lab) if a and uf.find(a) == top}


def main_label(lab, nc, links, land=None, spots=()):
    """The area that names a zone's main ground in its grid (zone["main"]): of the group
    main_areas finds, the area with the most land. links: [[r1, c1, r2, c2, kind]]."""
    pairs = [(lab[l[0] * nc + l[1]], lab[l[2] * nc + l[3]]) for l in links]
    return biggest(lab, land, among=main_areas(lab, pairs, land, spots))


def walk_grid(surf, floors, lifts=None, min_area=MIN_AREA, stats=None, debug=None, spots=()):
    """One zone's walk grid with the models' floors (rule "flood5", researched 6 Dec).
    surf: Surface; floors: {square: [heights]} (rasterise); lifts(area) -> lift links
    [[r1, c1, r2, c2, kind]] for an area lookup area(r, c) (forever-db's lifts; None: none);
    spots: squares of the zone's spawn spots (main_areas).
    1. The terrain alone: its areas (as before) and the zone's main ground (main_areas: where its
       spawn spots stand, with what lifts join to it).
    2. A flood from the main ground (other ground later) claims each square for the first of its
       levels it reaches over joined neighbours; ground under a floor is entered last, so a floor
       you can walk onto shows over the ground or water under it (a dock, a bridge), and the ground
       shows over a floor under it (a tunnel under a hill). Squares it never reaches show their ground
       (none: their lowest floor). A cave the flood never got into counts as reached when levels
       not shown (its mouth under a hillside the flood claimed) join it to ground the flood reached.
    3. Neighbouring shown levels that don't join: the ground square is cut, not the floor (unless
       the floor wasn't reached: a cave nothing leads into gives way to the ground at its edge);
       of two floors, the one on the wider side, then the one reached later.
    4. Areas over what shows. Levels not shown that join two areas become walk links (shortest first,
       only areas not joined yet, both at least MIN_END squares); groups under min_area go.
    -> (labels array (r * cols + c), links [[r1, c1, r2, c2, kind]])"""
    nr, nc = surf.rows, surf.cols
    total = nr * nc
    walk = surf.walk

    def area_of(lab):
        return lambda r, c: lab[r * nc + c] if 0 <= r < nr and 0 <= c < nc else 0

    def ends_of(links, lab):
        return [(area_of(lab)(l[0], l[1]), area_of(lab)(l[2], l[3])) for l in links]

    # 1. the terrain alone
    lab0 = label(nr, nc, walk, min_area)
    land = surf.kind.translate(LAND)
    main = main_areas(lab0, ends_of(lifts(area_of(lab0)) if lifts else [], lab0), land, spots)
    # 2. levels and the flood
    lv = {s: square_levels(surf.at(s), zs) for s, zs in floors.items()}

    def levels(s):
        L = lv.get(s)
        if L is None:
            return ((surf.lo[s], surf.hi[s], True, False),) if walk[s] else ()
        return L

    def under(s, j):  # ground (or water) with a floor above it
        L = lv.get(s)
        if L is None or not L[j][2]:
            return False
        return any(m[3] and not m[2] and m[0] > L[j][1] for m in L)

    def near(s):
        r, c = divmod(s, nc)
        return [q for q, ok in ((s - nc, r > 0), (s + nc, r + 1 < nr), (s - 1, c > 0), (s + 1, c + 1 < nc)) if ok]

    shown = array("H", bytes(2 * total))  # the level shown in each square, + 1 (0: not claimed yet)
    cost = {}                 # what claiming it cost, for squares with floors
    heap = []

    def expand(g, s, i):
        a = levels(s)[i]
        for q in near(s):
            if not shown[q]:
                for j, b in enumerate(levels(q)):
                    if joined(a, b):
                        heapq.heappush(heap, (g + 1 + (HIDE_COST if under(q, j) else 0), q, j))

    def edge(s):
        return s < nc or s >= total - nc or s % nc in (0, nc - 1)
    other = []  # ground away from the main ground: [(square, level)]
    for s, a in enumerate(lab0):
        if a and s not in lv:
            if a in main:
                shown[s] = 1
            else:
                other.append((s, 0))
    for s, L in lv.items():
        t = next((i for i, l in enumerate(L) if l[2]), None)
        if t is not None and lab0[s] and (not under(s, t) or edge(s)):
            if lab0[s] in main:
                shown[s], cost[s] = t + 1, 0
            else:
                other.append((s, t))

    front = sorted({q for s in lv for q in [s] + near(s)})  # (only ground here can reach a floor)

    def run(limit):
        while heap and heap[0][0] < limit:
            g, s, i = heapq.heappop(heap)
            if shown[s]:
                continue
            shown[s] = i + 1
            if s in lv:
                cost[s] = g
            expand(g, s, i)
    for s in front:  # the main ground in and next to squares with floors starts the flood
        if shown[s]:
            expand(0, s, shown[s] - 1)
    run(OTHER_COST)
    had = {s for s in front if shown[s]}
    for s, t in other:  # then the other ground the flood hasn't reached
        if not shown[s]:
            shown[s] = t + 1
            if s in lv:
                cost[s] = OTHER_COST
    for s in front:
        if shown[s] and s not in had:
            expand(OTHER_COST, s, shown[s] - 1)
    run(math.inf)
    for s, L in lv.items():  # never reached (a roof): its ground, else its lowest floor
        if not shown[s]:
            shown[s] = next((i for i, l in enumerate(L) if l[2]), 0) + 1
            cost[s] = UNREACHED

    # a cave whose way in lies under ground the flood claimed for that ground (a cave mouth under a
    # hillside): the flood never got in, but levels it doesn't show join the cave to ground it
    # reached, so the cave is entered after all
    def reached(q):
        return shown[q] and cost.get(q, 0) < UNREACHED
    seen, entered = set(), 0
    for s0 in [s for s in lv if cost[s] >= UNREACHED]:
        if (s0, shown[s0] - 1) in seen:
            continue
        seen.add((s0, shown[s0] - 1))
        stack, squares, joins = [(s0, shown[s0] - 1)], [], False
        while stack:  # the levels nothing shows or the flood never reached, joined to this one
            s, i = stack.pop()
            if i == shown[s] - 1:
                squares.append(s)
            a = levels(s)[i]
            for q in near(s):
                for j, b in enumerate(levels(q)):
                    if not joined(a, b):
                        continue
                    if j == shown[q] - 1 and reached(q):
                        joins = True
                    elif q in lv and (q, j) not in seen and (j != shown[q] - 1 or cost[q] >= UNREACHED):
                        seen.add((q, j))
                        stack.append((q, j))
        if joins:
            for s in squares:
                cost[s] = ENTERED
            entered += len(squares)

    def top(s):  # the level a square shows (None: nothing to stand on)
        L = levels(s)
        return L[shown[s] - 1 if shown[s] else 0] if L else None

    # 3. seams: neighbouring shown levels that don't join
    def width(s):
        r, c = divmod(s, nc)
        a, n = top(s), 0
        for dr in (-2, -1, 0, 1, 2):
            for dc in (-2, -1, 0, 1, 2):
                if (dr or dc) and 0 <= r + dr < nr and 0 <= c + dc < nc:
                    b = top(s + dr * nc + dc)
                    if b and joined(a, b):
                        n += 1
        return n
    pairs = set()
    for s, L in lv.items():
        if not L[shown[s] - 1][2]:  # a floor shows here
            r, c = divmod(s, nc)
            for q, d, ok in ((s - nc, 0, r > 0), (s + nc, 0, r + 1 < nr), (s - 1, 1, c > 0), (s + 1, 1, c + 1 < nc)):
                if ok and top(q) and not joined(top(s), top(q)):
                    pairs.add((min(s, q), d, max(s, q)))
    seams = set()
    for p, _d, q in sorted(pairs):
        if p in seams or q in seams:
            continue
        fp, fq = not top(p)[2], not top(q)[2]
        if fp != fq:
            f, g = (p, q) if fp else (q, p)
            seams.add(f if cost.get(f, 0) >= UNREACHED else g)  # a floor the flood never reached gives way
        else:
            seams.add(p if (width(p), cost.get(p, 0)) > (width(q), cost.get(q, 0)) else q)
    # 4. areas over what shows, walk links over what doesn't
    ok = bytearray(walk)
    for s in lv:
        ok[s] = 1
    for s in seams:
        ok[s] = 0
    lab = label(nr, nc, ok, 1)
    hidden = {}  # square: [levels not shown]
    for s, L in lv.items():
        hid = [i for i in range(len(L)) if s in seams or i != shown[s] - 1]
        if hid:
            hidden[s] = hid
    for s in seams:
        if s not in lv:
            hidden[s] = [0]
    uf = _UF()
    for s, hid in hidden.items():
        for i in hid:
            uf.find((s, i))
            for q in near(s):
                if q > s and q in hidden:
                    for j in hidden[q]:
                        if joined(levels(s)[i], levels(q)[j]):
                            uf.union((s, i), (q, j))
    ends = collections.defaultdict(lambda: collections.defaultdict(set))  # group: area: squares
    for s, hid in hidden.items():
        for i in hid:
            g = uf.find((s, i))
            for q in near(s):
                if lab[q] and joined(levels(s)[i], top(q)):
                    ends[g][lab[q]].add(q)
    cands = []
    for by_area in ends.values():
        areas = sorted(by_area)
        for x in range(len(areas)):
            for y in range(x + 1, len(areas)):
                p, q = _closest(by_area[areas[x]], by_area[areas[y]], nc)
                cands.append([p // nc, p % nc, q // nc, q % nc, "walk"])
    walks = pick_links(lab, nc, cands)
    lab, walks = drop_small(lab, nc, walks, min_area)
    links = (lifts(area_of(lab)) if lifts else []) + walks
    if stats is not None:
        main_new = main_areas(lab, ends_of(links, lab), land, spots)
        lost = [s for s, a in enumerate(lab0) if a in main and lab[s] not in main_new]
        before = sum(1 for a in lab0 if a in main)
        stats.update({
            "floor_squares": len(lv), "levels": sum(len(L) for L in lv.values()),
            "floors_shown": sum(1 for s, L in lv.items() if lab[s] and not L[shown[s] - 1][2]),
            "seams": len(seams), "walk_links": len(walks), "lift_links": len(links) - len(walks),
            "main_before": before, "main_after": sum(1 for a in lab if a in main_new),
            "main_lost": len(lost), "main_lost_ground": sum(1 for s in lost if surf.kind[s] != WATER),
            # none of it is left: the links joined other areas into a group more spawn spots stand on
            "main_moved": before > 0 and len(lost) == before, "cave_squares_entered": entered})
    if debug is not None:  # (for looking into a zone: what each square shows and why)
        debug.update(levels=lv, shown=shown, cost=cost, seams=seams, before=lab0, main=main)
    return lab, links


def _closest(a, b, nc):
    """The closest pair of squares (p in a, q in b)."""
    if len(a) > len(b):
        q, p = _closest(b, a, nc)
        return p, q
    pts = [(q // nc, q % nc, q) for q in b]
    best = None
    for p in sorted(a):
        r, c = divmod(p, nc)
        for r2, c2, q in pts:
            d = (r - r2) ** 2 + (c - c2) ** 2
            if best is None or d < best[0]:
                best = (d, p, q)
    return best[1], best[2]


def pick_links(lab, nc, candidates, min_end=MIN_END):
    """The walk links worth keeping: shortest first, only those joining areas not joined yet, both
    areas at least min_end squares."""
    sizes = collections.Counter(lab)
    uf = _UF()
    out = []
    for l in sorted(candidates, key=lambda l: ((l[0] - l[2]) ** 2 + (l[1] - l[3]) ** 2, l[:4])):
        a, b = lab[l[0] * nc + l[1]], lab[l[2] * nc + l[3]]
        if not a or not b or sizes[a] < min_end or sizes[b] < min_end or uf.find(a) == uf.find(b):
            continue
        uf.union(a, b)
        out.append(l)
    return out


def drop_small(lab, nc, links, min_area=MIN_AREA):
    """Areas links join count together: groups smaller than min_area go (and their links).
    -> (labels renumbered 1..n in reading order, links kept)"""
    sizes = collections.Counter(lab)
    sizes.pop(0, None)
    uf = _UF()
    for l in links:
        a, b = lab[l[0] * nc + l[1]], lab[l[2] * nc + l[3]]
        if a and b:
            uf.union(a, b)
    group = collections.Counter()
    for a, n in sizes.items():
        group[uf.find(a)] += n
    keep = sorted(a for a in sizes if group[uf.find(a)] >= min_area)  # labels run in reading order
    new = {a: k + 1 for k, a in enumerate(keep)}
    out = array("i", (new.get(v, 0) for v in lab))
    return out, [l for l in links if out[l[0] * nc + l[1]] and out[l[2] * nc + l[3]]]


# ---- paths over the squares (the addon does the same in Lua) ------------------------------

LIFT_COST = 60  # squares (about 250 yards): waiting for and riding a lift


def link_cost(link):
    """A link's cost in squares: a walk link (a bridge, tunnel or dock over other ground) its
    length (8 directions), a lift LIFT_COST."""
    if len(link) > 4 and link[4] == "walk":
        dr, dc = abs(link[0] - link[2]), abs(link[1] - link[3])
        return max(dr, dc) + (math.sqrt(2) - 1) * min(dr, dc)
    return LIFT_COST


def find_path(labels, start, goal, limit=400000, links=None):
    """A* over walkable squares ((row, col) -> (row, col)), 8 directions, no cutting corners,
    riding lifts and walking walk links (links: [[r1, c1, r2, c2, kind]]). If the goal's area
    can't be reached on foot or by lift, heads for the nearest square you can reach instead.
    -> (corners [(row, col)], reached, rides {corner index: True}) or None."""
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
        kind = "walk" if len(l) > 4 and l[4] == "walk" else "lift"
        jumps.setdefault(a1, []).append((a2, link_cost(l), kind))
        jumps.setdefault(a2, []).append((a1, link_cost(l), kind))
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
    came, rode = {}, {}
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
                rode.pop((r2, c2), None)  # reached on foot after all
                heapq.heappush(heap, (ng + hfun(r2, c2), ng, (r2, c2)))
        for other, cost, kind in jumps.get(cur, ()):  # a lift: ride it to the other end (a walk link: walk it)
            ng = g + cost
            if ng < best.get(other, math.inf):
                best[other] = ng
                came[other] = cur
                rode[other] = kind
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


def simplify(labels, path, rode=None):
    """Keep only the corners: from each corner, go straight as far as the ground allows; a lift
    ride or a walk link is its own segment (rode: {square reached by one: "lift" or "walk"}).
    -> (corners, rides {index of the corner where a lift ride starts: True})"""
    rode = rode or {}
    out, rides = [path[0]], {}
    anchor = path[0]
    prev = path[0]
    for p in path[1:]:
        if p in rode:
            if prev != anchor:
                out.append(prev)        # walk to the lift
            if rode[p] != "walk":
                rides[len(out) - 1] = True
            out.append(p)               # ride it (or walk the link)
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
    """{(row, col): (root ADT file id, obj0 file id)} of a map (wdt_tiles), read once per build."""
    key = f"wdt:v2:{cont}:{version}"  # (v2: with the obj0 ids)
    have = db.kv_get(key)
    if have:
        return {tuple(int(v) for v in k.split(",")): tuple(f) for k, f in have.items()}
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
        grid = adt_walkable(fetch_file(base, tiles[(r, c)][0], version))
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
    Areas joined by a link (a lift, a bridge object, a walk link) count as one group: reachable
    from each other."""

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
        """The zone's main ground: the area the build named (zone["main"]: where the zone's spawn
        spots stand, main_areas; in grids without it, the biggest area), with everything linked
        to it."""
        if self._main is None:
            if self.z.get("main"):
                self._main = self.group(int(self.z["main"]))
            else:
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

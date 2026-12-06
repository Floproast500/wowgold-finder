"""Build the walkable ground of every zone once, to ship with the app (wowgold/terrain_grids.json.gz),
so nobody has to download the game's terrain themselves.

    python3 tools/build_terrain.py --fdb forever.json.gz --cache DIR [--workers 3] [--zones 1434,1441]

--fdb    forever-db's forever.json.gz (zone bounds, lifts, spawn spots; downloaded if not given)
--cache  folder for what's been read of the client's files, per build: each tile's terrain and
         model placements, each model's collision faces. Reruns only fetch what's missing.
--zones  rebuild only these zone maps (the rest stay as the bundle has them)

Each zone: the terrain's walkable squares, plus the floors of the models placed on it (bridges,
tunnels, docks: terrain.walk_grid), plus lift links from forever-db's lift objects, and its main
ground (where forever-db's creatures and objects in the zone spawn: terrain.main_areas). The capitals
aren't built (their streets are buildings), and models' floors inside a capital's box are left out
of the zones around it: surface cities only go in after a check in game.
The first full build fetches about 1.1 GB (about 6,900 files, about 1.5 hours at a polite pace).
"""
import argparse
import collections
import concurrent.futures as cf
import gzip
import json
import struct
import sys
import threading
import time
import zlib
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wowgold import config, foreverdb, terrain  # noqa: E402

CITIES = {1453, 1454, 1455, 1456, 1457, 1458}  # capitals: streets and halls are buildings, not terrain
LIFT_WORDS = ("elevator", "the great lift", "bridge to ")  # game objects that join ground areas
LINK_REACH = {"lift": 8, "bridge": 14}  # squares around the object to look for the areas it joins
OUT = ROOT / "wowgold" / terrain.BUNDLE_NAME
PAUSE = 0.4  # seconds after each file, per worker: wago.tools is a free community service
WARN_LOST = 0.01  # warn when more than this share of a zone's main ground is lost
WARN_SPOTS = 0.5  # warn when less than this share of a zone's spawn spots stand on its main ground


def zones_from(fdb_raw):
    t = foreverdb.tables(fdb_raw, names=("umap",), optional=("umaa",))
    names = {int(k): v[0] for k, v in t["umap"].items() if k.isdigit()}
    kinds = {int(k): v[2] for k, v in t["umap"].items() if k.isdigit() and len(v) > 2}
    out, seen = [], set()
    for v in t["umaa"].values():
        ui, cont = v[0], v[1]
        bounds = (v[7], v[8], v[10], v[11])
        # the two continents, and zones on WoW: Forever's own maps (Zephras Isle); not dungeons
        if (cont not in (0, 1) and kinds.get(ui) != 3) or ui in CITIES or ui in seen or (cont, bounds) in seen:
            continue  # (a second map id with the same ground: Zephras Isle has two)
        seen |= {ui, (cont, bounds)}
        if bounds[2] - bounds[0] > terrain.MAX_ZONE_YARDS or bounds[3] - bounds[1] > terrain.MAX_ZONE_YARDS:
            continue
        out.append((ui, names.get(ui, str(ui)), cont, bounds))
    return out


def city_boxes(fdb_raw):
    """[(cont, min_x, min_y, max_x, max_y)] of the capitals."""
    t = foreverdb.tables(fdb_raw, names=(), optional=("umaa",))
    return [(v[1], v[7], v[8], v[10], v[11]) for v in t["umaa"].values() if v[0] in CITIES]


def lift_spots(raw):
    """Where forever-db has lift and bridge objects: ([(name, map, x, y)], umaa {map: row})."""
    t = foreverdb.tables(raw, names=("obj", "spz"), optional=("umaa",))
    umaa = {v[0]: v for v in t["umaa"].values()}
    lifts = []
    for oid, v in t["obj"].items():
        name = (v[0] if v and isinstance(v[0], str) else "")
        if any(w in name.lower() for w in LIFT_WORDS):
            for ui, coords in (t["spz"].get("o" + oid) or {}).items():
                if ui.isdigit():
                    lifts += [(name, int(ui), coords[k], coords[k + 1]) for k in range(0, len(coords) - 1, 2)]
    return lifts, umaa


def links_for(area, bounds, lifts, umaa):
    """[[r1, c1, r2, c2, kind]]: squares of different walkable areas a lift (or bridge object)
    joins: the nearest square of each area around it. area(r, c) -> the area of a square (0: none)."""
    min_x, min_y, max_x, max_y = bounds
    out = []
    for name, ui, mx, my in lifts:
        m = umaa.get(ui)
        if not m:
            continue
        x = m[10] - my / 1000 * (m[10] - m[7])  # that map's point -> world
        y = m[11] - mx / 1000 * (m[11] - m[8])
        if not (min_x <= x <= max_x and min_y <= y <= max_y):
            continue
        r0, c0 = int((max_x - x) / terrain.Q), int((max_y - y) / terrain.Q)
        kind = "bridge" if "bridge" in name.lower() else "lift"
        found = {}
        reach = LINK_REACH[kind]
        for d in range(reach + 1):
            for r in range(r0 - d, r0 + d + 1):
                cs = range(c0 - d, c0 + d + 1) if r in (r0 - d, r0 + d) else (c0 - d, c0 + d)
                for c in cs:
                    a = area(r, c)
                    if a and a not in found:
                        found[a] = (r, c)
        squares = list(found.values())
        for i in range(len(squares)):
            for j in range(i + 1, len(squares)):
                out.append([*squares[i], *squares[j], kind])
    return out


def add_links(bundle, raw):
    """(Re)join the areas lifts and bridge objects connect (Freewind Post, the Great Lift, Thunder
    Bluff) in a built bundle, keeping its walk links."""
    lifts, umaa = lift_spots(raw)
    total = 0
    for ui, zone in bundle["zones"].items():
        g = terrain.Ground(zone)
        walks = [l for l in zone.get("links") or [] if len(l) > 4 and l[4] == "walk"]
        zone["links"] = links_for(g.area, zone["bounds"], lifts, umaa) + walks
        total += len(zone["links"]) - len(walks)
        if len(zone["links"]) > len(walks):
            print(f"  {zone.get('name', ui)}: {len(zone['links']) - len(walks)} lift/bridge links", flush=True)
    print(f"{total} links from {len(lifts)} lift and bridge spots", flush=True)
    bundle["made"] = int(time.time())  # a new stamp: the app rewrites the addon's file


# ---- what's been read of the client's files (the cache) -------------------------------------

def pack_tile(surf, placements):
    walk, lo, hi, kind = surf
    return zlib.compress(b"WGT2" + bytes(walk) + bytes(kind) + lo.tobytes() + hi.tobytes()
                         + json.dumps(placements, separators=(",", ":")).encode(), 6)


def unpack_tile(blob):
    """-> ((walk, lo, hi, kind) as adt_surfaces, placements [(uid, fdid, pos, rot, scale, extents)])"""
    b = zlib.decompress(blob)
    if b[:4] != b"WGT2":
        raise ValueError("not a tile")
    n = 128 * 128
    walk, kind = bytearray(b[4:4 + n]), bytearray(b[4 + n:4 + 2 * n])
    lo, hi = array("f"), array("f")
    lo.frombytes(b[4 + 2 * n:4 + 6 * n])
    hi.frombytes(b[4 + 6 * n:4 + 10 * n])
    return (walk, lo, hi, kind), json.loads(b[4 + 10 * n:])


def pack_mesh(mesh):
    verts, tris = mesh
    return zlib.compress(b"WGW1" + struct.pack("<2I", len(verts), len(tris)) + verts.tobytes() + tris.tobytes(), 6)


def unpack_mesh(blob):
    b = zlib.decompress(blob)
    if b[:4] != b"WGW1":
        raise ValueError("not a model")
    nv, nt = struct.unpack_from("<2I", b, 4)
    verts, tris = array("f"), array("I")
    verts.frombytes(b[12:12 + 4 * nv])
    tris.frombytes(b[12 + 4 * nv:12 + 4 * nv + 4 * nt])
    return verts, tris


def world_box(extents):
    """A placement's extents (MODF, the files' own coordinates) -> (min_x, min_y, max_x, max_y) in the world."""
    lx, _ly, lz, hx, _hy, hz = extents
    return terrain.MID - hz, terrain.MID - hx, terrain.MID - lz, terrain.MID - lx


def inside(box, outer):
    return outer[0] <= box[0] and outer[1] <= box[1] and box[2] <= outer[2] and box[3] <= outer[3]


def overlaps(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


class Fetcher:
    """Client files from wago.tools, one per worker at a time, a pause after each."""

    def __init__(self, base, version):
        self.base, self.version = base, version
        self.lock = threading.Lock()
        self.bytes = 0
        self.files = 0

    def get(self, fdid):
        for attempt in range(4):
            try:
                data = terrain._get(f"{self.base}/api/casc/{int(fdid)}?version={self.version}", timeout=120)
                time.sleep(PAUSE)
                with self.lock:
                    self.bytes += len(data)
                    self.files += 1
                return data
            except Exception:  # noqa: BLE001 - retried, then the job fails (a rerun tries again)
                if attempt == 3:
                    raise
                time.sleep(3 * (attempt + 1))


def write(path, blob):
    tmp = path.with_suffix(".part")
    tmp.write_bytes(blob)
    tmp.replace(path)


def run_jobs(workers, fn, jobs, what):
    t0, done, failed = time.time(), 0, 0
    with cf.ThreadPoolExecutor(workers) as ex:
        futures = [ex.submit(fn, j) for j in jobs]
        for f in cf.as_completed(futures):
            done += 1
            try:
                f.result()
            except Exception as e:  # noqa: BLE001 - reported; a rerun fetches it again
                failed += 1
                print(f"  {what} failed: {e}", flush=True)
            if done % 50 == 0 or done == len(jobs):
                print(f"  {done}/{len(jobs)} {what}, {time.time() - t0:.0f}s", flush=True)
    return failed


# ---- one zone --------------------------------------------------------------------------------

def zone_floors(bounds, cont, placements, mesh_of, cities):
    """The models' floors over a zone's squares, none inside a capital's box -> {square: [heights]}."""
    min_x, min_y, max_x, max_y = bounds
    rows, cols = terrain.zone_box(bounds)
    floors = {}
    for _uid, fdid, pos, rot, scale, ext in placements:
        if not overlaps(world_box(ext), bounds):
            continue
        mesh = mesh_of(fdid)
        if mesh:
            terrain.rasterise(terrain.placed_floors(mesh, pos, rot, scale), max_x, max_y, rows, cols, floors)
    boxes = [b[1:] for b in cities if b[0] == cont and overlaps(b[1:], bounds)]
    if boxes:
        for s in list(floors):
            r, c = divmod(s, cols)
            x, y = max_x - (r + 0.5) * terrain.Q, max_y - (c + 0.5) * terrain.Q
            if any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes):
                del floors[s]
    return floors


def spawn_spots(fdb_raw):
    """{zone map: [(x, y) map permille]}: where forever-db's creatures and objects spawn."""
    t = foreverdb.tables(fdb_raw, names=("spz",))
    out = {}
    for key, per in t["spz"].items():
        if key[:1] in ("c", "o") and isinstance(per, dict):
            for ui, co in per.items():
                if isinstance(co, list):
                    out.setdefault(str(ui), []).extend(zip(co[0::2], co[1::2]))
    return out


def build_zone(name, cont, bounds, tile_of, mesh_of, cities, lifts, umaa, spots=()):
    """-> the zone's bundle entry (rows, cols, data, links, main: the area that names its main
    ground) and its stats. spots: the zone's spawn spots [(x, y) map permille] (spawn_spots)."""
    t0 = time.time()
    min_x, min_y, max_x, max_y = bounds
    tiles = [t for t in terrain.tiles_for(bounds) if tile_of(cont, *t)]
    surf = terrain.zone_surface(bounds, lambda r, c: (tile_of(cont, r, c) or (None,))[0])
    placements = {}
    for t in tiles:
        for p in tile_of(cont, *t)[1]:
            placements.setdefault(p[0], p)
    floors = zone_floors(bounds, cont, list(placements.values()), mesh_of, cities)
    nr, nc = surf.rows, surf.cols
    squares = []  # (as terrain.Ground.square_of_map)
    for x, y in spots:
        r, c = int(y / 1000 * (max_x - min_x) / terrain.Q), int(x / 1000 * (max_y - min_y) / terrain.Q)
        if 0 <= r < nr and 0 <= c < nc:
            squares.append(r * nc + c)
    stats = {"placements": len(placements)}
    labels, links = terrain.walk_grid(surf, floors, lambda area: links_for(area, bounds, lifts, umaa), stats=stats,
                                      spots=squares)
    data = terrain.encode([labels[r * nc:(r + 1) * nc] for r in range(nr)])
    land = surf.kind.translate(terrain.LAND)
    main = terrain.main_label(labels, nc, links, land, squares)
    group = terrain.main_areas(labels, [(labels[l[0] * nc + l[1]], labels[l[2] * nc + l[3]]) for l in links], land, squares)
    stats["spots"], stats["main_spots"] = len(squares), sum(1 for s in squares if labels[s] in group)
    stats["secs"] = round(time.time() - t0, 1)
    return {"name": name, "cont": str(cont), "bounds": [round(v, 2) for v in bounds],
            "rows": nr, "cols": nc, "data": data, "links": links, "main": main}, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fdb")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--zones", help="only these zone maps (comma-separated); the rest stay as the bundle has them")
    ap.add_argument("--links-only", action="store_true", help="only (re)add lift links to the existing bundle")
    args = ap.parse_args()
    raw = Path(args.fdb).read_bytes() if args.fdb else foreverdb.download()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    if args.links_only:
        bundle = json.loads(gzip.decompress(OUT.read_bytes()))
        add_links(bundle, raw)
        OUT.write_bytes(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), 9))
        print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")
        return
    zones = zones_from(raw)
    if args.zones:
        want = {int(z) for z in args.zones.split(",")}
        zones = [z for z in zones if z[0] in want]
    cities = city_boxes(raw)
    lifts, umaa = lift_spots(raw)
    base, product = config.WAGO_BASE, config.WAGO_PRODUCT
    version = terrain._version(base, product)
    print(f"build {version}: {len(zones)} zones", flush=True)
    cache = Path(args.cache) / version
    (cache / "tiles").mkdir(parents=True, exist_ok=True)
    (cache / "wmo").mkdir(parents=True, exist_ok=True)

    class Mem:  # just enough of the app's DB for terrain._wdt
        def __init__(self):
            self.kv = {}

        def kv_get(self, k):
            return self.kv.get(k)

        def kv_set(self, k, v):
            self.kv[k] = v
    mem = Mem()
    wdts = {c: terrain._wdt(mem, base, version, c) for c in sorted({z[2] for z in zones})}
    fetch = Fetcher(base, version)

    def tile_file(c, r, col):
        return cache / "tiles" / f"c{c}_{r}_{col}.bin"

    def wmo_file(fdid):
        return cache / "wmo" / f"w{fdid}.bin"

    # 1. each tile: its terrain and its model placements
    def get_tile(job):
        c, r, col = job
        root, obj0 = wdts[c][(r, col)]
        surf = terrain.adt_surfaces(fetch.get(root))
        placements = terrain.obj0_wmos(fetch.get(obj0)) if obj0 else []
        write(tile_file(c, r, col), pack_tile(surf, placements))

    jobs = sorted({(c, r, col) for _ui, _n, c, b in zones for r, col in terrain.tiles_for(b) if (r, col) in wdts[c]})
    need = [j for j in jobs if not tile_file(*j).exists()]
    print(f"{len(jobs)} tiles, {len(jobs) - len(need)} already here", flush=True)
    t0 = time.time()
    failed = run_jobs(args.workers, get_tile, need, "tiles")

    tile_cache = {}

    def tile_of(c, r, col):
        key = (c, r, col)
        if key not in tile_cache:
            f = tile_file(c, r, col)
            tile_cache[key] = unpack_tile(f.read_bytes()) if f.exists() else None
        return tile_cache[key]

    # 2. each model placed in a zone (not wholly inside a capital): the faces the game collides with
    want = set()
    for _ui, _n, c, b in zones:
        boxes = [x[1:] for x in cities if x[0] == c]
        for t in terrain.tiles_for(b):
            got = tile_of(c, *t)
            for _uid, fdid, _pos, _rot, _scale, ext in (got[1] if got else ()):
                box = world_box(ext)
                if overlaps(box, b) and not any(inside(box, x) for x in boxes):
                    want.add(fdid)
        tile_cache.clear()

    def get_wmo(fdid):
        groups = [terrain.wmo_group(fetch.get(g)) for g in terrain.wmo_root(fetch.get(fdid)) if g]
        write(wmo_file(fdid), pack_mesh(terrain.wmo_mesh(groups)))

    need = sorted(f for f in want if not wmo_file(f).exists())
    print(f"{len(want)} models, {len(want) - len(need)} already here", flush=True)
    failed += run_jobs(args.workers, get_wmo, need, "models")
    print(f"fetched {fetch.files} files, {fetch.bytes / 1e6:.0f} MB in {time.time() - t0:.0f}s", flush=True)
    if failed:
        print(f"{failed} files failed: run again to fetch them (the rest is cached)", flush=True)
        sys.exit(1)

    meshes = collections.OrderedDict()

    def mesh_of(fdid):
        if fdid not in meshes:
            f = wmo_file(fdid)
            meshes[fdid] = unpack_mesh(f.read_bytes()) if f.exists() else None
            if len(meshes) > 400:
                meshes.popitem(last=False)
        return meshes[fdid]

    # 3. each zone's walk grid
    bundle = {"q": terrain.Q, "build": version, "made": int(time.time()), "zones": {}}
    if args.zones and OUT.exists():
        bundle["zones"] = json.loads(gzip.decompress(OUT.read_bytes()))["zones"]
    spots = spawn_spots(raw)
    for ui, name, c, bounds in zones:
        z, st = build_zone(name, c, bounds, tile_of, mesh_of, cities, lifts, umaa, spots.get(str(ui), ()))
        tile_cache.clear()
        bundle["zones"][str(ui)] = z
        lost = st["main_lost_ground"] / max(1, st["main_before"])
        print(f"  {name}: {z['rows']}x{z['cols']}, {sum(len(x) for x in z['data']) // 1024} KB, "
              f"{st['placements']} models, {st['floor_squares']} squares with floors ({st['floors_shown']} shown, "
              f"{st['cave_squares_entered']} in caves entered under the ground), "
              f"{st['seams']} cut, {st['walk_links']} walk links, {st['lift_links']} lift links, "
              f"main ground {st['main_before']} -> {st['main_after']} (lost {st['main_lost']}, "
              f"{st['main_lost_ground']} not water), spawn spots on it {st['main_spots']} of {st['spots']}, "
              f"{st['secs']}s", flush=True)
        if st["main_moved"]:
            print(f"  {name}: the walkways join areas more spawn spots stand on: that's its main ground now, "
                  f"not the terrain's ({st['main_before']} squares)", flush=True)
        elif lost > WARN_LOST:
            print(f"  WARNING {name}: {lost:.1%} of the main ground (not water) is lost", flush=True)
        if st["main_spots"] < WARN_SPOTS * st["spots"]:
            print(f"  WARNING {name}: only {st['main_spots']} of its {st['spots']} spawn spots are on its main ground",
                  flush=True)
    OUT.write_bytes(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), 9))
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)", flush=True)


if __name__ == "__main__":
    main()

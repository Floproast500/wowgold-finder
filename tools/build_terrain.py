"""Build the walkable ground of every zone once, to ship with the app (wowgold/terrain_grids.json.gz),
so nobody has to download the game's terrain themselves.

    python3 tools/build_terrain.py --fdb forever.json.gz --cache DIR [--db data/wowgold.db] [--workers 3]

--fdb    forever-db's forever.json.gz (zone bounds; downloaded if not given)
--cache  folder for the per-tile walk grids (a few KB each; reruns only fetch what's missing)
--db     an app database to reuse already-read tiles from (opened read-only)
"""
import argparse
import concurrent.futures as cf
import gzip
import json
import sqlite3
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wowgold import config, foreverdb, terrain  # noqa: E402

CITIES = {1453, 1454, 1455, 1456, 1457, 1458}  # capitals: streets and halls are buildings, not terrain
LIFT_WORDS = ("elevator", "the great lift", "bridge to ")  # game objects that join ground areas
LINK_REACH = {"lift": 8, "bridge": 14}  # squares around the object to look for the areas it joins
OUT = ROOT / "wowgold" / terrain.BUNDLE_NAME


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


def links_for(zone, lifts, umaa):
    """[[r1, c1, r2, c2, kind]]: squares of different walkable areas a lift (or bridge object)
    joins: the nearest square of each area around it."""
    g = terrain.Ground(zone)
    min_x, min_y, max_x, max_y = zone["bounds"]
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
                    a = g.area(r, c)
                    if a and a not in found:
                        found[a] = (r, c)
        squares = list(found.values())
        for i in range(len(squares)):
            for j in range(i + 1, len(squares)):
                out.append([*squares[i], *squares[j], kind])
    return out


def add_links(bundle, raw):
    """Join the areas lifts and bridge objects connect (Freewind Post, the Great Lift, Thunder Bluff)."""
    t = foreverdb.tables(raw, names=("obj", "spz"), optional=("umaa",))
    umaa = {v[0]: v for v in t["umaa"].values()}
    lifts = []
    for oid, v in t["obj"].items():
        name = (v[0] if v and isinstance(v[0], str) else "")
        if any(w in name.lower() for w in LIFT_WORDS):
            for ui, coords in (t["spz"].get("o" + oid) or {}).items():
                if ui.isdigit():
                    lifts += [(name, int(ui), coords[k], coords[k + 1]) for k in range(0, len(coords) - 1, 2)]
    total = 0
    for ui, zone in bundle["zones"].items():
        zone["links"] = links_for(zone, lifts, umaa)
        total += len(zone["links"])
        if zone["links"]:
            print(f"  {zone.get('name', ui)}: {len(zone['links'])} lift/bridge links", flush=True)
    print(f"{total} links from {len(lifts)} lift and bridge spots", flush=True)
    bundle["made"] = int(time.time())  # a new stamp: the app rewrites the addon's file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fdb")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--db")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--links-only", action="store_true", help="only (re)add lift links to the existing bundle")
    args = ap.parse_args()
    if args.links_only:
        raw = Path(args.fdb).read_bytes() if args.fdb else foreverdb.download()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        bundle = json.loads(gzip.decompress(OUT.read_bytes()))
        add_links(bundle, raw)
        OUT.write_bytes(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), 9))
        print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")
        return
    cache = Path(args.cache)
    cache.mkdir(parents=True, exist_ok=True)
    raw = Path(args.fdb).read_bytes() if args.fdb else foreverdb.download()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    zones = zones_from(raw)
    base, product = config.WAGO_BASE, config.WAGO_PRODUCT
    version = terrain._version(base, product)
    print(f"build {version}: {len(zones)} zones", flush=True)

    class Mem:  # just enough of the app's DB for terrain._wdt
        def __init__(self):
            self.kv = {}

        def kv_get(self, k):
            return self.kv.get(k)

        def kv_set(self, k, v):
            self.kv[k] = v
    mem = Mem()
    wdts = {c: terrain._wdt(mem, base, version, c) for c in sorted({0, 1} | {z[2] for z in zones})}
    reuse = None
    if args.db:
        reuse = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)

    def tile_file(c, r, col):
        return cache / f"c{c}_{r}_{col}.bin"

    def fetch(job):
        c, r, col = job
        f = tile_file(c, r, col)
        if f.exists():
            return 0
        for attempt in range(4):
            try:
                data = terrain._get(f"{base}/api/casc/{int(wdts[c][(r, col)])}?version={version}", timeout=120)
                f.write_bytes(zlib.compress(bytes(terrain.adt_walkable(data)), 9))
                return len(data)
            except Exception as e:  # noqa: BLE001 - retried, then reported
                if attempt == 3:
                    print(f"  tile {c} {r},{col} failed: {e}", flush=True)
                    return -1
                time.sleep(3 * (attempt + 1))

    jobs = sorted({(c, r, col) for _ui, _n, c, b in zones for r, col in terrain.tiles_for(b) if (r, col) in wdts[c]})
    if reuse is not None:  # tiles the app read already (here, before the download threads start)
        for c, r, col, g in reuse.execute("SELECT cont, row, col, grid FROM terrain_tiles"):
            if not tile_file(c, r, col).exists():
                tile_file(c, r, col).write_bytes(g)
        reuse.close()
    print(f"{len(jobs)} tiles, {sum(1 for j in jobs if tile_file(*j).exists())} already here", flush=True)
    t0, done, got = time.time(), 0, 0
    with cf.ThreadPoolExecutor(args.workers) as ex:
        for n in ex.map(fetch, jobs):
            done += 1
            got += max(0, n)
            if done % 50 == 0:
                print(f"  {done}/{len(jobs)} tiles, {got / 1e6:.0f} MB downloaded, {time.time() - t0:.0f}s", flush=True)

    bundle = {"q": terrain.Q, "build": version, "made": int(time.time()), "zones": {}}
    for ui, name, c, bounds in zones:
        def grid(r, col, c=c):
            f = tile_file(c, r, col)
            return zlib.decompress(f.read_bytes()) if f.exists() else None
        rows = terrain.zone_walkable(bounds, grid)
        labels = terrain.components(rows)
        data = terrain.encode(labels)
        bundle["zones"][str(ui)] = {"name": name, "cont": str(c), "bounds": [round(v, 2) for v in bounds],
                                    "rows": len(rows), "cols": len(rows[0]) if rows else 0, "data": data}
        print(f"  {name}: {len(rows)}x{len(rows[0]) if rows else 0}, {sum(len(x) for x in data) // 1024} KB", flush=True)
    add_links(bundle, raw)
    OUT.write_bytes(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), 9))
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)", flush=True)


if __name__ == "__main__":
    main()

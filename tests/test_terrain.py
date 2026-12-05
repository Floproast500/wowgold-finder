"""Walkable ground from the game's terrain: reading tiles, the walk grid, paths around cliffs,
places you can't reach on foot, the download job, and the addon finding the same paths."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import json  # noqa: E402
import math  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

import terrain_fixture as tf  # noqa: E402
from wowgold import addon, terrain  # noqa: E402
from wowgold.db import DB  # noqa: E402

BOUNDS = (-terrain.TILE, -terrain.TILE, 0.0, 0.0)  # tile (32, 32)
HERE = Path(__file__).parent


def grid():
    g = terrain.adt_walkable(tf.adt())
    rows = terrain.zone_walkable(BOUNDS, lambda r, c: g if (r, c) == (32, 32) else None)
    return rows, terrain.components(rows)


def length(path):
    return sum(math.dist(path[k], path[k + 1]) for k in range(len(path) - 1))


class TerrainTest(unittest.TestCase):
    def test_walkable_squares(self):
        g = terrain.adt_walkable(tf.adt())
        self.assertEqual(g[20 * 128 + 20], 1)     # flat ground
        self.assertEqual(g[59 * 128 + 20], 0)     # the ridge's cliff
        self.assertEqual(g[63 * 128 + 20], 1)     # its flat top
        self.assertEqual(g[63 * 128 + 105], 1)    # the gap
        self.assertEqual(g[89 * 128 + 40], 0)     # the plateau's edge
        rows, labels = grid()
        self.assertEqual((len(rows), len(rows[0])), (128, 128))
        self.assertEqual(terrain.decode(terrain.encode(labels)), labels)
        floor, top, plateau = labels[20][20], labels[63][20], labels[100][40]
        self.assertTrue(floor and top and plateau)
        self.assertEqual(len({floor, top, plateau}), 3)  # three separate areas
        self.assertEqual(labels[110][20], floor)          # below the ridge: the same floor (via the gap)

    def test_paths(self):
        _rows, labels = grid()
        path, reached, _rides = terrain.find_path(labels, (20, 20), (110, 20))
        self.assertTrue(reached)
        # it crosses the ridge's rows only through the gap
        for a, b in zip(path, path[1:]):
            for k in range(101):
                r = a[0] + (b[0] - a[0]) * k / 100
                c = a[1] + (b[1] - a[1]) * k / 100
                if 59 <= r <= 67:
                    self.assertTrue(98 <= c <= 117, (a, b))
        self.assertGreater(length(path), 150)  # the long way round (straight would be 90)
        self.assertTrue(all(terrain.line_clear(labels, a, b) for a, b in zip(path, path[1:])))
        # onto the plateau: no way on foot, so as close as the ground allows
        path, reached, _rides = terrain.find_path(labels, (20, 20), (100, 40))
        self.assertFalse(reached)
        self.assertEqual(labels[path[-1][0]][path[-1][1]], labels[20][20])
        self.assertLessEqual(max(abs(path[-1][0] - 100), abs(path[-1][1] - 40)), 13)  # the nearest ring of floor
        # a lift from the floor up onto the plateau: now it's reachable, riding the lift
        lift = [[87, 45, 93, 45, "lift"]]
        path, reached, rides = terrain.find_path(labels, (20, 20), (100, 40), links=lift)
        self.assertTrue(reached)
        self.assertEqual(len(rides), 1)
        k = next(iter(rides))
        self.assertEqual((path[k], path[k + 1]), ((87, 45), (93, 45)))  # the ride is its own segment
        g = terrain.Ground({"rows": 128, "cols": 128, "bounds": list(BOUNDS), "data": terrain.encode(labels),
                            "links": lift})
        self.assertEqual(g.group(labels[100][40]), g.group(labels[20][20]))

    def test_download_job_and_addon_file(self):
        served = []

        def fake_get(url, timeout=60):
            served.append(url)
            if url.endswith("/api/builds"):
                return json.dumps({"wowf": [{"version": "9.9.9"}]}).encode()
            if "/db2/Map/csv" in url:
                return b"ID,WdtFileDataID\n0,111\n1,0\n"
            if "/api/casc/111" in url:
                return tf.wdt(222)
            if "/api/casc/222" in url:
                return tf.adt()
            raise AssertionError(url)
        db = DB(Path(tempfile.mkdtemp(prefix="wowgold-terrain-")) / "t.db")
        maps = {"9001": [0, *BOUNDS], "9002": [1, -9000, -9000, 9000, 9000]}  # 9002: too big
        old_get, old_pause = terrain._get, terrain.PAUSE
        terrain._get, terrain.PAUSE = fake_get, 0
        try:
            self.assertEqual(terrain.sync(db, [9002, 9001], maps, "http://fake", "wowf"), [9001])
            self.assertEqual(terrain.sync(db, [9001], maps, "http://fake", "wowf"), [])  # cached
        finally:
            terrain._get, terrain.PAUSE = old_get, old_pause
        self.assertEqual(sum("/api/casc/222" in u for u in served), 1)  # each tile once
        z = db.kv_get("terrain:9001")
        self.assertEqual((z["rows"], z["cols"], z["cont"]), (128, 128, "0"))
        # the addon gets it
        wow = Path(tempfile.mkdtemp(prefix="wowgold-wow-")) / "_forever_"
        (wow / "Interface" / "AddOns" / "WoWGoldFinder").mkdir(parents=True)
        old = _os.environ.get("WOWGOLD_WOW_DIR")
        _os.environ["WOWGOLD_WOW_DIR"] = str(wow)
        try:
            self.assertTrue(addon.write_terrain(db))
            self.assertIsNone(addon.write_terrain(db))  # unchanged: not written again
            # something else replaced the file (5 Dec: a demo copy of the app): the next write
            # puts ours back, though nothing it's made from changed
            nav = wow / "Interface" / "AddOns" / "WoWGoldFinder" / addon.NAV_FILE
            ours = nav.read_text()
            nav.write_text("WoWGoldFinderNav = nil\n")
            self.assertTrue(addon.write_terrain(db))
            self.assertEqual(nav.read_text(), ours)
            self.assertIsNone(addon.write_terrain(db))
            nav.unlink()
            self.assertTrue(addon.write_terrain(db))
        finally:
            if old is None:
                _os.environ.pop("WOWGOLD_WOW_DIR", None)
            else:
                _os.environ["WOWGOLD_WOW_DIR"] = old
        f = wow / "Interface" / "AddOns" / "WoWGoldFinder" / addon.NAV_FILE
        self.assertIn("WoWGoldFinderTerrain = {", f.read_text())
        r = subprocess.run([shutil.which("luac5.1") or "luac", "-p", str(f)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_prebuilt_zones_ship_to_the_addon(self):
        """Every zone's ground ships with the app: it goes to the addon without downloading, and
        the download job skips those zones."""
        import gzip
        _rows, labels = grid()
        b = Path(tempfile.mkdtemp(prefix="wowgold-bundle-")) / terrain.BUNDLE_NAME
        b.write_bytes(gzip.compress(json.dumps({"q": terrain.Q, "build": "1", "made": 5, "zones": {
            "9001": {"cont": "0", "bounds": list(BOUNDS), "rows": 128, "cols": 128, "data": terrain.encode(labels)}}}).encode()))
        db = DB(Path(tempfile.mkdtemp(prefix="wowgold-terrain-")) / "t.db")
        db.kv_set("nav", {"conts": {}, "maps": {}})
        old_path, old_get = terrain.BUNDLE_PATH, terrain._get
        terrain.BUNDLE_PATH = str(b)

        def no_downloads(url, timeout=60):
            raise AssertionError("downloaded " + url)
        terrain._get = no_downloads
        wow = Path(tempfile.mkdtemp(prefix="wowgold-wow-")) / "_forever_"
        (wow / "Interface" / "AddOns" / "WoWGoldFinder").mkdir(parents=True)
        old = _os.environ.get("WOWGOLD_WOW_DIR")
        _os.environ["WOWGOLD_WOW_DIR"] = str(wow)
        try:
            self.assertEqual(terrain.sync(db, [9001], {"9001": [0, *BOUNDS]}, "http://fake", "wowf"), [])
            self.assertTrue(addon.write_nav(db))
            text = (wow / "Interface" / "AddOns" / "WoWGoldFinder" / addon.NAV_FILE).read_text()
            self.assertIn('["9001"]', text)
        finally:
            terrain.BUNDLE_PATH, terrain._get = old_path, old_get
            if old is None:
                _os.environ.pop("WOWGOLD_WOW_DIR", None)
            else:
                _os.environ["WOWGOLD_WOW_DIR"] = old

    def test_addon_finds_the_same_paths(self):
        lua = shutil.which("lua5.1")
        if not lua:
            self.skipTest("lua5.1 not installed")
        _rows, labels = grid()
        d = Path(tempfile.mkdtemp(prefix="wowgold-terr-"))
        links = [[87, 45, 93, 45, "lift"]]
        data = {"q": terrain.Q, "zones": {"9001": {"cont": "0", "bounds": list(BOUNDS), "rows": 128, "cols": 128,
                                                   "data": terrain.encode(labels), "links": links}}}
        from wowgold import luaparse
        (d / "Terrain.lua").write_text("WoWGoldFinderTerrain = " + luaparse.dumps(data, compact_depth=3))
        max_x, max_y = BOUNDS[2], BOUNDS[3]

        def world(rc):
            return max_x - (rc[0] + 0.5) * terrain.Q, max_y - (rc[1] + 0.5) * terrain.Q
        for start, goal in (((20, 20), (110, 20)), ((20, 20), (100, 40)), ((10, 10), (30, 50)), ((100, 40), (20, 20))):
            want, reached, _rides = terrain.find_path(labels, start, goal, links=links)
            out = subprocess.run([lua, str(HERE / "terrain_harness.lua"), str(HERE.parent / "addon" / "WoWGoldFinder"),
                                  str(d / "Terrain.lua"), *map(str, world(start) + world(goal))],
                                 capture_output=True, text=True, timeout=60)
            self.assertIn("OK", out.stdout, out.stdout + out.stderr)
            line = out.stdout.split("PATH ")[1].split("\n")[0].split()
            got_reached = line[0] == "reached"
            pts = [tuple(float(v) for v in p.split(",")) for p in line[1:]]
            self.assertEqual(got_reached, reached, (start, goal))
            want_yards = length([world(p) for p in want])
            self.assertAlmostEqual(length(pts), want_yards, delta=want_yards * 0.03 + 5, msg=(start, goal))


if __name__ == "__main__":
    unittest.main()

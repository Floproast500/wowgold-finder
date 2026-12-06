"""Walkways in the walk grid: the models placed on the terrain (WMOs: bridges, tunnels, docks).
Reading their files (placements, faces, collision flags), placing them in the world, the level
rule (one level shown per square, walk links for the rest), routes over them in Python and in
the addon, and the shipped grids on real routes (Booty Bay, Ratchet, Thousand Needles)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import gzip  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import shutil  # noqa: E402
import struct  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from array import array  # noqa: E402
from pathlib import Path  # noqa: E402

from wowgold import luaparse, terrain  # noqa: E402

HERE = Path(__file__).parent
ADDON = HERE.parent / "addon" / "WoWGoldFinder"
Q = terrain.Q


def chunk(tag, data):
    return tag[::-1] + struct.pack("<I", len(data)) + data


def modf(uid, fdid, pos, rot, flags, scale):
    ext = (pos[0] - 10, pos[1] - 5, pos[2] - 20, pos[0] + 10, pos[1] + 5, pos[2] + 20)
    return struct.pack("<2I3f3f6f4H", fdid, uid, *pos, *rot, *ext, flags, 0, 0, scale)


def group_file(flags, verts, tris, faces, new=False):
    """A WMO group file: MOGP (0x44-byte header) holding faces, indices and vertices; new = the
    newer chunks (MPY2 16-bit face flags, MOVX 32-bit indices)."""
    header = bytearray(0x44)
    struct.pack_into("<I", header, 8, flags)
    if new:
        body = (chunk(b"MPY2", struct.pack(f"<{2 * len(faces)}H", *[v for f in faces for v in (f, 0xFFFF)]))
                + chunk(b"MOVX", struct.pack(f"<{len(tris)}I", *tris)))
    else:
        body = (chunk(b"MOPY", bytes(v for f in faces for v in (f, 0)))
                + chunk(b"MOVI", struct.pack(f"<{len(tris)}H", *tris)))
    body += chunk(b"MOVT", struct.pack(f"<{len(verts)}f", *verts))
    return chunk(b"MVER", struct.pack("<I", 17)) + chunk(b"MOGP", bytes(header) + body)


class FilesTest(unittest.TestCase):
    """The client's files, on bytes made by hand."""

    def test_wdt_keeps_the_placements_file(self):
        ids = [0] * (4096 * 8)
        ids[(32 * 64 + 31) * 8: (32 * 64 + 31) * 8 + 2] = [777, 778]
        ids[(33 * 64 + 31) * 8] = 779  # a tile without models
        wdt = chunk(b"MVER", struct.pack("<I", 18)) + chunk(b"MAID", struct.pack(f"<{len(ids)}I", *ids))
        self.assertEqual(terrain.wdt_tiles(wdt), {(32, 31): (777, 778), (33, 31): (779, 0)})

    def test_placements(self):
        b = chunk(b"MVER", struct.pack("<I", 18)) + chunk(b"MODF", (
            modf(11, 5001, (100.0, 50.0, 200.0), (0.0, 90.0, 0.0), 0x8 | 0x4, 2048)
            + modf(12, 7, (1.0, 2.0, 3.0), (0.0, 0.0, 0.0), 0x0, 0)        # named by path: left out
            + modf(13, 5002, (4.0, 5.0, 6.0), (1.0, 2.0, 3.0), 0x8, 0)))   # no scale flag: 1
        got = terrain.obj0_wmos(b)
        self.assertEqual([(p[0], p[1], p[4]) for p in got], [(11, 5001, 2.0), (13, 5002, 1.0)])
        self.assertEqual(got[0][2:4], ((100.0, 50.0, 200.0), (0.0, 90.0, 0.0)))
        self.assertEqual(got[0][5], (90.0, 45.0, 180.0, 110.0, 55.0, 220.0))

    def test_root_groups(self):
        mohd = struct.pack("<7I", 3, 2, 0, 0, 0, 0, 0) + bytes(36)
        b = chunk(b"MVER", struct.pack("<I", 17)) + chunk(b"MOHD", mohd) + chunk(b"GFID", struct.pack("<4I", 91, 92, 93, 94))
        self.assertEqual(terrain.wmo_root(b), [91, 92])  # the first two: full detail (the rest: lower detail)

    def test_groups_old_and_new_chunks(self):
        verts = (0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0)
        tris = (0, 1, 2, 1, 3, 2)
        for new in (False, True):
            flags, v, t, faces = terrain.wmo_group(group_file(0x2000, verts, tris, (0x20, 0x04), new=new))
            self.assertEqual(flags, 0x2000)
            self.assertEqual(tuple(v), tuple(float(x) for x in verts))
            self.assertEqual(tuple(t), tris)
            self.assertEqual(tuple(faces), (0x20, 0x04))

    def test_collision_flags(self):
        want = {0x08: True, 0x20: True, 0x21: True, 0x24: False, 0x25: False, 0x05: False, 0x28: True, 0x00: False}
        for flags, collides in want.items():
            self.assertEqual(terrain.collides(flags), collides, hex(flags))

    def test_mesh_keeps_what_collides(self):
        verts = (0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0)
        g = terrain.wmo_group(group_file(0, verts, (0, 1, 2, 1, 3, 2), (0x24, 0x20)))
        v, t = terrain.wmo_mesh([g])
        self.assertEqual(len(t), 3)                       # the detail face is left out
        self.assertEqual(len(v), 9)                       # with only the corners it uses
        skipped = terrain.wmo_group(group_file(0x80, verts, (0, 1, 2), (0x08,)))  # an "unreachable" group
        self.assertEqual(len(terrain.wmo_mesh([skipped])[1]), 0)

    def test_placing_a_model(self):
        """TrinityCore's convention: R = Rz(rot.y) Ry(rot.x) Rx(rot.z); world x = MID - (pos.z + ...),
        y = MID - (pos.x + ...), z = pos.y + ...; the placement's extents give the same box."""
        def rotate(rot, v):
            m = terrain.placement_matrix(rot)
            return tuple(round(sum(m[i][k] * v[k] for k in range(3)), 6) + 0.0 for i in range(3))
        self.assertEqual(rotate((0, 90, 0), (1, 0, 0)), (0, 1, 0))
        self.assertEqual(rotate((90, 0, 0), (0, 0, 1)), (1, 0, 0))
        self.assertEqual(rotate((0, 0, 90), (0, 1, 0)), (0, 0, 1))
        self.assertEqual(rotate((90, 90, 0), (0, 1, 0)), (-1, 0, 0))  # Ry first, then Rz
        self.assertEqual(rotate((90, 90, 0), (0, 0, 1)), (0, 1, 0))
        # a 2 x 1 x 3 box, placed at (100, 50, 200) turned 90 degrees, twice the size
        box = [v for a in (0, 2) for b in (0, 1) for c in (0, 3) for v in (a, b, c)]
        w = terrain.to_world(box, (100.0, 50.0, 200.0), (0.0, 90.0, 0.0), 2.0)
        m = terrain.MID
        got = (min(p[0] for p in w), min(p[1] for p in w), max(p[0] for p in w), max(p[1] for p in w))
        for a, b in zip(got, (m - 200, m - 104, m - 198, m - 100)):
            self.assertAlmostEqual(a, b, places=3)
        self.assertEqual((min(p[2] for p in w), max(p[2] for p in w)), (50.0, 56.0))
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_terrain", HERE.parent / "tools" / "build_terrain.py")
        bt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bt)
        for a, b in zip(bt.world_box((100, 50, 198, 104, 56, 200)), got):
            self.assertAlmostEqual(a, b, places=3)

    def test_floors_you_can_stand_on(self):
        """Up-facing faces up to the terrain's steepest walkable slope (rise 1.1 over 1)."""
        def face(rise):
            return array_mesh([0, 0, 0, 1, 0, 0, 0, 1, rise])
        self.assertEqual(len(terrain.placed_floors(face(0.0), (0, 0, 0), (0, 0, 0), 1)), 1)   # flat
        self.assertEqual(len(terrain.placed_floors(face(1.0), (0, 0, 0), (0, 0, 0), 1)), 1)   # 45 degrees
        self.assertEqual(len(terrain.placed_floors(face(1.2), (0, 0, 0), (0, 0, 0), 1)), 0)   # too steep
        self.assertEqual(len(terrain.placed_floors(array_mesh([0, 0, 0, 0, 1, 0, 1, 0, 0]), (0, 0, 0), (0, 0, 0), 1)), 0)  # a ceiling
        self.assertEqual(len(terrain.placed_floors(array_mesh([0, 0, 0, 1, 0, 0, 0, 0, 1]), (0, 0, 0), (0, 0, 0), 1)), 0)  # a wall
        # rasterised: 3 x 3 samples a square, each with the face's height there
        f = terrain.rasterise([((0.0, 0.0, 5.0), (-2 * Q, 0.0, 5.0), (-2 * Q, -2 * Q, 5.0)),
                               ((0.0, 0.0, 5.0), (-2 * Q, -2 * Q, 5.0), (0.0, -2 * Q, 5.0))], 0.0, 0.0, 4, 4)
        self.assertEqual(sorted(f), [0, 1, 4, 5])
        self.assertGreaterEqual(len(f[0]), 9)  # (samples on the faces' shared edge count for both)
        self.assertTrue(all(abs(z - 5.0) < 1e-9 for z in f[5]))


def array_mesh(verts):
    from array import array
    return array("f", verts), array("I", range(len(verts) // 3))


# ---- the level rule on a made-up zone ----------------------------------------------------

N = 60
RIDGE = range(26, 34)
SHIPPED = HERE.parent / "wowgold" / terrain.BUNDLE_NAME
FAR_SPOTS = {  # gathering spots (forever-db, map permille) that zones' biggest ground isn't on
    "1448": [(339, 512), (408, 501), (453, 214), (529, 304)],  # Felwood (its box: Darkshore and sea)
    "1419": [(341, 701), (465, 531), (544, 531), (603, 568)],  # the Blasted Lands (sea)
    "1438": [(347, 358), (414, 306), (467, 471), (578, 772)],  # Teldrassil (sea)
    "1452": [(283, 390), (493, 143), (571, 163), (626, 284)],  # Winterspring
}


def world(valley=False):
    """Plains at z 0 both sides of a ridge (cols 26-33): steep sides, an isolated flat top at z 40
    (cols 29-30). valley: a canyon instead, its floor at z -30 (cols 28-31)."""
    s = terrain.Surface(N, N)
    for r in range(N):
        for c in range(N):
            if c in RIDGE:
                if valley:
                    t = (1, -30.0, -29.6, 1) if c in (28, 29, 30, 31) else (0, -30.0, 0.0, 0)
                else:
                    t = (1, 40.0, 40.5, 1) if c in (29, 30) else (0, 0.0, 40.0, 0)
            else:
                t = (1, 0.0, 0.4, 1)
            k = r * N + c
            s.walk[k], s.lo[k], s.hi[k], s.kind[k] = t
    return s


def box(r0, r1, c0, c1, z):
    """A flat floor over squares r0..r1, c0..c1 at height z (zone corner at x = y = 0)."""
    x0, x1, y0, y1 = -r0 * Q, -(r1 + 1) * Q, -c0 * Q, -(c1 + 1) * Q
    a, b, c, d = (x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)
    return [(a, c, b), (a, d, c)]


def build(tris, valley=False, min_area=10):
    surf = world(valley)
    before = terrain.label(N, N, surf.walk, min_area)
    lab, links = terrain.walk_grid(surf, terrain.rasterise(tris, 0.0, 0.0, N, N), min_area=min_area)

    def rows(lab):
        return [list(lab[r * N:(r + 1) * N]) for r in range(N)]
    return rows(before), rows(lab), links


def groups(lab, links):
    parent = {}

    def find(a):
        while parent.get(a, a) != a:
            a = parent[a]
        return a
    for l in links:
        parent[find(lab[l[0]][l[1]])] = find(lab[l[2]][l[3]])
    return find


def write_lua(d, lab, links):
    size = N * Q
    zone = {"cont": "0", "bounds": [-size, -size, 0.0, 0.0], "rows": N, "cols": N,
            "data": terrain.encode(lab), "links": links}
    (d / "Ground.lua").write_text("WoWGoldFinderTerrain = " + luaparse.dumps({"q": Q, "zones": {"1001": zone}}, compact_depth=3))
    (d / "Nav.lua").write_text('WoWGoldFinderNav = {maps = {["1001"] = {0, %r, %r, 0.0, 0.0}}, conts = {}}\n' % (-size, -size))


def run_route(d, start, goal):
    """The addon's route (nav_harness.lua) between two squares -> (line, via [(x, y)])"""
    def xy(rc):
        return str(-(rc[0] + 0.5) * Q), str(-(rc[1] + 0.5) * Q)
    out = subprocess.run(["lua5.1", str(HERE / "nav_harness.lua"), str(ADDON), str(d / "Nav.lua"), *xy(start), *xy(goal),
                          str(d / "Ground.lua")], capture_output=True, text=True, timeout=120)
    assert "OK" in out.stdout, out.stdout + out.stderr
    line = out.stdout.split("GROUND ")[1].split("\n")[0]
    via = [tuple(float(v) for v in p.split(",")) for p in line.split(" VIA ")[1].split()]
    return line, via


class LevelsTest(unittest.TestCase):
    def test_levels_of_a_square(self):
        ground = (1, 10.0, 10.4, terrain.GROUND)
        self.assertEqual(terrain.square_levels(ground, []), [(10.0, 10.4, True, False)])
        # a floor on the ground is the ground's own level; one 6 yards up (a roof) is another
        self.assertEqual(terrain.square_levels(ground, [11.0, 11.5]), [(10.0, 11.5, True, True)])
        self.assertEqual(terrain.square_levels(ground, [16.0, 16.5]), [(10.0, 10.4, True, False), (16.0, 16.5, False, True)])
        # a tunnel under the ground; two floors 3 yards apart stay two levels
        self.assertEqual(terrain.square_levels(ground, [2.0, 5.0]),
                         [(2.0, 2.0, False, True), (5.0, 5.0, False, True), (10.0, 10.4, True, False)])
        # no walkable ground (a cliff): floors only
        self.assertEqual(terrain.square_levels((0, 0.0, 30.0, 0), [12.0]), [(12.0, 12.0, False, True)])
        self.assertTrue(terrain.joined((0.0, 0.4, True, False), (40.0, 40.5, True, False)))  # ground to ground: as before
        self.assertTrue(terrain.joined((0.0, 0.4, True, False), (1.5, 1.5, False, True)))
        self.assertFalse(terrain.joined((0.0, 0.4, True, False), (2.5, 2.5, False, True)))

    def test_no_floors_no_change(self):
        surf = world()
        lab, links = terrain.walk_grid(surf, {}, min_area=10)
        self.assertEqual(list(lab), list(terrain.label(N, N, surf.walk, 10)))
        self.assertEqual(links, [])

    def test_tunnel_joins_the_plains(self):
        before, after, links = build(box(28, 31, 22, 37, 0.2))
        self.assertNotEqual(before[30][10], before[30][50])  # the ridge parts them
        self.assertEqual(after[30][10], after[30][50])       # the tunnel joins them, on foot
        self.assertEqual(after[30][30], after[30][10])       # over the tunnel: the tunnel shows
        self.assertTrue(after[27][30] == 0 or after[32][30] == 0)  # the ridge top beside it is cut, not the tunnel
        # the ridge top stays walkable both sides, joined by a walk link over the tunnel
        self.assertTrue(after[10][30] and after[50][30])
        find = groups(after, links)
        self.assertEqual(find(after[10][30]), find(after[50][30]))
        self.assertTrue(all(l[4] == "walk" for l in links))
        corners, reached, rides = terrain.find_path(after, (30, 10), (30, 50), links=links)
        self.assertTrue(reached)
        self.assertEqual(rides, {})
        self.assertTrue(all(28 <= r <= 31 for r, c in corners if 26 <= c <= 33), corners)

    def test_roof_does_not_hide_the_ground(self):
        before, after, links = build(box(5, 12, 5, 12, 6.0))  # nothing reaches the roof
        self.assertEqual(after[8][8], after[30][10])
        self.assertEqual(after, before)
        self.assertEqual(links, [])

    def test_bridge_over_a_valley(self):
        before, after, links = build(box(40, 41, 24, 35, 0.2), valley=True)
        self.assertNotEqual(before[40][10], before[40][50])
        self.assertEqual(after[40][10], after[40][50])        # the plains: joined on foot over the bridge
        self.assertTrue(after[20][29] and after[55][29])      # the canyon stays walkable both sides
        self.assertNotEqual(after[20][29], after[55][29])     # (the bridge cuts it in the grid)
        find = groups(after, links)
        self.assertEqual(find(after[20][29]), find(after[55][29]))  # ... and a walk link joins it under the bridge
        self.assertEqual(len(links), 1)
        # walked, not ridden: its length, no lift ride
        corners, reached, rides = terrain.find_path(after, (20, 29), (55, 29), links=links)
        self.assertTrue(reached)
        self.assertEqual(rides, {})
        l = links[0]
        self.assertEqual(terrain.link_cost(l), max(abs(l[0] - l[2]), abs(l[1] - l[3])) + (math.sqrt(2) - 1) * min(abs(l[0] - l[2]), abs(l[1] - l[3])))
        self.assertEqual(terrain.link_cost([1, 1, 50, 50, "lift"]), terrain.LIFT_COST)
        g = terrain.Ground({"rows": N, "cols": N, "bounds": [-N * Q, -N * Q, 0.0, 0.0], "data": terrain.encode(after), "links": links})
        self.assertEqual(g.group(after[20][29]), g.group(after[55][29]))

    def test_cave_under_a_hillside_does_not_cut_the_ground(self):
        """A cave nothing leads into, under the ridge's steep sides (Wailing Caverns under the
        Barrens' hills): its floor shows where the hillside is too steep to stand on, but where it
        meets the plains or the ridge top it gives way, so the ground at its edge stays (that ground
        used to be cut, which left gathering spots there out of reach)."""
        before, after, links = build(box(10, 20, 26, 33, -20.0))
        for c in (25, 34):  # the plains beside the cave: still the plains
            self.assertTrue(after[15][c])
            self.assertEqual(after[15][c], after[40][c])
        for c in (29, 30):  # the ridge top over it: still the ridge top
            self.assertTrue(after[15][c])
            self.assertEqual(after[15][c], after[40][c])
        self.assertEqual([after[15][c] for c in (26, 28, 31, 33)], [0, 0, 0, 0])  # the cave's edge is cut instead
        self.assertEqual(sum(1 for r in range(N) for c in range(N) if before[r][c] and not after[r][c]), 0)
        find = groups(after, links)  # the cave stays apart from the plains (a walk link under the ridge top joins its sides)
        self.assertTrue(after[15][27])
        self.assertNotEqual(find(after[15][27]), find(after[15][10]))
        # (a tunnel the plains lead into still cuts the ground over its edge: test_tunnel_joins_the_plains)

    def test_cave_entered_under_the_ground_stays_joined(self):
        """A cave the flood never gets into: its way in slopes down under flat ground the flood
        claims for the ground (a cave mouth under a hillside), runs on under a short steep stretch
        (2 x 5 squares, shown) and under the ground again, to a chamber under a steep mound. Levels
        the grid doesn't show join it to the ground the flood reached, so it counts as reached: its
        edges cut the ground, not the cave, and walk links join it all to the plains. (Cutting the
        cave instead leaves 2 x 3 squares of the short stretch, too few to end a walk link, and the
        chamber cut off.)"""
        s = terrain.Surface(N, N)
        for r in range(N):
            for c in range(N):
                steep = (30 <= r <= 34 and 18 <= c <= 23) or (45 <= r <= 58 and 5 <= c <= 45)
                k = r * N + c
                s.walk[k], s.lo[k], s.hi[k], s.kind[k] = (0, 0.0, 10.0, 0) if steep else (1, 0.0, 0.4, terrain.GROUND)
        cave = (box(20, 20, 20, 21, -1.2) + box(21, 21, 20, 21, -2.5) + box(22, 57, 20, 21, -3.0)
                + box(46, 57, 8, 42, -3.0))
        lab, links = terrain.walk_grid(s, terrain.rasterise(cave, 0.0, 0.0, N, N), min_area=10)
        after = [list(lab[r * N:(r + 1) * N]) for r in range(N)]
        self.assertTrue(all(after[r][c] for r in range(30, 35) for c in (20, 21)))  # the short stretch, whole
        self.assertEqual([after[r][20] for r in (29, 35, 44)], [0, 0, 0])  # the ground over its edges is cut
        find = groups(after, links)
        self.assertEqual(find(after[50][30]), find(after[5][5]))  # the chamber: joined to the plains
        self.assertEqual(find(after[32][20]), find(after[5][5]))
        self.assertTrue(links and all(l[4] == "walk" for l in links))
        corners, reached, rides = terrain.find_path(after, (5, 20), (50, 30), links=links)
        self.assertTrue(reached)
        self.assertEqual(rides, {})

    def test_small_groups_go_unless_linked(self):
        """A floor patch nothing reaches (a roof over a cliff) is too small to keep."""
        before, after, links = build(box(5, 7, 27, 27, 25.0))  # over the steep ridge side: 3 squares
        self.assertEqual(after[6][27], 0)


def coast(left=terrain.WATER):
    """Two grounds a cliff parts: on the left (cols 0-35) a sea (or a neighbour's land) bigger than
    the zone's own land on the right (cols 38-59, 10 yards up)."""
    s = terrain.Surface(N, N)
    for r in range(N):
        for c in range(N):
            t = (1, 0.0, 0.4, left) if c < 36 else (0, 0.0, 10.0, 0) if c < 38 else (1, 10.0, 10.4, terrain.GROUND)
            k = r * N + c
            s.walk[k], s.lo[k], s.hi[k], s.kind[k] = t
    return s


class MainGroundTest(unittest.TestCase):
    """A zone's main ground is where its creatures and objects spawn, not the biggest ground in its
    map box: Felwood's box holds more of Darkshore (and its sea) behind the mountains than of
    Felwood, the Blasted Lands' more sea than land."""

    def test_where_its_spots_stand(self):
        surf = coast(terrain.GROUND)  # a neighbour's land, bigger, behind the cliff
        spots = [r * N + c for r in (5, 20, 40) for c in (40, 50)] + [30 * N + 10]  # one spawns over there
        stats = {}
        lab, _links = terrain.walk_grid(surf, {}, min_area=10, stats=stats, spots=spots)
        land = surf.kind.translate(terrain.LAND)
        self.assertEqual(stats["main_before"], N * (N - 38))  # the flood starts from the zone's land
        self.assertEqual(terrain.main_areas(lab, [], land, spots), {lab[5 * N + 50]})
        self.assertEqual(terrain.main_areas(lab, [], land), {lab[5 * N + 10]})  # (no spots: the biggest)
        # areas a link joins are one group: spots on either count for it
        links = [[5, 10, 5, 50, "lift"]]
        self.assertEqual(terrain.main_label(lab, N, links, land, spots[-1:]), lab[5 * N + 10])
        self.assertEqual(terrain.main_areas(lab, [(lab[5 * N + 10], lab[5 * N + 50])], land, spots[-1:]),
                         {lab[5 * N + 10], lab[5 * N + 50]})

    def test_the_land_not_the_sea(self):
        """No spots: the area with the most land; a sea doesn't count."""
        surf = coast()
        lab, _links = terrain.walk_grid(surf, {}, min_area=10)
        land = surf.kind.translate(terrain.LAND)
        self.assertEqual(terrain.biggest(lab, land), lab[5 * N + 50])
        self.assertEqual(terrain.biggest(lab), lab[5 * N + 10])  # (by squares, the sea is bigger)
        self.assertEqual(terrain.main_areas(lab, [], land), {lab[5 * N + 50]})

    def test_the_build_records_it(self):
        """tools/build_terrain.py names the zone's main area in its entry and Ground.main() reads it
        (grids without one: the biggest area, as before)."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_terrain", HERE.parent / "tools" / "build_terrain.py")
        bt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bt)
        T = 128  # one terrain tile (row 32, col 32): x and y from -TILE to 0
        walk, kind = bytearray(T * T), bytearray(T * T)
        lo, hi = array("f", bytes(4 * T * T)), array("f", bytes(4 * T * T))
        for r in range(T):
            for c in range(T):
                k = r * T + c
                walk[k], lo[k], hi[k], kind[k] = ((1, 0.0, 0.4, terrain.GROUND) if c < 80 else
                                                  (0, 0.0, 10.0, 0) if c < 82 else (1, 10.0, 10.4, terrain.GROUND))
        tiles = {(32, 32): ((walk, lo, hi, kind), [])}
        bounds = (-terrain.TILE, -terrain.TILE, 0.0, 0.0)
        spots = [((c + 0.5) / T * 1000, (r + 0.5) / T * 1000) for r in (10, 64, 100) for c in (90, 110)]  # map permille
        zone, stats = bt.build_zone("Coast", 1, bounds, lambda cont, r, c: tiles.get((r, c)), lambda f: None, [], [], {},
                                    spots)
        self.assertEqual((stats["spots"], stats["main_spots"]), (6, 6))
        lab = terrain.decode(zone["data"])
        self.assertEqual(zone["main"], lab[64][100])
        g = terrain.Ground(zone)
        self.assertTrue(g.reachable(100.5 / T, 64.5 / T))  # the zone's land
        self.assertFalse(g.reachable(20.5 / T, 64.5 / T))  # the neighbour's, behind the cliff
        old = terrain.Ground({k: v for k, v in zone.items() if k != "main"})
        self.assertTrue(old.reachable(20.5 / T, 64.5 / T))  # without it: the biggest area
        self.assertFalse(old.reachable(100.5 / T, 64.5 / T))

    @unittest.skipUnless(SHIPPED.exists(), "no shipped grids")
    def test_felwood_and_the_blasted_lands(self):
        """Gathering spots (forever-db, map permille) in the shipped grids, reachable now: with
        the biggest ground as their main ground, 8 of Felwood's 462 and 3 of the Blasted Lands'
        243 were (and none in Teldrassil or Winterspring)."""
        with gzip.open(SHIPPED, "rt", encoding="utf-8") as f:
            zones = json.load(f)["zones"]
        for zid, spots in FAR_SPOTS.items():
            z = zones[zid]
            self.assertTrue(z.get("main"), z["name"])
            g = terrain.Ground(z)
            self.assertEqual([p for p in spots if not g.reachable(p[0] / 1000, p[1] / 1000)], [], z["name"])
            old = terrain.Ground({k: v for k, v in z.items() if k != "main"})
            self.assertEqual([p for p in spots if old.reachable(p[0] / 1000, p[1] / 1000)], [], z["name"])


@unittest.skipUnless(shutil.which("lua5.1"), "lua5.1 not installed")
class AddonRouteTest(unittest.TestCase):
    """The addon's own route finder (as StitchedRouteTest) over the same grids."""

    def test_through_the_tunnel(self):
        _before, after, links = build(box(28, 31, 22, 37, 0.2))
        d = Path(tempfile.mkdtemp(prefix="wowgold-wmo-"))
        write_lua(d, after, links)
        line, via = run_route(d, (30, 10), (30, 50))
        self.assertTrue(line.startswith("true ROUGH 0"), line)
        for x, y in via:  # every corner over the ridge is inside the tunnel's rows
            if 26 <= -y / Q <= 34:
                self.assertTrue(28 <= -x / Q <= 32, via)

    def test_walk_link_is_walked(self):
        """Along the canyon under the bridge: the route takes the walk link, drawn as ground (no
        lift, nothing orange)."""
        _before, after, links = build(box(40, 41, 24, 35, 0.2), valley=True)
        d = Path(tempfile.mkdtemp(prefix="wowgold-wmo-"))
        write_lua(d, after, links)
        line, via = run_route(d, (20, 29), (55, 29))
        self.assertTrue(line.startswith("true ROUGH 0"), line)
        l = links[0]
        ends = {(round(-(l[0] + 0.5) * Q), round(-(l[1] + 0.5) * Q)), (round(-(l[2] + 0.5) * Q), round(-(l[3] + 0.5) * Q))}
        self.assertTrue(ends <= {(round(x), round(y)) for x, y in via}, (ends, via))
        # the app's own route over the same grid (terrain.find_path) is as long
        corners, _reached, _rides = terrain.find_path(after, (20, 29), (55, 29), links=links)
        want = sum(math.dist(a, b) for a, b in zip(corners, corners[1:])) * Q
        self.assertAlmostEqual(sum(math.dist(a, b) for a, b in zip(via, via[1:])), want, delta=want * 0.03 + 5)
        # the same link as a lift: ridden (purple), so the line has a ride
        lifted = [l[:4] + ["lift"]]
        write_lua(d, after, lifted)
        line, _via = run_route(d, (20, 29), (55, 29))
        self.assertFalse(line.startswith("true ROUGH 0"), line)


@unittest.skipUnless(shutil.which("lua5.1"), "lua5.1 not installed")
class ShippedGroundTest(unittest.TestCase):
    """The grids that ship with the app (rebuilt with walkways, 6 Dec), on real routes the research
    checked, through the addon's own route finder."""

    @classmethod
    def setUpClass(cls):
        with gzip.open(SHIPPED, "rt", encoding="utf-8") as f:
            cls.bundle = json.load(f)

    def route(self, zone_id, start, goal):
        """Map points (percent) -> (line drawn over the ground, no rough part, yards, via [(x %, y %)])"""
        z = self.bundle["zones"][zone_id]
        min_x, min_y, max_x, max_y = z["bounds"]
        d = Path(tempfile.mkdtemp(prefix="wowgold-wmo-real-"))
        (d / "Nav.lua").write_text('WoWGoldFinderNav = {maps = {["1001"] = {%s, %r, %r, %r, %r}}, conts = {}}\n'
                                   % (z["cont"], min_x, min_y, max_x, max_y))
        zone = {k: z[k] for k in ("cont", "bounds", "rows", "cols", "data")}
        zone["links"] = z.get("links") or []
        (d / "Ground.lua").write_text("WoWGoldFinderTerrain = " + luaparse.dumps({"q": Q, "zones": {"1001": zone}}, compact_depth=3))

        def world(p):
            return max_x - p[1] / 100 * (max_x - min_x), max_y - p[0] / 100 * (max_y - min_y)
        out = subprocess.run(["lua5.1", str(HERE / "nav_harness.lua"), str(ADDON), str(d / "Nav.lua"),
                              *(f"{v:.2f}" for v in world(start) + world(goal)), str(d / "Ground.lua")],
                             capture_output=True, text=True, timeout=300)
        self.assertIn("OK", out.stdout, out.stdout + out.stderr)
        line = out.stdout.split("GROUND ")[1].split("\n")[0]
        via = [tuple(float(v) for v in p.split(",")) for p in line.split(" VIA ")[1].split()]
        yards = sum(math.dist(a, b) for a, b in zip(via, via[1:]))
        pct = [(100 * (max_y - y) / (max_y - min_y), 100 * (max_x - x) / (max_x - min_x)) for x, y in via]
        return line.startswith("true ROUGH 0"), yards, pct

    def test_links_join_walkable_squares(self):
        walks = 0
        for zid, z in self.bundle["zones"].items():
            g = terrain.Ground(z)
            for l in z.get("links") or []:
                a, b = g.area(l[0], l[1]), g.area(l[2], l[3])
                self.assertTrue(a and b and a != b, (z["name"], l))
                walks += l[4] == "walk"
        self.assertGreater(walks, 50)

    def test_booty_bay(self):
        """From the tunnel to Nixxrax: through it, all over the ground (it used to loop round, then go
        orange); from the road: through the tunnel, not swimming across the bay (506 yards then)."""
        ok, yards, _via = self.route("1434", (28.2, 73.0), (27.0, 77.2))
        self.assertTrue(ok)
        self.assertLess(yards, 300)
        ok, yards, _via = self.route("1434", (29.2, 71.7), (27.0, 77.2))
        self.assertTrue(ok)
        self.assertLess(yards, 450)

    def test_ratchet_pier(self):
        """Along the pier: the straight line the old grid drew there (swimming beside the pier) now
        meets the pier's edge, and the route walks out on it."""
        ok, _yards, _via = self.route("1413", (61.68, 37.0), (63.71, 38.64))
        self.assertTrue(ok)
        g = terrain.Ground(self.bundle["zones"]["1413"])
        (r0, c0), (r1, c1) = g.square_of_map(0.624, 0.373), g.square_of_map(0.637, 0.386)
        window = [[g.area(r, c) for c in range(c0 - 5, c1 + 6)] for r in range(r0 - 5, r1 + 6)]
        self.assertFalse(terrain.line_clear(window, (5, 5), (r1 - r0 + 5, c1 - c0 + 5)))

    def test_thousand_needles_rope_bridge(self):
        """Over the rope bridge to the west needle: drawn as ground, not a lift (it went round,
        360 yards with an orange part)."""
        ok, yards, _via = self.route("1441", (45.5, 50.5), (42.28, 49.36))
        self.assertTrue(ok)
        self.assertLess(yards, 200)

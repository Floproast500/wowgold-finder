"""Where an NPC or object stands (wowgold/places.py): one of its own spots, never a blend of them.

The bug: Deals -> Buy from vendor pinned Nixxrax Fillamug (Booty Bay) at 27.0, 73.6, a spot made of
the smallest x of one of his spots and the smallest y of another, where "Shaky" Phillipe stands.
forever-db also lists some quest givers at other NPCs' places (Farmer Saldean at Goldshire)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import json  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

from wowgold import foreverdb, learned, places, snapshot  # noqa: E402
from wowgold.db import DB  # noqa: E402

# (continent, world min x, min y, max x, max y): map x runs along the world's -y, map y along -x
STV, ELWYNN, WESTFALL, DUROTAR, ORGRIMMAR, SILITHUS = 1434, 1429, 1436, 1411, 1454, 1451
BOUNDS = {STV: (0, -15422.92, -4160.42, -11168.75, 2220.83),
          ELWYNN: (0, -10254.17, -1935.42, -7939.58, 1535.42),
          WESTFALL: (0, -11733.33, -483.33, -9400.0, 3016.67),
          DUROTAR: (1, -1716.67, -7250.0, 1808.33, -1962.5),
          ORGRIMMAR: (1, 1323.0, -5130.0, 2323.0, -3630.0),   # Durotar's 460,69 is Orgrimmar's 510,757
          SILITHUS: (1, -8000.0, -500.0, -5500.0, 2500.0)}

NIXXRAX, PHILLIPE, SALDEAN, SAURFANG, AUCTIONEER, WOLF = 2832, 2502, 233, 14720, 8669, 1000


def crowd(first, mid, x, y, n, spread=2):
    """n friendly NPCs (ids from first) standing around a spot."""
    return {first + i: {mid: [(x + spread * (i % 3 - 1), y + spread * (i // 3 % 3 - 1))]} for i in range(n)}


def world(spawns, fac=None):
    """creatures for spawns: everyone friendly but those in fac's keys (their own faction)."""
    creatures = {nid: {"id": nid, "fac": "AH"} for nid in spawns}
    creatures.update(fac or {})
    return creatures


class Nixxrax(unittest.TestCase):
    """Two spots across Booty Bay: the one in town wins; no made-up spot in between."""

    def setUp(self):
        self.spawns = {NIXXRAX: {STV: [(408, 736), (270, 772)]},   # the stray first, as forever-db lists it
                       PHILLIPE: {STV: [(409, 736)]}}
        self.spawns.update(crowd(5000, STV, 270, 772, 8))          # Booty Bay's inn and shops
        self.spawns.update(crowd(6000, STV, 410, 737, 1))

    def test_the_town_spot_wins(self):
        pl = places.Places(self.spawns, world(self.spawns), bounds=BOUNDS)
        self.assertEqual(pl.npc(NIXXRAX), (STV, 270, 772))
        self.assertNotEqual(pl.npc(NIXXRAX), (STV, 270, 736))  # the old blend: smallest x and smallest y

    def test_always_one_of_its_own_spots(self):
        pl = places.Places(self.spawns, world(self.spawns))  # also without the maps' sizes
        for nid, by_map in self.spawns.items():
            mid, x, y = pl.npc(nid)
            self.assertIn((x, y), by_map[mid])

    def test_one_spot_none_and_other_maps(self):
        pl = places.Places(self.spawns, world(self.spawns), bounds=BOUNDS)
        self.assertEqual(pl.npc(PHILLIPE), (STV, 409, 736))
        self.assertIsNone(pl.npc(99999))
        self.assertIsNone(pl.npc(NIXXRAX, maps={ELWYNN: "Elwynn Forest"}))


class FarmerSaldean(unittest.TestCase):
    """forever-db lists him at Goldshire (a busy town) and at Farmer Furlbrow's farm too; the game
    server's spawn table has him only at his own farm in Westfall."""

    def setUp(self):
        self.spawns = {SALDEAN: {ELWYNN: [(422, 658)], WESTFALL: [(600, 194), (560, 312)]}}
        self.spawns.update(crowd(5000, ELWYNN, 422, 658, 9))     # Goldshire
        self.spawns.update(crowd(6000, WESTFALL, 600, 194, 2))   # the Furlbrows
        self.spawns.update(crowd(7000, WESTFALL, 560, 312, 1))   # Verna, his wife
        self.homes = {SALDEAN: {(WESTFALL, 560, 312)}}

    def test_the_spot_the_server_agrees_with_wins(self):
        pl = places.Places(self.spawns, world(self.spawns), self.homes, bounds=BOUNDS)
        self.assertEqual(pl.npc(SALDEAN), (WESTFALL, 560, 312))

    def test_without_the_server_table_the_town_wins(self):
        pl = places.Places(self.spawns, world(self.spawns), bounds=BOUNDS)
        self.assertEqual(pl.npc(SALDEAN), (ELWYNN, 422, 658))  # why npc_homes is kept

    def test_your_sighting_wins(self):
        seen = {SALDEAN: (WESTFALL, 561, 315)}
        pl = places.Places(self.spawns, world(self.spawns), self.homes, seen, BOUNDS)
        self.assertEqual(pl.npc(SALDEAN), (WESTFALL, 561, 315))
        self.assertEqual(pl.npc_spots(SALDEAN), [(WESTFALL, 561, 315)])
        # a sighting on a map the caller doesn't want: forever-db's spots there
        self.assertEqual(pl.npc(SALDEAN, maps={ELWYNN: "Elwynn Forest"}), (ELWYNN, 422, 658))


class Saurfang(unittest.TestCase):
    """High Overlord Saurfang: Orgrimmar's gate (on the Orgrimmar map and on Durotar's) and an
    event spot in Silithus, which has more NPCs around it. All three are in the server's table."""

    def setUp(self):
        self.spawns = {SAURFANG: {DUROTAR: [(460, 69)], SILITHUS: [(494, 352)], ORGRIMMAR: [(510, 757)]}}
        self.spawns.update(crowd(5000, ORGRIMMAR, 510, 757, 5))
        self.spawns.update(crowd(6000, DUROTAR, 461, 70, 1))
        self.spawns.update(crowd(7000, SILITHUS, 494, 352, 8))
        self.homes = {SAURFANG: {(DUROTAR, 460, 69), (SILITHUS, 494, 352), (ORGRIMMAR, 510, 757)}}
        self.creatures = world(self.spawns, {SAURFANG: {"id": SAURFANG, "fac": "H"}})

    def test_the_place_listed_most_wins(self):
        pl = places.Places(self.spawns, self.creatures, self.homes, bounds=BOUNDS)
        self.assertEqual(pl.npc(SAURFANG), (ORGRIMMAR, 510, 757))  # the city's own map: more around it
        # without Orgrimmar's map: its copy on Durotar's still counts
        self.assertEqual(pl.npc(SAURFANG, maps={DUROTAR: "Durotar", SILITHUS: "Silithus"}), (DUROTAR, 460, 69))

    def test_the_same_place_needs_the_maps_sizes(self):
        pl = places.Places(self.spawns, self.creatures, self.homes)
        self.assertEqual(pl.npc(SAURFANG), (SILITHUS, 494, 352))  # no sizes: only the crowd counts


class Others(unittest.TestCase):
    def test_hostile_creatures_keep_the_old_order(self):
        """The map with the most spots, then its first: towns and copies don't count."""
        spawns = {WOLF: {ELWYNN: [(422, 658)], WESTFALL: [(200, 200), (210, 210), (220, 220)]}}
        spawns.update(crowd(5000, ELWYNN, 422, 658, 9))
        creatures = world(spawns, {WOLF: {"id": WOLF, "fac": None}})
        pl = places.Places(spawns, creatures, bounds=BOUNDS)
        self.assertEqual(pl.npc(WOLF), (WESTFALL, 200, 200))
        spawns[WOLF] = {ELWYNN: [(800, 800), (422, 658)]}
        self.assertEqual(places.Places(spawns, creatures, bounds=BOUNDS).npc(WOLF), (ELWYNN, 800, 800))

    def test_objects_by_the_town(self):
        spawns = crowd(5000, WESTFALL, 600, 194, 3)
        pl = places.Places(spawns, world(spawns), bounds=BOUNDS)
        self.assertEqual(pl.obj({WESTFALL: [(100, 100), (600, 194)]}), (WESTFALL, 600, 194))
        self.assertEqual(pl.obj({WESTFALL: [(100, 100)]}), (WESTFALL, 100, 100))
        self.assertIsNone(pl.obj(None))

    def test_auctioneers_one_real_spot_per_map(self):
        spawns = {AUCTIONEER: {ORGRIMMAR: [(300, 300), (540, 670)], SILITHUS: [(640, 480)], DUROTAR: [(100, 900)]}}
        spawns.update(crowd(5000, ORGRIMMAR, 300, 300, 6))  # a stray in a busy spot
        homes = {AUCTIONEER: {(ORGRIMMAR, 540, 670), (SILITHUS, 640, 480)}}
        pl = places.Places(spawns, world(spawns), homes, bounds=BOUNDS)
        self.assertEqual(pl.npc_spots(AUCTIONEER), [(ORGRIMMAR, 540, 670), (SILITHUS, 640, 480)])
        # with no server table: the best on every map
        pl = places.Places(spawns, world(spawns), bounds=BOUNDS)
        self.assertEqual(pl.npc_spots(AUCTIONEER), [(ORGRIMMAR, 300, 300), (SILITHUS, 640, 480), (DUROTAR, 100, 900)])


class ServerSpots(unittest.TestCase):
    """npc_homes: forever-db's spots of friendly creatures that sit on the server's spawn points."""

    def umaa(self):
        return {str(i): [mid, b[0], 0, 0, 0, 1, 1, b[1], b[2], -1e6, b[3], b[4], 1e6]
                for i, (mid, b) in enumerate(BOUNDS.items())}

    @staticmethod
    def at(mid, x, y):
        cont, x0, y0, x1, y1 = BOUNDS[mid]
        return [cont, x1 - y / 1000 * (x1 - x0), y1 - x / 1000 * (y1 - y0)]

    def test_homes(self):
        t = {"umaa": self.umaa(),
             "spw_at": {f"c{SALDEAN}": [self.at(WESTFALL, 560, 312)],
                        f"c{AUCTIONEER}": [self.at(ORGRIMMAR, 540, 670) + self.at(SILITHUS, 640, 480)[1:]],
                        f"c{WOLF}": [self.at(ELWYNN, 400, 400)], f"c{PHILLIPE}": [self.at(STV, 409, 736)]}}
        # (id, name, sub, min, max, rank, faction)
        creatures = [(SALDEAN, "Farmer Saldean", None, 12, 12, 0, "A"), (AUCTIONEER, "Auctioneer", None, 1, 1, 0, "H"),
                     (WOLF, "Young Wolf", None, 5, 6, 0, None), (PHILLIPE, '"Shaky" Phillipe', None, 1, 1, 0, "AH")]
        spawns = [(SALDEAN, ELWYNN, 422, 658), (SALDEAN, WESTFALL, 600, 194), (SALDEAN, WESTFALL, 561, 313),
                  (AUCTIONEER, ORGRIMMAR, 300, 300), (AUCTIONEER, ORGRIMMAR, 540, 670), (AUCTIONEER, SILITHUS, 640, 480),
                  (WOLF, ELWYNN, 400, 400), (WOLF, ELWYNN, 500, 500), (PHILLIPE, STV, 409, 736)]
        # Saldean's farm (a map unit off: close enough), the auctioneer's two; not the strays, not a
        # hostile creature's, not one with a single spot (nothing to choose)
        self.assertEqual(sorted(foreverdb.npc_homes(t, creatures, spawns)),
                         [(SALDEAN, WESTFALL, 561, 313), (AUCTIONEER, SILITHUS, 640, 480),
                          (AUCTIONEER, ORGRIMMAR, 540, 670)])

    def test_read_with_the_tables(self):
        raw = json.dumps({"nfac": {str(SALDEAN): "A"},
                          "spw": {f"c{SALDEAN}": [[0, -10000.5, 300.25]], f"c{WOLF}": [[0, 1.0, 2.0]],
                                  "o1731": [[1, 5.0, 6.0]]}}, separators=(",", ":")).encode()
        t = foreverdb.tables(raw, names=(), optional=("nfac", "spw"))
        self.assertEqual(t["spw_at"], {f"c{SALDEAN}": [[0, -10000.5, 300.25]]})  # friendly creatures' spawn points
        self.assertEqual(t["spw"], {f"c{SALDEAN}": [0], f"c{WOLF}": [0], "o1731": [1]})  # which maps (as before)


class Sightings(unittest.TestCase):
    """Where you talked to an NPC (the addon's npcAt): kept per NPC, newest first, never shipped."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = DB(self.tmp / "wowgold.db")

    def tearDown(self):
        self.db.conn.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def save(self, seen, mtime=1000):
        class App:
            db = self.db
        return learned.import_saved(App(), {"npcAt": seen}, mtime)

    def test_import_keeps_the_newest_and_drops_nonsense(self):
        out = self.save({SALDEAN: [WESTFALL, 561, 313, 500], NIXXRAX: [STV, 270, 772],  # (no time: the file's)
                         PHILLIPE: [STV, 1200, 50, 9], 0: [STV, 1, 1, 1], "x": [STV, 1, 1, 1], WOLF: "here",
                         AUCTIONEER: [STV, 5]})
        self.assertEqual(out["npcs_seen"], 2)
        rows = [tuple(r) for r in self.db.q("SELECT npc_id, map_id, x, y, ts FROM npc_seen ORDER BY npc_id")]
        self.assertEqual(rows, [(SALDEAN, WESTFALL, 561, 313, 500), (NIXXRAX, STV, 270, 772, 1000)])
        self.save({SALDEAN: [WESTFALL, 1, 1, 400]})   # an older sighting: kept out
        self.save({NIXXRAX: [STV, 271, 771, 2000]})   # a newer one: replaces it
        self.assertEqual(places.load_seen(self.db), {SALDEAN: (WESTFALL, 561, 313), NIXXRAX: (STV, 271, 771)})
        self.assertEqual(places.load_seen(self.db, maps={STV: 1}), {NIXXRAX: (STV, 271, 771)})

    def test_the_record_switch(self):
        self.save({SALDEAN: [WESTFALL, 561, 313, 500]})
        stamp = places.seen_stamp(self.db)
        self.db.kv_set("records_off", ["recordVendors"])  # switched off in game: not used
        self.assertEqual(places.load_seen(self.db), {})
        self.assertNotEqual(places.seen_stamp(self.db), stamp)
        self.db.kv_set("records_off", [])
        self.assertEqual(places.seen_stamp(self.db), stamp)
        self.save({NIXXRAX: [STV, 270, 772, 600]})
        self.assertNotEqual(places.seen_stamp(self.db), stamp)

    def test_yours_alone(self):
        self.assertIn("npc_seen", snapshot.PERSONAL_TABLES)       # left out of the shared price snapshot
        self.save({SALDEAN: [WESTFALL, 561, 313, 500]})
        pack = learned.make_pack(self.db.conn)                    # nor in the facts pack
        self.assertEqual(set(pack), {"v", "made", "items", "creature_facts", "mob_spells", "loot", "trainers", "vendors"})


if __name__ == "__main__":
    unittest.main()

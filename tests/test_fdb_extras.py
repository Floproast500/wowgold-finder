"""forever-db extras: quest reward items, turn-ins and objectives, container contents (open or
sell), extra creature spots, zone factions and levels, mailboxes, the data's build date."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import json
import tempfile
import time
import unittest
from pathlib import Path

import fdb_fixture

from wowgold import bestiary, containers, farming, foreverdb, staticdata, world
from wowgold.db import DB

ZONES = {1429: "Elwynn Forest", 1436: "Westfall", 1418: "Badlands"}


class FakePrices:
    """Just enough of gathering.Prices: {item: (copper after the cut, proven)}."""

    def __init__(self, units):
        self.units = units

    def unit(self, iid):
        return self.units.get(iid, (0, False))


class Extract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = foreverdb.tables(fdb_fixture.raw())
        cls.rows = foreverdb.extract(cls.t)

    def test_quest_rewards(self):
        rows = set(self.rows["quest_rewards"])
        self.assertIn((3000, 2770, 0), rows)                        # always given
        self.assertTrue({(3000, 2589, 1), (3000, 2592, 1)} <= rows)  # a choice
        self.assertIn((3000, 2318, 1), rows)                        # only recorded in game (rew): a choice
        self.assertNotIn(12584, {r[1] for r in rows})               # never in WoW: Forever (nyi)
        self.assertEqual({r[0] for r in rows}, {3000})              # money-only quests add nothing

    def test_quest_enders_and_objectives(self):
        info = {r[0]: r for r in self.rows["quest_info"]}
        self.assertEqual(json.loads(info[3000][1]), ["c2002"])
        # one line, $N / $C kept for whoever shows it; no objective, no text
        self.assertEqual(info[3000][2], "Kill 15 Defias Thugs for $N the $C. Then come back.")
        self.assertIsNone(info[3002][2])
        self.assertIsNone(info[3001][2])  # a description but no objective: the description isn't used
        # only the objectives are kept in memory while decoding
        self.assertEqual(self.t["qtext"], {"3000": "Kill 15 Defias Thugs for $N the $C.$B$BThen   come back."})

    def test_objective_is_kept_whole(self):
        text = "word " * 200
        out = foreverdb.quest_objective(text)
        self.assertEqual(out, text.strip())  # every word, nothing cut
        self.assertIsNone(foreverdb.quest_objective("   "))

    def test_container_loot(self):
        loot = {(r[0], r[1]): r for r in self.rows["container_loot"]}
        # 25 openings recorded: the recordings alone
        self.assertEqual(loot[(900030, 2589)][2:], (1.0, "rec", 25, 25))
        self.assertEqual(loot[(900030, 900004)][2:], (0.2, "rec", 5, 25))
        # 3 openings: the 1.12 rates of the items nobody recorded (a recorded one would read 33%)
        self.assertEqual(loot[(900020, 2589)][2:4], (0.4, "db"))
        self.assertEqual(loot[(900020, 2770)][2], 0.0)  # in the table, odds unknown
        self.assertNotIn((900020, 2835), loot)

    def test_extra_spots(self):
        # spm: a point on a known spawn isn't counted again; a new place is
        spots = [(s[2], s[3]) for s in self.rows["creature_spawns"] if s[0] == 2004]
        self.assertEqual(len(spots), 5)
        self.assertIn((700, 700), spots)
        self.assertNotIn((801, 801), spots)
        self.assertEqual(foreverdb.spots({"spz": {"c1": {"1": [0, 0]}}, "spm": {"c1": {"1": [5, 5, 100, 100], "2": [1, 2]}}}, "c1"),
                         {"1": [0, 0, 100, 100], "2": [1, 2]})

    def test_zone_info(self):
        z = {r[0]: r for r in self.rows["zone_info"]}
        self.assertEqual(z[1429][1:4], ("A", 1, 10))
        self.assertEqual(z[1418][1:4], ("C", 35, 45))
        self.assertEqual(z[1436][4:], (0, -11733.33, -483.33, -9400, 3016.67))

    def test_mailboxes(self):
        m = {r[0]: r for r in self.rows["mailboxes"]}
        # the smallest zone whose border holds it; map position from the zone's world bounds
        self.assertEqual(m[1][1:4], (1429, 865, 864))
        self.assertEqual(m[2][1:4], (1436, 994, 994))
        self.assertEqual(m[3][1:4], (1418, 40, 60))
        # no creatures around: the zone's faction ('' in a contested zone)
        self.assertEqual((m[1][7], m[3][7]), ("A", ""))

    def test_mailbox_towns(self):
        zones = [(1, "C", 30, 40, 0, 0, 0, 1000, 1000)]  # 1 yard per map unit
        facs = {1: "H", 2: "H", 3: "H", 4: "A", 5: "AH", 6: "AH", 7: "AH", 8: "A", 9: "A", 10: "A"}
        mail = [(1, 1, 100, 100, 0, 0, 0), (2, 1, 500, 500, 0, 0, 0), (3, 1, 900, 900, 0, 0, 0), (4, 1, 300, 900, 0, 0, 0)]
        spawns = [(1, 1, 110, 100), (2, 1, 100, 120), (3, 1, 90, 90), (4, 1, 180, 180),  # a Horde town (an Alliance NPC 113 yd off)
                  (5, 1, 500, 510), (6, 1, 510, 500), (7, 1, 490, 500), (4, 1, 500, 490), (1, 1, 505, 505),  # neutral
                  (8, 1, 300, 910), (9, 1, 310, 900), (10, 1, 290, 905), (4, 1, 305, 895),  # an Alliance town...
                  (1, 1, 300, 970)]  # ...with one Horde NPC 70 yd off
        out = {r[0]: r[-1] for r in foreverdb.mailbox_towns(mail, spawns, facs, zones)}
        self.assertEqual(out, {1: "H", 2: "", 3: "", 4: "A"})

    def test_build(self):
        self.assertEqual(foreverdb.build_info(self.t), {"build": "2026-12-01", "hash": "0123456789abcdef"})
        self.assertEqual(foreverdb.build_info({"meta": {"build": 5}}), {})


class Rewards(unittest.TestCase):
    def test_item_value(self):
        facts = {1: {"sell_price": 50, "binding": "ON_ACQUIRE"}, 2: {"sell_price": 50, "binding": "ON_EQUIP"},
                 3: {"sell_price": 500}}
        prices = FakePrices({1: (9000, True), 2: (9000, True), 3: (100, True)})
        self.assertEqual(world.item_value(prices, facts, 1), (50, True))     # soulbound: a vendor's price
        self.assertEqual(world.item_value(prices, facts, 2), (9000, True))   # bind on equip: the auction house
        self.assertEqual(world.item_value(prices, facts, 3), (500, True))    # never below what a vendor pays
        self.assertEqual(world.item_value(prices, facts, 4), (0, False))

    def test_reward_value(self):
        values = {1: (100, True), 2: (300, False), 3: (200, True)}
        total, items = world.reward_value([(1, 0), (2, 1), (3, 1)], lambda i: values[i])
        self.assertEqual(total, 400)  # the fixed one and the best choice
        self.assertEqual([(x["item_id"], x.get("best", False)) for x in items], [(1, False), (2, True), (3, False)])
        self.assertEqual(world.reward_value([], lambda i: (0, False)), (0, []))

    def test_quest_text(self):
        t = "Hail, $N the $c.$B$BYou, $r, $Gbrother:sister; - well   done."
        self.assertEqual(world.quest_text(t, "Brumboldt", "Warrior", "Orc", female=False),
                         "Hail, Brumboldt the warrior. You, Orc, brother - well done.")
        self.assertEqual(world.quest_text(t, female=True), "Hail, you the adventurer. You, adventurer, sister - well done.")
        self.assertIn("brother/sister", world.quest_text(t))

    def test_quests_by_gold(self):
        db = DB(Path(tempfile.mkdtemp()) / "q.db")
        foreverdb.store(db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
        data, qs = bestiary.load(db), world.load_quests(db)
        values = {2770: (1000, True), 2589: (5000, True), 2592: (800, False), 2318: (40, True)}
        more = {"rewards": world.load_quest_rewards(db), "info": world.load_quest_info(db),
                "value": lambda i: values.get(i, (0, False)),
                "text": lambda t: world.quest_text(t, "Brumboldt", "Warrior")}
        rows = world.quests(qs, data, ZONES, "alliance", 10, world.load_quest_reqs(db), more=more, sort="gold")
        top = rows[0]
        self.assertEqual(top["name"], "The Defias Brotherhood")
        self.assertEqual((top["money"], top["items_value"], top["gold"]), (600, 6000, 6600))
        self.assertEqual(top["gold_h"], round(6600 * 3600 / 900))  # took players 15 minutes
        self.assertEqual([x["item_id"] for x in top["rewards"] if x.get("best")], [2589])
        self.assertEqual((top["ender"]["name"], top["ender"]["map"]), ("Stormwind Guard", 1429))
        self.assertEqual(top["objective"], "Kill 15 Defias Thugs for Brumboldt the warrior. Then come back.")
        golds = [r["gold"] for r in rows if not r["later"]]
        self.assertEqual(golds, sorted(golds, reverse=True))
        # by XP (the default) the list is the same, in XP order; no reward data: gold is the money
        xp = world.quests(qs, data, ZONES, "alliance", 10, world.load_quest_reqs(db))
        self.assertEqual({r["id"] for r in xp}, {r["id"] for r in rows})
        plain = next(r for r in xp if r["id"] == 3000)
        self.assertEqual((plain["gold"], plain["items_value"], plain["ender"]), (600, 0, None))
        # I6: a turn-in that pays money and no XP (Alterac Valley supplies...) is listed by gold only
        supplies = dict(next(q for q in qs if q["id"] == 3000), id=3999, name="Supplies to Repeat", xp=0, money=9000)
        by_gold = world.quests(qs + [supplies], data, ZONES, "alliance", 10, world.load_quest_reqs(db), sort="gold")
        self.assertEqual((by_gold[0]["id"], by_gold[0]["repeat"], by_gold[0]["xp"]), (3999, True, 0))
        self.assertFalse(any(r["repeat"] for r in by_gold[1:]))
        by_xp = world.quests(qs + [supplies], data, ZONES, "alliance", 10, world.load_quest_reqs(db))
        self.assertNotIn(3999, {r["id"] for r in by_xp})
        every = world.quests(qs + [supplies], data, ZONES, "alliance", 10, world.load_quest_reqs(db), every=True)
        self.assertIn(3999, {r["id"] for r in every})  # the addon gets it and lists it by gold
        nothing = dict(supplies, id=3998, money=0)      # no XP and no money: never listed
        self.assertNotIn(3998, {r["id"] for r in world.quests(qs + [nothing], data, ZONES, "alliance", 10, sort="gold",
                                                                every=True)})


class Containers(unittest.TestCase):
    def test_open_or_sell(self):
        loot = {10: [(1, 0.5, "db", None, None), (2, 0.0, "db", None, None)],   # a clam: half a pearl
                20: [(1, 0.1, "rec", 3, 30)],                                  # a lockbox
                30: [(2, 0.0, "db", None, None)]}                               # nothing known: no verdict
        facts = {10: {"name": "Big Clam", "sell_price": 10}, 20: {"name": "Iron Lockbox", "sell_price": 600},
                 1: {"name": "Pearl"}}
        v = containers.verdicts(FakePrices({1: (2000, True)}), facts, loot)
        self.assertEqual((v[10]["inside"], v[10]["sell"], v[10]["verdict"], v[10]["unknown"]), (1000, 10, "open", 1))
        self.assertEqual((v[20]["inside"], v[20]["verdict"], v[20]["locked"], v[20]["src"], v[20]["opens"]),
                         (200, "sell", True, "rec", 30))
        self.assertNotIn(30, v)
        self.assertEqual(v[10]["contents"][0]["name"], "Pearl")
        # a locked box counts opened only for a class that opens it (a Rogue); unknown class: not
        self.assertEqual(containers.opened_values(v), {10: 1000})
        self.assertEqual(containers.opened_values(v, 1), {10: 1000})
        self.assertEqual(containers.opened_values(v, containers.ROGUE), {10: 1000, 20: 200})

    def test_farming_values_a_container_at_the_better(self):
        prices = FakePrices({10: (40, True)})
        items = {10: {"name": "Big Clam", "sell_price": 10}}
        self.assertEqual(farming._unit(prices, items, 10, (), {10: 1000}), (1000, False, "goods"))  # open it
        self.assertEqual(farming._unit(prices, items, 10, (), {10: 5}), (40, True, "goods"))        # sell it
        self.assertEqual(farming._unit(prices, items, 10), (40, True, "goods"))


class Zones(unittest.TestCase):
    ZINFO = {1: {"faction": "C", "lo": 30, "hi": 45, "cont": 0, "bounds": [0, 0, 1000, 1000]},
             2: {"faction": "A", "lo": 35, "hi": 40, "cont": 0, "bounds": [0, 1000, 1000, 2000]},
             3: {"faction": "H", "lo": 1, "hi": 10, "cont": 1, "bounds": [0, 0, 1000, 1000]}}
    NAMES = {1: "Stranglethorn Vale", 2: "Duskwood", 3: "Durotar"}

    def test_flags(self):
        self.assertEqual(world.zone_flag(self.ZINFO, 1, "horde"), "contested")
        self.assertEqual(world.zone_flag(self.ZINFO, 2, "horde"), "Alliance land")
        self.assertIsNone(world.zone_flag(self.ZINFO, 2, "alliance"))
        self.assertEqual(world.zone_flag(self.ZINFO, 3, "alliance"), "Horde land")
        self.assertIsNone(world.zone_flag(self.ZINFO, 99, "horde"))
        self.assertEqual(world.zone_levels(self.ZINFO, 1), [30, 45])

    def test_zones_for_level(self):
        out = world.zones_for_level(self.ZINFO, self.NAMES, 37, "horde")
        self.assertEqual([(z["zone"], z["flag"]) for z in out], [("Duskwood", "Alliance land"), ("Stranglethorn Vale", "contested")])
        self.assertEqual(world.zones_for_level(self.ZINFO, self.NAMES, 60, "horde"), [])

    def test_nearest_mailbox(self):
        mail = [{"map": 1, "x": 0, "y": 0, "cont": 0, "wx": 1000, "wy": 1000, "faction": "A"},    # an Alliance town
                {"map": 1, "x": 900, "y": 900, "cont": 0, "wx": 100, "wy": 100, "faction": ""},  # neutral
                {"map": 2, "x": 500, "y": 900, "cont": 0, "wx": 100, "wy": 1500, "faction": "H"},
                {"map": 3, "x": 500, "y": 500, "cont": 1, "wx": 500, "wy": 500, "faction": "H"}]
        loop = [(10, 10), (20, 20)]  # by the Alliance town's mailbox
        mb = world.nearest_mailbox(self.ZINFO, mail, self.NAMES, 1, loop, "horde")
        self.assertEqual((mb["map_id"], mb["x"], mb["zone"]), (1, 900, "Stranglethorn Vale"))  # never the other faction's
        self.assertEqual(world.nearest_mailbox(self.ZINFO, mail, self.NAMES, 1, loop, "alliance")["x"], 0)
        # the same zone's mailbox first, even when another zone's is nearer as the crow flies
        mb = world.nearest_mailbox(self.ZINFO, mail[:2] + mail[2:3], self.NAMES, 2, [(900, 500)], "horde")
        self.assertEqual(mb["map_id"], 2)
        self.assertIsNone(world.nearest_mailbox(self.ZINFO, mail, self.NAMES, 99, loop, "horde"))
        self.assertIsNone(world.nearest_mailbox(self.ZINFO, [], self.NAMES, 1, loop, "horde"))

    def test_world_position(self):
        self.assertEqual(world.to_world(self.ZINFO[2], 0, 0), (1000, 2000))
        self.assertEqual(world.to_world(self.ZINFO[2], 1000, 1000), (0, 1000))


class ClientItems(unittest.TestCase):
    def test_facts_with_the_api_winning(self):
        db = DB(Path(tempfile.mkdtemp()) / "c.db")
        db.many("INSERT INTO client_items (id, name, quality, sell_price, binding, locked) VALUES (?,?,?,?,?,?)", [
            (1, "Pearl", "UNCOMMON", 500, None, 0), (2, "Iron Lockbox", "COMMON", 0, None, 1),
            (3, "Quest Sword", "UNCOMMON", 120, "QUEST", 0)])
        items = {1: {"name": "Pearl", "sell_price": 600, "binding": None, "source": "api"},
                 3: {"name": "Item #3", "sell_price": 0, "source": "missing"}}
        f = staticdata.load_item_facts(db, items)
        self.assertEqual(f[1]["sell_price"], 600)
        self.assertTrue(f[2]["locked"])
        self.assertEqual((f[3]["name"], f[3]["sell_price"], f[3]["binding"]), ("Quest Sword", 120, "QUEST"))


class AppViews(unittest.TestCase):
    """The app's quest, container and zone views on the fixture (no auction data: values are 0)."""

    @classmethod
    def setUpClass(cls):
        from unittest import mock
        from wowgold import config
        from wowgold.app import App
        # its own database: other test modules may have pointed config.DB_PATH at theirs
        with mock.patch.object(config, "DB_PATH", Path(tempfile.mkdtemp(prefix="wowgold-fdbx-")) / "app.db"):
            cls.app = App()
        foreverdb.store(cls.app.db, foreverdb.extract(foreverdb.tables(fdb_fixture.raw())))
        cls.app.db.kv_set("foreverdb_meta", {"fetched_at": int(time.time()), "v": foreverdb.DATA_VERSION,
                                             "build": "2026-12-01", "hash": "0123456789abcdef"})
        cls.p = cls.app.profile("local")

    def test_quests_and_zones(self):
        q = self.app.run_quests(self.p, 10, sort="gold")
        self.assertEqual(q["sort"], "gold")
        row = next(r for r in q["rows"] if r["id"] == 3000)
        self.assertEqual(row["ender"]["name"], "Stormwind Guard")
        self.assertNotIn("$N", row["objective"])  # filled in for the page
        self.assertTrue({it["name"] for it in row["rewards"]})
        raw = next(r for r in self.app.run_quests(self.p, 10, raw_text=True)["rows"] if r["id"] == 3000)
        self.assertIn("$N", raw["objective"])     # kept for the addon
        zones = [(z["zone"], z["flag"]) for z in q["zones_for_level"]]
        self.assertIn(("Elwynn Forest", None if self.p["faction"] == "alliance" else "Alliance land"), zones)

    def test_containers(self):
        rows = {r["item_id"]: r for r in self.app.run_containers(self.p)["rows"]}
        self.assertEqual(set(rows), {900020, 900030})
        self.assertEqual((rows[900030]["src"], rows[900020]["unknown"]), ("rec", 1))

    def test_routes_and_farming_carry_flags_and_mailboxes(self):
        g = self.app.run_gathering(self.p)
        for r in g["routes"]:
            self.assertIn("zone_flag", r)
            self.assertEqual(r["mailbox"]["map_id"], r["map_id"])  # every fixture zone has its own mailbox
        f = self.app.run_farming(self.p, 10)
        self.assertTrue(f["rows"])
        self.assertTrue(all(r.get("mailbox") for r in f["rows"]))
        self.assertTrue(f["zones_for_level"])

    def test_status_has_the_build(self):
        self.assertEqual(self.app.status("local")["foreverdb"]["build"], "2026-12-01")


if __name__ == "__main__":
    unittest.main()

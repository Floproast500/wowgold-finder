"""The item view's three sections (BUILD_PLAN §8): Used in, Drops in and the item's text.

Blizzard's item text (the flavor and Use:/Equip: lines its answer carries, never worked out from spell
tables) kept with each item and asked again for items fetched before; the text your addon reads in game
(first of all); the line of plain facts for an item with none; where a recipe is learned, in words.
The numbers the game shows are checked against the app's in test_pipeline (the addon harness)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401,E402  (must come first: keeps tests away from your real data/)
import json  # noqa: E402
import sqlite3  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

from wowgold import addon, bestiary, feed, itemview, staticdata  # noqa: E402
from wowgold.blizzard import ApiError  # noqa: E402
from wowgold.db import DB  # noqa: E402


def fresh_db():
    return DB(Path(tempfile.mkdtemp(prefix="wowgold-itemview-")) / "w.db")


def answer(iid, **kw):
    d = {"id": iid, "name": f"Thing {iid}", "quality": {"type": "COMMON"}, "level": 5, "required_level": 1,
         "item_class": {"name": "Trade Goods"}, "item_subclass": {"name": "Cloth"}, "sell_price": 3}
    d.update(kw)
    return d


class FakeClient:
    """Blizzard's item answers by namespace ({kind: {item: answer or HTTP status}})."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def get_json(self, path, kind):
        iid = int(path.rsplit("/", 1)[1])
        self.asked.append((iid, kind))
        a = self.answers.get(kind, {}).get(iid, 404)
        if isinstance(a, int):
            raise ApiError(a, path)
        return a

    def get_many(self, jobs, fn, workers=6):
        out = {}
        for j in jobs:
            try:
                out[j] = fn(j)
            except Exception as e:  # noqa: BLE001 - as the real one: the exception is the result
                out[j] = e
        return out


class ItemText(unittest.TestCase):
    def test_the_game_text_in_blizzards_answer(self):
        d = answer(159, description="Clear water.", preview_item={
            "spells": [{"spell": {"id": 430}, "description": "Use: Restores 151 mana over 18 sec."},
                       {"description": "Use: Restores 151 mana over 18 sec."}],  # (said twice: kept once)
            "inventory_type": {"type": "NON_EQUIP"}})
        self.assertEqual(json.loads(staticdata.item_text(d)),
                         {"d": "Clear water.", "s": ["Use: Restores 151 mana over 18 sec."], "inv": "NON_EQUIP"})
        self.assertEqual(staticdata.item_text(answer(2589)), "{}")
        row = staticdata.parse_item(answer(2589, preview_item={"description": "Woven."}), "forever")
        self.assertEqual((len(row), row[12], json.loads(row[-1])), (15, "forever", {"d": "Woven."}))

    def test_older_items_are_asked_again_forever_first(self):
        db = fresh_db()
        old = int(time.time()) - 86400
        with db.tx():
            for iid, src, text in ((1, "classic", None), (2, "forever", None), (3, "forever", None),
                                   (4, "forever", '{"d":"Kept."}'), (5, "missing", None), (6, "forever", None)):
                db.x("INSERT INTO items (id, name, source, fetched_at, text) VALUES (?,?,?,?,?)",
                     (iid, f"Thing {iid}", src, old, text))
        client = FakeClient({"static": {2: answer(2, description="Old and worn."), 6: 500},
                             "static-classic1x": {1: answer(1, preview_item={"spells": [{"description": "Equip: +1."}]})}})
        said = []
        # the ones on an auction house or in a recipe first (3), WoW: Forever's before Classic Era's
        self.assertEqual(staticdata.backfill_item_text(client, db, ids=[3], limit=3, log=said.append), 3)
        self.assertEqual([a[0] for a in client.asked], [3, 2, 6])
        self.assertEqual(db.scalar("SELECT text FROM items WHERE id=3"), "{}")  # gone from the API: asked no more
        self.assertEqual(json.loads(db.scalar("SELECT text FROM items WHERE id=2")), {"d": "Old and worn."})
        self.assertIsNone(db.scalar("SELECT text FROM items WHERE id=6"))  # failed: asked again next time
        self.assertEqual(db.scalar("SELECT text FROM items WHERE id=4"), '{"d":"Kept."}')
        self.assertEqual(len(said), 1)
        self.assertIn("asked 3 items again: 1 with flavor text", said[0])
        self.assertIn("1 gone from the API, 1 failed; 2 still to ask", said[0])
        client.asked.clear()
        self.assertEqual(staticdata.backfill_item_text(client, db, limit=5, log=said.append), 2)
        self.assertEqual(client.asked, [(6, "static"), (1, "static-classic1x")])  # each in its own namespace
        self.assertEqual(json.loads(db.scalar("SELECT text FROM items WHERE id=1")), {"s": ["Equip: +1."]})
        self.assertEqual(db.scalar("SELECT source FROM items WHERE id=1"), "classic")
        self.assertEqual(len(said), 1)  # (the count is logged once)
        self.assertEqual(staticdata.backfill_item_text(client, db, limit=0), 0)

    def test_an_older_database_gets_the_new_columns(self):
        path = Path(tempfile.mkdtemp(prefix="wowgold-itemview-")) / "old.db"
        DB(path).conn.close()
        con = sqlite3.connect(str(path))
        con.execute("ALTER TABLE items DROP COLUMN text")
        con.execute("ALTER TABLE client_items DROP COLUMN description")
        con.execute("ALTER TABLE client_items DROP COLUMN inv_type")
        con.execute("DROP TABLE item_text_seen")
        con.commit()
        con.close()
        db = DB(path)
        cols = {t: {r[1] for r in db.rows(f"PRAGMA table_info({t})")} for t in ("items", "client_items", "item_text_seen")}
        self.assertIn("text", cols["items"])
        self.assertTrue({"description", "inv_type"} <= cols["client_items"])
        self.assertEqual(cols["item_text_seen"], {"item_id", "lines", "ts", "src"})

    def test_the_shared_prices_carry_the_text(self):
        """A copy without a key gets the text the feed's collector asked for (items: newer rows win)."""
        base_path = Path(tempfile.mkdtemp(prefix="wowgold-itemview-")) / "base.db"
        base, mine = DB(base_path), fresh_db()
        now = int(time.time())
        base.x("INSERT INTO items (id, name, source, fetched_at, text) VALUES (159, 'Refreshing Spring Water', "
               "'forever', ?, '{\"d\":\"Clear.\"}')", (now,))
        base.conn.commit()
        base.conn.close()
        mine.x("INSERT INTO items (id, name, source, fetched_at) VALUES (159, 'Refreshing Spring Water', 'forever', ?)",
               (now - 86400,))
        self.assertEqual(feed.merge_static(mine, base_path), 1)
        self.assertEqual(mine.scalar("SELECT text FROM items WHERE id=159"), '{"d":"Clear."}')


class GameText(unittest.TestCase):
    """What your addon read in game: plain lines only, kept as the game shows them."""

    def test_import(self):
        app = type("App", (), {"db": fresh_db()})()
        texts = {2770: [[37, '"Raw copper."']], 118: {1: [44, "Use: Heals."], 2: [37, '"Red."']}, 2589: [],
                 5: [[44, ""]], 6: [["x", "bad"]], "7": [[37, "a key that isn't a number"]], 8: "nope",
                 9: [[44, "x" * 1000]] + [[37, "y"]] * 20}
        self.assertEqual(addon.import_texts(app, texts, 1000), 4)
        got = dict(app.db.rows("SELECT item_id, lines FROM item_text_seen"))
        self.assertEqual(json.loads(got[2770]), [[37, '"Raw copper."']])
        self.assertEqual(json.loads(got[118]), [[44, "Use: Heals."], [37, '"Red."']])
        self.assertEqual(json.loads(got[2589]), [])  # the game shows none: so the app hears
        lines = json.loads(got[9])
        self.assertEqual((len(lines), len(lines[0][1])), (addon.TEXT_LINES, addon.TEXT_CHARS))
        self.assertNotIn(5, got)  # (an empty line: something odd, read again)
        self.assertEqual(app.db.scalar("SELECT src FROM item_text_seen WHERE item_id=2770"), "mine")
        self.assertEqual(addon.import_texts(app, None, 1000), 0)

    def test_which_text_the_item_view_shows(self):
        """Yours from the game, else Blizzard's WoW: Forever answer, else Classic Era's (said so), else
        the game client's flavor text, else a line of facts."""
        db = fresh_db()
        app = type("App", (), {"db": db})()
        with db.tx():
            db.x("INSERT INTO items (id, name, source, text) VALUES (1, 'A', 'forever', ?)",
                 (json.dumps({"d": "Forever flavor.", "s": ["Use: Forever."]}),))
            db.x("INSERT INTO items (id, name, source, text) VALUES (2, 'B', 'classic', '{\"d\":\"Classic flavor.\"}')")
            db.x("INSERT INTO items (id, name, source, text) VALUES (3, 'C', 'forever', '{}')")
            db.x("INSERT INTO client_items (id, name, description) VALUES (3, 'C', 'Client flavor.')")
            db.x("INSERT INTO items (id, name, source, text) VALUES (4, 'D', 'forever', '{}')")
            db.x("INSERT INTO item_text_seen VALUES (1, ?, 1, 'mine')", (json.dumps([[44, "Use: In game."]]),))
            db.x("INSERT INTO item_text_seen VALUES (2, '[]', 1, 'mine')")
        desc = itemview.description
        self.assertEqual(desc(app, {}, 1), {"lines": ["Use: In game."], "kind": "game", "note": None})
        self.assertEqual(desc(app, {}, 2), {"lines": ['"Classic flavor."'], "kind": "classic", "note": itemview.CLASSIC_NOTE})
        self.assertEqual(desc(app, {}, 3), {"lines": ['"Client flavor."'], "kind": "client", "note": None})
        with mock.patch.object(itemview, "item_facts", return_value={"cls": "Trade Goods", "sub": "Cloth", "sell": 13}):
            self.assertEqual(desc(app, {}, 4), {"lines": ["Cloth. Merchants pay 13c."], "kind": "facts", "note": None})
        db.x("DELETE FROM item_text_seen WHERE item_id=1")
        self.assertEqual(desc(app, {}, 1)["lines"], ["Use: Forever.", '"Forever flavor."'])
        self.assertEqual(itemview.untexted(app, [1, 2, 3, "x"]), [1, 3])


class Words(unittest.TestCase):
    def test_fact_line(self):
        f = itemview.fact_line
        self.assertEqual(f({"cls": "Trade Goods", "sub": "Cloth", "uses": 23, "profs": ["Tailoring", "First Aid"]}),
                         "Cloth: a material in 23 recipes (Tailoring, First Aid).")
        self.assertEqual(f({"cls": "Trade Goods", "sub": "Metal & Stone", "uses": 64,
                            "profs": ["Blacksmithing", "Engineering", "Mining", "Jewelcrafting"]}),
                         "Metal & Stone: a material in 64 recipes (Blacksmithing, Engineering, Mining and 1 more).")
        self.assertEqual(f({"quality": "POOR", "sell": 105}), "Junk: merchants pay 1s 5c.")
        self.assertEqual(f({"quality": "POOR"}), "Junk: no merchant buys it.")
        self.assertEqual(f({"quality": "UNCOMMON", "cls": "Armor", "sub": "Leather", "slot": "CHEST", "ilvl": 25, "req": 20}),
                         "Uncommon leather chest, item level 25, requires level 20.")
        self.assertEqual(f({"quality": "RARE", "cls": "Armor", "sub": "Miscellaneous", "slot": "FINGER", "ilvl": 40}),
                         "Rare ring, item level 40.")
        self.assertEqual(f({"quality": "EPIC", "cls": "Weapon", "sub": "Staves", "req": 55}), "Epic staff, requires level 55.")
        self.assertEqual(f({"cls": "Consumable", "sub": "Potion", "req": 5, "sell": 10}),
                         "Potion, requires level 5. Merchants pay 10c.")
        self.assertEqual(f({"cls": "Recipe", "sub": "Tailoring", "sell": 12000}), "Tailoring recipe. Merchants pay 1g 20s.")
        self.assertEqual(f({"cls": "Trade Goods", "sub": "Other"}), "Trade Goods. No merchant buys it.")
        self.assertIsNone(f({}))
        self.assertEqual([itemview.slot_of(x) for x in ("INVTYPE_ROBE", "TWOHWEAPON", 5, None)], ["ROBE", "2HWEAPON", "CHEST", None])
        self.assertEqual([itemview.money_text(c) for c in (0, 7, 105, 12000, 1234567)], ["0c", "7c", "1s 5c", "1g 20s", "123g 45s"])

    def test_where_a_recipe_is_learned(self):
        w = itemview.where_text
        self.assertEqual(w({"how": "trainer"}, {"name": "Brogun Stoneshield", "zone": "Ironforge"}),
                         "Trainer: Brogun Stoneshield, Ironforge")
        self.assertEqual(w({"how": "trainer"}), "From a trainer")
        self.assertEqual([w({"how": h}) for h in ("quest", "auto", "missing")],
                         ["From a quest", "Learned with the profession", "Not on Forever"])
        self.assertEqual(w({"how": "item", "item": 9303, "where": "Drops from Hogger (2.0%, verified)"},
                           names={9303: "Recipe: Transmute Tin to Silver"}),
                         "Recipe: Transmute Tin to Silver, drops from Hogger (2.0%, verified)")
        self.assertEqual(w({"how": "item", "item": 9303}), "Item #9303")
        self.assertEqual([w(None), w({"how": None})], ["Source unknown", "Source unknown"])

    def test_drop_rows_order_and_titles(self):
        rows = [{"kind": "mining", "verified": False, "per10k": 9000, "weight": 3, "name": "b"},
                {"kind": "zone", "verified": True, "per10k": 100, "weight": 1, "name": "c"},
                {"kind": "zone", "verified": False, "per10k": 9000, "weight": 5, "name": "a"},
                {"kind": "level", "verified": False, "per10k": 5, "weight": 1, "name": "d"}]
        self.assertEqual([r["name"] for r in sorted(rows, key=itemview.drops_order)], ["d", "c", "a", "b"])
        self.assertEqual([itemview.row_title("Westfall", "zone"), itemview.row_title("Deadmines", "dungeon")],
                         ["Westfall", "Deadmines (dungeon)"])


class GeoApp:
    """Just what static_drops reads: a database and the gathering geography."""

    def __init__(self, geo):
        self.db, self._geo = fresh_db(), geo

    def geo(self):
        return self._geo

    def cached(self, key, compute, keep=0):
        return compute()

    def _fdb_key(self):
        return "test"


class StaticDrops(unittest.TestCase):
    def test_a_source_once_a_zone_by_its_name_and_rate(self):
        """Drops in's hover names a pool, node or creature to skin once a zone: forever-db has several of
        one name (pools, creatures); those of one rate are one line, their spots added up, and a
        different rate stays its own line."""
        coyote = {"name": "Coyote"}
        app = GeoApp({"zones": {1436: {"name": "Westfall"}}, "zone_by_name": {}, "nodes": {}, "loot": {}, "spawns": {},
                      "pool_spawns": {1436: [(1, 0, 0), (1, 1, 1), (2, 5, 5)]},
                      "pools": {o: {"name": "Oily Blackmouth School", "loot": {6358: 0.85}} for o in (1, 2)},
                      "npc_spawns": {1436: {10: 4, 11: 2, 12: 3}},
                      "skins": {10: [(2318, 0.4)], 11: [(2318, 0.4)], 12: [(2318, 0.3)]},
                      "npcs": {10: coyote, 11: coyote, 12: coyote}})
        rows = itemview.static_drops(app)["by_item"]
        fish, = rows[6358]
        self.assertEqual((fish["kind"], fish["spots"], fish["lines"]),
                         ("fishing", 3, [itemview.source_line("Oily Blackmouth School", 8500, "a catch", n=3)]))
        skin, = rows[2318]
        self.assertEqual((skin["kind"], skin["npc"], skin["spots"], skin["lines"]),
                         ("skinning", 10, 9, [itemview.source_line("Coyote", 4000, "a skin"),
                                              itemview.source_line("Coyote", 3000, "a skin")]))
        self.assertEqual(itemview.source_line("Open water", 500, "a catch", " (skill 75)"),
                         f"Open water: {bestiary.classic_text(500)} a catch (skill 75)")


if __name__ == "__main__":
    unittest.main()

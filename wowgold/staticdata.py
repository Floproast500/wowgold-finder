"""Game data that rarely changes: items, professions, recipes and recipe skill levels.

Items, professions and recipes come from the official API (static-forever namespace).
Recipe skill thresholds are not in the API, so they come from the game client's
SkillLineAbility table via wago.tools. The API recipe ID equals SkillLineAbility.ID.
"""
import csv
import gzip
import io
import json
import time
import urllib.request
import zlib

from . import config
from .blizzard import ApiError

ITEM_REFRESH_DAYS = 30
MISSING_RETRY_DAYS = 1   # items Blizzard didn't know: try again daily
CLASSIC_RETRY_DAYS = 7   # items only found in Classic Era data: check Forever again weekly
THRESHOLD_REFRESH_DAYS = 7
NO_VENDOR_VALUE = 0x1000  # ItemSparse Flags_1: "can't be sold to a vendor"


def _name(v):
    if isinstance(v, dict):  # localized object when no locale was sent
        return v.get("en_US") or next(iter(v.values()), None)
    return v


def _ref_id(v):
    return v.get("id") if isinstance(v, dict) else None


# ---- items ----------------------------------------------------------------------

def item_text(d):
    """The game text in Blizzard's item answer, as the server renders it (never worked out from the
    client's spell tables: their numbers can be wrong for WoW: Forever), as JSON: {"d": the flavor
    text, "s": its Use: / Equip: / Chance on hit: lines, "inv": its slot (inventory type)}; "{}" when
    it has none. A field the answer lacks is left out (which ones WoW: Forever's namespace fills isn't
    documented)."""
    preview = d.get("preview_item") if isinstance(d.get("preview_item"), dict) else {}
    out = {}
    flavor = _name(d.get("description")) or _name(preview.get("description"))
    if isinstance(flavor, str) and flavor.strip():
        out["d"] = flavor.strip()
    lines = []
    for sp in preview.get("spells") or ():
        t = _name(sp.get("description")) if isinstance(sp, dict) else None
        if isinstance(t, str) and t.strip() and t.strip() not in lines:
            lines.append(t.strip())
    if lines:
        out["s"] = lines
    inv = d.get("inventory_type") if isinstance(d.get("inventory_type"), dict) else preview.get("inventory_type")
    inv = inv.get("type") if isinstance(inv, dict) else None
    if isinstance(inv, str) and inv:
        out["inv"] = inv
    return json.dumps(out, separators=(",", ":"), ensure_ascii=False)


def parse_item(d, source):
    preview = d.get("preview_item") or {}
    return (
        d["id"],
        _name(d.get("name")) or f"Item #{d['id']}",
        ((d.get("quality") or {}).get("type") or "COMMON").upper(),
        d.get("level"),
        d.get("required_level"),
        _name((d.get("item_class") or {}).get("name")),
        _name((d.get("item_subclass") or {}).get("name")),
        int(d.get("sell_price") or 0),
        int(d.get("purchase_price") or 0),
        int(d.get("purchase_quantity") or 1),
        (preview.get("binding") or {}).get("type"),
        1 if d.get("is_stackable") else 0,
        source,
        int(time.time()),
        item_text(d),
    )


ITEM_COLUMNS = ("id, name, quality, level, required_level, item_class, item_subclass, sell_price, purchase_price, "
                "purchase_quantity, binding, stackable, source, fetched_at")
ITEM_INSERT = f"INSERT OR REPLACE INTO items ({ITEM_COLUMNS}, text) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"


def missing_item_ids(db, ids):
    """Item ids that need (re)fetching: unknown ones, 'missing' ones after a day, and ones
    we only have Classic Era data for after a week (Blizzard keeps adding Forever data)."""
    if not ids:
        return []
    now = time.time()
    # (named from community data: still ask Blizzard weekly, for vendor prices and binding)
    retry_after = {"missing": MISSING_RETRY_DAYS, "classic": CLASSIC_RETRY_DAYS,
                   "forever-db": CLASSIC_RETRY_DAYS}
    have = set()
    ids = list(set(ids))
    for i in range(0, len(ids), 900):
        chunk = ids[i:i + 900]
        for iid, source, fetched in db.rows(
                f"SELECT id, source, fetched_at FROM items WHERE id IN ({','.join('?' * len(chunk))})", chunk):
            days = retry_after.get(source)
            if days is None or fetched > now - days * 86400:
                have.add(iid)
    return [i for i in ids if i not in have]


def sync_items(client, db, ids, progress=None):
    """Fetch item metadata for ids we don't know yet. Many Forever items 404 in the
    static-forever namespace, so fall back to the Classic Era namespace."""
    todo = missing_item_ids(db, ids)
    if not todo:
        return 0

    def fetch(iid):
        for kind, source in (("static", "forever"), ("static-classic1x", "classic")):
            try:
                return parse_item(client.get_json(f"/data/wow/item/{iid}", kind), source)
            except ApiError as e:
                if e.status != 404:
                    raise
        return (iid, f"Item #{iid}", "COMMON", None, None, None, None, 0, 0, 1, None, 0,
                "missing", int(time.time()), None)

    # save in batches so progress survives a restart and names appear as they arrive
    saved, first_error = 0, None
    for start in range(0, len(todo), 500):
        batch = todo[start:start + 500]

        def batch_progress(done, _total, base=start):
            if progress:
                progress(base + done, len(todo))

        results = client.get_many(batch, fetch, workers=12, progress=batch_progress)
        rows = [r for r in results.values() if not isinstance(r, Exception)]
        first_error = first_error or next((r for r in results.values() if isinstance(r, Exception)), None)
        with db.tx():
            db.many(ITEM_INSERT, rows)
        saved += len(rows)
    if first_error and not saved:
        raise first_error
    from . import foreverdb
    foreverdb.apply_item_names(db)  # names for the ones Blizzard doesn't know
    return saved


TEXT_BACKFILL = 750  # items asked again an hour for the game text older answers didn't keep (~18,000: a day)


def backfill_item_text(client, db, ids=(), limit=TEXT_BACKFILL, log=None):
    """Items Blizzard's API answered before the app kept the game text in the answer (items.text
    NULL; such items are never asked again otherwise): ask the same namespace again (WoW: Forever's,
    or Classic Era's for the items only it knows) for up to `limit` of them, WoW: Forever's and the
    ones in ids (on an auction house, in a recipe) first. The first batch logs a one-line count of
    what came back. A lookup that fails is tried again next time. -> items asked."""
    src = dict(db.rows("SELECT id, source FROM items WHERE source IN ('forever', 'classic') AND text IS NULL"))
    first = set(ids or ())
    todo = sorted(src, key=lambda i: (src[i] != "forever", i not in first, i))[:max(0, limit)]
    if not todo:
        return 0

    def fetch(iid):
        kind = "static" if src[iid] == "forever" else "static-classic1x"
        return parse_item(client.get_json(f"/data/wow/item/{iid}", kind), src[iid])

    results = client.get_many(todo, fetch, workers=6)
    got = [r for r in results.values() if not isinstance(r, Exception)]
    gone = [(iid,) for iid, r in results.items() if isinstance(r, ApiError) and r.status == 404]
    with db.tx():
        db.many(ITEM_INSERT, got)
        db.many("UPDATE items SET text='{}' WHERE id=? AND text IS NULL", gone)  # (gone now: the old answer stays)
    if log and not db.kv_get("item_text_logged"):
        texts = [json.loads(r[-1]) for r in got]
        left = db.scalar("SELECT COUNT(*) FROM items WHERE source IN ('forever', 'classic') AND text IS NULL")
        log(f"Item text: asked {len(todo)} items again: {sum(1 for t in texts if t.get('d'))} with flavor text, "
            f"{sum(1 for t in texts if t.get('s'))} with Use or Equip lines, {sum(1 for t in texts if t.get('inv'))} "
            f"with a slot; {len(gone)} gone from the API, {len(results) - len(got) - len(gone)} failed; {left} still to ask")
        db.kv_set("item_text_logged", int(time.time()))
    return len(todo)


QUEST_API_RETRY_DAYS = 7  # ask again about quests the API didn't know (Blizzard keeps adding Forever data)


def parse_quest_rewards(qid, d):
    """(quest, found, xp, money, items JSON) from the API's quest answer."""
    r = d.get("rewards") or {}
    money = (r.get("money") or {}).get("value")
    items = []
    for key, choice in (("items", 0), ("choice_of", 1)):
        for x in (r.get("items") or {}).get(key) or ():
            iid = (x.get("item") or {}).get("id")
            if isinstance(iid, int):
                items.append([iid, choice])
    xp = r.get("experience")
    return (qid, 1, xp if isinstance(xp, int) else 0, money if isinstance(money, int) else None,
            json.dumps(items) if items else None, int(time.time()))


def sync_quest_rewards(client, db, progress=None):
    """XP, money and reward items from Blizzard's API for the quests forever-db has no XP for
    (forever-db lacks a reward row for many of WoW: Forever's own quests and some 1.12 ones). Each
    quest is asked once; the ones the API doesn't know again after a week. -> quests saved."""
    retry = time.time() - QUEST_API_RETRY_DAYS * 86400
    todo = [r[0] for r in db.q(
        "SELECT q.id FROM quests q LEFT JOIN quest_api a ON a.quest_id = q.id "
        "WHERE COALESCE(q.xp, 0) = 0 AND (a.quest_id IS NULL OR (a.found = 0 AND a.fetched_at < ?))", (retry,))]
    if not todo:
        return 0

    def fetch(qid):
        try:
            return parse_quest_rewards(qid, client.get_json(f"/data/wow/quest/{qid}", "static"))
        except ApiError as e:
            if e.status != 404:
                raise
        return (qid, 0, None, None, None, int(time.time()))

    saved, first_error = 0, None
    for start in range(0, len(todo), 500):
        batch = todo[start:start + 500]

        def batch_progress(done, _total, base=start):
            if progress:
                progress(base + done, len(todo))

        results = client.get_many(batch, fetch, workers=8, progress=batch_progress)
        rows = [r for r in results.values() if not isinstance(r, Exception)]
        first_error = first_error or next((r for r in results.values() if isinstance(r, Exception)), None)
        with db.tx():
            db.many("INSERT OR REPLACE INTO quest_api (quest_id, found, xp, money, items, fetched_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)", rows)
        saved += len(rows)
    if first_error and not saved:
        raise first_error
    db.kv_set("quest_api_at", int(time.time()))
    return saved


def referenced_item_ids(db):
    """Every item the app shows outside the auction house: what recipes teach with, quest rewards and
    the items quests start from, loot, container contents, vendor goods and gathering yields (their
    names, vendor prices and binding come from the API like auction items)."""
    ids = set()
    for (items,) in db.rows("SELECT teach_items FROM recipe_meta WHERE teach_items IS NOT NULL "
                            "AND recipe_id IN (SELECT id FROM recipes)"):  # every item that teaches a recipe
        ids |= {i for i in json.loads(items) if isinstance(i, int) and i > 0}
    for sql in ("SELECT teach_item FROM recipe_meta WHERE recipe_id IN (SELECT id FROM recipes)",
                "SELECT item_id FROM vendor_seen",
                "SELECT item_id FROM quest_rewards", "SELECT item_id FROM quest_starters",
                "SELECT item_id FROM creature_drops", "SELECT item_id FROM mob_drops",
                "SELECT container_id FROM container_loot", "SELECT item_id FROM container_loot",
                "SELECT item_id FROM vendor_items", "SELECT item_id FROM node_loot",
                "SELECT item_id FROM pool_loot", "SELECT item_id FROM skin_sources"):
        try:
            ids |= {r[0] for r in db.rows(sql) if isinstance(r[0], int) and r[0] > 0}
        except Exception:  # noqa: BLE001 - a table an older download didn't fill
            continue
    for (items,) in db.rows("SELECT items FROM quest_api WHERE items IS NOT NULL"):  # rewards the API named
        ids |= {x[0] for x in json.loads(items) if x and isinstance(x[0], int) and x[0] > 0}
    return ids


def load_items(db):
    """Every item the game has: what Blizzard's API said, then the game client's item table (name,
    quality, vendor price, binding: as good as the API's), then forever-db's (name, quality, class and
    levels; no vendor price: the addon reads that in game) for the ones neither knows."""
    items = {r["id"]: dict(r) for r in db.q(f"SELECT {ITEM_COLUMNS} FROM items")}  # (not the text: itemtext's)

    def unknown(it):
        return it is None or not it.get("name") or it.get("source") == "missing"

    for iid, name, quality, sell, binding, _locked in db.rows(
            "SELECT id, name, quality, sell_price, binding, locked FROM client_items WHERE name IS NOT NULL"):
        it = items.get(iid)
        if unknown(it):
            items[iid] = {**(it or {}), "id": iid, "name": name, "quality": quality or "COMMON",
                          "sell_price": sell or 0, "binding": binding, "source": "client"}
    from .foreverdb import ITEM_CLASS, QUALITY
    for iid, name, q, req, ilvl, cls in db.rows(
            "SELECT id, name, quality, req_level, item_level, class_id FROM fdb_items WHERE name IS NOT NULL"):
        it = items.get(iid)
        if unknown(it):
            items[iid] = {**(it or {}), "id": iid, "name": name, "quality": QUALITY.get(q, "COMMON"),
                          "level": ilvl, "required_level": req, "item_class": ITEM_CLASS.get(cls),
                          "source": "forever-db"}
    # still no name: an item a recipe makes is named like the recipe (WoW: Forever's newest crafts);
    # the addon reads the rest in game
    for iid, name in db.rows("SELECT crafted_item, name FROM recipes WHERE crafted_item IS NOT NULL AND name IS NOT NULL"):
        it = items.get(iid)
        if unknown(it):
            items[iid] = {**(it or {}), "id": iid, "name": name, "source": "recipe"}
    # the API lists a sell price for some items vendors won't take (e.g. Blinding Powder)
    for iid, in db.q("SELECT item_id FROM no_vendor"):
        it = items.get(iid)
        if it:
            it["sell_price"] = 0
            it["no_vendor"] = True
    return items


def load_item_facts(db, items=None):
    """{item: {name, quality, sell_price, binding, locked}} from the game client's item table, with
    what the Blizzard API said (items) winning: for items the auction house never showed."""
    out = {r[0]: {"id": r[0], "name": r[1], "quality": r[2], "sell_price": r[3] or 0, "binding": r[4],
                  "locked": bool(r[5])}
           for r in db.rows("SELECT id, name, quality, sell_price, binding, locked FROM client_items")}
    for iid, it in (items or {}).items():
        if it.get("source") in ("missing", "forever-db", "recipe"):  # Blizzard didn't know it: no price or binding
            continue
        f = out.setdefault(iid, {"id": iid, "locked": False})
        for k in ("name", "quality", "sell_price", "binding"):
            if it.get(k) is not None:
                f[k] = it[k]
    return out


def vendor_item_ids():
    try:
        return set(json.loads(config.VENDOR_ITEMS_PATH.read_text())["items"])
    except (OSError, ValueError, KeyError):
        return set()


_STOCK = None


def vendor_stock():
    """(items every vendor sells in limited stock, {item: {vendors that limit it}}) from
    vendor_stock.json (cMaNGOS stock limits, built by tools/build_vendor_stock.py)."""
    global _STOCK
    if _STOCK is None:
        try:
            d = json.loads(config.VENDOR_STOCK_PATH.read_text())
            _STOCK = ({int(i) for i in d.get("items") or ()},
                      {int(k): {int(n) for n in v} for k, v in (d.get("vendors") or {}).items()})
        except (OSError, ValueError, TypeError, AttributeError):
            _STOCK = (set(), {})
    return _STOCK


_DISPLAYS = None
_LOOKALIKES = None


def _creature_models():
    """The shipped model table (creature_displays.json.gz, built by tools/build_creature_displays.py):
    (displays, lookalikes); both empty when the file can't be read."""
    global _DISPLAYS, _LOOKALIKES
    try:
        d = json.loads(gzip.decompress(config.CREATURE_DISPLAYS_PATH.read_bytes()))
        displays = {int(k): [v] if isinstance(v, int) else [int(x) for x in v]
                    for k, v in (d.get("displays") or {}).items()}
        alike = {int(k): int(v) for k, v in (d.get("lookalikes") or {}).items()}
    except (OSError, EOFError, zlib.error, ValueError, TypeError, AttributeError):
        displays, alike = {}, {}
    if _DISPLAYS is None:
        _DISPLAYS = displays
    if _LOOKALIKES is None:
        _LOOKALIKES = alike


def creature_displays():
    """{creature: [display IDs]} for the addon's 3D models: cMaNGOS classic-db's model IDs that the
    WoW: Forever client has."""
    if _DISPLAYS is None:
        _creature_models()
    return _DISPLAYS


def creature_lookalikes():
    """{WoW: Forever creature: display ID} of the classic creature it's named after (every classic
    creature of that name with the same first model): the addon's last resort for its model."""
    if _LOOKALIKES is None:
        _creature_models()
    return _LOOKALIKES


_CLASSIC = None


def classic_creatures():
    """The shipped classic 1.12 creature numbers (classic_creatures.json.gz, built from cMaNGOS
    classic-db by tools/build_classic_creatures.py): {"loot": {creature: {item: chance a kill}},
    "nocoin": {creatures whose loot never has money}, "stats": {creature: (lowest level, highest,
    health at each, mana at each)}, "info": {creature: (type, family)}, "words": {name word: {type
    name: votes}} (bestiary.estimate)}; all empty when the file can't be read."""
    global _CLASSIC
    if _CLASSIC is None:
        try:
            if not config.CLASSIC_CREATURES_PATH:
                raise OSError("no classic creature table")
            with open(config.CLASSIC_CREATURES_PATH, "rb") as f:
                d = json.loads(gzip.decompress(f.read()))
            from .bestiary import TYPE_NAMES
            _CLASSIC = {"loot": {int(k): {int(i): p / 10000 for i, p in v.items()} for k, v in (d.get("loot") or {}).items()},
                        "nocoin": {int(x) for x in d.get("nocoin") or ()},
                        "stats": {int(k): tuple(int(x) for x in v) for k, v in (d.get("stats") or {}).items()},
                        "info": {int(k): tuple(int(x) for x in v) for k, v in (d.get("info") or {}).items()},
                        "words": {w: {TYPE_NAMES[int(t)]: n for t, n in v.items() if int(t) in TYPE_NAMES}
                                  for w, v in (d.get("words") or {}).items()}}
        except (OSError, EOFError, zlib.error, ValueError, TypeError, AttributeError):
            _CLASSIC = {"loot": {}, "nocoin": set(), "stats": {}, "info": {}, "words": {}}
    return _CLASSIC

# ---- professions & recipes --------------------------------------------------------

def sync_professions(client, db):
    index = client.get_json("/data/wow/profession/index", "static")
    profs = index.get("professions", [])

    def fetch(pid):
        return client.get_json(f"/data/wow/profession/{pid}", "static")

    results = client.get_many([p["id"] for p in profs], fetch, workers=6)
    rows = []
    for p in profs:
        d = results.get(p["id"])
        if isinstance(d, Exception):
            continue
        tiers = [{"id": t["id"], "name": _name(t.get("name"))} for t in d.get("skill_tiers", [])]
        rows.append((p["id"], _name(p.get("name")), (d.get("type") or {}).get("type"),
                     json.dumps(tiers), int(time.time())))
    with db.tx():
        db.many("INSERT OR REPLACE INTO professions VALUES (?,?,?,?,?)", rows)
    return len(rows)


def professions(db):
    out = []
    for r in db.q("SELECT * FROM professions ORDER BY name"):
        tiers = json.loads(r["tiers"] or "[]")
        if not tiers or "test" in (r["name"] or "").lower():
            continue
        synced = db.one("SELECT synced_at, recipe_count FROM profession_sync WHERE profession_id=?", (r["id"],))
        out.append({"id": r["id"], "name": r["name"], "type": r["type"],
                    "recipes_synced": bool(synced), "recipe_count": synced["recipe_count"] if synced else 0})
    return out


def parse_recipe(d, profession_id, tier_id, category):
    def item_id(key):
        return _ref_id(d.get(key))

    cq = d.get("crafted_quantity") or {}
    if "value" in cq:
        qty = float(cq["value"])
    elif cq:
        qty = (float(cq.get("minimum", 1)) + float(cq.get("maximum", cq.get("minimum", 1)))) / 2
    else:
        qty = 1.0
    reagents = []
    for r in d.get("reagents") or []:
        rid = _ref_id(r.get("reagent"))
        if rid:
            reagents.append([rid, int(r.get("quantity") or 1)])
    return (d["id"], profession_id, tier_id, _name(d.get("name")), category,
            item_id("crafted_item"), item_id("alliance_crafted_item"), item_id("horde_crafted_item"),
            qty or 1.0, json.dumps(reagents), int(time.time()))


def sync_recipes(client, db, profession_id, progress=None, force=False):
    row = db.one("SELECT tiers FROM professions WHERE id=?", (profession_id,))
    if not row:
        raise ValueError(f"Unknown profession {profession_id}")
    listing = []  # (recipe_id, tier_id, category)
    for tier in json.loads(row["tiers"] or "[]"):
        d = client.get_json(f"/data/wow/profession/{profession_id}/skill-tier/{tier['id']}", "static")
        for cat in d.get("categories") or []:
            for rec in cat.get("recipes") or []:
                listing.append((rec["id"], tier["id"], _name(cat.get("name"))))
    have = set() if force else {r["id"] for r in db.q(
        "SELECT id FROM recipes WHERE profession_id=?", (profession_id,))}
    todo = [x for x in listing if x[0] not in have]

    def fetch(job):
        rid, tier_id, category = job
        return parse_recipe(client.get_json(f"/data/wow/recipe/{rid}", "static"),
                            profession_id, tier_id, category)

    results = client.get_many(todo, fetch, workers=12, progress=progress)
    rows = [r for r in results.values() if not isinstance(r, Exception)]
    with db.tx():
        db.many("INSERT OR REPLACE INTO recipes VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        db.x("INSERT OR REPLACE INTO profession_sync VALUES (?,?,?)",
             (profession_id, int(time.time()), len(listing)))
    failed = len(todo) - len(rows)
    return len(listing), failed


def load_recipes(db, profession_ids):
    if not profession_ids:
        return []
    ids = list(profession_ids)
    rows = db.q(f"SELECT * FROM recipes WHERE profession_id IN ({','.join('?' * len(ids))})", ids)
    out = []
    for r in rows:
        d = dict(r)
        d["reagents"] = json.loads(d["reagents"] or "[]")
        out.append(d)
    return out


# ---- recipe skill thresholds (game client data via wago.tools) ------------------------

def _http_get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "wowgold-local/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _wago_csv(table, version):
    raw = _http_get(f"{config.WAGO_BASE}/db2/{table}/csv?build={version}", timeout=120)
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def sync_skill_thresholds(db, force=False):
    """Recipe facts from the game client (via wago.tools): skill thresholds, cooldowns,
    required crafting station and the recipe item that teaches each recipe."""
    last = db.kv_get("thresholds_meta") or {}
    if not force and last.get("fetched_at", 0) > time.time() - THRESHOLD_REFRESH_DAYS * 86400:
        return last
    builds = json.loads(_http_get(f"{config.WAGO_BASE}/api/builds"))
    version = builds[config.WAGO_PRODUCT][0]["version"]
    rows, spell_of = [], {}
    for r in _wago_csv("SkillLineAbility", version):
        try:
            row = (int(r["ID"]), int(r["SkillLine"]), int(r["Spell"]), int(r["MinSkillLineRank"]),
                   int(r["TrivialSkillLineRankLow"]), int(r["TrivialSkillLineRankHigh"]))
        except (KeyError, ValueError):
            continue
        rows.append(row)
        spell_of[row[0]] = row[2]
    if not rows:
        raise RuntimeError("wago.tools returned no SkillLineAbility rows")
    meta = []
    try:
        meta = _recipe_meta(version, spell_of)
    except Exception as e:  # noqa: BLE001 - optional extras; thresholds still useful
        db.kv_set("recipe_meta_error", str(e))
    suffixes = []
    try:
        names = {r.get("ID"): r.get("Description_lang") for r in _wago_csv("ItemNameDescription", version)}
        suffixes = [(_int(r.get("ParentItemBonusListID")), names.get(r.get("Value_0")))
                    for r in _wago_csv("ItemBonus", version)
                    if r.get("Type") == "5" and names.get(r.get("Value_0"))]
    except Exception as e:  # noqa: BLE001 - optional extras
        db.kv_set("bonus_names_error", str(e))
    no_de, no_vendor, client_items, client_facts = [], [], {}, []
    try:
        quality = {0: "POOR", 1: "COMMON", 2: "UNCOMMON", 3: "RARE", 4: "EPIC", 5: "LEGENDARY"}
        binding = {1: "ON_ACQUIRE", 2: "ON_EQUIP", 3: "ON_USE", 4: "QUEST"}
        for r in _wago_csv("ItemSparse", version):
            iid = _int(r.get("ID"))
            if _int(r.get("Flags_0")) & 0x8000:
                no_de.append((iid,))
            if (_int(r.get("Flags_1")) & 0xFFFFFFFF) & NO_VENDOR_VALUE:
                no_vendor.append((iid,))
            client_items[iid] = (r.get("Display_lang"), quality.get(_int(r.get("OverallQualityID"))),
                                 _int(r.get("ItemLevel")), _int(r.get("SellPrice")), _int(r.get("BuyPrice")),
                                 binding.get(_int(r.get("Bonding"))))
            # vendor price, binding and lock of every item, for the ones the auction house never shows
            # (quest rewards, what clams and lockboxes hold)
            client_facts.append((iid, r.get("Display_lang") or None, quality.get(_int(r.get("OverallQualityID"))),
                                 0 if (_int(r.get("Flags_1")) & 0xFFFFFFFF) & NO_VENDOR_VALUE else _int(r.get("SellPrice")),
                                 binding.get(_int(r.get("Bonding"))), 1 if _int(r.get("LockID")) else 0,
                                 _int(r.get("RequiredSkillRank")) if "RequiredSkillRank" in r else None,
                                 # its flavor text ("": read, it has none) and its slot
                                 (r.get("Description_lang") or "").strip() if "Description_lang" in r else None,
                                 _int(r.get("InventoryType")) if "InventoryType" in r else None))
    except Exception as e:  # noqa: BLE001 - optional extras
        db.kv_set("item_sparse_error", str(e))
    with db.tx():
        if no_de:
            db.x("DELETE FROM no_disenchant")
            db.many("INSERT OR IGNORE INTO no_disenchant VALUES (?)", no_de)
        if client_items:  # read the item table successfully: replace the list (even if empty)
            db.x("DELETE FROM no_vendor")
            db.many("INSERT OR IGNORE INTO no_vendor VALUES (?)", no_vendor)
            db.kv_set("no_vendor_checked", int(time.time()))
            db.x("DELETE FROM client_items")
            db.many("INSERT OR REPLACE INTO client_items (id, name, quality, sell_price, binding, locked, skill_rank, "
                    "description, inv_type) VALUES (?,?,?,?,?,?,?,?,?)", client_facts)
        # items Blizzard's API doesn't know (404): take name/prices from the game client
        for iid, in db.q("SELECT id FROM items WHERE source='missing'"):
            c = client_items.get(iid)
            if c and c[0]:
                db.x("UPDATE items SET name=?, quality=?, level=?, sell_price=?, purchase_price=?, binding=?, "
                     "source='client' WHERE id=?", (*c, iid))
        db.x("DELETE FROM skill_thresholds")
        db.many("INSERT INTO skill_thresholds VALUES (?,?,?,?,?,?)", rows)
        if meta:
            db.x("DELETE FROM recipe_meta")
            db.many("INSERT INTO recipe_meta (recipe_id, cooldown_h, cooldown_group, station, teach_item, teach_items) "
                    "VALUES (?,?,?,?,?,?)", meta)
        if suffixes:
            db.x("DELETE FROM bonus_names")
            db.many("INSERT OR REPLACE INTO bonus_names VALUES (?,?)", suffixes)
    info = {"version": version, "fetched_at": int(time.time()), "rows": len(rows), "meta_rows": len(meta),
            "extras_checked": int(time.time())}
    db.kv_set("thresholds_meta", info)
    return info


def _recipe_meta(version, spell_of):
    spells = set(spell_of.values())
    cooldown = {}
    for r in _wago_csv("SpellCooldowns", version):
        sid = _int(r.get("SpellID"))
        if sid in spells:
            ms = max(_int(r.get("RecoveryTime")), _int(r.get("CategoryRecoveryTime")))
            if ms:
                cooldown[sid] = max(cooldown.get(sid, 0), ms / 3_600_000)
    category = {_int(r.get("SpellID")): _int(r.get("Category"))
                for r in _wago_csv("SpellCategories", version) if _int(r.get("SpellID")) in spells}
    cat_name = {_int(r.get("ID")): r.get("Name_lang") or "" for r in _wago_csv("SpellCategory", version)}
    focus_name = {_int(r.get("ID")): r.get("Name_lang") or "" for r in _wago_csv("SpellFocusObject", version)}
    station = {}
    for r in _wago_csv("SpellCastingRequirements", version):
        sid, f = _int(r.get("SpellID")), _int(r.get("RequiresSpellFocus"))
        if sid in spells and f:
            station[sid] = focus_name.get(f) or f"station #{f}"
    learn_effect = {r["ID"]: _int(r.get("SpellID")) for r in _wago_csv("ItemEffect", version)
                    if r.get("TriggerType") == "6" and _int(r.get("SpellID")) in spells}
    teach = {}  # every item that teaches the recipe (a recipe can have a dropped and a sold one)
    for r in _wago_csv("ItemXItemEffect", version):
        sid, item = learn_effect.get(r.get("ItemEffectID")), _int(r.get("ItemID"))
        if sid and item and item not in teach.setdefault(sid, []):
            teach[sid].append(item)
    out = []
    for rid, sid in spell_of.items():
        cd = cooldown.get(sid)
        group = cat_name.get(category.get(sid)) if cd and category.get(sid) else None
        items = teach.get(sid) or []
        if cd or sid in station or items:
            out.append((rid, cd, group, station.get(sid), items[0] if items else None,
                        json.dumps(items) if items else None))
    return out


def load_no_disenchant(db):
    return {r[0] for r in db.q("SELECT item_id FROM no_disenchant")}


def load_bonus_names(db):
    return {r[0]: r[1] for r in db.q("SELECT bonus_id, suffix FROM bonus_names")}


def load_recipe_meta(db, learn=None):
    """{recipe id: cooldown, station, the items that teach it (teach_item: the first) and, with
    learn (learn_info), where it's learned}."""
    out = {}
    for rid, cd, group, station, teach, items in db.q(
            "SELECT recipe_id, cooldown_h, cooldown_group, station, teach_item, teach_items FROM recipe_meta"):
        out[rid] = {"cooldown_h": cd, "cooldown_group": group, "station": station, "teach_item": teach,
                    "teach_items": json.loads(items) if items else ([teach] if teach else [])}
    for rid, info in (learn or {}).items():
        out.setdefault(rid, {"cooldown_h": None, "cooldown_group": None, "station": None, "teach_item": None,
                             "teach_items": []})["learn"] = info
    return out


def load_thresholds(db, learn=None):
    """{recipe id: (min rank, yellow, grey, skill line[, the exact skill it's learned at])}: the exact
    skill when learn (learn_info) knows it (a trainer, a quest, learned with the profession or the
    recipe item's own required skill)."""
    out = {r["recipe_id"]: (r["min_rank"], r["yellow"], r["gray"], r["skill_line"])
           for r in db.q("SELECT recipe_id, min_rank, yellow, gray, skill_line FROM skill_thresholds")}
    for rid, info in (learn or {}).items():
        if rid in out and info.get("skill") is not None:
            out[rid] = out[rid] + (info["skill"],)
    return out


# ---- where recipes are learned ------------------------------------------------------------
# recipe_learn.json (tools/build_recipe_learn.py, from cMaNGOS classic-db, GPL-3.0, and the WoW: Forever
# client's SkillLineAbility table via forever-db): the recipe spells trainers teach with the skill they
# need, the ones quests teach and the ones learned with the profession itself. Shipped prebuilt.
RECIPE_LEARN_PATH = config.ROOT / "wowgold" / "recipe_learn.json"
_LEARN = None
LEARN_WORDS = {"trainer": "From a trainer", "quest": "From a quest", "auto": "Learned with the profession",
               "missing": "Not on Forever"}


def learn_text(info):
    """A recipe's learn source in a few words ("From a trainer at 125"; "~" when the skill is estimated:
    "From a trainer at ~100"), or None for an item or unknown."""
    words = LEARN_WORDS.get((info or {}).get("how"))
    if words and info["how"] in ("trainer", "quest") and (info.get("skill") or 0) > 1:
        words += f" at {'' if info.get('exact') else '~'}{info['skill']}"
    return words


def recipe_learn_table():
    global _LEARN
    if _LEARN is None:
        try:
            _LEARN = json.loads(RECIPE_LEARN_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _LEARN = {}
    return _LEARN


def learn_stamp(db):
    """Changes when what the app knows about learning recipes changes (the shipped table, and the
    trainer and merchant lists the addon read in game): part of the recipe caches' keys."""
    return [recipe_learn_table().get("made"),
            list(db.one("SELECT COUNT(*), MAX(ts) FROM trainer_services") or ()),
            list(db.one("SELECT COUNT(*), MAX(ts) FROM vendor_seen") or ())]


def _pct(ch):
    return f"{ch * 100:.1f}%" if ch >= 0.001 else "under 0.1%"


def drop_label(verified):
    """The word every drop rate carries (the bestiary's: Enemies, Sources, Drops in, the learn note)."""
    return "verified" if verified else "assumption"


def world_drop_text(level):
    """A random world drop (forever-db's world_drops, from the lowest level that drops it), as Drops in
    and the learn note both say it (the addon's ns.DropsIn the same)."""
    return f"World drop, level {level}+"


def item_sources(db, ids, faction=None, drop_of=None):
    """{item: where to get it, in a few words} for the items in ids, best first: sold by a merchant
    (forever-db's lists or one the addon saw in game), a quest reward, the likeliest creature drop
    (however rare), a chest or other object, a container, a world drop. Items with none are left out.

    faction: merchants of the other faction are left out (they won't trade with you). drop_of:
    {item: [(chance, creature, verified, ...)]} best first (App.droppers: the creatures you can fight,
    their rates as Enemies has them): the drop is its first, with its label (verified / assumption);
    a world drop is that, from its level, whatever creature drops it (as Drops in says it)."""
    ids = {i for i in ids if isinstance(i, int)}
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    params = tuple(sorted(ids))

    def rows(sql, times=1):
        try:
            return db.q(sql.replace("{ids}", marks), params * times)
        except Exception:  # noqa: BLE001 - a table an older download didn't fill
            return []

    names = {}
    for sql in ("SELECT id, name FROM creatures", "SELECT id, name FROM npcs"):
        for i, n in rows(sql, 0):
            names.setdefault(i, n)
    foe = set()
    if faction:  # the other faction's merchants: forever-db's creature factions
        them = "H" if faction == "alliance" else "A"
        foe = {r[0] for r in rows(f"SELECT id FROM creatures WHERE fac='{them}'", 0)}
    out = {}
    for iid, npc in rows("SELECT item_id, npc_id FROM vendor_seen WHERE item_id IN ({ids}) UNION ALL "
                         "SELECT item_id, npc_id FROM vendor_items WHERE item_id IN ({ids})", 2):
        if iid not in out and names.get(npc) and npc not in foe:
            out[iid] = f"Sold by {names[npc]}"
    for iid, npc in rows("SELECT item_id, npc_id FROM vendor_items WHERE item_id IN ({ids})"):
        if iid not in out and npc not in foe:
            out[iid] = "Sold by a merchant"
    quests = dict(rows("SELECT id, name FROM quests", 0))
    for iid, qid in rows("SELECT item_id, quest_id FROM quest_rewards WHERE item_id IN ({ids})"):
        out.setdefault(iid, f"Quest reward: {quests[qid]}" if quests.get(qid) else "Quest reward")
    for qid, items in rows("SELECT quest_id, items FROM quest_api WHERE items IS NOT NULL", 0):
        for x in json.loads(items or "[]"):
            if x and x[0] in ids:
                out.setdefault(x[0], f"Quest reward: {quests[qid]}" if quests.get(qid) else "Quest reward")
    if drop_of is not None:
        from . import bestiary  # (it reads this module: imported when asked)
        world = {i: lv for i, lv in rows("SELECT item_id, min_level FROM world_drops WHERE item_id IN ({ids})") if lv}
        for iid in ids:
            if iid in world:  # (Drops in: one World drop row, no creature's rate)
                out.setdefault(iid, world_drop_text(world[iid]))
                continue
            first = (drop_of.get(iid) or (None,))[0]
            if first and names.get(first[1]):  # (its rate in the words Sources and Drops in use: "0.30%")
                rate = bestiary.classic_text(int(round(first[0] * 10000)))
                out.setdefault(iid, f"Drops from {names[first[1]]} ({rate}, {drop_label(first[2])})")
    else:
        best = {}
        for iid, npc, ch in rows("SELECT item_id, npc_id, chance FROM creature_drops WHERE item_id IN ({ids}) UNION ALL "
                                 "SELECT item_id, source_id, chance FROM recipe_sources WHERE kind='c' "
                                 "AND item_id IN ({ids})", 2):
            if names.get(npc) and (ch or 0) > best.get(iid, (-1, None))[0]:
                best[iid] = (ch or 0, npc)
        for iid, (ch, npc) in best.items():
            out.setdefault(iid, f"Drops from {names[npc]} ({_pct(ch)})" if ch else f"Drops from {names[npc]}")
    objects = dict(rows("SELECT id, name FROM objects", 0))
    for iid, oid in rows("SELECT item_id, source_id FROM recipe_sources WHERE kind='o' AND item_id IN ({ids}) "
                         "ORDER BY chance DESC"):
        out.setdefault(iid, f"In a {objects[oid]}" if objects.get(oid) else "In a chest")
    items = dict(rows("SELECT id, name FROM items", 0))
    for iid, box in rows("SELECT item_id, container_id FROM container_loot WHERE item_id IN ({ids})"):
        out.setdefault(iid, f"In {items[box]}" if items.get(box) else "In a container")
    for (iid,) in rows("SELECT item_id FROM world_drops WHERE item_id IN ({ids})"):
        out.setdefault(iid, "World drop")
    return out


def learn_info(db, faction=None, drop_of=None):
    """{recipe id: {"how": "trainer" | "quest" | "auto" | "item" | "missing" | None, "skill": the skill it
    needs (required_skill's rule; None: estimate it from the skill-up colours), "src": where that skill
    is from ("game": a trainer's list the addon read, "client", "item": the recipe item's required skill,
    "cmangos"), "exact": WoW: Forever's own number (else an estimate, shown with "~"), "item": the
    recipe item to get, "where": where that item comes from (item_sources: faction and drop_of are
    its)}} for every recipe.

    "missing": every item that teaches it is absent from the WoW: Forever client (Classic Era or
    Season of Discovery leftovers in Blizzard's API), so it can't be learned on Forever."""
    t = recipe_learn_table()
    trainer, quest = t.get("trainer") or {}, t.get("quest") or {}
    auto = {str(s) for s in t.get("auto") or ()}
    spell, client = {}, {}
    for rid, sp, min_rank, yellow in db.q("SELECT recipe_id, spell_id, min_rank, yellow FROM skill_thresholds"):
        spell[rid], client[rid] = sp, (min_rank, yellow)
    recipes = db.q("SELECT id, profession_id, name FROM recipes")
    by_name = {(pid, (name or "").lower()): rid for rid, pid, name in recipes}
    seen = {}  # what trainers teach in game (WoW: Forever's own lists): the skill each recipe needs
    for pid, name, skill in db.q("SELECT profession_id, name, MIN(skill) FROM trainer_services "
                                 "WHERE profession_id IS NOT NULL GROUP BY profession_id, name"):
        rid = by_name.get((pid, (name or "").lower()))
        if rid:
            seen[rid] = skill
    teach = {}
    for rid, first, items in db.q("SELECT recipe_id, teach_item, teach_items FROM recipe_meta"):
        teach[rid] = [i for i in (json.loads(items) if items else [first] if first else []) if isinstance(i, int)]
    on_forever = {r[0] for r in db.q("SELECT id FROM client_items")}
    if on_forever:  # ...and WoW: Forever's own items the client table lacks: in Forever's API, or seen in game
        on_forever |= {r[0] for r in db.q("SELECT id FROM items WHERE source IN ('forever', 'addon') UNION "
                                          "SELECT item_id FROM vendor_seen")}
    where = item_sources(db, {i for rid, _p, _n in recipes for i in teach.get(rid, ())}, faction, drop_of)
    rank = dict(db.q("SELECT id, skill_rank FROM client_items WHERE skill_rank > 0"))  # a recipe item's skill
    out = {}
    for rid, _pid, _name in recipes:
        s = str(spell.get(rid) or "")
        items = teach.get(rid) or []
        here = [i for i in items if not on_forever or i in on_forever]  # (no client table yet: every one counts)
        got = next((i for i in here if i in where), here[0] if here else None)
        info = {"how": None, "item": got, "items": here, "where": where.get(got)}
        classic = None
        if rid in seen:
            info["how"] = "trainer"
        elif s in trainer:
            info["how"], classic = "trainer", trainer[s]
        elif s in quest:
            info["how"], classic = "quest", quest[s] or None
        elif s in auto:
            info["how"] = "auto"
        elif here:
            info["how"] = "item"
        elif items:
            info["how"] = "missing"
        min_rank, yellow = client.get(rid, (None, None))
        item_rank = rank.get(got) or min((rank[i] for i in here if rank.get(i)), default=None)
        info.update(required_skill(seen.get(rid), info["how"] == "auto", item_rank, min_rank, classic, yellow,
                                   in_game=rid in seen))
        out[rid] = info
    return out


def required_skill(game, auto, item_rank, min_rank, classic, yellow, in_game=False):
    """The skill a recipe needs to learn: one rule for every surface (Crafting and Coming up, the item
    view, tooltips, the Plan, the addon). -> {"skill", "src", "exact"}; skill None: estimate it from the
    skill-up colours (estimated_required_skill). First found wins:
      1. the game's trainer lists the addon recorded (in_game; game 0: no skill needed);
      2. the WoW: Forever client: learned with the profession (1), the recipe item's required skill,
         the client's minimum rank (never above the recipe's yellow: one is even above its grey);
      3. classic (cMaNGOS trainers and quests), only up to Forever's yellow: a trainer teaches a recipe
         while it's still orange, and Forever teaches many earlier than classic did."""
    def cap(v):
        return min(v, yellow) if yellow and yellow > 0 else v
    if in_game:
        return {"skill": max(1, game or 0), "src": "game", "exact": True}
    if auto:
        return {"skill": 1, "src": "client", "exact": True}
    if item_rank:
        return {"skill": item_rank, "src": "item", "exact": True}
    if min_rank and min_rank > 1:
        return {"skill": cap(min_rank), "src": "client", "exact": False}
    if classic:
        return {"skill": cap(classic), "src": "cmangos", "exact": False}
    return {"skill": None, "src": None, "exact": False}


def estimated_required_skill(threshold):
    """The client stores the yellow and grey skill-up thresholds, but the trainer's
    'learn at' level is usually just 1. In Classic, recipes are learned roughly
    25 points before they turn yellow, so that is the estimate. A recipe whose skill is known
    exactly (a trainer, a quest, learned with the profession, the recipe item's required skill: the
    threshold's 5th value) needs that."""
    if not threshold:
        return None
    min_rank, yellow, gray, skill_line, exact = (tuple(threshold) + (None, None))[:5]
    if exact is not None:
        return exact
    if min_rank and min_rank > 1:
        return min(min_rank, yellow) if yellow and yellow > 0 else min_rank  # (required_skill's rule)
    if not yellow or yellow <= 0:
        return 1
    # no yellow band (yellow == grey) or smelting: the recipe is learned at its yellow level
    if yellow == gray or skill_line == 186:
        return yellow
    return max(1, yellow - 25)

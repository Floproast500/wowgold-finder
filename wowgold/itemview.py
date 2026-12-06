"""The item view's own sections, one function each for /api/item and Data.lua alike: Used in (the
recipes an item goes into), Drops in (where it drops, zone by zone) and the item's description (its
game text, else a line of plain facts). The addon builds the same rows and text from what Data.lua
gives it (Chart.lua ns.UsedIn, ns.DropsIn, ns.FactLine): it only filters, sorts and draws."""
import collections
import json

from . import addon, analysis, bestiary, config, gathering, staticdata, world

USED_IN_SHOWN = 5   # rows a list shows before "+N more" (web and addon)
TIP_LINES = 6       # creatures or nodes a Drops in hover names before "+N more"
FACT_PROFS = 3      # professions a material's fact line names before "and N more"
CLASSIC_NOTE = "Classic Era text; not checked in WoW: Forever yet"
# An item view reads about 27 cached tables (three markets, the item's sources, the crafting run and
# what they read): the shared cache (App.cached) holds them all, or they push each other out and every
# click works them all out again (10 s an item on real data, 8 ms when they're kept).
CACHE_KEEP = 32


# ---- Used in -------------------------------------------------------------------------------------

def where_text(learn, trainer=None, names=None):
    """Where a recipe is learned, in a few words: the nearest trainer that teaches its profession, a
    quest, with the profession, or the recipe item and where that comes from (staticdata.learn_info's
    "where": a merchant who trades with you, a drop with its rate's label...)."""
    how = (learn or {}).get("how")
    if how == "trainer":
        if trainer:
            return f"Trainer: {trainer['name']}" + (f", {trainer['zone']}" if trainer.get("zone") else "")
        return staticdata.LEARN_WORDS["trainer"]
    if how in ("quest", "auto", "missing"):
        return staticdata.LEARN_WORDS[how]
    if how == "item" and learn.get("item"):
        name = (names or {}).get(learn["item"]) or f"Item #{learn['item']}"
        where = learn.get("where")
        return f"{name}, {where[:1].lower()}{where[1:]}" if where else name
    return "Source unknown"


def skill_text(skill, exact):
    return addon.skill_text(skill, exact)


def _recipes_key(app, p):
    char = p.get("character") or {}
    return ("used_in", p["faction"], (p.get("location") or {}).get("map_id"), app.places_key(),
            app.db.scalar("SELECT COUNT(*) FROM recipes", default=0),
            json.dumps([app.db.kv_get("thresholds_meta"), staticdata.learn_stamp(app.db)], default=str),
            app._bestiary_key(), tuple(sorted(char.get("known_recipes") or [])),
            tuple(sorted(char.get("professions") or [])))


def recipe_table(app, p):
    """{"recipes": {recipe: {recipe_id, recipe, made (your faction's item; None: an enchant that makes
    none), name (the item's, else the recipe's), pid, profession, skill, exact, where, teach, reagents
    [(item, qty)], out_qty}}, "by_item": {item: [recipes]}}: every recipe of every profession anyone can
    learn on WoW: Forever (and the ones you know: analysis.learnable_recipes, the rule Crafting uses).
    The skill is Crafting's (estimated_required_skill; "~" when not exact)."""
    def compute():
        faction = p["faction"]
        thresholds, rmeta = app.recipe_data(faction)
        pids = sorted(r[0] for r in app.db.rows("SELECT DISTINCT profession_id FROM recipes"))
        recipes = analysis.learnable_recipes(staticdata.load_recipes(app.db, pids), rmeta, p)
        profs = {pid: x.get("name") for pid, x in app.professions_by_id().items()}
        items = app.items()
        names = {i: it["name"] for i, it in items.items() if it.get("name") and it.get("source") != "missing"}
        parents = {mid: z.get("parent") for mid, z in app.geo()["zones"].items()}
        try:
            trainers = world.trainers(app.world_data()["trainers"], app.bestiary_data(), app.zone_names(), faction,
                                      set(pids), here=(p.get("location") or {}).get("map_id"), parents=parents,
                                      places=app.places())
        except Exception:  # noqa: BLE001 - no forever-db yet: "From a trainer"
            trainers = {}
        out, by_item = {}, collections.defaultdict(list)
        for r in sorted(recipes, key=lambda r: r["id"]):
            reagents = []
            for x in r["reagents"] or ():
                if isinstance(x, (list, tuple)) and len(x) >= 2 and isinstance(x[0], int) and x[1]:
                    q = x[1]
                    reagents.append((x[0], int(q) if float(q).is_integer() else q))
            if not reagents:
                continue
            made = r.get(f"{faction}_item") or r.get("crafted_item")
            learn = (rmeta.get(r["id"]) or {}).get("learn") or {}
            rows = trainers.get(r["profession_id"]) or ()
            row = {"recipe_id": r["id"], "recipe": r["name"], "made": made,
                   "name": (names.get(made) or f"Item #{made}") if made else r["name"],
                   "pid": r["profession_id"], "profession": profs.get(r["profession_id"]) or "Crafting",
                   "skill": staticdata.estimated_required_skill(thresholds.get(r["id"])),
                   "exact": bool(learn.get("exact")),
                   "where": where_text(learn, rows[0] if rows else None, names),
                   "teach": learn.get("item") if learn.get("how") == "item" else None,
                   "reagents": reagents, "out_qty": r.get("crafted_qty") or 1}
            out[r["id"]] = row
            for iid in dict.fromkeys(i for i, _q in reagents):
                by_item[iid].append(r["id"])
        return {"recipes": out, "by_item": dict(by_item)}
    return app.cached(_recipes_key(app, p), compute, keep=CACHE_KEEP)


def crafting_expected(app, p):
    """{recipe: expected profit} as the Crafting tab works it out (D1: what sells within 48 hours),
    for every craft you can make now or within addon.CRAFT_LOOKAHEAD points, at your Max crafts and
    Own materials, whatever your minimums: the in-game Crafting tab's rows (addon.crafting_tab)."""
    if not p["professions"]:
        return {}
    cp = config.for_tab(p, "crafting")
    m = app.market(p, "home")
    key = ("used_in_ev", p["region"], m.ts, m.since, m.until, json.dumps(cp, sort_keys=True, default=str),
           json.dumps(app.db.kv_get("thresholds_meta"), default=str))

    def compute():
        rows, _meta = app.run_crafting(dict(addon.lookahead(cp), min_profit_gold=0, min_roi=0))
        return {r["recipe_id"]: r["expected"] for r in rows if r.get("expected") is not None}
    return app.cached(key, compute, keep=CACHE_KEEP)


def used_in_order(r):
    """Your professions first, then by profession, the skill it needs, the item, the recipe (ns.UsedIn)."""
    return (not r["mine"], r["profession"], r["skill"] if r["skill"] is not None else 10 ** 6, r["name"], r["recipe_id"])


def used_in(app, p, iid):
    """The recipes an item goes into, for the item view: [{recipe_id, recipe, item_id (what it makes;
    None: an enchant), name, qty (of this item a craft), profession, mine (one of yours), skill,
    skill_exact, where (where it's learned), teach {item_id, name}, others [{item_id, name, qty}] (the
    other materials), out_qty, expected (Crafting's expected profit; None: not a craft of yours)}]."""
    tab = recipe_table(app, p)
    ids = tab["by_item"].get(iid) or ()
    if not ids:
        return []
    mine = {x["id"] for x in p["professions"]}
    ev = crafting_expected(app, p)
    items = app.items()

    def name(i):
        return (items.get(i) or {}).get("name") or f"Item #{i}"
    out = []
    for rid in ids:
        r = tab["recipes"][rid]
        out.append({"recipe_id": rid, "recipe": r["recipe"], "item_id": r["made"], "name": r["name"],
                    "qty": sum(q for i, q in r["reagents"] if i == iid), "profession": r["profession"],
                    "mine": r["pid"] in mine, "skill": r["skill"], "skill_exact": r["exact"],
                    "skill_text": skill_text(r["skill"], r["exact"]), "where": r["where"],
                    "teach": {"item_id": r["teach"], "name": name(r["teach"])} if r["teach"] else None,
                    "others": [{"item_id": i, "name": name(i), "qty": q} for i, q in r["reagents"] if i != iid],
                    "out_qty": r["out_qty"], "expected": ev.get(rid)})
    out.sort(key=used_in_order)
    return out


def material_facts(app, p, iid):
    """(recipes, professions by how many of them) an item is a material in: the fact line's."""
    tab = recipe_table(app, p)
    count = collections.Counter(tab["recipes"][rid]["profession"] for rid in tab["by_item"].get(iid) or ())
    return sum(count.values()), [k for k, _n in sorted(count.items(), key=lambda x: (-x[1], x[0]))]


def used_in_lua(app, p, names):
    """Used in for Data.lua: {p = {profession names}, mine = {[index] = true}, w = {where texts},
    r = {[recipe] = "made|name|profession index|skill|where index|teach|item.qty;item.qty|out"}} (name:
    an enchant's, the recipe's; a made item's is in names, unless names has another for it: a random
    suffix's, "of the Beast", the market's). The addon builds each item's list from it the first time
    it's asked (ns.UsedIn)."""
    tab = recipe_table(app, p)
    profs, wheres, pidx, widx = [], [], {}, {}
    mine = {x["id"] for x in p["professions"]}
    rows, mine_idx = {}, {}
    for rid, r in tab["recipes"].items():
        if r["profession"] not in pidx:
            profs.append(r["profession"])
            pidx[r["profession"]] = len(profs)
        if r["pid"] in mine:
            mine_idx[pidx[r["profession"]]] = True
        if r["where"] not in widx:
            wheres.append(r["where"])
            widx[r["where"]] = len(wheres)
        if r["made"]:
            names.setdefault(r["made"], r["name"])
        own = r["name"] if not r["made"] or names.get(r["made"]) != r["name"] else ""
        if r["teach"]:
            it = (app.items().get(r["teach"]) or {}).get("name")
            if it:
                names.setdefault(r["teach"], it)
        out_qty = r["out_qty"]
        rows[rid] = "|".join(str(x) for x in (
            r["made"] or "", own.replace("|", "/"), pidx[r["profession"]],
            skill_text(r["skill"], r["exact"]), widx[r["where"]], r["teach"] or "",
            ";".join(f"{i}.{q}" for i, q in r["reagents"]),
            "" if out_qty == 1 else (int(out_qty) if float(out_qty).is_integer() else out_qty)))
    for iid in tab["by_item"]:
        it = (app.items().get(iid) or {}).get("name")
        if it:
            names.setdefault(iid, it)
    return {"p": profs, "mine": mine_idx, "w": [w.replace("|", "/") for w in wheres], "r": rows, "shown": USED_IN_SHOWN}


# ---- Drops in ------------------------------------------------------------------------------------

def creature_zone(c, data, geo):
    """(name, kind) of where a creature lives, as its Enemies view says: its main zone (bestiary.loop's
    map: Bestiary.lua's), else the dungeon it's only inside ("dungeon"); (None, None) when neither."""
    lp = bestiary.loop(c, data, geo)
    name = lp["zone"]["name"] if lp["zone"] else data.get("zone_names", {}).get(lp["map"])
    if name:
        return name, "zone"
    dungeon = data["dungeons"].get(c["dungeon"]) if c.get("dungeon") else None
    if dungeon:
        return dungeon, "dungeon"
    return None, None


def row_title(zone, kind):
    """A Drops in row's name: the zone, and what you do there when it isn't killing creatures."""
    return zone if kind == "zone" else f"{zone} ({kind})"


def _tip(head, lines):
    out = [head] + lines[:TIP_LINES]
    if len(lines) > TIP_LINES:
        out.append(f"+{len(lines) - TIP_LINES} more")
    return out


def _creature_line(name, per10k, verified):
    return f"{name}: {bestiary.classic_text(per10k)}, {staticdata.drop_label(verified)}"


def source_line(name, per10k, what, suffix="", n=None):
    """A Drops in hover line for a node, pool, creature to skin or chest: "Oily Blackmouth School:
    85.0% a catch, 67 here" (n: how many there; None: not counted, e.g. a skin)."""
    return f"{name}: {bestiary.classic_text(per10k)} {what}" + ("" if n is None else f", {n:,} here") + suffix


def chest_line(name, per10k, n):
    """A chest's hover line in Drops in (the addon's the same, from Data.lua's chests)."""
    return source_line(name, per10k, "a chest", n=n)


def chest_table(app, zname):
    """Chests and other objects with recipe items in them (forever-db's recipe sources), once each:
    ({object: (name, [(zone, map, spots)])}, {item: [(object, per10k)]}), in the order Drops in adds
    them (a zone's first likeliest chest gives its map). A chest is counted once a zone name (maps
    that share one, e.g. a zone and a cave of the same name: its first map, every spot); Drops in also
    makes chests of one name and rate one line (forever-db has several "Battered Chest"s), so the
    hover names each once. Data.lua ships them so (drops_in_lua), and the addon makes the same rows
    (ns.DropsIn)."""
    objs = dict(app.db.rows("SELECT id, name FROM objects"))
    spots = collections.defaultdict(collections.Counter)
    for oid, mid in app.db.rows("SELECT object_id, map_id FROM object_spawns WHERE object_id IN "
                                "(SELECT source_id FROM recipe_sources WHERE kind='o') ORDER BY rowid"):
        spots[oid][mid] += 1
    chests, of = {}, collections.defaultdict(list)
    for iid, oid, ch in app.db.rows("SELECT item_id, source_id, chance FROM recipe_sources WHERE kind='o' ORDER BY rowid"):
        per = int(round((ch or 0) * 10000))
        if per <= 0:
            continue
        if oid not in chests:
            at = {}  # zone -> [first map, spots]
            for mid, n in spots.get(oid, {}).items():
                if zname.get(mid):
                    at.setdefault(zname[mid], [mid, 0])[1] += n
            chests[oid] = (objs.get(oid) or "A chest", [(zone, mid, n) for zone, (mid, n) in at.items()])
        if chests[oid][1]:
            of[iid].append((oid, per))
    return {o: c for o, c in chests.items() if c[1]}, dict(of)


def static_drops(app):
    """{"by_item": {item: [row]}, "chests": chest_table's}: where an item comes from besides
    creatures' loot, zone by zone (1.12 loot tables, so each an assumption): gathering nodes (mining,
    herbalism), fishing (pools, and open water's catch shares, gathering.json), skinning (the
    creature's main zone) and chests (forever-db's recipe sources). row: {zone, kind, per10k (the best
    chance a node, catch, skin or chest), map, npc (skinning: the creature), lines (the hover's texts,
    likeliest first), spots}."""
    def compute():
        geo = app.geo()
        zname = dict(app.db.rows("SELECT map_id, name FROM zones"))
        zname.update({mid: z["name"] for mid, z in geo["zones"].items()})
        acc = collections.defaultdict(dict)  # item -> (zone, kind) -> row

        def add(iid, mid, kind, per10k, name, what, n=None, suffix="", npc=None, spots=0):
            """A source in a zone's row; sources of one name and rate are one hover line (forever-db has
            several pools, creatures and chests of one name; a zone's name can cover two maps), their
            counts added up."""
            zone = zname.get(mid)
            if not zone or per10k <= 0:
                return
            r = acc[iid].setdefault((zone, kind), {"zone": zone, "kind": kind, "per10k": 0, "map": mid, "npc": None,
                                                   "lines": {}, "spots": 0})
            if per10k > r["per10k"]:
                r["per10k"], r["map"], r["npc"] = per10k, mid, npc
            k = (name, per10k, what, suffix)
            r["lines"][k] = None if n is None else (r["lines"].get(k) or 0) + n
            r["spots"] += spots
        # gathering nodes: each kind's loot (gathering.node_loot), where its objects grow
        by_name = collections.defaultdict(set)
        for oid, n in geo["nodes"].items():
            by_name[n["name"]].add(oid)
        for node, loot in geo["loot"].items():
            oids = by_name.get(node) or set()
            prof = next((geo["nodes"][o].get("profession") for o in sorted(oids)), None) or "gathering"
            count = collections.Counter(mid for mid, pts in geo["spawns"].items() for o, _x, _y in pts if o in oids)
            for iid, ch in loot.items():
                per = int(round(ch * 10000))
                for mid, n in count.items():
                    add(iid, mid, prof.lower(), per, node, "a node", n, spots=n)
        # fishing: pools, and open water by zone
        for mid, pts in geo.get("pool_spawns", {}).items():
            count = collections.Counter(o for o, _x, _y in pts)
            for oid, n in count.items():
                pool = geo["pools"].get(oid) or {}
                for iid, ch in (pool.get("loot") or {}).items():
                    per = int(round((ch or 0) * 10000))
                    add(iid, mid, "fishing", per, pool.get("name") or "A pool", "a catch", n, spots=n)
        for tier in gathering.data()["fishing"]["tiers"]:
            for zone in tier["zones"]:
                mid = geo["zone_by_name"].get(zone)
                for iid, share in tier["catch"]:
                    per = int(round(share * 10000))
                    add(iid, mid, "fishing", per, "Open water", "a catch", suffix=f" (skill {tier['skill']})")
        # skinning: the creature's main zone (where the Gathering tab counts it)
        home = {}
        for mid, counts in geo["npc_spawns"].items():
            for nid, n in counts.items():
                if n > home.get(nid, (0, None))[0] or (n == home[nid][0] and mid < home[nid][1]):
                    home[nid] = (n, mid)
        for nid, skins in geo["skins"].items():
            npc = geo["npcs"].get(nid) or {}
            if nid not in home:
                continue
            for iid, ch in skins:
                per = int(round((ch or 0) * 10000))
                add(iid, home[nid][1], "skinning", per, npc.get("name") or "A creature", "a skin", npc=nid,
                    spots=home[nid][0])
        # chests and other objects (forever-db's recipe sources)
        chests, of = chest_table(app, zname)
        for iid, cs in of.items():
            same = {}  # (zone, name, per10k) -> [first map, spots]: chests of one name and rate, one line a zone
            for oid, per in cs:
                name, at = chests[oid]
                for zone, mid, n in at:
                    same.setdefault((zone, name, per), [mid, 0])[1] += n
            for (_zone, name, per), (mid, n) in same.items():
                add(iid, mid, "chest", per, name, "a chest", n, spots=n)
        out = {}
        for iid, rows in acc.items():
            lst = []
            for r in rows.values():
                lines = [(k[1], source_line(*k, n=n)) for k, n in r["lines"].items()]
                r["lines"] = [t for _p, t in sorted(lines, key=lambda x: (-x[0], x[1]))]
                lst.append(r)
            out[iid] = lst
        return {"by_item": out, "chests": (chests, of)}
    return app.cached(("drops_in_static", app._fdb_key()), compute, keep=CACHE_KEEP)


def drops_order(r):
    """World and level-wide drops first, then the verified rates, likeliest first, then where there's
    most of it (creatures, or nodes, pools, chests), then by name (ns.DropsIn)."""
    return (r["kind"] not in ("world", "level"), not r["verified"], -(r["per10k"] or 0), -r["weight"], r["name"])


def drops_in(app, p, iid):
    """Where an item drops, zone by zone: [{name (the zone, and what you do there: "(mining)",
    "(dungeon)"...), zone, kind ("zone", "dungeon", "mining", "herbalism", "fishing", "skinning", "chest";
    "world": a random world drop; "level": a level-wide drop), chance, per10k, verified, tag, npc (the
    best creature: a click opens it), n (creatures there), map, tip (the hover's lines), chance_text (the
    number as the game words it)}]. Creatures as Sources and Enemies have them (App.droppers: the ones
    you can fight, rates and labels the bestiary's), grouped by where they live, each zone's best first;
    the rest from static_drops."""
    data = app.bestiary_data()
    geo = app.geo()
    rows = []
    world_lv = app.mob_data()["world"].get(iid)
    if world_lv:  # (the learn note says the same: staticdata.item_sources)
        rows.append({"name": staticdata.world_drop_text(world_lv), "zone": None, "kind": "world", "chance": None,
                     "per10k": None, "verified": None, "tag": None, "npc": None, "n": 0, "weight": 0, "map": None,
                     "tip": [staticdata.world_drop_text(world_lv),
                             f"Any creature from level {world_lv} up can drop it, rarely: one creature's rate says nothing."]})
    else:
        drops = app.droppers(p["faction"]).get(iid) or ()
        if iid in data["level_wide"] and drops:
            lv = [bestiary.level_of(data["creatures"][nid]) for _c, nid, _v, _d in drops]
            ch, nid, v, _d = drops[0]
            lo, hi = min(lv), max(lv)
            name = f"Drops level-wide, levels {lo}-{hi}" if lo != hi else f"Drops level-wide, level {lo}"
            lines = [_creature_line(f"{data['creatures'][n]['name']} (level {bestiary.level_of(data['creatures'][n])})",
                                    int(round(c * 10000)), vv) for c, n, vv, _x in drops]
            rows.append({"name": name, "zone": None, "kind": "level", "chance": ch, "per10k": int(round(ch * 10000)),
                         "verified": v, "tag": staticdata.drop_label(v), "npc": nid, "n": len(drops),
                         "weight": len(drops), "map": None,
                         "tip": _tip(name, ["Creatures of every kind around these levels drop it."] + lines)})
        else:
            groups = {}
            for ch, nid, v, _d in drops:
                c = data["creatures"][nid]
                zone, kind = creature_zone(c, data, geo)
                if zone:
                    groups.setdefault((zone, kind), []).append((ch, nid, v, c))
            for (zone, kind), cs in groups.items():
                ch, nid, v, c = cs[0]
                lp = bestiary.loop(c, data, geo)
                rows.append({"name": row_title(zone, kind), "zone": zone, "kind": kind, "chance": ch,
                             "per10k": int(round(ch * 10000)), "verified": v, "tag": staticdata.drop_label(v), "npc": nid,
                             "n": len(cs), "weight": len(cs), "map": lp["map"],
                             "tip": _tip(row_title(zone, kind), [_creature_line(x[3]["name"], int(round(x[0] * 10000)), x[2])
                                                                 for x in cs])})
    for r in static_drops(app)["by_item"].get(iid) or ():
        title = row_title(r["zone"], r["kind"])
        rows.append({"name": title, "zone": r["zone"], "kind": r["kind"], "chance": r["per10k"] / 10000,
                     "per10k": r["per10k"], "verified": False, "tag": staticdata.drop_label(False), "npc": r["npc"],
                     "n": len(r["lines"]), "weight": r["spots"], "map": r["map"], "tip": _tip(title, r["lines"])})
    rows.sort(key=drops_order)
    for r in rows:  # (the row's number as the game words it: ns.ClassicText)
        r["chance_text"] = bestiary.classic_text(r["per10k"]) if r["per10k"] is not None else ""
    return rows


def drops_in_lua(app, p):
    """Drops in for Data.lua: the creature rows the addon makes from Bestiary.lua (ns.DroppedBy) plus
    {lw = {[item] = true} (level-wide drops), rare = {[item] = "npc.per10k;..."} (rare recipe drops only
    the 1.12 tables list: App.droppers' None), rows = {[item] = {"zone|kind|per10k|map|npc|spots|line~line"}}
    (static_drops but chests), and the chests once each (chest_table): zones = {names}, chests =
    {[object] = "zone index.map.spots;...|name"}, chestOf = {[item] = "object.per10k;..."}}."""
    data = app.bestiary_data()
    rare = collections.defaultdict(list)
    for iid, ds in app.droppers(p["faction"]).items():
        for ch, nid, _v, d in ds:
            if d is None:
                rare[iid].append(f"{nid}.{int(round(ch * 10000))}")
    static = static_drops(app)
    rows = {}
    for iid, rs in static["by_item"].items():
        rs = [r for r in rs if r["kind"] != "chest"]
        if rs:
            rows[iid] = ["|".join(str(x) for x in (r["zone"].replace("|", "/"), r["kind"], r["per10k"], r["map"], r["npc"] or "",
                                                   r["spots"], "~".join(t.replace("~", "-").replace("|", "/")
                                                                        for t in r["lines"])))
                         for r in sorted(rs, key=lambda r: (r["zone"], r["kind"]))]
    chests, of = static["chests"]
    zones, zidx = [], {}
    for _name, at in chests.values():
        for zone, _mid, _n in at:
            if zone not in zidx:
                zones.append(zone)
                zidx[zone] = len(zones)
    return {"lw": {iid: True for iid in sorted(data["level_wide"])}, "rare": {k: ";".join(v) for k, v in rare.items()},
            "rows": rows, "tip": TIP_LINES, "zones": zones,
            "chests": {oid: ";".join(f"{zidx[z]}.{mid}.{n}" for z, mid, n in at) + "|" + name.replace("|", "/")
                       for oid, (name, at) in chests.items()},
            "chestOf": {iid: ";".join(f"{oid}.{per}" for oid, per in cs) for iid, cs in of.items()}}


# ---- the item's text -----------------------------------------------------------------------------

QUALITY_WORDS = {"POOR": "Poor", "COMMON": "Common", "UNCOMMON": "Uncommon", "RARE": "Rare", "EPIC": "Epic",
                 "LEGENDARY": "Legendary", "ARTIFACT": "Artifact", "HEIRLOOM": "Heirloom"}
QUALITY_IDS = ("POOR", "COMMON", "UNCOMMON", "RARE", "EPIC", "LEGENDARY", "ARTIFACT", "HEIRLOOM")  # the game's 0-7
# armour slots by the game's inventory type (INVTYPE_ without its prefix: Blizzard's API says TWOHWEAPON)
SLOT_WORDS = {"HEAD": "helm", "SHOULDER": "shoulders", "CHEST": "chest", "ROBE": "chest", "WAIST": "belt",
              "LEGS": "legs", "FEET": "boots", "WRIST": "bracers", "HAND": "gloves", "CLOAK": "cloak", "FINGER": "ring",
              "NECK": "necklace", "TRINKET": "trinket", "SHIELD": "shield", "HOLDABLE": "off-hand item",
              "TABARD": "tabard", "BODY": "shirt", "RELIC": "relic"}
MATERIAL_SLOTS = ("HEAD", "SHOULDER", "CHEST", "ROBE", "WAIST", "LEGS", "FEET", "WRIST", "HAND")  # "leather gloves"
INV_TYPES = {1: "HEAD", 2: "NECK", 3: "SHOULDER", 4: "BODY", 5: "CHEST", 6: "WAIST", 7: "LEGS", 8: "FEET", 9: "WRIST",
             10: "HAND", 11: "FINGER", 12: "TRINKET", 13: "WEAPON", 14: "SHIELD", 15: "RANGED", 16: "CLOAK",
             17: "2HWEAPON", 18: "BAG", 19: "TABARD", 20: "ROBE", 21: "WEAPONMAINHAND", 22: "WEAPONOFFHAND",
             23: "HOLDABLE", 24: "AMMO", 25: "THROWN", 26: "RANGEDRIGHT", 27: "QUIVER", 28: "RELIC"}
WEAPON_WORDS = {"Staves": "staff", "Fist Weapons": "fist weapon", "Fishing Poles": "fishing pole",
                "Thrown": "thrown weapon", "Miscellaneous": "weapon"}
GENERIC = ("Other", "Miscellaneous", "Junk")  # a subclass that says less than its class


def money_text(c):
    """Copper in plain words, as the addon writes it (ns.Money(c, true)): "1g 20s", "1s 5c", "7c"."""
    c = int(c or 0)
    g, s, cc = c // 10000, (c % 10000) // 100, c % 100
    if g > 0:
        return f"{g}g {s}s"
    if s > 0:
        return f"{s}s {cc}c"
    return f"{cc}c"


def slot_of(token):
    """The game's inventory type -> its INVTYPE_ name without the prefix ("CHEST", "2HWEAPON")."""
    if isinstance(token, int):
        return INV_TYPES.get(token)
    if isinstance(token, str) and token:
        t = token.upper()
        t = t[len("INVTYPE_"):] if t.startswith("INVTYPE_") else t
        return "2HWEAPON" if t == "TWOHWEAPON" else t
    return None


def weapon_word(sub):
    if sub in WEAPON_WORDS:
        return WEAPON_WORDS[sub]
    w = (sub or "weapon").lower()
    return w[:-1] if w.endswith("s") else w


def fact_line(f):
    """An item with no game text: a line of plain facts (grey), from what the app knows, missing ones
    left out. f: {quality ("UNCOMMON"), cls, sub, ilvl, req, sell, slot (slot_of's), uses (recipes it's a
    material in), profs (their professions, most first)}. The addon writes the same (ns.FactLine).
      "Cloth: a material in 23 recipes (Tailoring, First Aid)."   "Junk: merchants pay 1s 5c."
      "Uncommon leather chest, item level 25, requires level 20."  "Potion, requires level 5. Merchants pay 10c." """
    cls, sub = f.get("cls") or "", f.get("sub") or ""
    what = sub if sub and sub != cls and sub not in GENERIC else cls
    uses = f.get("uses") or 0
    if uses:
        profs = list(f.get("profs") or ())
        named = ", ".join(profs[:FACT_PROFS]) + (f" and {len(profs) - FACT_PROFS} more" if len(profs) > FACT_PROFS else "")
        return f"{what or 'Item'}: a material in {uses} recipe{'s' if uses != 1 else ''}" + (f" ({named})." if named else ".")
    sell = f.get("sell") or 0
    if f.get("quality") == "POOR":
        return f"Junk: merchants pay {money_text(sell)}." if sell else "Junk: no merchant buys it."
    q = QUALITY_WORDS.get(f.get("quality") or "")
    slot = f.get("slot")
    gear = None
    if cls == "Weapon":
        gear = weapon_word(sub)
    elif cls == "Armor" and slot in SLOT_WORDS:
        gear = SLOT_WORDS[slot]
        if slot in MATERIAL_SLOTS and sub and sub not in GENERIC and sub != cls:
            gear = f"{sub.lower()} {gear}"
    elif cls == "Armor" and sub:
        gear = f"{sub.lower()} armor" if sub not in GENERIC and sub != cls else "armor"
    if gear:
        text = f"{q} {gear}" if q else gear[:1].upper() + gear[1:]
        if f.get("ilvl"):
            text += f", item level {f['ilvl']}"
        if (f.get("req") or 0) > 1:
            text += f", requires level {f['req']}"
        return text + "."
    if cls == "Recipe" and sub:
        what = f"{sub} recipe"
    if not what:
        return None
    text = what
    if (f.get("req") or 0) > 1:
        text += f", requires level {f['req']}"
    return text + (f". Merchants pay {money_text(sell)}." if sell else ". No merchant buys it.")


def item_slot(app, iid):
    """The item's slot: Blizzard's answer (items.text), else the game client's table."""
    t = app.db.scalar("SELECT text FROM items WHERE id=?", (iid,))
    try:
        inv = (json.loads(t) if t else {}).get("inv")
    except ValueError:
        inv = None
    if not inv:
        inv = app.db.scalar("SELECT inv_type FROM client_items WHERE id=?", (iid,))
    return slot_of(inv)


def item_facts(app, p, iid):
    """The facts fact_line reads, as the app has them."""
    it = app.items().get(iid) or {}
    uses, profs = material_facts(app, p, iid)
    return {"quality": it.get("quality"), "cls": it.get("item_class"), "sub": it.get("item_subclass"),
            "ilvl": it.get("level"), "req": it.get("required_level"), "sell": it.get("sell_price"),
            "slot": item_slot(app, iid), "uses": uses, "profs": profs}


def _text_lines(t):
    """Blizzard's item text (staticdata.item_text) as tooltip lines: its Use: / Equip: lines, then
    the flavor text in quotes, as the game shows them."""
    try:
        t = json.loads(t) if t else {}
    except ValueError:
        return []
    return [s for s in t.get("s") or () if isinstance(s, str)] + ([f'"{t["d"]}"'] if isinstance(t.get("d"), str) else [])


def description(app, p, iid):
    """The item's text for the item view: {"lines", "kind", "note"}, the first there is of: what your
    addon read in game (kind "game": the tooltip's flavor, Use:, Equip:, Chance on hit: and Teaches
    lines), Blizzard's WoW: Forever answer ("forever"), its Classic Era answer ("classic", with a
    note), the game client's flavor text ("client"), else a line of plain facts ("facts")."""
    row = app.db.one("SELECT lines FROM item_text_seen WHERE item_id=?", (iid,))
    if row:
        try:
            lines = [x[1] for x in json.loads(row[0] or "[]") if isinstance(x, list) and len(x) > 1 and isinstance(x[1], str)]
        except ValueError:
            lines = []
        if lines:
            return {"lines": lines, "kind": "game", "note": None}
    it = app.db.one("SELECT source, text FROM items WHERE id=?", (iid,))
    if it and it[0] in ("forever", "classic"):
        lines = _text_lines(it[1])
        if lines:
            return {"lines": lines, "kind": it[0], "note": CLASSIC_NOTE if it[0] == "classic" else None}
    flavor = app.db.scalar("SELECT description FROM client_items WHERE id=?", (iid,))
    if flavor:
        return {"lines": [f'"{flavor}"'], "kind": "client", "note": None}
    line = fact_line(item_facts(app, p, iid))
    return {"lines": [line] if line else [], "kind": "facts", "note": None}


def desc_lua():
    """The fact line's words for Data.lua (ns.FactLine): one table, so the game's text is the app's."""
    return {"q": {i: QUALITY_WORDS[q] for i, q in enumerate(QUALITY_IDS)}, "slots": SLOT_WORDS,
            "material": {s: True for s in MATERIAL_SLOTS}, "weapons": WEAPON_WORDS, "generic": {g: True for g in GENERIC},
            "profs": FACT_PROFS}


def untexted(app, ids, cap=1000):
    """Items the addon reads the tooltip text of in the background (Export.lua): the ones the app
    shows that it has no game text for yet, up to cap."""
    seen = {r[0] for r in app.db.rows("SELECT item_id FROM item_text_seen")}
    return sorted(i for i in ids if isinstance(i, int) and i not in seen)[:cap]


def data_lua(app, p, names, ids):
    """Everything the item view's new sections need in Data.lua (addon.build_data's "itemview")."""
    return {"usedin": used_in_lua(app, p, names), "dropsin": drops_in_lua(app, p), "desc": desc_lua(),
            "untexted": untexted(app, ids)}

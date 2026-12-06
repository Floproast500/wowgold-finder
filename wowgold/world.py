"""Quests, profession trainers and holidays from forever-db, next to the numbers from your own data:
the quests worth the most XP (or gold) at your level (Farming -> Quests), where to train a profession
when you near its cap (Gathering), and the yearly events coming up (Market). Also the zones: whose
land each one is (contested zones are open to the other faction on PvP rulesets), the levels it's
for, and the nearest mailbox to a loop.
"""
import calendar
import json
import math
import re
import time
from collections import defaultdict

from .places import Places

QUEST_BELOW = 9    # quests up to 9 levels below you still give some XP (10% at 10+ below)
QUEST_ABOVE = 2    # quests you can pick up within 2 levels are listed as "at level N"
QUEST_HARDER = 4   # ...and none more than 4 levels above you (level-60 holiday and war-effort quests
                   # anyone can pick up would top every list)
RANK_CAPS = (75, 150, 225, 300)   # Apprentice, Journeyman, Expert, Artisan
TRAIN_LEVEL = {150: 10, 225: 20, 300: 35}  # character level each rank needs
HOLIDAY_DAYS = 60  # holidays starting within this many days (or on now)
MEASURED_RUNS = 3  # forever-db's time for a quest counts from this many players' runs (one run can be 30 s)


def friendly(fac, faction):
    """An NPC you can talk to: friendly to your faction ('A' / 'H') or to both ('AH')."""
    return fac in ("AH", "A" if faction == "alliance" else "H")


def quest_xp(xp, qlevel, level):
    """Classic quest XP at your level: full until you're 6 levels above the quest, then 80, 60,
    40 and 20%, then 10%."""
    if not xp:
        return 0
    d = level - (qlevel or level)
    mult = 1.0 if d <= 5 else {6: 0.8, 7: 0.6, 8: 0.4, 9: 0.2}.get(d, 0.1)
    return int(xp * mult)


def _place(npc, data, zones, places=None):
    """(map, x, y, zone) where an NPC stands, in a zone the app knows: one of its own spots
    (places.Places.npc: where you saw it, a spot the server agrees with, the one in a town...); one
    inside a dungeon: the dungeon's entrance (zone: the dungeon's name)."""
    at = (places or Places.of(data)).npc(npc, zones)
    if not at:
        dungeon = (data["creatures"].get(npc) or {}).get("dungeon")
        at = (data.get("entrances") or {}).get(dungeon)
        if at and at[0] in zones:
            return at[0], at[1], at[2], (data.get("dungeons") or {}).get(dungeon) or zones[at[0]]
        return None
    mid, x, y = at
    return mid, x, y, zones[mid]


def load_quest_rewards(db):
    """{quest: [(item, choice)]}: what a quest gives (choice: pick one of these)."""
    out = defaultdict(list)
    for qid, iid, choice in db.rows("SELECT quest_id, item_id, choice FROM quest_rewards"):
        out[qid].append((iid, bool(choice)))
    for qid, items in db.rows("SELECT quest_id, items FROM quest_api WHERE items IS NOT NULL"):
        if qid not in out:  # forever-db has none: the ones Blizzard's API names
            out[qid] = [(iid, bool(choice)) for iid, choice in json.loads(items)]
    return dict(out)


def load_quest_starters(db):
    """{quest: [items that start it]} (looted or handed to you)."""
    out = defaultdict(list)
    for iid, qid in db.rows("SELECT item_id, quest_id FROM quest_starters ORDER BY item_id"):
        out[qid].append(iid)
    return dict(out)


def load_starter_sources(db):
    """{item: [(kind, id, chance)]} for every quest-starting item: "c" a creature drops it, "o" an
    object holds it, "q" a quest hands it out. forever-db's quest items first, then the 1.12 loot
    tables, then the container it comes in (the container's own sources, chances multiplied)."""
    wanted = {r[0] for r in db.rows("SELECT item_id FROM quest_starters")}
    if not wanted:
        return {}
    qi, drops, inside, reward_of = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    for iid, kind, sid, ch in db.rows("SELECT item_id, kind, source_id, chance FROM quest_items"):
        qi[iid].append((kind, sid, ch))
    for nid, iid, ch in db.rows("SELECT npc_id, item_id, chance FROM creature_drops"):
        drops[iid].append(("c", nid, ch))
    for cid, iid in db.rows("SELECT container_id, item_id FROM container_loot"):
        if iid in wanted:
            inside[iid].append(cid)
    for qid, iid in db.rows("SELECT quest_id, item_id FROM quest_rewards"):
        reward_of[iid].append(qid)
    for qid, items in db.rows("SELECT quest_id, items FROM quest_api WHERE items IS NOT NULL"):
        for iid, _choice in json.loads(items):
            if qid not in reward_of[iid]:
                reward_of[iid].append(qid)

    def direct(iid):
        return (qi.get(iid) or drops.get(iid) or []) + [("q", q, 1.0) for q in reward_of.get(iid, ())]
    out = {}
    for iid in wanted:
        src = direct(iid)
        for cid in inside.get(iid, ()):
            src += [(k, sid, ch) for k, sid, ch in direct(cid)]
        if src:
            out[iid] = src
    return out


def starter_place(iid, sources, data, zone_names, name_of=None, objects=None, ender_of=None, places=None):
    """Where a quest-starting item comes from: {item, name, npc, from, map, x, y, zone} at the source
    most likely to give it that has a place (sources: [(kind, id, chance)]), or None. A creature
    that drops it; an object that holds it (objects: f(id) -> (name, {map: [(x, y)]})); a quest that
    hands it out: whoever takes that quest back (ender_of: f(quest) -> {npc, name, map, x, y, zone})."""
    item = None
    places = places or Places.of(data)
    for kind, sid, _ch in sorted(sources or (), key=lambda s: -(s[2] or 0)):
        at = None
        if kind == "c":
            c = data["creatures"].get(sid)
            place = _place(sid, data, zone_names, places) if c else None
            if place:
                at = {"npc": sid, "from": c["name"], "map": place[0], "x": place[1], "y": place[2], "zone": place[3]}
        elif kind == "o" and objects:
            name, spawns = objects(sid)
            best = places.obj(spawns, zone_names)
            if name and best:
                mid, x, y = best
                at = {"from": name, "map": mid, "x": x, "y": y, "zone": zone_names[mid]}
        elif kind == "q" and ender_of:
            e = ender_of(sid)
            if e and e.get("map"):
                at = {"npc": e.get("npc"), "from": e["name"], "map": e["map"], "x": e["x"], "y": e["y"], "zone": e["zone"]}
        if at:
            item = item or (name_of(iid) if name_of else None) or f"Item #{iid}"
            return dict(at, item=iid, name=f"{item} (from {at['from']})")
    return None


def load_quest_info(db):
    """{quest: {"enders": ["c123", "o45"], "objective": text}}."""
    return {r[0]: {"enders": json.loads(r[1] or "[]"), "objective": r[2]}
            for r in db.rows("SELECT quest_id, enders, objective FROM quest_info")}


BOUND = ("ON_ACQUIRE", "QUEST")  # soulbound when you get it: only a vendor will take it


def item_value(prices, facts, iid):
    """(value of one to you, proven): what buyers pay on your auction house after the cut for items
    you can trade, never below what a vendor pays; a vendor's price for soulbound ones. facts: item
    facts from the game client and the API (staticdata.load_item_facts)."""
    f = facts.get(iid) or {}
    vendor = f.get("sell_price") or 0
    if f.get("binding") in BOUND:
        return vendor, True
    v, proven = prices.unit(iid)
    if vendor and vendor >= v:
        return vendor, True
    return v, proven


def reward_value(rewards, value_of):
    """(copper, [{item_id, value, choice, best}]): every fixed reward plus the best of the choices."""
    items, fixed, best = [], 0, None
    for iid, choice in rewards or ():
        v, proven = value_of(iid)
        x = {"item_id": iid, "value": round(v), "choice": choice, "proven": proven}
        items.append(x)
        if choice:
            if best is None or v > best["value"]:
                best = x
        else:
            fixed += v
    if best:
        best["best"] = True
    items.sort(key=lambda x: (x["choice"], -x["value"]))
    return round(fixed + (best["value"] if best else 0)), items


CLASS_NAMES = {1: "Warrior", 2: "Paladin", 3: "Hunter", 4: "Rogue", 5: "Priest", 7: "Shaman", 8: "Mage", 9: "Warlock",
               11: "Druid"}
RACE_NAMES = {1: "Human", 2: "Orc", 3: "Dwarf", 4: "Night Elf", 5: "Undead", 6: "Tauren", 7: "Gnome", 8: "Troll"}


def quest_text(text, name=None, cls=None, race=None, female=None):
    """Quest text for you: $N your name, $C your class, $R your race, $Gmale:female; by your gender
    (both when unknown), $B a space."""
    if not text:
        return text
    text = re.sub(r"\$[Bb]", " ", text)
    text = re.sub(r"\$[Gg]\s*([^:;]*):([^;]*);",
                  lambda m: m.group(1).strip() if female is False else m.group(2).strip() if female else
                  f"{m.group(1).strip()}/{m.group(2).strip()}", text)
    text = re.sub(r"\$[Nn]", name or "you", text)
    text = re.sub(r"\$[Cc]", (cls or "adventurer").lower() if cls else "adventurer", text)
    text = re.sub(r"\$[Rr]", race or "adventurer", text)
    return re.sub(r"\s+", " ", text).strip()


def load_quests(db):
    """Every quest: forever-db's, with the XP and money Blizzard's API gives where forever-db has none.
    A quest no source gives a level (a few of WoW: Forever's repeatable turn-ins) is taken to be the
    level you can pick it up at: an estimate that errs low (its XP drops off sooner)."""
    return [{"id": r[0], "name": r[1], "level": r[2] or r[3], "min": r[3], "xp": r[4], "money": r[5], "seconds": r[6],
             "runs": r[7], "givers": json.loads(r[8] or "[]")}
            for r in db.q("SELECT q.id, q.name, q.level, q.min_level, "
                          "CASE WHEN COALESCE(q.xp, 0) > 0 THEN q.xp ELSE COALESCE(a.xp, q.xp) END, "
                          "CASE WHEN COALESCE(q.xp, 0) > 0 OR q.money IS NOT NULL THEN q.money ELSE a.money END, "
                          "q.seconds, q.runs, q.givers FROM quests q LEFT JOIN quest_api a ON a.quest_id = q.id")]


def load_quest_reqs(db):
    """{quest: {races, classes, single, group, exclusive, breadcrumb}} for quests not everyone can take."""
    return {r[0]: {"races": r[1], "classes": r[2], "single": json.loads(r[3] or "[]"), "group": json.loads(r[4] or "[]"),
                   "exclusive": json.loads(r[5] or "[]"), "breadcrumb": r[6]}
            for r in db.q("SELECT quest_id, races, classes, pre_single, pre_group, exclusive, breadcrumb_for "
                          "FROM quest_reqs")}


# race bits (race id - 1) by faction, and WoW: Forever's own bit that marks a whole faction's quest
FACTION_RACES = {"alliance": 1 | 4 | 8 | 64,     # Human, Dwarf, Night Elf, Gnome
                 "horde": 2 | 16 | 32 | 128}      # Orc, Undead, Tauren, Troll
FACTION_BIT = {"alliance": 1 << 32, "horde": 1 << 33}
CLASSIC_RACES = (1 << 32) - 1


def race_ok(mask, faction, race=None):
    """Can your faction (and your race, when known) take a quest with this race mask? A Forever
    faction bit says whose quest it is; without one, a race of your faction must be in the mask."""
    if not mask:
        return True
    low, forever = mask & CLASSIC_RACES, mask & (FACTION_BIT["alliance"] | FACTION_BIT["horde"])
    if forever:
        if not mask & FACTION_BIT[faction]:
            return False
    elif not low & FACTION_RACES[faction]:
        return False
    if race and low:
        return bool(low & (1 << (race - 1)))
    return True


def class_ok(mask, cls=None):
    """Can your class (when known) take a quest with this class mask (bit = class id - 1)?"""
    return not mask or not cls or bool(mask & (1 << (cls - 1)))


def own_races(mask, faction):
    """The race bits a quest of your faction is limited to (0: any race of your faction), for
    the addon, which knows your race: the same answer as race_ok with your race."""
    low = (mask or 0) & CLASSIC_RACES
    mine = low & FACTION_RACES[faction]
    return 0 if not low or mine == FACTION_RACES[faction] else (mine or low)


def prereq_check(by_id, reqs, faction, cls=None, race=None):
    """f(req, level) -> True when a quest's earlier quests can't have been done by `level`:
    every any-of prerequisite (or one all-of prerequisite) is another faction's, race's or
    class's quest, one you can't pick up before a higher level, or locked the same way itself.
    Quests not in the data count as open: the app can't tell which quests you've done (the
    addon checks that in game)."""
    memo = {}

    def locked(qid, at, path):
        if (qid, at) in memo:
            return memo[(qid, at)]
        q = by_id.get(qid)
        if q is None or qid in path:  # unknown, or a loop in the data
            return False
        r = reqs.get(qid) or {}
        out = ((q["min"] or 1) > at or not race_ok(r.get("races"), faction, race)
               or not class_ok(r.get("classes"), cls) or pre(r, at, path | {qid}))
        memo[(qid, at)] = out
        return out

    def pre(r, at, path=frozenset()):
        single = [locked(p, at, path) for p in r.get("single") or ()]
        if single and all(single):
            return True
        return any(locked(p, at, path) for p in r.get("group") or ())
    return pre


def quest_open(r, done):
    """A quest you can take, by the quests you've done (the addon's ns.QuestOpen, Farming.lua): not
    done, one of its any-of earlier quests done (r["pre"]), all of its all-of ones (r["pre_all"]),
    none that shuts it out (r["exclusive"]) and, for a breadcrumb, the quest it leads to not done yet."""
    if r["id"] in done:
        return False
    if r.get("pre") and not any(q in done for q in r["pre"]):
        return False
    if any(q not in done for q in r.get("pre_all") or ()):
        return False
    if any(q in done for q in r.get("exclusive") or ()):
        return False
    return not (r.get("breadcrumb") and r["breadcrumb"] in done)


def _npc_at(ref, data, zone_names, faction, places=None):
    """{npc, name, map, x, y, zone} for a quest giver or ender ("c123") friendly to you with a known
    place; {"object": id} for an object ("o45"); None otherwise."""
    kind, gid = ref[:1], ref[1:]
    if not gid.isdigit():
        return None
    if kind == "o":
        return {"object": int(gid)}
    c = data["creatures"].get(int(gid))
    if c is None or not friendly(c.get("fac"), faction):
        return None
    place = _place(int(gid), data, zone_names, places)
    if not place:
        return None
    mid, x, y, zone = place
    return {"npc": int(gid), "name": c["name"], "map": mid, "x": x, "y": y, "zone": zone}


def quests(qs, data, zone_names, faction, level, reqs=None, cls=None, race=None, more=None, sort="xp", every=False,
           places=None):
    """Quests at your level by XP (sort="gold": by money plus reward items, with the repeatable ones that
    pay money and no XP): what each gives you now,
    its money and items, who gives it and where, who you hand it in to, what it asks, and how long
    it took players (forever-db's measured runs) where known. Quests you can't take are left out:
    another faction's, race's or class's (race and class when known), and those whose earlier
    quests you can't have done yet (reqs: load_quest_reqs). more: {"rewards": load_quest_rewards,
    "info": load_quest_info, "value": f(item) -> (copper, proven), "text": f(text) -> text}. every: quests
    of every level, not just the ones around yours. places: where NPCs stand (places.Places)."""
    reqs, more = reqs or {}, more or {}
    places = places or Places.of(data)
    rewards, info, value_of = more.get("rewards") or {}, more.get("info") or {}, more.get("value")
    starters, start_at = more.get("starters") or {}, more.get("starter_place")
    text_of = more.get("text") or quest_text
    shut = prereq_check({q["id"]: q for q in qs}, reqs, faction, cls, race)
    rows = []
    for q in qs:
        # turn-ins that pay money and no XP, to repeat (Alterac Valley supplies, the Argent Dawn, the
        # fishing contest...): only in the list by gold (and for the addon, which sorts it itself)
        repeat = not q["xp"] and (q["money"] or 0) > 0
        if (not q["xp"] and not (repeat and (sort == "gold" or every))) or not q["level"] or not q["name"]:
            continue
        need = q["min"] or 1
        if not every and (need > level + QUEST_ABOVE or q["level"] < level - QUEST_BELOW
                          or q["level"] > level + QUEST_HARDER):
            continue
        r = reqs.get(q["id"]) or {}
        if not race_ok(r.get("races"), faction, race) or not class_ok(r.get("classes"), cls):
            continue
        if r and shut(r, max(level, need), frozenset({q["id"]})):
            continue
        giver, usable = None, False  # quests with no known giver (battlegrounds, item drops) can't be planned
        for g in q["givers"]:
            kind, gid = g[:1], g[1:]
            if not gid.isdigit():
                continue
            if kind == "o":
                usable = True
                continue
            c = data["creatures"].get(int(gid))
            if c is None or not friendly(c.get("fac"), faction):
                continue
            usable = True
            place = _place(int(gid), data, zone_names, places)
            if place and not giver:
                mid, x, y, zone = place
                giver = {"npc": int(gid), "name": c["name"], "map": mid, "x": x, "y": y, "zone": zone}
        if not usable and not q["givers"] and start_at:
            # no one gives it: an item you loot starts it, so it begins where that item drops
            giver = next((pl for pl in (start_at(i) for i in starters.get(q["id"]) or ()) if pl), None)
            usable = giver is not None
        if not usable:
            continue  # only the other faction gives it (or nothing and nobody starts it)
        xp = quest_xp(q["xp"], q["level"], level)
        # players' measured time: from MEASURED_RUNS runs (questtime.add also keeps it no shorter than
        # the fights the quest needs; otherwise it gets an estimate)
        minutes = round(q["seconds"] / 60, 1) if q["seconds"] and (q["runs"] or 0) >= MEASURED_RUNS else None
        items_value, items = reward_value(rewards.get(q["id"]), value_of) if value_of else (0, [])
        gold = (q["money"] or 0) + items_value
        qi = info.get(q["id"]) or {}
        ender = None
        for ref in qi.get("enders") or ():
            ender = _npc_at(ref, data, zone_names, faction, places) if isinstance(ref, str) else None
            if ender:
                break
        rows.append({"id": q["id"], "name": q["name"], "level": q["level"], "min_level": need,
                     "xp": xp, "xp_full": q["xp"], "money": q["money"] or 0, "minutes": minutes,
                     "items_value": items_value, "rewards": items, "gold": gold,
                     "gold_h": int(gold * 60 / minutes) if minutes and gold else None,
                     "ender": ender, "objective": text_of(qi.get("objective")),
                     "runs": q["runs"] or 0, "xp_h": int(xp * 60 / minutes) if minutes else None,
                     "later": need > level, "giver": giver, "repeat": repeat,
                     # for the addon, which knows your race, class and the quests you've done
                     "races": own_races(r.get("races"), faction), "classes": r.get("classes") or 0,
                     "pre": r.get("single") or [], "pre_all": r.get("group") or [],
                     "exclusive": r.get("exclusive") or [], "breadcrumb": r.get("breadcrumb")})
    if sort == "gold":
        rows.sort(key=lambda r: (r["later"], -r["gold"], -r["xp"]))
    else:
        rows.sort(key=lambda r: (r["later"], -r["xp"], -r["money"]))
    return rows


# ---- zones: whose land, which levels, the nearest mailbox ---------------------------------

def load_zone_info(db):
    """{map: {faction 'A' / 'H' / 'C' (contested) / None, lo, hi, cont, bounds (min x, min y, max x, max y)}}."""
    return {r[0]: {"faction": r[1], "lo": r[2], "hi": r[3], "cont": r[4],
                   "bounds": (r[5], r[6], r[7], r[8]) if r[5] is not None else None}
            for r in db.rows("SELECT map_id, faction, min_level, max_level, cont, min_x, min_y, max_x, max_y "
                             "FROM zone_info")}


def load_mailboxes(db):
    """[{map, x, y, cont, wx, wy, faction}]: every mailbox in the open world; faction: whose town
    it stands in ('A' / 'H', '' neutral)."""
    return [{"map": r[0], "x": r[1], "y": r[2], "cont": r[3], "wx": r[4], "wy": r[5], "faction": r[6] or ""}
            for r in db.rows("SELECT map_id, x, y, cont, wx, wy, faction FROM mailboxes")]


def zone_flag(zinfo, mid, faction):
    """'contested' (both factions' land: open PvP on PvP rulesets), 'Alliance land' / 'Horde land'
    (the other faction's: its guards attack you), or None (your own faction's, or unknown)."""
    f = ((zinfo or {}).get(mid) or {}).get("faction")
    if f == "C":
        return "contested"
    if f in ("A", "H") and f != ("A" if faction == "alliance" else "H"):
        return "Alliance land" if f == "A" else "Horde land"
    return None


def zone_levels(zinfo, mid):
    z = (zinfo or {}).get(mid) or {}
    return [z["lo"], z["hi"]] if z.get("lo") and z.get("hi") else None


def zones_for_level(zinfo, zone_names, level, faction, limit=8):
    """Zones whose level range holds your level, the ones it's most in the middle of first:
    [{map_id, zone, lo, hi, flag}]."""
    rows = []
    for mid, z in (zinfo or {}).items():
        lo, hi, name = z.get("lo"), z.get("hi"), (zone_names or {}).get(mid)
        if not lo or not hi or not name or not lo <= level <= hi:
            continue
        rows.append({"map_id": mid, "zone": name, "lo": lo, "hi": hi, "flag": zone_flag(zinfo, mid, faction)})
    rows.sort(key=lambda r: (abs((r["lo"] + r["hi"]) / 2 - level), r["zone"]))
    return rows[:limit]


def to_world(z, x, y):
    """A map position (0-1000) in a zone -> world yards (x north, y west), or None."""
    b = (z or {}).get("bounds")
    if not b:
        return None
    min_x, min_y, max_x, max_y = b
    return max_x - y / 1000 * (max_x - min_x), max_y - x / 1000 * (max_y - min_y)


def nearest_mailbox(zinfo, mailboxes, zone_names, mid, points, faction=None):
    """The mailbox nearest a loop (its stops, map 0-1000 in zone mid), as the crow flies: one in the
    same zone if it has any, else anywhere on the continent; never one in the other faction's towns.
    {map_id, zone, x, y, yards} or None when the zone's world position isn't known or no mailbox
    is on its continent."""
    other = {"alliance": "H", "horde": "A"}.get(faction)
    z = (zinfo or {}).get(mid)
    pts = [to_world(z, p[0], p[1]) for p in points or () if len(p) >= 2]
    pts = [p for p in pts if p]
    if not pts:
        return None
    ok = [m for m in mailboxes or () if m["cont"] == z.get("cont") and not (other and m.get("faction") == other)]
    best, bd = None, None
    for m in [m for m in ok if m["map"] == mid] or ok:
        d = min(math.hypot(m["wx"] - px, m["wy"] - py) for px, py in pts)
        if bd is None or d < bd:
            best, bd = m, d
    if not best:
        return None
    return {"map_id": best["map"], "zone": (zone_names or {}).get(best["map"]), "x": best["x"], "y": best["y"],
            "yards": int(round(bd, -1))}


def load_trainers(db):
    return {r[0]: r[1] for r in db.q("SELECT npc_id, skill_line FROM trainers")}


def trainers(trainer_ids, data, zone_names, faction, skill_lines, here=None, parents=None, places=None):
    """{skill line: [trainer...]} for your professions: trainers friendly to you, the ones in
    your zone first, then the ones on your continent, then the rest."""
    parents = parents or {}
    places = places or Places.of(data)
    out = defaultdict(list)
    for npc, sl in trainer_ids.items():
        if sl not in skill_lines:
            continue
        c = data["creatures"].get(npc)
        if c is None or not friendly(c.get("fac"), faction):
            continue
        place = _place(npc, data, zone_names, places)
        if not place:
            continue
        mid, x, y, zone = place
        out[sl].append({"npc": npc, "name": c["name"], "sub": c.get("sub"), "map": mid, "x": x, "y": y, "zone": zone})
    cont = parents.get(here)
    for sl, rows in out.items():
        rows.sort(key=lambda t: (t["map"] != here, parents.get(t["map"]) != cont, t["zone"], t["name"]))
        out[sl] = rows
    return dict(out)


def next_rank(skill, max_skill=None):
    """The cap you're training for: (cap, level needed) or None at Artisan. Without the live
    maximum from the game, the next Classic cap above your skill."""
    cap = max_skill or next((c for c in RANK_CAPS if skill < c), None) or RANK_CAPS[-1]
    if cap >= RANK_CAPS[-1]:
        return None
    nxt = RANK_CAPS[RANK_CAPS.index(cap) + 1] if cap in RANK_CAPS else None
    return (nxt, TRAIN_LEVEL.get(nxt)) if nxt else None


# ---- holidays --------------------------------------------------------------------------

def unpack_time(v):
    """WoW's packed calendar time -> (year or None for every year, month, day, hour, minute)."""
    minute, hour = v & 63, (v >> 6) & 31
    day, month, year = ((v >> 14) & 63) + 1, ((v >> 20) & 15) + 1, (v >> 24) & 31
    if month > 12 or day > 31:
        return None
    return (None if year == 31 else 2000 + year), month, day, hour, minute


def load_holidays(db):
    return [{"id": r[0], "name": r[1], "hours": json.loads(r[2] or "[]"), "dates": json.loads(r[3] or "[]")}
            for r in db.q("SELECT id, name, hours, dates FROM holidays")]


def holidays(hs, now=None, days=HOLIDAY_DAYS):
    """Named holidays running now or starting within `days`, from the game's calendar data:
    yearly ones (no year in the data) and dated ones still ahead. Times are UTC."""
    now = now or time.time()
    this_year = time.gmtime(now).tm_year
    out = []
    for h in hs:
        if not h["name"] or not h["dates"]:
            continue
        hours = (h["hours"] or [0])[0] or 0
        starts = []
        for v in h["dates"]:
            t = unpack_time(v) if isinstance(v, int) else None
            if not t:
                continue
            year, month, day, hour, minute = t
            for y in ([this_year - 1, this_year, this_year + 1] if year is None else [year]):
                try:
                    starts.append(calendar.timegm((y, month, day, hour, minute, 0)))
                except (ValueError, OverflowError):
                    continue
        for s in sorted(starts):
            end = s + hours * 3600
            if end > now and s < now + days * 86400:
                out.append({"name": h["name"], "start": s, "end": end if hours else None, "now": s <= now,
                            "yearly": any(unpack_time(v) and unpack_time(v)[0] is None for v in h["dates"] if isinstance(v, int))})
                break
    out.sort(key=lambda x: x["start"])
    seen, uniq = set(), []
    for x in out:
        if x["name"] not in seen:
            seen.add(x["name"])
            uniq.append(x)
    return uniq

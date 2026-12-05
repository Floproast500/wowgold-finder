"""Quests, profession trainers and holidays from forever-db, next to the numbers from your own data:
the quests worth the most XP at your level (Farming -> Quests), where to train a profession when
you near its cap (Gathering), and the yearly events coming up (Market).
"""
import calendar
import json
import time
from collections import defaultdict

QUEST_BELOW = 9    # quests up to 9 levels below you still give some XP (10% at 10+ below)
QUEST_ABOVE = 2    # quests you can pick up within 2 levels are listed as "at level N"
QUEST_HARDER = 4   # ...and none more than 4 levels above you (level-60 holiday and war-effort quests
                   # anyone can pick up would top every list)
MAX_QUESTS = 80
RANK_CAPS = (75, 150, 225, 300)   # Apprentice, Journeyman, Expert, Artisan
TRAIN_LEVEL = {150: 10, 225: 20, 300: 35}  # character level each rank needs
MAX_TRAINERS = 4
HOLIDAY_DAYS = 60  # holidays starting within this many days (or on now)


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


def _place(npc, data, zones):
    """(map, x, y, zone) where an NPC stands: its zone with the most spawn points."""
    best, pts = None, []
    for mid, xy in (data["spawns"].get(npc) or {}).items():
        if mid in zones and len(xy) > len(pts):
            best, pts = mid, xy
    if not best:
        return None
    x, y = pts[0]
    return best, x, y, zones[best]


def load_quests(db):
    return [{"id": r[0], "name": r[1], "level": r[2], "min": r[3], "xp": r[4], "money": r[5], "seconds": r[6],
             "runs": r[7], "givers": json.loads(r[8] or "[]")}
            for r in db.q("SELECT id, name, level, min_level, xp, money, seconds, runs, givers FROM quests")]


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


def quests(qs, data, zone_names, faction, level, reqs=None, cls=None, race=None):
    """Quests at your level by XP: what each gives you now, its money, who gives it and where,
    and how long it took players (forever-db's measured runs) where known. Quests you can't take
    are left out: another faction's, race's or class's (race and class when known), and those
    whose earlier quests you can't have done yet (reqs: load_quest_reqs)."""
    reqs = reqs or {}
    shut = prereq_check({q["id"]: q for q in qs}, reqs, faction, cls, race)
    rows = []
    for q in qs:
        if not q["xp"] or not q["level"] or not q["name"]:
            continue
        need = q["min"] or 1
        if need > level + QUEST_ABOVE or q["level"] < level - QUEST_BELOW or q["level"] > level + QUEST_HARDER:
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
            place = _place(int(gid), data, zone_names)
            if place and not giver:
                mid, x, y, zone = place
                giver = {"npc": int(gid), "name": c["name"], "map": mid, "x": x, "y": y, "zone": zone}
        if not usable:
            continue  # only the other faction gives it
        xp = quest_xp(q["xp"], q["level"], level)
        minutes = round(q["seconds"] / 60, 1) if q["seconds"] else None
        rows.append({"id": q["id"], "name": q["name"], "level": q["level"], "min_level": need,
                     "xp": xp, "xp_full": q["xp"], "money": q["money"] or 0, "minutes": minutes,
                     "runs": q["runs"] or 0, "xp_h": int(xp * 60 / minutes) if minutes else None,
                     "later": need > level, "giver": giver,
                     # for the addon, which knows your race, class and the quests you've done
                     "races": own_races(r.get("races"), faction), "classes": r.get("classes") or 0,
                     "pre": r.get("single") or [], "pre_all": r.get("group") or [],
                     "exclusive": r.get("exclusive") or [], "breadcrumb": r.get("breadcrumb")})
    rows.sort(key=lambda r: (r["later"], -r["xp"], -r["money"]))
    return rows[:MAX_QUESTS]


def load_trainers(db):
    return {r[0]: r[1] for r in db.q("SELECT npc_id, skill_line FROM trainers")}


def trainers(trainer_ids, data, zone_names, faction, skill_lines, here=None, parents=None):
    """{skill line: [trainer...]} for your professions: trainers friendly to you, the ones in
    your zone first, then the ones on your continent, then the rest."""
    parents = parents or {}
    out = defaultdict(list)
    for npc, sl in trainer_ids.items():
        if sl not in skill_lines:
            continue
        c = data["creatures"].get(npc)
        if c is None or not friendly(c.get("fac"), faction):
            continue
        place = _place(npc, data, zone_names)
        if not place:
            continue
        mid, x, y, zone = place
        out[sl].append({"npc": npc, "name": c["name"], "sub": c.get("sub"), "map": mid, "x": x, "y": y, "zone": zone})
    cont = parents.get(here)
    for sl, rows in out.items():
        rows.sort(key=lambda t: (t["map"] != here, parents.get(t["map"]) != cont, t["zone"], t["name"]))
        out[sl] = rows[:MAX_TRAINERS]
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

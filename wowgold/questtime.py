"""How long a quest takes when nobody has timed it: what it asks for (forever-db's quest
objectives: so many creatures, items or objects, or a place to find), how long each kill or
pick-up takes at your level (the same kill model as the XP view, with your measured kill speed
once the addon has it), and the trip from the quest giver to the objectives and on to whoever
takes the quest back (walking, flight paths, boats: travel.py).

These are estimates. forever-db's measured times (what players really took, from 3 runs) win
unless they're shorter than the quest's fights alone; an estimate is made for the rest. Quests
that need a group (elites, dungeons), escorts and events, and quests with no known way to their
objectives get no estimate. How many to get comes from forever-db, else from the quest's own text
("Gather 40 Stolen Ore"), else a guess by how many there are."""
import json
import math
import re
from collections import defaultdict

from . import bestiary, farming
from .places import Places

TALK_SECONDS = 45        # picking the quest up, reading it, handing it in
OBJECT_SECONDS = 5       # looting or using a quest object (a chest, a plant, a poster)
UNKNOWN_CHANCE = 0.4     # a quest item's drop rate when the loot table gives none
MIN_CHANCE = 0.05        # rarer than this: a different source is surely meant
MAX_MINUTES = 180        # longer than this: a rare spawn, a group or bad data - no estimate
SHORT_WALK = 240         # seconds: walks shorter than this are walked (no flight master detour)
PIN_SPOTS = 6            # spawn points kept per objective area (map pins)
DELIVERY_YARDS = 100     # a quest with nothing to do but see someone this far away: a delivery
# how many to get when forever-db doesn't say (Forever's own quests): what quests with known
# counts ask for, by how many spawn points there are. (kind, up to this many spawns, count)
GUESS = (("c", 3, 1), ("c", 10, 6), ("c", 30, 8), ("c", None, 10),
         ("o", None, 1),
         ("i", 10, 1), ("i", 30, 2), ("i", None, 6))


def _guess(kind, spawns):
    return next(n for k, up_to, n in GUESS if k == kind and (up_to is None or spawns <= up_to))


# an escort or an event you protect someone through: it takes as long as the NPC walks or the waves
# come, which nothing here knows ("Escort Galen out of danger", "Protect Kinelory")
ESCORT = re.compile(r"\b(escort|protect)\b", re.I)


def count_in_text(text, name):
    """How many of `name` the quest text asks for: 'Gather 40 Stolen Ore' -> 40, 'Slay 8 Farholde
    Priests and 12 Farholde Scouts' -> 12 for 'Farholde Scout'. None when the text doesn't say."""
    if not text or not name:
        return None
    forms = {name, name + "s", name + "es"}
    if name.endswith("y"):
        forms.add(name[:-1] + "ies")
    if name.endswith("f"):
        forms.add(name[:-1] + "ves")
    alts = "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True))
    # (not a longer name that starts the same: "10 Wolf Riders" for "Wolf")
    m = re.search(r"(?<![\d,.])(\d{1,4})\s+(?:%s)(?![\w'])(?-i:(?! [A-Z]))" % alts, text, re.I)
    return int(m.group(1)) if m and int(m.group(1)) > 0 else None


def load(db):
    """Objectives, enders and spots per quest, where quest items come from, and quest objects."""
    info = {}
    for qid, enders, objs, spots, src in db.q("SELECT quest_id, enders, objectives, spots, source_item FROM quest_objectives"):
        info[qid] = {"enders": json.loads(enders or "[]"), "objectives": json.loads(objs or "[]"),
                     "spots": json.loads(spots) if spots else {}, "src": src}
    for qid, text in db.q("SELECT quest_id, objective FROM quest_info WHERE objective IS NOT NULL"):
        if qid in info:
            info[qid]["text"] = text  # what the quest asks for in words (counts, escorts)
    sources = defaultdict(list)
    for iid, kind, sid, ch in db.q("SELECT item_id, kind, source_id, chance FROM quest_items"):
        sources[iid].append((kind, sid, ch))
    objects = {r[0]: r[1] for r in db.q("SELECT id, name FROM objects")}
    ospawns = defaultdict(lambda: defaultdict(list))
    for oid, mid, x, y in db.rows("SELECT object_id, map_id, x, y FROM object_spawns"):
        ospawns[oid][mid].append((x, y))
    want = {o[1] for q in info.values() for o in q["objectives"] if o[0] == "i"}
    items = {r[0]: r[1] for r in db.q("SELECT id, name FROM fdb_items") if r[0] in want}
    return {"info": info, "sources": dict(sources), "objects": objects, "object_spawns": ospawns, "items": items}


class Estimator:
    """Quest times for one character: level, faction (travel), measured kill speed. places: where
    NPCs and objects stand (places.Places)."""

    def __init__(self, qdata, bdata, geo, travel, level, combat=None, competition=0.5, places=None, xp_ratio=1.0):
        self.q, self.b, self.zones, self.travel = qdata, bdata, (geo or {}).get("zones") or {}, travel
        self.places = places or Places.of(bdata)
        self.level = level
        self.measured = combat if combat and (combat.get("kills") or 0) >= farming.MEASURED_KILLS else None
        self.ratio = (self.measured or {}).get("ratio") or 1.0
        self.xp_ratio = xp_ratio or 1.0  # what your kills really give against the XP formula
        self.competition = min(0.9, max(0.0, competition if competition is not None else 0.5))

    # ---- places ----------------------------------------------------------------------
    def _world(self, mid, x, y):
        return self.travel.point(mid, x, y) if self.travel else None

    def _zone_name(self, mid):
        return (self.zones.get(mid) or {}).get("name") or (self.b.get("zone_names") or {}).get(mid)

    def place(self, ref):
        """'c123' / 'o456' -> {name, map, x, y, zone} (places.Places: one of its own spots), or None."""
        kind, sid = (ref[:1], ref[1:]) if isinstance(ref, str) else (None, "")
        if not sid.isdigit():
            return None
        sid = int(sid)
        if kind == "c":
            c = self.b["creatures"].get(sid)
            at, name = self.places.npc(sid), c and c["name"]
        elif kind == "o":
            at, name = self.places.obj(self.q["object_spawns"].get(sid)), self.q["objects"].get(sid)
        else:
            return None
        if not at or not name:
            return None
        mid, x, y = at
        return {"name": name, "map": mid, "x": x, "y": y, "zone": self._zone_name(mid)}

    def _area(self, by_map, near, near_map):
        """The spawn points nearest `near` (a world point; else the giver's map): map, points
        nearest first, all points on that map."""
        best = None
        for mid, pts in by_map.items():
            if not pts:
                continue
            if near is not None and self.travel:
                w0 = self._world(mid, *pts[0])
                if w0 is None:
                    continue
                d = 1e7 - len(pts) if w0["cont"] != near["cont"] else min(self._dist_on(mid, p, near) for p in pts)
            else:
                d = (0 if mid == near_map else 1e7) - len(pts)
            if best is None or d < best[0]:
                best = (d, mid, pts)
        if not best:
            return None
        _d, mid, pts = best
        anchor = min(pts, key=lambda p: self._dist_on(mid, p, near) if near else 0)
        ordered = sorted(pts, key=lambda p: (p[0] - anchor[0]) ** 2 + (p[1] - anchor[1]) ** 2)
        return mid, ordered

    def _dist_on(self, mid, p, near):
        w = self._world(mid, *p)
        if not w or w["cont"] != near["cont"]:
            return 1e9
        return math.hypot(w["x"] - near["x"], w["y"] - near["y"])

    # ---- how long ------------------------------------------------------------------
    def _repeat(self, per, n, spawns, respawn):
        """n kills (or pick-ups) of something with this many spawn points: the ones up now first
        (others are on it too), then waiting for respawns."""
        avail = max(1.0, spawns * (1 - self.competition))
        if n <= avail:
            return n * per
        return avail * per + (n - avail) * max(per, respawn / avail)

    def _lv(self, c):
        return max(1, min(c["max"] or c["min"] or self.level, 83))

    def kill_seconds(self, c, n, mid, count, pts):
        """Seconds for n kills of creature c (its spawn points pts on map mid; count: those and
        others' that drop the same), or None for a group fight (elite, dungeon). A kill takes what
        it takes on Farming and Enemies: the walk between its own spawns (bestiary.walk_seconds)."""
        if c["rank"] in bestiary.ELITE or c.get("dungeon"):
            return None
        lv = self._lv(c)
        fight = farming.fight_seconds(lv, self.level, self.ratio)
        walk = bestiary.walk_seconds(self.zones.get(mid), mid, pts)
        # the same kill time as Farming and Enemies: measured, it keeps this creature's own walk
        per = farming.kill_seconds(fight, farming.LOOT_SECONDS, walk, self.measured)
        return self._repeat(per, n, count, c["respawn"] or farming.RESPAWN_SECONDS)

    def use_seconds(self, mid, n, count, pts):
        walk = bestiary.walk_seconds(self.zones.get(mid), mid, pts)
        return self._repeat(OBJECT_SECONDS + walk, n, count, farming.RESPAWN_SECONDS)

    def _creature(self, cid, n, near, near_map, more=0):
        c = self.b["creatures"].get(cid)
        by_map = self.b["spawns"].get(cid) or {}
        area = self._area(by_map, near, near_map) if c else None
        if not area:
            return None
        mid, pts = area
        s = self.kill_seconds(c, n, mid, len(pts) + more, pts)
        return None if s is None else (s, mid, pts, c["name"], self._fights(c, n))

    def _fights(self, c, n):
        """The fights alone (no walking, looting or waiting) for n kills of c, and the kills as
        [level, rank, kills] (their XP counts toward the quest's XP an hour)."""
        lv = self._lv(c)
        return n * farming.fight_seconds(lv, self.level, self.ratio), [lv, c["rank"] or 0, n]

    def _object(self, oid, n, near, near_map):
        area = self._area(self.q["object_spawns"].get(oid) or {}, near, near_map)
        name = self.q["objects"].get(oid)
        if not area or not name:
            return None
        mid, pts = area
        return self.use_seconds(mid, n, len(pts), pts), mid, pts, name, (0.0, None)

    def _spawn_count(self, kind, sid):
        by_map = (self.b["spawns"] if kind == "c" else self.q["object_spawns"]).get(sid) or {}
        return sum(len(p) for p in by_map.values())

    def _name(self, kind, oid):
        if kind == "c":
            return (self.b["creatures"].get(oid) or {}).get("name")
        return (self.q["objects"] if kind == "o" else self.q["items"]).get(oid)

    def objective(self, o, near, near_map, text=None):
        """One objective -> {do, what, n, s (seconds), fight (seconds of fighting alone), kills
        ([[level, rank, kills]]), map, pts, from, guess} or None (no way to tell). A count of 0 means
        forever-db doesn't know how many: the quest text's (text: "Gather 40 Stolen Ore"), else
        guessed from how many there are (see GUESS)."""
        kind, oid, n = o
        if not n:
            n = count_in_text(text, self._name(kind, oid))
        guess = not n
        if kind in ("c", "o"):
            if guess:
                n = _guess(kind, self._spawn_count(kind, oid))
            r = self._creature(oid, n, near, near_map) if kind == "c" else self._object(oid, n, near, near_map)
            return r and {"do": "kill" if kind == "c" else "use", "what": r[3], "n": n, "s": r[0], "map": r[1],
                          "pts": r[2], "guess": guess, "fight": r[4][0], "kills": [r[4][1]] if r[4][1] else []}
        sources = [(skind, sid, ch if ch and ch > 0 else UNKNOWN_CHANCE)
                   for skind, sid, ch in self.q["sources"].get(oid) or ()]
        sources = [s for s in sources if s[2] >= MIN_CHANCE]
        if guess:
            n = _guess("i", sum(self._spawn_count(k, sid) for k, sid, _ch in sources))
        best = None
        for skind, sid, ch in sources:
            r = self._creature(sid, n / ch, near, near_map) if skind == "c" else self._object(sid, n / ch, near, near_map)
            if not r:
                continue
            # the source nearest to hand wins a close race: add the way there
            cost = r[0] + (self._leg(near, self._world(r[1], *r[2][0])) or 0)
            if best is None or cost < best[0]:
                best = (cost, r, skind, sid, ch)
        if not best:
            return None
        _cost, r, skind, sid, ch = best
        if skind == "c":  # other creatures there that drop it as well: more to fight over
            more = sum(len((self.b["spawns"].get(s2) or {}).get(r[1]) or ()) for k2, s2, c2 in sources
                       if k2 == "c" and s2 != sid and c2 >= ch / 2)
            if more:
                r = self._creature(sid, n / ch, near, near_map, more) or r
        return {"do": "collect", "what": self.q["items"].get(oid) or "the item", "n": n, "s": r[0], "map": r[1],
                "pts": r[2], "from": r[3], "guess": guess, "fight": r[4][0], "kills": [r[4][1]] if r[4][1] else []}

    def _leg(self, a, b):
        """Seconds from a to b (world points): walking when it's short, else the fastest way."""
        if not a or not b or not self.travel:
            return None
        walk = self.travel.walk_seconds(a, b)
        if walk is not None and walk <= SHORT_WALK:
            return walk
        trip = self.travel.trip(a, b)
        return trip["s"] if trip else None

    def estimate(self, qid, giver=None, givers=()):
        """{minutes, travel_min, fight_min (the fights alone), kills ([[level, rank, kills]] the
        objectives need), stops: [{do, what, n, map, x, y, zone}], ender} or None. giver: {map, x, y}
        (world.quests' giver), else the first object or creature in givers. No estimate for an
        escort or an event (its text says escort or protect) or a quest given inside a dungeon."""
        info = self.q["info"].get(qid)
        if not info or ESCORT.search(info.get("text") or ""):
            return None
        for g in givers or ():
            c = self.b["creatures"].get(int(g[1:])) if isinstance(g, str) and g[:1] == "c" and g[1:].isdigit() else None
            if c and c.get("dungeon") and not self.b["spawns"].get(c["id"]):
                return None  # (only inside a dungeon: a group's quest)
        if not giver:
            giver = next((p for p in (self.place(g) for g in givers or ()) if p), None)
        if not giver:
            return None
        start = self._world(giver["map"], giver["x"], giver["y"])
        if start is None:
            return None
        ender = next((p for p in (self.place(e) for e in info["enders"]) if p), None)
        end = (self._world(ender["map"], ender["x"], ender["y"]) if ender else None) or start
        stops, work, fights, kills = [], 0.0, 0.0, []
        for o in info["objectives"]:
            r = self.objective(o, start, giver["map"], info.get("text"))
            if r is None:
                return None
            work += r["s"]
            fights += r["fight"]
            kills += r["kills"]
            stops.append(r)
        if not stops:  # find a place (exploration), or just take something to someone
            for mid, pts in (info["spots"] or {}).items():
                if str(mid).isdigit() and pts:
                    spot = {"do": "explore", "what": None, "n": 1, "s": 0, "map": int(mid),
                            "pts": [tuple(p) for p in pts]}
                    at = self._world(spot["map"], *spot["pts"][0])
                    # a spot next to the giver is an escort or an event, not a walk: no idea how long
                    if at and (at["cont"] != start["cont"]
                               or math.hypot(at["x"] - start["x"], at["y"] - start["y"]) > DELIVERY_YARDS):
                        stops.append(spot)
                    break
            far = (end["cont"] != start["cont"] or math.hypot(end["x"] - start["x"], end["y"] - start["y"]) > DELIVERY_YARDS)
            if not stops and not (ender and far):
                return None  # nothing to do here as far as the data knows: likely missing objectives
        ender = ender or giver
        # the trip: giver -> nearest objective area -> ... -> ender
        here, todo, trip = start, list(stops), 0.0
        order = []
        while todo:
            nxt = min(todo, key=lambda s: self._crow(here, s))
            todo.remove(nxt)
            at = self._world(nxt["map"], *nxt["pts"][0])
            leg = self._leg(here, at)
            if leg is None:
                return None
            trip += leg
            here = at or here
            order.append(nxt)
        leg = self._leg(here, end)
        if leg is None:
            return None
        trip += leg
        total = TALK_SECONDS + work + trip
        if total > MAX_MINUTES * 60:
            return None
        return {"minutes": round(total / 60, 1), "travel_min": round(trip / 60, 1), "fight_min": round(fights / 60, 1),
                "kills": [[lv, rank, round(k, 1)] for lv, rank, k in kills],
                "stops": [self._stop(s) for s in order],
                "ender": {k: ender[k] for k in ("name", "map", "x", "y", "zone")}}

    def _crow(self, here, stop):
        w = self._world(stop["map"], *stop["pts"][0])
        if not w or not here:
            return 1e12
        return math.hypot(w["x"] - here["x"], w["y"] - here["y"]) + (0 if w["cont"] == here["cont"] else 1e9)

    def _stop(self, s):
        pts = s["pts"][:PIN_SPOTS]
        cx = round(sum(p[0] for p in pts) / len(pts))
        cy = round(sum(p[1] for p in pts) / len(pts))
        out = {"do": s["do"], "what": s["what"], "n": round(s["n"]), "map": s["map"], "x": cx, "y": cy,
               "zone": self._zone_name(s["map"]), "min": round(s["s"] / 60, 1)}
        if s.get("from"):
            out["from"] = s["from"]
        if s.get("guess"):
            out["guess"] = True
        return out


def stop_text(s):
    """'Kill 10 Defias Thug' / 'Collect 5 Red Burlap Bandana (Defias Thug)' / 'Find the place'.
    Counts forever-db doesn't know read 'about 8'."""
    if s["do"] == "explore":
        return "Find the place"
    n = f"{'about ' if s.get('guess') else ''}{s['n']} " if s.get("n", 1) > 1 else ""
    text = f"{s['do'].capitalize()} {n}{s['what']}"
    return text + (f" ({s['from']})" if s.get("from") and s["from"] != s["what"] else "")


def kill_xp(kills, level, xp_ratio=1.0):
    """The XP of the kills a quest needs ([[level, rank, kills]]) at your level: each kill as the XP
    list counts it (bestiary.xp_per_kill). The addon's ns.QuestKillXP does the same sum."""
    return sum(bestiary.xp_per_kill(lv, level, rank, xp_ratio) * n for lv, rank, n in kills or ())


def add(rows, est, qs=()):
    """Fill world.quests rows: a measured time stays unless it's shorter than the quest's fights
    alone (then, like the quests no one timed, it gets an estimate: est True). Every row gets its
    objective areas and who takes it back, where known (map pins), and the kills it needs: their XP
    counts in its XP an hour (kill_xp: the quest's XP stays the row's number).
    qs: world.load_quests (for quests an object gives)."""
    givers = {q["id"]: q["givers"] for q in qs or ()}
    for r in rows:
        e = est.estimate(r["id"], r.get("giver"), givers.get(r["id"]) or ())
        r["est"] = False
        r["kills"], r["kill_xp"] = [], 0
        if e:
            r["stops"], r["travel_min"] = e["stops"], e["travel_min"]
            if not (r.get("ender") or {}).get("map"):  # keep the friendly hand-in world.quests found
                r["ender"] = e["ender"]
            r["est_minutes"] = e["minutes"]
            r["kills"] = e["kills"]
            r["kill_xp"] = int(kill_xp(e["kills"], est.level, est.xp_ratio)) if r["xp"] else 0
            if not r.get("minutes") or r["minutes"] < e["fight_min"]:
                r["minutes"], r["est"] = e["minutes"], True
                r["gold_h"] = None  # (an estimate's: none, as for every estimated quest)
        if r.get("minutes") and r["xp"]:
            r["xp_h"] = int((r["xp"] + r["kill_xp"]) * 60 / r["minutes"])
    return rows

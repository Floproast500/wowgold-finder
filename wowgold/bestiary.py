"""The encyclopedia of creatures: every creature with a spawn point in WoW: Forever (forever-db),
what it drops and how often, what a kill is worth to you, how long a kill takes at your level,
the XP it gives (rested or not) and where it lives. One creature's numbers are worked out here
once (entry) and every list shows them: Farming's Gold and XP lists, Enemies, the creature view,
the addon's tooltips and its farm quests.

Drop rates: verified, else an assumption. A creature with VERIFIED_KILLS (20) or more recorded
WoW: Forever kills (forever-db's, plus yours where they're pooled; forever-db's own threshold) is
verified: an item's rate is what those kills dropped, n of k kills, and an item they never dropped
isn't listed. Any other creature's rates are an assumption: the classic 1.12 loot tables (cMaNGOS
classic-db, shipped as classic_creatures.json.gz), scaled by how far each item's classic rate runs
from WoW: Forever's recordings on other creatures (classic overstates most items: by about 27%
overall, much more for elemental reagents), pulled toward the few kills recorded:
    rate = (BLEND_KILLS x calibration x classic + drops seen) / (BLEND_KILLS + kills recorded)
An item no classic table has: drops seen / (kills + PRIOR_KILLS). Every surface labels them the same
way (basis_text, basis_tip, drop_basis; the addon's ns.BasisText...): "Forever: N kills" or
"assumption", and wherever creatures are ranked by gold the verified come first (rank_key).
Money: what was recorded (or what you looted); none for a creature whose classic loot has no money
or that dropped none in 20+ recorded kills; else a guess for its level. It is verified when it rests
on 20+ recorded kills, else an assumption (money_basis, money_tip). Values use the auction
prices with demand caps at your kills an hour, merchants for greys, world drops at a discount; a
container at the better of selling and opening it, when your class can open it; skinning for a
skinner.

Where you fight it: its zone with the most spawns you can walk to, and a loop through their
densest clusters (the Farming tab's route). The walk between kills and the respawn cap come from
that loop. Kill time is a level-based model the addon replaces with your measured fights.

XP per kill is the Classic formula in the game's whole numbers (WoW: Forever uses it): (5 x your
level + 45) for a creature of your level, +5% per level above you (up to 4), less below you down to
zero at the "zero difference", nothing for grey creatures; elites give double. Rested XP doubles
kill XP until the rested pool runs out. The addon measures what your kills really give and scales
the formula.
"""
import math
from collections import defaultdict

from . import farming, gathering, learned, staticdata, terrain

RANKS = {0: "Normal", 1: "Elite", 2: "Rare elite", 3: "Boss", 4: "Rare"}
ELITE = {1, 2, 3}
ELITE_HP = 3.0                 # an elite takes about three times as long to kill
RESPAWN_SECONDS = farming.RESPAWN_SECONDS
RARE_RESPAWN_SECONDS = 3 * 3600  # rares (and rare elites) come back after hours, not minutes
RARE = {2, 4}
VERIFIED_KILLS = 20  # recorded WoW: Forever kills that verify a creature (forever-db's 'rec' threshold): its
                     # drop rates are then those kills' own, its money theirs, and it ranks above the
                     # assumptions. The one rule and number in the app and the addon (sent in Data.lua)
BLEND_KILLS = 50     # the classic estimate counts as this many kills against the recorded ones
CAL_START, CAL_WEIGHT = 0.6, 10  # an item's calibration starts at 0.6, weighed as 10 expected drops
CAL_MIN_KILLS = 5    # creatures with this many recorded kills tell how far an item's classic rate runs
FOREVER_HP = 1.3     # WoW: Forever's creatures have 1.3x the classic health (Bloodsail Raider, level 41:
                     # 2,473 in game, 1,902 in classic); what the addon reads in game replaces it
MIN_SPACING, MAX_SPACING = 15.0, 150.0  # yards between spawns you fight
MIN_LOOP_SPAWNS = 4  # fewer spawns you can walk to: not a farming or XP loop
SORTS = ("ease", "gold_h", "xp_h", "level", "name", "value_kill")
GOLD_SORTS = ("gold_h", "value_kill")  # orders by gold: the verified creatures first (rank_key)
XP_TOP = 160         # the XP list: the app's best this many creatures around your level (the addon gets their loops)
NORMAL_RANKS = farming.NORMAL_RANKS


def zero_difference(level):
    for top, zd in ((7, 5), (9, 6), (11, 7), (15, 8), (19, 9), (29, 11), (39, 12), (44, 13), (49, 14), (54, 15),
                    (59, 16)):
        if level <= top:
            return zd
    return 17


def grey_level(level):
    """Creatures at or below this level give no XP (Classic)."""
    if level <= 5:
        return 0
    if level <= 39:
        return level - level // 10 - 5
    if level <= 59:
        return level - level // 5 - 1
    return level - 9


def kill_xp(mob_level, level, rank=0):
    """XP for one kill at your level (Classic formula, in the server's whole numbers), before the
    rested bonus. The addon's ns.KillXP is the same."""
    if not mob_level or not level or mob_level <= grey_level(level):
        return 0
    base = level * 5 + 45
    if mob_level >= level:
        xp = (base * (20 + min(4, mob_level - level)) // 10 + 1) // 2
    else:
        zd = zero_difference(level)
        xp = max(0, base * (zd + mob_level - level) // zd)
    return xp * 2 if rank in ELITE else xp


def scaled_xp(xp, ratio):
    """XP a kill scaled by what your kills really give (the addon's measured ratio), rounded half
    up (the addon rounds the same way)."""
    return int(math.floor(xp * (ratio or 1.0) + 0.5))


def rested_rate(xp_h, rested):
    """(XP an hour while rested, minutes the rested pool lasts) at this XP an hour, or None. Rested
    XP doubles kill XP; each kill's bonus comes out of the pool."""
    if not rested or not xp_h:
        return None
    return 2 * xp_h, rested / xp_h * 60


def level_hours(to_level, rested, xp_h):
    """Hours to the next level at xp_h XP an hour with a rested pool: the pool doubles kill XP
    until it's spent (worth its size once), so it's (to level - pool) / XP an hour, or half the
    time when the pool covers half the way or more. The addon's ns.LevelTime is the same."""
    if not to_level or not xp_h:
        return None
    return max(to_level - (rested or 0), to_level / 2) / xp_h


def kills_to_level(to_level, rested, xp):
    """Kills to the next level at xp a kill with a rested pool (ns.KillsToLevel)."""
    if not to_level or not xp:
        return None
    return int(math.ceil(max(to_level - (rested or 0), to_level / 2) / xp - 1e-9))


def xp_per_kill(mob_level, level, rank=0, ratio=1.0):
    """XP a kill gives you: the formula times what your kills really give against it (ratio, from
    the addon), rounded half up. One rule for the XP list, Enemies and a quest's kills (Mobs.lua:
    ns.KillXPNow)."""
    return scaled_xp(kill_xp(mob_level, level, rank), ratio)


def ease(mob_level, level, rank, fight_s):
    """(score, label): lower is easier. Level gap and elite status matter most, then fight time."""
    gap = (mob_level or level) - level
    score = fight_s * (ELITE_HP if rank in ELITE else 1.0) * (1.25 ** max(0, gap))
    if rank in (3,):
        return score * 3, "Boss"
    if rank in ELITE or gap >= 4:
        return score, "Very hard"
    if gap >= 2:
        return score, "Hard"
    if gap >= -2:
        return score, "Fair"
    return score, "Easy"


def verified(kills):
    """Verified by WoW: Forever's recorded kills (VERIFIED_KILLS or more; the addon's ns.Verified).
    Anything less is an assumption."""
    return (kills or 0) >= VERIFIED_KILLS


def rank_key(r, key="gold_h"):
    """Creatures ranked by gold (key: gold an hour or a kill): the verified first, then the
    assumptions, each group most first (the addon's ns.GoldFirst; the server's orders by gold)."""
    return (not r["verified"], -(r[key] or 0))


def basis_text(kills):
    """A creature's tag, the same words in the app and the addon (ns.BasisText): "Forever: N kills"
    (verified) or "assumption"."""
    return f"Forever: {kills:,} kills" if verified(kills) else "assumption"


def _assumed(kills, yours=0):
    """Why a number is an assumption, the first words of its hover: no kills recorded, or too few."""
    if not kills:
        return "Assumption: no WoW: Forever data so far"
    return (f"Assumption: only {kills:,} WoW: Forever kills so far" + (f" ({yours:,} yours)" if yours else "")
            + ", not enough to verify")


def basis_tip(kills, yours=0):
    """A creature's drop rates in plain words, for a hover (ns.BasisTip)."""
    if verified(kills):
        return f"Drop rates: verified in {kills:,} WoW: Forever kills" + (f" ({yours:,} yours)" if yours else "") + "."
    if not kills:
        return _assumed(0) + ". Drop rates: the classic 1.12 loot tables, scaled to what players saw on other creatures."
    return _assumed(kills, yours) + ". Drop rates: the classic 1.12 loot tables, scaled, then corrected by those kills."


def classic_text(classic):
    """A rate (chance a kill x 10000) as a hover shows it: "84.8%", "0.75%" (ns.ClassicText)."""
    return f"{classic / 100:.1f}%" if classic >= 100 else f"{classic / 100:.2f}%"


def drop_basis(src, seen, of, yours=0, classic=None, chance=None):
    """Where one drop's chance comes from, for its hover (ns.DropBasis): "WoW: Forever: n of k kills"
    when its creature is verified, else an assumption and what it assumes: the classic tables' rate
    scaled to its chance (both x 10000), or the drops the few kills had."""
    if src == "rec" and verified(of):
        return f"WoW: Forever: {seen or 0:,} of {of:,} kills" + (f" ({yours:,} yours)" if yours else "")
    why = _assumed(0 if src == "est" else of, yours)
    if classic:
        return f"{why} (classic 1.12 rate {classic_text(classic)}, scaled to {classic_text(chance or 0)})"
    return f"{why} ({seen or 0:,} of them dropped it)"


MONEY_HOW = {"guess": "a guess for its level", "none": "none (its classic 1.12 loot has no coin)",
             "rec": "the average of those kills", "mine": "what you looted"}


def money_text(how, kills):
    """Money a kill's tag (ns.MoneyText): "" when recorded kills verify it, else "assumption" (a
    guess for its level always is). how, kills: Valuer.money_basis's."""
    return "" if how != "guess" and verified(kills) else "assumption"


def money_tip(how, kills):
    """Money a kill in plain words, for a hover (ns.MoneyTip)."""
    if not money_text(how, kills):
        if how == "none":
            return f"Money: none in {kills:,} WoW: Forever kills."
        return f"Money: verified in {kills:,} WoW: Forever kills" + (" (yours)" if how == "mine" else "") + "."
    return f"{_assumed(kills, kills if how == 'mine' else 0)}. Money: {MONEY_HOW[how]}."


def no_coin(c, nocoin=()):
    """A creature that drops no money: its classic loot has none, or 20+ recorded kills dropped none
    (unless WoW: Forever's kills recorded some)."""
    if c.get("gold") and (c.get("gold_n") or 0) >= 3:
        return False
    return c["id"] in nocoin or ((c.get("fdb_kills", c.get("kills")) or 0) >= VERIFIED_KILLS and not c.get("gold_n"))


# ---- loading: creatures, drop rates, spawns --------------------------------------------

def load(db):
    """Creatures, drops and spawns from the database: loaded once per forever-db download (and
    whenever your loot records change)."""
    creatures, no_rank = {}, set()
    for r in db.rows("SELECT id, name, sub, min_lv, max_lv, rank, fac, type, family, gold_avg, gold_min, gold_max, "
                     "gold_n, kills, respawn_s, dungeon, note FROM creatures"):
        creatures[r[0]] = {"id": r[0], "name": r[1], "sub": r[2], "min": r[3], "max": r[4], "rank": r[5] or 0,
                           "fac": r[6], "type": r[7], "family": r[8], "gold": r[9], "gold_min": r[10],
                           "gold_max": r[11], "gold_n": r[12], "kills": r[13] or 0, "fdb_kills": r[13] or 0,
                           "respawn": r[14], "dungeon": r[15], "note": r[16]}
        if r[5] is None:
            no_rank.add(r[0])
    # rank and levels the addon saw in game, for creatures forever-db has none for
    for nid, rank, lo, hi in db.rows("SELECT npc_id, rank, min_lv, max_lv FROM creature_facts"):
        c = creatures.get(nid)
        if c is None:
            continue
        if nid in no_rank:
            c["rank"] = rank
        if c["min"] is None and c["max"] is None:
            c["min"], c["max"] = lo, hi
    looted = set()
    quest_items = {r[0] for r in db.rows(farming.QUEST_ITEMS)}
    fdb_classic, recorded, own_filled = defaultdict(dict), defaultdict(dict), defaultdict(dict)
    for nid, iid, ch, src, n, k in db.rows("SELECT npc_id, item_id, chance, src, n, kills FROM creature_drops"):
        looted.add(nid)
        if iid in quest_items:  # quest items only drop while you're on the quest: not loot
            continue
        if src == "db":
            fdb_classic[nid][iid] = ch or 0
        elif src in ("rec", "few"):
            recorded[nid][iid] = (n or 0, k or 0)
        elif src == learned.OWN_SRC:  # a creature forever-db has no loot for, filled from loot recorded in game
            own_filled[nid][iid] = (n or 0, k or 0)
    classic = staticdata.classic_creatures()
    priors = {nid: classic["loot"].get(nid) or fdb_classic.get(nid) or {} for nid in creatures}
    cal = calibration(creatures, priors, recorded, quest_items)
    own = learned.own_loot(db)
    drops, ruled_out = defaultdict(list), {}
    for nid, c in creatures.items():
        prior = priors[nid]
        rec = dict(recorded.get(nid) or own_filled.get(nid) or {})
        kills = max([c["kills"]] + [k for _n, k in rec.values()])
        mine, yours = own.get(nid), 0
        money = learned.money_looted(mine) if mine else None
        if money:
            c["mine_money"] = money
        # your kills pooled with the recorded ones; not for a creature with no money: its kills that
        # drop nothing leave no loot window, so the addon only counts the ones that had something
        if mine and mine.get("kills") and nid not in own_filled and not no_coin(c, classic["nocoin"]):
            yours = mine["kills"]
            for iid in set(rec) | set(mine["items"]):
                n, k = rec.get(iid, (0, 0))
                rec[iid] = (n + mine["items"].get(iid, 0), (k or kills) + yours)
            kills += yours
        c["kills"], c["yours"] = kills, yours
        sure = verified(kills)
        for iid in sorted(set(prior) | set(rec)):
            if iid in quest_items:
                continue
            p0 = prior.get(iid) or 0.0
            n, k = rec.get(iid, (0, 0))
            k = k or kills
            if sure:  # verified: what its kills dropped, as it is; an item they never dropped isn't listed
                if not n:
                    if p0 > 0:
                        ruled_out[(nid, iid)] = (p0, k)  # (the classic rate the kills didn't bear out)
                    continue
                rate, src = n / k, "rec"
            elif p0 > 0:  # an assumption: the classic rate, scaled, pulled toward the few kills
                rate = (BLEND_KILLS * min(1.0, cal.get(iid, CAL_START) * p0) + n) / (BLEND_KILLS + k)
                src = "blend" if k else "est"
            elif n:
                rate, src = n / (k + farming.PRIOR_KILLS), "rec"
            else:
                continue
            drops[nid].append((iid, min(1.0, rate), src, n, k, yours, p0))
    spawns = defaultdict(lambda: defaultdict(list))
    for nid, mid, x, y in db.rows("SELECT npc_id, map_id, x, y FROM creature_spawns"):
        spawns[nid][mid].append((x, y))
    spells = defaultdict(list)
    for nid, spell, n in db.rows("SELECT npc_id, spell, n FROM mob_spells ORDER BY n DESC"):
        spells[nid].append((spell, n))
    dungeons, entrances = {}, {}
    for aid, name, mid, x, y in db.rows("SELECT area_id, name, map_id, x, y FROM dungeons"):
        dungeons[aid] = name
        if mid and x is not None and y is not None:
            entrances[aid] = (mid, x, y)
    zone_names = {r[0]: r[1] for r in db.rows("SELECT map_id, name FROM zones")}
    return {"creatures": creatures, "drops": drops, "looted": looted, "spawns": spawns, "spells": spells,
            "dungeons": dungeons, "entrances": entrances, "zone_names": zone_names, "ruled_out": ruled_out,
            "calibration": cal, "stats": load_stats(db, classic["stats"]), "nocoin": classic["nocoin"]}


def calibration(creatures, priors, recorded, quest_items=()):
    """{item: how far its classic rate runs from WoW: Forever's recordings}: drops seen over drops
    the classic rate expects, on every creature with CAL_MIN_KILLS+ recorded kills, starting from
    CAL_START with the weight of CAL_WEIGHT expected drops (an item seldom recorded stays near it)."""
    seen, expected = defaultdict(float), defaultdict(float)
    for nid, c in creatures.items():
        k = c.get("fdb_kills", c.get("kills")) or 0
        if k < CAL_MIN_KILLS:
            continue
        rec = recorded.get(nid) or {}
        for iid, p0 in (priors.get(nid) or {}).items():
            if iid in quest_items or not p0:
                continue
            expected[iid] += p0 * k
            seen[iid] += (rec.get(iid) or (0, 0))[0]
    return {iid: (seen[iid] + CAL_START * CAL_WEIGHT) / (e + CAL_WEIGHT) for iid, e in expected.items()}


def load_stats(db, classic_stats):
    """{creature: {"lo", "hi" (levels), "hp": (at lo, at hi), "mp": (at lo, at hi)}} from the
    classic tables, and {creature: {level: (health, mana)}} the addon read in game (creature_stats)."""
    seen = defaultdict(dict)
    for nid, lv, hp, mp in db.rows("SELECT npc_id, level, hp, mp FROM creature_stats"):
        seen[nid][lv] = (hp, mp or 0)
    return {"classic": classic_stats, "seen": dict(seen)}


def _classic_stats(cl, level):
    """(health, mana) of a classic creature at a level: they go up evenly between its lowest and
    highest level (MaNGOS); None without them."""
    if not cl or not cl[2]:
        return None
    lo, hi, hp0, hp1, mp0, mp1 = cl
    f = 0 if hi <= lo else min(1.0, max(0.0, (level - lo) / (hi - lo)))
    return hp0 + int(f * (hp1 - hp0)), mp0 + int(f * (mp1 - mp0))


def stats_at(data, nid, level):
    """(health, mana, estimated) of a creature at a level: what the addon read in game at that
    level, else the classic table's times WoW: Forever's factor (FOREVER_HP, or the factor a
    reading at another level shows); None when neither has it."""
    st = data.get("stats") or {}
    seen = (st.get("seen") or {}).get(nid) or {}
    if level in seen:
        hp, mp = seen[level]
        return hp, mp, False
    cl = (st.get("classic") or {}).get(nid)
    base = _classic_stats(cl, level)
    if not base:
        if not seen:
            return None
        lv0 = min(seen, key=lambda x: (abs(x - level), x))
        return seen[lv0][0], seen[lv0][1], True  # (its health at the nearest level it was read at)
    hp_k = mp_k = FOREVER_HP
    if seen:
        lv0 = min(seen, key=lambda x: (abs(x - level), x))
        b0 = _classic_stats(cl, lv0)
        if b0 and b0[0] and seen[lv0][0]:
            hp_k = seen[lv0][0] / b0[0]
        if b0 and b0[1] and seen[lv0][1]:
            mp_k = seen[lv0][1] / b0[1]
    return int(round(base[0] * hp_k)), int(round(base[1] * mp_k)), True


RECORDED = ("blend", "rec")  # drop rates with recorded kills in them


def has_loot(data, nid):
    """Anything at all drops from it (quest items too): people fight it."""
    return nid in data.get("looted", ()) or bool(data["drops"].get(nid))


def hostile(c, faction, has_drops=False):
    """Creatures you can fight. forever-db's faction mark is who a creature is friendly to: none
    = hostile to everyone; 'A' / 'H' = that faction's own (your own faction's are friends; the
    other faction's are fair game: Hillsbrad Farmers, Kul Tiras Sailors, guards); 'AH' = hostile
    to neither: neutral creatures you attack first (Mottled Boars, Snapjaws) but also town folk
    friendly to everyone, so those count only when people really fight them (recorded kills,
    money or loot). Vendors, trainers and other titled service NPCs are never prey."""
    fac = c.get("fac")
    if not fac:
        return True
    if fac == ("A" if faction == "alliance" else "H") or c.get("sub"):
        return False
    if fac == "AH":
        return bool(c.get("kills") or c.get("gold_n") or has_drops)
    return True


def reaction(c, faction):
    """How it meets you: 'hostile', 'neutral' (won't attack first) or the faction it fights for."""
    fac = c.get("fac")
    if not fac:
        return "hostile"
    if fac == "AH":
        return "neutral"
    return "Alliance" if fac == "A" else "Horde"


# ---- what a kill is worth -----------------------------------------------------------------

class Valuer:
    """What one kill is worth to you: its money, its loot at your kills an hour, skinning."""

    def __init__(self, m, items, cut, data_farm, opened=None, skins=None, skinning=0, nocoin=None):
        self.items = items
        self.prices = gathering.Prices(m, items, cut)
        self.opened = opened or {}  # {container: copper inside}, the ones your class can open
        self.money_lv = farming._money_by_level(data_farm["mobs"]) if data_farm else {}
        self.world_lv = farming._world_by_level(data_farm, self.prices, items, self.opened) if data_farm else {}
        self.world = (data_farm or {}).get("world") or {}
        self.skins = skins or {}      # {creature: [(item, chance)]} (forever-db's skinning table)
        self.skinning = skinning or 0  # your Skinning skill (0: you don't skin)
        self.nocoin = nocoin if nocoin is not None else staticdata.classic_creatures()["nocoin"]
        self._unit, self._skin = {}, {}

    def unit(self, iid):
        if iid not in self._unit:
            self._unit[iid] = farming._unit(self.prices, self.items, iid, self.world, self.opened)
        return self._unit[iid]

    def loot(self, drops, lv, kills_h=None):
        """(drops [{item_id, chance, unit (one's price), value (a kill, demand caps at kills_h kills an
        hour), ...}], items a kill, world drops a kill). Without kills_h: no demand caps."""
        out, total, world = [], 0.0, 0.0
        for d in drops:
            iid, ch, src, n, k = d[:5]
            unit, proven, kind = self.unit(iid)
            it = self.items.get(iid) or {}
            if kind == "world":  # a random world drop: one creature's rate for one piece says nothing
                continue
            each = unit
            opened = kind == "goods" and (self.opened.get(iid) or 0) >= unit > 0  # you'd open it, not sell it
            if kills_h and kind != "grey" and not opened and unit > 0:
                each = self.prices.capped(iid, ch * kills_h, unit)[0]
            v = ch * each
            total += v
            out.append({"item_id": iid, "name": it.get("name") or f"Item #{iid}", "quality": it.get("quality"),
                        "chance": round(ch, 4), "unit": round(unit), "value": round(v, 1), "proven": proven,
                        "grey": kind == "grey", "src": src, "seen": n, "of": k})
            if each != unit:
                out[-1]["each"] = round(each, 1)  # (sold beyond what the market takes: less each)
            if len(d) > 5 and d[5]:
                out[-1]["yours"] = d[5]  # of the kills, yours
            if src in ("est", "blend") and len(d) > 6 and d[6]:
                out[-1]["classic"] = int(round(d[6] * 10000))  # the classic tables' rate (x 10000)
            out[-1]["basis"] = drop_basis(src, n, k, out[-1].get("yours"), out[-1].get("classic"),
                                          int(round(out[-1]["chance"] * 10000)))
        w = self.world_lv.get(lv)
        if w:
            world = w[0]
            total += world
        out.sort(key=lambda x: -x["value"])
        return out, total, world

    def money(self, c, lv):
        """(copper a kill, estimated): what you looted, else what was recorded; none when its
        classic loot has no money or 20+ recorded kills dropped none; else a guess for its level."""
        mine = c.get("mine_money")
        if mine and mine[1] >= learned.MONEY_KILLS:
            return mine[0], False  # what you looted, over enough of your kills
        if c["gold"] and (c["gold_n"] or 0) >= 3:
            return c["gold"], False
        if no_coin(c, self.nocoin):
            return 0, False
        return self.money_lv.get(lv, 0), True

    def money_basis(self, c):
        """(how, kills): what money() rests on, for its label (money_text, money_tip): "mine" (what
        you looted, over that many of your kills), "rec" (the average of that many recorded kills),
        "none" (none in that many recorded kills, or none in its classic loot) or "guess" (a guess
        for its level; kills: the few recorded with coin)."""
        mine = c.get("mine_money")
        if mine and mine[1] >= learned.MONEY_KILLS:
            return "mine", mine[1]
        if c["gold"] and (c["gold_n"] or 0) >= 3:
            return "rec", c["gold_n"]
        if no_coin(c, self.nocoin):
            return "none", c.get("gold_n") or c.get("fdb_kills", c.get("kills")) or 0
        return "guess", c.get("gold_n") or 0

    def skin(self, nid, lv):
        """Copper a kill from skinning it, for a skinner with the skill (gathering.skin_value)."""
        if not self.skinning or nid not in self.skins:
            return 0.0
        need = gathering.skinning_required(lv)
        if need is None or need > self.skinning:
            return 0.0
        if nid not in self._skin:
            self._skin[nid] = gathering.skin_value(self.skins[nid], self.prices)
        return self._skin[nid]


# ---- where you fight it ---------------------------------------------------------------------

def loop_cells(pts, cell=farming.CELL_PERMILLE, max_cells=farming.MAX_STOPS):
    """The spawn clusters a farming loop goes through (gathering.plan_route's choice with every
    spawn worth the same): [[(x, y)...]] per cluster, the densest first."""
    cells = defaultdict(list)
    for x, y in sorted(pts):
        cells[(x // cell, y // cell)].append((x, y))
    if not cells:
        return []
    chosen = sorted(cells.values(), key=lambda v: -len(v))
    top = len(chosen[0])
    return [v for v in chosen[:max_cells] if len(v) >= top * 0.15]


def spacing(zone, pts):
    """Yards between neighbouring spawns on the loop through these spawn points: its spawns over
    the map squares its clusters cover, so a dense camp reads as dense."""
    if not zone or not pts:
        return 60.0
    cells = loop_cells(pts)
    on = sum(len(v) for v in cells)
    return min(MAX_SPACING, max(MIN_SPACING, farming._spacing(zone, len(cells), on)))


def reachable(mid, pts):
    """The spawn points you can walk to (terrain.reachable)."""
    return [(x, y) for x, y in pts if terrain.reachable(mid, x, y)]


def walk_seconds(zone, mid, pts):
    """Seconds walking to the next creature among these spawn points (the ones you can reach):
    the same for a farming loop, the encyclopedia and quest objectives."""
    return spacing(zone, reachable(mid, pts) if mid is not None else pts) / farming.RUN_YARDS_S


def loop(c, data, geo):
    """Where you fight a creature: {"map", "zone", "pts" (its spawns there you can walk to),
    "route" (the ones on the loop), "walk" (seconds to the next one)}. Its zone with the most
    spawns you can reach; with none, the map with the most spawns."""
    memo = data.setdefault("_loops", {})
    if c["id"] in memo:
        return memo[c["id"]]
    zones = geo.get("zones") or {}
    by_map = data["spawns"].get(c["id"]) or {}
    best, pts = None, []
    for mid in sorted(by_map):
        if mid not in zones:
            continue
        ok = reachable(mid, by_map[mid])
        if len(ok) > len(pts):
            best, pts = mid, ok
    if best is None:
        for mid in sorted(by_map):
            if len(by_map[mid]) > len(pts):
                best, pts = mid, list(by_map[mid])
    zone = zones.get(best) if best is not None else None
    cells = loop_cells(pts)
    out = {"map": best, "zone": zone, "pts": pts, "route": sum(len(v) for v in cells),
           "walk": spacing(zone, pts) / farming.RUN_YARDS_S}
    memo[c["id"]] = out
    return out


def entry(c, data, valuer, geo, p, level, combat=None, xp_ratio=1.0, rested=0, full=False):
    """One creature at your level: value per kill, kill time, gold and XP an hour, ease. Every
    list and view shows these numbers."""
    lv = max(1, min(c["max"] or c["min"] or 1, 83))
    lp = loop(c, data, geo)
    mid, pts, zone = lp["map"], lp["pts"], lp["zone"]
    measured = combat if combat and (combat.get("kills") or 0) >= farming.MEASURED_KILLS else None
    ratio = (measured or {}).get("ratio") or 1.0
    fight = farming.fight_seconds(lv, level, ratio) * (ELITE_HP if c["rank"] in ELITE else 1.0)
    skin = valuer.skin(c["id"], lv)
    handling = farming.LOOT_SECONDS + (farming.SKIN_SECONDS if skin else 0)
    walk = lp["walk"]
    per_kill = farming.kill_seconds(fight, handling, walk, measured)
    respawn = c["respawn"] or (RARE_RESPAWN_SECONDS if c["rank"] in RARE else RESPAWN_SECONDS)
    by_spawns = lp["route"] * 3600 / respawn * (1 - p.get("node_competition", 0.5)) if pts else None
    kills_h = min(3600 / per_kill, by_spawns) if pts else 3600 / per_kill
    shut_in = not data["spawns"].get(c["id"]) and bool(c["dungeon"])  # only inside a dungeon: not farmable
    if shut_in:
        kills_h = 0
    loot, item_value, world = valuer.loot(data["drops"].get(c["id"], ()), lv, kills_h)
    money, money_est = valuer.money(c, lv)
    how, money_kills = valuer.money_basis(c)
    value = money + item_value + skin
    proven = money + skin + world + sum(x["value"] for x in loot if x["proven"])
    xp = xp_per_kill(lv, level, c["rank"], xp_ratio)
    xp_h = xp * kills_h
    score, label = ease(lv, level, c["rank"], fight)
    row = {"npc_id": c["id"], "name": c["name"], "sub": c["sub"], "min_level": c["min"], "max_level": c["max"],
           "rank": c["rank"], "rank_name": RANKS.get(c["rank"], "Normal"), "type": c["type"], "family": c["family"],
           "map_id": mid, "zone": zone["name"] if zone else data.get("zone_names", {}).get(mid), "spawns": len(pts),
           "spawns_route": lp["route"],
           "dungeon": data["dungeons"].get(c["dungeon"]) if c["dungeon"] else None,
           "reaction": reaction(c, p["faction"]),
           "money": round(money), "money_estimated": money_est, "money_basis": money_text(how, money_kills),
           "money_tip": money_tip(how, money_kills), "money_how": how, "money_kills": money_kills,
           "item_value": round(item_value),
           "skin_value": round(skin), "value_kill": round(value), "proven_share": round(proven / value, 2) if value else 0,
           "fight_s": round(fight, 1), "walk_s": round(walk, 2), "handling_s": handling, "kill_s": round(per_kill, 1),
           "rest_share": 0 if measured else farming.REST_SHARE,
           "kills_h": round(kills_h, 1), "kills_h_spawns": round(by_spawns, 3) if by_spawns is not None else None,
           "limited_by": "inside a dungeon" if shut_in else "respawns" if pts and by_spawns < 3600 / per_kill else "kill speed",
           "gold_h": round(value * kills_h), "xp": xp, "xp_h": round(xp_h), "ease": round(score, 1), "ease_label": label,
           "kills_recorded": c["kills"], "kills_yours": c.get("yours") or 0, "verified": verified(c["kills"]),
           "basis": basis_text(c["kills"]),
           "basis_tip": basis_tip(c["kills"], c.get("yours") or 0),
           "measured": bool(measured),
           # (a list row previews its 4 best drops; the creature's page has them all)
           "drops": loot if full else loot[:4], "world_value": round(world, 1)}
    rr = rested_rate(round(xp_h), rested)
    if rr:
        row["rested_xp_h"], row["rested_min"] = round(rr[0]), round(rr[1])
    st = stats_at(data, c["id"], lv)
    if st:
        row["health"], row["mana"], row["stats_estimated"] = st
    if full:
        row.update({"money_range": [c["gold_min"], c["gold_max"]] if not money_est and c["gold_min"] is not None else None,
                    "respawn_s": c["respawn"], "note": c["note"], "fac": c["fac"],
                    "zones": sorted(([m, (geo.get("zones") or {}).get(m, {}).get("name")
                                      or data.get("zone_names", {}).get(m) or f"Map {m}", len(xy)]
                                     for m, xy in (data["spawns"].get(c["id"]) or {}).items()), key=lambda z: -z[2]),
                    "spots": {str(m): [[x, y] for x, y in xy] for m, xy in (data["spawns"].get(c["id"]) or {}).items()},
                    "spells": [[s, n] for s, n in data["spells"].get(c["id"], [])]})
        mine = c.get("mine_money")
        if mine:  # the money you looted, next to forever-db's coin range
            row["money_yours"] = [round(mine[0]), mine[1]]
            if c["gold_min"] is None:
                row["money_range"] = None
    return row


def browse(data, valuer, geo, p, level, q="", lo=None, hi=None, rank=None, zone=None, kind=None, sort="ease",
           then="gold_h", combat=None, xp_ratio=1.0, rested=0, limit=None, has_drops=False):
    """The encyclopedia list: hostile creatures matching the filters, sorted by ease (then gold or
    XP an hour), by gold an hour or a kill (the verified first: rank_key), by XP an hour, by level
    or by name."""
    q = (q or "").strip().lower()
    rows = []
    for c in data["creatures"].values():
        if not hostile(c, p["faction"], has_loot(data, c["id"])):
            continue
        lv = c["max"] or c["min"] or 0
        if lo is not None and lv < lo or hi is not None and (c["min"] or lv) > hi:
            continue
        if q and q not in c["name"].lower() and q not in (c["sub"] or "").lower():
            continue
        if rank is not None and c["rank"] != rank:
            continue
        if kind and (c["type"] or "").lower() != kind.lower():
            continue
        if zone and zone not in (data["spawns"].get(c["id"]) or {}):
            continue
        if has_drops and not data["drops"].get(c["id"]):
            continue
        rows.append(entry(c, data, valuer, geo, p, level, combat, xp_ratio, rested))
    total = len(rows)
    sort = sort if sort in SORTS else "ease"
    then = then if then in ("gold_h", "xp_h") else "gold_h"
    if sort == "ease":
        # easy first; among similar ease (same label), the best by gold or XP an hour
        order = {"Easy": 0, "Fair": 1, "Hard": 2, "Very hard": 3, "Boss": 4}
        rows.sort(key=lambda r: (order.get(r["ease_label"], 5), -(r[then] or 0)))
    elif sort == "name":
        rows.sort(key=lambda r: r["name"])
    elif sort == "level":
        rows.sort(key=lambda r: (r["max_level"] or 0, r["name"]))
    elif sort in GOLD_SORTS:
        rows.sort(key=lambda r: rank_key(r, sort))
    else:
        rows.sort(key=lambda r: -(r[sort] or 0))
    return {"rows": rows[:limit], "total": total, "level": level}


def _loopable(c, data, geo, p):
    """A normal creature outside dungeons with a loop of MIN_LOOP_SPAWNS+ spawns you can reach:
    one to farm for gold or XP."""
    if not hostile(c, p["faction"], has_loot(data, c["id"])) or c["rank"] not in NORMAL_RANKS or c["dungeon"]:
        return False
    lp = loop(c, data, geo)
    return lp["zone"] is not None and len(lp["pts"]) >= MIN_LOOP_SPAWNS


def _route(r, data, geo):
    """The loop to walk for a row (gathering.plan_route over its spawns you can reach)."""
    lp = loop(data["creatures"][r["npc_id"]], data, geo)
    route = gathering.plan_route(lp["zone"], [(r["npc_id"], x, y) for x, y in sorted(lp["pts"])], lambda _o: 1.0,
                                 cell=farming.CELL_PERMILLE, max_cells=farming.MAX_STOPS,
                                 name_of=lambda _o, n=r["name"]: n)
    if route:
        r["waypoints"], r["loop_yards"] = route["waypoints"], route["loop_yards"]
        r["spots"] = [[x, y] for x, y in lp["pts"]][::len(lp["pts"]) // gathering.MAX_ROUTE_SPOTS + 1]
    return route


def xp_farm(data, valuer, geo, p, level, combat=None, xp_ratio=1.0, rested=0, top=XP_TOP):
    """The XP view (like the Gathering tab): the best `top` normal creatures around your level by
    XP an hour, each with a loop through its densest spawns to follow."""
    rows = []
    for c in data["creatures"].values():
        lv = c["max"] or c["min"] or 0
        if not (level - farming.LEVEL_BELOW <= lv <= level + 3) or kill_xp(lv, level) <= 0:
            continue
        if not _loopable(c, data, geo, p):
            continue
        rows.append(entry(c, data, valuer, geo, p, level, combat, xp_ratio, rested))
    rows.sort(key=lambda r: -r["xp_h"])
    rows = rows[:top]
    for r in rows:
        _route(r, data, geo)
    return rows


def gold_farm(data, valuer, geo, p, level, combat=None, below=farming.LEVEL_BELOW, above=farming.LEVEL_ABOVE,
              top=40, xp_ratio=1.0, rested=0):
    """The Gold list: the best `top` normal creatures around your level by gold an hour, the
    verified first (rank_key), each with the loop through its densest spawns. Creatures nobody
    recorded are in it too, after them, at the assumption."""
    rows = []
    for c in data["creatures"].values():
        lv = c["max"] or c["min"]
        if not lv or not (level - below <= lv <= level + above) or not _loopable(c, data, geo, p):
            continue
        rows.append(entry(c, data, valuer, geo, p, level, combat, xp_ratio, rested))
    rows.sort(key=lambda r: rank_key(r) + (r["npc_id"],))
    rows = [r for r in rows if r["gold_h"] > 0][:top]
    for r in rows:
        _route(r, data, geo)
    return rows

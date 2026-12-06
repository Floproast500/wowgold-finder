"""The encyclopedia of creatures: every creature with a spawn point in WoW: Forever (forever-db),
what it drops and how often, what a kill is worth to you, how long a kill takes at your level,
the XP it gives (rested or not) and where it lives. One creature's numbers are worked out here
once (entry) and every list shows them: Farming's Gold and XP lists, Enemies, the creature view,
the addon's tooltips and its farm quests.

Drop rates: verified, else an assumption (the user's rule, 6 Dec: "if it is not a drop rate that is
correct and verified in wow forever, it needs to be labelled as an assumption and that data for it
doesnt exist yet"). An item's rate is verified when WoW: Forever players saw it drop VERIFIED_DROPS
(5) or more times on that creature (forever-db's recorded kills, plus yours where they're pooled):
it is then what those kills dropped, n of k kills, as it is. Every other rate is an assumption:
the estimate (estimate(): classic 1.12 lists scaled to what WoW: Forever players see, similar
WoW: Forever creatures, or Forever's level-wide items), pulled toward the kills there are:
    rate = (BLEND_KILLS x estimate + drops seen) / (BLEND_KILLS + kills recorded)
An item no estimate has, seen a few times: drops seen / (kills + PRIOR_KILLS). An item the estimate
has but RULE_OUT_KILLS+ kills never dropped stays an assumption at that (low) blend, unless the
estimate would have shown at least once with 99% odds: then it's left out. A creature is verified
when its verified rates and money make up VERIFIED_SHARE (80%) of its value a kill, else it is an
assumption; wherever creatures are ranked by gold the verified come first (rank_key). Every
surface says it in the same words (basis_text, basis_tip, drop_basis, money_text, money_tip; the
addon's ns.BasisText...): "verified" or "assumption", and how an assumption was made.
Money: what was recorded (or what you looted); none for a creature whose classic loot has no money
or that dropped none in NO_COIN_KILLS recorded kills; else what similar WoW: Forever creatures drop
(Forever's own creatures) or a guess for its level. It is verified when recorded coin from
MONEY_VERIFIED_KILLS kills backs it (or none in NO_COIN_KILLS), else an assumption. Values use the
auction prices with demand caps at your kills an hour, merchants for greys, world drops at a
discount; a container at the better of selling and opening it, when your class can open it;
skinning for a skinner.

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
import re
from collections import defaultdict

from . import farming, gathering, learned, staticdata, terrain

RANKS = {0: "Normal", 1: "Elite", 2: "Rare elite", 3: "Boss", 4: "Rare"}
ELITE = {1, 2, 3}
ELITE_HP = 3.0                 # an elite takes about three times as long to kill
RESPAWN_SECONDS = farming.RESPAWN_SECONDS
RARE_RESPAWN_SECONDS = 3 * 3600  # rares (and rare elites) come back after hours, not minutes
RARE = {2, 4}
# what WoW: Forever's data verifies (one constant a rule, sent to the addon in Data.lua and
# Bestiary.lua: its twins ns.DropVerified, ns.RowVerified, ns.MoneyVerified use these numbers)
VERIFIED_DROPS = 5   # an item seen this many times on a creature: its rate there is verified (n of k
                     # kills, as it is). 5 drops: the true rate is within 2x of n / k with 89% odds
VERIFIED_SHARE = 0.8  # a creature is verified when verified rates and money make up this share of its
                      # value a kill; it then ranks above the assumptions
MONEY_VERIFIED_KILLS = 10  # recorded coin from this many kills verifies money a kill (their average is
                           # within 25% of the creature's with 94% odds: coin varies about 50% a kill)
NO_COIN_KILLS = 20   # recorded kills with no coin at all: it drops none (verified by those kills)
RULE_OUT_KILLS = 50  # kills enough to leave out an item they never dropped...
RULE_OUT_ODDS = 0.01  # ...when its estimate would have shown at least once with 99% odds
BLEND_KILLS = 50     # the estimate counts as this many kills against the recorded ones
CAL_START, CAL_WEIGHT = 0.6, 10  # an item's calibration starts at 0.6, weighed as 10 expected drops
CAL_MIN_KILLS = 5    # creatures with this many recorded kills tell how far an item's classic rate runs
SIMILAR_POOL_KILLS = 5   # creatures with this many recorded kills can stand in for similar ones (and
                         # count towards Forever's level-wide items)
SIMILAR_MIN_KILLS = 50   # the similar creatures a tier finds need this many recorded kills between them
SIMILAR_SHRINK = 20      # their rate: pooled drops / (pooled kills + this)
SIMILAR_LEVELS = 5       # similar by name word or by zone and type: within this many levels
SIMILAR_NAMES = 3        # the similar creatures a hover names (the most recorded)
LEVEL_WIDE_ID = 200000   # Forever's own items (ids from here on) can be level-wide...
LEVEL_WIDE_CREATURES = 5  # ...when this many recorded creatures dropped one...
LEVEL_WIDE_TYPES = 2      # ...of this many creature types (not one race's own item), on no classic list
LEVEL_WIDE_LEVELS = 2     # their rate: pooled over recorded kills within this many levels...
LEVEL_WIDE_MIN_KILLS = 50  # ...of at least this many kills
TYPE_NAMES = {1: "Beast", 2: "Dragonkin", 3: "Demon", 4: "Elemental", 5: "Giant", 6: "Undead", 7: "Humanoid",
              8: "Critter", 9: "Mechanical", 10: "Not specified", 11: "Totem"}  # (cMaNGOS CreatureType)
# words in creature names that don't say what it is: adjectives, colours, places ("Rock Elemental"
# shares "elemental", not "rock")
NAME_STOP = {"young", "elder", "greater", "lesser", "large", "giant", "mature", "old", "diseased", "rabid", "mangy",
             "starving", "the", "of", "a", "an", "and", "dark", "black", "grey", "gray", "red", "green", "blue", "white",
             "great", "big", "small", "little", "elite", "enraged", "wild", "ancient", "frenzied", "corrupted",
             "venomous", "savage", "feral", "vicious", "deadly", "dire", "plains", "mountain", "forest", "jungle",
             "desert", "swamp", "cave", "dust", "rock", "stone", "fire", "water", "shadow", "scarlet"}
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


def drop_verified(seen):
    """An item's rate on a creature is verified: WoW: Forever players saw it drop there VERIFIED_DROPS
    or more times (the addon's ns.DropVerified). Any other rate is an assumption."""
    return (seen or 0) >= VERIFIED_DROPS


def row_verified(share):
    """A creature is verified: its verified rates and money make up VERIFIED_SHARE of its value a kill
    (share: entry's verified_share, 2 decimals, as the addon gets it; ns.RowVerified)."""
    return (share or 0) >= VERIFIED_SHARE


def money_verified(how, kills):
    """Money a kill is verified: recorded coin (or what you looted) from MONEY_VERIFIED_KILLS kills, or
    no coin at all in NO_COIN_KILLS (ns.MoneyVerified). A guess for its level, or what similar
    creatures drop, never is. how, kills: Valuer.money_basis's."""
    if how in ("rec", "mine"):
        return (kills or 0) >= MONEY_VERIFIED_KILLS
    return how == "none" and (kills or 0) >= NO_COIN_KILLS


def verified_share(money, money_ok, loot, value):
    """The share of a kill's value WoW: Forever's data verifies: its money when verified and its
    verified drops (Valuer.loot's, src "rec") over its whole value a kill, 2 decimals."""
    if not value or value <= 0:
        return 0.0
    sure = (money if money_ok else 0) + sum(x["value"] for x in loot if x["src"] == "rec")
    return round(min(1.0, max(0.0, sure / value)), 2)


def rank_key(r, key="gold_h"):
    """Creatures ranked by gold (key: gold an hour or a kill): the verified first, then the
    assumptions, each group most first (the addon's ns.GoldFirst; the server's orders by gold)."""
    return (not r["verified"], -(r[key] or 0))


# The words, the same in the app and the addon (Mobs.lua's twins: ns.BasisText, ns.BasisTip,
# ns.DropBasis, ns.MoneyText, ns.MoneyTip). An assumption says so in the user's own words, and how
# it was made.
NO_DATA = "no WoW: Forever data yet"           # (the plain-text lints allow these two phrases only)
TOO_LITTLE = "too little WoW: Forever data yet"


def _kills(kills, yours=0):
    """'27 kills', '27 kills, 5 yours'."""
    return f"{kills:,} kills" + (f", {yours:,} yours" if yours else "")


def basis_text(share):
    """A creature's tag (ns.BasisText): "verified" or "assumption"."""
    return "verified" if row_verified(share) else "assumption"


def _est_words(est, kills=0):
    """How a creature's drop rates were estimated, one sentence (est: estimate()'s basis; kills: its
    recorded ones, when it has no estimate: what they dropped)."""
    kind = (est or {}).get("kind")
    if kind == "classic":
        return "Drop rates: the classic 1.12 loot tables, scaled to what WoW: Forever players see."
    if kind == "similar":
        names = ", ".join(est.get("names") or ())
        return f"Taken from similar WoW: Forever creatures{': ' + names if names else ''} ({est.get('kills') or 0:,} kills)."
    if kills:
        return "Drop rates: what its kills dropped, plus what creatures of every kind drop around its level."
    return "Nothing is known of its own loot: only what creatures of every kind drop around its level."


def basis_tip(share, kills, yours=0, est=None):
    """A creature's basis in plain words, for a hover (ns.BasisTip): how much of its value a kill
    WoW: Forever's data verifies, else why it's an assumption and how its estimate was made."""
    pct = int((share or 0) * 100 + 0.5)
    if row_verified(share):
        return f"Verified: {pct}% of its value a kill rests on WoW: Forever data ({_kills(kills, yours)})."
    if not kills:
        return f"Assumption: {NO_DATA}. {_est_words(est)}"
    return f"Assumption: {TOO_LITTLE} ({_kills(kills, yours)} verify {pct}% of its value a kill). {_est_words(est, kills)}"


def classic_text(classic):
    """A rate (chance a kill x 10000) as a hover shows it: "84.8%", "0.75%" (ns.ClassicText)."""
    return f"{classic / 100:.1f}%" if classic >= 100 else f"{classic / 100:.2f}%"


def factor_text(factor):
    """An item's WoW: Forever factor (x 1000) as a hover shows it: "0.15", "0.042" (ns.FactorText)."""
    return f"{factor / 1000:.2f}" if factor >= 100 else f"{factor / 1000:.3f}"


def one_in(per10k):
    """A chance a kill (x 10000) as about 1 in how many kills, to 2 figures: "590" (ns.OneIn)."""
    if not per10k or per10k < 1:
        return "10,000+"
    n = int(10000 / per10k + 0.5)
    if n >= 100:
        step = 10 ** (len(str(n)) - 2)
        n = (n + step // 2) // step * step
    return f"{n:,}"


def drop_basis(src, seen, of, yours=0, how=None, classic=None, factor=None, name="", level=0, est=None, per10k=0):
    """Where one drop's chance comes from, for its hover (ns.DropBasis). src: "rec" (verified: seen
    VERIFIED_DROPS+ times), "est" (no kills recorded: the estimate), "blend" (a few kills pulling the
    estimate), "few" (no estimate: the few drops seen); how: the estimate's "classic" (scaled by the
    item's factor), "usual" (by the usual factor: nobody recorded it elsewhere), "similar" or "level"
    (Forever's level-wide items); classic: its classic rate x 10000, factor x 1000; name: the item's;
    level: the creature's; est: the creature's estimate (the similar creatures' names and kills);
    per10k: its chance x 10000."""
    if src == "rec":
        return (f"Verified: seen {seen or 0:,} times in {of or 0:,} WoW: Forever kills"
                + (f" ({yours:,} yours)" if yours else "") + ".")
    if src == "est":
        if how == "classic":
            return (f"Assumption: {NO_DATA}. Classic 1.12 rate {classic_text(classic or 0)}, scaled to what "
                    f"WoW: Forever players see of {name} elsewhere (×{factor_text(factor or 0)}).")
        if how == "usual":
            return (f"Assumption: {NO_DATA}. Classic 1.12 rate {classic_text(classic or 0)}, scaled by "
                    f"WoW: Forever's usual factor (×{factor_text(factor or 0)}).")
        if how == "similar":
            return f"Assumption: {NO_DATA}. {_est_words(dict(est or {}, kind='similar'))}"
        if how == "level":
            return (f"Assumption: {NO_DATA} for this creature. Dropped by creatures of every kind around level "
                    f"{level}: about 1 in {one_in(per10k)} kills.")
        return f"Assumption: {NO_DATA}."
    why = f"Assumption: {TOO_LITTLE} ({seen or 0:,} in {_kills(of or 0, yours)})."
    if how in ("classic", "usual"):
        return f"{why} Classic 1.12 rate {classic_text(classic or 0)}, scaled, corrected by these kills."
    if how == "similar":
        return f"{why} Taken from similar WoW: Forever creatures, corrected by these kills."
    if how == "level":
        return f"{why} Dropped by creatures of every kind around level {level}, corrected by these kills."
    return why


def rare_recipe_basis(per10k):
    """The hover of a rare recipe drop only forever-db's 1.12 tables list (recipe_sources: under its
    0.5% floor, so no creature's loot list has it): the item view's Drops in (ns.RareRecipeBasis)."""
    return f"Assumption: {NO_DATA}. Classic 1.12 rate {classic_text(per10k)} for this rare recipe."


def drop_parts(d):
    """(how, classic rate x 10000, factor x 1000) of one of load()'s drops: what an assumption's hover
    says it was made from (None for a verified rate, or one with no estimate)."""
    how = d[7] if len(d) > 7 and d[2] != "rec" else None
    if how in ("classic", "usual"):
        return how, int(round(d[6] * 10000)), int(round(d[8] * 1000))
    return how, None, None


MONEY_HOW = {"guess": "A guess for its level.", "none": "None: its classic 1.12 loot has no coin.",
             "rec": "The average of those kills.", "mine": "What you looted.",
             "similar": "What similar WoW: Forever creatures drop"}


def money_text(how, kills):
    """Money a kill's tag (ns.MoneyText): "" when verified (money_verified), else "assumption".
    how, kills: Valuer.money_basis's."""
    return "" if money_verified(how, kills) else "assumption"


def money_tip(how, kills, est=None):
    """Money a kill in plain words, for a hover (ns.MoneyTip). est: the creature's estimate (the
    similar creatures its money was taken from)."""
    if money_verified(how, kills):
        if how == "none":
            return f"Verified: no coin in {kills:,} WoW: Forever kills."
        if how == "mine":
            return f"Verified: what you looted in {kills:,} kills."
        return f"Verified: the average of {kills:,} WoW: Forever kills."
    why = f"Assumption: {NO_DATA}." if not kills else f"Assumption: {TOO_LITTLE} ({kills:,} kills)."
    if how == "similar":
        names = ", ".join((est or {}).get("names") or ())
        return f"{why} {MONEY_HOW['similar']}{': ' + names if names else ''} ({(est or {}).get('kills') or 0:,} kills)."
    return f"{why} {MONEY_HOW.get(how) or MONEY_HOW['guess']}"


def no_coin(c, nocoin=()):
    """A creature that drops no money: its classic loot has none, or NO_COIN_KILLS recorded kills
    dropped none (unless WoW: Forever's kills recorded some)."""
    if c.get("gold") and (c.get("gold_n") or 0) >= 3:
        return False
    return c["id"] in nocoin or ((c.get("fdb_kills", c.get("kills")) or 0) >= NO_COIN_KILLS and not c.get("gold_n"))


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
    spawns = defaultdict(lambda: defaultdict(list))
    for nid, mid, x, y in db.rows("SELECT npc_id, map_id, x, y FROM creature_spawns"):
        spawns[nid][mid].append((x, y))
    classic = staticdata.classic_creatures()
    # forever-db's world drops (random, level-based: not one creature's own), greys aside
    greys = {r[0] for r in db.rows("SELECT id FROM items WHERE quality='POOR' UNION SELECT id FROM fdb_items WHERE quality=0")}
    world = set(farming.load_world(db)) - greys
    est = estimate(creatures, classic, fdb_classic, recorded, spawns, world, quest_items)
    cal = est["calibration"]
    own = learned.own_loot(db)
    drops, ruled_out, same = defaultdict(list), {}, {}
    for nid, c in creatures.items():
        guess = est["rates"].get(nid) or {}
        c["est"] = est["basis"].get(nid)
        if nid in est["money"]:
            c["similar_money"] = est["money"][nid]  # (Forever's own creatures: their money, when nobody recorded it)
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
        # each item on its own: verified when seen VERIFIED_DROPS+ times here (what the kills dropped, as
        # it is), else an assumption: the estimate pulled toward the kills there are
        for iid in sorted(set(guess) | set(rec)):
            if iid in quest_items:
                continue
            rate0, how, p0, factor = guess.get(iid) or (0.0, None, 0.0, None)
            n, k = rec.get(iid, (0, 0))
            k = k or kills
            if drop_verified(n) and k:
                rate, src = n / k, "rec"
            elif rate0 > 0:
                if not n and k >= RULE_OUT_KILLS and (1 - min(1.0, rate0)) ** k < RULE_OUT_ODDS:
                    ruled_out[(nid, iid)] = (rate0, k)  # (it would have shown in these kills: it doesn't drop here)
                    continue
                rate = (BLEND_KILLS * rate0 + n) / (BLEND_KILLS + k)
                src = "blend" if k else "est"
            elif n:
                rate, src = n / (k + farming.PRIOR_KILLS), "few"
            else:
                continue
            d = (iid, min(1.0, rate), src, n, k, yours, p0, how, factor)
            drops[nid].append(same.setdefault(d, d))  # (many creatures share a drop: kept once)
    spells = defaultdict(list)
    for nid, spell, n in db.rows("SELECT npc_id, spell, n FROM mob_spells ORDER BY n DESC"):
        spells[nid].append((spell, n))
    dungeons, entrances = {}, {}
    for aid, name, mid, x, y in db.rows("SELECT area_id, name, map_id, x, y FROM dungeons"):
        dungeons[aid] = name
        if mid and x is not None and y is not None:
            entrances[aid] = (mid, x, y)
    zone_names = {r[0]: r[1] for r in db.rows("SELECT map_id, name FROM zones")}
    # (loot evidence: a loot list, or drops recorded; estimate()'s similar and level-wide items aren't)
    listed = {nid for nid, b in est["basis"].items() if b and b["kind"] == "classic"}
    return {"creatures": creatures, "drops": drops, "looted": looted, "spawns": spawns, "spells": spells,
            "dungeons": dungeons, "entrances": entrances, "zone_names": zone_names, "ruled_out": ruled_out,
            "calibration": cal, "stats": load_stats(db, classic["stats"]), "nocoin": classic["nocoin"],
            "listed": listed, "recorded": set(recorded) | set(own_filled), "level_wide": est["level_wide"]}


def level_of(c):
    """The level a creature's numbers are worked out at: its highest (1 to 83)."""
    return max(1, min(c.get("max") or c.get("min") or 1, 83))


def name_words(name):
    """A creature name's telling words, lower case, in order: the ones that say what it is, without
    adjectives, colours and places (NAME_STOP): "Young Forest Bear" -> ["bear"]."""
    return [w for w in re.findall(r"[a-z']+", (name or "").lower()) if w not in NAME_STOP and len(w) > 2]


def type_votes(named):
    """{word: {creature type: weight}} from (name, type) pairs (tools/build_classic_creatures.py ships
    cMaNGOS's): each telling word votes for its creature's type, the last word (the noun) twice."""
    votes = defaultdict(lambda: defaultdict(int))
    for name, t in named:
        words = name_words(name)
        for i, w in enumerate(words):
            votes[w][t] += 2 if i == len(words) - 1 else 1
    return {w: dict(v) for w, v in votes.items()}


def type_prior(votes):
    """{creature type: votes over every name word}: how common each type is, a tie's tiebreak."""
    prior = defaultdict(int)
    for cnt in votes.values():
        for t, v in cnt.items():
            prior[t] += v
    return prior


def infer_type(name, votes, prior=None):
    """The creature type its name words say (type_votes'), for creatures cMaNGOS doesn't type
    (Forever's own): each word's votes as shares, the last word's twice; a tie to the more common
    type (prior: type_prior's; "Tainted Shrubbery": Humanoid over Critter); None when no word knows."""
    words = name_words(name)
    tally = defaultdict(float)
    for i, w in enumerate(words):
        cnt = votes.get(w)
        tot = sum(v for v in (cnt or {}).values() if v > 0)
        if not tot:
            continue
        for t, v in cnt.items():
            if v > 0:
                tally[t] += (2 if i == len(words) - 1 else 1) * v / tot
    if not tally:
        return None
    prior = type_prior(votes) if prior is None else prior
    return max(sorted(tally), key=lambda t: (round(tally[t], 9), prior.get(t, 0)))


def estimate(creatures, classic, fdb_lists, recorded, spawns, world=(), quest_items=()):
    """What each creature drops before WoW: Forever's kills verify it (the research's "R+", 6 Dec): one
    estimate for every creature, which load() then pulls toward the kills recorded.
      classic   its classic 1.12 loot list (cMaNGOS: greys down to 0.05%, the rest 0.5%; forever-db's
                list where cMaNGOS has none) decides what can drop; each rate is the classic one times
                the item's WoW: Forever factor (calibration on these lists; "usual": CAL_START, for an
                item no recorded creature has on its list)
      similar   no classic list (Forever's own creatures): what similar recorded WoW: Forever creatures
                dropped, the first tier with SIMILAR_MIN_KILLS kills between them: the same name, the
                same first name word within SIMILAR_LEVELS levels, the same main zone and type within
                SIMILAR_LEVELS levels (the type from cMaNGOS, forever-db, else its name words); the
                rate: pooled drops / (pooled kills + SIMILAR_SHRINK). Their money's median stands in
                for a Forever creature's own (not in cMaNGOS) when nobody recorded it
      level     plus, for every creature, Forever's level-wide items (ids LEVEL_WIDE_ID+, recorded on
                LEVEL_WIDE_CREATURES+ creatures of LEVEL_WIDE_TYPES+ types, on no classic list) at the
                rate pooled over recorded kills within LEVEL_WIDE_LEVELS levels
    creatures: load()'s; classic: staticdata.classic_creatures(); fdb_lists: forever-db's classic
    rates {creature: {item: chance}}; recorded: forever-db's {creature: {item: (drops, kills)}};
    spawns: {creature: {map: [points]}}; world: forever-db's world drops (never one creature's).
    -> {"rates": {creature: {item: (rate, how, classic rate, factor)}}, "basis": {creature: {"kind":
    "classic"} or {"kind": "similar", "names", "kills", "tier"} or None}, "money": {creature: copper},
    "calibration": {item: factor}, "level_wide": {items}}"""
    loot, info = classic.get("loot") or {}, classic.get("info") or {}
    kills = {nid: c.get("fdb_kills", c.get("kills")) or 0 for nid, c in creatures.items()}
    lists = {}
    for nid in creatures:
        lst = loot.get(nid) or fdb_lists.get(nid) or {}
        lists[nid] = {i: p for i, p in lst.items() if p and i not in quest_items}
    cal = calibration(creatures, lists, recorded, quest_items)
    lv = {nid: level_of(c) for nid, c in creatures.items()}
    known = {}  # creature types: cMaNGOS's, else forever-db's
    for nid, c in creatures.items():
        t = TYPE_NAMES.get((info.get(nid) or (None,))[0]) or c.get("type")
        if t:
            known[nid] = t
    pool = [nid for nid in creatures if kills[nid] >= SIMILAR_POOL_KILLS]
    # Forever's level-wide items: on no classic list, dropped by creatures of many kinds
    on_list = set()
    for lst in lists.values():
        on_list.update(lst)
    droppers = defaultdict(set)
    for nid in pool:
        for iid, (n, _k) in (recorded.get(nid) or {}).items():
            if n:
                droppers[iid].add(nid)
    level_wide = {iid for iid, cs in droppers.items()
                  if iid >= LEVEL_WIDE_ID and len(cs) >= LEVEL_WIDE_CREATURES and iid not in on_list
                  and iid not in world and len({known[c] for c in cs if c in known}) >= LEVEL_WIDE_TYPES}
    by_lv_kills, by_lv_drops = defaultdict(float), defaultdict(lambda: defaultdict(float))
    for nid in pool:
        by_lv_kills[lv[nid]] += kills[nid]
        for iid, (n, _k) in (recorded.get(nid) or {}).items():
            if iid in level_wide and n:
                by_lv_drops[lv[nid]][iid] += n
    wide_at = {}

    def level_rates(level):
        if level not in wide_at:
            near = range(level - LEVEL_WIDE_LEVELS, level + LEVEL_WIDE_LEVELS + 1)
            kk = sum(by_lv_kills[x] for x in near)
            out = defaultdict(float)
            if kk >= LEVEL_WIDE_MIN_KILLS:
                for x in near:
                    for iid, n in by_lv_drops[x].items():
                        out[iid] += n
            wide_at[level] = {iid: n / kk for iid, n in out.items()}
        return wide_at[level]

    # similar creatures: the recorded ones by name, first name word and main zone
    votes = classic.get("words") or {}
    prior = type_prior(votes)
    kind = dict(known)
    for nid, c in creatures.items():
        if nid not in kind and lists[nid] == {}:
            t = infer_type(c.get("name"), votes, prior)
            if t:
                kind[nid] = t
    first, zone = {}, {}
    for nid, c in creatures.items():
        words = name_words(c.get("name"))
        first[nid] = words[0] if words else None
        sp = spawns.get(nid) or {}
        zone[nid] = max(sorted(sp), key=lambda m: len(sp[m])) if sp else None
    by_name, by_first, by_zone = defaultdict(list), defaultdict(list), defaultdict(list)
    for j in pool:
        kind.setdefault(j, infer_type(creatures[j].get("name"), votes, prior))
        by_name[creatures[j].get("name")].append(j)
        if first[j]:
            by_first[first[j]].append(j)
        if zone[j] is not None:
            by_zone[zone[j]].append(j)

    def similar(nid):
        c, l0 = creatures[nid], lv[nid]
        tiers = (("same name", by_name.get(c.get("name"), ())),
                 ("name word", [j for j in by_first.get(first[nid], ()) if abs(lv[j] - l0) <= SIMILAR_LEVELS]),
                 ("zone and type", [j for j in by_zone.get(zone[nid], ()) if abs(lv[j] - l0) <= SIMILAR_LEVELS
                                    and (not kind.get(nid) or kind.get(j) == kind[nid])]))
        for tier, nbs in tiers:
            nbs = [j for j in nbs if j != nid]
            if sum(kills[j] for j in nbs) >= SIMILAR_MIN_KILLS:
                return tier, nbs
        return None, []

    def recorded_money(j):
        c = creatures[j]
        if c.get("gold") and (c.get("gold_n") or 0) >= 3:
            return c["gold"]
        if kills[j] >= NO_COIN_KILLS and not c.get("gold_n"):
            return 0.0
        return None

    rates, basis, money = {}, {}, {}
    for nid, c in creatures.items():
        r = {}
        if lists[nid]:
            for iid, p in lists[nid].items():
                f = cal.get(iid)
                r[iid] = (min(1.0, (CAL_START if f is None else f) * p), "classic" if f is not None else "usual",
                          p, CAL_START if f is None else f)
            basis[nid] = {"kind": "classic"}
        else:
            tier, nbs = similar(nid)
            if nbs:
                sk = sum(kills[j] for j in nbs)
                pooled = defaultdict(float)
                for j in nbs:
                    for iid, (n, _k) in (recorded.get(j) or {}).items():
                        if n and iid not in level_wide and iid not in world and iid not in quest_items:
                            pooled[iid] += n
                for iid, n in pooled.items():
                    r[iid] = (n / (sk + SIMILAR_SHRINK), "similar", 0.0, None)
                top = sorted(nbs, key=lambda j: (-kills[j], j))
                names = []
                for j in top:
                    nm = creatures[j].get("name")
                    if nm and nm not in names:
                        names.append(nm)
                basis[nid] = {"kind": "similar", "names": names[:SIMILAR_NAMES], "kills": sk, "tier": tier}
                if nid not in info:  # (Forever's own creature: cMaNGOS knows nothing of its money)
                    xs = sorted(g for g in (recorded_money(j) for j in nbs) if g is not None)
                    if xs:
                        money[nid] = xs[len(xs) // 2]
            else:
                basis[nid] = None
        for iid, p in level_rates(lv[nid]).items():
            r.setdefault(iid, (p, "level", 0.0, None))
        if r:
            rates[nid] = r
    return {"rates": rates, "basis": basis, "money": money, "calibration": cal, "level_wide": level_wide}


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


def has_loot(data, nid):
    """Anything at all drops from it (quest items too) or a loot list says it does: people fight it.
    (What estimate() takes from similar creatures and level-wide items isn't evidence of that.)"""
    return nid in data.get("looted", ()) or nid in data.get("listed", ())


def loot_known(data, nid):
    """Its loot is known: a classic loot list, or drops players recorded (Enemies' "has drops"
    filter; the addon's ns.MobHasLoot)."""
    return nid in data.get("listed", ()) or any(d[3] for d in data["drops"].get(nid, ()))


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

    def loot(self, drops, lv, kills_h=None, est=None):
        """(drops [{item_id, chance, unit (one's price), value (a kill, demand caps at kills_h kills an
        hour), src, seen, of, how (the estimate's: classic, usual, similar, level), classic (its classic
        rate x 10000), factor (x 1000), basis (drop_basis's words), ...}], items a kill, world drops a
        kill). drops: load()'s, lv: the creature's level, est: its estimate (estimate()'s basis).
        Without kills_h: no demand caps."""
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
            x = out[-1]
            if len(d) > 5 and d[5]:
                x["yours"] = d[5]  # of the kills, yours
            how, classic, factor = drop_parts(d)
            if how:
                x["how"] = how
            if classic is not None:
                x["classic"], x["factor"] = classic, factor
            x["basis"] = drop_basis(src, n, k, x.get("yours"), how, classic, factor, x["name"], lv, est,
                                    int(round(x["chance"] * 10000)))
        w = self.world_lv.get(lv)
        if w:
            world = w[0]
            total += world
        out.sort(key=lambda x: -x["value"])
        return out, total, world

    def money(self, c, lv):
        """(copper a kill, estimated): what you looted, else what was recorded; none when its
        classic loot has no money or NO_COIN_KILLS recorded kills dropped none; else what similar
        WoW: Forever creatures drop (Forever's own creatures: estimate()), else a guess for its level."""
        mine = c.get("mine_money")
        if mine and mine[1] >= learned.MONEY_KILLS:
            return mine[0], False  # what you looted, over enough of your kills
        if c["gold"] and (c["gold_n"] or 0) >= 3:
            return c["gold"], False
        if no_coin(c, self.nocoin):
            return 0, False
        if c.get("similar_money") is not None:
            return c["similar_money"], True
        return self.money_lv.get(lv, 0), True

    def money_basis(self, c):
        """(how, kills): what money() rests on, for its label (money_text, money_tip): "mine" (what
        you looted, over that many of your kills), "rec" (the average of that many recorded kills),
        "none" (none in that many recorded kills, or none in its classic loot), "similar" (what
        similar creatures drop) or "guess" (a guess for its level); kills: the few recorded with coin
        for the last two."""
        mine = c.get("mine_money")
        if mine and mine[1] >= learned.MONEY_KILLS:
            return "mine", mine[1]
        if c["gold"] and (c["gold_n"] or 0) >= 3:
            return "rec", c["gold_n"]
        if no_coin(c, self.nocoin):
            return "none", c.get("gold_n") or c.get("fdb_kills", c.get("kills")) or 0
        if c.get("similar_money") is not None:
            return "similar", c.get("gold_n") or 0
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
    lv = level_of(c)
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
    est = c.get("est")
    loot, item_value, world = valuer.loot(data["drops"].get(c["id"], ()), lv, kills_h, est)
    money, money_est = valuer.money(c, lv)
    how, money_kills = valuer.money_basis(c)
    value = money + item_value + skin
    proven = money + skin + world + sum(x["value"] for x in loot if x["proven"])
    # how much of it WoW: Forever's data verifies: the creature's tag and its place on the Gold list
    share = verified_share(money, money_verified(how, money_kills), loot, value)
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
           "money_tip": money_tip(how, money_kills, est), "money_how": how, "money_kills": money_kills,
           "item_value": round(item_value),
           "skin_value": round(skin), "value_kill": round(value), "proven_share": round(proven / value, 2) if value else 0,
           "fight_s": round(fight, 1), "walk_s": round(walk, 2), "handling_s": handling, "kill_s": round(per_kill, 1),
           "rest_share": 0 if measured else farming.REST_SHARE,
           "kills_h": round(kills_h, 1), "kills_h_spawns": round(by_spawns, 3) if by_spawns is not None else None,
           "limited_by": "inside a dungeon" if shut_in else "respawns" if pts and by_spawns < 3600 / per_kill else "kill speed",
           "gold_h": round(value * kills_h), "xp": xp, "xp_h": round(xp_h), "ease": round(score, 1), "ease_label": label,
           "kills_recorded": c["kills"], "kills_yours": c.get("yours") or 0,
           "verified_share": share, "verified": row_verified(share), "est": est,
           "basis": basis_text(share),
           "basis_tip": basis_tip(share, c["kills"], c.get("yours") or 0, est),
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
        if has_drops and not loot_known(data, c["id"]):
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
    """The Gold list: the best `top` normal creatures around your level by gold an hour (top None:
    every one), the verified first (rank_key), each with the loop through its densest spawns. The
    assumptions are in it too, after them, never hidden."""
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

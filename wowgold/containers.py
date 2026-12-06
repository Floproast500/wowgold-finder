"""Clams, trunks and lockboxes: open them or sell them?

What a container holds comes from forever-db (the 1.12 loot tables, or WoW: Forever recordings of
20+ openings; see foreverdb.container_loot). Each item is valued like the rest of the app: what
buyers pay on your auction house after the cut for things you can trade, never less than a vendor
pays; soulbound things at the vendor price. The container itself is worth what you could sell it
for. Stack sizes aren't in the data (one of each is counted) and some items have no known odds, so
"inside" is an estimate.

Farming and the encyclopedia value a dropped container at the better of selling and opening it.
"""
from collections import defaultdict

from . import world

LOCK_WORDS = ("Lockbox", "Locked", "Junkbox")  # when the client's lock flag isn't known
MAX_CONTENTS = 6


def load(db):
    """{container: [(item, chance, src, n, opens)]}."""
    out = defaultdict(list)
    for row in db.rows("SELECT container_id, item_id, chance, src, n, opens FROM container_loot"):
        out[row[0]].append(row[1:])
    return dict(out)


def verdicts(prices, facts, loot, names=None):
    """{container: {item_id, name, quality, inside, sell, sell_proven, verdict ('open' / 'sell'),
    locked, unknown (items with no known odds), src ('db' / 'rec'), opens, contents [...]}} for
    every container with at least one item of known odds."""
    names = names or {}
    out = {}
    for cid, rows in loot.items():
        known = [r for r in rows if r[1] and r[1] > 0]
        if not known:
            continue
        contents, inside = [], 0.0
        for iid, ch, _src, _n, _opens in known:
            unit, proven = world.item_value(prices, facts, iid)
            inside += ch * unit
            contents.append({"item_id": iid, "name": names.get(iid) or (facts.get(iid) or {}).get("name") or f"Item #{iid}",
                             "chance": round(ch, 4), "unit": round(unit), "value": round(ch * unit, 1),
                             "proven": proven})
        contents.sort(key=lambda x: -x["value"])
        f = facts.get(cid) or {}
        sell, sell_proven = world.item_value(prices, facts, cid)
        name = names.get(cid) or f.get("name") or f"Item #{cid}"
        out[cid] = {"item_id": cid, "name": name, "quality": f.get("quality") or "COMMON",
                    "inside": round(inside), "sell": round(sell), "sell_proven": sell_proven,
                    "verdict": "open" if inside > sell else "sell",
                    "locked": bool(f.get("locked")) or any(w in name for w in LOCK_WORDS),
                    "unknown": len(rows) - len(known), "src": known[0][2], "opens": known[0][4],
                    "contents": contents[:MAX_CONTENTS]}
    return out


ROGUE = 4  # class id: only Rogues pick locks


def opened_values(v, class_id=None):
    """{container: copper inside} for valuing a dropped container (farming, the encyclopedia): the
    ones your class can open (a locked box only for a Rogue; unknown class: not the locked ones)."""
    return {cid: x["inside"] for cid, x in (v or {}).items() if not x.get("locked") or class_id == ROGUE}

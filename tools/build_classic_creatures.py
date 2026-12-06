"""Build wowgold/classic_creatures.json.gz once, to ship with the app: the classic 1.12 numbers the
app starts every creature from before WoW: Forever's recorded kills correct them.

    python3 tools/build_classic_creatures.py [--dump ClassicDB_1_12_1_zNNNN.sql.gz] [--out PATH]

--dump  the cMaNGOS classic-db world dump (.sql or .sql.gz); downloaded from github.com/cmangos/classic-db
        if not given (GPL-3.0, one of forever-db's own sources)

What it keeps (forever-db has none of it for creatures players recorded, and no health at all):
  loot    {creature: {item: chance a kill, per 10000}}: the chance of at least one, worked out with
          MaNGOS's rules (an ungrouped entry rolls alone; a group drops at most one of its items:
          the ones with a chance first, else one of its equal-chanced ones; a reference rolls its
          whole table `maxcount` times at the entry's chance). Quest-only entries (negative chance)
          and chances under 0.5% (random world drops) are left out, like forever-db's own table.
  nocoin  creatures whose loot never has money (MaxLootGold 0)
  stats   {creature: [lowest level, highest, health at the lowest, at the highest, mana at the lowest,
          at the highest]}: in between, health and mana go up evenly with the level (MaNGOS)
"""
import argparse
import gzip
import io
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from build_vendor_stock import download, read_tables  # noqa: E402  (the same dump and parser)

OUT = ROOT / "wowgold" / "classic_creatures.json.gz"
TABLES = ("creature_template", "creature_loot_template", "reference_loot_template")
MIN_CHANCE = 50     # per 10000: 0.5% (foreverdb.MIN_DB_CHANCE)
MAX_DEPTH = 5       # references inside references


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def loot_rows(tables, name):
    """{loot id: [(item, chance %, group, mincountOrRef, maxcount)]}."""
    cols, rows = tables[name]
    ix = {c: i for i, c in enumerate(cols)}
    out = defaultdict(list)
    for r in rows:
        out[_int(r[ix["entry"]])].append((_int(r[ix["item"]]), float(r[ix["ChanceOrQuestChance"]] or 0),
                                          _int(r[ix["groupid"]]), _int(r[ix["mincountOrRef"]]), _int(r[ix["maxcount"]])))
    return out


class Rates:
    """The chance of at least one of each item in one roll of a loot table (MaNGOS rules)."""

    def __init__(self, refs):
        self.refs, self.memo = refs, {}

    def table(self, entries, depth=0):
        miss = defaultdict(lambda: 1.0)  # chance of none of the item, the rolls taken as independent
        groups = defaultdict(list)
        for item, ch, grp, mc, mx in entries:
            if mc < 0:  # a reference: its whole table, maxcount times, at this entry's chance
                if depth >= MAX_DEPTH:
                    continue
                sub = self.ref(-mc, depth + 1)
                p_ref = min(100.0, abs(ch)) / 100 if ch else 1.0
                for it, p in sub.items():
                    miss[it] *= (1 - p_ref * p) ** max(1, mx)
                continue
            if ch < 0:  # a quest item: only while you're on the quest
                continue
            if grp == 0:
                miss[item] *= 1 - min(100.0, ch) / 100
            else:
                groups[grp].append((item, ch))
        for es in groups.values():
            explicit = [(i, c) for i, c in es if c > 0]
            equal = [i for i, c in es if c == 0]
            for i, c in explicit:
                miss[i] *= 1 - min(100.0, c) / 100
            if equal:
                rest = max(0.0, 1 - sum(c for _i, c in explicit) / 100) / len(equal)
                for i in equal:
                    miss[i] *= 1 - rest
        return {i: 1 - m for i, m in miss.items() if 1 - m > 0}

    def ref(self, e, depth):
        if e not in self.memo:
            self.memo[e] = self.table(self.refs.get(e, []), depth)
        return self.memo[e]


def build(tables):
    cols, rows = tables["creature_template"]
    ix = {c: i for i, c in enumerate(cols)}
    clt = loot_rows(tables, "creature_loot_template")
    rates = Rates(loot_rows(tables, "reference_loot_template"))
    loot, nocoin, stats = {}, [], {}
    for r in rows:
        nid = _int(r[ix["Entry"]])
        if not nid:
            continue
        g = lambda c: _int(r[ix[c]])  # noqa: E731
        stats[nid] = [g("MinLevel"), g("MaxLevel"), g("MinLevelHealth"), g("MaxLevelHealth"), g("MinLevelMana"),
                      g("MaxLevelMana")]
        if g("MaxLootGold") <= 0:
            nocoin.append(nid)
        lid = g("LootId")
        if lid:
            got = {i: round(p * 10000) for i, p in rates.table(clt.get(lid, [])).items() if round(p * 10000) >= MIN_CHANCE}
            if got:
                loot[nid] = got
    return {"loot": {str(k): {str(i): p for i, p in sorted(v.items())} for k, v in sorted(loot.items())},
            "nocoin": sorted(nocoin), "stats": {str(k): v for k, v in sorted(stats.items())}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dump", help="cMaNGOS classic-db dump (.sql or .sql.gz)")
    ap.add_argument("--out", default=str(OUT), help="where to write")
    a = ap.parse_args(argv)
    if a.dump:
        name, raw = Path(a.dump).name, Path(a.dump).read_bytes()
    else:
        name, raw = download()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    tables = read_tables(io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace"), TABLES)
    out = build(tables)
    out = {"source": f"cMaNGOS classic-db {name} (GPL-3.0)", **out}
    data = gzip.compress(json.dumps(out, separators=(",", ":")).encode(), 9, mtime=0)
    Path(a.out).write_bytes(data)
    print(f"{a.out}: {len(out['loot'])} creatures with loot ({sum(len(v) for v in out['loot'].values())} rows), "
          f"{len(out['nocoin'])} with no money, {len(out['stats'])} with stats; {len(data) // 1024} KB")


if __name__ == "__main__":
    main()

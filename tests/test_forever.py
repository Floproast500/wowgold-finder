"""WoW: Forever markets: Waylaid Crates -> Merchant's Favor, disenchanting, writs."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wowgold import analysis, auctions, config  # noqa: E402


class Mkt:
    def __init__(self, ladders, feeds=None, sold=None):
        self.ladders = ladders
        self.item_of = {k: int(k.split(":")[0]) for k in ladders}
        self.feed_of = {k: (feeds or {}).get(k, "commodities") for k in ladders}
        self.mv = {k: auctions.market_value(v) for k, v in ladders.items()}
        self.sold_price = sold or {}

    def buy_price(self, key):
        return self.mv.get(key)

    def min_price(self, key):
        lad = self.ladders.get(key)
        return lad[0][0] if lad else None

    def quantity(self, key):
        return sum(q for _, q in self.ladders.get(key, ()))


def profile(**kw):
    return config.validate_profile({"gold": 1000, "min_profit_gold": 0.001, "min_roi": 0.05, **kw})


class Crates(unittest.TestCase):
    def test_cheapest_bundle_and_cost_per_favor(self):
        # Apprentice Ore crate (248683) at 50c; Copper Ore 10c, Tin Ore 30c each
        m = Mkt({"248683": [(50, 10)], "2770": [(10, 500)], "2771": [(30, 500)]})
        model = analysis.CostModel(m, {}, [], "horde")
        row = [r for r in analysis.crates(m, {}, profile(), model) if r["item_id"] == 248683][0]
        self.assertEqual(row["best"]["item_id"], 2770)          # 20 Copper Ore = 200c beats Tin
        self.assertEqual(row["favor"], 5)                      # gathered Apprentice crate
        self.assertEqual(row["cost_own_crate"], 200 - 250)     # silver payback exceeds the ore
        self.assertEqual(row["per_favor"], (200 - 250 + 50) / 5)


class Disenchant(unittest.TestCase):
    def test_table_lookup(self):
        out = analysis._de_outcomes("UNCOMMON", False, 20)      # armor, item level 16-20
        self.assertEqual(out, [(10940, 0.75, 2.5), (10939, 0.20, 1.5), (10978, 0.05, 1)])
        weapon = analysis._de_outcomes("UNCOMMON", True, 20)
        self.assertEqual(weapon[0][1], 0.20)                   # weapons give mostly essence
        self.assertEqual(analysis._de_outcomes("RARE", False, 58)[1][0], 20725)  # Nexus chance

    def test_profitable_gear_and_excluded_items(self):
        items = {9001: {"name": "Green Belt", "quality": "UNCOMMON", "item_class": "Armor", "level": 20},
                 11288: {"name": "Greater Magic Wand", "quality": "UNCOMMON", "item_class": "Weapon", "level": 23}}
        m = Mkt({"9001": [(200, 1)], "11288": [(100, 1)], "10940": [(300, 100)], "10939": [(900, 50)],
                 "10978": [(1200, 20)]}, feeds={"9001": "items", "11288": "items"})
        rows = analysis.disenchant(m, items, profile(), 0.05, no_disenchant={11288})
        self.assertEqual([r["item_id"] for r in rows], [9001])
        ev = 0.75 * 2.5 * 300 + 0.2 * 1.5 * 900 + 0.05 * 1200
        self.assertEqual(rows[0]["de_value"], round(ev))
        self.assertAlmostEqual(rows[0]["profit"], round(ev * 0.95 - 200), delta=1)


if __name__ == "__main__":
    unittest.main()

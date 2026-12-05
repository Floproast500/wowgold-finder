"""Build wowgold/learned.json.gz: the facts the addon learned in game, shipped with the app.

    python3 tools/build_learned_pack.py --db /path/to/a/copy/of/wowgold.db [--out ...]

Reads a copy of a database, read-only (make one with sqlite3's .backup; never point this at a
running app's data/wowgold.db). Keeps game facts only (wowgold/learned.py make_pack): item facts from
GetItemInfo, creature levels and elite marks, enemy moves, loot counts per creature, trainer and
merchant lists. Nothing personal: no characters, bags, gold, places, times, settings or keys.
"""
import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wowgold import learned  # noqa: E402


def build(db_path, out):
    """-> (pack, bytes written)."""
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        pack = learned.make_pack(conn)
    finally:
        conn.close()
    return pack, learned.write_pack(pack, out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="a copy of a wowgold.db (opened read-only)")
    ap.add_argument("--out", default=str(learned.PACK_PATH))
    args = ap.parse_args()
    if Path(args.db).resolve() == (ROOT / "data" / "wowgold.db").resolve():
        sys.exit("Use a copy of the database (sqlite3 .backup), not the app's own file.")
    pack, size = build(args.db, args.out)
    counts = ", ".join(f"{len(pack[k])} {k}" for k in ("items", "creature_facts", "mob_spells", "loot", "trainers",
                                                         "vendors"))
    print(f"{args.out}: {size / 1024:.0f} KB ({counts})")


if __name__ == "__main__":
    main()

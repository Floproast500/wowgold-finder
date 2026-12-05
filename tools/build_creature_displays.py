"""Build wowgold/creature_displays.json.gz once, to ship with the app: the display ID of every
creature's 3D model, so the addon can draw any creature (SetDisplayInfo), not only the ones the game
has seen nearby (SetCreature).

forever-db has no display IDs. This reads them from the cMaNGOS classic-db world dump
(creature_template ModelId1-4, GPL-3.0, one of forever-db's own sources) and keeps only the IDs the
WoW: Forever client has (its CreatureDisplayInfo table, from wago.tools):

    python3 tools/build_creature_displays.py [--dump ClassicDB_1_12_1_zNNNN.sql.gz] [--displays CreatureDisplayInfo.csv]
                                             [--fdb forever.json.gz]

--dump      the dump (.sql or .sql.gz); downloaded from github.com/cmangos/classic-db if not given
--displays  the client's CreatureDisplayInfo table as CSV; downloaded from wago.tools if not given
--build     the client build the CSV is from (default: WoW: Forever's newest build on wago.tools)
--fdb       forever-db's forever.json.gz (its creature names); downloaded if not given
--out       where to write (default: wowgold/creature_displays.json.gz)

WoW: Forever's own creatures (ids from 200000) aren't in classic-db: the addon notes their display
IDs in game (Settings: Record creature models) and the app adds them. For the ones named like a
classic creature (every classic creature of that name with the same first model), that classic
model ships as a look-alike: the addon's last resort when the game draws nothing for them.
"""
import argparse
import csv
import gzip
import io
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from build_vendor_stock import _get, download, read_tables  # noqa: E402  (the same dump and parser)
from wowgold import config, foreverdb  # noqa: E402

OUT = ROOT / "wowgold" / "creature_displays.json.gz"
MODEL_COLUMNS = ("ModelId1", "ModelId2", "ModelId3", "ModelId4")


def client_build():
    """WoW: Forever's newest client build on wago.tools."""
    return json.loads(_get(f"{config.WAGO_BASE}/api/builds", 60))[config.WAGO_PRODUCT][0]["version"]


def valid_ids(csv_text):
    """The display IDs the client has (CreatureDisplayInfo's ID column)."""
    out = set()
    for r in csv.DictReader(io.StringIO(csv_text)):
        v = (r.get("ID") or "").strip()
        if v.isdigit():
            out.add(int(v))
    return out


def displays(tables, valid):
    """({creature: [display IDs, in classic-db's order]}, IDs the client lacks): only IDs the client
    has, each once; creatures with none are left out."""
    cols, rows = tables["creature_template"]
    entry = cols.index("Entry")
    models = [cols.index(c) for c in MODEL_COLUMNS]
    out, dropped = {}, set()
    for r in rows:
        if not r[entry].isdigit():
            continue
        ids = []
        for i in models:
            v = int(r[i]) if r[i].isdigit() else 0
            if not v or v in ids:
                continue
            if v in valid:
                ids.append(v)
            else:
                dropped.add(v)
        if ids:
            out[int(r[entry])] = ids
    return out, dropped


def _text(v):
    """A dump string as it reads: quotes off, escapes undone."""
    if len(v) >= 2 and v[0] == v[-1] == "'":
        v = v[1:-1]
    out, i = [], 0
    while i < len(v):
        if v[i] == "\\" and i + 1 < len(v):
            out.append({"n": "\n", "t": "\t", "0": ""}.get(v[i + 1], v[i + 1]))
            i += 2
            continue
        out.append(v[i])
        i += 1
    return "".join(out)


def lookalikes(tables, found, names):
    """{WoW: Forever creature: classic display ID} for its own creatures (names: {id: name}, from
    forever-db) named like classic creatures that all have the same first model."""
    cols, rows = tables["creature_template"]
    entry, name = cols.index("Entry"), cols.index("Name")
    first = defaultdict(set)
    for r in rows:
        if r[entry].isdigit() and int(r[entry]) in found:
            first[_text(r[name])].add(found[int(r[entry])][0])
    return {nid: next(iter(first[nm])) for nid, nm in sorted(names.items())
            if nid >= config.FOREVER_CREATURES and len(first.get(nm, ())) == 1}


def forever_names(raw):
    """{creature id: name} from forever-db's creature table."""
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    npc = foreverdb.tables(raw, names=("npc",), optional=())["npc"]
    return {int(k): v[0] for k, v in npc.items() if k.isdigit() and v and isinstance(v[0], str) and v[0]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dump", help="cMaNGOS classic-db dump (.sql or .sql.gz)")
    ap.add_argument("--displays", help="the client's CreatureDisplayInfo table (.csv)")
    ap.add_argument("--build", help="the client build (default: the newest WoW: Forever build on wago.tools)")
    ap.add_argument("--fdb", help="forever-db's forever.json.gz (default: downloaded)")
    ap.add_argument("--out", default=str(OUT), help="where to write")
    a = ap.parse_args(argv)
    if a.dump:
        name, raw = Path(a.dump).name, Path(a.dump).read_bytes()
    else:
        name, raw = download()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    build = a.build or client_build()
    if a.displays:
        cdi = Path(a.displays).read_bytes()
    else:
        cdi = _get(f"{config.WAGO_BASE}/db2/CreatureDisplayInfo/csv?build={build}")
    valid = valid_ids(cdi.decode("utf-8-sig"))
    if not valid:
        raise SystemExit("the CreatureDisplayInfo table has no rows (wrong build?)")
    tables = read_tables(io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace"), ("creature_template",))
    found, dropped = displays(tables, valid)
    alike = lookalikes(tables, found, forever_names(Path(a.fdb).read_bytes() if a.fdb else foreverdb.download()))
    out = {"_about": "Each creature's 3D model display IDs, for the addon's model box (SetDisplayInfo). From the "
                     "cMaNGOS classic-db world dump (creature_template ModelId1-4, GPL-3.0), checked against the "
                     "WoW: Forever client's CreatureDisplayInfo table (wago.tools). A number is one ID, a list "
                     "several (the game picks one per spawn). lookalikes: WoW: Forever's own creatures named like "
                     "classic ones that all share their first model: that model, the addon's last resort for them. "
                     "Built by tools/build_creature_displays.py.",
           "source": f"github.com/cmangos/classic-db Full_DB/{name}",
           "client": build,
           "displays": {str(k): (v[0] if len(v) == 1 else v) for k, v in sorted(found.items())},
           "lookalikes": {str(k): v for k, v in alike.items()}}
    text = json.dumps(out, separators=(",", ":")) + "\n"
    Path(a.out).write_bytes(gzip.compress(text.encode(), mtime=0))
    print(f"{a.out}: {len(found)} creatures, {sum(len(v) for v in found.values())} display IDs, "
          f"{len(dropped)} IDs not in client {build}, {len(alike)} look-alikes, {Path(a.out).stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())

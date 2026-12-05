"""Build wowgold/vendor_stock.json once, to ship with the app: which vendor goods come in limited
stock (a few at a time, restocked slowly) rather than as everyday, unlimited stock.

forever-db lists who sells what, but drops the stock limit its MaNGOS sources have. This reads
it from the cMaNGOS classic-db world dump (npc_vendor / npc_vendor_template `maxcount`, GPL-3.0,
one of forever-db's own sources):

    python3 tools/build_vendor_stock.py [--dump ClassicDB_1_12_1_zNNNN.sql.gz]

--dump   the dump (.sql or .sql.gz); downloaded from github.com/cmangos/classic-db if not given
"""
import argparse
import gzip
import io
import json
import re
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "wowgold" / "vendor_stock.json"
LISTING = "https://api.github.com/repos/cmangos/classic-db/contents/Full_DB"
TABLES = ("npc_vendor", "npc_vendor_template", "creature_template")


def _get(url, timeout=300):
    req = urllib.request.Request(url, headers={"User-Agent": "wowgold-local/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def download():
    """(file name, bytes) of the newest full dump in cMaNGOS classic-db."""
    files = [f for f in json.loads(_get(LISTING, 60)) if f.get("name", "").endswith(".sql.gz")]
    if not files:
        raise SystemExit("no dump found in cmangos/classic-db Full_DB")
    f = sorted(files, key=lambda f: f["name"])[-1]
    return f["name"], _get(f["download_url"])


def _values(body):
    """Rows of an INSERT ... VALUES (...),(...); body, as lists of raw strings."""
    rows, depth, quoted, start, i = [], 0, False, 0, 0
    while i < len(body):
        ch = body[i]
        if quoted:
            if ch == "\\":
                i += 2
                continue
            if ch == "'":
                quoted = False
        elif ch == "'":
            quoted = True
        elif ch == "(" and depth == 0:
            depth, start = 1, i + 1
        elif ch == ")" and depth == 1:
            depth = 0
            rows.append(_fields(body[start:i]))
        i += 1
    return rows


def _fields(s):
    out, buf, quoted, i = [], [], False, 0
    while i < len(s):
        ch = s[i]
        if quoted:
            if ch == "\\":
                buf.append(s[i:i + 2])
                i += 2
                continue
            if ch == "'":
                quoted = False
        elif ch == "'":
            quoted = True
        elif ch == ",":
            out.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    out.append("".join(buf))
    return out


def read_tables(lines, tables=TABLES):
    """{table: (columns, rows)} for the tables needed, from the dump's lines."""
    cols, rows, cur = {}, defaultdict(list), None
    for line in lines:
        m = re.match(r"CREATE TABLE `(\w+)`", line)
        if m:
            cur = m.group(1) if m.group(1) in tables else None
            if cur:
                cols[cur] = []
            continue
        if cur and line.startswith("  `"):
            cols[cur].append(line.split("`")[1])
            continue
        m = re.match(r"INSERT INTO `(\w+)` VALUES (.*)", line)
        if m and m.group(1) in tables:
            rows[m.group(1)] += _values(m.group(2).rstrip().rstrip(";"))
    missing = [t for t in tables if t not in cols]
    if missing:
        raise SystemExit(f"the dump has no {', '.join(missing)} table (format changed?)")
    return {t: (cols[t], rows[t]) for t in tables}


def stock(tables):
    """(items every vendor sells in limited stock, {item: [vendors that limit it]} for items some
    vendors sell freely)."""
    ct_cols, ct_rows = tables["creature_template"]
    entry, tpl = ct_cols.index("Entry"), ct_cols.index("VendorTemplateId")
    users = defaultdict(list)
    for r in ct_rows:
        if r[tpl].isdigit() and int(r[tpl]):
            users[int(r[tpl])].append(int(r[entry]))
    limited, sellers = defaultdict(set), defaultdict(set)
    for t in ("npc_vendor", "npc_vendor_template"):
        cols, rows = tables[t]
        e, it, mx = cols.index("entry"), cols.index("item"), cols.index("maxcount")
        for r in rows:
            for npc in ([int(r[e])] if t == "npc_vendor" else users.get(int(r[e]), [])):
                sellers[int(r[it])].add(npc)
                if int(r[mx]) > 0:
                    limited[int(r[it])].add(npc)
    every = sorted(i for i, v in limited.items() if v == sellers[i])
    some = {i: sorted(v) for i, v in sorted(limited.items()) if v != sellers[i]}
    return every, some


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dump", help="cMaNGOS classic-db dump (.sql or .sql.gz)")
    a = ap.parse_args()
    if a.dump:
        name, raw = Path(a.dump).name, Path(a.dump).read_bytes()
    else:
        name, raw = download()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    every, some = stock(read_tables(io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace")))
    out = {"_about": "Vendor goods sold in limited stock (a few at a time, restocked slowly), from the cMaNGOS "
                     "classic-db world dump (npc_vendor maxcount, GPL-3.0; forever-db drops the limit). items: "
                     "every 1.12 vendor that sells them has a limit; vendors: the vendors that limit an item others "
                     "sell freely. Built by tools/build_vendor_stock.py.",
           "source": f"github.com/cmangos/classic-db Full_DB/{name}",
           "items": every, "vendors": {str(k): v for k, v in some.items()}}
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print(f"{OUT}: {len(every)} limited items, {len(some)} more limited at some vendors")


if __name__ == "__main__":
    sys.exit(main())

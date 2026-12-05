"""Build wowgold/recipe_learn.json: where each profession recipe is learned, shipped with the app.

    python3 tools/build_recipe_learn.py --cmangos classicdb.sql.gz [--fdb forever.json.gz] [--out ...]

Inputs (downloaded by you, read only):
  --cmangos  the cMaNGOS classic-db world database dump (GPL-3.0, https://github.com/cmangos/classic-db),
             plain .sql or .sql.gz: which recipe spells trainers teach (npc_trainer, npc_trainer_template)
             with the skill they need (reqskillvalue), and which quests teach one (RewSpell,
             RewSpellCast, with the quest's RequiredSkillValue). Trainer spells that teach through a
             "learn spell" effect are followed through spell_template.
  --fdb      forever-db's data file (the app downloads the same one; default: download it): the WoW:
             Forever client's SkillLineAbility table, i.e. which spells are profession recipes and which
             are learned with the profession itself (AcquireMethod 1).

Output: {"made", "sources", "trainer": {spell: skill}, "quest": {spell: skill or 0}, "auto": [spell]}
for profession recipe spells only. Nothing is downloaded at run time: the app reads this file.
"""
import argparse
import collections
import gzip
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wowgold import foreverdb  # noqa: E402

OUT = ROOT / "wowgold" / "recipe_learn.json"
# profession skill lines (crafting, gathering, secondary)
PROFESSIONS = {129, 164, 165, 171, 182, 185, 186, 197, 202, 333, 356, 393}
TABLES = {"npc_trainer", "npc_trainer_template", "spell_template", "quest_template"}
LEARN_SPELL = "36"  # spell effect: teaches another spell
AUTO_LEARNED = 1     # SkillLineAbility AcquireMethod: learned with the profession


def parse_values(s):
    """The rows of one MySQL `INSERT ... VALUES (...),(...);` line, as lists of strings."""
    out, i, n = [], 0, len(s)
    while i < n:
        if s[i] != "(":
            i += 1
            continue
        i += 1
        row, tok, quoted = [], [], False
        while i < n:
            ch = s[i]
            if quoted:
                if ch == "\\" and i + 1 < n:
                    tok.append(s[i + 1])
                    i += 2
                    continue
                if ch == "'":
                    quoted = False
                else:
                    tok.append(ch)
                i += 1
                continue
            if ch == "'":
                quoted = True
            elif ch == ",":
                row.append("".join(tok))
                tok = []
            elif ch == ")":
                row.append("".join(tok))
                i += 1
                break
            else:
                tok.append(ch)
            i += 1
        out.append(row)
    return out


def read_dump(path):
    """{table: (columns, rows)} for the tables this needs, from a cMaNGOS dump."""
    cols, rows, cur, version = {}, collections.defaultdict(list), None, ""
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"CREATE TABLE `(\w+)`", line)
            if m:
                cur = m.group(1) if m.group(1) in TABLES else None
                if cur:
                    cols[cur] = []
                continue
            if cur and line.startswith("  `"):
                cols[cur].append(line.split("`")[1])
                continue
            if line.startswith(") ENGINE"):
                cur = None
                continue
            m = re.match(r"INSERT INTO `(\w+)` VALUES ", line)
            if m and m.group(1) in TABLES:
                rows[m.group(1)] += parse_values(line[m.end():])
            elif m and m.group(1) == "db_version" and not version:
                got = parse_values(line[m.end():])
                version = got[0][0] if got and got[0] else ""
    missing = TABLES - set(cols)
    if missing:
        raise SystemExit(f"not a cMaNGOS classic-db dump: no {', '.join(sorted(missing))} table")
    return {t: (cols[t], rows[t]) for t in TABLES}, version


def build(dump, fdb):
    """The table from a parsed dump ({table: (columns, rows)}) and forever-db's raw tables."""
    sla = fdb.get("sla") or {}
    recipe = {}  # recipe spell -> AcquireMethod
    for sid, entries in sla.items():
        for e in entries if isinstance(entries, list) else ():
            if isinstance(e, list) and len(e) > 4 and e[0] in PROFESSIONS and sid.isdigit():
                recipe[int(sid)] = e[4]
    cols, rows = dump["spell_template"]
    ix = {c: i for i, c in enumerate(cols)}
    learns = collections.defaultdict(set)  # teaching spell -> spells it teaches
    for r in rows:
        for k in (1, 2, 3):
            if r[ix[f"Effect{k}"]] == LEARN_SPELL and r[ix[f"EffectTriggerSpell{k}"]].isdigit():
                learns[int(r[ix["Id"]])].add(int(r[ix[f"EffectTriggerSpell{k}"]]))
    trainer = {}
    for table in ("npc_trainer", "npc_trainer_template"):
        cols, rows = dump[table]
        ix = {c: i for i, c in enumerate(cols)}
        for r in rows:
            sid, skill = int(r[ix["spell"]]), int(r[ix["reqskillvalue"]] or 0)
            for s in learns.get(sid) or {sid}:
                if s in recipe:
                    trainer[s] = min(trainer.get(s, 10_000), max(1, skill))
    quest = {}
    cols, rows = dump["quest_template"]
    ix = {c: i for i, c in enumerate(cols)}
    for r in rows:
        need = int(r[ix["RequiredSkillValue"]] or 0) if "RequiredSkillValue" in ix else 0
        for k in ("RewSpell", "RewSpellCast"):
            v = r[ix[k]] if k in ix else ""
            if v.isdigit() and int(v):
                for s in learns.get(int(v)) or {int(v)}:
                    if s in recipe and s not in trainer:
                        quest[s] = max(quest.get(s, 0), need)
    auto = sorted(s for s, how in recipe.items() if how == AUTO_LEARNED and s not in trainer and s not in quest)
    return {"trainer": {str(k): v for k, v in sorted(trainer.items())},
            "quest": {str(k): v for k, v in sorted(quest.items())}, "auto": auto}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cmangos", required=True, help="cMaNGOS classic-db dump (.sql or .sql.gz)")
    ap.add_argument("--fdb", help="forever-db data file (default: download it)")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    dump, version = read_dump(args.cmangos)
    if args.fdb:
        raw = Path(args.fdb).read_bytes()
    else:
        req = urllib.request.Request(foreverdb.URL, headers={"User-Agent": "wowgold-build"})
        with urllib.request.urlopen(req, timeout=300) as r:
            raw = r.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    fdb = foreverdb.tables(raw, names=(), optional=("sla", "meta"))
    table = build(dump, fdb)
    build_date = (fdb.get("meta") or {}).get("build") if isinstance(fdb.get("meta"), dict) else None
    out = {"made": time.strftime("%Y-%m-%d"),
           "sources": {"cmangos": f"cMaNGOS classic-db (GPL-3.0): {version}".strip(),
                       "client": f"WoW: Forever client SkillLineAbility via forever-db {build_date or ''}".strip()},
           **table}
    Path(args.out).write_text(json.dumps(out, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{args.out}: {len(table['trainer'])} trainer recipes, {len(table['quest'])} quest recipes, "
          f"{len(table['auto'])} learned with the profession")


if __name__ == "__main__":
    main()

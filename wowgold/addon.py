"""The in-game addon (addon/WoWGoldFinder): install it, feed it data, read what it saves.

Addons can't use the internet, so the app and the addon talk through files, like
TradeSkillMaster's desktop app does:
  app -> game:  Interface/AddOns/WoWGoldFinder/Data.lua, rewritten after every new auction
                snapshot. WoW reads it when you log in or type /reload.
  game -> app:  WTF/Account/<account>/SavedVariables/WoWGoldFinder.lua, which WoW writes when
                you log out or /reload: your skills, zone, gold, bag and bank materials, party,
                names of items the app doesn't know, and how your quests went.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

from . import analysis, config, gathering, luaparse, planner, staticdata

NAME = "WoWGoldFinder"
SOURCE = config.ROOT / "addon" / NAME
DATA_FILE = "Data.lua"
SAVED_FILE = f"{NAME}.lua"
DATA_VERSION = 1
MAX_PRICES = 25000
MAX_TASKS = 120
CRAFT_LOOKAHEAD = 50  # recipes up to this many points above your skill show as "coming up"
MAX_CRAFTS = 160      # crafting rows sent to the addon


# ---- finding WoW: Forever ------------------------------------------------------------------

def _forever_dirs(root):
    """WoW install roots under a folder (drive_c etc.) -> their _forever_ folders."""
    out = []
    for pf in ("Program Files (x86)", "Program Files"):
        d = Path(root) / pf / "World of Warcraft" / "_forever_"
        if d.is_dir():
            out.append(d)
    return out


WOW_DIR_FILE = config.ROOT / "wow_dir.txt"  # written by the installer when you picked a folder


def _registry_dirs():
    """Where Battle.net says World of Warcraft is installed (Windows registry)."""
    out = []
    try:
        import winreg
    except ImportError:
        return out
    keys = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Blizzard Entertainment\World of Warcraft", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Blizzard Entertainment\World of Warcraft", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\World of Warcraft",
             "InstallLocation"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\World of Warcraft",
             "InstallLocation")]
    for hive, key, value in keys:
        try:
            with winreg.OpenKey(hive, key) as k:
                path = Path(str(winreg.QueryValueEx(k, value)[0]).rstrip("\\/"))
        except OSError:
            continue
        # InstallPath can point at a flavour folder (..\_retail_\): Forever sits next to it
        for base in (path, path.parent):
            out.append(base / "_forever_")
    return out


def candidates():
    """Likely WoW: Forever folders on this PC (the first one that exists wins)."""
    found = []
    env = os.environ.get("WOWGOLD_WOW_DIR")
    if env:
        found.append(Path(env))
    if os.environ.get("WOWGOLD_TESTING"):
        # tests must never find (and write into) your real WoW folder
        return [Path(env)] if env and Path(env).is_dir() else []
    try:
        chosen = WOW_DIR_FILE.read_text(encoding="utf-8").strip()
        if chosen:
            found.append(Path(chosen))
    except OSError:
        pass
    home = Path.home()
    if sys.platform == "win32":
        found += _registry_dirs()
        for drive in "CDEFG":
            found += _forever_dirs(f"{drive}:/")
            d = Path(f"{drive}:/World of Warcraft/_forever_")
            if d.is_dir():
                found.append(d)
    else:
        prefixes = [home / ".wine/drive_c"]
        for pattern in ("Games/*/drive_c", ".local/share/lutris/prefixes/*/drive_c", "Games/*/*/drive_c",
                        ".var/app/com.usebottles.bottles/data/bottles/bottles/*/drive_c",
                        ".local/share/bottles/bottles/*/drive_c",
                        ".steam/steam/steamapps/compatdata/*/pfx/drive_c",
                        ".local/share/Steam/steamapps/compatdata/*/pfx/drive_c"):
            prefixes += sorted(home.glob(pattern))
        for pre in prefixes:
            found += _forever_dirs(pre)
    seen, out = set(), []
    for d in found:
        d = Path(d)
        if not d.is_dir():
            continue
        key = str(d.resolve())
        if key in seen:
            continue
        if any((d / x).exists() for x in ("Interface", "WTF", "Wow.exe", "Wow")):
            seen.add(key)
            out.append(d)
    return out


def wow_dir(db):
    saved = (db.kv_get("addon") or {}).get("path")
    if saved and Path(saved).is_dir() and not os.environ.get("WOWGOLD_TESTING"):
        return Path(saved)
    if saved and os.environ.get("WOWGOLD_TESTING") and saved == os.environ.get("WOWGOLD_WOW_DIR"):
        return Path(saved)
    c = candidates()
    return c[0] if c else None


def addon_dir(root):
    return Path(root) / "Interface" / "AddOns" / NAME


def bundled_version():
    try:
        for line in (SOURCE / f"{NAME}_Forever.toc").read_text().splitlines():
            if line.startswith("## Version:"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return None


def installed_version(root):
    try:
        for line in (addon_dir(root) / f"{NAME}_Forever.toc").read_text().splitlines():
            if line.startswith("## Version:"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return None


def saved_files(root):
    """SavedVariables files the addon wrote, newest first (one per Battle.net account)."""
    files = list((Path(root) / "WTF" / "Account").glob(f"*/SavedVariables/{SAVED_FILE}"))
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)


def status(db):
    root = wow_dir(db)
    st = db.kv_get("addon") or {}
    out = {"found": bool(root), "path": str(root) if root else None,
           "candidates": [str(c) for c in candidates()][:6], "bundled_version": bundled_version(),
           "installed_version": installed_version(root) if root else None,
           "data_written_at": st.get("data_written_at"), "data_bytes": st.get("data_bytes"),
           "imported_at": st.get("imported_at"), "saved_at": st.get("saved_at"),
           "characters": st.get("characters") or [], "sync_gold": st.get("sync_gold", True),
           "last_import": st.get("last_import"), "error": st.get("error")}
    out["installed"] = bool(out["installed_version"])
    out["outdated"] = out["installed"] and out["installed_version"] != out["bundled_version"]
    return out


def set_path(db, path):
    p = Path(path).expanduser()
    if p.name != "_forever_" and (p / "_forever_").is_dir():
        p = p / "_forever_"
    if not p.is_dir():
        raise ValueError(f"{p} doesn't exist")
    if not (p / "Interface").exists() and not (p / "WTF").exists() and not (p / "Wow.exe").exists():
        raise ValueError(f"{p} doesn't look like a WoW: Forever folder (expected the _forever_ folder)")
    st = db.kv_get("addon") or {}
    st["path"] = str(p)
    db.kv_set("addon", st)
    return p


def install(db, app=None):
    """Copy the addon into WoW (keeping Data.lua fresh). First install: restart WoW once."""
    root = wow_dir(db)
    if not root:
        raise ValueError("WoW: Forever wasn't found. Enter its _forever_ folder in Setup.")
    first = install_files(root)
    dest = addon_dir(root)
    st = db.kv_get("addon") or {}
    st.update(path=str(root), installed_at=int(time.time()), error=None)
    db.kv_set("addon", st)
    if app is not None:
        write_data(app)
    return {"installed": True, "first_install": first, "path": str(dest)}


def install_files(root, source=SOURCE):
    """Copy the addon into <WoW: Forever>/Interface/AddOns, keeping an existing Data.lua
    (it holds the newest prices). -> True if it wasn't installed before."""
    dest = addon_dir(root)
    first = not dest.exists()
    dest.mkdir(parents=True, exist_ok=True)
    for f in Path(source).iterdir():
        if f.is_file() and f.name != DATA_FILE:
            shutil.copy2(f, dest / f.name)
    if not (dest / DATA_FILE).exists():
        shutil.copy2(Path(source) / DATA_FILE, dest / DATA_FILE)
    return first


def looks_like_wow(path):
    p = Path(path)
    return p.is_dir() and any((p / x).exists() for x in ("Interface", "WTF", "Wow.exe", "Wow", "Data"))


def uninstall(db):
    root = wow_dir(db)
    if root and addon_dir(root).is_dir():
        shutil.rmtree(addon_dir(root))
    return {"installed": False}


def set_sync_gold(db, on):
    st = db.kv_get("addon") or {}
    st["sync_gold"] = bool(on)
    db.kv_set("addon", st)


# ---- app -> game ------------------------------------------------------------------------------

def _compact_task(t):
    steps = []
    for st in t["steps"]:
        s = {"do": st["do"]}
        for k_in, k_out in (("house", "house"), ("item_id", "item"), ("qty", "qty"), ("max_price", "max"),
                            ("price", "price"), ("recipe", "recipe"), ("zone", "zone"), ("map_id", "map"),
                            ("minutes", "minutes")):
            if st.get(k_in) is not None:
                s[k_out] = st[k_in]
        if st.get("items"):
            s["items"] = list(st["items"])
        steps.append(s)
    out = {"id": t["id"], "kind": t["kind"], "title": t["title"], "cost": int(t["cost"]), "profit": int(t["profit"]),
           "ev": int(t["expected"]), "ev24": int(t["profit_24h"]), "dep": int(t.get("dep") or 0),
           "play": round(t["play_minutes"], 1), "sell_h": round(t["hours_to_sell_est"], 1), "fill": round(t["fill"], 2),
           "verified": bool(t["verified"]), "steps": steps, "gear": bool(t.get("gear")),
           "neff": round(t.get("n_eff") or 0, 1),
           "keys": sorted({f"{h}:{k}" for h, k in t["buy"] + t["sell"]})}
    if t.get("item_id"):
        out["item"] = t["item_id"]
    need = [t["profession"]] if t.get("profession") else (t.get("professions") or [])
    if need:
        out["needs"] = need
    if t.get("map_id"):
        out["map"], out["zone"] = t["map_id"], t.get("zone")
    if t.get("waypoints"):
        out["waypoints"] = [list(w) for w in t["waypoints"]]
    if t.get("spots"):
        out["spots"] = [list(s) for s in t["spots"]]
    return out


def crafting_tab(app, p):
    """Profitable crafts for the in-game Crafting tab: everything you can craft now and what
    unlocks in the next CRAFT_LOOKAHEAD points (the addon filters by your live skill), each as
    a quest the addon can start, with the skill-up colours of the recipe."""
    if not p["professions"]:
        return []
    ahead = dict(p, use_known_recipes=False,
                 professions=[{"id": x["id"], "skill": x["skill"] + CRAFT_LOOKAHEAD} for x in p["professions"]])
    rows, _meta = app.run_crafting(ahead)
    rows = rows[:MAX_CRAFTS]
    markets = {"home": app.market(p, "home"), "blackwater": app.market(p, "blackwater")}
    tasks = {t["id"]: t for t in planner.tasks_from({"crafting": rows}, markets, time.time())}
    planner.calibrate(list(tasks.values()), planner.calibration(quest_stats(app.db)))
    thresholds = app.cached(("thresholds", json.dumps(app.db.kv_get("thresholds_meta"))),
                            lambda: staticdata.load_thresholds(app.db))
    prof_ids = {x["name"]: x["id"] for x in app.professions_by_id().values()}
    have = {x["id"]: x["skill"] for x in p["professions"]}
    out = []
    for r in rows:
        t = tasks.get(f"craft:{r['recipe_id']}")
        if not t:
            continue
        c = _compact_task(t)
        th = thresholds.get(r["recipe_id"]) or (None, None, None)
        c.update(recipe=r["recipe"], prof=r.get("profession"), pid=prof_ids.get(r.get("profession")),
                 skill=r.get("required_skill") or 1, each=int(r["profit"]), crafts=int(r["crafts"]),
                 to=r["sell_to"], limit=r.get("limited_by"))
        if have.get(c["pid"]) is not None:
            c["have"] = have[c["pid"]]  # your skill as of your last logout (the addon reads it live)
        if r.get("known") is not None:
            c["known"] = bool(r["known"])
        if th[1]:
            c["yellow"] = th[1]
        if th[2]:
            c["grey"] = th[2]
        if r.get("sell_price"):
            c["sell"] = int(r["sell_price"])
        if r.get("sold_per_day"):
            c["spd"] = round(r["sold_per_day"], 1)
        teach = r.get("teach_item")
        if teach:
            c["learn"] = {"item": teach["item_id"], "price": teach.get("price") or 0}
        c["reagents"] = [[g["item_id"], g["qty"], g.get("unit_cost") or 0, g.get("source") or ""] for g in r["reagents"]]
        out.append(c)
    return out


def build_data(app, p):
    """Everything the addon shows, as plain Python (written as Lua by write_data)."""
    home = app.market(p, "home")
    bw = app.market(p, "blackwater")
    items = app.items()
    houses = config.houses_for(p)
    index = {h["id"]: h["name"] for h in (app.db.kv_get(f"house_index:{p['region']}") or [])}

    def price_table(m, limit):
        rows = []
        for key, lad in m.ladders.items():
            if ":" in key and m.feed_of.get(key) != "commodities":
                continue  # gear variants: the base item's prices are close enough for a tooltip
            sale, ev = m.sale_price(key)
            rows.append((m.quantity(key), key, [m.mv.get(key) or 0, int(sale or 0),
                                                 round(m.sold_per_day.get(key) or 0, 1), 1 if ev == "sold" else 0,
                                                 lad[0][0]]))
        # gear that only exists as random-suffix variants: the cheapest variant under the base id
        have = {k for _q, k, _v in rows}
        variants = {}
        for key, lad in m.ladders.items():
            base = key.split(":", 1)[0]
            if ":" in key and base not in have and (base not in variants or lad[0][0] < variants[base][1][4]):
                variants[base] = (m.quantity(key), [m.mv.get(key) or 0, 0, 0, 0, lad[0][0]])
        rows += [(q, base, v) for base, (q, v) in variants.items()]
        rows.sort(key=lambda r: -r[0])
        return {int(k) if k.isdigit() else k: v for _q, k, v in rows[:limit]}

    tasks, members = app.plan_pool(p)
    pick = {}
    for key in ("return_per_day", "gold_per_hour", "profit_24h"):
        ranked = sorted((t for t in tasks if t.get(key) is not None), key=lambda t: t[key] or 0, reverse=True)
        for t in ranked[:MAX_TASKS // 3]:
            pick[t["id"]] = t
    solo_plan = app.run_plan(p, "gold")
    crafting_rows, _meta = app.run_crafting(p)
    crafts = {}
    for r in crafting_rows[:400]:
        crafts.setdefault(r["item_id"], {"cost": r["cost"], "profit": r["profit"], "recipe": r["recipe"]})

    g = app.run_gathering(p, party=True)
    geo = app.geo()
    fam_counts = {}
    families = {}
    for mid, pts in geo["spawns"].items():
        zc = fam_counts.setdefault(mid, {})
        for oid, _x, _y in pts:
            node = geo["nodes"][oid]
            fam = gathering.family(node["name"])
            if not fam:
                continue
            zc[node["name"]] = zc.get(node["name"], 0) + 1
            if node["name"] not in families:
                prices = gathering.Prices(home, items, p["faction_cut"])
                families[node["name"]] = {
                    "prof": node["profession"], "skill": node["skill"],
                    "value": round(sum(c * q * prices.unit(i)[0] for i, c, q in fam)),
                    "items": [i for i, _c, _q in fam]}
            families[node["name"]]["skill"] = min(families[node["name"]]["skill"], node["skill"])
    zones = {}
    for mid, counts in fam_counts.items():
        z = geo["zones"].get(mid)
        if z and counts:
            zones[mid] = {"name": z["name"], "nodes": counts}
    for r in g["routes"]:
        z = zones.get(r["map_id"])
        if z is not None:
            z.setdefault("routes", {})["+".join(r["professions"])] = {
                "waypoints": [list(w) for w in r["waypoints"]], "spots": [list(s) for s in r.get("spots") or []],
                "gold_h": r["gold_h"], "nodes_h": r["nodes_h"],
                "loop": r["loop_minutes"]}

    names = app.profession_names()
    party = {}
    for m in p["party"]:
        party[m["name"]] = {"surname": m["surname"], "level": m.get("level"),
                            "profs": {names.get(x["id"], str(x["id"])): x["skill"] for x in m["professions"]}}
    unknown = [r[0] for r in app.db.q("SELECT id FROM items WHERE source='missing' LIMIT 500")]
    char = p.get("character") or {}
    return {
        "version": DATA_VERSION, "generated": int(time.time()), "snapshot": home.ts or 0,
        "faction": p["faction"], "ruleset": config.RULESETS.get(p["ruleset"]),
        "home": index.get(houses["home"]) or "your faction's auction house",
        "character": char.get("name"), "budget": int(p["gold"] * analysis.COPPER_PER_GOLD),
        "cut": p["faction_cut"], "bw_cut": p["blackwater_cut"],
        "prices": price_table(home, MAX_PRICES), "bw": price_table(bw, 6000),
        "tasks": [_compact_task(t) for t in pick.values()],
        "shopping": [{"item": s["item_id"], "house": s["house"], "qty": s["qty"], "max": s["max_price"]}
                     for s in solo_plan["shopping"]],
        "crafts": crafts,
        "crafting": crafting_tab(app, p),
        "gather": {"families": families, "zones": zones, "colors": gathering.data()["colors"],
                   "professions": gathering.data()["professions"],
                   "unlocks": g["unlocks"]},
        "party": party, "unknown": unknown,
    }


def write_data(app, user="local"):
    """Write Data.lua into the installed addon (atomically). Returns bytes written or None."""
    root = wow_dir(app.db)
    if not root or not addon_dir(root).is_dir():
        return None
    p = app.profile(user)
    data = build_data(app, p)
    text = ("-- Written by the WoW Gold Finder app. Don't edit: it's replaced after every new auction snapshot.\n"
            "-- WoW reads it when you log in or type /reload.\n"
            "WoWGoldFinderData = " + luaparse.dumps(data, compact_depth=2) + "\n")
    dest = addon_dir(root) / DATA_FILE
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(dest)
    st = app.db.kv_get("addon") or {}
    st.update(data_written_at=int(time.time()), data_bytes=len(text.encode()), error=None)
    app.db.kv_set("addon", st)
    return len(text)


# ---- game -> app ------------------------------------------------------------------------------

def read_saved(root):
    """(parsed WoWGoldFinderDB, file mtime) from the newest SavedVariables file, or (None, 0)."""
    for f in saved_files(root):
        try:
            data = luaparse.loads(f.read_text(encoding="utf-8", errors="replace"))
        except (OSError, luaparse.ParseError):
            continue
        db = data.get("WoWGoldFinderDB")
        if isinstance(db, dict):
            return db, int(f.stat().st_mtime)
    return None, 0


def _char_for(saved, p):
    chars = saved.get("chars") or {}
    if not isinstance(chars, dict) or not chars:
        return None, None
    want = ((p.get("character") or {}).get("name") or "").lower()
    if want:
        for key, c in chars.items():
            if isinstance(c, dict) and str(c.get("name") or "").lower() == want:
                return key, c
    key = max(chars, key=lambda k: (chars[k] or {}).get("seen", 0) if isinstance(chars[k], dict) else 0)
    return key, chars[key]


def import_saved(app, user="local", force=False):
    """Apply what the addon saved (if the file changed): skills, level, zone, gold, materials,
    party, item names and quest results. Returns a summary or None if nothing new."""
    root = wow_dir(app.db)
    if not root:
        return None
    st = app.db.kv_get("addon") or {}
    saved, mtime = read_saved(root)
    if not saved or (not force and mtime <= st.get("saved_at", 0)):
        return None
    p = app.profile(user)
    key, c = _char_for(saved, p)
    changes, summary = {}, {"character": key}
    if isinstance(c, dict):
        seen = int(c.get("seen") or 0)
        char = dict(p.get("character") or {})
        newer = seen > (char.get("imported_at") or 0)
        profs = []
        for x in c.get("profs") or []:
            if isinstance(x, dict) and isinstance(x.get("id"), int) and isinstance(x.get("skill"), int):
                profs.append({"id": x["id"], "skill": x["skill"]})
        if profs and newer:
            ids = {x["id"] for x in profs}
            keep = [x for x in p["professions"] if x["id"] not in ids and x["id"] not in set(char.get("professions") or [])]
            changes["professions"] = profs + keep
            summary["professions"] = len(profs)
        if char and newer and isinstance(c.get("level"), int):
            char["level"] = c["level"]
            changes["character"] = char
        z = c.get("zone")
        if isinstance(z, dict) and isinstance(z.get("map"), int):
            changes["location"] = {"map_id": z["map"], "zone": str(z.get("name") or ""),
                                   "x": round(float(z["x"]) * 1000) if isinstance(z.get("x"), (int, float)) else None,
                                   "y": round(float(z["y"]) * 1000) if isinstance(z.get("y"), (int, float)) else None,
                                   "ts": seen or mtime}
        if st.get("sync_gold", True) and isinstance(c.get("money"), (int, float)) and newer:
            changes["gold"] = int(c["money"]) // analysis.COPPER_PER_GOLD
        mats = {}
        for bucket in ("bags", "bank"):
            for iid, n in (c.get(bucket) or {}).items():
                if isinstance(iid, int) and isinstance(n, int) and n > 0:
                    mats[str(iid)] = mats.get(str(iid), 0) + n
        if mats or c.get("bags") is not None:
            relevant = analysis.GATHERABLE | {int(k) for k in p["own_materials"]}
            reagents = {rid for r in app.db.q("SELECT reagents FROM recipes") for rid, _q in json.loads(r[0] or "[]")}
            changes["own_materials"] = {k: v for k, v in mats.items() if int(k) in relevant | reagents}
            summary["materials"] = len(changes["own_materials"])
        party_names = [m for m in (c.get("party") or []) if isinstance(m, dict) and m.get("name")]
        summary["party"] = [f"{m['name']} {m.get('surname') or ''}".strip() for m in party_names]
    if changes:
        app.save_profile(user, changes)
    # party members: look them up by name + surname (outside the profile write above)
    added = []
    if isinstance(c, dict):
        p = app.profile(user)
        have = {(m["name"].lower(), m["surname"].lower()) for m in p["party"]}
        for m in (c.get("party") or [])[:4]:
            if not isinstance(m, dict) or not m.get("name") or not m.get("surname"):
                continue
            if (str(m["name"]).lower(), str(m["surname"]).lower()) in have:
                continue
            try:
                app.add_party_member(user, str(m["name"]), str(m["surname"]))
                added.append(m["name"])
            except Exception:  # noqa: BLE001 - not found / API down: the Party card lets you retry
                continue
    summary["party_added"] = added
    names = saved.get("names") or {}
    named = 0
    if isinstance(names, dict):
        for iid, name in names.items():
            if isinstance(iid, int) and isinstance(name, str) and name:
                app.db.x("UPDATE items SET name=?, source='addon' WHERE id=? AND source='missing'", (name[:120], iid))
                named += 1
    summary["names"] = named
    results = saved.get("results") or []
    if isinstance(results, list) and results:
        old = app.db.kv_get("quest_results") or []
        known = {(r.get("task"), r.get("finished")) for r in old}
        new = [r for r in results if isinstance(r, dict) and (r.get("task"), r.get("finished")) not in known]
        app.db.kv_set("quest_results", (old + new)[-300:])
        summary["results"] = len(new)
    chars = saved.get("chars") or {}
    st = app.db.kv_get("addon") or {}
    st.update(saved_at=mtime, imported_at=int(time.time()), last_import=summary,
              characters=sorted(chars) if isinstance(chars, dict) else [])
    app.db.kv_set("addon", st)
    return summary


def quest_stats(db):
    """How quests actually went, per kind: estimated vs actual gold, for calibration."""
    stats = {}
    for r in db.kv_get("quest_results") or []:
        k = r.get("kind") or "?"
        s = stats.setdefault(k, {"n": 0, "estimated": 0, "actual": 0, "minutes": 0})
        s["n"] += 1
        s["estimated"] += int(r.get("est") or 0)
        s["actual"] += int(r.get("actual") or 0)
        s["minutes"] += float(r.get("minutes") or 0)
    return stats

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

from . import analysis, config, farming, gathering, luaparse, planner, staticdata

NAME = "WoWGoldFinder"
SOURCE = config.ROOT / "addon" / NAME
DATA_FILE = "Data.lua"
NAV_FILE = "Nav.lua"
SAVED_FILE = f"{NAME}.lua"
DATA_VERSION = 1
MAX_PRICES = 25000
MAX_TASKS = 120
CRAFT_LOOKAHEAD = 50  # recipes up to this many points above your skill show as "coming up"
MAX_CRAFTS = 160      # crafting rows sent to the addon
MAX_DEALS = 60        # rows per Deals view
MAX_TREND_ROWS = 400  # rows for the in-game Market tab
MAX_NAMES = 6000      # item names sent along (so search works for items your game hasn't cached)
# app settings the in-game Settings tab can change (applied at the next /reload)
ADDON_SETTINGS = ("min_profit_gold", "min_roi", "max_crafts", "own_value", "use_known_recipes", "node_competition")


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
        if f.is_file() and f.name not in (DATA_FILE, NAV_FILE):
            shutil.copy2(f, dest / f.name)
    for name in (NAV_FILE,):  # app-written files: only the stub, the first time
        if not (dest / name).exists() and (Path(source) / name).exists():
            shutil.copy2(Path(source) / name, dest / name)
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


def _deal(t, r, names):
    """A deal for the in-game Deals tab: the quest it becomes plus what the row shows."""
    c = _compact_task(t)
    c["name"] = r.get("name")
    names[r["item_id"]] = r.get("name")
    for k_in, k_out in (("units", "units"), ("buy_up_to", "buy"), ("sell_price", "sell"), ("roi", "roi"),
                        ("sold_per_day", "spd"), ("days_to_sell", "days"), ("vendor_price", "vendor"),
                        ("de_value", "de"), ("gone_rate", "gone")):
        v = r.get(k_in)
        if v is not None:
            c[k_out] = round(v, 2) if isinstance(v, float) else v
    return c


def deals_tab(app, p, names):
    """Flips, vendor flips, Cross-AH and disenchanting as quests, plus crates and writs, the
    same rows the app's tabs show."""
    markets = {"home": app.market(p, "home"), "blackwater": app.market(p, "blackwater")}
    now = time.time()
    stats = planner.calibration(quest_stats(app.db))

    def convert(results, rows):
        tasks = planner.tasks_from(results, markets, now)
        planner.calibrate(tasks, stats)
        by_key = {(t["kind"], t.get("house"), t["key"]): t for t in tasks}
        out = []
        for kind, house, r in rows:
            t = by_key.get((kind, house, r["key"]))
            if t:
                out.append(_deal(t, r, names))
        return out

    out = {}
    flips = {h: app.run_flips(p, h)[:MAX_DEALS] for h in ("home", "blackwater")}
    out["flips"] = convert({"flips": flips}, [("flip", h, r) for h in flips for r in flips[h]])
    vendor = {h: app.run_vendor(p, h)[:MAX_DEALS] for h in ("home", "blackwater")}
    out["vendor"] = convert({"vendor": vendor}, [("vendor", h, r) for h in vendor for r in vendor[h]])
    cross = app.run_arbitrage(p)[:MAX_DEALS]
    out["cross"] = convert({"arbitrage": cross},
                           [("cross", "blackwater" if r["direction"] == "blackwater_to_home" else "home", r) for r in cross])
    forever = app.run_forever(p)
    de = forever["disenchant"][:MAX_DEALS]
    out["disenchant"] = convert({"disenchant": de}, [("disenchant", "home", r) for r in de])
    out["enchanter"] = bool(forever["has_enchanting"])
    crates = []
    for r in forever["crates"]:
        b = r.get("best") or {}
        names[r["item_id"]] = r["name"]
        if b.get("item_id"):
            names[b["item_id"]] = b.get("name")
        crates.append({"item": r["item_id"], "name": r["name"], "tier": r.get("tier"), "favor": r.get("favor"),
                       "silver": r.get("silver"), "crate": r.get("crate_price"), "listed": r.get("crate_listed"),
                       "per": r.get("per_favor"), "per_own": r.get("per_favor_own"),
                       "best": {"item": b.get("item_id"), "qty": b.get("qty"), "cost": b.get("cost"),
                                "src": b.get("source")} if b else None})
    out["crates"] = crates
    out["favor_buys"] = [{"what": f["what"], "favor": str(f["favor"])} for f in forever["favor_buys"]]
    writs = []
    for r in forever["writs"][:MAX_DEALS]:
        names[r["item_id"]] = r["name"]
        writs.append({"item": r["item_id"], "name": r["name"], "tier": r.get("sealed_tier"), "price": r.get("writ_price"),
                      "listed": r.get("listed"), "total": r.get("total"), "item_cost": r.get("item_cost"),
                      "src": r.get("item_source")})
    out["writs"] = writs
    out["writ_rewards"] = forever["writ_rewards"]
    return out


def market_tab(app, p, names):
    """The in-game Market tab: movers, best sellers and price signals (with a small price
    history each), your watchlist and alerts."""
    d = app.run_trends(p, "home")
    rows = [r for r in d["rows"] if r.get("liquid") or r["key"] in set(p["watchlist"])]
    pick = {}

    def take(rs, n):
        for r in rs[:n]:
            pick.setdefault(r["key"], r)
    take(sorted((r for r in rows if r["key"] in set(p["watchlist"])), key=lambda r: r["name"]), 100)
    take(sorted((r for r in rows if r.get("signals")), key=lambda r: -(r.get("strength") or 0)), 120)
    take(sorted((r for r in rows if (r.get("change_24h") or 0) > 0), key=lambda r: -(r.get("change_24h") or 0)), 80)
    take(sorted((r for r in rows if (r.get("change_24h") or 0) < 0), key=lambda r: r.get("change_24h") or 0), 80)
    take(sorted((r for r in rows if r.get("sold_per_day")), key=lambda r: -(r.get("sold_per_day") or 0)), 80)
    out = []
    for r in list(pick.values())[:MAX_TREND_ROWS]:
        names[r["item_id"]] = r["name"]
        row = {"key": r["key"], "item": r["item_id"], "name": r["name"], "price": r.get("price") or 0,
               "min": r.get("min_price") or 0, "qty": r.get("qty") or 0, "proven": 1 if r.get("evidence") == "sold" else 0}
        for k_in, k_out in (("change_24h", "c24"), ("change_7d", "c7"), ("sold_per_day", "spd"), ("median", "median"),
                            ("vs_median", "vsmed")):
            if r.get(k_in) is not None:
                row[k_out] = round(r[k_in], 3) if isinstance(r[k_in], float) else r[k_in]
        if r.get("spark"):
            row["spark"] = [int(x) for x in r["spark"] if x is not None]
        sigs = [{"tone": s.get("tone"), "text": s.get("text"), "strength": s.get("strength") or 0}
                for s in (r.get("signals") or [])[:3]]
        if sigs:
            row["signals"] = sigs
        out.append(row)
    return {"rows": out, "watch": list(p["watchlist"]),
            "alerts": [{"key": a["key"], "house": a["house"], "kind": a["kind"], "value": a["value"],
                        "name": a.get("name")} for a in p["alerts"]],
            "snapshots": d.get("snapshots"), "window_days": d.get("window_days")}


def farming_tab(app, p, names):
    """Creatures to farm around your level, with what the addon needs to rank them by your live
    level and your measured kill speed."""
    level = int((p.get("character") or {}).get("level") or 1)
    out = app.run_farming(p, level, below=farming.EXPORT_BELOW, above=farming.EXPORT_ABOVE, top=160)
    rows = []
    for r in out["rows"]:
        for x in r["drops"][:8]:
            names[x["item_id"]] = x["name"]
        rows.append({
            "npc": r["npc_id"], "name": r["name"], "min": r["min_level"], "max": r["max_level"],
            "map": r["map_id"], "zone": r["zone"], "value": r["value_kill"], "money": r["money"],
            "money_est": r["money_estimated"], "items": r["item_value"], "skin": r["skin_value"],
            "kills": r["kills_recorded"], "proven": r["proven_share"], "walk": r["walk_s"], "handling": r["handling_s"],
            "cap": r["kills_h_spawns"], "spawns": r["spawns"], "world": round(r["world_value"]),
            "drops": [[x["item_id"], x["rate"], round(x["value"])] for x in r["drops"][:8]],
            "waypoints": r["waypoints"], "spots": r["spots"],
        })
    return {"rows": rows, "level": level,
            "model": {"base": farming.FIGHT_BASE, "per_level": farming.FIGHT_PER_LEVEL, "step": farming.LEVEL_STEP,
                      "rest": farming.REST_SHARE, "respawn": farming.RESPAWN_SECONDS}}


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
        # each spot holds one node at a time: count it once, split by the odds of each kind
        for _x, _y, shares in gathering.spots_of(pts, geo["nodes"]):
            for oid, share in shares.items():
                if gathering.family(geo["nodes"][oid]["name"]):
                    zc[geo["nodes"][oid]["name"]] = zc.get(geo["nodes"][oid]["name"], 0) + share
        for oid in {o for o, _x, _y in pts}:
            node = geo["nodes"][oid]
            fam = gathering.family(node["name"])
            if not fam:
                continue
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
            zones[mid] = {"name": z["name"], "nodes": {k: round(v, 1) for k, v in counts.items()}}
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
    # names for the items the addon lists and searches (your game only knows names it has seen)
    names = {}
    deals = deals_tab(app, p, names)
    farm = farming_tab(app, p, names)
    market = market_tab(app, p, names)
    prices = price_table(home, MAX_PRICES)
    for iid in prices:
        if len(names) >= MAX_NAMES:
            break
        if isinstance(iid, int) and iid not in names:
            it = items.get(iid) or {}
            if it.get("name") and it.get("source") != "missing":
                names[iid] = it["name"]
    names = {k: v for k, v in names.items() if isinstance(k, int) and k > 0 and v}
    return {
        "version": DATA_VERSION, "generated": int(time.time()), "snapshot": home.ts or 0,
        "faction": p["faction"], "ruleset": config.RULESETS.get(p["ruleset"]),
        "home": index.get(houses["home"]) or "your faction's auction house",
        "character": char.get("name"), "budget": int(p["gold"] * analysis.COPPER_PER_GOLD),
        "cut": p["faction_cut"], "bw_cut": p["blackwater_cut"],
        "prices": prices, "bw": price_table(bw, 6000),
        "tasks": [_compact_task(t) for t in pick.values()],
        "shopping": [{"item": s["item_id"], "house": s["house"], "qty": s["qty"], "max": s["max_price"]}
                     for s in solo_plan["shopping"]],
        "crafts": crafts,
        "crafting": crafting_tab(app, p),
        "deals": deals, "market": market, "farming": farm,
        "settings": {k: p[k] for k in ADDON_SETTINGS},
        "names": names,
        "gather": {"families": families, "zones": zones, "colors": gathering.data()["colors"],
                   "professions": gathering.data()["professions"],
                   "unlocks": g["unlocks"]},
        "party": party, "unknown": unknown,
    }


def nav_lua(nav):
    """The route network as Lua (1-based node numbers, flat coordinate lists)."""
    conts = {}
    for c, v in (nav.get("conts") or {}).items():
        conts[c] = {
            "i0": v["i0"], "j0": v["j0"], "columns": v["columns"], "crossings": v["crossings"],
            "walls": v["walls"], "zones": v["zones"],
            "nodes": [round(x, 1) for p in v["nodes"] for x in p],
            "edges": [[(m + 1) if k % 2 == 0 else m for k, m in enumerate(e)] for e in v["edges"]],
        }
    return ("-- Written by the WoW Gold Finder app from forever-db (Shortest Path Forever: walls and zone crossings).\n"
            "WoWGoldFinderNav = " + luaparse.dumps({"cell": nav.get("cell"), "conts": conts, "maps": nav.get("maps") or {}},
                                                    compact_depth=2) + "\n")


def _terrain_lua(db):
    """(Lua for the walkable ground of the zones the map lines use, stamp, zones)."""
    from . import terrain
    zones = []
    for key, value in db.q("SELECT key, value FROM kv WHERE key LIKE 'terrain:%'"):
        z = json.loads(value) if value else None
        if z and str(key[8:]).isdigit():
            zones.append((z.get("at", 0), key[8:], z))
    zones.sort(reverse=True)
    zones = zones[:terrain.KEEP_ZONES]
    # every zone that ships with the app (zones read here since then win)
    b = terrain.bundled()
    here = {k for _at, k, _z in zones}
    zones += [(0, k, z) for k, z in (b.get("zones") or {}).items() if k not in here]
    stamp = f"b{b.get('made')}:" + ",".join(f"{k}:{z.get('at')}" for _at, k, z in sorted(zones, key=lambda t: t[1]))
    if not zones:
        return "WoWGoldFinderTerrain = nil\n", stamp, []
    data = {"q": terrain.Q, "zones": {k: {"cont": z["cont"], "bounds": z["bounds"], "rows": z["rows"], "cols": z["cols"],
                                           "data": z["data"], "links": z.get("links") or []} for _at, k, z in zones}}
    return "WoWGoldFinderTerrain = " + luaparse.dumps(data, compact_depth=3) + "\n", stamp, [k for _at, k, _z in zones]


def write_nav(db, force=False):
    """Write Nav.lua (the route network and the walkable ground of the zones you use) when
    either changed. One file WoW already loads, so new ground only needs a /reload."""
    root = wow_dir(db)
    if not root or not addon_dir(root).is_dir():
        return None
    meta = db.kv_get("foreverdb_meta") or {}
    ground, ground_stamp, zones = _terrain_lua(db)
    stamp = f"{meta.get('fetched_at')}|{ground_stamp}"
    st = db.kv_get("addon") or {}
    dest = addon_dir(root) / NAV_FILE
    if not force and dest.exists() and st.get("nav_for") == stamp:
        return None
    nav = db.kv_get("nav")
    if not nav and not zones:
        return None
    text = ((nav_lua(nav) if nav else "WoWGoldFinderNav = nil\n")
            + "-- Walkable ground (read from the game's terrain) for the zones you use:\n" + ground)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(dest)
    st = db.kv_get("addon") or {}
    st.update(nav_for=stamp, nav_bytes=len(text.encode()), terrain_zones=zones)
    db.kv_set("addon", st)
    return len(text)


def write_terrain(db, force=False):
    return write_nav(db, force)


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
    try:
        write_nav(app.db)
    except OSError:
        pass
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
        # a blank snapshot (the game returned nothing while reloading: no professions, no bags,
        # no money) says nothing about your gold or materials: keep what we have
        blank = not c.get("profs") and not c.get("bags") and not c.get("money")
        if st.get("sync_gold", True) and isinstance(c.get("money"), (int, float)) and newer and not blank:
            changes["gold"] = round(c["money"] / analysis.COPPER_PER_GOLD, 2)
        mats = {}
        for bucket in ("bags", "bank"):
            for iid, n in (c.get(bucket) or {}).items():
                if isinstance(iid, int) and isinstance(n, int) and n > 0:
                    mats[str(iid)] = mats.get(str(iid), 0) + n
        if (mats or c.get("bags") is not None) and not blank:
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
    # settings changed in game (newer than the last ones applied: the web app's changes stay)
    sets = saved.get("appSettings")
    if isinstance(sets, dict) and isinstance(sets.get("ts"), int) and sets["ts"] > st.get("settings_ts", 0):
        new = {k: sets[k] for k in ADDON_SETTINGS if k in sets and isinstance(sets[k], (int, float, str, bool))}
        if new:
            app.save_profile(user, new)  # validated and clamped like every profile change
            summary["settings"] = sorted(new)
        st["settings_ts"] = sets["ts"]
    tw = dict(saved.get("terrainWanted") or {}) if isinstance(saved.get("terrainWanted"), dict) else {}
    # zones with a quest on (its line needs the ground) and where you are now
    for q in (saved.get("quests") or {}).values() if isinstance(saved.get("quests"), dict) else ():
        mp = (q.get("task") or {}).get("map") if isinstance(q, dict) and isinstance(q.get("task"), dict) else None
        if isinstance(mp, int):
            tw[mp] = max(tw.get(mp, 0), int(q.get("accepted") or 0) or mtime)
    if isinstance(c, dict) and isinstance(c.get("zone"), dict) and isinstance(c["zone"].get("map"), int):
        tw[c["zone"]["map"]] = max(tw.get(c["zone"]["map"], 0), int(c.get("seen") or mtime))
    if tw:
        have = app.db.kv_get("terrain_wanted") or {}
        new = {str(k): int(v) for k, v in tw.items() if isinstance(k, int) and isinstance(v, (int, float))}
        fresh = [k for k, v in new.items() if v > have.get(k, 0)]
        if fresh:
            have.update(new)
            app.db.kv_set("terrain_wanted", dict(sorted(have.items(), key=lambda kv: -kv[1])[:30]))
            missing = [k for k in fresh if not app.db.kv_get(f"terrain:{k}")]
            if missing:
                summary["terrain"] = missing
    mined = saved.get("mined")
    if isinstance(mined, list) and mined:
        rows = []
        for r in mined[-3000:]:
            if isinstance(r, list) and len(r) >= 5 and all(isinstance(v, (int, float)) for v in r[:5]):
                rows.append((int(r[0]), int(r[1]), int(r[2]), int(r[3]), int(r[4])))
        if rows:
            app.db.many("INSERT OR IGNORE INTO node_seen VALUES (?,?,?,?,?)", rows)
            summary["mined"] = len(rows)
    visits = saved.get("visits")
    if isinstance(visits, list) and visits:
        rows = [(int(v[0]), int(v[1]), int(v[2]), 1 if v[3] else 0, int(v[4])) for v in visits[-3000:]
                if isinstance(v, list) and len(v) >= 5 and all(isinstance(x, (int, float)) for x in v[:5])]
        if rows:
            app.db.many("INSERT OR IGNORE INTO stop_visits VALUES (?,?,?,?,?)", rows)
            summary["visits"] = len(rows)
    cs = saved.get("combat")
    if isinstance(cs, dict) and isinstance(cs.get("kills"), int) and cs["kills"] > 0:
        def num(k, lo, hi):
            v = cs.get(k)
            return min(hi, max(lo, float(v))) if isinstance(v, (int, float)) else None
        app.db.kv_set("combat_stats", {"ratio": num("ratio", 0.2, 5), "downtime": num("downtime", 0, 120),
                                       "kills": min(cs["kills"], 1_000_000), "ts": int(cs.get("ts") or mtime)})
        summary["combat"] = cs["kills"]
    ops = saved.get("watchOps")
    if isinstance(ops, list):
        last = st.get("watch_ts", 0)
        fresh = sorted((o for o in ops if isinstance(o, dict) and isinstance(o.get("ts"), int) and o["ts"] > last
                        and isinstance(o.get("key"), str)), key=lambda o: o["ts"])
        if fresh:
            watch = list(app.profile(user)["watchlist"])
            for o in fresh:
                k = o["key"][:64]
                if o.get("on") and k not in watch:
                    watch.append(k)
                elif not o.get("on") and k in watch:
                    watch.remove(k)
            app.save_profile(user, {"watchlist": watch})
            st["watch_ts"] = fresh[-1]["ts"]
            summary["watch"] = len(fresh)
    results = saved.get("results") or []
    if isinstance(results, list) and results:
        old = app.db.kv_get("quest_results") or []
        known = {(r.get("task"), r.get("finished")) for r in old}
        new = [r for r in results if isinstance(r, dict) and (r.get("task"), r.get("finished")) not in known]
        app.db.kv_set("quest_results", (old + new)[-300:])
        summary["results"] = len(new)
    chars = saved.get("chars") or {}
    st = dict(app.db.kv_get("addon") or {}, settings_ts=st.get("settings_ts", 0), watch_ts=st.get("watch_ts", 0))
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

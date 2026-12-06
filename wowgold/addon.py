"""The in-game addon (addon/WoWGoldFinder): install it, feed it data, read what it saves.

Addons can't use the internet, so the app and the addon talk through files, like
TradeSkillMaster's desktop app does:
  app -> game:  Interface/AddOns/WoWGoldFinder/Data.lua, rewritten after every new auction
                snapshot. WoW reads it when you log in or type /reload.
  game -> app:  WTF/Account/<account>/SavedVariables/WoWGoldFinder.lua, which WoW writes when
                you log out or /reload: your skills, zone, gold, bag and bank materials, party,
                names of items the app doesn't know, and how your quests went.
"""
import collections
import functools
import hashlib
import json
import math
import os
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

from . import (analysis, auctions, bestiary, charts, config, farming, foreverdb, gathering, learned, luaparse, papertrade,
               planner, questtime, staticdata, tracker, travel, trends, updater)

NAME = "WoWGoldFinder"
SOURCE = config.ROOT / "addon" / NAME
DATA_FILE = "Data.lua"
NAV_FILE = "Nav.lua"
BESTIARY_FILE = "Bestiary.lua"
CHART_DAYS = 7        # hourly prices the addon gets (charts.game_windows); its numbers use the same days
CHART_FORMAT = 2      # Data.lua's chart strings: the series in fields 7-9 (Chart.lua checks charts.fmt)
BOOK_LEVELS = 12      # listings shown per auction house
SAVED_FILE = f"{NAME}.lua"
DATA_VERSION = 1
CRAFT_LOOKAHEAD = 50  # recipes up to this many points above your skill show as "coming up"
# GetItemInfo's quality and bind type numbers
ADDON_QUALITY = {0: "POOR", 1: "COMMON", 2: "UNCOMMON", 3: "RARE", 4: "EPIC", 5: "LEGENDARY", 6: "ARTIFACT"}
ADDON_BINDING = {1: "ON_ACQUIRE", 2: "ON_EQUIP", 3: "ON_USE", 4: "QUEST"}
# app settings the addon can change: the tabs' own controls (each tab filters by them at once)
# and the Settings tab's Advanced page. The app picks changes up from the saved variables.
ADDON_SETTINGS = ("crafting_min_profit", "crafting_min_roi", "deals_min_profit", "deals_min_roi",
                  "plan_min_profit", "plan_min_roi", "max_crafts", "own_value", "use_known_recipes",
                  "gathering_competition", "farming_competition", "enemies_competition", "kill_rate",
                  # the Advanced page
                  "faction_cut", "blackwater_cut", "deposit_faction", "deposit_blackwater", "post_hours", "history_days",
                  "track_other_faction")
UNDER_MINIMUM_ROWS = 40  # deals under your minimums sent per section (after the ones over them)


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
    return _usable(found + _search(Path.home()))


def _search(home):
    """Where WoW: Forever may be: Battle.net's own install records (product.db,
    Battle.net.config), the registry and the usual folders on Windows; Wine, Proton, Lutris and
    Bottles prefixes under your home folder elsewhere (each prefix's own Battle.net records too)."""
    from . import battlenet
    found = []
    if sys.platform == "win32":
        found += _registry_dirs()
        found += battlenet.install_dirs()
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
            found += battlenet.install_dirs(drive_c=pre)
            found += _forever_dirs(pre)
    return found


def _usable(found):
    """The folders that exist and look like WoW, each once, in order."""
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
        raise ValueError("WoW: Forever wasn't found. Enter its _forever_ folder in Settings.")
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
        if f.is_file() and f.name not in (DATA_FILE, NAV_FILE, BESTIARY_FILE):
            shutil.copy2(f, dest / f.name)
    for name in (NAV_FILE, BESTIARY_FILE):  # app-written files: only the stub, the first time
        if not (dest / name).exists() and (Path(source) / name).exists():
            shutil.copy2(Path(source) / name, dest / name)
    if not (dest / DATA_FILE).exists():
        shutil.copy2(Path(source) / DATA_FILE, dest / DATA_FILE)
    return first


def follow_app(db, now=None):
    """Keep the addon in WoW at this app's version, however the app was updated (the in-app
    updater, the installer, git pull, a new folder): when the addon in WoW is older, install
    the one that came with the app. Never puts an older addon over a newer one, and never one
    that doesn't match the running app (new files on disk under an app that hasn't restarted).
    -> the update result (also kept in kv 'update_result'), or None if nothing was needed."""
    root = wow_dir(db)
    have = installed_version(root) if root else None
    ours = bundled_version()
    if not have or ours != updater.VERSION or not updater.newer(ours, have):
        return None
    added = sorted(updater.addon_files(SOURCE.parent) - updater.addon_files(addon_dir(root).parent))
    install_files(root)
    prev = db.kv_get("update_result") or {}
    same = prev.get("to") == ours  # the updater got this far already (its addon copy failed)
    res = {"from": prev.get("from") if same else have, "to": ours,
           "ts": prev.get("ts") if same else int(now or time.time()),
           "addon": "restart" if added else "reload", "addon_new_files": added,
           "notes": prev.get("notes") if same else None}
    db.kv_set("update_result", res)
    return res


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
           # expected profit to the copper, as the app's API and web show it (planner.annotate)
           "ev": planner.copper(t["expected"]), "ev24": planner.copper(t["profit_24h"]), "dep": int(t.get("dep") or 0),
           # gathering: the session alone (the addon adds the way there from where you are now)
           "play": round(t["play_minutes"] - (t.get("trip_minutes") or 0 if t["kind"] == "gather" else 0), 2),
           "sell_h": round(t["hours_to_sell_est"], 4), "fill": round(t["fill"], 4),
           "verified": bool(t["verified"]), "steps": steps, "gear": bool(t.get("gear")),
           "neff": round(t.get("n_eff") or 0, 1),
           "st": round(t["sell_through"], 2) if t.get("sell_through") is not None else None,
           "cal": t.get("calibration"),
           "keys": sorted({f"{h}:{k}" for h, k in t["buy"] + t["sell"]}),
           # for scaling a task to the gold you have, in game (planner._scale = Core.lua ns.ScaleTask)
           "units": t["units"]}
    if t.get("scalable"):
        out["scal"] = True
    d = t.get("demand")
    if d:
        # the planner's own numbers (fill and rate to the 4 places Data.lua keeps: ns.ScaleTask gets its results)
        out["dm"] = {"units": d["units"], "ahead": d["ahead"], "rate": d["rate"], "phi": d["phi"],
                     "net": d["net_unit"], "dl": d["dep_loss"]}
    if t["kind"] == "cross":
        out["trip"] = t.get("trip_minutes")  # one Blackwater trip carries every Cross-AH task of a plan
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


def lookahead(p):
    """The profile with every skill CRAFT_LOOKAHEAD points higher (any recipe, known or not): what
    crafting would offer a little later. The in-game Crafting tab and the app's "Coming up" use it.
    The crafts on the way stay the ones you can make now (steps_as), so a craft you can make now
    costs the same here as on the Crafting tab."""
    return dict(p, use_known_recipes=False,
                professions=[{"id": x["id"], "skill": x["skill"] + CRAFT_LOOKAHEAD} for x in p["professions"]],
                steps_as={"professions": p["professions"], "use_known_recipes": p.get("use_known_recipes")})


MAX_CRAFTS_CHOICES = (1, 3, 5, 10, 20, 50, 100)  # Max crafts on the tabs (Settings.lua SPECS.max_crafts, app.js)
OWN_CHOICES = ("market", "free")                  # Own materials: Market price, Free
# what changes with Max crafts and Own materials: a variant of a crafting row holds these (ev, ev24:
# the expected profit the app's Crafting tab shows and judges its minimums on at that setting, D1;
# units, scal, dm: how its quest scales to what's left, as the Plan's)
VARIANT_KEYS = ("title", "crafts", "each", "per", "pu", "total", "roi", "rpd", "days", "depo", "limit", "cost",
                "profit", "ev", "ev24", "dep", "play", "sell_h", "fill", "st", "neff", "cal", "keys", "steps", "reagents",
                "units", "scal", "dm")


def variant_key(max_crafts, own_value):
    """A crafting row's variant, as Crafting.lua names it: "20m" (Max crafts 20, Own materials: market)."""
    return f"{max_crafts}{'f' if own_value == 'free' else 'm'}"


def _craft_row(r, t, thresholds, prof_ids, have):
    """One row of the in-game Crafting tab: the quest it becomes, the app's columns and details."""
    c = _compact_task(t)
    th = thresholds.get(r["recipe_id"]) or (None, None, None)
    c.update(recipe=r["recipe"], prof=r.get("profession"), pid=prof_ids.get(r.get("profession")),
             skill=r.get("required_skill") or 1, each=int(r["profit"]), crafts=int(r["crafts"]),
             per=int(r["cost"]), to=r["sell_to"], limit=r.get("limited_by"),
             pu=round(r["cost"] / (r["out_qty"] or 1)))  # a craft's materials, and per item made (the item view's)
    if not r.get("skill_exact"):
        c["skx"] = True  # the skill is an estimate ("~")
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
    # the app's columns and details: output, category, return, time to sell, deposit risk,
    # what's listed, buyers paid, raw value of the materials, station, cooldown, BoP
    for k_in, k_out in (("out_qty", "out"), ("category", "cat"), ("roi", "roi"), ("return_per_day", "rpd"),
                        ("total_profit", "total"), ("days_to_sell", "days"), ("deposit", "depo"), ("listed", "listed"),
                        ("sold_price", "paid"), ("hist_value", "hist"), ("raw_value", "raw"), ("vs_raw", "vsraw"),
                        ("station", "station"), ("cooldown_h", "cd"), ("cooldown_group", "cdg")):
        v = r.get(k_in)
        if v is not None and v != "":
            c[k_out] = round(v, 3) if isinstance(v, float) else v
    if r.get("bop"):
        c["bop"] = True
    teach = r.get("teach_item")
    if teach:
        c["learn"] = {"item": teach["item_id"], "price": teach.get("price") or 0}
        if teach.get("where"):
            c["learn"]["where"] = teach["where"]  # where the recipe item comes from
    if r.get("learn"):
        c["how"] = r["learn"]  # "From a trainer at 125", "Not on Forever"...

    def source(g):
        src = g.get("source") or ""
        if g.get("seen"):
            src += ", seen in game"
        if g.get("own_used") and src != "Own":
            src = f"{g['own_used']} yours + {src}"  # yours first, the rest bought
        return src
    # [item, per craft, unit cost (the batch's average), where from, gatherable, you have, yours used]
    c["reagents"] = [[g["item_id"], g["qty"], g.get("unit_cost") or 0, source(g), 1 if g.get("gatherable") else 0,
                      g.get("owned") or 0, g.get("own_used") or 0] for g in r["reagents"]]
    return c


def crafting_tab(app, p):
    """Profitable crafts for the in-game Crafting tab: everything you can craft now and what
    unlocks in the next CRAFT_LOOKAHEAD points (the addon filters by your live skill), each as
    a quest the addon can start, with the skill-up colours of the recipe. The crafts under your
    minimum profit and return come too (the tab applies your minimums itself), and each craft is
    worked out by the app at every Max crafts choice and both Own materials: "v" (variant key ->
    index into "vs"; 0: not profitable there), so changing them in game shows the app's own numbers
    at once (Crafting.lua ns.CraftAdjust only picks one). The row itself is the variant at your
    settings."""
    if not p["professions"]:
        return []
    p = config.for_tab(p, "crafting")
    look = dict(lookahead(p), min_profit_gold=0, min_roi=0)
    markets = {"home": app.market(p, "home"), "blackwater": app.market(p, "blackwater")}
    cal = planner.calibration(quest_stats(app.db))
    thresholds, _meta = app.recipe_data(p["faction"])
    prof_ids = {x["name"]: x["id"] for x in app.professions_by_id().values()}
    have = {x["id"]: x["skill"] for x in p["professions"]}
    now = time.time()
    built = {}  # variant key -> {recipe: row}
    for mx in sorted(set(MAX_CRAFTS_CHOICES) | {p["max_crafts"]}):
        for own in OWN_CHOICES:
            rows, _meta = app.run_crafting(dict(look, max_crafts=mx, own_value=own))
            tasks = {t["id"]: t for t in planner.tasks_from({"crafting": rows}, markets, now)}
            planner.calibrate(list(tasks.values()), cal)
            built[variant_key(mx, own)] = {r["recipe_id"]: _craft_row(r, tasks[f"craft:{r['recipe_id']}"], thresholds,
                                                                     prof_ids, have)
                                           for r in rows if f"craft:{r['recipe_id']}" in tasks}
    mine = variant_key(p["max_crafts"], p["own_value"])
    order, seen = [], set()  # the app's order at your settings, then the ones profitable only at others
    for got in [built[mine], *built.values()]:
        for rid in got:
            if rid not in seen:
                seen.add(rid)
                order.append(rid)
    out = []
    for rid in order:
        vs, index = [], {}
        for k, got in built.items():
            row = got.get(rid)
            v = {f: row[f] for f in VARIANT_KEYS if f in row} if row else None
            if v is not None and v not in vs:
                vs.append(v)
            index[k] = vs.index(v) + 1 if v is not None else 0
        base = built[mine].get(rid) or next(got[rid] for got in built.values() if rid in got)
        out.append(dict(base, v=index, vs=vs))
    return out


def crafting_meta(app, p):
    """The line over the app's Crafting list: how many recipes you have, why some were left out,
    and the best craft under your minimums."""
    if not p["professions"]:
        return None
    _rows, meta = app.run_crafting(config.for_tab(p, "crafting"))
    b = meta.get("best_below_minimum") or {}
    return {"craftable": meta.get("craftable") or 0, "skipped": dict(meta.get("skipped") or {}),
            "best": {"recipe": b.get("recipe"), "total": b.get("total_profit")} if b else None,
            "pending": len(meta.get("professions_pending") or []),
            # Known recipes only needs a list of them (analysis.craftable_recipes): none read, skill decides
            "known_list": bool((p.get("character") or {}).get("known_recipes"))}


def _deal(t, r, names):
    """A deal for the in-game Deals tab: the quest it becomes plus what the row shows."""
    c = _compact_task(t)
    c["name"] = r.get("name")
    names[r["item_id"]] = r.get("name")
    for k_in, k_out in (("units", "units"), ("buy_up_to", "buy"), ("sell_price", "sell"), ("roi", "roi"),
                        ("sold_per_day", "spd"), ("days_to_sell", "days"), ("vendor_price", "vendor"),
                        ("de_value", "de"), ("gone_rate", "gone"), ("return_per_day", "rpd"),
                        ("price_source", "src"), ("sales_seen", "seen"), ("exposure_h", "exph"),
                        ("sold_price", "paid"), ("market_share", "share"), ("item_level", "ilvl"),
                        ("item_class", "cls"), ("min_price", "cheapest")):
        v = r.get(k_in)
        if v is not None:
            c[k_out] = round(v, 4) if isinstance(v, float) else v
    if r.get("outcomes"):  # disenchanting: what it turns into
        c["out"] = [[o["item_id"], o["chance"], o["qty"], o["price"]] for o in r["outcomes"]]
        for o in r["outcomes"]:
            names[o["item_id"]] = o.get("name")
    return c


def with_under(over, under, cap=UNDER_MINIMUM_ROWS):
    """The rows over your minimums, then up to `cap` of the rows only a zero minimum lets in
    (most expected profit first): the in-game tab hides or shows those by your minimums at once."""
    ident = lambda r: (r.get("direction"), r.get("key"), r.get("item_id"))  # noqa: E731
    have = {ident(r) for r in over}
    extra = sorted((r for r in under if ident(r) not in have), key=lambda r: -(r.get("expected", r.get("profit")) or 0))
    return list(over) + extra[:cap]


def deals_tab(app, p, names):
    """Flips, vendor flips, Cross-AH and disenchanting as quests, plus crates and writs, the
    same rows the app's tabs show. Each section also carries up to UNDER_MINIMUM_ROWS deals
    under your minimums (after the others), so the in-game Min profit and Min return filter
    both ways at once."""
    p = config.for_tab(p, "deals")
    p0 = dict(p, min_profit_gold=0, min_roi=0)
    lowest = not (p["min_profit_gold"] or p["min_roi"])  # already every deal: nothing more to add

    def both(run):
        over = run(p)
        return over if lowest else with_under(over, run(p0))

    def convert(results, rows):
        # the same tasks as the Plan's (the real Blackwater trip, your quest record)
        tasks = app.deal_tasks(p, results).values()
        by_key = {(t["kind"], t.get("house"), t["key"]): t for t in tasks}
        out = []
        for kind, house, r in rows:
            t = by_key.get((kind, house, r["key"]))
            if t:
                c = _deal(t, r, names)
                if r.get("expected") is not None:  # the row's own expected profit (D1), as the app shows it
                    c["ev"], c["ev24"] = r["expected"], r.get("profit_24h", c["ev24"])
                out.append(c)
        return out

    out = {}
    flips = {h: both(lambda q, h=h: app.run_flips(q, h)) for h in ("home", "blackwater")}
    out["flips"] = convert({"flips": flips}, [("flip", h, r) for h in flips for r in flips[h]])
    vendor = {h: both(lambda q, h=h: app.run_vendor(q, h)) for h in ("home", "blackwater")}
    out["vendor"] = convert({"vendor": vendor}, [("vendor", h, r) for h in vendor for r in vendor[h]])
    cross = both(app.run_arbitrage)
    out["cross"] = convert({"arbitrage": cross},
                           [("cross", "blackwater" if r["direction"] == "blackwater_to_home" else "home", r) for r in cross])
    forever = app.run_forever(p)
    de = forever["disenchant"] if lowest else with_under(forever["disenchant"], app.run_forever(p0)["disenchant"])
    out["disenchant"] = convert({"disenchant": de}, [("disenchant", "home", r) for r in de])
    out["enchanter"] = bool(forever["has_enchanting"])
    crates = []
    for r in forever["crates"]:
        b = r.get("best") or {}
        names[r["item_id"]] = r["name"]
        if b.get("item_id"):
            names[b["item_id"]] = b.get("name")
        for o in r.get("bundles") or []:
            names[o["item_id"]] = o.get("name")
        crates.append({"item": r["item_id"], "name": r["name"], "tier": r.get("tier"), "favor": r.get("favor"),
                       "silver": r.get("silver"), "crate": r.get("crate_price"), "listed": r.get("crate_listed"),
                       "per": r.get("per_favor"), "per_own": r.get("per_favor_own"), "kind": r.get("kind"),
                       "best": {"item": b.get("item_id"), "qty": b.get("qty"), "cost": b.get("cost"),
                                "src": b.get("source")} if b else None,
                       "bundles": [[o["item_id"], o["qty"], o.get("unit_cost") or 0, o.get("source") or ""]
                                   for o in r.get("bundles") or []]})
    out["crates"] = crates
    out["favor_buys"] = [{"what": f["what"], "favor": str(f["favor"])} for f in forever["favor_buys"]]
    writs = []
    for r in forever["writs"]:
        names[r["item_id"]] = r["name"]
        tgt = r.get("target") or {}
        if tgt.get("item_id"):
            names[tgt["item_id"]] = tgt.get("name")
        writs.append({"item": r["item_id"], "name": r["name"], "tier": r.get("sealed_tier"), "price": r.get("writ_price"),
                      "listed": r.get("listed"), "total": r.get("total"), "item_cost": r.get("item_cost"),
                      "src": r.get("item_source"), "target": tgt.get("item_id")})
    out["writs"] = writs
    out["writ_rewards"] = forever["writ_rewards"]
    # buy from an NPC vendor, sell on the auction house (proven sales, everyday goods)
    vb = []
    for h in ("home", "blackwater"):
        for r in both(lambda q, h=h: app.run_vendor_buy(q, h)):
            names[r["item_id"]] = r.get("name")
            vb.append({"item": r["item_id"], "name": r.get("name"), "house": h, "units": r["units"],
                       "vendor": r["vendor_price"], "sell": r["sell_price"], "cost": r["cost"], "profit": r["profit"],
                       "ev": r["expected"], "st": r.get("sell_through"),
                       "spd": round(r.get("sold_per_day") or 0, 1), "days": r.get("days_to_sell"),
                       "n": r.get("vendor_count"),
                       "at": [[v["name"], v.get("zone") or "", v.get("map_id") or 0, round(v.get("x") or 0), round(v.get("y") or 0)]
                              for v in r.get("vendors") or []]})
    out["vendor_buy"] = sorted(vb, key=lambda r: -r["ev"])
    return out


def _tz():
    """This PC's time zone in minutes, like JavaScript's getTimezoneOffset (the game shows the
    PC's local time)."""
    return -int(time.localtime().tm_gmtoff // 60)


MARKET_SHOWN = 60  # rows a Market list shows (Market.lua MAX_ROWS): each ranked list's best this many are sent


def _market_rows(d, p, names, thin=False):
    """Rows for the in-game Market tab from the app's Trends data: every row any of its lists can
    show. The ranked lists (gainers, losers, best sellers, most listed, signals of any or each kind)
    show their best MARKET_SHOWN, with or without the items that don't trade regularly; and your
    whole watchlist. thin: the items that don't trade regularly but moved
    or have a signal come too, flagged. (Every item also has its prices, name and chart.)"""
    watch = set(p["watchlist"])
    liquid = [r for r in d["rows"] if r.get("liquid") or r["key"] in watch]
    extra = [dict(r, thin=True) for r in d["rows"] if thin and not r.get("liquid") and r["key"] not in watch
             and (r.get("signals") or r.get("change_24h"))]
    pick = {}

    def take(rs, n=None):
        for r in rs[:n]:
            pick.setdefault(r["key"], r)
    for pool in (liquid, liquid + extra):
        take(sorted((r for r in pool if r["key"] in watch), key=lambda r: r["name"]))
        # (the signal list: by its first signal's strength, all kinds or one kind at a time)
        signalled = sorted((r for r in pool if r.get("signals")), key=lambda r: -(r["signals"][0].get("strength") or 0))
        take(signalled, MARKET_SHOWN)
        for kind in sorted({sg.get("type") or "" for r in signalled for sg in r["signals"]}):
            take([r for r in signalled if any((sg.get("type") or "") == kind for sg in r["signals"])], MARKET_SHOWN)
        take(sorted((r for r in pool if (r.get("change_24h") or 0) > 0 and r.get("sold_24h")),
                    key=lambda r: -(r.get("change_24h") or 0)), MARKET_SHOWN)
        take(sorted((r for r in pool if (r.get("change_24h") or 0) < 0), key=lambda r: r.get("change_24h") or 0),
             MARKET_SHOWN)
        take(sorted((r for r in pool if r.get("sold_per_day")), key=lambda r: -(r.get("sold_per_day") or 0)),
             MARKET_SHOWN)
        take(sorted((r for r in pool if r.get("qty")), key=lambda r: -(r.get("qty") or 0)), MARKET_SHOWN)
    picked = list(pick.values())
    out = []
    for r in picked:
        names[r["item_id"]] = r["name"]
        row = {"key": r["key"], "item": r["item_id"], "name": r["name"], "price": r.get("price") or 0,
               "min": r.get("min_price") or 0, "qty": r.get("qty") or 0, "proven": 1 if r.get("evidence") == "sold" else 0}
        if r.get("sold_24h"):
            row["s24"] = 1  # sold in the last 24 hours (Gainers need it)
        if r.get("thin"):
            row["thin"] = 1
        for k_in, k_out in (("change_24h", "c24"), ("change_7d", "c7"), ("sold_per_day", "spd"), ("median", "median"),
                            ("vs_median", "vsmed"), ("rsi", "rsi"), ("sold_price", "paid")):
            if r.get(k_in) is not None:
                row[k_out] = round(r[k_in], 3) if isinstance(r[k_in], float) else r[k_in]
        if r.get("spark"):
            row["spark"] = [int(x) for x in r["spark"] if x is not None]
        sigs = []
        for sg in r.get("signals") or []:
            x = {"tone": sg.get("tone"), "text": sg.get("text"), "strength": sg.get("strength") or 0, "type": sg.get("type")}
            # the opportunity: buy N for X, relist at Y -> +profit (dips and ranges)
            for k_in, k_out in (("units", "units"), ("cost", "cost"), ("target", "target"), ("sell_near", "sell_near"),
                                ("buy_below", "buy_below"), ("profit", "profit"), ("verified", "verified")):
                if sg.get(k_in) is not None:
                    x[k_out] = round(sg[k_in]) if isinstance(sg[k_in], float) else sg[k_in]
            sigs.append(x)
        if sigs:
            row["signals"] = sigs
        out.append(row)
    return out


def market_tab(app, p, names, user="local"):
    """The in-game Market tab: movers, best sellers, the most listed and price signals (with a
    small price history each) at your faction's house and Blackwater, the time-of-day profile
    and the signals' track record, your watchlist, your alerts (with whether the app saw them
    trigger) and the alerts that went off."""
    tz = _tz()
    d = app.run_trends(p, "home", tz)
    out = _market_rows(d, p, names, thin=True)
    bw = app.run_trends(p, "blackwater", tz)
    bw_rows = _market_rows(bw, p, names)
    prof = d.get("profile")
    events = [{"id": r["id"], "ts": r["ts"], "key": r["item_key"], "text": r["text"], "seen": r["seen"]}
              for r in app.db.q("SELECT id, ts, item_key, text, seen FROM alert_events WHERE user=? "
                                "ORDER BY id DESC", (user,))]
    return {"rows": out, "bw_rows": bw_rows, "watch": list(p["watchlist"]),
            "profile": {"hours": [None if x is None else round(x * 1000) for x in prof["hours"]],
                        "meaningful": bool(prof["meaningful"]), "items": prof.get("items")} if prof else None,
            "track": {k: {"n": v.get("n"), "hits": v.get("hits"), "median": v.get("median_move"), "tone": v.get("tone")}
                      for k, v in (d.get("track_record") or {}).items()},
            "liquid": d.get("liquid"), "first_ts": d.get("first_ts"), "bw_snapshots": bw.get("snapshots"),
            "alerts": [{"id": a["id"], "key": a["key"], "house": a["house"], "kind": a["kind"], "value": a["value"],
                        "name": a.get("name"), "hit": bool(app.db.kv_get(f"alert_state:{user}:{a['id']}", False))}
                       for a in p["alerts"]],
            "events": events,
            "snapshots": d.get("snapshots"), "window_days": d.get("window_days")}


def est_lua(est):
    """A creature's estimate basis (bestiary.estimate's) as the addon reads it (ns.BasisTip): {kind,
    names, kills} or None."""
    if not est:
        return None
    out = {"kind": est["kind"]}
    if est["kind"] == "similar":
        out.update(names=list(est.get("names") or ()), kills=est.get("kills") or 0)
    return out


def gold_rows(rows, level, top=farming.GOLD_TOP):
    """The Gold list rows to send the addon: at your level and up to 3 more (your live level can move
    on before the next export), for the level band (the web's: LEVEL_BELOW to LEVEL_ABOVE) and the
    "easy" one (EASY_BELOW to EASY_ABOVE below you), each band's best `top` as the app ranks them
    (bestiary.rank_key: the verified first, then by gold), so the game's Gold list at your level is
    the web's: the same rows in the same order (the addon caps it at `top` after the same sort).
    rows: gold_farm's over EXPORT_BELOW to EXPORT_ABOVE, every one, in rank order."""
    keep = set()
    for lv in range(level, level + farming.EXPORT_LEVELS):
        for lo, hi in ((lv - farming.LEVEL_BELOW, lv + farming.LEVEL_ABOVE), (lv - farming.EASY_BELOW, lv - farming.EASY_ABOVE)):
            band = [r["npc_id"] for r in rows if lo <= (r["max_level"] or r["min_level"] or 0) <= hi]
            keep.update(band[:top])
    return [r for r in rows if r["npc_id"] in keep]


def farming_tab(app, p, names):
    """Creatures to farm around your level, with what the addon needs to rank them by your live
    level and your measured kill speed (gold_rows: the web's Gold list at your level, and the rows
    a few levels on)."""
    level = app.xp_state(p)["level"]  # your live level (the addon's), not level 1 without an import
    out = app.run_farming(p, level, below=farming.EXPORT_BELOW, above=farming.EXPORT_ABOVE, top=None)
    rows = []
    for r in gold_rows(out["rows"], level):
        for x in r["drops"]:
            names[x["item_id"]] = x["name"]
        rows.append({
            "npc": r["npc_id"], "name": r["name"], "min": r["min_level"], "max": r["max_level"],
            "map": r["map_id"], "zone": r["zone"], "value": r["value_kill"], "money": r["money"],
            "money_est": r["money_estimated"], "money_how": r["money_how"], "money_kills": r["money_kills"],
            "items": r["item_value"], "skin": r["skin_value"],
            "kills": r["kills_recorded"], "yours": r["kills_yours"], "proven": r["proven_share"], "walk": r["walk_s"],
            # (how much of its value WoW: Forever's data verifies: its tag and its place, ns.RowVerified; how
            # its assumptions were made: ns.BasisTip)
            "share": r["verified_share"], "est": est_lua(r.get("est")),
            # (the app's kills and gold an hour at your level: the addon's own at the same level, kill speed
            # and competition, so the two lists order alike to the copper)
            "kills_h": r["kills_h"], "gold_h": r["gold_h"],
            "handling": r["handling_s"], "cap": r["kills_h_spawns"], "spawns": r["spawns"], "world": round(r["world_value"]),
            # (a drop: item, its chance a kill, copper a kill)
            "drops": [[x["item_id"], x["chance"], round(x["value"])] for x in r["drops"]],
            "waypoints": r["waypoints"], "spots": r["spots"], "mail": _mail(r.get("mailbox")),
        })
    # the app's XP loops (spawn spots grouped and put in walking order) for the creatures giving
    # the most XP at your level, so an XP quest's line follows the same route as in the app
    xp_routes = {}
    for r in app.run_xp(p, level, top=bestiary.XP_TOP)["rows"]:
        if r.get("waypoints"):
            xp_routes[r["npc_id"]] = {"map": r["map_id"], "waypoints": [list(w) for w in r["waypoints"]]}
    # (rows: the verified creatures first, then the assumptions, each by gold an hour: bestiary.rank_key;
    # model: the kill-time model, the rules that verify a number (one constant each, the addon's twins
    # use them), the Gold list's length and the kill speed the app's numbers were worked out at)
    combat = app.db.kv_get("combat_stats")
    measured = combat if combat and (combat.get("kills") or 0) >= farming.MEASURED_KILLS else None
    return {"rows": rows, "level": level, "xp_routes": xp_routes,
            "model": dict({"base": farming.FIGHT_BASE, "per_level": farming.FIGHT_PER_LEVEL, "step": farming.LEVEL_STEP,
                           "rest": farming.REST_SHARE, "respawn": farming.RESPAWN_SECONDS,
                           "measured_walk": farming.MEASURED_WALK_S, "top": farming.GOLD_TOP,
                           "combat": {k: measured.get(k) for k in ("ratio", "downtime", "kills")} if measured else None},
                          **verify_model())}


def verify_model():
    """The rules that verify a number, one constant each (bestiary's), for the addon's twins
    (ns.DropVerified, ns.RowVerified, ns.MoneyVerified): Data.lua's farming.model and Bestiary.lua's."""
    return {"verified_drops": bestiary.VERIFIED_DROPS, "verified_share": bestiary.VERIFIED_SHARE,
            "money_kills": bestiary.MONEY_VERIFIED_KILLS, "no_coin_kills": bestiary.NO_COIN_KILLS}


def _mail(mb):
    """The nearest mailbox to a loop for the addon: [map, x, y, yards] (or None)."""
    return [mb["map_id"], mb["x"], mb["y"], mb["yards"]] if mb else None


_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def b36(n):
    """Whole numbers in base 36 (Lua: tonumber(s, 36)): the chart strings stay small."""
    n = int(round(n or 0))
    if n < 0:
        return "-" + b36(-n)
    out = ""
    while True:
        n, r = divmod(n, 36)
        out = _B36[r] + out
        if not n:
            return out


def _house_stats(pts):
    """The item drawer's numbers for one house: median, high, low, trend a day, RSI,
    volatility, 24h and 7-day change (None where there's too little history)."""
    st = trends.analyze(pts) if pts else None
    if not st:
        return None
    return [round(st[k], 4) if isinstance(st.get(k), float) else st.get(k)
            for k in ("median", "high", "low", "trend_per_day", "rsi", "volatility", "change_24h", "change_7d")]


def chart_keys(series, ladders, daily, first=()):
    """The chart key of every item with price history or listings: its plain key ("2589") when it has
    one, else its gear variant with the most history; plus the exact keys the addon lists (your bags,
    materials, watchlist and the Market tab's rows). series / ladders / daily: {house: {key: points
    (a list, or how many)}}."""
    weight = defaultdict(int)
    for by in (series, ladders, daily):
        for h, keys in by.items():
            for k, v in keys.items():
                weight[k] += (v if isinstance(v, int) else len(v)) or 1
    best = {}
    for k, n in weight.items():
        iid = k.split(":")[0]
        if not iid.isdigit():
            continue
        cur = best.get(iid)
        if cur is None or (k == iid) or (cur != iid and n > weight[cur]):
            best[iid] = k
    out = list(dict.fromkeys(str(k) for k in first if str(k) in weight))
    seen = set(out)
    out += [k for _iid, k in sorted(best.items(), key=lambda kv: int(kv[0])) if k not in seen]
    return out


def _last_seen_before(app, region, hid, day):
    """{key: [day start (unix), close, cheapest]}: each item's last day at a house before `day`
    (price_daily keeps 400 days); worked out once a day."""
    def load():
        return {k: [int(d), c, m] for k, d, c, m in app.db.rows(
            "SELECT item_key, MAX(day), close, min_low FROM price_daily WHERE region=? AND house_id=? AND day<? "
            "AND close>0 GROUP BY item_key", (region, hid, day))}
    return app.cached(("last_seen", region, hid, day), load, keep=16)


def charts_tab(app, p, names, keys_first=()):
    """Price charts for the in-game item view (Alt+click an item): every item with prices in the last
    two weeks (hourly) or 60 days (daily), or listed now. Your faction's house gets full candles, the
    other faction's and Blackwater close prices (the window draws them as lines): hourly for the last
    week, 14 ready-made 12h candles before that, and 60 days of days (charts.game_series), from which
    Chart.lua builds every timeframe. Plus listings with quantities (newest snapshot), when each house
    last listed it (a house with nothing listed now), the app's numbers and where to sell."""
    houses = config.houses_for(p, other=True)
    markets = {h: app.market(p, h) for h in houses}
    home = markets["home"]
    region = p["region"]
    bag = (app.db.kv_get("bag_items") or {}).get("items") or []
    first = list(p["own_materials"]) + [str(i) for i in bag] + list(p["watchlist"]) + list(keys_first)
    items = app.items()
    names_h = app.house_names(p)
    tz = _tz()
    sigs = {r["key"]: r.get("signals") or [] for r in app.run_trends(p, "home", tz)["rows"]}
    end_ts = int(home.ts or max([m.ts or 0 for m in markets.values()]) or time.time())
    end_h, end_d = end_ts // charts.HOUR, end_ts // charts.DAY
    h0, t0, d0 = charts.game_windows(end_h, end_d)
    span, counts, dcounts, seen = {}, {}, {}, {}
    for h, m in markets.items():
        hid = houses[h]
        lo, dlo = t0 * charts.HOUR, (d0 - 7) * charts.DAY  # (a week before the days: the first one's open)
        if m.filtered:
            lo, dlo = max(lo, m.since), max(dlo, int(m.since) - int(m.since) % charts.DAY)
        until = int(m.until) if m.until else 2 ** 40
        span[h] = (hid, lo, dlo, until)
        counts[h] = dict(app.db.rows("SELECT item_key, COUNT(*) FROM price_history WHERE region=? AND house_id=? "
                                     "AND ts>=? AND ts<=? GROUP BY item_key", (region, hid, lo, until)))
        dcounts[h] = dict(app.db.rows("SELECT item_key, COUNT(*) FROM price_daily WHERE region=? AND house_id=? "
                                      "AND day>=? AND day<=? AND close>0 GROUP BY item_key", (region, hid, dlo, until)))
        seen[h] = _last_seen_before(app, region, hid, dlo) if not m.filtered else {}
    keys = chart_keys(counts, {h: m.ladders for h, m in markets.items()}, dcounts, first)
    stats_from = end_ts - CHART_DAYS * charts.DAY
    out = {}
    for key in keys:
        entry = {}
        for h, m in markets.items():
            hid, lo, dlo, until = span[h]
            pts = list(app.db.rows("SELECT ts, min_price, market_value, quantity FROM price_history WHERE region=? "
                                   "AND house_id=? AND item_key=? AND ts>=? AND ts<=? ORDER BY ts",
                                   (region, hid, key, lo, until))) if key in counts[h] else []
            sold = list(app.db.rows("SELECT ts, units, value FROM sales WHERE region=? AND house_id=? AND item_key=? "
                                    "AND ts>=? AND ts<=? ORDER BY ts", (region, hid, key, lo, until))) if pts else []
            days = [dict(r) for r in app.db.q(
                "SELECT day, open, high, low, close, min_low, qty_sum, points, sold FROM price_daily WHERE region=? "
                "AND house_id=? AND item_key=? AND day>=? AND day<=? ORDER BY day",
                (region, hid, key, dlo, until))] if key in dcounts[h] else []
            book = m.ladders.get(key, [])
            hs, ts12, ds = charts.game_series(charts.hourly_rows(pts, sold), charts.daily_rows(days), end_h, end_d,
                                              full=h == "home")
            last = None
            if not book:
                if pts:
                    last = [int(pts[-1][0]), pts[-1][2], pts[-1][1]]
                elif days:
                    last = [int(days[-1]["day"]), days[-1]["close"], days[-1]["min_low"]]
                elif seen[h].get(key):
                    last = seen[h][key]
            if not (hs or ts12 or ds or book or last):
                continue
            entry[h] = {"h": hs, "t": ts12, "dd": ds,
                        "b": ",".join(f"{b36(pr)}.{b36(q)}" for pr, q in book[:BOOK_LEVELS]),
                        "n": len(book), "u": sum(q for _p, q in book),
                        "s": [m.mv.get(key) or 0, m.min_price(key) or 0, round(m.sold_per_day.get(key) or 0, 1),
                              auctions.copper(m.sold_price.get(key)) or 0, EVIDENCE_CODE.get(m.evidence(key), 0)]}
            if last:
                entry[h]["last"] = last
            recent = [x for x in pts if x[0] >= stats_from]
            stats = _house_stats(recent)
            if stats:
                entry[h]["st"] = stats
            if h == "home":
                prof = trends.hour_profile({key: recent}, tz)
                if prof and sum(1 for x in prof["hours"] if x is not None) >= 12:
                    entry[h]["hp"] = [None if x is None else round(x * 1000) for x in prof["hours"]]
                    entry[h]["hpm"] = bool(prof["meaningful"])
        if not any(x.get("h") or x.get("t") or x.get("dd") or x.get("b") for x in entry.values()):
            continue  # listed long ago at most: the item index says when (item_index)
        iid = int(key.split(":")[0])
        own = int((p.get("own_materials") or {}).get(str(iid)) or 0)
        w = analysis.sell_where(markets, items, p, key, units=max(1, min(own, 200)) if own else 1,
                                faction_name="Horde" if p["faction"] == "horde" else "Alliance")
        # where to sell: [list at, share that sells in 48h, expected net, sold a day, sales seen, listed now]
        wk = ("price", "sell_through", "value", "sold_per_day", "sales", "listed")
        entry["w"] = {"t": w["verdict"], "tone": w["tone"], "units": w.get("units"), "hours": w.get("hours"),
                      "h": [w.get("home", {}).get(k) for k in wk],
                      "b": [w.get("blackwater", {}).get(k) for k in wk],
                      "o": (w.get("other") or {}).get("price")}
        sg = [{"tone": x.get("tone"), "text": x.get("text")} for x in sigs.get(key, [])]
        if sg:
            entry["sig"] = sg
        out[key] = entry
        it = items.get(iid) or {}
        if it.get("name"):
            names[iid] = analysis.variant_name(key, it["name"])
    first_ts = app.db.scalar("SELECT MIN(ts) FROM snapshots WHERE region=?", (region,), default=None)
    return {"items": out, "labels": names_h, "listings_ts": home.listings_ts, "fmt": CHART_FORMAT,
            "eh": end_h, "ed": end_d, "since": int(first_ts) if first_ts else None, "seen": seen}


INFO_QUESTS = 3  # quest rewards named for an item in the item index
INFO_BOXES = 3   # containers named for an item


def _info_text(s):
    """A name for the item index: none of its separators."""
    return " ".join(str(s or "").replace("|", " ").replace(";", " ").split())


def item_sources(app, p):
    """{item: [merchant (name,price), crafting (profession,skill,cost now), world drop (the lowest
    creature level), containers (id,chance per 10000;...), quest rewards (name;...), "p" when it binds
    when picked up]}: where every item comes from, worked out once a snapshot (the item index and the
    web app's item drawer). Crafting leaves out recipes no one can learn on WoW: Forever unless the
    character knows them (as Crafting, crates and writs do). The skill is "~"-prefixed when estimated."""
    m = app.market(p, "home")
    char = p.get("character") or {}
    key = ("item_sources", p["region"], p["faction"], m.ts, m.since, m.until, p["faction_cut"], app._fdb_key(),
           app._bestiary_key(),
           app.db.scalar("SELECT COUNT(*) FROM recipes", default=0), json.dumps(staticdata.learn_stamp(app.db), default=str),
           tuple(sorted(char.get("known_recipes") or [])), tuple(sorted(char.get("professions") or [])),
           learned.record_on(app.db, "recordVendors"),
           json.dumps({k: p.get(k) for k in ("professions", "own_materials", "own_value", "max_crafts", "use_known_recipes",
                                             "gold")}, sort_keys=True))
    return app.cached(key, lambda: _item_sources(app, p, m), keep=4)


def skill_text(skill, exact):
    """A recipe's required skill as the item index writes it: "~" when it's an estimate."""
    return "" if skill is None else f"{'' if exact else '~'}{skill}"


def _item_sources(app, p, m):
    items = app.items()
    seen = learned.vendor_prices(app.db)
    out = defaultdict(lambda: [""] * 6)
    for iid, vs in app.vendor_places(p["faction"]).items():
        it = items.get(iid) or {}
        # what a merchant charges: what you paid in game, else the item's listed price
        each = seen.get(iid) or (it["purchase_price"] / max(1, it.get("purchase_quantity") or 1) if it.get("purchase_price") else None)
        if vs and each:
            v = min(vs, key=lambda v: v["name"] or "")
            out[iid][0] = f"{_info_text(v['name'])},{round(each)}"
    # crafting: what one craft's materials cost now, the Crafting tab's way (CostModel: your own first,
    # bought, from a merchant or crafted, the cheapest; recipes with a cooldown never as a step). An item
    # the Crafting tab has a row for reads as that row (its cost per craft and required skill).
    profs = {pid: x.get("name") for pid, x in app.professions_by_id().items()}
    recipes = staticdata.load_recipes(app.db, [r[0] for r in app.db.rows("SELECT DISTINCT profession_id FROM recipes")])
    thresholds, rmeta = app.recipe_data(p["faction"])
    recipes = analysis.learnable_recipes(recipes, rmeta, p)
    cm = analysis.CostModel(m, items, recipes, p["faction"], rmeta, owned=p.get("own_materials"),
                            own_value=p.get("own_value", "market"), cut=p["faction_cut"], seen=seen,
                            vendor_ids=app.vendor_ids(p["faction"]))
    rows = {}
    if p["professions"]:
        for r in app.run_crafting(dict(config.for_tab(p, "crafting"), min_profit_gold=0, min_roi=0))[0]:
            rows.setdefault(r["item_id"], r)  # (the tab's order: the most expected profit first, D1)
    makes = defaultdict(list)
    for r in recipes:
        oi = cm.output_item(r)
        if oi:
            makes[oi].append(r)
    for iid, prs in makes.items():
        r = rows.get(iid)
        if r:
            out[iid][1] = (f"{_info_text(r.get('profession') or 'Crafting')},"
                           f"{skill_text(r.get('required_skill'), r.get('skill_exact'))},{round(r['cost'] / (r['out_qty'] or 1))}")
            continue
        best = None
        for pr in prs:
            c = cm.recipe_cost(pr, frozenset({iid}))
            if c is not None and (best is None or c / max(1, pr["crafted_qty"] or 1) < best[0]):
                best = (c / max(1, pr["crafted_qty"] or 1), pr)
        if best:
            pr = best[1]
            skill = staticdata.estimated_required_skill(thresholds.get(pr["id"]))
            exact = ((rmeta.get(pr["id"]) or {}).get("learn") or {}).get("exact")
            out[iid][1] = f"{_info_text(profs.get(pr['profession_id']) or 'Crafting')},{skill_text(skill, exact)},{round(best[0])}"
    for iid, lv in app.db.rows("SELECT item_id, min_level FROM world_drops"):
        if lv:
            out[iid][2] = str(int(lv))
    boxes = defaultdict(list)
    for cid, iid, chance in app.db.rows("SELECT container_id, item_id, chance FROM container_loot WHERE chance>0"):
        boxes[iid].append((chance, cid))
    for iid, bs in boxes.items():
        bs.sort(key=lambda b: (-b[0], b[1]))
        out[iid][3] = ";".join(f"{cid},{int(round(ch * 10000))}" for ch, cid in bs[:INFO_BOXES])
    quests = defaultdict(list)
    for iid, name, _level in app.db.rows("SELECT r.item_id, q.name, q.level FROM quest_rewards r JOIN quests q "
                                         "ON q.id=r.quest_id WHERE q.name IS NOT NULL ORDER BY q.level, q.name"):
        if _info_text(name) not in quests[iid]:
            quests[iid].append(_info_text(name))
    for iid, qs in quests.items():
        out[iid][4] = ";".join(qs[:INFO_QUESTS])
    facts = app.item_facts()
    for iid, f in out.items():
        if (facts.get(iid) or {}).get("binding") == "ON_ACQUIRE":
            f[5] = "p"
    return dict(out)


def item_index(app, p, charted, seen, names):
    """Where every item comes from, for the item view's Sources and the tooltip (Chart.lua
    ns.ItemInfo), one string an item: "when each house last listed it (day,close,cheapest per house,
    ;-separated; items with no chart)|a merchant who sells it (name,price)|crafting (profession,skill,
    cost now)|world drop (the lowest creature level)|containers (id,chance per 10000;...)|quest rewards
    (name;...)|p: binds when picked up". Items with nothing to say aren't listed; the creatures that
    drop an item come from Bestiary.lua. charted: the chart keys; seen: {house: {key: [day, close,
    cheapest]}} (charts_tab)."""
    items = app.items()
    charted_ids = {int(k.split(":")[0]) for k in charted if k.split(":")[0].isdigit()}
    last = {}
    for i, h in enumerate(CHART_HOUSES):
        for key, row in (seen.get(h) or {}).items():
            base = key.split(":")[0]
            if not base.isdigit() or int(base) in charted_ids:
                continue
            cur = last.setdefault(int(base), [None, None, None])
            if cur[i] is None or row[0] > cur[i][0]:
                cur[i] = row
    sources = item_sources(app, p)
    res = {}
    for iid in set(last) | set(sources):
        per = last.get(iid)
        f = [";".join(",".join(_n(v) for v in x) if x else "" for x in per).rstrip(";") if per else ""]
        f += sources.get(iid) or [""] * 6
        text = "|".join(f).rstrip("|")
        if text:
            res[iid] = text
        for b in (f[4].split(";") if f[4] else ()):
            cid = int(b.split(",")[0])
            it = items.get(cid) or {}
            if cid not in names and it.get("name"):
                names[cid] = it["name"]
    return res


UPDATE_DONE_DAYS = 7  # "updated to x.y.z" stays in game this long


def update_export(db, now=None):
    """The app's version, a newer release if there is one (with the start of its notes), whether
    the app can update itself (always: a git copy updates with git), and the last update it made."""
    st = updater.status(db)
    out = {"have": st["current"], "can": True}  # a git copy updates with git (see updater)
    if st["available"]:
        out["latest"] = st["latest"]
        out["notes"] = (st["notes"] or "").strip()[:400]
    res = st.get("result") or {}
    if res.get("to") and (now or time.time()) - (res.get("ts") or 0) < UPDATE_DONE_DAYS * 86400:
        out["done"] = {"from": res.get("from"), "to": res["to"], "ts": res.get("ts"), "addon": res.get("addon")}
    return out


EVIDENCE_CODE = {"sold": 1, "no-sales": 2}  # (unproven: 0) in price rows and the charts' s[5]


def price_row(m, key):
    """One item key's prices for the addon (Core.lua ns.Price): [market value, sells for (0: none),
    sold a day, evidence (1 sales seen, 2 nobody bought it, 0 neither yet), cheapest, units listed,
    1 for gear (the "items" feed: a live scan's market value is capped as the app's)]. Copper rounded
    as everywhere (auctions.copper)."""
    sale, ev = m.sale_price(key)
    lad = m.ladders[key]
    row = [m.mv.get(key) or 0, auctions.copper(sale) or 0, round(m.sold_per_day.get(key) or 0, 1),
           EVIDENCE_CODE.get(ev, 0), lad[0][0], m.quantity(key)]
    return row + [1] if m.feed_of.get(key) == "items" else row


def build_data(app, p, user="local"):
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
                continue  # gear variants: by their own key, for the keys the addon lists (variant_prices)
            rows.append((m.quantity(key), key, price_row(m, key)))
        # gear that only exists as random-suffix variants: the cheapest variant under the base id, for
        # the tooltip (the game's item id has no suffix). Only what's listed: no sell price, sales or
        # proof, which belong to one variant (nil, not 0: "no sales seen" would be a claim)
        have = {k for _q, k, _v in rows}
        variants = {}
        for key, lad in m.ladders.items():
            base = key.split(":", 1)[0]
            if ":" in key and base not in have and (base not in variants or lad[0][0] < variants[base][1][4]):
                variants[base] = (m.quantity(key), [m.mv.get(key) or 0, None, None, None, lad[0][0], m.quantity(key), 1])
        rows += [(q, base, v) for base, (q, v) in variants.items()]
        rows.sort(key=lambda r: -r[0])
        return {int(k) if k.isdigit() else k: v for _q, k, v in rows[:limit]}  # (limit None: all)

    def variant_prices(table, m, keys):
        """Gear variants the addon lists (Market rows, item views, alerts) get their own row under
        their key ("8215:b12733"): the item view and the Market list show that variant's numbers,
        never another's."""
        for key in keys:
            if ":" in key and key in m.ladders and key not in table:
                table[key] = price_row(m, key)

    full = p
    p = config.for_tab(p, "plan")  # the Plan's minimums (and Gathering's competition) for what's shared
    tasks, members = app.plan_pool(p)
    if p["min_profit_gold"] or p["min_roi"]:
        # the tasks under the Plan's minimums too (up to UNDER_MINIMUM_ROWS of each kind, after the
        # others): the in-game Plan applies its Min profit and Min return itself, at once
        have = {t["id"] for t in tasks}
        extra = {}
        for t in app.plan_pool(dict(p, min_profit_gold=0, min_roi=0))[0]:
            if t["id"] not in have:
                extra.setdefault(t["kind"], []).append(t)
        for rows in extra.values():
            rows.sort(key=lambda t: -(t.get("expected") or 0))
            tasks += rows[:UNDER_MINIMUM_ROWS]
    # in the pool's own order: the in-game Plan (Core.lua ns.Plan) breaks ties as the app's does
    pick = {}
    for t in tasks:
        pick.setdefault(t["id"], t)
    # (an item's craft line in its tooltip is its Crafting row, expected profit per craft: Crafting.lua
    # ns.CraftFor; the Plan's shopping list is the in-game Plan's own: Quests.lua ns.CurrentPlan)

    # the Gathering tab's routes for you alone and for your party (the addon shows the ones its
    # "Plan for" picks); a party route the same as yours isn't sent twice
    g = app.run_gathering(p, party=True)
    solo = app.run_gathering(p)
    gather_names = {}
    geo = app.geo()
    # every node kind's value, skill, items and the zone it grows most in (spots you can reach)
    families = gathering.node_families(geo, gathering.Prices(home, items, p["faction_cut"]))
    zones = {}
    for mid, counts in gathering.zone_spots(geo).items():
        z = geo["zones"].get(mid)
        if z and counts:
            zones[mid] = {"name": z["name"], "nodes": {k: round(v, 1) for k, v in counts.items()}}
    for which, out in (("routes", solo), ("party", g)):
        for r in out["routes"]:
            z = zones.get(r["map_id"])
            if z is None:
                continue
            key, row = "+".join(r["professions"]), _route_lua(r)
            if which == "party" and (z.get("routes") or {}).get(key) == row:
                continue
            z.setdefault(which, {})[key] = row
            for i in r.get("items") or []:
                gather_names[i["item_id"]] = i.get("name")

    names = app.profession_names()
    party = {}
    for m in p["party"]:
        party[m["name"]] = {"surname": m["surname"], "level": m.get("level"), "at": m.get("imported_at"),
                            "profs": {names.get(x["id"], str(x["id"])): x["skill"] for x in m["professions"]}}
    char = p.get("character") or {}
    # names for the items the addon lists and searches (your game only knows names it has seen)
    names = {}
    deals = deals_tab(app, full, names)
    farm = farming_tab(app, config.for_tab(full, "farming"), names)
    market = market_tab(app, p, names, user)
    prices = price_table(home, None)
    bw_prices = price_table(bw, None)
    shown = staticdata.referenced_item_ids(app.db) | {i for i in prices if isinstance(i, int)}
    listed = [r["key"] for r in market.get("rows", []) + market.get("bw_rows", [])] + [a["key"] for a in p["alerts"]]
    charts = charts_tab(app, p, names, listed)
    for table, m in ((prices, home), (bw_prices, bw)):
        variant_prices(table, m, listed + list(charts["items"]))
    iteminfo = item_index(app, p, charts["items"], charts.pop("seen", {}), names)
    for k, v in gather_names.items():
        names.setdefault(k, v)
    # every item the app shows anywhere (drops, rewards, vendors, containers, recipes, the auction
    # house): its name, so nothing reads "Item #123" and search finds it
    for iid in sorted(shown):
        it = items.get(iid) or {}
        if iid not in names and it.get("name") and it.get("source") != "missing":
            names[iid] = it["name"]
    # ...and the ones the app has no vendor price or quality for: the addon reads them in game
    named_by_recipe = {i for i, it in items.items() if it.get("source") == "recipe"}
    unknown = sorted(i for i in shown | named_by_recipe
                     if (items.get(i) or {}).get("source") in (None, "missing", "forever-db", "recipe"))
    quests, quest_more = quests_export(app, config.for_tab(full, "farming"), names)
    containers = containers_export(app, p, names)
    # the item view's Used in, Drops in and the words of its fact line (itemview.py); the items it
    # reads the game text of in the background: the ones with charts the app has none for yet
    from . import itemview  # (it uses this module)
    item_view = itemview.data_lua(app, full, names, {int(k.split(":")[0]) for k in charts["items"]
                                                     if str(k).split(":")[0].isdigit()})
    names = {k: v for k, v in names.items() if isinstance(k, int) and k > 0 and v}
    pr = app.provenance(p)
    return {
        "range": {"from": pr["from"], "to": pr["to"], "newest": pr["newest"], "preset": pr["filter"].get("preset"),
                  "custom": [pr["filter"].get("from"), pr["filter"].get("to")],
                  "snaps": {h: v["snapshots"] for h, v in pr["houses"].items()}, "source": pr["source"],
                  "shared": pr.get("shared")},
        "track": p.get("track"),
        "charts": charts,
        "iteminfo": iteminfo,
        "version": DATA_VERSION, "generated": int(time.time()), "snapshot": home.ts or 0,
        "update": update_export(app.db),
        "faction": p["faction"], "ruleset": config.RULESETS.get(p["ruleset"]),
        "home": index.get(houses["home"]) or "your faction's auction house",
        "character": char.get("name"), "budget": analysis.gold_copper(p),
        "cut": p["faction_cut"], "bw_cut": p["blackwater_cut"],
        "prices": prices, "bw": bw_prices,
        "tasks": [_compact_task(t) for t in pick.values()],
        # the Plan's rules (planner.py), so the in-game Plan is the app's: it picks, scales and
        # totals the same tasks the same way, live for your gold (its shopping list is the AH Buy
        # list and the tooltip's "Your plan")
        "plan_rules": {"roi_cap": planner.ROI_CAP, "concentration": planner.CONCENTRATION,
                       "solid": planner.SOLID_EVIDENCE, "salvage": planner.SALVAGE, "demand_h": planner.DEMAND_HOURS,
                       "quick_h": planner.QUICK_HOURS, "max": planner.MAX_TASKS, "trip": planner.BLACKWATER_TRIP},
        "paper": papertrade.summary(app.db, user),
        "crafting": crafting_tab(app, full), "crafting_meta": crafting_meta(app, full),
        "deals": deals, "market": market, "farming": farm,
        "settings": dict({k: p[k] for k in ADDON_SETTINGS}, date_range=p["date_range"]["preset"],
                         date_from=p["date_range"].get("from"), date_to=p["date_range"].get("to")),
        "names": names,
        "gather": {"families": families, "zones": zones, "colors": gathering.data()["colors"],
                   "professions": gathering.data()["professions"],
                   **gather_extras(solo, geo, gathering.Prices(home, items, p["faction_cut"]), p, g),
                   "trainers": trainers_export(app, p)},
        "quests": quests, "quest_more": quest_more, "holidays": app.run_holidays(), "travel": travel_export(app, p),
        "quest_cal": quest_cal(),
        "containers": containers, **world_export(app, p),
        "party": party, "party_failed": ((app.db.kv_get("addon") or {}).get("last_import") or {}).get("party_failed") or [],
        "unknown": unknown,
        "itemview": item_view,
    }


def travel_export(app, p):
    """The travel network for Core.lua's ns.TravelPlan: your faction's flight masters (the ones you
    know, once the addon has seen your flight map), docks, the links between them and every map's
    place in the world (Nighthaven only for druids)."""
    data = app.travel_data()
    if not data.get("nodes"):
        return None
    return travel.data_lua(data, p["faction"], (p.get("character") or {}).get("class_id"), app.db.kv_get("flights") or {})


def quest_cal():
    """Which finished quests adjust the app's estimates (quest_stats, planner.calibration): their
    kinds, from how many minutes, after how many. The addon's and the web's quest record say so."""
    return {"kinds": list(planner.MEASURED_KINDS), "minutes": planner.CALIBRATE_MIN_MINUTES, "n": planner.CALIBRATE_MIN}


def quests_export(app, p, names=None):
    """Every quest your faction can take, at every level: [id,
    name, level, min level, full XP, money, measured minutes, runs, giver npc, giver name, map, x, y,
    zone, races, classes, {any-of earlier quests}, {all-of earlier quests}, {quests that shut it
    out}, breadcrumb for, estimated minutes (when no one has timed it), {objective areas: [map, x,
    y, what to do, zone]}, who takes it back [name, map, x, y, zone] (when not the giver), {the
    kills it needs: [level, rank, kills]} (their XP counts in its XP an hour: ns.QuestKillXP at your
    live level, the app's questtime.kill_xp)]. races / classes: the race and class bits (id - 1) it's limited to, 0 =
    anyone. The addon works out the XP at your live level and hides the quests you've done and the
    ones you can't take. -> (rows, {quest: more}) with more = {g = reward items' value, r = {{item,
    value, choice}}, e = {npc, name, map, x, y, zone} who you hand it in to, o = objective}."""
    out, more, done = [], {}, set()
    rows = app.run_quests(p, raw_text=True, every=True)["rows"]  # every level: the addon picks by your live level
    for r in rows:
        if r["id"] in done:
            continue
        done.add(r["id"])
        m = _quest_more(r, names)
        if m:
            more[r["id"]] = m
        g = r["giver"] or {}
        e = r.get("ender")
        stops = [[s["map"], s["x"], s["y"], questtime.stop_text(s), s.get("zone")] for s in r.get("stops") or ()]
        hand_in = ([e["name"], e["map"], e["x"], e["y"], e.get("zone")]
                   if e and e.get("map") and e.get("name") != g.get("name") else None)
        out.append([r["id"], r["name"], r["level"], r["min_level"], r["xp_full"], r["money"],
                    None if r.get("est") else r["minutes"], r["runs"],
                    g.get("npc"), g.get("name"), g.get("map"), g.get("x"), g.get("y"), g.get("zone"),
                    r["races"], r["classes"], r["pre"], r["pre_all"], r["exclusive"], r["breadcrumb"],
                    r["minutes"] if r.get("est") else None, stops, hand_in, r.get("kills") or None])
    return out, more


def _quest_more(r, names=None):
    """A quest's reward items, turn-in and objective for the addon."""
    out = {}
    if r.get("items_value"):
        out["g"] = r["items_value"]
        out["r"] = [[it["item_id"], it["value"], 1 if it["choice"] else 0] for it in r["rewards"]]
        if names is not None:
            for it in r["rewards"]:
                if it.get("name") and not it["name"].startswith("Item #"):
                    names.setdefault(it["item_id"], it["name"])
    e = r.get("ender") or {}
    if e.get("npc"):
        out["e"] = [e["npc"], e["name"], e["map"], e["x"], e["y"], e["zone"]]
    text = r.get("objective")
    if text:
        out["o"] = text
    return out


def containers_export(app, p, names=None):
    """{container: {inside, sell, v = "open" / "sell", lock, unk (items with unknown odds), src, n
    (openings recorded), top = {{item, chance per 10000}}}} for item tooltips."""
    out = {}
    for r in app.run_containers(p)["rows"]:
        if r["inside"] <= 0 and r["sell"] <= 0:
            continue
        out[r["item_id"]] = {"inside": r["inside"], "sell": r["sell"], "v": r["verdict"], "lock": 1 if r["locked"] else 0,
                             "unk": r["unknown"], "src": r["src"], "n": r["opens"],
                             "top": [[c["item_id"], int(round(c["chance"] * 10000))] for c in r["contents"]]}
        if names is not None:
            for c in r["contents"]:
                if c.get("name") and not c["name"].startswith("Item #"):
                    names.setdefault(c["item_id"], c["name"])
    return out


def world_export(app, p):
    """Zones (whose land, levels), mailboxes and the forever-db build, for the addon:
    zinfo = {map: {name, f = "A" / "H" / "C" contested, lo, hi}}, mailboxes = {{map, x, y, continent,
    world x, world y}}, fdb = {build, hash}."""
    geo = app.geo()
    zone_names = app.bestiary_data().get("zone_names") or {}
    zinfo = {}
    for mid, z in (geo.get("zinfo") or {}).items():
        name = (geo["zones"].get(mid) or {}).get("name") or zone_names.get(mid)
        if name and (z.get("faction") or z.get("lo")):
            zinfo[mid] = {"name": name, "f": z.get("faction"), "lo": z.get("lo"), "hi": z.get("hi")}
    # the other faction's town mailboxes stay out (their guards attack you)
    other = "H" if p["faction"] == "alliance" else "A"
    mail = [[m["map"], m["x"], m["y"], m["cont"], round(m["wx"]), round(m["wy"])] for m in geo.get("mailboxes") or ()
            if m.get("faction") != other]
    meta = app.db.kv_get("foreverdb_meta") or {}
    return {"zinfo": zinfo, "mailboxes": mail, "fdb": {k: meta[k] for k in ("build", "hash") if meta.get(k)}}


def trainers_export(app, p):
    """{profession: [[npc, name, map, x, y, zone]]}: trainers friendly to you, nearest zones first."""
    names = app.profession_names()
    return {names.get(sl, str(sl)): [[t["npc"], t["name"], t["map"], t["x"], t["y"], t["zone"]] for t in rows]
            for sl, rows in app.run_trainers(p).items()}


SKILL_STEPS = (1, 25, 50, 75, 100, 125, 150, 175, 200, 225, 250, 275, 300)


def _skinning_every_skill(geo, prices, kill_rate, level):
    """Skinning zones for the addon to choose from at whatever skill you have by then: the best
    zones at each step from 1 to 300 (with their best creatures at that step), merged. The best
    zones at 300 alone left a new skinner with nothing (5 Dec: the same for Fishing at 1)."""
    zones = {}
    for skill in SKILL_STEPS:
        for r in gathering.skinning(geo, [None], skill, 1, prices, kill_rate, level):
            z = zones.setdefault(r["map_id"], dict(r, mobs=[]))
            seen = {m["npc_id"] for m in z["mobs"]}
            z["mobs"] += [m for m in r["mobs"] if m["npc_id"] not in seen]
    out = sorted(zones.values(), key=lambda r: -r["gold_h"])
    for z in out:
        z["mobs"].sort(key=lambda m: -m["spawns"] * m["value_skin"])
    return out


def _route_lua(r):
    """A gathering route for Data.lua (the addon's zone list, tooltips and route quests)."""
    out = {"waypoints": [list(w) for w in r["waypoints"]], "spots": [list(s) for s in r.get("spots") or []],
           "gold_h": r["gold_h"], "nodes_h": r["nodes_h"],
           "loop": r["loop_minutes"], "yards": r.get("loop_yards"), "proven": r.get("proven_share"),
           "skillups": r.get("skillups_h") or {},
           # a loop's seconds on the way and per node found: RouteAt reworks it at your Competition
           "t": r.get("loop_travel_s"), "node_s": r.get("node_s"),
           # what you bring home an hour: item, units, each, gold, sales seen, more than sells
           "items": [[i["item_id"], i["units_h"], i["unit_value"], i["value_h"], 1 if i.get("proven") else 0,
                      1 if i.get("demand_capped") else 0] for i in r.get("items") or []],
           "mail": _mail(r.get("mailbox"))}
    if r.get("calibration"):  # gold an hour follows your quests: the factor, how many, the estimate
        out.update(cal=r["calibration"]["factor"], cal_n=r["calibration"]["quests"], est=r["estimate_h"])
    return out


def _leveling_lua(g):
    return {prof: [[x["zone"], x["map_id"], x["skillups_h"], x["gold_h"]] for x in rows]
            for prof, rows in (g.get("leveling") or {}).items()}


def gather_extras(g, geo, prices, p, party=None):
    """The Gathering tab's other lists, for you alone: zones to level each profession fastest
    (and for your party, when that differs), skinning and fishing, and the assumptions. Skinning
    and fishing are listed for any skill (the addon keeps what your live skill allows), so
    picking up Fishing works before the app hears about it."""
    a = g.get("assumptions") or {}
    level = (p.get("character") or {}).get("level")
    cal = g.get("calibration") or {}
    # skinning at a fixed rate: the addon scales gold an hour to your kills an hour (measured or set)
    skins = _skinning_every_skill(geo, prices, config.KILL_RATE, level)
    fish = gathering.fishing(geo, 300, prices, limit=None)  # every zone: the addon keeps the ones your skill can fish
    pools = gathering.fishing_pools(geo, 300, prices, p.get("gathering_competition", 0.5), level,
                                    calibration=cal.get("Fishing"))
    leveling, party_leveling = _leveling_lua(g), _leveling_lua(party or {})
    return {
        "leveling": leveling,
        **({"leveling_party": party_leveling} if party and party_leveling != leveling else {}),
        # how your gathering quests went, per profession (the gold an hour above already follows it)
        "cal": {k: {"f": c["factor"], "n": c["quests"], "est": c["estimated"], "got": c["actual"]}
                for k, c in cal.items()},
        "skinning": [{"map": r["map_id"], "zone": r["zone"], "gold_h": r["gold_h"], "per": r["value_skin"],
                      "kills_h": r["kills_h"],
                      "mobs": [[m["name"], m["level"], m["spawns"], m["value_skin"], m.get("npc_id") or 0,
                                m.get("required") or 1] for m in r["mobs"]]} for r in skins],
        "fishing": [{"map": r.get("map_id"), "zone": r["zone"], "skill": r["skill"], "per": r["value_catch"]}
                    for r in fish],
        # loops through fishing pools: a loop's seconds on the way (t), fishing at full skill (f)
        # and gold (v); the addon works out gold an hour for your live skill
        "pools": [dict({"map": r["map_id"], "zone": r["zone"], "skill": r["skill"], "t": r["loop_travel_s"],
                        "f": r["loop_fish_s"], "v": r["gold_loop"], "per": r["value_catch"], "pools_h": r["pools_h"],
                        "names": r["pools"], "waypoints": r["waypoints"], "spots": r["spots"],
                        "items": [i["item_id"] for i in r["items"]]},
                       **({"cal": r["calibration"]["factor"]} if r.get("calibration") else {})) for r in pools],
        "casts_h": a.get("casts_per_hour"),
        "party_kill_bonus": gathering.PARTY_KILL_BONUS,  # skinning in a party: each extra member adds this share
        "assume": {"taken": a.get("node_competition"), "speed": a.get("speed_yards_per_sec"),
                   "per_node": a.get("gather_seconds"), "kills_h": a.get("kill_rate"), "casts_h": a.get("casts_per_hour"),
                   # a visit finds a node up this often (at "taken"), and the guess at spots that never have one
                   "chance": a.get("node_chance"), "dead": a.get("dead_share")},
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


def _file_mark(path):
    """[size, mtime] of a file the app wrote, to tell later whether it's still ours."""
    s = path.stat()
    return [s.st_size, s.st_mtime_ns]


def _still_ours(path, st, key):
    """False when the file is gone or something else replaced it since the app wrote it (a
    reinstall, another copy of the app): then it's written again even if its inputs are the same."""
    try:
        return st.get(key) == _file_mark(path)
    except OSError:
        return False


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
    if not force and st.get("nav_for") == stamp and _still_ours(dest, st, "nav_file"):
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
    st.update(nav_for=stamp, nav_bytes=len(text.encode()), nav_file=_file_mark(dest), terrain_zones=zones)
    db.kv_set("addon", st)
    return len(text)


def write_terrain(db, force=False):
    return write_nav(db, force)


CHART_CHUNK = 1000  # price charts per Lua function in Data.lua (Lua 5.1: 262143 constants a function)
CHART_HOUSES = ("home", "other", "blackwater")


def _n(v):
    """A number for a packed string ("" for none)."""
    if v is None or isinstance(v, bool) and not v:
        return ""
    if v is True:
        return "1"
    if isinstance(v, float):
        if not math.isfinite(v):
            return ""
        return str(int(v)) if v.is_integer() else repr(round(v, 4))
    return str(v)


def _clean(text):
    return str(text or "").replace("\t", " ").replace("\n", " ")


def pack_chart(e, texts=None):
    """One item's chart as one string (Chart.lua's ns.ChartEntry decodes it when the chart opens, so
    thousands of charts cost little memory): tab-separated, the three houses (your faction's, the
    other faction's, Blackwater: !!listings!levels listed!units listed!numbers!stats!hour profile!
    profile meaningful!last listed (time,value,cheapest)), where to sell (tone!units!hours!your house!
    Blackwater!the other faction's price), its verdict, the signals (tone:text, one a line), then each
    house's price series (hourly, 12h and daily, one a line: charts.game_series). texts: {verdict:
    number} - verdicts many items share are sent once (charts.vt) and the number stands in."""
    parts = []
    for h in CHART_HOUSES:
        x = e.get(h)
        parts.append("!".join(["", "", x.get("b") or "", _n(x.get("n")), _n(x.get("u")),
                               ",".join(_n(v) for v in x.get("s") or ()), ",".join(_n(v) for v in x.get("st") or ()),
                               ",".join(_n(v) for v in x.get("hp") or ()), "1" if x.get("hpm") else "",
                               ",".join(_n(v) for v in x.get("last") or ())]).rstrip("!") if x else "")
    w = e.get("w") or {}
    parts.append("!".join([w.get("tone") or "", _n(w.get("units")), _n(w.get("hours")),
                           ",".join(_n(v) for v in w.get("h") or ()), ",".join(_n(v) for v in w.get("b") or ()),
                           _n(w.get("o"))]) if w else "")
    t = _clean(w.get("t"))
    parts.append(f"#{texts[t]}" if texts and t in texts else t)
    parts.append("\n".join(f"{_clean(x.get('tone'))}:{_clean(x.get('text'))}" for x in e.get("sig") or ()))
    for h in CHART_HOUSES:
        x = e.get(h) or {}
        parts.append("\n".join([x.get("h") or "", x.get("t") or "", x.get("dd") or ""]).rstrip("\n"))
    return "\t".join(parts).rstrip("\t")


def data_lua(data):
    """Data.lua's text: the data table, then every price chart (one packed string each: pack_chart),
    a thousand to a function (each function has its own constants, so there's no limit on how many
    items have a chart)."""
    charts = data.get("charts") or {}
    items = charts.get("items") or {}
    shared = collections.Counter(_clean((e.get("w") or {}).get("t")) for e in items.values())
    vt = [t for t, n in shared.most_common() if n > 1 and t]
    texts = {t: i + 1 for i, t in enumerate(vt)}
    info = data.get("iteminfo") or {}
    parts = ["-- Written by the WoW Gold Finder app. Don't edit: it's replaced after every new auction snapshot.\n"
             "-- WoW reads it when you log in or type /reload.\n"
             "WoWGoldFinderData = ", luaparse.dumps(dict(data, charts=dict(charts, items={}, vt=vt), iteminfo={}),
                                                    compact_depth=2), "\n"]
    keys = list(items)
    for i in range(0, len(keys), CHART_CHUNK):
        parts.append("do local function charts(I)\n")
        parts += [f"I[{luaparse.dumps(k)}]={luaparse.dumps(pack_chart(items[k], texts))}\n" for k in keys[i:i + CHART_CHUNK]]
        parts.append("end charts(WoWGoldFinderData.charts.items) end\n")
    # the item index, the same way (ns.ItemInfo)
    ids = sorted(info)
    for i in range(0, len(ids), CHART_CHUNK):
        parts.append("do local function info(I)\n")
        parts += [f"I[{int(k)}]={luaparse.dumps(info[k])}\n" for k in ids[i:i + CHART_CHUNK]]
        parts.append("end info(WoWGoldFinderData.iteminfo) end\n")
    return "".join(parts)


def write_data(app, user="local"):
    """Write Data.lua into the installed addon (atomically). Returns bytes written or None."""
    root = wow_dir(app.db)
    if not root or not addon_dir(root).is_dir():
        return None
    p = app.profile(user)
    text = data_lua(build_data(app, p, user))
    dest = addon_dir(root) / DATA_FILE
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(dest)
    st = app.db.kv_get("addon") or {}
    st.update(data_written_at=int(time.time()), data_bytes=len(text.encode()), data_app_version=updater.VERSION, error=None)
    app.db.kv_set("addon", st)
    try:
        write_nav(app.db)
    except OSError:
        pass
    try:
        write_bestiary(app, p)
    except Exception:  # noqa: BLE001 - the encyclopedia is optional; the rest of the data is written
        import traceback
        traceback.print_exc()
    return len(text)


def bestiary_lua(app, p):
    """Every hostile creature for the in-game encyclopedia, enemy tooltips and the XP view, as
    one packed string per creature (decoded only when shown, so it costs little memory). Its
    numbers are the app's (bestiary.entry, at your level, your measured kill speed and Enemies'
    competition): the addon only scales kill speed and respawns to yours.
    name|sub|min|max|rank|type|map|spawns|money basis|item value|walk s|kills/h cap|drops|spots|moves|dungeon|
    reaction ("" hostile, n neutral, A / H the faction it fights for)|family|respawn s|coin min.max[~yours]|note|
    kills recorded|world-drop value a kill|zones|spots on its other maps|skinning a kill|looting s|
    health.mana at its level[~ an estimate]|of the kills, yours|share proven|models|share verified|estimate
    money basis: copper a kill, what it rests on (g a guess for its level, r recorded, m what you looted,
      n none, s what similar creatures drop) and the kills it rests on (Valuer.money_basis): "345r58"
    coin ~yours: the money you looted, copper a kill.kills (learned.own_loot)
    drops: item.chance(per 10000).value each.basis.seen.of.grey.your kills.value each at your kills an hour.
      the classic tables' chance (per 10000).how.factor (x 1000);...
      basis: rec (verified: seen model.verified_drops+ times, bestiary.VERIFIED_DROPS), est (no kills: the
      estimate), blend (the estimate pulled toward a few kills), few (no estimate: the few drops seen)
      how: the estimate's: c classic x the item's factor, u classic x the usual factor, s similar
      creatures, l Forever's level-wide items
    share verified: how much of its value a kill WoW: Forever's data verifies (bestiary.verified_share)
    estimate: est_code's ("" none, "c" classic list, "s<kills>~<names>" similar creatures)
    spots: map:x.y.x.y... (every spawn point)
    moves: name~count;...   zones: map~spawns;...   other spots: map:x.y.x.y;map:x.y...
    models: display.display...[~look-alike] (its 3D models, for SetDisplayInfo; see creature_models; after ~
    the model of the classic creature it's named after, the addon's last resort)"""
    from . import bestiary
    xs = app.xp_state(p)
    level = xs["level"]
    data = app.bestiary_data()
    valuer = app._valuer(p)
    geo = app.geo()
    combat = app.db.kv_get("combat_stats")
    zones = {}
    mobs = {}
    names = {}
    p = config.for_tab(p, "enemies")
    comp = p["node_competition"]
    models, alike = creature_models(app.db), staticdata.creature_lookalikes()
    for c in data["creatures"].values():
        if not bestiary.hostile(c, p["faction"], bestiary.has_loot(data, c["id"])):
            continue
        e = bestiary.entry(c, data, valuer, geo, p, level, combat, xs["ratio"], 0, full=True)
        loot = e["drops"]
        mid = e["map_id"]
        if mid:
            zones[mid] = e["zone"] or zones.get(mid)
        pts = (data["spawns"].get(c["id"]) or {}).get(mid, []) if mid else []
        spots = f"{mid}:" + ".".join(f"{x}.{y}" for x, y in pts) if pts else ""
        elsewhere = ";".join(f"{m}:" + ".".join(f"{x}.{y}" for x, y in xy)
                             for m, xy in sorted((data["spawns"].get(c["id"]) or {}).items()) if m != mid and xy)
        cap = e["kills_h_spawns"] or 0
        walk = e["walk_s"]
        drops = ";".join(f"{x['item_id']}.{int(round(x['chance'] * 10000))}.{int(x['unit'])}.{x['src']}"
                         f".{int(x.get('seen') or 0)}.{int(x.get('of') or 0)}.{1 if x.get('grey') else 0}"
                         f".{int(x['yours']) if x.get('yours') else ''}"  # of the kills, yours
                         f".{int(round(x['each'])) if 'each' in x else ''}"  # (sold beyond what the market takes: less each)
                         f".{x['classic'] if x.get('classic') is not None else ''}"  # (the classic tables' chance)
                         f".{(x.get('how') or '')[:1]}"  # (how its estimate was made: classic, usual, similar, level)
                         f".{x['factor'] if x.get('factor') is not None else ''}"  # (the WoW: Forever factor, x 1000)
                         for x in loot)
        stats = (f"{e['health']}.{e['mana']}{'~' if e['stats_estimated'] else ''}" if e.get("health") else "")
        for x in loot:
            if not x["name"].startswith("Item #"):
                names[x["item_id"]] = x["name"]
        moves = ";".join(f"{s.replace('|', '').replace(';', '').replace('~', '')}~{n}"
                         for s, n in data["spells"].get(c["id"], []))
        all_zones = sorted(((m, len(xy)) for m, xy in (data["spawns"].get(c["id"]) or {}).items()), key=lambda z: -z[1])
        for m, _n in all_zones:
            zn = (geo.get("zones") or {}).get(m, {}).get("name") or data.get("zone_names", {}).get(m)
            if zn:
                zones.setdefault(m, zn)
        coin = f"{c['gold_min']}.{c['gold_max']}" if not e["money_estimated"] and c.get("gold_min") is not None else ""
        if c.get("mine_money"):  # the money you looted: copper a kill ~ kills
            coin += f"~{round(c['mine_money'][0])}.{c['mine_money'][1]}"
        fields = [c["name"], c["sub"] or "", c["min"] or "", c["max"] or "", c["rank"] or 0, c["type"] or "",
                  mid or "", len(pts), f"{e['money']}{e['money_how'][0]}{e['money_kills']}", e["item_value"],
                  walk, cap, drops, spots, moves, e["dungeon"] or "",
                  {"neutral": "n", "Alliance": "A", "Horde": "H"}.get(e["reaction"], ""),
                  c.get("family") or "", c.get("respawn") or "", coin, (c.get("note") or "").replace("\n", " "),
                  c.get("kills") or 0, round(e.get("world_value") or 0), ";".join(f"{m}~{n}" for m, n in all_zones),
                  elsewhere, e["skin_value"] or "", e["handling_s"], stats, c.get("yours") or "", e["proven_share"],
                  ".".join(str(d) for d in models.get(c["id"], ())) + (f"~{alike[c['id']]}" if c["id"] in alike else ""),
                  e["verified_share"], est_code(e.get("est"))]
        mobs[c["id"]] = "|".join(str(f).replace("|", "/") for f in fields)
    return {"made": int(time.time()), "level": level, "mobs": mobs, "zones": zones, "names": names,
            "model": dict({"elite_hp": bestiary.ELITE_HP, "loot_s": farming.LOOT_SECONDS, "rest": farming.REST_SHARE,
                           "rare_respawn": bestiary.RARE_RESPAWN_SECONDS, "measured_walk": farming.MEASURED_WALK_S},
                          **verify_model()),
            "comp": comp}  # the competition the respawn caps assume (the Enemies tab scales them to yours)


def est_code(est):
    """A creature's estimate basis packed for Bestiary.lua (ns.Mob reads it back as est_lua's table):
    "" none, "c" its classic list, "s<kills>~<name>~<name>..." similar creatures."""
    if not est:
        return ""
    if est["kind"] != "similar":
        return est["kind"][:1]
    names = [n.replace("~", "").replace(";", "").replace("|", "") for n in est.get("names") or ()]
    return "s" + "~".join([str(est.get("kills") or 0)] + names)


def creature_models(db):
    """{creature: [display IDs]} the addon draws 3D models with (SetDisplayInfo): the one the addon saw
    in game first (WoW: Forever's own creatures have no other), then the shipped table's (cMaNGOS
    classic-db, checked against the client: tools/build_creature_displays.py)."""
    out = dict(staticdata.creature_displays())
    for npc, did in db.rows("SELECT npc_id, display_id FROM creature_models"):
        out[npc] = [did] + [x for x in out.get(npc, ()) if x != did]
    return out


@functools.lru_cache(maxsize=None)
def code_mark():
    """A short fingerprint of the app's own code and shipped tables: a new version or build changes it."""
    h = hashlib.sha256()
    for f in sorted(Path(__file__).parent.iterdir()):
        if f.is_file() and f.suffix in (".py", ".json", ".gz"):
            h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def write_bestiary(app, p, force=False):
    """Bestiary.lua: rewritten when the creatures, prices, your level or your competition change, or the app's code."""
    root = wow_dir(app.db)
    if not root or not addon_dir(root).is_dir():
        return None
    st = app.db.kv_get("addon") or {}
    m = app.market(p, "home")
    models = app.db.scalar("SELECT COUNT(*) || ':' || COALESCE(SUM(display_id), 0) FROM creature_models", default=0)
    xs = app.xp_state(p)
    stamp = (f"{updater.VERSION}:{code_mark()}|"  # (an update or a new build changes what's written)
             f"{(app.db.kv_get('foreverdb_meta') or {}).get('fetched_at')}|{m.ts}|{xs['level']}|{xs['ratio']}|"
             f"{app.db.scalar('SELECT COUNT(*) || COALESCE(SUM(n), 0) FROM mob_spells', default=0)}|{p['faction']}|"
             f"{p['enemies_competition']}|"
             f"{len(staticdata.creature_displays())}.{len(staticdata.creature_lookalikes())}.{models}|"
             f"{json.dumps(learned.loot_stamp(app.db))}|"  # (your loot records: money and drop rates)
             f"{json.dumps(app._valuer_key(p))}|{json.dumps(app._bestiary_key())}|"
             f"{json.dumps(app.db.kv_get('combat_stats'), sort_keys=True)}")  # (your kill speed: demand caps)
    dest = addon_dir(root) / BESTIARY_FILE
    if not force and st.get("bestiary_for") == stamp and _still_ours(dest, st, "bestiary_file"):
        return None
    data = bestiary_lua(app, p)
    text = ("-- Written by the WoW Gold Finder app from forever-db and your auction prices. Don't edit.\n"
            "WoWGoldFinderBestiary = " + luaparse.dumps(data, compact_depth=1) + "\n")
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(dest)
    st = app.db.kv_get("addon") or {}
    st.update(bestiary_for=stamp, bestiary_bytes=len(text.encode()), bestiary_file=_file_mark(dest))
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
    """The character the profile follows: the one imported through Blizzard's API by name; without an
    import, the one you played last."""
    chars = saved.get("chars") or {}
    if not isinstance(chars, dict) or not chars:
        return None, None
    char = p.get("character") or {}
    want = (char.get("name") or "").lower() if char.get("imported_at") else ""
    if want:
        for key, c in chars.items():
            if isinstance(c, dict) and str(c.get("name") or "").lower() == want:
                return key, c
    key = max(chars, key=lambda k: (chars[k] or {}).get("seen", 0) if isinstance(chars[k], dict) else 0)
    return key, chars[key]


def known_recipes(db, rec):
    """The addon's {profession: [recipe spell ids you know]} -> {profession id: [the app's recipe ids]}.
    The game's recipe ids are spell ids; the client's skill table maps them (the profession comes from
    the recipe itself, so whatever id the game used for the window doesn't matter)."""
    spells = set()
    for v in (rec.values() if isinstance(rec, dict) else ()):
        spells |= {s for s in (v if isinstance(v, list) else ()) if isinstance(s, int) and 0 < s < 10_000_000}
    if not spells:
        return {}
    profs = {r[0] for r in db.q("SELECT id FROM professions")}
    out = defaultdict(set)
    ids = sorted(spells)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for rid, line in db.q(f"SELECT recipe_id, skill_line FROM skill_thresholds WHERE spell_id IN "
                              f"({','.join('?' * len(part))})", part):
            if line in profs or not profs:
                out[line].add(rid)
    return {k: sorted(v) for k, v in out.items()}


ROSTER_RETRY = 6 * 3600  # a party member the app couldn't find is looked up again after this
TEXT_LINES, TEXT_CHARS = 12, 400  # an item's text the addon read: lines and characters a line kept


def import_texts(app, texts, mtime):
    """The item text your addon read in game (Export.lua: the tooltip's flavor, Use:, Equip:, Chance on
    hit: and Teaches lines, {[item] = {{line type, text}...}}; {} when the game shows none): WoW:
    Forever's own words, the item view's description (itemview.description). -> items saved."""
    if not isinstance(texts, dict):
        return 0
    rows = []
    for iid, lines in texts.items():
        if not isinstance(iid, int) or iid <= 0:
            continue
        lines = list(lines.values()) if isinstance(lines, dict) else lines
        if not isinstance(lines, list):
            continue
        keep = [[x[0], x[1][:TEXT_CHARS]] for x in lines[:TEXT_LINES]
                if isinstance(x, list) and len(x) == 2 and isinstance(x[0], int) and isinstance(x[1], str) and x[1]]
        if len(keep) == min(len(lines), TEXT_LINES):  # (nothing odd in it: else left for the next read)
            rows.append((iid, json.dumps(keep, ensure_ascii=False), int(mtime)))
    if rows:
        with app.db.tx():
            app.db.many("INSERT OR REPLACE INTO item_text_seen (item_id, lines, ts, src) VALUES (?,?,?,'mine')", rows)
    return len(rows)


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
        before = dict(p.get("character") or {})
        char = dict(before)
        # without an import (Blizzard's API: it needs a key) your character is the one you play: its name,
        # level, class, race and faction come from the addon, and it follows you to another character
        api, switched = bool(char.get("imported_at")), False
        if not api and isinstance(c.get("name"), str) and c["name"]:
            if str(char.get("name") or "").lower() != c["name"].lower():
                switched = bool(char.get("name"))  # another character: none of the last one's professions
                char = {}
            char.update(name=c["name"], surname=str(c.get("surname") or ""))
            faction = str(c.get("faction") or "").lower()
            if faction in config.FACTIONS:
                char["faction"] = faction
                if faction != p["faction"]:
                    changes["faction"] = faction
        # the newest wins: the addon's read is newer than Blizzard's copy of your character when it saw
        # you after that copy's login (app.merge_api; profiles imported before 1.13: the import time)
        asof = char.get("api_asof") if char.get("api_asof") is not None else (char.get("imported_at") or 0)
        newer = seen > asof
        profs, caps = [], {}
        for x in c.get("profs") or []:
            if isinstance(x, dict) and isinstance(x.get("id"), int) and isinstance(x.get("skill"), int):
                profs.append({"id": x["id"], "skill": x["skill"]})
                if isinstance(x.get("max"), int) and 0 < x["max"] <= 1000:
                    caps[str(x["id"])] = x["max"]  # your maximum skill: which rank you can train next
        if caps and newer:
            app.db.kv_set("prof_caps", {"ts": seen or mtime, "caps": caps})
        if profs and newer:
            ids = {x["id"] for x in profs}
            keep = [x for x in p["professions"] if x["id"] not in ids and x["id"] not in set(before.get("professions") or [])
                    and not switched]
            changes["professions"] = profs + keep
            summary["professions"] = len(profs)
        same = str(c.get("name") or "").lower() == str(char.get("name") or "").lower()
        if char and same and isinstance(c.get("level"), int):
            char["level"] = config.newest_level(c["level"], char.get("level"))  # a level never goes down
        if char and same and seen > (char.get("seen") or 0):
            char["seen"] = seen
        # your class and race (which quests you can take): only from the character you imported (or play)
        if char and same:
            char.update({k: c.get(src) for k, src in (("class_id", "class"), ("race_id", "race"))
                         if isinstance(c.get(src), int) and c.get(src) != char.get(k)})
        # the recipes you know, read in game when a profession window opens: crafting lists only those
        known = known_recipes(app.db, c.get("recipes"))
        if char and same and known:
            char["known_recipes"] = sorted(set(char.get("known_recipes") or []) | {r for rs in known.values() for r in rs})
            char["professions"] = sorted(set(char.get("professions") or []) | set(known))
            summary["recipes"] = sum(len(rs) for rs in known.values())
        if char and char != before:
            changes["character"] = char
        z = c.get("zone")
        if isinstance(z, dict) and isinstance(z.get("map"), int):
            changes["location"] = {"map_id": z["map"], "zone": str(z.get("name") or ""),
                                   "x": round(float(z["x"]) * 1000) if isinstance(z.get("x"), (int, float)) else None,
                                   "y": round(float(z["y"]) * 1000) if isinstance(z.get("y"), (int, float)) else None,
                                   "ts": seen or mtime}
        # the flight paths you know (the addon reads your flight map): travel times use only these
        fl = c.get("flights")
        if isinstance(fl, dict) and fl:
            known = dict(app.db.kv_get("flights") or {})
            known.update({k: bool(v) for k, v in fl.items() if isinstance(k, str) and len(k) < 80})
            if known != (app.db.kv_get("flights") or {}):
                app.db.kv_set("flights", known)
        # a blank snapshot (the game returned nothing while reloading: no professions, no bags,
        # no money) says nothing about your gold or materials: keep what we have
        blank = not c.get("profs") and not c.get("bags") and not c.get("money")
        if st.get("sync_gold", True) and isinstance(c.get("money"), (int, float)) and newer and not blank:
            changes["gold"] = c["money"] / analysis.COPPER_PER_GOLD  # to the copper (18g 36s 83c, not 18g 37s)
        mats = {}
        for bucket in ("bags", "bank"):
            for iid, n in (c.get(bucket) or {}).items():
                if isinstance(iid, int) and isinstance(n, int) and n > 0:
                    mats[str(iid)] = mats.get(str(iid), 0) + n
        if (mats or c.get("bags") is not None) and not blank:
            relevant = analysis.GATHERABLE | {int(k) for k in p["own_materials"]}
            reagents = {rid for r in app.db.q("SELECT reagents FROM recipes") for rid, _q in json.loads(r[0] or "[]")}
            own = {k: v for k, v in mats.items() if int(k) in relevant | reagents}
            # what you added by hand in My Character stays until the addon sees that item in your bags or
            # bank (from then on its count is the one)
            manual = {k: t for k, t in p["own_manual"].items() if k not in mats and k in p["own_materials"]}
            own.update({k: p["own_materials"][k] for k in manual})
            changes["own_materials"], changes["own_manual"] = own, manual
            summary["materials"] = len(own)
        sell = c.get("sell")  # everything in your bags that isn't soulbound: it gets a price chart
        if isinstance(sell, dict) and sell and not blank:
            ids = [i for i, n in sell.items() if isinstance(i, int) and 0 < i < 10_000_000 and isinstance(n, int)]
            app.db.kv_set("bag_items", {"ts": seen or mtime, "items": sorted(ids)[:200]})
        party_names = [m for m in (c.get("party") or []) if isinstance(m, dict) and m.get("name")]
        summary["party"] = [f"{m['name']} {m.get('surname') or ''}".strip() for m in party_names]
    if changes:
        app.save_profile(user, changes)
    # party members: look them up by name + surname (outside the profile write above)
    added = []
    if isinstance(c, dict):
        p = app.profile(user)
        have = {(m["name"].lower(), m["surname"].lower()) for m in p["party"]}
        # a whole raid (up to PARTY_MAX others); only names the app doesn't know yet, and a name that
        # wasn't found is tried again after ROSTER_RETRY (a raid of strangers would slow every import)
        now = int(time.time())
        tried = {k: t for k, t in (app.db.kv_get("party_roster_tried") or {}).items()
                 if isinstance(t, (int, float)) and now - t < ROSTER_RETRY}
        missed = False
        for m in (c.get("party") or [])[:config.PARTY_MAX]:
            if not isinstance(m, dict) or not m.get("name") or not m.get("surname"):
                continue
            key = (str(m["name"]).lower(), str(m["surname"]).lower())
            if key in have or " ".join(key) in tried:
                continue
            try:
                app.add_party_member(user, str(m["name"]), str(m["surname"]))
                added.append(m["name"])
                have.add(key)
            except Exception:  # noqa: BLE001 - not found / API down: the Party card lets you retry
                tried[" ".join(key)] = now
                missed = True
        if missed or tried != (app.db.kv_get("party_roster_tried") or {}):
            app.db.kv_set("party_roster_tried", tried)
        # their levels as the game showed them when your party was last saved: the newest wins (a level
        # never goes down, and Blizzard's copy is from their last logout)
        seen_lv = {(str(m["name"]).lower(), str(m.get("surname") or "").lower()): m["level"]
                   for m in (c.get("party") or []) if isinstance(m, dict) and m.get("name")
                   and isinstance(m.get("level"), int) and not isinstance(m.get("level"), bool)}
        p = app.profile(user)
        party = [dict(m, level=config.newest_level(m.get("level"), seen_lv.get((m["name"].lower(), m["surname"].lower()))))
                 for m in p["party"]]
        if party != p["party"]:
            app.save_profile(user, {"party": party})
    summary["party_added"] = added
    names = saved.get("names") or {}
    named = 0
    if isinstance(names, dict):
        for iid, name in names.items():
            if isinstance(iid, int) and isinstance(name, str) and name:
                app.db.x("UPDATE items SET name=?, source='addon' WHERE id=? AND source='missing'", (name[:120], iid))
                named += 1
    # what the game says about items Blizzard's API and the client tables lack: quality, vendor
    # price and binding (GetItemInfo), so their vendor value is real, not a guess
    facts = saved.get("facts") or {}
    if isinstance(facts, dict) and isinstance(names, dict):
        rows = []
        for iid, f in facts.items():
            name = names.get(iid)
            if not (isinstance(iid, int) and isinstance(name, str) and name and isinstance(f, list) and len(f) >= 3
                    and all(isinstance(v, (int, float)) for v in f[:3])):
                continue
            rows.append((iid, name[:120], ADDON_QUALITY.get(int(f[0]), "COMMON"), max(0, int(f[1])),
                         ADDON_BINDING.get(int(f[2])), int(mtime)))
        with app.db.tx():
            for iid, name, quality, sell, binding, ts in rows:
                if app.db.scalar("SELECT 1 FROM items WHERE id=? AND source NOT IN ('missing', 'forever-db')", (iid,)):
                    continue  # the API's answer stays
                f = app.db.one("SELECT item_level, req_level, class_id FROM fdb_items WHERE id=?", (iid,))
                app.db.x("INSERT OR REPLACE INTO items (id, name, quality, level, required_level, item_class, "
                         "sell_price, binding, source, fetched_at) VALUES (?,?,?,?,?,?,?,?,'addon',?)",
                         (iid, name, quality, f[0] if f else None, f[1] if f else None,
                          foreverdb.ITEM_CLASS.get(f[2]) if f else None, sell, binding, ts))
        named += len(rows)
    summary["names"] = named
    summary["texts"] = import_texts(app, saved.get("texts"), mtime)
    # creature loot, trainers' and merchants' lists the addon read in game (learned.py)
    summary.update(learned.import_saved(app, saved, mtime))
    # settings changed in game (newer than the last ones applied: the web app's changes stay)
    sets = saved.get("appSettings")
    if isinstance(sets, dict) and isinstance(sets.get("ts"), int) and sets["ts"] > st.get("settings_ts", 0):
        new = {k: sets[k] for k in ADDON_SETTINGS if k in sets and isinstance(sets[k], (int, float, str, bool))}
        if sets.get("date_range") in config.DATE_PRESETS and sets["date_range"] != "custom":
            new["date_range"] = {"preset": sets["date_range"]}
        elif sets.get("date_range") == "custom":  # dates typed in game: from / to (unix time)
            lo, hi = sets.get("date_from"), sets.get("date_to")
            if isinstance(lo, (int, float)) or isinstance(hi, (int, float)):
                new["date_range"] = {"preset": "custom", "from": lo, "to": hi}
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
    # your kill speed, XP and XP calibration: the character the app follows (since 1.13 the addon keeps
    # them per character: an alt's fights don't change your main's numbers); an older addon's are the
    # account's
    chars = saved.get("chars") if isinstance(saved.get("chars"), dict) else {}
    per_char = any(isinstance(x, dict) and any(k in x for k in ("combat", "xp", "xpCal")) for x in chars.values())
    mine = (c if isinstance(c, dict) else {}) if per_char else saved
    if per_char:  # a character with none of its own yet: nobody else's numbers either
        if not isinstance(mine.get("combat"), dict):
            app.db.kv_set("combat_stats", None)
        if not isinstance(mine.get("xp"), dict):
            app.db.kv_set("xp_state", None)
        if not isinstance(mine.get("xpCal"), dict):
            app.db.kv_set("xp_calibration", None)
    cs = mine.get("combat")
    if isinstance(cs, dict) and isinstance(cs.get("kills"), int) and cs["kills"] > 0:
        def num(k, lo, hi):
            v = cs.get(k)
            return min(hi, max(lo, float(v))) if isinstance(v, (int, float)) else None
        app.db.kv_set("combat_stats", {"ratio": num("ratio", 0.2, 5), "downtime": num("downtime", 0, 120),
                                       "kills": min(cs["kills"], 1_000_000), "ts": int(cs.get("ts") or mtime)})
        summary["combat"] = cs["kills"]
    # the quests you've done (the followed character's): the app's quest list hides them too
    done = c.get("done") if isinstance(c, dict) else None
    if done == {}:  # (an empty Lua table)
        done = []
    if isinstance(done, list):
        ids = sorted({q for q in done if isinstance(q, int) and not isinstance(q, bool) and 0 < q < 10_000_000})
        if ids != ((app.db.kv_get("quests_done") or {}).get("ids")):
            app.db.kv_set("quests_done", {"ids": ids, "ts": int(c.get("seen") or mtime)})
        summary["done"] = len(ids)
    elif app.db.kv_get("quests_done") is not None:
        app.db.kv_set("quests_done", None)  # another character, or the switch is off in game
    xs = mine.get("xp")  # your level, XP and rested pool (rested XP doubles kill XP)
    if isinstance(xs, dict) and isinstance(xs.get("level"), int) and 0 < xs["level"] <= 80:
        def whole(k):
            v = xs.get(k)
            return max(0, int(v)) if isinstance(v, (int, float)) else None
        app.db.kv_set("xp_state", {"level": xs["level"], "xp": whole("xp"), "xp_max": whole("max"),
                                   "rested": whole("rested") or 0, "resting": bool(xs.get("resting")),
                                   "ts": int(xs.get("ts") or mtime)})
        summary["xp"] = xs["level"]
    xc = mine.get("xpCal")  # what your kills really gave vs the formula
    if isinstance(xc, dict) and isinstance(xc.get("kills"), int) and isinstance(xc.get("ratio"), (int, float)):
        app.db.kv_set("xp_calibration", {"ratio": min(5.0, max(0.2, float(xc["ratio"]))), "kills": xc["kills"]})
    spells = saved.get("mobSpells")  # {npc: {spell: times seen}}
    if isinstance(spells, dict):
        rows = []
        for npc, seen in list(spells.items())[:5000]:
            if isinstance(npc, int) and isinstance(seen, dict):
                for name, n in list(seen.items())[:40]:
                    if isinstance(name, str) and name and isinstance(n, (int, float)):
                        rows.append((npc, name[:60], int(n), mtime))
        if rows:
            app.db.many("INSERT INTO mob_spells VALUES (?,?,?,?) ON CONFLICT(npc_id, spell) DO UPDATE SET "
                        "n=MAX(n, excluded.n), ts=excluded.ts", rows)
            summary["moves"] = len(rows)
    facts = saved.get("mobFacts")  # {npc: "rank.lowest.highest level"} seen in game
    if isinstance(facts, dict):
        rows = []
        for npc, s in list(facts.items())[:5000]:
            parts = s.split(".") if isinstance(npc, int) and isinstance(s, str) else []
            if len(parts) == 3 and all(x.isdigit() and len(x) <= 3 for x in parts) and int(parts[0]) <= 4:
                rank, lo, hi = (int(x) for x in parts)
                if 1 <= lo <= hi <= 255:
                    rows.append((npc, rank, lo, hi, mtime))
        if rows:
            app.db.many("INSERT INTO creature_facts VALUES (?,?,?,?,?) ON CONFLICT(npc_id) DO UPDATE SET "
                        "rank=excluded.rank, min_lv=MIN(min_lv, excluded.min_lv), max_lv=MAX(max_lv, excluded.max_lv), "
                        "ts=excluded.ts", rows)
            summary["creatures"] = len(rows)
    stats = saved.get("mobStats")  # {npc: {level: "health.mana"}} read in game (max health and mana)
    if isinstance(stats, dict):
        rows = []
        for npc, by_level in list(stats.items())[:5000]:
            if type(npc) is not int or not isinstance(by_level, dict) or not 0 < npc < 10_000_000:
                continue
            for lv, v in list(by_level.items())[:8]:
                parts = v.split(".") if isinstance(v, str) else []
                if type(lv) is int and 1 <= lv <= 255 and len(parts) == 2 and all(x.isdigit() and len(x) <= 8 for x in parts):
                    hp, mp = int(parts[0]), int(parts[1])
                    if hp > 0 and (hp, mp) not in ((100, 100), (100, 0)):  # (100: health shown in per cent only)
                        rows.append((npc, lv, hp, mp, mtime))
        if rows:
            app.db.many("INSERT INTO creature_stats VALUES (?,?,?,?,?) ON CONFLICT(npc_id, level) DO UPDATE SET "
                        "hp=excluded.hp, mp=excluded.mp, ts=excluded.ts", rows)
            summary["creature_stats"] = len(rows)
    models = saved.get("mobModels")  # {npc: display ID} seen in game, for creatures with no known model
    if isinstance(models, dict):
        rows = [(npc, did, mtime) for npc, did in list(models.items())[:5000]
                if type(npc) is int and type(did) is int and 0 < npc < 10_000_000 and 0 < did < 10_000_000]
        if rows:
            app.db.many("INSERT INTO creature_models VALUES (?,?,?) ON CONFLICT(npc_id) DO UPDATE SET "
                        "display_id=excluded.display_id, ts=excluded.ts", rows)
            summary["models"] = len(rows)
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
    ops = saved.get("alertOps")
    if isinstance(ops, list):
        last = st.get("alert_ts", 0)
        fresh = sorted((o for o in ops if isinstance(o, dict) and isinstance(o.get("ts"), int) and o["ts"] > last),
                       key=lambda o: o["ts"])
        if fresh:
            alerts = list(app.profile(user)["alerts"])
            for o in fresh:
                if o.get("op") == "remove":
                    alerts = [a for a in alerts if a["id"] != str(o.get("id"))
                              and not (a["key"] == o.get("key") and a["kind"] == o.get("kind") and a["house"] == o.get("house"))]
                elif o.get("op") == "add" and o.get("kind") in config.ALERT_KINDS and isinstance(o.get("key"), str):
                    try:
                        value = float(o.get("value") or 0)
                    except (TypeError, ValueError):
                        continue
                    aid = f"g{o['ts']}{len(alerts)}"
                    alerts.append({"id": aid, "key": o["key"][:64], "kind": o["kind"], "value": value,
                                   "house": "blackwater" if o.get("house") == "blackwater" else "home",
                                   "name": str(o.get("name") or "")[:80]})
                    app.db.x("DELETE FROM kv WHERE key=?", (f"alert_state:{user}:{aid}",))
            app.save_profile(user, {"alerts": alerts})
            st["alert_ts"] = fresh[-1]["ts"]
            summary["alerts"] = len(fresh)
    ops = saved.get("partyOps")  # party members added by name or forgotten in game
    if isinstance(ops, list):
        last = st.get("party_ts", 0)
        fresh = sorted((o for o in ops if isinstance(o, dict) and isinstance(o.get("ts"), int) and o["ts"] > last
                        and isinstance(o.get("name"), str) and o["name"].strip()), key=lambda o: o["ts"])
        if fresh:
            failed = []
            for o in fresh:
                name, surname = o["name"].strip()[:40], str(o.get("surname") or "").strip()[:40]
                if o.get("op") == "remove":
                    app.remove_party_member(user, name, surname)
                elif o.get("op") == "add" and surname:
                    try:
                        app.add_party_member(user, name, surname)
                        added.append(name)
                    except Exception:  # noqa: BLE001 - not found / API down: shown in game as not found
                        failed.append(f"{name} {surname}")
            st["party_ts"] = fresh[-1]["ts"]
            summary["party_ops"] = len(fresh)
            summary["party_failed"] = failed
    up = saved.get("updateOps")  # "update the app" pressed in game
    if isinstance(up, dict) and isinstance(up.get("ts"), int) and up["ts"] > st.get("update_ts", 0):
        st["update_ts"] = up["ts"]
        if up.get("action") == "install" and hasattr(app, "request_update"):
            app.request_update()
            summary["update"] = "requested"
    buys = saved.get("ahBuys")  # your own auction house purchases: not other people's demand
    if isinstance(buys, list):
        houses = config.houses_for(p)
        rows = [(p["region"], houses["blackwater" if b.get("house") == "blackwater" else "home"], b["item"], b["ts"],
                 b["qty"]) for b in buys[-200:] if isinstance(b, dict) and isinstance(b.get("item"), int)
                and isinstance(b.get("ts"), int) and isinstance(b.get("qty"), int) and 0 < b["qty"] < 100_000]
        if rows:
            app.db.many("INSERT OR IGNORE INTO own_buys(region, house_id, item_id, ts, qty) VALUES (?,?,?,?,?)", rows)
            summary["own_buys"] = auctions.apply_own_buys(app.db)
    # your play sessions and your auctions (build plan K): the Plan's track record, undercut alerts
    summary["sessions"] = tracker.import_sessions(app.db, user, {key: c} if isinstance(c, dict) else {})
    summary["posts"] = tracker.import_posts(app.db, user, p, saved)
    seen_ts = saved.get("alertSeenTs")
    if isinstance(seen_ts, int) and seen_ts > st.get("alert_seen_ts", 0):
        app.db.x("UPDATE alert_events SET seen=1 WHERE user=? AND ts<=?", (user, seen_ts))
        st["alert_seen_ts"] = seen_ts
    results = saved.get("results") or []
    if isinstance(results, list) and results:
        old = app.db.kv_get("quest_results") or []
        known = {(r.get("task"), r.get("finished")) for r in old}
        new = [r for r in results if isinstance(r, dict) and (r.get("task"), r.get("finished")) not in known]
        app.db.kv_set("quest_results", (old + new)[-300:])
        summary["results"] = len(new)
    chars = saved.get("chars") or {}
    st = dict(app.db.kv_get("addon") or {}, **{k: st.get(k, 0) for k in ("settings_ts", "watch_ts", "alert_ts",
                                                                          "alert_seen_ts", "party_ts", "update_ts")})
    st.update(saved_at=mtime, imported_at=int(time.time()), last_import=summary,
              characters=sorted(chars) if isinstance(chars, dict) else [])
    app.db.kv_set("addon", st)
    return summary


def quest_stats(db):
    """How quests actually went, per kind: estimated vs actual gold, for calibration. cal_*: the ones
    the calibration counts (planner.calibration: quests of 5 minutes or more); measured: a kind it
    adjusts (gathering and farming; a trade's money comes in after the quest ends). The addon's
    ns.QuestRecord counts the same way (the rule comes in Data.lua: quest_cal)."""
    stats = {}
    for r in db.kv_get("quest_results") or []:
        k = r.get("kind") or "?"
        s = stats.setdefault(k, {"n": 0, "estimated": 0, "actual": 0, "minutes": 0, "cal_n": 0, "cal_est": 0,
                                 "cal_actual": 0, "measured": k in planner.MEASURED_KINDS})
        s["n"] += 1
        s["estimated"] += int(r.get("est") or 0)
        s["actual"] += int(r.get("actual") or 0)
        s["minutes"] += float(r.get("minutes") or 0)
        if float(r.get("minutes") or 0) >= planner.CALIBRATE_MIN_MINUTES:  # long enough to say something
            s["cal_n"] += 1
            s["cal_est"] += int(r.get("est") or 0)
            s["cal_actual"] += int(r.get("actual") or 0)
    return stats

"""Paths, constants, API credentials and per-user profile validation.

Two ways to run:
  local  - desktop/portable use. One profile ("local"); API credentials entered in the UI
           and saved to config.json next to the app.
  server - behind a reverse proxy (Docker + Caddy). Credentials come from environment
           variables, each friend gets their own profile keyed by the username the proxy
           passes in WOWGOLD_USER_HEADER.
"""
import copy
import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("WOWGOLD_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "wowgold.db"
CONFIG_PATH = Path(os.environ.get("WOWGOLD_CONFIG", DATA_DIR / "config.json"))
WEB_DIR = ROOT / "web"
VENDOR_ITEMS_PATH = ROOT / "wowgold" / "vendor_items.json"
VENDOR_STOCK_PATH = ROOT / "wowgold" / "vendor_stock.json"
CREATURE_DISPLAYS_PATH = ROOT / "wowgold" / "creature_displays.json.gz"
# the classic 1.12 creature numbers (tools/build_classic_creatures.py); "" = none (tests bring their own)
CLASSIC_CREATURES_PATH = os.environ.get("WOWGOLD_CLASSIC_CREATURES", str(ROOT / "wowgold" / "classic_creatures.json.gz"))
FOREVER_DATA_PATH = ROOT / "wowgold" / "forever_data.json"

MODE = os.environ.get("WOWGOLD_MODE", "local").lower()          # local | server
USER_HEADER = os.environ.get("WOWGOLD_USER_HEADER", "X-Remote-User")
REFRESH_MINUTES = float(os.environ.get("WOWGOLD_REFRESH_MINUTES", "10"))
BACKGROUND = False  # set by run.py --background (the silent copy started at log in)

# Overridable so the test suite can point everything at a local fake server.
API_BASE = os.environ.get("WOWGOLD_API_BASE")  # default: https://{region}.api.blizzard.com
OAUTH_URL = os.environ.get("WOWGOLD_OAUTH_URL", "https://oauth.battle.net/token")
WAGO_BASE = os.environ.get("WOWGOLD_WAGO_BASE", "https://wago.tools")
WAGO_PRODUCT = "wowf"  # wago.tools product name for the WoW: Forever client
FOREVER_CREATURES = 200_000  # WoW: Forever's own creatures have ids from here (no classic data on them)

# Forever has no realms: each Battle.net region runs one world per ruleset, split into
# shards/layers that all share that ruleset's auction houses. The region only decides
# which Blizzard API (us/eu/kr/tw) the data comes from.
REGIONS = {"us": "Americas & Oceania", "eu": "Europe", "kr": "Korea", "tw": "Taiwan"}
RULESETS = {2: "Normal", 1: "PvP", 3: "Roleplay", 15: "Roleplay PvP", 4: "Hardcore"}
# Shown until the live list (/data/wow/ruleset/index) has been downloaded. Hardcore isn't
# live yet; it appears automatically once Blizzard lists it.
DEFAULT_RULESET_IDS = [2, 1, 3, 15]
FACTIONS = ["alliance", "horde"]

# Blizzard has not documented which auction house belongs to which ruleset: every
# /data/wow/ruleset/{id}/auctions/ index lists the same 15 houses. This mapping comes
# from the community (Blizzard API forums, Nov 2026). The app checks each house's
# name against the faction on every refresh and warns if it looks wrong.
HOUSES = {
    1: {"alliance": 110, "horde": 113, "blackwater": 116},   # PvP
    2: {"alliance": 111, "horde": 114, "blackwater": 117},   # Normal
    4: {"alliance": 112, "horde": 115, "blackwater": 118},   # Hardcore
    3: {"alliance": 119, "horde": 120, "blackwater": 121},   # Roleplay
    15: {"alliance": 123, "horde": 124, "blackwater": 125},  # Roleplay PvP
}

# party members remembered: everyone in a raid but you (a raid counts as your party in game)
PARTY_MAX = 39

PROFILE_DEFAULTS = {
    "region": "us",
    "ruleset": 2,
    "faction": "alliance",
    "gold": 100,
    # [{"id": 171, "skill": 150}] - profession ids are Blizzard skill-line ids
    "professions": [],
    # Filled by "Import character": {"name","surname","level","known_recipes":[ids],"professions":[ids],
    # "class_id","race_id"} (class and race also from the in-game addon)
    "character": None,
    "use_known_recipes": True,
    "faction_cut": 0.05,
    "blackwater_cut": 0.15,
    # auction deposit, as a share of the item's vendor sell price for a 24h posting
    # (measured in Forever: faction 60%, Blackwater 300%; scales with auction length)
    "deposit_faction": 0.60,
    "deposit_blackwater": 3.00,
    "post_hours": 24,
    # each tab's own minimums: leaves out what makes less than min profit (gold) in all, or
    # less than min return (profit / what you spend)
    "crafting_min_profit": 1.0,
    "crafting_min_roi": 0.15,
    "deals_min_profit": 1.0,
    "deals_min_roi": 0.15,
    "plan_min_profit": 1.0,
    "plan_min_roi": 0.15,
    "max_crafts": 20,
    "history_days": 3,
    # date filter for every view: "all" (the usual windows up to the newest snapshot), the last
    # 24h / 3 / 7 days before the newest snapshot, or "custom" from/to (unix times)
    "date_range": {"preset": "all", "from": None, "to": None},
    # a creature the in-game addon should lead you to (set from the Encyclopedia / Farming tabs)
    "track": None,
    "watchlist": [],  # item keys starred in the Market tab
    # also collect the other faction's auction house: Blackwater buyers are mostly the other
    # faction, so its prices cap what Blackwater sells for and check suspicious "sales"
    "track_other_faction": True,
    "alerts": [],     # [{"id","key","house","kind":"below|above|buy_signal|supply_below","value"}]
    # materials you already have ({item id: units}; the in-game addon fills it from your bags
    # and bank) and how crafting values them: "market" = what selling them raw would net you
    # (the real cost of using them), "free" = nothing
    "own_materials": {},
    # the ones you added or changed by hand in My Character ({item id: when}): they stay until the
    # addon sees that item in your bags or bank (then its count wins)
    "own_manual": {},
    "own_value": "market",
    # party members (imported by name through Blizzard's profile API, or seen by the addon, up to
    # PARTY_MAX):
    # [{"name","surname","level","professions":[{"id","skill"}],"imported_at","source"}]
    "party": [],
    # where your character is (from the in-game addon): {"map_id","x","y","zone","ts"}
    "location": None,
    # each tab's competition: the share of nodes (and respawning creatures) other players get to first
    "gathering_competition": 0.5,
    "farming_competition": 0.5,
    "enemies_competition": 0.5,
    # creatures you kill an hour, for skinning: 0 = measured from your fights (KILL_RATE until
    # the addon has timed enough of them)
    "kill_rate": 0,
    # the first-start setup (ruleset, faction, API key) was done or skipped: a new profile sees it
    # once (profiles saved before it existed are marked done by db.py's migration)
    "setup_done": False,
    # the item view's sections, each with its switch (Settings -> Item view; the addon has its own)
    "item_used_in": True,       # Used in: the recipes it goes into
    "item_descriptions": True,  # its game text, else a line of plain facts
    "item_drops_in": True,      # Drops in: where it drops, zone by zone
}
ITEM_VIEW_SWITCHES = ("item_used_in", "item_descriptions", "item_drops_in")

KILL_RATE = 40  # kills an hour, for skinning, until your own are measured
MIN_TABS = ("crafting", "deals", "plan")                  # tabs with their own Min profit and Min return
COMPETITION_TABS = ("gathering", "farming", "enemies")    # tabs with their own Competition
# the shared settings the tabs used to read (profiles saved before each tab had its own)
LEGACY_SHARED = {"min_profit_gold": [f"{t}_min_profit" for t in MIN_TABS],
                 "min_roi": [f"{t}_min_roi" for t in MIN_TABS],
                 "node_competition": [f"{t}_competition" for t in COMPETITION_TABS]}

LIVE_SECONDS = 2 * 3600  # newest snapshot older than this: the data is shown as not live
DATE_PRESETS = {"all": None, "24h": 1, "3d": 3, "7d": 7, "custom": None}  # days before the newest snapshot

_lock = threading.Lock()


def _read():
    try:
        return json.loads(CONFIG_PATH.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def guard(path):
    """While tests run (WOWGOLD_TESTING), refuse to touch the real data folder: it holds the
    user's API key, profile and price history."""
    if os.environ.get("WOWGOLD_TESTING"):
        real = (ROOT / "data").resolve()
        target = Path(path).resolve()
        if target == real or real in target.parents:
            raise RuntimeError(f"tests must not use the real data folder ({target})")


def credentials():
    cfg = _read()
    cid = os.environ.get("BLIZZARD_CLIENT_ID") or cfg.get("client_id") or ""
    secret = os.environ.get("BLIZZARD_CLIENT_SECRET") or cfg.get("client_secret") or ""
    return cid.strip(), secret.strip()


def save_credentials(client_id, client_secret):
    guard(CONFIG_PATH)
    with _lock:
        cfg = _read()
        cfg["client_id"] = client_id.strip()
        cfg["client_secret"] = client_secret.strip()
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2))
        try:
            os.chmod(tmp, 0o600)  # holds the API secret
        except OSError:
            pass
        tmp.replace(CONFIG_PATH)


def migrate_profile(p):
    """A profile saved before each tab had its own minimums and competition: every tab starts
    from the old shared value. Once: the shared keys aren't saved again."""
    p = dict(p or {})
    old_style = any(old in p for old in LEGACY_SHARED) and not any(
        k in p for new in LEGACY_SHARED.values() for k in new)
    for old, new in LEGACY_SHARED.items():
        if old in p:
            for k in new:
                p.setdefault(k, p[old])
    if old_style and p.get("kill_rate") == KILL_RATE:
        p["kill_rate"] = 0  # the old fixed default: measure yours instead
    return p


def for_tab(p, tab):
    """The profile as one tab sees it: that tab's minimums and competition under the names the
    maths reads (min_profit_gold, min_roi, node_competition). Tabs without their own take the
    Plan's minimums and Gathering's competition."""
    m = tab if tab in MIN_TABS else "plan"
    c = tab if tab in COMPETITION_TABS else "gathering"
    return dict(p, min_profit_gold=p[f"{m}_min_profit"], min_roi=p[f"{m}_min_roi"],
                node_competition=p[f"{c}_competition"])


def stored(p):
    """What's saved of a profile: its own keys (not the per-tab views for_tab adds)."""
    return {k: v for k, v in p.items() if k in PROFILE_DEFAULTS}


def newest_level(*levels):
    """A character's level from several sources (Blizzard's copy, the addon's reads): the highest,
    since a level never goes down."""
    have = [v for v in levels if isinstance(v, int) and not isinstance(v, bool) and v > 0]
    return max(have) if have else None


def kill_rate(p, combat=None, level=None):
    """Creatures you kill an hour, for skinning: your setting, or measured from your fights
    (the addon times them: fight length and the time between kills) once it has timed ten."""
    if p.get("kill_rate"):
        return p["kill_rate"]
    if combat and (combat.get("kills") or 0) >= 10 and level:
        from . import farming
        fight = farming.fight_seconds(level, level, combat.get("ratio") or 1.0)
        per = farming.kill_seconds(fight, farming.LOOT_SECONDS + farming.SKIN_SECONDS, farming.MEASURED_WALK_S, combat)
        if per > 0:
            return max(1, min(400, round(3600 / per)))
    return KILL_RATE


def validate_profile(p):
    s = copy.deepcopy(PROFILE_DEFAULTS)
    s.update({k: v for k, v in migrate_profile(p).items() if k in PROFILE_DEFAULTS})
    s["region"] = s["region"] if s.get("region") in REGIONS else "us"
    try:
        s["ruleset"] = int(s.get("ruleset"))
    except (TypeError, ValueError):
        s["ruleset"] = 2
    if s["ruleset"] not in HOUSES:
        s["ruleset"] = 2
    s["faction"] = s["faction"] if s.get("faction") in FACTIONS else "alliance"

    def num(key, lo, hi, cast=float):
        try:
            s[key] = min(hi, max(lo, cast(s.get(key))))
        except (TypeError, ValueError):
            s[key] = PROFILE_DEFAULTS[key]

    num("gold", 0, 10_000_000)
    num("faction_cut", 0, 0.9)
    num("blackwater_cut", 0, 0.9)
    num("deposit_faction", 0, 10)
    num("deposit_blackwater", 0, 10)
    num("post_hours", 1, 48, int)
    for t in MIN_TABS:
        num(f"{t}_min_profit", 0, 1_000_000)
        num(f"{t}_min_roi", 0, 100)
    num("max_crafts", 1, 10_000, int)
    num("history_days", 1, 14, int)
    dr = s.get("date_range") if isinstance(s.get("date_range"), dict) else {}
    preset = dr.get("preset") if dr.get("preset") in DATE_PRESETS else "all"
    lo, hi = (dr.get("from"), dr.get("to")) if preset == "custom" else (None, None)
    lo = int(lo) if isinstance(lo, (int, float)) and lo > 0 else None
    hi = int(hi) if isinstance(hi, (int, float)) and hi > 0 else None
    if lo and hi and lo > hi:
        lo, hi = hi, lo
    s["date_range"] = {"preset": preset if preset != "custom" or lo or hi else "all", "from": lo, "to": hi}

    profs, seen = [], set()
    for p in s.get("professions") or []:
        try:
            pid, skill = int(p["id"]), int(p.get("skill") or 0)
        except (TypeError, ValueError, KeyError):
            continue
        if pid not in seen:
            seen.add(pid)
            profs.append({"id": pid, "skill": max(0, min(skill, 1000))})
    s["professions"] = profs[:12]
    c = s.get("character")
    if not isinstance(c, dict):
        s["character"] = None
    else:
        s["character"] = {
            "name": str(c.get("name") or "")[:40], "surname": str(c.get("surname") or "")[:40],
            "level": c.get("level") if isinstance(c.get("level"), int) else None,
            "known_recipes": [int(x) for x in (c.get("known_recipes") or []) if str(x).isdigit()][:5000],
            "professions": [int(x) for x in (c.get("professions") or []) if str(x).isdigit()][:12],
            "imported_at": c.get("imported_at") if isinstance(c.get("imported_at"), int) else None,
            # how new each source is (the newest wins per field): Blizzard's copy is as of the
            # character's last login (api_asof); the addon's as of when it last saw you (seen)
            "api_asof": c.get("api_asof") if isinstance(c.get("api_asof"), int) else None,
            "seen": c.get("seen") if isinstance(c.get("seen"), int) else None,
            "ruleset": c.get("ruleset") if c.get("ruleset") in HOUSES else None,
            "ruleset_name": str(c.get("ruleset_name") or "")[:40] or None,
            "faction": c.get("faction") if c.get("faction") in FACTIONS else None,
            # class and race ids (the game's): which quests you can take
            "class_id": c.get("class_id") if isinstance(c.get("class_id"), int) and 0 < c["class_id"] < 128 else None,
            "race_id": c.get("race_id") if isinstance(c.get("race_id"), int) and 0 < c["race_id"] < 128 else None,
        }
    t = s.get("track")
    s["track"] = ({"kind": "creature", "id": int(t["id"]), "name": str(t.get("name") or "")[:60],
                   "ts": int(t.get("ts") or 0)}
                  if isinstance(t, dict) and t.get("kind") == "creature" and str(t.get("id", "")).isdigit() else None)
    s["use_known_recipes"] = bool(s.get("use_known_recipes"))
    s["setup_done"] = s.get("setup_done") is True
    s["track_other_faction"] = bool(s.get("track_other_faction", True))
    for k in ITEM_VIEW_SWITCHES:
        s[k] = bool(s.get(k, True))
    alerts = []
    for a in (s.get("alerts") or [])[:200]:
        try:
            kind = a["kind"] if a.get("kind") in ALERT_KINDS else None
            if kind:
                alerts.append({"id": str(a.get("id") or "")[:20], "key": str(a["key"])[:64],
                               "house": a["house"] if a.get("house") in ("blackwater", "other") else "home",
                               "kind": kind, "value": float(a.get("value") or 0), "name": str(a.get("name") or "")[:80]})
        except (KeyError, TypeError, ValueError):
            continue
    s["alerts"] = alerts
    s["watchlist"] = [str(k)[:64] for k in (s.get("watchlist") or []) if k][:500]
    owned = {}
    if isinstance(s.get("own_materials"), dict):
        for k, v in list(s["own_materials"].items())[:2000]:
            try:
                iid, qty = int(k), int(v)
            except (TypeError, ValueError):
                continue
            if iid > 0 and qty > 0:
                owned[str(iid)] = min(qty, 10_000_000)
    s["own_materials"] = owned
    manual = s.get("own_manual") if isinstance(s.get("own_manual"), dict) else {}
    s["own_manual"] = {k: int(v) for k, v in manual.items() if k in owned and isinstance(v, (int, float))}
    s["own_value"] = "free" if s.get("own_value") == "free" else "market"
    for t in COMPETITION_TABS:
        num(f"{t}_competition", 0, 0.95)
    num("kill_rate", 0, 400, int)
    party = []
    for m in (s.get("party") or [])[:PARTY_MAX]:
        if not isinstance(m, dict) or not str(m.get("name") or "").strip():
            continue
        profs = []
        for x in m.get("professions") or []:
            try:
                profs.append({"id": int(x["id"]), "skill": max(0, min(int(x.get("skill") or 0), 1000))})
            except (TypeError, ValueError, KeyError):
                continue
        known = m.get("known_recipes")  # (None: not read from Blizzard's API; their skill decides)
        party.append({"name": str(m["name"]).strip()[:40], "surname": str(m.get("surname") or "").strip()[:40],
                      "level": m.get("level") if isinstance(m.get("level"), int) else None,
                      "professions": profs[:12],
                      "known_recipes": [int(x) for x in known if str(x).isdigit()][:5000]
                      if isinstance(known, list) else None,
                      "imported_at": m.get("imported_at") if isinstance(m.get("imported_at"), int) else None,
                      "source": m.get("source") if m.get("source") in ("api", "manual", "addon") else "manual"})
    s["party"] = party
    loc = s.get("location")
    if isinstance(loc, dict) and isinstance(loc.get("map_id"), int):
        s["location"] = {"map_id": loc["map_id"], "zone": str(loc.get("zone") or "")[:60],
                         "x": loc.get("x") if isinstance(loc.get("x"), (int, float)) else None,
                         "y": loc.get("y") if isinstance(loc.get("y"), (int, float)) else None,
                         "ts": loc.get("ts") if isinstance(loc.get("ts"), int) else None}
    else:
        s["location"] = None
    # what the maths reads when no tab is named: the Plan's minimums and Gathering's competition
    return for_tab(s, "plan")


ALERT_KINDS = ("below", "above", "buy_signal", "supply_below")


def houses_for(profile, other=False):
    """{'home': your faction's house, 'blackwater': the neutral house} (+ 'other': the other
    faction's house when other=True) for a profile."""
    m = HOUSES[profile["ruleset"]]
    out = {"home": m[profile["faction"]], "blackwater": m["blackwater"]}
    if other:
        out["other"] = m["horde" if profile["faction"] == "alliance" else "alliance"]
    return out

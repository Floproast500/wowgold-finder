"""Application state: per-user profiles, background refresh jobs and cached analyses.

Market data is shared: the refresh job downloads every auction house that any profile
uses (its faction house + Blackwater). Profiles (professions, gold, faction...) are
per user.
"""
import collections
import json
import os
import threading
import time
import traceback
import urllib.parse

from . import (addon, alerts, analysis, auctions, bestiary, charts, config, containers, farming, feed,
               foreverdb, gathering, itemview, learned, papertrade, places, planner, questtime, service, snapshot,
               staticdata, terrain, travel, trends, updater, world)
from .blizzard import ApiError, AuthError, BlizzardClient
from .db import DB

ACTIVE_PROFILE_DAYS = 30  # stop tracking houses of profiles unused this long
PUBLISH_GRACE = 60        # seconds after a house's usual publish time to check for it
OVERDUE_RETRY = 120       # while a snapshot is late, check this often...
OVERDUE_WINDOW = 20 * 60  # ...for this long, then go back to the normal interval
CHARACTER_REFRESH = 30 * 60    # re-read imported characters' professions this often
PARTY_REFRESH = 6 * 3600       # ...and party members' (less often: they're someone else's)
ADDON_CHECK_SECONDS = 60       # look for new addon SavedVariables this often
OPEN_DATA_CHECK_SECONDS = 3600  # without API keys: check this often for game data that needs none
RANK_NAMES = {150: "Journeyman", 225: "Expert", 300: "Artisan"}  # the rank that raises your maximum to this


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"running": False, "name": None, "message": "", "done": 0, "total": 0,
                      "error": None, "finished_at": None}

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def update(self, **kw):
        with self.lock:
            self.state.update(kw)


analysis.GATHERABLE.update(gathering.gatherable_item_ids())


# ---- your character: Blizzard's copy and the addon's, the newest wins per field ----------------

def api_asof(profile):
    """When Blizzard's copy of a character is from: its last login (the API's data is a logout
    behind while you play), or 0 when it doesn't say (then anything the addon saw is newer)."""
    ts = profile.get("last_login_timestamp") if isinstance(profile, dict) else None
    return int(ts // 1000) if isinstance(ts, (int, float)) and ts > 0 else 0


def merge_api(p, c, prof, profs, known):
    """Blizzard's copy of your imported character (prof, profs, known recipes) merged with the
    profile -> (professions, {level, known_recipes, professions}). The newest wins per field: when
    the addon saw you after the copy was made (c["seen"] >= its last login), your skills stay as
    the addon read them (never lower: the hourly check used to turn Mining 183 back into 175 until
    the next /reload), professions learned since stay and the recipes add up. An older addon read:
    Blizzard's skills and recipes. Your level never goes down; professions you added by hand stay."""
    addon_newer = bool(c.get("seen")) and c["seen"] >= (api_asof(prof) or 0)
    cur = {x["id"]: x["skill"] for x in p["professions"]}
    api_ids = {x["id"] for x in profs}
    out = [{"id": x["id"], "skill": max(x["skill"], cur.get(x["id"], 0)) if addon_newer else x["skill"]}
           for x in profs]
    dropped = set() if addon_newer else set(c.get("professions") or [])  # gone from Blizzard's newer copy
    out += [x for x in p["professions"] if x["id"] not in api_ids and x["id"] not in dropped]
    recipes = sorted(set(known) | set(c.get("known_recipes") or [])) if addon_newer else sorted(set(known))
    ids = sorted(api_ids | (set(c.get("professions") or []) if addon_newer else set()))
    return out, {"level": config.newest_level(prof.get("level"), c.get("level")), "known_recipes": recipes,
                 "professions": ids}


class App:
    def __init__(self):
        # first start: no database yet -> the price history that ships with the app (dated, so
        # it never passes for live prices). Tests only use one they point to themselves. With the
        # shared prices on, they bring the past 7 days instead, and the copy that ships with the
        # app is only for a first start without internet (feed.sync falls back to it).
        if not feed.API and (not os.environ.get("WOWGOLD_TESTING") or os.environ.get("WOWGOLD_SNAPSHOT_DIR")):
            try:
                snapshot.restore_if_missing(config.DB_PATH)
            except Exception:  # noqa: BLE001 - an empty database still works
                traceback.print_exc()
        self.db = DB(config.DB_PATH)
        # what the addon learned in game (loot, trainer and merchant lists, item facts), shipped with the
        # app: merged when it's newer than the one merged last. Tests only merge one they point to.
        pack = os.environ.get("WOWGOLD_LEARNED_PACK")
        if pack or not os.environ.get("WOWGOLD_TESTING"):
            try:
                learned.merge_pack(self.db, pack or learned.PACK_PATH)
            except Exception:  # noqa: BLE001 - the app works without it
                traceback.print_exc()
        self.job = Job()
        self._cache = collections.OrderedDict()  # small LRU of computed analyses
        self._cache_keep = 0  # the most results any caller asked to keep
        self._cache_lock = threading.Lock()
        self._inflight = {}
        self._clients = {}
        self._clients_lock = threading.Lock()
        self._unsaved = None  # unsaved_defaults()
        self.last_auto = 0
        self.pending_refresh = False
        self.last_addon_check = 0
        self.last_open_check = 0
        self.next_feed_at = 0  # the shared prices: checked right after startup, then at :13, :33 and :53
        self.pending_update = False
        self.restart_hook = None  # set by the server: restarts the app into new code
        self._stop = threading.Event()

    # ---- profiles --------------------------------------------------------------------
    def profile(self, user):
        raw = self.db.scalar("SELECT data FROM profiles WHERE user=?", (user,))
        return config.validate_profile(json.loads(raw) if raw else self.unsaved_defaults())

    def unsaved_defaults(self):
        """A profile nobody has saved yet (a fresh install): the region and ruleset of the price
        history that came with the app, so the Market and the addon show it from the first start."""
        if self._unsaved is None:
            seen = collections.Counter()
            for region, hid in self.db.q("SELECT DISTINCT region, house_id FROM snapshots"):
                for rs, m in config.HOUSES.items():
                    if hid in (m["alliance"], m["horde"]):
                        seen[(region, rs)] += 1
            best = seen.most_common(1)[0][0] if seen else None
            self._unsaved = {"region": best[0], "ruleset": best[1]} if best else {}
        return dict(self._unsaved)

    def save_profile(self, user, changes):
        current = self.profile(user)
        changes = dict(changes)
        for old, new in config.LEGACY_SHARED.items():  # an old shared setting: every tab's
            if old in changes:
                for k in new:
                    changes.setdefault(k, changes[old])
        if "own_materials" in changes and "own_manual" not in changes:
            # materials set by hand (My Character): each added or changed one stays until the addon
            # sees that item in your bags or bank (addon.import_saved); removed ones lose their mark
            was, marks = current["own_materials"], dict(current["own_manual"])
            now = int(time.time())
            for k, v in config.validate_profile(dict(current, own_materials=changes["own_materials"]))["own_materials"].items():
                if was.get(k) != v:
                    marks[k] = now
            changes["own_manual"] = marks
        current.update({k: v for k, v in changes.items() if k in config.PROFILE_DEFAULTS})
        p = config.validate_profile(current)
        self.db.x("INSERT OR REPLACE INTO profiles VALUES (?,?,?)", (user, json.dumps(config.stored(p)), int(time.time())))
        return p

    def touch_profile(self, user):
        self.db.x("UPDATE profiles SET updated_at=? WHERE user=?", (int(time.time()), user))

    def active_profiles(self):
        """Profiles whose auction houses are collected. On your own PC that's always your
        saved profile (background collection may run for weeks without the page open);
        only a shared server drops profiles nobody has used for a month."""
        if config.MODE == "server":
            since = time.time() - ACTIVE_PROFILE_DAYS * 86400
            rows = self.db.q("SELECT data FROM profiles WHERE updated_at>=?", (since,))
        else:
            rows = self.db.q("SELECT data FROM profiles")
        profiles = [config.validate_profile(json.loads(r[0])) for r in rows]
        return profiles or [config.validate_profile(self.unsaved_defaults())]

    def tracked(self):
        """{region: {(ruleset, house_id)}} for every active profile."""
        out = {}
        for p in self.active_profiles():
            for hid in config.houses_for(p, other=p["track_other_faction"]).values():
                out.setdefault(p["region"], set()).add((p["ruleset"], hid))
        return out

    # ---- API clients (one per region, so the access token is reused) -------------------
    def client(self, region):
        cid, secret = config.credentials()
        if not cid or not secret:
            raise AuthError(401, config.OAUTH_URL, "- add your Blizzard API credentials in Settings")
        with self._clients_lock:
            c = self._clients.get(region)
            if not c or (c.client_id, c.client_secret) != (cid, secret):
                # tokens last 24h; the client renews them before expiry and on any 401
                c = BlizzardClient(cid, secret, region, locale="en_US")
                self._clients[region] = c
            return c

    def token_info(self):
        with self._clients_lock:
            infos = [c.token_info() for c in self._clients.values()]
        infos = [i for i in infos if i]
        return max(infos, key=lambda i: i["issued_at"]) if infos else None

    # ---- jobs ------------------------------------------------------------------------
    def start(self, name, fn, *args):
        with self.job.lock:
            if self.job.state["running"]:
                return False
            self.job.state.update(running=True, name=name, message="Starting...", done=0, total=0,
                                  error=None)
        threading.Thread(target=self._run, args=(name, fn, args), daemon=True).start()
        return True

    # ---- updates ---------------------------------------------------------------------------
    def request_update(self):
        """Install the newest release now, or right after the running job finishes."""
        if not self.start("Updating the app", self.install_update):
            self.pending_update = True

    def install_update(self):
        """Download, check, try and install the newest release (the app and the addon), then
        restart into it. Your data/ folder is never touched."""
        st = addon.status(self.db) if config.MODE != "server" else {}
        wow = st.get("path") if st.get("installed") else None
        result = updater.install(self.db, progress=lambda msg: self.job.update(message=msg, done=0, total=0),
                                 wow_root=wow)
        self.job.update(message=f"Updated to {result['to']}: restarting")
        if self.restart_hook:
            threading.Timer(1.0, self.restart_hook).start()
        return result

    def check_update(self, force=False):
        try:
            return updater.check(self.db, force=force)
        except Exception:  # noqa: BLE001 - never let an update check break anything
            traceback.print_exc()
            return None

    def request_refresh(self):
        """Start a refresh now, or right after the running job finishes."""
        if not self.start("Refreshing auction data", self.refresh):
            self.pending_refresh = True

    def _run(self, name, fn, args):
        try:
            fn(*args)
            self.job.update(message="Done", error=None)
        except AuthError as e:
            self.job.update(error=f"Login to the Blizzard API failed {e}")
        except ApiError as e:
            self.job.update(error=f"Blizzard API error: {e}")
        except Exception as e:  # noqa: BLE001 - shown in the UI
            traceback.print_exc()
            self.job.update(error=f"{type(e).__name__}: {e}")
        finally:
            # no cache clearing needed: cached results are keyed on the snapshot they came from
            self.job.update(running=False, finished_at=int(time.time()))
            if self.pending_update:
                self.pending_update = False
                self.request_update()
            elif self.pending_refresh:
                self.pending_refresh = False
                self.start("Refreshing auction data", self.refresh)

    def _progress(self, label):
        def cb(done, total):
            self.job.update(message=label, done=done, total=total)
        return cb

    def refresh(self):
        """Download new auction snapshots for every tracked house, then make sure the game data
        (professions, recipes, item names/prices) needed to analyse them exists. Without an API
        key, the shared prices are the only source: this checks them instead (with a key they are
        checked at :13, :33 and :53, and only fill gaps)."""
        tracked = self.tracked()
        profiles = self.active_profiles()
        keep = {k for prof in profiles for k in prof["watchlist"]}
        cid, secret = config.credentials()
        if not (cid and secret):
            self.sync_feed(tracked, keep, has_key=False)
            self.after_new_data(tracked)
            return
        for region, houses in sorted(tracked.items()):
            client = self.client(region)
            self.job.update(message=f"Checking {region.upper()} auction houses", done=0, total=0)
            ruleset = next(iter(houses))[0]
            try:
                live = client.get_json("/data/wow/ruleset/index", "dynamic").get("rulesets") or []
                ids = [r["id"] for r in live if r.get("id") in config.HOUSES]
                if ids:
                    self.db.kv_set(f"rulesets:{region}", ids)
                self.db.kv_set(f"house_index:{region}", auctions.fetch_house_index(client, ruleset))
            except ApiError as e:
                if e.status in (401, 403):
                    raise
            for rs, hid in sorted(houses):
                auctions.refresh_house(client, self.db, region, rs, hid, keep=keep,
                                       progress=lambda msg: self.job.update(message=msg, done=0, total=0))
            self.db.kv_set(f"last_refresh:{region}", int(time.time()))
        auctions.prune_untracked(self.db, {(reg, hid) for reg, hs in tracked.items() for _rs, hid in hs})

        region = sorted(tracked)[0]
        client = self.client(region)
        prof_ids = sorted({p["id"] for prof in profiles for p in prof["professions"]})
        self.sync_static(client, prof_ids)

        ids = set(staticdata.vendor_item_ids()) | staticdata.referenced_item_ids(self.db)
        for reg, houses in tracked.items():
            for _rs, hid in houses:
                ids.update(auctions.house_item_ids(self.db, reg, hid))
        for r in staticdata.load_recipes(self.db, [p["id"] for p in staticdata.professions(self.db)]):
            ids.update(x for x in (r["crafted_item"], r["alliance_item"], r["horde_item"]) if x)
            ids.update(rid for rid, _q in r["reagents"])
        if staticdata.missing_item_ids(self.db, ids):
            staticdata.sync_items(client, self.db, ids, progress=self._progress("Looking up item names & vendor prices"))
        self.db.kv_set("last_refresh", int(time.time()))
        try:
            self.update_characters()
        except Exception:  # noqa: BLE001 - never let this stop price collection
            traceback.print_exc()
        self.after_new_data(tracked)
        try:  # the item text older answers didn't keep: a share each hour, after the new prices are out
            self.job.update(message="Looking up item descriptions", done=0, total=0)
            staticdata.backfill_item_text(client, self.db, ids, log=print)
        except Exception:  # noqa: BLE001 - never let this stop price collection
            traceback.print_exc()

    def sync_feed(self, tracked=None, keep=None, has_key=None):
        """Fill hours of the past 7 days this copy lacks from the shared prices (when they're on).
        -> snapshots added. Never raises: the status shows what went wrong."""
        if not feed.enabled(self.db):
            return 0
        tracked = self.tracked() if tracked is None else tracked
        if not self.db.scalar("SELECT 1 FROM profiles LIMIT 1") and not self.db.scalar("SELECT 1 FROM snapshots LIMIT 1"):
            tracked = None  # a new install: everything they have (your first profile then defaults to it)
        if keep is None:
            keep = {k for prof in self.active_profiles() for k in prof["watchlist"]}
        if has_key is None:
            has_key = all(config.credentials())
        self.job.update(message="Shared prices: checking for new hours", done=0, total=0)
        try:
            added = feed.sync(self.db, tracked, keep=keep, has_key=has_key,
                              progress=lambda msg: self.job.update(message=msg, done=0, total=0))
        except Exception:  # noqa: BLE001 - feed.sync records its own errors; never stop the refresh
            traceback.print_exc()
            return 0
        if added:
            self._unsaved = None  # a new install's region and ruleset can now come from these prices
        if not has_key and (feed.status(self.db).get("ok_at") or 0) >= time.time() - 600:
            self.db.kv_set("last_refresh", int(time.time()))  # without a key, this was the check
        return added

    def refresh_feed(self):
        """At :13, :33 and :53: the shared prices only (your own key's checks run on their own times)."""
        tracked = self.tracked()
        if self.sync_feed(tracked):
            self.after_new_data(tracked)

    def after_new_data(self, tracked):
        """After new auction data: your own purchases out of the sales, terrain, and (only when new
        snapshots arrived) alerts, paper trades and the addon's data."""
        auctions.apply_own_buys(self.db)  # your purchases the addon saved aren't other people's demand
        if all(config.credentials()):
            self.sync_terrain()
        stamp = json.dumps({f"{r}:{h}": self._snapshot_ts(r, h) for r, hs in tracked.items() for _rs, h in hs})
        if stamp != self.db.kv_get("alerts_stamp"):  # only when new auction data arrived
            self.job.update(message="Checking alerts and patterns", done=0, total=0)
            alerts.after_refresh(self)
            self.job.update(message="Paper-trading the Plan", done=0, total=0)
            papertrade.after_refresh(self)
            self.db.kv_set("alerts_stamp", stamp)
            self.sync_addon()

    def open_data_due(self):
        """(client tables due, forever-db due): the game data that needs no Blizzard API login."""
        meta = self.db.kv_get("thresholds_meta") or {}
        # also refresh right away when a newer app version added client tables still empty here
        missing_extras = any(not self.db.scalar(f"SELECT COUNT(*) FROM {t}", default=0)
                             for t in ("recipe_meta", "bonus_names", "no_disenchant", "no_vendor", "client_items"))
        # (1.12: every item that teaches a recipe, not only the first)
        missing_extras = missing_extras or bool(self.db.scalar(
            "SELECT 1 FROM recipe_meta WHERE teach_item IS NOT NULL AND teach_items IS NULL LIMIT 1"))
        # (1.12.1: the skill each recipe item needs)
        missing_extras = missing_extras or not self.db.scalar(
            "SELECT 1 FROM client_items WHERE skill_rank IS NOT NULL LIMIT 1")
        # (1.13: each item's flavor text and slot, for the item view's description)
        missing_extras = missing_extras or not self.db.scalar(
            "SELECT 1 FROM client_items WHERE inv_type IS NOT NULL LIMIT 1")
        stale = meta.get("fetched_at", 0) < time.time() - staticdata.THRESHOLD_REFRESH_DAYS * 86400
        vendor_flags_missing = not self.db.kv_get("no_vendor_checked")  # added in 1.7.2: fetch right away
        client = stale or vendor_flags_missing or (missing_extras and meta.get("extras_checked", 0) < time.time() - 86400)
        return bool(client), foreverdb.needs_sync(self.db)

    def sync_open_data(self, force=False):
        """The game client's tables (wago.tools: skill levels, item names, vendor prices) and
        forever-db (creatures, quests, places, loot) when due: neither needs a Blizzard login, so a
        new install has them before you add API keys."""
        try:
            client, fdb = self.open_data_due()
        except Exception:  # noqa: BLE001 - checked again next time
            traceback.print_exc()
            client, fdb = True, False
        try:
            if force or client:
                self.job.update(message="Loading recipe skill levels (wago.tools)", done=0, total=0)
                staticdata.sync_skill_thresholds(self.db, force=True)
            self.db.kv_set("thresholds_error", None)
        except Exception as e:  # noqa: BLE001 - optional data source
            self.db.kv_set("thresholds_error", str(e))
        if force or fdb:
            self.job.update(message="Downloading community game data (forever-db)", done=0, total=0)
            foreverdb.sync(self.db, force=force)

    def refresh_open(self):
        """Without a Blizzard login: the game data that needs none, then the addon's data."""
        self.sync_open_data()
        self.sync_addon()

    def sync_static(self, client, prof_ids, force=False):
        if force or not self.db.scalar("SELECT COUNT(*) FROM professions"):
            self.job.update(message="Loading profession list", done=0, total=0)
            staticdata.sync_professions(client, self.db)
        self.sync_open_data(force)
        listed = {r[0]: r[1] for r in self.db.q("SELECT profession_id, recipe_count FROM profession_sync")}
        stored = {r[0]: r[1] for r in self.db.q("SELECT profession_id, COUNT(*) FROM recipes GROUP BY profession_id")}
        names = {p["id"]: p["name"] for p in staticdata.professions(self.db)}
        # your professions first, then every other one (recipe items, reagents and recipe sources
        # everywhere in the app: drops, vendors, quest rewards)
        for pid in list(prof_ids) + sorted(set(names) - set(prof_ids)):
            # (re)sync when never synced, or when some recipe downloads failed last time
            if (force and pid in prof_ids) or pid not in listed or stored.get(pid, 0) < listed[pid]:
                if pid not in names:
                    continue  # e.g. a profession the addon reported that Blizzard's API doesn't list
                label = f"Loading {names.get(pid, 'profession')} recipes"
                self.job.update(message=label, done=0, total=0)
                staticdata.sync_recipes(client, self.db, pid, progress=self._progress(label), force=force)
        # quests forever-db has no XP for: what Blizzard's API says they give
        label = "Loading quest rewards"
        self.job.update(message=label, done=0, total=0)
        staticdata.sync_quest_rewards(client, self.db, progress=self._progress(label))

    def resync_static(self):
        profiles = self.active_profiles()
        prof_ids = sorted({p["id"] for prof in profiles for p in prof["professions"]})
        self.sync_static(self.client(profiles[0]["region"]), prof_ids, force=True)

    def fetch_character(self, region, name, surname, regions=None):
        """Read a character from Blizzard's profile API: (region, profile json, professions
        [{"id","skill"}], known recipe ids). Characters only exist in their account's region,
        so the given one is tried first, then the rest. Raises LookupError if not found."""
        slug = urllib.parse.quote(f"{name.strip()}-{surname.strip()}".lower())
        profile = None
        for reg in [region] + [r for r in (regions or config.REGIONS) if r != region]:
            try:
                profile = self.client(reg).get_json(f"/profile/wow/character/{slug}", "profile")
                region = reg
                break
            except ApiError as e:
                if e.status != 404:
                    raise
        if profile is None:
            raise LookupError(
                f"Character '{name} {surname}' wasn't found. Check the spelling of both names. Characters "
                "appear in Blizzard's API from level 10, a while after you log out.")
        profs = self.client(region).get_json(f"/profile/wow/character/{slug}/professions", "profile")
        out, known = [], []
        for group in ("primaries", "secondaries"):
            for entry in profs.get(group) or []:
                pid = (entry.get("profession") or {}).get("id")
                if not pid:
                    continue
                skill = entry.get("skill_points") or 0
                for t in entry.get("tiers") or []:
                    skill = max(skill, t.get("skill_points") or 0)
                    known += [r["id"] for r in t.get("known_recipes") or [] if r.get("id")]
                out.append({"id": pid, "skill": skill})
        return region, profile, out, sorted(set(known))

    def import_character(self, user, name, surname):
        """Read a character's faction, ruleset, professions, skill and known recipes.
        Runs inside the request (two API calls); recipe downloads happen in the background.
        The same character again: what the addon saw since Blizzard's copy stays (merge_api)."""
        p = self.profile(user)
        region, profile, profs, known = self.fetch_character(p["region"], name, surname)
        new = {"region": region, "professions": profs, "use_known_recipes": True}
        faction = ((profile.get("faction") or {}).get("type") or "").lower()
        if faction in config.FACTIONS:
            new["faction"] = faction
        rs = (profile.get("ruleset") or {}).get("id")
        if rs in config.HOUSES:
            new["ruleset"] = rs
        new["character"] = {
            "name": profile.get("name") or name, "surname": profile.get("surname") or surname,
            "level": profile.get("level"), "known_recipes": known,
            "professions": [x["id"] for x in profs], "imported_at": int(time.time()),
            "api_asof": api_asof(profile),
            "ruleset": rs if rs in config.HOUSES else None,
            "ruleset_name": (profile.get("ruleset") or {}).get("name"),
            "faction": faction if faction in config.FACTIONS else None,
            "class_id": (profile.get("character_class") or {}).get("id"), "race_id": (profile.get("race") or {}).get("id"),
        }
        before = p.get("character") or {}
        if str(before.get("name") or "").lower() == str(new["character"]["name"]).lower() and before.get("seen"):
            new["professions"], c = merge_api(p, before, profile, profs, known)
            new["character"] = dict(new["character"], level=c["level"], known_recipes=c["known_recipes"],
                                    professions=c["professions"], seen=before["seen"])
        saved = self.save_profile(user, new)
        self.request_refresh()
        return saved

    def update_characters(self, now=None):
        """Keep imported characters current: skill levels, known recipes and level are read
        again every CHARACTER_REFRESH seconds (Blizzard updates them when you log out).
        Faction and ruleset are never changed silently (a warning shows instead). Professions
        you added by hand that the character doesn't have are kept."""
        now = now or time.time()
        for user, raw in self.db.q("SELECT user, data FROM profiles"):
            p = config.validate_profile(json.loads(raw))
            changes = {}
            c = p.get("character")
            if c and c.get("name") and (c.get("imported_at") or 0) < now - CHARACTER_REFRESH:
                try:
                    _reg, prof, profs, known = self.fetch_character(p["region"], c["name"], c["surname"], [p["region"]])
                except (LookupError, ApiError):
                    prof = None
                if prof is not None:
                    professions, merged = merge_api(p, c, prof, profs, known)
                    c = dict(c, **merged, imported_at=int(now), api_asof=api_asof(prof),
                             class_id=(prof.get("character_class") or {}).get("id") or c.get("class_id"),
                             race_id=(prof.get("race") or {}).get("id") or c.get("race_id"))
                    changes.update(professions=professions, character=c)
            party, touched = [], False
            for mem in p["party"]:
                if mem.get("source") in ("api", "addon") and mem.get("surname") and \
                        (mem.get("imported_at") or 0) < now - PARTY_REFRESH:
                    try:
                        _reg, prof, profs, known = self.fetch_character(p["region"], mem["name"], mem["surname"], [p["region"]])
                        # (a level never goes down: the addon may have seen them level since their last logout)
                        mem = dict(mem, level=config.newest_level(prof.get("level"), mem.get("level")), professions=profs,
                                   known_recipes=known,
                                   imported_at=int(now), source="api")
                        touched = True
                    except (LookupError, ApiError):
                        pass
                party.append(mem)
            if touched:
                changes["party"] = party
            if changes:
                current = self.profile(user)
                current.update(changes)
                self.db.x("UPDATE profiles SET data=? WHERE user=?",
                          (json.dumps(config.stored(config.validate_profile(current))), user))

    def add_party_member(self, user, name, surname):
        p = self.profile(user)
        _reg, prof, profs, known = self.fetch_character(p["region"], name, surname, [p["region"]])
        member = {"name": prof.get("name") or name, "surname": prof.get("surname") or surname,
                  "level": prof.get("level"), "professions": profs, "known_recipes": known,
                  "imported_at": int(time.time()), "source": "api"}
        party = [m for m in p["party"] if (m["name"].lower(), m["surname"].lower()) !=
                 (member["name"].lower(), member["surname"].lower())]
        return self.save_profile(user, {"party": ([member] + party)[:config.PARTY_MAX]})

    def remove_party_member(self, user, name, surname=""):
        p = self.profile(user)
        party = [m for m in p["party"] if (m["name"].lower(), m["surname"].lower()) != (name.lower(), surname.lower())]
        return self.save_profile(user, {"party": party})

    # ---- auto refresh ------------------------------------------------------------------
    def start_scheduler(self):
        threading.Thread(target=self._scheduler, daemon=True).start()

    # ---- the in-game addon ----------------------------------------------------------------
    def sync_addon(self, import_first=False):
        """Read what the addon saved (if new), then rewrite its Data.lua. Never raises: the
        addon is optional and WoW may be mid-write."""
        try:
            changed = addon.import_saved(self) if import_first else None
            if not import_first or changed:
                addon.write_data(self)
            if changed and changed.get("terrain"):  # the addon wants a zone's ground: fetch it now
                self.start("Reading the ground for map lines", self.sync_terrain)
            return changed
        except Exception as e:  # noqa: BLE001 - shown in Settings
            traceback.print_exc()
            st = self.db.kv_get("addon") or {}
            st["error"] = f"{type(e).__name__}: {e}"
            self.db.kv_set("addon", st)
            return None

    def next_check_at(self, now=None):
        """When the scheduler checks Blizzard next: about a minute after a house's usual
        publish time (each house publishes at the same minute every hour), every 2 minutes
        while a snapshot is overdue, and every REFRESH_MINUTES regardless."""
        now = now or time.time()
        regular = self.last_auto + config.REFRESH_MINUTES * 60
        houses = [(reg, hid) for reg, hs in self.tracked().items() for _rs, hid in hs]
        due = auctions.next_publish(self.db, houses)
        if due is None:
            return regular
        target = due + PUBLISH_GRACE
        if target > self.last_auto:
            return min(regular, target)
        if now <= due + OVERDUE_WINDOW:  # late: keep checking briefly
            return min(regular, self.last_auto + OVERDUE_RETRY)
        return regular

    def follow_version(self):
        """Right after the app starts: if it was updated (any way), put the matching addon
        into WoW and rewrite the addon's data, so the addon never runs a different version
        from the app or reads data written by the old one."""
        if config.MODE == "server":
            return None
        try:
            res = addon.follow_app(self.db)
            st = self.db.kv_get("addon") or {}
            # (and on a new install: the addon gets the prices and game data that came with the app
            # right away, not the empty file it was installed with)
            if res or not st.get("data_written_at") or st.get("data_app_version") != updater.VERSION:
                self.sync_addon()
            return res
        except Exception:  # noqa: BLE001 - the addon is optional; never stop the app starting
            traceback.print_exc()
            return None

    def _scheduler(self):
        self.follow_version()
        delay = 3  # first check right after startup
        while not self._stop.wait(delay):
            delay = min(15, max(1, config.REFRESH_MINUTES * 60))
            if config.MODE != "server" and updater.auto_check_allowed():
                self.check_update()  # at most once a day
            cid, secret = config.credentials()
            if not config.REFRESH_MINUTES:
                continue
            if time.time() - self.last_addon_check >= ADDON_CHECK_SECONDS:
                self.last_addon_check = time.time()
                self.sync_addon(import_first=True)
            # the shared prices: right after startup (a new install gets the past 7 days), then at
            # :13, :33 and :53, after the feed has published the hour
            if feed.enabled(self.db) and time.time() >= self.next_feed_at:
                if self.start("Checking shared prices", self.refresh_feed):
                    self.next_feed_at = feed.next_slot()
            if not cid or not secret:
                # no Blizzard login yet: keep the game data that needs none current (checked hourly)
                if time.time() - self.last_open_check >= OPEN_DATA_CHECK_SECONDS and not self.job.state["running"]:
                    self.last_open_check = time.time()  # (not while the shared prices download: next tick)
                    try:
                        due = any(self.open_data_due())
                    except Exception:  # noqa: BLE001 - checked again next hour
                        traceback.print_exc()
                        due = False
                    if due:
                        self.start("Downloading game data", self.refresh_open)
                continue
            try:
                due = self.next_check_at()
            except Exception:  # noqa: BLE001 - never let scheduling stop collection
                traceback.print_exc()
                due = self.last_auto + config.REFRESH_MINUTES * 60
            if time.time() >= due:
                self.last_auto = time.time()
                if not self.start("Checking for new auction data", self.refresh):
                    self.pending_refresh = True  # right after the running job (e.g. the shared prices)

    # ---- cached analyses ---------------------------------------------------------------
    def _snapshot_ts(self, region, house):
        return self.db.scalar("SELECT MAX(ts) FROM snapshots WHERE region=? AND house_id=?",
                              (region, house), 0)

    def cached(self, key, fn, keep=12):
        """Compute once per key (concurrent requests wait for the first), keep the most
        recently used results. Keys include the snapshot time, so new data = new key. The cache
        is shared: it holds as many results as any caller asked for (a caller asking for few
        mustn't throw out the big tables others keep, e.g. the map or the bestiary)."""
        with self._cache_lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
            lock = self._inflight.setdefault(key, threading.Lock())
        with lock:
            with self._cache_lock:
                if key in self._cache:
                    return self._cache[key]
            val = fn()
            with self._cache_lock:
                self._cache[key] = val
                self._cache.move_to_end(key)
                self._cache_keep = max(self._cache_keep, keep)
                while len(self._cache) > self._cache_keep:
                    self._cache.popitem(last=False)
                self._inflight.pop(key, None)
            return val

    def window(self, p, hid):
        """(since, until) of the date filter for one house; (None, None) = the usual windows up
        to the newest snapshot. Presets count back from the newest snapshot, not from now, so
        an old copy of the data still shows its last days instead of nothing."""
        dr = p.get("date_range") or {}
        preset = dr.get("preset") or "all"
        if preset == "custom":
            return dr.get("from"), dr.get("to")
        days = config.DATE_PRESETS.get(preset)
        if not days:
            return None, None
        newest = self._snapshot_ts(p["region"], hid) or time.time()
        return int(newest - days * 86400), None

    def provenance(self, p, now=None):
        """Where every number comes from: the snapshots (and their dates) each auction house's
        data covers within the date filter, and how old the newest one is, so a copy of the
        data from last week never passes for live prices. How old the prices are is one rule
        everywhere (the header, banners, the addon's header and tooltips): your faction's house's
        newest snapshot, the one every price is read from."""
        now = now or time.time()
        houses, lo, hi = {}, None, None
        for label, hid in config.houses_for(p, other=True).items():
            since, until = self.window(p, hid)
            r = self.db.one("SELECT MIN(ts), MAX(ts), COUNT(DISTINCT ts / 3600) FROM snapshots WHERE region=? AND house_id=? "
                            "AND ts>=? AND ts<=?", (p["region"], hid, since or 0, until or 2 ** 40))
            last = self._snapshot_ts(p["region"], hid) or None
            houses[label] = {"from": r[0], "to": r[1], "snapshots": r[2] or 0, "newest": last}
            if r[0]:
                lo = r[0] if lo is None else min(lo, r[0])
                hi = r[1] if hi is None else max(hi, r[1])
        newest = houses["home"]["newest"]
        age = (now - newest) if newest else None
        return {"filter": p.get("date_range") or {"preset": "all"}, "from": lo, "to": hi, "newest": newest,
                "age_s": int(age) if age is not None else None,
                "live": age is not None and age < config.LIVE_SECONDS,
                "listings_ts": newest, "houses": houses, "source": "Blizzard auction house API",
                "shared": self.shared_newest(p)}

    def shared_newest(self, p):
        """The newest hour the shared prices have for your ruleset, or None (off, or not covered)."""
        st = feed.status(self.db, p)
        return st["newest"] if st["on"] and st["covered"] else None

    def market(self, p, house_label):
        hid = config.houses_for(p, other=True)[house_label]
        ts = self._snapshot_ts(p["region"], hid)
        since, until = self.window(p, hid)
        return self.cached(("market", p["region"], hid, ts, p["history_days"], since, until),
                           lambda: auctions.Market(self.db, p["region"], hid, p["history_days"], since, until))

    @staticmethod
    def cut_for(p, house_label):
        return p["blackwater_cut"] if house_label == "blackwater" else p["faction_cut"]

    def items(self):
        n = self.db.scalar("SELECT COUNT(*) || ':' || COALESCE(MAX(fetched_at), 0) FROM items", default="0")
        n += ":" + str(self.db.scalar("SELECT COUNT(*) FROM no_vendor", default=0))
        n += ":" + str(self.db.scalar("SELECT COUNT(*) FROM recipes", default=0))  # crafts named by their recipe
        meta = json.dumps(self.db.kv_get("thresholds_meta"))
        analysis.SUFFIXES = self.cached(("suffixes", meta), lambda: staticdata.load_bonus_names(self.db))
        fdb = json.dumps(self.db.kv_get("foreverdb_meta"))  # names of items the API doesn't know
        return self.cached(("items", n, meta, fdb), lambda: staticdata.load_items(self.db))

    def item_facts(self):
        """Vendor price, binding and lock of every item (the game client's item table, with the API's
        answers winning): for quest rewards and container contents the auction house never showed."""
        items = self.items()
        n = self.db.scalar("SELECT COUNT(*) || ':' || COALESCE(MAX(fetched_at), 0) FROM items", default="0")
        key = ("facts", n, json.dumps(self.db.kv_get("thresholds_meta")))
        return self.cached(key, lambda: staticdata.load_item_facts(self.db, items), keep=16)

    def _fdb_key(self):
        """Cache key part for anything built from forever-db and the client item table."""
        return json.dumps([self.db.kv_get("foreverdb_meta"), (self.db.kv_get("thresholds_meta") or {}).get("fetched_at"),
                           self.db.kv_get("quest_api_at")])

    def run_containers(self, p):
        """Clams, trunks and lockboxes: what's inside (estimate), what it sells for, open or sell."""
        m = self.market(p, "home")
        key = ("containers", p["region"], m.ts, m.since, m.until, p["faction_cut"], self._fdb_key())

        def compute():
            loot = self.cached(("container_loot", self._fdb_key()), lambda: containers.load(self.db), keep=16)
            names = {iid: it["name"] for iid, it in self.items().items()
                     if it.get("name") and it.get("source") != "missing"}
            v = containers.verdicts(gathering.Prices(m, self.items(), p["faction_cut"]), self.item_facts(), loot, names)
            return {"by_id": v, "rows": sorted(v.values(), key=lambda x: -max(x["inside"], x["sell"]))}
        return self.cached(key, compute)

    def run_flips(self, p, house_label):
        rows = analysis.flips(self.market(p, house_label), self.items(), p, self.cut_for(p, house_label),
                              blackwater=house_label == "blackwater")
        return self.over_minimums(p, "flips", rows, house_label)

    def run_vendor(self, p, house_label):
        return self.over_minimums(p, "vendor", analysis.vendor_flips(self.market(p, house_label), self.items(), p),
                                  house_label)

    def deal_tasks(self, p, results):
        """The Plan's tasks for some finder rows (planner.tasks_from): the real Blackwater trip from
        where you are, your quest record's calibration. -> {task id: task}"""
        markets = {"home": self.market(p, "home"), "blackwater": self.market(p, "blackwater")}
        tasks = planner.tasks_from(dict(results, blackwater_trip=self.blackwater_trip(p)), markets, time.time())
        planner.calibrate(tasks, planner.calibration(addon.quest_stats(self.db)))
        return {t["id"]: t for t in tasks}

    def over_minimums(self, p, kind, rows, house=None, under=None):
        """D1, one profit everywhere: each finder row gets the expected profit the Plan works with
        (planner.annotate: what sells within 48 hours, after the cut and the deposits you can expect
        to lose) and only the rows over your minimums on it stay (planner.meets_minimums). under: a
        list that gets the rest (still expected to make money), most first."""
        tasks = self.deal_tasks(p, {kind: {house: rows} if kind in ("flips", "vendor") else rows})
        out = []
        for r in rows:
            t = tasks.get(planner.task_id(kind, r, house))
            if t is None:
                continue
            planner.annotate(r, t)
            if planner.meets_minimums(t, p["min_profit_gold"] * analysis.COPPER_PER_GOLD, p["min_roi"]):
                out.append(r)
            elif under is not None and r["expected"] > 0:  # (to the copper, as it shows)
                under.append(r)
        if under:
            under.sort(key=lambda r: -r["expected"])
        return out

    def places(self):
        """Where every NPC and object stands (places.Places): one of its own spots, your sightings
        first. Cached per forever-db download and your sightings."""
        def compute():
            b, bounds = self.bestiary_data(), self.travel_data()["bounds"]
            return places.Places(b["spawns"], b["creatures"], places.load_homes(self.db),
                                 places.load_seen(self.db, bounds), bounds)
        return self.cached(("places", self.places_key()), compute, keep=4)

    def places_key(self):
        """Cache key part for anything that says where an NPC stands: forever-db and your sightings."""
        return json.dumps([self.db.kv_get("foreverdb_meta"), places.seen_stamp(self.db)])

    def vendor_ids(self, faction):
        """What merchants sell you, for pricing materials (crafting, crates, writs, the item view): the
        shipped list of everyday materials and what forever-db's merchants that trade with you sell in
        everyday stock, by the same rule as Buy from vendor (analysis.MIN_VENDORS): goods at least that
        many of them carry, not limited stock, and not goods only one or two carry (Darkmoon Faire
        stalls, token vendors). (A merchant you saw in game counts too: CostModel's seen prices.)"""
        me = "A" if faction == "alliance" else "H"

        def compute():
            limited, limited_at = staticdata.vendor_stock()
            ids, carriers = set(staticdata.vendor_item_ids()), collections.defaultdict(set)
            for iid, nid in self.db.rows("SELECT v.item_id, v.npc_id FROM vendor_items v JOIN creatures c ON c.id=v.npc_id "
                                         "WHERE c.fac=? OR c.fac='AH'", (me,)):
                if iid not in limited and nid not in limited_at.get(iid, ()):
                    carriers[iid].add(nid)
            ids.update(iid for iid, nids in carriers.items() if len(nids) >= analysis.MIN_VENDORS)
            return frozenset(ids)
        return self.cached(("vendor_ids", faction, json.dumps(self.db.kv_get("foreverdb_meta"))), compute, keep=16)

    def vendor_places(self, faction):
        """{item_id: [{npc, name, sub, zone, map_id, x, y}]}: the vendors that sell each item
        (forever-db) and will trade with you (your faction's or everyone's), where they stand."""
        me = "A" if faction == "alliance" else "H"

        def compute():
            zone_names = dict(self.db.rows("SELECT map_id, name FROM zones"))
            npcs = {}
            for nid, name, sub, fac in self.db.rows("SELECT id, name, sub, fac FROM creatures WHERE fac=? OR fac='AH'", (me,)):
                npcs[nid] = {"npc": nid, "name": name, "sub": sub}
            pl, spots = self.places(), {}
            out = collections.defaultdict(list)
            for iid, nid in self.db.rows("SELECT item_id, npc_id FROM vendor_items"):
                v = npcs.get(nid)
                if v and nid not in spots:
                    spots[nid] = pl.npc(nid)
                if v and spots[nid]:
                    mid, x, y = spots[nid]
                    out[iid].append(dict(v, map_id=mid, zone=zone_names.get(mid), x=x, y=y))
            return dict(out)
        return self.cached(("vendor_places", faction, self.places_key()), compute, keep=16)

    def run_vendor_buy(self, p, house_label):
        """Buy from an NPC vendor, sell on the auction house (proven sales only)."""
        m = self.market(p, house_label)
        bw = house_label == "blackwater"
        rows = self.cached(("vendor_buy", p["region"], house_label, m.ts, m.since, m.until, p["faction"],
                            json.dumps(analysis._filters(p)), p["faction_cut"], p["blackwater_cut"], self.places_key()),
                           lambda: analysis.vendor_buys(m, self.items(), p, self.vendor_places(p["faction"]),
                                                        p["blackwater_cut"] if bw else p["faction_cut"], bw))
        # D1: what sells within 48 hours (the Plan's demand model), the minimums judged on it
        out = []
        for r in rows:
            ev, st = planner.row_value(r, r["cost"])
            r = dict(r, expected=planner.copper(ev) if ev is not None else r["profit"],
                     sell_through=round(st, 3) if st is not None else None)
            r["expected_roi"] = r["expected"] / r["cost"] if r["cost"] else None
            if planner.meets_minimums(r, p["min_profit_gold"] * analysis.COPPER_PER_GOLD, p["min_roi"]):
                out.append(r)
        return out

    def run_arbitrage(self, p):
        home, bw = self.market(p, "home"), self.market(p, "blackwater")
        other = self.market(p, "other") if p["track_other_faction"] else None
        items = self.items()
        rows = analysis.arbitrage(bw, home, items, p, p["faction_cut"], "blackwater_to_home")
        rows += analysis.arbitrage(home, bw, items, p, p["blackwater_cut"], "home_to_blackwater",
                                   sell_blackwater=True, other_faction=other)
        rows = self.over_minimums(p, "arbitrage", rows)
        rows.sort(key=lambda r: r["expected"], reverse=True)
        return rows

    def recipe_data(self, faction=None):
        """(skill thresholds, with the exact skill where it's known; recipe meta, with where each recipe
        is learned), cached until the client tables, forever-db, the recipe list or what the addon read
        at trainers and merchants change. faction: where a recipe item comes from is yours (merchants
        that trade with you; creature drops as Enemies rates them, labelled: droppers)."""
        key = json.dumps([self.db.kv_get("thresholds_meta"), self.db.kv_get("foreverdb_meta"),
                          self.db.scalar("SELECT COUNT(*) FROM recipes"), staticdata.learn_stamp(self.db), faction]
                         + (list(self._bestiary_key()) if faction else []), default=str)
        learn = self.cached(("learn", key), lambda: staticdata.learn_info(
            self.db, faction, self.droppers(faction) if faction else None))
        thresholds = self.cached(("thresholds", key), lambda: staticdata.load_thresholds(self.db, learn))
        rmeta = self.cached(("recipe_meta", key), lambda: staticdata.load_recipe_meta(self.db, learn))
        return thresholds, rmeta

    def run_crafting(self, p):
        m = self.market(p, "home")
        prof_ids = [x["id"] for x in p["professions"]]
        recipes = staticdata.load_recipes(self.db, prof_ids)
        thresholds, rmeta = self.recipe_data(p["faction"])
        # every profitable craft, then your minimums on expected profit (D1: what sells within 48
        # hours), the best craft under them on the same number
        rows, meta = analysis.crafting(m, self.items(), recipes, thresholds, dict(p, min_profit_gold=0, min_roi=0),
                                       self.professions_by_id(), rmeta, seen=learned.vendor_prices(self.db),
                                       vendor_ids=self.vendor_ids(p["faction"]))
        under = []
        over = self.over_minimums(p, "crafting", rows, under=under)
        skipped = meta["skipped"]
        lost = len(rows) - len(over) - len(under)  # expected to lose money: what sells in 48 hours doesn't pay
        if lost:
            skipped["not profitable"] = skipped.get("not profitable", 0) + lost

        def order(r):
            # the most expected profit first, then the most if it all sells, then the recipe: the game
            # orders the same way (Crafting.lua betterCraft), so its "best" is the app's
            return r["expected"], r["total_profit"], -r["recipe_id"]
        if under:
            under.sort(key=order, reverse=True)
            skipped["below your minimums"] = len(under)
            b = under[0]
            meta["best_below_minimum"] = {"recipe": b["recipe"], "total_profit": b["expected"], "expected": b["expected"],
                                          "roi": b.get("expected_roi")}
        rows = sorted(over, key=order, reverse=True)
        synced = {r[0] for r in self.db.q("SELECT profession_id FROM profession_sync")}
        meta["professions_pending"] = [pid for pid in prof_ids if pid not in synced]
        meta["has_thresholds"] = bool(thresholds)
        return rows, meta

    def run_crafting_soon(self, p):
        """Crafts that unlock in your next addon.CRAFT_LOOKAHEAD skill points: the in-game Crafting
        tab's "Coming up", for the app. Same rows as the Crafting list, each with the skill you have
        (`have`) and the points to go (`away`). A recipe you know is craftable now, whatever skill
        the data says it needs: never "coming up"."""
        rows, meta = self.run_crafting(addon.lookahead(p))
        have = {x["id"]: x["skill"] for x in p["professions"]}
        ids = {x["name"]: x["id"] for x in self.professions_by_id().values()}
        out = []
        for r in rows:
            skill = have.get(ids.get(r.get("profession")))
            need = r.get("required_skill") or 1
            if skill is None or need <= skill or r.get("known"):
                continue  # craftable now: the main list has it
            out.append(dict(r, have=skill, away=need - skill))
        out.sort(key=lambda r: (r["away"], -(r.get("expected") or 0)))
        return out, {"lookahead": addon.CRAFT_LOOKAHEAD, "professions_pending": meta.get("professions_pending"),
                     "has_thresholds": meta.get("has_thresholds")}

    def training(self, p):
        """{profession id: the next rank you can train}: {"rank", "cap" (the new maximum), "skill"
        and "level" it needs, "due" (skilled enough), "can" (level too: train now), "max_known"
        (the game told us your current maximum; else the next Classic cap above your skill)}.
        Professions already at Artisan aren't listed."""
        caps = (self.db.kv_get("prof_caps") or {}).get("caps") or {}
        level = self.xp_state(p)["level"]
        out = {}
        for x in p["professions"]:
            known = caps.get(str(x["id"]))
            nxt = world.next_rank(x["skill"], known)
            if not nxt:
                continue
            cap, need_level = nxt
            current = world.RANK_CAPS[world.RANK_CAPS.index(cap) - 1]
            need_skill = current - 25  # Journeyman from 50, Expert from 125, Artisan from 200
            due = x["skill"] >= need_skill
            out[x["id"]] = {"rank": RANK_NAMES.get(cap, ""), "cap": cap, "skill": need_skill,
                            "level": need_level, "due": due, "can": due and level >= (need_level or 0),
                            "max_known": bool(known), "have": x["skill"], "your_level": level}
        return out

    def run_forever(self, p):
        """Crates -> Merchant's Favor, disenchanting and Craftsman's Writs on your faction AH. Crafted
        materials are priced through the recipes Crafting counts as craftable: one no one can learn
        on WoW: Forever only if the character knows it."""
        m = self.market(p, "home")
        items = self.items()
        recipes = staticdata.load_recipes(self.db, [x["id"] for x in p["professions"]])
        meta_key = json.dumps(self.db.kv_get("thresholds_meta"))
        thresholds, rmeta = self.recipe_data(p["faction"])
        craftable, _ = analysis.craftable_recipes(recipes, thresholds, p, rmeta)
        model = analysis.CostModel(m, items, [r for r, _req, _k in craftable], p["faction"], rmeta,
                                   owned=p["own_materials"], own_value=p["own_value"], cut=p["faction_cut"],
                                   seen=learned.vendor_prices(self.db), vendor_ids=self.vendor_ids(p["faction"]))
        data = analysis.forever_data()
        return {
            "crates": analysis.crates(m, items, p, model),
            "favor_buys": data["crates"]["favor_buys"],
            "disenchant": self.over_minimums(p, "disenchant", analysis.disenchant(m, items, p, p["faction_cut"], self.cached(
                ("no_disenchant", meta_key), lambda: staticdata.load_no_disenchant(self.db)))),
            "has_enchanting": any(x["id"] == 333 for x in p["professions"]),
            "writs": analysis.writs(m, items, p, model),
            "writ_rewards": {k: data["writs"][k] for k in ("reputation", "pouch_estimate")},
        }

    def geo(self):
        """Gathering geography: forever-db's zones, node kinds and spawn points."""
        meta = json.dumps(self.db.kv_get("foreverdb_meta"))
        return self.cached(("geo", meta), lambda: gathering.load_geo(self.db), keep=16)

    def wanted_terrain(self, p):
        """Zones whose ground the map lines need, most wanted first: where the addon asked (you
        started a route or walked in), where you are, your best gathering and farming zones."""
        out = []
        asked = self.db.kv_get("terrain_wanted") or {}
        out += [int(m) for m, _ts in sorted(asked.items(), key=lambda kv: -kv[1]) if str(m).isdigit()]
        loc = (p.get("location") or {}).get("map_id")
        if loc:
            out.append(int(loc))
        # (every zone's ground ships with the app: this only fills in zones it doesn't have)
        seen, order = set(), []
        for m in out:
            if m not in seen:
                seen.add(m)
                order.append(m)
        return order

    def sync_terrain(self, max_zones=2):
        """Read the game's terrain for up to max_zones wanted zones (downloaded once, cached)
        and give the addon walkable map lines there. Never raises: map lines are optional."""
        nav = self.db.kv_get("nav")
        if not nav:
            return []
        try:
            names = {mid: z["name"] for mid, z in self.geo()["zones"].items()}

            def progress(ui, k, n):
                self.job.update(message=f"Reading the ground of {names.get(ui, 'a zone')} for map lines ({k}/{n})",
                                done=k, total=n)
            built = terrain.sync(self.db, self.wanted_terrain(self.profile("local")), nav.get("maps") or {},
                                 config.WAGO_BASE, config.WAGO_PRODUCT, max_zones, progress)
            if built:
                addon.write_terrain(self.db, force=True)
            self.db.kv_set("terrain_error", None)
            return built
        except Exception as e:  # noqa: BLE001 - shown in Settings
            self.db.kv_set("terrain_error", f"{type(e).__name__}: {e}")
            return []

    def mob_data(self):
        meta = json.dumps(self.db.kv_get("foreverdb_meta"))
        return self.cached(("mobs", meta, json.dumps(learned.loot_stamp(self.db))), lambda: farming.load(self.db), keep=16)

    def run_farming(self, p, level=None, below=farming.LEVEL_BELOW, above=farming.LEVEL_ABOVE, top=40):
        """The best creatures to farm at your level (or the level given): the encyclopedia's numbers
        (bestiary.entry), the same as Enemies' and the XP list's."""
        m = self.market(p, "home")
        xs = self.xp_state(p)
        level = int(level or xs["level"])
        combat = self.db.kv_get("combat_stats")
        key = ("farming", p["region"], m.ts, level, below, above, top, self._valuer_key(p), p["faction"],
               p["node_competition"], json.dumps(combat, sort_keys=True), json.dumps(xs, sort_keys=True),
               self.where_key(p), self._bestiary_key())

        def compute():
            data = self.bestiary_data()
            geo = self.geo()
            rows = bestiary.gold_farm(data, self._valuer(p), geo, p, level, combat, below, above, top,
                                      xs["ratio"], xs["rested"])
            for r in rows:
                self._zone_extras(r, p, geo, r.get("waypoints"))
            self.add_trips(p, rows)
            return {"rows": rows, "level": level, "has_data": bool(data["creatures"]), "combat": farming.combat_view(combat),
                    "foreverdb": self.db.kv_get("foreverdb_meta"), "zones_for_level": self.zones_for_level(p, level)}
        return self.cached(key, compute)

    def _zone_extras(self, r, p, geo, waypoints=None):
        """A row's zone: contested or the other faction's land, its levels, the nearest mailbox."""
        mid = r.get("map_id")
        names = {k: z["name"] for k, z in geo["zones"].items()}
        r["zone_flag"] = world.zone_flag(geo.get("zinfo"), mid, p["faction"])
        r["zone_levels"] = world.zone_levels(geo.get("zinfo"), mid)
        if waypoints is not None:
            r["mailbox"] = world.nearest_mailbox(geo.get("zinfo"), geo.get("mailboxes"), names, mid, waypoints,
                                                 p["faction"])
        return r

    def zones_for_level(self, p, level):
        geo = self.geo()
        return world.zones_for_level(geo.get("zinfo"), {k: z["name"] for k, z in geo["zones"].items()}, level,
                                     p["faction"])

    # ---- encyclopedia of creatures and the XP view ----------------------------------------
    def _bestiary_key(self):
        """Cache key part for the creature data: forever-db, the moves, facts, health and mana the
        addon saw, your loot records."""
        meta = json.dumps(self.db.kv_get("foreverdb_meta"))
        spells = self.db.scalar("SELECT COUNT(*) || ':' || COALESCE(SUM(n), 0) FROM mob_spells", default="0")
        facts = self.db.scalar("SELECT COUNT(*) || ':' || COALESCE(MAX(ts), 0) FROM creature_facts", default="0")
        stats = self.db.scalar("SELECT COUNT(*) || ':' || COALESCE(MAX(ts), 0) FROM creature_stats", default="0")
        return (meta, spells, facts, stats, json.dumps(learned.loot_stamp(self.db)))

    def bestiary_data(self):
        return self.cached(("bestiary",) + self._bestiary_key(), lambda: bestiary.load(self.db), keep=16)

    def _class_id(self, p):
        return (p.get("character") or {}).get("class_id")

    def _skinning(self, p):
        return next((x["skill"] for x in p["professions"] if x["id"] == 393), 0)

    def _valuer_key(self, p):
        m = self.market(p, "home")
        return (p["region"], m.ts, m.since, m.until, p["faction_cut"], self._fdb_key(),
                json.dumps(learned.loot_stamp(self.db)), self._skinning(p), self._class_id(p))

    def _valuer(self, p):
        """What a kill is worth to you (one valuation for every creature list): your auction
        prices, your Skinning skill, the containers your class can open."""
        m = self.market(p, "home")
        return self.cached(("valuer",) + self._valuer_key(p),
                           lambda: bestiary.Valuer(m, self.items(), p["faction_cut"], self.mob_data(),
                                                   containers.opened_values(self.run_containers(p)["by_id"],
                                                                            self._class_id(p)),
                                                   self.geo().get("skins"), self._skinning(p),
                                                   self.bestiary_data()["nocoin"]))

    def xp_state(self, p):
        """Your level, XP and rested pool (from the addon; the profile's level otherwise) and how
        your real kills compare with the XP formula."""
        st = self.db.kv_get("xp_state") or {}
        # one level everywhere: the newest of the addon's and the profile's (Blizzard's copy, the
        # addon's reads), which never goes down. XP to level only when it's that level's
        level = config.newest_level(st.get("level"), (p.get("character") or {}).get("level")) or 1
        if st.get("level") != level:
            st = {}
        cal = self.db.kv_get("xp_calibration") or {}
        ratio = cal.get("ratio") if (cal.get("kills") or 0) >= 10 else 1.0
        return {"level": int(level), "xp": st.get("xp"), "xp_max": st.get("xp_max"), "rested": st.get("rested") or 0,
                "resting": st.get("resting"), "ts": st.get("ts"), "ratio": round(ratio or 1.0, 3),
                "measured_kills": cal.get("kills") or 0}

    def run_bestiary(self, p, q="", lo=None, hi=None, rank=None, zone=None, kind=None, sort="ease", then="gold_h",
                     level=None, has_drops=False):
        xs = self.xp_state(p)
        level = int(level or xs["level"])
        combat = self.db.kv_get("combat_stats")
        key = ("bestiary-list", level, q, lo, hi, rank, zone, kind, sort, then,
               has_drops, p["faction"], self._valuer_key(p), p["node_competition"], json.dumps(combat, sort_keys=True),
               json.dumps(xs, sort_keys=True), self._bestiary_key())

        def compute():
            data = self.bestiary_data()
            out = bestiary.browse(data, self._valuer(p), self.geo(), p, level, q, lo, hi, rank, zone, kind, sort,
                                  then, combat, xs["ratio"], xs["rested"], has_drops=has_drops)
            types = sorted({c["type"] for c in data["creatures"].values() if c["type"]})
            zones = sorted({(mid, (self.geo()["zones"].get(mid) or {}).get("name")) for c in data["creatures"].values()
                            for mid in (data["spawns"].get(c["id"]) or {}) if (self.geo()["zones"].get(mid) or {}).get("name")},
                           key=lambda z: z[1])
            return {**out, "xp_state": xs, "types": types, "zones": [list(z) for z in zones],
                    "has_data": bool(data["creatures"])}
        return self.cached(key, compute)

    def creature_detail(self, p, npc_id, level=None):
        data = self.bestiary_data()
        c = data["creatures"].get(int(npc_id))
        if not c:
            return None
        xs = self.xp_state(p)
        level = int(level or xs["level"])
        row = bestiary.entry(c, data, self._valuer(p), self.geo(), p, level, self.db.kv_get("combat_stats"),
                             xs["ratio"], xs["rested"], full=True)
        row["xp_state"] = xs
        row["hostile"] = bestiary.hostile(c, p["faction"], bestiary.has_loot(data, c["id"]))
        return row

    def run_xp(self, p, level=None, top=bestiary.XP_TOP):
        """The XP list: the `top` creatures giving the most XP an hour around your level."""
        xs = self.xp_state(p)
        level = int(level or xs["level"])
        combat = self.db.kv_get("combat_stats")
        key = ("xp", level, top, p["faction"], p["node_competition"], self._valuer_key(p),
               json.dumps(combat, sort_keys=True), json.dumps(xs, sort_keys=True),
               self.where_key(p), self._bestiary_key())

        def compute():
            data = self.bestiary_data()
            rows = bestiary.xp_farm(data, self._valuer(p), self.geo(), p, level, combat, xs["ratio"], xs["rested"],
                                    top=top)
            for r in rows:
                self._zone_extras(r, p, self.geo())
            self.add_trips(p, rows)
            to_level = (xs["xp_max"] - xs["xp"]) if level == xs["level"] and xs.get("xp_max") and xs.get("xp") is not None else None
            for r in rows:  # how long to the next level on this creature, and how many kills
                r["level_h"] = bestiary.level_hours(to_level, xs["rested"], r["xp_h"])
                r["level_kills"] = bestiary.kills_to_level(to_level, xs["rested"], r["xp"])
            # no rows can mean "no creature data" or "nothing around this level": the page tells them apart
            return {"rows": rows, "level": level, "xp_state": xs, "to_level": to_level, "combat": farming.combat_view(combat),
                    "has_data": bool(data["creatures"]), "zones_for_level": self.zones_for_level(p, level)}
        return self.cached(key, compute)

    def world_data(self):
        """Quests, profession trainers and holidays (forever-db): loaded once per download."""
        meta = json.dumps([self.db.kv_get("foreverdb_meta"), self.db.kv_get("quest_api_at")])
        return self.cached(("world", meta), lambda: {"quests": world.load_quests(self.db),
                                                     "quest_reqs": world.load_quest_reqs(self.db),
                                                     "quest_rewards": world.load_quest_rewards(self.db),
                                                     "quest_info": world.load_quest_info(self.db),
                                                     "quest_starters": world.load_quest_starters(self.db),
                                                     "starter_sources": world.load_starter_sources(self.db),
                                                     "trainers": world.load_trainers(self.db),
                                                     "holidays": world.load_holidays(self.db)}, keep=4)

    def zone_names(self):
        return {mid: z["name"] for mid, z in self.geo()["zones"].items()}

    def quest_data(self):
        """Quest objectives, enders and quest items (forever-db): loaded once per download."""
        meta = json.dumps(self.db.kv_get("foreverdb_meta"))
        return self.cached(("questtime", meta), lambda: questtime.load(self.db), keep=16)

    def travel_data(self):
        meta = json.dumps(self.db.kv_get("foreverdb_meta"))
        return self.cached(("travel-data", meta), lambda: travel.load(self.db), keep=16)

    def traveler(self, p, level=None):
        """Travel times for your character: your faction's flight masters (and the flight paths
        you know, once the addon has seen your flight map), on foot or mounted from level 40."""
        char = p.get("character") or {}
        level = int(level or self.xp_state(p)["level"] or 1)
        known = self.db.kv_get("flights") or {}
        cls = char.get("class_id")
        key = ("traveler", p["faction"], level >= travel.MOUNT_LEVEL, cls, json.dumps(known, sort_keys=True),
               json.dumps(self.db.kv_get("foreverdb_meta")))
        return self.cached(key, lambda: travel.Travel(self.travel_data(), p["faction"], level, cls, known), keep=16)

    def here(self, p, tr=None):
        """Where you are (the addon's last location) as a world point, or None."""
        loc = p.get("location") or {}
        if not loc.get("map_id") or loc.get("x") is None:
            return None
        return (tr or self.traveler(p)).point(int(loc["map_id"]), loc["x"], loc["y"])

    def blackwater_trip(self, p):
        """Minutes from where you are to the nearest Blackwater (neutral) auctioneer and on to
        your faction's nearest one, or None when we don't know where you are."""
        tr = self.traveler(p)
        here = self.here(p, tr)
        if not here:
            return None
        key = ("blackwater-trip", p["faction"], self.where_key(p), self.places_key())

        def compute():
            b = self.bestiary_data()
            neutral, own = travel.auction_houses(b["creatures"], b["spawns"], p["faction"], self.places())
            to = tr.trips_from(here)
            best = None
            for m, x, y in neutral:
                there = to(tr.point(m, x, y))
                if not there or (best is not None and there["min"] >= best):
                    continue
                back = tr.trips_from(tr.point(m, x, y))
                home = [t["min"] for t in (back(tr.point(*o)) for o in own) if t]
                if home and (best is None or there["min"] + min(home) < best):
                    best = there["min"] + min(home)
            return round(best, 1) if best is not None else None
        return self.cached(key, compute, keep=16)

    def where_key(self, p):
        """Cache key part for anything with travel times: where you are, the flight paths you know."""
        return json.dumps([p.get("location"), self.db.kv_get("flights")], sort_keys=True)

    def add_trips(self, p, rows, level=None):
        """Each row (map_id and waypoints, or giver) gets "trip": how long it takes to get there
        from where you are, and how ({"min", "via", "steps"}). Nothing when we don't know where
        you are."""
        tr = self.traveler(p, level)
        here = self.here(p, tr)
        if not here:
            return rows
        to = tr.trips_from(here)
        for r in rows:
            if r.get("giver"):
                at = (r["giver"]["map"], r["giver"]["x"], r["giver"]["y"])
            elif r.get("map_id"):
                wp = (r.get("waypoints") or [[500, 500]])[0]
                at = (r["map_id"], wp[0], wp[1])
            else:
                continue
            r["trip"] = to(tr.point(*at))
        return rows

    def run_quests(self, p, level=None, sort="xp", raw_text=False, every=False):
        """Quests worth the most XP (sort="gold": the most gold, reward items included) at your level
        (or `level`) that you can take: your faction's, and your class's and race's once the
        character import or the addon has told us them. raw_text: objectives keep their $N / $C
        tokens (the addon fills them in). every: quests of every level (the addon picks the ones
        for your live level)."""
        xs = self.xp_state(p)
        level = int(level or xs["level"])
        sort = "gold" if sort == "gold" else "xp"
        char = p.get("character") or {}
        cls, race = char.get("class_id"), char.get("race_id")
        m = self.market(p, "home")
        combat = self.db.kv_get("combat_stats")
        # the quests you've done (the addon reads them in game): left out, with the ones whose earlier
        # quests you haven't done, like the addon's list. Not for the addon's copy (every): it checks live
        done = None if every else self.quests_done()
        key = ("quests", p["faction"], level, cls, race, sort, raw_text, every, json.dumps(xs, sort_keys=True), m.ts,
               p["region"], p["faction_cut"], self._fdb_key(), p["node_competition"],
               json.dumps(combat, sort_keys=True), self.where_key(p), self.places_key(),
               len(done) if done is not None else None, max(done, default=0) if done else 0)

        def compute():
            w = self.world_data()
            prices, facts = gathering.Prices(m, self.items(), p["faction_cut"]), self.item_facts()
            qd, zone_names, bdata, pl = self.quest_data(), self.zone_names(), self.bestiary_data(), self.places()
            starts, qinfo = w.get("starter_sources") or {}, w.get("quest_info") or {}

            def ender_of(qid):  # a quest that hands out the starting item: whoever takes it back
                return next((e for e in (world._npc_at(ref, bdata, zone_names, p["faction"], pl)
                                         for ref in (qinfo.get(qid) or {}).get("enders") or () if isinstance(ref, str))
                             if e and e.get("map")), None)
            more = {"rewards": w.get("quest_rewards"), "info": qinfo,
                    "starters": w.get("quest_starters"),
                    "starter_place": lambda iid: world.starter_place(
                        iid, starts.get(iid), bdata, zone_names, lambda i: (facts.get(i) or {}).get("name"),
                        objects=lambda oid: (qd["objects"].get(oid), qd["object_spawns"].get(oid)), ender_of=ender_of,
                        places=pl),
                    "value": lambda iid: world.item_value(prices, facts, iid),
                    "text": (lambda t: t) if raw_text else
                    (lambda t: world.quest_text(t, char.get("name"), world.CLASS_NAMES.get(cls), world.RACE_NAMES.get(race)))}
            zinfo = self.geo().get("zinfo")
            rows = world.quests(w["quests"], bdata, zone_names, p["faction"], level,
                                w["quest_reqs"], cls, race, more=more, sort=sort, every=every, places=pl)
            if done is not None:
                rows = [r for r in rows if world.quest_open(r, done)]
            for r in rows:
                for it in r["rewards"]:
                    it["name"] = (facts.get(it["item_id"]) or {}).get("name") or f"Item #{it['item_id']}"
                if r["giver"]:
                    r["giver"]["flag"] = world.zone_flag(zinfo, r["giver"]["map"], p["faction"])
                if r["ender"] and r["ender"].get("map"):
                    r["ender"]["flag"] = world.zone_flag(zinfo, r["ender"]["map"], p["faction"])
            # quests no one has timed: estimated from their objectives, your kill speed and the way there
            est = questtime.Estimator(qd, bdata, self.geo(), self.traveler(p, level),
                                      level, combat, p["node_competition"], places=pl, xp_ratio=xs["ratio"])
            questtime.add(rows, est, w["quests"])
            self.add_trips(p, rows)
            to_level = (xs["xp_max"] - xs["xp"]) if level == xs["level"] and xs.get("xp_max") and xs.get("xp") is not None else None
            return {"rows": rows, "level": level, "xp_state": xs, "to_level": to_level, "has_data": bool(w["quests"]),
                    "sort": sort, "zones_for_level": self.zones_for_level(p, level), "combat": farming.combat_view(combat),
                    "done_known": done is not None}
        return self.cached(key, compute)

    def quests_done(self):
        """The quests your character has done ({quest id}), as the addon last read them, or None
        (no addon yet, or its "Read the quests you've done" switch is off)."""
        st = self.db.kv_get("quests_done")
        return set(st["ids"]) if isinstance(st, dict) and isinstance(st.get("ids"), list) else None

    def run_trainers(self, p):
        """Where to train each of your professions: friendly trainers, nearest zones first."""
        loc = (p.get("location") or {}).get("map_id")
        key = ("trainers", p["faction"], loc, json.dumps([x["id"] for x in p["professions"]]), self.places_key())

        def compute():
            parents = {mid: z.get("parent") for mid, z in self.geo()["zones"].items()}
            return world.trainers(self.world_data()["trainers"], self.bestiary_data(), self.zone_names(), p["faction"],
                                  {x["id"] for x in p["professions"]}, here=loc, parents=parents, places=self.places())
        return self.cached(key, compute)

    def run_holidays(self):
        return world.holidays(self.world_data()["holidays"])

    def run_gathering(self, p, party=False):
        m = self.market(p, "home")
        members = gathering.members_from(p, p["party"] if party else None, self.profession_names())
        loc = p.get("location") or {}
        # kills an hour for skinning: yours as the addon measured them, unless you set a number
        p = dict(p, kill_rate=config.kill_rate(p, self.db.kv_get("combat_stats"), self.xp_state(p)["level"]))
        cal = self.gather_calibration()
        key = ("gathering", p["region"], m.ts, json.dumps(members, sort_keys=True), p["node_competition"],
               json.dumps(cal, sort_keys=True),
               self.db.scalar("SELECT COUNT(*) FROM node_seen", default=0),
               self.db.scalar("SELECT COUNT(*) FROM stop_visits", default=0),
               p["kill_rate"], p["faction_cut"], json.dumps(loc, sort_keys=True), json.dumps(self.db.kv_get("foreverdb_meta")),
               json.dumps(self.db.kv_get("flights"), sort_keys=True))

        def compute():
            geo = self.geo()
            pos = (loc.get("x"), loc.get("y")) if loc.get("x") is not None else None
            seen = collections.defaultdict(list)
            for mid, x, y, oid in self.db.q("SELECT map_id, x, y, object_id FROM node_seen"):
                if oid in geo["nodes"]:
                    seen[mid].append((x, y))
            empty = collections.defaultdict(list)  # stops you found nothing at
            for mid, x, y in self.db.q("SELECT map_id, x, y FROM stop_visits WHERE hit=0"):
                empty[mid].append((x, y))
            out = gathering.finder(m, self.items(), geo, p, members, p["faction_cut"],
                                   current_map=loc.get("map_id"), current_pos=pos, seen=seen, empty=empty,
                                   calibration=cal)
            for r in out["routes"] + out.get("pools", []):
                self._zone_extras(r, p, geo, r.get("waypoints"))
            for r in out["skinning"] + out["fishing"]:
                self._zone_extras(r, p, geo)
            self.add_trips(p, out["routes"] + out["pools"] + out["skinning"])
            out["has_data"] = bool(geo["spawns"])
            out["location"] = loc or None
            out["foreverdb"] = self.db.kv_get("foreverdb_meta")
            out["foreverdb_error"] = self.db.kv_get("foreverdb_error")
            return out
        return self.cached(key, compute)

    def gather_calibration(self):
        """How your gathering quests went, per profession (gathering.calibration): the one factor
        the Gathering tab, the Plan and the addon's gold an hour all follow."""
        return gathering.calibration(self.db.kv_get("quest_results") or [])

    def profession_names(self):
        return {x["id"]: x["name"] for x in staticdata.professions(self.db)}

    def run_plan(self, p, mode="gold", party=False, include_unproven=False):
        """The Plan tab: every opportunity as a task, the best set for your gold and time.
        Cached per snapshot and profile (and 5 minutes, since listings age)."""
        key = ("plan", self._snapshot_ts(p["region"], config.houses_for(p)["home"]), json.dumps(p, sort_keys=True),
               mode, party, include_unproven, int(time.time() // 300))
        return self.cached(key, lambda: self._plan(p, mode, party, include_unproven))

    def _plan(self, p, mode, party, include_unproven):
        tasks, members, markets = self._tasks(p, party)
        budget = analysis.gold_copper(p)
        out = planner.plan(tasks, budget, mode, include_unproven, p["min_profit_gold"] * analysis.COPPER_PER_GOLD,
                           min_roi=p["min_roi"])
        for t in out["tasks"]:  # to the copper, as the addon gets them
            t["expected"], t["profit_24h"] = planner.copper(t["expected"]), planner.copper(t["profit_24h"])
        out["minimums"] = {"profit": p["min_profit_gold"], "roi": p["min_roi"]}
        planner.assign(out["tasks"], members)
        out["members"] = members
        out["available"] = {"tasks": len(tasks), "verified": sum(1 for t in tasks if t["verified"])}
        out["snapshot_ts"] = markets["home"].ts
        out["quest_stats"], out["quest_cal"] = addon.quest_stats(self.db), addon.quest_cal()
        return out

    def plan_pool(self, p):
        """Every task for you and your whole party (for the addon, which picks live)."""
        tasks, members, _m = self._tasks(p, True)
        planner.assign(tasks, members)
        return tasks, members

    def _tasks(self, p, party):
        members = gathering.members_from(p, p["party"] if party else None, self.profession_names())
        # recipes of the whole party (each member crafts their own; a recipe counts if anyone knows it)
        cp = analysis.party_crafter(p) if party else p
        markets = {"home": self.market(p, "home"), "blackwater": self.market(p, "blackwater")}
        crafting_rows, _meta = self.run_crafting(cp)
        forever = self.run_forever(cp)
        results = {
            "flips": {h: self.run_flips(p, h) for h in ("home", "blackwater")},
            "vendor": {h: self.run_vendor(p, h) for h in ("home", "blackwater")},
            "arbitrage": self.run_arbitrage(p), "crafting": crafting_rows,
            "disenchant": forever["disenchant"] if any(x["id"] == 333 for x in cp["professions"]) else [],
            "gathering": self.run_gathering(p, party=party), "blackwater_trip": self.blackwater_trip(p),
        }
        tasks = planner.tasks_from(results, markets, time.time(), members)
        planner.calibrate(tasks, planner.calibration(addon.quest_stats(self.db)))
        return tasks, members, markets

    def professions_by_id(self):
        return {x["id"]: x for x in staticdata.professions(self.db)}

    def run_trends(self, p, house_label, tz=0):
        m = self.market(p, house_label)
        hid = config.houses_for(p, other=True)[house_label]  # (the other faction's: its alerts' buy patterns)
        key = ("trends", p["region"], hid, m.ts, m.since if m.filtered else None, m.until, p["gold"],
               self.cut_for(p, house_label), p["history_days"],
               tz, tuple(sorted(p["watchlist"])), p["post_hours"])
        return self.cached(key, lambda: self._trends(m, p, house_label, hid, tz))

    def _liquid(self, m):
        """Markets worth running stock-style analysis on: all stackable goods, and gear with
        several listings. A lone listing's 'price' is just one seller's ask."""
        return {k for k, lad in m.ladders.items()
                if m.feed_of.get(k) == "commodities" or len(lad) >= auctions.LIQUID_LISTINGS}

    def _trends(self, m, p, house_label, hid, tz):
        watch = set(p["watchlist"])
        liquid = self._liquid(m)
        analyse = liquid | (watch & set(m.ladders))
        since = (m.ts or time.time()) - (trends.LOOKBACK_DAYS + 1) * trends.DAY
        if m.filtered:
            since = max(since, m.since)
        series = trends.load_series(self.db, p["region"], hid, since, keys=analyse, until=m.until)
        items = self.items()
        vendor_ids = staticdata.vendor_item_ids()
        cut = self.cut_for(p, house_label)
        budget = analysis.gold_copper(p)
        rows = []
        for key, lad in m.ladders.items():
            iid = m.item_of[key]
            row = analysis._base(key, iid, items)
            row.update({"price": m.mv.get(key), "min_price": lad[0][0], "qty": m.quantity(key),
                        "sold_per_day": m.sold_per_day.get(key), "sold_price": m.sold_price.get(key),
                        "liquid": key in liquid, "evidence": m.evidence(key), "sold_24h": key in m.sold_recent})
            sigs = []
            if key in analyse:
                st = trends.analyze(series.get(key, ()), now=m.ts)
                if st:
                    row.update({k: st[k] for k in ("change_24h", "change_72h", "change_7d", "vs_median",
                                                     "median", "rsi", "trend_per_day", "volatility",
                                                     "spark", "points", "span_hours", "window_days")})
                    sigs = trends.signals(st, m, key, p, cut, budget,
                                          analysis._vendor_price(iid, items, vendor_ids))
            row["signals"] = sigs
            row["rank"] = max((x.get("profit") or 0 for x in sigs if x["tone"] == "buy"), default=0)
            row["strength"] = max((x["strength"] for x in sigs), default=0)
            rows.append(row)
        commodities = {k: v for k, v in series.items()
                       if m.feed_of.get(k) == "commodities" and m.sold_per_day.get(k)}
        return {
            "rows": rows,
            "track_record": alerts.track_record(self.db, p["region"], hid),
            "profile": trends.hour_profile(commodities, tz),
            "snapshots": m.snapshot_count,
            "first_ts": min((pts[0][0] for pts in series.values() if pts), default=None),
            "ts": m.ts,
            "liquid": len(liquid),
            "window_days": trends.LOOKBACK_DAYS,
        }

    def run_market(self, p, house_label, tz=0, chip="all", q="", thin=False, limit=300):
        """Screener for the Market tab, filtered and sorted here so the page gets a few
        hundred rows instead of every listed item."""
        d = self.run_trends(p, house_label, tz)
        watch = set(p["watchlist"])
        rows = d["rows"]
        if chip == "watch":
            rows = [r for r in rows if r["key"] in watch]
            listed = {r["key"] for r in rows}
            rows = rows + self._unlisted_watch(p, house_label, [k for k in p["watchlist"] if k not in listed])
        elif not thin:
            rows = [r for r in rows if r["liquid"] or r["key"] in watch]
        q = (q or "").strip().lower()
        if q:
            rows = [r for r in rows if q in r["name"].lower()]
        sorters = {
            # a rise nobody bought into is just asks going up (one bait listing can do it)
            "gainers": (lambda r: (r.get("change_24h") or 0) > 0 and r.get("sold_24h"), lambda r: -(r.get("change_24h") or 0)),
            "losers": (lambda r: (r.get("change_24h") or 0) < 0, lambda r: r.get("change_24h") or 0),
            "sellers": (lambda r: (r.get("sold_per_day") or 0) > 0, lambda r: -(r.get("sold_per_day") or 0)),
        }
        if chip in sorters:
            keep, order = sorters[chip]
            rows = sorted((r for r in rows if keep(r)), key=order)
        else:
            rows = sorted(rows, key=lambda r: -(r.get("qty") or 0))
        return {"rows": rows[:limit], "total": len(rows), "liquid": d["liquid"], "snapshots": d["snapshots"]}

    def _unlisted_watch(self, p, house_label, keys):
        hid = config.houses_for(p)[house_label]
        items = self.items()
        out = []
        for key in keys:
            last = self.db.one("SELECT day, close FROM price_daily WHERE region=? AND house_id=? AND item_key=? "
                               "AND close IS NOT NULL ORDER BY day DESC LIMIT 1", (p["region"], hid, key))
            row = analysis._base(key, int(key.split(":")[0]), items)
            row.update({"price": last["close"] if last else None, "qty": 0, "signals": [], "liquid": False,
                        "unlisted": True, "last_seen": last["day"] if last else None})
            out.append(row)
        return out

    def house_names(self, p):
        mine = "Horde" if p["faction"] == "horde" else "Alliance"
        theirs = "Alliance" if mine == "Horde" else "Horde"
        return {"home": f"{mine} AH", "other": f"{theirs} AH", "blackwater": "Blackwater AH"}

    def _house_view(self, p, label, key, lo_days):
        """One auction house's side of an item: price history and sales within the date filter,
        the listings of the newest snapshot (price levels with quantities) and the headline numbers."""
        hid = config.houses_for(p, other=True)[label]
        m = self.market(p, label)
        lo = (m.ts or int(time.time())) - lo_days * trends.DAY
        if m.filtered:
            lo = max(lo, m.since)
        book = m.ladders.get(key, [])
        return m, {
            "label": self.house_names(p)[label],
            "points": trends.load_series(self.db, p["region"], hid, lo, key, until=m.until).get(key, []),
            "sales": trends.load_sales(self.db, p["region"], hid, key, lo, until=m.until),
            "book": book, "book_total": {"levels": len(book), "units": sum(q for _, q in book)},
            "listings_ts": m.listings_ts,
            "current": {"price": m.mv.get(key), "min_price": m.min_price(key), "qty": m.quantity(key),
                        "sold_per_day": m.sold_per_day.get(key), "sold_price": m.sold_price.get(key),
                        "evidence": m.evidence(key), "listings": len(book),
                        "exposure_h": round(m.exposure_h.get(key, 0), 1)},
        }

    def item_detail(self, p, key, house_label, tz=0):
        houses = config.houses_for(p, other=True)
        if house_label not in houses:
            house_label = "home"
        hid = houses[house_label]
        other_label = "blackwater" if house_label == "home" else "home"
        m = self.market(p, house_label)
        since = (m.ts or int(time.time())) - auctions.HISTORY_KEEP_DAYS * trends.DAY
        if m.filtered:
            since = max(since, m.since)
        pts = trends.load_series(self.db, p["region"], hid, since, key, until=m.until).get(key, [])
        other = trends.load_series(self.db, p["region"], houses[other_label], since, key, until=m.until).get(key, [])
        st = trends.analyze(pts, now=m.ts)  # same window as the Trends tab, so numbers agree
        cut = self.cut_for(p, house_label)
        iid = int(key.split(":")[0])
        items = self.items()
        meta = dict(items.get(iid) or {"id": iid, "name": f"Item #{iid}"})
        meta["name"] = analysis.variant_name(key, meta.get("name") or f"Item #{iid}")
        book = m.ladders.get(key, [])
        vendor = analysis._vendor_price(iid, items, staticdata.vendor_item_ids())
        compare, markets = {}, {}
        for label in houses:
            markets[label], compare[label] = self._house_view(p, label, key, auctions.HISTORY_KEEP_DAYS)
        own = int((p.get("own_materials") or {}).get(str(iid)) or 0)
        where = analysis.sell_where(markets, items, p, key, units=max(1, min(own, 200)) if own else 1,
                                    faction_name="Horde" if p["faction"] == "horde" else "Alliance")
        return {
            "key": key, "house": house_label, "item": meta, "variant": ":" in key,
            "stats": {k: v for k, v in (st or {}).items() if k != "spark"},
            "signals": trends.signals(st, m, key, p, cut, analysis.gold_copper(p), vendor),
            "points": pts,
            "other_points": other,
            "other_house": other_label,
            "compare": compare,
            "house_names": self.house_names(p),
            "sell_where": where,
            "daily": trends.load_daily(self.db, p["region"], hid, key, since if m.filtered else 0, m.until),
            "sales": trends.load_sales(self.db, p["region"], hid, key, since, until=m.until),
            "profile": trends.hour_profile({key: pts}, tz),
            "order_book": book,
            "book_total": {"levels": len(book), "units": sum(q for _, q in book)},
            "current": {"price": m.mv.get(key), "min_price": m.min_price(key), "qty": m.quantity(key),
                        "hist_value": m.hist.get(key), "sold_per_day": m.sold_per_day.get(key),
                        "sold_price": m.sold_price.get(key), "recent_sold": m.recent_sold_price(key),
                        "listings": len(book), "evidence": m.evidence(key),
                        "exposure_h": round(m.exposure_h.get(key, 0), 1)},
            "cut": cut,
            "watched": key in p["watchlist"],
            "liquid": key in self._liquid(m),
            "data_range": self.provenance(p),
            "sources": self.item_sources(p, iid),
            **self.item_own(p, iid),
        }

    def item_own(self, p, iid):
        """The item view's own sections (itemview.py), each off with its switch (Settings -> Item view):
        its text, Used in and Drops in. /api/item sends them; a row's drill-down on the web asks for them
        alone (part=own), without the item's prices."""
        return {
            "description": itemview.description(self, p, iid) if p["item_descriptions"] else None,
            "used_in": itemview.used_in(self, p, iid) if p["item_used_in"] else None,
            "drops_in": itemview.drops_in(self, p, iid) if p["item_drops_in"] else None,
            "used_in_shown": itemview.USED_IN_SHOWN,
        }

    def chart_data(self, p, key, house_label="home", tf="auto"):
        """GET /api/chart: one item's candles of a timeframe (wowgold/charts.py: the same candles,
        windows and Auto as the addon's item view), scrolling back through 14 days of hours and 400
        days of days. Every house comes in full; the page draws the one you picked as candles and
        the others as lines. A timeframe with nothing in its window says when the item was last
        listed."""
        houses = config.houses_for(p, other=True)
        if house_label not in houses:
            house_label = "home"
        region = p["region"]
        home = self.market(p, "home")
        end_ts = int(home.ts or max([self.market(p, h).ts or 0 for h in houses]) or time.time())
        end_h, end_d = end_ts // charts.HOUR, end_ts // charts.DAY
        rows, last = {}, {}
        for h, hid in houses.items():
            m = self.market(p, h)
            lo = (end_h - charts.WEB_HOURS - 24) * charts.HOUR  # (a day more: the first candle's open)
            dlo = (end_d - charts.WEB_DAYS - 7) * charts.DAY
            if m.filtered:
                lo, dlo = max(lo, m.since), max(dlo, int(m.since) - int(m.since) % charts.DAY)
            until = int(m.until) if m.until else 2 ** 40
            pts = self.db.rows("SELECT ts, min_price, market_value, quantity FROM price_history WHERE region=? AND "
                               "house_id=? AND item_key=? AND ts>=? AND ts<=? ORDER BY ts", (region, hid, key, lo, until))
            sold = self.db.rows("SELECT ts, units, value FROM sales WHERE region=? AND house_id=? AND item_key=? "
                                "AND ts>=? AND ts<=? ORDER BY ts", (region, hid, key, lo, until))
            days = [dict(r) for r in self.db.q(
                "SELECT day, open, high, low, close, min_low, qty_sum, points, sold FROM price_daily WHERE region=? "
                "AND house_id=? AND item_key=? AND day>=? AND day<=? ORDER BY day", (region, hid, key, dlo, until))]
            hr, dr = charts.hourly_rows(pts, sold), charts.daily_rows(days)
            rows[h] = (hr, dr)
            lh = next(([r[0] * charts.HOUR, r[4]] for r in reversed(hr) if r[4] is not None), None)
            ld = [dr[-1][0] * charts.DAY, dr[-1][4]] if dr else None
            last[h] = lh if lh and (not ld or lh[0] > ld[0]) else ld
        main = house_label if any(rows[house_label]) else next((h for h in houses if any(rows[h])), house_label)
        picked = charts.auto(*rows[main], end_h, end_d)
        tfs = []
        for name, base, k, n, off in charts.TIMEFRAMES:
            counts = {h: len(charts.build(*rows[h], name, end_h, end_d)[0]) for h in houses}
            tfs.append({"key": name, "has": any(counts.values()), "candles": counts.get(main, 0), "shown": n,
                        "span": n * k * (charts.HOUR if base == "h" else charts.DAY)})
        has = {t["key"]: t["has"] for t in tfs}
        auto = tf not in charts.TF or not has[tf]
        tf = picked if auto else tf
        out = {"key": key, "house": house_label, "tf": tf, "auto": auto, "picked": picked, "timeframes": tfs,
               "end_ts": end_ts, "house_names": self.house_names(p),
               "since": self.db.scalar("SELECT MIN(ts) FROM snapshots WHERE region=?", (region,), default=None),
               "houses": {h: {"last": last[h], "bars": []} for h in houses}}
        if tf:
            name, base, k, n, off = charts.TF[tf]
            web_n = (charts.WEB_HOURS if base == "h" else charts.WEB_DAYS) // k
            for h in houses:
                bars, end = charts.build(*rows[h], tf, end_h, end_d, n=web_n)
                out["houses"][h]["bars"] = [[b[0]] + [round(x, 2) if isinstance(x, float) else x for x in b[1:]] for b in bars]
                out.update(base=base, k=k, off=off, end=end, first=end - web_n + 1)
        return out

    def item_sources(self, p, iid):
        """Where an item comes from, for the item drawer's Sources (the addon's item view has the
        same): merchants, crafting, creatures that drop it, world drops, containers, quest rewards."""
        f = addon.item_sources(self, p).get(iid) or [""] * 6
        items = self.items()
        out = {"bop": f[5] == "p"}
        if f[0]:
            name, price = f[0].rsplit(",", 1)
            out["vendor"] = {"name": name, "price": int(price)}
        if f[1]:
            prof, skill, cost = f[1].rsplit(",", 2)
            out["craft"] = {"profession": prof, "skill": int(skill.lstrip("~")) if skill else None,
                            "skill_exact": not skill.startswith("~"), "cost": int(cost)}
        if f[2]:
            out["world"] = int(f[2])
        out["containers"] = [{"id": int(c), "name": (items.get(int(c)) or {}).get("name") or f"Item #{c}", "chance": int(ch) / 10000}
                             for c, ch in (b.split(",") for b in f[3].split(";") if b)]
        out["quests"] = [q for q in f[4].split(";") if q]
        out["drops"] = self.dropped_by(p, iid)
        return out

    def dropped_by(self, p, iid, limit=8):
        """The creatures that drop an item (Sources): droppers' first, the verified rates first
        (bestiary.drop_verified: seen 5+ times on that creature), each group likeliest first, the rare
        recipe drops only the 1.12 tables list among them; each one's chance a kill and its basis as
        its creature view and Drops in have them (drop_row), the ones you can fight (the addon's
        ns.SourceDrops lists the same). A random world drop: none, as Drops in and the learn note say
        (one creature's rate for it says nothing)."""
        if self.mob_data()["world"].get(iid):
            return []
        data = self.bestiary_data()
        valuer = self._valuer(p)
        name = (valuer.items.get(iid) or {}).get("name") or f"Item #{iid}"
        out = []
        for ch, nid, sure, d in self.droppers(p["faction"]).get(iid, ()):
            out.append(self.drop_row(data, nid, ch, d, name))
            if len(out) >= limit:
                break
        return out

    def drop_row(self, data, nid, ch, d, name):
        """One creature's chance to drop an item, as Sources and Drops in show it: {npc, name, chance,
        verified, tag, basis (its creature view's words)}. d: bestiary.load's drop; None: a rare recipe
        drop only forever-db's 1.12 tables list (recipe_sources), an assumption at their chance."""
        c = data["creatures"][nid]
        if d is None:
            return {"npc": nid, "name": c["name"], "chance": ch, "verified": False, "tag": "assumption",
                    "basis": bestiary.rare_recipe_basis(int(round(ch * 10000)))}
        how, classic, factor = bestiary.drop_parts(d)
        sure = d[2] == "rec"
        return {"npc": nid, "name": c["name"], "chance": ch, "verified": sure, "tag": staticdata.drop_label(sure),
                "basis": bestiary.drop_basis(d[2], d[3], d[4], d[5] if len(d) > 5 else 0, how, classic, factor,
                                             name, bestiary.level_of(c), c.get("est"), int(round(ch * 10000)))}

    def droppers(self, faction):
        """{item: [(chance, creature, verified, drop)]}: every creature you can fight that drops each
        item, the verified rates first (bestiary.drop_verified: seen 5+ times on that creature), each
        group likeliest first, then by creature: the order Sources, Drops in and the learn note share
        (the addon's ns.DroppedBy sorts Bestiary.lua's the same). drop: bestiary.load's, its rate as
        the creature's Enemies view has it; None: a rare recipe drop only forever-db's 1.12 tables list
        (recipe_sources, under its 0.5% floor), an assumption at their chance."""
        def compute():
            data = self.bestiary_data()
            idx, have = collections.defaultdict(list), set()
            fight = {}

            def ok(nid):
                if nid not in fight:
                    c = data["creatures"].get(nid)
                    fight[nid] = bool(c) and bestiary.hostile(c, faction, bestiary.has_loot(data, nid))
                return fight[nid]
            for nid, ds in data["drops"].items():
                if not ok(nid):
                    continue
                for d in ds:
                    ch = round(d[1], 4)
                    if ch > 0:
                        idx[d[0]].append((ch, nid, d[2] == "rec", d))
                        have.add((d[0], nid))
            for iid, nid, ch in self.db.rows("SELECT item_id, source_id, chance FROM recipe_sources WHERE kind='c'"):
                ch = round(ch or 0, 4)
                if ch > 0 and (iid, nid) not in have and ok(nid):
                    idx[iid].append((ch, nid, False, None))
                    have.add((iid, nid))
            for v in idx.values():
                v.sort(key=lambda x: (not x[2], -x[0], x[1]))
            return dict(idx)
        return self.cached(("droppers", faction) + self._bestiary_key(), compute, keep=16)

    def search_items(self, p, q, limit=60):
        home = self.market(p, "home")
        rows = self.db.q("SELECT id, name, quality FROM items WHERE name LIKE ? ORDER BY length(name), name LIMIT ?",
                         (f"%{q}%", limit))
        keys_by_item = {}
        for k, iid in home.item_of.items():
            keys_by_item.setdefault(iid, []).append(k)
        out = []
        for r in rows:
            for k in (keys_by_item.get(r["id"]) or [str(r["id"])])[:5]:
                out.append({"key": k, "item_id": r["id"], "name": r["name"], "quality": r["quality"],
                            "variant": ":" in k, "price": home.mv.get(k), "qty": home.quantity(k)})
        return out

    def _names(self, ids):
        items = self.items()
        return {str(i): items[i]["name"] for i in ids if (items.get(i) or {}).get("name")}

    # ---- status --------------------------------------------------------------------------
    def status(self, user):
        p = self.profile(user)
        cid, secret = config.credentials()
        houses = config.houses_for(p, other=p["track_other_faction"])
        index = {h["id"]: h["name"] for h in (self.db.kv_get(f"house_index:{p['region']}") or [])}
        warnings = []
        expected = {"home": p["faction"], "blackwater": "blackwater",
                    "other": "horde" if p["faction"] == "alliance" else "alliance"}
        house_info = {}
        for label, hid in houses.items():
            name = index.get(hid)
            if name and expected[label] not in name.lower():
                warnings.append(f"House {hid} is named '{name}', expected {expected[label].title()}. "
                                "The community house mapping may have changed.")
            house_info[label] = {
                "id": hid, "name": name, "last_ts": self._snapshot_ts(p["region"], hid) or None,
                "snapshots": self.db.scalar("SELECT COUNT(DISTINCT ts / 3600) FROM snapshots WHERE region=? AND house_id=?",
                                            (p["region"], hid), 0),
                "auctions": self.db.scalar("SELECT COUNT(*) FROM listings WHERE region=? AND house_id=?",
                                           (p["region"], hid), 0),
            }
        live_ids = self.db.kv_get(f"rulesets:{p['region']}") or config.DEFAULT_RULESET_IDS
        order = [2, 1, 3, 15, 4]
        ruleset_ids = sorted(set(live_ids) | {p["ruleset"]}, key=lambda i: order.index(i) if i in order else 99)
        char = p.get("character") or {}
        if char.get("ruleset") and char["ruleset"] != p["ruleset"]:
            warnings.append(f"Your imported character {char.get('name', '')} plays on "
                            f"{config.RULESETS.get(char['ruleset'], char.get('ruleset_name'))}, but the app is set to "
                            f"{config.RULESETS.get(p['ruleset'])}. Prices may be from the wrong auction house.")
        if char.get("faction") and char["faction"] != p["faction"]:
            warnings.append(f"Your imported character is {char['faction'].title()}, but the app is set to "
                            f"{p['faction'].title()}.")
        # downloads that keep failing: the page's not-live banner gives the cause (with these as
        # its details) instead of a second warning
        download_errors = []
        names = self.house_names(p)
        for label, hid in houses.items():
            for chain in auctions.FEEDS:
                h = self.db.kv_get(f"feed:{p['region']}:{hid}:{chain}") or {}
                if h.get("error") and (h.get("error_at", 0) > h.get("ok_at", 0)):
                    download_errors.append({"house": names.get(label, label), "feed": chain, "error": str(h["error"]),
                                            "at": h.get("error_at")})
        if p["ruleset"] not in live_ids:
            warnings.append(f"The {config.RULESETS.get(p['ruleset'], 'chosen')} ruleset isn't live in this "
                            "region, so its auction houses are empty. Pick another ruleset in My Character.")
        thr_err = self.db.kv_get("thresholds_error")
        if thr_err and not self.db.kv_get("thresholds_meta"):
            warnings.append("Couldn't download recipe skill levels from wago.tools, so recipes aren't "
                            f"filtered by skill. ({thr_err})")
        from .server import VERSION
        return {
            "version": VERSION,
            "mode": config.MODE,
            "user": user,
            "has_credentials": bool(cid and secret),
            "profile": p,
            "houses": house_info,
            "job": self.job.snapshot(),
            "warnings": warnings,
            "download_errors": download_errors,
            "professions": staticdata.professions(self.db),
            "items_cached": self.db.scalar("SELECT COUNT(*) FROM items", default=0),
            "thresholds": self.db.kv_get("thresholds_meta"),
            "last_refresh": self.db.kv_get("last_refresh"),
            "refresh_minutes": config.REFRESH_MINUTES,
            "next_check_at": int(self.next_check_at()) if config.REFRESH_MINUTES and cid else None,
            "background": service.status() if config.MODE != "server" else None,
            "token": self.token_info(),
            "alerts": [dict(r) for r in self.db.q(
                "SELECT id, ts, item_key, house_id, text, seen FROM alert_events WHERE user=? ORDER BY id DESC",
                (user,))],
            "rulesets": [[i, config.RULESETS.get(i, f"Ruleset {i}")] for i in ruleset_ids],
            "own_material_names": self._names([int(k) for k in p["own_materials"]]),
            "addon": addon.status(self.db) if config.MODE != "server" else None,
            "update": updater.status(self.db) if config.MODE != "server" else None,
            "foreverdb": self.db.kv_get("foreverdb_meta"),
            "regions": config.REGIONS,
            "now": int(time.time()),
            "data_range": self.provenance(p),
            "feed": feed.status(self.db, p),
        }

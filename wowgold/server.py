"""Web server: JSON API + the single-page UI in /web.

local mode:  listens on 127.0.0.1, opens your browser, credentials can be set in the UI.
server mode: listens on 0.0.0.0 inside a container, meant to sit behind Caddy (or another
             reverse proxy) that handles HTTPS and logins and passes the username in
             WOWGOLD_USER_HEADER. Credentials come only from environment variables.
"""
import argparse
import json
import math
import os
import re
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import addon, bestiary, config, farming, feed, papertrade, remote, service, tracker, updater
from .app import App
from .blizzard import ApiError, AuthError, BlizzardClient
from .version import VERSION  # noqa: F401  (also read by tools and the installer)

DEFAULT_PORT = 8650
BG_WAIT_SECONDS = int(os.environ.get("WOWGOLD_BG_WAIT", "60"))  # background copy re-checks this often
APP_ID = "wowgold"
USER_RE = re.compile(r"[^A-Za-z0-9_.@+-]")
CLIENT_GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
MIME = {
    ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8",
}


def _int(v, default, lo, hi):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


# rows a page of the Enemies, Market and Farming lists (the addon's pages are the same size)
PAGE_LIMITS = {"bestiary": 80, "market": 60, "farming": 40, "xp": 40}
# Farming's creatures from the app: its best this many around your level (the addon gets as many)
FARMING_TOP = farming.GOLD_TOP  # (the game's Gold list is as long)
# the orders the Farming list takes from the page: a row's value (rows without one go last)
FARMING_SORTS = {
    "gold_h": lambda r: r.get("gold_h"),
    "value_kill": lambda r: r.get("value_kill"),
    "kills_h": lambda r: r.get("kills_h"),
    "max_level": lambda r: r.get("max_level"),
    "name": lambda r: (r.get("name") or "").lower(),
    "trip": lambda r: (r.get("trip") or {}).get("min"),
}
# the orders Farming's XP list takes (to_level: the time to your next level, longest first like the
# other columns, so the fewest XP an hour first)
XP_SORTS = {
    "xp_h": lambda r: r.get("xp_h"),
    "xp": lambda r: r.get("xp"),
    "kills_h": lambda r: r.get("kills_h"),
    "to_level": lambda r: r.get("level_h"),
    "gold_h": lambda r: r.get("gold_h"),
    "max_level": lambda r: r.get("max_level"),
    "name": lambda r: (r.get("name") or "").lower(),
    "trip": lambda r: (r.get("trip") or {}).get("min"),
}


def _page(rows, qs, kind, total=None):
    """One page of a list: `offset` (the first row, from 0) and `limit` (rows a page) from the
    query, with the list's `total`."""
    limit = _int(qs.get("limit"), PAGE_LIMITS[kind], 1, 500)
    total = len(rows) if total is None else total
    offset = _int(qs.get("offset"), 0, 0, max(0, total - 1))
    return {"rows": rows[offset:offset + limit], "total": total, "offset": offset, "limit": limit}


def _sorted(rows, qs, sorts, by_gold=()):
    """The rows in the order the query asks (`sort`, a key of `sorts`, highest first; `asc=1`
    lowest first), rows without a value last; as they came for any other order. A creature list
    ordered by gold (a key in by_gold) has the verified creatures first, each group in the order
    asked (bestiary.rank_key)."""
    val = sorts.get(qs.get("sort"))
    if not val:
        return rows
    have = sorted((r for r in rows if val(r) is not None), key=val, reverse=qs.get("asc") != "1")
    if qs.get("sort") in by_gold:
        have.sort(key=lambda r: not r.get("verified"))  # (stable: each group keeps the order asked)
    return have + [r for r in rows if val(r) is None]


def _pattern_profit(r, want="all"):
    """The best profit among an item's patterns of the type `want` ("all": any; 0 when none says)."""
    return max([s.get("profit") or 0 for s in r.get("signals") or [] if want == "all" or s.get("type") == want] or [0])


def _patterns(rows, want="all"):
    """The Market's Patterns: the items showing a pattern of the type `want` ("all": any), best
    profit first, then the strongest; with the pattern picker's counts (items showing each type)
    and how many show any."""
    rows = [r for r in rows if r.get("signals")]
    counts = {}
    for r in rows:
        for t in {s.get("type") for s in r["signals"]} - {None}:
            counts[t] = counts.get(t, 0) + 1
    shown = rows if want == "all" else [r for r in rows if any(s.get("type") == want for s in r["signals"])]
    return sorted(shown, key=lambda r: (-_pattern_profit(r, want), -(r.get("strength") or 0))), counts, len(rows)


def _sanitize(v):
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: _sanitize(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_sanitize(x) for x in v]
    return v


# ---- the first-start setup: ruleset, faction, then an optional API key ------------------------
SHARED_FEED_RULESETS = {1}  # rulesets the shared price feed covers (block E: PvP, where every current user plays)
SETUP_RULESET = 1           # shown first and picked unless the imported character says otherwise (PvP)
RULESET_ORDER = (1, 2, 3, 15, 4)


def setup_needed(app, user):
    """A profile that was never set up sees the setup once. An install that already has an API key
    but never saved a profile (it ran on the defaults) isn't new, so it doesn't."""
    if app.profile(user)["setup_done"]:
        return False
    has_key = all(config.credentials())
    return not (has_key and not app.db.scalar("SELECT 1 FROM profiles WHERE user=?", (user,)))


def setup_prefill(app, user):
    """What the setup asks, filled in where the app can tell: the faction of the character the addon
    last saw (else the imported character's), the imported character's ruleset (else PvP)."""
    p = app.profile(user)
    char = p.get("character") or {}
    out = {"ruleset": char.get("ruleset") if char.get("ruleset") in config.HOUSES else SETUP_RULESET,
           "faction": char.get("faction") if char.get("faction") in config.FACTIONS else None,
           "character": None}
    if config.MODE != "server":
        try:
            root = addon.wow_dir(app.db)
            saved = addon.read_saved(root)[0] if root else None
            _key, c = addon._char_for(saved, p) if isinstance(saved, dict) else (None, None)
            faction = str(c.get("faction") or "").lower() if isinstance(c, dict) else ""
            if faction in config.FACTIONS:
                out["faction"], out["character"] = faction, str(c.get("name") or "")[:40] or None
        except Exception:  # noqa: BLE001 - no prefill: the player picks
            traceback.print_exc()
    live = app.db.kv_get(f"rulesets:{p['region']}") or config.DEFAULT_RULESET_IDS
    ids = [i for i in RULESET_ORDER if i in set(live) | {SETUP_RULESET, out["ruleset"]}]
    out["rulesets"] = [[i, config.RULESETS.get(i, f"Ruleset {i}")] for i in ids]
    out["shared"] = sorted(SHARED_FEED_RULESETS)
    return out


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second program bind a port that's already in use, so a
    # second copy would silently share the port. Ask for exclusive use there instead.
    allow_reuse_address = sys.platform != "win32"

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], CLIENT_GONE):
            return  # a browser that closed or reloaded before its request arrived: nothing went wrong here
        super().handle_error(request, client_address)

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class InstanceLock:
    """An OS-level lock on data/wowgold.lock, so only one copy of the app writes the database
    (whatever port it ended up on). Released automatically if the process dies."""

    def __init__(self, path):
        self.path = path
        self.fh = None

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+")
        try:
            if sys.platform == "win32":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self.fh = fh
        return True


class Handler(BaseHTTPRequestHandler):
    app: App = None
    server_version = f"wowgold/{VERSION}"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    # ---- plumbing -----------------------------------------------------------------
    @property
    def server_mode(self):
        return config.MODE == "server"

    def _user(self):
        if not self.server_mode:
            return "local"
        user = USER_RE.sub("", self.headers.get(config.USER_HEADER) or "")[:64]
        return user or "default"

    def _hostname(self):
        return (self.headers.get("Host") or "").rsplit(":", 1)[0].lower()

    def _remote(self):
        """A request from your phone through `tailscale serve` (Host is this PC's *.ts.net name)."""
        return not self.server_mode and remote.is_remote_host(self._hostname())

    def _host_ok(self):
        if self.server_mode:  # the reverse proxy decides who gets in
            return True
        host = self._hostname()
        if host in remote.LOCAL_HOSTS:
            return True
        return remote.is_remote_host(host) and remote.enabled()

    def _authed(self):
        return not self._remote() or remote.check(remote.token_from(self.headers.get("Cookie")))

    def _client(self):
        return (self.headers.get("Tailscale-User-Login") or self.headers.get("X-Forwarded-For")
                or self.client_address[0])

    def _send(self, code, body, ctype="application/json", cache=False, headers=None):
        if not isinstance(body, bytes):
            body = json.dumps(_sanitize(body), separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=300" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self._remote():
            self.send_header("Strict-Transport-Security", "max-age=31536000")
            self.send_header("X-Frame-Options", "DENY")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        try:
            self.end_headers()
            self.wfile.write(body)
        except CLIENT_GONE:
            # the browser closed the connection (page reloaded, tab closed): nothing to report
            self.close_connection = True

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n)) if n else {}

    def _qs(self):
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}

    @staticmethod
    def _house(qs):
        return "blackwater" if qs.get("house") == "blackwater" else "home"

    # ---- routing ------------------------------------------------------------------
    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden"})
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/"):
            if path != "/api/ping" and not self._authed():
                return self._send(401, {"error": "Sign in first.", "login_required": True})
            return self._api("GET", path, self._qs(), None)
        return self._static(path)

    def do_POST(self):
        # The custom header can't be sent cross-site without a CORS preflight we never
        # approve, so other web pages can't post to this app.
        if not self._host_ok() or self.headers.get("X-WoWGold") != "1":
            return self._send(403, {"error": "forbidden"})
        try:
            body = self._json_body()
        except (ValueError, json.JSONDecodeError):
            return self._send(400, {"error": "invalid JSON"})
        path = urllib.parse.urlparse(self.path).path
        if self._remote():
            if path == "/api/login":
                try:
                    token = remote.login(body.get("password") if isinstance(body, dict) else None, self._client())
                except PermissionError as e:
                    return self._send(403, {"error": str(e)})
                return self._send(200, {"ok": True}, headers={"Set-Cookie": remote.cookie_header(token)})
            if not self._authed():
                return self._send(401, {"error": "Sign in first.", "login_required": True})
            if path == "/api/logout":
                remote.logout(remote.token_from(self.headers.get("Cookie")))
                return self._send(200, {"ok": True}, headers={"Set-Cookie": remote.cookie_header("", 0)})
            if ("POST", path) in remote.PC_ONLY:
                return self._send(403, {"error": "That setting can only be changed on the PC itself."})
        return self._api("POST", path, self._qs(), body or {})

    def _api(self, method, path, qs, body):
        app, user = self.app, self._user()
        try:
            route = (method, path)
            if route == ("GET", "/api/ping"):
                return self._send(200, {"app": APP_ID, "version": VERSION})
            if route == ("GET", "/api/status"):
                app.touch_profile(user)
                return self._send(200, {**app.status(user), "remote_session": self._remote(),
                                        "setup_needed": setup_needed(app, user)})
            if route == ("GET", "/api/setup"):
                return self._send(200, setup_prefill(app, user))
            if route == ("POST", "/api/credentials"):
                if self.server_mode:
                    return self._send(403, {"error": "Credentials are set by the server admin (.env file)."})
                return self._send(200, self._save_credentials(body))
            if route == ("POST", "/api/settings"):
                return self._send(200, self._save_settings(user, body))
            if route == ("POST", "/api/background"):
                if self.server_mode:
                    return self._send(403, {"error": "Only available in the desktop version."})
                try:
                    st = service.enable() if body.get("on") else service.disable()
                except Exception as e:  # noqa: BLE001 - shown in the UI
                    return self._send(500, {"error": f"Couldn't change the background setting: {e}"})
                return self._send(200, {"background": st})
            if route == ("POST", "/api/feed"):  # Settings: the shared prices on or off
                if self.server_mode:
                    return self._send(403, {"error": "Only available in the desktop version."})
                feed.set_enabled(app.db, bool(body.get("on")))
                if body.get("on"):
                    app.next_feed_at = 0  # check right away
                return self._send(200, {"feed": feed.status(app.db, app.profile(user))})
            if route == ("POST", "/api/app"):
                action = body.get("action")
                if self.server_mode or action not in ("restart", "quit"):
                    return self._send(400, {"error": "unsupported"})
                self._send(200, {"ok": True, "action": action})
                threading.Timer(0.5, _restart if action == "restart" else _quit).start()
                return None
            if route == ("GET", "/api/update"):
                if self.server_mode:
                    return self._send(403, {"error": "Only available in the desktop version."})
                if qs.get("check"):
                    app.check_update(force=True)
                return self._send(200, updater.status(app.db))
            if route == ("POST", "/api/update"):
                if self.server_mode:
                    return self._send(403, {"error": "Only available in the desktop version."})
                if body.get("action") == "check":
                    app.check_update(force=True)
                    return self._send(200, updater.status(app.db))
                if body.get("action") != "install":
                    return self._send(400, {"error": "unsupported"})
                return self._start("Updating the app", app.install_update)
            if route == ("POST", "/api/refresh"):
                app.request_refresh()
                return self._send(200, {"started": True})
            if route == ("POST", "/api/resync"):
                if self.server_mode:
                    return self._send(403, {"error": "Only available in the desktop version."})
                return self._start("Reloading game data", app.resync_static)
            if route == ("POST", "/api/import-character"):
                name, surname = (body.get("name") or "").strip(), (body.get("surname") or "").strip()
                if not name or not surname:
                    return self._send(400, {"error": "Enter both the character's name and surname."})
                try:
                    return self._send(200, {"profile": app.import_character(user, name, surname)})
                except LookupError as e:
                    return self._send(404, {"error": str(e)})
            if route == ("POST", "/api/addon"):
                if self.server_mode:
                    return self._send(403, {"error": "Only available in the desktop version."})
                action = body.get("action")
                try:
                    if action == "path":
                        addon.set_path(app.db, str(body.get("path") or ""))
                    elif action == "install":
                        res = addon.install(app.db, app)
                        return self._send(200, {"result": res, "addon": addon.status(app.db)})
                    elif action == "uninstall":
                        addon.uninstall(app.db)
                    elif action == "sync_gold":
                        addon.set_sync_gold(app.db, body.get("on"))
                    elif action == "sync":
                        summary = addon.import_saved(app, user, force=True)
                        addon.write_data(app, user)
                        if summary and summary.get("terrain"):
                            app.start("Reading the ground for map lines", app.sync_terrain)
                        return self._send(200, {"result": summary, "addon": addon.status(app.db),
                                                "profile": app.profile(user)})
                    else:
                        return self._send(400, {"error": "unknown action"})
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"addon": addon.status(app.db)})
            if route == ("GET", "/api/remote"):
                return self._send(200, remote.status(self.server.server_address[1]))
            if route == ("POST", "/api/remote"):
                if self.server_mode:
                    return self._send(403, {"error": "Only available in the desktop version."})
                action = body.get("action")
                try:
                    if action == "password":
                        remote.set_password(body.get("password"))
                    elif action == "enable":
                        remote.set_enabled(bool(body.get("on")))
                    elif action == "signout":
                        remote.sign_out_all()
                    else:
                        return self._send(400, {"error": "unknown action"})
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, remote.status(self.server.server_address[1]))
            if route == ("POST", "/api/party"):
                name, surname = (body.get("name") or "").strip(), (body.get("surname") or "").strip()
                if body.get("action") == "remove":
                    return self._send(200, {"profile": app.remove_party_member(user, name, surname)})
                if not name or not surname:
                    return self._send(400, {"error": "Enter both the character's name and surname."})
                try:
                    return self._send(200, {"profile": app.add_party_member(user, name, surname)})
                except LookupError as e:
                    return self._send(404, {"error": str(e)})
            if route == ("POST", "/api/alerts"):
                p = app.profile(user)
                action = body.get("action")
                if action == "seen":
                    app.db.x("UPDATE alert_events SET seen=1 WHERE user=?", (user,))
                    return self._send(200, {"ok": True})
                alerts_list = [a for a in p["alerts"] if a["id"] != body.get("id")]
                if action == "add":
                    a = body.get("alert") or {}
                    a["id"] = f"a{int(time.time() * 1000) % 10**12}"
                    alerts_list.append(a)
                    app.db.x("DELETE FROM kv WHERE key=?", (f"alert_state:{user}:{a['id']}",))
                return self._send(200, {"profile": app.save_profile(user, {"alerts": alerts_list})})
            if route == ("POST", "/api/track"):
                kind = body.get("kind") if body.get("kind") in ("creature",) else None
                tid = _int(body.get("id"), 0, 0, 10 ** 7)
                track = {"kind": kind, "id": tid, "name": str(body.get("name") or "")[:60],
                         "ts": int(time.time())} if kind and tid else None
                prof = app.save_profile(user, {"track": track})
                synced = bool(app.db.kv_get("addon"))  # the addon is set up: rewrite its data now
                if synced:
                    app.sync_addon()
                return self._send(200, {"profile": prof, "synced": synced})
            if route == ("POST", "/api/watchlist"):
                p = app.profile(user)
                wl = [k for k in p["watchlist"] if k != body.get("key")]
                if body.get("on") and body.get("key"):
                    wl.append(str(body["key"]))
                return self._send(200, {"profile": app.save_profile(user, {"watchlist": wl})})

            p = app.profile(user)

            def data(d):  # every analysis says which snapshots (dates) its numbers come from
                return self._send(200, {**d, "data_range": app.provenance(p)})

            if route == ("GET", "/api/crafting"):
                if qs.get("view") == "soon":  # "Coming up": what your next skill points unlock
                    rows, meta = app.run_crafting_soon(config.for_tab(p, "crafting"))
                else:
                    rows, meta = app.run_crafting(config.for_tab(p, "crafting"))
                return data({"rows": rows, "meta": meta, "view": "soon" if qs.get("view") == "soon" else "now",
                             "trainers": {str(k): v for k, v in app.run_trainers(p).items()},
                             "training": {str(k): v for k, v in app.training(p).items()}})
            if route == ("GET", "/api/flips"):
                return data({"rows": app.run_flips(config.for_tab(p, "deals"), self._house(qs))})
            if route == ("GET", "/api/vendor"):
                if qs.get("dir") == "buy":  # buy from an NPC vendor, sell on the auction house
                    return data({"rows": app.run_vendor_buy(config.for_tab(p, "deals"), self._house(qs)), "dir": "buy"})
                return data({"rows": app.run_vendor(config.for_tab(p, "deals"), self._house(qs))})
            if route == ("GET", "/api/forever"):
                return data(app.run_forever(config.for_tab(p, "deals")))
            if route == ("GET", "/api/arbitrage"):
                return data({"rows": app.run_arbitrage(config.for_tab(p, "deals"))})
            tz = _int(qs.get("tz"), 0, -900, 900)
            if route == ("GET", "/api/trends"):
                d = app.run_trends(p, self._house(qs), tz)
                return data({**d, "rows": [r for r in d["rows"] if r["signals"]]})
            if route == ("GET", "/api/market"):
                chip = qs.get("chip", "all")
                out = dict(app.run_market(p, self._house(qs), tz, "all" if chip == "patterns" else chip,
                                          qs.get("q", "")[:60], qs.get("thin") == "1", limit=None))
                if chip == "patterns":  # items showing a pattern (of the type picked): best profit first
                    out["rows"], out["sig_counts"], out["sig_all"] = _patterns(out["rows"], qs.get("sig", "all")[:20] or "all")
                    out["total"] = len(out["rows"])
                out.update(_page(out["rows"], qs, "market", out.get("total")))
                out["holidays"] = app.run_holidays()
                return data(out)
            if route == ("GET", "/api/item"):
                if not qs.get("key"):
                    return self._send(400, {"error": "key required"})
                if qs.get("part") == "own":  # (a row's drill-down: the item's text, Used in and Drops in alone)
                    iid = qs["key"][:64].split(":")[0]
                    if not iid.isdigit():
                        return self._send(400, {"error": "bad key"})
                    return data(app.item_own(p, int(iid)))
                house = qs.get("house") if qs.get("house") in ("home", "other", "blackwater") else "home"
                return data(app.item_detail(p, qs["key"][:64], house, tz))
            if route == ("GET", "/api/chart"):
                if not qs.get("key"):
                    return self._send(400, {"error": "key required"})
                house = qs.get("house") if qs.get("house") in ("home", "other", "blackwater") else "home"
                return data(app.chart_data(p, qs["key"][:64], house, qs.get("tf", "auto")[:4]))
            if route == ("GET", "/api/farming"):
                out = dict(app.run_farming(config.for_tab(p, "farming"), _int(qs.get("level"), 0, 0, 80) or None,
                                           top=FARMING_TOP))
                out.update(_page(_sorted(out["rows"], qs, FARMING_SORTS, bestiary.GOLD_SORTS), qs, "farming"))
                out["top"] = FARMING_TOP
                return data(out)
            if route == ("GET", "/api/bestiary"):
                rank = qs.get("rank")
                out = dict(app.run_bestiary(
                    config.for_tab(p, "enemies"), qs.get("q", "")[:60], _int(qs.get("lo"), None, 0, 80), _int(qs.get("hi"), None, 0, 80),
                    int(rank) if rank and rank.isdigit() else None, _int(qs.get("zone"), None, 0, 100000),
                    qs.get("type", "")[:30] or None, qs.get("sort", "ease"), qs.get("then", "gold_h"),
                    _int(qs.get("level"), 0, 0, 80) or None, qs.get("drops") == "1"))
                out.update(_page(out["rows"], qs, "bestiary", out.get("total")))
                return data(out)
            if route == ("GET", "/api/creature"):
                # opened from Farming: at Farming's competition (the numbers of the row it was opened from)
                tab = "farming" if qs.get("tab") == "farming" else "enemies"
                c = app.creature_detail(config.for_tab(p, tab), _int(qs.get("id"), 0, 0, 10 ** 7), _int(qs.get("level"), 0, 0, 80) or None)
                return data(c) if c else self._send(404, {"error": "unknown creature"})
            if route == ("GET", "/api/xp"):
                out = dict(app.run_xp(config.for_tab(p, "farming"), _int(qs.get("level"), 0, 0, 80) or None,
                                      top=bestiary.XP_TOP))
                out.update(_page(_sorted(out["rows"], qs, XP_SORTS, bestiary.GOLD_SORTS), qs, "xp"))
                out["top"] = bestiary.XP_TOP
                return data(out)
            if route == ("GET", "/api/quests"):
                return data(app.run_quests(config.for_tab(p, "farming"), _int(qs.get("level"), 0, 0, 80) or None, qs.get("sort", "xp")))
            if route == ("GET", "/api/containers"):
                return data({"rows": app.run_containers(p)["rows"]})
            if route == ("GET", "/api/gathering"):
                out = dict(app.run_gathering(config.for_tab(p, "gathering"), party=qs.get("party") == "1"))
                out["trainers"] = {str(k): v for k, v in app.run_trainers(p).items()}
                out["training"] = {str(k): v for k, v in app.training(p).items()}
                return data(out)
            if route == ("GET", "/api/plan"):
                out = app.run_plan(config.for_tab(p, "plan"), qs.get("mode", "gold"), party=qs.get("party") == "1",
                                   include_unproven=qs.get("unproven") == "1")
                return data(dict(out, paper=papertrade.summary(app.db, user), sessions=tracker.recent(app.db, user)))
            if route == ("GET", "/api/search"):
                return data({"rows": app.search_items(p, qs.get("q", "")[:60])})
            return self._send(404, {"error": "not found"})
        except ApiError as e:
            return self._send(502, {"error": f"Blizzard API error: {e}"})
        except Exception as e:  # noqa: BLE001 - reported to the UI
            traceback.print_exc()
            return self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def _start(self, name, fn, *args):
        if not self.app.start(name, fn, *args):
            return self._send(409, {"error": "Another task is still running, try again when it finishes."})
        return self._send(200, {"started": name})

    def _save_credentials(self, body):
        cid = (body.get("client_id") or "").strip()
        secret = (body.get("client_secret") or "").strip()
        if not cid or not secret:
            return {"ok": False, "error": "Both the client ID and the client secret are required."}
        try:
            BlizzardClient(cid, secret, "us").token(force=True)
        except AuthError:
            return {"ok": False, "error": "Blizzard didn't accept this Client ID and Client Secret. Copy both again."}
        except ApiError:
            return {"ok": False, "error": "Couldn't reach Blizzard to test the key. Check your internet connection."}
        config.save_credentials(cid, secret)
        self.app.request_refresh()
        return {"ok": True}

    def _save_settings(self, user, body):
        before = self.app.profile(user)
        after = self.app.save_profile(user, {k: v for k, v in body.items() if k != "watchlist"})
        changed_houses = any(before[k] != after[k] for k in ("region", "ruleset", "faction"))
        new_profs = {p["id"] for p in after["professions"]} - {p["id"] for p in before["professions"]}
        started = False
        if (changed_houses or new_profs) and config.credentials()[0]:
            self.app.request_refresh()
            started = True
        return {"profile": after, "sync_started": started}

    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        target = (config.WEB_DIR / urllib.parse.unquote(path).lstrip("/")).resolve()
        if config.WEB_DIR.resolve() not in target.parents or not target.is_file():
            return self._send(404, b"not found", "text/plain")
        # fixed table: on Windows the registry can map .js to text/plain, which browsers refuse
        ctype = MIME.get(target.suffix.lower(), "application/octet-stream")
        return self._send(200, target.read_bytes(), ctype, cache="/vendor/" in path)


def _already_running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.loads(r.read()).get("app") == APP_ID
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _restart():
    """Replace this process with a fresh copy of itself (same arguments), e.g. after an
    update. The listening socket isn't inherited, so the new copy can bind the port."""
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} restarting", flush=True)
    os.execv(sys.executable, [sys.executable] + sys.argv)


def _quit():
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} quit from the app", flush=True)
    os._exit(0)  # sqlite rolls back any half-written transaction on next open


def _log_to_file():
    """pythonw/systemd have no console: send output to data/wowgold.log (kept under ~2 MB)."""
    path = config.DATA_DIR / "wowgold.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 2_000_000:
        path.replace(path.with_name("wowgold.log.1"))
    f = open(path, "a", buffering=1, encoding="utf-8", errors="replace")
    sys.stdout = sys.stderr = f


def main(argv=None):
    p = argparse.ArgumentParser(description="WoW Forever gold-making finder")
    p.add_argument("--port", type=int, default=int(os.environ.get("WOWGOLD_PORT", DEFAULT_PORT)))
    p.add_argument("--host", default=os.environ.get("WOWGOLD_HOST"))
    p.add_argument("--server", action="store_true", help="server mode (behind a reverse proxy)")
    p.add_argument("--no-browser", action="store_true", help="don't open a browser window")
    p.add_argument("--background", action="store_true",
                   help="run silently (used by the 'collect prices in the background' switch)")
    args = p.parse_args(argv)
    if args.background:
        config.BACKGROUND = True
        args.no_browser = True
        _log_to_file()
    if args.server:
        config.MODE = "server"
    server_mode = config.MODE == "server"
    host = args.host or ("0.0.0.0" if server_mode else "127.0.0.1")

    if not server_mode and _already_running(args.port):
        if not config.BACKGROUND:
            print(f"WoW Gold Finder is already running at http://127.0.0.1:{args.port}")
            if not args.no_browser:
                webbrowser.open(f"http://127.0.0.1:{args.port}")
            return
        # background copy: wait for the open copy to close, then take over collecting
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} another copy is running; waiting for it to close")
        while _already_running(args.port):
            time.sleep(BG_WAIT_SECONDS)
            if not service.status()["enabled"]:
                print("background collection was switched off; exiting")
                return
    if not server_mode:
        service.repair()  # the app folder may have moved since the switch was turned on

    lock = InstanceLock(config.DATA_DIR / "wowgold.lock")
    while not lock.acquire():
        if not config.BACKGROUND:
            print("Another copy of WoW Gold Finder is already using this data folder.")
            if not args.no_browser:
                webbrowser.open(f"http://127.0.0.1:{args.port}")
            return
        time.sleep(BG_WAIT_SECONDS)  # background copy: wait for the other one to close
        if not service.status()["enabled"]:
            return
    Handler.app = App()
    Handler.app.restart_hook = _restart
    httpd = None
    ports = [args.port] if server_mode else range(args.port, args.port + 20)
    for port in ports:
        try:
            httpd = Server((host, port), Handler)
            break
        except OSError:
            continue
    if httpd is None:
        sys.exit(f"Port {args.port} is in use.")
    url = f"http://127.0.0.1:{httpd.server_address[1]}"
    print("=" * 64)
    if config.BACKGROUND:
        print(f"  {time.strftime('%Y-%m-%d %H:%M:%S')} WoW Gold Finder {VERSION} running in the background at {url}")
    elif server_mode:
        print(f"  WoW Gold Finder {VERSION} (server mode) listening on {host}:{httpd.server_address[1]}")
        print(f"  Users are identified by the {config.USER_HEADER} header from the reverse proxy.")
    else:
        print(f"  WoW Gold Finder {VERSION} is running at {url}")
        print("  Keep this window open while you use the app; close it to stop.")
    print(f"  Data folder: {config.DATA_DIR}")
    if config.REFRESH_MINUTES:
        print(f"  Checks for new auction data every {config.REFRESH_MINUTES:g} minutes.")
    else:
        print("  Automatic refresh is off (WOWGOLD_REFRESH_MINUTES=0).")
    print("=" * 64, flush=True)
    Handler.app.start_scheduler()
    if not server_mode and not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        httpd.server_close()
        time.sleep(0.1)

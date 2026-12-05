"""Shared prices: the past 7 days of auction house snapshots, on GitHub, read-only for every copy.

A GitHub Actions workflow in the app's repository (tools/collect_feed.py) downloads each new hourly
snapshot of the shared rulesets' auction houses from Blizzard's API and publishes it unchanged on the
release tagged `feed` (a prerelease, so the updater's "latest release" never sees it):

    ah-<region>-r<ruleset>-YYYYMMDDHH.tsv.xz   one hour's snapshots (every house, both feeds), 7 days
    base-<region>-r<ruleset>-YYYYMMDD.db.xz    the same days replayed into one database (a faster
                                               download for new installs), plus the game data
                                               Blizzard's API gives: recipes, quest rewards, items

GitHub never holds more than 7 days of market data.

A copy of the app:
  - on its first start (or after a week or more off) downloads the past 7 days: the base, then the
    newer hours;
  - at :13, :33 and :53 lists the files (one GitHub API call) and fills any hour of the past 7 days
    its own data lacks (PC off, no API key, a missed check). Every hour goes through the same
    auctions.ingest() its own checks use, in time order, so sales, daily candles and survival come out
    as if it had checked itself. Filling a hole in the past replays from the start of that day;
  - with no API key, gets every hour this way;
  - never uploads anything.
"""
import argparse
import calendar
import hashlib
import io
import json
import lzma
import os
import re
import shutil
import sqlite3
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import auctions, config, snapshot

REPO = "Floproast500/wowgold-finder"
TAG = "feed"
# the release listing; an empty value turns the shared prices off (the tests do that)
API = os.environ.get("WOWGOLD_FEED_API", f"https://api.github.com/repos/{REPO}/releases/tags/{TAG}")
if os.environ.get("WOWGOLD_TESTING") and "WOWGOLD_FEED_API" not in os.environ:
    API = ""  # a test that didn't say where: never the real GitHub
USER_AGENT = "wowgold-finder-feed"
LOCAL_HOSTS = ("127.0.0.1", "localhost")    # plain http only for these (tests)

KEEP_HOURS = 7 * 24        # hour files on GitHub: 7 days, never more
BASE_DAYS = 6              # base-...-D starts at D-6 00:00 UTC; made when the one before turns 7 days old
SLOTS = (13, 33, 53)       # minutes past the hour the app looks for new hours
STATIC_EVERY = 7 * 86400   # copies without a key take the game data from a newer base this often
MAX_HOUR_FILE = 64 * 1024 * 1024
MAX_BASE_FILE = 1024 * 1024 * 1024

# kv keys (local only: never in a snapshot or a base)
K_OFF = "shared:off"            # the Settings switch: True = don't use the shared prices
K_STATE = "shared:state"        # what the last check found (Settings and the not-live banner)
K_LISTING = "shared:listing"    # the last listing and its ETag
K_LACKS = "shared:lacks"        # hour files known to miss a house: {name: [updated, [[house, feed]]]}
K_STATIC = "shared:static"      # the base the game data last came from: {"day", "at"}

MAGIC = "WGF-AH 1"
TIME_LEFT = {"SHORT": "S", "MEDIUM": "M", "LONG": "L", "VERY_LONG": "V"}
TIME_LEFT_BACK = {v: k for k, v in TIME_LEFT.items()}
NAME_RE = re.compile(r"(ah|base)-([a-z]{2})-r(\d+)-(\d{10}|\d{8})\.(tsv|db)\.xz")
# what a base holds: the market (the same 7 days as the hour files) and the game data from Blizzard's
# API. Nothing personal, no settings, no keys.
MARKET_TABLES = ("snapshots", "price_history", "sales", "price_daily", "survival", "listings")
STATIC_TABLES = {"professions": ("id", "fetched_at"), "profession_sync": ("profession_id", "synced_at"),
                 "recipes": ("id", "fetched_at"), "items": ("id", "fetched_at"),
                 "quest_api": ("quest_id", "fetched_at")}
BASE_KV = ("listings_ts:%", "vanished:%", "quest_api_at")


class FeedError(Exception):
    pass


# ---- names --------------------------------------------------------------------------------

def hour_name(region, ruleset, hour):
    return f"ah-{region}-r{ruleset}-{time.strftime('%Y%m%d%H', time.gmtime(hour))}.tsv.xz"


def base_name(region, ruleset, day):
    return f"base-{region}-r{ruleset}-{time.strftime('%Y%m%d', time.gmtime(day))}.db.xz"


def parse(name):
    """'ah-us-r1-2026120523.tsv.xz' -> ('ah', 'us', 1, hour start); 'base-us-r1-20261205.db.xz' ->
    ('base', 'us', 1, day start); anything else -> None. Times are UTC."""
    m = NAME_RE.fullmatch(name or "")
    if not m:
        return None
    kind, region, ruleset, stamp, ext = m.groups()
    if (kind == "ah") != (ext == "tsv") or (kind == "ah") != (len(stamp) == 10):
        return None
    try:
        ts = calendar.timegm(time.strptime(stamp, "%Y%m%d%H" if kind == "ah" else "%Y%m%d"))
    except ValueError:
        return None
    return kind, region, int(ruleset), ts


# ---- one hour's snapshots, as published --------------------------------------------------

def section_order(s):
    """Replay order within an hour: houses in order, items before commodities (the order a copy of
    the app downloads them in itself), then time."""
    return s[0], auctions.FEEDS.index(s[1]) if s[1] in auctions.FEEDS else 9, s[2]


def encode_hour(region, ruleset, sections, preset=6):
    """[(house, feed, ts, parsed rows)] -> the published file (xz). Each row is one auction of the
    snapshot, in Blizzard's order: id (as the step from the row before), item id, the rest of the item
    key (bonus lists, pet species), quantity, unit price and time left. Lossless: decode_hour gives
    back exactly what auctions.parse_auctions gave."""
    sections = sorted(sections, key=section_order)
    toc = [{"house": int(h), "feed": f, "ts": int(ts), "rows": len(rows)} for h, f, ts, rows in sections]
    out = io.StringIO()
    out.write(f"{MAGIC}\t{region}\t{int(ruleset)}\n")
    out.write(json.dumps({"sections": toc}, separators=(",", ":")) + "\n")
    for _h, _f, _ts, rows in sections:
        prev = 0
        for aid, iid, key, qty, unit, tl in rows:
            sid = str(iid)
            ok = key.startswith(sid) and (len(key) == len(sid) or key[len(sid)] == ":")
            suffix = key[len(sid):] if ok else "=" + key
            tl = TIME_LEFT.get(tl, tl or "")
            if "\t" in tl or "\n" in tl:
                tl = ""
            out.write(f"{aid - prev}\t{iid}\t{suffix}\t{qty}\t{unit}\t{tl}\n")
            prev = aid
    return lzma.compress(out.getvalue().encode(), preset=preset)


def _head(text):
    lines = text.split("\n", 2)
    magic = lines[0].split("\t")
    if len(lines) < 2 or magic[0] != MAGIC or len(magic) != 3:
        raise FeedError("not a shared price file")
    try:
        toc = json.loads(lines[1]).get("sections")
        ruleset = int(magic[2])
    except (ValueError, AttributeError):
        raise FeedError("damaged shared price file") from None
    if not isinstance(toc, list) or not all(
            isinstance(s, dict) and isinstance(s.get("house"), int) and s.get("feed") in auctions.FEEDS
            and isinstance(s.get("ts"), int) and isinstance(s.get("rows"), int) and s["rows"] >= 0 for s in toc):
        raise FeedError("damaged shared price file")
    return magic[1], ruleset, toc, (lines[2] if len(lines) > 2 else "")


def read_toc(data):
    """What an hour file holds, without unpacking all of it: (region, ruleset, [{house, feed, ts, rows}])."""
    dec, buf, pos = lzma.LZMADecompressor(), b"", 0
    while buf.count(b"\n") < 2 and not dec.eof:
        if dec.needs_input:
            if pos >= len(data):
                break
            chunk, pos = data[pos:pos + 65536], pos + 65536
        else:
            chunk = b""
        buf += dec.decompress(chunk, max_length=1 << 20)
    region, ruleset, toc, _rest = _head(buf.decode("utf-8", "replace"))
    return region, ruleset, toc


def decode_hour(data):
    """The published file -> (region, ruleset, [(house, feed, ts, parsed rows)])."""
    try:
        text = lzma.decompress(data).decode()
    except (lzma.LZMAError, UnicodeDecodeError):
        raise FeedError("damaged shared price file") from None
    region, ruleset, toc, rest = _head(text)
    lines = rest.split("\n")
    i, sections = 0, []
    try:
        for s in toc:
            n = s["rows"]
            if i + n > len(lines):
                raise FeedError("damaged shared price file (cut short)")
            rows, prev = [], 0
            for line in lines[i:i + n]:
                d, iid, suffix, qty, unit, tl = line.split("\t")
                aid = prev + int(d)
                prev = aid
                key = suffix[1:] if suffix.startswith("=") else iid + suffix
                rows.append((aid, int(iid), key, int(qty), int(unit), TIME_LEFT_BACK.get(tl, tl)))
            sections.append((s["house"], s["feed"], s["ts"], rows))
            i += n
    except ValueError:
        raise FeedError("damaged shared price file") from None
    return region, ruleset, sections


# ---- GitHub: one listing call, then plain downloads -----------------------------------------

def _check_url(url):
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" and not (u.scheme == "http" and u.hostname in LOCAL_HOSTS):
        raise FeedError(f"refusing an insecure address: {url}")


def _open(url, headers=None, timeout=60):
    _check_url(url)
    r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})}),
                               timeout=timeout)
    try:
        _check_url(r.geturl())
    except FeedError:
        r.close()
        raise
    return r


def list_files(db, api=None, now=None):
    """The feed's files [{name, size, updated, url, sha256}], from one unauthenticated GitHub API call.
    With the ETag an unchanged listing is cheap (GitHub doesn't count it against the 60-an-hour
    limit; db None: no ETag kept). Empty when the feed has no release yet."""
    api = API if api is None else api
    if not api:
        raise FeedError("the shared prices are off")
    last = (db.kv_get(K_LISTING) if db else None) or {}
    headers = {"Accept": "application/vnd.github+json"}
    if last.get("etag") and last.get("api") == api:
        headers["If-None-Match"] = last["etag"]
    try:
        with _open(api, headers, timeout=30) as r:
            rel = json.loads(r.read(8_000_000))
            etag = r.headers.get("ETag")
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 304:
            return last.get("assets") or []
        if e.code == 404:
            if db:
                db.kv_set(K_LISTING, {"api": api, "assets": [], "at": int(now or time.time())})
            return []
        raise FeedError(f"GitHub answered {e.code}") from None
    except (urllib.error.URLError, OSError) as e:
        raise FeedError(f"couldn't reach GitHub ({getattr(e, 'reason', e)})") from None
    except ValueError:
        raise FeedError("GitHub sent something that isn't a release") from None
    assets = []
    for a in rel.get("assets") or []:
        if not isinstance(a, dict) or not parse(a.get("name")) or not a.get("browser_download_url"):
            continue
        digest = a.get("digest") or ""
        assets.append({"name": a["name"], "size": int(a.get("size") or 0), "updated": a.get("updated_at") or "",
                       "url": a["browser_download_url"],
                       "sha256": digest[7:].lower() if digest.startswith("sha256:") else None})
    if db:
        db.kv_set(K_LISTING, {"api": api, "etag": etag, "assets": assets, "at": int(now or time.time())})
    return assets


def download(asset, dest, limit):
    """Download one file, checking its size and (when GitHub lists it) its sha256."""
    h, n = hashlib.sha256(), 0
    try:
        with _open(asset["url"], {"Accept": "application/octet-stream"}, timeout=120) as r, open(dest, "wb") as f:
            for chunk in iter(lambda: r.read(1 << 20), b""):
                n += len(chunk)
                if n > limit:
                    raise FeedError(f"{asset['name']} is larger than expected")
                h.update(chunk)
                f.write(chunk)
    except urllib.error.HTTPError as e:
        e.close()
        raise FeedError(f"GitHub answered {e.code} for {asset['name']}") from None
    except (urllib.error.URLError, OSError) as e:
        raise FeedError(f"couldn't download {asset['name']} ({getattr(e, 'reason', e)})") from None
    if asset.get("size") and n != asset["size"]:
        raise FeedError(f"{asset['name']} came incomplete")
    if asset.get("sha256") and h.hexdigest() != asset["sha256"]:
        raise FeedError(f"{asset['name']} is damaged (checksum)")
    return Path(dest)


# ---- the switch, the schedule and the status -------------------------------------------------

def enabled(db):
    return bool(API) and not db.kv_get(K_OFF)


def set_enabled(db, on):
    db.kv_set(K_OFF, not on)


def next_slot(now=None):
    """The next :13, :33 or :53 (UTC minutes: the same everywhere but a few half-hour time zones)."""
    now = int(now or time.time())
    hour = now - now % 3600
    return min(t for t in (hour + k * 3600 + m * 60 for k in (0, 1) for m in SLOTS) if t > now)


def status(db, profile=None, now=None):
    """For Settings and the banner: on or off, whether it covers your ruleset, its newest hour."""
    st = db.kv_get(K_STATE) or {}
    on = enabled(db)
    out = {"on": on, "available": bool(API), "checked_at": st.get("at"), "ok_at": st.get("ok_at"),
           "error": st.get("error") if st.get("error") and st.get("error_at", 0) >= st.get("ok_at", 0) else None,
           "next_at": next_slot(now) if on else None, "covers": st.get("covers") or [],
           "newest": None, "covered": None, "filled": st.get("filled"), "waiting": st.get("waiting")}
    if profile:
        group = [profile["region"], profile["ruleset"]]
        out["covered"] = (group in out["covers"]) if st.get("ok_at") else None
        out["newest"] = (st.get("newest") or {}).get(f"{group[0]}:{group[1]}")
    return out


def _state(db, **kw):
    st = db.kv_get(K_STATE) or {}
    st.update(kw)
    db.kv_set(K_STATE, st)
    return st


# ---- filling your data from the feed --------------------------------------------------------

def _groups(assets):
    """{(region, ruleset): {"hours": {hour: asset}, "bases": {day: asset}}}"""
    out = {}
    for a in assets:
        kind, region, ruleset, ts = parse(a["name"])
        g = out.setdefault((region, ruleset), {"hours": {}, "bases": {}})
        g["hours" if kind == "ah" else "bases"][ts] = a
    return out


def _newest(db, region, house, feed):
    return db.scalar("SELECT MAX(ts) FROM snapshots WHERE region=? AND house_id=? AND feed=?", (region, house, feed))


def _local(db, region, chain, since):
    """(newest snapshot of this house and feed, the hours since `since` it has one in)."""
    hours = {r[0] - r[0] % 3600 for r in db.rows("SELECT ts FROM snapshots WHERE region=? AND house_id=? AND feed=? "
                                                  "AND ts>=?", (region, chain[0], chain[1], since))}
    return _newest(db, region, *chain), hours


class _Files:
    """The hour files one check needs: each downloaded at most once, into a scratch folder."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.paths = {}
        self.bytes = 0

    def get(self, asset, limit=MAX_HOUR_FILE):
        name = asset["name"]
        if name not in self.paths:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = download(asset, self.folder / name, limit)
            self.bytes += path.stat().st_size
            self.paths[name] = path
        return self.paths[name]

    def toc(self, asset):
        return read_toc(self.get(asset).read_bytes())[2]

    def sections(self, asset):
        region, ruleset, sections = decode_hour(self.get(asset).read_bytes())
        p = parse(asset["name"])
        if (region, ruleset) != (p[1], p[2]):
            raise FeedError(f"{asset['name']} holds another ruleset's prices")
        return sorted(sections, key=section_order)

    def forget(self, asset):
        path = self.paths.pop(asset["name"], None)
        if path:
            Path(path).unlink(missing_ok=True)

    def close(self):
        shutil.rmtree(self.folder, ignore_errors=True)


def every_house(groups):
    """{region: {(ruleset, house)}} for every (region, ruleset) in `groups`: what a new install with
    no character yet takes (its first profile then defaults to them)."""
    out = {}
    for region, rs in groups:
        if rs in config.HOUSES:
            out.setdefault(region, set()).update((rs, h) for h in config.HOUSES[rs].values())
    return out


def sync(db, tracked, keep=(), has_key=False, now=None, progress=None, api=None, bundled=None, folder=None):
    """Fill this copy's data from the shared prices. tracked: {region: {(ruleset, house)}}, or None
    for everything they have (a new install). -> snapshots added. Never raises: problems are kept for
    the status, and the next check retries."""
    now = int(now or time.time())
    say = progress or (lambda msg: None)
    _state(db, at=now)
    try:
        assets = list_files(db, api=api, now=now)
    except FeedError as e:
        _state(db, error=str(e), error_at=now)
        try:
            return _offline_fallback(db, tracked, keep, bundled, say)
        except Exception:  # noqa: BLE001 - a damaged bundled copy: the next check tries GitHub again
            traceback.print_exc()
            return 0
    groups = _groups(assets)
    if tracked is None:
        tracked = every_house(groups)
    st = _state(db, ok_at=now, error=None, covers=[list(g) for g in sorted(groups)])
    newest = dict(st.get("newest") or {})
    added, waiting = 0, None
    files = _Files(folder or Path(config.DATA_DIR) / "feed-download")
    try:
        for region, houses in sorted(tracked.items()):
            by_rs = {}
            for rs, hid in houses:
                by_rs.setdefault(rs, set()).add(hid)
            for rs, hids in sorted(by_rs.items()):
                g = groups.get((region, rs))
                if not g or not g["hours"]:
                    continue
                n, wait = _fill(db, region, sorted(hids), g, files, keep, has_key, now, say)
                added += n
                waiting = waiting or wait
                top = max(g["hours"])
                ts = db.scalar(f"SELECT MAX(ts) FROM snapshots WHERE region=? AND house_id IN ({','.join('?' * len(hids))}) "
                               "AND ts>=? AND ts<?", (region, *sorted(hids), top, top + 3600))
                newest[f"{region}:{rs}"] = ts or top
        _state(db, newest=newest, waiting=waiting,
               **({"filled": {"at": now, "snapshots": added, "mb": round(files.bytes / 1e6, 1)}} if added else {}))
    except Exception as e:  # noqa: BLE001 - shown in Settings; the next check tries again
        traceback.print_exc()
        _state(db, error=str(e) or type(e).__name__, error_at=now)
    finally:
        files.close()
    if added:
        auctions.apply_own_buys(db)
    return added


def _fill(db, region, houses, g, files, keep, has_key, now, say):
    """Fill one ruleset's houses. -> (snapshots added, what it waits for or None)."""
    hours = g["hours"]
    lo = min(hours)
    full_day = lo if lo % 86400 == 0 else lo - lo % 86400 + 86400
    lacks = {k: v for k, v in (db.kv_get(K_LACKS) or {}).items()
             if any(a["name"] == k and a["updated"] == v[0] for a in hours.values())}
    added, waiting = 0, None

    # houses with nothing from the past 7 days (a new install, a week or more off): the base first
    fresh = [h for h in houses if all((_newest(db, region, h, f) or 0) < lo for f in auctions.FEEDS)]
    base_day = max(g["bases"]) if g["bases"] else None
    st_static = db.kv_get(K_STATIC) or {}
    static_due = (not has_key and base_day is not None and base_day > st_static.get("day", 0)
                  and st_static.get("at", 0) <= now - STATIC_EVERY)
    if fresh and base_day is None:
        waiting = "the daily file"   # made once a day: the next check takes it
        houses = [h for h in houses if h not in fresh]
    elif fresh or static_due:
        say("Shared prices: downloading the past 7 days")
        asset = g["bases"][base_day]
        packed = files.get(asset, limit=MAX_BASE_FILE)
        raw = packed.with_name(packed.name[:-3])
        try:
            _unxz(packed, raw)
            files.forget(asset)
            if fresh:
                added += _prefix(db, region, fresh, raw, hours, lo, files, keep, say)
                added += merge_base(db, raw, region, fresh)
            merge_static(db, raw)
            db.kv_set(K_STATIC, {"day": base_day, "at": now})
        finally:
            raw.unlink(missing_ok=True)
    chains = [(h, f) for h in houses for f in auctions.FEEDS]
    if not chains:
        return added, waiting
    local = {c: _local(db, region, c, lo) for c in chains}

    def lacking(hour, chain):
        v = lacks.get(hours[hour]["name"])
        return bool(v and list(chain) in v[1])

    # holes: hours of the past 7 days you lack, older than your newest
    holes = sorted({hr for c, (newest, have) in local.items() if newest for hr in hours
                    if full_day <= hr < newest - newest % 3600 and hr not in have and not lacking(hr, c)})
    if holes:
        n, why = _rebuild(db, region, houses, chains, holes, hours, local, files, lacks, keep, say)
        added += n
        waiting = waiting or why
        if n:
            local = {c: _local(db, region, c, lo) for c in chains}
    # hours newer than yours: replayed in order
    last = {c: local[c][0] or 0 for c in chains}
    todo = [hr for hr in sorted(hours) if any(last[c] < hr and not lacking(hr, c) for c in chains)]
    for i, hr in enumerate(todo):
        say(f"Shared prices: hour {i + 1} of {len(todo)}")
        got = set()
        for house, feed, ts, rows in files.sections(hours[hr]):
            c = (house, feed)
            got.add(c)
            if c in last and ts > last[c]:
                auctions.ingest(db, region, house, feed, ts, rows, keep)
                last[c] = ts
                added += 1
        missing = [list(c) for c in chains if c not in got]
        if missing:
            lacks[hours[hr]["name"]] = [hours[hr]["updated"], missing]
        files.forget(hours[hr])
    db.kv_set(K_LACKS, lacks)
    return added, waiting


def _unxz(src, dest):
    dec = lzma.LZMADecompressor()
    try:
        with open(src, "rb") as f, open(dest, "wb") as out:
            for block in iter(lambda: f.read(4 << 20), b""):
                out.write(dec.decompress(block))
    except lzma.LZMAError:
        raise FeedError(f"{Path(src).name} is damaged") from None
    if not dec.eof:
        raise FeedError(f"{Path(src).name} came incomplete")


def _prefix(db, region, fresh, raw, hours, lo, files, keep, say):
    """A house new to this copy: the hours of the past 7 days from before the base starts, so it gets
    all 7 days."""
    con = sqlite3.connect(str(raw))
    try:
        start = {(h, f): ts for h, f, ts in con.execute(
            "SELECT house_id, feed, MIN(ts) FROM snapshots WHERE region=? GROUP BY 1, 2", (region,))}
    finally:
        con.close()
    first = min((start[(h, f)] for h in fresh for f in auctions.FEEDS if (h, f) in start), default=None)
    if first is None:
        return 0
    added = 0
    last = {(h, f): _newest(db, region, h, f) or 0 for h in fresh for f in auctions.FEEDS}
    todo = [hr for hr in sorted(hours) if lo <= hr < first - first % 3600 + 3600]
    for i, hr in enumerate(todo):
        say(f"Shared prices: early hour {i + 1} of {len(todo)}")
        for house, feed, ts, rows in files.sections(hours[hr]):
            c = (house, feed)
            if c in last and ts > last[c] and ts < start.get(c, 0):
                auctions.ingest(db, region, house, feed, ts, rows, keep)
                last[c] = ts
                added += 1
        files.forget(hours[hr])
    return added


def _rebuild(db, region, houses, chains, holes, hours, local, files, lacks, keep, say):
    """Fill holes in the past. From the start of the first hole's day (a day earlier when the hole
    starts at midnight, so the first replayed hour is one you had), drop what was worked out from each
    hour, then replay every hour from there in order. Your own hours the feed lacks keep their prices.
    -> (snapshots added, None) or (0, what it waits for)."""
    h0 = holes[0]
    start = h0 - h0 % 86400
    if h0 == start and start - 86400 >= min(hours):
        start -= 86400
    prime = start - 3600
    span = [hr for hr in sorted(hours) if hr >= prime]
    say("Shared prices: checking which hours fill your gaps")
    have = {}  # (house, feed) -> {ts} the feed has from `prime` on
    for hr in span:
        for s in files.toc(hours[hr]):
            have.setdefault((s["house"], s["feed"]), set()).add(s["ts"])

    def in_feed(c, hr):
        return any(hr <= t < hr + 3600 for t in have.get(c, ()))

    fillable = False
    for hr in holes:
        missing = [list(c) for c in chains if hr not in local[c][1] and not in_feed(c, hr)]
        if missing:
            lacks[hours[hr]["name"]] = [hours[hr]["updated"], missing]
        fillable = fillable or any(hr not in local[c][1] and in_feed(c, hr) for c in chains)
    if not fillable:
        return 0, None
    for c in chains:  # your newest hour must be in the feed too, or the replay would stop short of it
        newest = local[c][0]
        if newest and newest >= start and newest not in have.get(c, ()):
            return 0, "the feed's newest hour"
    hl = ",".join("?" * len(houses))
    kept = [tuple(r) for r in db.q(
        f"SELECT region, house_id, feed, ts, fetched_at, n_auctions FROM snapshots WHERE region=? AND house_id IN ({hl}) "
        "AND ts>=?", (region, *houses, start)) if r["ts"] not in have.get((r["house_id"], r["feed"]), ())]
    kept_hist = [tuple(x) for _r, h, _f, ts, _a, _n in kept
                 for x in db.q("SELECT * FROM price_history WHERE region=? AND house_id=? AND ts=?", (region, h, ts))]
    primed = {}
    if prime in hours:
        primed = {(h, f): (ts, rows) for h, f, ts, rows in files.sections(hours[prime])}
        files.forget(hours[prime])
    with db.tx():
        for t in ("snapshots", "price_history", "sales"):
            db.x(f"DELETE FROM {t} WHERE region=? AND house_id IN ({hl}) AND ts>=?", (region, *houses, start))
        for t in ("price_daily", "survival"):
            db.x(f"DELETE FROM {t} WHERE region=? AND house_id IN ({hl}) AND day>=?", (region, *houses, start))
        db.x(f"UPDATE own_buys SET applied=0 WHERE region=? AND house_id IN ({hl}) AND ts>=?", (region, *houses, start))
        for house, feed in chains:
            sec = primed.get((house, feed))
            db.x("DELETE FROM kv WHERE key=?", (f"vanished:{region}:{house}:{feed}",))
            if sec and _newest(db, region, house, feed) == sec[0]:
                db.x("DELETE FROM listings WHERE region=? AND house_id=? AND feed=?", (region, house, feed))
                db.many("INSERT INTO listings VALUES (?,?,?,?,?,?,?,?,?)",
                        [(region, house, feed, a, i, k, q, p, t) for a, i, k, q, p, t in sec[1]])
                db.kv_set(auctions.listings_key(region, house, feed), sec[0])
            else:  # nothing to compare the first replayed hour with: it starts fresh
                db.kv_set(auctions.listings_key(region, house, feed), -1)
    # your own hours' daily candles go back in at their place in the day (the hour after them may
    # change the close); their snapshot rows only after the replay, so the next hour's sales are still
    # counted against the hour before
    kept_daily = {}
    for r, h, k, ts, mn, mv, qty, _n in kept_hist:
        kept_daily.setdefault(ts - ts % 3600, []).append((r, h, k, ts - ts % 86400, mv, mv, mv, mv, mn, qty, 1, 0))
    added = 0
    last = {c: 0 for c in chains}
    todo = [hr for hr in span if hr >= start]
    for i, hr in enumerate(todo):
        say(f"Shared prices: filling hour {i + 1} of {len(todo)}")
        for house, feed, ts, rows in files.sections(hours[hr]):
            if (house, feed) in last and ts > last[(house, feed)]:
                auctions.ingest(db, region, house, feed, ts, rows, keep)
                last[(house, feed)] = ts
                added += 1
        files.forget(hours[hr])
        if hr in kept_daily:
            with db.tx():
                db.many(auctions.DAILY_UPSERT, kept_daily.pop(hr))
    if kept:  # (their sales are counted in the next hour's)
        with db.tx():
            for rows in kept_daily.values():
                db.many(auctions.DAILY_UPSERT, rows)
            db.many("INSERT OR IGNORE INTO snapshots VALUES (?,?,?,?,?,?,0)", kept)
            db.many("INSERT OR IGNORE INTO price_history VALUES (?,?,?,?,?,?,?,?)", kept_hist)
    return added, None


# ---- the base: a new install's past 7 days, and the game data -------------------------------

def _cols(con, schema, table):
    return [r[1] for r in con.execute(f"PRAGMA {schema}.table_info({table})")]


def _copy(con, table, where="", params=(), verb="INSERT OR IGNORE"):
    """Copy rows of the attached base's `table` (aliased b) into the main database, shared columns only."""
    mine = set(_cols(con, "main", table))
    cols = [c for c in _cols(con, "base", table) if c in mine]
    if not cols:
        return 0
    return con.execute(f"{verb} INTO main.{table} ({','.join(cols)}) SELECT {','.join('b.' + c for c in cols)} "
                       f"FROM base.{table} AS b {where}", params).rowcount


def _with_base(db, path, fn):
    """Run fn(connection) in one write transaction with the base attached."""
    with db.lock:
        con = db.conn
        con.execute("ATTACH DATABASE ? AS base", (str(path),))
        try:
            con.execute("BEGIN IMMEDIATE")
            try:
                out = fn(con)
            except BaseException:
                con.execute("ROLLBACK")
                raise
            con.execute("COMMIT")
            return out
        finally:
            con.execute("DETACH DATABASE base")


def merge_base(db, path, region, houses):
    """Market rows from a base, for houses with nothing recent here: only snapshots newer than the
    newest you have (never in between your own), with their sales; daily candles and survival for the
    days after it; and the base's current listings, with the lots that go with them. -> snapshots added."""
    def run(con):
        added = 0
        for house in houses:
            newest = {f: _newest(db, region, house, f) or 0 for f in auctions.FEEDS}
            got = {}
            for f in auctions.FEEDS:
                args = (region, house, f, newest[f])
                added += max(0, _copy(con, "snapshots", "WHERE region=? AND house_id=? AND feed=? AND ts>?", args, "INSERT"))
                _copy(con, "sales", "WHERE region=? AND house_id=? AND feed=? AND ts>?", args, "INSERT")
                got[f] = con.execute("SELECT MAX(ts) FROM base.snapshots WHERE region=? AND house_id=? AND feed=?",
                                     (region, house, f)).fetchone()[0]
            _copy(con, "price_history", "WHERE region=? AND house_id=? AND ts>?", (region, house, min(newest.values())))
            day = max(newest.values())
            day = day - day % 86400 + 86400 if day else 0
            for t in ("price_daily", "survival"):
                _copy(con, t, "WHERE region=? AND house_id=? AND day>=?", (region, house, day))
            for f in auctions.FEEDS:
                if not got[f] or got[f] <= newest[f]:
                    continue
                con.execute("DELETE FROM main.listings WHERE region=? AND house_id=? AND feed=?", (region, house, f))
                _copy(con, "listings", "WHERE region=? AND house_id=? AND feed=?", (region, house, f), "INSERT")
                for key in (auctions.listings_key(region, house, f), f"vanished:{region}:{house}:{f}"):
                    con.execute("DELETE FROM main.kv WHERE key=?", (key,))
                    _copy(con, "kv", "WHERE key=?", (key,))
        return added
    return _with_base(db, path, run)


def merge_static(db, path):
    """The game data in a base (every profession's recipes, quest rewards, items with vendor prices):
    rows you don't have, and rows newer than yours. Your own fresher downloads win, and an item the
    base only knows as "missing" never replaces one you have. -> rows taken."""
    def run(con):
        changed = 0
        for table, (key, stamp) in STATIC_TABLES.items():
            if not _cols(con, "base", table):
                continue
            skip = f"COALESCE(m.{stamp}, 0) >= COALESCE(b.{stamp}, 0)"
            if table == "items":
                skip += " OR b.source = 'missing'"
            changed += max(0, _copy(con, table, f"WHERE NOT EXISTS (SELECT 1 FROM main.{table} m WHERE m.{key} = "
                                                f"b.{key} AND ({skip}))", (), "INSERT OR REPLACE"))
        if changed:
            con.execute("INSERT OR REPLACE INTO main.kv(key, value) VALUES ('quest_api_at', ?)",
                        (json.dumps(int(time.time())),))
        return changed
    return _with_base(db, path, run)


def bundled_bases(folder=None):
    """Bases that came with a package (the offline fallback): {(region, ruleset): newest path}."""
    env = os.environ.get("WOWGOLD_FEED_BUNDLE")
    if folder is None and env == "":
        return {}  # switched off (tests)
    folder = Path(folder or env or config.ROOT / "snapshot" / "feed")
    out = {}
    for p in sorted(folder.glob("base-*.db.xz")) if folder.is_dir() else ():
        n = parse(p.name)
        if n and n[0] == "base":
            out[(n[1], n[2])] = p
    return out


def _offline_fallback(db, tracked, keep, bundled, say):
    """GitHub can't be reached: a new install still gets the copy of the base that came with the
    package (dated history: never shown as live). -> snapshots added."""
    if bundled is False:
        return 0
    bases = bundled_bases(bundled)
    if tracked is None:
        tracked = every_house(bases)
    if not bases:
        return _legacy_snapshot(db, say)
    added = 0
    for region, houses in sorted(tracked.items()):
        for rs in sorted({rs for rs, _h in houses}):
            path = bases.get((region, rs))
            if not path:
                continue
            fresh = [h for r, h in sorted(houses) if r == rs and not db.scalar(
                "SELECT 1 FROM snapshots WHERE region=? AND house_id=? AND ts>=? LIMIT 1",
                (region, h, parse(path.name)[3] - BASE_DAYS * 86400))]
            static = not (db.kv_get(K_STATIC) or {}).get("day")
            if not fresh and not static:
                continue
            say("Shared prices: unpacking the copy that came with the app")
            tmp = Path(tempfile.mkdtemp(prefix="wowgold-feed-"))
            try:
                raw = tmp / "base.db"
                _unxz(path, raw)
                before = db.scalar("SELECT COUNT(*) FROM snapshots", default=0)
                if fresh:
                    merge_base(db, raw, region, fresh)
                added += db.scalar("SELECT COUNT(*) FROM snapshots", default=0) - before
                if static:
                    merge_static(db, raw)
                    db.kv_set(K_STATIC, {"day": parse(path.name)[3], "at": 0})
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    return added


def _legacy_snapshot(db, say):
    """No GitHub and no bundled base (a git checkout offline on its first start): the older price
    history in snapshot/, copied into this database's empty tables. -> snapshots added."""
    if db.scalar("SELECT 1 FROM snapshots LIMIT 1"):
        return 0
    if os.environ.get("WOWGOLD_TESTING") and not os.environ.get("WOWGOLD_SNAPSHOT_DIR"):
        return 0  # tests only use a snapshot they point to themselves
    tmp = Path(tempfile.mkdtemp(prefix="wowgold-feed-"))
    try:
        path = tmp / "wowgold.db"
        if not snapshot.restore_if_missing(path, os.environ.get("WOWGOLD_SNAPSHOT_DIR") or None, log=say):
            return 0

        def run(con):
            for (t,) in con.execute("SELECT name FROM base.sqlite_master WHERE type='table'").fetchall():
                if t.startswith("sqlite_") or not _cols(con, "main", t):
                    continue
                if t == "kv":
                    _copy(con, "kv")  # your own keys win
                elif not con.execute(f"SELECT 1 FROM main.{t} LIMIT 1").fetchone():
                    _copy(con, t, verb="INSERT")
        _with_base(db, path, run)
        return db.scalar("SELECT COUNT(*) FROM snapshots", default=0)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    """The installer, on a new install: fill the empty database with the past 7 days now, so the app
    has prices on its first start (it fetches them itself when this can't)."""
    ap = argparse.ArgumentParser(description="Download the past 7 days of shared prices into a new install")
    ap.parse_args(argv)
    if not API:
        return 0
    from .db import DB
    if config.DB_PATH.exists():
        db = DB(config.DB_PATH)
        if db.scalar("SELECT 1 FROM snapshots LIMIT 1"):
            print("Prices are already there.")
            return 0
    else:
        db = DB(config.DB_PATH)
    last = [""]

    def say(msg):
        if msg != last[0]:
            last[0] = msg
            print(msg, flush=True)
    added = sync(db, None, has_key=all(config.credentials()), progress=say, bundled=False)
    st = status(db)
    if not added:
        print(f"Couldn't download the shared prices ({st.get('error') or 'nothing there yet'}): the app gets them when it starts.")
        return 1
    print(f"Prices downloaded: {added} snapshots.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

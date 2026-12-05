"""Your play sessions and your auctions, from the in-game addon (build plan K).

Sessions (K1): the addon keeps your last 30 sessions per character (gold by where it came from,
XP, time played, time AFK). They come in with the rest of its saved data, and the Plan's track
record shows the last week's gold and XP an hour against the Plan's own estimate.

Your auctions (K2): the addon logs every post with the auction house's ID for it. After each hourly
snapshot the app looks for those IDs in the newest listings: still listed with cheaper units ahead
of yours is undercut; gone before it ends is sold or cancelled (the addon's log says which once it
comes in). Both raise an alert: the app's bell, phones and the addon's inbox.
"""
import json
import time

from . import config

RECORD_DAYS = 7          # the track record: sessions of the last week
SESSIONS_KEEP = 200      # sessions kept per profile
SOURCES = ("loot", "quest", "vendor", "sales", "ah", "train", "flight", "other", "transfer")
POSTS_KEEP = 300         # entries read from the addon's post log
FRESH = 600              # a snapshot taken this soon after a post may not have it yet
ENDED_SLACK = 1800       # gone within this of its end: it ran out (or sold at the last minute)
KEEP_DAYS = 7            # finished auctions are kept this long


def _int(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _list(v):
    """A Lua array from the saved data (a list, or a table with number keys)."""
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        return [v[k] for k in sorted(k for k in v if isinstance(k, int))]
    return []


# ---- sessions (K1) ----------------------------------------------------------------------------

def import_sessions(db, user, chars):
    """The addon's sessions for every character in its saved data. Returns how many were read."""
    rows = []
    for key, c in (chars or {}).items():
        if not isinstance(c, dict):
            continue
        done = [(s, 0) for s in _list(c.get("sessions")) if isinstance(s, dict)]
        cur = c.get("session")
        for s, is_open in done + ([(cur, 1)] if isinstance(cur, dict) else []):
            start = _int(s.get("start"))
            if not start:
                continue
            by = {k: int(v) for k, v in (s.get("by") or {}).items() if k in SOURCES and _int(v) is not None} \
                if isinstance(s.get("by"), dict) else {}
            stop = _int(s.get("stop")) or _int(s.get("ended")) or _int(s.get("last")) or start
            rows.append((user, str(key)[:80], start, stop, max(0, _int(s.get("active")) or 0), max(0, _int(s.get("afk")) or 0),
                         _int(s.get("gold")) or 0, max(0, _int(s.get("xp")) or 0), _int(s.get("bags")) or 0,
                         _int(s.get("level0")), _int(s.get("level")), json.dumps(by, sort_keys=True), is_open))
    if rows:
        db.x("UPDATE sessions SET open=0 WHERE user=?", (user,))
        db.many("INSERT OR REPLACE INTO sessions(user, char, start, stop, active, afk, gold, xp, bags, level0, level, "
                "sources, open) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        db.x("DELETE FROM sessions WHERE user=? AND start NOT IN (SELECT start FROM sessions WHERE user=? "
             "ORDER BY start DESC LIMIT ?)", (user, user, SESSIONS_KEEP))
    return len(rows)


def recent(db, user, now=None, days=RECORD_DAYS):
    """The last week's sessions: how many, minutes played, gold and XP (and an hour), the newest
    first in `sessions`. None before 5 minutes of play (the addon's line says the same)."""
    now = now or int(time.time())
    rows = db.q("SELECT start, stop, active, gold, xp, sources FROM sessions WHERE user=? AND stop>=? ORDER BY start DESC",
                (user, now - days * 86400))
    secs = sum(r[2] or 0 for r in rows)
    if secs < 300:
        return None
    gold, xp = sum(r[3] or 0 for r in rows), sum(r[4] or 0 for r in rows)
    return {"n": len(rows), "days": days, "minutes": round(secs / 60, 1), "gold": gold, "xp": xp,
            "gold_h": round(gold * 3600 / secs), "xp_h": round(xp * 3600 / secs),
            "sessions": [{"start": r[0], "minutes": round((r[2] or 0) / 60, 1), "gold": r[3] or 0, "xp": r[4] or 0,
                          "sources": json.loads(r[5] or "{}")} for r in rows[:10]]}


# ---- your auctions (K2) ------------------------------------------------------------------------

def import_posts(db, user, p, saved):
    """The addon's post log into my_auctions. With the undercut watch switched off in game, the
    auctions still open are dropped (no more alerts). Returns how many were read."""
    off = ((saved.get("settings") or {}).get("off") or {}) if isinstance(saved.get("settings"), dict) else {}
    if isinstance(off, dict) and off.get("undercut"):
        db.x("DELETE FROM my_auctions WHERE user=? AND status IN ('new','listed','undercut')", (user,))
        return 0
    chars = saved.get("chars") if isinstance(saved.get("chars"), dict) else {}
    rows = []
    for e in _list(saved.get("posts"))[-POSTS_KEEP:]:
        if not isinstance(e, dict):
            continue
        aid, item, qty, price = _int(e.get("id")), _int(e.get("item")), _int(e.get("qty")), _int(e.get("price"))
        if not aid or not item or not qty or qty <= 0 or not price or price <= 0:
            continue
        # the house it went up at: the posting character's faction's (or Blackwater)
        faction = str(e.get("faction") or (chars.get(e.get("char")) or {}).get("faction") or "").lower()
        prof = dict(p, faction=faction) if faction in ("horde", "alliance") else p
        house = config.houses_for(prof)["blackwater" if e.get("house") == "blackwater" else "home"]
        done = "sold" if e.get("sold") else "cancelled" if e.get("cancelled") else None
        rows.append((user, aid, str(e.get("char") or "")[:80], p["region"], house, item, qty, price,
                     _int(e.get("ts")) or int(time.time()), _int(e.get("ends")) or 0, done))
    if rows:
        db.many("INSERT INTO my_auctions(user, auction_id, char, region, house_id, item_id, qty, price, posted, ends, status) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,COALESCE(?, 'new')) ON CONFLICT(user, auction_id) DO UPDATE SET "
                "qty=excluded.qty, price=excluded.price, ends=excluded.ends, status=CASE WHEN excluded.status IN "
                "('sold','cancelled') THEN excluded.status ELSE my_auctions.status END", rows)
    db.x("DELETE FROM my_auctions WHERE user=? AND ends<?", (user, int(time.time()) - KEEP_DAYS * 86400))
    return len(rows)


def _name(db, item):
    return (db.scalar("SELECT name FROM items WHERE id=?", (item,))
            or db.scalar("SELECT name FROM client_items WHERE id=?", (item,)) or f"item {item}")


def _fmt(c):
    """1.25g, 4s 99c, 35c: exact below a gold (an undercut is often a copper)."""
    c = int(c or 0)
    if c >= 10000:
        return f"{c / 10000:.2f}g"
    if c >= 100:
        return f"{c // 100}s {c % 100}c" if c % 100 else f"{c // 100}s"
    return f"{c}c"


def _snapshot(db, region, house):
    """When the house's listings were last read in full: the older of its feeds' newest snapshots."""
    return db.scalar("SELECT MIN(t) FROM (SELECT MAX(ts) AS t FROM snapshots WHERE region=? AND house_id=? GROUP BY feed)",
                     (region, house))


def check_auctions(db, user, now=None):
    """Look for the user's open auctions in the newest listings; update them and raise alerts.
    Returns the alert texts raised."""
    now = now or int(time.time())
    houses = {}
    for r in db.q("SELECT auction_id, region, house_id, item_id, qty, price, posted, ends, status, api_id FROM my_auctions "
                  "WHERE user=? AND status IN ('new','listed','undercut')", (user,)):
        houses.setdefault((r[1], r[2]), []).append(r)
    id_key = f"my_auctions_ids:{user}"
    id_hits = db.kv_get(id_key) or 0  # times an auction was found by its own ID (0: look for a twin)
    alerts, news = [], {}  # news: what changed, per item: {(kind, house, item key, item): [(auction, qty, ahead, lowest)]}
    for (region, house), rows in houses.items():
        snap = _snapshot(db, region, house)
        if not snap:
            continue
        ids = [r[9] or r[0] for r in rows]
        marks = ",".join("?" * len(ids))
        found = {a: (i, k, q) for a, i, k, q in db.q(
            f"SELECT auction_id, item_id, item_key, quantity FROM listings WHERE region=? AND house_id=? AND auction_id IN ({marks})",
            (region, house, *ids))}
        mine, ladders = set(ids), {}

        def ladder(key):
            """Everyone's listings of an item: read for all your items in one pass over the house."""
            if key not in ladders:
                want = ({h[1] for h in found.values()} | {key}) - set(ladders)
                for k in want:
                    ladders[k] = []
                for k, a, q, u in db.q(f"SELECT item_key, auction_id, quantity, unit_price FROM listings WHERE region=? AND "
                                       f"house_id=? AND item_key IN ({','.join('?' * len(want))})", (region, house, *want)):
                    ladders[k].append((a, q, u))
            return ladders[key]

        for aid, _, _, item, qty, price, posted, ends, status, api_id in rows:
            if snap < posted + FRESH:
                continue  # the newest listings are older than the post
            look = api_id or aid
            hit = found.get(look)
            if hit and hit[0] != item:
                hit = None  # (not ours after all)
            if hit and not api_id:
                id_hits += 1
            if not hit and status == "new" and not id_hits:
                # the game's IDs may not be the API's: the same item, quantity and price
                twin = db.one("SELECT auction_id, item_id, item_key, quantity FROM listings WHERE region=? AND house_id=? "
                              "AND item_id=? AND quantity=? AND unit_price=? LIMIT 1", (region, house, item, qty, price))
                if twin:
                    look, hit = twin[0], tuple(twin[1:])
                    db.x("UPDATE my_auctions SET api_id=? WHERE user=? AND auction_id=?", (look, user, aid))
            if hit:
                cheaper = [(q, u) for a, q, u in ladder(hit[1]) if u < price and a not in mine]
                ahead, lowest = sum(q for q, _ in cheaper), min((u for _, u in cheaper), default=None)
                new = "undercut" if ahead > 0 else "listed"
                db.x("UPDATE my_auctions SET status=?, qty=?, ahead=?, lowest=?, checked=? WHERE user=? AND auction_id=?",
                     (new, hit[2], ahead, lowest, snap, user, aid))
                if new == "undercut" and status != "undercut":
                    news.setdefault(("undercut", house, hit[1], item), []).append((aid, hit[2], ahead, lowest))
                continue
            # not listed any more: ran out, or left early (sold or cancelled: the addon says which)
            if status == "new":
                new = "missed"  # never seen listed: nothing to say
            elif ends and snap >= ends - ENDED_SLACK:
                new = "ended"
            else:
                new = "gone"
                news.setdefault(("gone", house, str(item), item), []).append((aid, qty, 0, None))
            db.x("UPDATE my_auctions SET status=?, checked=? WHERE user=? AND auction_id=?", (new, snap, user, aid))
    # one alert per item: "Copper Ore x20: undercut, ..." or "Copper Ore: 3 of your auctions undercut, ..."
    for (kind, house, key, item), got in news.items():
        name, n = _name(db, item), len(got)
        what = f"{name} x{got[0][1]}" if n == 1 else f"{name}: {n} of your auctions"
        if kind == "undercut":
            ahead, lowest = max(g[2] for g in got), min(g[3] for g in got)
            text = f"{what}{':' if n == 1 else ''} undercut, {ahead} cheaper (lowest {_fmt(lowest)})"
        else:
            text = f"{what}{':' if n == 1 else ''} gone from the auction house before {'it' if n == 1 else 'they'} ended (sold or cancelled)"
        alerts.append((user, now, f"{kind}:{got[0][0]}", key, house, text))
    if alerts:
        db.many("INSERT INTO alert_events(user, ts, alert_id, item_key, house_id, text, seen) VALUES (?,?,?,?,?,?,0)", alerts)
    if id_hits != (db.kv_get(id_key) or 0):
        db.kv_set(id_key, id_hits)
    return [a[5] for a in alerts]

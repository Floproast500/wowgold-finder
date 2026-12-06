"""The Plan: turn every opportunity the app finds into a task, then pick the best set for your
gold and time.

Each task has a cost, an expected profit, the play time it takes, how long until it's sold,
the chance its cheap listings are still there, and the auction house listings it buys from
and sells into. Two tasks never use the same listings or compete for the same buyers.

Three ways to rank:
  gold  - return on your gold per day it's tied up (the classic trader's view)
  hour  - profit per hour of play (gathering counts here: it costs time, not gold)
  quick - gold you'll actually have back within a day
"""
import math

from .timefmt import minutes_text

MODES = ("gold", "hour", "quick")
DEMAND_HOURS = 48            # how long a position has to sell in the expected-profit math
QUICK_HOURS = 24
SALVAGE = 0.7                # unsold units are worth this share of what they cost (relist later)
ROI_CAP = 1.0                # gold mode: returns above 100% are mostly estimation error
CONCENTRATION = 0.5          # one task may use at most half your gold...
SOLID_EVIDENCE = 10          # ...unless its sales evidence is this solid (effective sales)
TRIP_MINUTES = 20            # buying across the world: SHORT listings will have expired
UNKNOWN_SELL_HOURS = 48      # when we can't tell how fast something sells
MAX_TASKS = 200              # a safety bound only: your gold decides how many tasks fit (was 12: gold sat idle)
# play-time assumptions (minutes)
AH_VISIT = 5                 # search, buy, post at one auction house
BLACKWATER_TRIP = 20         # fly/ride to a Blackwater auction house and back
CAST_SECONDS = 3             # one craft or disenchant
GATHER_SESSION = 60          # gathering tasks are planned as one-hour sessions


def _hours(days):
    return None if days is None else days * 24


def _fill(m, key, price, now, time_left=None, trip=0, listings=None):
    """Chance the cheap listings are still there when you get to them: the measured rate at
    which listings this cheap vanish, and (for a trip of 20+ minutes to buy just a few
    listings) the time they have left: SHORT ones (under 30 minutes) will have expired."""
    fn = getattr(m, "still_listed", None) if m else None
    p = fn(key, price, now) if fn and price else None
    p = 1.0 if p is None else p
    if trip >= TRIP_MINUTES and (listings or 99) <= 3:
        if time_left == "SHORT":
            p = 0.0
        elif time_left == "MEDIUM":
            p *= 0.5
    return p


def _norm_tail(mu, sd, c):
    """E[(X - c)+] for X ~ Normal(mu, sd)."""
    if sd <= 0:
        return max(0.0, mu - c)
    z = (c - mu) / sd
    pdf = math.exp(-z * z / 2) / math.sqrt(2 * math.pi)
    cdf = 0.5 * (1 + math.erf(z / math.sqrt(2)))
    return sd * pdf + (mu - c) * (1 - cdf)


def expected_sold(units, ahead, rate_per_day, phi, hours):
    """How many of `units` you can expect to sell within `hours` when `ahead` cheaper units
    are listed first and buyers take rate_per_day on average, in bursts: demand is negative
    binomial with variance phi x mean (phi = 1 would be Poisson). = E[min((D - ahead)+, units)]."""
    if not units or not rate_per_day or rate_per_day <= 0:
        return 0.0
    mu = rate_per_day * hours / 24
    phi = max(1.0, phi or 1.0)
    if mu > 40:  # normal approximation
        sd = math.sqrt(phi * mu)
        return max(0.0, _norm_tail(mu, sd, ahead) - _norm_tail(mu, sd, ahead + units))
    # exact: sum P(D >= x) for x = ahead+1 .. ahead+units
    if phi <= 1.0001:
        pmf = math.exp(-mu)
        step = lambda k: mu / (k + 1)  # noqa: E731
    else:
        r = mu / (phi - 1)
        q = r / (r + mu)
        pmf = q ** r
        step = lambda k: (k + r) / (k + 1) * (1 - q)  # noqa: E731
    total, cdf, k = 0.0, 0.0, 0
    upper = ahead + units
    while k < upper:
        cdf += pmf
        if k >= ahead:  # P(D >= k + 1) = 1 - P(D <= k)
            total += max(0.0, 1 - cdf)
        if 1 - cdf < 1e-7:
            break
        pmf *= step(k)
        k += 1
    return min(float(units), total)


def tasks_from(results, markets, now, members=None):
    """results: {"flips": {...house: rows}, "vendor": {...}, "arbitrage": rows, "crafting": rows,
    "disenchant": rows, "gathering": finder output}; markets: {"home": m, "blackwater": m}."""
    out = []
    home, bw = markets.get("home"), markets.get("blackwater")

    for house, rows in (results.get("flips") or {}).items():
        m = markets.get(house)
        for r in rows:
            out.append({
                "id": f"flip:{house}:{r['key']}", "kind": "flip", "house": house, "item_id": r["item_id"],
                "key": r["key"], "name": r["name"], "quality": r.get("quality"),
                "title": f"Flip {r['name']}",
                "detail": f"Buy {r['units']} at or under {r['buy_up_to']}c, relist at {r['sell_price']}c",
                "units": r["units"], "cost": r["cost"], "profit": r["profit"],
                "play_minutes": AH_VISIT, "hours_to_sell": _hours(r.get("days_to_sell")),
                "fill": _fill(m, r["key"], r.get("min_price"), now), "verified": bool(r.get("verified")),
                "buy": [(house, r["key"])], "sell": [(house, r["key"])], "scalable": r.get("units", 0) > 1,
                "steps": [{"do": "buy", "house": house, "item_id": r["item_id"], "key": r["key"],
                           "qty": r["units"], "max_price": r["buy_up_to"]},
                          {"do": "post", "house": house, "item_id": r["item_id"], "key": r["key"],
                           "qty": r["units"], "price": r["sell_price"]}],
                **_row_extras(r),
            })
    for house, rows in (results.get("vendor") or {}).items():
        m = markets.get(house)
        for r in rows:
            out.append({
                "id": f"vendor:{house}:{r['key']}", "kind": "vendor", "house": house, "item_id": r["item_id"],
                "key": r["key"], "name": r["name"], "quality": r.get("quality"),
                "title": f"Buy {r['name']} and sell it to a vendor",
                "detail": f"Buy {r['units']} under {r['vendor_price']}c each (a vendor pays {r['vendor_price']}c)",
                "units": r["units"], "cost": r["cost"], "profit": r["profit"], "play_minutes": AH_VISIT,
                "hours_to_sell": 0, "fill": _fill(m, r["key"], r.get("min_price"), now), "verified": True,
                "buy": [(house, r["key"])], "sell": [], "scalable": r.get("units", 0) > 1,
                "steps": [{"do": "buy", "house": house, "item_id": r["item_id"], "key": r["key"],
                           "qty": r["units"], "max_price": r["vendor_price"] - 1},
                          {"do": "vendor", "item_id": r["item_id"], "qty": r["units"]}],
            })
    # the way to a Blackwater auction house and back to yours: from where you are when the addon
    # has told us (travel.py), else a flat guess
    bw = results.get("blackwater_trip") or BLACKWATER_TRIP
    bw_text = f" (about {minutes_text(bw)} there and back)" if results.get("blackwater_trip") else ""
    for r in results.get("arbitrage") or []:
        b, s = ("blackwater", "home") if r["direction"] == "blackwater_to_home" else ("home", "blackwater")
        out.append({
            "id": f"cross:{r['direction']}:{r['key']}", "kind": "cross", "house": b, "item_id": r["item_id"],
            "key": r["key"], "name": r["name"], "quality": r.get("quality"),
            "title": f"Carry {r['name']} from {'Blackwater' if b == 'blackwater' else 'your faction AH'} to "
                     f"{'Blackwater' if s == 'blackwater' else 'your faction AH'}",
            "detail": f"Buy {r['units']} at or under {r['buy_up_to']}c, sell at {r['sell_price']}c"
                      + (f", posting for {r['post_hours']} hours (big deposits)" if r.get("post_hours") == 8 else "")
                      + bw_text,
            "units": r["units"], "cost": r["cost"], "profit": r["profit"],
            "play_minutes": AH_VISIT * 2 + bw, "trip_minutes": bw, "hours_to_sell": _hours(r.get("days_to_sell")),
            "fill": _fill(markets.get(b), r["key"], r.get("buy_min"), now, r.get("buy_time_left"),
                          AH_VISIT * 2 + bw, r.get("units")),
            "verified": bool(r.get("verified")),
            "buy": [(b, r["key"])], "sell": [(s, r["key"])], "scalable": r.get("units", 0) > 1,
            "steps": [{"do": "buy", "house": b, "item_id": r["item_id"], "key": r["key"], "qty": r["units"],
                       "max_price": r["buy_up_to"]},
                      {"do": "post", "house": s, "item_id": r["item_id"], "key": r["key"], "qty": r["units"],
                       "price": r["sell_price"]}],
            **_row_extras(r),
        })
    for r in results.get("crafting") or []:
        crafts = r.get("crafts") or 1
        ah_reagents = [g for g in r.get("reagents") or [] if g.get("source") == "AH"]
        out.append({
            "id": f"craft:{r['recipe_id']}", "kind": "craft", "house": "home", "item_id": r["item_id"],
            "key": r["key"], "name": r["name"], "quality": r.get("quality"),
            "title": f"Craft {crafts} × {r['name']}" + (f" ({r['profession']})" if r.get("profession") else ""),
            "detail": f"{r['recipe']}: costs {r['cost']}c per craft, sells for {r.get('sell_price') or r.get('value')}c",
            "units": crafts, "cost": r["cost"] * crafts, "profit": r["total_profit"],
            "play_minutes": AH_VISIT + crafts * CAST_SECONDS / 60 + (AH_VISIT if r.get("sell_to") == "AH" else 2),
            "hours_to_sell": 0 if r.get("sell_to") == "Vendor" else _hours(r.get("days_to_sell")),
            "fill": 1.0, "verified": bool(r.get("verified")), "profession": r.get("profession"),
            # every auction house buy, the materials of materials too, so two tasks never buy the same
            "buy": _craft_buys(r, ah_reagents),
            "sell": [("home", r["key"])] if r.get("sell_to") == "AH" else [], "scalable": crafts > 1,
            "steps": _learn_step(r) + _material_steps(r, ah_reagents, crafts)
                     + [{"do": "craft", "item_id": r["item_id"], "qty": crafts, "recipe": r["recipe"]},
                        {"do": "post" if r.get("sell_to") == "AH" else "vendor", "house": "home",
                         "item_id": r["item_id"], "key": r["key"], "qty": crafts * (r.get("out_qty") or 1),
                         "price": r.get("sell_price")}],
            **_row_extras(r, units=crafts * (r.get("out_qty") or 1)),
        })
    for r in results.get("disenchant") or []:
        out.append({
            "id": f"de:{r['key']}", "kind": "disenchant", "house": "home", "item_id": r["item_id"],
            "key": r["key"], "name": r["name"], "quality": r.get("quality"),
            "title": f"Buy and disenchant {r['units']} × {r['name']}",
            "detail": f"Buy at or under {r['buy_up_to']}c; materials worth about {r['de_value']}c each",
            "units": r["units"], "cost": r["cost"], "profit": r["profit"],
            "play_minutes": AH_VISIT * 2 + r["units"] * CAST_SECONDS / 60, "hours_to_sell": 24,
            "fill": _fill(home, r["key"], r.get("buy_up_to"), now), "verified": bool(r.get("verified")),
            "profession": "Enchanting", "buy": [("home", r["key"])],
            "sell": [("home", str(o["item_id"])) for o in r.get("outcomes") or []], "scalable": r["units"] > 1,
            "steps": [{"do": "buy", "house": "home", "item_id": r["item_id"], "key": r["key"], "qty": r["units"],
                       "max_price": r["buy_up_to"]}, {"do": "disenchant", "item_id": r["item_id"], "qty": r["units"]}],
        })
    g = results.get("gathering") or {}
    for r in g.get("routes") or []:
        trip = _trip(r)
        out.append({
            "id": f"route:{r['map_id']}:{'+'.join(r['professions'])}", "kind": "gather", "house": None,
            "item_id": (r["items"][0]["item_id"] if r["items"] else None), "key": None,
            "name": r["zone"], "title": f"{' & '.join(r['professions'])} loop in {r['zone']}",
            "detail": f"About {r['nodes_h']:g} nodes an hour, {minutes_text(r['loop_minutes'])} per loop" + _trip_text(r),
            "units": 1, "cost": 0, "profit": r["gold_h"], "play_minutes": GATHER_SESSION + trip, "trip_minutes": trip,
            "hours_to_sell": 24 * (1 - r.get("proven_share", 0)) + 6, "fill": 1.0,
            "verified": r.get("proven_share", 0) >= 0.5, "zone": r["zone"], "map_id": r["map_id"],
            "buy": [], "sell": [("home", str(i["item_id"])) for i in r["items"]], "scalable": False,
            "waypoints": r["waypoints"], "spots": r.get("spots"), "professions": r["professions"],
            "steps": [{"do": "gather", "map_id": r["map_id"], "zone": r["zone"], "minutes": GATHER_SESSION,
                       "items": [i["item_id"] for i in r["items"]]}],
            # (gold an hour already follows how your quests of these professions went)
            **({"calibration": r["calibration"]["factor"]} if r.get("calibration") else {}),
        })
    for r in g.get("skinning") or []:
        out.append({
            "id": f"skin:{r['map_id']}", "kind": "gather", "house": None, "item_id": None, "key": None,
            "name": r["zone"], "title": f"Skinning in {r['zone']}",
            "detail": f"About {r['kills_h']} kills an hour, {r['value_skin']}c per skin" + _trip_text(r),
            "units": 1, "cost": 0, "profit": r["gold_h"], "play_minutes": GATHER_SESSION + _trip(r),
            "trip_minutes": _trip(r), "hours_to_sell": 24,
            "fill": 1.0, "verified": False, "zone": r["zone"], "map_id": r["map_id"], "buy": [], "sell": [],
            "scalable": False, "professions": ["Skinning"],
            "steps": [{"do": "gather", "map_id": r["map_id"], "zone": r["zone"], "minutes": GATHER_SESSION}],
        })
    return score_tasks(out)


def _trip(r):
    """Minutes to get to a gathering zone from where you are (0 when we don't know)."""
    return round((r.get("trip") or {}).get("min") or 0, 1)


def _trip_text(r):
    t = r.get("trip")
    if not t or t["min"] < 1:
        return ""
    return f"; about {minutes_text(t['min'])} to get there" + (f" ({t['via']})" if t.get("via") else "")


def _learn_step(r):
    """Craft quests for a recipe you don't know yet start by learning it."""
    if r.get("known") is not False:
        return []
    t = r.get("teach_item")
    if t:
        return [{"do": "learn", "recipe": r["recipe"], "house": "home", "item_id": t["item_id"],
                 "max_price": t.get("price")}]
    return [{"do": "learn", "recipe": r["recipe"]}]


def _craft_buys(r, ah_reagents):
    """The auction house items a craft buys: each buy step of its plan (older rows: its AH reagents)."""
    if r.get("materials") is None:
        return [("home", str(g["item_id"])) for g in ah_reagents]
    return list(dict.fromkeys(("home", str(m["item_id"])) for m in r["materials"] if m.get("do") == "buy"))


def _material_steps(r, ah_reagents, crafts):
    """Everything a craft needs, in order: what you have, what to buy (auction house or a
    vendor) and what to craft first. Older rows without a plan: the auction house reagents."""
    if r.get("materials") is None:
        return [{"do": "buy", "house": "home", "item_id": g["item_id"], "key": str(g["item_id"]),
                 "qty": g["qty"] * crafts, "max_price": g["unit_cost"]} for g in ah_reagents]
    out = []
    for m in r["materials"]:
        st = dict(m)
        if st["do"] == "buy":
            st.update(house="home", key=str(st["item_id"]))
        out.append(st)
    return out


def score_tasks(tasks):
    """Expected profit, profit within a day, gold per hour and return per day for each task."""
    for t in tasks:
        t.setdefault("dep", 0)
        t.setdefault("gear", False)
        hrs = t["hours_to_sell"] if t["hours_to_sell"] is not None else UNKNOWN_SELL_HOURS
        t["hours_to_sell_est"] = hrs
        d = t.get("demand")
        if d and d.get("net_unit") and t["cost"]:
            # expected profit = what sells within 48h at the net price + unsold units at a
            # discount to what they cost - the cost - expected deposit losses
            t["expected"], t["sell_through"] = _ev(t, d, DEMAND_HOURS)
            t["profit_24h"], _st = _ev(t, d, QUICK_HOURS)
        else:
            t["expected"] = t["profit"] * t["fill"]
            t["profit_24h"] = t["expected"] * min(1.0, 24 / max(hrs, 0.25))
        t["gold_per_hour"] = t["expected"] / max(t["play_minutes"], 1) * 60
        days = max(1.0, hrs / 24)
        need = t["cost"] + t["dep"]
        t["return_per_day"] = (min(t["expected"] / need, ROI_CAP) / days) if need else None
    return tasks


def _row_extras(r, units=None):
    """Deposit to post, whether it's gear (unproven gear is never planned), and the demand
    parameters for the expected-profit math."""
    ext = {"dep": int(r.get("deposit_reserve") or 0), "gear": r.get("feed") == "items",
           "n_eff": r.get("n_eff")}
    if r.get("net_unit") and r.get("rate_lower") is not None:
        ext["demand"] = {"units": units or r.get("units") or 1, "ahead": r.get("ahead") or 0,
                         "rate": r.get("rate_lower") or 0, "phi": r.get("phi") or 3.0,
                         "net_unit": r["net_unit"], "dep_loss": r.get("deposit") or 0}
    return ext


def _ev(t, d, hours):
    sold = expected_sold(d["units"], d["ahead"], d["rate"], d["phi"], hours)
    unsold = d["units"] - sold
    unit_cost = t["cost"] / d["units"]
    value = sold * d["net_unit"] + unsold * unit_cost * SALVAGE - t["cost"] - d["dep_loss"]
    return t["fill"] * value, sold / d["units"]


CALIBRATE_MIN = 3             # finished quests of a kind before their results adjust estimates
CALIBRATE_RANGE = (0.3, 1.5)  # never trust results more than this far from the estimate


# Quests whose result is known when you finish them: what you gathered or looted is in your
# bags. A trade's money arrives later (an auction sells, the mail comes), so its "actual" at
# the end of the quest is always about 0 and would wrongly scale every trade down.
MEASURED_KINDS = ("gather", "farm")
CALIBRATE_MIN_MINUTES = 5     # quests closed within minutes were abandoned or misclicked


def calibration(stats):
    """{kind: actual / estimated} from finished in-game quests (addon results), for the kinds
    whose result can be measured when the quest ends, from quests that ran long enough."""
    out = {}
    for kind, s in (stats or {}).items():
        # gathering: per profession, in the loops' own gold an hour (gathering.calibration)
        if kind not in MEASURED_KINDS or kind == "gather":
            continue
        n, est, act = s.get("cal_n", s.get("n", 0)), s.get("cal_est", s.get("estimated", 0)), \
            s.get("cal_actual", s.get("actual", 0))
        if n >= CALIBRATE_MIN and est > 0:
            lo, hi = CALIBRATE_RANGE
            out[kind] = min(hi, max(lo, act / est))
    return out


def calibrate(tasks, factors):
    """Scale expected profit by how quests of the same kind actually went."""
    for t in tasks:
        f = factors.get(t["kind"])
        if f is None:
            continue
        t["calibration"] = round(f, 2)
        t["expected"] *= f
        t["gold_per_hour"] *= f
        t["profit_24h"] *= f
        if t.get("return_per_day") is not None:
            t["return_per_day"] *= f
    return tasks


def _score(t, mode):
    if mode == "gold":
        return t["return_per_day"] if t["return_per_day"] is not None else -1
    if mode == "hour":
        return t["gold_per_hour"]
    return (t["profit_24h"], -t["hours_to_sell_est"])


def _scale(t, frac):
    units = max(1, math.floor(t["units"] * frac))
    f = units / t["units"]
    s = dict(t, units=units, cost=round(t["cost"] * f), profit=round(t["profit"] * f),
             dep=round(t.get("dep", 0) * f), partial=True)
    if t.get("demand"):  # fewer units sell through faster: recompute rather than scale
        d = dict(t["demand"], units=max(1, math.floor(t["demand"]["units"] * f)), dep_loss=t["demand"]["dep_loss"] * f)
        s["demand"] = d
        s["expected"], s["sell_through"] = _ev(s, d, DEMAND_HOURS)
        s["profit_24h"], _st = _ev(s, d, QUICK_HOURS)
        s["gold_per_hour"] = s["expected"] / max(s["play_minutes"], 1) * 60
    else:
        s["expected"], s["profit_24h"] = t["expected"] * f, t["profit_24h"] * f
    s["steps"] = [dict(st, qty=max(1, math.floor(st["qty"] * f))) if "qty" in st else st for st in t["steps"]]
    s["detail"] = t["detail"] + f" (scaled to {units} of {t['units']} to fit your gold)"
    return s


def plan(tasks, budget, mode="gold", include_unproven=False, min_profit=0, max_tasks=MAX_TASKS):
    """Greedy pick: best-scoring tasks first, skipping ones that would use listings or buyers
    a chosen task already uses; shrink a task to fit the gold left when it can be split."""
    mode = mode if mode in MODES else "gold"
    pool = [t for t in tasks if (t["verified"] or (include_unproven and not t.get("gear")))
            and t["expected"] > 0 and t["profit"] >= min_profit and not (mode == "gold" and not t["cost"])]
    pool.sort(key=lambda t: _score(t, mode), reverse=True)
    chosen, skipped, used = [], [], set()
    left = budget
    for t in pool:
        if len(chosen) >= max_tasks:
            break
        keys = set(t["buy"]) | set(t["sell"])
        if keys & used:
            skipped.append({"id": t["id"], "title": t["title"], "why": "uses the same listings or buyers as a better task"})
            continue
        need = t["cost"] + t.get("dep", 0)  # the deposit to post is paid up front too
        # thin evidence: don't put more than half your gold into one task
        limit = left if (t.get("n_eff") or 0) >= SOLID_EVIDENCE else min(left, budget * CONCENTRATION)
        if need > limit:
            if t["scalable"] and limit > 0 and need:
                s = _scale(t, limit / need)
                if s["cost"] + s.get("dep", 0) <= limit and s["profit"] >= max(min_profit, 1):
                    t = s
                else:
                    skipped.append({"id": t["id"], "title": t["title"], "why": "not enough gold left"})
                    continue
            else:
                skipped.append({"id": t["id"], "title": t["title"], "why": "not enough gold left"
                                if need > left else "too much of your gold for how thin its evidence is"})
                continue
        chosen.append(t)
        used |= keys
        left -= t["cost"] + t.get("dep", 0)
    trips = sum(1 for t in chosen if t["kind"] == "cross")
    bw = next((t.get("trip_minutes") or BLACKWATER_TRIP for t in chosen if t["kind"] == "cross"), BLACKWATER_TRIP)
    totals = {
        "cost": sum(t["cost"] for t in chosen), "profit": sum(t["profit"] for t in chosen),
        "deposits": sum(t.get("dep", 0) for t in chosen),
        "expected": round(sum(t["expected"] for t in chosen)),
        # one Blackwater trip carries every cross-AH task
        "play_minutes": round(sum(t["play_minutes"] for t in chosen) - max(0, trips - 1) * bw),
        "idle_gold": max(0, left), "profit_24h": round(sum(t["profit_24h"] for t in chosen)),
        "slowest_hours": max((t["hours_to_sell_est"] for t in chosen), default=0),
    }
    return {"mode": mode, "budget": budget, "tasks": chosen, "skipped": skipped, "totals": totals,
            "shopping": shopping_list(chosen)}


def shopping_list(tasks):
    """Everything to buy, merged per auction house and item (for the in-game addon)."""
    out = {}
    for t in tasks:
        for st in t["steps"]:
            if st["do"] != "buy":
                continue
            k = (st["house"], st["key"])
            row = out.setdefault(k, {"house": st["house"], "key": st["key"], "item_id": st["item_id"],
                                     "qty": 0, "max_price": st["max_price"], "tasks": []})
            row["qty"] += st["qty"]
            row["max_price"] = min(row["max_price"], st["max_price"]) if row["max_price"] else st["max_price"]
            row["tasks"].append(t["id"])
    return list(out.values())


def assign(tasks, members):
    """Which party member does each task: the one with the profession it needs (highest
    skill), gathering routes split by profession; everything else is the leader's."""
    for t in tasks:
        who = []
        need = [t["profession"]] if t.get("profession") else t.get("professions") or []
        for prof in need:
            best = None
            for mem in members:
                sk = (mem.get("skills") or {}).get(prof)
                if sk is not None and (best is None or sk > best[1]):
                    best = (mem["name"], sk)
            if best:
                who.append({"member": best[0], "profession": prof})
        t["who"] = who or [{"member": members[0]["name"] if members else "You", "profession": None}]
    return tasks

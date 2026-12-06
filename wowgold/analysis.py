"""Gold-making opportunity finders. All money values are in copper (1g = 10000c)."""
import math
from collections import defaultdict

from . import auctions, config, staticdata

COPPER_PER_GOLD = 10000


def gold_copper(p):
    """Your gold (the profile's, in gold: 18.3683) in copper: 183683. Rounded, never cut short
    (18.3683 * 10000 is 183682.99999...)."""
    return int(round(p["gold"] * COPPER_PER_GOLD))
MAX_FLIP_LISTINGS = 80   # how deep into an item's listings a flip may buy
CRAFT_DEPTH = 3          # how many levels of intermediate crafts to consider


SUFFIXES = {}  # bonus id -> "of the Owl"; filled by the app from game client data


def variant_name(key, base):
    """'Councillor's Shoulders' + bonus 12720 -> 'Councillor's Shoulders of the Owl'."""
    if ":b" not in key:
        return base
    for b in key.split(":b", 1)[1].split(":")[0].split("."):
        suffix = SUFFIXES.get(int(b)) if b.isdigit() else None
        if suffix:
            return f"{base} {suffix}"
    return base


def _base(key, iid, items):
    it = items.get(iid) or {}
    base = it.get("name") or f"Item #{iid}"
    return {
        "key": key,
        "item_id": iid,
        "name": variant_name(key, base),
        "quality": it.get("quality") or "COMMON",
        "variant": ":" in key and variant_name(key, base) == base,  # only tag variants without a known suffix
        "unknown_item": not it.get("name") or it.get("source") == "missing",
    }


def _days_to_sell(units, per_day):
    if per_day is None:
        return None
    if per_day <= 0:
        return math.inf
    return units / per_day


def _clean(rows):
    """JSON can't carry infinity; turn it into None + flag. Also adds return per gold-day."""
    for r in rows:
        if r.get("days_to_sell") == math.inf:
            r["days_to_sell"] = None
            r["no_recent_sales"] = True
        r["return_per_day"] = _per_day(r)
    return rows


def _per_day(r):
    """Profit per unit of gold per day it is tied up: a quick 20% beats a slow 30%."""
    invested = r.get("cost", 0) * (r.get("crafts") or 1) if "crafts" in r else r.get("cost", 0)
    profit = r.get("total_profit", r.get("profit"))
    days = r.get("days_to_sell")
    if not invested or profit is None or days is None:
        return None
    return profit / invested / max(1.0, days)


def _filters(s):
    return gold_copper(s), s["min_profit_gold"] * COPPER_PER_GOLD, s["min_roi"]


def _vendor_price(iid, items, vendor_ids):
    """What an NPC vendor charges for this item, or None if vendors don't sell it.
    Nobody pays more than that on the auction house, whatever people list it for."""
    if iid not in vendor_ids:
        return None
    it = items.get(iid) or {}
    pp = it.get("purchase_price")
    return pp / max(1, it.get("purchase_quantity") or 1) if pp else None


def _price_source(m, key):
    if key in m.sold_price:
        return "sales"
    return "history" if key in m.hist else "listings"


def _deposit(iid, items, s, blackwater):
    """Deposit per unit for one posting (refunded on sale, lost if it expires or is cancelled).
    Forever charges a share of the vendor sell price that grows with the auction length:
    5/20/60% for 2/8/24h at faction houses and 25/100/300% at Blackwater."""
    vendor = (items.get(iid) or {}).get("sell_price") or 0
    rate = s["deposit_blackwater"] if blackwater else s["deposit_faction"]
    return vendor * rate * s["post_hours"] / 24


def _relists(hours_to_sell, s):
    """Expected postings that expire unsold per unit (each one forfeits a deposit).
    Units sell steadily over hours_to_sell, so the average unit waits half of it.
    Unknown sales speed: assume one failed posting."""
    if hours_to_sell is None:
        return 1.0
    return max(0.0, hours_to_sell / 2 / s["post_hours"])


def _walk(ladder, budget, partial_ok, max_price=None, max_units=None, extra_per_unit=0.0):
    """Buy from the cheapest listing up, keeping extra_per_unit (deposit) in reserve.
    Yields (units_so_far, cost_so_far, index, price, level_fully_bought)."""
    cost = units = 0
    for i, (p, q) in enumerate(ladder):
        if max_price is not None and p > max_price:
            return
        take = q
        if max_units is not None:
            take = min(take, max_units - units)
        each = p + extra_per_unit
        if cost + units * extra_per_unit + each * take > budget:
            take = int((budget - cost - units * extra_per_unit) // each) if partial_ok else 0
        if take <= 0:
            return
        cost += p * take
        units += take
        yield units, cost, i, p, take == q
        if take < q:
            return


def _gone(m, key, price, ref=None):
    """Per-hour rate at which listings this cheap disappear (the UI turns it into a 'likely
    gone' hint using the snapshot's age). ref: the value to judge "cheap" against."""
    fn = getattr(m, "gone_rate", None)
    r = (fn(key, price, ref) if ref else fn(key, price)) if fn else None
    return round(r, 4) if r is not None else None


def _demand_fields(m, key, net_unit, ahead=0):
    """What the planner needs to estimate how much of a position actually sells."""
    feed = m.feed_of.get(key, "items" if ":" in key else "commodities") if hasattr(m, "feed_of") else None
    return {
        "feed": feed, "net_unit": round(net_unit, 2) if net_unit else None, "ahead": ahead,
        "rate_lower": m.rate_lower(key) if hasattr(m, "rate_lower") else None,
        "n_eff": round(m.n_eff.get(key, 0), 2) if hasattr(m, "n_eff") else None,
        "phi": round(m.phi.get(feed, 3.0), 2) if hasattr(m, "phi") else None,
    }


def _evidence_fields(m, key):
    s = m.sold.get(key) or {}
    return {"evidence": m.evidence(key), "exposure_h": round(m.exposure_h.get(key, 0), 1),
            "sales_seen": s.get("auctions", 0), "sale_events": s.get("events", 0)}


# ---- 1. Flips: buy the cheap end of a market and relist ---------------------------------

HORIZON_DAYS = 2  # positions are sized to what sells in the Plan's 48 hours


def flips(m, items, s, cut, blackwater=False):
    budget, min_profit, min_roi = _filters(s)
    vendor_ids = staticdata.vendor_item_ids()
    out = []
    for key, lad in m.ladders.items():
        if len(lad) < 2:
            continue
        evidence = m.evidence(key)
        if evidence == "no-sales":
            continue  # listed for a long time and nobody bought at a market price
        iid = m.item_of[key]
        total = sum(q for _, q in lad)
        suffix = [0] * (len(lad) + 1)
        for i in range(len(lad) - 1, -1, -1):
            suffix[i] = suffix[i + 1] + lad[i][1]
        hist, mv = m.hist.get(key), m.mv.get(key)
        # relist no higher than what buyers typically pay (recently, and allowing for the price
        # trend); unproven: the typical ask, never above the most anyone has actually paid at
        # any of your auction houses (gear nobody has bought gets no price); never above a
        # vendor's price either
        if hasattr(m, "proven_cap"):
            sold = m.proven_cap(key)
            cap = sold or m.unproven_cap(key)
        else:  # a bare test market
            sold = m.sold_price.get(key)
            cap = sold or (hist * 1.15 if hist else mv * 1.3)
        if not cap:
            continue
        vcap = _vendor_price(iid, items, vendor_ids)
        if vcap:
            cap = min(cap, vcap)
        if mv and m.feed_of.get(key) == "commodities":
            # crash guard: goods are never relisted above today's market value. When a price is
            # falling, "what buyers paid" lags behind; this kept 90% of goods flips profitable
            # instead of 80% (5 Dec backtest). Gear isn't capped: its market value is usually
            # just its cheapest listing.
            cap = min(cap, mv)
        rate = m.rate_lower(key)
        # don't buy more than ~2 days of (cautiously estimated) demand, the Plan's horizon;
        # unproven: a quarter of what's listed at most
        max_units = math.ceil(rate * HORIZON_DAYS) if rate else max(1, total // 4)
        dep = _deposit(iid, items, s, blackwater)
        partial = m.feed_of.get(key) == "commodities"
        best = None
        for units, cost, i, price, full in _walk(lad[:MAX_FLIP_LISTINGS], budget, partial,
                                                 max_units=max_units, extra_per_unit=dep):
            k = i + 1
            if full:
                if k >= len(lad):
                    break
                if not sold and (len(lad) - k < 3 or suffix[k] < 0.2 * total):
                    break  # unproven: only trust a resale price backed by real supply
                nxt = lad[k][0]
            else:
                nxt = price  # the rest of this price level is still listed, below anything higher
            sell = min(nxt - 1, int(cap))
            if sell <= price:
                continue
            hours = units / rate * 24 if rate else None
            dep_loss = units * dep * _relists(hours, s)
            profit = units * sell * (1 - cut) - cost - dep_loss
            if profit >= min_profit and profit / cost >= min_roi and (best is None or profit > best[0]):
                best = (profit, units, cost, k, price, sell, dep_loss)
        if not best:
            continue
        profit, units, cost, k, price, sell, dep_loss = best
        spd = m.sold_per_day.get(key)
        row = _base(key, iid, items)
        row.update({
            "listings": k, "units": units, "buy_up_to": price, "cost": cost,
            "sell_price": sell, "profit": round(profit), "roi": profit / cost,
            "deposit": round(dep_loss), "deposit_reserve": round(units * dep),
            "min_price": lad[0][0], "market_value": mv, "hist_value": hist,
            "sold_price": m.sold_price.get(key), "total_listed": total, "market_share": units / total,
            "sold_per_day": spd, "days_to_sell": _days_to_sell(units, rate if rate is not None else spd),
            "price_source": _price_source(m, key), "verified": evidence == "sold",
            "gone_rate": _gone(m, key, lad[0][0]), "listings_bought": k,
            "buy_time_left": (getattr(m, "cheapest_tl", {}) or {}).get(key),
            **_demand_fields(m, key, sell * (1 - cut)),
            **_evidence_fields(m, key),
        })
        out.append(row)
    out.sort(key=lambda r: r["profit"], reverse=True)
    return _clean(out)


# ---- 1b. From a vendor to the auction house ---------------------------------------------------

VENDOR_BUY_DAYS = 2  # buy what sells in about two days (cautious rate), then go back for more
# forever-db lists who sells what, but not the price in tokens or the stock: goods only one or
# two vendors carry are often special (Darkmoon Faire stalls, token vendors, limited recipes).
# Goods three or more vendors carry in everyday stock are ordinary, unlimited, for the gold price
# the game lists. Limited stock (a few at a time: Bronze Tube, Strange Dust, vendor greens and
# potions) comes from the 1.12 server data (vendor_stock.json); herbs and recipes are always
# treated as limited.
MIN_VENDORS = 3
LIMITED_SUPPLY = {("Trade Goods", "Herb"), ("Recipe", None)}


def vendor_buys(m, items, s, vendors, cut, blackwater=False, stock=None):
    """Items an NPC vendor sells (forever-db) that buyers on this auction house pay more for:
    buy from the vendor, post at what buyers have actually paid (proven sales only), after the
    cut and the deposit. vendors: {item_id: [vendor places friendly to you]}. Only goods that at
    least MIN_VENDORS vendors carry in everyday stock (ordinary stock at the listed gold price),
    not limited stock, herbs or recipes, and not goods that cost under a copper each.
    stock: (limited items, {item: vendors that limit it}), default staticdata.vendor_stock()."""
    budget, min_profit, min_roi = _filters(s)
    limited, limited_at = stock if stock is not None else staticdata.vendor_stock()
    out = []
    for iid, places in vendors.items():
        it = items.get(iid) or {}
        pp = it.get("purchase_price")
        key = str(iid)
        if iid in limited:
            continue
        places = [v for v in places if v.get("npc") not in limited_at.get(iid, ())]
        if (not pp or len(places) < MIN_VENDORS or m.evidence(key) != "sold"
                or (it.get("item_class"), it.get("item_subclass")) in LIMITED_SUPPLY
                or (it.get("item_class"), None) in LIMITED_SUPPLY):
            continue
        buy = pp / max(1, it.get("purchase_quantity") or 1)
        if buy < 1:
            continue
        price, _ev = m.sale_price(key)
        rate = m.rate_lower(key)
        if not price or not rate:
            continue
        dep = _deposit(iid, items, s, blackwater)
        units = math.floor(rate * VENDOR_BUY_DAYS)
        if buy > 0:
            units = min(units, int(budget // (buy + dep)))
        if units <= 0:
            continue
        hours = units / rate * 24
        dep_loss = units * dep * _relists(hours, s)
        unit_net = price * (1 - cut) - buy
        profit = units * unit_net - dep_loss
        cost = units * buy
        if unit_net <= 0 or profit < min_profit or (cost and profit / cost < min_roi):
            continue
        row = _base(key, iid, items)
        row.update({
            "units": units, "vendor_price": round(buy), "sell_price": auctions.copper(price), "cost": round(cost),
            "profit": round(profit), "roi": profit / cost if cost else None, "deposit": round(dep_loss),
            "sold_per_day": m.sold_per_day.get(key), "days_to_sell": _days_to_sell(units, rate),
            "listed": m.quantity(key), "min_price": m.min_price(key), "verified": True,
            "vendors": places[:4], "vendor_count": len(places),
            # (expected profit: what sells within 48 hours after the units listed cheaper, as Cross-AH)
            **_demand_fields(m, key, price * (1 - cut), m.queue_ahead(key, price)),
            **_evidence_fields(m, key),
        })
        out.append(row)
    out.sort(key=lambda r: r["profit"], reverse=True)
    return _clean(out)


# ---- 2. Vendor flips: listings cheaper than a vendor pays -----------------------------------

def vendor_flips(m, items, s):
    budget, _, _ = _filters(s)
    out = []
    for key, lad in m.ladders.items():
        it = items.get(m.item_of[key])
        vendor = (it or {}).get("sell_price") or 0
        if not vendor or lad[0][0] >= vendor:
            continue
        units = cost = 0
        for units, cost, _i, _p, _f in _walk(lad, budget, m.feed_of.get(key) == "commodities",
                                              max_price=vendor - 1):
            pass
        profit = units * vendor - cost
        if units and profit >= 100:  # at least 1 silver
            row = _base(key, m.item_of[key], items)
            row.update({"units": units, "cost": cost, "vendor_price": vendor, "profit": profit,
                        "roi": profit / cost if cost else None, "min_price": lad[0][0],
                        "gone_rate": _gone(m, key, lad[0][0])})
            out.append(row)
    out.sort(key=lambda r: r["profit"], reverse=True)
    return out


# ---- 3. Cross-house arbitrage (your faction AH <-> Blackwater) ---------------------------------

OTHER_FACTION_PREMIUM = 1.25  # what the other faction might pay at Blackwater over their own AH
SHRINK_WEIGHT = 2             # the other faction's price counts like this many sales of evidence
DEPOSIT_HEAVY = 0.10          # deposit over this share of the price: post for 8 hours instead
SHORT_POST_HOURS = 8


def arbitrage(buy_m, sell_m, items, s, sell_cut, direction, sell_blackwater=False, other_faction=None):
    budget, min_profit, min_roi = _filters(s)
    vendor_ids = staticdata.vendor_item_ids()
    out = []
    for key, lad in buy_m.ladders.items():
        iid = buy_m.item_of[key]
        sell_lad = sell_m.ladders.get(key)
        hist = sell_m.hist.get(key)
        sell, evidence = sell_m.sale_price(key)
        if evidence == "no-sales" or not sell:
            continue  # nothing actually sells there at a market price
        if evidence == "unproven" and not hist and (not sell_lad or len(sell_lad) < 3):
            continue  # too thin to trust an asking price
        vcap = _vendor_price(iid, items, vendor_ids)
        if vcap:
            sell = min(sell, vcap)
        other_price = None
        suspect = None
        if other_faction is not None:
            # Blackwater buyers are mostly the other faction: they won't pay much more there
            # than at their own auction house (what they paid there, or ask now if lower)
            cands = [x for x in (other_faction.sold_price.get(key), other_faction.mv.get(key)) if x]
            other_price = min(cands) if cands else None
            if other_price:
                ref = other_price * OTHER_FACTION_PREMIUM
                sell = min(sell, ref)
                # thin Blackwater evidence leans toward what the other faction pays
                n = (getattr(sell_m, "n_eff", {}) or {}).get(key, 0)
                sell = min(sell, (n * sell + SHRINK_WEIGHT * ref) / (n + SHRINK_WEIGHT))
                # far more "sold" at Blackwater than on their own house, at a higher price:
                # those Blackwater "sales" are more likely cancellations than buyers
                bw_units = (sell_m.sold.get(key) or {}).get("units", 0)
                own_units = (other_faction.sold.get(key) or {}).get("units", 0)
                if bw_units > 3 * max(own_units, 1) and sell >= other_price:
                    suspect = (f"{bw_units} sold at Blackwater vs {own_units} on the other faction's "
                               "own auction house at a lower price")
        net = sell * (1 - sell_cut)
        dep = _deposit(iid, items, s, sell_blackwater)
        post_hours = s["post_hours"]
        short_post = False
        if sell_blackwater and net and dep / net > DEPOSIT_HEAVY and post_hours > SHORT_POST_HOURS:
            # Blackwater deposits are 3x the faction rate: shorter postings tie up less gold
            # (relisting more often loses the same deposit on average)
            post_hours, short_post = SHORT_POST_HOURS, True
            s = dict(s, post_hours=post_hours)
            dep = _deposit(iid, items, s, sell_blackwater)
        rate = sell_m.rate_lower(key)
        if rate:
            max_units = max(1, math.ceil(rate * HORIZON_DAYS))   # ~2 days of cautiously estimated sales
        else:  # unproven: no more than has actually been seen selling there (or 1)
            max_units = max(1, (sell_m.sold.get(key) or {}).get("units", 0))
        _comp, ahead = sell_m.competitor_price(key)

        def unit_limit(n):
            """The most a unit may cost when n are bought: it still makes your minimum return after
            the deposits those n risk (fewer units sell sooner and risk less). It was worked out for
            the most that might be bought, so one listing that clears it on its own got no row."""
            hours = (ahead + n) / rate * 24 if rate else None
            return (net - dep * _relists(hours, s)) / (1 + min_roi)

        if lad[0][0] > unit_limit(1):
            continue
        # every unit bought clears your minimum return (cheapest first), with the deposits of the
        # units actually bought
        partial = buy_m.feed_of.get(key) == "commodities"
        units = cost = 0
        price = None
        for u, c, _i, p, _f in _walk(lad, budget, partial, max_price=unit_limit(1), max_units=max_units,
                                     extra_per_unit=dep):
            if p > unit_limit(u):
                # at this price only fewer units clear it: as many of them as do
                lo, hi = 0, (u - units) if partial else 0
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    lo, hi = (mid, hi) if p <= unit_limit(units + mid) else (lo, mid - 1)
                if lo:
                    units, cost, price = units + lo, cost + p * lo, p
                break
            units, cost, price = u, c, p
        if not units:
            continue
        hours = (ahead + units) / rate * 24 if rate else None
        dep_loss = units * dep * _relists(hours, s)
        profit = units * net - cost - dep_loss
        # and the row itself, on its own final numbers
        if profit <= 0 or profit < min_profit or profit / cost < min_roi:
            continue
        spd = sell_m.sold_per_day.get(key)
        row = _base(key, iid, items)
        row.update({
            "direction": direction, "units": units, "buy_up_to": price, "cost": cost,
            "buy_min": lad[0][0], "sell_price": round(sell), "profit": round(profit),
            "roi": profit / cost, "deposit": round(dep_loss), "deposit_reserve": round(units * dep),
            "sell_listed": sell_m.quantity(key), "queue_ahead": ahead, "sold_per_day": spd,
            "sold_price": sell_m.sold_price.get(key), "other_faction_price": other_price,
            "days_to_sell": _days_to_sell(ahead + units, rate if rate is not None else spd),
            "price_source": _price_source(sell_m, key), "verified": evidence == "sold" and not suspect,
            "cross_check": suspect, "post_hours": post_hours, "short_post": short_post,
            # how fast cheap listings vanish, judged against what it sells for at the other house
            "gone_rate": _gone(buy_m, key, lad[0][0], sell),
            "buy_time_left": (getattr(buy_m, "cheapest_tl", {}) or {}).get(key),
            **_demand_fields(sell_m, key, net, ahead),
            **_evidence_fields(sell_m, key),
        })
        out.append(row)
    out.sort(key=lambda r: r["profit"], reverse=True)
    return _clean(out)


# ---- 4. Crafting ------------------------------------------------------------------------------

COOLDOWN_CAP_HOURS = 3  # recipes with a cooldown at least this long are limited to one craft
GATHERABLE = set()      # item ids gathering professions produce; filled from gathering.json


def not_on_forever(r, recipe_meta):
    """A recipe no one can learn on WoW: Forever (nothing teaches it: learn "missing")."""
    return ((recipe_meta.get(r["id"]) or {}).get("learn") or {}).get("how") == "missing"


def learnable_recipes(recipes, recipe_meta, s):
    """The recipes without those no one can learn on WoW: Forever that the character doesn't know
    (known: in an imported profession's known recipes): the rule Crafting, crates and writs
    (craftable_recipes) and the item index use."""
    char = s.get("character") or {}
    known = set(char.get("known_recipes") or [])
    profs = set(char.get("professions") or [])
    return [r for r in recipes if (r["id"] in known and r["profession_id"] in profs) or not not_on_forever(r, recipe_meta)]


def party_crafter(p):
    """Your whole party as one crafter (the Plan's party mode): each profession at its best skill, and
    a recipe counts if anyone knows it. A profession goes by known recipes only when everyone who has
    it was imported with their known list; one without a list is judged by skill (theirs)."""
    char = p.get("character") or {}
    people = [(p["professions"], set(char.get("professions") or []) if char.get("known_recipes") else set(),
               char.get("known_recipes") or [])]
    for m in p.get("party") or []:
        listed = isinstance(m.get("known_recipes"), list)
        people.append((m["professions"], {x["id"] for x in m["professions"]} if listed else set(),
                       m.get("known_recipes") or []))
    best, unlisted, listed, known = {}, {}, set(), set()
    for profs, with_list, recipes in people:
        known.update(recipes)
        for x in profs:
            best[x["id"]] = max(best.get(x["id"], 0), x["skill"])
            if x["id"] in with_list:
                listed.add(x["id"])
            else:
                unlisted[x["id"]] = max(unlisted.get(x["id"], 0), x["skill"])
    by_list = listed - set(unlisted)
    use_known = bool(p.get("use_known_recipes") and known)
    profs = [{"id": k, "skill": unlisted[k] if use_known and k in unlisted else v} for k, v in best.items()]
    return dict(p, professions=profs, character=dict(char, known_recipes=sorted(known), professions=sorted(by_list)))


def craftable_recipes(recipes, thresholds, s, recipe_meta=None):
    """Recipes this profile can craft: known ones if a character was imported, otherwise
    everything at or below the (estimated) required skill. A recipe the character knows can
    always be crafted, whatever skill the data says it needs. With recipe_meta, recipes no one
    can learn on WoW: Forever (learn "missing") are left out unless the character knows them.
    -> ([(recipe, req, known)], skipped)"""
    skills = {p["id"]: p["skill"] for p in s["professions"]}
    char = s.get("character") or {}
    known = set(char.get("known_recipes") or [])
    imported_profs = set(char.get("professions") or [])
    use_known = bool(s.get("use_known_recipes") and known)
    recipe_meta = recipe_meta or {}
    out, skipped = [], defaultdict(int)
    for r in recipes:
        pid = r["profession_id"]
        if pid not in skills:
            continue
        req = staticdata.estimated_required_skill(thresholds.get(r["id"]))
        # (a profession judged by skill: a recipe on the known list still counts, a party member knows it)
        is_known = r["id"] in known if pid in imported_profs else (True if r["id"] in known else None)
        if use_known and pid in imported_profs:
            if not is_known:
                skipped["not known"] += 1
                continue
        elif req is not None and req > skills[pid] and not is_known:
            skipped["skill too low"] += 1
            continue
        if not is_known and not_on_forever(r, recipe_meta):
            skipped["not on Forever"] += 1
            continue
        out.append((r, req, is_known))
    return out, skipped


class CostModel:
    """What getting materials costs right now. Your own materials first (D7: own 3, need 5: 3 of
    yours and 2 more), the rest the cheapest other way: buy it on the auction house, from a merchant,
    or craft it yourself from cheaper parts (a few levels deep)."""

    def __init__(self, m, items, recipes, faction, recipe_meta=None, owned=None, own_value="market", cut=0.05,
                 seen=None, vendor_ids=None):
        self.m, self.items = m, items
        self.faction = faction
        # what merchants sell: the shipped list of everyday materials, or the app's (that list, the
        # merchants of forever-db that trade with you, minus what they all sell in limited stock)
        self.vendor_ids = set(staticdata.vendor_item_ids() if vendor_ids is None else vendor_ids)
        # what you paid merchants in game (learned.vendor_prices): a merchant sells it, at that price
        self.seen = seen or {}
        # materials you already have (gathered, or bought earlier): valued at what selling them
        # raw would net you ("market": the real cost of using them), or at nothing ("free")
        self.owned = {int(k): int(v) for k, v in (owned or {}).items() if int(v) > 0}
        self.own_value = own_value
        self.cut = cut
        meta = recipe_meta or {}
        self.producers = defaultdict(list)
        for r in recipes:
            oi = self.output_item(r)
            if oi and ((meta.get(r["id"]) or {}).get("cooldown_h") or 0) < COOLDOWN_CAP_HOURS:
                self.producers[oi].append(r)  # cooldown crafts can't be repeated as steps
        self._list = {}
        self._touch = None

    def output_item(self, r):
        return r.get(f"{self.faction}_item") or r.get("crafted_item")

    def raw_value(self, iid):
        """What one unit nets if you sell it as it is (auction house after the cut, or a
        vendor, whichever pays more)."""
        sell, _ev = self.m.sale_price(str(iid)) if hasattr(self.m, "sale_price") else (None, None)
        net = sell * (1 - self.cut) if sell else 0
        return max(net, (self.items.get(iid) or {}).get("sell_price") or 0)

    def own_cost(self, iid):
        """What using one of your own costs: nothing (Own materials: Free) or what selling it raw nets."""
        return 0 if self.own_value == "free" else self.raw_value(iid)

    def vendor_cost(self, iid):
        """What a merchant charges for one, or None if merchants don't sell it: the price you saw in
        game when there is one, else the item's listed price."""
        if iid in self.seen:
            return self.seen[iid]
        if iid not in self.vendor_ids:
            return None
        it = self.items.get(iid)
        return it["purchase_price"] / max(1, it.get("purchase_quantity") or 1) if it and it.get("purchase_price") else None

    def list_cost(self, iid, stack=frozenset()):
        """The cheapest way to get one without your own materials: (cost each, source, recipe or None)."""
        k = (iid, stack)
        if k not in self._list:
            opts = []
            ah = self.m.buy_price(str(iid))
            if ah:
                opts.append((ah, "AH", None))
            vc = self.vendor_cost(iid)
            if vc:
                opts.append((vc, "Vendor", None))
            if iid not in stack and len(stack) < CRAFT_DEPTH:
                for pr in self.producers.get(iid, ()):
                    total = 0
                    for rid, q in pr["reagents"]:
                        c = self.list_cost(rid, stack | {iid})[0]
                        if c is None:
                            total = None
                            break
                        total += c * q
                    if total is not None:
                        opts.append((total / max(1, pr["crafted_qty"] or 1), f"Craft ({pr['name']})", pr))
            self._list[k] = min(opts, key=lambda o: o[0]) if opts else (None, None, None)
        return self._list[k]

    def touches_own(self, iid):
        """Is one of your own materials this item, or one of its parts (a few levels down)?"""
        if self._touch is None:
            t = set(self.owned)
            for _ in range(CRAFT_DEPTH):
                t |= {oi for oi, prs in self.producers.items()
                      if any(rid in t for pr in prs for rid, _q in pr["reagents"])}
            self._touch = t
        return iid in self._touch

    def _rest_way(self, iid, qty, used, stack):
        """The cheapest way to get qty more once your own are used: (cost each, source, recipe or
        None), with your own parts first where it's crafted; None if there's none."""
        if not self.touches_own(iid) or iid in stack or len(stack) >= CRAFT_DEPTH:
            best = self.list_cost(iid, stack)
            return best if best[0] is not None else None
        opts = []
        ah = self.m.buy_price(str(iid))
        if ah:
            opts.append((ah, "AH", None))
        vc = self.vendor_cost(iid)
        if vc:
            opts.append((vc, "Vendor", None))
        for pr in self.producers.get(iid, ()):
            c = self.take_recipe(pr, qty / max(1, pr["crafted_qty"] or 1), dict(used), stack | {iid})
            if c is not None:
                opts.append((c / qty, f"Craft ({pr['name']})", pr))
        return min(opts, key=lambda o: o[0]) if opts else None

    def take(self, iid, qty, used, stack=frozenset(), steps=None):
        """Get qty of an item: your own first (used: how many of each you've used so far, updated),
        the rest the cheapest other way. -> what it costs, or None if the rest can't be got. Adds the
        steps (unmerged, quantities not rounded) to steps."""
        cost = 0.0
        have = self.owned.get(iid, 0) - used.get(iid, 0)
        if have > 0 and qty > 0:
            n = min(qty, have)
            used[iid] = used.get(iid, 0) + n
            cost += n * self.own_cost(iid)
            if steps is not None:
                steps.append({"do": "have", "item_id": iid, "qty": n})
            qty -= n
        if qty <= 1e-9:
            return cost
        way = self._rest_way(iid, qty, used, stack)
        if way is None:
            return None
        each, src, pr = way
        if pr is None:
            if steps is not None:
                steps.append({"do": "buy" if src == "AH" else "vendor_buy", "item_id": iid, "qty": qty, "each": each})
            return cost + each * qty
        crafts = qty / max(1, pr["crafted_qty"] or 1)
        c = self.take_recipe(pr, crafts, used, stack | {iid}, steps)
        if c is None:
            return None
        if steps is not None:
            steps.append({"do": "craft", "item_id": iid, "qty": crafts, "recipe": pr["name"]})
        return cost + c

    def take_recipe(self, r, crafts, used, stack=frozenset(), steps=None):
        """The materials for this many crafts of a recipe (take, each reagent in turn)."""
        total = 0.0
        for rid, q in r["reagents"]:
            c = self.take(rid, q * crafts, used, stack, steps)
            if c is None:
                return None
            total += c
        return total

    @staticmethod
    def source_of(step):
        """How the last step got its item: "Own", "AH", "Vendor" or "Craft (recipe)"."""
        return {"have": "Own", "buy": "AH", "vendor_buy": "Vendor"}.get(step["do"]) or f"Craft ({step['recipe']})"

    def cost_of(self, iid, qty=1):
        """(what qty of an item costs, your own first; how you get them: "Own" when yours cover them
        all, else the rest's way), or (None, None)."""
        steps = []
        c = self.take(iid, qty, {}, frozenset(), steps)
        return (c, self.source_of(steps[-1])) if c is not None and steps else (None, None)

    def unit_cost(self, iid, stack=frozenset()):
        """(what one costs, your own first; how you get it)."""
        c, src = self.cost_of(iid, 1)
        return (c, src) if c is not None else (None, None)

    def recipe_cost(self, r, stack=frozenset()):
        """What one craft's materials cost, your own first (None: one can't be got)."""
        return self.take_recipe(r, 1, {}, frozenset(stack))

    def batch(self, r, oi, n):
        """A recipe crafted up to n times (at least once), your own materials first, the same own
        material never counted twice: ([(craft k's cost, {reagent: (its cost, how many of yours, its
        source)}, its steps)] for k = 1, 2..., the reagent that couldn't be got when there are fewer
        than n (yours ran out and nothing else sells or makes it), else None)."""
        out, used = [], {}
        stack = frozenset({oi})
        alike = not any(self.touches_own(rid) for rid, _q in r["reagents"])
        for _k in range(max(1, n)):
            if alike and out:  # nothing of yours in it: every craft is the same
                out.append(out[0])
                continue
            total, per, steps = 0.0, {}, []
            for rid, q in r["reagents"]:
                before = used.get(rid, 0)
                c = self.take(rid, q, used, stack, steps)
                if c is None:
                    return out, rid
                per[rid] = (c, used.get(rid, 0) - before, self.source_of(steps[-1]))
                total += c
            out.append((total, per, steps))
        return out, None

    def merge_steps(self, crafts):
        """The steps of these crafts as one shopping list: one line per kind and item (first seen
        first), whole numbers, buy lines with the most to pay each."""
        merged = {}
        for _c, _per, steps in crafts:
            for st in steps:
                k = (st["do"], st["item_id"])
                if k in merged:
                    merged[k]["qty"] += st["qty"]
                else:
                    merged[k] = dict(st)
        out = []
        for st in merged.values():
            st["qty"] = max(1, math.ceil(st["qty"] - 1e-6))
            each = st.pop("each", None)
            if st["do"] == "buy":
                st["max_price"] = self.max_price(st["item_id"], st["qty"], each)
            elif st["do"] == "vendor_buy":
                st["price"] = round(each)
            out.append(st)
        return out

    def shopping(self, iid, qty):
        """How to get qty of an item, step by step: [{"do": "have"|"buy"|"vendor_buy"|"craft",
        "item_id", "qty", "price"/"max_price"/"recipe"}]. Materials you have go first; what's
        missing comes from the next cheapest way. Crafted parts list their own materials first."""
        steps = []
        if self.take(iid, qty, {}, frozenset(), steps) is None:
            return []
        return self.merge_steps([(0, {}, steps)])

    def max_price(self, iid, qty, cheapest):
        """The most to pay each so qty can be bought from what's listed (at most 1.5x the cheapest)."""
        have, cap = 0, cheapest * 1.5
        for price, q in (self.m.ladders.get(str(iid), ()) if hasattr(self.m, "ladders") else ()):
            if price > cap:
                break
            have += q
            if have >= qty:
                return round(price)
        return round(cap)


def craft_totals(crafts, value, out_qty, s, dep=0.0, ahead=0, rate=None):
    """[(total profit, deposits lost)] of a batch of k = 1.. crafts, each craft's materials costing
    crafts[k][0] (CostModel.batch: your own first): what the results bring (value a craft) minus the
    materials minus the deposits of postings that expire (slower sales the more you post)."""
    out, spent = [], 0.0
    for k, (c, _per, _steps) in enumerate(crafts, 1):
        spent += c
        units = k * out_qty
        hours = (ahead + units) / rate * 24 if rate else None
        lost = units * dep * _relists(hours, s) if dep else 0.0
        out.append((k * value - spent - lost, lost))
    return out


def crafting(m, items, recipes, thresholds, s, professions_by_id, recipe_meta=None, seen=None, vendor_ids=None):
    """seen: {item: copper each} you paid merchants in game (learned.vendor_prices); vendor_ids: what
    merchants sell (App.vendor_ids; the shipped list of everyday materials without it).
    Own materials go first, the rest is bought (D7); the batch is the number of crafts, up to your
    limits, with the best total profit."""
    budget, min_profit, min_roi = _filters(s)
    cut = s["faction_cut"]
    vendor_cap = staticdata.vendor_item_ids()
    recipe_meta = recipe_meta or {}
    craftable, skipped = craftable_recipes(recipes, thresholds, s, recipe_meta)
    # the crafts on the way (bars, leather...): ones you can make now, also when s looks a few points
    # ahead (addon.lookahead): a craft you can make now costs what the Crafting tab says, everywhere
    producers = craftable if not s.get("steps_as") else \
        craftable_recipes(recipes, thresholds, dict(s, **s["steps_as"]), recipe_meta)[0]
    model = CostModel(m, items, [r for r, _req, _k in producers], s["faction"], recipe_meta,
                      owned=s.get("own_materials"), own_value=s.get("own_value", "market"), cut=cut, seen=seen,
                      vendor_ids=vendor_ids)
    output_item = model.output_item

    def item_ref(iid):
        it = items.get(iid) or {}
        return {"item_id": iid, "name": it.get("name") or f"Item #{iid}", "quality": it.get("quality") or "COMMON"}

    out = []
    best_filtered = {}
    for r, req, is_known in craftable:
        oi = output_item(r)
        if not oi or not r["reagents"]:
            skipped["no item produced"] += 1
            continue
        stack = frozenset({oi})
        first, _short = model.batch(r, oi, 1)
        if not first:
            skipped["reagent not on AH"] += 1
            continue
        # the least a craft can cost: the first (the most of your own) or one with none of yours
        listed_each = sum((model.list_cost(rid, stack)[0] or math.inf) * q for rid, q in r["reagents"])

        it = items.get(oi) or {}
        out_qty = r["crafted_qty"] or 1
        bop = it.get("binding") == "ON_ACQUIRE"
        key = str(oi)
        sell, evidence = (None, None) if bop else m.sale_price(key)
        if evidence == "no-sales":
            sell = None  # listed for a long time and nobody bought at a market price
        vcap = _vendor_price(oi, items, vendor_cap)
        if sell and vcap:
            sell = min(sell, vcap)
        ah_value = sell * out_qty * (1 - cut) if sell else 0
        vendor_value = (it.get("sell_price") or 0) * out_qty
        if ah_value and ah_value >= vendor_value:
            value, sell_to = ah_value, "AH"
        elif vendor_value:
            value, sell_to = vendor_value, "Vendor"
        else:
            skipped["output doesn't sell" if evidence == "no-sales" else "output has no price"] += 1
            continue
        if value - min(first[0][0], listed_each) <= 0:
            skipped["not profitable"] += 1
            continue

        # how many crafts make sense: up to your limits (your own materials don't limit it: the rest
        # is bought), the number with the best total profit
        meta = recipe_meta.get(r["id"]) or {}
        cd = meta.get("cooldown_h") or 0
        rate = m.rate_lower(key) if sell_to == "AH" else None
        listed = m.quantity(key)
        names = {rid: item_ref(rid)["name"] for rid, _q in r["reagents"]}
        on_ah, other = {}, {}
        for rid, q in r["reagents"]:
            each, src, _pr = model.list_cost(rid, stack)
            if src == "AH":
                avail = m.units_available(str(rid), each * 1.5)
                on_ah[f"{names[rid]} on AH"] = int((avail + model.owned.get(rid, 0)) // q)
        if cd >= COOLDOWN_CAP_HOURS:
            other[f"cooldown ({cd:g}h)"] = 1
        if sell_to == "AH":
            if rate:
                other["sales speed"] = max(1, int(rate * 2 / out_qty))  # ~2 days of sales
            elif not listed:
                other["untested market"] = 2
            elif m.feed_of.get(key) == "items":
                other["market size"] = 3
            else:
                other["market size"] = max(1, int(listed * 0.25 / out_qty))
        cap = min([s["max_crafts"], *on_ah.values(), *other.values()])
        batch, short = model.batch(r, oi, cap) if cap > 1 else (first, None)
        spent, affordable = 0.0, 0
        for c, _per, _steps in batch[:cap]:
            if spent + c > budget:
                break
            spent += c
            affordable += 1
        else:  # all affordable: how many more the gold would buy at the last one's cost
            last = batch[:cap][-1][0] if batch[:cap] else 0
            affordable += int((budget - spent) // last) if last > 0 else s["max_crafts"]
        limits = {"max crafts setting": s["max_crafts"], "your gold": affordable, **on_ah}
        if short is not None:
            limits[f"your {names[short]}"] = len(batch)
        limits.update(other)
        cap = min(limits.values())
        limited_by = min(limits, key=limits.get)

        # deposits for posting the results, then profit for the whole batch: the best number of crafts
        ahead = 0
        dep = 0.0
        if sell_to == "AH":
            _comp, ahead = m.competitor_price(key)
            dep = _deposit(oi, items, s, False)
        totals = craft_totals(batch[:cap], value, out_qty, s, dep, ahead, rate)
        crafts = 0
        for k, (t, _lost) in enumerate(totals, 1):
            if not crafts or t > totals[crafts - 1][0] + 1e-9:
                crafts = k
        if 0 < crafts < cap:
            nxt, per, _steps = batch[crafts]
            if value - nxt <= 0:  # yours are used up: bought, the next craft makes nothing
                gone = next((rid for rid, q in r["reagents"] if model.owned.get(rid) and per[rid][1] < q), None)
                limited_by = f"your {names[gone]}" if gone else "your materials"
            else:  # more would wait longer to sell: their deposits cost more than they make
                limited_by = "deposit risk"
        use = batch[:max(1, crafts)]
        cost = sum(c for c, _per, _steps in use) / len(use)
        total, dep_loss = totals[crafts - 1] if crafts else (0, 0.0)
        units_out = crafts * out_qty
        profit = total / crafts if crafts else value - cost
        roi = profit / cost if cost else None
        if profit <= 0:
            skipped["not profitable"] += 1
            continue
        if (roi is not None and roi < min_roi) or (total < min_profit and crafts > 0):
            # profitable, just below the user's minimums: say so (and show the best of them)
            skipped["below your minimums"] += 1
            if total > best_filtered.get("total_profit", 0):
                best_filtered.update(recipe=r["name"], total_profit=round(total), roi=roi)
            continue

        # the materials of one craft (on average over the batch): what each costs, how many of
        # yours, where the rest comes from
        reagents, raw_value = [], 0.0
        for rid, q in r["reagents"]:
            spent = sum(per[rid][0] for _c, per, _steps in use)
            mine = sum(per[rid][1] for _c, per, _steps in use)
            units = q * len(use)
            raw = model.raw_value(rid)
            raw_value += raw * q
            src = "Own" if mine >= units - 1e-9 else use[-1][1][rid][2]
            reagents.append({**item_ref(rid), "qty": q, "unit_cost": round(spent / units), "source": src,
                             "raw_value": round(raw), "owned": model.owned.get(rid, 0),
                             "own_used": math.ceil(mine - 1e-6), "gatherable": rid in GATHERABLE})
            if src == "Vendor" and rid in model.seen:
                reagents[-1]["seen"] = True  # the price you saw at a merchant in game

        # where it's learned: a trainer, a quest, with the profession, or an item (of every item that
        # teaches it, the cheapest listed one, else the one with a known source)
        learn = meta.get("learn") or {}
        teach_info = None
        if not is_known and learn.get("how") in (None, "item"):
            choices = learn.get("items") or ([learn["item"]] if learn.get("item") else [])
            if not learn:
                choices = [meta["teach_item"]] if meta.get("teach_item") else []
            priced = [(m.min_price(str(i)), i) for i in choices]
            priced = sorted((p, i) for p, i in priced if p)
            teach = priced[0][1] if priced else (learn.get("item") or (choices[0] if choices else None))
            if teach:
                teach_info = {**item_ref(teach), "price": m.min_price(str(teach)),
                              "where": learn.get("where") if teach == learn.get("item") else None}
        # what to get for this many crafts, step by step (merged per item and kind)
        materials = model.merge_steps(use) if crafts else []
        spd = m.sold_per_day.get(key) if sell_to == "AH" else None
        row = _base(key, oi, items)
        prof = professions_by_id.get(r["profession_id"], {})
        row.update({
            "recipe_id": r["id"], "recipe": r["name"], "profession": prof.get("name"),
            "category": r["category"], "required_skill": req, "skill_exact": bool(learn.get("exact")),
            "known": is_known,
            "out_qty": out_qty, "cost": round(cost), "sell_price": auctions.copper(sell) if sell else None,
            "sell_to": sell_to, "bop": bop, "value": round(value), "profit": round(profit), "roi": roi,
            "crafts": crafts, "limited_by": limited_by, "total_profit": round(total),
            "deposit": round(dep_loss), "sold_per_day": spd, "listed": listed, "queue_ahead": ahead,
            "days_to_sell": _days_to_sell(ahead + units_out, rate if rate is not None else spd) if sell_to == "AH" else None,
            "hist_value": m.hist.get(key), "sold_price": m.sold_price.get(key), "reagents": reagents,
            "raw_value": round(raw_value), "vs_raw": round(value - raw_value),
            "deposit_reserve": round(units_out * dep) if sell_to == "AH" else 0,
            **(_demand_fields(m, key, value / out_qty, ahead) if sell_to == "AH" else {}),
            "uses_own": any(rg["own_used"] for rg in reagents),
            "cooldown_h": cd or None, "cooldown_group": meta.get("cooldown_group"),
            "station": meta.get("station"), "teach_item": teach_info,
            "learn": None if is_known else staticdata.learn_text(learn),
            "materials": materials,
            "verified": sell_to == "Vendor" or evidence == "sold",
            **(_evidence_fields(m, key) if sell_to == "AH" else {}),
        })
        out.append(row)
    out.sort(key=lambda r: (r["total_profit"], r["profit"]), reverse=True)
    return _clean(out), {"craftable": len(craftable), "skipped": dict(skipped),
                         "best_below_minimum": best_filtered or None}


# ---- 5. WoW: Forever markets: Waylaid Crates -> Merchant's Favor, disenchanting, writs -------

_FOREVER = None


def forever_data():
    global _FOREVER
    if _FOREVER is None:
        import json
        _FOREVER = json.loads(config.FOREVER_DATA_PATH.read_text())
    return _FOREVER


def crates(m, items, s, model):
    """Cheapest Merchant's Favor: for each Waylaid Crate, the cheapest way to fill it (buy,
    vendor or craft the bundle) plus the crate itself, minus the silver the turn-in pays,
    per point of Favor earned."""
    data = forever_data()["crates"]
    out = []
    for c in data["types"]:
        favor, silver = data["reward"][c["kind"]][c["tier"]]
        key = str(c["id"])
        options = []
        for b in c["bundles"]:
            total, src = model.cost_of(b["item"], b["qty"])  # your own first, the rest bought (D7)
            uc = total / b["qty"] if total else None
            it = items.get(b["item"]) or {}
            options.append({"item_id": b["item"], "name": it.get("name") or b["name"],
                            "quality": it.get("quality") or "COMMON", "qty": b["qty"],
                            "unit_cost": round(uc) if uc else None, "cost": round(total) if uc else None,
                            "source": src or "not listed"})
        priced = sorted((o for o in options if o["cost"]), key=lambda o: o["cost"])
        if not priced:
            continue
        best = priced[0]
        crate_price = m.min_price(key)
        own = best["cost"] - silver
        row = _base(key, c["id"], items)
        row.update({
            "name": c["name"], "tier": c["tier"], "kind": c["kind"], "favor": favor, "silver": silver,
            "crate_price": crate_price, "crate_listed": m.quantity(key), "best": best,
            "bundles": priced + [o for o in options if not o["cost"]],
            "cost_own_crate": own, "per_favor_own": own / favor,
            "cost_with_crate": own + crate_price if crate_price else None,
            "per_favor": (own + crate_price) / favor if crate_price else None,
        })
        out.append(row)
    out.sort(key=lambda r: r["per_favor"] if r["per_favor"] is not None else 1e18)
    return out


def _de_outcomes(quality, is_weapon, ilvl):
    """[(material id, chance 0-1, average quantity)] for disenchanting one item."""
    de = forever_data()["disenchant"]
    if quality == "UNCOMMON":
        for lo, hi, dust, dmin, dmax, ess, emin, emax, shard, armor, weapon in de["uncommon"]:
            if lo <= ilvl <= hi:
                pd, pe, ps = weapon if is_weapon else armor
                out = [(dust, pd / 100, (dmin + dmax) / 2), (ess, pe / 100, (emin + emax) / 2)]
                if shard and ps:
                    out.append((shard, ps / 100, 1))
                return out
    elif quality == "RARE":
        for lo, hi, shard in de["rare"]:
            if lo <= ilvl <= hi:
                nx = de["rare_nexus_chance"]
                if ilvl >= nx["min_ilvl"]:
                    return [(shard, 1 - nx["chance"], 1), (nx["item"], nx["chance"], 1)]
                return [(shard, 1.0, 1)]
    elif quality == "EPIC":
        for lo, hi, mat, qmin, qmax in de["epic"]:
            if lo <= ilvl <= hi:
                return [(mat, 1.0, (qmin + qmax) / 2)]
    return []


def disenchant(m, items, s, cut, no_disenchant=frozenset()):
    """Green, blue and purple gear listed for less than the enchanting materials it
    disenchants into are worth (at what buyers pay for those materials)."""
    budget, min_profit, min_roi = _filters(s)
    out = []
    for key, lad in m.ladders.items():
        if m.feed_of.get(key) != "items":
            continue
        iid = m.item_of[key]
        it = items.get(iid) or {}
        cls = (it.get("item_class") or "").lower()
        if it.get("quality") not in ("UNCOMMON", "RARE", "EPIC") or cls not in ("armor", "weapon") or not it.get("level"):
            continue
        if iid in no_disenchant:
            continue  # the game won't disenchant it (e.g. enchanter-made wands)
        outcomes = _de_outcomes(it["quality"], cls == "weapon", it["level"])
        value, parts, proven = 0.0, [], True
        for mat, chance, qty in outcomes:
            mk = str(mat)
            price = m.sold_price.get(mk) or m.mv.get(mk)
            proven = proven and mk in m.sold_price
            if not price:
                value = 0
                break
            value += chance * qty * price
            parts.append({"item_id": mat, "name": (items.get(mat) or {}).get("name") or f"Item #{mat}",
                          "chance": chance, "qty": qty, "price": round(price)})
        if not value:
            continue
        net = value * (1 - cut)  # you sell the materials on the auction house
        units = cost = 0
        price = None
        for units, cost, _i, price, _f in _walk(lad, budget, False, max_price=net / (1 + min_roi)):
            pass
        if not units:
            continue
        profit = units * net - cost
        if profit < min_profit:
            continue
        row = _base(key, iid, items)
        row.update({"item_level": it["level"], "item_class": it.get("item_class"), "units": units,
                    "buy_up_to": price, "cost": cost, "de_value": round(value), "profit": round(profit),
                    "roi": profit / cost if cost else None, "outcomes": parts, "verified": proven,
                    "gone_rate": _gone(m, key, lad[0][0])})
        out.append(row)
    out.sort(key=lambda r: r["profit"], reverse=True)
    return out


def writs(m, items, s, model):
    """Craftsman's Writs on the auction house: what it costs to buy the writ and the item it
    asks for (or craft it), against the reward (reputation + a coin pouch)."""
    w = forever_data()["writs"]
    by_name = {}
    for iid, it in items.items():
        if it.get("name"):
            by_name.setdefault(it["name"].lower(), iid)
    out = []
    for iid in list(range(w["first_id"], w["last_id"] + 1)) + [int(x) for x in w["sealed"]]:
        key = str(iid)
        if key not in m.ladders:
            continue
        it = items.get(iid) or {}
        name = it.get("name") or f"Item #{iid}"
        tier = w["sealed"].get(key)
        target_id = item_cost = src = None
        if not tier and ":" in name:
            target_id = by_name.get(name.split(":", 1)[1].strip().lower())
            if target_id:
                item_cost, src = model.unit_cost(target_id)
        writ_price = m.min_price(key)
        row = _base(key, iid, items)
        row.update({
            "writ_price": writ_price, "listed": m.quantity(key), "sealed_tier": tier,
            "target": {"item_id": target_id, "name": (items.get(target_id) or {}).get("name")} if target_id else None,
            "item_cost": round(item_cost) if item_cost else None, "item_source": src,
            "total": writ_price + (round(item_cost) if item_cost else 0) if (item_cost or tier) else None,
        })
        out.append(row)
    out.sort(key=lambda r: r["total"] if r["total"] is not None else 1e18)
    return out


# ---- where to sell: your faction's auction house or Blackwater ---------------------------

SELL_HOURS = 48  # how long a posting gets to sell in the comparison


def _post_outcome(m, key, iid, items, s, cut, blackwater, units, hours=SELL_HOURS):
    """What posting `units` at one house is likely to bring within `hours`: list price (just
    under the competition, never above what buyers really pay), how many sell (cautious sales
    rate, bursty demand, the units listed below yours go first) and the net after the cut and
    the deposits of postings that expire."""
    from . import planner
    price, ev = m.sale_price(key)
    if not price:
        return {"evidence": ev, "price": None, "listed": m.quantity(key), "listings": len(m.ladders.get(key, ())),
                "sold_per_day": m.sold_per_day.get(key), "exposure_h": round(m.exposure_h.get(key, 0), 1)}
    rate = m.rate_lower(key)
    ahead = m.queue_ahead(key, price)
    feed = m.feed_of.get(key, "items" if ":" in key else "commodities")
    sold = planner.expected_sold(units, ahead, rate or 0, m.phi.get(feed, 3.0), hours) if rate else 0.0
    dep = _deposit(iid, items, s, blackwater)
    net = price * (1 - cut)
    value = sold * net - (units - sold) * dep  # unsold units are still yours; their deposit is gone
    info = m.sold.get(key) or {}
    return {"evidence": ev, "price": auctions.copper(price), "net_unit": round(net), "cut": cut, "deposit": round(dep),
            "ahead": ahead, "rate": round(rate, 2) if rate is not None else None,
            "sold_per_day": m.sold_per_day.get(key), "sold_price": m.sold_price.get(key),
            "sales": info.get("events", 0), "units_sold": info.get("units", 0),
            "exposure_h": round(m.exposure_h.get(key, 0), 1), "listed": m.quantity(key),
            "listings": len(m.ladders.get(key, ())), "expected_sold": round(sold, 2),
            "sell_through": round(sold / units, 2) if units else 0, "value": round(value),
            "per_unit": round(value / units) if units else 0}


def money_text(c):
    """Copper as 1g 23s 45c (the way the game writes it)."""
    c = int(round(c or 0))
    sign, c = ("-" if c < 0 else ""), abs(c)
    g, sv, cc = c // 10000, c // 100 % 100, c % 100
    parts = ([f"{g}g"] if g else []) + ([f"{sv}s"] if sv else []) + ([f"{cc}c"] if cc or not (g or sv) else [])
    return sign + " ".join(parts)


def sell_where(markets, items, s, key, units=1, faction_name="Horde"):
    """Is it worth selling at Blackwater? Compares one posting of `units` at your faction's
    house and at Blackwater (do Blackwater auctions of this item actually sell, at what price,
    after its bigger cut and deposit), and shows the other faction's price for context:
    Blackwater's buyers are mostly the other faction, so its prices cap Blackwater's."""
    iid = int(str(key).split(":")[0])
    home, bw, other = markets.get("home"), markets.get("blackwater"), markets.get("other")
    out = {"units": units, "hours": SELL_HOURS}
    if home:
        out["home"] = _post_outcome(home, key, iid, items, s, s["faction_cut"], False, units)
    if bw:
        out["blackwater"] = _post_outcome(bw, key, iid, items, s, s["blackwater_cut"], True, units)
    if other:
        out["other"] = {"price": other.mv.get(key), "min_price": other.min_price(key), "listed": other.quantity(key),
                        "sold_per_day": other.sold_per_day.get(key), "sold_price": other.sold_price.get(key),
                        "evidence": other.evidence(key)}
    h, b = out.get("home") or {}, out.get("blackwater") or {}
    hv, bv = h.get("value"), b.get("value")
    if b.get("evidence") == "no-sales":
        verdict, tone = (f"Don't bother with Blackwater: it was listed there for {round(b.get('exposure_h') or 0)}h "
                         f"and nobody bought it."), "bad"
    elif b.get("price") is None or not b.get("rate"):
        verdict, tone = ("Blackwater: no proven sales of this item yet, so there's no telling whether it sells "
                         "there. Sell at the " + faction_name + " auction house."), "neutral"
    elif hv is None or (h.get("rate") or 0) == 0:
        verdict, tone = (f"Blackwater: it does sell there (about {b['sold_per_day']:.1f} a day at "
                         f"~{money_text(b['price'])}) and not at the {faction_name} auction house."), "good"
    elif bv > hv * 1.05 and bv - hv >= 100:
        verdict, tone = (f"Worth selling at Blackwater: expect {money_text(bv)} there vs {money_text(hv)} at the "
                         f"{faction_name} auction house within {SELL_HOURS}h, after its {round(s['blackwater_cut'] * 100)}% "
                         f"cut and deposit."), "good"
    else:
        verdict, tone = (f"Sell at the {faction_name} auction house: expect {money_text(hv)} there vs "
                         f"{money_text(bv)} at Blackwater within {SELL_HOURS}h (Blackwater takes "
                         f"{round(s['blackwater_cut'] * 100)}% and a bigger deposit)."), "neutral"
    out["verdict"], out["tone"] = verdict, tone
    return out

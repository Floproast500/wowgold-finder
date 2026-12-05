"""A fake Blizzard API + wago.tools server with a simulated WoW Forever market.

Response shapes mirror what the community documented for the real Forever API.
The market contains planted patterns so tests (and the demo) have something to find:
  Wool Cloth dips at the end, Silk Cloth spikes, Silver Bar trends up, Earthroot swings
  daily, Brawler Gloves have one underpriced listing, Linen Cloth is listed below vendor
  price, and Copper Bar is cheaper at the Blackwater auction house.
"""
import base64
import json
import math
import time
import random
import re
from collections import Counter
import threading
import urllib.parse
from email.utils import formatdate, parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOUSES = {110: "Alliance", 111: "Alliance", 112: "Alliance", 113: "Horde", 114: "Horde", 115: "Horde",
          116: "Blackwater", 117: "Blackwater", 118: "Blackwater", 119: "Alliance", 120: "Horde",
          121: "Blackwater", 123: "Alliance", 124: "Horde", 125: "Blackwater"}
SIM_HOUSES = (111, 117)  # Normal: Alliance + Blackwater

ITEMS = {
    # id: (name, quality, sell_price, purchase_price, commodity)
    2770: ("Copper Ore", "COMMON", 5, 0, True),
    2771: ("Tin Ore", "COMMON", 6, 0, True),
    2840: ("Copper Bar", "COMMON", 10, 0, True),
    3576: ("Tin Bar", "COMMON", 25, 0, True),
    2841: ("Bronze Bar", "COMMON", 50, 0, True),
    2775: ("Silver Ore", "UNCOMMON", 75, 0, True),
    2842: ("Silver Bar", "UNCOMMON", 100, 0, True),
    2447: ("Peacebloom", "COMMON", 1, 0, True),
    765: ("Silverleaf", "COMMON", 1, 0, True),
    2449: ("Earthroot", "COMMON", 2, 0, True),
    2450: ("Briarthorn", "COMMON", 6, 0, True),
    118: ("Minor Healing Potion", "COMMON", 5, 0, True),
    858: ("Lesser Healing Potion", "COMMON", 25, 0, True),
    2454: ("Elixir of Lion's Strength", "COMMON", 5, 0, True),
    3371: ("Empty Vial", "COMMON", 1, 4, True),
    2589: ("Linen Cloth", "COMMON", 13, 0, True),
    2592: ("Wool Cloth", "COMMON", 33, 0, True),
    4306: ("Silk Cloth", "COMMON", 150, 0, True),
    720: ("Brawler Gloves", "RARE", 4000, 0, False),
    159: ("Refreshing Spring Water", "COMMON", 1, 25, True),  # vendor sells it for 25c
    9303: ("Recipe: Transmute Tin to Silver", "UNCOMMON", 250, 0, False),
    3818: ("Fadeleaf", "COMMON", 10, 0, True),
    2075: ("Priest's Mace", "UNCOMMON", 600, 0, False),
}
MISSING_IN_FOREVER = {720}  # 404 in static-forever, found in static-classic1x
# quests the API knows rewards for (forever-db lacks them): /data/wow/quest/<id>
QUESTS = {7001: {"experience": 1250, "money": {"value": 900}, "items": {"items": [{"item": {"id": 2589}}]}}}

# base price (copper), units posted per hour, pattern
MARKET = {
    2770: (30, 60, None), 2771: (35, 50, None), 2840: (45, 50, None), 3576: (55, 40, None),
    2841: (160, 30, None), 2775: (300, 20, None), 2842: (420, 15, "uptrend"),
    2447: (18, 80, None), 765: (14, 80, None), 2449: (40, 50, "daily"), 2450: (30, 40, None),
    118: (110, 25, None), 858: (300, 15, None), 2454: (130, 10, None),
    2589: (40, 120, "vendorflip"), 2592: (120, 80, "dip"), 4306: (400, 60, "spike"),
    720: (85000, 2, "underpriced"), 2075: (12000, 2, None),
    # listed at Blackwater for 10x and never bought: arbitrage must ignore them
    159: (20, 40, "nosell_bw"), 3818: (50, 40, "nosell_bw"), 9303: (5000, 1, None),
}

PROFESSIONS = {
    186: ("Mining", "PRIMARY", [(2946, "Mining")]),
    171: ("Alchemy", "PRIMARY", [(2943, "Alchemy")]),
    164: ("Blacksmithing", "PRIMARY", [(2940, "Blacksmithing")]),
    185: ("Cooking", "SECONDARY", [(2939, "Cooking")]),
    999: ("Test Profession", "PRIMARY", []),
}
RECIPES = {
    # id: (profession, tier, category, name, crafted, qty, reagents, (min_rank, yellow, gray))
    3324: (186, 2946, "Smelting", "Smelt Copper", 2840, 1, [(2770, 1)], (1, 25, 70)),
    1848: (186, 2946, "Smelting", "Smelt Tin", 3576, 1, [(2771, 1)], (1, 50, 75)),
    1600: (186, 2946, "Smelting", "Smelt Bronze", 2841, 2, [(2840, 1), (3576, 1)], (1, 65, 115)),
    1599: (186, 2946, "Smelting", "Smelt Silver", 2842, 1, [(2775, 1)], (1, 100, 125)),
    1377: (171, 2943, "Potions", "Minor Healing Potion", 118, 1, [(2447, 1), (765, 1), (3371, 1)], (1, 55, 95)),
    1385: (171, 2943, "Potions", "Lesser Healing Potion", 858, 1, [(118, 1), (2450, 1), (3371, 1)], (1, 85, 125)),
    1378: (171, 2943, "Elixirs", "Elixir of Lion's Strength", 2454, 1, [(2449, 1), (765, 1), (3371, 1)], (1, 55, 95)),
    9001: (171, 2943, "Elixirs", "Elixir of Very High Skill", 2454, 1, [(2449, 1)], (1, 280, 300)),
    9200: (171, 2943, "Transmutes", "Transmute: Tin to Silver", 2842, 1, [(3576, 2)], (1, 150, 175)),
}

CHARACTER = {"slug": "brumboldt-doomlet", "name": "Brumboldt", "surname": "Doomlet",
             "faction": "ALLIANCE", "ruleset": 2, "level": 34,
             "professions": {186: (108, [3324, 1848, 1600]), 171: (90, [1377])}}


def time_left(hours):
    if hours < 0.5:
        return "SHORT"
    if hours < 2:
        return "MEDIUM"
    if hours < 12:
        return "LONG"
    return "VERY_LONG"


class Sim:
    """Persistent auctions that age, sell and get reposted every simulated hour."""

    def __init__(self, start_ts, hours_total=72, seed=7):
        self.rng = random.Random(seed)
        self.ts = start_ts
        self.hour = 0
        self.hours_total = hours_total
        self.next_id = 1_000_000
        self.pool = {h: {} for h in SIM_HOUSES}
        self.bought = Counter()  # ground truth: (house, item) -> units really bought
        self.paid = Counter()    # ...and copper paid
        for _ in range(12):  # warm up so there is a full book
            self._post(warm=True)
        self.lock = threading.Lock()

    def price(self, iid, house):
        base, _n, pattern = MARKET[iid]
        h, end = self.hour, self.hours_total
        f = 1.0
        if pattern == "uptrend":
            f = 1.07 ** (h / 24)
        elif pattern == "daily":
            f = 1 + 0.3 * math.sin(2 * math.pi * ((self.ts // 3600) % 24) / 24)
        elif pattern == "dip" and h >= end - 6:
            f = 0.6
        elif pattern == "spike" and h >= end - 2:
            f = 1.5
        if house == 117:  # Blackwater: Copper Bar is cheap there, everything a bit pricier
            f *= 0.4 if iid == 2840 else 1.08
        return max(1, int(base * f * self.rng.uniform(0.95, 1.08)))

    def _post(self, warm=False):
        for house in SIM_HOUSES:
            for iid, (_b, per_hour, pattern) in MARKET.items():
                n = per_hour if ITEMS[iid][4] else per_hour
                if house == 117:
                    n = max(1, n // 4)
                    if pattern == "nosell_bw":
                        if not any(a["iid"] == iid for a in self.pool[house].values()):
                            for _ in range(4):
                                self.next_id += 1
                                self.pool[house][self.next_id] = {
                                    "iid": iid, "qty": 20, "unit": MARKET[iid][0] * 10,
                                    "hours": 10_000, "nosell": True}
                        continue
                for _ in range(max(1, n // (4 if ITEMS[iid][4] else 1))):
                    qty = self.rng.choice((1, 5, 10, 20)) if ITEMS[iid][4] else 1
                    self.next_id += 1
                    self.pool[house][self.next_id] = {
                        "iid": iid, "qty": qty, "unit": self.price(iid, house),
                        "hours": self.rng.choice((12, 24, 48)) - (self.rng.uniform(0, 11) if warm else 0),
                    }

    def step(self):
        with self.lock:
            self.ts += 3600
            self.hour += 1
            for house, pool in self.pool.items():
                for aid in list(pool):
                    a = pool[aid]
                    if a.get("nosell") or a.get("bot"):
                        continue
                    a["hours"] -= 1
                    if a["hours"] <= 0:
                        del pool[aid]
                self._buyers(house)
                self._bots(house)
            if self.hour == self.hours_total - 2:
                # someone buys out every Silk Cloth: the market resets 50% higher
                for pool in self.pool.values():
                    for aid in [a for a, x in pool.items() if x["iid"] == 4306]:
                        del pool[aid]
            self._post()
            if self.hour >= self.hours_total - 1:
                self._plant_final()

    def _buyers(self, house):
        """Real demand: buyers take the cheapest units first (partial stacks for goods) and
        won't pay more than ~1.4x what the item is worth. Records the ground truth."""
        pool = self.pool[house]
        for iid, (base, per_hour, pattern) in MARKET.items():
            stack = ITEMS[iid][4]
            supply = (per_hour // 4) * 9 if stack else per_hour  # units posted per hour
            if house == 117:
                supply = max(1, supply // 4)
            demand = supply * self.rng.uniform(0.4, 1.0) if stack else (1 if self.rng.random() < 0.3 else 0)
            limit = self.price(iid, house) * 1.4
            book = sorted(((a["unit"], aid) for aid, a in pool.items()
                           if a["iid"] == iid and not a.get("nosell")), key=lambda x: x)
            for unit, aid in book:
                if demand <= 0 or unit > limit:
                    break
                a = pool[aid]
                take = min(a["qty"], int(demand) if stack else 1) or 1
                a["qty"] -= take
                demand -= take
                self.bought[(house, iid)] += take
                self.paid[(house, iid)] += take * unit
                if a["qty"] <= 0:
                    del pool[aid]

    def _bots(self, house):
        """Sellers who cancel and repost, which must never be mistaken for sales."""
        pool = self.pool[house]
        if house == 111:
            # undercut bot on Briarthorn: 3 stacks, cancelled and reposted 1c under the cheapest
            # other listing every hour (after buyers may have taken part of a stack)
            mine = [aid for aid, a in pool.items() if a.get("bot") == "undercut"]
            others = [a["unit"] for a in pool.values() if a["iid"] == 2450 and not a.get("bot")]
            target = (min(others) - 1) if others else MARKET[2450][0]
            qtys = [pool[aid]["qty"] for aid in mine] or [10, 10, 10]
            for aid in mine:
                del pool[aid]
            for q in qtys:
                self.next_id += 1
                pool[self.next_id] = {"iid": 2450, "qty": q, "unit": max(1, target), "hours": 24, "bot": "undercut"}
        if house == 117 and self.hour % 2 == 0:
            # Blackwater: one seller re-lists an overpriced Fadeleaf stack (10x) every 2 hours,
            # changing the size every third time so it doesn't look like the same stack
            for aid in [aid for aid, a in pool.items() if a.get("bot") == "overpriced"]:
                del pool[aid]
            self.next_id += 1
            qty = 19 if self.hour % 6 == 0 else 20
            pool[self.next_id] = {"iid": 3818, "qty": qty, "unit": MARKET[3818][0] * 10, "hours": 24,
                                  "bot": "overpriced"}
            # ...and a lone overpriced mace (gear) that is cancelled and re-posted
            for aid in [aid for aid, a in pool.items() if a.get("bot") == "mace"]:
                del pool[aid]
            self.next_id += 1
            pool[self.next_id] = {"iid": 2075, "qty": 1, "unit": MARKET[2075][0] * 8, "hours": 24,
                                  "bot": "mace", "bonus": [9999]}

    def _plant_final(self):
        """Listings that make clean flip / vendor-flip opportunities in the last snapshot."""
        home = self.pool[111]
        for aid in [a for a, x in home.items() if x["iid"] in (720, 2589) and x.get("planted")]:
            del home[aid]
        self.next_id += 1
        home[self.next_id] = {"iid": 720, "qty": 1, "unit": 20000, "hours": 40, "planted": True}
        for _ in range(3):
            self.next_id += 1
            home[self.next_id] = {"iid": 2589, "qty": 20, "unit": 5, "hours": 40, "planted": True}

    def auctions(self, house, commodities):
        with self.lock:
            out = []
            for aid, a in self.pool.get(house, {}).items():
                if ITEMS[a["iid"]][4] != commodities:
                    continue
                row = {"id": aid, "item": {"id": a["iid"]}, "quantity": a["qty"], "time_left": time_left(a["hours"])}
                if commodities:
                    row["unit_price"] = a["unit"]
                else:
                    row["buyout"] = a["unit"] * a["qty"]
                    if a["iid"] == 2075:
                        row["item"]["bonus_lists"] = a.get("bonus") or [6, 1702]
                out.append(row)
            return out


def item_json(iid):
    name, quality, sell, buy, stack = ITEMS[iid]
    return {"id": iid, "name": name, "quality": {"type": quality, "name": quality.title()}, "level": 10,
            "required_level": 0, "item_class": {"name": "Trade Goods"}, "item_subclass": {"name": "Misc"},
            "sell_price": sell, "purchase_price": buy, "purchase_quantity": 1, "is_stackable": stack,
            "preview_item": {"binding": {"type": "ON_EQUIP"}} if not stack else {}}


class FakeHandler(BaseHTTPRequestHandler):
    sim: Sim = None
    requests = 0
    # OAuth behaviour (tests can tighten these): tokens expire after TOKEN_TTL seconds,
    # requests with an expired/revoked/unknown token get 401, and only the client
    # credentials in VALID_CLIENTS (None = any) can get a token.
    TOKEN_TTL = 86399
    VALID_CLIENTS = None
    tokens = {}            # token -> (client_id, expires_at)
    issued = []            # [(client_id, token, ts)]
    rejected = 0           # 401s for bad tokens
    revoked = 0            # tokens revoked by the client (rotation before expiry)
    lock = threading.Lock()
    # fault injection: {path substring: [mode, times]}; mode "truncate" (connection cut
    # mid-body) or an HTTP status like 500
    faults = {}

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200, last_modified=None):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        if last_modified:
            self.send_header("Last-Modified", formatdate(last_modified, usegmt=True))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _text(self, text, ctype="text/csv"):
        body = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        FakeHandler.requests += 1
        if self.path.startswith("/token"):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            auth = self.headers.get("Authorization") or ""
            if not auth.startswith("Basic "):
                return self._json({"error": "unauthorized"}, 401)
            client_id, _, secret = base64.b64decode(auth[6:]).decode().partition(":")
            cls = FakeHandler
            if cls.VALID_CLIENTS is not None and (client_id, secret) not in cls.VALID_CLIENTS:
                return self._json({"error": "invalid_client"}, 401)
            with cls.lock:
                # like Blizzard: while this client's token is still valid, hand back the SAME token
                # (and still claim the full lifetime)
                now = time.time()
                token = next((t for t, (c, exp) in cls.tokens.items() if c == client_id and exp > now), None)
                if token is None:
                    token = f"tok-{len(cls.issued) + 1}"
                    cls.tokens[token] = (client_id, now + cls.TOKEN_TTL)
                    cls.issued.append((client_id, token, now))
            return self._json({"access_token": token, "token_type": "bearer", "expires_in": cls.TOKEN_TTL})
        if self.path.startswith("/check_token") or self.path.startswith("/revoke"):
            n = int(self.headers.get("Content-Length") or 0)
            form = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode()))
            tok = form.get("token")
            with FakeHandler.lock:
                entry = FakeHandler.tokens.get(tok)
                if self.path.startswith("/revoke"):
                    FakeHandler.tokens.pop(tok, None)
                    FakeHandler.revoked += 1
                    body = b""
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            if not entry or entry[1] <= time.time():
                return self._json({"error": "invalid_token"}, 400)
            return self._json({"client_id": entry[0], "exp": int(entry[1]), "scope": []})
        self._json({}, 404)

    @classmethod
    def revoke_all(cls):
        with cls.lock:
            cls.tokens.clear()

    def _token_ok(self):
        auth = self.headers.get("Authorization") or ""
        tok = auth[7:] if auth.startswith("Bearer ") else None
        with FakeHandler.lock:
            entry = FakeHandler.tokens.get(tok)
            ok = entry is not None and entry[1] > time.time()
            if not ok:
                FakeHandler.rejected += 1
        return ok

    def do_GET(self):
        FakeHandler.requests += 1
        url = urllib.parse.urlparse(self.path)
        qs = dict(urllib.parse.parse_qsl(url.query))
        p, ns = url.path, qs.get("namespace", "")
        if p == "/api/builds":
            return self._json({"wowf": [{"product": "wowf", "version": "1.60.1.71139"}]})
        extra = {  # other client tables (spell id = recipe id + 5000)
            "/db2/SpellCooldowns/csv": "ID,DifficultyID,CategoryRecoveryTime,RecoveryTime,StartRecoveryTime,AuraSpellID,SpellID\n1,0,169200000,0,0,0,14200\n",
            "/db2/SpellCategories/csv": "ID,DifficultyID,Category,DefenseType,DiminishType,DispelType,Mechanic,PreventionType,StartRecoveryCategory,ChargeCategory,SpellID\n1,0,310,0,0,0,0,0,0,0,14200\n",
            "/db2/SpellCategory/csv": "ID,Name_lang,Flags,UsesPerWeek,MaxCharges,ChargeRecoveryTime,TypeMask\n310,Transmute - Alchemy,0,0,0,0,0\n",
            "/db2/SpellCastingRequirements/csv": "ID,SpellID,FacingCasterFlags,MinFactionID,MinReputation,RequiredAreasID,RequiredAuraVision,RequiresSpellFocus\n1,8324,0,0,0,0,0,3\n",
            "/db2/SpellFocusObject/csv": "ID,Name_lang\n3,Forge\n",
            "/db2/ItemEffect/csv": "ID,LegacySlotIndex,TriggerType,Charges,CoolDownMSec,CategoryCoolDownMSec,SpellCategoryID,SpellID,ChrSpecializationID,PlayerConditionID\n500,1,6,0,0,0,0,14200,0,0\n",
            "/db2/ItemXItemEffect/csv": "ID,ItemEffectID,ItemID\n1,500,9303\n",
            "/db2/ItemBonus/csv": "ID,Value_0,Value_1,Value_2,Value_3,ParentItemBonusListID,Type,OrderIndex\n1,14299,0,0,0,1702,5,0\n",
            "/db2/ItemNameDescription/csv": "ID,Description_lang,Color\n14299,of the Owl,0\n",
            "/db2/ItemSparse/csv": "ID,Display_lang,OverallQualityID,ItemLevel,SellPrice,BuyPrice,Bonding,Flags_0,Flags_1,RequiredSkillRank\n"
                                   "11288,Greater Magic Wand,2,23,500,0,2,32768,0,0\n"
                                   "5530,Blinding Powder,1,34,125,500,0,0,28676,0\n"
                                   "2589,Linen Cloth,1,5,13,55,0,0,-2147459068,0\n",
        }
        if p in extra:
            return self._text(extra[p])
        if p == "/db2/SkillLineAbility/csv":
            lines = ["ID,SkillLine,Spell,MinSkillLineRank,TrivialSkillLineRankHigh,TrivialSkillLineRankLow"]
            for rid, r in RECIPES.items():
                mn, yellow, gray = r[7]
                lines.append(f"{rid},{r[0]},{rid + 5000},{mn},{gray},{yellow}")
            return self._text("\n".join(lines) + "\n")
        if not self._token_ok():
            return self._json({"error": "unauthorized"}, 401)
        for frag, fault in list(FakeHandler.faults.items()):
            if frag in p and fault[1] > 0:
                fault[1] -= 1
                if fault[0] == "truncate":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "100000")
                    self.end_headers()
                    self.wfile.write(b'{"auctions": [{"id": 1, "it')
                    self.wfile.flush()
                    self.close_connection = True
                    return
                return self._json({"error": "server error"}, int(fault[0]))
        if not ns.endswith(("-forever-us", "-forever-eu")) and not ns.startswith("static-classic1x"):
            return self._json({"code": 404}, 404)
        if p.startswith("/profile/") and not ns.endswith("-us"):
            return self._json({"code": 404}, 404)  # the test character lives in the US region

        if p == "/data/wow/ruleset/index":  # live list: no Hardcore (4) yet
            return self._json({"rulesets": [{"key": {"href": "x"}, "id": i} for i in (1, 15, 3, 2)]})
        m = re.fullmatch(r"/data/wow/ruleset/(\d+)/auctions/", p)
        if m:
            return self._json({"auctions": [{"id": h, "name": f"{n} Auction House", "key": {"href": "x"}}
                                            for h, n in HOUSES.items()]})
        m = re.fullmatch(r"/data/wow/ruleset/(\d+)/auctions/(\d+)(/commodities)?", p)
        if m:
            house, commod = int(m.group(2)), bool(m.group(3))
            lm = self.sim.ts
            ims = self.headers.get("If-Modified-Since")
            if ims and int(parsedate_to_datetime(ims).timestamp()) >= lm:
                self.send_response(304)
                self.end_headers()
                return
            if commod:
                return self._json({"auctions": self.sim.auctions(house, True)}, last_modified=lm)
            body = {"id": house, "name": f"{HOUSES.get(house, '?')} Auction House", "ruleset": {"id": 2},
                    "commodities": {"href": "x"}}
            if house in self.sim.pool:
                body["auctions"] = self.sim.auctions(house, False)
            return self._json(body, last_modified=lm)
        if p == "/data/wow/profession/index":
            return self._json({"professions": [{"id": i, "name": v[0]} for i, v in PROFESSIONS.items()]})
        m = re.fullmatch(r"/data/wow/profession/(\d+)", p)
        if m and int(m.group(1)) in PROFESSIONS:
            name, typ, tiers = PROFESSIONS[int(m.group(1))]
            return self._json({"id": int(m.group(1)), "name": name, "type": {"type": typ},
                               "skill_tiers": [{"id": t, "name": n} for t, n in tiers]})
        m = re.fullmatch(r"/data/wow/profession/(\d+)/skill-tier/(\d+)", p)
        if m:
            pid, tid = int(m.group(1)), int(m.group(2))
            cats = {}
            for rid, r in RECIPES.items():
                if r[0] == pid and r[1] == tid:
                    cats.setdefault(r[2], []).append({"id": rid, "name": r[3]})
            return self._json({"id": tid, "categories": [{"name": c, "recipes": rs} for c, rs in cats.items()]})
        m = re.fullmatch(r"/data/wow/recipe/(\d+)", p)
        if m and int(m.group(1)) in RECIPES:
            rid = int(m.group(1))
            r = RECIPES[rid]
            return self._json({"id": rid, "name": r[3], "crafted_item": {"id": r[4], "name": ITEMS[r[4]][0]},
                               "crafted_quantity": {"value": r[5]},
                               "reagents": [{"reagent": {"id": i, "name": ITEMS[i][0]}, "quantity": q}
                                            for i, q in r[6]]})
        m = re.fullmatch(r"/data/wow/item/(\d+)", p)
        if m:
            iid = int(m.group(1))
            if iid not in ITEMS or (iid in MISSING_IN_FOREVER and "forever" in ns):
                return self._json({"code": 404}, 404)
            return self._json(item_json(iid))
        m = re.fullmatch(r"/data/wow/quest/(\d+)", p)
        if m:
            qid = int(m.group(1))
            return self._json({"id": qid, "rewards": QUESTS[qid]}) if qid in QUESTS else self._json({"code": 404}, 404)
        c = CHARACTER
        if p == f"/profile/wow/character/{c['slug']}":
            return self._json({"name": c["name"], "surname": c["surname"], "level": c["level"],
                               "faction": {"type": c["faction"]}, "ruleset": {"id": c["ruleset"], "name": "Normal"},
                               "character_class": {"id": 9, "name": "Warlock"}, "race": {"id": 7, "name": "Gnome"}})
        if p == f"/profile/wow/character/{c['slug']}/professions":
            prim = []
            for pid, (skill, known) in c["professions"].items():
                prim.append({"profession": {"id": pid, "name": PROFESSIONS[pid][0]},
                             "tiers": [{"skill_points": skill, "max_skill_points": 150,
                                        "tier": {"id": PROFESSIONS[pid][2][0][0], "name": PROFESSIONS[pid][0]},
                                        "known_recipes": [{"id": k, "name": RECIPES[k][3]} for k in known]}]})
            return self._json({"character": {"name": c["name"]}, "primaries": prim, "secondaries": []})
        return self._json({"code": 404, "detail": p}, 404)


def start(start_ts, hours_total=72, port=0):
    FakeHandler.sim = Sim(start_ts, hours_total)
    srv = ThreadingHTTPServer(("127.0.0.1", port), FakeHandler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, FakeHandler.sim

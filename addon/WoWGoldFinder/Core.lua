-- WoW Gold Finder: shared logic. Everything here is plain Lua (no frames), so it can be
-- tested outside the game. The app writes WoWGoldFinderData (Data.lua); we save
-- WoWGoldFinderDB (SavedVariables) for the app to read back.
local ADDON, ns = ...
ns = ns or {}
ns.name = ADDON or "WoWGoldFinder"
ns.version = "1.13.0"

local floor, max, min = math.floor, math.max, math.min

-------------------------------------------------------------------------------
-- data from the app
-------------------------------------------------------------------------------
function ns.Data()
  return WoWGoldFinderData
end

function ns.HasData()
  local d = WoWGoldFinderData
  return type(d) == "table" and type(d.prices) == "table"
end

-- {mv, sale, soldPerDay, proven(1/0), cheapest} -> table, for your faction's house (or Blackwater)
-- a value the game hides from addons (in combat or instances) counts as unknown
function ns.Plain(v)
  if issecretvalue and issecretvalue(v) then return nil end
  return v
end

-- x, y of a map position (nil when the game hides it)
function ns.XY(pos)
  if type(pos) ~= "table" and type(pos) ~= "userdata" then return nil end
  -- a position object (GetXY), or a plain {x, y} (what C_Map.GetUserWaypoint gives back)
  local x, y
  if type(pos.GetXY) == "function" then x, y = pos:GetXY() else x, y = pos.x, pos.y end
  x, y = ns.Plain(x), ns.Plain(y)
  if type(x) ~= "number" or type(y) ~= "number" then return nil end
  return x, y
end

-- an item id (2589), or an item key: "2589" or a gear variant "8215:b12733" (its own row when the
-- addon lists it; the plain id then has the cheapest variant's listing only, for tooltips)
function ns.Price(itemID, blackwater)
  local d = WoWGoldFinderData
  if not d then return nil end
  if type(itemID) == "string" and itemID:match("^%d+$") then itemID = tonumber(itemID) end
  local t = blackwater and d.bw or d.prices
  local p = t and itemID and t[itemID]
  if not p then return nil end
  -- p[4]: 1 sales seen, 2 nobody bought it (listed long, no sale), 0 neither yet; p[7]: 1 for gear
  return { mv = p[1], sale = p[2] ~= 0 and p[2] or nil, spd = p[3], proven = p[4] == 1, nobody = p[4] == 2,
           min = p[5], qty = p[6], gear = p[7] == 1 }
end

-- copper as a whole number, halves up: the one rounding (the app's auctions.copper, the web's Math.round)
function ns.Copper(c)
  if c == nil then return nil end
  return floor(c + 0.5)
end

-- what selling one unit nets after the auction house cut (or nil)
function ns.NetSale(itemID)
  local p = ns.Price(itemID)
  local d = WoWGoldFinderData
  local price = p and (p.sale or p.mv)
  if not price then return nil end
  return price * (1 - ((d and d.cut) or 0.05))
end

-- which days the prices come from (the app's hourly snapshots), and whether they're live
local LIVE_SECONDS = 2 * 3600
local PRESET_TEXT = { ["24h"] = "last 24h", ["3d"] = "last 3 days", ["7d"] = "last 7 days", custom = "your dates" }

function ns.DateSpan(a, b)
  if not a or not b then return "?" end
  local da, dbb, ma, mb = tonumber(date("%d", a)), tonumber(date("%d", b)), date("%b", a), date("%b", b)
  if ma == mb and da == dbb then return string.format("%d %s %s-%s", da, ma, date("%H:%M", a), date("%H:%M", b)) end
  if ma == mb and date("%Y", a) == date("%Y", b) then return string.format("%d-%d %s", da, dbb, mb) end
  return string.format("%d %s - %d %s", da, ma, dbb, mb)
end

-- how old the prices are, in seconds (nil: no data). One rule everywhere, the app's too
-- (app.provenance): your faction's house's newest snapshot, the one every price is read from
function ns.PriceAgeSeconds(now)
  local d = WoWGoldFinderData
  if not d then return nil end
  local newest = (d.range and d.range.newest) or d.snapshot
  if not newest or newest <= 0 then return nil end
  return (now or time()) - newest
end

-- live: under LIVE_SECONDS old (the app's config.LIVE_SECONDS)
function ns.IsLive(now)
  local age = ns.PriceAgeSeconds(now)
  return age ~= nil and age < LIVE_SECONDS
end

-- one line for the window header: "prices 2-5 Dec, newest 40 min ago" or, when old, "not live"
function ns.RangeText(now)
  now = now or time()
  local d = WoWGoldFinderData
  local r = d and d.range
  if not r or not r.to then
    local age = ns.DataAgeHours(now)
    if not age then return nil end
    if ns.PricesOld(now) then return string.format("|cffff9933prices %s old|r", ns.Hours(age)) end
    return string.format("prices from %s ago", age < 1 and "under an hour" or (ns.Hours(age):gsub("~", "")))
  end
  local age = ns.PriceAgeSeconds(now) or (now - r.to)
  local filt = PRESET_TEXT[r.preset or "all"]
  local text = string.format("prices %s%s", ns.DateSpan(r.from, r.to), filt and (" (" .. filt .. ")") or "")
  if not ns.IsLive(now) then
    return string.format("|cffff9933%s: not live, newest %s old|r", text, (ns.Hours(age / 3600):gsub("~", "")))
  end
  return string.format("%s, newest %s ago", text, age < 3600 and "under an hour" or (ns.Hours(age / 3600):gsub("~", "")))
end

-- the header's tooltip: source, days, snapshots per auction house, live or not
function ns.RangeLines(now)
  now = now or time()
  local d = WoWGoldFinderData or {}
  local r = d.range
  if not r or not r.to then
    return { "Prices", "From the app's data, written " .. ns.Hours(((now - (d.generated or now)) / 3600)) .. " ago.",
      ns.PricesOld(now) and "|cffff9933Old prices.|r Click to load the app's newest." or nil }
  end
  local labels = (d.charts and d.charts.labels) or { home = "Your faction's AH", other = "The other faction's AH", blackwater = "Blackwater AH" }
  local lines = { "Where these prices come from" }
  lines[#lines + 1] = string.format("%s: hourly snapshots from %s to %s.", r.source or "Blizzard auction house API",
    date("%d %b %Y %H:%M", r.from), date("%d %b %Y %H:%M", r.to))
  if r.shared then lines[#lines + 1] = "Shared prices: last hour " .. date("%H:%M", r.shared) end
  for _, h in ipairs({ "home", "other", "blackwater" }) do
    if r.snaps and r.snaps[h] then lines[#lines + 1] = string.format("%s: %d snapshots", labels[h] or h, r.snaps[h]) end
  end
  if PRESET_TEXT[r.preset or "all"] then
    lines[#lines + 1] = string.format("History limited to %s (Prices from, in Settings).", PRESET_TEXT[r.preset])
  end
  if not ns.IsLive(now) then
    lines[#lines + 1] = string.format("|cffff9933Not live: the newest snapshot is %s old.|r Click to load the app's newest.",
      (ns.Hours((ns.PriceAgeSeconds(now) or (now - r.to)) / 3600):gsub("~", "")))
  end
  lines[#lines + 1] = "What's listed right now always comes from the newest snapshot (or your last scan at an auction house)."
  return lines
end

function ns.DataAgeHours(now)
  local age = ns.PriceAgeSeconds(now)
  return age and age / 3600
end

-- are the app's prices old? One rule everywhere (the header, the tooltips, creature values, the
-- app): not live (ns.IsLive). -> their age in hours, or nil
function ns.PricesOld(now)
  local age = ns.DataAgeHours(now)
  if age and not ns.IsLive(now) then return age end
  return nil
end

-- seconds a kill takes (the app's farming.kill_seconds): the fight, then looting (and skinning) and
-- the walk to the next creature, plus rest. measured: your fights as the addon timed them
-- ({downtime = seconds between kills}); a measured_walk of that downtime is taken as the walk, and
-- each creature adds its own walk instead. Without it, rest takes `rest` of your time.
function ns.KillSeconds(fight, handling, walk, measured, rest, measuredWalk)
  if measured then
    return fight + max(handling, (measured.downtime or 0) - (measuredWalk or 6)) + walk
  end
  return (fight + handling + walk) / (1 - (rest or 0.25))
end

-- "typical cheapest price" of a sorted {{price, qty}} ladder, the app's rule exactly (auctions.market_value):
-- the average of the cheapest 15-30% of units (stopping at a 20% price jump), without prices beyond 1.5
-- standard deviations, and no more than 3x the cheapest for gear ("items"), 10x for goods ("commodities")
local MV_CHEAPEST_CAP = { items = 3, commodities = 10 }
function ns.MarketValue(ladder, feed)
  local total = 0
  for _, l in ipairs(ladder) do total = total + l[2] end
  if total == 0 then return nil end
  local lo, hi = 0.15 * total, 0.30 * total
  local picked, cum, prev = {}, 0, nil
  for _, l in ipairs(ladder) do
    if #picked > 0 and cum >= hi then break end
    if #picked > 0 and cum >= lo and l[1] > prev * 1.2 then break end
    picked[#picked + 1] = l
    cum, prev = cum + l[2], l[1]
  end
  local n, sum = 0, 0
  for _, l in ipairs(picked) do n, sum = n + l[2], sum + l[1] * l[2] end
  local mean = sum / n
  local var = 0
  for _, l in ipairs(picked) do var = var + l[2] * (l[1] - mean) ^ 2 end
  local sd = math.sqrt(var / n)
  local kn, ks = 0, 0
  for _, l in ipairs(picked) do
    if math.abs(l[1] - mean) <= 1.5 * sd then kn, ks = kn + l[2], ks + l[1] * l[2] end
  end
  if kn == 0 then kn, ks = n, sum end
  local mv = ns.Copper(ks / kn)
  local cap = MV_CHEAPEST_CAP[feed or ""]
  return cap and min(mv, cap * ladder[1][1]) or mv
end

function ns.UnitsAtOrUnder(ladder, price)
  local units = 0
  for _, l in ipairs(ladder) do
    if l[1] > price then break end
    units = units + l[2]
  end
  return units
end

-------------------------------------------------------------------------------
-- formatting
-------------------------------------------------------------------------------
local GOLD, SILVER, COPPER = "|cffffd700g|r", "|cffc7c7cfs|r", "|cffeda55fc|r"

function ns.Money(c, plain)
  if c == nil then return "-" end
  c = ns.Copper(c)
  local sign = ""
  if c < 0 then sign, c = "-", -c end
  local g, s, cc = floor(c / 10000), floor((c % 10000) / 100), c % 100
  local G, S, C = GOLD, SILVER, COPPER
  if plain then G, S, C = "g", "s", "c" end
  if g > 0 then return string.format("%s%d%s %d%s", sign, g, G, s, S) end
  if s > 0 then return string.format("%s%d%s %d%s", sign, s, S, cc, C) end
  return string.format("%s%d%s", sign, cc, C)
end

-- "1g 20s", "45s", "3c", "1.5" (gold) or "12" -> copper (nil if it isn't an amount)
function ns.ParseMoney(text)
  text = (text or ""):lower():gsub("%s+", "")
  if text == "" then return nil end
  local plain = tonumber(text)
  if plain then return plain >= 0 and floor(plain * 10000 + 0.5) or nil end
  local total, rest = 0, text
  for _, unit in ipairs({ { "g", 10000 }, { "s", 100 }, { "c", 1 } }) do
    local n, after = rest:match("^(%d+%.?%d*)" .. unit[1] .. "(.*)$")
    if n then total, rest = total + tonumber(n) * unit[2], after end
  end
  if rest ~= "" then return nil end
  return floor(total + 0.5)
end

-- how long and how long ago: one format with the app's (wowgold/timefmt.py) and the web page's
-- "just now", "5 min ago", "3h ago", "2 days ago" (whole minutes, hours, days gone by)
function ns.Ago(ts, now)
  if not ts then return "" end
  local s = math.max(0, (now or time()) - ts)
  if s < 60 then return "just now" end
  if s < 3600 then return string.format("%d min ago", floor(s / 60)) end
  if s < 2 * 86400 then return string.format("%dh ago", floor(s / 3600)) end
  return string.format("%d days ago", floor(s / 86400))
end

-- "45 min", "1h 12m": rounded to the minute first (59.6 is "1h 0m", never "1h 60m")
function ns.Minutes(m)
  if not m then return "-" end
  local t = floor(max(0, m) + 0.5)
  if t < 60 then return string.format("%d min", t) end
  return string.format("%dh %dm", floor(t / 60), t % 60)
end

function ns.Hours(h)
  if not h then return "?" end
  if h <= 0 then return "instant" end
  if h < 1 then return "<1h" end
  if h < 48 then return string.format("~%dh", floor(h + 0.5)) end
  return string.format("~%d days", floor(h / 24 + 0.5))
end

-------------------------------------------------------------------------------
-- skills and gathering
-------------------------------------------------------------------------------
ns.COLOR_RGB = {
  orange = { 1, 0.5, 0.25 }, yellow = { 1, 1, 0 }, green = { 0.25, 0.75, 0.25 }, grey = { 0.5, 0.5, 0.5 },
}

function ns.SkillColor(prof, required, skill)
  if not skill or not required or skill < required then return nil end
  local d = WoWGoldFinderData
  local c = d and d.gather and d.gather.colors and d.gather.colors[prof] or { 25, 50, 100 }
  local diff = skill - required
  if diff < c[1] then return "orange" elseif diff < c[2] then return "yellow" elseif diff < c[3] then return "green" end
  return "grey"
end

-- zones ranked for these skills ({Mining = 148, ...}): what the nodes you can gather there
-- are worth in total (spawn spots x value per node), the node mix and the app's route (for your
-- party when party is set: the app's party route, else yours)
function ns.RankZones(skills, party)
  local d = WoWGoldFinderData
  local g = d and d.gather
  if not g or not g.zones then return {} end
  local out = {}
  for mapID, z in pairs(g.zones) do
    local total, count, nodes, profs = 0, 0, {}, {}
    -- grey kinds (no more skill points) aren't worth stopping for
    for fam, n in pairs(z.nodes or {}) do
      local f = g.families and g.families[fam]
      local sk = f and skills[f.prof]
      if sk and sk >= f.skill and ns.SkillColor(f.prof, f.skill, sk) ~= "grey" then
        total = total + n * (f.value or 0)
        count = count + n
        profs[f.prof] = true
        nodes[#nodes + 1] = { name = fam, spawns = n, value = f.value, color = ns.SkillColor(f.prof, f.skill, sk) }
      end
    end
    if count > 0 then
      table.sort(nodes, function(a, b) return a.spawns > b.spawns end)
      local keys = {}
      for p in pairs(profs) do keys[#keys + 1] = p end
      table.sort(keys)
      local key = table.concat(keys, "+")
      local route = party and z.party and z.party[key] or (z.routes and z.routes[key])
      if route and ns.RouteAt then route = ns.RouteAt(route) end  -- (at your Competition)
      out[#out + 1] = { map = mapID, name = z.name, total = total, count = count, avg = total / count,
                        nodes = nodes, route = route, profs = keys }
    end
  end
  table.sort(out, function(a, b)
    local ga, gb = a.route and a.route.gold_h or 0, b.route and b.route.gold_h or 0
    if ga ~= gb then return ga > gb end
    return a.total > b.total
  end)
  return out
end

-- the next node types a profession opens up, for a live skill level
function ns.NextUnlocks(skills, limit)
  local d = WoWGoldFinderData
  local g = d and d.gather
  local out = {}
  if not g or not g.families then return out end
  for fam, f in pairs(g.families) do
    local sk = skills[f.prof]
    -- (where it grows most: the app's zone with the most spots you can reach; none, not listed)
    if sk and f.skill > sk and f.best then
      out[#out + 1] = { name = fam, prof = f.prof, skill = f.skill, away = f.skill - sk, value = f.value,
                        best = f.best, bestN = f.best_n }
    end
  end
  table.sort(out, function(a, b) if a.away ~= b.away then return a.away < b.away end return a.name < b.name end)
  local res = {}
  for i = 1, min(limit or 4, #out) do res[i] = out[i] end
  return res
end

-- how much a gathering spot still counts after `misses` empty visits (none with a node): a node
-- is up at a spot only `p` of the time, so one empty visit says little; many in a row say it may
-- be a spot that never has one (`dead`). The app's gathering.spot_trust, the same sum.
function ns.SpotTrust(misses, p, dead)
  if not misses or misses <= 0 or not p or p <= 0 then return 1 end
  local stay = (1 - min(p, 0.999)) ^ misses
  return stay / ((1 - (dead or 0.25)) * stay + (dead or 0.25))
end

-------------------------------------------------------------------------------
-- the plan (same rules as the app: wowgold/planner.py)
-------------------------------------------------------------------------------
ns.MODES = { "gold", "hour", "quick" }
ns.MODE_LABEL = { gold = "Return on gold", hour = "Profit per hour", quick = "Quickest gold" }

local function satisfied(t, skills)
  for _, prof in ipairs(t.needs or {}) do
    if not skills[prof] then return false end
  end
  return true
end

-- the Plan's rules: the app sends planner.py's own (Data.lua plan_rules); these are the same numbers
local RULES = { roi_cap = 1.0, concentration = 0.5, solid = 10, salvage = 0.7, demand_h = 48, quick_h = 24, max = 200, trip = 20 }
local function rule(k)
  local r = WoWGoldFinderData and WoWGoldFinderData.plan_rules
  local v = r and r[k]
  if v == nil then v = RULES[k] end
  return v
end
ns.PlanRule = rule

-- expected profit: the app's estimate (what's likely to sell within 2 days, after the cut and the
-- deposits you can expect to lose): the profit every list, tooltip and plan shows
function ns.Expected(t)
  return t.ev or (t.profit or 0) * (t.fill or 1)
end

-- expected profit as a share of what it spends (nil when it spends nothing): the return the
-- minimums judge and the rows show (planner.expected_return)
function ns.Return(t)
  local cost = t and t.cost or 0
  if cost <= 0 then return nil end
  return ns.Expected(t) / cost
end

-- under minimums (planner.meets_minimums): expected to lose money, or under the minimum profit
-- (copper) or the minimum return
function ns.UnderMins(t, gold, roi)
  local ev = ns.Expected(t)
  if ev <= 0 or ev < (gold or 0) then return true end
  local r = ns.Return(t)
  return (roi or 0) > 0 and r ~= nil and r < roi
end

-- "  (+1g 20s if it all sells)" when some of it might not sell (else ""); never for gathering and
-- farming, where the gap is how your quests went, not what sells (planner.if_all_sells)
local MEASURED = { gather = true, farm = true }
function ns.IfAllSells(t)
  if not t or MEASURED[t.kind] then return "" end
  local all = t.profit or 0
  if all <= ns.Expected(t) + 0.5 then return "" end
  return string.format("  |cffaaaaaa(%s if it all sells)|r", ns.SignedMoney(all, true))
end
local function allSells(t) return MEASURED[t.kind] and ns.Expected(t) or (t.profit or 0) end

-- money with its sign, green for a gain and red for a loss: "+1g 20s", "-64s 24c"
function ns.SignedMoney(c, plain)
  local v = floor((c or 0) + 0.5)
  local text = (v >= 0 and "+" or "") .. ns.Money(v, plain)  -- (ns.Money writes the minus itself)
  if plain then return text end
  return (v >= 0 and "|cff40ff40" or "|cffff6060") .. text .. "|r"
end

-- the minutes a Plan task takes you (the app's play_minutes): its own time and, for gathering, the
-- way to the route's first stop from where you are now (flight paths, boats; ctx.travel), in the
-- same zone too; nothing when the way isn't known, as the app
function ns.TaskPlay(t, ctx)
  local play = t.play or 5
  if t.kind == "gather" and t.map and ctx and ctx.travel then
    local wp = t.waypoints and t.waypoints[1]
    local trip = ctx.travel(t.map, wp and wp[1] or 500, wp and wp[2] or 500)
    if trip then play = play + floor(trip * 10 + 0.5) / 10 end
  end
  return play
end

function ns.TaskScore(t, mode, ctx)
  local expected = ns.Expected(t)
  local play = ns.TaskPlay(t, ctx)
  if mode == "gold" then
    -- (what costs nothing has no return on gold: the app's gold Plan leaves it out too)
    local need = (t.cost or 0) + (t.dep or 0)
    if (t.cost or 0) <= 0 or need <= 0 then return nil end
    -- returns above 100% are mostly estimation error: don't let them win on their own
    return min(expected / need, rule("roi_cap")) / max(1, (t.sell_h or 48) / 24)
  elseif mode == "hour" then
    return expected / max(play, 1) * 60
  end
  local quick = t.ev24 or expected * min(1, 24 / max(t.sell_h or 48, 0.25))
  return quick, -(t.sell_h or 48)
end

-- The Plan's paper-trading record: each hour the app writes down the Plan as if you'd followed
-- it and, a day later, checks it against what buyers actually paid. Per hourly plan, on average.
function ns.PaperText(pp)
  if not pp then return nil end
  if (pp.trades or 0) == 0 then
    if (pp.waiting or 0) > 0 then
      return string.format("|cffaaaaaaTrack record: %d planned trades are waiting for a day of real sales.|r", pp.waiting)
    end
    return nil
  end
  local plans = max(pp.plans or 1, 1)
  local made = (pp.result or 0) / plans
  local vs = pp.vs_expected and string.format(" (%d%% of the %s expected)", floor(pp.vs_expected * 100 + 0.5),
    ns.Money((pp.expected or 0) / plans)) or ""
  return string.format("Track record, last %d days: a plan spending %s made %s%s a day later%s; %d of %d trades made money.",
    pp.days or 7, ns.Money((pp.cost or 0) / plans), made >= 0 and "+" or "", ns.Money(made), vs, pp.in_profit or 0, pp.trades)
end

-- expected profit and the share sold of a task (cost, fill) with demand dm within `hours`: what
-- sells at the net price, the rest at SALVAGE of what it cost, less the cost and the deposits you
-- can expect to lose (planner._ev)
local function demandEV(t, dm, hours)
  local units = dm.units or 1
  local sold = ns.ExpectedSold(units, dm.ahead or 0, dm.rate or 0, dm.phi or 3, hours)
  local cost = t.cost or 0
  local value = sold * (dm.net or 0) + (units - sold) * (cost / units) * rule("salvage") - cost - (dm.dl or 0)
  return (t.fill or 1) * value, sold / units
end

-- a smaller copy of a task: have/need of it in whole units (planner._scale, the same arithmetic: the
-- gold for exactly 250 buys 250, never 249): cost, profit, deposit and every step's amount in
-- proportion, expected profit worked out again (fewer units sell through faster)
local function part(v, units, n) return floor((v or 0) * units / n) end
function ns.ScaleTask(t, have, need)
  local n = max(t.units or 1, 1)
  local units = max(1, part(have, n, need))
  local s = {}
  for k, v in pairs(t) do s[k] = v end
  s.units, s.partial = units, true
  s.cost, s.profit, s.dep = part(t.cost, units, n), part(t.profit, units, n), part(t.dep, units, n)
  if t.dm then
    local dm = {}
    for k, v in pairs(t.dm) do dm[k] = v end
    dm.units = max(1, part(t.dm.units, units, n))
    dm.dl = (t.dm.dl or 0) * units / n
    s.dm = dm
    local ev, st = demandEV(s, dm, rule("demand_h"))
    local ev24 = demandEV(s, dm, rule("quick_h"))
    local cal = t.cal or 1
    s.ev, s.st, s.ev24 = floor(ev * cal + 0.5), st, floor(ev24 * cal + 0.5)
  else
    -- (from the numbers the app's expected profit is made of, so the copper is the app's too)
    local ev = (t.profit or 0) * (t.fill or 1) * (t.cal or 1)
    s.ev = floor(ev * units / n + 0.5)
    s.ev24 = floor(ev * min(1, 24 / max(t.sell_h or 48, 0.25)) * units / n + 0.5)
  end
  s.steps = {}
  for i, st in ipairs(t.steps or {}) do
    local c = {}
    for k, v in pairs(st) do c[k] = v end
    if c.qty then c.qty = max(1, part(st.qty, units, n)) end
    s.steps[i] = c
  end
  return s
end

-- The app's Plan (planner.plan), live: the same picks, scaling and totals for the same tasks, for
-- the gold you have now. ctx: {budget = copper, skills = {prof = skill} of everyone present, map =
-- current map, travel = ns.TravelTo(), unproven = bool, max = n, gold = min profit (copper), roi = min
-- return}. -> chosen tasks, totals (play: the chosen tasks' minutes, one Blackwater trip for every
-- Cross-AH task; plays = {task = its minutes}: ns.TaskPlay, gathering with the way there, for rows
-- and hovers)
function ns.Plan(tasks, mode, ctx)
  ctx = ctx or {}
  local minGold, minRoi = ctx.gold or 0, ctx.roi or 0
  local pool = {}
  for i, t in ipairs(tasks or {}) do
    -- unproven gear is never planned: its "value" is only some seller's asking price
    if (t.verified or (ctx.unproven and not t.gear)) and not ns.UnderMins(t, minGold, minRoi) and satisfied(t, ctx.skills or {}) then
      local s, tie = ns.TaskScore(t, mode, ctx)
      if s then pool[#pool + 1] = { t = t, s = s, tie = tie or 0, i = i } end
    end
  end
  -- best first; ties keep the app's order (the order of the tasks it sends)
  table.sort(pool, function(a, b)
    if a.s ~= b.s then return a.s > b.s end
    if a.tie ~= b.tie then return a.tie > b.tie end
    return a.i < b.i
  end)
  local budget = ctx.budget or 0
  local most = ctx.max or rule("max")
  local chosen, used, left = {}, {}, budget
  local totals = { cost = 0, profit = 0, promised = 0, play = 0, slowest = 0, deposits = 0, ev24 = 0, skipped = {},
                   plays = {} }
  for _, e in ipairs(pool) do totals.plays[e.t] = ns.TaskPlay(e.t, ctx) end
  local function skip(t, why)
    if #totals.skipped < 8 then totals.skipped[#totals.skipped + 1] = { task = t, why = why } end
  end
  local trips, trip = 0, nil
  for _, e in ipairs(pool) do
    local t = e.t
    if #chosen >= most then
      skip(t, "the list is full")
      break
    end
    local clash = false
    for _, k in ipairs(t.keys or {}) do if used[k] then clash = true end end
    local need = (t.cost or 0) + (t.dep or 0) -- the deposit to post is paid up front too
    -- thin evidence: don't put more than half your gold into one task
    local limit = left
    if (t.neff or 0) < rule("solid") then limit = min(left, budget * rule("concentration")) end
    local pick = not clash and t or nil
    if pick and need > limit then
      pick = nil
      -- shrink it to fit the gold left, when it can be split and still clears your minimums
      if t.scal and limit > 0 and need > 0 then
        local s = ns.ScaleTask(t, limit, need)
        if (s.cost or 0) + (s.dep or 0) <= limit and not ns.UnderMins(s, max(minGold, 1), minRoi) then pick = s end
      end
    end
    if not pick then
      skip(t, clash and "uses the same listings or buyers as a picked task"
        or (need > left and "costs more than you have left") or "too much gold on thin sales evidence")
    else
      chosen[#chosen + 1] = pick
      for _, k in ipairs(pick.keys or {}) do used[k] = true end
      left = left - (pick.cost or 0) - (pick.dep or 0)
      -- (a scaled copy takes the same minutes as the task: ns.TaskPlay, gathering with the way there)
      totals.plays[pick] = totals.plays[t]
      totals.cost = totals.cost + (pick.cost or 0)
      totals.deposits = totals.deposits + (pick.dep or 0)
      totals.profit = totals.profit + ns.Expected(pick)
      totals.promised = totals.promised + allSells(pick)
      totals.play = totals.play + totals.plays[pick]
      totals.slowest = max(totals.slowest, pick.sell_h or 0)
      totals.ev24 = totals.ev24 + (pick.ev24 or 0)
      if pick.kind == "cross" then
        trips = trips + 1
        trip = trip or pick.trip or rule("trip")
      end
    end
  end
  -- one Blackwater trip carries every Cross-AH task (to 2 places, as the app's)
  totals.play = floor((totals.play - max(0, trips - 1) * (trip or rule("trip"))) * 100 + 0.5) / 100
  totals.left = left
  return chosen, totals
end

-- everything the plan buys, per auction house and item, at the lowest limit of the tasks that buy
-- it (planner.shopping_list): the AH panel's Buy list and the tooltip's "Your plan"
function ns.PlanShopping(chosen)
  local out, at = {}, {}
  for _, t in ipairs(chosen or {}) do
    for _, st in ipairs(t.steps or {}) do
      if st["do"] == "buy" and st.item then
        local k = (st.house or "home") .. ":" .. st.item
        local row = at[k]
        if not row then
          row = { item = st.item, house = st.house or "home", qty = 0, max = st.max, tasks = {} }
          at[k] = row
          out[#out + 1] = row
        elseif st.max then
          row.max = row.max and min(row.max, st.max) or st.max
        end
        row.qty = row.qty + (st.qty or 0)
        row.tasks[#row.tasks + 1] = t.id
      end
    end
  end
  return out
end

-- keep or repost, and the Plan's sell-through: how many of `units` sell within `hrs` with `ahead`
-- cheaper units listed first, when buyers take perDay on average in bursts (negative binomial,
-- variance phi x mean; planner.py's expected_sold)
local function erf(x)  -- (Abramowitz and Stegun 7.1.26)
  local sign = x < 0 and -1 or 1
  x = math.abs(x)
  local t = 1 / (1 + 0.3275911 * x)
  local y = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * math.exp(-x * x)
  return sign * y
end
local function normTail(mu, sd, c)  -- E[(X - c)+] for X ~ Normal(mu, sd)
  if sd <= 0 then return math.max(0, mu - c) end
  local z = (c - mu) / sd
  local pdf = math.exp(-z * z / 2) / math.sqrt(2 * math.pi)
  local cdf = 0.5 * (1 + erf(z / math.sqrt(2)))
  return sd * pdf + (mu - c) * (1 - cdf)
end

function ns.ExpectedSold(units, ahead, perDay, phi, hrs)
  if not units or units <= 0 or not perDay or perDay <= 0 or not hrs or hrs <= 0 then return 0 end
  ahead = ahead or 0
  local mu = perDay * hrs / 24
  phi = math.max(1, phi or 1)
  if mu > 40 then
    local sd = math.sqrt(phi * mu)
    return math.max(0, normTail(mu, sd, ahead) - normTail(mu, sd, ahead + units))
  end
  local pmf, step
  if phi <= 1.0001 then
    pmf = math.exp(-mu)
    step = function(k) return mu / (k + 1) end
  else
    local r = mu / (phi - 1)
    local q = r / (r + mu)
    pmf = q ^ r
    step = function(k) return (k + r) / (k + 1) * (1 - q) end
  end
  local total, cdf, k = 0, 0, 0
  while k < ahead + units do
    cdf = cdf + pmf
    if k >= ahead then total = total + math.max(0, 1 - cdf) end
    if 1 - cdf < 1e-7 then break end
    pmf = pmf * step(k)
    k = k + 1
  end
  return math.min(units, total)
end

-- how your finished quests went, per kind: {kind = {n, est, actual, cal_n, cal_est, cal_actual,
-- measured}}, counted like the app's (addon.quest_stats): cal_* are the quests of quest_cal.minutes
-- or more, and only the measured kinds (gathering, farming) adjust its estimates
local function questCal()
  local c = (WoWGoldFinderData or {}).quest_cal or {}
  local kinds = {}
  for _, k in ipairs(c.kinds or { "gather", "farm" }) do kinds[k] = true end
  return kinds, c.minutes or 5, c.n or 3
end

function ns.QuestRecord(results)
  local kinds, long = questCal()
  local out = {}
  for _, r in ipairs(results or {}) do
    local k = r.kind or "?"
    local x = out[k] or { n = 0, est = 0, actual = 0, cal_n = 0, cal_est = 0, cal_actual = 0, measured = kinds[k] == true }
    x.n, x.est, x.actual = x.n + 1, x.est + (r.est or 0), x.actual + (r.actual or 0)
    if (r.minutes or 0) >= long then
      x.cal_n, x.cal_est, x.cal_actual = x.cal_n + 1, x.cal_est + (r.est or 0), x.cal_actual + (r.actual or 0)
    end
    out[k] = x
  end
  return out
end

-- the record in words (the web page's questRecord says the same): what each kind made against its
-- estimate where the app uses it, then what it uses. -> {line, line} or nil
local KIND_NAME = { cross = "cross-AH" }
function ns.QuestRecordLines(results)
  local _, long, need = questCal()
  local parts = {}
  for k, x in pairs(ns.QuestRecord(results)) do
    local text = string.format("%d %s", x.n, KIND_NAME[k] or k)
    if x.measured and x.cal_n == 0 then
      text = text .. " (none long enough)"
    elseif x.measured then
      local pct = x.cal_est > 0 and floor(x.cal_actual / x.cal_est * 100 + 0.5) or 0
      text = text .. (x.cal_n < x.n and string.format(" (%d long enough: %d%% of the estimate)", x.cal_n, pct)
        or string.format(" (%d%% of the estimate)", pct))
    end
    parts[#parts + 1] = { KIND_NAME[k] or k, text }
  end
  if #parts == 0 then return nil end
  table.sort(parts, function(a, b) return a[1] < b[1] end)
  local texts = {}
  for i, p in ipairs(parts) do texts[i] = p[2] end
  return { "Your quests so far: " .. table.concat(texts, ", ") .. ".",
    string.format("After %d of a kind that ran %d minutes or more, gathering and farming estimates follow how yours went; "
      .. "trades aren't adjusted (their money comes in after the quest).", need, long) }
end

-- how to order the quest board's list: profit (default), per hour, cheapest, sells soonest
function ns.TaskSorter(by)
  local function profit(t) return ns.Expected(t) end
  local function perHour(t) return ns.Expected(t) / math.max(t.play or 5, 1) end
  local function need(t) return (t.cost or 0) + (t.dep or 0) end
  local function soon(t) return t.sell_h or 48 end
  return function(a, b)
    local x, y
    if by == "hour" then x, y = perHour(b), perHour(a)
    elseif by == "cost" then x, y = need(a), need(b)
    elseif by == "soon" then x, y = soon(a), soon(b)
    else x, y = profit(b), profit(a) end
    if x ~= y then return x < y end
    return profit(a) > profit(b)  -- ties: biggest profit first
  end
end

-- a craft's expected profit per craft (the batch's, shared out)
function ns.Each(t)
  return ns.Expected(t) / math.max(t.crafts or 1, 1)
end

-- the one number a task's row shows: the one its list is sorted by (a loss in red, never "+-")
function ns.TaskNumber(t, by)
  local profit = ns.Expected(t)
  if by == "hour" then
    local h = profit * 60 / math.max(t.play or 5, 1)
    local text = ns.SignedMoney(h)
    return text:sub(1, -3) .. "/h|r"
  end
  if by == "cost" then
    local c = (t.cost or 0) + (t.dep or 0)
    return c > 0 and ns.Money(c) or "free"
  end
  if by == "soon" then return (t.sell_h and t.sell_h <= 0) and "instant" or ns.Hours(t.sell_h) end
  local r = ns.Return(t)
  if by == "roi" and r then return string.format("%d%%", math.floor(r * 100 + 0.5)) end
  if by == "rpd" and t.rpd then return string.format("%.1f%%/day", t.rpd * 100) end
  if by == "each" and t.crafts then return ns.Money(ns.Each(t)) .. " each" end
  return ns.SignedMoney(profit)
end

-------------------------------------------------------------------------------
-- party: who's here and what they can do
-------------------------------------------------------------------------------
-- members: {{name=, surname=, me=bool, skills={prof=skill}}}; known = Data.party
function ns.PartySkills(members)
  local skills, who = {}, {}
  for _, m in ipairs(members or {}) do
    for prof, sk in pairs(m.skills or {}) do
      if not skills[prof] or sk > skills[prof] then
        skills[prof] = sk
        who[prof] = m.name
      end
    end
  end
  return skills, who
end

-- party members added by name or forgotten here, not yet seen by the app: {name = op}
function ns.PartyPending()
  local since = (ns.Data() or {}).generated or 0
  local out = {}
  for _, o in ipairs(ns.db and ns.db.partyOps or {}) do
    if o.ts > since then out[o.name] = o end
  end
  return out
end

function ns.PartyOp(op, name, surname)
  name, surname = (name or ""):match("^%s*(.-)%s*$"), (surname or ""):match("^%s*(.-)%s*$")
  if name == "" or (op == "add" and surname == "") then return false end
  ns.db.partyOps = ns.db.partyOps or {}
  table.insert(ns.db.partyOps, { op = op, name = name, surname = surname, ts = time() })
  while #ns.db.partyOps > 50 do table.remove(ns.db.partyOps, 1) end
  -- forgotten members stay out of the roster the app reads, until you add them again
  ns.db.partyHidden = ns.db.partyHidden or {}
  ns.db.partyHidden[name:lower()] = op == "remove" or nil
  ns.Fire("WGF_PARTY")
  return true
end

function ns.KnownMember(name)
  local d = WoWGoldFinderData
  local p = d and d.party and name and d.party[name]
  if not p then return nil end
  local pend = ns.PartyPending()[name]
  if pend and pend.op == "remove" then return nil end
  return { name = name, surname = p.surname, level = p.level, skills = p.profs or {}, known = true }
end

-------------------------------------------------------------------------------
-- quests: progress of one accepted task
-------------------------------------------------------------------------------
-- counts(itemID) -> how many you have now; q = {task, counts0 = {[item] = n}, done = {[i] = true}}
local AUTO_WORD = { post = "posted", craft = "crafted", vendor = "sold" }
function ns.StepProgress(q, i, counts)
  local st = q.task.steps[i]
  if q.done and q.done[i] then return 1, "done" end
  if st["do"] == "have" and st.item then  -- materials you already have: still in your bags?
    local have = counts(st.item) or 0
    local qty = st.qty or 1
    return min(1, have / qty), string.format("%d/%d in your bags", min(have, qty), qty)
  end
  if (st["do"] == "buy" or st["do"] == "vendor_buy") and st.item then
    local have = max(0, (counts(st.item) or 0) - ((q.counts0 or {})[st.item] or 0))
    local qty = st.qty or 1
    return min(1, have / qty), string.format("%d/%d", min(have, qty), qty)
  elseif st["do"] == "gather" then
    local got = 0
    for _, item in ipairs(st.items or {}) do
      got = got + max(0, (counts(item) or 0) - ((q.counts0 or {})[item] or 0))
    end
    local mins = st.minutes or 60
    local elapsed = ((q.now or time()) - (q.accepted or time())) / 60
    return min(1, elapsed / mins), string.format("%d gathered, %d/%d min", got, min(floor(elapsed), mins), mins)
  elseif AUTO_WORD[st["do"]] and q.auto and q.auto[i] then  -- posted, crafted or sold so far (Steps tick themselves)
    local qty = st.qty or 1
    return min(1, q.auto[i] / qty), string.format("%d/%d %s", min(q.auto[i], qty), qty, AUTO_WORD[st["do"]])
  elseif st["do"] == "farm" then
    local mins = st.minutes or 60
    local elapsed = ((q.now or time()) - (q.accepted or time())) / 60
    return min(1, elapsed / mins), string.format("%d killed, %d/%d min", q.kills or 0, min(floor(elapsed), mins), mins)
  end
  return 0, nil
end

function ns.QuestDone(q, counts)
  for i = 1, #q.task.steps do
    local p = ns.StepProgress(q, i, counts)
    if p < 1 then return false end
  end
  return true
end

-- value of what a gathering quest collected so far, at your auction house's prices
function ns.GatheredValue(q, counts)
  local total = 0
  for _, st in ipairs(q.task.steps or {}) do
    if st["do"] == "gather" or st["do"] == "farm" then
      for _, item in ipairs(st.items or {}) do
        local got = max(0, (counts(item) or 0) - ((q.counts0 or {})[item] or 0))
        total = total + got * (ns.NetSale(item) or 0)
      end
    end
  end
  return total
end

-------------------------------------------------------------------------------
-- party quest messages: "QUEST\t<id>\t<title>\t<map>\t<x,y;x,y...>"
-------------------------------------------------------------------------------
function ns.EncodeQuest(t)
  local wps = {}
  for _, w in ipairs(t.waypoints or {}) do wps[#wps + 1] = w[1] .. "," .. w[2] end
  local title = (t.title or ""):gsub("[\t\n]", " ")
  return table.concat({ "QUEST", t.id or "", title, tostring(t.map or ""), table.concat(wps, ";") }, "\t")
end

function ns.DecodeQuest(msg)
  local parts = {}
  for p in (msg .. "\t"):gmatch("([^\t]*)\t") do parts[#parts + 1] = p end
  if parts[1] ~= "QUEST" or not parts[2] or parts[2] == "" then return nil end
  local wps = {}
  for x, y in (parts[5] or ""):gmatch("(%d+),(%d+)") do wps[#wps + 1] = { tonumber(x), tonumber(y) } end
  return { id = parts[2], title = parts[3], map = tonumber(parts[4]), waypoints = wps, kind = "shared",
           steps = { { ["do"] = "gather", map = tonumber(parts[4]), minutes = 60, items = {} } },
           verified = true, profit = 0, cost = 0 }
end

ns.MAX_PARTS = 40  -- the most chunks one message may take (more aren't put back together)

-- split a message into addon-message chunks ("i/n|payload"), at most size bytes each
function ns.Chunk(msg, size)
  size = size or 240
  local body = size - 8
  local n = math.ceil(#msg / body)
  local out = {}
  for i = 1, n do out[i] = i .. "/" .. n .. "|" .. msg:sub((i - 1) * body + 1, i * body) end
  return out
end

function ns.Unchunk(buffer, chunk)
  local i, n, payload = chunk:match("^(%d+)/(%d+)|(.*)$")
  if not i then return nil end
  i, n = tonumber(i), tonumber(n)
  if n < 1 or n > ns.MAX_PARTS or i < 1 or i > n then return nil end
  buffer.n = n
  buffer[i] = payload
  for k = 1, n do if not buffer[k] then return nil end end
  local parts = {}
  for k = 1, n do parts[k] = buffer[k]; buffer[k] = nil end
  buffer.n = nil
  return table.concat(parts)
end

-------------------------------------------------------------------------------
-- zones, mailboxes, quest text (forever-db, through the app)
-------------------------------------------------------------------------------
-- a zone for you: "contested" (both factions' land: the other faction can attack you on a PvP
-- ruleset), "Alliance land" / "Horde land" (the other faction's: its guards attack you), or nil
function ns.ZoneFlag(map)
  local z = map and ((ns.Data() or {}).zinfo or {})[map]
  if not z or not z.f then return nil end
  if z.f == "C" then return "contested" end
  local mine = UnitFactionGroup and ns.Plain(UnitFactionGroup("player"))
  mine = (mine == "Alliance" and "A") or (mine == "Horde" and "H") or nil
  if mine and z.f ~= mine then return z.f == "A" and "Alliance land" or "Horde land" end
  return nil
end

-- the flag as coloured text to put after a zone's name ("" for none)
function ns.ZoneFlagText(map)
  local f = ns.ZoneFlag(map)
  if not f then return "" end
  return f == "contested" and " |cffff9933(contested)|r" or (" |cffff4040(" .. f .. ")|r")
end

-- zones whose level range holds a level, the ones it's most in the middle of first:
-- {map, name, lo, hi, flag}
function ns.ZonesForLevel(level, limit)
  local out = {}
  for map, z in pairs((ns.Data() or {}).zinfo or {}) do
    if z.lo and z.hi and z.name and z.lo <= level and level <= z.hi then
      out[#out + 1] = { map = map, name = z.name, lo = z.lo, hi = z.hi, flag = ns.ZoneFlag(map) }
    end
  end
  table.sort(out, function(a, b)
    local da, db = math.abs((a.lo + a.hi) / 2 - level), math.abs((b.lo + b.hi) / 2 - level)
    if da ~= db then return da < db end
    return a.name < b.name
  end)
  for i = #out, (limit or 6) + 1, -1 do out[i] = nil end
  return out
end

-- "Zones for level 37: Stranglethorn Vale 30-45, ..." (contested ones orange, the other faction's red)
function ns.ZonesForLevelText(level, limit)
  local parts = {}
  for _, z in ipairs(ns.ZonesForLevel(level, limit)) do
    local c = z.flag == "contested" and "|cffff9933" or (z.flag and "|cffff4040") or "|cffffffff"
    parts[#parts + 1] = string.format("%s%s|r %d-%d", c, z.name, z.lo, z.hi)
  end
  if #parts == 0 then return nil end
  return string.format("Zones for level %d: %s", level, table.concat(parts, ", "))
end

local function trim(s) return (s:gsub("^%s+", ""):gsub("%s+$", "")) end

-- quest text for you: $N your name, $C your class, $R your race, $Gmale:female; by your gender
-- (both when unknown), $B a space
function ns.QuestText(text)
  if type(text) ~= "string" then return text end
  local name = UnitName and ns.Plain(UnitName("player")) or nil
  local cls = UnitClass and ns.Plain(UnitClass("player")) or nil
  local race = UnitRace and ns.Plain(UnitRace("player")) or nil
  local sex = UnitSex and ns.Plain(UnitSex("player")) or nil  -- 2 male, 3 female
  text = text:gsub("%$[Bb]", " ")
  text = text:gsub("%$[Gg]%s*([^:;]*):([^;]*);", function(m, f)
    if sex == 3 then return trim(f) end
    if sex == 2 then return trim(m) end
    return trim(m) .. "/" .. trim(f)
  end)
  text = text:gsub("%$[Nn]", function() return type(name) == "string" and name or "you" end)
  text = text:gsub("%$[Cc]", function() return type(cls) == "string" and cls:lower() or "adventurer" end)
  text = text:gsub("%$[Rr]", function() return type(race) == "string" and race or "adventurer" end)
  return trim((text:gsub("%s+", " ")))
end

-- are you on a quest (in your quest log)?
function ns.OnQuest(id)
  if not id then return false end
  if C_QuestLog and C_QuestLog.IsOnQuest then
    local ok, on = pcall(C_QuestLog.IsOnQuest, id)
    if ok then return ns.Plain(on) == true end
  end
  if GetQuestLogIndexByID then
    local ok, i = pcall(GetQuestLogIndexByID, id)
    i = ok and ns.Plain(i) or nil
    return type(i) == "number" and i > 0
  end
  return false
end

-- the mailbox nearest to you, in your faction's or a neutral town (the app leaves the other
-- faction's out): map, x, y (0-1000), yards as the crow flies (nil when only the map is known)
function ns.NearestMailbox()
  local list = (ns.Data() or {}).mailboxes or {}
  if #list == 0 then return nil end
  local cont, wx, wy
  if ns.PlayerWorld then cont, wx, wy = ns.PlayerWorld() end
  local best, bd
  if cont then
    for _, m in ipairs(list) do
      if tostring(m[4]) == cont and m[5] and m[6] then
        local d = (m[5] - wx) ^ 2 + (m[6] - wy) ^ 2
        if not bd or d < bd then best, bd = m, d end
      end
    end
    if best then return best[1], best[2], best[3], floor(math.sqrt(bd) + 0.5) end
  end
  -- no world position (the route network isn't loaded): a mailbox on the same map
  local map, _, px, py = nil, nil, nil, nil
  if ns.Where then map, _, px, py = ns.Where() end
  if not map or not px then return nil end
  for _, m in ipairs(list) do
    if m[1] == map then
      local d = (m[2] - px * 1000) ^ 2 + (m[3] - py * 1000) ^ 2
      if not bd or d < bd then best, bd = m, d end
    end
  end
  if best then return best[1], best[2], best[3], nil end
  return nil
end

-- pin a mailbox ({map, x, y, yards} from the app, or the one nearest you) on your map
function ns.PinMailbox(mb)
  local map, x, y, yards
  if mb then map, x, y, yards = mb[1], mb[2], mb[3], mb[4] else map, x, y, yards = ns.NearestMailbox() end
  if not map or not ns.PinPlace then
    ns.Print("No mailbox known near here.")
    return false
  end
  ns.PinPlace(map, x, y, "Mailbox")
  local z = ((ns.Data() or {}).zinfo or {})[map]
  ns.Say("chatPins", string.format("Pinned a mailbox in %s (%.0f, %.0f)%s.", z and z.name or "this zone", x / 10, y / 10,
    yards and string.format(", about %d yards from %s as the crow flies", yards, mb and "the loop" or "you") or ""))
  return true
end

-------------------------------------------------------------------------------
-- travel times: walking (mounted from level 40), your faction's flight paths, boats and
-- zeppelins. The same sums as the app's travel.py, from the same numbers (Data.lua: travel).
-- World yards: x runs north, y runs west; map positions 0-1000.
-------------------------------------------------------------------------------
local RIDES = { fly = true, boat = true, zeppelin = true }

-- the travel table, when it's for your faction (an alt of the other faction gets none: never
-- the wrong faction's flight masters)
function ns.TravelData(faction)
  local d = WoWGoldFinderData
  local t = d and d.travel
  if type(t) ~= "table" or type(t.nodes) ~= "table" or type(t.links) ~= "table" or type(t.bounds) ~= "table" then return nil end
  faction = faction or (UnitFactionGroup and ns.Plain(UnitFactionGroup("player")))
  if faction and t.faction and string.lower(faction) ~= t.faction then return nil end
  return t
end

-- a map position (0-1000) -> {cont, x, y} in world yards
function ns.WorldPoint(map, x, y, t)
  t = t or ns.TravelData()
  local b = t and t.bounds[map]
  if not b or not x or not y then return nil end
  return { cont = b[1], x = b[4] - y / 1000 * (b[4] - b[2]), y = b[5] - x / 1000 * (b[5] - b[3]) }
end

-- a world point -> map, x, y (0-1000) on the smallest map holding it
function ns.MapPoint(p, t)
  t = t or ns.TravelData()
  if not t or not p then return nil end
  local best, area
  for map, b in pairs(t.bounds) do
    if b[1] == p.cont and p.x >= b[2] and p.x <= b[4] and p.y >= b[3] and p.y <= b[5] then
      local a = (b[4] - b[2]) * (b[5] - b[3])
      if not best or a < area then best, area = map, a end
    end
  end
  if not best then return nil end
  local b = t.bounds[best]
  return best, (b[5] - p.y) / (b[5] - b[3]) * 1000, (b[4] - p.x) / (b[4] - b[2]) * 1000
end

local netCache = {}
-- the usable network: flight masters you know (once you've opened a flight map on that continent)
-- and docks, with the walking time between every two of them
local function network(t, speed, known)
  local key = tostring(speed) .. ":" .. tostring(ns.flightsVersion or 0)
  local c = netCache[t]
  if c and c.key == key and c.known == known then return c end
  local seen = {}
  for _, n in ipairs(t.nodes) do
    if n[5] == "fly" and known and known[n[1]] ~= nil then seen[n[2]] = true end
  end
  local nodes, idx = {}, {}
  for i, n in ipairs(t.nodes) do
    if not (n[5] == "fly" and seen[n[2]] and not known[n[1]]) then
      nodes[#nodes + 1] = { name = n[1], cont = n[2], x = n[3], y = n[4], kind = n[5] }
      idx[i] = #nodes
    end
  end
  local links = {}
  for i = 1, #nodes do links[i] = {} end
  for _, l in ipairs(t.links) do
    local a, b = idx[l[1]], idx[l[2]]
    if a and b then links[a][#links[a] + 1] = { b, l[3], l[4], l[5], l[6] } end
  end
  c = { key = key, known = known, nodes = nodes, links = links, speed = speed, detour = t.detour or 1.3 }
  netCache[t] = c
  return c
end

local function walkS(net, a, b)
  if a.cont ~= b.cont then return nil end
  return math.sqrt((a.x - b.x) ^ 2 + (a.y - b.y) ^ 2) * net.detour / net.speed
end

-- every flight master and dock: seconds from `from` and how you got there (one search, any
-- number of trips from it: ns.TravelTrip). level: walking or mounted; known: {[flight master]
-- = true/false} from your flight maps
function ns.TravelReach(from, level, known, t)
  t = t or ns.TravelData()
  if not t or not from then return nil end
  local speed = (level or 0) >= (t.mount_level or 40) and (t.mount or 11.2) or (t.walk or 7)
  local net = network(t, speed, known)
  local nodes, n = net.nodes, #net.nodes
  local dist, prev, done = {}, {}, {}
  for i = 1, n do
    local w = walkS(net, from, nodes[i])
    dist[i] = w or math.huge
    if w then prev[i] = { "walk" } end
  end
  for _ = 1, n do
    local k, best = nil, math.huge
    for i = 1, n do if not done[i] and dist[i] < best then k, best = i, dist[i] end end
    if not k then break end
    done[k] = true
    for _, l in ipairs(net.links[k]) do
      local j = l[1]
      if best + l[2] < dist[j] then dist[j], prev[j] = best + l[2], { l[3], k, l[4], l[5] } end
    end
    local a = nodes[k]
    for j = 1, n do
      if not done[j] then
        local w = walkS(net, a, nodes[j])
        if w and best + w < dist[j] then dist[j], prev[j] = best + w, { "walk", k } end
      end
    end
  end
  return { from = from, net = net, dist = dist, prev = prev }
end

-- the fastest way to a world point -> {s = seconds, legs = {{do, from, to, s, ride, wait, at, dest}}}
-- (at / dest: where the leg starts and ends), or nil (no way you can take)
function ns.TravelTrip(r, to)
  if not r or not to then return nil end
  local net, dist, prev, from = r.net, r.dist, r.prev, r.from
  local nodes = net.nodes
  local best, via = walkS(net, from, to), nil
  for i = 1, #nodes do
    if dist[i] < math.huge and nodes[i].cont == to.cont then
      local s = dist[i] + walkS(net, nodes[i], to)
      if not best or s < best - 1e-9 then best, via = s, i end
    end
  end
  if not best then return nil end
  local legs, k = {}, via
  local tail = via and walkS(net, nodes[via], to) or best
  while k do
    local p = prev[k]
    if p[1] == "walk" then
      table.insert(legs, 1, { ["do"] = "walk", to = nodes[k].name, s = dist[k] - (p[2] and dist[p[2]] or 0),
        at = p[2] and nodes[p[2]] or from, dest = nodes[k] })
      k = p[2]
    else
      local j = p[2]
      table.insert(legs, 1, { ["do"] = p[1], from = nodes[j].name, to = nodes[k].name, s = dist[k] - dist[j],
        ride = p[3], wait = p[4], at = nodes[j], dest = nodes[k] })
      k = j
    end
  end
  legs[#legs + 1] = { ["do"] = "walk", s = tail, at = via and nodes[via] or from, dest = to }
  -- chained flights are one flight, walks next to each other one walk, tiny walks go
  local out = {}
  for _, leg in ipairs(legs) do
    local last = out[#out]
    if last and last["do"] == leg["do"] and (leg["do"] == "walk" or leg["do"] == "fly") then
      last.to, last.s, last.dest = leg.to, last.s + leg.s, leg.dest
      if leg["do"] == "fly" then last.ride = last.ride + leg.ride end
    else
      local copy = {}
      for kk, v in pairs(leg) do copy[kk] = v end
      out[#out + 1] = copy
    end
  end
  local final = {}
  for i, leg in ipairs(out) do
    if leg["do"] ~= "walk" or leg.s >= 1 or i == #out then final[#final + 1] = leg end
  end
  return { s = best, legs = final }
end

function ns.TravelPlan(from, to, level, known, t)
  return ns.TravelTrip(ns.TravelReach(from, level, known, t), to)
end

-- the search from where you are, kept a few seconds (tooltips and lists ask for many places)
local hereReach, hereKey, hereAt = nil, nil, 0
local function reachHere(t)
  if not ns.Where then return nil end
  local here, _zone, px, py = ns.Where()
  if not here or not px then return nil end
  local level = ns.Plain(UnitLevel and UnitLevel("player"))
  local key = string.format("%s:%d:%d:%s:%s:%s", tostring(here), floor(px * 200), floor(py * 200), tostring(level),
    tostring(ns.flightsVersion or 0), tostring(t))
  local now = GetTime and GetTime() or time()
  if key ~= hereKey or now - hereAt > 10 then
    hereReach = ns.TravelReach(ns.WorldPoint(here, px * 1000, py * 1000, t), level, ns.Char and (ns.Char() or {}).flights, t)
    hereKey, hereAt = key, now
  end
  return hereReach
end

-- the way from where you are to a map position (0-1000), or nil
function ns.TravelFromHere(map, x, y)
  local t = ns.TravelData()
  if not t or not map or not x then return nil end
  return ns.TravelTrip(reachHere(t), ns.WorldPoint(map, x, y, t))
end

-- minutes from where you are to a map position (nil when the game or the data can't tell)
function ns.TravelMinutes(map, x, y)
  local plan = ns.TravelFromHere(map, x, y)
  return plan and plan.s / 60 or nil
end

-- "Getting there: about 12 min - fly Orgrimmar -> Crossroads (an estimate)", or nil
function ns.TravelTip(map, x, y)
  if not ns.FeatureOn("travelTips") then return nil end
  local plan = ns.TravelFromHere(map, x or 500, y or 500)
  if not plan then return nil end
  local via = ns.TravelVia(plan)
  return string.format("Getting there: about %s%s (an estimate)", ns.Minutes(plan.s / 60), via ~= "" and (" - " .. via) or "")
end

-- minutes to a place from where you are, worked out once per place for a refresh of the Plan
function ns.TravelTo()
  local memo = {}
  return function(map, x, y)
    local k = map .. ":" .. floor(x / 50) .. ":" .. floor(y / 50)
    if memo[k] == nil then memo[k] = ns.TravelMinutes(map, x, y) or false end
    return memo[k] or nil
  end
end

local function short(name) return (name or "?"):match("^[^,]*") end

-- "Fly from Orgrimmar to Gadgetzan (about 5 min)" / "Take the zeppelin from Orgrimmar to Grom'gol
-- (about 2 min, plus up to 5 min waiting)" (the app's travel.steps_text)
function ns.TravelStepText(leg)
  local ride = ns.Minutes(max(1, (leg.ride or leg.s or 0) / 60))
  if leg["do"] == "fly" then
    return string.format("Fly from %s to %s (about %s)", short(leg.from), short(leg.to), ride)
  elseif leg["do"] == "walk" then
    return string.format("Walk %s(about %s)", leg.to and ("to " .. leg.to .. " ") or "there ", ns.Minutes(max(1, leg.s / 60)))
  end
  return string.format("Take the %s from %s to %s (about %s, plus up to %s waiting)", leg["do"], short(leg.from),
    short(leg.to), ride, ns.Minutes(max(1, 2 * (leg.wait or 0) / 60)))
end

-- "fly Orgrimmar -> Gadgetzan" for the rides of a plan ("" when you just walk)
function ns.TravelVia(plan)
  local parts = {}
  for _, leg in ipairs(plan and plan.legs or {}) do
    if RIDES[leg["do"]] then
      parts[#parts + 1] = string.format("%s %s -> %s", leg["do"], (leg.from or "?"):match("^[^,]*"), (leg.to or "?"):match("^[^,]*"))
    end
  end
  return table.concat(parts, ", ")
end

return ns

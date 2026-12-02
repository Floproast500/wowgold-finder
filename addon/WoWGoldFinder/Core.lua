-- WoW Gold Finder: shared logic. Everything here is plain Lua (no frames), so it can be
-- tested outside the game. The app writes WoWGoldFinderData (Data.lua); we save
-- WoWGoldFinderDB (SavedVariables) for the app to read back.
local ADDON, ns = ...
ns = ns or {}
ns.name = ADDON or "WoWGoldFinder"
ns.version = "1.9.8"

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
  if not pos then return nil end
  local x, y = pos:GetXY()
  x, y = ns.Plain(x), ns.Plain(y)
  if type(x) ~= "number" or type(y) ~= "number" then return nil end
  return x, y
end

function ns.Price(itemID, blackwater)
  local d = WoWGoldFinderData
  if not d then return nil end
  local t = blackwater and d.bw or d.prices
  local p = t and t[itemID]
  if not p then return nil end
  return { mv = p[1], sale = p[2] ~= 0 and p[2] or nil, spd = p[3], proven = p[4] == 1, min = p[5] }
end

-- what selling one unit nets after the auction house cut (or nil)
function ns.NetSale(itemID)
  local p = ns.Price(itemID)
  local d = WoWGoldFinderData
  local price = p and (p.sale or p.mv)
  if not price then return nil end
  return price * (1 - ((d and d.cut) or 0.05))
end

function ns.DataAgeHours(now)
  local d = WoWGoldFinderData
  if not d or not d.snapshot or d.snapshot == 0 then return nil end
  return ((now or time()) - d.snapshot) / 3600
end

-- "typical cheapest price" of a sorted {{price, qty}} ladder: the average of the cheapest
-- 15-30% of units (the same rule the app uses)
function ns.MarketValue(ladder)
  local total = 0
  for _, l in ipairs(ladder) do total = total + l[2] end
  if total == 0 then return nil end
  local lo, hi = 0.15 * total, 0.30 * total
  local cum, sum, n, prev = 0, 0, 0, nil
  for _, l in ipairs(ladder) do
    if n > 0 and cum >= hi then break end
    if n > 0 and cum >= lo and l[1] > prev * 1.2 then break end
    sum, n, cum, prev = sum + l[1] * l[2], n + l[2], cum + l[2], l[1]
  end
  return n > 0 and math.floor(sum / n + 0.5) or nil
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
  c = floor(c + 0.5)
  local sign = ""
  if c < 0 then sign, c = "-", -c end
  local g, s, cc = floor(c / 10000), floor((c % 10000) / 100), c % 100
  local G, S, C = GOLD, SILVER, COPPER
  if plain then G, S, C = "g", "s", "c" end
  if g > 0 then return string.format("%s%d%s %d%s", sign, g, G, s, S) end
  if s > 0 then return string.format("%s%d%s %d%s", sign, s, S, cc, C) end
  return string.format("%s%d%s", sign, cc, C)
end

function ns.Minutes(m)
  if not m then return "-" end
  if m < 60 then return string.format("%d min", floor(m + 0.5)) end
  return string.format("%dh %dm", floor(m / 60), floor(m % 60 + 0.5))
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
-- are worth in total (spawn spots x value per node), the node mix and the app's route
function ns.RankZones(skills)
  local d = WoWGoldFinderData
  local g = d and d.gather
  if not g or not g.zones then return {} end
  local out = {}
  for mapID, z in pairs(g.zones) do
    local total, count, nodes, profs = 0, 0, {}, {}
    -- the best kind you can gather here: grey kinds worth much less aren't worth stopping for
    local top = 0
    for fam in pairs(z.nodes or {}) do
      local f = g.families and g.families[fam]
      local sk = f and skills[f.prof]
      if sk and sk >= f.skill then top = math.max(top, f.value or 0) end
    end
    for fam, n in pairs(z.nodes or {}) do
      local f = g.families and g.families[fam]
      local sk = f and skills[f.prof]
      if sk and sk >= f.skill and not (ns.SkillColor(f.prof, f.skill, sk) == "grey" and (f.value or 0) < 0.7 * top) then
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
      local route = z.routes and z.routes[table.concat(keys, "+")]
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
    if sk and f.skill > sk then
      out[#out + 1] = { name = fam, prof = f.prof, skill = f.skill, away = f.skill - sk, value = f.value }
    end
  end
  table.sort(out, function(a, b) if a.away ~= b.away then return a.away < b.away end return a.name < b.name end)
  local res = {}
  for i = 1, min(limit or 4, #out) do res[i] = out[i] end
  return res
end

-------------------------------------------------------------------------------
-- the plan (same rules as the app: wowgold/planner.py)
-------------------------------------------------------------------------------
ns.MODES = { "gold", "hour", "quick" }
ns.MODE_LABEL = { gold = "Return on gold", hour = "Profit per hour", quick = "Quickest gold" }
local ZONE_TRAVEL = 10 -- extra minutes to reach a task in another zone

local function satisfied(t, skills)
  for _, prof in ipairs(t.needs or {}) do
    if not skills[prof] then return false end
  end
  return true
end

local ROI_CAP, CONCENTRATION, SOLID_EVIDENCE = 1.0, 0.5, 10

-- expected profit: the app's estimate (what's likely to sell, minus deposits) when present
function ns.Expected(t)
  return t.ev or (t.profit or 0) * (t.fill or 1)
end

function ns.TaskScore(t, mode, ctx)
  local expected = ns.Expected(t)
  local play = t.play or 5
  if t.map and ctx and ctx.map and t.map ~= ctx.map then play = play + ZONE_TRAVEL end
  if mode == "gold" then
    local need = (t.cost or 0) + (t.dep or 0)
    if need <= 0 then return nil end
    -- returns above 100% are mostly estimation error: don't let them win on their own
    return min(expected / need, ROI_CAP) / max(1, (t.sell_h or 48) / 24)
  elseif mode == "hour" then
    return expected / max(play, 1) * 60
  end
  local quick = t.ev24 or expected * min(1, 24 / max(t.sell_h or 48, 0.25))
  return quick, -(t.sell_h or 48)
end

-- ctx: {budget = copper, skills = {prof = skill} of everyone present, map = current map,
--       unproven = bool, max = n}. -> chosen tasks, totals
function ns.Plan(tasks, mode, ctx)
  ctx = ctx or {}
  local pool = {}
  for _, t in ipairs(tasks or {}) do
    -- unproven gear is never planned: its "value" is only some seller's asking price
    if (t.verified or (ctx.unproven and not t.gear)) and ns.Expected(t) > 0 and satisfied(t, ctx.skills or {}) then
      local s, tie = ns.TaskScore(t, mode, ctx)
      if s then pool[#pool + 1] = { t = t, s = s, tie = tie or 0 } end
    end
  end
  table.sort(pool, function(a, b) if a.s ~= b.s then return a.s > b.s end return a.tie > b.tie end)
  local budget = ctx.budget or 0
  local chosen, used, left = {}, {}, budget
  local totals = { cost = 0, profit = 0, play = 0, slowest = 0, deposits = 0 }
  for _, e in ipairs(pool) do
    if #chosen >= (ctx.max or 10) then break end
    local t = e.t
    local clash = false
    for _, k in ipairs(t.keys or {}) do if used[k] then clash = true end end
    local need = (t.cost or 0) + (t.dep or 0) -- the deposit to post is paid up front too
    local limit = left
    if (t.neff or 0) < SOLID_EVIDENCE then limit = min(left, budget * CONCENTRATION) end
    if not clash and need <= limit then
      chosen[#chosen + 1] = t
      for _, k in ipairs(t.keys or {}) do used[k] = true end
      left = left - need
      totals.cost = totals.cost + (t.cost or 0)
      totals.deposits = totals.deposits + (t.dep or 0)
      totals.profit = totals.profit + ns.Expected(t)
      totals.play = totals.play + (t.play or 0)
      totals.slowest = max(totals.slowest, t.sell_h or 0)
    end
  end
  totals.left = left
  return chosen, totals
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

function ns.KnownMember(name)
  local d = WoWGoldFinderData
  local p = d and d.party and name and d.party[name]
  if not p then return nil end
  return { name = name, surname = p.surname, level = p.level, skills = p.profs or {}, known = true }
end

-------------------------------------------------------------------------------
-- quests: progress of one accepted task
-------------------------------------------------------------------------------
-- counts(itemID) -> how many you have now; q = {task, counts0 = {[item] = n}, done = {[i] = true}}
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
  if n < 1 or n > 40 or i < 1 or i > n then return nil end
  buffer.n = n
  buffer[i] = payload
  for k = 1, n do if not buffer[k] then return nil end end
  local parts = {}
  for k = 1, n do parts[k] = buffer[k]; buffer[k] = nil end
  buffer.n = nil
  return table.concat(parts)
end

return ns

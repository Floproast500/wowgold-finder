-- WoW Gold Finder: creatures. The app's encyclopedia (Bestiary.lua: every hostile creature in
-- WoW: Forever, from forever-db) says what a kill drops and is worth, and where it lives. Here
-- that becomes gold and XP an hour at your level and kill speed, on enemy tooltips and in the
-- Enemies and Farming tabs. The addon also measures the XP your kills really give and notes the
-- moves creatures use (the app keeps both).
local ADDON, ns = ...
ns = ns or {}

local RANK_NAME = { [0] = "Normal", [1] = "Elite", [2] = "Rare elite", [3] = "Boss", [4] = "Rare" }
local ELITE = { [1] = true, [2] = true, [3] = true }
ns.RANK_NAME, ns.ELITE = RANK_NAME, ELITE
local MIN_XP_KILLS = 10 -- measured kills before your own XP ratio replaces the formula

-------------------------------------------------------------------------------
-- reading the app's packed creature strings (decoded only when needed)
-------------------------------------------------------------------------------
local function split(s, sep)
  local out, i = {}, 1
  if not s or s == "" then return out end
  while true do
    local j = s:find(sep, i, true)
    if not j then out[#out + 1] = s:sub(i) return out end
    out[#out + 1] = s:sub(i, j - 1)
    i = j + 1
  end
end
ns.Split = split

local cache = setmetatable({}, { __mode = "v" })

function ns.Bestiary()
  local b = WoWGoldFinderBestiary
  if type(b) == "table" and type(b.mobs) == "table" then return b end
  return nil
end

-- one creature: name, levels, rank, zone, money and item value a kill, walk, respawn cap
-- (name|sub|min|max|rank|type|map|spawns|money|items|walk|cap|drops|spots|moves|dungeon|reaction)
function ns.Mob(npc)
  local b = ns.Bestiary()
  local s = b and b.mobs[npc]
  if not s then return nil end
  local m = cache[npc]
  if m then return m end
  local f = split(s, "|")
  local function num(i) return tonumber(f[i]) end
  local function str(i) return (f[i] and f[i] ~= "") and f[i] or nil end
  m = {
    npc = npc, name = f[1] or "?", sub = str(2), min = num(3), max = num(4), rank = num(5) or 0, type = str(6),
    map = num(7), spawns = num(8) or 0, money = tonumber((f[9] or ""):match("^[%d%.]+")) or 0,
    moneyEst = (f[9] or ""):find("e", 1, true) ~= nil, items = num(10) or 0, walk = num(11), cap = num(12),
    dungeon = str(16), reaction = ({ n = "neutral", A = "Alliance", H = "Horde" })[f[17] or ""] or "hostile",
    family = str(18), respawn = num(19), note = str(21), kills = num(22) or 0, world = num(23) or 0,
    raw = { drops = f[13], spots = f[14], moves = f[15], zones = f[24], elsewhere = f[25] },
  }
  local lo, hi = (f[20] or ""):match("^(%d+)%.(%d+)$")
  if lo then m.coin = { tonumber(lo), tonumber(hi) } end
  m.min, m.max = m.min or m.max, m.max or m.min
  m.zone = m.map and b.zones and b.zones[m.map] or nil
  m.value = m.money + m.items
  cache[npc] = m
  return m
end

-- every zone it lives in: {{map, name, spawns}}, most spawns first
function ns.MobZones(m)
  local out = {}
  local b = ns.Bestiary()
  for _, z in ipairs(split(m.raw.zones, ";")) do
    local map, n = z:match("^(%d+)~(%d+)$")
    if map then
      map = tonumber(map)
      out[#out + 1] = { map, (b and b.zones and b.zones[map]) or ("map " .. map), tonumber(n) }
    end
  end
  return out
end

-- every creature type in the encyclopedia (Beast, Humanoid...), sorted
function ns.MobTypes()
  local b = ns.Bestiary()
  if not b then return {} end
  if b._types then return b._types end
  local seen, out = {}, {}
  for _, s in pairs(b.mobs) do
    local t = s:match("^[^|]*|[^|]*|[^|]*|[^|]*|[^|]*|([^|]*)")  -- field 6: the creature type
    if t and t ~= "" and not seen[t] then seen[t] = true out[#out + 1] = t end
  end
  table.sort(out)
  b._types = out
  return out
end

-- what it drops: {{item, chance, unit (value of one), src, seen, of, grey}}, most valuable first
function ns.MobDrops(m)
  if m.drops then return m.drops end
  local out = {}
  for _, d in ipairs(split(m.raw.drops, ";")) do
    local p = split(d, ".")
    local id = tonumber(p[1])
    if id then
      out[#out + 1] = { item = id, chance = (tonumber(p[2]) or 0) / 10000, unit = tonumber(p[3]) or 0, src = p[4],
                        seen = tonumber(p[5] or ""), of = tonumber(p[6] or ""), grey = p[7] == "1" }
    end
  end
  table.sort(out, function(a, b) return a.chance * a.unit > b.chance * b.unit end)
  m.drops = out
  return out
end

-- where it spawns (every spawn point, in thousandths of the map): map, {{x, y}}. With a map: its
-- spawn points on that map (one of its other zones), or nil
function ns.MobSpots(m, onMap)
  if onMap and onMap ~= ns.MobSpots(m) then
    for _, part in ipairs(split(m.raw.elsewhere, ";")) do
      local map, coords = part:match("^(%d+):(.*)$")
      if tonumber(map) == onMap then
        local out, c = {}, split(coords, ".")
        for i = 1, #c - 1, 2 do
          local x, y = tonumber(c[i]), tonumber(c[i + 1])
          if x and y then out[#out + 1] = { x, y } end
        end
        return onMap, out
      end
    end
    return nil
  end
  if m.spots then return m.spotMap, m.spots end
  local out = {}
  local map, coords = (m.raw.spots or ""):match("^(%d+):(.*)$")
  local c = split(coords, ".")
  for i = 1, #c - 1, 2 do
    local x, y = tonumber(c[i]), tonumber(c[i + 1])
    if x and y then out[#out + 1] = { x, y } end
  end
  m.spotMap, m.spots = tonumber(map), out
  return m.spotMap, out
end

-- moves it was seen using: the app's list plus what you've seen since
function ns.MobMoves(m)
  local seen, order = {}, {}
  for _, mv in ipairs(split(m.raw.moves, ";")) do
    local name, n = mv:match("^(.*)~(%d+)$")
    if name and name ~= "" then
      if not seen[name] then order[#order + 1] = name end
      seen[name] = math.max(seen[name] or 0, tonumber(n) or 1)
    end
  end
  local mine = ns.db and ns.db.mobSpells and ns.db.mobSpells[m.npc]
  for name, n in pairs(mine or {}) do
    if not seen[name] then order[#order + 1] = name end
    seen[name] = math.max(seen[name] or 0, n)
  end
  local out = {}
  for _, name in ipairs(order) do out[#out + 1] = { name, seen[name] } end
  table.sort(out, function(a, b) return a[2] > b[2] end)
  return out
end

function ns.MobLevelText(m)
  if not m.min then return "?" end
  if m.max and m.max ~= m.min then return m.min .. "-" .. m.max end
  return tostring(m.min)
end

-------------------------------------------------------------------------------
-- XP (the Classic formula WoW: Forever uses)
-------------------------------------------------------------------------------
local ZD = { { 7, 5 }, { 9, 6 }, { 11, 7 }, { 15, 8 }, { 19, 9 }, { 29, 11 }, { 39, 12 }, { 44, 13 }, { 49, 14 }, { 54, 15 }, { 59, 16 } }
function ns.ZeroDifference(level)
  for _, z in ipairs(ZD) do if level <= z[1] then return z[2] end end
  return 17
end

function ns.GreyLevel(level)
  if level <= 5 then return 0 end
  if level <= 39 then return level - math.floor(level / 10) - 5 end
  if level <= 59 then return level - math.floor(level / 5) - 1 end
  return level - 9
end

-- XP for one kill at your level, before the rested bonus
function ns.KillXP(mobLevel, level, rank)
  if not mobLevel or not level or mobLevel <= ns.GreyLevel(level) then return 0 end
  local base = level * 5 + 45
  local xp
  if mobLevel >= level then xp = base * (1 + 0.05 * math.min(4, mobLevel - level))
  else xp = base * (1 - (level - mobLevel) / ns.ZeroDifference(level)) end
  xp = math.max(0, xp)
  if ELITE[rank or 0] then xp = xp * 2 end
  return math.floor(xp + 0.5)
end

-- what your kills really give compared with the formula (1 until measured)
function ns.XPRatio()
  local c = ns.db and ns.db.xpCal
  if c and (c.kills or 0) >= MIN_XP_KILLS and c.ratio then return c.ratio, c.kills end
  return 1, c and c.kills or 0
end

-- your rested XP pool (doubles kill XP until it runs out)
function ns.Rested()
  local r = GetXPExhaustion and ns.Plain(GetXPExhaustion())
  return type(r) == "number" and r or 0
end

function ns.WithRest(xpH, rested) return xpH + math.min(rested or 0, xpH) end

-- (score, label): lower is easier. Level gap and elite status matter most, then fight time.
function ns.Ease(mobLevel, level, rank, fight)
  local gap = (mobLevel or level) - level
  local score = fight * (ELITE[rank or 0] and 3 or 1) * (1.25 ^ math.max(0, gap))
  if rank == 3 then return score * 3, "Boss" end
  if ELITE[rank or 0] or gap >= 4 then return score, "Very hard" end
  if gap >= 2 then return score, "Hard" end
  if gap >= -2 then return score, "Fair" end
  return score, "Easy"
end
ns.EASE_ORDER = { Easy = 0, Fair = 1, Hard = 2, ["Very hard"] = 3, Boss = 4 }
ns.EASE_COLOR = { Easy = "40ff40", Fair = "ffff40", Hard = "ff9933", ["Very hard"] = "ff4040", Boss = "c070ff" }

-------------------------------------------------------------------------------
-- a creature at your level: kills an hour, gold an hour, XP an hour
-------------------------------------------------------------------------------
function ns.MobRate(m, level, comp)
  local model = (ns.Bestiary() or {}).model or {}
  local c = ns.Combat and ns.Combat()
  local lv = m.max or m.min or level
  local fight = (ns.FightSeconds and ns.FightSeconds(lv, level, c and c.ratio or 1) or 15)
    * (ELITE[m.rank] and (model.elite_hp or 3) or 1)
  -- (the app's kill time: looting, then this creature's own walk to the next one)
  local perKill = ns.KillSeconds(fight, model.loot_s or 3, m.walk or 5, c, model.rest, model.measured_walk)
  local bySpeed = 3600 / perKill
  -- only ever inside a dungeon (no spawn point outside): not something to farm
  if m.dungeon and (m.spawns or 0) == 0 and (m.raw.zones or "") == "" then return 0, fight, perKill, "dungeon" end
  -- (respawns at your Competition: the Enemies and Farming tabs change it)
  local cap = (m.cap and m.cap > 0) and ns.SpawnCap(m.cap, (ns.Bestiary() or {}).comp, comp or "enemies_competition") or nil
  local kills = cap and math.min(bySpeed, cap) or bySpeed
  return kills, fight, perKill, (cap and cap < bySpeed) and "respawns" or "kill speed"
end

function ns.MobRow(m, level, rested, comp)
  local kills, fight, perKill, limit = ns.MobRate(m, level, comp)
  local lv = m.max or m.min or level
  local xp = math.floor(ns.KillXP(lv, level, m.rank) * ns.XPRatio() + 0.5)
  local score, label = ns.Ease(lv, level, m.rank, fight)
  local xpH = xp * kills
  return { m = m, kills = kills, fight = fight, perKill = perKill, limit = limit, gold = m.value * kills,
           xp = xp, xpH = xpH, xpRested = ns.WithRest(xpH, rested or 0), ease = score, easeLabel = label }
end

-- every creature matching a filter, as rows at your level
-- f: {q = text, lo, hi, rank = "all"|"normal"|"elite"|"rare", map = uiMap, noDungeons, minSpawns, xp = only ones giving XP}
function ns.MobRows(level, f)
  local b = ns.Bestiary()
  if not b then return {} end
  f = f or {}
  local q = f.q and f.q ~= "" and f.q:lower() or nil
  local rested = ns.Rested()
  local out = {}
  for npc, s in pairs(b.mobs) do
    -- cheap checks on the packed string first
    if not q or s:lower():find(q, 1, true) then
      local m = ns.Mob(npc)
      local lv = m and (m.max or m.min) or 0
      local ok = m ~= nil
      if ok and f.lo and lv < f.lo then ok = false end
      if ok and f.hi and (m.min or lv) > f.hi then ok = false end
      if ok and f.rank == "normal" and m.rank ~= 0 then ok = false end
      if ok and f.rank == "elite" and not ELITE[m.rank] then ok = false end
      if ok and f.rank == "rare" and m.rank ~= 2 and m.rank ~= 4 then ok = false end
      if ok and f.rank == "rareelite" and m.rank ~= 4 then ok = false end
      if ok and f.rank == "boss" and m.rank ~= 3 then ok = false end
      if ok and f.type and m.type ~= f.type then ok = false end
      if ok and f.drops and (m.raw.drops or "") == "" then ok = false end
      if ok and f.map and m.map ~= f.map then ok = false end
      if ok and f.noDungeons and m.dungeon then ok = false end
      if ok and f.minSpawns and (m.spawns or 0) < f.minSpawns then ok = false end
      if ok and q then
        local hay = (m.name .. " " .. (m.sub or "") .. " " .. (m.type or "") .. " " .. (m.zone or "")):lower()
        ok = hay:find(q, 1, true) ~= nil
      end
      if ok then
        local r = ns.MobRow(m, level, rested, f.comp)
        if not f.xp or r.xp > 0 then out[#out + 1] = r end
      end
    end
  end
  return out
end

function ns.MobSorter(by, thenBy)
  thenBy = thenBy == "xp" and "xpRested" or "gold"
  if by == "gold" then return function(a, b) return a.gold > b.gold end end
  if by == "xp" then return function(a, b) return a.xpRested > b.xpRested end end
  if by == "level" then return function(a, b)
    local la, lb = a.m.max or 0, b.m.max or 0
    if la ~= lb then return la < lb end
    return a.m.name < b.m.name
  end end
  if by == "name" then return function(a, b) return a.m.name < b.m.name end end
  if by == "value" then return function(a, b)
    if a.m.value ~= b.m.value then return a.m.value > b.m.value end
    return a.m.name < b.m.name
  end end
  -- easiest first; among the same ease, the most gold (or XP) an hour
  return function(a, b)
    local ea, eb = ns.EASE_ORDER[a.easeLabel] or 5, ns.EASE_ORDER[b.easeLabel] or 5
    if ea ~= eb then return ea < eb end
    return a[thenBy] > b[thenBy]
  end
end

-- a farming quest for a creature: its spawn spots on your map, kills counted
-- the loop to walk for a creature: the app's route (from its XP or farming list) when it sent one,
-- otherwise its spawn spots put in walking order (nearest next, starting from the first)
function ns.MobRoute(m, map, spots)
  local fd = (ns.Data() or {}).farming or {}
  local xr = (fd.xp_routes or {})[m.npc]
  if xr and xr.map == map and #(xr.waypoints or {}) > 0 then return xr.waypoints end
  for _, r in ipairs(fd.rows or {}) do
    if r.npc == m.npc and r.map == map and #(r.waypoints or {}) > 0 then return r.waypoints end
  end
  local left, out = {}, {}
  for i, s in ipairs(spots or {}) do left[i] = s end
  local cur = table.remove(left, 1)
  while cur do
    out[#out + 1] = cur
    local bi, bd = nil, math.huge
    for i, s in ipairs(left) do
      local d = (s[1] - cur[1]) ^ 2 + (s[2] - cur[2]) ^ 2
      if d < bd then bi, bd = i, d end
    end
    cur = bi and table.remove(left, bi) or nil
  end
  return out
end

function ns.MobQuest(m, goldH)
  local map, spots = ns.MobSpots(m)
  local items = {}
  for _, d in ipairs(ns.MobDrops(m)) do items[#items + 1] = d.item end
  return {
    id = "farm:" .. m.npc .. ":" .. (map or 0), kind = "farm", npc = m.npc, title = "Farm " .. m.name .. " in " .. (m.zone or "?"),
    map = map, zone = m.zone, waypoints = ns.MobRoute(m, map, spots), spots = spots, profit = math.floor(goldH or 0), cost = 0, play = 60,
    verified = false,
    steps = { { ["do"] = "farm", npc = m.npc, name = m.name, map = map, zone = m.zone, minutes = 60, items = items } },
  }
end

function ns.NpcOf(guid)
  guid = ns.Plain(guid)
  if type(guid) ~= "string" then return nil end
  local kind, _, _, _, _, id = strsplit("-", guid)
  if kind ~= "Creature" then return nil end
  return tonumber(id)
end

if not CreateFrame then return end

-------------------------------------------------------------------------------
-- tracking a creature: a map pin on the nearest spawn and the line to follow
-------------------------------------------------------------------------------
function ns.NearestSpot(map, spots)
  local here, _, px, py = ns.Where()
  local best, bd = 1, math.huge
  if here == map and px then
    for i, s in ipairs(spots) do
      local d = (s[1] - px * 1000) ^ 2 + (s[2] - py * 1000) ^ 2
      if d < bd then best, bd = i, d end
    end
  end
  return best
end

-- a map pin (and the line to follow) at a place: map id, x/y in permille
function ns.PinPlace(map, x, y, title)
  if not map or map == 0 or not x then return false end
  if C_Map and C_Map.SetUserWaypoint and UiMapPoint and ns.FeatureOn("pins") then
    local ok = pcall(C_Map.SetUserWaypoint, UiMapPoint.CreateFromCoordinates(map, x / 1000, y / 1000))
    if ok and C_SuperTrack and C_SuperTrack.SetSuperTrackedUserWaypoint then pcall(C_SuperTrack.SetSuperTrackedUserWaypoint, true) end
  end
  if ns.NavigateTo then ns.NavigateTo(map, x / 1000, y / 1000, title) end
  return true
end

function ns.TrackCreature(npc, quiet)
  local m = ns.Mob(npc)
  if not m then
    if not quiet then ns.Print("That creature isn't in the app's encyclopedia yet (/reload after the app's next update).") end
    return false
  end
  local map, spots = ns.MobSpots(m)
  if not map or #spots == 0 then
    if not quiet then ns.Print(m.name .. ": no known spawn points.") end
    return false
  end
  local s = spots[ns.NearestSpot(map, spots)]
  if C_Map and C_Map.SetUserWaypoint and UiMapPoint and ns.FeatureOn("pins") then
    local ok = pcall(C_Map.SetUserWaypoint, UiMapPoint.CreateFromCoordinates(map, s[1] / 1000, s[2] / 1000))
    if ok and C_SuperTrack and C_SuperTrack.SetSuperTrackedUserWaypoint then pcall(C_SuperTrack.SetSuperTrackedUserWaypoint, true) end
  end
  if ns.NavigateTo then ns.NavigateTo(map, s[1] / 1000, s[2] / 1000, m.name) end
  ns.db.tracking = { npc = npc, ts = time() }
  ns.Say("chatPins", string.format("Tracking %s (level %s) in %s: the map pin is on the nearest of its %d spawn points.",
    m.name, ns.MobLevelText(m), m.zone or "?", m.spawns or #spots))
  return true
end

-- "Track" clicked in the app: follow it once the new data is loaded
ns.On("WGF_READY", function()
  local t = (ns.Data() or {}).track
  if type(t) == "table" and t.kind == "creature" and t.id and (t.ts or 0) > (ns.db.trackedFromApp or 0) then
    ns.db.trackedFromApp = t.ts or time()
    if C_Timer then C_Timer.After(3, function() ns.TrackCreature(t.id) end) else ns.TrackCreature(t.id) end
  end
end)

-------------------------------------------------------------------------------
-- enemy tooltips: what it drops, gold and XP an hour at your level
-------------------------------------------------------------------------------
local MAX_TIP_DROPS = 12

local function unitLines(tt, guid)
  if not ns.db or ns.db.settings.mobTooltip == false then return end
  local npc = ns.NpcOf(guid)
  local m = npc and ns.Mob(npc)
  if not m then return end
  local level = ns.Plain(UnitLevel("player")) or 1
  local r = ns.MobRow(m, level, ns.Rested())
  tt:AddLine(" ")
  tt:AddDoubleLine("WoW Gold Finder", string.format("%.0f kills an hour", r.kills), 1, 0.82, 0, 0.7, 0.7, 0.7)
  -- how hard it is for you (the game's enemy-difficulty colours) and the moves it's been seen using
  local ec = ns.EASE_COLOR[r.easeLabel] or "ffffff"
  tt:AddDoubleLine("For you", r.easeLabel .. string.format(" (a kill about %.0f s)", r.perKill), 0.85, 0.75, 0.45,
    tonumber(ec:sub(1, 2), 16) / 255, tonumber(ec:sub(3, 4), 16) / 255, tonumber(ec:sub(5, 6), 16) / 255)
  local moves = ns.MobMoves(m)
  if #moves > 0 then
    local names = {}
    for i = 1, math.min(4, #moves) do names[i] = moves[i][1] end
    tt:AddLine("Moves seen: " .. table.concat(names, ", ") .. (#moves > 4 and string.format(" (+%d more)", #moves - 4) or ""), 0.85, 0.85, 0.85, true)
  else
    tt:AddLine("Moves seen: none yet", 0.6, 0.6, 0.6)
  end
  tt:AddDoubleLine("Each kill", ns.Money(m.value) .. (m.moneyEst and " (est.)" or ""), 0.85, 0.75, 0.45, 1, 1, 1)
  local drops = ns.MobDrops(m)
  for i = 1, math.min(MAX_TIP_DROPS, #drops) do
    local d = drops[i]
    tt:AddDoubleLine(string.format("  %s  %s%%", ns.ItemName(d.item), d.chance >= 0.1 and string.format("%.0f", d.chance * 100)
        or string.format("%.1f", d.chance * 100)),
      d.unit > 0 and (ns.Money(d.chance * d.unit * r.kills) .. "/h") or "-", 0.8, 0.8, 0.8, 0.8, 0.8, 0.8)
  end
  if #drops > MAX_TIP_DROPS then tt:AddLine(string.format("  +%d more (/wgf enemies)", #drops - MAX_TIP_DROPS), 0.6, 0.6, 0.6) end
  if m.money > 0 then
    tt:AddDoubleLine("  Money", ns.Money(m.money * r.kills) .. "/h", 0.8, 0.8, 0.8, 0.8, 0.8, 0.8)
  end
  tt:AddDoubleLine("Gold an hour", ns.Money(r.gold), 0.85, 0.75, 0.45, 0.25, 1, 0.25)
  if r.xp > 0 then
    local rested = ns.Rested()
    tt:AddDoubleLine(string.format("XP: %d a kill", r.xp), rested > 0 and string.format("%d/h (%d rested)", r.xpH, r.xpRested)
      or string.format("%d an hour", r.xpH), 0.85, 0.75, 0.45, 0.6, 0.8, 1)
  else
    tt:AddLine("No XP at your level", 0.5, 0.5, 0.5)
  end
  local age = ns.PricesOld and ns.PricesOld()
  if age then tt:AddLine(string.format("values from prices %s old", ns.Hours(age)), 0.6, 0.6, 0.6) end
  tt:Show()
end
ns.UnitTooltipLines = unitLines

ns.On("WGF_READY", function()
  if TooltipDataProcessor and Enum and Enum.TooltipDataType and Enum.TooltipDataType.Unit then
    TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Unit, function(tt, data)
      if tt ~= GameTooltip then return end
      local guid = data and ns.Plain(data.guid)
      if not guid and tt.GetUnit then
        local ok, _, unit = pcall(tt.GetUnit, tt)
        if ok and unit then local okg, g = pcall(UnitGUID, unit) guid = okg and ns.Plain(g) or nil end
      end
      unitLines(tt, guid)
    end)
  elseif GameTooltip and GameTooltip.HookScript then
    pcall(GameTooltip.HookScript, GameTooltip, "OnTooltipSetUnit", function(tt)
      local ok, _, unit = pcall(tt.GetUnit, tt)
      if ok and unit then local okg, g = pcall(UnitGUID, unit) unitLines(tt, okg and g or nil) end
    end)
  end
end)

-------------------------------------------------------------------------------
-- moves creatures use (seen on your target, focus and nameplates; never the combat log)
-------------------------------------------------------------------------------
local MAX_MOBS_WITH_MOVES = 3000
local seenCast, seenCount, mobsWithMoves = {}, 0, nil

local function recordCast(unit, castGUID, spellID)
  if not ns.db or ns.db.settings.recordMoves == false then return end
  unit, spellID, castGUID = ns.Plain(unit), ns.Plain(spellID), ns.Plain(castGUID)
  if type(unit) ~= "string" or not (unit == "target" or unit == "focus" or unit:find("^nameplate%d")) then return end
  local okp, isPlayer = pcall(UnitIsPlayer, unit)
  if not okp or ns.Plain(isPlayer) ~= false then return end
  local okc, canAttack = pcall(UnitCanAttack, "player", unit)
  if not okc or not ns.Plain(canAttack) then return end
  local okg, guid = pcall(UnitGUID, unit)
  local npc = okg and ns.NpcOf(guid)
  if not npc or type(spellID) ~= "number" then return end
  if type(castGUID) == "string" then
    if seenCast[castGUID] then return end
    seenCast[castGUID], seenCount = true, seenCount + 1
    if seenCount > 400 then seenCast, seenCount = {}, 0 end
  end
  local name
  if C_Spell and C_Spell.GetSpellName then name = C_Spell.GetSpellName(spellID) end
  if not name and GetSpellInfo then name = GetSpellInfo(spellID) end
  name = ns.Plain(name)
  if type(name) ~= "string" or name == "" then return end
  local all = ns.db.mobSpells or {}
  ns.db.mobSpells = all
  if not mobsWithMoves then
    mobsWithMoves = 0
    for _ in pairs(all) do mobsWithMoves = mobsWithMoves + 1 end
  end
  local t = all[npc]
  if not t then
    if mobsWithMoves >= MAX_MOBS_WITH_MOVES then return end
    t, mobsWithMoves = {}, mobsWithMoves + 1
    all[npc] = t
  end
  t[name] = (t[name] or 0) + 1
end
ns.RecordCast = recordCast
ns.On("UNIT_SPELLCAST_SUCCEEDED", recordCast)
ns.On("UNIT_SPELLCAST_CHANNEL_START", recordCast)

-------------------------------------------------------------------------------
-- enemies' level and elite / rare mark, seen on your target, mouseover and nameplates: the app
-- has neither for many of WoW: Forever's own creatures. Kept as "rank.lowest.highest level".
-------------------------------------------------------------------------------
local MAX_MOB_FACTS = 5000
local RANK_OF = { normal = 0, trivial = 0, minus = 0, elite = 1, rareelite = 2, worldboss = 3, rare = 4 }
local mobFactCount

local function recordUnit(unit)
  if not ns.db or not ns.FeatureOn("recordCreatures") then return end
  unit = ns.Plain(unit)
  if type(unit) ~= "string" then return end
  local okp, isPlayer = pcall(UnitIsPlayer, unit)
  if not okp or ns.Plain(isPlayer) ~= false then return end
  local okg, guid = pcall(UnitGUID, unit)
  local npc = okg and ns.NpcOf(ns.Plain(guid))
  if not npc then return end
  local okc, cls = pcall(UnitClassification, unit)
  local okl, lv = pcall(UnitLevel, unit)
  local rank = okc and RANK_OF[ns.Plain(cls) or ""]
  lv = okl and ns.Plain(lv) or nil
  if not rank or type(lv) ~= "number" or lv < 1 then return end  -- (-1: a skull, level unknown)
  local all = ns.db.mobFacts or {}
  ns.db.mobFacts = all
  if not mobFactCount then
    mobFactCount = 0
    for _ in pairs(all) do mobFactCount = mobFactCount + 1 end
  end
  local have = all[npc]
  local r, lo, hi = (have or ""):match("^(%d+)%.(%d+)%.(%d+)$")
  if not have then
    if mobFactCount >= MAX_MOB_FACTS then return end
    mobFactCount = mobFactCount + 1
  end
  lo, hi = tonumber(lo), tonumber(hi)
  local fact = string.format("%d.%d.%d", rank, math.min(lo or lv, lv), math.max(hi or lv, lv))
  if fact ~= have then all[npc] = fact end
end
ns.RecordUnit = recordUnit
ns.On("PLAYER_TARGET_CHANGED", function() recordUnit("target") end)
ns.On("UPDATE_MOUSEOVER_UNIT", function() recordUnit("mouseover") end)
ns.On("NAME_PLATE_UNIT_ADDED", recordUnit)

-------------------------------------------------------------------------------
-- your XP: level, XP, rested pool (for the app), and what your kills really give
-------------------------------------------------------------------------------
local last = {}

local function readXP()
  local lv, xp, mx = ns.Plain(UnitLevel("player")), ns.Plain(UnitXP and UnitXP("player")), ns.Plain(UnitXPMax and UnitXPMax("player"))
  if type(lv) ~= "number" or type(xp) ~= "number" or type(mx) ~= "number" then return nil end
  return lv, xp, mx
end

function ns.SaveXP()
  if not ns.db then return end
  local lv, xp, mx = readXP()
  if not lv then return end
  local resting = IsResting and ns.Plain(IsResting())
  ns.db.xp = { level = lv, xp = xp, max = mx, rested = ns.Rested(), resting = resting and true or false, ts = time() }
  last = { level = lv, xp = xp, max = mx, rested = ns.Rested() }
end

local function ewma(old, new, w) if not old then return new end return old * (1 - w) + new * w end

-- XP gained just now from the creature you have targeted (dead): compare with the formula.
-- Not in a group (XP is shared there).
function ns.CalibrateXP(gained, mobLevel, rank, level, restedBefore)
  if not ns.FeatureOn("recordXP") or not gained or gained <= 0 or not mobLevel or mobLevel <= 0 then return end
  local expect = ns.KillXP(mobLevel, level, rank)
  if expect <= 0 then return end
  if (restedBefore or 0) > 0 then expect = expect + math.min(restedBefore, expect) end
  local c = ns.db.xpCal or { kills = 0 }
  ns.db.xpCal = c
  c.kills = (c.kills or 0) + 1
  c.ratio = ewma(c.ratio, math.min(5, math.max(0.2, gained / expect)), 0.1)
  c.ts = time()
end

local lastKill
ns.On("PLAYER_XP_UPDATE", function(unit)
  if unit and unit ~= "player" then return end
  local lv, xp, mx = readXP()
  if not lv then return end
  local gained
  if last.level == lv and last.xp then gained = xp - last.xp
  elseif last.level and lv == last.level + 1 and last.max and last.xp then gained = (last.max - last.xp) + xp end
  local grouped = IsInGroup and ns.Plain(IsInGroup())
  if gained and gained > 0 and not grouped then
    local okg, guid = pcall(UnitGUID, "target")
    guid = okg and ns.Plain(guid) or nil
    local okd, dead = pcall(UnitIsDead, "target")
    if guid and guid ~= lastKill and okd and ns.Plain(dead) and ns.NpcOf(guid) then
      lastKill = guid
      local okl, mlv = pcall(UnitLevel, "target")
      mlv = okl and ns.Plain(mlv) or nil
      local cls = UnitClassification and ns.Plain(UnitClassification("target"))
      local rank = (cls == "elite" or cls == "worldboss") and 1 or (cls == "rareelite" and 2) or 0
      if type(mlv) == "number" then ns.CalibrateXP(gained, mlv, rank, last.level, last.rested) end
    end
  end
  ns.SaveXP()
end)
ns.On("PLAYER_ENTERING_WORLD", function() ns.SaveXP() end)
ns.On("PLAYER_LEVEL_UP", function() if C_Timer then C_Timer.After(1, ns.SaveXP) else ns.SaveXP() end end)
ns.On("UPDATE_EXHAUSTION", function() ns.SaveXP() end)
ns.On("PLAYER_UPDATE_RESTING", function() ns.SaveXP() end)

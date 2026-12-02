-- WoW Gold Finder: where to farm. The creatures around your level that make the most gold an
-- hour: what a kill drops (money + items, at recorded drop rates, valued at your auction house)
-- times how many you can kill an hour (time to kill, looting, walking, resting, respawns).
-- Your real kill speed is measured from your fights and replaces the estimate.
local ADDON, ns = ...
if not CreateFrame then return end

local MIN_KILLS_MEASURED = 10
local MAX_ROWS = 40

local function farm() return (ns.Data() or {}).farming or {} end

-------------------------------------------------------------------------------
-- kill speed: the model, and what your fights say
-------------------------------------------------------------------------------
function ns.Combat()
  local c = ns.db and ns.db.combat
  if c and (c.kills or 0) >= MIN_KILLS_MEASURED then return c end
  return nil
end

-- seconds a fight with a creature of this level takes at your level (model x your measured ratio)
function ns.FightSeconds(mobLevel, level, ratio)
  local m = farm().model or {}
  local rel = math.min(2.5, math.max(0.4, (m.step or 1.12) ^ ((mobLevel or level) - level)))
  return ((m.base or 12) + (m.per_level or 0.25) * level) * rel * (ratio or 1)
end

-- kills an hour for a farming row at your level -> kills/h, fight s, seconds per kill, limited by
function ns.FarmRate(r, level)
  local m = farm().model or {}
  local c = ns.Combat()
  local fight = ns.FightSeconds(r.max or r.min, level, c and c.ratio or 1)
  local between = (r.handling or 3) + (r.walk or 5)
  local perKill
  if c then
    perKill = fight + math.max(c.downtime or 0, between)
  else
    perKill = (fight + between) / (1 - (m.rest or 0.25))
  end
  local bySpeed = 3600 / perKill
  local kills = math.min(bySpeed, r.cap or bySpeed)
  return kills, fight, perKill, (r.cap and r.cap < bySpeed) and "respawns" or "kill speed"
end

-- how a creature's level compares to yours (the game's own colours)
function ns.ConColor(mobLevel, level)
  local d = (mobLevel or level) - level
  if d >= 5 then return { 1, 0.1, 0.1 }, "much harder" end
  if d >= 3 then return { 1, 0.5, 0.25 }, "harder" end
  if d >= -2 then return { 1, 1, 0 }, "even" end
  local grey
  if level <= 5 then grey = 0 elseif level <= 39 then grey = level - math.floor(level / 10) - 5
  elseif level <= 59 then grey = level - math.floor(level / 5) - 1 else grey = level - 9 end
  if (mobLevel or level) > grey then return { 0.25, 0.75, 0.25 }, "easy" end
  return { 0.5, 0.5, 0.5 }, "no experience"
end

-- rows for your live level: {row, kills_h, gold_h, fight, limit}
function ns.FarmRows(level, band)
  local lo, hi = level - 6, level + 2
  if band == "easy" then lo, hi = level - 10, level - 3 end
  local out = {}
  for _, r in ipairs(farm().rows or {}) do
    local lv = r.max or r.min or 0
    if lv >= lo and lv <= hi then
      local kills, fight, perKill, limit = ns.FarmRate(r, level)
      out[#out + 1] = { row = r, kills = kills, gold = kills * (r.value or 0), fight = fight, perKill = perKill, limit = limit }
    end
  end
  return out
end

-------------------------------------------------------------------------------
-- measuring your fights (combat log): fight length vs the model, and the time between kills
-------------------------------------------------------------------------------
local fights, lastKill, active = {}, nil, 0
local DAMAGE = { SWING_DAMAGE = true, SPELL_DAMAGE = true, RANGE_DAMAGE = true, SPELL_PERIODIC_DAMAGE = true }

local function npcOf(guid)
  if type(guid) ~= "string" then return nil end
  local kind, _, _, _, _, id = strsplit("-", guid)
  if kind ~= "Creature" then return nil end
  return tonumber(id)
end

local function levelOf(npc)
  for _, r in ipairs(farm().rows or {}) do
    if r.npc == npc then return ((r.min or r.max) + (r.max or r.min)) / 2 end
  end
  return nil
end

local function ewma(old, new, w) if not old then return new end return old * (1 - w) + new * w end

function ns.RecordFight(npc, seconds, mobLevel, gap)
  local c = ns.db.combat or { kills = 0 }
  ns.db.combat = c
  c.kills = (c.kills or 0) + 1
  c.ts = time()
  local level = UnitLevel("player") or 1
  if mobLevel and mobLevel > 0 and seconds > 1 and seconds < 180 then
    local sample = math.min(5, math.max(0.2, seconds / ns.FightSeconds(mobLevel, level, 1)))
    c.ratio = ewma(c.ratio, sample, 0.1)
    c.fights = (c.fights or 0) + 1
  end
  if gap and gap >= 0 and gap < 120 then c.downtime = ewma(c.downtime, gap, 0.1) end
  -- farming quests count their creature
  for _, q in pairs(ns.db.quests or {}) do
    if q.task.kind == "farm" and q.task.npc == npc then q.kills = (q.kills or 0) + 1 end
  end
end

ns.On("COMBAT_LOG_EVENT_UNFILTERED", function()
  if not CombatLogGetCurrentEventInfo or not ns.db then return end
  local ok, _, sub, _, src, _, _, _, dst = pcall(CombatLogGetCurrentEventInfo)
  if not ok or not sub then return end
  local now = GetTime and GetTime() or time()
  if DAMAGE[sub] and (src == UnitGUID("player") or (UnitGUID("pet") and src == UnitGUID("pet"))) and not fights[dst] then
    local npc = npcOf(dst)
    if npc then
      local lvl
      if UnitGUID("target") == dst then lvl = UnitLevel("target") end
      fights[dst] = { start = now, npc = npc, level = (lvl and lvl > 0) and lvl or levelOf(npc),
                      gap = (active == 0 and lastKill) and (now - lastKill) or nil }
      active = active + 1
    end
  elseif sub == "UNIT_DIED" and fights[dst] then
    local f = fights[dst]
    fights[dst] = nil
    active = math.max(0, active - 1)
    lastKill = now
    ns.RecordFight(f.npc, now - f.start, f.level, f.gap)
    if ns.UpdateTracker then ns.UpdateTracker() end
  end
end)
ns.On("PLAYER_REGEN_ENABLED", function()  -- out of combat: forget fights that never ended (evade, flee)
  local now = GetTime and GetTime() or time()
  for g, f in pairs(fights) do if now - f.start > 60 then fights[g] = nil end end
  active = 0
  for _ in pairs(fights) do active = active + 1 end
end)

-------------------------------------------------------------------------------
-- the Farming tab
-------------------------------------------------------------------------------
function ns.FarmQuest(e)
  local r = e.row
  local items = {}
  for _, dr in ipairs(r.drops or {}) do items[#items + 1] = dr[1] end
  return {
    id = "farm:" .. r.npc .. ":" .. r.map, kind = "farm", npc = r.npc, title = "Farm " .. r.name .. " in " .. r.zone,
    map = r.map, zone = r.zone, waypoints = r.waypoints or {}, spots = r.spots, profit = math.floor(e.gold),
    cost = 0, play = 60, verified = (r.proven or 0) >= 0.5,
    steps = { { ["do"] = "farm", npc = r.npc, name = r.name, map = r.map, zone = r.zone, minutes = 60, items = items } },
  }
end

local function build(page)
  page.head = ns.OneLine(ns.Text(page, "GameFontHighlight"))
  page.head:SetPoint("TOPLEFT", 2, -2)
  page.head:SetPoint("TOPRIGHT", -2, -2)
  page.speed = ns.OneLine(ns.Text(page, "GameFontHighlightSmall"))
  page.speed:SetPoint("TOPLEFT", 2, -20)
  page.speed:SetPoint("TOPRIGHT", -2, -20)
  page.band = ns.Choice(page, "Show:", {
    { value = "level", label = "My level", tip = "Creatures from 6 levels below you to 2 above: the most gold for the time." },
    { value = "easy", label = "Easy kills", tip = "Creatures 3 to 10 levels below you: quick, safe kills (no experience at the low end)." },
  }, function() return ns.db.settings.farmBand or "level" end,
     function(v) ns.db.settings.farmBand = v ns.RefreshOpen() end, 92)
  page.band:SetPoint("TOPLEFT", 2, -40)
  page.sort = ns.Choice(page, "Sort by:", {
    { value = "gold", label = "Gold/hour", tip = "Most gold an hour first (kills an hour x what a kill drops)." },
    { value = "kill", label = "Per kill", tip = "Most gold for each kill first." },
    { value = "sure", label = "Most recorded", tip = "Creatures with the most recorded kills first: the surest drop rates." },
  }, function() return ns.db.settings.farmSort or "gold" end,
     function(v) ns.db.settings.farmSort = v ns.RefreshOpen() end, 100)
  page.sort:SetPoint("TOPLEFT", page.band, "TOPRIGHT", 18, 0)
  page.list = ns.List(page, 38)
  page.list:SetPoint("TOPLEFT", 0, -68)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.hint = ns.Hint(page, "Click to start farming it as a quest: its spawn spots go on your map and a line leads you there.")
end

local function farmTip(e, level)
  local r = e.row
  local _, con = ns.ConColor(r.max or r.min, level)
  local lines = { string.format("%s  (level %d%s, %s)", r.name, r.min or 0, (r.max and r.max ~= r.min) and ("-" .. r.max) or "", con) }
  lines[#lines + 1] = string.format("|cff40ff40About %s an hour|r: %.0f kills an hour x %s a kill", ns.Money(e.gold), e.kills, ns.Money(r.value or 0))
  lines[#lines + 1] = string.format("Each kill: %s money%s, %s in items%s", ns.Money(r.money or 0),
    r.money_est and " (estimate for its level)" or "", ns.Money(r.items or 0), (r.skin or 0) > 0 and (", " .. ns.Money(r.skin) .. " skinning") or "")
  lines[#lines + 1] = " "
  lines[#lines + 1] = string.format("Drops (from %d recorded kills):", r.kills or 0)
  for _, dr in ipairs(r.drops or {}) do
    lines[#lines + 1] = string.format("  %s: %.0f%% of kills, %s a kill", ns.ItemName(dr[1]), dr[2] * 100, ns.Money(dr[3]))
  end
  if (r.world or 0) > 0 then
    lines[#lines + 1] = string.format("  Random gear and recipes: %s a kill (pooled over every recorded kill at this level)", ns.Money(r.world))
  end
  lines[#lines + 1] = " "
  local c = ns.Combat()
  lines[#lines + 1] = string.format("A kill takes about %.0f s: %.0f s fighting%s, then looting and walking to the next one%s.",
    e.perKill, e.fight, c and " (measured from your fights)" or " (estimate for your level)", c and "" or ", plus resting")
  if e.limit == "respawns" then
    lines[#lines + 1] = string.format("|cffff9933Limited by respawns: %d spawns on the loop, about %.0f kills an hour.|r", r.spawns or 0, r.cap or 0)
  end
  if (r.kills or 0) < 15 then lines[#lines + 1] = "|cffff9933Few recorded kills: the drop rates are rough.|r" end
  lines[#lines + 1] = string.format("|cffaaaaaa%s: %d spawn spots. Click: farm it as a quest (spots on your map, a line to follow).|r", r.zone or "?", r.spawns or 0)
  return lines
end

local function refresh(page)
  page.band:Update()
  page.sort:Update()
  local f = farm()
  if not ns.HasData() or not f.rows then
    page.head:SetText("No farming data from the app yet.")
    page.speed:SetText("In the app: Setup -> In-game addon -> Update, then type /reload here.")
    page.list:Set({}, "Once the app has sent its data, the best creatures to farm at your level appear here.")
    return
  end
  local level = UnitLevel("player") or f.level or 1
  local c = ns.Combat()
  page.head:SetText(string.format("Best creatures to farm at level %d", level))
  page.speed:SetText(c and string.format("|cff40ff40Kill speed measured from your last fights|r (%d kills): fights take %.0f%% of the usual time, %.0f s between kills.",
      c.kills or 0, (c.ratio or 1) * 100, c.downtime or 0)
    or string.format("|cffaaaaaaKill speed is an estimate until you've fought a bit (%d of %d kills measured).|r", (ns.db.combat or {}).kills or 0, MIN_KILLS_MEASURED))
  local list = ns.FarmRows(level, ns.db.settings.farmBand or "level")
  local by = ns.db.settings.farmSort or "gold"
  table.sort(list, function(a, b)
    if by == "kill" then return (a.row.value or 0) > (b.row.value or 0) end
    if by == "sure" then return (a.row.kills or 0) > (b.row.kills or 0) end
    return a.gold > b.gold
  end)
  local rows = {}
  for i = 1, math.min(MAX_ROWS, #list) do
    local e = list[i]
    local r = e.row
    local q = ns.FarmQuest(e)
    local active = ns.db.quests[q.id]
    local col = ns.ConColor(r.max or r.min, level)
    local tops = {}
    for k = 1, math.min(2, #(r.drops or {})) do
      tops[#tops + 1] = string.format("%s %.0f%%", ns.ItemName(r.drops[k][1]), r.drops[k][2] * 100)
    end
    rows[#rows + 1] = {
      left = string.format("|cff%02x%02x%02x[%d]|r %s", col[1] * 255, col[2] * 255, col[3] * 255, r.max or r.min or 0, r.name),
      right = "|cff40ff40" .. ns.Money(e.gold) .. "/h|r",
      badge = active and "|cff40ff40on it|r" or ((r.kills or 0) < 15 and "|cffff9933few recorded|r") or ((r.proven or 0) < 0.5 and "|cffff9933unproven prices|r") or nil,
      sub = string.format("%s  -  %.0f kills/h  -  %s a kill  -  %s", r.zone or "?", e.kills, ns.Money(r.value or 0), table.concat(tops, ", ")),
      tip = farmTip(e, level),
      onClick = function()
        if IsShiftKeyDown() and ns.ShareQuest then ns.ShareQuest(q) elseif not active then ns.Accept(q) end
      end,
    }
  end
  page.list:Set(rows, (ns.db.settings.farmBand or "level") == "easy" and "No easy creatures with recorded loot near your level."
    or "No creatures with recorded loot around your level yet.")
end

ns.AddTab("farming", "Farming", build, refresh, 2.2)
ns.On("PLAYER_LEVEL_UP", function() ns.RefreshOpen() end)

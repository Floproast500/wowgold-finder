-- WoW Gold Finder: where to farm. The creatures around your level that make the most gold an
-- hour: what a kill drops (money + items, at recorded drop rates, valued at your auction house)
-- times how many you can kill an hour (time to kill, looting, walking, resting, respawns).
-- Your real kill speed is measured from your fights and replaces the estimate.
local ADDON, ns = ...
if not CreateFrame then return end

local MIN_KILLS_MEASURED = 10
local MAX_ROWS = 40

local function farm() return (ns.Data() or {}).farming or {} end

-- the level the list is worked out for: yours, or the one typed in "At level"
local function farmLevel()
  local typed = tonumber(ns.db.settings.farmLevel or "")
  local own = ns.Plain(UnitLevel("player")) or farm().level or 1
  if typed and typed >= 1 and typed <= 80 then return math.floor(typed), math.floor(typed) ~= own end
  return own, false
end
ns.FarmLevel = farmLevel

-- Classic quest XP at your level: full until you're 6 levels above the quest, then 80, 60, 40 and
-- 20%, then 10%
function ns.QuestXP(xp, qlevel, level)
  if not xp or xp <= 0 then return 0 end
  local d = level - (qlevel or level)
  local mult = d <= 5 and 1 or ({ [6] = 0.8, [7] = 0.6, [8] = 0.4, [9] = 0.2 })[d] or 0.1
  return math.floor(xp * mult)
end

local function questDone(id)
  if C_QuestLog and C_QuestLog.IsQuestFlaggedCompleted then
    local ok, done = pcall(C_QuestLog.IsQuestFlaggedCompleted, id)
    return ok and ns.Plain(done) == true
  end
  return false
end

-- bit `n` (0 = lowest) of a race or class mask (Lua 5.1 has no bit operators)
local function hasBit(mask, n)
  return math.floor(mask / 2 ^ n) % 2 == 1
end

local function playerId(fn)
  if not fn then return nil end
  local ok, _, _, id = pcall(fn, "player")
  return ok and ns.Plain(id) or nil
end

-- a quest you can take: your race and class (q[15] / q[16]: the bits it's limited to, 0 = anyone),
-- its earlier quests done (q[17] any one of them, q[18] all of them), none done that shuts it out
-- (q[19]) and, for a breadcrumb, the quest it leads to not done yet (q[20])
function ns.QuestOpen(q)
  local race, class = playerId(UnitRace), playerId(UnitClass)
  if (q[15] or 0) > 0 and race and not hasBit(q[15], race - 1) then return false end
  if (q[16] or 0) > 0 and class and not hasBit(q[16], class - 1) then return false end
  if not (C_QuestLog and C_QuestLog.IsQuestFlaggedCompleted) then return true end  -- can't tell what you've done
  if type(q[17]) == "table" and #q[17] > 0 then
    local any = false
    for _, id in ipairs(q[17]) do if questDone(id) then any = true break end end
    if not any then return false end
  end
  for _, id in ipairs(type(q[18]) == "table" and q[18] or {}) do
    if not questDone(id) then return false end
  end
  for _, id in ipairs(type(q[19]) == "table" and q[19] or {}) do
    if questDone(id) then return false end
  end
  if q[20] and questDone(q[20]) then return false end
  return true
end

-- a quest row's XP an hour: its XP and the XP of the kills it needs over the time it takes (the
-- app's questtime.add: measured, else the estimate) -> XP an hour, minutes, estimate?; nil untimed
function ns.QuestXPH(e)
  local minutes, est = e.q[7], nil
  if not minutes and e.q[21] then minutes, est = e.q[21], true end
  if not minutes or minutes <= 0 then return nil end
  return math.floor((e.xp + e.killXp) * 60 / minutes), minutes, est
end

-- quests from the app at a level: {q = raw, xp, killXp (the XP of its kills), later, gold, more}
-- (done ones and ones you can't take left out), most XP first (by = "gold": most gold, money plus
-- reward items). more: the app's reward items (g = their value, r = {{item, value, choice}}),
-- turn-in (e) and objective (o)
function ns.QuestRows(level, by)
  local out = {}
  local more = (ns.Data() or {}).quest_more or {}
  for _, q in ipairs((ns.Data() or {}).quests or {}) do
    local id, qlevel, need, full = q[1], q[3] or 1, q[4] or 1, q[5] or 0
    -- (the app's window: up to 9 levels below you, none more than 4 above; the app sends every level)
    -- (money and no XP: a turn-in to repeat, listed only by gold)
    if (full > 0 or by == "gold") and need <= level + 2 and qlevel >= level - 9 and qlevel <= level + 4
        and not questDone(id) and ns.QuestOpen(q) then
      local m = more[id] or {}
      local xp = ns.QuestXP(full, qlevel, level)
      local killXp = 0
      if xp > 0 then killXp = ns.QuestKillXP(q[24], level) end
      out[#out + 1] = { q = q, xp = xp, killXp = killXp, later = need > level,
                        gold = (q[6] or 0) + (m.g or 0), more = m }
    end
  end
  table.sort(out, function(a, b)
    if a.later ~= b.later then return not a.later end
    if by == "gold" and a.gold ~= b.gold then return a.gold > b.gold end
    if a.xp ~= b.xp then return a.xp > b.xp end
    return a.q[1] < b.q[1]
  end)
  return out
end

-- how the XP list is ordered (by XP an hour, like the app's; "Gold too": by gold, the verified creatures
-- first, ns.GoldFirst)
ns.XP_SORTS = {
  xp = function(a, b) return a.xpH > b.xpH end,
  kill = function(a, b) if a.xp ~= b.xp then return a.xp > b.xp end return a.xpH > b.xpH end,
  kills = function(a, b) if a.kills ~= b.kills then return a.kills > b.kills end return a.xpH > b.xpH end,
  gold = function(a, b)
    local first = ns.GoldFirst(a.m and a.m.share, b.m and b.m.share, a.gold, b.gold)
    if first ~= nil then return first end
    return a.xpH > b.xpH
  end,
}

-------------------------------------------------------------------------------
-- kill speed: the model, and what your fights say
-------------------------------------------------------------------------------
function ns.Combat()
  local c = ns.Mine("combat")
  if c and (c.kills or 0) >= MIN_KILLS_MEASURED then return c end
  return nil
end

-- seconds a fight with a creature of this level takes at your level (model x your measured ratio)
function ns.FightSeconds(mobLevel, level, ratio)
  local m = farm().model or {}
  local rel = math.min(2.5, math.max(0.4, (m.step or 1.12) ^ ((mobLevel or level) - level)))
  return ((m.base or 12) + (m.per_level or 0.25) * level) * rel * (ratio or 1)
end

-- kills an hour the respawns allow at a tab's Competition (key: "farming_competition" or
-- "enemies_competition"): the app's figure, worked out at the competition `was` (the Data's
-- unless given), scaled to yours, so changing it on the tab shows at once
function ns.SpawnCap(cap, was, key)
  if not cap or cap <= 0 then return cap end
  local d = ns.Data() or {}
  if was == nil then was = (d.settings or {})[key] or 0.5 end
  if was >= 1 then return cap end
  return cap * (1 - (ns.AppSetting(key) or 0.5)) / (1 - was)
end

-- how a tab's Competition (key) compares with the one the app worked its numbers out at: 1 when
-- they're the same, under 1 when more is taken by others (more nodes, pools or creatures left: over 1)
function ns.CompetitionScale(key)
  local was = ((ns.Data() or {}).settings or {})[key] or 0.5
  local now = ns.AppSetting and ns.AppSetting(key) or was
  if was >= 1 or now == was then return 1 end
  return (1 - now) / (1 - was)
end

-- a gathering route at your Competition (Gathering tab): fewer nodes left a loop means fewer stops
-- (the loop gets shorter) and less gold a loop. The app's route as it is when they're the same.
-- (t: the loop's seconds on the way, node_s: seconds a node found, shared in a party: the app's own)
function ns.RouteAt(r)
  local k = ns.CompetitionScale("gathering_competition")
  if not r or k == 1 or not r.gold_h or (r.loop or 0) <= 0 then return r end
  local per = r.node_s or ((((ns.Data() or {}).gather or {}).assume) or {}).per_node or 5
  local loop, nodes = r.loop * 60, nil
  if r.t then  -- (the loop exactly, not its rounded minutes)
    nodes = (r.nodes_h or 0) * r.t / math.max(1, 3600 - (r.nodes_h or 0) * per)
    loop = r.t + nodes * per
  else
    nodes = (r.nodes_h or 0) * loop / 3600
  end
  local loop2 = (r.t or math.max(60, loop - nodes * per)) + nodes * k * per
  local out = {}
  for key, v in pairs(r) do out[key] = v end
  out.gold_h = r.gold_h * loop * k / loop2
  if r.est then out.est = r.est * loop * k / loop2 end  -- (the estimate before your quests' results)
  out.nodes_h = nodes * k * 3600 / loop2
  out.loop = loop2 / 60
  return out
end

-- creatures you kill an hour, for skinning (the app's config.kill_rate): timed from your fights
-- once ten are timed (a fight at your level, looting and skinning, the walk), else 40
function ns.MeasuredKillRate()
  local c = ns.Combat()
  local level = ns.Plain(UnitLevel("player")) or 0
  if not c or level <= 0 then return 40 end
  local m = farm().model or {}
  local walk = m.measured_walk or 6
  local per = ns.KillSeconds(ns.FightSeconds(level, level, c.ratio or 1), 5, walk, c, m.rest, walk)
  if per <= 0 then return 40 end
  return math.max(1, math.min(400, math.floor(3600 / per + 0.5)))
end

-- kills an hour: Kills an hour on the Gathering tab, or yours (above)
function ns.KillRate()
  local set = ns.AppSetting("kill_rate") or 0
  if set > 0 then return set end
  return ns.MeasuredKillRate()
end

-- kills an hour for a farming row at your level -> kills/h, fight s, seconds per kill, limited by
function ns.FarmRate(r, level)
  local m = farm().model or {}
  local c = ns.Combat()
  local fight = ns.FightSeconds(r.max or r.min, level, c and c.ratio or 1)
  -- (the app's kill time: looting and skinning, then this creature's own walk to the next one)
  local perKill = ns.KillSeconds(fight, r.handling or 3, r.walk or 5, c, m.rest, m.measured_walk)
  local bySpeed = 3600 / perKill
  local cap = ns.SpawnCap(r.cap, nil, "farming_competition")
  local kills = math.min(bySpeed, cap or bySpeed)
  return kills, fight, perKill, (cap and cap < bySpeed) and "respawns" or "kill speed"
end

-- the Gold list's order (by: "gold" an hour, gold a "kill", "sure": most recorded kills): by gold, the
-- verified creatures first, then the assumptions (ns.GoldFirst, the app's bestiary.rank_key)
function ns.FarmSorter(by)
  local v = ns.VerifyModel().verified_share or math.huge
  return function(a, b)
    if by == "sure" then return (a.row.kills or 0) > (b.row.kills or 0) end
    local first = ns.GoldFirst(a.row.share, b.row.share, by == "kill" and (a.row.value or 0) or a.gold,
      by == "kill" and (b.row.value or 0) or b.gold, v)
    if first ~= nil then return first end
    -- (a tie: the app's order, by gold an hour, then by creature)
    if by == "kill" and a.gold ~= b.gold then return a.gold > b.gold end
    return (a.row.npc or 0) < (b.row.npc or 0)
  end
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

-- the kill speed the app worked its numbers out at (Data.lua's farming.model.combat: your measured
-- fights then, or none) is yours now
local function sameCombat(was, c)
  if not was or not c then return was == nil and c == nil end
  local function near(x, y) return math.abs((x or 0) - (y or 0)) <= 1e-6 * math.max(1, math.abs(x or 0)) end
  return (was.kills or 0) == (c.kills or 0) and near(was.ratio, c.ratio) and near(was.downtime, c.downtime)
end

-- the Gold list at your live level: {row, kills (an hour), gold (an hour), fight, perKill, limit}, the
-- band's (band: "level", 6 below to 2 above you, the web's Gold list; "easy": 10 to 3 below) best
-- model.top by gold, the verified first (ns.FarmSorter "gold", the app's bestiary.rank_key). At the app's
-- level, kill speed and competition its own kills and gold an hour, so the list is the web's, row for
-- row and in its order; at any other, worked out here from the same model
function ns.FarmRows(level, band)
  local fd = farm()
  local model = fd.model or {}
  local lo, hi = level - 6, level + 2
  if band == "easy" then lo, hi = level - 10, level - 3 end
  local same = level == fd.level and sameCombat(model.combat, ns.Combat())
    and ns.CompetitionScale("farming_competition") == 1
  local out = {}
  for _, r in ipairs(fd.rows or {}) do
    local lv = r.max or r.min or 0
    if lv >= lo and lv <= hi then
      local kills, fight, perKill, limit = ns.FarmRate(r, level)
      local gold = kills * (r.value or 0)
      if same and r.kills_h and r.gold_h then kills, gold = r.kills_h, r.gold_h end
      if gold > 0 then
        out[#out + 1] = { row = r, kills = kills, gold = gold, fight = fight, perKill = perKill, limit = limit }
      end
    end
  end
  table.sort(out, ns.FarmSorter("gold"))
  for i = #out, (model.top or #out) + 1, -1 do out[i] = nil end
  return out
end

-------------------------------------------------------------------------------
-- measuring your fights. Addons may not read the combat log in this client (WoW blocks it
-- and shows a warning), so a fight is the time you're in combat, and it's a kill when the
-- creature you pulled is dead when combat ends. The time from leaving combat to the next
-- pull is the time between kills (looting, walking, resting).
-------------------------------------------------------------------------------
local pulled, lastTarget, combatStart, lastEnd

-- values the game hides from addons (in combat, in instances) are treated as unknown
local function plain(v)
  if issecretvalue and issecretvalue(v) then return nil end
  return v
end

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

-- the creature you have targeted: {npc, guid, level} or nil
local function readTarget()
  if not UnitExists or not plain(UnitExists("target")) then return nil end
  local ok, guid = pcall(UnitGUID, "target")
  guid = ok and plain(guid) or nil
  local npc = npcOf(guid)
  if not npc then return nil end
  local okl, lvl = pcall(UnitLevel, "target")
  lvl = okl and plain(lvl) or nil
  return { npc = npc, guid = guid, level = (type(lvl) == "number" and lvl > 0) and lvl or levelOf(npc) }
end

local function ewma(old, new, w) if not old then return new end return old * (1 - w) + new * w end

function ns.RecordFight(npc, seconds, mobLevel, gap)
  -- your kill speed (Settings: Time your fights)
  if ns.FeatureOn("killTiming") then
    local me = ns.Char()
    local c = me and me.combat or { kills = 0 }
    if me then me.combat = c end
    c.kills = (c.kills or 0) + 1
    c.ts = time()
    local level = UnitLevel("player") or 1
    if mobLevel and mobLevel > 0 and seconds > 1 and seconds < 180 then
      local sample = math.min(5, math.max(0.2, seconds / ns.FightSeconds(mobLevel, level, 1)))
      c.ratio = ewma(c.ratio, sample, 0.1)
      c.fights = (c.fights or 0) + 1
    end
    if gap and gap >= 0 and gap < 120 then c.downtime = ewma(c.downtime, gap, 0.1) end
  end
  -- farming quests count their creature
  for _, q in pairs(ns.db.quests or {}) do
    if q.task.kind == "farm" and q.task.npc == npc then q.kills = (q.kills or 0) + 1 end
  end
end

ns.On("PLAYER_TARGET_CHANGED", function()
  local t = readTarget()
  if t then t.at = GetTime and GetTime() or time() lastTarget = t end
end)

ns.On("PLAYER_REGEN_DISABLED", function()
  local now = GetTime and GetTime() or time()
  combatStart = now
  pulled = readTarget() or lastTarget
  if pulled then pulled.gap = lastEnd and (now - lastEnd) or nil end
end)

ns.On("PLAYER_REGEN_ENABLED", function()
  if not combatStart or not ns.db then return end
  local now = GetTime and GetTime() or time()
  local seconds = now - combatStart
  combatStart = nil
  local p = pulled
  pulled = nil
  if not p then return end
  local t = readTarget()
  local ok, dead = pcall(UnitIsDead, "target")
  dead = ok and plain(dead)
  if dead and t and t.guid == p.guid then
    lastEnd = now
    ns.RecordFight(p.npc, seconds, p.level, p.gap)
    if ns.UpdateTracker then ns.UpdateTracker() end
  end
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
    basis = ns.BasisText(r.share),  -- (its gold's basis, said with it in party chat: ns.ShareLines)
    steps = { { ["do"] = "farm", npc = r.npc, name = r.name, map = r.map, zone = r.zone, minutes = 60, items = items } },
  }
end

-- the hint under the list says what a click does in each view (M8)
local HINTS = {
  gold = "Click a creature for gold details. Shift-click: post to party.",
  xp = "Click a creature for XP details. Shift-click: post to party.",
  quests = "Click a quest for details and where to go next.",
}
local HINTS_MORE = {
  gold = { "Farm it as a quest from its details: its spawn spots go on your map and a line leads you there." },
  xp = { "Farm it as a quest for XP from its details: its spawn spots go on your map." },
  quests = { "Its details pin where to go next: who gives it, each place to do it, then the hand-in." },
}

local function build(page)
  -- the list's controls live in their own frame, hidden while one creature is open (as on Enemies)
  local lv = CreateFrame("Frame", nil, page)
  lv:SetAllPoints()
  page.listView = lv
  -- row 1: the goal (no caption) on the left, At level on the right; then the head and speed lines
  -- (hover the speed line for the details); then Show and Sort; then the list
  page.goal = ns.Choice(lv, nil, {
    { value = "gold", label = "Gold", tip = "The creatures that make the most gold an hour (from what they drop)." },
    { value = "xp", label = "XP", tip = "The creatures that give the most XP an hour at your level and kill speed, counting your rested XP." },
    { value = "quests", label = "XP quests", tip = "Quests worth the most XP at your level, for your faction (the ones you've done are hidden). Click one to pin where to go next." },
  }, function() return ns.db.settings.farmGoal or "gold" end,
     function(v) ns.db.settings.farmGoal = v ns.RefreshOpen() end)
  page.atLevel = ns.SearchBox(lv, "At level:", 28, function(text)
    ns.db.settings.farmLevel = text ~= "" and text or nil
    ns.RefreshOpen()
  end)
  page.atLevel:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_TOP")
    GameTooltip:SetText("At level", 1, 0.82, 0)
    GameTooltip:AddLine("Work the list out for another level, to plan ahead (empty: your own level).", 1, 1, 1, true)
    GameTooltip:AddLine("Gold: only creatures near your level were sent by the app; the Enemies tab covers any level.", 0.7, 0.7, 0.7, true)
    GameTooltip:Show()
  end)
  page.atLevel:SetScript("OnLeave", function() GameTooltip:Hide() end)
  page.top = ns.Toolbar(lv, 0)
  page.top:Add(page.goal)
  page.top:Add(page.atLevel, { right = true })
  page.head = ns.Wrap(ns.Text(lv, "GameFontHighlight"))
  page.speed = ns.Wrap(ns.Text(lv, "GameFontHighlightSmall"))
  page.speedHover = ns.HoverTip(page.speed, function()
    if not page.speedLines or #page.speedLines == 0 then return nil end
    return page.speedLines
  end)
  page.band = ns.Choice(lv, "Show:", {
    { value = "level", label = "My level", tip = "Creatures from 6 levels below you to 2 above: the most gold for the time." },
    { value = "easy", label = "Easy kills", tip = "Creatures 3 to 10 levels below you: quick, safe kills (no experience at the low end)." },
  }, function() return ns.db.settings.farmBand or "level" end,
     function(v) ns.db.settings.farmBand = v ns.RefreshOpen() end)
  page.sort = ns.Cycle(lv, "Sort:", {
    { value = "gold", label = "Gold an hour" },
    { value = "kill", label = "Gold a kill" },
    { value = "sure", label = "Most recorded" },
  }, function() return ns.db.settings.farmSort or "gold" end,
     function(v) ns.db.settings.farmSort = v ns.RefreshOpen() end)
  page.xpSort = ns.Cycle(lv, "Sort:", {
    { value = "xp", label = "XP an hour" },
    { value = "kill", label = "XP a kill" },
    { value = "kills", label = "Kills an hour" },
    { value = "gold", label = "Gold too" },
  }, function() return ns.db.settings.farmXpSort or "xp" end,
     function(v) ns.db.settings.farmXpSort = v ns.RefreshOpen() end)
  page.qSort = ns.Choice(lv, "Sort by:", {
    { value = "xp", label = "Most XP", tip = "Most XP at your level first." },
    { value = "gold", label = "Most gold", tip = "Most gold first: money plus the reward items (vendor price, or what buyers pay on your auction house for ones you can sell; with a choice, the best one). An estimate." },
  }, function() return ns.db.settings.farmQuestSort or "xp" end,
     function(v) ns.db.settings.farmQuestSort = v ns.RefreshOpen() end)
  -- how many respawns other players take first (gold and XP an hour follow at once)
  page.competition = ns.TabSetting(lv, "farming_competition")
  -- the filters: a second toolbar under the head lines (it hangs off a box under the last line)
  page.filterBox = CreateFrame("Frame", nil, lv)
  page.filters = ns.Toolbar(page.filterBox, 0)
  page.filters:Add(page.band)
  page.filters:Add(page.sort)
  page.filters:Add(page.xpSort)
  page.filters:Add(page.competition)
  page.filters:Add(page.qSort)
  page.zones = ns.Wrap(ns.Text(lv, "GameFontHighlightSmall"), 3)
  page.zones:Hide()
  -- zones for the level, on every view: hover the heading
  page.zonesTip = ns.HoverTip(page.head, function()
    local text = ns.ZonesForLevelText(farmLevel(), 8)
    if not text then return nil end
    return { page.head:GetText() or "", text, ns.Tone("neutral", "Orange: contested (on a PvP ruleset the other faction can attack you). Red: the other faction's land.") }
  end)
  page.list = ns.List(lv, 38)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  -- (Gold: the app sends its best creatures around your level, Enemies has all; XP: every creature
  -- from the encyclopedia, the app's loops for its best. The hover says how many the app sends.)
  page.pager = ns.Pager(lv, page.list, "farming", MAX_ROWS, nil, { more = function()
    local goal = ns.db.settings.farmGoal or "gold"
    if goal == "quests" then return nil end
    if goal == "xp" then
      local n = 0
      for _ in pairs(farm().xp_routes or {}) do n = n + 1 end
      return string.format("Every creature giving XP around your level. The app sends its routes for the best %d.", n)
    end
    return string.format("The app sends its best %d creatures around your level; Enemies lists every one.", #(farm().rows or {}))
  end })
  -- one creature (a Gold or XP row): the creature view (Encyclopedia.lua, the same as Enemies'): its
  -- model, the facts beside it, its drops; Farm it, Post to party chat and the nearest mailbox
  local f = ns.CreatureView(page)
  f.farm = f:FarmToggle(function() return page.quest end)
  f.share = ns.Button(f, "Post to party chat", nil, function() if page.quest and ns.ShareQuest then ns.ShareQuest(page.quest) end end, "secondary")
  f.mail = ns.Button(f, "Pin the nearest mailbox", nil, function() if page.mail then ns.PinMailbox(page.mail) end end, "secondary")
  f.header:SetActions({ f.farm, f.share, f.mail })
  page.hint = ns.Hint(page, HINTS.gold, HINTS_MORE.gold)
  -- the goal and At level; the head lines; the filters; the list
  function page:Layout(w)
    local lines = { self.head, self.speed }
    if self.zones:IsShown() then lines[#lines + 1] = self.zones end
    local last = ns.Stack(self.listView, self.top:Layout(w), lines)
    self.filterBox:ClearAllPoints()
    self.filterBox:SetPoint("TOPLEFT", last, "BOTTOMLEFT", 0, -2)
    self.filterBox:SetPoint("TOPRIGHT", last, "BOTTOMRIGHT", 0, -2)
    local b = self.filters:Layout(math.max(100, w - 4))
    self.filterBox:SetHeight(math.max(1, -b))
    self.list:SetPoint("TOPLEFT", self.filterBox, "BOTTOMLEFT", -2, -2)
    if self.detailFrame then self.detailFrame:Layout(w) end
  end
end

-- the speed line: a short line, the whole explanation in its hover
local function setSpeed(page, short, lines)
  page.speed:SetText(short)
  page.speedLines = lines
end

-- a zone's flag as a note (contested: the other faction can attack you; its land: its guards do), or nil
local function zoneNote(map)
  local flag = ns.ZoneFlag(map)
  if flag == "contested" then return ns.Tone("caution", "Contested zone: on a PvP ruleset the other faction can attack you here.") end
  if flag then return ns.Tone("neg", flag .. ": its guards attack you.") end
  return nil
end

-- what's known about a creature to farm (e: the app's row at your level), sentence by sentence:
-- its hover and the creature view say the same
local function farmLines(e, level)
  local r = e.row
  local _, con = ns.ConColor(r.max or r.min, level)
  local L = { con = con }
  L.gold = string.format("|cff40ff40About %s an hour|r: %.0f kills an hour x %s a kill", ns.Money(e.gold), e.kills, ns.Money(r.value or 0))
  L.kill = string.format("Each kill: %s money%s, %s in items%s", ns.Money(r.money or 0),
    ns.MoneyNote(r.money_how, r.money_kills), ns.Money(r.items or 0), (r.skin or 0) > 0 and (", " .. ns.Money(r.skin) .. " skinning") or "")
  local c = ns.Combat()
  L.time = string.format("A kill takes about %.0f s: %.0f s fighting%s, then looting and walking to the next one%s.",
    e.perKill, e.fight, c and " (measured from your fights)" or " (estimate for your level)", c and "" or ", plus resting")
  if e.limit == "respawns" then
    L.respawns = ns.Tone("caution", string.format("Limited by respawns: %d spawns on the loop, about %.0f kills an hour.", r.spawns or 0, ns.SpawnCap(r.cap, nil, "farming_competition") or 0))
  end
  L.notes = {}
  L.basis = ns.BasisTip(r.share, r.kills, r.yours, r.est)
  L.money = ns.MoneyTip(r.money_how, r.money_kills, r.est)
  if (r.proven or 0) < 0.5 then L.notes[#L.notes + 1] = ns.Tone("caution", "Most of its value is at prices nobody has paid.") end
  L.notes[#L.notes + 1] = zoneNote(r.map)
  local mail = r.mail
  if mail then
    local mz = ((ns.Data() or {}).zinfo or {})[mail[1]]
    L.mail = string.format("Nearest mailbox: %s (%.0f, %.0f), about %d yards from the loop as the crow flies.",
      mz and mz.name or "?", mail[2] / 10, mail[3] / 10, mail[4] or 0)
  end
  L.spawns = string.format("%s: %d spawn spots.", r.zone or "?", r.spawns or 0)
  return L
end

local function farmTip(e, level)
  local r = e.row
  local L = farmLines(e, level)
  local lines = { string.format("%s  (level %d%s, %s)", r.name, r.min or 0, (r.max and r.max ~= r.min) and ("-" .. r.max) or "", L.con) }
  lines[#lines + 1] = L.gold
  lines[#lines + 1] = L.kill
  lines[#lines + 1] = " "
  lines[#lines + 1] = string.format("Drops (%s):", ns.BasisText(r.share))
  for _, dr in ipairs(r.drops or {}) do
    lines[#lines + 1] = string.format("  %s: %.0f%% of kills, %s a kill", ns.ItemName(dr[1]), dr[2] * 100, ns.Money(dr[3]))
  end
  if (r.world or 0) > 0 then
    lines[#lines + 1] = string.format("  Random world drops: %s a kill (pooled over every recorded kill at this level)", ns.Money(r.world))
  end
  lines[#lines + 1] = ns.Tone("neutral", L.basis)
  lines[#lines + 1] = ns.Tone("neutral", L.money)
  lines[#lines + 1] = " "
  lines[#lines + 1] = L.time
  if L.respawns then lines[#lines + 1] = L.respawns end
  for _, l in ipairs(L.notes) do lines[#lines + 1] = l end
  if L.mail then lines[#lines + 1] = L.mail end
  lines[#lines + 1] = L.spawns
  ns.TipFooter(lines, { click = "details, model and drops", shift = "post it to party chat",
                        ctrl = r.mail and "pin the nearest mailbox" or nil })
  return lines
end

-- a Gold row's creature in the creature view (Encyclopedia.lua: the same view, sections and drop
-- table as on Enemies) at the app's numbers for farming it on its loop, plus the loop's notes and
-- the nearest mailbox
local function goldView(page, e, level)
  local r = e.row
  local L = farmLines(e, level)
  page.current = { goal = "gold", npc = r.npc, map = r.map }
  page.quest, page.mail = ns.FarmQuest(e), r.mail
  local f = page.detailFrame
  f.mail:SetShown(r.mail ~= nil)
  local extra = {}
  for _, l in ipairs(L.notes) do extra[#extra + 1] = l end
  extra[#extra + 1] = L.mail
  local m = ns.Mob(r.npc)
  if m then
    local mr = ns.MobRow(m, level, ns.Rested(), "farming_competition")
    local _, ease = ns.Ease(m.max or m.min or level, level, m.rank, e.fight)
    local k = { kills = e.kills, fight = e.fight, perKill = e.perKill, limit = e.limit, gold = e.gold, easeLabel = ease,
                xp = mr.xp, xpH = mr.xp * e.kills,
                value = r.value or 0, money = r.money or 0, moneyHow = r.money_how, moneyKills = r.money_kills,
                items = r.items or 0, skin = r.skin, share = r.share }
    if f:ShowMob(r.npc, level, k, extra) then return end
  end
  -- (a creature the encyclopedia doesn't have: what the app sent with its row)
  local facts = {
    string.format("Level %d%s (%s for you). %s", r.min or 0, (r.max and r.max ~= r.min) and ("-" .. r.max) or "", L.con, L.spawns),
    L.gold .. ".", L.kill .. ".", L.basis, L.money, L.time }
  if L.respawns then facts[#facts + 1] = L.respawns end
  for _, l in ipairs(extra) do facts[#facts + 1] = l end
  local drops = {}
  for _, dr in ipairs(r.drops or {}) do drops[#drops + 1] = ns.DropRow(dr[1], dr[2], dr[3], e.kills, ns.BasisText(r.share)) end
  f:Open(r.npc, { title = r.name, facts = facts, drops = drops, dropsNote = { L.basis } })
end

-- what the XP view knows about a creature (r: ns.MobRow at your level), its hover
local function xpLines(r, rested)
  local m = r.m
  local more = ns.RestedText(r.xpH, rested)
  return {
    string.format("|cff9fd0ff%d XP a kill x %.0f kills an hour = %s XP an hour|r%s", r.xp, r.kills, ns.Thousands(r.xpH),
      more and ("; rested: " .. more) or ""),
    string.format("A kill takes about %.0f s (%.0f s fighting)%s.", r.perKill, r.fight, r.limit == "respawns" and ", limited by respawns" or ""),
    string.format("Loot on the way: %s an hour (%s).", ns.Money(r.gold), ns.BasisText(m.share)),
    string.format("%s: %d spawn points.", m.zone or "?", m.spawns or 0),
  }
end

-- an XP row's creature in the creature view (the same as Enemies'), at Farming's competition
local function xpView(page, m, level)
  local r = ns.MobRow(m, level, ns.Rested(), "farming_competition")
  page.current = { goal = "xp", npc = m.npc }
  page.quest, page.mail = ns.MobQuest(m, r.gold), nil
  page.detailFrame.mail:Hide()
  page.detailFrame:ShowMob(m.npc, level, r, { zoneNote(m.map) })
end

-- the creature open in the view, again with the numbers as they are now (false: it's gone)
local function reopen(page)
  local c = page.current
  local level = farmLevel()
  if c.goal == "xp" then
    local m = ns.Mob(c.npc)
    if m then xpView(page, m, level) return true end
  else
    for _, e in ipairs(ns.FarmRows(level, ns.db.settings.farmBand or "level")) do
      if e.row.npc == c.npc and e.row.map == c.map then goldView(page, e, level) return true end
    end
  end
  page.detailFrame:Hide()
  page.listView:Show()
  return false
end

-- the XP view: normal creatures around your level (out of dungeons, with enough spawns to keep
-- killing) by XP an hour, counting your rested XP and your measured kill speed
local function xpRefresh(page)
  page.sort:Hide()
  page.xpSort:Show()
  page.xpSort:Update()
  page:Layout(ns.PageWidth(page))
  local level, ahead = farmLevel()
  if not ns.Bestiary() then
    page.head:SetText("")
    setSpeed(page, "")
    page.pager:Slice(0)
    page.list:Set({}, { title = "No creature data from the app.", body = "The creatures giving the most XP show here." })
    return
  end
  local easy = (ns.db.settings.farmBand or "level") == "easy"
  local rows = ns.MobRows(level, { comp = "farming_competition", lo = easy and level - 10 or level - 6, hi = easy and level - 3 or level + 3, rank = "normal",
                                    noDungeons = true, minSpawns = 4, xp = true })
  table.sort(rows, ns.XP_SORTS[ns.db.settings.farmXpSort or "xp"] or ns.XP_SORTS.xp)
  local xp = UnitXP and ns.Plain(UnitXP("player"))
  local mx = UnitXPMax and ns.Plain(UnitXPMax("player"))
  local toLevel = (not ahead and type(xp) == "number" and type(mx) == "number" and mx > 0) and (mx - xp) or nil
  local rested = ns.Rested()
  local ratio, kills = ns.XPRatio()
  page.head:SetText(string.format("Most XP an hour at level %d%s", level, ahead and " |cffaaaaaa(planning ahead)|r" or ""))
  local full = string.format("%s%s%s", toLevel and string.format("%d XP to level %d", toLevel, level + 1)
      or (ahead and string.format("Worked out for level %d, not your own", level) or ""),
    rested > 0 and string.format(", %d rested XP (doubles kill XP)", rested) or ", not rested",
    kills >= 10 and string.format(". Your kills give %.0f%% of the formula.", ratio * 100)
      or string.format(". XP per kill: the Classic formula until %d kills are measured (%d so far).", 10, kills))
  setSpeed(page, string.format("%s%s", toLevel and string.format("%d XP to level %d", toLevel, level + 1)
      or (ahead and string.format("Worked out for level %d", level) or ""),
    rested > 0 and (" - " .. ns.Tone("info", string.format("%d rested XP", rested))) or " - not rested"),
    { "Your XP", full })
  local out = {}
  local xpBy = ns.db.settings.farmXpSort or "xp"
  local first, last = page.pager:Slice(#rows, table.concat({ "xp", ns.db.settings.farmBand or "level", xpBy, level }, "|"))
  for i = first, last do
    local r = rows[i]
    local m = r.m
    local q = ns.MobQuest(m, r.gold)
    local active = ns.db.quests[q.id]
    local col = ns.ConColor(m.max or m.min, level)
    local hours = ns.LevelTime(toLevel, rested, r.xpH)
    out[#out + 1] = {
      icon = "xp",
      left = string.format("|cff%02x%02x%02x%s|r", col[1] * 255, col[2] * 255, col[3] * 255, m.name),
      right = ns.Tone("info", xpBy == "kill" and string.format("%d XP a kill", r.xp) or xpBy == "kills" and string.format("%.0f kills/h", r.kills)
        or xpBy == "gold" and (ns.Money(r.gold) .. "/h") or string.format("%s XP/h", ns.Thousands(r.xpH))),
      badge = active and ns.Badge("active") or (hours and string.format("level in %s", ns.Hours(hours)) or nil),
      sub = string.format("level %s  -  %s%s  -  %.0f kills/h  -  %d XP a kill%s  -  %s/h in loot (%s)", ns.MobLevelText(m), m.zone or "?", ns.ZoneFlagText(m.map), r.kills, r.xp,
        toLevel and r.xp > 0 and string.format(" (%d kills to level)", ns.KillsToLevel(toLevel, rested, r.xp)) or "",
        ns.Money(r.gold), ns.BasisText(m.share)),
      tip = ns.TipFooter({ string.format("%s  (level %s)", m.name, ns.MobLevelText(m)), unpack(xpLines(r, rested)) },
        { click = "details, model and drops", shift = "post it to party chat" }),
      share = q, opens = true,
      onClick = function()
        if IsShiftKeyDown() and ns.ShareQuest and ns.FeatureOn("shareSend") then ns.ShareQuest(q) else xpView(page, m, level) end
      end,
    }
  end
  page.list:Set(out, "No creatures giving XP around your level are known.")
end

-- the places a quest takes you: who gives it, its objective areas (q[22]), who takes it back
-- (q[23], else the giver) -> { {map, x, y, label, zone}, ... }
function ns.QuestStops(q)
  local stops = {}
  if q[11] then stops[#stops + 1] = { q[11], q[12], q[13], "Pick up from " .. (q[10] or "?"), q[14] } end
  for _, s in ipairs(type(q[22]) == "table" and q[22] or {}) do stops[#stops + 1] = { s[1], s[2], s[3], s[4], s[5] } end
  local e = type(q[23]) == "table" and q[23] or nil
  if e then stops[#stops + 1] = { e[2], e[3], e[4], "Hand in to " .. (e[1] or "?"), e[5] }
  elseif q[11] and #stops > 1 then stops[#stops + 1] = { q[11], q[12], q[13], "Hand in to " .. (q[10] or "?"), q[14] } end
  return stops
end

-- are you on the quest, and is it done? (nil when the game can't tell)
local function questState(id)
  local on, complete
  if C_QuestLog and C_QuestLog.IsOnQuest then
    local ok, v = pcall(C_QuestLog.IsOnQuest, id)
    if ok then on = ns.Plain(v) == true end
  elseif GetQuestLogIndexByID then
    local ok, v = pcall(GetQuestLogIndexByID, id)
    if ok then on = (ns.Plain(v) or 0) > 0 end
  end
  if on then
    local fn = (C_QuestLog and C_QuestLog.IsComplete) or IsQuestComplete
    if fn then
      local ok, v = pcall(fn, id)
      complete = ok and ns.Plain(v) and ns.Plain(v) ~= 0 or false
    end
  end
  return on, complete
end

-- which stop a click pins: the giver until you have the quest, then each objective area in turn
-- (one per click), the hand-in once it's done; with no quest log to ask, each click the next one
function ns.QuestNextStop(q, last, on, complete)
  local stops = ns.QuestStops(q)
  local n = #stops
  if n == 0 then return nil end
  local first = q[11] and 2 or 1          -- the first objective area
  local final = (n > 1 and (q[23] or q[11])) and n or nil  -- the hand-in
  if on == false then return 1 end
  if on and complete and final then return final end
  local i = (last or 0) % n + 1
  if on and (i < first or (final and i == final and not complete)) then i = math.min(first, n) end
  return i
end

-- the Quests view: quests worth the most XP at your level (forever-db), the ones you've done or
-- can't take hidden
local function questTip(e, level)
  local q, m = e.q, e.more or {}
  local name, qlevel, need, full, money, minutes, runs = q[2], q[3], q[4], q[5], q[6], q[7], q[8]
  local gName, gx, gy, gZone, gMap = q[10], q[12], q[13], q[14], q[11]
  local tip = { string.format("%s  (level %d, from level %d)", name, qlevel or 0, need or 1),
    string.format("|cff9fd0ff%d XP at level %d|r%s", e.xp, level, e.xp < full and string.format(" (%d at its own level: you're over 5 levels above it)", full) or "") }
  if (m.g or 0) > 0 and ns.FeatureOn("tipReward") then
    tip[#tip + 1] = string.format("|cff40ff40Gold: about %s|r (%s money + %s in reward items, estimated)", ns.Money(e.gold), ns.Money(money or 0), ns.Money(m.g))
    for _, it in ipairs(m.r or {}) do
      tip[#tip + 1] = string.format("  %s: %s%s", ns.ItemName(it[1]), ns.Money(it[2] or 0), it[3] == 1 and "  |cffaaaaaa(a choice)|r" or "")
    end
  elseif (money or 0) > 0 then
    tip[#tip + 1] = "Money: " .. ns.Money(money)
  end
  local xpH, took, est = ns.QuestXPH(e)
  if xpH and not est then
    tip[#tip + 1] = string.format("Took players about %s (%d runs measured): %d XP an hour%s.", ns.Minutes(took), runs or 0,
      xpH, e.gold > 0 and (", " .. ns.Money(e.gold * 60 / took) .. " an hour") or "")
  elseif xpH then
    tip[#tip + 1] = string.format("About %s (an estimate: what it asks for, your kill speed and the way there and back): about %d XP an hour.",
      ns.Minutes(took), xpH)
  end
  if xpH and e.killXp > 0 then
    tip[#tip + 1] = string.format("Its kills give about %d XP more (in its XP an hour).", e.killXp)
  end
  if m.o then tip[#tip + 1] = "To do: " .. ns.QuestText(m.o) end
  tip[#tip + 1] = gName and string.format("Given by %s in %s (%.0f, %.0f)%s.", gName, gZone or "?", (gx or 0) / 10, (gy or 0) / 10, ns.ZoneFlagText(gMap))
    or "Started from an object or an item."
  if gMap and ns.TravelTip then tip[#tip + 1] = ns.TravelTip(gMap, gx, gy) end
  for _, st in ipairs(type(q[22]) == "table" and q[22] or {}) do
    tip[#tip + 1] = string.format("  %s - %s (%.0f, %.0f)", st[4] or "?", st[5] or "?", (st[2] or 0) / 10, (st[3] or 0) / 10)
  end
  local en = m.e
  if en and en[1] ~= q[9] then
    tip[#tip + 1] = string.format("Hand it in to %s in %s (%.0f, %.0f)%s.", en[2] or "?", en[6] or "?", (en[4] or 0) / 10, (en[5] or 0) / 10, ns.ZoneFlagText(en[3]))
  elseif en then
    tip[#tip + 1] = "Hand it in to the same NPC."
  end
  tip[#tip + 1] = "From forever-db's quest data."
  ns.TipFooter(tip, { click = "pin where to go next (who gives it, each place to do it, then the hand-in)" })
  return tip
end

-- pin a quest's giver, or its turn-in once it's in your quest log
local function questClick(e)
  local q, m = e.q, e.more or {}
  local name, gNpc, gName, gMap, gx, gy, gZone = q[2], q[9], q[10], q[11], q[12], q[13], q[14]
  local en = m.e
  local stops = ns.QuestStops(q)
  if #stops > 0 then  -- who gives it, then each place to do it, then the hand-in
    local on, complete = questState(q[1])
    local k = ns.QuestNextStop(q, ns.db.questStop[q[1]], on, complete)
    local st = stops[k]
    ns.db.questStop[q[1]] = k
    ns.PinPlace(st[1], st[2], st[3], st[4])
    ns.Say("chatPins", string.format("Pinned for \"%s\": %s in %s (%.0f, %.0f).", name, st[4], st[5] or "?", (st[2] or 0) / 10, (st[3] or 0) / 10))
    if k == 1 then
      if m.o then ns.Say("chatPins", "To do: " .. ns.QuestText(m.o)) end
      local h = type(q[23]) == "table" and q[23] or nil
      if h then ns.Say("chatPins", string.format("Hand it in to %s in %s.", h[1] or "?", h[5] or "?")) end
    end
    return
  end
  if en and en[3] and (ns.OnQuest(q[1]) or not gMap) then
    ns.PinPlace(en[3], en[4], en[5], en[2])
    ns.Say("chatPins", string.format("Pinned %s in %s: hand in \"%s\" there.", en[2] or "?", en[6] or "?", name))
    return
  end
  if not gMap then return end
  ns.PinPlace(gMap, gx, gy, gName)
  ns.Say("chatPins", string.format("Pinned %s in %s for \"%s\".", gName, gZone or "?", name))
  if m.o then ns.Say("chatPins", "To do: " .. ns.QuestText(m.o)) end
  if en and en[1] ~= gNpc then
    ns.Say("chatPins", string.format("You hand it in to %s in %s: click the quest again once you have it to pin them.", en[2] or "?", en[6] or "?"))
  end
end

local function questsRefresh(page)
  for _, w in ipairs({ page.sort, page.xpSort, page.band, page.competition }) do w:Hide() end
  page.qSort:Show()
  page.qSort:Update()
  local level, ahead = farmLevel()
  local zones = ns.ZonesForLevelText(level, 6)
  page.zones:SetText(zones or "")
  page.zones:SetShown(zones ~= nil)
  page:Layout(ns.PageWidth(page))
  local qs = (ns.Data() or {}).quests
  if not qs then
    page.head:SetText("")
    setSpeed(page, "")
    page.pager:Slice(0)
    page.list:Set({}, { title = "No quests from the app.", body = "The quests worth the most XP show here." })
    return
  end
  local by = ns.db.settings.farmQuestSort or "xp"
  local list = ns.QuestRows(level, by)
  page.head:SetText(string.format("Quests for %s at level %d%s", by == "gold" and "gold" or "XP", level, ahead and " |cffaaaaaa(planning ahead)|r" or ""))
  setSpeed(page, ns.Tone("neutral", "For your faction, race and class (hover for more)"),
    { "XP quests", "For your faction, race and class; the ones you've done or can't take are hidden.",
      "XP at your level: full until you're more than 5 levels above the quest, then less.",
      "XP an hour: its XP and the XP of the kills it needs, over the time players took (3 runs or more), else an estimate.",
      "Click a quest: pin where to go next (who gives it, each place to do it, then the hand-in).", "From forever-db's quest data." })
  local rows = {}
  ns.db.questStop = ns.db.questStop or {}
  local first, last = page.pager:Slice(#list, table.concat({ "quests", by, level }, "|"))
  for i = first, last do
    local e = list[i]
    local q = e.q
    local name, qlevel, need = q[2], q[3], q[4]
    local gName, gMap, gZone = q[10], q[11], q[14]
    -- measured, else the app's estimate (est): its XP and its kills' XP an hour
    local xpH, minutes, est = ns.QuestXPH(e)
    local col = ns.ConColor(qlevel, level)
    local items = (e.more.g or 0) > 0
    rows[#rows + 1] = {
      icon = "quest",
      left = string.format("|cff%02x%02x%02x%s|r", col[1] * 255, col[2] * 255, col[3] * 255, name),
      right = by == "gold" and ns.Tone("pos", ns.Money(e.gold)) or ns.Tone("info", string.format("%d XP", e.xp)),
      badge = e.later and ns.Badge("later", string.format("at level %d", need)) or (minutes and string.format("%s%s", est and "~" or "", ns.Minutes(minutes)) or nil),
      sub = "level " .. (qlevel or 0) .. "  -  " .. string.format("%s%s%s%s", gName and string.format("%s - %s%s", gName, gZone or "?", ns.ZoneFlagText(gMap)) or "object or item",
        by == "gold" and string.format("  -  %d XP", e.xp)
          or ((e.gold or 0) > 0 and ("  -  " .. ns.Money(e.gold) .. (items and " (with items)" or "")) or ""),
        xpH and string.format("  -  about %d XP/h%s", xpH, est and " (estimate)" or "") or "",
        e.more.e and e.more.e[1] ~= q[9] and "  -  turn in elsewhere" or ""),
      tip = questTip(e, level),
      onClick = (gMap or (e.more.e and e.more.e[3]) or #ns.QuestStops(q) > 0) and function() questClick(e) end or nil,
    }
  end
  page.list:Set(rows, { tone = "neutral", title = string.format("No quests left near level %d.", level) })
end

local function refresh(page)
  page.band:Update()
  page.sort:Update()
  page.goal:Update()
  page.competition:Update()
  if not page.atLevel:HasFocus() then page.atLevel:SetText(ns.db.settings.farmLevel or "") end
  local goal = ns.db.settings.farmGoal or "gold"
  -- a creature open: it stays open, with the numbers as they are now (one of its drops' details
  -- over it: both stay as they are)
  local view = page.detailFrame
  if page.current and view:IsOpen() and (not view:IsShown() or reopen(page)) then return end
  page.listView:Show()
  page.hint:SetHint(HINTS[goal] or HINTS.gold, HINTS_MORE[goal] or HINTS_MORE.gold)
  if goal == "quests" then return questsRefresh(page) end
  page.qSort:Hide()
  page.zones:Hide()
  page.band:Show()
  page.competition:Show()
  if goal == "xp" then return xpRefresh(page) end
  page.xpSort:Hide()
  page.sort:Show()
  page:Layout(ns.PageWidth(page))
  local f = farm()
  if not ns.HasData() or not f.rows then
    page.head:SetText("")
    setSpeed(page, "")
    page.pager:Slice(0)
    page.list:Set({}, { title = "No farming data from the app.", body = "The best creatures to farm show here." })
    return
  end
  local level, ahead = farmLevel()
  local c = ns.Combat()
  page.head:SetText(string.format("Best creatures to farm at level %d%s", level, ahead and " |cffaaaaaa(planning ahead)|r" or ""))
  if c then
    setSpeed(page, ns.Tone("pos", string.format("Kill speed: measured (%d kills)", c.kills or 0)),
      { "Kill speed", string.format("Measured from your last fights (%d kills): fights take %.0f%% of the usual time, %.0f s between kills.",
        c.kills or 0, (c.ratio or 1) * 100, c.downtime or 0) })
  else
    local n = (ns.Mine("combat") or {}).kills or 0
    setSpeed(page, ns.Tone("neutral", string.format("Kill speed: estimate (%d of %d kills measured)", n, MIN_KILLS_MEASURED)),
      { "Kill speed", string.format("An estimate for your level until you've fought a bit (%d of %d kills measured).", n, MIN_KILLS_MEASURED) })
  end
  local list = ns.FarmRows(level, ns.db.settings.farmBand or "level")
  local by = ns.db.settings.farmSort or "gold"
  table.sort(list, ns.FarmSorter(by))
  local rows = {}
  local first, last = page.pager:Slice(#list, table.concat({ "gold", ns.db.settings.farmBand or "level", by, level }, "|"))
  for i = first, last do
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
      icon = "farm",
      left = string.format("|cff%02x%02x%02x%s|r", col[1] * 255, col[2] * 255, col[3] * 255, r.name),
      right = by == "kill" and ("|cff40ff40" .. ns.Money(r.value or 0) .. " a kill|r") or by == "sure" and string.format("%d kills", r.kills or 0)
        or ("|cff40ff40" .. ns.Money(e.gold) .. "/h|r"),
      badge = active and ns.Badge("active") or ns.BasisTag(r.share),
      sub = string.format("level %s  -  %s%s  -  %.0f kills/h  -  %s a kill  -  %s", (r.max and r.max ~= r.min) and ((r.min or 0) .. "-" .. r.max) or (r.min or r.max or "?"), r.zone or "?", ns.ZoneFlagText(r.map), e.kills, ns.Money(r.value or 0), table.concat(tops, ", ")),
      tip = farmTip(e, level), share = q, opens = true,
      onClick = function()
        if IsControlKeyDown and IsControlKeyDown() and r.mail then ns.PinMailbox(r.mail)
        elseif IsShiftKeyDown() and ns.ShareQuest and ns.FeatureOn("shareSend") then ns.ShareQuest(q) else goldView(page, e, level) end
      end,
    }
  end
  page.list:Set(rows, (ns.db.settings.farmBand or "level") == "easy" and "No easy creatures to farm near your level."
    or "No creatures to farm around your level.")
end

ns.AddTab("farming", "Farming", build, refresh, 2.2)
-- a quest from the app taken: who you hand it in to, when that's someone else
ns.On("QUEST_ACCEPTED", function(a, b)
  local more = (ns.Data() or {}).quest_more or {}
  local id = (type(b) == "number" and more[b]) and b or a  -- (log index, quest) or (quest)
  local m = type(id) == "number" and more[id] or nil
  local en = m and m.e
  if not en then return end
  for _, q in ipairs((ns.Data() or {}).quests or {}) do
    if q[1] == id then
      if q[9] == en[1] then return end  -- the same NPC: nothing to say
      break
    end
  end
  ns.Say("chatQuests", string.format("You hand that quest in to %s in %s (%.0f, %.0f)%s. Farming -> Quests: click it to pin them.",
    en[2] or "?", en[6] or "?", (en[4] or 0) / 10, (en[5] or 0) / 10, ns.ZoneFlagText(en[3])))
end)
ns.On("PLAYER_LEVEL_UP", function() ns.RefreshOpen() end)
ns.On("PLAYER_XP_UPDATE", function() if (ns.db.settings.farmGoal or "gold") == "xp" then ns.RefreshOpen() end end)

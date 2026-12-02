-- Runs the WoWGoldFinder addon outside the game against a stubbed WoW API.
-- usage: lua5.1 addon_harness.lua <addon dir> <Data.lua> <SavedVariables out>
-- Prints "HARNESS OK" when every scenario ran without a Lua error.
local ADDON_DIR, DATA_FILE, OUT_FILE = arg[1], arg[2], arg[3]
local errors = {}
local function fail(msg) errors[#errors + 1] = msg end

-------------------------------------------------------------------------------
-- a tiny fake WoW
-------------------------------------------------------------------------------
local NOW = 1800000000
function time() return NOW end
local printed = {}
local real_print = print
function print(...)
  local parts = {}
  for i = 1, select("#", ...) do parts[#parts + 1] = tostring(select(i, ...)) end
  local line = table.concat(parts, " ")
  printed[#printed + 1] = line
  if line:find("ff6060") then fail("addon error: " .. line) end
end

local frames = {}
local Frame = {}
local function noop() return nil end
Frame.__index = function(t, k)
  local v = rawget(Frame, k)
  if v then return v end
  if type(k) == "string" and k:match("^%u") then return noop end -- any other widget method: no-op
  return nil
end
function Frame:SetScript(name, fn) self.scripts = self.scripts or {}; self.scripts[name] = fn end
function Frame:GetScript(name) return self.scripts and self.scripts[name] end
local FORBIDDEN_EVENTS = { COMBAT_LOG_EVENT_UNFILTERED = true, COMBAT_LOG_EVENT = true }
function Frame:RegisterEvent(e)
  if FORBIDDEN_EVENTS[e] then fail("registered " .. e .. ": WoW blocks addons from the combat log") end
  self.events = self.events or {}; self.events[e] = true
end
function Frame:Show() self.shown = true end
function Frame:Hide() self.shown = false end
function Frame:SetShown(v) self.shown = v and true or false end
function Frame:IsShown() return self.shown ~= false end
function Frame:SetText(t) self.text = t end
function Frame:GetText() return self.text end
function Frame:GetWidth() return 400 end
function Frame:GetHeight() return 300 end
function Frame:GetPoint() return "CENTER", nil, "CENTER", 0, 0 end
function Frame:CreateFontString() return setmetatable({ kind = "fs" }, Frame) end
local textures = 0
function Frame:CreateTexture() textures = textures + 1 return setmetatable({ kind = "tex" }, Frame) end
function Frame:GetFrameLevel() return 5 end
function Frame:SetScrollChild(c) self.child = c end
function Frame:IsEnabled() return self.enabled ~= false end
function Frame:SetEnabled(v) self.enabled = v end
function Frame:GetItem() return nil, nil end
function Frame:AddDoubleLine(l, r) self.lines = self.lines or {}; self.lines[#self.lines + 1] = tostring(l) .. " = " .. tostring(r) end
function Frame:AddLine(l) self.lines = self.lines or {}; self.lines[#self.lines + 1] = tostring(l) end
function Frame:StartMoving() end
function Frame:StopMovingOrSizing() end

function CreateFrame(kind, name, parent, template)
  local f = setmetatable({ kind = kind, name = name, parent = parent, template = template, shown = true }, Frame)
  frames[#frames + 1] = f
  if name then _G[name] = f end
  if template == "UIPanelScrollFrameTemplate" then f.ScrollBar = setmetatable({}, Frame) end
  return f
end

UIParent = CreateFrame("Frame", "UIParent")
Minimap = CreateFrame("Frame", "Minimap")
GameTooltip = CreateFrame("GameTooltip", "GameTooltip")
ItemRefTooltip = CreateFrame("GameTooltip", "ItemRefTooltip")
UISpecialFrames = {}
SlashCmdList = {}
SOUNDKIT = { IG_QUEST_LIST_COMPLETE = 1 }
function PlaySound() end
function IsShiftKeyDown() return false end
function GetRealmName() return "Doomlet" end

local MONEY = 180000
function GetTime() return NOW + 0.0 end
function strsplit(sep, str)
  local out = {}
  for part in (str .. sep):gmatch("(.-)" .. sep:gsub("%-", "%%-")) do out[#out + 1] = part end
  return unpack(out)
end
function CombatLogGetCurrentEventInfo() fail("called CombatLogGetCurrentEventInfo: WoW blocks addons from the combat log") end
function UnitGUID(u)
  if u == "player" then return "Player-1-00000001" end
  if u == "target" then return TARGET_GUID end
  return nil
end
function UnitIsDead(u) return u == "target" and TARGET_DEAD or false end
function GetMoney() return MONEY end
PLAYER_LEVEL = 34
function UnitLevel(u) if u == "player" then return PLAYER_LEVEL end if u == "target" then return TARGET_LEVEL or 30 end return 30 end
function UnitFactionGroup() return "Horde" end
function UnitName(u)
  if u == "player" then return "Brumboldt" end
  if u == "party1" then return "Tessa" end
  if u == "npc" then return "Auctioneer" end
end
function UnitFullName(u)
  if u == "player" then return "Brumboldt", "Doomlet" end
  if u == "party1" then return "Tessa", "Ironbrook" end
end
function UnitExists(u) return u == "party1" or (u == "target" and TARGET_GUID ~= nil) end
function UnitReaction() return 5 end
function IsInGroup() return true end
function IsInRaid() return false end
local chat = {}
function SendChatMessage(msg, channel) chat[#chat + 1] = channel .. ": " .. msg end

function GetProfessions() return 1, 2, nil, 4, 5 end
local PROFS = { { "Mining", 150, 186 }, { "Blacksmithing", 110, 164 }, nil, { "Fishing", 1, 356 }, { "Cooking", 1, 185 } }
function GetProfessionInfo(i)
  local p = PROFS[i]
  return p[1], 0, p[2], 225, 0, 0, p[3]
end
function GetZoneText() return "Westfall" end
function GetSubZoneText() return "Jangolode Mine" end

local BAGS = { [0] = { { itemID = 2770, stackCount = 40 }, { itemID = 2589, stackCount = 12 } } }
local function bagCount(id)
  local n = 0
  for _, slots in pairs(BAGS) do for _, s in ipairs(slots) do if s.itemID == id then n = n + s.stackCount end end end
  return n
end
C_Container = {
  GetContainerNumSlots = function(bag) return BAGS[bag] and #BAGS[bag] or 0 end,
  GetContainerItemInfo = function(bag, slot) return BAGS[bag] and BAGS[bag][slot] end,
}
C_Item = {
  GetItemInfoInstant = function(id) return id, "Trade Goods", "", "", 0, 7, 0 end,
  GetItemNameByID = function(id) if id == 287013 then return nil end return "Item" .. id end,
  GetItemInfo = function(id) return "Item" .. id, nil, nil, nil, nil, nil, nil, nil, nil, nil, 5 end,
  GetItemCount = function(id) return bagCount(id) end,
  RequestLoadItemDataByID = function() end,
}
local MAP = 1436
PX, PY, HAS_PIN = 0.5, 0.5, true
local waypointsSet = 0
C_Map = {
  GetBestMapForUnit = function() return MAP end,
  GetPlayerMapPosition = function() return { GetXY = function() return PX, PY end } end,
  HasUserWaypoint = function() return HAS_PIN end,
  GetMapInfo = function(id) return { name = "Zone" .. id, mapType = 3, parentMapID = 1415 } end,
  SetUserWaypoint = function() waypointsSet = waypointsSet + 1 end,
}
UiMapPoint = { CreateFromCoordinates = function(m, x, y) return { m, x, y } end }
C_SuperTrack = { SetSuperTrackedUserWaypoint = function() end }
local tickers = {}
local later = {} -- long timers (timeouts) wait until a scenario runs them
local function runLater()
  local l = later
  later = {}
  for _, fn in ipairs(l) do fn() end
end
C_Timer = {
  After = function(delay, fn) if delay >= 60 then later[#later + 1] = fn else fn() end end,
  NewTicker = function(_, fn) local t = { fn = fn, Cancel = function(self) self.cancelled = true end }; tickers[#tickers + 1] = t; return t end,
}
local addonMessages = {}
C_ChatInfo = {
  RegisterAddonMessagePrefix = function() return true end,
  SendAddonMessage = function(prefix, msg, channel) addonMessages[#addonMessages + 1] = { prefix, msg, channel } end,
}
local tooltipCallback
TooltipDataProcessor = { AddTooltipPostCall = function(_, fn) tooltipCallback = fn end }
Enum = { TooltipDataType = { Item = 0 }, PlayerInteractionType = { Auctioneer = 21 }, AuctionHouseSortOrder = { Price = 0 } }
local COMMODITY = { { unitPrice = 1, quantity = 50 }, { unitPrice = 999999, quantity = 5 } }
local searched, reloads = {}, 0
local REPL, replicated = {}, 0
function ReloadUI() reloads = reloads + 1 end
C_AuctionHouse = {
  MakeItemKey = function(id) return { itemID = id } end,
  SendSearchQuery = function(key) searched[#searched + 1] = key.itemID end,
  IsThrottledMessageSystemReady = function() return true end,
  GetNumCommoditySearchResults = function() return #COMMODITY end,
  GetCommoditySearchResultInfo = function(_, i) return COMMODITY[i] end,
  GetNumItemSearchResults = function() return 1 end,
  GetItemSearchResultInfo = function() return { buyoutAmount = 1, quantity = 1 } end,
  ReplicateItems = function() replicated = replicated + 1 end,
  GetNumReplicateItems = function() return #REPL end,
  GetReplicateItemInfo = function(i)
    local a = REPL[i + 1] -- the game counts from 0
    if not a then return nil end
    return "x", 0, a.count, 1, true, 1, 0, 0, 0, a.buyout, 0, false, nil, "Seller", nil, 0, a.id, true
  end,
}

-------------------------------------------------------------------------------
-- load the addon like WoW does (TOC order)
-------------------------------------------------------------------------------
local ns = {}
local function load(path, ...)
  local chunk, err = loadfile(path)
  if not chunk then fail("load " .. path .. ": " .. tostring(err)) return end
  local ok, e = pcall(chunk, ...)
  if not ok then fail("run " .. path .. ": " .. tostring(e)) end
end
load(DATA_FILE)
if type(WoWGoldFinderData) ~= "table" then fail("Data.lua did not define WoWGoldFinderData") end
for line in io.lines(ADDON_DIR .. "/WoWGoldFinder_Forever.toc") do
  if line:match("%.lua$") and line ~= "Data.lua" then load(ADDON_DIR .. "/" .. line, "WoWGoldFinder", ns) end
end

local function fire(event, ...)
  for _, f in ipairs(frames) do
    if f.events and f.events[event] and f.scripts and f.scripts.OnEvent then
      local ok, e = pcall(f.scripts.OnEvent, f, event, ...)
      if not ok then fail(event .. ": " .. tostring(e)) end
    end
  end
end
local function step(name, fn)
  local ok, e = pcall(fn)
  if not ok then fail(name .. ": " .. tostring(e)) end
end
local function runTickers(times)
  for _ = 1, times or 1 do
    for _, t in ipairs(tickers) do if not t.cancelled then step("ticker", function() t.fn(t) end) end end
  end
end

-------------------------------------------------------------------------------
-- scenarios
-------------------------------------------------------------------------------
WoWGoldFinderDB = { debug = true }
fire("ADDON_LOADED", "WoWGoldFinder")
step("debug", function() ns.db.debug = true end)
fire("PLAYER_ENTERING_WORLD")
fire("GROUP_ROSTER_UPDATE")
runTickers(3)

step("open quests", function() SlashCmdList.WOWGOLDFINDER("quests") end)
step("other tabs", function() ns.ShowTab("gathering"); ns.ShowTab("party"); ns.ShowTab("quests") end)
step("modes", function()
  for _, m in ipairs(ns.MODES) do ns.db.settings.mode = m; ns.RefreshOpen() end
  ns.db.settings.party = true; ns.db.settings.unproven = true; ns.RefreshOpen()
  for _, by in ipairs({ "profit", "hour", "cost", "soon" }) do ns.db.settings.sort = by; ns.RefreshOpen() end
  -- the sorter orders as promised
  local ts = { { id = "a", profit = 100, cost = 50, play = 60, sell_h = 1 }, { id = "b", profit = 300, cost = 200, play = 5, sell_h = 30 },
               { id = "c", profit = 200, cost = 10, play = 30, sell_h = 0 } }
  local function order(by) local c = { ts[1], ts[2], ts[3] }; table.sort(c, ns.TaskSorter(by)); return c[1].id .. c[2].id .. c[3].id end
  if order("profit") ~= "bca" then error("profit sort: " .. order("profit")) end
  if order("hour") ~= "bca" then error("per hour sort: " .. order("hour")) end
  if order("cost") ~= "cab" then error("cost sort: " .. order("cost")) end
  if order("soon") ~= "cab" then error("soonest sort: " .. order("soon")) end
end)

local d = WoWGoldFinderData
local accepted
step("accept a buy task", function()
  for _, t in ipairs(d.tasks or {}) do
    for _, st in ipairs(t.steps) do
      if st["do"] == "buy" and not accepted then accepted = t end
    end
  end
  if accepted then
    ns.Accept(accepted)
    -- buy everything the first step asks for
    local st = accepted.steps[1]
    table.insert(BAGS[0], { itemID = st.item, stackCount = st.qty })
    fire("BAG_UPDATE_DELAYED")
    local p = ns.StepProgress(ns.db.quests[accepted.id], 1, ns.Count)
    if p < 1 then error("buy step not complete after buying") end
    -- tick the remaining steps by hand
    for i = 2, #accepted.steps do ns.db.quests[accepted.id].done[i] = true end
    MONEY = MONEY + 5000
    ns.UpdateTracker()
    if ns.db.quests[accepted.id] then error("quest should have completed") end
    if #ns.db.results ~= 1 then error("result not recorded") end
  end
end)

step("crafting tab", function()
  -- skill-up colours, Classic rules
  local r = { skill = 100, yellow = 110, grey = 130 }
  local want = { [90] = nil, [105] = "orange", [115] = "yellow", [125] = "green", [130] = "grey" }
  for sk, c in pairs(want) do
    if ns.RecipeColor(r, sk) ~= c then error("colour at " .. sk .. ": " .. tostring(ns.RecipeColor(r, sk))) end
  end
  if ns.RecipeColor(r, 90) ~= nil then error("too low should have no colour") end
  if not d.crafting or #d.crafting == 0 then error("no crafting rows from the app") end
  for _, c in ipairs(d.crafting) do
    if not (c.recipe and c.skill and c.steps and c.reagents and c.pid) then error("crafting row incomplete: " .. tostring(c.id)) end
  end
  ns.ShowTab("crafting")
  for _, show in ipairs({ "now", "soon" }) do
    ns.db.settings.craftShow = show
    for _, by in ipairs({ "profit", "each", "skillup", "unlock" }) do ns.db.settings.craftSort = by; ns.RefreshOpen() end
  end
  ns.db.settings.craftShow, ns.db.settings.craftSort = "now", "profit"
  local now = ns.CraftRows("now", {}, {}, true)
  if #now == 0 then error("nothing craftable at the app's skill") end
  for _, e in ipairs(now) do if e.away > 0 then error("'now' shows a recipe above your skill") end end
  local hi = ns.CraftRows("now", {}, { [now[1].task.prof] = 1 }, true)
  for _, e in ipairs(hi) do if e.task.prof == now[1].task.prof then error("live skill 1 should hide that profession's recipes") end end
  ns.Accept(now[1].task)
  if not ns.db.quests[now[1].task.id] then error("craft quest not accepted") end
  ns.Finish(now[1].task.id, true)
  ns.RefreshOpen()
end)

step("resizable window", function()
  local f = ns.Main()
  if not f.grip then error("no resize grip") end
  f.grip.scripts.OnMouseDown(f.grip, "LeftButton")
  f.grip.scripts.OnMouseUp(f.grip)
  local size = ns.db.settings.size_main
  if not size or size[1] ~= 400 then error("size not saved") end
  f.scripts.OnSizeChanged(f)
  f.grip.scripts.OnClick(f.grip)
  if ns.db.settings.size_main then error("right-click should reset the size") end
end)

step("route quest with waypoints", function()
  local _, skills = ns.Professions()
  local zones = ns.RankZones(skills)
  if #zones == 0 then error("no zones ranked for Mining 150") end
  local q = ns.RouteQuest(zones[1])
  MAP = q.map
  ns.Accept(q)
  runTickers(2)
  if waypointsSet == 0 and #q.waypoints > 0 then error("no waypoint set") end
  if #q.waypoints > 1 then
    if not q.waypoints[1][3] then error("stops should say how many spawn spots they cover") end
    if not q.spots or #q.spots < #q.waypoints then error("route spots missing") end
    -- walk to the current stop: the pin moves on and says what to look for
    local before = #printed
    local said = ""
    for _, w in ipairs(q.waypoints) do  -- stand on each stop in turn until the current one is found
      PX, PY = w[1] / 1000, w[2] / 1000
      runTickers(1)
      said = table.concat(printed, "\n", before + 1)
      if said:find("Stop %d+ of") then break end
    end
    if not said:find("Stop %d+ of %d+: mine whatever your minimap shows around here %(%d+ ") then error("arriving at a stop said nothing: " .. said) end
    -- Blizzard clears its pin when you get there: that counts as arriving too
    local cur
    for _, line in ipairs(printed) do cur = line:match("on to stop (%d+)") or cur end
    local nxt = q.waypoints[tonumber(cur)]
    PX, PY, HAS_PIN = nxt[1] / 1000 + 0.03, nxt[2] / 1000, false
    before = #printed
    runTickers(1)
    if not table.concat(printed, "\n", before + 1):find("Stop") then error("a cleared pin near the stop should count as arriving") end
    HAS_PIN, PX, PY = true, 0.5, 0.5
    -- came by and mined nothing within a minute: an empty visit
    NOW = NOW + 61
    ns.SettleVisits()
    local misses = 0
    for _, v in ipairs(ns.db.visits or {}) do if v[4] == 0 then misses = misses + 1 end end
    if misses < 1 then error("an empty stop wasn't recorded") end
    -- a stop that was empty twice is skipped
    if #q.waypoints >= 3 then
      local cur2
      for _, line in ipairs(printed) do cur2 = line:match("on to stop (%d+)") or cur2 end
      cur2 = tonumber(cur2)
      local after = cur2 % #q.waypoints + 1
      local wa = q.waypoints[after]
      table.insert(ns.db.visits, { q.map, wa[1], wa[2], 0, NOW })
      table.insert(ns.db.visits, { q.map, wa[1], wa[2], 0, NOW })
      local wc = q.waypoints[cur2]
      PX, PY = wc[1] / 1000, wc[2] / 1000
      before = #printed
      runTickers(1)
      local went
      for k = before + 1, #printed do went = printed[k]:match("on to stop (%d+)") or went end
      if not went then error("arriving didn't say where next") end
      if tonumber(went) == after then error("a stop that was empty twice should be skipped") end
      PX, PY = 0.5, 0.5
    end
    -- dots on the world map
    WorldMapFrame = CreateFrame("Frame", "WorldMapFrame")
    local canvas = CreateFrame("Frame")
    WorldMapFrame.GetCanvas = function() return canvas end
    WorldMapFrame.GetMapID = function() return q.map end
    local t0 = textures
    ns.DrawRouteDots()
    if textures - t0 < #q.spots then error("route spots not drawn on the world map") end
    WorldMapFrame = nil
  end
  -- you mine a node: the addon notes where and which (from the loot window)
  GetLootSourceInfo = function() return "GameObject-0-1-2-3-1732-000001" end
  fire("LOOT_OPENED")
  if not ns.db.mined or #ns.db.mined ~= 1 or ns.db.mined[1][4] ~= 1732 then error("mined node not recorded") end
  local ore = q.steps[1].items[1]  -- what the loop is for (a 150 miner rides past copper now)
  if not ore then error("route quest lists nothing to gather") end
  table.insert(BAGS[0], { itemID = ore, stackCount = 6 })
  ns.UpdateTracker()
  NOW = NOW + 3700
  ns.UpdateTracker()
  if ns.db.quests[q.id] then error("timed gathering quest should complete after its hour") end
  if (ns.db.results[#ns.db.results].gathered or 0) <= 0 then error("gathered value not counted") end
end)

step("tooltip", function()
  local id
  for k in pairs(d.prices) do if type(k) == "number" then id = k break end end
  tooltipCallback(GameTooltip, { id = id })
  local text = table.concat(GameTooltip.lines or {}, "\n")
  if not text:find("WoW Gold Finder") then error("no tooltip lines for item " .. tostring(id)) end
end)

step("auction house", function()
  AuctionHouseFrame = CreateFrame("Frame", "AuctionHouseFrame")
  AuctionHouseFrame.SearchBar = CreateFrame("Frame")
  AuctionHouseFrame.SearchBar.SearchBox = CreateFrame("EditBox")
  fire("AUCTION_HOUSE_SHOW")
  if not _G.WoWGoldFinderAH then error("AH panel not built") end
  fire("COMMODITY_SEARCH_RESULTS_UPDATED", 2770)
  fire("ITEM_SEARCH_RESULTS_UPDATED", { itemID = 2589 })
  fire("PLAYER_INTERACTION_MANAGER_FRAME_SHOW", 21)
  fire("AUCTION_HOUSE_CLOSED")
end)

step("live prices at the auction house", function()
  -- away from the auction house, Refresh reloads the interface for the app's newest prices
  local shown = AuctionHouseFrame.shown
  AuctionHouseFrame.shown = false
  ns.Refresh()
  if reloads ~= 1 then error("Refresh away from the AH should reload") end
  AuctionHouseFrame.shown = true
  searched = {}
  ns.Refresh()  -- at the auction house: live searches for what the tasks would buy
  if #searched == 0 then error("no live searches sent") end
  for _, id in ipairs(searched) do fire("COMMODITY_SEARCH_RESULTS_UPDATED", id) end
  local l = ns.live[searched[1]]
  if not l or l.units ~= 50 then error("live result not recorded") end
  ns.ShowTab("quests")
  -- everything now pricier than any task would pay: tasks are gone
  COMMODITY = { { unitPrice = 99999999, quantity = 5 } }
  for id in pairs(ns.live) do ns.live[id] = nil end
  searched = {}
  ns.LiveCheck(ns.LiveItems())
  for _, id in ipairs(searched) do fire("COMMODITY_SEARCH_RESULTS_UPDATED", id) end
  local t
  for _, task in ipairs(WoWGoldFinderData.tasks) do
    for _, st in ipairs(task.steps) do if st["do"] == "buy" and st.house == ns.House() and ns.LiveFor(st.item, ns.House()) then t = task end end
  end
  if t then
    local now, why = ns.ApplyLive(t, ns.House())
    if now ~= nil or not why then error("a task whose listings are gone should drop out") end
  end
  ns.RefreshOpen()
  COMMODITY = { { unitPrice = 1, quantity = 50 }, { unitPrice = 999999, quantity = 5 } }
  AuctionHouseFrame.shown = shown
end)

step("full auction house scan", function()
  AuctionHouseFrame.shown = true
  ns.db.lastFullScan = nil
  local items = ns.LiveItems()
  if #items < 2 then error("need two task items for the scan test") end
  local inScan = items[1]
  -- the scan: the first task item cheap (50 units), plus 9000 auctions of other things
  REPL = { { id = inScan.id, count = 20, buyout = 20 }, { id = inScan.id, count = 30, buyout = 30 },
           { id = inScan.id, count = 5, buyout = 5 * 999999 } }
  for k = 1, 9000 do REPL[#REPL + 1] = { id = 900000 + k % 700, count = 1, buyout = 1000 + k } end
  searched = {}
  local r0 = replicated
  ns.Refresh()
  if replicated ~= r0 + 1 then error("Refresh at the AH should ask for a full scan") end
  if ns.FullScanState() ~= "waiting" then error("scan should be waiting for the AH") end
  fire("REPLICATE_ITEM_LIST_UPDATE")
  runTickers(1)
  local state, pct = ns.FullScanState()
  if state ~= "reading" or pct <= 0 or pct >= 100 then error("scan progress wrong: " .. tostring(state) .. " " .. tostring(pct)) end
  ns.RefreshOpen()
  runTickers(5)
  if ns.FullScanState() then error("scan didn't finish") end
  local s = ns.ScanFor(inScan.id)
  if not s or s.min ~= 1 or s.qty ~= 55 then error("scan result wrong for the task item") end
  if not ns.scan or ns.scan.auctions ~= #REPL then error("scan didn't read every auction") end
  local l = ns.LiveFor(inScan.id, ns.House())
  if not l or l.units ~= 50 then error("task item not priced from the scan") end
  for _, id in ipairs(searched) do if id == inScan.id then error("searched again for an item the scan had") end end
  if #searched == 0 then error("items missing from the scan should get a quick search") end
  -- tooltip shows the live price
  GameTooltip.lines = {}
  tooltipCallback(GameTooltip, { id = inScan.id })
  if not table.concat(GameTooltip.lines, "\n"):find("Live") then error("tooltip has no live price after a scan") end
  -- second Refresh within 15 minutes: quick check instead, and says when the next scan is allowed
  local before = #printed
  searched = {}
  ns.Refresh()
  if replicated ~= r0 + 1 then error("asked for a second full scan within 15 minutes") end
  if #searched == 0 then error("no quick check while the full scan is cooling down") end
  if not table.concat(printed, "\n", before + 1):find("Full scan available again") then error("didn't say when the next full scan is allowed") end
  -- the auction house never answers: fall back to a quick check
  NOW = NOW + 16 * 60
  searched = {}
  ns.Refresh()
  if replicated ~= r0 + 2 then error("no full scan after the cooldown") end
  runLater()
  if ns.FullScanState() then error("timed-out scan still pending") end
  if #searched == 0 then error("no quick check after the full scan timed out") end
  -- closing the auction house while waiting drops the scan
  NOW = NOW + 16 * 60
  ns.Refresh()
  fire("AUCTION_HOUSE_CLOSED")
  if ns.FullScanState() then error("scan still pending after closing the AH") end
  runLater()
  REPL = {}
end)

local function shownRows(list)
  local n = 0
  for _, r in ipairs(list.rows or {}) do if r.shown ~= false then n = n + 1 end end
  return n
end

step("deals tab", function()
  if not d.deals then error("no deals from the app") end
  if not ns.TaskTip then error("TaskTip not shared") end
  ns.ShowTab("deals")
  local total = 0
  for _, view in ipairs({ "flips", "vendor", "cross", "disenchant", "crates", "writs" }) do
    ns.db.settings.dealView = view
    for _, where in ipairs({ "all", "home", "blackwater" }) do
      ns.db.settings.dealWhere = where
      for _, u in ipairs({ false, true }) do ns.db.settings.unproven = u ns.RefreshOpen() end
    end
    for _, by in ipairs({ "profit", "hour", "cost", "soon" }) do ns.db.settings.dealSort = by ns.RefreshOpen() end
  end
  for _, view in ipairs({ "flips", "vendor", "cross", "disenchant" }) do
    for _, t in ipairs(d.deals[view] or {}) do
      total = total + 1
      if not (t.id and t.steps and #t.steps > 0 and t.name) then error(view .. " deal incomplete: " .. tostring(t.id)) end
    end
  end
  if total == 0 then error("no flips, vendor, cross or disenchant deals at all") end
  ns.db.settings.dealView, ns.db.settings.dealWhere, ns.db.settings.unproven = "flips", "all", true
  ns.RefreshOpen()
  local page = ns.main.pages.deals
  local first
  for _, view in ipairs({ "flips", "vendor", "cross", "disenchant" }) do
    if not first and #(d.deals[view] or {}) > 0 then ns.db.settings.dealView = view first = view end
  end
  ns.RefreshOpen()
  if shownRows(page.list) == 0 then error("deals list empty for " .. first) end
  local before = 0
  for _ in pairs(ns.db.quests) do before = before + 1 end
  page.list.rows[1].scripts.OnClick(page.list.rows[1])
  local after = 0
  for id in pairs(ns.db.quests) do after = after + 1 end
  if after ~= before + 1 then error("clicking a deal should start it as a quest") end
  for id, q in pairs(ns.db.quests) do if q.task.kind ~= "gather" then ns.Finish(id, true) end end
  ns.db.settings.unproven = false
end)

step("market tab", function()
  if not d.market or not d.names then error("no market data or names from the app") end
  ns.ShowTab("market")
  for _, chip in ipairs({ "signals", "gainers", "losers", "sellers", "watch", "alerts" }) do
    ns.db.settings.marketChip = chip
    ns.RefreshOpen()
  end
  local page = ns.main.pages.market
  -- search by name finds items the game hasn't cached (names come from the app)
  local id, name = next(d.names)
  page.search:SetText(name:sub(2, 6))
  ns.RefreshOpen()
  if shownRows(page.list) == 0 then error("search found nothing for '" .. name:sub(2, 6) .. "'") end
  if ns.ItemName(287013) == "item 287013" and d.names[287013] then error("names from the app not used") end
  -- an item's detail and price chart
  page.list.rows[1].scripts.OnClick(page.list.rows[1])
  if not page.detailFrame.shown then error("detail view didn't open") end
  ns.RefreshOpen()
  page.detailFrame.back.scripts.OnClick(page.detailFrame.back)
  page.search:SetText("")
  for _, r in ipairs(d.market.rows) do
    if r.spark and #r.spark > 1 then
      ns.db.settings.marketChip = "signals"
      local f = page.detailFrame
      f.spark:Set(r.spark)
      break
    end
  end
  -- watchlist: star, unstar, star another; the app gets the changes
  ns.ToggleWatch("2589")
  if not ns.Watched("2589") then error("star didn't stick") end
  ns.ToggleWatch("2589")
  if ns.Watched("2589") then error("unstar didn't stick") end
  ns.ToggleWatch("2770")
  ns.db.settings.marketChip = "watch"
  ns.RefreshOpen()
  -- alerts: checked against what's listed
  d.market.alerts = { { key = "2770", house = "home", kind = "below", value = 99999999, name = "Copper Ore" },
                      { key = "2589", house = "home", kind = "above", value = 99999999, name = "Linen Cloth" } }
  local hit = ns.AlertState(d.market.alerts[1])
  local miss = ns.AlertState(d.market.alerts[2])
  if ns.Price(2770) and (hit ~= true or miss ~= false) then error("alert states wrong") end
  ns.db.settings.marketChip = "alerts"
  ns.RefreshOpen()
  local before = #printed
  ns.Fire("WGF_SCANNED")
  if ns.Price(2770) and not table.concat(printed, "\n", before + 1):find("Alert:") then error("triggered alert not announced") end
  d.market.alerts = {}
end)

step("settings tab", function()
  ns.ShowTab("settings")
  local page = ns.main.pages.settings
  ns.db.settings.budget = "all"
  if ns.Budget() ~= MONEY then error("budget all") end
  ns.db.settings.budget = "keep"
  if ns.Budget() ~= math.floor(MONEY * 0.75) then error("budget keep") end
  ns.db.settings.budget, ns.db.settings.budgetGold = "fixed", 5
  if ns.Budget() ~= 50000 then error("budget fixed") end
  ns.RefreshOpen()
  ns.ShowTab("quests")
  ns.db.settings.budget = "all"
  ns.ShowTab("settings")
  -- the app's settings: typed here, sent at the next reload
  local minProfit, minRoi = page.controls[3], page.controls[4]
  minProfit:SetText("3")
  minProfit.scripts.OnEnterPressed(minProfit)
  minRoi:SetText("25")
  minRoi.scripts.OnEnterPressed(minRoi)
  local own = page.controls[7]
  own.buttons[2].scripts.OnClick(own.buttons[2])
  local s = ns.AppSettings()
  if s.min_profit_gold ~= 3 or math.abs(s.min_roi - 0.25) > 1e-9 or s.own_value ~= "free" then error("settings not changed") end
  if not ns.db.appSettings.ts then error("settings change has no time") end
  ns.RefreshOpen()
  for _, c in ipairs(page.controls) do
    if c.buttons then for _, b in ipairs(c.buttons) do b.scripts.OnClick(b) end end
  end
  own.buttons[2].scripts.OnClick(own.buttons[2])
  ns.db.settings.tooltip, ns.db.settings.ahPanel, ns.db.settings.hideMinimap = true, true, nil
end)

step("farming tab and kill speed", function()
  local f = d.farming
  if not f or not f.rows or #f.rows == 0 then error("no farming rows from the app") end
  for _, r in ipairs(f.rows) do
    if not (r.npc and r.name and r.value and r.waypoints and r.spots and r.drops) then error("farming row incomplete: " .. tostring(r.name)) end
  end
  PLAYER_LEVEL = 10
  ns.ShowTab("farming")
  for _, band in ipairs({ "level", "easy" }) do
    ns.db.settings.farmBand = band
    for _, by in ipairs({ "gold", "kill", "sure" }) do ns.db.settings.farmSort = by ns.RefreshOpen() end
  end
  ns.db.settings.farmBand, ns.db.settings.farmSort = "level", "gold"
  ns.RefreshOpen()
  local rows = ns.FarmRows(10, "level")
  if #rows == 0 then error("nothing to farm at level 10") end
  local before = rows[1].kills
  -- fight: target a creature, pull it, it dies 8 s later, 5 s to the next pull, twelve times
  local target = rows[1].row
  ns.db.combat = nil
  local function fight(guid, seconds, dies)
    TARGET_GUID, TARGET_LEVEL, TARGET_DEAD = guid, target.max, false
    fire("PLAYER_TARGET_CHANGED")
    fire("PLAYER_REGEN_DISABLED")
    NOW = NOW + seconds
    TARGET_DEAD = dies
    fire("PLAYER_REGEN_ENABLED")
  end
  for k = 1, 12 do
    fight("Creature-0-1-2-3-" .. target.npc .. "-" .. k, 8, true)
    NOW = NOW + 5
  end
  -- running away (it's still alive) isn't a kill
  fight("Creature-0-1-2-3-" .. target.npc .. "-77", 6, false)
  NOW = NOW + 5
  -- a player isn't a creature
  fight("Player-1-00000002", 6, true)
  NOW = NOW + 5
  local c = ns.Combat()
  if not c or c.kills ~= 12 then error("fights not measured") end
  if math.abs(c.downtime - 5) > 0.01 then error("time between kills wrong: " .. tostring(c.downtime)) end
  if c.ratio >= 1 then error("8 s fights should measure faster than the model") end
  local after = ns.FarmRows(10, "level")[1]
  if after.row.npc == target.npc and after.kills < before then error("faster fights should not mean fewer kills an hour") end
  -- farm it as a quest: spots on the map, kills counted
  local page = ns.main.pages.farming
  page.list.rows[1].scripts.OnClick(page.list.rows[1])
  local q
  for _, qq in pairs(ns.db.quests) do if qq.task.kind == "farm" then q = qq end end
  if not q then error("farming quest not started") end
  if not q.task.spots or #q.task.spots == 0 then error("farm quest has no spawn spots") end
  TARGET_GUID, TARGET_DEAD = "Creature-0-1-2-3-" .. q.task.npc .. "-99", false
  fire("PLAYER_TARGET_CHANGED")
  fire("PLAYER_REGEN_DISABLED")
  NOW = NOW + 9
  TARGET_DEAD = true
  fire("PLAYER_REGEN_ENABLED")
  TARGET_GUID, TARGET_DEAD = nil, false
  if (q.kills or 0) ~= 1 then error("kill not counted for the farming quest") end
  ns.UpdateTracker()
  ns.Finish(q.task.id)
  PLAYER_LEVEL = 34
end)

step("party share round trip", function()
  local t = { id = "route:1:Mining", title = "Mining loop in Westfall", map = 1436, waypoints = { { 100, 200 }, { 300, 400 } } }
  ns.ShareQuest(t)
  if #addonMessages == 0 then error("no addon message sent") end
  for _, m in ipairs(addonMessages) do fire("CHAT_MSG_ADDON", m[1], m[2], "PARTY", "Tessa-Ironbrook") end
  if not ns.incoming["route:1:Mining"] then error("shared quest not received") end
  local long = string.rep("x", 1000)
  local buf, out = {}, nil
  for _, c in ipairs(ns.Chunk(long, 240)) do out = ns.Unchunk(buf, c) or out end
  if out ~= long then error("chunking lost data") end
end)

step("item names", function()
  fire("ITEM_DATA_LOAD_RESULT", 287013, true)
  runTickers(5)
end)

step("slash commands", function()
  for _, c in ipairs({ "", "gather", "party", "ah", "ah", "tooltip", "tooltip", "minimap", "minimap", "help" }) do
    SlashCmdList.WOWGOLDFINDER(c)
  end
end)

-- logging out (or reloading on a lift): the game hands back nothing; the snapshot must keep what we knew
local realProfs, realMoney, realBags = GetProfessions, MONEY, BAGS[0]
GetProfessions = function() return nil end
MONEY, BAGS[0] = 0, {}
fire("PLAYER_LOGOUT")
GetProfessions, MONEY, BAGS[0] = realProfs, realMoney, realBags

-------------------------------------------------------------------------------
-- write SavedVariables the way WoW does
-------------------------------------------------------------------------------
local function ser(v, ind)
  local t = type(v)
  if t == "string" then return string.format("%q", v) end
  if t == "number" or t == "boolean" then return tostring(v) end
  if t ~= "table" then return "nil" end
  local pad = string.rep("\t", ind + 1)
  local parts = { "{\n" }
  for k, x in pairs(v) do
    if type(x) ~= "function" then
      local key = type(k) == "number" and ("[" .. k .. "]") or ("[" .. string.format("%q", tostring(k)) .. "]")
      parts[#parts + 1] = pad .. key .. " = " .. ser(x, ind + 1) .. ",\n"
    end
  end
  parts[#parts + 1] = string.rep("\t", ind) .. "}"
  return table.concat(parts)
end
WoWGoldFinderDB.debug = nil
local f = io.open(OUT_FILE, "w")
f:write("\nWoWGoldFinderDB = " .. ser(WoWGoldFinderDB, 0) .. "\n")
f:close()

if #errors > 0 then
  for _, e in ipairs(errors) do real_print("ERROR " .. e) end
  os.exit(1)
end
real_print("HARNESS OK chat=" .. #chat .. " results=" .. #WoWGoldFinderDB.results .. " accepted=" .. tostring(accepted and accepted.id))

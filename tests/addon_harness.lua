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
function Frame:RegisterEvent(e) self.events = self.events or {}; self.events[e] = true end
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
function Frame:CreateTexture() return setmetatable({ kind = "tex" }, Frame) end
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
function GetMoney() return MONEY end
function UnitLevel(u) return u == "player" and 34 or 30 end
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
function UnitExists(u) return u == "party1" end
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
local waypointsSet = 0
C_Map = {
  GetBestMapForUnit = function() return MAP end,
  GetPlayerMapPosition = function() return { GetXY = function() return 0.5, 0.5 end } end,
  GetMapInfo = function(id) return { name = "Zone" .. id, mapType = 3, parentMapID = 1415 } end,
  SetUserWaypoint = function() waypointsSet = waypointsSet + 1 end,
}
UiMapPoint = { CreateFromCoordinates = function(m, x, y) return { m, x, y } end }
C_SuperTrack = { SetSuperTrackedUserWaypoint = function() end }
local tickers = {}
C_Timer = {
  After = function(_, fn) fn() end,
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
function ReloadUI() reloads = reloads + 1 end
C_AuctionHouse = {
  MakeItemKey = function(id) return { itemID = id } end,
  SendSearchQuery = function(key) searched[#searched + 1] = key.itemID end,
  IsThrottledMessageSystemReady = function() return true end,
  GetNumCommoditySearchResults = function() return #COMMODITY end,
  GetCommoditySearchResultInfo = function(_, i) return COMMODITY[i] end,
  GetNumItemSearchResults = function() return 1 end,
  GetItemSearchResultInfo = function() return { buyoutAmount = 1, quantity = 1 } end,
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

step("route quest with waypoints", function()
  local _, skills = ns.Professions()
  local zones = ns.RankZones(skills)
  if #zones == 0 then error("no zones ranked for Mining 150") end
  local q = ns.RouteQuest(zones[1])
  MAP = q.map
  ns.Accept(q)
  runTickers(2)
  if waypointsSet == 0 and #q.waypoints > 0 then error("no waypoint set") end
  table.insert(BAGS[0], { itemID = 2770, stackCount = 6 })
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

fire("PLAYER_LOGOUT")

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

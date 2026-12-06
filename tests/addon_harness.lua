-- Runs the WoWGoldFinder addon outside the game against a stubbed WoW API.
-- usage: lua5.1 addon_harness.lua <addon dir> <Data.lua> <SavedVariables out>
-- Prints "HARNESS OK" when every scenario ran without a Lua error.
local ADDON_DIR, DATA_FILE, OUT_FILE = arg[1], arg[2], arg[3]
local errors = {}
local function fail(msg) errors[#errors + 1] = msg end

-- every text a player reads (labels, lines, tooltips, chat) that the addon set: the text lint at
-- the end fails "/reload", "Setup ->", "Settings ->", "check back", "restart WoW", "later" and "yet"
-- (F4). Texts set with Chart.lua on the way are the chart builder's (block G) and not linted here.
local readTexts = {}
local function read(t)
  if type(t) ~= "string" or t == "" or readTexts[t] ~= nil then return end
  local first = debug.getinfo(3, "S")
  if first and first.source:find("addon_harness%.lua$") then return end  -- (the harness's own)
  local lint = true
  for lvl = 3, 14 do
    local info = debug.getinfo(lvl, "S")
    if not info then break end
    if info.source:find("Chart%.lua$") then lint = false break end
  end
  readTexts[t] = lint
end

-------------------------------------------------------------------------------
-- a tiny fake WoW
-------------------------------------------------------------------------------
local NOW = 1800000000
function time(t) if t then return os.time(t) end return NOW end
date = os.date
local printed = {}
local real_print = print
function print(...)
  local parts = {}
  for i = 1, select("#", ...) do parts[#parts + 1] = tostring(select(i, ...)) end
  local line = table.concat(parts, " ")
  printed[#printed + 1] = line
  read(line)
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
function Frame:HookScript(name, fn)
  local old = self.scripts and self.scripts[name]
  self:SetScript(name, function(...) if old then old(...) end fn(...) end)
end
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
-- sizes and anchors are remembered (and text is measured by its font), so layoutCheck can work out
-- where each control ends up on a page
function Frame:SetWidth(w) self._w = w end
function Frame:SetHeight(h) self._h = h end
function Frame:SetSize(w, h) self._w, self._h = w, h end
-- a region anchored by its sides is as wide (tall) as its anchors make it, like in the game
local absBox  -- (set further down: where a region sits on the screen)
function Frame:GetWidth()
  local w = rawget(self, "_w")
  if w then return w end
  if absBox and rawget(self, "_points") and next(self._points) then
    local ok, L, R = pcall(absBox, self)
    if ok and R and R - L > 0 then return R - L end
  end
  return 400
end
function Frame:GetHeight()
  local h = rawget(self, "_h")
  if h then return h end
  if absBox and rawget(self, "_points") and next(self._points) then
    local ok, _, _, T, B = pcall(absBox, self)
    if ok and T and T - B > 0 then return T - B end
  end
  return 300
end
function Frame:GetPoint() return "CENTER", nil, "CENTER", 0, 0 end
function Frame:ClearAllPoints() self._points = {} end
-- does `region` hang off `target`, directly or through the regions it's anchored to?
local function anchoredTo(region, target, seen)
  if region == target then return true end
  if type(region) ~= "table" or seen[region] then return false end
  seen[region] = true
  for _, p in pairs(rawget(region, "_points") or {}) do
    if anchoredTo(p.rel, target, seen) then return true end
  end
  return false
end
function Frame:SetPoint(point, rel, relPoint, x, y)
  if type(rel) == "number" then rel, relPoint, x, y = nil, nil, rel, relPoint
  elseif type(relPoint) == "number" then relPoint, x, y = nil, relPoint, x end
  if type(rel) == "string" then rel = _G[rel] end
  -- the game refuses an anchor loop (5 Dec: Deals' search box and its label; the window stayed blank)
  if rel and anchoredTo(rel, self, {}) then
    error("Action[SetPoint] failed because[Cannot anchor to a region dependent on it]", 2)
  end
  self._points = self._points or {}
  self._points[point] = { rel = rel or self.parent, relPoint = relPoint or point, x = x or 0, y = y or 0 }
end
function Frame:SetAllPoints(rel)
  self._points = {
    TOPLEFT = { rel = rel or self.parent, relPoint = "TOPLEFT", x = 0, y = 0 },
    BOTTOMRIGHT = { rel = rel or self.parent, relPoint = "BOTTOMRIGHT", x = 0, y = 0 },
  }
end
-- text is measured on the wide side of the game's fonts (Friz Quadrata): about 7.5 px a character at
-- the normal size, 6.2 small, 9.5 large, so a control that fits here fits in the game. An icon in the
-- text (|T..|t, |A..|a) counts as two characters.
local FONT_W = { normal = 7.5, small = 6.2, large = 9.5, huge = 12 }
local FONT_H = { normal = 14, small = 12, large = 17, huge = 22 }
local function fontSize(font)
  font = tostring(font or "")
  if font:find("Huge") then return "huge" end
  if font:find("Large") then return "large" end
  if font:find("Small") or font:find("Tiny") then return "small" end
  return "normal"
end
local function plainText(t)
  return (tostring(t or ""):gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", ""):gsub("|T.-|t", "xx"):gsub("|A.-|a", "xx"))
end
-- the widest line of a text, in pixels
local function measure(t, font)
  local w = 0
  for line in (plainText(t) .. "\n"):gmatch("(.-)\n") do w = math.max(w, #line) end
  return w * FONT_W[fontSize(font)]
end
local function addKid(parent, r)
  if type(parent) ~= "table" then return end
  local k = rawget(parent, "_kids")
  if not k then k = {} rawset(parent, "_kids", k) end
  k[#k + 1] = r
end
function Frame:SetText(t)
  self.text = t
  read(t)
  local fs = rawget(self, "_fs")
  if fs then fs.text = t end
end
function Frame:SetFontString(fs) self._fs = fs end
function Frame:GetFontString() return rawget(self, "_fs") end
function Frame:SetFontObject(f) self.font = f end
function Frame:SetJustifyH(j) self._justH = j end
function Frame:SetWordWrap(v) self._wrap = v end
function Frame:SetMaxLines(n) self._maxLines = n end
function Frame:SetSpacing(s) self._spacing = s end
-- like the game's: a text given a width reports no more than that width (cut short with "...", it
-- reports what shows); GetUnboundedStringWidth is its whole width. The checks below measure the
-- whole width, so a control sized from GetStringWidth on a reused text is caught cut short.
function Frame:GetStringWidth()
  local w = measure(self.text, self.font)
  local box = rawget(self, "_w")
  if self.kind == "fs" and box and box > 0 and w > box then return box end
  return w
end
function Frame:GetUnboundedStringWidth() return measure(self.text, self.font) end
function Frame:GetTextWidth()
  local fs = rawget(self, "_fs")
  if fs then return measure(fs.text, fs.font) end
  return measure(self.text, self.font or "GameFontNormal")
end
function Frame:CreateFontString(_, _, template)
  local fs = setmetatable({ kind = "fs", parent = self, font = template }, Frame)
  addKid(self, fs)
  return fs
end
local textures = 0
function Frame:CreateTexture() textures = textures + 1 return setmetatable({ kind = "tex", parent = self }, Frame) end
function Frame:CreateLine() return setmetatable({ kind = "line" }, Frame) end
function Frame:GetFrameLevel() return 5 end
function Frame:SetScrollChild(c) self.child = c end
function Frame:GetParent() return self.parent end
function Frame:IsEnabled() return self.enabled ~= false end
function Frame:SetEnabled(v) self.enabled = v end
function Frame:GetItem() return nil, nil end
function Frame:AddDoubleLine(l, r) read(l) read(r) self.lines = self.lines or {}; self.lines[#self.lines + 1] = tostring(l) .. " = " .. tostring(r) end
function Frame:AddLine(l) read(l) self.lines = self.lines or {}; self.lines[#self.lines + 1] = tostring(l) end
function Frame:StartMoving() end
function Frame:StopMovingOrSizing() end
-- model frames: what was asked of them (modelCalls), and whether they draw: a display ID with a file
-- in MODEL_FILES, a creature the game has cached (CACHED_CREATURES); a unit's model is UNIT_DISPLAYS[unit]
local modelCalls = {}
MODEL_FILES, CACHED_CREATURES, UNIT_DISPLAYS = {}, {}, {}
function Frame:SetDisplayInfo(id) modelCalls[#modelCalls + 1] = "display:" .. tostring(id) self._file = MODEL_FILES[id] end
function Frame:SetCreature(npc) modelCalls[#modelCalls + 1] = "creature:" .. tostring(npc) self._file = CACHED_CREATURES[npc] end
function Frame:ClearModel() self._file, self._display = nil, nil end
function Frame:GetModelFileID() return self._file end
function Frame:SetUnit(u) self._display = UNIT_DISPLAYS[u] return self._display ~= nil end
function Frame:GetDisplayInfo() return self._display or 0 end
NO_SPINNER_TEMPLATE = false  -- a client without the game's LoadingSpinnerTemplate

function CreateFrame(kind, name, parent, template)
  if template == "LoadingSpinnerTemplate" and NO_SPINNER_TEMPLATE then
    error('CreateFrame(): Couldn\'t find inherited node "LoadingSpinnerTemplate"', 2)
  end
  local f = setmetatable({ kind = kind, name = name, parent = parent, template = template, shown = true }, Frame)
  if template == "LoadingSpinnerTemplate" then  -- (the game's: 48 px, a looping turn while shown)
    f._w, f._h = 48, 48
    f.Anim = { Play = function(a) a.playing = true end, Stop = function(a) a.playing = false end }
  end
  frames[#frames + 1] = f
  addKid(parent, f)
  if template == "UIPanelCloseButton" then f._w, f._h = 32, 32 end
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
SHIFT_DOWN = false
function IsShiftKeyDown() return SHIFT_DOWN end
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
  if u == "mouseover" then return MOUSEOVER_GUID end
  if u == "npc" then return NPC_GUID end
  return nil
end
function UnitIsDead(u) return u == "target" and TARGET_DEAD or false end
function GetMoney() return MONEY end
PLAYER_LEVEL = 34
function UnitLevel(u) if u == "player" then return PLAYER_LEVEL end if u == "target" then return TARGET_LEVEL or 30 end return 30 end
-- a target's health and mana (TARGET_HP unset: the game's per-cent 100, which the addon ignores)
function UnitHealthMax(u) if u == "target" then return TARGET_HP or 100 end return 100 end
function UnitPowerMax(u) if u == "target" then return TARGET_MP or 0 end return 0 end
function UnitFactionGroup() return "Horde" end
PLAYER_CLASS, PLAYER_RACE = 1, 2  -- a Warrior, an Orc
function UnitClass(u) if u == "player" then return "Warrior", "WARRIOR", PLAYER_CLASS end end
function UnitRace(u) if u == "player" then return "Orc", "Orc", PLAYER_RACE end end
-- in a raid (RAID = true) the group is raid1 (you), raid2 (Tessa) and raid3 (Orvin)
RAID = false
local RAID_UNITS = { raid1 = { "Brumboldt", "Doomlet" }, raid2 = { "Tessa", "Ironbrook" }, raid3 = { "Orvin", "Stonehand" } }
function UnitName(u)
  if u == "player" then return "Brumboldt" end
  if u == "party1" then return "Tessa" end
  if u == "npc" then return "Auctioneer" end
  if RAID and RAID_UNITS[u] then return RAID_UNITS[u][1] end
end
function UnitFullName(u)
  if u == "player" then return "Brumboldt", "Doomlet" end
  if u == "party1" then return "Tessa", "Ironbrook" end
  if RAID and RAID_UNITS[u] then return RAID_UNITS[u][1], RAID_UNITS[u][2] end
end
function UnitExists(u) return u == "party1" or (RAID and RAID_UNITS[u] ~= nil) or (u == "target" and TARGET_GUID ~= nil) end
function UnitIsUnit(a, b)
  local function who(u) if RAID and u == "raid1" then return "player" end return u end
  return who(a) == who(b)
end
function UnitReaction() return 5 end
IN_GROUP = true
function IsInGroup() return IN_GROUP end
-- XP, rested, creatures' casts, modified clicks
PLAYER_XP, PLAYER_XP_MAX, RESTED = 1000, 8000, 0
function UnitXP() return PLAYER_XP end
function UnitXPMax() return PLAYER_XP_MAX end
function GetXPExhaustion() if RESTED > 0 then return RESTED end return nil end
function IsResting() return false end
function UnitClassification() return "normal" end
function UnitIsPlayer(u) return u == "player" or u == "party1" end
function UnitCanAttack(_, u) return u == "target" or (u or ""):find("^nameplate") ~= nil end
C_Spell = { GetSpellName = function(id) return ({ [133] = "Fireball", [6603] = "Auto Attack" })[id] end }
ALT, CTRL = false, false
function IsAltKeyDown() return ALT end
function IsControlKeyDown() return CTRL end
function GetCursorPosition() return 100, 100 end
local hooks = {}
function hooksecurefunc(a, b, c)
  if type(a) == "table" then  -- hooksecurefunc(table, "name", fn): runs fn after the original
    local orig = a[b]
    a[b] = function(...) local r = orig(...) c(...) return r end
  else
    hooks[a] = b
  end
end
function HandleModifiedItemClick() return false end
function IsInRaid() return RAID end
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
DONE_QUESTS, ON_QUESTS = {}, {}
C_QuestLog = { IsQuestFlaggedCompleted = function(id) return DONE_QUESTS[id] == true end,
               IsOnQuest = function(id) return ON_QUESTS[id] == true end,
               GetAllCompletedQuestIDs = function()
                 local t = {}
                 for id, v in pairs(DONE_QUESTS) do if v then t[#t + 1] = id end end
                 return t
               end }
C_Map = {
  GetBestMapForUnit = function() return MAP end,
  GetPlayerMapPosition = function() return { GetXY = function() return PX, PY end } end,
  HasUserWaypoint = function() return HAS_PIN end,
  -- (the game gives the pin back as plain tables: no GetXY on its position)
  GetUserWaypoint = function()
    if not (HAS_PIN and PIN_POINT) then return nil end
    local x, y = PIN_POINT.position:GetXY()
    return { uiMapID = PIN_POINT.uiMapID, position = { x = x, y = y } }
  end,
  GetMapInfo = function(id) return { name = "Zone" .. id, mapType = 3, parentMapID = 1415 } end,
  SetUserWaypoint = function(point) waypointsSet = waypointsSet + 1 PIN_POINT = point end,
}
UiMapPoint = { CreateFromCoordinates = function(m, x, y)
  return { m, x, y, uiMapID = m, position = { GetXY = function() return x, y end } }
end }
C_SuperTrack = { SetSuperTrackedUserWaypoint = function() end }
local askedLinks = {}
-- an item's tooltip (C_TooltipInfo.GetItemByID): its name, then TOOLTIP_TEXT[id]'s lines ({type, text});
-- UNCACHED[id]: the game hasn't loaded the item (C_Item.IsItemDataCachedByID), so no text until
-- ITEM_DATA_LOAD_RESULT. A Copper Ore flavor line, a potion's Use: line, a fixture item the game loads late
TOOLTIP_TEXT = { [2770] = { { 37, '"Raw copper, mined from the earth."' } },
                 [118] = { { 44, "Use: Restores 70 to 90 health." }, { 37, '"A fixture flavor line."' } } }
UNCACHED = { [2592] = true }
C_TooltipInfo = {
  GetHyperlink = function(link) askedLinks[#askedLinks + 1] = link return {} end,
  GetItemByID = function(id)
    local lines = { { type = 0, leftText = "Item" .. id }, { type = 20, leftText = "Binds when picked up" } }
    for _, l in ipairs(TOOLTIP_TEXT[id] or {}) do lines[#lines + 1] = { type = l[1], leftText = l[2] } end
    return { lines = lines }
  end,
}
C_Item.IsItemDataCachedByID = function(id) return not UNCACHED[id] end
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
local tooltipCallback, unitCallback
TooltipDataProcessor = { AddTooltipPostCall = function(kind, fn) if kind == 2 then unitCallback = fn else tooltipCallback = fn end end }
Enum = { TooltipDataType = { Item = 0, Unit = 2 }, PlayerInteractionType = { Auctioneer = 21 }, AuctionHouseSortOrder = { Price = 0 } }
local COMMODITY = { { unitPrice = 1, quantity = 50 }, { unitPrice = 999999, quantity = 5 } }
local searched, reloads = {}, 0
local REPL, replicated = {}, 0
function ReloadUI() reloads = reloads + 1 end
-- when the addon may reload by itself: away, in combat, in an instance, typing
local AFK, INCOMBAT, INSTANCE, FOCUS = false, false, false, nil
function UnitIsAFK() return AFK end
function InCombatLockdown() return INCOMBAT end
function IsInInstance() return INSTANCE, INSTANCE and "party" or "none" end
function GetCurrentKeyBoardFocus() return FOCUS end
C_AuctionHouse = {
  MakeItemKey = function(id) return { itemID = id } end,
  SendSearchQuery = function(key) searched[#searched + 1] = key.itemID end,
  IsThrottledMessageSystemReady = function() return true end,
  GetNumCommoditySearchResults = function() return #COMMODITY end,
  GetCommoditySearchResultInfo = function(_, i) return COMMODITY[i] end,
  GetNumItemSearchResults = function() return 1 end,
  GetItemSearchResultInfo = function() return { buyoutAmount = 1, quantity = 1 } end,
  ReplicateItems = function() replicated = replicated + 1 end,
  ConfirmCommoditiesPurchase = function() end,
  PlaceBid = function() end,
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
local function shownRows(list)
  local n = 0
  for _, r in ipairs(list.rows or {}) do if r.shown ~= false then n = n + 1 end end
  return n
end
-- a row's details (a plain click opens them) and the page they're on
local function detailsOf(row)
  local list = row.parent and row.parent.parent
  local page = list and list.parent
  return page and rawget(page, "details"), page
end
-- a row's click: its details open, then their first action runs (what a click did before 1.12)
local function act(row, button)
  row.scripts.OnClick(row, button or "LeftButton")
  local d = detailsOf(row)
  if not d or d.shown == false then error("a click on '" .. tostring(row.left.text) .. "' didn't open its details") end
  local b = d.actions[1]
  if b.shown == false then error("the details of '" .. tostring(row.left.text) .. "' have no action") end
  b.scripts.OnClick(b, "LeftButton")
  if d.shown ~= false then error("the details should close after their action") end
  return d
end

-- a creature row (Farming's Gold and XP views): the click opens the creature view (its model, the
-- facts, its drops), its Farm it starts the quest, the arrow goes back to the list
local function farmIt(page, row)
  row.scripts.OnClick(row, "LeftButton")
  local f = page.detailFrame
  if not f or f.shown == false or page.listView.shown ~= false then
    error("a click on '" .. tostring(row.left.text) .. "' didn't open its creature view")
  end
  if f.portrait.what ~= "model" or f.model.npc == nil then error("the creature view of '" .. tostring(row.left.text) .. "' has no model") end
  f.farm.scripts.OnClick(f.farm, "LeftButton")
  f.back.scripts.OnClick(f.back)
  if f.shown ~= false or page.listView.shown == false then error("the arrow back should bring the list back") end
  return f
end

-- one number everywhere: what the addon works out from Data.lua and Bestiary.lua for creatures, at
-- the app's level and with nothing measured yet (test_pipeline compares each line with the app's API):
-- the Farming Gold list, the encyclopedia's rows, every drop and its basis, who drops an item, the XP
-- and time-to-level formulas
step("cross-surface: creature numbers for the app to compare", function()
  local b, fd = ns.Bestiary(), WoWGoldFinderData and WoWGoldFinderData.farming
  if not b or not fd or #fd.rows == 0 then error("no Bestiary.lua or Farming rows from the app") end
  local me = ns.Char()  -- (kill speed and XP are kept per character)
  local keepLevel, keepCombat, keepCal = PLAYER_LEVEL, me.combat, me.xpCal
  -- (nothing measured; a check on real data passes in the app's measured kill speed and XP)
  me.combat, me.xpCal = CROSS_COMBAT, CROSS_XPCAL
  local out = {}
  local function put(...)
    local t = { "CROSS" }
    for i = 1, select("#", ...) do t[#t + 1] = tostring((select(i, ...))) end
    out[#out + 1] = table.concat(t, "\t")
  end
  PLAYER_LEVEL = fd.level
  put("farmlevel", fd.level)
  for _, r in ipairs(fd.rows) do
    local kills = ns.FarmRate(r, fd.level)
    put("farm", r.npc, r.value, string.format("%.3f", kills), string.format("%.1f", r.value * kills), ns.BasisText(r.share),
      ns.MoneyText(r.money_how, r.money_kills), ns.MoneyTip(r.money_how, r.money_kills, r.est),
      ns.BasisTip(r.share, r.kills, r.yours, r.est))
  end
  -- the Gold list at your level, each band and order (the verified creatures first, then by gold:
  -- ns.FarmRows, ns.FarmSorter): the web's, row for row, with its gold an hour
  for _, band in ipairs({ "level", "easy" }) do
    for _, by in ipairs({ "gold", "kill" }) do
      local list, order = ns.FarmRows(fd.level, band), {}
      table.sort(list, ns.FarmSorter(by))
      for i, e in ipairs(list) do order[i] = e.row.npc .. ":" .. e.gold end
      put("farmorder", by, band, table.concat(order, ","))
    end
  end
  PLAYER_LEVEL = b.level
  put("moblevel", b.level)
  local items = {}
  for npc in pairs(b.mobs) do
    local m = ns.Mob(npc)
    local row = ns.MobRow(m, b.level, 0)
    put("mob", npc, m.value, row.xp, string.format("%.3f", row.kills), string.format("%.1f", row.gold), ns.BasisText(m.share),
      ns.BasisTip(m.share, m.kills, m.yours, m.est), ns.MoneyText(m.moneyHow, m.moneyKills), ns.MoneyTip(m.moneyHow, m.moneyKills, m.est))
    for _, d in ipairs(ns.MobDrops(m)) do
      put("drop", npc, d.item, math.floor(d.chance * 10000 + 0.5), ns.DropBasis(d, ns.AppItemName(d.item), ns.MobLevel(m), m.est))
      items[d.item] = true
    end
  end
  -- the item view's Sources: the creatures (the rare recipe drops only the 1.12 tables list among them;
  -- none for a world drop), each one's chance as shown and where it comes from (the hover)
  local iv = (WoWGoldFinderData.itemview or {}).dropsin or {}
  for _, t in ipairs({ iv.rare or {}, WoWGoldFinderData.iteminfo or {} }) do
    for item in pairs(t) do items[item] = true end
  end
  for item in pairs(items) do
    local by = {}
    for _, x in ipairs(ns.SourceDrops(item)) do
      by[#by + 1] = x.npc .. ":" .. x.per10k .. ":" .. ns.ClassicText(x.per10k)
      put("droppedbasis", item, x.npc, ns.SourceDropBasis(item, x))  -- (the item view's hover)
    end
    put("droppedby", item, table.concat(by, ","))
  end
  for _, lv in ipairs({ 1, 5, 10, 20, 28, 38, 45, 60 }) do
    for mob = math.max(1, lv - 14), lv + 6 do
      for rank = 0, 1 do put("killxp", mob, lv, rank, ns.KillXP(mob, lv, rank)) end
    end
  end
  for _, v in ipairs({ { 185, 1.1 }, { 185, 0.97 }, { 259, 1 }, { 333, 1.25 }, { 101, 0.5 } }) do put("scaled", v[1], v[2], ns.ScaledXP(v[1], v[2])) end
  for _, v in ipairs({ { 49897, 4580, 10941, 247 }, { 1000, 900, 100, 10 }, { 5000, 0, 1234, 77 }, { 7777, 20000, 3333, 150 } }) do
    put("level", v[1], v[2], v[3], string.format("%.6f", ns.LevelTime(v[1], v[2], v[3])), v[4], ns.KillsToLevel(v[1], v[2], v[4]))
    local rate, mins = ns.RestedRate(v[3], v[2])
    put("rested", v[3], v[2], rate or "", mins and string.format("%.4f", mins) or "")
  end
  PLAYER_LEVEL, me.combat, me.xpCal = keepLevel, keepCombat, keepCal
  real_print(table.concat(out, "\n"))
end)

-- one number everywhere, the item view (BUILD_PLAN §8): Used in (each recipe's item, amount, profession,
-- skill, where to learn it, other materials and Crafting's expected profit) and Drops in (each row's
-- name, best chance, label, creature and hover) as the addon works them out from Data.lua and
-- Bestiary.lua, for the app to compare with its API; the fact line for the facts the app sends
-- (expect.lua), checked here
-- every item with an item view section to compare: a material, a drop, a chest's, a level-wide or
-- rare drop, one with sources, one a creature drops
local function itemViewIds()
  local d = WoWGoldFinderData
  local v = d and d.itemview
  if not v then error("no itemview in Data.lua") end
  local ids, seen = {}, {}
  local function add(i)
    i = tonumber(i)
    if i and not seen[i] then seen[i] = true ids[#ids + 1] = i end
  end
  for _, s in pairs(v.usedin.r or {}) do for i in (ns.Split(s, "|")[7] or ""):gmatch("(%d+)%.") do add(i) end end
  for _, t in ipairs({ v.dropsin.rows or {}, v.dropsin.chestOf or {}, v.dropsin.lw or {}, v.dropsin.rare or {}, d.iteminfo or {} }) do
    for i in pairs(t) do add(i) end
  end
  local b = ns.Bestiary()
  for npc in pairs(b and b.mobs or {}) do
    for _, x in ipairs(ns.MobDrops(ns.Mob(npc))) do add(x.item) end
  end
  table.sort(ids)
  return ids
end

step("cross-surface: the item view's Used in, Drops in and fact line", function()
  local ids = itemViewIds()
  local out = {}
  for _, id in ipairs(ids) do
    local t = { "ITEMVIEW", "usedin", id }
    for _, r in ipairs(ns.UsedIn(id)) do
      local others = {}
      for _, o in ipairs(r.others) do others[#others + 1] = o[1] .. "x" .. string.format("%g", o[2]) end
      local ev = ns.RecipeExpected(r.recipe)
      t[#t + 1] = table.concat({ r.recipe, r.made or "", r.name, string.format("%g", r.qty), r.prof, tostring(r.mine), r.skillText,
        r.where, r.teach or "", table.concat(others, ","), string.format("%g", r.out), ev and string.format("%d", ev) or "" }, "|")
    end
    out[#out + 1] = table.concat(t, "\t")
    t = { "ITEMVIEW", "dropsin", id }
    for _, r in ipairs(ns.DropsIn(id)) do
      t[#t + 1] = table.concat({ r.name, r.kind, r.per10k or "", tostring(r.verified), r.npc or "", r.map or "",
        table.concat(r.tip or {}, "~") }, "|")
    end
    out[#out + 1] = table.concat(t, "\t")
  end
  local api = arg[4] and dofile(arg[4])
  local n = 0
  for _, c in ipairs(api and api.facts or {}) do
    local got = ns.FactLine(c) or ""
    if got ~= c.want then error(string.format("fact line: the addon says '%s', the app '%s'", got, c.want)) end
    n = n + 1
  end
  out[#out + 1] = "ITEMVIEW\tfacts\t" .. n
  real_print(table.concat(out, "\n"))
end)

step("Drops in: a chest, pool, node or creature to skin once a zone (its name and rate), every spot counted", function()
  local di, rows = WoWGoldFinderData.itemview.dropsin, 0
  for _, t in ipairs({ di.chestOf or {}, di.rows or {} }) do
    for id in pairs(t) do
      for _, r in ipairs(ns.DropsIn(id)) do
        if r.kind ~= "zone" and r.kind ~= "dungeon" and r.kind ~= "world" and r.kind ~= "level" then
          rows = rows + 1
          local named = {}
          for i = 2, #r.tip do
            local src = r.tip[i]:gsub(", [%d,]+ here", "")  -- (its name, rate and what it is)
            if not src:match("^%+%d+ more$") then
              if named[src] then error(r.name .. " names " .. src .. " twice: " .. table.concat(r.tip, " ~ ")) end
              named[src] = true
            end
          end
        end
      end
    end
  end
  local got = {}
  for _, id in ipairs({ 900010, 6358 }) do
    for _, r in ipairs(ns.DropsIn(id)) do got[r.name] = r.weight .. ": " .. table.concat(r.tip, " ~ ", 2) end
  end
  local rate = ns.ClassicText(300) .. " a chest, "
  local want = { ["Westfall (chest)"] = "3: Battered Chest: " .. rate .. "3 here",  -- (two maps of one name)
                 ["Elwynn Forest (chest)"] = "5: Battered Chest: " .. rate .. "2 here ~ Solid Chest: " .. rate .. "3 here",  -- (two objects)
                 ["Westfall (fishing)"] = "8: Oily Blackmouth School: " .. ns.ClassicText(8500) .. " a catch, 8 here ~ Open water: " }  -- (two pools)
  for name, w in pairs(want) do
    if (got[name] or ""):sub(1, #w) ~= w or (name ~= "Westfall (fishing)" and got[name] ~= w) then
      error(name .. ": " .. tostring(got[name]))
    end
  end
  if rows < 4 then error("too few rows: " .. rows) end
end)

step("debug", function() ns.db.debug = true end)
fire("PLAYER_ENTERING_WORLD")
fire("GROUP_ROSTER_UPDATE")
runTickers(3)

-- the game's text of the items the app has none for, read in the background (Item descriptions): the
-- plain lines kept for the app, an item with none kept as none, one the game loads late read when it has
step("item text read in the background for the app", function()
  local t = ns.db.texts or {}
  if not (t[2770] and #t[2770] == 1 and t[2770][1][1] == 37 and t[2770][1][2] == '"Raw copper, mined from the earth."') then
    error("Copper Ore's flavor line wasn't kept")
  end
  if not (t[118] and #t[118] == 2 and t[118][1][2] == "Use: Restores 70 to 90 health.") then error("the potion's two lines weren't kept") end
  if not t[2589] or #t[2589] ~= 0 then error("an item the game shows no text for should be kept as none") end
  if t[2592] then error("an item the game hadn't loaded was kept") end
  UNCACHED[2592] = nil
  fire("ITEM_DATA_LOAD_RESULT", 2592, true)
  if not ns.db.texts[2592] then error("an item read once the game loaded it wasn't kept") end
end)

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

step("plan extras: left out, within a day, track record", function()
  local ts = {
    { id = "a", title = "A", kind = "flip", verified = true, profit = 500, cost = 100, ev24 = 400, keys = { "k1" }, neff = 9, play = 5 },
    { id = "b", title = "B", kind = "flip", verified = true, profit = 400, cost = 100, ev24 = 100, keys = { "k1" }, neff = 9, play = 5 },
    { id = "c", title = "C", kind = "flip", verified = true, profit = 300, cost = 5000, ev24 = 300, keys = { "k3" }, neff = 9, play = 5 },
  }
  local chosen, totals = ns.Plan(ts, "profit", { budget = 1000, max = 10 })
  if #chosen ~= 1 or chosen[1].id ~= "a" then error("plan picked " .. #chosen) end
  if totals.ev24 ~= 400 or totals.left ~= 900 then error("within a day / left over: " .. tostring(totals.ev24) .. " " .. tostring(totals.left)) end
  local why = {}
  for _, sk in ipairs(totals.skipped) do why[sk.task.id] = sk.why end
  if not (why.b and why.b:find("same listings")) then error("clash not explained: " .. tostring(why.b)) end
  if not (why.c and why.c:find("more than you have")) then error("budget not explained: " .. tostring(why.c)) end
  local rec = ns.QuestRecord({ { kind = "flip", est = 100, actual = 80 }, { kind = "flip", est = 100, actual = 120 }, { kind = "gather", est = 50, actual = 10 } })
  if rec.flip.n ~= 2 or rec.flip.actual ~= 200 or rec.gather.est ~= 50 then error("track record") end
  -- the record says what the calibration uses (F4): gathering and farming from the quests of 5 minutes
  -- or more (a Mining loop closed after 2 minutes doesn't count), trades not at all
  local said = table.concat(ns.QuestRecordLines({ { kind = "gather", est = 100, actual = 30, minutes = 60 },
    { kind = "gather", est = 100, actual = 0, minutes = 2 }, { kind = "flip", est = 100, actual = 0, minutes = 30 },
    { kind = "cross", est = 100, actual = 0, minutes = 30 } }), " ")
  if not said:find("Your quests so far: 1 cross%-AH, 1 flip, 2 gather %(1 long enough: 30%% of the estimate%)%.")
      or not said:find("trades aren't adjusted") then error("track record text: " .. said) end
  -- F5: a gathering task's minutes, the app's rule (planner: play_minutes): its session plus the way to
  -- the route's first stop from where you are, in this zone too; nothing when the way isn't known
  local g = { id = "route:1429:Mining", title = "Mining loop in Elwynn Forest", kind = "gather", verified = true,
              profit = 500000, ev = 500000, cost = 0, play = 60, sell_h = 6, map = 1429, waypoints = { { 400, 410, 1 } }, neff = 20, keys = {} }
  local asked
  local ctx = { budget = 1000, max = 10, map = 1429, travel = function(m, x, y) asked = { m, x, y } return 12.44 end }
  if math.abs(ns.TaskPlay(g, ctx) - 72.4) > 1e-9 or not asked or asked[1] ~= 1429 or asked[2] ~= 400 or asked[3] ~= 410 then
    error("a gathering task's minutes with the way there: " .. tostring(ns.TaskPlay(g, ctx)))
  end
  local gc, gt = ns.Plan({ g }, "hour", ctx)
  if #gc ~= 1 or math.abs(gt.play - 72.4) > 1e-9 or gt.plays[g] ~= gt.play then error("plan play time: " .. tostring(gt.play)) end
  if math.abs(ns.TaskScore(g, "hour", ctx) - 500000 / 72.4 * 60) > 1e-6 then error("per hour score: the same minutes") end
  if ns.TaskPlay(g, { map = 1429, travel = function() return nil end }) ~= 60 then error("way not known: nothing added (the app's 0)") end
  if ns.TaskPlay({ kind = "flip", play = 5, map = 1429 }, ctx) ~= 5 then error("only gathering adds the way there") end
  -- the Plan page: the row and its hover say the same minutes as the totals
  ns.ShowTab("quests")
  local page = ns.main.pages.quests
  do
    local D = WoWGoldFinderData
    local keepTo, keepTasks, keepMode, keepView = ns.TravelTo, D.tasks, ns.db.settings.mode, ns.db.settings.planView
    ns.TravelTo = function() return function() return 12.44 end end
    D.tasks = { g }
    ns.db.settings.mode, ns.db.settings.planView = "hour", "plan"
    ns.RefreshOpen()
    local row = page.list.rows[1]
    local sub, tip = row and row.data and row.data.sub or "", table.concat(row and row.data and row.data.tip or {}, "\n")
    ns.TravelTo, D.tasks, ns.db.settings.mode, ns.db.settings.planView = keepTo, keepTasks, keepMode, keepView
    if not sub:find("1h 12m", 1, true) or not tip:find("Takes about 1h 12m to do", 1, true)
        or not tostring(page.summary.text):find("1h 12m of play", 1, true) then
      error("plan minutes on the page: " .. sub .. " | " .. tip .. " | " .. tostring(page.summary.text))
    end
    ns.RefreshOpen()
  end
  do
    local keep = ns.db.results
    ns.db.results = { { kind = "flip", est = 100, actual = 80 } }
    local lines = table.concat(page.summaryHover.getLines(), "\n")
    ns.db.results = keep
    if not lines:find("Your quests so far: 1 flip%.") then error("track record line: " .. lines) end
  end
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
  for _, e in ipairs(hi) do
    if e.task.prof == now[1].task.prof and e.task.known ~= true then error("live skill 1 should hide that profession's recipes you don't know") end
  end
  -- a recipe you know is craftable now whatever skill the data says (as in the app): never "Coming up"
  local kt = now[1].task
  local keepKnown = kt.known
  kt.known = true
  local function has(rows) for _, e in ipairs(rows) do if e.task == kt then return e end end end
  local e1 = has(ns.CraftRows("now", {}, { [kt.prof] = 1 }, true))
  if not e1 or e1.away ~= 0 then error("a known recipe above your live skill should be under Craft now") end
  if has(ns.CraftRows("soon", {}, { [kt.prof] = 1 }, true)) then error("a known recipe should never be Coming up") end
  if kt.yellow and kt.grey and ns.RecipeColor(kt, 1) ~= "orange" then error("a known recipe under its skill: " .. tostring(ns.RecipeColor(kt, 1))) end
  kt.known = nil
  if has(ns.CraftRows("now", {}, { [kt.prof] = 1 }, true)) then error("a recipe not known above your skill under Craft now") end
  kt.known = keepKnown
  -- the app's details: output, return, raw value, gatherable materials; the meta line
  local c1 = d.crafting[1]
  if not (c1.out and c1.reagents[1][5] ~= nil and c1.raw ~= nil) then error("crafting details missing (out, raw, gatherable)") end
  if not d.crafting_meta or not d.crafting_meta.craftable then error("crafting meta missing") end
  for _, by in ipairs({ "roi", "rpd" }) do ns.db.settings.craftSort = by ns.RefreshOpen() end
  ns.db.settings.craftSort = "profit"
  ns.RefreshOpen()
  local page = ns.main.pages.crafting
  local tip = table.concat(page.list.rows[1].tip, "\n")
  if not tip:find("Materials for one craft") or not tip:find("return") then error("craft tooltip lacks the app's numbers: " .. tip) end
  -- find by name
  local word = now[1].task.recipe:sub(1, 4)
  page.search:SetText(word)
  page.search.scripts.OnTextChanged(page.search, true)
  for _, e in ipairs(ns.CraftRows("now", {}, {}, true, ns.db.settings.craftQuery)) do
    if not ns.CraftMatches(e.task, word) then error("search let through " .. e.task.recipe) end
  end
  page.search.scripts.OnEscapePressed(page.search)
  if ns.db.settings.craftQuery ~= "" then error("escape should clear the search") end
  -- "Only recipes my character knows" hides unknown recipes (once the app has read which you know;
  -- with none read, your skill decides, as in the app)
  local keepKnown = now[1].task.known
  now[1].task.known = false
  local keepApp = ns.db.appSettings
  ns.db.appSettings = { use_known_recipes = true, ts = time() + 1 }
  local function shown() for _, e in ipairs(ns.CraftRows("now", {}, {}, true)) do if e.task == now[1].task then return true end end end
  local keepList = d.crafting_meta.known_list
  d.crafting_meta.known_list = true
  if shown() then error("known-recipes setting ignored in game") end
  d.crafting_meta.known_list = false
  if not shown() then d.crafting_meta.known_list = keepList error("Known recipes only with no list of them should go by skill (as the app)") end
  d.crafting_meta.known_list = keepList
  -- where a recipe you don't know is learned (I5): on hover only, no new tag on the row
  ns.db.appSettings = { use_known_recipes = false, ts = time() + 1 }
  local function tipOf(task)
    ns.RefreshOpen()
    for _, row in ipairs(page.list.rows) do
      local text = table.concat(row.tip or {}, "\n")
      if text:find(task.recipe, 1, true) then return text, row end
    end
    error("no row for " .. task.recipe)
  end
  local t1, keepLearn = now[1].task, now[1].task.learn
  t1.how = "From a trainer at 125"
  local text, row = tipOf(t1)
  if not text:find("From a trainer at 125.", 1, true) or text:find("learn it from your trainer", 1, true) then
    error("learn label in the hover: " .. text) end
  for _, k in ipairs({ "left", "right", "badge", "sub" }) do
    local v = row[k]
    v = type(v) == "table" and (v.text or "") or tostring(v or "")
    if v:find("trainer at 125", 1, true) then error("the learn label belongs in the hover, not on the row (" .. k .. ")") end
  end
  t1.how = "Not on Forever"
  if not tipOf(t1):find("Not on Forever: no trainer or recipe teaches it here.", 1, true) then error("not on Forever hover") end
  t1.how, t1.learn = nil, { item = 2589, price = 0, where = "Drops from Defias Thug (0.3%)" }
  if not tipOf(t1):find("Drops from Defias Thug (0.3%)", 1, true) then error("where the recipe item comes from") end
  t1.learn = keepLearn
  ns.db.appSettings = keepApp
  now[1].task.known = keepKnown
  ns.RefreshOpen()
  ns.Accept(now[1].task)
  if not ns.db.quests[now[1].task.id] then error("craft quest not accepted") end
  ns.Finish(now[1].task.id, true)
  ns.RefreshOpen()
end)

step("crafting: Max crafts and Own materials show the app's own numbers for that setting", function()
  -- the app works each craft out at every Max crafts choice and both Own materials; the addon picks one
  local r = { crafts = 20, each = 100, total = 1999, limit = "max crafts setting",
              v = { ["20m"] = 1, ["10m"] = 2, ["100m"] = 3, ["20f"] = 3, ["1m"] = 0 },
              vs = { { crafts = 20, each = 100, total = 1999, roi = 0.5, limit = "max crafts setting", steps = { { ["do"] = "buy", qty = 60 } } },
                     { crafts = 10, each = 100, total = 1000, roi = 0.5, limit = "max crafts setting", steps = { { ["do"] = "buy", qty = 30 } } },
                     { crafts = 37, each = 80, total = 2950, roi = 0.4, limit = "deposit risk", steps = { { ["do"] = "have", qty = 5 } } } } }
  local keepApp = ns.db.appSettings
  local function at(n, own)
    ns.db.appSettings = { max_crafts = n, own_value = own or "market", ts = time() + 1 }
    ns.CraftAdjust(r)
    if r.off then return "off" end
    return string.format("%d %d %d %.2f %s %s %d", r.crafts, r.each, r.total, r.roi, r.limit, r.steps[1]["do"], r.steps[1].qty)
  end
  local want = {
    { 20, nil, "20 100 1999 0.50 max crafts setting buy 60" },  -- the app's own numbers
    { 10, nil, "10 100 1000 0.50 max crafts setting buy 30" },
    { 100, nil, "37 80 2950 0.40 deposit risk have 5" },         -- the app's best total, deposits counted
    { 20, "free", "37 80 2950 0.40 deposit risk have 5" },
    { 1, nil, "off" },                                          -- no profit there: not shown
    { 20, nil, "20 100 1999 0.50 max crafts setting buy 60" },  -- and back
  }
  for _, w in ipairs(want) do
    local got = at(w[1], w[2])
    if got ~= w[3] then ns.db.appSettings = keepApp error("Max crafts " .. w[1] .. ": " .. got .. ", want " .. w[3]) end
  end
  -- every row the app sent: what the tab shows at each setting is that setting's variant
  local d = ns.Data()
  for _, n in ipairs({ 1, 3, 5, 10, 20, 50, 100 }) do
    for _, own in ipairs({ "market", "free" }) do
      ns.db.appSettings = { max_crafts = n, own_value = own, ts = time() + 1, use_known_recipes = false }
      local shown = {}
      for _, e in ipairs((ns.CraftRows("now", {}, {}, true))) do shown[e.task] = true end
      for _, c in ipairs((ns.CraftRows("soon", {}, {}, true))) do shown[c.task] = true end
      for _, c in ipairs(d.crafting) do
        local i = c.v[n .. (own == "free" and "f" or "m")]
        if i == 0 and shown[c] then ns.db.appSettings = keepApp error(c.recipe .. " shown at " .. n .. own .. " with no profit") end
        local v = c.vs[i]
        -- (ev, ev24: the expected profit the app's Crafting tab shows and judges minimums on there, D1)
        if v and (c.crafts ~= v.crafts or c.each ~= v.each or c.total ~= v.total or c.per ~= v.per or c.ev ~= v.ev
            or c.ev24 ~= v.ev24 or ns.Expected(c) ~= v.ev) then
          ns.db.appSettings = keepApp
          error(string.format("%s at %d %s: %s crafts %s each %s expected, the app's %s %s %s", c.recipe, n, own, tostring(c.crafts),
            tostring(c.each), tostring(c.ev), tostring(v.crafts), tostring(v.each), tostring(v.ev)))
        end
      end
    end
  end
  ns.db.appSettings = keepApp
  for _, c in ipairs(d.crafting) do ns.CraftAdjust(c) end
end)

step("crafting: Known recipes only leaves Coming up alone (as the app's)", function()
  -- the recipes that unlock soon are ones you'd learn: the switch hides unknown ones under Craft now only
  local d = ns.Data()
  local keepApp = ns.db.appSettings
  local function set(known)
    ns.db.appSettings = { use_known_recipes = known, crafting_min_profit = 0, crafting_min_roi = 0, ts = time() + 1 }
  end
  set(false)
  local soon
  for _, c in ipairs(d.crafting) do
    ns.CraftAdjust(c)
    if not soon and not c.off and c.prof then soon = c end
  end
  if not soon then ns.db.appSettings = keepApp error("no craft in the test data") end
  local keepKnown, keepList = soon.known, d.crafting_meta.known_list
  soon.known = false  -- a recipe you don't know, 0 points of its profession: it unlocks soon
  d.crafting_meta.known_list = true  -- (the app read which recipes you know)
  local function has(show, skill)
    for _, e in ipairs((ns.CraftRows(show, {}, { [soon.prof] = skill }, true))) do if e.task == soon then return true end end
  end
  local inSoonOff = has("soon", 0)
  set(true)
  local inSoon, inNow = has("soon", 0), has("now", soon.skill or 1)
  set(false)
  local inNowOff = has("now", soon.skill or 1)
  soon.known, d.crafting_meta.known_list = keepKnown, keepList
  ns.db.appSettings = keepApp
  if not inSoonOff or not inSoon then error("Known recipes only changed Coming up") end
  if inNow or not inNowOff then error("Known recipes only should hide a recipe you don't know under Craft now (only)") end
end)

step("resizable window", function()
  local f = ns.Main()
  if not f.grip then error("no resize grip") end
  f.grip.scripts.OnMouseDown(f.grip, "LeftButton")
  f:SetSize(640, 500) -- dragged
  f.grip.scripts.OnMouseUp(f.grip)
  local size = ns.db.settings.size_main
  if not size or size[1] ~= 640 or size[2] ~= 500 then error("size not saved") end
  f.scripts.OnSizeChanged(f)
  f.grip.scripts.OnClick(f.grip)
  if ns.db.settings.size_main then error("right-click should reset the size") end
end)

step("route quest with waypoints", function()
  local _, skills = ns.Professions()
  local zones = ns.RankZones(skills)
  if #zones == 0 then error("no zones ranked for Mining 150") end
  local q = ns.RouteQuest(zones[1])
  q.cal = 0.75  -- (gold an hour adjusted by earlier quests: the result keeps the factor)
  MAP = q.map
  ns.Accept(q)
  runTickers(2)
  if waypointsSet == 0 and #q.waypoints > 0 then error("no waypoint set") end
  if #q.waypoints > 1 then
    if not q.dynamic then error("a gathering quest should lead to the best spot each time, not round a fixed loop") end
    if not q.waypoints[1][3] or not q.waypoints[1][4] then error("spots should carry their value and what's there") end
    -- the pin goes to the spot most worth the walk from where you are
    local id = q.id
    local function target() return q.waypoints[ns.QuestTarget(id)] end
    local function score(s)
      local d = math.sqrt((s[1] - PX * 1000) ^ 2 + (s[2] - PY * 1000) ^ 2) * 3
      return s[3] / (d / 7 + 15)
    end
    local t = target()
    for _, s in ipairs(q.waypoints) do
      if score(s) > score(t) * 1.0001 then error("the pin isn't on the best spot from here") end
    end
    -- walk there: it's checked, says what's next and how far, and never sends you straight back
    local first = ns.QuestTarget(id)
    local before = #printed
    PX, PY = t[1] / 1000, t[2] / 1000
    runTickers(1)
    local said = table.concat(printed, "\n", before + 1)
    if not said:find("spot checked%. Next: the .- spot .- away") then error("arriving at a spot said nothing useful: " .. said) end
    if ns.QuestTarget(id) == first then error("led straight back to the spot just checked") end
    -- Blizzard clears its pin when you get there: that counts as arriving too
    local nxt = target()
    PX, PY, HAS_PIN = nxt[1] / 1000 + 0.03, nxt[2] / 1000, false
    before = #printed
    runTickers(1)
    if not table.concat(printed, "\n", before + 1):find("spot checked") then error("a cleared pin near the spot should count as arriving") end
    HAS_PIN = true
    -- came by and mined nothing within a minute: an empty visit
    NOW = NOW + 61
    ns.SettleVisits()
    local misses = 0
    for _, v in ipairs(ns.db.visits or {}) do if v[4] == 0 then misses = misses + 1 end end
    if misses < 1 then error("an empty spot wasn't recorded") end
    -- empty visits count as much as they say (the app's spot_trust): a node is up at a spot only
    -- now and then, so twice empty is no reason to skip it; empty time after time, it's skipped
    if #q.waypoints >= 3 then
      local qq = ns.db.quests[id]
      local k = ns.BestSpot(qq)
      local dud = q.waypoints[k]
      local a = d.gather.assume
      if not (a.chance and a.dead) then error("the app's node chance and dead-spot share are missing") end
      for _ = 1, 2 do table.insert(ns.db.visits, { q.map, dud[1], dud[2], 0, NOW }) end
      if ns.BestSpot(qq) ~= k then error("a spot empty twice shouldn't be skipped: a node is up there only now and then") end
      local w = ns.SpotTrust(2, a.chance, a.dead)
      if math.abs(w - (1 - a.chance) ^ 2 / ((1 - a.dead) * (1 - a.chance) ^ 2 + a.dead)) > 1e-9 then error("spot trust sum") end
      for _ = 1, 150 do table.insert(ns.db.visits, { q.map, dud[1], dud[2], 0, NOW }) end
      if ns.BestSpot(qq) == k then error("a spot empty time after time should be skipped") end
      -- visits the app already knew of when it wrote its data are in its spot values: not again
      local gen = d.generated
      d.generated = NOW + 1
      if ns.BestSpot(qq) ~= k then error("visits the app already counted were counted again") end
      d.generated = gen
      for i = #ns.db.visits, 1, -1 do
        local v = ns.db.visits[i]
        if v[2] == dud[1] and v[3] == dud[2] and v[5] == NOW then table.remove(ns.db.visits, i) end
      end
    end
    PX, PY = 0.5, 0.5
    -- dots on the world map
    WorldMapFrame = CreateFrame("Frame", "WorldMapFrame")
    local canvas = CreateFrame("Frame")
    WorldMapFrame.GetCanvas = function() return canvas end
    WorldMapFrame.GetMapID = function() return q.map end
    local t0 = textures
    ns.DrawRouteDots()
    if textures - t0 < #q.spots then error("route spots not drawn on the world map") end
    -- looking at another map (the continent): each spot goes through its world position
    local drawn, keptM, keptW = 0, ns.MapToWorld, ns.WorldToMap
    ns.MapToWorld = function(_, mx, my) return "1", mx * 1000, my * 1000 end
    ns.WorldToMap = function(_, x, y) return x / 1000, y / 1000, "1" end
    Frame.SetColorTexture = function() drawn = drawn + 1 end
    WorldMapFrame.GetMapID = function() return q.map + 100000 end
    local ok, e = pcall(ns.DrawRouteDots)
    Frame.SetColorTexture = nil
    ns.MapToWorld, ns.WorldToMap = keptM, keptW
    if not ok then error("route dots on another map: " .. tostring(e)) end
    if drawn < #q.spots then error("route spots not drawn on another map: " .. drawn .. " of " .. #q.spots) end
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
  if ns.db.results[#ns.db.results].cal ~= 0.75 then error("the quest's calibration factor wasn't kept with its result") end
end)

-- the line to follow at any zoom (6 Dec: zoomed in on Booty Bay its dots were a band of big
-- squares). WoW's world map zooms by scaling its canvas, so dots drawn on it in canvas units grow
-- on screen: they're divided by the canvas scale, and the line's are spaced on screen. Checked at
-- 1x to 8x on the world map and on OpenMap's stitched map; zooming draws them again; the minimap's
-- line at every minimap zoom.
step("route line: the same dot size and gaps on screen at any zoom (world map, OpenMap, minimap)", function()
  local keep = { w2m = ns.WorldToMap, m2w = ns.MapToWorld, nav = ns.navState, quests = ns.db.quests, pw = ns.PlayerWorld,
                 wm = WorldMapFrame, om = OpenMapAPI, color = rawget(Frame, "SetColorTexture"),
                 zoom = rawget(Minimap, "GetZoom"), mw = rawget(Minimap, "_w"), mh = rawget(Minimap, "_h") }
  local ok, err = pcall(function()
    -- a zone 2000 x 1500 yards on a 1000 x 750 canvas (half a canvas unit a yard)
    ns.WorldToMap = function(_, x, y) return x / 2000, y / 1500, "1" end
    ns.MapToWorld = function(_, mx, my) return "1", mx * 2000, my * 1500 end
    -- a line with a bend and a 3-yard lift on it, and a quest's spots and next stop
    ns.navState = { cont = "1", path = { 200, 200, 1400, 200, 1402, 202, 1402, 1100 }, rough = { [3] = "lift" } }
    ns.db.quests = { ["test:zoom"] = { task = { id = "test:zoom", map = MAP, spots = { { 300, 300 }, { 400, 420 }, { 650, 500 } },
                                                 waypoints = { { 300, 300 } } } } }
    WorldMapFrame = CreateFrame("Frame", "WorldMapFrame")
    local canvas = CreateFrame("Frame", nil, WorldMapFrame)
    canvas:SetSize(1000, 750)
    local sc = CreateFrame("Frame", nil, WorldMapFrame)
    sc:SetSize(1000, 750)
    local S = 1
    sc.GetCanvasScale = function() return S end
    WorldMapFrame.ScrollContainer = sc
    WorldMapFrame.GetCanvas = function() return canvas end
    WorldMapFrame.GetMapID = function() return MAP end
    local drawn
    Frame.SetColorTexture = function(self, r, g, b) drawn[#drawn + 1] = { t = self, r = r, g = g, b = b } end
    local KIND = { ["0.3,0.9,1"] = "line", ["0.8,0.4,1"] = "lift", ["1,0.82,0"] = "spot", ["0.25,1,0.25"] = "next", ["1,0.6,0.2"] = "rough" }
    -- what's drawn at a canvas scale: {kind = {{x, y, size} on screen}}
    local function draw(scale, how)
      S, drawn = scale, {}
      if how then how() else ns.DrawRouteDots() end
      local out = { line = {}, lift = {}, spot = {}, next = {}, rough = {} }
      local seq = {}  -- (the line's dots in order, whatever their colour)
      for _, d in ipairs(drawn) do
        local kind = KIND[string.format("%g,%g,%g", d.r, d.g, d.b)]
        local p = d.t._points and d.t._points.CENTER
        if not kind or not p then error("a dot that isn't the line's, a spot or the next stop") end
        local dot = { p.x * scale, p.y * scale, d.t._w * scale, kind = kind }
        table.insert(out[kind], dot)
        if kind == "line" or kind == "lift" or kind == "rough" then seq[#seq + 1] = dot end
      end
      return out, seq
    end
    local function same(a, b) return math.abs(a - b) <= 1e-6 * math.max(1, math.abs(a)) end
    -- every dot of a kind is one size on screen; the line's neighbours a clear gap apart
    local function check(where, got, want, seq)
      for kind, list in pairs(got) do
        for _, p in ipairs(list) do
          want[kind] = want[kind] or p[3]
          if not same(p[3], want[kind]) then error(string.format("%s: a %s dot is %.2f px on screen, not %.2f", where, kind, p[3], want[kind])) end
        end
      end
      local line = got.line
      if #line < 20 then error(where .. ": only " .. #line .. " dots on the line") end
      if #got.lift == 0 then error(where .. ": the lift's part of the line has no dot") end
      if #got.spot ~= 3 or #got.next ~= 1 then error(string.format("%s: %d spots and %d next stops drawn", where, #got.spot, #got.next)) end
      -- neighbours on the walkable part (the lift's dot, there because the lift is short, aside)
      local pairsSeen = 0
      for k = 2, #seq do
        local a, b = seq[k - 1], seq[k]
        if a.kind == "line" and b.kind == "line" then
          pairsSeen = pairsSeen + 1
          local gap = math.sqrt((a[1] - b[1]) ^ 2 + (a[2] - b[2]) ^ 2) / a[3]
          -- (one every 3.5 dot widths; a little less round the bend)
          if gap < 2.4 or gap > 3.6 then error(string.format("%s: two line dots %.2f dot widths apart", where, gap)) end
        end
      end
      if pairsSeen < #line - 3 then error(where .. ": the line's dots aren't in order") end
    end
    local want = {}
    local counts = {}
    for _, scale in ipairs({ 1, 2, 4, 8 }) do
      local got, seq = draw(scale)
      check(string.format("world map at %gx", scale), got, want, seq)
      counts[#counts + 1] = #got.line
    end
    if want.line < 4 or want.line > 12 then error(string.format("the line's dots are %.1f px on screen", want.line)) end
    if not (counts[4] > counts[3] and counts[3] > counts[2] and counts[2] > counts[1]) then
      error("zoomed in, the line should have more dots (each the same size): " .. table.concat(counts, ", "))
    end
    -- the spots and the line stay where they were on the map (only their size and spacing follow the zoom)
    local a, b = draw(1), draw(4)
    if not same(a.spot[2][1] * 4, b.spot[2][1]) or not same(a.line[1][2] * 4, b.line[1][2]) then error("zooming moved the dots") end
    -- OpenMap's stitched map: the same
    OpenMapAPI = { IsStitched = function() return true end,
                   CanvasFromWorldPos = function(c, x, y) if c ~= 1 then return nil end return x / 2000, y / 1500 end }
    for _, scale in ipairs({ 1, 3, 8 }) do
      local got, seq = draw(scale)
      check(string.format("OpenMap at %gx", scale), got, want, seq)
    end
    OpenMapAPI = keep.om
    -- zooming draws them again (the map's canvas scale changes)
    WorldMapFrame.OnCanvasScaleChanged = function() end
    ns.HookWorldMap()
    draw(1)
    local z, zs = draw(6, function() WorldMapFrame:OnCanvasScaleChanged() end)
    check("world map zoomed to 6x", z, want, zs)
    -- Route dots off: no spots, the line still there
    ns.SetFeature("routeDots", false)
    local off = draw(2)
    ns.SetFeature("routeDots", true)
    if #off.spot > 0 or #off.next > 0 or #off.line == 0 then error("Route dots off should leave only the line") end
    -- the minimap: 4 px dots, the same spacing at every zoom (its yards a dot follow its zoom)
    WorldMapFrame = nil
    Minimap:SetSize(140, 140)
    local Z = 0
    Minimap.GetZoom = function() return Z end
    ns.PlayerWorld = function() return "1", 200, 200 end
    local spacing
    for zl = 0, 5 do
      Z, drawn = zl, {}
      ns.UpdateNavLine()
      local pts = {}
      for _, d in ipairs(drawn) do
        local p = d.t._points and d.t._points.CENTER
        if d.t._w ~= 4 or d.t._h ~= 4 then error("a minimap dot is " .. tostring(d.t._w) .. " px at zoom " .. zl) end
        if p and d.t.shown ~= false then pts[#pts + 1] = p end
      end
      if #pts < 5 then error("only " .. #pts .. " minimap dots at zoom " .. zl) end
      local gap = math.sqrt((pts[2].x - pts[1].x) ^ 2 + (pts[2].y - pts[1].y) ^ 2)
      spacing = spacing or gap
      if not same(gap, spacing) then error(string.format("minimap dots %.2f px apart at zoom %d, %.2f at zoom 0", gap, zl, spacing)) end
    end
    if spacing < 6 then error(string.format("minimap dots only %.1f px apart", spacing)) end
  end)
  ns.WorldToMap, ns.MapToWorld, ns.navState, ns.db.quests, ns.PlayerWorld = keep.w2m, keep.m2w, keep.nav, keep.quests, keep.pw
  WorldMapFrame, OpenMapAPI, Frame.SetColorTexture, Minimap.GetZoom = keep.wm, keep.om, keep.color, keep.zoom
  Minimap._w, Minimap._h = keep.mw, keep.mh
  ns.UpdateNavLine()
  if not ok then error(err, 0) end
end)

-- the line ends with its pin (6 Dec: "removing a pin should remove the dotted line too, as well as
-- reaching the destination"): you remove the pin, set another one, or get there. A pin of your own
-- elsewhere (with the addon's map pins off) leaves it be, and a flight master on the way isn't the end.
step("route line: ends when its pin goes or you get there", function()
  local keep = { nav = ns.navState, pw = ns.PlayerWorld, m2w = ns.MapToWorld, ride = ns.TravelRide, quests = ns.db.quests,
                 point = PIN_POINT, has = HAS_PIN, pins = ns.FeatureOn("pins") }
  local ok, err = pcall(function()
    ns.db.quests = {}  -- (no quest of its own leading anywhere)
    ns.MapToWorld = function(_, mx, my) return "1", mx * 2000, my * 1500 end
    local at = { 100, 100 }
    ns.PlayerWorld = function() return "1", at[1], at[2] end
    ns.TravelRide = function() return nil end
    local function pin()
      HAS_PIN = true
      ns.PinPlace(MAP, 400, 300, "Shop")
      if not (ns.navState and ns.navState.pinned) then error("the line didn't take the pin as its own") end
    end
    -- you remove the pin
    pin()
    runTickers(1)
    if not ns.navState then error("the line ended while its pin was still there") end
    HAS_PIN = false
    fire("USER_WAYPOINT_UPDATED")
    if ns.navState then error("removing the pin left the line") end
    -- ...also when the game doesn't say so (the ticker sees it)
    pin()
    HAS_PIN = false
    runTickers(1)
    if ns.navState then error("the line stayed with its pin gone (no event)") end
    -- you pin somewhere else
    pin()
    PIN_POINT = UiMapPoint.CreateFromCoordinates(MAP, 0.9, 0.9)
    fire("USER_WAYPOINT_UPDATED")
    if ns.navState then error("a pin somewhere else left the old line") end
    -- you get there (the pin still up)
    pin()
    at[1], at[2] = ns.navState.gx + 10, ns.navState.gy
    runTickers(1)
    if ns.navState then error("the line stayed after you got there") end
    at[1], at[2] = 100, 100
    -- map pins off: your own pin elsewhere isn't the line's, and removing it leaves the line
    ns.SetFeature("pins", false)
    HAS_PIN, PIN_POINT = true, UiMapPoint.CreateFromCoordinates(MAP, 0.9, 0.9)
    ns.PinPlace(MAP, 400, 300, "Shop")
    if not ns.navState or ns.navState.pinned then error("with map pins off the line took someone else's pin") end
    HAS_PIN = false
    fire("USER_WAYPOINT_UPDATED")
    if not ns.navState then error("removing a pin that isn't the line's ended it") end
    ns.SetFeature("pins", keep.pins)
    -- a flight first: standing at the flight master isn't the end of the way
    ns.TravelRide = function()
      return { at = { cont = 1, x = 500, y = 500 }, dest = { cont = 1, x = 1500, y = 1200 },
               leg = { ["do"] = "fly", from = "Flight master" }, text = "Fly" }
    end
    pin()
    at[1], at[2] = 500, 500
    runTickers(1)
    if not ns.navState then error("the line ended at the flight master on the way") end
    ns.NavigateStop()
  end)
  ns.navState, ns.PlayerWorld, ns.MapToWorld, ns.TravelRide, ns.db.quests = keep.nav, keep.pw, keep.m2w, keep.ride, keep.quests
  PIN_POINT, HAS_PIN = keep.point, keep.has
  ns.SetFeature("pins", keep.pins)
  ns.UpdateNavLine()
  if not ok then error(err, 0) end
end)

step("gathering views", function()
  local g = d.gather
  if not (g.leveling and g.skinning and g.fishing and g.assume) then error("gathering lists missing from the app's data") end
  ns.ShowTab("gathering")
  local page = ns.main.pages.gathering
  for _, v in ipairs({ "routes", "level", "unlocks", "skinning", "fishing" }) do
    ns.db.settings.gatherView = v
    ns.RefreshOpen()
  end
  -- fishing at your live skill: a low skill lands fewer fish
  if #g.fishing > 0 then
    local lo, hi = ns.FishingRows(1), ns.FishingRows(300)
    if #hi == 0 or (lo[1] and lo[1].land > hi[1].land) then error("fishing catch rate not by live skill") end
    ns.db.settings.gatherView = "fishing"
    ns.RefreshOpen()
    if shownRows(page.list) == 0 then error("fishing view empty with Fishing 1") end
  end
  -- skinning recoloured by live skill
  if #g.skinning > 0 then
    local rows = ns.SkinningRows(300)
    if #rows == 0 or not rows[1].mobs[1].color then error("skinning rows not built") end
    if #ns.SkinningRows(nil) ~= 0 then error("no Skinning: no rows") end
  end
  -- the next unlock says where it grows: the app's zone (most spots you can reach)
  local _, skills = ns.Professions()
  local u = ns.NextUnlocks(skills, 3)[1]
  if u and not u.best then error("unlock without a best zone") end
  if u and (u.best ~= g.families[u.name].best or u.bestN ~= g.families[u.name].best_n) then error("unlock's zone isn't the app's") end
  -- Plan for: your party's loops (the app's, sent where they differ from yours), else yours. Here
  -- Gerni picks herbs where there are too few to loop: the same loops as yours, not sent twice
  for _, z in pairs(g.zones) do
    if z.party then error("a party loop the same as yours was sent twice") end
  end
  local z1 = ns.RankZones(skills)[1]
  if z1 and z1.route then
    local zd, key = g.zones[z1.map], table.concat(z1.profs, "+")
    local mine = zd.routes[key]
    local theirs = {}
    for k, v in pairs(mine) do theirs[k] = v end
    theirs.gold_h = mine.gold_h * 2
    zd.party = { [key] = theirs }
    local function goldOf(party)
      for _, x in ipairs(ns.RankZones(skills, party)) do if x.map == z1.map then return x.route.gold_h end end
    end
    local solo, both = goldOf(false), goldOf(true)
    zd.party = nil
    if solo ~= ns.RouteAt(mine).gold_h or math.abs(both - 2 * solo) > 1e-6 then
      error("Plan for: the party's loop and yours mixed up: " .. tostring(solo) .. " / " .. tostring(both))
    end
  end
  -- gold an hour that follows your quests says so on hover, with the estimate
  local function eachRoute(fn) for _, z in pairs(g.zones) do for _, set in ipairs({ z.routes or {}, z.party or {} }) do
    for _, r in pairs(set) do fn(r) end end end end
  eachRoute(function(r) r.cal, r.cal_n, r.est = 0.5, 4, 2 * r.gold_h end)
  ns.db.settings.gatherView = "routes"
  ns.RefreshOpen()
  local tip1 = page.list.rows[1] and page.list.rows[1].shown and table.concat(page.list.rows[1].tip, "\n") or ""
  eachRoute(function(r) r.cal, r.cal_n, r.est = nil, nil, nil end)
  if not tip1:find("Your 4 [%a &]+ quests made 50%% of the estimate") then
    error("the route's hover doesn't say your quests adjusted it: " .. tip1)
  end
  -- route details in the tooltip
  ns.db.settings.gatherView = "routes"
  ns.RefreshOpen()
  if page.list.rows[1] and page.list.rows[1].shown then
    local tip = table.concat(page.list.rows[1].tip, "\n")
    if tip:find("Route:") and not tip:find("bring home") then error("route items missing from the tooltip") end
  end
end)

step("tooltip", function()
  local id
  for k in pairs(d.prices) do if type(k) == "number" then id = k break end end
  tooltipCallback(GameTooltip, { id = id })
  local text = table.concat(GameTooltip.lines or {}, "\n")
  if not text:find("WoW Gold Finder") then error("no tooltip lines for item " .. tostring(id)) end
  if text:find("reload") then error("the tooltip shouldn't ask for a /reload") end
  -- every item gets a line: one never listed says so, one listed long ago says when
  GameTooltip.lines = {}
  tooltipCallback(GameTooltip, { id = 424242 })
  text = table.concat(GameTooltip.lines or {}, "\n")
  if not text:find("WoW Gold Finder") or not text:find("Not sold on the AH") then error("a never-listed item's tooltip: " .. text) end
  d.iteminfo = d.iteminfo or {}
  d.iteminfo[424242] = "1700000000,12000,11000"
  GameTooltip.lines = {}
  tooltipCallback(GameTooltip, { id = 424242 })
  text = table.concat(GameTooltip.lines or {}, "\n")
  d.iteminfo[424242] = nil
  if not text:find("Last seen") or not text:find(ns.HouseName("home"), 1, true) then error("an item listed long ago: " .. text) end
end)

step("tooltip and item view: an item you craft shows its Crafting row (the tooltip: the tab's minimums)", function()
  local keepApp, keepProfs = ns.db.appSettings, ns.Professions
  ns.db.appSettings = nil                      -- the app's settings
  ns.Professions = function() return {}, {} end  -- the app's skills
  local function done() ns.db.appSettings, ns.Professions = keepApp, keepProfs end
  local function fail(msg) done() error(msg) end
  -- the app's item view (its line in the item index), the addon's item view and the Crafting row agree
  local same = 0
  for _, c in ipairs(d.crafting) do
    local row = ns.CraftFor(c.item)
    local raw = d.iteminfo and d.iteminfo[c.item]
    local cp, cx, cs, cc = (type(raw) == "string" and (ns.Split(raw, "|")[3] or "") or ""):match("^(.*),(~?)(%d*),(%d+)$")
    if row and cp then
      if cp ~= row.prof or tonumber(cc) ~= row.pu or tonumber(cs) ~= row.skill or (cx == "~") ~= (row.skx == true) then
        fail(string.format("%s: the app's item view says %s %s%s %s, the Crafting row %s %s %s", row.recipe, cp, cx, cs, cc,
          tostring(row.prof), ns.CraftSkillText(row), tostring(row.pu)))
      end
      local info = ns.ItemInfo(c.item)
      if info.craft[1] ~= row.prof or info.craft[2] ~= row.skill or info.craft[3] ~= row.pu or info.craft.est ~= (row.skx == true) then
        fail("the item view's craft line isn't the Crafting row: " .. row.recipe)
      end
      same = same + 1
    end
  end
  if same == 0 then fail("no crafted item in the app's item index") end
  -- the tooltip's craft line: the same row, shown by the Crafting tab's minimums (never the Plan's)
  local function tip(id)
    GameTooltip.lines = {}
    tooltipCallback(GameTooltip, { id = id })
    return table.concat(GameTooltip.lines or {}, "\n")
  end
  local function set(t) t.ts, t.use_known_recipes = time() + 1, false ns.db.appSettings = t end
  set({ crafting_min_profit = 0, crafting_min_roi = 0, plan_min_profit = 100000, plan_min_roi = 50 })
  local row
  for _, c in ipairs(d.crafting) do row = row or ns.CraftFor(c.item, true) end
  if not row then fail("no craft for the tooltip") end
  local text = tip(row.item)
  if not text:find("Craft (" .. row.recipe .. ")", 1, true) then fail("the craft line went with the Plan's minimums: " .. text) end
  -- (its materials and its expected profit per craft, D1: as the row's "N x, X each")
  if not text:find("costs " .. ns.Money(row.per) .. ", " .. ns.SignedMoney(ns.Each(row), true), 1, true) then
    fail("the craft line isn't its row: " .. text)
  end
  set({ crafting_min_profit = 100000, crafting_min_roi = 0, plan_min_profit = 0, plan_min_roi = 0 })
  if tip(row.item):find("Craft (", 1, true) then fail("a craft under the Crafting tab's minimums still in the tooltip") end
  done()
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
  act(page.list.rows[1])
  local after = 0
  for id in pairs(ns.db.quests) do after = after + 1 end
  if after ~= before + 1 then error("clicking a deal should start it as a quest") end
  for id, q in pairs(ns.db.quests) do if q.task.kind ~= "gather" then ns.Finish(id, true) end end
  -- the app's details: price source, return, "likely gone"; sorts by return; a filter
  local t1 = d.deals[first][1]
  if not (t1.src and t1.roi) then error("deal details missing (src, roi)") end
  for _, by in ipairs({ "roi", "rpd" }) do ns.db.settings.dealSort = by ns.RefreshOpen() end
  ns.db.settings.dealSort = "profit"
  local tg = { gone = 2 }
  local p0 = ns.StillListed(tg, d.snapshot)
  local p1 = ns.StillListed(tg, d.snapshot + 3600)
  if math.abs(p0 - 1) > 1e-9 or math.abs(p1 - math.exp(-2)) > 1e-9 then error("still-listed odds wrong") end
  ns.RefreshOpen()
  local tip = table.concat(page.list.rows[1].tip, "\n")
  if not tip:find("Priced from") then error("deal tooltip lacks the price source: " .. tip) end
  page.search:SetText("zzzz")
  page.search.scripts.OnTextChanged(page.search, true)
  if shownRows(page.list) ~= 0 then error("deal filter let rows through") end
  page.search.scripts.OnEscapePressed(page.search)
  -- buy from a vendor, post on the AH
  if not d.deals.vendor_buy then error("no vendor-buy list from the app") end
  ns.db.settings.dealView = "vendorbuy"
  ns.RefreshOpen()
  if #d.deals.vendor_buy > 0 then
    if shownRows(page.list) == 0 then error("vendor-buy view empty") end
    act(page.list.rows[1])
  end
  for _, v in ipairs({ "crates", "writs" }) do ns.db.settings.dealView = v ns.RefreshOpen() end
  ns.db.settings.dealView = "flips"
  -- Alt-click a deal row: its chart
  ns.RefreshOpen()
  ALT = true
  page.list.rows[1].scripts.OnClick(page.list.rows[1], "LeftButton")
  ALT = false
  if not _G.WoWGoldFinderChart or not _G.WoWGoldFinderChart.shown then error("Alt-click on a deal didn't open its chart") end
  _G.WoWGoldFinderChart:Hide()
  ns.db.settings.unproven = false
end)

-- the app's own numbers (tests/test_pipeline.py writes what its API gave as the 4th argument)
local API = arg[4] and dofile(arg[4])
step("one profit everywhere (D1): each Deals row shows the app's expected profit; the minimums judge it", function()
  if not API then return end
  local m = ns.Minimums("deals")
  if math.abs(m.gold - API.deal_mins.gold) > 0.5 or math.abs(m.roi - API.deal_mins.roi) > 1e-9 then
    error("the game's Deals minimums aren't the app's")
  end
  ns.ShowTab("deals")
  local page = ns.main.pages.deals
  local same, shown = 0, 0
  for _, view in ipairs({ "flips", "vendor", "cross", "disenchant" }) do
    for _, t in ipairs(d.deals[view] or {}) do
      local want = API.deals[t.id]
      -- the app's rows are the ones over your minimums; the rest it sends only for a lower minimum
      if (want ~= nil) == ns.DealUnder(t) then error(view .. " " .. t.id .. ": over the minimums in one, not the other") end
      if want then
        if ns.Expected(t) ~= want then error(string.format("%s %s: %s in game, %s in the app", view, t.id, ns.Expected(t), want)) end
        same = same + 1
      end
    end
    ns.db.settings.dealView, ns.db.settings.dealWhere, ns.db.settings.dealSort, ns.db.settings.unproven = view, "all", "profit", true
    ns.RefreshOpen()
    for _, row in ipairs(page.list.rows or {}) do
      local t = row.shown ~= false and row.data and row.data.share
      if t and API.deals[t.id] and not t.live then
        local text = row.right and (row.right.text or row.right)
        if text ~= ns.SignedMoney(API.deals[t.id]) then error(view .. " row " .. t.id .. " shows " .. tostring(text)) end
        shown = shown + 1
      end
    end
  end
  for _, r in ipairs(d.deals.vendor_buy or {}) do
    local want = API.vendor_buy[r.item .. ":" .. r.house]
    if (want ~= nil) == ns.DealUnder(r) then error("vendor buy " .. r.item .. ": over the minimums in one, not the other") end
    if want and ns.Expected(r) ~= want then error("vendor buy " .. r.item .. ": " .. ns.Expected(r) .. " in game, " .. want .. " in the app") end
  end
  if same == 0 or shown == 0 then error("no deal to compare with the app's: " .. same .. " " .. shown) end
  ns.db.settings.dealView, ns.db.settings.unproven = "flips", false
end)

step("the in-game Plan is the app's (D3): same tasks, units, profit, play time; the AH Buy list is its shopping", function()
  if not API then return end
  local e = API.plan
  local skills = {}  -- everyone in the party (the app's party Plan)
  for _, t in ipairs(d.tasks or {}) do for _, prof in ipairs(t.needs or {}) do skills[prof] = 300 end end
  local chosen, tot = ns.Plan(d.tasks, "gold", { budget = e.budget, skills = skills, gold = e.gold, roi = e.roi })
  local got = {}
  for i, t in ipairs(chosen) do got[i] = t.id end
  if table.concat(got, ",") ~= table.concat(e.ids, ",") then
    error("game plan " .. table.concat(got, ",") .. " / app plan " .. table.concat(e.ids, ","))
  end
  if #chosen == 0 then error("the app's Plan is empty: nothing to compare") end
  -- farming is never a Plan task (its creatures' numbers may be assumptions): you pick a creature on Farming
  for _, t in ipairs(d.tasks or {}) do if t.kind == "farm" then error("a farm task in the app's Plan: " .. t.id) end end
  for _, t in ipairs((ns.CurrentPlan(true) or {}).tasks or {}) do
    if t.kind == "farm" then error("a farm task in the in-game Plan: " .. t.id) end
  end
  for i, t in ipairs(chosen) do
    if t.units ~= e.units[i] or ns.Expected(t) ~= e.ev[i] then
      error(string.format("%s: %d units, %s in game; %d, %s in the app", t.id, t.units, ns.Expected(t), e.units[i], e.ev[i]))
    end
  end
  if tot.profit ~= e.expected or tot.promised ~= e.all_sells or tot.cost ~= e.cost or math.abs(tot.play - e.play) > 1e-6 then
    error(string.format("totals: %s %s %s %s in game, %s %s %s %s in the app", tot.profit, tot.promised, tot.cost, tot.play,
      e.expected, e.all_sells, e.cost, e.play))
  end
  -- what it buys, merged per house and item, is the AH panel's Buy list and the tooltip's "Your plan"
  local n = 0
  for _, s in ipairs(ns.PlanShopping(chosen)) do n = n + s.qty end
  local want = 0
  for _, t in ipairs(chosen) do for _, st in ipairs(t.steps) do if st["do"] == "buy" then want = want + (st.qty or 0) end end end
  if n ~= want then error("shopping list " .. n .. " of " .. want) end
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
  -- a row opens the item view: the chart window (M9), with what it costs now
  page.list.rows[1].scripts.OnClick(page.list.rows[1], "LeftButton")
  local cf = _G.WoWGoldFinderChart
  if not cf or not cf.shown then error("a Market row didn't open the item view (the chart window)") end
  local hl = cf.hdr and cf.hdr[1] and cf.hdr[1].text or ""
  if not hl:find(ns.HouseName("home"), 1, true) or not (hl:find("cheapest") or hl:find("listed")) then
    error("the item view has no line for your house: " .. tostring(hl))
  end
  if not ns.ChartMoreLines or #ns.ChartMoreLines() < 2 then error("no 'More numbers' in the item view") end
  cf:Hide()
  page.search:SetText("")
  -- watchlist: star, unstar, star another; the app gets the changes
  ns.ToggleWatch("2589")
  if not ns.Watched("2589") then error("star didn't stick") end
  ns.ToggleWatch("2589")
  if ns.Watched("2589") then error("unstar didn't stick") end
  ns.ToggleWatch("2770")
  ns.db.settings.marketChip = "watch"
  ns.RefreshOpen()
  -- money typed in game
  for text, want in pairs({ ["1g 20s"] = 12000, ["45s"] = 4500, ["3c"] = 3, ["1.5"] = 15000, ["2g5c"] = 20005, ["x"] = false, [""] = false }) do
    if ns.ParseMoney(text) ~= (want or nil) then error("ParseMoney " .. text .. " -> " .. tostring(ns.ParseMoney(text))) end
  end
  -- alerts: checked against what's listed, at the house each one is for
  local keepAlerts = d.market.alerts
  d.market.alerts = { { id = "a1", key = "2770", house = "home", kind = "below", value = 99999999, name = "Copper Ore" },
                      { id = "a2", key = "2589", house = "home", kind = "above", value = 99999999, name = "Linen Cloth" },
                      { id = "a3", key = "2589", house = "home", kind = "above", value = 1, name = "Linen Cloth" },
                      { id = "a4", key = "2770", house = "home", kind = "buy_signal", value = 0, name = "Copper Ore", hit = true } }
  local hit = ns.AlertState(d.market.alerts[1])
  local miss = ns.AlertState(d.market.alerts[2])
  if ns.Price(2770) and (hit ~= true or miss ~= false) then error("alert states wrong") end
  local p2589 = ns.Price(2589)
  if p2589 and p2589.mv and p2589.mv >= 1 and ns.AlertState(d.market.alerts[3]) ~= true then
    error("'above' alerts compare the market value (like the app)")
  end
  if ns.Price(2770) and ns.Price(2770).qty == nil then error("listed quantity missing from the app's prices") end
  ns.db.settings.marketChip = "alerts"
  ns.RefreshOpen()
  local before = #printed
  ns.Fire("WGF_SCANNED")
  if ns.Price(2770) and not table.concat(printed, "\n", before + 1):find("Alert:") then error("triggered alert not announced") end
  -- set one in game from an item's detail, remove one; both go to the app at the next reload
  ns.db.settings.marketChip = "signals"
  ns.RefreshOpen()
  page.search:SetText("Copper")
  ns.RefreshOpen()
  page.list.rows[1].scripts.OnClick(page.list.rows[1], "LeftButton")
  local f = _G.WoWGoldFinderChart
  f.alert.scripts.OnClick(f.alert)
  if not f.editor.shown then error("the alert editor didn't open in the item view") end
  if f.sections.shown ~= false then error("the alert editor should cover the bottom of the item view") end
  f.editor.kind.buttons[2].scripts.OnClick(f.editor.kind.buttons[2])   -- market value over
  f.editor.value:SetText("2g 50s")
  f.editor.save.scripts.OnClick(f.editor.save)
  local added = ns.db.alertOps[#ns.db.alertOps]
  if not (added.op == "add" and added.kind == "above" and added.value == 25000 and added.house == "home") then error("alert not saved for the app") end
  if not tostring(added.name):find("^Copper") then error("the alert should carry the item's name: " .. tostring(added.name)) end
  if f.editor.shown or f.sections.shown == false then error("saving should close the editor and show the item again") end
  local pending = 0
  for _, a in ipairs(ns.Alerts()) do if a.pending then pending = pending + 1 end end
  if pending ~= 1 then error("a new alert should show (pending) before the app has it") end
  f:Hide()
  page.search:SetText("")
  ns.db.settings.marketChip = "alerts"
  ns.db.settings.alertView = "mine"
  ns.RefreshOpen()
  local n0 = #ns.Alerts()
  page.list.rows[2].scripts.OnClick(page.list.rows[2], "RightButton")    -- remove Linen Cloth (a2)
  if #ns.Alerts() ~= n0 - 1 then error("right-click should remove an alert") end
  if ns.db.alertOps[#ns.db.alertOps].op ~= "remove" then error("removal not saved for the app") end
  -- the app's inbox: alerts that went off, told at login, marked read here
  d.market.events = { { id = 7, ts = NOW - 600, key = "2770", text = "Copper Ore: cheapest listing 9s", seen = 0 },
                      { id = 6, ts = NOW - 9000, key = "2589", text = "Linen Cloth: old news", seen = 1 } }
  ns.db.alertsToldFor = nil
  before = #printed
  ns.Fire("WGF_READY")
  local told = table.concat(printed, "\n", before + 1)
  if not told:find("cheapest listing 9s") or told:find("old news") then error("unread alerts not told at login: " .. told) end
  ns.db.settings.alertView = "fired"
  ns.RefreshOpen()
  if shownRows(page.list) ~= 2 or not page.markRead.shown then error("went-off list or mark-read missing") end
  page.markRead.scripts.OnClick(page.markRead)
  if #ns.UnreadAlerts() ~= 0 or not ns.db.alertSeenTs then error("mark read didn't stick") end
  ns.db.settings.alertView = "mine"
  d.market.alerts, d.market.events = keepAlerts, {}
  -- trends: pattern types with counts, the opportunity, track record, Blackwater, most listed, thin items
  if not (d.market.bw_rows and d.market.track) then error("Blackwater rows or track record missing") end
  local sg = { type = "dip", units = 12, cost = 30000, target = 4000, profit = 12000, verified = true }
  if not ns.SignalOpportunity(sg):find("Buy 12") then error("dip opportunity text") end
  if ns.SignalOpportunity({ type = "spike" }) then error("spikes have no opportunity") end
  d.market.track = { dip = { n = 10, hits = 7, median = 0.04 } }
  if not ns.TrackText("dip"):find("7 of 10") then error("track record text") end
  d.market.track.dip.tone = "buy"   -- buy patterns are judged on what real buyers paid
  if not ns.TrackText("dip"):find("resale to a buyer within a day %+4%.0%%") then error("buy track text: " .. ns.TrackText("dip")) end
  -- expected profit always comes with "if it all sells" when some of it might not sell
  if ns.IfAllSells({ profit = 1000, ev = 600 }) == "" or not ns.IfAllSells({ profit = 1000, ev = 600 }):find("if it all sells") then
    error("if it all sells missing")
  end
  if ns.IfAllSells({ profit = 1000, ev = 1000 }) ~= "" then error("if it all sells shown when it all sells") end
  -- the Plan's paper-trading record, per hourly plan
  if ns.PaperText(nil) ~= nil or ns.PaperText({ trades = 0, waiting = 0 }) ~= nil then error("empty paper record shown") end
  if not ns.PaperText({ trades = 0, waiting = 7 }):find("7 planned trades are waiting") then error("paper waiting text") end
  local pt = ns.PaperText({ trades = 20, plans = 4, days = 7, cost = 400000, expected = 40000, result = 36000,
    in_profit = 15, sold_share = 0.8, vs_expected = 0.9 })
  if not (pt:find("a plan spending 10") and pt:find("made %+") and pt:find("90%% of the") and pt:find("15 of 20 trades")) then
    error("paper text: " .. pt)
  end
  d.market.track.dip.median = nil   -- nobody bought: no move to report
  if ns.TrackText("dip") ~= "Track record here: worked 7 of 10 times (70%)." then error("track text without a move") end
  ns.db.settings.marketChip = "signals"
  ns.RefreshOpen()
  for _, t in ipairs(page.pattern.options) do
    ns.db.settings.signalType = t.value
    ns.RefreshOpen()
  end
  page.pattern.button.scripts.OnClick(page.pattern.button, "LeftButton")
  page.pattern.button.scripts.OnEnter(page.pattern.button)
  ns.db.settings.signalType = "all"
  for _, chip in ipairs({ "listed", "signals" }) do
    ns.db.settings.marketChip = chip
    for _, h in ipairs({ "blackwater", "home" }) do
      ns.db.settings.marketHouse = h
      ns.RefreshOpen()
    end
  end
  page.thin.scripts.OnClick(page.thin)
  if not ns.db.settings.marketThin then error("thin toggle") end
  page.thin.scripts.OnClick(page.thin)
  page.detailHover.scripts.OnEnter(page.detailHover)
  if d.market.profile and not d.market.profile.hours then error("time-of-day profile malformed") end
  -- once the time-of-day pattern is meaningful (3 days of real data did it): both ends, with percents
  local kept, hours = d.market.profile, {}
  for h = 1, 24 do hours[h] = (h - 12) * 3 end
  d.market.profile = { meaningful = true, hours = hours, items = 40 }
  ns.db.settings.marketChip = "signals"
  ns.RefreshOpen()
  GameTooltip.lines = {}
  local ok, e = pcall(page.detailHover.scripts.OnEnter, page.detailHover)
  d.market.profile = kept
  if not ok then error("hovering the time-of-day line: " .. tostring(e)) end
  local said = table.concat(GameTooltip.lines or {}, "\n")
  if not said:find("Cheapest around 00:00 %(%-3%.3%%%), dearest around 23:00 %(%+3%.6%%%)") then
    error("time-of-day line: " .. said)
  end
end)

step("full scan: the quest board shows how far it got", function()
  local kept = ns.FullScanState
  ns.FullScanState = function() return "reading", 42 end
  ns.ShowTab("quests")
  local said = ns.main.pages.quests.status:GetText() or ""
  ns.FullScanState = kept
  if not said:find("42%%") then error("scan percent not shown: " .. said) end
end)

step("settings tab", function()
  ns.ShowTab("settings")
  local page = ns.main.pages.settings
  -- the General / Advanced buttons switch the page (5 Dec: Advanced lit up but General stayed)
  local function press(value)
    for _, b in ipairs(page.pageChoice.buttons) do
      if b.value == value then b.scripts.OnClick(b) return end
    end
    error("no " .. value .. " button")
  end
  press("advanced")
  if page.general:IsShown() or not page.advanced:IsShown() then error("Advanced didn't switch the settings page") end
  press("general")
  if not page.general:IsShown() or page.advanced:IsShown() then error("General didn't switch back") end
  local function control(label)
    for _, c in ipairs(page.controls) do
      local t = (c.caption and c.caption.text) or (c.label and c.label.text)
      if t == label then return c end
    end
    error("no setting called " .. label)
  end
  -- what only one tab uses moved to that tab (F4): none of it is left in Settings
  for _, gone in ipairs({ "Spend up to:", "Fixed amount (gold):", "Smallest profit worth it (gold):", "Smallest return (%):",
                          "Most crafts of one recipe:", "Nodes others take first (%):", "Your own materials:", "Recipes:",
                          "Kills an hour:" }) do
    if pcall(control, gone) then error("Settings still has " .. gone .. " (it belongs on its tab)") end
  end
  -- a tab's cycle, clicked until it shows v
  local function cycleTo(c, read, v)
    for _ = 1, 15 do
      if read() == v then return end
      c.button.scripts.OnClick(c.button, "LeftButton")
    end
    error("couldn't set " .. tostring(c.key or (c.caption and c.caption.text)) .. " to " .. tostring(v))
  end
  -- what the plan may spend: Spend on the Plan tab (Set amount shows a Gold box)
  ns.ShowTab("quests")
  local q = ns.main.pages.quests
  if not q.spend then error("no Spend on the Plan tab") end
  local budget = function() return ns.db.settings.budget or "all" end
  cycleTo(q.spend, budget, "all")
  if ns.Budget() ~= MONEY then error("budget all") end
  if q.gold:IsShown() then error("the Gold box shows without Set amount") end
  cycleTo(q.spend, budget, "keep")
  if ns.Budget() ~= math.floor(MONEY * 0.75) then error("budget keep") end
  cycleTo(q.spend, budget, "fixed")
  if not q.gold:IsShown() then error("Set amount didn't show the Gold box") end
  q.gold:SetText("5")
  q.gold.scripts.OnTextChanged(q.gold, true)
  if ns.Budget() ~= 50000 then error("budget fixed: " .. tostring(ns.Budget())) end
  cycleTo(q.spend, budget, "all")
  -- each tab's own minimums and competition: set on the tab, kept for the app, the others untouched
  local before = ns.AppSettings()
  local function tabSet(tab, field, key, v)
    ns.ShowTab(tab)
    local c = ns.main.pages[tab][field]
    if not c or c.key ~= key then error(tab .. " has no " .. key .. " control") end
    if not c:IsShown() then error(tab .. ": " .. key .. " is hidden") end
    cycleTo(c, function() return ns.AppSetting(key) end, v)
  end
  tabSet("crafting", "minProfit", "crafting_min_profit", 5)
  tabSet("crafting", "minRoi", "crafting_min_roi", 0.25)
  tabSet("crafting", "own", "own_value", "free")
  tabSet("deals", "minRoi", "deals_min_roi", 0.5)
  local s = ns.AppSettings()
  if s.crafting_min_profit ~= 5 or math.abs(s.crafting_min_roi - 0.25) > 1e-9 or s.own_value ~= "free" then error("crafting settings not changed") end
  if s.deals_min_roi ~= 0.5 or s.deals_min_profit ~= before.deals_min_profit then error("deals settings") end
  if s.plan_min_profit ~= before.plan_min_profit or s.plan_min_roi ~= before.plan_min_roi then error("the Plan's minimums changed with Crafting's") end
  if not ns.db.appSettings.ts then error("settings change has no time") end
  -- back as they were (the later steps use them); Gathering's two stay changed for the app's check
  tabSet("crafting", "minProfit", "crafting_min_profit", before.crafting_min_profit)
  tabSet("crafting", "minRoi", "crafting_min_roi", before.crafting_min_roi)
  tabSet("crafting", "own", "own_value", before.own_value or "market")
  tabSet("deals", "minRoi", "deals_min_roi", before.deals_min_roi)
  ns.db.settings.gatherView = "routes"
  tabSet("gathering", "competition", "gathering_competition", 0.25)
  -- the in-game Plan's gathering loops follow it at once, as the Gathering tab's do
  local loops = 0
  for _, t in ipairs(d.tasks or {}) do
    local map, profs = tostring(t.id):match("^route:(%d+):(.+)$")
    local z = map and d.gather.zones[tonumber(map)]
    if z and z.routes and z.routes[profs] then
      local at, want = ns.GatherTaskAt(t, false), math.floor(ns.RouteAt(z.routes[profs]).gold_h + 0.5)
      if at.ev ~= want or at.profit ~= want then error("the Plan's loop isn't at your Competition: " .. at.ev .. " vs " .. want) end
      if want <= (z.routes[profs].gold_h or 0) then error("less taken by others should leave more gold a loop") end
      loops = loops + 1
    end
  end
  if loops == 0 then error("no gathering loop among the Plan's tasks") end
  ns.db.settings.gatherView = "skinning"
  tabSet("gathering", "kills", "kill_rate", 60)
  ns.db.settings.gatherView = "routes"
  ns.ShowTab("settings")
  ns.RefreshOpen()
  for _, c in ipairs(page.controls) do
    if c.buttons then for _, b in ipairs(c.buttons) do b.scripts.OnClick(b) end end
  end
  ns.db.settings.tooltip, ns.db.settings.ahPanel, ns.db.settings.hideMinimap = true, true, nil
  ns.db.settings.chartKey, ns.db.settings.mobTooltip = nil, nil
  if ns.AppSettings().date_range ~= "7d" then error("date range choice not kept for the app") end
  -- the Advanced page: AH cut, auction length, the other faction's AH, your own dates
  local function pageButton(v) for _, b in ipairs(page.pageChoice.buttons) do if b.value == v then return b end end end
  local names = {}
  for _, b in ipairs(page.pageChoice.buttons) do names[#names + 1] = b.text end
  if table.concat(names, ",") ~= "General,In game,Advanced" then error("Settings pages: " .. table.concat(names, ",")) end
  if (page.pageChoice.caption.text or "") ~= "" then error("the Settings page switch shouldn't have a caption") end
  -- In game: switches, saved right away
  pageButton("ingame").scripts.OnClick(pageButton("ingame"))
  if not page.ingame.shown or page.general.shown then error("In game page didn't open") end
  local tip = control("Prices in item tooltips")
  if not (tip.button and tip.button.knob) then error("Price lines in tooltips should be a switch") end
  local was = ns.db.settings.tooltip
  tip.button.scripts.OnClick(tip.button)
  if ns.db.settings.tooltip == was or (tip.button.text ~= "On" and tip.button.text ~= "Off") then error("the tooltip switch") end
  tip.button.scripts.OnClick(tip.button)
  pageButton("advanced").scripts.OnClick(pageButton("advanced"))
  if not page.advanced.shown or page.general.shown then error("advanced page didn't open") end
  local cut = control("Your faction's AH cut (%):")
  cut:SetText("6")
  cut.scripts.OnEnterPressed(cut)
  if math.abs(ns.AppSettings().faction_cut - 0.06) > 1e-9 then error("faction cut not set") end
  -- keep collecting the other faction (a switch: off, then on again, so the app gets it)
  local other = control("Collect the other faction's AH:")
  if not (other.button and other.button.knob) then error("Collect the other faction's AH should be a switch") end
  other.button.scripts.OnClick(other.button)
  if ns.AppSettings().track_other_faction ~= false then error("the other-faction switch didn't turn it off") end
  other.button.scripts.OnClick(other.button)
  if ns.AppSettings().post_hours ~= 24 or ns.AppSettings().track_other_faction ~= true then error("advanced choices") end
  local d3 = ns.ParseDate("3 Dec", NOW)
  if not d3 or date("%d %m %H", d3) ~= "03 12 00" then error("ParseDate 3 Dec") end
  if date("%H:%M", ns.ParseDate("03/12 18:30", NOW)) ~= "18:30" then error("ParseDate with time") end
  if ns.ParseDate("banana") or ns.ParseDate("40/13") then error("ParseDate let rubbish through") end
  page.advanced.from:SetText("3 Dec")
  page.advanced.to:SetText("")
  page.advanced.useDates.scripts.OnClick(page.advanced.useDates)
  if ns.AppSettings().date_range ~= "custom" or ns.AppSettings().date_from ~= d3 then error("own dates not kept") end
  ns.RefreshOpen()
  pageButton("general").scripts.OnClick(pageButton("general"))
  local from = control("Prices from:")
  from.buttons[4].scripts.OnClick(from.buttons[4])  -- back to the last 7 days
  if (page.reload.text or "") ~= "Send to the app now" then error("Send to the app now: " .. tostring(page.reload.text)) end
  if ns.AppSettings().date_range ~= "7d" then error("date range not back to 7d") end
end)

step("update the app from the Settings tab", function()
  local page = ns.main.pages.settings
  if not d.update or not d.update.have then error("the app didn't send its version") end
  local keep = d.update
  ns.ShowTab("settings")
  if page.updateBtn.shown then error("update button shown with nothing newer out") end
  if not ns.VersionNewer("1.11.0", "1.9.9") or ns.VersionNewer("1.9.9", "1.11.0") or ns.VersionNewer("x", "1.0.0") then
    error("version compare")
  end
  -- data from before an update, read by the updated addon: it already is the "new" version
  d.update = { have = "1.0.0", can = true, latest = ns.version }
  ns.RefreshOpen()
  if page.updateBtn.shown or (ns.UpdateText() or ""):find("is out") then error("offered the version this addon already is") end
  d.update = { have = "1.0.0", can = true, latest = "99.1.0", notes = "New things." }
  ns.db.updateSaid, ns.db.updateOps = nil, nil
  local before = #printed
  ns.Fire("WGF_READY")
  ns.Fire("WGF_READY")
  local said = table.concat(printed, "\n", before + 1)
  if not said:find("99.1.0 is out") then error("an update wasn't announced in chat") end
  if select(2, said:gsub("is out", "")) ~= 1 then error("the update was announced more than once") end
  ns.RefreshOpen()
  if not page.updateBtn.shown then error("no update button when a newer version is out") end
  if not page.about:GetText():find("99.1.0") then error("Settings doesn't say which version is out") end
  page.updateBtn.scripts.OnEnter(page.updateBtn)
  local r0 = reloads
  page.updateBtn.scripts.OnClick(page.updateBtn)
  if not ns.db.updateOps or ns.db.updateOps.action ~= "install" then error("the click left no note for the app") end
  if reloads ~= r0 + 1 then error("the click didn't reload (the app only hears about it at a reload)") end
  ns.RefreshOpen()
  if page.updateBtn.shown then error("update button still shown after asking") end
  if not page.about:GetText():find("Update asked for") then error("doesn't say the update was asked for") end
  local asked = ns.db.updateOps
  -- a developer copy can't update itself: no button, and it says to use git
  ns.db.updateOps = nil
  d.update = { have = "1.0.0", can = false, latest = "99.1.0" }
  ns.RefreshOpen()
  if page.updateBtn.shown or not page.about:GetText():find("git") then error("developer copy offered an update") end
  -- after the update: a new addon file needs a WoW restart, and chat says so once
  d.update = { have = "1.1.0", can = true, done = { from = "1.0.0", to = "1.1.0", addon = "restart" } }
  before = #printed
  ns.Fire("WGF_READY")
  ns.Fire("WGF_READY")
  said = table.concat(printed, "\n", before + 1)
  if not said:find("Restart WoW") or select(2, said:gsub("Updated to", "")) ~= 1 then error("finished update not announced once") end
  d.update, ns.db.updateSaid = keep, nil
  ns.db.updateOps = asked  -- left in the saved file: the app must pick it up (test_pipeline)
  ns.RefreshOpen()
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
  ns.Char().combat = nil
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
  farmIt(page, page.list.rows[1])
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

step("enemies: encyclopedia, tooltip, moves, XP", function()
  local B = WoWGoldFinderBestiary
  if type(B) ~= "table" or not B.mobs then error("no Bestiary.lua from the app") end
  -- the XP formula matches the app's
  local want = { { 28, 28, 0, 185 }, { 30, 28, 0, 204 }, { 25, 28, 0, 134 }, { 28, 28, 1, 370 }, { 20, 28, 0, 0 }, { 33, 28, 0, 222 },
                 { 36, 38, 0, 195 }, { 39, 38, 0, 247 }, { 41, 38, 0, 270 }, { 55, 60, 0, 243 } }
  for _, w in ipairs(want) do
    local got = ns.KillXP(w[1], w[2], w[3])
    if got ~= w[4] then error(string.format("KillXP(%d, %d, %d) = %s, want %d", w[1], w[2], w[3], tostring(got), w[4])) end
  end
  -- your own faction's creatures and service NPCs are not prey; the other faction's and neutral
  -- creatures people really fight (the golem, 30 recorded kills) are
  local own, other = 2006, 2002  -- an Orgrimmar grunt, a Stormwind guard
  if d.faction == "alliance" then own, other = 2002, 2006 end
  if B.mobs[own] or B.mobs[2007] then error("your own faction's creatures or an innkeeper in the encyclopedia") end
  if not B.mobs[other] or not B.mobs[2001] then error("the other faction's guards or neutral creatures people fight are missing") end
  local thug = ns.Mob(2000)
  if not thug or thug.name ~= "Defias Thug" or thug.min ~= 9 or thug.max ~= 10 then error("Defias Thug not decoded") end
  local drops = ns.MobDrops(thug)
  if #drops == 0 or drops[1].chance <= 0 or drops[1].chance > 1 then error("drops not decoded") end
  local map, spots = ns.MobSpots(thug)
  if map ~= 1436 or #spots == 0 then error("spots not decoded") end
  PLAYER_LEVEL = 10
  local row = ns.MobRow(thug, 10, 0)
  if row.kills <= 0 or row.xp <= 0 or row.xpH ~= row.xp * row.kills then error("row at level 10 wrong") end
  -- rested: twice the XP an hour until the pool is spent; the time to level counts it once
  local rate, mins = ns.RestedRate(row.xpH, row.xpH / 2)
  if ns.RestedRate(row.xpH, 0) or rate ~= 2 * row.xpH or math.abs(mins - 30) > 1e-6 then error("rested should double kill XP for its pool") end
  if math.abs(ns.LevelTime(49897, 4580, 10941) - 45317 / 10941) > 1e-9 or ns.KillsToLevel(49897, 4580, 247) ~= 184
     or ns.KillsToLevel(1000, 900, 10) ~= 50 then
    error("time and kills to level: rested XP counts once, never more than half the way")
  end
  -- the tab: every filter and sort
  ns.ShowTab("bestiary")
  local page = ns.main.pages.bestiary
  for _, show in ipairs({ "near", "zone", "all" }) do
    ns.db.settings.mobShow = show
    for _, rank in ipairs({ "all", "normal", "elite", "rare" }) do
      ns.db.settings.mobRank = rank
      for _, by in ipairs({ "ease", "easexp", "gold", "xp", "level" }) do ns.db.settings.mobSort = by ns.RefreshOpen() end
    end
  end
  ns.db.settings.mobShow, ns.db.settings.mobRank, ns.db.settings.mobSort = "all", "all", "ease"
  ns.db.settings.mobQuery = "thug"
  ns.RefreshOpen()
  if shownRows(page.list) ~= 1 then error("search for 'thug' should find one creature, found " .. shownRows(page.list)) end
  ns.db.settings.mobQuery = nil
  ns.RefreshOpen()
  local rows = ns.MobRows(10, {})
  table.sort(rows, ns.MobSorter("ease", "gold"))
  for i = 2, #rows do
    if ns.EASE_ORDER[rows[i].easeLabel] < ns.EASE_ORDER[rows[i - 1].easeLabel] then error("ease sort out of order") end
  end
  -- detail: model, drops, track, farm
  page.list.rows[1].scripts.OnClick(page.list.rows[1])
  if not page.detailFrame.shown then error("creature detail didn't open") end
  ns.ShowCreature(2000)
  local f = page.detailFrame
  local pins = waypointsSet
  f.track.scripts.OnClick(f.track)
  if waypointsSet ~= pins + 1 then error("Track didn't set a map pin") end
  f.farm.scripts.OnClick(f.farm)
  if not ns.db.quests["farm:2000:1436"] then error("Farm it didn't start a quest") end
  f.farm.scripts.OnClick(f.farm)
  if ns.db.quests["farm:2000:1436"] then error("second click should stop farming it") end
  f.model.scripts.OnMouseDown(f.model)
  f.model.scripts.OnUpdate(f.model)
  f.model.scripts.OnMouseUp(f.model)
  f.model.scripts.OnMouseWheel(f.model, 1)
  -- the app's detail: every zone with spawns, drop counts (seen of kills), respawn, coin range
  local body = f.body.text or ""
  if not body:find("Lives in") then error("detail lacks where it lives: " .. body) end
  -- the money you looted (the app's test gave the thug 5 kills at 1s 20c), next to the coin range
  if not body:find("Money you looted: " .. ns.Money(120) .. " a kill (5 kills).", 1, true) then
    error("detail lacks your money a kill: " .. body) end
  local m2000 = ns.Mob(2000)
  if #ns.MobZones(m2000) == 0 then error("no zones decoded for 2000") end
  local drop1 = ns.MobDrops(m2000)[1]
  if drop1 and drop1.of == nil then error("drop counts not decoded") end
  f.back.scripts.OnClick(f.back)
  -- filters: type, has drops, rare elite / boss, level range, "as level"; sorts by value and name
  local types = ns.MobTypes()
  if #types == 0 then error("no creature types") end
  ns.db.settings.mobShow = "all"
  ns.db.settings.mobType = types[1]
  for _, r in ipairs(ns.MobRows(10, { type = types[1] })) do if r.m.type ~= types[1] then error("type filter") end end
  for _, r in ipairs(ns.MobRows(10, { drops = true })) do if (r.m.raw.drops or "") == "" then error("drops filter") end end
  for _, rank in ipairs({ "rareelite", "boss" }) do ns.db.settings.mobRank = rank ns.RefreshOpen() end
  ns.db.settings.mobRank, ns.db.settings.mobType = "all", nil
  page.type.button.scripts.OnClick(page.type.button, "LeftButton")
  if ns.db.settings.mobType ~= types[1] then error("type picker didn't step to the first type") end
  page.type.button.scripts.OnClick(page.type.button, "RightButton")
  if ns.db.settings.mobType ~= nil then error("type picker didn't step back to any") end
  page.drops.scripts.OnClick(page.drops)
  if not ns.db.settings.mobDrops then error("has-drops toggle") end
  page.drops.scripts.OnClick(page.drops)
  for _, by in ipairs({ "value", "name" }) do ns.db.settings.mobSort = by ns.RefreshOpen() end
  ns.db.settings.mobSort = "ease"
  page.lo:SetText("9") page.lo.scripts.OnTextChanged(page.lo, true)
  page.hi:SetText("9") page.hi.scripts.OnTextChanged(page.hi, true)
  for i = 1, shownRows(page.list) do
    local lt = page.list.rows[i].left.text or ""
    if not (page.list.rows[i].data.sub or ""):find("level 9") then error("level range let through " .. lt) end
  end
  page.lo.scripts.OnEscapePressed(page.lo)
  page.hi.scripts.OnEscapePressed(page.hi)
  page.asLevel:SetText("30") page.asLevel.scripts.OnTextChanged(page.asLevel, true)
  if ns.MobLevelNow() ~= 30 then error("as-level not used") end
  page.asLevel.scripts.OnEscapePressed(page.asLevel)
  if ns.MobLevelNow() ~= PLAYER_LEVEL then error("as-level not cleared") end
  -- enemy tooltip
  GameTooltip.lines = {}
  unitCallback(GameTooltip, { guid = "Creature-0-1-2-3-2000-0001" })
  local tip = table.concat(GameTooltip.lines, "\n")
  if not tip:find("Gold an hour") or not tip:find("XP") or not tip:find("/h") then error("enemy tooltip incomplete:\n" .. tip) end
  if not tip:find("For you = ") or not (tip:find("Easy") or tip:find("Fair") or tip:find("Hard")) then error("enemy tooltip has no ease (M12):\n" .. tip) end
  if not tip:find("Moves seen: none") then error("enemy tooltip should say no moves seen:\n" .. tip) end
  GameTooltip.lines = {}
  unitCallback(GameTooltip, { guid = "Player-1-00000002" })
  if #GameTooltip.lines > 0 then error("players got creature lines") end
  -- moves: casts seen on your target, each cast once
  TARGET_GUID = "Creature-0-1-2-3-2000-0002"
  fire("UNIT_SPELLCAST_SUCCEEDED", "target", "Cast-3-1", 133)
  fire("UNIT_SPELLCAST_SUCCEEDED", "target", "Cast-3-1", 133)
  fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-2", 133)
  fire("UNIT_SPELLCAST_SUCCEEDED", "party1", "Cast-3-3", 133)
  if not ns.db.mobSpells or not ns.db.mobSpells[2000] or ns.db.mobSpells[2000].Fireball ~= 1 then error("cast not recorded once") end
  local moves = ns.MobMoves(ns.Mob(2000))
  if not moves[1] or moves[1][1] ~= "Fireball" then error("recorded move not listed") end
  GameTooltip.lines = {}
  unitCallback(GameTooltip, { guid = "Creature-0-1-2-3-2000-0001" })
  if not table.concat(GameTooltip.lines, "\n"):find("Moves seen: Fireball") then error("the enemy tooltip doesn't list the moves seen") end
  -- XP: what a kill really gave (alone, not rested), against the formula
  IN_GROUP = false
  TARGET_LEVEL, TARGET_DEAD = 10, true
  fire("PLAYER_ENTERING_WORLD")
  local expect = ns.KillXP(10, 10, 0)
  PLAYER_XP = PLAYER_XP + expect
  fire("PLAYER_XP_UPDATE", "player")
  local me = ns.Char()
  if not me.xpCal or me.xpCal.kills ~= 1 or math.abs(me.xpCal.ratio - 1) > 1e-9 then error("XP kill not calibrated") end
  PLAYER_XP = PLAYER_XP + 50  -- a quest turn-in with the same dead target: not a second kill
  fire("PLAYER_XP_UPDATE", "player")
  if me.xpCal.kills ~= 1 then error("counted the same kill twice") end
  if not me.xp or me.xp.level ~= 10 or me.xp.xp ~= PLAYER_XP then error("XP state not saved for the app") end
  -- kill speed, XP and XP calibration are this character's own (D11): none at the account's level
  if ns.db.xp or ns.db.combat or ns.db.xpCal then error("XP or kill speed saved for the whole account") end
  if not me.combat or (me.combat.kills or 0) < 1 then error("the kill speed isn't this character's") end
  -- saved by an addon before 1.13 (the account's): they go to the character played last, once
  local mine = me.combat
  WoWGoldFinderDB.chars["Older-Alt"] = { name = "Older", seen = 1 }
  WoWGoldFinderDB.chars["Main-Last"] = { name = "Main", seen = NOW + 1 }
  WoWGoldFinderDB.combat, WoWGoldFinderDB.xpCal = { kills = 140, ratio = 1.5 }, { kills = 6, ratio = 0.98 }
  fire("ADDON_LOADED", "WoWGoldFinder")
  local main = ns.db.chars["Main-Last"]
  if ns.db.combat or ns.db.xpCal or not main.combat or main.combat.kills ~= 140 or main.xpCal.kills ~= 6
      or ns.db.chars["Older-Alt"].combat or me.combat ~= mine then
    error("the account's kill speed and XP calibration should go to the character played last")
  end
  ns.db.chars["Older-Alt"], ns.db.chars["Main-Last"] = nil, nil
  IN_GROUP, TARGET_GUID, TARGET_DEAD = true, nil, false
  -- the XP view in Farming
  ns.db.settings.farmGoal = "xp"
  ns.ShowTab("farming")
  local fp = ns.main.pages.farming
  if shownRows(fp.list) == 0 then error("XP view empty at level 10") end
  RESTED = 5000
  ns.RefreshOpen()
  farmIt(fp, fp.list.rows[1])
  local started
  for id, q in pairs(ns.db.quests) do if q.task.kind == "farm" then started = id end end
  if not started then error("XP view click didn't start a farming quest") end
  -- the quest walks the app's XP loop when it sent one
  local q = ns.db.quests[started].task
  local xr = (d.farming.xp_routes or {})[q.npc]
  if not xr then error("no XP loop from the app for " .. tostring(q.npc)) end
  if #q.waypoints ~= #xr.waypoints or q.waypoints[1][1] ~= xr.waypoints[1][1] then error("XP quest isn't on the app's loop") end
  ns.Finish(started, true)
  -- without one, the spawn spots go in walking order
  local w = ns.MobRoute({ npc = -1 }, 1, { { 0, 0 }, { 100, 0 }, { 10, 0 } })
  if w[2][1] ~= 10 or w[3][1] ~= 100 then error("spots not in walking order") end
  -- sorts
  for _, by in ipairs({ "xp", "kill", "kills", "gold" }) do
    ns.db.settings.farmXpSort = by
    ns.RefreshOpen()
    if shownRows(fp.list) == 0 then error("XP view empty sorted by " .. by) end
  end
  if not fp.xpSort.shown or fp.sort.shown then error("XP view shows the gold sorts") end
  local a, b = { xp = 10, kills = 50, gold = 1, xpH = 500 }, { xp = 30, kills = 20, gold = 9, xpH = 600 }
  if not ns.XP_SORTS.kills(a, b) or ns.XP_SORTS.kill(a, b) or ns.XP_SORTS.gold(a, b) or ns.XP_SORTS.xp(a, b) then error("XP sorts wrong") end
  ns.db.settings.farmXpSort = nil
  -- planning ahead
  ns.db.settings.farmLevel = "14"
  ns.RefreshOpen()
  if not (fp.head.text or ""):find("level 14") or not (fp.head.text or ""):find("planning ahead") then error("At level ignored: " .. tostring(fp.head.text)) end
  ns.db.settings.farmLevel = nil
  ns.RefreshOpen()
  if (fp.head.text or ""):find("planning ahead") then error("At level stuck") end
  RESTED = 0
  ns.db.settings.farmGoal = "gold"
  PLAYER_LEVEL = 34
end)

-- the encyclopedia's creatures with no display ID from the app (like WoW: Forever's own), lowest first
local function modelless()
  local out = {}
  for npc in pairs(WoWGoldFinderBestiary.mobs) do if #ns.MobDisplays(npc) == 0 then out[#out + 1] = npc end end
  table.sort(out)
  return out
end

step("creature models: by display ID or by creature, a spinner until it draws, a note if it never does", function()
  ns.ShowTab("bestiary")
  local page = ns.main.pages.bestiary
  local m = page.detailFrame.model
  -- the app's display IDs: creature 2000 has two (test_addon_round_trip gives it them)
  local ids = ns.MobDisplays(2000)
  if #ids ~= 2 or ids[1] ~= 4500 or ids[2] ~= 4501 then error("display IDs not decoded: " .. table.concat(ids, ",")) end
  local bare = modelless()
  if #bare < 2 then error("need two creatures without a display ID to check") end
  if m.spinner.fallback or m.spinner.template ~= "LoadingSpinnerTemplate" then error("the game's LoadingSpinnerTemplate isn't used") end
  local function open(npc)
    if page.detailFrame.shown ~= false then page.detailFrame.back.scripts.OnClick(page.detailFrame.back) end
    m.scripts.OnHide(m)  -- (opened afresh, as after Back: the game hides the model with its page)
    for k in pairs(modelCalls) do modelCalls[k] = nil end
    for k in pairs(askedLinks) do askedLinks[k] = nil end
    ns.ShowCreature(npc)
  end
  local function tick(s) m.scripts.OnUpdate(m, s) end
  local function calls() return table.concat(modelCalls, " ") end
  local function loading() return m.state == "loading" and m.spinner.shown ~= false and m.note.shown == false end
  -- 1. a creature with a display ID: SetDisplayInfo (not SetCreature), the spinner until it draws
  open(2000)
  if calls() ~= "display:4500" then error("a creature with a display ID should load by it: " .. calls()) end
  if not loading() then error("no spinner while the model loads") end
  tick(0.5)
  if not loading() then error("the spinner went before the model drew") end
  m._file = 123456
  m.scripts.OnModelLoaded(m)
  if m.state ~= "shown" or m.spinner.shown ~= false or m.note.shown ~= false then error("the spinner stayed after the model drew") end
  ns.RefreshOpen()  -- a refresh keeps it as it is
  tick(1)
  if calls() ~= "display:4500" or m.state ~= "shown" then error("a refresh reloaded the model: " .. calls()) end
  -- 2. a model the game has ready: drawn at once, no spinner
  MODEL_FILES[4500] = 123456
  open(2000)
  if m.state ~= "shown" or m.spinner.shown ~= false then error("a model that drew at once still shows the spinner") end
  MODEL_FILES[4500] = nil
  -- 3. display IDs that don't draw: the next one, then the creature itself after asking the game,
  -- then after the wait the note (and nothing more is tried)
  open(2000)
  tick(1.6)
  if calls() ~= "display:4500 display:4501" then error("the next display ID wasn't tried: " .. calls()) end
  if #askedLinks ~= 0 then error("asked the game about a creature that has display IDs") end
  tick(1.6)
  if calls() ~= "display:4500 display:4501 creature:2000" then error("no SetCreature after the display IDs: " .. calls()) end
  if askedLinks[1] ~= "unit:Creature-0-0-0-0-2000-0000000000" then error("the game wasn't asked about it: " .. tostring(askedLinks[1])) end
  tick(1.6)
  if not loading() then error("gave up before " .. ns.MODEL_WAIT .. " s") end
  tick(0.3)
  if m.state ~= "none" or m.spinner.shown ~= false or m.note.shown == false then error("no note after the wait") end
  if plainText(m.note.text) ~= "No model for this creature." then error("the note: " .. tostring(m.note.text)) end
  local n = #modelCalls
  tick(2)
  if #modelCalls ~= n then error("kept trying after giving up") end
  m._file = 99  -- a model that turns up after all replaces the note
  m.scripts.OnModelLoaded(m)
  if m.state ~= "shown" or m.note.shown ~= false then error("a late model didn't replace the note") end
  -- 4. no display ID: the game is asked about it first, then SetCreature every half second until it draws
  open(bare[1])
  if askedLinks[1] ~= "unit:Creature-0-0-0-0-" .. bare[1] .. "-0000000000" then error("the game wasn't asked about creature " .. bare[1]) end
  if calls() ~= "creature:" .. bare[1] then error("no SetCreature for a creature with no display ID: " .. calls()) end
  if not loading() then error("no spinner while the creature loads") end
  tick(0.6)
  tick(0.6)
  if #modelCalls ~= 3 then error("SetCreature wasn't tried again: " .. calls()) end
  CACHED_CREATURES[bare[1]] = 4242  -- the game knows it now
  tick(0.6)
  if m.state ~= "shown" or m.spinner.shown ~= false then error("the model drew but the box still waits") end
  CACHED_CREATURES[bare[1]] = nil
  open(bare[1])  -- ...or the note when it never draws
  for _ = 1, 11 do tick(0.5) end
  if m.state ~= "none" or m.note.shown == false or m.spinner.shown ~= false then error("no note for a creature that never drew") end
  -- 4b. a WoW: Forever creature named after a classic one (the Harvest Golem here: test_addon_round_trip
  -- gives it look-alike 7700): its own model first, the classic one only when nothing drew by the wait
  local golem = 2001
  local own, alike = ns.MobDisplays(golem)
  if #own ~= 0 or alike ~= 7700 then error("look-alike not decoded: " .. table.concat(own, ",") .. " ~" .. tostring(alike)) end
  if golem == bare[1] or golem == bare[2] then error("the look-alike creature is one the checks above need without one") end
  local function hover()
    GameTooltip.lines = {}
    m.scripts.OnEnter(m)
    return table.concat(GameTooltip.lines, "\n")
  end
  open(golem)  -- the game draws it (a creature it knows): never the classic model
  if calls() ~= "creature:" .. golem then error("a look-alike tried before the creature itself: " .. calls()) end
  CACHED_CREATURES[golem] = 4343
  tick(0.6)
  CACHED_CREATURES[golem] = nil
  for _ = 1, 12 do tick(0.5) end
  if m.state ~= "shown" or calls():find("display:7700") then error("the classic model replaced the creature's own: " .. calls()) end
  if hover():find("classic") then error("the hover says classic for the creature's own model") end
  open(golem)  -- nothing of its own draws: SetCreature until the wait, then the classic model
  for _ = 1, 9 do tick(0.5) end
  if calls():find("display:") or not loading() then error("the classic model came before the wait: " .. calls()) end
  tick(0.6)
  local want = { "creature:" .. golem }
  for _ = 1, 9 do want[#want + 1] = "creature:" .. golem end
  want[#want + 1] = "display:7700"
  if calls() ~= table.concat(want, " ") then error("not creature, its retries, then the classic model: " .. calls()) end
  if not loading() then error("no spinner while the classic model loads") end
  m._file = 5555
  m.scripts.OnModelLoaded(m)
  if m.state ~= "shown" or m.note.shown ~= false then error("the classic model didn't show") end
  if not hover():find("Model of the classic Harvest Golem.", 1, true) then error("the hover doesn't say it's the classic model: " .. hover()) end
  open(golem)  -- ...and when that doesn't draw either, the note
  for _ = 1, 10 do tick(0.5) end
  if calls():sub(-12) ~= "display:7700" or not loading() then error("the classic model wasn't tried: " .. calls()) end
  tick(1.6)
  if m.state ~= "none" or m.note.shown == false then error("no note when the classic model didn't draw either") end
  if hover():find("classic") then error("the hover says classic with no model shown") end
  local n = #modelCalls
  tick(2)
  if #modelCalls ~= n then error("kept trying after the classic model") end
  -- its own model noted in game (a look-alike doesn't stop that) comes first of all
  TARGET_GUID, UNIT_DISPLAYS.target = "Creature-0-1-2-3-" .. golem .. "-0008", 6300
  fire("PLAYER_TARGET_CHANGED")
  TARGET_GUID, UNIT_DISPLAYS.target = nil, nil
  if not ns.db.mobModels or ns.db.mobModels[golem] ~= 6300 then error("a look-alike creature's own model wasn't noted") end
  open(golem)
  for _ = 1, 4 do tick(0.5) end
  if not calls():find("^display:6300 creature:" .. golem .. " ") then error("not the noted model, then the creature: " .. calls()) end
  for _ = 1, 8 do tick(0.5) end
  if calls():sub(-12) ~= "display:7700" then error("the classic model wasn't last: " .. calls()) end
  ns.db.mobModels[golem] = nil
  -- 5. a client without the game's spinner: a turning icon instead
  NO_SPINNER_TEMPLATE = true
  local m2 = ns.CreatureModel(UIParent)
  NO_SPINNER_TEMPLATE = false
  if not m2.spinner.fallback then error("no fallback spinner") end
  ns.ShowCreatureModel(m2, bare[1])
  if m2.spinner.shown == false then error("the fallback spinner isn't shown while it loads") end
  local turned = 0
  m2.spinner.tex.SetRotation = function(_, a) turned = a end
  m2.spinner.scripts.OnUpdate(m2.spinner, 0.25)
  if turned == 0 then error("the fallback spinner doesn't turn") end
  m2:Hide()
  -- 6. models noted in game: your target's or mouseover's, only for creatures with none, never players
  local facts = {}
  for k, v in pairs(ns.db.mobFacts or {}) do facts[k] = v end
  ns.db.mobModels = nil
  UNIT_DISPLAYS.target, UNIT_DISPLAYS.mouseover = 6100, 6101
  TARGET_GUID = "Creature-0-1-2-3-2000-0004"
  fire("PLAYER_TARGET_CHANGED")
  TARGET_GUID = "Player-1-00000002"
  fire("PLAYER_TARGET_CHANGED")
  if ns.db.mobModels and next(ns.db.mobModels) then error("noted a model the app has, or a player's") end
  -- a value the game hides just now (in combat, instances) isn't kept, and is tried again later
  local SECRET, keepSecret = 9999, issecretvalue  -- (a hidden number still says "number" to type())
  issecretvalue = function(v) return v == SECRET end
  UNIT_DISPLAYS.mouseover = SECRET
  MOUSEOVER_GUID = "Creature-0-1-2-3-" .. bare[2] .. "-0005"
  fire("UPDATE_MOUSEOVER_UNIT")
  issecretvalue = keepSecret
  if ns.db.mobModels and ns.db.mobModels[bare[2]] then error("kept a display ID the game hides") end
  UNIT_DISPLAYS.mouseover = 6101
  fire("UPDATE_MOUSEOVER_UNIT")
  if not ns.db.mobModels or ns.db.mobModels[bare[2]] ~= 6101 then error("your mouseover's model wasn't noted") end
  ns.db.mobModels[bare[2]] = nil  -- (the switch check below uses it)
  TARGET_GUID, MOUSEOVER_GUID = "Creature-0-1-2-3-" .. bare[1] .. "-0006", nil
  fire("PLAYER_TARGET_CHANGED")
  TARGET_GUID, UNIT_DISPLAYS.target, UNIT_DISPLAYS.mouseover = nil, nil, nil
  if ns.db.mobModels[bare[1]] ~= 6100 then error("your target's model wasn't noted") end
  if ns.MobDisplays(bare[1])[1] ~= 6100 then error("a noted model isn't used") end
  open(bare[1])
  if calls() ~= "display:6100" then error("a noted model should load by its display ID: " .. calls()) end
  -- (bare[1]'s stays: the app adds it to the encyclopedia, test_addon_round_trip checks)
  ns.db.mobFacts = facts
  page.detailFrame.back.scripts.OnClick(page.detailFrame.back)
end)

-- a tiny writer for the app's price series ("E2", wowgold/charts.py), for made-up charts: short
-- history, gaps, nothing in a timeframe's window
E2 = {}
do
  local all = {}
  for c = 33, 126 do
    if c ~= 34 and c ~= 91 and c ~= 92 and c ~= 93 then all[#all + 1] = string.char(c) end
  end
  local function uv(n)
    local s = all[46 + n % 45]
    n = math.floor(n / 45)
    while n > 0 do s = all[1 + n % 45] .. s n = math.floor(n / 45) end
    return s
  end
  local function sv(n) return uv(n >= 0 and 2 * n or -2 * n - 1) end
  local function col(vals, delta)
    local out, prev = {}, 0
    for _, v in ipairs(vals) do
      local x = delta and v - prev or v
      prev = v
      out[#out + 1] = x == 0 and (sv(0) .. uv(0)) or sv(x)
    end
    return table.concat(out)
  end
  local function runs(idx)
    local out, cur, n = {}, idx[1], 0
    for _, i in ipairs(idx) do
      if i == cur then n = n + 1 cur = cur + 1
      else out[#out + 1] = uv(n) out[#out + 1] = uv(i - cur) n, cur = 1, i + 1 end
    end
    out[#out + 1] = uv(n)
    return table.concat(out)
  end
  -- hourly points {{hour, value, cheapest, listed}} (sorted) -> the hourly series
  function E2.hourly(pts, endH)
    local idx, c, sp, q = {}, {}, {}, {}
    for i, p in ipairs(pts) do idx[i], c[i], sp[i], q[i] = p[1], p[2], p[2] - p[3], p[4] end
    return table.concat({ sv(idx[1] - endH), runs(idx), col(c, true), col(sp, true), col(q, true), "" }, " ")
  end
  -- days {{day, close, high, low, cheapest, listed, sold}} -> the daily series (open: the first close)
  function E2.daily(days, endD)
    local idx, c, h, l, m, q, v = {}, {}, {}, {}, {}, {}, {}
    for i, r in ipairs(days) do
      idx[i], c[i], h[i], l[i], m[i], q[i], v[i] = r[1], r[2], r[3] - r[2], r[2] - r[4], r[4] - r[5], r[6], r[7]
    end
    return table.concat({ sv(0), sv(idx[1] - endD), runs(idx), col(c, true), col(h), col(l), col(m), col(q, true), col(v) }, " ")
  end
end

-- candles worked out here, another way than Chart.lua (group the rows by slot first): open = the
-- close before, high = max, low = min, close = the last, volume = the sum
local function expected(rows, t, last)
  local groups, order = {}, {}
  for _, r in ipairs(rows) do
    local s = math.floor((r.i - t.off) / t.k)
    if not groups[s] then groups[s] = {} order[#order + 1] = s end
    table.insert(groups[s], r)
  end
  local out, prevClose = {}, nil
  for _, s in ipairs(order) do
    local priced, v = {}, 0
    for _, r in ipairs(groups[s]) do
      if r.c then priced[#priced + 1] = r end
      v = v + r.v
    end
    local o = prevClose or (priced[1] and priced[1].o)
    local candle
    if #priced > 0 then
      local h, l = o, o
      for _, r in ipairs(priced) do h, l = math.max(h, r.h), math.min(l, r.l) end
      prevClose = priced[#priced].c
      candle = { s = s, o = o, h = h, l = l, c = prevClose, v = v }
    elseif o then
      candle = { s = s, o = o, h = o, l = o, c = o, v = v }
    end
    if candle and s > last - t.n and s <= last then out[#out + 1] = candle end
  end
  return out
end

step("item view: timeframes, candles, hover", function()
  local C = d.charts
  if not C or not C.items or not next(C.items) then error("no charts from the app") end
  if C.fmt ~= 2 or not C.eh or not C.ed then error("the charts should come with their series (fmt 2, eh, ed)") end
  local book = ns.DecodeBook("5e.rc,5f.fm")
  if #book ~= 2 or book[1][1] ~= 194 or book[1][2] ~= 984 then error("listings decoded wrong") end
  local sma = ns.SMA({ { c = 1 }, { c = 2 }, { c = 3 } }, 2)
  if sma[1] ~= nil or sma[2] ~= 1.5 or sma[3] ~= 2.5 then error("moving average wrong") end
  local lo, hi = ns.HourExtremes({ 5, -20, 3, [24] = 40 })
  if lo ~= 1 or hi ~= 23 then error("hour extremes wrong") end
  -- an item with a lot of hourly history at your house
  local key, e, most = nil, nil, 0
  for k, raw in pairs(C.items) do
    if type(raw) ~= "string" then error("charts should come packed, one string an item") end
    local x = ns.ChartEntry(k)
    local hr = ns.ChartRows(x, "home")
    if #hr > most then key, e, most = k, x, #hr end
  end
  if most < 48 then error("no item with two days of hourly prices to check (" .. most .. ")") end
  local hr, dr = ns.ChartRows(e, "home")
  if #dr == 0 then error("no daily rows at your house") end
  ns.db.settings.chartTF = nil
  ns.OpenChart(key)
  local cf = _G.WoWGoldFinderChart
  if not cf or not cf.shown then error("chart window not shown") end
  if not cf.tfAuto or cf.tfKey ~= ns.ChartAuto(e) then error("Auto should pick the timeframe (" .. tostring(cf.tfKey) .. ")") end
  if not (cf.hdr[1].text or ""):find("cheapest") and not (cf.hdr[1].text or ""):find("last listed") then
    error("the header line for your house: " .. tostring(cf.hdr[1].text))
  end
  for i = 1, 3 do if plainText(cf.hdr[i].text or "") == "" then error("a house line is empty") end end
  local sources = {}
  for _, t in ipairs(ns.TIMEFRAMES) do
    for _, b in ipairs(cf.tf.buttons) do if b.value == t.key then b.scripts.OnClick(b) end end
    if cf.tfKey ~= t.key then error(t.key .. ": clicking its button didn't show it (" .. tostring(cf.tfKey) .. ")") end
    if ns.db.settings.chartTF ~= t.key then error(t.key .. ": the pick isn't remembered") end
    local rows = t.base == "h" and hr or dr
    local last = math.floor(((t.base == "h" and C.eh or C.ed) - t.off) / t.k)
    local want = expected(rows, t, last)
    local drawn = {}
    for _, sl in ipairs(cf.canvas.slots or {}) do if sl.b then drawn[#drawn + 1] = sl.b end end
    if #drawn ~= #want then error(string.format("%s: %d candles drawn, %d expected", t.key, #drawn, #want)) end
    if #drawn == 0 or #drawn > t.n then error(t.key .. ": " .. #drawn .. " candles (at most " .. t.n .. ")") end
    for i, w in ipairs(want) do
      local g = drawn[i]
      if g.s ~= w.s or g.o ~= w.o or g.h ~= w.h or g.l ~= w.l or g.c ~= w.c or g.v ~= w.v then
        error(string.format("%s candle %d: got %s %s/%s/%s/%s sold %s, expected %s %s/%s/%s/%s sold %s", t.key, i, g.s, g.o, g.h, g.l, g.c,
          g.v, w.s, w.o, w.h, w.l, w.c, w.v))
      end
    end
    -- the right source: hourly rows for 1h, 3h, 12h; daily rows for 1d, 3d, 1w
    local unit = t.base == "h" and 3600 or 86400
    for _, b in ipairs(drawn) do
      if b.t ~= (b.s * t.k + t.off) * unit then error(t.key .. ": a candle's time is off") end
    end
    sources[t.key] = #drawn
    -- the 1h candles are the hourly rows themselves
    if t.key == "1h" then
      local n = 0
      for _, r in ipairs(hr) do if r.i > C.eh - 72 and r.i <= C.eh and (r.c or r.v > 0) then n = n + 1 end end
      if n ~= #drawn then error(string.format("1h: %d candles for %d hours with prices", #drawn, n)) end
    end
    -- the volume bars line up with the candles: one slot each, at the candle's x
    -- hover: the candle under the mouse, with its time, open, high, low, close and volume
    local sl = cf.canvas.slots[#cf.canvas.slots]
    cf.canvas.IsMouseOver = function() return true end
    cf.canvas.GetEffectiveScale = function() return 1 end
    cf.canvas.GetLeft = function() return 100 - sl.x end
    cf.canvas.hoverIdx = nil
    GameTooltip.lines = {}
    cf.canvas.scripts.OnUpdate(cf.canvas)
    local tip = table.concat(GameTooltip.lines or {}, "\n")
    for _, want in ipairs({ "Open / close", "High / low", "Units sold" }) do
      if not tip:find(want, 1, true) then error(t.key .. ": the candle's hover has no '" .. want .. "': " .. tip) end
    end
    if not (GameTooltip.text or ""):find("%d") then error(t.key .. ": the hover has no time: " .. tostring(GameTooltip.text)) end
    cf.canvas.scripts.OnLeave(cf.canvas)
  end
  -- the pick is remembered for the next item too
  ns.db.settings.chartTF = "3h"
  ns.OpenChart(key)
  if cf.tfKey ~= "3h" or cf.tfAuto then error("the remembered timeframe wasn't used") end
  ns.db.settings.chartTF = nil
  -- Auto: the finest with 12 candles or more, a third of them moving or selling
  local auto = ns.ChartAuto(e)
  for _, t in ipairs(ns.TIMEFRAMES) do
    if t.key == auto then break end
    local bars = ns.ChartCandles(e, "home", t.key)
    local mv = 0
    for _, b in ipairs(bars) do if b.h ~= b.l or b.v > 0 then mv = mv + 1 end end
    if #bars >= 12 and mv * 3 >= #bars then error("Auto skipped " .. t.key .. " for " .. tostring(auto)) end
  end
  -- house toggles, lines, volume
  for i = 1, 3 do cf.houseButtons[i].scripts.OnClick(cf.houseButtons[i]) end
  for i = 1, 3 do cf.houseButtons[i].scripts.OnClick(cf.houseButtons[i]) end
  for _, b in ipairs(cf.lineButtons) do b.scripts.OnClick(b) end
  for _, b in ipairs(cf.vol.buttons) do b.scripts.OnClick(b) end
  -- F10: the arrow back, the title, the portrait, short lines (what it is, each house, how sure)
  if not cf.back or not cf.portrait or plainText(cf.title.text or "") == "" then error("the item view's top is missing") end
  if cf.back.action ~= "back" then error("Back should be the arrow button") end
  local top = {}
  for _, fs in ipairs(cf.top.lines) do if fs.shown ~= false then top[#top + 1] = plainText(fs.text or "") end end
  top = table.concat(top, "\n")
  for _, want in ipairs({ "Merchant pays", ns.HouseName("home"), ns.HouseName("blackwater") }) do
    if not top:find(want, 1, true) then error("the lines beside the portrait have no '" .. want .. "':\n" .. top) end
  end
  if e.home and (e.home.n or 0) > 0 and not (top:find("Proven", 1, true) or top:find("Unproven", 1, true) or top:find("Nobody bought", 1, true)) then
    error("no line on how sure the numbers are:\n" .. top)
  end
  GameTooltip:Hide()
  cf.portrait.scripts.OnEnter(cf.portrait)
  if not GameTooltip.shown then error("the portrait has no item tooltip") end
  GameTooltip.text = nil
  cf.hdr[1].hover.scripts.OnEnter(cf.hdr[1].hover)
  if plainText(GameTooltip.text or "") ~= ns.HouseName("home") then error("your house's line has no hover") end
  -- the sections: Listings (a header a house), Where to sell (a row a house), each row with a hover;
  -- a click opens its details
  local secs = {}
  for _, s in ipairs(cf.secs) do secs[s.key] = s.list end
  local function rowsOf(list)
    local out = {}
    for _, row in ipairs(list.rows) do if row.shown ~= false and row.data then out[#out + 1] = row end end
    return out
  end
  local headers = 0
  for _, row in ipairs(rowsOf(secs.book)) do if row.data.header then headers = headers + 1 end end
  if headers ~= 3 then error("Listings should have a header for each house: " .. headers) end
  if e.w and e.w.h and e.w.h[1] then
    local found = false
    for _, row in ipairs(rowsOf(secs.where)) do if plainText(row.left.text or "") == ns.HouseName("home") then found = true end end
    if not found then error("Where to sell has no row for your house") end
  end
  local listing
  for _, row in ipairs(rowsOf(secs.book)) do if not row.data.header and row.data.more then listing = row break end end
  if listing then
    GameTooltip.lines = {}
    listing.scripts.OnEnter(listing)
    if #(GameTooltip.lines or {}) == 0 then error("a listing row has no hover") end
    listing.scripts.OnClick(listing, "LeftButton")
    local dt = cf.sections.details
    if not dt or dt.shown == false or cf.sections.shown ~= false then error("a click on a listing should open its details") end
    dt.back.scripts.OnClick(dt.back)
    if cf.sections.shown == false then error("Back should bring the sections back") end
  end
  -- where it comes from: Linen Cloth drops from the fixture's creatures; a click opens the creature
  ns.OpenChart(ns.ChartKey(2589))
  local creature
  for _, row in ipairs(rowsOf(secs.src)) do if row.data.opens and row.data.icon == "farm" then creature = row break end end
  if not creature then error("Sources should list the creatures that drop Linen Cloth") end
  if not plainText(creature.right.text or ""):find("%%") then error("a creature row should show the drop chance") end
  creature.scripts.OnClick(creature, "LeftButton")
  local bp = ns.main and ns.main.pages.bestiary
  if cf.shown ~= false or not (bp and bp.detailFrame and bp.detailFrame.shown ~= false) then error("a click on a creature should open it in Enemies") end
  bp.detailFrame.back.scripts.OnClick(bp.detailFrame.back)
  -- a rare recipe drop only the 1.12 tables list (the fixture's pattern from Defias Thugs): a creature row
  -- with its rate as Drops in words it, the hover saying where that comes from
  ns.OpenChart(ns.ChartKey(900010))
  local rare
  for _, row in ipairs(rowsOf(secs.src)) do if plainText(row.left.text or "") == "Defias Thug" then rare = row end end
  if not rare or plainText(rare.right.text or "") ~= ns.ClassicText(30) then error("Sources should list the rare drop from Defias Thugs at " .. ns.ClassicText(30)) end
  GameTooltip.lines = {}
  rare.scripts.OnEnter(rare)
  if not plainText(table.concat(GameTooltip.lines or {}, "\n")):find(ns.RareRecipeBasis(30), 1, true) then
    error("the rare drop's hover should say where its rate comes from: " .. table.concat(GameTooltip.lines or {}, " / "))
  end
  -- Used in: the recipes it goes into, yours first. A row shows it all (what it makes, the profession,
  -- the skill and where to learn it) and how many a craft takes; hover: the other materials; click: the
  -- item it makes. A long list ends in "+N more" (a click shows them all); an enchant makes no item
  local function hoverOf(row)
    GameTooltip.lines, GameTooltip.text = {}, nil
    row.scripts.OnEnter(row)
    return plainText((GameTooltip.text or "") .. "\n" .. table.concat(GameTooltip.lines or {}, "\n"))
  end
  ns.OpenChart(ns.ChartKey(2840))
  local uses = ns.UsedIn(2840)
  if #uses == 0 then error("Copper Bar should be a material in the fixture's recipes") end
  local urows = rowsOf(secs.usedin)
  if #urows ~= math.min(#uses, 5) + (#uses > 5 and 1 or 0) then error("Used in shows " .. #urows .. " rows for " .. #uses .. " recipes") end
  local u1, left = urows[1], plainText(urows[1].left.text or "")
  if not (left:find(uses[1].name, 1, true) and left:find(uses[1].prof, 1, true) and left:find(uses[1].where, 1, true)
      and left:find(uses[1].skillText, 1, true)) then
    error("a Used in row should show the item made, the profession, the skill and where to learn it: " .. left)
  end
  if plainText(u1.right.text or "") ~= string.format("x%g", uses[1].qty) then error("a Used in row should show how many it takes: " .. plainText(u1.right.text or "")) end
  local utip = hoverOf(u1)
  if not utip:find("Learn it: ", 1, true) or (uses[1].others[1] and not utip:find("Also needs", 1, true)) then error("Used in hover: " .. utip) end
  u1.scripts.OnClick(u1, "LeftButton")
  if cf.itemID ~= uses[1].made or cf.shown == false then error("a click on a Used in row should open the item it makes") end
  local iv = d.itemview
  local keepUsed = iv.usedin
  iv.usedin = { p = { "Enchanting", "Tailoring" }, mine = { [2] = true }, shown = keepUsed.shown,
    w = { "Trainer: Someone, Stormwind City", "Learned with the profession" }, r = {} }
  iv.usedin.r[990101] = "|Enchant Bracer - Minor Health|1|~1|2||2589.1;10940.1|1"
  for i = 2, 8 do iv.usedin.r[990100 + i] = "2996||2|~" .. (i * 10) .. "|" .. (i % 2 + 1) .. "||2589." .. i .. ";2320.1|1" end
  ns.OpenChart(ns.ChartKey(2589))
  urows = rowsOf(secs.usedin)
  local more = urows[#urows]
  if #urows ~= 6 or not plainText(more.left.text or ""):find("+3 more", 1, true) then error("8 recipes: 5 rows and '+3 more', got " .. #urows) end
  if not plainText(urows[1].left.text or ""):find("Tailoring ~20", 1, true) then error("your professions first, by skill: " .. plainText(urows[1].left.text or "")) end
  more.scripts.OnClick(more, "LeftButton")
  urows = rowsOf(secs.usedin)
  if #urows ~= 8 then error("'+3 more' should show all 8, got " .. #urows) end
  local enchant = urows[8]
  if not plainText(enchant.left.text or ""):find("Enchant Bracer - Minor Health  Enchanting ~1", 1, true) or enchant.data.opens then
    error("an enchant's row: the recipe's name, no item to open: " .. plainText(enchant.left.text or ""))
  end
  local etip = hoverOf(enchant)
  if not etip:find("Also needs 1 " .. ns.AppItemName(10940), 1, true) then error("an enchant's hover should name its other materials: " .. etip) end
  ns.OpenChart(ns.ChartKey(2840))
  ns.OpenChart(ns.ChartKey(2589))
  if #rowsOf(secs.usedin) ~= 6 then error("another item shouldn't keep the list shown in full") end
  iv.usedin = keepUsed
  -- Drops in: a row a zone, its best chance and whether WoW: Forever's data verifies it; hover: the
  -- creatures there; click: the likeliest creature. Nodes open Gathering; a level-wide drop and a world
  -- drop are one row each
  local drops = ns.DropsIn(2589)
  local drows = rowsOf(secs.dropsin)
  if #drops == 0 or #drows ~= math.min(#drops, 5) + (#drops > 5 and 1 or 0) then error("Drops in shows " .. #drows .. " rows for " .. #drops) end
  local d1 = drows[1]
  if plainText(d1.right.text or "") ~= ns.ClassicText(drops[1].per10k) then error("a Drops in row should show its best chance") end
  if plainText(d1.badge.text or "") ~= (drops[1].verified and "verified" or "assumption") then error("a Drops in row's tag: verified or assumption") end
  local m1 = ns.Mob(drops[1].npc)
  if not hoverOf(d1):find(m1.name, 1, true) then error("a Drops in hover should name its creatures") end
  d1.scripts.OnClick(d1, "LeftButton")
  if cf.shown ~= false or not (bp.detailFrame and bp.detailFrame.shown ~= false) then error("a click on a Drops in row should open its creature") end
  bp.detailFrame.back.scripts.OnClick(bp.detailFrame.back)
  ns.OpenChart(ns.ChartKey(2770))
  local node
  for _, row in ipairs(rowsOf(secs.dropsin)) do if row.data.drop and row.data.drop.kind == "mining" then node = row break end end
  if not node or not plainText(node.left.text or ""):find("(mining)", 1, true) then error("Copper Ore should drop from the fixture's veins") end
  if not hoverOf(node):find("Copper Vein", 1, true) then error("a node row's hover should name the node") end
  node.scripts.OnClick(node, "LeftButton")
  if cf.shown ~= false or ns.main.pages.gathering.shown == false then error("a click on a node row should open Gathering") end
  local keepDi = iv.dropsin
  iv.dropsin = { lw = { [2589] = true }, rare = keepDi.rare, rows = keepDi.rows, tip = keepDi.tip }
  local lw = ns.DropsIn(2589)
  if #lw ~= 1 or lw[1].kind ~= "level" or not lw[1].name:find("^Drops level%-wide, level") then error("a level-wide drop should be one row: " .. tostring(lw[1] and lw[1].name)) end
  iv.dropsin = keepDi
  d.iteminfo[424242] = "|||20"
  local wd = ns.DropsIn(424242)
  if not wd[1] or wd[1].name ~= "World drop, level 20+" or wd[1].per10k then error("a world drop should be one row with no chance") end
  d.iteminfo[424242] = nil
  -- the item's own text under its facts (the game's tooltip lines; else a line of facts), its hover the
  -- item's tooltip; nothing while the game loads it, drawn when it has
  local function topLines()
    local out = {}
    for _, fs in ipairs(cf.top.lines) do if fs.shown ~= false then out[#out + 1] = plainText(fs.text or "") end end
    return table.concat(out, "\n")
  end
  ns.OpenChart(ns.ChartKey(2770))
  if not topLines():find('"Raw copper, mined from the earth."', 1, true) then error("the item view should show the game's flavor text:\n" .. topLines()) end
  local descFs
  for _, fs in ipairs(cf.top.lines) do if plainText(fs.text or ""):find("Raw copper", 1, true) then descFs = fs end end
  GameTooltip:Hide()
  descFs.hover.scripts.OnEnter(descFs.hover)
  if not GameTooltip.shown then error("the description's hover should be the item's tooltip") end
  local keepInfo = C_Item.GetItemInfo
  C_Item.GetItemInfo = function(id)
    if id == 2589 then return "Linen Cloth", nil, 1, 5, 0, "Trade Goods", "Cloth", 20, "", nil, 13 end
    return keepInfo(id)
  end
  ns.OpenChart(ns.ChartKey(2589))
  local fact = ns.FactLine(ns.ItemFactsFor(2589))
  if not fact or not topLines():find(fact, 1, true) then error("an item with no game text should show its fact line: " .. tostring(fact) .. "\n" .. topLines()) end
  C_Item.GetItemInfo = keepInfo
  UNCACHED[990004], TOOLTIP_TEXT[990004] = true, { { 45, "Equip: Increases your lockpicking skill slightly." } }
  ns.OpenChart("990004")
  if topLines():find("lockpicking", 1, true) then error("text before the game has loaded the item") end
  UNCACHED[990004] = nil
  fire("ITEM_DATA_LOAD_RESULT", 990004, true)
  if not topLines():find("Equip: Increases your lockpicking skill slightly.", 1, true) then error("the text wasn't drawn when the item loaded:\n" .. topLines()) end
  if not (ns.db.texts and ns.db.texts[990004] and ns.db.texts[990004][1][2]:find("lockpicking")) then error("a plain line read in game should be kept for the app") end
  -- a line the game hides just now is only shown: never kept for the app
  local SECRET, keepSecret = "Use: A hidden line.", issecretvalue
  issecretvalue = function(v) return v == SECRET end
  TOOLTIP_TEXT[990005] = { { 44, SECRET } }
  ns.OpenChart("990005")
  issecretvalue = keepSecret
  if not topLines():find(SECRET, 1, true) then error("a secret line should still be shown") end
  if ns.db.texts and ns.db.texts[990005] then error("a secret line was kept for the app") end
  TOOLTIP_TEXT[990004], TOOLTIP_TEXT[990005], ns.db.texts[990004] = nil, nil, nil
  ns.OpenChart(key)
  local withStats
  for k in pairs(C.items) do local x = ns.ChartEntry(k) if x.home and x.home.st then withStats = k end end
  if not withStats then error("no chart has the app's stats (median, RSI...)") end
  ns.OpenChart(withStats)
  if not table.concat(ns.ChartMoreLines(), "\n"):find("median") then error("the indicators (median...) are missing from More numbers") end
  local watched = ns.Watched(cf.key)
  cf.watch.scripts.OnClick(cf.watch)
  if ns.Watched(cf.key) == watched then error("watch button in the chart did nothing") end
  cf.watch.scripts.OnClick(cf.watch)
  cf.alert.scripts.OnClick(cf.alert)
  if not cf.editor.shown then error("the chart's alert button didn't open the alert editor") end
  cf.editor.cancel.scripts.OnClick(cf.editor.cancel)
  if cf.editor.shown or cf.sections.shown == false then error("Cancel should close the editor") end
  ns.ShowMarketItem(tonumber(key:match("^%d+")), key, true)
  if not cf.editor.shown then error("ShowMarketItem(..., true) didn't open the alert editor in the item view") end
  cf.editor.cancel.scripts.OnClick(cf.editor.cancel)

  -- made-up items: prices 40 days ago only (just the 3-day and weekly candles), a short history
  -- with gaps (a dotted line carries the last close over them), none at all (the card)
  local endH, endD = C.eh, C.ed
  C.items["990001"] = "!!!!!!!!!" .. string.rep("\t", 6) .. "\n\n" .. E2.daily({ { endD - 40, 5000, 5200, 4900, 4800, 30, 2 },
    { endD - 39, 5100, 5300, 5000, 4900, 28, 0 } }, endD)
  local old = ns.ChartEntry("990001")
  if not old then error("made-up chart didn't decode") end
  ns.db.settings.chartTF = "1h"
  ns.OpenChart("990001")
  local oldAuto = ns.ChartAuto(old)
  if (oldAuto ~= "3d" and oldAuto ~= "1w") or cf.tfKey ~= oldAuto or not cf.tfAuto then
    error("a picked timeframe with nothing in it should fall back to Auto (3d or 1w): " .. tostring(cf.tfKey))
  end
  for _, k in ipairs({ "1h", "3h", "12h", "1d" }) do
    if ns.ChartHas(old, k) then error(k .. " should be empty for prices 40 days ago") end
    for _, b in ipairs(cf.tf.buttons) do
      if b.value == k then
        GameTooltip.lines = {}
        b.scripts.OnEnter(b)
        local tip = table.concat(GameTooltip.lines or {}, "\n")
        if not tip:find("Not listed in the last") or not tip:find("last listed") then error(k .. ": a greyed timeframe should say when it was last listed: " .. tip) end
        b.scripts.OnClick(b)
        if cf.tfKey ~= oldAuto then error("a greyed timeframe can't be picked") end
      end
    end
  end
  if #ns.ChartCandles(old, "home", "3d") < 1 or #ns.ChartCandles(old, "home", "1w") < 1 then error("3d / 1w candles from 40 days ago missing") end
  ns.db.settings.chartTF = nil
  C.items["990002"] = "!!!!!!!!!" .. string.rep("\t", 6) .. E2.hourly({ { endH - 70, 1000, 990, 5 }, { endH - 60, 1100, 1000, 4 },
    { endH - 59, 1050, 1000, 4 }, { endH - 10, 900, 880, 2 } }, endH)
  local short = ns.ChartEntry("990002")
  ns.db.settings.chartTF = "1h"
  ns.OpenChart("990002")
  ns.db.settings.chartTF = nil
  if cf.tfKey ~= "1h" or #(cf.canvas.slots or {}) ~= 4 then error("a short history with gaps: 4 hourly candles, got " .. #(cf.canvas.slots or {})) end
  local c3 = cf.canvas.slots[3].b
  if c3.o ~= 1100 or c3.c ~= 1050 or c3.h ~= 1100 or c3.l ~= 1050 then error("open should be the close before") end
  if cf.canvas.slots[4].b.o ~= 1050 then error("after a gap, open is the last close") end
  if (cf.canvas.pools.tex.n or 0) < 12 then error("no dotted line over the gaps") end
  if #ns.ChartCandles(short, "home", "1d") ~= 0 then error("hourly rows alone make no daily candles") end
  ns.OpenChart("424242")
  if cf.tfKey then error("an item with no prices should say why, not show a chart") end
  if not (plainText(cf.cardLines[1].text or "")):find("Never listed") then error("it should say it was never listed: " .. tostring(cf.cardLines[1].text)) end
  if cf.tf.shown ~= false or cf.more.shown ~= false then error("no timeframes or chart buttons with nothing to chart") end
  d.iteminfo = d.iteminfo or {}
  d.iteminfo[424242] = "1700000000,12000,11000;;|Bob the Vendor,1500|Tailoring,75,2500|20|2589,550|The Quest;Another Quest|p"
  ns.OpenChart("424242")
  local note = plainText(table.concat(cf.note or {}, "\n"))
  if plainText(cf.cardLines[2].text or "") == "" then error("the reasons should be drawn") end
  if not note:find("Not listed at any auction house in the last 60 days", 1, true) or not note:find("Binds when picked up", 1, true) then
    error("the item view should say why there's no chart:\n" .. note)
  end
  local hl = plainText(cf.hdr[1].text or "")
  if not hl:find("last listed", 1, true) then error("your house's line should say when it was last listed: " .. hl) end
  local card = {}
  for _, row in ipairs(rowsOf(secs.src)) do card[#card + 1] = plainText((row.left.text or "") .. " = " .. (row.right.text or "")) end
  card = table.concat(card, "\n")
  for _, want in ipairs({ "Bob the Vendor = 15s", "Tailoring 75 = 25s", "World drop", "Item2589 = 5.5%", "The Quest", "Another Quest" }) do
    if not card:find(want, 1, true) then error("Sources has no '" .. want .. "':\n" .. card) end
  end
  d.iteminfo[424242] = nil
  C.items["990001"], C.items["990002"] = nil, nil
  -- a gear variant with no chart of its own opens its item's chart
  local base = key:match("^(%d+)")
  ns.OpenChart(base .. ":b999999")
  if not cf.chart then error("a variant without its own chart should open its item's chart") end
  -- Alt-click on an item opens its chart; a plain shift-click doesn't
  if not hooks.HandleModifiedItemClick then error("modified clicks not hooked") end
  cf:Hide()
  local id = tonumber(key:match("^(%d+)"))
  hooks.HandleModifiedItemClick("|cffffffff|Hitem:" .. id .. "::::::::|h[x]|h|r")
  if cf.shown then error("a click without Alt opened the chart") end
  ALT = true
  hooks.HandleModifiedItemClick("|cffffffff|Hitem:" .. id .. "::::::::|h[x]|h|r")
  ALT = false
  if not cf.shown then error("Alt-click didn't open the chart") end
  SlashCmdList.WOWGOLDFINDER("chart " .. id)
  -- fullscreen and back
  cf.full.scripts.OnClick(cf.full)
  if not cf.fullscreen or not ns.db.settings.chartFull then error("the item view didn't go fullscreen") end
  cf.full.scripts.OnClick(cf.full)
  if cf.fullscreen or ns.db.settings.chartFull then error("the item view didn't go back to the window") end
  -- the header says which days the prices are from, and whether they're live
  local r = d.range
  if not r or not r.to then error("no data range from the app") end
  if not ns.RangeText(r.newest + 600):find("prices") or ns.RangeText(r.newest + 600):find("not live") then error("fresh data should not say 'not live'") end
  if not ns.RangeText(r.newest + 5 * 86400):find("not live") then error("old data must say 'not live'") end
  if #ns.RangeLines(r.newest) < 3 then error("range tooltip too short") end
  -- the shared prices' newest hour shows on hover (E3), and not when they're off
  local was = r.shared
  r.shared = r.newest
  local said = false
  for _, l in ipairs(ns.RangeLines(r.newest)) do said = said or (l:find("^Shared prices: last hour %d%d:%d%d$") ~= nil) end
  if not said then error("the range tooltip should say the shared prices' last hour") end
  r.shared = nil
  for _, l in ipairs(ns.RangeLines(r.newest)) do if l:find("Shared prices") then error("shared prices off: no line") end end
  r.shared = was
end)

-- prices (consistency audit, D2 and the price bugs): the addon shows the app's own numbers. The
-- pipeline test writes what the app's API says for a few items (WGF_PRICE_EXPECT: sells for, value,
-- cheapest, buyers paid, Blackwater's); without it, the checks against Data.lua still run.
step("prices: one number from the app to the tooltip, item view, Market list, AH Sell and alerts", function()
  local path = os.getenv("WGF_PRICE_EXPECT")
  local X = path and dofile(path) or { items = {} }
  local function tipOf(id)
    GameTooltip.lines = {}
    tooltipCallback(GameTooltip, { id = id })
    return plainText(table.concat(GameTooltip.lines or {}, "\n"))
  end
  local function money(c) return plainText(ns.Money(c)) end
  local cf
  local n = { sale = 0, nobody = 0, line = 0, variant = 0, paid = 0, unpaid = 0 }
  local keepScan = ns.scan
  ns.scan = nil  -- (the app's numbers, not a live scan's)
  for key, x in pairs(X.items) do
    local id = tonumber(key:match("^%d+"))
    -- the tooltip (items without a variant: the game's item id has no suffix): the one sell price
    if not key:find(":") then
      local t = tipOf(id)
      if x.sale and not t:find((x.proven and "Sells for = " or "Sells for (unproven) = ") .. money(x.sale), 1, true) then
        error(key .. ": the tooltip's sell price isn't the app's " .. money(x.sale) .. ":\n" .. t)
      end
      if x.sale then n.sale = n.sale + 1 end
      if x.bw_nobody and not t:find("At Blackwater = nobody buys it", 1, true) then
        error(key .. ": nobody buys it at Blackwater (Where to sell says so), the tooltip says:\n" .. t)
      end
      if x.bw_nobody then n.nobody = n.nobody + 1 end
      if t:find("Buyers pay =", 1, true) or t:find("Asking price", 1, true) then error("old sell price labels:\n" .. t) end
    end
    -- the item view, opened by its key (a gear variant shows its own numbers, never another's)
    ns.OpenChart(key)
    cf = _G.WoWGoldFinderChart
    if cf.key ~= key then error(key .. ": the item view opened " .. tostring(cf.key)) end
    for i, h in ipairs({ "home", "other", "blackwater" }) do
      local want = x[h]
      local line = plainText(cf.hdr[i].text or "")
      if want and want.min then
        for _, part in ipairs({ "value " .. money(want.mv), "cheapest " .. money(want.min) }) do
          if not line:find(part, 1, true) then error(key .. " at " .. h .. ": the item view says '" .. line .. "', the app " .. part) end
        end
        if h ~= "other" then
          local paid = want.paid and ("buyers paid " .. money(want.paid))
          if paid and not line:find(paid, 1, true) then error(key .. " at " .. h .. ": no '" .. paid .. "' in " .. line) end
          if not want.paid and line:find("buyers paid", 1, true) then
            error(key .. " at " .. h .. ": nobody bought it, yet the item view says " .. line)
          end
          if want.paid then n.paid = n.paid + 1 else n.unpaid = n.unpaid + 1 end
        end
        n.line = n.line + 1
        if key:find(":") then n.variant = n.variant + 1 end
      end
    end
    -- Where to sell: the same sell price
    if x.home and x.home.sale then
      local found
      for _, s in ipairs(cf.secs) do
        if s.key == "where" then
          for _, row in ipairs(s.list.rows) do
            if row.shown ~= false and row.data and plainText(row.left.text or "") == ns.HouseName("home") then found = plainText(row.right.text or "") end
          end
        end
      end
      if found and found ~= money(x.home.sale) then error(key .. ": Where to sell says " .. found .. ", the app " .. money(x.home.sale)) end
    end
  end
  if cf then cf:Hide() end
  if path then  -- (every kind of check ran on the app's numbers)
    for k, v in pairs(n) do if v == 0 then error("no item in the app's data for the price check '" .. k .. "'") end end
  end
  -- every Market row shows its own key's cheapest, units and sales (249 of 251 gear rows once
  -- showed another variant's): a made-up item with two variants priced apart
  local m = d.market
  local keepRows, keepP = m.rows, { d.prices[990050], d.prices["990050:b1"], d.prices["990050:b2"] }
  d.prices[990050] = { 900, nil, nil, nil, 900, 3, 1 }               -- (the cheapest variant's, for tooltips)
  d.prices["990050:b1"] = { 900, 850, 2, 1, 900, 3, 1 }
  d.prices["990050:b2"] = { 25000, 0, 0.5, 0, 24000, 1, 1 }
  m.rows = { { key = "990050:b2", item = 990050, name = "Probe of the Bear", price = 25000, min = 24000, qty = 1, proven = 0, spd = 0.5 } }
  for _, r in ipairs(m.rows) do
    local now = ns.PriceNow(r.key, "home")
    if now.min ~= r.min or now.qty ~= r.qty then error(r.key .. ": the Market list shows another variant's prices") end
  end
  ns.ShowTab("market")
  ns.db.settings.marketChip, ns.db.settings.marketHouse = "watch", "home"
  ns.ToggleWatch("990050:b2")
  local page = ns.main.pages.market
  page.search:SetText("")
  ns.RefreshOpen()
  local shown
  for _, row in ipairs(page.list.rows) do
    if row.shown ~= false and row.data and plainText(row.data.left or ""):find("Probe of the Bear", 1, true) then shown = plainText(row.data.right or "") end
  end
  if shown ~= money(24000) then error("the Market row for a variant shows " .. tostring(shown) .. ", its cheapest is " .. money(24000)) end
  ns.ToggleWatch("990050:b2")
  -- ...and its item view: the variant's own numbers, sales seen or not
  ns.OpenChart("990050:b2")
  local top = plainText(_G.WoWGoldFinderChart.hdr[1].text or "")
  if not top:find("cheapest " .. money(24000), 1, true) or top:find(money(900), 1, true) then error("a variant's item view: " .. top) end
  _G.WoWGoldFinderChart:Hide()
  m.rows = keepRows
  d.prices[990050], d.prices["990050:b1"], d.prices["990050:b2"] = keepP[1], keepP[2], keepP[3]
  -- alerts keep their house: one set in the app on the other faction's house is checked there
  local keepAlerts = m.alerts
  local otherKey
  for key, x in pairs(X.items) do if x.other and x.other.min then otherKey = key end end
  if otherKey then
    m.alerts = { { id = "o1", key = otherKey, house = "other", kind = "below", value = X.items[otherKey].other.min, name = "Probe" },
                 { id = "o2", key = otherKey, house = "other", kind = "below", value = X.items[otherKey].other.min - 1, name = "Probe" } }
    local hit, now = ns.AlertState(m.alerts[1])
    if hit ~= true or now ~= X.items[otherKey].other.min then error("an alert on the other faction's house: " .. tostring(hit) .. " " .. tostring(now)) end
    if ns.AlertState(m.alerts[2]) ~= false then error("an alert on the other faction's house went off under its price") end
  end
  -- "listed units at or below": an item that isn't listed has none listed (as the app counts it)
  m.alerts = { { id = "q1", key = "424242", house = "home", kind = "supply_below", value = 5, name = "Probe" } }
  local hit, qty = ns.AlertState(m.alerts[1])
  if hit ~= true or qty ~= 0 then error("an unlisted item has 0 listed: " .. tostring(hit) .. " " .. tostring(qty)) end
  m.alerts = keepAlerts
  -- the AH Sell view at a Blackwater auctioneer: Blackwater's price and its cut (once your faction's)
  local bwCut = ns.AppSettings().blackwater_cut or d.bw_cut
  local sellId
  local ids = {}
  for k in pairs(d.bw) do if type(k) == "number" then ids[#ids + 1] = k end end
  table.sort(ids)
  for _, k in ipairs(ids) do
    local b, h = ns.Price(k, true), ns.Price(k)
    -- (one whose Blackwater price differs from your faction's: the old Sell view showed your faction's)
    if b and (b.sale or b.mv) and h and (h.sale or h.mv) ~= (b.sale or b.mv) and (b.sale or b.mv) * (1 - bwCut) * 10 >= 100 then sellId = k break end
  end
  if not sellId then error("no item with a Blackwater price to sell") end
  local keepReaction, keepBag = UnitReaction, BAGS[0]
  BAGS[0] = { { itemID = sellId, stackCount = 10 } }
  UnitReaction = function() return 4 end
  fire("AUCTION_HOUSE_SHOW")
  local panel = _G.WoWGoldFinderAH
  for _, v in ipairs(panel.views.buttons) do if v.value == "sell" then v.scripts.OnClick(v) end end
  local row
  for _, r in ipairs(panel.list.rows) do if r.shown ~= false and r.data and r.data.item == sellId then row = r.data end end
  local b = ns.Price(sellId, true)
  local ah = b.sale or b.mv
  if not row or plainText(row.right or "") ~= money(ah) then
    error("the Sell view at Blackwater posts at " .. plainText(row and row.right or "-") .. ", Blackwater's price is " .. money(ah))
  end
  if math.abs(row.value - ah * (1 - bwCut) * 10) > 0.01 then error("the Sell view at Blackwater: not after Blackwater's " .. bwCut * 100 .. "% cut") end
  fire("AUCTION_HOUSE_CLOSED")
  UnitReaction, BAGS[0] = keepReaction, keepBag
  ns.db.settings.marketChip = "signals"
  ns.scan = keepScan
end)

step("quest stops, fishing pools, flight paths (D2)", function()
  -- a quest's places: who gives it, its objective areas, who takes it back; a click pins the next
  local q = { 1, "Q", 10, 8, 100, 0, nil, 0, 2007, "Pip", 1436, 550, 550, "Westfall", 0, 0, {}, {}, {}, nil,
              12.5, { { 1436, 410, 410, "Kill 10 Defias Thug", "Westfall" } }, { "Stormwind Guard", 1429, 300, 300, "Elwynn Forest" } }
  local stops = ns.QuestStops(q)
  if #stops ~= 3 or not stops[2][4]:find("Defias") or not stops[3][4]:find("Hand in to Stormwind Guard") then error("quest stops") end
  if ns.QuestNextStop(q, nil, false) ~= 1 then error("not on the quest: the giver first") end
  if ns.QuestNextStop(q, 1, true, false) ~= 2 then error("on the quest: the objective area") end
  if ns.QuestNextStop(q, 2, true, false) ~= 2 then error("on the quest, not done: not the hand-in yet") end
  if ns.QuestNextStop(q, 2, true, true) ~= 3 then error("done: the hand-in") end
  if ns.QuestNextStop(q, 3, nil, nil) ~= 1 then error("no quest log to ask: each click the next place") end
  local est = 0
  for _, r in ipairs(d.quests) do if r[21] then est = est + 1 end end
  if est == 0 then error("no quest time estimates from the app") end
  -- the Quests view: estimates marked, a click pins the next place
  ns.db.settings.farmGoal = "quests"
  ns.db.settings.farmLevel = "10"
  ns.ShowTab("farming")
  local fp = ns.main.pages.farming
  local marked = false
  for _, r in ipairs(fp.list.rows) do
    if r.shown and tostring(r.data and r.data.sub or ""):find("estimate") then marked = true end
  end
  if not marked then error("estimated quest times not marked as estimates") end
  act(fp.list.rows[1])
  ns.db.settings.farmGoal, ns.db.settings.farmLevel = "gold", nil
  -- fishing pool loops at your live skill
  d.gather.pools = { { map = 1436, zone = "Westfall", skill = 75, t = 300, f = 600, v = 50000, per = 400, pools_h = 10,
                       names = { "Oily Blackmouth" }, waypoints = { { 100, 900, 2 }, { 300, 900, 2 } }, spots = { { 100, 900 } }, items = { 6358 } } }
  local comp, was = ns.AppSetting("gathering_competition"), d.settings.gathering_competition or 0.5
  ns.SetAppSetting("gathering_competition", was)
  local hi, lo = ns.PoolRows(300), ns.PoolRows(1)
  if #hi ~= 1 or math.abs(hi[1].gold_h - 200000) > 1 then error("pool loop gold an hour") end
  if #lo ~= 1 or lo[1].gold_h >= hi[1].gold_h then error("pool loops not by live skill") end
  if #ns.PoolRows(nil) ~= 0 then error("no Fishing: no pool loops") end
  -- Competition on the Gathering tab, at once: less of it leaves more pools a loop (more fishing, more gold)
  ns.SetAppSetting("gathering_competition", 0.25)
  local k = 0.75 / (1 - was)
  if math.abs(ns.PoolRows(300)[1].gold_h - 50000 * k * 3600 / (300 + 600 * k)) > 1 then error("pool gold an hour at your Competition") end
  ns.SetAppSetting("gathering_competition", comp)
  ns.db.settings.gatherView = "fishing"
  ns.ShowTab("gathering")
  local gp = ns.main.pages.gathering
  local poolRow
  for _, r in ipairs(gp.list.rows) do if r.shown and (r.left.text or ""):find("^Pools: ") then poolRow = r end end
  if not poolRow then error("no pool loop in the Fishing view") end
  act(poolRow)
  local pq = ns.db.quests["pools:1436"]
  if not pq or #pq.task.waypoints ~= 2 or pq.task.steps[1].items[1] ~= 6358 then error("pool loop quest not started") end
  ns.Finish("pools:1436", true)
  ns.db.settings.gatherView = "routes"
  -- the app's travel table is the Alliance's (the profile): this Horde character never gets it
  if d.travel and ns.TravelData() then error("the other faction's flight masters used") end
  if d.travel and not ns.TravelData("Alliance") then error("travel table missing") end
  if ns.TravelTip(1436, 500, 500) then error("a travel tip from the other faction's table") end
  -- the flight paths you know, read from your flight map
  NumTaxiNodes = function() return 2 end
  TaxiNodeName = function(i) return ({ "Sentinel Hill, Westfall", "Stormwind, Elwynn" })[i] end
  TaxiNodeGetType = function(i) return i == 1 and "CURRENT" or "NONE" end
  fire("TAXIMAP_OPENED")
  local fl = ns.Char().flights or {}
  if fl["Sentinel Hill, Westfall"] ~= true or fl["Stormwind, Elwynn"] ~= false then error("flight paths not recorded") end
  -- a client with only the newer flight map API
  NumTaxiNodes, TaxiNodeName, TaxiNodeGetType = nil, nil, nil
  GetTaxiMapID = function() return 1415 end
  C_TaxiMap = { GetAllTaxiNodes = function() return { { name = "Lakeshire, Redridge", state = 1 }, { name = "Darkshire, Duskwood", state = 2 } } end }
  fire("TAXIMAP_OPENED")
  fl = ns.Char().flights
  if fl["Lakeshire, Redridge"] ~= true or fl["Darkshire, Duskwood"] ~= false or fl["Sentinel Hill, Westfall"] ~= true then
    error("flight paths (C_TaxiMap) not recorded")
  end
  GetTaxiMapID, C_TaxiMap = nil, nil
end)

step("quests, trainers, holidays (forever-db)", function()
  if not d.quests or #d.quests == 0 then error("no quests from the app") end
  if ns.QuestXP(1000, 10, 16) ~= 800 or ns.QuestXP(1000, 10, 30) ~= 100 or ns.QuestXP(1000, 10, 12) ~= 1000 then error("quest XP falloff") end
  ns.db.settings.farmGoal = "quests"
  ns.db.settings.farmLevel = "10"  -- the app sent quests for level 10 (you're 34 by now)
  ns.ShowTab("farming")
  local fp = ns.main.pages.farming
  if shownRows(fp.list) == 0 then error("Quests view empty") end
  if not (fp.list.rows[1].left.text or ""):find("Defias Brotherhood") then error("top quest: " .. tostring(fp.list.rows[1].left.text)) end
  if fp.band.shown or fp.sort.shown or fp.xpSort.shown then error("gold/XP controls shown on Quests") end
  act(fp.list.rows[1])
  -- quests you've done are hidden
  DONE_QUESTS = { [3000] = true }
  ns.RefreshOpen()
  for _, r in ipairs(fp.list.rows) do
    if r.shown and (r.left.text or ""):find("Defias Brotherhood") then error("done quest still listed") end
  end
  -- ...and saved, so the app's list hides them too; a blank list from the game (still loading) keeps them
  ns.SaveDone()
  local saved = table.concat(ns.Char().done or {}, ",")
  DONE_QUESTS = {}
  ns.SaveDone()
  if saved ~= "3000" or table.concat(ns.Char().done or {}, ",") ~= "3000" then
    error("done quests saved: " .. saved .. " then " .. table.concat(ns.Char().done or {}, ","))
  end
  -- quests you can't take are hidden: another class's or race's, earlier quests not done, shut out
  local function listed(name)
    for _, e in ipairs(ns.QuestRows(10)) do if e.q[2] == name then return true end end
    return false
  end
  if not listed("The Defias Brotherhood") then error("an open quest is hidden") end
  if listed("Call of Fire") then error("a Shaman quest listed for a Warrior") end
  PLAYER_CLASS = 7
  if not listed("Call of Fire") then error("a Shaman quest hidden from a Shaman") end
  PLAYER_CLASS = 1
  if listed("Night Elf Errand") then error("a Night Elf quest listed for an Orc") end
  PLAYER_RACE = 4
  if not listed("Night Elf Errand") then error("a Night Elf quest hidden from a Night Elf") end
  PLAYER_RACE = 2
  if listed("After the Defias") then error("listed before its earlier quest is done") end
  if not listed("Breadcrumb to the Defias") then error("breadcrumb hidden before the quest it leads to is done") end
  DONE_QUESTS = { [3000] = true }
  if not listed("After the Defias") then error("hidden after its earlier quest is done") end
  if listed("Breadcrumb to the Defias") then error("breadcrumb listed after the quest it leads to is done") end
  DONE_QUESTS = { [3000] = true, [3001] = true }
  if listed("After the Defias") then error("listed after a quest that shuts it out") end
  local api = C_QuestLog
  C_QuestLog, DONE_QUESTS = nil, {}
  if not listed("After the Defias") then error("without the quest log API nothing can be checked: keep it") end
  C_QuestLog = api
  ns.db.settings.farmLevel = nil
  ns.RefreshOpen()
  -- the app sends every level: at 34 the level-30 quest shows, the level-10 ones and the level-60 one don't
  if shownRows(fp.list) ~= 1 or not (fp.list.rows[1].left.text or ""):find("Much Later") then
    error("level 34 should list only the level-30 quest")
  end
  ns.db.settings.farmGoal = "gold"
  ns.RefreshOpen()
  if not fp.band.shown then error("band hidden after Quests") end
  -- trainers: due once you're skilled enough for the next rank
  local rows = ns.TrainingRows({ { name = "Mining", skill = 140, max = 150 }, { name = "Herbalism", skill = 10, max = 75 } }, 25)
  if #rows ~= 1 or not rows[1].due or not (rows[1].right.text or rows[1].right):find("train now") then error("Mining training row") end
  if not rows[1].sub:find("Brant Ironhand") then error("trainer: " .. rows[1].sub) end
  rows = ns.TrainingRows({ { name = "Mining", skill = 140, max = 150 } }, 15)
  if not rows[1].right:find("level 20") then error("level needed not shown: " .. rows[1].right) end
  rows = ns.TrainingRows({ { name = "Mining", skill = 100, max = 150 } }, 30)
  if rows[1].due or not rows[1].right:find("125") then error("not-yet row: " .. rows[1].right) end
  rows[1].onClick()
  -- the trainers in the app's order (nearest zones first), the ones where you are on top, the same
  -- every time (6 Dec: the hover shuffled the rest: Grungle, Vartha, Brek against the app's Grungle, Johan, Walter)
  local keptT = d.gather.trainers.Mining
  local list = {}
  for i = 1, 9 do list[i] = { 9000 + i, "Trainer " .. i, i % 3 == 0 and MAP or 1400 + i, 500, 500, "Zone " .. i } end
  d.gather.trainers.Mining = list
  for _ = 1, 3 do
    local tip = table.concat(ns.TrainingRows({ { name = "Mining", skill = 140, max = 150 } }, 25)[1].tip, "\n")
    local order = {}
    for n in tip:gmatch("Trainer (%d)") do order[#order + 1] = n end
    if table.concat(order, ",") ~= "3,6,9,1" then error("trainer order: " .. table.concat(order, ",")) end
  end
  d.gather.trainers.Mining = keptT
  -- holidays
  local now = time()
  local h = { name = "Feast of Winter Veil", start = now + 3 * 86400, ["end"] = now + 21 * 86400 }
  if not ns.HolidayText(h, now):find("from") or not ns.HolidayText(h, now):find("18 days") then error("holiday text: " .. ns.HolidayText(h, now)) end
  if not ns.HolidayText(h, now + 5 * 86400):find("on now") then error("holiday on now") end
end)

step("party: remembered, forget, add by name", function()
  ns.ShowTab("party")
  local page = ns.main.pages.party
  local function rowWith(text)
    for _, r in ipairs(page.list.rows) do
      if r.shown and r.left and (r.left.text or ""):find(text) then return r end
    end
  end
  local g = rowWith("Gerni")
  if not g then error("remembered member not listed") end
  if not tostring(g.data and g.data.sub or ""):find("read ") then error("no 'read ... ago' for a remembered member") end
  g.scripts.OnClick(g, "LeftButton")
  local gd = detailsOf(g)
  if not gd or gd.shown == false then error("a click on a person should open their details") end
  local forget
  for _, a in ipairs(gd.acts) do if a[1]:find("^Forget") then forget = a end end
  if not forget then error("no Forget in a person's details") end
  gd.back.scripts.OnClick(gd.back)
  ns.RefreshOpen()
  if not rowWith("Gerni") then error("a plain click shouldn't forget anyone") end
  g = rowWith("Gerni")
  g.scripts.OnClick(g, "RightButton")
  ns.RefreshOpen()
  if rowWith("Gerni") then error("forgotten member still listed") end
  if not table.concat(page.list.rows[1].tip or {}, "\n"):find("") then error("row tip") end
  -- Shift+click still forgets (tried on Tessa, then undone so the app's list stays as it was)
  local keepOps, keepHidden = #ns.db.partyOps, ns.db.partyHidden.tessa
  local t = rowWith("Tessa")
  if not t then error("Tessa not listed") end
  if not table.concat(t.tip, "\n"):find("Right%-click: forget Tessa") then error("the tooltip should say right-click forgets: " .. table.concat(t.tip, " / ")) end
  SHIFT_DOWN = true
  t.scripts.OnClick(t, "LeftButton")
  SHIFT_DOWN = false
  if #ns.db.partyOps ~= keepOps + 1 then error("Shift+click no longer forgets") end
  table.remove(ns.db.partyOps)
  ns.db.partyHidden.tessa = keepHidden
  ns.RefreshOpen()
  -- the sections: People (with you, remembered, waiting) and Shared quests
  local heads = {}
  for _, r in ipairs(page.list.rows) do if r.shown and r.isHeader then heads[#heads + 1] = r.left.text end end
  if heads[1] ~= "With you" then error("People should start with 'With you': " .. table.concat(heads, ",")) end
  if ns.KnownMember("Gerni") then error("forgotten member still planned with") end
  page.addName:SetText("Brumboldt")
  page.addSurname:SetText("Doomlet")
  page.add.scripts.OnClick(page.add)
  page.addName:SetText("Nobody")
  page.addSurname:SetText("Here")
  page.addSurname.scripts.OnEnterPressed(page.addSurname)
  ns.RefreshOpen()
  if not rowWith("Nobody") or not (rowWith("Nobody").badge.text or ""):find("waiting") then error("added member not shown as waiting") end
  if ns.PartyOp("add", "Halfname", "") then error("added without a surname") end
  local n = 0
  for _, o in ipairs(ns.db.partyOps) do n = n + 1 end
  if n ~= 3 then error("party ops: " .. n) end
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

step("a raid counts as your party", function()
  local wasParty = ns.db.settings.party
  RAID = true
  local names = {}
  for _, m in ipairs(ns.PartyMembers()) do names[#names + 1] = m.me and "you" or m.name end
  if table.concat(names, ",") ~= "you,Tessa,Orvin" then error("raid members: " .. table.concat(names, ",")) end
  ns.ShowTab("party")
  local info = ns.main.pages.party.info.text or ""
  if not info:find("3 in your raid") then error("Party tab in a raid: " .. info) end
  -- party plans count the whole raid
  ns.db.settings.party = true
  ns.ShowTab("quests")
  local detail = table.concat(ns.main.pages.quests.summaryHover.getLines(), "\n")
  if not detail:find("your party %(3%)") then error("party plan in a raid: " .. detail) end
  fire("GROUP_ROSTER_UPDATE")  -- the roster saved for the app has the raid in it
  local saved = {}
  for _, m in ipairs(ns.Char().party or {}) do saved[#saved + 1] = m.name .. " " .. (m.surname or "") end
  if table.concat(saved, ",") ~= "Tessa Ironbrook,Orvin Stonehand" then error("roster in a raid: " .. table.concat(saved, ",")) end
  RAID = false
  fire("GROUP_ROSTER_UPDATE")
  ns.ShowTab("party")
  if not (ns.main.pages.party.info.text or ""):find("2 in your party") then error("back in a party: " .. tostring(ns.main.pages.party.info.text)) end
  ns.db.settings.party = wasParty
end)

step("crates and writs: search at an auction house, say why not away from one", function()
  local deals = WoWGoldFinderData.deals
  local oldCrates, oldWrits, wasAH = deals.crates, deals.writs, AuctionHouseFrame.shown
  deals.crates = { { name = "Waylaid Crate: Test", item = 424201, per = 1500, favor = 10, silver = 500, crate = 2000, listed = 3,
                     tier = "T1", best = { item = 2770, qty = 20, cost = 1000, src = "AH" } } }
  deals.writs = { { name = "Craftsman's Writ: Test", item = 424202, price = 3000, listed = 2, tier = "T1", total = 3000 } }
  ns.ShowTab("deals")
  local page = ns.main.pages.deals
  for _, view in ipairs({ "crates", "writs" }) do
    ns.db.settings.dealView = view
    ns.RefreshOpen()
    local row = page.list.rows[1]
    AuctionHouseFrame.shown = false
    local before = #printed
    act(row)
    if not table.concat(printed, "\n", before + 1):find("Open an auction house to search for it") then
      error(view .. ": a click away from the auction house said nothing")
    end
    AuctionHouseFrame.shown = true
    AuctionHouseFrame.SearchBar.SearchBox.text = nil
    act(row)
    local want = "Item" .. (view == "crates" and 424201 or 424202)
    if AuctionHouseFrame.SearchBar.SearchBox.text ~= want then error(view .. ": no auction house search at the AH") end
  end
  deals.crates, deals.writs, AuctionHouseFrame.shown = oldCrates, oldWrits, wasAH
  ns.db.settings.dealView = "flips"
end)

step("forever-db extras: quest gold and turn-ins, zones, mailboxes, containers, build", function()
  local fp = ns.main.pages.farming
  -- quest 3000: reward items valued by the app, who you hand it in to, its objective ($N kept)
  local qm = d.quest_more and d.quest_more[3000]
  if not qm or not qm.g or qm.g <= 0 or not qm.r or #qm.r == 0 then error("quest 3000: no reward items from the app") end
  if not qm.e or qm.e[2] ~= "Stormwind Guard" then error("quest 3000: turn-in " .. tostring(qm.e and qm.e[2])) end
  if not (qm.o or ""):find("$N", 1, true) then error("the objective should keep $N for the addon: " .. tostring(qm.o)) end
  local qt = ns.QuestText("Kill them for $N the $C.$B$BThen   come back, $Gsir:madam;.")
  if qt ~= "Kill them for Brumboldt the warrior. Then come back, sir/madam." then error("quest text: " .. qt) end
  ns.db.settings.farmGoal, ns.db.settings.farmLevel, ns.db.settings.farmQuestSort = "quests", "10", "gold"
  ns.ShowTab("farming")
  ns.RefreshOpen()
  if not fp.qSort.shown then error("quest sort hidden on Quests") end
  if not (fp.zones.text or ""):find("Elwynn Forest") then error("zones for level 10: " .. tostring(fp.zones.text)) end
  local top = ns.QuestRows(10, "gold")[1]
  if top.q[1] ~= 3000 or top.gold ~= 600 + qm.g then error("gold order: " .. tostring(top.q[2]) .. " " .. tostring(top.gold)) end
  local row = fp.list.rows[1]
  if not (row.left.text or ""):find("Defias Brotherhood") then error("top quest by gold: " .. tostring(row.left.text)) end
  local tip = table.concat(row.tip or {}, "\n")
  if not tip:find("To do: Kill 15 Defias Thugs for Brumboldt the warrior. Then come back.", 1, true) then error("objective in the tip: " .. tip) end
  if not tip:find("Hand it in to Stormwind Guard", 1, true) then error("turn-in in the tip: " .. tip) end
  if not tip:find("reward items", 1, true) then error("reward items in the tip: " .. tip) end
  -- before taking it: the click pins the giver, says what to do and who takes it back
  local n = #printed
  act(row)
  local said = table.concat(printed, "\n", n + 1)
  if not said:find("Pick up from Pip Quickwit", 1, true) or not said:find("To do:", 1, true)
    or not said:find("Hand it in to Stormwind Guard in Elwynn Forest", 1, true) then
    error("giver click: " .. said)
  end
  -- on the quest: the next click pins where to do it; once it's done, who you hand it in to
  ON_QUESTS[3000] = true
  n = #printed
  act(row)
  said = table.concat(printed, "\n", n + 1)
  if not said:find("Kill 10 Defias Thug", 1, true) then error("objective click: " .. said) end
  C_QuestLog.IsComplete = function(id) return id == 3000 end
  n = #printed
  act(row)
  said = table.concat(printed, "\n", n + 1)
  if not said:find("Hand in to Stormwind Guard", 1, true) then error("turn-in click: " .. said) end
  C_QuestLog.IsComplete, ON_QUESTS[3000], ns.db.questStop[3000] = nil, nil, nil
  n = #printed
  fire("QUEST_ACCEPTED", 3, 3000)
  said = table.concat(printed, "\n", n + 1)
  if not said:find("hand that quest in to Stormwind Guard", 1, true) then error("quest accepted: " .. said) end
  -- I6: a turn-in that pays money and no XP is listed by gold, not by XP
  local supplies = {}
  for _, q in ipairs(d.quests) do if q[1] == 3000 then for k, v in pairs(q) do supplies[k] = v end end end
  supplies[1], supplies[2], supplies[3], supplies[4], supplies[5], supplies[6] = 3999, "Supplies to Repeat", 10, 1, 0, 90000
  table.insert(d.quests, supplies)
  local byGold, byXP = ns.QuestRows(10, "gold"), ns.QuestRows(10, "xp")
  table.remove(d.quests)
  if byGold[1].q[1] ~= 3999 then error("a money-only turn-in should top Most gold: " .. tostring(byGold[1].q[2])) end
  for _, e in ipairs(byXP) do if e.q[1] == 3999 then error("a money-only turn-in listed by XP") end end
  ns.db.settings.farmQuestSort = "xp"
  ns.RefreshOpen()
  if not (fp.list.rows[1].right.text or ""):find("XP") then error("XP order shows XP") end
  -- each quest row's XP an hour (on the row and in its hover; its XP and its kills' XP over its
  -- time): printed for test_pipeline, which checks them against the app's quest rows at level 10
  local keepCal = ns.Char().xpCal
  ns.Char().xpCal = nil
  ns.RefreshOpen()
  for _, r in ipairs(fp.list.rows) do
    local it = r.shown ~= false and r.data or nil
    if it then
      local name = (it.left or ""):gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "")
      local tip = table.concat(type(it.tip) == "table" and it.tip or {}, "\n")
      real_print(string.format("XCHECK quest_xph %s|%s|%s|%s", name, (it.sub or ""):match("about (%d+) XP/h") or "",
        tip:match("(%d+) XP an hour") or "", tip:match("Its kills give about (%d+) XP more") or ""))
    end
  end
  ns.Char().xpCal = keepCal
  -- zones: contested, and the other faction's (you're Horde here, the app's data is an Alliance profile's)
  if ns.ZoneFlag(1418) ~= "contested" or ns.ZoneFlag(1429) ~= "Alliance land" or ns.ZoneFlag(999999) ~= nil then error("zone flags") end
  if not ns.ZoneFlagText(1418):find("contested") then error("zone flag text") end
  -- the gold view: no quest controls; ctrl-click a creature pins the mailbox nearest its loop
  ns.db.settings.farmGoal = "gold"
  ns.RefreshOpen()
  if fp.qSort.shown or fp.zones.shown then error("quest sort or zones shown on Gold") end
  local hovered = fp.zonesTip.getLines()
  if not hovered or not table.concat(hovered, " "):find("Zones for level 10", 1, true) then error("zones on hovering the heading") end
  for _, r in ipairs(d.farming.rows) do
    if r.map == 1436 and not r.mail then error("a Westfall creature without its loop's mailbox: " .. r.name) end
  end
  if not fp.list.rows[1] or fp.list.rows[1].shown == false then error("no farming rows at level 10") end
  CTRL = true
  n = #printed
  fp.list.rows[1].scripts.OnClick(fp.list.rows[1])
  CTRL = false
  ns.db.settings.farmLevel = nil
  said = table.concat(printed, "\n", n + 1)
  if not said:find("Pinned a mailbox", 1, true) then error("ctrl-click: " .. said) end
  -- /wgf mail: the nearest mailbox to you (here: Westfall's, by map position)
  n = #printed
  SlashCmdList.WOWGOLDFINDER("mail")
  said = table.concat(printed, "\n", n + 1)
  if not said:find("Pinned a mailbox in Westfall", 1, true) then error("/wgf mail: " .. said) end
  local map = ns.NearestMailbox()
  if map ~= 1436 then error("nearest mailbox map " .. tostring(map)) end
  -- containers: open or sell, in the item tooltip
  local box = d.containers and d.containers[900030]
  if not box or box.src ~= "rec" or box.n ~= 25 then error("container 900030 from the app") end
  GameTooltip.lines = {}
  tooltipCallback(GameTooltip, { id = 900030 })
  local text = table.concat(GameTooltip.lines or {}, "\n")
  if not (text:find("Open it", 1, true) or text:find("Sell it", 1, true)) or not text:find("25 openings", 1, true) then error("container tooltip: " .. text) end
  GameTooltip.lines = {}
  tooltipCallback(GameTooltip, { id = 900020 })
  text = table.concat(GameTooltip.lines or {}, "\n")
  if not text:find("1.12 loot tables", 1, true) or not text:find("unknown odds", 1, true) then error("container tooltip (1.12): " .. text) end
  -- Settings: the forever-db build
  local keepOps = ns.db.updateOps
  ns.db.updateOps = nil
  ns.ShowTab("settings")
  ns.RefreshOpen()
  local about = ns.main.pages.settings.about:GetText() or ""
  ns.db.updateOps = keepOps
  if not about:find("forever-db build 2026-12-01", 1, true) then error("about: " .. about) end
end)

-- what the game's windows show (recipes you know, trainer and merchant lists) and what enemies drop
LOOT = nil  -- the loot window: {{item link or nil for money, corpse guid, another corpse's guid...}}
GetNumLootItems = function() return LOOT and #LOOT or 0 end
GetLootSlotLink = function(slot) return LOOT and LOOT[slot] and LOOT[slot][1] or nil end
local nodeSource = GetLootSourceInfo
GetLootSourceInfo = function(slot)
  if not LOOT then return nodeSource(slot) end
  local out = {}
  for k = 2, #LOOT[slot] do out[#out + 1] = LOOT[slot][k]; out[#out + 1] = 1 end
  return unpack(out)
end
C_TradeSkillUI = {
  GetAllRecipeIDs = function() return { 8324, 6848, 6599 } end,  -- Smelt Copper, Tin (known) and Silver
  GetRecipeInfo = function(id) return { recipeID = id, learned = id ~= 6599 } end,
  GetBaseProfessionInfo = function() return { professionID = 186 } end,
  IsTradeSkillLinked = function() return LINKED end,
}
-- a mining trainer: the window shows only what you can learn now (the filter you left it on)
TRAINER = { { "Smelt Silver", "unavailable", 100, 500, 2842 }, { "Smelt Tin", "used", 50, 50, 3576 },
            { "Journeyman Mining", "available", 50, 500 } }
SERVICE_FILTER = { available = true, unavailable = false, used = false }
local function shown()
  local out = {}
  for _, s in ipairs(TRAINER) do if SERVICE_FILTER[s[2]] then out[#out + 1] = s end end
  return out
end
IsTradeskillTrainer = function() return true end
GetNumTrainerServices = function() return #shown() end
GetTrainerServiceInfo = function(i) local s = shown()[i]; return s[1], s[2] end
GetTrainerServiceSkillReq = function(i) return "Mining", shown()[i][3], true end
GetTrainerServiceCost = function(i) return shown()[i][4], true end
GetTrainerServiceItemLink = function(i) local s = shown()[i]; return s[5] and ("|Hitem:" .. s[5] .. "::|h[x]|h") or nil end
GetTrainerServiceTypeFilter = function(f) return SERVICE_FILTER[f] end
SetTrainerServiceTypeFilter = function(f, on) SERVICE_FILTER[f] = on and true or false end
-- an innkeeper's goods: water, thread (5 left) and something bought with tokens
MERCHANT = { { 159, 25, 1, -1 }, { 2320, 10, 1, 5 }, { 4470, 0, 1, -1, true } }
GetMerchantNumItems = function() return #MERCHANT end
GetMerchantItemID = function(i) return MERCHANT[i][1] end
C_MerchantFrame = { GetItemInfo = function(i)
  local m = MERCHANT[i]
  return { price = m[2], stackCount = m[3], numAvailable = m[4], hasExtendedCost = m[5] or false }
end }

step("what the game's windows show, and what enemies drop", function()
  local c = ns.Char()
  c.recipes = nil
  fire("TRADE_SKILL_SHOW")
  if not (c.recipes and c.recipes[186] and #c.recipes[186] == 2) then error("the recipes you know weren't read") end
  LINKED = true  -- someone's linked profession: not your recipes
  C_TradeSkillUI.GetRecipeInfo = function(id) return { recipeID = id, learned = true } end
  fire("TRADE_SKILL_SHOW")
  LINKED = nil
  if #c.recipes[186] ~= 2 then error("a linked profession's recipes were taken as yours") end
  C_TradeSkillUI.GetRecipeInfo = function(id) return { recipeID = id, learned = id ~= 6599 } end
  -- the trainer's whole list, not only what its window shows; the window's filter put back
  NPC_GUID = "Creature-0-1-2-3-2008-0001"
  fire("TRAINER_SHOW")
  local t = ns.db.trainers and ns.db.trainers[2008]
  if not t or #t.s ~= 3 or t.s[1][1] ~= "Smelt Silver" or t.s[1][2] ~= "Mining" or t.s[1][3] ~= 100 or t.s[1][5] ~= 2842 then
    error("trainer list not recorded") end
  if t.s[3][5] ~= 0 then error("a service without an item should save 0") end
  if not SERVICE_FILTER.available or SERVICE_FILTER.unavailable or SERVICE_FILTER.used then error("trainer filter not put back") end
  -- the merchant: what it sells for gold
  NPC_GUID = "Creature-0-1-2-3-2007-0001"
  fire("MERCHANT_SHOW")
  NPC_GUID = nil
  local v = ns.db.vendors and ns.db.vendors[2007]
  if not v or #v.i ~= 2 or v.i[1][1] ~= 159 or v.i[1][2] ~= 25 or v.i[2][4] ~= 5 then error("merchant list not recorded") end
  -- where each NPC stands: where you were when its window opened (the zone's map, 0-1000), the
  -- newest place; none inside an instance, for an object or with the merchant switch off
  local keepMap, keepX, keepY = MAP, PX, PY
  if not (ns.db.npcAt and ns.db.npcAt[2007] and ns.db.npcAt[2008]) then error("the trainer and merchant weren't placed") end
  MAP, PX, PY = 1436, 0.6104, 0.45
  NPC_GUID = "Creature-0-1-2-3-2007-0001"
  fire("GOSSIP_SHOW")
  local at = ns.db.npcAt[2007]
  if not (at[1] == 1436 and at[2] == 610 and at[3] == 450 and at[4] == NOW) then error("where an NPC stands wasn't noted") end
  MAP, PX, PY = 1429, 0.47, 0.64
  NPC_GUID = "Creature-0-1-2-3-2008-0001"
  fire("QUEST_DETAIL")
  at = ns.db.npcAt[2008]
  if not (at[1] == 1429 and at[2] == 470 and at[3] == 640) then error("a quest giver's place wasn't noted") end
  NPC_GUID, INSTANCE = "Creature-0-1-2-3-2009-0001", true
  fire("GOSSIP_SHOW")
  INSTANCE = false
  NPC_GUID = "GameObject-0-1-2-3-1618-0001"
  fire("QUEST_DETAIL")
  ns.SetFeature("recordVendors", false)
  NPC_GUID = "Creature-0-1-2-3-2009-0001"
  fire("GOSSIP_SHOW")
  ns.SetFeature("recordVendors", true)
  if ns.db.npcAt[2009] or ns.db.npcAt[1618] then error("placed an NPC inside an instance, an object, or with the switch off") end
  MAP, PX, PY, NPC_GUID = keepMap, keepX, keepY, nil
  -- three Young Wolves looted (one had only money), one skinned, one corpse opened twice
  ns.db.loot = nil
  local wolf = function(n) return "Creature-0-1-2-3-1000-000" .. n end
  LOOT = { { "|Hitem:2589::|h[Linen Cloth]|h", wolf(1) }, { nil, wolf(1) } }
  fire("LOOT_OPENED")
  LOOT = { { nil, wolf(2) } }
  fire("LOOT_OPENED")
  -- its money: your gold going up while the window is open, or just after; not later
  MONEY = MONEY + 35
  fire("PLAYER_MONEY")
  fire("LOOT_CLOSED")
  NOW = NOW + 5
  MONEY = MONEY + 7
  fire("PLAYER_MONEY")
  MONEY = MONEY - 42
  fire("PLAYER_MONEY")
  LOOT = { { "|Hitem:2589::|h[Linen Cloth]|h", wolf(3) }, { "|Hitem:2770::|h[Copper Ore]|h", wolf(3) } }
  fire("LOOT_OPENED")
  fire("LOOT_OPENED")                                        -- the same corpse again
  fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-skin", 8613)  -- skinning it: not its drops
  LOOT = { { "|Hitem:2318::|h[Light Leather]|h", wolf(3) }, { "|Hitem:2318::|h[Light Leather]|h", wolf(4) } }
  fire("LOOT_OPENED")
  NOW = NOW + 5
  LOOT = { { "|Hitem:2589::|h[Linen Cloth]|h", "Player-1-00000002" } }  -- not a creature
  fire("LOOT_OPENED")
  LOOT = nil
  local w = ns.db.loot and ns.db.loot[1000]
  if not w or w.k ~= 3 or w.i[2589] ~= 2 or w.i[2770] ~= 1 or w.i[2318] then
    error("wolf loot: " .. (w and (w.k .. " corpses, " .. tostring(w.i[2589]) .. " cloth, " .. tostring(w.i[2318]) .. " leather") or "none"))
  end
  if w.m ~= 35 or w.mk ~= 3 then error("wolf money: " .. tostring(w.m) .. " copper from " .. tostring(w.mk) .. " corpses") end
end)

step("item names", function()
  fire("ITEM_DATA_LOAD_RESULT", 287013, true)
  runTickers(5)
end)

step("your own auction house buys are saved for the app (not demand)", function()
  -- (H2) the game names what was bought: COMMODITY_PURCHASED (item, how many) and ITEM_PURCHASED
  -- (item), from our Buy or Blizzard's; a bid on the last item searched is no clue to what was bought
  WoWGoldFinderDB.ahBuys = nil
  C_AuctionHouse.ConfirmCommoditiesPurchase(2589, 20)
  fire("COMMODITY_PURCHASE_SUCCEEDED")
  fire("COMMODITY_PURCHASED", 2589, 20)
  C_AuctionHouse.ConfirmCommoditiesPurchase(2592, 5)
  fire("COMMODITY_PURCHASE_FAILED")                  -- not bought: not saved
  fire("ITEM_SEARCH_RESULTS_UPDATED", { itemID = 4306 }) -- (searched last, but not what was bought)
  C_AuctionHouse.PlaceBid(77, 5000)
  fire("AUCTION_HOUSE_PURCHASE_COMPLETED", 77)
  fire("ITEM_PURCHASED", 15215)
  local b = WoWGoldFinderDB.ahBuys or {}
  if #b ~= 2 then error("saved " .. #b .. " buys, wanted 2") end
  if b[1].item ~= 2589 or b[1].qty ~= 20 or not b[1].ts or not b[1].house then error("commodity buy saved wrong") end
  if b[2].item ~= 15215 or b[2].qty ~= 1 then error("gear buy saved wrong: " .. tostring(b[2].item)) end
end)

-- where a region sits, from the anchors and sizes the stubs recorded: left, right, top, bottom with
-- the root's top-left at 0, 0 (y is negative going down). A text is as wide as its words (or its
-- anchors) and as tall as its lines, wrapped to its width unless it's a one-line text.
local HPART = { TOPLEFT = "L", LEFT = "L", BOTTOMLEFT = "L", TOPRIGHT = "R", RIGHT = "R", BOTTOMRIGHT = "R" }
local VPART = { TOPLEFT = "T", TOP = "T", TOPRIGHT = "T", BOTTOMLEFT = "B", BOTTOM = "B", BOTTOMRIGHT = "B" }
local function oneLineText(fs) return fs._wrap == false or fs._maxLines == 1 end
local function lineHeight(fs) return FONT_H[fontSize(fs.font)] + (fs._spacing or 0) end
-- the lines a text needs at a width (wrapped unless it's a one-line text), and the lines it shows
local function neededLines(fs, width)
  local text = plainText(fs.text)
  if text == "" then return 1 end
  local n = 0
  for line in (text .. "\n"):gmatch("(.-)\n") do
    local lw = #line * FONT_W[fontSize(fs.font)]
    n = n + ((oneLineText(fs) or not width or width <= 0) and 1 or math.max(1, math.ceil(lw / width)))
  end
  return n
end
local function textLines(fs, width)
  if oneLineText(fs) then return 1 end
  local n = neededLines(fs, width)
  if fs._maxLines and fs._maxLines > 0 then n = math.min(n, fs._maxLines) end
  return n
end
-- a text's height: its lines at its width (as the game wraps it)
function Frame:GetStringHeight()
  if self.kind ~= "fs" then return 0 end
  return textLines(self, rawget(self, "_w")) * lineHeight(self)
end
local fixedHeight = setmetatable({}, { __mode = "k" })  -- texts whose height is set (not their lines')
local function boxer(root, W, H)
  local cache = {}
  local function box(r)
    if r == root then return 0, W, 0, -H end
    local c = cache[r]
    if c then return c[1], c[2], c[3], c[4] end
    local L, R, C, T, B, M
    for point, a in pairs(r._points or {}) do
      if not a.rel then error("anchored to nothing: " .. tostring(r.text or r.kind)) end
      local l, rr, t, b = box(a.rel)
      local hp, vp = HPART[a.relPoint], VPART[a.relPoint]
      local x = (hp == "L" and l or hp == "R" and rr or (l + rr) / 2) + a.x
      local y = (vp == "T" and t or vp == "B" and b or (t + b) / 2) + a.y
      local mh, mv = HPART[point], VPART[point]
      if mh == "L" then L = x elseif mh == "R" then R = x else C = x end
      if mv == "T" then T = y elseif mv == "B" then B = y else M = y end
    end
    if not (L or R or C) or not (T or B or M) then error("not placed: " .. tostring(r.text or r.kind)) end
    local isText = r.kind == "fs"
    local w = r._w
    if not w then
      if L and R then w = R - L elseif isText then w = r:GetUnboundedStringWidth() else w = 400 end
    end
    L = L or (R and R - w) or (C - w / 2)
    R = R or L + w
    local h = r._h
    if h or (T and B) then fixedHeight[r] = true end
    if not h then
      if T and B then h = T - B
      elseif isText then h = textLines(r, R - L) * lineHeight(r)
      else h = 300 end
    end
    T = T or (B and B + h) or (M + h / 2)
    B = B or T - h
    cache[r] = { L, R, T, B }
    return L, R, T, B
  end
  return box
end

absBox = function(r)
  return boxer(UIParent, rawget(UIParent, "_w") or 1920, rawget(UIParent, "_h") or 1080)(r)
end

local function visible(r, root)
  while r and r ~= root do
    if r.shown == false then return false end
    r = r.parent
  end
  return true
end

-------------------------------------------------------------------------------
-- the layout check: every visible control, text line, model and list in a window or page.
-- Fails when two of them overlap, one sits outside its page or the window, or a text doesn't fit
-- (a button's label, a one-line text cut short, a fixed-height text with more lines than room).
-------------------------------------------------------------------------------
local MODEL = { PlayerModel = true, DressUpModel = true, ModelScene = true, CinematicModel = true }
local BUTTON = { Button = true, CheckButton = true }
local function isList(r) return (r.kind == "ScrollFrame" or r.isRowBlock) and r.rows ~= nil end  -- (a row block: a list without a scroll of its own)
local function isHover(r) return r.getLines ~= nil end
local function name(r)
  local t = plainText(r.text or (rawget(r, "_fs") and r._fs.text) or "")
  if #t > 40 then t = t:sub(1, 37) .. "..." end
  return string.format("%s%s", r.kind or "?", t ~= "" and (" '" .. t .. "'") or "")
end

-- the leaves under a region: buttons, edit boxes, texts, models and lists (a list is one area)
local function leaves(r, out)
  out = out or {}
  for _, k in ipairs(rawget(r, "_kids") or {}) do
    if k.shown ~= false and not isHover(k) then
      -- (a list, or a scrolling text, is one area: what's in it scrolls)
      if BUTTON[k.kind] or k.kind == "EditBox" or MODEL[k.kind] or isList(k) or k.scrolls or k.kind == "fs" or k.isPortrait then
        out[#out + 1] = k
      else
        leaves(k, out)
      end
    end
  end
  return out
end

-- the part of a text's box its words take up (by its justification)
local function inked(fs, L, R, T, B)
  local tw = fs:GetUnboundedStringWidth()
  if tw >= R - L or textLines(fs, R - L) > 1 then return L, R, T, B end
  local j = fs._justH or "CENTER"
  if j == "LEFT" then return L, L + tw, T, B end
  if j == "RIGHT" then return R - tw, R, T, B end
  local c = (L + R) / 2
  return c - tw / 2, c + tw / 2, T, B
end

local layoutFailures = {}
local function layoutFail(where, msg)
  local key = msg:gsub("%-?%d+", "#")  -- the same problem at another size or in another state: said once
  if layoutFailures[key] then return end
  layoutFailures[key] = true
  fail(where .. ": " .. msg)
end

-- a list's rows: the amount and the badges fit their column, and no text runs into another (a long
-- title or second line ends in "..." by design: the row's tooltip has it all)
local function rowCheck(where, list)
  for _, row in ipairs(list.rows or {}) do
    if row.shown ~= false and row._w then
      local box = boxer(row, row._w, row._h or 38)
      local seen = {}
      for _, fs in ipairs({ row.left, row.right, row.badge }) do
        local text = plainText(fs.text)
        if fs.shown ~= false and text ~= "" then
          local ok, L, R, T, B = pcall(box, fs)
          if ok then
            if (fs == row.right or fs == row.badge) and fs:GetUnboundedStringWidth() > R - L + 1 then
              layoutFail(where, string.format("list row %s: %s is cut short (%d px of text in %d)", name(row.left), name(fs),
                fs:GetUnboundedStringWidth(), R - L))
            end
            L, R, T, B = inked(fs, L, R, T, B)
            for _, o in ipairs(seen) do
              if L < o[2] - 0.5 and o[1] < R - 0.5 and B < o[3] - 0.5 and o[4] < T - 0.5 then
                layoutFail(where, string.format("list row %s: %s overlaps %s", name(row.left), name(fs), name(o[5])))
              end
            end
            seen[#seen + 1] = { L, R, T, B, fs }
          end
        end
      end
    end
  end
end

-- a creature's Drops (6 Dec: on Farming some drops were one-line rows and some had their amount in
-- a right-hand column cut short, "31% of kills, 9..."): every row alike, the shared list row with
-- its name, the gold an hour and its chance as the tag, the rest on hover; all of it whole, the
-- name too, at any size
local function dropRows(where, list)
  local n = 0
  for _, row in ipairs(list.rows or {}) do
    if row.shown ~= false and row._w and not row.isHeader then
      n = n + 1
      local label = plainText(row.left.text)
      if plainText(row.right.text) == "" or row.badge.shown == false or not plainText(row.badge.text):find("^[%d%.]+%%$") then
        layoutFail(where, string.format("drop row '%s' should show the gold an hour and its chance (it shows '%s', '%s')", label,
          plainText(row.right.text), row.badge.shown ~= false and plainText(row.badge.text) or ""))
      end
      local box = boxer(row, row._w, row._h or 24)
      for _, fs in ipairs({ row.left, row.right, row.badge }) do
        if fs.shown ~= false and plainText(fs.text) ~= "" then
          local ok, L, R = pcall(box, fs)
          local need = fs:GetUnboundedStringWidth()
          if ok and need > R - L + 1 then
            layoutFail(where, string.format("drop row '%s': %s is cut short (%d px of text in %d)", label, name(fs), need, R - L))
          end
        end
      end
      if n <= 3 then
        GameTooltip.lines = {}
        row.scripts.OnEnter(row)
        local tip = table.concat(GameTooltip.lines or {}, "\n")
        if not tip:find("its chance a kill", 1, true) or not tip:find(" a kill", 1, true) then
          layoutFail(where, string.format("drop row '%s': its hover should say its chance and its gold a kill: %s", label, tip))
        end
      end
    end
  end
  if n == 0 then layoutFail(where, "no drop rows to check") end
  return n
end

-- check(where, root, W, H, area): area(r) gives the box a leaf must stay in (default: the root)
local function layoutCheck(where, root, W, H, area)
  local box = boxer(root, W, H)
  local seen = {}
  for _, r in ipairs(leaves(root)) do
    local ok, L, R, T, B = pcall(box, r)
    if not ok then
      layoutFail(where, name(r) .. ": " .. tostring(L))
    elseif R - L > 0.5 and T - B > 0.5 then
      local text = r.kind == "fs" and plainText(r.text) or nil
      if not (text and text:match("^%s*$")) then
        local al, ar, at, ab = 0, W, 0, -H
        if area then al, ar, at, ab = area(r, box) end
        if text then
          -- a one-line text longer than its box is cut short; a fixed-height one can lose lines
          local anchoredW = r._points and ((r._points.LEFT or r._points.TOPLEFT or r._points.BOTTOMLEFT)
            and (r._points.RIGHT or r._points.TOPRIGHT or r._points.BOTTOMRIGHT))
          if (anchoredW or r._w) and oneLineText(r) and r:GetUnboundedStringWidth() > R - L + 1 then
            layoutFail(where, string.format("%s is cut short (%d px of text in %d)", name(r), r:GetUnboundedStringWidth(), R - L))
          end
          if not oneLineText(r) and r._maxLines and r._maxLines > 0 and neededLines(r, R - L) > r._maxLines then
            layoutFail(where, string.format("%s is cut short (needs %d lines, shows %d)", name(r), neededLines(r, R - L), r._maxLines))
          end
          if not oneLineText(r) and fixedHeight[r] and textLines(r, R - L) * lineHeight(r) > T - B + 1 then
            layoutFail(where, string.format("%s has more lines than room (%d lines in %d px)", name(r), textLines(r, R - L), T - B))
          end
          L, R, T, B = inked(r, L, R, T, B)
        elseif BUTTON[r.kind] then
          local fs = rawget(r, "_fs")
          local label = fs and fs.text or r.text
          if label and plainText(label) ~= "" then
            local tw = measure(label, fs and fs.font or "GameFontNormal")
            local room = (R - L) - (fs and 4 or 16)
            if fs and fs._points and (fs._points.LEFT or fs._points.TOPLEFT) and (fs._points.RIGHT or fs._points.TOPRIGHT) then
              local okf, fl, fr = pcall(box, fs)
              if okf then room = fr - fl end
            end
            if tw > room + 0.5 then
              layoutFail(where, string.format("%s: its label doesn't fit (%d px of text, room for %d)", name(r), tw, room))
            end
          end
        end
        -- (the close button sits on the window's corner, like Blizzard's)
        if r.template ~= "UIPanelCloseButton" and (L < al - 0.5 or R > ar + 0.5 or T > at + 0.5 or B < ab - 0.5) then
          layoutFail(where, string.format("%s (%d to %d, %d to %d) is outside its area (%d to %d, %d to %d)",
            name(r), L, R, T, B, al, ar, at, ab))
        end
        seen[#seen + 1] = { L, R, T, B, r }
        if isList(r) then rowCheck(where, r) end
      end
    end
  end
  for i = 1, #seen do
    for j = i + 1, #seen do
      local a, b = seen[i], seen[j]
      if a[1] < b[2] - 0.5 and b[1] < a[2] - 0.5 and a[4] < b[3] - 0.5 and b[4] < a[3] - 0.5 then
        layoutFail(where, string.format("%s (%d to %d, %d to %d) overlaps %s (%d to %d, %d to %d)",
          name(a[5]), a[1], a[2], a[3], a[4], name(b[5]), b[1], b[2], b[3], b[4]))
      end
    end
  end
  return #seen
end

-- the main window: the header and tabs stay in the window, a page's things stay in the page
local scrollsChecked = 0
local detailsChecked = 0  -- (detail views checked for the shared layout)
local function checkMain(where)
  local f = ns.main
  local W, H = f:GetWidth(), f:GetHeight()
  local pageOf = {}
  for key, p in pairs(f.pages) do pageOf[p] = key end
  local function area(r, box)
    local x = r
    while x and x ~= f do
      if pageOf[x] then return box(x) end
      x = x.parent
    end
    return 0, W, 0, -H
  end
  local ok = layoutCheck(string.format("%s at %dx%d", where, W, H), f, W, H, area)
  -- what scrolls (Settings' switches, a row's details): checked inside its own box, and only as
  -- wide as the part it scrolls in (it scrolls up and down, never sideways)
  local function scrolled(r, out)
    for _, k in ipairs(rawget(r, "_kids") or {}) do
      if k.shown ~= false and not isHover(k) then
        if k.scrolls and rawget(k, "child") then out[#out + 1] = k
        elseif not isList(k) then scrolled(k, out) end
      end
    end
    return out
  end
  for _, sc in ipairs(scrolled(f, {})) do
    local c = sc.child
    local cw, sw = c:GetWidth(), sc:GetWidth()
    if cw > sw + 0.5 then layoutFail(where, string.format("what scrolls in %s is wider than its part (%d px in %d)", name(sc), cw, sw)) end
    layoutCheck(string.format("%s (scrolling part) at %dx%d", where, W, H), c, cw, c:GetHeight())
    scrollsChecked = scrollsChecked + 1
  end
  return ok
end

-- the choices on a page you can switch between (views, chips, sorts, filters): each option is a
-- state of the page to check
local function stateControls(root, out)
  out = out or {}
  for _, k in ipairs(rawget(root, "_kids") or {}) do
    if k.shown ~= false and not isHover(k) and not isList(k) then
      if k.buttons and k.seg then out[#out + 1] = { kind = "choice", c = k }
      elseif k.options and k.button then out[#out + 1] = { kind = "cycle", c = k }
      elseif k.tick and k.Update then out[#out + 1] = { kind = "toggle", c = k }
      elseif k.button and k.button.knob then out[#out + 1] = { kind = "switch", c = k }
      elseif not BUTTON[k.kind] then stateControls(k, out) end
    end
  end
  return out
end

local function deepCopy(v)
  if type(v) ~= "table" then return v end
  local o = {}
  for k, x in pairs(v) do o[k] = deepCopy(x) end
  return o
end

-- tooltips: every tooltip on a page (rows, hovers, buttons) fits on the smallest screen (1024x768
-- UI units): no line wider than the screen, not taller than it. A line added with wrap=true wraps
-- at the tooltip's width (the widest unwrapped line, or about 300 px); the others don't wrap.
local TIP_WRAP, TIP_MAX_W, TIP_MAX_H = 300, 1000, 740
local tipsSeen = { n = 0, text = {} }
local function hoverAll(where, root)
  local lines
  local fields = { "SetOwner", "SetText", "AddLine", "AddDoubleLine", "SetItemByID", "Show" }
  local keep = {}
  for _, k in ipairs(fields) do keep[k] = rawget(GameTooltip, k) end
  GameTooltip.SetOwner = function() lines = {} end
  GameTooltip.SetText = function(_, t, _, _, _, _, wrap) lines[#lines + 1] = { tostring(t or ""), wrap } end
  GameTooltip.AddLine = function(_, t, _, _, _, wrap) lines[#lines + 1] = { tostring(t or ""), wrap } end
  GameTooltip.AddDoubleLine = function(_, l, r) lines[#lines + 1] = { tostring(l or "") .. "    " .. tostring(r or ""), false } end
  GameTooltip.SetItemByID = function() lines[#lines + 1] = { "(the item's own tooltip)", false } end
  GameTooltip.Show = function()
    if not lines or #lines == 0 then return end
    tipsSeen.n = tipsSeen.n + 1
    local widest, width = 0, 0
    for _, l in ipairs(lines) do
      local w = measure(l[1], "GameFontNormal")
      if l[2] then width = math.max(width, math.min(w, TIP_WRAP)) else widest = math.max(widest, w) end
      tipsSeen.text[#tipsSeen.text + 1] = plainText(l[1])
    end
    width = math.max(width, widest, 1)
    local h = 20
    for _, l in ipairs(lines) do
      for part in (plainText(l[1]) .. "\n"):gmatch("(.-)\n") do
        local w = #part * FONT_W.normal
        h = h + (l[2] and math.max(1, math.ceil(w / width)) or 1) * FONT_H.normal + 2
      end
    end
    local title = plainText(lines[1][1]):sub(1, 40)
    if widest > TIP_MAX_W then layoutFail(where, string.format("tooltip '%s' is wider than the screen (%d px)", title, widest)) end
    if h > TIP_MAX_H then layoutFail(where, string.format("tooltip '%s' is taller than the screen (%d px)", title, h)) end
  end
  local function walk(r)
    for _, k in ipairs(rawget(r, "_kids") or {}) do
      if k.shown ~= false then
        if k.scripts and k.scripts.OnEnter then
          lines = nil
          local ok, e = pcall(k.scripts.OnEnter, k)
          if not ok then layoutFail(where, name(k) .. " hover: " .. tostring(e)) end
        end
        walk(k)
      end
    end
  end
  walk(root)
  for _, k in ipairs(fields) do rawset(GameTooltip, k, keep[k]) end
end

-- glance, hover, click: a list row is one line (its title, one number, at most one short tag), its
-- tooltip says more, and a click opens its details (with its actions as buttons) or the page's own
-- view of it (an item, a creature). Long texts on a page go into a hover.
local MAX_TITLE, MAX_NUMBER, MAX_TAG, MAX_HINT, MAX_LINE = 60, 16, 18, 64, 140
local function glanceCheck(where, page)
  local function lists(r, out)
    for _, k in ipairs(rawget(r, "_kids") or {}) do
      if k.shown ~= false then
        if isList(k) then out[#out + 1] = k
        elseif not k.scrolls then lists(k, out) end
      end
    end
    return out
  end
  for _, list in ipairs(lists(page, {})) do
    local clicked = 0
    for _, row in ipairs(list.rows) do
      if row.shown ~= false and not row.isHeader then
        local label = plainText(row.left.text):sub(1, 40)
        -- glance: one line
        for _, fs in ipairs(rawget(row, "_kids") or {}) do
          if fs.kind == "fs" and fs.shown ~= false and fs ~= row.left and fs ~= row.right and fs ~= row.badge and plainText(fs.text) ~= "" then
            layoutFail(where, string.format("row '%s' has a second line: %s", label, plainText(fs.text)))
          end
        end
        for _, x in ipairs({ { row.left, MAX_TITLE, "title" }, { row.right, MAX_NUMBER, "number" }, { row.badge, MAX_TAG, "tag" } }) do
          local t = x[1].shown ~= false and plainText(x[1].text) or ""
          if t:find("\n") or #t > x[2] then layoutFail(where, string.format("row '%s': its %s is too long to glance at (%s)", label, x[3], t)) end
        end
        -- hover: a tooltip with more than the title
        GameTooltip.lines = {}
        row.scripts.OnEnter(row)
        if #(GameTooltip.lines or {}) == 0 then layoutFail(where, string.format("row '%s' has no tooltip", label)) end
        -- click: the details (or the page's own view)
        if clicked < 3 then
          clicked = clicked + 1
          local it = row.data
          if _G.WoWGoldFinderChart then _G.WoWGoldFinderChart:Hide() end
          row.scripts.OnClick(row, "LeftButton")
          if it.opens then
            local cf = _G.WoWGoldFinderChart
            local opened = (cf and cf.shown ~= false)
              or (page.detailFrame and page.detailFrame.shown ~= false and page.listView and page.listView.shown == false)
            if not opened then layoutFail(where, string.format("a click on '%s' didn't open its view", label)) end
            if cf then cf:Hide() end
            if page.detailFrame and page.detailFrame.shown ~= false and page.detailFrame.back then page.detailFrame.back.scripts.OnClick(page.detailFrame.back) end
          else
            local d = rawget(list.parent, "details")
            if not d or d.shown == false then
              layoutFail(where, string.format("a click on '%s' didn't open its details", label))
            else
              if it.onClick and #(d.acts or {}) == 0 then
                layoutFail(where, string.format("'%s' does something on a click, but its details have no button for it", label))
              end
              for _, a in ipairs(d.acts or {}) do
                if not a[1] or a[1] == "" then layoutFail(where, string.format("the details of '%s' have an action with no name", label)) end
              end
              d:Close()
            end
          end
        end
      end
    end
  end
  -- short hints; long lines on a page go into a hover
  local hint = page.hint and page.hint.shown ~= false and plainText(page.hint.text) or ""
  if #hint > MAX_HINT then layoutFail(where, "the hint is too long (" .. #hint .. " characters): " .. hint) end
  local function texts(r)
    for _, k in ipairs(rawget(r, "_kids") or {}) do
      if k.shown ~= false and not isList(k) and not k.scrolls then
        if k.kind == "fs" and k ~= page.hint and #plainText(k.text) > MAX_LINE then
          layoutFail(where, string.format("a long text (%d characters) should be a hover: %s", #plainText(k.text), plainText(k.text):sub(1, 60)))
        end
        texts(k)
      end
    end
  end
  texts(page)
end

-- every state of the shown tab: each option of each choice, cycle, toggle and switch on it (and,
-- with tips, every tooltip in each state)
local TIPS = false
local function sweepTab(key, where)
  local f = ns.main
  local page = f.pages[key]
  local keepS, keepA, keepSub = deepCopy(ns.db.settings), deepCopy(ns.db.appSettings), page.sub
  local n = 0
  local function check(what)
    n = n + 1
    checkMain(where .. " " .. key .. what)
    if TIPS then
      hoverAll(where .. " " .. key .. what, page)
      glanceCheck(where .. " " .. key .. what, page)
    end
  end
  check("")
  local done = {}
  local function sweep()
    for _, sc in ipairs(stateControls(page)) do
      local c = sc.c
      if not done[c] and visible(c, page) then
        done[c] = true
        if sc.kind == "choice" then
          for _, b in ipairs(c.buttons) do
            if visible(c, page) then
              b.scripts.OnClick(b, "LeftButton")
              check(string.format(" [%s]", plainText(b.text)))
              -- a choice that changes the page (Settings' pages) has states of its own
              sweep()
            end
          end
        elseif sc.kind == "cycle" then
          for _ = 1, #c.options do
            if visible(c, page) then
              c.button.scripts.OnClick(c.button, "LeftButton")
              check(string.format(" [%s]", plainText(c.button.text)))
            end
          end
        elseif sc.kind == "toggle" then
          for _ = 1, 2 do
            c.scripts.OnClick(c, "LeftButton")
            check(string.format(" [%s %s]", plainText(c.text), c.pressed and "on" or "off"))
          end
        elseif sc.kind == "switch" then
          for _ = 1, 2 do
            c.button.scripts.OnClick(c.button, "LeftButton")
            check(string.format(" [%s %s]", plainText(c.caption.text), c.on and "on" or "off"))
          end
        end
      end
    end
  end
  sweep()
  ns.db.settings, ns.db.appSettings, page.sub = keepS, keepA, keepSub
  ns.RefreshOpen()
  return n
end

step("quest steps tick themselves: crafting, posting, selling to a vendor (F6)", function()
  local ITEM, MADE = 990101, 990102
  local task = { id = "t:autosteps", kind = "craft", title = "Auto steps", profit = 100, cost = 0, play = 10, verified = true,
    steps = { { ["do"] = "craft", item = MADE, qty = 3, recipe = "Made Thing" },
              { ["do"] = "post", item = MADE, qty = 3, price = 500, house = "home" },
              { ["do"] = "vendor", item = ITEM, qty = 4 } } }
  ns.SetFeature("autoFinish", false)  -- (so it stays to look at; finishing would record a result)
  BAGS[3] = { { itemID = ITEM, stackCount = 4 } }
  ns.Accept(task)
  local q = ns.db.quests[task.id]
  -- crafting: the made items reach your bags
  table.insert(BAGS[3], { itemID = MADE, stackCount = 2 })
  fire("BAG_UPDATE_DELAYED")
  if (q.auto or {})[1] ~= 2 or q.done[1] then error("2 of 3 crafted: " .. tostring((q.auto or {})[1])) end
  local _, prog = ns.StepProgress(q, 1, ns.Count)
  if prog ~= "2/3 crafted" then error("the craft step's progress: " .. tostring(prog)) end
  BAGS[3][2].stackCount = 3
  fire("BAG_UPDATE_DELAYED")
  if not q.done[1] then error("crafting 3 should tick the craft step") end
  -- posting: each auction the auction house makes (from our Post or Blizzard's window: the post
  -- tracker the post log uses too), counted once, with the undercut watch on or off
  local ah = C_AuctionHouse
  local keepPost, keepConfirm, keepItem = ah.PostCommodity, ah.ConfirmPostCommodity, C_Item.GetItemID
  ah.PostCommodity, ah.ConfirmPostCommodity = function() return true end, function() end
  C_Item.GetItemID = function(loc) return loc.item end
  for _, watch in ipairs({ false, true }) do
    ns.SetFeature("undercut", watch)
    q.auto[2], q.done[2] = nil, nil
    fire("AUCTION_HOUSE_SHOW")
    BAGS[3][2].stackCount = 1
    fire("BAG_UPDATE_DELAYED")
    if (q.auto or {})[2] then error("items leaving your bags at the auction house counted as posted") end
    -- 2 that need confirming (a warning, then the same post again): one auction
    ah.PostCommodity({ item = MADE }, 3, 2, 500)
    fire("AUCTION_HOUSE_POST_WARNING")
    ah.ConfirmPostCommodity({ item = MADE }, 3, 2, 500)
    fire("AUCTION_HOUSE_AUCTION_CREATED", 9001)
    fire("AUCTION_HOUSE_AUCTION_CREATED", 9002)  -- (no post waiting: nothing)
    if (q.auto or {})[2] ~= 2 or q.done[2] then error("2 of 3 posted (undercut watch " .. tostring(watch) .. "): " .. tostring((q.auto or {})[2])) end
    ah.PostCommodity({ item = MADE }, 3, 1, 500)
    fire("AUCTION_HOUSE_AUCTION_CREATED", 9003)
    if not q.done[2] or q.auto[2] ~= 3 then error("posting 3 should tick the post step: " .. tostring(q.auto[2])) end
    if not q.done[1] then error("posting the made items un-ticked the craft step") end
    fire("AUCTION_HOUSE_CLOSED")
    BAGS[3][2].stackCount = 3
  end
  table.remove(BAGS[3], 2)
  fire("BAG_UPDATE_DELAYED")
  ah.PostCommodity, ah.ConfirmPostCommodity, C_Item.GetItemID = keepPost, keepConfirm, keepItem
  -- selling to a vendor: at a merchant the item leaves your bags and your money goes up
  fire("MERCHANT_SHOW")
  BAGS[3][1].stackCount = 1
  fire("BAG_UPDATE_DELAYED")
  if (q.auto or {})[3] then error("counted as sold before the money came") end
  MONEY = MONEY + 300
  fire("PLAYER_MONEY")
  if (q.auto or {})[3] ~= 3 or q.done[3] then error("3 of 4 sold: " .. tostring((q.auto or {})[3])) end
  fire("MERCHANT_CLOSED")
  -- away from a merchant, items leaving your bags aren't sales
  BAGS[3][1].stackCount = 0
  MONEY = MONEY + 100
  fire("PLAYER_MONEY")
  fire("BAG_UPDATE_DELAYED")
  if q.done[3] then error("away from a merchant it counted a sale") end
  -- the tracker's hover says it ticks itself
  ns.UpdateTracker()
  ns.Finish(task.id, true)
  BAGS[3] = nil
  MONEY = MONEY - 400
  ns.SetFeature("autoFinish", true)
end)

-- 200 more creatures in the encyclopedia (copies of the Defias Thug, "Pager Rat 1".."Pager Rat 200"),
-- for the pages; fn runs with them, then the encyclopedia is as it was
local function withManyCreatures(fn)
  local B = WoWGoldFinderBestiary
  local keep, keepS = B.mobs, deepCopy(ns.db.settings)
  local mobs = {}
  for npc, s in pairs(keep) do mobs[npc] = s end
  for i = 1, 200 do mobs[90000 + i] = keep[2000]:gsub("^[^|]*", "Pager Rat " .. i) end
  B.mobs = mobs
  local s = ns.db.settings
  s.mobShow, s.mobRank, s.mobQuery, s.mobType, s.mobDrops, s.mobLo, s.mobHi, s.mobSort = "all", "all", "pager rat", nil, nil, nil, nil, "ease"
  local ok, err = pcall(fn)
  B.mobs = keep
  ns.db.settings = keepS
  ns.RefreshOpen()
  if not ok then error(err, 0) end
end

step("pages: 200 creatures, 80 a page; a filter goes back to page 1, a tab switch keeps the page (F8)", function()
  ns.ShowTab("bestiary")
  local page = ns.main.pages.bestiary
  withManyCreatures(function()
    ns.db.settings.pages = nil
    ns.RefreshOpen()
    local pager = page.pager
    if not pager.shown then error("no pager for 200 creatures") end
    if plainText(pager.text.text) ~= "1–80 of 200" then error("page 1 says " .. tostring(pager.text.text)) end
    if shownRows(page.list) ~= 80 then error("page 1 shows " .. shownRows(page.list) .. " rows") end
    if not (page.detail.text or ""):find("^200 creatures at level %d+") then error("the status line: " .. tostring(page.detail.text)) end
    local names = {}
    local function collect()
      for _, r in ipairs(page.list.rows) do
        if r.shown ~= false and r.data then
          local n = plainText(r.data.left)
          if names[n] then error(n .. " on two pages") end
          names[n] = true
        end
      end
    end
    collect()
    if pager.prev.enabled ~= false then error("< should be off on page 1") end
    pager.next.scripts.OnClick(pager.next, "LeftButton")
    if plainText(pager.text.text) ~= "81–160 of 200" then error("page 2 says " .. tostring(pager.text.text)) end
    if shownRows(page.list) ~= 80 then error("page 2 shows " .. shownRows(page.list) .. " rows") end
    collect()
    -- its hover: the page number
    local tip = pager.hover.getLines()
    if not table.concat(tip, "\n"):find("Page 2 of 3") then error("the pager's hover: " .. table.concat(tip, " / ")) end
    -- another tab and back: still page 2
    ns.ShowTab("deals")
    ns.ShowTab("bestiary")
    if plainText(pager.text.text) ~= "81–160 of 200" then error("a tab switch lost the page: " .. tostring(pager.text.text)) end
    pager.next.scripts.OnClick(pager.next, "LeftButton")
    if plainText(pager.text.text) ~= "161–200 of 200" or shownRows(page.list) ~= 40 then error("page 3: " .. tostring(pager.text.text)) end
    if pager.next.enabled ~= false then error("> should be off on the last page") end
    collect()
    local n = 0
    for _ in pairs(names) do n = n + 1 end
    if n ~= 200 then error("the three pages show " .. n .. " creatures, not 200") end
    -- a filter change: back to page 1
    ns.db.settings.mobRank = "normal"
    ns.RefreshOpen()
    if plainText(pager.text.text) ~= "1–80 of 200" then error("a filter change should go back to page 1: " .. tostring(pager.text.text)) end
    -- a search with one page: no pager
    ns.db.settings.mobQuery = "pager rat 17"
    ns.RefreshOpen()
    if pager.shown then error("the pager shows for one page (" .. shownRows(page.list) .. " rows)") end
  end)
end)

-- the XP view with 200 more creatures at level 10: its pages, page by page -> {creature names}, pages
local function xpPages(fp, each)
  ns.db.settings.farmGoal, ns.db.settings.farmLevel = "xp", "10"
  ns.db.settings.pages = nil
  ns.RefreshOpen()
  local pager, n = fp.pager, 0
  repeat
    n = n + 1
    each(n)
    local more = pager.shown and pager.next.enabled ~= false
    if more then pager.next.scripts.OnClick(pager.next, "LeftButton") end
  until not more or n > 30
  return n
end

step("XP view in pages: 40 a page, each creature once, the hover says what the app sends (1.12.1)", function()
  ns.ShowTab("farming")
  local fp = ns.main.pages.farming
  withManyCreatures(function()
    local names, total, pages = {}, nil, 0
    pages = xpPages(fp, function(n)
      if not fp.pager.shown then error("no pager for the XP view with 200 more creatures") end
      local text = plainText(fp.pager.text.text)
      local all = text:match("of ([%d,]+)$")
      if not all then error("the XP pager says " .. text) end
      all = all:gsub(",", "")
      total = tonumber(all)
      local rows = shownRows(fp.list)
      if rows == 0 or rows > 40 then error("XP page " .. n .. " shows " .. rows .. " rows") end
      for _, r in ipairs(fp.list.rows) do
        if r.shown ~= false and r.data then
          local name = plainText(r.data.left)
          if names[name] then error(name .. " on two XP pages") end
          names[name] = true
        end
      end
      if n == 2 then
        local tip = table.concat(fp.pager.hover.getLines(), "\n")
        local sent = 0
        for _ in pairs(d.farming.xp_routes or {}) do sent = sent + 1 end
        if not tip:find("Page 2 of") or not tip:find(string.format("routes for the best %d%%.", sent)) then
          error("the XP pager's hover: " .. tip)
        end
      end
    end)
    local seen = 0
    for _ in pairs(names) do seen = seen + 1 end
    if pages < 5 or seen ~= total then error(string.format("%d XP pages show %d of %s creatures", pages, seen, tostring(total))) end
    if fp.pager.next.enabled ~= false then error("> should be off on the last XP page") end
  end)
  ns.db.settings.farmGoal, ns.db.settings.farmLevel = "gold", nil
  ns.RefreshOpen()
end)

-- everything a details view says, as plain text: its title, the facts beside the picture and each
-- section (a heading with its colon, then its lines; a row as "name: number")
local function detailText(d)
  local parts = { plainText(d.header.title.text), plainText(d.facts.text) }
  for _, sec in ipairs(d.sections.list or {}) do
    if sec.title and sec.title ~= "" then parts[#parts + 1] = plainText(sec.title) .. ":" end
    for _, l in ipairs(sec.lines or {}) do
      parts[#parts + 1] = type(l) == "table" and (plainText(l[1]) .. ": " .. plainText(l[2])) or plainText(l)
    end
  end
  return table.concat(parts, "\n")
end

-- one detail layout (F9, F10): the shared header (the arrow back left of the title, no text Back),
-- the portrait (an item's icon, a creature's model, an icon) shown, the facts beside it
local function detailCheck(where, d, want)
  local h = d.header
  if not (h and h.isDetailHeader) then fail(where .. ": not built with the shared detail header") return end
  if d.back ~= h.back or not h.back.isBack or h.back.action ~= "back" or h.back.shown == false then
    fail(where .. ": the arrow back should be the header's")
  end
  local p = d.portrait
  if not (p and p.isPortrait) or p.shown == false or not p.what then fail(where .. ": no portrait") return end
  if want and p.what ~= want then fail(where .. ": the portrait should be a " .. want .. ", not " .. tostring(p.what)) end
  if p.tex and p.tex.shown == false then fail(where .. ": the portrait has no picture") end
  detailsChecked = detailsChecked + 1
end

-- one creature view on Enemies and Farming (6 Dec: Farming's showed a sword icon, no model, and
-- drop rows of two kinds): the same view, filled the same way, so one creature shows the same
-- sections and its whole drop table on both tabs, a row a drop with its chance's source on hover.
-- Its stats line shows only when the encyclopedia has stats (none yet: nothing shows)
step("one creature view: Enemies and Farming show the same sections and whole drop table", function()
  local f = ns.Main()
  local fp, bp = f.pages.farming, f.pages.bestiary
  if not (fp.detailFrame and fp.detailFrame.isCreatureView and bp.detailFrame and bp.detailFrame.isCreatureView) then
    error("Enemies and Farming should both have the shared creature view")
  end
  local keepS = deepCopy(ns.db.settings)
  -- what a view shows: its title, its facts (line by line), its drop rows
  local function shown(v)
    local facts = {}
    for l in ((v.body.text or "") .. "\n"):gmatch("(.-)\n") do facts[#facts + 1] = plainText(l) end
    local drops = {}
    for _, r in ipairs(v.drops.rows) do
      if r.shown ~= false and r.data then drops[#drops + 1] = r.data end
    end
    return { title = plainText(v.header.title.text), facts = facts, drops = drops }
  end
  -- the lines every creature view has, in this order
  local SECTIONS = { "^Level ", "^Lives in ", "^For you %(level %d+%): ", " an hour: ", "XP", "^Moves seen: " }
  local function sections(where, s)
    local at = 0
    for _, pat in ipairs(SECTIONS) do
      local found
      for i = at + 1, #s.facts do if s.facts[i]:find(pat) then found = i break end end
      if not found then error(where .. ": no line like '" .. pat .. "' in its facts (after line " .. at .. "):\n" .. table.concat(s.facts, "\n")) end
      at = found
    end
  end
  local function sameDrops(where, s, m)
    local want = ns.MobDrops(m)
    if #s.drops ~= #want or #want == 0 then error(string.format("%s: %d drop rows, the creature's table has %d", where, #s.drops, #want)) end
    for i, d in ipairs(want) do
      local row = s.drops[i]
      if row.tip ~= d.item or plainText(row.left) ~= plainText(ns.ItemName(d.item)) then error(where .. ": drop " .. i .. " isn't " .. tostring(d.item)) end
      if not (row.badge and row.right and row.tagHelp and row.sub) then error(where .. ": drop " .. i .. " isn't a shared drop row") end
      if not row.sub:find(ns.DropBasis(d), 1, true) then
        error(where .. ": drop " .. i .. "'s hover doesn't say where its chance comes from (" .. ns.DropBasis(d) .. "): " .. row.sub)
      end
    end
  end
  local ok, err = pcall(function()
    -- a Gold row's creature, then the same creature on Enemies
    ns.db.settings.farmGoal, ns.db.settings.farmLevel = "gold", "10"
    ns.ShowTab("farming")
    local row = fp.list.rows[1]
    row.scripts.OnClick(row, "LeftButton")
    local npc = fp.detailFrame.npc
    local m = npc and ns.Mob(npc)
    if not m then error("the Gold row's creature isn't in the encyclopedia") end
    local gold = shown(fp.detailFrame)
    sections("Farming (Gold)", gold)
    sameDrops("Farming (Gold)", gold, m)
    if not table.concat(gold.facts, "\n"):find(plainText(row.data.right):gsub("/h$", "") .. " an hour", 1, true) then
      error("Farming's view should say the row's gold an hour (" .. plainText(row.data.right) .. "): " .. table.concat(gold.facts, " | "))
    end
    if table.concat(gold.facts, "\n"):find("Health", 1, true) then error("a stats line with no stats") end
    -- its stats line, once the encyclopedia has them
    m.health, m.mana = 1234, 0
    ns.RefreshOpen()
    local withStats = shown(fp.detailFrame)
    m.health, m.mana = nil, nil
    if withStats.facts[2] ~= "Health 1,234." then error("the stats line should follow the level line: " .. tostring(withStats.facts[2])) end
    -- the app's estimate says "about"; what you read in game at its level replaces it
    m.health, m.mana, m.healthEst = 1902, 300, true
    ns.RefreshOpen()
    local about = shown(fp.detailFrame).facts[2]
    ns.db.mobStats = ns.db.mobStats or {}
    local keepStats = ns.db.mobStats[npc]
    ns.db.mobStats[npc] = { [m.max] = "2473.0" }
    ns.RefreshOpen()
    local mine = shown(fp.detailFrame).facts[2]
    ns.db.mobStats[npc] = keepStats
    m.health, m.mana, m.healthEst = nil, nil, nil
    if about ~= "Health about 1,902, mana 300." or mine ~= "Health 2,473." then
      error("stats: the estimate says about, yours replaces it: " .. tostring(about) .. " / " .. tostring(mine))
    end
    fp.detailFrame.back.scripts.OnClick(fp.detailFrame.back)
    ns.ShowCreature(npc)
    local enemy = shown(bp.detailFrame)
    sections("Enemies", enemy)
    sameDrops("Enemies", enemy, m)
    if enemy.title ~= gold.title then error("the two views' titles: " .. enemy.title .. " / " .. gold.title) end
    bp.detailFrame.back.scripts.OnClick(bp.detailFrame.back)
    -- an XP row's creature
    ns.db.settings.farmGoal = "xp"
    ns.ShowTab("farming")
    row = fp.list.rows[1]
    row.scripts.OnClick(row, "LeftButton")
    local xm = ns.Mob(fp.detailFrame.npc)
    local xp = shown(fp.detailFrame)
    sections("Farming (XP)", xp)
    sameDrops("Farming (XP)", xp, xm)
    fp.detailFrame.back.scripts.OnClick(fp.detailFrame.back)
  end)
  ns.db.settings = keepS
  f:Hide()
  if not ok then error(err, 0) end
end)

-- a drop's details open over a creature (6 Dec: through a loading screen with the window open, the
-- Enemies list came back under a drop's details). A zone change, a refresh or a resize keeps the
-- drop's details alone on the page; another tab and back, or the arrow back, returns to the creature.
step("creature view: a drop's details stay alone through a zone change, a refresh, a resize and a tab switch", function()
  local f = ns.Main()
  local keepS, W, H = deepCopy(ns.db.settings), f:GetWidth(), f:GetHeight()
  local ok, err = pcall(function()
    -- which of the page's three states shows: its list, the creature, a drop's details
    local function only(where, page, want)
      local view = page.detailFrame
      local d = rawget(view, "details")
      local states = { list = page.listView.shown ~= false, creature = view.shown ~= false, drop = d ~= nil and d.shown ~= false }
      for k, on in pairs(states) do
        if on ~= (k == want) then error(string.format("%s: the %s is %s (only the %s should show)", where, k, on and "shown" or "hidden", want)) end
      end
    end
    local function openDrop(where, page)
      local r = page.detailFrame.drops.rows[1]
      if not (r and r.data and r.shown ~= false) then error(where .. ": no drop row to open") end
      r.scripts.OnClick(r, "LeftButton")
      only(where .. ", a drop open", page, "drop")
    end
    local function farmRow(goal)
      return function()
        ns.db.settings.farmGoal, ns.db.settings.farmLevel = goal, "10"
        ns.ShowTab("farming")
        local r = f.pages.farming.list.rows[1]
        r.scripts.OnClick(r, "LeftButton")
      end
    end
    for _, c in ipairs({ { "Enemies", "bestiary", function() ns.ShowCreature(2000) end },
                         { "Farming (Gold)", "farming", farmRow("gold") }, { "Farming (XP)", "farming", farmRow("xp") } }) do
      local where, page = c[1], f.pages[c[2]]
      f:Show()
      c[3]()
      only(where, page, "creature")
      openDrop(where, page)
      fire("ZONE_CHANGED_NEW_AREA")  -- (every loading screen)
      only(where .. ", after a zone change", page, "drop")
      ns.RefreshOpen()
      only(where .. ", after a refresh", page, "drop")
      f:SetSize(800, 600)
      f:Layout()
      only(where .. ", after a resize", page, "drop")
      checkMain(where .. ", a drop open")
      f:SetSize(W, H)
      f:Layout()
      ns.ShowTab("deals")
      ns.ShowTab(c[2])
      only(where .. ", another tab and back", page, "creature")
      openDrop(where .. " again", page)
      local d = rawget(page.detailFrame, "details")
      d.back.scripts.OnClick(d.back)
      only(where .. ", the arrow back", page, "creature")
      page.detailFrame.back.scripts.OnClick(page.detailFrame.back)
      only(where .. ", the arrow back to the list", page, "list")
    end
  end)
  ns.db.settings = keepS
  f:SetSize(W, H)
  f:Layout()
  f:Hide()
  if not ok then error(err, 0) end
end)

local SIZES = { { 620, 480 }, { 800, 600 }, { 1000, 700 }, { 1400, 1100 }, { 1920, 1080, full = true }, { 2560, 1440, full = true } }

-- sets the main window to a size (or fullscreen on a screen that size) and lays it out
local function sizeMain(s)
  local f = ns.Main()
  if s.full then
    UIParent:SetSize(s[1], s[2])
    ns.SetFullscreen(true)
  else
    if f.fullscreen then ns.SetFullscreen(false) end
    f:SetSize(s[1], s[2])
    f.scripts.OnSizeChanged(f)
  end
  return f
end

-- a row's details that shows an item (any tab: a creature's drop, a deal, a craft, the AH panel) show
-- the item's own as its item view does, built by the same functions: its text under the row's facts,
-- then Used in and Drops in under the row's own sections, with the same rows, clicks and hovers.
-- What they show is the app's API's, row by row (printed for the pipeline test to compare)
local function detailParts(d)
  local out, order = {}, {}
  for _, p in ipairs(d.itemParts or {}) do
    if p.spec and p.head.shown ~= false then
      local rows = {}
      for _, r in ipairs(p.rows.rows) do if r.shown ~= false and r.data then rows[#rows + 1] = r end end
      out[p.spec.key] = { head = p.head, block = p.rows, rows = rows }
      order[#order + 1] = p.spec.key
    end
  end
  return out, order
end
local function detailDesc(d)
  local out = {}
  for _, fs in ipairs(d.descLines or {}) do if fs.shown ~= false and plainText(fs.text or "") ~= "" then out[#out + 1] = fs end end
  return out
end
local function rowLine(r)
  return plainText(r.left.text or "") .. "|" .. plainText(r.right.text or "") .. "|" .. plainText(r.badge.shown ~= false and r.badge.text or "")
end
local function showAllRows(d)
  for _ = 1, 4 do
    local more
    for _, part in pairs((detailParts(d))) do
      for _, r in ipairs(part.rows) do if plainText(r.left.text or ""):find("^%+%d+ more") then more = r end end
    end
    if not more then return end
    more.scripts.OnClick(more, "LeftButton")
  end
end

step("a row's details that shows an item: its text, Used in and Drops in, the item view's rows and clicks", function()
  local f = ns.Main()
  local mp = f.pages.market
  local iv = WoWGoldFinderData.itemview
  local cf = _G.WoWGoldFinderChart
  ns.ShowTab("market")
  local function open(id, row)
    return ns.OpenDetails(mp.list, row or { left = ns.AppItemName(id), right = "1g 2s", item = id,
      tip = { ns.AppItemName(id), "A line of the row's own.", "", "Its own section:", "Name: 12" } })
  end
  -- the item view's rows of a section, as text
  local function chartRows(id, key)
    ns.OpenChart(ns.ChartKey(id))
    local out = {}
    for _, s in ipairs(cf.secs) do
      if s.key == key then for _, r in ipairs(s.list.rows) do if r.shown ~= false and r.data then out[#out + 1] = rowLine(r) end end end
    end
    cf:Hide()
    return table.concat(out, "\n")
  end
  -- Copper Bar: the row's facts first, its own sections, then Used in and Drops in, the item view's rows
  local d = open(2840)
  if d.shown == false or mp.list.parent.shown ~= false then error("the details should replace the list") end
  if not plainText(d.facts.text or ""):find("^1g 2s") then error("the row's own number should come first: " .. plainText(d.facts.text or "")) end
  local parts, order = detailParts(d)
  if table.concat(order, ",") ~= "usedin,dropsin" then error("a row's details for an item: Used in, then Drops in, got " .. table.concat(order, ",")) end
  if plainText(parts.usedin.head.text) ~= "Used in" or plainText(parts.dropsin.head.text) ~= "Drops in" then error("the sections' headings") end
  local lines = {}
  for _, r in ipairs(parts.usedin.rows) do lines[#lines + 1] = rowLine(r) end
  if #lines == 0 or table.concat(lines, "\n") ~= chartRows(2840, "usedin") then
    error("Used in in a row's details should be the item view's rows:\n" .. table.concat(lines, "\n") .. "\n--\n" .. chartRows(2840, "usedin"))
  end
  -- under the row's own sections, every one of them
  local body = d.body
  local box = boxer(body, body:GetWidth(), body:GetHeight())
  local _, _, headT = box(parts.usedin.head)
  for _, list in pairs(d.sections.pool) do
    for _, fs in ipairs(list) do
      if fs.shown ~= false and plainText(fs.text or "") ~= "" then
        local _, _, _, b = box(fs)
        if headT > b + 0.5 then error("Used in should come after the row's own sections ('" .. plainText(fs.text) .. "')") end
      end
    end
  end
  -- the heading's hover: what it shows
  GameTooltip.lines, GameTooltip.text = {}, nil
  parts.usedin.head.hover.scripts.OnEnter(parts.usedin.head.hover)
  if not plainText(GameTooltip.text or ""):find("Used in", 1, true) then error("the Used in heading has no hover") end
  -- a row's hover is the item view's (no "Click: details" on a row whose click opens nothing)
  GameTooltip.lines, GameTooltip.text = {}, nil
  parts.usedin.rows[1].scripts.OnEnter(parts.usedin.rows[1])
  local hov = plainText((GameTooltip.text or "") .. "\n" .. table.concat(GameTooltip.lines or {}, "\n"))
  if not hov:find("Learn it: ", 1, true) or not hov:find("Click: its item view", 1, true) then error("Used in hover in a row's details: " .. hov) end
  -- a click on a recipe opens the item it makes
  local uses = ns.UsedIn(2840)
  parts.usedin.rows[1].scripts.OnClick(parts.usedin.rows[1], "LeftButton")
  if cf.shown == false or cf.itemID ~= uses[1].made then error("a click on Used in in a row's details should open the item it makes") end
  cf:Hide()
  -- Copper Ore: its text under the facts (the game's flavor line), its hover the item's tooltip; a node
  -- row opens Gathering
  d = open(2770)
  local desc = detailDesc(d)
  if #desc ~= 1 or plainText(desc[1].text) ~= '"Raw copper, mined from the earth."' then error("the item's text should be under the row's facts") end
  local _, _, _, factsB = boxer(d.body, d.body:GetWidth(), d.body:GetHeight())(d.facts)
  local _, _, descT = boxer(d.body, d.body:GetWidth(), d.body:GetHeight())(desc[1])
  if descT > factsB + 0.5 then error("the item's text should come under the row's facts") end
  GameTooltip:Hide()
  desc[1].hover.scripts.OnEnter(desc[1].hover)
  if not GameTooltip.shown then error("the item's text in a row's details should hover the item's tooltip") end
  local node
  for _, r in ipairs(detailParts(d).dropsin.rows) do if r.data.drop and r.data.drop.kind == "mining" then node = r end end
  if not node then error("Copper Ore's details should list its veins") end
  node.scripts.OnClick(node, "LeftButton")
  if f.pages.gathering.shown == false or d.shown ~= false then error("a node row in a row's details should open Gathering") end
  -- Linen Cloth: a creature row opens it in Enemies
  ns.ShowTab("market")
  d = open(2589)
  local lines2 = {}
  for _, r in ipairs(detailParts(d).dropsin.rows) do lines2[#lines2 + 1] = rowLine(r) end
  if table.concat(lines2, "\n") ~= chartRows(2589, "dropsin") then error("Drops in in a row's details should be the item view's rows") end
  local creature
  for _, r in ipairs(detailParts(d).dropsin.rows) do if r.data.opens and r.data.drop and r.data.drop.npc then creature = r break end end
  creature.scripts.OnClick(creature, "LeftButton")
  local bp = f.pages.bestiary
  if not (bp.shown ~= false and bp.detailFrame.shown ~= false) or d.shown ~= false then error("a creature row in a row's details should open it in Enemies") end
  bp.detailFrame.back.scripts.OnClick(bp.detailFrame.back)
  -- a row with nothing of its own to open (a chest): its hover only, no details in details
  ns.ShowTab("market")
  d = open(900010)
  local chest
  for _, r in ipairs(detailParts(d).dropsin.rows) do if not r.data.opens and r.data.drop then chest = r end end
  if not chest then error("the rare pattern's details should have a chest row with nothing to open") end
  GameTooltip.lines, GameTooltip.text = {}, nil
  chest.scripts.OnEnter(chest)
  hov = plainText(table.concat(GameTooltip.lines or {}, "\n"))
  if hov:find("Click:", 1, true) then error("a row in a row's details that opens nothing shouldn't offer a click: " .. hov) end
  chest.scripts.OnClick(chest, "LeftButton")
  if d.shown == false or rawget(d, "details") then error("a click on a row with nothing to open should leave the details as they are") end
  -- a long list ends in "+N more": a click shows it all, here; another item and back: short again
  local keepUsed = iv.usedin
  iv.usedin = { p = { "Enchanting", "Tailoring" }, mine = { [2] = true }, shown = keepUsed.shown,
    w = { "Trainer: Someone, Stormwind City", "Learned with the profession" }, r = {} }
  iv.usedin.r[990101] = "|Enchant Bracer - Minor Health|1|~1|2||2589.1;10940.1|1"
  for i = 2, 8 do iv.usedin.r[990100 + i] = "2996||2|~" .. (i * 10) .. "|" .. (i % 2 + 1) .. "||2589." .. i .. ";2320.1|1" end
  d = open(2589)
  local u = detailParts(d).usedin.rows
  if #u ~= 6 or not plainText(u[6].left.text or ""):find("+3 more", 1, true) then error("8 recipes in a row's details: 5 rows and '+3 more', got " .. #u) end
  local h0 = d.body:GetHeight()
  u[6].scripts.OnClick(u[6], "LeftButton")
  if d.shown == false or #detailParts(d).usedin.rows ~= 8 then error("'+3 more' in a row's details should show all 8 there") end
  if d.body:GetHeight() <= h0 then error("the details should grow with the list") end
  open(2840)
  d = open(2589)
  if #detailParts(d).usedin.rows ~= 6 then error("another item shouldn't keep the list shown in full") end
  iv.usedin = keepUsed
  -- the text, drawn when the game has loaded the item; a line the game hides is shown, never kept
  UNCACHED[990004], TOOLTIP_TEXT[990004] = true, { { 45, "Equip: Increases your lockpicking skill slightly." } }
  d = open(990004)
  if #detailDesc(d) > 0 and plainText(detailDesc(d)[1].text):find("lockpicking", 1, true) then error("text before the game has loaded the item") end
  UNCACHED[990004] = nil
  fire("ITEM_DATA_LOAD_RESULT", 990004, true)
  if not (detailDesc(d)[1] and plainText(detailDesc(d)[1].text):find("lockpicking", 1, true)) then error("a row's details should draw the item's text when it loads") end
  local SECRET, keepSecret = "Use: A hidden line.", issecretvalue
  issecretvalue = function(v) return v == SECRET end
  TOOLTIP_TEXT[990005] = { { 44, SECRET } }
  local keepTexts = ns.db.texts and ns.db.texts[990005]
  d = open(990005)
  issecretvalue = keepSecret
  if not (detailDesc(d)[1] and detailDesc(d)[1].text == SECRET) then error("a secret line should be shown in a row's details") end
  if ns.db.texts and ns.db.texts[990005] ~= keepTexts then error("a secret line was kept for the app") end
  TOOLTIP_TEXT[990004], TOOLTIP_TEXT[990005], ns.db.texts[990004] = nil, nil, nil
  -- a row that isn't an item: none of it
  d = open(nil, { left = "Probe", icon = "gold", tip = { "Probe" } })
  if next((detailParts(d))) or #detailDesc(d) > 0 then error("a row that isn't an item shouldn't show an item's sections") end
  if not plainText(d.facts.text or ""):find("Nothing more to show", 1, true) then error("an empty row's details should say so") end
  d.back.scripts.OnClick(d.back)
  -- the API's, row by row: every item with a section, its lists in full (printed for the pipeline test)
  local out = {}
  for _, id in ipairs(itemViewIds()) do
    d = open(id)
    local more = {}
    for key, part in pairs((detailParts(d))) do
      local last = part.rows[#part.rows]
      more[key] = last and tonumber(plainText(last.left.text or ""):match("^%+(%d+) more")) or 0
    end
    showAllRows(d)
    local p = detailParts(d)
    for _, key in ipairs({ "usedin", "dropsin" }) do
      local t = { "ITEMVIEW", "details-" .. key, id, more[key] or 0 }
      for _, r in ipairs(p[key] and p[key].rows or {}) do
        local tip = {}
        for _, l in ipairs(type(r.data.tip) == "table" and r.data.tip or {}) do tip[#tip + 1] = plainText(l) end
        t[#t + 1] = rowLine(r) .. "|" .. table.concat(tip, "~")
      end
      out[#out + 1] = table.concat(t, "\t")
    end
    local t = { "ITEMVIEW", "details-desc", id }
    local rows = ns.ItemDescRows(id, 3)
    t[#t + 1] = (rows[1] and rows[1].itemTip) and "game" or (rows[1] and "facts" or "none")
    for _, fs in ipairs(detailDesc(d)) do t[#t + 1] = plainText(fs.text) end
    out[#out + 1] = table.concat(t, "\t")
  end
  real_print(table.concat(out, "\n"))
  d.back.scripts.OnClick(d.back)
  -- Farming and Enemies: a drop's details over a creature show its item's sections; the page's hint
  -- says what shows (no "drag the model" without a model), and the creature's again on the way back
  local DRAG = "Drag to turn the model, wheel to zoom."
  local keepS = { ns.db.settings.farmGoal, ns.db.settings.farmLevel }
  ns.db.settings.farmGoal, ns.db.settings.farmLevel = "gold", "10"
  for _, tab in ipairs({ "farming", "bestiary" }) do
    ns.ShowTab(tab)
    local page = f.pages[tab]
    local row = page.list.rows[1]
    row.scripts.OnClick(row, "LeftButton")
    local view = page.detailFrame
    if view.shown == false then error(tab .. ": the creature view didn't open") end
    if plainText(page.hint.text or "") ~= DRAG then error(tab .. ": the creature's hint: " .. plainText(page.hint.text or "")) end
    local drop
    for _, r in ipairs(view.drops.rows) do if r.shown ~= false and r.data and not r.data.opens and type(r.data.tip) == "number" then drop = r break end end
    if not drop then error(tab .. ": no drop row to open") end
    drop.scripts.OnClick(drop, "LeftButton")
    local dd = rawget(view, "details")
    if not dd or dd.shown == false then error(tab .. ": a drop's details didn't open") end
    if not next((detailParts(dd))) then error(tab .. ": a drop's details should show its item's Used in and Drops in") end
    local hint = plainText(page.hint.text or "")
    if hint == DRAG or hint:find("model", 1, true) then error(tab .. ": with a drop's details open the hint shouldn't talk about the model: " .. hint) end
    GameTooltip.lines, GameTooltip.text = {}, nil
    page.hint.hover.scripts.OnEnter(page.hint.hover)
    if not plainText(table.concat(GameTooltip.lines or {}, "\n")):find("Drops in", 1, true) then error(tab .. ": the details hint's hover") end
    ns.RefreshOpen()
    if plainText(page.hint.text or "") ~= hint then error(tab .. ": a refresh should keep the details' hint") end
    dd.back.scripts.OnClick(dd.back)
    if plainText(page.hint.text or "") ~= DRAG then error(tab .. ": back at the creature, its hint again: " .. plainText(page.hint.text or "")) end
    drop.scripts.OnClick(drop, "LeftButton")
    ns.ShowTab("market")
    ns.ShowTab(tab)
    if view.shown == false or plainText(page.hint.text or "") ~= DRAG then error(tab .. ": another tab and back: the creature and its hint") end
    view.back.scripts.OnClick(view.back)
  end
  ns.db.settings.farmGoal, ns.db.settings.farmLevel = keepS[1], keepS[2]
  -- a craft's details: what it makes (its text, Used in, Drops in) under the craft's own lines
  ns.ShowTab("crafting")
  local cp = f.pages.crafting
  local crow
  for _, r in ipairs(cp.list.rows) do
    if r.shown ~= false and r.data and r.data.detailItem and not r.data.opens then crow = r break end
  end
  if not crow then error("no craft row that makes an item to open") end
  crow.scripts.OnClick(crow, "LeftButton")
  local cd = rawget(cp.list.parent, "details")
  if not (cd and cd.shown ~= false and cd.itemCtx and cd.itemCtx.id == crow.data.detailItem) or not next((detailParts(cd))) then
    error("a craft's details should show what it makes: its Used in and Drops in")
  end
  cd.back.scripts.OnClick(cd.back)
  ns.RefreshOpen()
end)

step("layout: nothing overlaps, runs off or is cut short, in any state, at any size", function()
  local f = ns.Main()
  local keepTab = ns.db.settings.tab
  local keepUI = { UIParent:GetWidth(), UIParent:GetHeight() }
  local before = #errors
  local states = 0
  for i, s in ipairs(SIZES) do
    sizeMain(s)
    TIPS = i == 1  -- (a tooltip is the same size whatever the window's)
    local where = s.full and string.format("fullscreen on %dx%d", s[1], s[2]) or "window"
    for _, tab in ipairs(ns.tabs) do
      ns.ShowTab(tab.key)
      states = states + sweepTab(tab.key, where)
    end
    -- the quest rows (estimates marked "~", gold, turn-ins elsewhere, zone flags) at a level the app
    -- sent quests for, by XP and by gold
    ns.db.settings.farmGoal, ns.db.settings.farmLevel = "quests", "10"
    ns.ShowTab("farming")
    if shownRows(f.pages.farming.list) == 0 then fail("no quest rows to check at level 10") end
    local estimated = false
    for _, r in ipairs(f.pages.farming.list.rows) do
      if r.shown ~= false and plainText(r.data and r.data.badge or ""):find("^~") then estimated = true end
    end
    if not estimated then fail("no quest row with an estimated time (~) to check") end
    states = states + sweepTab("farming", where .. " (XP quests at level 10)")
    ns.db.settings.farmGoal, ns.db.settings.farmLevel = "gold", nil
    -- travel times in the tooltips (the app's travel table is the Alliance's): quests, routes,
    -- skinning zones, fishing and its pool loops
    if TIPS and WoWGoldFinderData.travel then
      local keepFaction = UnitFactionGroup
      UnitFactionGroup = function() return "Alliance" end
      local seen = #tipsSeen.text
      ns.db.settings.farmGoal, ns.db.settings.farmLevel = "quests", "10"
      ns.ShowTab("farming")
      states = states + sweepTab("farming", where .. " (as Alliance: travel times)")
      ns.db.settings.farmGoal, ns.db.settings.farmLevel = "gold", nil
      ns.ShowTab("gathering")
      states = states + sweepTab("gathering", where .. " (as Alliance: travel times)")
      local travel = 0
      for k = seen + 1, #tipsSeen.text do if tipsSeen.text[k]:find("^Getting there: ") then travel = travel + 1 end end
      if travel == 0 then fail("no tooltip had a travel time (Getting there: ...) to check") end
      UnitFactionGroup = keepFaction
    end
    TIPS = false
    -- a row's details on every tab (Back first, its actions, all its lines)
    for _, tab in ipairs(ns.tabs) do
      ns.ShowTab(tab.key)
      local page = f.pages[tab.key]
      local list = page.list
      for _, row in ipairs(list and list.rows or {}) do
        if row.shown ~= false and not row.isHeader and row.data and not row.data.opens then
          row.scripts.OnClick(row, "LeftButton")
          local d = rawget(list.parent, "details")
          if d and d.shown ~= false then
            if page.shown ~= false then fail(tab.key .. ": the details should replace the list") end
            detailCheck(tab.key .. " details", d)
            checkMain(where .. " " .. tab.key .. " (details of " .. plainText(row.left.text):sub(1, 30) .. ")")
            states = states + 1
            d.back.scripts.OnClick(d.back)
          end
          break
        end
      end
    end
    -- a row's details that shows an item: its text under the row's facts, Used in and Drops in under
    -- the row's own sections, as they come and in full: long lists and a long text (made-up), Copper
    -- Ore's text and veins, Copper Bar's recipes, the rare pattern's chests and creature
    local iv = WoWGoldFinderData.itemview
    local function itemDetailsAt(id, what)
      ns.ShowTab("market")
      local d = ns.OpenDetails(f.pages.market.list, { left = ns.AppItemName(id) .. " With A Long Row Title", right = "12g 34s", item = id,
        tip = { ns.AppItemName(id), "A line of the row's own, long enough to wrap in a narrow window and then some more.", "",
                "Its own section:", "Name: 12g 34s" } })
      if not next((detailParts(d))) then fail(where .. ": no item sections in the details of " .. what) end
      detailCheck("market details (" .. what .. ")", d)
      checkMain(where .. " market (details of an item: " .. what .. ")")
      states = states + 1
      showAllRows(d)
      checkMain(where .. " market (details of an item: " .. what .. ", in full)")
      states = states + 1
      d.back.scripts.OnClick(d.back)
    end
    local keepUsed, keepDi = iv.usedin, iv.dropsin
    iv.usedin = { p = { "Enchanting", "Tailoring" }, mine = { [2] = true }, shown = keepUsed.shown,
      w = { "Trainer: Someone With A Long Name, Stormwind City", "Learned with the profession" }, r = {} }
    iv.usedin.r[990101] = "|Enchant Bracer - Minor Health|1|~1|2||990006.1;10940.1|1"
    for j = 2, 12 do iv.usedin.r[990100 + j] = "2996||2|~" .. (j * 10) .. "|" .. (j % 2 + 1) .. "||990006." .. j .. ";2320.1|1" end
    iv.dropsin = { lw = keepDi.lw, rare = keepDi.rare, tip = keepDi.tip, chests = keepDi.chests, chestOf = keepDi.chestOf, rows = { [990006] = {} } }
    for j = 1, 9 do
      iv.dropsin.rows[990006][j] = "Zone With A Long Name " .. j .. "|" .. (j % 2 == 0 and "fishing" or "zone") .. "|" .. (j * 50)
        .. "|1429||" .. j .. "|Something: " .. (j / 2) .. "% a catch~Another line"
    end
    TOOLTIP_TEXT[990006] = { { 37, '"An old ring, worn smooth by many fingers over the years, still warm."' },
      { 45, "Equip: Increases your chance to find hidden things by a small amount when it is dark." },
      { 46, "Chance on hit: Wounds the target for 20 to 30 damage." }, { 38, "Teaches you how to make it again." } }
    itemDetailsAt(990006, "long lists and a long text")
    iv.usedin, iv.dropsin, TOOLTIP_TEXT[990006] = keepUsed, keepDi, nil
    for _, x in ipairs({ { 2770, "Copper Ore" }, { 2840, "Copper Bar" }, { 900010, "a rare pattern" } }) do itemDetailsAt(x[1], x[2]) end
    -- the creature views (Enemies, and Farming's Gold and XP rows): one view, built by the shared
    -- helper; only its own controls (Back first), none of the list's; the model as its portrait in
    -- every state (loading, none, drawn), inside its box; the drop rows alike and whole
    local function creatureView(label, page)
      local cv = page.detailFrame
      if not (cv and cv.isCreatureView) then fail(label .. ": not the shared creature view (ns.CreatureView)") return end
      if cv.shown == false then fail(label .. ": the creature view didn't open") return end
      if page.listView.shown ~= false then fail(label .. ": the creature view should hide the list's controls") end
      detailCheck(label, cv, "model")
      checkMain(where .. " " .. label)
      states = states + 1
      dropRows(where .. " " .. label, cv.drops)
      local m = cv.model
      local function modelBox(state)
        if m.state ~= state then error(label .. ": the model box isn't " .. state .. ": " .. tostring(m.state)) end
        local mw, mh = m:GetWidth(), m:GetHeight()
        layoutCheck(where .. " " .. label .. " model (" .. state .. ")", m, mw, mh)
        if m.spinner.shown ~= false then
          local L, R, T, B = boxer(m, mw, mh)(m.spinner)
          if L < 0 or R > mw or T > 0 or B < -mh then layoutFail(where, label .. ": the model's spinner is outside its box") end
        end
        checkMain(where .. " " .. label .. " (model " .. state .. ")")
        states = states + 1
      end
      m.scripts.OnHide(m)
      ns.ShowCreatureModel(m, cv.npc)
      modelBox("loading")
      for _ = 1, 12 do m.scripts.OnUpdate(m, 0.5) end
      modelBox("none")
      m._file = 1
      m.scripts.OnModelLoaded(m)
      modelBox("shown")
      -- a drop's details over it: the drop's item's text, Used in and Drops in too, and its own hint
      local opened = false
      for _, r in ipairs(cv.drops.rows) do
        if r.shown ~= false and r.data and not r.data.opens and type(r.data.tip) == "number" then
          r.scripts.OnClick(r, "LeftButton")
          local dd = rawget(cv, "details")
          if dd and dd.shown ~= false then
            opened = true
            detailCheck(label .. " (a drop's details)", dd)
            checkMain(where .. " " .. label .. " (a drop's details)")
            states = states + 1
            showAllRows(dd)
            checkMain(where .. " " .. label .. " (a drop's details, in full)")
            states = states + 1
            dd.back.scripts.OnClick(dd.back)
          end
          break
        end
      end
      if not opened then fail(where .. " " .. label .. ": no drop's details to check") end
      cv.back.scripts.OnClick(cv.back)
      if cv.shown ~= false or page.listView.shown == false then fail(label .. ": the arrow back should bring the list back") end
    end
    ns.ShowTab("bestiary")
    local bp = f.pages.bestiary
    if bp.list.rows[1] and bp.list.rows[1].shown ~= false then
      bp.list.rows[1].scripts.OnClick(bp.list.rows[1], "LeftButton")
      if not bp.detailFrame.shown then error("creature view didn't open") end
      -- (with the money you looted: the app's test recorded it for every creature but the wolves)
      if not (bp.detailFrame.body.text or ""):find("Money you looted", 1, true) then fail("the sweep's creature lacks the money line") end
      creatureView("bestiary creature view", bp)
    end
    -- Farming: a Gold row's creature and an XP row's (at level 10, where the app sent creatures)
    ns.ShowTab("farming")
    local fp = f.pages.farming
    for _, goal in ipairs({ "gold", "xp" }) do
      ns.db.settings.farmGoal, ns.db.settings.farmLevel = goal, "10"
      ns.RefreshOpen()
      local row = fp.list.rows[1]
      if not (row and row.shown ~= false and row.data and row.data.opens) then
        fail(where .. ": no Farming " .. goal .. " row that opens its creature")
      else
        row.scripts.OnClick(row, "LeftButton")
        if fp.detailFrame ~= nil and fp.detailFrame.model == bp.detailFrame.model then fail("Farming shares Enemies' model box frame") end
        creatureView("farming " .. goal .. " creature view", fp)
      end
    end
    ns.db.settings.farmGoal, ns.db.settings.farmLevel = "gold", nil
    ns.ShowTab("bestiary")
    -- the pager under a list with pages (page 2 of 3: both arrows on)
    withManyCreatures(function()
      ns.RefreshOpen()
      if bp.pager.shown and plainText(bp.pager.text.text):find("^1") then bp.pager.next.scripts.OnClick(bp.pager.next, "LeftButton") end
      if not bp.pager.shown then fail(where .. ": no pager to check") end
      checkMain(where .. " bestiary (page 2 of 3)")
      states = states + 1
    end)
    -- every page of Farming's XP view (200 more creatures at level 10)
    ns.ShowTab("farming")
    withManyCreatures(function()
      xpPages(f.pages.farming, function(n)
        if not f.pages.farming.pager.shown then fail(where .. ": no XP pages to check") end
        checkMain(where .. " farming XP (page " .. n .. ")")
        states = states + 1
      end)
    end)
    -- the Party tab while a sync waits for step 2 (the button and the line count down)
    ns.ShowTab("party")
    ns.db.partySync = { ts = time() }
    local gen = WoWGoldFinderData.generated
    WoWGoldFinderData.generated = time() - 60
    ns.RefreshOpen()
    checkMain(where .. " party (sync step 2)")
    WoWGoldFinderData.generated, ns.db.partySync = gen, nil
    ns.RefreshOpen()
    -- no data from the app yet: every tab says so without breaking its layout
    local data = WoWGoldFinderData
    WoWGoldFinderData = nil
    for _, tab in ipairs(ns.tabs) do
      local ok, e = pcall(ns.ShowTab, tab.key)
      if not ok then fail(string.format("%s %s with no data: %s", where, tab.key, tostring(e)))
      else checkMain(where .. " " .. tab.key .. " (no data)") end
      states = states + 1
    end
    WoWGoldFinderData = data
  end
  sizeMain(SIZES[2])
  ns.SetFullscreen(false)
  UIParent:SetSize(keepUI[1], keepUI[2])
  -- the item view at each size, windowed and fullscreen: each timeframe, the sections (side by side,
  -- or one at a time when narrow), a row's details, the alert editor, a short history with gaps,
  -- prices from long ago only, nothing to chart (with and without where it comes from)
  local CD = WoWGoldFinderData.charts or {}
  local C = CD.items or {}
  if next(C) then
    local key = ns.ChartKey(2589)
    C["990001"] = "!!!!!!!!!" .. string.rep("\t", 6) .. "\n\n" .. E2.daily({ { CD.ed - 40, 5000, 5200, 4900, 4800, 30, 2 },
      { CD.ed - 39, 5100, 5300, 5000, 4900, 28, 0 } }, CD.ed)
    C["990002"] = "!!!!!!!!!" .. string.rep("\t", 6) .. E2.hourly({ { CD.eh - 70, 1000, 990, 5 }, { CD.eh - 60, 1100, 1000, 4 },
      { CD.eh - 59, 1050, 1000, 4 }, { CD.eh - 10, 900, 880, 2 } }, CD.eh)
    WoWGoldFinderData.iteminfo = WoWGoldFinderData.iteminfo or {}
    WoWGoldFinderData.iteminfo[424242] = "1700000000,12000,11000;;|Bob the Vendor,1500|Tailoring,75,2500|20|2589,550|The Quest;Another Quest|p"
    TOOLTIP_TEXT[990006] = { { 37, '"An old ring, worn smooth by many fingers over the years, still warm."' },
      { 45, "Equip: Increases your chance to find hidden things by a small amount when it is dark." },
      { 46, "Chance on hit: Wounds the target for 20 to 30 damage." }, { 38, "Teaches you how to make it again." } }
    local iv = WoWGoldFinderData.itemview
    ns.OpenChart(key)
    local cf = _G.WoWGoldFinderChart
    local function checkChart(what)
      states = states + 1
      return layoutCheck(string.format("item view %s%dx%d %s", cf.fullscreen and "fullscreen " or "", cf:GetWidth(), cf:GetHeight(), what),
        cf, cf:GetWidth(), cf:GetHeight())
    end
    local narrow, wide = 0, 0
    for i, s in ipairs(SIZES) do
      if s.full then
        UIParent:SetSize(s[1], s[2])
        ns.ChartFullscreen(true)
      else
        ns.ChartFullscreen(false)
        cf:SetSize(s[1], s[2])
        cf.scripts.OnSizeChanged(cf)
      end
      ns.db.settings.chartTF = nil
      ns.OpenChart(key)
      if math.abs(cf:GetWidth() - (s.full and s[1] - 24 or s[1])) > 1 then fail(string.format("the item view is %d wide on %dx%d", cf:GetWidth(), s[1], s[2])) end
      checkChart("")
      if cf.canvas:GetHeight() < 100 or cf.canvas:GetWidth() < 500 then
        fail(string.format("the chart is only %dx%d in a %dx%d item view", cf.canvas:GetWidth(), cf.canvas:GetHeight(), cf:GetWidth(), cf:GetHeight()))
      end
      for _, b in ipairs(cf.tf.buttons) do b.scripts.OnClick(b) checkChart("[" .. plainText(b.text) .. "]") end
      if cf.secChoice and cf.secChoice.shown ~= false then
        narrow = narrow + 1
        for _, b in ipairs(cf.secChoice.buttons) do b.scripts.OnClick(b) checkChart("[" .. plainText(b.text) .. "]") end
        cf.secChoice.buttons[1].scripts.OnClick(cf.secChoice.buttons[1])
      else
        wide = wide + 1
      end
      for _, row in ipairs(cf.secs[1].list.rows) do
        if row.shown ~= false and row.data and not row.data.header and not row.data.opens then
          row.scripts.OnClick(row, "LeftButton")
          checkChart("(a listing's details)")
          cf.sections.details.back.scripts.OnClick(cf.sections.details.back)
          break
        end
      end
      cf.alert.scripts.OnClick(cf.alert)
      checkChart("(alert editor open)")
      if i == 1 or i == #SIZES then
        for _, b in ipairs(cf.editor.kind.buttons) do b.scripts.OnClick(b) checkChart("(alert editor: " .. plainText(b.text) .. ")") end
      end
      cf.editor.cancel.scripts.OnClick(cf.editor.cancel)
      for _, k in ipairs({ "990002", "990001", "424242", "424243" }) do
        ns.OpenChart(k)
        checkChart("(" .. k .. ")")
      end
      -- Used in, Drops in and the item's text in each state: every section the last column picks, a long
      -- list shown in full, an enchant, a level-wide and a world drop, text lines (as many as the height
      -- allows), a line the game hides, one still loading, a line of facts
      local function everySection(what)
        checkChart(what)
        if cf.secChoice and cf.secChoice.shown ~= false then
          for _, b in ipairs(cf.secChoice.buttons) do b.scripts.OnClick(b) checkChart(what .. " [" .. plainText(b.text) .. "]") end
          cf.secChoice.buttons[1].scripts.OnClick(cf.secChoice.buttons[1])
        end
      end
      local function showAll()
        for _, sec in ipairs(cf.secs) do
          for _, row in ipairs(sec.list.rows) do
            if row.shown ~= false and row.data and plainText(row.left.text or ""):find("^%+%d+ more") then row.scripts.OnClick(row, "LeftButton") break end
          end
        end
      end
      for _, k in ipairs({ 2840, 2770, 118, 990006, 2589, 900010 }) do  -- (900010: a rare recipe drop in Sources)
        ns.OpenChart(ns.ChartKey(k))
        everySection("(" .. k .. ")")
      end
      local keepUsed, keepDi = iv.usedin, iv.dropsin
      iv.usedin = { p = { "Enchanting", "Tailoring" }, mine = { [2] = true }, shown = keepUsed.shown,
        w = { "Trainer: Someone With A Long Name, Stormwind City", "Learned with the profession" }, r = {} }
      iv.usedin.r[990101] = "|Enchant Bracer - Minor Health|1|~1|2||2589.1;10940.1|1"
      for j = 2, 12 do iv.usedin.r[990100 + j] = "2996||2|~" .. (j * 10) .. "|" .. (j % 2 + 1) .. "||2589." .. j .. ";2320.1|1" end
      iv.dropsin = { lw = keepDi.lw, rare = keepDi.rare, tip = keepDi.tip, rows = { [2589] = {} } }
      for j = 1, 9 do
        iv.dropsin.rows[2589][j] = "Zone With A Long Name " .. j .. "|" .. (j % 2 == 0 and "fishing" or "chest") .. "|" .. (j * 50)
          .. "|1429||" .. j .. "|Something: " .. (j / 2) .. "% a catch~Another line"
      end
      ns.OpenChart(ns.ChartKey(2589))
      everySection("(long lists)")
      showAll()
      everySection("(long lists in full)")
      iv.dropsin = { lw = { [2589] = true }, rare = keepDi.rare, tip = keepDi.tip, rows = keepDi.rows }
      ns.OpenChart(ns.ChartKey(2589))
      everySection("(level-wide)")
      iv.usedin, iv.dropsin = keepUsed, keepDi
      local SECRET, keepSecret = "Use: A hidden line the game shows.", issecretvalue
      issecretvalue = function(v) return v == SECRET end
      TOOLTIP_TEXT[990005], UNCACHED[990007] = { { 44, SECRET } }, true
      ns.OpenChart("990005")
      checkChart("(a hidden line)")
      ns.OpenChart("990007")
      checkChart("(text loading)")
      issecretvalue = keepSecret
      UNCACHED[990007] = nil
    end
    if narrow == 0 or wide == 0 then fail("the sweep should see the sections both side by side and one at a time") end
    ns.ChartFullscreen(false)
    UIParent:SetSize(keepUI[1], keepUI[2])
    C["990001"], C["990002"], WoWGoldFinderData.iteminfo[424242] = nil, nil, nil
    TOOLTIP_TEXT[990005], TOOLTIP_TEXT[990006] = nil, nil
    ns.db.settings.chartTF = nil
    cf:Hide()
  end
  -- the auction house panel: each view
  if _G.WoWGoldFinderAH then
    local panel = _G.WoWGoldFinderAH
    local shown = panel.shown
    panel:Show()
    for _, b in ipairs(panel.views.buttons) do
      b.scripts.OnClick(b)
      states = states + 1
      local where = "AH panel [" .. plainText(b.text) .. "]"
      layoutCheck(where, panel, panel:GetWidth(), panel:GetHeight())
      if TIPS then glanceCheck(where, panel.body) end
      local row = panel.list.rows[1]
      if row and row.shown ~= false and row.data then
        row.scripts.OnClick(row, "LeftButton")
        local d = rawget(panel.body, "details")
        if not d or d.shown == false then fail(where .. ": a click on a row should open its details")
        else
          if panel.body.shown ~= false then fail(where .. ": the details should replace the list") end
          states = states + 1
          detailCheck(where .. " details", d)
          layoutCheck(where .. " (details)", panel, panel:GetWidth(), panel:GetHeight())
          d.back.scripts.OnClick(d.back)
          if panel.body.shown == false then fail(where .. ": Back should bring the list back") end
        end
      end
    end
    panel.views.buttons[1].scripts.OnClick(panel.views.buttons[1])
    panel.shown = shown
  end
  -- the tooltips checked had the quests' new lines in them
  for pattern, what in pairs({ ["an estimate: what it asks for"] = "a quest time estimate", ["^Hand it in to "] = "a hand-in",
                               ["^  .- %- .- %(%d+, %d+%)$"] = "an objective area", ["^Getting there: "] = "a travel time" }) do
    local found = false
    for _, t in ipairs(tipsSeen.text) do if t:find(pattern) then found = true break end end
    if not found then fail("no tooltip with " .. what .. " was checked") end
  end
  real_print(string.format("layout sweep: %d states at %d sizes, %d tooltips, %d scrolling parts", states, #SIZES, tipsSeen.n, scrollsChecked))
  if scrollsChecked == 0 then fail("no scrolling part was checked") end
  ns.db.settings.tab = keepTab
  f:Hide()
  if #errors > before then error("layout problems (see above)") end
end)

-- Buy and Post in a row's details: every purchase and post is one call inside one click on the
-- addon's own button, never above the plan's price limit, only at an auction house
step("Buy and Post buttons: one click, one purchase or post; never over the limit; refused and cancelled", function()
  local ah, panel = C_AuctionHouse, _G.WoWGoldFinderAH
  local keepBuys, keepCommodity, keepMoney, keepShown = WoWGoldFinderDB.ahBuys, COMMODITY, MONEY, AuctionHouseFrame.shown
  WoWGoldFinderDB.ahBuys = {}
  -- every call to the auction house that searches, buys, cancels or posts
  local calls, keep = {}, {}
  local pressing  -- the button being clicked
  -- (Forever refuses a purchase or post from a button that was disabled before the call: the call
  -- comes first, the repaint after)
  local CALLED_ON_CLICK = { StartCommoditiesPurchase = true, ConfirmCommoditiesPurchase = true, PlaceBid = true,
                            PostCommodity = true, PostItem = true, ConfirmPostCommodity = true, ConfirmPostItem = true }
  for _, n in ipairs({ "SendSearchQuery", "StartCommoditiesPurchase", "ConfirmCommoditiesPurchase", "CancelCommoditiesPurchase",
                       "PlaceBid", "PostCommodity", "PostItem", "ConfirmPostCommodity", "ConfirmPostItem",
                       "GetNumItemSearchResults", "GetItemSearchResultInfo" }) do
    keep[n] = ah[n]
    if n:find("^Get") then ah[n] = keep[n] else
      ah[n] = function(...)
        if CALLED_ON_CLICK[n] and pressing and pressing.enabled == false then error(n .. " called from a disabled button") end
        calls[#calls + 1] = { n, ... }
        if keep[n] then return keep[n](...) end
      end
    end
  end
  local function count(n) local c = 0 for _, x in ipairs(calls) do if x[1] == n then c = c + 1 end end return c end
  local function last(n) for k = #calls, 1, -1 do if calls[k][1] == n then return calls[k] end end end
  local BUYPOST = { ConfirmCommoditiesPurchase = true, PlaceBid = true, PostCommodity = true, PostItem = true }
  local function press(b)
    local before = #calls
    pressing = b
    b.scripts.OnClick(b, "LeftButton")
    pressing = nil
    local n, made = 0, false
    for k = before + 1, #calls do
      if calls[k][1] == "CreateFromBagAndSlot" then made = true end
      if BUYPOST[calls[k][1]] then
        n = n + 1
        -- (H1) Forever blocks a post from a click that made its own item location
        if made then error("the click made an item location before " .. calls[k][1]) end
      end
    end
    if n > 1 then error("one click made " .. n .. " purchases or posts") end
  end
  local function said(n, pattern) return table.concat(printed, "\n", n + 1):find(pattern) ~= nil end
  local function label(b) return plainText(b.text) end
  local function tradeButton(d)
    for _, b in ipairs(d.actions) do if b.shown ~= false and b.trade then return b end end
  end
  local function hover(b)
    GameTooltip.lines, GameTooltip.text = {}, nil
    b.scripts.OnEnter(b)
    return plainText(tostring(GameTooltip.text) .. "\n" .. table.concat(GameTooltip.lines or {}, "\n"))
  end
  local function open(it)
    local d = ns.OpenDetails(panel.list, it)
    local b = tradeButton(d)
    if not b then error("no Buy or Post button in the details of " .. it.left) end
    return d, b
  end
  AuctionHouseFrame.shown = true
  fire("AUCTION_HOUSE_SHOW")

  -- commodities: a search first, then Buy (capped at what's listed at or under the limit), Confirm
  local ore = { left = "Probe ore", item = 990001, trade = { kind = "buy", item = 990001, qty = 20, max = 100 } }
  local d, b = open(ore)
  if label(b) ~= "Buy 20" or b.enabled == false then error("Buy before a search: " .. label(b)) end
  local s0 = count("SendSearchQuery")
  press(b)
  if count("SendSearchQuery") ~= s0 + 1 or count("StartCommoditiesPurchase") > 0 then error("the first Buy should search, not buy") end
  if label(b) ~= "Searching..." or b.enabled ~= false then error("while searching: " .. label(b)) end
  COMMODITY = { { unitPrice = 80, quantity = 10 }, { unitPrice = 100, quantity = 5, numOwnerItems = 0 }, { unitPrice = 150, quantity = 30 } }
  fire("COMMODITY_SEARCH_RESULTS_UPDATED", 990001)
  if label(b) ~= "Buy 15" or b.enabled == false then error("Buy after the search should offer the 15 at or under the limit: " .. label(b)) end

  -- the auction house closed: disabled, the hover says where; a click does nothing
  AuctionHouseFrame.shown = false
  fire("AUCTION_HOUSE_CLOSED")
  if b.enabled ~= false then error("Buy should be disabled away from the auction house") end
  if not hover(b):find("At an auction house", 1, true) then error("Buy's hover away from the AH: " .. hover(b)) end
  local c0 = #calls
  press(b)
  if #calls ~= c0 then error("a click away from the auction house called " .. calls[#calls][1]) end
  AuctionHouseFrame.shown = true
  fire("AUCTION_HOUSE_SHOW")
  d, b = open(ore)

  -- over the limit: refused and cancelled; a second click while waiting does nothing
  local n = #printed
  press(b)
  local st = last("StartCommoditiesPurchase")
  if not st or st[2] ~= 990001 or st[3] ~= 15 then error("Buy should ask for 15 of 990001") end
  if label(b) ~= "Checking price..." or b.enabled ~= false then error("while the price comes: " .. label(b)) end
  press(b)
  if count("StartCommoditiesPurchase") ~= 1 then error("a second click asked for the price again") end
  local q0 = count("SendSearchQuery")
  fire("COMMODITY_PRICE_UPDATED", 120, 1800)
  if count("CancelCommoditiesPurchase") ~= 1 or count("ConfirmCommoditiesPurchase") ~= 0 then error("a price over the limit wasn't refused and cancelled") end
  if not said(n, "over your") then error("no message for a price over the limit") end
  -- (H5) the listings are looked up again (as for a total over what was listed, below)
  if count("SendSearchQuery") ~= q0 + 1 or label(b) ~= "Searching..." then
    error("after a price over the limit the listings should be looked up again: " .. label(b))
  end
  fire("COMMODITY_SEARCH_RESULTS_UPDATED", 990001)
  if label(b) ~= "Buy 15" then error("after a refusal and fresh listings Buy should be back: " .. label(b)) end
  -- an average under the limit with a total over it is refused too (and looked up again)
  press(b)
  fire("COMMODITY_PRICE_UPDATED", 100, 1600)
  if count("CancelCommoditiesPurchase") ~= 2 then error("a total over 15 x the limit wasn't refused") end
  if count("SendSearchQuery") ~= q0 + 2 then error("after a total over 15 x the limit the listings should be looked up again") end
  fire("COMMODITY_SEARCH_RESULTS_UPDATED", 990001)
  -- (H2) a total over what the listed 15 came to (10 at 80c and 5 at 1s: 13s) is refused, though
  -- its average (93c) and total (14s) are under the limit: cheaper ones went first, so some of these
  -- cost over 1s each. The listings are looked up again.
  n = #printed
  q0 = count("SendSearchQuery")
  press(b)
  fire("COMMODITY_PRICE_UPDATED", 93, 1400)
  if count("CancelCommoditiesPurchase") ~= 3 or count("ConfirmCommoditiesPurchase") ~= 0 then
    error("a total over the listings Buy counted on wasn't refused and cancelled: " .. label(b))
  end
  if not said(n, "more than the 13.-listed: nothing bought") then error("no message for a total over the listings: " .. printed[#printed]) end
  if count("SendSearchQuery") ~= q0 + 1 or label(b) ~= "Searching..." then error("after a total over the listings they should be looked up again") end
  fire("COMMODITY_SEARCH_RESULTS_UPDATED", 990001)
  if label(b) ~= "Buy 15" then error("after the fresh listings Buy should be back: " .. label(b)) end

  -- no price, or no answer in time: cancelled
  n = #printed
  press(b)
  fire("COMMODITY_PRICE_UNAVAILABLE")
  if count("CancelCommoditiesPurchase") ~= 4 or not said(n, "No price") then error("an unavailable price wasn't cancelled") end
  local keepAfter, timers = C_Timer.After, {}
  C_Timer.After = function(_, fn) timers[#timers + 1] = fn end
  press(b)
  C_Timer.After = keepAfter
  NOW = NOW + 6
  for _, fn in ipairs(timers) do fn() end
  if count("CancelCommoditiesPurchase") ~= 5 then error("no answer in time wasn't cancelled") end
  if label(b) ~= "Buy 15" then error("after a timeout Buy should be back: " .. label(b)) end

  -- too little gold: refused before asking, or when the price comes back
  MONEY = 1000
  n = #printed
  local s1 = count("StartCommoditiesPurchase")
  press(b)
  if count("StartCommoditiesPurchase") ~= s1 or not said(n, "Not enough gold") then error("Buy without the gold should be refused") end
  MONEY = keepMoney
  press(b)
  MONEY = 1000
  fire("COMMODITY_PRICE_UPDATED", 87, 1300)
  MONEY = keepMoney
  if count("CancelCommoditiesPurchase") ~= 6 or count("ConfirmCommoditiesPurchase") ~= 0 then error("a price over your gold wasn't refused and cancelled") end

  -- at or under the limit, and no more than the listings came to: Confirm buys the 15, once
  press(b)
  fire("COMMODITY_PRICE_UPDATED", 87, 1300)
  if not label(b):find("^Confirm: 15 for 13s 0c$") or b.enabled == false then error("Confirm: " .. label(b)) end
  layoutCheck("AH panel (details: Confirm)", panel, panel:GetWidth(), panel:GetHeight())
  n = #printed
  press(b)
  local cf = last("ConfirmCommoditiesPurchase")
  if not cf or cf[2] ~= 990001 or cf[3] ~= 15 then error("Confirm should buy 15 of 990001") end
  press(b)
  press(b)
  if count("ConfirmCommoditiesPurchase") ~= 1 then error("more clicks bought again") end
  fire("COMMODITY_PURCHASE_SUCCEEDED")
  if not said(n, "Bought 15") then error("no message after the buy") end
  -- (the game says what was bought after it says the buy went through: Buy counts it then)
  fire("COMMODITY_PURCHASED", 990001, 15)
  fire("COMMODITY_SEARCH_RESULTS_UPDATED", 990001)
  if label(b) ~= "Buy 5" then error("after buying 15 of 20, Buy should offer the 5 left: " .. label(b)) end

  -- gear: one click buys the cheapest at or under the limit (not your own or your alts', not bid-only)
  local ITEMS = { { auctionID = 1, buyoutAmount = 6000 }, { auctionID = 2, buyoutAmount = 4500, quantity = 1 },
                  { auctionID = 3, buyoutAmount = 3000, containsOwnerItem = true }, { auctionID = 4, buyoutAmount = 4000, quantity = 1 },
                  { auctionID = 5, bidAmount = 100 }, { auctionID = 7, buyoutAmount = 3500, quantity = 1, containsAccountItem = true } }
  ah.GetNumItemSearchResults = function() return #ITEMS end
  ah.GetItemSearchResultInfo = function(_, i) return ITEMS[i] end
  d, b = open({ left = "Probe gear", item = 990002, trade = { kind = "buy", item = 990002, qty = 1, max = 5000 } })
  fire("ITEM_SEARCH_RESULTS_UPDATED", { itemID = 990002 })
  if not label(b):find("^Buy 1 for 40s") then error("gear Buy: " .. label(b)) end
  press(b)
  press(b)
  local bid = last("PlaceBid")
  if count("PlaceBid") ~= 1 or bid[2] ~= 4 or bid[3] ~= 4000 then error("gear should be bought once, the cheapest at or under the limit (auction 4)") end
  fire("AUCTION_HOUSE_PURCHASE_COMPLETED", 4)
  fire("ITEM_PURCHASED", 990002)
  ITEMS = { { auctionID = 6, buyoutAmount = 9000, quantity = 1 } }
  d, b = open({ left = "Probe gear 2", item = 990004, trade = { kind = "buy", item = 990004, qty = 1, max = 5000 } })
  fire("ITEM_SEARCH_RESULTS_UPDATED", { itemID = 990004 })
  press(b)
  if count("PlaceBid") ~= 1 then error("gear over the limit was bought") end

  -- Post: the bag stack, at the suggested price, with the right call for its kind. (H1) Its item
  -- location is made when the button is painted, never in the click (press checks)
  ItemLocation = { CreateFromBagAndSlot = function(_, bag, slot)
    calls[#calls + 1] = { "CreateFromBagAndSlot", bag, slot }
    return { bag = bag, slot = slot }
  end }
  Enum.ItemCommodityStatus = { Unknown = 0, Item = 1, Commodity = 2 }
  ah.GetItemCommodityStatus = function(loc) return loc.bag == 0 and 2 or 1 end
  ah.CalculateCommodityDeposit = function(_, _, qty) return 3 * qty end
  BAGS[1] = { { itemID = 990003, stackCount = 1 } }
  local s = ns.db.appSettings
  local hours = (s and s.post_hours and (s.ts or 0) > (WoWGoldFinderData.generated or 0)) and s.post_hours
    or (WoWGoldFinderData.settings or {}).post_hours
  local dur = ({ [2] = 1, [8] = 2, [24] = 3 })[hours] or 3
  for _, v in ipairs(panel.views.buttons) do if v.value == "sell" then v.scripts.OnClick(v) end end
  local sell
  for _, r in ipairs(panel.list.rows) do
    if r.shown ~= false and r.data and r.data.trade and r.data.trade.kind == "post" and r.data.item == 2770 then sell = r end
  end
  if not sell then error("no Sell row with Post for the Copper Ore in your bags") end
  sell.scripts.OnClick(sell, "LeftButton")
  d = rawget(panel.body, "details")
  b = tradeButton(d)
  local price = sell.data.trade.price
  if label(b) ~= "Post 40 at " .. plainText(ns.Money(price)) or b.enabled == false then error("Post: " .. label(b)) end
  if not hover(b):find("Deposit: 1s 20c", 1, true) then error("Post's hover should say the deposit: " .. hover(b)) end
  layoutCheck("AH panel (details: Post)", panel, panel:GetWidth(), panel:GetHeight())
  -- Blizzard's Sell tab holding what our Post posts lets go of it first (a commodity post takes from
  -- every stack: another stack of the ore counts), else Blizzard's own code errors on the emptied
  -- slot; a tab holding something else keeps it
  local keepGetID, sellCalls = C_Item.GetItemID, {}
  C_Item.GetItemID = function(loc) if type(loc) == "table" and loc.item then return loc.item end return keepGetID(loc) end
  local function sellTab(name, held)
    local t = { held = held }
    function t:GetItem() return self.held end
    function t:SetItem(loc) sellCalls[#sellCalls + 1] = { name, loc, #calls }; self.held = loc end
    return t
  end
  local keepTabs = { AuctionHouseFrame.CommoditiesSellFrame, AuctionHouseFrame.ItemSellFrame }
  AuctionHouseFrame.CommoditiesSellFrame = sellTab("commodities", { bagID = 4, slotIndex = 4, item = 2770 })
  AuctionHouseFrame.ItemSellFrame = sellTab("items", { bagID = 9, slotIndex = 9, item = 990003 })
  press(b)
  press(b)
  local pc = last("PostCommodity")
  if count("PostCommodity") ~= 1 or pc[2].bag ~= 0 or pc[2].slot ~= 1 or pc[3] ~= dur or pc[4] ~= 40 or pc[5] ~= price then
    error("Post should call PostCommodity once with the stack, " .. dur .. ", 40 and " .. price)
  end
  local rel = sellCalls[1]
  if #sellCalls ~= 1 or rel[1] ~= "commodities" or rel[2] ~= nil then
    error("Post should clear Blizzard's Sell tab holding the same commodity, once: " .. #sellCalls .. " calls")
  end
  local postAt
  for k, c in ipairs(calls) do if c[1] == "PostCommodity" then postAt = k end end
  if not postAt or rel[3] >= postAt then error("Blizzard's Sell tab should let go before PostCommodity") end
  if AuctionHouseFrame.ItemSellFrame.held == nil then error("the Sell tab holding other gear was cleared") end
  n = #printed
  fire("AUCTION_HOUSE_AUCTION_CREATED", 99)
  if not said(n, "Posted 40") then error("no message after posting") end
  -- (H1) gear goes up in whole silver (the auction house can refuse copper on gear), rounded down so
  -- it stays under the listing it undercuts: 25s 67c is posted at 25s
  local gear = { left = "Probe post gear", item = 990003, trade = { kind = "post", item = 990003, qty = 1, price = 2567 } }
  d, b = open(gear)
  if label(b) ~= "Post 1 at " .. plainText(ns.Money(2500)) then error("gear's Post should say the price in whole silver: " .. label(b)) end
  press(b)
  local pi = last("PostItem")
  if count("PostItem") ~= 1 or pi[2].bag ~= 1 or pi[3] ~= dur or pi[4] ~= 1 or pi[5] ~= nil or pi[6] ~= 2500 then
    error("gear should be posted with PostItem(location, duration, 1, nil, 2500), got " .. tostring(pi and pi[6]))
  end
  -- gear goes up from its own slot only: the Sell tab holding another piece of the same gear keeps it
  if #sellCalls ~= 1 or AuctionHouseFrame.ItemSellFrame.held == nil then error("posting gear cleared another slot in the Sell tab") end
  fire("AUCTION_HOUSE_AUCTION_CREATED", 100)
  -- the Sell tab holding the very gear slot we post: cleared first
  AuctionHouseFrame.ItemSellFrame.held = { bagID = 1, slotIndex = 1, item = 990003 }
  d, b = open(gear)
  press(b)
  if #sellCalls ~= 2 or sellCalls[2][1] ~= "items" or sellCalls[2][2] ~= nil then
    error("posting gear held in Blizzard's Sell tab should clear the tab first")
  end
  fire("AUCTION_HOUSE_AUCTION_CREATED", 101)
  -- the Sell tab still holding a slot whose item has gone (6 Dec: a reagent-bag slot after posts, then
  -- Blizzard's own code failed on the next "ready") lets go when the bags change; a slot that still
  -- holds its item keeps it; nothing with the auction house closed or Buy and Post off
  local keepExists = C_Item.DoesItemExist
  C_Item.DoesItemExist = function(loc) return not (type(loc) == "table" and loc.gone) end
  local function stale()
    AuctionHouseFrame.CommoditiesSellFrame.held = { bagID = 5, slotIndex = 1, item = 2770, gone = true }
    AuctionHouseFrame.ItemSellFrame.held = { bagID = 2, slotIndex = 2, item = 990003 }
    return #sellCalls
  end
  local before = stale()
  AuctionHouseFrame.shown = false
  fire("BAG_UPDATE_DELAYED")
  AuctionHouseFrame.shown = true
  if #sellCalls ~= before then error("Blizzard's Sell tab was touched with the auction house closed") end
  ns.SetFeature("ahTrade", false)
  fire("BAG_UPDATE_DELAYED")
  ns.SetFeature("ahTrade", true)
  if #sellCalls ~= before then error("Blizzard's Sell tab was touched with Buy and Post off") end
  fire("BAG_UPDATE_DELAYED")
  if #sellCalls ~= before + 1 or sellCalls[#sellCalls][1] ~= "commodities" or sellCalls[#sellCalls][2] ~= nil then
    error("Blizzard's Sell tab should let go of a slot whose item has gone")
  end
  if AuctionHouseFrame.ItemSellFrame.held == nil then error("the Sell tab let go of a slot that still holds its item") end
  C_Item.DoesItemExist = keepExists
  AuctionHouseFrame.CommoditiesSellFrame, AuctionHouseFrame.ItemSellFrame = keepTabs[1], keepTabs[2]
  C_Item.GetItemID = keepGetID

  -- (H1) the auction house asks to confirm a post: PostItem says so (needsConfirmation), or the
  -- warning event does. Confirm post confirms ours; Blizzard's own popup for it (whose Accept would
  -- confirm whatever its Sell tab last tried) is hidden on the next frame.
  local hidden, nextFrame = {}, {}
  local keepHide, keepAfter2, keepPostItem = StaticPopup_Hide, C_Timer.After, ah.PostItem
  StaticPopup_Hide = function(which) hidden[#hidden + 1] = which end
  C_Timer.After = function(delay, fn) if delay == 0 then nextFrame[#nextFrame + 1] = fn else keepAfter2(delay, fn) end end
  for _, how in ipairs({ "needsConfirmation", "event" }) do
    ah.PostItem = function(...)
      keepPostItem(...)
      if how == "event" then fire("AUCTION_HOUSE_POST_WARNING") return false end
      return true
    end
    d, b = open(gear)
    local c0 = count("ConfirmPostItem")
    press(b)
    if label(b) ~= "Confirm post" or b.enabled == false then error("a post to confirm (" .. how .. ") should offer Confirm post: " .. label(b)) end
    if #hidden > 0 or #nextFrame == 0 then error("Blizzard's popup should be hidden on the next frame (" .. how .. ")") end
    for _, fn in ipairs(nextFrame) do fn() end
    nextFrame = {}
    if hidden[1] ~= "AUCTION_HOUSE_POST_WARNING" then error("Blizzard's post warning popup wasn't hidden (" .. how .. ")") end
    hidden = {}
    press(b)
    local cp = last("ConfirmPostItem")
    if count("ConfirmPostItem") ~= c0 + 1 or cp[2].bag ~= 1 or cp[4] ~= 1 or cp[6] ~= 2500 then error("Confirm post should confirm ours (" .. how .. ")") end
    fire("AUCTION_HOUSE_AUCTION_CREATED", 101)
  end
  -- a warning while nothing of ours is posting is Blizzard's: its popup stays
  fire("AUCTION_HOUSE_POST_WARNING")
  if #nextFrame > 0 or #hidden > 0 then error("Blizzard's own post warning was hidden") end

  -- (H5) an error after our post: we say "Not posted.", and Blizzard's popup for it is hidden on the
  -- next frame; Post is back
  ah.PostItem = keepPostItem
  d, b = open(gear)
  n = #printed
  press(b)
  fire("AUCTION_HOUSE_POST_ERROR")
  if not said(n, "Not posted%.") then error("no message for a post error") end
  if #hidden > 0 or #nextFrame == 0 then error("Blizzard's post error popup should be hidden on the next frame") end
  for _, fn in ipairs(nextFrame) do fn() end
  nextFrame = {}
  if hidden[1] ~= "AUCTION_HOUSE_POST_ERROR" or #hidden ~= 1 then error("Blizzard's post error popup wasn't hidden: " .. tostring(hidden[1])) end
  hidden = {}
  if label(b) ~= "Post 1 at " .. plainText(ns.Money(2500)) or b.enabled == false then error("after a post error Post should be back: " .. label(b)) end
  -- an error while nothing of ours is posting is Blizzard's: its popup stays
  fire("AUCTION_HOUSE_POST_ERROR")
  if #nextFrame > 0 or #hidden > 0 then error("Blizzard's own post error was hidden") end

  -- (H5) a Confirm post nobody clicks runs out after 10 seconds: said in one short line, and Post is
  -- back. The warning comes with the post (needsConfirmation) or after it (the event)
  local timers = {}
  C_Timer.After = function(delay, fn) if delay == 0 then nextFrame[#nextFrame + 1] = fn else timers[#timers + 1] = fn end end
  for _, how in ipairs({ "needsConfirmation", "event" }) do
    ah.PostItem = function(...)
      keepPostItem(...)
      return how == "needsConfirmation"
    end
    d, b = open(gear)
    local c0 = count("ConfirmPostItem")
    press(b)
    if how == "event" then fire("AUCTION_HOUSE_POST_WARNING") end
    if label(b) ~= "Confirm post" then error("a post to confirm (" .. how .. ") should offer Confirm post: " .. label(b)) end
    nextFrame, hidden = {}, {}
    n = #printed
    NOW = NOW + 10
    local due = timers
    timers = {}
    for _, fn in ipairs(due) do fn() end
    if #printed ~= n + 1 or not plainText(printed[n + 1]):find("Confirm post timed out: nothing posted%.$") then
      error("a Confirm post that ran out should be said in one line (" .. how .. "): " .. tostring(printed[n + 1]))
    end
    if label(b) ~= "Post 1 at " .. plainText(ns.Money(2500)) or b.enabled == false then
      error("after Confirm post ran out, Post should be back (" .. how .. "): " .. label(b))
    end
    if count("ConfirmPostItem") ~= c0 then error("a Confirm post that ran out was confirmed (" .. how .. ")") end
  end
  ah.PostItem, C_Timer.After, StaticPopup_Hide = keepPostItem, keepAfter2, keepHide

  -- (H1) auction lengths come from the game's own names for them: with 12, 24 and 48 hours, a
  -- 24-hour post is the game's duration 2; with Forever's 2, 8 and 24 hours it's duration 3
  local keepApp = ns.db.appSettings
  ns.db.appSettings = { post_hours = 24, ts = (WoWGoldFinderData.generated or 0) + 1 }
  for _, x in ipairs({ { "12 Hours", "24 Hours", "48 Hours", 2 }, { "2 Hours", "8 Hours", "24 Hours", 3 } }) do
    AUCTION_DURATION_ONE, AUCTION_DURATION_TWO, AUCTION_DURATION_THREE = x[1], x[2], x[3]
    d, b = open(gear)
    if not hover(b):find("for 24 Hours", 1, true) then error("Post's hover should say the game's length: " .. hover(b)) end
    press(b)
    if last("PostItem")[3] ~= x[4] then error("24 hours with lengths " .. x[1] .. "/" .. x[2] .. "/" .. x[3] .. " should be duration " .. x[4]) end
    fire("AUCTION_HOUSE_AUCTION_CREATED", 102)
  end
  AUCTION_DURATION_ONE, AUCTION_DURATION_TWO, AUCTION_DURATION_THREE = nil, nil, nil
  ns.db.appSettings = keepApp

  -- (H1) commodity or gear: the game says (GetItemCommodityStatus), with no guess from the stack size
  local keepInfo, keepStatus = C_Item.GetItemInfo, ah.GetItemCommodityStatus
  BAGS[2] = { { itemID = 990005, stackCount = 20 } }
  C_Item.GetItemInfo = function(id)
    if id == 990005 then return "Item990005", nil, nil, nil, nil, nil, nil, 200 end
    return keepInfo(id)
  end
  ah.GetItemCommodityStatus = function(loc) if loc.bag == 2 then return 0 end return keepStatus(loc) end
  local probe5 = { left = "Probe post 5", item = 990005, trade = { kind = "post", item = 990005, qty = 20, price = 300 } }
  local p0 = count("PostCommodity") + count("PostItem")
  d, b = open(probe5)
  if b.enabled ~= false or not hover(b):find("hasn't loaded", 1, true) then error("Post with the kind unknown should wait for the game: " .. label(b)) end
  press(b)
  ah.GetItemCommodityStatus = keepStatus
  -- (H1) an item the auction house won't take (IsSellItemValid): Post is off and says so
  ah.IsSellItemValid = function(loc) return loc.bag ~= 2 end
  d, b = open(probe5)
  if b.enabled ~= false or not hover(b):find("won't take", 1, true) then error("Post for an item the auction house won't take: " .. label(b)) end
  press(b)
  ah.IsSellItemValid = nil
  if count("PostCommodity") + count("PostItem") ~= p0 then error("a disabled Post posted") end
  -- the stack moved between the paint and the click: nothing posted; the next click posts it
  d, b = open(probe5)
  if b.enabled == false then error("Post for a stack in your bags: " .. label(b)) end
  BAGS[2] = { { itemID = 990006, stackCount = 1 }, { itemID = 990005, stackCount = 20 } }
  n = #printed
  press(b)
  if count("PostItem") + count("PostCommodity") ~= p0 or not said(n, "moved in your bags") then error("a stack that moved was posted") end
  press(b)
  pi = last("PostItem")
  if count("PostItem") + count("PostCommodity") ~= p0 + 1 or pi[2].bag ~= 2 or pi[2].slot ~= 2 then error("Post should find the stack where it moved") end
  fire("AUCTION_HOUSE_AUCTION_CREATED", 103)
  BAGS[2], C_Item.GetItemInfo = nil, keepInfo

  -- the switch off: no buttons
  ns.SetFeature("ahTrade", false)
  d = ns.OpenDetails(panel.list, ore)
  if tradeButton(d) then error("Buy shows with its switch off") end
  ns.SetFeature("ahTrade", true)
  d.back.scripts.OnClick(d.back)

  -- the Plan's details: a task's next buy, and its Confirm at every window size
  local f = ns.Main()
  local function planButton()
    ns.ShowTab("quests")
    for _, r in ipairs(f.pages.quests.list.rows) do
      local t = r.shown ~= false and r.data and r.data.share
      for _, stp in ipairs(t and t.steps or {}) do
        if stp["do"] == "buy" and stp.house == "home" and stp.item and stp.max and not ns.db.quests[t.id] then
          r.scripts.OnClick(r, "LeftButton")
          local pd = rawget(f.pages.quests, "details")
          return pd and tradeButton(pd), stp
        end
      end
    end
  end
  local pb = planButton()
  if not pb then error("no Buy in the details of a Plan task that buys") end
  COMMODITY = { { unitPrice = pb.trade.max, quantity = 500 } }
  fire("COMMODITY_SEARCH_RESULTS_UPDATED", pb.trade.item)
  press(pb)
  local asked = last("StartCommoditiesPurchase")
  if not asked or asked[2] ~= pb.trade.item then error("the Plan's Buy didn't ask for the price: " .. label(pb)) end
  fire("COMMODITY_PRICE_UPDATED", pb.trade.max, pb.trade.max * asked[3])
  if not label(pb):find("^Confirm: ") then error("the Plan's Buy should come to Confirm: " .. label(pb)) end
  for _, sz in ipairs(SIZES) do
    sizeMain(sz)
    pb = planButton()
    if not label(pb):find("^Confirm: ") then error("the Plan's Confirm was lost at " .. sz[1] .. "x" .. sz[2]) end
    checkMain(string.format("Plan details with Confirm at %dx%d", sz[1], sz[2]))
  end
  -- closing the auction house cancels a price nobody confirmed
  local cancels = count("CancelCommoditiesPurchase")
  AuctionHouseFrame.shown = false
  fire("AUCTION_HOUSE_CLOSED")
  if count("CancelCommoditiesPurchase") ~= cancels + 1 or pb.enabled ~= false then error("closing the AH should cancel the price and disable Buy") end
  sizeMain(SIZES[2])
  ns.SetFullscreen(false)
  f:Hide()

  -- leave the game as it was
  for name, fn in pairs(keep) do ah[name] = fn end
  ah.ConfirmPostCommodity, ah.ConfirmPostItem = nil, nil
  ah.GetItemCommodityStatus, ah.CalculateCommodityDeposit, Enum.ItemCommodityStatus, ItemLocation = nil, nil, nil, nil
  BAGS[1] = nil
  COMMODITY, MONEY, WoWGoldFinderDB.ahBuys, AuctionHouseFrame.shown = keepCommodity, keepMoney, keepBuys, keepShown
  for _, v in ipairs(panel.views.buttons) do if v.value == "buy" then v.scripts.OnClick(v) end end
end)

-- K1 the session tracker: each change of your gold goes to the window open at the time; mail from
-- an alt and postage don't count; a /reload or a quick relog carries on; AFK time isn't play; the
-- one line in the title bar (hover: the split; click: the details) at every size
step("session tracker: gold by source, reload and relog, AFK paused, the one line", function()
  local c = ns.Char()
  if not c.session then error("no session after logging in") end
  local keepMoney = MONEY
  -- (windows earlier steps opened and never closed)
  for _, e in ipairs({ "LOOT_CLOSED", "TAXIMAP_CLOSED", "MERCHANT_CLOSED", "MAIL_CLOSED", "TRAINER_CLOSED", "TRADE_CLOSED",
                       "QUEST_FINISHED", "GUILDBANKFRAME_CLOSED" }) do fire(e) end
  NOW = NOW + 5
  local function by(k) return (c.session.by or {})[k] or 0 end
  local KINDS = { "loot", "quest", "vendor", "sales", "ah", "train", "other", "transfer" }
  local b0 = {}
  for _, k in ipairs(KINDS) do b0[k] = by(k) end
  local g0 = c.session.gold
  local function money(d) MONEY = MONEY + d fire("PLAYER_MONEY") end
  -- loot (the game says "You loot ..."), a quest's reward
  fire("CHAT_MSG_MONEY", "You loot 1 Silver, 20 Copper")
  money(120)
  fire("QUEST_TURNED_IN", 123, 50, 300)
  money(300)
  -- a vendor: what you sell and buy while it's open, and gold that lands just after it closes
  fire("MERCHANT_SHOW")
  money(500)
  money(-200)
  fire("MERCHANT_CLOSED")
  money(10)
  NOW = NOW + 5
  money(-50)  -- nothing open: other
  -- the mailbox: an auction sale (its invoice says so), gold from an alt, an auction house refund, postage
  local MAIL = { { "Auction House", 1000, "seller" }, { "Alt", 5000, nil }, { "Auction House", 400, "buyer" } }
  GetInboxHeaderInfo = function(i) local m = MAIL[i] return nil, nil, m[1], "Subject", m[2] end
  GetInboxInvoiceInfo = function(i) return MAIL[i][3] end
  fire("MAIL_SHOW")
  hooks.TakeInboxMoney(1)
  money(1000)
  hooks.TakeInboxMoney(2)
  money(5000)
  hooks.AutoLootMailItem(3)
  money(400)
  money(-30)
  fire("MAIL_CLOSED")
  GetInboxHeaderInfo, GetInboxInvoiceInfo = nil, nil
  fire("TRAINER_SHOW")
  money(-100)
  fire("TRAINER_CLOSED")
  NOW = NOW + 5
  local want = { loot = 120, quest = 300, vendor = 310, other = -50, sales = 1000, ah = 400, train = -100, transfer = 4970 }
  for _, k in ipairs(KINDS) do
    if by(k) - b0[k] ~= (want[k] or 0) then error(string.format("session %s: %d, not %d", k, by(k) - b0[k], want[k] or 0)) end
  end
  if c.session.gold - g0 ~= 120 + 300 + 310 - 50 + 1000 + 400 - 100 then
    error("the session's gold should leave out mail from an alt and postage: " .. (c.session.gold - g0))
  end
  MONEY = keepMoney
  fire("PLAYER_MONEY")
  -- AFK: the clock stops, and starts again when you're back
  NOW = NOW + 600
  local r0 = ns.SessionRecord()
  if not r0 then error("no session record after 10 minutes") end
  local afk0 = c.session.afk or 0
  AFK = true  -- (UnitIsAFK, the fake game's, says AFK)
  fire("PLAYER_FLAGS_CHANGED", "player")
  NOW = NOW + 1200
  if ns.SessionRecord().secs ~= r0.secs then error("time AFK counted as play") end
  AFK = false
  fire("PLAYER_FLAGS_CHANGED", "player")
  NOW = NOW + 60
  if ns.SessionRecord().secs ~= r0.secs + 60 then error("play after AFK should count again") end
  if (c.session.afk or 0) - afk0 ~= 1200 then error("the session should say 20 minutes AFK") end
  AFK = false
  -- a /reload (however long) and a login within 10 minutes carry on; the time away isn't play
  local keepXP = ns.Char().xp  -- (a login saves your XP for the app; the app checks the earlier one)
  local start = c.session.start
  fire("PLAYER_LOGOUT")
  NOW = NOW + 3600
  fire("PLAYER_ENTERING_WORLD", false, true)
  if c.session.start ~= start then error("a /reload should carry on the session") end
  if ns.SessionRecord().secs ~= r0.secs + 60 then error("the time a /reload took counted as play") end
  fire("PLAYER_LOGOUT")
  NOW = NOW + 300
  fire("PLAYER_ENTERING_WORLD", true, false)
  if c.session.start ~= start then error("logging in again within 10 minutes should carry on the session") end
  -- after 10 minutes: a new session, the old one kept (without its bag snapshot)
  local n0 = #(c.sessions or {})
  fire("PLAYER_LOGOUT")
  NOW = NOW + 900
  fire("PLAYER_ENTERING_WORLD", true, false)
  if c.session.start == start or #(c.sessions or {}) ~= n0 + 1 then error("a login after 10 minutes should start a new session") end
  local old = c.sessions[#c.sessions]
  if old.start ~= start or old.bag0 or not old.stop then error("the finished session should be kept, with its end and without its bag snapshot") end
  ns.Char().xp = keepXP
  -- the one line: gold and gold an hour; hover: the split; click: the details
  fire("CHAT_MSG_MONEY", "You loot 2 Gold, 50 Silver")
  money(25000)
  NOW = NOW + 600
  local f = ns.Main()
  f:Show()
  ns.ShowTab("quests")
  local texts = ns.SessionTexts()
  if texts[1] ~= "Session +2|cffffd700g|r · 15|cffffd700g|r/h" then error("the session line: " .. tostring(texts[1])) end
  for _, sz in ipairs(SIZES) do
    sizeMain(sz)
    checkMain(string.format("session line at %dx%d", sz[1], sz[2]))
    local fs = f.session
    if not fs then error("no session line in the title bar") end
    local text = fs.shown ~= false and plainText(fs.text) or ""
    if sz[1] >= 1000 and text ~= "Session +2g · 15g/h" then error(string.format("the session line at %dx%d: '%s'", sz[1], sz[2], text)) end
    if fs.shown ~= false and fs.hover.shown == false then error("the line's hover should show with it") end
  end
  local lines = table.concat(f.session.hover.getLines(), "\n")
  for _, want2 in ipairs({ "^This session", "Gold: %+2g 50s", "  Loot: %+2g 50s", "Bags: ", "Click: your sessions" }) do
    if not plainText(lines):find(want2) then error("the session hover should have '" .. want2 .. "': " .. plainText(lines)) end
  end
  f.session.hover.scripts.OnMouseUp(f.session.hover)
  local d = rawget(f.pages.quests, "details")
  if not d or d.shown == false then error("a click on the session line should open its details") end
  -- the shared detail layout: the header, gold beside the picture, one fact a line, sources as rows
  detailCheck("session details", d, "gold")
  local body = detailText(d)
  for _, want2 in ipairs({ "^Your sessions\n%+2g 50s\n15g.- an hour\n10 min of play", "This session, since .-:\n", "\nLoot: %+2g 50s", "Before this one:", "Your sessions, last 7 days:" }) do
    if not body:find(want2) then error("the session details should have '" .. want2 .. "': " .. body) end
  end
  for _, sz in ipairs(SIZES) do
    sizeMain(sz)
    checkMain(string.format("session details at %dx%d", sz[1], sz[2]))
  end
  d.back.scripts.OnClick(d.back)
  -- the Plan's track record: your sessions against its gold an hour
  local rec = ns.SessionRecordText({ profit = 60000, play = 60 })
  if not rec or not plainText(rec):find("%(the Plan: about 6g 0s an hour%)%.$") then error("the track record line: " .. tostring(rec)) end
  -- the switch off: no line, no record; on again: carries on
  ns.SetFeature("session", false)
  ns.SessionSwitch(false)
  if #ns.SessionTexts() > 0 or (f.session.shown ~= false and plainText(f.session.text) ~= "") then error("the session line shows with its switch off") end
  if ns.SessionRecordText({}) then error("the track record shows with the session switch off") end
  ns.SetFeature("session", true)
  ns.SessionSwitch(true)
  if #ns.SessionTexts() == 0 then error("the session line didn't come back") end
  MONEY = keepMoney
  fire("PLAYER_MONEY")
  sizeMain(SIZES[2])
  ns.SetFullscreen(false)
  f:Hide()
end)

-- K2 the undercut watch: your auctions (asked for once a visit), one search a second when the
-- auction house is ready, who lists cheaper, keep or repost, one cancel per click, the post log
step("undercut watch: your auctions, undercut, keep or repost, one cancel per click, the post log", function()
  local ah, panel = C_AuctionHouse, _G.WoWGoldFinderAH
  local keep = {}
  local NAMES = { "QueryOwnedAuctions", "GetNumOwnedAuctions", "GetOwnedAuctionInfo", "CancelAuction", "SendSearchQuery",
                  "GetNumItemSearchResults", "GetItemSearchResultInfo", "GetItemKeyInfo", "PostCommodity", "PostItem",
                  "ConfirmPostItem", "IsThrottledMessageSystemReady" }
  for _, n in ipairs(NAMES) do keep[n] = ah[n] end
  local keepCommodity, keepShown = COMMODITY, AuctionHouseFrame.shown
  local calls, pressing = {}, nil
  local function count(n) local k = 0 for _, x in ipairs(calls) do if x[1] == n then k = k + 1 end end return k end
  local function logged(id) for _, e in ipairs(WoWGoldFinderDB.posts or {}) do if e.id == id then return e end end end
  local function press(b)
    pressing = b
    b.scripts.OnClick(b, "LeftButton")
    pressing = nil
  end
  local OWNED = {
    { auctionID = 5001, itemKey = { itemID = 2770 }, status = 0, quantity = 20, timeLeftSeconds = 20 * 3600, buyoutAmount = 500 },
    { auctionID = 5002, itemKey = { itemID = 990010 }, status = 0, quantity = 1, timeLeftSeconds = 3600, buyoutAmount = 25000 },
    { auctionID = 5003, itemKey = { itemID = 2589 }, status = 1, quantity = 5, timeLeftSeconds = 0, buyoutAmount = 100 },
    { auctionID = 5004, itemKey = { itemID = 990012 }, status = 0, quantity = 1, timeLeftSeconds = 3600, bidAmount = 100 },
  }
  local READY = true
  ah.QueryOwnedAuctions = function() calls[#calls + 1] = { "QueryOwnedAuctions" } end
  ah.GetNumOwnedAuctions = function() return #OWNED end
  ah.GetOwnedAuctionInfo = function(i) return OWNED[i] end
  ah.GetItemKeyInfo = function(key) return { isCommodity = key.itemID ~= 990010 } end
  ah.SendSearchQuery = function(key) calls[#calls + 1] = { "SendSearchQuery", key.itemID } end
  ah.IsThrottledMessageSystemReady = function() return READY end
  ah.CancelAuction = function(id)
    if pressing and pressing.enabled == false then error("CancelAuction called from a disabled button") end
    calls[#calls + 1] = { "CancelAuction", id }
  end
  -- the post log already has one of them (sold since)
  ns.LogPost(5003, { item = 2589, qty = 5, price = 100, k = "commodity", hours = 24 })

  -- your auctions: asked for once a visit
  fire("AUCTION_HOUSE_CLOSED")
  AuctionHouseFrame.shown = true
  ns.db.settings.ahPanel = true
  fire("AUCTION_HOUSE_SHOW")
  fire("PLAYER_INTERACTION_MANAGER_FRAME_SHOW", 21)
  if count("QueryOwnedAuctions") ~= 1 then error("your auctions should be asked for once a visit, not " .. count("QueryOwnedAuctions") .. " times") end
  local yb
  for _, b in ipairs(panel.views.buttons) do if b.value == "yours" then yb = b end end
  yb.scripts.OnClick(yb)
  if not plainText(panel.list.rows[1].left.text):find("^Looking up your auctions") then error("Yours before the answer: " .. plainText(panel.list.rows[1].left.text)) end
  fire("OWNED_AUCTIONS_UPDATED")
  if plainText(yb.text) ~= "Yours (2)" then error("Yours should count your 2 auctions for sale: " .. plainText(yb.text)) end
  if not (logged(5003) or {}).sold then error("a sold auction should be marked sold in the post log") end
  local e1 = logged(5001)
  if not e1 or e1.item ~= 2770 or e1.qty ~= 20 or e1.price ~= 500 or e1.k ~= "commodity" or e1.char ~= "Brumboldt-Doomlet" or e1.house ~= "home"
    or e1.faction ~= "Horde" or e1.ends ~= NOW + 20 * 3600 then
    error("an auction you posted before should join the post log")
  end
  if logged(5004) then error("a bid-only auction joined the post log") end

  -- one search a second, only when the auction house is ready
  local s0 = count("SendSearchQuery")
  READY = false
  runTickers(1)
  if count("SendSearchQuery") ~= s0 then error("searched while the auction house was busy") end
  READY = true
  runTickers(1)
  if count("SendSearchQuery") ~= s0 + 1 then error("one search a second, not " .. (count("SendSearchQuery") - s0)) end
  runTickers(1)
  if count("SendSearchQuery") ~= s0 + 2 then error("the second item wasn't searched") end
  -- the listings: others' units cheaper than yours (yours and your alts' left out)
  COMMODITY = { { unitPrice = 400, quantity = 30 }, { unitPrice = 500, quantity = 25, numOwnerItems = 20 }, { unitPrice = 600, quantity = 10 } }
  fire("COMMODITY_SEARCH_RESULTS_UPDATED", 2770)
  local ITEMS = { { auctionID = 9, buyoutAmount = 20000, quantity = 1, owners = { "Someone" } },
                  { auctionID = 5002, buyoutAmount = 25000, quantity = 1, owners = { "player" } },
                  { auctionID = 10, buyoutAmount = 19000, quantity = 1, containsAccountItem = true },
                  { auctionID = 11, buyoutAmount = 18000, quantity = 1, containsOwnerItem = true },
                  { auctionID = 12, buyoutAmount = 30000, quantity = 1 } }
  ah.GetNumItemSearchResults = function() return #ITEMS end
  ah.GetItemSearchResultInfo = function(_, i) return ITEMS[i] end
  fire("ITEM_SEARCH_RESULTS_UPDATED", { itemID = 990010 })
  runTickers(2)
  if count("SendSearchQuery") ~= s0 + 2 then error("searched again with every item checked") end
  -- the rows: name, your price, the tag; hover: how many cheaper and the lowest
  local function rowFor(id)
    for _, r in ipairs(panel.list.rows) do if r.shown ~= false and r.data and r.data.item == id then return r end end
    error("no Yours row for " .. id)
  end
  local function hover(r)
    GameTooltip.lines, GameTooltip.text = {}, nil
    r.scripts.OnEnter(r)
    return plainText(tostring(GameTooltip.text) .. "\n" .. table.concat(GameTooltip.lines or {}, "\n"))
  end
  for _, x in ipairs({ { 2770, "Item2770 x20", 500, "30 cheaper, lowest 4s 0c" }, { 990010, "Item990010", 25000, "1 cheaper, lowest 2g 0s" } }) do
    local r = rowFor(x[1])
    if plainText(r.left.text) ~= x[2] or plainText(r.right.text) ~= plainText(ns.Money(x[3])) or plainText(r.badge.text) ~= "undercut" then
      error(string.format("the Yours row for %d: %s | %s | %s", x[1], plainText(r.left.text), plainText(r.right.text), plainText(r.badge.text)))
    end
    if not hover(r):find(x[4], 1, true) then error("the undercut row's hover should say '" .. x[4] .. "': " .. hover(r)) end
  end
  if plainText(panel.caption.text) ~= "2 of your 2 auctions undercut. Click one: keep or repost." then error("Yours caption: " .. plainText(panel.caption.text)) end
  layoutCheck("AH panel [Yours] (undercut)", panel, panel:GetWidth(), panel:GetHeight())
  glanceCheck("AH panel [Yours] (undercut)", panel.body)

  -- keep or repost: a copper under the cheapest (gear in whole silver), never above market value,
  -- and only when it pays after the lost deposit
  local near = function(a, b) return math.abs(a - b) <= 1e-3 * math.max(1, b) end
  for _, x in ipairs({ { 20, 30, 10, 3.0, 24, 0.011169312542910537 }, { 1, 0, 0.5, 3.0, 24, 0.24016431434840746 },
                       { 5, 0, 3, 1.0, 8, 0.9993110772605646 }, { 30, 5, 12, 3.0, 24, 7.139461501202393 },
                       { 100, 1900, 2000, 3.0, 24, 72.69270981053984 }, { 60, 2000, 2000, 3.0, 24, 21.166559581239586 } }) do
    local got = ns.ExpectedSold(x[1], x[2], x[3], x[4], x[5])
    if not near(got, x[6]) then error(string.format("ExpectedSold(%s, %s, %s, %s, %s) = %f, the planner says %f", x[1], x[2], x[3], x[4], x[5], got, x[6])) end
  end
  local prices = WoWGoldFinderData.prices
  prices[990010] = { 30000, 0, 0.5, 1, 20000, 1 }
  local gear = { item = 990010, k = "item", qty = 1, unit = 25000, ahead = 1, lowest = 20067, checked = NOW, ends = NOW + 3600, dep = 100 }
  local kind, line, price = ns.UndercutVerdict(gear)
  if kind ~= "repost" or price ~= 20000 or not plainText(line):find("^Repost at 2g 0s: %+.* after the lost deposit%.$") then
    error("gear undercut by 2g 0s 67c should repost at 2g 0s (whole silver): " .. tostring(kind) .. " " .. plainText(tostring(line)))
  end
  prices[990010][1] = 15000
  kind, line, price = ns.UndercutVerdict(gear)
  if kind ~= "repost" or price ~= 15000 then error("a repost should never be above market value: " .. tostring(price)) end
  prices[990011] = { 1000, 0, 3, 1, 400, 100 }
  local ore = { item = 990011, k = "commodity", qty = 5, unit = 600, ahead = 10, lowest = 401, checked = NOW, ends = NOW + 3600, dep = 10 }
  kind, line, price = ns.UndercutVerdict(ore)
  if kind ~= "repost" or price ~= 400 then error("a commodity should repost a copper under the cheapest: " .. tostring(price) .. " " .. plainText(tostring(line))) end
  prices[990011][3] = 5000
  ore.ends = NOW + 20 * 3600
  kind, line = ns.UndercutVerdict(ore)
  if kind ~= "keep" or line ~= "Keep: sells in <1h." then error("an auction that sells anyway should be kept: " .. tostring(line)) end
  prices[990011][3] = 0
  kind, line = ns.UndercutVerdict(ore)
  if kind ~= "keep" or not line:find("^Keep: too few sales") then error("with no sales to go on, keep: " .. tostring(line)) end
  ore.ahead = 0
  kind, line = ns.UndercutVerdict(ore)
  if kind ~= "keep" or line ~= "Keep: yours is the cheapest." then error("not undercut: " .. tostring(line)) end
  prices[990010], prices[990011] = nil, nil

  -- Cancel (in the details): one cancel per click; the auction leaves Yours and the log says so
  local r = rowFor(2770)
  r.scripts.OnClick(r, "LeftButton")
  local d = rawget(panel.body, "details")
  if not d or d.shown == false then error("a click on a Yours row should open its details") end
  detailCheck("Yours details", d, "item")
  -- keep or repost: one of the facts beside the picture
  if not plainText(d.facts.text):find("Keep:", 1, true) and not plainText(d.facts.text):find("Repost at", 1, true) then
    error("the details should say keep or repost: " .. detailText(d))
  end
  local b
  for _, x in ipairs(d.actions) do if x.shown ~= false and x.trade then b = x end end
  if not b or plainText(b.text) ~= "Cancel" or b.enabled == false then error("the details should have Cancel") end
  layoutCheck("AH panel (details: Cancel)", panel, panel:GetWidth(), panel:GetHeight())
  press(b)
  press(b)
  if count("CancelAuction") ~= 1 or calls[#calls][2] ~= 5001 then error("Cancel should cancel auction 5001 once, not " .. count("CancelAuction") .. " times") end
  if plainText(b.text) ~= "Cancelling..." or b.enabled ~= false then error("while cancelling: " .. plainText(b.text)) end
  local n = #printed
  fire("AUCTION_CANCELED", 5001)
  if not table.concat(printed, "\n", n + 1):find("Cancelled Item2770: it comes back by mail.", 1, true) then error("no message after cancelling") end
  if not logged(5001).cancelled then error("the post log should say 5001 was cancelled") end
  if b.enabled ~= false then error("Cancel for an auction no longer listed should be off") end
  press(b)
  if count("CancelAuction") ~= 1 then error("cancelled an auction no longer listed") end
  d.back.scripts.OnClick(d.back)
  if plainText(yb.text) ~= "Yours (1)" then error("a cancelled auction should leave Yours: " .. plainText(yb.text)) end
  -- away from the auction house: Cancel is off
  local t = { left = "Probe", item = 990010, trade = { kind = "cancel", auction = 5002, item = 990010, qty = 1 } }
  AuctionHouseFrame.shown = false
  d = ns.OpenDetails(panel.list, t)
  for _, x in ipairs(d.actions) do if x.shown ~= false and x.trade then b = x end end
  if b.enabled ~= false then error("Cancel should be off away from the auction house") end
  press(b)
  if count("CancelAuction") ~= 1 then error("cancelled away from the auction house") end
  AuctionHouseFrame.shown = true
  d.back.scripts.OnClick(d.back)

  -- the post log: our Post button's posts came back with their auction IDs (the test above)
  local p99 = logged(99)
  if not p99 or p99.item ~= 2770 or p99.qty ~= 40 or not p99.price then error("our Post button's post should be in the post log with its auction ID") end
  -- Blizzard's Sell tab: its posts go through the same calls, hooked when the auction house opens
  C_Item.GetItemID = function(loc) return loc.item end
  ah.PostCommodity = function() return false end
  ah.PostItem = function() return true end
  ah.ConfirmPostItem = function() end
  fire("AUCTION_HOUSE_CLOSED")
  fire("AUCTION_HOUSE_SHOW")
  ah.PostCommodity({ item = 2770 }, 3, 10, 777)
  fire("AUCTION_HOUSE_AUCTION_CREATED", 6001)
  local e = logged(6001)
  if not e or e.item ~= 2770 or e.qty ~= 10 or e.price ~= 777 or e.k ~= "commodity" or e.ends ~= NOW + 24 * 3600 then
    error("a post from Blizzard's window should be in the post log")
  end
  -- a post to confirm: the confirmation is the same post, logged once
  ah.PostItem({ item = 990010 }, 3, 1, nil, 26000)
  fire("AUCTION_HOUSE_POST_WARNING")
  ah.ConfirmPostItem({ item = 990010 }, 3, 1, nil, 26000)
  fire("AUCTION_HOUSE_AUCTION_CREATED", 6002)
  fire("AUCTION_HOUSE_AUCTION_CREATED", 6003)
  if not logged(6002) or logged(6002).item ~= 990010 or logged(6002).price ~= 26000 then error("a confirmed post should be logged") end
  if logged(6003) then error("an auction ID with no post waiting was logged") end
  -- a post never confirmed is dropped when the next one starts
  ah.PostItem({ item = 990012 }, 3, 1, nil, 5000)
  fire("AUCTION_HOUSE_POST_WARNING")
  ah.PostCommodity({ item = 2589 }, 3, 4, 90)
  fire("AUCTION_HOUSE_AUCTION_CREATED", 6004)
  if not logged(6004) or logged(6004).item ~= 2589 then error("a post never confirmed took the next post's auction ID") end
  -- the game says one sold
  ERR_AUCTION_SOLD_S = "A buyer has been found for your auction of %s."
  fire("CHAT_MSG_SYSTEM", "A buyer has been found for your auction of Item990010.")
  ERR_AUCTION_SOLD_S = nil
  if not logged(5002).sold or logged(6002).sold then error("the sold message should mark the oldest auction of that item sold") end

  -- the switch off: no watch, no post log, no Cancel
  ns.SetFeature("undercut", false)
  ns.UndercutSwitch(false)
  yb.scripts.OnClick(yb)
  if not plainText(panel.list.rows[1].left.text):find("is off") then error("Yours with the switch off: " .. plainText(panel.list.rows[1].left.text)) end
  if ns.LogPost(7001, { item = 2770, qty = 1, price = 5 }) then error("a post was logged with the switch off") end
  d = ns.OpenDetails(panel.list, t)
  for _, x in ipairs(d.actions) do if x.shown ~= false and x.trade then error("Cancel shows with its switch off") end end
  d.back.scripts.OnClick(d.back)
  local q0 = count("QueryOwnedAuctions")
  fire("AUCTION_HOUSE_CLOSED")
  fire("AUCTION_HOUSE_SHOW")
  if count("QueryOwnedAuctions") ~= q0 then error("your auctions were asked for with the switch off") end
  ns.SetFeature("undercut", true)
  ns.UndercutSwitch(true)
  if count("QueryOwnedAuctions") ~= q0 + 1 then error("switched on again at the auction house, your auctions should be asked for") end

  -- leave the game as it was
  fire("AUCTION_HOUSE_CLOSED")
  for _, nm in ipairs(NAMES) do ah[nm] = keep[nm] end
  C_Item.GetItemID = nil
  COMMODITY, AuctionHouseFrame.shown = keepCommodity, keepShown
  for _, v in ipairs(panel.views.buttons) do if v.value == "buy" then v.scripts.OnClick(v) end end
end)

step("fullscreen: fills the screen, remembered, no resize grip, back to the window", function()
  local f = ns.Main()
  f:SetSize(760, 560)
  f.scripts.OnSizeChanged(f)
  UIParent:SetSize(1920, 1080)
  f.full.scripts.OnClick(f.full)
  if not f.fullscreen or not ns.db.settings.fullscreen then error("the fullscreen button didn't go fullscreen") end
  local w, h = f:GetWidth(), f:GetHeight()
  if w < 1880 or h < 1040 or w > 1920 or h > 1080 then error(string.format("fullscreen is %dx%d on a 1920x1080 screen", w, h)) end
  if f.grip.shown ~= false then error("the resize grip should be hidden while fullscreen") end
  if f.pages.quests.pw ~= w - 24 then error("pages weren't laid out again for fullscreen") end
  f.full.scripts.OnClick(f.full)
  if f.fullscreen or ns.db.settings.fullscreen then error("the button didn't go back to the window") end
  if f:GetWidth() ~= 760 or f:GetHeight() ~= 560 then error(string.format("back to %dx%d, not the window's 760x560", f:GetWidth(), f:GetHeight())) end
  if f.grip.shown == false then error("the resize grip should be back") end
  -- /wgf full, and it's remembered across a reload
  SlashCmdList.WOWGOLDFINDER("full")
  if not f.fullscreen then error("/wgf full didn't go fullscreen") end
  if not (ns.HelpText()):find("/wgf full") then error("/wgf help doesn't mention /wgf full") end
  if not table.concat(UISpecialFrames, ","):find("WoWGoldFinderMain") then error("Esc wouldn't close the window") end
  SlashCmdList.WOWGOLDFINDER("full")
  if f.fullscreen then error("/wgf full again should go back to the window") end
  UIParent:SetSize(400, 300)
  f:Hide()
end)

-------------------------------------------------------------------------------
-- the stories of docs/UX_REVIEW.md, one step each (1.12)
-------------------------------------------------------------------------------
step("names (UX 1.1, 6.1, H6): Plan, Enemies, Rank by, Include unproven, Patterns, XP quests", function()
  local labels = {}
  for _, t in ipairs(ns.tabs) do labels[t.key] = t.label end
  if labels.quests ~= "Plan" or labels.bestiary ~= "Enemies" then error("tab names: " .. tostring(labels.quests) .. ", " .. tostring(labels.bestiary)) end
  local f = ns.Main()
  ns.ShowTab("quests")
  local q = f.pages.quests
  if q.rank.caption.text ~= "Rank by:" then error("Plan's ranking is captioned " .. tostring(q.rank.caption.text)) end
  for key, page in pairs({ quests = q, deals = f.pages.deals, crafting = f.pages.crafting }) do
    if page.show.text ~= "Include unproven" then error(key .. ": the unproven switch reads " .. tostring(page.show.text)) end
  end
  if f.pages.market.chips.buttons[1].text ~= "Patterns" then error("Market's first chip: " .. tostring(f.pages.market.chips.buttons[1].text)) end
  -- L7: alerts are set from any item here (the item view's alert editor) or in the app
  for _, b in ipairs(f.pages.market.chips.buttons) do
    if b.value == "alerts" then
      GameTooltip.lines = {}
      b.scripts.OnEnter(b)
      if not table.concat(GameTooltip.lines, " "):find("Set them from any item here or in the app", 1, true) then
        error("the Alerts chip tip: " .. table.concat(GameTooltip.lines, " "))
      end
    end
  end
  local goals = {}
  for _, b in ipairs(f.pages.farming.goal.buttons) do goals[#goals + 1] = b.text end
  if table.concat(goals, ",") ~= "Gold,XP,XP quests" then error("Farming goals: " .. table.concat(goals, ",")) end
  if f.pages.bestiary.asLevel.label.text ~= "At level:" then error("Enemies' level box: " .. tostring(f.pages.bestiary.asLevel.label.text)) end
  -- the section switches have no caption (M10)
  for key, c in pairs({ quests = q.section, deals = f.pages.deals.view, gathering = f.pages.gathering.view, market = f.pages.market.chips,
                        party = f.pages.party.section, settings = f.pages.settings.pageChoice }) do
    if (c.caption.text or "") ~= "" then error(key .. "'s section switch has a caption: " .. c.caption.text) end
  end
  f:Hide()
end)

step("default ranking: Return on gold for new installs; upgraders keep Profit per hour (UX 1.3, J4)", function()
  local s = ns.db.settings
  local keepMode, keepChosen = s.mode, s.modeChosen
  -- a new install: no settings saved yet
  WoWGoldFinderDB.settings = nil
  fire("ADDON_LOADED", "WoWGoldFinder")
  if ns.db.settings.mode ~= "gold" then error("a new install should start on Return on gold, got " .. tostring(ns.db.settings.mode)) end
  WoWGoldFinderDB.settings = s
  -- an upgrade from before 1.12: the old default (per hour) stays
  s.mode, s.modeChosen = "hour", nil
  fire("ADDON_LOADED", "WoWGoldFinder")
  if ns.db.settings ~= s or ns.db.settings.mode ~= "hour" then error("an upgrader's Profit per hour should stay, got " .. tostring(ns.db.settings.mode)) end
  ns.db.settings.mode, ns.db.settings.modeChosen = "hour", true
  fire("ADDON_LOADED", "WoWGoldFinder")
  if ns.db.settings.mode ~= "hour" then error("a ranking you picked yourself must stay") end
  ns.db.settings.mode = nil
  if ns.PlanMode() ~= "gold" then error("no saved ranking should mean Return on gold") end
  ns.ShowTab("quests")
  local page = ns.main.pages.quests
  ns.db.settings.modeChosen = nil
  local b = page.rank.buttons[2]
  b.scripts.OnClick(b)
  if not ns.db.settings.modeChosen then error("picking a ranking should mark it as your choice") end
  ns.db.settings.mode, ns.db.settings.modeChosen = keepMode, keepChosen
  ns.main:Hide()
end)

step("Plan / Left out / Gone, the status line, the summary hover (UX 1.3 H9, M18, L8)", function()
  ns.ShowTab("quests")
  local page = ns.main.pages.quests
  local labels = {}
  for _, b in ipairs(page.section.buttons) do labels[#labels + 1] = b.text end
  local all = table.concat(labels, ",")
  if not (all:find("^Plan %(%d+%)") and all:find("Left out %(%d+%)") and all:find("Gone %(%d+%)")) then error("sections: " .. all) end
  for _, v in ipairs({ "left", "gone", "plan" }) do
    for _, b in ipairs(page.section.buttons) do if b.value == v then b.scripts.OnClick(b) end end
    if (ns.db.settings.planView or "plan") ~= v then error("section " .. v .. " not shown") end
  end
  -- the hover has the rest: the choices, the record
  local lines = table.concat(page.summaryHover.getLines(), "\n")
  if not lines:find("Return on gold") and not lines:find("Profit per hour") and not lines:find("Quick") then error("summary hover: " .. lines) end
  -- L8: old prices say what to do
  local keepAge, keepAt = ns.DataAgeHours, ns.AtAH
  ns.DataAgeHours = function() return 5 end
  ns.AtAH = function() return false end
  local text = ns.PlanStatusText(0, 0)
  ns.DataAgeHours, ns.AtAH = keepAge, keepAt
  if not text:find("Reload prices loads the app's newest") then error("L8 wording: " .. text) end
  ns.main:Hide()
end)

step("Reload prices away from the AH, Scan at it (UX 6.4 L12)", function()
  local f = ns.Main()
  local shown = AuctionHouseFrame and AuctionHouseFrame.shown
  if AuctionHouseFrame then AuctionHouseFrame.shown = false end
  ns.ShowTab("quests")
  if f.refresh.text ~= "Reload prices" then error("away from the AH the button reads " .. tostring(f.refresh.text)) end
  if AuctionHouseFrame then
    AuctionHouseFrame.shown = true
    ns.UpdateRefreshButton()
    if f.refresh.text ~= "Scan" then error("at the AH the button reads " .. tostring(f.refresh.text)) end
    AuctionHouseFrame.shown = shown
    ns.UpdateRefreshButton()
  end
  f:Hide()
end)

step("every hint has a hover with the whole text (UX 6.4 L9)", function()
  local f = ns.Main()
  for _, tab in ipairs(ns.tabs) do
    ns.ShowTab(tab.key)
    local page = f.pages[tab.key]
    if page.hint then
      if not page.hint.hover then error(tab.key .. "'s hint has no hover") end
      local lines = table.concat(page.hint.hover.getLines(), "\n")
      if not lines:find(page.hint.text, 1, true) then error(tab.key .. "'s hint hover lacks its text") end
    elseif tab.key ~= "settings" then
      error(tab.key .. " has no hint")
    end
  end
  -- Farming: a hint for each goal (M8)
  ns.ShowTab("farming")
  local page, said = f.pages.farming, {}
  for _, b in ipairs(page.goal.buttons) do
    b.scripts.OnClick(b)
    said[page.hint.text] = true
  end
  local n = 0
  for _ in pairs(said) do n = n + 1 end
  if n ~= #page.goal.buttons then error("Farming should have a hint per goal, has " .. n) end
  page.goal.buttons[1].scripts.OnClick(page.goal.buttons[1])
  f:Hide()
end)

step("the AH panel stays on your view and counts the deals (M14); Buy rows say plan or quest (H10)", function()
  fire("AUCTION_HOUSE_SHOW")
  local panel = _G.WoWGoldFinderAH
  local function button(v) for _, b in ipairs(panel.views.buttons) do if b.value == v then return b end end end
  button("buy").scripts.OnClick(button("buy"))
  fire("COMMODITY_SEARCH_RESULTS_UPDATED", 2770)
  if ns.AHView() ~= "buy" then error("a deal switched the AH panel to " .. tostring(ns.AHView())) end
  if not tostring(button("deals").text):find("^Deals %(%d+%)$") then error("the Deals button should count: " .. tostring(button("deals").text)) end
  local subs = {}
  for _, r in ipairs(panel.list.rows) do if r.shown ~= false then subs[#subs + 1] = r.data and r.data.sub or "" end end
  local all = table.concat(subs, "\n")
  local homeBuys = 0
  for _, s in ipairs(ns.CurrentPlan(true).shopping) do if s.house == "home" then homeBuys = homeBuys + 1 end end
  if homeBuys > 0 and not all:find("your plan: buy") then error("Buy rows don't say they're your plan's: " .. all) end
  for _, line in ipairs(subs) do
    if line ~= "" and not (line:find("your plan") or line:find("your quest")) then error("a Buy row without its source: " .. line) end
  end
  fire("AUCTION_HOUSE_CLOSED")
end)

step("party chat: 2-3 lines with the steps (M16); raid chat and raid messages in a raid", function()
  local keepGroup = IN_GROUP
  IN_GROUP = true
  local t = { id = "t:chat", title = "Flip Copper Ore", zone = "Orgrimmar", profit = 12345,
              steps = { { ["do"] = "buy", item = 2770, qty = 20, max = 500, house = "home" },
                        { ["do"] = "post", item = 2770, qty = 20, price = 900, house = "home" } } }
  local c0 = #chat
  ns.ShareQuest(t)
  local said = {}
  for i = c0 + 1, #chat do said[#said + 1] = chat[i] end
  if #said < 2 or #said > 3 then error("party chat should get 2-3 lines, got " .. #said .. ": " .. table.concat(said, " | ")) end
  if not said[1]:find("^PARTY: %[Gold Finder%] Flip Copper Ore %- Orgrimmar") then error("first line: " .. said[1]) end
  if not said[2]:find("^PARTY: 1%) Buy ") or not said[2]:find("; 2%) Post ") then error("steps line: " .. said[2]) end
  for _, l in ipairs(said) do
    if l:find("|c") or l:find("|T") or #l > 250 + 8 then error("chat line not plain or too long: " .. l) end
  end
  -- a route: its first stops
  local lines = ns.ShareLines({ id = "route:x", title = "Mining loop", zone = "Westfall", waypoints = { { 100, 200 }, { 300, 400 } } })
  if not (lines[2] or ""):find("Stops in Westfall: 10%.0, 20%.0 > 30%.0, 40%.0") then error("route stops: " .. tostring(lines[2])) end
  -- a long one: at most 3 lines, the last ending "..."
  local many = { id = "t:long", title = "Long", steps = {} }
  for i = 1, 30 do many.steps[i] = { ["do"] = "buy", item = 2770, qty = i, max = 500, house = "home" } end
  lines = ns.ShareLines(many)
  if #lines ~= 3 or not lines[3]:find("%.%.%.$") then error("a long quest should be 3 lines ending '...': " .. #lines) end
  for _, l in ipairs(lines) do if #l > 250 then error("a chat line over 250 characters") end end
  -- in a raid: raid chat and raid addon messages, and quests come in over the raid
  RAID = true
  local a0, c1 = #addonMessages, #chat
  ns.ShareQuest(t)
  if not chat[c1 + 1]:find("^RAID: ") then error("in a raid the quest should go to raid chat: " .. chat[c1 + 1]) end
  if addonMessages[#addonMessages][3] ~= "RAID" then error("in a raid the addon message should go to RAID") end
  ns.incoming["t:chat"] = nil
  for i = a0 + 1, #addonMessages do local m = addonMessages[i]; fire("CHAT_MSG_ADDON", m[1], m[2], "RAID", "Tessa-Ironbrook") end
  if not ns.incoming["t:chat"] then error("a quest shared over the raid wasn't received") end
  RAID = false
  -- Shared quests: their own section, with a count; right-click dismisses
  ns.ShowTab("party")
  local page = ns.main.pages.party
  local sharedB
  for _, b in ipairs(page.section.buttons) do if b.value == "shared" then sharedB = b end end
  if not tostring(sharedB.text):find("^Shared quests %(%d+%)$") then error("the Shared quests button should count: " .. tostring(sharedB.text)) end
  sharedB.scripts.OnClick(sharedB)
  local row
  for _, r in ipairs(page.list.rows) do if r.shown ~= false and (r.left.text or ""):find("Flip Copper Ore") then row = r end end
  if not row then error("the shared quest isn't in Shared quests") end
  if page.addName.shown ~= false then error("Shared quests shouldn't show the add-by-name row") end
  row.scripts.OnClick(row, "RightButton")
  if ns.incoming["t:chat"] then error("right-click should dismiss a shared quest") end
  for _, b in ipairs(page.section.buttons) do if b.value == "people" then b.scripts.OnClick(b) end end
  IN_GROUP = keepGroup
  ns.main:Hide()
end)

step("party messages (H3): 10 at once, then 1 a second; held back, sent again; refused or blocked, said once; your own name exactly", function()
  local keepGroup, keepAfter, keepSend = IN_GROUP, C_Timer.After, C_ChatInfo.SendAddonMessage
  IN_GROUP = true
  local timers = {}
  C_Timer.After = function(delay, fn) timers[#timers + 1] = { delay, fn } end
  local function tick()
    local t = table.remove(timers, 1)
    if t[1] < 1 then error("parts after the 10th should wait a second, not " .. t[1]) end
    NOW = NOW + t[1]
    t[2]()
  end
  local function lines(n, pattern)
    local c = 0
    for i = n + 1, #printed do if printed[i]:find(pattern) then c = c + 1 end end
    return c
  end
  local wps = {}
  for i = 1, 400 do wps[i] = { 100 + i, 200 + i } end
  local long = { id = "route:long", title = "Long loop", map = 1436, waypoints = wps }
  local parts = #ns.Chunk(ns.EncodeQuest(long), 240)
  if parts <= 12 or parts > 40 then error("the probe route should take 13-40 parts: " .. parts) end

  -- a long quest: 10 parts at once, then 1 a second; a part the game holds back goes again
  NOW = NOW + 60
  local a0 = #addonMessages
  ns.ShareQuest(long)
  if #addonMessages - a0 ~= 10 then error("the first burst should be 10 parts, sent " .. (#addonMessages - a0) .. " of " .. parts) end
  tick()
  if #addonMessages - a0 ~= 11 then error("a second later one more part should go: " .. (#addonMessages - a0)) end
  local held = false
  C_ChatInfo.SendAddonMessage = function(...)
    if not held then held = true return 3 end  -- Enum.SendAddonMessageResult.AddonMessageThrottle
    return keepSend(...)
  end
  tick()
  if not held or #addonMessages - a0 ~= 11 then error("a part the game held back counted as sent") end
  while #timers > 0 do tick() end
  if #addonMessages - a0 ~= parts then error("every part should go in the end: " .. (#addonMessages - a0) .. " of " .. parts) end
  ns.incoming[long.id] = nil
  for i = a0 + 1, #addonMessages do local m = addonMessages[i]; fire("CHAT_MSG_ADDON", m[1], m[2], "PARTY", "Tessa-Ironbrook") end
  local got = ns.incoming[long.id]
  if not got or #got.waypoints ~= 400 then error("the long route didn't arrive whole") end
  ns.incoming[long.id] = nil

  -- the game refuses a part (addon chat locked down): the rest is dropped, said in one line
  local n = #printed
  C_ChatInfo.SendAddonMessage = function() return 11 end  -- Enum.SendAddonMessageResult.AddOnMessageLockdown
  NOW = NOW + 60
  ns.ShareQuest(long)
  if lines(n, "Couldn't send Long loop to your party's addons%.") ~= 1 or #timers > 0 then error("a refused quest should be said once and dropped") end
  -- held back every time: tried again a few times, then said in one line
  n = #printed
  C_ChatInfo.SendAddonMessage = function() return 3 end
  ns.ShareQuest(long)
  local ticks = 0
  while #timers > 0 and ticks < 50 do tick() ticks = ticks + 1 end
  if #timers > 0 or ticks < 2 or lines(n, "Couldn't send Long loop") ~= 1 then error("a quest held back for good should be said once (" .. ticks .. " tries)") end
  C_ChatInfo.SendAddonMessage = keepSend

  -- chat locked down (C_ChatInfo.InChatMessagingLockdown): nothing is sent, said in one line
  n = #printed
  local c0, a1 = #chat, #addonMessages
  C_ChatInfo.InChatMessagingLockdown = function() return true end
  ns.ShareQuest(long)
  if #chat ~= c0 or #addonMessages ~= a1 or lines(n, "Party chat is blocked here: Long loop wasn't shared%.") ~= 1 then
    error("a quest shared while chat is locked down should send nothing and say so once")
  end
  -- locked down halfway: the rest is dropped, said once
  C_ChatInfo.InChatMessagingLockdown = nil
  NOW = NOW + 60
  ns.ShareQuest(long)
  C_ChatInfo.InChatMessagingLockdown = function() return true end
  n = #printed
  tick()
  if #timers > 0 or lines(n, "Couldn't send Long loop") ~= 1 then error("parts locked down halfway should be dropped and said once") end
  C_ChatInfo.InChatMessagingLockdown = nil

  -- party chat lines go through C_ChatInfo.SendChatMessage (the global one is going away)
  local viaC = {}
  C_ChatInfo.SendChatMessage = function(msg, channel) viaC[#viaC + 1] = channel .. ": " .. msg end
  c0 = #chat
  local small = { id = "route:me", title = "Short loop", map = 1436, waypoints = { { 100, 200 } } }
  a1 = #addonMessages
  ns.ShareQuest(small)
  C_ChatInfo.SendChatMessage = nil
  if #viaC == 0 or #chat ~= c0 or not viaC[1]:find("^PARTY: %[Gold Finder%] Short loop") then error("party chat should use C_ChatInfo.SendChatMessage") end

  -- your own messages are skipped by your exact name (with or without the realm): Bob isn't Bobby
  local mine = {}
  for i = a1 + 1, #addonMessages do mine[#mine + 1] = addonMessages[i] end
  local function from(sender)
    ns.incoming[small.id] = nil
    for _, m in ipairs(mine) do fire("CHAT_MSG_ADDON", m[1], m[2], "PARTY", sender) end
    local ok = ns.incoming[small.id] ~= nil
    ns.incoming[small.id] = nil
    return ok
  end
  if from("Brumboldt-Doomlet") or from("Brumboldt") then error("your own quest came back as shared with you") end
  if not from("Brumboldtson-Doomlet") then error("a player whose name starts with yours was ignored") end
  if not from("Brumboldt-Otherrealm") then error("a player with your name on another realm was ignored") end

  if #timers > 0 then error("parts left waiting") end
  C_Timer.After, IN_GROUP = keepAfter, keepGroup
end)

step("guards (H4): an empty realm keeps your character's key; saved data too big to load is said once", function()
  local keepFull, keepRealm = UnitFullName, GetRealmName
  local function key() return (ns.CharKey()) end
  local function as(name, realm, realmName)
    UnitFullName = function(u) if u == "player" then return name, realm end return keepFull(u) end
    GetRealmName = function() return realmName end
  end
  -- the game hands back an empty realm: the last one saved for you (never "Brumboldt-")
  as("Brumboldt", "", "")
  if key() ~= "Brumboldt-Doomlet" then error("an empty realm should keep your key: " .. key()) end
  if ns.Char().surname ~= "Doomlet" then error("an empty realm wiped your saved realm") end
  as("Brumboldt", nil, nil)
  if key() ~= "Brumboldt-Doomlet" then error("no realm should keep your key: " .. key()) end
  -- your own party messages are still yours
  local small = { id = "route:me2", title = "Short loop", map = 1436, waypoints = { { 100, 200 } } }
  local a0 = #addonMessages
  ns.ShareQuest(small)
  for i = a0 + 1, #addonMessages do local m = addonMessages[i]; fire("CHAT_MSG_ADDON", m[1], m[2], "PARTY", "Brumboldt-Doomlet") end
  if ns.incoming[small.id] then error("with no realm from the game your own quest came back as shared") end
  -- nobody of that name saved: the realm's name, else "?"
  as("Newbie", "", "")
  if key() ~= "Newbie-?" then error("a new character with no realm: " .. key()) end
  as("Newbie", "", "Doomlet")
  if key() ~= "Newbie-Doomlet" then error("a new character should take the realm's name: " .. key()) end
  UnitFullName, GetRealmName = keepFull, keepRealm
  if key() ~= "Brumboldt-Doomlet" then error("the key changed back: " .. key()) end

  -- SAVED_VARIABLES_TOO_LARGE: one short line, once; another addon's isn't ours
  local n = #printed
  fire("SAVED_VARIABLES_TOO_LARGE", "SomeOtherAddon")
  fire("SAVED_VARIABLES_TOO_LARGE", "WoWGoldFinder")
  fire("SAVED_VARIABLES_TOO_LARGE", "WoWGoldFinder")
  local said = {}
  for i = n + 1, #printed do said[#said + 1] = printed[i] end
  if #said ~= 1 or not said[1]:find("too big to load: this session won't be saved%.$") then
    error("saved data too big should be said once: " .. table.concat(said, " | "))
  end
end)

step("old prices: the header note says Update and one click loads the newest", function()
  local f = _G.WoWGoldFinderMain
  local keepSnap, keepShown, keepRange = d.snapshot, AuctionHouseFrame.shown, d.range
  AuctionHouseFrame.shown = false
  -- the prices' age: your auction house's newest snapshot (range.newest, the app's one rule), else d.snapshot
  d.range = nil
  d.snapshot = NOW - 6 * 3600
  ns.ShowTab("market")
  if not tostring(f.age.text):find("Update") then error("old prices but no Update in the note: " .. tostring(f.age.text)) end
  local r0 = reloads
  f.ageHover.scripts.OnMouseUp(f.ageHover)
  if reloads ~= r0 + 1 then error("clicking the old-prices note didn't load the newest") end
  d.snapshot = NOW - 600
  ns.ShowTab("market")
  if tostring(f.age.text):find("Update") then error("fresh prices still say Update") end
  f.ageHover.scripts.OnMouseUp(f.ageHover)
  if reloads ~= r0 + 1 then error("clicking a fresh note reloaded") end
  -- one rule: the newest of your own auction house counts, not a fresher one elsewhere
  d.range = {from = NOW - 3 * 86400, to = NOW - 600, newest = NOW - 3 * 3600}
  ns.ShowTab("market")
  if not tostring(f.age.text):find("Update") then error("home prices 3h old should say Update: " .. tostring(f.age.text)) end
  if ns.IsLive() or not ns.PricesOld() or not ns.RangeText():find("not live") then
    error("home prices 3h old: one rule says old everywhere")
  end
  d.range.newest = NOW - 1800
  if not ns.IsLive() or ns.PricesOld() or ns.RangeText():find("not live") then
    error("home prices 30 min old: one rule says live everywhere")
  end
  d.snapshot, AuctionHouseFrame.shown, d.range = keepSnap, keepShown, keepRange
  ns.ShowTab("market")
end)

step("party (H5): a half-received quest is dropped after a minute; an empty realm keeps a member's surname", function()
  -- a quest whose parts stopped coming is dropped after 60 seconds: a part that comes later doesn't
  -- finish it
  local q = { id = "route:half", title = "Half loop", map = 1436, waypoints = {} }
  for i = 1, 120 do q.waypoints[i] = { 300 + i, 400 + i } end
  local parts = ns.Chunk(ns.EncodeQuest(q), 240)
  if #parts < 3 then error("the probe route should take 3 parts or more: " .. #parts) end
  local function send(i) fire("CHAT_MSG_ADDON", "WGF", parts[i], "PARTY", "Tessa-Ironbrook") end
  ns.incoming[q.id] = nil
  NOW = NOW + 120
  for i = 1, #parts - 1 do send(i) end
  NOW = NOW + 61
  send(#parts)
  if ns.incoming[q.id] then error("a quest's last part finished parts that came more than a minute before it") end
  -- sent again whole, it arrives
  NOW = NOW + 61
  for i = 1, #parts do send(i) end
  local got = ns.incoming[q.id]
  if not got or #got.waypoints ~= 120 then error("a quest sent again whole should arrive") end
  ns.incoming[q.id] = nil
  -- parts that keep coming (under a minute apart) make the quest, however long it takes in all
  for i = 1, #parts do
    send(i)
    NOW = NOW + 40
  end
  if not ns.incoming[q.id] then error("a quest whose parts came under a minute apart was dropped") end
  ns.incoming[q.id] = nil

  -- party surnames: an empty or missing realm from the game keeps the surname saved for them (as
  -- your character's key does); someone never saved gets none, never ""
  local keepFull = UnitFullName
  local function surnameOf(name)
    for _, m in ipairs(ns.Char().party or {}) do if m.name == name then return m.surname, true end end
    return nil, false
  end
  if ns.KnownMember("Tessa") then error("the probe member should be one the app doesn't know") end
  fire("GROUP_ROSTER_UPDATE")
  if surnameOf("Tessa") ~= "Ironbrook" then error("Tessa's surname should be saved: " .. tostring(surnameOf("Tessa"))) end
  for _, realm in ipairs({ { "" }, {} }) do
    UnitFullName = function(u) if u == "party1" then return "Tessa", realm[1] end return keepFull(u) end
    fire("GROUP_ROSTER_UPDATE")
    local s, there = surnameOf("Tessa")
    if not there or s ~= "Ironbrook" then error(string.format("realm %q should keep Tessa's saved surname, got %q", tostring(realm[1]), tostring(s))) end
  end
  UnitFullName = function(u) if u == "party1" then return "Quill", "" end return keepFull(u) end
  fire("GROUP_ROSTER_UPDATE")
  local s, there = surnameOf("Quill")
  if not there or s ~= nil then error(string.format("someone never saved, with no realm, should have no surname, not %q", tostring(s))) end
  UnitFullName = keepFull
  fire("GROUP_ROSTER_UPDATE")
  if surnameOf("Tessa") ~= "Ironbrook" or select(2, surnameOf("Quill")) then error("the roster didn't come back") end
end)

step("party sync: the button says it reloads; step 2 of 2 counts down (UX 5.2)", function()
  ns.ShowTab("party")
  local page = ns.main.pages.party
  if not tostring(page.sync.text):find("reloads") then error("the sync button should say it reloads: " .. tostring(page.sync.text)) end
  if page.info2 then error("the repeated 'Party plans are on/off' line should be gone") end
  local r0 = reloads
  page.sync.scripts.OnClick(page.sync)
  if reloads ~= r0 + 1 or not ns.db.partySync then error("step 1 didn't save and reload") end
  -- after the reload, with data older than the sync: step 2 counts down
  local gen = WoWGoldFinderData.generated
  WoWGoldFinderData.generated = ns.db.partySync.ts - 5
  local before = #printed
  ns.Fire("WGF_READY")
  if not table.concat(printed, "\n", before + 1):find("step 2 of 2") then error("no step-2 note in chat") end
  ns.RefreshOpen()
  if not tostring(page.info.text):find("Step 2 of 2") or not tostring(page.info.text):find("30 seconds") then error("countdown line: " .. tostring(page.info.text)) end
  if not tostring(page.sync.text):find("^Loading in %d+s$") then error("the button during step 2: " .. tostring(page.sync.text)) end
  -- in combat when the wait ends: no reload (it waits for a safe moment)
  NOW = NOW + 31
  INCOMBAT = true
  runTickers(1)
  INCOMBAT = false
  if reloads ~= r0 + 1 then error("step 2 reloaded in combat") end
  if page.sync.text ~= "Load now" or not tostring(page.info.text):find("loading your party") then
    error("after the wait: " .. tostring(page.sync.text) .. " / " .. tostring(page.info.text))
  end
  -- out of combat: step 2 by itself (the same safe reload as when you're away)
  runTickers(1)
  if reloads ~= r0 + 2 then error("step 2 didn't load by itself") end
  -- Reload by itself off: it waits for the click
  ns.SetFeature("autoReload", false)
  ns.Fire("WGF_READY")
  runTickers(1)
  if reloads ~= r0 + 2 then error("step 2 loaded by itself with Reload by itself off") end
  page.sync.scripts.OnClick(page.sync)
  if reloads ~= r0 + 3 then error("Load now didn't reload") end
  ns.SetFeature("autoReload", true)
  -- the app answered: done, said once
  WoWGoldFinderData.generated = NOW
  before = #printed
  ns.Fire("WGF_READY")
  if not table.concat(printed, "\n", before + 1):find("Party synced") then error("no 'Party synced' note") end
  if ns.db.partySync then error("the sync wasn't cleared") end
  ns.RefreshOpen()
  if tostring(page.info.text):find("Step 2") or page.sync.text ~= "Sync with app (reloads)" then error("still showing step 2") end
  WoWGoldFinderData.generated = gen
  ns.main:Hide()
end)

step("/wgf for every tab, the help and the minimap tooltip list them all (UX 6.4 L6)", function()
  local f = ns.Main()
  for cmd, key in pairs(ns.TAB_COMMANDS) do
    f:Hide()
    SlashCmdList.WOWGOLDFINDER(cmd)
    if not f.shown or ns.db.settings.tab ~= key then error("/wgf " .. cmd .. " didn't open " .. key) end
  end
  local wanted = {}
  for _, tab in ipairs(ns.tabs) do
    local found = false
    for _, key in pairs(ns.TAB_COMMANDS) do if key == tab.key then found = true end end
    if not found then error("no /wgf command for " .. tab.key) end
    wanted[#wanted + 1] = tab.label
  end
  local help = ns.HelpText():lower()
  for _, w in ipairs({ "plan", "deals", "crafting", "gather", "farming", "enemies", "market", "party", "settings", "full" }) do
    if not help:find(w, 1, true) then error("/wgf help doesn't mention " .. w) end
  end
  local mm = _G.WoWGoldFinderMinimapButton
  GameTooltip.lines = {}
  mm.scripts.OnEnter(mm)
  local tip = table.concat(GameTooltip.lines, "\n")
  for _, label in ipairs(wanted) do
    if not tip:find(label, 1, true) then error("the minimap tooltip doesn't list " .. label) end
  end
  f:Hide()
end)

step("slash commands", function()
  for _, c in ipairs({ "", "gather", "party", "ah", "ah", "tooltip", "tooltip", "minimap", "minimap", "help" }) do
    SlashCmdList.WOWGOLDFINDER(c)
  end
end)

-- every switch in Settings: on by default (today's behaviour), its feature works; switched off (by
-- clicking it on its page) the feature stops: no tooltip line, no panel, no message, no pin; switched
-- on again it's back. Each switch has a short label and a one-line hover.
step("every switch in Settings turns its feature off and on again", function()
  local f = ns.Main()
  f:Show()
  ns.ShowTab("settings")
  local page = f.pages.settings
  local function said(n, pattern) return table.concat(printed, "\n", n + 1):find(pattern) ~= nil end
  local function tip(id)
    GameTooltip.lines = {}
    tooltipCallback(GameTooltip, { id = id })
    return table.concat(GameTooltip.lines or {}, "\n")
  end
  -- as an Alliance character (the app's travel table is the Alliance's here), with the zones the
  -- line to follow needs (the walking itself is nav_harness.lua's)
  local function asAlliance(fn)
    local keep, keepNav = UnitFactionGroup, WoWGoldFinderNav
    UnitFactionGroup = function() return "Alliance" end
    WoWGoldFinderNav = { maps = { ["1436"] = { 0, -11733.33, -483.33, -9400, 3016.67 }, ["1446"] = { 1, -10475, -7118.75, -5875, -218.75 } } }
    local ok, r = pcall(fn)
    UnitFactionGroup, WoWGoldFinderNav = keep, keepNav
    if not ok then error(r) end
    return r
  end
  -- items with each kind of tooltip line
  local function priced(test)
    local ids = {}
    for k in pairs(d.prices) do if type(k) == "number" then ids[#ids + 1] = k end end
    table.sort(ids)
    for _, id in ipairs(ids) do
      local p = ns.Price(id)
      if p and test(p, id) then return id end
    end
    error("no item for a tooltip check")
  end
  local anyId = priced(function(p) return p.sale end)
  local mvId = priced(function(p) return (p.mv and p.mv ~= p.sale) or p.min end)
  local spdId = priced(function(p) return (p.spd or 0) > 0 end)
  local bwId = priced(function(_, id) local b = ns.Price(id, true) return b and (b.sale or b.mv) end)
  local craftId  -- an item with a craft line: its Crafting row, the tab's filters and minimums
  for _, c in ipairs(d.crafting or {}) do if not craftId and ns.CraftFor(c.item, true) then craftId = c.item end end
  local plan = ns.CurrentPlan(true)  -- (the Plan tab's own plan: its shopping list)
  local shopId = plan and plan.shopping[1] and plan.shopping[1].item
  if not craftId or not shopId then error("no craft or shopping item in the app's data for the tooltip checks") end
  -- a quest to point at (a manual step: it never finishes by itself), one whose steps are done
  local probe = { id = "probe:switches", title = "Probe", kind = "flip", map = MAP, waypoints = { { 100, 100 }, { 900, 900 } },
                  spots = { { 100, 100, 1 }, { 900, 900, 1 }, { 500, 300, 1 } },
                  steps = { { ["do"] = "post", item = 2770, qty = 1, price = 1, house = "home" } } }
  local doneTask = { id = "probe:done", title = "Probe done", kind = "flip", steps = { { ["do"] = "have", item = 2770, qty = 1 } } }
  local shared = { id = "probe:shared", title = "Probe shared", kind = "flip", map = MAP, waypoints = { { 100, 200 } },
                   steps = { { ["do"] = "post", item = 2770, qty = 1, price = 1, house = "home" } } }
  ns.Accept(probe)
  local a0 = #addonMessages
  ns.ShareQuest(shared)
  local messages = {}
  for i = a0 + 1, #addonMessages do messages[#messages + 1] = addonMessages[i] end
  if #messages == 0 then error("no addon message to replay for the receiving checks") end
  local function receive()
    ns.incoming[shared.id] = nil
    for _, m in ipairs(messages) do fire("CHAT_MSG_ADDON", m[1], m[2], "PARTY", "Tessa-Ironbrook") end
    local got = ns.incoming[shared.id] ~= nil
    ns.incoming[shared.id] = nil
    return got
  end
  local function farQuest() return asAlliance(function()
    ns.navState = nil
    NOW = NOW + 200  -- (the same ride is said once every 2 minutes)
    ns.NavigateTo(1446, 0.5, 0.5, "Probe")
    local ride = ns.navState and ns.navState.ride
    ns.NavigateStop()
    return ride
  end) end
  local panel = _G.WoWGoldFinderAH
  local function view(v)
    AuctionHouseFrame.shown = true
    ns.db.settings.ahPanel = true
    for _, b in ipairs(panel.views.buttons) do if b.value == v then b.scripts.OnClick(b) end end
    local r = panel.list.rows[1]
    return r and r.shown ~= false and plainText(r.left.text) or ""
  end
  -- an item view section (Used in, Drops in): offered (its label, or a button of the last column's
  -- choice) and with rows, or neither
  local function itemSection(id, key)
    ns.OpenChart(ns.ChartKey(id))
    local cf = _G.WoWGoldFinderChart
    local n, offered = 0, false
    for _, s in ipairs(cf.secs) do
      if s.key == key then
        for _, row in ipairs(s.list.rows) do if row.shown ~= false and row.data then n = n + 1 end end
        offered = s.label.shown ~= false
      end
    end
    for _, b in ipairs(cf.secChoice and cf.secChoice.buttons or {}) do if b.value == key and b.shown ~= false then offered = true end end
    cf:Hide()
    if (n > 0) ~= offered then error(key .. ": " .. n .. " rows, " .. (offered and "offered" or "not offered")) end
    return offered
  end
  -- ...and in a row's details that shows the item (Market's), with the same switch: (rows, text) shown
  local function itemDetails(id, key)
    ns.ShowTab("market")
    local d = ns.OpenDetails(f.pages.market.list, { left = "Probe", item = id })
    local parts = detailParts(d)
    local n = parts[key] and #parts[key].rows or 0
    local text = {}
    for _, fs in ipairs(detailDesc(d)) do text[#text + 1] = plainText(fs.text) end
    ns.ShowTab("settings")
    if d.shown ~= false then error("another tab should close a row's details") end
    return n, table.concat(text, "\n")
  end
  -- the item view and a row's details agree: both show it, or neither
  local function both(what, chart, details)
    if chart ~= details then error(what .. ": the item view " .. (chart and "shows" or "hides") .. " it, a row's details "
      .. (details and "show" or "hide") .. " it") end
    return chart
  end
  local PROBES = {
    itemText = function()
      ns.OpenChart(ns.ChartKey(2770))
      local cf, found = _G.WoWGoldFinderChart, false
      for _, fs in ipairs(cf.top.lines) do if fs.shown ~= false and plainText(fs.text or ""):find("Raw copper", 1, true) then found = true end end
      cf:Hide()
      local _, text = itemDetails(2770, "dropsin")
      return both("Item descriptions", found, text:find("Raw copper", 1, true) ~= nil)
    end,
    usedIn = function() return both("Used in", itemSection(2840, "usedin"), itemDetails(2840, "usedin") > 0) end,
    dropsIn = function() return both("Drops in", itemSection(2770, "dropsin"), itemDetails(2770, "dropsin") > 0) end,
    tooltip = function() return tip(anyId):find("WoW Gold Finder") ~= nil end,
    mobTooltip = function()
      GameTooltip.lines = {}
      unitCallback(GameTooltip, { guid = "Creature-0-1-2-3-2000-0001" })
      return #(GameTooltip.lines or {}) > 0
    end,
    rowTips = function()
      ns.ShowTab("quests")
      local row = f.pages.quests.list.rows[1]
      GameTooltip.lines = {}
      row.scripts.OnEnter(row)
      ns.ShowTab("settings")
      return #(GameTooltip.lines or {}) > 0
    end,
    travelTips = function() return asAlliance(function() return ns.TravelTip(1446, 500, 500) ~= nil end) end,
    ahPanel = function()
      AuctionHouseFrame.shown = true
      ns.UpdateAHPanel()
      return panel.shown ~= false
    end,
    autoScan = function()
      local calls, keep = 0, ns.AutoLiveCheck
      ns.AutoLiveCheck = function() calls = calls + 1 end
      fire("AUCTION_HOUSE_SHOW")
      ns.AutoLiveCheck = keep
      return calls > 0
    end,
    ahDeals = function()
      local keep = COMMODITY
      COMMODITY = { { unitPrice = 1, quantity = 50 } }
      fire("AUCTION_HOUSE_SHOW")
      fire("COMMODITY_SEARCH_RESULTS_UPDATED", shopId)
      COMMODITY = keep
      local label
      for _, b in ipairs(panel.views.buttons) do if b.value == "deals" then label = plainText(b.text) end end
      return label:find("^Deals %(%d+%)$") ~= nil
    end,
    ahTrade = function()
      AuctionHouseFrame.shown = true
      fire("AUCTION_HOUSE_SHOW")
      local d = ns.OpenDetails(panel.list, { left = "Probe", item = 2770, trade = { kind = "buy", item = 2770, qty = 1, max = 100 } })
      local found = false
      for _, b in ipairs(d.actions) do if b.shown ~= false and b.trade then found = true end end
      d.back.scripts.OnClick(d.back)
      return found
    end,
    tracker = function()
      ns.UpdateTracker()
      local t = _G.WoWGoldFinderTracker
      return t ~= nil and t.shown ~= false
    end,
    autoAdvance = function()
      local q = ns.db.quests[probe.id]
      local before = ns.QuestTarget(probe.id)
      local w = q.task.waypoints[before]
      PX, PY = w[1] / 1000, w[2] / 1000
      runTickers(1)
      local moved = ns.QuestTarget(probe.id) ~= before
      PX, PY = 0.5, 0.5
      return moved
    end,
    pins = function()
      local w0 = waypointsSet
      ns.PinPlace(MAP, 500, 500, "Probe")
      ns.NavigateStop()
      return waypointsSet > w0
    end,
    routeLine = function() return asAlliance(function()  -- (the app's map of the world is the Alliance's here)
      ns.navState = nil
      ns.NavigateTo(MAP, 0.5, 0.6, "Probe")
      local on = ns.navState ~= nil
      ns.NavigateStop()
      return on
    end) end,
    routeDots = function()
      WorldMapFrame = CreateFrame("Frame", "WorldMapFrame")
      local canvas = CreateFrame("Frame")
      WorldMapFrame.GetCanvas = function() return canvas end
      WorldMapFrame.GetMapID = function() return MAP end
      local drawn = 0
      Frame.SetColorTexture = function() drawn = drawn + 1 end
      local ok, e = pcall(ns.DrawRouteDots)
      Frame.SetColorTexture = nil
      WorldMapFrame = nil
      if not ok then error(e) end
      return drawn >= #probe.spots
    end,
    flyTo = function() return farQuest() ~= nil end,
    chatQuests = function()
      local n = #printed
      ns.Accept(shared)
      ns.Finish(shared.id, true)
      return said(n, "Quest accepted")
    end,
    chatPins = function()
      local n = #printed
      ns.PinMailbox({ MAP, 500, 500, 10 })
      ns.NavigateStop()
      return said(n, "Pinned a mailbox")
    end,
    shareSend = function()
      local c0 = #chat
      ns.ShareQuest(shared)
      return #chat > c0
    end,
    shareReceive = receive,
    alerts = function()
      local keep = d.market.alerts
      d.market.alerts = { { id = "p1", key = "2770", house = "home", kind = "below", value = 99999999, name = "Copper Ore" } }
      local n = #printed
      ns.Fire("WGF_SCANNED")
      d.market.alerts = keep
      return said(n, "Alert:")
    end,
    hideMinimap = function() return ns.minimap.shown ~= false end,
    tipBuyers = function() return tip(anyId):find("Sells for") ~= nil end,
    tipMarket = function()
      local t = tip(mvId)
      return t:find("Market value") ~= nil or t:find("Cheapest listed") ~= nil or tip(424242):find("Not sold on the AH") ~= nil
    end,
    tipSold = function() return tip(spdId):find("Sells per day") ~= nil end,
    tipLive = function()
      local keep = ns.scan
      ns.scan = { ts = NOW, house = ns.House(), auctions = 1, items = { [anyId] = { min = 5, qty = 3 } } }
      local t = tip(anyId)
      ns.scan = keep
      return t:find("Live %(scanned") ~= nil
    end,
    tipVendor = function() return tip(anyId):find("Vendor pays") ~= nil end,
    tipBlackwater = function() return tip(bwId):find("At Blackwater") ~= nil end,
    tipCraft = function() return tip(craftId):find("Craft %(") ~= nil end,
    tipPlan = function() return tip(shopId):find("Your plan") ~= nil end,
    tipBox = function() local t = tip(900030) return t:find("Open it") ~= nil or t:find("Sell it") ~= nil end,
    tipAge = function()
      local keep = d.generated
      d.generated = NOW - 6 * 3600
      local t = tip(anyId)
      d.generated = keep
      return t:find("prices .- old") ~= nil
    end,
    tipChart = function() return tip(anyId):find("price chart") ~= nil end,
    tipReward = function()
      local s = ns.db.settings
      local keep = { s.farmGoal, s.farmLevel, s.farmQuestSort }
      s.farmGoal, s.farmLevel, s.farmQuestSort = "quests", "10", "gold"
      ns.ShowTab("farming")
      local found = false
      for _, r in ipairs(f.pages.farming.list.rows) do
        if r.shown ~= false and type(r.tip) == "table" and table.concat(r.tip, "\n"):find("reward items", 1, true) then found = true end
      end
      s.farmGoal, s.farmLevel, s.farmQuestSort = keep[1], keep[2], keep[3]
      ns.ShowTab("settings")
      return found
    end,
    ahBuy = function() return not view("buy"):find("is off") end,
    ahSell = function() return not view("sell"):find("are off") end,
    autoFinish = function()
      local r0 = #ns.db.results
      ns.Accept(doneTask)
      ns.UpdateTracker()
      local finished = ns.db.quests[doneTask.id] == nil
      if not finished then ns.Finish(doneTask.id, true) end
      while #ns.db.results > r0 do table.remove(ns.db.results) end
      return finished
    end,
    tomtom = function()
      local calls = 0
      TomTom = { AddWaypoint = function() calls = calls + 1 end }
      ns.Accept(shared)
      ns.Finish(shared.id, true)
      TomTom = nil
      ns.NavigateStop()
      return calls > 0
    end,
    sounds = function()
      local played, keep, r0 = 0, PlaySound, #ns.db.results
      PlaySound = function() played = played + 1 end
      ns.Accept(shared)
      ns.Finish(shared.id)
      PlaySound = keep
      while #ns.db.results > r0 do table.remove(ns.db.results) end
      ns.NavigateStop()
      return played > 0
    end,
    chatRoute = function()
      local n = #printed
      farQuest()
      return said(n, "The line leads to the")
    end,
    chatScan = function()
      AuctionHouseFrame.shown = true
      ns.db.lastFullScan = NOW
      local n = #printed
      ns.Refresh()
      return said(n, "Full scan available again")
    end,
    chatParty = function()
      local n = #printed
      receive()
      return said(n, "shared a quest")
    end,
    chatUpdates = function()
      local keepU, keepSaid = d.update, ns.db.updateSaid
      d.update = { latest = "99.0.0", have = ns.version, can = true }
      ns.db.updateSaid = nil
      local n = #printed
      ns.SayUpdates()
      d.update, ns.db.updateSaid = keepU, keepSaid
      return said(n, "is out")
    end,
    share = function()
      local a = #addonMessages
      ns.ShareQuest(shared)
      return #addonMessages > a
    end,
    killTiming = function()
      local me = ns.Char()
      local keep = me.combat
      me.combat = nil
      ns.RecordFight(2000, 8, 30, 5)
      local measured = me.combat ~= nil
      me.combat = keep
      return measured
    end,
    recordMoves = function()
      ns.db.mobSpells = ns.db.mobSpells or {}
      local m = ns.db.mobSpells[2000] or {}
      local before = m.Fireball or 0
      TARGET_GUID = "Creature-0-1-2-3-2000-0002"
      NOW = NOW + 1
      fire("UNIT_SPELLCAST_SUCCEEDED", "target", "Cast-probe-" .. NOW, 133)
      TARGET_GUID = nil
      local recorded = ((ns.db.mobSpells[2000] or {}).Fireball or 0) > before
      -- leave the record as it was (the app checks it later)
      if ns.db.mobSpells[2000] then ns.db.mobSpells[2000].Fireball = before > 0 and before or nil end
      return recorded
    end,
    recordCreatures = function()
      ns.db.mobFacts = ns.db.mobFacts or {}
      local keep = ns.db.mobFacts[2000]
      ns.db.mobFacts[2000] = nil
      ns.db.mobStats = ns.db.mobStats or {}
      local keepStats = ns.db.mobStats[2000]
      ns.db.mobStats[2000] = nil
      TARGET_GUID, TARGET_LEVEL, TARGET_HP, TARGET_MP = "Creature-0-1-2-3-2000-0003", 12, 2473, 0
      fire("PLAYER_TARGET_CHANGED")
      TARGET_GUID, TARGET_LEVEL, TARGET_HP, TARGET_MP = nil, nil, nil, nil
      local recorded = ns.db.mobFacts[2000] == "0.12.12" and (ns.db.mobStats[2000] or {})[12] == "2473.0"
      local any = ns.db.mobFacts[2000] ~= nil or ns.db.mobStats[2000] ~= nil
      ns.db.mobFacts[2000], ns.db.mobStats[2000] = keep, keepStats  -- leave the records as they were
      -- (on: both recorded; off: neither)
      if ns.FeatureOn("recordCreatures") then return recorded end
      return any
    end,
    recordModels = function()
      local npc = modelless()[1]  -- (the first one's model was noted above)
      local facts = ns.db.mobFacts and ns.db.mobFacts[npc]
      ns.db.mobModels = ns.db.mobModels or {}
      ns.db.mobModels[npc] = nil
      TARGET_GUID, UNIT_DISPLAYS.target = "Creature-0-1-2-3-" .. npc .. "-0007", 6200
      fire("PLAYER_TARGET_CHANGED")
      TARGET_GUID, UNIT_DISPLAYS.target = nil, nil
      local noted = ns.db.mobModels[npc] == 6200
      ns.db.mobModels[npc] = nil  -- leave the records as they were
      if ns.db.mobFacts then ns.db.mobFacts[npc] = facts end
      return noted
    end,
    recordLoot = function()
      ns.db.loot = ns.db.loot or {}
      local keep = ns.db.loot[1001]
      ns.db.loot[1001] = nil
      NOW = NOW + 1
      local coyote = "Creature-0-1-2-3-1001-" .. NOW  -- a fresh Coyote, with cloth and money
      LOOT = { { "|Hitem:2589::|h[Linen Cloth]|h", coyote }, { nil, coyote } }
      fire("LOOT_OPENED")
      MONEY = MONEY + 120
      fire("PLAYER_MONEY")
      fire("LOOT_CLOSED")
      LOOT = nil
      local rec = ns.db.loot[1001]
      local recorded = rec ~= nil and rec.m == 120 and rec.mk == 1
      MONEY = MONEY - 120
      fire("PLAYER_MONEY")
      ns.db.loot[1001] = keep  -- leave the records as they were
      -- and its records are used only while it's on: the money you looted in a creature's detail
      return recorded and ns.MobLootedText({ looted = { 120, 12 } }) ~= nil
    end,
    recordRecipes = function()
      local c = ns.Char()
      local keep = c.recipes
      c.recipes = nil
      fire("TRADE_SKILL_SHOW")
      local recorded = c.recipes ~= nil
      c.recipes = keep
      return recorded
    end,
    -- the quests you've done: read on handing one in, gone from the app when switched off
    recordQuests = function()
      local c = ns.Char()
      local keep = c.done
      c.done = nil
      fire("QUEST_TURNED_IN", 3005, 0, 0)
      local recorded = false
      for _, id in ipairs(type(c.done) == "table" and c.done or {}) do if id == 3005 then recorded = true end end
      c.done = keep
      return recorded
    end,
    recordTrainers = function()
      local keep, keepAt = ns.db.trainers, ns.db.npcAt
      ns.db.trainers, ns.db.npcAt, NPC_GUID = nil, nil, "Creature-0-1-2-3-2008-0001"
      fire("TRAINER_SHOW")
      local recorded = ns.db.trainers ~= nil
      ns.db.trainers, ns.db.npcAt, NPC_GUID = keep, keepAt, nil
      return recorded
    end,
    -- the merchant switch: the merchant's list and where the NPC stands, both or neither
    recordVendors = function()
      local keep, keepAt = ns.db.vendors, ns.db.npcAt
      ns.db.vendors, ns.db.npcAt, NPC_GUID = nil, nil, "Creature-0-1-2-3-2007-0001"
      fire("MERCHANT_SHOW")
      local recorded, placed = ns.db.vendors ~= nil, ns.db.npcAt ~= nil and ns.db.npcAt[2007] ~= nil
      ns.db.vendors, ns.db.npcAt, NPC_GUID = keep, keepAt, nil
      if recorded ~= placed then error("the merchant switch should start and stop both the list and where NPCs stand") end
      return recorded
    end,
    session = function()
      local c = ns.Char()
      local before = c.session and c.session.gold or 0
      MONEY = MONEY + 100
      fire("PLAYER_MONEY")
      local after = c.session and c.session.gold or 0
      MONEY = MONEY - 100
      fire("PLAYER_MONEY")
      return #ns.SessionTexts() > 0 and after == before + 100
    end,
    undercut = function()
      local e = ns.LogPost(990998, { item = 2770, qty = 1, price = 5 })
      if e then table.remove(ns.db.posts) end  -- (the probe's entry, last in the log)
      return e ~= nil and not view("yours"):find("is off")
    end,
    recordNodes = function()
      local n = #(ns.db.mined or {})
      fire("LOOT_OPENED")
      local recorded = #(ns.db.mined or {}) > n
      while ns.db.mined and #ns.db.mined > n do table.remove(ns.db.mined) end
      return recorded
    end,
    recordXP = function()
      local me = ns.Char()
      local keep = me.xpCal
      me.xpCal = nil
      ns.CalibrateXP(100, 10, 0, 10, 0)
      local recorded = me.xpCal ~= nil
      me.xpCal = keep  -- leave the record as it was (the app checks it later)
      return recorded
    end,
    -- a craft step ticks itself when the made item reaches your bags
    autoSteps = function()
      local task = { id = "t:probe-auto", kind = "craft", title = "Probe", steps = { { ["do"] = "craft", item = 990103, qty = 1 } } }
      local finish = ns.FeatureOn("autoFinish")
      ns.SetFeature("autoFinish", false)
      ns.Accept(task)
      local q = ns.db.quests[task.id]
      BAGS[3] = { { itemID = 990103, stackCount = 1 } }
      fire("BAG_UPDATE_DELAYED")
      local ticked = q.done[1] == true
      BAGS[3] = nil
      ns.Finish(task.id, true)
      ns.SetFeature("autoFinish", finish)
      return ticked
    end,
    -- away, with a change the app hasn't seen: one safe reload (never in combat)
    autoReload = function()
      local r0, keepAt, keepOps = reloads, ns.db.autoReloadAt, ns.db.appSettings
      ns.db.autoReloadAt = nil
      ns.db.appSettings = { ts = NOW + 1000, date_range = ns.AppSettings().date_range }
      AFK, INCOMBAT = true, true
      fire("PLAYER_FLAGS_CHANGED", "player")
      if reloads ~= r0 then error("reloaded by itself in combat") end
      INCOMBAT, FOCUS = false, {}
      fire("PLAYER_FLAGS_CHANGED", "player")
      if reloads ~= r0 then error("reloaded by itself while typing") end
      FOCUS = nil
      fire("PLAYER_FLAGS_CHANGED", "player")
      local did = reloads > r0
      AFK = false
      ns.db.autoReloadAt, ns.db.appSettings = keepAt, keepOps
      return did
    end,
  }
  -- every switch has a check, every check a switch
  local seen = {}
  for _, sw in ipairs(ns.SWITCHES) do
    if seen[sw.key] then error("two switches for " .. sw.key) end
    seen[sw.key] = true
    if not PROBES[sw.key] then error("no check for the switch " .. sw.label .. " (" .. sw.key .. ")") end
  end
  for key in pairs(PROBES) do if not seen[key] then error("a check for a switch that isn't in Settings: " .. key) end end
  if #ns.SWITCHES < 40 then error("only " .. #ns.SWITCHES .. " switches") end
  local function widget(key)
    for _, c in ipairs(page.controls) do if c.key == key then return c end end
    error("no switch on the Settings page for " .. key)
  end
  local function click(w) w.button.scripts.OnClick(w.button, "LeftButton") end
  for _, sw in ipairs(ns.SWITCHES) do
    local name = sw.label .. " (" .. sw.key .. ")"
    if #sw.label > 28 then error("switch label too long: " .. sw.label) end
    if not sw.tip or sw.tip == "" or #sw.tip > 100 or sw.tip:find("\n") then error("switch hover should be one short line: " .. name) end
    -- its page: the switch is on it, on, and says so
    page.sub = sw.page
    ns.RefreshOpen()
    local w = widget(sw.key)
    if not visible(w, page) then error(name .. " isn't on its page (" .. sw.page .. ")") end
    if not sw.get() or not w.on then error(name .. " should be on by default") end
    if not PROBES[sw.key]() then error(name .. ": on, but it did nothing") end
    click(w)
    if sw.get() or w.on then error(name .. " didn't switch off") end
    if PROBES[sw.key]() then error(name .. ": still works when switched off") end
    click(w)
    if not sw.get() or not w.on then error(name .. " didn't switch on again") end
    if not PROBES[sw.key]() then error(name .. ": didn't come back when switched on again") end
  end
  -- nothing left off, nothing left over
  for k in pairs(ns.db.settings.off or {}) do error("left switched off: " .. k) end
  if ns.db.quests[shared.id] or ns.db.quests[doneTask.id] then error("a probe quest was left behind") end
  ns.Finish(probe.id, true)
  fire("AUCTION_HOUSE_CLOSED")
  AuctionHouseFrame.shown = false
  page.sub = nil
  f:Hide()
  -- Read the quests you've done went off (the saved list with it) and on again: the next read of
  -- the game's list saves them again
  if ns.Char().done and #ns.Char().done > 0 then error("done quests kept after switching off and on with none from the game") end
  local keepDone = DONE_QUESTS
  DONE_QUESTS = { [3000] = true }
  ns.SaveDone()
  DONE_QUESTS = keepDone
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
step("one look per element: shared buttons, text boxes and detail headers; no text Back (F9)", function()
  -- every button and text box in the main window and the auction house panel comes from a shared
  -- helper (ns.Button, ns.IconButton, a choice, a tab, a list row, ns.TextBox)
  local roots = { [_G.WoWGoldFinderMain or false] = "main window", [_G.WoWGoldFinderAH or false] = "auction house panel" }
  local function rootOf(r)
    local x = r
    while x do
      if roots[x] then return roots[x] end
      x = x.parent
    end
  end
  local own, checked = {}, 0
  for _, fr in ipairs(frames) do
    if BUTTON[fr.kind] or fr.kind == "EditBox" then
      local where = rootOf(fr)
      if where then
        checked = checked + 1
        if not fr.kit then own[#own + 1] = string.format("%s in the %s", name(fr), where) end
        if BUTTON[fr.kind] and plainText(fr.text or (rawget(fr, "_fs") and fr._fs.text) or "") == "Back" then
          own[#own + 1] = "a text Back button in the " .. where .. " (the arrow back is the header's)"
        end
      end
    end
  end
  if checked < 100 then error("only " .. checked .. " buttons and text boxes checked") end
  if #own > 0 then error(#own .. " made outside the shared helpers:\n  " .. table.concat(own, "\n  ")) end
  -- every detail view that opened was checked for the shared header and portrait
  if detailsChecked < 8 then error("only " .. detailsChecked .. " detail views checked for the shared layout") end
  for key, page in pairs(ns.main.pages) do
    local d = rawget(page, "details")
    if d and not (d.header and d.header.isDetailHeader) then error(key .. "'s details don't use the shared header") end
  end
  if not ns.main.pages.bestiary.detailFrame.header.isDetailHeader then error("the creature view doesn't use the shared header") end
end)

step("text lint: no /reload, Setup ->, Settings ->, check back, restart WoW, later or yet (F4)", function()
  local BAD = { "/reload", "setup %->", "settings %->", "check back", "restart wow", "%f[%a]later%f[%A]", "%f[%a]yet%f[%A]" }
  -- allowed: the install note (new addon files need a restart), the tooltip's price-age line (block
  -- G's), the auction house's answers to Buy and Post (block H's), and "a day later" (what a price
  -- did the day after)
  local ALLOW = { "Restart WoW once to load the addon's new files", "/reload after the app updates", "a day later",
                  "nothing bought yet", "nothing posted yet", "No answer from the auction house yet",
                  "The game hasn't loaded this item yet", "Much Later" }  -- (the last: a quest name in the test data)
  -- the user's own words for a number WoW: Forever's data doesn't verify (6 Dec: "labelled as an
  -- assumption and that data for it doesnt exist yet"): these two phrases only, taken out before the
  -- check (the app's bestiary.NO_DATA and TOO_LITTLE)
  local USER_WORDS = { "too little WoW: Forever data yet", "no WoW: Forever data yet" }
  local bad, n = {}, 0
  for t, lint in pairs(readTexts) do
    n = n + 1
    if lint then
      local p = t:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "")
      for _, w in ipairs(USER_WORDS) do p = p:gsub(w, "") end
      local allowed = false
      for _, a in ipairs(ALLOW) do if p:find(a, 1, true) then allowed = true end end
      if not allowed then
        local low = p:lower()
        for _, b in ipairs(BAD) do if low:find(b) then bad[#bad + 1] = p break end end
      end
    end
  end
  if n < 500 then error("only " .. n .. " texts recorded") end
  table.sort(bad)
  if #bad > 0 then error(#bad .. " texts a player reads break the rule:\n  " .. table.concat(bad, "\n  ")) end
end)

WoWGoldFinderDB.debug = nil
local f = io.open(OUT_FILE, "w")
f:write("\nWoWGoldFinderDB = " .. ser(WoWGoldFinderDB, 0) .. "\n")
f:close()

if #errors > 0 then
  for _, e in ipairs(errors) do real_print("ERROR " .. e) end
  os.exit(1)
end
real_print("HARNESS OK chat=" .. #chat .. " results=" .. #WoWGoldFinderDB.results .. " accepted=" .. tostring(accepted and accepted.id))

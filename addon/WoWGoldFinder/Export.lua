-- WoW Gold Finder: what the app reads back (WoW writes it on /reload or logout):
-- professions and skill, level, zone and position, gold, materials in bags and bank,
-- who's in your party, names of items the app doesn't know yet, the recipes you know, and what
-- trainers teach and merchants sell.
local ADDON, ns = ...
if not CreateFrame then return end

-- item classes worth reporting: gems (3), reagents (5), trade goods (7)
local KEEP_CLASS = { [3] = true, [5] = true, [7] = true }

-- a name or realm the game gave: "" or a hidden value counts as none
local function given(s)
  s = ns.Plain(s)
  if type(s) == "string" and s ~= "" then return s end
  return nil
end

-- the realm last saved for a character of this name (the one seen last)
local function lastRealm(name)
  local realm, at
  for _, c in pairs(ns.db and ns.db.chars or {}) do
    if type(c) == "table" and c.name == name and given(c.surname) and (not at or (c.seen or 0) > at) then
      realm, at = c.surname, c.seen or 0
    end
  end
  return realm
end

-- "Name-Realm": the realm from your full name, else the last one saved for you, else the realm's
-- name (the game can hand back an empty realm: never "Name-")
function ns.CharKey()
  local name, realm = UnitFullName("player")
  name = given(name) or given(UnitName("player"))
  realm = given(realm) or (name and lastRealm(name)) or given(GetRealmName and GetRealmName())
  return (name or "?") .. "-" .. (realm or "?"), name, realm
end

-- the surname last saved for a party member of this name (from the party you were last seen with)
local function lastSurname(name)
  local surname, at
  for _, c in pairs(ns.db and ns.db.chars or {}) do
    for _, m in ipairs(type(c) == "table" and type(c.party) == "table" and c.party or {}) do
      if type(m) == "table" and m.name == name and given(m.surname) and (not at or (c.partyAt or 0) > at) then
        surname, at = m.surname, c.partyAt or 0
      end
    end
  end
  return surname
end

-- a party member's surname (the realm in their full name), the way CharKey finds yours: from their
-- full name, else the last one saved for them (the game can hand back an empty one). Never "": nil
-- when it isn't known (Forever has no realms, so yours isn't theirs)
function ns.MemberSurname(name, realm)
  name = given(name)
  return given(realm) or (name and lastSurname(name))
end

function ns.Char()
  if not ns.db then return nil end
  local key, name, realm = ns.CharKey()
  local c = ns.db.chars[key]
  if not c then
    c = {}
    ns.db.chars[key] = c
  end
  c.name, c.surname = name, realm or c.surname
  return c
end

-- the game ran out of memory loading the saved data, so it won't save this session: say so once
local tooLarge = false
ns.On("SAVED_VARIABLES_TOO_LARGE", function(addon)
  if addon ~= ADDON or tooLarge then return end
  tooLarge = true
  ns.Print("Your saved data was too big to load: this session won't be saved.")
end)

-- live professions: {{id = skill line, name, skill, max}} and {Mining = 148, ...}
function ns.Professions()
  local list, byName = {}, {}
  if not GetProfessions then return list, byName end
  local idx = { GetProfessions() }
  for i = 1, 6 do
    local p = idx[i]
    if p then
      local name, _icon, skill, maxSkill, _n, _off, skillLine = GetProfessionInfo(p)
      if name then
        list[#list + 1] = { id = skillLine, name = name, skill = skill, max = maxSkill }
        byName[name] = skill
      end
    end
  end
  return list, byName
end

function ns.Where()
  local map = C_Map and C_Map.GetBestMapForUnit and C_Map.GetBestMapForUnit("player")
  local x, y
  if map and C_Map.GetPlayerMapPosition then
    local pos = C_Map.GetPlayerMapPosition(map, "player")
    if pos then x, y = ns.XY(pos) end
  end
  local zone = GetZoneText and GetZoneText() or nil
  if map and C_Map.GetMapInfo then
    local info = C_Map.GetMapInfo(map)
    -- report the zone, not a sub-map (a cave or a city district)
    while info and info.mapType and info.mapType > 3 and info.parentMapID and info.parentMapID > 0 do
      local parent = C_Map.GetMapInfo(info.parentMapID)
      if not parent then break end
      if x and C_Map.GetPlayerMapPosition then
        local pos = C_Map.GetPlayerMapPosition(info.parentMapID, "player")
        if pos then x, y = ns.XY(pos) end
      end
      map, info = info.parentMapID, parent
    end
    if info and info.name then zone = info.name end
  end
  return map, zone, x, y
end

local function scanBags(bags)
  local out = {}
  if not C_Container then return out end
  for _, bag in ipairs(bags) do
    local n = C_Container.GetContainerNumSlots(bag) or 0
    for slot = 1, n do
      local info = C_Container.GetContainerItemInfo(bag, slot)
      if info and info.itemID then
        local classID = select(6, C_Item.GetItemInfoInstant(info.itemID))
        if classID and KEEP_CLASS[classID] then
          out[info.itemID] = (out[info.itemID] or 0) + (info.stackCount or 1)
        end
      end
    end
  end
  return out
end

-- the game can hand back nothing while logging out or reloading (no professions, empty bags,
-- no money): keep what we knew rather than saving a blank snapshot
local function empty(t) return type(t) ~= "table" or next(t) == nil end

-- everything in your bags that isn't soulbound (the app makes price charts for these)
local function scanSellable()
  local out = {}
  if not C_Container then return out end
  for bag = 0, 5 do
    local n = C_Container.GetContainerNumSlots(bag) or 0
    for slot = 1, n do
      local info = C_Container.GetContainerItemInfo(bag, slot)
      if info and info.itemID and not info.isBound then out[info.itemID] = (out[info.itemID] or 0) + (info.stackCount or 1) end
    end
  end
  return out
end

function ns.SaveState(what, leaving)
  local c = ns.Char()
  if not c then return end
  c.seen = time()
  c.level = ns.Plain(UnitLevel("player")) or c.level
  c.faction = UnitFactionGroup("player") or c.faction
  -- class and race ids: the app lists only quests you can take
  if UnitClass then c.class = ns.Plain(select(3, UnitClass("player"))) or c.class end
  if UnitRace then c.race = ns.Plain(select(3, UnitRace("player"))) or c.race end
  local money = ns.Plain(GetMoney())
  if type(money) == "number" and not (leaving and money == 0 and (c.money or 0) > 0) then c.money = money end
  if what == nil or what == "profs" then
    local profs = ns.Professions()
    if not (empty(profs) and not empty(c.profs)) then c.profs = profs end
  end
  if what == nil or what == "zone" then
    local map, zone, x, y = ns.Where()
    if map then c.zone = { map = map, name = zone, sub = GetSubZoneText and GetSubZoneText() or nil, x = x, y = y } end
  end
  if what == nil or what == "bags" then
    local bags = scanBags({ 0, 1, 2, 3, 4, 5 })
    if not (leaving and empty(bags) and not empty(c.bags)) then c.bags = bags end
    local sell = scanSellable()
    if not (leaving and empty(sell) and not empty(c.sell)) then c.sell = sell end
  end
end

local function scanBank()
  local c = ns.Char()
  if c then c.bank = scanBags({ -1, 6, 7, 8, 9, 10, 11, 12, -3 }) end
end

ns.On("PLAYER_ENTERING_WORLD", function() ns.SaveState() end)
ns.On("SKILL_LINES_CHANGED", function() ns.SaveState("profs"); ns.Fire("WGF_SKILLS") end)
ns.On("ZONE_CHANGED_NEW_AREA", function() ns.SaveState("zone"); ns.Fire("WGF_ZONE") end)
ns.On("PLAYER_MONEY", function()
  local c = ns.Char()
  local money = ns.Plain(GetMoney())
  if c and type(money) == "number" then c.money = money end
end)
ns.On("BAG_UPDATE_DELAYED", function() ns.SaveState("bags"); ns.Fire("WGF_BAGS") end)
ns.On("BANKFRAME_OPENED", scanBank)
ns.On("BANKFRAME_CLOSED", scanBank)
ns.On("PLAYER_LOGOUT", function() ns.SaveState(nil, true) end)

-------------------------------------------------------------------------------
-- items the app doesn't fully know: name, quality, vendor price and binding, read from the game
-------------------------------------------------------------------------------
local pending = {}
local function learn(id)
  local name, _, quality, _, _, _, _, _, _, _, sell, _, _, bind
  if C_Item and C_Item.GetItemInfo then
    name, _, quality, _, _, _, _, _, _, _, sell, _, _, bind = C_Item.GetItemInfo(id)
  end
  if not name and C_Item and C_Item.GetItemNameByID then name = C_Item.GetItemNameByID(id) end
  if not name then return false end
  ns.db.names[id] = name
  if type(sell) == "number" then
    ns.db.facts[id] = { tonumber(quality) or -1, sell, tonumber(bind) or -1 }
    return true
  end
  return false
end
ns.On("WGF_READY", function()
  local d = ns.Data()
  if not d or not d.unknown or not C_Item then return end
  ns.db.facts = ns.db.facts or {}
  local queue = {}
  for _, id in ipairs(d.unknown) do
    if not ns.db.facts[id] then queue[#queue + 1] = id end
  end
  local i = 0
  if #queue == 0 or not C_Timer then return end
  C_Timer.NewTicker(0.25, function(ticker)
    for _ = 1, 10 do
      i = i + 1
      local id = queue[i]
      if not id then ticker:Cancel() return end
      if not learn(id) then pending[id] = true; pcall(C_Item.RequestLoadItemDataByID, id) end
    end
  end)
end)
ns.On("ITEM_DATA_LOAD_RESULT", function(id, ok)
  if ok and pending[id] then
    pending[id] = nil
    learn(id)
  end
end)

-------------------------------------------------------------------------------
-- what the game's windows show: the recipes you know (a profession window), what a trainer
-- teaches and what a merchant sells. The app reads them back.
-------------------------------------------------------------------------------
local function itemOf(link)
  link = ns.Plain(link)
  return type(link) == "string" and tonumber(link:match("item:(%d+)")) or nil
end

-- the recipes you know: {[profession] = {recipe spell ids}}; Crafting then lists only those
local recipesQueued = false
local function scanRecipes()
  recipesQueued = false
  local T = C_TradeSkillUI
  if not ns.db or not ns.FeatureOn("recordRecipes") or not T or not T.GetRecipeInfo then return end
  for _, f in ipairs({ "IsTradeSkillLinked", "IsTradeSkillGuild", "IsNPCCrafting" }) do
    if T[f] and ns.Plain(T[f]()) then return end  -- someone else's recipes, not yours
  end
  local ok, ids = pcall(T.GetAllRecipeIDs or T.GetFilteredRecipeIDs)
  if not ok or type(ids) ~= "table" then return end
  local c = ns.Char()
  if not c then return end
  local base = T.GetBaseProfessionInfo and T.GetBaseProfessionInfo()
  local prof = base and tonumber(ns.Plain(base.professionID)) or 0
  -- add to what we knew (the window's filter can hide some; recipes are never forgotten)
  local list, have = c.recipes and c.recipes[prof] or {}, {}
  for _, id in ipairs(list) do have[id] = true end
  for _, id in ipairs(ids) do
    id = tonumber(ns.Plain(id))
    if id and not have[id] then
      local info = T.GetRecipeInfo(id)
      if info and ns.Plain(info.learned) then
        have[id] = true
        list[#list + 1] = id
      end
    end
  end
  if #list > 0 then
    c.recipes = c.recipes or {}
    c.recipes[prof] = list
  end
end
local function queueRecipes()
  if recipesQueued then return end
  recipesQueued = true
  if C_Timer then C_Timer.After(1, scanRecipes) else scanRecipes() end  -- once the list has loaded
end
ns.On("TRADE_SKILL_SHOW", queueRecipes)
ns.On("TRADE_SKILL_LIST_UPDATE", queueRecipes)

-- a profession trainer's list: every recipe, its skill, its cost (even ones the window's filter hides)
local SERVICE_FILTERS = { "available", "unavailable", "used" }
ns.On("TRAINER_SHOW", function()
  if not ns.db or not ns.FeatureOn("recordTrainers") or not GetNumTrainerServices or not GetTrainerServiceInfo then return end
  if IsTradeskillTrainer and not IsTradeskillTrainer() then return end  -- a class trainer: nothing for the app
  local npc = ns.NpcOf(UnitGUID("npc"))
  if not npc then return end
  local hidden = {}
  if GetTrainerServiceTypeFilter and SetTrainerServiceTypeFilter then
    for _, f in ipairs(SERVICE_FILTERS) do
      if not GetTrainerServiceTypeFilter(f) then
        hidden[#hidden + 1] = f
        SetTrainerServiceTypeFilter(f, true)
      end
    end
  end
  local out = {}
  for i = 1, math.min(ns.Plain(GetNumTrainerServices()) or 0, 400) do
    local name, kind = GetTrainerServiceInfo(i)
    name = ns.Plain(name)
    if type(name) == "string" and name ~= "" and kind ~= "header" then
      local line, rank = nil, nil
      if GetTrainerServiceSkillReq then line, rank = GetTrainerServiceSkillReq(i) end
      if not line and GetTrainerServiceSkillLine then line = GetTrainerServiceSkillLine(i) end
      local cost = GetTrainerServiceCost and GetTrainerServiceCost(i)
      local item = GetTrainerServiceItemLink and itemOf(GetTrainerServiceItemLink(i))
      out[#out + 1] = { name, ns.Plain(line) or "", tonumber(ns.Plain(rank)) or 0, tonumber(ns.Plain(cost)) or 0, item or 0 }
    end
  end
  for _, f in ipairs(hidden) do SetTrainerServiceTypeFilter(f, false) end  -- the window as you left it
  if #out > 0 then
    ns.db.trainers = ns.db.trainers or {}
    ns.db.trainers[npc] = { ts = time(), s = out }
  end
end)

-- a merchant's list: what it sells for gold, the price, the stack and how many it has (-1: no limit)
ns.On("MERCHANT_SHOW", function()
  if not ns.db or not ns.FeatureOn("recordVendors") or not GetMerchantNumItems or not GetMerchantItemID then return end
  local npc = ns.NpcOf(UnitGUID("npc"))
  if not npc then return end
  local out = {}
  for i = 1, math.min(ns.Plain(GetMerchantNumItems()) or 0, 200) do
    local id, price, stack, avail, tokens = tonumber(ns.Plain(GetMerchantItemID(i))), nil, nil, nil, nil
    if C_MerchantFrame and C_MerchantFrame.GetItemInfo then
      local info = C_MerchantFrame.GetItemInfo(i)
      if info then price, stack, avail, tokens = info.price, info.stackCount, info.numAvailable, info.hasExtendedCost end
    elseif GetMerchantItemInfo then
      local _
      _, _, price, stack, avail, _, _, tokens = GetMerchantItemInfo(i)
    end
    price = tonumber(ns.Plain(price))
    if id and price and price > 0 and not ns.Plain(tokens) then  -- (bought with tokens or honor: no gold price)
      out[#out + 1] = { id, price, tonumber(ns.Plain(stack)) or 1, tonumber(ns.Plain(avail)) or -1 }
    end
  end
  if #out > 0 then
    ns.db.vendors = ns.db.vendors or {}
    ns.db.vendors[npc] = { ts = time(), i = out }
  end
end)

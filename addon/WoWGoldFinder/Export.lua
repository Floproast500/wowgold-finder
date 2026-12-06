-- WoW Gold Finder: what the app reads back (WoW writes it on /reload or logout):
-- professions and skill, level, zone and position, gold, materials in bags and bank,
-- who's in your party, names of items the app doesn't know yet, the recipes you know, what
-- trainers teach and merchants sell, and where the NPCs you talk to stand.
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

-- this character's own numbers: "combat" (your kill speed), "xp" (level, XP, rested pool), "xpCal"
-- (what your kills really give against the formula)
function ns.Mine(key)
  local c = ns.Char()
  return c and c[key]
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

-- the quests you've done, as the game lists them -> {id, ...} sorted
local function scanDone()
  local ids = {}
  if C_QuestLog and C_QuestLog.GetAllCompletedQuestIDs then
    local ok, list = pcall(C_QuestLog.GetAllCompletedQuestIDs)
    for _, id in ipairs(ok and type(list) == "table" and list or {}) do
      id = ns.Plain(id)
      if type(id) == "number" then ids[#ids + 1] = id end
    end
  elseif GetQuestsCompleted then
    local ok, t = pcall(GetQuestsCompleted)  -- {[id] = true}
    for id in pairs(ok and type(t) == "table" and t or {}) do
      if type(id) == "number" then ids[#ids + 1] = id end
    end
  end
  table.sort(ids)
  return ids
end

-- save the quests you've done (c.done), so the app's quest list hides them too; turned: the one
-- just handed in (the game may not list it at once). Off (Settings: Read the quests you've
-- done): none saved, and the app forgets them.
function ns.SaveDone(turned)
  local c = ns.Char()
  if not c then return end
  if not ns.FeatureOn("recordQuests") then c.done = nil return end
  local ids = scanDone()
  -- the game's list never gets shorter: a blank one (still loading) keeps what we had
  if #ids == 0 and c.done then for _, id in ipairs(c.done) do ids[#ids + 1] = id end end
  if turned then
    local have = false
    for _, id in ipairs(ids) do if id == turned then have = true break end end
    if not have then
      ids[#ids + 1] = turned
      table.sort(ids)
    end
  end
  c.done = ids
end

ns.On("PLAYER_ENTERING_WORLD", function() ns.SaveState(); ns.SaveDone() end)
ns.On("QUEST_TURNED_IN", function(id) ns.SaveDone(ns.Plain(id)) end)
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

-- the game text of the items the app shows but has none for (Data.lua's itemview.untexted): their
-- tooltip's flavor, Use:, Equip:, Chance on hit: and Teaches lines, plain ones only (Chart.lua
-- ns.ItemTextLines), for the item view's description in the app (Item descriptions)
local textPending, textTicker, textPruned = {}, nil, false
local function learnText(id)
  if not ns.ItemTextLines then return true end
  local lines, plain = ns.ItemTextLines(id)
  if not lines then return false end
  ns.SaveItemText(id, lines, plain)
  return true
end
ns.On("WGF_READY", function()
  if not ns.FeatureOn("itemText") then ns.db.texts = nil return end
  local d = ns.Data()
  local v = d and d.itemview
  if not v or not v.untexted then return end
  ns.db.texts = ns.db.texts or {}
  local want, queue = {}, {}
  for _, id in ipairs(v.untexted) do
    want[id] = true
    if not ns.db.texts[id] then queue[#queue + 1] = id end
  end
  if not textPruned then  -- (once a session: what the app has taken is left out, so the file stays small)
    textPruned = true
    for id in pairs(ns.db.texts) do
      if not want[id] then ns.db.texts[id] = nil end
    end
  end
  if textTicker then textTicker:Cancel() textTicker = nil end
  local i = 0
  if #queue == 0 or not C_Timer then return end
  textTicker = C_Timer.NewTicker(0.25, function(ticker)
    if not ns.FeatureOn("itemText") then ticker:Cancel() return end
    for _ = 1, 10 do
      i = i + 1
      local id = queue[i]
      if not id then ticker:Cancel() return end
      if not learnText(id) then textPending[id] = true end
    end
  end)
end)
ns.On("ITEM_DATA_LOAD_RESULT", function(id, ok)
  if ok and textPending[id] then
    textPending[id] = nil
    learnText(id)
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

-- where an NPC stands: where you are when its window opens (you're within reach of it then), the
-- zone's map and spot 0-1000. The app pins it there from then on, not at forever-db's spots. The
-- merchant switch (recordVendors) covers it; nothing inside instances, nothing for objects.
local function noteNpc()
  if not ns.db or not ns.FeatureOn("recordVendors") then return end
  local npc = ns.NpcOf(UnitGUID("npc"))
  if not npc or (IsInInstance and ns.Plain(IsInInstance())) then return end
  local map, _, x, y = ns.Where()
  if not map or not x or not y or x < 0 or x > 1 or y < 0 or y > 1 then return end
  ns.db.npcAt = ns.db.npcAt or {}
  ns.db.npcAt[npc] = { map, math.floor(x * 1000 + 0.5), math.floor(y * 1000 + 0.5), time() }
end
for _, e in ipairs({ "MERCHANT_SHOW", "TRAINER_SHOW", "TAXIMAP_OPENED", "GOSSIP_SHOW", "QUEST_GREETING", "QUEST_DETAIL",
                     "QUEST_PROGRESS", "QUEST_COMPLETE", "BANKFRAME_OPENED", "AUCTION_HOUSE_SHOW",
                     "PLAYER_INTERACTION_MANAGER_FRAME_SHOW" }) do
  ns.On(e, noteNpc)
end

-------------------------------------------------------------------------------
-- Session tracker (build plan K1): this session's gold by where it came from, what your bags
-- gained at the app's prices, and XP an hour.
--   A session starts when you log in. A /reload, or logging in again within 10 minutes, carries
--   on the same one; logging out ends it. Time AFK doesn't count.
--   Each change of your gold goes to the window open when it happens (loot, a quest, a vendor,
--   the mailbox, the auction house, a trainer, a flight master), else to "other". Money from the
--   mailbox is an auction sale when the mail's invoice says so; any other mail (and a trade) is
--   gold moved between characters, kept out of the session's gold.
--   The last 30 sessions are kept per character; the app reads them (Plan -> Track record).
-------------------------------------------------------------------------------
local SESSION_GAP = 10 * 60   -- logging in again within this carries on the same session
local SESSION_KEEP = 30       -- sessions kept per character
local GRACE = 2               -- seconds a window that just closed still gets the gold it caused
local RATE_AFTER = 5 * 60     -- play time before the line says gold an hour
local RECORD_DAYS = 7         -- the Plan's track record: sessions of the last week

-- where gold comes from, in the order the hover lists them ("transfer" isn't counted)
ns.SESSION_SOURCES = {
  { "loot", "Loot" }, { "quest", "Quests" }, { "vendor", "Vendors" }, { "sales", "Auction sales" },
  { "ah", "Auction buys and deposits" }, { "train", "Training" }, { "flight", "Flights" }, { "other", "Other" },
}
-- the windows that move gold: open and close events, and the newer interaction kinds
local WINDOWS = {
  { "MERCHANT_SHOW", "MERCHANT_CLOSED", "vendor" }, { "MAIL_SHOW", "MAIL_CLOSED", "mail" },
  { "AUCTION_HOUSE_SHOW", "AUCTION_HOUSE_CLOSED", "ah" }, { "TRAINER_SHOW", "TRAINER_CLOSED", "train" },
  { "TAXIMAP_OPENED", "TAXIMAP_CLOSED", "flight" }, { "TRADE_SHOW", "TRADE_CLOSED", "trade" },
  { "GUILDBANKFRAME_OPENED", "GUILDBANKFRAME_CLOSED", "trade" }, { "LOOT_OPENED", "LOOT_CLOSED", "loot" },
  { "QUEST_COMPLETE", "QUEST_FINISHED", "quest" },
}
local KINDS = { Merchant = "vendor", MailInfo = "mail", Auctioneer = "ah", Trainer = "train", TaxiNode = "flight",
                TradePartner = "trade", GuildBanker = "trade", QuestGiver = "quest" }
-- when more than one is open, the first of these gets the gold
local FIRST = { "mail", "ah", "vendor", "train", "flight", "trade", "loot", "quest" }

local me                       -- this character's saved data (ns.Char())
local seg                      -- when the current stretch of play began (nil while AFK or logged out)
local afkSince                 -- when you went AFK
local lastMoney, lastXP        -- your gold and XP when last seen
local open, shut, hint = {}, {}, {}   -- windows open now, when each closed, quest and loot money just now
local takes = {}               -- mail money you took, waiting for the gold: {kind, at}

local function current()
  if not ns.db or not ns.FeatureOn("session") then return nil end
  me = me or ns.Char()
  return me and me.session
end

local function readXP()
  local lv, xp, mx = ns.Plain(UnitLevel("player")), ns.Plain(UnitXP and UnitXP("player")), ns.Plain(UnitXPMax and UnitXPMax("player"))
  if type(lv) ~= "number" or type(xp) ~= "number" or type(mx) ~= "number" then return nil end
  return { lv = lv, xp = xp, mx = mx }
end

local function afkNow()
  return UnitIsAFK and ns.Plain(UnitIsAFK("player")) and true or false
end

-- what's in your bags: {[item id] = how many}
local function bagCounts()
  local out = {}
  if not C_Container then return out end
  for bag = 0, 5 do
    for slot = 1, (C_Container.GetContainerNumSlots(bag) or 0) do
      local info = C_Container.GetContainerItemInfo(bag, slot)
      local id = info and ns.Plain(info.itemID)
      if type(id) == "number" then out[id] = (out[id] or 0) + (info.stackCount or 1) end
    end
  end
  return out
end

-- one unit at the app's prices: what the auction house nets, or a vendor's price when that's more
local function unitValue(id)
  return math.max(ns.VendorPrice and ns.VendorPrice(id) or 0, ns.NetSale(id) or 0)
end

-- what your bags gained (or lost) since the session began
local function bagChange(s)
  if not s.bag0 then return 0 end
  local now, v = bagCounts(), 0
  for id, n in pairs(now) do v = v + (n - (s.bag0[id] or 0)) * unitValue(id) end
  for id, n in pairs(s.bag0) do if not now[id] then v = v - n * unitValue(id) end end
  return math.floor(v + 0.5)
end

-- seconds played in a session (AFK left out)
local function played(s, now)
  return (s.active or 0) + ((seg and me and s == me.session) and math.max(0, (now or time()) - seg) or 0)
end

local function stopStretch(s, now)
  if seg then s.active = (s.active or 0) + math.max(0, now - seg) end
  seg = nil
end

-- a finished session joins the last 30 (one with nothing in it is dropped)
local function archive(c, s)
  s.bag0, s.stop, s.ended = nil, s.ended or s.last or s.start, nil
  if (s.active or 0) < 60 and (s.gold or 0) == 0 and (s.xp or 0) == 0 then return end
  c.sessions = c.sessions or {}
  table.insert(c.sessions, s)
  while #c.sessions > SESSION_KEEP do table.remove(c.sessions, 1) end
end

-- logging in, a /reload or a new zone: carry on the session or start a new one
local function begin(initial, reloading)
  if not ns.db then return end
  me = ns.Char()
  local m = ns.Plain(GetMoney())
  if type(m) == "number" then lastMoney = m end
  lastXP = readXP()
  if not me or not ns.FeatureOn("session") then return end
  local now = time()
  local s = me.session
  -- logged out (or a login after the game closed without saying so) more than 10 minutes ago
  if s and not reloading and (s.ended or initial) and now - (s.ended or s.last or s.start or now) > SESSION_GAP then
    archive(me, s)
    s = nil
  end
  if not s then
    local lv = ns.Plain(UnitLevel("player"))
    s = { start = now, active = 0, afk = 0, gold = 0, xp = 0, bags = 0, by = {}, level0 = lv, level = lv }
    me.session = s
  end
  s.ended, s.last = nil, now
  if not s.bag0 then
    local b = bagCounts()
    if next(b) then s.bag0 = b end
  end
  afkSince = afkNow() and now or nil
  seg = (not afkSince) and now or nil
  if ns.UpdateSessionLine then ns.UpdateSessionLine() end
end

-- the switch (Settings): off stops the clock; on again carries on
function ns.SessionSwitch(on)
  if on then
    begin(false, false)
  elseif me and me.session then
    stopStretch(me.session, time())
  end
  if ns.UpdateSessionLine then ns.UpdateSessionLine() end
end

-- where gold that changed just now came from
local function mailSource(d)
  if d < 0 then return "transfer" end  -- postage, gold you sent, cash on delivery
  local now = GetTime()
  while takes[1] and now - takes[1].at > 30 do table.remove(takes, 1) end
  local t = table.remove(takes, 1)
  return t and t.kind or "transfer"
end
local function sourceNow(d)
  local now = GetTime()
  if d > 0 and hint.quest and now - hint.quest <= GRACE then hint.quest = nil return "quest" end
  if d > 0 and hint.loot and now - hint.loot <= GRACE then hint.loot = nil return "loot" end
  local w
  for _, k in ipairs(FIRST) do if open[k] then w = k break end end
  if not w then
    local at
    for k, t in pairs(shut) do if now - t <= GRACE and (not at or t > at) then w, at = k, t end end
  end
  if w == "mail" then return mailSource(d) end
  if w == "trade" then return "transfer" end
  return w or "other"
end

local function credit(s, src, d)
  s.by = s.by or {}
  s.by[src] = (s.by[src] or 0) + d
  if src ~= "transfer" then s.gold = (s.gold or 0) + d end
  s.last = time()
end

ns.On("PLAYER_ENTERING_WORLD", function(initial, reloading) begin(initial, reloading) end)
ns.On("PLAYER_LOGOUT", function()
  local s = current()
  if not s then return end
  local now = time()
  stopStretch(s, now)
  s.ended, s.last = now, now
end)
ns.On("PLAYER_MONEY", function()
  local m = ns.Plain(GetMoney())
  if type(m) ~= "number" then return end  -- (hidden right now: the next change counts it)
  local s = current()
  if s and lastMoney and m ~= lastMoney then credit(s, sourceNow(m - lastMoney), m - lastMoney) end
  lastMoney = m
  if s and ns.UpdateSessionLine then ns.UpdateSessionLine() end
end)
ns.On("PLAYER_XP_UPDATE", function(unit)
  if unit and unit ~= "player" then return end
  local x = readXP()
  if not x then return end
  local s = current()
  if s and lastXP then
    local gained
    if x.lv == lastXP.lv then gained = x.xp - lastXP.xp
    elseif x.lv == lastXP.lv + 1 then gained = (lastXP.mx - lastXP.xp) + x.xp end
    if gained and gained > 0 then s.xp = (s.xp or 0) + gained end
    s.level = x.lv
  end
  lastXP = x
end)
ns.On("PLAYER_FLAGS_CHANGED", function(unit)
  if unit and unit ~= "player" then return end
  local s, now = current(), time()
  if afkNow() then
    afkSince = afkSince or now
    if s then stopStretch(s, now) end
    seg = nil
  else
    if s and afkSince then s.afk = (s.afk or 0) + math.max(0, now - afkSince) end
    afkSince = nil
    if s and not seg then seg = now end
  end
  if ns.UpdateSessionLine then ns.UpdateSessionLine() end
end)
ns.On("WGF_BAGS", function()
  local s = current()
  if not s then return end
  if not s.bag0 then
    local b = bagCounts()
    if next(b) then s.bag0 = b end
  end
  s.bags = bagChange(s)
end)
for _, w in ipairs(WINDOWS) do
  ns.On(w[1], function() open[w[3]] = true end)
  ns.On(w[2], function() open[w[3]], shut[w[3]] = nil, GetTime() end)
end
local function windowOf(kind)
  local t = Enum and Enum.PlayerInteractionType
  if not t or kind == nil then return nil end
  for name, w in pairs(KINDS) do if t[name] ~= nil and t[name] == kind then return w end end
end
ns.On("PLAYER_INTERACTION_MANAGER_FRAME_SHOW", function(kind)
  local w = windowOf(kind)
  if w then open[w] = true end
end)
ns.On("PLAYER_INTERACTION_MANAGER_FRAME_HIDE", function(kind)
  local w = windowOf(kind)
  if w then open[w], shut[w] = nil, GetTime() end
end)
ns.On("QUEST_TURNED_IN", function(_, _, money) if (ns.Plain(money) or 0) > 0 then hint.quest = GetTime() end end)
ns.On("CHAT_MSG_MONEY", function() hint.loot = GetTime() end)
-- mail money you take: an auction sale when its invoice says so, a refund or a purchase when
-- it's another auction house invoice (or an outbid), else gold from someone
local function took(i)
  if not GetInboxHeaderInfo then return end
  local h = { pcall(GetInboxHeaderInfo, i) }
  if not h[1] then return end
  local sender, money = ns.Plain(h[4]), ns.Plain(h[6])
  if type(money) ~= "number" or money <= 0 then return end
  local ok, invoice = false, nil
  if GetInboxInvoiceInfo then ok, invoice = pcall(GetInboxInvoiceInfo, i) end
  invoice = ok and ns.Plain(invoice) or nil
  local kind = "transfer"
  if invoice == "seller" then
    kind = "sales"
  elseif invoice or (type(sender) == "string" and sender:find("Auction House", 1, true)) then
    kind = "ah"
  end
  takes[#takes + 1] = { kind = kind, at = GetTime() }
end
if hooksecurefunc then
  pcall(hooksecurefunc, "TakeInboxMoney", took)
  pcall(hooksecurefunc, "AutoLootMailItem", took)
end
-- the clock: the line's gold an hour moves on, and the session's last moment is kept
ns.On("WGF_READY", function()
  if not (C_Timer and C_Timer.NewTicker) then return end
  C_Timer.NewTicker(30, function()
    local s = current()
    if not s then return end
    s.last = time()
    if ns.UpdateSessionLine then ns.UpdateSessionLine() end
  end)
end)

-------------------------------------------------------------------------------
-- the session in words: the one line, its hover and the details
-------------------------------------------------------------------------------
-- "+12g", "+45s", "-3c": whole units, for the one line
local function short(c)
  local a, sign = math.abs(c or 0), (c or 0) < 0 and "-" or "+"
  if a >= 10000 then return sign .. math.floor(a / 10000) .. "|cffffd700g|r" end
  if a >= 100 then return sign .. math.floor(a / 100) .. "|cffc7c7cfs|r" end
  return sign .. math.floor(a) .. "|cffeda55fc|r"
end
local function signed(c) return ((c or 0) >= 0 and "+" or "") .. ns.Money(c or 0) end
local function perHour(v, secs) return secs >= RATE_AFTER and v * 3600 / secs or nil end

-- the forms of the one line, longest first
function ns.SessionTexts(now)
  local s = current()
  if not s then return {} end
  local g = short(s.gold or 0)
  local rate = perHour(s.gold or 0, played(s, now))
  if not rate then return { "Session " .. g, g } end
  local r = short(rate):gsub("^%+", "") .. "/h"
  return { string.format("Session %s · %s", g, r), string.format("%s · %s", g, r), g }
end

-- what a session made, line by line (the hover and the details)
local function sessionFacts(s, now)
  local secs = played(s, now)
  local out = {}
  local rate = perHour(s.gold or 0, secs)
  out[#out + 1] = string.format("Gold: %s in %s of play%s.", signed(s.gold), ns.Minutes(secs / 60),
    rate and string.format(" (%s an hour)", ns.Money(rate)) or "")
  for _, src in ipairs(ns.SESSION_SOURCES) do
    local v = (s.by or {})[src[1]]
    if v and v ~= 0 then out[#out + 1] = string.format("  %s: %s", src[2], signed(v)) end
  end
  local moved = (s.by or {}).transfer
  if moved and moved ~= 0 then out[#out + 1] = string.format("Mail and trades: %s (not counted).", signed(moved)) end
  out[#out + 1] = string.format("Bags: %s at the app's prices.", signed(s.bags or 0))
  if (s.xp or 0) > 0 then
    local xr = perHour(s.xp, secs)
    out[#out + 1] = string.format("XP: %d%s.", s.xp, xr and string.format(" (%d an hour)", math.floor(xr + 0.5)) or "")
  end
  if (s.afk or 0) >= 60 then out[#out + 1] = string.format("AFK: %s, not counted.", ns.Minutes(s.afk / 60)) end
  return out
end

-- the Plan's estimate: gold an hour of its picks (the totals of ns.Plan), or nil
local function planRate(totals)
  if not totals or (totals.play or 0) <= 0 or (totals.profit or 0) <= 0 then return nil end
  return totals.profit / totals.play * 60
end

-- your sessions of the last week (this one too): how many, play time, gold and XP an hour
function ns.SessionRecord(now)
  now = now or time()
  if not current() then return nil end
  local n, secs, gold, xp = 0, 0, 0, 0
  local list = {}
  for _, s in ipairs(me.sessions or {}) do list[#list + 1] = s end
  list[#list + 1] = me.session
  for _, s in ipairs(list) do
    if (s.stop or s.last or s.start or 0) >= now - RECORD_DAYS * 86400 then
      n, secs, gold, xp = n + 1, secs + played(s, now), gold + (s.gold or 0), xp + (s.xp or 0)
    end
  end
  if secs < RATE_AFTER then return nil end
  return { n = n, secs = secs, gold = gold, xp = xp, gold_h = gold * 3600 / secs, xp_h = xp * 3600 / secs }
end

-- one line for the Plan's track record: your sessions against the Plan's estimate
function ns.SessionRecordText(totals, now)
  local r = ns.SessionRecord(now)
  if not r then return nil end
  local est = planRate(totals)
  return string.format("Your sessions, last %d days: %d, %s of play, %s an hour%s%s.", RECORD_DAYS, r.n, ns.Minutes(r.secs / 60),
    ns.Money(r.gold_h), r.xp > 0 and string.format(" and %d XP an hour", math.floor(r.xp_h + 0.5)) or "",
    est and string.format(" (the Plan: about %s an hour)", ns.Money(est)) or "")
end

-- the hover of the one line
function ns.SessionLines(now)
  local s = current()
  if not s then return nil end
  local out = { "This session" }
  for _, l in ipairs(sessionFacts(s, now)) do out[#out + 1] = l end
  out[#out + 1] = "|cffaaaaaaClick: your sessions and the Plan's estimate|r"
  return out
end

-- the details (a click on the line), in the shared detail layout: the header ("Your sessions"),
-- this session's gold and gold an hour beside the picture, then sections of one fact a line: this
-- session (each source a row), the last week against the Plan's estimate, and the sessions before
-- (a row each: when and how long, the gold). -> the row it opens from (its tip: the sections)
function ns.SessionDetails(now)
  now = now or time()
  local s = current()
  if not s then return nil end
  local secs = played(s, now)
  local rate = perHour(s.gold or 0, secs)
  local lines = { "Your sessions", "This session, since " .. date("%d %b %H:%M", s.start) .. ":" }
  for _, l in ipairs(sessionFacts(s, now)) do lines[#lines + 1] = l end
  local page = ns.main and ns.main.pages and ns.main.pages.quests
  local rec = ns.SessionRecordText(page and page.totals, now)
  if rec then
    lines[#lines + 1] = " "
    lines[#lines + 1] = rec
  end
  local done = me.sessions or {}
  if #done > 0 then
    lines[#lines + 1] = "Before this one:"
    for k = #done, math.max(1, #done - 7), -1 do
      local x = done[k]
      lines[#lines + 1] = string.format("%s, %s: %s%s", date("%d %b %H:%M", x.start or 0), ns.Minutes(played(x, now) / 60),
        signed(x.gold), (x.xp or 0) > 0 and string.format(", %d XP", x.xp) or "")
    end
  end
  local sub = ns.Minutes(secs / 60) .. " of play"
  if rate then sub = ns.Money(rate) .. " an hour  -  " .. sub end
  return { left = "Your sessions", icon = "gold", right = signed(s.gold), sub = sub, tip = lines }
end

-- the details open on the Plan tab (the arrow back goes to its list)
function ns.OpenSession()
  local it = ns.SessionDetails()
  if not it then return end
  ns.ShowTab("quests")
  ns.OpenDetails(ns.main.pages.quests.list, it)
end

-- the one line sits in the window's title bar, between the title and the prices' age, in the
-- longest form that fits there (none when nothing fits)
local HEAD_GAP = 16
local function headerLine(f)
  if f.session then return f.session end
  local fs = ns.OneLine(ns.Text(f, "GameFontHighlightSmall"))
  fs:SetJustifyH("LEFT")
  fs.hover = ns.HoverTip(fs, function() return ns.SessionLines() end)
  fs.hover:SetScript("OnMouseUp", function() ns.OpenSession() end)
  f.session = fs
  return fs
end
function ns.UpdateSessionLine()
  local f = ns.main
  if not f or not f.title or not f.age or not f.refresh or not f.full then return end
  local fs = headerLine(f)
  -- the room left between the title and the prices' age (UI.lua's title bar, right to left:
  -- close, Reload prices, fullscreen, the age)
  local width = ns.StringWidth
  local age = (f.age:GetText() or "") ~= "" and (width(f.age) + HEAD_GAP) or 0
  local right = f:GetWidth() - 34 - f.refresh:GetWidth() - 6 - f.full:GetWidth() - 8 - age - HEAD_GAP
  local room = math.floor(right - (12 + width(f.title) + HEAD_GAP))
  local pick, w
  fs:ClearAllPoints()
  fs:SetPoint("LEFT", f.title, "RIGHT", HEAD_GAP, 0)
  for _, t in ipairs(ns.SessionTexts()) do
    fs:SetText(t)
    w = width(fs)
    if w <= room then pick = t break end
  end
  fs:SetText(pick or "")
  fs:SetShown(pick ~= nil)
  fs.hover:SetShown(pick ~= nil)
  if pick then fs:SetWidth(math.ceil(w) + 1) end
end
-- the window (UI.lua) lays out its title bar again when it's built, resized or a tab opens
if hooksecurefunc then
  hooksecurefunc(ns, "Main", function()
    local f = ns.main
    if f and not f.sessionHooked then
      f.sessionHooked = true
      hooksecurefunc(f, "Layout", function() ns.UpdateSessionLine() end)
      ns.UpdateSessionLine()
    end
  end)
  hooksecurefunc(ns, "ShowTab", function() ns.UpdateSessionLine() end)
end

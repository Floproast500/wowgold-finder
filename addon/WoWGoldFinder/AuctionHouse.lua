-- WoW Gold Finder: a panel next to the auction house.
--   Buy   - your plan's shopping list and accepted quests (click: details, with Buy)
--   Sell  - what in your bags is worth posting, at what price (click: details, with Post)
--   Deals - while you browse, listings under your plan's price limit (or well under market)
-- Buy and Post are buttons in a row's details: the game lets an addon buy and post only from a
-- click on its own button, one call per click (see "Buy and Post buttons" below).
local ADDON, ns = ...
if not CreateFrame then return end

local panel, view = nil, "buy"
local deals = {}
local repaintTrades  -- (below: the Buy and Post buttons say what they'd do now)

local function atBlackwater()
  -- Blackwater auctioneers are neutral: the faction check below is the most reliable signal
  local name = UnitName and UnitName("npc")
  return name and UnitReaction and UnitReaction("player", "npc") == 4
end

ns.AtBlackwater = atBlackwater

local function liveText(id, house)
  local l = ns.LiveFor and ns.LiveFor(id, house)
  if not l then return nil end
  if l.units <= 0 then
    return ns.Tone("neg", string.format("gone: cheapest now %s", l.cheapest and ns.Money(l.cheapest, true) or "none listed"))
  end
  return ns.Tone("pos", string.format("%d left at your price (checked just now)", l.units))
end

local function search(id)
  local name = ns.ItemName(id)
  local bar = AuctionHouseFrame and AuctionHouseFrame.SearchBar
  if bar and bar.SearchBox then
    bar.SearchBox:SetText(name)
    if bar.StartSearch then pcall(bar.StartSearch, bar) end
  end
end

ns.SearchAH = search

local function buyRows()
  local d, rows = ns.Data(), {}
  local bw = atBlackwater()
  local house = bw and "blackwater" or "home"  -- (used for live prices too)
  if not ns.FeatureOn("ahBuy") then return { { left = "The shopping list is off.", right = "|cff40ff40Turn on|r", tip = { "Shopping list (Buy)", "Click: turn it on (a switch in Settings)." },
    onClick = function() ns.SetFeature("ahBuy", true) ns.UpdateAHPanel() end } } end
  local seen = {}
  for qid, q in pairs(ns.db.quests or {}) do
    for i, st in ipairs(q.task.steps or {}) do
      if st["do"] == "buy" and st.house == house and st.item and not (q.done and q.done[i]) then
        seen[st.item] = true
        local _, prog = ns.StepProgress(q, i, ns.Count)
        -- where the row comes from (H10): a quest you accepted, or the app's plan
        local live = liveText(st.item, house)
        rows[#rows + 1] = { icon = "buy", left = ns.ItemName(st.item), right = ns.Money(st.max), badge = ns.Badge("kind", "quest"),
                            sub = string.format("at most %s each  -  your quest: %s bought", ns.Money(st.max), prog or "0") .. (live and ("  -  " .. live) or ""),
                            tip = ns.TipFooter({ ns.ItemName(st.item), string.format("Buy %d for %s or less each.", st.qty or 0, ns.Money(st.max)),
                                    "For your quest: " .. (q.task.title or "") }, { click = "search for it", item = true }),
                            color = { 1, 0.82, 0 }, item = st.item, onClick = function() search(st.item) end,
                            trade = st.max and { kind = "buy", item = st.item, qty = st.qty or 1, max = st.max, house = st.house, quest = qid, step = i } or nil }
      end
    end
  end
  for _, s in ipairs(d and d.shopping or {}) do
    if s.house == house and not seen[s.item] then
      local live = liveText(s.item, house)
      local tip = { ns.ItemName(s.item), string.format("The app's plan buys %d for %s or less each.", s.qty, ns.Money(s.max)),
                    "This list is the app's plan ranked by return on gold (the app's shopping list)." }
      if ns.PlanMode and ns.PlanMode() ~= "gold" then
        tip[#tip + 1] = ns.Tone("caution", "Your quest board ranks differently, so it may not pick this task.")
      end
      rows[#rows + 1] = { icon = "buy", left = ns.ItemName(s.item), right = ns.Money(s.max), badge = ns.Badge("kind", "plan"),
                          sub = string.format("at most %s each  -  app plan (return on gold): buy %d", ns.Money(s.max), s.qty) .. (live and ("  -  " .. live) or ""),
                          tip = ns.TipFooter(tip, { click = "search for it", item = true }),
                          item = s.item, onClick = function() search(s.item) end,
                          trade = s.max and { kind = "buy", item = s.item, qty = s.qty or 1, max = s.max, house = s.house } or nil }
    end
  end
  if #rows == 0 then
    rows[1] = bw and { left = "Your plan buys at your faction's auction house." }
      or { left = "No buys in your plan.", right = "|cff40ff40Open Plan|r", tip = { "No buys in your plan", "Click: open the Plan." },
           onClick = function() ns.ShowTab("quests") end }
  end
  return rows
end

local function sellRows()
  if not ns.FeatureOn("ahSell") then return { { left = "Sell suggestions are off.", right = "|cff40ff40Turn on|r", tip = { "Sell suggestions (Sell)", "Click: turn them on (a switch in Settings)." },
    onClick = function() ns.SetFeature("ahSell", true) ns.UpdateAHPanel() end } } end
  local rows = {}
  local counts = {}
  if C_Container then
    for bag = 0, 5 do
      for slot = 1, (C_Container.GetContainerNumSlots(bag) or 0) do
        local info = C_Container.GetContainerItemInfo(bag, slot)
        if info and info.itemID and not info.isBound then
          counts[info.itemID] = (counts[info.itemID] or 0) + (info.stackCount or 1)
        end
      end
    end
  end
  local d = ns.Data()
  local cut = d and d.cut or 0.05
  for id, n in pairs(counts) do
    local p = ns.Price(id)
    local vendor = select(11, C_Item.GetItemInfo(id)) or 0
    local ah = p and (p.sale or p.mv)
    local live = ns.ScanFor and ns.ScanFor(id)
    if live and live.min then
      -- undercut what's listed right now, but never above what buyers pay
      ah = ah and math.min(ah, math.max(1, live.min - 1)) or math.max(1, live.min - 1)
    end
    if ah or vendor > 0 then
      local net = (ah or 0) * (1 - cut)
      local better = net > vendor
      local value = (better and net or vendor) * n
      if value >= 100 then
        rows[#rows + 1] = {
          icon = better and "post" or "vendor", item = id,
          left = ns.ItemName(id),
          right = better and ns.Money(ah) or ns.Money(vendor),
          badge = not better and ns.Badge("kind", "vendor it") or nil,
          sub = string.format("%d in your bags  -  ", n) .. (better and string.format("post each at %s  -  about %s after the cut%s%s", ns.Money(ah), ns.Money(value),
            p and p.spd and p.spd > 0 and string.format(", ~%.0f sell a day", p.spd) or "",
            p and not p.proven and " (asking price, unproven)" or "")
            or string.format("a vendor pays more than the auction house nets (%s)", ns.Money(net))),
          tip = ns.TipFooter({ ns.ItemName(id) .. " x" .. n,
                  better and string.format("Post at %s each; about %s for all after the auction house cut.", ns.Money(ah), ns.Money(value))
                    or string.format("A vendor pays %s each, more than the auction house would net you.", ns.Money(vendor)),
                  p and (p.proven and "Price backed by real sales." or ns.Tone("caution", "Price is what sellers ask: nobody may buy at it.")) or "" },
                  { click = "search for it (and see the competition)", item = true }),
          value = value, onClick = function() search(id) end,
          trade = better and ah and ah >= 1 and { kind = "post", item = id, qty = n, price = math.floor(ah) } or nil,
          color = better and { 0.4, 1, 0.4 } or { 0.7, 0.7, 0.7 },
        }
      end
    end
  end
  table.sort(rows, function(a, b) return a.value > b.value end)
  if #rows == 0 then rows[1] = { left = "Nothing in your bags worth selling." } end
  return rows
end

local function dealRows()
  local rows = {}
  for _, dl in pairs(deals) do rows[#rows + 1] = dl end
  table.sort(rows, function(a, b) return (a.saving or 0) > (b.saving or 0) end)
  if #rows == 0 then
    rows[1] = not ns.FeatureOn("ahDeals")
      and { left = "Deal highlighting is off.", right = "|cff40ff40Turn on|r", tip = { "Highlight deals", "Click: turn it on (a switch in Settings)." },
            onClick = function() ns.SetFeature("ahDeals", true) ns.UpdateAHPanel() end }
      or { left = "Search for an item to find deals.", tip = { "Deals", "Listings under your plan's price, or 20%+ under market value." } }
  end
  return rows
end

local VIEW_CAPTION = {
  buy = "Your shopping list. Click an item to buy it.",
  sell = "What's worth selling from your bags. Click to post it.",
  deals = "Cheap listings found while you search (yours to buy).",
}
local CAPTION_NO_TRADE = {
  buy = "Your shopping list. Click an item for details.",
  sell = "What's worth selling from your bags. Click for details.",
}

function ns.AHView() return view end

-- the Deals button counts what it found: "Deals (3)" (the panel stays on the view you picked)
local function dealCount()
  local n = 0
  for _ in pairs(deals) do n = n + 1 end
  return n
end

function ns.UpdateAHPanel()
  if not panel then return end
  local n = dealCount()
  panel.views:SetLabel("deals", n > 0 and string.format("Deals (%d)", n) or "Deals")
  local open = AuctionHouseFrame and AuctionHouseFrame:IsShown()
  panel:SetShown(open and ns.db.settings.ahPanel and true or false)
  if not panel:IsShown() then return end
  if not ns.HasData() then
    panel.list:Set({ { left = "No data from the app." } })
    return
  end
  local rows = view == "buy" and buyRows() or view == "sell" and sellRows() or dealRows()
  panel.views:Update()
  panel.caption:SetText(not ns.FeatureOn("ahTrade") and CAPTION_NO_TRADE[view] or VIEW_CAPTION[view])
  panel.list:Set(rows)
  local age = ns.DataAgeHours()
  local running, left = false, 0
  if ns.LiveBusy then running, left = ns.LiveBusy() end
  local fstate, fpct
  if ns.FullScanState then fstate, fpct = ns.FullScanState() end
  if fstate then
    panel.age:SetText(ns.Tone("caution", fstate == "waiting" and "Asking for a full scan..."
      or string.format("Scanning the whole auction house... %d%%", fpct or 0)))
  elseif running then
    panel.age:SetText(ns.Tone("caution", string.format("Checking live prices... (%d to go)", left)))
  elseif ns.liveDone and time() - ns.liveDone < 900 then
    panel.age:SetText(ns.Tone("pos", "Live prices checked " .. (time() - ns.liveDone < 60 and "just now" or ns.Minutes((time() - ns.liveDone) / 60) .. " ago")))
  else
    panel.age:SetText(age and ns.Tone("neutral", string.format("app prices from %s ago", (ns.Hours(age):gsub("~", "")))) or "")
  end
end

local function build()
  if panel or not AuctionHouseFrame then return end
  panel = ns.Panel("WoWGoldFinderAH", AuctionHouseFrame, 320, 440, "WoW Gold Finder")
  panel:SetPoint("TOPLEFT", AuctionHouseFrame, "TOPRIGHT", 2, 0)
  panel:SetPoint("BOTTOMLEFT", AuctionHouseFrame, "BOTTOMRIGHT", 2, 0)
  panel.check = ns.Button(panel, "Scan now", nil, function() if ns.Refresh then ns.Refresh() end end, "primary")
  panel.check:SetPoint("TOPRIGHT", -8, -6)
  panel.check:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_TOP")
    GameTooltip:SetText("Scan now", 1, 0.82, 0)
    local wait = ns.FullScanWait and ns.FullScanWait() or 0
    if wait <= 0 then
      GameTooltip:AddLine("Scans the whole auction house for live prices (a few seconds). Blizzard allows "
        .. "one full scan every 15 minutes; it also runs by itself when you open the auction house.", 1, 1, 1, true)
    else
      GameTooltip:AddLine(string.format("Next full scan allowed in %d min. Until then this checks just the "
        .. "items your plan and quests would buy.", math.ceil(wait / 60)), 1, 1, 1, true)
    end
    GameTooltip:Show()
  end)
  panel.check:SetScript("OnLeave", function() GameTooltip:Hide() end)
  panel.age = ns.OneLine(ns.Text(panel, "GameFontDisableSmall"))
  panel.age:SetPoint("TOPLEFT", 12, -26)
  panel.body = CreateFrame("Frame", nil, panel)
  panel.body:SetPoint("TOPLEFT", 0, -38)
  panel.body:SetPoint("BOTTOMRIGHT", 0, 0)
  panel.body.detailsInset = 10
  panel.body.pw = 320  -- (the panel's width: a row's details lay out their buttons in it)
  panel.views = ns.Choice(panel.body, "", {
    { value = "buy", label = "Buy", tip = "Your plan's shopping list and the quests you've accepted." },
    { value = "sell", label = "Sell", tip = "Items in your bags worth selling, and at what price." },
    { value = "deals", label = "Deals", tip = "Listings under your price limit (or well under market value) as you search." },
  }, function() return view end, function(v) view = v ns.UpdateAHPanel() end)
  panel.views:SetPoint("TOPLEFT", 10, -2)
  panel.caption = ns.Wrap(ns.Text(panel.body, "GameFontDisableSmall"), 2)
  panel.caption:SetPoint("TOPLEFT", 12, -28)
  panel.caption:SetPoint("TOPRIGHT", -12, -28)
  panel.list = ns.List(panel.body, 38)
  panel.list:SetPoint("TOPLEFT", panel.caption, "BOTTOMLEFT", -4, -4)
  panel.list:SetPoint("BOTTOMRIGHT", -28, 22)
  panel.hint = ns.Hint(panel.body, "Click a row for details. Shift-click: search.",
    { "A row's details have Buy (or Post): one click, one purchase or post." })
  panel.body.hint = panel.hint
  panel.hint:ClearAllPoints()
  panel.hint:SetPoint("BOTTOMLEFT", 12, 8)
  panel.hint:SetPoint("BOTTOMRIGHT", -12, 8)
end

local ahOpen = false  -- between the auction house's open and close events (Buy and Post work only then)

local function onOpen()
  ahOpen = true
  build()
  if panel then ns.CloseDetails(panel.body) end
  deals = {}
  ns.UpdateAHPanel()
  repaintTrades()
end

local function onClose()
  ahOpen = false
  if panel then panel:Hide() end
  if ns.TradesClosed then ns.TradesClosed() end
end

ns.On("AUCTION_HOUSE_SHOW", onOpen)
ns.On("PLAYER_INTERACTION_MANAGER_FRAME_SHOW", function(kind)
  if Enum and Enum.PlayerInteractionType and kind == Enum.PlayerInteractionType.Auctioneer then
    if C_Timer then C_Timer.After(0, onOpen) else onOpen() end
  end
end)
ns.On("PLAYER_INTERACTION_MANAGER_FRAME_HIDE", function(kind)
  if Enum and Enum.PlayerInteractionType and kind == Enum.PlayerInteractionType.Auctioneer then onClose() end
end)
ns.On("AUCTION_HOUSE_CLOSED", onClose)
ns.On("WGF_BAGS", function()
  if panel and panel:IsShown() then ns.UpdateAHPanel() end
  repaintTrades()
end)

-- your plan's or quest's limit for an item: {max, qty, why = "quest"/"plan", quest, step}
local function planFor(id)
  for qid, q in pairs(ns.db.quests or {}) do
    for i, st in ipairs(q.task.steps or {}) do
      if st["do"] == "buy" and st.item == id and st.max then
        return { max = st.max, qty = st.qty or 1, house = st.house, why = "quest", quest = qid, step = i }
      end
    end
  end
  for _, s in ipairs((ns.Data() or {}).shopping or {}) do
    if s.item == id and s.max then return { max = s.max, qty = s.qty or 1, house = s.house, why = "plan" } end
  end
end

-- the price you'd pay at most for an item: your plan/quest limit, else 80% of market value
local function limitFor(id)
  local pl = planFor(id)
  if pl then return pl.max, pl.why end
  local p = ns.Price(id, atBlackwater())
  if p and (p.sale or p.mv) then return math.floor((p.sale or p.mv) * 0.8), "market" end
  return nil
end

local function recordDeal(id, units, cheapest, limit, why)
  if units <= 0 or not ns.FeatureOn("ahDeals") then deals[id] = nil return end
  -- Buy in its details: for your plan's or quest's buys (a market-value deal has no amount planned)
  local pl = why ~= "market" and planFor(id) or nil
  deals[id] = {
    trade = pl and { kind = "buy", item = id, qty = pl.qty, max = pl.max, house = pl.house, quest = pl.quest, step = pl.step } or nil,
    left = ns.ItemName(id),
    right = ns.Money(cheapest),
    badge = ns.Badge("kind", why == "market" and "-20%" or "under limit"),
    sub = string.format("%d listed under %s  -  cheapest %s  -  ", units, ns.Money(limit), ns.Money(cheapest))
      .. (why == "market" and "20%+ under market value" or ("within your " .. why .. "'s limit")),
    saving = units * (limit - cheapest), color = { 0.4, 1, 0.4 },
    tip = ns.TipFooter({ ns.ItemName(id), string.format("%d listed at or under %s (cheapest %s).", units, ns.Money(limit), ns.Money(cheapest)),
            why == "market" and "That's 20%+ under market value." or ("Within your " .. why .. "'s price limit."),
            (pl and ns.FeatureOn("ahTrade")) and "Its details have a Buy button." or "Buy with Blizzard's Buy button." },
            { click = "search for it again", item = true }),
    icon = "gold", item = id,
    onClick = function() search(id) end,
  }
  -- stays on the view you picked (M14); the Deals button shows how many it found
  ns.UpdateAHPanel()
end

ns.On("COMMODITY_SEARCH_RESULTS_UPDATED", function(id)
  if not C_AuctionHouse or not id then return end
  local limit, why = limitFor(id)
  if not limit then return end
  local units, cheapest = 0, nil
  for i = 1, (C_AuctionHouse.GetNumCommoditySearchResults(id) or 0) do
    local r = C_AuctionHouse.GetCommoditySearchResultInfo(id, i)
    if r and r.unitPrice and r.unitPrice <= limit then
      units = units + (r.quantity or 0)
      cheapest = cheapest and math.min(cheapest, r.unitPrice) or r.unitPrice
    end
  end
  recordDeal(id, units, cheapest or 0, limit, why)
end)

ns.On("ITEM_SEARCH_RESULTS_UPDATED", function(itemKey)
  if not C_AuctionHouse or not itemKey or not itemKey.itemID then return end
  local id = itemKey.itemID
  local limit, why = limitFor(id)
  if not limit then return end
  local units, cheapest = 0, nil
  for i = 1, (C_AuctionHouse.GetNumItemSearchResults(itemKey) or 0) do
    local r = C_AuctionHouse.GetItemSearchResultInfo(itemKey, i)
    local price = r and (r.buyoutAmount or r.bidAmount)
    if price and price <= limit then
      units = units + (r.quantity or 1)
      cheapest = cheapest and math.min(cheapest, price) or price
    end
  end
  recordDeal(id, units, cheapest or 0, limit, why)
end)

-------------------------------------------------------------------------------
-- Buy and Post buttons (in a row's details). The game lets an addon buy and post only from a click
-- on its own button, so every purchase and post is one call made inside one click here:
--   commodities: Buy asks the auction house for the exact price; the button turns into
--     "Confirm: N for <total>" and the next click buys (refused above the plan's price limit,
--     without the gold, or when no price comes back)
--   gear: one click buys the cheapest listing at or under the limit
--   Post: one click posts what's in your bags at the suggested price
-- A trade is {kind = "buy", item, qty, max, house, quest, step} or {kind = "post", item, qty, price}.
-------------------------------------------------------------------------------
local WAIT = 5               -- seconds the auction house has to answer
local QUOTE = 10             -- seconds a price counts for (when the game doesn't say)
local HOURS = { 2, 8, 24 }   -- auction lengths on Forever: the game's durations 1, 2 and 3 (when its names for them don't say)
local pend                   -- the buy or post the auction house hasn't answered yet
local bound = setmetatable({}, { __mode = "k" })  -- [button] = {trade =, relayout =}
local kindOf, keyOf, asked, tried = {}, {}, {}, {}  -- an item's kind and search key, searches asked, auctions bid on
-- what Post would put up, found when its button is painted: [item id] = {loc, bag, slot, n, k, qty, valid}.
-- The click uses this location: Forever blocks a post from a click that made its own item location.
local stacks = {}

local function say(msg) ns.Print(msg) end
local function atAH() return ahOpen and ns.AtAH and ns.AtAH() or false end
local function ready()
  local ah = C_AuctionHouse
  return ah and not (ah.IsThrottledMessageSystemReady and not ah.IsThrottledMessageSystemReady())
end

-- buys of an item since a time (the app's data doesn't know about them yet; bought goods wait in the mail)
local function boughtSince(id, house, since)
  local n = 0
  for _, b in ipairs(ns.db.ahBuys or {}) do
    if b.item == id and (b.ts or 0) > since and (not house or b.house == house) then n = n + (b.qty or 0) end
  end
  return n
end

-- how many a Buy button still has to buy
local function wanted(t)
  local since = (ns.Data() or {}).generated or 0
  if t.quest then
    local q = ns.db.quests[t.quest]
    local st = q and q.task.steps[t.step]
    if not st or (q.done and q.done[t.step]) then return 0 end
    local have = math.max(0, (ns.Count(t.item) or 0) - ((q.counts0 or {})[t.item] or 0))
    have = math.max(have, boughtSince(t.item, t.house, math.max(since, q.accepted or 0)))
    return math.max(0, (st.qty or 1) - have)
  end
  return math.max(0, (t.qty or 1) - boughtSince(t.item, t.house, since))
end

-- the cheapest units listed at or under the limit (not your own), up to n: how many, what they cost
local function commodityOffer(t, n)
  local units, cost = 0, 0
  for i = 1, (C_AuctionHouse.GetNumCommoditySearchResults(t.item) or 0) do
    if units >= n then break end
    local r = C_AuctionHouse.GetCommoditySearchResultInfo(t.item, i)
    if r and r.unitPrice and r.unitPrice <= t.max then
      local take = math.min(n - units, math.max(0, (r.quantity or 0) - (r.numOwnerItems or 0)))
      units, cost = units + take, cost + take * r.unitPrice
    end
  end
  return units, cost
end

-- the cheapest buyout at or under the limit (not yours, not bid on already)
local function itemOffer(t)
  local key = keyOf[t.item] or (C_AuctionHouse.MakeItemKey and C_AuctionHouse.MakeItemKey(t.item))
  if not key then return nil end
  local best, bestEach
  for i = 1, (C_AuctionHouse.GetNumItemSearchResults(key) or 0) do
    local r = C_AuctionHouse.GetItemSearchResultInfo(key, i)
    local q = r and math.max(1, r.quantity or 1)
    local each = r and r.buyoutAmount and r.buyoutAmount / q
    -- (yours: this character's or one of your alts', which only loses the auction house's cut)
    if each and r.auctionID and not tried[r.auctionID] and not r.containsOwnerItem and not r.containsAccountItem
      and each <= t.max and (not best or each < bestEach) then
      best, bestEach = r, each
    end
  end
  return best
end

-- ask the auction house for an item's listings (the answer repaints the buttons)
local function lookUp(id)
  if not (C_AuctionHouse.SendSearchQuery and C_AuctionHouse.MakeItemKey) or not ready() then return false end
  local sorts = { { sortOrder = Enum and Enum.AuctionHouseSortOrder and Enum.AuctionHouseSortOrder.Price or 0, reverseSort = false } }
  local ok = pcall(C_AuctionHouse.SendSearchQuery, C_AuctionHouse.MakeItemKey(id), sorts, false)
  if ok then asked[id] = GetTime() end
  return ok
end

-- what's in your bags to post: the first stack's bag and slot, and how many in all
local function bagStack(id)
  if not C_Container then return nil, nil, 0 end
  local at, slotAt, n = nil, nil, 0
  for bag = 0, 5 do
    for slot = 1, (C_Container.GetContainerNumSlots(bag) or 0) do
      local info = C_Container.GetContainerItemInfo(bag, slot)
      if info and info.itemID == id and not info.isBound then
        n = n + (info.stackCount or 1)
        if not at and not info.isLocked then at, slotAt = bag, slot end
      end
    end
  end
  return at, slotAt, n
end

-- commodity or gear: the game says, for the stack in your bags (else what a search found)
local function postKind(loc, id)
  local ah, S = C_AuctionHouse, Enum and Enum.ItemCommodityStatus
  if ah.GetItemCommodityStatus and S then
    local ok, s = pcall(ah.GetItemCommodityStatus, loc)
    if ok and s == S.Commodity then return "commodity" end
    if ok and s == S.Item then return "item" end
  end
  return kindOf[id]
end

-- auction lengths in hours (the game's durations 1, 2 and 3), read from the game's own names for
-- them ("2 Hours", "8 Hours", "24 Hours" on Forever); Forever's 2, 8 and 24 when they don't say
local function hours()
  local out = {}
  for i, k in ipairs({ "ONE", "TWO", "THREE" }) do
    local s = _G["AUCTION_DURATION_" .. k]
    local h = type(s) == "string" and tonumber(s:match("%d+")) or nil
    if not h or h <= 0 or (i > 1 and h <= out[i - 1]) then return HOURS end
    out[i] = h
  end
  return out
end

-- the auction length: the one you post (Settings -> Advanced, sent by the app), else the longest
local function duration()
  local d = ns.Data() or {}
  local mine = ns.db.appSettings
  local h = (mine and mine.post_hours and (mine.ts or 0) > (d.generated or 0)) and mine.post_hours or (d.settings or {}).post_hours
  for i, x in ipairs(hours()) do if x == h then return i end end
  return 3
end
local function lengthText(dur)
  local game = _G["AUCTION_DURATION_" .. (({ "ONE", "TWO", "THREE" })[dur] or "")]
  return type(game) == "string" and game or (hours()[dur] .. " hours")
end

-- the price a post goes up at: gear in whole silver (the auction house can refuse copper on gear),
-- rounded down so it stays under the listing it undercuts; commodities to the copper, unless the
-- game says it takes no copper at all
local function postPrice(price, k)
  if type(price) ~= "number" then return price end
  price = math.floor(price)
  local ah = C_AuctionHouse
  local copper = not ah.SupportsCopperValues or ns.Plain(ah.SupportsCopperValues()) ~= false
  if k == "commodity" and copper then return price end
  return math.max(100, price - price % 100)
end

-- how many one Post click puts up: commodities all you have, anything else one at a time
local function postQty(loc, n, k)
  if k ~= "commodity" then return 1 end
  local ok, avail = false, nil
  if C_AuctionHouse.GetAvailablePostCount then ok, avail = pcall(C_AuctionHouse.GetAvailablePostCount, loc) end
  return math.min(n, ok and type(avail) == "number" and avail > 0 and avail or n)
end

local function deposit(k, loc, id, dur, qty)
  local ah, ok, v = C_AuctionHouse, false, nil
  if k == "commodity" and ah.CalculateCommodityDeposit then ok, v = pcall(ah.CalculateCommodityDeposit, id, dur, qty)
  elseif k == "item" and ah.CalculateItemDeposit then ok, v = pcall(ah.CalculateItemDeposit, loc, dur, qty) end
  return ok and type(v) == "number" and v or nil
end

-- the stack a Post button would put up, found (and its item location made) when the button is
-- painted, never in the click: {loc, bag, slot, n, k, qty, valid}, or nil when none is in your bags
local function postStack(id)
  local bag, slot, n = bagStack(id)
  local old = stacks[id]
  if not bag or not ItemLocation then
    stacks[id] = nil
    return nil, n
  end
  local s = { bag = bag, slot = slot, n = n }
  -- (the same slot keeps its location)
  s.loc = (old and old.bag == bag and old.slot == slot and old.loc) or ItemLocation:CreateFromBagAndSlot(bag, slot)
  s.k = postKind(s.loc, id)
  s.qty = postQty(s.loc, n, s.k)
  s.valid = true
  if C_AuctionHouse.IsSellItemValid then
    local ok, v = pcall(C_AuctionHouse.IsSellItemValid, s.loc, false)
    if ok and ns.Plain(v) == false then s.valid = false end
  end
  stacks[id] = s
  return s, n
end

local function away(t)
  return t.house == "blackwater" and "At an auction house (Blackwater)." or "At an auction house."
end

-- a Buy button now: its label, whether it can be clicked, its hover
local function buyLook(t)
  local name, need = ns.ItemName(t.item), wanted(t)
  local each = string.format("%s, %s or less each.", name, ns.Money(t.max))
  local label = "Buy " .. need .. (t.named and (" " .. name) or "")
  if need <= 0 then return "Bought", false, { "Bought", name .. ": you have what the plan buys." } end
  if not atAH() then return label, false, { label, each, away(t) } end
  if t.house and t.house ~= ns.House() then
    return label, false, { label, each, t.house == "blackwater" and "At Blackwater." or ("At the " .. ns.HouseName(t.house) .. ".") }
  end
  if pend and pend.kind == "buy" and pend.item == t.item then
    if pend.state == "quote" then
      local l = string.format("Confirm: %d for %s", pend.qty, ns.Money(pend.total))
      return l, true, { l, string.format("%s at %s each: the auction house's price now.", name, ns.Money(pend.unit)), "Click: buy them." }
    end
    local l = pend.state == "start" and "Checking price..." or "Buying..."
    return l, false, { l, each }
  end
  if pend then return label, false, { label, each, "Waiting for the auction house." } end
  if asked[t.item] and GetTime() - asked[t.item] < WAIT then return "Searching...", false, { "Searching...", each } end
  local k = kindOf[t.item]
  if k == "commodity" then
    local units, cost = commodityOffer(t, need)
    if units > 0 then
      local l = "Buy " .. units .. (t.named and (" " .. name) or "")
      return l, true, { l, string.format("%d %s listed at or under %s each: about %s.", units, name, ns.Money(t.max), ns.Money(cost)),
                        "Click: the exact price, to confirm." }
    end
  elseif k == "item" then
    local best = itemOffer(t)
    if best then
      local l = string.format("Buy %d for %s", best.quantity or 1, ns.Money(best.buyoutAmount))
      return l, true, { l, string.format("%s: the cheapest listed at or under %s each.", name, ns.Money(t.max)), "Click: buy it." }
    end
  end
  if k then return label, true, { label, string.format("None listed at or under %s.", ns.Money(t.max)), "Click: search again." } end
  return label, true, { label, each, "Click: look up the listings." }
end

-- a Post button now
local function postLook(t)
  local name = ns.ItemName(t.item)
  local s = postStack(t.item)
  local k = s and s.k
  local qty = s and s.qty or 0
  local price = postPrice(t.price, k)
  local label = string.format("Post %d at %s", qty > 0 and qty or t.qty or 0, ns.Money(price))
  local each = string.format("%s at %s each.", name, ns.Money(price))
  if not atAH() then return label, false, { label, each, "At an auction house." } end
  if pend and pend.kind == "post" and pend.item == t.item then
    if pend.state == "warn" then return "Confirm post", true, { "Confirm post", each, "The auction house asks to confirm this one." } end
    return "Posting...", false, { "Posting...", each }
  end
  if pend then return label, false, { label, each, "Waiting for the auction house." } end
  if qty <= 0 then return "Post", false, { "Post", name .. ": none in your bags." } end
  if not k then return label, false, { label, each, "The game hasn't loaded this item yet." } end
  if not s.valid then return label, false, { label, each, "The auction house won't take this item." } end
  local dur = duration()
  local dep = deposit(k, s.loc, t.item, dur, qty)
  return label, true, { label, string.format("%d %s at %s each, for %s.", qty, name, ns.Money(price), lengthText(dur)),
                        dep and ("Deposit: " .. ns.Money(dep) .. " (kept if it doesn't sell).") or "Deposit: the auction house's usual.",
                        "Click: post it." }
end

local function showTip(b)
  local tip = b.tradeTip
  if not tip then return end
  GameTooltip:SetOwner(b, "ANCHOR_BOTTOM")
  GameTooltip:SetText(tip[1], 1, 0.82, 0, 1, true)
  for i = 2, #tip do GameTooltip:AddLine(tip[i], 1, 1, 1, true) end
  GameTooltip:Show()
end

local function paint(b, e)
  if not ns.FeatureOn("ahTrade") then
    b:Hide()
    if e.relayout then e.relayout() end
    return
  end
  local label, on, tip = (e.trade.kind == "post" and postLook or buyLook)(e.trade)
  b.tradeTip = tip
  local changed = b:GetText() ~= label
  if changed then b:SetLabel(label) end
  b:SetEnabled(on and true or false)
  if changed and e.relayout then e.relayout() end
  if GameTooltip.IsOwned and GameTooltip:IsOwned(b) then showTip(b) end
end

repaintTrades = function()
  for b, e in pairs(bound) do if b:IsShown() then paint(b, e) end end
end
ns.RepaintTrades = repaintTrades

-- not taken, refused or gone quiet: forget it (a price nobody confirmed is cancelled) and say why
local function stop(p, msg)
  if pend ~= p then return end
  if p.kind == "buy" and (p.state == "start" or p.state == "quote") and C_AuctionHouse.CancelCommoditiesPurchase then
    pcall(C_AuctionHouse.CancelCommoditiesPurchase)
  end
  pend = nil
  if msg then say(msg) end
  repaintTrades()
end

-- the answer is in: fresh listings and rows
local function done(p, msg)
  if pend ~= p then return end
  pend = nil
  if msg then say(msg) end
  if p.kind == "buy" then lookUp(p.item) end
  ns.UpdateAHPanel()
  repaintTrades()
end

local function timeout(p, secs, msg)
  local state, at = p.state, p.at
  C_Timer.After(secs, function()
    if pend == p and p.state == state and p.at == at and GetTime() - at >= secs - 0.05 then
      if state == "start" or state == "quote" then stop(p, msg) else done(p, msg) end
    end
  end)
end

-- Blizzard's window shows its own popup for our post's warning or error too; it hears the event
-- after we do, so the popup is hidden on the next frame
local function hidePopup(which)
  if C_Timer and StaticPopup_Hide then
    C_Timer.After(0, function() pcall(StaticPopup_Hide, which) end)
  end
end

-- the auction house asks to confirm a post of ours: Confirm post (not clicked in time, it says so and
-- Post is back). Blizzard's popup for it is hidden: its Accept confirms whatever its Sell tab last tried.
local function warned(p)
  if pend ~= p or p.state ~= "posting" then return end
  p.state, p.at = "warn", GetTime()
  hidePopup("AUCTION_HOUSE_POST_WARNING")
  timeout(p, WAIT * 2, "Confirm post timed out: nothing posted.")
  repaintTrades()
end

local function quoteLeft(p)
  local left = C_AuctionHouse.GetQuoteDurationRemaining and C_AuctionHouse.GetQuoteDurationRemaining()
  if type(left) == "number" then return left end
  return QUOTE - (GetTime() - p.at)
end

local function confirmBuy(p)
  if quoteLeft(p) <= 0 then return stop(p, "The price ran out: nothing bought.") end
  if GetMoney() < p.total then
    return stop(p, string.format("Not enough gold: %d %s cost %s. Nothing bought.", p.qty, ns.ItemName(p.item), ns.Money(p.total)))
  end
  if not ready() then return say("The auction house is busy: nothing bought yet.") end
  p.state, p.at = "buying", GetTime()
  C_AuctionHouse.ConfirmCommoditiesPurchase(p.item, p.qty)
  timeout(p, WAIT * 2, "No answer from the auction house yet.")
  repaintTrades()
end

local function confirmPost(p)
  local ah = C_AuctionHouse
  local f = (p.k == "commodity" and ah.ConfirmPostCommodity) or (p.k == "item" and ah.ConfirmPostItem) or nil
  if not f then return done(p, "Not posted.") end
  if not ready() then return say("The auction house is busy: nothing posted yet.") end
  p.state, p.at = "posting", GetTime()
  if p.k == "commodity" then f(p.loc, p.dur, p.qty, p.price) else f(p.loc, p.dur, p.qty, nil, p.price) end
  timeout(p, WAIT * 2, nil)
  repaintTrades()
end

local function buyClick(t)
  local name, need = ns.ItemName(t.item), wanted(t)
  if pend then
    if pend.kind == "buy" and pend.item == t.item and pend.state == "quote" then confirmBuy(pend) end
    return  -- anything else: still waiting for the auction house
  end
  if need <= 0 or (t.house and t.house ~= ns.House()) then return end
  if not ready() then return say("The auction house is busy: nothing bought.") end
  local k = kindOf[t.item]
  if k == "commodity" then
    local units, cost = commodityOffer(t, need)
    if units <= 0 then lookUp(t.item) return repaintTrades() end
    if GetMoney() < cost then
      return say(string.format("Not enough gold: %d %s cost about %s. Nothing bought.", units, name, ns.Money(cost)))
    end
    -- cost: what the listings Buy counted on come to (the price that comes back may not be more)
    pend = { kind = "buy", item = t.item, qty = units, max = t.max, cost = cost, state = "start", at = GetTime() }
    C_AuctionHouse.StartCommoditiesPurchase(t.item, units)
    timeout(pend, WAIT, "No price from the auction house: nothing bought.")
  elseif k == "item" then
    local best = itemOffer(t)
    if not best then lookUp(t.item) return repaintTrades() end
    if GetMoney() < best.buyoutAmount then
      return say(string.format("Not enough gold: %s costs %s. Nothing bought.", name, ns.Money(best.buyoutAmount)))
    end
    tried[best.auctionID] = true
    pend = { kind = "buy", item = t.item, qty = best.quantity or 1, total = best.buyoutAmount, auction = best.auctionID,
             state = "buying", at = GetTime() }
    C_AuctionHouse.PlaceBid(best.auctionID, best.buyoutAmount)
    timeout(pend, WAIT * 2, "No answer from the auction house yet.")
  else
    lookUp(t.item)
  end
  repaintTrades()
end

local function postClick(t)
  local name = ns.ItemName(t.item)
  if pend then
    if pend.kind == "post" and pend.item == t.item and pend.state == "warn" then confirmPost(pend) end
    return
  end
  if not ready() then return say("The auction house is busy: nothing posted.") end
  -- the stack the button found when it was painted (no new item location in this click)
  local s = stacks[t.item]
  if not s or not s.loc or s.qty <= 0 then return say(name .. ": none in your bags.") end
  local info = C_Container.GetContainerItemInfo(s.bag, s.slot)
  if not info or info.itemID ~= t.item or info.isLocked then
    say(name .. " moved in your bags: nothing posted.")
    return repaintTrades()
  end
  if not s.k or not s.valid or not t.price or t.price < 1 then return end
  local p = { kind = "post", item = t.item, k = s.k, loc = s.loc, dur = duration(), qty = s.qty,
              price = postPrice(t.price, s.k), state = "posting", at = GetTime() }
  pend = p
  local needs
  if s.k == "commodity" then
    needs = C_AuctionHouse.PostCommodity(p.loc, p.dur, p.qty, p.price)
  else
    needs = C_AuctionHouse.PostItem(p.loc, p.dur, p.qty, nil, p.price)
  end
  -- the auction house wants a confirmation (the warning event may come too, or instead); a post to
  -- confirm has its own time (warned)
  if ns.Plain(needs) == true then warned(p) end
  if p.state == "posting" then timeout(p, WAIT * 2, nil) end
  repaintTrades()
end

-- every buy and post starts here, from a click on the button
local function click(t)
  if not ns.FeatureOn("ahTrade") or not atAH() or not C_AuctionHouse then return end
  if t.kind == "post" then postClick(t) else buyClick(t) end
end

-- a details button for a trade (UI.lua); no trade: the button is an ordinary one again.
-- relayout: called when the label changes (its width does too)
function ns.BindTrade(b, t, relayout)
  if not t then
    if bound[b] then
      bound[b], b.trade, b.tradeTip = nil, nil, nil
      b:SetEnabled(true)
      b:SetScript("OnEnter", nil)
      b:SetScript("OnLeave", nil)
    end
    return
  end
  bound[b] = { trade = t, relayout = relayout }
  b.trade = t
  if b.SetMotionScriptsWhileDisabled then b:SetMotionScriptsWhileDisabled(true) end  -- (its hover says why)
  b:SetScript("OnClick", function() click(t) end)
  b:SetScript("OnEnter", showTip)
  b:SetScript("OnLeave", function() GameTooltip:Hide() end)
  paint(b, bound[b])
end

-- a task's next buy (the Plan's and Deals' details): the first step still to buy, at this auction
-- house's when it has one
local function taskTrade(task)
  local q = task.id and ns.db.quests[task.id]
  local here = atAH() and ns.House() or nil
  local buys, pick = 0, nil
  for i, st in ipairs((q and q.task.steps) or task.steps or {}) do
    if st["do"] == "buy" and st.item and st.max then
      buys = buys + 1
      local t = { kind = "buy", item = st.item, qty = st.qty or 1, max = st.max, house = st.house,
                  quest = q and task.id or nil, step = q and i or nil }
      if wanted(t) > 0 and (not pick or (here and pick.house ~= here and t.house == here)) then pick = t end
    end
  end
  if pick then pick.named = buys > 1 end
  return pick
end

-- the trade a row's details offer: its own (the panel's rows), or a task's next buy (tasks: the
-- Plan's and Deals' details)
function ns.TradeFor(it, tasks)
  if not ns.FeatureOn("ahTrade") or not C_AuctionHouse then return nil end
  if it.trade then return it.trade end
  if tasks and type(it.share) == "table" and it.share.steps then return taskTrade(it.share) end
end

-- the auction house closed: a price nobody confirmed is cancelled
function ns.TradesClosed()
  if pend and pend.kind == "buy" and (pend.state == "start" or pend.state == "quote") then stop(pend, nil) end
  pend, asked, tried = nil, {}, {}
  repaintTrades()
end

ns.On("COMMODITY_SEARCH_RESULTS_UPDATED", function(id)
  if not id then return end
  kindOf[id], asked[id] = "commodity", nil
  repaintTrades()
end)
ns.On("ITEM_SEARCH_RESULTS_UPDATED", function(itemKey)
  local id = itemKey and itemKey.itemID
  if not id then return end
  kindOf[id], keyOf[id], asked[id] = "item", itemKey, nil
  if not pend then tried = {} end
  repaintTrades()
end)
ns.On("AUCTION_HOUSE_THROTTLED_SYSTEM_READY", function() repaintTrades() end)

-- a price refused because the listings changed: cancelled, said, and the listings looked up again
local function refused(p, msg)
  stop(p, msg)
  lookUp(p.item)
  repaintTrades()
end

-- the price for Buy: over the limit, more than your gold or no price at all is refused and cancelled
ns.On("COMMODITY_PRICE_UPDATED", function(unit, total)
  local p = pend
  if not p or p.kind ~= "buy" or (p.state ~= "start" and p.state ~= "quote") then return end
  local name = ns.ItemName(p.item)
  if type(unit) ~= "number" or type(total) ~= "number" then return stop(p, "No price from the auction house: nothing bought.") end
  if unit > p.max or total > p.max * p.qty then
    return refused(p, string.format("%s costs %s each now, over your %s: nothing bought.", name, ns.Money(unit), ns.Money(p.max)))
  end
  -- more than the listings Buy counted on (cheaper ones were bought first): some of these would cost
  -- more than your limit, which an average under it can hide
  if p.cost and total > p.cost then
    return refused(p, string.format("%d %s cost %s now, more than the %s listed: nothing bought.", p.qty, name, ns.Money(total), ns.Money(p.cost)))
  end
  if GetMoney() < total then
    return stop(p, string.format("Not enough gold: %d %s cost %s. Nothing bought.", p.qty, name, ns.Money(total)))
  end
  p.state, p.unit, p.total, p.at = "quote", unit, total, GetTime()
  -- a price nobody confirms runs out: cancelled, nothing bought
  local at, left = p.at, quoteLeft(p)
  C_Timer.After(math.max(1, left), function()
    if pend == p and p.state == "quote" and p.at == at and quoteLeft(p) <= 0 then stop(p, "The price ran out: nothing bought.") end
  end)
  repaintTrades()
end)
ns.On("COMMODITY_PRICE_UNAVAILABLE", function()
  local p = pend
  if p and p.kind == "buy" and (p.state == "start" or p.state == "quote") then stop(p, "No price from the auction house: nothing bought.") end
end)
ns.On("AUCTION_HOUSE_POST_WARNING", function()
  if pend and pend.kind == "post" then warned(pend) end
end)

-- the answers (Live.lua saves your buys for the app from COMMODITY_PURCHASED and ITEM_PURCHASED,
-- and repaints these buttons when it does: Buy counts them)
ns.On("WGF_READY", function()
  ns.On("COMMODITY_PURCHASE_SUCCEEDED", function()
    local p = pend
    if p and p.kind == "buy" and p.state == "buying" and not p.auction then
      done(p, string.format("Bought %d %s for %s.", p.qty, ns.ItemName(p.item), ns.Money(p.total)))
    end
  end)
  ns.On("COMMODITY_PURCHASE_FAILED", function()
    local p = pend
    if p and p.kind == "buy" and p.state == "buying" and not p.auction then done(p, "The auction house said no: nothing bought.") end
  end)
  ns.On("AUCTION_HOUSE_PURCHASE_COMPLETED", function(auctionID)
    local p = pend
    if p and p.auction and (auctionID == nil or auctionID == p.auction) then
      done(p, string.format("Bought %s for %s.", ns.ItemName(p.item), ns.Money(p.total)))
    end
  end)
  ns.On("AUCTION_HOUSE_AUCTION_CREATED", function()
    local p = pend
    if p and p.kind == "post" then done(p, string.format("Posted %d %s at %s each.", p.qty, ns.ItemName(p.item), ns.Money(p.price))) end
  end)
  ns.On("AUCTION_HOUSE_POST_ERROR", function()
    local p = pend
    if not (p and p.kind == "post") then return end
    -- the error follows our post: we say it, so Blizzard's popup for it is hidden
    if p.state == "posting" then hidePopup("AUCTION_HOUSE_POST_ERROR") end
    done(p, "Not posted.")
  end)
  ns.On("AUCTION_HOUSE_SHOW_ERROR", function()
    local p = pend
    if p and (p.state == "buying" or p.state == "posting") then
      done(p, p.kind == "post" and "Not posted." or "The auction house said no: nothing bought.")
    end
  end)
end)

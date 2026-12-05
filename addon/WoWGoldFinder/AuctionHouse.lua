-- WoW Gold Finder: a panel next to the auction house.
--   Buy   - your plan's shopping list and accepted quests (click: search for it)
--   Sell  - what in your bags is worth posting, at what price (or vendoring instead)
--   Deals - while you browse, listings under your plan's price limit (or well under market)
-- Buying and posting stay your own clicks on Blizzard's buttons (the game requires that).
local ADDON, ns = ...
if not CreateFrame then return end

local panel, view = nil, "buy"
local deals = {}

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
  if not ns.FeatureOn("ahBuy") then return { { left = "The shopping list is off (Settings -> Advanced)." } } end
  local seen = {}
  for _, q in pairs(ns.db.quests or {}) do
    for i, st in ipairs(q.task.steps or {}) do
      if st["do"] == "buy" and st.house == house and st.item and not (q.done and q.done[i]) then
        seen[st.item] = true
        local _, prog = ns.StepProgress(q, i, ns.Count)
        -- where the row comes from (H10): a quest you accepted, or the app's plan
        local live = liveText(st.item, house)
        rows[#rows + 1] = { icon = "buy", left = ns.ItemName(st.item), right = ns.Money(st.max),
                            sub = string.format("at most %s each  -  your quest: %s bought", ns.Money(st.max), prog or "0") .. (live and ("  -  " .. live) or ""),
                            tip = ns.TipFooter({ ns.ItemName(st.item), string.format("Buy %d for %s or less each.", st.qty or 0, ns.Money(st.max)),
                                    "For your quest: " .. (q.task.title or "") }, { click = "search for it", item = true }),
                            color = { 1, 0.82, 0 }, item = st.item, onClick = function() search(st.item) end }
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
      rows[#rows + 1] = { icon = "buy", left = ns.ItemName(s.item), right = ns.Money(s.max),
                          sub = string.format("at most %s each  -  app plan (return on gold): buy %d", ns.Money(s.max), s.qty) .. (live and ("  -  " .. live) or ""),
                          tip = ns.TipFooter(tip, { click = "search for it", item = true }),
                          item = s.item, onClick = function() search(s.item) end }
    end
  end
  if #rows == 0 then
    rows[1] = { left = "Nothing to buy here.", sub = bw and "Your plan buys at your faction's auction house." or "Start a quest from /wgf to fill this list." }
  end
  return rows
end

local function sellRows()
  if not ns.FeatureOn("ahSell") then return { { left = "Sell suggestions are off (Settings -> Advanced)." } } end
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
          left = string.format("%s x%d", ns.ItemName(id), n),
          right = better and ns.Money(ah) or ns.Money(vendor),
          badge = not better and ns.Badge("kind", "vendor it") or nil,
          sub = better and string.format("post each at %s  -  about %s after the cut%s%s", ns.Money(ah), ns.Money(value),
            p and p.spd and p.spd > 0 and string.format(", ~%.0f sell a day", p.spd) or "",
            p and not p.proven and " (asking price, unproven)" or "")
            or string.format("a vendor pays more than the auction house nets (%s)", ns.Money(net)),
          tip = ns.TipFooter({ ns.ItemName(id) .. " x" .. n,
                  better and string.format("Post at %s each; about %s for all after the auction house cut.", ns.Money(ah), ns.Money(value))
                    or string.format("A vendor pays %s each, more than the auction house would net you.", ns.Money(vendor)),
                  p and (p.proven and "Price backed by real sales." or ns.Tone("caution", "Price is what sellers ask: nobody may buy at it.")) or "" },
                  { click = "search for it (and see the competition)", item = true }),
          value = value, onClick = function() search(id) end,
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
  if #rows == 0 then rows[1] = { left = "Search for something.", sub = "Listings under your plan's price, or 20%+ under market value, show up here." } end
  return rows
end

local VIEW_CAPTION = {
  buy = "Your shopping list. Click an item to search for it.",
  sell = "What's worth selling from your bags. Click to search.",
  deals = "Cheap listings found while you search (yours to buy).",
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
    panel.list:Set({ { left = "No data from the app yet.", sub = "In the app: Setup -> In-game addon -> Install / Update, then /reload." } })
    return
  end
  local rows = view == "buy" and buyRows() or view == "sell" and sellRows() or dealRows()
  panel.views:Update()
  panel.caption:SetText(VIEW_CAPTION[view])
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
    { "Buying and posting stay your own clicks." })
  panel.body.hint = panel.hint
  panel.hint:ClearAllPoints()
  panel.hint:SetPoint("BOTTOMLEFT", 12, 8)
  panel.hint:SetPoint("BOTTOMRIGHT", -12, 8)
end

local function onOpen()
  build()
  if panel then ns.CloseDetails(panel.body) end
  deals = {}
  ns.UpdateAHPanel()
end

ns.On("AUCTION_HOUSE_SHOW", onOpen)
ns.On("PLAYER_INTERACTION_MANAGER_FRAME_SHOW", function(kind)
  if Enum and Enum.PlayerInteractionType and kind == Enum.PlayerInteractionType.Auctioneer then
    if C_Timer then C_Timer.After(0, onOpen) else onOpen() end
  end
end)
ns.On("AUCTION_HOUSE_CLOSED", function() if panel then panel:Hide() end end)
ns.On("WGF_BAGS", function() if panel and panel:IsShown() then ns.UpdateAHPanel() end end)

-- the price you'd pay at most for an item: your plan/quest limit, else 80% of market value
local function limitFor(id)
  for _, q in pairs(ns.db.quests or {}) do
    for _, st in ipairs(q.task.steps or {}) do
      if st["do"] == "buy" and st.item == id and st.max then return st.max, "quest" end
    end
  end
  for _, s in ipairs((ns.Data() or {}).shopping or {}) do
    if s.item == id then return s.max, "plan" end
  end
  local p = ns.Price(id, atBlackwater())
  if p and (p.sale or p.mv) then return math.floor((p.sale or p.mv) * 0.8), "market" end
  return nil
end

local function recordDeal(id, units, cheapest, limit, why)
  if units <= 0 or not ns.FeatureOn("ahDeals") then deals[id] = nil return end
  deals[id] = {
    left = string.format("%s: %d under %s", ns.ItemName(id), units, ns.Money(limit)),
    right = ns.Money(cheapest),
    sub = "cheapest " .. ns.Money(cheapest) .. "  -  " .. (why == "market" and "20%+ under market value" or ("within your " .. why .. "'s limit")),
    saving = units * (limit - cheapest), color = { 0.4, 1, 0.4 },
    tip = ns.TipFooter({ ns.ItemName(id), string.format("%d listed at or under %s (cheapest %s).", units, ns.Money(limit), ns.Money(cheapest)),
            why == "market" and "That's 20%+ under market value." or ("Within your " .. why .. "'s price limit."),
            "Buy with Blizzard's Buy button." }, { click = "search for it again", item = true }),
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

-- WoW Gold Finder: every deal the app finds, by kind (the app's Flips, Vendor, Cross-AH and
-- Forever tabs): flips, vendor flips, carrying between auction houses, disenchanting, Waylaid
-- Crates and Craftsman's Writs. Deals start as quests; at an auction house they're checked live.
local ADDON, ns = ...
if not CreateFrame then return end

local MAX_ROWS = 60  -- deals a page

local VIEWS = {
  { value = "flips", label = "Flips", tip = "Buy below the usual price and relist on the same auction house." },
  { value = "cross", label = "Cross-AH", tip = "Buy on one auction house (yours or Blackwater) and sell on the other." },
  { value = "vendor", label = "Sell to vendor", tip = "Buy on the auction house for less than a merchant pays, then sell to the merchant." },
  { value = "vendorbuy", label = "Buy from vendor", tip ="Buy everyday goods from an NPC vendor and post them where buyers pay more (proven sales only)." },
  { value = "disenchant", label = "Disenchant", tip = "Buy gear, disenchant it, sell the materials (needs Enchanting)." },
  { value = "crates", label = "Crates", tip = "The cheapest Merchant's Favor: what each Waylaid Crate costs to fill, per Favor point." },
  { value = "writs", label = "Writs", tip = "Craftsman's Writs on your auction house: what they cost and what they pay." },
}
local HOUSE_NAME = setmetatable({}, { __index = function(_, k) return ns.HouseName(k) end })

local function deals(view)
  local d = ns.Data() or {}
  return (d.deals or {})[view] or {}
end

-- the chance a deal's cheap listings are still there, from how fast listings this cheap vanish
-- (half-life) and how old the app's snapshot is (nil: no idea)
function ns.StillListed(t, now)
  local snap = (ns.Data() or {}).snapshot
  if not t.gone or not snap or snap == 0 then return nil end
  return math.exp(-t.gone * math.max(0, (now or time()) - snap) / 3600)
end

local SOURCE_TEXT = { sales = "what buyers paid", history = "the usual price (history)", listings = "asking prices (no sales seen)" }

-- the app's extra numbers for a deal, for its tooltip
local function dealLines(t, view)
  local out = {}
  local nums = {}
  local r = ns.Return(t)
  if r then nums[#nums + 1] = string.format("return %d%%", math.floor(r * 100 + 0.5)) end
  if t.rpd then nums[#nums + 1] = string.format("%.1f%% a day", t.rpd * 100) end
  if t.days then nums[#nums + 1] = "sells in ~" .. ns.Hours(t.days * 24) end
  if #nums > 0 then out[#out + 1] = table.concat(nums, "  -  ") end
  if t.src then
    out[#out + 1] = "Priced from " .. (SOURCE_TEXT[t.src] or t.src)
      .. ((t.seen or 0) > 0 and string.format(" (%d sale%s seen)", t.seen, t.seen == 1 and "" or "s")
        or (t.exph and string.format(" (0 sales in %dh)", math.floor(t.exph + 0.5)) or ""))
      .. (t.paid and ("; buyers paid " .. ns.Money(t.paid) .. " on average") or "")
  end
  if t.share and t.share >= 0.3 then
    out[#out + 1] = ns.Tone("caution", string.format("Buys %d%% of everything listed: you'd become the market.", math.floor(t.share * 100 + 0.5)))
  end
  local p = ns.StillListed(t)
  if p then
    local half = math.log(2) / t.gone
    out[#out + 1] = string.format("%sListings this cheap: half are gone within about %s; %d%% chance it's still there.|r",
      p < 0.5 and "|cffff9933" or "|cffaaaaaa", half < 1 and (math.max(1, math.floor(half * 60 + 0.5)) .. " min") or ns.Hours(half),
      math.floor(p * 100 + 0.5))
  end
  if view == "disenchant" and t.out then
    out[#out + 1] = string.format("Item level %s%s. Disenchants into (on average):", t.ilvl or "?", t.cls and (", " .. t.cls) or "")
    for _, o in ipairs(t.out) do
      out[#out + 1] = string.format("  %d%%: %s x %s at %s", math.floor((o[2] or 0) * 100 + 0.5), tostring(o[3] or 1), ns.ItemName(o[1]), ns.Money(o[4] or 0))
    end
  end
  return out
end

local function build(page)
  -- row 1: which kind of deal (no caption); row 2: auction house, unproven, sort; Find on the right
  page.view = ns.Choice(page, nil, VIEWS, function() return ns.db.settings.dealView or "flips" end,
    function(v) ns.db.settings.dealView = v ns.RefreshOpen() end)
  page.where = ns.Choice(page, "Auction house:", {
    { value = "all", label = "Both", tip = "Deals on your faction's auction house and on Blackwater." },
    { value = "home", label = ns.FactionAH(), tip = "Only your faction's auction house." },
    { value = "blackwater", label = "Blackwater", tip = "Only the Blackwater auction house (Booty Bay neighbourhood, everyone trades there)." },
  }, function() return ns.db.settings.dealWhere or "all" end,
     function(v) ns.db.settings.dealWhere = v ns.RefreshOpen() end)
  page.show = ns.ToggleButton(page, "Include unproven", function() return ns.db.settings.unproven end,
    function(v) ns.db.settings.unproven = v and true or false ns.RefreshOpen() end,
    "Also deals priced from what sellers ask. Riskier: nobody may buy at that price.")
  page.sort = ns.Cycle(page, "Sort:", {
    { value = "profit", label = "Profit" },
    { value = "hour", label = "Per hour" },
    { value = "cost", label = "Cheapest" },
    { value = "soon", label = "Sells soonest" },
    { value = "roi", label = "Return" },
    { value = "rpd", label = "Return per day" },
  }, function() return ns.db.settings.dealSort or "profit" end,
     function(v) ns.db.settings.dealSort = v ns.RefreshOpen() end)
  page.sort.tipTitle = "Sort the deals"
  page.search = ns.SearchBox(page, "Find:", 110, function(text) ns.db.settings.dealQuery = text ns.RefreshOpen() end)
  -- the Deals tab's own minimums: the app sends deals under them too, so both ways show at once
  page.minProfit = ns.TabSetting(page, "deals_min_profit")
  page.minRoi = ns.TabSetting(page, "deals_min_roi")
  page.toolbar = ns.Toolbar(page, 0)
  page.toolbar:Add(page.view)
  page.toolbar:Add(page.where, { newLine = true })
  page.toolbar:Add(page.show)
  page.toolbar:Add(page.sort)
  page.toolbar:Add(page.search, { right = true })
  page.toolbar:Add(page.minProfit)
  page.toolbar:Add(page.minRoi)
  page.detail = ns.Wrap(ns.Text(page, "GameFontHighlightSmall"))
  page.detailHover = ns.HoverTip(page.detail, function()
    local t = page.detail:GetText()
    if not t or t == "" then return nil end
    local out = { "About this list", t }
    for _, l in ipairs(page.detailMore or {}) do out[#out + 1] = l end
    return out
  end)
  page.list = ns.List(page, 38)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.pager = ns.Pager(page, page.list, "deals", MAX_ROWS)
  page.hint = ns.Hint(page, "Click a deal for details. Shift-click: post to party.",
    { "Start a deal as a quest from its details.", "At an auction house, Scan checks the deals live." })
  function page:Layout(w)
    ns.Stack(self, self.toolbar:Layout(w), { self.detail }, self.list)
  end
end

local function dealSub(t, view)
  local sub = {}
  local buy = t.buy or (t.steps and t.steps[1] and t.steps[1].max)
  if view == "vendor" then
    sub[#sub + 1] = string.format("buy %d at %s or less, a merchant pays %s", t.units or 0, ns.Money((t.vendor or 1) - 1), ns.Money(t.vendor or 0))
  elseif view == "disenchant" then
    sub[#sub + 1] = string.format("buy %d at %s or less, materials worth ~%s each", t.units or 0, ns.Money(buy or 0), ns.Money(t.de or 0))
  else
    sub[#sub + 1] = string.format("buy %d at %s or less, sell at %s", t.units or 0, ns.Money(buy or 0), ns.Money(t.sell or 0))
  end
  if t.house then sub[#sub + 1] = view == "cross" and (HOUSE_NAME[t.house] .. " -> " .. (t.house == "home" and "Blackwater" or ns.FactionAH()))
    or HOUSE_NAME[t.house] end
  if t.spd then sub[#sub + 1] = string.format("%g sold/day", t.spd) end
  local r = ns.Return(t)
  if r then sub[#sub + 1] = string.format("%d%% return", math.floor(r * 100 + 0.5)) end
  if view ~= "vendor" and view ~= "disenchant" then
    sub[#sub + 1] = (t.sell_h and t.sell_h <= 0) and "sells instantly" or ("sells within " .. ns.Hours(t.sell_h))
  end
  return table.concat(sub, "  -  ")
end

-- is a deal under the Deals tab's minimum profit or return? Judged on expected profit, as the app
-- does (the app sends deals under them too, after the others, so a lower minimum shows more at once)
function ns.DealUnder(t)
  return ns.UnderMinimums("deals", t)
end

-- "1g / 15% minimums" (the ones that are set)
local function minimumsText()
  local m = ns.Minimums("deals")
  local parts = {}
  if m.gold > 0 then parts[#parts + 1] = ns.Money(m.gold) end
  if m.roi > 0 then parts[#parts + 1] = ns.PctText(m.roi) end
  return table.concat(parts, " / ") .. (#parts > 1 and " minimums" or " minimum")
end
local function clearMinimums() ns.SetAppSetting("deals_min_profit", 0) ns.SetAppSetting("deals_min_roi", 0) end

-- the empty list's words and fix: what left every deal out (Find, the minimums, unproven, the house)
local function emptyFor(q, under, hiddenUnproven, elsewhere)
  if q ~= "" then
    return { tone = "neutral", title = string.format("No deals match \"%s\".", q),
             fix = { "Clear Find", function() ns.db.settings.dealQuery = "" end } }
  elseif under > 0 then
    return { tone = "caution", title = string.format("%d deal%s under your %s.", under, under == 1 and "" or "s", minimumsText()),
             fix = { "Minimums: none", clearMinimums } }
  elseif hiddenUnproven > 0 then
    return { tone = "neutral", title = string.format("%d unproven deal%s hidden.", hiddenUnproven, hiddenUnproven == 1 and "" or "s"),
             fix = { "Include unproven", function() ns.db.settings.unproven = true end } }
  elseif elsewhere > 0 then
    return { tone = "neutral", title = string.format("%d deal%s on the other auction house.", elsewhere, elsewhere == 1 and "" or "s"),
             fix = { "Auction house: Both", function() ns.db.settings.dealWhere = "all" end } }
  end
  return { tone = "neutral", title = "No deals in this snapshot." }
end

local function taskRows(page, view)
  -- (disenchanting is always on your faction's house: the house choice is hidden there)
  local where = view == "disenchant" and "all" or (ns.db.settings.dealWhere or "all")
  local house = ns.House and ns.House() or "home"
  local list, gone, live, under, hiddenUnproven, elsewhere = {}, 0, 0, 0, 0, 0
  local q = (ns.db.settings.dealQuery or ""):lower()
  for _, t in ipairs(deals(view)) do
    local name = (t.name or (t.item and ns.ItemName(t.item)) or t.title or ""):lower()
    local found = q == "" or name:find(q, 1, true)
    local proven = ns.db.settings.unproven or t.verified
    local here = where == "all" or t.house == where
    local shown = proven and here and found
    if found and here and not proven and not ns.DealUnder(t) then hiddenUnproven = hiddenUnproven + 1 end
    if found and proven and not here and not ns.DealUnder(t) then elsewhere = elsewhere + 1 end
    if shown and ns.DealUnder(t) then
      under = under + 1
    elseif shown then
      local now = t
      if ns.ApplyLive then now = ns.ApplyLive(t, house) end
      if now then
        list[#list + 1] = now
        if now.live then live = live + 1 end
      else
        gone = gone + 1
      end
    end
  end
  local by = ns.db.settings.dealSort or "profit"
  if by == "roi" or by == "rpd" then
    local function v(t) if by == "roi" then return ns.Return(t) or 0 end return t.rpd or 0 end
    table.sort(list, function(a, b)
      if v(a) ~= v(b) then return v(a) > v(b) end
      return ns.Expected(a) > ns.Expected(b)
    end)
  else
    table.sort(list, ns.TaskSorter(by))
  end
  local total = 0
  for i = 1, math.min(5, #list) do total = total + ns.Expected(list[i]) end
  local parts = {}
  parts[#parts + 1] = #list > 0 and string.format("%d deal%s, the top 5 make about |cff40ff40+%s|r", #list, #list == 1 and "" or "s", ns.Money(total))
    or "No deals here right now"
  if under > 0 then parts[#parts + 1] = ns.Tone(#list == 0 and "caution" or "neutral", string.format("%d under your minimums", under)) end
  if live > 0 then parts[#parts + 1] = ns.Tone("pos", string.format("%d checked live", live)) end
  if gone > 0 then parts[#parts + 1] = ns.Tone("neg", string.format("%d gone (checked live)", gone)) end
  if view == "disenchant" and not (ns.Data().deals or {}).enchanter then parts[#parts + 1] = ns.Badge("warn", "needs Enchanting") end
  page.detail:SetText(table.concat(parts, ".  ") .. ".")
  local rows = {}
  -- a page of them (back to the first when the section, house, search, sort or a filter changes)
  local first, last = page.pager:Slice(#list, table.concat({ view, where, ns.db.settings.dealQuery or "", by,
    tostring(ns.db.settings.unproven), tostring(ns.AppSetting("deals_min_profit")), tostring(ns.AppSetting("deals_min_roi")) }, "|"))
  for i = first, last do
    local t = list[i]
    local active = ns.db.quests[t.id]
    local tip = ns.TaskTip and ns.TaskTip(t, {}, active) or { t.title or "?" }
    local extra = dealLines(t, view)
    if #extra > 0 then
      local actions, footerAt = tip.actions, tip.footerAt
      tip = { unpack(tip) }
      table.insert(tip, 2, " ")
      for k = #extra, 1, -1 do table.insert(tip, 2, extra[k]) end
      tip.actions, tip.footerAt = actions, footerAt and (footerAt + #extra + 1)
    end
    local still = not t.live and ns.StillListed(t)
    rows[#rows + 1] = {
      icon = view == "disenchant" and "disenchant" or view == "vendor" and "vendor" or "post",
      left = t.name or (t.item and ns.ItemName(t.item)) or t.title or "?",
      right = ns.TaskNumber(t, ns.db.settings.dealSort or "profit"),
      badge = active and ns.Badge("active") or (not t.verified and ns.Badge("unproven"))
        or (still and still < 0.5 and ns.Badge("likely-gone"))
        or (t.share and t.share >= 0.3 and ns.Badge("warn", "big share"))
        or (t.partial and ns.Badge("kind", "fewer left")) or (t.live and ns.Badge("live")) or nil,
      sub = dealSub(t, view),
      color = active and { 0.6, 0.9, 0.6 } or nil,
      tip = tip, chartItem = t.item, share = t,
      onClick = function()
        if IsShiftKeyDown() and ns.ShareQuest and ns.FeatureOn("shareSend") then ns.ShareQuest(t) elseif not active then ns.Accept(t) end
      end,
    }
  end
  local empty = emptyFor(ns.db.settings.dealQuery or "", under, hiddenUnproven, elsewhere)
  if view == "disenchant" and not (ns.Data().deals or {}).enchanter and #(deals(view)) == 0 then
    empty = { tone = "neutral", title = "Disenchanting needs Enchanting." }
  end
  return rows, empty
end

-- copper per Favor point (can be fractional, or below zero when the turn-in pays more than it costs)
local function perFavor(x)
  if not x then return "?" end
  if x <= 0 then return "|cff40ff40free|r" end
  return ns.Money(math.floor(x + 0.5))
end

-- clicking a crate or writ: search the auction house for it, or say why it can't (as Market does)
local function searchAH(item)
  if ns.AtAH and ns.AtAH() and ns.SearchAH then ns.SearchAH(item) else ns.Print("Open an auction house to search for it.") end
end

local function crateRows(page)
  local d = ns.Data().deals or {}
  local list = {}
  for _, c in ipairs(d.crates or {}) do if c.per then list[#list + 1] = c end end
  table.sort(list, function(a, b) return (a.per or 1e12) < (b.per or 1e12) end)
  page.detail:SetText("Cheapest Merchant's Favor first: what filling each crate costs (crate + contents - the silver it pays), per Favor point.")
  local rows = {}
  for _, c in ipairs(list) do
    local b = c.best or {}
    local tip = { c.name or "?",
      string.format("Turn in: +%d Merchant's Favor and %s.", c.favor or 0, ns.Money(c.silver or 0)),
      string.format("Per Favor point: %s (buying the crate)%s.", perFavor(c.per),
        c.per_own and string.format(", %s if you already have the crate", perFavor(c.per_own)) or ""),
      string.format("Crate on the auction house: %s (%d listed).", c.crate and ns.Money(c.crate) or "none listed", c.listed or 0) }
    if c.kind then
      tip[#tip + 1] = c.kind == "crafted" and "Crafted goods: double Favor." or ("Kind: " .. c.kind .. ".")
    end
    if b.item then
      tip[#tip + 1] = string.format("Cheapest contents: %d x %s for %s (%s).", b.qty or 0, ns.ItemName(b.item), ns.Money(b.cost or 0), b.src or "?")
    end
    if c.bundles and #c.bundles > 1 then
      tip[#tip + 1] = "Any of these fills it:"
      for _, o in ipairs(c.bundles) do
        tip[#tip + 1] = string.format("  %d x %s: %s", o[2] or 0, ns.ItemName(o[1]),
          (o[3] or 0) > 0 and (ns.Money(o[3] * (o[2] or 0)) .. "  |cffaaaaaa(" .. (o[4] or "") .. ")|r") or "|cffaaaaaanot listed|r")
      end
    end
    ns.TipFooter(tip, { click = "search for the crate (at an auction house)" })
    rows[#rows + 1] = {
      icon = "buy",
      left = c.name or "?",
      right = perFavor(c.per) .. "/Favor",
      badge = c.tier,
      sub = string.format("+%d Favor  -  fill with %d x %s  -  crate %s", c.favor or 0, b.qty or 0,
        b.item and ns.ItemName(b.item) or "?", c.crate and ns.Money(c.crate) or "not listed"),
      tip = tip,
      onClick = function() searchAH(c.item) end,
    }
  end
  if #(d.favor_buys or {}) > 0 then
    local tip = { "What Merchant's Favor buys" }
    for _, f in ipairs(d.favor_buys) do tip[#tip + 1] = string.format("%s: %s Favor", f.what, f.favor) end
    rows[#rows + 1] = { header = "What Merchant's Favor buys (hover)", tip = tip }
  end
  return rows, { tone = "neutral", title = "No Waylaid Crates priced in this snapshot." }
end

local function writRows(page)
  local d = ns.Data().deals or {}
  local rewards = d.writ_rewards or {}
  page.detail:SetText("Craftsman's Writs: what completing one costs (writ + the item it asks for) against what it pays.")
  local rows = {}
  for _, w in ipairs(d.writs or {}) do
    local pouch = (rewards.pouch_estimate or {})[w.tier or ""]
    local rep = (rewards.reputation or {})[w.tier or ""]
    local total = w.total or w.price or 0
    local tip = { w.name or "?", string.format("Writ on the auction house: %s (%d listed).", ns.Money(w.price or 0), w.listed or 0) }
    tip[#tip + 1] = w.target and ("Asks for: " .. ns.ItemName(w.target) .. ".") or "Asks for: a random order of its tier."
    if w.item_cost then tip[#tip + 1] = string.format("The item it asks for: %s (%s).", ns.Money(w.item_cost), w.src or "?") end
    tip[#tip + 1] = string.format("Total to complete: %s.", ns.Money(total))
    if pouch then tip[#tip + 1] = string.format("Pays: a pouch worth about %s%s.", ns.Money(pouch), rep and string.format(" and %d reputation", rep) or "") end
    ns.TipFooter(tip, { click = "search for it (at an auction house)" })
    local net = pouch and (pouch - total) or nil
    rows[#rows + 1] = {
      icon = "buy",
      left = w.name or "?",
      right = net and ((net >= 0 and "|cff40ff40+" or "|cffff6060") .. ns.Money(math.abs(net)) .. "|r") or ns.Money(total),
      badge = w.tier,
      sub = string.format("%scosts %s to complete%s  -  %d listed", w.target and ("asks for " .. ns.ItemName(w.target) .. "  -  ") or "",
        ns.Money(total), pouch and (", pays ~" .. ns.Money(pouch)) or "", w.listed or 0),
      tip = tip,
      onClick = function() searchAH(w.item) end,
    }
  end
  return rows, { tone = "neutral", title = "No Craftsman's Writs listed." }
end

-- buy from an NPC vendor, post on the auction house where buyers pay more
local function vendorBuyRows(page)
  local d = ns.Data().deals or {}
  local where = ns.db.settings.dealWhere or "all"
  local q = (ns.db.settings.dealQuery or ""):lower()
  page.detail:SetText("Everyday vendor goods that buyers pay more for.")
  page.detailMore = { "Sold by 3+ vendors without a limit; no herbs, recipes or goods sold a few at a time.", "About two days of demand each." }
  local rows, under, elsewhere = {}, 0, 0
  for _, r in ipairs(d.vendor_buy or {}) do
    local name = r.name or ns.ItemName(r.item)
    local found, here = q == "" or name:lower():find(q, 1, true), where == "all" or r.house == where
    local low = ns.DealUnder(r)
    if found and here and low then under = under + 1 end
    if found and not here and not low then elsewhere = elsewhere + 1 end
    if here and found and not low then
      local at = r.at and r.at[1]
      local tip = { name, string.format("Buy %d from a vendor at %s each (%s in all), post at %s on %s.", r.units or 0, ns.Money(r.vendor),
        ns.Money(r.cost or 0), ns.Money(r.sell), HOUSE_NAME[r.house] or r.house),
        string.format("About %g sold a day%s.", r.spd or 0, r.days and (", sells in ~" .. ns.Hours(r.days * 24)) or ""),
        string.format("|cff40ff40Expected profit: %s|r%s", ns.SignedMoney(ns.Expected(r), true), ns.IfAllSells(r)) }
      if r.st and r.st < 0.95 then
        tip[#tip + 1] = ns.Tone("neutral", string.format("About %d%% likely sells within 2 days (listings ahead of yours, bursty sales).", math.floor(r.st * 100 + 0.5)))
      end
      tip[#tip + 1] = string.format("Sold by %d vendor%s, for example:", r.n or #(r.at or {}), (r.n or 0) == 1 and "" or "s")
      for _, v in ipairs(r.at or {}) do tip[#tip + 1] = string.format("  %s (%s)", v[1], v[2] ~= "" and v[2] or "?") end
      ns.TipFooter(tip, { click = "pin the first vendor on your map" })
      rows[#rows + 1] = {
        icon = "vendor",
        left = name, right = ns.TaskNumber(r, "profit"), badge = ns.Badge("kind", HOUSE_NAME[r.house]),
        sub = string.format("vendor %s -> sells %s  -  %d units  -  %s%s", ns.Money(r.vendor), ns.Money(r.sell), r.units or 0,
          at and at[1] or "?", at and at[2] ~= "" and (", " .. at[2]) or ""),
        tip = tip, chartItem = r.item,
        onClick = function()
          if at and ns.PinPlace and ns.PinPlace(at[3], at[4], at[5], at[1]) then
            ns.Say("chatPins", string.format("Map pin on %s in %s: buy %d %s at %s each.", at[1], at[2], r.units or 0, name, ns.Money(r.vendor)))
          end
        end,
      }
    end
  end
  if under > 0 then page.detail:SetText(page.detail:GetText() .. "  " .. ns.Tone(#rows == 0 and "caution" or "neutral", string.format("%d under your minimums.", under))) end
  return rows, emptyFor(ns.db.settings.dealQuery or "", under, 0, elsewhere)
end

local function refresh(page)
  page.view:Update()
  page.where:Update()
  page.show:Update()
  page.sort:Update()
  local view = ns.db.settings.dealView or "flips"
  local taskView = view == "flips" or view == "vendor" or view == "cross" or view == "disenchant"
  -- each control shows where it filters: the house everywhere but Disenchant (always your
  -- faction's) and Crates and Writs (one list each); the minimums where deals have a profit
  local listed = taskView or view == "vendorbuy"
  page.where:SetShown(listed and view ~= "disenchant")
  page.show:SetShown(taskView)
  page.sort:SetShown(taskView)
  page.search:SetShown(listed)
  page.search.label:SetShown(listed)
  page.minProfit:SetShown(listed)
  page.minRoi:SetShown(listed)
  page.minProfit:Update()
  page.minRoi:Update()
  page.detailMore = nil
  page:Layout(ns.PageWidth(page))
  if (page.search:GetText() or "") ~= (ns.db.settings.dealQuery or "") then page.search:SetText(ns.db.settings.dealQuery or "") end
  if not ns.HasData() or not ns.Data().deals then
    page.detail:SetText("")
    page.pager:Slice(0)
    page.list:Set({}, { title = "No deals from the app.", body = "Every deal it finds shows here." })
    return
  end
  local rows, empty
  if not taskView then page.pager:Slice(0) end
  if taskView then
    rows, empty = taskRows(page, view)
  elseif view == "crates" then
    rows, empty = crateRows(page)
  elseif view == "vendorbuy" then
    rows, empty = vendorBuyRows(page)
  else
    rows, empty = writRows(page)
  end
  page.list:Set(rows, empty)
end

ns.AddTab("deals", "Deals", build, refresh, 1.2)

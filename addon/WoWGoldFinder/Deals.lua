-- WoW Gold Finder: every deal the app finds, by kind (the app's Flips, Vendor, Cross-AH and
-- Forever tabs): flips, vendor flips, carrying between auction houses, disenchanting, Waylaid
-- Crates and Craftsman's Writs. Deals start as quests; at an auction house they're checked live.
local ADDON, ns = ...
if not CreateFrame then return end

local VIEWS = {
  { value = "flips", label = "Flips", tip = "Buy below the usual price and relist on the same auction house." },
  { value = "vendor", label = "Vendor", tip = "Buy on the auction house for less than a merchant pays, then sell to the merchant." },
  { value = "cross", label = "Cross-AH", tip = "Buy on one auction house (yours or Blackwater) and sell on the other." },
  { value = "disenchant", label = "Disench.", tip = "Buy gear, disenchant it, sell the materials (needs Enchanting)." },
  { value = "crates", label = "Crates", tip = "The cheapest Merchant's Favor: what each Waylaid Crate costs to fill, per Favor point." },
  { value = "writs", label = "Writs", tip = "Craftsman's Writs on your auction house: what they cost and what they pay." },
}
local HOUSE_NAME = { home = "your faction AH", blackwater = "Blackwater" }

local function deals(view)
  local d = ns.Data() or {}
  return (d.deals or {})[view] or {}
end

local function build(page)
  page.view = ns.Choice(page, "Show:", VIEWS, function() return ns.db.settings.dealView or "flips" end,
    function(v) ns.db.settings.dealView = v ns.RefreshOpen() end, 80)
  page.view:SetPoint("TOPLEFT", 2, -2)
  page.where = ns.Choice(page, "Where:", {
    { value = "all", label = "Both AHs", tip = "Deals on your faction's auction house and on Blackwater." },
    { value = "home", label = "My faction", tip = "Only your faction's auction house." },
    { value = "blackwater", label = "Blackwater", tip = "Only the Blackwater auction house (Booty Bay neighbourhood, everyone trades there)." },
  }, function() return ns.db.settings.dealWhere or "all" end,
     function(v) ns.db.settings.dealWhere = v ns.RefreshOpen() end, 80)
  page.where:SetPoint("TOPLEFT", 2, -28)
  page.show = ns.Choice(page, "Prices:", {
    { value = false, label = "Proven only", tip = "Only deals backed by real sales on that auction house." },
    { value = true, label = "+ unproven", tip = "Also deals priced from what sellers ask. Riskier: nobody may buy at that price." },
  }, function() return ns.db.settings.unproven and true or false end,
     function(v) ns.db.settings.unproven = v ns.RefreshOpen() end, 88)
  page.show:SetPoint("TOPLEFT", page.where, "TOPRIGHT", 18, 0)
  page.sort = ns.Choice(page, "Sort by:", {
    { value = "profit", label = "Profit", tip = "Biggest expected profit first." },
    { value = "hour", label = "Per hour", tip = "Most profit for the time it takes first." },
    { value = "cost", label = "Cheapest", tip = "Least gold needed first." },
    { value = "soon", label = "Sells soonest", tip = "Gold back in your bags soonest first." },
  }, function() return ns.db.settings.dealSort or "profit" end,
     function(v) ns.db.settings.dealSort = v ns.RefreshOpen() end, 100)
  page.sort:SetPoint("TOPLEFT", 2, -54)
  page.detail = ns.OneLine(ns.Text(page, "GameFontHighlightSmall"))
  page.detail:SetPoint("TOPLEFT", 2, -82)
  page.detail:SetPoint("TOPRIGHT", -2, -82)
  page.list = ns.List(page, 38)
  page.list:SetPoint("TOPLEFT", 0, -98)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.hint = ns.Hint(page, "Click a deal to start it as a quest. Shift-click: post it to party chat. At an auction house, Refresh checks them live.")
end

local function dealSub(t, view)
  local sub = {}
  local buy = t.buy or (t.steps and t.steps[1] and t.steps[1].max)
  if view == "vendor" then
    sub[#sub + 1] = string.format("buy %d under %s, a merchant pays %s", t.units or 0, ns.Money((t.vendor or 1) - 1), ns.Money(t.vendor or 0))
  elseif view == "disenchant" then
    sub[#sub + 1] = string.format("buy %d at %s or less, materials worth ~%s each", t.units or 0, ns.Money(buy or 0), ns.Money(t.de or 0))
  else
    sub[#sub + 1] = string.format("buy %d at %s or less, sell at %s", t.units or 0, ns.Money(buy or 0), ns.Money(t.sell or 0))
  end
  if t.house then sub[#sub + 1] = view == "cross" and (HOUSE_NAME[t.house] .. " -> " .. (t.house == "home" and "Blackwater" or "your faction AH"))
    or HOUSE_NAME[t.house] end
  if t.spd then sub[#sub + 1] = string.format("%g sold/day", t.spd) end
  if view ~= "vendor" and view ~= "disenchant" then
    sub[#sub + 1] = (t.sell_h and t.sell_h <= 0) and "sells instantly" or ("sells within " .. ns.Hours(t.sell_h))
  end
  return table.concat(sub, "  -  ")
end

local function taskRows(page, view)
  local where = ns.db.settings.dealWhere or "all"
  local house = ns.House and ns.House() or "home"
  local list, gone, live = {}, 0, 0
  for _, t in ipairs(deals(view)) do
    if (ns.db.settings.unproven or t.verified) and (where == "all" or t.house == where) then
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
  table.sort(list, ns.TaskSorter(ns.db.settings.dealSort or "profit"))
  local total = 0
  for i = 1, math.min(5, #list) do total = total + ns.Expected(list[i]) end
  local parts = {}
  parts[#parts + 1] = #list > 0 and string.format("%d deal%s, the top 5 make about |cff40ff40+%s|r", #list, #list == 1 and "" or "s", ns.Money(total))
    or "No deals here right now"
  if live > 0 then parts[#parts + 1] = string.format("|cff40ff40%d checked live|r", live) end
  if gone > 0 then parts[#parts + 1] = string.format("|cffff6060%d gone (checked live)|r", gone) end
  if view == "disenchant" and not (ns.Data().deals or {}).enchanter then parts[#parts + 1] = "|cffff9933needs Enchanting|r" end
  page.detail:SetText(table.concat(parts, ".  ") .. ".")
  local rows = {}
  for i = 1, math.min(60, #list) do
    local t = list[i]
    local active = ns.db.quests[t.id]
    rows[#rows + 1] = {
      left = t.name or (t.item and ns.ItemName(t.item)) or t.title or "?",
      right = "|cff40ff40+" .. ns.Money(ns.Expected(t)) .. "|r",
      badge = active and "|cff40ff40on it|r" or (not t.verified and "|cffff9933unproven|r")
        or (t.partial and "|cffffd700fewer left|r") or (t.live and "|cff40ff40live|r") or nil,
      sub = dealSub(t, view),
      color = active and { 0.6, 0.9, 0.6 } or nil,
      tip = ns.TaskTip and ns.TaskTip(t, {}, active) or { t.title or "?" },
      onClick = function()
        if IsShiftKeyDown() and ns.ShareQuest then ns.ShareQuest(t) elseif not active then ns.Accept(t) end
      end,
    }
  end
  local empty = ns.db.settings.unproven and "Nothing here right now. Check back after the next auction snapshot."
    or "No proven deals here right now. Try \"+ unproven\", or check back after the next auction snapshot."
  return rows, empty
end

-- copper per Favor point (can be fractional, or below zero when the turn-in pays more than it costs)
local function perFavor(x)
  if not x then return "?" end
  if x <= 0 then return "|cff40ff40free|r" end
  return ns.Money(math.floor(x + 0.5))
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
    if b.item then
      tip[#tip + 1] = string.format("Cheapest contents: %d x %s for %s (%s).", b.qty or 0, ns.ItemName(b.item), ns.Money(b.cost or 0), b.src or "?")
    end
    tip[#tip + 1] = "|cffaaaaaaClick (at an auction house): search for the crate.|r"
    rows[#rows + 1] = {
      left = c.name or "?",
      right = perFavor(c.per) .. "/Favor",
      badge = c.tier,
      sub = string.format("+%d Favor  -  fill with %d x %s  -  crate %s", c.favor or 0, b.qty or 0,
        b.item and ns.ItemName(b.item) or "?", c.crate and ns.Money(c.crate) or "not listed"),
      tip = tip,
      onClick = function() if ns.AtAH and ns.AtAH() and ns.SearchAH then ns.SearchAH(c.item) end end,
    }
  end
  if #(d.favor_buys or {}) > 0 then
    local tip = { "What Merchant's Favor buys" }
    for _, f in ipairs(d.favor_buys) do tip[#tip + 1] = string.format("%s: %s Favor", f.what, f.favor) end
    rows[#rows + 1] = { left = "|cffffd700What Favor buys|r", sub = "hover for the list", tip = tip }
  end
  return rows, "No Waylaid Crate prices yet."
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
    if w.item_cost then tip[#tip + 1] = string.format("The item it asks for: %s (%s).", ns.Money(w.item_cost), w.src or "?") end
    tip[#tip + 1] = string.format("Total to complete: %s.", ns.Money(total))
    if pouch then tip[#tip + 1] = string.format("Pays: a pouch worth about %s%s.", ns.Money(pouch), rep and string.format(" and %d reputation", rep) or "") end
    tip[#tip + 1] = "|cffaaaaaaClick (at an auction house): search for it.|r"
    local net = pouch and (pouch - total) or nil
    rows[#rows + 1] = {
      left = w.name or "?",
      right = net and ((net >= 0 and "|cff40ff40+" or "|cffff6060") .. ns.Money(math.abs(net)) .. "|r") or ns.Money(total),
      badge = w.tier,
      sub = string.format("costs %s to complete%s  -  %d listed", ns.Money(total), pouch and (", pays ~" .. ns.Money(pouch)) or "", w.listed or 0),
      tip = tip,
      onClick = function() if ns.AtAH and ns.AtAH() and ns.SearchAH then ns.SearchAH(w.item) end end,
    }
  end
  return rows, "No Craftsman's Writs listed right now."
end

local function refresh(page)
  page.view:Update()
  page.where:Update()
  page.show:Update()
  page.sort:Update()
  local view = ns.db.settings.dealView or "flips"
  local taskView = view == "flips" or view == "vendor" or view == "cross" or view == "disenchant"
  page.where:SetShown(view == "flips" or view == "vendor")
  page.show:SetShown(taskView)
  page.sort:SetShown(taskView)
  if not ns.HasData() or not ns.Data().deals then
    page.detail:SetText("No deals from the app yet: in the app, Setup -> In-game addon -> Update, then type /reload.")
    page.list:Set({}, "Once the app has sent its data, every deal it finds appears here.")
    return
  end
  local rows, empty
  if taskView then
    rows, empty = taskRows(page, view)
  elseif view == "crates" then
    rows, empty = crateRows(page)
  else
    rows, empty = writRows(page)
  end
  page.list:Set(rows, empty)
end

ns.AddTab("deals", "Deals", build, refresh, 1.2)

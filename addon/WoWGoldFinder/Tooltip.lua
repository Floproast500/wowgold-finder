-- WoW Gold Finder: prices in item tooltips.
local ADDON, ns = ...
if not CreateFrame then return end

-- each group of lines has its own switch (Settings -> Advanced -> Tooltip lines)
local LINE_SWITCHES = { "tipBuyers", "tipMarket", "tipSold", "tipLive", "tipVendor", "tipBlackwater", "tipCraft", "tipPlan", "tipBox" }
local function addLines(tt, id)
  if not ns.db or not ns.db.settings.tooltip or not ns.HasData() or not id then return end
  local on = ns.FeatureOn
  local out = {}
  local function line(_, left, right, r, g, b) out[#out + 1] = { left, right, r, g, b } end
  local function text(t, r, g, b, wrap) out[#out + 1] = { t, nil, r, g, b, wrap } end
  local tt0 = tt
  tt = { AddLine = function(_, t, r, g, b, wrap) text(t, r, g, b, wrap) end }
  local d = ns.Data()
  local p = ns.Price(id)
  local craft = ns.CraftFor and ns.CraftFor(id, true)  -- its Crafting row, the tab's filters and minimums
  -- what your plan (the Plan tab's, ranked your way) buys of it
  local shop
  local plan = on("tipPlan") and ns.CurrentPlan and ns.CurrentPlan()
  for _, s in ipairs(plan and plan.shopping or {}) do if s.item == id then shop = s end end
  local box = d.containers and d.containers[id]
  -- every item gets a Gold Finder line: its prices, else when an auction house last listed it, else
  -- that it isn't sold there
  if p then
    -- the one sell price (the app's: what buyers pay, following the trend over a day, under the
    -- competition), as Where to sell, Deals, Crafting and Gathering have it
    if p.sale and on("tipBuyers") then
      line(tt, p.proven and "Sells for" or "Sells for (unproven)", ns.Money(p.sale), p.proven and 0.4 or 1, 1, p.proven and 0.4 or 1)
    end
    if on("tipMarket") then
      if p.mv and p.mv ~= p.sale then line(tt, "Market value", ns.Money(p.mv)) end
      if p.min then line(tt, "Cheapest listed", ns.Money(p.min)) end
    end
    if p.spd and p.spd > 0 and on("tipSold") then line(tt, "Sells per day", string.format("%.0f%s", p.spd, p.proven and " (proven)" or "")) end
  elseif on("tipMarket") and ns.LastListed then
    local e = ns.ChartEntry and ns.ChartEntry(ns.ChartKey(id))
    local last, value, house
    for _, h in ipairs({ "home", "blackwater", "other" }) do
      local ts, v = ns.LastListed(id, e, h)
      if ts and (not last or ts > last) then last, value, house = ts, v, h end
    end
    if last then
      line(tt, "Last seen", string.format("%s on %s (%s)", value and ns.Money(value) or "?",
        date(last % 86400 == 0 and "!%d %b" or "%d %b", last), ns.HouseName(house)), 0.7, 0.7, 0.7)
    else
      text("Not sold on the AH", 0.7, 0.7, 0.7)
    end
  end
  local live = on("tipLive") and ns.ScanFor and ns.ScanFor(id)
  if live then
    line(tt, "Live (scanned " .. ns.Minutes((time() - ns.scan.ts) / 60) .. " ago)",
      string.format("%s, %d listed", ns.Money(live.min), live.qty), 0.25, 1, 0.25)
  end
  local vendor = on("tipVendor") and ns.VendorPrice(id)
  if vendor and vendor > 0 then
    line(tt, "Vendor pays", ns.Money(vendor), 0.8, 0.8, 0.8)
  elseif vendor == 0 then
    line(tt, "Vendor pays", "won't buy it", 1, 0.4, 0.4)
  end
  local bw = on("tipBlackwater") and ns.Price(id, true)
  if bw and bw.nobody then
    line(tt, "At Blackwater", "nobody buys it", 1, 0.4, 0.4)  -- (as Where to sell says)
  elseif bw and (bw.sale or bw.mv) then
    line(tt, "At Blackwater", ns.Money(bw.sale or bw.mv), 0.7, 0.7, 0.7)
  end
  if craft and on("tipCraft") then
    -- a craft's materials and its expected profit per craft (D1), as its Crafting row shows them
    line(tt, "Craft (" .. (craft.recipe or "") .. ")", "costs " .. ns.Money(craft.per or 0) .. ", " .. ns.SignedMoney(ns.Each(craft), true), 0.4, 1, 0.4)
  end
  if shop and on("tipPlan") then
    line(tt, "Your plan", string.format("buy %d at <= %s", shop.qty, ns.Money(shop.max)), 1, 0.82, 0)
  end
  if box and on("tipBox") then
    -- a clam, trunk or lockbox: what's inside on average against what it sells for
    line(tt, box.v == "open" and "Open it" or "Sell it", string.format("inside about %s, sells for %s", ns.Money(box.inside or 0), ns.Money(box.sell or 0)),
      0.4, 1, 0.4)
    local top = {}
    for _, c in ipairs(box.top or {}) do
      top[#top + 1] = string.format("%s %s%%", ns.ItemName(c[1]), c[2] >= 100 and string.format("%.0f", c[2] / 100) or string.format("%.1f", c[2] / 100))
    end
    if #top > 0 then tt:AddLine("  " .. table.concat(top, ", "), 0.8, 0.8, 0.8, true) end
    tt:AddLine(string.format("  %s%s%s", box.src == "rec" and string.format("odds from %d openings in WoW: Forever", box.n or 0) or "odds from the 1.12 loot tables",
      (box.unk or 0) > 0 and string.format(", %d item%s with unknown odds", box.unk, box.unk == 1 and "" or "s") or "",
      box.lock == 1 and "; locked (key or Lockpicking)" or ""), 0.6, 0.6, 0.6, true)
  end
  -- (every line it would have is switched off: no heading either)
  if #out == 0 then
    for _, k in ipairs(LINE_SWITCHES) do if not on(k) then return end end
  end
  local age = ns.DataAgeHours()
  if ns.PricesOld() and on("tipAge") then tt:AddLine(string.format("prices %s old", ns.Hours(age)), 0.6, 0.6, 0.6) end
  if ns.ChartKey and (ns.db.settings.chartKey or "alt") ~= "off" and on("tipChart") then
    tt:AddLine(((ns.db.settings.chartKey == "ctrlalt") and "Ctrl-Alt-click" or "Alt-click") .. ": price chart", 0.5, 0.5, 0.5)
  end
  tt = tt0
  tt:AddLine(" ")
  tt:AddLine("WoW Gold Finder", 1, 0.82, 0)
  for _, l in ipairs(out) do
    if l[2] then tt:AddDoubleLine(l[1], l[2], 0.85, 0.75, 0.45, l[3] or 1, l[4] or 1, l[5] or 1)
    else tt:AddLine(l[1], l[3], l[4], l[5], l[6]) end
  end
  tt:Show()
end

ns.On("WGF_READY", function()
  if TooltipDataProcessor and Enum and Enum.TooltipDataType then
    TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Item, function(tt, data)
      if tt ~= GameTooltip and tt ~= ItemRefTooltip then return end
      local id = data and data.id
      if not id and tt.GetItem then
        local _, link = tt:GetItem()
        id = link and tonumber(link:match("item:(%d+)"))
      end
      addLines(tt, id)
    end)
  elseif GameTooltip and GameTooltip.HookScript then
    pcall(GameTooltip.HookScript, GameTooltip, "OnTooltipSetItem", function(tt)
      local _, link = tt:GetItem()
      addLines(tt, link and tonumber(link:match("item:(%d+)")))
    end)
  end
end)

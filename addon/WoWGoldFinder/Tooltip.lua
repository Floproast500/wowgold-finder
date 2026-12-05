-- WoW Gold Finder: prices in item tooltips.
local ADDON, ns = ...
if not CreateFrame then return end

local function line(tt, left, right, r, g, b)
  tt:AddDoubleLine(left, right, 0.85, 0.75, 0.45, r or 1, g or 1, b or 1)
end

local function addLines(tt, id)
  if not ns.db or not ns.db.settings.tooltip or not ns.HasData() or not id then return end
  local d = ns.Data()
  local p = ns.Price(id)
  local craft = d.crafts and d.crafts[id]
  local shop
  for _, s in ipairs(d.shopping or {}) do if s.item == id then shop = s end end
  local box = d.containers and d.containers[id]
  if not p and not craft and not shop and not box and not (ns.ScanFor and ns.ScanFor(id)) then return end
  tt:AddLine(" ")
  tt:AddLine("WoW Gold Finder", 1, 0.82, 0)
  if p then
    if p.sale then
      line(tt, p.proven and "Buyers pay" or "Asking price", ns.Money(p.sale), p.proven and 0.4 or 1, 1, p.proven and 0.4 or 1)
    end
    if p.mv and p.mv ~= p.sale then line(tt, "Market value", ns.Money(p.mv)) end
    if p.min then line(tt, "Cheapest listed", ns.Money(p.min)) end
    if p.spd and p.spd > 0 then line(tt, "Sells per day", string.format("%.0f%s", p.spd, p.proven and " (proven)" or "")) end
  end
  local live = ns.ScanFor and ns.ScanFor(id)
  if live then
    line(tt, "Live (scanned " .. ns.Minutes((time() - ns.scan.ts) / 60) .. " ago)",
      string.format("%s, %d listed", ns.Money(live.min), live.qty), 0.6, 0.9, 1)
  end
  local vendor = ns.VendorPrice(id)
  if vendor and vendor > 0 then
    line(tt, "Vendor pays", ns.Money(vendor), 0.8, 0.8, 0.8)
  elseif vendor == 0 and p then
    line(tt, "Vendor pays", "won't buy it", 1, 0.4, 0.4)
  end
  local bw = ns.Price(id, true)
  if bw and (bw.sale or bw.mv) then line(tt, "At Blackwater", ns.Money(bw.sale or bw.mv), 0.7, 0.7, 0.7) end
  if craft then
    line(tt, "Craft (" .. (craft.recipe or "") .. ")", "costs " .. ns.Money(craft.cost) .. ", +" .. ns.Money(craft.profit), 0.4, 1, 0.4)
  end
  if shop then
    line(tt, "Your plan", string.format("buy %d at <= %s", shop.qty, ns.Money(shop.max)), 1, 0.6, 0.2)
  end
  if box then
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
  local age = ns.DataAgeHours()
  if age and age > 3 then tt:AddLine(string.format("prices %s old - /reload after the app updates", ns.Hours(age)), 0.6, 0.6, 0.6) end
  if ns.ChartKey and (ns.db.settings.chartKey or "alt") ~= "off" then
    local charts = (d.charts or {}).items or {}
    tt:AddLine((charts[ns.ChartKey(id)] and "" or "(no price history) ") .. ((ns.db.settings.chartKey == "ctrlalt") and "Ctrl-Alt-click" or "Alt-click")
      .. ": price chart", 0.5, 0.5, 0.5)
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

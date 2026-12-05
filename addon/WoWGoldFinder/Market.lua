-- WoW Gold Finder: the market (the app's Market and Trends tabs): look up any item, see what's
-- moving, price signals, your watchlist and price alerts. Prices come from the app's hourly data;
-- after a full auction house scan, live prices win.
local ADDON, ns = ...
if not CreateFrame then return end

local MAX_ROWS = 60

local CHIPS = {
  { value = "signals", label = "Signals", tip = "Items with a buy or sell signal: dips, swings, breakouts (the app's Trends tab)." },
  { value = "gainers", label = "Gainers", tip = "Biggest price rises in the last 24 hours, among items that sold in that time." },
  { value = "losers", label = "Losers", tip = "Biggest price drops in the last 24 hours." },
  { value = "sellers", label = "Best sellers", tip = "Most units sold a day." },
  { value = "listed", label = "Most listed", tip = "The items with the most units on the auction house." },
  { value = "watch", label = "Watchlist", tip = "Items you starred (here or in the app)." },
  { value = "alerts", label = "Alerts", tip = "Your price alerts (set them in the app's Market tab) and whether they've triggered." },
}

local function market() return (ns.Data() or {}).market or {} end

-- the house the Market tab shows: your faction's or Blackwater
local function house() return ns.db.settings.marketHouse == "blackwater" and "blackwater" or "home" end
local function marketRows()
  local m = market()
  local rows = house() == "blackwater" and (m.bw_rows or {}) or (m.rows or {})
  if ns.db.settings.marketThin then return rows end
  local out = {}
  for _, r in ipairs(rows) do if not r.thin then out[#out + 1] = r end end
  return out
end

-- the app's names for the patterns (Trends tab), with what each means
ns.SIGNAL_TYPES = {
  { "dip", "Dip", "Far below its own 7-day median and not in a steady downtrend: buy, relist at what buyers paid." },
  { "spike", "Spike", "Far above its median: a good moment to sell; risky to buy." },
  { "uptrend", "Uptrend", "A steady rise over 3 days." },
  { "downtrend", "Downtrend", "A steady fall over 3 days: sell sooner, wait before buying." },
  { "breakout_up", "Breakout up", "Above its 3-day high: momentum, often overshoots." },
  { "breakout_down", "Breakdown", "Below its 3-day low: falling prices often keep falling." },
  { "oversold", "Oversold", "RSI 25 or less: fell hard fast, often bounces." },
  { "overbought", "Overbought", "RSI 75 or more: rose fast, often pulls back." },
  { "golden_cross", "Golden cross", "6-hour average crossed above the 24-hour one." },
  { "death_cross", "Death cross", "6-hour average crossed below the 24-hour one." },
  { "supply_flood", "Flooded", "Far more listed than usual: good to buy, bad to sell." },
  { "range", "Range", "Swings between a low and high band: buy near the low end." },
}

-- "Buy 12 for 3g, relist at ~5g -> +1g 80s" for dips and ranges
function ns.SignalOpportunity(sg)
  if sg.type == "dip" and sg.units then
    return string.format("Buy %d for %s, relist at ~%s -> +%s%s", sg.units, ns.Money(sg.cost), ns.Money(sg.target), ns.Money(sg.profit),
      sg.verified and "" or " (unproven)")
  elseif sg.type == "range" then
    if sg.units then
      return string.format("Buy %d for %s, sell near %s -> +%s%s", sg.units, ns.Money(sg.cost), ns.Money(sg.sell_near), ns.Money(sg.profit),
        sg.verified and "" or " (unproven)")
    elseif sg.buy_below then
      return string.format("Buy at or under %s, sell near %s", ns.Money(sg.buy_below), ns.Money(sg.sell_near))
    end
  end
  return nil
end

-- "worked 7 of 10 times, median move +4%" (the app scores each pattern a day later)
function ns.TrackText(kind)
  local r = (market().track or {})[kind]
  if not r or not r.n or r.n == 0 then return nil end
  local head = string.format("Track record here: worked %d of %d times (%d%%)", r.hits or 0, r.n,
    math.floor((r.hits or 0) / r.n * 100 + 0.5))
  if not r.median then return head .. "." end
  if r.tone == "buy" then  -- judged on what real buyers paid within a day, after the cut
    return head .. string.format(", typical best resale to a buyer within a day %+.1f%%.", r.median * 100)
  end
  return head .. string.format(", median move a day later %+.1f%%.", r.median * 100)
end

-- "cheapest around 06:00 (-1.2%), dearest around 20:00 (+1.5%)" for the whole auction house
-- holidays from the game's calendar (forever-db): "on now" or "from 15 Dec"
function ns.HolidayText(h, now)
  now = now or time()
  if h.start <= now then
    return h.name .. " on now" .. (h["end"] and (" until " .. date("%d %b", h["end"])) or "")
  end
  return h.name .. " from " .. date("%d %b", h.start) .. (h["end"] and string.format(" (%d days)", math.floor((h["end"] - h.start) / 86400 + 0.5)) or "")
end

-- the first holiday on now or starting within 14 days, for the Market tab's line
function ns.HolidaySoon(now)
  now = now or time()
  for _, h in ipairs((ns.Data() or {}).holidays or {}) do
    if (not h["end"] or h["end"] > now) and h.start < now + 14 * 86400 then return ns.HolidayText(h, now) end
  end
end

local function profileLines()
  local pr = market().profile
  if not pr or not pr.hours then return nil end
  local lo, hi, lov, hiv
  if ns.HourExtremes then lo, hi, lov, hiv = ns.HourExtremes(pr.hours) end
  if not lo then return nil end
  local lines = { "When is the auction house cheapest? (your local time)" }
  lines[#lines + 1] = pr.meaningful and string.format("Cheapest around %02d:00 (%+.1f%%), dearest around %02d:00 (%+.1f%%).", lo, lov / 10, hi, hiv / 10)
    or "No meaningful time-of-day pattern yet: the differences are within normal noise."
  for h = 1, 24 do
    local v = pr.hours[h]
    if v then lines[#lines + 1] = string.format("%02d:00  %+.1f%%", h - 1, v / 10) end
  end
  lines[#lines + 1] = string.format("Based on %d items that sell regularly.", pr.items or 0)
  return lines
end

-- your watchlist: the app's, plus stars changed here that the app hasn't picked up yet
function ns.Watched(key)
  local on = false
  for _, k in ipairs(market().watch or {}) do if k == key then on = true end end
  local since = (ns.Data() or {}).generated or 0
  for _, o in ipairs(ns.db.watchOps or {}) do
    if o.key == key and o.ts > since then on = o.on end
  end
  return on
end

function ns.ToggleWatch(key)
  ns.db.watchOps = ns.db.watchOps or {}
  local on = not ns.Watched(key)
  table.insert(ns.db.watchOps, { key = key, on = on, ts = time() })
  while #ns.db.watchOps > 200 do table.remove(ns.db.watchOps, 1) end
  ns.Print(on and (ns.ItemName(tonumber(key:match("^%d+"))) .. " added to your watchlist (the app gets it at your next /reload).")
    or (ns.ItemName(tonumber(key:match("^%d+"))) .. " removed from your watchlist."))
  ns.RefreshOpen()
end

-- what an item costs now at your faction's AH (or "blackwater"): live from the last full scan
-- there if there is one, else the app's data
function ns.PriceNow(id, house)
  local bw = house == "blackwater"
  local live = ns.ScanFor and ns.ScanFor(id, bw and "blackwater" or "home")
  local p = ns.Price(id, bw)
  return {
    min = live and live.min or (p and p.min), qty = live and live.qty or (p and p.qty), live = live and true or false,
    mv = live and live.mv or (p and p.mv), sale = p and p.sale, spd = p and p.spd, proven = p and p.proven,
  }
end

local function pct(x)
  if not x then return "" end
  local s = string.format("%+.0f%%", x * 100)
  return (x >= 0 and "|cff40ff40" or "|cffff6060") .. s .. "|r"
end

-- search by name over everything the app sent (names) plus what your game has cached
local function searchRows(q)
  q = q:lower()
  local d = ns.Data() or {}
  local out, seen = {}, {}
  local function add(id, name)
    if #out < MAX_ROWS and not seen[id] and name and name:lower():find(q, 1, true) then
      seen[id] = true
      out[#out + 1] = { item = id, key = tostring(id), name = name }
    end
  end
  for _, r in ipairs(marketRows()) do add(r.item, r.name) end
  for id, name in pairs(d.names or {}) do add(id, name) end
  for id in pairs(d.prices or {}) do
    if type(id) == "number" and #out < MAX_ROWS and not seen[id] then
      local name = C_Item and C_Item.GetItemNameByID and C_Item.GetItemNameByID(id)
      if name then add(id, name) end
    end
  end
  table.sort(out, function(a, b) return a.name < b.name end)
  return out
end

local function chipRows(chip)
  local rows = {}
  for _, r in ipairs(marketRows()) do rows[#rows + 1] = r end
  local keep, order
  if chip == "gainers" then
    keep, order = function(r) return (r.c24 or 0) > 0 and r.s24 == 1 end, function(a, b) return (a.c24 or 0) > (b.c24 or 0) end
  elseif chip == "losers" then
    keep, order = function(r) return (r.c24 or 0) < 0 end, function(a, b) return (a.c24 or 0) < (b.c24 or 0) end
  elseif chip == "sellers" then
    keep, order = function(r) return (r.spd or 0) > 0 end, function(a, b) return (a.spd or 0) > (b.spd or 0) end
  elseif chip == "watch" then
    keep, order = function(r) return ns.Watched(r.key) end, function(a, b) return a.name < b.name end
  elseif chip == "listed" then
    keep, order = function(r) return (r.qty or 0) > 0 end, function(a, b) return (a.qty or 0) > (b.qty or 0) end
  else
    local want = ns.db.settings.signalType or "all"
    keep = function(r)
      if not r.signals then return false end
      if want == "all" then return true end
      for _, sg in ipairs(r.signals) do if sg.type == want then return true end end
      return false
    end
    order = function(a, b) return (a.signals[1].strength or 0) > (b.signals[1].strength or 0) end
  end
  local out = {}
  for _, r in ipairs(rows) do if keep(r) then out[#out + 1] = r end end
  table.sort(out, order)
  if chip == "watch" then  -- starred here but not in the app's market data yet
    local have = {}
    for _, r in ipairs(out) do have[r.key] = true end
    for _, o in ipairs(ns.db.watchOps or {}) do
      if o.on and not have[o.key] and ns.Watched(o.key) then
        have[o.key] = true
        local id = tonumber(o.key:match("^%d+"))
        out[#out + 1] = { key = o.key, item = id, name = ns.ItemName(id) }
      end
    end
  end
  return out
end

-- Price alerts: the app's (it checks them every hour), plus ones you set or removed here that
-- the app hasn't picked up yet (it does at your next /reload).
local ALERT_TEXT = { below = "cheapest at or under %s", above = "market value at or over %s", supply_below = "%s or fewer listed",
                     buy_signal = "a buy signal" }
local HOUSE_TEXT = { home = "your faction AH", blackwater = "Blackwater" }

function ns.Alerts()
  local since = (ns.Data() or {}).generated or 0
  local out, gone = {}, {}
  for _, o in ipairs(ns.db.alertOps or {}) do
    if o.ts > since and o.op == "remove" then gone[o.id or (o.key .. o.kind .. o.house)] = true end
  end
  for _, a in ipairs(market().alerts or {}) do
    if not gone[a.id] and not gone[a.key .. a.kind .. a.house] then out[#out + 1] = a end
  end
  for _, o in ipairs(ns.db.alertOps or {}) do
    if o.ts > since and o.op == "add" and not gone[o.key .. o.kind .. o.house] then
      out[#out + 1] = { key = o.key, kind = o.kind, value = o.value, house = o.house, name = o.name, pending = true }
    end
  end
  return out
end

local function alertOp(o)
  ns.db.alertOps = ns.db.alertOps or {}
  o.ts = time()
  table.insert(ns.db.alertOps, o)
  while #ns.db.alertOps > 200 do table.remove(ns.db.alertOps, 1) end
end

function ns.AddAlert(key, name, kind, value, house)
  if not ALERT_TEXT[kind] then return false end
  alertOp({ op = "add", key = key, name = name, kind = kind, value = value or 0, house = house == "blackwater" and "blackwater" or "home" })
  ns.Print(string.format("Alert set: %s when %s at %s. The app checks it every hour from your next /reload.", name or key,
    string.format(ALERT_TEXT[kind], kind == "supply_below" and tostring(math.floor(value or 0)) or ns.Money(value or 0)),
    HOUSE_TEXT[house] or HOUSE_TEXT.home))
  ns.RefreshOpen()
  return true
end

function ns.RemoveAlert(a)
  alertOp({ op = "remove", id = a.id, key = a.key, kind = a.kind, house = a.house })
  ns.Print("Alert removed: " .. (a.name or a.key) .. ".")
  ns.RefreshOpen()
end

-- whether an alert is met now: hit (true/false, nil = only the app can tell), the value now,
-- and whether that's live (from a scan here)
function ns.AlertState(a)
  local id = tonumber((a.key or ""):match("^%d+"))
  local now = id and ns.PriceNow(id, a.house) or {}
  if a.kind == "below" then return now.min ~= nil and now.min <= a.value, now.min, now.live end
  if a.kind == "above" then return now.mv ~= nil and now.mv >= a.value, now.mv, now.live end
  if a.kind == "supply_below" then return now.qty ~= nil and now.qty <= a.value, now.qty, now.live end
  if a.kind == "buy_signal" then
    if a.house ~= "blackwater" then
      for _, r in ipairs(market().rows or {}) do
        if r.key == a.key then
          for _, sg in ipairs(r.signals or {}) do if sg.tone == "buy" then return true, nil, false end end
          return false, nil, false
        end
      end
    end
    if a.pending then return nil, nil, false end
    return a.hit and true or false, nil, false
  end
  return nil, nil, false
end

local function alertWant(a)
  if a.kind == "buy_signal" then return ALERT_TEXT.buy_signal end
  return string.format(ALERT_TEXT[a.kind] or "%s", a.kind == "supply_below" and tostring(math.floor(a.value)) or ns.Money(a.value))
end

-- alerts that went off (the app's inbox): newest first, unread ones lit
local function unreadEvents()
  local seen = ns.db.alertSeenTs or 0
  local out = {}
  for _, e in ipairs(market().events or {}) do
    if (e.seen or 0) == 0 and (e.ts or 0) > seen then out[#out + 1] = e end
  end
  return out
end
ns.UnreadAlerts = unreadEvents

local function alertRows()
  local rows = {}
  for _, a in ipairs(ns.Alerts()) do
    local hit, now, live = ns.AlertState(a)
    local id = tonumber((a.key or ""):match("^%d+"))
    local nowText = now and (a.kind == "supply_below" and (now .. " listed") or ns.Money(now)) or "-"
    rows[#rows + 1] = {
      left = a.name or ns.ItemName(id), item = id, key = a.key, alertRef = a,
      right = a.pending and "|cffaaaaaanew|r" or (hit and "|cff40ff40triggered|r" or (hit == false and "|cffaaaaaawaiting|r" or "|cffaaaaaa-|r")),
      sub = string.format("when %s  -  now %s%s  -  %s", alertWant(a), nowText, live and " (live)" or "", HOUSE_TEXT[a.house] or HOUSE_TEXT.home),
      tip = { a.name or ns.ItemName(id), "Alert when " .. alertWant(a) .. " at " .. (HOUSE_TEXT[a.house] or HOUSE_TEXT.home) .. ".",
        a.pending and "Set here: the app starts checking it after your next /reload." or "The app checks it after every new snapshot.",
        "Click: the item.  Right-click: remove this alert." },
      alert = true,
    }
  end
  return rows
end

local function eventRows()
  local rows = {}
  local unread = {}
  for _, e in ipairs(unreadEvents()) do unread[e.id] = true end
  for _, e in ipairs(market().events or {}) do
    local id = tonumber((e.key or ""):match("^%d+"))
    rows[#rows + 1] = {
      left = (unread[e.id] and "|cff40ff40" or "|cffaaaaaa") .. (e.text or "") .. "|r", item = id, key = e.key,
      right = ns.Ago and ns.Ago(e.ts) or "", sub = unread[e.id] and "new" or "read",
      tip = { "Alert went off", e.text or "", date("%d %b %H:%M", e.ts or 0) }, event = true,
    }
  end
  return rows
end

-- the detail view of one item
local function showDetail(page, r)
  page.current = r
  page.detailFrame:Show()
  page.list:Hide()
  local f = page.detailFrame
  local id = r.item
  local now = ns.PriceNow(id, house())
  f.title:SetText((r.name or ns.ItemName(id)) .. (house() == "blackwater" and "  |cffaaaaaa(Blackwater)|r" or ""))
  local lines = {}
  lines[#lines + 1] = string.format("Cheapest now: %s%s%s", now.min and ns.Money(now.min) or "-",
    now.qty and string.format(" (%d listed)", now.qty) or (r.qty and r.qty > 0 and string.format(" (%d listed)", r.qty) or ""),
    now.live and "  |cff40ff40live|r" or "  |cffaaaaaa(app data)|r")
  lines[#lines + 1] = string.format("Market value: %s   Buyers paid: %s   %s", now.mv and ns.Money(now.mv) or "-",
    now.sale and now.sale > 0 and ns.Money(now.sale) or "-", now.proven and "|cff40ff40sales seen|r" or "|cffff9933no sales seen yet|r")
  local extra = {}
  if now.spd and now.spd > 0 then extra[#extra + 1] = string.format("%g sold a day", now.spd) end
  if r.c24 then extra[#extra + 1] = "24h " .. pct(r.c24) end
  if r.c7 then extra[#extra + 1] = "7 days " .. pct(r.c7) end
  if r.median then extra[#extra + 1] = "usual price " .. ns.Money(r.median) .. (r.vsmed and (" (now " .. pct(r.vsmed) .. ")") or "") end
  if r.rsi then extra[#extra + 1] = string.format("RSI %.0f", r.rsi) end
  local vendor = ns.VendorPrice(id)
  if vendor and vendor > 0 then extra[#extra + 1] = "a merchant pays " .. ns.Money(vendor) end
  lines[#lines + 1] = table.concat(extra, "   ")
  for _, s in ipairs(r.signals or {}) do
    local c = s.tone == "buy" and "|cff40ff40" or (s.tone == "sell" and "|cffff9933" or "|cff9fd0ff")
    lines[#lines + 1] = c .. (s.text or "") .. "|r"
    local opp = ns.SignalOpportunity(s)
    if opp then lines[#lines + 1] = "    " .. opp end
    local tr = s.type and ns.TrackText(s.type)
    if tr then lines[#lines + 1] = "    |cffaaaaaa" .. tr .. "|r" end
  end
  f.body:SetText(table.concat(lines, "\n"))
  f.spark:Set(r.spark)
  f.sparkLabel:SetText(r.spark and #r.spark > 1 and "Market value over the last 3 days (each bar: a few hours; app data)"
    or "No price history for this item in the app's data.")
  f.watch:SetText(ns.Watched(r.key or tostring(id)) and "Unwatch" or "Watch")
  f.editor:Hide()
  f.spark:Show()
end

-- the alert editor under an item: when (cheapest under / market value over / few listed / a
-- buy signal), at which house, at what amount
local ALERT_KINDS = {
  { value = "below", label = "Cheapest under", tip = "When the cheapest listing is at or under your price." },
  { value = "above", label = "Value over", tip = "When the market value is at or over your price (time to sell)." },
  { value = "supply_below", label = "Few listed", tip = "When this many or fewer are listed." },
  { value = "buy_signal", label = "Buy signal", tip = "When the app spots a buy pattern (a dip, a range low)." },
}

local function buildEditor(page, f)
  local e = CreateFrame("Frame", nil, f)
  e:SetPoint("BOTTOMLEFT", 4, 4)
  e:SetPoint("BOTTOMRIGHT", -4, 4)
  e:SetHeight(96)
  e.bg = e:CreateTexture(nil, "BACKGROUND")
  e.bg:SetAllPoints()
  e.bg:SetColorTexture(1, 1, 1, 0.05)
  e.kind = ns.Choice(e, "Alert when:", ALERT_KINDS, function() return e.kindValue end,
    function(v) e.kindValue = v e:Sync() end, 104)
  e.kind:SetPoint("TOPLEFT", 90, -6)
  e.kind.caption:ClearAllPoints()
  e.kind.caption:SetPoint("TOPLEFT", e, "TOPLEFT", 6, -10)
  e.house = ns.Choice(e, "At:", {
    { value = "home", label = "My faction AH" }, { value = "blackwater", label = "Blackwater" },
  }, function() return e.houseValue end, function(v) e.houseValue = v e:Sync() end, 104)
  e.house:SetPoint("TOPLEFT", 90, -34)
  e.house.caption:ClearAllPoints()
  e.house.caption:SetPoint("TOPLEFT", e, "TOPLEFT", 6, -38)
  e.valueLabel = ns.Text(e, "GameFontNormal")
  e.valueLabel:SetPoint("TOPLEFT", 6, -68)
  e.value = CreateFrame("EditBox", nil, e, "InputBoxTemplate")
  e.value:SetSize(110, 20)
  e.value:SetPoint("TOPLEFT", 96, -64)
  e.value:SetAutoFocus(false)
  e.value:SetScript("OnEscapePressed", function(self) self:ClearFocus() end)
  e.value:SetScript("OnEnterPressed", function(self) self:ClearFocus() end)
  e.help = ns.OneLine(ns.Text(e, "GameFontDisableSmall"))
  e.help:SetPoint("LEFT", e.value, "RIGHT", 10, 0)
  e.save = ns.Button(e, "Save alert", 90, function()
    local r = page.current
    if not r then return end
    local v = 0
    if e.kindValue == "supply_below" then v = tonumber(e.value:GetText() or "")
    elseif e.kindValue ~= "buy_signal" then v = ns.ParseMoney(e.value:GetText()) end
    if not v then ns.Print("Enter an amount like 1g 20s (or 1.2 for gold), or a number of units.") return end
    ns.AddAlert(r.key or tostring(r.item), r.name or ns.ItemName(r.item), e.kindValue, v, e.houseValue)
    e:Hide()
    f.spark:Show()
  end)
  e.save:SetPoint("BOTTOMRIGHT", -84, 6)
  e.cancel = ns.Button(e, "Cancel", 74, function() e:Hide() f.spark:Show() end)
  e.cancel:SetPoint("BOTTOMRIGHT", -6, 6)
  function e:Sync()
    self.kind:Update()
    self.house:Update()
    local r = page.current
    local now = r and ns.PriceNow(r.item, self.houseValue) or {}
    local k = self.kindValue
    self.value:SetShown(k ~= "buy_signal")
    self.valueLabel:SetText(k == "supply_below" and "Units:" or (k == "buy_signal" and "" or "Price:"))
    self.help:SetText(k == "supply_below" and string.format("now %s listed", now.qty or "?")
      or (k == "below" and string.format("cheapest now %s", ns.Money(now.min)))
      or (k == "above" and string.format("market value now %s", ns.Money(now.mv)))
      or "The app checks for buy patterns every hour (your faction AH).")
  end
  function e:Open(r)
    self.kindValue, self.houseValue = "below", "home"
    local now = ns.PriceNow(r.item, "home")
    self.value:SetText(now.min and ns.Money(math.floor(now.min * 0.9), true) or "")
    self:Sync()
    f.spark:Hide()
    self:Show()
  end
  e:Hide()
  return e
end

local function build(page)
  page.chips = ns.Choice(page, "", CHIPS, function() return ns.db.settings.marketChip or "signals" end,
    function(v)
      ns.db.settings.marketChip = v
      page.search:SetText("")
      page.search:ClearFocus()
      page.detailFrame:Hide()
      page.list:Show()
      ns.RefreshOpen()
    end, 86)
  page.chips:SetPoint("TOPLEFT", -6, -2)
  page.house = ns.Choice(page, "", {
    { value = "home", label = "My faction", tip = "Your faction's auction house." },
    { value = "blackwater", label = "Blackwater", tip = "The Blackwater auction house (fewer items: the busiest ones)." },
  }, function() return house() end, function(v) ns.db.settings.marketHouse = v page.detailFrame:Hide() page.list:Show() ns.RefreshOpen() end, 80)
  page.house:SetPoint("TOPRIGHT", -2, -30)
  local types = { { value = "all", label = "All patterns" } }
  for _, t in ipairs(ns.SIGNAL_TYPES) do types[#types + 1] = { value = t[1], label = t[2] } end
  page.pattern = ns.Cycle(page, "", types, function() return ns.db.settings.signalType or "all" end,
    function(v) ns.db.settings.signalType = v ns.RefreshOpen() end, 110)
  page.pattern:SetPoint("RIGHT", page.house, "LEFT", -8, 0)
  page.pattern.button:HookScript("OnEnter", function(self)
    local want = ns.db.settings.signalType or "all"
    for _, t in ipairs(ns.SIGNAL_TYPES) do
      if t[1] == want then
        GameTooltip:AddLine(t[3], 1, 1, 1, true)
        local tr = ns.TrackText(t[1])
        if tr then GameTooltip:AddLine(tr, 0.6, 0.9, 0.6, true) end
      end
    end
    GameTooltip:Show()
  end)
  page.thin = ns.Button(page, "Thin items", 80, function() ns.db.settings.marketThin = not ns.db.settings.marketThin ns.RefreshOpen() end)
  page.thin:SetPoint("RIGHT", page.pattern, "LEFT", -6, 0)
  page.thin:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_TOP")
    GameTooltip:SetText("Thin items", 1, 0.82, 0)
    GameTooltip:AddLine("Also show items that don't trade regularly (a few listings, rare sales): their prices jump around.", 1, 1, 1, true)
    GameTooltip:Show()
  end)
  page.thin:SetScript("OnLeave", function() GameTooltip:Hide() end)
  page.searchLabel = ns.Text(page, "GameFontNormal")
  page.searchLabel:SetPoint("TOPLEFT", 2, -34)
  page.searchLabel:SetText("Find an item:")
  page.search = CreateFrame("EditBox", nil, page, "InputBoxTemplate")
  page.search:SetSize(200, 20)
  page.search:SetPoint("LEFT", page.searchLabel, "RIGHT", 12, 0)
  page.search:SetAutoFocus(false)
  page.search:SetScript("OnTextChanged", function(self, user)
    if user then page.detailFrame:Hide() page.list:Show() ns.RefreshOpen() end
  end)
  page.search:SetScript("OnEscapePressed", function(self) self:SetText("") self:ClearFocus() ns.RefreshOpen() end)
  page.search:SetScript("OnEnterPressed", function(self) self:ClearFocus() end)
  -- on the Alerts chip: your alerts or the ones that went off, and "mark read"
  page.alertView = ns.Choice(page, "", {
    { value = "mine", label = "My alerts", tip = "The alerts you set, and whether each is met now." },
    { value = "fired", label = "Went off", tip = "Alerts the app saw go off (newest first)." },
  }, function() return ns.db.settings.alertView or "mine" end, function(v) ns.db.settings.alertView = v ns.RefreshOpen() end, 84)
  page.alertView:SetPoint("TOPRIGHT", -96, -30)
  page.markRead = ns.Button(page, "Mark read", 86, function()
    ns.db.alertSeenTs = time()
    ns.RefreshOpen()
  end)
  page.markRead:SetPoint("TOPRIGHT", -2, -30)
  page.detail = ns.OneLine(ns.Text(page, "GameFontHighlightSmall"))
  page.detail:SetPoint("TOPLEFT", 2, -60)
  page.detail:SetPoint("TOPRIGHT", -2, -60)
  page.detailHover = ns.HoverTip(page.detail, function()
    local m = market()
    local lines = profileLines() or { "Prices" }
    table.insert(lines, 2, string.format("%d snapshots over the last week%s, %d items that trade regularly.", m.snapshots or 0,
      m.first_ts and (" (since " .. date("%d %b %H:%M", m.first_ts) .. ")") or "", m.liquid or 0))
    local hs = (ns.Data() or {}).holidays or {}
    if #hs > 0 then
      lines[#lines + 1] = " "
      lines[#lines + 1] = "Coming up (the game's holiday calendar; Forever may run its own dates):"
      for _, h in ipairs(hs) do lines[#lines + 1] = "  " .. ns.HolidayText(h) end
    end
    return lines
  end)
  page.list = ns.List(page, 38)
  page.list:SetPoint("TOPLEFT", 0, -76)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  -- one item, in detail
  local f = CreateFrame("Frame", nil, page)
  f:SetPoint("TOPLEFT", 0, -76)
  f:SetPoint("BOTTOMRIGHT", 0, 18)
  f:Hide()
  f.title = ns.OneLine(ns.Text(f, "GameFontNormalLarge"))
  f.title:SetPoint("TOPLEFT", 4, -4)
  f.title:SetPoint("TOPRIGHT", -370, -4)
  f.back = ns.Button(f, "Back", 70, function() f:Hide() page.list:Show() ns.RefreshOpen() end)
  f.back:SetPoint("TOPRIGHT", -2, 0)
  f.watch = ns.Button(f, "Watch", 70, function()
    local r = page.current
    if r then ns.ToggleWatch(r.key or tostring(r.item)) showDetail(page, r) end
  end)
  f.watch:SetPoint("RIGHT", f.back, "LEFT", -4, 0)
  f.find = ns.Button(f, "Search AH", 84, function()
    local r = page.current
    if r and ns.AtAH and ns.AtAH() and ns.SearchAH then ns.SearchAH(r.item) else ns.Print("Open an auction house to search for it.") end
  end)
  f.find:SetPoint("RIGHT", f.watch, "LEFT", -4, 0)
  f.chart = ns.Button(f, "Chart", 64, function()
    local r = page.current
    if r and ns.OpenChart then ns.OpenChart(r.key or ns.ChartKey(r.item), r.name) end
  end)
  f.chart:SetPoint("RIGHT", f.find, "LEFT", -4, 0)
  f.alert = ns.Button(f, "Alert", 60, function() if page.current then f.editor:Open(page.current) end end)
  f.alert:SetPoint("RIGHT", f.chart, "LEFT", -4, 0)
  f.alert:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_TOP")
    GameTooltip:SetText("Price alert", 1, 0.82, 0)
    GameTooltip:AddLine("Get told when this item gets cheap, dear, scarce or shows a buy signal. "
      .. "The app checks every hour; you see it here and at login.", 1, 1, 1, true)
    GameTooltip:Show()
  end)
  f.alert:SetScript("OnLeave", function() GameTooltip:Hide() end)
  f.body = ns.Text(f, "GameFontHighlight")
  f.body:SetPoint("TOPLEFT", 4, -30)
  f.body:SetPoint("TOPRIGHT", -4, -30)
  f.body:SetSpacing(4)
  f.spark = ns.Spark(f, 140)
  f.spark:SetPoint("BOTTOMLEFT", 4, 22)
  f.spark:SetPoint("BOTTOMRIGHT", -4, 22)
  f.sparkLabel = ns.OneLine(ns.Text(f, "GameFontDisableSmall"))
  f.sparkLabel:SetPoint("BOTTOMLEFT", 4, 4)
  f.sparkLabel:SetPoint("BOTTOMRIGHT", -4, 4)
  f.editor = buildEditor(page, f)
  page.detailFrame = f
  -- in a narrow window: narrower chips, and a shorter search box so it stops before the controls on its right
  function page:Layout(w)
    self.chips:FitWidth(w + 4)
    local right = math.max(self.thin:GetWidth() + 6 + self.pattern:GetWidth() + 8 + self.house:GetWidth() + 2,
      self.alertView:GetWidth() + 96)
    local room = w - right - 8 - (2 + self.searchLabel:GetStringWidth() + 12)
    self.search:SetWidth(math.max(100, math.min(200, room)))
  end
  page.hint = ns.Hint(page, "Click an item for its details. Alt-click: its price chart. Shift-click: add it to (or remove it from) your watchlist.")
end

local function refresh(page)
  page.chips:Update()
  local onAlerts = (ns.db.settings.marketChip or "signals") == "alerts"
  page.alertView:SetShown(onAlerts)
  page.markRead:SetShown(onAlerts and #unreadEvents() > 0)
  page.alertView:Update()
  page.house:SetShown(not onAlerts)
  page.house:Update()
  page.thin:SetShown(not onAlerts)
  page.thin:SetText(ns.db.settings.marketThin and "Thin: on" or "Thin items")
  local onSignals = (ns.db.settings.marketChip or "signals") == "signals"
  page.pattern:SetShown(onSignals)
  if onSignals then
    -- each pattern with how many items show it now
    local counts, all = {}, 0
    for _, r in ipairs(marketRows()) do
      if r.signals then
        all = all + 1
        local seen = {}
        for _, sg in ipairs(r.signals) do if sg.type and not seen[sg.type] then seen[sg.type] = true counts[sg.type] = (counts[sg.type] or 0) + 1 end end
      end
    end
    local opts = { { value = "all", label = string.format("All patterns (%d)", all) } }
    for _, t in ipairs(ns.SIGNAL_TYPES) do
      if counts[t[1]] or ns.db.settings.signalType == t[1] then opts[#opts + 1] = { value = t[1], label = string.format("%s (%d)", t[2], counts[t[1]] or 0) } end
    end
    page.pattern:SetOptions(opts)
  end
  if page.detailFrame:IsShown() and page.current then showDetail(page, page.current) return end
  if not ns.HasData() then
    page.detail:SetText("No market data from the app yet: in the app, Setup -> In-game addon -> Update, then type /reload.")
    page.list:Set({}, "Once the app has sent its data, the market appears here.")
    return
  end
  local q = page.search:GetText() or ""
  local chip = ns.db.settings.marketChip or "signals"
  local list
  if #q >= 2 then
    list = searchRows(q)
    page.detail:SetText(string.format("%d item%s matching \"%s\"%s", #list, #list == 1 and "" or "s", q, #list >= MAX_ROWS and " (first 60)" or ""))
  elseif chip == "alerts" then
    local ev = eventRows()
    list = alertRows()
    if (ns.db.settings.alertView or "mine") == "fired" then list = ev end
    local n = #unreadEvents()
    page.detail:SetText((ns.db.settings.alertView or "mine") == "fired"
      and string.format("Alerts that went off (the app checks every hour). %d new.", n)
      or string.format("Your price alerts: open an item and press Alert to add one. %s", n > 0 and string.format("|cff40ff40%d went off|r: see Went off.", n) or ""))
  else
    list = chipRows(chip)
    local pr = market().profile
    local lo
    if pr and pr.meaningful and ns.HourExtremes then lo = ns.HourExtremes(pr.hours) end
    local hol = ns.HolidaySoon()
    page.detail:SetText(string.format("%d item%s at %s. Prices from the app's data%s.%s%s", #list, #list == 1 and "" or "s",
      house() == "blackwater" and "Blackwater" or "your faction's AH",
      ns.scan and ns.ScanFor and " (live where the last full scan has them)" or "",
      lo and string.format(" Cheapest around %02d:00 (hover).", lo) or "",
      hol and (" |cffffd100" .. hol .. "|r") or ""))
  end
  local rows = {}
  for i = 1, math.min(MAX_ROWS, #list) do
    local r = list[i]
    if r.alert or r.event then
      rows[#rows + 1] = { left = r.left, right = r.right, sub = r.sub, tip = r.tip or r.item,
        onClick = function(_, button)
          if button == "RightButton" and r.alertRef then ns.RemoveAlert(r.alertRef)
          elseif r.item then showDetail(page, { item = r.item, key = r.key, name = ns.ItemName(r.item) }) end
        end }
    else
      local now = ns.PriceNow(r.item, house())
      local sub = {}
      if r.c24 then sub[#sub + 1] = "24h " .. pct(r.c24) end
      if chip == "listed" and r.qty then sub[#sub + 1] = string.format("%d listed", r.qty) end
      if now.spd and now.spd > 0 then sub[#sub + 1] = string.format("%g sold/day", now.spd) end
      if r.signals then
        local sg = r.signals[1]
        local want = ns.db.settings.signalType or "all"
        for _, x in ipairs(r.signals) do if x.type == want then sg = x end end
        sub[#sub + 1] = (sg.tone == "buy" and "|cff40ff40" or "|cff9fd0ff") .. (ns.SignalOpportunity(sg) or sg.text or "") .. "|r"
      end
      if r.thin then sub[#sub + 1] = "|cffaaaaaathin|r" end
      if #sub == 0 and now.mv then sub[#sub + 1] = "market value " .. ns.Money(now.mv) end
      rows[#rows + 1] = {
        left = (ns.Watched(r.key or tostring(r.item)) and "|cffffd700*|r " or "") .. (r.name or ns.ItemName(r.item)),
        right = now.min and ns.Money(now.min) or (r.price and ns.Money(r.price)) or "-",
        badge = now.live and "|cff40ff40live|r" or (now.proven and "|cff40ff40sales seen|r" or nil),
        sub = table.concat(sub, "  -  "),
        tip = r.item,
        onClick = function()
          if IsShiftKeyDown() then ns.ToggleWatch(r.key or tostring(r.item))
          elseif IsAltKeyDown() and ns.OpenChart then ns.OpenChart(r.key or ns.ChartKey(r.item), r.name)
          else showDetail(page, r) end
        end,
      }
    end
  end
  local empty = (#q >= 2 and "No item names match. (Only items the app has data for can be found.)")
    or (chip == "watch" and "Nothing on your watchlist yet. Shift-click any item to star it.")
    or (chip == "alerts" and ((ns.db.settings.alertView or "mine") == "fired" and "No alert has gone off yet."
      or "No price alerts yet. Open an item (click it) and press Alert, or set them in the app's Market tab."))
    or "Nothing here right now."
  page.list:Set(rows, empty)
end

-- after a full scan: say which alerts just triggered (live, at the house you're at)
ns.On("WGF_SCANNED", function()
  local here = ns.House and ns.House() or "home"
  for _, a in ipairs(ns.Alerts()) do
    if (a.house or "home") == here and a.kind ~= "buy_signal" then
      local hit, now = ns.AlertState(a)
      if hit and now then
        ns.Print(string.format("|cff40ff40Alert:|r %s: %s (now %s).", a.name or a.key, alertWant(a),
          a.kind == "supply_below" and (now .. " listed") or ns.Money(now)))
      end
    end
  end
end)

-- at login: alerts the app saw go off since you last looked
ns.On("WGF_READY", function()
  local d = ns.Data()
  if not d or ns.db.alertsToldFor == d.generated then return end
  ns.db.alertsToldFor = d.generated
  local new = unreadEvents()
  for i = 1, math.min(5, #new) do ns.Print("|cff40ff40Alert:|r " .. (new[i].text or "")) end
  if #new > 5 then ns.Print(string.format("... and %d more: /wgf, Market, Alerts.", #new - 5)) end
end)

-- open one item in the Market tab (from the chart window, a tooltip...), optionally with the
-- alert editor open
function ns.ShowMarketItem(id, key, openAlert)
  ns.ShowTab("market")
  local page = ns.main.pages.market
  local r
  for _, x in ipairs(market().rows or {}) do if x.key == (key or tostring(id)) then r = x end end
  r = r or { item = id, key = key or tostring(id), name = ns.ItemName(id) }
  showDetail(page, r)
  if openAlert then page.detailFrame.editor:Open(r) end
end

ns.AddTab("market", "Market", build, refresh, 2.5)

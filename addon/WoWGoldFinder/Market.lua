-- WoW Gold Finder: the market (the app's Market and Trends tabs): look up any item, see what's
-- moving, price signals, your watchlist and price alerts. Prices come from the app's hourly data;
-- after a full auction house scan, live prices win.
local ADDON, ns = ...
if not CreateFrame then return end

local MAX_ROWS = 60

-- the views, in the app's order and with the app's names (UI_REVIEW 1.3)
local CHIPS = {
  { value = "signals", label = "Patterns", tip = "Items showing a buy or sell pattern: dips, swings, breakouts (the app's Trends tab)." },
  { value = "gainers", label = "Gainers", tip = "Biggest price rises in the last 24 hours, among items that sold in that time." },
  { value = "losers", label = "Losers", tip = "Biggest price drops in the last 24 hours." },
  { value = "sellers", label = "Fastest selling", tip = "Most units sold a day." },
  { value = "listed", label = "Most listed", tip = "The items with the most units on the auction house." },
  { value = "watch", label = "Watchlist", tip = "Items you starred (here or in the app)." },
  { value = "alerts", label = "Alerts", tip = "Your price alerts and whether they've triggered. Set them from any item here or in the app." },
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
  { "dip", "Dip", "Far below its own 7-day median and not in a steady downtrend: buy, relist near what it sells for." },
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

-- "Buy 12 for 3g, relist near 5g -> +1g 80s" for dips and ranges
function ns.SignalOpportunity(sg)
  if sg.type == "dip" and sg.units then
    return string.format("Buy %d for %s, relist near %s -> +%s%s", sg.units, ns.Money(sg.cost), ns.Money(sg.target), ns.Money(sg.profit),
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
    or "No meaningful time-of-day pattern: the differences are within normal noise."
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
  ns.Print(on and (ns.ItemName(tonumber(key:match("^%d+"))) .. " added to your watchlist.")
    or (ns.ItemName(tonumber(key:match("^%d+"))) .. " removed from your watchlist."))
  ns.RefreshOpen()
end

-- what an item key ("2589", a gear variant "8215:b12733", or an item id) costs now at your faction's
-- AH (or "blackwater"): live from the last full scan there if there is one, else the app's data. A
-- scan lumps an item's variants together, so a variant always shows the app's numbers for that variant.
function ns.PriceNow(key, house)
  local bw = house == "blackwater"
  key = tostring(key)
  local id = tonumber(key:match("^%d+"))
  local variant = key:find(":", 1, true) ~= nil
  local live = not variant and ns.ScanFor and ns.ScanFor(id, bw and "blackwater" or "home") or nil
  local p = ns.Price(variant and key or id, bw)
  return {
    min = live and live.min or (p and p.min), qty = live and live.qty or (p and p.qty), live = live and true or false,
    mv = live and live.mv or (p and p.mv), sale = p and p.sale, spd = p and p.spd, proven = p and p.proven,
  }
end

local function pct(x)
  if not x then return "" end
  return ns.Tone(x >= 0 and "pos" or "neg", string.format("%+.0f%%", x * 100))
end
ns.Pct = pct

-- search by name over everything the app sent (names) plus what your game has cached
local function searchRows(q)
  q = q:lower()
  local d = ns.Data() or {}
  local out, seen = {}, {}
  local function add(id, name)
    if not seen[id] and name and name:lower():find(q, 1, true) then
      seen[id] = true
      out[#out + 1] = { item = id, key = tostring(id), name = name }
    end
  end
  for _, r in ipairs(marketRows()) do add(r.item, r.name) end
  for id, name in pairs(d.names or {}) do add(id, name) end
  for id in pairs(d.prices or {}) do
    if type(id) == "number" and not seen[id] then
      local name = C_Item and C_Item.GetItemNameByID and C_Item.GetItemNameByID(id)
      if name then add(id, name) end
    end
  end
  table.sort(out, function(a, b) return a.name < b.name end)
  return out
end

-- the best profit among an item's patterns (of the kind picked under Patterns), 0 when none says
function ns.PatternProfit(r)
  local want, best = ns.db.settings.signalType or "all", 0
  for _, sg in ipairs(r.signals or {}) do
    if (want == "all" or sg.type == want) and (sg.profit or 0) > best then best = sg.profit end
  end
  return best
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
    -- best profit first (the row's number), then the strongest pattern
    order = function(a, b)
      local pa, pb = ns.PatternProfit(a), ns.PatternProfit(b)
      if pa ~= pb then return pa > pb end
      return (a.signals[1].strength or 0) > (b.signals[1].strength or 0)
    end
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
local ALERT_TEXT = { below = "cheapest at or below %s", above = "market value at or above %s", supply_below = "%s or fewer listed",
                     buy_signal = "a buy pattern appears" }
local HOUSE_TEXT = setmetatable({}, { __index = function(_, k)
  return ns.HouseName((k == "blackwater" or k == "other") and k or "home")
end })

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
  ns.Print(string.format("Alert set: %s when %s at %s. The app checks it every hour.", name or key,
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
  local now = {}
  if a.house == "other" then
    -- the other faction's house (an alert set in the app): its numbers in the item's chart data
    local e = ns.ChartEntry and a.key and ns.ChartEntry(a.key)
    local x = e and e.other
    local s = x and x.s or {}
    now = { mv = (s[1] or 0) > 0 and s[1] or nil, min = (s[2] or 0) > 0 and s[2] or nil, qty = x and x.u, live = false }
  elseif a.key then
    now = ns.PriceNow(a.key, a.house)
  end
  -- (the app sends every listed item: one it doesn't have isn't listed, as the app counts it)
  local qty = now.qty or (ns.HasData() and 0 or nil)
  if a.kind == "below" then return now.min ~= nil and now.min <= a.value, now.min, now.live end
  if a.kind == "above" then return now.mv ~= nil and now.mv >= a.value, now.mv, now.live end
  if a.kind == "supply_below" then return qty ~= nil and qty <= a.value, qty, now.live end
  if a.kind == "buy_signal" then
    if a.house == "home" or a.house == nil then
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
      icon = "alert",
      left = a.name or ns.ItemName(id), item = id, key = a.key, alertRef = a,
      right = a.pending and ns.Badge("new") or (hit and ns.Tone("pos", "triggered") or (hit == false and ns.Tone("neutral", "waiting") or ns.Tone("neutral", "-"))),
      sub = string.format("when %s  -  now %s%s  -  %s", alertWant(a), nowText, live and " (live)" or "", HOUSE_TEXT[a.house] or HOUSE_TEXT.home),
      tip = ns.TipFooter({ a.name or ns.ItemName(id), "Alert when " .. alertWant(a) .. " at " .. (HOUSE_TEXT[a.house] or HOUSE_TEXT.home) .. ".",
        a.pending and "Set here: sent to the app at the next reload." or "The app checks it after every new snapshot." },
        { click = "the item (price chart)", right = "remove this alert" }),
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
      icon = "alert",
      left = e.text or "", color = not unread[e.id] and { 0.67, 0.67, 0.67 } or nil, item = id, key = e.key,
      right = ns.Ago and ns.Ago(e.ts) or "", badge = unread[e.id] and ns.Badge("new") or nil, sub = unread[e.id] and "new" or "read",
      tip = ns.TipFooter({ "Alert went off", e.text or "", date("%d %b %H:%M", e.ts or 0) }, { click = "the item (price chart)" }), event = true,
    }
  end
  return rows
end

-- the market row for an item (patterns, changes), at your faction's AH or Blackwater
function ns.MarketRow(key, where)
  local m = market()
  for _, r in ipairs(where == "blackwater" and (m.bw_rows or {}) or (m.rows or {})) do
    if r.key == key then return r end
  end
end

-- open an item: the price chart window is the addon's item view (M9)
local function openItem(r, h)
  if ns.OpenChart then
    ns.OpenChart(r.key or ns.ChartKey(r.item), r.name or ns.ItemName(r.item), { house = h or house(), row = r })
  end
end

-- the alert editor (used in the chart window): when (cheapest at or below / value at or above /
-- listed units at or below / a buy pattern appears), at which auction house, at what amount
local ALERT_KINDS = {
  { value = "below", label = "Cheapest at or below", tip = "When the cheapest listing is at or below your price." },
  { value = "above", label = "Value at or above", tip = "When the market value is at or above your price (time to sell)." },
  { value = "supply_below", label = "Listed units at or below", tip = "When this many or fewer are listed." },
  { value = "buy_signal", label = "Buy pattern appears", tip = "When the app spots a buy pattern (a dip, a range low)." },
}

-- ns.AlertEditor(parent, target, onClose): target() -> {item =, key =, name =}; e:Open() shows it
function ns.AlertEditor(parent, target, onClose)
  local e = CreateFrame("Frame", nil, parent, "BackdropTemplate")
  e:SetHeight(108)
  if e.SetBackdrop then
    e:SetBackdrop(ns.FLAT)
    e:SetBackdropColor(0.07, 0.07, 0.09, 0.98)
    e:SetBackdropBorderColor(0.6, 0.5, 0.2, 1)
  end
  e:SetFrameLevel((parent:GetFrameLevel() or 1) + 10)
  e.head = ns.OneLine(ns.Text(e, "GameFontNormal"))
  e.head:SetPoint("TOPLEFT", 8, -6)
  e.kind = ns.Choice(e, "Alert when:", ALERT_KINDS, function() return e.kindValue end,
    function(v) e.kindValue = v e:Sync() end)
  e.kind:SetPoint("LEFT", e, "TOPLEFT", 8, -34)
  e.house = ns.Choice(e, "Auction house:", {
    { value = "home", label = ns.FactionAH() }, { value = "blackwater", label = "Blackwater" },
  }, function() return e.houseValue end, function(v) e.houseValue = v e:Sync() end)
  e.house:SetPoint("LEFT", e, "TOPLEFT", 8, -60)
  -- the value: its caption follows the kind of alert (the box stays in one place)
  e.value = ns.TextBox(e, "", 110)
  e.valueLabel = e.value.label
  e.valueLabel:SetPoint("LEFT", e, "TOPLEFT", 8, -86)
  e.value:ClearAllPoints()
  e.value:SetPoint("LEFT", e, "TOPLEFT", 60, -86)
  e.help = ns.OneLine(ns.Text(e, "GameFontDisableSmall"))
  e.help:SetPoint("LEFT", e.value, "RIGHT", 10, 0)
  e.cancel = ns.Button(e, "Cancel", nil, function() e:Close() end, "ghost")
  e.cancel:SetPoint("BOTTOMRIGHT", -8, 8)
  e.save = ns.Button(e, "Save alert", nil, function()
    local t = target()
    if not t then return end
    local v = 0
    if e.kindValue == "supply_below" then v = tonumber(e.value:GetText() or "")
    elseif e.kindValue ~= "buy_signal" then v = ns.ParseMoney(e.value:GetText()) end
    if not v then ns.Print("Enter an amount like 1g 20s (or 1.2 for gold), or a number of units.") return end
    ns.AddAlert(t.key or tostring(t.item), t.name or ns.ItemName(t.item), e.kindValue, v, e.houseValue)
    e:Close()
  end, "primary")
  e.save:SetPoint("RIGHT", e.cancel, "LEFT", -8, 0)
  e.help:SetPoint("RIGHT", e.save, "LEFT", -8, 0)
  function e:Sync()
    self.kind:Update()
    self.house:Update()
    local t = target()
    local now = t and ns.PriceNow(t.key or t.item, self.houseValue) or {}
    local k = self.kindValue
    self.value:SetShown(k ~= "buy_signal")
    self.valueLabel:SetText(k == "supply_below" and "Units:" or (k == "buy_signal" and "" or "Price:"))
    self.help:SetText(k == "supply_below" and string.format("now %s listed", now.qty or "?")
      or (k == "below" and string.format("cheapest now %s", ns.Money(now.min)))
      or (k == "above" and string.format("market value now %s", ns.Money(now.mv)))
      or ("The app checks for buy patterns every hour (" .. ns.FactionAH() .. ")."))
  end
  function e:Open()
    local t = target()
    if not t then return end
    self.kindValue, self.houseValue = "below", "home"
    self.head:SetText("New price alert: " .. (t.name or ns.ItemName(t.item)))
    local now = ns.PriceNow(t.key or t.item, "home")
    self.value:SetText(now.min and ns.Money(math.floor(now.min * 0.9), true) or "")
    self:Sync()
    self:Show()
  end
  function e:Close()
    self:Hide()
    if onClose then onClose() end
  end
  e:Hide()
  return e
end

local function build(page)
  -- row 1: the views (no caption), the auction house on the right; row 2: find, pattern, thin items
  page.chips = ns.Choice(page, nil, CHIPS, function() return ns.db.settings.marketChip or "signals" end,
    function(v)
      ns.db.settings.marketChip = v
      page.search:SetText("")
      page.search:ClearFocus()
      ns.RefreshOpen()
    end)
  page.house = ns.Choice(page, nil, {
    { value = "home", label = ns.FactionAH(), tip = "Your faction's auction house." },
    { value = "blackwater", label = "Blackwater", tip = "The Blackwater auction house (fewer items: the busiest ones)." },
  }, function() return house() end, function(v) ns.db.settings.marketHouse = v ns.RefreshOpen() end)
  page.search = ns.SearchBox(page, "Find an item:", 170, function() ns.RefreshOpen() end)
  page.searchLabel = page.search.label
  page.search:SetScript("OnEscapePressed", function(self) self:SetText("") self:ClearFocus() ns.RefreshOpen() end)
  local types = { { value = "all", label = "All patterns" } }
  for _, t in ipairs(ns.SIGNAL_TYPES) do types[#types + 1] = { value = t[1], label = t[2] } end
  page.pattern = ns.Cycle(page, "", types, function() return ns.db.settings.signalType or "all" end,
    function(v) ns.db.settings.signalType = v ns.RefreshOpen() end, 140)
  page.pattern.tipTitle = "Pattern"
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
  page.thin = ns.ToggleButton(page, "Thin items", function() return ns.db.settings.marketThin end,
    function(v) ns.db.settings.marketThin = v and true or nil ns.RefreshOpen() end,
    "Also show items that don't trade regularly (a few listings, rare sales): their prices jump around.")
  -- on the Alerts view: your alerts or the ones that went off, and "mark read"
  page.alertView = ns.Choice(page, nil, {
    { value = "mine", label = "My alerts", tip = "The alerts you set, and whether each is met now." },
    { value = "fired", label = "Went off", tip = "Alerts the app saw go off (newest first)." },
  }, function() return ns.db.settings.alertView or "mine" end, function(v) ns.db.settings.alertView = v ns.RefreshOpen() end)
  page.markRead = ns.Button(page, "Mark read", nil, function()
    ns.db.alertSeenTs = time()
    ns.RefreshOpen()
  end, "ghost")
  page.toolbar = ns.Toolbar(page, 0)
  page.toolbar:Add(page.chips)
  page.toolbar:Add(page.house, { right = true })
  page.toolbar:Add(page.search, { newLine = true })
  page.toolbar:Add(page.pattern)
  page.toolbar:Add(page.thin)
  page.toolbar:Add(page.alertView)
  page.toolbar:Add(page.markRead)
  page.detail = ns.Wrap(ns.Text(page, "GameFontHighlightSmall"))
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
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.pager = ns.Pager(page, page.list, "market", MAX_ROWS)
  function page:Layout(w)
    ns.Stack(self, self.toolbar:Layout(w), { self.detail }, self.list)
  end
  page.hint = ns.Hint(page, "Click an item for its chart. Shift-click: watch it.",
    { "An item's view has its price chart, patterns, watch and alerts.", "Shift-click a watched item to stop watching it." })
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
  page.thin:Update()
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
  page:Layout(ns.PageWidth(page))
  if not ns.HasData() then
    page.detail:SetText("")
    page.pager:Slice(0)
    page.list:Set({}, { title = "No market data from the app.", body = "Prices, patterns and your watchlist show here." })
    return
  end
  local q = page.search:GetText() or ""
  local chip = ns.db.settings.marketChip or "signals"
  local list
  if #q >= 2 then
    list = searchRows(q)
    page.detail:SetText(string.format("%s item%s matching \"%s\".", ns.Thousands(#list), #list == 1 and "" or "s", q))
  elseif chip == "alerts" then
    local ev = eventRows()
    list = alertRows()
    if (ns.db.settings.alertView or "mine") == "fired" then list = ev end
    local n = #unreadEvents()
    page.detail:SetText((ns.db.settings.alertView or "mine") == "fired"
      and string.format("Alerts that went off (the app checks every hour). %d new.", n)
      or string.format("Your price alerts: open an item and press its alert button to add one. %s", n > 0 and ns.Tone("pos", string.format("%d went off", n)) .. ": see Went off." or ""))
  else
    list = chipRows(chip)
    local pr = market().profile
    local lo
    if pr and pr.meaningful and ns.HourExtremes then lo = ns.HourExtremes(pr.hours) end
    local hol = ns.HolidaySoon()
    page.detail:SetText(string.format("%d item%s at %s. Prices from the app's data%s.%s%s", #list, #list == 1 and "" or "s",
      ns.HouseName(house()),
      ns.scan and ns.ScanFor and " (live where the last full scan has them)" or "",
      lo and string.format(" Cheapest around %02d:00 (hover).", lo) or "",
      hol and (" " .. ns.Tone("info", hol)) or ""))
  end
  local rows = {}
  -- back to page 1 when what's listed changes (section, pattern, house, search)
  local first, last = page.pager:Slice(#list, table.concat({ chip, ns.db.settings.signalType or "all", house(), q,
    tostring(ns.db.settings.alertView), tostring(ns.db.settings.marketThin) }, "|"))
  for i = first, last do
    local r = list[i]
    if r.alert or r.event then
      rows[#rows + 1] = { icon = r.icon, left = r.left, right = r.right, badge = r.badge, sub = r.sub, tip = r.tip or r.item, color = r.color,
        opens = r.item and true or nil,
        onClick = function(_, button)
          if button == "RightButton" and r.alertRef then ns.RemoveAlert(r.alertRef)
          elseif r.item then openItem({ item = r.item, key = r.key, name = (r.alertRef and r.alertRef.name) or ns.ItemName(r.item) },
            r.alertRef and r.alertRef.house or nil) end
        end }
    else
      local now = ns.PriceNow(r.key or r.item, house())
      local sub = {}
      -- the row's number is the one its section is sorted by; the price goes under it then
      local sorted = #q < 2 and ((chip == "gainers" or chip == "losers") and r.c24 and pct(r.c24)
        or (chip == "sellers" and now.spd and now.spd > 0 and string.format("%g/day", now.spd))
        or (chip == "listed" and r.qty and string.format("%d listed", r.qty))
        or (chip == "signals" and ns.PatternProfit(r) > 0 and ("|cff40ff40+" .. ns.Money(ns.PatternProfit(r)) .. "|r"))) or nil
      if sorted and now.min then sub[#sub + 1] = "cheapest " .. ns.Money(now.min) end
      if r.c24 and not (chip == "gainers" or chip == "losers") then sub[#sub + 1] = "24h " .. pct(r.c24) end
      if chip == "listed" and r.qty and not sorted then sub[#sub + 1] = string.format("%d listed", r.qty) end
      if now.spd and now.spd > 0 and chip ~= "sellers" then sub[#sub + 1] = string.format("%g sold/day", now.spd) end
      if r.signals then
        local sg = r.signals[1]
        local want = ns.db.settings.signalType or "all"
        for _, x in ipairs(r.signals) do if x.type == want then sg = x end end
        sub[#sub + 1] = ns.Tone(sg.tone == "buy" and "pos" or (sg.tone == "sell" and "caution" or "neutral"), ns.SignalOpportunity(sg) or sg.text or "")
      end
      if r.thin then sub[#sub + 1] = ns.Tone("neutral", "thin") end
      if #sub == 0 and now.mv then sub[#sub + 1] = "market value " .. ns.Money(now.mv) end
      local watched = ns.Watched(r.key or tostring(r.item))
      rows[#rows + 1] = {
        left = (watched and (ns.IconText("watch", 12) .. " ") or "") .. (r.name or ns.ItemName(r.item)),
        right = sorted or (now.min and ns.Money(now.min)) or (r.price and ns.Money(r.price)) or "-",
        badge = now.live and ns.Badge("live") or (now.proven and ns.Badge("proven", "sales seen") or nil),
        sub = table.concat(sub, "  -  "),
        tip = r.item, opens = true,
        actions = { click = "its item view (chart, numbers, alerts)", shift = watched and "stop watching it" or "watch it" },
        onClick = function()
          if IsShiftKeyDown() then ns.ToggleWatch(r.key or tostring(r.item))
          else openItem(r) end
        end,
      }
    end
  end
  local empty = (#q >= 2 and { tone = "neutral", title = string.format("No items match \"%s\".", q),
                                fix = { "Clear Find", function() page.search:SetText("") end } })
    or (chip == "watch" and { tone = "neutral", title = "Your watchlist is empty.", body = "Shift-click any item to star it." })
    or (chip == "alerts" and ((ns.db.settings.alertView or "mine") == "fired" and { tone = "neutral", title = "No alert has gone off." }
      or { tone = "neutral", title = "No price alerts.", body = "Open an item and press its alert button." }))
    or { tone = "neutral", title = "Nothing in this section." }
  page.list:Set(rows, empty)
end

-- after a full scan: say which alerts just triggered (live, at the house you're at)
ns.On("WGF_SCANNED", function()
  if not ns.FeatureOn("alerts") then return end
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
  if not d or ns.db.alertsToldFor == d.generated or not ns.FeatureOn("alerts") then return end
  ns.db.alertsToldFor = d.generated
  local new = unreadEvents()
  for i = 1, math.min(5, #new) do ns.Print("|cff40ff40Alert:|r " .. (new[i].text or "")) end
  if #new > 5 then ns.Print(string.format("... and %d more: /wgf, Market, Alerts.", #new - 5)) end
end)

-- open one item (from a tooltip, a link...): its chart window, optionally with the alert editor open
function ns.ShowMarketItem(id, key, openAlert)
  key = key or (ns.ChartKey and ns.ChartKey(id)) or tostring(id)
  local r = ns.MarketRow(key, house()) or { item = id, key = key, name = ns.ItemName(id) }
  openItem(r)
  if openAlert and ns.OpenAlertEditor then ns.OpenAlertEditor() end
end

ns.AddTab("market", "Market", build, refresh, 2.5)

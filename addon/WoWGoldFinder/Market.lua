-- WoW Gold Finder: the market (the app's Market and Trends tabs): look up any item, see what's
-- moving, price signals, your watchlist and price alerts. Prices come from the app's hourly data;
-- after a full auction house scan, live prices win.
local ADDON, ns = ...
if not CreateFrame then return end

local MAX_ROWS = 60

local CHIPS = {
  { value = "signals", label = "Signals", tip = "Items with a buy or sell signal: dips, swings, breakouts (the app's Trends tab)." },
  { value = "gainers", label = "Gainers", tip = "Biggest price rises in the last 24 hours." },
  { value = "losers", label = "Losers", tip = "Biggest price drops in the last 24 hours." },
  { value = "sellers", label = "Best sellers", tip = "Most units sold a day." },
  { value = "watch", label = "Watchlist", tip = "Items you starred (here or in the app)." },
  { value = "alerts", label = "Alerts", tip = "Your price alerts (set them in the app's Market tab) and whether they've triggered." },
}

local function market() return (ns.Data() or {}).market or {} end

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

-- what an item costs now: live from the last full scan if there is one, else the app's data
function ns.PriceNow(id)
  local live = ns.ScanFor and ns.ScanFor(id, "home")
  local p = ns.Price(id)
  return {
    min = live and live.min or (p and p.min), qty = live and live.qty or nil, live = live and true or false,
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
  for _, r in ipairs(market().rows or {}) do add(r.item, r.name) end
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
  for _, r in ipairs(market().rows or {}) do rows[#rows + 1] = r end
  local keep, order
  if chip == "gainers" then
    keep, order = function(r) return (r.c24 or 0) > 0 end, function(a, b) return (a.c24 or 0) > (b.c24 or 0) end
  elseif chip == "losers" then
    keep, order = function(r) return (r.c24 or 0) < 0 end, function(a, b) return (a.c24 or 0) < (b.c24 or 0) end
  elseif chip == "sellers" then
    keep, order = function(r) return (r.spd or 0) > 0 end, function(a, b) return (a.spd or 0) > (b.spd or 0) end
  elseif chip == "watch" then
    keep, order = function(r) return ns.Watched(r.key) end, function(a, b) return a.name < b.name end
  else
    keep = function(r) return r.signals ~= nil end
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

-- alerts from the app, checked against live prices when there are any
function ns.AlertState(a)
  local id = tonumber((a.key or ""):match("^%d+"))
  local now = id and ns.PriceNow(id) or {}
  if a.kind == "below" then return now.min ~= nil and now.min <= a.value, now.min end
  if a.kind == "above" then return now.min ~= nil and now.min >= a.value, now.min end
  if a.kind == "supply_below" then return now.qty ~= nil and now.qty <= a.value, now.qty end
  return nil, nil
end

local ALERT_TEXT = { below = "cheapest at or under %s", above = "cheapest at or over %s", supply_below = "%s or fewer listed",
                     buy_signal = "a buy signal" }

local function alertRows()
  local rows = {}
  for _, a in ipairs(market().alerts or {}) do
    local hit, now = ns.AlertState(a)
    local id = tonumber((a.key or ""):match("^%d+"))
    local want = a.kind == "supply_below" and tostring(math.floor(a.value)) or ns.Money(a.value)
    local nowText = now and (a.kind == "supply_below" and (now .. " listed") or ns.Money(now)) or "-"
    rows[#rows + 1] = {
      left = a.name or ns.ItemName(id), item = id, key = a.key,
      right = hit and "|cff40ff40triggered|r" or (hit == false and "|cffaaaaaawaiting|r" or "|cffaaaaaain the app|r"),
      sub = string.format("when %s  -  now %s  -  %s", string.format(ALERT_TEXT[a.kind] or "%s", want), nowText,
        a.house == "blackwater" and "Blackwater" or "your faction AH"),
      alert = true,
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
  local now = ns.PriceNow(id)
  f.title:SetText(r.name or ns.ItemName(id))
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
  if r.median then extra[#extra + 1] = "usual price " .. ns.Money(r.median) end
  local vendor = ns.VendorPrice(id)
  if vendor and vendor > 0 then extra[#extra + 1] = "a merchant pays " .. ns.Money(vendor) end
  lines[#lines + 1] = table.concat(extra, "   ")
  for _, s in ipairs(r.signals or {}) do
    local c = s.tone == "buy" and "|cff40ff40" or (s.tone == "sell" and "|cffff9933" or "|cff9fd0ff")
    lines[#lines + 1] = c .. (s.text or "") .. "|r"
  end
  f.body:SetText(table.concat(lines, "\n"))
  f.spark:Set(r.spark)
  f.sparkLabel:SetText(r.spark and #r.spark > 1 and string.format("Price over the last %d days (each bar: one point; app data)",
    market().window_days or 7) or "No price history for this item in the app's data.")
  f.watch:SetText(ns.Watched(r.key or tostring(id)) and "Unwatch" or "Watch")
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
  page.detail = ns.OneLine(ns.Text(page, "GameFontHighlightSmall"))
  page.detail:SetPoint("TOPLEFT", 2, -60)
  page.detail:SetPoint("TOPRIGHT", -2, -60)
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
  f.title:SetPoint("TOPRIGHT", -200, -4)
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
  page.detailFrame = f
  page.hint = ns.Hint(page, "Click an item for its details and price history. Shift-click: add it to (or remove it from) your watchlist.")
end

local function refresh(page)
  page.chips:Update()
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
    list = alertRows()
    page.detail:SetText(#list > 0 and "Your price alerts. Set or change them in the app's Market tab; a full scan here checks them live."
      or "")
  else
    list = chipRows(chip)
    page.detail:SetText(string.format("%d item%s. Prices from the app's data%s.", #list, #list == 1 and "" or "s",
      ns.scan and ns.ScanFor and " (live where the last full scan has them)" or ""))
  end
  local rows = {}
  for i = 1, math.min(MAX_ROWS, #list) do
    local r = list[i]
    if r.alert then
      rows[#rows + 1] = { left = r.left, right = r.right, sub = r.sub, tip = r.item,
        onClick = function() showDetail(page, { item = r.item, key = r.key, name = r.left }) end }
    else
      local now = ns.PriceNow(r.item)
      local sub = {}
      if r.c24 then sub[#sub + 1] = "24h " .. pct(r.c24) end
      if now.spd and now.spd > 0 then sub[#sub + 1] = string.format("%g sold/day", now.spd) end
      if r.signals then sub[#sub + 1] = (r.signals[1].tone == "buy" and "|cff40ff40" or "|cff9fd0ff") .. (r.signals[1].text or "") .. "|r" end
      if #sub == 0 and now.mv then sub[#sub + 1] = "market value " .. ns.Money(now.mv) end
      rows[#rows + 1] = {
        left = (ns.Watched(r.key or tostring(r.item)) and "|cffffd700*|r " or "") .. (r.name or ns.ItemName(r.item)),
        right = now.min and ns.Money(now.min) or (r.price and ns.Money(r.price)) or "-",
        badge = now.live and "|cff40ff40live|r" or (now.proven and "|cff40ff40sales seen|r" or nil),
        sub = table.concat(sub, "  -  "),
        tip = r.item,
        onClick = function()
          if IsShiftKeyDown() then ns.ToggleWatch(r.key or tostring(r.item)) else showDetail(page, r) end
        end,
      }
    end
  end
  local empty = (#q >= 2 and "No item names match. (Only items the app has data for can be found.)")
    or (chip == "watch" and "Nothing on your watchlist yet. Shift-click any item to star it.")
    or (chip == "alerts" and "No price alerts yet. Set them in the app's Market tab (they show here after /reload).")
    or "Nothing here right now."
  page.list:Set(rows, empty)
end

-- after a full scan: say which alerts just triggered
ns.On("WGF_SCANNED", function()
  for _, a in ipairs(market().alerts or {}) do
    if a.house ~= "blackwater" then
      local hit, now = ns.AlertState(a)
      if hit then
        ns.Print(string.format("|cff40ff40Alert:|r %s is %s (now %s).", a.name or a.key,
          string.format(ALERT_TEXT[a.kind] or "%s", a.kind == "supply_below" and tostring(math.floor(a.value)) or ns.Money(a.value)),
          a.kind == "supply_below" and (now .. " listed") or ns.Money(now)))
      end
    end
  end
end)

ns.AddTab("market", "Market", build, refresh, 2.5)

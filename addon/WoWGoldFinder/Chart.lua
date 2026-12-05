-- WoW Gold Finder: price charts. Alt-click an item (in your bags, a chat link, the Market tab) for
-- its price history as candles (one per 3 hours) with units sold below, at your faction's auction
-- house, the other faction's and Blackwater; what's listed right now with quantities; and whether
-- it's worth selling at Blackwater. History comes from the app's hourly snapshots: the dates say
-- how old it is.
local ADDON, ns = ...
ns = ns or {}

local HOUSES = { "home", "other", "blackwater" }
local COLORS = { home = { 1, 0.82, 0 }, other = { 0.45, 0.65, 1 }, blackwater = { 0.3, 0.9, 0.8 } }
local DAY = 86400
local RANGES = { { value = DAY, label = "24h" }, { value = 3 * DAY, label = "3 days" }, { value = 7 * DAY, label = "7 days" },
                 { value = 30 * DAY, label = "30 days", tip = "Daily candles (your faction's house)." },
                 { value = 9999 * DAY, label = "All", tip = "Every day the app has, up to 90 days (daily candles, your faction's house)." } }
local LINES = {
  { key = "paid", label = "Avg paid", color = { 0.4, 1, 0.4 }, tip = "What buyers paid on average in each bar (from sales the app saw)." },
  { key = "min", label = "Cheapest", color = { 1, 0.5, 0.2 }, tip = "The cheapest listing in each bar." },
  { key = "sma", label = "Average", color = { 0.85, 0.6, 1 }, tip = "Moving average of the closing value (8 bars)." },
}
local BOOK_ROWS = 12

local function charts() return (ns.Data() or {}).charts or {} end

-------------------------------------------------------------------------------
-- the app's packed strings (base 36): plain Lua, tested outside the game
-------------------------------------------------------------------------------
local function b36(s) return tonumber(s, 36) end
-- signed (tonumber reads "-a" wrongly in base 36)
local function sb36(s)
  if not s or s == "" then return 0 end
  if s:sub(1, 1) == "-" then return -(tonumber(s:sub(2), 36) or 0) end
  return tonumber(s, 36) or 0
end

-- the app's candles -> {{t, o, h, l, c, v, m, p (avg paid), q (avg listed)}}, step. Packed form
-- "~t0;step;gap.close.cheapest.listed.sold.paid,..." (wowgold/addon.py pack_bars: close is the change
-- from the previous close, or "change:open-close:high-close:close-low"; cheapest = low minus the
-- cheapest listing; empty fields 0, an empty gap 1, an empty bar repeats the one before); the
-- older plain form "t0;step;i.o.h.l.c.v.m.p.q,..." still reads.
function ns.DecodeCandles(s)
  local out = {}
  if type(s) ~= "string" or s == "" then return out end
  if s:sub(1, 1) == "~" then
    local t0s, steps, body = s:match("^~([^;]*);([^;]*);(.*)$")
    local t0, step = b36(t0s or ""), b36(steps or "")
    if not t0 or not step then return out end
    local i, c, prev = -1, 0, nil
    for _, bar in ipairs(ns.Split(body, ",")) do
      if bar == "" then
        if prev then
          i = i + 1
          local b = {}
          for k, v in pairs(prev) do b[k] = v end
          b.t = t0 + i * step
          out[#out + 1] = b
        end
      else
        local f = ns.Split(bar, ".")
        i = i + ((f[1] or "") == "" and 1 or sb36(f[1]))
        local pr = ns.Split(f[2] or "", ":")
        c = c + sb36(pr[1])
        local o, h, l = c, c, c
        if pr[4] then o, h, l = c + sb36(pr[2]), c + sb36(pr[3]), c - sb36(pr[4]) end
        prev = { t = t0 + i * step, o = o, h = h, l = l, c = c, m = l - sb36(f[3]), q = sb36(f[4]), v = sb36(f[5]), p = sb36(f[6]) }
        out[#out + 1] = prev
      end
    end
    return out, step
  end
  local t0s, steps, body = s:match("^([^;]*);([^;]*);(.*)$")
  local t0, step = b36(t0s or ""), b36(steps or "")
  if not t0 or not step then return out end
  for _, bar in ipairs(ns.Split(body, ",")) do
    local p = ns.Split(bar, ".")
    local i = b36(p[1] or "")
    if i then
      out[#out + 1] = { t = t0 + i * step, o = b36(p[2]) or 0, h = b36(p[3]) or 0, l = b36(p[4]) or 0, c = b36(p[5]) or 0,
                        v = b36(p[6] or "0") or 0, m = b36(p[7] or "0") or 0, p = b36(p[8] or "0") or 0, q = b36(p[9] or "0") or 0 }
    end
  end
  return out, step
end

-- "price.qty,..." -> {{price, qty}}
function ns.DecodeBook(s)
  local out = {}
  for _, lv in ipairs(ns.Split(s or "", ",")) do
    local p, q = lv:match("^(%w+)%.(%w+)$")
    if p then out[#out + 1] = { b36(p), b36(q) } end
  end
  return out
end

-- simple moving average of the closing values over n bars (nil until there are n)
function ns.SMA(bars, n)
  local out, sum = {}, 0
  for i, b in ipairs(bars) do
    sum = sum + b.c
    if i > n then sum = sum - bars[i - n].c end
    out[i] = i >= n and sum / n or nil
  end
  return out
end

-- the hour of the day (local) when an item is usually cheapest and dearest, from the app's
-- profile (permille vs the surrounding day), or nil
function ns.HourExtremes(hp)
  if type(hp) ~= "table" then return nil end
  local lo, hi
  for h = 1, 24 do
    local v = hp[h]
    if v then
      if not lo or v < hp[lo] then lo = h end
      if not hi or v > hp[hi] then hi = h end
    end
  end
  if not lo then return nil end
  return lo - 1, hi - 1, hp[lo], hp[hi]
end

-- an item's chart from the app: {home/other/blackwater = {c, d, b, n, u, s, st, hp, hpm}, w = {t,
-- tone, units, hours, h, b, o}, sig = {{tone, text}}}, decoded from its packed string (wowgold/addon.py
-- pack_chart) the first time it's shown; nil if the app sent none
local HOUSE_ORDER = { "home", "other", "blackwater" }
local decoded = setmetatable({}, { __mode = "v" })
local function nums(s)
  if not s or s == "" then return nil end
  local out = {}
  for i, v in ipairs(ns.Split(s, ",")) do out[i] = tonumber(v) end
  return out
end
function ns.ChartEntry(key)
  local raw = (charts().items or {})[key]
  if type(raw) ~= "string" then return raw end
  local e = decoded[key]
  if e and e.raw == raw then return e end
  local f = ns.Split(raw, "\t")
  e = { raw = raw }
  for i, h in ipairs(HOUSE_ORDER) do
    if (f[i] or "") ~= "" then
      local x = ns.Split(f[i], "!")
      e[h] = { c = (x[1] or "") ~= "" and x[1] or nil, d = (x[2] or "") ~= "" and x[2] or nil, b = x[3] or "",
               n = tonumber(x[4] or "") or 0, u = tonumber(x[5] or "") or 0, s = nums(x[6]) or {}, st = nums(x[7]),
               hp = nums(x[8]), hpm = x[9] == "1" }
    end
  end
  if (f[4] or "") ~= "" then
    local x = ns.Split(f[4], "!")
    local t = f[5] or ""
    local shared = tonumber(t:match("^#(%d+)$") or "")  -- a verdict many items share: sent once (charts.vt)
    if shared then t = (charts().vt or {})[shared] or "" end
    e.w = { tone = x[1], units = tonumber(x[2] or ""), hours = tonumber(x[3] or ""), h = nums(x[4]) or {},
            b = nums(x[5]) or {}, o = tonumber(x[6] or ""), t = t }
  end
  if (f[6] or "") ~= "" then
    e.sig = {}
    for _, line in ipairs(ns.Split(f[6], "\n")) do
      local tone, text = line:match("^([^:]*):(.*)$")
      if tone then e.sig[#e.sig + 1] = { tone = tone ~= "" and tone or nil, text = text } end
    end
  end
  decoded[key] = e
  return e
end

-- the chart key the app uses for an item id (gear variants have their own keys)
function ns.ChartKey(id)
  local items = charts().items or {}
  local k = tostring(id)
  if items[k] then return k end
  for key in pairs(items) do if key:match("^(%d+)") == k then return key end end
  return k
end

if not CreateFrame then return end

-------------------------------------------------------------------------------
-- the window
-------------------------------------------------------------------------------
local f

local function enabled(h)
  local s = ns.db.settings.chartHouses
  if type(s) ~= "table" then return true end
  return s[h] ~= false
end

local function pool(owner, kind)
  owner.pools = owner.pools or {}
  local p = owner.pools[kind]
  if not p then p = { n = 0 } owner.pools[kind] = p end
  return p
end

local function take(owner, kind)
  local p = pool(owner, kind)
  p.n = p.n + 1
  local o = p[p.n]
  if not o then
    if kind == "line" and owner.CreateLine then o = owner:CreateLine(nil, "ARTWORK")
    else o = owner:CreateTexture(nil, "ARTWORK") end
    p[p.n] = o
  end
  if o.Show then o:Show() end
  return o
end

local function clear(owner)
  for _, p in pairs(owner.pools or {}) do
    for i = 1, #p do if p[i].Hide then p[i]:Hide() end end
    p.n = 0
  end
end

local function rect(owner, x, y, w, h, r, g, b, a)
  local t = take(owner, "tex")
  t:ClearAllPoints()
  t:SetPoint("BOTTOMLEFT", owner, "BOTTOMLEFT", x, y)
  t:SetSize(math.max(1, w), math.max(1, h))
  t:SetColorTexture(r, g, b, a or 1)
  return t
end

local function segment(owner, x1, y1, x2, y2, col)
  if owner.CreateLine then
    local l = take(owner, "line")
    l:SetStartPoint("BOTTOMLEFT", owner, x1, y1)
    l:SetEndPoint("BOTTOMLEFT", owner, x2, y2)
    if l.SetThickness then l:SetThickness(2) end
    l:SetColorTexture(col[1], col[2], col[3], 0.9)
  else
    rect(owner, x2 - 1.5, y2 - 1.5, 3, 3, col[1], col[2], col[3], 0.9)
  end
end

local function when(ts) return ts and date("%d %b %H:%M", ts) or "?" end

local function statText(h, c, label)
  local s = c.s or {}
  local ev = s[5] == 1 and "|cff40ff40sales seen|r" or (s[5] == 2 and "|cffff6060nobody bought|r" or "|cffaaaaaaunproven|r")
  return string.format("|cff%02x%02x%02x%s|r: value %s, cheapest %s, %d listed%s, %s",
    COLORS[h][1] * 255, COLORS[h][2] * 255, COLORS[h][3] * 255, label,
    s[1] and s[1] > 0 and ns.Money(s[1]) or "-", s[2] and s[2] > 0 and ns.Money(s[2]) or "-", c.u or 0,
    (s[3] or 0) > 0 and string.format(", %g sold a day, paid %s", s[3], s[4] and s[4] > 0 and ns.Money(s[4]) or "-") or "", ev)
end

local function lineOn(k)
  local s = ns.db.settings.chartLines
  if type(s) ~= "table" then return k == "paid" end
  return s[k] == true
end

local function draw()
  local c = f.chart
  clear(f.canvas)
  f.canvas.bars = nil
  local W, H = f.canvas:GetWidth(), f.canvas:GetHeight()
  if not W or W <= 0 then W, H = 480, 260 end
  local volH = math.floor(H * 0.2)
  local priceH = H - volH - 18
  if not c then
    f.empty:Show()
    for _, l in ipairs(f.axis) do l:SetText("") end
    return
  end
  f.empty:Hide()
  local range = ns.db.settings.chartRange or 7 * DAY
  local daily = range > 7 * DAY
  local series, step, newest = {}, nil, 0
  for _, h in ipairs(HOUSES) do
    local packed = c[h] and (daily and c[h].d or (not daily and c[h].c))
    if packed and enabled(h) then
      local bars, st = ns.DecodeCandles(packed)
      series[h] = bars
      step = step or st
      for _, b in ipairs(bars) do newest = math.max(newest, b.t) end
    end
  end
  if daily and not next(series) then
    f.empty:SetText("No daily history for this item yet: the app keeps one candle a day (your faction's house).")
    f.empty:Show()
    for _, l in ipairs(f.axis) do l:SetText("") end
    return
  end
  local listedVol = ns.db.settings.chartVol == "listed"
  step = step or (charts().step or 10800)
  local tmin = newest - range + step
  local lo, hi, vmax = math.huge, -math.huge, 0
  local main
  for _, h in ipairs(HOUSES) do
    local bars = series[h]
    if bars then
      main = main or h
      for _, b in ipairs(bars) do
        if b.t >= tmin then
          lo, hi = math.min(lo, b.l, lineOn("min") and b.m > 0 and b.m or b.l), math.max(hi, b.h, lineOn("paid") and b.p or 0)
          if h == main then vmax = math.max(vmax, listedVol and b.q or b.v) end
        end
      end
    end
  end
  -- "All": from the first bar
  local first
  for _, b in ipairs(series[main] or {}) do if not first or b.t < first then first = b.t end end
  if first and tmin < first then tmin = first end
  if not main or lo == math.huge then
    f.empty:SetText("No price history for this item in the chosen houses and range.")
    f.empty:Show()
    for _, l in ipairs(f.axis) do l:SetText("") end
    return
  end
  if hi <= lo then hi = lo + 1 end
  f.axis[2]:ClearAllPoints()
  f.axis[2]:SetPoint("BOTTOMRIGHT", f.canvas, "BOTTOMRIGHT", -2, volH + 20)
  local pad = (hi - lo) * 0.08
  lo, hi = math.max(0, lo - pad), hi + pad
  local slots = math.max(1, math.floor((newest - tmin) / step) + 1)
  local slotW = (W - 4) / slots
  local function X(t) return 2 + ((t - tmin) / step + 0.5) * slotW end
  local function Y(p) return volH + 18 + (p - lo) / (hi - lo) * priceH end
  -- grid
  for k = 0, 2 do rect(f.canvas, 0, Y(lo + (hi - lo) * k / 2), W, 1, 1, 1, 1, 0.06) end
  -- other houses: close-price lines
  for _, h in ipairs(HOUSES) do
    local bars = series[h]
    if bars and h ~= main then
      local px, py
      for _, b in ipairs(bars) do
        if b.t >= tmin then
          local x, y = X(b.t), Y(b.c)
          if px then segment(f.canvas, px, py, x, y, COLORS[h]) end
          px, py = x, y
        end
      end
    end
  end
  -- the main house: candles and volume (units sold, or units listed)
  f.canvas.bars = {}
  for _, b in ipairs(series[main]) do
    if b.t >= tmin then
      local x = X(b.t)
      local up = b.c >= b.o
      local r, g, bl = up and 0.25 or 1, up and 0.85 or 0.3, up and 0.35 or 0.3
      rect(f.canvas, x - 0.5, Y(b.l), 1, Y(b.h) - Y(b.l), r, g, bl, 0.9)
      local bw = math.max(1, slotW * 0.6)
      rect(f.canvas, x - bw / 2, Y(math.min(b.o, b.c)), bw, math.max(1, Y(math.max(b.o, b.c)) - Y(math.min(b.o, b.c))), r, g, bl, 1)
      local vol = listedVol and b.q or b.v
      if vmax > 0 and vol > 0 then
        rect(f.canvas, x - bw / 2, 0, bw, math.max(1, (volH - 2) * vol / vmax), listedVol and 0.45 or 0.6, 0.6, listedVol and 0.9 or 0.7, 0.55)
      end
      f.canvas.bars[#f.canvas.bars + 1] = { x = x, b = b }
    end
  end
  -- extra lines over the main house: what buyers paid, the cheapest listing, the moving average
  local sma = lineOn("sma") and ns.SMA(series[main], 8) or {}
  for _, ln in ipairs(LINES) do
    if lineOn(ln.key) then
      local px, py
      for i, b in ipairs(series[main]) do
        local v = (ln.key == "paid" and b.p) or (ln.key == "min" and b.m) or (ln.key == "sma" and sma[i]) or 0
        if b.t >= tmin and v and v > 0 then
          local x, y = X(b.t), Y(v)
          if px then segment(f.canvas, px, py, x, y, ln.color) else rect(f.canvas, x - 1.5, y - 1.5, 3, 3, ln.color[1], ln.color[2], ln.color[3], 0.9) end
          px, py = x, y
        elseif ln.key ~= "paid" then
          px, py = nil, nil
        end
      end
    end
  end
  f.axis[1]:SetText(ns.Money(hi))
  f.axis[2]:SetText(ns.Money(lo))
  f.axis[3]:SetText(when(tmin))
  f.axis[4]:SetText(when(newest))
  f.axis[5]:SetText(vmax > 0 and string.format("%s (%s): up to %d a bar", listedVol and "listed" or "sold", (charts().labels or {})[main] or main, math.floor(vmax + 0.5))
    or (listedVol and "nothing listed" or "no sales seen"))
  f.main = main
end

local function bookText(c)
  local h = ns.db.settings.chartBook or "home"
  local x = c and c[h]
  local label = (charts().labels or {})[h] or h
  if not x or not x.b or x.b == "" then return string.format("%s: nothing listed", label) end
  local lines = { string.format("Listed now at %s:", label), "|cffaaaaaaprice  x units  (units so far: cost)|r" }
  local cum, cost = 0, 0
  for i, l in ipairs(ns.DecodeBook(x.b)) do
    if i > BOOK_ROWS then break end
    cum, cost = cum + l[2], cost + l[1] * l[2]
    lines[#lines + 1] = string.format("%s  x%d  |cffaaaaaa(%d: %s)|r", ns.Money(l[1]), l[2], cum, ns.Money(cost))
  end
  if (x.n or 0) > BOOK_ROWS then lines[#lines + 1] = string.format("|cffaaaaaa+%d more prices, %d units in all|r", x.n - BOOK_ROWS, x.u or 0) end
  lines[#lines + 1] = string.format("|cffaaaaaasnapshot %s|r", when(charts().listings_ts))
  if h == "home" and ns.ScanFor then
    local live = ns.ScanFor(f.itemID, "home")
    if live then lines[#lines + 1] = string.format("|cff40ff40live scan: %s, %d listed|r", ns.Money(live.min), live.qty) end
  end
  return table.concat(lines, "\n")
end

-- "where to sell" as a small table: one line per house
function ns.WhereText(w, labels)
  if not w or not w.h then return "" end
  local lines = { string.format("|cffaaaaaaPosting %d at each house for %dh:  list at  -  sells  -  expect  -  sold a day  -  sales seen  -  listed now|r",
    w.units or 1, w.hours or 48) }
  for _, row in ipairs({ { "home", w.h }, { "blackwater", w.b } }) do
    local r = row[2]
    if r then
      lines[#lines + 1] = string.format("%s:  %s  -  %s  -  %s  -  %s  -  %s  -  %s", labels[row[1]] or row[1],
        r[1] and ns.Money(r[1]) or "no price", r[2] and string.format("%d%%", math.floor(r[2] * 100 + 0.5)) or "-",
        r[3] and ns.Money(r[3]) or "-", r[4] and string.format("%.1f", r[4]) or "-", tostring(r[5] or 0), tostring(r[6] or 0))
    end
  end
  if w.o then lines[#lines + 1] = string.format("|cffaaaaaa%s: market value %s (Blackwater's buyers are mostly the other faction).|r",
    labels.other or "Other faction", ns.Money(w.o)) end
  return table.concat(lines, "\n")
end

local function update()
  local c = f.chart
  for i, h in ipairs(HOUSES) do
    local b = f.houseButtons[i]
    local on = enabled(h)
    b:SetText(((charts().labels or {})[h] or h) .. (c and not c[h] and " (none)" or ""))
    if on then b:LockHighlight() else b:UnlockHighlight() end
    local fs = b.GetFontString and b:GetFontString()
    if fs then fs:SetTextColor(on and COLORS[h][1] or 0.5, on and COLORS[h][2] or 0.5, on and COLORS[h][3] or 0.5) end
  end
  f.range:Update()
  f.bookChoice:Update()
  f.vol:Update()
  for _, b in ipairs(f.lineButtons) do
    local on = lineOn(b.key)
    if on then b:LockHighlight() else b:UnlockHighlight() end
    local fs = b.GetFontString and b:GetFontString()
    if fs then fs:SetTextColor(on and b.color[1] or 0.5, on and b.color[2] or 0.5, on and b.color[3] or 0.5) end
  end
  f.watch:SetText(f.key and ns.Watched and ns.Watched(f.key) and "Unwatch" or "Watch")
  draw()
  local stats = {}
  if c then
    for _, h in ipairs(HOUSES) do if c[h] then stats[#stats + 1] = statText(h, c[h], (charts().labels or {})[h] or h) end end
  else
    local p = ns.Price(f.itemID)
    if p then stats[#stats + 1] = string.format("Your faction's house: value %s, cheapest %s, %s sold a day", ns.Money(p.mv), ns.Money(p.min), p.spd or 0) end
  end
  -- indicators for your faction's house (the app's item drawer)
  local hs = c and c.home and c.home.st
  if hs then
    local function pc(x) return x and string.format("%+.1f%%", x * 100) or "-" end
    stats[#stats + 1] = string.format("|cffaaaaaaYour faction's house, last %s:|r median %s, high %s, low %s, trend %s a day, RSI %s, volatility %s, 24h %s, 7 days %s",
      "7 days", ns.Money(hs[1]), ns.Money(hs[2]), ns.Money(hs[3]), pc(hs[4]), hs[5] and string.format("%.0f", hs[5]) or "-",
      hs[6] and string.format("%.1f%%", hs[6] * 100) or "-", pc(hs[7]), pc(hs[8]))
  end
  local lo, hi, lov, hiv = ns.HourExtremes(c and c.home and c.home.hp)
  if lo then
    stats[#stats + 1] = string.format("|cffaaaaaaTime of day:|r usually cheapest around %02d:00 (%+.1f%%), dearest around %02d:00 (%+.1f%%)%s",
      lo, lov / 10, hi, hiv / 10, c.home.hpm and "" or "  |cffaaaaaa(within normal noise)|r")
  end
  for _, sg in ipairs(c and c.sig or {}) do
    stats[#stats + 1] = (sg.tone == "buy" and "|cff40ff40" or (sg.tone == "sell" and "|cffff9933" or "|cff9fd0ff")) .. (sg.text or "") .. "|r"
  end
  f.stats:SetText(table.concat(stats, "\n"))
  local w = c and c.w
  local tone = w and w.tone
  f.verdict:SetText(w and ((tone == "good" and "|cff40ff40" or tone == "bad" and "|cffff6060" or "|cffffd700") .. w.t .. "|r") or "")
  f.where:SetText(ns.WhereText(w, charts().labels or {}))
  f.book:SetText(bookText(c))
  local r = (ns.Data() or {}).range
  f.when:SetText(r and r.from and string.format("History %s - %s from the auction house API (hourly snapshots)%s", when(r.from), when(r.to),
    (time() - (r.newest or r.to or 0)) > 2 * 3600 and "  |cffff9933not live|r" or "") or "")
end

local function build()
  f = ns.Panel("WoWGoldFinderChart", UIParent, 820, 600, "Price chart")
  f:SetPoint("CENTER", 80, 40)
  f:SetFrameStrata("DIALOG")
  ns.Movable(f, "chart")
  ns.CloseButton(f)
  table.insert(UISpecialFrames, "WoWGoldFinderChart")
  f.houseButtons = {}
  for i, h in ipairs(HOUSES) do
    local b = ns.Button(f, h, 130, function()
      ns.db.settings.chartHouses = type(ns.db.settings.chartHouses) == "table" and ns.db.settings.chartHouses or {}
      ns.db.settings.chartHouses[h] = not enabled(h)
      update()
    end)
    b:SetPoint("TOPLEFT", 12 + (i - 1) * 134, -32)
    f.houseButtons[i] = b
  end
  f.range = ns.Choice(f, "", RANGES, function() return ns.db.settings.chartRange or 7 * DAY end,
    function(v) ns.db.settings.chartRange = v update() end, 62)
  f.range:SetPoint("TOPLEFT", 430, -32)
  f.watch = ns.Button(f, "Watch", 70, function()
    if f.key and ns.ToggleWatch then ns.ToggleWatch(f.key) update() end
  end)
  f.watch:SetPoint("TOPRIGHT", -110, -8)
  f.alert = ns.Button(f, "Alert", 70, function()
    if f.itemID and ns.ShowMarketItem then ns.ShowMarketItem(f.itemID, f.key, true) end
  end)
  f.alert:SetPoint("TOPRIGHT", -34, -8)
  f.canvas = CreateFrame("Frame", nil, f)
  f.canvas:SetPoint("TOPLEFT", 12, -62)
  f.canvas:SetPoint("BOTTOMRIGHT", -232, 250)
  f.canvas.bg = f.canvas:CreateTexture(nil, "BACKGROUND")
  f.canvas.bg:SetAllPoints()
  f.canvas.bg:SetColorTexture(1, 1, 1, 0.03)
  f.empty = ns.Text(f.canvas, "GameFontHighlight")
  f.empty:SetPoint("TOPLEFT", 10, -10)
  f.empty:SetPoint("TOPRIGHT", -10, -10)
  f.axis = {}
  for i = 1, 5 do f.axis[i] = ns.OneLine(ns.Text(f.canvas, "GameFontDisableSmall")) end
  f.axis[1]:SetPoint("TOPRIGHT", -2, -2)
  f.axis[1]:SetJustifyH("RIGHT")
  f.axis[2]:SetJustifyH("RIGHT")
  f.axis[3]:SetPoint("TOPLEFT", f.canvas, "BOTTOMLEFT", 0, -2)
  f.axis[4]:SetPoint("TOPRIGHT", f.canvas, "BOTTOMRIGHT", 0, -2)
  f.axis[4]:SetJustifyH("RIGHT")
  f.axis[5]:SetPoint("BOTTOMLEFT", 4, 2)
  -- hover: the candle under the mouse
  f.canvas:EnableMouse(true)
  f.canvas:SetScript("OnLeave", function() GameTooltip:Hide() f.canvas.hoverIdx = nil end)
  f.canvas:SetScript("OnUpdate", function(self)
    if not self.bars or not self.IsMouseOver or not self:IsMouseOver() then return end
    local x = GetCursorPosition() / (self:GetEffectiveScale() or 1) - (self:GetLeft() or 0)
    local best, bd
    for i, e in ipairs(self.bars) do
      local d = math.abs(e.x - x)
      if not bd or d < bd then best, bd = i, d end
    end
    if not best or best == self.hoverIdx then return end
    self.hoverIdx = best
    local b = self.bars[best].b
    GameTooltip:SetOwner(self, "ANCHOR_CURSOR")
    GameTooltip:SetText(when(b.t), 1, 0.82, 0)
    GameTooltip:AddDoubleLine("Open / close", ns.Money(b.o) .. " / " .. ns.Money(b.c), 0.8, 0.8, 0.8, 1, 1, 1)
    GameTooltip:AddDoubleLine("High / low", ns.Money(b.h) .. " / " .. ns.Money(b.l), 0.8, 0.8, 0.8, 1, 1, 1)
    if b.m > 0 then GameTooltip:AddDoubleLine("Cheapest", ns.Money(b.m), 0.8, 0.8, 0.8, 1, 1, 1) end
    GameTooltip:AddDoubleLine("Units sold", tostring(b.v), 0.8, 0.8, 0.8, 1, 1, 1)
    if b.p > 0 then GameTooltip:AddDoubleLine("Buyers paid (avg)", ns.Money(b.p), 0.8, 0.8, 0.8, 1, 1, 1) end
    if b.q > 0 then GameTooltip:AddDoubleLine("Listed (avg)", tostring(b.q), 0.8, 0.8, 0.8, 1, 1, 1) end
    GameTooltip:Show()
  end)
  f.bookChoice = ns.Choice(f, "", {
    { value = "home", label = "Mine" }, { value = "other", label = "Other" }, { value = "blackwater", label = "Blackw." },
  }, function() return ns.db.settings.chartBook or "home" end, function(v) ns.db.settings.chartBook = v update() end, 70)
  f.bookChoice:SetPoint("TOPRIGHT", -14, -62)
  f.book = ns.Text(f, "GameFontHighlightSmall")
  f.book:SetPoint("TOPLEFT", f.canvas, "TOPRIGHT", 14, -28)
  f.book:SetPoint("TOPRIGHT", -12, -90)
  f.book:SetSpacing(2)
  -- under the chart: line toggles and sold/listed volume
  f.lineButtons = {}
  for i, ln in ipairs(LINES) do
    local b = ns.Button(f, ln.label, 80, function()
      ns.db.settings.chartLines = type(ns.db.settings.chartLines) == "table" and ns.db.settings.chartLines or { paid = true }
      ns.db.settings.chartLines[ln.key] = not lineOn(ln.key)
      update()
    end)
    b.key, b.color = ln.key, ln.color
    b:SetPoint("TOPLEFT", f.canvas, "BOTTOMLEFT", (i - 1) * 84, -18)
    b:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_TOP")
      GameTooltip:SetText(ln.label, 1, 0.82, 0)
      GameTooltip:AddLine(ln.tip, 1, 1, 1, true)
      GameTooltip:Show()
    end)
    b:SetScript("OnLeave", function() GameTooltip:Hide() end)
    f.lineButtons[i] = b
  end
  f.vol = ns.Choice(f, "Bars below:", {
    { value = "sold", label = "Sold", tip = "Units sold in each bar (sales the app saw)." },
    { value = "listed", label = "Listed", tip = "Units listed on average in each bar." },
  }, function() return ns.db.settings.chartVol or "sold" end, function(v) ns.db.settings.chartVol = v update() end, 60)
  f.vol:SetPoint("TOPLEFT", f.canvas, "BOTTOMLEFT", 3 * 84 + 90, -18)
  f.stats = ns.Text(f, "GameFontHighlightSmall")
  f.stats:SetPoint("TOPLEFT", f.canvas, "BOTTOMLEFT", 0, -46)
  f.stats:SetPoint("RIGHT", f, "RIGHT", -12, 0)
  f.stats:SetSpacing(2)
  f.where = ns.Text(f, "GameFontHighlightSmall")
  f.where:SetPoint("BOTTOMLEFT", 12, 48)
  f.where:SetPoint("BOTTOMRIGHT", -12, 48)
  f.where:SetSpacing(2)
  f.verdict = ns.Text(f, "GameFontHighlight")
  f.verdict:SetPoint("BOTTOMLEFT", 12, 24)
  f.verdict:SetPoint("BOTTOMRIGHT", -12, 24)
  f.when = ns.OneLine(ns.Text(f, "GameFontDisableSmall"))
  f.when:SetPoint("BOTTOMLEFT", 12, 8)
  f.when:SetPoint("BOTTOMRIGHT", -12, 8)
  f:Hide()
end

-- open the chart for an item key ("2589" or a gear variant "15305:b12736")
function ns.OpenChart(key, name)
  if not f then build() end
  key = tostring(key)
  local id = tonumber(key:match("^(%d+)"))
  f.itemID, f.key = id, key
  local items = charts().items or {}
  if not items[key] and id then key = ns.ChartKey(id) f.key = key end  -- another variant of the same item
  f.chart = ns.ChartEntry(key)
  f.title:SetText((name or ns.ItemName(id)) .. "  |cffaaaaaaprice chart|r")
  if not f.chart then
    f.empty:SetText("No price history for this item.")
  end
  f:Show()
  update()
end

function ns.ChartModifierDown()
  local mode = ns.db and ns.db.settings.chartKey or "alt"
  if mode == "off" then return false end
  local alt, ctrl, shift = IsAltKeyDown(), IsControlKeyDown and IsControlKeyDown(), IsShiftKeyDown()
  if mode == "ctrlalt" then return alt and ctrl and not shift end
  return alt and not ctrl and not shift
end

ns.On("WGF_READY", function()
  if hooksecurefunc and HandleModifiedItemClick then
    hooksecurefunc("HandleModifiedItemClick", function(link)
      if not ns.ChartModifierDown() then return end
      local id = type(link) == "string" and tonumber(link:match("item:(%d+)"))
      if id then ns.OpenChart(ns.ChartKey(id)) end
    end)
  end
end)

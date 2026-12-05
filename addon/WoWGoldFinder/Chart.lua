-- WoW Gold Finder: the item view. Alt-click an item (in your bags, a chat link) or click one in the
-- Market tab: what it costs at the three auction houses, its patterns, watch and alerts, and its price
-- history as candles of the timeframe you pick (1h, 3h, 12h, 1d, 3d, 1w; Auto picks one that shows
-- something) with units sold below: your faction's house as candles, the other faction's and
-- Blackwater as lines. What's listed right now, and whether it's worth selling at Blackwater. An item
-- with no prices in the last 60 days gets a card instead: when it was last listed, what a merchant
-- pays, who sells it, what crafting it costs and where it comes from.
local ADDON, ns = ...
ns = ns or {}

local HOUSES = { "home", "other", "blackwater" }
-- each auction house in its colour, like the app: Horde orange, Alliance blue, Blackwater pink
local COLORS = setmetatable({}, { __index = function(_, h) return ns.HouseColor(h) end })
local HOUR, DAY = 3600, 86400
local floor, max, min = math.floor, math.max, math.min
-- the timeframes (wowgold/charts.py TIMEFRAMES): base series (hourly or daily rows), base rows a
-- candle, candles shown, slot offset (weeks start on Tuesday, the reset: day 0 was a Thursday)
local TIMEFRAMES = {
  { key = "1h", base = "h", k = 1, n = 72, off = 0, span = "3 days", label = "1 hour" },
  { key = "3h", base = "h", k = 3, n = 56, off = 0, span = "7 days", label = "3 hours" },
  { key = "12h", base = "h", k = 12, n = 28, off = 0, span = "14 days", label = "12 hours" },
  { key = "1d", base = "d", k = 1, n = 30, off = 0, span = "30 days", label = "1 day (24h)" },
  { key = "3d", base = "d", k = 3, n = 20, off = 0, span = "60 days", label = "3 days" },
  { key = "1w", base = "d", k = 7, n = 8, off = 5, span = "8 weeks", label = "1 week (from the Tuesday reset)" },
}
ns.TIMEFRAMES = TIMEFRAMES
local TF = {}
for _, t in ipairs(TIMEFRAMES) do TF[t.key] = t end
local AUTO_MIN, AUTO_SHARE = 12, 3  -- Auto: the finest with 12 candles or more, a third of them moving or selling
local LINES = {
  { key = "paid", label = "Avg paid", color = { 0.4, 1, 0.4 }, tip = "What buyers paid on average in each candle (from sales the app saw)." },
  { key = "min", label = "Cheapest", color = { 0.58, 0.64, 0.72 }, tip = "The cheapest listing in each candle." },
  { key = "sma", label = "Average", color = { 0.85, 0.6, 1 }, tip = "Moving average of the closing value (8 candles)." },
}
local BOOK_ROWS = 12

local function charts() return (ns.Data() or {}).charts or {} end

-------------------------------------------------------------------------------
-- the app's packed strings: plain Lua, tested outside the game
-------------------------------------------------------------------------------
local function b36(s) return tonumber(s, 36) end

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

-- The price series ("E2", wowgold/charts.py): columns of base-45 numbers in a 90-character alphabet
-- (the last digit of a number from the second half), separated by spaces; deltas, runs of zeros once.
local MORE, LAST = {}, {}
do
  local n = 0
  for c = 33, 126 do
    if c ~= 34 and c ~= 91 and c ~= 92 and c ~= 93 then  -- not " [ \ ]
      n = n + 1
      if n <= 45 then MORE[c] = n - 1 else LAST[c] = n - 46 end
    end
  end
end
local byte = string.byte

local function uvs(s)
  local out, n, acc = {}, 0, 0
  s = s or ""
  for i = 1, #s do
    local b = byte(s, i)
    local d = LAST[b]
    if d then
      n = n + 1
      out[n] = acc * 45 + d
      acc = 0
    else
      acc = acc * 45 + (MORE[b] or 0)
    end
  end
  return out, n
end
local function unz(u) if u % 2 == 0 then return u / 2 end return -(u + 1) / 2 end
local function first(s) local u = uvs(s) return unz(u[1] or 0) end

-- a column of n values (running sums of the deltas when acc); a zero and a count = a run of zeros
local function column(s, n, acc)
  local u, nu = uvs(s)
  local out, k, a, i = {}, 0, 0, 1
  while i <= nu and k < n do
    local v = unz(u[i])
    if v == 0 then
      for _ = 1, (u[i + 1] or 0) + 1 do
        if k < n then k = k + 1 out[k] = acc and a or 0 end
      end
      i = i + 2
    else
      if acc then a = a + v else a = v end
      k = k + 1
      out[k] = a
      i = i + 1
    end
  end
  for j = k + 1, n do out[j] = acc and a or 0 end
  return out
end

-- runs: present, absent, present... from start -> the indexes present
local function indexes(start, s)
  local idx, k, i, present = {}, 0, start, true
  local r, nr = uvs(s)
  for j = 1, nr do
    if present then
      for x = i, i + r[j] - 1 do k = k + 1 idx[k] = x end
    end
    i = i + r[j]
    present = not present
  end
  return idx, k
end

-- the hourly series -> rows {i (hour), o, h, l, c, m (cheapest), q (listed), v (sold), pv (copper
-- paid)} by hour; an hour with sales but no listing is a row with no c. Lines only: close prices.
function ns.DecodeHourly(s, endH)
  local rows = {}
  if type(s) ~= "string" or s == "" then return rows end
  local f = ns.Split(s, " ")
  local idx, n = indexes(endH + first(f[1]), f[2])
  local c = column(f[3], n, true)
  if not f[4] then
    for j = 1, n do
      local x = c[j]
      rows[j] = { i = idx[j], o = x, h = x, l = x, c = x, m = 0, q = 0, v = 0, pv = 0 }
    end
    return rows
  end
  local sp, q = column(f[4], n, true), column(f[5], n, true)
  local byHour = {}
  for j = 1, n do
    local x = c[j]
    local r = { i = idx[j], o = x, h = x, l = x, c = x, m = x - sp[j], q = q[j], v = 0, pv = 0 }
    rows[j] = r
    byHour[idx[j]] = r
  end
  local u, nu = uvs(f[6])
  local at, j, k, extra = idx[1] or 0, 1, 1, false
  while k + 2 <= nu do
    at = at + unz(u[k])
    local units, dv = u[k + 1], unz(u[k + 2])
    k = k + 3
    while j < n and idx[j + 1] <= at do j = j + 1 end
    local r = byHour[at]
    if not r then
      r = { i = at, q = 0, v = 0, pv = 0 }
      byHour[at] = r
      rows[#rows + 1] = r
      extra = true
    end
    r.v = r.v + units
    r.pv = r.pv + units * ((c[j] or 0) + dv)
  end
  if extra then table.sort(rows, function(a, b) return a.i < b.i end) end
  return rows
end

-- ready-made candles (12h: k = 12) or daily rows (k = 1) -> rows indexed in hours or days
function ns.DecodeBars(s, endSlot, k)
  local rows = {}
  if type(s) ~= "string" or s == "" then return rows end
  local f = ns.Split(s, " ")
  local full = #f > 3
  local o0 = 0
  if full then
    o0 = first(f[1])
    table.remove(f, 1)
  end
  local idx, n = indexes(endSlot + first(f[1]), f[2])
  local c = column(f[3], n, true)
  if not full then
    for j = 1, n do
      local x = c[j]
      rows[j] = { i = idx[j] * k, o = x, h = x, l = x, c = x, m = 0, q = 0, v = 0, pv = 0 }
    end
    return rows
  end
  local hh, ll, mm = column(f[4], n, false), column(f[5], n, false), column(f[6], n, false)
  local q, v = column(f[7], n, true), column(f[8], n, false)
  local paid
  if f[9] then paid = uvs(f[9]) end
  local pi = 0
  for j = 1, n do
    local x = c[j]
    local pv = 0
    if paid and v[j] ~= 0 then
      pi = pi + 1
      pv = v[j] * (x + unz(paid[pi] or 0))
    end
    local lo = x - ll[j]
    rows[j] = { i = idx[j] * k, o = j == 1 and x + o0 or x, h = x + hh[j], l = lo, c = x, m = lo - mm[j], q = q[j],
                v = v[j], pv = pv }
  end
  return rows
end

-- candles of k rows (slot = (index - off) / k) from rows sorted by index: open = the close before it
-- (its own first open when nothing came before), high and low over its rows and its open, close =
-- its last, cheapest = the lowest listing, listed = the average, sold = the sum, paid = copper paid /
-- units sold; a slot with sales but no listing is a flat candle at the close before it
-- (wowgold/charts.py aggregate; the parity test checks they agree)
function ns.Aggregate(rows, k, off)
  off = off or 0
  local out, prev, cur = {}, nil, nil
  for _, r in ipairs(rows) do
    local s = floor((r.i - off) / k)
    if not cur or s ~= cur.s then
      cur = { s = s, o = prev, qs = 0, qn = 0, v = 0, pv = 0 }
      out[#out + 1] = cur
    end
    if r.c then
      if cur.o == nil then cur.o = r.o end
      if cur.c == nil then
        cur.h, cur.l = max(cur.o, r.h), min(cur.o, r.l)
      else
        cur.h, cur.l = max(cur.h, r.h), min(cur.l, r.l)
      end
      cur.c = r.c
      prev = r.c
      if r.m and r.m ~= 0 then cur.m = cur.m and min(cur.m, r.m) or r.m end
      cur.qs = cur.qs + r.q
      cur.qn = cur.qn + 1
    end
    cur.v = cur.v + r.v
    cur.pv = cur.pv + r.pv
  end
  local bars = {}
  for _, b in ipairs(out) do
    if b.c == nil and b.o ~= nil then b.c, b.h, b.l = b.o, b.o, b.o end
    if b.c ~= nil then
      bars[#bars + 1] = { s = b.s, o = b.o, h = b.h, l = b.l, c = b.c, m = b.m or 0, q = b.qn > 0 and b.qs / b.qn or 0,
                          v = b.v, p = b.v > 0 and b.pv / b.v or 0, n = b.qn }
    end
  end
  return bars
end

-- an item's chart from the app: {home/other/blackwater = {b, n, u, s, st, hp, hpm, last}, series =
-- {house = {hourly, 12h, daily}}, w = {t, tone, units, hours, h, b, o}, sig = {{tone, text}}}, decoded
-- from its packed string (wowgold/addon.py pack_chart) the first time it's shown; nil if none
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
  for i, h in ipairs(HOUSES) do
    if (f[i] or "") ~= "" then
      local x = ns.Split(f[i], "!")
      e[h] = { b = x[3] or "", n = tonumber(x[4] or "") or 0, u = tonumber(x[5] or "") or 0, s = nums(x[6]) or {},
               st = nums(x[7]), hp = nums(x[8]), hpm = x[9] == "1", last = nums(x[10]) }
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
  e.series = {}
  if charts().fmt == 2 then
    for i, h in ipairs(HOUSES) do
      if (f[6 + i] or "") ~= "" then e.series[h] = ns.Split(f[6 + i], "\n") end
    end
  end
  decoded[key] = e
  return e
end

-- one house's base rows: hourly (the 12h candles first) and daily
function ns.ChartRows(e, h)
  e._rows = e._rows or {}
  local x = e._rows[h]
  if x then return x.h, x.d end
  local C = charts()
  local sr = e.series and e.series[h]
  local hr, dr = {}, {}
  if sr and C.eh and C.ed then
    hr = ns.DecodeBars(sr[2], floor(C.eh / 12), 12)
    for _, r in ipairs(ns.DecodeHourly(sr[1], C.eh)) do hr[#hr + 1] = r end
    dr = ns.DecodeBars(sr[3], C.ed, 1)
  end
  e._rows[h] = { h = hr, d = dr }
  return hr, dr
end

-- one house's candles of a timeframe in its window (each with t, its start time), and the last slot
function ns.ChartCandles(e, h, key)
  local t = TF[key]
  e._tf = e._tf or {}
  local ck = h .. key
  if e._tf[ck] then return e._tf[ck], e._tf[ck].last end
  local C = charts()
  local hr, dr = ns.ChartRows(e, h)
  local unit = t.base == "h" and HOUR or DAY
  local last = floor(((t.base == "h" and C.eh or C.ed) or 0) - t.off) / t.k
  last = floor(last)
  local out = { last = last }
  for _, b in ipairs(ns.Aggregate(t.base == "h" and hr or dr, t.k, t.off)) do
    if b.s > last - t.n and b.s <= last then
      b.t = (b.s * t.k + t.off) * unit
      out[#out + 1] = b
    end
  end
  e._tf[ck] = out
  return out, last
end

-- the house whose candles Auto looks at: yours when it has prices, else the first that has
local function mainHouse(e)
  for _, h in ipairs(HOUSES) do
    local hr, dr = ns.ChartRows(e, h)
    if #hr > 0 or #dr > 0 then return h end
  end
  return nil
end

-- Auto: the finest timeframe with at least 12 candles of which a third move or sell; else the one
-- with the most candles (the finer on a tie); nil when there's nothing at all
function ns.ChartAuto(e)
  local h = e and mainHouse(e)
  if not h then return nil end
  local best, bestN
  for _, t in ipairs(TIMEFRAMES) do
    local bars = ns.ChartCandles(e, h, t.key)
    local mv = 0
    for _, b in ipairs(bars) do if b.h ~= b.l or b.v > 0 then mv = mv + 1 end end
    if #bars >= AUTO_MIN and mv * AUTO_SHARE >= #bars then return t.key end
    if #bars > 0 and (not bestN or #bars > bestN) then best, bestN = t.key, #bars end
  end
  return best
end

-- whether any house has a candle in a timeframe's window
function ns.ChartHas(e, key)
  if not e then return false end
  for _, h in ipairs(HOUSES) do
    if #(ns.ChartCandles(e, h, key)) > 0 then return true end
  end
  return false
end

-- the item index (wowgold/addon.py item_index): items the charts don't cover. Per item
-- "last listed (time,value,cheapest per house; ;-separated)|vendor (name,price)|craft (profession,
-- skill,cost)|world drop (lowest level)|containers (id,chance per 10000;...)|quests (name;...)|binds
-- when picked up (p)"
function ns.ItemInfo(id)
  local d = ns.Data()
  local raw = d and d.iteminfo and d.iteminfo[id]
  if type(raw) ~= "string" then return nil end
  local f = ns.Split(raw, "|")
  local info = { last = {} }
  for i, part in ipairs(ns.Split(f[1] or "", ";")) do info.last[HOUSES[i]] = nums(part) end
  local vn, vp = (f[2] or ""):match("^(.*),(%d+)$")
  if vn then info.vendor = { vn, tonumber(vp) } end
  local cp, cs, cc = (f[3] or ""):match("^(.*),(%d*),(%d+)$")
  if cp then info.craft = { cp, tonumber(cs), tonumber(cc) } end
  info.world = tonumber(f[4] or "")
  info.boxes = {}
  for _, b in ipairs(ns.Split(f[5] or "", ";")) do
    local bid, ch = b:match("^(%d+),(%d+)$")
    if bid then info.boxes[#info.boxes + 1] = { tonumber(bid), tonumber(ch) } end
  end
  info.quests = ns.Split(f[6] or "", ";")
  info.bop = f[7] == "p"
  return info
end

-- when a house last listed it: time, value (or nil). Listed now: the newest snapshot.
function ns.LastListed(id, e, h)
  local x = e and e[h]
  if x and (x.n or 0) > 0 then return charts().listings_ts, x.s and x.s[1] end
  local ts, v
  if e then
    local hr, dr = ns.ChartRows(e, h)
    for i = #hr, 1, -1 do
      if hr[i].c then ts, v = hr[i].i * HOUR, hr[i].c break end
    end
    local r = dr[#dr]
    if r and (not ts or r.i * DAY > ts) then ts, v = r.i * DAY, r.c end
  end
  if not ts and x and x.last then ts, v = x.last[1], x.last[2] end
  if not ts then
    local info = ns.ItemInfo(id)
    local l = info and info.last[h]
    if l then ts, v = l[1], l[2] end
  end
  return ts, v
end

-- the chart key the app uses for an item id (gear variants have their own keys)
function ns.ChartKey(id)
  local items = charts().items or {}
  local k = tostring(id)
  if items[k] then return k end
  for key in pairs(items) do if key:match("^(%d+)") == k then return key end end
  return k
end

-- creatures that drop an item, from the encyclopedia: {{npc, chance}}, likeliest first
local dropIndex
function ns.DroppedBy(id)
  local b = ns.Bestiary and ns.Bestiary()
  if not b then return {} end
  if not dropIndex or dropIndex.of ~= b then
    dropIndex = { of = b, by = {} }
    local pat = "^" .. string.rep("[^|]*|", 12) .. "([^|]*)"
    for npc, s in pairs(b.mobs) do
      local drops = type(s) == "string" and s:match(pat)
      if drops and drops ~= "" then
        for item, ch in drops:gmatch("(%d+)%.(%d+)[^;]*") do
          item = tonumber(item)
          local l = dropIndex.by[item]
          if not l then l = {} dropIndex.by[item] = l end
          l[#l + 1] = { npc, tonumber(ch) / 10000 }
        end
      end
    end
  end
  local out = dropIndex.by[id] or {}
  table.sort(out, function(a, c) return a[2] > c[2] end)
  return out
end

if not CreateFrame then return end

-------------------------------------------------------------------------------
-- the window
-------------------------------------------------------------------------------
local f
local MIN_W, MIN_H, FULL_MARGIN = 620, 480, 12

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
  t:SetSize(max(1, w), max(1, h))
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

-- a gap with no listing: a faint dotted line carrying the last close forward
local function carry(owner, x1, x2, y, col)
  local x = x1 + 2
  while x < x2 - 2 do
    rect(owner, x, y, 2, 1, col[1], col[2], col[3], 0.35)
    x = x + 5
  end
end

local function when(ts) return ts and date("%d %b %H:%M", ts) or "?" end
local function day(ts) return ts and date("!%d %b", ts) or "?" end

-- a candle's time span, in the timeframe's terms ("3 Dec 14:00-17:00", "3-5 Dec", "week of 3 Dec")
local function span(t, ts)
  if t.base == "h" then
    return date("%d %b %H:%M", ts) .. "-" .. date("%H:%M", ts + t.k * HOUR)
  end
  if t.k == 1 then return day(ts) end
  if t.k == 7 then return "week of " .. day(ts) end
  return day(ts) .. " - " .. day(ts + (t.k - 1) * DAY)
end

-- when it was last listed, as words ("3 Dec 14:00" for hours, "3 Dec" for days)
local function lastText(ts, v)
  if not ts then return nil end
  return string.format("last listed %s at %s", (ts % DAY == 0) and day(ts) or when(ts), v and ns.Money(v) or "?")
end

local function lineOn(k)
  local s = ns.db.settings.chartLines
  if type(s) ~= "table" then return k == "paid" end
  return s[k] == true
end

-- the timeframe shown: the one you picked when it has candles for this item, else Auto's
local function pickedTF()
  local p = ns.db.settings.chartTF
  if p and TF[p] and ns.ChartHas(f.chart, p) then return p, false end
  return ns.ChartAuto(f.chart), true
end

-- a one-line text that fits its width: parts left out from the end until it does
local function fit(fs, parts, width, keep)
  local n = #parts
  fs:SetText(table.concat(parts, "  -  "))
  while n > (keep or 1) and ns.StringWidth(fs) > width do
    n = n - 1
    fs:SetText(table.concat(parts, "  -  ", 1, n))
  end
end

local function colored(h, text)
  local c = COLORS[h]
  return string.format("|cff%02x%02x%02x%s|r", floor(c[1] * 255), floor(c[2] * 255), floor(c[3] * 255), text)
end

-- the header: a line a house: value, cheapest, sold a day, listed now (or when it was last listed)
local function houseParts(h)
  local c = f.chart
  local x = c and c[h]
  local id = f.itemID
  local parts = { colored(h, ns.HouseName(h)) }
  local now = (h ~= "other" and ns.PriceNow) and ns.PriceNow(id, h) or {}
  local s = x and x.s or {}
  local mv = now.mv or (s[1] and s[1] > 0 and s[1]) or nil
  local cheapest = now.min or (s[2] and s[2] > 0 and s[2]) or nil
  local listed = now.qty or (x and x.u) or 0
  if listed > 0 or (x and (x.n or 0) > 0) then
    parts[#parts + 1] = "value " .. (mv and ns.Money(mv) or "-")
    parts[#parts + 1] = "cheapest " .. (cheapest and ns.Money(cheapest) or "-")
    local spd = now.spd or s[3]
    parts[#parts + 1] = (spd and spd > 0) and string.format("%g sold a day", spd) or "no sales seen"
    parts[#parts + 1] = string.format("%d listed", listed)
  else
    local ts, v = ns.LastListed(id, c, h)
    parts[#parts + 1] = "-"
    parts[#parts + 1] = lastText(ts, v) or ("never listed" .. (charts().since and (" since " .. day(charts().since)) or ""))
  end
  return parts
end

local function houseTip(h)
  local c = f.chart
  local x = c and c[h]
  local s = x and x.s or {}
  local lines = { ns.HouseName(h) }
  local now = (h ~= "other" and ns.PriceNow) and ns.PriceNow(f.itemID, h) or {}
  if now.live then lines[#lines + 1] = ns.Tone("pos", string.format("live scan: cheapest %s, %d listed", ns.Money(now.min), now.qty or 0)) end
  if s[1] and s[1] > 0 then lines[#lines + 1] = "Value " .. ns.Money(s[1]) end
  if s[2] and s[2] > 0 then lines[#lines + 1] = string.format("Cheapest %s (%d listed at %d prices)", ns.Money(s[2]), x.u or 0, x.n or 0) end
  if s[3] and s[3] > 0 then lines[#lines + 1] = string.format("%g sold a day", s[3]) end
  if s[4] and s[4] > 0 then lines[#lines + 1] = "Buyers paid " .. ns.Money(s[4]) end
  if s[5] == 1 then lines[#lines + 1] = ns.Tone("pos", "Sales seen")
  elseif s[5] == 2 then lines[#lines + 1] = ns.Tone("neg", "Nobody bought it") end
  local r = f.row
  if h == "home" and r and r.c24 and ns.Pct then lines[#lines + 1] = "24h " .. ns.Pct(r.c24) end
  local ts, v = ns.LastListed(f.itemID, c, h)
  if not (x and (x.n or 0) > 0) then
    local t = lastText(ts, v)
    lines[#lines + 1] = t and (t:sub(1, 1):upper() .. t:sub(2)) or "Never listed in the app's data"
  end
  return lines
end

-- the card for an item with no prices in the last 60 days: why, and what else there is to know
local function cardLines()
  local id = f.itemID
  local out = {}
  local any = false
  for _, h in ipairs(HOUSES) do
    local ts, v = ns.LastListed(id, f.chart, h)
    if ts then
      any = true
      out[#out + 1] = { colored(h, ns.HouseName(h)) .. ": " .. lastText(ts, v) }
    end
  end
  if not any then
    out[#out + 1] = { "Never listed at any auction house" .. (charts().since and (" since " .. day(charts().since)) or "") }
  end
  local info = ns.ItemInfo(id) or {}
  local bind
  if C_Item and C_Item.GetItemInfo then
    local name, _, _, _, _, _, _, _, _, _, _, _, _, b = C_Item.GetItemInfo(id)
    if name then bind = b end
  end
  if bind == 1 or bind == 4 or info.bop then
    out[#out + 1] = { ns.Tone("caution", "Binds when picked up: can't be sold at the auction house") }
  end
  local vendor = ns.VendorPrice(id)
  if vendor and vendor > 0 then out[#out + 1] = { "A merchant pays " .. ns.Money(vendor) }
  elseif vendor == 0 then out[#out + 1] = { "Merchants won't buy it" } end
  if info.vendor then out[#out + 1] = { string.format("Sold by %s for %s", info.vendor[1], ns.Money(info.vendor[2])) } end
  if info.craft then
    out[#out + 1] = { string.format("Crafted (%s%s): costs %s at today's prices", info.craft[1],
      info.craft[2] and (" " .. info.craft[2]) or "", ns.Money(info.craft[3])) }
  end
  local drops = ns.DroppedBy(id)
  if #drops > 0 then
    local parts = { "Dropped by" }
    for i = 1, min(3, #drops) do
      local m = ns.Mob and ns.Mob(drops[i][1])
      local pct = drops[i][2] * 100
      parts[#parts + 1] = string.format("%s %s%%", m and m.name or ("creature " .. drops[i][1]),
        pct >= 10 and string.format("%.0f", pct) or string.format("%.1f", pct))
    end
    out[#out + 1] = parts
  end
  if info.world then out[#out + 1] = { string.format("World drop from level %d creatures", info.world) } end
  if #(info.boxes or {}) > 0 then
    local parts = { "Found in" }
    for _, b in ipairs(info.boxes) do parts[#parts + 1] = string.format("%s %.1f%%", ns.ItemName(b[1]), b[2] / 100) end
    out[#out + 1] = parts
  end
  if #(info.quests or {}) > 0 then
    local parts = { "Quest reward" }
    for _, q in ipairs(info.quests) do parts[#parts + 1] = q end
    out[#out + 1] = parts
  end
  return out
end

-- the chart (or the card)
local function draw()
  local c = f.chart
  clear(f.canvas)
  f.canvas.slots = nil
  for _, l in ipairs(f.axis) do l:SetText("") end
  for _, l in ipairs(f.cardLines) do l:SetText("") l:Hide() end
  f.empty:Hide()
  local W, H = f.canvas:GetWidth(), f.canvas:GetHeight()
  if not W or W <= 0 then W, H = 480, 260 end
  local key = f.tfKey
  local t = key and TF[key]
  if not t then
    -- nothing in 60 days (or never listed): the card
    local lines = cardLines()
    local room = max(1, floor((H - 16) / 16))
    for i, parts in ipairs(lines) do
      local fs = f.cardLines[i]
      if fs and i <= room then
        fs:Show()
        fs:SetWidth(W - 20)
        if #parts == 1 then fs:SetText(parts[1]) else
          local n = #parts
          fs:SetText(parts[1] .. ": " .. table.concat(parts, ", ", 2, n))
          while n > 2 and ns.StringWidth(fs) > W - 20 do
            n = n - 1
            fs:SetText(parts[1] .. ": " .. table.concat(parts, ", ", 2, n))
          end
        end
      end
    end
    return
  end
  local volH = floor(H * 0.2)
  local priceH = H - volH - 18
  local series, last = {}, nil
  for _, h in ipairs(HOUSES) do
    if enabled(h) then
      local bars, l = ns.ChartCandles(c, h, key)
      series[h] = bars
      last = l
    end
  end
  last = last or 0
  local firstSlot = last - t.n + 1
  local home = series.home or {}
  local listedVol = ns.db.settings.chartVol == "listed"
  local lo, hi, vmax = math.huge, -math.huge, 0
  for _, h in ipairs(HOUSES) do
    for _, b in ipairs(series[h] or {}) do
      if h == "home" then
        lo, hi = min(lo, b.l, lineOn("min") and b.m > 0 and b.m or b.l), max(hi, b.h, lineOn("paid") and b.p or 0)
        vmax = max(vmax, listedVol and b.q or b.v)
      else
        lo, hi = min(lo, b.c), max(hi, b.c)
      end
    end
  end
  if lo == math.huge then
    f.empty:SetText("Nothing listed in the last " .. t.span .. " at the auction houses shown.")
    f.empty:Show()
    return
  end
  if hi <= lo then hi = lo + 1 end
  f.axis[2]:ClearAllPoints()
  f.axis[2]:SetPoint("BOTTOMRIGHT", f.canvas, "BOTTOMRIGHT", -2, volH + 20)
  local pad = (hi - lo) * 0.08
  lo, hi = max(0, lo - pad), hi + pad
  local slotW = (W - 4) / t.n
  local function X(s) return 2 + (s - firstSlot + 0.5) * slotW end
  local function Y(p) return volH + 18 + (p - lo) / (hi - lo) * priceH end
  for k = 0, 2 do rect(f.canvas, 0, Y(lo + (hi - lo) * k / 2), W, 1, 1, 1, 1, 0.06) end
  local slots = {}
  local function slotOf(s)
    local x = slots[s]
    if not x then x = { s = s, x = X(s), lines = {} } slots[s] = x end
    return x
  end
  -- the other houses: close-price lines (dotted where nothing was listed)
  for _, h in ipairs(HOUSES) do
    local bars = series[h]
    if bars and h ~= "home" then
      local prev
      for _, b in ipairs(bars) do
        local x, y = X(b.s), Y(b.c)
        if prev then
          if b.s == prev.s + 1 then segment(f.canvas, X(prev.s), Y(prev.c), x, y, COLORS[h])
          else carry(f.canvas, X(prev.s), x, Y(prev.c), COLORS[h]) end
        else
          rect(f.canvas, x - 1.5, y - 1.5, 3, 3, COLORS[h][1], COLORS[h][2], COLORS[h][3], 0.9)
        end
        slotOf(b.s).lines[h] = b.c
        prev = b
      end
    end
  end
  -- your faction's house: candles and volume (units sold, or units listed) under them
  local bw = max(1, slotW * 0.6)
  local prev
  for _, b in ipairs(home) do
    local x = X(b.s)
    if prev and b.s > prev.s + 1 then carry(f.canvas, X(prev.s), x, Y(prev.c), { 1, 1, 1 }) end
    local up = b.c >= b.o
    local r, g, bl = up and 0.25 or 1, up and 0.85 or 0.3, up and 0.35 or 0.3
    rect(f.canvas, x - 0.5, Y(b.l), 1, Y(b.h) - Y(b.l), r, g, bl, 0.9)
    rect(f.canvas, x - bw / 2, Y(min(b.o, b.c)), bw, max(1, Y(max(b.o, b.c)) - Y(min(b.o, b.c))), r, g, bl, 1)
    local vol = listedVol and b.q or b.v
    if vmax > 0 and vol > 0 then
      rect(f.canvas, x - bw / 2, 0, bw, max(1, (volH - 2) * vol / vmax), listedVol and 0.45 or 0.6, 0.6, listedVol and 0.9 or 0.7, 0.55)
    end
    slotOf(b.s).b = b
    prev = b
  end
  if prev and prev.s < last then carry(f.canvas, X(prev.s), X(last), Y(prev.c), { 1, 1, 1 }) end
  -- extra lines over your house: what buyers paid, the cheapest listing, the moving average
  local sma = lineOn("sma") and ns.SMA(home, 8) or {}
  for _, ln in ipairs(LINES) do
    if lineOn(ln.key) then
      local px, py
      for i, b in ipairs(home) do
        local v = (ln.key == "paid" and b.p) or (ln.key == "min" and b.m) or (ln.key == "sma" and sma[i]) or 0
        if v and v > 0 then
          local x, y = X(b.s), Y(v)
          if px then segment(f.canvas, px, py, x, y, ln.color) else rect(f.canvas, x - 1.5, y - 1.5, 3, 3, ln.color[1], ln.color[2], ln.color[3], 0.9) end
          px, py = x, y
        elseif ln.key ~= "paid" then
          px, py = nil, nil
        end
      end
    end
  end
  local list = {}
  for _, x in pairs(slots) do list[#list + 1] = x end
  table.sort(list, function(a, b) return a.s < b.s end)
  f.canvas.slots = list
  f.canvas.tf = t
  local unit = t.base == "h" and HOUR or DAY
  f.axis[1]:SetText(ns.Money(hi))
  f.axis[2]:SetText(ns.Money(lo))
  f.axis[3]:SetText(t.base == "h" and when((firstSlot * t.k + t.off) * unit) or day((firstSlot * t.k + t.off) * unit))
  f.axis[4]:SetText(t.base == "h" and when((last + 1) * t.k * unit) or day((last * t.k + t.off) * unit))
  f.axis[5]:SetText(#home == 0 and "" or (vmax > 0 and string.format("%s (%s): up to %d a candle", listedVol and "listed" or "sold",
    ns.HouseName("home"), floor(vmax + 0.5)) or (listedVol and "nothing listed" or "no sales seen")))
end

local function bookText(c, rows)
  local h = ns.db.settings.chartBook or "home"
  local x = c and c[h]
  local label = ns.HouseName(h)
  if not x or not x.b or x.b == "" then
    local ts, v = ns.LastListed(f.itemID, c, h)
    return string.format("%s: nothing listed%s", label, ts and ("\n" .. ns.Tone("neutral", lastText(ts, v))) or "")
  end
  local lines = { string.format("Listed now at %s:", label), ns.Tone("neutral", "price x units (so far: cost)") }
  local cum, cost = 0, 0
  for i, l in ipairs(ns.DecodeBook(x.b)) do
    if i > rows then break end
    cum, cost = cum + l[2], cost + l[1] * l[2]
    lines[#lines + 1] = string.format("%s x%d %s", ns.Money(l[1]), l[2], ns.Tone("neutral", string.format("(%d: %s)", cum, ns.Money(cost))))
  end
  if (x.n or 0) > rows then lines[#lines + 1] = string.format("|cffaaaaaa+%d more prices, %d units in all|r", x.n - rows, x.u or 0) end
  lines[#lines + 1] = string.format("|cffaaaaaasnapshot %s|r", when(charts().listings_ts))
  if h == "home" and ns.ScanFor then
    local live = ns.ScanFor(f.itemID, "home")
    if live then lines[#lines + 1] = ns.Tone("pos", string.format("live scan: %s, %d listed", ns.Money(live.min), live.qty)) end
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
        r[1] and ns.Money(r[1]) or "no price", r[2] and string.format("%d%%", floor(r[2] * 100 + 0.5)) or "-",
        r[3] and ns.Money(r[3]) or "-", r[4] and string.format("%.1f", r[4]) or "-", tostring(r[5] or 0), tostring(r[6] or 0))
    end
  end
  if w.o then lines[#lines + 1] = string.format("|cffaaaaaa%s: market value %s (Blackwater's buyers are mostly the other faction).|r",
    labels.other or "Other faction", ns.Money(w.o)) end
  return table.concat(lines, "\n")
end

-- the auction houses by name, the same everywhere in the addon ("Horde AH", "Alliance AH", "Blackwater")
local function houseLabel(h) return ns.HouseName(h) end

local function statText(h, c, label)
  local s = c.s or {}
  local ev = s[5] == 1 and ns.Tone("pos", "sales seen") or (s[5] == 2 and ns.Tone("neg", "nobody bought") or ns.Tone("neutral", "unproven"))
  return string.format("%s: value %s, cheapest %s, %d listed%s, %s", colored(h, label),
    s[1] and s[1] > 0 and ns.Money(s[1]) or "-", s[2] and s[2] > 0 and ns.Money(s[2]) or "-", c.u or 0,
    (s[3] or 0) > 0 and string.format(", %g sold a day, paid %s", s[3], s[4] and s[4] > 0 and ns.Money(s[4]) or "-") or "", ev)
end

-- the patterns this item shows (the Market's row: with what to do and how often it worked), else
-- the chart's own pattern notes
local function patternLines(c)
  local out = {}
  local r = f.row
  for _, s in ipairs(r and r.signals or {}) do
    if #out >= 6 then break end
    out[#out + 1] = ns.Tone(s.tone == "buy" and "pos" or (s.tone == "sell" and "caution" or "neutral"), s.text or "")
    local opp = ns.SignalOpportunity and ns.SignalOpportunity(s)
    if opp then out[#out + 1] = "    " .. opp end
    local tr = s.type and ns.TrackText and ns.TrackText(s.type)
    if tr then out[#out + 1] = "    " .. ns.Tone("neutral", tr) end
  end
  if #out == 0 then
    for _, sg in ipairs(c and c.sig or {}) do
      out[#out + 1] = ns.Tone(sg.tone == "buy" and "pos" or (sg.tone == "sell" and "caution" or "neutral"), sg.text or "")
    end
  end
  return out
end

-- "More numbers": indicators, the usual price, time of day, each house's numbers
function ns.ChartMoreLines()
  if not f then return nil end
  local c = f.chart
  local lines = { "More numbers" }
  local r = f.row
  local extra = {}
  if r and r.c7 and ns.Pct then extra[#extra + 1] = "7 days " .. ns.Pct(r.c7) end
  if r and r.median then extra[#extra + 1] = "usual price " .. ns.Money(r.median) .. (r.vsmed and ns.Pct and (" (now " .. ns.Pct(r.vsmed) .. ")") or "") end
  if r and r.rsi then extra[#extra + 1] = string.format("RSI %.0f", r.rsi) end
  if #extra > 0 then lines[#lines + 1] = table.concat(extra, ",  ") end
  local hs = c and c.home and c.home.st
  if hs then
    local function pc(x) return x and string.format("%+.1f%%", x * 100) or "-" end
    lines[#lines + 1] = string.format("%s, last 7 days: median %s, high %s, low %s, trend %s a day, RSI %s, volatility %s, 24h %s, 7 days %s",
      houseLabel("home"), ns.Money(hs[1]), ns.Money(hs[2]), ns.Money(hs[3]), pc(hs[4]), hs[5] and string.format("%.0f", hs[5]) or "-",
      hs[6] and string.format("%.1f%%", hs[6] * 100) or "-", pc(hs[7]), pc(hs[8]))
  end
  local lo, hi, lov, hiv = ns.HourExtremes(c and c.home and c.home.hp)
  if lo then
    lines[#lines + 1] = string.format("Time of day: usually cheapest around %02d:00 (%+.1f%%), dearest around %02d:00 (%+.1f%%)%s",
      lo, lov / 10, hi, hiv / 10, c.home.hpm and "" or " (within normal noise)")
  end
  if c then
    for _, h in ipairs(HOUSES) do if c[h] and (c[h].n or 0) > 0 then lines[#lines + 1] = statText(h, c[h], houseLabel(h)) end end
  end
  local vendor = f.itemID and ns.VendorPrice(f.itemID)
  if vendor and vendor > 0 then lines[#lines + 1] = "A merchant pays " .. ns.Money(vendor) end
  if #lines == 1 then lines[#lines + 1] = "Nothing more for this item in the app's data yet." end
  return lines
end

-- the alert editor covers the bottom of the window while it's open
local function showBottom(on)
  for _, w in ipairs({ f.stats, f.where, f.verdict, f.when }) do w:SetShown(on) end
end

-- what fits under the chart at this height: lines of patterns
local function statLines()
  return max(2, min(6, floor((f:GetHeight() - MIN_H) / 30) + 3))
end

local update

-- lays the window out for its size (resizable, and fullscreen)
local function layout()
  local W, H = f:GetWidth(), f:GetHeight()
  -- the toolbar: houses on the left, the timeframes on the right (on a row of their own when narrow)
  local housesW = ns.StringWidth(f.housesLabel) + 8
  for _, b in ipairs(f.houseButtons) do housesW = housesW + b:GetWidth() + 4 end
  local tfW = f.tf:FitWidth(W - 24)
  local top = -98
  f.tf:ClearAllPoints()
  if housesW + tfW + 24 > W - 24 then
    f.tf:SetPoint("TOPLEFT", f, "TOPLEFT", 12, -100)
    top = -124
  else
    f.tf:SetPoint("TOPLEFT", f, "TOPLEFT", W - 12 - tfW, -76)
  end
  -- the bottom: when (1 line), the verdict (2), where to sell (4), the patterns (2-6), the lines row
  local rows = statLines()
  f.stats:SetMaxLines(rows)
  local bottom = 8 + 14 + 4 + 2 * 14 + 6 + 4 * 15 + 8 + rows * 15 + 46
  f.canvas:ClearAllPoints()
  f.canvas:SetPoint("TOPLEFT", f, "TOPLEFT", 12, top)
  f.canvas:SetPoint("BOTTOMRIGHT", f, "BOTTOMRIGHT", -232, bottom)
  f.bookRows = max(2, min(BOOK_ROWS, floor((H + top - bottom - 28 - 48) / 15)))
  for i, fs in ipairs(f.hdr) do fs:SetWidth(W - 24 - (i == 1 and 0 or 0)) end
end

update = function()
  local c = f.chart
  for i, h in ipairs(HOUSES) do
    local b = f.houseButtons[i]
    b:SetLabel(houseLabel(h))
    b:Update()
    local col = COLORS[h]
    b.swatch:SetColorTexture(col[1], col[2], col[3], 1)
  end
  layout()
  local key, auto = pickedTF()
  f.tfKey, f.tfAuto = key, auto
  f.tf:Update()
  for _, b in ipairs(f.tf.buttons) do
    if b.value ~= "auto" and not ns.ChartHas(c, b.value) then ns.SetButtonColor(b, 0.32, 0.32, 0.32) end
  end
  for _, b in ipairs(f.bookChoice.buttons) do f.bookChoice:SetLabel(b.value, houseLabel(b.value)) end
  f.bookChoice:Update()
  f.vol:Update()
  for _, b in ipairs(f.lineButtons) do b:Update() end
  local watched = f.key and ns.Watched and ns.Watched(f.key)
  f.watch:SetAction(watched and "watch" or "watchOff")
  f.watch:SetPressed(watched)
  for i, h in ipairs(HOUSES) do fit(f.hdr[i], houseParts(h), f:GetWidth() - 24, 2) end
  draw()
  local stats = patternLines(c)
  if #stats == 0 and c then
    for _, h in ipairs(HOUSES) do if c[h] and (c[h].n or 0) > 0 then stats[#stats + 1] = statText(h, c[h], houseLabel(h)) end end
  end
  while #stats > statLines() do table.remove(stats) end
  f.stats:SetText(table.concat(stats, "\n"))
  local w = c and c.w
  local tone = w and w.tone
  f.verdict:SetText(w and ns.Tone(tone == "good" and "pos" or tone == "bad" and "neg" or "neutral", w.t) or "")
  f.where:SetText(ns.WhereText(w, setmetatable({}, { __index = function(_, k) return houseLabel(k) end })))
  f.book:SetText(bookText(c, f.bookRows or BOOK_ROWS))
  local r = (ns.Data() or {}).range
  f.when:SetText(r and r.from and string.format("History %s - %s from the auction house API (hourly snapshots)%s", when(r.from), when(r.to),
    (time() - (r.newest or r.to or 0)) > 2 * 3600 and ("  " .. ns.Tone("caution", "not live")) or "") or "")
end

-- fullscreen: the item view fills the screen and goes back to the size and place it had
local function setFull(on)
  on = on and true or false
  f.fullscreen = on
  ns.db.settings.chartFull = on or nil
  local sw, sh = UIParent:GetWidth() or 0, UIParent:GetHeight() or 0
  if on then
    if not f.windowed then f.windowed = { f:GetWidth(), f:GetHeight() } end
    local w, h = max(MIN_W, floor(sw - 2 * FULL_MARGIN)), max(MIN_H, floor(sh - 2 * FULL_MARGIN))
    if f.SetResizeBounds then f:SetResizeBounds(MIN_W, MIN_H, max(w, MIN_W), max(h, MIN_H)) end
    f:ClearAllPoints()
    f:SetPoint("CENTER", UIParent, "CENTER", 0, 0)
    f:SetSize(w, h)
    if f.grip then f.grip:Hide() end
  else
    if f.SetResizeBounds then f:SetResizeBounds(MIN_W, MIN_H, max(MIN_W, sw), max(MIN_H, sh)) end
    local size = f.windowed or ns.db.settings.size_chart
    f.windowed = nil
    local w, h = f.defaultW, f.defaultH
    if type(size) == "table" and size[1] and size[2] then w, h = max(MIN_W, size[1]), max(MIN_H, size[2]) end
    f:ClearAllPoints()
    local pos = ns.db.settings.pos_chart
    if pos then f:SetPoint(pos[1], UIParent, pos[2], pos[3], pos[4]) else f:SetPoint("CENTER", 80, 40) end
    f:SetSize(w, h)
    if f.grip then f.grip:Show() end
  end
  f.full:SetAction(on and "window" or "fullscreen")
  if f:IsShown() then update() else layout() end
end
function ns.ChartFullscreen(on)
  if not f then return end
  setFull(on)
end

local function hoverCandle(self)
  if not self.slots or not self.IsMouseOver or not self:IsMouseOver() then return end
  local x = GetCursorPosition() / (self:GetEffectiveScale() or 1) - (self:GetLeft() or 0)
  local best, bd
  for i, e in ipairs(self.slots) do
    local d = math.abs(e.x - x)
    if not bd or d < bd then best, bd = i, d end
  end
  if not best or best == self.hoverIdx then return end
  self.hoverIdx = best
  local e = self.slots[best]
  local t = self.tf
  local unit = t.base == "h" and HOUR or DAY
  GameTooltip:SetOwner(self, "ANCHOR_CURSOR")
  GameTooltip:SetText(span(t, (e.s * t.k + t.off) * unit), 1, 0.82, 0)
  local b = e.b
  local function row(label, value) GameTooltip:AddDoubleLine(label, value, 0.8, 0.8, 0.8, 1, 1, 1) end
  if b then
    row("Open / close", ns.Money(b.o) .. " / " .. ns.Money(b.c))
    row("High / low", ns.Money(b.h) .. " / " .. ns.Money(b.l))
    if b.m > 0 then row("Cheapest", ns.Money(b.m)) end
    row("Units sold", tostring(b.v))
    if b.p > 0 then row("Buyers paid (avg)", ns.Money(b.p)) end
    if b.q > 0 then row("Listed (avg)", tostring(floor(b.q + 0.5))) end
  end
  for _, h in ipairs(HOUSES) do
    if e.lines[h] then GameTooltip:AddDoubleLine(ns.HouseName(h) .. " close", ns.Money(e.lines[h]), COLORS[h][1], COLORS[h][2], COLORS[h][3], 1, 1, 1) end
  end
  GameTooltip:Show()
end

local function build()
  f = ns.Panel("WoWGoldFinderChart", UIParent, 820, 600, "Price chart")
  f.defaultW, f.defaultH = 820, 600
  f:SetPoint("CENTER", 80, 40)
  f:SetFrameStrata("DIALOG")
  ns.Movable(f, "chart")
  ns.CloseButton(f)
  table.insert(UISpecialFrames, "WoWGoldFinderChart")
  -- header: the item's name; Find at AH, watch, alert, fullscreen on the right
  f.full = ns.IconButton(f, "fullscreen", function()
    return f.fullscreen and { "Back to the window", "The item view goes back to the size and place it had." }
      or { "Fullscreen", "The item view fills the screen. Click again to go back." }
  end, function() setFull(not f.fullscreen) end, 22)
  f.full:SetPoint("TOPRIGHT", -34, -6)
  f.alert = ns.IconButton(f, "alert", { "Price alert", "Get told when this item gets cheap, dear, scarce or shows a buy pattern. "
    .. "The app checks every hour; you see it here and at login." }, function()
    if f.itemID then
      showBottom(false)
      f.editor:Open()
    end
  end, 22)
  f.alert:SetPoint("RIGHT", f.full, "LEFT", -4, 0)
  f.watch = ns.IconButton(f, "watchOff", function()
    local on = f.key and ns.Watched and ns.Watched(f.key)
    return { on and "Watching" or "Watch", on and "On your watchlist (the app's Market tab too). Click: stop watching."
      or "Add it to your watchlist (the app's Market tab too)." }
  end, function()
    if f.key and ns.ToggleWatch then ns.ToggleWatch(f.key) update() end
  end, 22)
  f.watch:SetPoint("RIGHT", f.alert, "LEFT", -4, 0)
  f.find = ns.Button(f, "Find at AH", nil, function()
    if f.itemID and ns.AtAH and ns.AtAH() and ns.SearchAH then ns.SearchAH(f.itemID) else ns.Print("Open an auction house to search for it.") end
  end, { tip = { "Find at AH", "Searches the auction house for this item (when one is open)." } })
  f.find:SetPoint("RIGHT", f.watch, "LEFT", -8, 0)
  ns.OneLine(f.title)
  f.title:SetPoint("RIGHT", f.find, "LEFT", -8, 0)
  -- the three auction houses, a line each (hover: the rest of its numbers)
  f.hdr = {}
  for i, h in ipairs(HOUSES) do
    local fs = ns.OneLine(ns.Text(f, "GameFontHighlightSmall"))
    fs:SetPoint("TOPLEFT", f, "TOPLEFT", 12, -34 - (i - 1) * 14)
    f.hdr[i] = fs
    local hover = CreateFrame("Frame", nil, f)
    hover:SetPoint("TOPLEFT", fs, "TOPLEFT", 0, 0)
    hover:SetPoint("BOTTOMRIGHT", fs, "BOTTOMRIGHT", 0, 0)
    hover:EnableMouse(true)
    hover:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
      for j, l in ipairs(houseTip(h)) do
        if j == 1 then GameTooltip:SetText(l, 1, 0.82, 0) else GameTooltip:AddLine(l, 1, 1, 1, true) end
      end
      GameTooltip:Show()
    end)
    hover:SetScript("OnLeave", function() GameTooltip:Hide() end)
  end
  -- the toolbar: which auction houses (yours as candles, the others as lines) and the timeframe
  f.housesLabel = ns.Text(f, "GameFontNormal")
  f.housesLabel:SetText("Auction house:")
  f.housesLabel:SetPoint("LEFT", f, "TOPLEFT", 12, -87)
  f.houseButtons = {}
  local prev = f.housesLabel
  for i, h in ipairs(HOUSES) do
    local b = ns.ToggleButton(f, ns.HouseName(h), function() return enabled(h) end, function()
      ns.db.settings.chartHouses = type(ns.db.settings.chartHouses) == "table" and ns.db.settings.chartHouses or {}
      ns.db.settings.chartHouses[h] = not enabled(h)
      update()
    end, h == "home" and "Your faction's house as candles, with units sold under them."
      or "This house's prices as a line in its colour (dotted where nothing was listed).")
    b.swatch = b:CreateTexture(nil, "OVERLAY")
    b.swatch:SetSize(8, 8)
    b.swatch:SetPoint("RIGHT", -6, 0)
    b.padW = 52
    b:SetLabel(ns.HouseName(h))
    b:SetPoint("LEFT", prev, "RIGHT", i == 1 and 8 or 4, 0)
    prev = b
    f.houseButtons[i] = b
  end
  local options = { { value = "auto", label = "Auto" } }
  for _, t in ipairs(TIMEFRAMES) do options[#options + 1] = { value = t.key, label = t.key } end
  f.tf = ns.Choice(f, nil, options, function() return f.tfAuto and "auto" or f.tfKey end, function(v)
    if v ~= "auto" and not ns.ChartHas(f.chart, v) then return end  -- greyed: nothing in its window
    ns.db.settings.chartTF = v ~= "auto" and v or nil
    update()
  end)
  for _, b in ipairs(f.tf.buttons) do
    b:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_TOP")
      if self.value == "auto" then
        GameTooltip:SetText("Auto", 1, 0.82, 0)
        GameTooltip:AddLine(string.format("The finest candles that show this item's moves%s.",
          f.tfAuto and f.tfKey and (": " .. f.tfKey .. " now") or ""), 1, 1, 1, true)
      else
        local t = TF[self.value]
        GameTooltip:SetText(t.label .. " candles", 1, 0.82, 0)
        if ns.ChartHas(f.chart, t.key) then
          GameTooltip:AddLine(string.format("%d candles, the last %s.", t.n, t.span), 1, 1, 1, true)
        else
          local ts, v = ns.LastListed(f.itemID, f.chart, "home")
          GameTooltip:AddLine(string.format("Not listed in the last %s%s.", t.span, ts and ("; " .. lastText(ts, v)) or ""), 1, 1, 1, true)
        end
      end
      GameTooltip:Show()
    end)
    b:SetScript("OnLeave", function() GameTooltip:Hide() end)
  end
  f.canvas = CreateFrame("Frame", nil, f)
  f.canvas.bg = f.canvas:CreateTexture(nil, "BACKGROUND")
  f.canvas.bg:SetAllPoints()
  f.canvas.bg:SetColorTexture(1, 1, 1, 0.03)
  f.empty = ns.Text(f.canvas, "GameFontHighlight")
  f.empty:SetPoint("TOPLEFT", 10, -10)
  f.empty:SetPoint("TOPRIGHT", -10, -10)
  f.cardLines = {}
  for i = 1, 10 do
    local fs = ns.OneLine(ns.Text(f.canvas, i == 1 and "GameFontHighlight" or "GameFontHighlightSmall"))
    fs:SetPoint("TOPLEFT", 10, -8 - (i - 1) * 16)
    fs:Hide()
    f.cardLines[i] = fs
  end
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
  f.canvas:SetScript("OnUpdate", hoverCandle)
  -- listings, by auction house name
  f.bookChoice = ns.Choice(f, nil, {
    { value = "home", label = ns.HouseName("home") }, { value = "other", label = ns.HouseName("other") },
    { value = "blackwater", label = "Blackwater" },
  }, function() return ns.db.settings.chartBook or "home" end, function(v) ns.db.settings.chartBook = v update() end)
  f.bookChoice:FitWidth(214)
  f.bookChoice:SetPoint("TOPLEFT", f.canvas, "TOPRIGHT", 8, 0)
  f.book = ns.Text(f, "GameFontHighlightSmall")
  f.book:SetPoint("TOPLEFT", f.canvas, "TOPRIGHT", 14, -28)
  f.book:SetWidth(206)
  f.book:SetSpacing(2)
  -- under the chart: the lines (each toggle is its own legend), the volume bars, more numbers
  f.lineButtons = {}
  local prevLine
  for i, ln in ipairs(LINES) do
    local b = ns.ToggleButton(f, ln.label, function() return lineOn(ln.key) end, function()
      ns.db.settings.chartLines = type(ns.db.settings.chartLines) == "table" and ns.db.settings.chartLines or { paid = true }
      ns.db.settings.chartLines[ln.key] = not lineOn(ln.key)
      update()
    end, ln.tip)
    b.key, b.color = ln.key, ln.color
    b.swatch = b:CreateTexture(nil, "OVERLAY")
    b.swatch:SetSize(10, 3)
    b.swatch:SetPoint("RIGHT", -6, 0)
    b.swatch:SetColorTexture(ln.color[1], ln.color[2], ln.color[3], 1)
    b.padW = 54
    b:SetLabel(ln.label)
    if prevLine then b:SetPoint("LEFT", prevLine, "RIGHT", 4, 0) else b:SetPoint("TOPLEFT", f.canvas, "BOTTOMLEFT", 0, -18) end
    prevLine = b
    f.lineButtons[i] = b
  end
  f.vol = ns.Choice(f, "Volume:", {
    { value = "sold", label = "Sold", tip = "Units sold in each candle (sales the app saw)." },
    { value = "listed", label = "Listed", tip = "Units listed on average in each candle." },
  }, function() return ns.db.settings.chartVol or "sold" end, function(v) ns.db.settings.chartVol = v update() end)
  f.vol:SetPoint("LEFT", prevLine, "RIGHT", 16, 0)
  f.more = ns.Button(f, "More numbers", nil, nil, { kind = "ghost", tip = function() return ns.ChartMoreLines() end })
  f.more:SetPoint("TOP", prevLine, "TOP", 0, 0)
  f.more:SetPoint("RIGHT", f, "RIGHT", -12, 0)
  -- under that: the patterns; at the bottom, from the bottom up: where the dates are from, the
  -- verdict (two lines at most) and where to sell (a line per house)
  f.stats = ns.Wrap(ns.Text(f, "GameFontHighlightSmall"), 6)
  f.stats:SetPoint("TOPLEFT", f.canvas, "BOTTOMLEFT", 0, -46)
  f.stats:SetPoint("TOPRIGHT", f.canvas, "BOTTOMRIGHT", 220, -46)
  f.stats:SetSpacing(2)
  f.when = ns.OneLine(ns.Text(f, "GameFontDisableSmall"))
  f.when:SetPoint("BOTTOMLEFT", 12, 8)
  f.when:SetPoint("BOTTOMRIGHT", -24, 8)
  f.verdict = ns.Wrap(ns.Text(f, "GameFontHighlight"), 2)
  f.verdict:SetPoint("BOTTOMLEFT", f.when, "TOPLEFT", 0, 4)
  f.verdict:SetPoint("BOTTOMRIGHT", f.when, "TOPRIGHT", 12, 4)
  f.where = ns.Wrap(ns.Text(f, "GameFontHighlightSmall"), 4)
  f.where:SetPoint("BOTTOMLEFT", f.verdict, "TOPLEFT", 0, 6)
  f.where:SetPoint("BOTTOMRIGHT", f.verdict, "TOPRIGHT", 0, 6)
  f.where:SetSpacing(2)
  -- the alert editor opens here, over the bottom of the window (M9)
  f.editor = ns.AlertEditor(f, function()
    if not f.itemID then return nil end
    return { item = f.itemID, key = f.key, name = f.name }
  end, function() showBottom(true) end)
  f.editor:SetPoint("BOTTOMLEFT", 8, 8)
  f.editor:SetPoint("BOTTOMRIGHT", -24, 8)
  -- drag the corner to resize (remembered); fullscreen and back
  ns.Resizable(f, "chart", MIN_W, MIN_H, max(MIN_W, UIParent:GetWidth() or MIN_W), max(MIN_H, UIParent:GetHeight() or MIN_H))
  f.Layout = function() layout() if f:IsShown() and f.itemID then update() end end
  if ns.db.settings.chartFull then setFull(true) else layout() end
  f:Hide()
end

-- open the chart window (the addon's item view) for an item key ("2589" or a gear variant
-- "15305:b12736"); opts.house = the auction house it was opened from, opts.row = its Market row
function ns.OpenChart(key, name, opts)
  if not f then build() end
  opts = opts or {}
  key = tostring(key)
  local id = tonumber(key:match("^(%d+)"))
  f.itemID, f.key = id, key
  f.name = name or ns.ItemName(id)
  f.house = opts.house == "blackwater" and "blackwater" or "home"
  f.row = opts.row or (ns.MarketRow and (ns.MarketRow(key, f.house) or ns.MarketRow(key, "home"))) or nil
  local items = charts().items or {}
  if not items[key] and id then key = ns.ChartKey(id) f.key = key end  -- another variant of the same item
  f.chart = ns.ChartEntry(key)
  f.title:SetText(f.name)
  f.editor:Hide()
  showBottom(true)
  f:Show()
  update()
end

-- the alert editor of the open item (Market's "alert" shortcut)
function ns.OpenAlertEditor()
  if not f or not f:IsShown() or not f.itemID then return end
  showBottom(false)
  f.editor:Open()
end

function ns.ChartModifierDown()
  local mode = ns.db and ns.db.settings.chartKey or "alt"
  if mode == "off" then return false end
  local alt, ctrl, shift = IsAltKeyDown(), IsControlKeyDown and IsControlKeyDown(), IsShiftKeyDown()
  if mode == "ctrlalt" then return alt and ctrl and not shift end
  return alt and not ctrl and not shift
end

-- a new screen size or UI scale: fill the new screen
local function refit() if f and f.fullscreen then setFull(true) end end
ns.On("DISPLAY_SIZE_CHANGED", refit)
ns.On("UI_SCALE_CHANGED", refit)

ns.On("WGF_READY", function()
  if hooksecurefunc and HandleModifiedItemClick then
    hooksecurefunc("HandleModifiedItemClick", function(link)
      local id = type(link) == "string" and tonumber(link:match("item:(%d+)"))
      if not ns.ChartModifierDown() then return end
      if id then ns.OpenChart(ns.ChartKey(id)) end
    end)
  end
end)

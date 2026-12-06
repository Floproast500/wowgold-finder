-- WoW Gold Finder: the item view. Alt-click an item (in your bags, a chat link) or click one in the
-- Market tab. Laid out like every drill-down: the item's portrait and short lines (what it is, the
-- deal, what it costs at the three auction houses, how sure that is); its price history as candles of
-- the timeframe you pick (1h, 3h, 12h, 1d, 3d, 1w; Auto picks one that shows something) with units
-- sold below: your faction's house as candles, the other faction's and Blackwater as lines; then
-- Listings, Where to sell and Sources as row lists. An item with no prices in the last 60 days says
-- why instead of a chart: when it was last listed, whether it binds, and where it comes from.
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

-- the item index (wowgold/addon.py item_index): where every item comes from, and when it was last
-- listed (for items the charts don't cover). Per item "last listed (time,value,cheapest per house; ;-separated)|vendor (name,price)|craft (profession,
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
  local cp, cx, cs, cc = (f[3] or ""):match("^(.*),(~?)(%d*),(%d+)$")
  if cp then info.craft = { cp, tonumber(cs), tonumber(cc), est = cx == "~" } end  -- (est: the skill is an estimate)
  -- an item you craft: its Crafting row (your Max crafts and Own materials), as its tooltip
  local row = ns.CraftFor and ns.CraftFor(id)
  if row then info.craft = { row.prof or "Crafting", row.skill, row.pu or row.per or 0, est = row.skx and true or false } end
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

-- creatures that drop an item, from the encyclopedia: {{npc, chance, drop = its drop (ns.DropOf's: what
-- ns.DropBasis says)}}, the verified rates first (seen the app's verified_drops times on that creature),
-- each group likeliest first, then by creature (the app's dropped_by). Looked up when asked, a scan of the
-- creatures' strings (an index of every drop would take seconds and 100+ MB), the last 32 items' kept
local dropCache
function ns.DroppedBy(id)
  local b = ns.Bestiary and ns.Bestiary()
  if not b or not id then return {} end
  if not dropCache or dropCache.of ~= b or dropCache.n >= 32 then dropCache = { of = b, by = {}, n = 0 } end
  if dropCache.by[id] then return dropCache.by[id] end
  local head = id .. "."
  local mid, first = ";" .. head, "|" .. head  -- (a quick look first: only those strings are split)
  local pat = "^" .. string.rep("[^|]*|", 12) .. "([^|]*)"  -- (field 13: its drops)
  local out = {}
  for npc, s in pairs(b.mobs) do
    if type(s) == "string" and (s:find(mid, 1, true) or s:find(first, 1, true)) then
      for d in (s:match(pat) or ""):gmatch("[^;]+") do
        if d:sub(1, #head) == head then
          local drop = ns.DropOf(ns.Split(d, "."))
          if drop and drop.per10k > 0 then out[#out + 1] = { npc, drop.chance, drop = drop } end
          break
        end
      end
    end
  end
  table.sort(out, function(a, c)
    local va, vc = a.drop.src == "rec", c.drop.src == "rec"
    if va ~= vc then return va end
    if a[2] ~= c[2] then return a[2] > c[2] end
    return a[1] < c[1]
  end)
  dropCache.by[id], dropCache.n = out, dropCache.n + 1
  return out
end

-- where one of ns.DroppedBy's chances comes from, the item view's hover (the app's dropped_by basis)
function ns.DroppedByBasis(id, x)
  local m = ns.Mob and ns.Mob(x[1])
  return ns.DropBasis(x.drop, ns.AppItemName(id), m and ns.MobLevel(m) or 1, m and m.est)
end

-------------------------------------------------------------------------------
-- the item view's Used in, Drops in and fact line: the app's rows and words (wowgold/itemview.py
-- writes Data.lua's itemview; these only unpack, sort and word them as the app does)
-------------------------------------------------------------------------------
local function itemView()
  local d = ns.Data and ns.Data()
  return d and d.itemview
end

-- "the zone" or "the zone (mining)" (itemview.row_title)
local function rowTitle(zone, kind) return kind == "zone" and zone or (zone .. " (" .. kind .. ")") end
local function label(verified) return verified and "verified" or "assumption" end  -- (staticdata.drop_label)
local function tipOf(head, lines, n)  -- (itemview._tip)
  local out = { head }
  for i = 1, math.min(n, #lines) do out[#out + 1] = lines[i] end
  if #lines > n then out[#out + 1] = "+" .. (#lines - n) .. " more" end
  return out
end

local usedCache
-- the recipes an item goes into (itemview.used_in): {{recipe, made (nil: an enchant that makes no item),
-- name, qty (of it a craft), prof, mine (one of your professions), skill, skillText ("~45"), where (where
-- it's learned), teach (the recipe item), others = {{item, qty}} (the other materials), out}}: your
-- professions first, then by profession, the skill it needs, the item, the recipe
function ns.UsedIn(id)
  local v = itemView()
  local u = v and v.usedin
  if not (u and u.r and id) then return {} end
  if not usedCache or usedCache.of ~= u then
    local by = {}
    for rid, s in pairs(u.r) do
      local seen = {}
      for _, x in ipairs(ns.Split(ns.Split(s, "|")[7] or "", ";")) do
        local i = tonumber(x:match("^(%d+)%."))
        if i and not seen[i] then
          seen[i] = true
          by[i] = by[i] or {}
          by[i][#by[i] + 1] = rid
        end
      end
    end
    usedCache = { of = u, by = by, rows = {} }
  end
  if usedCache.rows[id] then return usedCache.rows[id] end
  local out = {}
  for _, rid in ipairs(usedCache.by[id] or {}) do
    local f = ns.Split(u.r[rid], "|")
    local made, pi = tonumber(f[1] or ""), tonumber(f[3] or "") or 0
    local r = { recipe = rid, made = made, name = (f[2] or "") ~= "" and f[2] or (made and ns.AppItemName(made) or ""), qty = 0,
                prof = (u.p or {})[pi] or "Crafting", mine = (u.mine or {})[pi] and true or false,
                skillText = f[4] or "", skill = tonumber((f[4] or ""):match("(%d+)")),
                where = (u.w or {})[tonumber(f[5] or "") or 0] or "", teach = tonumber(f[6] or ""),
                others = {}, out = tonumber(f[8] or "") or 1 }
    for _, x in ipairs(ns.Split(f[7] or "", ";")) do
      local i, q = x:match("^(%d+)%.([%d%.]+)$")
      i, q = tonumber(i), tonumber(q)
      if i == id then r.qty = r.qty + (q or 0) elseif i then r.others[#r.others + 1] = { i, q or 0 } end
    end
    out[#out + 1] = r
  end
  table.sort(out, function(a, b)
    if a.mine ~= b.mine then return a.mine end
    if a.prof ~= b.prof then return a.prof < b.prof end
    local sa, sb = a.skill or 1000000, b.skill or 1000000
    if sa ~= sb then return sa < sb end
    if a.name ~= b.name then return a.name < b.name end
    return a.recipe < b.recipe
  end)
  usedCache.rows[id] = out
  return out
end

-- (recipes an item is a material in, their professions most first: the fact line's (itemview.material_facts))
local function materialFacts(id)
  local count, profs = {}, {}
  local rows = ns.UsedIn(id)
  for _, r in ipairs(rows) do
    if not count[r.prof] then count[r.prof] = 0 profs[#profs + 1] = r.prof end
    count[r.prof] = count[r.prof] + 1
  end
  table.sort(profs, function(a, b)
    if count[a] ~= count[b] then return count[a] > count[b] end
    return a < b
  end)
  return #rows, profs
end

-- every creature you can fight that drops an item (the app's droppers): Bestiary.lua's (ns.DroppedBy) and the
-- rare recipe drops only the 1.12 tables list (Data.lua's itemview.dropsin.rare): {{npc, per10k, verified,
-- x (ns.DroppedBy's entry; nil: a rare recipe drop)}}, the verified rates first, then likeliest, then by
-- creature. Sources, Drops in and the learn note all go by it
function ns.Droppers(id)
  local v = itemView()
  local di = v and v.dropsin
  local drops = {}
  for _, x in ipairs(ns.DroppedBy(id)) do
    drops[#drops + 1] = { npc = x[1], per10k = x.drop.per10k, verified = x.drop.src == "rec", x = x }
  end
  for _, s in ipairs(ns.Split(di and di.rare and di.rare[id] or "", ";")) do
    local npc, p = s:match("^(%d+)%.(%d+)$")
    npc = tonumber(npc)
    if npc and ns.Mob and ns.Mob(npc) then drops[#drops + 1] = { npc = npc, per10k = tonumber(p), verified = false } end
  end
  table.sort(drops, function(a, c)
    if a.verified ~= c.verified then return a.verified end
    if a.per10k ~= c.per10k then return a.per10k > c.per10k end
    return a.npc < c.npc
  end)
  return drops
end

-- the creatures the item view's Sources lists (the app's dropped_by): ns.Droppers' first 8; none for a
-- random world drop (its one World drop row says it, as Drops in and the learn note do)
function ns.SourceDrops(id)
  local info = ns.ItemInfo(id)
  local out = {}
  if info and info.world then return out end
  for i, x in ipairs(ns.Droppers(id)) do
    if i > 8 then break end
    out[i] = x
  end
  return out
end

-- where one of ns.SourceDrops' chances comes from: its creature view's words (ns.DroppedByBasis), or the
-- 1.12 tables' rate of a rare recipe drop (the app's drop_row basis)
function ns.SourceDropBasis(id, x)
  return x.x and ns.DroppedByBasis(id, x.x) or ns.RareRecipeBasis(x.per10k)
end

local dropsCache
-- where an item drops, zone by zone (itemview.drops_in): {{name, zone, kind ("zone", "dungeon", "mining",
-- "herbalism", "fishing", "skinning", "chest"; "world", "level"), per10k (the best chance there), verified,
-- npc (its best creature), n, weight, map, tip}}: a world or level-wide drop first, then the verified
-- rates, likeliest first, then where there's most of it. Creatures from Bestiary.lua (ns.DroppedBy, and
-- the rare recipe drops only the 1.12 tables list), the rest the app's (gathering, fishing, skinning,
-- chests)
function ns.DropsIn(id)
  local v = itemView()
  local di = v and v.dropsin
  if not (di and id) then return {} end
  local b = ns.Bestiary and ns.Bestiary()
  if not dropsCache or dropsCache.of ~= di or dropsCache.b ~= b or dropsCache.n >= 32 then
    dropsCache = { of = di, b = b, by = {}, n = 0 }
  end
  if dropsCache.by[id] then return dropsCache.by[id] end
  local n = di.tip or 6
  local rows = {}
  local info = ns.ItemInfo(id)
  if info and info.world then
    local name = "World drop, level " .. info.world .. "+"
    rows[#rows + 1] = { name = name, kind = "world", weight = 0, n = 0,
      tip = { name, "Any creature from level " .. info.world .. " up can drop it, rarely: one creature's rate says nothing." } }
  else
    local drops = ns.Droppers(id)
    if di.lw and di.lw[id] and #drops > 0 then
      local lo, hi, lines = 1000, 0, { "Creatures of every kind around these levels drop it." }
      for _, x in ipairs(drops) do
        local m = ns.Mob(x.npc)
        local lv = ns.MobLevel(m)
        lo, hi = math.min(lo, lv), math.max(hi, lv)
        lines[#lines + 1] = m.name .. " (level " .. lv .. "): " .. ns.ClassicText(x.per10k) .. ", " .. label(x.verified)
      end
      local name = lo ~= hi and ("Drops level-wide, levels " .. lo .. "-" .. hi) or ("Drops level-wide, level " .. lo)
      rows[#rows + 1] = { name = name, kind = "level", per10k = drops[1].per10k, verified = drops[1].verified,
        npc = drops[1].npc, n = #drops, weight = #drops, tip = tipOf(name, lines, n) }
    else
      local groups, order = {}, {}
      for _, x in ipairs(drops) do
        local m = ns.Mob(x.npc)
        local zone, kind = m and m.zone, "zone"
        if not zone and m and m.dungeon then zone, kind = m.dungeon, "dungeon" end
        if zone then
          local k = kind .. "|" .. zone
          if not groups[k] then
            groups[k] = { zone = zone, kind = kind, list = {}, map = m.map }
            order[#order + 1] = k
          end
          local g = groups[k]
          g.list[#g.list + 1] = { x, m }
        end
      end
      for _, k in ipairs(order) do
        local g = groups[k]
        local best = g.list[1][1]
        local lines = {}
        for _, e in ipairs(g.list) do
          lines[#lines + 1] = e[2].name .. ": " .. ns.ClassicText(e[1].per10k) .. ", " .. label(e[1].verified)
        end
        local name = rowTitle(g.zone, g.kind)
        rows[#rows + 1] = { name = name, zone = g.zone, kind = g.kind, per10k = best.per10k, verified = best.verified,
          npc = best.npc, n = #g.list, weight = #g.list, map = g.map, tip = tipOf(name, lines, n) }
      end
    end
  end
  for _, s in ipairs(di.rows and di.rows[id] or {}) do
    local f = ns.Split(s, "|")
    local name = rowTitle(f[1] or "", f[2] or "")
    local lines = ns.Split(f[7] or "", "~")
    rows[#rows + 1] = { name = name, zone = f[1], kind = f[2], per10k = tonumber(f[3] or "") or 0, verified = false,
      map = tonumber(f[4] or ""), npc = tonumber(f[5] or ""), weight = tonumber(f[6] or "") or 0, n = #lines,
      tip = tipOf(name, lines, n) }
  end
  -- chests, sent once each (itemview.chest_table): a row a zone, its map the first likeliest chest's;
  -- chests of one name and rate one line (forever-db has several "Battered Chest"s)
  local zones, chests, at, order, same, adds = di.zones or {}, di.chests or {}, {}, {}, {}, {}
  for _, s in ipairs(ns.Split(di.chestOf and di.chestOf[id] or "", ";")) do
    local oid, per = s:match("^(%d+)%.(%d+)$")
    local c = oid and chests[tonumber(oid)]
    local spots, cname = (c or ""):match("^([^|]*)|(.*)$")
    per = tonumber(per)
    for _, sp in ipairs(ns.Split(spots or "", ";")) do
      local zi, map, cnt = sp:match("^(%d+)%.(%d+)%.(%d+)$")
      local zone = zi and zones[tonumber(zi)]
      if zone then
        local k = zone .. "|" .. cname .. "|" .. per
        local a = same[k]
        if not a then
          a = { zone = zone, name = cname, per = per, map = tonumber(map), n = 0 }
          same[k], adds[#adds + 1] = a, a
        end
        a.n = a.n + tonumber(cnt)
      end
    end
  end
  for _, a in ipairs(adds) do
    local g = at[a.zone]
    if not g then
      g = { per10k = 0, lines = {}, spots = 0 }
      at[a.zone], order[#order + 1] = g, a.zone
    end
    if a.per > g.per10k then g.per10k, g.map = a.per, a.map end
    g.lines[#g.lines + 1] = { a.per, a.name .. ": " .. ns.ClassicText(a.per) .. " a chest, " .. ns.Thousands(a.n) .. " here" }
    g.spots = g.spots + a.n
  end
  for _, zone in ipairs(order) do
    local g = at[zone]
    table.sort(g.lines, function(a, c)
      if a[1] ~= c[1] then return a[1] > c[1] end
      return a[2] < c[2]
    end)
    local lines = {}
    for i, l in ipairs(g.lines) do lines[i] = l[2] end
    local name = rowTitle(zone, "chest")
    rows[#rows + 1] = { name = name, zone = zone, kind = "chest", per10k = g.per10k, verified = false, map = g.map,
      weight = g.spots, n = #lines, tip = tipOf(name, lines, n) }
  end
  table.sort(rows, function(a, c)
    local fa, fc = a.kind == "world" or a.kind == "level", c.kind == "world" or c.kind == "level"
    if fa ~= fc then return fa end
    if (a.verified and true or false) ~= (c.verified and true or false) then return a.verified and true or false end
    if (a.per10k or 0) ~= (c.per10k or 0) then return (a.per10k or 0) > (c.per10k or 0) end
    if a.weight ~= c.weight then return a.weight > c.weight end
    return a.name < c.name
  end)
  dropsCache.by[id], dropsCache.n = rows, dropsCache.n + 1
  return rows
end

-- copper in plain words, the fact line's ("1g 20s", "1s 5c": itemview.money_text, ns.Money's plain)
local function plainMoney(c) return ns.Money(c, true) end

-- an item with no game text: a line of plain facts, the app's words (itemview.fact_line). f: {quality
-- (the game's 0-7), cls, sub (its type and subtype), ilvl, req, sell, slot (INVTYPE_ without the prefix),
-- uses, profs}
function ns.FactLine(f)
  local v = itemView()
  local w = v and v.desc
  if not w then return nil end
  local cls, sub = f.cls or "", f.sub or ""
  local generic = w.generic or {}
  local what = (sub ~= "" and sub ~= cls and not generic[sub]) and sub or cls
  local uses = f.uses or 0
  if uses > 0 then
    local profs, keep = f.profs or {}, w.profs or 3
    local named = {}
    for i = 1, math.min(keep, #profs) do named[#named + 1] = profs[i] end
    local s = table.concat(named, ", ") .. (#profs > keep and (" and " .. (#profs - keep) .. " more") or "")
    return (what ~= "" and what or "Item") .. ": a material in " .. uses .. " recipe" .. (uses ~= 1 and "s" or "")
      .. (s ~= "" and (" (" .. s .. ").") or ".")
  end
  local sell = f.sell or 0
  if f.quality == 0 then
    return sell > 0 and ("Junk: merchants pay " .. plainMoney(sell) .. ".") or "Junk: no merchant buys it."
  end
  local q = (w.q or {})[f.quality or -1]
  local slots = w.slots or {}
  local gear
  if cls == "Weapon" then
    gear = (w.weapons or {})[sub]
    if not gear then
      gear = (sub ~= "" and sub or "weapon"):lower()
      if gear:sub(-1) == "s" then gear = gear:sub(1, -2) end
    end
  elseif cls == "Armor" and f.slot and slots[f.slot] then
    gear = slots[f.slot]
    if (w.material or {})[f.slot] and sub ~= "" and not generic[sub] and sub ~= cls then gear = sub:lower() .. " " .. gear end
  elseif cls == "Armor" and sub ~= "" then
    gear = (not generic[sub] and sub ~= cls) and (sub:lower() .. " armor") or "armor"
  end
  if gear then
    local text = q and (q .. " " .. gear) or (gear:sub(1, 1):upper() .. gear:sub(2))
    if (f.ilvl or 0) > 0 then text = text .. ", item level " .. f.ilvl end
    if (f.req or 0) > 1 then text = text .. ", requires level " .. f.req end
    return text .. "."
  end
  if cls == "Recipe" and sub ~= "" then what = sub .. " recipe" end
  if what == "" then return nil end
  local text = what
  if (f.req or 0) > 1 then text = text .. ", requires level " .. f.req end
  return text .. (sell > 0 and (". Merchants pay " .. plainMoney(sell) .. ".") or ". No merchant buys it.")
end

-- the facts ns.FactLine reads, from the game (nil until it has loaded the item)
function ns.ItemFactsFor(id)
  if not (id and C_Item and C_Item.GetItemInfo) then return nil end
  local name, _, quality, level, minLevel, kind, sub, _, equip, _, sell = C_Item.GetItemInfo(id)
  if not name then return nil end
  local slot = type(equip) == "string" and equip:match("^INVTYPE_(.+)$") or nil
  local uses, profs = materialFacts(id)
  return { quality = quality, cls = kind, sub = sub, ilvl = level, req = minLevel, sell = sell, slot = slot,
           uses = uses, profs = profs }
end

-- the game's own text for an item, as its tooltip shows it (flavor, Teaches, Use:, Equip:, Chance on hit:
-- lines): {{type, text, secret}}, and whether every line is plain (a secret one is only ever shown, never
-- kept or compared); nil while the game hasn't loaded the item (ITEM_DATA_LOAD_RESULT draws it again)
local LINE_TYPES = Enum and Enum.TooltipDataLineType
local function lineType(name, n) return LINE_TYPES and LINE_TYPES[name] or n end
local FLAVOR = lineType("FlavorText", 37)
local TEXT_TYPES = { [FLAVOR] = true, [lineType("ItemSpellTriggerLearn", 38)] = true, [lineType("ItemSpellTriggerOnUse", 44)] = true,
                     [lineType("ItemSpellTriggerOnEquip", 45)] = true, [lineType("ItemSpellTriggerOnProc", 46)] = true }
local textAsked = {}  -- (asked the game once each: an item it can't load isn't asked again and again)
function ns.ItemTextLines(id)
  if not (id and C_TooltipInfo and C_TooltipInfo.GetItemByID) then return nil end
  if C_Item and C_Item.IsItemDataCachedByID and not C_Item.IsItemDataCachedByID(id) then
    if C_Item.RequestLoadItemDataByID and not textAsked[id] then
      textAsked[id] = true
      pcall(C_Item.RequestLoadItemDataByID, id)
    end
    return nil
  end
  local ok, data = pcall(C_TooltipInfo.GetItemByID, id)
  if not ok or type(data) ~= "table" or type(data.lines) ~= "table" then return nil end
  local out, plain = {}, true
  for _, l in ipairs(data.lines) do
    local t = ns.Plain(l.type)
    if TEXT_TYPES[t] then
      local text = l.leftText
      if issecretvalue and issecretvalue(text) then
        out[#out + 1] = { t, text, secret = true }
        plain = false
      elseif type(text) == "string" and text ~= "" then
        out[#out + 1] = { t, text }
      end
    end
  end
  return out, plain
end

-- keep an item's text for the app (Export.lua's background reads and the item view): only plain lines
function ns.SaveItemText(id, lines, plain)
  if not (ns.db and id and lines and plain and ns.FeatureOn("itemText")) then return end
  ns.db.texts = ns.db.texts or {}
  local keep = {}
  for i, l in ipairs(lines) do keep[i] = { l[1], l[2] } end
  ns.db.texts[id] = keep
end

if not CreateFrame then return end

-------------------------------------------------------------------------------
-- the window, laid out like every drill-down (the Enemies detail): the arrow back, the title and the
-- actions; the item's portrait with short lines beside it; the chart; then sections as row lists
-- (Listings, Where to sell, Sources)
-------------------------------------------------------------------------------
local f
local MIN_W, MIN_H, FULL_MARGIN = 620, 480, 12
local PORTRAIT, LINE_H, CELL_W = 64, 14, 150
local TOP_Y = 36           -- where the portrait and its lines start
local SECTION_MIN = 96     -- the sections' least height: their labels and three rows (the alert editor fits)
local SECTION_W = 256      -- a section's least width (its rows' tags whole); the last column picks the rest
local WHEN_H = 26          -- the line at the bottom
local SHORT_KINDS = { below = "Cheapest below", above = "Value above", supply_below = "Listed below", buy_signal = "Buy pattern" }
local GREY = "|cffaaaaaa"
local function grey(s) return GREY .. s .. "|r" end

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
local function capFirst(s) return s and (s:gsub("^%l", string.upper)) or nil end
local function since()
  local s = charts().since
  return s and (" since " .. day(s)) or ""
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

-- a one-line text that fits its width: parts left out from the end (down to `keep`), then words
-- (ending in "...")
local function fit(fs, parts, width, keep)
  local sep = "   "
  local n = #parts
  fs:SetText(table.concat(parts, sep))
  while n > (keep or 1) and ns.StringWidth(fs) > width do
    n = n - 1
    fs:SetText(table.concat(parts, sep, 1, n))
  end
  if ns.StringWidth(fs) <= width then return end
  local words = {}
  for w in table.concat(parts, sep, 1, n):gmatch("%S+") do words[#words + 1] = w end
  while #words > 1 do
    table.remove(words)
    fs:SetText(table.concat(words, " ") .. "...|r")
    if ns.StringWidth(fs) <= width then return end
  end
end

local function colored(h, text)
  local c = COLORS[h]
  return string.format("|cff%02x%02x%02x%s|r", floor(c[1] * 255), floor(c[2] * 255), floor(c[3] * 255), text)
end
local function toneOf(t) return t == "buy" and "pos" or (t == "sell" and "caution" or "neutral") end

-------------------------------------------------------------------------------
-- what the item is
-------------------------------------------------------------------------------
local QUALITY = { [0] = "Poor", "Common", "Uncommon", "Rare", "Epic", "Legendary", "Artifact", "Heirloom" }
local QUALITY_RGB = { [0] = { 0.62, 0.62, 0.62 }, { 1, 1, 1 }, { 0.12, 1, 0 }, { 0, 0.44, 0.87 }, { 0.64, 0.21, 0.93 },
  { 1, 0.5, 0 }, { 0.9, 0.8, 0.5 }, { 0, 0.8, 1 } }
local BINDS = { "Binds when picked up", "Binds when equipped", "Binds when used", "Quest item" }

-- the game's own data (asked for when it hasn't loaded yet; GET_ITEM_INFO_RECEIVED redraws), the
-- app's index for binding when the game doesn't say: quality, type, item level, binding, stack,
-- what a merchant pays
local function itemFacts(id)
  local info = ns.ItemInfo(id) or {}
  local it = {}
  if C_Item and C_Item.GetItemInfo then
    local name, _, quality, level, _, kind, sub, stack, equip, icon, sell, class, _, bind = C_Item.GetItemInfo(id)
    it = { name = name, quality = quality, level = level, kind = kind, sub = sub, stack = stack, equip = equip,
           icon = icon, sell = sell, class = class, bind = bind }
  end
  if not it.name and C_Item and C_Item.RequestLoadItemDataByID then pcall(C_Item.RequestLoadItemDataByID, id) end
  if not it.icon and C_Item and C_Item.GetItemIconByID then it.icon = C_Item.GetItemIconByID(id) end
  if C_Item and C_Item.GetItemInfoInstant and not (it.kind and it.icon) then
    local _, kind, sub, equip, icon, class = C_Item.GetItemInfoInstant(id)
    it.kind, it.sub, it.equip, it.class = it.kind or kind, it.sub or sub, it.equip or equip, it.class or class
    if not it.icon or it.icon == 0 then it.icon = icon end
  end
  if it.icon == 0 or it.icon == "" then it.icon = nil end
  if info.bop and not it.bind then it.bind = 1 end
  local cells = {}
  local q = QUALITY[it.quality or -1]
  local rgb = QUALITY_RGB[it.quality or 1] or QUALITY_RGB[1]
  if q then cells[#cells + 1] = string.format("|cff%02x%02x%02x%s|r", floor(rgb[1] * 255), floor(rgb[2] * 255), floor(rgb[3] * 255), q) end
  if it.kind and it.kind ~= "" then
    cells[#cells + 1] = grey(it.kind .. ((it.sub and it.sub ~= "" and it.sub ~= it.kind) and (", " .. it.sub) or ""))
  end
  local gear = (it.equip and it.equip ~= "" and it.equip ~= "INVTYPE_NON_EQUIP_IGNORE") or it.class == 2 or it.class == 4
  if gear and (it.level or 0) > 0 then cells[#cells + 1] = grey("Item level ") .. it.level end
  if BINDS[it.bind or 0] then cells[#cells + 1] = it.bind == 1 and ns.Tone("caution", BINDS[1]) or grey(BINDS[it.bind]) end
  if (it.stack or 0) > 1 then cells[#cells + 1] = grey("Stacks to ") .. it.stack end
  local vendor = it.sell
  if vendor == nil then vendor = ns.VendorPrice(id) end
  if vendor and vendor > 0 then cells[#cells + 1] = grey("Merchant pays ") .. ns.Money(vendor)
  elseif vendor == 0 and it.name then cells[#cells + 1] = grey("Merchants won't buy it") end
  it.cells, it.rgb = cells, rgb
  return it
end

-------------------------------------------------------------------------------
-- the detail top (F10, like the Enemies detail): the arrow back, the title, the actions on the
-- right; a large portrait in the item's quality colour, short lines beside it. One small function,
-- to swap for the shared detail kit (UI.lua).
-------------------------------------------------------------------------------
local function detailTop(frame, rightmost, onBack)
  local top = { lines = {} }
  top.back = ns.IconButton(frame, "back", { "Back", "Close the item view." }, onBack, 24)
  top.back:SetPoint("TOPLEFT", 8, -6)
  top.title = ns.OneLine(ns.Text(frame, "GameFontNormalLarge"))
  top.title:SetPoint("LEFT", top.back, "RIGHT", 6, 0)
  top.title:SetPoint("RIGHT", rightmost, "LEFT", -8, 0)
  local p = CreateFrame("Button", nil, frame)
  p:SetSize(PORTRAIT, PORTRAIT)
  p:SetPoint("TOPLEFT", 12, -TOP_Y)
  p.border = p:CreateTexture(nil, "BACKGROUND")
  p.border:SetAllPoints()
  p.icon = p:CreateTexture(nil, "ARTWORK")
  p.icon:SetPoint("TOPLEFT", 3, -3)
  p.icon:SetPoint("BOTTOMRIGHT", -3, 3)
  p:SetScript("OnEnter", function(self)
    if not self.item then return end
    GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
    GameTooltip:SetItemByID(self.item)
    GameTooltip:Show()
  end)
  p:SetScript("OnLeave", function() GameTooltip:Hide() end)
  top.portrait = p
  local function line(n)
    local fs = top.lines[n]
    if not fs then
      fs = ns.OneLine(ns.Text(frame, "GameFontHighlightSmall"))
      local hover = CreateFrame("Frame", nil, frame)
      hover:SetPoint("TOPLEFT", fs, "TOPLEFT", 0, 0)
      hover:SetPoint("BOTTOMRIGHT", fs, "BOTTOMRIGHT", 0, 0)
      hover:SetScript("OnEnter", function(self)
        if fs.itemTip then  -- (the item's own text: its tooltip, all of it)
          GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
          GameTooltip:SetItemByID(fs.itemTip)
          GameTooltip:Show()
          return
        end
        local t = fs.tip and fs.tip()
        if not t or #t == 0 then return end
        GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
        for j, l in ipairs(t) do
          if j == 1 then GameTooltip:SetText(l, 1, 0.82, 0) else GameTooltip:AddLine(l, 1, 1, 1, true) end
        end
        GameTooltip:Show()
      end)
      hover:SetScript("OnLeave", function() GameTooltip:Hide() end)
      fs.hover = hover
      top.lines[n] = fs
    end
    fs:ClearAllPoints()
    fs:Show()
    return fs
  end
  -- top:Set(item id, icon, {r, g, b}, rows, width) -> the block's height. A row is {cells = {...}}
  -- (short facts flowing into as many columns as fit), {parts = {...}, keep =, tip = fn} (a line
  -- of its own: parts left out from the end to fit; hover: tip()) or {isSecret = true, secret = text} (a
  -- line of the game's the addon may only show: set as it is, cut by its width); itemTip: the hover is the item's
  -- tooltip. row.fs is the line it got
  function top:Set(item, icon, rgb, rows, width)
    p.item = item
    p.icon:SetTexture(icon or "Interface\\Icons\\INV_Misc_QuestionMark")
    p.icon:SetTexCoord(0.08, 0.92, 0.08, 0.92)
    p.border:SetColorTexture(rgb[1], rgb[2], rgb[3], 1)
    local x0 = 12 + PORTRAIT + 10
    local w = width - x0 - 12
    local cols = max(1, floor(w / CELL_W))
    local cw = w / cols
    local n, y = 0, 0
    for _, r in ipairs(rows) do
      if r.cells then
        local col = 0
        for _, c in ipairs(r.cells) do
          n = n + 1
          local fs = line(n)
          fs:SetWidth(w)
          fs:SetText(c)
          local wide = min(cols, max(1, math.ceil((ns.StringWidth(fs) + 10) / cw)))
          if col + wide > cols then col, y = 0, y + LINE_H end
          fs:SetPoint("TOPLEFT", frame, "TOPLEFT", x0 + floor(col * cw), -TOP_Y - y)
          fs:SetWidth(floor(wide * cw) - 8)
          fit(fs, { c }, floor(wide * cw) - 8)
          fs.tip, fs.itemTip = nil, nil
          col = col + wide
        end
        if col > 0 then y = y + LINE_H end
      else
        n = n + 1
        local fs = line(n)
        fs:SetPoint("TOPLEFT", frame, "TOPLEFT", x0, -TOP_Y - y)
        fs:SetWidth(w)
        if r.isSecret then fs:SetText(r.secret) else fit(fs, r.parts, w, r.keep) end  -- (never compared or joined)
        fs.tip, fs.itemTip = r.tip, r.itemTip
        r.fs = fs
        y = y + LINE_H
      end
    end
    for i = n + 1, #top.lines do
      local fs = top.lines[i]
      fs:SetText("")
      fs:Hide()
      fs.tip, fs.itemTip = nil, nil
    end
    return max(PORTRAIT, y)
  end
  return top
end

-------------------------------------------------------------------------------
-- the lines beside the portrait: what it is, the deal, each house's prices, how sure they are
-------------------------------------------------------------------------------
local function lastParts(ts, v)
  if not ts then return grey("never listed" .. since()) end
  return grey(string.format("last listed %s at ", (ts % DAY == 0) and day(ts) or when(ts))) .. (v and ns.Money(v) or "?")
end

-- a house's line: value, cheapest, what buyers paid, sold a day, listed now (or when it was last listed)
local function houseParts(h)
  local c = f.chart
  local x = c and c[h]
  local id = f.itemID
  local parts = { colored(h, ns.HouseName(h)) }
  -- (by the item's key: a gear variant's own numbers, never another variant's)
  local now = (h ~= "other" and ns.PriceNow) and ns.PriceNow(f.key or id, h) or {}
  local s = x and x.s or {}
  local mv = now.mv or (s[1] and s[1] > 0 and s[1]) or nil
  local cheapest = now.min or (s[2] and s[2] > 0 and s[2]) or nil
  local listed = now.qty or (x and x.u) or 0
  if listed > 0 or (x and (x.n or 0) > 0) or now.min then
    parts[#parts + 1] = grey("value ") .. (mv and ns.Money(mv) or "-")
    parts[#parts + 1] = grey("cheapest ") .. (cheapest and ns.Money(cheapest) or "-")
    -- what buyers paid: only where someone bought (the app's number; never an asking price)
    local paid = (s[4] and s[4] > 0 and s[4]) or nil
    if paid then parts[#parts + 1] = grey("buyers paid ") .. ns.Money(paid) end
    local spd = now.spd or s[3]
    parts[#parts + 1] = (spd and spd > 0) and (string.format("%g", spd) .. grey(" sold a day")) or grey("no sales seen")
    if listed > 0 then parts[#parts + 1] = listed .. grey(" listed") end
  else
    parts[#parts + 1] = grey("-")
    parts[#parts + 1] = lastParts(ns.LastListed(id, c, h))
  end
  return parts
end

local function houseTip(h)
  local c = f.chart
  local x = c and c[h]
  local s = x and x.s or {}
  local lines = { ns.HouseName(h) }
  local now = (h ~= "other" and ns.PriceNow) and ns.PriceNow(f.key or f.itemID, h) or {}
  if now.live then lines[#lines + 1] = ns.Tone("pos", string.format("Live scan: cheapest %s, %d listed", ns.Money(now.min), now.qty or 0)) end
  if s[1] and s[1] > 0 then lines[#lines + 1] = "Value " .. ns.Money(s[1]) end
  if s[2] and s[2] > 0 then lines[#lines + 1] = string.format("Cheapest %s (%d listed at %d prices)", ns.Money(s[2]), x.u or 0, x.n or 0) end
  if s[4] and s[4] > 0 then lines[#lines + 1] = "Buyers paid " .. ns.Money(s[4]) end
  if s[3] and s[3] > 0 then lines[#lines + 1] = string.format("%g sold a day", s[3]) end
  if s[5] == 1 then lines[#lines + 1] = ns.Tone("pos", "Sales seen")
  elseif s[5] == 2 then lines[#lines + 1] = ns.Tone("neg", "Nobody bought it") end
  local r = f.row
  if h == "home" and r and r.c24 and ns.Pct then lines[#lines + 1] = "24h " .. ns.Pct(r.c24) end
  if not (x and (x.n or 0) > 0) then
    local t = lastText(ns.LastListed(f.itemID, c, h))
    lines[#lines + 1] = t and capFirst(t) or ("Never listed in the app's data" .. since())
  end
  return lines
end

-- how sure the numbers are: sales seen at your house, nobody buying, or asking prices only
local function sureParts(c)
  local x = c and c.home
  local ev = x and x.s and x.s[5]
  local now = ns.PriceNow and ns.PriceNow(f.key or f.itemID, "home") or {}
  if not ev and now.min then ev = now.proven and 1 or 0 end
  if ev == 1 then return { ns.Tone("pos", "Proven") .. grey(": sales seen at " .. ns.HouseName("home")) } end
  if ev == 2 then return { ns.Tone("neg", "Nobody bought it") .. grey(" at the prices listed") } end
  if (x and (x.n or 0) > 0) or now.min then return { ns.Tone("caution", "Unproven") .. grey(": priced from what sellers ask") } end
  return nil
end

-- the item's own text under its facts (Item descriptions): the game's tooltip lines (flavor, Teaches,
-- Use:, Equip:, Chance on hit:), as many as the window's height allows (the rest on hover: the item's
-- tooltip), else a line of plain facts (the app's words: ns.FactLine). Nothing while the game loads it.
local function descRows(id, most)
  if not ns.FeatureOn("itemText") then return {} end
  local lines, plain = ns.ItemTextLines(id)
  local out = {}
  if lines and #lines > 0 then
    ns.SaveItemText(id, lines, plain)
    for i = 1, math.min(most, #lines) do
      local l = lines[i]
      if l.secret then out[#out + 1] = { isSecret = true, secret = l[2], itemTip = id }
      else out[#out + 1] = { parts = { (l[1] == FLAVOR and "|cffffd100" or "|cff1eff00") .. l[2] .. "|r" }, itemTip = id } end
    end
    return out
  end
  if lines then ns.SaveItemText(id, lines, plain) end  -- (the game has none: the app hears so)
  local facts = ns.ItemFactsFor(id)
  local text = facts and ns.FactLine(facts)
  if text then
    out[1] = { parts = { grey(text) }, fact = text, tip = function() return { "About this item", text } end }
  end
  return out
end

local function topRows(c, facts)
  local rows = { { cells = facts.cells } }
  local H = f:GetHeight() or MIN_H
  f.desc = descRows(f.itemID, H >= 600 and 3 or (H >= 540 and 2 or 1))
  for _, r in ipairs(f.desc) do rows[#rows + 1] = r end
  local w = c and c.w
  if w and w.t and w.t ~= "" then
    local tone = w.tone == "good" and "pos" or (w.tone == "bad" and "neg" or "neutral")
    rows[#rows + 1] = { parts = { ns.Tone(tone, w.t) }, tip = function() return { "The deal", w.t } end }
  end
  for i, h in ipairs(HOUSES) do
    rows[#rows + 1] = { parts = houseParts(h), keep = 2, house = i, tip = function() return houseTip(h) end }
  end
  local sure = sureParts(c)
  if sure then
    rows[#rows + 1] = { parts = sure, tip = function()
      return { "How sure", "Proven: the app saw units bought (not cancelled) between its hourly snapshots.",
        "Unproven: priced from what sellers ask; nobody may buy at that price." }
    end }
  end
  return rows
end

-- an item with nothing to chart: why
local function cardNote(facts)
  local out = {}
  local any = false
  for _, h in ipairs(HOUSES) do if ns.LastListed(f.itemID, f.chart, h) then any = true end end
  if any then out[#out + 1] = "Not listed at any auction house in the last 60 days."
  else out[#out + 1] = "Never listed at any auction house" .. since() .. "." end
  if facts.bind == 1 then out[#out + 1] = ns.Tone("caution", "Binds when picked up: it can't be sold at the auction house.") end
  return out
end

-------------------------------------------------------------------------------
-- the sections: Listings, Where to sell, Sources (row lists: name left, number right, more on hover)
-------------------------------------------------------------------------------
local function findAtAH()
  if f.itemID and ns.AtAH and ns.AtAH() and ns.SearchAH then ns.SearchAH(f.itemID) else ns.Print("Open an auction house to search for it.") end
end

local function bookRows()
  local c = f.chart
  local rows = {}
  for _, h in ipairs(HOUSES) do
    local x = c and c[h]
    local levels = {}
    if x and x.b and x.b ~= "" then levels = ns.DecodeBook(x.b) end
    rows[#rows + 1] = { header = ns.HouseName(h), right = #levels > 0 and string.format("%d listed", x.u or 0) or "" }
    if h == "home" and ns.ScanFor then
      local live = ns.ScanFor(f.itemID, "home")
      if live then
        rows[#rows + 1] = { left = ns.Tone("pos", "Live scan"), right = ns.Money(live.min),
          tip = { "Live scan", string.format("Checked at the auction house just now: cheapest %s, %d listed.", ns.Money(live.min), live.qty or 0) },
          more = { { "Find at AH", findAtAH } } }
      end
    end
    if #levels == 0 then
      local t = lastText(ns.LastListed(f.itemID, c, h))
      rows[#rows + 1] = { left = grey("Nothing listed"), right = "",
        tip = { ns.HouseName(h), "Nothing listed in the app's newest snapshot.", t and capFirst(t) or ("Never listed in the app's data" .. since()) } }
    else
      local cum, cost = 0, 0
      for i, l in ipairs(levels) do
        if i > BOOK_ROWS then break end
        cum, cost = cum + l[2], cost + l[1] * l[2]
        rows[#rows + 1] = { left = ns.Money(l[1]), right = "x" .. l[2],
          tip = { string.format("%d at %s each", l[2], ns.Money(l[1])),
            string.format("Buying every unit up to here: %d for %s", cum, ns.Money(cost)),
            "Snapshot " .. when(charts().listings_ts) },
          more = { { "Find at AH", findAtAH } } }
      end
      if (x.n or 0) > #levels then
        rows[#rows + 1] = { left = grey(string.format("+%d more prices", x.n - #levels)), right = "",
          tip = { ns.HouseName(h), string.format("%d prices and %d units listed in all; the cheapest are above.", x.n, x.u or 0) } }
      end
    end
  end
  return rows
end

local function whereRows()
  local c = f.chart
  local w = c and c.w
  local rows = {}
  if w and w.h then
    local hours = w.hours or 48
    for _, row in ipairs({ { "home", w.h }, { "blackwater", w.b } }) do
      local h, r = row[1], row[2]
      if r and r[1] then
        local tip = { ns.HouseName(h), string.format("Sells for %s (posting %d for %dh)", ns.Money(r[1]), w.units or 1, hours) }
        if r[2] then tip[#tip + 1] = string.format("Sells within %dh: %d%%", hours, floor(r[2] * 100 + 0.5)) end
        if r[3] then tip[#tip + 1] = "You'd get " .. ns.Money(r[3]) .. " after the house's cut" end
        if r[4] then tip[#tip + 1] = string.format("Sold a day: %.1f", r[4]) end
        tip[#tip + 1] = string.format("Sales seen: %d, listed now: %d", r[5] or 0, r[6] or 0)
        rows[#rows + 1] = { left = colored(h, ns.HouseName(h)), right = ns.Money(r[1]), tip = tip,
          badge = r[2] and ns.Tone(r[2] >= 0.5 and "pos" or "caution", string.format("%d%%", floor(r[2] * 100 + 0.5))) or nil }
      end
    end
    if w.o then
      rows[#rows + 1] = { left = colored("other", ns.HouseName("other")), right = ns.Money(w.o),
        tip = { ns.HouseName("other"), "Market value " .. ns.Money(w.o) .. ". Blackwater's buyers are mostly the other faction." } }
    end
  end
  -- the patterns this item shows (the Market's: with what to do and how often it worked), else the
  -- chart's own pattern notes
  local pats = {}
  local r = f.row
  for _, s in ipairs(r and r.signals or {}) do
    if #pats >= 6 then break end
    local tip = { s.text or "" }
    local opp = ns.SignalOpportunity and ns.SignalOpportunity(s)
    if opp then tip[#tip + 1] = opp end
    local tr = s.type and ns.TrackText and ns.TrackText(s.type)
    if tr then tip[#tip + 1] = tr end
    pats[#pats + 1] = { left = ns.Tone(toneOf(s.tone), s.text or ""), right = "", tip = tip }
  end
  if #pats == 0 then
    for _, sg in ipairs(c and c.sig or {}) do
      pats[#pats + 1] = { left = ns.Tone(toneOf(sg.tone), sg.text or ""), right = "", tip = { sg.text or "" } }
    end
  end
  if #pats > 0 then
    rows[#rows + 1] = { header = "Patterns" }
    for _, p in ipairs(pats) do rows[#rows + 1] = p end
  end
  return rows
end

local function sourceRows()
  local id = f.itemID
  local info = ns.ItemInfo(id) or {}
  local rows = {}
  if info.vendor then
    rows[#rows + 1] = { icon = "vendor", left = info.vendor[1], right = ns.Money(info.vendor[2]),
      tip = { info.vendor[1], "A merchant who sells it, for " .. ns.Money(info.vendor[2]) .. "." } }
  end
  if info.craft then
    local skill = info.craft[2] and ((info.craft.est and "~" or "") .. info.craft[2])
    rows[#rows + 1] = { icon = "craft", left = info.craft[1] .. (skill and (" " .. skill) or ""),
      right = ns.Money(info.craft[3]),
      tip = { "Crafted", string.format("%s%s: the materials cost %s at today's prices (yours first).", info.craft[1],
        skill and (" (skill " .. skill .. ")") or "", ns.Money(info.craft[3])) } }
  end
  -- (the rare recipe drops only the 1.12 tables list among them, as Drops in and the learn note have them)
  for _, x in ipairs(ns.SourceDrops(id)) do
    local npc, pct = x.npc, ns.ClassicText(x.per10k)  -- (the web's: "52.6%", "0.30%")
    local m = ns.Mob and ns.Mob(npc)
    local name = m and m.name or ("creature " .. npc)
    local tip = { name }
    if m and ns.MobLevelText then tip[#tip + 1] = "Level " .. ns.MobLevelText(m) .. (m.zone and (", " .. m.zone) or "") end
    tip[#tip + 1] = "Drops it in " .. pct .. " of kills."
    -- (where that chance comes from: on hover only, as a tag doesn't fit beside the name at 800x600)
    tip[#tip + 1] = ns.Tone("neutral", ns.SourceDropBasis(id, x))
    tip.actions = { click = "open the creature" }
    rows[#rows + 1] = { icon = "farm", left = name, right = pct,
      tip = tip, opens = true, onClick = function()
        if ns.ShowCreature then f:Hide() ns.ShowCreature(npc) end
      end }
  end
  if info.world then
    rows[#rows + 1] = { icon = "farm", left = "World drop", right = "level " .. info.world .. "+",
      tip = { "World drop", string.format("Any creature from level %d up can drop it, rarely.", info.world) } }
  end
  for _, b in ipairs(info.boxes or {}) do
    local name = ns.ItemName(b[1])
    rows[#rows + 1] = { icon = "buy", left = name, right = string.format("%.1f%%", b[2] / 100), chartItem = b[1],
      tip = { name, string.format("Found in it %.1f%% of the time.", b[2] / 100), actions = { click = "its item view" } },
      opens = true, onClick = function() ns.OpenChart(ns.ChartKey(b[1])) end }
  end
  for _, q in ipairs(info.quests or {}) do
    rows[#rows + 1] = { icon = "quest", left = q, right = "", tip = { q, "A quest that gives it as a reward." } }
  end
  return rows
end

-- Used in, Drops in and the item's text are the item's own: the item view shows them and so does every
-- row's details that shows an item (UI.lua), built here for both. ctx: {id = the item, more = {[key] =
-- true}: the lists shown in full, refresh = fn() after "+N more", leave = fn() before a click opens a tab}

-- "+N more" under a long list: a click shows them all (for this item)
local function moreRow(all, shown, what, key, ctx)
  return { left = grey("+" .. (all - shown) .. " more"), right = "", opens = true,
    tip = { "+" .. (all - shown) .. " more " .. what, "Click to show all " .. all .. ".", actions = { click = "show them all" } },
    onClick = function()
      ctx.more[key] = true
      ctx.refresh()
    end }
end
local function amount(q) return "x" .. string.format("%g", q or 0) end
local function shownOf(ctx, key, all)
  local v = itemView()
  return ctx.more[key] and #all or math.min(#all, v and v.usedin and v.usedin.shown or 5)
end

-- Used in: what each recipe makes (your faction's), how many of it a craft takes, the profession, the
-- skill it needs ("~": estimated) and where it's learned, all on the row (the one list that shows it
-- all); hover: the other materials and the Crafting tab's expected profit; click: the item it makes
local function usedInRows(ctx)
  local all = ns.UsedIn(ctx.id)
  local n = shownOf(ctx, "usedin", all)
  local rows = {}
  for i = 1, n do
    local r = all[i]
    local skill = r.skillText ~= "" and (" " .. r.skillText) or ""
    local tip = { r.name, r.prof .. (skill ~= "" and (", skill" .. skill) or "") .. (r.mine and "" or ": not one of your professions"),
      "Learn it: " .. r.where }
    if #r.others > 0 then
      local parts = {}
      for _, o in ipairs(r.others) do parts[#parts + 1] = string.format("%g", o[2]) .. " " .. ns.AppItemName(o[1]) end
      tip[#tip + 1] = "Also needs " .. table.concat(parts, ", ")
    end
    if r.out ~= 1 then tip[#tip + 1] = "Makes " .. string.format("%g", r.out) .. " a craft" end
    local ev = ns.RecipeExpected and ns.RecipeExpected(r.recipe)
    if ev then tip[#tip + 1] = "Crafting's expected profit: " .. ns.Money(ev) end
    if r.made then tip.actions = { click = "its item view" } end
    rows[#rows + 1] = { icon = "craft", left = r.name .. "  " .. grey(r.prof .. skill .. "  " .. r.where),
      right = amount(r.qty), tip = tip, chartItem = r.made, recipe = r.recipe, expected = ev,
      opens = r.made and true or nil, onClick = r.made and function() ns.OpenChart(ns.ChartKey(r.made)) end or nil }
  end
  if n < #all then rows[#rows + 1] = moreRow(#all, n, "recipes", "usedin", ctx) end
  return rows
end

-- Drops in: a row a zone (or a world or level-wide drop), its best chance and how sure it is; hover:
-- the creatures (or nodes, pools, chests) there; click: its best creature (or the Gathering tab)
local FARM_KINDS = { zone = true, dungeon = true, level = true, world = true }
local function dropsInRows(ctx)
  local all = ns.DropsIn(ctx.id)
  local n = shownOf(ctx, "dropsin", all)
  local rows = {}
  for i = 1, n do
    local r = all[i]
    local tip = {}
    for k, l in ipairs(r.tip or {}) do tip[k] = l end
    local click
    if r.npc and ns.Mob and ns.Mob(r.npc) and ns.ShowCreature then
      tip.actions = { click = "open its likeliest creature" }
      click = function() if ctx.leave then ctx.leave() end ns.ShowCreature(r.npc) end
    elseif r.kind == "mining" or r.kind == "herbalism" or r.kind == "fishing" then
      tip.actions = { click = "open Gathering" }
      click = function() if ctx.leave then ctx.leave() end ns.ShowTab("gathering") end
    end
    rows[#rows + 1] = { icon = FARM_KINDS[r.kind] and "farm" or "gather", left = r.name, right = r.per10k and ns.ClassicText(r.per10k) or "",
      badge = r.verified ~= nil and (r.verified and ns.Badge("kind", "verified") or ns.Badge("unproven", "assumption")) or nil,
      tip = tip, drop = r, opens = click and true or nil, onClick = click }
  end
  if n < #all then rows[#rows + 1] = moreRow(#all, n, "places", "dropsin", ctx) end
  return rows
end

-- the two as sections: the item view's last two, and under a row's own lines in its details when it
-- shows an item (UI.lua), each with its switch (Settings: Used in, Drops in)
ns.ItemSections = {
  { key = "usedin", feature = "usedIn", label = "Used in", rows = usedInRows, empty = "Not a material in any recipe.",
    tip = function() return { "Used in", "The recipes it goes into: what each makes, how many it takes, the profession, "
      .. "the skill it needs and where to learn it. Yours first." } end },
  { key = "dropsin", feature = "dropsIn", label = "Drops in", rows = dropsInRows, empty = "It drops nowhere the app knows of.",
    tip = function() return { "Drops in", "Where it drops, zone by zone: the best chance there and whether WoW: Forever's "
      .. "data verifies it. Gathering, fishing, skinning and chests too." } end },
}
-- the item's text (Item descriptions): up to most lines, as the item view shows them (switch: itemText)
ns.ItemDescRows = descRows

-- the item view's: this item, its lists shown in full until another item opens; a click that opens a
-- tab closes the window
local function chartCtx()
  if not (f.expanded and f.expanded.id == f.itemID) then f.expanded = { id = f.itemID } end
  return { id = f.itemID, more = f.expanded, refresh = function() ns.ChartRefresh() end, leave = function() f:Hide() end }
end
local function itemSection(spec)
  return { key = spec.key, feature = spec.feature, label = spec.label, empty = spec.empty, tip = spec.tip,
           rows = function() return spec.rows(chartCtx()) end }
end

local SECTIONS = {
  { key = "book", label = "Listings", rows = bookRows, empty = "Nothing listed.",
    tip = function() return { "Listings", "What each auction house had listed at the app's newest snapshot ("
      .. when(charts().listings_ts) .. "): the price, and the units at it. Cheapest first." } end },
  { key = "where", label = "Where to sell", rows = whereRows, empty = "No price to sell at yet.",
    tip = function() return { "Where to sell", "Posting at your faction's house or at Blackwater: what it sells for, "
      .. "how much sells in time (the tag), and what you'd get. Then the patterns this item shows." } end },
  { key = "src", label = "Sources", rows = sourceRows, empty = "Nothing in the app's data says where it comes from.",
    tip = function() return { "Sources", "Where it comes from: merchants, crafting, creatures (the chance a kill), "
      .. "world drops, containers and quests." } end },
  itemSection(ns.ItemSections[1]),
  itemSection(ns.ItemSections[2]),
}

-------------------------------------------------------------------------------
-- the chart (or, with nothing to chart, why)
-------------------------------------------------------------------------------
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
    for i, text in ipairs(f.note or {}) do
      local fs = f.cardLines[i]
      if fs then
        fs:Show()
        fs:SetWidth(W - 20)
        fit(fs, { text }, W - 20)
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

-- the auction houses by name, the same everywhere in the addon ("Horde AH", "Alliance AH", "Blackwater")
local function houseLabel(h) return ns.HouseName(h) end

local function statText(h, c, label)
  local s = c.s or {}
  local ev = s[5] == 1 and ns.Tone("pos", "sales seen") or (s[5] == 2 and ns.Tone("neg", "nobody bought") or ns.Tone("neutral", "unproven"))
  return string.format("%s: value %s, cheapest %s, %d listed%s, %s", colored(h, label),
    s[1] and s[1] > 0 and ns.Money(s[1]) or "-", s[2] and s[2] > 0 and ns.Money(s[2]) or "-", c.u or 0,
    (s[3] or 0) > 0 and string.format(", %g sold a day, paid %s", s[3], s[4] and s[4] > 0 and ns.Money(s[4]) or "-") or "", ev)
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
  if not on then ns.CloseDetails(f.sections) end
  f.sections:SetShown(on)
  f.when:SetShown(on)
end

local update

-- the sections shown: every one but those switched off (Settings: Used in, Drops in)
local function activeSecs()
  local out = {}
  for _, s in ipairs(f.secs) do
    if not s.spec.feature or ns.FeatureOn(s.spec.feature) then out[#out + 1] = s end
  end
  return out
end

-- the choice among the sections that share the last column (one a set of sections, made once)
local function choiceFor(list)
  local keys = {}
  for i, s in ipairs(list) do keys[i] = s.key end
  local id = table.concat(keys, ",")
  local c = f.choices[id]
  if not c then
    local opts = {}
    for i, s in ipairs(list) do opts[i] = { value = s.key, label = s.spec.label, tip = s.spec.tip()[2] } end
    c = ns.Choice(f.sections, nil, opts, function() return f.secPick end, function(v)
      ns.db.settings.chartSection = v
      update()
    end)
    f.choices[id] = c
  end
  return c
end

-- lays the window out for its size (resizable, and fullscreen) and the height of the lines beside
-- the portrait
local function layout(topH)
  local W, H = f:GetWidth(), f:GetHeight()
  topH = topH or f.topH or PORTRAIT
  f.topH = topH
  local card = f.itemID ~= nil and not f.tfKey
  local y = TOP_Y + topH + 8
  -- the toolbar: houses on the left, the timeframes on the right (on a row of their own when narrow);
  -- under the chart: the lines, the volume, more numbers. An item with nothing to chart has neither.
  for _, w in ipairs(f.chartOnly) do w:SetShown(not card) end
  local chartTop = y
  if not card then
    f.housesLabel:ClearAllPoints()
    f.housesLabel:SetPoint("LEFT", f, "TOPLEFT", 12, -(y + 11))
    local housesW = ns.StringWidth(f.housesLabel) + 8
    for _, b in ipairs(f.houseButtons) do housesW = housesW + b:GetWidth() + 4 end
    local tfW = f.tf:FitWidth(W - 24)
    f.tf:ClearAllPoints()
    if housesW + tfW + 24 > W - 24 then
      f.tf:SetPoint("TOPLEFT", f, "TOPLEFT", 12, -(y + 26))
      chartTop = y + 50
    else
      f.tf:SetPoint("TOPLEFT", f, "TOPLEFT", W - 12 - tfW, -y)
      chartTop = y + 24
    end
  end
  -- the sections, at the bottom: side by side, or one at a time (picked above them) when narrow
  local avail = H - chartTop - WHEN_H
  local noteH = 16 * #(f.note or {}) + 12
  local secH
  if card then secH = max(SECTION_MIN, avail - noteH - 8)
  else secH = max(SECTION_MIN, min(floor(avail * 0.36), 22 + 12 * 24)) end
  f.sections:ClearAllPoints()
  f.sections:SetPoint("BOTTOMLEFT", f, "BOTTOMLEFT", 12, WHEN_H)
  f.sections:SetPoint("BOTTOMRIGHT", f, "BOTTOMRIGHT", -12, WHEN_H)
  f.sections:SetHeight(secH)
  -- as many columns as fit (each at least SECTION_W for its rows); with more sections than columns,
  -- the last column picks one of the rest (remembered)
  local list = activeSecs()
  local cols = max(1, min(#list, floor((W - 24 + 8) / (SECTION_W + 22 + 8))))
  local colW = floor((W - 24 - 8 * (cols - 1)) / cols)
  local rest = {}
  for i = cols, #list do rest[#rest + 1] = list[i] end
  local choice = #rest > 1 and choiceFor(rest) or nil
  local pick = ns.db.settings.chartSection
  local found = false
  for _, s in ipairs(rest) do if s.key == pick then found = true end end
  f.secPick = found and pick or (rest[1] and rest[1].key)
  for _, c in pairs(f.choices) do c:SetShown(c == choice) end
  f.secChoice = choice
  if choice then
    choice:ClearAllPoints()
    choice:SetPoint("TOPLEFT", f.sections, "TOPLEFT", (cols - 1) * (colW + 8), 0)
    choice:FitWidth(colW - 4)
    choice:Update()
  end
  for _, s in ipairs(f.secs) do
    s.label:Hide()
    s.list:Hide()
  end
  for i, s in ipairs(list) do
    local col = min(i, cols)
    local x = (col - 1) * (colW + 8)
    local picked = i < cols or not choice or s.key == f.secPick
    s.label:SetShown(picked and not choice or (picked and i < cols))
    s.label:ClearAllPoints()
    s.label:SetPoint("TOPLEFT", f.sections, "TOPLEFT", x + 4, -4)
    s.label:SetWidth(colW - 26)
    s.list:SetShown(picked)
    s.list:ClearAllPoints()
    s.list:SetPoint("TOPLEFT", f.sections, "TOPLEFT", x, -24)
    s.list:SetPoint("BOTTOMRIGHT", f.sections, "BOTTOMLEFT", x + colW - 22, 0)
  end
  local short = W < 760
  for _, b in ipairs(f.editor.kind.buttons) do
    f.editor.kind:SetLabel(b.value, short and SHORT_KINDS[b.value] or f.editor.longKinds[b.value] or b.value)
  end
  f.editor.kind:FitWidth(W - 48)
  -- the chart in between
  f.canvas:ClearAllPoints()
  f.canvas:SetPoint("TOPLEFT", f, "TOPLEFT", 12, -chartTop)
  if card then
    f.canvas:SetPoint("BOTTOMRIGHT", f, "TOPRIGHT", -12, -(chartTop + noteH))
  else
    f.canvas:SetPoint("BOTTOMRIGHT", f, "BOTTOMRIGHT", -12, WHEN_H + secH + 6 + 46)
  end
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
  local key, auto = pickedTF()
  f.tfKey, f.tfAuto = key, auto
  local facts = itemFacts(f.itemID)
  f.facts = facts
  f.note = nil
  if not key then f.note = cardNote(facts) end
  local rows = topRows(c, facts)
  local topH = f.top:Set(f.itemID, facts.icon, facts.rgb, rows, f:GetWidth())
  f.hdr = {}
  for _, r in ipairs(rows) do if r.house then f.hdr[r.house] = r.fs end end
  layout(topH)
  f.tf:Update()
  for _, b in ipairs(f.tf.buttons) do
    if b.value ~= "auto" and not ns.ChartHas(c, b.value) then ns.SetButtonColor(b, 0.32, 0.32, 0.32) end
  end
  f.vol:Update()
  for _, b in ipairs(f.lineButtons) do b:Update() end
  local watched = f.key and ns.Watched and ns.Watched(f.key)
  f.watch:SetAction(watched and "watch" or "watchOff")
  f.watch:SetPressed(watched)
  draw()
  if f.secChoice then f.secChoice:Update() end
  for _, s in ipairs(f.secs) do
    local on = not s.spec.feature or ns.FeatureOn(s.spec.feature)
    s.list:Set(on and s.spec.rows() or {}, on and s.spec.empty or "")
  end
  local d = f.sections.details
  if d and d:IsShown() then d:Layout(ns.PageWidth(f.sections)) end
  local r = (ns.Data() or {}).range
  f.when:SetText(r and r.from and string.format("History %s - %s from the auction house API (hourly snapshots)%s", when(r.from), when(r.to),
    not ns.IsLive() and ("  " .. ns.Tone("caution", "not live")) or "") or "")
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
  if f:IsShown() and f.itemID then update() else layout() end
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
  f = ns.Panel("WoWGoldFinderChart", UIParent, 820, 600)
  f.defaultW, f.defaultH = 820, 600
  f:SetPoint("CENTER", 80, 40)
  f:SetFrameStrata("DIALOG")
  ns.Movable(f, "chart")
  ns.CloseButton(f)
  table.insert(UISpecialFrames, "WoWGoldFinderChart")
  -- the actions on the right: Find at AH, watch, alert, fullscreen
  f.full = ns.IconButton(f, "fullscreen", function()
    return f.fullscreen and { "Back to the window", "The item view goes back to the size and place it had." }
      or { "Fullscreen", "The item view fills the screen. Click again to go back." }
  end, function() setFull(not f.fullscreen) end, 22)
  f.full:SetPoint("TOPRIGHT", -34, -7)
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
  f.find = ns.Button(f, "Find at AH", nil, findAtAH, { tip = { "Find at AH", "Searches the auction house for this item (when one is open)." } })
  f.find:SetPoint("RIGHT", f.watch, "LEFT", -8, 0)
  -- the arrow back and the title; the portrait and its lines
  f.top = detailTop(f, f.find, function() f:Hide() end)
  f.title = f.top.title
  f.back = f.top.back
  f.portrait = f.top.portrait
  -- the toolbar: which auction houses (yours as candles, the others as lines) and the timeframe
  f.chartOnly = {}
  f.housesLabel = ns.Text(f, "GameFontNormal")
  f.housesLabel:SetText("Auction house:")
  f.chartOnly[#f.chartOnly + 1] = f.housesLabel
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
    f.chartOnly[#f.chartOnly + 1] = b
  end
  local options = { { value = "auto", label = "Auto" } }
  for _, t in ipairs(TIMEFRAMES) do options[#options + 1] = { value = t.key, label = t.key } end
  f.tf = ns.Choice(f, nil, options, function() return f.tfAuto and "auto" or f.tfKey end, function(v)
    if v ~= "auto" and not ns.ChartHas(f.chart, v) then return end  -- greyed: nothing in its window
    ns.db.settings.chartTF = v ~= "auto" and v or nil
    update()
  end)
  f.chartOnly[#f.chartOnly + 1] = f.tf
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
          local lt = lastText(ns.LastListed(f.itemID, f.chart, "home"))
          GameTooltip:AddLine(string.format("Not listed in the last %s%s.", t.span, lt and ("; " .. lt) or ""), 1, 1, 1, true)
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
  for i = 1, 3 do
    local fs = ns.OneLine(ns.Text(f.canvas, "GameFontHighlight"))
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
    f.chartOnly[#f.chartOnly + 1] = b
  end
  f.vol = ns.Choice(f, "Volume:", {
    { value = "sold", label = "Sold", tip = "Units sold in each candle (sales the app saw)." },
    { value = "listed", label = "Listed", tip = "Units listed on average in each candle." },
  }, function() return ns.db.settings.chartVol or "sold" end, function(v) ns.db.settings.chartVol = v update() end)
  f.vol:SetPoint("LEFT", prevLine, "RIGHT", 16, 0)
  f.chartOnly[#f.chartOnly + 1] = f.vol
  f.more = ns.Button(f, "More numbers", nil, nil, { kind = "ghost", tip = function() return ns.ChartMoreLines() end })
  f.more:SetPoint("TOP", prevLine, "TOP", 0, 0)
  f.more:SetPoint("RIGHT", f, "RIGHT", -12, 0)
  f.chartOnly[#f.chartOnly + 1] = f.more
  -- the sections: a label (hover: what it is) and a row list each, side by side as far as they fit;
  -- the last column picks among the rest (layout: choiceFor)
  f.sections = CreateFrame("Frame", nil, f)
  f.secs, f.choices = {}, {}
  for i, spec in ipairs(SECTIONS) do
    local s = { key = spec.key, spec = spec }
    s.label = ns.OneLine(ns.Text(f.sections, "GameFontNormal"))
    s.label:SetText(spec.label)
    ns.HoverTip(s.label, spec.tip)
    s.list = ns.List(f.sections, 24)
    f.secs[i] = s
  end
  -- at the bottom: where the dates are from
  f.when = ns.OneLine(ns.Text(f, "GameFontDisableSmall"))
  f.when:SetPoint("BOTTOMLEFT", 12, 8)
  f.when:SetPoint("BOTTOMRIGHT", -24, 8)
  -- the alert editor opens here, over the bottom of the window (M9)
  f.editor = ns.AlertEditor(f, function()
    if not f.itemID then return nil end
    return { item = f.itemID, key = f.key, name = f.name }
  end, function() showBottom(true) end)
  f.editor:SetPoint("BOTTOMLEFT", 8, 8)
  f.editor:SetPoint("BOTTOMRIGHT", -24, 8)
  -- in a narrow window: shorter names for the kinds of alert, and the hint cut to fit
  f.editor.longKinds = {}
  for _, b in ipairs(f.editor.kind.buttons) do f.editor.longKinds[b.value] = b:GetText() end
  local sync = f.editor.Sync
  function f.editor:Sync()
    sync(self)
    local w = self.help:GetWidth()
    if w and w > 0 then fit(self.help, { self.help:GetText() or "" }, w) end
  end
  -- drag the corner to resize (remembered); fullscreen and back
  ns.Resizable(f, "chart", MIN_W, MIN_H, max(MIN_W, UIParent:GetWidth() or MIN_W), max(MIN_H, UIParent:GetHeight() or MIN_H))
  f.Layout = function() if f:IsShown() and f.itemID then update() else layout() end end
  if ns.db.settings.chartFull then setFull(true) else layout() end
  f:Hide()
end

-- open the item view for an item key ("2589" or a gear variant "15305:b12736"); opts.house = the
-- auction house it was opened from, opts.row = its Market row
function ns.OpenChart(key, name, opts)
  if not f then build() end
  opts = opts or {}
  key = tostring(key)
  local id = tonumber(key:match("^(%d+)"))
  if id ~= f.itemID then f.expanded = nil end  -- ("+N more": for the item it was clicked on)
  f.itemID, f.key = id, key
  f.name = name or ns.ItemName(id)
  f.house = opts.house == "blackwater" and "blackwater" or "home"
  f.row = opts.row or (ns.MarketRow and (ns.MarketRow(key, f.house) or ns.MarketRow(key, "home"))) or nil
  local items = charts().items or {}
  if not items[key] and id and items[ns.ChartKey(id)] then key = ns.ChartKey(id) f.key = key end  -- another variant's chart
  -- (no chart for any variant: the key stays, and the lines show its own numbers)
  f.chart = ns.ChartEntry(key)
  f.title:SetText(f.name)
  f.editor:Hide()
  ns.CloseDetails(f.sections)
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
-- the game loaded the open item's data (its quality, type, binding): redraw the lines
ns.On("GET_ITEM_INFO_RECEIVED", function(id)
  if f and f:IsShown() and id == f.itemID then update() end
end)
-- ...and its text (the description): drawn when the game has it
ns.On("ITEM_DATA_LOAD_RESULT", function(id, ok)
  if ok and f and f:IsShown() and id == f.itemID then update() end
end)

-- draw the open item view again (a switch changed, a list grew)
function ns.ChartRefresh()
  if f and f:IsShown() and f.itemID then update() end
end

ns.On("WGF_READY", function()
  if hooksecurefunc and HandleModifiedItemClick then
    hooksecurefunc("HandleModifiedItemClick", function(link)
      local id = type(link) == "string" and tonumber(link:match("item:(%d+)"))
      if not ns.ChartModifierDown() then return end
      if id then ns.OpenChart(ns.ChartKey(id)) end
    end)
  end
end)

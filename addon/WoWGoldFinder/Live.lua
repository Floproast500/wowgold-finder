-- WoW Gold Finder: live prices. Blizzard publishes auction data to the app once an hour, and
-- an addon only reads the app's data at /reload, so cheap listings can be gone by the time you
-- look. At an auction house the addon searches the items your tasks would buy, right now, and
-- the quest board drops (or shrinks) tasks whose cheap listings are gone.
local ADDON, ns = ...
if not CreateFrame then return end

local LIVE_FRESH = 15 * 60  -- a live check counts for this long
local AUTO_EVERY = 3 * 60   -- automatic checks at most this often
local MAX_ITEMS = 40        -- per check (the auction house limits searches)
local STEP = 1.2            -- seconds between searches

ns.live = {}                -- [item id] = {ts, house, units (at or under the limit), cheapest, limit}
local queue, wanted = {}, {}
local busy, lastAuto = false, 0
local FULL_COOLDOWN = 15 * 60 -- Blizzard allows one full scan every 15 minutes per account
local FULL_TIMEOUT = 90       -- no answer by then: the scan wasn't allowed yet
local READ_BATCH = 4000       -- auctions read per frame (keeps the game smooth)
local scan                    -- the full scan in progress
ns.scan = nil                 -- the last full scan: {ts, house, auctions, items = {[id] = {ladder, min, qty, mv}}}

function ns.AtAH()
  return AuctionHouseFrame and AuctionHouseFrame:IsShown() and true or false
end

function ns.House()
  return ns.AtBlackwater and ns.AtBlackwater() and "blackwater" or "home"
end

function ns.LiveFor(id, house)
  local l = id and ns.live[id]
  if l and l.house == house and time() - l.ts < LIVE_FRESH then return l end
  return nil
end

function ns.LiveBusy()
  return busy, #queue
end

function ns.FullScanWait()
  return math.max(0, FULL_COOLDOWN - (time() - ((ns.db and ns.db.lastFullScan) or 0)))
end

function ns.FullScanState()
  if not scan then return nil end
  if scan.state == "waiting" then return "waiting", 0 end
  return "reading", scan.n > 0 and math.floor(scan.i / scan.n * 100) or 0
end

-- live data for one item from the last full scan (this auction house, last 15 minutes)
function ns.ScanFor(id, house)
  local s = ns.scan
  if s and s.house == (house or ns.House()) and time() - s.ts < LIVE_FRESH then return s.items[id] end
  return nil
end

local function finishScan()
  local items, nitems = {}, 0
  for id, prices in pairs(scan.raw) do
    local ladder = {}
    for p, q in pairs(prices) do ladder[#ladder + 1] = { p, q } end
    table.sort(ladder, function(a, b) return a[1] < b[1] end)
    local qty = 0
    for _, l in ipairs(ladder) do qty = qty + l[2] end
    -- market value as the app works it out (on every listing, gear or goods as the app knows it)
    local p = ns.Price(id, scan.house == "blackwater") or ns.Price(id, scan.house ~= "blackwater")
    local mv = ns.MarketValue(ladder, p and (p.gear and "items" or "commodities") or nil)
    while #ladder > 40 do table.remove(ladder) end -- the cheap end is what matters
    items[id] = { ladder = ladder, min = ladder[1][1], qty = qty, mv = mv }
    nitems = nitems + 1
  end
  ns.scan = { ts = time(), house = scan.house, auctions = scan.n, items = items }
  local took = time() - scan.started
  scan = nil
  -- what the tasks would buy: from the scan, or a quick search if the scan didn't have it
  local missing = {}
  for _, it in ipairs(ns.LiveItems()) do
    local s = items[it.id]
    if s then
      ns.live[it.id] = { ts = time(), house = ns.scan.house, units = ns.UnitsAtOrUnder(s.ladder, it.max), cheapest = s.min, limit = it.max }
    else
      missing[#missing + 1] = it
    end
  end
  ns.liveDone = time()
  ns.Say("chatScan", string.format("Scanned the whole auction house: %d auctions, %d items (%ds).", ns.scan.auctions, nitems, took))
  if #missing > 0 then ns.LiveCheck(missing) end
  ns.Fire("WGF_SCANNED")
  ns.Fire("WGF_LIVE")
end

-- the whole auction house in one go (at most every 15 minutes)
function ns.FullScan()
  if not ns.AtAH() or not C_AuctionHouse or not C_AuctionHouse.ReplicateItems or scan then return false end
  if ns.FullScanWait() > 0 then return false end
  scan = { state = "waiting", started = time(), house = ns.House() }
  ns.db.lastFullScan = time()
  local ok = pcall(C_AuctionHouse.ReplicateItems)
  if not ok then scan = nil return false end
  local this = scan
  C_Timer.After(FULL_TIMEOUT, function()
    if scan == this and scan.state == "waiting" then
      scan = nil
      ns.Say("chatScan", "The auction house didn't send a full scan (Blizzard allows one every 15 minutes). Checked your tasks' items instead.")
      ns.LiveCheck(ns.LiveItems())
      ns.Fire("WGF_LIVE")
    end
  end)
  ns.Fire("WGF_LIVE")
  return true
end

ns.On("REPLICATE_ITEM_LIST_UPDATE", function()
  if not scan or scan.state ~= "waiting" then return end
  scan.state, scan.i, scan.raw = "reading", 0, {}
  scan.n = C_AuctionHouse.GetNumReplicateItems() or 0
  local ticks = 0
  C_Timer.NewTicker(0.02, function(tk)
    if not scan then tk:Cancel() return end
    local stop = math.min(scan.n, scan.i + READ_BATCH)
    for idx = scan.i, stop - 1 do  -- indexes start at 0
      local _, _, count, _, _, _, _, _, _, buyout, _, _, _, _, _, _, itemID = C_AuctionHouse.GetReplicateItemInfo(idx)
      if itemID and buyout and buyout > 0 and count and count > 0 then
        local unit = math.floor(buyout / count)
        local prices = scan.raw[itemID]
        if not prices then prices = {} scan.raw[itemID] = prices end
        prices[unit] = (prices[unit] or 0) + count
      end
    end
    scan.i = stop
    ticks = ticks + 1
    if scan.i >= scan.n then
      tk:Cancel()
      finishScan()
    elseif ticks % 15 == 0 then
      ns.Fire("WGF_LIVE") -- progress
    end
  end)
end)

local function sendNext()
  if not ns.AtAH() then
    queue, busy = {}, false
    ns.Fire("WGF_LIVE")
    return
  end
  local item = table.remove(queue, 1)
  if not item then
    busy = false
    ns.liveDone = time()
    ns.Fire("WGF_LIVE")
    return
  end
  if C_AuctionHouse.IsThrottledMessageSystemReady and not C_AuctionHouse.IsThrottledMessageSystemReady() then
    table.insert(queue, 1, item)
    C_Timer.After(0.5, sendNext)
    return
  end
  wanted[item.id] = item
  local ok, key = pcall(C_AuctionHouse.MakeItemKey, item.id)
  if ok and key then
    local sorts = { { sortOrder = Enum.AuctionHouseSortOrder and Enum.AuctionHouseSortOrder.Price or 0, reverseSort = false } }
    pcall(C_AuctionHouse.SendSearchQuery, key, sorts, false)
  end
  C_Timer.After(STEP, sendNext)
end

-- items: {{id =, max =}}: what to check, and the most a task would pay
function ns.LiveCheck(items)
  if not ns.AtAH() or not C_AuctionHouse or not C_AuctionHouse.SendSearchQuery then return false end
  local house, seen = ns.House(), {}
  for _, q in ipairs(queue) do seen[q.id] = true end
  local added = 0
  for _, it in ipairs(items) do
    if it.id and not seen[it.id] and added < MAX_ITEMS then
      seen[it.id] = true
      queue[#queue + 1] = { id = it.id, max = it.max or 0, house = house }
      added = added + 1
    end
  end
  if not busy and #queue > 0 then
    busy = true
    ns.Fire("WGF_LIVE")
    sendNext()
  end
  return true
end

local function record(id, rows)
  local w = wanted[id]
  if not w then return end
  wanted[id] = nil
  local units, cheapest = 0, nil
  for _, r in ipairs(rows) do
    if r.price then
      cheapest = cheapest and math.min(cheapest, r.price) or r.price
      if r.price <= w.max then units = units + (r.qty or 1) end
    end
  end
  ns.live[id] = { ts = time(), house = w.house, units = units, cheapest = cheapest, limit = w.max }
  ns.Fire("WGF_LIVE")
end

ns.On("COMMODITY_SEARCH_RESULTS_UPDATED", function(id)
  if not id or not wanted[id] then return end
  local rows = {}
  for i = 1, (C_AuctionHouse.GetNumCommoditySearchResults(id) or 0) do
    local r = C_AuctionHouse.GetCommoditySearchResultInfo(id, i)
    if r then rows[#rows + 1] = { price = r.unitPrice, qty = r.quantity } end
  end
  record(id, rows)
end)

ns.On("ITEM_SEARCH_RESULTS_UPDATED", function(itemKey)
  local id = itemKey and itemKey.itemID
  if not id or not wanted[id] then return end
  local rows = {}
  for i = 1, (C_AuctionHouse.GetNumItemSearchResults(itemKey) or 0) do
    local r = C_AuctionHouse.GetItemSearchResultInfo(itemKey, i)
    if r then rows[#rows + 1] = { price = r.buyoutAmount, qty = r.quantity or 1 } end
  end
  record(id, rows)
end)

-- what the tasks would buy here: accepted quests, the shopping list, then the best tasks
function ns.LiveItems()
  local house, out, seen = ns.House(), {}, {}
  local function add(id, max)
    if id and max and not seen[id] then seen[id] = true out[#out + 1] = { id = id, max = max } end
  end
  for _, q in pairs(ns.db.quests or {}) do
    for _, st in ipairs(q.task.steps or {}) do
      if st["do"] == "buy" and st.house == house then add(st.item, st.max) end
    end
  end
  local d = ns.Data() or {}
  local plan = ns.CurrentPlan and ns.CurrentPlan()
  for _, s in ipairs(plan and plan.shopping or {}) do
    if s.house == house then add(s.item, s.max) end
  end
  local tasks = {}
  for _, t in ipairs(d.tasks or {}) do tasks[#tasks + 1] = t end
  table.sort(tasks, function(a, b) return ns.Expected(a) > ns.Expected(b) end)
  for _, t in ipairs(tasks) do
    for _, st in ipairs(t.steps or {}) do
      if st["do"] == "buy" and st.house == house then add(st.item, st.max) end
    end
  end
  if ns.CraftRows then  -- materials for what you can craft right now
    for _, e in ipairs(ns.CraftRows("now", nil, select(2, ns.Professions()), true)) do
      for _, st in ipairs(e.task.steps or {}) do
        if st["do"] == "buy" and st.house == house then add(st.item, st.max) end
      end
    end
  end
  return out
end

-- the Refresh button: live prices at an auction house, the app's newest data anywhere else
function ns.Refresh()
  if ns.AtAH() then
    if not ns.FullScan() then
      local wait = ns.FullScanWait()
      if wait > 0 and not scan then
        ns.Say("chatScan", string.format("Full scan available again in %d min; checking your tasks' items now.", math.ceil(wait / 60)))
      end
      if not scan then ns.LiveCheck(ns.LiveItems()) end
    end
  else
    ns.Print("Loading the app's newest prices (reloading your interface)...")
    ReloadUI()
  end
end

-- automatic: when the auction house or the quest board opens at an auction house
function ns.AutoLiveCheck()
  if ns.AtAH() and not scan and time() - lastAuto > AUTO_EVERY then
    lastAuto = time()
    if not ns.FullScan() then ns.LiveCheck(ns.LiveItems()) end
  end
end

-- a task as it stands right now: nil (+ what's left) if its cheap listings are gone,
-- a smaller copy if only some are left, or the task itself if it hasn't been checked
function ns.ApplyLive(t, house)
  local scale, have, need, checked, gone = 1, 1, 1, false, nil
  for _, st in ipairs(t.steps or {}) do
    if st["do"] == "buy" and st.house == house and st.item then
      local l = ns.LiveFor(st.item, house)
      if l then
        checked = true
        if l.units <= 0 then gone = gone or { item = st.item, cheapest = l.cheapest, limit = st.max } end
        if (st.qty or 1) > 0 and l.units < (st.qty or 1) and l.units / st.qty < scale then
          scale, have, need = l.units / st.qty, l.units, st.qty  -- (the units left of the ones it buys)
        end
      end
    end
  end
  if gone then return nil, gone end
  if not checked then return t end
  local c = {}
  for k, v in pairs(t) do c[k] = v end
  local expected = ns.Expected(t) / math.max(t.fill or 1, 0.05)  -- the listings are there: no need to discount
  c.live, c.fill = true, 1
  c.ev = math.floor(expected * scale)
  if scale < 1 and t.units and ns.ScaleTask then
    -- only some left: the Plan's own scaling (fewer units sell through faster)
    c.ev, c.ev24 = math.floor(expected + 0.5), t.ev24 and math.floor(t.ev24 / math.max(t.fill or 1, 0.05) + 0.5)
    local s = ns.ScaleTask(c, have, need)
    s.live, s.fill = true, 1
    return s
  elseif scale < 1 then
    c.partial = true
    c.cost = math.floor((t.cost or 0) * scale)
    c.dep = math.floor((t.dep or 0) * scale)
    c.profit = math.floor((t.profit or 0) * scale)
    c.steps = {}
    for i, st in ipairs(t.steps) do
      local s = {}
      for k, v in pairs(st) do s[k] = v end
      if s.qty then s.qty = math.max(1, math.floor(s.qty * scale)) end
      c.steps[i] = s
    end
  end
  return c
end

ns.On("WGF_LIVE", function()
  ns.RefreshOpen()
  if ns.UpdateAHPanel then ns.UpdateAHPanel() end
end)
ns.On("AUCTION_HOUSE_SHOW", function() if ns.FeatureOn("autoScan") then C_Timer.After(1, ns.AutoLiveCheck) end end)
ns.On("AUCTION_HOUSE_CLOSED", function()
  queue, busy = {}, false
  if scan and scan.state == "waiting" then scan = nil end
end)

-- Your own purchases, saved for the app (B9): units you bought vanish from the auction house like
-- any sale, so the app would count your buying as other people's demand. It takes them back out.
-- The game says what was bought, from our Buy button or Blizzard's: COMMODITY_PURCHASED (item, how
-- many) and ITEM_PURCHASED (item).
local function bought(id, qty)
  id, qty = ns.Plain(id), ns.Plain(qty)
  if type(id) ~= "number" or type(qty) ~= "number" or qty <= 0 or not ns.db then return end
  ns.db.ahBuys = ns.db.ahBuys or {}
  local b = ns.db.ahBuys
  b[#b + 1] = { item = id, qty = math.floor(qty), house = ns.House(), ts = time() }
  while #b > 200 do table.remove(b, 1) end
  if ns.RepaintTrades then ns.RepaintTrades() end  -- (Buy counts what you bought)
end
ns.On("COMMODITY_PURCHASED", function(id, qty) bought(id, qty) end)
ns.On("ITEM_PURCHASED", function(id) bought(id, 1) end)

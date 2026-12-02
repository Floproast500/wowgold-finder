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
  for _, s in ipairs(d.shopping or {}) do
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
  return out
end

-- the Refresh button: live prices at an auction house, the app's newest data anywhere else
function ns.Refresh()
  if ns.AtAH() then
    ns.LiveCheck(ns.LiveItems())
  else
    ns.Print("Loading the app's newest prices (reloading your interface)...")
    ReloadUI()
  end
end

-- automatic: when the auction house or the quest board opens at an auction house
function ns.AutoLiveCheck()
  if ns.AtAH() and time() - lastAuto > AUTO_EVERY then
    lastAuto = time()
    ns.LiveCheck(ns.LiveItems())
  end
end

-- a task as it stands right now: nil (+ what's left) if its cheap listings are gone,
-- a smaller copy if only some are left, or the task itself if it hasn't been checked
function ns.ApplyLive(t, house)
  local scale, checked, gone = 1, false, nil
  for _, st in ipairs(t.steps or {}) do
    if st["do"] == "buy" and st.house == house and st.item then
      local l = ns.LiveFor(st.item, house)
      if l then
        checked = true
        if l.units <= 0 then gone = gone or { item = st.item, cheapest = l.cheapest, limit = st.max } end
        if (st.qty or 1) > 0 and l.units < (st.qty or 1) then scale = math.min(scale, l.units / st.qty) end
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
  if scale < 1 then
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
ns.On("AUCTION_HOUSE_SHOW", function() C_Timer.After(1, ns.AutoLiveCheck) end)
ns.On("AUCTION_HOUSE_CLOSED", function() queue, busy = {}, false end)

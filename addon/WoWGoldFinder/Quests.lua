-- WoW Gold Finder: gold-making quests. The quest board picks the best tasks for the gold in
-- your bags, the skills of whoever is with you and where you are; accepted quests show in a
-- small tracker with live progress and waypoints along gathering routes.
local ADDON, ns = ...
if not CreateFrame then return end

local tracker
local wp = {}     -- current waypoint per quest
local skipped = {} -- stops skipped in a row (unreachable on foot) per quest
local pinned = {} -- quests whose stop is on Blizzard's map pin (it clears itself when you arrive)
local ARRIVE_YARDS = 40
local VISIT_SECONDS = 60    -- after arriving: mined something nearby within this long = the stop had a node
local NEAR_YARDS = 70       -- "nearby" for that
local MINED_FRESH = 15 * 60 -- a node you mined comes back after about this long
local pendingVisits = {}    -- stops you just reached: {quest, map, x, y, at}

-------------------------------------------------------------------------------
-- accepting, finishing, abandoning
-------------------------------------------------------------------------------
local function snapshotCounts(task)
  local counts = {}
  for _, st in ipairs(task.steps or {}) do
    if st.item then counts[st.item] = ns.Count(st.item) end
    for _, item in ipairs(st.items or {}) do counts[item] = ns.Count(item) end
  end
  return counts
end

local function nearestWaypoint(task)
  local list = task.waypoints or {}
  if #list == 0 or not task.map then return 1 end
  local _, _, x, y = ns.Where()
  local map = C_Map.GetBestMapForUnit("player")
  if map ~= task.map or not x then return 1 end
  local best, bestD = 1, math.huge
  for i, w in ipairs(list) do
    local dx, dy = w[1] / 1000 - x, w[2] / 1000 - y
    local dist = dx * dx + dy * dy
    if dist < bestD then best, bestD = i, dist end
  end
  return best
end

local function setWaypoint(task, i)
  local w = task.waypoints and task.waypoints[i]
  if not w or not task.map then return end
  pinned[task.id] = nil
  if not ns.FeatureOn("pins") then
    -- (map pins are off: the line to follow still leads there)
  elseif TomTom and TomTom.AddWaypoint and ns.FeatureOn("tomtom") then
    pcall(TomTom.AddWaypoint, TomTom, task.map, w[1] / 1000, w[2] / 1000, { title = task.title .. " (" .. i .. ")" })
  elseif C_Map and C_Map.SetUserWaypoint and UiMapPoint then
    local ok = pcall(C_Map.SetUserWaypoint, UiMapPoint.CreateFromCoordinates(task.map, w[1] / 1000, w[2] / 1000))
    if ok then pinned[task.id] = true end
    if ok and C_SuperTrack and C_SuperTrack.SetSuperTrackedUserWaypoint then
      pcall(C_SuperTrack.SetSuperTrackedUserWaypoint, true)
    end
  end
  if ns.NavigateTo then ns.NavigateTo(task.map, w[1] / 1000, w[2] / 1000, task.title .. " (" .. i .. ")", task.id) end
  if ns.DrawRouteDots then ns.DrawRouteDots() end
end

-- "Copper Vein: 7 spots around it" for a stop (the app sends how many spawn points each stop covers)
local function stopText(w)
  if not w or not w[3] then return "" end
  return string.format("%d %s spot%s", w[3], w[4] and w[4] ~= "" and w[4] or "node", w[3] == 1 and "" or "s")
end
ns.StopText = stopText

-- within ARRIVE_YARDS of a stop (map sizes in yards when the game tells us, else ~2% of the map)
local function closeTo(map, w, x, y, factor)
  local dx, dy = w[1] / 1000 - x, w[2] / 1000 - y
  local ok, ww, hh = false, nil, nil
  if C_Map.GetMapWorldSize then ok, ww, hh = pcall(C_Map.GetMapWorldSize, map) end
  local r = ARRIVE_YARDS * (factor or 1)
  if ok and ww and hh and ww > 0 and hh > 0 then
    return (dx * ww) ^ 2 + (dy * hh) ^ 2 < r * r
  end
  local f = 0.02 * (factor or 1)
  return dx * dx + dy * dy < f * f
end

local function findHint(task)
  local profs = task.profs or task.needs or {}
  local have = {}
  for _, p in ipairs(profs) do have[p] = true end
  if have.Mining and have.Herbalism then return "Find Minerals / Find Herbs" end
  if have.Herbalism then return "Find Herbs" end
  if have.Mining then return "Find Minerals" end
  return nil
end

-- yards between two points of a zone map (permille), when the route data knows the zone
local function yards(map, ax, ay, bx, by)
  if ns.MapToWorld then
    local c, x1, y1 = ns.MapToWorld(map, ax / 1000, ay / 1000)
    local _, x2, y2 = ns.MapToWorld(map, bx / 1000, by / 1000)
    if c then return math.sqrt((x1 - x2) ^ 2 + (y1 - y2) ^ 2) end
  end
  return math.sqrt((ax - bx) ^ 2 + (ay - by) ^ 2) * 3  -- (a zone is roughly 3000 yards across)
end

-- what you've learned about a stop: mined there lately (nothing to find yet), and how often it
-- had a node when you came by (newer: the empty visits after `since`)
local function stopHistory(map, x, y, since)
  local now, fresh, hits, misses, newer = time(), false, 0, 0, 0
  for _, m in ipairs(ns.db.mined or {}) do
    if m[1] == map and now - (m[5] or 0) < MINED_FRESH and yards(map, m[2], m[3], x, y) < NEAR_YARDS then fresh = true end
  end
  for _, v in ipairs(ns.db.visits or {}) do
    if v[1] == map and yards(map, v[2], v[3], x, y) < 25 then
      if v[4] == 1 then hits = hits + 1 else
        misses = misses + 1
        if (v[5] or 0) > (since or 0) then newer = newer + 1 end
      end
    end
  end
  return fresh, hits, misses, newer
end
ns.StopHistory = stopHistory

local VISIT_COOLDOWN = 10 * 60  -- a spot you just checked: not again for this long
local spotScore
local GATHER_SECONDS = 15       -- mining or picking, once you're there

local function playerAt(map)
  local m, _, x, y = ns.Where()
  if m ~= map or not x then return nil end
  return x * 1000, y * 1000
end

-- how much a gathering spot still counts after your empty visits there (ns.SpotTrust, the app's
-- own sum): the app's value for it has the visits it knew of when it wrote its data in it already,
-- so only the ones since count here; a node found there once and it counts in full.
-- -> weight, mined there lately
local function spotTrust(map, s)
  local d = ns.Data() or {}
  local fresh, hits, misses, newer = stopHistory(map, s[1], s[2], d.generated or 0)
  if hits > 0 or misses == 0 or newer == 0 then return 1, fresh end
  local a = (d.gather or {}).assume or {}
  return ns.SpotTrust(newer, a.chance or 0.07, a.dead), fresh
end

-- gathering: the spot most worth going to from where you are (its value for the time it takes
-- to get there, less for each empty visit as spotTrust says), skipping spots you checked lately
-- or just mined.
-- -> index, score
local function bestSpot(q, exclude)
  local list, map = q.task.waypoints, q.task.map
  local px, py = playerAt(map)
  local speed = (UnitLevel("player") or 1) >= 40 and 11 or 7
  local now = time()
  q.visited = q.visited or {}
  for pass = 1, 2 do  -- (second pass: nothing left, so the ones checked lately are fine again)
    local best, bestScore = nil, -1
    for k, s in ipairs(list) do
      if k ~= exclude and (pass == 2 or (q.visited[k] or 0) < now) then
        local w, fresh = spotTrust(map, s)
        if not fresh then
          local d = px and yards(map, px, py, s[1], s[2]) or 0
          local score = (s[3] or 1) * w / (d / speed + GATHER_SECONDS)
          if score > bestScore then best, bestScore = k, score end
        end
      end
    end
    if best then return best, bestScore end
  end
  return exclude and (exclude % #list + 1) or 1, 0
end
ns.BestSpot = bestSpot
function ns.QuestTarget(id) return wp[id] end

-- how worth it one spot is from where you are now (as bestSpot scores them)
spotScore = function(q, k)
  local s, map = q.task.waypoints[k], q.task.map
  if not s then return 0 end
  local px, py = playerAt(map)
  local speed = (UnitLevel("player") or 1) >= 40 and 11 or 7
  local d = px and yards(map, px, py, s[1], s[2]) or 0
  return (s[3] or 1) * spotTrust(map, s) / (d / speed + GATHER_SECONDS)
end

local function distanceTo(q, k)
  local px, py = playerAt(q.task.map)
  local s = q.task.waypoints[k]
  if not px or not s then return nil end
  return yards(q.task.map, px, py, s[1], s[2])
end

-- the next stop worth riding to: not one you just mined out, not one that's been empty every time
local function nextStop(id, q, from)
  if q.task.dynamic then
    q.visited = q.visited or {}
    q.visited[from] = time() + VISIT_COOLDOWN
    return (bestSpot(q, from))
  end
  local list, map = q.task.waypoints, q.task.map
  local k = from
  for _ = 1, #list do
    k = k % #list + 1
    local w = list[k]
    local fresh, hits, misses = stopHistory(map, w[1], w[2])
    if not fresh and not (misses >= 2 and hits == 0) then return k end
  end
  return from % #list + 1  -- everything looks spent: just carry on round the loop
end

-- you came by a stop: did it have a node? (mining near it soon after says yes)
function ns.GatheredAt(map, x, y)
  if not ns.FeatureOn("recordNodes") then return end  -- (Settings: Record nodes you gather)
  for i = #pendingVisits, 1, -1 do
    local v = pendingVisits[i]
    if v.map == map and yards(map, v.x, v.y, x, y) < NEAR_YARDS then
      table.remove(pendingVisits, i)
      ns.db.visits = ns.db.visits or {}
      table.insert(ns.db.visits, { map, v.x, v.y, 1, time() })
    end
  end
end

local function settleVisits()
  if not ns.FeatureOn("recordNodes") then return end
  for i = #pendingVisits, 1, -1 do
    local v = pendingVisits[i]
    if time() - v.at >= VISIT_SECONDS then
      table.remove(pendingVisits, i)
      ns.db.visits = ns.db.visits or {}
      table.insert(ns.db.visits, { v.map, v.x, v.y, 0, time() })
      while #ns.db.visits > 3000 do table.remove(ns.db.visits, 1) end
    end
  end
end
ns.SettleVisits = settleVisits

-- is the minimap showing ore / herbs? (reading it is allowed; switching it is the player's click)
local function trackingOn(kind)
  if not C_Minimap or not C_Minimap.GetNumTrackingTypes or not C_Minimap.GetTrackingInfo then return nil end
  local ok, n = pcall(C_Minimap.GetNumTrackingTypes)
  if not ok or not n then return nil end
  for i = 1, n do
    local ok2, info = pcall(C_Minimap.GetTrackingInfo, i)
    if ok2 and type(info) == "table" and info.name and info.name:find(kind, 1, true) then return info.active and true or false end
  end
  return nil
end

-- you reached a stop: say what to look for, then point at the next one worth going to
local function arrived(id, q)
  skipped[id] = nil
  local list = q.task.waypoints
  local i = wp[id] or 1
  local here = list[i]
  table.insert(pendingVisits, { quest = id, map = q.task.map, x = here[1], y = here[2], at = time() })
  wp[id] = nextStop(id, q, i)
  local nxt = list[wp[id]]
  local find = findHint(q.task)
  local off = find and trackingOn(find:match("Find %a+") or find) == false
  local msg
  if q.task.dynamic then
    local d = distanceTo(q, wp[id])
    msg = string.format("%s spot checked. Next: the %s spot %s away.", here[4] or "Node", nxt[4] or "next",
      d and string.format("%d yards", d) or "a little")
  else
    msg = string.format("Stop %d of %d: %s spawn around here.%s Next: stop %d (%.0f, %.0f).", i, #list,
      here and here[3] and stopText(here) or "nodes", find and (" Turn on " .. find .. " to see them on your minimap.") or "",
      wp[id], nxt[1] / 10, nxt[2] / 10)
  end
  if off then msg = msg .. " |cffff9933" .. find .. " is off: turn it on in your minimap's tracking menu.|r" end
  ns.Say("chatQuests", msg)
  if UIErrorsFrame and UIErrorsFrame.AddMessage and ns.FeatureOn("chatQuests") then
    UIErrorsFrame:AddMessage(string.format("Stop %d reached: look around for %s", i, here and here[4] or "nodes"), 0.25, 1, 0.25)
  end
  if PlaySound and SOUNDKIT and SOUNDKIT.MAP_PING and ns.FeatureOn("sounds") then pcall(PlaySound, SOUNDKIT.MAP_PING) end
  setWaypoint(q.task, wp[id])
  ns.UpdateTracker()
end

-- a stop you can't walk to from here (up a mesa, bridges only): on to the next one
function ns.SkipUnreachableStop(id)
  local q = ns.db and ns.db.quests[id]
  local list = q and q.task.waypoints
  if not list or #list < 2 then return false end
  skipped[id] = (skipped[id] or 0) + 1
  if skipped[id] >= #list then return false end  -- none reachable from here: stop skipping
  local i = wp[id] or 1
  if q.task.dynamic then
    q.visited = q.visited or {}
    q.visited[i] = time() + 3600
    wp[id] = (bestSpot(q, i))
    ns.Say("chatQuests", "That spot can't be reached on foot from where you are (it's up a cliff or across a bridge): going to the next best one.")
    setWaypoint(q.task, wp[id])
    ns.UpdateTracker()
    return true
  end
  wp[id] = i % #list + 1
  ns.Say("chatQuests", string.format("Stop %d can't be reached on foot from where you are (it's up a cliff or across a bridge): going to stop %d instead.", i, wp[id]))
  setWaypoint(q.task, wp[id])
  ns.UpdateTracker()
  return true
end

-------------------------------------------------------------------------------
-- the route on the world map: a dot for every spot a node can spawn, the next stop in green
-------------------------------------------------------------------------------
local dots, layer = {}, nil
-- OpenMap (a seamless world map) draws its own art on the same canvas: through its API, our
-- dots land in the right place on its stitched map and sit above its art
local function openMap()
  local api = OpenMapAPI
  if api and api.IsStitched and api.CanvasFromWorldPos then
    local ok, on = pcall(api.IsStitched)
    if ok and on then return api end
  end
  return nil
end

-- how far the world map is zoomed in: the scale of its canvas (the map zooms by scaling it; 1 when
-- the map can't say), and how wide the map is on screen
local function zoom(W)
  local sc = WorldMapFrame.ScrollContainer
  if type(sc) ~= "table" then sc = nil end
  local s
  for _, o in ipairs({ sc or false, WorldMapFrame }) do
    if o and type(o.GetCanvasScale) == "function" then
      local ok, v = pcall(o.GetCanvasScale, o)
      v = ok and ns.Plain(v) or nil
      if type(v) == "number" and v > 0 then s = v break end
    end
  end
  if not s then return 1, W end
  local view = sc and type(sc.GetWidth) == "function" and ns.Plain(sc:GetWidth())
  if type(view) ~= "number" or view <= 0 then view = W * s end
  return s, view
end

local LINE_GAP = 3.5  -- the line's dots: one every 3.5 dot widths on screen (a clear gap between them)
local MOST_DOTS = 3000

function ns.DrawRouteDots()
  for _, t in ipairs(dots) do t:Hide() end
  if not WorldMapFrame or not WorldMapFrame.GetCanvas or not WorldMapFrame:IsShown() or not ns.db then return end
  local canvas = WorldMapFrame:GetCanvas()
  local mapID = WorldMapFrame.GetMapID and WorldMapFrame:GetMapID()
  if not canvas or not mapID then return end
  local W, H = canvas:GetWidth(), canvas:GetHeight()
  if not W or W <= 0 or not H or H <= 0 then return end
  if not layer then
    layer = CreateFrame("Frame", nil, canvas)
    layer:SetAllPoints(canvas)
  end
  local om = openMap()
  local level = (canvas:GetFrameLevel() or 0) + 1000
  if OpenMapAPI and OpenMapAPI.ArtTopLevel then
    local ok, top = pcall(OpenMapAPI.ArtTopLevel)
    if ok and type(top) == "number" then level = math.max(level, top + 10) end
  end
  layer:SetFrameLevel(math.min(level, 9000))
  -- the dots keep their size on screen at any zoom: drawn on the canvas, they're divided by its
  -- scale (as big as the whole map once showed them zoomed out)
  local scale, view = zoom(W)
  local size, n = math.max(4, view / 180) / scale, 0
  -- where a world point goes on the canvas (0-1 of the canvas map; OpenMap's view can go past it).
  -- anywhere: also past the edges of this map (for measuring)
  local function place(c, x, y, anywhere)
    if om then
      local ok, cx, cy = pcall(om.CanvasFromWorldPos, tonumber(c), x, y)
      if ok and cx then return cx, cy end
      return nil
    end
    if not ns.WorldToMap then return nil end
    local mx, my, mc = ns.WorldToMap(mapID, x, y)
    if mx and mc == c and (anywhere or (mx >= 0 and mx <= 1 and my >= 0 and my <= 1)) then return mx, my end
    return nil
  end
  -- canvas units a yard on this map, near a world point (nil when the point isn't on it)
  local function unitsPerYard(c, x, y)
    local ax, ay = place(c, x, y, true)
    local bx, by = place(c, x + 100, y, true)
    local cx, cy = place(c, x, y + 100, true)
    if not (ax and bx and cx) then return nil end
    local u = (math.sqrt(((bx - ax) * W) ^ 2 + ((by - ay) * H) ^ 2) + math.sqrt(((cx - ax) * W) ^ 2 + ((cy - ay) * H) ^ 2)) / 200
    if u > 0 then return u end
    return nil
  end
  local function dot(cx, cy, s, r, g, b)
    n = n + 1
    local t = dots[n]
    if not t then
      t = layer:CreateTexture(nil, "OVERLAY")
      dots[n] = t
    end
    t:SetColorTexture(r, g, b, 0.95)
    t:SetSize(s, s)
    t:ClearAllPoints()
    t:SetPoint("CENTER", layer, "TOPLEFT", cx * W, -cy * H)
    t:Show()
  end
  local function mapDot(map, mx, my, s, r, g, b)
    if not om and map == mapID then dot(mx, my, s, r, g, b) return end
    if not ns.MapToWorld then return end
    local c, x, y = ns.MapToWorld(map, mx, my)
    if not c then return end
    local cx, cy = place(c, x, y)
    if cx then dot(cx, cy, s, r, g, b) end
  end
  for id, q in pairs(ns.FeatureOn("routeDots") and ns.db.quests or {}) do
    if q.task.map then
      for _, s in ipairs(q.task.spots or {}) do mapDot(q.task.map, s[1] / 1000, s[2] / 1000, size, 1, 0.82, 0) end
      local w = q.task.waypoints and q.task.waypoints[wp[id] or 1]
      if w then mapDot(q.task.map, w[1] / 1000, w[2] / 1000, size * 2.2, 0.25, 1, 0.25) end
    end
  end
  -- the way there: its dots spaced on screen (a clear gap between them at any zoom), so the yards
  -- between them follow the map's scale and the zoom
  local st, line, c = ns.navState, nil, nil
  local path = st and st.path
  if ns.NavWorldPoints and path then
    local u
    for k = 1, #path - 1, 2 do
      u = unitsPerYard(st.cont, path[k], path[k + 1])
      if u then break end
    end
    if u then line, c = ns.NavWorldPoints(size * 0.8 * LINE_GAP / u, MOST_DOTS) end
  end
  for _, p in ipairs(line or {}) do
    local cx, cy = place(c, p[1], p[2])
    local kind = p[3]
    if cx then
      if kind == "lift" then dot(cx, cy, size * 0.8, 0.8, 0.4, 1)
      elseif kind then dot(cx, cy, size * 0.8, 1, 0.6, 0.2)
      else dot(cx, cy, size * 0.8, 0.3, 0.9, 1) end
    end
  end
end

function ns.Accept(task)
  if not ns.db then return end
  if ns.db.quests[task.id] then ns.Print("Already on that quest.") return end
  local q = { task = task, accepted = time(), money0 = GetMoney(), counts0 = snapshotCounts(task), done = {} }
  ns.db.quests[task.id] = q
  -- gathering: every spot worth checking, with its value: the pin leads to the best one from
  -- where you are each time (not round a fixed loop)
  if task.kind == "gather" and task.spots and task.spots[1] and task.spots[1][3] then
    task.waypoints, task.dynamic = task.spots, true
  end
  if task.waypoints and #task.waypoints > 0 then
    wp[task.id] = task.dynamic and (bestSpot(q)) or nearestWaypoint(task)
    setWaypoint(task, wp[task.id])
  end
  ns.Say("chatQuests", "Quest accepted: " .. (task.title or "?"))
  if task.waypoints and #task.waypoints > 0 then
    local find = findHint(task)
    ns.Say("chatQuests", (task.dynamic and "The map pin always leads to the nearest spot worth checking, and skips spots you've just checked or mined. "
        or "Follow the map pin from stop to stop. ")
      .. "Yellow dots on your world map: every spot a node can spawn here."
      .. (find and (" Turn on " .. find .. " (minimap tracking) to see the nodes that are up.") or ""))
  end
  ns.UpdateTracker()
  ns.RefreshOpen()
end

function ns.Finish(id, abandoned)
  local q = ns.db.quests[id]
  if not q then return end
  local minutes = (time() - q.accepted) / 60
  if not abandoned then
    local gathered = ns.GatheredValue(q, ns.Count)
    table.insert(ns.db.results, {
      -- cal: the factor the estimate had from your earlier quests (the app takes it back out)
      task = q.task.id, kind = q.task.kind, title = q.task.title, est = q.task.profit or 0, cal = q.task.cal,
      money = GetMoney() - (q.money0 or GetMoney()), gathered = math.floor(gathered),
      actual = math.floor(gathered + math.max(0, GetMoney() - (q.money0 or GetMoney()))),
      minutes = math.floor(minutes + 0.5), started = q.accepted, finished = time(),
    })
    while #ns.db.results > 200 do table.remove(ns.db.results, 1) end
    ns.Say("chatQuests", string.format("Quest complete: %s (%s, %s%s)", q.task.title or "?", ns.Minutes(minutes),
      q.task.kind == "gather" and "gathered " or (q.task.kind == "farm" and "looted " or "gold change "),
      ns.Money(q.task.kind == "gather" and gathered or (q.task.kind == "farm" and (gathered + math.max(0, GetMoney() - q.money0)))
        or (GetMoney() - q.money0))))
    if PlaySound and SOUNDKIT and ns.FeatureOn("sounds") then pcall(PlaySound, SOUNDKIT.IG_QUEST_LIST_COMPLETE) end
  end
  ns.db.quests[id] = nil
  wp[id] = nil
  pinned[id] = nil
  if ns.navState and ns.navState.quest == id and ns.NavigateStop then ns.NavigateStop() end
  ns.DrawRouteDots()
  ns.UpdateTracker()
  ns.RefreshOpen()
end

-------------------------------------------------------------------------------
-- the tracker
-------------------------------------------------------------------------------
local HOUSE = { home = "your faction's auction house", blackwater = "a Blackwater auction house" }
-- steps the addon can't see happen: you tick these off yourself (posting, crafting and selling to
-- a vendor tick themselves when Steps tick themselves is on; a click still works)
local MANUAL = { post = true, craft = true, vendor = true, disenchant = true, learn = true }
local AUTO = { post = "Ticks itself off as you post it. Click to tick it off by hand.",
               craft = "Ticks itself off as the made items reach your bags. Click to tick it off by hand.",
               vendor = "Ticks itself off as you sell it to a merchant. Click to tick it off by hand." }

function ns.StepText(st, task)
  local d = st["do"]
  if d == "buy" then
    return string.format("Buy %d %s for %s or less each at %s", st.qty or 0, ns.ItemName(st.item), ns.Money(st.max),
      HOUSE[st.house] or "the auction house")
  elseif d == "post" then
    return string.format("Post %d %s at %s each at %s", st.qty or 0, ns.ItemName(st.item), ns.Money(st.price),
      HOUSE[st.house] or "the auction house")
  elseif d == "craft" then
    return string.format("Craft %d x %s", st.qty or 0, st.recipe or ns.ItemName(st.item))
  elseif d == "have" then
    return string.format("Use %d %s from your bags", st.qty or 0, ns.ItemName(st.item))
  elseif d == "vendor_buy" then
    return string.format("Buy %d %s from a vendor (%s each)", st.qty or 0, ns.ItemName(st.item), ns.Money(st.price))
  elseif d == "learn" then
    if st.item then
      return string.format("Learn %s: buy %s for %s or less at %s", st.recipe or "the recipe", ns.ItemName(st.item),
        ns.Money(st.max), HOUSE[st.house] or "the auction house")
    end
    return string.format("Learn %s from your profession trainer", st.recipe or "the recipe")
  elseif d == "vendor" then
    return string.format("Sell %d %s to any vendor", st.qty or 0, ns.ItemName(st.item))
  elseif d == "disenchant" then
    return string.format("Disenchant the %d %s and sell the materials", st.qty or 0, ns.ItemName(st.item))
  elseif d == "gather" then
    return string.format("Gather in %s for %d minutes (follow the waypoints)", st.zone or task.zone or "the zone", st.minutes or 60)
  elseif d == "farm" then
    return string.format("Kill %s in %s for %d minutes (follow the waypoints)", st.name or "them", st.zone or task.zone or "the zone", st.minutes or 60)
  end
  return tostring(d)
end

local function stepLine(q, i)
  local st = q.task.steps[i]
  local p, prog = ns.StepProgress(q, i, ns.Count)
  local what = ns.StepText(st, q.task)
  local color = p >= 1 and "|cff40ff40" or "|cffffffff"
  local suffix = ""
  if p < 1 then
    if prog then suffix = "  |cffaaaaaa" .. prog .. "|r" end
  end
  return color .. "- " .. what .. "|r" .. suffix, p, what
end

local function finishDone()
  if not ns.FeatureOn("autoFinish") then return end
  for id, q in pairs(ns.db.quests) do
    local n = #(q.task.steps or {})
    if n > 0 and ns.StepProgress(q, n, ns.Count) >= 1 and ns.QuestDone(q, ns.Count) then
      C_Timer.After(0.5, function() if ns.db.quests[id] then ns.Finish(id) end end)
    end
  end
end

function ns.UpdateTracker()
  if not ns.db then return end
  finishDone()
  if not ns.FeatureOn("tracker") then
    if tracker then tracker:Hide() end
    return
  end
  if not tracker then
    tracker = ns.Panel("WoWGoldFinderTracker", UIParent, 320, 60, nil)
    tracker:SetPoint("RIGHT", UIParent, "RIGHT", -60, 120)
    tracker:SetBackdropColor(0, 0, 0, 0.55)
    ns.Movable(tracker, "tracker")
    tracker.head = ns.OneLine(tracker:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall"))
    tracker.head:SetPoint("TOPLEFT", 10, -7)
    tracker.head:SetPoint("TOPRIGHT", -10, -7)
    tracker.head:SetJustifyH("LEFT")
    tracker.head:SetText("|cffffd700Gold Finder quests|r")
    tracker:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_LEFT")
      GameTooltip:SetText("Gold Finder quests", 1, 0.82, 0)
      GameTooltip:AddLine("Drag to move. Hover a line for what a click does.", 1, 1, 1, true)
      GameTooltip:Show()
    end)
    tracker:SetScript("OnLeave", function() GameTooltip:Hide() end)
    tracker.lines = {}
  end
  local n, y = 0, -22
  local any = false
  for id, q in pairs(ns.db.quests) do
    any = true
    n = n + 1
    local head = tracker.lines[n]
    if not head or not head.isHead then
      head = CreateFrame("Button", nil, tracker)
      head.isHead = true
      head:SetHeight(16)
      head.text = ns.OneLine(head:CreateFontString(nil, "OVERLAY", "GameFontNormal"))
      head.text:SetAllPoints()
      head.text:SetJustifyH("LEFT")
      head:RegisterForClicks("LeftButtonUp", "RightButtonUp")
      if tracker.lines[n] then tracker.lines[n]:Hide() end
      tracker.lines[n] = head
    end
    head:ClearAllPoints()
    head:SetPoint("TOPLEFT", 10, y)
    head:SetPoint("TOPRIGHT", -10, y)
    head.text:SetText(q.task.title or "?")
    head:SetScript("OnClick", function(_, button)
      if button == "RightButton" then ns.Finish(id, true) ns.Say("chatQuests", "Quest abandoned.") else ns.Toggle("quests") end
    end)
    head:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_LEFT")
      GameTooltip:SetText(q.task.title or "?", 1, 0.82, 0, 1, true)
      GameTooltip:AddLine("Left-click: open the quest board", 1, 1, 1)
      GameTooltip:AddLine("Right-click: abandon this quest", 1, 0.5, 0.5)
      GameTooltip:Show()
    end)
    head:SetScript("OnLeave", function() GameTooltip:Hide() end)
    head:Show()
    y = y - 16
    for i = 1, #q.task.steps do
      n = n + 1
      local l = tracker.lines[n]
      if not l or l.isHead then
        l = CreateFrame("Button", nil, tracker)
        l:SetHeight(14)
        l.text = ns.OneLine(l:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall"))
        l.text:SetAllPoints()
        l.text:SetJustifyH("LEFT")
        if tracker.lines[n] then tracker.lines[n]:Hide() end
        tracker.lines[n] = l
      end
      local text, p, plain = stepLine(q, i)
      l:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_LEFT")
        GameTooltip:SetText(plain, 1, 1, 1, 1, true)
        local kind = q.task.steps[i]["do"]
        if AUTO[kind] and ns.FeatureOn("autoSteps") then
          GameTooltip:AddLine(AUTO[kind], 0.7, 0.7, 0.7, true)
        elseif MANUAL[kind] then
          GameTooltip:AddLine("Click when you've done this (click again to undo).", 0.7, 0.7, 0.7, true)
        else
          GameTooltip:AddLine("Ticks itself off as the items reach your bags.", 0.7, 0.7, 0.7, true)
        end
        GameTooltip:Show()
      end)
      l:SetScript("OnLeave", function() GameTooltip:Hide() end)
      l:ClearAllPoints()
      l:SetPoint("TOPLEFT", 16, y)
      l:SetPoint("TOPRIGHT", -10, y)
      l.text:SetText(text)
      -- click a step you've done by hand (posted, crafted, vendored) to tick it off
      l:SetScript("OnClick", function()
        q.done[i] = not q.done[i] or nil
        ns.UpdateTracker()
      end)
      l:Show()
      y = y - 14
    end
    if q.task.waypoints and #q.task.waypoints > 0 then
      n = n + 1
      local l = tracker.lines[n]
      if not l or l.isHead then
        l = CreateFrame("Button", nil, tracker)
        l:SetHeight(14)
        l.text = ns.OneLine(l:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall"))
        l.text:SetAllPoints()
        l.text:SetJustifyH("LEFT")
        if tracker.lines[n] then tracker.lines[n]:Hide() end
        tracker.lines[n] = l
      end
      local i = wp[id] or 1
      local w = q.task.waypoints[i]
      l:ClearAllPoints()
      l:SetPoint("TOPLEFT", 16, y)
      l:SetPoint("TOPRIGHT", -10, y)
      if q.task.dynamic then
        local d = distanceTo(q, i)
        l.text:SetText(string.format("  Next: %s spot%s", w[4] or "node", d and string.format(", %d yards", d) or ""))
      else
        l.text:SetText(string.format("  Stop %d of %d at %.0f, %.0f%s", i, #q.task.waypoints, w[1] / 10, w[2] / 10,
          w[3] and (": " .. stopText(w)) or ""))
      end
      l:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
        GameTooltip:SetText(string.format("Stop %d of %d", i, #q.task.waypoints), 1, 0.82, 0)
        GameTooltip:AddLine("The map pin points at a real spawn spot. Nodes spawn on some of the spots around it "
          .. "(the yellow dots on your world map), not all of them at once.", 1, 1, 1, true)
        local find = findHint(q.task)
        if find then GameTooltip:AddLine("Turn on " .. find .. " in your minimap tracking to see the nodes that are up.", 0.6, 0.9, 1, true) end
        GameTooltip:AddLine("When you get close, the pin moves on to the next stop by itself.", 0.7, 0.7, 0.7, true)
        GameTooltip:AddLine("Click: skip this stop.", 0.7, 0.7, 0.7, true)
        GameTooltip:Show()
      end)
      l:SetScript("OnLeave", function() GameTooltip:Hide() end)
      l:SetScript("OnClick", function()
        if q.task.dynamic then
          q.visited = q.visited or {}
          q.visited[wp[id] or 1] = time() + VISIT_COOLDOWN
          wp[id] = (bestSpot(q, wp[id]))
        else
          wp[id] = (wp[id] or 1) % #q.task.waypoints + 1
        end
        setWaypoint(q.task, wp[id])
        ns.UpdateTracker()
      end)
      l:Show()
      y = y - 14
    end
    y = y - 6
  end
  for i = n + 1, #tracker.lines do tracker.lines[i]:Hide() end
  tracker:SetHeight(-y + 4)
  tracker:SetShown(any)
end

-- move to the next stop when you get close to the current one
local ticker
ns.On("WGF_READY", function()
  ns.UpdateTracker()
  if not C_Timer then return end
  ticker = C_Timer.NewTicker(2, function()
    settleVisits()
    if not next(ns.db.quests) then return end
    local map = C_Map.GetBestMapForUnit("player")
    for id, q in pairs(ns.db.quests) do
      local list = q.task.waypoints
      if list and #list > 0 and q.task.map == map then
        if not wp[id] then
          wp[id] = q.task.dynamic and (bestSpot(q)) or nearestWaypoint(q.task)
          setWaypoint(q.task, wp[id])
        end
        -- gathering: wandered off (mining what your minimap showed)? if a clearly better spot is
        -- now closer, lead there instead (both moves are the "next stop by itself" switch)
        local auto = ns.FeatureOn("autoAdvance")
        if auto and q.task.dynamic and time() - (q.rechecked or 0) >= 6 then
          q.rechecked = time()
          local k, score = bestSpot(q)
          local now = spotScore(q, wp[id])
          if k ~= wp[id] and score > 1.4 * now then
            wp[id] = k
            setWaypoint(q.task, k)
            ns.UpdateTracker()
          end
        end
        local pos = C_Map.GetPlayerMapPosition(map, "player")
        local w = list[wp[id]]
        if pos and w then
          local x, y = ns.XY(pos)
          -- arrived, or Blizzard cleared the pin because you got there first
          local cleared = pinned[id] and C_Map.HasUserWaypoint and not C_Map.HasUserWaypoint()
          if auto and x and (closeTo(map, w, x, y) or (cleared and closeTo(map, w, x, y, 3))) then
            arrived(id, q)
          end
        end
      end
    end
  end)
end)

-------------------------------------------------------------------------------
-- steps that tick themselves (Settings: Steps tick themselves): posting (each auction the auction
-- house makes, from our Post button or Blizzard's: WGF_POSTED, AuctionHouse.lua's post tracker, the
-- same one the post log uses, so a post counts once), crafting (the made item reaches your bags)
-- and selling to a vendor (at a merchant, the item leaves your bags and your money goes up).
-- A click on the step still ticks it off by hand.
-------------------------------------------------------------------------------
local function eachStep(kind, fn)
  for _, q in pairs(ns.db and ns.db.quests or {}) do
    for i, st in ipairs(q.task.steps or {}) do
      if st["do"] == kind and st.item and not (q.done and q.done[i]) then fn(q, i, st) end
    end
  end
end

local function credit(q, i, st, n)
  if n <= 0 then return end
  q.auto = q.auto or {}
  q.done = q.done or {}
  q.auto[i] = math.min(st.qty or 1, (q.auto[i] or 0) + n)
  if q.auto[i] >= (st.qty or 1) then q.done[i] = true end
end

-- seen: item -> how many you had; what has left your bags since goes to that kind's steps in turn
local function snapshot(kind, seen)
  for k in pairs(seen) do seen[k] = nil end
  eachStep(kind, function(_, _, st) seen[st.item] = ns.Count(st.item) or 0 end)
end
local function handOut(kind, seen)
  local gone = {}
  for item, was in pairs(seen) do gone[item] = math.max(0, was - (ns.Count(item) or 0)) end
  local any = false
  eachStep(kind, function(q, i, st)
    local n = math.min(gone[st.item] or 0, (st.qty or 1) - ((q.auto or {})[i] or 0))
    if n > 0 then
      credit(q, i, st, n)
      gone[st.item] = gone[st.item] - n
      any = true
    end
  end)
  for item in pairs(seen) do seen[item] = ns.Count(item) or 0 end
  return any
end

local atMerchant, merchantSeen, merchantMoney = false, {}, 0

-- the quest steps your bags and money say are done
function ns.AutoTickSteps()
  if not ns.db or not ns.FeatureOn("autoSteps") then return false end
  local any = false
  if atMerchant and GetMoney() > merchantMoney then
    if handOut("vendor", merchantSeen) then any = true end
    merchantMoney = GetMoney()
  end
  -- crafts: the made item in your bags beyond what you had when you took the quest (the most seen)
  eachStep("craft", function(q, i, st)
    local made = (ns.Count(st.item) or 0) - ((q.counts0 or {})[st.item] or 0)
    local have = (q.auto or {})[i] or 0
    if made > have then
      credit(q, i, st, made - have)
      any = true
    end
  end)
  if any then ns.UpdateTracker() end
  return any
end

-- an auction made: its units go to the post steps for that item, in turn
ns.On("WGF_POSTED", function(item, units)
  if not ns.db or not ns.FeatureOn("autoSteps") or type(item) ~= "number" then return end
  local left, any = units or 1, false
  eachStep("post", function(q, i, st)
    local n = math.min(left, (st.qty or 1) - ((q.auto or {})[i] or 0))
    if st.item == item and n > 0 then
      credit(q, i, st, n)
      left, any = left - n, true
    end
  end)
  if any then ns.UpdateTracker() end
end)
ns.On("MERCHANT_SHOW", function() atMerchant = true merchantMoney = GetMoney() snapshot("vendor", merchantSeen) end)
ns.On("MERCHANT_CLOSED", function() ns.AutoTickSteps() atMerchant = false end)
ns.On("PLAYER_MONEY", function() ns.AutoTickSteps() end)
ns.On("WGF_BAGS", function() if not ns.AutoTickSteps() then ns.UpdateTracker() end end)
-- the world map: the dots are drawn again when it opens, shows another map or zooms (their size
-- and spacing on screen stay the same)
local hookedMap
function ns.HookWorldMap()
  local wm = WorldMapFrame
  if not wm or not wm.HookScript or hookedMap == wm then return end
  hookedMap = wm
  wm:HookScript("OnShow", function() ns.DrawRouteDots() end)
  if hooksecurefunc then
    for _, name in ipairs({ "OnMapChanged", "OnCanvasScaleChanged" }) do
      if wm[name] then pcall(hooksecurefunc, wm, name, function() ns.DrawRouteDots() end) end
    end
  end
end

ns.On("WGF_READY", function()
  ns.HookWorldMap()
  -- OpenMap: redraw when its stitched view pans or zooms
  if OpenMapAPI and OpenMapAPI.RegisterCallback then
    local redraw = function() ns.DrawRouteDots() end
    pcall(OpenMapAPI.RegisterCallback, ns, "OpenMap_ViewChanged", redraw)
    pcall(OpenMapAPI.RegisterCallback, ns, "OpenMap_StitchedChanged", redraw)
  end
end)
ns.On("PLAYER_MONEY", function() ns.UpdateTracker() end)

-------------------------------------------------------------------------------
-- the quest board (the Plan tab)
-------------------------------------------------------------------------------
local RANK_HELP = {
  gold = "the most profit for every gold you put in, per day it's tied up",
  hour = "the most profit for every hour you play (gathering counts)",
  quick = "the most gold actually back in your bags within a day",
}
local RANK_NAME = { gold = "Return on gold", hour = "Profit per hour", quick = "Quickest gold" }
function ns.PlanMode() return ns.db.settings.mode or "gold" end

-- what the summary's hover says: the totals, the choices behind them, your quest and paper record
local function summaryLines(page)
  local t = page.totals
  local lines = { "Your plan" }
  if t and t.profit > 0 then
    lines[#lines + 1] = string.format("Spend %s (%s of it deposits, back when things sell), make about %s.", ns.Money(t.cost + (t.deposits or 0)),
      ns.Money(t.deposits or 0), ns.Money(t.profit))
    lines[#lines + 1] = string.format("Profit within a day: %s. Play time: %s. Left over: %s.", ns.Money(t.ev24 or 0), ns.Minutes(t.play), ns.Money(t.left or 0))
    if (t.promised or 0) > t.profit + 0.5 then lines[#lines + 1] = "If it all sells: +" .. ns.Money(t.promised) .. "." end
    if (t.slowest or 0) > 0 then lines[#lines + 1] = "All sold within " .. ns.Hours(t.slowest) .. "." end
  end
  local c = page.choices
  if c then
    lines[#lines + 1] = " "
    lines[#lines + 1] = string.format("Ranked by %s: %s.", RANK_NAME[c.mode] or c.mode, RANK_HELP[c.mode] or "")
    lines[#lines + 1] = "Planning for " .. c.who .. ". " .. c.unproven .. "."
    lines[#lines + 1] = c.spend .. "."
  end
  local rec = ns.QuestRecordLines(ns.db.results)
  if rec then
    lines[#lines + 1] = " "
    for _, l in ipairs(rec) do lines[#lines + 1] = l end
  end
  local paper = ns.PaperText((ns.Data() or {}).paper)
  if paper then
    lines[#lines + 1] = " "
    lines[#lines + 1] = paper
  end
  -- your play sessions against the Plan's gold an hour (Export.lua, build plan K1)
  local sessions = ns.SessionRecordText and ns.SessionRecordText(t)
  if sessions then
    lines[#lines + 1] = " "
    lines[#lines + 1] = sessions
  end
  return lines
end

local function build(page)
  -- row 1: which list (no caption); row 2: Rank by, Plan for, Include unproven (they wrap when narrow)
  page.section = ns.Choice(page, nil, {
    { value = "plan", label = "Plan", tip = "The tasks picked for your gold, best first." },
    { value = "left", label = "Left out", tip = "Tasks the plan considered but left out, and why." },
    { value = "gone", label = "Gone", tip = "Tasks whose cheap listings are gone (checked live at the auction house)." },
  }, function() return ns.db.settings.planView or "plan" end,
     function(v) ns.db.settings.planView = v ns.RefreshOpen() end)
  page.rank = ns.Choice(page, "Rank by:", {
    { value = "gold", label = RANK_NAME.gold, tip = "Fill your gold with the tasks that give " .. RANK_HELP.gold .. "." },
    { value = "hour", label = RANK_NAME.hour, tip = "Fill your gold with the tasks that give " .. RANK_HELP.hour .. "." },
    { value = "quick", label = RANK_NAME.quick, tip = "Fill your gold with the tasks that give " .. RANK_HELP.quick .. "." },
  }, ns.PlanMode,
     function(v) ns.db.settings.mode = v ns.db.settings.modeChosen = true ns.RefreshOpen() end)
  page.who = ns.Choice(page, "Plan for:", {
    { value = false, label = "Just me", tip = "Only tasks you can do with your own professions." },
    { value = true, label = "My party", tip = "Also tasks that need your party members' professions." },
  }, function() return ns.db.settings.party and true or false end,
     function(v) ns.db.settings.party = v ns.RefreshOpen() end)
  page.show = ns.ToggleButton(page, "Include unproven", function() return ns.db.settings.unproven end,
    function(v) ns.db.settings.unproven = v and true or false ns.RefreshOpen() end,
    "Also tasks priced from what sellers ask. Riskier: nobody may buy at that price.")
  -- what the plan may spend (row 1, right): all your gold, all but a quarter, or a set amount
  page.spend = ns.Cycle(page, "Spend:", {
    { value = "all", label = "All my gold" },
    { value = "keep", label = "Keep 25%" },
    { value = "fixed", label = "Set amount" },
  }, function() return ns.db.settings.budget or "all" end,
     function(v) ns.db.settings.budget = v ns.RefreshOpen() end)
  page.spend.tipTitle = "What the plan may spend"
  page.spend.tipLines = function() return { "All my gold: everything in your bags. Keep 25%: a quarter stays. Set amount: up to the gold you type." } end
  page.gold = ns.SearchBox(page, "Gold:", 50, function(text)
    local v = tonumber(text)
    if v and v >= 0 then ns.db.settings.budgetGold = v ns.RefreshOpen() end
  end)
  -- the Plan's own minimums: tasks under them drop out at once (the app sends those too)
  page.minProfit = ns.TabSetting(page, "plan_min_profit")
  page.minRoi = ns.TabSetting(page, "plan_min_roi")
  -- under the toolbar the summary (hover: the totals and the choices behind them) and the status
  -- line, each taking a second line when it doesn't fit
  page.toolbar = ns.Toolbar(page, 0)
  page.toolbar:Add(page.section)
  page.toolbar:Add(page.gold, { right = true })
  page.toolbar:Add(page.spend, { right = true })
  page.toolbar:Add(page.rank, { newLine = true })
  page.toolbar:Add(page.who)
  page.toolbar:Add(page.show)
  page.toolbar:Add(page.minProfit)
  page.toolbar:Add(page.minRoi)
  page.summary = ns.Wrap(ns.Text(page, "GameFontHighlight"))
  page.summaryHover = ns.HoverTip(page.summary, function() return summaryLines(page) end)
  -- the status line: only the live check (or that the prices are old)
  page.status = ns.Wrap(ns.Text(page, "GameFontDisableSmall"))
  page.list = ns.List(page, 38)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.hint = ns.Hint(page, "Click a task for details. Shift-click: post to party.",
    { "A task's details have its steps and a button to start it as a quest (it shows in your tracker)." })
  function page:Layout(w)
    ns.Stack(self, self.toolbar:Layout(w), { self.summary, self.status }, self.list)
  end
end

-- play: the task's minutes for you (ns.TaskPlay: gathering adds the way there)
local function taskTip(t, who, active, play)
  local lines = { t.title or "?" }
  lines[#lines + 1] = string.format("Expected profit: %s%s%s", ns.SignedMoney(ns.Expected(t)), ns.IfAllSells(t),
    t.verified and "" or ("  " .. ns.Tone("caution", "(unproven: priced from asking prices)")))
  if (t.cost or 0) > 0 then
    lines[#lines + 1] = "Costs: " .. ns.Money(t.cost) .. ((t.dep or 0) > 0 and ("  + " .. ns.Money(t.dep) .. " deposit (back when it sells)") or "")
  end
  lines[#lines + 1] = string.format("Takes about %s to do; sold %s", ns.Minutes(play or t.play), t.sell_h and t.sell_h <= 0 and "instantly" or "within " .. ns.Hours(t.sell_h))
  if t.fill and t.fill < 0.95 then
    lines[#lines + 1] = ns.Tone("caution", string.format("About %d%% chance the cheap listings are still there", t.fill * 100))
  end
  if t.st and t.st < 0.95 then
    lines[#lines + 1] = ns.Tone("neutral", string.format("About %d%% likely sells within 2 days (listings ahead of yours, bursty sales).", math.floor(t.st * 100 + 0.5)))
  end
  if t.cal and t.cal ~= 1 then
    lines[#lines + 1] = ns.Tone("neutral", string.format("Estimate x%.2f: how your past quests of this kind went.", t.cal))
  end
  if #who > 0 then lines[#lines + 1] = "Who: " .. table.concat(who, ", ") end
  lines[#lines + 1] = " "
  lines[#lines + 1] = "Steps:"
  for i, st in ipairs(t.steps or {}) do lines[#lines + 1] = i .. ". " .. ns.StepText(st, t) end
  lines[#lines + 1] = " "
  if active then
    lines[#lines + 1] = ns.Tone("pos", "You're on this quest (see your tracker).")
    ns.TipFooter(lines, { shift = "post it to party chat" })
  else
    ns.TipFooter(lines, { click = "start this as a quest", shift = "post it to party chat" })
  end
  return lines
end

ns.TaskTip = taskTip

-- the status line: the live check only (STATES.md: scanning = waiting, checked = live, old = info)
local function statusText(livecount, gone)
  local running, left = false, 0
  if ns.LiveBusy then running, left = ns.LiveBusy() end
  local fstate, fpct
  if ns.FullScanState then fstate, fpct = ns.FullScanState() end
  local atAH = ns.AtAH and ns.AtAH()
  if fstate == "waiting" then
    return ns.Tone("caution", "Asking the auction house for a full scan...")
  elseif fstate == "reading" then
    return ns.Tone("caution", string.format("Scanning the whole auction house... %d%%", fpct or 0))
  elseif running then
    return ns.Tone("caution", string.format("Checking live prices... (%d to go)", left))
  elseif livecount > 0 or gone > 0 then
    return ns.Tone("pos", string.format("Checked live just now: %d still there, %d gone.", livecount, gone))
  elseif (ns.DataAgeHours() or 0) > 1.1 and not atAH then
    return ns.Tone("info", "Prices are over an hour old: Reload prices loads the app's newest.")
  elseif not atAH then
    return ns.Tone("neutral", "Prices can change fast: at an auction house, Scan checks them live.")
  end
  return ns.Tone("neutral", "At the auction house: Scan checks these tasks live.")
end
ns.PlanStatusText = statusText

-- The in-game Plan, as the Plan tab shows it: the app's Plan (planner.plan, ported in Core.lua
-- ns.Plan) run live on the app's tasks for your ranking, who it's for, unproven, the gold you let
-- it spend and the Plan's minimums (on expected profit); the game's word on what vendors buy; live
-- prices at an auction house. Its shopping list is the AH panel's Buy list and the tooltip's "Your
-- plan". fresh: work it out again (else what was worked out a moment ago for the same choices).
-- -> {chosen, totals, tasks, gone, live, under, members, who, party, mode, budget, shopping}
local planCache, planKey, planAt
function ns.CurrentPlan(fresh)
  if not ns.HasData() then return nil end
  local d = ns.Data()
  local mode = ns.PlanMode()
  local party = ns.db.settings.party and true or false
  local budget = ns.Budget and ns.Budget() or GetMoney()
  local m = ns.Minimums("plan")
  local map = C_Map.GetBestMapForUnit("player")
  local house = ns.House and ns.House() or "home"
  local competition = ns.CompetitionScale and ns.CompetitionScale("gathering_competition") or 1
  local key = table.concat({ tostring(d.generated), mode, tostring(party), tostring(ns.db.settings.unproven), tostring(budget),
    tostring(m.gold), tostring(m.roi), tostring(map), house, tostring(competition) }, "|")
  local now = GetTime and GetTime() or time()
  if not fresh and planCache and planKey == key and now - planAt < 5 then return planCache end
  local members = party and ns.PartyMembers() or { { name = UnitName("player"), skills = select(2, ns.Professions()), me = true } }
  local skills, who = ns.PartySkills(members)
  local tasks, gone, livecount, under = {}, {}, 0, 0
  for _, task in ipairs(d.tasks or {}) do
    -- gathering loops as the Gathering tab has them: yours or your party's, at your Competition
    local t = task
    if t.kind == "gather" and ns.GatherTaskAt then t = ns.GatherTaskAt(t, party) end
    -- under the Plan's Min profit or Min return: left out at once (counted for the empty list)
    local low = ns.UnderMins(t, m.gold, m.roi)
    if low and (t.verified or ns.db.settings.unproven) then under = under + 1 end
    -- the game has the final word on what vendors buy: drop vendor tasks it says can't be sold
    -- ...and live prices (checked at an auction house) beat the app's hourly data
    if not low and not (t.kind == "vendor" and ns.VendorPrice(t.item) == 0) then
      local now2, why = t, nil
      if ns.ApplyLive then now2, why = ns.ApplyLive(t, house) end
      if now2 then
        tasks[#tasks + 1] = now2
        if now2.live then livecount = livecount + 1 end
      else
        gone[#gone + 1] = { task = t, why = why }
      end
    end
  end
  -- (no 12-task cap: your gold decides how many fit, like the app's Plan)
  local chosen, totals = ns.Plan(tasks, mode, { budget = budget, skills = skills, map = map, unproven = ns.db.settings.unproven,
    gold = m.gold, roi = m.roi, travel = ns.TravelTo and ns.TravelTo() })
  planCache = { chosen = chosen, totals = totals, tasks = tasks, gone = gone, live = livecount, under = under, members = members,
                who = who, party = party, mode = mode, budget = budget, shopping = ns.PlanShopping(chosen) }
  planKey, planAt = key, now
  return planCache
end

local function refresh(page)
  page.rank:Update()
  page.who:Update()
  page.show:Update()
  page.spend:Update()
  page.minProfit:Update()
  page.minRoi:Update()
  local fixed = (ns.db.settings.budget or "all") == "fixed"
  page.gold:SetShown(fixed)
  page.gold.label:SetShown(fixed)
  if fixed and not page.gold:HasFocus() then page.gold:SetText(tostring(ns.db.settings.budgetGold or 0)) end
  page.section:Update()
  page:Layout(ns.PageWidth(page))
  if not ns.HasData() then
    page.summary:SetText("")
    page.status:SetText("")
    page.list:Set({}, { title = "No data from the app.", body = "The best gold-making tasks for you show here." })
    return
  end
  local cp = ns.CurrentPlan(true)
  local mode, party, members, who = cp.mode, cp.party, cp.members, cp.who
  local tasks, gone, livecount, under = cp.tasks, cp.gone, cp.live, cp.under
  local chosen, totals = cp.chosen, cp.totals
  page.totals = totals
  if #chosen > 0 then
    -- the glance; within a day, if it all sells, how soon and what's left over are in the hover
    page.summary:SetText(string.format("Spend %s now, make about |cff40ff40+%s|r in %s of play",
      ns.Money(totals.cost + (totals.deposits or 0)), ns.Money(totals.profit), ns.Minutes(totals.play)))
  else
    page.summary:SetText("Nothing worth doing right now with these choices.")
  end
  page.status:SetText(statusText(livecount, #gone))
  local budget = ns.Budget and ns.Budget() or GetMoney()
  page.choices = {
    mode = mode,
    who = party and string.format("your party (%d)", #members) or "just you",
    unproven = ns.db.settings.unproven and "Including unproven tasks" or "Proven tasks only",
    spend = budget < GetMoney() and string.format("Spending up to %s of your %s (Spend, above)", ns.Money(budget), ns.Money(GetMoney()))
      or ("Gold in your bags: " .. ns.Money(GetMoney())),
  }
  local skipped = totals.skipped or {}
  page.counts = { plan = #chosen, left = #skipped, gone = #gone }
  page.section:SetLabel("plan", string.format("Plan (%d)", #chosen))
  page.section:SetLabel("left", string.format("Left out (%d)", #skipped))
  page.section:SetLabel("gone", string.format("Gone (%d)", #gone))
  page:Layout(ns.PageWidth(page))
  local view = ns.db.settings.planView or "plan"
  local rows = {}
  if view == "left" then
    -- what the plan left out, and why
    for _, sk in ipairs(skipped) do
      local t = sk.task
      rows[#rows + 1] = {
        icon = "quest",
        left = t.title or "?",
        right = ns.Tone("neutral", ns.SignedMoney(ns.Expected(t), true)),
        badge = ns.Badge("later", "left out"),
        sub = "left out: " .. sk.why,
        color = { 0.75, 0.75, 0.75 },
        tip = taskTip(t, {}, ns.db.quests[t.id], totals.plays[t]), share = t,
        onClick = function()
          if IsShiftKeyDown() and ns.FeatureOn("shareSend") then ns.ShareQuest(t) elseif not ns.db.quests[t.id] then ns.Accept(t) end
        end,
      }
    end
    page.list:Set(rows, { tone = "neutral", title = "Nothing was left out.",
      body = "Every task that fits your choices is in the plan." })
    return
  elseif view == "gone" then
    for _, g in ipairs(gone) do
      local need = string.format("cheapest now %s, the task needed %s or less",
        g.why.cheapest and ns.Money(g.why.cheapest) or "none listed", ns.Money(g.why.limit))
      rows[#rows + 1] = {
        icon = "quest",
        left = g.task.title or "?",
        right = ns.Badge("gone"),
        sub = need,
        color = { 0.6, 0.6, 0.6 },
        tip = { g.task.title or "?", "Checked live: the cheap listings this task needed are gone.",
                string.format("Cheapest now: %s. The task needed %s or less.",
                  g.why.cheapest and ns.Money(g.why.cheapest) or "none listed", ns.Money(g.why.limit)) },
      }
    end
    page.list:Set(rows, { tone = "neutral", title = "Nothing gone.",
      body = (ns.AtAH and ns.AtAH()) and "Scan checks the plan's listings live." or "At an auction house, Scan checks whether the plan's cheap listings are still there." })
    return
  end
  -- the plan in its own order (best first for how you rank it), each with its expected profit
  for _, t in ipairs(chosen) do
    local active = ns.db.quests[t.id]
    local by = {}
    for _, prof in ipairs(t.needs or {}) do if who[prof] then by[#by + 1] = who[prof] .. " (" .. prof .. ")" end end
    local sub = {}
    sub[#sub + 1] = (t.cost or 0) > 0 and ("costs " .. ns.Money(t.cost)) or "free"
    sub[#sub + 1] = ns.Minutes(totals.plays[t] or t.play)
    sub[#sub + 1] = (t.sell_h and t.sell_h <= 0) and "sells instantly" or ("sells within " .. ns.Hours(t.sell_h))
    if party and #by > 0 then sub[#sub + 1] = table.concat(by, ", ") end
    rows[#rows + 1] = {
      icon = "quest",
      left = t.title or "?",
      right = ns.TaskNumber(t, "profit"),
      badge = active and ns.Badge("active") or (not t.verified and ns.Badge("unproven") or nil),
      sub = table.concat(sub, "  -  "),
      color = active and { 0.6, 0.9, 0.6 } or nil,
      tip = taskTip(t, by, active, totals.plays[t]), share = t,
      onClick = function()
        if IsShiftKeyDown() and ns.FeatureOn("shareSend") then ns.ShareQuest(t) elseif not active then ns.Accept(t) end
      end,
    }
  end
  -- empty: what left everything out, in a few words, and the one click that shows them
  local empty
  local hidden = 0
  if not ns.db.settings.unproven then
    for _, t in ipairs(tasks) do if not t.verified then hidden = hidden + 1 end end
  end
  if under > 0 then
    local m = ns.Minimums("plan")
    local mins = {}
    if m.gold > 0 then mins[#mins + 1] = ns.Money(m.gold) end
    if m.roi > 0 then mins[#mins + 1] = ns.PctText(m.roi) end
    empty = { tone = "caution", title = string.format("%d task%s under your %s minimum%s.", under, under == 1 and "" or "s",
                table.concat(mins, " / "), #mins > 1 and "s" or ""),
              fix = { "Minimums: none", function() ns.SetAppSetting("plan_min_profit", 0) ns.SetAppSetting("plan_min_roi", 0) end } }
  elseif hidden > 0 then
    empty = { tone = "neutral", title = string.format("%d unproven task%s hidden.", hidden, hidden == 1 and "" or "s"),
              fix = { "Include unproven", function() ns.db.settings.unproven = true end } }
  elseif (ns.db.settings.budget or "all") ~= "all" and #skipped > 0 then
    empty = { tone = "neutral", title = "Nothing fits what you let it spend.",
              fix = { "Spend: All my gold", function() ns.db.settings.budget = "all" end } }
  elseif #skipped > 0 then
    empty = { tone = "neutral", title = "Nothing fits your gold.",
              fix = { "See left out", function() ns.db.settings.planView = "left" end } }
  else
    empty = { tone = "neutral", title = "No tasks in this snapshot." }
  end
  page.list:Set(rows, empty)
end

ns.AddTab("quests", "Plan", build, refresh, 1)

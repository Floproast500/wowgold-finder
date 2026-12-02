-- WoW Gold Finder: a line to follow. Whenever the addon points you somewhere (a gathering or
-- farming stop), it works out the walk there from where you stand, around mapped cliffs and
-- through the passes between zones, and draws it as a dotted line on your minimap and world map.
-- If you leave the line, it finds a new one from where you are.
-- Route data: the app writes Nav.lua from forever-db (Shortest Path Forever's walls and zone
-- crossings); world yards with x running north and y running west.
local ADDON, ns = ...
if not CreateFrame then return end

local CELL = 100 / 3
local LINK_WALL, LINK_CROSS = 1500, 6000
local SAMPLE, NEAR_END, BUCKET = 40, 70, 200
local OFF_ROUTE = 60       -- yards off the line before it's worked out again
local ARRIVED = 25         -- yards from the end: there
local REROUTE_EVERY = 2    -- seconds, at most

local floor, sqrt, max, min = math.floor, math.sqrt, math.max, math.min

local function nav() return WoWGoldFinderNav end

-------------------------------------------------------------------------------
-- coordinates
-------------------------------------------------------------------------------
-- a zone map position (0-1) -> continent id (string), x, y
function ns.MapToWorld(map, mx, my)
  local n = nav()
  local m = n and n.maps and n.maps[tostring(map)]
  if not m then return nil end
  return tostring(m[1]), m[4] - my * (m[4] - m[2]), m[5] - mx * (m[5] - m[3])
end

function ns.WorldToMap(map, x, y)
  local n = nav()
  local m = n and n.maps and n.maps[tostring(map)]
  if not m then return nil end
  return (m[5] - y) / (m[5] - m[3]), (m[4] - x) / (m[4] - m[2]), tostring(m[1])
end

-- where you are: continent, x, y (nil inside instances or before the data loads)
function ns.PlayerWorld()
  if not C_Map or not C_Map.GetBestMapForUnit then return nil end
  local map = C_Map.GetBestMapForUnit("player")
  local n = nav()
  local tries = 0
  while map and n and n.maps and not n.maps[tostring(map)] and tries < 4 do
    local info = C_Map.GetMapInfo and C_Map.GetMapInfo(map)
    map = info and info.parentMapID
    tries = tries + 1
  end
  if not map then return nil end
  local pos = C_Map.GetPlayerMapPosition(map, "player")
  if not pos then return nil end
  local mx, my = ns.XY(pos)
  if not mx then return nil end
  return ns.MapToWorld(map, mx, my)
end

-------------------------------------------------------------------------------
-- one continent: zones, walls, the route network
-------------------------------------------------------------------------------
local cache = {}

local function continent(c)
  if cache[c] then return cache[c] end
  local n = nav()
  local d = n and n.conts and n.conts[c]
  if not d then return nil end
  local cn = { d = d, cols = {}, grid = {}, zones = {} }
  for k, z in ipairs(d.zones or {}) do
    local set = {}
    for _, v in ipairs(z) do set[v] = true end
    cn.zones[k] = set
  end
  -- walls into 200-yard buckets
  for _, line in ipairs(d.walls or {}) do
    for k = 1, #line - 3, 2 do
      local s = { line[k], line[k + 1], line[k + 2], line[k + 3] }
      for i = floor(min(s[1], s[3]) / BUCKET), floor(max(s[1], s[3]) / BUCKET) do
        for j = floor(min(s[2], s[4]) / BUCKET), floor(max(s[2], s[4]) / BUCKET) do
          local key = i * 100000 + j
          local b = cn.grid[key]
          if not b then b = {} cn.grid[key] = b end
          b[#b + 1] = s
        end
      end
    end
  end
  cache[c] = cn
  return cn
end

local function zoneAt(cn, x, y)
  local i = floor(x / CELL) - cn.d.i0
  local col = cn.cols[i]
  if col == nil then
    local rle = cn.d.columns[tostring(i)]
    col = false
    if rle then
      col = {}
      local z
      for tok in rle:gmatch("%S+") do
        if not z then z = tonumber(tok) else for _ = 1, tonumber(tok) do col[#col + 1] = z end z = nil end
      end
    end
    cn.cols[i] = col
  end
  if not col then return nil end
  local z = col[floor(y / CELL) - cn.d.j0 + 1]
  if not z or z == 0 then return nil end
  return z
end
ns.NavZoneAt = function(c, x, y) local cn = continent(c) return cn and zoneAt(cn, x, y) end

local function orient(ax, ay, bx, by, cx, cy) return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax) end

local function crosses(ax, ay, bx, by, s)
  local d1, d2 = orient(s[1], s[2], s[3], s[4], ax, ay), orient(s[1], s[2], s[3], s[4], bx, by)
  local d3, d4 = orient(ax, ay, bx, by, s[1], s[2]), orient(ax, ay, bx, by, s[3], s[4])
  return d1 ~= 0 and d2 ~= 0 and d3 ~= 0 and d4 ~= 0 and ((d1 > 0) ~= (d2 > 0)) and ((d3 > 0) ~= (d4 > 0))
end

local function blocked(cn, ax, ay, bx, by)
  local seen = {}
  for i = floor(min(ax, bx) / BUCKET), floor(max(ax, bx) / BUCKET) do
    for j = floor(min(ay, by) / BUCKET), floor(max(ay, by) / BUCKET) do
      local b = cn.grid[i * 100000 + j]
      if b then
        for _, s in ipairs(b) do
          if not seen[s] then
            seen[s] = true
            if crosses(ax, ay, bx, by, s) then return true end
          end
        end
      end
    end
  end
  return false
end

local function shares(za, zb)
  for z in pairs(za) do if zb[z] then return true end end
  return false
end

-- walking from a to b stays in zones they share (near either end, that end's zones are fine)
local function zonesOk(cn, ax, ay, za, bx, by, zb)
  if not shares(za, zb) then return false end
  local dx, dy = bx - ax, by - ay
  local len = sqrt(dx * dx + dy * dy)
  local steps = max(1, floor(len / SAMPLE))
  for k = 1, steps - 1 do
    local t = k / steps
    local z = zoneAt(cn, ax + dx * t, ay + dy * t)
    if not (z and za[z] and zb[z]) then
      local okA = t * len < NEAR_END and z and za[z]
      local okB = (1 - t) * len < NEAR_END and z and zb[z]
      if not okA and not okB then return false end
    end
  end
  return true
end

local function linkOk(cn, ax, ay, za, bx, by, zb)
  return zonesOk(cn, ax, ay, za, bx, by, zb) and not blocked(cn, ax, ay, bx, by)
end

-- a small binary heap of {f, g, node}
local function push(h, item)
  h[#h + 1] = item
  local i = #h
  while i > 1 do
    local p = floor(i / 2)
    if h[p][1] <= h[i][1] then break end
    h[p], h[i] = h[i], h[p]
    i = p
  end
end
local function pop(h)
  local top = h[1]
  local last = table.remove(h)
  if #h > 0 then
    h[1] = last
    local i = 1
    while true do
      local l, r, s = 2 * i, 2 * i + 1, i
      if l <= #h and h[l][1] < h[s][1] then s = l end
      if r <= #h and h[r][1] < h[s][1] then s = r end
      if s == i then break end
      h[s], h[i] = h[i], h[s]
      i = s
    end
  end
  return top
end

-- the shortest walk on continent c: {x1, y1, x2, y2, ...} or nil (no mapped way)
function ns.Route(c, sx, sy, gx, gy)
  local cn = continent(c)
  if not cn then return nil end
  local d = cn.d
  local zs, zg = zoneAt(cn, sx, sy), zoneAt(cn, gx, gy)
  local za, zb = {}, {}
  if zs then za[zs] = true end
  if zg then zb[zg] = true end
  if zs and zs == zg and linkOk(cn, sx, sy, za, gx, gy, zb) then return { sx, sy, gx, gy } end
  local nodes = d.nodes
  local function links(px, py, zp)
    local out = {}
    for k = 1, #nodes / 2 do
      local x, y = nodes[2 * k - 1], nodes[2 * k]
      local dx, dy = x - px, y - py
      local dist = sqrt(dx * dx + dy * dy)
      if dist <= ((k <= d.crossings) and LINK_CROSS or LINK_WALL) and shares(zp, cn.zones[k])
          and linkOk(cn, px, py, zp, x, y, cn.zones[k]) then
        out[k] = dist
      end
    end
    return out
  end
  local fromStart, toGoal = links(sx, sy, za), links(gx, gy, zb)
  local best, came, h = {}, {}, {}
  local function hdist(k)
    local dx, dy = nodes[2 * k - 1] - gx, nodes[2 * k] - gy
    return sqrt(dx * dx + dy * dy)
  end
  for k, dist in pairs(fromStart) do
    best[k] = dist
    push(h, { dist + hdist(k), dist, k })
  end
  local endCost, endNode
  while #h > 0 do
    local item = pop(h)
    local g, k = item[2], item[3]
    if g <= (best[k] or math.huge) then
      if endCost and g >= endCost then break end
      local tg = toGoal[k]
      if tg and (not endCost or g + tg < endCost) then endCost, endNode = g + tg, k end
      local e = d.edges[k]
      for q = 1, #e - 1, 2 do
        local m, w = e[q], e[q + 1]
        local ng = g + w
        if ng < (best[m] or math.huge) then
          best[m], came[m] = ng, k
          push(h, { ng + hdist(m), ng, m })
        end
      end
    end
  end
  if not endNode then return nil end
  local rev = { gx, gy }
  local k = endNode
  while k do
    rev[#rev + 1] = nodes[2 * k - 1]
    rev[#rev + 1] = nodes[2 * k]
    k = came[k]
  end
  rev[#rev + 1] = sx
  rev[#rev + 1] = sy
  local path = {}
  for i = #rev - 1, 1, -2 do path[#path + 1] = rev[i] path[#path + 1] = rev[i + 1] end
  return path
end

-------------------------------------------------------------------------------
-- following a route
-------------------------------------------------------------------------------
ns.navState = nil  -- {cont, gx, gy, path, straight, label, routed}

local function distToSegment(px, py, ax, ay, bx, by)
  local dx, dy = bx - ax, by - ay
  local l2 = dx * dx + dy * dy
  local t = l2 > 0 and max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / l2)) or 0
  local qx, qy = ax + dx * t, ay + dy * t
  return sqrt((px - qx) ^ 2 + (py - qy) ^ 2), t
end

-- distance from you to the route, and which leg you're on
local function onRoute(path, px, py)
  local bestD, bestK = math.huge, 1
  for k = 1, #path - 3, 2 do
    local dd = distToSegment(px, py, path[k], path[k + 1], path[k + 2], path[k + 3])
    if dd < bestD then bestD, bestK = dd, k end
  end
  return bestD, bestK
end

local function reroute(st, px, py)
  st.routed = GetTime and GetTime() or time()
  local path = ns.Route(st.cont, px, py, st.gx, st.gy)
  st.straight = path == nil
  st.path = path or { px, py, st.gx, st.gy }
  if ns.DrawRouteDots then ns.DrawRouteDots() end
end

-- point the line at a place on a zone map (mx, my 0-1)
function ns.NavigateTo(map, mx, my, label, quest)
  if ns.db and ns.db.settings.routeLine == false then return end
  local c, gx, gy = ns.MapToWorld(map, mx, my)
  if not c then ns.navState = nil return end
  ns.navState = { cont = c, gx = gx, gy = gy, label = label, map = map, quest = quest }
  local pc, px, py = ns.PlayerWorld()
  if pc == c then reroute(ns.navState, px, py) end
  ns.UpdateNavLine()
end

function ns.NavigateStop()
  ns.navState = nil
  ns.UpdateNavLine()
end

-------------------------------------------------------------------------------
-- drawing: the minimap
-------------------------------------------------------------------------------
local mini, dots = nil, {}
local ZOOM_OUT = { 466.667, 400, 333.333, 266.667, 200, 133.333 }  -- minimap diameter (yards) by zoom
local ZOOM_IN = { 300, 240, 180, 120, 80, 50 }

local function viewRadius()
  if Minimap.GetViewRadius then
    local ok, r = pcall(Minimap.GetViewRadius, Minimap)
    if ok and r and r > 0 then return r end
  end
  local z = (Minimap.GetZoom and Minimap:GetZoom() or 0) + 1
  local t = (IsIndoors and IsIndoors()) and ZOOM_IN or ZOOM_OUT
  return (t[z] or t[1]) / 2
end

local function hideDots(from)
  for i = from, #dots do dots[i]:Hide() end
end

local function drawMinimap()
  local st = ns.navState
  if not st or not st.path or not Minimap or not Minimap:IsShown() then hideDots(1) return end
  local c, px, py = ns.PlayerWorld()
  if c ~= st.cont then hideDots(1) return end
  if not mini then
    mini = CreateFrame("Frame", nil, Minimap)
    mini:SetAllPoints(Minimap)
    mini:SetFrameLevel((Minimap:GetFrameLevel() or 1) + 5)
  end
  local radius = viewRadius()
  local scale = (Minimap:GetWidth() or 140) / (2 * radius)
  local rotate = GetCVar and GetCVar("rotateMinimap") == "1"
  local facing = rotate and GetPlayerFacing and ns.Plain(GetPlayerFacing()) or 0
  local cs, sn = math.cos(facing), math.sin(facing)
  local step = radius / 9
  local path = st.path
  local _, leg = onRoute(path, px, py)
  local n, carry = 0, 0
  -- from your spot on the line onward
  local _, t = distToSegment(px, py, path[leg], path[leg + 1], path[leg + 2], path[leg + 3])
  local sx, sy = path[leg] + (path[leg + 2] - path[leg]) * t, path[leg + 1] + (path[leg + 3] - path[leg + 1]) * t
  for k = leg, #path - 3, 2 do
    local ax, ay = (k == leg) and sx or path[k], (k == leg) and sy or path[k + 1]
    local bx, by = path[k + 2], path[k + 3]
    local len = sqrt((bx - ax) ^ 2 + (by - ay) ^ 2)
    local pos = carry
    while pos <= len do
      local wx, wy = ax + (bx - ax) * pos / max(len, 1e-6), ay + (by - ay) * pos / max(len, 1e-6)
      -- world -> minimap: east is -y, north is +x
      local ox, oy = -(wy - py) * scale, (wx - px) * scale
      if rotate then ox, oy = ox * cs + oy * sn, -ox * sn + oy * cs end
      local r = sqrt(ox * ox + oy * oy)
      if r > radius * scale * 0.94 then
        hideDots(n + 1)
        return
      end
      n = n + 1
      local tex = dots[n]
      if not tex then
        tex = mini:CreateTexture(nil, "OVERLAY")
        tex:SetSize(4, 4)
        dots[n] = tex
      end
      tex:SetColorTexture(st.straight and 1 or 0.3, st.straight and 0.6 or 0.9, st.straight and 0.2 or 1, 0.95)
      tex:ClearAllPoints()
      tex:SetPoint("CENTER", mini, "CENTER", ox, oy)
      tex:Show()
      pos = pos + step
    end
    carry = pos - len
  end
  hideDots(n + 1)
end

-------------------------------------------------------------------------------
-- drawing: the world map (called by the route dots)
-------------------------------------------------------------------------------
function ns.NavMapPoints(mapID)
  local st = ns.navState
  if not st or not st.path then return nil end
  local n = nav()
  local m = n and n.maps and n.maps[tostring(mapID)]
  if not m or tostring(m[1]) ~= st.cont then return nil end
  local width = math.abs(m[5] - m[3])
  local step = max(15, width / 140)
  local out = {}
  local path = st.path
  for k = 1, #path - 3, 2 do
    local ax, ay, bx, by = path[k], path[k + 1], path[k + 2], path[k + 3]
    local len = sqrt((bx - ax) ^ 2 + (by - ay) ^ 2)
    local steps = max(1, floor(len / step))
    for s = 0, steps - 1 do
      local mx, my = ns.WorldToMap(mapID, ax + (bx - ax) * s / steps, ay + (by - ay) * s / steps)
      if mx and mx >= 0 and mx <= 1 and my >= 0 and my <= 1 then out[#out + 1] = { mx, my } end
    end
  end
  return out, st.straight
end

-------------------------------------------------------------------------------
-- keeping it up to date
-------------------------------------------------------------------------------
local ticker, painter
function ns.UpdateNavLine()
  local st = ns.navState
  if not st then
    hideDots(1)
    if painter then painter:SetScript("OnUpdate", nil) end
    return
  end
  if not painter then painter = CreateFrame("Frame") end
  local acc = 0
  painter:SetScript("OnUpdate", function(_, elapsed)
    acc = acc + (elapsed or 0)
    if acc < 0.04 then return end
    acc = 0
    drawMinimap()
  end)
  drawMinimap()
end

ns.On("WGF_READY", function()
  if not C_Timer then return end
  ticker = C_Timer.NewTicker(0.5, function()
    local st = ns.navState
    if not st then return end
    local c, px, py = ns.PlayerWorld()
    if c ~= st.cont then return end
    local now = GetTime and GetTime() or time()
    if (px - st.gx) ^ 2 + (py - st.gy) ^ 2 < ARRIVED * ARRIVED then return end
    if not st.path then reroute(st, px, py) return end
    local off = onRoute(st.path, px, py)
    if off > OFF_ROUTE and now - (st.routed or 0) > REROUTE_EVERY then reroute(st, px, py) end
  end)
end)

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
  local inCo = coroutine.running() ~= nil
  local function links(px, py, zp)
    local out = {}
    for k = 1, #nodes / 2 do
      if inCo and k % 40 == 0 then coroutine.yield() end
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
  local endCost, endNode, pops = nil, nil, 0
  while #h > 0 do
    pops = pops + 1
    if inCo and pops % 300 == 0 then coroutine.yield() end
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
-- walkable ground (Terrain.lua: the app reads the game's terrain for the zones you use)
-- squares of 4.2 yards; each row: runs "n" (n squares you can't walk) or "a:n" (n squares of
-- walkable area a). Squares of different areas aren't connected on foot (a mesa top).
-------------------------------------------------------------------------------
local S2 = sqrt(2)
local unpacked = 0  -- rows decoded since the last pause (decoding is the costly part)

-- inside a coroutine: pause for this frame once enough work is done
local function breathe(force)
  if (force or unpacked > 12) and coroutine.running() then
    unpacked = 0
    coroutine.yield()
  end
end

local function terrain() return WoWGoldFinderTerrain end

-- the zone grid that covers a world point on continent c
function ns.TerrainAt(c, x, y)
  local t = terrain()
  if not t or not t.zones then return nil end
  local best, bestArea
  for id, z in pairs(t.zones) do
    if z.cont == c and x >= z.bounds[1] and x <= z.bounds[3] and y >= z.bounds[2] and y <= z.bounds[4] then
      local area = (z.bounds[3] - z.bounds[1]) * (z.bounds[4] - z.bounds[2])
      if not best or area < bestArea then best, bestArea = z, area end
      z.id = id
    end
  end
  return best
end

-- one row as a string of "0"/"1" (walkable), decoded when first needed
local function walkRow(z, r)
  local cache = z._rows
  if not cache then cache = {} z._rows = cache end
  local row = cache[r]
  if row ~= nil then return row end
  local line = z.data[r + 1]
  if not line then cache[r] = false return false end
  unpacked = unpacked + 1
  local parts = {}
  for tok in line:gmatch("[^,]+") do
    local a, n = tok:match("^(%w+):(%w+)$")
    if a then parts[#parts + 1] = string.rep("1", tonumber(n, 36)) else parts[#parts + 1] = string.rep("0", tonumber(tok, 36)) end
  end
  row = table.concat(parts)
  cache[r] = row
  return row
end

local function walk(z, r, c)
  if r < 0 or c < 0 or r >= z.rows or c >= z.cols then return false end
  local row = walkRow(z, r)
  return row and row:byte(c + 1) == 49
end

-- which walkable area a square belongs to (0: none): a row's runs are decoded once (ends and
-- areas), then each lookup is a binary search
local function areaRow(z, r)
  local cache = z._areas
  if not cache then cache = {} z._areas = cache end
  local row = cache[r]
  if row then return row end
  unpacked = unpacked + 1
  row = { ends = {}, areas = {} }
  local pos = 0
  for tok in (z.data[r + 1] or ""):gmatch("[^,]+") do
    local a, n = tok:match("^(%w+):(%w+)$")
    pos = pos + tonumber(n or tok, 36)
    row.ends[#row.ends + 1] = pos
    row.areas[#row.areas + 1] = a and tonumber(a, 36) or 0
  end
  cache[r] = row
  return row
end

local function areaAt(z, r, c)
  if r < 0 or c < 0 or r >= z.rows or c >= z.cols then return 0 end
  local row = areaRow(z, r)
  local lo, hi = 1, #row.ends
  while lo < hi do
    local mid = floor((lo + hi) / 2)
    if c < row.ends[mid] then hi = mid else lo = mid + 1 end
  end
  return (lo <= #row.ends and c < row.ends[lo]) and row.areas[lo] or 0
end

-- the first square (ring by ring outwards) that want() accepts; only each ring's edge is checked
local function nearest(z, r0, c0, want, reach)
  local inCo, n = coroutine.running() ~= nil, 0
  for d = 0, reach do
    for r = r0 - d, r0 + d do
      local edge = (r == r0 - d or r == r0 + d)
      local c = c0 - d
      while c <= c0 + d do
        if r >= 0 and c >= 0 and r < z.rows and c < z.cols and want(r, c) then return r, c end
        n = n + 1
        if inCo and (n % 1500 == 0 or unpacked > 12) then breathe(true) end
        c = edge and c + 1 or (c == c0 - d and c0 + d or c0 + d + 1)
        if d == 0 then break end
      end
    end
  end
  return nil
end

local function lineClear(z, r0, c0, r1, c1)
  local n = max(math.abs(r1 - r0), math.abs(c1 - c0))
  for k = 0, n do
    local t = n > 0 and k / n or 0
    local r, c = r0 + (r1 - r0) * t, c0 + (c1 - c0) * t
    if not walk(z, floor(r + 0.5), floor(c + 0.5)) or not walk(z, floor(r), floor(c))
        or not walk(z, math.ceil(r), math.ceil(c)) then
      return false
    end
  end
  return true
end

local function toSquare(z, x, y)
  return floor((z.bounds[3] - x) / z.q), floor((z.bounds[4] - y) / z.q)
end
local function toWorld(z, r, c)
  return z.bounds[3] - (r + 0.5) * z.q, z.bounds[4] - (c + 0.5) * z.q
end

-- a walking path over the ground: {x1, y1, ...}, reached (false: the goal isn't reachable on
-- foot, the path ends as close as the ground allows). Yields now and then inside a coroutine.
local LIFT_COST = 60  -- squares (about 250 yards): waiting for and riding a lift

-- lifts, bridge objects and walk links: which squares they join, and which areas they make one group
local function liftIndex(z)
  if z._lifts then return z._lifts end
  local at, parent = {}, {}
  local function find(a) while parent[a] and parent[a] ~= a do a = parent[a] end return a end
  for _, l in ipairs(z.links or {}) do
    local id1, id2 = l[1] * z.cols + l[2], l[3] * z.cols + l[4]
    at[id1] = at[id1] or {}
    at[id2] = at[id2] or {}
    -- a walk link (a bridge, tunnel or dock over other ground) is walked: its length (8 directions)
    local walkLink = l[5] == "walk"
    local dr, dc = math.abs(l[1] - l[3]), math.abs(l[2] - l[4])
    local cost = walkLink and (max(dr, dc) + (S2 - 1) * min(dr, dc)) or LIFT_COST
    table.insert(at[id1], { id2, l[3], l[4], cost, walkLink })
    table.insert(at[id2], { id1, l[1], l[2], cost, walkLink })
    local a1, a2 = areaAt(z, l[1], l[2]), areaAt(z, l[3], l[4])
    if a1 > 0 and a2 > 0 then parent[find(a1)] = find(a2) end
  end
  z._lifts = { at = at, group = function(a) return find(a) end }
  return z._lifts
end

function ns.TerrainRoute(z, sx, sy, gx, gy, budget)
  z.q = z.q or (terrain() and terrain().q) or (100 / 24)
  local L = liftIndex(z)
  local sr, sc = toSquare(z, sx, sy)
  local gr, gc = toSquare(z, gx, gy)
  local okw = function(r, c) return walk(z, r, c) end
  sr, sc = nearest(z, sr, sc, okw, 12)
  gr, gc = nearest(z, gr, gc, okw, 12)
  if not sr or not gr then return nil end
  local reached = true
  local home = L.group(areaAt(z, sr, sc))
  if L.group(areaAt(z, gr, gc)) ~= home then  -- not even by lift: as close as the ground allows
    gr, gc = nearest(z, gr, gc, function(r, c) local a = areaAt(z, r, c) return a > 0 and L.group(a) == home end, 150)
    reached = false
    if not gr then return nil end
  end
  local cols = z.cols
  local jumped = {}  -- squares reached by a lift (true) or a walk link ("walk")
  local function hd(r, c)
    local dr, dc = math.abs(r - gr), math.abs(c - gc)
    return dr + dc + (S2 - 2) * min(dr, dc)
  end
  local best, came, h = {}, {}, {}
  local startId, goalId = sr * cols + sc, gr * cols + gc
  best[startId] = 0
  push(h, { hd(sr, sc), 0, sr, sc })
  local n = 0
  local inCo = coroutine.running() ~= nil
  while #h > 0 do
    local it = pop(h)
    local g, r, c = it[2], it[3], it[4]
    local id = r * cols + c
    if id == goalId then break end
    if g <= best[id] then
      n = n + 1
      if n > (budget or 300000) then return nil end
      if inCo and (n % 700 == 0 or unpacked > 12) then breathe(true) end  -- about 5 ms a frame
      for dr = -1, 1 do
        for dc = -1, 1 do
          if (dr ~= 0 or dc ~= 0) and walk(z, r + dr, c + dc)
              and (dr == 0 or dc == 0 or (walk(z, r + dr, c) and walk(z, r, c + dc))) then
            local ng = g + ((dr ~= 0 and dc ~= 0) and S2 or 1)
            local id2 = (r + dr) * cols + c + dc
            if ng < (best[id2] or math.huge) then
              best[id2], came[id2], jumped[id2] = ng, id, nil  -- (on foot after all)
              push(h, { ng + hd(r + dr, c + dc), ng, r + dr, c + dc })
            end
          end
        end
      end
      for _, j in ipairs(L.at[id] or {}) do  -- a lift: ride it to the other end (a walk link: walk it)
        local ng = g + j[4]
        if ng < (best[j[1]] or math.huge) then
          best[j[1]], came[j[1]], jumped[j[1]] = ng, id, j[5] and "walk" or true
          push(h, { ng + hd(j[2], j[3]), ng, j[2], j[3] })
        end
      end
    end
  end
  if not best[goalId] then return nil end
  local squares, id = {}, goalId
  while id do
    squares[#squares + 1] = id
    if id == startId then break end
    id = came[id]
  end
  -- corners only: from each corner, straight as far as the ground allows; a lift ride (or a walk
  -- link) is its own segment (lift rides flagged in rides: {[segment start index] = true})
  local pts, rides, n2 = {}, {}, #squares
  local function sq(k) local v = squares[n2 - k + 1] return floor(v / cols), v % cols, v end
  local function add(r, c) local x, y = toWorld(z, r, c) pts[#pts + 1] = x pts[#pts + 1] = y end
  local ar, ac = sq(1)
  add(ar, ac)
  local pr, pc = ar, ac
  local inCo2 = coroutine.running() ~= nil
  for k = 2, n2 do
    if inCo2 and (k % 25 == 0 or unpacked > 12) then breathe(true) end
    local r, c, v = sq(k)
    if jumped[v] then
      if pr ~= ar or pc ~= ac then add(pr, pc) end  -- walk to the lift
      if jumped[v] ~= "walk" then rides[#pts - 1] = true end
      add(r, c)                                     -- ride it (or walk the link)
      ar, ac = r, c
    elseif not lineClear(z, ar, ac, r, c) then
      ar, ac = pr, pc
      add(ar, ac)
    end
    pr, pc = r, c
  end
  if pr ~= ar or pc ~= ac or #pts < 4 then add(pr, pc) end
  z._rows, z._areas = nil, nil  -- let the decoded rows go
  return pts, reached, rides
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

local worker  -- the path being worked out (a coroutine, a slice per frame)

-- the smallest zone grid holding both points
local function gridFor(c, ax, ay, bx, by)
  local t = terrain()
  if not t or not t.zones then return nil end
  local best, bestArea
  for id, z in pairs(t.zones) do
    local b = z.bounds
    if z.cont == c and ax >= b[1] and ax <= b[3] and ay >= b[2] and ay <= b[4]
        and bx >= b[1] and bx <= b[3] and by >= b[2] and by <= b[4] then
      local area = (b[3] - b[1]) * (b[4] - b[2])
      if not best or area < bestArea then best, bestArea = z, area end
    end
  end
  return best
end

-- the whole walk: over the ground of one zone, or zone to zone through the passes with every
-- leg over the ground. -> points, rough (segments without ground data: {[k] = true}), partial
local function buildPath(c, px, py, gx, gy)
  local z = gridFor(c, px, py, gx, gy)
  if z then
    local pts, reached, rides = ns.TerrainRoute(z, px, py, gx, gy)
    if pts then
      local rough = {}
      for k in pairs(rides or {}) do rough[k] = "lift" end
      if not reached then rough[#pts - 1] = true pts[#pts + 1] = gx pts[#pts + 1] = gy end
      return pts, rough, not reached
    end
  end
  local net = ns.Route(c, px, py, gx, gy) or { px, py, gx, gy }
  local out, rough, partial = {}, {}, false
  for k = 1, #net - 3, 2 do
    local ax, ay, bx, by = net[k], net[k + 1], net[k + 2], net[k + 3]
    local zz = gridFor(c, ax, ay, bx, by)
    local leg, reached, rides
    if zz then leg, reached, rides = ns.TerrainRoute(zz, ax, ay, bx, by) end
    if #out == 0 then out[1], out[2] = ax, ay end
    if leg then
      local base = #out - 1  -- the leg's first point is out's last
      for q in pairs(rides or {}) do rough[base + q - 1] = "lift" end
      for q = 3, #leg do out[#out + 1] = leg[q] end
      if not reached then rough[#out - 1] = true out[#out + 1] = bx out[#out + 1] = by partial = partial or k + 3 >= #net end
    else
      rough[#out - 1] = true
      out[#out + 1] = bx
      out[#out + 1] = by
    end
  end
  return out, rough, partial
end

local function reroute(st, px, py)
  st.routed = GetTime and GetTime() or time()
  local c, gx, gy = st.cont, st.gx, st.gy
  worker = { co = coroutine.create(function() return buildPath(c, px, py, gx, gy) end), st = st, px = px, py = py }
  ns.StepTerrain()  -- (no line until the way is worked out: never a guess into a cliff)
end

-- work on the terrain path for a moment (called every frame until it's done)
function ns.StepTerrain()
  if not worker then return end
  local ok, pts, rough, partial = coroutine.resume(worker.co)
  if not ok then worker = nil return end
  if coroutine.status(worker.co) ~= "dead" then return end
  local st, wx, wy = worker.st, worker.px, worker.py
  worker = nil
  if st ~= ns.navState then return end
  if not pts then pts, rough = { wx, wy, st.gx, st.gy }, { [1] = true } end  -- no way known: say so (orange)
  st.path, st.rough, st.partial = pts, rough or {}, partial
  local any, lift = false, false
  for _, v in pairs(st.rough) do if v == "lift" then lift = true else any = true end end
  st.terrain = not any
  if lift and not st.toldLift then
    st.toldLift = true
    ns.Say("chatRoute", "The way there takes a lift: the purple part of the line. Step on and ride it, then follow the line on.")
  end
  if partial and st.quest and ns.SkipUnreachableStop and ns.SkipUnreachableStop(st.quest) then
    return  -- a route stop you can't walk to: the next stop's line is on its way
  end
  if partial and not st.warned then
    st.warned = true
    ns.Say("chatRoute", "That spot can't be reached on foot from here (probably a bridge or a lift): the line goes as close as the ground allows, the orange part is the rest.")
  elseif not st.terrain and not st.warned then
    st.warned = true
    ns.Say("chatRoute", "Part of the way has no walking path (a lift, a bridge or a boat): that part of the line is orange.")
  end
  if ns.DrawRouteDots then ns.DrawRouteDots() end
end

-- point the line at a place on a zone map (mx, my 0-1)
-- ask the app for a zone's ground (it reads the game's terrain; you get it at the next /reload)
local asked = {}
function ns.WantTerrain(map)
  if not map or not ns.db then return end
  ns.db.terrainWanted = ns.db.terrainWanted or {}
  local c, x, y = ns.MapToWorld(map, 0.5, 0.5)
  if c and ns.TerrainAt(c, x, y) then return end  -- already have it
  ns.db.terrainWanted[map] = time()
  if not asked[map] and ns.navState and ns.navState.map == map then
    asked[map] = true
    ns.Say("chatRoute", "The line here follows mapped cliffs only: the app is reading this zone's ground. "
      .. "The addon loads a line around every cliff by itself when you're away.")
  end
end

-- far away, the fastest way may start with a flight path, a boat or a zeppelin (Core.lua:
-- ns.TravelPlan, your faction's flight masters only) -> {at = world point to walk to first,
-- leg, text}, or nil when walking is fastest
function ns.TravelRide(map, x, y)
  if not ns.TravelFromHere then return nil end
  local plan = ns.TravelFromHere(map, x, y)
  for _, leg in ipairs(plan and plan.legs or {}) do
    if leg["do"] ~= "walk" then
      return { at = leg.at, dest = leg.dest, leg = leg, text = ns.TravelStepText(leg) .. string.format(", about %s in all", ns.Minutes and ns.Minutes(plan.s / 60) or (floor(plan.s / 60 + 0.5) .. " min")) }
    end
  end
  return nil
end

-- the map pin that goes with the line: Blizzard's map pin (user waypoint) on the line's place (after
-- any flight). Removing it, setting another one or Blizzard clearing it when you get there ends the line.
local PIN_YARDS = 10
local function pinOn(f)
  if not (f and C_Map and C_Map.HasUserWaypoint and C_Map.GetUserWaypoint) then return false end
  local ok, has = pcall(C_Map.HasUserWaypoint)
  if not ok or not ns.Plain(has) then return false end
  local ok2, p = pcall(C_Map.GetUserWaypoint)
  if not ok2 or type(p) ~= "table" or not p.position then return false end
  local map, x, y = ns.Plain(p.uiMapID), ns.XY(p.position)
  if not map or not x then return false end
  if map == f.map then return math.abs(x - f.mx) < 0.002 and math.abs(y - f.my) < 0.002 end
  -- (a pin on a city's map for a place on its zone's map, or the other way round)
  local c1, x1, y1 = ns.MapToWorld(map, x, y)
  local c2, x2, y2 = ns.MapToWorld(f.map, f.mx, f.my)
  return c1 ~= nil and c1 == c2 and (x1 - x2) ^ 2 + (y1 - y2) ^ 2 < PIN_YARDS * PIN_YARDS
end

-- the line's pin is gone: so is the line. true when it ended it
local function pinGone()
  local st = ns.navState
  if st and st.pinned and not pinOn(st.final) then
    ns.NavigateStop()
    return true
  end
  return false
end
ns.On("USER_WAYPOINT_UPDATED", pinGone)

local lastRide, lastRideAt = nil, 0
function ns.NavigateTo(map, mx, my, label, quest)
  if ns.db and ns.db.settings.routeLine == false then return end
  local c, gx, gy = ns.MapToWorld(map, mx, my)
  if not c then ns.navState = nil return end
  local final = { map = map, mx = mx, my = my, label = label }
  local ride = ns.FeatureOn("flyTo") and ns.TravelRide(map, mx * 1000, my * 1000) or nil
  if ride and ride.at then
    -- first the flight master (or the dock): the line leads there, then on from where you land
    ns.navState = { cont = tostring(ride.at.cont), gx = ride.at.x, gy = ride.at.y, label = ride.leg.from or label,
                    map = map, quest = quest, final = final, ride = ride }
    local now = GetTime and GetTime() or time()
    if ride.text ~= lastRide or now - lastRideAt > 120 then
      lastRide, lastRideAt = ride.text, now
      ns.Say("chatRoute", ride.text .. ". The line leads to the " .. (ride.leg["do"] == "fly" and "flight master" or "dock") .. " first.")
    end
  else
    ns.navState = { cont = c, gx = gx, gy = gy, label = label, map = map, quest = quest, final = final }
  end
  ns.navState.pinned = pinOn(final)  -- (the callers set the pin first, when map pins are on)
  c = ns.navState.cont
  local pc, px, py = ns.PlayerWorld()
  if pc == c then reroute(ns.navState, px, py) end
  ns.WantTerrain(map)
  ns.UpdateNavLine()
end

function ns.NavigateStop()
  ns.navState = nil
  ns.UpdateNavLine()
  if ns.DrawRouteDots then ns.DrawRouteDots() end  -- (off the world map too, if it's open)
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
      local kind = st.rough and st.rough[k]
      if kind == "lift" then tex:SetColorTexture(0.8, 0.4, 1, 0.95)
      elseif kind then tex:SetColorTexture(1, 0.6, 0.2, 0.95)
      else tex:SetColorTexture(0.3, 0.9, 1, 0.95) end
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
-- the line as world points every `step` yards along it (evenly, round its bends): {{x, y, rough}},
-- continent (for any map, OpenMap too). A part (walkable, rough or a lift) too short for a point of
-- its own gets one in its middle, so its colour still shows. At most `most` points (the step grows).
function ns.NavWorldPoints(step, most)
  local st = ns.navState
  if not st or not st.path then return nil end
  local out, path, rough = {}, st.path, st.rough or {}
  local function seg(k) return sqrt((path[k + 2] - path[k]) ^ 2 + (path[k + 3] - path[k + 1]) ^ 2) end
  if most then
    local total = 0
    for k = 1, #path - 3, 2 do total = total + seg(k) end
    step = max(step, total / most)
  end
  step = max(step, 0.5)
  local carry, from, dotsIn, runLen = 0, 1, 0, 0
  -- a part ends (k: the first segment after it): no point on it yet, one in its middle
  local function close(k)
    if dotsIn > 0 or runLen <= 0 then return end
    local half = runLen / 2
    for j = from, k - 2, 2 do
      local len = seg(j)
      if half <= len and len > 0 then
        out[#out + 1] = { path[j] + (path[j + 2] - path[j]) * half / len, path[j + 1] + (path[j + 3] - path[j + 1]) * half / len, rough[j] }
        return
      end
      half = half - len
    end
  end
  for k = 1, #path - 3, 2 do
    if k > 1 and rough[k] ~= rough[k - 2] then
      close(k)
      from, dotsIn, runLen = k, 0, 0
    end
    local ax, ay, bx, by = path[k], path[k + 1], path[k + 2], path[k + 3]
    local len = seg(k)
    local pos = carry
    while pos < len do
      out[#out + 1] = { ax + (bx - ax) * pos / len, ay + (by - ay) * pos / len, rough[k] }
      dotsIn = dotsIn + 1
      pos = pos + step
    end
    carry = pos - len
    runLen = runLen + len
  end
  close(#path - 1)
  return out, st.cont
end

-- the world-map line: walkable parts cyan, approximate parts orange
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
      if mx and mx >= 0 and mx <= 1 and my >= 0 and my <= 1 then out[#out + 1] = { mx, my, st.rough and st.rough[k] } end
    end
  end
  return out, not st.terrain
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
    if worker then ns.StepTerrain() end
    if acc < 0.04 then return end
    acc = 0
    drawMinimap()
  end)
  drawMinimap()
end

-- the flight paths you know, read from your flight map: travel times (here and in the app, after
-- the next /reload) use only these on a continent whose flight map you've opened
ns.On("TAXIMAP_OPENED", function()
  local c = ns.Char and ns.Char()
  if not c then return end
  c.flights = c.flights or {}
  if NumTaxiNodes and TaxiNodeName then
    for i = 1, ns.Plain(NumTaxiNodes()) or 0 do
      local name = ns.Plain(TaxiNodeName(i))
      local kind = TaxiNodeGetType and ns.Plain(TaxiNodeGetType(i))
      if type(name) == "string" and name ~= "" then c.flights[name] = kind ~= "NONE" end
    end
  elseif C_TaxiMap and C_TaxiMap.GetAllTaxiNodes and GetTaxiMapID then
    -- the newer flight map API: state 2 (Enum.FlightPathState.Unreachable) is a path you don't know
    local ok, nodes = pcall(C_TaxiMap.GetAllTaxiNodes, GetTaxiMapID())
    for _, n in ipairs(ok and type(nodes) == "table" and nodes or {}) do
      local name = ns.Plain(n.name)
      if type(name) == "string" and name ~= "" then c.flights[name] = ns.Plain(n.state) ~= 2 end
    end
  else
    return
  end
  ns.flightsVersion = (ns.flightsVersion or 0) + 1
end)

local function zoneHere()
  local map = C_Map and C_Map.GetBestMapForUnit and C_Map.GetBestMapForUnit("player")
  if map then ns.WantTerrain(map) end
end
ns.On("ZONE_CHANGED_NEW_AREA", zoneHere)

ns.On("WGF_READY", function()
  zoneHere()
  if not C_Timer then return end
  ticker = C_Timer.NewTicker(0.5, function()
    local st = ns.navState
    if not st or pinGone() then return end
    if st.ride then
      -- on a flight: nothing to work out until you land
      if UnitOnTaxi and ns.Plain(UnitOnTaxi("player")) then st.flying = true return end
      local c, px, py = ns.PlayerWorld()
      local a, b = st.ride.at, st.ride.dest
      local away = c and c == tostring(a.cont) and (px - a.x) ^ 2 + (py - a.y) ^ 2 or math.huge
      local near = c and b and c == tostring(b.cont) and (px - b.x) ^ 2 + (py - b.y) ^ 2 or math.huge
      -- landed, or off the boat: on to the place itself (and the next ride, if any)
      if st.flying or (c and c ~= st.cont) or (near < away and away > 200 * 200) then
        local f = st.final
        ns.NavigateTo(f.map, f.mx, f.my, f.label, st.quest)
        return
      end
    end
    local c, px, py = ns.PlayerWorld()
    if c ~= st.cont then return end
    local now = GetTime and GetTime() or time()
    if (px - st.gx) ^ 2 + (py - st.gy) ^ 2 < ARRIVED * ARRIVED then
      -- there: the line's done (at a flight master or a dock it goes on once you're on your way)
      if not st.ride then ns.NavigateStop() end
      return
    end
    if worker then return end  -- still working it out
    if not st.path then reroute(st, px, py) return end
    local off = onRoute(st.path, px, py)
    if off > OFF_ROUTE and now - (st.routed or 0) > REROUTE_EVERY then reroute(st, px, py) end
  end)
end)

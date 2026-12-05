-- Runs the addon's travel planner (Core.lua: ns.TravelPlan) outside the game.
-- usage: lua5.1 travel_harness.lua <addon dir> <data file> <faction> <trip> [<trip> ...]
--   trip: "fromMap,x,y,toMap,x,y,level" (map positions 0-1000)
-- prints "TRIP <seconds> <do:from>to;...>" (or "TRIP none") per trip, "MS <per plan>", then "OK"
local ADDON_DIR, FILE, FACTION = arg[1], arg[2], arg[3]
function UnitFactionGroup() return FACTION end
dofile(FILE)
local ns = {}
assert(loadfile(ADDON_DIR .. "/Core.lua"))("WoWGoldFinder", ns)
local t = ns.TravelData()
local trips = {}
for i = 4, #arg do
  local v = {}
  for n in arg[i]:gmatch("[^,]+") do v[#v + 1] = tonumber(n) end
  trips[#trips + 1] = v
end
if not t then
  print("NO DATA")
else
  for _, v in ipairs(trips) do
    local plan = ns.TravelPlan(ns.WorldPoint(v[1], v[2], v[3]), ns.WorldPoint(v[4], v[5], v[6]), v[7], nil)
    if not plan then
      print("TRIP none")
    else
      local legs = {}
      for _, leg in ipairs(plan.legs) do legs[#legs + 1] = leg["do"] .. ":" .. (leg.from or "") .. ">" .. (leg.to or "") end
      print(string.format("TRIP %.1f %s", plan.s, table.concat(legs, ";")))
    end
  end
  -- how long one plan takes (the addon works one out when you set off somewhere far)
  local v = trips[1]
  local a, b = ns.WorldPoint(v[1], v[2], v[3]), ns.WorldPoint(v[4], v[5], v[6])
  local t0 = os.clock()
  for _ = 1, 50 do ns.TravelPlan(a, b, v[7], nil) end
  print(string.format("MS %.3f", (os.clock() - t0) * 1000 / 50))
end
print("OK")

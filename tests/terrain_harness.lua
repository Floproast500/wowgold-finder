-- Runs the addon's walking-path finder over Terrain.lua outside the game.
-- usage: lua5.1 terrain_harness.lua <addon dir> <Terrain.lua> <sx> <sy> <gx> <gy>
-- prints "PATH reached|partial x,y x,y ..." then "OK"
local ADDON_DIR, FILE = arg[1], arg[2]
local sx, sy, gx, gy = tonumber(arg[3]), tonumber(arg[4]), tonumber(arg[5]), tonumber(arg[6])
local Frame = {}
Frame.__index = function(t, k) local v = rawget(Frame, k) if v then return v end if type(k) == "string" and k:match("^%u") then return function() end end end
function CreateFrame() return setmetatable({}, Frame) end
function GetTime() return 0 end
function time() return 0 end
local ns = { On = function() end, db = { settings = {} } }
dofile(FILE)
assert(loadfile(ADDON_DIR .. "/Navigate.lua"))("WoWGoldFinder", ns)
local z = ns.TerrainAt("0", sx, sy)
assert(z, "no terrain zone for the start")
local pts, reached = ns.TerrainRoute(z, sx, sy, gx, gy)
assert(pts, "no path")
local out = {}
for k = 1, #pts, 2 do out[#out + 1] = string.format("%.2f,%.2f", pts[k], pts[k + 1]) end
print("PATH " .. (reached and "reached" or "partial") .. " " .. table.concat(out, " "))
print("OK")

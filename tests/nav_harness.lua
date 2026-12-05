-- Runs the addon's route finder and minimap line outside the game.
-- usage: lua5.1 nav_harness.lua <addon dir> <Nav.lua> <x1> <y1> <x2> <y2>
-- prints "PATH x,y x,y ..." then "DOTS n" (minimap dots drawn) then "OK"
local ADDON_DIR, NAV_FILE = arg[1], arg[2]
local sx, sy, gx, gy = tonumber(arg[3]), tonumber(arg[4]), tonumber(arg[5]), tonumber(arg[6])
local Frame = {}
Frame.__index = function(t, k)
  local v = rawget(Frame, k)
  if v then return v end
  if type(k) == "string" and k:match("^%u") then return function() end end
end
function Frame:GetWidth() return 140 end
function Frame:GetFrameLevel() return 1 end
function Frame:IsShown() return true end
function Frame:Show() self.shown = true end
function Frame:Hide() self.shown = false end
function Frame:SetScript(n, f) self[n] = f end
local textures = {}
function Frame:CreateTexture() local t = setmetatable({}, Frame) textures[#textures + 1] = t return t end
function CreateFrame() return setmetatable({}, Frame) end
Minimap = CreateFrame()
function Minimap:GetViewRadius() return 200 end
function GetCVar() return "0" end
function GetPlayerFacing() return 0 end
function GetTime() return 0 end
function time() return 0 end
-- the player stands at the start: on map 1001 (0-1 position from the world spot)
local PX, PY = sx, sy
C_Map = {
  GetBestMapForUnit = function() return 1001 end,
  GetPlayerMapPosition = function(map)
    local mx, my = ns_ref.WorldToMap(map, PX, PY)
    return { GetXY = function() return mx, my end }
  end,
}
ns_ref = {}
local handlers = {}
ns_ref.On = function(e, f) handlers[e] = f end
ns_ref.db = { settings = {} }
ns_ref.Print = function() end
-- every switch on (Settings), the chat lines go nowhere
ns_ref.FeatureOn = function() return true end
ns_ref.Say = function() end
ns_ref.Plain = function(v) return v end
ns_ref.XY = function(pos) if pos then return pos:GetXY() end end
dofile(NAV_FILE)
if arg[7] then dofile(arg[7]) end  -- optional: walkable ground
local chunk = assert(loadfile(ADDON_DIR .. "/Navigate.lua"))
chunk("WoWGoldFinder", ns_ref)
local ns = ns_ref
local c = ns.MapToWorld(1001, 0.5, 0.5)
local path = ns.Route(c, sx, sy, gx, gy)
if not path then print("NOPATH") else
  local parts = {}
  for k = 1, #path, 2 do parts[#parts + 1] = string.format("%.1f,%.1f", path[k], path[k + 1]) end
  print("PATH " .. table.concat(parts, " "))
end
-- follow it: the minimap line from where you stand
local mx, my = ns.WorldToMap(1001, gx, gy)
local gm = 1001
if not mx or mx < 0 or mx > 1 or my < 0 or my > 1 then gm = 1002 mx, my = ns.WorldToMap(1002, gx, gy) end
ns.NavigateTo(gm, mx, my, "test")
for _ = 1, 2000 do ns.StepTerrain() end  -- the game gives it a slice every frame
ns.UpdateNavLine()
local shown = 0
for _, t in ipairs(textures) do if t.shown then shown = shown + 1 end end
print("DOTS " .. shown)
local pts = ns.NavMapPoints(1001) or {}
print("MAPDOTS " .. #pts)
local st = ns.navState
local rough = 0
for _ in pairs(st.rough or {}) do rough = rough + 1 end
local through = {}
for k = 1, #st.path, 2 do through[#through + 1] = string.format("%.0f,%.0f", st.path[k], st.path[k + 1]) end
print("GROUND " .. tostring(st.terrain) .. " ROUGH " .. rough .. " VIA " .. table.concat(through, " "))
print("OK")

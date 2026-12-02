-- WoW Gold Finder: gathering with your live skill levels and where you are right now.
local ADDON, ns = ...
if not CreateFrame then return end

local function skillsNow()
  local _, byName = ns.Professions()
  if ns.db and ns.db.settings.party and ns.PartyMembers then
    local skills = ns.PartySkills(ns.PartyMembers())
    return skills
  end
  return byName
end

-- a quest from one of the app's routes, starting at the waypoint nearest to you
function ns.RouteQuest(zone)
  local r = zone.route
  local items = {}
  local d = ns.Data()
  for _, n in ipairs(zone.nodes) do
    local f = d.gather.families[n.name]
    for _, item in ipairs(f and f.items or {}) do items[#items + 1] = item end
  end
  return {
    id = "route:" .. zone.map .. ":" .. table.concat(zone.profs, "+"), kind = "gather",
    title = table.concat(zone.profs, " & ") .. " loop in " .. zone.name,
    map = zone.map, zone = zone.name, waypoints = r and r.waypoints or {}, profit = r and r.gold_h or 0,
    cost = 0, play = 60, verified = true,
    steps = { { ["do"] = "gather", map = zone.map, zone = zone.name, minutes = 60, items = items } },
  }
end

local function build(page)
  page.info = ns.Text(page, "GameFontHighlight")
  page.info:SetPoint("TOPLEFT", 4, -2)
  page.info:SetWidth(530)
  page.list = ns.List(page, 34)
  page.list:SetPoint("TOPLEFT", 0, -58)
  page.list:SetPoint("BOTTOMRIGHT", -24, 0)
end

local function refresh(page)
  if not ns.HasData() or not ns.Data().gather then
    page.info:SetText("No gathering data from the app yet. In the app: Setup -> In-game addon -> Install / Update, then /reload.")
    page.list:Set({})
    return
  end
  local skills = skillsNow()
  local parts = {}
  for prof, sk in pairs(skills) do
    if (ns.Data().gather.professions or {})[prof] then parts[#parts + 1] = prof .. " " .. sk end
  end
  local map, zoneName = ns.Where()
  local zones = ns.RankZones(skills)
  local here
  for _, z in ipairs(zones) do if z.map == map then here = z end end
  local lines = { (#parts > 0 and table.concat(parts, ", ") or "No gathering professions") ..
    (ns.db.settings.party and "  |cffaaaaaa(whole party)|r" or "") }
  if here then
    local nodes = {}
    for i = 1, math.min(4, #here.nodes) do
      local n = here.nodes[i]
      local c = ns.COLOR_RGB[n.color or "grey"]
      nodes[#nodes + 1] = string.format("|cff%02x%02x%02x%s|r", c[1] * 255, c[2] * 255, c[3] * 255, n.name)
    end
    lines[2] = "Here in " .. (zoneName or here.name) .. ": " .. table.concat(nodes, ", ")
  else
    lines[2] = "Here in " .. (zoneName or "?") .. ": nothing you can gather"
  end
  local unlock = ns.NextUnlocks(skills, 2)
  if unlock[1] then
    lines[3] = string.format("Next: %s at %s %d (+%d), ~%s per node", unlock[1].name, unlock[1].prof, unlock[1].skill,
      unlock[1].away, ns.Money(unlock[1].value))
  end
  page.info:SetText(table.concat(lines, "\n"))
  local rows = {}
  for i = 1, math.min(25, #zones) do
    local z = zones[i]
    local names = {}
    for k = 1, math.min(3, #z.nodes) do names[k] = z.nodes[k].name end
    rows[#rows + 1] = {
      left = (z.map == map and "|cff40ff40> |r" or "") .. z.name,
      right = z.route and (ns.Money(z.route.gold_h) .. "/h") or (ns.Money(z.avg) .. "/node"),
      sub = table.concat(names, ", ") .. (z.route and string.format("  -  %.0f nodes/h, %s loop  -  click: start this route", z.route.nodes_h or 0, ns.Minutes(z.route.loop)) or ""),
      onClick = function()
        if ns.Accept then ns.Accept(ns.RouteQuest(z)) end
      end,
    }
  end
  page.list:Set(rows)
end

ns.AddTab("gathering", "Gathering", build, refresh, 2)
ns.On("WGF_ZONE", ns.RefreshOpen)
ns.On("WGF_SKILLS", ns.RefreshOpen)

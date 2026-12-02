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
    map = zone.map, zone = zone.name, waypoints = r and r.waypoints or {}, spots = r and r.spots or nil,
    profs = zone.profs, profit = r and r.gold_h or 0,
    cost = 0, play = 60, verified = true,
    steps = { { ["do"] = "gather", map = zone.map, zone = zone.name, minutes = 60, items = items } },
  }
end

local function build(page)
  page.skills = ns.OneLine(ns.Text(page, "GameFontHighlight"))
  page.skills:SetPoint("TOPLEFT", 2, -2)
  page.skills:SetPoint("TOPRIGHT", -2, -2)
  page.here = ns.OneLine(ns.Text(page, "GameFontHighlightSmall"))
  page.here:SetPoint("TOPLEFT", 2, -20)
  page.here:SetPoint("TOPRIGHT", -2, -20)
  page.next = ns.OneLine(ns.Text(page, "GameFontHighlightSmall"))
  page.next:SetPoint("TOPLEFT", 2, -34)
  page.next:SetPoint("TOPRIGHT", -2, -34)
  page.who = ns.Choice(page, "Plan for:", {
    { value = false, label = "Just me", tip = "Zones for your own gathering professions." },
    { value = true, label = "My party", tip = "Zones for everyone's gathering professions together." },
  }, function() return ns.db.settings.party and true or false end,
     function(v) ns.db.settings.party = v ns.RefreshOpen() end, 92)
  page.who:SetPoint("TOPLEFT", 2, -54)
  page.list = ns.List(page, 38)
  page.list:SetPoint("TOPLEFT", 0, -82)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.hint = ns.Hint(page, "Click a zone to start its gathering route as a quest, with waypoints on your map.")
end

local function colored(name, color)
  local c = ns.COLOR_RGB[color or "grey"]
  return string.format("|cff%02x%02x%02x%s|r", c[1] * 255, c[2] * 255, c[3] * 255, name)
end

local function refresh(page)
  page.who:Update()
  if not ns.HasData() or not ns.Data().gather then
    page.skills:SetText("No gathering data from the app yet.")
    page.here:SetText("In the app: Setup -> In-game addon -> Install addon, then type /reload here.")
    page.next:SetText("")
    page.list:Set({}, "Once the app has sent its data, the best gathering zones for your skill appear here.")
    return
  end
  local skills = skillsNow()
  local parts = {}
  for prof, sk in pairs(skills) do
    if (ns.Data().gather.professions or {})[prof] then parts[#parts + 1] = prof .. " " .. sk end
  end
  table.sort(parts)
  local map, zoneName = ns.Where()
  local zones = ns.RankZones(skills)
  local here
  for _, z in ipairs(zones) do if z.map == map then here = z end end
  page.skills:SetText(#parts > 0 and ("Your gathering skills: " .. table.concat(parts, ", ")
    .. (ns.db.settings.party and "  |cffaaaaaa(whole party)|r" or "")) or "You have no gathering professions (Mining, Herbalism, Skinning, Fishing).")
  if here then
    local nodes = {}
    for i = 1, math.min(4, #here.nodes) do nodes[#nodes + 1] = colored(here.nodes[i].name, here.nodes[i].color) end
    page.here:SetText("Here in " .. (zoneName or here.name) .. ": " .. table.concat(nodes, ", "))
  else
    page.here:SetText("Here in " .. (zoneName or "this zone") .. ": nothing you can gather")
  end
  local unlock = ns.NextUnlocks(skills, 1)[1]
  page.next:SetText(unlock and string.format("Next unlock: %s at %s %d (%d more points), about %s per node",
    unlock.name, unlock.prof, unlock.skill, unlock.away, ns.Money(unlock.value)) or "")
  local rows = {}
  for i = 1, math.min(25, #zones) do
    local z = zones[i]
    local names = {}
    for k = 1, math.min(3, #z.nodes) do names[k] = colored(z.nodes[k].name, z.nodes[k].color) end
    local tip = { z.name, string.format("Nodes you can gather here: %d spots", z.count) }
    for k = 1, math.min(6, #z.nodes) do
      tip[#tip + 1] = string.format("  %s: %d spots, about %s each", colored(z.nodes[k].name, z.nodes[k].color), z.nodes[k].spawns, ns.Money(z.nodes[k].value))
    end
    if z.route then
      tip[#tip + 1] = string.format("Route: about %s an hour, %.0f nodes an hour, %s per loop",
        ns.Money(z.route.gold_h), z.route.nodes_h or 0, ns.Minutes(z.route.loop))
    end
    tip[#tip + 1] = "|cffaaaaaaOrange: always gives a skill point. Yellow: usually. Green: sometimes. Grey: never.|r"
    tip[#tip + 1] = "|cffaaaaaaClick: start this route as a quest with waypoints.|r"
    rows[#rows + 1] = {
      left = (z.map == map and "|cff40ff40You are here: |r" or "") .. z.name,
      right = z.route and ("|cff40ff40" .. ns.Money(z.route.gold_h) .. "/h|r") or ns.Money(z.avg),
      badge = z.route and "" or "per node",
      sub = table.concat(names, ", "),
      tip = tip,
      onClick = function()
        if ns.Accept then ns.Accept(ns.RouteQuest(z)) end
      end,
    }
  end
  page.list:Set(rows, "No zones for your gathering skills yet.")
end

-- nodes you really gathered (where, and which kind): the app trusts those spots more
ns.On("LOOT_OPENED", function()
  if not GetLootSourceInfo or not ns.db then return end
  local ok, guid = pcall(GetLootSourceInfo, 1)
  guid = ok and ns.Plain(guid) or nil
  if type(guid) ~= "string" then return end
  local kind, _, _, _, _, id = strsplit("-", guid)
  id = tonumber(id)
  if kind ~= "GameObject" or not id then return end
  local map, _, x, y = ns.Where()
  if not map or not x then return end
  ns.db.mined = ns.db.mined or {}
  local mx, my = math.floor(x * 1000 + 0.5), math.floor(y * 1000 + 0.5)
  table.insert(ns.db.mined, { map, mx, my, id, time() })
  while #ns.db.mined > 3000 do table.remove(ns.db.mined, 1) end
  if ns.GatheredAt then ns.GatheredAt(map, mx, my) end
end)

ns.AddTab("gathering", "Gathering", build, refresh, 2)
ns.On("WGF_ZONE", ns.RefreshOpen)
ns.On("WGF_SKILLS", ns.RefreshOpen)

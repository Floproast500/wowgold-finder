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
    profs = zone.profs, profit = r and r.gold_h or 0, cal = r and r.cal,
    cost = 0, play = 60, verified = true,
    steps = { { ["do"] = "gather", map = zone.map, zone = zone.name, minutes = 60, items = items } },
  }
end

-- a gathering loop among the Plan's tasks, as the Gathering tab has it: the app's route for you
-- alone or your party (party), at your Competition. Other tasks come back as they are.
function ns.GatherTaskAt(t, party)
  local map, profs = tostring(t and t.id or ""):match("^route:(%d+):(.+)$")
  local z = map and ((((ns.Data() or {}).gather or {}).zones) or {})[tonumber(map)]
  local r = z and (party and z.party and z.party[profs] or (z.routes and z.routes[profs]))
  if not r then return t end
  if ns.RouteAt then r = ns.RouteAt(r) end
  local out = {}
  for k, v in pairs(t) do out[k] = v end
  local ev = math.floor(r.gold_h + 0.5)
  -- (what sells within a day: the same share of it)
  out.ev24 = (t.ev or 0) > 0 and math.floor((t.ev24 or 0) * ev / t.ev + 0.5) or ev
  out.profit, out.ev, out.cal = ev, ev, r.cal
  out.waypoints, out.spots = r.waypoints or t.waypoints, r.spots or t.spots
  return out
end

-- kills an hour a party makes against one player (Gathering's "My party": you and the party members
-- here), the app's rule (gathering.party_kills)
function ns.PartyKills()
  local bonus = ((ns.Data() or {}).gather or {}).party_kill_bonus or 0
  if not (ns.db and ns.db.settings.party and ns.PartyMembers) then return 1 end
  return 1 + bonus * math.max(0, #ns.PartyMembers() - 1)
end

-- skinning zones for a live Skinning skill: the creatures you can skin there, coloured by
-- skill-up chance (the app's list is for your skill at logout)
function ns.SkinningRows(skill)
  local g = (ns.Data() or {}).gather or {}
  local out = {}
  if not skill then return out end
  for _, z in ipairs(g.skinning or {}) do
    local mobs, n, value = {}, 0, 0
    for _, m in ipairs(z.mobs or {}) do
      if (m[6] or 1) <= skill then
        mobs[#mobs + 1] = { name = m[1], level = m[2], spawns = m[3], value = m[4], npc = m[5],
                            color = ns.SkillColor("Skinning", m[6] or 1, skill) }
        n, value = n + (m[3] or 0), value + (m[3] or 0) * (m[4] or 0)
      end
    end
    if #mobs > 0 and n > 0 then
      local per = value / n  -- only the creatures your skill can skin
      -- (at your kills an hour: timed from your fights, or Kills an hour on this tab; for your party,
      -- each extra member adds the app's share: gathering.party_kills)
      local kills = (ns.KillRate and ns.KillRate() or z.kills_h or 0) * ns.PartyKills()
      out[#out + 1] = { zone = z.zone, map = z.map, per = per, gold_h = per * kills, kills_h = kills, mobs = mobs }
    end
  end
  table.sort(out, function(a, b) return (a.gold_h or 0) > (b.gold_h or 0) end)
  return out
end

-- fishing zones for a live Fishing skill: below a zone's skill some fish get away
function ns.FishingRows(skill)
  local g = (ns.Data() or {}).gather or {}
  local out = {}
  if not skill then return out end
  local casts = g.casts_h or 0
  for _, z in ipairs(g.fishing or {}) do
    local land = math.min(1, math.max(0, (skill - z.skill + 100) / 100))
    if land > 0.25 then
      out[#out + 1] = { zone = z.zone, map = z.map, skill = z.skill, per = z.per, land = land, gold_h = z.per * casts * land }
    end
  end
  table.sort(out, function(a, b) return a.gold_h > b.gold_h end)
  return out
end

-- loops through fishing pools for a live Fishing skill: below a zone's skill some fish get away,
-- so the same catches take longer (a loop: t seconds on the way, f fishing at full skill, v gold)
function ns.PoolRows(skill)
  local g = (ns.Data() or {}).gather or {}
  local out = {}
  if not skill then return out end
  -- (at your Competition: fewer pools left for you means less fishing and less gold a loop)
  local k = ns.CompetitionScale("gathering_competition")
  for _, z in ipairs(g.pools or {}) do
    local land = math.min(1, math.max(0, (skill - z.skill + 100) / 100))
    if land > 0.25 then
      local loop = (z.t or 0) + (z.f or 0) * k / land
      out[#out + 1] = { zone = z.zone, map = z.map, skill = z.skill, land = land, per = z.per, names = z.names or {},
                        gold_h = loop > 0 and (z.v or 0) * k * 3600 / loop or 0,
                        pools_h = loop > 0 and (z.pools_h or 0) * ((z.t or 0) + (z.f or 0)) * k / loop or z.pools_h, pool = z }
    end
  end
  table.sort(out, function(a, b) return a.gold_h > b.gold_h end)
  return out
end

-- a fishing pool loop as a quest: walk the app's loop, fish each pool you find
function ns.PoolQuest(z)
  local p = z.pool or z
  return {
    id = "pools:" .. (p.map or 0), kind = "gather", title = "Fishing pools in " .. (p.zone or "?"),
    map = p.map, zone = p.zone, waypoints = p.waypoints or {}, spots = p.spots, profs = { "Fishing" },
    profit = math.floor(z.gold_h or 0), cal = p.cal, cost = 0, play = 60, verified = true,
    steps = { { ["do"] = "gather", map = p.map, zone = p.zone, minutes = 60, items = p.items or {} } },
  }
end

local VIEWS = {
  { value = "routes", label = "Routes", tip = "The best zones and loops for gold with the professions you have." },
  { value = "level", label = "Level up", tip = "Where each profession gets the most skill points an hour." },
  { value = "unlocks", label = "Coming up", tip = "Node types your next skill points open up, and where they grow most." },
  { value = "skinning", label = "Skinning", tip = "Zones with creatures you can skin, gold an hour from the skins." },
  { value = "fishing", label = "Fishing", tip = "Zones to fish, gold an hour, how many fish you land at your skill." },
}

local function build(page)
  -- row 1: the view (no caption) on the left, Plan for on the right; then what you have and where you are
  page.view = ns.Choice(page, nil, VIEWS, function() return ns.db.settings.gatherView or "routes" end,
    function(v) ns.db.settings.gatherView = v ns.RefreshOpen() end)
  page.who = ns.Choice(page, "Plan for:", {
    { value = false, label = "Just me", tip = "Zones for your own gathering professions." },
    { value = true, label = "My party", tip = "Zones for everyone's gathering professions together." },
  }, function() return ns.db.settings.party and true or false end,
     function(v) ns.db.settings.party = v ns.RefreshOpen() end)
  -- this tab's own: how much other players get to first (routes and pools), and kills an hour
  -- (skinning); both change the list at once
  page.competition = ns.TabSetting(page, "gathering_competition")
  page.kills = ns.TabSetting(page, "kill_rate")
  page.toolbar = ns.Toolbar(page, 0)
  page.toolbar:Add(page.view)
  page.toolbar:Add(page.who, { right = true })
  page.toolbar:Add(page.competition, { newLine = true })
  page.toolbar:Add(page.kills)
  page.skills = ns.Wrap(ns.Text(page, "GameFontHighlight"))
  page.here = ns.Wrap(ns.Text(page, "GameFontHighlightSmall"))
  page.next = ns.Wrap(ns.Text(page, "GameFontHighlightSmall"))
  page.list = ns.List(page, 38)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  function page:Layout(w)
    ns.Stack(self, self.toolbar:Layout(w), { self.skills, self.here, self.next }, self.list)
  end
  -- the hint's hover also says what the estimates assume
  page.hint = ns.Hint(page, "Click a zone for its route and details.", function()
    local a = ((ns.Data() or {}).gather or {}).assume
    local out = { "Start a route as a quest from its details, with waypoints on your map." }
    if not a then return out end
    return { out[1], " ", "Estimates, best used to compare zones:",
      string.format("%d%% of nodes taken by other players, travelling at %s yards a second, %ss a node, %d kills an hour, %d casts an hour.",
        math.floor((ns.AppSetting("gathering_competition") or 0) * 100 + 0.5), tostring(a.speed or "?"), tostring(a.per_node or "?"),
        ns.KillRate and ns.KillRate() or 40, a.casts_h or 0),
      "Competition and Kills an hour are on this tab.",
      "Node locations: forever-db community data. Yields: Classic loot tables and community reports." }
  end)
  page.assume = page.hint.hover
end

local function routeTip(z)
  local tip = { z.name, string.format("Nodes you can gather here: %d spots", z.count) }
  local wp = z.route and z.route.waypoints and z.route.waypoints[1]
  local trip = ns.TravelTip and ns.TravelTip(z.map, wp and wp[1], wp and wp[2])
  if trip then tip[#tip + 1] = trip end
  for k = 1, math.min(6, #z.nodes) do
    tip[#tip + 1] = string.format("  %s: %d spots, about %s each", (function(n)
      local c = ns.COLOR_RGB[n.color or "grey"]
      return string.format("|cff%02x%02x%02x%s|r", c[1] * 255, c[2] * 255, c[3] * 255, n.name)
    end)(z.nodes[k]), z.nodes[k].spawns, ns.Money(z.nodes[k].value))
  end
  local r = z.route
  if r then
    tip[#tip + 1] = string.format("Route: about %s an hour, %.0f nodes an hour, %s per loop%s",
      ns.Money(r.gold_h), r.nodes_h or 0, ns.Minutes(r.loop), r.yards and string.format(" (%d yards)", r.yards) or "")
    if r.cal and r.est then
      tip[#tip + 1] = string.format("|cffaaaaaaYour %d %s quests made %d%% of the estimate (%s an hour).|r", r.cal_n or 0,
        table.concat(z.profs or {}, " & "), math.floor(r.cal * 100 + 0.5), ns.Money(r.est))
    end
    local ups = {}
    for prof, n in pairs(r.skillups or {}) do ups[#ups + 1] = string.format("%s +%.0f", prof, n) end
    table.sort(ups)
    if #ups > 0 then tip[#tip + 1] = "Skill points an hour: " .. table.concat(ups, ", ") end
    if r.proven then tip[#tip + 1] = string.format("|cffaaaaaa%d%% of that is priced from real sales.|r", math.floor(r.proven * 100 + 0.5)) end
    if r.items and #r.items > 0 then
      tip[#tip + 1] = " "
      tip[#tip + 1] = "What you bring home an hour:"
      for k = 1, math.min(8, #r.items) do
        local it = r.items[k]
        tip[#tip + 1] = string.format("  %.1f x %s at %s = %s%s%s", it[2], ns.ItemName(it[1]), ns.Money(it[3]), ns.Money(it[4]),
          it[5] == 1 and "" or "  |cffff9933unproven|r", it[6] == 1 and "  |cffff9933more than sells|r" or "")
      end
    end
    local mail = r.mail
    if mail then
      local mz = ((ns.Data() or {}).zinfo or {})[mail[1]]
      tip[#tip + 1] = string.format("Nearest mailbox: %s (%.0f, %.0f), about %d yards from the loop as the crow flies.",
        mz and mz.name or "?", mail[2] / 10, mail[3] / 10, mail[4] or 0)
    end
  end
  local flag = ns.ZoneFlag(z.map)
  if flag == "contested" then tip[#tip + 1] = "|cffff9933Contested zone: on a PvP ruleset the other faction can attack you here.|r"
  elseif flag then tip[#tip + 1] = "|cffff4040" .. flag .. ": its guards attack you.|r" end
  return tip
end

local function colored(name, color)
  local c = ns.COLOR_RGB[color or "grey"]
  return string.format("|cff%02x%02x%02x%s|r", c[1] * 255, c[2] * 255, c[3] * 255, name)
end

-- profession ranks: the next cap, and the skill and level it needs
local NEXT_RANK = { [75] = { 150, "Journeyman", 50, 10 }, [150] = { 225, "Expert", 125, 20 }, [225] = { 300, "Artisan", 200, 35 } }

ns.GATHERING_PROFS = { Mining = true, Herbalism = true, Skinning = true, Fishing = true }

-- where to train your professions: one row each with the trainers the app found (nearest zones
-- first, yours on top); "train now" once you're close to your cap and can learn the next rank.
-- only(name) picks which professions (Gathering shows the gathering ones, Crafting the rest).
function ns.TrainingRows(profs, level, only)
  local trainers = ((ns.Data() or {}).gather or {}).trainers or {}
  profs = profs or ns.Professions()
  level = level or ns.Plain(UnitLevel("player")) or 1
  local here = ns.Where()
  local rows = {}
  for _, p in ipairs(profs) do
    local list = trainers[p.name]
    local nr = NEXT_RANK[p.max or 0]
    if list and #list > 0 and nr and (not only or only(p.name)) then
      local sorted = {}
      for i, t in ipairs(list) do sorted[i] = t end
      -- (yours first, then the app's order: nearest zones first)
      local at = {}
      for i, t in ipairs(list) do at[t] = i end
      table.sort(sorted, function(a, b) if (a[3] == here) ~= (b[3] == here) then return a[3] == here end return at[a] < at[b] end)
      local t = sorted[1]
      local due = (p.skill or 0) >= nr[3]  -- skilled enough for the next rank
      local can = due and level >= nr[4]
      local tip = { string.format("%s: train %s (up to %d)", p.name, nr[2], nr[1]),
        string.format("Needs skill %d and level %d. You: %d / %d, level %d.", nr[3], nr[4], p.skill or 0, p.max or 0, level) }
      for i = 1, math.min(4, #sorted) do
        local x = sorted[i]
        tip[#tip + 1] = string.format("  %s - %s (%.0f, %.0f)", x[2], x[6] or "?", (x[4] or 0) / 10, (x[5] or 0) / 10)
      end
      tip[#tip + 1] = "Trainers friendly to you, from forever-db."
      ns.TipFooter(tip, { click = "pin the first on your map" })
      rows[#rows + 1] = {
        icon = "learn",
        left = string.format("Train %s: %s", p.name, nr[2]),
        color = due and { 1, 0.82, 0 } or { 0.67, 0.67, 0.67 },
        right = due and (can and ns.Badge("active", "train now") or ns.Badge("later", string.format("at level %d", nr[4])))
          or ns.Badge("later", string.format("from skill %d", nr[3])),
        sub = string.format("%s - %s (%.0f, %.0f)", t[2], t[6] or "?", (t[4] or 0) / 10, (t[5] or 0) / 10),
        tip = tip, due = due,
        onClick = function() ns.PinPlace(t[3], t[4], t[5], t[2]) ns.Say("chatPins", string.format("Pinned %s (%s trainer) in %s.", t[2], p.name, t[6] or "?")) end,
      }
    end
  end
  table.sort(rows, function(a, b) if a.due ~= b.due then return a.due end return a.left < b.left end)
  return rows
end

local function otherViewRows(view, skills)
  local g = ns.Data().gather or {}
  local rows = {}
  if view == "level" then
    local party = ns.db.settings.party and g.leveling_party
    for prof, list in pairs(party or g.leveling or {}) do
      if skills[prof] then
        for i, x in ipairs(list) do
          rows[#rows + 1] = {
            left = string.format("%s: %s", prof, x[1]), right = string.format("+%.0f/h", x[3]), badge = ns.Money(x[4]) .. "/h",
            sub = string.format("%s #%d: about %.0f skill points an hour, %s an hour in gold", prof, i, x[3], ns.Money(x[4])),
            tip = ns.TipFooter({ prof .. " in " .. x[1], "About " .. string.format("%.0f", x[3]) .. " skill points an hour on the app's loop." },
              { click = "start the loop as a quest" }),
            sortKey = prof .. string.format("%03d", i),
            onClick = function()
              for _, z in ipairs(ns.RankZones(skills, ns.db.settings.party)) do if z.map == x[2] then ns.Accept(ns.RouteQuest(z)) return end end
              ns.Print("No loop for " .. x[1] .. " at your skill right now.")
            end,
          }
        end
      end
    end
    table.sort(rows, function(a, b) return a.sortKey < b.sortKey end)
    return rows, "No gathering profession to level (or nothing left to learn from nodes)."
  elseif view == "unlocks" then
    -- gathering trainers only (crafting trainers are on the Crafting tab's Coming up)
    local train = ns.TrainingRows(nil, nil, function(name) return ns.GATHERING_PROFS[name] end)
    if #train > 0 then
      rows[#rows + 1] = { header = "Where to train" }
      for _, t in ipairs(train) do rows[#rows + 1] = t end
    end
    local unlocks = ns.NextUnlocks(skills, 12)
    if #unlocks > 0 and #train > 0 then rows[#rows + 1] = { header = "Next unlocks" } end
    for _, u in ipairs(unlocks) do
      rows[#rows + 1] = {
        icon = "gather",
        left = u.name, right = string.format("+%d", u.away), badge = u.prof .. " " .. u.skill,
        sub = string.format("about %s a node%s", ns.Money(u.value or 0), u.best and (", most in " .. u.best) or ""),
        tip = { u.name, string.format("Opens at %s %d: %d more points.", u.prof, u.skill, u.away),
          string.format("About %s a node.", ns.Money(u.value or 0)), u.best and ("Grows most in " .. u.best .. ".") or nil },
      }
    end
    return rows, { tone = "neutral", title = "Nothing new to unlock for your gathering skills." }
  elseif view == "skinning" then
    local list = ns.SkinningRows(skills.Skinning)
    for _, z in ipairs(list) do
      local names = {}
      for k = 1, math.min(3, #z.mobs) do
        local m = z.mobs[k]
        local c = ns.COLOR_RGB[m.color or "grey"]
        names[k] = string.format("|cff%02x%02x%02x%s|r %d", c[1] * 255, c[2] * 255, c[3] * 255, m.name, m.level or 0)
      end
      local tip = { z.zone, string.format("About %s a skin, %d kills an hour.", ns.Money(z.per), z.kills_h or 0) }
      if ns.TravelTip then tip[#tip + 1] = ns.TravelTip(z.map) end
      for k = 1, math.min(6, #z.mobs) do
        local m = z.mobs[k]
        tip[#tip + 1] = string.format("  %s (level %d): %d spawns, %s a skin", m.name, m.level or 0, m.spawns or 0, ns.Money(m.value))
      end
      ns.TipFooter(tip, { click = "farm the first creature as a quest (kill, skin, loot)" })
      rows[#rows + 1] = {
        left = z.zone .. ns.ZoneFlagText(z.map), right = "|cff40ff40" .. ns.Money(z.gold_h) .. "/h|r", badge = ns.Money(z.per) .. " a skin",
        sub = table.concat(names, ", "), tip = tip,
        onClick = function()
          local m = z.mobs[1]
          local mob = m and m.npc and ns.Mob and ns.Mob(m.npc)
          if mob and ns.MobQuest then ns.Accept(ns.MobQuest(mob, z.gold_h))
          else ns.Print("The encyclopedia has no entry for " .. (m and m.name or "that creature") .. ".") end
        end,
      }
    end
    return rows, skills.Skinning and "No zones with creatures you can skin at your level." or "You don't have Skinning."
  elseif view == "fishing" then
    for _, z in ipairs(ns.FishingRows(skills.Fishing)) do
      rows[#rows + 1] = {
        left = z.zone .. ns.ZoneFlagText(z.map), right = "|cff40ff40" .. ns.Money(z.gold_h) .. "/h|r", badge = string.format("%d%% landed", math.floor(z.land * 100 + 0.5)),
        sub = string.format("zone skill %d  -  about %s a catch", z.skill, ns.Money(z.per)),
        tip = { z.zone, string.format("Fishing skill %d zone: you land about %d%% of the fish at your skill.", z.skill, math.floor(z.land * 100 + 0.5)),
          string.format("About %s a catch.", ns.Money(z.per)) },
      }
    end
    for _, z in ipairs(ns.PoolRows(skills.Fishing)) do
      rows[#rows + 1] = {
        left = "Pools: " .. z.zone, right = "|cff40ff40~" .. ns.Money(z.gold_h) .. "/h|r",
        badge = string.format("~%.0f pools/h", z.pools_h or 0),
        sub = table.concat(z.names, ", "),
        tip = { "Fishing pools in " .. z.zone, string.format("A loop through %s: about %.0f pools an hour, about %s a catch.", table.concat(z.names, ", "), z.pools_h or 0, ns.Money(z.per or 0)),
          string.format("Fishing skill %d zone: you land about %d%% at your skill.", z.skill, math.floor(z.land * 100 + 0.5)),
          ns.TravelTip and ns.TravelTip(z.map, (z.pool.waypoints or {})[1] and z.pool.waypoints[1][1], (z.pool.waypoints or {})[1] and z.pool.waypoints[1][2]) or "",
          "|cffaaaaaaAn estimate (how many pools are up isn't published).|r", actions = { click = "start the loop as a quest" } },
        onClick = function() ns.Accept(ns.PoolQuest(z)) end,
      }
    end
    return rows, skills.Fishing and "No fishing zones for your skill." or "You don't have Fishing."
  end
  return rows, ""
end

local function refresh(page)
  page.who:Update()
  page.view:Update()
  local view = ns.db.settings.gatherView or "routes"
  page.competition:SetShown(view == "routes" or view == "fishing")
  page.kills:SetShown(view == "skinning")
  page.competition:Update()
  page.kills:Update()
  page:Layout(ns.PageWidth(page))
  if not ns.HasData() or not ns.Data().gather then
    page.skills:SetText("")
    page.here:SetText("")
    page.next:SetText("")
    page.list:Set({}, { title = "No gathering data from the app.", body = "The best zones for your skills show here." })
    return
  end
  local skills = skillsNow()
  local parts = {}
  for prof, sk in pairs(skills) do
    if (ns.Data().gather.professions or {})[prof] then parts[#parts + 1] = prof .. " " .. sk end
  end
  table.sort(parts)
  local map, zoneName = ns.Where()
  local zones = ns.RankZones(skills, ns.db.settings.party)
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
  page.next:SetText(unlock and string.format("Next unlock: %s at %s %d (%d more points), about %s per node%s",
    unlock.name, unlock.prof, unlock.skill, unlock.away, ns.Money(unlock.value), unlock.best and (", most in " .. unlock.best) or "") or "")
  if view ~= "routes" then
    local rows, empty = otherViewRows(view, skills)
    page.list:Set(rows, empty)
    return
  end
  local rows = {}
  for i = 1, math.min(25, #zones) do
    local z = zones[i]
    local names = {}
    for k = 1, math.min(3, #z.nodes) do names[k] = colored(z.nodes[k].name, z.nodes[k].color) end
    local tip = routeTip(z)
    tip[#tip + 1] = "|cffaaaaaaOrange: always gives a skill point. Yellow: usually. Green: sometimes. Grey: never.|r"
    ns.TipFooter(tip, { click = "start this route as a quest (with waypoints)", ctrl = z.route and z.route.mail and "pin the nearest mailbox" or nil })
    rows[#rows + 1] = {
      icon = "gather",
      left = (z.map == map and "|cff40ff40You are here: |r" or "") .. z.name .. ns.ZoneFlagText(z.map),
      right = z.route and ("|cff40ff40" .. ns.Money(z.route.gold_h) .. "/h|r") or ns.Money(z.avg),
      badge = z.route and "" or "per node",
      sub = table.concat(names, ", "),
      tip = tip,
      more = z.route and z.route.mail and { { "Pin the nearest mailbox", function() ns.PinMailbox(z.route.mail) end } } or nil,
      onClick = function()
        if IsControlKeyDown and IsControlKeyDown() and z.route and z.route.mail then ns.PinMailbox(z.route.mail)
        elseif ns.Accept then ns.Accept(ns.RouteQuest(z)) end
      end,
    }
  end
  page.list:Set(rows, "No zones for your gathering skills.")
end

-- nodes you really gathered (where, and which kind): the app trusts those spots more
ns.On("LOOT_OPENED", function()
  if not GetLootSourceInfo or not ns.db or not ns.FeatureOn("recordNodes") then return end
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

-- what creatures drop (a corpse's loot window): {[npc] = {k = corpses looted, i = {[item] = corpses
-- that had it}}}. WoW: Forever's own creatures have no loot in any database; the app fills them in.
-- Skinning and pick pocket open the same window on a creature: those aren't its drops.
local NOT_DROPS = { [8613] = true, [8617] = true, [8618] = true, [10768] = true, [921] = true,
  [2575] = true, [2576] = true, [3564] = true, [10248] = true, [2366] = true, [2368] = true, [3570] = true, [11993] = true }
local lootedCorpses, nLooted, notDropsAt, nCreatures = {}, 0, -100, nil
-- the money on a corpse (m = copper from mk corpses): what your gold went up by while its loot
-- window was open, or just after it closed. Only a window with one corpse counts.
local MONEY_WAIT, MONEY_GRACE = 30, 2   -- seconds: at most this long open; after it closes
local moneyRec, moneyAt, moneyUntil = nil, nil, 0
ns.On("UNIT_SPELLCAST_SUCCEEDED", function(unit, _, spell)
  if unit == "player" and NOT_DROPS[ns.Plain(spell)] then notDropsAt = GetTime() end
end)
ns.On("LOOT_CLOSED", function()
  if moneyRec then moneyUntil = math.min(moneyUntil, GetTime() + MONEY_GRACE) end
end)
ns.On("PLAYER_MONEY", function()
  if not moneyRec then return end
  local money = ns.Plain(GetMoney())
  if GetTime() > moneyUntil or not ns.FeatureOn("recordLoot") then
    moneyRec = nil
  elseif type(money) == "number" then
    if money > moneyAt then moneyRec.m = (moneyRec.m or 0) + (money - moneyAt) end
    moneyAt = money
  end
end)
ns.On("LOOT_OPENED", function()
  if not ns.db or not ns.FeatureOn("recordLoot") or not GetNumLootItems or not GetLootSourceInfo then return end
  if GetTime() - notDropsAt < 3 then return end
  local corpses = {}
  for slot = 1, (ns.Plain(GetNumLootItems()) or 0) do
    local link = GetLootSlotLink and ns.Plain(GetLootSlotLink(slot))
    local item = type(link) == "string" and tonumber(link:match("item:(%d+)")) or nil  -- nil: money
    local src = { pcall(GetLootSourceInfo, slot) }  -- guid, count, guid, count... (one per corpse)
    for k = 2, #src, 2 do
      local guid = src[1] and ns.Plain(src[k])
      local npc = ns.NpcOf(guid)
      if npc and not lootedCorpses[guid] then
        corpses[guid] = corpses[guid] or { npc = npc, i = {} }
        if item then corpses[guid].i[item] = true end
      end
    end
  end
  ns.db.loot = ns.db.loot or {}
  local first = next(corpses)
  local single = first ~= nil and next(corpses, first) == nil  -- one corpse: its money can be counted
  moneyRec = nil
  for guid, corpse in pairs(corpses) do
    lootedCorpses[guid], nLooted = true, nLooted + 1  -- the same corpse opened again counts once
    if nLooted > 500 then lootedCorpses, nLooted = { [guid] = true }, 1 end
    local rec = ns.db.loot[corpse.npc]
    if not rec and not nCreatures then
      nCreatures = 0
      for _ in pairs(ns.db.loot) do nCreatures = nCreatures + 1 end
    end
    if not rec and nCreatures < 3000 then  -- (at most 3000 kinds of creature)
      rec, nCreatures = { k = 0, i = {} }, nCreatures + 1
      ns.db.loot[corpse.npc] = rec
    end
    if rec then
      rec.k = rec.k + 1
      local money = ns.Plain(GetMoney and GetMoney())
      if single and type(money) == "number" then
        rec.mk, rec.m = (rec.mk or 0) + 1, rec.m or 0
        moneyRec, moneyAt, moneyUntil = rec, money, GetTime() + MONEY_WAIT
      end
      local kinds = 0
      for _ in pairs(rec.i) do kinds = kinds + 1 end
      for item in pairs(corpse.i) do
        if rec.i[item] or kinds < 80 then
          if not rec.i[item] then kinds = kinds + 1 end
          rec.i[item] = (rec.i[item] or 0) + 1
        end
      end
    end
  end
end)

ns.AddTab("gathering", "Gathering", build, refresh, 2)
ns.On("WGF_ZONE", ns.RefreshOpen)
ns.On("WGF_SKILLS", ns.RefreshOpen)

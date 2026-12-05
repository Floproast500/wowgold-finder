-- WoW Gold Finder: the Enemies tab, an encyclopedia of every hostile creature in WoW: Forever.
-- Search and filter; sorted easiest first (then by gold or XP an hour at your level). Click one
-- for its model (drag to turn it, wheel to zoom), drops, moves and where it lives; track it (a pin
-- and a line to its nearest spawn) or farm it as a quest.
local ADDON, ns = ...
if not CreateFrame then return end

local MAX_ROWS = 80

local function settings() return ns.db.settings end

-- the level the numbers are for: yours, or the one typed in "At level"
local function levelNow()
  local typed = tonumber(settings().mobLevel or "")
  if typed and typed >= 1 and typed <= 80 then return math.floor(typed) end
  return ns.Plain(UnitLevel("player")) or 1
end
ns.MobLevelNow = levelNow

local function filterNow(level)
  local s = settings()
  local f = { q = s.mobQuery, rank = s.mobRank or "all", type = s.mobType, drops = s.mobDrops }
  local show = s.mobShow or "near"
  if show == "near" then f.lo, f.hi = level - 5, level + 5
  elseif show == "zone" then
    local map = ns.Where()
    f.map = map or -1
  end
  -- levels typed in "Levels" win over "near my level"
  local lo, hi = tonumber(s.mobLo or ""), tonumber(s.mobHi or "")
  if lo or hi then f.lo, f.hi = lo or 1, hi or 80 end
  return f
end

local function sortRows(rows)
  local s = settings()
  local by = s.mobSort or "ease"
  if by == "easexp" then table.sort(rows, ns.MobSorter("ease", "xp"))
  else table.sort(rows, ns.MobSorter(by, "gold")) end
  return rows
end

local function mobTip(r, level)
  local m = r.m
  local lines = { string.format("%s%s  (level %s %s)", m.name, m.sub and (" <" .. m.sub .. ">") or "", ns.MobLevelText(m),
    (ns.RANK_NAME[m.rank] or "Normal"):lower()) }
  lines[#lines + 1] = string.format("%s%s%s", m.type or "", m.zone and (", " .. m.zone) or "", m.dungeon and (" (" .. m.dungeon .. ")") or "")
  lines[#lines + 1] = string.format("|cff%s%s|r for you: a kill takes about %.0f s (%.0f s fighting).", ns.EASE_COLOR[r.easeLabel] or "ffffff",
    r.easeLabel, r.perKill, r.fight)
  lines[#lines + 1] = string.format("|cff40ff40%s an hour|r (%.0f kills, %s a kill)%s", ns.Money(r.gold), r.kills, ns.Money(m.value),
    r.limit == "respawns" and "  |cffff9933limited by respawns|r" or "")
  if r.xp > 0 then
    lines[#lines + 1] = string.format("|cff9fd0ff%d XP a kill, %d an hour|r%s", r.xp, r.xpH,
      ns.Rested() > 0 and string.format(" (%d while rested)", r.xpRested) or "")
  else
    lines[#lines + 1] = "|cffaaaaaaNo XP at your level.|r"
  end
  local drops = ns.MobDrops(m)
  for i = 1, math.min(5, #drops) do
    local d = drops[i]
    lines[#lines + 1] = string.format("  %s: %.1f%%, %s each", ns.ItemName(d.item), d.chance * 100, ns.Money(d.unit))
  end
  ns.TipFooter(lines, { click = "details, model and moves", shift = "track it (map pin and a line)" })
  return lines
end

-------------------------------------------------------------------------------
-- the detail view
-------------------------------------------------------------------------------
local SRC = { rec = "recorded", few = "few kills", db = "classic data" }

local function showDetail(page, npc)
  local m = ns.Mob(npc)
  if not m then return end
  page.current = npc
  local f = page.detailFrame
  f:Show()
  page.listView:Hide()
  page.hint:SetHint("Drag to turn the model, wheel to zoom.", { "Click a drop for its details and price chart." })
  local level = levelNow()
  local r = ns.MobRow(m, level, ns.Rested())
  f.header:SetTitle(string.format("%s%s", m.name, m.sub and ("  |cffaaaaaa<" .. m.sub .. ">|r") or ""))
  local map, spots = ns.MobSpots(m)
  local lines = {}
  lines[#lines + 1] = string.format("Level %s %s%s%s.  %s", ns.MobLevelText(m), (ns.RANK_NAME[m.rank] or "Normal"):lower(),
    m.type and (" " .. m.type:lower()) or "", m.family and (" (" .. m.family .. ")") or "", m.dungeon and ("In " .. m.dungeon .. ".") or "")
  local zones = {}
  for i, z in ipairs(ns.MobZones(m)) do if i <= 5 then zones[#zones + 1] = string.format("%s (%d)", z[2], z[3]) end end
  lines[#lines + 1] = string.format("Lives in %s.%s%s", #zones > 0 and table.concat(zones, ", ") or ((m.zone or "?") .. string.format(" (%d)", m.spawns or #spots)),
    m.respawn and string.format(" Respawns in about %d min.", math.floor(m.respawn / 60 + 0.5)) or "",
    m.reaction == "neutral" and " Neutral: it won't attack first."
      or ((m.reaction == "Alliance" or m.reaction == "Horde") and (" Fights for the " .. m.reaction .. ".") or ""))
  if m.note then lines[#lines + 1] = ns.Tone("info", "Note: " .. m.note) end
  lines[#lines + 1] = string.format("For you (level %d): |cff%s%s|r. A kill takes about %.0f s (%.0f s fighting%s).", level,
    ns.EASE_COLOR[r.easeLabel] or "ffffff", r.easeLabel, r.perKill, r.fight, ns.Combat and ns.Combat() and ", from your fights" or "")
  lines[#lines + 1] = string.format("|cff40ff40%s an hour|r: %.0f kills x %s (%s money%s, %s items)%s.", ns.Money(r.gold), r.kills,
    ns.Money(m.value), ns.Money(m.money),
    m.moneyEst and " (estimate for its level)" or (m.coin and string.format(" (%s-%s)", ns.Money(m.coin[1]), ns.Money(m.coin[2])) or ""),
    ns.Money(m.items), r.limit == "respawns" and ", |cffff9933limited by respawns|r" or "")
  if (m.kills or 0) > 0 or (m.world or 0) > 0 then
    lines[#lines + 1] = string.format("|cffaaaaaa%d kills recorded by players%s.|r", m.kills or 0,
      (m.world or 0) > 0 and string.format("; plus random world drops worth about %s a kill", ns.Money(m.world)) or "")
  end
  if r.xp > 0 then
    local ratio, kills = ns.XPRatio()
    lines[#lines + 1] = string.format("|cff9fd0ff%d XP a kill, %d an hour|r%s%s.", r.xp, r.xpH,
      ns.Rested() > 0 and string.format(", %d while your rested XP lasts", r.xpRested) or "",
      kills >= 10 and string.format(" (your kills give %.0f%% of the formula)", ratio * 100) or "")
  else
    lines[#lines + 1] = "|cffaaaaaaNo XP at your level.|r"
  end
  local moves = ns.MobMoves(m)
  if #moves > 0 then
    local names = {}
    for i = 1, math.min(8, #moves) do names[#names + 1] = moves[i][1] end
    lines[#lines + 1] = "Moves seen: " .. table.concat(names, ", ") .. "."
  else
    lines[#lines + 1] = ns.Tone("neutral", "Moves seen: none (noted when you fight it).")
  end
  f.body:SetText(table.concat(lines, "\n"))
  f:Layout(ns.PageWidth(page))
  local rows = {}
  for _, d in ipairs(ns.MobDrops(m)) do
    rows[#rows + 1] = {
      left = ns.ItemName(d.item),
      right = d.unit > 0 and (ns.Money(d.chance * d.unit * r.kills) .. "/h") or "-",
      badge = string.format("%s%%", d.chance >= 0.1 and string.format("%.0f", d.chance * 100) or string.format("%.1f", d.chance * 100)),
      sub = string.format("%s each%s  -  %s%s", d.unit > 0 and ns.Money(d.unit) or "no price", d.grey and " (vendor)" or "",
        SRC[d.src] or d.src or "", (d.of or 0) > 0 and string.format(" (%d of %d kills)", d.seen or 0, d.of) or ""),
      tip = d.item,
    }
  end
  f.drops:Set(rows, "No item drops recorded.")
  -- the model: the game draws creatures it has seen
  f.model.facing = 0
  pcall(f.model.ClearModel, f.model)
  pcall(f.model.SetCreature, f.model, npc)
  pcall(f.model.SetFacing, f.model, 0)
  f.farm:Update()
end

local function build(page)
  -- the list's controls live in their own frame, hidden while one creature is open (H4)
  local lv = CreateFrame("Frame", nil, page)
  lv:SetAllPoints()
  page.listView = lv
  local function toList() page.detailFrame:Hide() lv:Show() end
  -- row 1: which creatures (no caption), At level on the right
  page.show = ns.Choice(lv, nil, {
    { value = "near", label = "Near my level", tip = "Creatures from 5 levels below you to 5 above." },
    { value = "zone", label = "This zone", tip = "Every creature in the zone you're in." },
    { value = "all", label = "All", tip = "Every hostile creature (search to narrow it down)." },
  }, function() return settings().mobShow or "near" end,
     function(v) settings().mobShow = v toList() ns.RefreshOpen() end)
  local function smallBox(label, key, w, tip)
    local box = ns.SearchBox(lv, label, w, function(text) settings()[key] = text ~= "" and text or nil toList() ns.RefreshOpen() end)
    box:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_TOP")
      GameTooltip:SetText((label:gsub(":$", "")), 1, 0.82, 0)
      GameTooltip:AddLine(tip, 1, 1, 1, true)
      GameTooltip:Show()
    end)
    box:SetScript("OnLeave", function() GameTooltip:Hide() end)
    return box
  end
  page.asLevel = smallBox("At level:", "mobLevel", 28, "Work out ease, gold and XP for another level (empty: your own).")
  -- row 2: Find, Kind, Type, Has drops, Levels, Sort (they wrap when narrow)
  page.search = ns.SearchBox(lv, "Find:", 130, function(text)
    settings().mobQuery = text ~= "" and text or nil
    toList()
    ns.RefreshOpen()
  end)
  page.findLabel = page.search.label
  page.rank = ns.Cycle(lv, "Kind:", {
    { value = "all", label = "All" },
    { value = "normal", label = "Normal" },
    { value = "elite", label = "Elite" },
    { value = "rare", label = "Rare" },
    { value = "rareelite", label = "Rare elite" },
    { value = "boss", label = "Boss" },
  }, function() return settings().mobRank or "all" end,
     function(v) settings().mobRank = v toList() ns.RefreshOpen() end)
  page.type = ns.Cycle(lv, "", { { value = nil, label = "Any type" } }, function() return settings().mobType end,
    function(v) settings().mobType = v toList() ns.RefreshOpen() end, 110)
  page.type.tipTitle = "Creature type"
  page.drops = ns.ToggleButton(lv, "Has drops", function() return settings().mobDrops end,
    function(v) settings().mobDrops = v or nil ns.RefreshOpen() end, "Only creatures with recorded item drops.")
  page.lo = smallBox("Levels:", "mobLo", 28, "Lowest creature level to show (empty: any). Overrides \"Near my level\".")
  page.hi = smallBox("-", "mobHi", 28, "Highest creature level to show (empty: any).")
  page.hi.label:ClearAllPoints()
  page.hi.label:SetPoint("LEFT", page.lo, "RIGHT", 6, 0)
  page.hi:ClearAllPoints()
  page.hi:SetPoint("LEFT", page.hi.label, "RIGHT", 8, 0)
  page.sort = ns.Cycle(lv, "Sort:", {
    { value = "ease", label = "Easy, gold" },
    { value = "easexp", label = "Easy, XP" },
    { value = "gold", label = "Gold an hour" },
    { value = "xp", label = "XP an hour" },
    { value = "level", label = "Level" },
    { value = "value", label = "Gold a kill" },
    { value = "name", label = "Name" },
  }, function() return settings().mobSort or "ease" end,
     function(v) settings().mobSort = v ns.RefreshOpen() end)
  page.toolbar = ns.Toolbar(lv, 0)
  page.toolbar:Add(page.show)
  page.toolbar:Add(page.asLevel, { right = true })
  page.toolbar:Add(page.search, { newLine = true })
  page.toolbar:Add(page.rank)
  page.toolbar:Add(page.type)
  page.toolbar:Add(page.drops)
  page.toolbar:Add(page.lo, { width = function()
    return ns.StringWidth(page.lo.label) + 10 + page.lo:GetWidth() + 6 + ns.StringWidth(page.hi.label) + 8 + page.hi:GetWidth()
  end })
  page.toolbar:Add(page.sort)
  -- how many respawns other players take first (gold and XP an hour follow at once)
  page.competition = page.toolbar:Add(ns.TabSetting(lv, "enemies_competition"))
  page.detail = ns.Wrap(ns.Text(lv, "GameFontHighlightSmall"))
  page.list = ns.List(lv, 38)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.pager = ns.Pager(lv, page.list, "enemies", MAX_ROWS)
  function page:Layout(w)
    ns.Stack(self.listView, self.toolbar:Layout(w), { self.detail }, self.list)
    if self.detailFrame then self.detailFrame:Layout(w) end
  end

  -- one creature: the whole page, in the shared detail layout: the header (arrow back, its name,
  -- Farm it and Track), the model as its portrait, the facts beside it, then Drops
  local f = CreateFrame("Frame", nil, page)
  f:SetPoint("TOPLEFT", 0, 0)
  f:SetPoint("BOTTOMRIGHT", 0, 18)
  f:Hide()
  f.header = ns.DetailHeader(f, function() f:Hide() lv:Show() ns.RefreshOpen() end)
  f.back, f.title = f.header.back, f.header.title
  f.track = ns.IconButton(f, "track", { "Track in game", "A map pin and a line to its nearest spawn." },
    function() if page.current then ns.TrackCreature(page.current) end end, 24)
  local function farmQuest()
    local m = page.current and ns.Mob(page.current)
    if not m then return nil end
    local r = ns.MobRow(m, ns.Plain(UnitLevel("player")) or 1)
    return ns.MobQuest(m, r.gold)
  end
  f.farm = ns.ToggleButton(f, "Farm it", function()
    local q = farmQuest()
    return q and ns.db.quests[q.id] and true or false
  end, function(on)
    local q = farmQuest()
    if not q then return end
    if not on and ns.db.quests[q.id] then ns.Finish(q.id, true) elseif on and q.map and #q.waypoints > 0 then ns.Accept(q) end
    showDetail(page, page.current)
  end, "Farm it as a quest: its spawn spots go on your map and a line leads you there. Click again to stop.")
  f.header:SetActions({ f.track, f.farm })
  f.model = CreateFrame("PlayerModel", nil, f)
  f.portrait = ns.DetailPortrait(f, 190, 200, f.model)
  f.model:EnableMouse(true)
  if f.model.EnableMouseWheel then f.model:EnableMouseWheel(true) end
  f.model:SetScript("OnMouseDown", function(self) self.dragX = GetCursorPosition() end)
  f.model:SetScript("OnMouseUp", function(self) self.dragX = nil end)
  f.model:SetScript("OnUpdate", function(self)
    if not self.dragX then return end
    local x = GetCursorPosition()
    self.facing = (self.facing or 0) + (x - self.dragX) * 0.015
    self.dragX = x
    pcall(self.SetFacing, self, self.facing)
  end)
  f.model:SetScript("OnMouseWheel", function(self, delta)
    self.zoom = math.min(2.5, math.max(0.5, (self.zoom or 1) - delta * 0.1))
    pcall(self.SetCamDistanceScale, self, self.zoom)
  end)
  f.model:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
    GameTooltip:SetText("Model", 1, 0.82, 0)
    GameTooltip:AddLine("Drag to turn it, mouse wheel to zoom. The game shows creatures it has seen nearby.", 1, 1, 1, true)
    GameTooltip:Show()
  end)
  f.model:SetScript("OnLeave", function() GameTooltip:Hide() end)
  f.body = ns.DetailFacts(f)
  f.body:SetPoint("TOPLEFT", f.model, "TOPRIGHT", 12, 0)
  f.body:SetPoint("RIGHT", f, "RIGHT", -4, 0)
  f.dropsLabel = ns.DetailHeading(f, "Drops", function()
    return { "Drops", "Each drop's chance a kill (badge), and the gold an hour it makes at your kill speed (right).",
      "Recorded: from players' kills. Classic data: the game's loot tables.", "|cffaaaaaaAlt-click a drop: its price chart|r" }
  end)
  f.dropsHover = f.dropsLabel.hover
  f.drops = ns.List(f, 34)
  f.drops:SetPoint("TOPLEFT", f.dropsLabel, "BOTTOMLEFT", -4, -4)
  f.drops:SetPoint("BOTTOMRIGHT", -24, 0)
  function f:Layout(w)
    local top = self.header:Layout(w)
    self.model:ClearAllPoints()
    self.model:SetPoint("TOPLEFT", 4, top - 4)
    -- Drops under the model and the facts, whichever ends lower
    self.body:SetWidth(math.max(60, w - 4 - 190 - 12 - 4))
    local fh = self.body.GetStringHeight and self.body:GetStringHeight() or 0
    self.dropsLabel:ClearAllPoints()
    self.dropsLabel:SetPoint("TOPLEFT", 4, top - 4 - math.max(200, fh) - 10)
    self.dropsLabel:SetWidth(math.max(60, w - 8))
  end
  page.detailFrame = f
  page.hint = ns.Hint(page, "Click a creature for details. Shift-click: track it.", { "Tracking puts a map pin and a line to its nearest spawn." })
end

local function refresh(page)
  page.show:Update()
  page.rank:Update()
  page.sort:Update()
  if page.type.options and #page.type.options <= 1 and ns.Bestiary() then
    local opts = { { value = nil, label = "Any type" } }
    for _, t in ipairs(ns.MobTypes()) do opts[#opts + 1] = { value = t, label = t } end
    page.type:SetOptions(opts)
  end
  page.type:Update()
  page.drops:Update()
  page.competition:Update()
  page:Layout(ns.PageWidth(page))
  for _, b in ipairs({ { page.lo, "mobLo" }, { page.hi, "mobHi" }, { page.asLevel, "mobLevel" } }) do
    if not b[1]:HasFocus() then b[1]:SetText(settings()[b[2]] or "") end
  end
  if not page.search:HasFocus() then page.search:SetText(settings().mobQuery or "") end
  if page.detailFrame:IsShown() and page.current then showDetail(page, page.current) return end
  page.listView:Show()
  page.hint:SetHint("Click a creature for details. Shift-click: track it.", { "Tracking puts a map pin and a line to its nearest spawn." })
  if not ns.Bestiary() then
    page.detail:SetText("")
    page.pager:Slice(0)
    page.list:Set({}, { title = "No creature data from the app.", body = "Every enemy shows here." })
    return
  end
  local level = levelNow()
  local f = filterNow(level)
  local rows = sortRows(ns.MobRows(level, f))
  local s = settings()
  page.detail:SetText(string.format("%s creature%s at level %d%s.", ns.Thousands(#rows), #rows == 1 and "" or "s", level,
    ns.Rested() > 0 and string.format(", %d rested XP", ns.Rested()) or ""))
  local by = s.mobSort or "ease"
  -- back to page 1 when what's listed changes (filters, sort, search, level)
  local first, last = page.pager:Slice(#rows, table.concat({ s.mobShow or "near", s.mobQuery or "", s.mobRank or "all",
    s.mobType or "", tostring(s.mobDrops), s.mobLo or "", s.mobHi or "", by, level, tostring(f.map) }, "|"))
  local out = {}
  for i = first, last do
    local r = rows[i]
    local m = r.m
    local col = ns.ConColor and ns.ConColor(m.max or m.min, level) or { 1, 1, 1 }
    local tops = {}
    local drops = ns.MobDrops(m)
    for k = 1, math.min(2, #drops) do tops[#tops + 1] = string.format("%s %.0f%%", ns.ItemName(drops[k].item), drops[k].chance * 100) end
    local xpFirst = by == "xp" or by == "easexp"
    -- the name in its level colour (the level is in the hover); one tag: how easy, elite folded in
    local tag = m.rank ~= 0 and string.format("%s, %s", ns.RANK_NAME[m.rank] or "", r.easeLabel) or r.easeLabel
    out[#out + 1] = {
      left = string.format("|cff%02x%02x%02x%s|r", col[1] * 255, col[2] * 255, col[3] * 255, m.name),
      right = xpFirst and string.format("|cff9fd0ff%d XP/h|r", r.xpRested) or ("|cff40ff40" .. ns.Money(r.gold) .. "/h|r"),
      icon = "farm",
      badge = string.format("|cff%s%s|r", ns.EASE_COLOR[r.easeLabel] or "ffffff", tag),
      sub = string.format("level %s  -  %s  -  %.0f kills/h  -  %s a kill  -  %s%s", ns.MobLevelText(m), m.zone or "?", r.kills, ns.Money(m.value),
        r.xp > 0 and (r.xp .. " XP") or "no XP", #tops > 0 and ("  -  " .. table.concat(tops, ", ")) or ""),
      tip = mobTip(r, level), opens = true,
      onClick = function()
        if IsShiftKeyDown() then ns.TrackCreature(m.npc) else showDetail(page, m.npc) end
      end,
    }
  end
  -- empty: the filters that left everything out, and one click to clear them
  local named = {}
  if s.mobQuery and s.mobQuery ~= "" then named[#named + 1] = "\"" .. s.mobQuery .. "\"" end
  if (s.mobRank or "all") ~= "all" then named[#named + 1] = (s.mobRank:gsub("^%l", string.upper)) end
  if s.mobType then named[#named + 1] = s.mobType end
  if s.mobDrops then named[#named + 1] = "has drops" end
  if s.mobLo or s.mobHi then named[#named + 1] = string.format("levels %s-%s", s.mobLo or "1", s.mobHi or "80") end
  local empty
  if #named > 0 then
    empty = { tone = "neutral", title = "None match: " .. table.concat(named, ", ") .. ".",
              fix = { "Clear filters", function()
                s.mobQuery, s.mobRank, s.mobType, s.mobDrops, s.mobLo, s.mobHi = "", "all", nil, nil, nil, nil
              end } }
  elseif (s.mobShow or "near") == "zone" then
    empty = { tone = "neutral", title = "No hostile creatures known in this zone.",
              fix = { "Show all", function() s.mobShow = "all" end } }
  else
    empty = { tone = "neutral", title = "No creatures near your level.",
              fix = { "Show all", function() s.mobShow = "all" end } }
  end
  page.list:Set(out, empty)
end

-- open the encyclopedia on one creature (from the app's Track button, a tooltip, /wgf enemies <name>)
function ns.ShowCreature(npc)
  ns.ShowTab("bestiary")
  local page = ns.main.pages.bestiary
  if page and npc then showDetail(page, npc) end
end

ns.AddTab("bestiary", "Enemies", build, refresh, 2.3)

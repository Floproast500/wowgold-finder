-- WoW Gold Finder: the Enemies tab, an encyclopedia of every hostile creature in WoW: Forever.
-- Search and filter; sorted easiest first (then by gold or XP an hour at your level). Click one
-- for its model (drag to turn it, wheel to zoom), drops, moves and where it lives; track it (a pin
-- and a line to its nearest spawn) or farm it as a quest.
local ADDON, ns = ...
if not CreateFrame then return end

local MAX_ROWS = 80

local function settings() return ns.db.settings end

-- the level the numbers are for: yours, or the one typed in "As level"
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
  lines[#lines + 1] = "|cffaaaaaaClick: details, model and moves. Shift-click: track it.|r"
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
  page.list:Hide()
  local level = levelNow()
  local r = ns.MobRow(m, level, ns.Rested())
  f.title:SetText(string.format("%s%s", m.name, m.sub and ("  |cffaaaaaa<" .. m.sub .. ">|r") or ""))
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
  if m.note then lines[#lines + 1] = "|cffffd700Note: " .. m.note .. "|r" end
  lines[#lines + 1] = string.format("For you (level %d): |cff%s%s|r. A kill takes about %.0f s (%.0f s fighting%s).", level,
    ns.EASE_COLOR[r.easeLabel] or "ffffff", r.easeLabel, r.perKill, r.fight, ns.Combat and ns.Combat() and ", from your fights" or "")
  lines[#lines + 1] = string.format("|cff40ff40%s an hour|r: %.0f kills x %s (%s money%s, %s items)%s.", ns.Money(r.gold), r.kills,
    ns.Money(m.value), ns.Money(m.money),
    m.moneyEst and " (estimate for its level)" or (m.coin and string.format(" (%s-%s)", ns.Money(m.coin[1]), ns.Money(m.coin[2])) or ""),
    ns.Money(m.items), r.limit == "respawns" and ", |cffff9933limited by respawns|r" or "")
  if (m.kills or 0) > 0 or (m.world or 0) > 0 then
    lines[#lines + 1] = string.format("|cffaaaaaa%d kills recorded by players%s.|r", m.kills or 0,
      (m.world or 0) > 0 and string.format("; plus random green+ world drops worth about %s a kill", ns.Money(m.world)) or "")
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
    lines[#lines + 1] = "|cffaaaaaaMoves: none seen yet (the addon notes them when you fight it).|r"
  end
  f.body:SetText(table.concat(lines, "\n"))
  local rows = {}
  for _, d in ipairs(ns.MobDrops(m)) do
    rows[#rows + 1] = {
      left = ns.ItemName(d.item),
      right = d.unit > 0 and (ns.Money(d.chance * d.unit * r.kills) .. "/h") or "-",
      badge = string.format("%s%%", d.chance >= 0.1 and string.format("%.0f", d.chance * 100) or string.format("%.1f", d.chance * 100)),
      sub = string.format("%s each%s  -  %s%s", d.unit > 0 and ns.Money(d.unit) or "no price", d.grey and " (vendor)" or "",
        SRC[d.src] or d.src or "", (d.of or 0) > 0 and string.format(" (%d of %d kills)", d.seen or 0, d.of) or ""),
      tip = d.item,
      onClick = function() if IsAltKeyDown() and ns.OpenChart then ns.OpenChart(tostring(d.item)) end end,
    }
  end
  f.drops:Set(rows, "No item drops recorded.")
  -- the model: the game draws creatures it has seen
  f.model.facing = 0
  pcall(f.model.ClearModel, f.model)
  pcall(f.model.SetCreature, f.model, npc)
  pcall(f.model.SetFacing, f.model, 0)
  f.farm:SetText(ns.db.quests[ns.MobQuest(m, r.gold).id] and "Farming it" or "Farm it")
end

local function build(page)
  page.findLabel = ns.Text(page, "GameFontNormal")
  page.findLabel:SetPoint("TOPLEFT", 2, -6)
  page.findLabel:SetText("Find:")
  page.search = CreateFrame("EditBox", nil, page, "InputBoxTemplate")
  page.search:SetSize(150, 20)
  page.search:SetPoint("LEFT", page.findLabel, "RIGHT", 10, 0)
  page.search:SetAutoFocus(false)
  page.search:SetScript("OnTextChanged", function(self, user)
    if user then
      settings().mobQuery = self:GetText()
      page.detailFrame:Hide()
      page.list:Show()
      ns.RefreshOpen()
    end
  end)
  page.search:SetScript("OnEscapePressed", function(self) self:SetText("") settings().mobQuery = nil self:ClearFocus() ns.RefreshOpen() end)
  page.search:SetScript("OnEnterPressed", function(self) self:ClearFocus() end)
  page.show = ns.Choice(page, "", {
    { value = "near", label = "Near my level", tip = "Creatures from 5 levels below you to 5 above." },
    { value = "zone", label = "This zone", tip = "Every creature in the zone you're in." },
    { value = "all", label = "All", tip = "Every hostile creature (search to narrow it down)." },
  }, function() return settings().mobShow or "near" end,
     function(v) settings().mobShow = v page.detailFrame:Hide() page.list:Show() ns.RefreshOpen() end, 96)
  page.show:SetPoint("LEFT", page.search, "RIGHT", 10, 0)
  page.rank = ns.Choice(page, "Kind:", {
    { value = "all", label = "All" },
    { value = "normal", label = "Normal" },
    { value = "elite", label = "Elite", tip = "Elites and bosses: hit harder, about three times the health, double XP." },
    { value = "rare", label = "Rare", tip = "Rare spawns (and rare elites): hours between respawns." },
    { value = "rareelite", label = "Rare elite", tip = "Rare elites only." },
    { value = "boss", label = "Boss" },
  }, function() return settings().mobRank or "all" end,
     function(v) settings().mobRank = v page.detailFrame:Hide() page.list:Show() ns.RefreshOpen() end, 64)
  page.rank:SetPoint("TOPLEFT", 2, -30)
  page.sort = ns.Choice(page, "Sort:", {
    { value = "ease", label = "Easy, gold", tip = "Easiest first; among the same ease, the most gold an hour." },
    { value = "easexp", label = "Easy, XP", tip = "Easiest first; among the same ease, the most XP an hour." },
    { value = "gold", label = "Gold/h", tip = "Most gold an hour first." },
    { value = "xp", label = "XP/h", tip = "Most XP an hour first (counting your rested XP)." },
    { value = "level", label = "Level" },
    { value = "value", label = "Per kill", tip = "Most gold a kill first (money and drops)." },
    { value = "name", label = "Name" },
  }, function() return settings().mobSort or "ease" end,
     function(v) settings().mobSort = v ns.RefreshOpen() end, 60)
  page.sort:SetPoint("TOPLEFT", 2, -54)
  -- the creature type, "has drops", your own level range and "as level"
  page.type = ns.Cycle(page, "", { { value = nil, label = "Any type" } }, function() return settings().mobType end,
    function(v) settings().mobType = v page.detailFrame:Hide() page.list:Show() ns.RefreshOpen() end, 100)
  page.type:SetPoint("TOPRIGHT", -84, -30)
  page.drops = ns.Button(page, "Has drops", 80, function() settings().mobDrops = not settings().mobDrops or nil ns.RefreshOpen() end)
  page.drops:SetPoint("TOPRIGHT", -2, -30)
  local function smallBox(label, key, w, tip)
    local box = ns.SearchBox(page, label, w, function(text) settings()[key] = text ~= "" and text or nil page.detailFrame:Hide() page.list:Show() ns.RefreshOpen() end)
    box:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_TOP")
      GameTooltip:SetText(label, 1, 0.82, 0)
      GameTooltip:AddLine(tip, 1, 1, 1, true)
      GameTooltip:Show()
    end)
    box:SetScript("OnLeave", function() GameTooltip:Hide() end)
    return box
  end
  page.lo = smallBox("Levels:", "mobLo", 28, "Lowest creature level to show (empty: any). Overrides \"Near my level\".")
  page.hi = smallBox("-", "mobHi", 28, "Highest creature level to show (empty: any).")
  page.hi.label:ClearAllPoints()
  page.hi.label:SetPoint("LEFT", page.lo, "RIGHT", 6, 0)
  page.hi:ClearAllPoints()
  page.hi:SetPoint("LEFT", page.hi.label, "RIGHT", 8, 0)
  page.lo.label:SetPoint("TOPRIGHT", page, "TOPRIGHT", -100, -58)
  page.asLevel = smallBox("As level", "mobLevel", 28, "Work out ease, gold and XP for another level (empty: your own).")
  page.asLevel.label:SetPoint("TOPRIGHT", page, "TOPRIGHT", -2 - 36, -6)
  page.detail = ns.OneLine(ns.Text(page, "GameFontHighlightSmall"))
  page.detail:SetPoint("TOPLEFT", 2, -80)
  page.detail:SetPoint("TOPRIGHT", -2, -80)
  page.list = ns.List(page, 38)
  page.list:SetPoint("TOPLEFT", 0, -96)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  -- in a narrow window the type, "has drops", the level range and "as level" get a line of their own
  -- instead of running into the choices on the left
  function page:Layout(w)
    local function sw(fs) return fs:GetStringWidth() or 0 end
    local row1 = 2 + sw(self.findLabel) + 10 + self.search:GetWidth() + 10 + self.show:GetWidth() + 8 <= w - 38 - sw(self.asLevel.label)
    local row2 = 2 + self.rank:GetWidth() + 8 <= w - 84 - self.type:GetWidth()
    local row3 = 2 + self.sort:GetWidth() + 8 <= w - 100 - sw(self.lo.label)
    local narrow = not (row1 and row2 and row3)
    for _, r in ipairs({ self.type, self.drops, self.lo.label, self.asLevel.label, self.detail, self.list }) do r:ClearAllPoints() end
    if narrow then
      self.type:SetPoint("TOPLEFT", 2, -80)
      self.drops:SetPoint("LEFT", self.type, "RIGHT", 6, 0)
      self.lo.label:SetPoint("LEFT", self.drops, "RIGHT", 16, 0)
      self.asLevel.label:SetPoint("LEFT", self.hi, "RIGHT", 16, 0)
    else
      self.type:SetPoint("TOPRIGHT", -84, -30)
      self.drops:SetPoint("TOPRIGHT", -2, -30)
      self.lo.label:SetPoint("TOPRIGHT", self, "TOPRIGHT", -100, -58)
      self.asLevel.label:SetPoint("TOPRIGHT", self, "TOPRIGHT", -2 - 36, -6)
    end
    local top = narrow and -26 or 0
    self.detail:SetPoint("TOPLEFT", 2, -80 + top)
    self.detail:SetPoint("TOPRIGHT", -2, -80 + top)
    self.list:SetPoint("TOPLEFT", 0, -96 + top)
    self.list:SetPoint("BOTTOMRIGHT", -24, 18)
  end

  -- one creature
  local f = CreateFrame("Frame", nil, page)
  f:SetPoint("TOPLEFT", 0, -28)
  f:SetPoint("BOTTOMRIGHT", 0, 18)
  f:Hide()
  f.title = ns.OneLine(ns.Text(f, "GameFontNormalLarge"))
  f.title:SetPoint("TOPLEFT", 4, -4)
  f.title:SetPoint("TOPRIGHT", -250, -4)
  f.back = ns.Button(f, "Back", 60, function() f:Hide() page.list:Show() ns.RefreshOpen() end)
  f.back:SetPoint("TOPRIGHT", -2, 0)
  f.farm = ns.Button(f, "Farm it", 84, function()
    local m = page.current and ns.Mob(page.current)
    if not m then return end
    local r = ns.MobRow(m, ns.Plain(UnitLevel("player")) or 1)
    local q = ns.MobQuest(m, r.gold)
    if ns.db.quests[q.id] then ns.Finish(q.id, true) elseif q.map and #q.waypoints > 0 then ns.Accept(q) end
    showDetail(page, page.current)
  end)
  f.farm:SetPoint("RIGHT", f.back, "LEFT", -4, 0)
  f.track = ns.Button(f, "Track", 70, function() if page.current then ns.TrackCreature(page.current) end end)
  f.track:SetPoint("RIGHT", f.farm, "LEFT", -4, 0)
  f.model = CreateFrame("PlayerModel", nil, f)
  f.model:SetSize(190, 200)
  f.model:SetPoint("TOPLEFT", 4, -28)
  f.model.bg = f.model:CreateTexture(nil, "BACKGROUND")
  f.model.bg:SetAllPoints()
  f.model.bg:SetColorTexture(1, 1, 1, 0.04)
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
  f.body = ns.Text(f, "GameFontHighlight")
  f.body:SetPoint("TOPLEFT", f.model, "TOPRIGHT", 10, 0)
  f.body:SetPoint("TOPRIGHT", -4, -28)
  f.body:SetSpacing(3)
  f.dropsLabel = ns.Text(f, "GameFontNormal")
  f.dropsLabel:SetPoint("TOPLEFT", f.model, "BOTTOMLEFT", 0, -8)
  f.dropsLabel:SetText("Drops (chance a kill, gold an hour at your kill speed)")
  f.drops = ns.List(f, 34)
  f.drops:SetPoint("TOPLEFT", f.dropsLabel, "BOTTOMLEFT", -4, -4)
  f.drops:SetPoint("BOTTOMRIGHT", -24, 0)
  page.detailFrame = f
  page.hint = ns.Hint(page, "Click a creature for its details. Shift-click: track it (map pin and a line to its nearest spawn).")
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
  page.drops:SetText(settings().mobDrops and "Drops: yes" or "Has drops")
  for _, b in ipairs({ { page.lo, "mobLo" }, { page.hi, "mobHi" }, { page.asLevel, "mobLevel" } }) do
    if not b[1]:HasFocus() then b[1]:SetText(settings()[b[2]] or "") end
  end
  if not page.search:HasFocus() then page.search:SetText(settings().mobQuery or "") end
  if page.detailFrame:IsShown() and page.current then showDetail(page, page.current) return end
  if not ns.Bestiary() then
    page.detail:SetText("No creature data from the app yet: in the app, Setup -> In-game addon -> Update, then type /reload.")
    page.list:Set({}, "Once the app has sent its encyclopedia (a new file: restart WoW once after updating the addon), every enemy appears here.")
    return
  end
  local level = levelNow()
  local rows = sortRows(ns.MobRows(level, filterNow(level)))
  page.detail:SetText(string.format("%d creature%s%s at level %d%s.", #rows, #rows == 1 and "" or "s",
    #rows > MAX_ROWS and string.format(" (first %d)", MAX_ROWS) or "", level,
    ns.Rested() > 0 and string.format(", %d rested XP", ns.Rested()) or ""))
  local by = settings().mobSort or "ease"
  local out = {}
  for i = 1, math.min(MAX_ROWS, #rows) do
    local r = rows[i]
    local m = r.m
    local col = ns.ConColor and ns.ConColor(m.max or m.min, level) or { 1, 1, 1 }
    local tops = {}
    local drops = ns.MobDrops(m)
    for k = 1, math.min(2, #drops) do tops[#tops + 1] = string.format("%s %.0f%%", ns.ItemName(drops[k].item), drops[k].chance * 100) end
    local xpFirst = by == "xp" or by == "easexp"
    out[#out + 1] = {
      left = string.format("|cff%02x%02x%02x[%s]|r %s%s", col[1] * 255, col[2] * 255, col[3] * 255, ns.MobLevelText(m), m.name,
        m.rank ~= 0 and (" |cffffd700(" .. (ns.RANK_NAME[m.rank] or "") .. ")|r") or ""),
      right = xpFirst and string.format("|cff9fd0ff%d XP/h|r", r.xpRested) or ("|cff40ff40" .. ns.Money(r.gold) .. "/h|r"),
      badge = string.format("|cff%s%s|r", ns.EASE_COLOR[r.easeLabel] or "ffffff", r.easeLabel),
      sub = string.format("%s  -  %.0f kills/h  -  %s a kill  -  %s%s", m.zone or "?", r.kills, ns.Money(m.value),
        r.xp > 0 and (r.xp .. " XP") or "no XP", #tops > 0 and ("  -  " .. table.concat(tops, ", ")) or ""),
      tip = mobTip(r, level),
      onClick = function()
        if IsShiftKeyDown() then ns.TrackCreature(m.npc) else showDetail(page, m.npc) end
      end,
    }
  end
  page.list:Set(out, (settings().mobShow or "near") == "zone" and "No hostile creatures known in this zone."
    or "No creatures match. Try \"All\" or another search.")
end

-- open the encyclopedia on one creature (from the app's Track button, a tooltip, /wgf enemies <name>)
function ns.ShowCreature(npc)
  ns.ShowTab("bestiary")
  local page = ns.main.pages.bestiary
  if page and npc then showDetail(page, npc) end
end

ns.AddTab("bestiary", "Enemies", build, refresh, 2.3)

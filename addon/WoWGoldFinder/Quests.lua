-- WoW Gold Finder: gold-making quests. The quest board picks the best tasks for the gold in
-- your bags, the skills of whoever is with you and where you are; accepted quests show in a
-- small tracker with live progress and waypoints along gathering routes.
local ADDON, ns = ...
if not CreateFrame then return end

local tracker
local wp = {} -- current waypoint per quest

-------------------------------------------------------------------------------
-- accepting, finishing, abandoning
-------------------------------------------------------------------------------
local function snapshotCounts(task)
  local counts = {}
  for _, st in ipairs(task.steps or {}) do
    if st.item then counts[st.item] = ns.Count(st.item) end
    for _, item in ipairs(st.items or {}) do counts[item] = ns.Count(item) end
  end
  return counts
end

local function nearestWaypoint(task)
  local list = task.waypoints or {}
  if #list == 0 or not task.map then return 1 end
  local _, _, x, y = ns.Where()
  local map = C_Map.GetBestMapForUnit("player")
  if map ~= task.map or not x then return 1 end
  local best, bestD = 1, math.huge
  for i, w in ipairs(list) do
    local dx, dy = w[1] / 1000 - x, w[2] / 1000 - y
    local dist = dx * dx + dy * dy
    if dist < bestD then best, bestD = i, dist end
  end
  return best
end

local function setWaypoint(task, i)
  local w = task.waypoints and task.waypoints[i]
  if not w or not task.map then return end
  if TomTom and TomTom.AddWaypoint then
    pcall(TomTom.AddWaypoint, TomTom, task.map, w[1] / 1000, w[2] / 1000, { title = task.title .. " (" .. i .. ")" })
  elseif C_Map and C_Map.SetUserWaypoint and UiMapPoint then
    local ok = pcall(C_Map.SetUserWaypoint, UiMapPoint.CreateFromCoordinates(task.map, w[1] / 1000, w[2] / 1000))
    if ok and C_SuperTrack and C_SuperTrack.SetSuperTrackedUserWaypoint then
      pcall(C_SuperTrack.SetSuperTrackedUserWaypoint, true)
    end
  end
end

function ns.Accept(task)
  if not ns.db then return end
  if ns.db.quests[task.id] then ns.Print("Already on that quest.") return end
  local q = { task = task, accepted = time(), money0 = GetMoney(), counts0 = snapshotCounts(task), done = {} }
  ns.db.quests[task.id] = q
  if task.waypoints and #task.waypoints > 0 then
    wp[task.id] = nearestWaypoint(task)
    setWaypoint(task, wp[task.id])
  end
  ns.Print("Quest accepted: " .. (task.title or "?"))
  ns.UpdateTracker()
  ns.RefreshOpen()
end

function ns.Finish(id, abandoned)
  local q = ns.db.quests[id]
  if not q then return end
  local minutes = (time() - q.accepted) / 60
  if not abandoned then
    local gathered = ns.GatheredValue(q, ns.Count)
    table.insert(ns.db.results, {
      task = q.task.id, kind = q.task.kind, title = q.task.title, est = q.task.profit or 0,
      money = GetMoney() - (q.money0 or GetMoney()), gathered = math.floor(gathered),
      actual = math.floor(gathered + math.max(0, GetMoney() - (q.money0 or GetMoney()))),
      minutes = math.floor(minutes + 0.5), started = q.accepted, finished = time(),
    })
    while #ns.db.results > 200 do table.remove(ns.db.results, 1) end
    ns.Print(string.format("Quest complete: %s (%s, %s%s)", q.task.title or "?", ns.Minutes(minutes),
      q.task.kind == "gather" and "gathered " or "gold change ", ns.Money(q.task.kind == "gather" and gathered or (GetMoney() - q.money0))))
    if PlaySound and SOUNDKIT then pcall(PlaySound, SOUNDKIT.IG_QUEST_LIST_COMPLETE) end
  end
  ns.db.quests[id] = nil
  wp[id] = nil
  ns.UpdateTracker()
  ns.RefreshOpen()
end

-------------------------------------------------------------------------------
-- the tracker
-------------------------------------------------------------------------------
local STEP_VERB = { buy = "Buy", post = "Post", craft = "Craft", vendor = "Vendor", disenchant = "Disenchant", gather = "Gather" }

local function stepLine(q, i)
  local st = q.task.steps[i]
  local p, prog = ns.StepProgress(q, i, ns.Count)
  local what
  if st["do"] == "buy" then
    what = string.format("Buy %d %s at <= %s", st.qty or 0, ns.ItemName(st.item), ns.Money(st.max))
  elseif st["do"] == "post" then
    what = string.format("Post %d %s at %s", st.qty or 0, ns.ItemName(st.item), ns.Money(st.price))
  elseif st["do"] == "craft" then
    what = string.format("Craft %d %s", st.qty or 0, st.recipe or ns.ItemName(st.item))
  elseif st["do"] == "gather" then
    what = string.format("Gather in %s", st.zone or q.task.zone or "the zone")
  else
    what = (STEP_VERB[st["do"]] or st["do"]) .. " " .. (st.item and ns.ItemName(st.item) or "")
  end
  local color = p >= 1 and "|cff40ff40" or "|cffffffff"
  return color .. "- " .. what .. (prog and p < 1 and ("  |cffaaaaaa" .. prog .. "|r") or "") .. "|r", p
end

function ns.UpdateTracker()
  if not ns.db then return end
  if not tracker then
    tracker = ns.Panel("WoWGoldFinderTracker", UIParent, 300, 60, nil)
    tracker:SetPoint("RIGHT", UIParent, "RIGHT", -60, 120)
    tracker:SetBackdropColor(0, 0, 0, 0.45)
    ns.Movable(tracker, "tracker")
    tracker.lines = {}
  end
  local n, y = 0, -8
  local any = false
  for id, q in pairs(ns.db.quests) do
    any = true
    n = n + 1
    local head = tracker.lines[n]
    if not head then
      head = CreateFrame("Button", nil, tracker)
      head:SetHeight(16)
      head.text = head:CreateFontString(nil, "OVERLAY", "GameFontNormal")
      head.text:SetAllPoints()
      head.text:SetJustifyH("LEFT")
      head:RegisterForClicks("LeftButtonUp", "RightButtonUp")
      tracker.lines[n] = head
    end
    head:ClearAllPoints()
    head:SetPoint("TOPLEFT", 10, y)
    head:SetPoint("TOPRIGHT", -10, y)
    head.text:SetText(q.task.title or "?")
    head:SetScript("OnClick", function(_, button)
      if button == "RightButton" then ns.Finish(id, true) ns.Print("Quest abandoned.") else ns.Toggle("quests") end
    end)
    head:Show()
    y = y - 16
    for i = 1, #q.task.steps do
      n = n + 1
      local l = tracker.lines[n]
      if not l then
        l = CreateFrame("Button", nil, tracker)
        l:SetHeight(14)
        l.text = l:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
        l.text:SetAllPoints()
        l.text:SetJustifyH("LEFT")
        tracker.lines[n] = l
      end
      local text, p = stepLine(q, i)
      l:ClearAllPoints()
      l:SetPoint("TOPLEFT", 16, y)
      l:SetPoint("TOPRIGHT", -10, y)
      l.text:SetText(text)
      -- click a step you've done by hand (posted, crafted, vendored) to tick it off
      l:SetScript("OnClick", function()
        q.done[i] = not q.done[i] or nil
        ns.UpdateTracker()
      end)
      l:Show()
      y = y - 14
      if p >= 1 and i == #q.task.steps and ns.QuestDone(q, ns.Count) then
        C_Timer.After(0.5, function() if ns.db.quests[id] then ns.Finish(id) end end)
      end
    end
    if q.task.waypoints and #q.task.waypoints > 0 then
      n = n + 1
      local l = tracker.lines[n]
      if not l then
        l = CreateFrame("Button", nil, tracker)
        l:SetHeight(14)
        l.text = l:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
        l.text:SetAllPoints()
        l.text:SetJustifyH("LEFT")
        tracker.lines[n] = l
      end
      local i = wp[id] or 1
      local w = q.task.waypoints[i]
      l:ClearAllPoints()
      l:SetPoint("TOPLEFT", 16, y)
      l:SetPoint("TOPRIGHT", -10, y)
      l.text:SetText(string.format("  next stop %d/%d at %.0f, %.0f (click: skip)", i, #q.task.waypoints, w[1] / 10, w[2] / 10))
      l:SetScript("OnClick", function()
        wp[id] = (wp[id] or 1) % #q.task.waypoints + 1
        setWaypoint(q.task, wp[id])
        ns.UpdateTracker()
      end)
      l:Show()
      y = y - 14
    end
    y = y - 6
  end
  for i = n + 1, #tracker.lines do tracker.lines[i]:Hide() end
  tracker:SetHeight(-y + 4)
  tracker:SetShown(any)
end

-- move to the next stop when you get close to the current one
local ticker
ns.On("WGF_READY", function()
  ns.UpdateTracker()
  if not C_Timer then return end
  ticker = C_Timer.NewTicker(2, function()
    if not next(ns.db.quests) then return end
    local map = C_Map.GetBestMapForUnit("player")
    for id, q in pairs(ns.db.quests) do
      local list = q.task.waypoints
      if list and #list > 0 and q.task.map == map then
        if not wp[id] then wp[id] = nearestWaypoint(q.task); setWaypoint(q.task, wp[id]) end
        local pos = C_Map.GetPlayerMapPosition(map, "player")
        local w = list[wp[id]]
        if pos and w then
          local x, y = pos:GetXY()
          local dx, dy = w[1] / 1000 - x, w[2] / 1000 - y
          if dx * dx + dy * dy < 0.0004 then -- within ~2% of the map
            wp[id] = wp[id] % #list + 1
            setWaypoint(q.task, wp[id])
            ns.UpdateTracker()
          end
        end
      end
    end
  end)
end)
ns.On("WGF_BAGS", function() ns.UpdateTracker() end)
ns.On("PLAYER_MONEY", function() ns.UpdateTracker() end)

-------------------------------------------------------------------------------
-- the quest board
-------------------------------------------------------------------------------
local function build(page)
  page.info = ns.Text(page, "GameFontHighlight")
  page.info:SetPoint("TOPLEFT", 4, -2)
  page.info:SetWidth(380)
  page.modes = {}
  for i, m in ipairs(ns.MODES) do
    local b = ns.Button(page, ns.MODE_LABEL[m], 120, function()
      ns.db.settings.mode = m
      ns.RefreshOpen()
    end)
    b:SetPoint("TOPLEFT", (i - 1) * 124, -36)
    page.modes[m] = b
  end
  page.party = ns.Button(page, "Solo", 70, function()
    ns.db.settings.party = not ns.db.settings.party
    ns.RefreshOpen()
  end)
  page.party:SetPoint("TOPLEFT", 3 * 124 + 4, -36)
  page.unproven = ns.Button(page, "Proven only", 92, function()
    ns.db.settings.unproven = not ns.db.settings.unproven
    ns.RefreshOpen()
  end)
  page.unproven:SetPoint("TOPRIGHT", -4, -36)
  page.list = ns.List(page, 34)
  page.list:SetPoint("TOPLEFT", 0, -62)
  page.list:SetPoint("BOTTOMRIGHT", -24, 0)
end

local function refresh(page)
  local mode = ns.db.settings.mode or "hour"
  for m, b in pairs(page.modes) do b:SetEnabled(m ~= mode) end
  page.party:SetText(ns.db.settings.party and "Party" or "Solo")
  page.unproven:SetText(ns.db.settings.unproven and "+ unproven" or "Proven only")
  if not ns.HasData() then
    page.info:SetText("No data from the app yet.\nIn the app: Setup -> In-game addon -> Install / Update, then /reload.")
    page.list:Set({})
    return
  end
  local members = ns.db.settings.party and ns.PartyMembers() or { { name = UnitName("player"), skills = select(2, ns.Professions()), me = true } }
  local skills, who = ns.PartySkills(members)
  local map = C_Map.GetBestMapForUnit("player")
  -- the game has the final word on what vendors buy: drop vendor tasks it says can't be sold
  local tasks = {}
  for _, t in ipairs(ns.Data().tasks or {}) do
    if not (t.kind == "vendor" and ns.VendorPrice(t.item) == 0) then tasks[#tasks + 1] = t end
  end
  local chosen, totals = ns.Plan(tasks, mode, {
    budget = GetMoney(), skills = skills, map = map, unproven = ns.db.settings.unproven, max = 12,
  })
  page.info:SetText(string.format("Your %s: spend %s, about +%s in %s of play%s",
    mode == "gold" and "gold plan" or mode == "hour" and "best use of your time" or "fastest gold",
    ns.Money(totals.cost), ns.Money(totals.profit), ns.Minutes(totals.play),
    totals.slowest > 0 and (", sold within " .. ns.Hours(totals.slowest)) or ""))
  local rows = {}
  for _, t in ipairs(chosen) do
    local active = ns.db.quests[t.id]
    local by = {}
    for _, prof in ipairs(t.needs or {}) do if who[prof] then by[#by + 1] = who[prof] .. " (" .. prof .. ")" end end
    rows[#rows + 1] = {
      left = (active and "|cff40ff40[on it]|r " or "") .. (t.title or "?") .. (t.verified and "" or " |cffff9933(unproven)|r"),
      right = "+" .. ns.Money(ns.Expected(t)),
      sub = string.format("%s%s, %s play, sold %s%s%s", t.cost > 0 and ("costs " .. ns.Money(t.cost)) or "free",
        t.fill and t.fill < 0.95 and string.format(" (%d%% still listed)", t.fill * 100) or "",
        ns.Minutes(t.play), ns.Hours(t.sell_h), #by > 0 and ("  -  " .. table.concat(by, ", ")) or "",
        active and "" or "  -  click: accept, shift-click: share with party"),
      color = active and { 0.6, 0.6, 0.6 } or nil,
      tip = t.item,
      onClick = function()
        if IsShiftKeyDown() then ns.ShareQuest(t) elseif not active then ns.Accept(t) end
      end,
    }
  end
  if #rows == 0 then
    rows[1] = { left = "Nothing fits right now.", sub = "Try another mode, include unproven tasks, or check back after the next snapshot." }
  end
  page.list:Set(rows)
end

ns.AddTab("quests", "Quests", build, refresh, 1)

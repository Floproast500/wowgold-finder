-- WoW Gold Finder: party mode ("leader mode"). Only the leader needs the app and this addon.
-- Party members' names are saved for the app, which looks up their professions through
-- Blizzard's API and sends them back in Data.lua. Members who also run the addon can
-- receive shared quests; the others get the quest's steps in party (or raid) chat.
local ADDON, ns = ...
if not CreateFrame then return end

local PREFIX = "WGF"
local inbox = {}       -- chunk buffers per sender
ns.incoming = {}       -- quests shared with you

local function unitInfo(unit)
  local name, realm = UnitFullName(unit)
  if not name then return nil end
  return { name = name, surname = ns.MemberSurname(name, realm), level = UnitLevel(unit), unit = unit }
end

local function isMe(unit)
  local same = UnitIsUnit and ns.Plain(UnitIsUnit(unit, "player"))
  if same ~= nil then return same end
  return UnitName(unit) == UnitName("player")
end

-- the units of everyone grouped with you: party1-4, or raid1-40 in a raid (a raid counts as your
-- party; its list includes you, so you're skipped)
local function groupUnits()
  local units = {}
  if not (IsInGroup and IsInGroup()) then return units end
  if IsInRaid and IsInRaid() then
    for i = 1, 40 do
      local unit = "raid" .. i
      if UnitExists(unit) and not isMe(unit) then units[#units + 1] = unit end
    end
  else
    for i = 1, 4 do units[#units + 1] = "party" .. i end
  end
  return units
end

-- everyone here: you (live skills) + party (or raid) members (skills the app knows, by name)
function ns.PartyMembers()
  local _, mine = ns.Professions()
  local me = { name = UnitName("player"), me = true, skills = mine, known = true }
  local out = { me }
  for _, unit in ipairs(groupUnits()) do
    if UnitExists(unit) then
      local info = unitInfo(unit)
      if info then
        local known = ns.KnownMember(info.name)
        if known then
          known.unit, known.level = unit, info.level or known.level
          out[#out + 1] = known
        else
          info.skills, info.known = {}, false
          out[#out + 1] = info
        end
        local map = C_Map and C_Map.GetBestMapForUnit and C_Map.GetBestMapForUnit(unit)
        out[#out].map = map
      end
    end
  end
  return out
end

local function saveRoster()
  local c = ns.Char()
  if not c then return end
  local list = {}
  local hidden = ns.db.partyHidden or {}
  for _, m in ipairs(ns.PartyMembers()) do
    if not m.me and not hidden[(m.name or ""):lower()] then list[#list + 1] = { name = m.name, surname = m.surname, level = m.level } end
  end
  c.party = list
  c.partyAt = time()
  ns.Fire("WGF_PARTY")
end

ns.On("GROUP_ROSTER_UPDATE", saveRoster)
ns.On("WGF_READY", function()
  if C_ChatInfo and C_ChatInfo.RegisterAddonMessagePrefix then C_ChatInfo.RegisterAddonMessagePrefix(PREFIX) end
  saveRoster()
end)

-- where group messages go: the raid in a raid, else the party (an instance group's chat when that's
-- the only group you're in)
function ns.GroupChannel()
  if IsInRaid and IsInRaid() then return "RAID" end
  if LE_PARTY_CATEGORY_INSTANCE and LE_PARTY_CATEGORY_HOME and IsInGroup(LE_PARTY_CATEGORY_INSTANCE)
    and not IsInGroup(LE_PARTY_CATEGORY_HOME) then
    return "INSTANCE_CHAT"
  end
  return "PARTY"
end

-- chat can't carry colour codes or icons
local function plain(s)
  return (tostring(s or ""):gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", ""):gsub("|T.-|t", ""):gsub("|A.-|a", ""))
end

-- what party chat gets (M16): the summary, then the steps (or the first stops of a route), at most
-- 3 lines of 250 characters, for members without the addon
function ns.ShareLines(t)
  local lines = {}
  local summary = string.format("[Gold Finder] %s%s", t.title or "", t.zone and (" - " .. t.zone) or "")
  -- the expected profit, as the row shows it (a farm quest's with its basis: ns.BasisText)
  local ev = (t.profit or t.ev) and ns.Expected(t)
  if ev and ev > 0 then summary = summary .. " (~" .. ns.Money(ev, true) .. (t.basis and (", " .. t.basis) or "") .. ")" end
  lines[1] = plain(summary):sub(1, 250)
  local parts = {}
  for i, st in ipairs(t.steps or {}) do parts[#parts + 1] = i .. ") " .. plain(ns.StepText and ns.StepText(st, t) or st["do"]) end
  if #parts == 0 and t.waypoints and #t.waypoints > 0 then
    local stops = {}
    for i = 1, math.min(5, #t.waypoints) do
      local w = t.waypoints[i]
      stops[#stops + 1] = string.format("%.1f, %.1f", (w[1] or 0) / 10, (w[2] or 0) / 10)
    end
    parts[1] = string.format("Stops%s: %s%s", t.zone and (" in " .. t.zone) or "", table.concat(stops, " > "),
      #t.waypoints > 5 and string.format(" (+%d more)", #t.waypoints - 5) or "")
  end
  -- pack the parts into two more lines; when the rest doesn't fit, the last line ends with "..."
  local line, cut = "", false
  for _, p in ipairs(parts) do
    p = p:sub(1, 250)
    if line == "" then
      line = p
    elseif #line + 2 + #p <= 250 then
      line = line .. "; " .. p
    elseif #lines < 2 then
      lines[#lines + 1] = line
      line = p
    else
      cut = true
      break
    end
  end
  if line ~= "" then lines[#lines + 1] = line end
  if cut then lines[#lines] = lines[#lines]:sub(1, 246) .. " ..." end
  return lines
end

-------------------------------------------------------------------------------
-- a quest for party members' addons goes in parts. The game lets each prefix send 10 messages at
-- once, then 1 a second, and blocks addon chat in some places (InChatMessagingLockdown): parts wait
-- their turn, a part the game held back is tried again, and a quest that couldn't go out is said
-- in one line.
-------------------------------------------------------------------------------
local BURST, GAP, TRIES = 10, 1, 5
local outbox = {}                        -- parts waiting, in order: {msg, channel, job, tries}
local tokens, filledAt, waiting = BURST, 0, false

local function locked()
  local f = C_ChatInfo and C_ChatInfo.InChatMessagingLockdown
  return f ~= nil and ns.Plain(f()) == true
end

-- what SendAddonMessage said: "ok", "wait" (held back: try again) or "no"
local function outcome(r)
  r = ns.Plain(r)
  local R = Enum and Enum.SendAddonMessageResult or {}
  if r == nil or r == true or r == (R.Success or 0) then return "ok" end
  if r == (R.AddonMessageThrottle or 3) or r == (R.ChannelThrottle or 8) then return "wait" end
  return "no"
end

local function notSent(job)
  if job.failed then return end
  job.failed = true
  ns.Print(string.format("Couldn't send %s to your party's addons.", job.title))
end

local sendParts
local function sendLater()
  if waiting then return end
  waiting = true
  C_Timer.After(GAP, function()
    waiting = false
    sendParts(true)
  end)
end

-- tick: a second has gone by since the last part was held back
sendParts = function(tick)
  local now = GetTime()
  tokens = math.min(BURST, tokens + (now - filledAt) / GAP)
  filledAt = now
  if tick then tokens = math.max(tokens, 1) end
  while outbox[1] do
    local part = outbox[1]
    if part.job.failed then
      table.remove(outbox, 1)
    elseif locked() then
      notSent(part.job)
    elseif tokens < 1 then
      return sendLater()
    else
      tokens = tokens - 1
      local ok, r = pcall(C_ChatInfo.SendAddonMessage, PREFIX, part.msg, part.channel)
      local said = ok and outcome(r) or "no"
      if said == "ok" then
        table.remove(outbox, 1)
      elseif said == "wait" and part.tries < TRIES then
        part.tries, tokens = part.tries + 1, 0
        return sendLater()
      else
        notSent(part.job)
      end
    end
  end
end

function ns.ShareQuest(t)
  if not ns.FeatureOn("shareSend") then
    ns.Print("Posting quests to party chat is off.")
    return
  end
  if not IsInGroup() then
    ns.Print("You're not in a party.")
    return
  end
  local title = plain(t.title or "the quest")
  if locked() then
    ns.Print(string.format("Party chat is blocked here: %s wasn't shared.", title))
    return
  end
  local channel = ns.GroupChannel()
  local send = (C_ChatInfo and C_ChatInfo.SendChatMessage) or SendChatMessage
  for _, line in ipairs(ns.ShareLines(t)) do send(line, channel) end
  if ns.db.settings.share and C_ChatInfo and C_ChatInfo.SendAddonMessage then
    local job, parts = { title = title }, ns.Chunk(ns.EncodeQuest(t), 240)
    if #parts > ns.MAX_PARTS then return notSent(job) end
    for _, part in ipairs(parts) do outbox[#outbox + 1] = { msg = part, channel = channel, job = job, tries = 0 } end
    sendParts()
  end
end

-- is a message from you? The sender is "Name-Realm" (or "Name"), compared whole: Bob isn't Bobby
local function fromMe(sender)
  local _, name, realm = ns.CharKey()
  if type(sender) ~= "string" or not name then return false end
  if sender == name then return true end
  if not realm then return sender:match("^(.-)%-") == name end
  return sender == name .. "-" .. realm or sender == name .. "-" .. (realm:gsub("[%s%-]", ""))
end

local GROUP_CHANNELS = { PARTY = true, RAID = true, INSTANCE_CHAT = true }
local STALE = 60  -- seconds a half-received quest waits for its next part (then it's dropped)
ns.On("CHAT_MSG_ADDON", function(prefix, msg, channel, sender)
  if prefix ~= PREFIX or not GROUP_CHANNELS[channel] or not ns.FeatureOn("shareReceive") then return end
  if fromMe(sender) then return end
  -- a quest whose parts stopped coming is dropped: its parts never finish another one
  local now = GetTime()
  for who, box in pairs(inbox) do
    if now - box.at > STALE then inbox[who] = nil end
  end
  inbox[sender] = inbox[sender] or {}
  inbox[sender].at = now
  local full = ns.Unchunk(inbox[sender], msg)
  if not full then return end
  local q = ns.DecodeQuest(full)
  if q then
    q.from = sender
    ns.incoming[q.id] = q
    ns.Say("chatParty", string.format("%s shared a quest: %s  (Party tab -> Shared quests: /wgf party)", sender, q.title or "?"))
    ns.RefreshOpen()
  end
end)

-------------------------------------------------------------------------------
-- syncing with the app takes two reloads: step 1 saves who's with you (the app looks up their
-- professions), step 2, about 30 seconds later, loads what the app found
-------------------------------------------------------------------------------
local SYNC_WAIT = 30

-- seconds left before step 2 (0 = reload now), or nil when no sync is waiting
function ns.PartySyncLeft()
  local s = ns.db and ns.db.partySync
  if not s or not s.ts then return nil end
  local gen = (ns.Data() or {}).generated or 0
  if gen >= s.ts or time() - s.ts > 3600 then return nil end
  return math.max(0, s.ts + SYNC_WAIT - time())
end

local syncTicker
local function syncTick()
  local left = ns.PartySyncLeft()
  if ns.main and ns.main.pages and ns.main.pages.party and ns.main.pages.party.syncShow then ns.main.pages.party:syncShow() end
  -- step 2 by itself: the same safe reload as when you're away (out of combat, not typing);
  -- in combat it tries again each second
  if left == 0 and ns.FeatureOn("autoReload") then
    if ns.CanReload and ns.CanReload(false) then
      if syncTicker then syncTicker:Cancel() syncTicker = nil end
      ns.SafeReload()
    end
    return
  end
  if (not left or left == 0) and syncTicker then
    syncTicker:Cancel()
    syncTicker = nil
  end
end
local function startSyncTicker()
  if syncTicker or not ns.PartySyncLeft() or not (C_Timer and C_Timer.NewTicker) then return end
  syncTicker = C_Timer.NewTicker(1, syncTick)
end

ns.On("WGF_READY", function()
  local s = ns.db.partySync
  if not s then return end
  local left = ns.PartySyncLeft()
  if left then
    ns.Say("chatParty", left > 0 and string.format("Party sync, step 2 of 2: the app is looking up your party. Loading it by itself in about %d seconds.", left)
      or "Party sync, step 2 of 2: loading your party's professions.")
    startSyncTicker()
  else
    if ((ns.Data() or {}).generated or 0) >= (s.ts or 0) then ns.Say("chatParty", "Party synced: your party's professions are loaded.") end
    ns.db.partySync = nil
  end
end)

-------------------------------------------------------------------------------
-- the Party tab: People (with you, remembered, waiting) and Shared quests
-------------------------------------------------------------------------------
local VIEWS = {
  { value = "people", label = "People", tip = "Who's with you, who the app remembers, and who's waiting to be looked up." },
  { value = "shared", label = "Shared quests", tip = "Quests your party shared with you: click one to accept it." },
}
local HINTS = {
  people = "Right-click someone to forget them.",
  shared = "Click a quest for details. Right-click: dismiss it.",
}
local HINTS_MORE = {
  people = { "Only you need the app and this addon; party members don't need anything installed." },
  shared = { "Quests your party shared with you. Accept one from its details." },
}

local function view() return ns.db.settings.partyView == "shared" and "shared" or "people" end

local function incomingCount()
  local n = 0
  for _ in pairs(ns.incoming) do n = n + 1 end
  return n
end

local function build(page)
  -- row 1: People / Shared quests (no caption), Plan for on the right
  page.section = ns.Choice(page, nil, VIEWS, view, function(v) ns.db.settings.partyView = v ns.RefreshOpen() end)
  page.who = ns.Choice(page, "Plan for:", {
    { value = false, label = "Just me", tip = "Quests and routes for your own professions only." },
    { value = true, label = "My party", tip = "Quests and routes that use everyone's professions." },
  }, function() return ns.db.settings.party and true or false end,
     function(v) ns.db.settings.party = v ns.RefreshOpen() end)
  page.toolbar = ns.Toolbar(page, 0)
  page.toolbar:Add(page.section)
  page.toolbar:Add(page.who, { right = true })
  -- the sync button (it says it reloads) on the right of row 1; under the toolbar, who's here
  -- (hover for more)
  page.sync = ns.Button(page, "Sync with app (reloads)", nil, function()
    if ns.PartySyncLeft() then
      ReloadUI()
      return
    end
    ns.db.partySync = { ts = time() }
    ns.Print("Party sync, step 1 of 2: saving who's with you for the app and reloading. In about 30 seconds "
      .. "the addon loads their professions by itself (step 2).")
    ReloadUI()
  end, { tip = function()
    if ns.PartySyncLeft() then
      return { "Load now (step 2 of 2)", "Loads the professions the app looked up for your party (it happens by itself "
        .. "when the countdown ends). If the app hasn't finished, the countdown starts again." }
    end
    return { "Sync with app (reloads)", "Step 1 of 2: saves who's in your party for the app and reloads your interface. "
      .. "The app looks up their professions and the addon loads them by itself in about 30 seconds." }
  end })
  page.toolbar:Add(page.sync, { right = true })
  page.info = ns.Wrap(ns.Text(page, "GameFontHighlight"))
  page.infoHover = ns.HoverTip(page.info, function() return page.infoLines or {} end)
  -- row 3 (People): add someone by name (they don't have to be in your party now)
  local function addTyped()
    local name, surname = page.addName:GetText() or "", page.addSurname:GetText() or ""
    if ns.PartyOp("add", name, surname) then
      ns.Print(string.format("%s %s: the app looks them up at your next sync.", name, surname))
      page.addName:SetText("")
      page.addSurname:SetText("")
      page.addName:ClearFocus()
      page.addSurname:ClearFocus()
    else
      ns.Print("Type their name and surname, then click Add.")
    end
  end
  page.addName = ns.SearchBox(page, "Add by name:", 90, function() end)
  page.addSurname = ns.SearchBox(page, "Surname:", 90, function() end)
  page.addSurname.label:ClearAllPoints()
  page.addSurname.label:SetPoint("LEFT", page.addName, "RIGHT", 12, 0)
  page.addName:SetScript("OnEnterPressed", function() page.addSurname:SetFocus() end)
  page.addSurname:SetScript("OnEnterPressed", addTyped)
  page.add = ns.Button(page, "Add", nil, addTyped, { tip = { "Add a party member",
    "For someone you play with who isn't in your party right now. The app looks up their professions from Blizzard at "
    .. "your next sync (characters appear there from level 10, after they log out once)." } })
  page.add:SetPoint("LEFT", page.addSurname, "RIGHT", 10, 0)
  page.list = ns.List(page, 38)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.hint = ns.Hint(page, HINTS.people, HINTS_MORE.people)
  function page:Layout(w)
    local people = view() == "people"
    for _, r in ipairs({ self.addName, self.addName.label, self.addSurname, self.addSurname.label, self.add }) do r:SetShown(people) end
    local last = ns.Stack(self, self.toolbar:Layout(w), { self.info })
    -- People: add by name under the line, then the list; Shared quests: the list
    if people then
      self.addName.label:ClearAllPoints()
      self.addName.label:SetPoint("TOPLEFT", last, "BOTTOMLEFT", 0, -10)
      self.list:SetPoint("TOPLEFT", self.addName.label, "BOTTOMLEFT", -2, -10)
    else
      self.list:SetPoint("TOPLEFT", last, "BOTTOMLEFT", -2, -4)
    end
  end
  -- the info line and the sync button, with the step-2 countdown while a sync is waiting
  function page:syncShow()
    local left = ns.PartySyncLeft()
    if left then
      self.sync:SetLabel(left > 0 and string.format("Loading in %ds", left) or "Load now")
      self.info:SetText(left > 0 and ns.Tone("caution", string.format("Step 2 of 2: the app is looking up your party. Loading in about %d seconds.", left))
        or ns.Tone("pos", "Step 2 of 2: loading your party's professions."))
    else
      self.sync:SetLabel("Sync with app (reloads)")
      self.info:SetText(self.infoText or "")
    end
    self:Layout(ns.PageWidth(self))
  end
end

local function forgetFooter(lines, m)
  return ns.TipFooter(lines, { right = "forget " .. m.name .. " (the app stops planning with them)", shift = "forget too" })
end

-- right-click (or Shift+click, as before) forgets someone
local function forgetClick(m)
  return function(_, button)
    if button == "RightButton" or IsShiftKeyDown() then ns.PartyOp("remove", m.name, m.surname) ns.RefreshOpen() end
  end
end

local function skillText(profs)
  local skills = {}
  for prof, sk in pairs(profs or {}) do skills[#skills + 1] = prof .. " " .. sk end
  table.sort(skills)
  return skills
end

local function peopleRows(members)
  local rows = {}
  local here = {}
  local unknown = 0
  rows[#rows + 1] = { header = "With you" }
  for _, m in ipairs(members) do
    local skills = skillText(m.skills)
    local where = m.map and C_Map.GetMapInfo(m.map)
    if not m.known then unknown = unknown + 1 end
    if not m.me then here[m.name] = true end
    local at = m.known and not m.me and ((ns.Data() or {}).party or {})[m.name]
    at = at and at.at
    local tip = m.known and { m.me and "You" or m.name, #skills > 0 and table.concat(skills, ", ") or "No professions" }
      or { m.name, "The app doesn't know this character's professions.",
           "Sync with app looks them up; the addon loads them by itself in about 30 seconds. (Characters appear in Blizzard's data from level 10, after they log out once.)" }
    if at then tip[#tip + 1] = ns.Tone("neutral", "Professions as of their last logout, read " .. ns.Ago(at) .. ".") end
    if not m.me then forgetFooter(tip, m) end
    rows[#rows + 1] = {
      icon = "party",
      left = m.me and "You" or m.name,
      right = m.level and ("level " .. m.level) or "",
      sub = (where and where.name and (where.name .. "  -  ") or "") .. (m.known and ((#skills > 0 and table.concat(skills, ", ") or "no professions") .. (at and ("  -  read " .. ns.Ago(at)) or ""))
        or ns.Tone("caution", "professions not looked up")),
      badges = not m.known and { ns.Badge("warn", "not looked up") } or nil,
      color = m.known and { 1, 1, 1 } or { 1, 0.6, 0.3 },
      tip = tip,
      onClick = not m.me and forgetClick(m) or nil,
    }
  end
  -- people the app remembers who aren't with you now (they count in party plans too)
  local pending = ns.PartyPending()
  local remembered = {}
  for name, x in pairs((ns.Data() or {}).party or {}) do
    if not here[name] and not (pending[name] and pending[name].op == "remove") then remembered[#remembered + 1] = { name = name, x = x } end
  end
  table.sort(remembered, function(a, b) return a.name < b.name end)
  if #remembered > 0 then rows[#rows + 1] = { header = "Remembered (not with you)" } end
  for _, r in ipairs(remembered) do
    local skills = skillText(r.x.profs)
    local m = { name = r.name, surname = r.x.surname }
    rows[#rows + 1] = {
      icon = "party",
      left = ns.Tone("neutral", r.name .. " " .. (r.x.surname or "")),
      right = r.x.level and ns.Tone("neutral", "level " .. r.x.level) or "", badge = ns.Badge("kind", "remembered"),
      sub = (#skills > 0 and table.concat(skills, ", ") or "no professions") .. (r.x.at and ("  -  read " .. ns.Ago(r.x.at)) or ""),
      tip = forgetFooter({ r.name .. " " .. (r.x.surname or ""), "Remembered by the app; party plans count them even when they're offline.",
                           #skills > 0 and table.concat(skills, ", ") or "No professions" }, m),
      onClick = forgetClick(m),
    }
  end
  -- added here, waiting for the app; or the app couldn't find them
  local waiting = {}
  local failed = {}
  for _, n in ipairs((ns.Data() or {}).party_failed or {}) do failed[n:lower()] = true end
  for name, o in pairs(pending) do
    if o.op == "add" then
      waiting[#waiting + 1] = { icon = "time", left = ns.Tone("accent", name .. " " .. o.surname), badge = ns.Badge("later", "waiting"),
                                sub = "Looked up by the app at your next sync (Sync with app).",
                                tip = { name .. " " .. o.surname, "Added here. The app reads their professions from Blizzard at your next sync." } }
    end
  end
  for _, o in ipairs(ns.db.partyOps or {}) do
    local full = (o.name .. " " .. (o.surname or "")):lower()
    if o.op == "add" and failed[full] and not ((ns.Data() or {}).party or {})[o.name] and not pending[o.name] then
      failed[full] = nil
      waiting[#waiting + 1] = { icon = "error", left = ns.Tone("neg", o.name .. " " .. o.surname), right = ns.Tone("neg", "not found"),
                                sub = "Blizzard's data doesn't have this character: check the spelling, or they're under level 10 or haven't logged out since.",
                                tip = { o.name .. " " .. o.surname, "Not found in Blizzard's character data.",
                                        "Check the spelling. Characters appear there from level 10, after they log out once." } }
    end
  end
  if #waiting > 0 then
    rows[#rows + 1] = { header = "Waiting / not found" }
    for _, r in ipairs(waiting) do rows[#rows + 1] = r end
  end
  return rows, unknown
end

local function sharedRows()
  local rows = {}
  local list = {}
  for _, q in pairs(ns.incoming) do list[#list + 1] = q end
  table.sort(list, function(a, b) return (a.title or "") < (b.title or "") end)
  for _, q in ipairs(list) do
    local tip = { q.title or "?", "Shared by " .. (q.from or "?") }
    for i, st in ipairs(q.steps or {}) do tip[#tip + 1] = i .. ". " .. ns.StepText(st, q) end
    ns.TipFooter(tip, { click = "accept it as your quest", right = "dismiss it" })
    rows[#rows + 1] = {
      icon = "share",
      left = q.title or "?",
      right = ns.Tone("pos", "accept"),
      sub = "Shared by " .. (q.from or "?") .. (q.zone and ("  -  " .. q.zone) or ""),
      tip = tip,
      onClick = function(_, button)
        if button ~= "RightButton" then ns.Accept(q) end
        ns.incoming[q.id] = nil
        ns.RefreshOpen()
      end,
    }
  end
  return rows
end

local function refresh(page)
  page.who:Update()
  local n = incomingCount()
  page.section:SetLabel("shared", n > 0 and string.format("Shared quests (%d)", n) or "Shared quests")
  page.section:Update()
  local members = ns.PartyMembers()
  local rows, unknown = peopleRows(members)
  local raid = IsInRaid and IsInRaid()
  if #members > 1 then
    page.infoText = string.format("%d in your %s%s", #members, raid and "raid" or "party",
      unknown > 0 and ("  " .. ns.Tone("caution", string.format("%d not known to the app", unknown))) or "")
  else
    page.infoText = "You're not in a party."
  end
  page.infoLines = { "Your party", ns.db.settings.party and "Plan for: My party is on: quests and routes use everyone's professions, "
    .. "remembered people included." or "Plan for: Just me: quests and routes use only your professions.",
    "Only you need the app and this addon. The app looks up everyone's professions from Blizzard when you sync.",
    "Sync with app saves who's here and reloads; in about 30 seconds the addon loads their professions by itself." }
  if view() == "shared" then
    page.list:Set(sharedRows(), { title = "No shared quests", body = "When someone in your party shares a quest (Shift-click a task), it shows here." })
  else
    page.list:Set(rows)
  end
  page.hint:SetHint(HINTS[view()], HINTS_MORE[view()])
  page:syncShow()
  startSyncTicker()
end

ns.AddTab("party", "Party", build, refresh, 3)
ns.On("WGF_PARTY", ns.RefreshOpen)

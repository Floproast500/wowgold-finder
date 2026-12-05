-- WoW Gold Finder: party mode ("leader mode"). Only the leader needs the app and this addon.
-- Party members' names are saved for the app, which looks up their professions through
-- Blizzard's API and sends them back in Data.lua. Members who also run the addon can
-- receive shared quests.
local ADDON, ns = ...
if not CreateFrame then return end

local PREFIX = "WGF"
local inbox = {}       -- chunk buffers per sender
ns.incoming = {}       -- quests shared with you

local function unitInfo(unit)
  local name, realm = UnitFullName(unit)
  if not name then return nil end
  return { name = name, surname = realm, level = UnitLevel(unit), unit = unit }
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

function ns.ShareQuest(t)
  local summary = string.format("[Gold Finder] %s%s", t.title or "", t.zone and (" - " .. t.zone) or "")
  if t.profit and t.profit > 0 then summary = summary .. " (~" .. ns.Money(t.profit, true) .. ")" end
  if IsInGroup() then
    SendChatMessage(summary:sub(1, 250), "PARTY")
    if ns.db.settings.share and C_ChatInfo and C_ChatInfo.SendAddonMessage then
      for _, chunk in ipairs(ns.Chunk(ns.EncodeQuest(t), 240)) do
        C_ChatInfo.SendAddonMessage(PREFIX, chunk, "PARTY")
      end
    end
  else
    ns.Print("You're not in a party.")
  end
end

ns.On("CHAT_MSG_ADDON", function(prefix, msg, channel, sender)
  if prefix ~= PREFIX or channel ~= "PARTY" then return end
  local me = UnitName("player")
  if sender and me and sender:match("^" .. me) then return end
  inbox[sender] = inbox[sender] or {}
  local full = ns.Unchunk(inbox[sender], msg)
  if not full then return end
  local q = ns.DecodeQuest(full)
  if q then
    q.from = sender
    ns.incoming[q.id] = q
    ns.Print(string.format("%s shared a quest: %s  (/wgf party to accept)", sender, q.title or "?"))
    ns.RefreshOpen()
  end
end)

-------------------------------------------------------------------------------
-- the Party tab
-------------------------------------------------------------------------------
local function build(page)
  page.info = ns.OneLine(ns.Text(page, "GameFontHighlight"))
  page.info:SetPoint("TOPLEFT", 2, -2)
  page.info:SetPoint("TOPRIGHT", -2, -2)
  page.info2 = ns.OneLine(ns.Text(page, "GameFontDisableSmall"))
  page.info2:SetPoint("TOPLEFT", 2, -20)
  page.info2:SetPoint("TOPRIGHT", -2, -20)
  page.who = ns.Choice(page, "Plan for:", {
    { value = false, label = "Just me", tip = "Quests and routes for your own professions only." },
    { value = true, label = "My party", tip = "Quests and routes that use everyone's professions." },
  }, function() return ns.db.settings.party and true or false end,
     function(v) ns.db.settings.party = v ns.RefreshOpen() end, 92)
  page.who:SetPoint("TOPLEFT", 2, -40)
  page.sync = ns.Button(page, "Sync with app", 120, function()
    ns.Print("Saving for the app and reloading. Wait about 30 seconds, then /reload once more to load your party's professions.")
    ReloadUI()
  end)
  page.sync:SetPoint("TOPRIGHT", -2, -40)
  page.sync:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_TOP")
    GameTooltip:SetText("Sync with app", 1, 0.82, 0)
    GameTooltip:AddLine("Saves who's in your party for the app (it reloads your interface). The app looks up their "
      .. "professions; about 30 seconds later, /reload once more to load them.", 1, 1, 1, true)
    GameTooltip:Show()
  end)
  page.sync:SetScript("OnLeave", function() GameTooltip:Hide() end)
  -- add someone by name (they don't have to be in your party now)
  local function addTyped()
    local name, surname = page.addName:GetText() or "", page.addSurname:GetText() or ""
    if ns.PartyOp("add", name, surname) then
      ns.Print(string.format("%s %s will be looked up by the app at your next /reload (Sync with app).", name, surname))
      page.addName:SetText("")
      page.addSurname:SetText("")
      page.addName:ClearFocus()
      page.addSurname:ClearFocus()
    else
      ns.Print("Type their name and surname, then click Add.")
    end
  end
  page.addName = ns.SearchBox(page, "Add by name:", 90, function() end)
  page.addName.label:SetPoint("TOPLEFT", 2, -72)
  page.addSurname = ns.SearchBox(page, "Surname:", 90, function() end)
  page.addSurname.label:ClearAllPoints()
  page.addSurname.label:SetPoint("LEFT", page.addName, "RIGHT", 12, 0)
  page.addName:SetScript("OnEnterPressed", function() page.addSurname:SetFocus() end)
  page.addSurname:SetScript("OnEnterPressed", addTyped)
  page.add = ns.Button(page, "Add", 60, addTyped)
  page.add:SetPoint("LEFT", page.addSurname, "RIGHT", 10, 0)
  page.add:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_TOP")
    GameTooltip:SetText("Add a party member", 1, 0.82, 0)
    GameTooltip:AddLine("For someone you play with who isn't in your party right now. The app looks up their professions "
      .. "from Blizzard at your next /reload (characters appear there from level 10, after they log out once).", 1, 1, 1, true)
    GameTooltip:Show()
  end)
  page.add:SetScript("OnLeave", function() GameTooltip:Hide() end)
  page.list = ns.List(page, 38)
  page.list:SetPoint("TOPLEFT", 0, -96)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.hint = ns.Hint(page, "Only you need the app and this addon; party members don't need anything installed. Shift+click a member to forget them.")
end

local function forgetTip(lines, m)
  lines[#lines + 1] = "|cffaaaaaaShift+click: forget " .. m.name .. " (the app stops planning with them).|r"
  return lines
end

local function refresh(page)
  page.who:Update()
  local members = ns.PartyMembers()
  local unknown = 0
  local rows = {}
  local here = {}
  for _, m in ipairs(members) do
    local skills = {}
    for prof, sk in pairs(m.skills or {}) do skills[#skills + 1] = prof .. " " .. sk end
    table.sort(skills)
    local where = m.map and C_Map.GetMapInfo(m.map)
    if not m.known then unknown = unknown + 1 end
    if not m.me then here[m.name] = true end
    local at = m.known and not m.me and ((ns.Data() or {}).party or {})[m.name]
    at = at and at.at
    local tip = m.known and { m.me and "You" or m.name, #skills > 0 and table.concat(skills, ", ") or "No professions" }
      or { m.name, "The app doesn't know this character's professions yet.",
           "Click Sync with app, wait about 30 seconds, then /reload. (Characters appear in Blizzard's data from level 10, after they log out once.)" }
    if at then tip[#tip + 1] = "|cffaaaaaaProfessions as of their last logout, read " .. ns.Ago(at) .. ".|r" end
    if not m.me then forgetTip(tip, m) end
    rows[#rows + 1] = {
      left = (m.me and "You" or m.name) .. (m.level and ("  |cffaaaaaalevel " .. m.level .. "|r") or ""),
      right = where and where.name or "",
      sub = m.known and ((#skills > 0 and table.concat(skills, ", ") or "no professions") .. (at and ("  -  read " .. ns.Ago(at)) or ""))
        or "|cffff9933professions not known yet: click Sync with app|r",
      color = m.known and { 1, 1, 1 } or { 1, 0.6, 0.3 },
      tip = tip,
      onClick = not m.me and function() if IsShiftKeyDown() then ns.PartyOp("remove", m.name, m.surname) end end or nil,
    }
  end
  -- people the app remembers who aren't with you now (they count in party plans too)
  local pending = ns.PartyPending()
  local remembered = {}
  for name, x in pairs((ns.Data() or {}).party or {}) do
    if not here[name] and not (pending[name] and pending[name].op == "remove") then remembered[#remembered + 1] = { name = name, x = x } end
  end
  table.sort(remembered, function(a, b) return a.name < b.name end)
  for _, r in ipairs(remembered) do
    local skills = {}
    for prof, sk in pairs(r.x.profs or {}) do skills[#skills + 1] = prof .. " " .. sk end
    table.sort(skills)
    local m = { name = r.name, surname = r.x.surname }
    rows[#rows + 1] = {
      left = "|cffaaaaaa" .. r.name .. " " .. (r.x.surname or "") .. "|r" .. (r.x.level and ("  |cffaaaaaalevel " .. r.x.level .. "|r") or ""),
      right = "|cffaaaaaanot with you|r",
      sub = (#skills > 0 and table.concat(skills, ", ") or "no professions") .. (r.x.at and ("  -  read " .. ns.Ago(r.x.at)) or ""),
      tip = forgetTip({ r.name .. " " .. (r.x.surname or ""), "Remembered by the app; party plans count them even when they're offline.",
                        #skills > 0 and table.concat(skills, ", ") or "No professions" }, m),
      onClick = function() if IsShiftKeyDown() then ns.PartyOp("remove", m.name, m.surname) end end,
    }
  end
  -- added here, waiting for the app; or the app couldn't find them
  local failed = {}
  for _, n in ipairs((ns.Data() or {}).party_failed or {}) do failed[n:lower()] = true end
  for name, o in pairs(pending) do
    if o.op == "add" then
      rows[#rows + 1] = { left = "|cffffd100" .. name .. " " .. o.surname .. "|r", right = "|cffaaaaaawaiting for the app|r",
                          sub = "Looked up by the app at your next /reload (Sync with app), then /reload once more.",
                          tip = { name .. " " .. o.surname, "Added here. The app reads their professions from Blizzard at your next /reload." } }
    end
  end
  for _, o in ipairs(ns.db.partyOps or {}) do
    local full = (o.name .. " " .. (o.surname or "")):lower()
    if o.op == "add" and failed[full] and not ((ns.Data() or {}).party or {})[o.name] and not pending[o.name] then
      failed[full] = nil
      rows[#rows + 1] = { left = "|cffff6060" .. o.name .. " " .. o.surname .. "|r", right = "|cffff6060not found|r",
                          sub = "Blizzard's data doesn't have this character: check the spelling, or they're under level 10 or haven't logged out yet.",
                          tip = { o.name .. " " .. o.surname, "Not found in Blizzard's character data.",
                                  "Check the spelling. Characters appear there from level 10, after they log out once." } }
    end
  end
  for _, q in pairs(ns.incoming) do
    rows[#rows + 1] = { left = "Shared by " .. (q.from or "?") .. ": " .. (q.title or ""), right = "|cff40ff40accept|r",
                        sub = "A party member shared this quest. Click to accept it.", color = { 1, 0.82, 0 },
                        tip = { q.title or "?", "Shared by " .. (q.from or "?"), "Click to accept it as your quest." },
                        onClick = function() ns.Accept(q); ns.incoming[q.id] = nil; ns.RefreshOpen() end }
  end
  page.list:Set(rows)
  if #members > 1 then
    page.info:SetText(string.format("%d in your %s%s", #members, (IsInRaid and IsInRaid()) and "raid" or "party",
      unknown > 0 and string.format(", |cffff9933%d not known to the app yet|r", unknown) or ""))
  else
    page.info:SetText("You're not in a party.")
  end
  page.info2:SetText(ns.db.settings.party and "Party plans are on: quests and routes use everyone's professions."
    or "Party plans are off: quests and routes use only your professions.")
end

ns.AddTab("party", "Party", build, refresh, 3)
ns.On("WGF_PARTY", ns.RefreshOpen)

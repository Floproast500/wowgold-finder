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

-- everyone here: you (live skills) + party members (skills the app knows, by name)
function ns.PartyMembers()
  local _, mine = ns.Professions()
  local me = { name = UnitName("player"), me = true, skills = mine, known = true }
  local out = { me }
  if IsInGroup and IsInGroup() and not IsInRaid() then
    for i = 1, 4 do
      local unit = "party" .. i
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
  end
  return out
end

local function saveRoster()
  local c = ns.Char()
  if not c then return end
  local list = {}
  for _, m in ipairs(ns.PartyMembers()) do
    if not m.me then list[#list + 1] = { name = m.name, surname = m.surname, level = m.level } end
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
  page.list = ns.List(page, 38)
  page.list:SetPoint("TOPLEFT", 0, -68)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.hint = ns.Hint(page, "Only you need the app and this addon; party members don't need anything installed.")
end

local function refresh(page)
  page.who:Update()
  local members = ns.PartyMembers()
  local unknown = 0
  local rows = {}
  for _, m in ipairs(members) do
    local skills = {}
    for prof, sk in pairs(m.skills or {}) do skills[#skills + 1] = prof .. " " .. sk end
    table.sort(skills)
    local where = m.map and C_Map.GetMapInfo(m.map)
    if not m.known then unknown = unknown + 1 end
    rows[#rows + 1] = {
      left = (m.me and "You" or m.name) .. (m.level and ("  |cffaaaaaalevel " .. m.level .. "|r") or ""),
      right = where and where.name or "",
      sub = m.known and (#skills > 0 and table.concat(skills, ", ") or "no professions")
        or "|cffff9933professions not known yet: click Sync with app|r",
      color = m.known and { 1, 1, 1 } or { 1, 0.6, 0.3 },
      tip = m.known and { m.me and "You" or m.name, #skills > 0 and table.concat(skills, ", ") or "No professions" }
        or { m.name, "The app doesn't know this character's professions yet.",
             "Click Sync with app, wait about 30 seconds, then /reload. (Characters appear in Blizzard's data from level 10, after they log out once.)" },
    }
  end
  for _, q in pairs(ns.incoming) do
    rows[#rows + 1] = { left = "Shared by " .. (q.from or "?") .. ": " .. (q.title or ""), right = "|cff40ff40accept|r",
                        sub = "A party member shared this quest. Click to accept it.", color = { 1, 0.82, 0 },
                        tip = { q.title or "?", "Shared by " .. (q.from or "?"), "Click to accept it as your quest." },
                        onClick = function() ns.Accept(q); ns.incoming[q.id] = nil; ns.RefreshOpen() end }
  end
  page.list:Set(rows)
  if #members > 1 then
    page.info:SetText(string.format("%d in your party%s", #members, unknown > 0 and string.format(", |cffff9933%d not known to the app yet|r", unknown) or ""))
  else
    page.info:SetText("You're not in a party.")
  end
  page.info2:SetText(ns.db.settings.party and "Party plans are on: quests and routes use everyone's professions."
    or "Party plans are off: quests and routes use only your professions.")
end

ns.AddTab("party", "Party", build, refresh, 3)
ns.On("WGF_PARTY", ns.RefreshOpen)

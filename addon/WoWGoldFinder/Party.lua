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
  page.info = ns.Text(page, "GameFontHighlight")
  page.info:SetPoint("TOPLEFT", 4, -2)
  page.info:SetWidth(530)
  page.mode = ns.Button(page, "Party mode: off", 140, function()
    ns.db.settings.party = not ns.db.settings.party
    ns.RefreshOpen()
  end)
  page.mode:SetPoint("TOPRIGHT", -4, 0)
  page.sync = ns.Button(page, "Sync with app", 110, function()
    ns.Print("Saving for the app, then reloading. Wait ~30 seconds and press Load to get new party data.")
    ReloadUI()
  end)
  page.sync:SetPoint("TOPRIGHT", page.mode, "TOPLEFT", -6, 0)
  page.list = ns.List(page, 34)
  page.list:SetPoint("TOPLEFT", 0, -60)
  page.list:SetPoint("BOTTOMRIGHT", -24, 0)
end

local function refresh(page)
  page.mode:SetText(ns.db.settings.party and "Party mode: on" or "Party mode: off")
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
      left = (m.me and "You" or m.name) .. (m.level and ("  |cffaaaaaa" .. m.level .. "|r") or ""),
      right = where and where.name or "",
      sub = m.known and (#skills > 0 and table.concat(skills, ", ") or "no professions")
        or "professions not known yet: press Sync with app, wait ~30s, then /reload",
      color = m.known and { 1, 1, 1 } or { 1, 0.6, 0.3 },
    }
  end
  for _, q in pairs(ns.incoming) do
    rows[#rows + 1] = { left = "Shared by " .. (q.from or "?") .. ": " .. (q.title or ""), right = "accept",
                        color = { 1, 0.82, 0 }, onClick = function() ns.Accept(q); ns.incoming[q.id] = nil; ns.RefreshOpen() end }
  end
  page.list:Set(rows)
  page.info:SetText(#members > 1
    and string.format("%d in your party%s. Party mode plans routes and quests with everyone's professions.", #members,
      unknown > 0 and string.format(" (%d unknown to the app)", unknown) or "")
    or "Not in a party. Party mode uses the professions of everyone you group with.")
end

ns.AddTab("party", "Party", build, refresh, 3)
ns.On("WGF_PARTY", ns.RefreshOpen)

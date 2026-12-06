-- WoW Gold Finder: events, saved data, the main window and small widgets.
local ADDON, ns = ...
if not CreateFrame then return end -- loaded outside the game (tests)

-------------------------------------------------------------------------------
-- events
-------------------------------------------------------------------------------
local bus = CreateFrame("Frame")
local handlers = {}
function ns.On(event, fn)
  if not handlers[event] then
    handlers[event] = {}
    if not event:find("^WGF_") then pcall(bus.RegisterEvent, bus, event) end
  end
  table.insert(handlers[event], fn)
end
function ns.Fire(event, ...)
  for _, fn in ipairs(handlers[event] or {}) do
    local ok, err = pcall(fn, ...)
    if not ok and ns.db and ns.db.debug then print("|cffff6060WoW Gold Finder:|r " .. tostring(err)) end
  end
end
bus:SetScript("OnEvent", function(_, event, ...) ns.Fire(event, ...) end)

function ns.Print(msg)
  print("|cffffd700WoW Gold Finder:|r " .. tostring(msg))
end

-- every feature has a switch in Settings: on unless you turned it off (settings.off[key])
function ns.FeatureOn(key)
  local s = ns.db and ns.db.settings
  return not (s and s.off and s.off[key])
end
function ns.SetFeature(key, on)
  local s = ns.db.settings
  s.off = s.off or {}
  s.off[key] = (not on) and true or nil
end
-- a chat message of a kind you can switch off (Settings: Chat)
function ns.Say(kind, msg)
  if ns.FeatureOn(kind) then ns.Print(msg) end
end

ns.On("ADDON_LOADED", function(name)
  if name ~= ADDON then return end
  WoWGoldFinderDB = WoWGoldFinderDB or {}
  local db = WoWGoldFinderDB
  db.version = 1
  db.chars = db.chars or {}
  db.names = db.names or {}
  db.results = db.results or {}
  db.quests = db.quests or {}
  db.settings = db.settings or { ahPanel = true, tooltip = true, mode = "gold", party = false, share = true }
  -- the quest board: new installs rank by Return on gold; a ranking already saved (Profit per hour,
  -- the default before 1.12) stays as it is
  if db.settings.mode == nil then db.settings.mode = "gold" end
  -- your kill speed, XP and XP calibration are each character's own (1.13: an alt's fights don't
  -- change your main's numbers): the account's, saved before, go to the character played last
  local last
  for _, c in pairs(db.chars) do
    if type(c) == "table" and (not last or (c.seen or 0) > (last.seen or 0)) then last = c end
  end
  for _, k in ipairs({ "xp", "combat", "xpCal" }) do
    if db[k] ~= nil then
      if last and last[k] == nil then last[k] = db[k] end
      db[k] = nil
    end
  end
  ns.db = db
  ns.Fire("WGF_READY")
end)

-------------------------------------------------------------------------------
-- widgets
-------------------------------------------------------------------------------
local BACKDROP = {
  bgFile = "Interface\\ChatFrame\\ChatFrameBackground", edgeFile = "Interface\\Tooltips\\UI-Tooltip-Border",
  tile = true, tileSize = 16, edgeSize = 14, insets = { left = 3, right = 3, top = 3, bottom = 3 },
}

function ns.Panel(name, parent, w, h, title)
  local f = CreateFrame("Frame", name, parent or UIParent, "BackdropTemplate")
  f:SetSize(w, h)
  f:SetBackdrop(BACKDROP)
  f:SetBackdropColor(0.06, 0.06, 0.08, 0.94)
  f:SetBackdropBorderColor(0.6, 0.5, 0.2, 1)
  if title then
    f.title = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
    f.title:SetPoint("TOPLEFT", 12, -10)
    f.title:SetText(title)
  end
  return f
end

local function savePos(f, key)
  local point, _, rel, x, y = f:GetPoint()
  ns.db.settings["pos_" .. key] = { point, rel, x, y }
end

function ns.Movable(f, key)
  f:SetMovable(true)
  f:EnableMouse(true)
  f:RegisterForDrag("LeftButton")
  f:SetClampedToScreen(true)
  f:SetScript("OnDragStart", function(self) if not self.fullscreen then self:StartMoving() end end)
  f:SetScript("OnDragStop", function(self)
    if self.fullscreen then return end
    self:StopMovingOrSizing()
    savePos(self, key)
  end)
  local pos = ns.db and ns.db.settings["pos_" .. key]
  if pos then
    f:ClearAllPoints()
    f:SetPoint(pos[1], UIParent, pos[2], pos[3], pos[4])
  end
end

-- drag the grip in the bottom-right corner to resize; the size is remembered
function ns.Resizable(f, key, minW, minH, maxW, maxH)
  f:SetResizable(true)
  if f.SetResizeBounds then
    f:SetResizeBounds(minW, minH, maxW, maxH)
  elseif f.SetMinResize then
    f:SetMinResize(minW, minH)
    if f.SetMaxResize then f:SetMaxResize(maxW, maxH) end
  end
  local size = ns.db and ns.db.settings["size_" .. key]
  if type(size) == "table" and size[1] and size[2] then
    f:SetSize(math.min(maxW, math.max(minW, size[1])), math.min(maxH, math.max(minH, size[2])))
  end
  local grip = CreateFrame("Button", nil, f)
  grip.kit = "grip"
  grip:SetSize(16, 16)
  grip:SetPoint("BOTTOMRIGHT", -3, 3)
  grip:SetFrameLevel((f:GetFrameLevel() or 1) + 20)
  grip:SetNormalTexture("Interface\\ChatFrame\\UI-ChatIM-SizeGrabber-Up")
  grip:SetHighlightTexture("Interface\\ChatFrame\\UI-ChatIM-SizeGrabber-Highlight")
  grip:SetPushedTexture("Interface\\ChatFrame\\UI-ChatIM-SizeGrabber-Down")
  grip:SetScript("OnMouseDown", function(_, button)
    if button == "LeftButton" then f:StartSizing("BOTTOMRIGHT") end
  end)
  grip:SetScript("OnMouseUp", function()
    f:StopMovingOrSizing()
    ns.db.settings["size_" .. key] = { math.floor(f:GetWidth() + 0.5), math.floor(f:GetHeight() + 0.5) }
    savePos(f, key)
    ns.RefreshOpen()
  end)
  grip:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
    GameTooltip:SetText("Drag to resize", 1, 0.82, 0)
    GameTooltip:AddLine("Right-click: back to the normal size.", 0.7, 0.7, 0.7)
    GameTooltip:Show()
  end)
  grip:SetScript("OnLeave", function() GameTooltip:Hide() end)
  grip:RegisterForClicks("RightButtonUp")
  grip:SetScript("OnClick", function()
    ns.db.settings["size_" .. key] = nil
    f:SetSize(f.defaultW or minW, f.defaultH or minH)
    ns.RefreshOpen()
  end)
  -- re-lay out while dragging (lists re-fit their rows a moment after the size settles)
  local pending = false
  f:SetScript("OnSizeChanged", function()
    if f.Layout then f:Layout() end
    if pending or not C_Timer then return end
    pending = true
    C_Timer.After(0.15, function() pending = false ns.RefreshOpen() end)
  end)
  f.grip = grip
  return grip
end

function ns.CloseButton(f)
  local b = CreateFrame("Button", nil, f, "UIPanelCloseButton")
  b.kit = "close"
  b:SetPoint("TOPRIGHT", 2, 2)
  return b
end

-------------------------------------------------------------------------------
-- the kit: tones, spacing, icons and badges (docs/UI_REVIEW.md sections 2 to 4)
-------------------------------------------------------------------------------
-- one meaning per colour: pos = proven, gain, live; neg = loss, gone, error; caution = unproven,
-- likely gone, warnings, not live; info = XP, new; neutral = categories, later; accent = picked, "on it"
ns.TONE = { pos = "40ff40", neg = "ff6060", caution = "ff9933", info = "9fd0ff", neutral = "aaaaaa",
  accent = "ffd100", text = "ffffff" }
ns.SP = { 4, 8, 12, 16, 24 }
function ns.Tone(kind, text)
  return "|cff" .. (ns.TONE[kind] or ns.TONE.neutral) .. tostring(text) .. "|r"
end
function ns.ToneRGB(kind)
  local h = ns.TONE[kind] or ns.TONE.neutral
  return tonumber(h:sub(1, 2), 16) / 255, tonumber(h:sub(3, 4), 16) / 255, tonumber(h:sub(5, 6), 16) / 255
end

-- every icon the addon draws: a game atlas or file, with a fallback file, atlas or word when this
-- client doesn't have it (checked once, the first time each icon is used; see UI_REVIEW 2.4)
ns.ICONS = {
  buy = { file = "Interface\\Icons\\INV_Misc_Bag_10", word = "Buy" },
  post = { file = "Interface\\Minimap\\Tracking\\Auctioneer", word = "Post" },
  vendor = { file = "Interface\\GossipFrame\\VendorGossipIcon", word = "Vendor" },
  craft = { file = "Interface\\Minimap\\Tracking\\Profession", alt = "Interface\\Icons\\Trade_BlackSmithing" },
  gather = { file = "Interface\\Icons\\INV_Pick_02" },
  farm = { file = "Interface\\Icons\\INV_Sword_04" },
  xp = { file = "Interface\\Icons\\XP_Icon", word = "XP" },
  disenchant = { file = "Interface\\Icons\\INV_Enchant_Disenchant" },
  learn = { file = "Interface\\GossipFrame\\TrainerGossipIcon", alt = "Interface\\Icons\\INV_Misc_Book_09" },
  quest = { file = "Interface\\GossipFrame\\AvailableQuestIcon" },
  gold = { file = "Interface\\MoneyFrame\\UI-GoldIcon" },
  chart = { draw = "candles", word = "Chart" },
  watch = { atlas = "auctionhouse-icon-favorite", alt = "Interface\\TargetingFrame\\UI-RaidTargetingIcon_1" },
  watchOff = { atlas = "auctionhouse-icon-favorite-off", alt = "Interface\\TargetingFrame\\UI-RaidTargetingIcon_1", grey = true },
  alert = { atlas = "communities-icon-notification", alt = "Interface\\Icons\\Ability_Warrior_BattleShout" },
  track = { file = "Interface\\Icons\\Ability_Tracking" },
  pin = { atlas = "Waypoint-MapPin-Tracked", alt = "Interface\\Icons\\INV_Misc_Map_01" },
  share = { file = "Interface\\GossipFrame\\GossipGossipIcon", alt = "Interface\\ChatFrame\\UI-ChatIcon-Chat-Up" },
  search = { file = "Interface\\Common\\UI-Searchbox-Icon" },
  done = { file = "Interface\\RaidFrame\\ReadyCheck-Ready" },
  skip = { file = "Interface\\TimeManager\\FFButton", word = "skip" },
  abandon = { file = "Interface\\Buttons\\UI-GroupLoot-Pass-Up" },
  add = { file = "Interface\\Buttons\\UI-PlusButton-Up" },
  remove = { file = "Interface\\Buttons\\UI-MinusButton-Up" },
  read = { file = "Interface\\RaidFrame\\ReadyCheck-Ready" },
  expand = { file = "Interface\\Buttons\\UI-SpellbookIcon-NextPage-Up" },
  fullscreen = { file = "Interface\\Buttons\\UI-Panel-BiggerButton-Up", word = "Full" },
  window = { file = "Interface\\Buttons\\UI-Panel-SmallerButton-Up", word = "Window" },
  back = { file = "Interface\\Buttons\\UI-SpellbookIcon-PrevPage-Up" },
  refresh = { file = "Interface\\Buttons\\UI-RefreshButton" },
  sync = { word = "Sync" },
  scan = { file = "Interface\\Icons\\INV_Misc_Spyglass_03" },
  settings = { file = "Interface\\Icons\\INV_Misc_Gear_01", altAtlas = "QuestLog-icon-setting" },
  info = { file = "Interface\\FriendsFrame\\InformationIcon", alt = "Interface\\common\\help-i" },
  party = { file = "Interface\\FriendsFrame\\UI-Toast-FriendOnlineIcon", word = "Party" },
  live = { file = "Interface\\COMMON\\Indicator-Green", word = "live" },
  stale = { file = "Interface\\COMMON\\Indicator-Yellow", word = "not live" },
  warning = { file = "Interface\\DialogFrame\\UI-Dialog-Icon-AlertNew" },
  error = { file = "Interface\\RaidFrame\\ReadyCheck-NotReady" },
  loading = { file = "Interface\\RaidFrame\\ReadyCheck-Waiting" },
  time = { file = "Interface\\Icons\\INV_Misc_PocketWatch_01" },
  rested = { file = "Interface\\CharacterFrame\\UI-StateIcon", coords = { 0, 0.5, 0, 0.421875 }, word = "rested" },
}
local function hasAtlas(a)
  if not a or not C_Texture or not C_Texture.GetAtlasInfo then return false end
  local ok, info = pcall(C_Texture.GetAtlasInfo, a)
  return ok and info ~= nil
end
local function hasFile(f)
  if not f then return false end
  if not GetFileIDFromPath then return true end -- can't check: the High-confidence files are there
  local ok, id = pcall(GetFileIDFromPath, f)
  return not ok or id ~= nil
end
-- what to draw for an icon: {atlas =} or {file =, coords =}, or nil (use its word)
function ns.IconFor(name)
  local s = ns.ICONS[name]
  if not s then return nil end
  if s.use == nil then
    if hasAtlas(s.atlas) then s.use = { atlas = s.atlas }
    elseif hasFile(s.file) then s.use = { file = s.file, coords = s.coords }
    elseif hasFile(s.alt) then s.use = { file = s.alt }
    elseif hasAtlas(s.altAtlas) then s.use = { atlas = s.altAtlas }
    else s.use = false end
  end
  return s.use or nil, s
end

-- put an icon on a texture; false (and the texture hidden) when there's nothing to draw
function ns.SetIcon(tex, name)
  local u, s = ns.IconFor(name)
  if tex.SetDesaturated then tex:SetDesaturated(s and s.grey or false) end
  if u and u.atlas then
    tex:SetAtlas(u.atlas)
    tex:Show()
    return true
  elseif u and u.file then
    tex:SetTexture(u.file)
    local c = u.coords or (u.file:find("^Interface\\Icons\\") and { 0.08, 0.92, 0.08, 0.92 }) or { 0, 1, 0, 1 }
    tex:SetTexCoord(c[1], c[2], c[3], c[4])
    tex:Show()
    return true
  end
  tex:Hide()
  return false
end

-- an icon inside text (tooltips, rows); its word when the client has no texture for it
function ns.IconText(name, size)
  size = size or 14
  local u, s = ns.IconFor(name)
  if u and u.atlas then return string.format("|A:%s:%d:%d|a", u.atlas, size, size) end
  if u and u.file then
    if u.coords then
      local c = u.coords
      return string.format("|T%s:%d:%d:0:0:64:64:%d:%d:%d:%d|t", u.file, size, size, c[1] * 64, c[2] * 64, c[3] * 64, c[4] * 64)
    end
    return string.format("|T%s:%d:%d|t", u.file, size, size)
  end
  return s and s.word or ""
end

-- small coloured words on rows: ns.Badge("unproven"), ns.Badge("warn", "big share")
local BADGES = {
  proven = { "pos", "proven" }, unproven = { "caution", "unproven" }, gone = { "neg", "gone" },
  ["likely-gone"] = { "caution", "likely gone" }, warn = { "caution" }, new = { "info", "new" },
  live = { "pos", "live" }, active = { "accent", "on it" }, buy = { "pos" }, sell = { "caution" },
  pattern = { "neutral" }, later = { "neutral" }, kind = { "neutral" }, accept = { "accent", "accept" },
}
function ns.Badge(kind, text)
  local b = BADGES[kind] or BADGES.kind
  return ns.Tone(b[1], text or b[2] or kind)
end

-- "Horde AH" / "Alliance AH": your own faction's auction house, by name (never "home" or "mine")
function ns.FactionAH(other)
  local f = UnitFactionGroup and UnitFactionGroup("player")
  if other then f = (f == "Alliance") and "Horde" or "Alliance" end
  return (f == "Alliance" and "Alliance AH") or "Horde AH"
end
-- a house key ("home", "other", "blackwater") as a name and its colour (by faction, like the app)
function ns.HouseName(key)
  if key == "blackwater" then return "Blackwater" end
  return ns.FactionAH(key == "other")
end
local FACTION_COLOR = { Horde = { 0.984, 0.573, 0.235 }, Alliance = { 0.220, 0.741, 0.973 }, blackwater = { 0.957, 0.447, 0.714 } }
function ns.HouseColor(key)
  if key == "blackwater" then return FACTION_COLOR.blackwater end
  local name = ns.HouseName(key)
  return name:find("^Alliance") and FACTION_COLOR.Alliance or FACTION_COLOR.Horde
end

-- the click lines at the end of a row's tooltip, always in this order and wording (UI_REVIEW 4.12)
function ns.TipFooter(lines, o)
  lines.actions = o
  lines.footerAt = #lines + 1
  local grey = "|cffaaaaaa"
  if o.click then lines[#lines + 1] = grey .. "Click: " .. o.click .. "|r" end
  if o.alt ~= false and (o.alt or o.item) then lines[#lines + 1] = grey .. "Alt-click: " .. (o.alt or "price chart") .. "|r" end
  if o.shift then lines[#lines + 1] = grey .. "Shift-click: " .. o.shift .. "|r" end
  if o.right then lines[#lines + 1] = grey .. "Right-click: " .. o.right .. "|r" end
  if o.ctrl then lines[#lines + 1] = grey .. "Ctrl-click: " .. o.ctrl .. "|r" end
  return lines
end

-------------------------------------------------------------------------------
-- buttons: primary (the red Blizzard button, one per view), secondary (flat), ghost, danger
-------------------------------------------------------------------------------
local FLAT = { bgFile = "Interface\\Buttons\\WHITE8X8", edgeFile = "Interface\\Buttons\\WHITE8X8", edgeSize = 1 }
local LOOKS = {
  secondary = { bg = { 0.12, 0.12, 0.15, 1 }, edge = { 0.35, 0.35, 0.40, 1 }, font = "GameFontHighlightSmall", color = { 1, 1, 1 } },
  ghost = { font = "GameFontNormalSmall", color = { 1, 0.82, 0 } },
  danger = { bg = { 0.12, 0.12, 0.15, 1 }, edge = { 1, 0.38, 0.38, 1 }, font = "GameFontHighlightSmall", color = { 1, 0.38, 0.38 } },
}
ns.FLAT = FLAT

-- how wide a button's label is
-- how wide a text is on one line: the unbounded width where the game has it (a squeezed or cut-short
-- label still reports its whole width)
local function unbounded(fs)
  local w = fs and fs.GetUnboundedStringWidth and fs:GetUnboundedStringWidth()
  if type(w) == "number" and w > 0 then return w end
end
local function textWidth(b)
  local w = unbounded(rawget(b, "fs") or (b.GetFontString and b:GetFontString()))
  if w then return w end
  w = b.GetTextWidth and b:GetTextWidth()
  if type(w) == "number" and w > 0 then return w end
  return #(b:GetText() or "") * 7
end
local function stringWidth(fs)
  local w = unbounded(fs) or (fs and fs.GetStringWidth and fs:GetStringWidth())
  if type(w) == "number" then return w end
  return #(fs and fs:GetText() or "") * 6
end
ns.StringWidth = stringWidth

local function setButtonColor(b, r, g, bl)
  local fs = b.fs or (b.GetFontString and b:GetFontString())
  if fs then fs:SetTextColor(r, g, bl) end
end
ns.SetButtonColor = setButtonColor

-- a button as wide as its label (plus 12 px each side) unless a width is given
local function fitButton(b)
  if not b.autoW then return end
  local extra = b.padW or 24
  b:SetWidth(math.max(b.minW or 40, math.floor(textWidth(b) + extra + 0.5)))
end

-- ns.Button(parent, text, width or nil, onClick, opts): opts.kind = "primary" | "secondary" | "ghost" | "danger"
-- (or opts is just the kind), opts.tip = {"Title", "line"} or a function returning that
function ns.Button(parent, text, w, onClick, opts)
  if type(opts) == "string" then opts = { kind = opts } end
  opts = opts or {}
  local kind = opts.kind or "secondary"
  local b
  if kind == "primary" then
    b = CreateFrame("Button", nil, parent, "UIPanelButtonTemplate")
    b.kit = "button"
  else
    local look = LOOKS[kind] or LOOKS.secondary
    b = CreateFrame("Button", nil, parent, "BackdropTemplate")
    if look.bg and b.SetBackdrop then
      b:SetBackdrop(FLAT)
      b:SetBackdropColor(unpack(look.bg))
      b:SetBackdropBorderColor(unpack(look.edge))
    end
    b.look = look
    b.fs = b:CreateFontString(nil, "OVERLAY", look.font)
    b.kit = "button"
    b.fs:SetPoint("CENTER", 0, 0)
    ns.OneLine(b.fs)
    b:SetFontString(b.fs)
    b.fs:SetTextColor(unpack(look.color))
    local hl = b:CreateTexture(nil, "HIGHLIGHT")
    hl:SetAllPoints()
    hl:SetColorTexture(1, 1, 1, 0.08)
    b:SetScript("OnDisable", function(self) self.fs:SetTextColor(0.5, 0.5, 0.5) end)
    b:SetScript("OnEnable", function(self) self.fs:SetTextColor(unpack(self.textColor or self.look.color)) end)
  end
  b.kind = kind
  b:SetHeight(20)
  b:SetText(text or "")
  b.autoW = not w
  if w then b:SetWidth(w) else fitButton(b) end
  b:SetScript("OnClick", onClick)
  -- change the label (and the width, for a button sized by its label)
  function b:SetLabel(t)
    self:SetText(t)
    fitButton(self)
  end
  if opts.tip then
    b:SetScript("OnEnter", function(self)
      local lines = type(opts.tip) == "function" and opts.tip() or opts.tip
      if not lines or #lines == 0 then return end
      GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
      GameTooltip:SetText(lines[1], 1, 0.82, 0, 1, true)
      for i = 2, #lines do GameTooltip:AddLine(lines[i], 1, 1, 1, true) end
      GameTooltip:Show()
    end)
    b:SetScript("OnLeave", function() GameTooltip:Hide() end)
  end
  return b
end

-- an icon-only button (watch, alert, chart, track, share, remove, back, info): always with a tooltip
function ns.IconButton(parent, action, tip, onClick, size)
  local b = CreateFrame("Button", nil, parent)
  b.kit = "icon"
  size = size or 20
  b:SetSize(size, size)
  b.tex = b:CreateTexture(nil, "ARTWORK")
  b.tex:SetSize(size - 4, size - 4)
  b.tex:SetPoint("CENTER", 0, 0)
  b.word = b:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
  b.word:SetPoint("CENTER", 0, 0)
  b:SetHighlightTexture("Interface\\Buttons\\ButtonHilight-Square", "ADD")
  function b:SetAction(name)
    self.action = name
    if self.candles then for _, c in ipairs(self.candles) do c:Hide() end end
    local s = ns.ICONS[name]
    if s and s.draw == "candles" then
      -- the chart icon, drawn: two little candles
      self.tex:Hide()
      self.word:SetText("")
      if not self.candles then
        self.candles = {}
        local spec = { { -3, 2, 10, { 0.25, 0.85, 0.35 } }, { 3, -1, 8, { 0.95, 0.35, 0.35 } } }
        for i, c in ipairs(spec) do
          local t = self:CreateTexture(nil, "ARTWORK")
          t:SetSize(4, c[3])
          t:SetPoint("CENTER", c[1], c[2])
          t:SetColorTexture(c[4][1], c[4][2], c[4][3], 1)
          self.candles[i] = t
        end
      end
      for _, c in ipairs(self.candles) do c:Show() end
      self:SetWidth(size)
    elseif ns.SetIcon(self.tex, name) then
      self.word:SetText("")
      self:SetWidth(size)
    else
      self.word:SetText(s and s.word or name)
      self:SetWidth(math.max(size, stringWidth(self.word) + 8))
    end
  end
  b:SetAction(action)
  b.tip = tip
  b:SetScript("OnEnter", function(self)
    local t = type(self.tip) == "function" and self.tip() or self.tip
    if type(t) ~= "table" then t = { t or "" } end
    GameTooltip:SetOwner(self, "ANCHOR_TOP")
    GameTooltip:SetText(t[1] or "", 1, 0.82, 0, 1, true)
    for i = 2, #t do GameTooltip:AddLine(t[i], 1, 1, 1, true) end
    GameTooltip:Show()
  end)
  b:SetScript("OnLeave", function() GameTooltip:Hide() end)
  b:SetScript("OnClick", onClick)
  -- watch and the like: lit when on, greyed when off
  function b:SetPressed(on)
    self.pressed = on and true or false
    if self.tex.SetDesaturated then self.tex:SetDesaturated(not on) end
    self.tex:SetAlpha(on and 1 or 0.6)
  end
  return b
end

-- a view filter that's on or off (Include unproven, Thin items, Has drops): it looks pressed when on,
-- with a tick; the label never changes
function ns.ToggleButton(parent, label, get, set, tip)
  local b = ns.Button(parent, label, nil, nil)
  b.padW = 38
  b.tick = b:CreateTexture(nil, "OVERLAY")
  b.tick:SetSize(12, 12)
  b.tick:SetPoint("LEFT", 6, 0)
  ns.SetIcon(b.tick, "done")
  if b.fs then b.fs:ClearAllPoints() b.fs:SetPoint("CENTER", 7, 0) end
  b:SetLabel(label)
  function b:Update()
    local on = get() and true or false
    self.pressed = on
    self.tick:SetShown(on)
    if self.SetBackdropBorderColor then
      if on then self:SetBackdropBorderColor(1, 0.82, 0, 1) else self:SetBackdropBorderColor(0.35, 0.35, 0.40, 1) end
    end
    self.textColor = on and { 1, 1, 1 } or { 0.7, 0.7, 0.7 }
    setButtonColor(self, unpack(self.textColor))
  end
  b:SetScript("OnClick", function(self)
    set(not get())
    self:Update()
  end)
  b:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
    GameTooltip:SetText(label .. (self.pressed and ": on" or ": off"), 1, 0.82, 0)
    if tip then GameTooltip:AddLine(type(tip) == "function" and tip() or tip, 1, 1, 1, true) end
    GameTooltip:AddLine("Click: turn " .. (self.pressed and "off" or "on") .. ".", 0.67, 0.67, 0.67)
    GameTooltip:Show()
  end)
  b:SetScript("OnLeave", function() GameTooltip:Hide() end)
  b:Update()
  return b
end

-- a saved setting that's on or off: "Caption [On]"
function ns.Switch(parent, caption, get, set, tip, o)
  local f = CreateFrame("Frame", nil, parent)
  f:SetHeight(22)
  f.caption = f:CreateFontString(nil, "OVERLAY", (o and o.first) and "GameFontHighlight" or "GameFontNormal")
  f.caption:SetText(caption or "")
  f.button = ns.Button(f, "Off", 52, nil)
  if o and o.first then
    -- [On] Label: a list of switches lines up
    ns.OneLine(f.caption)
    f.caption:SetJustifyH("LEFT")
    f.button:SetPoint("LEFT", f, "LEFT", 0, 0)
    f.caption:SetPoint("LEFT", f.button, "RIGHT", 8, 0)
    f:SetWidth(60 + stringWidth(f.caption))
  else
    f.caption:SetPoint("LEFT", f, "LEFT", 0, 0)
    local cw = (caption and caption ~= "") and (stringWidth(f.caption) + 8) or 0
    f.button:SetPoint("LEFT", f, "LEFT", cw, 0)
    f:SetWidth(cw + 52)
  end
  f.button.knob = f.button:CreateTexture(nil, "ARTWORK")
  f.button.knob:SetSize(8, 12)
  function f:Update()
    local on = get() and true or false
    self.on = on
    local b = self.button
    b:SetText(on and "On" or "Off")
    b.knob:ClearAllPoints()
    if on then
      b.knob:SetPoint("RIGHT", -4, 0)
      b.knob:SetColorTexture(1, 0.82, 0, 1)
      if b.SetBackdropBorderColor then b:SetBackdropBorderColor(1, 0.82, 0, 1) end
      b.textColor = { 0.25, 1, 0.25 }
    else
      b.knob:SetPoint("LEFT", 4, 0)
      b.knob:SetColorTexture(0.45, 0.45, 0.5, 1)
      if b.SetBackdropBorderColor then b:SetBackdropBorderColor(0.35, 0.35, 0.40, 1) end
      b.textColor = { 0.7, 0.7, 0.7 }
    end
    setButtonColor(b, unpack(b.textColor))
  end
  f.button:SetScript("OnClick", function()
    set(not get())
    f:Update()
  end)
  if tip then
    local function show(self)
      GameTooltip:SetOwner(self, "ANCHOR_TOP")
      GameTooltip:SetText(caption or "", 1, 0.82, 0)
      GameTooltip:AddLine(type(tip) == "function" and tip() or tip, 1, 1, 1, true)
      GameTooltip:Show()
    end
    f.button:SetScript("OnEnter", show)
    f.button:SetScript("OnLeave", function() GameTooltip:Hide() end)
    -- [On] Label: the label hovers too
    if o and o.first then
      f:EnableMouse(true)
      f:SetScript("OnEnter", show)
      f:SetScript("OnLeave", function() GameTooltip:Hide() end)
    end
  end
  f:Update()
  return f
end

-- One line of text that never wraps: anything too long ends in "..." (hover the row for all of it).
local function oneLine(fs)
  if fs.SetWordWrap then fs:SetWordWrap(false) end
  if fs.SetNonSpaceWrap then fs:SetNonSpaceWrap(false) end
  if fs.SetMaxLines then fs:SetMaxLines(1) end
  return fs
end
ns.OneLine = oneLine

local AMOUNT_W = 96 -- the right-hand column (gold amounts)
local HEADER_H = 22 -- a section header row inside a list

-- A scrolling list: one line a row, to glance at. list:Set(rows, emptyText) with rows like
--   {left = "title", right = "+1g 20s", badge = ns.Badge("unproven"), sub = "buy 2 at 1g  -  3 sold/day",
--    icon = "quest" (a kit icon or a file id), tip = {"Title", "line", ...} or an item id, onClick = fn,
--    share = task (Shift-click and the details' "Post to party chat"), opens = true (the click opens the
--    page's own view: the item view, a creature), action = "label" (the details' button), more = {{label, fn}},
--    color = {r, g, b}, tagHelp = "what the tag means" (its hover)}
-- or a section header row: {header = "Left out", right = "3"}.
-- Glance: the row shows the title, the one number and at most one short coloured tag (the badge).
-- Hover: the tooltip has what used to be the grey second line (sub, one fact a line), the tag explained
-- and the tooltip's first block. Click: the row's details (all of it) with its actions as buttons.
local ROW_H = 24
local TAG_HELP = {
  ["unproven"] = "priced from what sellers ask: nobody may buy at that price",
  ["likely gone"] = "the cheap listings have probably sold since the app's data",
  ["gone"] = "the cheap listings are gone (checked live)",
  ["on it"] = "you're on this quest",
  ["live"] = "checked live at the auction house just now",
  ["big share"] = "you'd buy a big share of what sells",
  ["fewer left"] = "fewer cheap units left than planned (checked live)",
  ["few recorded"] = "few recorded kills: the drop rates are rough",
  ["unproven prices"] = "most of its loot is priced from what sellers ask",
  ["left out"] = "the plan left it out (why: below)",
  ["proven"] = "backed by real sales",
  ["accept"] = "shared with you: accept it as your quest",
  ["vendor it"] = "a vendor pays more than the auction house nets",
  ["new"] = "new since the app's last data",
  ["waiting"] = "the app looks them up at your next sync",
  ["not looked up"] = "their professions aren't known: Sync with app",
  ["quest"] = "a buy for a quest you're on",
  ["plan"] = "the app's plan buys it",
  ["-20%"] = "listed 20% or more under market value",
  ["under limit"] = "under your plan's or quest's price limit",
  ["undercut"] = "others list it cheaper than your auction",
}
local function colored(s) return type(s) == "string" and s:find("|c%x%x%x%x%x%x%x%x") ~= nil end
local function plain(s) return (tostring(s or ""):gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", ""):gsub("|T.-|t", ""):gsub("|A.-|a", "")) end
local function capFirst(s) return (tostring(s or ""):gsub("^(%l)", string.upper)) end
-- "start this as a quest (with waypoints)" -> "Start this as a quest"
local function actionLabel(s) return capFirst((tostring(s or ""):gsub("%s*%(.-%)", ""))) end
local function isMoney(s)
  local p = plain(s)
  return p:find("%d[gsc]$") ~= nil or p:find("%d[gsc][%s/]") ~= nil
end

-- the row's tag (its first badge, when it's a short coloured one) and the rest of its badges
local function rowTags(it)
  local tags = {}
  if it.badges then
    for _, bd in ipairs(it.badges) do tags[#tags + 1] = type(bd) == "table" and ns.Badge(bd[1], bd[2]) or ns.Badge(bd) end
  elseif it.badge and it.badge ~= "" then
    tags[1] = it.badge
  end
  local tag
  if tags[1] and colored(tags[1]) and not isMoney(tags[1]) and #plain(tags[1]) <= 18 then tag = table.remove(tags, 1) end
  return tag, tags
end

-- what used to be the row's grey second line, one fact a line, then its other badges and its tag explained
local function rowFacts(it)
  local out = {}
  local sub = it.sub
  if sub and sub ~= "" then
    for part in (sub .. "  -  "):gmatch("(.-)  %-  ") do
      if part:match("%S") then out[#out + 1] = capFirst(part) end
    end
  end
  local tag, rest = rowTags(it)
  for _, b in ipairs(rest) do if plain(b) ~= "" then out[#out + 1] = capFirst(b) end end
  if tag then
    local help = it.tagHelp or TAG_HELP[plain(tag)]
    out[#out + 1] = tag .. (help and (": " .. help) or "")
  end
  return out
end

-- the row's tooltip lines: {title, body lines (no title, no click lines), the click actions, an item id}
local function tipParts(it)
  local tip = it.tip
  if type(tip) == "function" then tip = tip() end
  if type(tip) == "number" then return it.left or "", {}, it.actions or {}, tip end
  local lines = type(tip) == "table" and tip or {}
  local stop = (lines.footerAt or (#lines + 1)) - 1
  local body = {}
  for k = 2, stop do body[#body + 1] = lines[k] end
  return lines[1] or it.header or it.left or "", body, it.actions or lines.actions or {}, nil
end

local function chartOf(it)
  return it.chartItem or it.item or (type(it.tip) == "number" and it.tip) or nil
end

-- the click lines under a row's tooltip
local function clickLines(out, it, actions, noDetails)
  local grey = "|cffaaaaaa"
  if not it.opens then
    -- (a row in a details page opens no details: its hover says it all)
    if not noDetails then out[#out + 1] = grey .. "Click: details" .. ((it.onClick or it.share) and " and actions" or "") .. "|r" end
  elseif actions.click then
    out[#out + 1] = grey .. "Click: " .. actions.click .. "|r"
  end
  if chartOf(it) and ns.OpenChart and actions.alt ~= false then out[#out + 1] = grey .. "Alt-click: " .. (actions.alt or "price chart") .. "|r" end
  if it.share and ns.FeatureOn("shareSend") then
    out[#out + 1] = grey .. "Shift-click: post it to party chat|r"
  elseif actions.shift then
    out[#out + 1] = grey .. "Shift-click: " .. actions.shift .. "|r"
  elseif it.onClick and actions.click and not it.opens then
    out[#out + 1] = grey .. "Shift-click: " .. actions.click .. " now|r"
  end
  if actions.right and it.onClick then out[#out + 1] = grey .. "Right-click: " .. actions.right .. "|r" end
  if actions.ctrl and it.onClick then out[#out + 1] = grey .. "Ctrl-click: " .. actions.ctrl .. "|r" end
end

-- hover: the title, the facts, the tooltip's first block (up to its first empty line), the click lines
-- (noDetails: a row whose plain click opens no details)
function ns.RowTip(it, noDetails)
  local title, body, actions, item = tipParts(it)
  local out = { title }
  for _, l in ipairs(rowFacts(it)) do out[#out + 1] = l end
  for _, l in ipairs(body) do
    if not l:match("%S") then break end
    out[#out + 1] = l
  end
  clickLines(out, it, actions, noDetails)
  return out, item
end

-------------------------------------------------------------------------------
-- one detail layout for every drill-down (F10), after the creature view: a header (the arrow back
-- left of the title, the actions on the right), a portrait on the left (an item's icon framed in
-- its quality colour, a creature's model, a profession, zone or task icon), short fact lines beside
-- it (the key numbers coloured, the rest grey), then sections: a heading and tidy lines (name left,
-- number right). Every detail is built from these; the item view (Chart.lua) can use them too.
-------------------------------------------------------------------------------

-- the header: [<] Title .......... [action] [action]. The actions go on the line(s) under the title
-- when there's no room beside it; a long title takes two lines. h:SetActions({widgets}),
-- h:SetTitle(text), h:Layout(width) -> the y (from the parent's top) where what's under it starts
function ns.DetailHeader(parent, onBack, backTip)
  local h = { isDetailHeader = true, parent = parent, actions = {} }
  h.back = ns.IconButton(parent, "back", backTip or { "Back", "Back to the list." }, onBack, 24)
  h.back.isBack = true
  h.title = ns.Wrap(ns.Text(parent, "GameFontNormalLarge"), 2)
  h.bar = ns.Toolbar(parent, 0)
  function h:SetTitle(t) self.title:SetText(t or "") end
  function h:SetActions(list)
    self.actions = list
    self.bar.items = {}
    for _, w in ipairs(list) do self.bar:Add(w, { right = true }) end
  end
  function h:Layout(w)
    self.back:ClearAllPoints()
    self.back:SetPoint("TOPLEFT", self.parent, "TOPLEFT", 0, 0)
    local need = 0
    for _, a in ipairs(self.actions) do
      if a:IsShown() then need = need + a:GetWidth() + self.bar.gap end
    end
    local titleW = stringWidth(self.title) + 4
    local room = w - 30 - need
    -- beside the title when it fits there whole (or keeps 200 px and a second line)
    local beside = need == 0 or room >= titleW or (room >= 200 and titleW <= 2 * room)
    self.title:ClearAllPoints()
    self.title:SetPoint("TOPLEFT", self.parent, "TOPLEFT", 30, -3)
    self.title:SetWidth(math.max(60, beside and room or (w - 30)))
    local titleH = math.max(24, (self.title.GetStringHeight and self.title:GetStringHeight() or 16) + 6)
    self.bar.top = beside and -1 or -titleH  -- (a 24 px button centred on the first line)
    local bottom = self.bar:Layout(w)
    if need == 0 then bottom = 0 end
    return math.min(-titleH, bottom) - 2
  end
  return h
end

-- the portrait (size: w x h, square by default). frame: an existing frame to frame instead (the
-- creature's model). p:SetItem(id): its icon, the border in its quality colour; p:SetIcon(kind): a
-- profession, zone or task icon (ns.ICONS); a framed model shows what the game draws
function ns.DetailPortrait(parent, w, h, frame)
  local p = frame or CreateFrame("Frame", nil, parent)
  p:SetSize(w or 72, h or w or 72)
  p.isPortrait = true
  p.bg = p.bg or p:CreateTexture(nil, "BACKGROUND")  -- (a creature model brings its own)
  p.bg:SetAllPoints()
  p.bg:SetColorTexture(1, 1, 1, 0.05)
  p.edges = {}
  for k, pt in ipairs({ { "TOPLEFT", "TOPRIGHT", 0, 2 }, { "BOTTOMLEFT", "BOTTOMRIGHT", 0, 2 },
                        { "TOPLEFT", "BOTTOMLEFT", 2, 0 }, { "TOPRIGHT", "BOTTOMRIGHT", 2, 0 } }) do
    local e = p:CreateTexture(nil, "BORDER")
    e:SetPoint(pt[1])
    e:SetPoint(pt[2])
    if pt[3] > 0 then e:SetWidth(pt[3]) else e:SetHeight(pt[4]) end
    e:SetColorTexture(0.6, 0.5, 0.2, 1)
    p.edges[k] = e
  end
  function p:SetBorder(r, g, b)
    for _, e in ipairs(self.edges) do e:SetColorTexture(r, g, b, 1) end
  end
  if frame then
    p.what = "model"
    return p
  end
  p.tex = p:CreateTexture(nil, "ARTWORK")
  p.tex:SetPoint("TOPLEFT", 4, -4)
  p.tex:SetPoint("BOTTOMRIGHT", -4, 4)
  function p:SetItem(id)
    local icon
    if id and C_Item and C_Item.GetItemIconByID then icon = C_Item.GetItemIconByID(id) end
    if not icon and id and GetItemIcon then icon = GetItemIcon(id) end
    self.tex:SetTexture(icon or "Interface\\Icons\\INV_Misc_QuestionMark")
    self.tex:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    self.tex:Show()
    local q
    if id and C_Item and C_Item.GetItemQualityByID then q = C_Item.GetItemQualityByID(id) end
    if not q and id and C_Item and C_Item.GetItemInfo then q = select(3, C_Item.GetItemInfo(id)) end
    local r, g, b = 0.62, 0.62, 0.62
    if q and GetItemQualityColor then
      local qr, qg, qb = GetItemQualityColor(q)
      if qr then r, g, b = qr, qg, qb end
    end
    self:SetBorder(r, g, b)
    self.what = "item"
    self.item = id
  end
  function p:SetIcon(kind)
    if not ns.SetIcon(self.tex, kind) then
      self.tex:SetTexture("Interface\\Icons\\INV_Misc_Coin_01")
      self.tex:SetTexCoord(0.07, 0.93, 0.07, 0.93)
      self.tex:Show()
    end
    self:SetBorder(0.6, 0.5, 0.2)
    self.what = kind or "gold"
    self.item = nil
  end
  return p
end

-- the fact lines beside the portrait: grey, one fact a line (colour the key numbers in the text)
function ns.DetailFacts(parent)
  local fs = ns.Wrap(ns.Text(parent, "GameFontHighlight"), 0)
  fs:SetTextColor(0.72, 0.72, 0.72)
  if fs.SetSpacing then fs:SetSpacing(3) end
  return fs
end

-- a section's heading ("Drops"), with what it shows on hover (tip: lines, or a function of them)
function ns.DetailHeading(parent, title, tip)
  local fs = ns.OneLine(ns.Text(parent, "GameFontNormal"))
  fs:SetText(title or "")
  if tip then fs.hover = ns.HoverTip(fs, type(tip) == "function" and tip or function() return tip end) end
  return fs
end

-- the sections under the portrait: s:Set({{title =, lines = {"a sentence" or {name, number}}}});
-- s:Layout(x, y, width) -> the y under the last line. Names wrap; numbers stay on one line.
function ns.DetailSections(parent)
  local s = { parent = parent, list = {}, pool = {}, n = {} }
  local function take(kind)
    s.pool[kind] = s.pool[kind] or {}
    s.n[kind] = (s.n[kind] or 0) + 1
    local fs = s.pool[kind][s.n[kind]]
    if not fs then
      if kind == "head" then fs = ns.DetailHeading(parent, "")
      elseif kind == "right" then
        fs = ns.OneLine(ns.Text(parent, "GameFontHighlight"))
        fs:SetJustifyH("RIGHT")
      else
        fs = ns.Wrap(ns.Text(parent, "GameFontHighlight"), 0)
        if kind == "name" then fs:SetTextColor(0.72, 0.72, 0.72) end
      end
      s.pool[kind][s.n[kind]] = fs
    end
    fs:Show()
    return fs
  end
  local function height(fs) return math.max(14, fs.GetStringHeight and fs:GetStringHeight() or 14) end
  function s:Set(sections) self.list = sections or {} end
  function s:Layout(x, y, w)
    for k in pairs(self.n) do self.n[k] = 0 end
    for i, sec in ipairs(self.list) do
      if i > 1 then y = y - 8 end
      if sec.title and sec.title ~= "" then
        local h = take("head")
        h:SetText(sec.title)
        h:ClearAllPoints()
        h:SetPoint("TOPLEFT", self.parent, "TOPLEFT", x, y)
        h:SetWidth(w)
        y = y - 18
      end
      for _, l in ipairs(sec.lines or {}) do
        if type(l) == "table" then
          local r = take("right")
          r:SetText(l[2] or "")
          -- (its whole width: a reused text still has the width of what it showed before, and the
          -- game's GetStringWidth stops there, cutting this one short with "...")
          local rw = math.ceil(stringWidth(r) + 2)
          r:ClearAllPoints()
          r:SetPoint("TOPRIGHT", self.parent, "TOPLEFT", x + w, y)
          r:SetWidth(rw)
          local nm = take("name")
          nm:SetText(l[1] or "")
          nm:ClearAllPoints()
          nm:SetPoint("TOPLEFT", self.parent, "TOPLEFT", x + 8, y)
          nm:SetWidth(math.max(40, w - 8 - rw - 12))
          y = y - math.max(height(nm), height(r)) - 3
        else
          local fs = take("line")
          fs:SetText(l)
          fs:ClearAllPoints()
          fs:SetPoint("TOPLEFT", self.parent, "TOPLEFT", x + 8, y)
          fs:SetWidth(w - 8)
          y = y - height(fs) - 3
        end
      end
    end
    for kind, list in pairs(self.pool) do
      for k = (self.n[kind] or 0) + 1, #list do list[k]:SetText("") list[k]:Hide() end
    end
    return y
  end
  return s
end

-- a tooltip's lines as tidy sections: "Name: number" lines split in two, a line ending ":" starts a
-- section with that heading, an empty line ends one
local function factSplit(line)
  local a, b = line:match("^(.-):%s+(.+)$")
  if a and b then
    local pa, pb = plain(a), plain(b)
    if #pa >= 2 and #pa <= 36 and #pb <= 24 and not pa:find("[%.!?]") then return { a, b } end
  end
  return line
end
local function sectionsOf(lines)
  local out, cur = {}, { title = "Details", lines = {} }
  local function push()
    if #cur.lines > 0 then out[#out + 1] = cur end
  end
  for _, l in ipairs(lines) do
    local p = plain(l)
    if not p:match("%S") then
      push()
      cur = { lines = {} }
    elseif p:match(":$") and #p <= 60 and not p:find("^%s") then
      push()
      cur = { title = (p:gsub(":%s*$", "")), lines = {} }
    else
      cur.lines[#cur.lines + 1] = factSplit((l:gsub("^%s+", "")))
    end
  end
  push()
  return out
end
ns.DetailSectionsOf = sectionsOf

-- a row's details that shows an item shows the item's own too, as its item view does (Chart.lua builds
-- them for both): its text under the row's facts, then Used in and Drops in under the row's sections,
-- each with its switch. DESC_LINES: the item view's most (at its full height); the rest on hover
local DESC_LINES = 3
local itemDetails = setmetatable({}, { __mode = "k" })  -- (every details view: redrawn when its item loads)

-- a line of the item's text: whole (it wraps); hover: the item's tooltip (a line of facts: what it says)
local function descLine(d, k)
  local fs = d.descLines[k]
  if not fs then
    fs = ns.Wrap(ns.Text(d.body, "GameFontHighlight"), 0)
    fs.hover = ns.HoverTip(fs, function() return fs.tip and fs.tip() end)
    local textTip = fs.hover:GetScript("OnEnter")
    fs.hover:SetScript("OnEnter", function(self)
      if not fs.itemTip then return textTip(self) end
      GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
      GameTooltip:SetItemByID(fs.itemTip)
      GameTooltip:Show()
    end)
    d.descLines[k] = fs
  end
  fs:Show()
  fs.hover:Show()
  return fs
end

-- an item section's heading (its hover: what it shows) and its rows
local function itemPart(d, k)
  local p = d.itemParts[k]
  if not p then
    p = {}
    p.head = ns.DetailHeading(d.body, "", function() return p.spec and p.spec.tip() end)
    p.rows = ns.RowBlock(d.body)
    d.itemParts[k] = p
  end
  for _, w in ipairs({ p.head, p.head.hover, p.rows }) do w:Show() end
  return p
end

-- the details (click): the shared detail layout: the header with the arrow back and the row's
-- actions as buttons, the portrait and the row's facts, then the rest of what it has in sections
local PORTRAIT = 64
local function detailsFor(page)
  if page.details then return page.details end
  local d = CreateFrame("Frame", nil, page:GetParent())
  local inset = page.detailsInset or 0
  d:SetPoint("TOPLEFT", page, "TOPLEFT", inset, 0)
  d:SetPoint("BOTTOMRIGHT", page, "BOTTOMRIGHT", -inset, inset)
  d:Hide()
  d.header = ns.DetailHeader(d, function() d:Close() end)
  d.back, d.title = d.header.back, d.header.title
  d.actions = {}
  for k = 1, 5 do
    local b = ns.Button(d, "", nil, nil, k == 1 and "primary" or "secondary")
    b:Hide()
    d.actions[k] = b
  end
  -- (the first action sits rightmost: the header lays them out from the right)
  d.header:SetActions(d.actions)
  d.scroll = CreateFrame("ScrollFrame", nil, d, "UIPanelScrollFrameTemplate")
  d.scroll.scrolls = true
  d.scroll:SetPoint("BOTTOMRIGHT", -24, 4)
  d.body = CreateFrame("Frame", nil, d.scroll)
  d.body:SetSize(10, 10)
  d.scroll:SetScrollChild(d.body)
  d.portrait = ns.DetailPortrait(d.body, PORTRAIT)
  d.portrait:SetPoint("TOPLEFT", 2, -2)
  d.facts = ns.DetailFacts(d.body)
  d.facts:SetPoint("TOPLEFT", d.portrait, "TOPRIGHT", 12, 0)
  d.text = d.facts
  d.sections = ns.DetailSections(d.body)
  d.descLines, d.itemParts, d.desc, d.itemSecs = {}, {}, {}, {}
  itemDetails[d] = true
  -- the item it shows (nil: none): its lists shown in full stay so until another item opens
  function d:SetItem(id)
    if not id then self.itemCtx = nil
    elseif not (self.itemCtx and self.itemCtx.id == id) then
      self.itemCtx = { id = id, more = {}, refresh = function()
        self:FillItem()
        if self:IsShown() then self:Layout(ns.PageWidth(page)) end
      end }
    end
    return self:FillItem()
  end
  -- the item's text and sections, each while its switch is on (Settings: Item descriptions, Used in,
  -- Drops in) -> whether there's any
  function d:FillItem()
    local ctx = self.itemCtx
    self.desc, self.itemSecs = {}, {}
    if not ctx then return false end
    if ns.ItemDescRows then self.desc = ns.ItemDescRows(ctx.id, DESC_LINES) end
    for _, spec in ipairs(ns.ItemSections or {}) do
      if ns.FeatureOn(spec.feature) then self.itemSecs[#self.itemSecs + 1] = { spec = spec, rows = spec.rows(ctx) } end
    end
    return #self.desc > 0 or #self.itemSecs > 0
  end
  function d:Layout(w)
    w = (w or ns.PageWidth(page)) - 2 * inset
    local top = self.header:Layout(w)
    self.scroll:SetPoint("TOPLEFT", self, "TOPLEFT", 0, top - 6)
    local tw = math.max(100, w - 30)
    self.body:SetWidth(tw)
    local fw = math.max(60, tw - PORTRAIT - 2 - 12 - 4)
    self.facts:SetWidth(fw)
    local fh = self.facts.GetStringHeight and self.facts:GetStringHeight() or 0
    -- the item's text under the facts, as its item view has it beside the portrait
    for k, r in ipairs(self.desc) do
      local fs = descLine(self, k)
      fs:SetWidth(fw)
      if r.isSecret then fs:SetText(r.secret) else fs:SetText(table.concat(r.parts or {}, " ")) end  -- (never compared or joined)
      fs.itemTip, fs.tip = r.itemTip, r.tip
      fs:ClearAllPoints()
      local gap = fh > 0 and 6 or 0
      fs:SetPoint("TOPLEFT", self.facts, "TOPLEFT", 0, -(fh + gap))
      fh = fh + gap + math.max(14, fs.GetStringHeight and fs:GetStringHeight() or 14)
    end
    for k = #self.desc + 1, #self.descLines do
      local fs = self.descLines[k]
      fs:SetText("")
      fs:Hide()
      fs.hover:Hide()
      fs.itemTip, fs.tip = nil, nil
    end
    local y = -(math.max(PORTRAIT, fh) + 2 + 12)
    local bottom = self.sections:Layout(2, y, tw - 6)
    -- then the item's Used in and Drops in: a heading each, its rows under it (the item view's rows)
    for k, s in ipairs(self.itemSecs) do
      local p = itemPart(self, k)
      p.spec = s.spec
      bottom = bottom - 8
      p.head:SetText(s.spec.label)
      p.head:ClearAllPoints()
      p.head:SetPoint("TOPLEFT", self.body, "TOPLEFT", 2, bottom)
      p.head:SetWidth(tw - 6)
      bottom = bottom - 20
      p.rows:ClearAllPoints()
      p.rows:SetPoint("TOPLEFT", self.body, "TOPLEFT", 2, bottom)
      bottom = bottom - p.rows:Set(s.rows, s.spec.empty, tw - 6)
    end
    for k = #self.itemSecs + 1, #self.itemParts do
      local p = self.itemParts[k]
      p.spec = nil
      for _, x in ipairs({ p.head, p.head.hover, p.rows }) do x:Hide() end
    end
    self.body:SetHeight(math.max(10, -bottom + 8))
  end
  function d:Close()
    self:Hide()
    page:Show()
    if page.OnDetails then page:OnDetails(false) end  -- (a view under them: its hint again)
    ns.RefreshOpen()
    if ns.UpdateAHPanel then ns.UpdateAHPanel() end
  end
  page.details = d
  return d
end

function ns.OpenDetails(list, it, row)
  local page = list:GetParent()
  local d = detailsFor(page)
  local title, body, actions, item = tipParts(it)
  d.item, d.row = it, row
  d.header:SetTitle(it.left and plain(title) == "" and it.left or title)
  -- the portrait: the item's icon, else the row's own icon (a profession, a zone's pick, a task)
  local id = item or chartOf(it)
  if id then d.portrait:SetItem(id) else d.portrait:SetIcon(it.icon or "gold") end
  -- the item's own (its text, Used in, Drops in), after the row's: the row's item, or the one a row that
  -- isn't an item is about (detailItem: what a craft makes)
  local own = d:SetItem((id and tonumber(id)) or tonumber(it.detailItem or ""))
  -- beside it: the row's number, then its facts (what used to be its grey line, its tags)
  local facts = {}
  if it.right and plain(it.right) ~= "" then facts[1] = it.right end
  for _, l in ipairs(rowFacts(it)) do facts[#facts + 1] = l end
  if #facts == 0 and #body == 0 and not own then facts[1] = "Nothing more to show." end
  d.facts:SetText(table.concat(facts, "\n"))
  d.sections:Set(sectionsOf(body))
  -- the actions: the click's own (primary), Buy or Post (AuctionHouse.lua), post to party, the
  -- right-click's, more, the price chart
  local acts = {}
  local label = it.action or (actions.click and actionLabel(actions.click))
  if it.onClick and label then
    acts[#acts + 1] = { label, function()
      it.onClick(row, "LeftButton")
      d:Close()
    end }
  end
  local tasks = ns.main and (page == ns.main.pages.quests or page == ns.main.pages.deals)  -- (a task's next buy)
  local trade = ns.TradeFor and ns.TradeFor(it, tasks)
  if trade then acts[#acts + 1] = { trade.kind == "post" and "Post" or "Buy", trade = trade } end
  if it.share and ns.ShareQuest then acts[#acts + 1] = { "Post to party chat", function() ns.ShareQuest(it.share) end } end
  if actions.right and it.onClick then
    acts[#acts + 1] = { actionLabel(actions.right), function()
      it.onClick(row, "RightButton")
      d:Close()
    end }
  end
  for _, m in ipairs(it.more or {}) do acts[#acts + 1] = { m[1], m[2] } end
  local chartId = chartOf(it)
  if chartId and ns.OpenChart then acts[#acts + 1] = { "Price chart", function() ns.OpenChart(ns.ChartKey(chartId)) end } end
  for k, b in ipairs(d.actions) do
    local a = acts[k]
    b:SetShown(a ~= nil)
    if b.trade and ns.BindTrade then ns.BindTrade(b, nil) end
    if a and a.trade then
      -- Buy / Post: its label follows the auction house (Buy 20 -> Confirm: 20 for 4g 10s)
      ns.BindTrade(b, a.trade, function() if d:IsShown() then d:Layout(ns.PageWidth(page)) end end)
    elseif a then
      b:SetLabel(a[1])
      b:SetScript("OnClick", a[2])
    end
  end
  d.acts = acts
  page:Hide()
  d:Show()
  if page.OnDetails then page:OnDetails(true) end  -- (a view under them: the hint says what shows)
  d:Layout(ns.PageWidth(page))
  return d
end

-- the game loaded an item an open details view shows (its type, its text): drawn again with it
local function itemLoaded(id, ok)
  if ok == false then return end
  for d in pairs(itemDetails) do
    if d:IsShown() and d.itemCtx and d.itemCtx.id == id then d.itemCtx.refresh() end
  end
end
ns.On("GET_ITEM_INFO_RECEIVED", itemLoaded)
ns.On("ITEM_DATA_LOAD_RESULT", itemLoaded)

-- the details of every page are closed when another tab opens. A view inside the page (a
-- creature's) with details of its own open (a drop's) goes back to that view.
function ns.CloseDetails(page)
  if not page then return end
  local closed
  local view = page.detailFrame
  if view and view.details and view.details:IsShown() then
    view.details:Hide()
    view:Show()
    if view.OnDetails then view:OnDetails(false) end
    closed = true
  end
  if page.details and page.details:IsShown() then
    page.details:Hide()
    page:Show()
    closed = true
  end
  return closed
end

-- a list row's click and hover (ns.List's, and ns.RowBlock's): onDetails(it, row) opens a row's details
-- on a plain click when it has nothing of its own to open (nil: its hover says it all)
local function rowScripts(onDetails)
  local function onClick(row, button)
    local it = row.data
    if not it or it.header then return end
    button = button or "LeftButton"
    local chartId = chartOf(it)
    if chartId and ns.OpenChart and ns.ChartModifierDown and ns.ChartModifierDown() then ns.OpenChart(ns.ChartKey(chartId)) return end
    local shift = IsShiftKeyDown and IsShiftKeyDown()
    if shift and button ~= "RightButton" and it.share and ns.ShareQuest and ns.FeatureOn("shareSend") then ns.ShareQuest(it.share) return end
    local plainClick = button ~= "RightButton" and not shift and not (IsControlKeyDown and IsControlKeyDown())
    if plainClick and not it.opens then
      if onDetails then onDetails(it, row) end
      return
    end
    if it.onClick then it.onClick(row, button) end
  end
  local function onEnter(r)
    local it = r.data
    if not it or it.header or not ns.FeatureOn("rowTips") then return end
    local lines, item = ns.RowTip(it, not onDetails)
    GameTooltip:SetOwner(r, "ANCHOR_RIGHT")
    if item then
      GameTooltip:SetItemByID(item)
      for k = 2, #lines do GameTooltip:AddLine(lines[k], 1, 1, 1, true) end
    else
      GameTooltip:SetText(lines[1] or "", 1, 0.82, 0, 1, true)
      for k = 2, #lines do GameTooltip:AddLine(lines[k], 1, 1, 1, true) end
    end
    GameTooltip:Show()
  end
  return onClick, onEnter
end

-- a list's rows, laid from the top at width w in content (owner.rows: built once, reused): an icon, the
-- title, at most one tag, one number; -> the height they take
local function layRows(owner, content, items, w, onClick, onEnter)
  local y = 0
  for i, it in ipairs(items) do
    local row = owner.rows[i]
    if not row then
      row = CreateFrame("Button", nil, content)
      row.kit = "row"
      row:SetHeight(ROW_H)
      row:RegisterForClicks("LeftButtonUp", "RightButtonUp")
      row.hl = row:CreateTexture(nil, "HIGHLIGHT")
      row.hl:SetAllPoints()
      row.hl:SetColorTexture(1, 1, 1, 0.07)
      row.stripe = row:CreateTexture(nil, "BACKGROUND")
      row.stripe:SetAllPoints()
      row.icon = row:CreateTexture(nil, "ARTWORK")
      row.icon:SetSize(16, 16)
      row.icon:SetPoint("LEFT", 6, 0)
      row.left = oneLine(row:CreateFontString(nil, "OVERLAY", "GameFontHighlight"))
      row.left:SetJustifyH("LEFT")
      row.right = oneLine(row:CreateFontString(nil, "OVERLAY", "GameFontHighlight"))
      row.right:SetPoint("RIGHT", -6, 0)
      row.right:SetJustifyH("RIGHT")
      row.badge = oneLine(row:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall"))
      row.badge:SetPoint("RIGHT", row.right, "LEFT", -8, 0)
      row.badge:SetJustifyH("RIGHT")
      row.line = row:CreateTexture(nil, "ARTWORK")
      row.line:SetHeight(1)
      row.line:SetPoint("BOTTOMLEFT", 4, 2)
      row.line:SetPoint("BOTTOMRIGHT", -4, 2)
      row.line:SetColorTexture(0.3, 0.3, 0.35, 1)
      row:SetScript("OnEnter", onEnter)
      row:SetScript("OnLeave", function() GameTooltip:Hide() end)
      row:SetScript("OnClick", onClick)
      owner.rows[i] = row
    end
    local h = it.header and HEADER_H or ROW_H
    row:ClearAllPoints()
    row:SetPoint("TOPLEFT", 0, -y)
    row:SetWidth(w)
    row:SetHeight(h)
    y = y + h
    row.data = it
    row.tip = it.tip
    row.isHeader = it.header and true or false
    local hasIcon = false
    if it.icon and not it.header then
      if type(it.icon) == "number" then
        row.icon:SetTexture(it.icon)
        row.icon:SetTexCoord(0.08, 0.92, 0.08, 0.92)
        row.icon:Show()
        hasIcon = true
      else
        hasIcon = ns.SetIcon(row.icon, it.icon)
      end
    else
      row.icon:Hide()
    end
    row.left:ClearAllPoints()
    row.left:SetPoint("LEFT", hasIcon and 26 or 6, 0)
    row.left:SetFontObject(it.header and "GameFontNormal" or "GameFontHighlight")
    row.line:SetShown(it.header and true or false)
    row.hl:SetShown(not it.header)
    row.stripe:SetColorTexture(1, 1, 1, (not it.header and i % 2 == 0) and 0.03 or 0)
    -- the number is as wide as it is (at least AMOUNT_W, at most a third of the row), the tag as
    -- wide as it is (at most a quarter); the title gets the rest and ends in "..." when it's longer
    local function column(fs, text, least, most)
      fs:SetWidth(math.max(least, 1))
      fs:SetText(text)
      if text == "" then return 0 end
      return math.floor(math.min(math.max(least, stringWidth(fs) + 2), math.max(least, most)))
    end
    local rw = column(row.right, it.right or "", AMOUNT_W, w / 3)
    row.right:SetWidth(math.max(rw, 1))
    local tag = not it.header and rowTags(it) or nil
    local tw = column(row.badge, tag or "", 0, w / 4)
    row.badge:SetWidth(math.max(tw, 1))
    row.badge:SetShown(tw > 0)
    local lw = w - rw - (tw > 0 and tw + 8 or 0) - 18 - (hasIcon and 20 or 0)
    row.left:SetWidth(lw)
    row.left:SetText(it.header or it.left or "")
    local c = it.color
    if it.header then row.left:SetTextColor(1, 0.82, 0)
    elseif c then row.left:SetTextColor(c[1], c[2], c[3]) else row.left:SetTextColor(1, 1, 1) end
    row:Show()
  end
  for i = #items + 1, #owner.rows do owner.rows[i]:Hide() end
  return y
end

function ns.List(parent, rowHeight)
  local scroll = CreateFrame("ScrollFrame", nil, parent, "UIPanelScrollFrameTemplate")
  local content = CreateFrame("Frame", nil, scroll)
  content:SetSize(10, 10)
  scroll:SetScrollChild(content)
  scroll.rows = {}
  scroll.empty = scroll:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
  scroll.empty:SetPoint("TOPLEFT", 8, -12)
  scroll.empty:SetPoint("TOPRIGHT", -8, -12)
  scroll.empty:SetJustifyH("LEFT")
  scroll.empty:SetJustifyV("TOP")
  -- emptyText: a string, or {title =, body =, tone =} (STATES.md wording, the kit's look)
  local function emptyString(e)
    if type(e) ~= "table" then return e or "Nothing here right now." end
    local t = ns.Tone(e.tone or "accent", e.title or "")
    if e.body and e.body ~= "" then t = t .. "\n|cffcccccc" .. e.body .. "|r" end
    return t
  end
  local onClick, onEnter = rowScripts(function(it, row) ns.OpenDetails(scroll, it, row) end)
  -- the empty state's one-click fix ({fix = {label, onClick}}): a button under its words
  scroll.fix = ns.Button(scroll, "", nil, function(b) if b.run then b.run() end end)
  scroll.fix:SetPoint("TOPLEFT", scroll.empty, "BOTTOMLEFT", 0, -8)
  scroll.fix:Hide()
  function scroll:Set(items, emptyText)
    local w = math.max(200, self:GetWidth() - 4)
    content:SetWidth(w)
    self.empty:SetText(#items == 0 and emptyString(emptyText) or "")
    self.empty:SetShown(#items == 0)
    local fix = #items == 0 and type(emptyText) == "table" and emptyText.fix or nil
    if fix then
      self.fix:SetLabel(fix[1])
      self.fix.run = function() fix[2]() ns.RefreshOpen() end
    end
    self.fix:SetShown(fix and true or false)
    local y = layRows(self, content, items, w, onClick, onEnter)
    content:SetHeight(math.max(10, y))
  end
  return scroll
end

-- a list's rows in a page that scrolls itself (a row's details: the item's Used in and Drops in): the
-- same rows, click and hover as ns.List's, without a scroll of their own. b:Set(items, emptyText, w)
-- -> its height. A row with nothing of its own to open shows its hover only (no details in details)
function ns.RowBlock(parent)
  local b = CreateFrame("Frame", nil, parent)
  b.isRowBlock = true
  b.rows = {}
  b:SetSize(10, 10)
  b.empty = ns.Wrap(ns.Text(b, "GameFontHighlight"), 0)
  b.empty:SetPoint("TOPLEFT", 8, -4)
  local onClick, onEnter = rowScripts(nil)
  function b:Set(items, emptyText, w)
    self:SetWidth(w)
    local none = #items == 0
    self.empty:SetText(none and (emptyText or "") or "")
    self.empty:SetWidth(math.max(40, w - 16))
    self.empty:SetShown(none)
    local y = layRows(self, self, items, w, onClick, onEnter)
    if none then y = 4 + math.max(14, self.empty.GetStringHeight and self.empty:GetStringHeight() or 14) + 4 end
    self:SetHeight(math.max(1, y))
    return y
  end
  return b
end

-- "6,011" (a count with thousands separators)
function ns.Thousands(n)
  local s = tostring(math.floor(n or 0))
  local out = s:reverse():gsub("(%d%d%d)", "%1,"):reverse()
  return (out:gsub("^,", ""))
end

-- Pages for a list longer than one page: "< 81–160 of 6,011 >" under it, shown only when there's
-- more than one page; hovering the numbers gives the page (and o.more(): what else to say). The
-- page is kept per list (key) while you switch tabs, and goes back to 1 when the list's filters
-- change (the sig passed to Slice). list: the ns.List it pages; at: {x, y} of the list's bottom
-- right corner without the pager (it moves up while the pager shows).
function ns.Pager(parent, list, key, size, at, o)
  o = o or {}
  local p = CreateFrame("Frame", nil, parent)
  p:SetHeight(20)
  local x, y = at and at[1] or -24, at and at[2] or 18
  p:SetPoint("BOTTOMLEFT", 2, y)
  p:SetPoint("BOTTOMRIGHT", x, y)
  p.size = size
  local function state()
    local s = ns.db.settings
    s.pages = s.pages or {}
    s.pages[key] = s.pages[key] or { page = 1 }
    return s.pages[key]
  end
  local function go(d)
    local st = state()
    st.page = math.max(1, math.min(p.pages or 1, st.page + d))
    ns.RefreshOpen()
  end
  p.prev = ns.Button(p, "<", 26, function() go(-1) end, { tip = { "Previous page" } })
  p.prev:SetPoint("LEFT", 0, 0)
  p.text = oneLine(p:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall"))
  p.text:SetPoint("LEFT", p.prev, "RIGHT", 8, 0)
  p.next = ns.Button(p, ">", 26, function() go(1) end, { tip = { "Next page" } })
  p.next:SetPoint("LEFT", p.text, "RIGHT", 8, 0)
  p.hover = ns.HoverTip(p.text, function()
    local out = { string.format("Page %d of %d", state().page, p.pages or 1),
                  string.format("%d a page. The arrows step through them.", size) }
    if o.more then
      local m = o.more()
      if m then out[#out + 1] = m end
    end
    return out
  end)
  p:Hide()
  -- n rows in all; sig: the filters, sort, search and level they were picked with. -> the first
  -- and last row to show on this page
  function p:Slice(n, sig)
    local st = state()
    sig = tostring(sig or "")
    if st.sig ~= sig then st.sig, st.page = sig, 1 end
    self.pages = math.max(1, math.ceil(n / size))
    st.page = math.max(1, math.min(st.page, self.pages))
    local first, last = (st.page - 1) * size + 1, math.min(n, st.page * size)
    local many = self.pages > 1
    self:SetShown(many)
    if many then
      self.text:SetText(string.format("%s–%s of %s", ns.Thousands(first), ns.Thousands(last), ns.Thousands(n)))
      self.prev:SetEnabled(st.page > 1)
      self.next:SetEnabled(st.page < self.pages)
    end
    list:SetPoint("BOTTOMRIGHT", x, many and (y + 26) or y)
    return first, last
  end
  return p
end

-- A labelled choice: "Rank by: [A|B|C]", drawn as one segmented control. The picked option has white
-- text and a gold underline; the others are grey. Every option stays clickable ("grey" never means
-- "unavailable"). options: {{value =, label =, tip =}}; get() returns the current value; set(v) changes
-- it. No caption (nil or "") for a tab's section switch. buttonWidth caps each option's width.
function ns.Choice(parent, caption, options, get, set, buttonWidth)
  local f = CreateFrame("Frame", nil, parent)
  f.caption = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  f.caption:SetText(caption or "")
  f.buttons = {}
  f:SetHeight(22)
  f.caption:SetPoint("LEFT", f, "LEFT", 0, 0)
  f.capW = (caption and caption ~= "") and (stringWidth(f.caption) + 8) or 0
  f.seg = CreateFrame("Frame", nil, f, "BackdropTemplate")
  f.seg:SetHeight(22)
  f.seg:SetPoint("LEFT", f, "LEFT", f.capW, 0)
  if f.seg.SetBackdrop then
    f.seg:SetBackdrop(FLAT)
    f.seg:SetBackdropColor(0.08, 0.08, 0.10, 1)
    f.seg:SetBackdropBorderColor(0.30, 0.30, 0.35, 1)
  end
  f.maxBW = buttonWidth
  for _, o in ipairs(options) do
    local b = CreateFrame("Button", nil, f)
    b.kit = "choice"
    b:SetHeight(20)
    b.fs = oneLine(b:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall"))
    b.fs:SetPoint("LEFT", 4, 0)
    b.fs:SetPoint("RIGHT", -4, 0)
    b:SetFontString(b.fs)
    b:SetText(o.label)
    b.line = b:CreateTexture(nil, "OVERLAY")
    b.line:SetHeight(2)
    b.line:SetPoint("BOTTOMLEFT", 2, 0)
    b.line:SetPoint("BOTTOMRIGHT", -2, 0)
    b.line:SetColorTexture(1, 0.82, 0, 1)
    b.bg = b:CreateTexture(nil, "BACKGROUND")
    b.bg:SetAllPoints()
    b.bg:SetColorTexture(1, 1, 1, 0.06)
    local hl = b:CreateTexture(nil, "HIGHLIGHT")
    hl:SetAllPoints()
    hl:SetColorTexture(1, 1, 1, 0.08)
    b:SetScript("OnClick", function()
      set(o.value)
      f:Update()
    end)
    if o.tip then
      b:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_TOP")
        GameTooltip:SetText(self:GetText() or o.label, 1, 0.82, 0)
        GameTooltip:AddLine(o.tip, 1, 1, 1, true)
        GameTooltip:Show()
      end)
      b:SetScript("OnLeave", function() GameTooltip:Hide() end)
    end
    b.value = o.value
    f.buttons[#f.buttons + 1] = b
  end
  -- lay the options out: each as wide as its label (capped), narrower in a narrow window so the
  -- whole choice fits in maxW. Returns the width it takes.
  function f:FitWidth(maxW)
    self.lastMax = maxW
    local nat, tight, total, tightTotal = {}, {}, self.capW + 2, self.capW + 2
    for i, b in ipairs(self.buttons) do
      local tw = textWidth(b)
      nat[i] = math.floor(math.min(self.maxBW or 999, tw + 20) + 0.5)
      tight[i] = math.floor(math.min(nat[i], tw + 10) + 0.5)
      total, tightTotal = total + nat[i], tightTotal + tight[i]
    end
    local widths = nat
    if maxW and total > maxW then widths = tight end
    local x = 1
    for i, b in ipairs(self.buttons) do
      b:SetWidth(widths[i])
      b:ClearAllPoints()
      b:SetPoint("LEFT", self, "LEFT", self.capW + x, 0)
      x = x + widths[i]
    end
    self.seg:SetWidth(x + 1)
    self:SetWidth(self.capW + x + 1)
    return self.capW + x + 1
  end
  -- change one option's label, e.g. "Left out (4)"
  function f:SetLabel(value, text)
    for _, b in ipairs(self.buttons) do
      if b.value == value and b:GetText() ~= text then
        b:SetText(text)
        self:FitWidth(self.lastMax)
      end
    end
  end
  function f:Update()
    local cur = get()
    for _, b in ipairs(self.buttons) do
      local on = b.value == cur
      b.line:SetShown(on)
      b.bg:SetShown(on)
      if on then setButtonColor(b, 1, 1, 1) else setButtonColor(b, 0.62, 0.62, 0.62) end
    end
  end
  f:FitWidth(nil)
  f:Update()
  return f
end

-- A text box with a caption (every text box: one look): "Gold: [____]". Enter and Escape leave it;
-- tip: its hover ({title, line} or a line, titled by the caption)
function ns.TextBox(parent, caption, width, tip)
  local label = ns.Text(parent, "GameFontNormal")
  label:SetText(caption or "")
  local box = CreateFrame("EditBox", nil, parent, "InputBoxTemplate")
  box.kit = "textbox"
  box:SetSize(width or 150, 20)
  box:SetPoint("LEFT", label, "RIGHT", (caption and caption ~= "") and 10 or 4, 0)
  box:SetAutoFocus(false)
  box.label = label
  box:SetScript("OnEscapePressed", function(self) self:ClearFocus() end)
  box:SetScript("OnEnterPressed", function(self) self:ClearFocus() end)
  if tip then
    box:SetScript("OnEnter", function(self)
      local t = type(tip) == "table" and tip or { ((caption or ""):gsub(":$", "")), tip }
      GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
      GameTooltip:SetText(t[1], 1, 0.82, 0)
      for i = 2, #t do GameTooltip:AddLine(t[i], 1, 1, 1, true) end
      GameTooltip:Show()
    end)
    box:SetScript("OnLeave", function() GameTooltip:Hide() end)
  end
  return box
end

-- A search box: "Find: [______]". onChange(text) runs as you type; Escape clears it.
function ns.SearchBox(parent, caption, width, onChange)
  local box = ns.TextBox(parent, caption, width or 150)
  box.isSearch = true
  box:SetScript("OnTextChanged", function(self, user) if user then onChange(self:GetText() or "") end end)
  box:SetScript("OnEscapePressed", function(self) self:SetText("") self:ClearFocus() onChange("") end)
  box:SetScript("OnEnterPressed", function(self) self:ClearFocus() end)
  return box
end

-- One button that steps through options on each click (right-click goes back): for pickers
-- with many values (creature type, zone, pattern, sort). options: {{value =, label =}}.
-- It's as wide as its longest option unless a width is given.
function ns.Cycle(parent, caption, options, get, set, width)
  local f = CreateFrame("Frame", nil, parent)
  f:SetHeight(22)
  f.caption = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  f.caption:SetText(caption or "")
  f.caption:SetPoint("LEFT", f, "LEFT", 0, 0)
  local cw = caption and caption ~= "" and (stringWidth(f.caption) + 6) or 0
  f.options = options
  f.button = ns.Button(f, "", width or 120, nil)
  f.button:SetPoint("LEFT", f, "LEFT", cw, 0)
  f.button:RegisterForClicks("LeftButtonUp", "RightButtonUp")
  if f.button.fs then f.button.fs:ClearAllPoints() f.button.fs:SetPoint("LEFT", 8, 0) f.button.fs:SetPoint("RIGHT", -16, 0) end
  -- reads as a menu: a small arrow turned downwards
  f.button.arrow = f.button:CreateTexture(nil, "OVERLAY")
  f.button.arrow:SetSize(12, 12)
  f.button.arrow:SetPoint("RIGHT", -3, 0)
  if ns.SetIcon(f.button.arrow, "expand") and f.button.arrow.SetRotation then f.button.arrow:SetRotation(-math.pi / 2) end
  local function fit()
    local w = width
    if not w then
      local widest = 0
      for _, o in ipairs(f.options) do
        f.button:SetText(o.label)
        widest = math.max(widest, textWidth(f.button))
      end
      w = math.floor(widest + 34 + 0.5)
    end
    f.button:SetWidth(w)
    f:SetWidth(cw + w)
  end
  local function index()
    local cur = get()
    for i, o in ipairs(f.options) do if o.value == cur then return i end end
    return 1
  end
  f.button:SetScript("OnClick", function(_, button)
    local n = #f.options
    if n == 0 then return end
    local i = index() + (button == "RightButton" and -1 or 1)
    if i > n then i = 1 elseif i < 1 then i = n end
    set(f.options[i].value)
    f:Update()
  end)
  f.button:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_TOP")
    GameTooltip:SetText((caption and caption ~= "") and caption:gsub(":$", "") or (f.tipTitle or "Choose"), 1, 0.82, 0)
    -- what it does (f.tipLines: a function -> lines), then the values
    for _, l in ipairs(f.tipLines and f.tipLines() or {}) do GameTooltip:AddLine(l, 1, 1, 1, true) end
    local cur = index()
    for i, o in ipairs(f.options) do
      if i == cur then GameTooltip:AddLine("> " .. o.label, 1, 1, 1) else GameTooltip:AddLine("   " .. o.label, 0.67, 0.67, 0.67) end
      if i >= 20 and #f.options > 21 then GameTooltip:AddLine(string.format("   ... and %d more", #f.options - 20), 0.67, 0.67, 0.67) break end
    end
    GameTooltip:AddLine("Click: next. Right-click: previous.", 0.67, 0.67, 0.67)
    GameTooltip:Show()
  end)
  f.button:SetScript("OnLeave", function() GameTooltip:Hide() end)
  function f:SetOptions(opts)
    self.options = opts
    fit()
    self:Update()
  end
  function f:Update()
    local o = self.options[index()]
    self.button:SetText(o and o.label or "-")
  end
  fit()
  f:Update()
  return f
end

-- Hovering a region shows more: getLines() -> {"Title", "line", ...} (or nil: no tooltip).
-- a text that takes a second (or third) line when it doesn't fit, instead of being cut short
function ns.Wrap(fs, maxLines)
  if fs.SetWordWrap then fs:SetWordWrap(true) end
  if fs.SetMaxLines then fs:SetMaxLines(maxLines or 3) end
  return fs
end

-- the lines of text under a page's toolbar (y = its bottom), each under the one before, then the
-- list under the last: a line that takes two lines in a narrow window moves what's below it down
function ns.Stack(parent, y, lines, list)
  local prev
  for _, fs in ipairs(lines) do
    fs:ClearAllPoints()
    if prev then
      fs:SetPoint("TOPLEFT", prev, "BOTTOMLEFT", 0, -4)
      fs:SetPoint("TOPRIGHT", prev, "BOTTOMRIGHT", 0, -4)
    else
      fs:SetPoint("TOPLEFT", parent, "TOPLEFT", 2, y - 4)
      fs:SetPoint("TOPRIGHT", parent, "TOPRIGHT", -2, y - 4)
    end
    prev = fs
  end
  if list then
    if prev then list:SetPoint("TOPLEFT", prev, "BOTTOMLEFT", -2, -4)
    else list:SetPoint("TOPLEFT", parent, "TOPLEFT", 0, y - 2) end
  end
  return prev
end

function ns.HoverTip(region, getLines)
  local h = CreateFrame("Frame", nil, region:GetParent())
  h:SetPoint("TOPLEFT", region, "TOPLEFT", 0, 2)
  h:SetPoint("BOTTOMRIGHT", region, "BOTTOMRIGHT", 0, -2)
  h:EnableMouse(true)
  h:SetScript("OnEnter", function(self)
    local lines = getLines()
    if not lines or #lines == 0 then return end
    GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
    GameTooltip:SetText(lines[1], 1, 0.82, 0, 1, true)
    for i = 2, #lines do GameTooltip:AddLine(lines[i], 1, 1, 1, true) end
    GameTooltip:Show()
  end)
  h:SetScript("OnLeave", function() GameTooltip:Hide() end)
  h.getLines = getLines
  return h
end

-- the info icon: hover for the help text (UI_REVIEW 4.6, hover only)
function ns.InfoButton(parent, title, getLines)
  local b = ns.IconButton(parent, "info", function()
    local out = { title }
    for _, l in ipairs((type(getLines) == "function" and getLines() or getLines) or {}) do out[#out + 1] = l end
    return out
  end, nil, 18)
  return b
end

-- a grey hint line at the bottom of a page; hovering it shows all of it (it's cut short in a
-- narrow window), plus more lines from more() when given
-- the "Shift-click: post to party" parts of a hint, only while posting to party is on
local HINTS = {}
local function shareless(t)
  if not t or ns.FeatureOn("shareSend") then return t end
  t = t:gsub(" ?Shift%-click: post to party%.", ""):gsub(" ?Shift%-click: post it to party chat%.", "")
  return t
end
local function shareLines(m)
  if ns.FeatureOn("shareSend") or type(m) ~= "table" then return m end
  local out = {}
  for _, l in ipairs(m) do
    local s = shareless(l)
    if s ~= "" then out[#out + 1] = s end
  end
  return out
end
function ns.Hint(parent, text, more)
  local fs = parent:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
  if fs.SetWordWrap then fs:SetWordWrap(true) end
  if fs.SetMaxLines then fs:SetMaxLines(3) end
  fs:SetPoint("BOTTOMLEFT", 2, 0)
  fs:SetPoint("BOTTOMRIGHT", -10, 0)  -- (clear of the window's resize grip)
  fs:SetJustifyH("LEFT")
  fs.raw = text or ""
  fs:SetText(shareless(fs.raw))
  fs.more = more
  fs.hover = ns.HoverTip(fs, function()
    local out = { "How this tab works", fs:GetText() or "" }
    local m = fs.more
    if type(m) == "function" then m = m() end
    for _, l in ipairs(shareLines(m) or {}) do out[#out + 1] = l end
    return out
  end)
  -- a short hint, and what its hover adds
  function fs:SetHint(t, m)
    self.raw = t or ""
    self:SetText(shareless(self.raw))
    self.more = m
  end
  -- (again, after a switch changed)
  function fs:Sync() self:SetText(shareless(self.raw)) end
  HINTS[#HINTS + 1] = fs
  return fs
end
function ns.SyncHints() for _, h in ipairs(HINTS) do h:Sync() end end

-- A section header inside a page: title, a grey meta line and an optional info icon, with a thin line
-- underneath (24 px). head:SetMeta(text); anchor what follows to head (BOTTOMLEFT).
function ns.SectionHeader(parent, text, opts)
  opts = opts or {}
  local f = CreateFrame("Frame", nil, parent)
  f:SetHeight(24)
  f.title = oneLine(f:CreateFontString(nil, "OVERLAY", "GameFontNormal"))
  f.title:SetPoint("LEFT", 0, 1)
  f.title:SetText(text or "")
  f.meta = oneLine(f:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall"))
  f.meta:SetJustifyH("LEFT")
  if opts.help then
    f.info = ns.InfoButton(f, text, opts.help)
    f.info:SetPoint("LEFT", f.title, "RIGHT", 4, 0)
    f.meta:SetPoint("LEFT", f.info, "RIGHT", 6, 0)
  else
    f.meta:SetPoint("LEFT", f.title, "RIGHT", 8, 0)
  end
  f.meta:SetPoint("RIGHT", f, "RIGHT", 0, 0)
  f.line = f:CreateTexture(nil, "ARTWORK")
  f.line:SetHeight(1)
  f.line:SetPoint("BOTTOMLEFT", 0, 0)
  f.line:SetPoint("BOTTOMRIGHT", 0, 0)
  f.line:SetColorTexture(0.3, 0.3, 0.35, 1)
  function f:SetTitle(t) self.title:SetText(t) end
  function f:SetMeta(t) self.meta:SetText(t or "") end
  f:SetMeta(opts.meta)
  return f
end

-- Controls in reading order that wrap to a new 26 px line when the next one doesn't fit
-- (UI_REVIEW 4.10). tb:Add(widget, {right = true, newLine = true, anchor = region, width = fn})
-- then tb:Layout(width); tb.bottom is where the content below starts.
function ns.Toolbar(parent, top)
  local tb = { parent = parent, top = top or 0, items = {}, bottom = top or 0, lineH = 26, gap = 8 }
  function tb:Add(widget, o)
    o = o or {}
    o.widget = widget
    -- a text box is placed by its label, and is as wide as both
    if widget.isSearch and not o.anchor then o.anchor = widget.label end
    self.items[#self.items + 1] = o
    return widget
  end
  local function shown(o)
    if o.shown then return o.shown() end
    local w = o.widget
    if w.IsShown then return w:IsShown() and true or false end
    return true
  end
  local function width(o)
    if o.width then return o.width() end
    local w = o.widget
    if w.isSearch then
      local gap = (w.label:GetText() or "") ~= "" and 10 or 4
      return stringWidth(w.label) + gap + w:GetWidth()
    end
    if o.text then return stringWidth(w) end
    return w:GetWidth()
  end
  function tb:Layout(W)
    W = W or self.width or 600
    self.width = W
    local line, left, right = 0, 0, W
    local used = false
    for _, o in ipairs(self.items) do
      local w = o.widget
      if shown(o) then
        local fit = rawget(w, "FitWidth")  -- (a choice; plain frames have none)
        if fit then fit(w, W) end
        local ww = width(o)
        if (o.newLine and used) then line, left, right, used = line + 1, 0, W, false end
        if o.right then
          if used and right - ww < left then line, left, right = line + 1, 0, W end
          o.x = right - ww
          right = o.x - self.gap
        else
          -- a column to line up with (o.at), when there's room for it
          if o.at and used and left < o.at and o.at + ww <= right then left = o.at end
          if used and left + ww > right then
            -- a choice can squeeze onto what's left of the line (its labels still whole); if not, it
            -- wraps to a line of its own, at its full width
            local squeezed = fit and right - left >= ww * 0.75 and fit(w, right - left)
            if squeezed and squeezed <= right - left then
              ww = squeezed
            else
              if fit then ww = fit(w, W) end
              line, left, right = line + 1, 0, W
            end
          end
          o.x = left
          left = o.x + ww + self.gap
        end
        used = true
        o.line = line
        local a = o.anchor or w
        a:ClearAllPoints()
        a:SetPoint("LEFT", self.parent, "TOPLEFT", o.x, self.top - line * self.lineH - 11)
      end
    end
    self.lines = used and (line + 1) or 0
    self.bottom = self.top - self.lines * self.lineH
    return self.bottom
  end
  return tb
end

-- a page's width (pages are laid out from the main window's width; see ns.Main)
function ns.PageWidth(page)
  return page.pw or (page.GetWidth and page:GetWidth()) or 600
end

function ns.Text(parent, template)
  local fs = parent:CreateFontString(nil, "OVERLAY", template or "GameFontHighlightSmall")
  fs:SetJustifyH("LEFT")
  fs:SetJustifyV("TOP")
  return fs
end

-- item name (may be nil until the client has seen the item)
function ns.ItemName(id)
  if not id then return "?" end
  local name
  if C_Item and C_Item.GetItemNameByID then name = C_Item.GetItemNameByID(id) end
  if not name and C_Item and C_Item.GetItemInfo then name = C_Item.GetItemInfo(id) end
  if not name and GetItemInfo then name = GetItemInfo(id) end
  if not name and C_Item and C_Item.RequestLoadItemDataByID then pcall(C_Item.RequestLoadItemDataByID, id) end
  if not name then
    local d, b = WoWGoldFinderData, WoWGoldFinderBestiary
    name = (d and d.names and d.names[id]) or (type(b) == "table" and b.names and b.names[id]) or nil
  end
  return name or ("item " .. id)
end

-- a small bar chart of prices (oldest left). chart:Set(values) or chart:Set(nil) to clear.
function ns.Spark(parent, height)
  local f = CreateFrame("Frame", nil, parent)
  f:SetHeight(height or 120)
  f.bg = f:CreateTexture(nil, "BACKGROUND")
  f.bg:SetAllPoints()
  f.bg:SetColorTexture(1, 1, 1, 0.04)
  f.bars = {}
  f.hi = ns.OneLine(f:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall"))
  f.hi:SetPoint("TOPLEFT", 4, -2)
  f.lo = ns.OneLine(f:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall"))
  f.lo:SetPoint("BOTTOMLEFT", 4, 2)
  function f:Set(values)
    for _, b in ipairs(self.bars) do b:Hide() end
    self.hi:SetText("")
    self.lo:SetText("")
    if not values or #values < 2 then return end
    local lo, hi = math.huge, -math.huge
    for _, v in ipairs(values) do lo, hi = math.min(lo, v), math.max(hi, v) end
    local w, h = self:GetWidth(), self:GetHeight()
    if not w or w <= 0 then w = 400 end
    local n = #values
    local bw = math.max(2, (w - 8) / n - 2)
    local span = math.max(1, hi - lo)
    for i, v in ipairs(values) do
      local b = self.bars[i]
      if not b then
        b = self:CreateTexture(nil, "ARTWORK")
        self.bars[i] = b
      end
      local bh = math.max(2, (h - 28) * (0.15 + 0.85 * (v - lo) / span))
      b:SetSize(bw, bh)
      b:ClearAllPoints()
      b:SetPoint("BOTTOMLEFT", 4 + (i - 1) * (bw + 2), 14)
      if i == n then b:SetColorTexture(0.25, 1, 0.25, 0.9) else b:SetColorTexture(1, 0.82, 0, 0.7) end
      b:Show()
    end
    self.hi:SetText("high " .. ns.Money(hi))
    self.lo:SetText("low " .. ns.Money(lo) .. "   (green: now)")
  end
  return f
end

-- what a vendor pays for one (from the game: 0 = vendors won't buy it), or nil if unknown yet
function ns.VendorPrice(id)
  if not id or not C_Item or not C_Item.GetItemInfo then return nil end
  local name, _, _, _, _, _, _, _, _, _, sell = C_Item.GetItemInfo(id)
  if not name then return nil end
  return sell or 0
end

function ns.Count(id)
  if C_Item and C_Item.GetItemCount then return C_Item.GetItemCount(id, true) or 0 end
  if GetItemCount then return GetItemCount(id, true) or 0 end
  return 0
end

-------------------------------------------------------------------------------
-- main window: tabs registered by the other files (Quests, Gathering, Party, Help)
-------------------------------------------------------------------------------
ns.tabs = {}
function ns.AddTab(key, label, build, refresh, order)
  table.insert(ns.tabs, { key = key, label = label, build = build, refresh = refresh, order = order or (#ns.tabs + 2) })
  table.sort(ns.tabs, function(a, b) return a.order < b.order end)
end

-- the header button: "Reload prices" away from the auction house (it reloads your interface to load
-- the app's newest), "Scan" at it (live prices)
function ns.UpdateRefreshButton()
  local f = ns.main
  if not f then return end
  f.refresh:SetLabel((ns.AtAH and ns.AtAH()) and "Scan" or "Reload prices")
end

-- flat tabs: small gold labels, the open one white with a gold line under it (UI_REVIEW 4.9)
local function tabButton(parent, label)
  local b = CreateFrame("Button", nil, parent)
  b.kit = "tab"
  b:SetHeight(20)
  b.fs = oneLine(b:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall"))
  b.fs:SetPoint("LEFT", 2, 1)
  b.fs:SetPoint("RIGHT", -2, 1)
  b:SetFontString(b.fs)
  b:SetText(label)
  b.line = b:CreateTexture(nil, "OVERLAY")
  b.line:SetHeight(2)
  b.line:SetPoint("BOTTOMLEFT", 4, -1)
  b.line:SetPoint("BOTTOMRIGHT", -4, -1)
  b.line:SetColorTexture(1, 0.82, 0, 1)
  b.line:Hide()
  local hl = b:CreateTexture(nil, "HIGHLIGHT")
  hl:SetAllPoints()
  hl:SetColorTexture(1, 1, 1, 0.06)
  function b:SetSelected(on)
    self.selected = on
    self.line:SetShown(on)
    if on then setButtonColor(self, 1, 1, 1) else setButtonColor(self, 1, 0.82, 0) end
  end
  return b
end

local MIN_W, MIN_H, MAX_W, MAX_H = 620, 480, 1400, 1100

function ns.Main()
  if ns.main then return ns.main end
  local f = ns.Panel("WoWGoldFinderMain", UIParent, 700, 580, "WoW Gold Finder")
  f.defaultW, f.defaultH = 700, 580
  f:SetPoint("CENTER")
  f:SetFrameStrata("HIGH")
  ns.Movable(f, "main")
  ns.CloseButton(f)
  table.insert(UISpecialFrames, "WoWGoldFinderMain")
  f.refresh = ns.Button(f, "Reload prices", nil, function() if ns.Refresh then ns.Refresh() else ReloadUI() end end, "primary")
  f.refresh:SetPoint("TOPRIGHT", -34, -8)
  f.refresh:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
    if ns.AtAH and ns.AtAH() then
      GameTooltip:SetText("Scan", 1, 0.82, 0)
      local wait = ns.FullScanWait and ns.FullScanWait() or 0
      if wait <= 0 then
        GameTooltip:AddLine("Scans the whole auction house for live prices (a few seconds). Tasks whose "
          .. "cheap listings are gone disappear. Blizzard allows one full scan every 15 minutes.", 1, 1, 1, true)
      else
        GameTooltip:AddLine(string.format("Next full scan allowed in %d min. Until then this checks just "
          .. "the items your tasks would buy (a few seconds).", math.ceil(wait / 60)), 1, 1, 1, true)
      end
    else
      GameTooltip:SetText("Reload prices", 1, 0.82, 0)
      GameTooltip:AddLine("Loads the app's newest prices: reloads your interface (about 5 seconds). "
        .. "The app gets new prices from Blizzard every hour.", 1, 1, 1, true)
      GameTooltip:AddLine("At an auction house this button scans live prices instead.", 0.7, 0.7, 0.7, true)
    end
    GameTooltip:Show()
  end)
  f.refresh:SetScript("OnLeave", function() GameTooltip:Hide() end)
  -- fullscreen: the window fills the screen and back (also /wgf full); remembered across /reload
  f.full = ns.IconButton(f, "fullscreen", function()
    return f.fullscreen and { "Back to the window", "The window goes back to the size and place it had. (/wgf full)" }
      or { "Fullscreen", "The window fills the screen; everything lays itself out again. Click again (or /wgf full) to go back." }
  end, function() ns.SetFullscreen(not f.fullscreen) end, 22)
  f.full:SetPoint("RIGHT", f.refresh, "LEFT", -6, 0)
  f.age = ns.OneLine(ns.Text(f, "GameFontDisableSmall"))
  f.age:SetPoint("RIGHT", f.full, "LEFT", -8, 0)
  f.age:SetJustifyH("RIGHT")
  -- hover the dates: where the prices come from, which days, how many snapshots
  f.ageHover = CreateFrame("Frame", nil, f)
  f.ageHover:SetPoint("TOPLEFT", f.age, "TOPLEFT", 0, 4)
  f.ageHover:SetPoint("BOTTOMRIGHT", f.age, "BOTTOMRIGHT", 0, -4)
  f.ageHover:EnableMouse(true)
  f.ageHover:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
    for i, l in ipairs(ns.RangeLines()) do
      if i == 1 then GameTooltip:SetText(l, 1, 0.82, 0) else GameTooltip:AddLine(l, 1, 1, 1, true) end
    end
    GameTooltip:Show()
  end)
  f.ageHover:SetScript("OnLeave", function() GameTooltip:Hide() end)
  f.ageHover:SetScript("OnMouseUp", function()
    if ns.PricesOld() and not (ns.AtAH and ns.AtAH()) and ns.Refresh then ns.Refresh() end
  end)
  -- a thin line under the tabs
  f.tabLine = f:CreateTexture(nil, "ARTWORK")
  f.tabLine:SetHeight(1)
  f.tabLine:SetPoint("TOPLEFT", 12, -53)
  f.tabLine:SetPoint("TOPRIGHT", -12, -53)
  f.tabLine:SetColorTexture(0.3, 0.3, 0.35, 1)
  f.pages, f.buttons = {}, {}
  for _, tab in ipairs(ns.tabs) do
    local label = tab.label
    if tab.key == "settings" then
      local icon = ns.IconText("settings", 12)
      if icon:find("^|") then label = icon .. " " .. label end
    end
    local b = tabButton(f, label)
    b.labels = { label, tab.label }  -- with its icon, and without (for a narrow tab)
    b:SetScript("OnClick", function() ns.ShowTab(tab.key) end)
    f.buttons[tab.key] = b
    local page = CreateFrame("Frame", nil, f)
    page:SetPoint("TOPLEFT", 12, -62)
    page:SetPoint("BOTTOMRIGHT", -12, 12)
    page:Hide()
    tab.build(page)
    -- the list ends above the hint (which takes a second line in a narrow window)
    if page.hint and page.list then page.list:SetPoint("BOTTOMRIGHT", page.hint, "TOPRIGHT", -22, 4) end
    f.pages[tab.key] = page
  end
  -- tabs share the width (they shrink when the window is narrow)
  function f:Layout()
    local n = #ns.tabs
    local bw = math.min(118, math.floor((self:GetWidth() - 24 - (n - 1) * 2) / n))
    for i, tab in ipairs(ns.tabs) do
      local b = self.buttons[tab.key]
      b:SetWidth(bw)
      b:SetText(b.labels[1])
      if stringWidth(b.fs) > bw - 4 then b:SetText(b.labels[2]) end
      b:ClearAllPoints()
      b:SetPoint("TOPLEFT", 12 + (i - 1) * (bw + 2), -32)
    end
    -- pages lay their controls out again (toolbars wrap so nothing overlaps in a narrow window)
    local pw = self:GetWidth() - 24
    for _, tab in ipairs(ns.tabs) do
      local page = self.pages[tab.key]
      page.pw = pw
      page.ph = self:GetHeight() - 74
      if page.Layout then page:Layout(pw) end
      if page.details and page.details:IsShown() then page.details:Layout(pw) end
    end
  end
  ns.Resizable(f, "main", 620, 480, MAX_W, MAX_H)
  ns.main = f
  if ns.db.settings.fullscreen then ns.SetFullscreen(true) else f:Layout() end
  f:Hide()
  return f
end

-- fullscreen: the main window fills the screen (a small margin round it) and goes back to the size
-- and place it had; remembered across /reload. The resize grip is hidden and dragging does nothing
-- while it fills the screen; Esc still closes it.
local FULL_MARGIN = 12
function ns.SetFullscreen(on)
  local f = ns.Main()
  on = on and true or false
  ns.db.settings.fullscreen = on or nil
  f.fullscreen = on
  if on then
    if not f.windowed then f.windowed = { f:GetWidth(), f:GetHeight() } end
    local w = math.max(MIN_W, math.floor((UIParent:GetWidth() or 0) - 2 * FULL_MARGIN))
    local h = math.max(MIN_H, math.floor((UIParent:GetHeight() or 0) - 2 * FULL_MARGIN))
    if f.SetResizeBounds then f:SetResizeBounds(MIN_W, MIN_H, math.max(w, MAX_W), math.max(h, MAX_H)) end
    f:ClearAllPoints()
    f:SetPoint("CENTER", UIParent, "CENTER", 0, 0)
    f:SetSize(w, h)
    if f.grip then f.grip:Hide() end
  else
    if f.SetResizeBounds then f:SetResizeBounds(MIN_W, MIN_H, MAX_W, MAX_H) end
    -- the size it had (or the one you saved by dragging, or the normal size)
    local size = f.windowed or ns.db.settings.size_main
    f.windowed = nil
    local w, h = f.defaultW, f.defaultH
    if type(size) == "table" and size[1] and size[2] then
      w, h = math.min(MAX_W, math.max(MIN_W, size[1])), math.min(MAX_H, math.max(MIN_H, size[2]))
    end
    f:ClearAllPoints()
    local pos = ns.db.settings.pos_main
    if pos then f:SetPoint(pos[1], UIParent, pos[2], pos[3], pos[4]) else f:SetPoint("CENTER") end
    f:SetSize(w, h)
    if f.grip then f.grip:Show() end
  end
  f.full:SetAction(on and "window" or "fullscreen")
  f:Layout()
  ns.RefreshOpen()
end
-- a new screen size or UI scale: fill the new screen
local function refit() if ns.main and ns.main.fullscreen then ns.SetFullscreen(true) end end
ns.On("DISPLAY_SIZE_CHANGED", refit)
ns.On("UI_SCALE_CHANGED", refit)

function ns.ShowTab(key)
  local f = ns.Main()
  for _, tab in ipairs(ns.tabs) do ns.CloseDetails(f.pages[tab.key]) end
  for _, tab in ipairs(ns.tabs) do
    local on = tab.key == key
    f.pages[tab.key]:SetShown(on)
    f.buttons[tab.key]:SetSelected(on)
    if on and tab.refresh then tab.refresh(f.pages[tab.key]) end
  end
  if key == "quests" and ns.AutoLiveCheck and ns.FeatureOn("autoScan") then ns.AutoLiveCheck() end
  if not ns.HasData() then
    f.age:SetText("|cffff6060No data from the app|r")
  else
    -- old prices: one click on the note loads the app's newest (the same as Reload prices)
    local old = ns.PricesOld() and not (ns.AtAH and ns.AtAH())
    f.age:SetText((ns.RangeText() or "") .. (old and "  |cff40ff40Update|r" or ""))
  end
  ns.UpdateRefreshButton()
  ns.db.settings.tab = key
  f:Show()
end
ns.On("AUCTION_HOUSE_SHOW", function() ns.UpdateRefreshButton() end)
ns.On("AUCTION_HOUSE_CLOSED", function() if C_Timer then C_Timer.After(0.1, ns.UpdateRefreshButton) else ns.UpdateRefreshButton() end end)

function ns.Toggle(key)
  local f = ns.Main()
  if f:IsShown() and (not key or ns.db.settings.tab == key) then f:Hide() else ns.ShowTab(key or ns.db.settings.tab or "quests") end
end

function ns.RefreshOpen()
  local f = ns.main
  if not f or not f:IsShown() then return end
  ns.SyncHints()
  for _, tab in ipairs(ns.tabs) do
    if f.pages[tab.key]:IsShown() and tab.refresh then tab.refresh(f.pages[tab.key]) end
  end
end

-------------------------------------------------------------------------------
-- minimap button and slash commands
-------------------------------------------------------------------------------
-- the coin on the minimap: sits on the outer ring (not over the map) and can be dragged around it
local function placeMinimapButton(b)
  local angle = math.rad(ns.db.settings.minimapAngle or 135)
  local r = (Minimap:GetWidth() or 140) / 2 + 12
  b:ClearAllPoints()
  b:SetPoint("CENTER", Minimap, "CENTER", math.cos(angle) * r, math.sin(angle) * r)
end

ns.On("WGF_READY", function()
  local b = CreateFrame("Button", "WoWGoldFinderMinimapButton", Minimap)
  b:SetSize(31, 31)
  b:SetFrameStrata("MEDIUM")
  b:SetFrameLevel(8)
  b:RegisterForClicks("LeftButtonUp", "RightButtonUp")
  b:RegisterForDrag("LeftButton")
  local icon = b:CreateTexture(nil, "ARTWORK")
  icon:SetTexture("Interface\\Icons\\INV_Misc_Coin_01")
  icon:SetSize(19, 19)
  icon:SetPoint("CENTER", 0, 1)
  local border = b:CreateTexture(nil, "OVERLAY")
  border:SetTexture("Interface\\Minimap\\MiniMap-TrackingBorder")
  border:SetSize(53, 53)
  border:SetPoint("TOPLEFT")
  b:SetHighlightTexture("Interface\\Minimap\\UI-Minimap-ZoomButton-Highlight")
  placeMinimapButton(b)
  b:SetScript("OnDragStart", function(self)
    self:SetScript("OnUpdate", function()
      local mx, my = Minimap:GetCenter()
      local cx, cy = GetCursorPosition()
      local scale = Minimap:GetEffectiveScale()
      if mx and cx then
        ns.db.settings.minimapAngle = math.deg(math.atan2(cy / scale - my, cx / scale - mx))
        placeMinimapButton(self)
      end
    end)
  end)
  b:SetScript("OnDragStop", function(self) self:SetScript("OnUpdate", nil) end)
  b:SetScript("OnClick", function() ns.Toggle() end)
  b:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_LEFT")
    GameTooltip:SetText("WoW Gold Finder")
    local names = {}
    for _, tab in ipairs(ns.tabs) do names[#names + 1] = tab.label end
    GameTooltip:AddLine("Click: open the window (" .. table.concat(names, ", ") .. ")", 1, 1, 1, true)
    GameTooltip:AddLine("Drag: move this button around the map", 0.7, 0.7, 0.7)
    GameTooltip:AddLine("/wgf help for all commands", 0.7, 0.7, 0.7)
    GameTooltip:Show()
  end)
  b:SetScript("OnLeave", function() GameTooltip:Hide() end)
  b:SetShown(not ns.db.settings.hideMinimap)
  ns.minimap = b
end)

-- /wgf <tab>: every tab has a command (and a short one)
local TAB_COMMANDS = {
  plan = "quests", quests = "quests", q = "quests", deals = "deals", d = "deals", crafting = "crafting", craft = "crafting",
  c = "crafting", gathering = "gathering", gather = "gathering", g = "gathering", farming = "farming", farm = "farming",
  f = "farming", enemies = "bestiary", e = "bestiary", mobs = "bestiary", market = "market", m = "market",
  party = "party", p = "party", settings = "settings", s = "settings",
}
ns.TAB_COMMANDS = TAB_COMMANDS
function ns.HelpText()
  return "/wgf opens the window. Tabs: /wgf plan, deals, crafting, gather, farming, enemies, market, party, settings "
    .. "(or their first letter). Also: /wgf chart <item> (or Alt-click any item), /wgf ah (AH panel on/off), "
    .. "/wgf tooltip (prices in tooltips on/off), /wgf minimap (button on/off), /wgf full (fullscreen on/off), "
    .. "/wgf mail (pin the nearest mailbox), "
    .. "/wgf sync (save for the app: reloads)."
end

SLASH_WOWGOLDFINDER1 = "/wgf"
SLASH_WOWGOLDFINDER2 = "/goldfinder"
SlashCmdList.WOWGOLDFINDER = function(msg)
  local raw = (msg or ""):gsub("^%s+", ""):gsub("%s+$", "")
  msg = raw:lower()
  if msg:find("^chart") then msg = "chart " .. raw:gsub("^%S+%s*", "") end
  if msg == "" then ns.Toggle()
  elseif TAB_COMMANDS[msg] then ns.Toggle(TAB_COMMANDS[msg])
  elseif msg == "ah" then
    ns.db.settings.ahPanel = not ns.db.settings.ahPanel
    ns.Print("auction house panel " .. (ns.db.settings.ahPanel and "on" or "off"))
    if ns.UpdateAHPanel then ns.UpdateAHPanel() end
  elseif msg == "tooltip" then
    ns.db.settings.tooltip = not ns.db.settings.tooltip
    ns.Print("tooltip prices " .. (ns.db.settings.tooltip and "on" or "off"))
  elseif msg == "minimap" then
    ns.db.settings.hideMinimap = not ns.db.settings.hideMinimap
    if ns.minimap then ns.minimap:SetShown(not ns.db.settings.hideMinimap) end
  elseif msg:find("^chart") then
    local arg = msg:gsub("^chart%s*", "")
    local id = tonumber(arg:match("item:(%d+)") or arg:match("^(%d+)$") or "")
    if id and ns.OpenChart then ns.OpenChart(ns.ChartKey(id)) else ns.Print("/wgf chart <item id or shift-clicked link>, or Alt-click any item.") end
  elseif msg == "full" or msg == "fullscreen" then
    ns.SetFullscreen(not ns.Main().fullscreen)
    ns.ShowTab(ns.db.settings.tab or "quests")
  elseif msg == "mail" or msg == "mailbox" then
    if ns.PinMailbox then ns.PinMailbox() end
  elseif msg == "sync" then
    ns.Print("saving for the app...")
    ReloadUI()
  else
    ns.Print(ns.HelpText())
  end
end

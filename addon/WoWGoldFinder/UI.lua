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

ns.On("ADDON_LOADED", function(name)
  if name ~= ADDON then return end
  WoWGoldFinderDB = WoWGoldFinderDB or {}
  local db = WoWGoldFinderDB
  db.version = 1
  db.chars = db.chars or {}
  db.names = db.names or {}
  db.results = db.results or {}
  db.quests = db.quests or {}
  db.settings = db.settings or { ahPanel = true, tooltip = true, mode = "hour", party = false, share = true }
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

function ns.Movable(f, key)
  f:SetMovable(true)
  f:EnableMouse(true)
  f:RegisterForDrag("LeftButton")
  f:SetClampedToScreen(true)
  f:SetScript("OnDragStart", f.StartMoving)
  f:SetScript("OnDragStop", function(self)
    self:StopMovingOrSizing()
    local point, _, rel, x, y = self:GetPoint()
    ns.db.settings["pos_" .. key] = { point, rel, x, y }
  end)
  local pos = ns.db and ns.db.settings["pos_" .. key]
  if pos then
    f:ClearAllPoints()
    f:SetPoint(pos[1], UIParent, pos[2], pos[3], pos[4])
  end
end

function ns.CloseButton(f)
  local b = CreateFrame("Button", nil, f, "UIPanelCloseButton")
  b:SetPoint("TOPRIGHT", 2, 2)
  return b
end

function ns.Button(parent, text, w, onClick)
  local b = CreateFrame("Button", nil, parent, "UIPanelButtonTemplate")
  b:SetSize(w or 90, 20)
  b:SetText(text)
  b:SetScript("OnClick", onClick)
  return b
end

-- a scrolling list of clickable rows: list:Set({{left=, right=, sub=, onClick=, tip=, color={r,g,b}}})
function ns.List(parent, rowHeight)
  rowHeight = rowHeight or 30
  local scroll = CreateFrame("ScrollFrame", nil, parent, "UIPanelScrollFrameTemplate")
  local content = CreateFrame("Frame", nil, scroll)
  content:SetSize(10, 10)
  scroll:SetScrollChild(content)
  scroll.rows = {}
  function scroll:Set(items)
    local w = self:GetWidth() - 4
    content:SetWidth(w)
    for i, it in ipairs(items) do
      local row = self.rows[i]
      if not row then
        row = CreateFrame("Button", nil, content)
        row:SetHeight(rowHeight)
        row.hl = row:CreateTexture(nil, "HIGHLIGHT")
        row.hl:SetAllPoints()
        row.hl:SetColorTexture(1, 1, 1, 0.06)
        row.left = row:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
        row.left:SetPoint("TOPLEFT", 4, -3)
        row.left:SetJustifyH("LEFT")
        row.right = row:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
        row.right:SetPoint("TOPRIGHT", -4, -3)
        row.right:SetJustifyH("RIGHT")
        row.sub = row:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
        row.sub:SetPoint("TOPLEFT", row.left, "BOTTOMLEFT", 0, -2)
        row.sub:SetJustifyH("LEFT")
        row:SetScript("OnEnter", function(r)
          if r.tip then
            GameTooltip:SetOwner(r, "ANCHOR_RIGHT")
            if type(r.tip) == "number" then GameTooltip:SetItemByID(r.tip) else GameTooltip:SetText(r.tip, 1, 1, 1, 1, true) end
            GameTooltip:Show()
          end
        end)
        row:SetScript("OnLeave", function() GameTooltip:Hide() end)
        self.rows[i] = row
      end
      row:ClearAllPoints()
      row:SetPoint("TOPLEFT", 0, -(i - 1) * rowHeight)
      row:SetWidth(w)
      row.left:SetWidth(w * 0.68)
      row.left:SetText(it.left or "")
      row.right:SetText(it.right or "")
      row.sub:SetWidth(w - 8)
      row.sub:SetText(it.sub or "")
      local c = it.color
      if c then row.left:SetTextColor(c[1], c[2], c[3]) else row.left:SetTextColor(1, 1, 1) end
      row.tip = it.tip
      row:SetScript("OnClick", it.onClick)
      row:Show()
    end
    for i = #items + 1, #self.rows do self.rows[i]:Hide() end
    content:SetHeight(math.max(10, #items * rowHeight))
  end
  return scroll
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
  return name or ("item " .. id)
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

function ns.Main()
  if ns.main then return ns.main end
  local f = ns.Panel("WoWGoldFinderMain", UIParent, 560, 470, "WoW Gold Finder")
  f:SetPoint("CENTER")
  f:SetFrameStrata("HIGH")
  ns.Movable(f, "main")
  ns.CloseButton(f)
  table.insert(UISpecialFrames, "WoWGoldFinderMain")
  f.age = ns.Text(f, "GameFontDisableSmall")
  f.age:SetPoint("TOPRIGHT", -32, -12)
  f.pages, f.buttons = {}, {}
  for i, tab in ipairs(ns.tabs) do
    local b = ns.Button(f, tab.label, 104, function() ns.ShowTab(tab.key) end)
    b:SetPoint("TOPLEFT", 10 + (i - 1) * 108, -30)
    f.buttons[tab.key] = b
    local page = CreateFrame("Frame", nil, f)
    page:SetPoint("TOPLEFT", 10, -56)
    page:SetPoint("BOTTOMRIGHT", -10, 10)
    page:Hide()
    tab.build(page)
    f.pages[tab.key] = page
  end
  f:Hide()
  ns.main = f
  return f
end

function ns.ShowTab(key)
  local f = ns.Main()
  for _, tab in ipairs(ns.tabs) do
    local on = tab.key == key
    f.pages[tab.key]:SetShown(on)
    f.buttons[tab.key]:SetEnabled(not on)
    if on and tab.refresh then tab.refresh(f.pages[tab.key]) end
  end
  local age = ns.DataAgeHours()
  if not ns.HasData() then
    f.age:SetText("|cffff6060No data from the app yet|r")
  elseif age then
    f.age:SetText(string.format("prices %s old%s", ns.Hours(age), age > 3 and " - /reload for newer" or ""))
  end
  ns.db.settings.tab = key
  f:Show()
end

function ns.Toggle(key)
  local f = ns.Main()
  if f:IsShown() and (not key or ns.db.settings.tab == key) then f:Hide() else ns.ShowTab(key or ns.db.settings.tab or "quests") end
end

function ns.RefreshOpen()
  local f = ns.main
  if not f or not f:IsShown() then return end
  for _, tab in ipairs(ns.tabs) do
    if f.pages[tab.key]:IsShown() and tab.refresh then tab.refresh(f.pages[tab.key]) end
  end
end

-------------------------------------------------------------------------------
-- minimap button and slash commands
-------------------------------------------------------------------------------
ns.On("WGF_READY", function()
  local b = CreateFrame("Button", "WoWGoldFinderMinimapButton", Minimap)
  b:SetSize(28, 28)
  b:SetFrameStrata("MEDIUM")
  local icon = b:CreateTexture(nil, "ARTWORK")
  icon:SetTexture("Interface\\Icons\\INV_Misc_Coin_01")
  icon:SetSize(20, 20)
  icon:SetPoint("CENTER")
  local border = b:CreateTexture(nil, "OVERLAY")
  border:SetTexture("Interface\\Minimap\\MiniMap-TrackingBorder")
  border:SetSize(52, 52)
  border:SetPoint("TOPLEFT")
  b:SetHighlightTexture("Interface\\Minimap\\UI-Minimap-ZoomButton-Highlight")
  local angle = math.rad(ns.db.settings.minimapAngle or 200)
  b:SetPoint("CENTER", Minimap, "CENTER", math.cos(angle) * 80, math.sin(angle) * 80)
  b:SetScript("OnClick", function() ns.Toggle() end)
  b:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_LEFT")
    GameTooltip:SetText("WoW Gold Finder")
    GameTooltip:AddLine("Click: quests, gathering and party", 1, 1, 1)
    GameTooltip:AddLine("/wgf help for commands", 0.7, 0.7, 0.7)
    GameTooltip:Show()
  end)
  b:SetScript("OnLeave", function() GameTooltip:Hide() end)
  b:SetShown(not ns.db.settings.hideMinimap)
  ns.minimap = b
end)

SLASH_WOWGOLDFINDER1 = "/wgf"
SLASH_WOWGOLDFINDER2 = "/goldfinder"
SlashCmdList.WOWGOLDFINDER = function(msg)
  msg = (msg or ""):lower():gsub("^%s+", ""):gsub("%s+$", "")
  if msg == "" then ns.Toggle()
  elseif msg == "quests" or msg == "q" then ns.Toggle("quests")
  elseif msg == "gather" or msg == "g" then ns.Toggle("gathering")
  elseif msg == "party" or msg == "p" then ns.Toggle("party")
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
  elseif msg == "sync" then
    ns.Print("saving for the app...")
    ReloadUI()
  else
    ns.Print("/wgf (window), /wgf quests, /wgf gather, /wgf party, /wgf ah (AH panel on/off), /wgf tooltip, /wgf minimap, /wgf sync (save + reload)")
  end
end

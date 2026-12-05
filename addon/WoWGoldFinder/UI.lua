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

local function savePos(f, key)
  local point, _, rel, x, y = f:GetPoint()
  ns.db.settings["pos_" .. key] = { point, rel, x, y }
end

function ns.Movable(f, key)
  f:SetMovable(true)
  f:EnableMouse(true)
  f:RegisterForDrag("LeftButton")
  f:SetClampedToScreen(true)
  f:SetScript("OnDragStart", f.StartMoving)
  f:SetScript("OnDragStop", function(self)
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

-- One line of text that never wraps: anything too long ends in "..." (hover the row for all of it).
local function oneLine(fs)
  if fs.SetWordWrap then fs:SetWordWrap(false) end
  if fs.SetNonSpaceWrap then fs:SetNonSpaceWrap(false) end
  if fs.SetMaxLines then fs:SetMaxLines(1) end
  return fs
end
ns.OneLine = oneLine

local AMOUNT_W = 96 -- the right-hand column (gold amounts)

-- A scrolling list. list:Set(rows, emptyText) with rows like
--   {left = "title", right = "+1g 20s", badge = "unproven", sub = "details",
--    tip = {"Title", "line", ...} or an item id, onClick = fn, color = {r, g, b}}
-- Every row is exactly two lines tall; nothing ever wraps into the next row.
function ns.List(parent, rowHeight)
  rowHeight = rowHeight or 38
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
  function scroll:Set(items, emptyText)
    local w = math.max(200, self:GetWidth() - 4)
    content:SetWidth(w)
    self.empty:SetText(#items == 0 and (emptyText or "Nothing here right now.") or "")
    self.empty:SetShown(#items == 0)
    for i, it in ipairs(items) do
      local row = self.rows[i]
      if not row then
        row = CreateFrame("Button", nil, content)
        row:SetHeight(rowHeight)
        row:RegisterForClicks("LeftButtonUp", "RightButtonUp")
        row.hl = row:CreateTexture(nil, "HIGHLIGHT")
        row.hl:SetAllPoints()
        row.hl:SetColorTexture(1, 1, 1, 0.07)
        row.stripe = row:CreateTexture(nil, "BACKGROUND")
        row.stripe:SetAllPoints()
        row.left = oneLine(row:CreateFontString(nil, "OVERLAY", "GameFontHighlight"))
        row.left:SetPoint("TOPLEFT", 6, -4)
        row.left:SetJustifyH("LEFT")
        row.right = oneLine(row:CreateFontString(nil, "OVERLAY", "GameFontHighlight"))
        row.right:SetPoint("TOPRIGHT", -6, -4)
        row.right:SetJustifyH("RIGHT")
        row.badge = oneLine(row:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall"))
        row.badge:SetPoint("TOPRIGHT", row.right, "BOTTOMRIGHT", 0, -3)
        row.badge:SetJustifyH("RIGHT")
        row.sub = oneLine(row:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall"))
        row.sub:SetPoint("TOPLEFT", row.left, "BOTTOMLEFT", 0, -4)
        row.sub:SetJustifyH("LEFT")
        row:SetScript("OnEnter", function(r)
          local tip = r.tip
          if not tip then return end
          GameTooltip:SetOwner(r, "ANCHOR_RIGHT")
          if type(tip) == "number" then
            GameTooltip:SetItemByID(tip)
          else
            GameTooltip:SetText(tip[1] or "", 1, 0.82, 0, 1, true)
            for k = 2, #tip do GameTooltip:AddLine(tip[k], 1, 1, 1, true) end
          end
          GameTooltip:Show()
        end)
        row:SetScript("OnLeave", function() GameTooltip:Hide() end)
        self.rows[i] = row
      end
      row:ClearAllPoints()
      row:SetPoint("TOPLEFT", 0, -(i - 1) * rowHeight)
      row:SetWidth(w)
      row.stripe:SetColorTexture(1, 1, 1, i % 2 == 0 and 0.03 or 0)
      row.left:SetWidth(w - AMOUNT_W - 18)
      row.left:SetText(it.left or "")
      row.right:SetWidth(AMOUNT_W)
      row.right:SetText(it.right or "")
      row.badge:SetWidth(AMOUNT_W)
      row.badge:SetText(it.badge or "")
      row.sub:SetWidth(w - AMOUNT_W - 18)
      row.sub:SetText(it.sub or "")
      local c = it.color
      if c then row.left:SetTextColor(c[1], c[2], c[3]) else row.left:SetTextColor(1, 1, 1) end
      row.tip = it.tip
      -- Alt-click (or your chart key) on any row about an item: its price chart
      local chartId = it.chartItem or it.item or (type(it.tip) == "number" and it.tip) or nil
      if chartId and ns.OpenChart then
        local click = it.onClick
        row:SetScript("OnClick", function(...)
          if ns.ChartModifierDown and ns.ChartModifierDown() then ns.OpenChart(ns.ChartKey(chartId)) return end
          if click then click(...) end
        end)
      else
        row:SetScript("OnClick", it.onClick)
      end
      row:Show()
    end
    for i = #items + 1, #self.rows do self.rows[i]:Hide() end
    content:SetHeight(math.max(10, #items * rowHeight))
  end
  return scroll
end

local function setButtonColor(b, r, g, bl)
  local fs = b.GetFontString and b:GetFontString()
  if fs then fs:SetTextColor(r, g, bl) end
end

-- how wide a button's label is
local function textWidth(b)
  local w = b.GetTextWidth and b:GetTextWidth()
  if type(w) == "number" and w > 0 then return w end
  return #(b:GetText() or "") * 7
end

-- A labelled choice: "Rank by: [A] [B] [C]". The selected button stays lit (and white); the
-- others are dimmer. Every button stays clickable, so "grey" never means "unavailable".
-- options: {{value =, label =, tip =}}; get() returns the current value; set(v) changes it.
function ns.Choice(parent, caption, options, get, set, buttonWidth)
  local f = CreateFrame("Frame", nil, parent)
  f.caption = parent:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  f.caption:SetText(caption)
  f.buttons = {}
  local x = 0
  f:SetHeight(22)
  f.caption:SetPoint("LEFT", f, "LEFT", 0, 0)
  x = (f.caption.GetStringWidth and f.caption:GetStringWidth() or 60) + 8
  f.capW = x
  for _, o in ipairs(options) do
    local b = ns.Button(f, o.label, buttonWidth or 112, function()
      set(o.value)
      f:Update()
    end)
    b:SetPoint("LEFT", f, "LEFT", x, 0)
    if o.tip then
      b:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_TOP")
        GameTooltip:SetText(o.label, 1, 0.82, 0)
        GameTooltip:AddLine(o.tip, 1, 1, 1, true)
        GameTooltip:Show()
      end)
      b:SetScript("OnLeave", function() GameTooltip:Hide() end)
    end
    b.value = o.value
    f.buttons[#f.buttons + 1] = b
    x = x + (buttonWidth or 112) + 2
  end
  f:SetWidth(x)
  f.bw, f.fullWidth = buttonWidth or 112, x
  -- In a narrow window: narrower buttons so the whole choice fits in maxW (all the same width while
  -- every label still fits, else each as wide as its label). Back to the normal width when it fits.
  function f:FitWidth(maxW)
    local n = #self.buttons
    local widths = {}
    local even = n > 0 and (math.floor((maxW - self.capW) / n) - 2) or 0
    local widest = 0
    for _, b in ipairs(self.buttons) do widest = math.max(widest, textWidth(b)) end
    for i, b in ipairs(self.buttons) do
      if self.fullWidth <= maxW then widths[i] = self.bw
      elseif even >= widest + 8 then widths[i] = even
      else widths[i] = math.min(self.bw, textWidth(b) + 12) end
    end
    local x = self.capW
    for i, b in ipairs(self.buttons) do
      b:SetWidth(widths[i])
      b:ClearAllPoints()
      b:SetPoint("LEFT", self, "LEFT", x, 0)
      x = x + widths[i] + 2
    end
    self:SetWidth(x)
    return x
  end
  function f:Update()
    local cur = get()
    for _, b in ipairs(self.buttons) do
      if b.value == cur then
        b:LockHighlight()
        setButtonColor(b, 1, 1, 1)
      else
        b:UnlockHighlight()
        setButtonColor(b, 0.75, 0.68, 0.45)
      end
    end
  end
  f:Update()
  return f
end

-- A text box with a caption: "Find: [______]". onChange(text) runs as you type; Escape clears it.
function ns.SearchBox(parent, caption, width, onChange)
  local label = ns.Text(parent, "GameFontNormal")
  label:SetText(caption or "")
  local box = CreateFrame("EditBox", nil, parent, "InputBoxTemplate")
  box:SetSize(width or 150, 20)
  box:SetPoint("LEFT", label, "RIGHT", 10, 0)
  box:SetAutoFocus(false)
  box.label = label
  box:SetScript("OnTextChanged", function(self, user) if user then onChange(self:GetText() or "") end end)
  box:SetScript("OnEscapePressed", function(self) self:SetText("") self:ClearFocus() onChange("") end)
  box:SetScript("OnEnterPressed", function(self) self:ClearFocus() end)
  return box
end

-- One button that steps through options on each click (right-click goes back): for pickers
-- with many values (creature type, zone, pattern). options: {{value =, label =}}.
function ns.Cycle(parent, caption, options, get, set, width)
  local f = CreateFrame("Frame", nil, parent)
  f:SetHeight(22)
  f.caption = parent:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  f.caption:SetText(caption or "")
  f.caption:SetPoint("LEFT", f, "LEFT", 0, 0)
  local cw = caption and caption ~= "" and ((f.caption.GetStringWidth and f.caption:GetStringWidth() or 40) + 6) or 0
  f.options = options
  f.button = ns.Button(f, "", width or 120, nil)
  f.button:SetPoint("LEFT", f, "LEFT", cw, 0)
  f.button:RegisterForClicks("LeftButtonUp", "RightButtonUp")
  f:SetWidth(cw + (width or 120))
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
    GameTooltip:SetText(caption ~= "" and caption or "Choose", 1, 0.82, 0)
    GameTooltip:AddLine("Click: next. Right-click: back.", 1, 1, 1)
    GameTooltip:Show()
  end)
  f.button:SetScript("OnLeave", function() GameTooltip:Hide() end)
  function f:SetOptions(opts)
    self.options = opts
    self:Update()
  end
  function f:Update()
    local o = self.options[index()]
    self.button:SetText(o and o.label or "-")
  end
  f:Update()
  return f
end

-- Hovering a line of text shows more: getLines() -> {"Title", "line", ...} (or nil: no tooltip).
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

-- a grey hint line at the bottom of a page
function ns.Hint(parent, text)
  local fs = oneLine(parent:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall"))
  fs:SetPoint("BOTTOMLEFT", 2, 0)
  fs:SetPoint("BOTTOMRIGHT", -2, 0)
  fs:SetJustifyH("LEFT")
  fs:SetText(text or "")
  return fs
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

function ns.Main()
  if ns.main then return ns.main end
  local f = ns.Panel("WoWGoldFinderMain", UIParent, 700, 580, "WoW Gold Finder")
  f.defaultW, f.defaultH = 700, 580
  f:SetPoint("CENTER")
  f:SetFrameStrata("HIGH")
  ns.Movable(f, "main")
  ns.CloseButton(f)
  table.insert(UISpecialFrames, "WoWGoldFinderMain")
  f.refresh = ns.Button(f, "Refresh", 84, function() if ns.Refresh then ns.Refresh() else ReloadUI() end end)
  f.refresh:SetPoint("TOPRIGHT", -34, -8)
  f.refresh:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
    GameTooltip:SetText("Refresh", 1, 0.82, 0)
    if ns.AtAH and ns.AtAH() then
      local wait = ns.FullScanWait and ns.FullScanWait() or 0
      if wait <= 0 then
        GameTooltip:AddLine("Scans the whole auction house for live prices (a few seconds). Tasks whose "
          .. "cheap listings are gone disappear. Blizzard allows one full scan every 15 minutes.", 1, 1, 1, true)
      else
        GameTooltip:AddLine(string.format("Next full scan allowed in %d min. Until then this checks just "
          .. "the items your tasks would buy (a few seconds).", math.ceil(wait / 60)), 1, 1, 1, true)
      end
    else
      GameTooltip:AddLine("Loads the app's newest prices: reloads your interface (about 5 seconds). "
        .. "The app gets new prices from Blizzard every hour.", 1, 1, 1, true)
      GameTooltip:AddLine("At an auction house this checks live prices instead.", 0.7, 0.7, 0.7, true)
    end
    GameTooltip:Show()
  end)
  f.refresh:SetScript("OnLeave", function() GameTooltip:Hide() end)
  f.age = ns.OneLine(ns.Text(f, "GameFontDisableSmall"))
  f.age:SetPoint("RIGHT", f.refresh, "LEFT", -8, 0)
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
  f.pages, f.buttons = {}, {}
  for i, tab in ipairs(ns.tabs) do
    local b = ns.Button(f, tab.label, 110, function() ns.ShowTab(tab.key) end)
    f.buttons[tab.key] = b
    local page = CreateFrame("Frame", nil, f)
    page:SetPoint("TOPLEFT", 12, -62)
    page:SetPoint("BOTTOMRIGHT", -12, 12)
    page:Hide()
    tab.build(page)
    f.pages[tab.key] = page
  end
  -- tab buttons share the width (they shrink when the window is narrow)
  function f:Layout()
    local n = #ns.tabs
    local bw = math.min(118, math.floor((self:GetWidth() - 24 - (n - 1) * 4) / n))
    for i, tab in ipairs(ns.tabs) do
      local b = self.buttons[tab.key]
      b:SetWidth(bw)
      b:ClearAllPoints()
      b:SetPoint("TOPLEFT", 12 + (i - 1) * (bw + 4), -32)
    end
    -- pages whose controls move or shrink so they don't overlap in a narrow window
    local pw = self:GetWidth() - 24
    for _, tab in ipairs(ns.tabs) do
      local page = self.pages[tab.key]
      if page.Layout then page:Layout(pw) end
    end
  end
  ns.Resizable(f, "main", 620, 480, 1400, 1100)
  f:Layout()
  f:Hide()
  ns.main = f
  return f
end

function ns.ShowTab(key)
  local f = ns.Main()
  for _, tab in ipairs(ns.tabs) do
    local on = tab.key == key
    f.pages[tab.key]:SetShown(on)
    local b = f.buttons[tab.key]
    if on then b:LockHighlight() setButtonColor(b, 1, 1, 1) else b:UnlockHighlight() setButtonColor(b, 0.75, 0.68, 0.45) end
    if on and tab.refresh then tab.refresh(f.pages[tab.key]) end
  end
  if key == "quests" and ns.AutoLiveCheck then ns.AutoLiveCheck() end
  if not ns.HasData() then
    f.age:SetText("|cffff6060No data from the app yet|r")
  else
    f.age:SetText(ns.RangeText() or "")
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
    GameTooltip:AddLine("Click: gold-making quests, gathering and party", 1, 1, 1)
    GameTooltip:AddLine("Drag: move this button around the map", 0.7, 0.7, 0.7)
    GameTooltip:AddLine("/wgf help for all commands", 0.7, 0.7, 0.7)
    GameTooltip:Show()
  end)
  b:SetScript("OnLeave", function() GameTooltip:Hide() end)
  b:SetShown(not ns.db.settings.hideMinimap)
  ns.minimap = b
end)

SLASH_WOWGOLDFINDER1 = "/wgf"
SLASH_WOWGOLDFINDER2 = "/goldfinder"
SlashCmdList.WOWGOLDFINDER = function(msg)
  local raw = (msg or ""):gsub("^%s+", ""):gsub("%s+$", "")
  msg = raw:lower()
  if msg:find("^chart") then msg = "chart " .. raw:gsub("^%S+%s*", "") end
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
  elseif msg == "enemies" or msg == "e" or msg == "mobs" then ns.Toggle("bestiary")
  elseif msg:find("^chart") then
    local arg = msg:gsub("^chart%s*", "")
    local id = tonumber(arg:match("item:(%d+)") or arg:match("^(%d+)$") or "")
    if id and ns.OpenChart then ns.OpenChart(ns.ChartKey(id)) else ns.Print("/wgf chart <item id or shift-clicked link>, or Alt-click any item.") end
  elseif msg == "mail" or msg == "mailbox" then
    if ns.PinMailbox then ns.PinMailbox() end
  elseif msg == "sync" then
    ns.Print("saving for the app...")
    ReloadUI()
  else
    ns.Print("/wgf (window), /wgf quests, /wgf gather, /wgf enemies, /wgf party, /wgf chart <item>, /wgf ah (AH panel on/off), "
      .. "/wgf tooltip, /wgf minimap, /wgf mail (pin the nearest mailbox), /wgf sync (save + reload). Alt-click any item: its price chart.")
  end
end

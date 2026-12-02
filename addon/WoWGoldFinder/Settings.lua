-- WoW Gold Finder: settings. What you spend (used right here), and the app's own settings
-- (minimum profit, how many crafts, ...): those go to the app at your next /reload, and its new
-- lists come back with the reload after that.
local ADDON, ns = ...
if not CreateFrame then return end

local COPPER = 10000

-- how much the quest board may spend: all your gold, all but a quarter, or a fixed amount
function ns.Budget()
  local money = GetMoney()
  local mode = ns.db and ns.db.settings.budget or "all"
  if mode == "keep" then return math.floor(money * 0.75) end
  if mode == "fixed" then return math.min(money, math.floor((ns.db.settings.budgetGold or 0) * COPPER)) end
  return money
end

-- the app's settings as they are now: the app's, with changes made here that it hasn't applied yet
local function appSettings()
  local d = ns.Data() or {}
  local s = {}
  for k, v in pairs(d.settings or {}) do s[k] = v end
  local mine = ns.db.appSettings
  if mine and mine.ts and mine.ts > (d.generated or 0) then
    for k, v in pairs(mine) do if k ~= "ts" then s[k] = v end end
  end
  return s
end
ns.AppSettings = appSettings

local function pending()
  local mine = ns.db.appSettings
  return mine and mine.ts and mine.ts > ((ns.Data() or {}).generated or 0)
end

local function setApp(key, value)
  local s = appSettings()
  s[key] = value
  s.ts = time()
  ns.db.appSettings = s
  ns.RefreshOpen()
end

local function numberBox(page, label, x, y, width, get, set, tip)
  local fs = ns.Text(page, "GameFontHighlight")
  fs:SetPoint("TOPLEFT", x, y)
  fs:SetText(label)
  local box = CreateFrame("EditBox", nil, page, "InputBoxTemplate")
  box:SetSize(width or 60, 20)
  box:SetPoint("LEFT", fs, "RIGHT", 10, 0)
  box:SetAutoFocus(false)
  local function commit(self)
    local v = tonumber(self:GetText())
    if v then set(v) end
    self:SetText(tostring(get() or ""))
    self:ClearFocus()
  end
  box:SetScript("OnEnterPressed", commit)
  box:SetScript("OnEditFocusLost", commit)
  box:SetScript("OnEscapePressed", function(self) self:SetText(tostring(get() or "")) self:ClearFocus() end)
  if tip then
    box:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
      GameTooltip:SetText(label, 1, 0.82, 0)
      GameTooltip:AddLine(tip, 1, 1, 1, true)
      GameTooltip:Show()
    end)
    box:SetScript("OnLeave", function() GameTooltip:Hide() end)
  end
  box.Update = function(self) if not self:HasFocus() then self:SetText(tostring(get() or "")) end end
  box.label = fs
  return box, fs
end

local function heading(page, text, y)
  local fs = ns.Text(page, "GameFontNormal")
  fs:SetPoint("TOPLEFT", 2, y)
  fs:SetText(text)
  return fs
end

local function build(page)
  page.controls = {}
  local function add(c) page.controls[#page.controls + 1] = c return c end
  heading(page, "Spending (used by your quest board right away)", -2)
  add(ns.Choice(page, "Spend up to:", {
    { value = "all", label = "All my gold", tip = "Plan with all the gold in your bags." },
    { value = "keep", label = "Keep 25% back", tip = "Plan with three quarters of your gold; the rest stays untouched." },
    { value = "fixed", label = "A fixed amount", tip = "Plan with at most the amount you type (never more than you have)." },
  }, function() return ns.db.settings.budget or "all" end,
     function(v) ns.db.settings.budget = v ns.RefreshOpen() end, 112)):SetPoint("TOPLEFT", 2, -20)
  page.fixed = add(numberBox(page, "Fixed amount (gold):", 14, -48, 70,
    function() return ns.db.settings.budgetGold or 100 end,
    function(v) ns.db.settings.budgetGold = math.max(0, math.floor(v)) ns.RefreshOpen() end,
    "The most the quest board plans to spend when \"A fixed amount\" is picked."))
  page.budgetNow = ns.OneLine(ns.Text(page, "GameFontHighlightSmall"))
  page.budgetNow:SetPoint("TOPLEFT", 260, -52)
  page.budgetNow:SetPoint("TOPRIGHT", -2, -52)

  heading(page, "The app's settings (sent to the app at your next /reload)", -82)
  add(numberBox(page, "Smallest profit worth it (gold):", 14, -104, 60,
    function() return appSettings().min_profit_gold end, function(v) setApp("min_profit_gold", math.max(0, v)) end,
    "Deals, crafts and quests making less than this are left out."))
  add(numberBox(page, "Smallest return (%):", 300, -104, 50,
    function() local r = appSettings().min_roi return r and math.floor(r * 100 + 0.5) end,
    function(v) setApp("min_roi", math.max(0, v) / 100) end,
    "Profit as a share of what you spend. 15% means spending 1 gold must make at least 15 silver."))
  add(numberBox(page, "Most crafts of one recipe:", 14, -130, 60,
    function() return appSettings().max_crafts end, function(v) setApp("max_crafts", math.max(1, math.floor(v))) end,
    "The most of any one recipe the app plans (it also stops at what sells)."))
  add(numberBox(page, "Nodes others take first (%):", 300, -130, 50,
    function() local r = appSettings().node_competition return r and math.floor(r * 100 + 0.5) end,
    function(v) setApp("node_competition", math.min(95, math.max(0, v)) / 100) end,
    "How many gathering nodes other players get to before you, for the gold-per-hour estimates."))
  add(ns.Choice(page, "Your own materials:", {
    { value = "market", label = "Worth market price", tip = "Materials you already have count at what selling them would make (the real cost of using them)." },
    { value = "free", label = "Free", tip = "Materials you already have count as free (more crafts look profitable)." },
  }, function() return appSettings().own_value or "market" end, function(v) setApp("own_value", v) end, 132)):SetPoint("TOPLEFT", 14, -158)
  add(ns.Choice(page, "Recipes:", {
    { value = true, label = "Ones I know", tip = "The app's Crafting tab only shows recipes your character knows." },
    { value = false, label = "All I could learn", tip = "Also recipes you could learn (from a trainer or a recipe on the auction house)." },
  }, function() return appSettings().use_known_recipes ~= false end, function(v) setApp("use_known_recipes", v) end, 132)):SetPoint("TOPLEFT", 14, -184)
  page.status = ns.Text(page, "GameFontHighlightSmall")
  page.status:SetPoint("TOPLEFT", 14, -212)
  page.status:SetPoint("TOPRIGHT", -2, -212)
  page.reload = ns.Button(page, "Send to the app (reload)", 180, function() ReloadUI() end)
  page.reload:SetPoint("TOPLEFT", 14, -244)

  heading(page, "In game", -282)
  add(ns.Choice(page, "Price lines in tooltips:", {
    { value = true, label = "On" }, { value = false, label = "Off" },
  }, function() return ns.db.settings.tooltip and true or false end, function(v) ns.db.settings.tooltip = v end, 60)):SetPoint("TOPLEFT", 14, -302)
  add(ns.Choice(page, "Auction house panel:", {
    { value = true, label = "On" }, { value = false, label = "Off" },
  }, function() return ns.db.settings.ahPanel and true or false end,
     function(v) ns.db.settings.ahPanel = v if ns.UpdateAHPanel then ns.UpdateAHPanel() end end, 60)):SetPoint("TOPLEFT", 14, -328)
  add(ns.Choice(page, "Line to follow:", {
    { value = true, label = "On", tip = "A dotted line on your minimap and world map from where you are to the next stop: around mapped cliffs and through the passes between zones." },
    { value = false, label = "Off", tip = "Map pins only." },
  }, function() return ns.db.settings.routeLine ~= false end,
     function(v) ns.db.settings.routeLine = v if not v and ns.NavigateStop then ns.NavigateStop() end end, 60)):SetPoint("TOPLEFT", 300, -302)
  add(ns.Choice(page, "Minimap button:", {
    { value = true, label = "On" }, { value = false, label = "Off" },
  }, function() return not ns.db.settings.hideMinimap end,
     function(v) ns.db.settings.hideMinimap = not v if ns.minimap then ns.minimap:SetShown(v) end end, 60)):SetPoint("TOPLEFT", 14, -354)
  page.about = ns.OneLine(ns.Text(page, "GameFontDisableSmall"))
  page.about:SetPoint("TOPLEFT", 14, -386)
  page.about:SetPoint("TOPRIGHT", -2, -386)
end

local function refresh(page)
  for _, c in ipairs(page.controls) do if c.Update then c:Update() end end
  local fixed = (ns.db.settings.budget or "all") == "fixed"
  page.fixed:SetShown(fixed)
  page.fixed.label:SetShown(fixed)
  page.budgetNow:SetText(string.format("Plans with %s of your %s.", ns.Money(ns.Budget()), ns.Money(GetMoney())))
  if not ns.HasData() then
    page.status:SetText("|cffff9933No data from the app yet: these settings reach the app once it's connected (Setup -> In-game addon).|r")
  elseif pending() then
    page.status:SetText("|cffffd700Changed here: click \"Send to the app\" (it reloads your interface). About a minute later, "
      .. "click Refresh (or /reload) to get the app's lists with the new settings.|r")
  else
    page.status:SetText("|cffaaaaaaThese match the app. Change one, then click \"Send to the app\".|r")
  end
  local d = ns.Data() or {}
  page.about:SetText(string.format("Addon %s.  App data for %s, %s.", ns.version or "?", d.character or "your character",
    d.generated and ("written " .. ns.Hours((time() - d.generated) / 3600) .. " ago") or "not written yet"))
end

ns.AddTab("settings", "Settings", build, refresh, 9)

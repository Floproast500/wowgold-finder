-- WoW Gold Finder: settings, on three pages: General (what you spend, used right here, and the app's
-- own settings: minimum profit, how many crafts, ...; those go to the app at your next /reload, and
-- its new lists come back with the reload after that), In game (switches) and Advanced.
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

-- updates: the app updates itself and this addon. The button leaves a note for the app and
-- reloads (that's how the app hears about it); the app installs, restarts and writes new data.
local function versionParts(v)
  local a, b, c = tostring(v or ""):match("^v?(%d+)%.(%d+)%.(%d+)$")
  if a then return tonumber(a), tonumber(b), tonumber(c) end
end

-- true when version x is newer than version y ("1.11.0" is newer than "1.9.9")
function ns.VersionNewer(x, y)
  local a1, b1, c1 = versionParts(x)
  local a2, b2, c2 = versionParts(y)
  if not a1 or not a2 then return false end
  if a1 ~= a2 then return a1 > a2 end
  if b1 ~= b2 then return b1 > b2 end
  return c1 > c2
end

function ns.UpdateInfo()
  local d = ns.Data() or {}
  local u = d.update or {}
  if u.latest and not ns.VersionNewer(u.latest, ns.version) then
    -- this addon already is that version: the app updated both, and this data is from before
    u = { have = ns.version, can = u.can, done = u.done }
  end
  local op = ns.db and ns.db.updateOps
  return u, (op and op.ts and op.ts > (d.generated or 0)) and true or false
end

function ns.RequestUpdate()
  ns.db.updateOps = { ts = time(), action = "install" }
  ReloadUI()
end

function ns.UpdateText()
  local u, asked = ns.UpdateInfo()
  if asked then
    return "|cffffd700Update asked for: the app updates itself and this addon within a minute or two. Then /reload.|r"
  end
  if u.latest then
    if u.can == false then
      return string.format("|cffffd700Version %s is out (you have %s). This app is a developer copy: update it with git.|r",
        u.latest, u.have or "?")
    end
    return string.format("|cff40ff40Version %s is out|r (you have %s): \"Update app + addon\" updates both.",
      u.latest, u.have or "?")
  end
  if u.done and u.done.to then
    if u.done.addon == "restart" then
      return string.format("|cffffd700Updated to %s. Restart WoW once to load the addon's new files (a /reload isn't enough).|r", u.done.to)
    end
    return string.format("Updated to %s.", u.done.to)
  end
  return nil
end

-- once per version: tell the player in chat that an update is out, or that one was installed
ns.On("WGF_READY", function()
  local u = ns.UpdateInfo()
  local db = ns.db
  if u.done and u.done.to and db.updateSaid ~= "done " .. u.done.to then
    db.updateSaid = "done " .. u.done.to
    ns.Print(ns.UpdateText())
  elseif u.latest and db.updateSaid ~= "out " .. u.latest then
    db.updateSaid = "out " .. u.latest
    ns.Print(string.format("version %s is out. Settings -> \"Update app + addon\" updates both.", u.latest))
  end
end)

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
  box.isSearch = true  -- (a toolbar places it by its label)
  return box, fs
end

local function heading(page, text, y)
  local fs = ns.Text(page, "GameFontNormal")
  fs:SetPoint("TOPLEFT", 2, y)
  fs:SetText(text)
  return fs
end

-- "5 Dec" or "5 Dec 14:00" or "05/12" -> unix time (this year; nil if it isn't a date)
local MONTHS = { jan = 1, feb = 2, mar = 3, apr = 4, may = 5, jun = 6, jul = 7, aug = 8, sep = 9, oct = 10, nov = 11, dec = 12 }
function ns.ParseDate(text, now)
  text = (text or ""):lower():gsub("^%s+", ""):gsub("%s+$", "")
  if text == "" then return nil end
  local year = tonumber(date("%Y", now or time()))
  local d, mon, rest = text:match("^(%d+)%s*([a-z]+)%s*(.*)$")
  local m = mon and MONTHS[mon:sub(1, 3)]
  if not m then
    d, m, rest = text:match("^(%d+)/(%d+)%s*(.*)$")
    d, m = tonumber(d), tonumber(m)
  else
    d = tonumber(d)
  end
  if not d or not m or m < 1 or m > 12 or d < 1 or d > 31 then return nil end
  local hh, mm = (rest or ""):match("^(%d+):(%d+)$")
  if rest and rest ~= "" and not hh then return nil end
  return time({ year = year, month = m, day = d, hour = tonumber(hh) or 0, min = tonumber(mm) or 0, sec = 0 })
end

-- the Advanced page: the rest of the app's "My Character -> Advanced"
local function buildAdvanced(page, add)
  local a = CreateFrame("Frame", nil, page)
  a:SetAllPoints()
  a:Hide()
  page.advanced = a
  heading(a, "Auction house costs (sent to the app at your next /reload)", -30)
  add(numberBox(a, "Your faction's AH cut (%):", 14, -52, 50,
    function() local r = appSettings().faction_cut return r and math.floor(r * 1000 + 0.5) / 10 end,
    function(v) setApp("faction_cut", math.min(90, math.max(0, v)) / 100) end, "What your faction's auction house keeps of each sale (Forever: 5%)."))
  add(numberBox(a, "Blackwater cut (%):", 300, -52, 50,
    function() local r = appSettings().blackwater_cut return r and math.floor(r * 1000 + 0.5) / 10 end,
    function(v) setApp("blackwater_cut", math.min(90, math.max(0, v)) / 100) end, "What Blackwater keeps of each sale (Forever: 15%)."))
  add(numberBox(a, "Deposit, your faction (% of vendor price):", 14, -78, 50,
    function() local r = appSettings().deposit_faction return r and math.floor(r * 100 + 0.5) end,
    function(v) setApp("deposit_faction", math.min(1000, math.max(0, v)) / 100) end,
    "The deposit for a 24-hour posting as a share of what a vendor pays (Forever: 60%). Lost when it doesn't sell."))
  add(numberBox(a, "Deposit, Blackwater (%):", 14, -104, 50,
    function() local r = appSettings().deposit_blackwater return r and math.floor(r * 100 + 0.5) end,
    function(v) setApp("deposit_blackwater", math.min(1000, math.max(0, v)) / 100) end, "Blackwater's 24-hour deposit (Forever: 300% of the vendor price)."))
  add(ns.Choice(a, "Auction length you post:", {
    { value = 2, label = "2 hours" }, { value = 8, label = "8 hours" }, { value = 24, label = "24 hours" },
  }, function() return appSettings().post_hours or 24 end, function(v) setApp("post_hours", v) end)):SetPoint("TOPLEFT", 14, -130)
  heading(a, "Estimates", -164)
  add(numberBox(a, "Price memory (days):", 14, -186, 40,
    function() return appSettings().history_days end, function(v) setApp("history_days", math.min(14, math.max(1, math.floor(v)))) end,
    "How many days of history count as an item's usual price (for flips and trend targets)."))
  add(numberBox(a, "Kills an hour:", 300, -186, 50,
    function() return appSettings().kill_rate end, function(v) setApp("kill_rate", math.min(400, math.max(1, v))) end,
    "For skinning and farming estimates until the addon has measured your own kill speed."))
  add(ns.Switch(a, "Collect the other faction's AH:", function() return appSettings().track_other_faction ~= false end,
    function(v) setApp("track_other_faction", v) end,
    "The app also reads the other faction's auction house (for price comparisons).")):SetPoint("TOPLEFT", 14, -212)
  heading(a, "Your own dates (for \"Prices from\")", -246)
  local function dateBox(label, x, key)
    local fs = ns.Text(a, "GameFontHighlight")
    fs:SetPoint("TOPLEFT", x, -268)
    fs:SetText(label)
    local box = CreateFrame("EditBox", nil, a, "InputBoxTemplate")
    box:SetSize(110, 20)
    box:SetPoint("LEFT", fs, "RIGHT", 10, 0)
    box:SetAutoFocus(false)
    box:SetScript("OnEscapePressed", function(self) self:ClearFocus() end)
    box:SetScript("OnEnterPressed", function(self) self:ClearFocus() end)
    box:SetScript("OnEnter", function(self)
      GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
      GameTooltip:SetText(label, 1, 0.82, 0)
      GameTooltip:AddLine("A day like 3 Dec or 03/12, optionally with a time: 3 Dec 18:00. Leave empty for no limit.", 1, 1, 1, true)
      GameTooltip:Show()
    end)
    box:SetScript("OnLeave", function() GameTooltip:Hide() end)
    box.Update = function(self)
      if self:HasFocus() then return end
      local v = appSettings()[key]
      self:SetText(type(v) == "number" and date("%d %b %H:%M", v) or "")
    end
    return box
  end
  a.from = add(dateBox("From:", 14, "date_from"))
  a.to = add(dateBox("To:", 230, "date_to"))
  a.useDates = ns.Button(a, "Use these dates", 120, function()
    local lo, hi = ns.ParseDate(a.from:GetText()), ns.ParseDate(a.to:GetText())
    if (a.from:GetText() or "") ~= "" and not lo or (a.to:GetText() or "") ~= "" and not hi then
      ns.Print("Type dates like 3 Dec or 03/12 (optionally 3 Dec 18:00).")
      return
    end
    if not lo and not hi then ns.Print("Type a From or a To date first.") return end
    local s = appSettings()
    s.date_range, s.date_from, s.date_to, s.ts = "custom", lo, hi, time()
    ns.db.appSettings = s
    ns.RefreshOpen()
  end)
  a.useDates:SetPoint("TOPLEFT", 440, -266)
  a.note = ns.Text(a, "GameFontDisableSmall")
  a.note:SetPoint("TOPLEFT", 14, -300)
  a.note:SetPoint("TOPRIGHT", -2, -300)
  a.note:SetText("All of these go to the app with \"Send to the app\" on the General page (it reloads your interface).")
end

local function build(page)
  local tab = page  -- (the tab's page: "page" means the General page further down)
  local controls = {}
  page.controls = controls
  local function add(c) controls[#controls + 1] = c return c end
  -- row 1: which page (no caption); each page starts under it
  page.pageChoice = ns.Choice(page, nil, {
    { value = "general", label = "General", tip = "What you spend, the app's main settings, sending them to the app, updates." },
    { value = "ingame", label = "In game", tip = "Tooltips, the auction house panel, the line to follow, the minimap button, the price chart key." },
    { value = "advanced", label = "Advanced", tip = "Auction house cuts and deposits, auction length, estimates, your own dates." },
  }, function() return tab.sub or "general" end, function(v) tab.sub = v ns.RefreshOpen() end)
  page.toolbar = ns.Toolbar(page, 0)
  page.toolbar:Add(page.pageChoice)
  page.general = CreateFrame("Frame", nil, page)
  page.general:SetAllPoints()
  page.ingame = CreateFrame("Frame", nil, page)
  page.ingame:SetAllPoints()
  page.ingame:Hide()
  local outer = page
  page = page.general
  local spending = heading(page, "Spending (used by your plan right away)", -30)
  add(ns.Choice(page, "Spend up to:", {
    { value = "all", label = "All my gold", tip = "Plan with all the gold in your bags." },
    { value = "keep", label = "Keep 25% back", tip = "Plan with three quarters of your gold; the rest stays untouched." },
    { value = "fixed", label = "A fixed amount", tip = "Plan with at most the amount you type (never more than you have)." },
  }, function() return ns.db.settings.budget or "all" end,
     function(v) ns.db.settings.budget = v ns.RefreshOpen() end)):SetPoint("TOPLEFT", 14, -48)
  page.fixed = add(numberBox(page, "Fixed amount (gold):", 14, -78, 70,
    function() return ns.db.settings.budgetGold or 100 end,
    function(v) ns.db.settings.budgetGold = math.max(0, math.floor(v)) ns.RefreshOpen() end,
    "The most the plan spends when \"A fixed amount\" is picked."))
  page.budgetNow = ns.OneLine(ns.Text(page, "GameFontHighlightSmall"))
  page.budgetNow:SetPoint("TOPLEFT", 260, -82)
  page.budgetNow:SetPoint("TOPRIGHT", -2, -82)

  local appHead = heading(page, "The app's settings (sent to the app with \"Send to the app\")", -106)
  add(numberBox(page, "Smallest profit worth it (gold):", 14, -128, 60,
    function() return appSettings().min_profit_gold end, function(v) setApp("min_profit_gold", math.max(0, v)) end,
    "Deals, crafts and quests making less than this are left out."))
  add(numberBox(page, "Smallest return (%):", 300, -128, 50,
    function() local r = appSettings().min_roi return r and math.floor(r * 100 + 0.5) end,
    function(v) setApp("min_roi", math.max(0, v) / 100) end,
    "Profit as a share of what you spend. 15% means spending 1 gold must make at least 15 silver."))
  add(numberBox(page, "Most crafts of one recipe:", 14, -154, 60,
    function() return appSettings().max_crafts end, function(v) setApp("max_crafts", math.max(1, math.floor(v))) end,
    "The most of any one recipe the app plans (it also stops at what sells)."))
  add(numberBox(page, "Nodes others take first (%):", 300, -154, 50,
    function() local r = appSettings().node_competition return r and math.floor(r * 100 + 0.5) end,
    function(v) setApp("node_competition", math.min(95, math.max(0, v)) / 100) end,
    "How many gathering nodes other players get to before you, for the gold-per-hour estimates."))
  add(ns.Choice(page, "Your own materials:", {
    { value = "market", label = "Worth market price", tip = "Materials you already have count at what selling them would make (the real cost of using them)." },
    { value = "free", label = "Free", tip = "Materials you already have count as free (more crafts look profitable)." },
  }, function() return appSettings().own_value or "market" end, function(v) setApp("own_value", v) end)):SetPoint("TOPLEFT", 14, -182)
  add(ns.Choice(page, "Recipes:", {
    { value = true, label = "Ones I know", tip = "The app's Crafting tab only shows recipes your character knows." },
    { value = false, label = "All I could learn", tip = "Also recipes you could learn (from a trainer or a recipe on the auction house)." },
  }, function() return appSettings().use_known_recipes ~= false end, function(v) setApp("use_known_recipes", v) end)):SetPoint("TOPLEFT", 14, -208)
  page.status = ns.Wrap(ns.Text(page, "GameFontHighlightSmall"))
  local status = page.status
  status.hover = ns.HoverTip(status, function()
    if not status.more then return nil end
    local out = { "Your settings", status:GetText() or "" }
    for _, l in ipairs(status.more) do out[#out + 1] = l end
    return out
  end)
  page.reload = ns.Button(page, "Send to the app (reloads)", nil, function() ReloadUI() end, { kind = "primary", tip = {
    "Send to the app (reloads)", "Reloads your interface so the app reads your changes. About a minute later, Reload prices "
    .. "loads its lists with the new settings." } })

  page.updateBtn = ns.Button(page, "Update app + addon (reloads)", nil, function() ns.RequestUpdate() end, { tip = {
    "Update the app and this addon", "Reloads your interface so the app sees the request. Within a minute or two it downloads the "
    .. "new version, checks it, installs it (your settings and price history stay), installs the new addon and restarts.",
    "Then /reload (or restart WoW if it says so)." } })
  page.updateBtn:SetPoint("LEFT", page.reload, "RIGHT", 10, 0)

  -- the In game page: switches saved right away
  local g = outer.ingame
  heading(g, "In game (saved right away)", -30)
  add(ns.Switch(g, "Price lines in tooltips:", function() return ns.db.settings.tooltip and true or false end,
    function(v) ns.db.settings.tooltip = v end, "Item tooltips show the app's prices, your plan and live scans.")):SetPoint("TOPLEFT", 14, -52)
  add(ns.Switch(g, "Auction house panel:", function() return ns.db.settings.ahPanel and true or false end,
    function(v) ns.db.settings.ahPanel = v if ns.UpdateAHPanel then ns.UpdateAHPanel() end end,
    "The Gold Finder panel beside the auction house: Buy, Sell and Deals.")):SetPoint("TOPLEFT", 14, -78)
  add(ns.Switch(g, "Line to follow:", function() return ns.db.settings.routeLine ~= false end,
    function(v) ns.db.settings.routeLine = v if not v and ns.NavigateStop then ns.NavigateStop() end end,
    "A dotted line on your minimap and world map from where you are to the next stop: around mapped cliffs and through the passes between zones. Off: map pins only.")):SetPoint("TOPLEFT", 300, -52)
  add(ns.Switch(g, "Minimap button:", function() return not ns.db.settings.hideMinimap end,
    function(v) ns.db.settings.hideMinimap = not v if ns.minimap then ns.minimap:SetShown(v) end end,
    "The Gold Finder button on your minimap (/wgf opens the window too).")):SetPoint("TOPLEFT", 14, -104)
  -- added in 1.10 (kept after the others: their order is part of the saved layout)
  add(ns.Choice(page, "Prices from:", {
    { value = "all", label = "All history", tip = "Every snapshot the app has (charts and averages over all of it)." },
    { value = "24h", label = "Last 24h", tip = "Only the last 24 hours of history, counted back from the newest snapshot." },
    { value = "3d", label = "Last 3 days", tip = "Only the last 3 days of history, counted back from the newest snapshot." },
    { value = "7d", label = "Last 7 days", tip = "Only the last 7 days of history, counted back from the newest snapshot." },
    { value = "custom", label = "My dates", tip = "The dates you type on the Advanced page." },
  }, function()
    local r = appSettings().date_range
    if type(r) == "table" then r = r.preset end
    return r or "all"
  end, function(v)
    if v == "custom" then
      local s = appSettings()
      if not s.date_from and not s.date_to then outer.sub = "advanced" ns.RefreshOpen() return end
    end
    setApp("date_range", v)
  end)):SetPoint("TOPLEFT", 14, -234)
  local chart = add(ns.Choice(g, "Price chart:", {
    { value = "alt", label = "Alt-click", tip = "Alt-click any item (bags, chat links, lists) for its price chart." },
    { value = "ctrlalt", label = "Ctrl-Alt-click", tip = "Ctrl and Alt held while clicking an item: its price chart." },
    { value = "off", label = "Off", tip = "No price chart on clicks (/wgf chart <item> still works)." },
  }, function() return ns.db.settings.chartKey or "alt" end, function(v) ns.db.settings.chartKey = v end))
  chart:SetPoint("TOPLEFT", 14, -130)
  add(ns.Switch(g, "Enemy tooltips:", function() return ns.db.settings.mobTooltip ~= false end,
    function(v) ns.db.settings.mobTooltip = v end, "Hovering an enemy shows what it drops, gold and XP an hour at your level, how easy it is for you and the moves it has used.")):SetPoint("TOPLEFT", 300, -78)
  -- in a narrow window the choices' buttons get narrower so they stop at the edge
  page.about = ns.Wrap(ns.Text(page, "GameFontDisableSmall"), 2)
  -- the General page flows like a toolbar (a pair goes on one line when it fits, else on two), then
  -- the status, the buttons and the about line, each under the one before
  local general = page
  local flow = ns.Toolbar(general, -26)
  flow:Add(spending, { text = true, newLine = true })
  flow:Add(controls[1], { newLine = true })
  flow:Add(controls[2], { newLine = true })
  flow:Add(general.budgetNow, { text = true, at = 260 })
  flow:Add(appHead, { text = true, newLine = true })
  flow:Add(controls[3], { newLine = true })
  flow:Add(controls[4], { at = 300 })
  flow:Add(controls[5], { newLine = true })
  flow:Add(controls[6], { at = 300 })
  flow:Add(controls[7], { newLine = true })
  flow:Add(controls[8], { newLine = true })
  flow:Add(controls[13], { newLine = true })
  function outer:Layout(w)
    w = w or 600
    self.toolbar:Layout(w)
    local last = ns.Stack(general, flow:Layout(w), { general.status })
    general.reload:ClearAllPoints()
    general.reload:SetPoint("TOPLEFT", last, "BOTTOMLEFT", 12, -8)
    general.about:ClearAllPoints()
    general.about:SetPoint("TOPLEFT", general.reload, "BOTTOMLEFT", 0, -10)
    general.about:SetWidth(w - 16)
    chart:FitWidth(w - 14)
  end
  -- the general page's widgets are reached through the tab's page (as before)
  for _, k in ipairs({ "fixed", "budgetNow", "status", "reload", "updateBtn", "about" }) do outer[k] = page[k] end
  buildAdvanced(outer, add)
end

local function refresh(page)
  page.pageChoice:Update()
  local sub = page.sub or "general"
  page.general:SetShown(sub == "general")
  page.ingame:SetShown(sub == "ingame")
  page.advanced:SetShown(sub == "advanced")
  for _, c in ipairs(page.controls) do if c.Update then c:Update() end end
  local fixed = (ns.db.settings.budget or "all") == "fixed"
  page.fixed:SetShown(fixed)
  page.fixed.label:SetShown(fixed)
  page.budgetNow:SetText(string.format("Plans with %s of your %s.", ns.Money(ns.Budget()), ns.Money(GetMoney())))
  page:Layout(ns.PageWidth(page))
  page.status.more = nil
  if not ns.HasData() then
    page.status:SetText(ns.Tone("caution", "No data from the app yet: these settings reach the app once it's connected (Setup -> In-game addon)."))
  elseif pending() then
    page.status:SetText(ns.Tone("accent", "Changed here: click \"Send to the app\"."))
    page.status.more = { "It reloads your interface. About a minute later, Reload prices gets the app's lists with the new settings." }
  else
    page.status:SetText(ns.Tone("neutral", "These match the app. Change one, then click \"Send to the app\"."))
  end
  local d = ns.Data() or {}
  local u, asked = ns.UpdateInfo()
  page.updateBtn:SetShown(u.latest ~= nil and u.can ~= false and not asked)
  page.about:SetText(ns.UpdateText() or string.format("Addon %s.  App data for %s, %s.%s", ns.version or "?",
    d.character or "your character", d.generated and ("written " .. ns.Hours((time() - d.generated) / 3600) .. " ago") or "not written yet",
    (d.fdb and d.fdb.build) and ("  forever-db build " .. d.fdb.build .. ".") or ""))
end

ns.AddTab("settings", "Settings", build, refresh, 9)

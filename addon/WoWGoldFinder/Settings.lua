-- WoW Gold Finder: settings, on three pages: General (what you spend, used right here, and the app's
-- own settings: minimum profit, how many crafts, ...; those go to the app at your next /reload, and
-- its new lists come back with the reload after that), In game (a switch for every common feature)
-- and Advanced (the app's other settings, and the rest of the switches).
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
function ns.SayUpdates()
  local u = ns.UpdateInfo()
  local db = ns.db
  if u.done and u.done.to and db.updateSaid ~= "done " .. u.done.to then
    db.updateSaid = "done " .. u.done.to
    ns.Say("chatUpdates", ns.UpdateText())
  elseif u.latest and db.updateSaid ~= "out " .. u.latest then
    db.updateSaid = "out " .. u.latest
    ns.Say("chatUpdates", string.format("version %s is out. Settings -> \"Update app + addon\" updates both.", u.latest))
  end
end
ns.On("WGF_READY", function() ns.SayUpdates() end)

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

-------------------------------------------------------------------------------
-- a switch for every in-game feature: on unless you turn it off (ns.FeatureOn). An entry is
-- {key, label, hover}, or {key, label, hover, get, set} for an older setting with its own key.
-------------------------------------------------------------------------------
local TOP = 26          -- the page choice's row
local NOTE_END = 312    -- where the Advanced page's app settings end (the note takes 2 lines when narrow)
local function feature(key, label, tip, apply)
  return { key, label, tip, function() return ns.FeatureOn(key) end,
           function(v) ns.SetFeature(key, v) if apply then apply(v) end end }
end
local function own(key, label, tip, onByDefault, apply)
  return { key, label, tip,
           function() if onByDefault then return ns.db.settings[key] ~= false end return ns.db.settings[key] and true or false end,
           function(v) ns.db.settings[key] = v if apply then apply(v) end end }
end
local function panel() if ns.UpdateAHPanel then ns.UpdateAHPanel() end end
local INGAME_SWITCHES = {
  { "Tooltips", {
    own("tooltip", "Prices in item tooltips", "Item tooltips show the app's prices, your plan and live scans."),
    own("mobTooltip", "Enemy tooltips", "Hovering an enemy shows its drops, gold and XP an hour, how easy it is and its moves.", true),
    feature("rowTips", "Hover on list rows", "Hovering a row in this window shows more about it."),
    feature("travelTips", "Travel times in tooltips", "Tooltips say how long it takes to get to a place."),
  } },
  { "Auction house", {
    own("ahPanel", "Auction house panel", "The Gold Finder panel beside the auction house: Buy, Sell and Deals.", false, panel),
    feature("autoScan", "Scan when it opens", "Scans the auction house (or your tasks' items) when you open it."),
    feature("ahDeals", "Highlight deals", "Listings under your price limit show under Deals as you search.", panel),
    feature("ahTrade", "Buy and post buttons", "Buy and Post buttons in a row's details, at the auction house.",
      function() panel() if ns.RepaintTrades then ns.RepaintTrades() end end),
    feature("undercut", "Undercut watch", "Your auctions: undercut tags, Keep or Repost, Cancel; alerts in the app.",
      function(v) if ns.UndercutSwitch then ns.UndercutSwitch(v) end panel() end),
  } },
  { "Quests and the map", {
    feature("tracker", "Quest tracker", "Your Gold Finder quests and their steps on screen.", function() ns.UpdateTracker() end),
    feature("autoAdvance", "Next stop by itself", "Arriving at a stop moves the pin on to the next one."),
    feature("pins", "Map pins", "Quests, Track and the Pin buttons put a pin on your map."),
    own("routeLine", "Line to follow", "A dotted line on your minimap and world map to the next stop.", true,
      function(v) if not v and ns.NavigateStop then ns.NavigateStop() end end),
    feature("routeDots", "Route dots on the world map", "A yellow dot for every spot a node can spawn on your route.",
      function() if ns.DrawRouteDots then ns.DrawRouteDots() end end),
    feature("flyTo", "Flight paths and boats", "Far away, the line leads to a flight master or a dock first."),
  } },
  { "Chat", {
    feature("chatQuests", "Quest messages", "Quest accepted, stop reached, quest complete."),
    feature("chatPins", "Pin messages", "What was pinned on your map, and where."),
    feature("shareSend", "Post quests to party", "Shift-click (or Post to party chat) posts a quest in party chat."),
    feature("shareReceive", "Quests your party shares", "Quests party members share show under Party, Shared quests."),
  } },
  { "Other", {
    feature("alerts", "Price alerts", "Says in chat when one of your price alerts goes off."),
    feature("session", "Session tracker", "This session's gold and gold an hour in the title bar.",
      function(v) if ns.SessionSwitch then ns.SessionSwitch(v) end end),
    { "hideMinimap", "Minimap button", "The Gold Finder button on your minimap (/wgf opens the window too).",
      function() return not ns.db.settings.hideMinimap end,
      function(v) ns.db.settings.hideMinimap = not v if ns.minimap then ns.minimap:SetShown(v) end end },
  } },
}
local ADVANCED_SWITCHES = {
  { "Tooltip lines", {
    feature("tipBuyers", "What buyers pay", "What buyers pay (or the asking price when nobody has bought at it)."),
    feature("tipMarket", "Market value and cheapest", "The market value and the cheapest listing; for an item not listed now, when it last was."),
    feature("tipSold", "Sold a day", "How many sell a day."),
    feature("tipLive", "Live price", "What a scan at the auction house just found."),
    feature("tipVendor", "Vendor price", "What a vendor pays for it."),
    feature("tipBlackwater", "Blackwater price", "What it goes for at Blackwater."),
    feature("tipCraft", "Crafting profit", "What crafting it costs and makes, when you can craft it."),
    feature("tipPlan", "Your plan's buy limit", "Your plan: buy so many at or under a price."),
    feature("tipBox", "What's inside", "Clams, trunks and lockboxes: what's inside, and open or sell."),
    feature("tipAge", "How old the prices are", "Says when the app's prices are over 3 hours old."),
    feature("tipChart", "Price chart key", "The line saying which click opens the price chart."),
    feature("tipReward", "Quest reward value", "XP quests: what the money and the reward items are worth."),
  } },
  { "Auction house panel", {
    feature("ahBuy", "Shopping list (Buy)", "Buy: your plan's shopping list and your quests' buys.", panel),
    feature("ahSell", "Sell suggestions (Sell)", "Sell: what in your bags is worth posting, and at what price.", panel),
  } },
  { "Quests", {
    feature("autoFinish", "Finish quests by themselves", "A quest whose steps are all done finishes and records how it went."),
    feature("tomtom", "Use TomTom", "With TomTom installed, quest stops use its waypoints."),
    feature("sounds", "Sounds", "A sound when you reach a stop or finish a quest."),
  } },
  { "Messages", {
    feature("chatRoute", "Line and travel messages", "Lifts, ledges and where to fly on the way."),
    feature("chatScan", "Scan messages", "What an auction house scan found."),
    feature("chatParty", "Party messages", "Party sync steps and quests shared with you."),
    feature("chatUpdates", "Update notices", "Says when a new version is out or was installed."),
    own("share", "Party addons can accept", "Posting a quest also sends it to party members' addons, so they can accept it."),
  } },
  { "What the addon records", {
    feature("killTiming", "Time your fights", "Measures your kill speed for the farming estimates."),
    own("recordMoves", "Record enemy moves", "Remembers the moves enemies use (for their tooltips).", true),
    feature("recordCreatures", "Record enemy levels", "Remembers each enemy's level and elite or rare mark, for the ones the app has no data on."),
    feature("recordModels", "Record creature models", "Notes the 3D model of creatures you target or hover, for the Enemies tab."),
    feature("recordNodes", "Record nodes you gather", "Remembers where you gathered, so routes skip empty spots."),
    feature("recordLoot", "Record what enemies drop", "Counts what enemies drop, for the ones the app has no loot data on."),
    feature("recordRecipes", "Read the recipes you know", "Reads them when a profession window opens, so Crafting lists only those."),
    feature("recordTrainers", "Record trainer lists", "Remembers what profession trainers teach, at what skill and cost."),
    feature("recordVendors", "Record merchant lists", "Remembers what merchants sell and for how much."),
  } },
}
-- every switch, for the harness and /wgf: {key, label, hover, get, set, page}
ns.SWITCHES = {}
for _, x in ipairs({ { INGAME_SWITCHES, "ingame" }, { ADVANCED_SWITCHES, "advanced" } }) do
  for _, grp in ipairs(x[1]) do
    for _, sw in ipairs(grp[2]) do
      ns.SWITCHES[#ns.SWITCHES + 1] = { key = sw[1], label = sw[2], tip = sw[3], get = sw[4], set = sw[5], page = x[2], group = grp[1] }
    end
  end
end

-- the groups' headings and switches in a frame
local function switchGroups(parent, groups, add)
  local out = {}
  for _, grp in ipairs(groups) do
    local g = { head = ns.OneLine(ns.Text(parent, "GameFontNormal")), switches = {} }
    g.head:SetText(grp[1])
    for _, sw in ipairs(grp[2]) do
      local w = add(ns.Switch(parent, sw[2], sw[4], sw[5], sw[3], { first = true }))
      w.key = sw[1]
      g.switches[#g.switches + 1] = w
    end
    out[#out + 1] = g
  end
  return out
end

-- lays the groups out from y down in columns (as many as fit, at most 3) -> the y under the last
local function layoutGroups(frame, groups, y, w)
  local cols = math.max(1, math.min(3, math.floor((w + 16) / 300)))
  local colW = math.floor((w - 16 * (cols - 1)) / cols)
  for _, g in ipairs(groups) do
    g.head:ClearAllPoints()
    g.head:SetPoint("TOPLEFT", frame, "TOPLEFT", 2, y)
    g.head:SetPoint("TOPRIGHT", frame, "TOPRIGHT", -2, y)
    y = y - 22
    for n, sw in ipairs(g.switches) do
      local c, r = (n - 1) % cols, math.floor((n - 1) / cols)
      sw:ClearAllPoints()
      sw:SetPoint("TOPLEFT", frame, "TOPLEFT", 14 + c * (colW + 16), y - r * 26)
      sw:SetWidth(colW - 14)
      sw.caption:SetWidth(colW - 14 - 60)
    end
    y = y - math.ceil(#g.switches / cols) * 26 - 8
  end
  return y
end

-- the Advanced page: the rest of the app's "My Character -> Advanced"
local function buildAdvanced(page, add)
  local box = CreateFrame("Frame", nil, page)
  box:SetAllPoints()
  box:Hide()
  page.advanced = box
  box.scroll = CreateFrame("ScrollFrame", nil, box, "UIPanelScrollFrameTemplate")
  box.scroll.scrolls = true
  box.scroll:SetPoint("TOPLEFT", 0, -TOP)
  box.scroll:SetPoint("BOTTOMRIGHT", -24, 0)
  local a = CreateFrame("Frame", nil, box.scroll)
  a:SetSize(560, 300)
  box.scroll:SetScrollChild(a)
  box.content = a
  heading(a, "Auction house costs (sent to the app at your next /reload)", -4)
  add(numberBox(a, "Your faction's AH cut (%):", 14, -26, 50,
    function() local r = appSettings().faction_cut return r and math.floor(r * 1000 + 0.5) / 10 end,
    function(v) setApp("faction_cut", math.min(90, math.max(0, v)) / 100) end, "What your faction's auction house keeps of each sale (Forever: 5%)."))
  add(numberBox(a, "Blackwater cut (%):", 300, -26, 50,
    function() local r = appSettings().blackwater_cut return r and math.floor(r * 1000 + 0.5) / 10 end,
    function(v) setApp("blackwater_cut", math.min(90, math.max(0, v)) / 100) end, "What Blackwater keeps of each sale (Forever: 15%)."))
  add(numberBox(a, "Deposit, your faction (% of vendor price):", 14, -52, 50,
    function() local r = appSettings().deposit_faction return r and math.floor(r * 100 + 0.5) end,
    function(v) setApp("deposit_faction", math.min(1000, math.max(0, v)) / 100) end,
    "The deposit for a 24-hour posting as a share of what a vendor pays (Forever: 60%). Lost when it doesn't sell."))
  add(numberBox(a, "Deposit, Blackwater (%):", 14, -78, 50,
    function() local r = appSettings().deposit_blackwater return r and math.floor(r * 100 + 0.5) end,
    function(v) setApp("deposit_blackwater", math.min(1000, math.max(0, v)) / 100) end, "Blackwater's 24-hour deposit (Forever: 300% of the vendor price)."))
  add(ns.Choice(a, "Auction length you post:", {
    { value = 2, label = "2 hours" }, { value = 8, label = "8 hours" }, { value = 24, label = "24 hours" },
  }, function() return appSettings().post_hours or 24 end, function(v) setApp("post_hours", v) end)):SetPoint("TOPLEFT", 14, -104)
  heading(a, "Estimates", -138)
  add(numberBox(a, "Price memory (days):", 14, -160, 40,
    function() return appSettings().history_days end, function(v) setApp("history_days", math.min(14, math.max(1, math.floor(v)))) end,
    "How many days of history count as an item's usual price (for flips and trend targets)."))
  add(numberBox(a, "Kills an hour:", 300, -160, 50,
    function() return appSettings().kill_rate end, function(v) setApp("kill_rate", math.min(400, math.max(1, v))) end,
    "For skinning and farming estimates until the addon has measured your own kill speed."))
  add(ns.Switch(a, "Collect the other faction's AH:", function() return appSettings().track_other_faction ~= false end,
    function(v) setApp("track_other_faction", v) end,
    "The app also reads the other faction's auction house (for price comparisons).")):SetPoint("TOPLEFT", 14, -186)
  heading(a, "Your own dates (for \"Prices from\")", -220)
  local function dateBox(label, x, key)
    local fs = ns.Text(a, "GameFontHighlight")
    fs:SetPoint("TOPLEFT", x, -242)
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
  a.useDates:SetPoint("TOPLEFT", 440, -240)
  a.note = ns.Text(a, "GameFontDisableSmall")
  a.note:SetPoint("TOPLEFT", 14, -274)
  a.note:SetPoint("TOPRIGHT", -2, -274)
  a.note:SetText("All of these go to the app with \"Send to the app\" on the General page (it reloads your interface).")
  box.from, box.to, box.useDates, box.note = a.from, a.to, a.useDates, a.note
  -- the rest of the in-game switches (the common ones are on the In game page)
  a.switchHead = heading(a, "More switches (saved right away)", -NOTE_END)
  box.groups = switchGroups(a, ADVANCED_SWITCHES, add)
  function box:Layout(w)
    local cw = math.max(200, w - 24)
    a:SetWidth(cw)
    a:SetHeight(-layoutGroups(a, self.groups, -NOTE_END - 24, cw) + 8)
  end
end

local function build(page)
  local tab = page  -- (the tab's page: "page" means the General page further down)
  local controls = {}
  page.controls = controls
  local function add(c) controls[#controls + 1] = c return c end
  -- row 1: which page (no caption); each page starts under it
  page.pageChoice = ns.Choice(page, nil, {
    { value = "general", label = "General", tip = "What you spend, the app's main settings, sending them to the app, updates." },
    { value = "ingame", label = "In game", tip = "A switch for every feature: tooltips, the auction house, quests and the map, chat." },
    { value = "advanced", label = "Advanced", tip = "Auction house cuts and deposits, auction length, estimates, your own dates, more switches." },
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

  -- the In game page: the price chart key, then a switch for every common feature (saved right
  -- away; they scroll in a small window)
  local g = outer.ingame
  local pricesFrom = add(ns.Choice(page, "Prices from:", {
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
  end))
  pricesFrom:SetPoint("TOPLEFT", 14, -234)
  local chart = add(ns.Choice(g, "Price chart:", {
    { value = "alt", label = "Alt-click", tip = "Alt-click any item (bags, chat links, lists) for its price chart." },
    { value = "ctrlalt", label = "Ctrl-Alt-click", tip = "Ctrl and Alt held while clicking an item: its price chart." },
    { value = "off", label = "Off", tip = "No price chart on clicks (/wgf chart <item> still works)." },
  }, function() return ns.db.settings.chartKey or "alt" end, function(v) ns.db.settings.chartKey = v end))
  chart:SetPoint("TOPLEFT", 14, -(TOP + 4))
  g.scroll = CreateFrame("ScrollFrame", nil, g, "UIPanelScrollFrameTemplate")
  g.scroll.scrolls = true
  g.scroll:SetPoint("TOPLEFT", 0, -(TOP + 32))
  g.scroll:SetPoint("BOTTOMRIGHT", -24, 0)
  g.content = CreateFrame("Frame", nil, g.scroll)
  g.content:SetSize(560, 300)
  g.scroll:SetScrollChild(g.content)
  g.groups = switchGroups(g.content, INGAME_SWITCHES, add)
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
  flow:Add(pricesFrom, { newLine = true })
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
    local cw = math.max(200, w - 24)
    g.content:SetWidth(cw)
    g.content:SetHeight(-layoutGroups(g.content, g.groups, -2, cw) + 8)
    self.advanced:Layout(w)
  end
  -- the general page's widgets are reached through the tab's page (as before)
  for _, k in ipairs({ "fixed", "budgetNow", "status", "reload", "updateBtn", "about" }) do outer[k] = page[k] end
  buildAdvanced(outer, add)
  outer:Layout(ns.PageWidth(outer))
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

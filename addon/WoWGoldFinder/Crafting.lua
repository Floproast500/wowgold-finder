-- WoW Gold Finder: profitable crafts for your profession skills right now (read live from the
-- game), and the ones that unlock in the next few points. Same numbers as the app's Crafting tab.
local ADDON, ns = ...
if not CreateFrame then return end

local LIST_MAX = 40

-- your live skill per profession: by skill line id and by name
local function liveSkills()
  local byId, byName = {}, {}
  for _, p in ipairs((ns.Professions())) do
    if p.id then byId[p.id] = p.skill end
    if p.name then byName[p.name] = p.skill end
  end
  return byId, byName
end

-- skill for one crafting row: live from the game, or the app's (as of your last logout)
function ns.CraftSkill(r, byId, byName)
  return (r.pid and byId and byId[r.pid]) or (r.prof and byName and byName[r.prof]) or r.have
end

-- the skill-up colour of a recipe at this skill (Classic rules): orange below yellow, yellow up
-- to halfway to grey, then green, grey from the grey level on
function ns.RecipeColor(r, skill)
  if not skill or skill < (r.skill or 1) or not r.yellow or not r.grey then return nil end
  if skill < r.yellow then return "orange" end
  if skill >= r.grey then return "grey" end
  if skill < math.floor((r.yellow + r.grey) / 2) then return "yellow" end
  return "green"
end

local SKILLUP_RANK = { orange = 1, yellow = 2, green = 3, grey = 4 }

-- does a craft match what you typed (recipe, the item it makes, profession, category)?
function ns.CraftMatches(r, q)
  if not q or q == "" then return true end
  q = q:lower()
  for _, s in ipairs({ r.recipe, r.title, r.prof, r.cat, r.item and ns.ItemName(r.item) }) do
    if s and s:lower():find(q, 1, true) then return true end
  end
  return false
end

-- crafting rows for these skills. show: "now" (you can craft them) or "soon" (unlock within the
-- next points). Leaves out recipes you don't know when "Only recipes my character knows" is on,
-- and ones that don't match q. -> {{task, skill, away (points to go), color}}
function ns.CraftRows(show, byId, byName, unproven, q)
  local out = {}
  local d = ns.Data() or {}
  local onlyKnown = ns.AppSettings and ns.AppSettings().use_known_recipes
  for _, r in ipairs(d.crafting or {}) do
    local skill = ns.CraftSkill(r, byId, byName)
    if skill and (unproven or r.verified) and not (onlyKnown and r.known == false) and ns.CraftMatches(r, q) then
      local away = (r.skill or 1) - skill
      if (show == "now" and away <= 0) or (show == "soon" and away > 0) then
        out[#out + 1] = { task = r, skill = skill, away = away, color = ns.RecipeColor(r, skill) }
      end
    end
  end
  return out
end

function ns.CraftSorter(by)
  return function(a, b)
    if by == "each" then return (a.task.each or 0) > (b.task.each or 0) end
    if by == "roi" and (a.task.roi or 0) ~= (b.task.roi or 0) then return (a.task.roi or 0) > (b.task.roi or 0) end
    if by == "rpd" and (a.task.rpd or 0) ~= (b.task.rpd or 0) then return (a.task.rpd or 0) > (b.task.rpd or 0) end
    if by == "skillup" then
      local ra, rb = SKILLUP_RANK[a.color or "grey"] or 5, SKILLUP_RANK[b.color or "grey"] or 5
      if ra ~= rb then return ra < rb end
    end
    if by == "unlock" and a.away ~= b.away then return a.away < b.away end
    return ns.Expected(a.task) > ns.Expected(b.task)
  end
end

local function colorize(text, color)
  local c = color and ns.COLOR_RGB[color]
  if not c then return text end
  return string.format("|cff%02x%02x%02x%s|r", c[1] * 255, c[2] * 255, c[3] * 255, text)
end

-- "N recipes available, M profitable; K below your minimums (best: X)"
local function metaText(shown)
  local m = (ns.Data() or {}).crafting_meta
  if not m then return "" end
  local parts = { string.format("%d recipes available to you", m.craftable or 0) }
  local below = (m.skipped or {})["below your minimums"]
  if below and below > 0 and m.best and m.best.recipe then
    parts[#parts + 1] = string.format("%d more profitable but under your minimums (best: %s, %s): lower them in Settings",
      below, m.best.recipe, ns.Money(m.best.total or 0))
  end
  if (m.pending or 0) > 0 then parts[#parts + 1] = "the app is still downloading recipes" end
  return table.concat(parts, "; ") .. "."
end

local function build(page)
  -- row 1: Craft now / Coming up (no caption), Find on the right; row 2: unproven and the sort
  page.what = ns.Choice(page, nil, {
    { value = "now", label = "Craft now", tip = "Recipes your skill is high enough for right now." },
    { value = "soon", label = "Coming up", tip = "Recipes that unlock in your next 50 skill points, and where to train." },
  }, function() return ns.db.settings.craftShow or "now" end,
     function(v)
       ns.db.settings.craftShow = v
       if v == "soon" and ns.db.settings.craftSort == "skillup" then ns.db.settings.craftSort = "unlock" end
       if v == "now" and ns.db.settings.craftSort == "unlock" then ns.db.settings.craftSort = "profit" end
       ns.RefreshOpen()
     end)
  page.search = ns.SearchBox(page, "Find:", 140, function(text) ns.db.settings.craftQuery = text ns.RefreshOpen() end)
  page.show = ns.ToggleButton(page, "Include unproven", function() return ns.db.settings.unproven end,
    function(v) ns.db.settings.unproven = v and true or false ns.RefreshOpen() end,
    "Also crafts priced from what sellers ask. Riskier: nobody may buy at that price.")
  page.sort = ns.Cycle(page, "Sort:", {
    { value = "profit", label = "Profit" },
    { value = "each", label = "Per craft" },
    { value = "skillup", label = "Skill-ups" },
    { value = "roi", label = "Return" },
    { value = "rpd", label = "Return per day" },
    { value = "unlock", label = "Unlocks first" },
  }, function() return ns.db.settings.craftSort or "profit" end,
     function(v) ns.db.settings.craftSort = v ns.RefreshOpen() end)
  page.sort.tipTitle = "Sort the crafts"
  page.toolbar = ns.Toolbar(page, 0)
  page.toolbar:Add(page.what)
  page.toolbar:Add(page.search, { right = true })
  page.toolbar:Add(page.show, { newLine = true })
  page.toolbar:Add(page.sort)
  page.skills = ns.Wrap(ns.Text(page, "GameFontHighlight"))
  page.detail = ns.Wrap(ns.Text(page, "GameFontHighlightSmall"))
  page.detailHover = ns.HoverTip(page.detail, function()
    local m = metaText()
    return m ~= "" and { "Your recipes", m } or nil
  end)
  page.list = ns.List(page, 38)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  function page:Layout(w)
    ns.Stack(self, self.toolbar:Layout(w), { self.skills, self.detail }, self.list)
  end
  page.hint = ns.Hint(page, "Click a craft for details. Colours: skill-up chance.",
    { "Start a craft as a quest from its details: buy the materials, craft, post.", "Shift-click: post it to party chat.",
      "Orange: always a skill point. Yellow: usually. Green: sometimes. Grey: none." })
end

local function craftTip(e, active)
  local t = e.task
  local lines = { (t.recipe or t.title or "?") .. (t.prof and ("  |cffaaaaaa(" .. t.prof .. ")|r") or "") }
  if e.away > 0 then
    lines[#lines + 1] = ns.Tone("neutral", string.format("Unlocks at %s %d: %d more points (you have %d).", t.prof or "skill", t.skill or 0, e.away, e.skill))
  elseif e.color then
    local say = { orange = "always gives a skill point", yellow = "usually gives a skill point",
                  green = "sometimes gives a skill point", grey = "no more skill points" }
    lines[#lines + 1] = colorize("Skill-up: " .. say[e.color], e.color)
  end
  if t.known ~= true and t.how then
    -- from a trainer, a quest, with the profession... or not on Forever
    lines[#lines + 1] = ns.Tone("neutral", t.how .. (t.how == "Not on Forever" and ": no trainer or recipe teaches it here." or "."))
  end
  if t.known == false then
    if t.learn then
      lines[#lines + 1] = string.format("|cffff9933You don't know this recipe yet.|r Recipe: %s%s", ns.ItemName(t.learn.item),
        (t.learn.price or 0) > 0 and (" (on the auction house for " .. ns.Money(t.learn.price) .. ")") or "")
      if t.learn.where then lines[#lines + 1] = "  " .. t.learn.where end
    elseif not t.how then
      lines[#lines + 1] = "|cffff9933You don't know this recipe yet: learn it from your trainer.|r"
    end
  end
  lines[#lines + 1] = string.format("|cff40ff40Expected profit: +%s|r for %d craft%s (%s each)%s%s", ns.Money(ns.Expected(t)),
    t.crafts or 1, (t.crafts or 1) == 1 and "" or "s", ns.Money(t.each or 0), ns.IfAllSells(t),
    t.verified and "" or "  |cffff9933(unproven: priced from asking prices)|r")
  if t.sell then
    lines[#lines + 1] = string.format("Sells for %s each%s", ns.Money(t.sell), t.spd and string.format(", about %g sold a day", t.spd) or "")
  elseif t.to == "Vendor" then
    lines[#lines + 1] = "Sell it to a vendor"
  end
  -- the app's numbers: output, return, how fast it sells, what's listed, deposit risk
  local nums = {}
  if (t.out or 1) > 1 then nums[#nums + 1] = string.format("makes %d per craft", t.out) end
  if t.roi then nums[#nums + 1] = string.format("return %d%%", math.floor(t.roi * 100 + 0.5)) end
  if t.rpd then nums[#nums + 1] = string.format("%.1f%% a day", t.rpd * 100) end
  if t.days then nums[#nums + 1] = "sells in ~" .. ns.Hours(t.days * 24) end
  if #nums > 0 then lines[#lines + 1] = table.concat(nums, "  -  ") end
  local mkt = {}
  if t.listed then mkt[#mkt + 1] = string.format("%d listed now", t.listed) end
  if t.paid then mkt[#mkt + 1] = "buyers paid " .. ns.Money(t.paid) end
  if t.hist then mkt[#mkt + 1] = "usual price " .. ns.Money(t.hist) end
  if (t.depo or 0) > 0 then mkt[#mkt + 1] = "deposit risk " .. ns.Money(t.depo) end
  if #mkt > 0 then lines[#lines + 1] = "|cffaaaaaa" .. table.concat(mkt, "  -  ") .. "|r" end
  if t.cat then lines[#lines + 1] = "|cffaaaaaaCategory: " .. t.cat .. "|r" end
  if t.station then lines[#lines + 1] = ns.IconText("craft", 12) .. " Needs: " .. t.station end
  if t.cd then
    lines[#lines + 1] = ns.IconText("time", 12) .. string.format(" Cooldown: once every %s%s", ns.Hours(t.cd),
      t.cdg and (" (shared with other " .. t.cdg .. " crafts)") or "")
  end
  if t.bop then lines[#lines + 1] = "|cffff9933Binds when picked up: sell it to a vendor, it can't go on the auction house.|r" end
  if t.raw and t.raw > 0 then
    lines[#lines + 1] = string.format("Selling these materials raw would net %s; crafting turns them into %s (%s%s).",
      ns.Money(t.raw), ns.Money(t.raw + (t.vsraw or 0)), (t.vsraw or 0) >= 0 and "+" or "", ns.Money(t.vsraw or 0))
  end
  if t.limit then lines[#lines + 1] = "|cffaaaaaaHow many: limited by " .. t.limit .. "|r" end
  lines[#lines + 1] = " "
  lines[#lines + 1] = "Materials for one craft:"
  for _, g in ipairs(t.reagents or {}) do
    local have = ns.Count(g[1])
    lines[#lines + 1] = string.format("  %d x %s: %s%s%s%s", g[2], ns.ItemName(g[1]),
      (g[3] or 0) > 0 and ns.Money(g[3]) or "?", g[4] ~= "" and ("  |cffaaaaaa(" .. g[4] .. ")|r") or "",
      g[5] == 1 and "  |cff9fd0ffyou can gather it|r" or "",
      have > 0 and string.format("  |cff40ff40you have %d|r", have) or "")
  end
  -- the whole shopping list, in the quest's order
  local steps = {}
  for _, st in ipairs(t.steps or {}) do
    local d = st["do"]
    if d == "buy" or d == "vendor_buy" or d == "have" or d == "learn" or (d == "craft" and st.item ~= t.item) then
      local have = st.item and ns.Count(st.item) or 0
      local extra = ""
      if (d == "buy" or d == "vendor_buy") and have > 0 then extra = string.format("  |cff40ff40(you have %d)|r", have) end
      steps[#steps + 1] = "  " .. (ns.StepText and ns.StepText(st, t) or d) .. extra
    end
  end
  if #steps > 0 then
    lines[#lines + 1] = " "
    lines[#lines + 1] = string.format("To get for %d craft%s:", t.crafts or 1, (t.crafts or 1) == 1 and "" or "s")
    for _, l in ipairs(steps) do lines[#lines + 1] = l end
  end
  lines[#lines + 1] = " "
  if active then
    lines[#lines + 1] = ns.Tone("pos", "You're on this quest (see your tracker).")
    ns.TipFooter(lines, { shift = "post it to party chat" })
  elseif e.away > 0 then
    lines[#lines + 1] = "|cffaaaaaaYou can start it once your skill is high enough.|r"
    ns.TipFooter(lines, { shift = "post it to party chat" })
  else
    ns.TipFooter(lines, { click = "start this as a quest", shift = "post it to party chat" })
  end
  return lines
end

local function refresh(page)
  if (page.search:GetText() or "") ~= (ns.db.settings.craftQuery or "") then page.search:SetText(ns.db.settings.craftQuery or "") end
  page.what:Update()
  page.show:Update()
  page.sort:Update()
  page:Layout(ns.PageWidth(page))
  local d = ns.Data()
  if not ns.HasData() or not d.crafting then
    page.skills:SetText("No crafting data from the app yet.")
    page.detail:SetText("In the app: Setup -> In-game addon -> Install addon (or Update), then type /reload here.")
    page.list:Set({}, "Once the app has sent its data, the most profitable crafts for your skill appear here.")
    return
  end
  local byId, byName = liveSkills()
  -- your crafting professions (the ones the app has recipes for)
  local seen, parts = {}, {}
  for _, r in ipairs(d.crafting) do
    local key = r.prof or r.pid
    if key and not seen[key] then
      seen[key] = true
      local sk = ns.CraftSkill(r, byId, byName)
      if sk then parts[#parts + 1] = (r.prof or "?") .. " " .. sk end
    end
  end
  table.sort(parts)
  page.skills:SetText(#parts > 0 and ("Your crafting skills: " .. table.concat(parts, ", ") .. "  |cffaaaaaa(live)|r")
    or "No profitable crafts for your professions right now.")
  local show = ns.db.settings.craftShow or "now"
  local by = ns.db.settings.craftSort or "profit"
  local house = ns.House and ns.House() or "home"
  local entries, gone = {}, 0
  local q = ns.db.settings.craftQuery
  for _, e in ipairs(ns.CraftRows(show, byId, byName, ns.db.settings.unproven, q)) do
    local now = e.task
    if ns.ApplyLive and show == "now" then now = ns.ApplyLive(e.task, house) end
    if now then
      e.task = now
      entries[#entries + 1] = e
    else
      gone = gone + 1
    end
  end
  table.sort(entries, ns.CraftSorter(by))
  local total = 0
  for i = 1, math.min(5, #entries) do total = total + ns.Expected(entries[i].task) end
  if show == "now" then
    page.detail:SetText(#entries > 0 and string.format("%d profitable crafts you can make now; the top 5 make about |cff40ff40+%s|r.%s",
      #entries, ns.Money(total), gone > 0 and (" " .. ns.Tone("neg", string.format("%d dropped: their cheap materials are gone (checked live).", gone))) or "")
      or "Nothing profitable to craft at your skill right now. Try \"Coming up\" or \"Include unproven\".")
  else
    page.detail:SetText(#entries > 0 and string.format("%d profitable crafts unlock in your next 50 skill points.", #entries)
      or "No profitable crafts unlock in your next 50 skill points.")
  end
  local rows = {}
  -- Coming up: where to train your crafting professions first (M6; gathering trainers are on Gathering)
  if show == "soon" and ns.TrainingRows then
    local train = ns.TrainingRows(nil, nil, function(name) return not (ns.GATHERING_PROFS or {})[name] end)
    if #train > 0 then
      rows[#rows + 1] = { header = "Where to train" }
      for _, t in ipairs(train) do rows[#rows + 1] = t end
      if #entries > 0 then rows[#rows + 1] = { header = "Recipes coming up" } end
    end
  end
  for i = 1, math.min(LIST_MAX, #entries) do
    local e = entries[i]
    local t = e.task
    local active = ns.db.quests[t.id]
    local sub = {}
    if e.away > 0 then
      sub[#sub + 1] = ns.Tone("neutral", string.format("at %s %d (+%d)", t.prof or "skill", t.skill or 0, e.away))
    end
    sub[#sub + 1] = string.format("%d x, %s each", t.crafts or 1, ns.Money(t.each or 0))
    sub[#sub + 1] = (t.cost or 0) > 0 and ("materials " .. ns.Money(t.cost)) or "no materials to buy"
    if t.to == "Vendor" then
      sub[#sub + 1] = "sell to a vendor"
    elseif t.spd then
      sub[#sub + 1] = string.format("%g sold/day", t.spd)
    end
    if t.known == false then sub[#sub + 1] = "learn it first" end
    if t.cd then sub[#sub + 1] = "every " .. ns.Hours(t.cd) end
    if t.station then sub[#sub + 1] = "needs " .. t.station end
    rows[#rows + 1] = {
      icon = "craft",
      left = colorize(t.recipe or t.title or "?", e.color),
      right = (by == "unlock" and e.away > 0) and ns.Tone("neutral", string.format("in %d points", e.away)) or ns.TaskNumber(t, by),
      badge = active and ns.Badge("active") or (not t.verified and ns.Badge("unproven"))
        or (t.known == false and ns.Badge("later", "learn it first")) or (t.partial and ns.Badge("kind", "fewer left")) or nil,
      sub = table.concat(sub, "  -  "),
      tip = craftTip(e, active), share = t,
      onClick = function()
        if IsShiftKeyDown() and ns.ShareQuest then ns.ShareQuest(t)
        elseif not active and e.away <= 0 then ns.Accept(t) end
      end,
    }
  end
  local hidden = 0
  if not ns.db.settings.unproven then hidden = #ns.CraftRows(show, byId, byName, true, q) - #ns.CraftRows(show, byId, byName, false, q) end
  local empty
  if q and q ~= "" and #entries == 0 then
    empty = string.format("No crafts match \"%s\".", q)
  elseif hidden > 0 then
    empty = string.format("No proven crafts here, but %d unproven one%s: click \"Include unproven\" to see %s "
      .. "(priced from asking prices, so riskier).", hidden, hidden == 1 and "" or "s", hidden == 1 and "it" or "them")
  elseif show == "now" then
    empty = "Nothing profitable to craft at your skill right now. Try \"Coming up\"."
  else
    empty = "No profitable crafts unlock in your next 50 skill points."
  end
  if #entries == 0 then page.detail:SetText("") end
  page.list:Set(rows, empty)
end

ns.AddTab("crafting", "Crafting", build, refresh, 1.5)
ns.On("WGF_SKILLS", ns.RefreshOpen)

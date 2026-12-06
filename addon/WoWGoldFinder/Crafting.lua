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
-- to halfway to grey, then green, grey from the grey level on (a recipe you know is craftable
-- whatever skill the data says it needs)
function ns.RecipeColor(r, skill)
  if not skill or (skill < (r.skill or 1) and r.known ~= true) or not r.yellow or not r.grey then return nil end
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

-- what your filters on the tab leave out: recipes you don't know (when "Known recipes only" is on)
-- and crafts under your minimum profit or return. The app sends the crafts under your minimums
-- too, each with its numbers, so changing a minimum here shows at once.
local function filters()
  local get = ns.AppSetting or function() return nil end
  local m = ns.Minimums and ns.Minimums("crafting") or { gold = 0, roi = 0 }
  -- (as the app: Known recipes only needs the list of them; with none read, your skill decides)
  local meta = (ns.Data() or {}).crafting_meta
  return { known = get("use_known_recipes") ~= false and not (meta and meta.known_list == false), gold = m.gold, roi = m.roi }
end

-- is a craft under your minimums? The app's rule (planner.meets_minimums): the whole batch's
-- expected profit (what sells within 2 days) is under the minimum profit, or under the minimum
-- return on what its materials cost, or it's expected to lose money
function ns.CraftUnder(r, f)
  f = f or filters()
  return ns.UnderMins(r, f.gold, f.roi)
end

-- a craft at your Max crafts and Own materials. The app works each craft out at every Max crafts
-- choice and both Own materials (your own first, the rest bought; the number of crafts with the
-- best total, deposits counted) and sends them all: r.v[key] picks one of r.vs (0: no profit
-- there). This only picks one, so the numbers are the app's own at those settings, and changes show
-- at once.
function ns.CraftAdjust(r)
  if not r.vs or not r.v then return r end
  local get = ns.AppSetting or function() return nil end
  local i = r.v[tostring(get("max_crafts") or 20) .. (get("own_value") == "free" and "f" or "m")]
  if i == nil then return r end  -- (settings the app didn't work out: the row as it came)
  r.off = i == 0 or nil
  local v = r.vs[i]
  if v then
    if not r.vkeys then  -- every field a variant can set (one it leaves out is cleared)
      r.vkeys = {}
      for _, x in ipairs(r.vs) do for k in pairs(x) do r.vkeys[k] = true end end
    end
    for k in pairs(r.vkeys) do r[k] = v[k] end
  end
  return r
end

-- a recipe's required skill as the app writes it: "~" when it's an estimate
function ns.CraftSkillText(r)
  return (r.skx and "~" or "") .. tostring(r.skill or 1)
end

-- is craft a better than b? The app's Crafting order (App.run_crafting): the most expected profit (D1),
-- then the most if it all sells, then the recipe: the best under your minimums and an item's craft
-- line are the app's
local function recipeId(r) return tonumber(tostring(r.id or ""):match("(%d+)$")) or 0 end
local function betterCraft(a, b)
  local ea, eb = ns.Expected(a), ns.Expected(b)
  if ea ~= eb then return ea > eb end
  if (a.total or 0) ~= (b.total or 0) then return (a.total or 0) > (b.total or 0) end
  return recipeId(a) < recipeId(b)
end

-- crafting rows for these skills. show: "now" (you can craft them) or "soon" (unlock within the
-- next points; a recipe you know is always "now", as in the app). Leaves out what your filters
-- leave out (Known recipes only: Craft now only, as the app's Coming up lists what you'd learn),
-- ones with no profit at your Max crafts and Own materials, and ones that don't match q.
-- -> {{task, skill, away (points to go), color}}, and what the filters left out:
-- {known = recipes you don't know, under = crafts under your minimums, best = the best of those}
function ns.CraftRows(show, byId, byName, unproven, q)
  local out, left = {}, { known = 0, under = 0 }
  local d = ns.Data() or {}
  local f = filters()
  for _, r in ipairs(d.crafting or {}) do
    ns.CraftAdjust(r)
    local skill = ns.CraftSkill(r, byId, byName)
    if not r.off and skill and (unproven or r.verified) and ns.CraftMatches(r, q) then
      local away = (r.skill or 1) - skill
      if r.known == true and away > 0 then away = 0 end
      if (show == "now" and away <= 0) or (show == "soon" and away > 0) then
        if f.known and r.known == false and show == "now" then
          left.known = left.known + 1
        elseif ns.CraftUnder(r, f) then
          left.under = left.under + 1
          if not left.best or betterCraft(r, left.best) then left.best = r end
        else
          out[#out + 1] = { task = r, skill = skill, away = away, color = ns.RecipeColor(r, skill) }
        end
      end
    end
  end
  return out, left
end

-- the craft an item's tooltip (minimums: the Crafting tab's minimums too) and item view show: its
-- Crafting row you can make now with the most expected profit (the app's pick: its Crafting order,
-- D1), at your Max crafts and Own materials, Known recipes only applied, unproven ones too
function ns.CraftFor(id, minimums)
  local d = ns.Data() or {}
  if not id or not d.crafting then return nil end
  local byId, byName = liveSkills()
  local f = filters()
  local best
  for _, r in ipairs(d.crafting) do
    if r.item == id then
      ns.CraftAdjust(r)
      local skill = ns.CraftSkill(r, byId, byName)
      if not r.off and skill and (r.known == true or (r.skill or 1) <= skill) and not (f.known and r.known == false)
          and not (minimums and ns.CraftUnder(r, f)) and (not best or betterCraft(r, best)) then
        best = r
      end
    end
  end
  return best
end

-- a recipe's expected profit as the Crafting tab has it at your Max crafts and Own materials (nil: not
-- one of your crafts, or no profit there): the item view's Used in hover (the app's itemview.used_in)
function ns.RecipeExpected(rid)
  local d = ns.Data() or {}
  for _, r in ipairs(d.crafting or {}) do
    if recipeId(r) == rid then
      ns.CraftAdjust(r)
      if r.off then return nil end
      return ns.Expected(r)
    end
  end
  return nil
end

function ns.CraftSorter(by)
  return function(a, b)
    if by == "each" then return ns.Each(a.task) > ns.Each(b.task) end
    local ra, rb = ns.Return(a.task) or 0, ns.Return(b.task) or 0
    if by == "roi" and ra ~= rb then return ra > rb end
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

-- "N recipes available to you" (and whether the app is still downloading recipes)
local function metaText()
  local m = (ns.Data() or {}).crafting_meta
  if not m then return "" end
  local parts = { string.format("%d recipes available to you", m.craftable or 0) }
  if (m.pending or 0) > 0 then parts[#parts + 1] = "the app is still downloading recipes" end
  return table.concat(parts, "; ") .. "."
end

-- "1g / 15% minimums" (the ones that are set)
local function minimumsText()
  local parts = {}
  local g, r = ns.AppSetting("crafting_min_profit") or 0, ns.AppSetting("crafting_min_roi") or 0
  if g > 0 then parts[#parts + 1] = ns.GoldText(g) end
  if r > 0 then parts[#parts + 1] = ns.PctText(r) end
  return table.concat(parts, " / ") .. (#parts > 1 and " minimums" or " minimum")
end

-- what your filters left out, in a few words, under them: "8 crafts under your 1g / 15% minimums
-- (best: Copper Dagger 22s 70c)"
local function filterNote(left)
  local parts = {}
  if left.under > 0 then
    local b = left.best
    parts[#parts + 1] = string.format("%d craft%s under your %s%s", left.under, left.under == 1 and "" or "s", minimumsText(),
      b and string.format(" (best: %s %s)", b.recipe or b.title or "?", ns.Money(ns.Expected(b))) or "")
  end
  if left.known > 0 then
    parts[#parts + 1] = string.format("%d recipe%s you don't know", left.known, left.known == 1 and "" or "s")
  end
  return table.concat(parts, "; ")
end

local function build(page)
  -- row 1: Craft now / Coming up (no caption), Find on the right; row 2: unproven and the sort,
  -- then the filters (they wrap when narrow): your minimums, max crafts, known recipes only, your
  -- own materials. Under them: what they leave out.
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
  page.minProfit = ns.TabSetting(page, "crafting_min_profit")
  page.minRoi = ns.TabSetting(page, "crafting_min_roi")
  page.maxCrafts = ns.TabSetting(page, "max_crafts")
  page.known = ns.ToggleButton(page, "Known recipes only", function() return ns.AppSetting("use_known_recipes") ~= false end,
    function(v) ns.SetAppSetting("use_known_recipes", v and true or false) end, function()
      local n = page.left and page.left.known or 0
      return "Leaves out recipes your character doesn't know." .. (n > 0 and string.format(" Now: %d left out.", n) or "")
    end)
  page.own = ns.TabSetting(page, "own_value")
  page.toolbar = ns.Toolbar(page, 0)
  page.toolbar:Add(page.what)
  page.toolbar:Add(page.search, { right = true })
  page.toolbar:Add(page.show, { newLine = true })
  page.toolbar:Add(page.sort)
  for _, c in ipairs({ page.minProfit, page.minRoi, page.maxCrafts, page.known, page.own }) do page.toolbar:Add(c) end
  page.note = ns.Wrap(ns.Text(page, "GameFontHighlightSmall"))
  page.noteHover = ns.HoverTip(page.note, function()
    local left = page.left
    if not left or (left.under == 0 and left.known == 0) then return nil end
    local out = { "Left out by your filters" }
    if left.under > 0 then
      out[#out + 1] = string.format("%d craft%s make%s a profit, but under your %s.", left.under, left.under == 1 and "" or "s",
        left.under == 1 and "s" or "", minimumsText())
      local b = left.best
      if b then
        local r = ns.Return(b)
        out[#out + 1] = string.format("Best: %s, %s for %d craft%s%s.", b.recipe or b.title or "?", ns.SignedMoney(ns.Expected(b), true), b.crafts or 1,
          (b.crafts or 1) == 1 and "" or "s", r and string.format(", a %d%% return", math.floor(r * 100 + 0.5)) or "")
      end
      out[#out + 1] = "Min profit and Min return show them."
    end
    if left.known > 0 then
      out[#out + 1] = string.format("%d recipe%s you don't know: Known recipes only: off shows them.", left.known, left.known == 1 and "" or "s")
    end
    return out
  end)
  page.skills = ns.Wrap(ns.Text(page, "GameFontHighlight"))
  page.detail = ns.Wrap(ns.Text(page, "GameFontHighlightSmall"))
  page.detailHover = ns.HoverTip(page.detail, function()
    local m = metaText()
    return m ~= "" and { "Your recipes", m } or nil
  end)
  page.list = ns.List(page, 38)
  page.list:SetPoint("BOTTOMRIGHT", -24, 18)
  page.pager = ns.Pager(page, page.list, "crafting", LIST_MAX)
  function page:Layout(w)
    local lines = { self.skills, self.detail }
    if (self.note:GetText() or "") ~= "" then table.insert(lines, 1, self.note) end
    self.note:SetShown(lines[1] == self.note)
    ns.Stack(self, self.toolbar:Layout(w), lines, self.list)
  end
  page.hint = ns.Hint(page, "Click a craft for details. Colours: skill-up chance.",
    { "Start a craft as a quest from its details: buy the materials, craft, post.", "Shift-click: post it to party chat.",
      "Orange: always a skill point. Yellow: usually. Green: sometimes. Grey: none." })
end

-- the item a craft makes (its quest's last craft step): its details show that item's text, Used in and
-- Drops in under the craft's own lines (UI.lua), as the web's drill-down does
local function madeItem(t)
  local made
  for _, st in ipairs(t.steps or {}) do if st["do"] == "craft" and st.item then made = st.item end end
  return made
end

local function craftTip(e, active)
  local t = e.task
  local lines = { (t.recipe or t.title or "?") .. (t.prof and ("  |cffaaaaaa(" .. t.prof .. ")|r") or "") }
  if e.away > 0 then
    lines[#lines + 1] = ns.Tone("neutral", string.format("Unlocks at %s %s: %d more points (you have %d).", t.prof or "skill", ns.CraftSkillText(t), e.away, e.skill))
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
      lines[#lines + 1] = string.format("|cffff9933You don't know this recipe.|r Recipe: %s%s", ns.ItemName(t.learn.item),
        (t.learn.price or 0) > 0 and (" (on the auction house for " .. ns.Money(t.learn.price) .. ")") or "")
      if t.learn.where then lines[#lines + 1] = "  " .. t.learn.where end
    elseif not t.how then
      lines[#lines + 1] = "|cffff9933You don't know this recipe: learn it from your trainer.|r"
    end
  end
  lines[#lines + 1] = string.format("|cff40ff40Expected profit: %s|r for %d craft%s (%s each)%s%s", ns.SignedMoney(ns.Expected(t), true),
    t.crafts or 1, (t.crafts or 1) == 1 and "" or "s", ns.Money(ns.Each(t)), ns.IfAllSells(t),
    t.verified and "" or "  |cffff9933(unproven: priced from asking prices)|r")
  if t.sell then
    lines[#lines + 1] = string.format("Sells for %s each%s", ns.Money(t.sell), t.spd and string.format(", about %g sold a day", t.spd) or "")
  elseif t.to == "Vendor" then
    lines[#lines + 1] = "Sell it to a vendor"
  end
  -- the app's numbers: output, return, how fast it sells, what's listed, deposit risk
  local nums = {}
  if (t.out or 1) > 1 then nums[#nums + 1] = string.format("makes %d per craft", t.out) end
  local ret = ns.Return(t)
  if ret then nums[#nums + 1] = string.format("return %d%%", math.floor(ret * 100 + 0.5)) end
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
  -- [item, per craft, unit cost (the batch's average: yours first), where from, gatherable, you have, yours used]
  for _, g in ipairs(t.reagents or {}) do
    local have = ns.Count(g[1])
    lines[#lines + 1] = string.format("  %d x %s: %s%s%s%s", g[2], ns.ItemName(g[1]),
      (g[3] or 0) > 0 and ns.Money(g[3]) or ((g[7] or 0) > 0 and "free" or "?"), g[4] ~= "" and ("  |cffaaaaaa(" .. g[4] .. ")|r") or "",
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
  for _, c in ipairs({ page.minProfit, page.minRoi, page.maxCrafts, page.known, page.own }) do c:Update() end
  page.note:SetText("")
  page.left = nil
  page:Layout(ns.PageWidth(page))
  local d = ns.Data()
  if not ns.HasData() or not d.crafting then
    page.skills:SetText("")
    page.detail:SetText("")
    page.pager:Slice(0)
    page.list:Set({}, { title = "No crafting data from the app.", body = "The best crafts for your skill show here." })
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
  local found, left = ns.CraftRows(show, byId, byName, ns.db.settings.unproven, q)
  -- what your filters left out, under them (caution when they left out everything)
  page.left = left
  local note = filterNote(left)
  page.note:SetText(note ~= "" and ns.Tone(#found == 0 and "caution" or "neutral", note .. ".") or "")
  page:Layout(ns.PageWidth(page))
  for _, e in ipairs(found) do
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
  -- a page of them (back to the first when a filter, the sort or the search changes)
  local sig = { show, by, q or "", tostring(ns.db.settings.unproven) }
  for _, k in ipairs({ "crafting_min_profit", "crafting_min_roi", "max_crafts", "use_known_recipes", "own_value" }) do
    sig[#sig + 1] = tostring(ns.AppSetting(k))
  end
  local first, last = page.pager:Slice(#entries, table.concat(sig, "|"))
  for i = first, last do
    local e = entries[i]
    local t = e.task
    local active = ns.db.quests[t.id]
    local sub = {}
    if e.away > 0 then
      sub[#sub + 1] = ns.Tone("neutral", string.format("at %s %s (+%d)", t.prof or "skill", ns.CraftSkillText(t), e.away))
    end
    sub[#sub + 1] = string.format("%d x, %s each", t.crafts or 1, ns.Money(ns.Each(t)))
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
      tip = craftTip(e, active), share = t, detailItem = madeItem(t),
      onClick = function()
        if IsShiftKeyDown() and ns.ShareQuest and ns.FeatureOn("shareSend") then ns.ShareQuest(t)
        elseif not active and e.away <= 0 then ns.Accept(t) end
      end,
    }
  end
  local hidden = 0
  if not ns.db.settings.unproven then hidden = #ns.CraftRows(show, byId, byName, true, q) - #ns.CraftRows(show, byId, byName, false, q) end
  -- empty: what left everything out, in a few words, and the one click that shows them
  local empty
  if q and q ~= "" and #entries == 0 then
    empty = { tone = "neutral", title = string.format("No crafts match \"%s\".", q),
              fix = { "Clear Find", function() ns.db.settings.craftQuery = "" end } }
  elseif #found == 0 and left.under > 0 then
    empty = { tone = "caution", title = string.format("%d craft%s under your %s.", left.under, left.under == 1 and "" or "s", minimumsText()),
              fix = { "Minimums: none", function() ns.SetAppSetting("crafting_min_profit", 0) ns.SetAppSetting("crafting_min_roi", 0) end } }
  elseif #found == 0 and left.known > 0 then
    empty = { tone = "caution", title = string.format("%d recipe%s you don't know.", left.known, left.known == 1 and "" or "s"),
              fix = { "Known recipes only: off", function() ns.SetAppSetting("use_known_recipes", false) end } }
  elseif hidden > 0 then
    empty = { tone = "neutral", title = string.format("%d unproven craft%s hidden.", hidden, hidden == 1 and "" or "s"),
              fix = { "Include unproven", function() ns.db.settings.unproven = true end } }
  elseif show == "now" then
    empty = { tone = "neutral", title = "Nothing profitable at your skill.",
              fix = { "Coming up", function() ns.db.settings.craftShow = "soon" end } }
  else
    empty = { tone = "neutral", title = "Nothing profitable in your next 50 points." }
  end
  if #entries == 0 then page.detail:SetText("") end
  page.list:Set(rows, empty)
end

ns.AddTab("crafting", "Crafting", build, refresh, 1.5)
ns.On("WGF_SKILLS", ns.RefreshOpen)

-- WoW Gold Finder: creatures. The app's encyclopedia (Bestiary.lua: every hostile creature in
-- WoW: Forever, from forever-db) says what a kill drops and is worth, and where it lives. Here
-- that becomes gold and XP an hour at your level and kill speed, on enemy tooltips and in the
-- Enemies and Farming tabs. The addon also measures the XP your kills really give and notes the
-- moves creatures use (the app keeps both).
local ADDON, ns = ...
ns = ns or {}

local RANK_NAME = { [0] = "Normal", [1] = "Elite", [2] = "Rare elite", [3] = "Boss", [4] = "Rare" }
local ELITE = { [1] = true, [2] = true, [3] = true }
ns.RANK_NAME, ns.ELITE = RANK_NAME, ELITE
local MIN_XP_KILLS = 10 -- measured kills before your own XP ratio replaces the formula

-------------------------------------------------------------------------------
-- reading the app's packed creature strings (decoded only when needed)
-------------------------------------------------------------------------------
local function split(s, sep)
  local out, i = {}, 1
  if not s or s == "" then return out end
  while true do
    local j = s:find(sep, i, true)
    if not j then out[#out + 1] = s:sub(i) return out end
    out[#out + 1] = s:sub(i, j - 1)
    i = j + 1
  end
end
ns.Split = split

local cache = setmetatable({}, { __mode = "v" })

function ns.Bestiary()
  local b = WoWGoldFinderBestiary
  if type(b) == "table" and type(b.mobs) == "table" then return b end
  return nil
end

-- what a kill's money rests on (Bestiary.lua's money field: g a guess for its level, r recorded, m what
-- you looted, n none, s what similar creatures drop; an older file's e: a guess)
local MONEY_HOW = { g = "guess", e = "guess", r = "rec", m = "mine", n = "none", s = "similar" }

-- a creature's estimate basis as the app packs it (addon.est_code): "" none, "c" its classic list,
-- "s<kills>~<name>~<name>" similar creatures -> {kind, names, kills} (Data.lua's rows send the table)
function ns.ParseEst(code)
  if not code or code == "" then return nil end
  if code:sub(1, 1) == "s" then
    local p = split(code:sub(2), "~")
    local names = {}
    for i = 2, #p do names[#names + 1] = p[i] end
    return { kind = "similar", kills = tonumber(p[1]) or 0, names = names }
  end
  return { kind = ({ c = "classic" })[code] or code }
end

-- one creature: name, levels, rank, zone, money, item and skinning value a kill, walk, respawn cap, its
-- health and mana, the kills its drop rates rest on, how much of its value WoW: Forever's data verifies
-- (share) and how its assumptions were made (est) (the app's bestiary_lua lists every field)
function ns.Mob(npc)
  local b = ns.Bestiary()
  local s = b and b.mobs[npc]
  if not s then return nil end
  local m = cache[npc]
  if m then return m end
  local f = split(s, "|")
  local function num(i) return tonumber(f[i]) end
  local function str(i) return (f[i] and f[i] ~= "") and f[i] or nil end
  m = {
    npc = npc, name = f[1] or "?", sub = str(2), min = num(3), max = num(4), rank = num(5) or 0, type = str(6),
    map = num(7), spawns = num(8) or 0, items = num(10) or 0, walk = num(11), cap = num(12),
    dungeon = str(16), reaction = ({ n = "neutral", A = "Alliance", H = "Horde" })[f[17] or ""] or "hostile",
    family = str(18), respawn = num(19), note = str(21), kills = num(22) or 0, world = num(23) or 0,
    skin = num(26) or 0, handling = num(27), yours = num(29) or 0, proven = num(30),
    share = num(32) or 0, est = ns.ParseEst(f[33]),
    raw = { drops = f[13], spots = f[14], moves = f[15], zones = f[24], elsewhere = f[25] },
  }
  -- money a kill, what it rests on and the kills it rests on ("345r58": ns.MoneyText, ns.MoneyTip)
  local mv, how, mk = (f[9] or ""):match("^([%d%.]*)(%a?)(%d*)$")
  m.money, m.moneyHow, m.moneyKills = tonumber(mv or "") or 0, MONEY_HOW[how or ""] or "rec", tonumber(mk or "") or 0
  m.moneyEst = m.moneyHow == "guess"
  -- health and mana at its level: what the addon read in game, else the classic table's x Forever's
  -- factor ("~": an estimate)
  local hp, mp, est = (f[28] or ""):match("^(%d+)%.(%d+)(~?)$")
  if hp then m.health, m.mana, m.healthEst = tonumber(hp), tonumber(mp), est == "~" end
  -- the coin range (forever-db), then ~ the money you looted: copper a kill . kills
  local coin, mine = (f[20] or ""):match("^([^~]*)~?(.*)$")
  local lo, hi = (coin or ""):match("^(%d+)%.(%d+)$")
  if lo then m.coin = { tonumber(lo), tonumber(hi) } end
  local each, kills = (mine or ""):match("^(%d+)%.(%d+)$")
  if each then m.looted = { tonumber(each), tonumber(kills) } end
  m.min, m.max = m.min or m.max, m.max or m.min
  m.zone = m.map and b.zones and b.zones[m.map] or nil
  m.value = m.money + m.items + m.skin
  cache[npc] = m
  return m
end

-- every zone it lives in: {{map, name, spawns}}, most spawns first
function ns.MobZones(m)
  local out = {}
  local b = ns.Bestiary()
  for _, z in ipairs(split(m.raw.zones, ";")) do
    local map, n = z:match("^(%d+)~(%d+)$")
    if map then
      map = tonumber(map)
      out[#out + 1] = { map, (b and b.zones and b.zones[map]) or ("map " .. map), tonumber(n) }
    end
  end
  return out
end

-- every creature type in the encyclopedia (Beast, Humanoid...), sorted
function ns.MobTypes()
  local b = ns.Bestiary()
  if not b then return {} end
  if b._types then return b._types end
  local seen, out = {}, {}
  for _, s in pairs(b.mobs) do
    local t = s:match("^[^|]*|[^|]*|[^|]*|[^|]*|[^|]*|([^|]*)")  -- field 6: the creature type
    if t and t ~= "" and not seen[t] then seen[t] = true out[#out + 1] = t end
  end
  table.sort(out)
  b._types = out
  return out
end

-- how a drop's estimate was made (Bestiary.lua's drop field 11): classic x the item's factor, classic x
-- the usual factor, similar creatures, Forever's level-wide items
local DROP_HOW = { c = "classic", u = "usual", s = "similar", l = "level" }

-- one packed drop ("item.chance.unit.src.seen.of.grey.yours.each.classic.how.factor") as a table
local function dropOf(p)
  local id = tonumber(p[1])
  if not id then return nil end
  local d = { item = id, chance = (tonumber(p[2]) or 0) / 10000, per10k = tonumber(p[2]) or 0,
              unit = tonumber(p[3]) or 0, src = p[4],
              seen = tonumber(p[5] or ""), of = tonumber(p[6] or ""), grey = p[7] == "1",
              yours = tonumber(p[8] or ""), each = tonumber(p[9] or ""),  -- (of the kills, yours)
              classic = tonumber(p[10] or ""), how = DROP_HOW[p[11] or ""], factor = tonumber(p[12] or "") }
  d.value = d.chance * (d.each or d.unit)  -- a kill's worth of it
  return d
end
ns.DropOf = dropOf

-- what it drops: {{item, chance, per10k (the chance x 10000, as the app sent it), unit (value of one), src
-- (rec / est / blend / few: ns.DropBasis), seen, of, grey, yours, each (worth of one at your kills an hour,
-- when it's less than unit: more than the market takes), classic (the classic tables' chance x 10000), how
-- (the estimate's: classic, usual, similar, level), factor (x 1000)}}, most valuable first
function ns.MobDrops(m)
  if m.drops then return m.drops end
  local out = {}
  for _, d in ipairs(split(m.raw.drops, ";")) do
    out[#out + 1] = dropOf(split(d, "."))
  end
  table.sort(out, function(a, b) return a.value > b.value end)
  m.drops = out
  return out
end

-- loot evidence: a classic loot list or drops players recorded (the Enemies "drops" filter; the app's
-- has_drops). What similar creatures and level-wide items stand in for isn't.
-- (read off the packed drops without unpacking them: a verified or "few" drop was seen, a blend seen 1+)
function ns.MobHasLoot(m)
  if m.est and m.est.kind == "classic" then return true end
  local raw = m.raw.drops or ""
  return raw:find(".rec.", 1, true) ~= nil or raw:find(".few.", 1, true) ~= nil or raw:find("%.blend%.[1-9]") ~= nil
end

-- where it spawns (every spawn point, in thousandths of the map): map, {{x, y}}. With a map: its
-- spawn points on that map (one of its other zones), or nil
function ns.MobSpots(m, onMap)
  if onMap and onMap ~= ns.MobSpots(m) then
    for _, part in ipairs(split(m.raw.elsewhere, ";")) do
      local map, coords = part:match("^(%d+):(.*)$")
      if tonumber(map) == onMap then
        local out, c = {}, split(coords, ".")
        for i = 1, #c - 1, 2 do
          local x, y = tonumber(c[i]), tonumber(c[i + 1])
          if x and y then out[#out + 1] = { x, y } end
        end
        return onMap, out
      end
    end
    return nil
  end
  if m.spots then return m.spotMap, m.spots end
  local out = {}
  local map, coords = (m.raw.spots or ""):match("^(%d+):(.*)$")
  local c = split(coords, ".")
  for i = 1, #c - 1, 2 do
    local x, y = tonumber(c[i]), tonumber(c[i + 1])
    if x and y then out[#out + 1] = { x, y } end
  end
  m.spotMap, m.spots = tonumber(map), out
  return m.spotMap, out
end

-- moves it was seen using: the app's list plus what you've seen since
function ns.MobMoves(m)
  local seen, order = {}, {}
  for _, mv in ipairs(split(m.raw.moves, ";")) do
    local name, n = mv:match("^(.*)~(%d+)$")
    if name and name ~= "" then
      if not seen[name] then order[#order + 1] = name end
      seen[name] = math.max(seen[name] or 0, tonumber(n) or 1)
    end
  end
  local mine = ns.db and ns.db.mobSpells and ns.db.mobSpells[m.npc]
  for name, n in pairs(mine or {}) do
    if not seen[name] then order[#order + 1] = name end
    seen[name] = math.max(seen[name] or 0, n)
  end
  local out = {}
  for _, name in ipairs(order) do out[#out + 1] = { name, seen[name] } end
  table.sort(out, function(a, b) return a[2] > b[2] end)
  return out
end

-- the app's models in a packed creature string (field 31, "id.id...~look-alike"; the last in a file
-- from before the verified share): the IDs, and the look-alike's; nil for an older Bestiary.lua, which
-- has none there
local MODELS_AT = "^" .. string.rep("[^|]*|", 30) .. "([%d%.]*)~?(%d*)"
local function packedModels(s)
  if type(s) ~= "string" then return nil end
  local ids, alike = s:match(MODELS_AT .. "|")
  if not ids then ids, alike = s:match(MODELS_AT .. "$") end
  return ids, alike
end
ns.PackedModels = packedModels

-- its 3D models (display IDs, for SetDisplayInfo): {the one the addon saw in game, then the app's},
-- and the model of the classic creature a WoW: Forever creature is named after (or nil): the last
-- resort when the game draws nothing for it. Read without decoding the rest of the creature.
function ns.MobDisplays(npc)
  local out = {}
  local seen = ns.db and ns.db.mobModels and ns.db.mobModels[npc]
  if type(seen) == "number" and seen > 0 then out[1] = seen end
  local b = ns.Bestiary()
  local ids, alike = packedModels(b and b.mobs[npc])
  for id in (ids or ""):gmatch("%d+") do
    id = tonumber(id)
    if id ~= out[1] then out[#out + 1] = id end
  end
  return out, tonumber(alike or "")
end

function ns.MobLevelText(m)
  if not m.min then return "?" end
  if m.max and m.max ~= m.min then return m.min .. "-" .. m.max end
  return tostring(m.min)
end

-------------------------------------------------------------------------------
-- XP (the Classic formula WoW: Forever uses)
-------------------------------------------------------------------------------
local ZD = { { 7, 5 }, { 9, 6 }, { 11, 7 }, { 15, 8 }, { 19, 9 }, { 29, 11 }, { 39, 12 }, { 44, 13 }, { 49, 14 }, { 54, 15 }, { 59, 16 } }
function ns.ZeroDifference(level)
  for _, z in ipairs(ZD) do if level <= z[1] then return z[2] end end
  return 17
end

function ns.GreyLevel(level)
  if level <= 5 then return 0 end
  if level <= 39 then return level - math.floor(level / 10) - 5 end
  if level <= 59 then return level - math.floor(level / 5) - 1 end
  return level - 9
end

-- XP for one kill at your level, before the rested bonus: the server's whole-number formula (the
-- app's bestiary.kill_xp is the same)
function ns.KillXP(mobLevel, level, rank)
  if not mobLevel or not level or mobLevel <= ns.GreyLevel(level) then return 0 end
  local base = level * 5 + 45
  local xp
  if mobLevel >= level then xp = math.floor((math.floor(base * (20 + math.min(4, mobLevel - level)) / 10) + 1) / 2)
  else
    local zd = ns.ZeroDifference(level)
    xp = math.max(0, math.floor(base * (zd + mobLevel - level) / zd))
  end
  if ELITE[rank or 0] then xp = xp * 2 end
  return xp
end

-- XP a kill scaled by what your kills really give, rounded half up (bestiary.scaled_xp)
function ns.ScaledXP(xp, ratio)
  return math.floor(xp * (ratio or 1) + 0.5)
end

-- what your kills really give compared with the formula (1 until measured), to 3 decimals as the
-- app has it (app.xp_state)
function ns.XPRatio()
  local c = ns.Mine("xpCal")
  if c and (c.kills or 0) >= MIN_XP_KILLS and c.ratio then return math.floor(c.ratio * 1000 + 0.5) / 1000, c.kills end
  return 1, c and c.kills or 0
end

-- XP a kill gives you: the formula times what your kills really give (the app's
-- bestiary.xp_per_kill): one rule for the XP list, Enemies and a quest's kills
function ns.KillXPNow(mobLevel, level, rank)
  return math.floor(ns.KillXP(mobLevel, level, rank) * ns.XPRatio() + 0.5)
end

-- the XP of the kills a quest needs (Data q[24]: {{level, rank, kills}}) at your level, each kill as
-- the XP list counts it (the app's questtime.kill_xp)
function ns.QuestKillXP(kills, level)
  local sum = 0
  for _, k in ipairs(type(kills) == "table" and kills or {}) do
    sum = sum + ns.KillXPNow(k[1], level, k[2]) * (k[3] or 0)
  end
  return math.floor(sum)
end

-- your rested XP pool (doubles kill XP until it runs out)
function ns.Rested()
  local r = GetXPExhaustion and ns.Plain(GetXPExhaustion())
  return type(r) == "number" and r or 0
end

-- rested XP doubles kill XP and each kill's bonus comes out of the pool: (XP an hour while rested,
-- minutes the pool lasts) at xpH XP an hour, or nil (bestiary.rested_rate)
function ns.RestedRate(xpH, rested)
  if not rested or rested <= 0 or not xpH or xpH <= 0 then return nil end
  return 2 * xpH, rested / xpH * 60
end

-- "21,882 an hour for the next 25 min", or nil when not rested
function ns.RestedText(xpH, rested)
  local rate, mins = ns.RestedRate(xpH, rested)
  if not rate then return nil end
  return string.format("%s an hour for the next %s", ns.Thousands(math.floor(rate + 0.5)), ns.Minutes(mins))
end

-- hours to the next level at xpH XP an hour: the rested pool is worth its size once, or covers half the
-- way (bestiary.level_hours)
function ns.LevelTime(toLevel, rested, xpH)
  if not toLevel or toLevel <= 0 or not xpH or xpH <= 0 then return nil end
  return math.max(toLevel - (rested or 0), toLevel / 2) / xpH
end

-- kills to the next level at xp a kill (bestiary.kills_to_level)
function ns.KillsToLevel(toLevel, rested, xp)
  if not toLevel or toLevel <= 0 or not xp or xp <= 0 then return nil end
  return math.ceil(math.max(toLevel - (rested or 0), toLevel / 2) / xp - 1e-9)
end

-- the rules that verify a number, one constant each (the app's bestiary.VERIFIED_DROPS, VERIFIED_SHARE,
-- MONEY_VERIFIED_KILLS, NO_COIN_KILLS: addon.verify_model), sent in Bestiary.lua and Data.lua; files
-- without them verify nothing
local NO_RULES = {}
function ns.VerifyModel()
  local b = ns.Bestiary()
  if b and b.model and b.model.verified_share then return b.model end
  local fd = ns.Data and (ns.Data() or {}).farming
  if fd and fd.model and fd.model.verified_share then return fd.model end
  return NO_RULES
end

-- an item's rate on a creature is verified: seen there verified_drops+ times (bestiary.drop_verified)
function ns.DropVerified(seen)
  return (seen or 0) >= (ns.VerifyModel().verified_drops or math.huge)
end

-- a creature is verified: its verified rates and money make up verified_share of its value a kill
-- (bestiary.row_verified; share: the app's, 2 decimals)
function ns.RowVerified(share)
  return (share or 0) >= (ns.VerifyModel().verified_share or math.huge)
end

-- money a kill is verified: recorded coin (or what you looted) from money_kills kills, or no coin in
-- no_coin_kills (bestiary.money_verified); a guess, or what similar creatures drop, never is
function ns.MoneyVerified(how, kills)
  local m = ns.VerifyModel()
  if how == "rec" or how == "mine" then return (kills or 0) >= (m.money_kills or math.huge) end
  return how == "none" and (kills or 0) >= (m.no_coin_kills or math.huge)
end

-- creatures ranked by gold (bestiary.rank_key): the verified first, then the assumptions, each group by
-- gold (a and b's verified share and gold, most first; v: the share that verifies, looked up once a
-- sort) -> a before b?, or nil when it's a tie
function ns.GoldFirst(aShare, bShare, aGold, bGold, v)
  v = v or ns.VerifyModel().verified_share or math.huge
  local va, vb = (aShare or 0) >= v, (bShare or 0) >= v
  if va ~= vb then return va end
  if aGold ~= bGold then return aGold > bGold end
  return nil
end

-- The words, the same as the app's (bestiary.basis_text, basis_tip, drop_basis, money_text, money_tip):
-- an assumption says so in the user's own words, and how it was made.
local NO_DATA = "no WoW: Forever data yet"  -- (the plain-text lints allow these two phrases only)
local TOO_LITTLE = "too little WoW: Forever data yet"

-- a creature's tag (bestiary.basis_text): "verified" or "assumption"
function ns.BasisText(share)
  return ns.RowVerified(share) and "verified" or "assumption"
end
function ns.BasisTag(share)
  if ns.RowVerified(share) then return ns.Badge("kind", "verified") end
  return ns.Badge("unproven", "assumption")
end

-- "27 kills", "27 kills, 5 yours" (bestiary._kills)
local function killsText(kills, yours)
  return ns.Thousands(kills or 0) .. " kills" .. ((yours or 0) > 0 and (", " .. ns.Thousands(yours) .. " yours") or "")
end

-- how a creature's drop rates were estimated, one sentence (bestiary._est_words; est: ns.Mob's; kills: its
-- recorded ones, when it has no estimate: what they dropped)
local function estWords(est, kills)
  local kind = est and est.kind
  if kind == "classic" then
    return "Drop rates: the classic 1.12 loot tables, scaled to what WoW: Forever players see."
  end
  if kind == "similar" then
    local names = table.concat(est.names or {}, ", ")
    return "Taken from similar WoW: Forever creatures" .. (names ~= "" and (": " .. names) or "")
      .. " (" .. ns.Thousands(est.kills or 0) .. " kills)."
  end
  if (kills or 0) > 0 then
    return "Drop rates: what its kills dropped, plus what creatures of every kind drop around its level."
  end
  return "Nothing is known of its own loot: only what creatures of every kind drop around its level."
end
local function similarWords(est)
  return estWords({ kind = "similar", names = est and est.names, kills = est and est.kills })
end

-- a creature's basis in plain words, for a hover (bestiary.basis_tip): how much of its value a kill WoW:
-- Forever's data verifies, else why it's an assumption and how its estimate was made
function ns.BasisTip(share, kills, yours, est)
  local pct = math.floor((share or 0) * 100 + 0.5)
  if ns.RowVerified(share) then
    return "Verified: " .. pct .. "% of its value a kill rests on WoW: Forever data (" .. killsText(kills, yours) .. ")."
  end
  if (kills or 0) <= 0 then return "Assumption: " .. NO_DATA .. ". " .. estWords(est) end
  return "Assumption: " .. TOO_LITTLE .. " (" .. killsText(kills, yours) .. " verify " .. pct .. "% of its value a kill). "
    .. estWords(est, kills)
end

-- a rate (chance a kill x 10000) as a hover shows it: "84.8%", "0.75%" (bestiary.classic_text)
function ns.ClassicText(classic)
  return string.format(classic >= 100 and "%.1f%%" or "%.2f%%", classic / 100)
end

-- an item's WoW: Forever factor (x 1000) as a hover shows it: "0.15", "0.042" (bestiary.factor_text)
function ns.FactorText(factor)
  return string.format(factor >= 100 and "%.2f" or "%.3f", factor / 1000)
end

-- a chance a kill (x 10000) as about 1 in how many kills, to 2 figures: "590" (bestiary.one_in)
function ns.OneIn(per10k)
  if not per10k or per10k < 1 then return "10,000+" end
  local n = math.floor(10000 / per10k + 0.5)
  if n >= 100 then
    local step = 10 ^ (#tostring(n) - 2)
    n = math.floor((n + math.floor(step / 2)) / step) * step
  end
  return ns.Thousands(n)
end

-- the level a creature's numbers are worked out at: its highest, 1 to 83 (bestiary.level_of)
function ns.MobLevel(m)
  return math.max(1, math.min(m.max or m.min or 1, 83))
end

-- an item's name as the app has it (the words of a drop's hover; "Item #id" when it has none)
function ns.AppItemName(id)
  local b, d = ns.Bestiary(), ns.Data and ns.Data()
  return (b and b.names and b.names[id]) or (d and d.names and d.names[id]) or ("Item #" .. id)
end

-- where one drop's chance comes from, for its hover (bestiary.drop_basis): verified when seen
-- verified_drops+ times on that creature, else an assumption and how it was made. d: ns.MobDrops'; name:
-- the item's (ns.AppItemName); level: the creature's (ns.MobLevel); est: the creature's (ns.Mob's)
function ns.DropBasis(d, name, level, est)
  if d.src == "rec" then
    return "Verified: seen " .. ns.Thousands(d.seen or 0) .. " times in " .. ns.Thousands(d.of or 0) .. " WoW: Forever kills"
      .. ((d.yours or 0) > 0 and (" (" .. ns.Thousands(d.yours) .. " yours)") or "") .. "."
  end
  if d.src == "est" then
    if d.how == "classic" then
      return "Assumption: " .. NO_DATA .. ". Classic 1.12 rate " .. ns.ClassicText(d.classic or 0)
        .. ", scaled to what WoW: Forever players see of " .. (name or "") .. " elsewhere (×" .. ns.FactorText(d.factor or 0) .. ")."
    end
    if d.how == "usual" then
      return "Assumption: " .. NO_DATA .. ". Classic 1.12 rate " .. ns.ClassicText(d.classic or 0)
        .. ", scaled by WoW: Forever's usual factor (×" .. ns.FactorText(d.factor or 0) .. ")."
    end
    if d.how == "similar" then return "Assumption: " .. NO_DATA .. ". " .. similarWords(est) end
    if d.how == "level" then
      return "Assumption: " .. NO_DATA .. " for this creature. Dropped by creatures of every kind around level "
        .. (level or 0) .. ": about 1 in " .. ns.OneIn(d.per10k) .. " kills."
    end
    return "Assumption: " .. NO_DATA .. "."
  end
  local why = "Assumption: " .. TOO_LITTLE .. " (" .. ns.Thousands(d.seen or 0) .. " in " .. killsText(d.of, d.yours) .. ")."
  if d.how == "classic" or d.how == "usual" then
    return why .. " Classic 1.12 rate " .. ns.ClassicText(d.classic or 0) .. ", scaled, corrected by these kills."
  end
  if d.how == "similar" then return why .. " Taken from similar WoW: Forever creatures, corrected by these kills." end
  if d.how == "level" then
    return why .. " Dropped by creatures of every kind around level " .. (level or 0) .. ", corrected by these kills."
  end
  return why
end

-- where a rare recipe drop's chance comes from (bestiary.rare_recipe_basis): only the 1.12 tables list
-- it, under their 0.5% floor (Data.lua's itemview.dropsin.rare)
function ns.RareRecipeBasis(per10k)
  return "Assumption: " .. NO_DATA .. ". Classic 1.12 rate " .. ns.ClassicText(per10k or 0) .. " for this rare recipe."
end

-- money a kill's tag (bestiary.money_text): "" when verified (ns.MoneyVerified), else "assumption". how,
-- kills: what it rests on (ns.Mob's moneyHow, moneyKills)
function ns.MoneyText(how, kills)
  return ns.MoneyVerified(how, kills) and "" or "assumption"
end

-- money a kill in plain words, for a hover (bestiary.money_tip; est: the creature's, the similar
-- creatures its money was taken from)
local MONEY_HOW_WORDS = { guess = "A guess for its level.", none = "None: its classic 1.12 loot has no coin.",
                          rec = "The average of those kills.", mine = "What you looted.",
                          similar = "What similar WoW: Forever creatures drop" }
function ns.MoneyTip(how, kills, est)
  if ns.MoneyVerified(how, kills) then
    if how == "none" then return "Verified: no coin in " .. ns.Thousands(kills) .. " WoW: Forever kills." end
    if how == "mine" then return "Verified: what you looted in " .. ns.Thousands(kills) .. " kills." end
    return "Verified: the average of " .. ns.Thousands(kills) .. " WoW: Forever kills."
  end
  local why = (kills or 0) <= 0 and ("Assumption: " .. NO_DATA .. ".")
    or ("Assumption: " .. TOO_LITTLE .. " (" .. ns.Thousands(kills) .. " kills).")
  if how == "similar" then
    local names = table.concat((est and est.names) or {}, ", ")
    return why .. " " .. MONEY_HOW_WORDS.similar .. (names ~= "" and (": " .. names) or "")
      .. " (" .. ns.Thousands((est and est.kills) or 0) .. " kills)."
  end
  return why .. " " .. (MONEY_HOW_WORDS[how] or MONEY_HOW_WORDS.guess)
end

-- " (assumption)" after money a kill when it is one, else ""
function ns.MoneyNote(how, kills)
  local t = ns.MoneyText(how, kills)
  return t ~= "" and (" (" .. t .. ")") or ""
end

-- (score, label): lower is easier. Level gap and elite status matter most, then fight time.
function ns.Ease(mobLevel, level, rank, fight)
  local gap = (mobLevel or level) - level
  local score = fight * (ELITE[rank or 0] and 3 or 1) * (1.25 ^ math.max(0, gap))
  if rank == 3 then return score * 3, "Boss" end
  if ELITE[rank or 0] or gap >= 4 then return score, "Very hard" end
  if gap >= 2 then return score, "Hard" end
  if gap >= -2 then return score, "Fair" end
  return score, "Easy"
end
ns.EASE_ORDER = { Easy = 0, Fair = 1, Hard = 2, ["Very hard"] = 3, Boss = 4 }
ns.EASE_COLOR = { Easy = "40ff40", Fair = "ffff40", Hard = "ff9933", ["Very hard"] = "ff4040", Boss = "c070ff" }

-------------------------------------------------------------------------------
-- a creature at your level: kills an hour, gold an hour, XP an hour
-------------------------------------------------------------------------------
function ns.MobRate(m, level, comp)
  local model = (ns.Bestiary() or {}).model or {}
  local c = ns.Combat and ns.Combat()
  local lv = m.max or m.min or 1  -- (no level known: 1, as the app has it)
  local fight = (ns.FightSeconds and ns.FightSeconds(lv, level, c and c.ratio or 1) or 15)
    * (ELITE[m.rank] and (model.elite_hp or 3) or 1)
  -- (the app's kill time: looting (and skinning), then this creature's own walk to the next one)
  local perKill = ns.KillSeconds(fight, m.handling or model.loot_s or 3, m.walk or 5, c, model.rest, model.measured_walk)
  local bySpeed = 3600 / perKill
  -- only ever inside a dungeon (no spawn point outside): not something to farm
  if m.dungeon and (m.spawns or 0) == 0 and (m.raw.zones or "") == "" then return 0, fight, perKill, "dungeon" end
  -- (respawns at your Competition: the Enemies and Farming tabs change it)
  local cap = (m.cap and m.cap > 0) and ns.SpawnCap(m.cap, (ns.Bestiary() or {}).comp, comp or "enemies_competition") or nil
  local kills = cap and math.min(bySpeed, cap) or bySpeed
  return kills, fight, perKill, (cap and cap < bySpeed) and "respawns" or "kill speed"
end

function ns.MobRow(m, level, rested, comp)
  local kills, fight, perKill, limit = ns.MobRate(m, level, comp)
  local lv = m.max or m.min or 1  -- (no level known: 1, as the app has it)
  local xp = ns.KillXPNow(lv, level, m.rank)
  local score, label = ns.Ease(lv, level, m.rank, fight)
  local xpH = xp * kills
  return { m = m, kills = kills, fight = fight, perKill = perKill, limit = limit, gold = m.value * kills,
           xp = xp, xpH = xpH, ease = score, easeLabel = label }
end

-- every creature matching a filter, as rows at your level
-- f: {q = text, lo, hi, rank = "all"|"normal"|"elite"|"rare", map = uiMap, noDungeons, minSpawns, xp = only ones giving XP}
function ns.MobRows(level, f)
  local b = ns.Bestiary()
  if not b then return {} end
  f = f or {}
  local q = f.q and f.q ~= "" and f.q:lower() or nil
  local rested = ns.Rested()
  local out = {}
  for npc, s in pairs(b.mobs) do
    -- cheap checks on the packed string first
    if not q or s:lower():find(q, 1, true) then
      local m = ns.Mob(npc)
      local lv = m and (m.max or m.min) or 0
      local ok = m ~= nil
      if ok and f.lo and lv < f.lo then ok = false end
      if ok and f.hi and (m.min or lv) > f.hi then ok = false end
      if ok and f.rank == "normal" and m.rank ~= 0 then ok = false end
      if ok and f.rank == "elite" and not ELITE[m.rank] then ok = false end
      if ok and f.rank == "rare" and m.rank ~= 2 and m.rank ~= 4 then ok = false end
      if ok and f.rank == "rareelite" and m.rank ~= 4 then ok = false end
      if ok and f.rank == "boss" and m.rank ~= 3 then ok = false end
      if ok and f.type and m.type ~= f.type then ok = false end
      if ok and f.drops and not ns.MobHasLoot(m) then ok = false end
      if ok and f.map and m.map ~= f.map then ok = false end
      if ok and f.noDungeons and m.dungeon then ok = false end
      if ok and f.minSpawns and (m.spawns or 0) < f.minSpawns then ok = false end
      if ok and q then
        local hay = (m.name .. " " .. (m.sub or "") .. " " .. (m.type or "") .. " " .. (m.zone or "")):lower()
        ok = hay:find(q, 1, true) ~= nil
      end
      if ok then
        local r = ns.MobRow(m, level, rested, f.comp)
        if not f.xp or r.xp > 0 then out[#out + 1] = r end
      end
    end
  end
  return out
end

function ns.MobSorter(by, thenBy)
  thenBy = thenBy == "xp" and "xpH" or "gold"
  -- by gold an hour or a kill: the verified first (ns.GoldFirst, the app's bestiary.rank_key)
  local v = ns.VerifyModel().verified_share or math.huge
  if by == "gold" then return function(a, b)
    local first = ns.GoldFirst(a.m.share, b.m.share, a.gold, b.gold, v)
    if first == nil then return false end
    return first
  end end
  if by == "xp" then return function(a, b) return a.xpH > b.xpH end end
  if by == "level" then return function(a, b)
    local la, lb = a.m.max or 0, b.m.max or 0
    if la ~= lb then return la < lb end
    return a.m.name < b.m.name
  end end
  if by == "name" then return function(a, b) return a.m.name < b.m.name end end
  if by == "value" then return function(a, b)
    local first = ns.GoldFirst(a.m.share, b.m.share, a.m.value, b.m.value, v)
    if first ~= nil then return first end
    return a.m.name < b.m.name
  end end
  -- easiest first; among the same ease, the most gold (or XP) an hour
  return function(a, b)
    local ea, eb = ns.EASE_ORDER[a.easeLabel] or 5, ns.EASE_ORDER[b.easeLabel] or 5
    if ea ~= eb then return ea < eb end
    return a[thenBy] > b[thenBy]
  end
end

-- a farming quest for a creature: its spawn spots on your map, kills counted
-- the loop to walk for a creature: the app's route (from its XP or farming list) when it sent one,
-- otherwise its spawn spots put in walking order (nearest next, starting from the first)
function ns.MobRoute(m, map, spots)
  local fd = (ns.Data() or {}).farming or {}
  local xr = (fd.xp_routes or {})[m.npc]
  if xr and xr.map == map and #(xr.waypoints or {}) > 0 then return xr.waypoints end
  for _, r in ipairs(fd.rows or {}) do
    if r.npc == m.npc and r.map == map and #(r.waypoints or {}) > 0 then return r.waypoints end
  end
  local left, out = {}, {}
  for i, s in ipairs(spots or {}) do left[i] = s end
  local cur = table.remove(left, 1)
  while cur do
    out[#out + 1] = cur
    local bi, bd = nil, math.huge
    for i, s in ipairs(left) do
      local d = (s[1] - cur[1]) ^ 2 + (s[2] - cur[2]) ^ 2
      if d < bd then bi, bd = i, d end
    end
    cur = bi and table.remove(left, bi) or nil
  end
  return out
end

function ns.MobQuest(m, goldH)
  local map, spots = ns.MobSpots(m)
  local items = {}
  for _, d in ipairs(ns.MobDrops(m)) do items[#items + 1] = d.item end
  return {
    id = "farm:" .. m.npc .. ":" .. (map or 0), kind = "farm", npc = m.npc, title = "Farm " .. m.name .. " in " .. (m.zone or "?"),
    map = map, zone = m.zone, waypoints = ns.MobRoute(m, map, spots), spots = spots, profit = math.floor(goldH or 0), cost = 0, play = 60,
    verified = (m.proven or 0) >= 0.5,  -- (the Gold list's rule, ns.FarmQuest)
    basis = ns.BasisText(m.share),      -- (its gold's basis, said with it in party chat: ns.ShareLines)
    steps = { { ["do"] = "farm", npc = m.npc, name = m.name, map = map, zone = m.zone, minutes = 60, items = items } },
  }
end

function ns.NpcOf(guid)
  guid = ns.Plain(guid)
  if type(guid) ~= "string" then return nil end
  local kind, _, _, _, _, id = strsplit("-", guid)
  if kind ~= "Creature" then return nil end
  return tonumber(id)
end

if not CreateFrame then return end

-------------------------------------------------------------------------------
-- tracking a creature: a map pin on the nearest spawn and the line to follow
-------------------------------------------------------------------------------
function ns.NearestSpot(map, spots)
  local here, _, px, py = ns.Where()
  local best, bd = 1, math.huge
  if here == map and px then
    for i, s in ipairs(spots) do
      local d = (s[1] - px * 1000) ^ 2 + (s[2] - py * 1000) ^ 2
      if d < bd then best, bd = i, d end
    end
  end
  return best
end

-- a map pin (and the line to follow) at a place: map id, x/y in permille
function ns.PinPlace(map, x, y, title)
  if not map or map == 0 or not x then return false end
  if C_Map and C_Map.SetUserWaypoint and UiMapPoint and ns.FeatureOn("pins") then
    local ok = pcall(C_Map.SetUserWaypoint, UiMapPoint.CreateFromCoordinates(map, x / 1000, y / 1000))
    if ok and C_SuperTrack and C_SuperTrack.SetSuperTrackedUserWaypoint then pcall(C_SuperTrack.SetSuperTrackedUserWaypoint, true) end
  end
  if ns.NavigateTo then ns.NavigateTo(map, x / 1000, y / 1000, title) end
  return true
end

function ns.TrackCreature(npc, quiet)
  local m = ns.Mob(npc)
  if not m then
    if not quiet then ns.Print("That creature isn't in the app's encyclopedia.") end
    return false
  end
  local map, spots = ns.MobSpots(m)
  if not map or #spots == 0 then
    if not quiet then ns.Print(m.name .. ": no known spawn points.") end
    return false
  end
  local s = spots[ns.NearestSpot(map, spots)]
  if C_Map and C_Map.SetUserWaypoint and UiMapPoint and ns.FeatureOn("pins") then
    local ok = pcall(C_Map.SetUserWaypoint, UiMapPoint.CreateFromCoordinates(map, s[1] / 1000, s[2] / 1000))
    if ok and C_SuperTrack and C_SuperTrack.SetSuperTrackedUserWaypoint then pcall(C_SuperTrack.SetSuperTrackedUserWaypoint, true) end
  end
  if ns.NavigateTo then ns.NavigateTo(map, s[1] / 1000, s[2] / 1000, m.name) end
  ns.db.tracking = { npc = npc, ts = time() }
  ns.Say("chatPins", string.format("Tracking %s (level %s) in %s: the map pin is on the nearest of its %d spawn points.",
    m.name, ns.MobLevelText(m), m.zone or "?", m.spawns or #spots))
  return true
end

-- "Track" clicked in the app: follow it once the new data is loaded
ns.On("WGF_READY", function()
  local t = (ns.Data() or {}).track
  if type(t) == "table" and t.kind == "creature" and t.id and (t.ts or 0) > (ns.db.trackedFromApp or 0) then
    ns.db.trackedFromApp = t.ts or time()
    if C_Timer then C_Timer.After(3, function() ns.TrackCreature(t.id) end) else ns.TrackCreature(t.id) end
  end
end)

-------------------------------------------------------------------------------
-- enemy tooltips: what it drops, gold and XP an hour at your level
-------------------------------------------------------------------------------
local MAX_TIP_DROPS = 12

local function unitLines(tt, guid)
  if not ns.db or ns.db.settings.mobTooltip == false then return end
  local npc = ns.NpcOf(guid)
  local m = npc and ns.Mob(npc)
  if not m then return end
  local level = ns.Plain(UnitLevel("player")) or 1
  local r = ns.MobRow(m, level, ns.Rested())
  tt:AddLine(" ")
  tt:AddDoubleLine("WoW Gold Finder", string.format("%.0f kills an hour", r.kills), 1, 0.82, 0, 0.7, 0.7, 0.7)
  -- how hard it is for you (the game's enemy-difficulty colours) and the moves it's been seen using
  local ec = ns.EASE_COLOR[r.easeLabel] or "ffffff"
  tt:AddDoubleLine("For you", r.easeLabel .. string.format(" (a kill about %.0f s)", r.perKill), 0.85, 0.75, 0.45,
    tonumber(ec:sub(1, 2), 16) / 255, tonumber(ec:sub(3, 4), 16) / 255, tonumber(ec:sub(5, 6), 16) / 255)
  local moves = ns.MobMoves(m)
  if #moves > 0 then
    local names = {}
    for i = 1, math.min(4, #moves) do names[i] = moves[i][1] end
    tt:AddLine("Moves seen: " .. table.concat(names, ", ") .. (#moves > 4 and string.format(" (+%d more)", #moves - 4) or ""), 0.85, 0.85, 0.85, true)
  else
    tt:AddLine("Moves seen: none", 0.6, 0.6, 0.6)
  end
  tt:AddDoubleLine("Each kill", ns.Money(m.value) .. " (" .. ns.BasisText(m.share) .. ")", 0.85, 0.75, 0.45, 1, 1, 1)
  local drops = ns.MobDrops(m)
  for i = 1, math.min(MAX_TIP_DROPS, #drops) do
    local d = drops[i]
    tt:AddDoubleLine(string.format("  %s  %s%%", ns.ItemName(d.item), d.chance >= 0.1 and string.format("%.0f", d.chance * 100)
        or string.format("%.1f", d.chance * 100)),
      d.value > 0 and (ns.Money(d.value * r.kills) .. "/h") or "-", 0.8, 0.8, 0.8, 0.8, 0.8, 0.8)
  end
  if #drops > MAX_TIP_DROPS then tt:AddLine(string.format("  +%d more (/wgf enemies)", #drops - MAX_TIP_DROPS), 0.6, 0.6, 0.6) end
  if m.money > 0 then
    tt:AddDoubleLine("  Money" .. ns.MoneyNote(m.moneyHow, m.moneyKills), ns.Money(m.money * r.kills) .. "/h", 0.8, 0.8, 0.8, 0.8, 0.8, 0.8)
  end
  if (m.skin or 0) > 0 then
    tt:AddDoubleLine("  Skinning", ns.Money(m.skin * r.kills) .. "/h", 0.8, 0.8, 0.8, 0.8, 0.8, 0.8)
  end
  tt:AddDoubleLine("Gold an hour", ns.Money(r.gold), 0.85, 0.75, 0.45, 0.25, 1, 0.25)
  if r.xp > 0 then
    tt:AddDoubleLine(string.format("XP: %d a kill", r.xp), string.format("%s an hour", ns.Thousands(r.xpH)), 0.85, 0.75, 0.45, 0.6, 0.8, 1)
    local rested = ns.RestedText(r.xpH, ns.Rested())
    if rested then tt:AddLine("  Rested: " .. rested, 0.6, 0.8, 1) end
  else
    tt:AddLine("No XP at your level", 0.5, 0.5, 0.5)
  end
  local age = ns.PricesOld and ns.PricesOld()
  if age then tt:AddLine(string.format("values from prices %s old", ns.Hours(age)), 0.6, 0.6, 0.6) end
  tt:Show()
end
ns.UnitTooltipLines = unitLines

ns.On("WGF_READY", function()
  if TooltipDataProcessor and Enum and Enum.TooltipDataType and Enum.TooltipDataType.Unit then
    TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Unit, function(tt, data)
      if tt ~= GameTooltip then return end
      local guid = data and ns.Plain(data.guid)
      if not guid and tt.GetUnit then
        local ok, _, unit = pcall(tt.GetUnit, tt)
        if ok and unit then local okg, g = pcall(UnitGUID, unit) guid = okg and ns.Plain(g) or nil end
      end
      unitLines(tt, guid)
    end)
  elseif GameTooltip and GameTooltip.HookScript then
    pcall(GameTooltip.HookScript, GameTooltip, "OnTooltipSetUnit", function(tt)
      local ok, _, unit = pcall(tt.GetUnit, tt)
      if ok and unit then local okg, g = pcall(UnitGUID, unit) unitLines(tt, okg and g or nil) end
    end)
  end
end)

-------------------------------------------------------------------------------
-- moves creatures use (seen on your target, focus and nameplates; never the combat log)
-------------------------------------------------------------------------------
local MAX_MOBS_WITH_MOVES = 3000
local seenCast, seenCount, mobsWithMoves = {}, 0, nil

local function recordCast(unit, castGUID, spellID)
  if not ns.db or ns.db.settings.recordMoves == false then return end
  unit, spellID, castGUID = ns.Plain(unit), ns.Plain(spellID), ns.Plain(castGUID)
  if type(unit) ~= "string" or not (unit == "target" or unit == "focus" or unit:find("^nameplate%d")) then return end
  local okp, isPlayer = pcall(UnitIsPlayer, unit)
  if not okp or ns.Plain(isPlayer) ~= false then return end
  local okc, canAttack = pcall(UnitCanAttack, "player", unit)
  if not okc or not ns.Plain(canAttack) then return end
  local okg, guid = pcall(UnitGUID, unit)
  local npc = okg and ns.NpcOf(guid)
  if not npc or type(spellID) ~= "number" then return end
  if type(castGUID) == "string" then
    if seenCast[castGUID] then return end
    seenCast[castGUID], seenCount = true, seenCount + 1
    if seenCount > 400 then seenCast, seenCount = {}, 0 end
  end
  local name
  if C_Spell and C_Spell.GetSpellName then name = C_Spell.GetSpellName(spellID) end
  if not name and GetSpellInfo then name = GetSpellInfo(spellID) end
  name = ns.Plain(name)
  if type(name) ~= "string" or name == "" then return end
  local all = ns.db.mobSpells or {}
  ns.db.mobSpells = all
  if not mobsWithMoves then
    mobsWithMoves = 0
    for _ in pairs(all) do mobsWithMoves = mobsWithMoves + 1 end
  end
  local t = all[npc]
  if not t then
    if mobsWithMoves >= MAX_MOBS_WITH_MOVES then return end
    t, mobsWithMoves = {}, mobsWithMoves + 1
    all[npc] = t
  end
  t[name] = (t[name] or 0) + 1
end
ns.RecordCast = recordCast
ns.On("UNIT_SPELLCAST_SUCCEEDED", recordCast)
ns.On("UNIT_SPELLCAST_CHANNEL_START", recordCast)

-------------------------------------------------------------------------------
-- enemies' level and elite / rare mark, seen on your target, mouseover and nameplates: the app
-- has neither for many of WoW: Forever's own creatures. Kept as "rank.lowest.highest level".
-------------------------------------------------------------------------------
local MAX_MOB_FACTS = 5000
local RANK_OF = { normal = 0, trivial = 0, minus = 0, elite = 1, rareelite = 2, worldboss = 3, rare = 4 }
local mobFactCount

local function recordUnit(unit)
  if not ns.db or not ns.FeatureOn("recordCreatures") then return end
  unit = ns.Plain(unit)
  if type(unit) ~= "string" then return end
  local okp, isPlayer = pcall(UnitIsPlayer, unit)
  if not okp or ns.Plain(isPlayer) ~= false then return end
  local okg, guid = pcall(UnitGUID, unit)
  local npc = okg and ns.NpcOf(ns.Plain(guid))
  if not npc then return end
  local okc, cls = pcall(UnitClassification, unit)
  local okl, lv = pcall(UnitLevel, unit)
  local rank = okc and RANK_OF[ns.Plain(cls) or ""]
  lv = okl and ns.Plain(lv) or nil
  if not rank or type(lv) ~= "number" or lv < 1 then return end  -- (-1: a skull, level unknown)
  local all = ns.db.mobFacts or {}
  ns.db.mobFacts = all
  if not mobFactCount then
    mobFactCount = 0
    for _ in pairs(all) do mobFactCount = mobFactCount + 1 end
  end
  local have = all[npc]
  local r, lo, hi = (have or ""):match("^(%d+)%.(%d+)%.(%d+)$")
  if not have then
    if mobFactCount >= MAX_MOB_FACTS then return end
    mobFactCount = mobFactCount + 1
  end
  lo, hi = tonumber(lo), tonumber(hi)
  local fact = string.format("%d.%d.%d", rank, math.min(lo or lv, lv), math.max(hi or lv, lv))
  if fact ~= have then all[npc] = fact end
  -- its health and mana at this level (max values, read out of combat; the game hides them in a
  -- fight, and 100 is health in per cent only): they replace the app's estimate. "health.mana" by level
  if not (InCombatLockdown and InCombatLockdown()) then
    local okh, hp = pcall(UnitHealthMax, unit)
    hp = okh and ns.Plain(hp) or nil
    if type(hp) == "number" and hp > 0 and hp ~= 100 then
      local okm, mp = pcall(UnitPowerMax or UnitManaMax, unit, 0)
      mp = okm and ns.Plain(mp) or nil
      local stats = ns.db.mobStats or {}
      ns.db.mobStats = stats
      local t = stats[npc] or {}
      stats[npc] = t
      t[lv] = string.format("%d.%d", hp, (type(mp) == "number" and mp > 0) and mp or 0)
    end
  end
end
ns.RecordUnit = recordUnit
ns.On("PLAYER_TARGET_CHANGED", function() recordUnit("target") end)
ns.On("UPDATE_MOUSEOVER_UNIT", function() recordUnit("mouseover") end)
ns.On("NAME_PLATE_UNIT_ADDED", recordUnit)

-------------------------------------------------------------------------------
-- creatures' 3D models. The app ships the display ID of every classic creature; WoW: Forever's own
-- creatures have none, so the model of one you target or mouse over is noted here (Settings: Record
-- creature models) and the app adds it to the encyclopedia. Kept as {npc = display ID}.
-------------------------------------------------------------------------------
local MAX_MOB_MODELS = 3000
local mobModelCount
local probe        -- a hidden model that reads a unit's display ID
local probed = {}  -- creatures whose unit had no model this session: not tried again

-- the display ID on a unit; or nil, and true when the game hides it just now (in combat, instances)
local function unitDisplay(unit)
  if not probe then
    probe = CreateFrame("PlayerModel", nil, UIParent)
    probe:SetSize(1, 1)
    probe:SetPoint("BOTTOMLEFT", UIParent, "BOTTOMLEFT", 0, 0)
    probe:SetAlpha(0)
    if probe.EnableMouse then probe:EnableMouse(false) end
  end
  local hidden = false
  -- hidden first; shown (invisible) if a hidden model doesn't load the unit
  for _, shown in ipairs({ false, true }) do
    probe:SetShown(shown)
    local ok, set = pcall(probe.SetUnit, probe, unit)
    local okd, id = pcall(probe.GetDisplayInfo, probe)
    pcall(probe.ClearModel, probe)
    hidden = hidden or not ok or (okd and issecretvalue and issecretvalue(id)) or false
    id = okd and ns.Plain(id) or nil
    if ok and ns.Plain(set) ~= false and type(id) == "number" and id > 0 then
      probe:Hide()
      return id
    end
  end
  probe:Hide()
  return nil, hidden
end

local function learnModel(unit)
  if not ns.db or not ns.FeatureOn("recordModels") then return end
  unit = ns.Plain(unit)
  if type(unit) ~= "string" then return end
  local okp, isPlayer = pcall(UnitIsPlayer, unit)
  if not okp or ns.Plain(isPlayer) ~= false then return end
  local okg, guid = pcall(UnitGUID, unit)
  local npc = okg and ns.NpcOf(ns.Plain(guid))
  local b = ns.Bestiary()
  -- only the encyclopedia's creatures it has no model for
  if not npc or probed[npc] or not (b and b.mobs[npc]) or #ns.MobDisplays(npc) > 0 then return end
  local all = ns.db.mobModels or {}
  ns.db.mobModels = all
  if not mobModelCount then
    mobModelCount = 0
    for k in pairs(all) do
      local s = b.mobs[k]
      -- the app has it now: no need to keep it
      if (packedModels(s) or "") ~= "" then all[k] = nil else mobModelCount = mobModelCount + 1 end
    end
  end
  if mobModelCount >= MAX_MOB_MODELS then return end
  local id, hidden = unitDisplay(unit)
  if not id then
    if not hidden then probed[npc] = true end  -- (a hidden one is tried again later)
    return
  end
  all[npc] = id
  mobModelCount = mobModelCount + 1
end
ns.LearnModel = learnModel
ns.On("PLAYER_TARGET_CHANGED", function() learnModel("target") end)
ns.On("UPDATE_MOUSEOVER_UNIT", function() learnModel("mouseover") end)

-------------------------------------------------------------------------------
-- a creature's 3D model in a box (drag to turn it, wheel to zoom). Drawn by its display ID
-- (SetDisplayInfo, as Blizzard's own UI does: any creature, seen nearby or not), the next ID when
-- one doesn't draw. With none known, the game is asked about the creature (a tooltip query) and
-- SetCreature tried again until it draws. A spinner shows while it loads. If nothing has loaded
-- after a few seconds, a WoW: Forever creature named after a classic one gets that one's model
-- (its hover says so); otherwise the box says there's no model: never an empty box.
-------------------------------------------------------------------------------
local MODEL_WAIT = 5        -- seconds before the box says there's no model
local DISPLAY_WAIT = 1.5    -- seconds a display ID gets before the next one is tried
local MODEL_RETRY = 0.5     -- seconds between SetCreature tries
ns.MODEL_WAIT = MODEL_WAIT

-- the game's own loading spinner, or a turning icon when this client has no such template
local function spinner(parent)
  local ok, s = pcall(CreateFrame, "Frame", nil, parent, "LoadingSpinnerTemplate")
  if ok and s and type(s.Anim) == "table" then return s end
  if ok and s then s:Hide() end
  s = CreateFrame("Frame", nil, parent)
  s:SetSize(32, 32)
  s.tex = s:CreateTexture(nil, "OVERLAY")
  s.tex:SetAllPoints()
  ns.SetIcon(s.tex, "loading")
  s.angle = 0
  s:SetScript("OnUpdate", function(self, elapsed)
    self.angle = (self.angle - (elapsed or 0) * 2 * math.pi) % (2 * math.pi)  -- a turn a second
    if self.tex.SetRotation then self.tex:SetRotation(self.angle) end
  end)
  s.fallback = true
  return s
end

-- the game asks the server about a creature it hasn't seen, so SetCreature can draw it
local askTip
local function askGame(npc)
  local link = "unit:Creature-0-0-0-0-" .. npc .. "-0000000000"
  if C_TooltipInfo and C_TooltipInfo.GetHyperlink then
    pcall(C_TooltipInfo.GetHyperlink, link)
    return
  end
  askTip = askTip or CreateFrame("GameTooltip", "WoWGoldFinderAskTip", UIParent, "GameTooltipTemplate")
  pcall(askTip.SetOwner, askTip, UIParent, "ANCHOR_NONE")
  pcall(askTip.SetHyperlink, askTip, link)
end

local function hasModel(m)
  if not m.GetModelFileID then return false end
  local ok, id = pcall(m.GetModelFileID, m)
  id = ok and ns.Plain(id) or nil
  return type(id) == "number" and id > 0
end

-- done loading: "shown" (the model) or "none" (the box says so)
local function settle(m, state)
  m.state = state
  m.spinner:Hide()
  m.note:SetShown(state == "none")
  if state == "shown" then
    pcall(m.SetFacing, m, m.facing or 0)
    if m.zoom then pcall(m.SetCamDistanceScale, m, m.zoom) end
  end
end

-- the current try: a display ID while any is left, then the creature itself, then (last) the classic
-- creature it's named after
local function request(m)
  if m.classic then pcall(m.SetDisplayInfo, m, m.alike)
  elseif m.which <= #m.ids then pcall(m.SetDisplayInfo, m, m.ids[m.which])
  else pcall(m.SetCreature, m, m.npc) end
  pcall(m.SetFacing, m, m.facing or 0)
end

-- while it loads (OnUpdate): drawn yet? if not, the next try, until the wait is over
local function loadTick(m, elapsed)
  m.waited, m.since = m.waited + elapsed, m.since + elapsed
  if hasModel(m) then settle(m, "shown") return end
  if m.classic then
    -- the look-alike had its time too: the box says there's no model
    if m.since >= DISPLAY_WAIT then settle(m, "none") end
    return
  end
  if m.waited >= MODEL_WAIT then
    if not m.alike then settle(m, "none") return end
    -- nothing of its own drew: the model of the classic creature it's named after (its hover says so)
    m.classic, m.since = true, 0
  elseif m.which <= #m.ids then
    if m.since < DISPLAY_WAIT then return end
    m.which, m.since = m.which + 1, 0
    if m.which > #m.ids then askGame(m.npc) end
  elseif m.since >= MODEL_RETRY then
    m.since = 0
  else
    return
  end
  request(m)
  if hasModel(m) then settle(m, "shown") end
end

-- show a creature in the box (the same creature again keeps it as it is)
function ns.ShowCreatureModel(m, npc)
  if not npc or (m.npc == npc and m.state) then return end
  m.npc, m.state, m.waited, m.since, m.facing, m.classic = npc, "loading", 0, 0, 0, nil
  local ids, alike = ns.MobDisplays(npc)
  m.ids, m.which, m.alike = ids, 1, alike
  pcall(m.ClearModel, m)
  m.note:Hide()
  m.spinner:Show()
  if #m.ids == 0 then askGame(npc) end
  request(m)
  if hasModel(m) then settle(m, "shown") end
end

function ns.CreatureModel(parent)
  local m = CreateFrame("PlayerModel", nil, parent)
  m.bg = m:CreateTexture(nil, "BACKGROUND")
  m.bg:SetAllPoints()
  m.bg:SetColorTexture(1, 1, 1, 0.04)
  m.spinner = spinner(m)
  m.spinner:SetPoint("CENTER")
  m.spinner:Hide()
  m.note = ns.Wrap(ns.Text(m, "GameFontDisableSmall"), 2)
  m.note:SetPoint("LEFT", 8, 0)
  m.note:SetPoint("RIGHT", -8, 0)
  m.note:SetJustifyH("CENTER")
  m.note:SetText("No model for this creature.")
  m.note:Hide()
  m:EnableMouse(true)
  if m.EnableMouseWheel then m:EnableMouseWheel(true) end
  m:SetScript("OnMouseDown", function(self) self.dragX = GetCursorPosition() end)
  m:SetScript("OnMouseUp", function(self) self.dragX = nil end)
  m:SetScript("OnUpdate", function(self, elapsed)
    if self.state == "loading" then loadTick(self, elapsed or 0) end
    if not self.dragX then return end
    local x = GetCursorPosition()
    self.facing = (self.facing or 0) + (x - self.dragX) * 0.015
    self.dragX = x
    pcall(self.SetFacing, self, self.facing)
  end)
  m:SetScript("OnMouseWheel", function(self, delta)
    self.zoom = math.min(2.5, math.max(0.5, (self.zoom or 1) - delta * 0.1))
    pcall(self.SetCamDistanceScale, self, self.zoom)
  end)
  -- (a model that turns up after the wait still replaces the note)
  m:SetScript("OnModelLoaded", function(self) if self.npc and self.state ~= "shown" then settle(self, "shown") end end)
  -- opened again later: loaded afresh
  m:SetScript("OnHide", function(self) self.npc, self.state = nil, nil end)
  m:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
    GameTooltip:SetText("Model", 1, 0.82, 0)
    GameTooltip:AddLine("Drag to turn it, mouse wheel to zoom.", 1, 1, 1, true)
    local mob = self.classic and self.state == "shown" and self.npc and ns.Mob(self.npc)
    if mob then GameTooltip:AddLine("Model of the classic " .. mob.name .. ".", 1, 1, 1, true) end
    GameTooltip:Show()
  end)
  m:SetScript("OnLeave", function() GameTooltip:Hide() end)
  return m
end

-------------------------------------------------------------------------------
-- your XP: level, XP, rested pool (for the app), and what your kills really give
-------------------------------------------------------------------------------
local last = {}

local function readXP()
  local lv, xp, mx = ns.Plain(UnitLevel("player")), ns.Plain(UnitXP and UnitXP("player")), ns.Plain(UnitXPMax and UnitXPMax("player"))
  if type(lv) ~= "number" or type(xp) ~= "number" or type(mx) ~= "number" then return nil end
  return lv, xp, mx
end

function ns.SaveXP()
  if not ns.db then return end
  local lv, xp, mx = readXP()
  if not lv then return end
  local resting = IsResting and ns.Plain(IsResting())
  local me = ns.Char()
  if not me then return end
  me.xp = { level = lv, xp = xp, max = mx, rested = ns.Rested(), resting = resting and true or false, ts = time() }
  last = { level = lv, xp = xp, max = mx, rested = ns.Rested() }
end

local function ewma(old, new, w) if not old then return new end return old * (1 - w) + new * w end

-- XP gained just now from the creature you have targeted (dead): compare with the formula.
-- Not in a group (XP is shared there).
function ns.CalibrateXP(gained, mobLevel, rank, level, restedBefore)
  if not ns.FeatureOn("recordXP") or not gained or gained <= 0 or not mobLevel or mobLevel <= 0 then return end
  local expect = ns.KillXP(mobLevel, level, rank)
  if expect <= 0 then return end
  if (restedBefore or 0) > 0 then expect = expect + math.min(restedBefore, expect) end
  local me = ns.Char()
  if not me then return end
  local c = me.xpCal or { kills = 0 }
  me.xpCal = c
  c.kills = (c.kills or 0) + 1
  c.ratio = ewma(c.ratio, math.min(5, math.max(0.2, gained / expect)), 0.1)
  c.ts = time()
end

local lastKill
ns.On("PLAYER_XP_UPDATE", function(unit)
  if unit and unit ~= "player" then return end
  local lv, xp, mx = readXP()
  if not lv then return end
  local gained
  if last.level == lv and last.xp then gained = xp - last.xp
  elseif last.level and lv == last.level + 1 and last.max and last.xp then gained = (last.max - last.xp) + xp end
  local grouped = IsInGroup and ns.Plain(IsInGroup())
  if gained and gained > 0 and not grouped then
    local okg, guid = pcall(UnitGUID, "target")
    guid = okg and ns.Plain(guid) or nil
    local okd, dead = pcall(UnitIsDead, "target")
    if guid and guid ~= lastKill and okd and ns.Plain(dead) and ns.NpcOf(guid) then
      lastKill = guid
      local okl, mlv = pcall(UnitLevel, "target")
      mlv = okl and ns.Plain(mlv) or nil
      local cls = UnitClassification and ns.Plain(UnitClassification("target"))
      local rank = (cls == "elite" or cls == "worldboss") and 1 or (cls == "rareelite" and 2) or 0
      if type(mlv) == "number" then ns.CalibrateXP(gained, mlv, rank, last.level, last.rested) end
    end
  end
  ns.SaveXP()
end)
ns.On("PLAYER_ENTERING_WORLD", function() ns.SaveXP() end)
ns.On("PLAYER_LEVEL_UP", function() if C_Timer then C_Timer.After(1, ns.SaveXP) else ns.SaveXP() end end)
ns.On("UPDATE_EXHAUSTION", function() ns.SaveXP() end)
ns.On("PLAYER_UPDATE_RESTING", function() ns.SaveXP() end)

# WoW Gold Finder: requirements and build plan (1.10, December 2026)

Status: ☐ to do · ◐ in progress · ☑ done. Requirements are worded the way they were asked, grouped by topic.
Standing rules are at the bottom.

## 1. Requirements

### Data you can trust
- **R1. Date stamps and date filter on every view.** Every snapshot carries its capture time. Every view (app and
  addon) has a date filter and shows the date range its numbers come from. Downloading the app from GitHub must
  never make old data look fresh. It should say, for example, "pulled from the auction house API over the
  first week of December".
- **R2. A database snapshot ships with the app.**
  - (a) Included in the installers and the GitHub release package.
  - (b) Committed to the GitHub repo at the end of this build.
  - Never includes the API key or `config.json`.
- **R3. Quality check of all data** now that there are many snapshots: find and fix real problems.
- **R4. Profit justification.** Explain the Deals tab's "Expected profit" (Tellurium Necklace of the Tiger:
  buy 2 at ≤2g99s, sell at 4g76s, cost 5g99s + 59s65c deposit, expected +74s28c). Is it a bug?

### Market and charts (app and addon)
- **R5. Compare Horde, Alliance and Blackwater** values and charts on an item's market view (a switch, section or
  overlay), in the app and the addon.
- **R6. Current listings with quantities** in the graph view, in the app and the addon.
- **R7. H / A / BW toggle on the chart** (app and addon), plus a **Blackwater verdict**:
  - Do Blackwater auctions of this item actually sell?
  - Is there a profit chance there, even though it's cheaper at the faction's own market?
- **R8. Shortcut + click** on an item in your bags (in game) opens the Moomoo-style chart with the current listings.

### Enemies, farming and XP (app and addon)
- **R9. Enemy tooltip.** Hovering any enemy shows its drop rates for everything it can drop, gold per hour per
  item and in total.
- **R10. Encyclopedia of all enemies** (app and addon):
  - Content: drops, gold/hour, location, level and stats.
  - Click an enemy to track it and get a path to it.
  - Model viewer with rotation, plus the enemy's move/attack list.
  - Search, filters, and sorting by ease, then by gold/hour or XP/hour.
- **R11. XP farm view** that works like the gathering tab (app and addon), and is also built into R9 and R10.
  - Detects every rested bonus.
  - Respects your kill speed and level.

### Breadth
- **R12. Close every gap between the app and the addon.** Everything the app has, the addon has too.
- **R13. Use forever-db as much as possible.** The CurseForge ForeverDB addon is built from the same master file the app
  already downloads weekly, so the data is already here. Build as many features on it as make sense (see §3).
- **R14. Suggestions** for further gameplay-optimising features (see §4).

### Usability (starts once R1–R14 are actioned)
- **R16. User stories** for every kind of person who uses or touches the app and addon (see step 19 for the
  starting list), each with what they want to get done, what they need to see, and what would confuse them.
- **R17. Two separate reviews: UX, then UI.**
  - UX: is the next action always obvious? Remove clutter, make things identifiable.
  - UI: specific actions get specific icons (the same icon everywhere for the same action).
  - Build a proper UI kit (buttons, icons, badges, colours, panels, lists, charts, empty/loading/error states) so
    the app and the addon look consistent, and use only the kit.
- **R18. Every state analysed and designed:** no data yet, loading, empty, error, stale / not live, filtered, partial
  data, first run, addon not installed, in game vs at the auction house. Helper text moves into popups (hover / ⓘ)
  to declutter, and every view is grouped into sections the way the Gathering tab is.
- **R19. One context per view.** Buttons and data in a view always belong to what the view is about. For example,
  an item's market view shows only that item: its houses, its chart, its listings, its actions. Nothing from other
  items or other contexts mixes in.

## 2. Build plan

Order: data trust first (it touches every view), then market, then enemies/XP, then forever-db features, then
parity, then release. Every step ships with tests, and those tests never touch `data/`.

| # | Step | Covers | Status |
|---|------|--------|--------|
| 1 | Make the GitHub repo private. | rules | ☑ |
| 2 | Data quality audit on a copy of the database (background); fix the real problems it finds. | R3 | ☑ |
| 3 | Date filter: `date_range` in the profile (All / 24h / 3d / 7d / custom). `Market(since, until)`, trends and item charts honour it. Listing-based views say listings are from the newest snapshot. | R1 | ☑ |
| 4 | Data range bar on every app view: source, first and last snapshot, count per house, age of the newest. An amber "not live" banner when the newest is over 2h old. | R1 | ☑ |
| 5 | Item drawer: Horde / Alliance / Blackwater toggles, a series per house, listings per house, the "Where to sell" verdict. | R5 R6 R7 | ☑ |
| 6 | Profit answer: the expected-profit formula, with the numbers. Propose showing "if all sell" next to "expected" (only if you OK it). | R4 | ☑ answered |
| 7 | Snapshot tool (`tools/make_snapshot.py`): consistent backup, without cache tables, compressed, with a manifest of the date range. The app seeds `data/` from it on first start (never over an existing database). The installer and portable package carry it; the release gets it as an asset. | R2a | ☑ |
| 8 | Bestiary model (`wowgold/bestiary.py`): every hostile creature, with:<br>• level, rank, type, faction, zones and spawn counts;<br>• drops from Forever recordings (falling back to the labelled 1.12 tables);<br>• money, value per kill, kill time at your level, and ease;<br>• gold/h, XP per kill and XP/h (Classic formula, elites, grey mobs, rested);<br>• respawn, rare spawns and notes. | R9 R10 R11 | ☑ |
| 9 | App: an **Encyclopedia** tab (search, filters, sorting by ease then gold/h or XP/h, a detail drawer with drops, map spots and "Track in game") and an **XP** mode in Farming (rested pool from the addon, measured kill speed). | R10 R11 | ☑ |
| 10 | Addon, enemy tooltip: drops with rates, value each, gold/h per item and in total, XP/kill and XP/h (rested aware). | R9 R11 | ☑ |
| 11 | Addon, Encyclopedia tab: search, filters, sorting, detail pane, a rotatable 3D model (PlayerModel `SetCreature`, drag to rotate, wheel to zoom), the moves it has been seen casting (recorded from spellcast events, not the combat log), Track = path to the nearest spawn. | R10 | ☑ |
| 12 | Addon, XP view in Farming: XP/h list, the rested pool (`GetXPExhaustion`), and time to level. | R11 | ☑ |
| 13 | Addon chart window: Moomoo-style candles, volume, H/A/BW toggles, 24h/3d/7d/all range, listings with quantities, the Blackwater verdict. Opens from Alt+click on a bag item (the modifier is a setting) and from the Market/Deals tabs. Items without a chart are requested from the app on the next sync. | R5 R6 R7 R8 | ☑ |
| 14 | Addon date filter and data range: a range setting synced to the app, and the data range and age in every tab header. | R1 | ☑ |
| 15 | forever-db features (§3). | R13 | ☑ (travel times and exploration XP proposed in §4) |
| 16 | Parity audit: list every app feature, check the addon has it, close the gaps. | R12 | ☑ |
| 17 | Fixes from the quality audit, with tests (trend targets capped by what was paid, median track record, quest calibration, watched hours, daily candle recount, vendor buys limited to everyday goods). The rest are proposals in §4. | R3 | ☑ |
| 18 | Release: version bump, full tests, installers with the snapshot, private release; commit the snapshot to the repo (split into <95 MB parts, since GitHub refuses files over 100 MB). | R2 | ☑ 1.10.0, 5 Dec (snapshot 2–5 Dec, 36 MB; the background service still needs a restart to run it) |
| 19 | User stories (`docs/USER_STORIES.md`), one set per persona:<br>• solo gold-maker who flips at the AH;<br>• gatherer / farmer levelling a profession;<br>• crafter;<br>• leveller chasing XP;<br>• party leader and party members (who may not have the addon);<br>• player who only uses the addon in game;<br>• player on a phone away from home;<br>• first-time installer (Windows / Linux);<br>• someone who downloads an old copy (stale data);<br>• you as maintainer (releases, health checks, data quality). | R16 | ☑ |
| 20 | UX review (separate document): walk every story through the app and addon, list where the next action isn't obvious, clutter, unclear labels, mixed contexts; a fix list ranked by impact. | R17 R19 | ☑ `docs/UX_REVIEW.md` (fixes wait for your OK) |
| 21 | UI review (separate document): audit every screen against a kit; list inconsistent buttons, colours, spacing, icons; map each action to one icon. | R17 | ☑ `docs/UI_REVIEW.md` (fixes wait for your OK) |
| 22 | UI kit: shared components for the web app (CSS + JS) and the addon (`UI.lua`): icon set per action (buy, sell, track, farm, chart, watch, share, refresh, settings…), buttons, badges, section headers, info popups, lists, chart frame, state panels. | R17 | ☐ |
| 23 | State catalogue: every view × every state (no data, loading, empty, error, stale, filtered, partial, first run, addon missing, AH open/closed), each with a designed look and wording. | R18 | ☑ `docs/STATES.md` (fixes wait for your OK) |
| 24 | Rebuild the views on the kit: sections like the Gathering tab, helper text in popups, one context per view (item views show only that item), the specific icons. App first, then the addon. Screenshot checks. | R17 R18 R19 | ☐ |
| 25 | Re-review with the user stories; fix what's left; release. | R16–R19 | ☐ |
| 26 | In-app updates (asked 5 Dec): the app and the addon see a new GitHub release; one click downloads it, checks the checksum, tries it on the side, swaps it in (old copy kept in `data/updates/previous`, rolled back on failure), installs the addon and restarts. Git checkouts are never overwritten. The button in the addon and the one in the app do the same: both update the app and the addon. Whenever the app starts at a new version (however it was updated), it puts the matching addon into WoW (never an older one over a newer one) and rewrites the addon's data. | — | ◐ built and tested as 1.11.0; needs the public releases repo and a first release |
| 27 | Node locations from forever-db only (asked 5 Dec). | — | ☑ |

## 3. forever-db features (R13)

The tables already in the weekly download, and what they can power (☑ built, ☐ proposed in §4):
- ☑ **Quest XP and gold per hour** (`qrw` money/XP/items, `qwk` measured minutes per quest, `qg`/`qe` givers, `quest` levels).
  The best quests at your level, next to grinding in the XP view. *Built: Farming → Quests (app and addon; the addon
  hides quests you've done and pins the quest giver).*
- ☑ **Rare-spawn hunting** (`rare`, rank 4 npcs, their drops, spawn points, respawn). Rares worth checking, with value per kill. *Built: Encyclopedia → Rare / Rare elite, sorted by value.*
- ☑ **Vendor → auction house flips** (`vend`, `vendx` prices, limited stock, `vp`). Items a vendor sells for less than
  they sell for on the auction house (limited-supply recipes, reagents), with the path to the vendor. *Built: Deals → From
  vendor (everyday goods only: 3+ vendors stock them without a limit; herbs and recipes come a few at a time). forever-db
  drops the stock limit (`vp`/`vendx` have none), so it comes from cMaNGOS classic-db's 1.12 vendor tables
  (`wowgold/vendor_stock.json`).*
- ☑ **Cheaper reagents from vendors** in crafting costs and shopping lists, with where to buy them.
- ☐ **Travel times** (`taxi`, `fcost`, `spf` flight paths, boats, portals). Farther quest stops get realistic
  travel time; "fly to X" steps.
- ☑ **Trainers** (☐ food and drink) (`spf` trainers/Food/Drink). The nearest trainer for your next profession rank,
  and the nearest food/water vendor on farming routes. *Built: Gathering → Coming up → Where to train (app and addon:
  "train now" once you're skilled enough for the next rank, click to pin the trainer).*
- ☑ **Dungeon creatures** (`ind`, `dng`). The encyclopedia says "inside Deadmines" and paths to the entrance.
- ☑ **World drops by level** (`world`). Which valuable BoE world drops your farming level can produce. *Built: farming
  and the encyclopedia pool exactly these over every kill at that level; everything else a creature drops keeps its own
  rate.*
- ☑ **Holiday calendar** (`hol`). Upcoming events that move prices (holiday reagents, costumes). *Built: a "coming up" line on
  the Market tab (app and addon), from the game's own calendar data.*
- ☐ **Exploration XP** (`area` exploration levels, `explore`). Undiscovered areas worth XP on the way.

## 4. Suggestions (R14, proposals: built only if you say yes)
- "If it all sells" next to "Expected profit" on every deal, with a one-line reason for the difference.
- Don't count your own auction-house purchases (recorded by the addon) as market demand.
- Session tracker: gold and XP per hour of your real play session, compared with the estimate.
- Price alerts in game: whisper-style notices when a watched item drops below your price while you're at the AH.
- Undercut watch: your posted auctions that have been undercut since you posted, with a repost price.
- Mailbox helper: what to post, vendor or keep, as soon as the mailbox opens.
- Level-up planner: zone order by XP/h with quests + grinding, with gear upgrades from the AH under a budget.
- Travel times from flight paths, boats and portals (`taxi`, `fcost`, `spf`): farther stops get realistic travel time
  and "fly to X" steps. Needs world coordinates for every zone, which only part of the data has.
- Exploration XP: undiscovered areas worth XP on the way. forever-db's area table has the areas, but the XP formula for
  Forever can't be checked against the data, so the numbers could be wrong.
- Food and drink vendors nearest your farming loop.

From the data quality audit (not shipped: each changes what the app recommends):
- Blackwater sells are weaker evidence than faction sales (64–73% of the 80% lower sales bound met, against 78–86%):
  a Blackwater haircut like the gear one, and treat "many listings at one price vanish and are relisted" as a
  cancellation on busy gear markets too.
- "Sales ✓" for items with no sale in 24 hours: cap at today's market value and drop the verified mark.
- Bait listings (one silly ask) lift market value, Gainers and spike signals: cap market value at about 3x the cheapest
  listing (vendor price for grey items) and require sales for Gainers.
- Size positions to the planner's 48-hour horizon instead of 3 days of demand (expected profit vs "if all sells" gap).
- Database size (about 1 GB once 14 days are kept): skip hourly points identical to the last one, and drop one index.
- Score buy signals against real sales (did someone pay the target, after the cut, within a day?) instead of the
  asking price drifting back; drop or rescore "supply drop", which has no predictive value so far.

## 5. Approved 5 Dec ("go" to every recommendation)

Worked top to bottom; each block ends with a release. ☐ to do, ◐ in progress, ☑ done.

**A. Release 1.11.0**
- ☑ A1 A git checkout updates from the same buttons: fetch, check the remote has the new version and is a fast-forward,
  try it on the side, then `git merge --ff-only` (refused while tracked files have uncommitted changes).
- ☑ A2 Commit and push.
- ☑ A3 Rebuild the snapshot from today's data (2 Dec 05:04 → 5 Dec 15:05); build every package.
- ☑ A4 One repo, made public (5 Dec, your call: no second repo): history rewritten so no commit holds the old
  third-party spot file, its fetcher, mentions of it or your character's name (backup bundle in `private/`); the
  1.10.0 release (its packages held that file) deleted; release v1.11.0 with all packages, the update zip and
  SHA256SUMS.txt. GitHub may still serve the old commits by their exact ID for a while (your call: public now).
- ☑ A5 Restart the background service (5 Dec 15:44; the addon in WoW followed to 1.11.0).

**B. 1.11.1: numbers you can trust** (released 5 Dec)
- ☑ B1 Crash guard: never relist above today's market value.
- ☑ B2 Gear and Blackwater sales rates × 0.6 (the Blackwater haircut); busy gear relisted at one price is a cancellation.
- ☑ B3 Lift the Plan's 12-task cap (app and quest board).
- ☑ B4 Trend buy signals out of the Plan (sell signals stay). *Checked: the Plan never used them; they live in Patterns,
  now judged on real sales (B6).*
- ☑ B5 Hourly Plan paper-trading log, scored a day later on what buyers paid; the running number is on the Plan tab and
  the quest board.
- ☑ B6 Audit items: "sales ✓" with no sale in 24 h capped at market value and unmarked; bait-listing cap (3× cheapest
  for gear, 10× for goods: measured on real sales; no grey-item cap, which buyers' prices contradicted) and Gainers
  need a sale in 24 h; positions sized to the 48-hour horizon; buy signals scored on real sales, "supply drop" dropped;
  smaller database (price history without its duplicate index: −22%).
- ◐ B7 forever-db fixes: quests you can't take (#1), world-drop rates from `world` (#2), Demonsage/Marefoil (#4), node
  chances from `odrop` and the Pristine double count (#5), limited-stock vendor items (#6), quest items as drops (#10).
  *All built except #4: neither forever-db nor the client tables say what Herbalism skill Demonsage and Marefoil need.*
- ☑ B8 Review bugs: STATES D2–D10, UI D2–D5.
- ☑ B9 Your own auction-house buys don't count as demand (the addon saves them); "if it all sells" next to expected
  profit everywhere.

**C. 1.12: easier to use**
- ☑ C1 UX top 10 (bundled history shown before a key; likely-gone rows sorted lower).
  *Addon (#6 detail views show only the detail, #7 one name per thing, #8 the Plan's header) and app (plan order, one
  Houses toggle in the item view, freshness said once: a data bar and one banner worded by its cause, Live again;
  helper text in ⓘ; no NaN%; one name per thing; core columns, the rest in each row's drill-down; likely-gone rows
  last; the bundled history before a key). Every story in UX_REVIEW "Status after 1.12".*
- ☑ C2 UX open questions as recommended (same default plan mode; Train now and Coming up crafts in the app; right-click
  to forget; the chart window is the addon's item view; ease and moves in the enemy tooltip; the AH panel stops
  auto-switching; the Farming XP kill-time bug; party chat stays short).
  *Addon side done: the Plan ranks by Return on gold unless you picked another ranking, right-click forgets, the chart
  window is the item view (alert editor inside), ease and moves in the enemy tooltip, the AH panel stays on your view
  ("Deals (n)"), party chat is 2–3 lines with the steps (raid chat in a raid). App side done: Return on gold by
  default, Coming up crafts, Where to train with Train now (Crafting and Gathering each list their own professions),
  the kill-time bug (each creature's walk from its own spawns). The addon's kill time matches the app's since 1.12
  (J8), and quest kills (the XP quest times) use the same kill time since 6 Dec.*
- ☑ C3 UI decisions B1–B8 (names: Plan, Enemies, Patterns).
  *Addon: Plan, Enemies, Patterns, XP quests, Rank by, Include unproven; Settings pages General / In game / Advanced.
  App: the same names, Deals' seven groups, one Houses toggle (the first one picked draws the candles), a Save bar on
  My Character.*
- ☑ C4 Session tracker; undercut watch. *Built as K1 and K2 (1.12.0).*
- ☑ C5 forever-db #7, 9, 11, 12, 13, 15, 18, 23: quest reward items in quest gold and a Most gold order (#7); open or
  sell for containers, and dropped containers at the better of the two in Farming (#9); contested / other faction's
  zones marked, never re-ranked (#11); turn-ins and objectives, the turn-in pinned once you're on the quest (#12);
  extra creature spots (#13); zones for your level (#15); the nearest mailbox to each loop, the other faction's
  towns left out (#18); the forever-db build in Setup and the addon's Settings (#23). *In-game check still to do.*

**D. 1.13: bigger pieces**
- ◐ D1 UI kit and the views rebuilt on it (steps 22, 24), app then addon.
  *App done: one kit (badges, state panels, ⓘ popups, icon buttons, facts) and every tab rebuilt on it, checked at
  1440 and 390 px; every table follows glance, hover, click (a cell shows its value and at most one tag a row, the
  detail is on hover, a click opens the row's drill-down with the rest and its actions).
  Addon side done (1.12 branch): the kit (tones, icons with fallbacks, badges, flat buttons, toggles, switches,
  segmented choices, cycles, toolbars, hints with hovers, flat tabs) and every tab, the item view and the AH panel
  rebuilt on it. Layout by construction: toolbar rows wrap, the lines under them chain and wrap (`ns.Wrap`,
  `ns.Stack`), lists start under them, a row's amount column fits its text; detail views hide the list's controls.
  Fullscreen (title-bar button, `/wgf full`, remembered). The harness sweeps every tab and state at 620×480 to
  fullscreen 2560×1440 for overlaps, text cut short and tooltips too big for the screen. Glance, hover, click: one-line
  rows (name, the sorted-by number, one short tag), the rest on hover, a click opens the row's details with its
  actions as buttons; short hints with hovers. Settings: a switch for every in-game feature (47, all on by default),
  each walked off and on by the harness. In-game check still to do.*
- ◐ D2 Quest times for unmeasured quests (#3); fishing pools (#8); travel times (#19).
  *All built and tested (app and addon); waits for an in-game check: flight map names and known paths, the line to
  the flight master and on after landing, quest stops moving on as objectives complete, pool loops. Quest estimates
  run about 3.6× the 99 timed quests (those look overlevelled); portals and the hearthstone aren't counted.*
- ☑ D3 Data coverage: `tools/coverage.py` audits every item, creature, drop, quest, zone, place, path, gathering node
  and profession, and whether each reaches the app and the addon; what no source has is a named exception with why.
  *Filled: a chart for every listed item (packed, no request flow), no list caps, dungeon creatures at their entrance,
  quest XP/money/items from Blizzard's API where forever-db has none, classic drop rates the Forever kills rule out
  left out, Zephras Isle terrain, city fishing, Mount Hyjal herbs (skill estimated); enemy level and elite/rare mark
  recorded in game for Forever's own creatures.*

**Later:** AH price notices, mailbox helper, level-up planner, food and drink vendors, class trainers, reputation items,
`vend` replacing vendor_items.json, names in your language. **No:** exploration XP.

## 6. Approved 5 Dec, evening (research round)

Five research reports (feed, UX, charts, addon limits, roadmap) came back. Your call: "take all recommended courses of
action … so long as it all meets the end product". Where a report left a question open, the best-practice answer
below was taken. Blocks E–H run in parallel and each ends merged, tested and checked on real data.

**Scope rule (5 Dec):** the addon shows the core data for every item: price, sales and a recent chart, never blank.
Deep views stay in the web app only, with no link or copy in the addon: a year of daily history, every auction, and
the big tables.

**E. Shared price feed (GitHub Actions, read-only for clients)** ☑ merged and live 6 Dec 04:20. The first run built
the base. Hour 18 UTC matched your own checks: 6 of 6 snapshots had the same auction counts and price history. A
fresh install got the week in 4 s (8.6 MB). Added: each scheduled run switches its schedule on again, because GitHub
pauses schedules after 60 days without commits.
- E1 A workflow in this repo runs `9,29,49 * * * *` plus manual runs, with `concurrency: feed` (no cancel),
  `contents: write`, a 10-minute timeout and no PR triggers.
  - It uses the BLIZZARD_CLIENT_ID/SECRET repo secrets and masks the OAuth token (`::add-mask::`).
  - It sends If-Modified-Since, so a run with nothing new does nothing.
  - One collector DB per ruleset. Default us ruleset 1 (houses 110/113/116); adding a ruleset is one line.
- E2 It publishes to one prerelease with the fixed tag `feed`, so the updater's `releases/latest` never sees it.
  - Each hour: `ah-<region>-r<ruleset>-YYYYMMDDHH.tsv.xz`, the raw snapshot (~3 MB), kept **7 days**.
  - Daily: `base-<region>-r<ruleset>-YYYYMMDD.db.xz`: the same 7 days replayed into one file. Its only job is a
    faster download for new installs.
  - **GitHub never holds more than 7 days** (your rule, 5 Dec): no older history in any file. Keep 1 base.
  - State lives in the release, so no actions/cache is needed.
- E3 How a copy of the app uses the feed (your rule, 5 Dec):
  - **Install / first start:** download the past 7 days (the base plus any newer hours).
  - **After that, your own hourly checks fill the history.** Your app keeps it: hourly 14 days, daily 400.
  - **Gaps:** at hh:13, :33 and :53 the app lists the feed's hours (1 call). Any hour in the past 7 days your own data
    lacks (PC off, no key, a missed check) is filled from the feed.
    - Filling a hole in the past replays from the hole forward in order, so sales between hours stay right.
    - Hours the feed lacks but you have are kept.
  - **No key:** every hour comes from the feed (refresh skips Blizzard).
  - In-game scans stay local.
  - The feed is on by default, with a switch in Settings.
- E4 Two `ingest` fixes:
  - A stored `listings_ts`: diff only when the stored listings belong to the previous snapshot.
  - On a baseline, clear the `vanished:` lots.
  - Together these stop feed hours and your own polls inventing sales when they are mixed.
- E5 Retention:
  - The feed keeps 7 days, inside Blizzard's 30-day rule for what is published.
  - Your own app keeps hourly 14 days and daily 400 days. The year of history is part of the end product, and only the
    web app shows it.
- E6 New installs get the past 7 days from the feed:
  - The installer fetches them during install, and the first start fetches them if the installer couldn't (git
    checkouts, portable).
  - Packages keep a bundled copy only as the offline fallback.
  - `snapshot/` is no longer refreshed in git.
- E7 Credit "Auction data: Blizzard Entertainment" in the app footer and the README, plus a short privacy note.
- E8 Once it's on GitHub, test and validate it:
  - Runs land on schedule.
  - The hour files replay into a copy and match your own polls for the same hour.
  - A keyless install fills itself.
  - Old files are deleted on time.

**F. Filters on their tab, glance/hover/click everywhere** (addon and web app the same) ☑ merged 6 Dec 04:28 (with J);
K's views moved onto the shared kit afterwards
- F1 Each tab gets its own value: Min profit and Min return for Crafting, Deals and Plan, and Competition for
  Gathering, Farming and Enemies.
  - The defaults stay 1g, 15% and 50%.
  - Your current shared values are copied to every tab once.
- F2 Everything filters at once, in both directions.
  - The app sends every deal and craft with any profit (capped per section, those under your minimums last); the addon
    and the web filter.
  - Max crafts and Own materials work at once too (the app sends both material costs).
  - No "the app's next lists use it" text.
- F3 Spend moves to the Plan. Kills an hour moves to Gathering (Skinning) and is measured from your kills, with an
  override.
  - Competition stays a control on each tab (taken nodes can't be measured).
  - The Plan drops its separate Sort and shows plan order, with expected profit as the number.
- F4 Empty states:
  - At most ~8 words naming the filter, with a one-click fix button.
  - No "check back", "/reload", "Settings ->" or "later" text.
  - A harness lint enforces this, with an allowlist for install messages.
- F5 Web desktop tables become name / one number / one tag, like the addon and phones. The rest goes in the hover and
  drill-down.
  - The same names, sections and tag words as the addon (the web's "Sell to vendor / Buy from vendor"; Patterns first
    in Market; Setup → Settings).
  - Assumptions loses the fields that moved.
- F6 New prices reach the game by themselves.
  - The addon reloads when you're AFK and out of combat, behind a switch that is on by default.
  - The "prices are old" note has a one-click Update.
  - Party sync uses the same path.
  - Tracker steps tick themselves (posts from AH events, crafts from bag counts, vendoring from money).
- F7 Rule fixes:
  - No level numbers in titles.
  - One tag a row on Enemies.
  - Market shows its sorted-by number.
  - Opening the Plan respects the auto-scan switch.
  - Switches for XP calibration and node recording.
  - A web layout sweep.

- F8 Pagination (your ask, 5 Dec): every list that shows only part of its rows gets pages: ◀ 81–160 of 6,011 ▶.
  - The pager sits under the list. It goes back to page 1 when a filter, sort or search changes, and keeps the page
    across tab switches.
  - Addon lists: Enemies (80 a page), Market and its search (60), Farming's three lists (40).
  - Web lists: the Enemies and Market tables, and any other table the server cuts (`offset`/`limit` on the API, with
    the total).
  - Any export cap that hides rows from the addon is lifted where the size allows; otherwise the pager says how many
    the app has.
  - The overlap sweep covers the pager at every size.

- F9 One look per element (your ask, 5 Dec):
  - Back is the arrow button left of the title on every detail. The shared detail's "Back" text button (UI.lua:732)
    goes.
  - Buttons, switches, drop-downs, pagers, empty notes, headers and tags each come from one shared helper.
  - A harness check fails any page that builds its own variant.
  - The web app does the same.
- F10 Every drill-down follows the Enemies detail (your ask, 5 Dec: "a really good example for the readability and
  should be a standard for all of the item drilldowns"). Layout:
  - **Header:** arrow back, title, and the actions on the right.
  - **Portrait on the left:** an item's icon art, large, with its quality colour (a creature's 3D model; a profession
    or zone icon for crafts and routes).
  - **Beside it, short lines, one fact each,** with key numbers coloured and the rest grey:
    - what it is: quality, type, item level, binding, stack, vendor price;
    - the deal in one line;
    - the price at each house, what buyers paid, sold a day, sells within;
    - how sure the numbers are.
  - **Then sections as tidy lists:** name left, number right, more on hover. For example Vendors, Reagents, Where to
    sell, Steps, Listings.

  One shared detail helper serves Deals, Crafting, Plan, Market, the AH panel, Gathering, Farming and Enemies. The
  item view (G) uses the same header and portrait. The web app's drawers follow the same order.

**G. Charts and the item view: never empty** ☑ merged 6 Dec 04:12 (with J5 and the F10 item view)
- G1 Every item's recent chart ships in Data.lua. With the smaller scope it fits: about 20 MB and 33 MiB at full
  history, a fixed size, with no extra addon folders and no WoW restart.
  - Your faction's house gets full candles. The other two get close-price lines, which is what the window draws.
  - In game that means 7 days of hourly points, 14 ready-made 12h candles and 60 days of daily rows.
  - Prices are packed losslessly in the "E2" columnar varint format, with chart wrapper functions ≤2k constants.
- G2 Timeframes:

  | Timeframe | In game |
  |---|---|
  | 1h | 72 candles (3 d) |
  | 3h | 56 (7 d) |
  | 12h | 28 (14 d) |
  | 1d | 30 |
  | 3d | 20 (60 d) |
  | 1w | 8 |

  - They are built in Lua and in Python the same way (a parity test).
  - Open is the previous close.
  - Days are UTC; weeks start at the Tuesday reset.
  - Auto picks the finest timeframe with at least 12 candles where a third move or sell.
  - Your pick is remembered.
  - A timeframe with nothing in its window is greyed, with "last listed <when> at <price>" on hover.
  - The web app (`/api/chart`) has the same timeframes, scrolling back through 14 days of hours and 400 days of days.
- G3 Every item has a view. If it was never listed, the view says why and shows:
  - binding, vendor sell and buy price, craft cost;
  - drops (top creatures and chance), quest rewards and containers.
  An all-items index ships in Data.lua. The tooltip always shows a Gold Finder line.
- G4 Candles keep sales made in hours with no listing point. A sales index makes the web chart fast.
- G5 The item view resizes and goes fullscreen like the main window.

**H. Auction house and party fixes (from the client research)**
- H1 Post:
  - Round gear prices to whole silver.
  - Hide Blizzard's own post-warning popup when the warning is ours.
  - Build the item location when the button is painted, not in the click.
  - Use `needsConfirmation`.
- H2 Buy:
  - Refuse when the quoted total is above the expected cost; the average unit price check alone isn't enough.
  - Skip your own alts' listings (`containsAccountItem`).
  - Record purchases from `ITEM_PURCHASED` and `COMMODITY_PURCHASED`.
- H3 Party:
  - Send at most 10 messages, then 1 a second, and check results and lockdown.
  - Use `C_ChatInfo.SendChatMessage`.
  - Match the sender's exact name.
- H4 Guards:
  - The character key survives an empty realm name.
  - Warn on `SAVED_VARIABLES_TOO_LARGE`.

- ☑ H1–H4 merged 5 Dec (9f0ca1c).
- ☑ H5 (merged 6 Dec 03:50) Follow-ups the H builder proposed (best practice, so taken):
  - Hide Blizzard's post-error popup when the error is ours.
  - A Confirm post that times out says so.
  - An over-limit refusal searches again.
  - Half-received party quests are dropped after a minute.
  - Party surnames get the same empty-realm fallback.
  - The Sell row shows the whole-silver price Post will use (F's row text).
- In-game checks for the 1.12 notes:
  - `SupportsCopperValues` and the AUCTION_DURATION strings.
  - A copper-priced gear post through Blizzard's Sell tab.
  - The post warning: Blizzard's popup flashes and closes, then Confirm post.
  - `/console taintLog 1` and a Post: no "action failed".
  - A COMMODITY_PRICE_UPDATED logger and a multi-price buy.
  - QueryOwnedAuctions from a timer (is buyoutAmount per unit?).
  - In a party: InChatMessagingLockdown in the world and a dungeon; 12 SendAddonMessage results; loadDeprecationFallbacks.
  - The UnitFullName realm, GetRealmName and the CHAT_MSG_ADDON sender format.
  - COMMODITY_PURCHASED and ITEM_PURCHASED fire on buys.

**I. New users: keyless, nothing to set up** (roadmap research) ☑ merged 6 Dec 04:11 (I1–I8)
- I1 Snapshot hygiene:
  - Strip `update_check`, `update_result`, `flights`, `prof_caps` and `party_roster_tried` (other players' names)
    from any shipped copy.
  - A test makes every kv key the code writes be classed as market, cache or personal.
- I2 With no API import, the profile takes faction, level, class and race from the addon. Farming uses the real
  level from `xp_state`, not level 1. Keyless wording says the addon fills these.
- I3 Static data reaches keyless users:
  - The feed collector (it has the key) syncs every profession's recipes, quest rewards and items weekly. The base
    carries them, and clients merge them.
  - Facts learned in game (vendor prices, creature facts, loot) ship as a small static pack in each release.
- I4 Installer:
  - No prompts when WoW is found.
  - Battle.net's own install record is used to find WoW.
  - Background collection on by default for new installs (yours is already on).
- I5 Recipes:
  - Check every teach item, not just the first. Keep rare drops (<0.5%) and chest drops for recipe items: 188 more
    recipes get a source.
  - Label trainer, quest and auto-learned recipes, with exact skill, from cMaNGOS classic-db (GPL-3.0, credited like
    forever-db).
  - Flag the 131 recipes whose teach items aren't in the Forever client as "not on Forever".
  - The addon reads known recipes when the profession window opens, and trainer and vendor lists when they open.
- I6 Repeatable money quests (AV supplies, Argent Dawn, the fishing contest…) list under "Most gold".
- I7 The addon records creature loot as it already does for nodes. Your own data fills the 943 creatures with no
  loot over time.

- I8 First-start setup in the app (your ask, 5 Dec):
  - It asks only two things: ruleset (PvP first; Forever has no regions to pick) and faction (Horde or Alliance).
  - Then a short API key guide:
    1. develop.battle.net → API Access → Create Client.
    2. Any name. **Redirect URL and Service URL stay empty: not needed.**
    3. Copy the Client ID and Client Secret into the app.
    It says what the key gives (your own hourly prices), that it can be skipped (shared prices fill in), and that it
    stays on this PC.
  - Ruleset and faction are prefilled from the addon when it has seen the character. Settings keeps the same guide.
  - Shared prices cover PvP (all current users). Other rulesets are told plainly that they need their own key.

**L. Creature models always load** (your ask, 5 Dec) ☑ merged 6 Dec 03:50: 4,662 of 6,011 creatures have a
model ID; Forever's own creatures load through the game and are learned as you meet them
- L1 Every creature view shows its 3D model.
  - Load it by display ID (`SetDisplayInfo`, as Blizzard's own UI does), not by `SetCreature`, which only draws
    creatures the game has seen nearby.
  - Display IDs come from cMaNGOS classic-db (GPL-3.0, credited), checked against the Forever client's
    CreatureDisplayInfo, and ship prebuilt with the bestiary.
  - Forever's own creatures: the addon notes the display ID of any creature you target or mouse over, and the app
    adds it.
  - With no ID known: `SetCreature` after asking the game to load the creature, with retries.
- L2 A loading spinner (the game's own `LoadingSpinnerTemplate`) shows until the model has loaded. If none can load,
  the box says so in a few words: never an empty box.
- L3 ☑ done 6 Dec: a last resort for Forever's own creatures named like classic creatures that all share one model
  (665 ship; 146 in a Horde encyclopedia). Order: learned ID, then `SetCreature` with the query and retries, and only
  if nothing has drawn by the timeout, that classic model instead of the "No model" note. Its hover says "Model of
  the classic <name>". `tools/coverage.py` has a "no 3D model" line: 1,203 of 6,011 (1,158 Forever's own, 45 later
  creatures classic-db lacks), until the addon learns them in game.

**J. Bug batch**
- J1 One "prices are old" rule (2 h) for the tooltip, Mobs and Core.
- J2 "Shift-click: post to party" hints only when posting to party is on.
- J3 Farming's head lines sit above its filters (two toolbars). Swept at all sizes.
- J4 Profit per hour: upgraders keep "hour", new installs start on "gold".
- J5 The hour profile is centred, so "Priciest around 04 (-0.0%)" can't happen.
- J6 "Sign out all phones" is hidden while phone access is off.
- J7 Crates names wrap at word breaks on phones.
- J8 The addon's kill time uses the app's formula, with each creature's own walk.

**K. 1.13: your sales and session (C4), after F6 and H** ☑ merged 6 Dec 04:25 (into 1.12)
- K1 Session tracker:
  - One line in game: "Session +12g · 8g/h", with the split by source (loot, quests, vendor, AH sales, buys,
    training, flights) in its hover.
  - The last 30 sessions are kept, against the Plan's estimate.
  - A switch, on by default.
- K2 Undercut watch:
  - Every post is logged with its auction ID.
  - At the AH: one owned-auctions query per visit plus throttled searches. The row tag is "Undercut"; the hover
    gives how many are cheaper; the details say Keep or Repost, with a Cancel button (one per click).
  - Away from the AH: each hourly snapshot checks your auction IDs and raises a desktop/phone alert.
  - A switch, on by default.

- I9 `AGENTS.md` (your ask, 5 Dec) tells a user's AI agent how to install the app and the addon unattended, gives a
  setup checklist (with the API key guide and the rule never to take the secret in chat) and a knowledge base.
  `CLAUDE.md` points Claude Code at it, and a test keeps its routes, options and commands in step with the code.

**Releases:**
- ☑ **1.12.0 released 6 Dec 04:48** (418 tests; the service restarted into it at 04:49 and the addon followed).
  E8 checks:
  - The base and hour files are on the `feed` prerelease, and `releases/latest` is still the app.
  - Hour 18 UTC matched your own checks 6 of 6.
  - A fresh install from GitHub got 4 days in 10 s.
  - The base was seeded with your own last 4 days of market tables (1 Dec 19:04 to 5 Dec 18:04 UTC), so new installs
    have history from the first day. It holds no personal tables. The collector's daily rebuild carries it forward;
    this was checked locally at its next due time.
  - **GitHub's scheduler never fired the cron.** Between 18:29 and 20:55 UTC, 8 slots in a row were missed, while
    manual runs all worked (hours 18, 19 and 20 are on the feed).
    - Tried: the workflow is active on main, GitHub shows Actions operational, it was switched off for 65 s and on
      again, the file was touched and pushed, and it was run once by hand.
    - Many 2026 GitHub Community threads report the same, often with no fix.
  - ☑ **Fixed 6 Dec (your choice: chain on GitHub):** each run starts the next one. Its `next` job waits in the
    `feed-wait` environment (a 19-minute wait timer, no runner, no deployment), then `tools/feed_next.py` starts the
    next run, so a run starts about every 20 minutes and each hour is tried 2 or 3 times.
    - Checked: run 47572371114's wait ended at 21:58 UTC and started the next run; that run collected and is
      chaining on; hour 22 was published by the chain alone (22:18 UTC) and matched your own checks 6 of 6;
      no deployments. The session's hourly fallback was removed.
    - The `feed` concurrency group keeps it to one chain: an extra run (by hand, or GitHub's schedule if it ever
      fires) waits, and the newer waiting run replaces the older one.
    - Guard: a run less than 15 minutes old starts nothing (the wait timer missing stops the chain, never speeds it).
    - Stop it with the repository variable `FEED_CHAIN=off`, or by switching the workflow off; restart it with one
      manual run.
  - `tools/feed_kick.py` and its systemd timer (`tools/systemd/`) stay as a maintainer fallback; not installed, not
    needed while the chain runs.
  Planned as: **1.12 (one release, 6 Dec overnight; you approved all best-practice calls):** E validated on GitHub, F, G, H,
  H5, I, J, K and L, merged and tested; `tools/release.py` bumps, checks, builds and publishes. AGENTS.md rechecked
  against what shipped (Settings name, first-start setup, the feed).
  1. Bump the version.
  2. Restart the service so a full static sync runs.
  3. Build the packages and publish the release.
- ☑ **1.12.1 (follow-ups the E, F and I builders proposed; best practice, so taken 6 Dec):**
  - The XP list keeps the best 160 creatures and pages them by 40, in the app and the addon (your pagination ask).
  - A recipe you know is always Craft now; "Not on Forever" recipes you don't know are left out of suggestions.
  - A recipe item's required skill is the recipe's exact skill when nothing better says.
  - The sales anchor counts its last day back from the snapshot's time, so replays agree.
  - The web's Assumptions move to Settings → Advanced, as the addon's: **Auction house costs** (the cuts, the
    deposits, the auction length you post) and **Estimates** (price memory, the other faction's AH), with the addon's
    names in its order, each saved as soon as it changes.
  - The web Market's views in the addon's order: Patterns, Gainers, Losers, Fastest selling, Most listed, Watchlist.
  - The web Market's Patterns get the addon's pattern picker (All patterns (n), then each pattern with its count);
    the app filters and pages by it.
  - Comments and docstrings say Settings, not Setup.
- ☑ **1.12.2 (follow-ups, 6 Dec):**
  - The web's Patterns tab picks the pattern type with the Market's drop-down (the same helper, names, order, counts
    and default) instead of chips. With a pattern picked, each row shows that pattern's tag and profit and the list
    sorts by it, as the Market's does; All patterns is as before.
  - Crates and Craftsman's Writs leave out "Not on Forever" recipes you don't know, as Crafting does, in the app and
    the addon. On your data no crate or writ row changed.
  - So does the item index's crafting source (tooltips, the item view, the web's item drawer). On your data 42 of
    1,941 items lose it (e.g. the Stormcloth set, Thorium Greatsword); Data.lua is 1.5 KB smaller and loads as fast.
- In-game checks are listed in each release's notes.

## 7. Waiting for in-game data (from the 1.12 builders)
These build on what the addon only started recording in 1.12: merchant goods, loot and models. Each can be checked
on real data once your copy holds a few days of those records (`vendor_seen`, `loot_seen`, `trainer_services`).
- ☑ Craft costs use the vendor prices you saw in game, including your reputation discount, over the 1.12 tables.
  (1.12.3: your cheapest everyday price wins; the reagent's hover says "seen in game".)
- ☑ Money per kill recorded in game, next to forever-db's coin range.
  (1.12.3: the addon counts a corpse's copper; it replaces forever-db's in gold an hour from 10 kills.)
- ☑ Creatures forever-db has few recordings for: blend your own loot counts into their drop rates.
  (1.12.3: under 50 forever-db kills, yours are pooled in; the drop's hover says how many are yours.)
- ☑ Where an NPC stands (vendor, trainer, quest and auctioneer pins, trips, quest times): one of its own spots,
  never a blend of two (Nixxrax Fillamug was pinned where "Shaky" Phillipe stands). Order: where you talked to it
  (`npc_seen`, behind the merchant record switch), a spot the server's spawn table agrees with (`npc_homes`), the
  place listed most, the busiest, the map with most spots (`wowgold/places.py`).
- Decided (no build): classic look-alike models have no switch of their own. They are a last-resort picture inside
  the model box, which has no switch, and they record nothing.
- Decided 6 Dec: your saved kill rate (36 an hour) was reset, so kill speed is measured from your fights.

## 8. Consistency audit (6 Dec, your ask: "all data displayed must be consistent with where else it is displayed")
Seven read-only audits compared every number across the web app, the API, Data.lua and the addon on your real data
(frozen copy, 6 Dec 08:2x), and checked values against your own in-game records. Most numbers already agree. The
mismatches come from a few numbers worked out twice with different rules. Each fix gives a number one source, and a
test fails if two places disagree. Notes per area: `scratchpad/consistency/findings/<area>/` (session scratchpad).

**Decisions (recommendation first). Approved 6 Dec ("Build all as recommended"); being built, ☐ until merged:**
- ☑ D1 Profit: expected profit (what sells in 48 h) is the number everywhere, the minimums included; "if it all
  sells" on hover. Today the web Deals and Crafting show if-it-all-sells and the game and Plans show expected (18 of 35
  crafts differ, some flip sign; 9 cross deals over the minimums expect a loss).
- ☑ D2 Sell price: one rule under one label. Now: clear labels; then, after a backtest, floor the 24 h projection
  (Linen: tooltip 15c, buyers paid 31c, cheapest 25c) and share it with patterns and flips.
- ☑ D3 The in-game Plan is the app's Plan: task scaling ported; the AH Buy list and "Your plan: buy ≤ X" come from
  it (today web 3 tasks for 9g 87s expected, game 5 others for 8g 24s; one Blackwater trip shared in both).
- ☑ D4 Creature gold (your rule: estimate, then recorded kills correct it):
  - classic 1.12 drop rates (from cMaNGOS) blended with recorded kills, rate = (50 * c * classic + n) / (50 + kills);
    classic runs at 0.73x of Forever's recordings overall and 0.57x for elementals;
  - creatures that drop no coin get none (99.7% agreement);
  - reachable spawns and demand caps everywhere;
  - a basis tag: "estimate" or "N kills" (superseded 6 Dec, below).
  - ☑ (6 Dec, your rule: "if it is not a drop rate that is correct and verified in wow forever, it needs to be
    labelled as an assumption and that data for it doesnt exist yet") A drop rate is verified when WoW: Forever
    players saw it drop 5+ times on that creature, and then shows the recorded rate; anything else is an
    assumption whose hover says no WoW: Forever data exists yet and how the number was made. A creature is verified
    when 80% of its value a kill is; money from 10 recorded kills. Verified creatures rank first; assumptions stay
    out of the Plan. The words are the same in the app and the addon (tested on 224,591 real drops).
  - ☑ (6 Dec) The R+ estimate, chosen after testing on 396 recorded creatures (item rates within 2x: 71% -> 76%;
    pure "similar Forever creatures" tested worse at 62%): classic only says which items can drop, every rate is
    scaled to what Forever players see of that item; Forever's level-wide drops (crates, writs) pooled by level;
    creatures with no classic list take similar recorded Forever creatures. Greys kept down to 0.05%.
  - ☑ (6 Dec) The game's Gold list is the web's: same rows, order and gold an hour (160 of 160 on live data).
  - Proposal, not built: an addon kill counter, so kills that drop nothing count too (today only looted corpses
    count, so creatures that drop no coin can't be verified from your own kills).
  - Whirlwind Shredder: 26g 32s/h now, about 4g 73s/h blended.
  Built: the rate is fitted per item, not per creature type (the audit's best fit). For Elemental Air Forever drops
  it about 15% as often as the classic table says, so the Shredder's 84.8% becomes about 12.6% and it farms at
  3g 95s/h (it drops no coin). Your own loot isn't pooled for creatures that drop no coin: a kill with no drop
  opens no loot window, so those records only count successes. Proposal: an addon kill counter would fix that.
- ☐ D5 Kill time from enemy HP, armour and resistances against your gear and your recorded fights. The research is
  done and it is built after D4. Estimates are marked "~", with a switch "Kill time from enemy health and armour".
  In-game checks, 6 Dec:
  - out of combat the addon can read an enemy's max HP and MP and your own damage, speed, crit and hit;
  - Bloodsail Raider (level 41) has 2,473 HP in Forever against cMaNGOS's 1,902, exactly x1.3. So the classic table
    is the baseline times a Forever factor, set from the max HP the addon records (one factor, per type if they differ);
  - the hand check against your 77-105 damage at 1.90 speed gives about 90 s a kill (the tooltip says 97 s).
  Still unknown: whether the values are hidden mid-fight. The addon reads them before the pull and on the corpse.
- ☑ D6 Required skill: the game's trainer lists, then the Forever client, then classic only up to Forever's yellow.
  Today 13 recipes you know at 109 read 110-130, and 358 item views disagree with Crafting.
  Built: item views now agree with Crafting (0 of 8 disagree on live data), and known recipes above your skill
  went from 14 to 8. The other 7 (Bronze Warhammer, Heavy Bronze Mace...) correct themselves once you open the
  Blacksmithing trainer, which records its list. Proposal, not built: a recipe you know never needs more than
  your current skill.
- ☑ D7 Own materials: use what you own first, buy the rest. Batch size: the one with the best total.
- ☑ D8 Gathering:
  - the calibration counts minutes played, skips idle quests and runs per profession (today x0.31 makes the
    Alterac loop about 1g/h in the Plan against 3g 26s on the Gathering tab);
  - forever-db node chances fill items gathering.json misses (Arcane Crystal on Small Thorium);
  - empty visits are weighed by how likely a node was.
- ☑ D9 Quests:
  - a measured time counts from 3 runs and is never below the fights alone;
  - quest XP/h includes the quest's own kills;
  - objective counts come from the quest text;
  - no estimate for escort or dungeon quests;
  - the addon saves completed quests so the app hides them too.
- ☑ D10 Party: one party skinning rule everywhere; party crafts skip materials another task already buys; a recipe
  counts if any member knows it. (both halves merged 6 Dec.)
- ☑ D11 Character: the newest wins per field, so skills and level never go down. Today the hourly Blizzard check
  turns Mining 183 into 175 until /reload. XP and kill speed are kept per character.
- ☑ D12 Materials you add by hand in My Character stay until the addon sees that item in your bags.

**Bugs, fixed without a decision** (merged 6 Dec: Prices, Gathering, Character and status, and the quest lines of
D9; the rest come with their builders):
- Prices:
  - gear with random suffixes is looked up by its variant in game (249 of 251 Market rows showed another variant);
  - daily candles stop counting your own buys;
  - "buyers paid" only where someone bought;
  - the tooltip's Blackwater line respects "nobody bought";
  - the AH Sell view at Blackwater uses Blackwater's price and 15% cut (Thug Shirt: 96s posted against 2g 45s);
  - alerts keep their house;
  - the addon's live value is trimmed like the app's;
  - copper rounded the same everywhere.
- ☑ Deals and Plan (merged 6 Dec):
  - one argument gives cross tasks the real Blackwater trip;
  - scaled tasks are no longer one short;
  - return per day is recomputed;
  - "+-" is gone;
  - the cross minimum return is checked on the final row;
  - "(big deposits)" only where it's true;
  - raw step names gone.
- ☑ Crafting (merged 6 Dec):
  - Coming up isn't emptied by "Known recipes only";
  - Max crafts in game uses the same deposit risk as the app;
  - tooltip craft lines follow the Crafting tab's minimums;
  - in-game merchant prices count.
- Gathering:
  - the addon gets solo and party routes;
  - a party member who can't mine doesn't speed the loop;
  - the next unlock and its best zone are worked out once;
  - spot counts are the reachable ones;
  - the in-game Plan follows Competition;
  - trainers are sorted the same way.
- ☑ Creatures and XP (merged 6 Dec):
  - one valuation for the Gold list, the XP list, Enemies, tooltips and quests;
  - one skinning value;
  - opened container value, but only what your class can open;
  - rested XP and "level in" worked out right (your example: ~4h shown, about 6.5h true; kills to level 102 shown,
    184 true);
  - quest kills use the creature's own spawns (fixes 5c5e781's walk: still +16%);
  - one XP rounding;
  - HP and MP in the creature view (cMaNGOS, then what the addon reads in game).
- Character and status:
  - snapshots counted by hour;
  - gold in copper;
  - one price-age rule;
  - "measured" from 10 kills on the web too;
  - the quest record text says what the calibration uses;
  - one time format ("1h 60m" gone).

**Also fixed on 6 Dec, from your in-game reports:** the map line ends when its pin goes or when you get there; a
drop's details stay on their own through a loading screen (the Enemies list came back under them).
**Walkways in the walk grid (researched 6 Dec; you said build it; ☑ merged 6 Dec, all 44 zones).** Map lines in towns built on models loop
over the ridge, because the walkable ground has no buildings, tunnels, docks or bridges. The research says it can be
done from the same game files (wago.tools build 1.60.1.71309):
- **How:** read each tile's model placements (obj0) and the models' floors (WMO groups). Keep triangles the game
  collides with and that are gentle enough to walk. One level per square, chosen by flooding out from the zone's main
  ground. Levels the grid can't show become "walk" links (a 6-line change in Navigate.lua; drawn cyan, not as a
  lift). Prebuilt into the shipped grids like today, never downloaded while you play.
- **Results in the prototype:**
  - Booty Bay: tunnel (28.2, 73.0) to Nixxrax is 240 yd, all cyan (today it loops, then goes orange).
  - Road (29.2, 71.7) to Nixxrax: 368 yd through the tunnel (today 506 yd, swimming across the bay).
  - Ratchet: along the pier. Thousand Needles: over the rope bridge to the west needle.
  - Orgrimmar: all cyan, needs an in-game check.
- **Cost:**
  - The shipped grids grow 3-8%; the addon's Nav.lua 3-10%. Built: grids +12.5% (1836 KB), Nav.lua +14%, load 0.02 s.
  - The first full build downloads about 1-1.5 GB (about 14,500 requests, 2-2.5 h, cached afterwards). Built: about
    1.1 GB and 6,900 requests.
- **Built results:** gathering spots you can walk to 16,131 -> 16,718; creature spots 65,798 -> 69,877. Booty Bay,
  Ratchet and the Thousand Needles bridge as in the prototype.
- **Open:**
  - ☑ Cave edges (you approved, merged 6 Dec): an unreached cave floor gives way, not the ground. Ground lost
    78,959 -> 56,520 squares, zones over 1% 10 -> 5. ☑ Also merged (you approved): a cave the flood never reaches but
    hidden floors join to reached ground counts as reached, so real entrances stay open (Hinterlands 474 -> 492
    gathering spots; Searing Gorge, Desolace, Burning Steppes back too). Zones over 1% lost: 9.
  - ☑ Main ground (you approved, merged 6 Dec): the area most of a zone's spawns stand on, not the biggest area in
    its map box. Felwood 13 -> 442 of 462 gathering spots, Blasted Lands 13 -> 224 of 243, Teldrassil 0 -> 233 of
    233, Winterspring 0 -> 432 of 443. All gathering spots reachable: 16,131 before walkways -> 18,042; creature spots 60,187 -> 68,199.
- **Limits:**
  - Upper floors of buildings aren't drawn.
  - Roofs touching a hillside could become walkable.
  - Ironforge and Undercity (floors under the ground) wait for a phase 2.
  - Surface cities only go in after an in-game check.
  - Gathering spots next to walkways can change reachability (cave nodes gained, a few edge squares lost).
- **Tests:** parsers on hand-built bytes, the collision flags, the transform, synthetic tunnel, bridge and roof cases,
  a Lua route test, and real routes (Booty Bay, Ratchet, Thousand Needles).

**Build:** six builders by area: creatures and XP; prices; deals and Plan; crafting; gathering; character, quests
and travel. Then the kill-time model, then one release (1.13.0). Each builder adds the cross-surface test for its
numbers, gets the full suite green and does a real-data check, and I merge in order.

## 9. Item view: Used in, descriptions, Drops in (6 Dec, your ask)
Your words: "when i click on an item to drill down on more details, it should also show me a list of recipes it is
included in", "next to the item it should craft, it should also show the profession and the required level to
craft, plus where to get the recipe", "I also want descriptions on all of the items", "Items drill down view should
also contain a list of areas that it drops at". Your choices: everything on the recipe row, a plain fact line for
items with no game text, all three in game too.
- ☑ Used in: each recipe an item goes into, with the item it makes (click opens it), how many, the profession, the
  skill ("~" estimated) and where it's learned (nearest trainer, your faction's or neutral merchants, quest, or the
  drop with its Verified/Assumption label). Your professions first, "+N more" after 5. Web and game, one function.
- ☑ Descriptions: the game's own text (read in game from the tooltip; hidden lines inside dungeons are shown, never
  kept), then Blizzard's WoW: Forever text, then Classic Era text (labelled), then the client's flavor text, then a
  plain fact line built only from what the app knows. The app asks Blizzard again for items it fetched before it
  kept the text: 750 an hour, about a day in all.
- ☑ Drops in: zones and dungeons by the bestiary's rates and labels (same as Sources and Enemies), plus mining,
  herbalism, fishing, skinning and chests; level-wide and world drops as one row. Chests are sent once each.
- ☑ The recipe learn note "Drops from X (n%)" carries the Verified/Assumption label, and a world drop's note says
  "World drop, level N+" like Drops in.
- ☑ Each section has its switch (Settings -> Item view, web and game). The game's item view fits any number of
  sections at all six sizes.
- ☑ Bugs found on the way: random-suffix names in Used in; item clicks took about 10 s on real data (cache
  thrash; the app's cache now keeps 32 results, 8 ms a click); item sources didn't follow bestiary changes.
- Real data: Data.lua 12.95 -> 13.44 MB (Used in 263 KB, Drops in 217 KB), the game and the app agree on all 28
  sections of 14 items and all 27,137 fact lines.
- ☑ Drops in hovers name each chest, pool, node or creature to skin once a zone (same name and rate counted
  together; a different rate keeps its own line): repeats went from 1,032 chest and 13 fishing/skinning rows to
  7 rows, all with two real rates.
- ☑ (you approved, 6 Dec) Sources lists rare recipe drops (first 8: verified first, then likeliest) with Drops in's
  rates, labels and hover; a world drop shows one "World drop, level N+" row on the web and in game; one wording
  for rates in Sources, Drops in and the learn note (0.30%, 52.6%).
- ☑ (your ask, 6 Dec: "these features also need to show in the item view, not just the chart view") A row's
  details that show an item (any tab, the AH panel, a craft's made item) show its text, Used in and Drops in, built
  by the chart view's functions; web drill-downs the same (/api/item?part=own). A drop's details no longer say
  "Drag to turn the model".
- ☐ (you approved, 6 Dec) An addon kill counter: kills that drop nothing count too (built after D5).
- ☐ (you approved, 6 Dec) Trim the app's memory use, with every output identical.

## 10. Paused 6 Dec after 1.13.0 (one week): what's waiting
Released: 1.13.0 (everything in sections 8 and 9 marked ☑). Unreleased work sits on local branches, with resume
notes in `.claude/paused/` (not in git):
- **D5 kill time:** finished on `worktree-agent-a1e18b763c39dede3` (458d6f4, 581 tests), not reviewed yet. Review,
  real-data check, merge.
- **Kill counter** (you approved): about 70% written on the same branch (710e4bf, WIP, never run). Counts kills that
  were yours to loot under "Record what enemies drop"; your drop and money rates use kills, not looted corpses, once
  10 solo kills are counted. Also fixes a D5 bug (the last kill's corpse taken as the next fight's kill).
- **Memory trim** (you approved): WIP on `worktree-agent-aa063fc839cce9666` (6c09dfb). On a real-data copy: steady
  907-941 -> 580-600 MB, peak 978 -> 708 MB, all 118 outputs identical. Left: full suite, timings, keeping the house
  markets in the cache during item views (an item page can take ~5 s the first time after a restart).
- **Details follow-up:** a hint for every tab while a row's details are open (most tabs show none), and craft rows
  getting the made item's picture, Price chart and alt-click. Not started; a possible overlap on Farming quest-row
  details after a refresh needs checking first.
- Waiting for your decision: writing to foreverdroprate.com's owner for their data.

## Standing rules
- Python stdlib only; tests import `_isolate` first and never touch `data/`.
- Never ship or commit the API key or `config.json`.
- Node locations come from forever-db only (it matched the nodes you mined best, 5 Dec).
- PvP ruleset: no cross-faction alt trading suggestions (Alliance prices are shown for context only).
- Prebuilt data ships with the app; no "download later" flows.
- No behaviour changes that weren't asked for; propose them in §4 instead.
- New addon `.lua` files need a full WoW restart (not just /reload). Release notes say so.

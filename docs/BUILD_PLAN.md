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
  - (b) Committed to the (private) GitHub repo at the end of this build.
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
| 20 | UX review (separate document): walk every story through the app and addon, list where the next action isn't obvious, clutter, unclear labels, mixed contexts; a fix list ranked by impact. | R17 R19 | ◐ |
| 21 | UI review (separate document): audit every screen against a kit; list inconsistent buttons, colours, spacing, icons; map each action to one icon. | R17 | ☐ |
| 22 | UI kit: shared components for the web app (CSS + JS) and the addon (`UI.lua`): icon set per action (buy, sell, track, farm, chart, watch, share, refresh, settings…), buttons, badges, section headers, info popups, lists, chart frame, state panels. | R17 | ☐ |
| 23 | State catalogue: every view × every state (no data, loading, empty, error, stale, filtered, partial, first run, addon missing, AH open/closed), each with a designed look and wording. | R18 | ☐ |
| 24 | Rebuild the views on the kit: sections like the Gathering tab, helper text in popups, one context per view (item views show only that item), the specific icons. App first, then the addon. Screenshot checks. | R17 R18 R19 | ☐ |
| 25 | Re-review with the user stories; fix what's left; release. | R16–R19 | ☐ |

## 3. forever-db features (R13)

The tables already in the weekly download, and what they can power (☑ built, ☐ proposed in §4):
- ☑ **Quest XP and gold per hour** (`qrw` money/XP/items, `qwk` measured minutes per quest, `qg`/`qe` givers, `quest` levels).
  The best quests at your level, next to grinding in the XP view. *Built: Farming → Quests (app and addon; the addon
  hides quests you've done and pins the quest giver).*
- ☑ **Rare-spawn hunting** (`rare`, rank 4 npcs, their drops, spawn points, respawn). Rares worth checking, with value per kill. *Built: Encyclopedia → Rare / Rare elite, sorted by value.*
- ☑ **Vendor → auction house flips** (`vend`, `vendx` prices, limited stock, `vp`). Items a vendor sells for less than
  they sell for on the auction house (limited-supply recipes, reagents), with the path to the vendor. *Built: Deals → From
  vendor (everyday goods only: 3+ vendors stock them; herbs and recipes come a few at a time).*
- ☑ **Cheaper reagents from vendors** in crafting costs and shopping lists, with where to buy them.
- ☐ **Travel times** (`taxi`, `fcost`, `spf` flight paths, boats, portals). Farther quest stops get realistic
  travel time; "fly to X" steps.
- ☑ **Trainers** (☐ food and drink) (`spf` trainers/Food/Drink). The nearest trainer for your next profession rank,
  and the nearest food/water vendor on farming routes. *Built: Gathering → Coming up → Where to train (app and addon:
  "train now" once you're skilled enough for the next rank, click to pin the trainer).*
- ☑ **Dungeon creatures** (`ind`, `dng`). The encyclopedia says "inside Deadmines" and paths to the entrance.
- ☑ **World drops by level** (`world`). Which valuable BoE world drops your farming level can produce.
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

## Standing rules
- Python stdlib only; tests import `_isolate` first and never touch `data/`.
- Never ship or commit the API key or `config.json`.
- PvP ruleset: no cross-faction alt trading suggestions (Alliance prices are shown for context only).
- Prebuilt data ships with the app; no "download later" flows.
- No behaviour changes that weren't asked for; propose them in §4 instead.
- New addon `.lua` files need a full WoW restart (not just /reload). Release notes say so.

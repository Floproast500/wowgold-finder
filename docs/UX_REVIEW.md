# WoW Gold Finder: UX review (1.10.0, 5 Dec 2026)

Step 20 of the build plan (R17 UX half, R18 helper text and sections, R19 one context per view). It walks every story in
`USER_STORIES.md` through the app and the addon, then ranks what gets in the way. The UI review (icons, colours, kit) is a
separate document.

**How this was checked**
- **App:** a scratch copy on port 8660 with the bundled 2–5 Dec history, an imported level 35 Horde character on PvP, and
  **no API key**. Screenshots were taken at 1440 px wide and at phone width (390 px).
  - Without a key, most tabs refuse to show anything (see H7). To review the populated views, a client-side flag was
    flipped in the browser. That's read-only: no settings were saved and no POSTs were sent.
- **Addon:** read from the code (`addon/WoWGoldFinder/*.lua`), because WoW can't run here. Layout findings come from the
  `SetPoint` offsets and button widths, and are marked *"verify in game"*.
- **Not walked:** stories 8.1 and 10.2–10.4 (installers, release tools, tests) have no screen to review.

**Tags used on every fix**
- **[layout] [wording] [grouping]**: changes how things are arranged or named; no recommendation changes. These can go
  straight into step 24.
- **[bug]**: a display bug found along the way. Fixing it changes nothing the app recommends.
- **[OK?]**: changes behaviour or adds something. **Needs your OK** before it's built.

---

## Status after 1.12 (the addon)

Every addon story below now works, and each one has a step in `tests/addon_harness.lua` (the addon run in stubbed WoW,
Lua 5.1, part of the test suite). The app's half is in the next section.

| Story | Was | Now | Harness step |
|---|---|---|---|
| 1.1 Trades that really make money | ◐ | ✓ "Include unproven" on Plan, Deals and Crafting | "names (UX 1.1, 6.1, H6)…" |
| 1.3 My plan for the gold I have | ✓ (H9, M18, H10 open) | ✓ Rank by · Plan for · Include unproven; Sort is a Cycle; the status line holds only the live check (the rest is in the summary's hover); Plan / Left out / Gone with counts; Return on gold is the default (a ranking you picked stays); AH Buy rows say "app plan (return on gold)" or "your quest" | "default ranking…", "Plan / Left out / Gone…", "the AH panel stays on your view…" |
| 1.4 Alerts | ✓ (L7 open) | ✓ the alert editor is in the item view; the Alerts chip says "Set them from any item here or in the app" | "market tab" (editor in the item view), "names…" (L7) |
| 1.5 Price history at a glance | ✓ (M9 open) | ✓ the chart window is the item view; Market rows open it; More numbers has the indicators | "market tab", "price chart" |
| 4.2 Quests worth the most XP | ✓ (M8 open) | ✓ "XP quests"; a hint per Farming goal | "names…", "every hint has a hover…" |
| 4.3 What a creature is before I pull it | ◐ | ✓ the creature view hides the list's controls (Back first); the enemy tooltip has "For you = Easy/Fair/Hard" and "Moves seen" | "layout: …" (creature view), "enemies: encyclopedia, tooltip, moves, XP" |
| 5.2 Party loads without installing anything | ◐ | ✓ "Sync with app (reloads)"; step 2 of 2 counts down on the button and the line ("Reload now (step 2)"); said once in chat | "party sync: the button says it reloads…" |
| 5.3 Add or forget people by name | ◐ | ✓ People / Shared quests (n); right-click forgets (Shift+click still does); With you / Remembered / Waiting | "party: remembered, forget, add by name" |
| 5.4 Accept a quest the leader shares | ✓ | ✓ shared quests in their own section; click accepts, right-click dismisses | "party chat: 2-3 lines…" |
| 5.5 Readable summary without the addon | ◐ | ✓ 2–3 plain lines: the summary, then the steps (or a route's first stops); raid chat and raid messages in a raid | "party chat: 2-3 lines…" |
| 6.1 Every app feature in game | ◐ | ✓ names match the app: Plan, Enemies, Rank by, Include unproven, Patterns, XP quests | "names…" |
| 6.2 How old the data is | ✓ (L8 open) | ✓ "Prices are over an hour old: Reload prices loads the app's newest." | "Plan / Left out / Gone…" |
| 6.4 Stays out of my way | ✓ (M11, L6, L9, L12 open) | ✓ no overlaps or cut text at any size (below); every tab has a /wgf command and is in the help and the minimap tooltip; every hint has a hover; "Reload prices" away from the AH, "Scan" at it; fullscreen | "layout: …", "fullscreen…", "/wgf for every tab…", "every hint has a hover…", "Reload prices away from the AH…" |

**Addon findings:** H4 ✓, H6 ✓ (addon side), H9 ✓, H10 ✓ (labels, and the same default ranking), M7 ✓, M8 ✓ (addon
side), M9 ✓, M10 ✓ (the section switch is first on row 1, no caption, on every tab), M11 ✓, M12 ✓, M14 ✓, M16 ✓, M18 ✓,
L5 ✓ (addon: "At level", "Include unproven"), L6 ✓, L7 ✓, L8 ✓, L9 ✓, L12 ✓. Also fixed: party messages use RAID in a
raid, the app looks up a whole raid's roster (up to 39, not 4), and the Settings about line no longer runs off.

**Layout at any size, and fullscreen.** Pages are laid out by construction: rows of controls wrap (`ns.Toolbar`), the
lines under them chain one under the other and take a second line when they need it (`ns.Wrap`, `ns.Stack`), the list
starts under the last of them, and a list row's amount column is as wide as its text. The fullscreen button next to
Reload prices (and `/wgf full`) fills the screen and goes back to the window you had; it's remembered across reloads.
The harness's layout sweep checks every tab in every state (each option of every choice, cycle, toggle and switch, the
creature view, the party sync's step 2, no data from the app, the XP quests at a level with quests, the item view's
ranges, houses and alert editor, the AH panel's views) at 620×480, 800×600, 1000×700, 1400×1100 and fullscreen on
1920×1080 and 2560×1440. It fails on anything overlapping, anything outside its page or window, a one-line text cut
short, a wrapped text over its lines, and a label or an amount that doesn't fit. It also hovers everything and fails
on a tooltip wider or taller than a 1024×768 screen, including the quests' estimate, objective-area, hand-in and travel
lines.

**Glance, hover, click.** Every list row is one line: its name, the number its list is sorted by (Plan, Deals,
Crafting and Farming show the sorted-by number: profit, per hour, cost, sells in, return, return per day, per craft,
gold a kill, kills recorded, XP a kill, kills an hour) and at most one short coloured tag (never an amount). Its hover
has what the grey second line used to say, one fact a line, the tag explained and the click lines. A click opens the
row's details in place of the list: Back first, then its actions as buttons (Start as a quest, Post to party chat,
Price chart, Pin the nearest mailbox, Forget, Search for it), then every line it has. Shift-click still does the
quick action. Market items and creatures open their own view (the item view, the creature view). The AH panel works
the same way inside its frame. Hints are a few words with the rest in their hover; long lines on a page (Deals → From
vendor, Settings' status) moved to hovers; the tracker lost its grey "(click when done)", "(click to skip)" and "(drag
to move)" asides (their hovers say them). The harness's glance check runs with the sweep: no second line in a row,
title/number/tag within 60/16/18 characters, every row has a tooltip, a click opens the details (or the row's own
view) with a named button for what the click used to do, hints within 64 characters and other page texts within 140.

**A switch for every feature.** Settings → In game has the price chart key and a switch for each common feature
(tooltips, the auction house, quests and the map, chat, alerts, the minimap button, what's sent to the app); Advanced
has the rest (each item-tooltip line, the AH panel's Buy and Sell, quests finishing by themselves, TomTom, sounds, the
other chat messages, what the addon records). 47 switches, all on by default (today's behaviour), each with a short
label and a one-line hover; both lists scroll and take 1 to 3 columns by width. The harness walks every switch on its
page: on, the feature works; clicked off, it stops (no tooltip line, no panel, no message, no pin, nothing recorded);
clicked on, it's back. A switch without a check (or a check without a switch) fails the run. The layout sweep checks
what scrolls (the switch lists, a row's details) inside its own box too.

**What the sweep can't see (check in game):** text widths are estimates (7.5 px a character for normal text, 6.2 for
small); a row's title may end in "…" by design (its tooltip has it all); textures, the tracker, the
minimap button and the world map line aren't checked; `GetUnboundedStringWidth`, `SetResizeBounds` and an empty
text's height behave as in the stubs only if the client matches.

## Status after 1.12 (the app)

The app half of this review is built too (build plan §5 C1–C3 and D1, app side); the stories below are the app's.
Checked with tests (`tests/test_web.py`, `test_pipeline.py`, `test_phase2.py`) and with screenshots of a scratch copy
at 1440 and 390 px, with and without an API key.

**Every table: glance, hover, click.** A cell shows its value: one or two numbers and at most one tag a row. Grey second
lines, small notes, a second tag, the rest of a list and over-long text are in the cell's hover text. Clicking a row
opens its drill-down with all of it, the columns a phone hides, and the row's actions (Track in game, Show giver in
game, the creature's page, the item's chart). Market rows open the item. `test_web.py` checks this on Flips, Plan,
Crafting and Farming.

| Story | App now | Checked by |
|-------|---------|------------|
| 1.1 Trades that really make money | ✓ core columns; the rest in each row's drill-down (M1) | Flips in the glance test; screenshots of every Deals group |
| 1.3 My plan for the gold I have | ✓ plan order (H1); Who only for a party, Left out folded, quest record in the Expected profit ⓘ, no empty Shopping list (M4); "if it all sells" kept; Return on gold by default, as the AH panel (H10, app side) | `test_plan_lists_tasks_in_plan_order`; screenshots |
| 1.4 Alerts at my price | ✓ "5s", "1g 20s" typed like the game (L3); the bell lists your alerts, no "Mark all read" with nothing to mark (L13) | `test_money_typed_like_the_game`, `test_alerts_panel_…`; alert added, listed and removed on the scratch copy |
| 1.5 Price history at a glance | ✓ one Houses toggle (H2), chart near the top (M19), "1 item" (L2), task titles link the item (L4); no stale numbers after a house or date switch | `test_item_drawer_…`, `test_drawer_houses_switch_…`, `test_time_of_day_plural`; screenshots |
| 2.3 Next unlocks and where to train | ✓ Gathering lists gathering trainers, Crafting the rest, with Train now (M6) | `test_crafting_coming_up_and_train_now`, `test_coming_up_crafts_and_training` |
| 2.5 Creatures worth the most gold | ✓ drop chances, never NaN% (H5) | `test_drop_chances_…`; screenshot |
| 3.1 Crafts with profit I can sell | ✓ "Below your minimums" with the best one and a link to Assumptions; empty text by state (M13) | `test_crafting_empty_text_…`, `test_crafting_explains_rows_below_minimums`; screenshot |
| 3.3 Own materials valued fairly | ✓ one Save bar for My Character; instant actions say "saves at once" (M5); Save always reaches the app | `test_settings_form_always_reaches_save`; Save on the scratch copy |
| 3.4 Recipes I could learn next | ✓ Crafting → Coming up: crafts that turn profitable in your next 50 points (M17) | `test_coming_up_crafts_and_training`; screenshot |
| 4.1 Most XP an hour | ✓ addon wording, "To level" hidden when unknown, kill time from each creature's own spawns (M15) | `test_farming_xp_wording_…`, `test_phase2` kill time; screenshot (39–43 kills an hour, not all the same) |
| 4.2 Quests worth the most XP | ✓ "XP quests", Show giver in game, empty columns hidden (M8); quest gold and time from main | `test_farming_xp_wording_…`; screenshots |
| 5.3 Add or forget people by name | ✓ (unchanged) | Add and remove on the scratch copy |
| 7.1 Plan and prices from anywhere | ✓ data bar and one banner (H3), grouped tabs with More on a phone (M3), tables fit at 390 px, chart near the top; phones still can't open sensitive settings | screenshots at 390 px; a phone session simulated |
| 8.3 Useful numbers on day one | ✓ the bundled history shows before a key, under the banner (H7) | `test_bundled_data_shows_without_a_key`; a no-key copy |
| 8.4 Never stuck on an empty page | ✓ empty, filtered, loading and error states say why and offer the fix | `test_filter_that_hides_…`, `test_gathering_and_deals_show_…`, `test_empty_date_range_…` |
| 9.2 Catch up by itself | ✓ the banner says why prices aren't live (no key, downloads failing, catching up, collector off, Blizzard late); "Live again" once | `test_not_live_banner_is_worded_by_its_cause` (Live again only in that test: the scratch copy can't download) |
| 10.1 Health checks | ✓ key steps fold away once a key is saved (L10) | screenshot |

**App findings done:** H1, H2, H3, H5, H6 (app names), H7, H8, H10 (app side), M1, M2, M3, M4, M5, M6, M8, M13, M15
(app), M17, M19, L1, L2, L3, L4, L5 (app labels), L10, L11, L13.

---

## 1. Top 10 fixes

| # | Fix | Where | Tag |
|---|-----|-------|-----|
| 1 | **Show the plan in plan order.** The Plan table is sorted by Profit by default, so the "#" column reads 2, 9, 3, 4, 5, 6, 1, 10… and the order the plan chose is lost. Default to "#" (call it "Order"); clicking a column heading still sorts. | App Plan | [layout] |
| 2 | **One "Houses" control in the item view.** The drawer has three separate house pickers with three sets of labels: chart house (Horde AH / Alliance AH / Blackwater AH), Compare (Alliance / Blackwater) and Listings (Horde / Alliance / Blackwater). Replace them with one H / A / BW toggle row that drives the chart overlay and the listings. | App item drawer | [layout] |
| 3 | **Say "how fresh" once, and say the right thing.** Freshness appears in four places: the top-right age, the data bar, the amber banner, and the warning box. The banner always says "Add your Blizzard API key", even to people who already have one. Keep one short data bar (details in ⓘ) and one banner whose wording depends on the state. On a phone this frees about 550 px. | App header | [wording] [layout] |
| 4 | **Move helper paragraphs into ⓘ popups.** Every app tab opens with 2–4 lines of explanation; Plan has four more lines before any numbers, and Forever has three paragraphs. See §5 for the full list. | App, all tabs | [layout] |
| 5 | **Fix "NaN%" in Farming → Gold.** Every drop chance in "Best drops" shows `NaN%`: `dropsText()` reads `chance`, but `/api/farming` sends `rate`. It makes the whole tab look broken. | App Farming | [bug] |
| 6 | **Detail views show only the detail.** In the addon's Enemies tab, the list filters (Kind, Sort, Type, Has drops, Levels) stay on screen when you open a creature, and from the offsets they sit under its title and its Back / Farm it / Track buttons. Market's item view also keeps the list chips, search, Thin and pattern controls. Hide the list controls while a detail is open. | Addon Enemies, Market | [layout] *(verify in game)* |
| 7 | **One name per thing.** App "Plan" is the addon's "Quests" tab. App "Encyclopedia" is the addon's "Enemies", yet the app twice tells you to open "the addon's Encyclopedia tab", which doesn't exist. "Quests" also means Farming → Quests (XP quests) and the "Gold Finder quests" tracker. Rename Farming's mode to "XP quests", and pick one name each for Plan/Quests and Encyclopedia/Enemies. | App + addon | [wording] |
| 8 | **Tidy the addon's quest board header.** Four rows of controls (Pick by / Plan for + Show / Sort by) take 120 of about 400 px. "Pick by" and "Sort by" are hard to tell apart, and the app calls the first one "Rank by". The status line repeats the choices and gets cut off with "…". | Addon Quests | [layout] [wording] |
| 9 | **The bundled history should be usable before the key.** With no key, Plan, Crafting, Gathering, Flips, Trends, Market, Vendor, Cross-AH and Forever all say "Add your Blizzard API key in Setup first", although three days of history are loaded and the data bar shows them. Farming and Encyclopedia do work. Show the data under the not-live banner. | App, first run | **[OK?]** |
| 10 | **Fewer columns; push "likely gone" down.** Flips, Cross-AH and Trends overflow at 1440 px: "Priced from", where "sales ✓" lives, and "Opportunity" are cut off. In this copy, 18 of the top 20 Cross-AH rows are "likely gone". Keep the core columns and put the rest in the expand row [layout]. Sort likely-gone rows below the rest **[OK?]**. | App deal tabs | [layout] + **[OK?]** |

**Already working well (keep it):**
- The **Gathering tab** in both the app and the addon.
- The addon's **Deals** view switch and its **Settings** headings.
- The **AH panel**'s Buy / Sell / Deals.
- **Row tooltips** that end with "Click: …".
- **Trends**' "What do the patterns mean?" popup.
- The **"likely gone"** hover text.
- The **item drawer's "Where to sell"** table.

---

## 2. Story walkthrough

*Works?* is ✓ yes, ◐ partly, ✗ no, n/a not applicable. **H/M/L** numbers refer to the ranked findings in §3.

### 1. Solo gold-maker (flipper)

**1.1 Trades that really make money**: App ◐ · Addon ◐
- **Path:** App → Flips (Cross-AH, Vendor and Crafting work the same way). Addon → `/wgf` → Deals → Flips.
- **What works:**
  - Proven rows only by default, plus a "Show unproven" button.
  - Every row has buy N, buy up to, relist at, and profit after the cut.
  - Deposit loss is in its own column.
- **Gap:** "Expected" vs "if it all sells" isn't shown anywhere. It's still the §4 proposal, waiting for your OK.
- **Clutter:** 13 columns at 1440 px. The "sales ✓" proof is in the last column, which is off-screen (M1). "Return" and "Return / day" sit side by side with nothing to say which to trust (L5).
- **Labels:** the same proven switch is called "Show unproven" (Flips), "Include unproven" (Plan), "Prices: + unproven" (addon Crafting, Deals) and "Show: + unproven" (addon Quests). In the app it's one switch shared by every tab, but nothing says so (L5).

**1.2 Is the cheap listing still there?**: App ✓ · Addon ✓
- **Path:** the "likely gone" tag on rows, with a hover that explains it. At the AH, the addon's Refresh / Scan now checks live and drops gone deals.
- **Friction:** likely-gone rows aren't ranked lower, so in a stale copy they fill the top of Cross-AH (M2).

**1.3 My plan for the gold I have**: App ◐ · Addon ✓
- **App path:** Plan → Rank by → table → click a row for its steps.
  - **Next action unclear:** the table is sorted by Profit, not by plan order (H1).
  - Above the numbers there are four lines of explanation, plus "x of y backed by real sales" and the quest record (H8).
  - "Also considered" is a run-on paragraph at the bottom.
  - "Who" shows your own name on every row in solo mode (M4).
  - The one-click "turn it into a quest" is addon-only, which is fine, but the app never says "accept these in game".
- **Addon path:** `/wgf` → Quests → click a task → tracker; buying ticks off from bags.
  - Header crowding (H9).
  - Picked, "not picked" and "gone" rows are in one list, told apart only by grey text (M18).
- **Two plans can disagree:** the AH panel's "Buy" list is the app's plan in **Return on gold** mode (`addon.py` → `run_plan(p, "gold")`). The quest board defaults to **Profit per hour**. So the AH panel can tell you to buy things for tasks the board didn't pick (H10).

**1.4 Tell me when something drops to my price**: App ✓ · Addon ✓
- **App path:** item → drawer → "Alert me" → kind + value → Add alert. Alerts that went off appear under the bell.
- **Addon path:** Market → item → Alert → editor → Save alert, or Market → Alerts → My alerts / Went off.
- **Friction:**
  - The app's alert value is typed in gold only, so a 5s item needs "0.05". The addon accepts "1g 20s" (L3).
  - The bell lists only alerts that went off, not the ones you've set (L13).
  - The chart window's "Alert" button jumps to the Market tab, leaving the chart (M9).
  - The addon's Alerts chip tip says "set them in the app's Market tab", but the app sets them in the item panel (L7).

**1.5 Price history at a glance**: App ✓ · Addon ✓
- **Path:** App: click any item name → drawer. Addon: Alt+click any item → chart window.
- **Friction:**
  - Three house controls in the drawer (H2).
  - Nine stat tiles and the verdict push the chart below the fold. On a phone the chart starts about 900 px down (M19).
  - Plan task titles aren't item links (only the shopping list is), so from the Plan the chart is two clicks away (L4).
  - The time-of-day caption says "Based on 1 items" (L2).

**1.6 Where to sell**: App ✓ · Addon ✓
- **What works:** the "Where to sell" verdict, with a table of H/BW prices and expected net, and the other faction for comparison.
- **Minor:** the other-faction sentence under the table is helper text, so it can go into ⓘ.

### 2. Gatherer / farmer

**2.1 Best zone for my skill**: App ✓ · Addon ✓
- **Path:** App Gathering → "Best routes for gold" (last known skill). Addon Gathering → Routes (live skill).
- **Label bug:** spawn counts print raw floats, e.g. "Mithril Deposit 1.2000000000000002" (L1).

**2.2 Led node to node**: App n/a · Addon ✓
- **Addon path:** Gathering → click a zone → quest, pin and line.
- **App:** shows a route sketch and coordinates only, which fits the story.

**2.3 Next unlocks and where to train**: App ◐ · Addon ✓
- **App:** "Coming up" + "Where to train" list trainers but never say **train now**. The rank rules sit in a sentence underneath (M6).
- **Both:** "Where to train" includes First Aid, Cooking and Blacksmithing trainers inside the *Gathering* view (mixed context, M6).

**2.4 Skinning and fishing aren't second-class**: App ✓ · Addon ✓
- **App:** the cards appear only when you have the profession.
- **Addon:** has its own Skinning and Fishing views.

**2.5 Creatures worth the most gold**: App ◐ · Addon ✓
- **App path:** Farming → Gold / hour.
  - "Best drops" shows `NaN%` on every row (H5).
  - "Track in game" works.
  - The intro paragraph is three lines (H8).
- **Addon path:** Farming → Goal: Gold → click → farm quest.

### 3. Crafter

**3.1 Crafts with profit I can sell**: App ✓ · Addon ✓
- **Ranking:** by total profit with sales caps; cooldown tags.
- **When nothing fits:**
  - The meta line says "6 more crafts are profitable but below your minimums … lower them under My Character → Advanced". That's another tab, with no link (M13).
  - The empty state says "Check back after the next snapshot", even when nothing is collecting (M13).

**3.2 Reagents priced the cheapest way**: App ✓ · Addon ✓
- **App:** the expand row tags each reagent AH / Vendor / Craft / yours (N).
- **Addon:** the tooltip shows the source in brackets.

**3.3 Own materials valued fairly**: App ✓ · Addon ✓
- **Display:** a "Selling these materials raw would net…" line in the expand row (app) and the tooltip (addon).
- **App friction:** materials are edited in My Character, and saving them needs the Save button at the very bottom, after Advanced (M5).

**3.4 Recipes I could learn next**: App ✗ · Addon ✓
- **Addon:** Crafting → Show: Coming up.
- **App:** no equivalent (M17, **[OK?]**: it's a new view in the app).

### 4. Leveller

**4.1 Most XP an hour**: App ◐ · Addon ✓
- **App path:** Farming → XP / hour.
- **In this copy:**
  - Every row shows the same 39 kills/h, 91.3 s and 9,538 XP/h.
  - "To level" is "—" on every row.
  - The meta line says "XP and rested come from the addon (log in with it once)", while Setup says the addon was heard from 7 h ago. The two states contradict each other (M15).
- **Addon:** Farming → Goal: Experience → level-in time, rested.

**4.2 Quests worth the most XP**: App ✓ · Addon ✓
- **App path:** Farming → Quests.
  - Two columns ("Took players", "XP / hour") are empty on every row.
  - The button says "Track in game", but what it does is lead you to the quest giver (M8).
- **Addon path:** Farming → Goal: Quests → click pins the giver.
  - The bottom hint still says "Click to start farming it as a quest" (M8).
  - "Quests" is also the name of the first tab (H6).

**4.3 What a creature is before I pull it**: App ✓ · Addon ◐
- **App:** Encyclopedia shows rank, ease, moves and level.
- **Addon Enemies tab:** ✓, but the creature view keeps the list filters on screen (H4).
- **Addon enemy tooltip:** drops, gold/h and XP, but **no ease ("how hard") and no moves**, although the story and the README promise both (M12, **[OK?]**).

**4.4 Plan ahead for another level**: App ✓ · Addon ✓
- **Labels:** "At level" (app, addon Farming) vs "As level" (addon Enemies) for the same thing (L5).

### 5. Party leader and members

**5.1 Plans that use everyone's professions**: App ✓ · Addon ✓
- **Path:** "Plan for: My party" on App Plan and Gathering, and on addon Quests, Gathering and Party.
- **Gap:** no party switch on Crafting or Farming, which is fine.

**5.2 Party loads without installing anything**: App ✓ · Addon ◐
- **App:** My Character → Party shows "read 4 h ago".
- **Addon path:** Party → **Sync with app** (it reloads) → wait about 30 s → `/reload` again.
  - Two reloads, and the button name doesn't say it reloads.
  - "Party plans are on/off" repeats the Plan-for switch right above it (L-list in §5).

**5.3 Add or forget people by name**: App ✓ · Addon ◐
- **App:** Name + Surname → Add; ✕ to remove.
  - These save at once, while the rest of the page needs Save (M5).
- **Addon:** Add by name works.
  - **Forget is Shift+click only**, mentioned in the bottom hint and the row tooltip (M7).

**5.4 Accept a quest the leader shares**: App n/a · Addon ✓
- **Path:** a chat message, then a "Shared by X" row in the Party tab → click to accept.
- **Friction:** the shared quest sits in the same list as the people (mixed context, M7).

**5.5 Readable summary for members without the addon**: ◐
- **What they get:** party chat shows one line, "[Gold Finder] title - zone (~profit)". It says what, not how: no items, prices or stops (M16, **[OK?]**).

### 6. Addon-only player

**6.1 Every app feature in game**: ◐ (mostly)

| App | Addon |
|-----|-------|
| Trends | Market → Signals, plus the time-of-day hover |
| Flips / Vendor / Cross-AH / Forever | Deals |
| Plan's shopping list | AH panel → Buy |

- **What's left is naming:** the same things carry different names in the app and the addon (H6).
- **The reverse gap:** the app lacks Crafting "Coming up" and "train now" (M6, M17).

**6.2 How old the data is**: ✓
- **Header:** "prices 2 Dec – 5 Dec, not live, newest 2 h old". The hover gives the source and per-house counts.
- **The `/reload` advice:** only in the hover once the app sends a date range.
- **Overclaiming:** the quest board says "Newer prices are ready: click Refresh" whenever the data is over 1.1 h old, which isn't necessarily true (L8).

**6.3 Change the app's settings in game**: ✓
- **Path:** Settings → General / Advanced, with headings that say what's sent at the next `/reload`. A good model.

**6.4 Stays out of my way**: ✓
- **What works:** minimap button, `/wgf`, size remembered, Escape closes.
- **Outdated text:**
  - The minimap tooltip says "quests, gathering and party", but there are 9 tabs.
  - `/wgf help` lists no command for Crafting, Deals, Farming or Market.
  - L6 covers both.
- **At the minimum size (620 × 480), controls overlap** in Gathering, Enemies, Market and Farming (M11, verify in game).

### 7. Phone user

**7.1 Plan and prices from anywhere**: ◐
- **What works:** all tabs load.
- **But:**
  - The header, the 13-tab scroller (4½ tabs visible; My Character and Setup are off-screen), the data bar, the date-range buttons and the amber banner fill the **first 550 px**.
  - Tables need sideways scrolling: on Plan, the Profit column isn't visible without it.
  - In the item drawer, the chart is about 900 px down (H3, M1, M3, M19).

**7.2 Settings safe from phones**: ✓ (from the code)
- **How:** `body.remote` hides the key, background, addon, phone and restart cards; the server blocks the same actions. "Sign out all phones" is on the PC. Not exercised live.

### 8. First-time installer

**8.1 One double-click install**: n/a (not a screen).

**8.2 Clear API key steps**: ✓
- **What works:** Setup → numbered steps → Save & test.
- **After saving:** the long instructions stay at the top of Setup for good (L10).

**8.3 Useful numbers on day one**: ◐
- **What works:** the bundled history loads, and the data bar shows "2 Dec 05:04 → 5 Dec 12:04".
- **But:** without a key, nine tabs refuse to show it (H7, **[OK?]**). With a key, it works.

**8.4 Never stuck on an empty page**: ◐
- **What works:** most empty states say why.
- **Some point the wrong way:**
  - "Add your Blizzard API key in **Setup** first." has no button or link.
  - Crafting says "Check back after the next snapshot" while nothing is collecting.
  - The Plan's empty "Shopping list" card still shows its heading.
  - (M4, M13)

### 9. Someone with an old download

**9.1 Know the bundled data is old**: ✓
- **What works:** the data bar plus the amber "Not live" banner.

**9.2 Catch up by itself**: ◐
- **What works:** with a key, collection starts and the banner goes away.
- **But:**
  - Nothing says "live again".
  - While it's stale, the banner tells people **with** a key to "Add your Blizzard API key in Setup" (H3).

### 10. Maintainer

**10.1 Health checks**: ✓
- **Where:** Setup → Data (houses, snapshots, age, auto refresh, token), the background card, and the warnings box.
- **Clutter:** "How it works" is a reference card in Setup (L10).

**10.2–10.4 Releases, quality checks, personal data out of releases**: n/a (tools and tests, not screens).

---

## 3. Ranked findings

Impact: **H** blocks or misleads on a main story, **M** slows a story or confuses, **L** polish.

### High

| # | View | What's wrong | Stories | Fix | Tag |
|---|------|--------------|---------|-----|-----|
| H1 | App Plan | The table is sorted by Profit by default, so the "#" plan order reads 2, 9, 3, 4… and "Rank by" seems to do nothing. You can't tell what to do first. | 1.3 | Default to plan order. Rename "#" to "Order". Keep header-click sorting. | [layout] |
| H2 | App item drawer | Three house pickers with three label sets: chart house, Compare checkboxes, Listings. R5/R7 asked for one H / A / BW toggle. | 1.5, 1.6 | One "Houses" toggle row at the top of the chart section. The first one selected is the candles and stats house; the others are overlays. Listings show tabs for the selected houses. | [layout] |
| H3 | App header (every tab) | Freshness is shown four times. The banner's last sentence is fixed text ("Add your Blizzard API key in Setup and turn on background collection"), shown even when a key is saved. On a phone, the chrome takes the whole first screen. | 6.2, 7.1, 9.1, 9.2 | Data bar: "Data 2 Dec 05:04 → 5 Dec 12:04 · newest 2 h ago ⓘ" (source and per-house counts in ⓘ). Drop the top-right duplicate. One banner, worded by state: no key / key but collector off / Blizzard late. Drop the duplicate warning. On phones, Date range goes into a popover. | [wording] [layout] |
| H4 | Addon Enemies (creature view), Market (item view) | The list filters stay visible and clickable while one creature or item is open. In Enemies, the detail frame starts at y −28 while the Kind row is at −30 and Sort at −54. Back / Farm it / Track (TOPRIGHT, −28) land on top of "Has drops" (TOPRIGHT −2, −30) and the Type button. | 4.3, 1.5 | Hide the list controls while a detail is open. The detail header is "← Back · name" plus its own actions. | [layout] *(verify in game)* |
| H5 | App Farming → Gold | `NaN%` on every drop: `dropsText()` reads `x.chance`; `/api/farming` rows have `rate`. The Encyclopedia uses `chance` and is fine. | 2.5 | Read `rate` for farming rows (or send `chance`). | [bug] |
| H6 | App + addon naming | Plan ≙ Quests; Encyclopedia ≙ Enemies; Flips/Vendor/Cross-AH/Forever ≙ Deals; "Quests" = gold tasks *and* Farming's XP quests *and* the tracker. App text (`index.html` line 118, `app.js` line 903) says "the addon's Encyclopedia tab". | 4.2, 4.3, 6.1 | Farming mode → "XP quests" (both). Pick one name each for Plan/Quests and Encyclopedia/Enemies, and fix the two app sentences. | [wording] |
| H7 | App, no API key | Nine tabs show "Add your Blizzard API key in Setup first" (`noData()` checks the key before the data), although 82 snapshots are loaded. Farming and Encyclopedia work, so tabs behave inconsistently. | 8.3, 9.1 | Show the bundled data under the not-live banner. Keep "Add your key" in the banner. | **[OK?]** |
| H8 | App, all tabs | Intro paragraphs and meta lines before the data (Plan: 6 lines; Farming: 3; Encyclopedia: 3; Forever: 3 paragraphs; Vendor buy: 3). | all (R18) | Move them to ⓘ popups (§5). Keep at most one short context line. | [layout] |
| H9 | Addon Quests | Four rows of controls; "Pick by" vs "Sort by"; the status line repeats the choices ("Picked for… Planning for… Proven tasks only… Gold in your bags") and is cut off with no hover. | 1.3, 6.1 | Rename "Pick by" to "Rank by" (as in the app). One row: Rank by · Plan for · [+ unproven]. Sort becomes a one-button Cycle at the right of the summary. Status line = live-check status only; the rest goes into the summary hover. | [layout] [wording] |
| H10 | Addon AH panel vs quest board | The Buy list is the app's plan in Return-on-gold mode; the board defaults to Profit per hour. It can list buys for tasks the board didn't pick. | 1.3 | Label plan rows "app plan (return on gold)" and accepted-quest rows "your quest" [wording]. Use the same default mode in both **[OK?]**. | [wording] + **[OK?]** |

### Medium

| # | View | What's wrong | Stories | Fix | Tag |
|---|------|--------------|---------|-----|-----|
| M1 | App Flips, Cross-AH, Trends, Crafting | 12–13 columns overflow at 1440 px. "Priced from" (sales ✓) and "Opportunity" are cut off. | 1.1, 7.1 | Core columns only (Item, Buy, Buy up to, Relist/Sell at with a sales ✓ badge, Profit, Time to sell). Return, Return/day, Deposit risk, Avg sold, Sold/day and Priced from go to the expand row. | [layout] |
| M2 | App Flips, Cross-AH, Vendor, Disenchant | "Likely gone" rows aren't ranked lower (18 of the top 20 in Cross-AH here). | 1.2 | Sort them after the rest, or add a "Hide likely gone" toggle. | **[OK?]** |
| M3 | App navigation | 13 flat tabs. Four are deal types that the addon groups as Deals. On a phone, 4½ are visible. | 6.1, 7.1 | Group the tabs (§4.1): Deals with a section switch; group separators; a "More" menu on phones. | [grouping] |
| M4 | App Plan | "Who" column in solo mode; "Also considered" is a paragraph; the quest record is an extra line; the Shopping list card shows when empty. | 1.3, 8.4 | Who only in party mode. "Left out" becomes a collapsed card. Quest record goes into ⓘ on the Expected-profit tile. Hide empty cards. | [layout] |
| M5 | App My Character | Mixed saving: Import and Party Add/✕ save at once, while professions, gold, materials and Advanced need a Save button at the bottom of a long page. | 3.3, 5.3 | A sticky "Unsaved changes · Save" bar, or a Save button per card. Mark the instant actions "saved". | [layout] |
| M6 | Gathering (app + addon) | "Where to train" lists non-gathering trainers (First Aid, Cooking, Blacksmithing). The app has no "train now". | 2.3 | Only gathering professions here; crafting trainers go on Crafting [grouping]. "Train now" in the app **[OK?]**. | [grouping] + **[OK?]** |
| M7 | Addon Party | One list holds members, remembered people, pending adds, not-found and shared quests. Forget is a hidden Shift+click. | 5.3, 5.4 | A section switch: "People / Shared quests (n)" [grouping]. Forget by right-click, like abandoning a quest and removing an alert **[OK?]**. | [grouping] + **[OK?]** |
| M8 | Farming → Quests (app + addon) | The addon hint says "Click to start farming it as a quest" in the Quests mode; app quest rows say "Track in game"; two app columns are empty on every row. | 4.2 | A hint per mode ("Click: pin who gives it"); app button "Show giver in game"; hide all-empty columns. | [wording] [layout] |
| M9 | Addon Market item view vs chart window | Two item views with overlapping numbers. The chart's Alert jumps to the Market tab. | 1.4, 1.5 | Open the alert editor inside the chart window [layout]. Make the chart window *the* item view (Market rows open it) **[OK?]**. | [layout] + **[OK?]** |
| M10 | Addon, all tabs | The section switch moves around: Gathering top-right at −54, Deals top-left "Show:", Farming "Goal:" top-right, Crafting "Show:" on row 3, Settings top-right, Market chips top-left. | R18 | Put the section switch in the same place on every tab: first row, left, no caption (§4.2). | [layout] |
| M11 | Addon at 620 × 480 | From the offsets: Gathering's view switch overlaps "Plan for" by ~65 px; Enemies' Type button overlaps Kind and Levels overlaps Sort; Market chips (7 × 88 px) run ~22 px past the page and "Thin items" covers the search box; Farming's Show + Sort row is ~20 px too wide. | 6.4 | Below ~700 px, wrap to a second row or use a Cycle button. | [layout] *(verify in game)* |
| M12 | Addon enemy tooltip | No ease and no moves (story 4.3, README "the moves it has been seen using"). | 4.3 | Add an "Easy / Fair / Hard" line and "Moves seen: …". | **[OK?]** |
| M13 | App Crafting | The fix ("lower your minimums") lives on another tab with no link. The empty state says "check back after the next snapshot" even when not live. | 3.1, 8.4 | A "Below your minimums" card with the best one and a link to My Character → Advanced. State-aware empty text. | [layout] [wording] |
| M14 | Addon AH panel | The panel switches to Deals after every search, even from the Buy list, so you lose your place. | 1.3 | Stay on the chosen view; show "Deals (3)" on the button. | **[OK?]** |
| M15 | App Farming → XP | The "XP and rested come from the addon (log in with it once)" message shows even when the addon has synced. "To level" is all "—". In this copy every row is identical (91.3 s, 9,538 XP/h). | 4.1 | Wording: "The addon hasn't sent your XP yet (needs 1.10 and a /reload)". Hide "To level" when unknown [wording]. Check the identical kill time **[OK?]** (model). | [wording] + **[OK?]** |
| M16 | Addon party chat | The one-line summary has no steps for members without the addon. | 5.5 | Post 2–3 lines: buy X at ≤ Y at Z / go to zone, stops. | **[OK?]** |
| M17 | App Crafting | No "Coming up" (next 50 points), which the addon has. | 3.4 | Add the addon's "Craft now / Coming up" switch to the app. | **[OK?]** |
| M18 | Addon Quests list | Picked, "not picked" and "gone" rows are in one list, told apart by grey text only. | 1.3 | Small section headers in the list ("Left out", "Gone since the app's data"), or a 3-way view switch. | [grouping] |
| M19 | App item drawer order | Nine stat tiles come before the chart; on a phone the chart is ~900 px down. | 1.5, 7.1 | Order: price → Where to sell → Chart → Listings → More numbers (stats, patterns, time of day) → Alerts. | [layout] |

### Low

| # | View | What's wrong | Fix | Tag |
|---|------|--------------|-----|-----|
| L1 | App Gathering | Spawn counts print as floats ("1.2000000000000002"). | Round to one decimal. | [bug] |
| L2 | App drawer | "Based on 1 items". | Make the plural agree. | [wording] |
| L3 | App drawer alerts | Value typed in gold only (0.05 for 5s). | Accept "5s", "1g 20s" like the addon; the placeholder shows the current price. | [wording] |
| L4 | App Plan | Task titles aren't item links. | Make the item name in the title clickable. | [layout] |
| L5 | Labels (both) | "Return" vs "Return / day"; "Deposit risk"; "Vol: sold / listed"; "Disench."; "Blackw."; "Mine / Other"; "At level" vs "As level"; the proven switch has four names. | One wording each; abbreviations spelled out. | [wording] |
| L6 | Addon minimap tooltip, `/wgf help` | They mention 3 of 9 tabs; there's no slash command for Crafting, Deals, Farming or Market. | Update the text; list every tab. | [wording] |
| L7 | Addon Market → Alerts chip | The tip says "set them in the app's Market tab". | "Set them from any item here or in the app". | [wording] |
| L8 | Addon Quests status | "Newer prices are ready: click Refresh" when data is over 1.1 h old. | "Prices are over an hour old: Refresh loads the app's newest". | [wording] |
| L9 | Addon hints | One line, cut with "…" in narrow windows; only Gathering's has a hover. | Every `ns.Hint` gets a hover with the full text. | [layout] |
| L10 | App Setup | Key instructions stay after a key is saved; "How it works" reference card. | Collapse the steps once a key is saved; reference goes into a Help ⓘ. | [layout] |
| L11 | App first open | Lands on Crafting, not Plan, when no tab is stored. | Land on Plan. | [layout] |
| L12 | Addon "Refresh" (away from the AH) | It reloads the whole interface, but the label doesn't say so. | Label "Reload prices" away from the AH, "Scan" at it. | [wording] |
| L13 | App bell panel | Shows only alerts that went off; "Mark all read" shows with nothing to mark. | Also list "Your alerts" (the addon has My alerts / Went off). Hide the button when there's nothing to mark. | [layout] |

---

## 4. Sections per view

### The pattern to copy (the Gathering tab)

**App (`#tab-gathering`):**
1. Title and one-line purpose.
2. A context line (who, where).
3. One row of switches that change the whole view (Plan for).
4. **Cards, one per question**: "Best routes for gold", "Level up fastest", "Coming up / Where to train", "Skinning", "Fishing". Each card has an h3, one table or list, and the next action in the row (click to expand).
5. Assumptions at the bottom.

**Addon (`Gathering.lua`):**
1. Three one-line status lines (skills, here, next unlock).
2. "Plan for" plus a **section switch** (Routes / Level up / Coming up / Skinning / Fishing).
3. One list per section; every row tooltip ends with "Click: …".
4. One hint line whose hover holds the assumptions.

**Proposed rule for step 24:**
- Every view gets the same anatomy as above.
- The long purpose text and the assumptions move into ⓘ; nothing explains itself in a paragraph above the data.
- In the addon, the section switch always sits in the same place: first row, left, no caption.

### 4.1 App

**Navigation [grouping].** Today there are 13 flat tabs. Proposed: 10 tabs in 5 groups, with thin separators on desktop and a "More" menu on phones:

| Group | Tabs |
|-------|------|
| Plan | **Plan** |
| Make gold | **Deals** (Flips · Cross-AH · Sell to vendor · Buy from vendor · Disenchant · Crates · Writs), **Crafting** |
| Gather & fight | **Gathering**, **Farming**, **Enemies** (now "Encyclopedia"; or keep "Encyclopedia" and rename the addon tab) |
| Market | **Market**, **Trends** |
| You | **My Character**, **Setup** |

This matches the addon's tabs one-to-one, except Trends (an addon Market chip) and Party (an addon tab; in the app it's a My Character card).

**Header (every tab) [layout][wording]:**
1. Top bar: brand · character line · bell · Refresh. Drop "Prices from 2 h ago · 82 snapshots".
2. Data bar: one short line plus ⓘ, with Date range on the right (a popover on phones).
3. One state banner, only when it applies; its wording comes from the state catalogue (step 23).

| View | Sections, top to bottom | Notes |
|------|-------------------------|-------|
| **Plan** | 1. Controls: Rank by · Plan for · Include unproven (moved up from the meta block). 2. **Summary** tiles (Spend, Expected profit, Play time, All sold within); "x of y backed by sales" as the tile footnote. 3. **Tasks, in plan order** (Who column only in party mode). 4. **Shopping list** (hidden when empty; "the addon shows this at the AH" goes into ⓘ). 5. **Left out** (collapsed card, a two-column table: task, why). | Quest record goes into ⓘ on Expected profit. |
| **Deals** (Flips, Cross-AH, Vendor, Forever merged) | Section switch: Flips · Cross-AH · Sell to vendor · Buy from vendor · Disenchant · Crates · Writs. Then controls: Auction house · Filter · Show unproven. One table with core columns, the rest in the expand row. | Each section's intro goes into ⓘ by the switch. Crates' "Favor buys" line becomes a small chip row with ⓘ. |
| **Crafting** | Controls: Filter · Show unproven · (OK?) Craft now / Coming up. 1. **Profitable now**. 2. **Below your minimums** (card: count, best one, link to Advanced). 3. Status notes (recipes still downloading, skill data missing) as state banners, not sentences. | Fewer columns (M1). |
| **Gathering** | Keep as is. 1. Best routes for gold. 2. Level up fastest · Coming up. 3. **Where to train** (gathering professions only). 4. Skinning. 5. Fishing. | Intro and assumptions go into ⓘ; the colour legend goes into ⓘ on the "Nodes" header; the rank rules go into ⓘ on "Where to train". |
| **Farming** | Section switch: Gold / hour · XP / hour · XP quests; At level on the right. Context line (level, kill speed or XP state, short). One table per mode; empty columns hidden. | Quest rows: "Show giver in game". |
| **Enemies / Encyclopedia** | Filter bar in two groups: *Find* (search, level from–to, rank, type, zone, has drops) and *Order* (sort, at level). Count line. Table. A creature opens in a **side drawer** like items, not as an inline expand. | The drawer has one creature only: facts, drops, map spots, moves, Track. |
| **Market** | Chips (Most listed · Watchlist · Gainers · Losers · Fastest selling) · Auction house · Search. Holidays become one compact "Coming up" chip with ⓘ. Table. | "Include thin items" goes next to the search, with ⓘ. |
| **Trends** | 1. **When is the AH cheapest?** (card). 2. **Patterns**: chips plus table. "What do the patterns mean?" stays a popup. | The coverage sentence goes into ⓘ by the title. |
| **Item drawer** | 1. Header (name, watch, item line, date range). 2. **Now**: price, change, 4 tiles (Cheapest, Listed, Sold/day, Avg sold). 3. **Where to sell**. 4. **Chart**: Houses H/A/BW · 1H/6H/1D · Lines (MA, Cheapest) · Volume. 5. **Listings now** (tabs for the selected houses). 6. **More numbers** (collapsed): median, high/low, trend, RSI, volatility, patterns, time of day. 7. **Alerts for this item**. | One context: this item only (§6). |
| **My Character** | 1. **Character** (import, where you trade, gold). 2. **Professions**. 3. **Materials you have**. 4. **Party** (or its own group under "You"). 5. **Assumptions** (now "Advanced": cuts, deposits, minimums, price memory, node competition, kills/h). A sticky Save bar. | The "Price memory" ⓘ explains how it differs from Date range. |
| **Setup** | 1. **Get started**: API key (steps collapse once saved), In-game addon. 2. **Phone access**. 3. **Background and app**: collect in background, data status, Check now, Reload game data, Restart/Quit. 4. **Account region** (collapsed; rarely changed). "How it works" goes into a Help ⓘ. | On phones, PC-only cards stay hidden (as today). |

### 4.2 Addon

**Window rule [layout]:**
- Row 1: the section switch on the left (no caption); the tab's one key control on the right (Plan for, house, or At level).
- Rows 2–3 at most: one status line with a hover, then at most one row of filters (a Cycle where there are many options).
- The list, then one hint line with a hover.
- A **detail** view hides rows 1–2 and shows "← Back · name · actions".

| Tab | Sections (switch) | Row 2 / status | Notes |
|-----|-------------------|----------------|-------|
| **Quests** (or "Plan") | *(none: one list)*, or Plan · Left out · Gone (M18) | Summary (hover: totals, quest record); status = live check only. Controls: Rank by · Plan for · [+ unproven]; Sort as a Cycle. | Saves one control row (H9). |
| **Deals** | Flips · Cross-AH · Vendor · From vendor · **Disenchant** · Crates · Writs (spell out "Disench.") | Where · Prices on one row; Find on the right. | Already the model; just move the switch to the standard place. |
| **Crafting** | Craft now · Coming up | Skills line; detail with hover (already); Prices; Sort as a Cycle (6 options). | |
| **Gathering** | Routes · Level up · Coming up · Skinning · Fishing | Skills / here / next unlock; Plan for on the right. | Move the switch to row 1 left (fixes the overlap at minimum width). Coming up: gathering trainers only. |
| **Farming** | Gold · Experience · **XP quests** | Head + speed line (hover for details); Show (My level / Easy kills) · Sort; At level on the right. | Hint text per section. |
| **Enemies** | Near my level · This zone · All | Find · As level; Kind and Type as Cycles; Has drops; Levels; Sort as a Cycle. | The creature view hides all of these (H4). |
| **Market** | Signals · Gainers · Losers · Best sellers · Most listed · Watchlist · Alerts | Find an item · Thin · Pattern · House (one row, wraps when narrow). | The item view hides the chips and filters (H4). On Alerts: My alerts / Went off · Mark read. |
| **Party** | People · Shared quests (n) | Info line (hover: party plans on/off, sync steps); Plan for · Sync with app; Add by name. | People list subsections: With you · Remembered · Waiting / not found. |
| **Settings** | General · Advanced | Headings already split "Spending / The app's settings / In game". | Good as is. |
| **Chart window** | Houses H/A/BW · range | Watch · Alert (editor opens *here*) | The listings choice uses house names, not "Mine / Other / Blackw.". |
| **AH panel** | Buy · Sell · Deals | Age or scan status; Scan now | Don't auto-switch (M14, OK?). Buy rows say whether they're from the app's plan or your quest (H10). |

---

## 5. Helper text to move into popups

Each row: what the text is now → where it goes. "Keep" is the one short line that stays on screen.

### App

| View | Text now (inline) | Move to | Keep on screen |
|------|-------------------|---------|----------------|
| Header | Data bar sentence "Prices pulled from the Blizzard auction house API, … (Horde 82 · Blackwater 84 · Alliance 80 snapshots) · newest 2 h ago" | ⓘ on the data bar (source, per-house counts) | "Data 2 Dec 05:04 → 5 Dec 12:04 · newest 2 h ago" |
| Header | Date range `title` text | ⓘ by "Date range" | the buttons |
| Header | Amber banner (3 lines) + duplicate warning box | ⓘ in the banner ("what to do", by state) | "Not live: newest data is 2 h old." |
| Alerts panel | "Set alerts from any item's chart panel. They're checked after every new snapshot…" | ⓘ in the panel header | — |
| Plan | Intro; mode sentence ("Ranked by return on your gold…"); "Unproven gear is never included… within 2 days"; "Your in-game quests so far…" | ⓘ by the title (intro, modes); ⓘ by Include unproven (gear rule); ⓘ on Expected profit (2-day rule, quest record) | "101 of 120 tasks backed by real sales" as a tile footnote |
| Plan | "Also considered: … · … · …" paragraph | Collapsed "Left out" card | — |
| Plan | Shopping list subtitle | ⓘ by "Shopping list" | — |
| Crafting | Intro paragraph | ⓘ by the title | — |
| Crafting | "62 recipes available to you, 0 profitable. Skipped: 629 not known, 56 not profitable…" | ⓘ on a count line | "62 recipes · 0 profitable now" |
| Crafting | Expand-row footnote ("Crafts limited by…", "Median asking price…") | ⓘ in the expand row | — |
| Gathering | Intro paragraph | ⓘ by the title | — |
| Gathering | Assumptions paragraph at the bottom | ⓘ on "Best routes for gold" | — |
| Gathering | "Ranks: Journeyman (to 150) from skill 50 and level 10…" | ⓘ on "Where to train" | — |
| Gathering | Colour legend at the bottom | ⓘ on the "Nodes" column header (dots already have titles) | — |
| Gathering | Route sketch footnote "Map coordinates of each stop…" | ⓘ under the sketch | the coordinates |
| Farming | 3-line intro (recordings, kill speed, Track in game) | ⓘ by the title | — |
| Farming | Quests mode: "Quests for your faction from forever-db; the addon hides…; XP at your level: full until…" | ⓘ by "XP quests" | — |
| Farming | XP state ("XP and rested come from the addon…", "your kills give 104% of the formula…") | ⓘ on the level line | "Level 35 · 1,200 rested XP" |
| Encyclopedia | Intro paragraph (including "The 3D model viewer is in the addon's Encyclopedia tab") | ⓘ by the title, with the tab name fixed | — |
| Encyclopedia | Creature: "Moves seen: None seen yet. The addon records the spells…" | ⓘ on "Moves seen" | "Moves seen: none yet" |
| Encyclopedia | "Rotatable 3D model: the addon's Encyclopedia tab." | ⓘ by Wowhead ↗ | — |
| Flips | Intro; unproven note ("2 more opportunities are hidden because…" + the learning sentence) | ⓘ by the title; ⓘ by Show unproven | "2 hidden (no sales yet) [Show]" |
| Trends | Coverage sentence (snapshots, items analysed, 12 h rule) | ⓘ by the title | — |
| Trends | Legend `<details>` | already a popup | keep |
| Market | Intro | ⓘ by the title | — |
| Market | Holidays line | one chip "Coming up: Darkmoon Faire 7 Dec" with ⓘ | the chip |
| Market | "include thin items" `title` | ⓘ by the checkbox | — |
| Vendor (both directions) | Intro (3 lines for "Buy from a vendor") | ⓘ by the section switch | — |
| Cross-AH | Intro | ⓘ by the title | — |
| Forever / Deals | Tab intro; Crates paragraph (5 lines); Favor buys line; Disenchant paragraph; Writs paragraph | ⓘ on each card title; Favor buys as a chip row | "Needs Enchanting" as a badge when it applies |
| Item drawer | "Alert me — checked after every new snapshot"; "Time of day — price vs the surrounding 24 hours, your time"; legend notes ("Times are your local time", "Daily candles use UTC days…"); the other-faction sentence under Where to sell | ⓘ on each section title | — |
| My Character | "Characters appear in Blizzard's API from level 10…"; shard/layer sentence; skill hint; Party paragraph; Materials paragraph; Advanced deposit paragraph and "Price memory" sentence | ⓘ on each card or field (two Advanced fields already have `title`s; make all of them ⓘ) | — |
| Setup | "The key is saved only on this computer…"; phone access paragraph; background paragraph; region paragraph; "How it works" card | ⓘ per card; "How it works" into a Help ⓘ in the header | Key steps while no key is saved |

### Addon

| Tab | Text now | Move to | Keep |
|-----|----------|---------|------|
| All tabs | `ns.Hint` bottom lines (cut with "…" when narrow) | The same line plus a hover with the full text (`ns.HoverTip`, as Gathering does) | the short line |
| Quests | Status line "Picked for … Planning for … Proven tasks only. Gold in your bags: …" | The summary hover | the live-check status only |
| Crafting | Detail line | already has a hover (model) | keep |
| Farming | Speed line ("Kill speed measured from your last fights (73 kills): fights take 92%…", "XP per kill: the Classic formula until 10 kills…") | Hover on the line | "Kill speed: measured (73 kills)" |
| Farming → XP quests | "For your faction; the ones you've done are hidden. Click: pin who gives it." | Hover | — |
| Enemies (creature) | "Drops (chance a kill, gold an hour at your kill speed)" | Hover on "Drops" | "Drops" |
| Market | Detail line | already has a hover (model) | keep |
| Party | `info2` ("Party plans are on: …"), which repeats Plan for | Remove or move to the hover | — |
| Party | Hint "Only you need the app and this addon…" | Hover on the info line | — |
| Chart window | Stats block (faction stats, time of day, signals: up to 5 lines) | A "More" hover or collapsed text under the chart | the verdict and where-to-sell |
| Settings → Advanced | Note "All of these go to the app with 'Send to the app'…" | fine as is (it's the one action) | keep |

---

## 6. One context per view

A view should only hold things about what it's named for (R19). Where it doesn't:

| View | What's mixed in | How to split | Tag |
|------|-----------------|--------------|-----|
| **App item drawer** | Three house contexts with their own pickers: chart house, Compare overlay, Listings house. | One house selection for the whole drawer (H2). | [layout] |
| **App Plan** | Today's tasks, plus the shopping list (same context, fine), plus "Also considered" (what was rejected), plus the quest record (your history of past quests). | Tasks and shopping list stay. "Left out" becomes a collapsed card. Quest record goes into ⓘ (it explains the ×calibration). | [layout] |
| **App Gathering / addon Gathering → Coming up** | Trainers for First Aid, Cooking and Blacksmithing in a gathering view. | Gathering shows gathering trainers; crafting trainers go to Crafting (a small "Where to train" card there). | [grouping] |
| **App Forever** | Three unrelated markets on one page (crates, disenchanting, writs). | Sections of Deals (§4.1). | [grouping] |
| **App My Character** | You (character, professions, gold, materials) + other people (Party) + the app's model settings (cuts, deposits, minimums, node competition, kills/h). | Character · Professions · Materials · Party (own card or tab) · "Assumptions". | [grouping] |
| **App Setup** | First-run setup + integrations + service control + a reference essay. | Get started · Phone · Background and app · Help ⓘ. | [grouping] |
| **App Encyclopedia** | A creature's full detail opens inside the list as an expand row, so the list stays around it. | A creature drawer like the item drawer. | [layout] |
| **App header** | Character context line (fine) + three freshness indicators. | One freshness indicator (H3). | [layout] |
| **Addon Enemies → creature** | The list's Kind / Sort / Type / Has drops / Levels controls stay on screen (and overlap). | Hide them in the creature view (H4). | [layout] |
| **Addon Market → item** | The list's chips, search, Thin and pattern controls stay on screen. | Hide them in the item view (H4). | [layout] |
| **Addon Market item view + chart window** | Two views of the same item; the chart's Alert sends you to the Market tab. | Alert editor in the chart window [layout]. One item view (the chart window) **[OK?]**. | [layout] + **[OK?]** |
| **Addon Party** | People and shared quests in one list. | People · Shared quests (M7). | [grouping] |
| **Addon Quests** | Picked tasks, rejected tasks and gone tasks in one list. | Headers in the list, or a Plan / Left out / Gone switch (M18). | [grouping] |
| **Addon AH panel** | The Buy view jumps to Deals after a search; Buy mixes the app's gold-mode plan with your accepted quests. | Stay on the view **[OK?]**; label each row's source (H10). | [wording] + **[OK?]** |
| **Addon Farming → XP quests** | Shares the tab's "farm it as a quest" hint and the "Quests" name with another context. | Its own hint; "XP quests" (M8, H6). | [wording] |

---

### Open questions for you (the [OK?] items in one place)

1. **Bundled data without a key** (H7): show it under the banner?
2. **Likely-gone rows** (M2): sort them lower, or a hide toggle?
3. **Plan mode** (H10): the same default mode for the app's shopping list and the quest board?
4. **New views** (M6, M17): "Train now" in the app's Gathering? "Coming up" crafts in the app's Crafting?
5. **Addon Party: forget** (M7): Shift+click → right-click?
6. **Addon items** (M9): make the chart window the only item view?
7. **Enemy tooltip** (M12): add ease and moves?
8. **AH panel** (M14): stop auto-switching to Deals?
9. **Farming XP** (M15): check why every creature gets the same kill time.
10. **Party chat** (M16): include the steps?

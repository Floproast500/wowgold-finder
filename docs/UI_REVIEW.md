# WoW Gold Finder: UI review and UI kit

Covers R17 (the UI half of R17), build steps 21 and 22, and the "helper text in popups" and "sections" parts of R18. It was
written on 5 Dec 2026 against version 1.10.0.

There are two companion documents:
- **UX review** (step 20, a separate document): is the next action obvious, and what should go?
- **`docs/STATES.md`** (step 23): the wording for every state.

This document is about the parts: buttons, icons, colours, badges, headers, popups, lists and state panels. It also
covers how to make the app and the addon use the same parts.

**How it was done**
- I took screenshots of every app screen in headless Firefox from a test copy of the app, at desktop width
  (1500 px) and phone width (390 px).
- I read `web/index.html`, `web/app.js`, `web/style.css`, `addon/WoWGoldFinder/UI.lua` and every tab file.
- I didn't run the addon in game. The texture choices for the addon come from knowledge of the game client's files.
  Each one has a confidence level, a fallback, and a check you can run in game (section 2.4).
- I drew the app icons and rendered them to check that they read at 16 px and 32 px.

Line numbers refer to the working tree on 5 Dec 2026. Other work is editing `web/app.js` at the same time, so
they may drift by a few lines.

Nothing in the app or addon was changed. Some proposals would change how something works, not just how it looks. Those
are marked **(OK?)** in section 5 and listed together in 5.3.

## Contents

0. [Summary](#0-summary)
1. [Inventory and inconsistencies](#1-inventory-and-inconsistencies)
2. [Action → icon map](#2-action--icon-map)
3. [Shared tokens: colour, type, spacing](#3-shared-tokens-colour-type-spacing)
4. [The kit: app and addon, one to one](#4-the-kit-app-and-addon-one-to-one)
5. [Changes per screen](#5-changes-per-screen)
6. [Order of work](#6-order-of-work)

---

## 0. Summary

### What's wrong today

1. **The same action looks and reads differently in each place.**
   - Watching an item is a ☆/★ in the app. In the addon it's a "Watch"/"Unwatch" button, a gold `*`, or Shift-click.
   - The "include unproven prices" switch has five wordings.
   - The auction house picker uses six different sets of names.
2. **The addon has no icons, and every control is the same red Blizzard button.** Tabs, choices, actions and toggles
   all look alike, so nothing stands out as the main action.
3. **The app mixes colour emoji with plain text symbols.** The emoji are a bell, scales, scroll, hammer, hourglass, two
   kinds of pin, a party popper, a warning sign and coloured circles. Emoji look different on every system and ignore
   the text colour.
4. **Colour means different things in different places.**
   - Sell patterns are red in the app and orange in the addon.
   - The addon's orange (`ff9933`) carries about 15 meanings, and its gold (`ffd700`) about 10.
   - Blackwater is pink in app charts and teal in the addon.
   - The ease, skill-up and money colours all differ between the two.
5. **Helper text has no home.** It appears as:
   - long grey paragraphs under every heading;
   - about 70 `title=` tooltips, with nothing to show they exist and no way to open them on a phone;
   - grey hint lines at the bottom of addon pages.

   There is no ⓘ anywhere.
6. **Sections are uneven.** Gathering, Setup and My Character use cards with headings. Flips, Trends, Vendor and
   Cross-AH are one table under a row of controls. Every addon page except Settings is flat.
7. **Sizes and spacing drift.**
   - The CSS uses 14 font sizes.
   - The addon uses more than 20 hand-picked button widths and 7 different list positions.
   - At the addon's minimum window size (620 × 480), controls overlap on Gathering, Market, Enemies and Settings.
8. **I found five small defects along the way** (section 1.8):
   - Farming → Gold shows "NaN%" for drop chances. An uncommitted change in the working tree already fixes this.
   - The Plan summary numbers render small, grey and in capitals.
   - Some text buttons render at 18 px.
   - The addon controls overlap at its minimum size.
   - The Gathering notes legend doesn't match the colour dots in its table.

### What the kit gives

- **One icon per action.** There are 50 drawn icons, and the same drawing is used everywhere in the app. The addon uses
  the nearest built-in game texture for each, with a fallback (section 2).
- **Shared colour meanings ("tones")**, one money format, one set of auction house colours, and one ease and skill-up
  scale (section 3).
- **Fifteen components that exist in both the app and the addon under matching names** (section 4):
  - icons, buttons (four kinds), icon buttons, toggles, choices;
  - badges, section headers, info popups, list rows, toolbars, state panels;
  - tabs, the chart frame, the tooltip footer, and money.
- **A change list for every screen**, app first and then the addon, the same order as step 24 (section 5).

### Decisions for you (section 5.3)

- Split the addon's Refresh button into Sync and Scan AH.
- Give Shift-click one meaning.
- Add a confirm step to destructive buttons.
- Hide silver above 1000g in the addon too.
- Choose one way to compare auction houses on the chart.
- Choose one name for each tab and view.

---

## 1. Inventory and inconsistencies

### 1.1 App element types

| Element | Where it's defined | Used on | Problems |
|---|---|---|---|
| Tabs | `index.html` `<nav class="tabs">`, 13 buttons | every page | The names differ from the addon (1.3). On a phone the strip scrolls sideways with no sign that more tabs exist. |
| Page header | `.panel-head`: an `h2`, a grey `p.muted`, and a `.row` of controls | every tab | The grey paragraph is helper text. On a phone it takes 3–4 lines and pushes the data down. |
| Section heading | `h3` inside `.card`; `h4` (grey capitals) | Gathering, Plan, Forever, Setup, My Character, drawer | Only some tabs use cards. Flips, Trends, Vendor and Cross-AH are one bare table. `h4` (a heading) and `.seg-label` (a control caption) look the same. |
| Button | `.btn`, `.btn.primary` (gold fill), `.btn.ghost` (no border, grey, **18 px text**) | everywhere | `.btn.ghost` is sized for the bell and ✕. Text ghost buttons come out oversized: the Wowhead link and the `+ name` results in the material search (D3). My Character has two primary buttons (Import, Save). Destructive buttons (Remove addon, Quit app, Sign out all phones) look like ordinary ones. |
| Row action | `trackButton()`: a full `.btn` reading "Track in game" | Plan, Farming, Encyclopedia | A full-size text button on every row is the heaviest thing in the table. After a click its label becomes "Sent: /reload in game" or "Saved: sync the addon", and the column jumps width. |
| Segmented choice | `.seg` with a `.seg-label` caption | Rank by, Plan for, Auction house, At level, Date range, drawer controls | Clear and consistent. Keep it as the kit's choice control. |
| Chips | `.chip`, `.chip.on` | Market views, Trends patterns | Same job as `.seg` (pick one view) with a different look. They're fine where the options need to wrap. |
| On/off | `.switch`, `label.check` (native checkbox), a toggle `.btn` whose label changes, a two-option `.seg` | Setup, drawer, Market, Plan, Flips | Four ways to show on/off. Native checkboxes are browser blue (no `accent-color`). With the changing label ("Show unproven" ↔ "Hide unproven") you have to read the button to know its state. |
| Badges | `.tag` (+ `.vendor`, `.warn`, `.ah`, `.craft`, `.own`), `.sig.buy/.sell/.info`, `.ease-*`, `goneTag()` | tables | Two badge systems with different shapes. Categories (vendor, AH, craft, own) get colours that look like judgements. |
| Price source | `PRICE_SOURCE`: "sales ✓" / "price history" / "asking prices" | tables, drawer | Same idea as the "unproven" tag, worded differently. |
| Money | `money()` | everywhere | Colours the digits, hides silver at 1000g and above, uses "−". It differs from the addon (1.4). |
| Watch star | `starCell()` ☆/★, `title="Watchlist"` | Flips, Trends, Market, drawer | A text character. It works, but the addon uses words. |
| Expand row | ▸ ▾ | Crafting, Encyclopedia, Plan | Fine. It becomes the `expand` icon. |
| Sort marker | ▴ ▾ in the column header | all tables | Fine, keep. |
| Emoji | bell (alerts, `index.html:27`, `app.js:1616`); scales, scroll, hammer, hourglass (Crafting details, `app.js:528-531`); round pushpin (Gathering location, `:637`); pushpin (creature note, `:906`); party popper (holidays, `:1083`); warning sign (not-live banner, `:72`); orange/yellow/green circles (Gathering notes, `:679`) | | They look different on each system and ignore text colour. The circles in the Gathering notes don't match the CSS `.dot`s in the table they explain (D5). |
| Other symbols | ✓ ✕ ☆ ★ ↗ → ↑ ↓ | | Fine as text, except that ✕ means both "close" (drawer) and "remove" (profession row, party member, owned item, alert). |
| Helper text | `p.muted` paragraphs, about 70 `title=` attributes plus column-header titles, `details.legend`, `.sub` lines, `.meta` lines | everywhere | Nothing shows that `title=` help exists, and it doesn't work on touch screens. |
| Empty, loading, error | `.empty`, `.empty.error`, a spinner with "Crunching numbers…", `noData()` | all tabs | One look for "empty", "error" and "not set up". No icon, no action button. Wording is covered in STATES.md. |
| Banners | `.stale-banner`, `#warnings .warning` | top of every tab | Two amber boxes of equal weight. On a phone they fill the first screen. |
| Item drawer | `#drawer`: stat tiles, "Where to sell", chart controls, legend, alerts, listings, time of day | click any item | The control labels differ from the addon chart (1.3). The controls mix checkboxes, segs and a "Compare:" caption. |
| Alerts panel | bell → panel | top bar | Fine. Each line starts with a bell emoji and ends with ✕. |
| Stat tiles | `.plan-summary .stat`, drawer stats | Plan, drawer | CSS bug on Plan (D2). |

### 1.2 Addon element types

| Element | Function (in `UI.lua` unless noted) | Problems |
|---|---|---|
| Window | `ns.Panel` (dark backdrop, gold tooltip border), `ns.Movable`, `ns.Resizable`, `ns.CloseButton` | Fine. Default size 700 × 580, minimum 620 × 480. |
| Header | Title, a "Refresh" button, and an age line with a hover tip | Refresh does two different things: `/reload` away from the AH, and a live scan at the AH. Nothing on the button says which it will do. |
| Tabs | 9 `ns.Button`s, each `min(118, floor((W-56)/9))` wide: 71 px at the default size, 62 px at the minimum | They look exactly like action buttons. Labels such as "Gathering" are tight at 62 px. |
| Button | `ns.Button(parent, text, w, onClick)`, which is `UIPanelButtonTemplate`, 20 px tall | It's the only kind of button. More than 20 different widths (60 to 180 px) are passed in across the tabs. |
| Choice | `ns.Choice(parent, caption, options, get, set, w)`: a gold caption, then a row of `ns.Button`s. The picked one is lit and white; the others are tan (0.75, 0.68, 0.45) | The difference between picked and not picked is subtle. The row reads as separate actions. |
| Cycle | `ns.Cycle`: one button steps through values; right-click goes back | Right-click is hidden. Used for "Any type" and "All patterns (n)". |
| Toggle | A plain `ns.Button` whose label changes: "Has drops" ↔ "Drops: yes", "Thin items" ↔ "Thin: on", "Watch" ↔ "Unwatch", "Farm it" ↔ "Farming it" | The state is shown only by the label. |
| Search | `ns.SearchBox(parent, caption, w, onChange)` | Fine. |
| List | `ns.List(parent, 38)`: two-line rows with `left`, `right`, `badge`, `sub`, `tip`, `onClick`, `color`; `:Set(items, emptyText)` | A good base, but: no icon slot, only one badge, and no row actions, so every action becomes a modifier click. The empty text is the only state look. |
| Badges | Coloured strings built by hand in each tab: "on it", "unproven", "likely gone", "big share", "fewer left", "live", "accept", "few recorded", "at level N", "train now" | Inline colour codes; the wording and colour vary by tab. |
| Hint | `ns.Hint(parent, text)`: one grey line at the bottom of the page (10 uses) | Helper text that is always shown and easy to miss. |
| Hover tips | `ns.HoverTip(region, getLines)` and `OnEnter` scripts | Lots of useful help, with nothing to show it's there. |
| Page headings | Only on Settings (`heading()` in `Settings.lua`) | Every other page is flat: controls, then a list. |
| Status line | Per tab (`page.status`, `page.info`, `page.summary`), with inline colour codes | The same states are worded and coloured differently on each tab (STATES.md 2.3). |
| Chart window | `Chart.lua`, 820 × 600 | Its own colours and labels (1.3, 1.4). |
| AH panel | `AuctionHouse.lua`, a 320 px side panel with "Scan now" and Buy / Sell / Deals | Fine. The status is in gold. |
| Tooltips | `Tooltip.lua` (items), `Mobs.lua` (enemies) | "Live" is light blue here and green everywhere else. |
| Quest tracker | `Quests.lua`, "Gold Finder quests (drag to move)" | Click ticks a step and right-click abandons. Neither is visible. |
| Minimap button | `Interface\Icons\INV_Misc_Coin_01` in the tracking border | Fine. |
| Map line and pins | `Navigate.lua`: the route is cyan, the lift purple, the no-walk part orange | Fine. Orange here means a warning, which fits the kit. |
| Chat output | `ns.Print`: a gold "WoW Gold Finder:" prefix | Fine. |

Besides those, the addon uses only these textures: ChatFrameBackground, UI-Tooltip-Border, UI-ChatIM-SizeGrabber,
INV_Misc_Coin_01, MiniMap-TrackingBorder and UI-Minimap-ZoomButton-Highlight. It has no other icons.

### 1.3 Same thing, different look or words

| Concept | App today | Addon today | Kit (both) |
|---|---|---|---|
| Watch an item | ☆ / ★ star cell with the title "Watchlist"; Market chip "★ Watchlist" | "Watch" / "Unwatch" button; a gold `*` before the name; Shift-click in Market; chip "Watchlist" | A `watch` icon button: outlined when off, filled gold when on. Tooltip "Watch" or "Watching". Watched names get a small filled star. |
| Include unproven prices | "Show unproven" / "Hide unproven" button; on Plan, "Include unproven" / "Only proven" | "Show: Proven only / + unproven" (Quests); "Prices: Proven only / + unproven" (Deals, Crafting) | One toggle button labelled **Unproven prices**; pressed means they're included. An info popup explains "proven". Each tab keeps its own setting. |
| Auction house picker | "Faction AH / Blackwater"; drawer "Faction AH / Other faction / Blackwater", renamed at runtime to "Horde AH / Alliance AH / Blackwater AH"; listings "Horde / Alliance / Blackwater"; Setup "Faction auction house" | "Both AHs / My faction / Blackwater" (Deals); "My faction / Blackwater" (Market); "My faction AH / Blackwater" (alert editor); "Mine / Other / Blackw." (chart); "your faction AH" (text) | Caption **Auction house**. Options **Horde AH**, **Alliance AH** and **Blackwater**, with the player's own faction filled in at runtime and listed first. **Both** where both make sense. Never "home", "other", "Mine" or "Blackw." This matches STATES.md rule 7. |
| Refresh and sync | "Refresh" in the top bar, the same action as Setup's "Check for new auction data"; "Sync now"; "Reload game data (professions, recipes)" | "Refresh" (a `/reload` or a live AH scan); "Scan now" (AH panel); "Sync with app" (Party); "Send to the app (reload)" (Settings); `/wgf sync` | Three actions, each with its own icon and one label: **Refresh** (`refresh`: get the newest data), **Sync** (`sync`: the app and addon swap data) and **Scan AH** (`scan`: live prices at the auction house). "Reload game data" keeps its label and uses `refresh`. The addon's Refresh button split is in 5.3. |
| Track in game | "Track in game" button on each row | "Track" button (Enemies detail); Shift-click (Enemies list) | A `track` icon button with the tooltip "Track in game". |
| Farm it | — | "Farm it" ↔ "Farming it" (Enemies detail); a row click on Farming makes it a quest | A `farm` toggle button, pressed while farming. |
| Patterns | "Trends & patterns"; alert kind "A buy pattern appears (dip, oversold, range…)" | "Signals" chip; "All patterns (n)"; "Buy signal" alert | One word: **patterns**. It's the tab's word and the legend's. |
| Ranking | "Rank by" | "Pick by" | **Rank by** |
| Farming goal | "Gold / hour" / "XP / hour" seg | "Goal: Gold / Experience / Quests" | **Goal: Gold / XP / Quests** |
| Level box | "At level" | "At level" (Farming), "As level" (Enemies) | **At level** |
| Market views | Most listed, ★ Watchlist, Top gainers 24h, Top losers 24h, Fastest selling | Signals, Gainers, Losers, Best sellers, Most listed, Watchlist, Alerts | The same names in the same order: **Patterns, Gainers, Losers, Fastest selling, Most listed, Watchlist, Alerts**. "24h" goes in the section's meta line. |
| Pattern names | "Breakout ↑", "Breakdown ↓" | "Breakout up", "Breakdown down" | The same name in both, with the direction as an icon in the app and a word in the addon (the game font has no ↑ ↓). |
| Alert kinds | "Cheapest listing at or below", "Market value at or above", "A buy pattern appears…", "Listed units at or below" | "Cheapest under", "Value over", "Few listed", "Buy signal" | **Cheapest at or below**, **Value at or above**, **Listed units at or below**, **Buy pattern appears** |
| Volume bars | "Vol: sold \| listed" | "Bars below: Sold \| Listed" | **Volume: Sold \| Listed** |
| Separators | " · " and "→" | " - " and "->" | " · " in both (it's in Latin-1, so the game fonts have it). "→" in the app; the addon keeps "->" because the game font can't be relied on to draw "→". |
| Live | green "live" | green "live" badge, but light blue "Live (scanned …)" in item tooltips | Green `live` everywhere. |
| Remove | ✕ (which also means close) | right-click (alerts), Shift-click (party member) | A `remove` (bin) icon button. ✕ only ever closes. |
| Tab names | Plan, Crafting, Gathering, Farming, Encyclopedia, Flips, Trends, Market, Vendor, Cross-AH, Forever, My Character, Setup | Quests, Deals (views: Flips, Vendor, Cross-AH, "Disench.", From vendor, Crates, Writs), Crafting, Gathering, Farming, Enemies, Market, Party, Settings | A proposal is in 5.3. Naming is also a question for the UX review. |

### 1.4 Colour conflicts

| Meaning | App | Addon | Kit |
|---|---|---|---|
| Sell pattern | red, `.sig.sell` `#f87171` (e.g. "Low supply") | orange `ff9933` | **Caution amber.** A sell pattern isn't bad news; red is kept for losses and errors. |
| Buy pattern | green | green `40ff40` | positive |
| Info pattern (e.g. "Death cross", "Flooded") | blue `#93c5fd` | light blue `9fd0ff` | **neutral grey**; blue is kept for XP and "new" |
| Ease: Fair / Hard | lime `#a3e635` / amber `#fbbf24` | yellow `ffff40` / orange `ff9933` | The game's own enemy-difficulty colours in both: green, yellow, orange, red, purple |
| Skill-up | `#ff8a3d` `#ffd23d` `#3ddc6b` `#8a8f98` | Blizzard's | Blizzard's in both: `ff8040` `ffff00` `40bf40` `808080` |
| Auction houses on charts | by faction: Horde `#fb923c`, Alliance `#38bdf8`, Blackwater `#f472b6` (pink) | by relationship: your faction gold, other faction blue, Blackwater teal | By faction, with the app's three colours, in both. (Teal was rejected for Blackwater because it's too close to the green "paid" line.) |
| Chart "cheapest" line | slate `#94a3b8`, dotted | orange | slate, dotted |
| Live | green | green, except light blue in item tooltips | positive green |
| Money | digits coloured; the app's own colours; silver hidden at 1000g and above | only the g/s/c letters coloured, in Blizzard's colours `ffd700` `c7c7cf` `eda55f`; silver always shown | Digits in the text colour, letters in Blizzard's colours, in both. The same rounding rule in both (5.3). |
| Item names | quality colours | never quality-coloured | quality colours in both |
| Green item names next to green gains | uncommon `#1eff00` names beside green `+44%` | — | Gains always carry a sign and an arrow, so a green number never relies on colour alone. |
| Addon orange `ff9933` | — | About 15 meanings: unproven, likely gone, big share, sell pattern, not live, "at level N", "learn it first", binds when picked up, few recorded kills, limited by respawns, Hard ease, professions not known, tracking off, needs Enchanting, newer prices ready, and the chart's cheapest line | Caution only: unproven, likely gone, warnings, not live, sell pattern, and Hard ease (where it sits in a labelled scale). Things that come later ("at level N", "learn it first") become neutral with the `time` or `learn` icon. "Newer prices ready" becomes info. |
| Addon gold `ffd700` | — | About 10 meanings: money letter, chat prefix, scan progress, station and cooldown, "fewer left", neutral chart verdict, watched `*`, elite rank, creature notes, "changed here" (Settings) | Money letter, headings (the game's own heading colour) and elite rank only. Scan progress becomes the loading state; requirements become secondary text with an icon; watched becomes the `watch` icon. |
| XP and info both blue | `--info` | `9fd0ff` for both | Blue means XP and "new" only. |
| Checkboxes | browser blue | — | `accent-color: var(--accent)` |

### 1.5 Button weight and toggles

- **App:** there's one primary (gold) button on most screens, which is right. The exceptions:
  - My Character has two primaries: Import and Save.
  - Danger actions look ordinary.
  - "Track in game" appears on every row as a full button.
- **Addon:** everything is a primary. Tabs, the choice buttons, Back, Watch, Alert, Save alert, Cancel and Mark read
  all use the same red Blizzard button.
- **On/off is shown in five ways** across the two:
  - a seg with two options;
  - chips;
  - a native checkbox;
  - a switch;
  - a button whose label changes.

  The kit cuts this to two: a **switch** for saved settings, and a **pressed toggle button** for view filters (4.3).

### 1.6 Type and spacing

- **App font sizes:** 14 different sizes are in use (10, 11, 11.5, 12, 12.5, 13, 14, 15, 16, 17, 18, 20, 22, 28 px).
  There are also 45 hard-coded colours outside `:root` (36 distinct) in `style.css`, plus 16 in `app.js`.
- **Addon list positions:** each page places its list by hand: Quests -120, Deals -98, Crafting -94, Gathering -82,
  Farming -68, Enemies -96, Market -76, Party -96. When a row of controls wraps or grows, the list doesn't move, which is
  why controls overlap at 620 px.
- **Addon placement:** controls are positioned by hand from TOPLEFT and TOPRIGHT. At the minimum window width, the
  right-anchored controls run into the left-anchored ones.

### 1.7 Helper text and sections

- **App.**
  - Every page header has a 1–2 line grey paragraph. Some sections have more:
    - Forever's crate card has a 3-line paragraph and a "Favor buys:" line.
    - Setup has numbered steps.
    - Gathering has a notes paragraph at the bottom.
    - Plan has 4 lines of explanation above the summary.
  - Column help sits in `title=` on the headers.
  - Trends has a "What do the patterns mean?" fold.
  - The **Gathering tab is the model R18 asks for:**
    - a page header with its controls;
    - a meta line;
    - "Best routes for gold" as a card;
    - "Level up fastest" and "Coming up" side by side;
    - "Where to train", "Skinning" and "Fishing" as their own cards.
- **Addon.**
  - Help is in `ns.Hint` lines (always visible, grey, at the bottom).
  - More help is in hover tips on choices, the age line and rows (invisible until you hover).
  - Only Settings has headings.

### 1.8 Defects found along the way

| # | Where | What | Fix |
|---|---|---|---|
| D1 | `web/app.js` `dropsText()` | In the committed 1.10.0 code it reads `x.chance`, but the Farming API sends `rate` (`wowgold/farming.py:159`), so the "Best drops" column in Farming → Gold shows "NaN%". The Encyclopedia list uses the same helper with bestiary data, which does send `chance`, so it's fine there. | **Already fixed** by an uncommitted change in the working tree (`x.chance ?? x.rate`). Make sure it gets committed. |
| D2 | `web/style.css:243` | `.plan-summary .stat span` also hits the `money()` spans inside the value. The Spend and Expected profit numbers render at 12 px, grey and in capitals ("22G 48S"). | Scope the rule to the label, e.g. `.plan-summary .stat > span:first-child`, or give the label its own class. |
| D3 | `web/style.css:88` | `.btn.ghost` sets `font-size: 18px`, which is meant for the bell and ✕. Text ghost buttons come out oversized: the Wowhead link (`app.js:908`) and the material search results (`:1161`, which also asks for a `small` class that doesn't exist). | Use the kit's `.icon-btn` for icon-only buttons; `.btn.ghost` keeps the body size. |
| D4 | addon: Gathering, Market, Enemies, Settings | At 620 × 480 the controls overlap. Gathering's view choice (anchored TOPRIGHT) runs into "Plan for" (TOPLEFT). Settings' "Price chart:" choice starts at x = 300 and runs past the edge. | The kit's `ns.Toolbar` wraps controls (4.10). |
| D5 | app, Gathering notes (`app.js:679`) | The legend uses coloured-circle emoji; the table uses CSS dots in different colours. | Use `.dot` in the legend. |

---

## 2. Action → icon map

### 2.1 Rules

1. **One action, one icon, everywhere**, in the app and the addon. An icon never means two things.
2. **Every icon-only button has a tooltip**: `title` plus `aria-label` in the app, a GameTooltip in the addon.
   Primary and secondary buttons show the icon *and* the word.
3. **App icons come from one inline SVG sprite** in `index.html` (2.5).
   - Each icon is drawn on a 16 × 16 grid with 1.5 px rounded strokes in `currentColor`, so it takes the colour of the
     text or tone around it.
   - No icon fonts, no CDN, nothing downloaded.
4. **A text fallback is listed** for places an SVG can't go: `<option>` text, `title=`, chart markers, the page title.
   Put U+FE0E after ⚠ and ⚙ so they don't turn into emoji.
5. **Addon icons are a built-in game texture or atlas.**
   - Each one has a confidence level. The kit checks at load time and falls back if the file isn't there (2.4).
   - Where the game has nothing suitable, the kit draws the icon (chart) or uses the word.
   - For the few gaps (sync, skip, chart) you could ship small TGA files with the addon instead. New addon files need
     a full WoW restart once.
6. **Status icons aren't actions.** Live, not live, warning, error, loading, empty and time only appear in badges, meta
   lines and state panels (2.3).

Confidence for addon textures:
- **High:** the file has been in the game since the original client and is still used by Blizzard's own UI.
- **Medium:** a newer file or atlas that may not be in Forever's client (interface 16001).
- **Low:** a guess.

### 2.2 Action icons

#### Gold-making and gameplay

| Action | Used for today | App icon (sprite id) | Text fallback | Addon texture | Confidence | Addon fallback |
|---|---|---|---|---|---|---|
| **buy** | Buy at the AH: buy steps in plans, the AH panel's Buy view, "Search AH" in the addon's Market detail | `i-buy` (shopping bag) | — | `Interface\Icons\INV_Misc_Bag_10` | High | word "Buy" |
| **post** | Post or relist at the AH: flip and sell steps, the AH panel's Sell view | `i-post` (price tag) | — | `Interface\Minimap\Tracking\Auctioneer` | High | word "Post" |
| **vendor** | Sell to or buy from a vendor: the Vendor tab, the Deals "Vendor" and "From vendor" views, the vendor tag | `i-vendor` (shop front) | — | `Interface\GossipFrame\VendorGossipIcon` | High | word "Vendor" |
| **craft** | Craft: the Crafting tab, craft steps, "needs a station" | `i-craft` (hammer) | — | `Interface\Minimap\Tracking\Profession` | Medium | `Interface\Icons\Trade_BlackSmithing` (High) |
| **gather** | Gather: the Gathering tab, gather steps | `i-gather` (pick) | — | `Interface\Icons\INV_Pick_02` | High | — |
| **farm** | Kill for loot: Farming → Gold, "Farm it" | `i-farm` (sword) | — | `Interface\Icons\INV_Sword_04` | High | — |
| **xp** | Experience: Farming → XP, the XP/h columns | `i-xp` (double chevron) | — | `Interface\Icons\XP_Icon` | Medium | word "XP" in XP blue |
| **disenchant** | Disenchant: the Deals "Disench." view, Forever → Disenchanting | `i-disenchant` (sparkle) | ✦ | `Interface\Icons\INV_Enchant_Disenchant` | High | — |
| **learn** | Learn a recipe or train: "Learned from", "learn it first", "train now", "Where to train" | `i-learn` (open book) | — | `Interface\GossipFrame\TrainerGossipIcon` | High | `Interface\Icons\INV_Misc_Book_09` (High) |
| **quest** | A quest or plan task: the Quests tab, the tracker, accepting a shared quest | `i-quest` (!) | ! | `Interface\GossipFrame\AvailableQuestIcon` | High | — |
| **gold** | Profit and gold per hour: column headers, Plan summary tiles | `i-gold` (coin) | — | `Interface\MoneyFrame\UI-GoldIcon` | High | — |

#### Item actions

| Action | Used for today | App icon | Text fallback | Addon texture | Confidence | Addon fallback |
|---|---|---|---|---|---|---|
| **chart** | Open the price chart: clicking an item in the app; Alt-click and the "Chart" button in the addon | `i-chart` (two candles) | — | Drawn by the kit: two 3 × 8 px candles from `SetColorTexture`, or an own TGA | n/a | word "Chart" |
| **watch** | Watch or unwatch an item | `i-watch` (star; filled when on) | ☆ / ★ | atlas `auctionhouse-icon-favorite` (on), `auctionhouse-icon-favorite-off` (off) | Medium | `Interface\TargetingFrame\UI-RaidTargetingIcon_1` (the star marker, High), greyed out when off |
| **alert** | Set or open price alerts: the top-bar bell, "Alert me", "Alert", the Alerts view | `i-alert` (bell) | — | atlas `communities-icon-notification` | Medium | `Interface\Icons\Ability_Warrior_BattleShout` (High) |
| **track** | Track in game: a creature, node or task | `i-track` (crosshair) | ⌖ | `Interface\Icons\Ability_Tracking` | High | — |
| **pin** | A place: your location, node spots, a waypoint, "where" | `i-pin` (map pin) | — | atlas `Waypoint-MapPin-Tracked` | Medium | `Interface\Icons\INV_Misc_Map_01` (High) |
| **share** | Share with your party: Shift-click in the addon, party plans | `i-share` (speech bubble) | — | `Interface\GossipFrame\GossipGossipIcon` | High | `Interface\ChatFrame\UI-ChatIcon-Chat-Up` (Medium) |
| **search** | Search or find | `i-search` (magnifier) | ⌕ | `Interface\Common\UI-Searchbox-Icon` | High | — |
| **external** | Open an outside page (Wowhead) | `i-external` | ↗ | not used in game (there's no browser) | — | — |
| **filter** | Filters, if the app gets a filter panel (phone) | `i-filter` | — | not needed: the addon uses labelled choices | — | — |
| **sort** | Sort (a phone sort menu; column headers keep ▴▾) | `i-sort` | ▴▾ | not needed | — | — |

#### Task and list actions

| Action | Used for today | App icon | Text fallback | Addon texture | Confidence | Addon fallback |
|---|---|---|---|---|---|---|
| **done** | Tick a step, mark done | `i-done` (tick) | ✓ | `Interface\RaidFrame\ReadyCheck-Ready` | High | — |
| **skip** | Skip a step ("click to skip" in the tracker) | `i-skip` | » | `Interface\TimeManager\FFButton` | Low | word "skip" |
| **abandon** | Abandon a quest, or drop a task from the plan | `i-abandon` (circle with a slash) | ⊘ | `Interface\Buttons\UI-GroupLoot-Pass-Up` | High | — |
| **add** | Add: a profession, party member, owned item or alert | `i-add` (+) | + | `Interface\Buttons\UI-PlusButton-Up` | High | — |
| **remove** | Remove saved data: an alert, party member, profession row or owned item | `i-remove` (bin) | — | `Interface\Buttons\UI-MinusButton-Up` | High | — |
| **read** | Mark alerts read | `i-read` (double tick) | ✓✓ | `Interface\RaidFrame\ReadyCheck-Ready` (same as done) | High | — |

#### Navigation

| Action | Used for today | App icon | Text fallback | Addon texture | Confidence | Addon fallback |
|---|---|---|---|---|---|---|
| **expand** | Open a row's details (turns 90° when open) | `i-expand` (chevron) | ▸ / ▾ | `Interface\Buttons\UI-SpellbookIcon-NextPage-Up` | High | — |
| **back** | Back from a detail page | `i-back` (arrow) | ← | `Interface\Buttons\UI-SpellbookIcon-PrevPage-Up` | High | — |
| **close** | Close a panel, drawer or popup | `i-close` (✕) | ✕ | the `UIPanelCloseButton` template (already used) | High | — |
| **more** | Overflow menu (phone) | `i-more` (⋯) | ⋯ | not needed | — | — |

#### Data and the app

| Action | Used for today | App icon | Text fallback | Addon texture | Confidence | Addon fallback |
|---|---|---|---|---|---|---|
| **refresh** | Get the newest data: the top-bar Refresh, "Check for new auction data", "Reload game data" | `i-refresh` | ↻ | `Interface\Buttons\UI-RefreshButton` | High | — |
| **sync** | App and addon exchange data: "Sync now", "Sync with app", "Send to the app", `/wgf sync` | `i-sync` (two arrows) | ⇄ | an own TGA, or drawn by the kit | n/a | word "Sync" |
| **scan** | A live scan at the AH: "Scan now", or Refresh while at the AH | `i-scan` (pulse) | — | `Interface\Icons\INV_Misc_Spyglass_03` | High | — |
| **settings** | Settings and options | `i-settings` (gear) | ⚙︎ | `Interface\Icons\INV_Misc_Gear_01` | High | atlas `QuestLog-icon-setting` (Low) |
| **info** | Info popup (helper text) | `i-info` (ⓘ) | ⓘ | `Interface\FriendsFrame\InformationIcon` | High | `Interface\common\help-i` (High) |
| **party** | Plan for my party; the Party tab | `i-party` | — | `Interface\FriendsFrame\UI-Toast-FriendOnlineIcon` | Medium | word "Party" |
| **import** | Import a character (My Character) | `i-import` | — | app only | — | — |
| **install** | Install or update the addon | `i-install` (box) | — | app only | — | — |
| **folder** | Use this folder | `i-folder` | — | app only | — | — |
| **lock** | Set a password; phone access | `i-lock` | — | app only | — | — |
| **signout** | Sign out all phones | `i-signout` | — | app only | — | — |
| **restart** | Restart the app | `i-restart` | — | app only | — | — |
| **quit** | Quit the app | `i-quit` (power) | ⏻ | app only | — | — |

### 2.3 Status icons (not actions)

| Status | App icon | Text fallback | Addon texture | Confidence | Addon fallback |
|---|---|---|---|---|---|
| **live** (an in-game scan; STATES.md rule 5) | `i-live`, green | ● | `Interface\COMMON\Indicator-Green` | Medium | green word "live" |
| **not live / stale** | `i-stale`, amber | — | `Interface\COMMON\Indicator-Yellow` | Medium | amber word "not live" |
| **warning** | `i-warning`, amber | ⚠︎ | `Interface\DialogFrame\UI-Dialog-Icon-AlertNew` | High | — |
| **error** | `i-error`, red | — | `Interface\RaidFrame\ReadyCheck-NotReady` | High | — |
| **loading** | the existing CSS `.spinner` | — | `Interface\RaidFrame\ReadyCheck-Waiting` | High | — |
| **empty** | `i-empty` (tray), grey | — | none: text only | — | — |
| **time** (cooldown, respawn, sold within, play time, later) | `i-time` (clock) | — | `Interface\Icons\INV_Misc_PocketWatch_01` | High | — |
| **rested** | XP blue text only | — | `Interface\CharacterFrame\UI-StateIcon`, tex coords `0, 0.5, 0, 0.421875` (the player frame's rested icon) | High | the word "rested" |

### 2.4 Checking the addon textures in game

**Quick manual check.** Type these in chat, one at a time:
- A file: `/run print(GetFileIDFromPath("Interface\\Icons\\XP_Icon"))`. A number means the file exists; `nil` means it
  doesn't.
- An atlas: `/run print(C_Texture.GetAtlasInfo("auctionhouse-icon-favorite") ~= nil)`.

Check the Medium and Low rows first:
- `Interface\Minimap\Tracking\Profession`
- `Interface\Icons\XP_Icon`
- `Interface\COMMON\Indicator-Green` and `Interface\COMMON\Indicator-Yellow`
- `Interface\TimeManager\FFButton`
- `Interface\FriendsFrame\UI-Toast-FriendOnlineIcon`
- `Interface\ChatFrame\UI-ChatIcon-Chat-Up`
- the atlases `auctionhouse-icon-favorite`, `auctionhouse-icon-favorite-off`, `communities-icon-notification`,
  `Waypoint-MapPin-Tracked` and `QuestLog-icon-setting`

**The kit's own check** runs once at load and quietly uses the fallback for anything missing:

```lua
-- UI.lua (kit). One table drives every icon in the addon.
ns.ICONS = {
  buy      = { file = "Interface\\Icons\\INV_Misc_Bag_10", word = "Buy" },
  watch    = { atlas = "auctionhouse-icon-favorite", file = "Interface\\TargetingFrame\\UI-RaidTargetingIcon_1" },
  rested   = { file = "Interface\\CharacterFrame\\UI-StateIcon", coords = { 0, 0.5, 0, 0.421875 } },
  -- ... one entry per row of 2.2 and 2.3
}
local function has(spec)
  if spec.atlas and C_Texture and C_Texture.GetAtlasInfo(spec.atlas) then return "atlas" end
  if spec.file and (not GetFileIDFromPath or GetFileIDFromPath(spec.file)) then return "file" end
end
-- At ADDON_LOADED: spec.use = has(spec). When nil, the icon shows spec.word as text instead
-- (or Interface\Icons\INV_Misc_QuestionMark when there's no room for a word).
```

An optional extra: `/wgf icons` could open a sheet showing every icon with its name, for checking after a game patch.
That's a new command, so it's listed under 5.3.

### 2.5 The app's icon sprite

Paste this once, right after `<body>` in `web/index.html`. Use an icon with `<svg class="i"><use href="#i-NAME"/></svg>`
(CSS in 4.1). Every icon was rendered at 16 px and 32 px on the app's background to check that it reads.

```html
<svg width="0" height="0" style="position:absolute" aria-hidden="true">
<symbol id="i-buy" viewBox="0 0 16 16"><path d="M3 6h10l-1 7.5H4z"/><path d="M6 6V4.5a2 2 0 0 1 4 0V6"/></symbol>
<symbol id="i-post" viewBox="0 0 16 16"><path d="M2.5 8.5V2.5h6l5 5-6 6z"/><circle cx="5.5" cy="5.5" r="1"/></symbol>
<symbol id="i-vendor" viewBox="0 0 16 16"><path d="M2 6.5 3.5 3h9L14 6.5"/><path d="M2 6.5h12"/><path d="M3 6.5v7h10v-7"/><path d="M6.5 13.5V10h3v3.5"/></symbol>
<symbol id="i-craft" viewBox="0 0 16 16"><path d="M8.5 2.5l5 5-2 2-5-5z"/><path d="M7.5 6.5 2.5 11.5l2 2 5-5"/></symbol>
<symbol id="i-gather" viewBox="0 0 16 16"><path d="M2.5 6C5 3 9.5 2 13.5 4"/><path d="M8 4.2 12.5 13.5"/></symbol>
<symbol id="i-farm" viewBox="0 0 16 16"><path d="M13.5 2.5v2.3L7.3 11 5 8.7l6.2-6.2z"/><path d="M3.3 7.8l4.9 4.9"/><path d="M5.6 10.4 2.5 13.5"/></symbol>
<symbol id="i-disenchant" viewBox="0 0 16 16"><path d="M8 1.5v3M8 11.5v3M1.5 8h3M11.5 8h3"/><path d="M3.5 3.5l2 2M10.5 10.5l2 2M12.5 3.5l-2 2M5.5 10.5l-2 2"/></symbol>
<symbol id="i-xp" viewBox="0 0 16 16"><path d="M4 8.5l4-4 4 4"/><path d="M4 12.5l4-4 4 4"/></symbol>
<symbol id="i-learn" viewBox="0 0 16 16"><path d="M8 4.5C6.5 3.3 4.5 3 2 3v9.5c2.5 0 4.5.3 6 1.5 1.5-1.2 3.5-1.5 6-1.5V3c-2.5 0-4.5.3-6 1.5z"/><path d="M8 4.5V14"/></symbol>
<symbol id="i-quest" viewBox="0 0 16 16"><path d="M8 2.5v7" stroke-width="2.5"/><path d="M8 13.2v.1" stroke-width="2.8"/></symbol>
<symbol id="i-gold" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><circle cx="8" cy="8" r="3.5"/></symbol>
<symbol id="i-chart" viewBox="0 0 16 16"><path d="M5 2v12"/><rect x="3.5" y="5" width="3" height="5" rx=".5"/><path d="M11 3v9"/><rect x="9.5" y="5.5" width="3" height="4" rx=".5"/></symbol>
<symbol id="i-watch" viewBox="0 0 16 16"><path d="M8 1.8l1.9 3.9 4.3.6-3.1 3 .7 4.3L8 11.6l-3.8 2 .7-4.3-3.1-3 4.3-.6z"/></symbol>
<symbol id="i-alert" viewBox="0 0 16 16"><path d="M4 11V7.5a4 4 0 0 1 8 0V11l1.2 1.5H2.8z"/><path d="M6.5 14a1.6 1.6 0 0 0 3 0"/></symbol>
<symbol id="i-track" viewBox="0 0 16 16"><circle cx="8" cy="8" r="4.5"/><path d="M8 1v3M8 12v3M1 8h3M12 8h3"/></symbol>
<symbol id="i-pin" viewBox="0 0 16 16"><path d="M8 14.5s4.5-4.3 4.5-8a4.5 4.5 0 0 0-9 0c0 3.7 4.5 8 4.5 8z"/><circle cx="8" cy="6.5" r="1.6"/></symbol>
<symbol id="i-share" viewBox="0 0 16 16"><path d="M2.5 3.5h11v7.5H7.5L4.5 13.5v-2.5h-2z"/></symbol>
<symbol id="i-search" viewBox="0 0 16 16"><circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5 14 14"/></symbol>
<symbol id="i-external" viewBox="0 0 16 16"><path d="M9 2.5h4.5V7"/><path d="M13.5 2.5 7.5 8.5"/><path d="M12 9.5v4H2.5V4h4"/></symbol>
<symbol id="i-filter" viewBox="0 0 16 16"><path d="M2 3h12L9.5 8.5V13l-3 1.5v-6z"/></symbol>
<symbol id="i-sort" viewBox="0 0 16 16"><path d="M5 3v10M2.5 10.5 5 13l2.5-2.5"/><path d="M11 13V3M8.5 5.5 11 3l2.5 2.5"/></symbol>
<symbol id="i-done" viewBox="0 0 16 16"><path d="M3 8.5l3 3 7-7"/></symbol>
<symbol id="i-skip" viewBox="0 0 16 16"><path d="M3.5 3.5 9 8l-5.5 4.5z"/><path d="M12 3.5v9"/></symbol>
<symbol id="i-abandon" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M3.8 3.8l8.4 8.4"/></symbol>
<symbol id="i-add" viewBox="0 0 16 16"><path d="M8 3v10M3 8h10"/></symbol>
<symbol id="i-remove" viewBox="0 0 16 16"><path d="M2.5 4.5h11"/><path d="M6.5 4.5V2.8h3v1.7"/><path d="M4 4.5l.8 9h6.4l.8-9"/></symbol>
<symbol id="i-read" viewBox="0 0 16 16"><path d="M1.5 8.5l3 3 6.5-6.5"/><path d="M7.5 11.5 14 5"/></symbol>
<symbol id="i-expand" viewBox="0 0 16 16"><path d="M6 3.5 10.5 8 6 12.5"/></symbol>
<symbol id="i-back" viewBox="0 0 16 16"><path d="M13 8H3"/><path d="M7 4 3 8l4 4"/></symbol>
<symbol id="i-close" viewBox="0 0 16 16"><path d="M4 4l8 8M12 4l-8 8"/></symbol>
<symbol id="i-more" viewBox="0 0 16 16"><path d="M3.5 8h.1M8 8h.1M12.5 8h.1" stroke-width="2.4"/></symbol>
<symbol id="i-refresh" viewBox="0 0 16 16"><path d="M13 8a5 5 0 1 1-1.6-3.7"/><path d="M13.2 2.5v3h-3"/></symbol>
<symbol id="i-sync" viewBox="0 0 16 16"><path d="M2.5 5.5h10.5L10.5 3"/><path d="M13.5 10.5H3l2.5 2.5"/></symbol>
<symbol id="i-scan" viewBox="0 0 16 16"><path d="M1.5 8.5h3l1.5-4.5 3 8 1.5-3.5h4"/></symbol>
<symbol id="i-settings" viewBox="0 0 16 16"><path d="M12.8 6.7 L14.8 6.9 L14.8 9.1 L12.8 9.3 L12.3 10.5 L13.6 12.1 L12.1 13.6 L10.5 12.3 L9.3 12.8 L9.1 14.8 L6.9 14.8 L6.7 12.8 L5.5 12.3 L3.9 13.6 L2.4 12.1 L3.7 10.5 L3.2 9.3 L1.2 9.1 L1.2 6.9 L3.2 6.7 L3.7 5.5 L2.4 3.9 L3.9 2.4 L5.5 3.7 L6.7 3.2 L6.9 1.2 L9.1 1.2 L9.3 3.2 L10.5 3.7 L12.1 2.4 L13.6 3.9 L12.3 5.5Z"/><circle cx="8" cy="8" r="2"/></symbol>
<symbol id="i-info" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.5"/><path d="M8 7.3v4"/><path d="M8 4.7v.1" stroke-width="2"/></symbol>
<symbol id="i-party" viewBox="0 0 16 16"><circle cx="6" cy="5.5" r="2.2"/><path d="M2 13.5a4 4 0 0 1 8 0"/><circle cx="11.5" cy="6" r="1.7"/><path d="M10.5 9.6a3.2 3.2 0 0 1 4 3.4"/></symbol>
<symbol id="i-import" viewBox="0 0 16 16"><path d="M8 2.5v8M4.5 7 8 10.5 11.5 7"/><path d="M2.5 13.5h11"/></symbol>
<symbol id="i-install" viewBox="0 0 16 16"><path d="M2.5 5 8 2.5 13.5 5v6L8 13.5 2.5 11z"/><path d="M2.5 5 8 7.5 13.5 5M8 7.5v6"/></symbol>
<symbol id="i-folder" viewBox="0 0 16 16"><path d="M2 4.5h4l1.5 1.5H14v7H2z"/></symbol>
<symbol id="i-lock" viewBox="0 0 16 16"><rect x="3.5" y="7" width="9" height="6.5" rx="1"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2"/></symbol>
<symbol id="i-signout" viewBox="0 0 16 16"><path d="M6 2.5H3v11h3"/><path d="M10 5l3 3-3 3M13 8H6"/></symbol>
<symbol id="i-restart" viewBox="0 0 16 16"><path d="M3 8a5 5 0 1 0 1.6-3.7"/><path d="M2.8 2.5v3h3"/></symbol>
<symbol id="i-quit" viewBox="0 0 16 16"><path d="M8 2v6"/><path d="M4.6 4.4a5 5 0 1 0 6.8 0"/></symbol>
<symbol id="i-live" viewBox="0 0 16 16"><circle cx="8" cy="8" r="2" fill="currentColor"/><path d="M4.5 4.5a5 5 0 0 0 0 7M11.5 4.5a5 5 0 0 1 0 7"/></symbol>
<symbol id="i-stale" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M8 4.5V8l2.5 1.5"/><path d="M1.5 1.5 14.5 14.5"/></symbol>
<symbol id="i-warning" viewBox="0 0 16 16"><path d="M8 2 14.5 13.5h-13z"/><path d="M8 6.5v3.5"/><path d="M8 12v.1" stroke-width="2"/></symbol>
<symbol id="i-error" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.5"/><path d="M5.5 5.5l5 5M10.5 5.5l-5 5"/></symbol>
<symbol id="i-empty" viewBox="0 0 16 16"><path d="M2 9.5 4 3.5h8l2 6"/><path d="M2 9.5v4h12v-4h-3.5l-1 1.5h-3l-1-1.5z"/></symbol>
<symbol id="i-time" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M8 4.5V8l2.5 1.5"/></symbol>
</svg>
```

---

## 3. Shared tokens: colour, type, spacing

### 3.1 Tones: what a colour means

Each tone has **one meaning**, in both the app and the addon.

| Tone | Means | App (CSS variable) | Addon (`ns.TONE`) | Replaces |
|---|---|---|---|---|
| **positive** | proven, gain, live, buy pattern, done | `--pos: #4ade80` (background `--pos-bg: #0f2a1a`) | `40ff40` | `--up`, `.sig.buy`, `.ok`, the addon's greens |
| **negative** | loss, gone, error, danger buttons | `--neg: #f87171` (`--neg-bg: #2f1212`) | `ff6060` | `--down`, `.error`, and red for sell patterns |
| **caution** | unproven, likely gone, warnings, not live, sell pattern | `--caution: #fbbf24` (`--caution-bg: #2a1f08`) | `ff9933` | `--warn`, `.tag.warn`, `.stale-banner`, `.warning` |
| **info** | XP, rested, "new", notices | `--info: #93c5fd` (`--info-bg: #10213a`) | `9fd0ff` | `--info: #60a5fa`, `.sig.info` |
| **neutral** | categories, info-type patterns, secondary text, things that come later | `--muted: #8a909c` (`--neutral-bg: #1f232b`) | `aaaaaa` | the colours on `.tag.vendor`, `.ah`, `.craft`, `.own` |
| **accent** | brand, the selected tab and option, the primary button, "on it" | `--accent: #e8b923` | `ffd100` (the game's heading gold, `NORMAL_FONT_COLOR`) | — |

The addon values are the ones STATES.md section 2.1 rule 4 already uses, so the two documents agree.

**Rules**
- Colour never carries a meaning on its own: there's always a word or an icon too.
- Categories (vendor, AH, craft, yours) are neutral. Colour is kept for judgements.
- No hex codes in the tab files. The app uses the variables; the addon uses `ns.TONE` and `ns.Badge`.

### 3.2 Domain colours

| Set | App | Addon | Note |
|---|---|---|---|
| **Money** | Digits in the text colour; the g / s / c letters `#ffd700` / `#c7c7cf` / `#eda55f`; negatives use "−" | The same letter colours (already in `Core.lua`); negatives use "-" (the game font may not have "−") | One format. The rule for hiding silver is in 5.3. |
| **Item quality** | Keep the app's tuned colours (they read better on the dark web background) | The game's own: `ITEM_QUALITY_COLORS` / `C_Item.GetItemQualityColor` | Item names are always quality-coloured, in both. |
| **Skill-up** (crafting and gathering) | `#ff8040` `#ffff00` `#40bf40` `#808080` | the same | Blizzard's values, so the colours match what the trainer and crafting windows show. |
| **Ease** (enemies) | Easy `#4ade80`, Fair `#facc15`, Hard `#fb923c`, Very hard `#f87171`, Boss `#c084fc` | Keep `ns.EASE_COLOR` (`40ff40` `ffff40` `ff9933` `ff4040` `c070ff`) | Follows the game's enemy-difficulty colours. The app moves to match the addon. |
| **Auction houses** | Horde `#fb923c`, Alliance `#38bdf8`, Blackwater `#f472b6` | the same, by faction | The addon chart switches from "mine / other / Blackwater" colours to these. |
| **Chart lines** | Paid `#34d399` dashed; Cheapest `#94a3b8` dotted; averages and moving averages `#60a5fa` and `#c084fc`; candles up `#22c55e`, down `#ef4444` | Paid green, Cheapest slate, Average purple | The candle colours are chart-only (the usual market convention). |
| **Map** | — | Keep: route cyan, lift purple, no-walk part caution | — |

### 3.3 Type

**App:** seven sizes replace the fourteen in use.

| Token | Size | Used for | Replaces |
|---|---|---|---|
| `--fs-xs` | 11 px | badges, captions, `.seg-label`, stat labels | 10, 11, 11.5 |
| `--fs-sm` | 12 px | sub lines, meta lines, secondary text | 12, 12.5 |
| `--fs-md` | 13 px | tables, controls, buttons | 13 |
| `--fs-base` | 14 px | body text | 14, 15 |
| `--fs-lg` | 16 px | section header (`h3`) | 16, 17, 18 |
| `--fs-xl` | 20 px | page title (`h2`) | 20, 22 |
| `--fs-stat` | 28 px | stat tile numbers | 28 |

Add `font-variant-numeric: tabular-nums` on number cells so columns line up.

**Addon:** one font object per role.

| Role | Font object |
|---|---|
| Window title | GameFontNormalLarge |
| Section header | GameFontNormal (gold) |
| Body, row title | GameFontHighlight (white) |
| Secondary, row sub line | GameFontHighlightSmall |
| Muted text, meta lines | GameFontDisableSmall |
| Captions, badges, tab labels | GameFontNormalSmall |

### 3.4 Spacing

- **Scale:** 4 / 8 / 12 / 16 / 24 px. In the app these are `--sp-1` … `--sp-5`; in the addon, `ns.SP = { 4, 8, 12, 16, 24 }`.
- **Addon sizes:**
  - control rows are 22 px tall, with 4 px between them;
  - a section header is 24 px;
  - list rows are 38 px (two lines) or 22 px (one line);
  - icons are 14 px inside text, 16 px in buttons and 20 px in headers.
- **Button widths** come from the text width plus 2 × 12 px padding, not from hand-picked numbers.

---

## 4. The kit: app and addon, one to one

### 4.0 The map

| Component | App (CSS class / JS helper) | Addon (`UI.lua`) |
|---|---|---|
| Icon | `<svg class="i"><use href="#i-NAME"/></svg>`; `icon(name, cls)` | `ns.SetIcon(texture, name)`; `ns.IconText(name, size)` for icons inside text |
| Button | `.btn` with `.primary`, `.ghost` or `.danger` (none means secondary), and `.small`; `button(label, {kind, icon})` | `ns.Button(parent, text, w, onClick, opts)` with `opts.kind = "primary" \| "secondary" \| "ghost" \| "danger"` and `opts.icon` |
| Icon button | `.icon-btn` with `aria-label` and `title`; `iconButton(action, label, attrs)` | `ns.IconButton(parent, action, tip, onClick)` |
| Toggle (view filter) | `.btn.toggle[aria-pressed]` | `ns.ToggleButton(parent, label, get, set, tip)` |
| Switch (saved setting) | `.switch` (exists) | `ns.Switch(parent, label, get, set, tip)` |
| Choice | `.seg` with `.seg-label`; `.chips` for view pickers that wrap | `ns.Choice(parent, caption, options, get, set, w, opts)`, `opts.look = "seg" \| "chips"` |
| Badge | `.badge.KIND`; `badge(kind, text)` | `ns.Badge(kind, text)`, which returns a string |
| Section header | `.section-head`; `sectionHead({icon, title, help, meta, actions})` | `ns.SectionHeader(parent, text, opts)` |
| Info popup | `.info` button with a `[popover].info-pop`; `infoButton(id, title, html)` | `ns.InfoButton(parent, title, getLines)` |
| List row | `.row-item` for lists; table rows through `table()` | `ns.List` item fields: `icon`, `left`, `sub`, `right`, `badges`, `actions`, `tip`, `onClick` |
| Toolbar | `.toolbar`, `.toolbar-group` | `ns.Toolbar(parent)` with `:Add(widget)`, `:Layout()` and `.bottom` |
| State panel | `.state.KIND`, `.state.inline`; `ui.state(el, kind, opts)` | `ns.State(parent, opts)` with `:Set(kind, title, body, actionLabel, onAction)`; `List:Set(items, stateTable)` |
| Tabs | `.tabs` (exists) | `ns.Tabs(parent, tabs)`, drawn by the kit |
| Chart frame | `.chart-frame` (the drawer) | the `Chart.lua` layout |
| Tooltip footer | the row's action icons (the web has no modifier clicks) | `ns.TipFooter(tooltip, clicks)` |
| Money | `money(c)` | `ns.Money(c)` |
| Tones | `--pos`, `--neg`, `--caution`, `--info`, `--muted`, `--accent` | `ns.TONE.pos` and so on; `ns.Tone(kind, text)` |

The new app helpers can live in a small `web/ui.js` loaded before `app.js`, or at the top of `app.js`.

### 4.1 Icon

App:

```css
.i { width: 16px; height: 16px; flex: none; vertical-align: -3px;
     fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
.i.lg { width: 20px; height: 20px; }
.i.xl { width: 32px; height: 32px; }
.i.fill { fill: currentColor; }        /* the watch star when on */
.i.turn { transform: rotate(90deg); }  /* expand, when open */
```

```js
const icon = (name, cls = '') => `<svg class="i ${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
```

Addon:

```lua
ns.SetIcon(tex, name)        -- SetAtlas, or SetTexture + SetTexCoord; uses the fallback from ns.ICONS (2.4)
ns.IconText(name, size)      -- "|A:atlas:size:size|a" or "|Tfile:size:size|t", for icons inside text and tooltips
```

### 4.2 Buttons

**Rules**
1. **One primary per view** (on Setup, one per card): the thing you came to do.
2. **Secondary** for every other action. **Ghost** for low-weight actions (Cancel, Show more). **Danger** for things
   you can't undo (Remove addon, Sign out all phones, Quit app).
3. **Icon plus word** on primary and secondary buttons when the icon helps you recognise it.
4. **Icon only** just for: watch, alert, chart, track, share, remove, close, back, info, expand and more. These always
   have a tooltip.
5. **A toggle shows its state by looking pressed**, never by changing its label.

App:

```html
<button class="btn primary">${icon('refresh')}Refresh</button>
<button class="btn">${icon('sync')}Sync now</button>
<button class="btn ghost">Cancel</button>
<button class="btn danger">${icon('remove')}Remove addon</button>
<button class="icon-btn" title="Watch" aria-label="Watch">${icon('watch')}</button>
<button class="btn toggle" aria-pressed="false">Unproven prices</button>
```

| Class | Look |
|---|---|
| `.btn` | `--bg3` fill, 1 px `--line` border, text colour, `--fs-md`, padding 6 × 12, radius 6, 30 px tall, 6 px gap between icon and text |
| `.btn.primary` | accent fill, `--accent-ink` text (exists) |
| `.btn.ghost` | no fill, no border, muted text, **the same size as `.btn`** (fixes D3) |
| `.btn.danger` | no fill, 1 px `--neg` border, `--neg` text; hover fills with `--neg-bg` |
| `.btn.small` | `--fs-sm`, padding 3 × 8, 24 px tall |
| `.btn.toggle[aria-pressed="true"]` | accent border and text, a faint accent background |
| `.icon-btn` | 28 × 28 (36 × 36 under 700 px wide, for touch); no fill; muted icon. Hover: text colour on `--bg3`. `[aria-pressed="true"]` turns it accent (the watch star also gets `.fill`). |
| `.bell .count` | a small `--neg` dot with the number, at the alert icon's top right |

Addon:

| Kind | How the kit draws it |
|---|---|
| primary | `UIPanelButtonTemplate`, the red Blizzard button. **This is now the only place it's used.** |
| secondary | flat: a `ChatFrameBackground` fill (0.12, 0.12, 0.15), a 1 px border (0.35, 0.35, 0.40) using `BackdropTemplate`, GameFontHighlightSmall; the highlight lightens it |
| ghost | no fill, gold GameFontNormalSmall text, lighter on hover |
| danger | flat, red (`ns.TONE.neg`) text and border |

- `ns.IconButton(parent, action, tip, onClick)` makes a 20 × 20 button with a 16 px icon and the highlight
  `Interface\Buttons\ButtonHilight-Square` (High). Its tooltip is `tip` plus the footer (4.12).
- `:SetPressed(on)` greys the icon out when off and lights it when on.

### 4.3 Choices, toggles and switches

- **Choice (one of a few options).**
  - App: keep `.seg` unchanged; it's the clearest part of the current UI. Keep `.chips` only for view pickers that need
    to wrap.
  - Addon: `ns.Choice` keeps its signature but changes look. The flat buttons sit side by side. The picked one has
    white text and a 2 px accent underline; the others have grey GameFontHighlightSmall text. It reads as one control,
    not a row of separate actions.
  - Addon: `ns.Cycle` stays for long lists (e.g. "Any type"). It shows an `expand` icon turned downwards so it reads as
    a menu, and its tooltip lists the options and says "Right-click: previous".
- **Toggle button (a view filter, on or off).** Use it for Unproven prices, Thin items, Has drops, the chart's line
  toggles, and the auction house toggles on the chart. App: `.btn.toggle` with `aria-pressed`. Addon:
  `ns.ToggleButton`, which gets an accent border and a `done` tick when pressed. **The label never changes.**
- **Switch (a saved setting).**
  - App: `.switch` (exists).
  - Addon: `ns.Switch` replaces the two-button On / Off choices on the Settings page.
- **Checkboxes** appear only inside forms (e.g. "Use my character's gold from the game"), with
  `accent-color: var(--accent)`.

### 4.4 Badges

| Kind | Text | Tone | Icon | Used for |
|---|---|---|---|---|
| `proven` | "proven" | positive | `done` | the price source line (drawer, tooltips), where the contrast matters |
| `unproven` | "unproven" | caution | — | prices from asking prices only (tooltip: "Nobody may buy at this price.") |
| `gone` | "gone" | negative | — | a listing that has sold or been pulled |
| `likely-gone` | "likely gone" | caution | — | the cheap listings are probably gone |
| `warn` | custom: "big share", "binds when picked up", "few recorded kills", "limited by respawns", "needs Enchanting" | caution | `warning` | any one-word warning about a row |
| `new` | "new" | info | — | a new alert hit, a new item, a new addon version |
| `live` | "live" | positive | `live` | checked by an in-game scan |
| `active` | "on it" | accent | — | already in your plan or tracker |
| `buy` / `sell` / `pattern` | the pattern's name, e.g. "Dip", "Low supply", "Death cross" | positive / caution / neutral | — | the Trends and Market pattern columns |
| `later` | "at level 30", "skill 150" | neutral | `time` | things that unlock later |
| `kind` | "vendor", "AH", "craft", "yours", "flip", "cross-AH" | neutral, outlined | — | categories |
| `accept` | "accept" | accent | `quest` | a quest a party member shared |

When a row qualifies for more than two badges, both the app and the addon show the two highest in this order, and the
rest go in the tooltip: gone → likely gone → unproven → warn → active → live → new → later → kind.

App:

```html
<span class="badge unproven" title="Priced from asking prices: nobody may buy at it.">unproven</span>
<span class="badge live">${icon('live')}live</span>
```

```css
.badge { display: inline-flex; align-items: center; gap: 3px; font-size: var(--fs-xs); font-weight: 600;
         padding: 1px 6px; border-radius: 4px; border: 1px solid transparent; white-space: nowrap; }
.badge.unproven, .badge.likely-gone, .badge.warn, .badge.sell { color: var(--caution); background: var(--caution-bg); }
/* …one line per tone; .badge.kind = muted text, transparent background, --line border */
```

Keep `.tag` and `.sig` working as aliases until every caller has moved over.

Addon:

```lua
ns.Badge("unproven")              --> "|cffff9933unproven|r"
ns.Badge("warn", "big share")     --> "|cffff9933big share|r"
ns.Badge("live")                  --> "|cff40ff40" .. ns.IconText("live", 12) .. "live|r"
```

### 4.5 Section header

This is the Gathering tab's pattern, made into a component.

App:

```html
<section class="card">
  <header class="section-head">
    <svg class="i lg" aria-hidden="true"><use href="#i-gather"/></svg>   <!-- optional -->
    <h3>Best routes for gold</h3>
    <button class="info" popovertarget="help-routes" aria-label="About: Best routes for gold">${icon('info')}</button>
    <span class="section-meta">12 routes · prices at 14:00</span>
    <div class="section-actions"><!-- secondary or icon buttons --></div>
  </header>
  <div popover id="help-routes" class="info-pop"><h4>Best routes for gold</h4><p>…</p></div>
  <!-- content -->
</section>
```

- `.section-head` is a flex row with 8 px gaps. The title is `--fs-lg`; the meta is `--fs-sm` muted; the actions sit
  on the right.
- The page header (`.panel-head`) uses the same pattern with an `h2`. Its grey paragraph moves into the page's info
  popup.

Addon:

```lua
local head = ns.SectionHeader(parent, "Best routes for gold", {
  icon = "gather",                          -- optional
  help = { "Each route is a loop through one zone's best spots.", "…" },   -- adds an info button
  meta = "12 routes · prices at 14:00",
})
head:SetMeta(text)                          -- update the grey meta line
head:SetActions(btn1, btn2)                 -- right-aligned icon or secondary buttons
-- 24 px tall: GameFontNormal title, GameFontDisableSmall meta, a 1 px divider (0.3, 0.3, 0.35) underneath.
-- Anchor the next content to head:GetBottom (head.bottom).
```

### 4.6 Info popup

This is where helper text goes (R18).

**App**
- A `.info` button (a 16 px muted icon that turns accent on hover) sits next to the heading.
- It uses the browser's built-in `popover`: click or tap opens it; clicking outside or pressing Esc closes it. No
  script is needed, and it works on phones, unlike `title=`.
- By default a popover opens in the middle of the screen. This small positioner puts it under its button:

```js
document.addEventListener('toggle', (e) => {
  const pop = e.target;
  if (!pop.matches?.('.info-pop') || e.newState !== 'open') return;
  const btn = document.querySelector(`[popovertarget="${pop.id}"]`);
  if (!btn) return;
  const r = btn.getBoundingClientRect(), w = Math.min(360, innerWidth - 16);
  Object.assign(pop.style, { position: 'fixed', margin: '0', width: `${w}px`,
    left: `${Math.max(8, Math.min(r.left, innerWidth - w - 8))}px`, top: `${r.bottom + 6}px` });
}, true);   // capture: 'toggle' doesn't bubble
```

`.info-pop` style: `--bg2` background, 1 px `--line` border, radius 8, padding 12 × 14, `--fs-sm` text, at most
360 px wide, and a bold `h4` title in normal case.

**What moves into popups**
- every `.panel-head p.muted` paragraph;
- the "Ranked by …" and "Unproven gear is never included…" lines on Plan;
- the long column-header `title=` texts (the column gets a small info button);
- Trends' "What do the patterns mean?" fold;
- the Gathering notes;
- Forever's crate explanation;
- Setup's "How it works" and the phone-access steps (the steps stay visible while the switch is off and you're
  setting it up).

**What stays visible**
- the data;
- one meta line per section (counts, times);
- state panels;
- anything you need in order to act right now.

**What stays as `title=`**: only the short names of icon buttons.

**Addon**

```lua
ns.InfoButton(parent, title, getLines)   -- 16 x 16, the info icon
-- Hover: GameTooltip with the title (gold) and getLines() (white, wrapped).
-- Click: pins the same text in a small ns.Panel (280 wide) next to the button, until you click the icon again,
--        press its close button or Esc.
```

This replaces the `ns.Hint` lines and the invisible hover tips on page headers. `ns.HoverTip` stays for rows.

### 4.7 List rows

**App: lists that aren't tables** (party members, professions, owned items, alerts, drops, trainers):

```html
<div class="row-item">
  <svg class="i row-icon"><use href="#i-quest"/></svg>
  <div class="row-main"><span class="row-title">Copper Ore</span><span class="row-sub">Buy 20 at 12s, relist at 18s</span></div>
  <div class="row-badges"><span class="badge unproven">unproven</span></div>
  <div class="row-value">…money…</div>
  <div class="row-actions">${iconButton('chart','Price chart')}${iconButton('remove','Remove')}</div>
</div>
```

**App: tables** (`table()`):
- The name column comes first, with the quality colour and an optional icon.
- Numbers are right-aligned at `--fs-md` with tabular figures.
- At most two badges follow the name.
- The last cell holds the row's icon buttons (track, watch, chart …).
  - On desktop they show when you hover the row; on touch screens they always show.
  - Their column has a fixed width, so it never jumps.
- The expand chevron is the first cell.

**Addon: new `ns.List` item fields.** They're additive, so the old fields keep working:

```lua
{ icon    = "quest",                    -- a kit icon name, or an item icon file ID (16 px, at the left)
  left    = "Copper Ore",               -- the title (quality-coloured through ns.ItemName)
  sub     = "Buy 20 at 12s, relist at 18s",
  right   = ns.Money(4250),
  badges  = { "unproven", { "warn", "big share" } },   -- up to two shown, the rest in the tooltip
  actions = { { "chart", "Price chart", openChart }, { "share", "Share with party", share } },
  tip     = function() return lines end,
  onClick = openDetail }
```

Row actions show on hover at the row's right edge, over the `right` text, which fades while they're up. That gives the
actions that are now hidden behind modifier clicks a visible home. The modifier clicks keep working as shortcuts.

### 4.8 State panel

Every state in STATES.md maps to one of seven kinds. STATES.md owns the wording; the kit owns the look.

| Kind | Icon | Tone | STATES.md IDs |
|---|---|---|---|
| `setup` | `settings` (`lock` for PHONE_READ_ONLY) | accent | FIRST_RUN, SAMPLE_DATA, NO_CHARACTER, ADDON_NO_WOW, ADDON_NOT_INSTALLED, ADDON_RESTART, ADDON_UPDATE, ADDON_SILENT, NO_APP_DATA, NEEDS_NEWER_APP, OTHER_CHARACTER, NO_PROFESSION, PHONE_READ_ONLY |
| `loading` | spinner | caution ("waiting", STATES.md 2.1) | LOADING, FIRST_DOWNLOAD, SCAN_COOLDOWN |
| `empty` | `empty` | neutral | EMPTY, NO_SNAPSHOT, NO_GROUP, MEMBER_UNKNOWN |
| `filtered` | `search` | neutral | FILTERED, PAST_RANGE |
| `stale` | `stale` | caution | STALE, AWAY_FROM_AH |
| `partial` | `warning` | caution | PARTIAL |
| `error` | `error` | negative | ERR_SERVER, ERR_KEY, ERR_BLIZZARD, ERR_FOREVERDB, ERR_UNEXPECTED |

**App**

```html
<div class="state empty" role="status">
  <svg class="i xl"><use href="#i-empty"/></svg>
  <div class="state-text">
    <strong class="state-title">No flips right now</strong>
    <p class="state-body">Nothing on your auction house is priced far enough under the rest.</p>
  </div>
  <button class="btn primary">Show unproven</button>
  <details class="state-details"><summary>Details</summary>…</details>  <!-- optional -->
</div>
```

```js
ui.state(el, 'empty', { title, body, action: { label, onClick } /* or { label, tab, card } */, details });
```

- `.state` is the block form: it sits in the table's place, centred, with the icon in the tone colour.
- `.state.inline` is a one-line banner. It's used for global states under the tabs and replaces both `.stale-banner`
  and `#warnings .warning`.
- If several global states apply, they stack as inline banners. On a phone they collapse into one line with a count
  and "Details".

**Addon**

```lua
local st = ns.State(parent)                    -- fills the list area: 32 px icon, GameFontNormal title,
st:Set("empty", "No flips right now",          -- GameFontHighlightSmall body (wraps), one secondary button,
       "Nothing is priced far enough under the rest.",   -- or a command line in GameFontNormalSmall
       'Try "Unproven prices"', nil)
page.list:Set({}, { kind = "empty", title = "...", body = "...", action = "...", onAction = fn })
-- List:Set still accepts a plain string; a table shows the State panel instead.
local hs = ns.State(header, { inline = true }) -- one line in the window header, for global states (STATES.md rule 2)
```

### 4.9 Tabs

- **App:** keep `.tabs`. Under 700 px wide, add a fade at the right edge of the strip so it's clear it scrolls.
- **Addon:** `ns.Tabs(parent, tabs)` draws flat tabs, not buttons:
  - GameFontNormalSmall labels;
  - a 2 px gold underline under the selected tab;
  - no button frame, so tabs no longer look like actions.

  In the small font the nine labels fit in 62 px each, which fixes the squeeze at the minimum width.
- **Settings** gets the `settings` icon in front of its label in both the app and the addon.

### 4.10 Toolbar

- **App:** `.toolbar` is a flex row that wraps, with gaps of 8 px between rows and 16 px between groups. A
  `.toolbar-group` (a caption plus its control) never breaks in the middle. The page header's `.row` becomes a toolbar.
- **Addon:** `ns.Toolbar(parent)`.
  - `:Add(widget)` adds controls in reading order.
  - `:Layout()` runs whenever the size changes. It places controls left to right and wraps to a new 26 px line when
    the next one doesn't fit.
  - `toolbar.bottom` is where the first section or list goes.

  This replaces the hand-placed TOPLEFT and TOPRIGHT offsets and the different list positions, and fixes D4.

### 4.11 Chart frame

The app drawer and the addon's chart window use the same order, labels and colours:

1. **Header:** the item's icon and its quality-coloured name, and below them the item kind and the data range. On the
   right are icon buttons: `watch`, `alert`, `close`. (In the addon, "Search AH" becomes a `buy` secondary button with
   the label "Find at AH".)
2. **Verdict:** "Where to sell" in its tone colour, with the price-source badge (`proven` or `unproven`).
3. **Controls, as a toolbar:**
   - **Auction house:** Horde AH / Alliance AH / Blackwater, each with its colour swatch;
   - **Range:** 24h / 3 days / 7 days / 30 days / All (in the app, the global Date range bar does this job);
   - **Candle:** 1H / 6H / 1D (app only).
4. **Lines:** Paid, Cheapest, Average, plus Moving averages in the app. Each is a small toggle button with its line's
   swatch, so the legend *is* the switch. These replace the app's "Moving averages" and "Cheapest" checkboxes and the
   separate legend line.
5. **Plot**, then **volume bars** with **Volume: Sold | Listed**.
6. **Sections below**, each with a section header: Alerts for this item, Listings, Time of day.

How the app and the addon pick and compare auction houses differs today. Choosing one way is in 5.3.

### 4.12 Tooltip footer: modifier clicks

- **Addon:** the last lines of every row tooltip list the clicks, in grey, always in this order and wording:
  - "Click: …"
  - "Alt-click: price chart"
  - "Shift-click: …"
  - "Right-click: …"

  `ns.TipFooter(GameTooltip, { click = "open", shift = "share with party" })` adds them.
- **App:** the web has no modifier clicks. The same actions are the row's icon buttons.

### 4.13 Rules for using the kit

1. Views use only kit parts. The tab files have no inline colour codes or hex values.
2. One primary button per view.
3. Every view follows the same order:
   - a page header (title plus info popup);
   - a toolbar;
   - sections (header plus content);
   - a state panel in place of the content when needed.
4. Helper text lives in info popups. The visible text is the data, one meta line per section, or a state.
5. Every action uses its icon from 2.2. Every icon-only button has a tooltip.
6. Colour is never the only signal.
7. To add a new icon, add it to the table in 2.2 first, then to the sprite and `ns.ICONS`.

---

## 5. Changes per screen

Changes marked **(OK?)** change behaviour, not just looks. They're collected in 5.3.

### 5.1 App

**Top bar and global chrome**
- Replace the bell emoji with the `alert` icon button and its count dot.
- Make Refresh a secondary button with the `refresh` icon.
- Keep the context line (ruleset · faction · gold · professions); show the gold with `money()`.
- Make the data bar a toolbar:
  - "Prices pulled from …" becomes a short meta line ("2 Dec – 5 Dec · newest 2 h ago");
  - the per-house snapshot counts move into an info popup.
- Merge the not-live banner and the warnings into `.state.inline` banners (`stale` and `setup`), each with one action
  button: Open Setup. On a phone they collapse to one line.

**Plan**
- Fix D2.
- **Sections:** "Summary" (stat tiles), "Tasks" (the table), "How your quests went" (today's long "Your in-game quests
  so far…" line, as a section with meta).
- **Popups:** the header paragraph, "Ranked by …" and "Unproven gear is never included…" go into the header's and the
  Tasks section's info popups.
- **Toolbar:** "Include unproven" becomes the **Unproven prices** toggle. "101 of 120 tasks backed by real sales"
  becomes the Tasks meta.
- **Stat tiles:** labels at `--fs-xs` in muted capitals, values at `--fs-stat`. Each tile gets a small icon: `buy`
  (Spend), `gold` (Expected profit), `time` (Play time, All sold within).
- **Rows:**
  - the task kind becomes a neutral `kind` badge;
  - "Track in game" becomes a `track` icon button;
  - the "unproven" tag becomes a badge.

**Crafting**
- **Sections:** "Profitable now" (the table) and "Coming up", if both appear on the page.
- **Popups:** the header paragraph goes into the page popup. The long "62 recipes available … Skipped: 629 not known …"
  line becomes a meta line ("62 available · 0 profitable") with the breakdown in a popup.
- **Empty state:** an `empty` state panel with one action, "Lower your minimums" (Open My Character → Advanced).
- **Expanded row:**
  - the scales, scroll, hammer and hourglass emoji become `gold`, `learn`, `craft` and `time` icons;
  - "known recipe ✓" becomes a `done` icon with a tooltip.
- **Skill dots:** Blizzard's skill-up colours (3.2).

**Gathering** (the model)
- **Toolbar:** "Plan for" stays.
- **Meta line:** the round pushpin before your location becomes the `pin` icon.
- **Headers:** cards get section headers with info popups. "Best routes for gold" gets the route-loop explanation;
  "Coming up" and "Where to train" get the `learn` icon.
- **Notes:** the bottom notes paragraph moves into the page's info popup, and the circle emoji become `.dot`s (D5).

**Farming** (Gold, XP, Quests)
- D1 is already fixed in the working tree.
- **Toolbar:** **Goal: Gold / XP / Quests** and **At level**.
- **Meta:** "Level 35 · kill speed: …" becomes the meta line; the long version goes in a popup.
- **Ease badges:** they use the shared ease colours (3.2).
- **Rows:** a `track` icon button.
- **XP:** XP numbers are info blue, with the `xp` icon on the XP/h header.

**Encyclopedia**
- **Toolbar:** Find, Show, Kind, Sort, Levels, At level. They wrap; nothing overlaps.
- **Rows:** expand chevrons.
- **Creature detail:**
  - `track` icon button;
  - the Wowhead link becomes a ghost button with the `external` icon (fixes D3);
  - the pushpin note becomes an info-toned line;
  - the drops table is a section with a header.

**Flips**
- **Sections:** one section "Flips on {house}", with an info popup for "buy the cheap ones, relist just under".
- **Toolbar:** Auction house, Unproven prices, Filter.
- **Rows:**
  - `watch` instead of the ☆ text;
  - `likely-gone` and `unproven` badges.

**Trends**
- **Header:** the coverage text becomes a meta line.
- **Sections:** "Time of day" (the hour profile card) and "Patterns" (the chips and table).
- **Legend:** "What do the patterns mean?" becomes the Patterns section's info popup.
- **Pattern badges:** buy green, sell amber, info neutral.

**Market**
- **Toolbar:** Auction house, Search.
- **Holidays:** the party-popper line becomes a neutral meta line with the `time` icon.
- **View chips** in the shared order (1.3).
- **Thin items:** "include thin items" becomes a **Thin items** toggle button.
- **Section meta:** "Showing 300 of 7,449" becomes the section meta.
- **Rows:**
  - `watch` icon button;
  - 24h changes carry ↑ / ↓ so they don't rely on colour next to green item names;
  - pattern badges.

**Vendor** (sell to / buy from)
- **Sections:** "Sell to a vendor" and "Buy from a vendor", each with a header and the `vendor` icon.
- **Badges:** the `vendor` / `AH` tags become neutral `kind` badges.

**Cross-AH**
- **Section:** one section with an info popup explaining Blackwater's cut and deposit.
- **Rows:** carry direction as "Horde AH → Blackwater", using the house colours as small swatches.

**Forever**
- **Sections:**
  - "Waylaid Crates → Merchant's Favor": its 3-line explanation goes in the popup, and "Favor buys:" becomes a fold or
    popup;
  - "Disenchanting";
  - "Craftsman's Writs".
- **Badges:** the `AH` / `Craft (…)` tags become neutral `kind` badges.
- **Icons:** `disenchant` and `learn` where they fit.

**My Character**
- **One primary:** Save stays primary; Import becomes secondary with the `import` icon.
- **Section headers:** "Import from the Armory", "Where you trade", "Professions", "What you own", "Advanced". The
  grey sentences move into their popups.
- **Remove:** profession, owned-item and party ✕ buttons become `remove` icon buttons. "+ Add profession" becomes a
  secondary button with the `add` icon.
- **Material search:** the results become `.row-item`s with an `add` action (fixes D3).

**Setup**
- **Primaries:** one per card, e.g. **Save & test** (API key), **Install addon** or **Update addon** (In-game addon).
- **Danger:** Remove addon, Sign out all phones and Quit app become danger buttons. **(OK?)** for adding a confirm step.
- **Icons:**
  - `folder` on Use this folder;
  - `sync` on Sync now;
  - `lock` on Set password;
  - `refresh` on Check for new auction data and Reload game data;
  - `restart` and `quit` on the app buttons.
- **Popups:** "How it works" and the longer card paragraphs move into section info popups.
- **Switches:** they stay. The "On. Starts when you log in…" status line becomes the card's meta line with a `live`
  badge.

**Item drawer**
- Lay it out as the chart frame (4.11):
  - the header gets `watch`, `alert` and `close` icon buttons;
  - the stat tiles keep their place;
  - "Where to sell" becomes the verdict block;
  - the line toggles replace the checkboxes and legend.
- **Alert form:** "Alert me" gets a section header with an info popup ("checked after every new snapshot"). The alert
  kinds use the shared names (1.3).
- **Alert list:** each alert line drops the bell emoji and gets a `remove` icon button.

**Alerts panel**
- A section header "Alerts" with **Mark read** (a ghost button with the `read` icon).
- Each line is a `.row-item` with a `new` badge for unread hits and a `remove` action.

**Login (phone access)**
- The password field and **Sign in** (primary) with the `lock` icon.
- A wrong password shows the `error` state inline.

**Phone layout**
- Icon buttons are 36 × 36.
- Info popups replace every `title=`.
- Row actions are always visible.
- The tab strip has an edge fade.
- Global banners collapse to one line.

### 5.2 Addon

**Main window and header**
- Title, then the inline state line (STATES.md rule 2), then the buttons on the right: **Sync** (`sync`) and, at the AH
  only, **Scan AH** (`scan`). **(OK?)** for splitting Refresh.
- The age line gets the `live` or `stale` indicator.
- Kit-drawn tabs (4.9).
- Every page uses `ns.Toolbar` and anchors its list to `toolbar.bottom` (fixes D4).

**Quests (and the tracker)**
- **Toolbar:** **Rank by**, Plan for, Unproven prices (toggle), Sort by.
- **Section header:** "Your quests" with meta ("6 tasks · checked live 14:02") and an info popup. This replaces the
  bottom hint.
- **Rows:**
  - `quest` icon;
  - badges `active` and `unproven`;
  - actions `chart`, `share` and `abandon`;
  - "not picked" rows dimmed, with the `later` badge.
- **Status line:** becomes the inline state (scanning = loading, "Newer prices are ready" = info).
- **Tracker:**
  - each step gets a `done` icon button and a `skip` action shown on hover;
  - the header gets an `abandon` icon button;
  - "(drag to move)" moves into the tooltip.

**Deals**
- **Views:** the view choice (Flips, Vendor, Cross-AH, Disenchant, From vendor, Crates, Writs) uses the chips look so
  it can wrap to two lines.
- **Toolbar:** **Auction house** (Both / your faction / Blackwater), Unproven prices, Sort by, Find.
- **Section header:** each view gets one, with an info popup holding today's explanation text.
- **Rows:** icons `post`, `vendor`, `disenchant`, `buy`; badges `likely-gone`, `unproven`, `warn` ("big share"),
  `kind` ("fewer left") and `live`.

**Crafting**
- **Toolbar:** Find, **Show:** Craft now / Coming up, Unproven prices, Sort by.
- **Rows:**
  - the skill colour (Blizzard's) as a dot before the name;
  - the station and cooldown become secondary text with the `craft` and `time` icons (no longer gold);
  - "learn it first" and "at skill N" become `later` badges with the `learn` icon.
- **Tooltips:** the explanation lines lose the orange; only real warnings keep caution.

**Gathering**
- **Toolbar:** **Plan for**, then the view choice (Routes / Level up / Coming up / Skinning / Fishing). They wrap
  instead of overlapping (D4).
- **Section header:** one per view, with a meta line and an info popup.
- **Rows:**
  - `gather` icon;
  - "train now" becomes an `active`-toned badge with the `learn` icon;
  - "at level N" becomes a `later` badge;
  - "unproven" and "more than sells" become `unproven` and `warn` badges.

**Farming**
- **Toolbar:** **Goal: Gold / XP / Quests**, At level, Show, Sort by.
- **Rows:**
  - `farm` icon (gold goal) or `xp` icon (XP goal);
  - XP in info blue;
  - badges `warn` ("few recorded", "limited by respawns") and `later`;
  - a `track` action;
  - a `farm` toggle action ("farm as quest"). **(OK?)** for moving this off the plain row click.
- **Popups:** the rested-XP explanation goes into the section info popup.

**Enemies** (tab name, see 5.3)
- **List page:**
  - **Toolbar:** Find, Show, Kind, Type (cycle), **Has drops** (toggle, label fixed), Levels, **At level**.
  - **Rows:** the ease badge (shared colours), elite rank in gold, and `track` and `chart` actions.
- **Detail page:**
  - the header gets a `back` icon button, the name and the rank;
  - actions: **Farm it** (a toggle with the `farm` icon) and `track`;
  - sections: "Model", "Drops", "Where";
  - the note becomes an info-toned line, no longer gold.

**Market**
- **View chips** in the shared order and with the shared names (1.3).
- **Toolbar:** Auction house, Patterns (cycle), **Thin items** (toggle), Find an item.
- **Rows:**
  - the `watch` star replaces `*`;
  - pattern badges with the shared tones (sell = caution, info = neutral);
  - actions `chart`, `watch`, `alert`.
- **Detail page:**
  - the header gets `back`, the name, and the `watch` / `alert` icon buttons;
  - **Find at AH** (secondary, `buy` icon);
  - the sparkline and the verdict.
- **Alert editor:**
  - the shared alert-kind names;
  - **Save alert** is the primary button; **Cancel** is ghost.
- **Alerts view:**
  - rows get a `new` badge for hits;
  - **Mark read** becomes a ghost button with the `read` icon;
  - each row gets a `remove` action.

**Party**
- **Section header:** "Your party", with meta ("3 in your party, 1 not known yet").
- **Toolbar:** Plan for, **Sync** (the `sync` icon replaces "Sync with app").
- **Add form:** "Add by name" uses `add`.
- **Rows:** `party` icon, `remove` action, `accept` badge for shared quests.

**Settings**
- **Pages:** General / Advanced as a choice.
- **Headings:** `heading()` becomes `ns.SectionHeader` with info popups (the help text in the rows moves there).
- **Controls:** On / Off choices become `ns.Switch`.
- **Send to the app (reload):** one secondary button with the `sync` icon, labelled **Sync**.
- **Price chart:** goes in the toolbar flow (fixes D4).

**Chart window**
- Lay it out as the chart frame (4.11).
- House colours by faction (3.2). The cheapest line in slate. "Bars below" becomes **Volume**.
- The book choice "Mine / Other / Blackw." becomes **Auction house** with full names.
- The verdict in tone colours: good positive, bad negative, otherwise neutral (no longer gold).

**AH panel**
- **Scan AH** (`scan`) is the panel's primary button.
- Views Buy / Sell / Deals, with `buy`, `post` and `gold` icons.
- The scan progress becomes the inline loading state.
- "Buying and posting stay your own clicks." moves into an info popup.

**Item tooltip**
- "Live (scanned …)" turns green with the `live` icon.
- "Asking price" gets the `unproven` badge.
- "Your plan" turns accent, no longer orange.
- The footer lines follow 4.12.

**Enemy tooltip:** the ease uses the shared colours and the footer follows 4.12.

**Minimap button, chat messages, map line and pins:** no change. The minimap coin already reads as "the gold app".

### 5.3 Needs your OK (behaviour changes)

| # | Proposal | Why | If you say no |
|---|---|---|---|
| B1 | **Split the addon's Refresh** into **Sync** (reload to pick up the app's data) and **Scan AH** (only shown at the auction house). | Today one button does two different things depending on where you stand. | Keep one button, but swap its icon and tooltip (`sync` away from the AH, `scan` at the AH). |
| B2 | **Give Shift-click one meaning:** share with your party. Watch (Market), track (Enemies) and forget member (Party) become icon buttons. | Shift-click currently means share, watch, track or forget depending on the tab. | Keep the modifier clicks; the tooltip footer (4.12) just lists them. |
| B3 | **A row click in the addon's Farming opens details**, like every other tab. "Farm it" becomes a row action. | Today a plain click makes it a quest, which nothing else does. | Leave it, and state "Click: farm as quest" in the footer. |
| B4 | **A confirm step** for Remove addon, Sign out all phones and Quit app. | They can't be undone and they sit next to everyday buttons. | Keep one click; the danger style alone makes them stand out. |
| B5 | **Hide silver at 1000g and above in the addon**, as the app does. | One money format in both. It changes the numbers shown. | Show silver in both. |
| B6 | **One model for comparing auction houses on the chart**: house toggles, one per house, any number on, with the first one pressed drawing the candles. | The app has a house seg plus "Compare" checkboxes; the addon has toggles. | Keep both models, but with the shared labels and colours. |
| B7 | **One name per place.** Suggested: **Plan** (app) = **Quests** (addon) → "Plan"; **Encyclopedia** = **Enemies** → "Enemies"; addon **Settings** = app **My Character + Setup** (keep, but use "Settings" in the addon's text when pointing to the app's My Character → Advanced); "Signals" → "Patterns"; the Market view and alert-kind names in 1.3. | You learn one name. (Overlaps with the UX review: settle the names there if it disagrees.) | Keep today's names; only the wording inside views is unified. |
| B8 | **Small new interactions:** in the addon, clicking an info button pins its popup; an optional `/wgf icons` sheet for checking textures after a patch. | Needed for helper text to live in popups (R18) and for checking 2.4. | Info stays hover-only; no `/wgf icons`. |

These are **not** behaviour changes and don't need an OK: the look of buttons, badges and colours; icons; moving
helper text into popups; section headers; state panels (their wording comes from STATES.md); the toolbar wrapping; and
the bug fixes D1–D5.

---

## 6. Order of work

This order fits step 24: app first, then the addon.

1. **App kit**
   - Tokens (3), the sprite (2.5), and the CSS for `.i`, `.btn` kinds, `.icon-btn`, `.badge`, `.section-head`,
     `.info-pop`, `.row-item`, `.toolbar`, `.state`.
   - The JS helpers `icon`, `button`, `iconButton`, `badge`, `sectionHead`, `infoButton`, `ui.state`, and the popup
     positioner.
   - Fix D2, D3 and D5 along the way (D1 is already fixed in the working tree).
2. **App screens**, in order:
   - global chrome, Plan, Market and the drawer (the most used);
   - Crafting, Gathering (already close), Farming, Encyclopedia;
   - Flips, Trends, Vendor, Cross-AH, Forever;
   - My Character, Setup, the alerts panel, login.

   Take screenshots at 1500 px and 390 px after each.
3. **Addon kit**
   - `ns.TONE`, `ns.SP`, `ns.ICONS` with its load check, `ns.SetIcon`, `ns.IconText`, `ns.Badge`.
   - The `ns.Button` kinds, `ns.IconButton`, `ns.ToggleButton`, `ns.Switch`, the `ns.Choice` look, `ns.Toolbar`.
   - `ns.SectionHeader`, `ns.InfoButton`, `ns.State`, the new `ns.List` fields, `ns.Tabs`, `ns.TipFooter`.

   Check the Medium and Low textures in game first (2.4).
4. **Addon pages:** Quests and the tracker, Deals, Crafting, Gathering, Farming, Enemies, Market, Party, Settings;
   then the chart window, the AH panel and the tooltips. Check every page at 700 × 580 and at 620 × 480.
5. **The decisions in 5.3**, once you've said yes or no.

Any tests for the new helpers must import `_isolate` first, like the existing tests, so they never touch `data/`.

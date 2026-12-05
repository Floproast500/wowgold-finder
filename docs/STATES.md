# WoW Gold Finder: state catalogue (R18, build step 23)

**Status: proposal.** This covers wording and presentation only; no code has changed. Items tagged **[decision]**
change *what* is shown, not just how it's worded, so they need your yes before step 24.

**How it was checked**
- I read the code at commit b4972d7 (1.10.0): `web/app.js`, `web/index.html`, `wowgold/server.py`, `wowgold/app.py`,
  `wowgold/addon.py` and `addon/WoWGoldFinder/*.lua`. Line numbers refer to that commit.
- I also tested against the scratch copy on port 8660. It holds 82 snapshots (2 to 5 Dec) but has no API key, which
  makes it a first run with shipped data.
- Some findings are marked "verified": those come from curl or a headless-Firefox screenshot. The rest come from
  reading the code.
- In-game behaviour is from reading the Lua only. Nothing was run in WoW.

**Words used below**
- **OK**: fine as it is.
- **Missing**: the state has no handling.
- **Misleading**: the text says something untrue, or points at the wrong fix.
- **Inconsistent**: the right idea, but worded differently from the same state elsewhere.
- **Raw**: technical text shown to the player.

Contents: [1. Worst gaps](#1-worst-gaps) · [2. Standard state messages](#2-standard-state-messages) ·
[3. App views](#3-app-views) · [4. Addon views](#4-addon-views) · [5. Defects found on the way](#5-defects-found-on-the-way-not-wording)

---

## 1. Worst gaps

1. **On first run, the shipped snapshot is hidden on 9 of 13 tabs.** [decision]
   - The affected tabs are Plan, Crafting, Gathering, Flips, Trends, Market, Vendor, Cross-AH and Forever. Each one
     shows "Add your Blizzard API key in **Setup** first." (`app.js:473`).
   - Directly above, the data bar says "Prices pulled from the Blizzard auction house API, 2 Dec … → 5 Dec … (Horde 82 ·
     Blackwater 84 · Alliance 80 snapshots)" (`app.js:61`).
   - The server answers fine without a key. Verified: `/api/flips` returned 16 rows and `/api/plan` returned 12 tasks.
   - Farming, Encyclopedia and the item drawer do show that same data, so one state behaves two ways.
   - R2 ships a snapshot that most of the app then refuses to show.
2. **Errors vanish on two tabs and are raw everywhere else.**
   - `loadTab` writes errors into `#<tab>-table` (`app.js:420-421`), and `cached()` puts its spinner there too
     (`app.js:427-428`). Gathering and Forever have no such element: their tables are `#routes-table` and
     `#crates-table`.
   - So those two tabs never show a spinner, and a failed load leaves the old content on screen. Verified by forcing a
     500 on Gathering: the page kept "Add your Blizzard API key in Setup first."
   - On the other tabs the error text is raw. Examples:
     - "Blizzard API error: HTTP 503 from https://us.api.blizzard.com/…"
     - "KeyError: 'spawns'" (`server.py:398`)
     - "Login to the Blizzard API failed HTTP 401 from https://oauth.battle.net/token - add your Blizzard API credentials
       in Setup" (`app.py:141`, verified)
3. **"Filtered to nothing" reads as "nothing exists".**
   - App: when the filter box hides every row, the table shows the view's "nothing right now" text
     (`app.js:272-273`). Verified: "zzzzqq" in Flips gives "No proven flips meet your minimum profit and return right
     now."
   - Addon: Deals and the Market pattern picker do the same (`Deals.lua:189-190`, `Market.lua:680`). Only addon
     Crafting gets it right: 'No crafts match "x".' (`Crafting.lua:320`).
   - A date range that contains no snapshots makes the data bar say "No auction data yet" (`app.js:56`).
4. **Old data can look fresh.**
   - Twelve places treat staleness six different ways: 1.1 h, 2 h, 3 h, 24 h, "age shown, never warns", and "no age at
     all". See [§2.4](#24-stale-thresholds-today).
   - Snapshot numbers are labelled "Cheapest now", "Listed now" and "Current listings" (`app.js:1403`,
     `Market.lua:339`, `Chart.lua:303`).
   - The quest tracker shows the prices from when you accepted the quest, with no age.
   - If the app stops while a page is open, the header keeps saying "Prices from 5 min ago" forever. Polling errors are
     swallowed (`app.js:1644`).
   - A custom date range that ends last week shows no "not live" warning while the newest snapshot is fresh.
   - The addon shows another character's plan with no notice. The only hint is on the Settings page
     (`Settings.lua:308`).
5. **The not-live banner always blames the API key.**
   - It reads "…Add your Blizzard API key in Setup and turn on background collection to get current prices."
     (`app.js:72`).
   - It says this even when the key is set and background collection is on, for example when Blizzard is late or the PC
     was asleep.
   - On the phone, both of those controls are hidden.
6. **Reload or restart? The text contradicts itself.**
   - App after Update: "Updated. Type /reload in game." (`app.js:1277`) and "Click Update, then /reload in game."
     (`app.js:1257`).
   - The addon's Enemies tab says "/reload" on one line and "restart WoW once after updating" on the next
     (`Encyclopedia.lua:300-301`).
   - Farming XP says restart (`Farming.lua:322`); Farming Gold says /reload (`Farming.lua:432`).
7. **"No data from the app" has 13 wordings in the addon.** They use 4 different actions ("Install addon", "Install
   addon (or Update)", "Update", "Install / Update") and 3 different endings. The advice to *install* the addon is
   shown inside the addon itself. See [§2.3](#23-same-state-different-words-today).
8. **Some empty states name the wrong cause.**
   - Farming at a level with no creatures says "No creature data yet (forever-db downloads on the next refresh)."
     (`app.js:840, 852`). Verified at level 80: 0 rows, `has_data: true`. Without an API key, "the next refresh" never
     happens.
   - The addon's Quests tab says "Newer prices are ready: click Refresh." (`Quests.lua:833`), but it only knows its own
     prices are 1.1 h old.
   - The addon's Party tab says "You're not in a party." while you're in a raid (`Party.lua:247`).
9. **The phone hits dead ends.** The no-key messages, the not-live banner and the "Restart now" warning all point at
   controls the phone hides (`style.css:269-270`).
10. **Empty boxes appear.** Shopping list, Level up fastest, Coming up, Skinning, Fishing, Disenchanting and Writs show
    as empty cards with headings when their view is in a no-data or error state. Verified in screenshots of Plan and
    Gathering.

---

## 2. Standard state messages

### 2.1 Presentation rules (app and addon)

1. **One state block per view, in the table's place.** It has three parts, plus details:
   - a bold title (one line);
   - a reason (one line);
   - one action: a button in the app, a slash command or a click in the addon.

   Technical detail goes in a "Details" fold or an ⓘ hover, never in the main text.
2. **Global states appear once.** First run, not live and app-unreachable live in the bar under the tabs (app) or in
   the window header (addon). A view's block adds only what is specific to that view.
3. **Hide empty sub-cards** while the view shows a state block.
4. **Colours: reuse what exists.**
   - info: grey (`.muted`, `|cffaaaaaa`)
   - waiting: amber with a spinner
   - warning: amber (`.stale-banner`, `|cffff9933`)
   - error: red (`.error`, `|cffff6060`)
   - done or live: green (`.ok`, `|cff40ff40`)
5. **Time words.**
   - "now" and "live" mean an in-game auction house scan, nothing else.
   - Snapshot data says "at {time}" or "in the {time} snapshot".
   - Say "yet" only for something that fills in by itself, and then say what it's waiting for.
6. **One not-live threshold: 2 hours**, everywhere (`config.LIVE_SECONDS`, `Core.lua` `LIVE_SECONDS`).
7. **Auction house names.** Use "your faction's auction house (Horde)", "Blackwater" and "the Alliance auction house".
   Never use the internal labels "home" and "other".
8. **Action words.**
   - App: the **Open Setup** and **Open My Character** buttons switch tab and scroll to the right card.
   - Addon: write commands literally (`/reload`, `/wgf sync`). Say **restart WoW** only when a reload isn't enough.
9. **Fitting the addon.** The title goes on the page's one-line header (`page.detail` or `page.summary`). The reason
   and action go in the list's empty text, which wraps.

### 2.2 The message set

Placeholders are in `{braces}`. Use these for every view in sections 3 and 4.

**Data and download states**

| ID | When | Title | Reason (one line) | Action | Addon form (if different) |
|---|---|---|---|---|---|
| FIRST_RUN | No API key | Add your Blizzard API key | The app needs it to download auction snapshots (about 2 minutes to set up). | **Open Setup**. Phone: "Add it in Setup on your PC." | n/a (the addon sees NO_APP_DATA or STALE) |
| SAMPLE_DATA **[decision]** | No key, shipped snapshot present | Prices from the snapshot that came with the app | From {from} to {to}, not today. Add your API key for current prices. | **Open Setup** | — |
| NO_CHARACTER | The view needs professions or a level | Tell the app your professions | {View} works from your professions and skill. | **Open My Character** (import, or add by hand) | "Set your professions in the app (My Character)." |
| FIRST_DOWNLOAD | Key set, first snapshot downloading | Downloading the first auction snapshot | {job message}. The first one takes a few minutes. | none (progress bar) | — |
| NO_SNAPSHOT | Key set, nothing downloaded, nothing running | No auction data yet | The app hasn't downloaded a snapshot. | **Check for new auction data** | — |
| LOADING | Request in flight | (no title) {spinner} Loading {view noun}… | — | none | Live scan: "Checking live prices… ({n} to go)" (exists) |
| EMPTY | Nothing to show | No {things} right now | One specific reason: below your minimums, no confirmed sales yet, nothing at your skill, or nothing listed below {x}. | The one lever: **Show unproven**, **Change minimums**, or "Next snapshot about {time}" | Same; the action as text, for example 'Try "+ unproven".' |
| FILTERED | Rows exist but a filter hides them all | Nothing matches "{query}". Variants: "No {things} on Blackwater", "Nothing between {from} and {to}" | {n} {things} hidden by {the search, the date range, the auction house switch}. | **Clear search**, **Show all dates** or **Switch to {other}** | 'No {things} match "{q}". Clear the search box to see all {n}.' |
| STALE | Newest snapshot older than 2 h | Not live: newest snapshot {day time} ({age} ago) | One of four causes: (a) no API key, so nothing new is downloaded; (b) snapshots are only collected while the app runs; (c) Blizzard hasn't published a newer snapshot; (d) downloads from Blizzard are failing. | (a) **Open Setup**; (b) "Leave the app open, or turn on background collection in Setup"; (c) "Nothing to do: the app checks again at {time}"; (d) **Details** | Title: "Not live: prices {age} old". Action: "/reload once the app has a newer snapshot." |
| PAST_RANGE | Date filter ends more than 2 h before the newest snapshot | Showing {from} to {to}, not today | Your date range is on: every tab uses only those snapshots. | **Show all dates** | "History limited to {range} (Settings → Prices from)." (exists, `Core.lua:109`) |
| PARTIAL | Some auction houses or tables have no data | {Part}: no data yet | What it affects, for example "Blackwater has no snapshots, so there are no Blackwater deals." | Where it fills in: "comes with the next snapshot", or "turn on Also collect the other faction (My Character → Advanced)" | Same, on one header line |

**Errors**

| ID | When | Title | Reason (one line) | Action |
|---|---|---|---|---|
| ERR_SERVER | App unreachable | Can't reach WoW Gold Finder | The app on your PC isn't answering (stopped, restarting, or the PC is asleep). Showing what loaded at {time}. | **Try again**, plus "Start it with WoWGold.sh / WoWGold.bat". Phone: "Check that your PC is on." |
| ERR_KEY | Blizzard rejects the key (401) | Blizzard didn't accept your API key | The client ID or secret is wrong, or the client was deleted. | **Open Setup** (phone: "on your PC") |
| ERR_BLIZZARD | Blizzard 5xx or timeout | Blizzard's auction data isn't answering | Last try at {time}: {short reason, for example "server error 503"}. The app retries by itself. | **Try again**, **Details** |
| ERR_FOREVERDB | forever-db download failed | Community game data didn't download | Creatures, quests, gathering nodes and vendors come from forever-db. Last try at {time}. | "The app retries every {n} h. Setup → Reload game data tries now." |
| ERR_UNEXPECTED | 500 | Something went wrong in {view} | An unexpected error ({ExceptionType}). | **Try again**, plus "If it keeps happening, the details are in the app's log." |

**Addon setup states**

| ID | When | Title | Reason (one line) | Action |
|---|---|---|---|---|
| ADDON_NO_WOW | WoW folder not found | WoW: Forever not found | The app looked in the usual install folders. | "Enter its _forever_ folder below." |
| ADDON_NOT_INSTALLED | | In-game addon not installed | Prices in tooltips, the auction house panel and quests need it. | **Install addon** |
| ADDON_RESTART | After the first install, or an update that adds files | Restart WoW once | WoW only loads new addon files when the game starts; /reload isn't enough. | "Quit WoW and start it again." (same text in app and addon) |
| ADDON_UPDATE | Installed version older than bundled | Addon update ready ({old} → {new}) | The game is running an older addon than this app. | **Update addon**, then /reload (or ADDON_RESTART) |
| ADDON_SILENT | Installed, never heard back | No word from the game yet | The addon reports back when you /reload or log out. | "In game: /wgf sync" |
| NO_APP_DATA (addon) | `Data.lua` is still the stub | No prices from the app yet | WoW reads the app's data at login and at /reload. | "Start the app on your PC (its Setup → In-game addon shows where it writes), then /reload." |
| NEEDS_NEWER_APP (addon) | `Data.lua` lacks this view's section | {View} needs newer app data | The app's data has no {section} (it was written by an older app). | "Update the app, then Setup → In-game addon → Update addon, then restart WoW." |
| OTHER_CHARACTER (addon) | Data written for another character | Plan made for {character} | The app's data is for a different character. | "Set this character in the app (My Character), then /reload." |

**In-game and phone states**

| ID | When | Title | Reason (one line) | Action |
|---|---|---|---|---|
| AWAY_FROM_AH (addon) | A live check needs an auction house | Prices from the app's {time} snapshot | Live checks happen at an auction house. | "At an auction house, Refresh scans live." |
| SCAN_COOLDOWN (addon) | Full scan recently used | Full scan in {n} min | Blizzard allows one full scan every 15 minutes. | "Until then Refresh checks just your tasks' items." (exists) |
| NO_GROUP | "My party" on, but solo | You're not in a group | Planning for just you. | "Invite them, or switch to Just me." In a raid: "Raid groups aren't counted: party plans use a 5-player party." |
| MEMBER_UNKNOWN | | {Name}: professions not known yet | The app reads them from Blizzard (level 10 and up, after they log out once). | "Sync with app, wait 30 seconds, then /reload." (exists) |
| NO_PROFESSION | | You don't have {Profession} | {View} needs it. | "Learn it from a trainer (Gathering → Where to train)." |
| PHONE_READ_ONLY | Phone session meets a PC-only control | Change this on your PC | From your phone you can view everything and change your character and plan. | "On the PC: Setup → {card}." |

### 2.3 Same state, different words today

**No app data, in the addon: 13 places, 4 actions, 3 endings**

| Where | Title today | Action today |
|---|---|---|
| `UI.lua:577` (window header) | "No data from the app yet" (red) | — |
| `Quests.lua:783-785` | "No data from the WoW Gold Finder app yet." | "In the app: Setup -> In-game addon -> Install addon, then type /reload here." / "Once the app has sent its data, the best gold-making tasks for you appear here." |
| `Crafting.lua:240-242` | "No crafting data from the app yet." | "…Install addon (or Update), then type /reload here." |
| `Deals.lua:321-322` | "No deals from the app yet:" | "in the app, Setup -> In-game addon -> Update, then type /reload." |
| `Gathering.lua:270-273` | "No gathering data from the app yet." | "…Install addon, then type /reload here." |
| `Farming.lua:431-433` | "No farming data from the app yet." | "…Update, then type /reload here." |
| `Farming.lua:321-323` (XP) | "No creature data from the app yet." | "…Update, then restart WoW once (the encyclopedia is a new file)." |
| `Farming.lua:378-380` (Quests) | "No quests from the app yet." | "…Update, then type /reload here." |
| `Encyclopedia.lua:300-301` | "No creature data from the app yet:" | "…Update, then type /reload." **and**, on the next line, "(a new file: restart WoW once after updating the addon)" |
| `Market.lua:610-611` | "No market data from the app yet:" | "…Update, then type /reload." |
| `Settings.lua:300` | "No data from the app yet:" | "these settings reach the app once it's connected (Setup -> In-game addon)." |
| `AuctionHouse.lua:146` | "No data from the app yet." | "In the app: Setup -> In-game addon -> Install / Update, then /reload." |
| `Chart.lua:522` | "No chart for this item in the app's data yet." | "It's now on the app's list…" (untrue when the app has never written data) |

→ Replace all of these with **NO_APP_DATA**, or **NEEDS_NEWER_APP** when `Data.lua` exists but lacks the section. Use
one sentence per view noun, for example "No prices from the app yet: your gold-making tasks appear here once WoW has
read them."

**Other states with mixed wording**

| State | Wordings today | Use |
|---|---|---|
| No auction data (app) | "No auction data yet" (`app.js:56, 326`); "Add your Blizzard API key in **Setup** first." (`473`); "No auction data yet. Click Refresh." (`474`); "Add your Blizzard API key in Setup to start downloading auction data." (`340`); "The profession list downloads with the first auction data (needs the API key in Setup)." (`1188`) | FIRST_RUN, FIRST_DOWNLOAD or NO_SNAPSHOT |
| forever-db missing | "Node and zone data hasn't downloaded yet ({raw error}). It comes with the next refresh." (`app.js:639`); "No creature data yet (forever-db downloads on the next refresh)." (`826, 840, 852, 883`); "No quest data yet (…)" (`826`) | ERR_FOREVERDB, or NO_SNAPSHOT-style "waiting for game data" when it has never been tried |
| Reload or restart after an addon update | "Updated. Type /reload in game." (`app.js:1277`); "Click Update, then /reload in game." (`app.js:1257`); "Install once, then **restart WoW**" (`index.html:399`); "Installed. Restart WoW once…" (`app.js:1277`); "Update, then restart WoW once" (`Farming.lua:322`); "/reload after the app's next update" (`Mobs.lua:375`); "type /reload once the app has written it" (`Gathering.lua:247`) | ADDON_RESTART when files were added, otherwise "/reload" |
| Where alerts are set | App: "Set alerts from any item's chart panel." (`index.html:59`). Addon: "set them in the app's Market tab" (`Market.lua:16, 679`) | "…or on any item's panel in the app (click an item name)." |
| Check back later | "Check back after the next snapshot." (`app.js:521`); "check back after a few more snapshots" (`600`); "check back after the next auction snapshot" (`Quests.lua:893`, `Deals.lua:190`); "so check often" (`app.js:753`); "check back in a few hours" (`1487`) | "Next snapshot about {time}" (the app knows `next_check_at`), or "after the next hourly snapshot" |
| No profession | "Add your professions in **My Character** to see crafting profits." (`app.js:483`); "Add Mining, Herbalism, Skinning or Fishing in My Character to see gathering." (`638`) plus "No routes yet…" (`652`) plus "No gathering professions." (`659`); "You have no gathering professions (…)" (`Gathering.lua:287`); "You don't have Skinning." (`Gathering.lua:251`); "No profitable crafts for your professions right now." (`Crafting.lua:258`) | NO_CHARACTER in the app, NO_PROFESSION in the addon |
| No party | "No party members yet: add them in My Character → Party." (`app.js:581`); "Nobody yet." (`689`); "You're not in a party." (`Party.lua:76, 247`, also in a raid) | NO_GROUP |
| Watchlist empty | "Your watchlist is empty. Click ☆ next to an item to add it." (`app.js:1097`); "Nothing on your watchlist yet. Shift-click any item to star it." (`Market.lua:677`) | Fine. Different clicks for different UIs; keep the same title: "Your watchlist is empty" |

### 2.4 Stale thresholds today

| Where | Threshold | What it says |
|---|---|---|
| App not-live banner (`app.js:70-72`, `config.py:103`) | 2 h | "⚠ Not live. The newest auction snapshot is from {time} ({age})…" plus the API-key advice |
| App header age (`app.js:326-327`) | 3 h (turns amber) | "Prices from 3 h ago · 82 snapshots" |
| App server warning (`app.py:1085-1087`) | 3 h, and only when a key is set | "The newest snapshot of the home auction house is N hours old. Blizzard may be slow to publish, or downloads are failing." |
| App item drawer (`app.js:1424`) | none | muted "Data 2 Dec → 5 Dec" (no not-live mark) |
| Addon window header (`Core.lua:57, 89-90`) | 2 h | "prices 2-5 Dec: not live, newest 3h old" (orange) |
| Addon header, data without a range (`Core.lua:83`) | 3 h | "prices 5h old: /reload for newer" |
| Addon Quests (`Quests.lua:832-833`) | 1.1 h | "Newer prices are ready: click Refresh." |
| Addon chart footer (`Chart.lua:389`) | 2 h | "not live" |
| Addon item tooltip (`Tooltip.lua:47`) | 3 h | "prices ~5h old - /reload after the app updates" |
| Addon enemy tooltip (`Mobs.lua:439`) | 24 h | "values from prices ~2 days old" |
| Addon AH panel (`AuctionHouse.lua:165`) | never warns | "app prices from 3h ago" (always grey) |
| Addon Market detail and quest tracker | no age | "Cheapest now: … (app data)"; quest steps keep the prices from when you accepted |

→ Use 2 h everywhere, with the STALE wording. Tooltips keep their short form ("prices {age} old: not live") but from
2 h.

---

## 3. App views

Columns: **State** · **Today** (quoted, `file:line`) · **Problem** · **Proposed wording** · **Offered action**.
STALE, FIRST_RUN and ERR_SERVER are global (§3.0). The per-view tables only list what's specific to each view.

### 3.0 Shared chrome: header, data range bar, not-live banner, warnings strip, job bar

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| First run, no key, shipped snapshot present | Header: "Prices from 2 h ago · 82 snapshots" (`app.js:326`). Bar: "Prices pulled from the Blizzard auction house API, 2 Dec, 05:04 am → 5 Dec, 12:04 pm (Horde 82 · Blackwater 84 · Alliance 80 snapshots) · newest 2 h ago" (`61`). Banner: "…Add your Blizzard API key in Setup and turn on background collection…" (`72`). Warning: "Add your Blizzard API key in Setup to start downloading auction data." (`340`). Refresh is greyed out; its tooltip still says "Check Blizzard for a new auction snapshot" (`335`, `index.html:28`). Verified (screenshot). | The same instruction appears 3 times on screen (banner, warning, each tab's block). "Setup" isn't clickable. Refresh is disabled with no reason given. | One bar, replacing the warning and the banner: **Add your Blizzard API key**. "Until then you're seeing the snapshot that came with the app: 2–5 Dec, not today's prices." Refresh tooltip while disabled: "Add your API key in Setup first." | **Open Setup** button in the bar |
| No data at all, no key | Header and bar: "No auction data yet" (`326`, `56`), plus the warning (`340`) | OK words, but no button | FIRST_RUN | **Open Setup** |
| First download running | Job bar: `job.message`, for example "Starting...", "Checking US auction houses" (`app.js:330-334`, `app.py:128, 168`). Header still "No auction data yet". | OK | Header during the job: "Downloading the first snapshot…" | none (progress bar) |
| Stale (newest > 2 h) | Banner (`app.js:70-72`): "⚠ **Not live.** The newest auction snapshot is from 5 Dec, 12:04 pm (2 h ago). Everything here describes the market between 2 Dec 2026 and 5 Dec 2026, not today. Add your Blizzard API key in Setup and turn on background collection to get current prices." | The first two sentences are good (R1). The advice ignores the cause: it's wrong when a key is set and background collection is on. The header only turns amber at 3 h. | STALE with the matching cause line. Header amber from 2 h. | Depends on the cause (§2.2) |
| Snapshot per house > 3 h (key set) | "The newest snapshot of the home auction house is 5 hours old. Blizzard may be slow to publish, or downloads are failing." (`app.py:1086-1087`) | Internal label "home". It repeats the banner. It runs on a 3 h threshold. | Fold into the banner's cause line: "Your faction's auction house (Horde): newest snapshot 5 h old." | **Details** |
| Feed download failing | "Downloading auctions from the home auction house (#113) failed: HTTP 503 from https://… The app keeps retrying." (`app.py:1082-1083`) | Raw, and uses the internal label | ERR_BLIZZARD: "Blizzard's Horde auction data didn't download (server error). The app keeps retrying." | **Details** (full text) |
| Job failed | `job.error` shown as is (`app.js:339`). Example, verified: "Login to the Blizzard API failed HTTP 401 from https://oauth.battle.net/token - add your Blizzard API credentials in Setup" (`app.py:141`) | Raw | ERR_KEY or ERR_BLIZZARD | **Open Setup** or **Try again** |
| Date filter on, range has data | Bar shows the filtered dates (`app.js:61`). The banner depends only on the newest snapshot (`70`). | Misleading: a past custom range shows last week's numbers with no warning while the newest snapshot is live. | PAST_RANGE as an amber chip in the bar: "Date filter: 1–2 Dec. Every tab uses only these snapshots." | **Show all dates** |
| Date filter matches no snapshots | Bar: "No auction data yet" (`56`, because `from` is null). If the newest snapshot is also over 2 h old, the banner reads "…between 1 Jan 1970 and 1 Jan 1970…" (`72`, `fmtDay(null)`; found by reading the code). | Misleading, and a defect (§5) | FILTERED: **No snapshots between {from} and {to}**. "The app has {n} snapshots from {first} to {last}." | **Show all dates** |
| Partial: one house has 0 snapshots | The bar lists only houses with snapshots (`app.js:59`). The missing one silently drops out. | Missing | In the per-house list: "Blackwater: none yet" (muted amber) | — |
| Can't reach the server at load | "Can't reach the app server: {e.message}. Is the WoW Gold Finder window still open?" (`app.js:1809`) | Raw `e.message` (for example "NetworkError when attempting to fetch resource."). "Window" is wrong when the app runs in the background. | ERR_SERVER | **Try again** |
| Server stops after the page loaded | Nothing: `poll()` swallows the error (`app.js:1644`). The header keeps its last "Prices from 5 min ago". | Missing, and old data looks fresh | After two failed polls: the ERR_SERVER bar, and the header greys to "Last heard from the app at 14:05" | **Try again** |
| App updated, old copy running | "WoW Gold Finder was updated, but the copy that's running is older than this page. **Restart now** (if that button does nothing, close the app and start WoWGold.sh / WoWGold.bat again)" (`app.js:342`) | OK on the PC. On the phone the button is hidden (`style.css:270`) but the text still refers to it. | Phone: "The app on your PC was updated. Restart it there." | PC: **Restart now** |
| Ruleset not live | "The PvP ruleset isn't live in this region, so its auction houses are empty. Pick another ruleset in My Character." (`app.py:1089-1090`) | OK | Keep | **Open My Character** |
| Recipe skill data failed | "Couldn't download recipe skill levels from wago.tools, so recipes aren't filtered by skill. ({error})" (`app.py:1093-1094`) | Good partial message, but the error is raw | Keep the sentence; move the error into **Details** | — |
| Imported character mismatch, house name mismatch | `app.py:1072-1077`, `1058-1059` | OK | Add "Prices may be from the wrong auction house." to the house-name warning | **Open My Character** |

### 3.1 Plan (`loadPlan`, `app.js:575-614`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No key, shipped data | "Add your Blizzard API key in **Setup** first." (`app.js:577`, `473`). Verified: the server has 12 tasks for this profile. An empty "Shopping list" card is also shown (`index.html:92`). | Misleading: the data bar right above says 82 snapshots. Empty card. | **[decision]** Either (a) wording only: "**Add your Blizzard API key to plan with current prices.** The snapshot that came with the app (2–5 Dec) is too old to buy from." or (b) show the plan with SAMPLE_DATA. Hide the empty Shopping list. | **Open Setup** |
| No snapshot or downloading | "Downloading the first auction snapshot…" / "No auction data yet. Click Refresh." (`474`) | OK; "Click Refresh" should be a button | FIRST_DOWNLOAD or NO_SNAPSHOT | **Check for new auction data** |
| Loading | "Crunching numbers…" (`428`). The previous mode's summary stays until the new one arrives (`584`). | OK. The stale summary is minor. | "Loading your plan…"; blank the summary while loading | — |
| Empty, proven only | "No proven opportunities fit right now. Try "Include unproven", or check back after a few more snapshots." (`600`) | Good; the action is only a word | **No proven tasks fit right now.** "{verified} of {tasks} possible tasks are backed by real sales." | **Include unproven** (button in the block) |
| Empty, with unproven | "Nothing fits your gold and minimums right now." (`600`) | OK | **Nothing fits your gold and minimums right now.** | **Change minimums** (My Character → Advanced) |
| Party mode, no members | "No party members yet: add them in My Character → Party." (`581`) | OK | NO_GROUP (app form) | **Open My Character** |
| Stale | Only the global banner. The summary shows "Expected profit +…", "All sold within…" (`585-588`). | Old listings look actionable | When not live, the summary label reads "Expected profit (prices from 5 Dec, 12:04)" | — |
| Partial (Blackwater has no data) | Blackwater tasks are left out silently | Missing | Meta line: "Blackwater has no snapshots: no Blackwater tasks." | — |
| Error | Raw `e.message` in the table (`421`) | Raw | ERR_* | **Try again** |
| Filtered | No filter on this tab | — | — | — |

### 3.2 Crafting (`loadCrafting`, `app.js:479-534`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No professions | "Add your professions in **My Character** to see crafting profits." (`483`) | Good; not clickable | NO_CHARACTER | **Open My Character** |
| No key, shipped data | As Plan (`487`) | Misleading | As Plan (decision) | **Open Setup** |
| Loading | "Crunching numbers…" | OK | "Loading crafts…" | — |
| Empty | Table: "No profitable crafts right now with your professions, skill and gold. Check back after the next snapshot." (`521`). Meta, verified: "62 recipes available to you, 0 profitable. Skipped: 629 not known, 56 not profitable, 6 below your minimums. **6 more crafts are profitable but below your minimum profit or return** (best: Copper Dagger, …). You can lower the minimums under My Character → Advanced." (`491-496`) | The facts are good, but the meta line is dense and the block doesn't name the lever | **No profitable crafts right now.** "6 are profitable but under your minimums (best: Copper Dagger, 32s). 629 recipes need learning first." | **Change minimums** |
| Filtered to nothing | Shows the empty text above (`272-273`) | Misleading | FILTERED: **Nothing matches "{q}".** "62 recipes checked; none match your filter." | **Clear filter** |
| Unproven hidden | "**2** more opportunities are hidden because nothing has sold at that price yet (only asking prices)." (`463`) | Good. The count ignores the text filter (`456`). | Keep; count only the rows that match the filter | **Show unproven** (exists) |
| Partial: recipes downloading | "Still downloading recipes for Tailoring." (`498`) | Good | Keep, as a PARTIAL line | — |
| Partial: no skill data | "Recipe skill data isn't loaded, so recipes aren't filtered by skill." (`499`) | OK | Keep | — |
| Stale | Intro: "priced with what reagents cost right now" (`index.html`, Crafting card) | "right now" is wrong for old data | "…what reagents cost in the newest snapshot" | — |
| Error | Raw | Raw | ERR_* | **Try again** |

### 3.3 Gathering (`loadGathering`, `app.js:630-680`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No key | The no-key text goes in "Best routes" only. Level up fastest, Coming up / Where to train, Skinning and Fishing show as empty headed cards. Verified (screenshot). | Misleading, plus blank cards | As Plan (decision); hide the other cards | **Open Setup** |
| Loading | No spinner: `cached()` targets `#gathering-table`, which doesn't exist (`427`) | Missing | "Loading routes…" in the routes card | — |
| Error | Swallowed: `loadTab` writes into `#gathering-table` (`420`). The old content stays. Verified. | Missing | ERR_* in the routes card | **Try again** |
| No gathering profession | Meta: "Add Mining, Herbalism, Skinning or Fishing in My Character to see gathering." (`638`). Routes: "No routes yet for your professions and skill." (`652`). Leveling: "No gathering professions." (`659`). | Three messages for one state. "yet" is wrong: waiting won't change it. | NO_CHARACTER, once: **You have no gathering profession.** "Routes need Mining, Herbalism, Skinning or Fishing." | **Open My Character** |
| forever-db missing or failed | "Node and zone data hasn't downloaded yet (URLError: …). It comes with the next refresh." (`639`) | Raw error inline. Without a key there is no next refresh. | ERR_FOREVERDB (failed), or "**Waiting for game data (forever-db).** It downloads with the first auction snapshot." | **Details**; **Open Setup** if there's no key |
| Empty at your skill | "No routes yet for your professions and skill." (`652`) | "yet" | **No routes pay at your skill.** "Nothing you can gather here is worth a loop yet: see Level up fastest." | — |
| Sub-lists empty | "Nothing gives skill-ups at your level here." (`659`); "Nothing new to unlock." (`660`); "No trainers known for your professions yet." (`663`) | OK | Keep | — |
| Skinning or Fishing with no rows | The card hides itself (`664, 671`) | Silent | Keep the card: "No skinnable creatures near your level." / "No fishing zones for your skill." | — |
| Location from the addon | "📍 Stranglethorn Vale (from the addon, 3 h ago)" (`637`) | Good: it shows its age | Keep | — |
| Partial (some zones lack terrain) | — | — | — | — |
| Phone | Works | OK | — | — |

### 3.4 Farming: Gold, XP, Quests (`loadFarming`, `app.js:810-853`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No key | Shows the full table: it doesn't call `noData()`. Gold per hour is valued from the shipped snapshot, with only the global banner. Verified. | Inconsistent with the other 9 tabs (fine to show) | Meta: "Valued at prices from {snapshot time}." | — |
| Loading | "Crunching numbers…" | OK | "Loading creatures…" | — |
| forever-db missing (Gold, XP) | "No creature data yet (forever-db downloads on the next refresh)." (`840, 852`) | OK when it's truly missing. Without a key, "next refresh" never happens. | ERR_FOREVERDB, or "Waiting for game data" | **Open Setup** if there's no key |
| Empty at this level (Gold, XP) | The same text as above. Verified at level 80: 0 rows, `has_data: true`. | Misleading: the data exists | **No creatures worth farming at level {n}.** "Nothing in the data around that level." | "Try another level" (focus the level box) |
| Quests: no data / empty | `has_data ? "No quests for your faction around this level." : "No quest data yet (forever-db downloads on the next refresh)."` (`826`) | Good split; "next refresh" as above | Keep the first; the second becomes ERR_FOREVERDB or "Waiting for game data" | — |
| No addon XP | "XP and rested come from the addon (log in with it once)" (`782`) | Good | Keep | — |
| Kill speed not measured | "kill speed: level model until the addon has measured 10 of your fights" (`843`) | Good | Keep | — |
| Planning ahead (level typed in) | Only the placeholder shows your level | Missing marker (the addon has one) | "Level 45 (planning ahead; you're 35)" | — |
| Track in game | "Sent: /reload in game" / "Saved: sync the addon" (`793`) | The second is vague | "Saved. In Setup click Sync now, then /reload in game." | — |
| Best drops | Every drop shows "NaN%" (`808`; screenshot) | Defect (§5) | — | — |
| Error | Raw | Raw | ERR_* | **Try again** |

### 3.5 Encyclopedia (`loadBestiary`, `loadCreature`, `app.js:865-908`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No forever-db | "No creature data yet (forever-db downloads on the next refresh)." (`883`) | As Farming | ERR_FOREVERDB, or "Waiting for game data" | — |
| Filtered to nothing | "No creature matches these filters." (`883`) | Good | Keep, and add the action | **Clear filters** |
| Limit hit | "5,079 creatures, showing the first 400" (`871`) | Good partial message | Keep; add "Narrow the search to see the rest." | — |
| Detail loading | "Loading…" (`882`) | OK | Keep | — |
| Detail error | Raw `e.message`, for example "unknown creature" (`891`; `server.py:379`) | Raw | "**This creature isn't in the data.**" | — |
| No moves seen | "None seen yet. The addon records the spells creatures cast at you (or at anyone you target) and they appear here after a sync." (`894`) | Good | Keep | — |
| No drops | "No drop data." (`905`) | OK | "No drops recorded for it." | — |
| Error (list) | Raw | Raw | ERR_* | **Try again** |

### 3.6 Flips (`loadFlips`, `app.js:716-736`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No key | `473` | Misleading | As Plan | **Open Setup** |
| Empty | "No proven flips meet your minimum profit and return right now." (`735`) | Good | Keep | **Show unproven** / **Change minimums** |
| Filtered to nothing | The same text. Verified with "zzzzqq", while the meta line still says "2 more opportunities are hidden…". | Misleading | FILTERED: **No flips match "{q}".** "{n} flips on your faction's auction house; none match." | **Clear filter** |
| Blackwater switch, no Blackwater data | Same empty text | Misleading partial | PARTIAL: **Blackwater: no snapshots yet.** | — |
| Stale | "likely gone" tag with its half-life tooltip (`215`) | Good mitigation; only shown under 50% | Keep; also show the global STALE | — |
| Error | Raw | Raw | ERR_* | **Try again** |

### 3.7 Trends (`loadTrends`, `app.js:1026-1063`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No key | Block in the table; the coverage line, chips, legend and hour profile stay blank | Misleading, plus blanks | As Plan; hide the empty parts | **Open Setup** |
| Too little history | "Collecting history: 5 of ~12 snapshots needed. Keep the app open (or turn on background collection in Setup); there's one snapshot per hour." (`1061`) | **Good: the model for partial states** | Keep | — |
| Hour profile short | "Needs at least 2 days of snapshots (with enough sales). Leave the app running, or turn on background collection in Setup." (`990`); "Not enough data yet." (`996`); "No meaningful time-of-day pattern yet: the differences are within normal noise." (`1010`) | Good, but the second is vague | Second: "Not enough sales in these days to show a pattern." | — |
| Empty category | "No patterns in this category right now." (`1061`) | OK | Keep | **All patterns** chip |
| Filtered to nothing | The same text when the filter box hides all | Misleading | FILTERED | **Clear filter** |
| Coverage | "75 snapshots over the last week (since …), analysing 7,449 items…" (`1032`) | Good (R1) | Keep | — |
| Phone | "turn on background collection in Setup": hidden on the phone | Dead end | PHONE_READ_ONLY form | — |

### 3.8 Market (`loadMarket`, `app.js:1069-1099`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No key | `473` | Misleading | As Plan | **Open Setup** |
| Search with no match | "No items match." (`1097`) | OK; doesn't echo the search | **No items match "{q}".** "Only items the app has seen on this auction house can be found." (borrowed from the addon) | **Clear search** |
| Watchlist empty | "Your watchlist is empty. Click ☆ next to an item to add it." (`1097`) | Good | Keep | — |
| Thin items hidden | "Showing 300 of 7,449" plus the "include thin items" box (`1080-1081`) | Good | Keep | — |
| Blackwater with no data | "No items match." | Misleading partial | PARTIAL | — |
| Stale | "Top gainers 24h" uses the last 24 h *of the data* | Reads as today | When not live, the chip tooltip says "the 24 h before {newest}" | — |
| Error | Raw | Raw | ERR_* | **Try again** |

### 3.9 Vendor: sell to / buy from (`loadVendor`, `loadVendorBuy`, `app.js:739-772`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No key | `741` | Misleading | As Plan | **Open Setup** |
| Sell, empty | "Nothing is listed below vendor price right now. These get bought fast, so check often." (`753`) | Good when live. When not live, "right now" is wrong. | Not live: "Nothing was listed below vendor price in the {time} snapshot." | — |
| Buy, empty | "No vendor goods sell for more here right now (proven sales only)." (`771`) | OK | Keep | — |
| Filtered to nothing | Empty text | Misleading | FILTERED | **Clear filter** |
| Error | Raw | Raw | ERR_* | **Try again** |

### 3.10 Cross-AH (`loadArbitrage`, `app.js:911-931`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No key | `913` | Misleading | As Plan | **Open Setup** |
| Empty | "No proven price gaps big enough to cover the auction house cut and deposits right now." (`930`) | Good | Keep | **Show unproven** |
| Partial: Blackwater has no data | The same empty text | Misleading | PARTIAL: **Blackwater: no snapshots yet**, so no cross-AH routes. | — |
| Filtered | Empty text | Misleading | FILTERED | **Clear filter** |
| Error | Raw | Raw | ERR_* | **Try again** |

### 3.11 Forever: Crates, Disenchanting, Writs (`loadForever`, `app.js:934-984`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No key | Block in the Crates table only. The Disenchanting and Writs cards show their headings, help text and empty tables. | Misleading, plus blanks | As Plan; hide the other cards | **Open Setup** |
| Loading | No spinner (`#forever-table` doesn't exist) | Missing | "Loading Forever markets…" | — |
| Error | Swallowed (`420`) | Missing | ERR_* in the Crates card | **Try again** |
| Crates empty | "No crates or bundle materials are listed on your auction house right now." (`953`) | Good | Keep | — |
| No Enchanting | "Disenchanting needs the Enchanting profession (any skill level in Forever, according to player guides)." (`959`) | Good NO_PROFESSION | Keep (title style) | — |
| Disenchanting empty | "No gear is listed below its disenchant value right now." (`971`) | Good | Keep | — |
| Writs empty | "No Craftsman's Writs are listed right now." (`983`) | Good | Keep | — |

### 3.12 My Character

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| Not imported | The import card is empty; the professions hint says "Recipe requirements are estimates unless you import your character." (`app.js:1187`) | OK | Keep | **Import** |
| Import without a key | Verified: "Blizzard API error: HTTP 401 from https://oauth.battle.net/token - add your Blizzard API credentials in Setup" (`server.py:395`) | Raw | **Importing needs your Blizzard API key.** | **Open Setup** |
| Import: not found | "Character 'X Y' wasn't found. Check the spelling of both names. Characters appear in Blizzard's API from level 10, a while after you log out." (`app.py:267-269`) | Good | Keep | — |
| Import loading / missing input | "Looking up your character…" / "Enter the name and surname." (`app.js:1319-1320`) | Good | Keep | — |
| Profession list not downloaded | "The profession list downloads with the first auction data (needs the API key in Setup)." (`1188`); **+ Add profession** disabled | OK; Setup isn't a link | Keep, with a link | **Open Setup** |
| Party empty / adding / errors | "Nobody yet." (`689`); "Looking them up…" (`703`); missing names: "Enter both the name and the surname." (`702`) | OK. A lookup error without a key is raw (as Import). | "Nobody added yet." Errors as for Import. | — |
| Party seen in game but not added | "In your party in game: **X**. If they weren't added automatically, enter their name and surname above." (`688`) | Good | Keep | — |
| Own materials empty | "None yet. The in-game addon fills this in from your bags and bank, or add them here." (`1141`) | Good | Keep | — |
| Saved | "Saved. Downloading data for your new settings…" (`1220`) | Good | Keep | — |

### 3.13 Setup (API key, addon, phone access, background, region, data)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| First run | The page opens on Setup (`app.js:1816`); the API key card is first | OK. Nothing says "start here". | Line above the card: "**Start here:** add your Blizzard API key (about 2 minutes)." | — |
| Key test / saved / rejected | "Testing…" → "Saved. Downloading auction data now; the first download takes a few minutes." (`1334-1338`). Rejected: "Blizzard didn't accept these credentials (HTTP 401 from …)." (`server.py:413`). Missing field: "Both the client ID and the client secret are required." (`409`). | The rejection is raw-ish | ERR_KEY: "**Blizzard didn't accept this client ID and secret.** Check you copied both in full." | **Details** |
| Key already saved | "✓ Your API key is saved on this computer…" (`index.html:374`) | Good | Keep | — |
| WoW not found | "WoW: Forever wasn't found automatically. Enter its _forever_ folder below." (`app.js:1253`). Install is disabled (`1266`) with no reason. | Good text; the button needs a reason | Tooltip on the disabled button: "Enter the _forever_ folder first." | **Use this folder** |
| Bad folder | "{path} doesn't exist" / "{path} doesn't look like a WoW: Forever folder (expected the _forever_ folder)" (`addon.py:197, 199`) | OK | Keep | — |
| Addon not installed | Only the path line, plus an **Install addon** button | No explicit state | ADDON_NOT_INSTALLED | **Install addon** |
| First install done | "Installed. Restart WoW once so it loads the new addon." (`1277`). It's a one-off message; after the next status refresh nothing reminds you. | Too easy to miss | ADDON_RESTART, kept until the addon reports back | — |
| Updated | "Updated. Type /reload in game." (`1277`) | **Misleading** when the update adds files: they only load at a game start | Wording only: "Updated. /reload in game (if a tab there asks for a restart, restart WoW once)." **[decision]** Or detect new files and show ADDON_RESTART. | — |
| Outdated | "Addon 1.9.4 is installed; this app has 1.10.0. Click Update, then /reload in game." (`1257`) | Same reload/restart issue | ADDON_UPDATE | **Update addon** |
| Installed, data sent | "✓ Addon 1.10.0 installed." / "Prices sent to the game 14 min ago (1,396 KB): type /reload in game to load them." (`1258-1259`) | Good | Keep | — |
| Data never written | Nothing | Missing | "Prices not sent to the game yet." | **Sync now** |
| Never heard back | "Not heard from the game yet: log in with the addon enabled, then /reload or log out." (`1261`) | Good | ADDON_SILENT title, same text | — |
| Heard back | "Last heard from the game 7 h ago (Brumboldt-Doomlet)." (`1260`) | Good | Keep | — |
| Addon error | `a.error` shown raw (`1263`) | Raw | Short line plus **Details** | — |
| Sync result | "Synced with X." / "Nothing new from the game; fresh prices sent." (`1278`) | Good | Keep | — |
| Another job running | "Another task is still running, try again when it finishes." (`server.py:402`) | Good | Keep | — |
| Background | "Not available on this operating system yet." / "On. Starts when you log in…" / "Off. Prices are only collected while the app is open." / raw error (`1237-1245`) | Good, apart from the raw error | Error into **Details** | — |
| Data card | "Recipe skill data: not loaded" (`361`); "Blizzard access token: requested on the next download" (`363`) | "not loaded" gives no action | "not loaded (comes with the next refresh)" | **Reload game data** |
| Phone | The key, addon, background and restart cards are hidden; the note "You're connected from your phone…" (`index.html:356-358`) | Good | Keep | **Sign out** |

### 3.14 Item drawer and chart (`openItem` … `renderItemAlerts`, `app.js:1362-1633`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| Loading | Title "Loading…" (`1367`), but the stats, chart and listings of the **previous item** stay underneath | Misleading for a moment | Clear the body; "Loading {item}…" | — |
| Error | The title becomes the raw error (`1384`) and the previous item's numbers stay | Raw, misleading | **Couldn't load this item.** "{short reason}" | **Try again** |
| Not listed | Price "not listed" (`1399`); listings "Not listed right now." (`1594`) | Good when the house has snapshots | Keep | — |
| House never collected (other faction off) | "Not listed right now." / chart: "Not enough history to chart yet. Each hourly snapshot adds a point, so check back in a few hours." (`1487`) | Misleading: it will never fill | PARTIAL: **No snapshots of the Alliance auction house.** | "Turn on Also collect the other faction (My Character → Advanced)." |
| Short history | Chart text as above (`1487`); "Not enough history for pattern detection yet." (`1417`) | Good | Keep | — |
| Chart library failed | "Chart library failed to load." (`1492`) | OK | Add "Reload the page." | — |
| Stale | "Cheapest now", "Listed", "Where to sell … Listed now", "Current listings". The only stamp is the muted "Data 2 Dec → 5 Dec" (`1403-1404, 1588, 1424`). Verified (screenshot). | Old data looks fresh | When not live: a "Not live" chip in the drawer head; labels read "Cheapest (5 Dec 12:04)" and "Listed at 12:04". The listings already show "snapshot of …" (`1575`). | — |
| Date filter on | "date filter on" tag (`1424`) | Good | Keep | — |
| Where to sell, no sales data | "not watched yet" (`1585`) | Good partial | Keep | — |
| Item alerts empty | Blank (`1611`) | Missing | "No alerts for this item." | — |
| Add alert with no value | The value box takes focus, nothing else (`1625`) | Silent | Inline: "Enter a price in gold." | — |

### 3.15 Alerts panel (`renderAlerts`, `app.js:371-387`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| Empty | "No alerts yet." (`377`) plus the footer "Set alerts from any item's chart panel…" (`index.html:59`) | OK | Keep | — |
| Not live | Alerts are checked after each new snapshot; nothing says no new snapshots are coming | Missing | "Alerts are paused: no new snapshot since 5 Dec, 12:04." | Cause action from STALE |
| Browser notifications refused | Silent | Minor | "Browser notifications are off for this page." | — |

### 3.16 Phone: sign-in and the read-only session

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| Sign in | "Enter the Phone access password you set on your PC." / "Wrong password." / "Too many attempts. Try again in N seconds." (`index.html:14`, `remote.py:111, 121`) | Good | Keep | **Sign in** |
| Session expired | 401 opens the sign-in box; tables briefly show "Sign in first." (`app.js:43-45`) | OK | Keep | — |
| A PC-only action reaches the server | "That setting can only be changed on the PC itself." (`server.py:204`) | Good | PHONE_READ_ONLY title | — |
| Messages pointing at hidden controls | "Add your Blizzard API key in Setup first." (`473`), the banner (`72`), the warning (`340`), "Restart now" (`342`), "turn on background collection in Setup" (`990, 1061`) | Dead ends | On the phone, add "on your PC" and drop buttons that are hidden | — |

---

## 4. Addon views

Same columns. The window header (§4.0) carries the global states; the tabs shouldn't repeat them.

### 4.0 Main window header and Refresh (`UI.lua`, `Core.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No app data | "No data from the app yet" (red) (`UI.lua:577`) | OK as a title; the tabs each add their own variant (§2.3) | NO_APP_DATA title; tabs show only their view noun | Hover: the NO_APP_DATA action |
| Live | "prices 2-5 Dec, newest 40 min ago" (`Core.lua:92`) | Good (R1) | Keep | Hover shows the source and snapshots (`Core.lua:96-117`) |
| Stale | "prices 2-5 Dec: not live, newest 3h old" (orange) (`90`). Hover: "Not live: the newest snapshot is 3h old. While the app runs it gets a new one every hour; type /reload to load it." (`112`) | Good, but the hover assumes the app is running | Hover: "…If the app is running, /reload loads its newest. If not, start it on your PC." | — |
| Old data without a range | "prices 5h old: /reload for newer" (`83`, 3 h) | Threshold | 2 h | — |
| Another character's data | Nothing here (only `Settings.lua:308`) | Missing | OTHER_CHARACTER in the header: "plan for Brumboldt" (amber) | Hover: the action |
| Refresh | The tooltip differs at an auction house and away from one (`UI.lua:503-520`) | Good | Keep | — |

### 4.1 Quests (`Quests.lua:777-895`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No app data | "No data from the WoW Gold Finder app yet." / "In the app: Setup -> In-game addon -> Install addon, then type /reload here." / "Once the app has sent its data, the best gold-making tasks for you appear here." (`782-785`) | Telling you to *install* the addon from inside it is odd | NO_APP_DATA | /reload |
| Empty | Summary "Nothing worth doing right now with these choices." (`818`). List: "No proven tasks fit right now. Try another ranking, "+ unproven", or check back after the next auction snapshot." (`893-894`) | Good | Keep | Click "+ unproven" |
| Stale, away from an auction house | "Newer prices are ready: click Refresh." (orange, after 1.1 h) (`832-833`) | **Misleading**: the addon can't know newer prices exist | From 2 h: "Prices are {age} old. If the app is running, Refresh loads its newest." | Refresh |
| Away from an auction house, fresh | "Prices can change fast: at an auction house, Refresh checks them live." (`835`) | Good AWAY_FROM_AH | Keep | — |
| At an auction house: scanning / checked | "Asking the auction house for a full scan…", "Scanning the whole auction house… N%", "Checking live prices… (N to go)", "Checked live just now: N still there, N gone." (`825-831`) | Good | Keep | — |
| Task gone (checked live) | The row shows "gone", "cheapest now X, the task needed Y or less" (`875-890`) | Good | Keep | — |
| My party, not in a group | "…Planning for your party (1)…" (detail line, `Quests.lua:840-842`) | Misleading | NO_GROUP: "My party is on, but you're not in a group: planning for just you." | Switch to Just me |
| In a raid | The same, because raid members are excluded (`Party.lua:23`) | Missing | "Raid groups aren't counted: planning for just you." | — |

### 4.2 Crafting (`Crafting.lua:233-331`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No app data / older app | "No crafting data from the app yet." / "…Install addon (or Update), then type /reload here." (`239-242`) | Inconsistent | NO_APP_DATA or NEEDS_NEWER_APP | — |
| No crafting profession | Skills line: "No profitable crafts for your professions right now." (`258`); the list says "Nothing profitable to craft at your skill right now. Try "Coming up"." | Misleading: the cause is no profession | NO_PROFESSION: "**No crafting profession the app knows about.** Learn one in game, or set it in the app (My Character)." | — |
| Empty, "Can make now" | "Nothing profitable to craft at your skill right now. Try "Coming up" or "+ unproven"." (`280`) | Good | Keep | — |
| Empty, "Coming up" | "No profitable crafts unlock in your next 50 skill points." (`283, 327`) | Good | Keep | — |
| Filtered to nothing | 'No crafts match "x".' (`320`) | **Good: the model for FILTERED** | Add "Clear the search box." | — |
| Unproven hidden | "No proven crafts here, but 3 unproven ones: click "+ unproven" to see them (priced from asking prices, so riskier)." (`322-323`) | Good | Keep | — |
| Dropped (checked live) | "N dropped: their cheap materials are gone (checked live)." (`279`) | Good | Keep | — |
| Stale | Only the header; profits carry no age | Covered by the header | — | — |

### 4.3 Deals, with sub-views Flips / Vendor / Cross-AH / Disench. / From vendor / Crates / Writs (`Deals.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No app data / older app | "No deals from the app yet: in the app, Setup -> In-game addon -> Update, then type /reload." / "Once the app has sent its data, every deal it finds appears here." (`320-322`) | Inconsistent | NO_APP_DATA or NEEDS_NEWER_APP | — |
| Empty (task views) | Summary "No deals here right now." (`157`). List: "No proven deals here right now. Try "+ unproven", or check back after the next auction snapshot." / with unproven: "Nothing here right now. Check back after the next auction snapshot." (`189-190`) | Good when truly empty | Keep | — |
| Filtered to nothing (search box, or Where = My faction / Blackwater) | The same texts | **Misleading** | FILTERED: 'No deals match "{q}" on {where}. {n} deals in all.' | Clear the search, or Where: Both AHs |
| Disenchanting without Enchanting | "needs Enchanting" tag (`160`) | Good NO_PROFESSION | Keep | — |
| Stale | "likely gone" badge from the half-life and the snapshot's age (`25-31, 176`) | Good mitigation | Keep | — |
| Crates / Writs / From vendor empty | "No Waylaid Crate prices yet." (`244`); "No Craftsman's Writs listed right now." (`273`); "Nothing to buy from vendors and resell right now." (`306`) | OK | Keep | — |
| Clicking a crate or writ away from an auction house | Nothing happens (`236, 270`); the tooltip says "Click (at an auction house): search for…" (`228, 261`) | Silent | Same feedback as Market: "Open an auction house to search for it." (`Market.lua:547`) | — |

### 4.4 Gathering: Routes / Level up / Coming up / Skinning / Fishing (`Gathering.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No app data | "No gathering data from the app yet." / "…Install addon, then type /reload here." (`269-273`) | Inconsistent | NO_APP_DATA | — |
| No gathering profession | Skills: "You have no gathering professions (Mining, Herbalism, Skinning, Fishing)." (`287`). Routes: "No zones for your gathering skills yet." (`323`) | "yet" | Routes: NO_PROFESSION, "Learn one from a trainer: Coming up lists where." | Coming up |
| Level up empty | "No gathering profession to level (or nothing left to learn from nodes)." (`213`) | Two causes in one line | Split: NO_PROFESSION / "You've learned all you can from nodes." | — |
| Coming up empty | "Nothing new to unlock for your gathering skills." (`224`) | OK | Keep | — |
| Skinning / Fishing | "You don't have Skinning." / "No zones with creatures you can skin at your level." (`251`); "You don't have Fishing." / "No fishing zones for your skill." (`261`) | **Good** | Keep | — |
| Here line | "Here in X: nothing you can gather" (`293`) | Good | Keep | — |
| Loop not available | "No loop for X at your skill right now." (`206`) | OK | Keep | — |
| Skinning click, creature unknown | "The encyclopedia doesn't know X yet: type /reload once the app has written it." (`247`) | Reload vs restart | ADDON_RESTART if the encyclopedia file is the stub | — |
| Party | "(whole party)" (`287`) | Good | Keep | — |

### 4.5 Farming: Gold / Experience / Quests (`Farming.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| Gold, no data | "No farming data from the app yet." / "…Update, then type /reload here." (`430-433`) | Inconsistent | NO_APP_DATA | — |
| XP, no encyclopedia | "No creature data from the app yet." / "…Update, then restart WoW once (the encyclopedia is a new file)." (`320-323`) | Correct, but disagrees with Enemies | ADDON_RESTART when the file is the stub | — |
| Quests, no data | "No quests from the app yet." / "…Update, then type /reload here." (`377-380`) | Inconsistent | NO_APP_DATA or NEEDS_NEWER_APP | — |
| Gold empty | "No creatures with recorded loot around your level yet." / "No easy creatures with recorded loot near your level." (`471-472`) | Good | Keep | — |
| XP empty | "No creatures giving XP around your level are known." (`369`) | OK | Keep | — |
| Quests for another level | "The app sent quests for level 33. Type /reload: the app reads your level and sends the quests for it." (`411-412`) | **Good partial message** | Keep | /reload |
| Quests empty | "No quests for your faction around this level that you haven't done." (`413`) | Good | Keep | — |
| Kill speed / XP formula not measured | "Kill speed is an estimate until you've fought a bit (3 of 10 kills measured)." (`441`); "XP per kill: the Classic formula until 10 kills are measured (3 so far)." (`340`) | Good | Keep | — |
| Planning ahead | "(planning ahead)" (`335, 384, 438`) | Good | Keep | — |

### 4.6 Enemies (`Encyclopedia.lua`, `Mobs.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No encyclopedia | Detail: "No creature data from the app yet: in the app, Setup -> In-game addon -> Update, then type /reload." List: "Once the app has sent its encyclopedia (a new file: restart WoW once after updating the addon), every enemy appears here." (`299-301`) | **Contradicts itself** (reload, then restart) | ADDON_RESTART if `Bestiary.lua` is the stub, otherwise NO_APP_DATA | — |
| Zone empty | "No hostile creatures known in this zone." (`332`) | Good | Keep | — |
| Filtered to nothing | 'No creatures match. Try "All" or another search.' (`333`) | Good | Keep | — |
| Detail: no moves / no drops | "Moves: none seen yet (the addon notes them when you fight it)." (`117`); "No item drops recorded." (`132`) | Good | Keep | — |
| Model not loaded | A blank square; the tooltip says "The game shows creatures it has seen nearby." (`265`) | The blank looks broken | Text in the square: "Model appears once you've seen it in game." | — |
| Track, creature unknown / no spawns | "That creature isn't in the app's encyclopedia yet (/reload after the app's next update)." / "X: no known spawn points." (`Mobs.lua:375, 380`) | Reload vs restart | As NO_APP_DATA / ADDON_RESTART | — |

### 4.7 Market: chips, Alerts, item detail, alert editor (`Market.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No app data | "No market data from the app yet: in the app, Setup -> In-game addon -> Update, then type /reload." / "Once the app has sent its data, the market appears here." (`609-611`) | Inconsistent | NO_APP_DATA | — |
| Chip empty | "Nothing here right now." (`680`) | Too generic: with a pattern picked it's FILTERED; on Blackwater with no data it's PARTIAL | FILTERED: "No items show {pattern} right now." PARTIAL: "Blackwater: no data from the app." | All patterns |
| Search, no match | "No item names match. (Only items the app has data for can be found.)" (`676`) | Good | Keep | — |
| Watchlist empty | "Nothing on your watchlist yet. Shift-click any item to star it." (`677`) | Good | Keep | — |
| Alerts empty | "No price alerts yet. Open an item (click it) and press Alert, or set them in the app's Market tab." (`679`); chip tooltip "(set them in the app's Market tab)" (`16`) | **Inconsistent with the app**: alerts are set on any item's panel (`index.html:59`) | "…or on any item's panel in the app." | — |
| Alerts fired, empty | "No alert has gone off yet." (`678`) | Good | Keep | — |
| Alert pending | Right column "new"; tooltip "Set here: the app starts checking it after your next /reload." (`Market.lua:306`) | Good | Keep | — |
| Detail, stale | "Cheapest now: X (app data)" (`339-341`) | "now" on snapshot data | "Cheapest at 12:04 (app data)" / "Cheapest now: X (live)" after a scan | — |
| Detail, no sales / no history | "no sales seen yet" (`343`); "No price history for this item in the app's data." (`364`) | Good | Keep | — |
| Search away from an auction house | "Open an auction house to search for it." (`547`) | **Good AWAY_FROM_AH** | Keep | — |
| Alert editor | Help "cheapest now X" / "now N listed" (`430-433`); bad value: "Enter an amount like 1g 20s (or 1.2 for gold), or a number of units." (`414`); saved: "Alert set: … The app checks it every hour from your next /reload." (`243`) | "now" on snapshot data; the rest is good | "cheapest at 12:04: X" | — |

### 4.8 Party (`Party.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| Solo | "You're not in a party." (`247`) | Good | Keep | — |
| In a raid | "You're not in a party." (raid excluded, `23`) | Misleading | "Raid groups aren't counted: party plans use a 5-player party." | — |
| Member not known | Row: "professions not known yet: click Sync with app"; tooltip: "Click Sync with app, wait about 30 seconds, then /reload. (Characters appear in Blizzard's data from level 10, after they log out once.)" (`182-190`) | Good | Keep (MEMBER_UNKNOWN) | Sync with app |
| Added, waiting | "waiting for the app" / "Looked up by the app at your next /reload (Sync with app), then /reload once more." (`222-223`) | Good | Keep | — |
| Not found | "not found" / "Blizzard's data doesn't have this character: check the spelling, or they're under level 10 or haven't logged out yet." (`232`) | Good | Keep | — |
| No app data | Every member shows "not known" and nothing explains why | Missing | Info line: "The app hasn't sent data yet, so it can't know your party's professions." | — |

### 4.9 Settings: General / Advanced (`Settings.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No app data | "No data from the app yet: these settings reach the app once it's connected (Setup -> In-game addon)." (`300`) | OK | NO_APP_DATA short form | — |
| Changed here, not sent | "Changed here: click "Send to the app" (it reloads your interface). About a minute later, click Refresh (or /reload) to get the app's lists with the new settings." (`302-303`) | Good | Keep | Send to the app |
| In sync | "These match the app. Change one, then click "Send to the app"." (`305`) | Good | Keep | — |
| About line | "Addon 1.10.0. App data for Brumboldt-Doomlet, written ~3h ago." / "not written yet" (`308-309`) | Good; it's the only place another character's data shows | Amber when it's not the logged-in character | — |
| Advanced: date entry | "Type dates like 3 Dec or 03/12 (optionally 3 Dec 18:00)." / "Type a From or a To date first." (`166, 169`) | Good | Keep | — |

### 4.10 Chart window (`Chart.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No chart for this item | "No chart for this item in the app's data yet. It's now on the app's list: the app adds it after your next /reload, and it shows here after the reload after that (a minute or two later)." (`522-523`) | Good when the app is connected. **Misleading** when there's no app data at all. | No app data: NO_APP_DATA. Otherwise keep. | /reload |
| No daily history | "No daily history for this item yet: the app keeps one candle a day (your faction's house)." (`198`) | Good | Keep | — |
| Filtered (houses or range) | "No price history for this item in the chosen houses and range." (`225`) | **Good FILTERED** | Keep | — |
| House with no data | Button label "{house} (none)" (`342`) | Good partial | Keep | — |
| Listings | "Listed now at Horde AH:" plus "snapshot {time}" (`303, 311`); "Horde AH: nothing listed" (`302`) | "now" on snapshot data (the stamp below helps) | "Listed at Horde AH, {time} snapshot:" | — |
| Footer | "History {from} - {to} from the auction house API (hourly snapshots)  not live" (`388-389`) | Good (R1) | Keep | — |

### 4.11 Tooltips: item (`Tooltip.lua`) and enemy (`Mobs.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No app data / item not in the data | Nothing is added (`Tooltip.lua:10, 16`) | Fine: tooltips shouldn't nag | Keep | — |
| Stale (item) | "prices ~5h old - /reload after the app updates" (from 3 h) (`47`) | Threshold | From 2 h: "prices {age} old: not live" | — |
| No chart | "(no chart yet) Alt-click: price chart" (`50`) | Good | Keep | — |
| Enemy unknown | Nothing is added (`Mobs.lua:410-413`) | Fine | Keep | — |
| Enemy, stale | "values from prices ~2 days old" (from 24 h) (`Mobs.lua:439`) | Threshold | From 2 h, the same short form | — |
| Enemy grey | "No XP at your level" (`436`) | Good | Keep | — |

### 4.12 Auction house panel: Buy / Sell / Deals (`AuctionHouse.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| Auction house closed | The panel is hidden (`222`) | Good | — | — |
| No app data | "No data from the app yet." / "In the app: Setup -> In-game addon -> Install / Update, then /reload." (`145-146`) | Inconsistent | NO_APP_DATA | — |
| Buy empty | "Nothing to buy here." / "Your plan buys at your faction's auction house." (at Blackwater) / "Start a quest from /wgf to fill this list." (`68`) | Good | Keep | — |
| Sell empty | "Nothing in your bags worth selling." (`122`) | OK | Keep | — |
| Deals empty | "Search for something." / "Listings under your plan's price, or 20%+ under market value, show up here." (`130`) | Good | Keep | — |
| Age | "app prices from 3h ago" (`165`, always grey) | Never warns | From 2 h, amber: "app prices {age} old: not live; Scan now checks live" | Scan now |
| Scanning / cooldown | "Asking for a full scan…", "Scanning the whole auction house… N%", "Checking live prices… (N to go)", "Live prices checked just now" (`158-163`). Tooltip: "Next full scan allowed in N min…" (`183-184`). Messages: "The auction house didn't send a full scan (Blizzard allows one every 15 minutes)…" / "Full scan available again in N min…" (`Live.lua:101, 261`) | Good | Keep (SCAN_COOLDOWN) | — |

### 4.13 Quest tracker and route line (`Quests.lua:475-616`, `Navigate.lua`)

| State | Today | Problem | Proposed wording | Offered action |
|---|---|---|---|---|
| No quests | Hidden (`616`) | Good | — | — |
| Quest accepted long ago | Steps keep the prices from when you accepted: "Buy 5 X for 2s or less each at Horde AH" (`433-434`). No age anywhere. | Old data looks fresh | The quest title's tooltip: "Accepted 2 days ago, with prices from the 5 Dec 12:04 snapshot." After 2 h, a grey "(old prices)" after the title. | — |
| Item names still loading | "item 1234" (`UI.lua:421`) | OK placeholder | Keep | — |
| Line, ground not read yet | "The line here follows mapped cliffs only for now: the app is reading this zone's ground. Type /reload in a minute or two for a line that walks around every cliff." (`Navigate.lua:637-638`) | Wording OK. This is a "load later" flow, which your preloaded-data rule argues against. Out of scope here. | — | — |

---

## 5. Defects found on the way (not wording)

These turned up while auditing states. They're bugs, not wording proposals; they're listed here so they don't get lost.
Fixing them doesn't change any designed behaviour.

| # | Defect | Where | Evidence |
|---|---|---|---|
| D1 | Farming "Best drops" shows **NaN%** for every drop. `dropsText` reads `x.chance`, but `/api/farming` drops carry `rate` (Encyclopedia drops carry `chance`). | `app.js:808`; `app.py` `run_farming` | Screenshot and curl |
| D2 | Gathering and Forever never show a spinner or an error: `cached()` and `loadTab` target `#<tab>-table`, which those tabs don't have. | `app.js:420-421, 427-428` | Forced a 500: the old content stayed |
| D3 | A date range with no snapshots makes the not-live banner read "between 1 Jan 1970 and 1 Jan 1970" (`fmtDay(null)`). | `app.js:72` with `dr.from = null` from `app.py:478` | Code reading |
| D4 | The drawer keeps the previous item's numbers while the next one loads, or after it fails. | `app.js:1367, 1384` | Code reading |
| D5 | Text-filtered tables show the view's "nothing exists" message; the unproven count ignores the filter. | `app.js:272-273, 456` | Screenshot (Flips) |
| D6 | Empty sub-cards show before data and in state blocks (Shopping list, Level up fastest, Coming up, Skinning, Fishing, Disenchanting, Writs). | `index.html:92, 151-155`; Forever cards | Screenshots |
| D7 | Polling errors are swallowed, so the header's "x min ago" freezes when the server stops. | `app.js:1644` | Code reading |
| D8 | Farming Gold/XP's empty message ignores `has_data`. | `app.js:840, 852` | curl at level 80 |
| D9 | The Party tab and party plans treat a raid as "not in a party". | `Party.lua:23, 247` | Code reading |
| D10 | Clicking a crate or writ away from an auction house does nothing. | `Deals.lua:236, 270` | Code reading |

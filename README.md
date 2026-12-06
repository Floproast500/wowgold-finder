# WoW Gold Finder for WoW: Forever

Find ways to make gold in WoW: Forever that fit **your** character: your professions and skill levels, your faction and ruleset, the gold you have to spend and the time you have to play.

It reads the auction houses through Blizzard's official API, keeps its own price history, and checks what actually **sells** (not just what people ask for) before recommending anything. It plans your gold and your time, finds the best gathering routes for your skill, and comes with an **in-game addon** that brings it all into WoW: prices in tooltips, a panel next to the auction house, and gold-making quests with waypoints, solo or with your party. Everything runs on your own PC; you can also reach it from your phone.

**Using an AI assistant?** Give it this repository's link: [AGENTS.md](AGENTS.md) tells it how to install the app and the addon, walks you through setup with a checklist, and explains how everything works.

---

## Contents

- [What it does](#what-it-does)
- [Setting it up](#setting-it-up) (about 5 minutes)
- [Using it](#using-it)
- [The in-game addon](#the-in-game-addon)
- [Phone access](#phone-access)
- [Sharing it with friends](#sharing-it-with-friends)
- [Updating](#updating)
- [How the numbers work](#how-the-numbers-work)
- [Troubleshooting](#troubleshooting)
- [Privacy and uninstalling](#privacy-and-uninstalling)
- [Data sources and licences](#data-sources-and-licences)
- [For developers](#for-developers)

---

## What it does

| Tab | What you get |
|---|---|
| **Plan** | The best mix of trades, crafts and gathering for your gold and time, three ways: **return on gold**, **profit per hour of play**, or **quickest gold** (what you'll have back within a day). Tasks never compete for the same listings or buyers, partial buys are scaled to fit your gold, and a shopping list goes to the in-game addon. **Solo or Party**: party plans use everyone's professions (gold stays private). Expected profit counts only what's likely to sell within 2 days, with "if it all sells" next to it. **Track record**: every hour the app writes down the Plan as if you'd followed it and, a day later, checks it against what buyers actually paid. |
| **Deals** | Quick trades, one section each: **Flips** (underpriced listings you can buy and relist, sized to what actually sells in a few days), **Cross-AH** (price gaps between your faction's auction house and the neutral Blackwater one in Booty Bay, Gadgetzan and Everlook), **Sell to vendor** (listings cheaper than what a vendor pays), **Buy from vendor** (everyday goods a vendor sells for less than they fetch), **Disenchant** (gear worth more as enchanting materials), **Crates** (the cheapest way to earn **Merchant's Favor** with Waylaid Crates, and whether to **open or sell** clams, trunks and lockboxes) and **Writs** (Craftsman's Writs). Cheap listings that usually vanish fast are marked **likely gone** and sort last. |
| **Crafting** | Recipes you can make, ranked by profit. Reagents are priced the cheapest way: buy on the auction house, buy from a vendor, or craft them yourself (e.g. smelt your own bars). Respects cooldowns (one Arcanite transmute per 47h), doesn't suggest more than the market can absorb, shows the recipe item and crafting station a recipe needs. **Coming up** lists the crafts that turn profitable in your next 50 skill points, and **Where to train** says when you can **train now**. |
| **Gathering** | Where your Mining, Herbalism, Skinning and Fishing make the most gold at your skill, valued at what buyers pay on your auction house: gold per hour, nodes per hour, skill-ups per hour, a **route** through each zone's best spots (with the nearest mailbox), **fishing pool** loops (schools and wreckage), how long it takes to get there from where you are (flight paths, boats and zeppelins counted), the fastest places to level, what your next skill points unlock and where to train. Contested zones are marked. Solo or with your party. |
| **Farming** | The creatures around your level worth the most **gold** an hour (money plus everything they drop, at recorded drop rates and your prices) or **XP** an hour (rested XP and your own kill speed counted, each creature's walk from how close its spawns are), plus the **XP quests** worth the most XP or the most **gold** (reward items counted) at your level, who gives them, what to do where, how long they take (timed by players, or estimated from the kills and the walking) and who takes them back, and how long it takes to get to each. Contested zones and the zones for your level are shown. Pick any level to plan ahead. |
| **Enemies** | Every hostile creature in WoW: Forever: level, where it lives, what it drops and how often, money, how hard it is at your level, gold and XP an hour, respawn times, rares. Click one for its page; **Track in game** sends it to the addon. |
| **Market** | Every item with 24h/7d change, sparklines and a watchlist, in the addon's views and order: **Patterns** (all of them, or the one you pick), **Gainers**, **Losers**, **Fastest selling**, **Most listed** and **Watchlist**. Click any item for a chart: candles (1H/6H/1D) for one auction house with the others as lines, moving averages, the price buyers actually paid, sales volume and the order book. Set **price alerts** from here. |
| **Patterns** | A stock-app-style pattern finder: dips, spikes, trends, breakouts, oversold/overbought, ranges, plus the time of day the market is cheapest. Each pattern builds a track record of how often it worked on *your* auction house: buy patterns count as worked only when a real buyer paid 3%+ more within a day, after the cut. |

---

## Setting it up

### 1. Download and install

Get the newest release from the [Releases page](https://github.com/Floproast500/wowgold-finder/releases/latest):

| Your computer | Download | Then |
|---|---|---|
| **Windows** 10/11 | `WoWGold-Finder-…-windows-installer.zip` | Unzip it and double-click **`Install.bat`** |
| **Linux** | `WoWGold-Finder-…-linux-installer.run` | In a terminal: `sh WoWGold-Finder-…-linux-installer.run` |
| Anything with Python 3.9+ installed | `WoWGold-Finder-…-source.zip` | Unzip it and run `python3 run.py` |

The installer:

- installs the app for your user (Windows: `%LOCALAPPDATA%\Programs\WoW Gold Finder`; Linux: `~/.local/share/wowgold-finder`). No admin rights are needed, and Python comes included.
- adds shortcuts: the Start menu and the desktop on Windows; the app menu and a `wowgold-finder` command on Linux.
- **installs the in-game addon**: it looks for WoW: Forever by itself (Battle.net's own install records, the usual folders, and Wine/Proton/Lutris/Bottles prefixes on Linux) and asks nothing when it finds it. If it can't find it, it asks for the folder: type or paste it, or pick it in a window. Choose the `_forever_` folder inside your World of Warcraft folder; the World of Warcraft folder itself works too. Leave it empty to skip the addon. Options for scripts: `--wow-dir DIR`, `--no-addon`, `--yes`.
- **downloads the past 7 days of prices** (the shared prices), so the app has them on its first start (`--no-prices` skips it; the app then gets them itself).
- adds an uninstaller: Windows Settings → Apps → WoW Gold Finder; on Linux `wowgold-finder-uninstall`.
- on a new install, switches on **Collect prices in the background** (an update keeps your choice), then opens the app.

Prefer not to install? The Windows zip also runs straight from its folder (double-click **`WoWGold.bat`**), and so does the Linux `…-linux-x64.tar.gz` (run **`./WoWGold.sh`**). Keep the folder somewhere you can write to (not *Program Files*).

The app opens in your web browser at `http://127.0.0.1:8650`. The browser tab is just the window: the app itself runs on your PC, and nobody else can open it.

### 2. Get a free Blizzard API key

Playing on a US PvP realm? Then this step is optional: the app gets every hour's prices from the **shared prices** (see below) without a key. A key adds your own checks every hour, other rulesets and regions, and character import.

The app reads auction data through Blizzard's official API, which needs a free key:

1. Go to **<https://develop.battle.net/access/clients>** and log in with your Battle.net account.
2. Click **Create Client** and fill in:
   - **Client Name**: anything, but it has to be unique across *all* Battle.net users, so make it personal, e.g. `yourname-gold-finder-4821`. If **Save** shows **500 INTERNAL_SERVER_ERROR**, the name is taken: pick another.
   - **Redirect URLs**: leave empty.
   - **Service URL**: leave empty and tick **I do not have a service URL for this client**.
   - **Intended Use**: something like: *"Personal desktop app running on my own PC. Reads WoW auction house, item and recipe data with the Game Data API to find crafting and trading opportunities for my characters. Not a public website."*
3. Click **Save**, then copy the **Client ID** and **Client Secret**.
4. In the app, open **Settings**, paste both, and click **Save & test**.

The first download takes a few minutes (it also looks up thousands of item names). After that, updates take seconds.

### 3. Tell it about your character

Open **My Character**:

- **Easiest:** type your character's **name and surname** and click **Import**. That fills in your ruleset, faction, professions, skill levels and the exact recipes you know. (Characters show up in Blizzard's API from level 10, a while after you log out.)
- **Or** pick your ruleset and faction and add your professions with their skill levels by hand.
- On the **Plan** tab, set **Spend**: recommendations are sized to it.

### 4. Optional: the in-game addon and phone access

See [The in-game addon](#the-in-game-addon) and [Phone access](#phone-access).

### 5. Optional: collect prices in the background

The app gets smarter the longer it watches the market (price history, trends, which items really sell). The installer turns this on for a new install; otherwise, in **Settings**, turn on **Collect prices in the background**: it then starts silently, with no window, whenever you log in to your PC, and saves every new hourly snapshot even when the page is closed. Open the app any time with `WoWGold.bat` / `WoWGold.sh`; it connects to the background copy instantly.

- **Windows:** adds a "WoW Gold Finder" entry to your startup apps (no admin rights needed; you can see it in Task Manager → Startup apps).
- **Linux:** installs a systemd *user* service (`systemctl --user status wowgold-finder`), or an autostart entry on systems without systemd.

---

## Using it

- **Which days the numbers come from** is in the bar under the tabs: where the prices come from, the first and newest snapshot, and their age. It turns amber when the newest snapshot is over 2 hours old, so old data never looks live. **Date range** (All, 24h, 3 days, 7 days or your own dates) picks which snapshots every view uses.
- **A fresh install isn't empty**: it downloads the past 7 days of shared prices while installing (or on its first start), so sales rates and charts work from the start, in the app and in the addon. Until you pick your ruleset, the app uses the one those prices are from. Without internet on the first start it uses the older copy that comes with the app (dated, never shown as live). Market data only: no API key, profile or character.
- **Shared prices**: the app's own collector saves every hourly snapshot of the US PvP auction houses from Blizzard's API to this repository (the `feed` release), keeping the past 7 days. At :13, :33 and :53 the app fills any hour of those 7 days it missed (PC off, asleep, no key), exactly as if it had checked itself. With a key, your own checks come first and the shared prices only fill gaps. It only downloads. Turn it off in **Settings** → **Shared prices**.
- **Start with Plan, Deals and Crafting.** Rows marked **sales ✓** are backed by real sales on your auction house. Rows without proof are hidden until you click **Include unproven** (one switch for every tab).
- **Click any item** for its chart, order book and alerts.
- **Alerts** (🔔 in the top bar): from an item's chart panel, ask to be told when its cheapest listing drops to a price, its value rises to a price, a buy pattern appears, or supply runs low. Alerts are checked after every new snapshot and can show as desktop notifications.
- **Refresh** checks Blizzard for a new snapshot right away. Blizzard publishes one per auction house about once an hour; the app checks every 10 minutes by itself.
- **Restart app / Quit app** are in **Settings** (handy when the app runs in the background with no window). When the app has been updated, a **Restart now** button appears at the top.
- **Auction house costs** and **Estimates** (in **Settings**, under **Advanced**, as in the addon; each saves as soon as you change it): the auction house cuts and deposits, your usual auction length, price memory, and whether to also collect the other faction's auction house (on by default; it makes Blackwater prices more reliable).
- **Each tab has its own settings in its toolbar**, the same in the app and the addon, and a change shows at once: **Min profit** and **Min return** on Crafting, Deals and the Plan (each tab its own; 1g and 15% to start); **Max crafts**, **Own materials** and **Known recipes only** on Crafting; **Spend** on the Plan; **Competition** (the share of nodes or spawns other players get to first, 50% to start) on Gathering, Farming and Enemies; **Kills an hour** on Gathering's Skinning list, timed from your own fights unless you set it. Long lists come in pages (◀ 81–160 of 6,011 ▶).
- **Materials you have** (in **My Character**): ore, herbs and leather you gathered. Crafting uses them first and values them at what selling them raw would net you, so a craft only looks profitable if it beats selling the materials as they are (or choose "nothing" to count them as free). Each craft also shows how much it adds over selling the materials raw. The addon fills this in from your bags and bank.
- **Party** (in **My Character**): add the characters you play with by name and surname (read from Blizzard's API, level 10 and up). The addon adds whoever you group with automatically.
- **Your character stays current**: an imported character's skills and known recipes are read again every 30 minutes (Blizzard updates them when you log out), and the addon sends your live skills, zone and gold whenever you /reload or log out.

---

## The in-game addon

The addon brings the app into WoW. Addons can't use the internet, so the two talk through files: the app writes fresh prices into the addon after every snapshot, and the addon saves your skills, zone, gold, materials, party and quest results for the app whenever you `/reload` or log out.

1. In the app, open **Settings → In-game addon**. It finds WoW: Forever by itself (or enter the `_forever_` folder inside your World of Warcraft folder) and click **Install addon**.
2. **Restart WoW** once (new addons only load when the game starts). On the character screen, check **AddOns** → "WoW Gold Finder" is ticked.
3. That's it: when you're away (AFK), out of combat and outside instances, the addon reloads by itself to load the app's newest prices and send it your changes (the app updates the addon every hour). **Reload prices** in its window does it at once; **Reload by itself when away** in its Settings turns it off.

**Updating to 1.10:** the addon has new files (the encyclopedia, the chart window), so restart WoW once after updating; `/reload` alone doesn't load new files.

In game:

- **Glance, hover, click**: every list is one line a row: the name, the number it's sorted by and at most one short tag. Hover a row for the rest (what used to be its grey line, the tag explained); click it for its details, with its actions as buttons (**Start as a quest**, **Post to party chat**, **Price chart**, **Pin the nearest mailbox**) and **Back**. Shift-click still does the quick action (post to party, search, watch, track). Hints under the lists are a few words; hover them for more.
- **The item view (price charts)**: click an item in the Market tab, or Alt+click any item (in your bags or the Deals tab; the key is a setting), for its chart window: candles over 24 hours to all history, lines for what buyers paid, the cheapest listing and the average, volume, your faction's, the other faction's and Blackwater's prices side by side, the listings now, and where to sell it. **More numbers** has the indicators, the watch button stars it, and the alert button opens the alert editor right in the window. Every item the auction houses have listed has its chart from the first load. Under the item's name is its own text as the game shows it (else a line of plain facts). **Used in** lists the recipes it goes into: what each makes, the profession, the skill and where to learn the recipe (click one for the item it makes). **Drops in** lists where it drops, zone by zone, with the best chance and whether WoW: Forever's data verifies it (click one for its creature, or Gathering for nodes). Each has a switch in Settings.
- **Enemy tooltips**: hover a creature for what it drops (and how often), what that's worth, gold and XP an hour at your level, how hard it is for you, and the moves it has been seen using. The **Enemies** tab is the whole encyclopedia: search, filter by kind, type, level and drops, sort by ease, gold or XP; click one for its 3D model, drops, zones and moves; track it (a pin and a line to its nearest spawn) or farm it as a quest. Creatures that live inside a dungeon are listed with it and pinned at its entrance. For WoW: Forever's own creatures no source describes, the addon notes the level and elite or rare mark when you see them (Settings → Record enemy levels), and their 3D model when you target or hover them (Settings → Record creature models). A spinner shows while a model loads. If the game draws nothing for one named like a classic creature, the classic one's model shows instead (its hover says so).
- **Tooltips** show what buyers pay, the market value, how many sell a day, the Blackwater price, the profit if you can craft it, and your plan's buy limit; on clams, trunks and lockboxes, whether to open or sell them.
- **The auction house panel** (next to the auction house window): **Buy** lists your plan's shopping list and accepted quests (click a row for its details, Shift-click to search), **Sell** shows what in your bags is worth posting at what price (or vendoring instead), **Deals** highlights listings under your price limit, or 20%+ under market value, as you search. The panel stays on the view you pick; **Deals (3)** counts what it found. Each Buy row says where it comes from: the app's plan (ranked by return on gold) or your quest. A row's details have a **Buy** button (commodities: **Buy 20**, then **Confirm: 20 for 4g 10s**; gear: one click buys the cheapest listing at or under your limit) or a **Post** button (**Post 12 at 35s**, the deposit in its hover). Each click makes at most one purchase or post, never above your plan's price limit; a price over it, over your gold, or no price at all is refused and cancelled. The Plan's and Deals' details get the same Buy for a task's next purchase. The buttons work only at an auction house. `/wgf ah` turns the panel on or off.
- **Plan** (`/wgf` or `/wgf plan`, or the coin on the minimap): the best tasks for the gold in your bags, your live skills, where you are and who you're with. **Rank by** return on gold (the default), profit per hour or quickest gold; **Plan for** just you or your party; **Include unproven** adds tasks priced from asking prices. **Plan**, **Left out** (and why) and **Gone** (cheap listings gone at the auction house) each show a count. Accept one and it shows in a tracker with live progress: buying is counted from your bags, gathering routes place waypoints (TomTom's if you use it) and move to the next stop as you arrive. Posting, crafting and selling to a vendor tick their steps off by themselves (a click ticks one off by hand); right-click a quest to abandon it. When you finish, the app records how it actually went and uses that to make future estimates more realistic.
- **Gathering** (`/wgf gather`): your live skills, what you can gather where you are, the best zones for you right now (click one for its route, and start it as a quest) and the next unlock. Every stop on a route is a real spawn spot, the world map shows a dot for every spot a node can spawn on the route, and arriving at a stop tells you what to look for and moves the pin on. Fishing shows pool loops too (click one to fish it as a route), and a zone's tooltip says how long it takes to get there.
- **A line to follow**: whenever the addon points you somewhere, a dotted line on your minimap and world map shows the walk there from where you stand, over ground you can actually walk: the app ships a map of every zone's walkable ground, read from the game's own terrain (every 4 yards: gentle enough to walk, water you can swim, or a cliff) and from the bridges, tunnels, docks and piers built on it (the Booty Bay tunnel, the rope bridges in Thousand Needles). Between zones it goes through the passes. It finds a new line if you wander off. A lift is the purple part of the line. Upper floors of buildings aren't mapped, and in the capitals the line keeps to the terrain: a spot only reachable that way gets a line as close as the ground allows, and the rest is orange. Settings → Line to follow turns it off.
- **Crafting**: profitable crafts for your live profession skill, what unlocks in your next 50 points, skill-up colours, recipes you'd still need to learn (hover: a trainer and the skill it needs, a quest, or the recipe item and where it comes from; recipes nothing teaches on WoW: Forever are left out unless you know them); recipes you know always count as craftable now; click one for its details and start it as a quest. The addon reads the recipes you know when you open a profession window, and what trainers teach and merchants sell when you talk to them; it also counts what enemies drop for the ones no source has loot for (Settings → What the addon records).
- **Farming**: choose **Gold**, **XP** or **XP quests**; each row shows the number it's sorted by. Gold: the creatures around your live level that make the most gold an hour: money plus every item they drop, at their drop rates (an item seen 5 or more times on a creature: verified, what WoW: Forever players' kills dropped; any other rate is an assumption, made from the classic 1.12 loot tables scaled to what WoW: Forever players see, from similar WoW: Forever creatures, or from Forever's own drops around that level, and corrected by the kills there are; a creature is tagged **verified** when verified rates and money make up 80% of its value a kill, else **assumption**, listed after the verified ones, and its hover says how each assumption was made) and your auction house prices, times how many you can kill an hour. Kill speed starts as an estimate for your level and is replaced by your own: the addon times your fights and the time between kills. World drops (forever-db's list of items that can drop anywhere at that level) are pooled across every recorded kill at that level; quest items aren't counted, nor a 1.12 drop rate the creature's own recorded kills rule out. Click one for its details and farm it as a quest: its spawn spots go on your map, a line leads you there, and kills are counted. XP: XP an hour with your rested XP and time to level, sorted by XP an hour, per kill, kills an hour or loot; the quest walks the app's loop. XP quests: the quests worth the most XP (or **Most gold**: money plus reward items, an estimate) at your level that you can take: your faction's, race's and class's, with the ones you've done and the ones whose earlier quests you haven't done hidden; the tooltip says what it asks and who takes it back. XP an hour is timed by players or `~` an estimate. Its details pin who gives it, then where to go next once you have it, and who takes it back when it's done. **At level** works it all out for another level. Contested zones are orange, the other faction's red; hover the heading for the zones for your level. **Ctrl-click** a creature (or a Gathering route), or **Pin the nearest mailbox** in its details, to pin the mailbox nearest its loop; `/wgf mail` pins the one nearest you.
- **Gathering → Coming up** also says where to train: the nearest trainer for each profession, and **train now** once you're skilled enough for the next rank (click to pin them).
- **Getting there**: when the fastest way somewhere far starts with a flight path, a boat or a zeppelin (your faction's flight masters only, and once you've opened a flight map, only the paths you know), the line leads to the flight master or the dock first, says where to fly, and leads on from where you land.
- **Deals**: every flip, vendor flip, Cross-AH trade and disenchant the app finds (each a quest, checked live at the auction house), the cheapest Merchant's Favor per Waylaid Crate, and Craftsman's Writs.
- **Market**: search any item by name, patterns (dips, swings, breakouts), gainers, losers, best sellers, the most listed, your watchlist (shift-click to star; it syncs with the app) and price alerts; click an item for its item view. Set and remove **alerts** in game too (the app checks them every hour; the ones that went off show in **Went off**). Holidays coming up (from the game's calendar) show on this tab.
- **Plan extras**: profit within a day, gold left over, how your past quests went against their estimates (hover the summary), and the tasks the plan left out with why.
- **Live prices**: the button in the title bar reads **Reload prices** away from an auction house (it reloads your interface to load the app's newest prices) and **Scan** at one: it scans the whole auction house (Blizzard allows one full scan every 15 minutes; otherwise it checks just your tasks' items). Tasks whose cheap listings are gone drop out, and tooltips show the live price.
- **Settings** (only what every tab shares; what one tab uses is on that tab): **General** has which days prices come from, **Send to the app now** (the addon also sends your changes by itself when you're away) and updates. **In game** has the price chart key and a switch for every feature: tooltips (prices, enemies, list rows, travel times), the auction house (the panel, scanning when it opens, deal highlighting, the Buy and Post buttons), quests and the map (the tracker, steps ticking themselves as you post, craft and sell to a vendor, the next stop by itself, map pins, the line to follow, route dots, flight paths), chat (quest and pin messages, posting quests to your party and receiving theirs) and the rest (price alerts, reloading by itself when you're away, the minimap button). Your gold, bags and bank always go to the app. **Advanced** has the auction house cuts and deposits, your usual auction length, history days, whether to watch the other faction's auction house, your own dates, and the rest of the switches: each tooltip line, the panel's Buy and Sell, quests finishing by themselves, TomTom, sounds, the other chat messages and what the addon records. Every switch is on until you turn it off; hover one for what it does.
- The main window resizes: drag its bottom-right corner (right-click the corner for the normal size). The **fullscreen** button next to Reload prices (or `/wgf full`) fills the screen and goes back to the window you had; it's remembered across reloads. Every tab lays itself out for the size: rows of controls wrap and nothing overlaps.
- **Party mode** (`/wgf party`): only you need the app and the addon. Your party's names go to the app, which looks up their professions through Blizzard's API; after **Sync with app (reloads)**, the addon loads their professions by itself about 30 seconds later (the button counts down), and quests and routes use everyone's professions and show who does what. In a raid, the whole raid counts. **Shift-click** a quest to post it to party chat (or raid chat): its summary and its steps in 2 or 3 lines; party members who also run the addon can accept it under **Shared quests**. **People** lists who's with you, the people the app remembers and the ones waiting to be looked up; add someone by name and surname, and right-click (or Shift+click) someone to forget them.
- `/wgf help` lists every command; every tab has its own (`/wgf plan`, `deals`, `crafting`, `gather`, `farming`, `enemies`, `market`, `party`, `settings`, or their first letter). `/wgf sync` saves everything for the app and reloads.

---

## Phone access

Check prices and your plan from your phone, anywhere, with **Tailscale** (free). Tailscale connects your phone to your PC privately over HTTPS: nobody else can reach the app, no router settings change, and the app still only listens on your PC itself.

1. Install Tailscale on your PC and your phone (tailscale.com/download) and sign in to the **same account** on both.
2. In the app: **Settings → Phone access**, choose a password (8+ characters) and turn the switch on.
3. On the PC, run once in a terminal: `tailscale serve --bg 8650` (it keeps working after restarts).
4. On your phone, open the address Settings shows (or scan its QR code), e.g. `https://your-pc.your-tailnet.ts.net`, and sign in.

Phones stay signed in for 30 days (**Sign out all phones** in Settings ends that; a new password does too). From a phone you can use everything except settings that change the PC: the API key, background collection, the addon, phone access, restart and quit. Background collection should be on, so the app is running while you're away.

---

## Sharing it with friends

Send them the [Releases page](https://github.com/Floproast500/wowgold-finder/releases/latest) (or the original download), **not your own folder**. Your folder's `data/` contains your API key, profile and price history.

Each person creates their own free API key (step 2 above). It takes two minutes and keeps everyone's key private.

---

## Updating

- **From the app (easiest):** when a new version is out, an **Update 1.x.y** button appears at the top of the app, and the addon says so in chat. Click it (or **Settings → Updates → Update now**, or in game **/wgf → Settings → Update app + addon**). Either one updates both the app and the addon:
  1. downloads the new version and checks it isn't damaged,
  2. starts it on the side to make sure it works, and stops if it doesn't (nothing is changed),
  3. swaps it in, installs the new addon into WoW and restarts.

  Your API key, settings and price history (the `data` folder) are never touched. The version you had is kept in `data/updates/previous` until the next update. Afterwards, `/reload` in game, or restart WoW if the app says the addon has new files. A copy that runs from a git checkout updates with git instead: the same buttons fetch, try the remote's version on the side and fast-forward to it. They refuse while you have uncommitted changes or commits the remote doesn't have.
- **Installed:** run the new version's installer. It updates the app (and the addon) in place and keeps your API key, settings and price history. If the app was running, it's restarted.
- **Running from a folder:** unzip the new version into a **new** folder and copy the **`data`** folder from your old folder into it. If background collection is on, start the new version once (it points the startup entry at the new folder), then delete the old folder.

---

## How the numbers work

- **Auction houses.** Forever has no realms. Your shard or layer doesn't matter: every shard on your ruleset (Normal, PvP, Roleplay, Roleplay PvP) shares one Alliance, one Horde and one neutral Blackwater auction house. *Account region* (in Settings) is just your Battle.net region; importing a character sets it.
- **Snapshots.** Blizzard publishes each auction house about once an hour. The app keeps hourly history for 14 days and daily candles for a year.
- **Market value** is the typical cheapest price: the average of the cheapest 15-30% of listed units, ignoring outliers.
- **Proven sales.** Blizzard doesn't publish sales, so the app infers them by comparing hourly snapshots. An auction that disappears only counts as sold if it really looks bought:
  - it still had hours left (it didn't just expire);
  - no cheaper identical listing was left untouched (buyers take the cheapest of identical goods or gear first);
  - it wasn't re-listed: the same odd quantity back, a big lot split into big stacks, or gear back on a thin market, in the same hour or the next (a sale booked one hour is taken back if the goods return the next);
  - it wasn't priced far above the market here or at another auction house, and a lone gear listing with nothing to compare it against only counts if it's priced like gear really sells (up to 30× its vendor price);
  - on busy gear markets, pieces that vanish and come back at exactly the same price are one seller relisting;
  - it wasn't you: what you buy at the auction house (the addon notes it) is taken back out, since your buying isn't other people's demand.
  **Sales ✓** needs at least 3 separate auctions sold across 2+ hours (single gear items: 5 across 3+ hours), and still needs that **without its biggest hour**, so one burst can't prove an item. With no sale in the last 24 hours the mark goes and the price is capped at today's market value.
- **Sell prices** use what buyers typically paid: the lower of the average and the typical hour's price, no higher than in the last 6 hours or than today's market value, lowered when prices are trending down, and never above what a vendor charges. Thin Blackwater evidence leans toward what the other faction pays on its own auction house. Items without proven sales are never valued above the most anyone has actually paid at any of your auction houses, and gear nobody has bought at all gets no price.
- **Market value** is the average of the cheapest 15–30% of units, but never more than 3× the cheapest listing for gear or 10× for goods: past that, buyers paid near the cheapest price (checked on real sales), so a wall of silly asks can't set it.
- **Sizing.** Sold-per-day is measured over the hours each item was actually watched. Positions are sized to 2 days of a cautious lower estimate of it that allows for sales coming in bursts (several auctions bought at once count for less than spread-out sales). Gear and Blackwater rates count for 60%: the backtest showed them too optimistic.
- **Crash guard.** Goods are never relisted above today's market value, even when buyers paid more before: when a price is falling, what buyers paid lags behind.
- **Profit** subtracts the auction house cut (5% faction, 15% Blackwater) and the **deposits** you can expect to lose. Forever charges a share of the item's vendor price per posting (60% at faction houses, 300% at Blackwater, for 24 hours), refunded when it sells.
- **Return / day** is profit per gold per day your gold is tied up: a quick 20% beats a slow 30%.
- **Each row assumes you could spend your whole budget on it.** Pick the best few, not all of them.
- **Recipe skill levels** are estimates from the game client's data (shown as `~120`) unless you import your character.
- **Merchant's Favor** costs are crate + cheapest bundle − the silver the turn-in pays, per Favor. A crafted bundle, like a writ's item and an item's Crafting source in its tooltip and item view, counts only recipes Crafting would (one nothing teaches on WoW: Forever only if you know it). Favor amounts and crate contents come from community research (Dec 2026); they're in `wowgold/forever_data.json` if Blizzard changes them.
- **Likely gone.** The app measures how fast listings at each discount (under 50%, 70%, 85%, 95% of market value) disappear from your auction houses between snapshots. With the age of the newest snapshot that gives the chance a cheap listing is still there; under 50% shows **likely gone**, and the Plan counts only the expected share of its profit.
- **When it checks.** Each auction house publishes at about the same minute every hour (yours at :04). The app learns that minute and checks about a minute later, every 2 minutes while a snapshot is late, and at least every 10 minutes regardless.
- **Gathering** values a node at what its ore, stones, gems and Forever's Scarce materials sell for on your auction house (after the cut; anything beyond what sells in about 3 days is valued at vendor price). Gold per hour assumes a loop through the zone's best spots (from every known spawn point), your travel speed, about 5 seconds per node and a share of nodes taken by other players (50% by default). Treat it as a ranking of zones, not a promise. Node locations, zones and skinnable creatures come from [forever-db](https://github.com/Woulve/forever-db) (community data, GPL-3.0, downloaded once a week); chances from forever-db's 1.12 loot tables where it has them, quantities and the rest (Forever's Scarce materials, Pristine Leather where forever-db hasn't measured it) from Classic loot tables (in `wowgold/gathering.json`). Skill colours follow Forever's thresholds (herbs stay useful 15 points longer than in Classic).
- **Farming** values a kill at the money it drops plus every item at its recorded drop rate (forever-db's WoW Forever kill recordings, shrunk toward zero when there are few; world drops, forever-db's list of items that can drop anywhere at that level, are pooled across every recorded kill at that level; quest items are left out, and so is a 1.12 rate that WoW: Forever's own recordings rule out: an item never seen in 20 or more kills where that rate would have shown it with 99% odds), at your auction house's prices. Kills an hour come from time to kill (an estimate for your level until the addon has measured your own fights), looting, walking between spawns and resting, capped by how fast the spawns come back.
- **Quest gold** is the money plus the reward items: each at what buyers pay on your auction house (after the cut), never below a vendor's price; soulbound ones at the vendor price (the game client's item table, via wago.tools). With a choice of items, the best one counts; items only recorded as rewards in game count as a choice. An estimate.
- **Open or sell**: what a clam, trunk or lockbox holds, at the 1.12 loot table odds, or WoW: Forever's own records once 20 or more have been opened (forever-db replaces an item's odds from the very first recorded opening, so with fewer the 1.12 odds count); each item valued like quest rewards, one of each (stack sizes aren't known), items with unknown odds as nothing. Farming and the encyclopedia count a dropped container at the better of selling and opening it.
- **Zones and mailboxes**: whose land a zone is comes from the game's area table, zone levels and mailboxes from Shortest Path Forever (in forever-db). Mailboxes in the other faction's towns (told apart by the creatures standing around them) are left out; the nearest one is measured as the crow flies, the loop's own zone first. Creature spawns also count the places creatures were seen that the spawn table lacks (forever-db's extra spots, 15+ map units from a known spawn).
- **Fishing pools** (schools, floating wreckage, oil spills) are valued like gathering: a loop through a zone's pool spots (forever-db), about 4 catches a pool, what each catch sells for (after the cut, demand-capped), your catch rate, and a share of pools that are up and not taken (25%, less with competition). Test and deprecated items are left out.
- **Quest times** use what players timed when there is one. Otherwise they are **estimates** (marked `~`): forever-db's objectives (kill counts, items and their drop chances, objects, places), your kill speed (as in Farming), walking between the quest giver, each objective area and whoever takes it back, and 45 seconds of talking. Counts forever-db doesn't know are guessed from how many spawn points there are ("about 6"). Elites, dungeons and escorts or events (a "place" right next to the quest giver) get no estimate. Estimates run longer than the times players recorded (about 3.6 times the median), which look like characters above the quest's level.
- **Travel times** come from forever-db's flight paths (measured flight seconds for 266 of 288 paths) plus 15 seconds a flight, boat and zeppelin timetables (half the wait plus the crossing), and walking (the straight line plus 30%, at 7 yards a second, 11.2 from level 40). Only your faction's flight masters count, and once the addon has seen your flight map, only the paths you know. Portals and your hearthstone aren't counted. Once the addon has told the app where you are, the Plan adds them to gathering tasks' play time and times the Blackwater trip from there instead of a flat 20 minutes.
- **Map lines** walk over the game's terrain: `wowgold/terrain_grids.json.gz` holds every zone's walkable ground, built once from the WoW: Forever client's terrain files and the floors of the models placed on them (bridges, tunnels, docks; via wago.tools) with `tools/build_terrain.py`. Each 4-yard square shows one level (the one reached first walking out from the zone's ground); a level it can't show that joins two places, like a road under a bridge, becomes a walk link. Gathering and Farming skip spots you can't walk to from a zone's main ground: the ground most of its creatures and objects (forever-db) stand on. The passes between zones and hand-mapped cliffs come from Shortest Path Forever (in forever-db).
- **The Plan** picks the best-scoring tasks first and skips any that would buy the same listings or sell to the same buyers as a better one. Its profits count only what's likely to sell within 2 days, given the listings ahead of yours and how bursty sales are (the rest is valued at 70% of what it cost); deposits come out of your gold too. "Return on gold" counts gold per day it's tied up (capped at 100%: bigger "returns" are mostly estimation error); "profit per hour" counts play time (AH visits, one shared Blackwater trip, crafting casts, an hour of gathering, and getting to the zone from where you are); "quickest gold" counts what sells within a day. A task backed by thin evidence never gets more than half your gold, and unproven gear is never planned. Blackwater items with big deposits are posted for 8 hours instead of 24.
- **Disenchanting** uses the Classic disenchant tables, which players report are unchanged in Forever. Results are random, so profit is an average over many items.

WoW: Forever's API isn't officially documented yet. Which auction house ID belongs to which ruleset comes from community research; the app warns you if something looks off.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| **Creating the API client says 500 INTERNAL_SERVER_ERROR** | The client name is taken. Choose a more unusual one. |
| **Windows: "Windows protected your PC"** | Click **More info → Run anyway**. The launcher is a plain script; Windows warns about files downloaded from the internet. |
| **Linux: double-clicking the `.run` file does nothing** | Run it from a terminal: `sh WoWGold-Finder-…-linux-installer.run`. |
| **The installer can't find WoW: Forever** | Give it the `_forever_` folder inside your World of Warcraft folder (or run it with `--wow-dir "…/World of Warcraft/_forever_"`). You can also install the addon later from the app: Settings → In-game addon. |
| **Windows: "Python was not found"** | You opened the *source* zip. Download the **windows-installer** zip, which includes Python. |
| **Linux: double-clicking `WoWGold.bat` shows an error** | That's the Windows launcher. On Linux run `./WoWGold.sh` (in a terminal: `cd` into the folder, then `./WoWGold.sh`). |
| **Linux: "Permission denied"** | `chmod +x WoWGold.sh python/bin/python3` then try again. |
| **"Character not found" on import** | Check the spelling of both names. Characters appear in the API from level 10, a while after you log out. |
| **Everything is "unproven"** | Normal for the first hours: the app needs a few hourly snapshots to see what sells. Leave it running (or turn on background collection). |
| **"The newest snapshot is N hours old"** | Blizzard is slow to publish, or your internet was down. The app keeps retrying. |
| **The page says it can't reach the app** | The app isn't running. Start it again with `WoWGold.bat` / `WoWGold.sh`. |
| **The addon doesn't show in game** | Restart WoW after the first install (a /reload isn't enough for a new addon), and tick "WoW Gold Finder" under AddOns on the character screen. If Settings can't find WoW, enter the `_forever_` folder inside your World of Warcraft folder. |
| **"prices N h old" in game** | Click **Reload prices** in the addon's window (WoW only reads the addon's price file at login and reload). When you're away, the addon does it by itself. |
| **Party members show "professions not known yet"** | They need to be level 10+ and to have logged out once since. Click **Sync with app** in `/wgf party`; about 30 seconds later the addon loads them by itself. Or add them by name in My Character → Party. |
| **Phone shows "Sign in first" or can't connect** | Check Settings → Phone access: every step needs a ✓ (Tailscale on both devices, same account, `tailscale serve --bg 8650` run once on the PC). |
| **Something else** | Look at `data/wowgold.log` (written by the background copy), or restart the app from **Settings**. |

---

## Privacy and uninstalling

- Everything stays on your PC. The app only talks to Blizzard's API, once a week to wago.tools (game-client data like recipe skill levels) and GitHub (forever-db community data: item names, gathering nodes and zones), three times an hour to GitHub for the shared prices, and once a day to GitHub to see whether a new version of the app is out. These are downloads only: nothing about you or your characters is sent. The sites see your IP address, like any download.
- The addon only exchanges files with the app on your PC. Phone access goes through your own Tailscale network and needs your password.
- Your API key is stored in `data/config.json` inside the app folder. Don't share that file.
- **To uninstall:** Windows Settings → Apps → WoW Gold Finder, or `wowgold-finder-uninstall` on Linux. It turns off background collection, removes the shortcuts and the app, and offers to remove the addon. Your settings and price history stay in the `data` folder until you delete it (add `--purge` to remove them too). Turn off **Phone access** in Settings first if you used it. Running from a folder instead? Turn off background collection and phone access in Settings, click **Remove addon**, quit the app and delete the folder.

---

## For developers

```
WoWGold.bat / WoWGold.sh   launchers (bundled Python first, installed Python otherwise)
run.py                     entry point: python3 run.py [--port N] [--no-browser] [--background]
wowgold/                   the app, Python standard library only
  blizzard.py              API client (OAuth token renewal, retries, If-Modified-Since)
  auctions.py              snapshots, sales inference, price history, Market view
  analysis.py              crafting, flips, vendor, cross-AH, crates, disenchant, writs
  trends.py, alerts.py     indicators/patterns, alerts and the pattern track record
  papertrade.py            the Plan's hourly paper trades, judged a day later on real sales
  staticdata.py            items, professions, recipes, client data from wago.tools
  feed.py                  the shared prices: hour files, filling gaps, a new install's 7 days
  app.py, server.py        jobs/caching and the local web server
  version.py               the version number (the app, the addon and the update check)
  updater.py               updates from GitHub: check, download, verify, try, swap, roll back
  service.py               the background-collection switch (systemd / Windows startup)
  planner.py               the Plan: tasks, conflicts, budget, the three rankings, calibration
  gathering.py             gathering finder: node values, routes, skinning, fishing, unlocks
  foreverdb.py             weekly forever-db download (names, nodes, spawns, zones, skinning, quests,
                           container contents, mailboxes, the build date)
  containers.py            clams, trunks and lockboxes: open or sell
  farming.py               creatures to farm: drop rates, money, kill speed, respawns
  questtime.py             quest time estimates: objectives, kill speed, walking
  travel.py                travel times: flight paths, boats, zeppelins, walking
  places.py                where an NPC or object stands: one of its own spots (your sightings first)
  navigation.py            zone passes and walls -> the route network for map lines
  terrain.py               walkable ground from the game's terrain; paths over it
  addon.py, luaparse.py    install the addon, write Data.lua, read SavedVariables (safe parser)
  remote.py                phone access: Tailscale detection, password, sessions
  forever_data.json        crates, Favor rewards, writs, disenchant tables
  gathering.json           what each node yields, skill colours, fishing catches
  vendor_items.json        vendor-sold reagents
  vendor_stock.json        vendor goods sold a few at a time (1.12 stock limits, tools/build_vendor_stock.py)
  recipe_learn.json        where recipes are learned: trainer, quest or with the profession (tools/build_recipe_learn.py)
  learned.py               what the addon learns in game (loot, trainer and merchant lists) and its shipped pack
  learned.json.gz          that pack: facts learned in game, merged at start (tools/build_learned_pack.py)
addon/WoWGoldFinder/       the in-game addon (Lua; Interface 16001, Forever's Retail-based client)
web/                       the UI (vanilla JS; TradingView Lightweight Charts 4.2.3, Apache 2.0;
                           qrcode-generator 1.4.4, MIT)
data/                      created on first run: wowgold.db, config.json, wowgold.log
```

```sh
python3 -m unittest discover -s tests   # 563 tests: simulated market + fake API, the addon under
                                        # Lua 5.1 with a stubbed WoW API (needs lua5.1/luac5.1)
python3 tools/demo.py                   # the UI with 3 days of simulated data (no API key needed)
python3 tools/coverage.py               # data audit: is every item, creature, quest, zone, path, node and
                                        # recipe complete, and does it reach the app and the addon
python3 tools/build_portable.py         # build the Windows installer zip, the Linux .run installer,
                                        # the portable Linux tar.gz and the source zip into dist/
python3 tools/collect_feed.py --out DIR # the shared prices' collector, into a folder (a dry run; the
                                        # workflow .github/workflows/feed.yml runs it with --gh)
python3 tools/feed_check.py check       # the newest shared hour against your own data (read-only)
python3 tools/feed_check.py replay --db /tmp/scratch.db   # the past 7 days into a scratch database
```

The shared prices: `.github/workflows/feed.yml` runs at :09, :29 and :49 with the repository secrets `BLIZZARD_CLIENT_ID` / `BLIZZARD_CLIENT_SECRET` and publishes to the prerelease tagged `feed` (never "latest", so updates ignore it). `FEED_RULESETS` in the workflow lists the shared rulesets (`us:1`; add one as `us:1 us:2`).

Releases: `tools/build_portable.py` also builds `WoWGold-Finder-<version>-update.zip` (the app and the addon only) and `SHA256SUMS.txt`. Attach both, with the other packages, to a release on this repo tagged `v<version>`; installed copies find it within a day.

Environment variables: `WOWGOLD_PORT` (default 8650), `WOWGOLD_DATA_DIR`, `WOWGOLD_REFRESH_MINUTES` (default 10, 0 = off), `BLIZZARD_CLIENT_ID` / `BLIZZARD_CLIENT_SECRET` (instead of the Settings page), `WOWGOLD_WOW_DIR` (the `_forever_` folder, if it isn't found), `WOWGOLD_FOREVERDB_URL` (empty = don't download community data), `WOWGOLD_UPDATE_REPO` / `WOWGOLD_UPDATE_API` (where updates come from), `WOWGOLD_FEED_API` (the shared prices' release listing; empty = off).

## Data sources and licences

- **forever-db** ([github.com/Woulve/forever-db](https://github.com/Woulve/forever-db), GPL-3.0): community-recorded WoW: Forever data: item names, gathering nodes and their spawn points, zones (whose land, levels), creatures, their drops and extra spots, quests (rewards, turn-ins, objectives), container contents, mailboxes, and the passes between zones (from Shortest Path Forever). Settings shows which build the app has. The app downloads it once a week; the bundled `snapshot/` and `wowgold/terrain_grids.json.gz` contain tables decoded from it. All node locations come from forever-db. Its source and licence are at the link above.
- **cMaNGOS classic-db** ([github.com/cmangos/classic-db](https://github.com/cmangos/classic-db), GPL-3.0): which vendor goods come in limited stock (`wowgold/vendor_stock.json`, built from its database with `tools/build_vendor_stock.py`), so vendor flips stick to everyday goods; and each creature's 3D model (`wowgold/creature_displays.json.gz`, its model IDs checked against the WoW: Forever client's own table, built with `tools/build_creature_displays.py`), so the addon can show any creature; and which recipes trainers and quests teach, at what skill (`wowgold/recipe_learn.json`, built with `tools/build_recipe_learn.py`, together with the WoW: Forever client's own list of recipes learned with the profession); and every creature's classic 1.12 loot table, type, whether it drops money, and its health and mana (`wowgold/classic_creatures.json.gz`, built with `tools/build_classic_creatures.py`), the estimate that WoW: Forever's recorded kills then correct. Its source and licence are at the link above.
- **wago.tools**: game-client tables (recipes, skill levels, items' vendor prices, binding and locks, terrain heights, the floors of bridges, tunnels and docks, creature models) from the WoW: Forever client.
- **Blizzard's API**: auction house snapshots, items, professions and recipes, and quest rewards (XP, money and items) for the quests forever-db has none for, under your own API key. The shared prices are the same auction snapshots (and that game data), collected with this project's key and kept for 7 days. Auction data: Blizzard Entertainment.
- **Web UI libraries**: TradingView Lightweight Charts 4.2.3 (Apache 2.0) and qrcode-generator 1.4.4 (MIT).

Not affiliated with Blizzard Entertainment. World of Warcraft is a trademark of Blizzard Entertainment.

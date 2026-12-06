# AGENTS.md: WoW Gold Finder, for AI agents

You are an AI agent helping a person install, set up or use **WoW Gold Finder**, a free desktop app plus an in-game
addon for **World of Warcraft: Forever**. It finds auction house trades, profitable crafts, gathering routes and
farming spots from real auction data.

This file tells you how to install it, what to set up with the user, and how it works. Facts here are kept in step
with the code by a test (`tests/test_agents_md.py`). Where this file and README.md disagree on a detail, the README is
the user-facing version of the same facts.

Repository: <https://github.com/Floproast500/wowgold-finder>

---

## Rules for agents

1. **Never ask the user to paste the Blizzard Client Secret into your chat.** Send them to the app's own setup
   page (`http://127.0.0.1:8650`) to paste it there. If they insist that you enter it, use the local API (below):
   never echo it, log it, write it to a file you create, or commit it.
2. **`data/` is private.** It holds the API key (`data/config.json`), the price history (`data/wowgold.db`) and
   the log. Never upload, share, commit or attach it. Don't edit `config.json` by hand; use the app or its API.
3. **Install from the latest release** (`/releases/latest`). The release tagged `feed` is the shared price data,
   not an app version. Never install from it.
4. **Don't change the WoW folder beyond the addon.** The app installs only
   `Interface/AddOns/WoWGoldFinder`; leave everything else in the `_forever_` folder alone.
5. **PvP rule:** WoW: Forever's PvP ruleset can't trade between factions. Never suggest moving goods or gold to an
   alt of the other faction.
6. **Nothing here costs money.** The Blizzard API key is free, and so are the app and the shared prices. If anything
   asks for payment, it isn't this project.
7. **Manual steps only the user can do:**
   - log in to develop.battle.net to create the API client;
   - restart WoW after the first addon install;
   - Windows SmartScreen's "Run anyway".
   Do everything else for them.

---

## 1. Install

The app is Python (standard library only) and runs on Windows 10/11 and Linux. The release packages include Python.
The app serves its window at `http://127.0.0.1:8650` and listens on this PC only.

### 1a. Find the WoW: Forever folder first

The addon goes into the **`_forever_`** folder inside the World of Warcraft folder.

| System | Usual place |
|---|---|
| Windows | `C:\Program Files (x86)\World of Warcraft\_forever_` (or another drive, or `X:\World of Warcraft\_forever_`) |
| Linux (Wine, Proton, Lutris, Bottles, Battle.net in a prefix) | `<prefix>/drive_c/Program Files (x86)/World of Warcraft/_forever_` |

If you don't know where it is, search:
- Linux: `find ~ -maxdepth 9 -type d -name _forever_ -path '*World of Warcraft*' 2>/dev/null`
- Windows PowerShell: `Get-ChildItem -Path C:\,D:\,E:\ -Filter _forever_ -Directory -Recurse -ErrorAction SilentlyContinue -Depth 4`

The installer also finds it by itself in most cases. Pass `--wow-dir` when you already know it.

### 1b. Get the package

Read the newest release from `https://api.github.com/repos/Floproast500/wowgold-finder/releases/latest`. Its
assets are:

| Asset | For |
|---|---|
| `WoWGold-Finder-<version>-windows-installer.zip` | Windows (includes Python) |
| `WoWGold-Finder-<version>-linux-installer.run` | Linux installer (includes Python) |
| `WoWGold-Finder-<version>-linux-x64.tar.gz` | Linux, run from a folder without installing |
| `WoWGold-Finder-<version>-source.zip` | anything with Python 3.9+ |
| `WoWGold-Finder-<version>-update.zip`, `SHA256SUMS.txt` | the in-app updater; check downloads against SHA256SUMS |

### 1c. Run the installer (unattended)

Installer options: `--yes` (ask nothing), `--wow-dir DIR`, `--no-addon`, `--no-desktop`, `--no-start`,
`--no-prices` (don't download the past 7 days of prices now), `--no-background` (don't switch on background
collection), `--prefix DIR`, `--uninstall`, `--purge`.

The installer asks nothing when it finds WoW. A new install downloads the past 7 days of shared prices and
switches on background collection.

**Windows** (no admin rights needed): unzip the windows-installer zip, then from inside the unzipped folder run the
bundled Python directly. `Install.bat` ends with a `pause`, which would block you.

```
python\python.exe installer\install.py --yes --wow-dir "C:\Program Files (x86)\World of Warcraft\_forever_"
```

- It installs to `%LOCALAPPDATA%\Programs\WoW Gold Finder`.
- It adds Start menu and desktop shortcuts and an uninstaller (Settings → Apps).
- If SmartScreen blocks a double-clicked file, the user clicks **More info → Run anyway**.

**Linux:**

```
sh WoWGold-Finder-<version>-linux-installer.run --yes --wow-dir "<path>/_forever_"
```

- It installs to `~/.local/share/wowgold-finder`.
- It adds the `wowgold-finder` command, an app-menu entry and `wowgold-finder-uninstall`.

**From git or the source zip** (any OS with Python 3.9+, no installer):

```
git clone https://github.com/Floproast500/wowgold-finder.git
cd wowgold-finder
python3 run.py            # options: --port N, --no-browser, --background
```

Set `WOWGOLD_WOW_DIR` to the `_forever_` folder if the app can't find WoW. A git copy updates itself with
`git merge --ff-only` from the app's Update button. It refuses while there are uncommitted changes.

### 1d. Check it worked

```
curl -s http://127.0.0.1:8650/api/status
```

A JSON answer means the app is running. In it:
- `addon` shows the WoW folder it found and the installed addon version;
- `has_credentials` says whether an API key is set.

If the addon isn't installed (for example, WoW wasn't found), point the app at the folder and install it:

```
curl -s -X POST -H "X-WoWGold: 1" -H "Content-Type: application/json" \
     -d '{"action":"path","path":"<path>/_forever_"}' http://127.0.0.1:8650/api/addon
curl -s -X POST -H "X-WoWGold: 1" -H "Content-Type: application/json" \
     -d '{"action":"install"}' http://127.0.0.1:8650/api/addon
```

**After the first addon install the user must fully restart WoW.** A `/reload` doesn't load a new addon. Then, on
the character screen, check that **AddOns → WoW Gold Finder** is ticked.

---

## 2. Setup checklist

Walk the user through these in order and tick each one off. Items marked (you) you can do; (user) only they can do.

- [ ] **(you)** App installed and `GET /api/status` answers.
- [ ] **(user, in the app)** First-start setup (1.12+): choose the **ruleset** and the **faction**.
  - Rulesets are PvP, Normal, Roleplay, Roleplay PvP and Hardcore. All current users are on **PvP**. There's no
    region to choose.
  - Factions are Horde and Alliance.
  - If the addon has already seen the character, both are pre-filled.
  - If the user tells you their ruleset and faction, you can save them yourself:
    `POST /api/settings {"ruleset":1,"faction":"horde"}` (ruleset 1 is PvP), then `{"setup_done":true}`.
- [ ] **(user)** Blizzard API key. It's optional but recommended: it gives the user's own price check every hour.
  Without it, the shared prices fill in (PvP only).
  1. Go to <https://develop.battle.net/access/clients> and log in with the Battle.net account.
  2. Click **Create Client**.
     - **Client Name:** anything, but it must be unique across all Battle.net users (e.g. `name-gold-finder-4821`).
       A `500 INTERNAL_SERVER_ERROR` on Save means the name is taken.
     - **Redirect URLs: leave empty.** Not needed.
     - **Service URL: leave empty** and tick "I do not have a service URL for this client". Not needed.
     - **Intended Use:** for example "Personal desktop app on my own PC that reads WoW auction, item and recipe data."
  3. Click **Save**, then copy the **Client ID** and **Client Secret** into the app's setup page (or Settings) and
     click **Save & test**. ✓ means it works.

  The key stays in `data/config.json` on that PC.
- [ ] **(user, needs the key)** Import the character on **My Character**: name **and** surname, then **Import**.
  This fills in the ruleset, faction, professions, skill levels and known recipes. Characters appear in Blizzard's
  API from level 10, a while after logging out. Without a key, the addon fills level, faction and professions
  instead.
- [ ] **(you)** Addon installed (section 1d).
- [ ] **(user)** WoW restarted once and the addon ticked. In game, `/wgf` opens the window, and item tooltips show
  Gold Finder lines.
- [ ] **(you)** Background collection on, so prices are saved every hour even with the browser closed:
  ```
  curl -s -X POST -H "X-WoWGold: 1" -H "Content-Type: application/json" -d '{"on":true}' http://127.0.0.1:8650/api/background
  ```
  This sets up a systemd user service on Linux, or a startup entry on Windows. New installs have it on already.
- [ ] **(user, optional)** Phone access: Tailscale on the PC and phone, the same account on both, a password in
  Settings → Phone access, and `tailscale serve --bg 8650` run once on the PC.
- [ ] **(you)** A final `GET /api/status`: `has_credentials` true (if they added a key), the addon installed, and no
  `job.error`.

---

## 3. Knowledge base

### What it does
- Reads hourly auction house snapshots, through Blizzard's API or the shared feed, for the player's three auction
  houses: their faction's, the other faction's, and Blackwater (neutral).
- Works out what really sells:
  - **sales ✓** (proven): units that vanished between snapshots in a way that means they were bought, not cancelled.
  - **unproven**: priced from asking prices only.
- Ranks money-making tasks against the player's gold, skills and time.

Its tabs, the same in the web app and the addon:

| Tab | What it shows |
|---|---|
| **Plan** | The best tasks for the gold you have. Rank by return on gold (default), profit per hour, or quickest gold. Plan for you alone or your party. Accepted tasks become in-game quests with a tracker. In game, the title bar shows this session's gold and gold an hour. |
| **Deals** | Flips; Sell to vendor / Buy from vendor; Cross-AH trades (same faction only on PvP); disenchanting; the cheapest Merchant's Favor per Waylaid Crate; Craftsman's Writs. |
| **Crafting** | Profitable crafts for the player's skill, what unlocks next, skill-up colours, and recipes still to learn. Filters (minimum profit and return, most crafts, known recipes only, how to value own materials) sit on the tab. |
| **Gathering** | Mining, Herbalism, Skinning and Fishing: the best zones and routes for the player's skill, the next unlock, and trainers. |
| **Farming** | Creatures by gold or XP an hour at the player's level (drops at recorded rates, money, kill speed), plus XP quests. |
| **Enemies** | An encyclopedia of every creature: drops, zones, moves, 3D model; track or farm one. |
| **Market** | Patterns, gainers, losers, fastest sellers, most listed, a watchlist, price alerts. Click an item for its item view. |
| **Item view** | Every item has one. Price, sales and charts at 1h · 3h · 12h · 1d · 3d · 1w for all three houses. The item's own text (else a line of plain facts). **Used in**: the recipes it goes into, with the profession, skill and where to learn each. **Drops in**: where it drops, zone by zone, with the best chance and whether WoW: Forever's data verifies it. For never-listed items: why, the vendor price, binding, craft cost and where it drops. The web app also has a year of daily history and every listing. |
| **My Character** | Import, professions, own materials, party members. |
| **Settings** | Global options only: price date range, AH cuts and deposits, the other faction's AH, a switch for every feature, updates, the API key, the addon, phone access, background collection. Tab-specific filters live on their tabs. |

UI rule: every list row shows **name, one number, at most one tag**. Hover for the detail; click for the full view and
its actions.

### How the app and the addon talk
Addons have no internet, so they exchange files:
- **App → addon:** after every snapshot the app rewrites `Interface/AddOns/WoWGoldFinder/Data.lua`, plus
  `Bestiary.lua` and `Nav.lua`. WoW reads them at login or `/reload`. From 1.12 the addon reloads itself when the
  player is AFK and out of combat, and the "prices are old" note has a one-click Update.
- **Addon → app:** the addon saves `WTF/Account/<account>/SavedVariables/WoWGoldFinder.lua`: skills, level, zone,
  gold, bags and bank, party names, quest results, purchases, recorded facts and item text. WoW writes it at `/reload`
  or logout, and the app reads it within a minute.
- **New addon files need a full WoW restart.** `/reload` only re-reads files that existed at launch.

### Prices: your own checks and the shared feed (1.12+)
- **The feed:** a GitHub Actions workflow in this repo (`.github/workflows/feed.yml`) collects the PvP auction houses
  every hour. It publishes them to the prerelease tagged `feed` and keeps **7 days**.
- **New installs** download those 7 days on first start.
- **After that,** the user's own hourly checks (with their API key) fill the history. The app keeps 14 days hourly
  and 400 days daily.
- **Gaps:** any hour missing in the last 7 days (PC off, no key) is filled from the feed.
- **No key:** every hour comes from the feed.
- **Switch:** Settings → Shared prices (on by default; `POST /api/feed {"on":false}` turns it off). The app checks
  the feed at :13, :33 and :53 past each hour.
- Clients only read the feed; nothing is uploaded. Auction data © Blizzard Entertainment.

### In game
- `/wgf` (or `/goldfinder`) opens the window.
  - Tabs: `/wgf plan`, `deals`, `crafting`, `gather`, `farming`, `enemies`, `market`, `party`, `settings`.
  - Other commands: `/wgf ah` (the auction house panel), `/wgf full` (fullscreen), `/wgf mail` (pin the nearest
    mailbox), `/wgf chart <item>`, `/wgf sync`, `/wgf help`.
- **Alt-click** any item to open its item view.
- **Auction house panel:** sits beside the AH window, with views Buy, Sell, Deals and Yours (your auctions: who lists
  cheaper, keep or repost, Cancel).
  - Buy and Post buttons make **one purchase or post per click**, never above the plan's price limit.
  - Blizzard requires a real click for each.
- **Party mode:** only the leader needs the app. Party members' professions come from Blizzard's API by name.

### Files and folders
| Path | What |
|---|---|
| `run.py` | entry point (`--port`, `--no-browser`, `--background`) |
| `wowgold/` | the app (Python stdlib only) |
| `web/` | the web UI |
| `addon/WoWGoldFinder/` | the addon source (Lua, Interface 16001) |
| `installer/install.py` | the installer |
| `data/` | **private**: `config.json` (API key, profile), `wowgold.db` (history), `wowgold.log` |
| `docs/BUILD_PLAN.md` | the roadmap and decisions |

### Local HTTP API
`http://127.0.0.1:8650`, this PC only.
- **POST** requests need the header `X-WoWGold: 1` and a JSON body.
- **Phone access** (via Tailscale) needs a login, and can't change the key, background collection, the addon,
  phone access, or restart and quit.

| Request | Does |
|---|---|
| `GET /api/status` | health, credentials, houses and snapshots, addon state, current job |
| `GET /api/plan`, `/api/flips`, `/api/arbitrage`, `/api/vendor`, `/api/crafting`, `/api/gathering`, `/api/farming`, `/api/market`, `/api/trends`, `/api/item`, `/api/search` | the tabs' data |
| `POST /api/credentials` `{"client_id","client_secret"}` | save and test the API key (see rule 1) |
| `POST /api/import-character` `{"name","surname"}` | import the character (needs the key) |
| `POST /api/addon` `{"action":"path"/"install"/"uninstall"/"sync"}` | the in-game addon |
| `POST /api/background` `{"on":true/false}` | background collection |
| `POST /api/feed` `{"on":true/false}` | the shared prices |
| `GET /api/chart?key=&house=&tf=` | an item's candles (tf: auto, 1h, 3h, 12h, 1d, 3d, 1w) |
| `POST /api/settings` | profile settings |
| `GET /api/update`, `POST /api/update` | check for an update and install it |
| `POST /api/app` `{"action":"restart"/"quit"}` | restart or quit the app |

### Updating
- The app checks GitHub once a day. An **Update** button appears in the app, and in game under Settings.
- It downloads `update.zip`, checks its SHA-256, tries the new version on the side, swaps it in, installs the matching
  addon and restarts. A failed try changes nothing.
- `data/` is never touched.
- Afterwards the player `/reload`s, or restarts WoW if the update says the addon has new files.

### Uninstalling
- Windows: Settings → Apps → WoW Gold Finder.
- Linux: `wowgold-finder-uninstall`.
- Add `--purge` to also delete `data/`. It offers to remove the addon.

### Troubleshooting
| Problem | Fix |
|---|---|
| The page can't reach the app | Start it: Start menu / `wowgold-finder` / `python3 run.py`. Or turn on background collection. |
| The addon isn't in game | Restart WoW fully after the first install, and tick it under AddOns on the character screen. |
| "prices N h old" in game | Use the one-click Update in the note (or `/reload`). |
| Everything "unproven" | Normal in the first hours: proof needs a few hourly snapshots. Leave it running. |
| "Character not found" | Both names spelled right; the character is level 10+; wait a while after logging out. |
| API client Save gives 500 | The client name is taken; pick a more unusual one. |
| Windows "Python was not found" | That's the source zip. Use the windows-installer zip. |
| Anything else | `data/wowgold.log`, then restart the app from Settings or `POST /api/app {"action":"restart"}`. |

### For developers
- Tests: `python3 -m unittest discover -s tests`. It needs `lua5.1` and `luac5.1` for the addon harness.
  - Every test imports `tests/_isolate.py` first, which points the app at a throwaway data folder.
  - Never run tests against a real `data/`.
- `python3 tools/demo.py` shows the UI with simulated data.
- `python3 tools/build_portable.py` builds the release packages.
- Rules:
  - Python standard library only.
  - No new addon `.lua` files unless unavoidable (they need a WoW restart).
  - Every feature gets a Settings switch.
  - Filters live on their tab.
  - Rows show one number.
  - Never commit `data/` or any key.
  - Node locations come from forever-db only.

### Data sources
- Blizzard's API (auctions, items, recipes, quests).
- wago.tools (game-client tables).
- forever-db (GPL-3.0: names, nodes, spawns, creatures, drops, quests).
- cMaNGOS classic-db (GPL-3.0: vendor stock, recipe teachers, creature models, creature loot tables and health).
- TradingView Lightweight Charts (Apache 2.0), qrcode-generator (MIT).

Not affiliated with Blizzard Entertainment.

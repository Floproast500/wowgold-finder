# WoW Gold Finder: user stories

Who uses the app and the in-game addon, what each of them is trying to get done, and what "done" looks like.
The UX review (`UX_REVIEW.md`) walks every story through the app and the addon; the UI review (`UI_REVIEW.md`) and the
state catalogue (`STATES.md`) build on them.

Format: **As** a person, **I want** something, **so that** a reason. Each story then lists its acceptance criteria:
what you can see or do when the story works. App = the web app on the PC, Addon = the in-game addon.

---

## 1. Solo gold-maker who flips at the auction house

Plays one character, has some gold, wants more of it with as little thinking as possible. Opens the app before playing
and the auction house panel while playing.

1. **As** a flipper, **I want** a list of trades that will really make money, **so that** I don't buy things nobody buys.
   - Only rows backed by real sales show by default; "sales ✓" says so, and unproven rows need one click to show.
   - Each row says what to buy, how many, at most what price, where to sell and for how much, and what's left after the
     cut and the deposit.
   - The expected profit is visibly smaller than "if it all sells" when some of it might not sell.
2. **As** a flipper, **I want** to know whether a cheap listing is still there, **so that** I don't walk to the auction
   house for nothing.
   - Rows say "likely gone" when the odds are under 50%; the age of the data is always visible.
   - In game, the deal is checked live when I search, and gone deals drop out.
3. **As** a flipper, **I want** my plan for the gold I have, **so that** I don't have to combine the lists myself.
   - The Plan (app) and the quest board (addon) pick the best mix for my gold and time, never two trades fighting over
     the same listings or buyers, and say what was left out and why.
   - One click turns a task into a quest with a shopping list; buying ticks it off from my bags.
4. **As** a flipper, **I want** to be told when something drops to my price, **so that** I don't have to watch it.
   - I can set an alert from any item (app or addon) and see the ones that went off, in both.
5. **As** a flipper, **I want** to see an item's price history at a glance, **so that** I know whether today's price is
   normal.
   - One click (app) or Alt+click (addon) opens a chart with candles, what buyers paid, the cheapest listing, volume and
     the three auction houses side by side.
6. **As** a flipper, **I want** to know where to sell, **so that** I don't list at Blackwater when my faction's auction
   house pays more after cuts.
   - Every item chart has a "where to sell" verdict with the numbers behind it.

## 2. Gatherer / farmer levelling a profession

Mining, Herbalism or Skinning, sometimes Fishing. Wants gold and skill-ups for the time spent, and wants to be led to
the nodes without thinking.

1. **As** a gatherer, **I want** the best zone for my skill right now, **so that** I get both gold and skill-ups.
   - Gathering ranks zones by gold an hour and skill-ups an hour, at my live skill (addon) or last known skill (app).
   - The skill-up colour of each node kind is shown.
2. **As** a gatherer, **I want** to be led from node to node, **so that** I don't need a map open.
   - Starting a route puts a pin on the best next spot and a line to follow over walkable ground; arriving moves it on.
3. **As** a gatherer, **I want** to know what my next skill points unlock and where to train, **so that** I'm never
   stuck at a cap.
   - "Coming up" lists the next node kinds and the nearest trainer, with "train now" when I can.
4. **As** a skinner or fisher, **I want** the same help, **so that** those professions aren't second-class.
   - Skinning lists zones and creatures I can skin; fishing lists zones I can fish at my skill.
5. **As** a farmer, **I want** the creatures worth the most gold an hour at my level, **so that** grinding pays.
   - Farming lists creatures by gold an hour from recorded drops and my own kill speed; one click farms one as a quest.

## 3. Crafter

Has a crafting profession and wants to know what to make, what it costs and whether it beats selling the materials.

1. **As** a crafter, **I want** the crafts that make the most profit I can actually sell, **so that** I don't flood a
   market.
   - Crafting ranks by expected profit, capped by what sells in a few days, with cooldowns respected.
2. **As** a crafter, **I want** reagents priced the cheapest way, **so that** costs are real.
   - Each reagent is priced from the auction house, a vendor, or crafting it myself, and says which.
3. **As** a crafter who gathers, **I want** my own materials valued fairly, **so that** a craft only looks good if it
   beats selling them raw.
   - Each craft shows "vs selling the materials raw"; my bags and bank fill in what I have.
4. **As** a crafter, **I want** to know what recipes I could learn next, **so that** I plan my skill-ups.
   - Crafts in my next 50 points are listed with what they'd make.

## 4. Leveller chasing XP

Wants levels first; gold is a bonus.

1. **As** a leveller, **I want** the creatures that give the most XP an hour at my level, **so that** I level fastest.
   - Farming → Experience lists them with rested XP counted, time to level, and loot on the side.
2. **As** a leveller, **I want** the quests worth the most XP at my level, **so that** I can mix questing and grinding.
   - Farming → Quests lists quests for my faction with XP at my level, who gives them, and how long they took others;
     in game, done quests are hidden and a click pins the quest giver.
3. **As** a leveller, **I want** to know what a creature is before I pull it, **so that** I don't die.
   - The enemy tooltip and the encyclopedia say its level, rank, how hard it is at my level, and the moves it uses.
4. **As** a leveller, **I want** to plan ahead, **so that** I know where to go next level.
   - "At level" / "As level" works everything out for another level.

## 5. Party leader and party members

The leader runs the app and the addon; the others may have nothing installed.

1. **As** a party leader, **I want** plans that use everyone's professions, **so that** our time together pays.
   - Party mode in the app and the addon combines professions and says who does what.
2. **As** a party leader, **I want** my party's professions to load without anyone installing anything, **so that**
   it just works.
   - Grouping up is enough: the app looks them up by name; the Party tab says who is known and how fresh the data is.
3. **As** a party leader, **I want** to add or forget people by name, **so that** regular partners are remembered.
   - App and addon both add by name and surname and forget with one action.
4. **As** a party member with the addon, **I want** to accept a quest the leader shares, **so that** we follow the
   same plan.
5. **As** a party member without the addon, **I want** a readable summary in party chat, **so that** I know the plan.

## 6. Player who only uses the addon in game

Rarely opens the browser; everything should be reachable in WoW.

1. **As** an addon-only player, **I want** every feature of the app in game, **so that** I never need to alt-tab.
   - Every app view has an addon equivalent (the parity audit).
2. **As** an addon-only player, **I want** to know how old the data is, **so that** I don't trust yesterday's prices.
   - Every tab shows the age of the data and which days it covers; a /reload hint appears when it's old.
3. **As** an addon-only player, **I want** to change the app's settings in game, **so that** I don't need the PC
   browser.
   - Settings (and Advanced) sync to the app at the next /reload.
4. **As** an addon-only player, **I want** the addon to stay out of my way, **so that** it doesn't clutter the UI.
   - Panels open from the minimap button or slash commands, remember their size, and close with Escape.

## 7. Player on a phone away from home

1. **As** a phone user, **I want** to check my plan and prices from anywhere, **so that** I can decide what to do
   before I get home.
   - Phone access via Tailscale and a password; the main tabs work on a small screen.
2. **As** a phone user, **I want** my settings safe, **so that** a lost phone can't change my API key.
   - Sensitive settings are blocked from phones; I can sign out all phones.

## 8. First-time installer (Windows or Linux)

1. **As** a new user, **I want** to install with one double-click, **so that** I don't need to know Python.
   - The Windows zip's Install.bat and the Linux .run install everything, including the addon.
2. **As** a new user, **I want** clear steps for the Blizzard API key, **so that** I get it right first time.
   - Setup explains each field and tests the key.
3. **As** a new user, **I want** useful numbers on day one, **so that** I don't wait days for history.
   - The bundled price history is unpacked on first start, with its dates shown.
4. **As** a new user, **I want** to know what to do next at every step, **so that** I'm never stuck on an empty page.
   - Every empty view says why it's empty and what to do.

## 9. Someone who downloads an old copy

1. **As** someone with an old download, **I want** to know the bundled data is old, **so that** I'm not misled.
   - The data range bar shows the snapshot's dates and its age; amber when the newest is over 2 hours old.
2. **As** someone with an old download, **I want** the app to catch up by itself, **so that** it becomes current.
   - With an API key, collection starts and the data range moves forward; the bar says when it's live again.

## 10. Maintainer (you)

1. **As** the maintainer, **I want** health checks that never touch my data, **so that** I can trust the service.
   - Status shows background state, snapshot counts and age, token, errors; tests never write to `data/`.
2. **As** the maintainer, **I want** releases to be one command each, **so that** they're repeatable.
   - Version bump, `tools/make_snapshot.py`, `tools/build_portable.py`, tests, a private GitHub release.
3. **As** the maintainer, **I want** data-quality checks, **so that** bad inferences are caught.
   - The audit's checks are tests (`tests/test_quality.py`); proposals wait for my yes.
4. **As** the maintainer, **I want** my personal data kept out of releases, **so that** nobody gets my character or key.
   - The snapshot strips profiles, alerts, quest results and gathering history; no `config.json` anywhere.

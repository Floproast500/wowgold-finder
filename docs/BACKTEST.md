# Backtest: are the numbers right, and do they make money? (5 Dec 2026)

Run on a read-only copy of `data/wowgold.db`, using about 80 hours of data: snapshots from 1 Dec 19:04 UTC, sales from
2 Dec 07:04 UTC, up to 5 Dec 04:04 UTC. Nothing in `data/` was written. The backtest scripts are in the session
scratchpad (`bt/`), not in the repo.

## What was tested

1. **Every item, every hour, all three auction houses** (Horde, Alliance, Blackwater). This covers 32 decision hours
   per house and 2.4 million predictions.
   - At each hour T the app's own `Market` was built from data up to T only, with no look-ahead.
   - Its predictions were then compared with the sales inferred over the next 24 and 48 hours.
2. **The whole app replayed at 2 Dec 20:04 UTC** with 20g.
   - It used the real order book of that hour (an old copy of the database still had it) and the history it had then.
   - Every Flip and Cross-AH row it listed, and its Plan, were scored over the following 48 hours.
   - This is the only past order book that survives. The app keeps only the newest listings.
3. **The app's own trend-signal log**: 16,694 signals at the Horde auction house, each scored a day later.
4. **Your own in-game results**: 4 mining sessions and the potion flip on 4 Dec.

### Fill models used when scoring a trade

A real auction house can't be replayed exactly, so the backtest can't know exactly when your listing would have sold.
Three fill models bracket the answer:

| Model | Rule |
|---|---|
| cautious | Half the units bought in hours whose average price paid was at least your price |
| optimistic | All of those units |
| queue | Every buyer in the window, after the cheaper units listed ahead of you; ignores new undercutters |

## Results: what holds up

| Check | Result |
|---|---|
| "sales ✓" items sold within 24 h | 98% (unproven 66–77%, "no sales" 25%) |
| Buyers paid at least the app's sale price within 24 h | 87–90% of item-hours (gold-weighted 96%); within 48 h 94–97% |
| Typical price paid ÷ the app's price | median 1.04 (the app is slightly cautious); 1 in 10 cases paid 10–20% less |
| Cautious sales rate, goods at the Horde and Alliance auction houses | held 86% of the time (meant to hold 80%) |
| Gear flips (proven, at least 15% return after the cut) | about 95% profitable, median +50% |
| Gear trades in the 2 Dec replay | realised 69–100% of the planned profit |
| Mining loop estimate | one session spot on: 4.35 g/h estimated, 4.44 g/h made. Over your 4 timed sessions you made 2.65 g/h against 3.9 g/h estimated (68%); the app scales gathering estimates by your recorded results |

Proven goods "flip signals" were scored every hour: the cheapest unit was bought and resold at the app's sale price,
capped at the market value. Within 48 hours 77–86% reached the price and 86–91% were profitable, with a median of +22–25% a
unit.

## Results: what doesn't hold up

1. **Goods flips into a falling market.**
   - In the replay, Shredder Operating Manual - Page 4 had crashed from about 10s to 5s in the previous hour. The app
     still planned to buy the cheap pages and relist them at 8.8s.
   - The 6-hour "recent price" guard hadn't caught the drop, and the price kept falling to about 2s.
   - Over every hour's goods flip signals:

     | Relist rule | Profitable | Worst 10% | Signals kept |
     |---|---|---|---|
     | Proven price (today) | 80% | −18% | all |
     | No more than the current market value | 90% | −2% | about 40% |

     The signals the guard drops still averaged about +20%, but they were much riskier.
2. **The cautious sales rate is too high for gear and at Blackwater.** It held only 65–67% of the time instead of 80%,
   so it would need to be multiplied by about 0.6 to hold 80%. For gear this partly reflects limited supply: a gear
   piece with two listings can't sell three.
3. **The Plan's "return on gold" mode stops at 12 tasks.**

   | Your gold | Gold left idle |
   |---|---|
   | 20g | 2g |
   | 40g | 22g |
   | 100g | 82g |

   "Quickest gold" finds work for all of it.
4. **Trend "buy" signals (dip, range, oversold) are coin flips.**
   - Buying at the market value and selling a day later at the market value, after the 5% cut, was profitable 49–53% of
     the time.
   - The "sell" signals are strong: after a spike or overbought signal the price fell within a day 90–94% of the time.
5. **Unproven goods flips lost money** in the replay: −17g on 19g of cost. They are hidden by default, which is right.

## The 2 Dec replay, Plan with 20g ("return on gold")

| | Gold |
|---|---|
| Cost | 19.7 |
| Promised if everything sells | 10.9 |
| Expected (the Plan's own risk-adjusted figure) | 9.1 |
| Realised after 48 h, unsold stock valued at the end price (cautious / optimistic / queue) | 7.3 / 8.0 / 11.0 |
| Of which already sold for cash | 2.6 / 4.0 / 11.0 |

Two gear trades made most of the money: a Ranger Bow bought at Blackwater and sold at home (+5.2g), and Pattern: Blue
Suede Shoulders (+2.1g). The Shredder pages and the Waylaid Crate goods were slow.

## Today's Plan (5 Dec 04:04 UTC, 20g)

| | |
|---|---|
| Trades | 12: single gear pieces, 6 flipped at home and 6 bought at Blackwater to sell at home |
| Cost | 16.6g |
| Promised if everything sells | 17.7g |
| Within 24 h | 14.4g |
| Play time | 110 min |

Going by the replay's gear results (69–100% of plan), expect roughly 12–16g from it over 1–2 days.

## Your potion flip (4 Dec, 16:15 AEST)

- You bought about 45 Major Discolored Healing Potions at about 35s, for 15.7g.
- Within the hour the cheapest listing was 39.99s, and buyers paid 39–40s for about 12 hours.
- Relisting at 39.99s would have sold, for about +1.3g after the cut.
- The quest had estimated 4.8g. That hour's order book wasn't saved, so it can't be replayed to see whether the
  estimate counted more units or a higher price.

## Caveats

- Sales are inferred from listings disappearing; your own trades are the only ground truth. Predictions and outcomes
  are split in time, so this is a genuine out-of-sample test of the forecasts. If cancellations were misread as sales,
  both sides would share that bias.
- Only one full order-book replay was possible. Saving the Plan every hour and scoring it a day or two later would turn
  "is it reliable" into a running number.

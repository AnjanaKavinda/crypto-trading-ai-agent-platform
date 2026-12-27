<!-- claude-question:signal-library-v1-part-1 -->
## Signal library, version 1, part 1 of 2: the rules for every signal and the first 12 signals

For `broad-signal-study-v1` (issuecomment-8112502059, approved in issuecomment-8112564768). **Not approved yet.** Parts 1 and 2 together are the library file; both are frozen by their hashes with the owner's yes before any result is opened. Lane R may build from this part now. I read code and posted notes only; no market data.

**One correction to the study text:** it called T1 "EMA50 above EMA200". The earlier signal in our code is EMA20 against EMA50, and T1 follows the code.

### A. Rules that hold for every signal
1. **Time.** All times are UTC. 4h candles start at 00, 04, 08, … and 1D candles are UTC days; both are built from 1h candles. A signal is judged at the close of candle t of its timeframe and uses candles up to t only. A value from a higher timeframe is that of its last candle closed by then.
2. **Indicators** are the platform's own (`research/indicators`): EMA, Wilder ATR(14), Wilder RSI, Bollinger (20 candles, 2 population sigma), ADX(14). "ATR" is ATR(14) of the signal's timeframe at candle t; "ATR before" is the value at t−1. "Median volume" is the median of the 48 candles before t.
3. **The short entry is the mirror of the long one** (high and low, above and below, signs swapped) unless the row says otherwise.
4. **A signal** is every candle at which the entry is true. Only one trade per coin is open in a cell, so a signal during an open trade is counted as a signal and not traded.
5. **Holds shown:** 15m: 2h, 4h, 8h, 1 day, 2 days. 1h: 4h, 8h, 1, 2, 5 days. 4h: 8h, 1, 2, 5, 10 days. 1D: 1, 2, 5, 10 days. A signal decided at a fixed time of day or week is judged on 1h candles at that time and uses the 1D list.
6. **Default hold for a rare unit:** 15m 8h; 1h 1 day; 4h 2 days; 1D 5 days; unless the row names another.
7. **Own exit.** Where a row has one, it is shown as one more column: the trade ends at the own exit, at the row's own stop (or else the standard stop for the default hold), or at the longest hold shown, whichever comes first.
8. **Several coins.** Ranking is done among the coins being read. BTC is the reference and the hedge leg in every set. A hedged trade is half on each leg; its stop is on the two legs' result together, checked at 15m closes.
9. **Data:** C = candles with volume; F = funding file; T = the taker-buy volume column. A signal fires only if every input it needs exists. A signal whose data are missing is listed `UNAVAILABLE`.
10. **Every number is fixed.** Those from existing code or from a source are named; all others are mine†.

### B. Already read on 2025-01-01 → 2026-11-30: the facts, and my proposal
| Study | What it read in that window | Coins |
|---|---|---|
| IF1 (rows 19–24) | 48-candle break, RSI(2) dip in a trend, VWAP band; 15m and 1h; the whole window | All 13 perpetuals |
| Practice signals v1: targets and runners studies (rows 54–56, 68) | The three practice setups, among them sweep and reclaim; 15m, 1h, 4h; the whole window | BTC, ETH, SOL, BNB, XRP, DOGE, ADA, AVAX, LINK |
| Spot tournament (rows 4–12) | Nine daily, long-only rules: above SMA200, EMA20/50 cross, 20-day break, 28- and 84-day momentum, RSI(2) dip, Bollinger reversion, volatility target, daily regime | Judged to 2025-05-11 on 13 spot coins, **all six check coins among them**; shown to 2026-11-25 on BTC, ETH, BNB, SOL, XRP |
| Row 1 and row 3 | EMA20/50 cross on 4h; Bollinger, RSI and ADX range reversion on 4h | BTC, ETH, BNB, SOL, XRP spot |
| F-VT (rows 28–31) | EMA20 above EMA50, and the sign of the 84-day return; daily; to 2026-12-04 | BTC, ETH perpetuals |
| Not read in the window | F-XS (holdout never run), sweep-reclaim v1, the quality set, Track A, CP-F, LFA, H1-L1 | |

**Proposal, three classes:**
- **Comparison, cannot be picked:** the same entry on the same timeframe was read in the window on any of the 13 coins or their spot markets, whatever its stop, exit, side or costs. **A near twin counts the same:** the same entry with a length or threshold changed, or with one condition added that, in my judgement, leaves most of its signals in place.
- **Related, can be picked:** it shares a building block or an input with a rule read in the window, but in my judgement the two fire mostly on different candles. The reading is printed beside it and named in the freeze record.
- **New:** neither.
- The same entry on another timeframe is not a twin.
- The judgement calls are mine and are visible below. The owner may overrule one before the file is frozen, not after.

### C. The 12 signals of part 1
| ID | Entry for a long | Timeframes | Own exit | Default hold | Data | Why it could work | Read in the window? |
|---|---|---|---|---|---|---|---|
| **R1** Shock fade (S1) | The candle falls by at least 3× ATR before (open − close), and its volume is at least 3× median volume | 15m, 1h, 4h, 1D | None | Standard | C | Forced selling runs out and buyers are paid to step in | **New** |
| **D1** US-window follow-through (S2) | At the 1h close at 15:00: close ÷ the 12:00 open − 1 is at least 0.5 × ATR(1D) ÷ close, with ATR(1D) of the last finished day | 1h, at 15:00 only | 03:00 next day | 8h | C | News and stock-market flows arrive then and take hours to work through | **New** |
| **M1** Laggard catch-up (S3) | BTC's candle return b is at least +0.5% (15m), +1.0% (1h) or +2.0% (4h); a coin's return over the same candle is at most a quarter of b; the two lowest are taken. Long the coin, short BTC | 15m, 1h, 4h | None; own stop: the pair has lost b | 4h; 8h on 4h | C | News reaches BTC first | **New** |
| **F1** Crowding fade (S4) | Daily at 14:00: the mean of the last three funding rates is −0.04% or lower. Short: +0.04% or higher | Daily at 14:00 | None | 2 days | C, F | Very one-sided funding means crowded borrowed positions that unwind | **New** |
| **U4** Trend with volume (S5) | Mondays at 14:00: the 28-day return is above zero and the mean daily volume of the last 7 days is at least that of the last 28. The signal is the Monday this first holds | Weekly | The first Monday it no longer holds; own stop 3× ATR(1D) | 5 days | C | A trend with growing turnover has new money behind it | **Comparison.** Near twin of the 28-day momentum rule: 13 spot coins to 2025-05-11, five to 2026-11-25. The volume condition leaves about half the signals |
| **M2** Relative overreaction (S6) | Daily at 14:00: the coin's 24h return is at least 8 points below BTC's. Long the coin, short BTC | Daily at 14:00 | None; own stop: the pair has lost half the gap | 2 days | C | A coin that runs far from BTC in a day comes part of the way back | **New** |
| **B1** 48-candle break (IF1's I1) | Close above the highest high of the 48 candles before t | 15m, 1h, 4h, 1D | Close below the lowest low of the 24 candles before; own stop 2× ATR | Standard | C | A new high draws in trend followers | **Comparison** on 15m and 1h (IF1, 13 coins) and on 1D (near twin of the 20-day break, 13 spot coins). **New** on 4h |
| **P1** RSI(2) dip in a trend (IF1's I2) | Close above EMA200 and RSI(2) below 10. Short: below EMA200 and RSI(2) above 90 | 15m, 1h, 4h, 1D | Close moves from at or below EMA10 to above it, or 24 candles; own stop 2× ATR | Standard | C | Short dips in a trend are bought | **Comparison** on 15m and 1h (IF1) and on 1D (near twin of the tournament's RSI(2) rule). **New** on 4h |
| **R2** VWAP band (IF1's I3) | Close below the UTC day's VWAP by more than 2× ATR, and the 1h EMA200 is not falling | 15m, 1h | A close at or above VWAP, or the next UTC day's first open; own stop 1.5× ATR | Standard | C | Price far from the day's average price is pulled back to it | **Comparison** (IF1, 13 coins) |
| **R4** Sweep and reclaim (practice v1, setup S2) | The level is yesterday's low or the 48-hour low. The candle before closed above it; this candle's low is below it by at most 1× ATR before, and it closes above it | 15m, 1h, 4h | None | Standard | C | Stops below a known low are taken and price snaps back | **Comparison** (practice v1, nine coins, AVAX and LINK among them) |
| **T1** EMA cross (earlier trend rule) | EMA20 moves from at or below EMA50 to above it | 15m, 1h, 4h, 1D | The opposite cross; own stop 2× ATR | Standard | C | Trends last longer than chance would have it | **Comparison** on 4h (row 1) and on 1D (F-VT; tournament). **New** on 15m and 1h |
| **M3** 28-day strongest against weakest (XS-28's score) | Mondays at 00:00: rank the coins by close ÷ the close 28 days earlier − 1. Long the two highest, short the two lowest. The signal is the Monday a coin enters a group | Weekly | The first Monday it has left the group | 5 days | C | Winners among coins keep winning for some weeks | **New** in the window: its holdout was never run. Its result on 2021–2024 is known (rows 25–27, failed) |

**Notes for the build**
- R1 to M2 are the six ideas of the withdrawn batch text. Their watch-hour limits are gone; hours are now a view of the results.
- B1, P1, R2 and T1 take their entry, own exit and own stop from `intraday_futures.py` and `strategy.py` as they stand. R4 takes the candle pattern of practice setup S2 from `practice_signals/rules.py`; the practice plan's targets are not used. M3 takes XS-28's score; XS-28 itself held three and three of 13 coins.
- M1 for a falling BTC is the mirror: the two coins that fell least, or rose, are sold and BTC is bought.

### Decision for the owner
Part 2 is issuecomment-8112688179. One sentence covers both parts: **"signal-library-v1 approved"**, or changes.

---
_Prepared by Claude (research and statistics review). Definitions only: no code, no market data read, no run._

---
_Generated by [Claude Code](https://claude.ai/code)_
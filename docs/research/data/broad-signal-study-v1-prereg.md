<!-- claude-question:broad-signal-study-v1 -->
## Pre-registration `broad-signal-study-v1`: one signal library, every result kept, the best three tested on unseen data

**In one line:** about 44† signals on 15m, 1h, 4h and 1D are run through one method on data already held; every result is kept; a rule fixed here picks at most three; only those are read on unseen data; winners go to paper tracking. It replaces `short-swing-batch-v1` (issuecomment-8112289965, not approved) and keeps its six ideas. **No data was read to write this.** Every number I chose is marked †.

### 1. My plain view
- **A wide screen is the right tool for the owner's aim,** on one condition: nothing found on the screened data is called good. With hundreds of results, the best ones look good by luck. Only the unseen test says anything.
- **Chances, by my arithmetic for about 125† signal-and-timeframe units:**

| A signal's true yearly Sharpe after costs | Picked as one of three | Then earns the label on unseen data | Both |
|---|---|---|---|
| 1.0 | about 1 in 3 | about 1 in 2 | about 1 in 5 |
| 1.5 | about 2 in 3 | about 4 in 5 | about 1 in 2 |
| 2.0 | about 9 in 10 | about 9 in 10 | about 6 in 7 |

- **If nothing in the library is real,** the three picked are luck, and at least one still earns the label up to 27% of the time. So the label means "watch it on paper".
- **A claim of an edge stays under statistics rules v3:** the first check at 0.5%, then the forward test at 1%.

### 2. The signal library, version 1
One standard setting per signal; a second setting is another signal and needs a reason. **Bold = part 1.** "Comparison" = an earlier signal whose results on the unseen window are already known, so it is shown and cannot be picked.

| Family | Signals |
|---|---|
| Trend | **T1** EMA50 above EMA200 (earlier) · T2 28-candle momentum · T3 ADX above 25 with its direction · T4 three timeframes agree · T5 **RSI momentum (study chat)** |
| Breakout, volatility | **B1** 48-candle break (IF1's I1, comparison) · B2 break after a squeeze (owner's b) · B3 wide-range candle · B4 narrowest range of seven, then a break |
| Pullback | **P1** RSI(2) dip in a trend (I2, comparison) · P2 return to EMA20 in a strong trend (owner's d) · P3 15m turn with the daily trend (owner's a) |
| Reversal | **R1** shock fade (S1) · **R2** VWAP band (I3, comparison) · R3 band extreme in a flat market · **R4** sweep and reclaim (practice v1, comparison) · R5 five candles one way with extreme RSI · R6 capitulation day |
| Volume | U1 volume spike, with the candle · U2 price high without a volume high · U3 taker-buy share extreme, if that column is in the files · **U4** trend with volume (S5) |
| Levels | L1 break of yesterday's high or low · L2 rejection there · L3 last week's high or low · L4 break and retest · L5 **value-area re-entry (study chat)** |
| Time | **D1** US-window follow-through (S2) · D2 Asia range broken in Europe · D3 weekend move faded on Monday · D4 **quiet opening hour (study chat)** |
| Funding | **F1** crowding fade (S4) · F2 trend with funding on your side |
| Several coins | **M1** laggard catch-up (S3) · **M2** relative overreaction (S6) · **M3** 28-day strongest against weakest (XS-28) · M4 the same over 7 days · M5 1-day losers against winners · M6 most coins break out together |
| Combinations | C1 breakout with trend and volume · C2 pullback when funding is not crowded · C3 shock against the daily trend only · C4 squeeze break with the higher timeframe |

**The three ideas from the study chat** (source results are as reported to me; I have not seen the source):
- **T5 RSI momentum.** Long when RSI(14) closes above 70 after being at or below it; short below 30 the same way. Own exit: RSI crosses 50. Stop: the standard stop of section 3. All four timeframes.
- **L5 Value-area re-entry.** Yesterday's value area is the narrowest price band holding 70% of yesterday's volume, built from 15m candles. The UTC day opens outside it and two candles in a row close back inside (15m or 1h). Trade towards the far edge, only if that edge is at least 1.5%† away, so the zone is wide against costs. Own exit: the far edge, with a stop a quarter of ATR(1d) beyond the near edge.
- **D4 Quiet opening hour.** Two first hours, as two entries: 00:00–01:00 UTC (the exchange's day starts) and 13:30–14:30 UTC (US stocks open). Quiet means the hour's range is at most half its 20-day median. Direction is the side of the first 15m close outside the hour's range. Own exit: one full range beyond that edge, stop at the opposite edge, ended after 12 hours†.
- The one-candidate rule belongs to the order-book round only. It does not hold these back.

**The exact formula and settings of every signal go into one library file, which I write next.** It is frozen by its hash, with the owner's yes, before any result of part 1 is opened. Later ideas go into a version 2.

### 3. One method for every signal
- **Entry:** market order 15 minutes after the signal candle closes. Long and short are shown apart.
- **Holding time, shown as a profile:** 15m signals at 2h, 4h, 8h, 1 day, 2 days; 1h at 4h to 5 days; 4h at 8h to 10 days; 1D at 1 to 10 days†. A signal with its own exit gets that as one more column.
- **Stop:** one formula for all: 1.5׆ ATR(1h) × the square root of the hold in hours. Results are shown with it and with the time exit alone.
- **Size:** each trade one seventh of the book, no leverage; a hedged trade (M1, M2, M4, M5) half on each leg. One open trade per coin per cell.
- **Costs a side:** fee 5 bps; slippage 3 bps on BTC and ETH, 5 bps elsewhere; funding as settled.
- **Hours:** all hours, with the owner's hours beside them (08:30 to 22:30 Colombo†; he may set others in his approval). No signal is removed.
- **Market type,** per day, from BTC alone: up, down or sideways (28-day return above +10%†, below −10%, between) and calm or wild (daily ATR against its one-year median).

### 4. Every result is kept
One table, one row per signal, timeframe, side, hold and hours view, good or bad: signals, trades, days with a signal, win rate, average win and loss, result before costs and after costs at 1× and 1.5×, largest drawdown, cost as a share of the risk; and each of these by coin, year and market type. The whole table is posted with its hash. Beside it: how good the best row of a library this size looks by luck alone.

### 5. The pick, fixed now
- **Unit:** one signal on one timeframe, both sides, all hours, with the standard stop, at 1.5× costs.
- **Score:** the mean daily result divided by its uncertainty (block bootstrap).
- **The hold is chosen on earlier data only.** For 2022 it is the best hold on 2020-07 to 2021; for 2023 the best up to 2022; for 2024 the best up to 2023. The unit's score is taken on those three test years together.
- **A unit can be picked only if:** the score is at least 2.0†; the result is above zero in each test year and in at least 4 of 7 coins; half its trades or more keep the cost within 10% of the risk (the platform's existing cap); it has at least 20† days with a signal; it is not "comparison".
- **The three highest scores are picked,** one timeframe per signal, skipping a unit whose daily results move with an already picked one (correlation above 0.7†). **Fewer than three, or none, if fewer qualify.**
- A unit that works only outside the owner's hours is picked all the same and marked "not tradable by hand".

### 6. The unseen test, and what a winner is
Each picked rule is frozen (signal, hold, stop, costs, code and data hashes), then read **once** on 2025-01-01 → 2026-11-30.

| Result | When | What it allows |
|---|---|---|
| `PASS_TO_FORWARD` | Rules v3 unchanged: the six check coins, p at or below 0.005, the usual hurdles | A forward test, tracked on paper for two years, using one of the five places |
| `PROMISING, NOT PROVEN` | All 13 coins, at 1.5× costs: above zero in total, in 2025 and in 2026, and in at least 7 coins; p at or below 0.10† | Paper tracking by the owner's separate yes. **No claim of an edge, no live use** |
| `NOT_SHOWN` | Anything else | Nothing |
| `TOO_FEW` | Under 10† days with a signal in the window | Not judged |

At 0.05 instead of 0.10 the false-label risk falls from 27% to 14% a round, and a real Sharpe-1.5 signal earns it 2 times in 3 instead of 4 in 5. The owner may choose.

### 7. Rare signals
- **No minimum number of trades.** The score keeps idle days as zeros, so a rare, strong signal can score as high as a frequent one.
- **A rare unit** (under 60† days with a signal in 2022–2024) is not fitted: it uses the default hold named in the library file and is judged on all of 2020-07 → 2024-12, which is more years. It needs a result above zero in at least 3 of those 5 calendar years.
- **On unseen data the label uses all 13 coins,** not six.
- The check coins' data before 2025 stay unused.

### 8. The trial budget: my proposal
- **Rule 5 of statistics rules v3 already fits:** a variant that stops at screening is not counted; a rule read on unseen data is. So this study adds **at most three** counted trials (65 → 68 of 100), plus one non-counting ledger row that points to the full table.
- **What controls luck:** the 0.5% first check and the five forward places for any claim; at most three picks a round; a new round only with the owner's yes; and a register of labels, so false alarms can be counted later.
- The cap of 100 then limits reads of unseen data. 35 remain.

### 9. Approved rules that stand in the way, and the change I propose for this study only
| Rule | Problem | Change |
|---|---|---|
| Rule 2: a variant must pass a 10% false-discovery screen | With about 650† rows nothing realistic can pass | The pick of section 5 replaces it; the screen figures are reported as information |
| Rule 2: design years 2022–2024, fixed folds | Too little earlier data to choose a hold, and too few years for rare signals | The seven design coins from 2020-07-01. Test years stay 2022–2024 for ordinary units |
| Rule 3: the check uses the six check coins | Unchanged for a claim. Too few events for the label and for rare signals | The label, which is new, uses all 13 coins in the unseen window |

Nothing else changes: the 0.5% and 1% levels, the five places, the check window, every past verdict and cost, the 10% cost cap, the order-flow pilot and the forward tests in progress.

### 10. Speed
1. **Part 1, soon:** the method and the 12 bold signals, taken from existing code where it exists. It gives the first full table.
2. **Part 2:** the rest of version 1, on the same method.
3. **The pick is made once, after part 2,** then the unseen test, each with the owner's yes.
4. **Later ideas:** version 2 is a new round of at most three picks.

### 11. Data and exposure
- **Held, as far as IF1's records show:** 15m and 1h candles with volume and the funding files for all 13 coins from 2020-06. 4h and 1D are built from 1h. I cannot see the PC; Lane R checks every file first and a missing one is named. Nothing is downloaded.
- **The screen opens no row from 2025 on and no check-coin file.** The program refuses.
- **Not unseen:** these candles were read under IF1's three rules up to 2026-12, which is why those signals are "comparison". I also know the broad history of these years.

### Decision for the owner
**Approve `broad-signal-study-v1` as written: the method, the three changes of section 9 for this study, the counting of section 8, and the build and run of part 1 on the seven design coins before 2025?** Not covered: the library file, part 2, the unseen read and any paper tracking; each needs its own yes.

**Owner: reply "broad-signal-study-v1 approved", or give changes** (for example your trading hours, or 0.05 for the label).

---
_Prepared by Claude (research and statistics review). A plan only: no code, no data read, no run, no approval implied._


---
_Generated by [Claude Code](https://claude.ai/code)_
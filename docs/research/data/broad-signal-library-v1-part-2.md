<!-- claude-question:signal-library-v1-part-2 -->
## Signal library, version 1, part 2 of 2: the other 31 signals, and room for version 2

Part 1 is issuecomment-8112656566: the rules for every signal (section A), the treatment of already-read signals (section B) and the first 12 signals. Everything there applies here. **Not approved yet.** I read code and posted notes only; no market data.

**Totals for version 1:** 43 signals, 109 signal-and-timeframe units. 19 units are "comparison" and cannot be picked; 90 can. One signal of the study text is dropped: L2 (rejection at yesterday's high or low) is the same candle pattern as R4.

### D. The 31 signals of part 2
The short entry is the mirror unless given. Default holds are the standard ones of section A unless given. Data are candles unless given.

**Trend**
| ID | Entry for a long | Timeframes | Own exit | Why it could work | Read in the window? |
|---|---|---|---|---|---|
| **T2** 28-candle momentum | Close ÷ the close 28 candles earlier − 1 moves from zero or below to above zero | 15m, 1h, 4h, 1D | It moves back to zero or below | Recent direction tends to continue | **Comparison** on 1D (the tournament's 28-day rule, 13 spot coins). **New** elsewhere |
| **T3** ADX with direction | ADX moves from 25 or below to above 25, and +DI is above −DI | 15m, 1h, 4h, 1D | None | A trend that has just become strong tends to run | **New** |
| **T4** Three timeframes agree | Close is above EMA50 on its own timeframe and on the next two higher ones, and this was not so one candle earlier | 15m (with 1h, 4h); 1h (with 4h, 1D) | None | A move backed by slower trends meets fewer sellers | **New** |
| **T5** RSI momentum (study chat) | RSI(14) moves from 70 or below to above 70. Short: from 30 or above to below 30 | 15m, 1h, 4h, 1D | RSI(14) crosses back through 50 | Strength attracts more buying | **New** |

**Breakout and volatility**
| ID | Entry for a long | Timeframes | Own exit | Why it could work | Read in the window? |
|---|---|---|---|---|---|
| **B2** Squeeze break | Band width = (upper − lower) ÷ middle. The width one candle earlier is at or below the 20th percentile of the 120 candles before t, and the close is above the upper band | 15m, 1h, 4h, 1D | None | Quiet periods end in one-way moves | **New** |
| **B3** Wide-range candle | High − low is at least 2× ATR before; the close is in the top quarter of the candle and above the previous high | 15m, 1h, 4h, 1D | None | A sudden wide candle shows urgent buyers | **New** |
| **B4** Narrowest of seven, then a break | The candle before t has the smallest range of the seven before t, and t closes above its high | 15m, 1h, 4h, 1D | None | The tightest candle marks a balance that is about to break | **New** |

**Pullback**
| ID | Entry for a long | Timeframes | Own exit | Why it could work | Read in the window? |
|---|---|---|---|---|---|
| **P2** Return to EMA20 in a strong trend | EMA20 above EMA50 above EMA200 and ADX at 25 or more; the low is at or below EMA20 and the close is above EMA20 and above the open; none of the five candles before touched EMA20 | 15m, 1h, 4h, 1D | None | In a strong trend the first dip to the average is bought | **New** |
| **P3** Turn with the daily trend | At the last finished day the close is above EMA50(1D) and EMA20(1D) is above EMA50(1D). RSI(14) was below 40 within the 12 candles before t, and the close moves from at or below EMA20 to above it | 15m, 1h | None | Entering a daily trend after a small setback gives a nearer stop | **New** |

**Reversal**
| ID | Entry for a long | Timeframes | Own exit | Why it could work | Read in the window? |
|---|---|---|---|---|---|
| **R3** Band extreme in a flat market (row 3's entry) | Close below the lower band, RSI(14) below 30, ADX below 20. Short: above the upper band, RSI above 70, ADX below 20 | 15m, 1h, 4h, 1D | Close at or beyond the middle band; own stop 1.5× ATR | Without a trend, stretched prices return | **Comparison** on 4h (row 3, five spot coins) and on 1D (near twin of the tournament's band rule). **New** on 15m and 1h |
| **R5** Five candles one way | Each of the last five closes is below the one before, and RSI(14) is below 25 | 15m, 1h, 4h, 1D | None | A long one-way run exhausts the sellers | **New** |
| **R6** Capitulation day | Long only. The close is at least 2× ATR before below yesterday's close; the day's volume is the highest of 20 days; the close is at least a quarter of the day's range above its low | 1D | None | Panic selling on record volume marks a low | **New**. Rare |

**Volume**
| ID | Entry for a long | Timeframes | Own exit | Why it could work | Read in the window? |
|---|---|---|---|---|---|
| **U1** Volume spike, with the candle | Volume at least 3× median volume; close − open at least 1× and under 3× ATR before; close in the top quarter of the candle | 15m, 1h, 4h, 1D | None | Heavy turnover in one direction is informed buying | **New** |
| **U2** Price high without a volume high | OBV adds a candle's volume when it closes higher than the one before and subtracts it when lower. **Short:** the close is the highest of 20 candles and OBV is below its highest value of the 19 candles before. Long is the mirror | 1h, 4h, 1D | None | A new high on shrinking participation is weak | **New** |
| **U3** Taker-buy share extreme | Taker-buy volume ÷ volume is 0.60 or more and volume is at least 1.5× median volume. Short: 0.40 or less | 15m, 1h, 4h. Data C, T | None | Aggressive buyers dominate a busy candle | **Related.** Practice v1 uses this share at levels |

**Levels**
| ID | Entry for a long | Timeframes | Own exit | Why it could work | Read in the window? |
|---|---|---|---|---|---|
| **L1** Break of yesterday's high | The close is above yesterday's high and no earlier candle today closed above it | 15m, 1h | None | Yesterday's extreme is a level many traders watch | **New** |
| **L3** Break of last week's high | The week runs Monday 00:00 to Sunday 24:00. The close is above last week's high and no earlier candle this week closed above it | 1h, 4h. Default hold 2 days | None | A weekly extreme matters to slower traders | **New** |
| **L4** Break and retest | Candle b closes above H, the highest high of the 48 candles before it. Within the next 12 candles, the first candle whose low is at or below H + 0.25× ATR and which closes above H and above its open, with no close below H since b | 15m, 1h, 4h | None | A broken level that holds as support confirms the break | **Related.** Uses IF1's break, fires on other candles |
| **L5** Value-area re-entry (study chat) | Yesterday's profile: rows of 0.02% of yesterday's first open; each 15m candle's volume spread evenly over the rows from its low to its high; the area grows from the busiest row, taking the busier neighbour each time (the upper on a tie), until it holds 70%. VAL and VAH are its bottom and top. Today's 00:00 open is below VAL; candles t−1 and t close inside the area, for the first time today; VAH is at least 1.5% above the close | 15m, 1h | High reaches VAH; own stop a quarter of ATR(1D) below VAL | Price accepted back into yesterday's busiest zone tends to cross it | **Related.** Practice v1 uses VAL and VAH for other patterns |

**Time of day and week**
| ID | Entry for a long | Timeframes | Own exit | Why it could work | Read in the window? |
|---|---|---|---|---|---|
| **D2** Asia range broken in Europe | The range is the high and low of 00:00–07:00. The first 15m close outside it between 07:00 and 12:00 is above its high | 15m, once a day. Default 8h | None | European traders set the direction after a thin Asian session | **New** |
| **D3** Weekend move faded on Monday | m = the 1h close at Monday 03:00 ÷ the 1h close at Friday 21:00 − 1. Long if m is at or below −1 × ATR(1D) ÷ close, with ATR(1D) of the last finished day | Weekly, Monday 03:00. Default 1 day | None | Weekend moves are made on thin volume and fade when full trading returns | **New**. Rare |
| **D4a, D4b** Quiet opening hour (study chat) | The hour is 00:00–01:00 (a) or 13:30–14:30 (b); R is its high − low. Quiet: R is at most half the median R of the same hour on the 20 days before. Within 12 hours after the hour, the first 15m close outside its range is above its high | 15m, once a day each. Default 8h | High reaches the hour's high + R; own stop at the hour's low; ended 12 hours after the hour | A compressed open stores a move, and the first side to break carries it | **New** |

**Funding, several coins, combinations**
| ID | Entry for a long | Timeframes | Own exit | Why it could work | Read in the window? |
|---|---|---|---|---|---|
| **F2** Trend with funding on your side | Daily at 14:00: the 28-day return is above zero and the mean of the last three funding rates is zero or below. Short: return below zero and the mean at +0.03% or above. The signal is the first day this holds | Daily at 14:00. Default 5 days. Data C, F | None | A trend you are paid to hold is not crowded | **Related.** The 28-day rule was read; the funding condition removes most of its signals |
| **M4** 7-day strongest against weakest | As M3 with the 7-day return, on Mondays at 14:00 | Weekly. Default 5 days | The first Monday it has left the group | Short-term winners among coins keep winning | **New** |
| **M5** 1-day losers against winners | Daily at 14:00: rank the coins by 24h return; long the two lowest, short the two highest | Daily at 14:00. Default 1 day | None | Yesterday's relative losers bounce | **New** |
| **M6** Break with company | The coin's own B1 break, and at least four of the other coins being read had one at t or in the five candles before | 1h, 4h | None | A break shared by most coins is a market move | **Related** on 1h (IF1's break; the company condition removes most signals). **New** on 4h |
| **C1** Break with trend and volume | B1 break, close above EMA200, volume at least 1.5× median volume | 15m, 1h, 4h | None | A break with trend and turnover behind it is less often false | **Comparison** on 15m and 1h: a near twin of IF1's break, since the two conditions leave about half its signals. **New** on 4h |
| **C2** Pullback when funding is not crowded | P2, and the mean of the last three funding rates is +0.02% or below. Short: P2's short, and the mean is zero or above | 1h, 4h. Data C, F | None | A dip is safer to buy when few borrowed longs are left | **New** |
| **C3** Shock against the daily trend | R1's long, only if EMA20(1D) is above EMA50(1D) at the last finished day | 15m, 1h, 4h | None | A sharp fall inside a rising market is a dip, not a turn | **New** |
| **C4** Squeeze break with the higher timeframe | B2, and the close is above EMA50 on the next higher timeframe | 15m, 1h, 4h | None | A squeeze breaks more often in the direction of the slower trend | **New** |

### E. My judgement calls, for the owner to confirm or overrule before the freeze
| Call | Why |
|---|---|
| **U4 is comparison** | Its core, the sign of the 28-day return, was read on all 13 spot coins in part of the window |
| **C1 on 15m and 1h is comparison** | Close above EMA200 and raised volume hold on about half of IF1's break candles |
| **F2, M6 on 1h and L4 are related, so they can be picked** | Each adds a condition that removes most of the read rule's signals, or fires on other candles |
| **U3 and L5 are related** | They share an input with the practice setups but not the pattern |
| **The same entry on another timeframe is not a twin** | That lets B1, P1 and C1 on 4h, and T1 on 15m and 1h, be picked |

I could not measure any of these overlaps; no data was read. The engine reports, without any outcome, what share of each related signal's candles coincide with the rule it is related to.

### F. Room for version 2
- **Version 1 is never edited after the freeze.** A changed setting is a new signal with a new ID.
- **A new idea** gets the next free number in its family and the same columns, and the same check for earlier readings.
- **Version 2 is a new round:** its own frozen file, the owner's yes, and at most three picks.
- **Every version 2 signal is marked "written after version 1's results were known"**, because by then they are. The unseen test is what still protects it.

### Decision for the owner
**Approve signal library version 1 as written in parts 1 and 2 (issuecomment-8112656566 and this comment), with the judgement calls of section E?** Both texts are then frozen by their hashes, and the results of part 1 may be opened when its run is done.

**Owner: reply "signal-library-v1 approved", or give changes.**

---
_Prepared by Claude (research and statistics review). Definitions only: no code, no market data read, no run._


---
_Generated by [Claude Code](https://claude.ai/code)_
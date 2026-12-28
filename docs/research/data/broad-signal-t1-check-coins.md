<!-- claude-question:t1-check-coins-v1 -->
**PROPOSED, NOT APPROVED**

## Plan `t1-check-coins-v1`: one test of T1 on 4h on the six check coins, old years (for the owner to approve)

**In one line:** T1 on 4h, exactly as it stands in the hand view, is read once on the six coins it was not found on, for 2020-07 to 2024-12, with a pass bar fixed here. This text is fixed before anyone reads the chosen book on those coins (step 5, layer 1 of `all-weather-plan-v2`).

**Fourth issue, 2026-12-28, before any approval.** It corrects one sentence of the third issue (sha256 `3b21cc5109b85ae38c644cc195fee35595afa2fa1244db7f357ea42de998c1fc`): T1's sells lost in three of the five years, not four. It replaces the third issue, the second issue (sha256 `37b33f7d34bddb104d3cad87bbf17c147cb2c21454b19eed3ce5a801ed228707`) and the first (sha256 `006c8e6563dce16eed48acc5c8983772ca7fc17a79139d4aebcf146e256de5fa`); none was decided on. Changed against the second issue: the reason for line 5 now uses USDT per trade (section 3); buys and sells are shown apart by year too (sections 1b and 6); and the newly known figures are listed (section 9). The rule, the data, the seven pass lines and section 5 are unchanged.

No code, no run, no market data read, nothing from 2025 on opened. I read #516, the rules, the code on `dev` at `aaf0049aa4c53fb8478568bc9de402a4f8fcf1a9` and PR #851 at `b377e74498bf0806baa8d0ce1cdb49b2f37f0266`. **Every number I chose is marked †.**

### 1. What is tested
One complete rule, nothing fitted:
- **Signal:** on 4h candles of one coin, EMA20 of the close crosses EMA50. Up is a buy, down is a sell. Both sides.
- **Stop:** 2 × ATR(14) of the 4h candles at the signal, resting at the exchange.
- **Exit, "own exit":** the opposite cross, or the stop, or **after 10 days (240 hours) at the latest.** On the seven design coins 216 of 759 trades ended at the 10-day limit.
- **View:** the hand view of `all-weather-plan-v2`, step 1, with the 15 answers (issuecomment-8141490245): 08:30 to 22:30 Colombo, 1,000 USDT, 0.5% risk a trade, 2% open risk a side, at most 100% of the account in open positions, the exchange's minimums, results booked day by day.
- **Costs:** fee 5 bps and slippage 5 bps a side, both × 1.5, and funding as it was.
- **No filter:** not "no new trades while BTC is falling", not "with trend and volume", not buys only.
- **Code:** T1 and the hand view are imported as they stand on `dev`, never copied and not changed.

### 1b. The program: layer 1's program (PR #851), with exactly these differences
**The same as layer 1:** the two steps `freeze` and `read`; the self-check on synthetic data before any data file is opened; the refusal of every row from 2025 on; the refusal of a second read; the written trade, signal and day lists; the hand view's own rule that a signal is skipped and counted when its hold cannot end before the last candle of 2024 (here the hold is the 10-day limit); judging on exact values, not rounded ones; zero is not above zero.

**Different, and nothing else:**
1. **The unit:** T1 on 4h with its own exit, alone, in place of the three members. No signal is left out while BTC is falling.
2. **BTC** is read only to label each trade's market type (falling, flat, rising) for the lines shown beside. It gives no signal, trade or judged figure.
3. **The verdict** has lines 5, 6 and 7 of section 3 besides layer 1's four.
4. **Shown beside,** more than layer 1 shows: buys and sells apart by year, how trades ended, the ten best trades, each year without the ten best trades, the average and the middle trade in USDT by year, the longest losing run, the largest total position, the result at 1× costs, wild and calm markets. All come from the same trade list. "Each member alone" falls away.
5. **Its own mark and ledger row:** a mark of its own beside layer 1's, so that neither read blocks the other; the ledger row names study `t1-check-coins-v1` and candidate `t1-4h`.
6. **Signals of one moment** go by the coins in the order of `CHECK_COINS`: AVAX, LINK, LTC, DOT, TRX, BCH.

### 2. Data
- **Coins:** AVAXUSDT, LINKUSDT, LTCUSDT, DOTUSDT, TRXUSDT, BCHUSDT (`CHECK_COINS`).
- **Dates:** 2020-07-01 to 2024-12-31, the same files as layer 1. A coin counts from the moment it is warm. No trade is entered whose 10-day limit lies after 2024-12-31. **Every row from 2025 on is refused.**

### 3. The pass bar
After 1.5× costs, in the hand view, **all seven lines** must hold. The program says `PASSED` or `NOT_SHOWN` by itself.

| # | Line | From |
|---|---|---|
| 1 | Above zero in total | Layer 1 |
| 2 | Above zero in 4 of 6 coins | Layer 1 |
| 3 | Above zero in 3 of the 4 years 2021 to 2024 | Layer 1 |
| 4 | Score of at least 1.0 | Layer 1 |
| 5 | **2023 and 2024 together above zero†** | My addition |
| 6 | **Still above zero without its five† best trades** | My addition |
| 7 | **No single coin gives more than half† of the total** | My addition |

- **Lines 1 to 4 are computed as PR #851 computes them.** A coin's result is the sum of its trades. A year's result is what was booked on its days. 2020 is shown and not judged by itself; it counts in the total and in the score.
- **The score** is the one of the old-years table: the mean daily result divided by its uncertainty, over every day from 2020-07-01 to 2024-12-31, days without a result included, also before DOT (2020-08-22) and AVAX (2020-09-23) began.
- **Line 5:** the sum of what was booked on the days of 2023 and 2024.
- "Best trades" are the five trades with the largest result after 1.5× costs. A coin's share is its result divided by the total.
- **Why line 5:** on the design coins the result per trade fell from 2.34 and 2.39 USDT in 2021 and 2022 to 0.82 and 0.61 in 2023 and 2024, and without the ten best trades 2023 and 2024 are below zero (−0.24 and −0.16 a trade). Without this line the test could pass on 2021 and 2022 alone.
- **Why lines 6 and 7:** on the design coins ten trades gave 937 of 1,163.
- **Lines 5 to 7 were chosen knowing the design-coin figures:** there T1 has +543 without its five best trades, DOGE gives 29%, and 2023 and 2024 are above zero.

### 4. One read, one counted trial
- Read **once**. A second read is refused, also after a crash. A self-check on synthetic data, labelled synthetic, comes before any data file is opened.
- The freeze record (code commit, data hashes, this text's sha256) is posted before the read.
- **One counted trial,** entered in the ledger after the read, pass or fail. This text can add at most one. Counted trials now: 67.

### 5. Order with layer 1, and two chances
- **This text is approved or refused before layer 1 is read.** After that it is not changed.
- **Approving this text commits to the one read, whatever layer 1 shows.** What is still decided later is only: the build, the review and merge of its program, and the owner's yes to the exact command and time. None of these may depend on layer 1's result.
- The two reads may come in either order.
- **If the read has not been run by 2027-01-31†,** that is recorded on #516 with its reason, and T1 is not read on these coins afterwards.
- **The chosen book and T1 use the same six coins and the same years. That is two chances to pass, and their results move together (0.45 by month on the design coins). One pass is weaker evidence than it looks.** If both pass, it is closer to one piece of evidence than to two.
- Each is judged alone. Neither result rescues, changes or re-judges the other.

### 6. What is shown beside, without judging
Each coin; each year, 2020 included; **buys and sells apart, in total and by year, with trades and USDT per trade;** BTC falling, flat and rising; wild and calm markets; how trades ended (opposite cross, stop, 10-day limit); the ten best trades; each year without the ten best trades; the average and the middle trade in USDT by year; the largest fall; the longest losing run; skip reasons; the largest total position; the result at 1× costs; the all-hours view. The full trade, signal and day lists are written so that the result can be recounted.

### 7. What a result means
- **`PASSED`:** T1's result does not belong only to the seven coins it was found on. **It does not test a new market:** these six coins rose and fell with the others in the same years. It allows nothing by itself: no read of 2025-2026, no use beyond paper. A read of new years needs its own text and the owner's own yes.
- **`NOT_SHOWN`:** T1 is not proposed for any read of new years.
- **Either way** the paper record `hand-paper-record-v1` is not changed.

### 8. What this changes in an approved text
`all-weather-plan-v2`, step 4, says: "Comparison units can only go to paper." **This text makes one exception: T1 on 4h gets this one read.** Nothing else in that plan or its addition 1 changes, and those texts are not edited.

### 9. What is already known (exposure statement)
- **T1 on 4h on these six coins has never been read,** on any date.
- **The coins are not unseen.** Earlier reads of them, as PR #851 lists them. I checked the two marked ✓ at their sources; the others I take from the PR and the exposure log.

| Earlier read | Coins | Years | Result |
|---|---|---|---|
| IF1, six rules on 15m and 1h (trials 19 to 24) | all six | 2021 to 2026 | all failed |
| F-XS, trend ranking, daily (25 to 27) | all six | 2021 to 2024 | all failed |
| ✓ Spot tournament, nine daily rules (4 to 12), spot (issuecomment-7203109547) | all six | 2021-09-30 to 2025-05-11 | none passed |
| ✓ CP-F, funding and positioning (51), by coin (issuecomment-7777838081) | LINK, LTC, DOT, TRX, BCH | 2021 to 2023 | DOT above zero, the other four below |
| Practice signals (54 to 56, 68), by coin | AVAX, LINK | 2022 to 2024 | both lost after costs |
| The two sealed reads (issuecomment-8139854538) | all six | December 2024 to warm up only; 2025 to 2026 read | both rules lost. Not T1 |

- Also seen: traded value 2022 to 2024, and dates, gaps and hashes of the files.
- **The exposure log is incomplete here:** its row for LTC, DOT, TRX and BCH leaves out CP-F and the spot tournament. Lane R found this. The log must be corrected in its next issue.
- **Known about T1 on the seven design coins, 2020-07 to 2024-12, hand view:** +1,163, every year above zero, 6 of 7 coins, largest fall 237, score 2.34, 759 trades, 28.6% won, longest losing run 24 (issuecomment-8144827853). Buys +1,085, sells +79. The ten best trades are all buys and all ended at the 10-day limit. With the default 48 hours: +19. With a 90-day limit in the earlier view: +4,163, of which 2021 gave 2,825, with a largest fall of 617.
- **Known about T1 on the design coins, in USDT per trade by year of entry, 2020 to 2024:** all trades 1.59, 2.34, 2.39, 0.82, 0.61. Buys 4.43, 3.71, 1.75, 2.52, 2.04. Sells −1.86, 0.86, 3.07, −1.02, −0.88. The middle trade −5.16, −3.13, −4.09, −5.19, −4.25. Without its ten best trades −0.84, 1.20, 1.06, −0.24, −0.16. It had 11 trades of +50 or more: 3, 2, 2, 3 and 1 in those years.
- **T1 stays as it is, with both sides,** although its sells lost in three of the five years (2020, 2023 and 2024). Testing buys only would be a choice made on results already seen.
- **Known about a close relative on new years:** `ema-trend-atr-stop` v1 (ledger row 1, issuecomment-7172876701): the same cross and 2× ATR stop, buys only, spot, five coins, no 10-day limit, 2025-05-12 to 2026-11-25. 159 trades, 25% won, −0.18% a trade, −10.8% in total while holding the coins lost 44.9%. `FAIL`. T1's sells on new years have never been read.
- **T1 was found by searching results already seen.** This text is written after all of the above.

### 10. Size and chances
- **Expected:** about 650† trades, six sevenths of 759.
- **My judgement, not a measurement:** lines 1 to 4 are more likely met than not, because of 2021 and 2022. Line 5 decides most. If T1 has no edge left in calm years, line 5 is met about one time in two by luck.

### Decision for the owner
**Approve `t1-check-coins-v1` as written: one read of T1 on 4h on the six check coins for 2020-07 to 2024-12, in the hand view, with the seven pass lines, as one counted trial, fixed before layer 1 is read?**

**Owner: reply "t1-check-coins-v1 approved", or give changes.** Approving it commits to the one read (section 5). The build, and the exact command and time of the run, still need their own yes.

---
_Prepared by Claude (research and statistics review). A plan only: no code, no market data read, no run, nothing from 2025-2026 opened._


---
_Generated by [Claude Code](https://claude.ai/code)_

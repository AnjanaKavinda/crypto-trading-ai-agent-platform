<!-- claude-question:confirmation-study-v1 -->
## Pre-registration `confirmation-study-v1`: does a second signal's agreement add anything? And one test of M6 on 4h, buys only (final text for the owner to approve)

**In one line:** two kinds of confirmation are tested on three 4h entries; every result is kept; at most two "confirmed books" then get one sealed read each on the unseen data; and M6 on 4h, buys only, gets one sealed read of its own. **Revised on 2026-12-28 after an outside review, before any approval; the changes are listed at the end.** No code written. I did not have the full table: I use the figures given to me, which project control has checked against the result files.

### 1. My plain view
- **The direction is sound, on two conditions:** the confirmations are few and different in kind, and each must show what it adds to the same entry. Counting indicators that agree is not confirmation when they share one cause: B1, C1, M6 and L4 are all the same breakout.
- **"Company" is the interesting one.** Requiring that most other coins broke out too turns the 1h breakout from a clear loss into a gain and helps on 4h at 5 and 10 days, though not at 2 days. That points to a whole-market trend effect.
- **Trend and volume (C1) changes less:** it has 896 trades where B1 has 1,061. Those are two separate runs, so the figure does not say which trades were removed; stage 1 measures that properly.
- **Every one of these ideas comes from data already seen.** The full study found no single rule above luck, and the one book that qualified scored 1.03 where luck's best of 31 is about 1.83.
- **Stacking filters runs out of trades.** M6's 10-day buys are 212 trades from only 90 days with a signal. A third filter leaves too little to judge.

### 2. What I keep and what I drop
- **Keep:** company; trend and volume; both together. T5 with company is the most telling new question, because T5 does not itself need a breakout.
- **Drop:** T5 with L4 (stacking without a reason); order flow at the breakout level for now (U5 showed nothing, the data are not held for the unseen coins and years, and the order-book pilot is not finished); "five or more agree" (one cause counted several times).

### 3. The study
**Entries, all on 4h and as in the library:** B1 (48-candle break), T5 (RSI momentum), L4 (break and retest).

**Confirmations, judged at the entry's own signal candle** (for L4 that is the retest candle):
- **A, company.** At least two thirds of the other coins in the fixed list had a B1 break the same way at that candle or in the five completed candles before. The list is the seven design coins in stages 1 and 2 (4 of the other 6) and all 13 coins on the unseen data (8 of the other 12). **The number needed never falls.** A peer whose history is missing counts as "no break", and the signals lost that way are counted and reported.
- **B, trend and volume.** For a buy the close is above EMA200; for a sell, below. For both, volume is at least 1.5× median volume.
- **A and B together** fail if either fails.

**Method:** that of `broad-signal-study-v1` with its addenda: entry 15 minutes later, the standard stop, the same costs, every hold shown, the owner's hours and "above the market" beside.

**Stage 1: description, on the seven design coins, 2020-07 to 2024-12. No counted trial; these data are already seen.**
- **Inside the entry.** Each entry is run once without any filter. Every signal is marked "confirmed" or not before any trade is taken. The entry's trades are then divided by that mark. Trades are matched by coin, side and signal time; a retained share is never worked out from two separate runs.
- **As a book of its own.** The filter is applied before the one-trade-per-coin rule, and the entry is run again.
- **Kept for each entry, confirmation, hold and side:** trades and days with a signal; the result per trade after 1.5× costs for confirmed and for other trades, and their difference; the whole-book result, largest fall and "above the market"; the winning trades the filter left out; by year and by coin; how closely the confirmed entries' daily results move together.
- **Random control, for description only.** 1,000 draws with a fixed seed. Each draw takes whole UTC days with a signal, within the same entry, year and side, as many days as the confirmed trades have, and keeps every coin's trade on a drawn day. Reported: the trade counts of the draws and the share of draws whose result per trade is at least as good. **It is not a formal test.**

**Stage 2: three confirmed books, chosen by rule.**
- **`BOOK KA`, `BOOK KB`, `BOOK KAB`:** the three entries with A, with B, and with both. Equal shares.
- **Holds.** Each member's hold is chosen once, on the confirmed member alone, by the approved final-hold rule (issuecomment-8120727092). The same hold is then used for its two controls: the same entry's other trades, and the entry without any filter.
- **Members.** A member with under 30† confirmed trades in 2022–2024 is left out before the shares are set. A book needs two members.
- **A book qualifies** on 2022–2024 at 1.5× costs if it meets the family-book conditions of addendum 3 (score at least 1.0, above zero in two of three years and in 4 of 7 coins, above the market, the cost cap) **and** the confirmation added something: member by member with equal weight, the result per trade of confirmed trades less that of the other trades is above zero in at least two of the three years. A year in which a member has no trades on either side does not count as a year won.
- **At most two† books go on,** highest score first. **If fewer qualify, nothing replaces them.**
- **This gate is weak,** because the ideas came from these years. The unseen read is the only real test.

**Stage 3: one sealed read each on the unseen data.**
- 2025-01-01 → 2026-11-30, all 13 coins, one thirteenth of the book per trade (addendum 1), the book's own figures only, with the owner's own yes.
- **Shelves as in addendum 3:** `GOOD CASE` or `PROMISING, NOT PROVEN`. A book cannot earn `PASS_TO_FORWARD`.
- **A separate sentence, apart from the shelf: did the confirmation help?** It did if confirmed trades earned more per trade after 1.5× costs than the same entries' other trades. The book is also shown against the unfiltered entries. A book can reach a shelf and still not have helped.
- **The controls are fixed figures for reading only.** No control can be promoted.
- **One counted trial per book.**

### 4. M6 on 4h, buys only: one sealed read of its own
**The finding, on the seven design coins:** 10 days, with the stop, 1.5× costs: 212 trades from 536 signals on 90 days, score 3.09, above zero in every year from 2020 to 2024 and on all seven coins, and close to the same in the owner's hours. In 2022–2024, per 1,000 of the book: M6's buys +1,133, of which +866 above the market; B1's buys without the company +659, and −53 against the market.

**My view: one sealed read is fair. It is not strong evidence.**
- **For it:** company made the difference for buys in two of three years, at 5 and at 10 days. It earned in 2022, a falling year. There is a reason for it.
- **Against it:** it is among the best four rows of about 8,000, and luck's best is 3.32. The side was chosen after the results, in years when nearly every buy row won. The 212 trades come from 90 days, 57 of them in 2022–2024, and only 8 lie in a falling BTC market, where it lost 183. DOGE gives a third of the result. The 1h versions lost in 2022, so they add little. The registered form, both sides, scored 1.22.

**The rule, frozen now**
- The coin closes above the highest high of the 48 candles before, and company (section 3, A) holds. **Buys only. 4h. Hold: 10 days.** That is what the approved final-hold rule gives when it is applied to the buys-only rows: 3.094 against 2.934 for 5 days and 1.950 for 2 days. **Five days is not a fallback.**
- The standard entry, stop and costs; one thirteenth of the book per trade.
- **One sealed read:** 2025-01-01 → 2026-11-30, all 13 coins, company as 8 of the other 12, with the owner's own yes. One counted trial.

**Three guards**
1. **Above the market, after costs.** A buys-only rule earns whatever the market gives. For any shelf, and for a claim, its result after 1.5× costs less the market estimate must also be above zero on the unseen data.
2. **The claim rule stays.** `PASS_TO_FORWARD` only by statistics rules v3 at 0.5%, on the six check coins. Those are the trades of the same 13-coin signals that fall on the six coins; company is not worked out again among six.
3. **No precedent.** It is the one row chosen after results that gets an unseen read in this round. Any other goes to paper on new days. That holds for the other rows of project control's later search too, such as T5 on 1D buys and C1 on 4h buys. They are the same kind of thing, buying strength on 4h and 1D in a rising market, and they move together. **This one read stands for that whole group.**

The "large fall" mark is worked out by the engine on 2022–2024, as its rule says; the 343 per 1,000 given to me covers the whole period.

### 5. The order of the reads, and results that overlap
- **The reads of `BOOK L` and of M6's buys need not wait for the confirmed books.** The books are chosen by the rule above from data before 2025, and the code for "company" is the same for both.
- **Every rule in this text is fixed before any unseen figure is seen.** The freeze record for each read holds the members, holds, code commit and data hashes.
- **Overlapping results count once.** M6's buys are half of one member of `BOOK KA`. If both reach a shelf, they are one finding: only the one with the higher score joins the followed group.

### 6. The chances, as illustrations
From a simple model that looks at the score alone and at each test by itself. They are not measured chances.

| If the candidate is truly worth | `GOOD CASE` | `PROMISING` |
|---|---|---|
| Nothing | About 1 in 6 | About 1 in 10 |
| A Sharpe of 0.5 a year | About 4 in 10 | About 1 in 4 |
| A Sharpe of 0.7 to 0.8 a year | About 1 in 2 | About 4 in 10 |

- **Nobody knows what share of such ideas is real.** If one assumes 1 in 5, a candidate that passes is still about an even chance. With another assumption the answer changes.
- **With four tests in this round** (`BOOK L`, two books, M6's buys), the chance that at least one worthless candidate clears a score of 1.0 is high. If all four were worthless and independent it would be about 1 in 2.
- **On the design years everything here will look good.** That says nothing; it came from there.

### 7. Small account
On 13 coins a book of three members gives each trade about 26 USDT of a 1,000 USDT book. Most such trades are under Binance's minimums. The small-account figure is reported at the sizes the book really has, and no order is ever made larger to reach a minimum. **These books are research results, not an account plan.**

### 8. What does not change
`BOOK L` and its read; every rule of `broad-signal-study-v1`; the shelves and their levels; statistics rules v3 for any claim; no live trading. Trials in this round if everything is read: `BOOK L`, two books and M6's buys, 65 → 69 of 100.

### 9. What Lane R builds
Company as a share with its fixed list and its rule for missing history; the two confirmations on B1, T5 and L4; the two comparisons and the random control of stage 1; the three books with their two controls; the sealed reads.

### Decisions for the owner
1. **Approve `confirmation-study-v1` as written in sections 1 to 3 and 5 to 9?** Reply **"confirmation-study-v1 approved"**, or give changes.
2. **Approve the one sealed read of M6 on 4h, buys only, as written in section 4?** Reply **"m6-buys-only one test approved"**, or leave it out.

### Revised after the outside review (2026-12-28)
Added: the two exact comparisons and the rule against inferring a retained share; the exact random control; the fixed peer list, 8 of 12, and missing history; the six-coin check as a subset of the same signals; the hold of 10 days stated, with 5 days not a fallback; holds chosen on the confirmed member and reused for the controls; "did the confirmation help" as a sentence apart from the shelf; the market guard after costs and for a claim too; overlapping results counted once; the small-account note. Changed: the chances are now marked as illustrations, and "896 of 1,061 stay" is withdrawn. Not taken up: waiting with the reads of `BOOK L` and M6's buys until the books are chosen. **Added later the same morning, before any approval:** in section 4, guard 3, that M6's read stands for the other buying rows found afterwards.

---
_Prepared by Claude (research and statistics review). A plan only: no code, no market data read, no run._

---
_Generated by [Claude Code](https://claude.ai/code)_

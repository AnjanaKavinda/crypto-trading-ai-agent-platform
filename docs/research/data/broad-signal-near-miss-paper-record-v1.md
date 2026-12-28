<!-- claude-question:near-miss-paper-record-v1 -->
## `near-miss-paper-record-v1`: following four near misses on paper, on new days only (final text for the owner to approve)

**In one line:** four results that came close in `broad-signal-study-v1` are followed together from now on, on paper. It uses no unseen data from before its start and no forward place, and it claims nothing. Its one judgement after 24 months is a counted trial. **Revised on 2026-12-28 after an outside review, before any approval; the changes are listed at the end.** No code written, no data read.

### 1. My plain view
- **It is honest,** because nobody has seen the new days.
- **It is slow and it says little.** Section 5 gives illustrations.
- **Its real use** is practice, seeing how the four behave together, and seeing early if something breaks.
- **They are the best of about a hundred,** on data where the best was no better than luck.

### 2. The members
| Member | As run in the study | Why it is here |
|---|---|---|
| **M6 on 4h, both sides** | Break with company | Score 1.22 |
| **T5 on 4h** | RSI momentum | Score 1.27; all seven coins above zero |
| **R2 on 1h** | VWAP band with the 1h trend | "Comparison", so it could never be picked; new days are the only honest test it can have. In the tables it gained in falling and in wild markets, where the other three lost |
| **`BOOK T` on 1D** | The daily trend family (T3 and T5 on 1D) | Score 0.96 against a bar of 1.0 |

- **Left out: `BOOK M` on 4h.** M6 is half of it, so M6 would count twice; its other half is the laggard idea, which lost at the hours it was written for.
- **Each member's rule is exactly the one that was run:** the seven design coins, the standard stop, the same costs. A single rule's hold is the one the approved final-hold rule gives from the data before 2025; `BOOK T`'s members keep their default holds. The engine's output is posted in the freeze record before the start; nobody chooses a hold by hand.
- **This M6 is the two-sided rule.** It is kept apart from the buys-only test of `confirmation-study-v1`, and neither replaces the other.
- **Four equal shares, fixed. No member is replaced.**

### 2a. Three lines shown beside the group, for information only
Project control's later search of the tables found more rows of the same kind. Three are shown in the record; none is a member.
| Line | What it is |
|---|---|
| **M6 on 4h, buys only, 10 days** | The rule of `confirmation-study-v1`, section 4, on the seven design coins |
| **The pair: half M6's buys, half R2 on 1h** | In the tables: +242, +173 and +368 in 2022, 2023 and 2024, and about level in a falling BTC market, where M6's buys alone lost 183 |
| **T5 on 1D, buys only, 5 days** | Score 2.99 in the tables. It is the buying half of one member of `BOOK T`. Its signals come at 00:00 UTC, outside the owner's hours |

- **A shown line is never judged and can never be promoted from this record.** Only the group of four is judged.
- **About the pair, plainly.** Its figures are the two rows added at half weight, not a joint run. It looks balanced because it was put together from the table to be balanced: R2 was the row that gained where M6's buys lost. M6's buys have only 8 days with a signal in a falling BTC market, so that balance rests on very little. The idea is still sensible: one rule that buys a rising market, and one that trades pullbacks in both directions.
- **If M6's buys reach a shelf on the unseen data,** a judged pair of M6's buys and R2 can be proposed by a new text. Until then it is a line to watch.
- **T5 on 1D, buys only, gets no test of its own.** It is the same kind of thing as M6's buys: buying strength in a rising market. M6's one read stands for that whole group of rows.

### 3. The record
- **The start** is the first UTC day after the build, named in the freeze record. **The group starts flat.** A position the rule would already hold is not rebuilt, and no result from before the start is shown or counted.
- **Warm-up.** The indicators need earlier candles. The program may read up to 150† days of candles before the start for that purpose alone. It takes no trade in them, stores no result and prints nothing from them.
- **Daily value.** At the end of each UTC day the group is valued with open trades at the last price, after fees and slippage at 1.5× and funding as settled.
- **All hours are the main record.** In the owner's-hours view, a share whose signal falls outside those hours stays in cash; that includes the daily signals at 00:00 UTC.
- **Faults.** A day on which the program did not run is logged as "not running", apart from a day without trades. A missing price is replaced by the last known one and logged.
- **Every screen says "Near miss — followed on paper, nothing passed".** No order path, no size advice.
- **Shown to the owner,** for the group and each member: present positions, the result after costs, the figure "above the market", the largest fall, the owner's-hours result and the next review date.
- **It is kept apart** from the group of addendum 3, whose members have passed an unseen test.

### 4. Reviewed, judged and stopped
- **After 12 months:** a report, for information only.
- **After 24 months: the group is judged once,** at 1.5× costs: above zero in total and in at least 4 of 7 coins, with a score of at least 1.0. If it passes, it is a `GOOD CASE` and may join the followed group of addendum 3.
- **This one judgement is a counted trial,** entered in the ledger when the record starts. It stays counted if the group stops early.
- **Members are shown but never judged or promoted one by one.** A member that stands out can be put up for a proper test of its own, by a new text.
- **The stop.** The group ends for good when its daily value is at or below 75% of its highest daily value so far, the starting value included. Open trades are then closed at the next 15m open, with costs. **A stopped group cannot pass.**
- **The owner may end it at any time.** That is recorded as "discontinued", and it cannot pass either.

### 5. The chances, as illustrations
From a simple model that looks at the score alone. They are not measured chances.

| If the group is truly worth | Up after one year | Passes after two years |
|---|---|---|
| Nothing | About 1 in 2 | About 1 in 6 |
| A Sharpe of 0.35 a year | About 2 in 3 | About 3 in 10 |
| A Sharpe of 0.8 a year | About 4 in 5 | About 1 in 2 |

- **One good year proves nothing.** That is why the first review judges nothing.
- **Three of the four lost in falling and in wild markets** in the tables, and R2's gain there was small in the owner's hours. How closely the four move together day by day has not been measured; the record will show it.

### 6. Small account
In a 1,000 USDT book each single member has about 36 USDT a trade, and each of the two daily rules about 18. Most of these are under Binance's minimums. The small-account figure is reported at these real sizes, and no order is ever made larger to reach a minimum. **This is a research record, not an account plan.**

### 7. The rule this changes, and why that is fair
- **The rule:** only a result that passed the unseen test is followed on paper (addendum 3), and a "comparison" signal cannot be picked.
- **The change:** these four may be followed as a record without having passed anything, as VT-EMA is.
- **Why it is fair:** the rules are frozen as run, the judgement uses new days only, its bar and its date are fixed now, and it is counted as a trial.
- **The risk** is one more list that can look good by luck. The single judgement of the group is there to limit that.

### 8. What does not change
`BOOK L` and its read; the shelves and their levels; the VT-EMA record and the gold forward test; statistics rules v3 for any claim; no live trading. Counted trials: one more for this record.

### Decision for the owner
**Approve `near-miss-paper-record-v1` as written: M6 on 4h, T5 on 4h, R2 on 1h and `BOOK T` on 1D, followed on paper as one group on new days, judged once after 24 months as a counted trial?**

**Owner: reply "near-miss-paper-record-v1 approved", or give changes.**

### Revised after the outside review (2026-12-28)
Added: the flat start and the warm-up rule; the daily valuation; the exact stop and what follows it; "not running" days and missing prices; the owner's-hours view in cash; the two-sided M6 kept apart from the buys-only test; the 24-month judgement as a counted trial; the small-account note. Changed: "all four move together" is withdrawn, since R2 behaved differently; the chances are marked as illustrations. Not changed: the four members and the bar. **Added later the same morning, before any approval:** section 2a, three lines shown for information.

---
_Prepared by Claude (research and statistics review). A plan only: no code, no market data read, no run._

---
_Generated by [Claude Code](https://claude.ai/code)_

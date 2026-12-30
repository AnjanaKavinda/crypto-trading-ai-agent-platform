<!-- claude-plan:trade-anatomy-v1 -->
**PROPOSED, NOT APPROVED.** For the owner's and Astra's review. No approval is recorded by this comment.

## Plan `trade-anatomy-v1`: what happened inside winning and losing trades

Statistics lead, 30 December 2026, **fourth issue**, in the same comment. Earlier bodies: first issue sha256 `8fcbc237aaa7e3e37a4e1e0f10e26bf0005bc0a247e863b5f64a2ba34f22e181`, second issue `7ee9a40018aec6423b017a284ec0bc065557e1649eea9e98b58b2e594fe79919`, third issue `da0082c1b1541e2a41c5040b2afd0a6e271c046d1f6175ca19310ec22e3e8347`. **Changed in the fourth issue, after Astra's review of the third (30 December, not on GitHub): three clarifications and no change of scope, thresholds, clocks or lines.** What a remade list can and cannot be checked against (section 1); the exact time borders of marks, stops, snapshots and funding (sections 2 and 4); the three money bases and how unresolved cases count (sections 3 and 6). **Changed in the third issue, after Astra's review of the second:** the plan is now the path study alone. The screen of facts before the entry, the outside facts, the table with later years and every word on forward tests are taken out; each needs its own later text. Definitions are made exact. Every number I chose is marked †; all of them were chosen after the old-years totals were known and before any path was measured. Nothing in it may be built or run before the owner's yes. Not financial advice.

## In short

- **The study only measures.** For every old-years trade (2020-07 to 2024-12) it measures the path between entry and exit. It tests no change and gives no pass word.
- **It shows observed profit, not profit that could have been kept.** A price seen at a candle's close is not a sale at that price.
- **His hours and all 24 hours are both shown,** for the entries and for the times of looking. No money is compared between accounts with different sizing, and nothing here says what night trading earns.
- **Four lines, fixed now, say which direction is worth a later text.** If none holds, no change is advanced. That would not show that the losses were unavoidable.
- **No 2025-2026 data, no download, no raw file leaves the owner's computer, no counted trial.**

## 1. Which trades

Four accounts, each in two entry lists. Nothing is added across accounts.

| Account | Hand view (his hours), trades and result | All-hours view, older equal sizing | Per-trade list |
|---|---:|---:|---|
| T1 unchanged, seven design coins | 759, +1,163.446 | 1,243, +1,564.917 | hand: saved. All hours: **only the report's total survives** |
| T1 unchanged, six check coins | 692, +494.613 | 1,107, +736.462 | both saved; the all-hours rows have no entry price, exit price or quantity |
| The shared book (U1, B3, C1), seven coins | 1,393, +282.355 | 2,850, +1,334.032 | hand: saved. All hours: **only the report's total survives** |
| The shared book, six coins | 1,206, +52.503 | 2,269, +362.199 | both saved; the all-hours rows have the same blank fields |

Results in USDT after 1.5× costs. I checked every figure of this table at the saved lists and reports. The T1 row is "lead: T1 4h own exit"; the report's other T1 row with 1,020 trades is a different version and is not used.

- **The totals name the versions. Their differences are not the value of night trading:** the two views size trades differently.
- **What is missing is made again, and only that:** the two seven-coin all-hours lists, and the blank fields of the two six-coin all-hours lists. By the original program version, rules, input files, sizing and order of signals; on his computer; under the later run's yes, which names it. No old strategy is ranked again, and no result is picked because it fits.
- **Before any path is measured, every list is checked against every reference figure that survives, at the precision that was really saved.** The old reports hold three decimals; the trade lists hold six for the risk and nine for the results. Numbers of trades must be equal. Every surviving figure by year, coin, market group, day and trade is compared. Surviving trades are matched one to one by account, entry list, member, coin, side and signal time; a double key is refused.
- **A field that was never exported is reconstructed, not verified.** That is so for the blank prices and quantities of the six-coin all-hours lists.
- **Where only a report's figures survive, the list is called an "aggregate-checked reconstruction",** with the checks that could not be made named beside it. That is so for both seven-coin all-hours lists: a remade list cannot be checked trade by trade against a list that no longer exists.
- **If a needed check fails or no reference is there, only that account and view is marked "not available".** The others are reported. **If one of the two deciding accounts (T1 in the hand view, seven and six coins) is not available, no direction can advance.**
- **No all-hours account with the hand view's size rules is made.** That would be a new replay.

## 2. The measures

- **Times.** A 15-minute candle closes at its opening time plus 15 minutes, on the UTC grid. The saved exit time of a stopped trade is the opening time of the candle in which the stop was hit; the moment inside that candle is not known. That is how the parent program writes it.
- **A mark** is the close of a completed 15-minute candle, strictly after the entry and strictly before the saved exit time. The candle's closing moment counts, not its opening label. How long a trade lasted is its saved exit time less its entry time.
- **Two clocks.** "His hours": marks whose closing moment lies from 03:00 to 17:00 UTC, both included (08:30 to 22:30 Colombo). "Every hour": all marks.
- **The value at a mark** is an estimate of what the trade would give if closed at that price: price result on the trade's real size, less entry and exit fee and slippage as the parent program charges them at 1.5×, with the funding paid up to that moment, each payment once and not multiplied. As in the parent program, a payment at the moment of the entry is not counted and a payment at the mark's own moment is. A missing payment, size or price is never taken as zero. **It is an observed value. It is not an order filled after seeing that close.** This text says "observed profit" throughout.
- **End** is the trade's saved result. It is the same under both clocks and is never replaced by a mark. **Best** and **Low** are the highest and lowest value over the marks of a clock.
- **1R is each trade's own risk** in USDT, taken from the list's stored `risk` field. In the hand lists it runs from about 2.51 to 5.00; in the six-coin all-hours lists from about 0.93 to 35.59. A fixed 5 would sort trades wrongly. For "price alone", 1R is the distance from entry price to stop price.
- Shares that decide anything are in USDT inside one account. Per-trade figures across views are in R.

## 3. The path kinds

Each trade gets exactly one kind under each clock. The table is read from the top; the first row that fits is taken. Losers, winners and flat trades get the same sorting.

| Kind | Fits when |
|---|---|
| P0 Not enough rows inside the trade | a 15-minute candle between entry and exit is missing |
| P1 No mark before the exit | the clock has no mark between entry and exit |
| P2 At most 24 hours, Best below +1R | Best is below +1R†, and the trade ended 24† hours or less after its entry |
| P3 Over 24 hours, marks inside ±1R | Best is below +1R†, and Low is above −1R† |
| P4 Over 24 hours, Best below +1R, Low at −1R or lower | the rest with Best below +1R† |
| P5 Best at least +1R, End at half of Best or less | |
| P6 Best at least +1R, End above half of Best | |

- **The names say only what was observed.** A P4 trade may have stood at +3 USDT for a while. A P2 trade is not proof of a bad entry.
- **Beside the kinds, as a plain count with lost and won money:** trades whose Best was above zero at all.
- **P1** also holds a trade that ended at its first possible close. One saved trade has the same recorded time for entry and stop (LTC, 3 January 2024, 12:15 UTC).

**Checked by hand on made-up trades** (not real):

| Made-up trade | R | Best | Low | End | Lasted | Kind |
|---|---:|---:|---:|---:|---:|---|
| One candle inside the trade missing | 5.00 | | | | | P0 |
| Stopped inside its entry candle | 5.00 | none | none | −5.20 | 0 | P1 |
| Entered 17:15 UTC, stop candle 02:15 (his-hours clock) | 5.00 | none | none | −5.20 | 9 h | P1 |
| The same trade, every-hour clock | 5.00 | +1.00 | −4.00 | −5.20 | 9 h | P2 |
| Nearly +1R, ended at exactly 24 h | 5.00 | +4.99 | −2.00 | −5.20 | 24 h | P2 |
| Drifted | 5.00 | +3.00 | −4.00 | −2.10 | 60 h | P3 |
| Drifted, small win | 5.00 | +4.00 | −1.00 | +2.00 | 240 h | P3 |
| Low exactly −1R | 5.00 | +3.00 | −5.00 | −5.20 | 60 h | P4 |
| Smaller risk: Best exactly +1R, then stopped | 2.50 | +2.50 | −1.00 | −2.60 | 90 h | P5 |
| End exactly half of Best | 5.00 | +50.00 | −2.00 | +25.00 | 240 h | P5 |
| Winner that held | 5.00 | +50.00 | −2.00 | +40.00 | 240 h | P6 |
| The same path with risk 2.50 and Best +2.40 | 2.50 | +2.40 | −1.00 | +1.00 | 100 h | P3 |

**The three money bases,** each over all trades of one account and entry list, unresolved ones included:

- **L** is the lost money: the sum of the losing Ends, taken as positive amounts.
- **W** is the won money: the sum of the winning Ends.
- **S** is the lost money of the stopped losers alone.

Trades with an End of exactly zero are counted apart. The net is W less L.

**Missing rows are never read as "no".** P0 is a kind for the report. Each measure is judged by its own rows: a gap that a measure does not need leaves that measure valid, and a missing row after the exit never spoils the path before it. For every share that decides something, two figures are given. The lower one holds only money that fits for certain. The upper one adds all money that could still fit. A line that asks "at least" or "more than" is met only if the lower figure meets it. A line that asks "less than" is met only if the upper figure meets it. If a line is neither met for certain nor failed for certain, it is "unresolved". A base of zero is "not enough information".

## 4. What else is measured for every trade

- **Best and worst price while open** (price alone, in R), with the time of each. Movement before the entry or after the exit is left out. If the stop was hit inside a candle, a better price in that candle may have come after the stop: such a measure is given as a range or "unknown".
- **Value after 4, 24 and 48 hours,** taken at the mark exactly that long after the entry, with its state: still open, already closed, outside his hours, or row missing. A later close never stands in. The trade counts as open at that point only if its saved exit time is strictly later.
- **A dip, in order of time.** At each mark the value is set against the highest earlier mark. Once that peak is +1R† or more, the first later mark at half† of the peak or less is the dip. Recorded with its time and value, and whether the trade later rose above that peak, also if only at its end.
- **Near the stop** (winners, price alone): the worst price went 0.75R† or more against the trade.
- **Rebound after a stop** (price alone): in the 96† candles of 15 minutes that follow the stop candle, the stop candle itself left out, a buy's high reached the entry price plus 1R†, or a sell's low the entry price less 1R†. That is 24 hours after the stop candle. A touch is "yes". No touch is "no" only if all 96 candles are there. Otherwise "unknown". Never a row of 2025: a stop late on 31 December 2024 has an unfinished window. The rebound does not depend on the clock. A rebound after a further deep fall does not show that a wider stop would have held.
- **The 24-hour snapshot.** A trade is in it if its saved exit time is strictly later than its entry plus 24 hours, it has at least one mark of the clock up to and including the mark at exactly 24 hours, and every such mark lies strictly between −1R† and +1R†. A mark at exactly +1R or −1R puts the trade out. One known mark outside decides, even if another is missing; otherwise a missing needed row makes it "unknown". A gap after the 24 hours changes nothing. Shown for the snapshot: how many ended as winners and as losers, their won and lost money, and how many of the ten largest winners are among them.

**The ten largest winners** of an account and view are chosen once, by End, ties by the trade's row number, and keep their marks in every table.

## 5. The fixed tables

- For each account, entry list and clock: trades, lost money and won money in each path kind, by side, by way of ending and, for the book, by member. Lost money is the sum of the losing Ends, won money the sum of the winning Ends. Every table adds up to its account.
- **The same trades under both clocks, side by side:** how many change their kind, and how many reach zero or +1R only outside his hours. This shows what was visible while he was away, on the same trades. It is not money he could have had.
- **Hours, as description only,** for the all-hours lists, by the close of the signal candle:

| Signal candle closes (UTC) | Colombo | His hours? | Block of the day |
|---|---|---|---|
| 00:00 | 05:30 | outside | first |
| 04:00 | 09:30 | inside | first |
| 08:00 | 13:30 | inside | second |
| 12:00 | 17:30 | inside | second |
| 16:00 | 21:30 | inside | third |
| 20:00 | 01:30 the next day | outside | third |

Three splits and no other: the six closes, inside against outside, the three blocks. Trades and path kinds in R. **No hour is ranked, and no hour can become a hint from this study.** The inside and outside totals of the six coins are already known (T1 +746.28 on 742 trades and −9.82 on 365; the book +269.84 on 1,606 and +92.36 on 663; one look at seen data).

## 6. The four lines

They are limits on research effort, chosen by me. They are not chances of success. A direction is "worth a later text" only if its line holds on **both T1 accounts in the hand view under the his-hours clock**. Everything else is shown beside it.

| Direction | The line | Always shown beside it |
|---|---|---|
| Protect an observed profit | lost money of P5 losers ÷ L is at least 25†%, **and** won money of winners with a dip ÷ W is less than 50†% | how many of the ten largest winners had a dip; winners with a dip that later passed their old peak, and those that did not |
| Wider or later stop | lost money of stopped losers with a rebound ÷ S is at least 25†% | winners near the stop, their money, the ten largest among them. This is no veto: a winner that came near the stop would also live with a wider one |
| Earlier exit from quiet trades | lost money of P3 losers ÷ L is at least 15†%, **and** won money of the snapshot's later winners ÷ W is less than 25†% | the snapshot's losers and their lost money; the ten largest winners in the snapshot |
| Look at the entry | lost money of P2 and P4 losers together ÷ L is more than 50†% | nothing follows by itself: it is a reason to write a separate text on facts before the entry |

- **Exactly 25% meets "at least 25%". Exactly 50% fails both "less than 50%" and "more than 50%".** A winner with a dip counts with its whole End: that is money that went along such a path, not money that would have been lost.
- **A direction advances only if every condition of its line is met for certain in both deciding accounts.** One condition failed for certain blocks it. If none is failed but one is unresolved, the direction does not advance, and the report names it as unresolved, not as failed.
- **The ten largest winners are shown only.** The second issue's rule "fewer than five of the ten" is gone on purpose: the share of won money took its place, because one very large winner can weigh more than several small ones.
- **What a line that holds means:** a later text may be written. Only a separately approved replay of the whole account, with changed size, funding and replacement trades, can say whether acting on it gains anything.
- **If no line holds:** "No proposed direction met both accounts' exploratory requirements on the available observations. No change is advanced by this study. This does not establish that the losses were unavoidable or necessary for the wins."

## 7. What is not in this plan, and where it went

- **Facts known before the entry** (the second issue's stage 2), **the calendar of US news days** and other outside facts: each to its own later text.
- **Any route to a forward test.** This study reserves no forward place and names no number of trials. Whether and how a hint may be tested on new days is a separate decision under the statistics rules.
- **The table with 2025-2026 figures** of the second issue. Those figures stand in the posted judgement (issuecomment-8220042873) and rank nothing here.
- No change to T1 or any approved text, no model, no new strategy, no live trading.

## 8. What needs the owner's yes, each on its own

1. This plan as rules.
2. The build of the measuring program, tried on synthetic data only. Its tests cover every border named here: both sides of a rebound at the first and the 96th candle, the candle after it, the end of 2024, a payment at a border, entry and stop at the same time, a gap after a full snapshot, and two remade lists that agree in the total and differ by coin.
3. Its one run on his computer, old years only, **which names the remaking of the missing all-hours lists and fields**.

### The one question

**Approve `trade-anatomy-v1`, fourth issue, as rules only: the lists of section 1, the measures and path kinds of sections 2 to 4, the tables of section 5 and the four lines of section 6?** It approves no build, no run and no change to any strategy.


---
_Generated by [Claude Code](https://claude.ai/code)_

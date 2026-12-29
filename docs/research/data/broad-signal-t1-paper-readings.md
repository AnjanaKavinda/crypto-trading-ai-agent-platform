<!-- claude-question:t1-10-against-30-paper-v1-readings-1 -->
**PROPOSED, NOT APPROVED**

# Readings note 1 for `t1-10-against-30-paper-v1`, third issue: points fixed before the freeze

Statistics lead, 29 December 2026. **Third issue.** Posted as a proposal under the owner's standing rule that plans are written on GitHub and reviewed by the outside reviewer. Posting is not approval. It replaces the first issue (body sha256 `4d33559429f0426d1738b50b489fa89cb73171012a4ce140f0df5fec24f8d95f`) and the second (body sha256 `9a932a97f12b8ee90136cbf1c59d715f1ac5b34f567720cd79d7720c89b766ae`), which stood in this same comment and were never approved.

It belongs to the approved plan issuecomment-8182842079 (third issue, body sha256 `8542fc3f9011727a98a84bfb20c14a69a265c637843c38da1576d784dd345847`, approval issuecomment-8189463505). **It changes no line, no number, no word and no date of that plan, and the approved comment is not edited.** The seven lines, the 24 steps, the four words, the 24 months and the trading rules stay as they are. Nothing is built, frozen or started by this note.

**Changed in the third issue, after the outside reviewer's second review:** an answer that comes after a checking day no longer proves anything for that day (A2, A4, reading 3; the second issue allowed it, and the plan's words "still absent on the checking day" do not); a checking day is closed only when its UTC day has ended; the case that no answer ever comes; which days need an answer at all (A3); the report names a checking day 30 days ahead (A4); the example (A6); the end of a coin (reading 6); five more synthetic checks (part C). **Changed in the second issue:** one fixed order of steps when a filled gap moves a safety stop (part A); the closing after a safety stop never uses a price at or after E (reading 4); missing indicators after the start are `NOT_JUDGED`, not a refused start (reading 7); exact wording in readings 1, 2, 5, 6, 8, 9 and 10; part C.

Terms: S is the start, E the end (E itself is outside). A "stop day" is a UTC day at whose end an account is at or below 75% of its highest day end. All examples are made up.

## A. The check of a deciding day

**A1. What is kept.** Every stored row keeps the time at which it was first received. Every question to the exchange about a missing row is logged with its time and its answer. Only a successful answer that covers the asked stretch counts: "the row is there" or "the row is not there". A timeout, a part answer, a refused request or no answer at all shows nothing. A request that fails for a coin counts as not asked for that coin, for every stretch of it in that run.

**A2. "The rows as of a date T"** are the first valid, complete rows received by the end of the UTC date T. A date T is closed only after its UTC day has ended. A row received later is never used for T. **A missing row is a verified gap for T only if a successful answer received on the UTC date T itself says it is not there.** A valid row received later on the same date T wins over an earlier "not there" of that date. An answer of any other date, earlier or later, verifies nothing for T: whether it gives the row or says it is absent.

**A3. The one question for each date T,** asked in the order of the dates, each date once, after T has ended: *with the rows as of T, replayed from S (warm-up included), every missing row handled by the plan's rules for a gap, on which day is the first stop, looking only at the days up to T minus 30?*

| Answer | What follows |
|---|---|
| No stop up to T minus 30 | **Nothing is due on T.** No answer of the exchange is needed, and it does not matter whether the computer ran on T. The record goes on |
| The first stop is exactly on T minus 30 | **T is a checking day.** If no row needed from S to T minus 30 is missing, the stored rows are enough. If rows are missing, each needs its "not there" answer of the date T (A2). With that, T minus 30 is the deciding day, for good: the plan's data test (section 6) is made on the days from S to it, and the word is given as the plan says. **If one such answer is missing, the word is `NOT_JUDGED`, for good.** The program does not wait for a later answer |
| The first stop is on an earlier day | That day's own date has passed without a stop being shown on it. It cannot be confirmed under its own deadline: **`NOT_JUDGED`**, for good |

At the end the same is done for T = the last day before E plus 30. If there is no stop at all, the last day before E is the deciding day and T is its checking day, with the same need for answers.

- **So an answer of the date itself is needed on these dates only:** the checking day of a shown stop, and the last date. Never on another day.
- **A gap that was verified on an earlier date does not stay verified for the word.** The plan asks that it is "still absent on the checking day". On a checking day every gap from S to the deciding day is asked again. That is one run.
- **A word once given is never opened again.**

**A4. The computer and the checking day.**
- **The report names every checking day 30 days ahead:** from the first day a stop is shown, and from the start for the last date. It says: "On this UTC date the computer must run, if any exchange gap lies between S and the stop day."
- **A late run** works through the missed dates in their order, each with the rows as of that date and the answers of that date. So it gives the same as a run that was never interrupted, and it gets no more time.
- **The computer was off on a date where nothing was due:** nothing is lost.
- **The computer was off on a checking day and no needed row was missing:** the stored rows are enough. The late run confirms the deciding day.
- **The computer was off on a checking day, or every request failed, and a needed row was missing:** no answer of that date exists. The word is `NOT_JUDGED`, whether the row is absent or present later.

**A5. What happens to a stop that was shown before its check.** Until its check, a stop is provisional, and so is the closing of its trades. Every run replays both accounts from S out of the stored rows, so:
- **the stop falls away or moves later** (a filled gap changes the values): the provisional closing is dropped, both accounts go on as if it had never been shown, with no trade and no cost counted twice;
- **the stop moves earlier:** the earlier day is tested by A3 under its own date. If its own date has passed, the word is `NOT_JUDGED`;
- **it goes round in a circle** (with the candle the stop is on one day, without it on another): this cannot happen in the program, because every date is asked once, in order, with its own data. Nobody chooses the replay that suits better.

**A6. The example.** A stop is shown on 10 January 2027; its checking day is 9 February, and the report says so from 11 January. One candle of early January is missing and passed as provisional.

| What happens | Result |
|---|---|
| On 9 February a successful answer says the candle is still not there | The candle is a verified gap. With the rows as of 9 February the first stop is on 10 January. **10 January is the deciding day.** If the candle appears on 20 February, nothing changes |
| The candle arrives on 9 February, and with it the first stop is on 5 January | 5 January had its own date on 4 February. With the rows as of 4 February (no candle) no stop was shown on 5 January. With the rows as of 9 February it is before 10 January. **`NOT_JUDGED`** |
| The candle arrives on 9 February, and with it there is no stop on or before 10 January | Nothing is decided. Both accounts go on. The closing shown since 10 January is dropped |
| The computer is off from 8 to 12 February. The candle was missing at the end of 9 February | No answer of 9 February exists. **`NOT_JUDGED`**, whether the answer of 12 February says "not there" or the candle arrives on 14 February |
| The computer runs on 9 February, and every request fails | The same: **`NOT_JUDGED`**. A failed request is no answer |
| On 9 February an early answer says "not there", and at 23:59 UTC the candle arrives | The candle is used. If it arrives at 00:00 UTC on 10 February, it is not used, and the "not there" of 9 February stands |
| The computer is off from 8 to 12 February, and no row up to 10 January was missing | The stored rows are enough. The run of 12 February confirms 10 January with the rows as of 9 February |

## B. The ten readings

| # | Point | Fixed reading | Can it change a word? |
|---|---|---|---|
| 1 | A candle is missing at the exchange. Does the record stand still until the check? | **No. It is passed as "provisional"** after two successful answers that it is not there, at least 24 hours apart, each covering the asked stretch. The record goes on by the plan's rules for a gap and says that it is provisional. The exchange is asked again on later runs, and each answer is logged. The two answers make a gap provisional only; they never stand in for the answer of the checking day. A missing funding payment is handled by the plan's own rule for funding (section 6) and is "no payment" only as that rule says. **The word comes only from the check in part A** | Yes, by design: the data of the check decide, not the provisional ones |
| 2 | The exchange later changes a row that is already stored | **The first valid, complete row that was received stands,** with the time it was received. The program does not fetch again rows that it holds. If a different value comes to light, both are kept and listed in the reports. The choice can change a trade, but a later change by the exchange never replaces a valid stored row, and nobody chooses between the two. A damaged copy on our own disk is a fault of ours: it is restored from the backup. A row that was missing and is filled later is a filled gap, not a change | Yes, the choice of the first row can; a later revision cannot |
| 3 | Which date is the check? | The UTC date of the day plus 30 days, as the plan says, closed only when that UTC day has ended. A gap counts as verified only by an answer of that date itself (A2). A late run works with the rows and answers of that date (A4). **It never uses what arrived later, neither a row nor a "not there"** | Through part A only |
| 4 | The closing after a safety stop | The stop is told from the day-end values of both accounts. The closing is a protection, not a trade by hand: at the first 15m open after the stop day, which is 00:00 UTC, with costs and funding, booked apart from the day-end values. If that candle is missing, the first published 15m open after it, at any hour, **but only before E. No price at or after E is ever used.** If an account has nothing open, there is nothing to close. If a trade needs this closing and no price before E exists, that is the plan's "needed exit without a price": `NOT_JUDGED` | The closing price cannot change which account hit the stop first. The missing price can lead to `NOT_JUDGED` by the plan's rule |
| 5 | Is the other account followed after a stop? | **Not in the reports:** both accounts end there on the stop day. **But the fetch and the stored rows go on until the stop is confirmed by its check,** because a provisional stop can fall away (A5), and then both accounts must be able to go on without a hole | No |
| 6 | Who says that a coin was taken off the exchange for good? | **Never the program alone.** The end is entered by a command that names a comment on #516. That comment gives the exchange's own notice, the exact contract and the time it ended. The program refuses the command if a later candle of that coin exists. The last stored candle alone does not prove that it was the last one published: every gap before it must be filled or verified first, and so must the stretch from the last stored candle to the end time of the notice. A missing last candle would otherwise look like an earlier end. Until then the missing candles are an open gap. The trade is closed as the plan says, and its place in the limits is free only from the close of that confirmed last candle | Yes, through which trades exist; that is why it needs a record |
| 7 | "An account could not set up its indicators at S" | **Before S:** the program checks that EMA20, EMA50 and each ATR the hand view needs have a value for all seven coins, and no start record is made if not. **From S on, with a valid start record:** S and the counted trial stay. Missing warm-up rows are filled as the plan's section 6 says, and both accounts are replayed from S. If the indicators still cannot be set up at S under the data of the check, the word is `NOT_JUDGED`. There is no new start | Yes: `NOT_JUDGED`, as the plan says |
| 8 | "It cannot be told which account hit the stop first" | Both accounts are looked at on the same day end. With the data of the check complete, the order can always be told; both on the same day is known and follows the plan's section 5. The case that cannot be told is the one of part A, and its word is `NOT_JUDGED` | Through part A only |
| 9 | Which steps of a gap count towards the 24? | Only 15m candles. Each UTC quarter-hour counts once, over both accounts and all coins, if either account holds a trade in a coin whose candle is missing there: from the trade's entry up to, not including, its exit. A trade whose exit candle is missing is still held and counts. A missed entry is no trade and does not count. Gaps in 1h candles are listed, not counted. The count is made again after every filled gap, because a restored entry can change which later gaps count. **Exactly 24 passes, 25 does not** | No new choice: the plan's own rule, restated |
| 10 | The shown tables | Years and months as booked day by day; sides and coins as sums of trades. Every signal is shown once, whichever account took it. "Reached day 10": a trade that ended at the 10-day limit in the 10-day account, or was still open in the 30-day account 240 hours after its entry; a trade that ended exactly at 240 hours is not "still open" then. A trade that one account did not take is shown as "not taken", apart from one that ended before day 10 | No |

**What nobody may do under this note:** use a row or an answer that arrived after a checking day for that day; wait for a later answer in place of a missing one; choose between a first and a later value, or between two replays, after seeing what it does to a result; pass a gap as provisional without the two answers; enter the end of a coin without its record on #516; move the start.

## C. Checks on synthetic data, for the build and its review

1. A filled candle moves a stop earlier: once when the earlier day's own date has not yet passed (it is confirmed there), once when it has (`NOT_JUDGED`). The example of A6, all its rows.
2. A filled candle removes a provisional stop: the accounts, costs and counted steps afterwards are the same as in an unbroken replay of the final rows; nothing is counted twice.
3. A row arrives after a checking day: it cannot change that check. A failed second request against a successful answer "not there".
4. The closing after a stop outside his hours; the 00:00 candle missing; the first open exactly at E (not used); an account with nothing open; an ordinary exit without a price, apart.
5. A warm-up candle filled after S, and one that stays absent: the same S and one trial in both cases.
6. A restored entry that changes the count from 24 steps to 25; both accounts missing the same step (counted once); a trade ending exactly at 240 hours.
7. A row that the exchange changes after it was stored: the first stands, both are listed.
8. A coin's end entered with a later candle present (refused), and with an open gap before its last candle (refused until settled).
9. No answer on the checking day T, "not there" on T plus 3, the candle on T plus 5: `NOT_JUDGED`, the same from a run day by day and from one replay of the whole log.
10. "Not there" early on T and the candle at 23:59 UTC on T (the candle is used); the same with the candle at 00:00 UTC on T plus 1 (not used, the "not there" stands).
11. The exchange never gives a successful answer about a needed gap: `NOT_JUDGED` at the checking day, no waiting.
12. A late run, and the earlier stop was held by rows stored in time: confirmed in the order of the dates. Against it: the candle first received after the earlier deadline (`NOT_JUDGED`).
13. The last published candle before a coin's end is missing in our files: the place in the limits is not freed at the candle before it until the stretch to the end time is verified.
14. The computer is off on a day where nothing is due, with an old gap open: nothing changes.

## The one question

**Do you approve part A and readings 1 to 10 of this third issue for `t1-10-against-30-paper-v1`?** With yes, they are fixed before any freeze. Nothing is built, frozen or started by this yes.

---
_Generated by [Claude Code](https://claude.ai/code)_

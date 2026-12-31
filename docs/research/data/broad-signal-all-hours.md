<!-- claude-plan:all-hours-paper-record-v1 -->
**PROPOSED, NOT APPROVED.** For the owner's and Astra's review. No approval is recorded by this comment.

## Plan `all-hours-paper-record-v1`: T1, R2 and T3 on paper at all 24 hours

Statistics lead, 31 December 2026, **third issue.** It replaces the second issue (body sha256 `641340d668961727ec5e46aa9a2bb74fe7bcd4d1fa42174fa8f82da6e73e85ee`) and the first (`5bdf3a17d6730a851e4dfeacd5cf83708ef83a2be7a84d70279cb6407337d774`). Neither was approved. Written after the owner's words of 31 December, 10:27 Colombo: "I need to follow all the paper and research trading 24 hr, not my day window, and all the signals should be notified through Telegram with enough info and evidence." A plan only: no build, no download, no start. **No market data was opened for it.** Every number I chose is marked †. Not financial advice.

**Changed in the third issue, after the outside reviewer's second look ("approve with changes", wording only). No account, rule of trading or number changed.**
- The hidden-results rule wins over every message, screen and report rule, also for a later signal's price and evidence; a protected result is shown only by the running record's own rule; totals without protected trades are called partial (section 5).
- A flag when the open positions are worth more than the account's present value (section 4).
- An unresolved exit at E leaves the comparison incomplete (section 4).
- Message names carry their stage; four separate times; a late signal stays late (section 5).
- "Displaced by a night trade" only where the record proves it (section 2).

**Changed in the second issue, after the outside reviewer's review of the first** ("approve with changes"):
- **Four accounts, not six.** The two day-hours accounts of T1 alone are gone. The judged comparison already answers the day-hours question, and its daily line shows no money figures; a near copy here would have shown them.
- "All hours" now names every place where the hours rule acts, T1's opposite-cross exit among them, and the edge at 22:30 Colombo is stated (section 2). Both points were checked in the code on dev.
- The comparison has five rows; the "five largest differences" are defined exactly; a common last entry; the 75% mark and the limits per account (sections 2, 4 and 6).
- The message is split into "new, figures about" and "entered or not taken"; hidden results are protected on the screen and in reports too (section 5).
- The wall of section 6 is wider and one sentence of the first issue is corrected: the judged comparison does hold its money figures back day by day.
- Monthly descriptions of what the night adds (section 2).
- **Nothing of the first issue was dropped except the two accounts.**

### In short

- **A second paper record beside the running one, with the same three strategies and the same rules, but with signals taken at every hour.** T1 on 4h, R2 on 1h, T3 on 4h, on the seven design coins.
- **The running record `hand-paper-record-v1` stays exactly as it is.** Its rules were fixed before its start. It keeps his day hours and its one judgement after 24 months.
- **Four accounts that start empty on the same day:**

| Account | Holds | Hours | For |
|---|---|---|---|
| A | T1, R2, T3 as one group | All hours | What the night adds |
| B | T1, R2, T3 as one group | His hours | The fair partner of A |
| C | T1 alone, 10-day limit | All hours | T1 as it is |
| D | T1 alone, 30-day limit | All hours | The longer hold |

- The judged comparison `t1-10-against-30-paper-v1` runs on in day hours, as the owner decided on 31 December, and is not touched.
- **A record without a verdict:** no pass word, no counted trial, no forward place. It can never be called a test later. **Its open results may never be used to change, end or judge a running record** (section 6).
- **Every signal goes to his phone soon after its candle closes,** also at 01:30 and 05:30 Colombo.
- **What old prices say, so that nobody expects too much:** on the six check coins in 2020 to 2024, T1's signals outside his hours added nothing (365 trades, −9.82 USDT) while those inside made +746.28 USDT on 742 trades. That count used an older, equal sizing and is a look, not a test. It does not show that the night is worse.

### 1. Which records already follow 24 hours

| Record | Hours | State |
|---|---|---|
| `hand-paper-record-v1` (T1, R2, T3, seven coins) | **His hours only** are judged. An all-hours line is shown beside it, but with another sizing, for information | Running. Frozen, not changed |
| `t1-10-against-30-paper-v1` (T1 with 10 and 30 days) | **His hours only** | Frozen, start record posted. **Runs in day hours, as the owner decided on 31 December 2026, 10:39 Colombo** (section 6) |
| `vt-ema-paper-record-v1` (BTC, ETH, daily rule) | All hours by its nature: it acts on the daily close | Running |
| `second-paper-list-v1` (U1, B3, C1 on 20 coins) | **Both**, side by side | Rules approved, not built |
| `order-flow-paper-v1` (OF1, OF2, OF3) | **Both**, side by side | Rules approved, program in review |
| **This plan** | **Both**, side by side | Proposed |

So with this plan every strategy on paper has an all-hours view. The 10 against 30 comparison stays judged in day hours only; its all-hours view is open and without a verdict (section 6).

### 2. What is followed

- **Members, unchanged from the running record:** T1 on 4h with its own exit, stop and time limit; R2 on 1h, held 24 hours; T3 on 4h, held 48 hours. Seven coins: BTC, ETH, BNB, SOL, XRP, DOGE, ADA. The rules, the holds and the costs are those in the running record's freeze record, taken over and not chosen again.
- **Money rules, the same in all four accounts, as in the running record:** 1,000 USDT; a planned loss of 5 USDT a trade; at most 20 USDT of such risk open on a side; at most 1,000 USDT of entry value open; the exchange's minimums; costs at 1.5 times; funding as paid. **The limits are counted on the starting 1,000 USDT, not on the present value; nothing is compounded.** A signal that does not fit is left out, never made smaller.
- **Each account has its own limits and its own history.** A and B hold the three members as one group with one set of limits, as the running record does. C and D each hold T1 alone.

**"His hours" (account B) is the running record's rule, exactly.** By its program a signal is taken only if the candle's close lies in 08:30 to 22:30 Colombo, both ends included, **and** the planned entry 15 minutes later lies in it too. Exits that fall outside wait for the next 15-minute open inside his hours. Stops work at every hour.

| R2 signal closes (Colombo) | Planned entry | Account B | Account A |
|---|---|---|---|
| 07:30 | 07:45 | no | yes |
| 08:30 | 08:45 | yes | yes |
| 21:30 | 21:45 | yes | yes |
| 22:30 | 22:45 | no, the entry is outside | yes |
| 23:30 | 23:45 | no | yes |

(If everything else allows the trade.) For T1 and T3 the closes at 01:30 and 05:30 Colombo are outside, the other four inside.

**"All hours" (accounts A, C and D) drops the hours rule everywhere it acts:**
- at the signal and at the planned entry;
- at the check whether a place is free and when a place becomes free;
- at the timed exit;
- **at T1's own exit: after an opposite cross the trade ends at the first valid 15-minute open at or after the cross's candle close plus 15 minutes, at any hour;**
- at the fallback after a missing price: the next valid 15-minute open, at any hour.
- Stops work at every hour, as before. Everything else is the same: size, costs, rounding, limits and the order of signals.
- This is the definition of the approved `second-paper-list-v1` (issuecomment-8220125476, section 3), with T1's own exit named, which that list did not need.
- **Account B must come out the same whether the other accounts run or not.** A made-up test must show it.

**A "day signal"** is one that passes both hours checks of account B. Every other signal is a "night signal".

**The monthly comparison of A and B.** Every signal has one fixed name: member, coin, side and the UTC close of its candle. It falls into exactly one row:

| Row | Account B (his hours) | Account A (all hours) |
|---|---|---|
| 1. Day signal, taken by both | taken | taken |
| 2. Day signal, taken only by B | taken | left out, with the reason |
| 3. Day signal, taken only by A | left out, with the reason | taken |
| 4. Night signal, taken by A | never | taken |
| 5. Taken by neither, day and night apart | reason | reason |

- A signal is counted in the month of its candle's close. A closed trade's result is booked in the month of its exit and keeps its row. Each account must add up before the two are compared. No sums across the two accounts. Each member's part is shown apart.
- **The difference between A and B is not the profit of the night trades.** A night trade can hold a place that keeps out a better day trade; row 2 shows those.

**Monthly descriptions, fixed now, no pass line:**
- night trades taken (row 4) and their net result;
- day trades that B took and A did not (row 2), with A's reason, and their result in B. **Such a trade is called "displaced by a night trade" only where A's recorded reason and A's open positions at that moment show that a trade from a night signal held the place or the limit.** Otherwise it stays "a day trade taken only by B": an earlier day trade, another exit time or another limit can be the cause;
- the largest fall of A and of B, and the difference;
- fees, slippage and funding of A and of B, and the difference;
- signals published before their planned entry;
- signals he himself saw before the planned entry: **only where he saved a note for that same signal in the running record; otherwise "not known".** This record takes no notes of its own.

### 3. A record without a verdict

- No pass line, no word, no counted trial of its own, no forward place. (This record adds nothing to the count of tried ideas.)
- **Why not a test:** the three strategies are already being judged in the running record. A second version of the same strategies, added after the owner's wish and judged on the same days, would be a second try at the same question.
- **If the owner wants a judged test of "all hours"** it needs its own text with pass lines fixed before the start, on days not yet seen, and it is a counted trial. I do not recommend it now.
- Results are seen as they come, within the limits of section 5. So this is an open record, like the others.

### 4. Dates, data and the accounts' own safety rules

- **Start S†:** the first UTC midnight strictly after the owner's yes to the start, written into a start record that is never changed. **End E†:** 24† calendar months later. All four accounts start empty at S.
- **Last entry, fixed at the entry and never by how a trade ends:** in A and B a signal is taken only if its planned entry plus its member's time limit (T1 240 hours, R2 24 hours, T3 48 hours) lies strictly before E†. **In C and D the same line holds for both: planned entry plus 720 hours strictly before E,** as in the approved comparison (issuecomment-8182842079), so that the 10-day account gets no extra signals near the end.
- So every trade can end by its own rules before E. If one is still open at E because a price is missing, it is shown apart as "unresolved"; no price at or after E is used to mend or to value it and it is never counted as zero. The same holds for an exit that is late and still open at E. **Every comparison such a trade touches stays incomplete and is labelled so.**
- **New days only.** No old price is read for a result. The 150 days before S are read for the indicators only, as in the running record; they lie in closed years, a named exception as there.
- **The 75% mark, as in the approved open record `second-paper-list-v1` (section 6), not chosen again:** it is a warning and no failed test. An account whose daily value, open trades included, stands at or below 75% of its highest earlier daily value is marked with the date and goes on. The first highest value is the starting 1,000. An account whose value at a UTC day's end is at or below zero takes no new trade from then on, for good; its open trades are followed to their end. (In the two judged records the 75% line ends the test. Here nothing is judged, so nothing ends.)
- **A flag for "more than his own money".** The limit of 1,000 USDT of open entry value is fixed on the starting amount, for the sake of comparing like with like. After losses it can be more than the account is worth: at a value of 750 USDT it is 133%, at 500 USDT 200%. **Whenever the open entry value is above the account's present value, the account and the trades open then are flagged "above the owner's own money".** Shown: the number of such trades and the highest ratio of open value to account value. Results with this flag are never presented as reachable without borrowed money. No extra account and no other sizing is added for it.
- **Each account for itself.** A mark or a stop in one account changes nothing in another. From the day one account of a pair takes no new trades, the comparison of that pair is shown in two parts: the days both ran, and the days after.
- **If the owner ends the record early,** the moment is written down, everything taken before it stays, and trades still open are shown as open. Nothing is taken out afterwards.
- Missing data, a coin that ends, and the daily fetch follow the running record's fault rules.
- A rule changed after the start begins a new record.

### 5. The messages to his phone, and what stays hidden

**Two short messages for every signal of the record, and one at the end of a trade.** T1 and T3 close every 4 hours (01:30, 05:30, 09:30, 13:30, 17:30, 21:30 Colombo), R2 every hour.

| | 1. NEW, soon after the candle closes | 2. ENTERED or NOT TAKEN, after the planned entry |
|---|---|---|
| Header | "Paper signal, not proven. No order is sent." | the same |
| Strategy, coin, side, candle | fixed | fixed |
| Evidence: the figures the rule looked at (for T1 both averages and the cross) | fixed | fixed |
| Entry price | **about** | the paper entry price |
| Stop | about, where it depends on the entry | final |
| Size | about | final |
| Which accounts take it | **pending** | taken or left out, per account, with the reason |
| Time limit | planned | fixed |

- **Why a second message and not a changed first one:** a changed message makes no sound on the phone. The practice signals work the same way today. (The reviewer proposed to update one message; this is the one point taken differently.)
- **3. ENDED:** how the trade ended and its result after costs, per account, as soon as the rule on hidden results below allows it.
- **What is known, in each NEW message:** the strategy's result on old years in the hand view with its number of trades, and "nothing passed". **No running sum of this record or of the running record stands in a NEW message.** It would colour his answer "would I take it".
- **One name per signal:** member, coin, side and the candle's UTC close. **One name per message: the signal's name plus its stage (NEW, ENTERED or NOT TAKEN, ENDED), and for ENDED also the account and the exit,** because C and D can end the same signal's trade at different times. A restart never sends the same message name twice.
- **Kept for every signal:** the candle's close; when its data were complete with us; when the program made and saved it; when each message was handed to the phone service and when that service accepted it, or that it failed; the planned entry.
- **Four separate answers, never mixed:** calculated before the planned entry; published by the program before it; accepted by the phone service before it; seen by him before it (only from his own saved note, otherwise "not known"). **"In time" means saved strictly before the planned entry;** saved later is "late"; missing proof is "unknown"; a signal worked out afterwards is "rebuilt". These marks are never changed later, as in `second-paper-list-v1`.
- **A late or rebuilt signal is never sent as new. Its later messages (ENTERED, NOT TAKEN, ENDED) begin with "late" or "rebuilt",** so that it never looks like a chance he had in time.
- **"Sent" says that the program sent it. It never says that he received it, saw it or acted.**
- **A failed message must not touch any record.** The records are calculated without the message job; it only reads them.

**Hidden results of the running record. This rule wins over every other rule of this text about messages, screens, lists and reports.**
- **The running record's own rule, as it is today:** while one of its trades is open and his note for it is not saved, its last price and its result are hidden, and a later signal in that coin shows only "after your note" (the approved screen, issuecomment-8149765277; the notes approval, issuecomment-8149991224; the record's description on dev). Once that trade has ended, a note is refused and the running record shows the result.
- **A protected result becomes visible here only when the running record's own rule shows it there.** This record never releases it by itself, and if that rule is changed later, this record follows it.
- **While a trade is protected, nothing of this record may show how it is doing:** no later price of that coin, no result so far, no exit and no result of a trade in that coin in any of the four accounts, and no account value, sum, fall or difference between accounts from which it can be worked out.
- **A later signal in the same coin:** its price, every figure derived from a price (entry, stop, size, distance) and every piece of evidence that would show where the price stands are held back until allowed. The message says the strategy, the coin, the side and "figures after your note".
- **This is needed in particular for accounts A and B,** which will often hold the very same trade as the running record, and for C and D with T1.
- **Totals without protected trades are labelled "partial result"** and say how many trades are held back. A largest fall or an account difference is not shown at all while it would reveal one.
- If the notes cannot be read, every open trade of the running record counts as protected, as in its own program.
- A message to the phone for the other records (second list, order flow, practice signals) is a platform change by itself and is not approved by this text.

**What the build needs from Lane E (not part of the rules):**
1. Where the alert job runs so that it works at 01:30 and 05:30 Colombo: on the laptop (which must then stay on at night) or on the server. The reviewer advises the server; that is the owner's decision at the build.
2. How soon after a close the signal can be published, for the 1h and the 4h candles. The running record's daily run alone cannot give hourly alerts.
3. Whether the existing phone sender can carry these messages, and how the time of sending is saved.
4. How a restart avoids sending an old signal as new.
5. Whether the running record's daily data fetch can serve an hourly job without disturbing it.

### 6. T1 with 10 and 30 days at all hours, and the wall

**Where `t1-10-against-30-paper-v1` stands.** Its freeze record (issuecomment-8231968671) and its start record (issuecomment-8244768434, start 1 January 2027, 00:00 UTC) are posted. The owner first wrote "stop the start" because it runs in day hours only, and then decided, 31 December 2026, 10:39 Colombo: "1 let it run in day hours". So it runs as frozen, in his hours, with its one judgement after 24 months. It is one counted trial. This text changes nothing in it.

**No second judged version beside it.** A judged all-hours comparison of 10 against 30 days on the same days would be a second try at the same question. So the all-hours view comes as two open accounts, C and D, without a verdict.

| Account | Rule | Hours |
|---|---|---|
| C: T1 with 10 days | T1 as it is: own exit, stop, time limit 240 hours | All hours |
| D: T1 with 30 days | The same, time limit 720 hours, as in the running comparison | All hours |

- **No day-hours copy.** The day-hours pair is the judged comparison itself, read from its own report when that comes.
- **Shown, fixed now, an arithmetic check of how few trades carry a lead, nothing more:**
  - Signals are matched by coin, side and the candle's close. For each: D's net result less C's net result.
  - A zero stands in only where one account rightly left the signal out. **A trade that is unresolved is never set to zero;** the figure is then marked provisional.
  - Shown: the whole difference; the five largest **positive** differences, one by one; the difference without them. If fewer than five are positive, only those are taken out.
  - The accounts are not calculated again without those trades.
  - Also shown: the parts from signals both took, only D took, and only C took, adding up to the whole.
- **What is not known:** the gain of 30 days was found in his hours on old prices (+2,578.08 against +1,182.74 USDT, seven coins, a figure picked after it was seen). At all hours it has never been counted.

**The wall. This is a rule of this text.**
- **No result, ranking, signal, account difference or observation from this record may alter the members, the execution, the length, the safety rules or the judgement of `hand-paper-record-v1` or of `t1-10-against-30-paper-v1`.** Not as a reason to end one early, and not as a reason to doubt or support its word afterwards. An open record never becomes supporting evidence for a judged test that failed.
- Each of the two is judged only from its own accounts, by its own lines, after its own 24 months.
- **Every look at this record's results is entered in the data-exposure log.**
- No rule, filter or limit may be drawn from this record without a new approved text. A later judged test of anything seen here needs days not yet seen and its own approval, and is a counted trial.
- **Named openly, and corrected from the first issue:** the judged comparison's daily line shows no money figures. Accounts C and D take many of the same signals as that comparison, at other hours too. So the owner will still see roughly how T1 with 10 and with 30 days is doing. **The two are not independent and the judged comparison is not blind.** The wall guards the decision; it cannot guard against what a person feels after seeing figures.

### 7. Keep apart from `second-paper-list-v1`

- That text is approved and final; it holds other strategies and other coin groups. Joining would mean changing an approved text.
- The two share one definition of "all hours" and can share program parts. They stay two records with two starts.

### 8. What needs the owner's yes, each on its own

1. These rules, as rules only.
2. The build, on made-up data only.
3. The phone messages for this record.
4. The freeze and the start.

### What the owner is asked

One question, after the outside reviewer's look: **approve `all-hours-paper-record-v1`, third issue, as rules only?** That yes would cover: a record without a verdict; the four accounts; the wall of section 6; the hidden-results rule of section 5; the 150 days before the start for the indicators. It would not cover the build, the phone messages, the freeze or the start.

Where the night alerts run (the computer on at night, or the server) is decided at the build, after Lane E's answer.


---
_Generated by [Claude Code](https://claude.ai/code)_

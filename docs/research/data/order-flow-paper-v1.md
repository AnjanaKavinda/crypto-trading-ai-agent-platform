<!-- claude-question:order-flow-paper-v1 -->
**PROPOSED, NOT APPROVED**

## Plan `order-flow-paper-v1`: three order-flow strategies on paper, live market, new days only

Statistics lead, 30 December 2026. **Third issue, a proposal.** It replaces the second issue (this comment's earlier body, sha256 `5c43ccde77d952f615987fb3d4c4b245487eed5beaff585968a54b533bc73985`) and the first (`638c3d4b00966a243e20918ba5e8124e16ff712430ec3e491248dc76726230c5`). A plan only: no build, no download, no start. **No market data was opened for it.** Every number I chose is marked †. Not financial advice.

**Changed in the third issue,** after the outside reviewer's last look at the second ("approve with changes", seven points, all taken). No signal rule is changed. Changed: a wide-stop trade whose estimated costs at the entry are over 10% is not taken, so "within the cap" is true; a trade with a lost stretch is repaired from the exchange's public trade history or its account ends; the exit's cost is booked from the book at the exit; a "same trade" is one row but each account decides for itself; "alerted in time" is now "published within 30 seconds"; the two exit rules are named; seven small points are fixed.

**Changed in the second issue.** Three sources: the outside reviewer's review of the first issue ("approve with changes"), his own separate plan for a refill candidate, and the owner's two decisions of 30 December, 23:15 Colombo ("No need for a speed test. Think I can do it. And the signal should be placed in the practice trade, live and tracked live."). The three strategies, their places, stops, target and time limit are unchanged. Changed: the exact clock; "heavy" is measured before the pattern starts; OF2's waiting time (15 minutes, the 5 could never happen) and its cases; the size uses only what is known at the entry; two answers are kept apart (what the market showed, what was alerted in time); no speed test; the cost cap is named; fewer accounts; a rehearsal of 14 days; the wrong sentence about the 11 earlier rules is corrected.

**Edited within the second issue on 30 December, 23:25 Colombo** (bodies before: sha256 `2b8880c2ac0bd66d4ff434a4d7ef115a490ad54b6b22c76f2dcd9f39a20f87f2`, then `b5953b29ae5b99f75a95175a7a076439713aebadf424f6dfee1864f5c2528a40`). The owner answered the cost question with "Can we do both? And see the results?". So every signal is now followed with two stops side by side, a close one and a wide one (sections 3, 4 and 6). The strategies are named OF1, OF2 and OF3, because S1 to S3 already mean practice setups on his screen. Nothing else is changed.

## In short

- **Three strategies, each fixed exactly, followed on paper from a start day on,** on BTC and ETH, both sides, all 24 hours beside his hours.
- **How complete it is:** aggressive buying and selling and selling that stalls come from the trades (OF1, OF2). The depth of the book chooses signals only in OF3; in all three it prices the entry. Refills, hidden orders and the place in the queue are not in. Heavy selling that does not move the price fits "absorption", but it cannot show a hidden buyer.
- **Each strategy has a twin without order flow:** every signal of the price pattern is recorded, and a flag says whether the order-flow condition held.
- **A record without a verdict.** No pass word, no counted trial (71 stay 71), no forward place. It can never be called a test later.
- **The refill stays the one formal order-book candidate** and waits for the January pilot. This record does not touch it.
- **The signals stand in the Practice signals panel as their own list, "Research paper signal, unvalidated",** and are followed live. Live figures are "about"; the next morning's check makes them final.
- **Every signal is followed twice: with a close stop (at least 0.8% away) and with a wide stop (at least 1.6% away).** The wide stop keeps the platform's 10% cost cap; the close stop does not.
- **Three things his approval of these rules would cover in clear words:** (1) the close-stop rows are outside the platform's 10% cost cap (section 4); (2) no speed test: 120 seconds is assumed for the rows "by hand" (section 5); (3) results are visible as they come, so this is an open record, not a blind test.
- **My honest expectation:** few signals, probably 1 to 3 with the order-flow condition a week (a guess), and most likely no clear answer in 12 months. Related ideas failed on old prices (section 2).

## 1. What is followed

| | Strategy | Side | Price pattern (the twin) | Order-flow condition |
|---|---|---|---|---|
| OF1 | **Failed break** of the previous day's low or high | Against the break | Break, no further progress, back inside | Heavy aggressive selling (buying) that did not push the price further |
| OF2 | **Deep pullback** in a 4h trend, second test | With the trend | Two lows in the pullback zone, the second higher, then a turn | Heavy aggressive selling at both lows |
| OF3 | **Break that holds** at the previous day's low or high | With the break | Break and two more closes beyond the level | Heavy aggressive volume with the break and a thin book ahead |

- **Coins:** BTCUSDT and ETHUSDT futures on Binance. SOL and BNB: section 11, point 2.
- **OF1 and OF3 look at the same break. At most one of them can signal; often neither does.**
- **OF1 is derived from the outside reviewer's proposal P02,** not a copy: both sides, all hours, a wider stop, a longer hold. OF2's zone comes from a trader's video. OF3's nearest relative is Track A, which failed. A thin book measured after a break can be a result of that break.
- **All three start together, on one start day.** A strategy added later would need its own start day and its own text. The outside reviewer ranks them OF1, OF3, OF2; the build may follow that order, the record starts once.

## 2. What failed before, and what is different

| Earlier work | Result |
|---|---|
| `futures-orderflow-full-v1`, older vendor data (issuecomment-8004541749) | All 11 trading cells failed their gate. One cell (A1 daily, 202 trades) averaged about +0.04% a trade after ordinary costs, but its account figure was below zero and it was below zero at 1.5 times costs. Over all 14,039 trades the average before trading costs was about −0.3 bps |
| Track A: trade footprints at breakout levels, 2021 to 2023 | Failed (ledger rows 42 to 47) |
| Sweep and reclaim of a level, 1-minute | Failed (rows 48 to 50) |
| R4 sweep and reclaim, hand view, old years | 1h: −1,021.97 USDT on 4,558 trades; with trend and volume −45.74 on 914 |
| Level failed aggression; H1-L1 | Too few trades (28 and 30); not confirmed |

- **Different now:** the selling must be heavy and must have stalled; the book's depth is used; every signal has a twin; the days are new.
- **Not different:** the places are the ones that failed. None of the differences is evidence. That is why this is a record and not a test.

## 3. The exact rules

**The clock.** Times are the exchange's, in UTC. A minute holds the trades from its start up to, not including, its end. **D, the decision time, is the end of the last minute of a pattern. Only events strictly before D are used; an event stamped D belongs to the next minute.** Buy side is written; the sell side is the mirror in every comparison (high for low, buying for selling, asks for bids, above for below).

**Common parts.**
- **L:** the lowest traded price of the previous completed UTC day. That day's trades must be complete. L is fixed for the whole day.
- **A:** the average of the 60† true ranges of the minutes before m, computed once. A true range is the largest of high minus low and the two distances to the previous minute's close. All 61 minutes must be complete, and A above zero.
- **Aggressive selling:** the base quantity of the trades in which the buyer was the resting side. Each trade counts once. All trades count, hidden-order (RPI) trades included.
- **Heavy:** at or above the 90th† percentile of the same quantity over the 1,440† clock minutes before the reference minute named in each rule. At least 1,296† of them must be known; the rank is the smallest whole number at or above 0.90 times the known count; the threshold must be above zero. No older minute is taken in place of a missing one.
- **A minute with no trade at all, verified,** has zero volume and no high or low. It cannot start or complete a pattern.
- **Missing price data in a pattern's own minutes:** no pattern, listed as a data gap. **Missing data only in the order-flow part:** the price signal stays, the flag is "not known".
- **Also saved for each signal, as description only:** the total volume of the same minutes and its percentile, to tell one-sided selling from a merely busy minute.

**OF1, failed break (buy).**
1. Minute m holds the first trade of the UTC day at least one tick below L, and closes below L. Its low is X. **The first breach of a day's low is used up once,** for OF1 and OF3 alike, whether or not anything follows, at any hour. If a gap earlier in the day could hide the first breach, there is no signal on that side that day.
2. Minute m+1: low at or above X − 0.25†·A, close at or below L.
3. Minute m+2: close above L and above the high of m+1. D is the end of m+2. (A lower low in m+2 is allowed.)
4. Order-flow condition: selling in m+1 is heavy, measured against the minutes before m.
5. First stop level: one tick below the lowest low of m to m+2.

**OF3, break that holds (sell).**
1. Minute m as in OF1.
2. Minute m+1 closes below L. Minute m+2 closes below L and below the close of m. D is the end of m+2.
3. Order-flow condition, two parts saved apart: **(a)** selling in m is heavy, against the minutes before m; **(b)** thin book: the bids from the best bid down to 0.10%† below it, both ends included, in the last valid book state strictly before D, sum to less than the median of the same sum at D minus 1 minute to D minus 1,440 minutes. At least 1,296 of those must be known. The book must be known through the far edge of the band and not older than 5† seconds; a later picture never repairs an earlier decision. **The 5 seconds hold for every book state this record uses:** the one before D, each of the 1,440 earlier sums, and the books at the entry and the exit. The band is narrow because the recorder knows the book for certain only near the price (for BTC about 0.21% to 0.37% on one measured day, issuecomment-8032946947). A whole day is compared, not the last hour, because a break comes in fast minutes, when the book is often thinner than an hour before. The parts are saved apart because heavy selling in a break minute may hold nearly always; then only the thin book separates, and the rows show it.
4. First stop level: one tick above the highest high of m to m+2.

**OF2, deep pullback, second test (buy).**
1. Trend and rise use the 4h candles completed at or before the start of minute a. Trend: the 20-candle average (EMA) above the 50-candle one, computed as in T1; equal is no trend.
2. Rise: H is the highest high of the last 42† such candles (the earliest, if tied); B is the lowest low of the candles strictly before H's candle. No such candle: no signal. H − B must be at least 4%† of B.
3. Zone: from H − 0.886†·(H − B) to H − 0.705†·(H − B), ends included. **H, B and the zone are fixed at minute a.**
4. First test, minute a: its low is in the zone and is the lowest low of the last 60† minutes, itself included (the earliest, if tied).
5. Second test, minute b: 15† to 240† minutes after a; its low is in the zone, strictly above a's low, and the lowest of the last 15† minutes, itself included.
6. Minute b+1 closes above the high of b, and the trend of step 1 holds on the candles completed by D. D is the end of b+1.
7. Order-flow condition, two parts saved apart: selling in a is heavy against the minutes before a; selling in b is heavy against the minutes before b.
8. First stop level: one tick below a's low.

**OF2's cases.**
- One a for each coin and side. A strictly lower low ends it; that minute can become a new a only by its own full rules, with its own zone. An equal low keeps the old a.
- Any trade above H from minute a to the end of b+1 ends the a, even if the price comes back. Ending wins over a signal in the same minute. A data gap that could hide such a trade ends it too.
- If b+1 does not turn, that minute can itself be a new b while it is in range. After minute a + 241 the a has expired and is not revived.
- **The first price signal uses up the a and starts 240† minutes without a new a, for the strategy and the twin alike,** whether or not the order-flow condition held, the account was free or the alert went out.

**Entry, stop, target, time limit: the same for all three.**

| Part | Rule |
|---|---|
| Entry price | The first recorded trade at or after D plus the delay. If none comes within 10† seconds (exactly 10 still counts): no entry, "no price". If the feed was lost in those seconds: "missing data", not "no price". It is a stand-in for a fill, not a fill |
| Not taken if | a trade has touched the first stop level between D and the entry trade, both included; or (OF1) a trade is strictly back below L |
| **Close stop** | The farther of the first stop level and 0.8%† from the entry price, rounded away from the entry to a tick. Further than 2%†: no trade (exactly 2% is taken) |
| **Wide stop** | The same signal, entry and time limit. The farther of the first stop level and 1.6%† from the entry price, rounded the same way; the same 2% limit. **Not taken if its cost ratio at the entry is above 10%:** the fees of both sides, the entry's slippage and the exit's estimated slippage, at 1 time, divided by the stop distance. Such a trade is listed as "over the cap" and counted |
| Both the same | If the first stop level is itself 1.6% to 2% away, the two are one trade in the signal list: one row, marked "same trade", never counted twice there. **Each account still decides for itself** whether it can take the trade, and books its own result |
| Target | 2† times the rounded stop distance, for each stop its own |
| Time limit | 12† hours after the entry, first trade at or after it |
| Exits | First trade at or through the level. A price beyond the target fills at the target; a price beyond the stop fills at that worse price. Stop or target before the time limit on a tie. No exit on the entry trade. Protective exits are assumed to work at once: a modelling assumption |
| Slippage at the entry | From the last valid book strictly before the entry trade: the cost of taking the whole size from the book, at least 3 bps. Charged once. If the size is larger than the known book, or the book is missing: "not priced", no trade |
| Slippage at the exit | Booked from the last valid book strictly before the exit trade, the same way, at least 3 bps. If that book is missing: the larger of the entry's estimate and 3 bps, marked "exit cost assumed". No trade is lost for a missing exit book alone |
| Size | The largest lot for which the loss at the stop, the fees of both sides and the slippage of both sides, all at 1.5 times, fit in 5 USDT. For the size, the exit's slippage is estimated from the book at the entry. **Nothing later than the entry is used for the size.** Tick, lot and smallest order as known at the entry |
| Costs booked | Fee 5 bps a side and the slippage, at 1 time and at 1.5 times, on the same trades. Funding as really paid, not multiplied; a payment falls on positions held just before its time |

**Example.** BTC at 90,000 USDT, results at 1.5 times costs.

| | Close stop | Wide stop |
|---|---|---|
| Stop distance | 0.8% = 720 USDT | 1.6% = 1,440 USDT |
| Size | 0.005 BTC, about 450 USDT | 0.003 BTC, about 270 USDT |
| Stop hit | −4.68 USDT | −4.96 USDT |
| Target hit | +6.11 USDT | +7.98 USDT |
| Move needed for the target | 1.6% | 3.2% |
| After costs, win to loss | about 1.3 to 1 | about 1.6 to 1 |

**So "2 to 1" in price is less after costs,** and the wide stop pays for its lower costs with a target that is twice as far away within the same 12 hours. The 5 USDT is a budget, not a guaranteed largest loss: a gap or funding can add to it.

## 4. The cost cap: both ways are followed

- **The platform has a cost cap of 10%.** In the practice engine a setup is skipped if the round-trip cost rate at 1 time (0.16% for BTC and ETH) is more than 0.10 times the stop distance. The broad study uses the same measure. Rules v3 says the cap does not change.
- **The wide stop is within the cap, always.** With the assumed costs of 0.16% the ratio is 10% at 1.6% and 8% at 2%. Where the measured slippage is higher (5 bps a side gives 0.20%, which is 12.5% at 1.6%), the trade is not taken (section 3). The close stop keeps its exception.
- **The close stop is an open exception, for this record only:** at 0.8% the ratio is 20%. The practice engine would skip most of these trades.
- **Why both:** the owner asked to see both. The close stop is the plan's own design; the wide stop shows what keeping the cap costs and gains on the same signals.
- **Read first, fixed now: the close stop.** The wide stop stands beside it in every table. **The better of the two may never be picked later as if it had been the only one;** any later text that uses this record must give both.
- The practice engine's cap is unchanged.

## 5. The delay: no speed test

- The owner decided against a speed test for this record. So it has no measured delay.
- **Every signal is booked at four fixed delays: 2†, 30, 60 and 120 seconds after D.**
- **The rows "by hand" use 120 seconds. This is an assumption, not his measured speed,** and every table says so. 120 seconds is the top step of the approved delay rule.
- **This departs from the approved delay rule** (issuecomment-8028748339, section 8: "The timing is required"), for this record only. The refill candidate and the pilot keep their speed test unchanged.
- The time the live program needed from D to publishing is saved for every signal and reported. If he taps "seen" on a card, that time is saved too. Both are description only.

## 6. What is recorded

**The signal list.** Every price signal is one row. It holds: the order-flow flag (yes / no / not known) with each part apart; a paper trade of its own for each stop at each of the four delays, without account limits, in USDT and in multiples of the planned loss; in his hours or not; with or against the coin's 4h trend and BTC's 28-day direction (BTC's last completed daily close above or below the close 28 days before; equal is "flat"); the cost-cap ratio of each stop. The trend fields are description only: they change no entry, and no rule may be made from them inside this record.

**Two answers, kept apart for good.**

| Answer | Where it comes from |
|---|---|
| **What the market showed** | The daily check: a replay of the recorder's saved files by the frozen program |
| **What was alerted** | The live program's own log, written once and never changed: what it published and when |

Each row carries one alert state: **published within 30 seconds** (the same coin, side, pattern, D and flag were published at or before D plus 30† seconds), **late**, **not alerted** (the live program was off or missed it), **changed** (published with another flag or D), or **time not known**. A live alert that the check does not find stays in the log as "live only" and counts against the live program's reliability. **"Published within 30 seconds" says only that the program sent it. It does not say that he received it or could act;** the 120 seconds of section 5 are a separate assumption. An alert made from filled-in candles after a start stays marked "provisional" for good. **A signal that was not published within 30 seconds is never shown as one he could have taken,** and nothing is sent late after a restart.

**The accounts.** 1,000 USDT each, no borrowing. 5 USDT planned loss a trade; open planned loss at most 2% of the account's current value a side; all open positions together at most the account's current value; one position a coin.

| Account | Takes |
|---|---|
| OF1, OF2, OF3 | That strategy's signals with the flag "yes" |
| Twin of OF1, OF2, OF3 | Every signal of that price pattern |
| Group | The flagged signals of all three |

- **With the close stop, each exists twice: his hours and all hours, both at 120 seconds. That is 14 accounts.**
- **With the wide stop, only the three strategies and the group exist, in both hour views: 8 accounts.** The twins' wide-stop figures come from the signal list.
- Together 22 accounts (16 if OF3 is not started). The first issue had 28 for one stop; the instant rows are in the signal list, which answers the same question without an account.
- **His hours:** D and the entry both from 03:00:00 up to, not including, 17:00:00 UTC on the same day. Stop and target work at any hour. A time limit outside his hours moves to the first trade at or after the next 03:00 UTC†, so a 12-hour trade can last up to 22 hours; such trades are marked "extended". **So there are two exit rules: the plain 12 hours in the signal list, and the moved time limit in the accounts of his hours.** A difference between the two is not only the work of the limits or of the hours, and no table may say so.
- **Order inside an account:** exits before entries. A coin is held for the earliest accepted signal until it is filled or cancelled; no queue, no catching up. Two opposite group signals on one coin at the same D: both skipped. Same side at the same D: OF1, then OF2, then OF3; BTC before ETH. **A trade that does not fit the account's limits is refused, never made smaller.** Every refusal is saved with its reason: "agrees", "conflicts", "coin busy", "limit", "over the cap".
- **The costs at 1.5 times decide what an account can take;** the 1-time figures are a second valuation of the same trades.
- **An account whose value is at or below 750 USDT† at a UTC day's end takes no new entries, for good.** The value is cash plus open trades at the day's last trade price, after costs at 1.5 times with the exits' costs. Entries not yet filled are cancelled, open trades run to their own end, and the signal list goes on.
- **Agreement changes no size:** a second signal for a coin that is already held is listed and not taken†.
- **The row to read first:** close stop, his hours, 120 seconds, costs at 1.5 times, marked "modelled". The wide stop's row stands directly beside it. Beside it: how many of its signals were published within 30 seconds, and the result of those alone.

**The comparison, fixed now, one part for each stop.** For each strategy and view: trades with the flag "yes" against trades with the flag "no", in USDT a trade and in multiples of the planned loss, from the signal list. **The table is shown once a month†,** a part month marked as such; signals and their results are visible as they come. "Not known", "not priced" and "unresolved" are counted and shown, never set to zero. For OF3 the four combinations of its two parts; for OF2 its two tests apart. **Under 100† comparable trades, or under 40† in either group: "too few to say".** The group has no twin, so nothing is claimed about what the group adds. No sums across strategies, delays, cost levels or the two stops.

## 7. Dates, data and the daily check

| Days | Use |
|---|---|
| Before the start | No result is read. Lead-in only: one complete day of trades and book, 150 days of 4h candles and 29 daily closes of BTC. The candles lie in closed years: a named exception, as in `second-paper-list-v1`. **No pattern, waiting time or position is carried over the start** |
| **Start S†:** the first UTC midnight after the owner's yes to the start. **End E†:** 12† calendar months later (the month's last day if that date does not exist) | Signals with D from S up to, not including, E. No entry at or after E. A trade open at E runs to its own end |
| **The first UTC day of every month†** | No pattern minute, no waiting OF2 test, no entry; attempts that would cross into it are cancelled. Its data are used as a named reference (levels, minutes, candles) and to end open trades. **That use is an exposure of the day and is logged.** The day belongs to the pilot's free files |
| The pilot's 16 coin-days; the raw recorder days 14 to 23 December 2026 and 4 to 10 January 2027 | Never used, also not as lead-in or for the band check. If S or a check would need one, it moves to the next free day |

**The daily check.**
- It runs once for each UTC day on that day's saved recorder files, after they are copied and their hashes checked. It carries its state from day to day: breaches used, fixed levels, OF2's tests and waiting times, the 1,440 minutes, the averages, positions, cash, funding and alerts. A restart resets nothing.
- **It saves, with sha256:** the day's rows, the minute figures, the state at the day's end, and the trades and book states around every signal, entry, exit and refusal. These files are small, are kept for good and are the record.
- **Final, field by field:** a signal with the check of its day; an entry, a funding payment and a result each with the check of the day they happened.
- **The raw files are not kept for the record's sake. So a full, independent recount of an old day may become impossible; the saved files allow only the checks they cover.** Rows of such a day are marked "raw files no longer held".
- **Nothing is recounted silently.** A second check of a day is a named run with its own yes. Both results are kept and the differences listed. **The first series stays the record.** If the owner decides on #516 that a corrected one is to be shown, it stands beside the first, marked "amended", and never in its place.
- **Data lost while a trade is open,** so that a stop or target could have been reached unseen: the trade is "unresolved" until it is repaired.
  - **Repair, by a rule fixed now:** the trades of the lost stretch are taken from the exchange's own public trade history for that coin and those hours. They must join the saved trades on both sides without a missing trade number. The trade is then replayed and marked "repaired from public trades"; its exit cost is "assumed" where no book exists. Each repair is listed with its hours and source.
  - **If the repair is impossible,** the continuous record of every account that held the trade ends at that moment. What it had earned until then stays. The signal list goes on; the trade stays "unresolved" there, in no sum.
  - **Fetching those public trades is a small download.** It is done only if the owner's yes to the start names it in words; otherwise each repair needs its own yes.
- **A lost feed is a data fault, listed in seconds for each coin and stream. Never a day with zero result.**
- **Stop for bad data, per part:** if more than 10%† of the seconds in which the recorder was due to run in a calendar month (in a part month: of that part) are lost for something a row needs, the rows that need it end. A loss of the book band alone ends OF3's flag, not the price signals. A loss of trades ends everything for that coin.
- **The record stops on the owner's word, at any time.** No signal is taken from that moment; open trades run to their own end and are booked; the record stays as it is.
- **A day whose raw files are lost or damaged before its check** is a data fault for those hours.
- The order rules of each day (tick, lot, smallest order) are saved once a day from the exchange's public list.
- **A recorder change:** the record goes on only if a test on common, permitted input shows the same order of events, gaps, receive times, 100 ms states, band depth and entry costs. Otherwise a new series starts.
- **A rule changed after the start begins a new record.**

## 8. What the screen may claim

The signals stand in the Practice signals panel, as their own list. They enter no count, star or statistic of the practice signals.

| Case | Shown |
|---|---|
| Card header | "Research paper signal, unvalidated. No order sent." The price pattern, the order-flow figures and their reference, what is not known and why, the times, the modelled costs and delay |
| States | Observed, waiting for entry, entered, expired, skipped with its reason, ended, data unresolved |
| Live, not yet checked | "about" |
| Alert state | "Published within 30 seconds", "late", "not alerted"; never "in time" |
| Open trade | Entry, both stops and both targets, the time limit, and for each stop the result so far at the last trade price received, after costs at 1.5 times with the exit's costs; "about", with that price's time |
| Stop, target or time limit seen live | "Ended, about". Final with that day's check |
| Live connection lost while a trade is open | "Live feed lost since [time]". No end is claimed for the lost stretch, even if the price is beyond the stop afterwards. The check decides |
| Live and check differ | The check's row, "changed by the check"; the live figures stay beside it. If only the book part differs: "book part differed", which is expected at times |
| After a start of the live program | The trade minutes may be filled in from public 1-minute candles so that alerts can begin; such alerts are marked provisional. OF3 shows "order flow not known yet" for about a day |

**The card shows the plain time limit of 12 hours,** as the signal list has it. Only the accounts of his hours move a time limit that falls in the night to 03:00 UTC.

**This is an open record with a fixed calculation, not a blind experiment.** Whoever sees a live direction can watch the price afterwards. His own marks on a card are his notes; they never change the record.

## 9. Before the start: a band check and a rehearsal

1. **Band check, one day.** The latest complete recorder day that is allowed (section 7), chosen by date before anything is read. For each coin and each side the program counts the minute ends at which the 0.10% band is known. **Under 1,296 of 1,440 on any side of BTC or ETH: OF3 and its twin are not started.** One try. No signal, no result. The band is never changed after this check or after any result.
2. **Rehearsal, 14† days, counts only.** It starts at the first UTC midnight after its yes and ends 14 days later; both are fixed before any count is seen. A technical fault that stops it (a program error, no rule touched) starts the 14 days again. The live program and the daily check run. Shown once a day: price signals by strategy, coin and hour; how often each part of the flag held or was not known; data health; the times from D to publishing; live against check. **No entry price, no stop, no result, no direction shown live.** Its days are never part of the record. **No rule or number is changed after it.** It replaces my guess of the signal count with a real one, and it tests the build.

## 10. How it stands to the approved texts

| Text | Touched? |
|---|---|
| Statistics rules v3, the order-book exception: "One candidate only in this round: iceberg-like refills with a 15-minute reversal." | **Not used.** If the owner later wants OF1, OF2 or OF3 judged, that sentence must be changed by his own yes, with a new text, a forward place, a counted trial and fresh days. No day of this record counts for it. **Nobody may pick the best of these accounts later and call it a forward test** |
| Pilot change 2, section 5 (detector B at 15 minutes) and section 8 (speed test) | Not touched. No refill is measured, for three reasons: the pilot must first say whether refills can be found reliably; the recorder's 100 ms book misses fast ones; hidden (RPI) orders can look like refills. This record's results may not be used for the pilot's decision or for the go or stop of 15 March 2027 |
| `level-refill-v1` (proposed, resting) | Not touched. This record's days are seen days for it |
| Delay rule, 8028748339 section 8 | **Departed from, for this record only** (section 5) |
| The 10% cost cap | **Close stop: open exception, for this record only. Wide stop: within the cap** (section 4) |
| Hard rule 1 | Paper only. No order, no key, no account connected |

**Later comparisons, each with its own text and yes.**

| Comparison | What it can show |
|---|---|
| Live log against the daily check | That the program repeats itself. Runs from the first day |
| The same hours from two sources (our recorder, a vendor) | That the feeds agree. **The same market hours are never a second sample** |
| Other days with a vendor's past data | Whether the picture is alike: the sign of "flag yes minus flag no" in a view named beforehand. Description only. The same program and rules, days named before anything is opened, read once, common exclusions. About 105 days is the most there can be, not a measured figure |

## 11. What needs the owner's yes, each on its own

1. These rules, as rules only, with the three points named at the top.
2. **SOL and BNB.** His record of 24 December keeps them "as a reserve, not examined". My advice and the outside reviewer's: BTC and ETH now.
3. The design of the cards (design thread), then the build, on made-up data only.
4. The band check on one recorder day.
5. The rehearsal of 14 days.
6. The freeze and the start. **Before the start:** room on the laptop's disk is verified (by our estimate the daily copy stops between 10 and 19 February 2027), it is decided how long raw days are kept, and one saved day has been restored as a test. **No deletion is approved by this text.** The start question also asks, in words, whether the repair of a lost stretch from public trades (section 7) is covered.
7. Later: each comparison of section 10.

## Can it be built?

Yes, by our own technical look of 30 December (reading only, nothing built): a live program with its own connection that does not touch the recorder, a daily check of the recorder's saved files, and one more list on the desk. The saved files of a year are about 1 to 6 GB (an estimate). While the laptop is off there are no alerts, but the daily check still finds every signal.

## Not in this plan

Refills and icebergs; limit orders; liquidation cascades; volume-profile and CVD-divergence rules; a speed test; any use of 2025-2026 prices beyond the named lead-in; any order.

## Numbers I chose without evidence

Every † is such a number. The outside reviewer looked at those of the first issue and would keep them, except the three changed here (OF2's 15 minutes, the band check's 1,296, the 40 in either group). He has now also seen the numbers that were new in the second issue (10 seconds, 5 seconds, 30 seconds, 14 days, 120 seconds) and asked only for their exact edges, which are fixed here. Neither of us has evidence for better ones. **The target of 2 stop distances and the 12 hours have no evidence either:** a move of 1.6% needs hours, not minutes, and both are fixed before any result.

### The one question

Do you approve `order-flow-paper-v1`, third issue, as rules only? It includes in clear words: every signal is followed with a close and a wide stop, and the close-stop rows are outside the 10% cost cap; 120 seconds is assumed for the rows by hand, with no speed test; the results are visible as they come. It approves no design, build, check, rehearsal, freeze, start or deletion.


---
_Generated by [Claude Code](https://claude.ai/code)_

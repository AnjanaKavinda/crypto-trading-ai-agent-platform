<!-- claude-question:t1-10-against-30-paper-v1 -->
**PROPOSED, NOT APPROVED**

# `t1-10-against-30-paper-v1`: T1 with a 10-day limit against T1 with a 30-day limit, on paper, new days only

Statistics lead. **Third issue, 29 December 2026.** Posted as a proposal under the owner's standing rule that plans are written on GitHub and reviewed by the outside reviewer. Posting is not approval. It replaces the second issue (body sha256 `7b6d67d923e0f26c32c9548a47dcbfe6acd8e897843864e099d62f915d2831e9`) and the first (`9b1d397661d566f5caf2230de38f5bb48d671bc66d2cf7386050f9e0843d9b30`), which stood in this same comment and were never approved. The owner allowed writing this plan on 29 December 2026 (issuecomment-8182423197, answer 2). That covers writing only. Nothing is built or started by it. Numbers marked † are my own choices. Paper only: no order, no exchange key, no real money. Not financial advice.

**Changed in the third issue, after the outside reviewer's review of the second. The seven lines, their numbers, the 24 steps and the shown figures are unchanged.** Changed: too many gaps before a safety stop now come before the stop's word (sections 5 and 6); missing hourly candles, the warm-up and missed entries are covered (section 6); a start record fixes S and E (section 4); three points that were left to the builder are settled: a coin taken off the exchange, a trade without an exit before the end, and how "no payment" is told from a missing payment (section 6); one count of the old years is corrected (section 2); the likely ending is no longer guessed (section 7); more test cases (section 10).

**Changed in the second issue,** after the review of the first: the first day on which an account hits the safety stop decides, and both accounts are looked at on the same day; missing data must be filled in and is no longer allowed by a percentage; the result of the 2025-2026 read changes nothing here; start, end and warm-up are exact; every line has its exact calculation; the five largest improvements are shown and not judged; "not just luck" became "screening hurdle". Kept from the first issue: seven coins, two separate accounts, no new notes, 24 months, the seven lines and their numbers, one counted trial.

## 1. In short

- **The question:** from a start day that is fixed beforehand, does T1 earn more when a trade may run up to 30 days instead of 10, in the owner's hours, on a 1,000 USDT account, after costs, without paying for it with a much deeper fall?
- **How:** two paper accounts side by side for 24† months. They differ in one thing only, the time limit. A program follows both by rule. The owner does nothing.
- **Honest warning: 24 months will probably not prove it.** A few long trades decide the sum. Section 7 says how likely line 2 is.
- **Is it worth doing? Yes, but only because it is cheap.** New days cannot be collected later. If it turns out to need much building or regular work by hand, it should be put off. Other research goes on meanwhile; nobody waits two years for this.

## 2. What is already known (this plan is written after it)

- The 30-day limit was **chosen after its old-years result was seen**. In the study `t1-ideas-old-years-v1` it made +2,578.08 against +1,182.74 on the seven design coins, 2020-07 to 2024-12, and failed one fixed line (largest fall 265.05 against 236.63 USDT). No version came through, and the owner closed that study (issuecomment-8182423197). That verdict is not touched here.
- The 10-day account closed 214 trades at its time limit. Both accounts took 203 of them: with the 30-day limit 77 ended better, 125 worse and one the same. The other 11 were taken by the 10-day account only. In the 30-day account 36 trades reached the 30-day limit, and they carry the gain. 2022 was worse. Sells added nothing. (The second issue said "203 trades that T1 closed"; 203 is the number both took.)
- **Trade by trade, the gain sits in very few trades.** Matched by coin, side and signal time, the 30-day version was ahead by 1,395.34. Without its five largest improvements it was ahead by 404.90†. Without the ten largest it was at -1.77†: ten trades made the whole gain. (My count of 29 December from the saved lists of the closed study; a search on seen data.)
- **Every number in this plan was chosen knowing all of this.** That is why only new days count.
- Not known to anyone here: any result of T1 after 2024. This plan does not use the years 2025-2026 for any result and does not change their one read.
- This is not an exact repeat of the old study. The rule of the 30-day account is the same, but the warm-up, the start and the safety stop are those of a paper record.

## 3. The two accounts

| | Account "10 days" | Account "30 days" |
|---|---|---|
| Entry | EMA20 crosses EMA50 on 4h, buys and sells, entered 15 minutes after the 4h close | the same |
| Stop | 2 × ATR(14) from entry, never moved | the same |
| Exit | opposite cross, stop, or after 240 hours | opposite cross, stop, or after **720 hours** |
| Coins | BTC, ETH, BNB, SOL, XRP, DOGE, ADA, in this order | the same |
| Money | a fixed 1,000 USDT, no borrowing, never topped up | the same, a separate 1,000 USDT |
| Hand view | his hours 08:30 to 22:30 Colombo; 5 USDT planned price risk a trade; at most 20 USDT of it a side; at most 1,000 USDT entry value in open positions; the exchange's minimums | the same |
| Costs | fee 5 bps a side; slippage 3 bps for BTC and ETH, 5 bps for the others; both times 1.5; funding as it was | the same |

- All of this is the hand view as the project fixed it (the 15 answers of issuecomment-8141490245), imported and not changed. The 5 USDT is the planned loss at the stop by price; costs and a jump of the price can make a loss larger. Sizes do not grow or shrink with the account.
- Each account starts empty and runs alone. A long trade in the 30-day account can block a later signal there. That is part of the answer and stays in. **The two accounts are never added together.**
- The 30-day rule is version 2a of the closed study, word for word. Version 2b, part exits, a choice of coins, buys only and market filters are not in this plan.
- **This is execution by program in the owner's hours.** It cannot show what the owner would really have seen, chosen or been filled at.

**Why seven coins and not 13.** Seven coins repeat exactly the account in which the gain was found, on new days. The prices of the seven are fetched every day already. A 13-coin account has never been counted; I expect the limit of four open trades a side to block more signals there, but that is not measured. The outside reviewer, who first proposed 13, agrees with seven for this question. There is no second set of coins.

## 4. Time

- **Start S:** the first 00:00 UTC after both the freeze record and the owner's own yes to the start, and not before 2027-01-01.
- **The start record.** The freeze record holds this rule for S and E, not the dates, because the yes to the start comes later. After that yes, and before S, a start record is written and posted on #516: the comment of the yes, the hash of the freeze record, S and E. Without a start record posted before S there is no start; a later start needs a new yes and a new start record.
- **End E:** S plus 24† calendar months, at 00:00 UTC; E itself is outside. (If that day does not exist in its month, the last day of the month.)
- **Last entry:** a signal gives a trade only if its entry time plus 720 hours is before E. This holds for **both** accounts, so both stop taking new trades on the same day. Open trades still end by their own rules after that day, with costs and funding. Both accounts are empty before E. If one is not, that is a fault to be explained before any judgement.
- **Warm-up:** the 150 days before S are used to warm up the indicators only, the same days for both accounts, from the prices the paper record's daily check already stores. **These are rows of 2026, and of 2027 if the start is later.** They give no trade, no result and no shown figure. The files of the 2025-2026 read are not opened, and no T1 result of those months is calculated. The running paper record uses the same kind of warm-up with the owner's approval.
- **No early end because it looks good or bad, no extra months, no change of a rule on the way.** One report after 12 months is for information only, mainly on whether the record runs and is complete.
- **The read of unchanged T1 on 2025-2026 changes nothing here:** not the start, the length, the rules or the judgement, whatever its word is and whenever it comes.
- **If the owner ends the record** for cost or any other reason, that is recorded as "discontinued", without any word in its favour. The counted trial and the exposure record stay. It is not started again and not replaced.

## 5. How it is judged, once

**Terms.** Result: the sum of an account's trades after 1.5× costs with funding as it was, on exact values. Fall: the largest drop in USDT of the daily account value (1,000 plus everything booked up to that UTC day's end, open trades at their last price) below its highest earlier day end, the start included. It is measured in USDT because a trade always risks the same 5 USDT, so a fall costs the same USDT wherever the account stands; every earlier verdict measured it so.

**The data come first, then the safety stop.** The safety stop decides only if the data up to that day are good enough (section 6). At each UTC day's end both accounts are looked at together, before anything else happens. The first day on which either account is at or below 75% of its own highest day end (the start included) ends the judged comparison:

- the 30-day account is at or below it that day, alone or together with the other: `NOT_SHOWN`;
- only the 10-day account is: `NOT_JUDGED`.

The trades of an account that hit the stop are closed at the next 15m open, with costs and funding. If the other account is followed further, that is for information only. **The closing is done at once, as a protection. The word is given when the data up to that day are checked** (section 6): if they are not good enough, or if it cannot be told which account hit the stop first, the word is `NOT_JUDGED`. Once a first stop is valid, nothing later changes the word: no later result, no later stop and no later gap.

**If no stop was hit and the data are complete (section 6), the seven lines decide:**

| Line | Exactly | Why |
|---|---|---|
| 1 | The 30-day result is above zero and above the 10-day result | the plain question |
| 2 | The project's score (`broad_table.score`, 10-day blocks) of the daily differences, 30 days less 10 days, over every day from S to before E, is at least 1.5†. A score that cannot be calculated fails the line | a screening hurdle, the same number as for changed versions in `t1-new-years-v1` |
| 3 | The sum of the daily differences is still above zero when the UTC calendar month with the largest sum is taken out. A month cut by S or E counts as a month | not one month. A rally can run over two months; this line does not catch that |
| 4 | Each account's result less its own five† largest trade results: the 30-day figure is above the 10-day figure. No replay. An account with fewer than five trades fails the line | not five trades in one account |
| 5 | 30-day result less 10-day result is at least 2† times the larger of zero and (30-day fall less 10-day fall). Example: if the 30-day account falls 40 USDT deeper, it must have earned at least 80 USDT more | a deeper fall is allowed only if it is clearly paid for. The 2 is a choice about risk, not a statistical figure. It is chosen knowing that the old result would meet it easily |
| 6 | 30-day result less its market amount is above 10-day result less its market amount. The market amount is the hand view's own (`broad_market`): for each trade, side times entry value times the coin's average hourly move of that calendar year inside S to E, times the hours open | holding longer earns more in a rising market without any skill. Both figures can still be below zero; the line measures the difference only |
| 7 | No safety stop, as above | the paper record's rule |

| Word | When | What it allows |
|---|---|---|
| `NOT_JUDGED` | the data up to the deciding day are not good enough (section 6); or only the 10-day account hit the stop first; or the first stop cannot be told | nothing. The 30-day account is not called the winner by default |
| `NOT_SHOWN` | the 30-day account hit the stop on the first stop day; or line 1 fails | the 30-day limit is dropped for this account. It does not prove that longer holds never work |
| `LONGER_BETTER` | all seven lines hold | a proposal to the owner to use the 30-day limit where T1 is followed on paper. Nothing else, and no live trading |
| `AHEAD_NOT_PROVEN` | lines 1 and 7 hold, another fails | nothing. The idea stays an observation |

**The fixed order, first that fits:**

1. The data from S up to and including the first stop day, or up to the last day if no account stopped, are not good enough (section 6): `NOT_JUDGED`.
2. A first safety stop: its word as above.
3. Line 1 fails: `NOT_SHOWN`.
4. All seven lines hold: `LONGER_BETTER`.
5. Otherwise: `AHEAD_NOT_PROVEN`.

**Shown beside, fixed now, never judged:**

- **The five largest improvements.** Trades are matched by coin, side and signal time; a trade that only one account took counts zero in the other. For each, the 30-day result less the 10-day result. Shown: the lead without the five largest of these, and the parts from trades both took, only the 30-day account took, and only the 10-day account took, adding up to the whole difference. **Why it is not a line:** line 4 can be passed when a single trade makes the whole lead (the outside reviewer's example). But on the old years ten trades made the whole gain, so a line on this would often fail a true 30-day effect in 24 months. It is shown so that everyone sees how few trades carry the lead.
- The score of line 2 once more with 30-day blocks, as a check of how much the block length matters. Line 2 uses the 10-day blocks, whatever this shows.
- Both accounts by year, coin and side; the trades that reached day 10 one by one with their result in each account; signals refused by the limits in each account; funding; days held; entry value times hours open and the result per unit of it; the largest fall also in percent of the top.

## 6. Missing data

A percentage is not enough here: one missing day can hold a stop, a cross or the safety stop. So the rule is about what can be filled in. **It covers everything the two accounts need: the 1h candles, the 15m candles and the funding payments, in the warm-up and from S to E.**

- **Our own gap** (the daily run did not run, or a fetch failed, and the exchange has the data): it is a delay. The missing prices and funding are fetched later from the same source, checked as the daily check does, and both accounts are calculated on from their last complete state, in order of time, exactly as if nothing had been missed. Nothing is shown for the open stretch until it is filled. **Never:** drop a day, put in a zero result, put in a price or a payment that was not published, take missing funding as zero, empty an account, or lengthen the study. A day without any signal is a valid day.
- **A gap at the exchange** is a candle that the exchange itself never published. **It counts as that only when it is verified:** it is still absent from the exchange on the checking day. A gap that is not verified is unresolved. A verified gap cannot be filled and is handled by the hand view's fixed rules, the same in both accounts, and logged:
  - a missing 1h candle: its 4h candle is left out and never patched, so there is no signal at that close, and EMA20, EMA50 and ATR go on with the next whole 4h candle;
  - no entry candle: no trade for that signal. Such missed entries are logged apart, also when no trade is open. They do not count in the steps below;
  - a missing exit candle: the exit at the next candle inside his hours; a stop cannot be seen in a candle that is not there.
- **Funding: "no payment" or a missing payment?** A regular payment time of the coin's interval without a row is "no payment" only if both the exchange's list of payments and its public archive (`data.binance.vision`, monthly `fundingRate` files) lack it. If a coin paid at extra times for a while, its payments count as complete only if the archive shows exactly the same times (times within one second of a full hour are taken at that hour). Anything else is unresolved. Only times are compared, never a rate. This is the thinking of readings note 1 of `t1-new-years-v1`.
- **A coin taken off the exchange.** When the exchange ends trading in a coin for good, a trade open in it is closed at the close of its last published 15m candle, with costs, in both accounts. No signal of that coin counts after that. The coin is not replaced, and the missing candles after its end are not gaps.
- **A trade without an exit before E.** With complete data this cannot happen. If a trade has no price for its exit before E, that is an unresolved needed input. No price after E ever enters a result.

**The fixed test.** It is applied to the days from S up to and including the first stop day, or up to the last day before E if no account stopped. The checking day is 30† days after that day. The word is `NOT_JUDGED` if on the checking day:

- any gap of our own is still open, or any absence is not verified, or a needed exit has no price;
- an account could not set up its indicators at S because warm-up data are missing;
- **the verified gaps at the exchange in the 15m candles, counted in clock time, are more than 24† steps (6 hours) in all.** A 15-minute step counts once if, at that step, at least one coin in which either account held a trade has no candle; it counts once however many coins miss it. So one outage of the exchange that hits all coins for an hour counts as four steps, not four for every coin;
- it cannot be told which account hit the safety stop first.

Otherwise the comparison is judged, and the gaps are listed with coin, time and the open trades. **The 24 steps are a practical limit, not a bound on the money:** a single missing candle can hide a stop.

Every filled delay and every gap is logged with its time, so that the calculation can be repeated. A calculation that was interrupted and taken up again must give the same as one that ran through.

## 7. How likely is line 2? (a rough model, it decides nothing)

On the old years the daily difference had a score of 2.43 over 54 months. Taking the score as normal with a mean that grows with the square root of the time, 24 months give a mean of 1.62 if the whole old gain is real, 0.81 if half is, and zero if nothing is:

| If in truth | Line 2 (score 1.5) is reached about |
|---|---|
| the whole old gain is real | 55 times in 100† |
| half of it is real | 25 times in 100† |
| nothing is real | 7 times in 100† |

The outside reviewer calculated the same figures. **They are for line 2 only, not for the four words.** The other lines make `LONGER_BETTER` rarer. The old gain was picked after it was seen, the last 30 days take no new trades, and a market trend moves several coins at once, so about 90† trades that reach day 10 in 24 months are not 90 separate proofs. About 16† may reach day 30. **How likely each of the four words is, is not known.** Even `LONGER_BETTER` can rest on very few trends; it allows a paper proposal only. A clear `NOT_SHOWN` is still useful: it ends the question honestly.

## 8. Beside the paper record that already runs

- The running paper record (`hand-paper-record-v1`: T1, R2 and T3 as one group) is **not changed**: not its rules, its files, its screen, its notes or its judgement. This comparison is a separate record with its own folder and its own freeze.
- T1 inside the paper record shares limits with R2 and T3. Here T1 stands alone and can take trades that the group does not. Neither result is used to judge the other.
- **The owner's notes: no new ones.** His notes in the paper record cover only the signals that are trades there. They cannot show that he would have been there for every entry and exit of these two accounts.
- No new screen is needed.

## 9. Counted trial

Yes, one. A record with a judgement that can lead to a proposal is a candidate with a confirmation test (statistics rules v3). It is entered in the ledger when the record starts, with the next free number then.

## 10. What a program would need (not approved here)

- The 30-day member exists in the old-years study code. The hand view, costs, limits and market comparison exist. New are: a freeze command, a daily step for both accounts, the filling of gaps, a 12-month report, the judgement, and a self-check on data labelled synthetic.
- The freeze record holds: the code commit, this text's hash, the sources of prices and funding and how they are checked, the order minimums used, and the rule for S and E. The start record holds S and E (section 4).
- **The daily fetch must not depend on the paper record.** If the paper record is ever stopped, this record fetches the seven coins itself, from the same source with the same checks. How that is built is the builder's choice, named before the freeze.
- **Tests on synthetic data, at least:** each account hitting the stop first, both on the same day, a value exactly at 75%; a missed update that is filled later, with the same result as an unbroken run and no trade entered twice; gaps at the exchange of exactly 24 steps and of 25; 25 steps before a safety stop (`NOT_JUDGED`) and 25 steps only after it (the stop's word stands); a missing 1h candle while no trade is open; a missed entry; a start that is delayed; a last exit without a price; a coin taken off the exchange; a missing regular payment and a payment at an extra time; one outage that hits several coins with open trades at once (counted once a step), and a gap in a coin without an open trade (not counted); missing funding; an entry exactly at the last allowed time; exits after the last entry day; two signals at one moment; equal totals; a score that cannot be calculated; month and year borders; the parts of the matched difference adding up to the whole.
- Before the start: a recount with separate code on synthetic data, and a review by a thread that did not write it. After the end: a recount from the saved trades.
- Building, freezing and starting each need the owner's own yes. If the build turns out large, it is put off.

## 11. What this plan does not do

It changes no verdict, no approved text and no trial-ledger row. It reads no result from 2025-2026. It does not reopen the old-years study and adds nothing to the read of unchanged T1. Live trading stays off.

## 12. The one question

**Do you approve `t1-10-against-30-paper-v1`, third issue, as the rules of this paper comparison?** With yes, the rules are fixed. Nothing is built or started by this yes.

---
_Generated by [Claude Code](https://claude.ai/code)_

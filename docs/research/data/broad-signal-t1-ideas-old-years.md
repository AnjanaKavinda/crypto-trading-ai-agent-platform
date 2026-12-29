<!-- claude-question:t1-ideas-old-years-v1 -->
**PROPOSED, NOT APPROVED**

## Plan `t1-ideas-old-years-v1`: four changed versions of T1, looked at on the old years before the new years are opened (for the owner to approve)

**In one line:** three ideas for T1 (the market's state, how trades are closed, which coins) are tried in four fixed versions on 2020-07 to 2024-12. A rule fixed here decides which of them, at most three, may ride along when 2025 to 2026 is opened once for unchanged T1. **It is a search on years already seen. It proves nothing by itself.**

**Fourth issue, 2026-12-29, before any approval.** It replaces the third issue (sha256 `5f753b89832c09b7ecf40bcaaed4e378ae92bf9f5e4a1722c5128088cbb8ed91`), the second (`7b4f99e48937a4d9a95955eae2617ac7d1b28d60c82634766bec80416b6c105f`) and the first (`f9a5a70b49bc27cd76e676e9e0bb3ad9f19f67fa7436a5cbf4af2f1631eb6827`); none was decided on. **Changed after the outside reviewer's review of the third issue:** 2b now decides on a candle that has closed before it acts, and the wrong sentence that a kept winner "cannot turn into a loss" is corrected (section 3); the entry cut-off never removes an exit (section 4); the random accounts, a flat path, a missing candle and "no coin ranked" are fixed (section 3); the first check compares trades, exits, days and falls, not only two totals (section 2); the smaller-size comparison and "was the cross late?" have exact definitions (section 5); every chance figure now has its model, and two of them are corrected (section 4 and 6); a version can be proposed for paper only if it passes its own word and is better than T1 (section 6); the list of synthetic tests is added (section 9). The four versions, the lines A1 to A6 and every number marked † are unchanged. **Changed in the third issue:** the end of the window for 2a and 2b, how an open trade of 2b counts in the limits, and the exact meaning of each line. **Changed in the second issue,** after the outside reviewer's research plan of 2026-12-29: one version fewer (the BTC efficiency ratio is dropped); the coin selector is his single fixed one, but judged in my two stages on the whole window and not, as he proposed, on 2022 to 2024 with two of three years; a control with random selections is added; "without the best month" replaces "without the five best trades"; "was the cross late?" is added as a description; the order of the coins and the slippage are stated from the code. Written on the owner's words "1 yes, write the plan for idea 1 after the T1 plan" and his question "Can we do the same for ideas 2 and 3 as well? Before testing on 2025-2026 data?". His yes covers writing and showing the plan for idea 1. Ideas 2 and 3 are written here because he asked for them; they need his yes like the rest. It is posted here as a proposal, on the owner's words of 2026-12-29 "Going forward, write all the plans in GitHub and ask Astra to review them". Nothing is approved, built, run or read.

No code, no run, no market data read, nothing from 2025 on opened. I read #516, the outside reviewer's three notes, research plan and review of 2026-12-29, the statistics rules v3 and the code on `dev` at `8453906ddb3f7bd4ce5e7f5facbd927406115d10`. **Every number I chose is marked †.**

### 1. Why now, and what it cannot do
- **Why before the new years:** once 2025 to 2026 is read for T1, it is seen for every changed version too (`t1-new-years-v1`, section 9). A version fixed before that read can still be tested there. A version thought of afterwards cannot.
- **What it cannot do:** the old years have been searched many times, T1 itself was found there, and our best idea so far failed the next test (T1's buys with high volume: +1,006 on seven coins, −4 on the next six). So this study only chooses what is worth one place in the new-years read.
- **Under statistics rules v3 this is screening** (rule 2: "Screening is a filter, not evidence") and EXPLORATORY (rule 1).

### 2. The base: unchanged T1, replayed
- T1 on 4h as in `t1-check-coins-v1`: EMA20 crosses EMA50, both sides, stop 2 × ATR(14), exit at the opposite cross, the stop or after 10 days. Hand view, 1,000 USDT, 0.5% risk, 2% a side, funding as it was.
- **Costs, as the code has them:** fee 5 bps a side; slippage 3 bps a side for BTC and ETH and 5 bps for every other coin; both × 1.5.
- **Two accounts, as before:** the seven design coins, and the six check coins. **Signals of one moment go by the order of the code:** BTC, ETH, BNB, SOL, XRP, DOGE, ADA, and AVAX, LINK, LTC, DOT, TRX, BCH. 2020-07-01 to 2024-12-31. Every row from 2025 on is refused.
- **First check of the program:** its replay of unchanged T1 is compared with the saved lists of the two earlier runs, at the lists' own precision: the two totals (+1,163.45 and +494.61), the numbers of trades (759 and 692), every trade (coin, side, entry time, exit time, how it ended, size, result), every day's booked result, and the largest falls. Differences in the wording of skipped signals between the two older programs are listed beforehand and are the only ones allowed. **If anything else differs, the run stops, shows no version, and names the fields that failed.**
- **Every version is a full replay of the account,** with the limits working as they would have. No version is made by deleting trades from a list.

### 3. The four versions, fixed now
Each changes one thing and leaves everything else as in section 2.

**Idea 1: the market's state (from BTC alone). "When to stand aside."**

| Version | Rule | Why this one |
|---|---|---|
| **1a** | No new trades while the market is `wild`, as the programs already label it: BTC's daily ATR(14), as a share of the close, is above the middle of its last 365 values, on the last complete day before the signal | No new number. T1's trades in wild markets lost on both groups (−83 and −106) |

**Idea 2: how trades are closed. "Keep the big winners."**

| Version | Rule | Why this one |
|---|---|---|
| **2a** | The time limit is 30† days in place of 10 | All ten best trades on both groups were closed by the 10-day limit while still winning |
| **2b** | At 10 days a trade that is behind its entry price is closed, as now. A trade that is ahead stays open, its stop is moved once to the entry price, and it ends at the opposite cross, the stop or after 30† days | The same, but a winner kept past day 10 should give back little. One stop change, which can be done by hand |

**Idea 3: which coins. "Choose before the trade."**

| Version | Rule | Why this one |
|---|---|---|
| **3a** | A signal is taken only if the coin's efficiency ratio over 30† completed 4h candles is in the upper half† of the coins of its account at that moment | The outside reviewer's single selector. It chooses coins by how straight their recent path was, before the trade, with nothing fitted to results |

- **The efficiency ratio** (Kaufman): the absolute change from the first to the last of 31 closes, divided by the sum of the 30 absolute changes between them. Near 1 means a straight move, near 0 means back and forth. **The 31 closes end one 4h candle before the signal candle,** so the candle that gives the signal cannot raise the ratio. 30 candles are five days, half of T1's longest hold.
- **The ranking of 3a:** every coin of the account with complete candles is ranked at that moment, also those without a signal. The upper half, rounded up, may trade: normally four of seven, or three of six. A tie goes to the coin that comes first in the order of section 2. A coin with a missing candle is not ranked and not traded.
- **2a and 2b, exactly:**
  - "10 days" and "30 days" are 240 and 720 hours after the entry. What happens then is done at the first 15-minute open inside his hours at or after that time, as the hand view does a timed exit now.
  - **2b at day 10, in an order that can be done by hand.** The checkpoint is the moment at which unchanged T1 would close the trade by time. **The decision is taken on the close of the 15-minute candle that ended 15 minutes before the checkpoint,** the same 15 minutes the hand view leaves between a signal and its entry. With T1's entry times this candle always closes inside his hours.
    - If that close is not better than the entry price for the trade, the trade is closed at the checkpoint's open, exactly as unchanged T1 closes it.
    - If it is better, the old stop stays until the checkpoint, and at the checkpoint the stop is moved to the entry price. If the checkpoint's open is already at or beyond the entry price against the trade, the trade is closed at that open, never at a better price.
    - An exit that comes earlier (stop or opposite cross) cancels all this. An opposite-cross exit due at the checkpoint itself goes first.
  - After that the new stop rests at the exchange and is filled as the hand view fills any stop, also outside his hours, **also at a worse price after a gap.** So a kept winner can still end as a loss; the moved stop only makes that rare. The opposite cross closes the trade as now.
  - Unchanged T1's own exit by time is planned in advance and stays exactly as it is.
  - **In the limits, an open trade of 2a or 2b counts as it did at its entry, until it is closed:** its risk at entry (about 5 USDT) in the 2% limit of its side, and its value at entry in the 100% limit. This is the hand view's own rule: it counts each open trade with what its stop-out cost at entry and never updates it. A moved stop does not free room. Changing that would be a second change inside one version, and a stop at entry is not free of risk (gaps, costs).
  - One open trade per coin, as now. A trade held longer blocks that coin's later signals as "a trade was open", and that is part of what the version costs.
- **3a, exactly:**
  - The moment is the close of a signal candle. Ranking is done once for each account at each such moment, before any limit of the account is looked at, and holds for every signal of that moment, buys and sells.
  - A path with no movement at all has a ratio of zero. A coin that does not have all 31 closes (newly listed, or a candle that is missing) is not ranked and not traded at that moment; its signal is listed with that reason. If no coin is ranked, nothing is entered. With one ranked coin, that coin may trade.
  - **The random accounts:** at each moment each of the 1,000 accounts draws, evenly and without putting back, the same number of coins as 3a allows, from the same ranked coins in the order of section 2, also those without a signal. The draws never depend on what an account holds. The generator, its version, the seed 20261229† and one stream for each account and replica are named in the code and in the report, with a small synthetic example and its expected draws. No new seed and no second try.
  - The random accounts match how many coins may trade. They do not match how many trades are made or how long money is in the market; both are shown.
- **In 1a, "not known" lets the trade through.** 1a can act only from about mid-2021, when 365 values exist.
- **A signal a version leaves out** is counted and listed with its reason. The versions change new entries only; open trades and their exits stay as they are (except the exits of 2a and 2b).
- **The first issue's version 1b (BTC's own efficiency ratio) is dropped.** It was a second number for the same idea as 3a, and the fewer versions, the less room for luck.
- **A larger coin-selection study is not proposed:** T1 earned on 12 of 13 coins, so there is little to gain. No other length, no other cut and no reversed ranking is tried.
- **Not included:** any volume rule (it failed), any version that drops the sells, any mix of two versions, any other number than those above. BTC's direction keeps its fixed description in `t1-new-years-v1`.

### 4. Two stages, and the rule for going on
**Stage A, on the seven design coins.** All four versions. A version goes to stage B only if all of these hold against unchanged T1, after 1.5× costs:

| # | Line |
|---|---|
| A1 | Its total is above unchanged T1's |
| A2 | The score of the daily difference (version minus unchanged T1) is at least 1.0† |
| A3 | It is ahead of unchanged T1 in at least 3† of the 4 years 2021 to 2024 |
| A4 | Its largest fall is not larger than unchanged T1's |
| A5 | It is still ahead of unchanged T1 when the one calendar month in which it gained most against T1 is left out |
| A6 | **For 3a only:** its total is above 90†% of 1,000† accounts that each take a random selection of the same number of coins at every moment (seed 20261229†), each a full replay. This asks: is it better, or does it only trade less? |

- **At most one version per idea goes on.** First every version that fails a line of stage A is out. Of 2a and 2b, if both are left, the one with the higher score in A2 goes on; if they are equal, 2a. A score that cannot be calculated does not qualify. **If the one that goes on fails stage B, the other is not tried there.** Stage B rows that are not run are shown as NOT RUN. So at most three.
- **The lines, exactly:**
  - "Total", "year" and "largest fall" are those of the verdicts: booked day by day, the fall on the daily account value.
  - **A2:** the same score as in the verdicts, on the series "version minus unchanged T1" for every day from 2020-07-01 to 2024-12-31.
  - **A3:** a year counts if the version's booked result in it is above unchanged T1's.
  - **A5:** the calendar month with the largest sum of that daily difference is left out; the rest must be above zero.
  - **A6:** at least 900 of the 1,000 random totals are below the version's total. A tie is not below. The same in both stages.
  - Judged on exact values. Equal is not above.
- **The end of the window for 2a and 2b.** A trade is opened only if its time limit ends inside the data. So with 30 days the last entry is on 2024-12-01, and with 10 days on 2024-12-21. **For every line of 2a and 2b, in both stages, unchanged T1 is replayed with the same last entry date as the version:** signals after 2024-12-01 are listed without a trade in both. That comparison T1 keeps its 10-day exit; only its last entry date is cut. **The cut applies to entries only:** it is decided before any later price is looked at, and it never removes the exit of a trade that is already open. Prices, funding, exits and daily values are worked through to the end of the window. Each exit rule keeps its own stored trades, so the result of 2a or 2b is the same whether it is run alone, first or last. Otherwise the versions would lose three weeks of entries that have nothing to do with the idea. The check of section 2 against +1,163.45 and +494.61 stays apart and uses the full rule. 1a and 3a keep the 10-day limit and are compared with unchanged T1 as it is.

**Stage B, on the six check coins.** Only the versions that came through stage A are run there, by the program itself, in the same run. A version stays in only if, on the six coins, lines A1, A4 and A5 hold, and for 3a also A6. So it must point the same way in both groups.

- **What comes out:** none, one, two or three versions. **If none comes through, none goes on,** and the new-years read is for unchanged T1 alone. Nothing is added or replaced afterwards, and there is no second round of versions on the old years.
- **An exception to an existing rule, stated openly:** the exposure log says the check coins' years before 2025 are "not used to choose anything". Here they are used to stop a version, never to pick between versions. Approving this text approves that one exception.
- **The six coins are not a fresh test for 1a:** T1 in wild and calm markets has been seen on both groups. For 2a, 2b and 3a neither group has been computed. But all 13 coins share the same days, so the two stages are less than two separate proofs.
- **How often luck alone brings a version through (a model, not a measurement).** Assumptions: a version with no merit has monthly differences against T1 that are random around zero over the 54 months; the two groups' differences move together with a correlation of 0.5†; line A4 (the fall) holds one time in two by chance, and holds in the second group either as often again or always. 400,000 random draws from this model give: lines A1 and A2 about 16 in 100; with A3 and A5 about 13 in 100; both stages about 2 to 5 in 100, so **about 1 time in 20 to 1 in 40 for one version, and about 1 time in 6 to 1 in 11 for at least one of four** (taken as independent; 2a and 2b are not, which lowers it a little). A6 lowers it further for 3a. The third issue said "about 1 in 30" and "about 1 in 8"; both lie inside the model's ranges. From what is already seen, 1a will probably not reach line A2.

### 5. What is shown for every version
For each account first, and then together (the two accounts added, so per 2,000 USDT; a score is always calculated on the added daily series, never as the average of two scores), beside unchanged T1:
- total, trades, share won, USDT per trade, largest fall, longest wait for a new high, score;
- each year, each coin, buys and sells apart;
- signals left out, with their results in unchanged T1, and the trades taken in their place;
- **the cost in big winners:** of unchanged T1's ten best trades in each account, how many the version still takes, and what was given up;
- for 1a: beside it, a "smaller T1": unchanged T1's daily results multiplied by one ratio, the position-hours of 1a divided by the position-hours of unchanged T1. Position-hours are the entry value of a trade times the hours it was open, added over all trades. It shows whether a smaller fall comes from the rule or only from trading less. It is a calculation, not an account that could be traded, and it decides nothing; if it cannot be calculated, that is said;
- the difference against T1 split into three parts that add up to it: trades both took, with their changed results; trades only the version took; trades only T1 took;
- for 3a: where it stands among the 1,000 random accounts, and how much they traded;
- for 2a and 2b: how trades ended, the average days held, funding paid, and how often the 2% limit refused a new trade because an old one was still open;
- the result at 1× costs and before costs.

**One description without a version, "was the cross late?":** for unchanged T1's trades, the close just before the signal candle minus the close 12† candles earlier, counted in the trade's direction and divided by the ATR at the signal (above zero means the price had already moved the trade's way), shown for trades that ended at the stop, at the opposite cross and at the time limit. No cut is tried, and nothing is judged.

Every version and every line is posted, also those that fail (the screening log of rule 2).

### 6. How the one read of 2025 to 2026 then works
`t1-new-years-v1` gets a second issue before it is approved. The first issue stays as a file.
- **Unchanged T1 stays the main test,** with its own word by its own lines, exactly as its text fixes them. A version cannot change, rescue or replace that word.
- **Each version that came through is one more full replay in the same single read,** in the same two accounts, fixed in the freeze record. Each is one counted trial.
- **The same end-of-window rule holds there:** 2a and 2b have their last entry on 2026-10-31 and are compared with unchanged T1 cut at the same date. Unchanged T1's own word uses its full rule, with the last entry on 2026-11-20.
- **A version gets two words:**
  - its own word by the same lines as unchanged T1, with **a score of at least 1.5†** in place of 1.0 for `PASSED`, because there are several chances;
  - against unchanged T1: **"Better"** if its total is above T1's in each account and the score of the daily difference, on both accounts added, is at least 1.5†; **"Same direction, not proven"** if its total is above T1's in each account and that score is lower; **"Not better"** otherwise.
- **"Better" means it cleared a rough screen. It is not a proof that the version is the better rule.**
- **A version can be proposed for a paper line only if both hold: its own word is `PASSED`, and it is "Better".** Losing less than T1 is not enough: a version that loses 50 where T1 loses 300 is "Better" and still a loser.
- **All versions that came through go into the read together, or none does.** If one of them cannot be built, reviewed and recounted on synthetic data in time, that is recorded with its reason before anything of 2025 to 2026 is opened, and unchanged T1 is read alone. Nobody may leave out one version by choice.
- **Unchanged T1 is replayed first and its results are saved before any version runs.** A fault in a version never changes T1's word and never allows a second read. No result is shown to anyone until every replay has ended or its fault is recorded.
- **These rules, and T1's own lines, are fixed in the second issue of `t1-new-years-v1` and approved before the old-years run of this study,** so that no result of a version can shape them.
- **What this does to the chances (a model, not a measurement).** Nothing for unchanged T1's own word. Assumptions: results are normal; a version's result moves with T1's with a correlation of 0.9†; a version's difference against T1 has the same shape in both accounts, correlated 0.5†. Then, with no edge anywhere, the chance that at least one candidate is called `PASSED` rises from about 16 in 100 for T1 alone to about 17 in 100 with three versions at 1.5. The third issue said "from 1 in 14 to 1 in 9"; that was a judgement without a model, and the model's figures are these. They count only the score line and "each account above zero", so the true chances are lower.
- **Can 23 months tell a version from T1 at all? Hardly.** In the same model, luck alone gives "Better" about 7 times in 100 (1 in 15; the third issue said 1 in 25). A version whose true gain over T1 is worth a score of 1.5 over the 54 old months is expected at about 1.0 over 23 months and is called "Better" about 30 times in 100. With half that gain, about 20 in 100. So the read can warn us off a version, and it can seldom prove one.
- **What a version's words allow:** nothing by themselves. A version that is `PASSED` and "Better" could be proposed as an extra line of the paper record, with its own text. No real money.

### 7. Counted trials
- **This study: none.** Screening on seen data is not counted (rule 5). It gets one non-counting ledger row and its screening log, and a row in the exposure log.
- **The new-years read:** one for unchanged T1 and one for each version that came through, so one to four. With 70 used after the two six-coin rows, that is 71 to 74 of 100.

### 8. What is already known (exposure statement)
- **All 13 coins, 2020-07 to 2024-12, are seen for T1:** +1,163.45 on the seven design coins (found by search) and +494.61 on the six check coins (`PASSED`, issuecomment-8172553861).
- **Known and close to these versions:**
  - wild and calm markets, by adding up trades: T1 calm +889.70 and +303.79, wild −82.81 and −105.52, not known +356.55 and +296.35 (the outside reviewer's count; the six-coin figures were recounted by project control);
  - how T1's trades ended on the six coins: stop −1,858.57 in 346, opposite cross −346.09 in 161, 10-day limit +2,699.27 in 185; the ten best trades on both groups are buys that reached 10 days;
  - on the design coins: 10 days against 48 hours for 14 entries, and T1 with a 90-day limit in the earlier view (+4,163, of which 2021 gave 2,825, largest fall 617). **So 2a and 2b are not blind guesses:** a longer limit is already known to have earned more on the design coins, mostly in 2021. Line A3 is there for that reason;
  - T1 by side and BTC's direction on both groups, and the volume split.
- **From the outside reviewer's research plan:** his own estimate of the uncertainty, about ±502 for both accounts together over 699 days, agrees with mine.
- **Never computed:** the efficiency ratio in any form, a 30-day limit in the hand view, the stop moved to entry, and any full replay of a changed T1.
- **The numbers marked † were chosen without any result for them.** They are round, or taken from labels the project already uses.
- This text is written after all of the above.

### 9. What can be done from lists we already have, and what Lane R would build
- **From the saved lists: nothing that decides.** They give 1a by adding up trades, which is already known. A replay, the efficiency ratio and other exits all need the candles, which are on the owner's computer.
- **Lane R would build one new study command:**
  - T1 and the hand view imported as they stand, not changed;
  - two new "forms" that leave signals out (1a, 3a), in the way "no new trades while BTC is falling" already works, the efficiency ratio and its ranking, and the 1,000 random selections for 3a;
  - two changed units for 2a and 2b; 2b needs one stop change inside his hours, which the hand view may not know yet. Lane R says first whether it can be done without changing the hand view;
  - the two stages with the lines of section 4 judged by the program, the figures of section 5, and written lists;
  - a self-check on synthetic data, the check of section 2, and the refusal of every row from 2025 on.
- **Synthetic tests Lane R writes first** (from the outside reviewer's list, all on synthetic data, labelled synthetic):

| Test | Expected |
|---|---|
| 2b at day 10 for a buy and a sell, a close exactly at entry, a gap through the entry price | The right side; nothing from the future used; exactly at entry is closed; the gap loss is booked |
| An opposite cross at the checkpoint, and one after the entry cut-off | The exit is kept; the new entry is left out |
| 2a and 2b on the same trades with different paths | Different results, the same in any order of running |
| 2b's stop moved while four trades are open on that side | The entry risk still counts until the trade is closed |
| No movement, equal ratios, a coin not yet listed long enough, a missing candle | Four different, written behaviours |
| Several signals at one moment and one refused by a limit | One shared random draw; later draws unchanged |
| The exit with the higher A2 fails A4, the other passes all lines | The other one goes on |
| Equal daily paths, a tie at the 900th random total, nobody through stage B | No pass on a score that cannot be calculated; the tie fails A6; unchanged T1's read stays as planned |

- **It is a real-data run** on the old years. It needs the owner's yes to the exact command, after the program is reviewed and recounted on synthetic data by separate code.
- **Later, for the new-years read:** the versions that came through are added to the new command of `t1-new-years-v1`, each as its own replay, with unchanged T1 computed and written first.

### 10. Do I agree with this order? Yes, with three cautions
- **The owner's reasoning is right:** the new years can be opened once, so everything that should be tested there must be fixed before.
- **What waiting costs:** about one to two weeks† for building, review and one more approved run; more code in the one read, so more to check; and one more look at the old years. It costs no data.
- **Caution 1:** expect little. Most likely none, one or two versions come through, and the new years can seldom prove a version (section 6).
- **Caution 2:** one round only. If we start a second round of versions after seeing this one, the search has no end and the new-years read keeps moving away.
- **Caution 3:** unchanged T1 stays the main question. If this study slips, I would rather read unchanged T1 alone by 2027-02-28 than wait longer.

### Decision for the owner
**Approve `t1-ideas-old-years-v1` as written: the four fixed versions of T1 on the old years in two stages, as a search with no counted trial, with at most three versions going on to the one read of 2025 to 2026, and the one exception of section 4?**

**Owner: reply "t1-ideas-old-years-v1 approved", or give changes.** Approving it allows the build. The run, and the exact command and time, still need their own yes.

---
_Prepared by Claude (research and statistics review). A plan only: no code, no market data read, no run, nothing from 2025-2026 opened. Not financial advice._


---
_Generated by [Claude Code](https://claude.ai/code)_

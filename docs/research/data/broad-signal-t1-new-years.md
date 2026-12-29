<!-- claude-question:t1-new-years-v1 -->
**PROPOSED, NOT APPROVED**

## Plan `t1-new-years-v1`: one read of unchanged T1 on 4h on the new years 2025 to 2026 (for the owner to approve)

**In one line:** T1 on 4h, exactly as it was tested twice on the old years, is read once on 2025-01-01 to 2026-11-30, in the hand view, with the outcome rules fixed here. It is the only time these years can test T1 fairly.

**Third issue, 2026-12-29, before any approval.** It replaces the second issue (file sha256 `7f674a31e93905308c94073ed62fbd1e6778b9aa6dc810b0c906408abe71dc37`; posted as issuecomment-8173929466, body sha256 `040e109b0392ed3e8d8abbe7367220af67f004baec2e3e3d644f33854f111d2a`) and the first (`72496e48d3c5ae18ba75bed13a3c5b59192fdc8d9a2dd44c47390898c0f20b08`); none was decided on. **Changed after the outside reviewer's review of the second issue. The eight lines, their numbers and the three words are unchanged.** Corrected: what `NOT_SHOWN` means (section 7); how lines 4, 5, 6 and 7 are calculated exactly (section 3); the warm-up (section 2); the read is marked used before the first result is saved (section 6); a score that cannot be calculated (section 3); the chance table is called what it is (section 4); the wording on the close relative (section 8). **Changed in the second issue,** after the outside reviewer's notes and project control's reading: two lines are added (a fall of 25% from a peak, and the market comparison; section 3); the order of the coins is stated from the code (section 2); the chance table now has its model and is corrected (section 4); the rules for changed versions of T1 that may ride along are fixed here (section 6b); unchanged T1 is replayed and saved first (section 6). **It is fixed and approved before the old-years study `t1-ideas-old-years-v1` shows any result of a changed version,** so that no such result can shape these rules. Written on the owner's words "Yes, write the plan for unchanged T1 for 2025-2026 and show me first." That yes covers writing and showing. It is posted here as a proposal, on the owner's words of 2026-12-29 "Going forward, write all the plans in GitHub and ask Astra to review them". Nothing is approved, built, frozen or read.

No code, no run, no market data read, nothing from 2025 on opened. I read #516, the outside reviewer's notes, research plan and review of 2026-12-29, and the code on `dev` at `8453906ddb3f7bd4ce5e7f5facbd927406115d10`. **Every number I chose is marked †.**

### 1. What is tested
One complete rule, nothing fitted and nothing added:
- **Signal:** on 4h candles of one coin, EMA20 of the close crosses EMA50. Up is a buy, down is a sell. Both sides.
- **Stop:** 2 × ATR(14) of the 4h candles at the signal, resting at the exchange.
- **Exit:** the opposite cross, or the stop, or after 10 days (240 hours) at the latest.
- **View:** the hand view of `all-weather-plan-v2`, step 1: 08:30 to 22:30 Colombo, 1,000 USDT, 0.5% risk a trade, 2% open risk a side, at most 100% of the account in open positions, the exchange's minimums, results booked day by day.
- **Costs:** fee 5 bps and slippage 5 bps a side (3 bps for BTC and ETH), both × 1.5, and funding as it was.
- **No filter:** no volume flag, no BTC direction, no wild-market rule, no coin selection, not buys only.
- **Code:** T1 and the hand view are imported as they stand on `dev`, never copied and not changed. They are the same as in `t1-check-coins-v1` (issuecomment-8145708162).

### 2. Coins, accounts and dates
- **Coins: all 13.** The seven design coins and the six check coins. **Signals of one moment go by the order of the code:** BTC, ETH, BNB, SOL, XRP, DOGE, ADA in the first account, and AVAX, LINK, LTC, DOT, TRX, BCH in the second. Fewer coins would mean fewer trades in a window that is already short, and leaving a coin out now would be a choice made on results.
- **Two accounts, as in the two old reads†:** one account of 1,000 USDT on the seven design coins, and one of 1,000 USDT on the six check coins. Each has its own limits. **Why not one account of 13 coins:** the 2% limit would then choose between more signals, and that account has never been run. Two accounts keep the rule "unchanged" and allow a straight comparison with +1,163 and +495.
- **Dates:** 2025-01-01 00:00 UTC to 2026-11-30, 23 months. This is the closed window of the project. December 2026 is left out because the practice page and the paper record have been live since then.
- **Start:** both accounts start empty; no trade is carried in from 2024. The first signal that counts is one whose 4h candle closes at or after 2025-01-01 00:00 UTC†. **The window ends before 2026-12-01 00:00 UTC.**
- **End:** a trade is opened only if its 10-day limit ends inside the window, so the last entry is on 2026-11-20. Later signals are listed without a trade.
- **Warm-up, fixed:** each coin's files are worked through from their first row, the same start as in the two old reads (2020-06-01; DOT from 2020-08-22, AVAX from 2020-09-23), with the same code. So EMA20, EMA50 and the ATR(14) of each coin, BTC's 28-day direction and BTC's "wild or calm" label (which needs 365 daily values) carry on from the history they had in the old reads, and all are known on the first day of 2025. December 2024 alone, as the sealed-read program used it, would not be enough for the 365 values.
  - **The same start for every replay,** unchanged T1 and every version.
  - **Rows before 2025 give no trade, no result, no hour of the market comparison and no scored day.** They are already seen under T1 for every coin.
  - Before the first signal that counts, the program checks that both BTC labels, both EMAs and the ATR exist for every coin, and refuses if not. The first dates, the file hashes and the code commit stand in the freeze record.

### 3. The outcome: one of three words, fixed now
After 1.5× costs, in the hand view. "Together" means the daily results of the two accounts added up.

| # | Line | Why |
|---|---|---|
| 1 | Above zero in total, together | The owner's question: would it have earned money |
| 2 | Each account above zero | `all-weather-plan-v2`, step 5: old and new coins are judged apart |
| 3 | Above zero in at least 7† of the 13 coins | Not the work of a few coins. The same line as in the two sealed reads |
| 4 | Score of at least 1.0, together | The project's usual screening line. One score, calculated once on the 699 daily results of both accounts added, days without a result included |
| 5 | Still above zero, together, without the five† best trades | T1 lives on a few big winners. **The trades of both accounts are put in one list, and the five with the highest result after 1.5× costs are taken out once:** five in all, not five from each. Nothing is replayed without them |
| 6 | No single coin gives more than half† of the total | The largest of the 13 coin totals is compared with half of the total of both accounts. Exactly half still holds |
| 7 | Neither account ends a UTC day at or below 75% of its own highest daily value so far, starting from 1,000 | The paper record stops at 75% of its highest value. An account that fell that far would have been stopped in real life. **One such day fails the line for good,** whatever comes later; the first day and the peak before it are shown |
| 8 | Above the market comparison, together | The project's guard since the two sealed reads: did the rule add something beyond the market's own drift |

- **Line 8, exactly, as the code computes the market amount** (`broad_market.Baseline` and the hand view): for each trade, its direction (+1 buy, −1 sell) times its value at entry times the coin's average hourly move over the hours the trade was open. The average hourly move is the mean open-to-close move of the coin's 1h candles of that calendar year inside the window: 2025, and 2026 up to the window's end. **The line holds if the sum, over all trades of both accounts, of "result after 1.5× costs minus market amount" is above zero.** The six-coin report shows the same amount against the result before costs; here it is set against the result after costs, as in the sealed reads.
- **Line 8 across New Year:** a trade open over 31 December is split between the two years, each hour at its own year's average. A trade ended by a stop counts to the end of that 15-minute candle. The yearly average is known only afterwards; it is used for this comparison alone and never for a signal.
- **A score that cannot be calculated** fails line 4, and is shown as "cannot be calculated". **A bad or missing input is different:** the program refuses and gives no word.
- **`PASSED`:** all eight lines hold.
- **`ABOVE_ZERO_NOT_PROVEN`:** lines 1, 2, 3 and 7 hold, and at least one of 4, 5, 6 and 8 fails.
- **`NOT_SHOWN`:** line 1, 2, 3 or 7 fails.
- The program says the word by itself. Judged on exact values. Zero is not above zero.
- **The first issue had six lines.** Lines 7 and 8 were added before any figure of 2025 to 2026 and before any result of a changed version existed.

**Why three words and not two.** 23 months are short for this rule. On the six check coins T1 made only +15 in the 22 months from January 2023 to October 2024, and needed 31 months to come back to an earlier peak. A pass or fail bar with line 4 would fail a real T1 more than one time in two. A bar with only lines 1 to 3 would pass a worthless rule about one time in three. The middle word says honestly: it earned money, and that is not yet proof.

**What the bar does with a few big winners.** Line 5 is needed for `PASSED` only. A result that is above zero but carried by five trades gets the middle word.

### 4. How likely a good result is (an illustration, not a measurement)
**The model, so that anyone can repeat it.** The two accounts' totals over the 23 months are taken as normal and correlated.
- **Uncertainty:** from the two old reads, total divided by score: 1,163.45 ÷ 2.34 = 497 and 494.61 ÷ 1.3258 = 373 over 1,645 days. Times the square root of 699 ÷ 1,645 (0.652): **324 for the seven coins and 243 for the six.** Correlation 0.52 (the two groups' monthly T1 results). That gives 496 for both together; the outside reviewer's own estimate is 502.
- **"The edge seen on the six coins":** 0.715 USDT a trade on about 320† and 295† trades, so +229 and +211 expected. **"No edge":** zero for both.
- **The illustration uses two checks and one fixed hurdle only:** "each account above zero" and "the two together at least 496". The first column is both; the last column is "an account at or below zero"; the middle is the rest. **Lines 3, 5, 6, 7 and 8 are not in it, and the real score uses an uncertainty estimated from the data, not a fixed 496. So the chances of the three words under all eight lines are not known.** The other lines can move a result from the first column to the middle, and from the middle to the last.
- 400,000 random draws from this model give:

| If T1 really has | both checks and the hurdle | both accounts above zero, hurdle missed | an account at or below zero |
|---|---|---|---|
| the edge seen on the six check coins | 45 in 100 | 22 in 100 | 33 in 100 |
| no edge at all | 15 in 100 | 18 in 100 | 66 in 100 |

- **Corrected against the first issue,** which said "about 1 in 3" for every word with the edge, and "1 in 14, 1 in 4, 2 in 3" without. Those were judgements. In the illustration, luck alone clears both checks and the hurdle about 1 time in 7. The outside reviewer and project control each repeated the table and got the same figures.
- **So no word is proof.** In this illustration a good result is about three times as frequent with the edge as without. That is not the chance that T1 has an edge.
- **My own expectation:** `NOT_SHOWN` is the most likely single word. These years were a falling and choppy market for most coins, and the close relative lost in them (section 8).

### 5. Shown beside, fixed before the read, deciding nothing
All from the same trade, signal and day lists, for both accounts together and for each account:
- each coin; 2025 and 2026 apart; each month;
- buys and sells apart, in total and by year, with trades and USDT per trade;
- by BTC's 28-day direction (`up`, `sideways`, `down`) for buys and for sells: six cells;
- wild and calm markets, as the program labels them;
- how trades ended: stop, opposite cross, 10-day limit;
- the ten best trades; the total without the best five and without the best ten;
- the largest fall, the longest wait for a new high, and the longest losing run;
- stops that lost more than 5 USDT, the worst one, and stops outside his hours;
- the result at 1× costs and before costs, split into fees and slippage, and funding;
- the comparison with the market for each account by itself (line 8 judges the two together; one account can be below it while both earn money);
- the buys of BTC, ETH, BNB, SOL and XRP from 2025-05-12 on, to set beside the close relative;
- skip reasons, the largest total position, and the all-hours view.

**Two fixed descriptions with a word, as in `six-coin-splits-v1`.** They decide nothing and change no word of section 3.

| Idea | Supported if both hold |
|---|---|
| "T1 loses in wild markets" | Trades entered in a `wild` market are below zero in total, and their result per trade is below that of trades entered in a `calm` market |
| "T1 loses against BTC's direction" | Buys with BTC `down` and sells with BTC `up`, taken together, are below zero in total, and their result per trade is below that of buys with BTC `up` and sells with BTC `down` taken together |

- Each gets "Supports it" or "Does not support it", on the trades of both accounts in one list. Trades labelled "not known" are left out of the wild-market comparison only, and trades with BTC `sideways` or "not known" out of the direction comparison only; they are shown apart. If one side of a comparison has no trade, no word is given.
- **Why they are here:** both ideas were seen on all 13 coins in the old years, so the old years cannot test them. This is the one fair look at them on new years, and it costs nothing extra. Both are EXPLORATORY under statistics rules v3: neither can produce a pass or a filter.

### 6. One read, one counted trial
- Three steps as in the sealed-read program: the file check (no price), the freeze record (code commit, data hashes, this text's sha256, posted on #516 before the read), and the read.
- **Read once.** A self-check on synthetic data, labelled synthetic, comes before any data file is opened.
- **The read is marked as used, for good, before the first result, list or figure is saved or shown.** From that mark on nothing opens a repeat: not a crash, not a fault in a version, not a missing output. What was completed and is whole is released; what is missing is recorded as missing. **Only a run that broke off before that mark, with nothing saved or shown, may be repeated under the same freeze record;** if that cannot be established, there is no repeat.
- **After this read, T1 on these years counts as read for every program,** under any name: by its mark, its ledger row and the exposure log.
- **One counted trial for unchanged T1,** entered in the ledger after the read, whatever the word, and one for each changed version that rides along (section 6b). Counted trials are 70 once the two six-coin rows are in; this read makes it 71 to 74 of 100.
- **Unchanged T1 is replayed first, alone, and its lists and result are saved before any version runs.** A fault in a version never changes T1's word and never allows a second read. No result is shown to anyone until every replay has ended or its fault is recorded.
- **Approving this text commits to the one read, whatever the paper record or anything else shows meanwhile.** Still decided later: the build, its review and merge, and the owner's yes to the exact command and time.
- **If the read has not been run by 2027-02-28†,** that is recorded on #516 with its reason, and a later read needs a new text.
- **Nothing is tuned afterwards.** After the read, these years are seen for T1 and for every variant of it.

### 6b. Changed versions of T1 that may ride along
The study `t1-ideas-old-years-v1` may bring none, one, two or three changed versions through its two stages. Its rules are its own text. What happens to them here is fixed now:
- **Each version that came through is one more full replay in this same read,** in the same two accounts, named in the freeze record. Each is one counted trial.
- **Unchanged T1 stays the main test.** A version cannot change, rescue or replace its word.
- **A version gets two words.** Its own word by the eight lines above, with a score of at least 1.5† in place of 1.0 in line 4. And against unchanged T1: "Better" if its total is above T1's in each account and the score of the daily difference, on both accounts added, is at least 1.5†; "Same direction, not proven" if its total is above T1's in each account and that score is lower; "Not better" otherwise.
- **A version with a 30-day limit** has its last entry on 2026-10-31 and is compared with unchanged T1 cut at the same last entry date. Unchanged T1's own word uses its full rule.
- **A version can be proposed for a paper line only if its own word is `PASSED` and it is "Better".** Losing less than T1 is not enough. "Better" means it cleared a rough screen, not that it is proven the better rule.
- **All versions that came through go in together, or none does.** If one of them is not built, reviewed and recounted on synthetic data by the day the owner gives his yes to the exact read command, and at the latest by 2027-02-28† Colombo time, that is recorded with its reason before anything of 2025 to 2026 is opened, and unchanged T1 is read alone. Nobody may leave out one version by choice.
- **If no version comes through, or the study is not run by the time of the read,** unchanged T1 is read alone, exactly as written here.
- **The chances (an illustration, not a measurement).** More candidates mean more chances that one is called `PASSED` by luck. I give no figure for that: it depends on how the versions move with each other, which is not known. That is the reason for 1.5. For "Better": with a version's difference against T1 taken as normal, of the same size in both accounts and correlated 0.5†, luck alone gives "Better" about 7 times in 100. A version with a real gain worth a score of 1.5 over the old 54 months is expected at about 1.0 over 23 months and is called "Better" about 30 times in 100; with half that gain, about 16 in 100. **So 23 months can warn us off a version and can seldom prove one.**

### 7. What each word means
- **`PASSED`:** both accounts earned money and all eight lines held. **It allows nothing by itself.** T1 stays on paper. Any step with real money needs its own text and the owner's own yes, and live trading stays off until he changes that rule himself.
- **`ABOVE_ZERO_NOT_PROVEN`:** lines 1, 2, 3 and 7 held and at least one other line did not. T1 earned money in these years, and that is not shown to be more than luck. T1 stays on paper.
- **`NOT_SHOWN`:** line 1, 2, 3 or 7 failed. **Both accounts may still have earned money:** for example with only six of 13 coins above zero, or after a fall to 75% of a peak that was later made up. T1 is not proposed for any step with real money. **It does not prove that T1 never works:** T1 has had stretches this long before.
- **With every word, the report names each line that failed and the total of each account.**
- **No word says anything about real fills by hand, about the future, or about proof.**
- **In every case** the paper record `hand-paper-record-v1` is not changed. **It judges its group of three (T1, R2 and T3) together and cannot judge T1 alone;** T1's own new days are shown there as a line. A judgement of T1 alone on new days would need its own text.

### 8. What is already known about 2025 to 2026 (exposure statement)
**T1 on 4h has never been read on these years,** on any coin, as far as the ledger and the exposure log show. But the years are not untouched:

| Earlier read of 2025 to 2026 | Coins | What it showed |
|---|---|---|
| **The close relative** `ema-trend-atr-stop` v1 (ledger row 1, issuecomment-7172876701): the same cross and 2× ATR stop, **buys only, spot, no 10-day limit**, 2025-05-12 to 2026-11-25 | BTC, ETH, BNB, SOL, XRP | 159 trades, 25% won, −10.8% in total, while holding the coins lost 44.9%. `FAIL` |
| The two sealed reads (issuecomment-8139854538), 2025-01 to 2026-11 | all 13 | M6's buys −361, `BOOK L` −368. Two crash days: 2025-01-13 and 2025-10-10. Neither rule was T1 |
| The six intraday rules (trials 19 to 24), 2026-06-05 to 2026-12-04 | all 13 | all failed |
| The volatility-target trend rules on daily candles (28 to 31), to 2026-12-04 | BTC, ETH | read |
| Practice signals and their targets (54 to 56, 68), 2025-01 to 2026-11 | ten coins, among them AVAX and LINK | read, by coin |
| Order-flow scores (57 to 67), to 2025-06-30 | BTC, ETH, SOL, BNB, XRP, DOGE | read on development |
| The spot tournament's later window, 2025-05-12 to 2026-11-25 | not verified for which coins | no figure posted; treated as read |

- **What this means for T1:** a related buys-only spot rule lost 10.8% on five of the seven design coins from 2025-05-12 to 2026-11-25. What the futures rule did there is not known, and the relative cannot settle it. Its sells have never been read on these years. Its buys on the other eight coins, and everything before May 2025, have not been read.
- **It is generally known that the market fell** in this period. That is known to everyone and cannot be unseen.
- **The choice to test T1 was made on the old years:** the seven design coins (+1,163, found by search) and the six check coins (+494.61, `PASSED`, issuecomment-8172553861). It was not made on any figure from 2025 to 2026.
- **Known since the six-coin read,** besides its result: the volume lead failed; T1's ten best trades are all buys that reached 10 days; −158.44 without them; T1 by side and BTC's direction, and in wild and calm markets, on both groups of coins (exposure log, fifteenth issue; the outside reviewer's notes of 2026-12-29).
- This text is written after all of the above and before any read.

### 9. What is used up, and what stays
- **Used up by this read:** 2025-01 to 2026-11 on all 13 coins, for T1 and for every variant of T1: a BTC-direction rule, a wild-market rule, other exits, coin selection. Chosen after this read, any of them is a search on seen data. That is why up to three versions, fixed beforehand, may ride along (section 6b).
- **What stays for a variant:** new days only. That is the paper record, and any later record on new days with its own text.
- **Considered and not proposed:** reading only one group of coins now and keeping the other for a variant. Both groups share the same days, so the second would be a weak test, and the first would have half the trades.

### 10. Read now, or wait?
- **Waiting for more new days** adds little: one more month exists, and it is the month the paper record already covers.
- **Waiting for the paper record** means waiting until the end of 2028 for its judgement. This read gives an answer about 23 real months now.
- **The cost of reading now** is section 9: the new years are spent on T1. Unchanged T1 is the right thing to spend them on, because it is the only rule that passed a test fixed beforehand, and a variant picked from the old years would carry more luck.
- **The owner's order, which I support:** the old-years study of four changed versions comes first, so that the best of them can be tested in this same read. It costs about one to two weeks† and no data.
- **My recommendation: read once, soon after the study and the program are done and reviewed, and do not look at the paper record's T1 line to decide when.** If the study slips, read unchanged T1 alone before 2027-02-28.

### 11. The program (for Lane R, after approval)
The project rule says new years are read only by the sealed-read program. That program has no hand view and does not know T1. **This text asks for one new command with the same guards,** and nothing else:
- the hand view and T1 as imported for `t1-check-coins-v1`, with the date limits of the sealed window in place of "refuse every row from 2025 on";
- the file check, the freeze record and the one read of the sealed-read program, with its own mark so that it blocks no other read and is blocked by none;
- two accounts, the eight lines and three words of section 3, the figures of section 5, and the written trade, signal and day lists;
- unchanged T1 computed and saved first; then each version of section 6b as its own replay with its own stored trades;
- every row after 2026-11-30 refused; rows before 2025 used only as section 2 says;
- a self-check on synthetic data, and a recount by separate code on synthetic data before the real read, and from the saved lists after it.

No existing program, verdict, text or mark is changed. The folder of the sealed reads on the owner's computer is not deleted or edited by anyone; the new command adds its own mark as the program does.

### Decision for the owner
**Approve `t1-new-years-v1` as written: one read of unchanged T1 on 4h on all 13 coins for 2025-01-01 to 2026-11-30, in the hand view, in two accounts, with the eight lines and three words, with the rules of section 6b for up to three changed versions, as one counted trial for T1 and one for each version, by a new command with the sealed-read program's guards?**

**Owner: reply "t1-new-years-v1 approved", or give changes.** Approving it commits to the one read (section 6). The build, and the exact command and time of the run, still need their own yes.

---
_Prepared by Claude (research and statistics review). A plan only: no code, no market data read, no run, nothing from 2025-2026 opened. Not financial advice._


---
_Generated by [Claude Code](https://claude.ai/code)_

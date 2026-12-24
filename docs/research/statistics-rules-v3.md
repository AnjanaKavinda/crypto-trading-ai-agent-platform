<!-- Copied verbatim from `claude-note:statistics-rules-v3` on #516 (https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-8023001411), as updated 2026-12-24T09:50:16Z. The comment is the record; if it is updated, this file is updated to match. -->

<!-- claude-note:statistics-rules-v3 -->
## Statistics rules v3: the standing rules for new studies

> **Updated 2026-12-24, fifth issue.** Records three settled facts: order-book ideas skip the first check on four conditions, with an early stop at six months, and my three rule details are confirmed (owner-answer:order-book-route-and-rules, issuecomment-8025271396); the seventh design coin is ADAUSDT (issuecomment-8028076016). Lines changed in this issue are marked **[fifth issue]**. No level, verdict or frozen text changes.
>
> **Updated 2026-12-24, fourth issue.** Follows owner-answer:plan-review-approved (issuecomment-8024288656) and the independent review of the plan: the first check is judged at 0.5% (p at or below 0.005) and carries no 5% guarantee of its own; the screening rule for unclear dependence, the bootstrap p-value, open trades at a period's end, the daily account value, the never-swept coins, the correlation line, the forward places and rule 6's data source are corrected. Lines changed in this issue are marked **[fourth issue]**.
>
> **Updated 2026-12-24, third issue.** The forward test now follows owner-answer:forward-test-level (issuecomment-8023404679): judged at 1% (5% ÷ 5), at most five forward tests, two years, one judging date, early stop for a poor result only, never an early pass. The four readings are marked confirmed (issuecomment-8023125540 and issuecomment-8023344486). Lines changed in this issue are marked **[third issue]**. The first stage stays at 5% ÷ 100 and N stays at 100.
>
> **Updated 2026-12-24, second issue.** The coin roles in rules 2 and 3 now follow owner-answer:design-coins-expanded (issuecomment-8023035684): design on seven coins, check once on the other six. Rule 1's clustering line is replaced by a measured guide, and rule 6 (the seventh coin) is new. Every changed line is marked **[updated]**. Nothing else changed. "Check" and "validation" name the same stage.

**These rules apply to every study pre-registered from 2026-12-24.** They add to the V2 framework (pre-registration, freeze before results, verdict labels, block bootstrap, costs at 1× and 1.5×, fail closed); they replace it only where they say so. Approved in owner-answer:signal-engine-investigation-approved (issuecomment-8022669934), decision 4.

**Frozen pre-registrations keep the N and the rules in their own text:** the Fear & Greed study (5% ÷ 67), the runners study (5% ÷ 70, closed), the L2 free pilot, the gold forward tests. A draft that was never approved, such as the paused optimisation study, would be re-issued under these rules.

**Every number I chose is marked †.** **[third issue]** The four readings listed at the end are confirmed by the owner.

### Rule 1. Power is stated before any data is read
Each plan states the smallest effect worth finding and whether the available data can detect it, for each question the study asks. Detection chance 80%†; z(80%) = 0.842.

| Question | Unit | Size needed |
|---|---|---|
| **A. Does it make money per trade?** | net R per trade | n = ((zα + 0.842) × σ ÷ δ)², where δ is the smallest edge worth finding and σ the spread of trade results |
| **B. Does a filter help?** | the gap between kept and dropped trades | detectable gap = (zα + 0.842) × σ × √(1 ÷ n₁ + 1 ÷ n₂), with n₁ kept and n₂ dropped |
| **C. Does the account grow?** | daily net return of the whole book | annualised Sharpe needed = (zα + 0.842) ÷ √years |

- **[fourth issue]** **zα** is 1.645 for a plain 5% test, **2.576 at the first check** (0.5%, rule 4) and **2.326 at the forward test** (1%, rule 3).
- **[fourth issue]** **At the first check (0.5%):** question A needs about 1,680 trades for 0.10R with σ = 1.2R. Question C needs a Sharpe of about 2.5 over the 1.9-year check window. **At the forward test (1%):** question C needs a Sharpe of about 2.2 over two years. These are planning figures for an 80% chance under simple assumptions, not the chance that a given strategy passes: the other hurdles, the screen and the five places are not in them.
- **[updated] Trades are not independent, and the loss grows with the number of trades per week.** Until it is measured on the study's own daily results, each plan uses: **factor = 1 + (trades per week − 1) × 0.03†**, and effective trades = trades ÷ factor. The 0.03 comes from the targets report (issuecomment-7977114168): its week-resampled bounds against its plain ranges give a variance factor of 1.8 to 2.3 at about 36 trades a week, which is a within-week correlation of about 0.02 to 0.03. It was measured on differences between target rules, not on profit per trade, so it is a guide.
- **[fourth issue]** **What that gives on v1's posted entry counts, 2022–2024, at the first-check level:** BTC + ETH, 1,411 trades, factor about 1.2, an average gain of about 0.12R detectable four times in five. The six fixed design coins, 4,337 trades, factor about 1.8, about 0.08R. Adding coins helps, but each one adds less than the one before. These counts are for sweep signals on the design years; every study recomputes them for its own stage, days and rule.
- **σ comes from posted results** of the nearest earlier study, and depends on the exit rule.
- **A filter that separates is not a strategy that pays.** A study on a filter answers B and A; passing B alone is `SEPARATES_ONLY`.
- **A study that cannot reach its stated effect is labelled EXPLORATORY before it runs.** It cannot produce a pass.

### Rule 2. Screening: a 10% false-discovery rate, on one joint resampling
- **The list is fixed first.** Every variant to be screened is written in the plan, numbered, before any outcome is read. m is the length of the list.
- **[fifth issue]** **Coins and years.** Screening uses the **design coins** only: BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, XRPUSDT, DOGEUSDT and ADAUSDT (the seventh, fixed by rule 6). The **design years** are 2022-01-01 → 2024-12-31, with walk-forward folds (train 2022, test 2023; train 2022–2023, test 2024).
- **[updated] What is judged.** A variant with something fitted is judged on the folds' test years only, pooled. A variant with nothing fitted is judged on all three design years, and the folds are its year-by-year report.
- **Anything fitted is fitted inside the fold,** on its training years. If the choice among settings is made on the judged years, each setting is its own variant in the list.
- **The unit is the calendar day.** For each variant, one series of the book's net result per UTC day, across all its coins. A trade's result is booked on its exit day†. **Days with no trade are zeros and stay in the series.**
- **[fourth issue]** **Period boundaries: no trade is dropped.** Each period closes to new entries one maximum holding period before its last day, so every trade entered in a period also ends in it. A rule with no maximum holding period closes any position still open at the period's last price, with costs. The plan states which applies. A trade belongs to the period of its entry day. **[fifth issue]** Confirmed by the owner (issuecomment-8025271396).
- **[fourth issue]** **A second series is reported beside it: the daily account value,** with open positions valued at each UTC day's close and with fees and funding. The drawdown limit is measured on that series. The test series stays the exit-day series (reading 3).
- **[fourth issue]** **A day with missing data is not an idle day.** It is flagged as missing for that coin and listed; it is not entered as zero without the flag.
- **One joint resampling.** Stationary block bootstrap, mean block 10† days, at least 20,000† resamples, fixed seed. **The same resampled days are applied to every variant**, so the links between variants are kept. Idle days stay in.
- **[fourth issue]** **The p-value, defined once and used at every stage.** Resample the series of daily results as it is; nothing is centred beforehand. Let m be the observed mean and m* the mean of one resample. **p = (1 + the number of resamples with m* − m ≥ m) ÷ (resamples + 1).** The subtraction of m inside that count is the only centring. A series that has already had its mean removed is never fed in.
- **[fourth issue]** **This p-value decides.** The percentile lower bound of the V2 code is a different calculation; it is reported beside the p-value and decides nothing in a new study.
- **[fourth issue]** **Before first use the code is checked on made-up series with no edge,** labelled synthetic: at a 5% level it must pass between 3%† and 7%† of 2,000† such series that have day-to-day dependence.
- **The pass rule,** at q = 10%: sort the p-values. A variant passes if its p is at or below k × q ÷ (m × c), where k is the largest rank that meets this.
  - **[fourth issue]** **BY is the default: c = 1 + 1/2 + … + 1/m.** It holds whatever the links between variants. **[fifth issue]** Confirmed by the owner (issuecomment-8025271396).
  - **[fourth issue]** **BH, c = 1, only when both hold:** the plan gives a reason why no two variants should move against each other, and on the screening data every pair of variants' daily result series has a correlation of zero or above. If any pair is below zero, or the reason is missing, BY applies. Trading in the same direction is not, by itself, a reason.
  - **[fourth issue]** **When it is unclear, BY.** A list that holds opposing variants (a long and a short version, a filter and its complement, fade against follow) is always BY.
  - **[fourth issue]** The cost of BY: with six variants the first one to pass needs about 1,580 independent trades for a 0.10R edge, against about 1,270 under BH.
- **What 10% means.** Among the variants that pass, about one in ten is expected to be false, on average over many screens and under the rule's assumptions; it is not a promise about any one screen. If no idea is real, about one screening study in ten still sends something forward. Screening is a filter, not evidence.
- **The deflated Sharpe ratio is reported beside each variant, as information.** Its trial count is m.
- **A screening log.** Every variant, its p-value, rank and result is posted with the report, pass or fail. Nothing screened is left unrecorded.
- **Screening data never confirm.** No coin-and-date read in screening is part of a later confirmation sample for that study.

### Rule 3. A validation pass only opens the forward test
- **[fifth issue]** **The check coins are AVAXUSDT, LINKUSDT, LTCUSDT, DOTUSDT, TRXUSDT and BCHUSDT:** the six of the seven candidates that rule 6 did not pick. Gold is not a check coin; its own forward test continues.
- **[updated] The check window is 2025-01-01 → 2026-11-30,** fixed for the programme. It lies after the design years and ends before the live practice record began.
- **[updated] The chosen rule is tested there once.** One read per candidate, logged in the data-exposure log.
- **[fifth issue]** **Not all check coins are equally fresh.** LTC, DOT, TRX and BCH have never had a sweep signal computed; all four remain check coins, since the seventh design coin is ADA. AVAX and LINK have had their sweep-baseline outcomes read for the whole check window, with per-coin tables. The verdict is computed on all six pooled; a study built on sweep signals also shows the four never-swept check coins on their own, as a description.
- **[updated] Costs on the check coins:** 5 bps fee and 5 bps assumed slippage a side, as for every coin other than BTC and ETH. The slippage is unmeasured; our recorder does not cover these coins.
- **[fourth issue]** **A study that needs book depth cannot use this split as it stands.** The only validated book data are Binance's archived totals within ±1% of price, for BTC, ETH, SOL, BNB, XRP, DOGE and XAU. That is not level-by-level depth and it is not our recorder. **[corrected 2026-12-24]** Our recorder holds level-by-level data on USD-M for BTC and ETH from 2026-12-10 and for SOL and BNB from 2026-12-24 07:15 UTC (issuecomment-8024957215); SOL and BNB are recorded, not examined. None of the check coins has either. Such a study must fix its own coins and dates in its plan, with the owner's approval. Trade-level features on the check coins need a data-quality check first, with no outcome read.
- **Check coins never choose a rule.** The rules, code commit and data hashes are frozen, and the freeze sha256 is posted, before any validation-coin outcome is read.
- **[fourth issue]** **The check test** uses the same calendar-day series, resampling and p-value as rule 2, pooled across the check coins by day. **It passes if p is at or below 0.005** and the V2 hurdles are met: sample, net above zero at 1× and 1.5×, Sharpe, drawdown.
- **[fourth issue]** **The design and check windows share no dates,** so there is no same-day correlation between them to report, and the earlier line asking for one is withdrawn. What the check shares with the design is the market, not the days. After the check verdict is posted, the design coins' results over the check window may be shown as a description; they never choose or rescue a rule, and the look is logged.
- **The verdict of a validation pass is PASS_TO_FORWARD.** It allows a pre-registered forward test and nothing else: no live use, no paper size, no claim of an edge.
- **The forward test is prospective out-of-sample evidence.** It is unseen. It is not free of the market mood it happens to fall in.

**The forward test, the second stage** **[third issue]**
- **[fourth issue]** **Level: 1%, one-sided (5% ÷ 5).** **It passes if p is at or below 0.01**, on the same calendar-day series, resampling and p-value as rule 2, with 200,000† resamples. The V2 hurdles stay: net above zero at 1× and 1.5× costs, and the sample, Sharpe and drawdown limits its pre-registration states.
- **[third issue]** **At most five forward tests in the programme.** A forward test uses one of the five when its pre-registration is frozen, whatever its result and even if it is stopped early. A sixth needs a new budget from the owner first.
- **[fourth issue]** **Who gets a place when more qualify than places remain.** Within one study, in the order its plan lists its candidates, written before any data is read. Between studies, in the order their first-check verdicts were posted. A place cannot be held in reserve, swapped or handed to another candidate. A candidate that qualifies when no place is left is recorded as "qualified, no place" and waits for a new budget. **[fifth issue]** Confirmed by the owner (issuecomment-8025271396).
- **[fourth issue]** **A register of forward tests is kept,** separate from the trial count: each start, its freeze sha256, its judging date and its outcome.
- **[third issue]** **It runs two years,** from the first UTC day after its freeze sha256 is posted.
- **[fourth issue]** **Its coins are named in the study's plan before the first check** and are not swapped afterwards. They are the markets the rule is meant to be used on.
- **[third issue]** **One judging date,** fixed in its pre-registration. The verdict is computed once, on that date.
- **[third issue]** **It may be stopped early for a poor result only.** The stopping rule is written in the pre-registration before the test starts, for example a result at or below zero after twelve months†. A test stopped early ends as a fail.
- **[third issue]** **It is never passed early for a good result.** Looking at the running result is allowed; judging it before the date is not.
- **[fourth issue]** **What the two levels give together:** even if the first check let through nothing but luck, five forward tests at 1% keep the chance of any false pass at or under 5%. This holds only because the forward data arrive after the rule is frozen, the test has one judging date and no early pass, and every start is counted.

**The order-book exception** **[fifth issue]**
- **[fifth issue]** **An idea that needs level-by-level order-book data goes from design straight to a forward test, without a first check** (owner-answer:order-book-route-and-rules, issuecomment-8025271396). The reason: such data exist only from 2026-12-10, the fixed check window ends before that, and a first check cut from a few months of recording could confirm only an enormous edge.
- **[fifth issue]** **Four conditions, all required:**
  1. One candidate only in this round: iceberg-like refills with a 15-minute reversal.
  2. The rule, costs and delay are frozen before any design outcome beyond counts and data quality is read, except items the plan lists as fitted.
  3. The forward test carries a written early stop.
  4. It uses one of the five forward places.
- **[fifth issue]** **The early stop is at six months:** a net result at or below zero after six months stops the test, and it ends as a fail. The exact text goes in the plan. (At 90 days such a stop would end a true Sharpe-2 rule about 16% of the time; at six months about 8%.)
- **[fifth issue]** **Everything else about the forward test is unchanged:** 1%, two years, one judging date, never passed early.
- **[fifth issue]** **One counted trial.** The candidate counts toward N when its forward test is frozen, since it has no first check to be counted at.
- **[fifth issue]** **Its coins and dates are fixed in its own plan,** with the owner's approval. The seven design coins and six check coins above do not apply to it.
- **[fifth issue]** **No trading study is approved by this exception.** The go or stop date is 2027-03-15; if no forward test has started by 2027-06-30 the round ends.

### Rule 4. The first check at 0.5%, and N = 100 as the cap **[fourth issue]**
- **[fourth issue]** **Every first check of a new study is judged at 0.5%, one-sided: it passes if p is at or below 0.005.** This level is fixed now, before any study uses it, and is not changed because an idea narrowly missed.
- **[fourth issue]** **The first check has no 5% guarantee of its own across all checks.** With 33 checks at 0.5%, the chance that at least one no-edge idea passes is up to 16.5% even if the check works exactly as stated, and more if it is weaker. A first-check pass means "worth testing on future data" and nothing more. The programme's protection against a false pass is the forward stage.
- **[fourth issue]** **N = 100 is the cap on counted trials, not a divisor.** When the ledger's count reaches 100, no new check is approved until the owner sets a new budget.
- **[fourth issue]** **Resamples:** 200,000† for a first check and for a forward test; at least 20,000† for screening.
- **[fourth issue]** **Where the count stands:** 64 counted trials in the ledger (67 rows, PR #823 merged); 65 with the runners row; 67 once the Fear & Greed study's two trials exist. That leaves 33.
- **[fourth issue]** **What the cap buys:** a limit on how many ideas can be tried before the owner looks again. It no longer sets the level.
- **Each pre-registration states** how many counted trials it can add at most. If that could take the count past 100, the owner sets the new budget before approving it.

### Rule 5. How a study's own trials are counted
| What | Counted toward N | Where it is recorded |
|---|---|---|
| A candidate that receives a confirmation test (validation coins, or a sealed or unread window) | **Yes, one each,** when the test is run, pass or fail | A ledger row with its verdict |
| That candidate's later forward test | **[third issue]** No; it is the second stage of the same trial, judged at 1%, and it uses one of the programme's five forward tests | A non-counting ledger row linked to the first |
| A variant that stops at screening | **No** | The screening log |
| A study that ends at screening with no survivor | No | The screening log, plus one non-counting ledger row so the ledger still lists every study |
| Settings tried inside a recipe | No; but each is a variant in the screening list unless it is fitted inside the folds (rule 2) | The screening log |
| Information-only analysis (counts, descriptions, pilots) | No | The data-exposure log; it may not be cited as evidence |
| A test that could not run for lack of data (`UNAVAILABLE`) | As the ledger does now | A ledger row |

- **One candidate is one complete rule:** signal, entry, stop, exit, sizing and costs together. Changing any of them makes another candidate.
- **[fourth issue]** **A pass needs both stages.** PASS_TO_FORWARD on the check coins at 0.5%, then the forward test at 1%.

### Rule 6. The seventh design coin **[updated: new]**
- **[fifth issue]** **Result: ADAUSDT** (issuecomment-8028076016), from the posted table (issuecomment-8026959637). Median daily traded value 275.3 million USDT, ahead of AVAX at 264.9 million. All seven coins were eligible and there was no tie. The check coins are AVAX, LINK, LTC, DOT, TRX and BCH. The pick holds for the whole programme.
- **The rule:** among ADAUSDT, AVAXUSDT, LINKUSDT, LTCUSDT, DOTUSDT, TRXUSDT and BCHUSDT, the coin with the **highest median daily traded value in USDT over 2022-01-01 → 2024-12-31** on the Binance USD-M perpetual. The other six are the check coins.
- **[fourth issue]** **The figure:** the quote-volume field of Binance's public, keyless monthly 1d kline archive for the seven coins, 2022-01 to 2024-12: 252 files, each checked against its `.CHECKSUM`, downloaded into a new folder (approved in issuecomment-8024288656, item 3). One value per UTC day, 1,096 days. The median of those values. Only the open time and the quote-volume field are read.
- **[fourth issue]** **A day is invalid** if its row is absent, duplicated or off the daily grid, or if its quote volume is not a finite number of zero or more. A coin with invalid days is reported with its count, and the number of zero-volume days is shown. It stays eligible if at least 1,090† days are valid; otherwise it is left out and the report says so.
- **A tie** is broken by the higher median over 2024 alone, then by alphabetical order.
- **Who measures it:** Lane R writes a read-only script; the operator runs it once; the report gives the seven medians, the days used, the data manifest hash and the code commit. I check the table and post the result. Nobody chooses.
- **Nothing else may be computed or shown:** no price, return, volatility, signal or result. Past results are never used.
- **[fifth issue]** **The pick is made once and holds for the whole programme.** It has been made; the seven candidates may now be read by studies in their roles.

### What does not change
- No verdict, freeze record or ledger row. No past study is re-judged under these rules.
- The 10% cost cap, the costs of past studies and the signal engine rules.
- "No second version from holdout results."

### The four readings, confirmed by the owner **[third issue]**
1. **Confirmed (issuecomment-8023125540).** Screened variants do not count toward N; only candidates sent to a confirmation test do. Every screened variant is still logged. Rows 57–67 stay counted.
2. **Confirmed (issuecomment-8023125540), level replaced (issuecomment-8023404679).** The forward test is the second stage of the same counted trial, not a new trial. It is judged at 1%, not at 0.05%.
3. **Confirmed (issuecomment-8023125540).** A trade's result is booked on its exit day in the calendar-day series.
4. **Confirmed (issuecomment-8023344486).** The check window is fixed at 2025-01-01 → 2026-11-30 for every study, and a variant with nothing fitted is judged on all three design years.

---
_Prepared by Claude (research and statistics review). Rules text only: no code, no data read, no run. Nothing here is an owner approval beyond the recorded decision 4._

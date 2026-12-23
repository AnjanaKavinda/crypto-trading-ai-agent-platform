# `practice-signal-runners-v1`: pre-registration (approved)

Approved **as written** by the owner on 2026-12-23: [`owner-answer:signal-runners-prereg`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7978500989), answering [`claude-question:signal-runners-prereg`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7978287320). The text below is that comment, unchanged. Under it: how the build reads the points the text leaves open.

Research only: no order path, no key, no account. Signals stay "Practice — not validated".

---

<!-- claude-question:signal-runners-prereg -->
## Pre-registration: `practice-signal-runners-v1` (approved by the owner as written, 2026-12-23)

**Status: APPROVED TEXT, as written; see `owner-answer:signal-runners-prereg`. This comment is now fixed. The build may start; no data had been read and nothing run when it was approved.** Basis: `owner-answer:runners-study-and-v2` (issuecomment-7978266793) and the design in issuecomment-7977955398. Research only; no order path. **Every number I chose is marked †.** No data was read to choose any of them.

### Plain-words summary for the owner
- **The question:** can the trades that run to the far target be told apart **when the signal appears**? If so, taking only those could be profitable, although the signals as a whole lose a little.
- **The danger:** with eight features and three years of past trades, something will look good by luck. So the rules are strict.
- **Four steps:** (1) look freely at 2022–2024; (2) build **one** score from at most two features by a recipe fixed here; (3) check it once on 2025–2026, which has been seen before and can only **stop** the study; (4) test it once on market data that **does not exist yet**.
- **Timeline:** steps 1 to 3 take days. Step 4 needs 400 selected trades, about **10 months**, and anywhere from 6 to 18.
- **What to expect:** most likely no feature qualifies, or the 2025–2026 check stops it. That still settles the question cheaply. A small real edge would end as "too little data" at 400 trades.
- **One counted trial.** Part 2 (what happens after a level is reached, and the time limit) is description only.
- **One thing that follows from your v2 choice.** The desk now uses rule C's near targets. A "runner" only exists with the far v1 target, so this study replays the signals with **v1's targets** in the research code. If it passes, using it would mean going back to far targets for the selected trades. That would be your decision then.

### 1. Signals and outcomes
- **Exactly the `practice-signal-targets-v1` machinery:** v1 signals (S1, S2, S3; 15m, 1h, 4h), v1's entry, stop, **v1's target**, cancel rules, 24-candle time exit, cost rule, market-order costs (0.16% / 0.20% round trip), worse-case fills, and the gap rules approved for that study. The signal list and each trade's R after costs come from that code, unchanged.
- **Coins:** the ten of practice signals v1. XAUUSDT has no 2022–2024 data; it takes no part in building the score and is included in steps 3 and 4.
- **Runner:** an entered trade closed at the v1 target. **The deciding measure is average R after costs;** the runner share is reported beside it.

### 2. The eight features (fixed; each known at the setup candle's close)
| # | Feature | Bins |
|---|---|---|
| 1 | Higher-timeframe trend | v1's Trend point earned / not (4h trend with the trade and 1D not against, as v1 section 7) |
| 2 | Bitcoin's direction | on the last closed BTCUSDT 4h candle, close above its EMA 50† and the trade is long, or below and short: agrees / does not. Computed the same way for every coin |
| 3 | Volatility regime | ATR14 of the signal's timeframe ÷ close, ranked among the same figure for the 200† candles before: top third† / not |
| 4 | Path to the target | in-the-way levels on the signal: none / one / two or more |
| 5 | Setup-candle delta | v1's second order-flow point for the setup earned / not (for S2: delta share at least +0.05) |
| 6 | Funding | the last funding rate settled before the close is negative for a long or positive for a short (the crowd is on the other side) / otherwise |
| 7 | Session | UTC hour of the setup candle's close: 00–08 / 08–13 / 13–21 / 21–24† |
| 8 | Group size | other coins with a v1 signal created at the same close, same timeframe and same direction†: none / one or two / three or more† |

Not included, by the owner's decision: the Fear & Greed Index (its own study) and open interest.

### 3. Step 1: exploration (2022-01-01 → 2024-12-31; information only)
For each feature and bin, per year and overall: entered trades, runner share, stop share, time-out share, average R after costs with a plain 95% range. No test and no verdict. This is the answer to "what distinguishes runners", as a description.

### 4. Step 2: one score, by this recipe
1. **A feature qualifies** if, on development: its best bin's average R exceeds its worst bin's by at least **0.05†R**; the best bin beats the worst in at least **two of the three years†**; and both bins hold at least **300†** entered trades.
2. **Order** the qualifying features by that difference, largest first (ties: the lower number).
3. **The score:** a trade is **selected** when it is in the best bin of the first two† features. If only one qualifies, that one alone. If the two together select fewer than **10†%** of development trades, the first alone is used.
4. **If none qualifies, the study stops:** NOT_SHOWN, "nothing separates on development".
5. **Freeze:** the chosen features and bins, the code commit and this text's hash; the sha256 is posted before step 3. Nothing else may be tuned, and no feature or bin may be redefined after step 1.

### 5. Step 3: the gate on 2025-01-01 → 2026-11-30 (seen once; run once)
This window is the targets study's sealed window. Its overall results and several breakdowns are known, so **it is not unseen data and cannot pass anything.** It can only stop the study. The frozen score is applied once. The study continues only if all hold:
- at least **300†** selected entered trades;
- the selected trades' average R after costs is **above zero** at 1× and at 1.5× costs;
- it is **above the unselected trades' average** at both.

Otherwise: **NOT_SHOWN**, and no forward test is started.

### 6. Step 4: the one test on unseen data
- **Data:** Binance archive klines and funding for the ten coins, from the first UTC day **after the freeze sha256 is posted**. The signals are produced by the frozen research code on that data, with v1's rules and targets. The desk's live v2 signals are not used: they have a different target, and the replay keeps the forward sample an exact continuation of steps 1 and 3.
- **When it runs:** once, at the first month-end† on which at least **400†** selected trades have entered. The count of selected entered trades may be watched; no result may be computed before then. If 400 are not reached within **24† months** of the freeze, the verdict is UNDERPOWERED.
- **Tests,** bootstrap over ISO weeks of entry, seed 20261223†, 140,000 resamples:

| Test | Condition |
|---|---|
| T1 Profitable | lower bound of the selected trades' average R after costs above zero at **5% / 70**, and their average above zero at 1.5× costs |
| T2 Separates | lower bound of (selected average − unselected average) above zero at 5% / 70 |
| T3 Not luck of the draw | the selected average is at or above the 95th percentile of 1,000 random selections of the same number of trades from the same forward sample |

| Verdict | Condition |
|---|---|
| **SELECTS_PROFITABLY** | T1, T2 and T3 |
| **SEPARATES_ONLY** | T2 and T3, not T1 |
| **NOT_SHOWN** | otherwise, or stopped at step 2 or 3 |
| **UNDERPOWERED** | fewer than 400 selected trades in 24 months |
| **UNAVAILABLE** | data fails its checks |

- **Why 70:** 53 on the ledger once the pending rows are merged, up to 12 from the order-flow study, 2 from the Fear & Greed study and 1 here, with room. Fixed whatever order the studies finish in.
- **Power, roughly, from the sealed report's spread of about 1.25R a trade:** a true edge of +0.25R in the selected trades needs about 250 of them for T1; +0.15R needs about 700. At 400, an edge below about +0.20R will most likely miss T1.
- **Reported as information:** the same forward trades under rule C's targets, since the desk now uses them; and every figure by feature bin, setup, timeframe, coin and month.

### 7. What a result allows
- **SELECTS_PROFITABLY:** a later version of practice signals may mark or keep only the selected trades, with v1's targets for them, and its own track record. Still "Practice" until that version has a forward record of its own.
- **SEPARATES_ONLY:** the score may be shown as information. No rule changes.
- **NOT_SHOWN or UNDERPOWERED:** nothing changes. No second score may be built from the gate's or the test's results.

### 8. Part 2: during the trade (description only, 2022–2024)
No rule is tested and nothing here is counted.
- **Table 1, level reached → what next.** For each entered trade and each level from entry to the v1 target, in order: was it reached before the stop or the time limit? For those reached, what came first afterwards (the next level or the target; a return to the entry price; the time limit), and how the trade ended. By setup and timeframe, level type, and distance from entry (0–0.5R, 0.5–1R, 1–1.5R, 1.5–2R, 2–3R, 3–5R).
- **Table 2, close there or wait.** For trades that reached a level: the after-cost result of closing the whole trade there, beside v1's result on the same trades, with the difference and a 95% range.
- **Table 3, the time limit.** The v1 list with the limit at 24 (as now), 48† and 96† candles: average R after costs, win share, share ended by target, stop and time, median time in the trade. For trades v1 closed by time: within the next 24† candles, the share that reached the next level or the v1 target before touching the original stop.
- Cells under 30† trades read "too few". Labelled "in past data, not proven". Nothing in part 2 may be used to choose a rule; a trade-management or time-limit rule would need its own pre-registration and forward data.

### 9. Counted trials
**One ledger row,** for the score, counting toward N. It is written with the study's verdict: at step 2 if nothing qualifies, at step 3 if the gate stops it, or after step 4. Step 1's exploration and part 2 are information and add no row.

### 10. What protects against data-mining, and what does not
**Protects:** the features and bins are fixed here before any look; the recipe allows two features and no tuning; a year-by-year sign rule; a minimum bin size; a gate on a second period; and a test on data that does not exist yet, run once at a count fixed in advance.

**Does not, stated now:**
1. **The gate window is not unseen.** I have read the targets study's sealed report (overall figures, by setup, and the cost bands). I chose no feature from it, but the gate is a filter, not evidence.
2. **Features 1 and 5 are parts of v1's own star score,** so "do more stars mean better trades" is partly what is tested.
3. **Almost all trades are S2** (3,623 of 3,631 in the sealed window). Whatever is found is about S2.
4. **Eight features, some with three or four bins, give about twenty comparisons** on development. The best-looking difference there will be flattered. That is why development decides nothing.
5. **Funding is left out of outcomes** (as in v1), yet feature 6 uses funding. A funding effect on results is therefore not measured, only its use as a signal.
6. **Everything the targets study listed:** the order of events inside a minute, today's tick sizes, XAUUSDT's short history, a replay that assumes every close was evaluated on time.

### 11. Coordination
- **Not part of `futures-orderflow-full-v1`,** whose text is fixed.
- **The freeze should come as early as possible,** because only data after it counts. Steps 1 to 3 are a kline replay with the existing code and can run when the operator's machine is free.
- **`practice-signal-feargreed-v1`** (still a draft) uses the same v1 outcomes for a different question. The two do not affect each other; each has its own counted trials and fixed level.

### Decisions (answered 2026-12-23)
The owner approved the text as written. That includes every † number, the forward test replaying signals with v1's far targets (section 6), and the 400-trade test point.

---
_Prepared by Claude (research and statistics review). No code, no data read, no run, no ledger rows. The approval is the owner's, recorded in `owner-answer:signal-runners-prereg`._


---
_Generated by [Claude Code](https://claude.ai/code)_

---

## How the build reads the text

Written by Lane R with the code, before any data was read or anything run. Each line is a reading of a point the text leaves open; none adds a number.

1. **Signals and outcomes.** The v1 signal list is the one `practice-signal-targets-v1` stored (its counts stage). Each entered trade's exit and R after costs are computed again by that study's code and must equal the v1 result it stored, or the run stops. A runner is a trade whose v1 exit is the target.
2. **Feature 1.** The trends are v1's own (`rules.trend`, then `rules.trend_part` for the point), on up to the last 500 closed candles, exactly as the live engine asks for them. For that, 4h candles from 2021-10-01 and the exchange's 1D candles from 2020-08-01 are fetched as indicator history: 500 candles before 2022-01-01 reach back to 2021-10-09 (4h) and 2020-08-19 (1D). A coin listed later uses all it has, as v1 does. Only the unbroken run of candles that ends at the last closed one is used; too little history gives no point, as in v1. The earlier candles feed the features only: no signal, trade or outcome is produced before 2022-01-01, and the signal list and outcomes stay the targets study's files, whose sha256 values the fetch stage checks are unchanged (`claude-note:pr820-readings`, issuecomment-8000418006).
3. **Feature 2.** The EMA 50 is v1's `ema` on up to 500 closed BTCUSDT 4h candles ending at the last one closed by the setup close, with the same earlier 4h history as feature 1. A close exactly on the EMA "does not agree".
4. **Feature 3.** ATR14 is Wilder's, through each candle's close, restarted after a missing candle, divided by that close. The signal candle's figure is compared with the 200 candles before it: "top third" when fewer than one third of those 200 are at or above it.
5. **Feature 5** is the second order-flow point of v1's own `_flow` on the setup candle (S1: the aggression candle and the one after).
6. **Feature 6.** The last settlement strictly before the setup close. A rate of exactly zero is "otherwise".
7. **Feature 8** counts v1 signals created, entered or not.
8. **A value that cannot be computed** (a gap in the candles needed, no funding settlement yet) is "unknown": the trade is counted under "unknown" for that feature, is in none of its bins, and is never selected through it.
9. **The recipe.** A feature's best and worst bins are those with the highest and lowest average R among all of its bins; both must hold at least 300 entered trades, so a small bin with an extreme average disqualifies the feature. A year counts when both bins hold a trade in it and the best is above the worst. "Development trades" are entered trades, and the 10% is of them. Years are by the setup candle's close.
10. **The gate** is on the entered trades of all ten coins in the targets study's sealed window. A trade with an unknown value in a feature of the score is unselected.
11. **The freeze** records the sha256 of the code files that produce signals, features, outcomes and tests, beside the code commit, because the repository will move during the forward test. A later stage refuses when one of those files differs.
12. **The forward test.** Data starts on the UTC day after the day the freeze sha256 is posted. The bounds of T1 and T2 come from one bootstrap over ISO weeks of entry; a resample with no selected or no unselected trade is drawn again. T3 uses 1,000 random selections drawn without replacement from the forward sample's entered trades, the 95th percentile by nearest rank. The 24 months run from the day the freeze is posted.
13. **Not in the first build:** the reader that downloads the months after the freeze and replays them; part 2's three tables; the rule C figures of section 6. They are separate files, so the frozen files are not touched.

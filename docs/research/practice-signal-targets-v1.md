# `practice-signal-targets-v1`: pre-registration (approved)

Approved **as written** by the owner on 2026-12-20: [`owner-answer:signal-targets-prereg`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7889104565), answering [`claude-question:signal-targets-prereg`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7888965122). The text between the two rules below is that comment, unedited (it still says "DRAFT": that was its status when posted). The study's code pins this file's sha256 and refuses to run if it changes.

Research only: no order path, no key, no account. Signals stay "Practice — not validated".

---

<!-- claude-question:signal-targets-prereg -->
## Draft pre-registration: `practice-signal-targets-v1` (for owner approval)

**Status: DRAFT. No build, download or run until approved.** Basis: `owner-answer:signal-targets-plan` (issuecomment-7888577922). Research only; no order path. **Every number I chose is marked †.** No data was read to choose any of them.

### Plain-words summary for the owner
- **What you asked:** the targets on practice signals feel too far. Test three nearer-target rules against today's rule (v1) on old price data, after costs, with a part of the data kept unseen until the end.
- **What the test can tell you:** whether a rule earns more per trade than v1, or at least no less, and how each changes the things you feel: how often a trade wins, how long it lasts, how deep the losing runs go.
- **What to expect, honestly.** Moving a target does not create an edge. If the entries have no edge, every target rule loses about the cost on average; a nearer target wins more often but wins less each time. So the likely result is "no rule earns more than v1", with nearer targets showing a higher win share and shorter trades. That is still useful: it lets you choose a more comfortable rule knowing it is not worse.
- **Three possible results for each rule:** BETTER (earns more, proven on unseen data), NOT WORSE (no proof it earns more, but shown not to earn meaningfully less), or NOT SHOWN (neither).
- **What becomes v2:** a BETTER rule automatically. If none is BETTER, you may pick a NOT WORSE rule for comfort, and the card will say it was chosen for comfort, not because it earns more. Otherwise nothing changes.
- **Either way** the signals stay labelled "Practice — not validated", and v1's live track record stays separate and unchanged.
- **Three counted trials** (one per rule) go on the ledger.

### 1. What is compared
The signals are exactly v1's: same setups (S1, S2, S3), levels, entries, stops, cancel rules, cost rule and 24-candle time exit, as in `docs/research/practice-signals-v1.md`. Only the exit by target differs.

| Rule | Target |
|---|---|
| **v1** (comparator) | The nearest level giving 1.5R to 5R |
| **A** Two targets | Close half at the first in-the-way level that is at least 0.5†R from entry, or at 1R† if there is none. Then move the stop to the entry price. The other half runs to the v1 target |
| **B** Realistic reach | The v1 target, but no farther than `k` × ATR from entry (the signal's own ATR). `k` is chosen on development only, from 1.0, 1.5, 2.0, 2.5, 3.0† |
| **C** Measured | Entry + `d` × R, where `d` is a percentile of how far price went in the trade's favour in past signals of the same setup and timeframe. The percentile is chosen on development only, from the 30th, 40th, 50th, 60th, 70th† |

- **The 0.5R floor in rule A is my addition.** An in-the-way level can sit almost at the entry. Closing half there would lock in a loss after costs, which is not what the rule means.
- **B and C are chosen by one fixed recipe:** the option with the highest average R after costs on development, all setups, timeframes and coins together (ties: the nearer target). One `k` for everything. For C one percentile for everything, applied to each setup-and-timeframe's own distribution; a cell with fewer than 100† development signals uses its setup's distribution, and below that the distribution of all signals.
- **"How far price went in the trade's favour"** (maximum favourable excursion): from the fill, the farthest favourable price before the stop was hit or the 24-candle time exit, in R, on 1m candles, with no target in place.

### 2. Same signals for every rule
- **The signal list is v1's.** A signal exists exactly when v1 creates one, including v1's condition that a level between 1.5R and 5R exists, and v1's one-open-signal rule with v1's own exits deciding when a signal is still open. Every rule is then applied to that same list, so each signal gives a matched pair: its R under the rule and its R under v1.
- **Stated difference from a live v2:** with nearer targets, signals would close sooner and the one-open-signal rule would let a few more be created. The test does not include those extra signals.
- **Signals that v1 skips for want of a 1.5R–5R level** are reported for B and C for information only.

### 3. Data
- **Coins:** the ten of practice signals v1 (BTC, ETH, SOL, BNB, XRP, DOGE, ADA, LINK, AVAX, XAU; USD-M perpetuals).
- **Source:** Binance public archive klines (1m, 15m, 1h, 4h, 1d), which carry taker-buy volume. No key, no trade-level data.
- **Timeframes:** 15m, 1h, 4h.

| Window | Nine crypto coins | XAUUSDT | Use |
|---|---|---|---|
| Warm-up | from 2021-11-01† | from 2026-01-05 | history for ATR, levels, volume base. No signal |
| Development | 2022-01-01 → 2024-12-31† | none | choose `k` and the percentile; measure the favourable-move distributions; the reach table (section 9) |
| Sealed test | 2025-01-01 → 2026-11-30† | first possible signal → 2026-11-30 | read **once**, after the freeze |

- **XAUUSDT** was listed in 2026, so all of it lies in the sealed window. It takes no part in choosing anything, is tested with the choices made on the other nine coins, and is also shown separately.
- **Seen before:** prices of these coins in these years were used by earlier studies, and a 1m relative of S2 was run on BTC and ETH for 2021–2023. No outcome of S1, S2 or S3 as defined in v1 has been computed on any of this data.
- **The live v1 track record (from 2026-12-18) is not used.**

### 4. Fills and costs (as v1)
- **Tracking** on 1m candles from the first minute after the setup candle closes. Entry at the entry price or the minute's open if beyond it. Stop at the stop or the open if beyond. Target at the target, never better. Time exit at the open of the first minute at or after the exit time.
- **Worse case:** a minute touching stop and target is a stop; in the entry minute only the stop can be hit.
- **Rule A, extra worse-case rules:** a minute touching the first target and the original stop is a full stop. In the minute the half is closed, if the low is at or below the entry price, the second half is stopped at the entry in that same minute. After that, a minute touching the entry-price stop and the v1 target is a stop.
- **Costs:** 0.16% round trip (BTC, ETH), 0.20% (the other eight), on the notional of every fill. Rule A pays the same entry cost and its two exits each on half. **R after costs** as in v1 section 8. A second run at 1.5× costs is reported and used in section 7.
- **Funding is not included,** as in v1.
- **Tick size:** today's tick size per coin is used for the whole history. Stated approximation.

### 5. Measures
- **Primary:** the matched difference per signal, `D` = R after costs under the rule − R after costs under v1. The test is on the average of `D` in the sealed window, all setups, timeframes and coins together.
- **Also reported for every rule and v1:** average R after costs with a plain 95% range; win share; share of trades ended by target, stop and time; median time in the trade; the deepest run-down of summed R; the longest run of losses. Each by setup, timeframe, coin and year, for information.

### 6. Samples and steps
| Step | What happens | Outcome computed? |
|---|---|---|
| 1. Counts | v1 signals created and triggered, per setup, timeframe, coin and year, both windows | no |
| 2. Development | v1, A, the five B options, the five C options; `k` and the percentile chosen; reach table | yes (development only) |
| 3. Freeze | `k`, the percentile, every `d`, code commit and this text's hash; sha256 posted | no |
| 4. Sealed test | v1, A, B, C on the sealed window, once | yes |

- **Go/no-go after step 1:** at least 300† triggered signals in development and at least 300† in the sealed window, all setups together. Otherwise the study stops as UNDERPOWERED and nothing else is run.
- **Per-setup statements** need at least 100† triggered sealed signals for that setup; below that the setup's row reads "too few to judge".
- **No development gate.** All three rules go to the sealed test whatever development shows; "worse" is a useful answer here.

### 7. Verdict per rule (sealed window)
Bootstrap over ISO weeks of entry (signals in one week stay together), seed 20261220†.

| Verdict | Condition |
|---|---|
| **BETTER** | The lower bound of average `D` is above zero at **5% / 65**; and average `D` is above zero at 1.5× costs; and the rule's deepest run-down of summed R is no more than 1.25†× v1's |
| **NOT_WORSE** | Not BETTER; the lower bound of average `D` is above −0.10†R at 5% / 3; and average `D` at 1.5× costs is above −0.10R |
| **NOT_SHOWN** | Neither |
| **UNDERPOWERED** | A sample minimum is missed. **UNAVAILABLE:** data fails its checks |

- **Why 65.** The ledger stands at 50 with H1-L1's row. The order-flow study may add up to 12 and this study adds 3. Fixing the level at 5% / 65 makes it independent of which study finishes first.
- **Why two levels.** BETTER is a claim of improvement, so it meets the full bar. NOT_WORSE is a safety check on a comfort choice, so it is corrected only for the three rules.
- **What the bar means, roughly.** If the spread of `D` is about 0.8R (my guess, unmeasured), then with 300 sealed signals BETTER needs an average gain near 0.15R a trade, and with 1,000 signals near 0.08R. NOT_WORSE needs the average `D` to be about zero or better at 300 signals.

### 8. What becomes v2
1. **If one or more rules are BETTER:** the one with the largest average `D` becomes practice signals v2.
2. **If none is BETTER but one or more are NOT_WORSE:** no automatic change. The owner may adopt one NOT_WORSE rule as v2 for comfort (higher win share, shorter trades). Its card then says "Target rule chosen for comfort. Not shown to earn more than v1."
3. **Otherwise: no change.** v1 stays.

In every case v2 would be a new rules version with its own track record, still "Practice — not validated". v1's track record is untouched. This study says nothing about whether S1 to S3 make money; under v1 or any rule the average R may well be below zero.

### 9. Reach table (development only; for the signal card)
For each setup and timeframe, and each level type (prior-day high, low, POC, VAH, VAL; 48-hour high, low; prior-week high, low, POC, VAH, VAL) in each role (in the way, or the v1 target):
- the number of triggered signals with such a level, and the share where price **reached the level before the stop** (and before the time exit), with a 95% range;
- the same by distance from entry: 0–0.5R, 0.5–1R, 1–1.5R, 1.5–2R, 2–3R, 3–5R.

A cell with fewer than 30† signals reads "too few". These are descriptions of 2022–2024. If shown on a card they must read "in past data", and they are not a forecast.

### 10. Counted trials
- **3 ledger rows:** A, B and C, each counting toward N, added when the sealed result exists (or when the study stops as UNDERPOWERED).
- **v1 is the comparator:** not counted, cannot receive a verdict.
- **The ten options tried on development for B and C are not separate trials.** They are steps of a fixed recipe whose single result is tested once on unseen data.
- Both of these are the owner's call to confirm (decision 3). Counting more would only raise N.

### 11. Reasons a fully fair test is not possible, stated now
1. **The order of events inside a minute is unknown.** The worse-case rules handle it, and they weigh most on rule A: after the stop moves to entry, any minute that dips to the entry counts as stopped out. A's result is therefore a floor, and it may be better in reality.
2. **XAUUSDT has no development data** and under a year of history.
3. **The cost rule leaves few signals,** mostly 4h. The count step may stop the study. Per-setup and per-timeframe rows may read "too few to judge".
4. **History is not the live engine.** The backtest assumes every candle close was evaluated on time; the live engine skips late closes.
5. **Stars cannot be rebuilt:** the event calendar has no history here. Results are not split by stars.
6. **Today's tick sizes are applied to the past.**
7. **Funding is left out** for all rules alike. Rules that hold longer are slightly favoured or hurt by this, depending on side and period.
8. **A live v2 would create a few more signals** than the test contains (section 2).

### Decisions for the owner
1. **Approve the pre-registration as written?** The † numbers and windows can be changed now, not later.
2. **Accept the v2 rule in section 8,** including that a NOT_WORSE rule may be adopted for comfort with the stated wording on the card?
3. **Confirm the counting in section 10:** three counted rows; v1 and the development options not counted?

**Owner: reply "signal-targets-prereg approved" (or give changes).**

---
_Prepared by Claude (research and statistics review). Draft only: no code, no data read, no run, no ledger rows, no approval implied._


---
_Generated by [Claude Code](https://claude.ai/code)_

---

## How the build reads points the text leaves open

Each is the stricter or more literal reading. None changes a † number.

1. **When tracking starts.** One minute after the setup candle closes. The live engine records a signal about 20 seconds after the close and tracks from the first full minute after that; the backtest assumes every close was evaluated on time (section 11.4).
2. **Which window a signal belongs to.** By the close of its setup candle, and only if its latest possible exit (4 candles to enter, 24 to hold) also lies inside the window. A signal near the end of 2024 that could still be open in 2025 is in neither window; it still counts for the one-open-signal rule.
3. **Gaps, and data that "fails its checks".** A candle the exchange did not publish is a gap, and gaps follow v1's own rules, fixed before any file was fetched (`claude-note:pr785-readings`, issuecomment-7890078768). **Setup candles (15m, 1h, 4h):** if the close's own candle is missing, or the 200 candles the engine asks for at that close have a hole, that coin and timeframe is not evaluated at that close; no signal there. (A candle missing at the oldest end of the 200 only makes the history one shorter, as for a new coin; this is what the live engine does.) **Levels:** a prior day without all 1,440 minute candles, or a prior week or 48-hour span that is incomplete, gives no level of that kind; it is no trigger level, second level or target. **Tracking (1m):** a minute that was not published is skipped and counted on the outcome; a time exit is at the first published minute at or after the exit time, and a signal whose exit is thereby pushed past its window's end is in neither window. **Reported:** the fetch stage lists every gap by coin, interval and time, before any outcome is read; the counts stage gives the closes not evaluated; the development and sealed reports give the number of signals with one or more skipped minutes and every main figure again without them, for information. **Still UNAVAILABLE** (data faults, not exchange gaps): a month file that is missing or does not match its checksum after a second download, a file changed after the download, and a row that is out of order, repeated or off the interval's grid. The run stops and names the file. A row that is not a possible candle is covered by the clarification of 2026-12-22 below, which replaces what this point said before (that such a row stops the study). In a coin's first month the candles begin at the first one the exchange published (its listing); that is not a gap. The 1d klines are not read: they serve only the trend part of the stars, which section 11.5 leaves out.
4. **Favourable move (MFE).** The highest price (long) in minutes after the entry minute, up to but not including the minute of the stop or of the time exit, less the fill, in R; never below zero. These are exactly the minutes in which a target could have been filled under v1's worse-case rules.
5. **Percentile.** Nearest rank: of `n` sorted values, the value at position `ceil(n × p / 100)`.
6. **Targets and the price tick.** Every target is rounded to the tick towards the entry, as v1 does. Rule A's first target is the nearest in-the-way level that is still at least 0.5R away after rounding; otherwise entry + 1R. Rule B: the nearer of the v1 target and entry + `k` × ATR. Rule C: entry + `d` × R.
7. **Rule A, the minute the half is closed.** The second half can only be stopped at the entry in that minute; it cannot reach the v1 target in it (the order inside a minute is unknown).
8. **An entry that gaps past a nearer target.** The entry and its fill are always v1's. If the fill is already beyond a rule's target, the target is still filled "at the target, never better" in a later minute, which is a loss. Worse case. Each report counts, per rule, the signals whose fill was at or beyond that rule's target (for A, its first target) and shows the main figures without them, for information; the verdict stays on every signal.
9. **The 1.5× cost run** re-prices the same signals. The signal list (including v1's cost rule) is always the 1× list.
10. **Run-down and losing runs** are taken over signals in order of entry time (ties: coin, timeframe, setup, side). A loss is R after costs at or below zero.
11. **Bootstrap.** Weeks are ISO weeks of the entry minute, all coins together. A resample draws as many weeks as there are, with replacement; its statistic is the sum of `D` over the drawn weeks divided by the number of signals drawn. The lower bound is the percentile bound the repository's other studies use (`statistics_v2`): with `max(20,000, 100 ÷ q)` resamples, the value at position `q ×` resamples.
12. **Signals v1 skips for want of a 1.5R–5R level** (information only): their entry, stop and cancel rules are v1's; they are tracked on their own, outside the one-open-signal rule, and appear in the sealed report for B and C only.
13. **The sealed test is read once.** The sealed stage needs the freeze record and the sha256 that was posted; it writes a marker before it reads any sealed outcome and refuses to start again once that marker exists.

---

## Clarification, 2026-12-22: a 1m row that fails candle sanity

Approved by the owner on 2026-12-22 ([`owner-answer:signal-targets-impossible-row`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7938561865), "targets impossible-row rule approved"), as written in [`claude-note:signal-targets-impossible-row`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7938504241), before any outcome was computed. It replaces one line of point 3 above and is part of how the approved pre-registration is applied. The fetch stage had found one such row in 26.7 million (XRPUSDT, 2023-11-30 12:35 UTC, taker-buy volume above volume), in the exchange's own published file with a matching checksum.

**The rule (blind).** A 1m row that fails candle sanity is treated as a **missing minute** under v1's gap rules. **Cap:** if more than 0.01†% of a coin's 1m rows fail, the study is UNAVAILABLE.

1. **Higher timeframes.** A 15m, 1h or 4h candle that contains a failed minute is treated as missing too, whatever its own row says. v1's rule then applies as written: that coin and timeframe is not evaluated at any close whose 200-candle history includes it.
2. **Levels.** A prior day, prior week or 48-hour span that contains a failed minute is incomplete, so it gives no level of that kind (trigger, second level or target).
3. **Tracking and reporting.** In tracking the minute is skipped and counted on the outcome. The report lists every failed row (coin, time, which field), the closes not evaluated because of it, and the signals with a skipped minute.

**Unchanged.** A missing or corrupt file, a checksum mismatch, or rows out of order are still UNAVAILABLE. A failed row is never repaired or guessed.

**How the build reads it.**

- "Candle sanity" is v1's own check (`rules.check_bars`): `0 < low ≤ min(open, close)`, `max(open, close) ≤ high`, `0 ≤ taker-buy volume ≤ volume`.
- The cap is per coin, over that coin's 1m rows as published from its first day (failed rows included): more than 0.01% failing stops the study.
- A 15m, 1h or 4h row that fails the check **itself** is not covered by the rule and still stops the study (UNAVAILABLE). None was found.
- The fetch stage lists every failed row with its values as published and writes their times to `failed-rows.json` in the data folder. Every later stage reads that list and stops if a 1m file shows other failed rows than it.
- Closes not evaluated because of a failed row are counted apart from those caused by an exchange gap (`FAILED_ROW_CANDLE`, `FAILED_ROW_IN_HISTORY`), per coin, in the counts report. The development and sealed reports give the number of signals whose skipped minutes include a failed row; those signals are among the "signals with skipped minutes", whose main figures are given again without them.

---

## Addendum 1, 2026-12-22: limit orders and wider cost bands (information only)

Approved by the owner **as written** on 2026-12-22 ([`owner-answer:signal-targets-addendum-1`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7952692046), "signal-targets addendum 1 approved"), before the development and sealed stages ran. The text between the two marks below is the approved comment ([`claude-question:signal-targets-addendum-1`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7952293837)), unedited. The code pins the sha256 of exactly that text, and the freeze record carries it.

<!-- addendum-1: begin -->
<!-- claude-question:signal-targets-addendum-1 -->
## Addendum 1 to `practice-signal-targets-v1` (approved by the owner as written, 2026-12-22)

**Status: APPROVED TEXT, as written; see `owner-answer:signal-targets-addendum-1`. This comment is now fixed. It was approved before the development and sealed stages ran** (counts was the latest stage run; no outcome existed). Basis: `owner-answer:cost-and-frvp-plan` (issuecomment-7951812056). **Information only: no verdict, no choice of `k` or percentile, no v2 decision and no ledger row of the study changes.** Every number I chose is marked †. No data was read.

### Plain-words summary for the owner
- **(a) Limit orders.** The study will also show what the same signals would have earned if you entered and took profit with limit orders (cheaper) instead of market orders, and how many trades you would have missed because the limit never filled.
- **(b) Wider cost limit.** It will also show what signals with costs of 10–20% and 20–30% of risk would have done, which today's rule skips.
- **One thing you should know about (a).** Today's entry is a stop order: you buy when price breaks above the entry. A limit order cannot do that; a buy limit above the market fills at once as a market order. So the limit version has to **wait for price to break through and then come back to the entry price**. It is the same price, later, and only if price returns.
- **What to expect.** Limit orders will cut costs by more than half on winning trades. But the trades that never come back are mostly the ones that ran straight to the target, so the missed trades will tend to be the winners. The earlier sweep study showed exactly this. The wider cost bands will most likely look worse, since more of each trade goes to costs.
- **No counted trial is added,** provided nothing here is ever used to choose a rule or support a claim. One consequence to accept: after this, the 2025–2026 results for limit orders and wider caps will have been seen, so a later real test of either would need new forward data.

### 1. (a) Limit-order (maker) cost model
**Signals:** exactly the study's v1 list. Nothing about which signals exist changes.

**Entry (long; shorts mirror).**
- The v1 trigger is unchanged: price reaches the entry price `E` inside v1's 4-candle entry window, with v1's cancel rules before that.
- From the minute **after** the trigger minute, a buy limit rests at `E`. It is **filled in the first 1m candle whose low is at or below `E` − 1† tick**, at price `E`.
- It must fill inside the same 4-candle† window, counted from the signal as in v1. Otherwise the signal is **not filled**.
- Before the fill, v1's cancel rules still apply (a close through the level, the stop touched, an open beyond the target). If price reaches the v1 target before the fill, the signal is **not filled** and is marked "ran without us".
- In the fill minute only the stop can be hit, as in v1. The 24-candle time exit counts from the fill.

**Exits.**
- **Target: maker.** A resting limit at the target, filled only in a 1m candle that trades **beyond the target by at least 1† tick**, at the target price. A touch alone does not fill.
- **Stop: taker,** as v1, with v1's slippage. **Time exit: taker,** as v1.
- **Rule A:** the first target is a maker limit with the same trade-through rule; the stop moved to entry is a taker stop.
- Worse-case rules inside a minute are v1's and the study's, unchanged.

**Costs per side.**
| Fill | Cost |
|---|---|
| Maker (entry, targets) | 0.02†% fee, no slippage, every coin |
| Taker (stop, time exit) | half of v1's round trip: 0.08% (BTC, ETH), 0.10% (others) |

The 0.02% maker fee is an assumption: I have not opened Binance's live fee table, and XAUUSDT may differ.

**1m klines, not aggTrades. Why:** the study is built on klines; aggTrades for ten coins over five years is a very large download; and the 2024+ aggTrades are reserved for the order-flow study. With klines the order of events inside a minute is unknown, which is why the fill is taken only from the minute after the trigger and only on a trade-through. That is the cautious side.

**Reported, development and sealed, for v1 and for A, B, C** (B and C with the `k` and percentile chosen under the approved taker model; the maker results play no part in that choice):
- signals; share triggered; **share not filled**, split into "ran without us", cancelled, and expired;
- average R after costs per filled trade, and per signal counting an unfilled one as zero; win share; average cost as a share of risk;
- **the missed trades:** what each earned under the taker model (average R, win share, share that reached the v1 target), beside the same figures for the filled trades. This is the "were the missed trades winners" answer;
- the taker-model figures beside all of these.

### 2. (b) Cost-cap sensitivity
- **Two extra bands,** by v1's own cost measure (taker round trip ÷ risk): **above 10% and up to 20%†**, and **above 20% and up to 30%†**. Every other v1 rule is unchanged: setups, levels, entry, stop, target between 1.5R and 5R, cancel, time exit.
- **Kept apart from the study's list.** Band signals never enter the main v1 list and never affect its one-open-signal rule, so every approved result is untouched. Inside each band, v1's one-open-signal rule applies among that band's own signals†.
- **Stated difference from a live wider cap:** live, signals of all bands would compete for the one open slot. This test does not model that.
- **Reported per band, development and sealed:** counts; then, under the taker model and under the maker model of section 1, for v1 and for A, B, C with the same frozen `k` and percentile: average R after costs with a plain 95% range, win share, average cost as a share of risk. By setup and timeframe where a cell has at least 30† signals, else "too few".

### 3. What this cannot answer fairly
1. **Queue position is unknown.** A resting limit fills at a touch only if it is near the front of the queue. Requiring a trade-through counts no touch-only fill. Touch-only fills are the good ones (price turns exactly there), so the maker result is a **floor**: the truth lies between it and the taker result, and the data cannot say where.
2. **The limit entry is a different trade,** a retest after the breakout, not v1's breakout entry. Same price, later time, fewer trades.
3. **Inside a minute the order of prints is unknown,** as in the main study.
4. **Partial fills, post-only rejections and cancel delays are not modelled.**
5. **The maker fee is assumed,** and fee tiers change.
6. **Band signals have small stops** (roughly 0.5–1.6% of price), so one-minute noise and the worse-case rules weigh more on them than on the main list.
7. **Everything already listed in the pre-registration** (funding left out, today's tick sizes, history not the live engine).

### 4. Counting and what it may be used for
- **No counted trial and no ledger row.** These are descriptions with no verdict, like the study's other information tables. The study's three rows (A, B, C) and its level of 5% / 65 are unchanged.
- **Condition:** nothing in this addendum may be used to choose a rule, to change practice signals, or to support a claim. If a limit-order version or a wider cost cap is ever wanted, it needs its own pre-registration and a counted trial.
- **Consequence, stated now:** that later test could not use 2022–2026 as unseen data, because this addendum will have shown its results. It would have to be a forward test.
- If the owner prefers these counted (stricter), it would add rows and raise N; say so and I will redraft.

### 5. Stages
- **Development stage:** everything above on 2022–2024, after `k` and the percentile are chosen under the approved rules.
- **Freeze:** unchanged in content; the freeze record also carries this addendum's hash.
- **Sealed stage:** everything above on 2025–2026, in the same single read. No second read.

### Decisions (answered 2026-12-22)
1. Approved as written, including every † number.
2. The entry mechanism in section 1 is accepted.
3. No counted trial, on the condition and with the consequence in section 4.

---
_Prepared by Claude (research and statistics review). No code, no data read, no run, no ledger rows. The approval is the owner's, recorded in `owner-answer:signal-targets-addendum-1`._


---
_Generated by [Claude Code](https://claude.ai/code)_
<!-- addendum-1: end -->

### How the build reads the addendum

Each is the stricter or more literal reading. None changes a † number, and nothing here touches a verdict, the choice of `k` or the percentile, or the study's signal list.

1. **The trigger.** A signal is triggered exactly when v1's tracker enters it; that minute is the trigger minute. The limit rests from the next published minute. In the trigger minute itself, if the stop is touched the signal is cancelled, and otherwise if price is at or beyond the v1 target it "ran without us".
2. **Inside one later minute** the only print whose place is known is the open. A minute that opens at or beyond the v1 target has run without us. Otherwise a minute whose low is at or below the entry price less one tick is the fill, at the entry price, and in that minute only the stop can be hit (v1's rule). Otherwise a minute that reaches the v1 target has run without us. A timeframe candle that closed through the level before the fill cancels, as in v1.
3. **The window.** The fill minute must open before the close of the fourth candle after the signal, as v1's entry must. Otherwise the signal is "expired".
4. **One fill per signal.** Whether and when the limit fills is the same for v1, A, B and C; "ran without us" is always judged by the v1 target.
5. **Exits.** A target, and rule A's first target, fills only in a minute that trades beyond it by at least one tick, at the target price. The stop, the stop moved to the entry (rule A) and the time exit are market orders with v1's fills. The 24-candle time exit counts from the limit's fill.
6. **Costs.** Maker: 0.02% of the notional of the entry and of each target fill. Taker: half of v1's round trip on the notional of a stop or time-exit fill. "Costs as a share of risk" is a trade's costs divided by its risk, averaged over trades.
7. **"Per signal, counting an unfilled one as zero"** is over the signals v1 triggered.
8. **The missed trades.** For each rule: what the trades the limit did not fill earned under the market-order model, beside the same for the trades it filled. "Reached the v1 target" is v1's own market-order exit at the target.
9. **Band signals.** v1's own plan maker is asked again for a setup it skipped for cost, with the cap at 30% of risk and nothing else changed; a plan with costs above 10% and up to 20%, or above 20% and up to 30%, of risk is a signal of that band. A band has its own one-open-signal rule per coin, timeframe and side, decided by v1's tracker. Band signals are built by a stage of their own (`bands`), kept in files of their own, and never read by the study's stages for anything but this addendum. Like the counts stage, `bands` keeps no exit and no R.
10. **B and C in a band** use the frozen `k` and the same `d` per setup and timeframe as the study's list.
11. **A cell of a band** (setup and timeframe) is shown when it has at least 30 signals that v1 triggered.
12. **Windows, gaps and failed rows** are the study's: a band signal belongs to a window as a study signal does; development covers the nine crypto coins, sealed all ten.
13. **Freeze and sealed.** The freeze record carries `addendum_1_sha256`. The sealed stage refuses a freeze record without it, and computes the addendum in its one read.

---
_Prepared by Claude under owner direction (ADR-0032). Research only: nothing here is validated._

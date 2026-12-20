# `practice-signal-feargreed-v1`: pre-registration (approved)

Approved **as written** by the owner on 2026-12-20: [`owner-answer:fear-greed-prereg`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7889400245), answering [`claude-question:fear-greed-prereg`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7889329810). The text between the two rules below is that comment, unedited (it still says "DRAFT": that was its status when posted). The study's code pins this file's sha256 and refuses to run if it changes.

Research only: no order path, no key, no account. Signals stay "Practice — not validated".

---

<!-- claude-question:fear-greed-prereg -->
## Draft pre-registration: `practice-signal-feargreed-v1` (for owner approval)

**Status: DRAFT. Nothing read, built or run.** Basis: `owner-answer:fear-greed` (issuecomment-7889279680). Any run waits until the order-flow step 0 has finished on the owner's machine. Research only; no order path. **Every number I chose is marked †.**

### Plain-words summary for the owner
- **The question:** when the Crypto Fear & Greed Index is at an extreme, do practice signals do better or worse? If so, a simple rule ("skip these") could raise the average result.
- **Two rules are tested, fixed now:** skip trades that go **with** the crowd (longs in extreme greed, shorts in extreme fear), and the reverse, skip trades that go **against** it (longs in extreme fear, shorts in extreme greed).
- **Same signals as today's rules (v1),** same entries, stops, targets, costs and worse-case fills. Only which signals are taken changes.
- **Three possible results for each rule:** HELPS, NO EFFECT SHOWN, or TOO LITTLE DATA.
- **What to expect, honestly:** most likely TOO LITTLE DATA or NO EFFECT SHOWN. Extremes come in a handful of long spells, so there are few independent cases however many signals fall inside them.
- **A weakness I cannot remove from here:** the index's past values come from the vendor's own history. I cannot yet show they were never changed after the day. The draft checks this and says what happens if it cannot be shown.
- **Two counted trials** go on the ledger. The index can be shown on the desk as information whatever the result.

### 1. The index and what was known when
- **Source:** alternative.me Crypto Fear & Greed Index, `api.alternative.me/fng/`, public, no key. One value a day, 0 to 100.
- **What I checked (one live response and the vendor's page):** the value's timestamp is 00:00 UTC of its day, and the "time until update" field counted down to the next 00:00 UTC. The page gives no time of day for the update and says nothing about revisions of past values. The index is **built from Bitcoin data only**. Its survey part is marked as paused, with no date given.
- **Extremes, by number, not by the vendor's label:** extreme fear is a value of 25† or less; extreme greed is 75† or more.
- **Which value a signal uses.** A signal whose setup candle closes at time `t` on UTC day `D` uses the value stamped `D` if `t` is 01:00† UTC or later, and the value stamped `D−1` if earlier. The hour's margin covers a late update.
- **A day with no value:** the signal is left out of the comparison for both rules, and counted.

### 2. Step 0: point-in-time checks (no signal outcome involved)
| Check | Pass | If not |
|---|---|---|
| **Publication time.** Poll the API across at least 7† midnights and record when the new value first appears | every new value appears by 01:00 UTC | the rule switches, for all signals, to "the value stamped `D−1`", and this is recorded before any result |
| **Revisions.** Compare the full history downloaded now with at least 2† independent dated copies (for example web-archive captures of the API or dated third-party copies), on at least 200† days spread over 2022–2026 | at most 1†% of compared days differ | the history is treated as revised: see section 8 |
| **Method changes.** Record every dated change the vendor or its archived pages state (for example when surveys were paused) | listed in the report | any change inside a test window is listed beside the result |
| **Gaps.** Days with no value, 2022-01-01 → 2026-11-30 | reported | those signals are left out, as above |

**From now on** the desk's daily fetch should store each value with the time it was fetched. That builds our own point-in-time record, which is the only complete answer to the revision question.

### 3. Signals and outcomes
- **Exactly practice signals v1** (`docs/research/practice-signals-v1.md`): S1, S2, S3 on 15m, 1h, 4h, with v1's entries, stops, targets, cancel rules, time exit, cost rule, costs and worse-case fills.
- **The signal list and each signal's R after costs are taken from the `practice-signal-targets-v1` run (its v1 comparator), unchanged.** This study simulates nothing itself. It only labels each signal with the index value known at its setup-candle close.
- **Coins:** the nine crypto coins. **XAUUSDT is left out of the test** and shown separately: the index measures Bitcoin sentiment and says nothing about gold.
- **Honest limit for the other eight coins:** the index is Bitcoin's. Using it for them assumes they share Bitcoin's mood.

### 4. The two rules (counted trials)
| Rule | Skips | Idea |
|---|---|---|
| **F1** Do not join the crowd | longs in extreme greed; shorts in extreme fear | crowded moves are late |
| **F2** Do not fight the crowd | longs in extreme fear; shorts in extreme greed | extremes persist |

Every other signal is taken. No other threshold, no "fear" or "greed" middle band, no per-setup or per-coin version: those are reported as information only and cannot be promoted.

### 5. Windows and coordination with `practice-signal-targets-v1`
- **Same windows and same signal list:** development 2022-01-01 → 2024-12-31, sealed 2025-01-01 → 2026-11-30.
- **Nothing is tuned here,** so development is a first look and a gate, not a fitting step.
- **Order, to keep both studies clean:**
  1. This text must be approved, and its hash recorded, **before the targets study reads its sealed window.** Then nothing in this study can have been shaped by sealed results.
  2. This study's development look may run once the targets study's development run exists.
  3. This study's sealed read happens only **after the targets study's freeze record is posted**, and uses the sealed v1 outcome file that study produces.
- **If step 1 is missed** (the targets study's sealed window is read first), this study still runs with these rules unchanged, but its report must state that v1's sealed results were already known when it was approved.
- **If the targets study stops for too few signals, this study stops too.**

### 6. Measure, samples and verdict
- **Primary measure, per rule:** average R after costs of the signals **kept** minus average R after costs of the signals **skipped**. Above zero means the rule skipped the worse trades.
- **Second condition:** the skipped signals' own average R is at or below zero. Skipping trades that made money would raise the average and lower the total.
- **Inference:** bootstrap over calendar months† (extreme spells last weeks, so months, not weeks, are resampled together), seed 20261220†, one-sided lower bound.
- **Level:** **5% / 67.** The ledger stands at 50 with H1-L1's row; the order-flow study may add up to 12, the targets study 3, this study 2. Fixed whatever order they finish in.
- **Spells.** A spell is a run of consecutive extreme days of one kind, with gaps of up to 3† days joined.

| Step | Rule |
|---|---|
| **Go/no-go (counts only, no outcome)** | per rule, in the sealed window: at least 50† triggered skipped signals **and** at least 6† separate spells containing one. Otherwise that rule is **UNDERPOWERED** and is not run |
| **Development gate** | kept-minus-skipped is above zero on development (point estimate). Otherwise **NO_EFFECT_SHOWN** on development; the sealed window is not read for that rule |
| **Sealed test** | **HELPS:** the lower bound of kept-minus-skipped is above zero at 5% / 67, it is also above zero at 1.5× costs, and the skipped signals' average R is at or below zero. **NO_EFFECT_SHOWN:** otherwise |

**UNAVAILABLE:** the index history fails to download or a window has more than 5†% of days missing.

### 7. What a result changes
- **HELPS:** the owner may add that skip rule, or a warning on the card, in a **later version** of practice signals with its own track record. Still "Practice — not validated". v1 is untouched.
- **NO_EFFECT_SHOWN or UNDERPOWERED:** no rule changes. The index may still be shown on the desk as information, with the source named beside it as its terms require.
- **Reported for information in every case:** results by index band (0–25, 26–45, 46–54, 55–74, 75–100†), by setup, timeframe, side, coin and year; the number of spells; the pooled 2022–2026 figure.

### 8. If point-in-time cannot be established
- **If the revision check fails or cannot be run** (no independent dated copies found): the study still runs, but a HELPS is recorded as **HELPS_ON_VENDOR_HISTORY** and changes nothing. It becomes usable only after our own stored daily values cover at least 180† days and match the vendor's history for those days on at least 99†% of them.
- **If the publication check fails:** the one-day-older value is used throughout (section 2).

### 9. Counted trials
**2 ledger rows** (F1, F2), each counting toward N, added when a result exists (including UNDERPOWERED at the count step). The v1 outcomes belong to the targets study and add no row here.

### 10. Reasons a fully fair test is not possible, stated now
1. **Past values may have been revised,** and the vendor does not say. Section 8 limits what a result can do.
2. **The method has changed** (surveys paused; possibly more). The index of 2022 may not be the index of 2026.
3. **Few independent cases.** Extremes cluster into spells, and one spell (for example a long bear-market fear) can supply most of the "extreme fear" signals. The bounds will be wide.
4. **The index is made from Bitcoin's price, volatility and volume.** Conditioning on it is partly conditioning on recent trend and volatility, which the signals' own trend part already touches. A HELPS would not show that "sentiment" is the cause.
5. **One index for nine coins,** none for gold.
6. **Everything inherited from the targets study:** worse-case fills inside a minute, few signals because of the cost rule, history differing from the live engine, funding left out.
7. **The two rules are mirror images.** If the index is irrelevant, each has about an even chance of looking better than "take all" on development. The gate and the 5% / 67 level are what protect against that.

### 11. Data hygiene
The index history is small, but the vendor's terms ask for clear attribution and do not grant redistribution. The downloaded history and any dated copies stay on the operator's disk; only aggregate results are posted. No key exists.

### Decisions for the owner
1. **Approve the pre-registration as written?** The † numbers can be changed now, not later.
2. **Confirm XAUUSDT is left out of the test** (shown separately)?
3. **Confirm the order in section 5:** this text approved before the targets study reads its sealed window?

**Owner: reply "fear-greed-prereg approved" (or give changes).**

---
_Prepared by Claude (research and statistics review). Draft only: no code, no data read, no run, no ledger rows, no approval implied._


---
_Generated by [Claude Code](https://claude.ai/code)_

---

## How the build reads points the text leaves open

Each is the stricter or more literal reading. None changes a † number.

1. **Where v1's results come from.** The targets study (`practice-signal-targets-v1`) writes each entered signal's v1 result to `signal-targets-v1-outcomes-development.json` and `signal-targets-v1-outcomes-sealed.json` (R after costs at 1× and at 1.5× costs, as v1's tracker gave it) and records each file's sha256 in its own report. This study reads those two files and the targets study's signal list, checks the sha256, and simulates nothing. A file that does not match is refused.
2. **The time `t` of a signal** is the close of its setup candle, in UTC. Day `D` is that time's UTC date. It uses the value stamped `D` if the time of day is 01:00:00 or later, otherwise the value stamped `D−1`. If the publication check fails, every signal uses `D−1`.
3. **Publication check, exactly.** The poll looks at the API once a minute from 23:45 to 01:05 UTC and stores each look with the time it was made (the operator PC's clock; the server's own `Date` is stored beside it). For a midnight `D`: **on time** if a look between 00:00 and 01:00 showed the value stamped `D`; **late** if no look in that hour showed it and there was a look in the hour's last two minutes; otherwise **not observed**, which counts for nothing. PASS needs 7 on-time midnights and no late one. One late midnight is a FAIL. Until one of the two is reached, no later stage starts.
4. **A day's value.** A day is the UTC date of the value's timestamp. A day the history lists twice with different values has no value.
5. **Revision check, exactly.** A dated copy is a file made on a known date that holds index values: a web-archive capture of the API (fetched by the stage, one per capture day) or a file the operator adds. A value stamped after the copy's date is ignored. A **compared day** is a day from 2022-01-01 to 2026-11-30 held by the downloaded history and by at least one copy; it **differs** if any copy's value is not the history's. The check can be run only with at least 2 copies of different dates, at least 200 compared days, and at least one compared day in each year 2022 to 2026 ("spread over"). Then PASS if at most 1% of compared days differ, otherwise REVISED. If it cannot be run it is NOT_ESTABLISHED. REVISED and NOT_ESTABLISHED both lead to section 8.
6. **UNAVAILABLE.** The share of missing days is taken per window (development, sealed), over the window's own calendar days.
7. **Spells.** Two extreme days of the same kind with at most 3 other days between them (not extreme of that kind, or with no value) are in one spell. A signal belongs to the spell of the day whose value it uses. The go/no-go counts the spells, of either kind, that hold at least one entered sealed signal the rule would skip.
8. **The compared signals** are v1's entered signals of the nine crypto coins that have an index value. Under a rule each is either skipped or kept; "kept" is every compared signal the rule does not skip.
9. **Bootstrap.** Months are UTC calendar months of the entry minute. A resample draws as many months as there are (months holding a compared signal), with replacement; its statistic is the average R of the kept minus the average R of the skipped among the signals drawn. A resample with no kept or no skipped signal has no value and is counted as worse than any value, so a rule whose skipped signals sit in too few months cannot pass. The lower bound is the percentile bound the repository's other studies use (`statistics_v2`): with `max(20,000, 100 ÷ q)` resamples, the value at position `q ×` resamples, `q` = 5% / 67. "Also above zero at 1.5× costs" is the same bound on the same signals' R at 1.5× costs.
10. **The development gate** uses the point estimate at 1× costs. A rule that is UNDERPOWERED at the count step has no development or sealed figure computed; a rule stopped at the gate has no sealed figure computed. v1's own results by index band (all, longs, shorts) and by setup, timeframe, side, coin and year are given in every case; what a rule would skip is split out in those tables only for a rule that was run in that window.
11. **Order (section 5).** The sealed stage starts only if the targets study's freeze record and its sealed v1 outcome file exist. The owner approved this text on 2026-12-20, before the targets study had been run at all; the sealed report says so.
12. **Section 8, our own record.** The poll log is our own stored record: for each day, the value first seen on that same day. The `own-record` stage compares it (and any later record in the same format) with the vendor's history as it then is: USABLE with at least 180 days stored and at least 99% of them matching.
13. **Method changes** are entered by the operator in `method-changes.json` (date, change, source) before the counts stage; the history report lists them and the sealed report lists those inside the windows.
14. **Data hygiene.** The history, the poll log and the copies stay in the operator's data folder. Reports hold dates, counts and averages; no index value is written to a report.

---
_Prepared by Claude under owner direction (ADR-0032). Research only: nothing here is validated._

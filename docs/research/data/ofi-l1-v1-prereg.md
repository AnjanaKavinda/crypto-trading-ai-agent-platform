<!-- claude-question:h1-l1-prereg -->
## Draft pre-registration: `futures-ofi-l1-v1` (H1-L1: level-1 order-flow imbalance and microprice, for owner approval)

**Status: APPROVED with two changes** by the owner on 2026-12-16 (`owner-answer:h1-l1-prereg`). This text was updated in place for those changes (the TFI formula and the row ordering in §2) and is now fixed. Research only. It follows sections (d) and (e) of `claude-note:orderflow-hybrid-r1-amendment` and `owner-answer:orderflow-hybrid-r1-section-e`. **Numbers I chose are marked †.** No data was read.

**What this study can and cannot say.** It tests whether level-1 order flow predicts the next 15 minutes beyond price and volume, and whether the predicted move is large enough to matter. **It gives no trading verdict, has no PASS, and nothing from it is actionable.**

### 1. Data
- **Book:** Binance public USDⓈ-M `bookTicker` daily files for BTCUSDT and ETHUSDT, 2023-05-16 → 2024-03-30, each with its `.CHECKSUM`. The operator confirms the file header before the first run.
- **Prices and volume:** public 1m klines of the same perpetuals (close and taker-buy volume).
- **No aggregate trades are read.** No sweep-and-reclaim event or outcome is computed or viewed.

### 2. Definitions (per coin; t is a minute boundary in UTC)
Each `bookTicker` row is one event n, with best bid and ask prices `Pb`, `Pa` and sizes `qb`, `qa`. **Rows are ordered and windowed by the row's `transaction_time`.** `event_time` is used only if a file has no `transaction_time`, and the report states which was used. Rows with the same time keep their file order.
```
e_n =  1[Pb_n >= Pb_n-1] * qb_n  -  1[Pb_n <= Pb_n-1] * qb_n-1
     - 1[Pa_n <= Pa_n-1] * qa_n  +  1[Pa_n >= Pa_n-1] * qa_n-1
```
- **`nOFI(t)`** = the sum of `e_n` over (t−300 s, t] ÷ the time-weighted mean of `(qb + qa) ÷ 2` over the same window.
- **`I1bar(t)`** = the time-weighted mean of `(qb − qa) ÷ (qb + qa)` over (t−60 s, t].
- **`R(t)`** = ln of mid at t over mid at t−300 s, where mid = (Pb + Pa) ÷ 2 from the last row at or before that time.
- **`TFI(t)`** = (2 × Σ taker-buy volume − Σ volume) ÷ Σ volume, where each Σ is over the five 1m klines in (t−300 s, t]. It is a ratio of sums, not a sum of per-minute ratios.
- **Outcome `y(t)`** = ln of mid at t + 900 s over mid at t, in basis points. Outcomes at 300 s and 3,600 s are reported descriptively and decide nothing.
- **Standardising:** each feature is turned into a z-score using its mean and standard deviation per coin on the calibration window.

### 3. Valid grid points
A grid point is dropped, and counted, if in its feature window or outcome window any gap between consecutive rows exceeds 60† seconds, if a 1m kline is missing, or if the day's checksum failed. Nothing is filled or interpolated.

### 4. Windows
| Window | Dates | Use |
|---|---|---|
| Calibration | 2023-05-16 → 2023-06-14 | Feature means, standard deviations and percentiles only. No outcome is computed |
| Development | 2023-06-15 → 2023-12-31 | One run of the tests below, posted |
| Sealed | 2024-01-01 → 2024-03-30 | Read **once**, only after the freeze record's sha256 is posted |

**Freeze record:** the code commit, the calibration means, standard deviations and thresholds per coin, and this text's hash. It is written after the development run and before any 2024 file is downloaded.

### 5. Predictive test
- **Model**, on all valid grid points of both coins, with a separate intercept per coin: `y = a + b0·zR + b1·zTFI + b2·zOFI + b3·zI1bar`.
- **Hypothesis:** `b2` > 0.
- **Inference:** stationary bootstrap over whole UTC days, mean block 3† days, seed 20261216†, computed from each day's sums so every resample is exact. One-sided lower bound at **5% / 49**, with 98,000 resamples. The level is fixed at N = 49 whatever order the studies run in.
- **Baselines reported beside it:** the fit with `zR` alone, with `zR` and `zTFI`, and the full model, with each one's explained share.
- **Development gate:** the sealed window is read only if `b2`'s point estimate on development is above zero. Otherwise the result is `NOT_CONFIRMED` on development and the 2024 files are never downloaded.

### 6. Signal events and the economic floor
- **Long event at t** (short mirrors): `nOFI(t)` at or above its 90th† percentile (calibration, per coin); the level-1 OFI has the same sign in each of the five† one-minute sub-windows; and `I1bar(t)` > 0. At most one event per coin every 15† minutes.
- **Floor:** the mean of `y` over sealed events, taken in each event's direction, must be at least **0.04†%**. That is a maker round trip at 2 bps a side, the regular-user rate in Binance's fee FAQ; the live fee table was not opened, so it remains an assumption.
- At least 300† sealed events are needed to judge the floor.

### 7. Sample minimum
At least 60† valid sealed days per coin and at least 10,000† non-overlapping 15-minute windows in total (90 days give 17,280). Below that the result is `UNDERPOWERED`.

### 8. Outcomes
| Outcome | Condition | What follows |
|---|---|---|
| `NOT_CONFIRMED` | The development gate is missed, or the sealed lower bound of `b2` is at or below zero | The H1 family has no historical support. Whether to keep waiting for the recorder's 10-level test is the owner's decision |
| `PREDICTIVE_CONFIRMED_BELOW_FLOOR` | Lower bound above zero, but the event move is below 0.04% | Real but too small to trade, even with passive entries. The family stops for trading |
| `PREDICTIVE_CONFIRMED_ABOVE_FLOOR` | Lower bound above zero, the event move at least 0.04%, and at least 300 events | The execution policies (H4, H5) are worth pre-registering. Still not actionable |
| `UNDERPOWERED` | A sample minimum is missed, or too few events to judge the floor | No conclusion |

Reported in every case: all coefficients; results by coin and by month; long and short events separately; the 5-minute and 60-minute outcomes; the share of dropped grid points.

### 9. Count, storage and build
- **Trial count:** one idea, counted. The ledger row is added when a result exists.
- **Storage:** one raw day per coin at a time: download, verify the checksum, reduce to a per-minute feature file (OFI sum, time-weighted size, time-weighted imbalance, mid at the minute boundary), write the manifest, delete the raw file. About 100 GB passes through in total (my estimate from the listed sizes); only small feature files remain.
- **Build (Lane E):** a bookTicker reducer and a runner with three stages: development, freeze, sealed. The sealed stage refuses to run without the freeze record, and refuses a second run.

### 10. Honest expectation
The source paper describes order flow moving price at the same moment, not afterwards. Past order flow may well add little to the next 15 minutes once price and volume are included, and where it does, the move is often smaller than costs. `NOT_CONFIRMED` or `BELOW_FLOOR` is the likely result. Either would be useful: it would settle the H1 family in weeks.

### Approved next steps
- **The Lane E build and the development-window download** (2023-05-16 → 2023-12-31) are approved: one raw day at a time, raw deleted after reduction.
- **The 2024 files are held** until the freeze record's sha256 is posted.

---
_Prepared by Claude (research and statistics review). Pre-registration text only: no code, no data read, no run._


---
_Generated by [Claude Code](https://claude.ai/code)_

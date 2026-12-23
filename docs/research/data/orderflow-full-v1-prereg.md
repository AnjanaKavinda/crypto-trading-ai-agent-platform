<!-- claude-question:full-orderflow-prereg -->
## Pre-registration: `futures-orderflow-full-v1` (revision 2, approved by the owner with one change, 2026-12-18)

**Status: APPROVED TEXT. The owner approved revision 2 with one change (source B is information only; sections 3, 10, 12–14); see `owner-answer:full-orderflow-prereg`. This comment was updated in place and is now fixed. Only step 0 may be built now.** Research only; live trading stays off; no order path; **no exchange key of any kind**. V2 framework. **Every number I chose is marked †.** No data was read to choose any of them.

**What changed from revision 1.** Per `owner-answer:full-orderflow-free-sources` (issuecomment-7829810637) the Binance tick-level key data is replaced by two free sources, each with its own cells; a no-outcome validation (step 0) with thresholds fixed here comes first; and a cell counts toward N only if it has a trading test. His decisions 2, 3 and 4 are kept (section 16).

**Read this first.** Track A, sweep-and-reclaim and H1-L1 all went against order flow as a tradable edge on these markets. This study asks whether deeper book data changes that. My expectation is in section 15.

### 1. Sources
| | Source A: Binance public archive | Source B: CryptoHFTData |
|---|---|---|
| What | USD-M `bookDepth` (total resting size within ±1% to ±5% of price, in snapshots), `aggTrades`, `metrics` (open interest, long/short ratios), klines, mark, funding | Binance USD-M full order book: snapshots plus every per-level change |
| Access | No account, no key | Free account; vendor key in the local `.env` only |
| History | Long | From about 2025-06-28 |
| Licence | Public | Personal research; no redistribution of raw data |

**Not verified by me, settled in step 0:** B's exact start date for futures, its coin list and XAUUSDT coverage; B's licence wording (I could open the vendor's front page but not its licence page; the operator reads it once before any download); whether `bookDepth` exists for XAUUSDT; the snapshot spacing of `bookDepth`. XAUUSDT's launch on 2026-01-05 is from news reports.

**Trade flow, prices, mark and funding come from Binance's archive in every cell of both sources.** B's own trade files are used only to validate B.

### 2. Coins
BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, XRPUSDT, DOGEUSDT, ADAUSDT, LINKUSDT, AVAXUSDT, XAUUSDT. A coin that fails step 0 for a source is dropped **for that source only**. A source with fewer than 6† usable coins is dropped entirely.

### 3. Families and cells (separate per source)
| Cell family | Source | Claim | Timeframes |
|---|---|---|---|
| **A1** Band imbalance | A | More resting bids than asks within 1†% of price during a bar is followed by a rise | 15m, 1h, 4h, 1d |
| **A2** Liquidity added or withdrawn in the band | A | Bids being added and asks pulled within 1†% of price is followed by a rise | 15m, 1h, 4h, 1d |
| **A3** Band imbalance with trade flow | A | When A1 and the aggressive trade flow agree, the move is larger | 15m, 1h, 4h, 1d |
| **B1** Multi-level order-flow imbalance | B | Net buying pressure across the top 10† levels is followed by a rise | 15m, 1h, 4h |
| **B2** Per-level liquidity added or withdrawn near price | B | Bids added and asks pulled within 0.05†% of price is followed by a rise | 15m, 1h, 4h |
| **B3** Full book with trade flow | B | When B1 and the aggressive trade flow agree, the move is larger | 15m, 1h, 4h |

- **21 cells:** 12 on A, 9 on B. No hypothesis is tested on both sources; A and B measure different things on different dates.
- **1d is excluded on B.** B's sealed window is 244 days. One position per coin held 8 days allows at most about 300 trades across ten coins, which is the sample minimum itself, so every 1d cell on B would be UNDERPOWERED by construction.
- **Open interest is not a family.** I decided against the optional OI cell: it is positioning, not order flow, it would add four cells, and CP-F already tested a positioning idea. The OI change over the signal bar is reported beside each cell's results, for information only.
- Each cell has a **predictive part** and, where the cost rule allows, a **trading test**.
- **Source B is information only (owner's change).** Its nine cells are run and reported in full, with the same rules, but they cannot receive PASS_TO_FORWARD or any other verdict, get no ledger row and do not count toward N. They can show a clear failure or justify a later forward study. **Only source A cells can be judged.**

### 4. Windows
| Window | Source A, nine crypto coins | Source B, nine crypto coins | XAUUSDT, both sources | Use |
|---|---|---|---|---|
| Calibration | 2024-04-01 → 2024-06-30 (91 d) | 2025-07-01 → 2025-09-30 (92 d) | 2026-01-05 → 2026-03-31 (86 d) | Score means, standard deviations, percentiles. **No outcome** |
| Development | 2024-07-01 → 2025-06-30 (365 d) | 2025-10-01 → 2026-03-31 (182 d) | 2026-04-01 → 2026-07-31 (122 d) | One run; gate only |
| Sealed | 2025-07-01 → 2026-11-30 (518 d) | 2026-04-01 → 2026-11-30 (244 d) | 2026-08-01 → 2026-11-30 (122 d) | Read **once**, only for cells that pass the gate |

- **Spent or explored data is avoided:** everything starts after 2024-03-30 (H1-L1's spent window), and no 2021–2023 order-flow data is used.
- **Protected data used:** aggTrades from 2024-04-01 (approved, section 16).
- **Short-history coin (XAUUSDT):** its own windows, its own calibration; in every pooled figure it takes part only on the dates of its own window of that kind. If a source does not cover it, it is dropped for that source.
- **A coin whose source-B coverage starts after 2025-07-01** is judged by the step 0 coverage thresholds like any other gap.
- **A's sealed window overlaps B's windows in time.** That is acceptable because every rule of every cell is frozen before the first result of either source.

### 5. Scores
**Source A (`bookDepth`).** `Bid1` and `Ask1` are the resting size within 1†% below and above price at a snapshot.
- **`A1(bar)`** = average over the bar's snapshots of (`Bid1` − `Ask1`) ÷ (`Bid1` + `Ask1`), in quote value.
- **`A2(bar)`** = (`NetAddBid` − `NetAddAsk`) ÷ (bar average of `Bid1` + bar average of `Ask1`), in coin units, where `NetAddBid` = `Bid1` at the bar's last snapshot − at its first + aggressive **sell** volume in the bar (sells consume bids, so they are added back), and `NetAddAsk` likewise with aggressive **buy** volume.
- **Valid bar:** at least 80†% of the snapshots expected at the spacing measured in step 0, and every snapshot passes the sanity checks of step 0.

**Source B (full book).** The book is rebuilt from snapshots and changes. `pb_m, qb_m, pa_m, qa_m` are the price and size at level `m` (1 = best).
- **`B1(bar)`:** between consecutive book updates, per level 1–10†: bid flow is `+qb_m` (new) if the bid price rose, the change in `qb_m` if unchanged, `−qb_m` (old) if it fell; ask flow mirrors (`+qa_m` new if the ask price fell, the change if unchanged, `−qa_m` old if it rose). `e_m` = bid flow − ask flow. `B1` = (sum of `e_m` over the bar and the 10 levels) ÷ the bar's time-average of half the summed size of those 10 levels on both sides.
- **`B2(bar)`:** as `A2`, with `Bid` and `Ask` being the summed size of every level within 0.05†% of the mid, read at the bar's first and last second.
- **Valid bar:** at least 95†% of its minutes valid. A minute is valid when the book is known for at least 57† of its 60 seconds (no unrecovered sequence gap), never crossed, and its closing mid is within 0.1†% of the 1m kline close.
- **Why B2's band is narrow.** As I understand Binance's API, a book snapshot holds at most 1,000 levels a side, which for BTC is about 0.1% of price. The far book in a rebuilt history may therefore be incomplete. B's cells use only the top 10 levels and the nearest 0.05%. Step 0c measures this.

**Both.** `TFI(bar)` = (aggressive buy − sell volume) ÷ total, from aggTrades. Each score becomes a z-score with its own coin's and timeframe's calibration mean and standard deviation; percentiles are nearest-rank on calibration.

### 6. Signals (at the close of each valid bar; shorts mirror)
| Families | Long signal |
|---|---|
| A1, A2, B1, B2 | the score at or above its 90th† percentile (short: at or below the 10th†) |
| A3, B3 | the book score (`A1` or `B1`) and `TFI` both at or above their 80th† percentiles (short: both at or below the 20th†) |

### 7. Predictive part (all cells; information only)
`y = a + b0·zR + bS·zScore`, pooled over coins with a coin intercept; `y` is the next bar's return in bps, `zR` the current bar's return, `zScore` the cell's score (for A3 and B3 the average of the book z-score and `zTFI`). Stationary bootstrap over UTC days (mean block 3† days; 10† for 1d), seed 20261218†, one-sided 5% lower bound. **It is reported, receives no verdict, is not counted, and cannot be promoted.** Anything it suggests needs a new pre-registration on other data.

### 8. Trading test
- **Entry:** market, at the open of the bar after the signal. One position per coin per cell.
- **Stop:** 2† × ATR14 of the cell's timeframe; that distance is R. **Target:** 2†R. **Time exit:** the open of the 9th† bar after entry.
- **Worse outcome assumed:** a 1m bar touching both stop and target is a stop; a bar opening beyond the stop exits at the open.
- **Book:** 1,000 USDT per cell, one tenth† of equity per coin, 1× isolated, Decimal; funding as settled; liquidation on the 1h mark.
- **Costs:** taker 5 bps a side; slippage 3 bps a side (BTC, ETH) or 5† bps (others, XAUUSDT included). Round trip 0.16% or 0.20%; a 1.5× run is judged too. XAUUSDT's costs are an assumption.

### 9. Cost rule: costs at most 10% of risk, by skipping trades
- **Per trade:** a signal is traded only if R ≥ 1.6% (BTC, ETH) or R ≥ 2.0% (others). Otherwise it is skipped and counted. Stops are never widened to fit.
- **Per cell:** a cell has a trading test only if, at the counts step, at least 200† development signals pass that check on at least 60† distinct dates. Otherwise it is `NOT_TRADABLE_BY_COST`: predictive part only.
- **Expectation:** the 15m cells, and probably the 1h cells, will be `NOT_TRADABLE_BY_COST`. The counts decide.

### 10. Counting toward N, and the statistical bar
- **Only source A cells with a trading test count.** That is decided at the counts step, before any outcome exists. Predictive-only cells and every source B cell are information and get no ledger row.
- **N range:** 50 (no A cell tradable) to **62** (all 12 A cells). My guess is 3 to 9. The exact number `k` is written into the freeze record, and every counted test is then judged at **5% / (50 + k)**, fixed whatever order other studies run in.
- **This differs from H1-L1,** where a predictive-only study was a counted trial. Here predictive parts and source B cells cannot produce any verdict, which is what makes leaving them uncounted acceptable.
- **The bar for source A, stated in advance** (518 sealed days; annualised Sharpe needed for the edge test, and the smallest Sharpe detected four times in five):

| | Sharpe needed | Detected four times in five |
|---|---:|---:|
| k = 1 (N = 51) | 2.60 | 3.31 |
| k = 12 (N = 62) | 2.65 | 3.35 |

The target is 1.0, so a real but ordinary edge on source A would end as UNDERPOWERED, not as a pass.
- **Source B, for information.** Its trading figures are reported with a plain one-sided 5% bootstrap bound, labelled information. On 244 sealed days even that plain bound needs a Sharpe of about 2.0.

### 11. Step 0: data validation (no return, no outcome; thresholds fixed here)
Run per source and coin, over the study windows unless stated. Every threshold below is †.

**a) Integrity**
| Check | Threshold |
|---|---|
| Binance `.CHECKSUM` matches (A, and all Binance files) | every file; one re-download allowed, then the day is missing |
| Timestamps never go backwards after the stated sort | 100% of files |
| `bookDepth` sanity: sizes positive; total within 2% at least the total within 1%, and so on outward | at least 99.5% of snapshots in a day, or the day is invalid |
| B crossed book (best bid ≥ best ask) | at most 0.1% of seconds in a day, or the day is invalid |
| B exact duplicate rows | removed and counted; more than 1% in a day makes the day invalid |
| B sequence gaps | each gap ends validity until the next snapshot; counted by cause (vendor-listed outage, re-snapshot, unexplained) |
| Valid days per window | **PASS** at least 95%; **LIMITED** 80% to 95% (invalid days excluded and listed); **FAIL** below 80% in any window |

**b) Official cross-checks** (B's trades against Binance; on the 1st and 15th† of each month in B's windows, per coin)
| Check | Threshold |
|---|---|
| Per minute, B's buy volume and sell volume against aggTrades | within 0.5% each, in at least 99% of minutes |
| Per minute, trade count | compared only if B's stream is the aggregated one; same threshold |
| aggTrades and B trade prices inside the 1m kline's low to high | at least 99.9% of minutes |
| aggTrades volume and buy volume against the 1m kline's volume and taker-buy volume | within 0.1%, in at least 99.9% of minutes |
| Result | all met: PASS. B's volume check missed but above 95%: LIMITED. Below: FAIL for that coin on B. An aggTrades-against-kline failure makes that **day** invalid for both sources |

**c) Cross-source** (B's book summed into ±1% to ±5% bands against `bookDepth` at matching timestamps; same sample days, and every day of any 2025 period where `bookDepth` is reported anomalous)
| Check | Threshold |
|---|---|
| Relative difference per band and side | median at most 2%, and at least 95% of snapshots within 10% |
| If the ±1% band agrees | both sources corroborated on that day |
| If B is lower in the far bands only | recorded as B LIMITED (near-price only). Not a failure: B's cells use only the nearest 0.05% |
| If the ±1% band disagrees on a day | that day is **invalid for source A** when B passed (a) on that day; if B also failed (a), the day is invalid for both |
| A coin with more than 20% of sampled days invalid for A this way | FAIL for A |

**d) Ground truth** (B against our own OF5 recorder: BTC, ETH, SOL, BNB from 2026-12-10; at least 3† overlapping days per coin on which the recorder passes its own quality check, issue #706. These days lie outside every study window and are downloaded for validation only)
| Check | Threshold |
|---|---|
| Best bid and best ask equal at matched whole seconds (same or adjacent second) | PASS at least 99%; LIMITED 95% to 99%; FAIL below 95% |
| Summed size of the top 10 levels a side | median difference at most 2%; at least 95% of seconds within 10% |
| Band totals within the recorder's band | same thresholds |
| Result | a FAIL on best bid and ask for two or more of the four coins drops **source B entirely**. Otherwise the worst label applies to B for all coins, since the other six cannot be checked this way |

**Outcome per source × coin: PASS / LIMITED (usable, with the stated exclusions) / FAIL (dropped).** The worst label across a) to d) applies. The step 0 report is posted before anything else is built on the data. Thresholds are not changed after it; a source or coin that fails stays out.

### 12. Steps and gates
| Step | What happens | Outcome computed? |
|---|---|---|
| 0 | Validation, section 11; projected time and volume | no |
| 1 | Reduce calibration and development; scores, thresholds, signal counts, cost-rule counts; the list of trading cells and `k` | no |
| 2 | **Freeze:** code commit, thresholds, usable coins per source, trading cells, `k`, this text's hash; sha256 posted | no |
| 3 | Development run, per coin pair as each lands; then the pooled gate per cell | yes |
| 4 | Sealed download and run, per source: only if at least one trading cell of that source passes its gate; only passing cells; once | yes |

- **Development gate, trading cell (both sources):** at least 100† trades, and pooled net per trade above zero at 1× and 1.5×. A source A cell that misses is finished: FAIL on development. A source B cell that misses is reported as "negative on development (information)" and its sealed window is left unread, which keeps it for any later study.
- **Predictive parts** are computed on development always, and on sealed data only for cells whose trading test goes to sealed.
- **If step 0 projects more than 30† days of wall time,** the owner chooses before step 1 between going ahead and halving source A's windows (development 2025-01-01 → 2025-06-30; sealed 2025-07-01 → 2026-06-30; calibration 2024-10-01 → 2024-12-31). No other date change is allowed.

### 13. Sealed tests for a source A trading cell (V2)
- **Sample:** at least 300† trades and at least 200† daily observations.
- **Result:** mean daily net return and expectancy per trade above zero at 1× and 1.5×; annualised Sharpe at least 0.5.
- **Risk:** max drawdown at most 25%; no liquidation.
- **Edge:** stationary block bootstrap on the cell's pooled daily net returns, mean block 10† days, seed 20261218†, lower bound above zero at 5% / (50 + k).
- **Source B cells** get the same figures computed and reported, with the plain 5% bound of section 10, and no verdict.

### 14. Freeze, parallel running, verdicts, hygiene
**Freeze and workers**
- **Frozen before the first result:** every rule here, the code commit, all thresholds. The code refuses step 3 without the posted freeze sha256, and refuses if the code or this text changed.
- **Five workers, two coins each:** (BTC, ETH), (SOL, BNB), (XRP, DOGE), (ADA, LINK), (AVAX, XAU).
- **Each pair's tables may be read as they land.** After the first result: no change of rule, threshold, date, coin or cost; no coin dropped or added; no worker stopped because of what another showed.
- **The pooled gates and verdicts are computed only when all five pairs are in.** A pair's tables are not a verdict.

**Verdict per source A trading cell (one ledger row each), in order**
1. **UNAVAILABLE:** fewer than 60†% of bars valid for more than half the usable coins, or a mark gap while a position is held.
2. **UNDERPOWERED:** a sample minimum is missed.
3. **FAIL:** the development gate is missed; or on sealed data net is at or below zero at 1× or 1.5×, Sharpe is below 0.5, or a risk limit is breached.
4. **PASS_TO_FORWARD:** every sealed hurdle met.
5. **UNDERPOWERED:** only the edge test is missed.

**Pooled verdict per family (A1, A2, A3; no per-coin verdicts).** A family passes if any of its trading cells passes; otherwise it is reported as not passed with its cells listed. Judging every counted test at 5% / (50 + k) already pays for choosing among timeframes and families.

**Source B families (B1, B2, B3): no verdict.** Each is reported in full with one of three information labels: "negative" (development gate missed, or sealed net at or below zero), "not negative" (sealed net above zero at 1× and 1.5×), or "not tradable by cost". "Not negative" is not a pass; it can only support a proposal for a new, pre-registered forward study.

**Reported for information only:** every figure by coin, timeframe, side and month; invalid-bar shares; signals skipped by the cost rule; the predictive coefficients; the OI change at signals. None of it can be promoted. Forward confirmation is required after any pass. After a fail there is no second version from sealed results.

**Data hygiene**
- **No exchange key exists in this study.** The vendor key for source B stays in the local `.env`; it is never printed, logged, committed or posted. Signed or tokenised download links are not logged; logs carry only coin, date, size and sha256.
- **One raw day (or hour file) at a time per worker:** download, checksum, reduce to feature files, write the manifest line, delete the raw file.
- **No raw file and no per-day feature file goes to GitHub,** for either source. Only aggregate results are posted. No local path with a user name is posted.

### 15. Honest expectation
Low. H1-L1 found a level-1 effect of a fraction of a basis point on unseen data. Source A's band depth is a coarse measure, sampled every half minute or so, and the timeframes the cost rule allows are the ones where book data is least likely to add to price itself. Source B is the right data for the question but too short to judge, which is why it is information only. The most likely result is no family passing. What the study can deliver is a clean, validated answer on ten coins, and, from step 0 alone, knowledge of how far two free data sources can be trusted.

**This study produces no trading signal and no strength score.**

### 16. Decisions
**Already approved by the owner and kept** (his message of 2026-12-18 09:40):
- Decision 2: use of the protected 2024+ aggTrades, from 2024-04-01.
- Decision 3: step 0 → counts → freeze → development.
- Decision 4: XAUUSDT is dropped wherever it is not covered.

**Answered by the owner on 2026-12-18 10:01** (`owner-answer:full-orderflow-prereg`):
1. Revision 2 approved, with one change: source B cells are information only, cannot pass and do not count toward N.
2. Confirmed: no OI family (OI change reported per signal for information), and no 1d cells on source B.

---
_Prepared by Claude (research and statistics review). No code, no data read, no run, no ledger rows. The approval is the owner's, recorded in `owner-answer:full-orderflow-prereg`._


---
_Generated by [Claude Code](https://claude.ai/code)_


---

# Clarification 1, 2026-12-18

Appended as approved (#516, issuecomment-7831800237; `owner-answer:full-orderflow-clarification-1`, issuecomment-7831844262). The approved text above is not edited.

<!-- claude-note:full-orderflow-clarification-1 -->
## Clarification 1 (2026-12-18) to the approved pre-registration `futures-orderflow-full-v1`

**Status: APPROVED by the owner on 2026-12-18 with one addition (part 2g, the recorder as second source); see `owner-answer:full-orderflow-clarification-1`. This comment was updated in place and is now fixed. It is part of the approved pre-registration.** It was written before any data was read (PR #759's description confirms no real data was opened), and it answers the two points in that description.

Every number I chose is marked †.

### 1. The 2025 `bookDepth` anomaly (source A)
**The problem.** The reported fault (binance-public-data issue #431) is that `notional ÷ depth`, the average price of the resting size, lies far from the market price: about 82,000–85,500 for BTCUSDT on 2025-05-19 when price was about 103,000. The reporter lists scattered dates from 2023-01-09 and a cluster from 2025-04-19 to 2025-05-19. The page shows no reply or fix from Binance. Source B starts later, so check c) cannot test those days, and check a) as written looks only at sizes.

**The rule (two parts, both decided now).**
- **1a. Excluded by rule.** For source A, **every bar from 2025-04-19 to 2025-05-19 inclusive (31 days) is invalid, for all coins.** No score, signal or regression point exists there. A position already open simply runs to its exit on prices, as with any invalid bar. Development for source A is therefore 334 days, not 365. The count thresholds, the gate and every other number stay as approved.
- **1b. A new integrity check in step 0 a), on every source A day, in and out of the cluster.** For each snapshot and each band, the implied price `notional ÷ depth` must lie inside that band, with the minute's price range allowed for:
  - bid band −k%: between (1m low) × (1 − k%) and the 1m high;
  - ask band +k%: between the 1m low and (1m high) × (1 + k%).

  A day needs at least 99.5†% of its snapshots to pass in all bands, or the day is invalid for source A. The threshold is the same as the existing size check. The step 0 report gives the pass share per coin and month, and separately for the excluded cluster, so we can see what the fault looks like.

**Why both.** The exclusion removes the known bad period without needing data to justify it. The check tests the same fault everywhere else, since the report lists earlier scattered dates and other coins may be affected.

### 2. The cross-source check c) and source B's shallow snapshots
**The problem.** The vendor states its book snapshots hold 500 levels a side, not the 1,000 I assumed. Levels beyond a snapshot are unknown until they change. Where 500 levels do not reach 1% from price, B reads low inside ±1%, and the text would then mark the day invalid for source A although A is not at fault.

**The restated rule (replaces the ±1% lines of section 11 c).**
- **2a. Reach.** For each coin, side and source B snapshot, the reach is the distance from the mid to the 500th (farthest) level, in percent of the mid.
- **2b. Compare only what B fully covers.** At a `bookDepth` timestamp, band ±k% is compared only if the most recent source B snapshot before it reached at least k% on that side. Otherwise that band at that timestamp is **not comparable** and is skipped and counted. The agreement thresholds are unchanged (median difference at most 2%, at least 95% within 10%).
- **2c. A day counts for c)** only if at least 50†% of its ±1% timestamps are comparable. Otherwise the day is "not comparable": it is neither corroborated nor made invalid.
- **2d. A day is made invalid for source A** only on a comparable day where the ±1% band disagrees and B passed a) that day. The 20% rule (a coin with more than 20% of sampled days invalid this way fails for A) now counts only comparable days.
- **2e. If B's reach is narrower than A's band for a coin** (fewer than 20†% of its sampled days comparable): check c) is **NOT COMPARABLE** for that coin. It cannot fail source A and it cannot corroborate it. Unless the recorder comparison in 2g runs, source A for that coin then rests on check a), including the new implied-price check, and on the kline reconciliation in b). Its step 0 label is then **at best LIMITED**, with the stated limitation "band depth not cross-checked against a second source". LIMITED excludes nothing; it is a caution carried into every report.
- **2f. Reported per coin:** the reach (5th percentile, median) per side; the share of timestamps and days comparable; how often B was the lower one.
- **2g. The recorder as second source (owner's addition).** Where source B is NOT COMPARABLE for a coin and the coin is one the OF5 recorder holds (BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, from 2026-12-10), source A's ±1% bands are compared with the recorder's book on overlapping days.
  - **Where it can compare:** a band at a timestamp is compared only if the recorder's book reaches that band on that side; otherwise it is skipped and counted.
  - **If the comparison runs, it can corroborate or fail A for that coin as the B check would.** _My reading of "as the B check would", so that it is reproducible:_ the same agreement thresholds (median difference at most 2%, at least 95% within 10%); a day counts only if at least 50†% of its ±1% timestamps are comparable; the comparison "runs" if at least 3† recorder days count, taken from days on which the recorder passes its own quality check (#706), the same days as check d) where possible; if more than 20% of the counted days disagree, source A **fails** for that coin; otherwise A is **corroborated** for that coin and is no longer held to LIMITED by 2e.
  - **If it cannot run either** (the recorder's book does not reach ±1%, or fewer than 3 days count): A stays at best LIMITED for that coin, as in 2e.
  - **One limit to keep in view:** the recorder's days are in December 2026, after every study window. A pass here shows the archive's band depth is built correctly now; it cannot show the 2024–2026 files were. The report says so beside the label.
  - **Reported:** the recorder's reach per coin, the share of timestamps and days comparable, and the agreement figures.

**A consequence for source B's own cells (same cause).** `B2` sums every level within 0.05% of price. A second is valid for `B2` only if the most recent snapshot reached at least 0.05% on both sides. Otherwise that second is invalid. `B1` (top 10 levels) is not affected. Source B is information only, so this changes no verdict.

**My guess, to be replaced by the measured reach:** from tick sizes alone, 500 levels will not reach 1% on BTC, ETH and probably BNB, and will on most of the others. So the cross-check will likely run for about six coins and be NOT COMPARABLE for the three largest.

### 3. Is this a loosening?
- **Part 1** only removes data and adds a check. It can only make source A stricter.
- **Part 2** removes one way source A could fail. I think that is correct and not a loosening in substance, because the comparison it removes is known in advance to be invalid: it would blame A for B's missing levels. But it does change an approved rule, and for the largest coins it leaves A's band depth without any second source. That is why it needed the owner's decision. His addition (2g) supplies a second source for four of the coins where B cannot serve.
- **No data was seen in deciding either part.** The only inputs were the vendor's documentation, the public issue and PR #759's description.

### 4. What Lane E must change
- Add the excluded dates, the implied-price check and its threshold, the reach measurement, the comparable rules and the recorder comparison (2g) to `orderflow0_rules.py` as constants.
- Append this clarification to the committed text (`docs/research/data/orderflow-full-v1-prereg.md`) as "Clarification 1, 2026-12-18" and update the pinned sha256. The approved text above it is not edited.
- Focused tests on synthetic data: an implied price outside its band; a timestamp skipped for short reach; a not-comparable day; the NOT COMPARABLE coin label; the recorder comparison corroborating, failing and not running.
- Then run the full step 0 pass once.

### Decision (answered)
The owner approved Clarification 1 on 2026-12-18 with the addition in 2g. Lane E may add the constants and run the full step 0 pass once.

---
_Prepared by Claude (research and statistics review). No data read, no run, no code. The approval is the owner's, recorded in `owner-answer:full-orderflow-clarification-1`._


---
_Generated by [Claude Code](https://claude.ai/code)_


---

# Clarification 2, 2026-12-18

Appended as approved (#516, issuecomment-7836525574; `owner-answer:full-orderflow-clarification-2`, issuecomment-7836809598). The text above is not edited.

<!-- claude-note:full-orderflow-clarification-2 -->
## Clarification 2 (2026-12-18) to the approved pre-registration `futures-orderflow-full-v1`

**Status: APPROVED by the owner on 2026-12-18 as written; see `owner-answer:full-orderflow-clarification-2`. This comment is now fixed and is part of the approved pre-registration.** Written before any step 0 result exists or has been read; the only input is the measured run time (source B: about 1 GB and 10 minutes a day for BTC and ETH, so about 7 days for that worker). Every number I chose is marked †.

### Answers in short
1. **Yes, the approved text requires every day.** Section 11 a) judges "valid days per window" over the study windows, and the step 0 build list says "every day of source B's three windows". A sample is a change. I recommend it, in the form below.
2. **Step 1 downloads source B again; step 0 keeps no features.** No change to the text is needed for this. With the sample in part 1, only the sample days are downloaded twice.

### Part 1 (approved change): source B's integrity check a) on a dated sample in step 0, and on every day in step 1
- **1a. Step 0 sample for source B, check a):** every 5th† UTC day counted from 2025-07-01 (2025-07-01, 07-06, 07-11, …), for every coin; for XAUUSDT the same dates from its first day on. That is 104 days a coin: 19 in calibration, 36 in development, 49 in the sealed window.
- **1b. Why every 5th and not every 7th.** Every 7th day from a Tuesday is always a Tuesday, and weekend and weekday books differ. Every 5th day falls on each weekday equally (15 of each, 14 Fridays).
- **1c. The days of checks b), c) and d) are unchanged** (the 1st and 15th of each month; the recorder days). They are read as well.
- **1d. Step 0 label from the sample.** The approved thresholds are applied to the sample days, per window: at least 95% valid is PASS, 80% to 95% LIMITED, below 80% in any window FAIL.
  - **A FAIL is final:** the coin is dropped for source B, as approved.
  - **PASS and LIMITED are provisional.** The step 0 report marks them "provisional (sample)".
- **1e. The final label, on every day, in step 1.** Step 1 rebuilds the book for every calibration and development day anyway. It applies the same check a) and the same thresholds to **every** day of those two windows and writes the final label **before any outcome exists and before the freeze**. A coin that fails then is dropped then. The freeze record lists the final labels. The sealed window's days are checked in the same way if and when step 4 reduces them; invalid days there are excluded by the valid-bar rule as already approved.
- **1f. What does not change:** every threshold; source A (every day, as approved); checks b), c), d); the rule that thresholds are not altered after data is seen; source B staying information only.
- **1g. Cost of the sample, stated plainly.** With 19 sample days in calibration, a single invalid day is 5.3%, so one bad day turns PASS into LIMITED. The provisional label is coarse. That is acceptable only because 1e computes the real one on every day before anything is built on it.
- **Effect on run time (my arithmetic from the operator's figures):** BTC and ETH need about 35 hours for the sample, against about 7 days for every day.

**Is this a loosening?** In step 0, yes: fewer days are checked before the report. Over the whole study, no: every day used is still checked against the same thresholds before any outcome and before the freeze. The check moves from step 0 to step 1 for four fifths of the days. Because it changes approved wording, only the owner can approve it.

### Part 2 (no change to the text): no features from step 0
- **Step 0 keeps no reduced per-day features.** The approved order is step 0, its report and review, then step 1. The scores are step 1's work, the step 1 reducer does not exist yet, and the approved step 0 computes "no return, score, signal or outcome". Building the reducer now to save a download would put step 1 ahead of the step 0 review.
- **A general-purpose intermediate file is not a way round this.** `B1` is defined between consecutive book updates, so it cannot be rebuilt from, say, per-second book states. Only the full reducer would do.
- **So step 1 downloads source B's calibration and development days once and reduces them,** one raw day at a time, as approved. Under part 1 the only days fetched twice are the sample days.
- **Sealed-window days** are downloaded in step 4 only if a source B cell passes its development gate, as approved.

### If part 1 is not approved
Nothing changes. The pass runs to the end as written (about 7 days for the BTC and ETH worker) and no result is read early.

### What happens on approval
- **Stopping the source B workers to restart them on the sample is allowed.** The reason is run time, measured before any result was read; it is not a reaction to a result. Days already finished that are not sample days are simply not used for the provisional label.
- **Lane R:** add the sample rule as a constant with its test, append this clarification to the committed text and update the pinned hash, and mark provisional labels in the report. If source A's constants are byte-identical, its running pass need not be restarted; the report then states the code commit used for each source.
- **Step 1's build list** will carry 1e (final labels on every day, before the freeze).

### Decision (answered)
The owner approved part 1 as written on 2026-12-18. Lane R may add the sample rule and restart the source B workers on it.

---
_Prepared by Claude (research and statistics review). No data read, no run, no code. The approval is the owner's, recorded in `owner-answer:full-orderflow-clarification-2`._


---
_Generated by [Claude Code](https://claude.ai/code)_

# Clarification 3, 2026-12-22

Appended as approved (#516, issuecomment-7952853426; `owner-answer:full-orderflow-clarification-3`, issuecomment-7959285689: "full-orderflow clarification 3 approved, source B option 1"). Written after step 0's validation data was seen. The text above is not edited.

<!-- claude-question:full-orderflow-clarification-3 -->
## Clarification 3 (2026-12-22) to the approved pre-registration `futures-orderflow-full-v1`

**Status: APPROVED by the owner on 2026-12-22 as written, with source B option 1 (dropped from this study); see `owner-answer:full-orderflow-clarification-3`. This comment is now fixed and is part of the approved pre-registration. Step 1 stays on hold until step 0's report stage has been re-run and the final labels reviewed (section 9).**

**This clarification was written after step 0's validation data was seen.** That makes it weaker than Clarifications 1 and 2, which were written blind. What keeps it acceptable: no return, score, signal or outcome exists; each point fills a gap in the text, records the owner's decision, or follows a fact a read-only check established; and **no threshold that was missed is changed.** Sources: the step 0 report, diagnostic checks 1 to 4 and the three follow-up items (issuecomment-7951186215, -7951932290, -7952027933, -7952623409, -7952697113). I read the reports only; no data, nothing run. The one number I add is marked †.

### Review of the three follow-up items, in short
- **Item 1.** Source B's book is known for **0% of the time on every day up to 2026-04-07**, for a varying part of the day from 2026-04-12 (often 35–60%), and for about 100% from mid-September 2026. Step 0's average of 0.30 was the mix of these, not 30% within each day.
- **Item 3.** Why: before 2026-04-12 the vendor's files hold changes only, no snapshot, and a book cannot be built from changes alone. From 2026-04-12 there are occasional exchange snapshots of 500 levels. From about mid-September 2026 every hourly file opens with a full checkpoint (about 25,000 levels a side for BTC), the updates chain correctly, and the book carries across files (46 of 46). **Step 0's reader was right; my guess that it lost the book at file boundaries was wrong.**
- **Item 2.** All 527 backward files are on **2025-07-01 to 07-03**. In them rows are out of order by up to an hour and the update ids are out of order too. A real fault in the vendor's first days, in a period that has no book anyway.
- **Check 4 (earlier).** Where source B's book is known, it is identical to our recorder's at the same update id.

So source B is sound **from mid-September 2026** and empty or partial before. Its approved calibration and development windows (2025-07-01 → 2026-03-31) contain no book at all.

### 1. A backward file (gap in the text)
The text set "never backwards, 100% of files" and gave no consequence. **Consequence: the day that contains a backward file is invalid for that coin and source.** It is not a coin-level stop. The ordering used is the build's, unchanged: `bookDepth` in file order, aggTrades by aggregate id, klines by open time, source B in published order on event time.
- Effect: source A SOLUSDT loses 2025-07-16. Source B loses 2025-07-01 to 07-03.

### 2. Check b), aggTrades against klines (the owner's decision of 2026-12-22)
- **What check 1 showed.** Binance's two files agree over a day to a few thousandths of a percent and never minute by minute: trades fall on either side of a minute's edge, and a few trades in the klines are absent from aggTrades. The threshold I set (99.9% of minutes within 0.1%) could not be met by good data.
- **The minute-level check is withdrawn.** It is replaced by **day totals**: for each coin and UTC day, the aggTrades volume against the summed 1m kline volume, and the same for taker-buy volume. Both must be within the **already approved 0.1%**. A day outside is invalid.
- **Run on every day of source A's windows, in step 1, before any outcome.** The days it makes invalid are listed in the step 1 counts report.
- **The sampled 1st and 15th days that step 0 marked invalid for this reason are valid again,** unless the day-total check fails them.
- **This is a loosening on those sampled days, decided after validation data was seen.** It keeps the approved tolerance and widens the check from a sample to every day.

### 3. Check d), source B against the recorder (gap in the text, and a wrong way of matching)
- **Matching:** the two books are compared **at the same exchange update id**, not at the same second. Check 4 showed that matching by the second compares two correct books a moment apart.
- **Thresholds unchanged:** best bid and ask equal in at least 99% (PASS), 95–99% (LIMITED), below 95% (FAIL); sizes within 10% in at least 95%, median difference at most 2%.
- **A size threshold missed:** the label is LIMITED, with the measure named. (The text gave no outcome.)
- **A coin with no qualifying recorder day** is "not checked" and does not set the label. If no coin is checked, d) has not run and source B is at best LIMITED.
- Effect: on check 4's figures d) is met for BTCUSDT and ETHUSDT (100% best bid and ask, 100% top-10, 99.9% band totals within 10%). SOLUSDT and BNBUSDT are not checked.

### 4. Source B, "book known" (reading confirmed, no change)
A book is known from a checkpoint or an exchange snapshot onward, for as long as each update follows from the one before; it carries across hourly files and days when the first update follows the last. This is what step 0's reader did.

### 5. Check c), source B against `bookDepth`
- **A far band (±2% to ±5%) missed with source B the higher one:** recorded for information, with no label effect. The text gave no outcome, and Clarification 1 already judges source A on the ±1% band.
- **The ±1% results stand as computed.** They used only timestamps at which source B's book was known and reached the band, and check 4 shows that a known source B book is correct. The condition I raised in my step 0 review (c) can fail source A only if source B is a sound reference) is therefore met.
- **ADAUSDT, LINKUSDT and AVAXUSDT remain FAIL for source A.** They miss the 95% threshold narrowly, and I do not propose to change it. This costs three coins.
- **Stated limit:** every comparison lies in 2026, mostly its second half. A pass shows `bookDepth` agrees with a second source then; it cannot speak for 2024 and 2025.

### 6. Source B's dates: the owner's decision
**Option 1 (chosen by the owner): source B is dropped from this study.**
- Its approved calibration and development windows hold no book, so under the approved rules its nine cells would end UNAVAILABLE. Dropping it states that outcome now and saves the download.
- The nine source B cells (B1, B2, B3 at 15m, 1h, 4h) are not run. They were information only: **no verdict, ledger row or N changes.**
- Step 0's use of source B as a reference in checks c) and d) stands.
- **Recorded for later:** source B has a full, verified book from about 2026-09-15. A separate study of the full-book hypotheses could be pre-registered once enough of it exists; with our recorder running since 2026-12-10 there would be two sources. That is a future decision, not part of this study.

**Option 2 (not chosen): keep source B with new dates on the full-book period.**
- Calibration 2026-09-15 → 2026-10-31, development 2026-11-01 → 2026-12-31, and a forward test 2027-01-01 → 2027-03-31† that does not exist yet.
- Predictive part only; the period is too short for any trading test. Still information only.
- Costs: the study's source B part would not finish before April 2027; step 0's check a) must be run again on the new days; and it changes approved dates after data was seen.

I recommend option 1. Option 2 buys a small, late, information-only result and bends the dates to do it. The cleaner route to the same question is a separate study later.

### 7. What the labels become (expected; the re-run report decides)
Re-running only step 0's **report** stage on the existing results, with the rules above, should give:
| Source A coin | Expected | Why |
|---|---|---|
| BTCUSDT, ETHUSDT, BNBUSDT | LIMITED, usable | band depth not cross-checked (source B does not reach ±1%; the recorder comparison could not run) |
| SOLUSDT | usable | its one backward-file day becomes an invalid day |
| XRPUSDT, DOGEUSDT, XAUUSDT | usable | c) passed |
| ADAUSDT, LINKUSDT, AVAXUSDT | **FAIL, dropped** | c), unchanged |

That is **seven usable coins**, above the minimum of six. The five workers are re-paired for workload only.

### 8. What does not change
Every threshold; source A's windows, families, cells, signals, cost rule and tests; the counting rule (N between 50 and 62) and the test level; Clarifications 1 and 2 (Clarification 2 concerns only source B and is moot under option 1).

### 9. Next steps after approval
1. Lane R adds these rules as constants with focused tests, appends this clarification to the committed text and updates the pinned hash.
2. Step 0's report stage is re-run on the existing results (no data is read again) and the final labels are posted.
3. I review them against this text. Then step 1 (reduce and counts, no outcome) may start for source A.

### Decisions (answered 2026-12-22)
1. Clarification 3 approved as written.
2. Source B: option 1. It is dropped from this study.
3. ADAUSDT, LINKUSDT and AVAXUSDT stay out of source A, as section 5 states.

---
_Prepared by Claude (research and statistics review). No data read, no run, no code. The approval is the owner's, recorded in `owner-answer:full-orderflow-clarification-3`._


---
_Generated by [Claude Code](https://claude.ai/code)_

# Clarification 4, 2026-12-23

Appended as approved (#516, issuecomment-7981141688; `owner-answer:full-orderflow-clarification-4`, issuecomment-7981224880: "full-orderflow clarification 4 approved"). Written after step 0's validation data was seen and before any step 1 data existed. The text above is not edited.

<!-- claude-question:full-orderflow-clarification-4 -->
## Clarification 4 (2026-12-23) to the approved pre-registration `futures-orderflow-full-v1`

**Status: APPROVED by the owner on 2026-12-23 as written; see `owner-answer:full-orderflow-clarification-4`. This comment is now fixed and is part of the approved pre-registration.** The owner chose this route in `owner-answer:orderflow-reading-1`.

**When it was written.** After step 0's validation data was seen, and **before any step 1 data exists**: no bar score, count or signal has been computed for the study. It resolves a contradiction between two approved rules. It adds no new number.

### 1. The contradiction
- Step 0 (section 11 a) calls a **day** valid when at least 99.5% of its `bookDepth` snapshots pass the size check, and Clarification 1 set the same share for the implied-price check.
- Section 5 calls a **bar** valid only if "every snapshot passes the sanity checks of step 0".
- A 1d bar has about 2,880 snapshots and a 4h bar about 480. So a day that step 0 accepts can lose its daily bar, and often a 4h bar, to a single failing snapshot.

### 2. The rule (replaces the last clause of section 5's "valid bar" for source A)
A source A bar is valid when all three hold:
1. **Presence, unchanged:** it has at least 80% of the snapshots expected at the 30-second spacing measured in step 0.
2. **Quality, changed:** **at least 99.5% of the snapshots present in the bar pass both step 0 checks** (size and implied price).
3. **Day, unchanged:** it does not lie on a day that step 0 or step 1 has made invalid.

**Failing snapshots are left out of the bar's scores:**
- `A1` and the bar averages of `Bid1` and `Ask1` are taken over the passing snapshots only.
- `A2` uses the bar's **first and last passing** snapshot.

### 3. What it changes in practice
| Bar | Snapshots | Failing snapshots allowed |
|---|---:|---:|
| 15m | 30 | 0 (one is 3.3%) |
| 1h | 120 | 0 (one is 0.8%) |
| 4h | 480 | 2 |
| 1d | 2,880 | 14 |

- **15m and 1h bars are unaffected:** one failure still makes the bar invalid.
- **It is a loosening for 4h and 1d bars,** and the clarification says so. I think it is right because it applies to a bar the same share that the approved text already applies to a day, and a daily average over thousands of snapshots is not moved by leaving out a few bad ones.

### 4. Reported in the step 1 counts report
Per coin and timeframe: bars lost to the presence rule, to the quality rule (size and implied price separately) and to invalid days; and, among valid bars, how many had one or more snapshots left out, and how many snapshots that was.

### 5. Two readings recorded here so the text carries them (no change of rule)
- **Cost rule:** the skip decision uses 2 × ATR14 (Wilder, through the signal bar) ÷ the signal bar's close, in the counts step **and** in the trading test. The stop is placed 2 × ATR14 from the actual entry.
- **A signal's date** is the UTC day containing its bar's open.

### 6. What does not change
Every threshold and number; the 80% presence rule; the invalid days from step 0 and Clarifications 1 and 3; the scores' definitions; source A's windows, cells, cost rule and tests; the counting rule and test level.

### 7. After approval
Lane R changes the reduce to apply this rule with a focused test at the 99.5% boundary for a 4h and a 1d bar, appends this clarification to the committed text and updates the pinned hash. Then the full reduce runs once, followed by the counts.

### Decision (answered)
The owner approved Clarification 4 as written on 2026-12-23.

---
_Prepared by Claude (research and statistics review). No data read, no run, no code. The approval is the owner's, recorded in `owner-answer:full-orderflow-clarification-4`._


---
_Generated by [Claude Code](https://claude.ai/code)_

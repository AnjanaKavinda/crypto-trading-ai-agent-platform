<!-- Copied verbatim from `claude-note:data-exposure-log-v1` on #516 (https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-8023035035), as updated 2026-12-24T07:07:41Z. The comment is the record; if it is updated, this file is updated to match. -->

<!-- claude-note:data-exposure-log-v1 -->
## Data-exposure log v1

> **Updated 2026-12-24, third issue.** Two corrections after the independent review of the plan and owner-answer:plan-review-approved (issuecomment-8024288656): the positioning study (CP-F) did show development figures, and the recorder is not known to cover seven coins. Changed parts are marked **[third issue]**. No verdict or ledger row changes.
>
> **Updated 2026-12-24, second issue.** Section 1 now follows owner-answer:design-coins-expanded (issuecomment-8023035684): design on seven coins, check once on the other six. The 13 perps of the intraday and trend studies are now named (issuecomment-7577006244). Changed parts are marked **[updated]**. No verdict or ledger row changes.

**This log records which coins, dates, features and outcomes each study has read, so that no later study treats seen data as unseen.** Approved in owner-answer:signal-engine-investigation-approved (issuecomment-8022669934), decision 4. It is built from the trial ledger (rows 1–67 as in PR #823, plus the runners row) and posted notes. I read no data.

**How it is used**
- Every new pre-registration carries an **exposure statement**: the coins, dates and features it will read, and what this log says has already been read there.
- Every study report ends with the row to add here. The log is re-issued with a new version number when rows are added.
- "Outcome read" means a trade result, a forward return or a verdict figure was computed and seen. "No outcome" means counts, data-quality checks or market descriptions only.

### 1. Coin roles for new studies **[updated]**
**Design on seven coins, 2022-01-01 → 2024-12-31. Check once on the other six, 2025-01-01 → 2026-11-30.** The seventh design coin is picked by traded value, never by results (statistics rules v3, rule 6). Until that pick is posted, no study reads any of the seven candidates.

| Coins | Role | What has already been read | What has not |
|---|---|---|---|
| **BTCUSDT, ETHUSDT** | Design coins | Candles from late 2019 to 2026-12 under trend, intraday and sweep rules. Sweep-signal baseline outcomes 2022-01 → 2026-11. Order-flow scores and outcomes 2024-07 → 2025-06. Best bid and ask 2023-05 → 2024-03 | Order-flow scores 2025-07-01 → 2026-11-30 (the paused study's window). New information added to candles or sweep signals. Recorder data beyond the spread and depth that 6b reads |
| **SOLUSDT, BNBUSDT, XRPUSDT, DOGEUSDT** | Design coins | Sweep-signal baseline outcomes 2022-01 → 2026-11, with per-coin tables. Order-flow scores and outcomes 2024-07 → 2025-06. Footprint features 2021 → 2023 (Track A). Candles 2021-01 → 2026-12 under intraday and trend rules | New information. Order-flow scores 2025-07-01 → 2026-11-30 |
| **ADAUSDT, AVAXUSDT, LINKUSDT** | Candidates for the seventh design coin; the others are check coins. **Sweep-baseline outcomes already read** | Sweep-signal baseline outcomes 2022-01 → 2026-11, with per-coin tables (targets study, runners study). Candles 2021-01 → 2026-12 under intraday and trend rules. Book-depth data-quality checks, which they failed; no order-flow outcome | New information added to candles or sweep signals |
| **LTCUSDT, DOTUSDT, TRXUSDT, BCHUSDT** | Candidates for the seventh design coin; the others are check coins. **No sweep signal has ever been computed on them** | Candles 2021-01 → 2026-12 under the six intraday rules (15m and 1h) and 2021 → 2024 under the cross-sectional trend rules (1d). Nothing else | Sweep signals and their outcomes, on every date. Any trade or book feature |
| **XAUUSDT** | Not a design or check coin. Its own forward test continues | 22 sweep signals, 8 entered, 2026-01 → 2026-11. Order-flow scores and outcomes 2026-04 → 2026-07 | Order-flow scores 2026-08-01 → 2026-11-30. The forward test from 2026-12-06 is running under its own rules |

- **Which dates the check coins may use: 2025-01-01 → 2026-11-30.** Later than the design years, and before the live practice record began in December 2026.
- **The four never-swept coins are the freshest check.** For a study built on sweep signals, ADA, AVAX and LINK can only test the new information, because their baseline over the check window is already known. Such a study shows the four never-swept coins on their own as well.
- **Not used to choose anything:** the design coins' data after 2024, and the check coins' data before 2025. They may be shown as information after the check.
- **6a and 6b are unchanged:** BTCUSDT and ETHUSDT only (issuecomment-8022975529).
- **No coin's candle history is unseen.** What can still be unseen is a new feature joined to those candles, and dates after a study's own freeze.
- **The practice page shows live sweep signals and their results on ten coins since December 2026.** A forward test of sweep signals may only use dates after its own freeze, and its plan must say that the live record has been visible.
- **[third issue]** **The only validated book data are Binance's archived totals within ±1% of price,** for BTC, ETH, SOL, BNB, XRP, DOGE and XAU. That is not level-by-level depth. **Our recorder is a separate thing: the last check on record (issuecomment-7764078423, 2026-12-16) shows it recording BTC and ETH only.** The seven-coin list is the list of allowed symbols, not of recorded ones. A read-only operator check is running; until it is posted, treat the recorder as BTC and ETH only. No check coin has either kind of book data. A study that needs book depth must fix its own coins and dates, with the owner's approval.

### 2. What each study read
| Study (ledger rows) | Coins | Dates | Feature | Outcome read |
|---|---|---|---|---|
| Spot trend, regime and range rules; spot tournament (1–13) | BTC, ETH, BNB, SOL, XRP spot; PAXG | Row 1 holdout 2025-05-12 → 2026-11-25; the other rows' dates are in their reports | 4h and 1d candles | Yes |
| `futures-carry-v1` (14) | BTC, ETH, BNB, SOL, XRP perps and spot legs | In its report | Funding and basis, 1h | Yes |
| `gold-study-v1` (15–17) | PAXG spot | In its report | 4h candles | Yes |
| `xau-r1-forward` (18) | XAUUSDT | Forward from 2026-12-06 | 1d candles | Running; read as it arrives, under its own rules |
| `intraday-futures-v1` (19–24) | **[updated]** BTC, ETH, BNB, SOL, XRP, DOGE, ADA, AVAX, LINK, LTC, DOT, TRX, BCH | D 2021-01-01 → 2026-06-04; H 2026-06-05 → 2026-12-04 | 15m and 1h candles | Yes, both windows |
| `futures-xs-trend-v1` (25–27) | **[updated]** The same 13 | D 2021-01-01 → 2024-12-31 | 1d candles | Yes on D. H 2025-01-01 → 2026-12-04 was not run |
| `futures-vt-trend-v1` (28–31) | BTC, ETH | D 2021-01-01 → 2026-12-04; H 2020-03-01 → 2020-12-31 | 1d candles | Yes, both windows |
| `futures-short-term-quality-v1` (32–41) | BTC, ETH | 2021-01-01 → 2023-12-31 | 1h candles, exits | Yes |
| `futures-orderflow-a-v1`, Track A (42–47) | BTC, ETH, SOL, XRP, BNB, DOGE | 2021-01-01 → 2023-12-31 | 1h candles and trade footprints | Yes, development only; no sealed verdict |
| `futures-sweep-reclaim-v1` (48–50) | BTC, ETH | D 2021-01-01 → 2023-12-31 | 1m candles, sweep rules | Yes on D. H 2024-01-01 → 2026-12-04 was not read **by this study** |
| `futures-crowded-positioning-v1` (51) | Top-20 perps by December 2020 volume | D 2021-01-01 → 2023-12-31 | Positioning data, 1h candles and mark prices | **[third issue]** **Yes, on development, as information.** Ledger row 51 reports 332 trades, the sign of each year's result, the result at 1.5× costs and the drawdown. Treat these development outcomes as seen. The verdict stays `UNAVAILABLE`: candles and mark prices were missing while trades were held. The holdout 2024-01-01 → 2026-12-04 was not read |
| `futures-level-failed-aggression-v1` (52) | BTC, ETH | 2022-01-01 → 2023-12-31 | 1m footprints at levels | No: counts only |
| `futures-ofi-l1-v1` (53) | BTC, ETH | Calibration 2023-05-16 → 06-14; development 2023-06-15 → 12-31; sealed 2024-01-01 → 03-30 | Best bid and ask, 1m | Yes, sealed read once |
| `practice-signal-targets-v1` (54–56) and its addendum | Nine coins in 2022–2024; ten from 2026 (XAUUSDT) | D 2022-01-01 → 2024-12-31; sealed 2025-01-01 → 2026-11-30 | 1m candles; v1 sweep signals; targets v1, A, B, C; maker costs; cost bands 10–30%; no-target setups | Yes, sealed read once, with per-coin tables |
| `practice-signal-runners-v1` (draft row 68) | The same signals | Exploration 2022-01-01 → 2024-12-31; gate 2025-01-01 → 2026-11-30 | Eight features, among them trend, session and setup-candle delta | Yes; the gate was a second read of that window |
| `futures-orderflow-full-v1` (57–67) | BTC, ETH, SOL, BNB, XRP, DOGE, XAU | Calibration 2024-04-01 → 06-30; development 2024-07-01 → 2025-06-30. XAUUSDT: calibration 2026-01-05 → 03-31, development 2026-04-01 → 07-31 | Book depth within ±1%, aggregate trades; scores A1, A2, A3 | Yes on development, by coin, side and month. **Sealed 2025-07-01 → 2026-11-30 (XAUUSDT 2026-08-01 → 11-30) not read** |
| Order-flow step 0 and diagnostics | Ten coins | Sampled days 2024 → 2026 | Data quality of book depth and trades; a second source, later dropped | No |

### 3. Approved, not yet run or still running
| Item | Coins | Dates | Feature | Outcome |
|---|---|---|---|---|
| **[updated]** Seventh-design-coin measurement | ADA, AVAX, LINK, LTC, DOT, TRX, BCH | 2022-01-01 → 2024-12-31 | Daily traded value in USDT, from validated 1d klines | **Volume only, no outcome** |
| **6a execution counts** | BTCUSDT, ETHUSDT | The targets study's two windows; the order-flow development window | 1m candles around signals already created | Counts and bounds only; no new result |
| **6b cost measurement** | BTCUSDT, ETHUSDT, USD-M perpetuals | **Recorder days 2026-12-10 → 2026-12-23** | **Spread and depth only, no outcome** | None |
| Fear & Greed study | The targets study's coins, without XAUUSDT | The targets study's windows | The index joined to v1 outcomes already read | Will be read once, under its own frozen text |
| L2 free pilot | The usable coins | The vendor's free first-of-month days | Level-by-level book; three detectors | Information only. Pilot days are excluded from later test windows |
| OF5 recorder | **[third issue]** BTCUSDT and ETHUSDT on the last check on record (2026-12-16); other symbols are allowed but not known to be recorded; operator check running | 2026-12-10 onward; the first day started part-way through | Full book, trades, liquidations | No study has read an outcome. 6b is the first read, and it reads none |
| Practice engine v1 and v2 live record | Ten coins | December 2026 onward | Live sweep signals | Visible on the practice page as it happens |

### 4. What I could not verify from the ledger alone
- **[updated] Resolved:** the 13 perps of the intraday and cross-sectional trend studies are BTC, ETH, BNB, SOL, XRP, DOGE, ADA, AVAX, LINK, LTC, DOT, TRX and BCH (issuecomment-7577006244). I have not checked whether each coin took part on every date.
- **The exact dates** of the spot tournament, carry and gold studies. Their reports hold them. **[third issue]** Until they are entered here, treat every date those reports cover as read.
- **[third issue]** **Which symbols the recorder holds, on which days, and whether the raw files are complete.** The operator check will say.
- **Whether any study read 2020 or earlier** beyond the volatility-target study's 2020 holdout and its warm-up.

---
_Prepared by Claude (research and statistics review). Built from the ledger and posted notes: no code, no data read, no run. No verdict or ledger row is changed by this log._

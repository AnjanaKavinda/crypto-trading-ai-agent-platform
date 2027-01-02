# Lean Spot strategy research lane (ADR-0032)

Deterministic, candle-based backtests of versioned rule-based strategies with a
pre-registered evaluation protocol. **Research evidence only** — no
qualification, approval or execution authority, and no order path.

## Standing rules for new studies (2026-12-24)

New studies follow [`statistics-rules-v3.md`](statistics-rules-v3.md) (power, screening, the first check and the forward test, N = 100 as the cap on counted trials) and record what they read in [`data-exposure-log-v1.md`](data-exposure-log-v1.md) (by coin, dates, feature and outcome). Both are copies of Fable's notes on #516 (`claude-note:statistics-rules-v3`, `claude-note:data-exposure-log-v1`), from `owner-answer:signal-engine-investigation-approved` decision 4 and `owner-answer:plan-review-approved`; the comments are the record.

## Run the first study (owner machine, needs internet)

```powershell
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -e .
python -m trading_platform_api.research fetch --start 2021-09-30
python -m trading_platform_api.research run
```

`fetch` downloads closed public 4h klines for the five approved Spot symbols
from Binance's public market-data endpoint (no API key) into `research-data/`.
`run` writes a JSON report and a Markdown summary into `research-output/` and
prints the verdict. Both folders are git-ignored.

## What is fixed before you look at results

| Item | Value |
|---|---|
| Strategy | `ema-trend-atr-stop` v1: long when EMA20 crosses above EMA50, 2×ATR14 initial stop, exit on cross below; signal at bar close, fill next bar open |
| Costs | 10 bps fee + 5 bps slippage per side (assumption) |
| Split | last 30% of the common history is the holdout; only the holdout is judged |
| Sample | at least 30 pooled holdout trades, else INCONCLUSIVE |
| FAIL if | expectancy ≤ 0 after costs, portfolio return ≤ 0 (cash baseline), portfolio max drawdown > 30%, any single coin's max drawdown > 40% (whole equity in that coin), or return/drawdown below buy-and-hold |
| PASS needs | none of the FAIL conditions, profit factor ≥ 1.20, bootstrap 5% lower bound of mean trade return > 0 |

The report records the dataset, strategy, protocol and cost digests. Changing
any rule or threshold needs a new strategy or protocol version — never edit
them after seeing a result.

## Protocol v2 rule: the v1 holdout is now seen

The first real-data study (2026-11-26, `ema-trend-atr-stop` v1, verdict FAIL)
judged the holdout **2025-05-12T12:00Z → 2026-11-25T12:00Z**. That period is
now **seen**: it informed the owner's view of the strategy and can no longer
give an unbiased verdict.

From protocol v2 onwards:

- A new strategy version (or changed rule, parameter, cost or threshold) is
  developed and tuned only on data **before 2025-05-12T12:00Z**.
- It is judged only on data it has never seen: either a **walk-forward**
  split inside the pre-holdout history fixed before running, or a
  **prospective** period starting after the version is frozen (candles after
  2026-11-25T12:00Z).
- A verdict computed on the seen v1 holdout is reported as **in-sample /
  exploratory**, never as PASS evidence.
- The protocol version, the development cut-off and the judged period are
  written down before the study runs.

## Strategy A study: `trend-daily-regime` v1, protocol v2 (E2e)

Pre-registered on #516 (2026-11-26) before any result existed. Run once:

```powershell
python -m trading_platform_api.research fetch --timeframe 1d --start 2021-09-30
python -m trading_platform_api.research run --strategy trend-daily-regime --protocol v2 --timeframe 1d
```

| Item | Value |
|---|---|
| Strategy | trend state `EMA20 > EMA50 AND close > SMA200` at the daily close; enter at the next open when the state turns true; initial stop entry − 3×ATR14; trailing stop `max(stop, highest close since entry − 3×ATR14)`, never lowered; exit at the next open when EMA20 < EMA50; no take-profit |
| Protocol | `spot-walk-forward-prospective` v2 |
| Judged | development era: data from 2021-09-30 (indicator warm-up first, so trading starts 2022-04-18) up to the 2025-05-11 daily bar |
| Criteria | all v1 criteria pooled across symbols on the whole era, **plus** positive pooled expectancy in at least 3 of 4 consecutive equal windows (a trade counts in the window of its entry bar) |
| Result | HISTORICAL_PASS / FAIL / INCONCLUSIVE |
| Not judged | 2025-05-12 → 2026-11-25 is reported as `CONTAMINATED_INFORMATIONAL`; bars from 2026-11-26 are counted, never evaluated |

Only a HISTORICAL_PASS moves to the prospective stage (signals recorded
forward; review at 15 trades or 6 months). Other strategy/protocol pairs are
refused (fail closed). Chart markers: see `strategy=trend-daily-regime` below.

## Strategy B study: `range-reversion-4h` v1, protocol v2 (E2f)

Pre-registered on #516 (2026-11-26) before any result existed. Run once:

```powershell
python -m trading_platform_api.research fetch --timeframe 4h --start 2021-09-30
python -m trading_platform_api.research run --strategy range-reversion-4h --protocol v2 --timeframe 4h
```

| Item | Value |
|---|---|
| Strategy | enter at the next open when at the 4h close `ADX14 < 20 AND close < lower Bollinger band (20, 2σ population) AND RSI14 < 30`; fixed stop entry − 1.5×ATR14; exit at the next open after a close ≥ the middle band (SMA20), or after 12 held bars (time stop, entry bar counted); no take-profit |
| Indicators | RSI14 (Wilder) and Bollinger (20, 2σ population) equal the platform's registered methods exactly (parity test); ADX14 is the standard Wilder definition (no platform method yet; hand-computed test) |
| Protocol | `spot-walk-forward-prospective` v2, same criteria and periods as Strategy A, on 4h bars |
| Prospective review | 30 trades or 3 months, only after a HISTORICAL_PASS |

Chart markers: `GET /api/research/spot/{instrument}/strategy-markers?timeframe=4h&limit=500&strategy=range-reversion-4h&version=1`
(4h snapshots only). BUY markers list ADX14, close vs lower band and RSI14 at the
signal close; SELL markers explain the middle-band exit, the 12-bar time stop
(`TIME_EXIT`, with bars held) or the stop. The served RSI14 and Bollinger values
must equal the research formulas or no markers are returned; ADX14 is recomputed
from the snapshot's validated candles.

## PAXG paper forward tracking (E2v)

`research daily-check` fetches closed Binance Spot PAXGUSDT daily candles
through the public research downloader. It uses the fixed C2
`ema-cross-1d` v1 strategy, with fixed warm-up history and a prospective start
of 27 November 2026 UTC. The daily Markdown report includes simulated signals
and outcomes, the source dataset digest, the same-date PAXG buy-and-hold
benchmark and the stage. The simulator uses 10 bps fees and 5 bps slippage
per side; C2 exits on the opposite cross and has no stop.

The review begins when both six calendar months and 10 completed simulated
trades are available. It requires positive net expectancy and return/drawdown
at least as high as buy-and-hold. A position still open on the last closed bar
is marked to market and does not count as a completed trade. Missing or
incomplete daily history makes the daily check report a problem. PAXG is a
research-only dataset outside the standard Spot watchlist.

## XAUUSDT perpetual forward tracking (R1, #633)

R1 is C2 `ema-cross-1d` v1 unchanged, pre-registered for forward tracking on
the XAUUSDT USDⓈ-M perpetual in `claude-question:EX3`. The open details were
settled in `owner-answer:xau-r1-tracker` on #516. This is a separate record;
the PAXG record above is unchanged.

| Item | Value |
|---|---|
| Instrument | XAUUSDT perpetual, 1d candles; long-only; 1× isolated margin (margin = notional) |
| Start | **2026-12-06 00:00 UTC** (fixed), with C2's warm-up days before it |
| Fills and costs | Signal at the 1d close, fill at the next open; 5 bps taker fee + 5 bps slippage per side |
| Funding | Each settled rate × units × that hour's mark open while the position is open. A settlement at an open is applied before that open's entry or exit (the carry convention). A settlement Binance did not publish is no funding (#629). |
| Liquidation | Every hour while open: isolated balance at the hour's mark low ≤ maintenance (tier file) → total loss of the margin. Without the tier file, or for any held hour with no published mark (listed in `liquidation_unchecked_hours`), the check is `UNVERIFIED` and blocks FORWARD_PASS. |
| Review | After 6 months AND ≥ 10 closed trades. FORWARD_PASS needs expectancy after costs > 0, return/drawdown ≥ the XAUUSDT perpetual's buy-and-hold (1×, same costs and funding), max drawdown ≤ 15% and no liquidation. A liquidation is FAIL at once. |
| Information only | PAXGUSDT Spot buy-and-hold over the same dates (E2v costs). A descriptive section reports XAUUSDT funding (a missing settlement counts as a zero slot), basis vs PAXGUSDT close, and weekend vs weekday behaviour. Never judged. |

`research daily-check` runs it after the PAXG check:
- It fetches XAUUSDT 1d candles and 1h candles with mark and funding, plus PAXGUSDT 1h and 1d.
- Everything is validated before any file is written, so a failed run leaves the previous files untouched.
- It then writes the XAUUSDT files to `research-data/xau-forward/um-futures/` (`--xau-data`). The signal engine will read them from there (PR 2), and the OF2 loader re-validates every file on each read.
- The tracker refuses mark or funding files fetched before the latest close.
- The record, its stage, the exchange events and the Limitations are in the daily report's evidence.

**Maintenance tier:** `docs/research/data/xau-margin-tiers.json` (the default `--xau-margin-tiers`), in the carry-study format.
- **Values:** XAUUSDT tier 1 is 0–50,000 USDT notional, maintenance rate 0.50%, amount 0 (max leverage 100×).
- **Source:** owner-supplied from Binance's public leverage-and-margin page (contract XAUUSDT Perpetual), retrieved 2026-12-10, "Rules Last Update Time" 2026-01-26 12:59.
- **Validity:** applied from the start for one year. Before `effective_until` (2027-12-06), re-read the page and update the file, or the liquidation check fails closed.

**Signal engine (PR 2):** R1 is registered as `XAU_FORWARD_R1` (market `usdm`, `XAUUSDT`, 1d).
- **Data:** the engine reads `<Futures research root>/xau-forward/` (`TRADING_PLATFORM_FUTURES_RESEARCH_ROOT`; in the Docker stack `./research-data` is mounted there, so the daily check's default `--xau-data research-data/xau-forward` matches). If you set `TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR` to another folder, pass `--xau-data <that folder>/xau-forward`.
- **Validation and stage:** candles are re-validated on every read. The stage is the tracker's own; the daily check copies the tier file there as `xau-margin-tiers.json`.
- **Evaluation:** the candle-close scheduler refreshes Spot only, so R1 is evaluated by the daily check's engine run, straight after the files are written.
- **Fails closed:** missing or stale files mean the record is `UNAVAILABLE` (`XAU_FORWARD_DATA_UNAVAILABLE`) or the stage is `NOT_VALIDATED`, and nothing is recorded.
- **Research only:** records are research and are never actionable before FORWARD_PASS.

At 1× a long's balance at the mark low equals its notional, so in practice only funding drain can trigger a liquidation; the check still runs.

## Audit simulated Spot trades

New study and tournament reports include a `trade_records` list in JSON and a
simulated-trades table in Markdown. The rows identify the symbol and study
period or tournament set, the UTC signal close, the simulated entry and exit
prices, the exit candle and reason, net return as a fraction, and R based on
the initial stop. For a strategy without a stop, stop and R are empty. The
exit timestamp identifies the candle that contains the simulated exit. The
fill model has candle resolution.

## Candidate tournament: `spot-candidate-tournament` v1 (E2t)

Pre-registered on #516 (comment 7203109547, "tournament OK") with Amendment 1
(gold, `owner-answer:tournament-gold`) before any result existed. Research
only; no tuning; no extra candidates. Run once, in this order, from the repo
root on the owner's machine (internet needed for the fetches):

```powershell
# S1 (5 approved coins) from 2021-09-30
python -m trading_platform_api.research fetch --timeframe 1d --start 2021-09-30
# S2 (8 research-only coins) and S5 gold, same dates
python -m trading_platform_api.research fetch --research-only --timeframe 1d --start 2021-09-30 --symbols ADAUSDT,DOGEUSDT,LTCUSDT,LINKUSDT,AVAXUSDT,DOTUSDT,TRXUSDT,BCHUSDT,PAXGUSDT
# S3 earlier history: BTC and ETH from their first Binance daily candle
python -m trading_platform_api.research fetch --research-only --timeframe 1d --start 2017-01-01 --symbols BTCUSDT,ETHUSDT --data research-data/early
# The tournament: one JSON + one Markdown report in research-output/
python -m trading_platform_api.research tournament --protocol tournament-v1
```

A fetch that fails its data checks writes no file for that symbol, prints
`not written (fail closed)` and exits 1. The other symbols are still written.
The tournament then reports that S2 coin as excluded, or S3 / S5 as
`UNAVAILABLE`; no substitute coin or date is used. A missing or failing S1 coin
stops the run.

| Item | Value |
|---|---|
| Candidates (k = 9) | C1 `sma200-long-cash`, C2 `ema-cross-1d`, C3 `donchian-20-10`, C4 `tsmom-28d`, C5 `tsmom-84d`, C6 `rsi2-uptrend`, C7 `bb-reversion-1d`, C8 `sma200-voltarget` (fractional position, rest in cash), C9 `trend-daily-regime` v1 (reference) |
| Execution | 1d, long-only, signal at close, fill at next open, 10 bps fee + 5 bps slippage per side, equal-weight never-rebalanced portfolio; each candidate is judged only after its indicators exist |
| S1 (seen) | BTC, ETH, BNB, SOL, XRP, 2021-09-30 → 2025-05-11, 4 equal windows. **H1:** expectancy > 0, ≥ 3 of 4 windows positive, portfolio DD ≤ 30%, every coin DD ≤ 40%, return/DD ≥ buy-and-hold's, ≥ 30 trades |
| S2 (unseen coins) | ADA, DOGE, LTC, LINK, AVAX, DOT, TRX, BCH, same dates. **H2:** expectancy > 0 with the Bonferroni bootstrap lower bound > 0 (one-sided 5%/9, 20,000 resamples, seed 20261127, sorted index 111), return/DD ≥ buy-and-hold's, portfolio DD ≤ 30%, ≥ 30 trades |
| S3 (earlier history) | BTC and ETH from the later of their first daily candles to 2021-09-29. **H3:** expectancy > 0, return/DD ≥ buy-and-hold's, ≥ 10 trades |
| S4 (seen) | 2025-05-12 → 2026-11-25 on the S1 coins, informational only |
| S5 (gold) | PAXGUSDT on S1 dates, judged on its own: GOLD_PASS / GOLD_FAIL / GOLD_INCONCLUSIVE (expectancy > 0, return/DD ≥ PAXG buy-and-hold's, ≥ 10 trades), weekend/weekday entry split for information, plus S4-style figures |
| Verdict | INCONCLUSIVE if S1 or S2 has < 30 trades; else TOURNAMENT_PASS (H1, H2, H3), PROVISIONAL_PASS (H1, H2, S3 `UNAVAILABLE`) or FAIL |

The research-only symbols are accepted only with `--research-only` and by the
tournament; the chart, Today screen, daily check and refresh path stay on the
five approved coins. Passing candidates go to forward paper tracking with a
6-month review; only a forward pass could justify real money. If none passes,
these simple rules show no defensible edge on Binance Spot after costs.
Post the report's verdict table on #516 (queue item O5).

## Forward (prospective) stage (E2f2)

`research/forward.py` replays each candidate's frozen rules over candles from
2026-11-26 onward (indicators may warm up on earlier candles) and reports every
signal and outcome as **SIMULATED**: fill at the next open plus slippage, the
strategy's own stop/exit rules and fees. Never an order.

Stage status comes only from the pre-registered rules: no recorded historical
verdict → `NOT_VALIDATED`; historical FAIL → `FAIL`; HISTORICAL_PASS →
`FORWARD_TESTING` until the review point (A: 15 trades or 6 months; B: 30 trades
or 3 months, whichever first), then `FORWARD_PASS` if pooled expectancy after
costs > 0 and the forward portfolio max drawdown ≤ 1.5 × the historical one,
else `FAIL`. The historical verdict is read from the owner's study report only
if its strategy and protocol digests match exactly (owner decision on #516:
import the report).

Import a study report once it has been run (the local stack must be up):

```powershell
python -m trading_platform_api.research record-verdict research-output\<report>.json
```

The API stores it append-only as C-109 (an identical re-import returns the same
record). `GET /api/research/forward/trend-daily-regime` (or
`range-reversion-4h`) then returns the SIMULATED forward signals, stats and
stage.

**Forward cards and C2 (FW1, #638).**
- **Card on every forward response:** a `card` lists days and months in forward, closed trades against the required count, net result after costs, max drawdown, the last evaluated close and the review date.
  - `review_rule` is `ANY` for the protocol v2 pair (trades or date) and `ALL` for C2 (date and trades).
  - `estimated_review` is labelled `estimate`. It extrapolates the closed-trade rate since the prospective start, server-side and deterministically, and is never used to judge anything. With no closed trades it states `NO_CLOSED_TRADES_YET` instead.
- **C2 `ema-cross-1d` v1:** `GET /api/research/forward/ema-cross-1d` returns its forward `records`, each with a card:
  - **PAXGUSDT** (E2v, on the persisted PAXG 1d snapshots);
  - **XAUUSDT** (R1 perpetual, on the daily check's `xau-forward` files).
  
  Each record fails closed on its own (`status: UNAVAILABLE` with a reason).
- **Stale snapshots:** a forward read fails closed (`FORWARD_SNAPSHOT_NOT_VALID`) when a pair's latest 1d or 4h snapshot is not VALID and current. The candle-close scheduler refreshes all five pairs at every 4h and 1d close. If one stays stale, `GET /api/research/signal-engine/schedule` shows its `REFRESH_FAILED` gaps and their codes.

**Carry, gold and tournament verdicts (RV1, #621; FW1, #638).** The same command
imports the `funding-carry-8h` v1, `gold-study` v1 and `spot-candidate-tournament` v1
reports:

```powershell
python -m trading_platform_api.research record-verdict research-output\carry\futures-carry-v1.json
python -m trading_platform_api.research record-verdict research-output\gold\gold-study-v1-4h-<stamp>.json
python -m trading_platform_api.research record-verdict research-output\spot-candidate-tournament-v1-1d-<stamp>.json
python -m trading_platform_api.research record-verdict research-output\ema-trend-atr-stop-v1-4h-<stamp>.json
```

- **Storage:** C-109 schema 2 (append-only; an identical re-import returns the
  same record). Each record keeps:
  - the report bytes digest and the report date (carry reports have none);
  - protocol id, version and digest;
  - each candidate's strategy digest, verdict and reasons;
  - every bound data file digest.
- **Checks:** each report is checked against its own frozen definitions:
  - **carry:** strategy and protocol digests, plus the report's own `report_sha256`;
  - **gold:** protocol digest, plus G1–G3 strategy digests, exactly once each;
  - **tournament:** the full frozen v1 protocol and the full frozen C1–C9 rules, each exactly once.
    One verdict is stored per candidate, with the S1/S2/S3 hurdle results in its reasons, plus a `C<n>-S5` gold-check entry.
  - **IF1 (`intraday-futures-v1.json`, holdout stage only):** the frozen v1
    protocol digest, the report's own `report_sha256` and the frozen development
    result. One verdict per test (six), each with its development (D) and
    holdout (H) hurdles; `code_commit` is served as `null` with "not recorded in
    report" when the report carries none. A development-only report is refused.
- **Refused:** anything else gets 422 with the specific reason.
- **Listing:** `GET /api/research/forward/verdicts` lists these under
  `protocol_verdicts`; `items` still holds the protocol v2 verdicts. Each protocol
  verdict also carries `timeframe`, `instruments` and `instruments_by_set` (the
  judged symbols as stored). For carry these are `1h` and the development/holdout/unseen
  symbols, never `ALL`.
- **Forward stage:** unchanged. These verdicts never feed a protocol v2 forward stage.

**Hurdles per verdict (FW1 item 3, #638).** Every imported verdict (protocol v2,
carry, gold, tournament) also gets its report's hurdle rows, stored as C-109
schema 3:

- **Rows:** candidate, set, hurdle name, value, comparator, threshold, met. All
  are taken from the report: values from its evidence sections, thresholds from
  its protocol block, `met` from whether that hurdle's failure code is absent
  from the report's own reasons for that set. Nothing is recomputed. A figure the
  report lacks is null; `met` is null when the report did not evaluate or does
  not attribute that hurdle (a verdict that stopped at the sample check, an
  unavailable set).
- **Older verdicts:** a verdict imported before this shows `hurdles: null` and
  `hurdles_unavailable: "Unavailable: re-import for hurdles"`. Run
  `record-verdict` once more with the **same file**: the import is keyed by the
  report SHA-256, keeps the existing verdict and attaches the hurdles to it once.
  Repeating it changes nothing.
- **Different file refused:** a report with different bytes for a study
  (protocol id and version) and candidate that already has a verdict is refused
  with 422 `FORWARD_REPORT_DIFFERENT_FILE_FOR_SAME_STUDY`, naming the stored
  report's SHA-256. Re-import that exact file instead.

**Forward history (E2f2 part 3).** Every forward replay starts at a fixed
warm-up candle: the prospective start minus the strategy's warm-up bars
(A: 2026-05-10 on 1d; B: 2026-11-21 12:00 UTC on 4h), so it is identical each
time it is recomputed. One snapshot holds at most 501 candles (and one refresh
below 1d at most 90 days), so the API stitches the history from several persisted snapshots;
overlapping snapshots must agree exactly and any missing candle fails closed
(`FORWARD_HISTORY_INSUFFICIENT`, naming the uncovered date). The daily check
refreshes any missing historical window back to the warm-up start in fixed,
aligned windows (1d: 501 candles, 4h: 480 candles), then reads both forward
stages and reports them.

## Calculation verification (E2d)

`tests/backend/test_research_calculation_verification.py` (synthetic candles):

- **Parity:** `research.indicators` EMA20/EMA50 and Wilder ATR14 equal the
  registered platform calculators (`analysis/moving_averages.py`,
  `analysis/volatility.py`) exactly on the same candles.
- **Golden backtest:** three hand-computed trades — entry at next open plus
  5 bps slippage, 2×ATR stop, a signal exit, a gap-through stop filled at the
  open, a stop hit on the entry bar, 10 bps fees on both sides, net return,
  R multiple and final equity.

## Futures data (E11a, research only)

The owner-approved E11 slice fetches public USD-M perpetual 1h klines,
settled funding rates and 1h premium-index klines, together with matching Spot
1h candles. Run from the repository root, on the owner's machine:

```powershell
python -m trading_platform_api.research fetch --market um-futures --timeframe 1h --start 2021-09-30 --symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT --data research-data/futures
# Standalone Spot fetch also supports these five symbols at 1h:
python -m trading_platform_api.research fetch --timeframe 1h --start 2021-09-30 --symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT --data research-data/futures/spot
```

The first command validates all four files for each symbol before writing:
`spot/<SYMBOL>_1h.csv`, `um-futures/<SYMBOL>_klines_1h.csv`,
`um-futures/<SYMBOL>_premium_1h.csv`, and
`um-futures/<SYMBOL>_funding_8h.csv`. Existing Spot CSV format and digest
semantics stay unchanged. Futures headers include `source`, `venue=BINANCE-USDM`,
`symbol`, `dataset`, `interval`, `fetched_at` and `content_sha256` (hash of the
UTF-8 document with the ` content_sha256=...` header field removed).
Futures files use LF bytes on every operating system so the stored digest
matches the saved bytes on Windows as well. Explicit timezone offsets in a
Futures `--start` timestamp are converted to UTC, not discarded.

**One funding file per symbol, never shortened (#671).** Every kline interval
shares `<SYMBOL>_funding_<N>h.csv`, and a fetch's funding range ends at its
interval's last closed candle, so a 1d fetch ends earlier than a 1h fetch made
the same day. Before writing, the fetch (and the daily check's XAUUSDT step)
compares the new funding rows with the stored file:
- the new file holds every stored settlement at the same rate → it is written;
- the stored file holds every new settlement at the same rate → the stored file
  is kept (`kept …` is printed) and the other files are written;
- a settlement whose rate differs → that symbol fails closed and nothing of
  it is written. The message names the settlement time and both rates;
- a new file that would drop stored settlements → that symbol is refused and
  nothing of it is written. Rows are never merged.

**Fetches with different `--start` dates into the same folder are refused**
whenever the new funding file would drop stored settlements: a later `--start`
always does, and an earlier `--start` does at a coarser interval, because that
fetch ends earlier. The message says why (the funding file is shared by every
interval in the folder), names the stored first settlement, and gives the
remedy: **use the same `--start` as the stored files, or a separate `--data`
folder**. An earlier `--start` whose file also reaches the stored file's last
settlement holds every stored row, so it is written.

The request ends at the latest fully closed UTC hour at fetch time; current
open candles are outside the requested range. Missing/duplicate/off-grid rows,
unclosed candles, mismatched close times or Spot/perpetual alignment failures
reject the symbol with a UTC diagnostic and write none of its files; other
symbols continue. Funding must cover every 00/08/16 UTC settlement strictly
before that boundary. Non-8h historical regimes are rejected, never resampled.
Premium values are dimensionless rates and may be negative or zero.
Provider access failures also fail closed. Existing files are preserved on a
validation failure; remove or archive old files explicitly before an owner run
if a clean output directory is needed. No data is repaired or date shifted.

These are research-only inputs; no Futures symbol is added to the UI approved
list. No keys or exchange account are used. #570's carry simulation starts only
after #569 is merged; the fetch does not run or evaluate that study.

## Futures carry study (E11b, simulation only)

`funding-carry-8h` v1 / `futures-carry-holdout` v1 implements the
[binding preregistration](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7219026152).
CLI protocol name: `futures-carry-v1`. No tuning or extra coins are accepted.
The owner approved adding public 1h mark prices, explicit starting capital,
and a sourced, effective-dated margin-tier file for liquidation modelling.

Owner commands (public market data only; no API keys):

```powershell
python -m trading_platform_api.research fetch --market um-futures --include-mark --timeframe 1h --start 2021-09-30 --symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT --data research-data/futures
$capital = Read-Host "Starting USDT capital per set"
python -m trading_platform_api.research carry --protocol futures-carry-v1 --capital $capital --margin-tiers research-data/futures/margin-tiers.json --data research-data/futures --out research-output/carry
```

`--include-mark` adds `um-futures/<SYMBOL>_mark_1h.csv` using the public
`/fapi/v1/markPriceKlines` endpoint, the same validation, LF bytes and digest
as other Futures candles. Without the flag the existing E11a fetch is unchanged.
Real historical data and the full study are run by the owner, not agent tests.

The margin file is owner-supplied JSON. It must contain `source` (a public
HTTPS reference without credentials), `retrieved_at` (UTC ISO timestamp), and
`tiers` (a list). Each tier has these fields:

| Field | Meaning |
|---|---|
| `symbol` | One of the five preregistered symbols |
| `effective_from`, `effective_until` | UTC ISO timestamps, half-open historical validity |
| `notional_floor`, `notional_cap` | USDT bracket, inclusive floor / exclusive cap |
| `maintenance_rate`, `maintenance_amount` | Maintenance = notional × rate − amount |

Financial fields are decimal **strings**. Supply actual sourced historical
values; no example numbers here are implied to be Binance tiers. Gaps,
overlapping brackets, invalid values or missing date/notional coverage make
the relevant set `UNAVAILABLE`. A current tier table is not automatically a
historical table. The runner records the file SHA256, source and retrieval
time; it does not authenticate the owner's historical source claims.
If the file or mark prices are missing, it writes an `UNAVAILABLE` verdict.
Before any evaluation, an input preflight loads every file for all three sets
and checks that the tiers cover every effective date with contiguous brackets
from 0 to 4× the starting capital. Any failure writes an `UNAVAILABLE` report
with `preflight_error`; no result is computed and the holdout is not claimed.

Rules and accounting interpretations (recorded in the strategy digest):

- At 00/08/16 UTC, funding is credited/debited only to an existing short using
  settled rate × short units × settlement mark open. The last three settlements
  **within the set** form the mean: enter at ≥ 0.0001, exit below zero. Until
  three exist, remain in cash. Orders are not created: both simulated fills
  use the next 1h open, shifted adversely by 0.05% per leg/side.
- Capital is split equally across each set's symbols, never rebalanced between
  symbols. Each episode reserves entry fees, then divides deployable capital
  equally into Spot notional and 1× isolated perpetual margin. Both executed
  entry notionals are equal. Spot costs 0.10%, perpetual 0.05% per traded side.
  Slippage is already in fill prices and is reported, never deducted twice.
- The basis stop uses the adverse change in quantity-weighted perpetual-minus-
  Spot value from entry raw opens, strictly **greater than** 2% of entry leg
  notional. Exit both at the next hourly open. Naive carry ignores this stop
  and the funding signal, and holds from the first open to the final close.
- Liquidation compares isolated balance to maintenance at each bar's **mark
  high**, including the entry bar. Liquidation takes precedence over a
  close-based stop on that bar. The short's entire margin balance, including
  funding left there, is lost; the Spot leg closes next open (last close at
  the boundary). The perpetual has no invented exit fill or extra taker fee
  after its margin is lost. Naive carry does not restart after liquidation.
- At each set boundary, open positions close at the last hourly close with
  costs. These are completed episodes with reason `END_OF_SET`. Drawdown uses
  hourly close equity marked using mark close; hourly OHLC cannot establish
  intrabar drawdown or exact intrabar liquidation ordering.
- Four windows divide development hours equally; the last takes any remainder.
  Positions continue across windows. Window positivity is the change in pooled
  equity, not a separate restart. Return/DD comparison uses cross-products
  when drawdown is zero (no invented epsilon). Bootstrap uses 5,000 resamples,
  seed 20261127 and the sorted index 250 for the 5% lower bound of episode means.

Fixed sets: development BTC/ETH from 2021-09-30 through 2024-06-30 inclusive;
holdout BTC/ETH from 2024-07-01 through 2026-11-25 inclusive; unseen BNB/SOL/XRP
over development dates. Missing/bad series makes its **whole set** unavailable;
no dates move and no symbol is dropped. Cash, naive carry and buy-and-hold
Spot are reported for every available set. Development needs ≥20 episodes
and ≥365 pooled position-days; holdout needs ≥10 episodes. Otherwise the
verdict is `INCONCLUSIVE`. With sufficient data/sample, PASS requires every
preregistered net, bootstrap, windows, return/DD and 10% drawdown criterion;
any failed criterion gives FAIL. Required unavailable sets give `UNAVAILABLE`.

The output is `futures-carry-v1.json` plus `.md`. The JSON is first written
and flushed with development results and dataset/strategy/protocol digests;
only then may holdout evaluation begin. An exclusive
`research-data/futures/.futures-carry-v1-holdout.claim.json` prevents repeated
holdout evaluation even with a different output folder. Final JSON retains
the development result/digest and adds holdout, unseen, every baseline,
per-episode records, windows and report digest. Existing reports are never
overwritten by a new run. If development is unavailable, the holdout is not
accessed and no claim is created. A failed/interrupted claimed holdout stays
consumed; there is no automatic retry or claim deletion. Local owner-controlled
files are not a tamper-proof external ledger. No PASS grants trading authority.

## Intraday Futures study: `intraday-futures-v1` (IF1, simulation only)

Implements the [owner-approved pre-registration](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7441185088)
(`owner-answer:IF1`): rules I1 `breakout-atr`, I2 `trend-pullback` and I3
`session-vwap-reversion` on 15m and 1h (6 tests), long and short, on the 13
USDⓈ-M perpetuals, 1x isolated, 1,000 USDT, notional = equity / 13, taker fee
5 bps and slippage 3 bps (BTC, ETH) or 5 bps per side, funding as settled, and
every result again at 1.5x fees and slippage. No parameter can be changed; a
change is a new version. Research only: no trading, promotion or live authority.

**Inputs** (in `research-data/futures/um-futures`, from the chunked fetch
above, starting at the fixed warm-up start 2020-06-01): for each symbol
`klines` and `mark` at 15m and 1h, and its one funding file. Plus a margin
file, `--margin-tiers`, in the carry-study format with tier-1 values for all
13 symbols (carry Amendment 1 rule: Binance's current published values applied
to the whole period; the owner supplies it with its source URL and retrieval
time). Every file is validated before anything is evaluated; a missing,
short or changed file stops the run with nothing evaluated.

**Margin file** (`owner-answer:if1-margin-tiers`): the eight research
perpetuals' tier-1 values are in `docs/research/data/if1-research-perp-tier1.json`
(owner-supplied, 2026-12-10). Combine them with your carry margin file (the
five carry symbols); the command applies the highest tier-1 rate and the
smallest tier-1 cap across all 13 to every symbol (expected: 0.65% and
10,000 USDT), records both input files' SHA256, and fails closed if the cap is
below 4 x capital:

```powershell
.venv\Scripts\python -m trading_platform_api.research if1-margin-tiers `
  --carry-margin-tiers research-data/futures/margin-tiers.json `
  --out research-data/futures/if1-margin-tiers.json
```

```powershell
.venv\Scripts\python -m trading_platform_api.research intraday-futures `
  --protocol intraday-futures-v1 --data research-data/futures `
  --margin-tiers research-data/futures/if1-margin-tiers.json `
  --out research-output/intraday-futures --stage development
# Review the development report; then, once:
.venv\Scripts\python -m trading_platform_api.research intraday-futures `
  --protocol intraday-futures-v1 --data research-data/futures `
  --margin-tiers research-data/futures/if1-margin-tiers.json `
  --out research-output/intraday-futures --stage holdout
```

- **Holdout lock:** development (2021-01-01 → 2026-06-04) reads no candle at
  or after 2026-06-05. `--stage development` writes `intraday-futures-v1.json`
  once (with its SHA256) and stops. `--stage holdout` re-validates the same
  files, protocol and margin file against that frozen result (any difference:
  refused, nothing claimed), creates the exclusive claim
  `.intraday-futures-v1-holdout.claim.json` in the data directory, and only
  then evaluates the holdout (2026-06-05 → 2026-12-04), once. A second holdout
  run is refused; an interrupted one consumes the claim.
- **Preflight (fails closed before any evaluation):** every file present and
  valid, candles and marks from the 2020-06-01 warm-up start (or from the
  perpetual's listing, or for a later-listed carry symbol at least 30 days
  before 2021-01-01; anything later is a truncated file) through the holdout
  end, funding covering the whole
  range, a traded perpetual bar and a mark at every funding settlement (both
  timeframes), and margin tiers covering 0 → 4 × capital for every symbol over
  the whole range (carry Amendment 1).
- **Report:** per test, at 1x and 1.5x costs: trades, expectancy (net return
  per trade on its notional), the bootstrap lower bound (20,000 resamples, seed
  20261205, one-sided 5%/6), marked-to-market max drawdown, net return, the
  four development windows, splits by symbol and side, exit reasons,
  liquidations, capped entries, buy-and-hold and cash references; every
  hurdle with its value and threshold; the verdict (PASS_TO_FORWARD /
  INCONCLUSIVE / FAIL). The `assumptions` list records each interpretation the
  pre-registration text left open, fixed in code before any result existed;
  `exchange_events` lists accepted data events (e.g. the 2023-11-10 03:45 15m
  mark gap).
- **Run time and memory:** files are streamed bar by bar (not loaded whole);
  expect minutes, not hours, on a laptop.

## Spot data integrity

A candle file is rejected if it has a gap, a misaligned or unclosed candle,
inconsistent OHLC values, an unapproved symbol or a missing provenance header.
Nothing is repaired or interpolated. If a symbol's history has a gap, choose a
later `--start`.

**Taker-buy volume (#516, Futures focus plan).** Binance's free taker-buy
volume, previously discarded, is now kept. Spot candle files and perpetual
`klines` files fetched from now on have two extra columns,
`taker_buy_base_volume,taker_buy_quote_volume` (Binance kline fields 9 and
10), after `close_time_ms`.

- Both values must be finite and ≥ 0, and the base value can't exceed the
  candle's volume. Otherwise the file is rejected.
- Premium-index and mark files keep 7 columns, because Binance publishes no
  meaningful taker volume for them.
- Files written before this change keep the 7-column header and stay valid.
  Every reader accepts both headers, but one file never mixes widths.
- New files have new content digests. A study that bound older files is
  unaffected until its files are fetched again.
- Nothing uses the values yet. A strategy or filter that reads taker-buy
  volume needs its own pre-registration.

**Known Binance outage candles.** Binance 4h Spot history contains outage
candles that end early (their `close_time_ms` is before the regular 4h close)
up to 2021-09-29 04:00 UTC. They are rejected with a
`close_time_ms does not match` error naming the symbol and the candle's UTC
open time. Use `--start 2021-09-30` to begin after them:

```powershell
python -m trading_platform_api.research fetch --start 2021-09-30
```

## Strategy markers on the chart (E3)

`GET /api/research/spot/{instrument}/strategy-markers?timeframe=4h&limit=500&strategy=ema-trend-atr-stop&version=1`
replays the named strategy version over the latest persisted snapshot and returns
BUY/SELL markers with their conditions, EMA20/EMA50/ATR14 values and labelled
fields (`VERIFIED_FACT`, `RESEARCH_PROPOSAL`, `NOT_APPLICABLE`, `UNAVAILABLE`).
Add `account_size` (USDT) and `risk_pct` for a position size:
(account × risk%) ÷ (entry − stop), capped at account ÷ entry (Spot, no
leverage). Stale or invalid data, or any indicator mismatch, returns no
markers. Markers cover one snapshot only and are not a strategy verdict.

**`limit` is a window, not a guess of the stored size (E2w).** Any `limit`
from 2 to 501 works on any stored snapshot. `/candles` serves the most recent
`limit` closed candles of the latest snapshot (same `snapshot_id`, quality
report and lineage); indicators are calculated over the whole snapshot and
their points sliced to the same window, so EMA500 keeps its warm-up. Markers
always replay the whole snapshot and return only the markers whose signal
candle is inside the window. Both responses carry `served_window` (stored
and served candle counts, first/last open time, scope). Only `limit` above
501 is rejected (422).

`strategy` and `version` are required (422 `STRATEGY_REQUIRED` otherwise);
there is no default strategy. Every response carries `study_verdict`: the
latest study report imported with `research record-verdict` for that exact
strategy digest (`FAIL`, `INCONCLUSIVE` or `HISTORICAL_PASS`, with reasons),
`NO_RESULT_RECORDED` when none was imported, or `UNAVAILABLE` with a reason
when the verdict store cannot be read. `ema-trend-atr-stop` v1 (FAIL,
2026-11-26) was judged under protocol v1, which cannot be imported, so it
always reports `NO_RESULT_RECORDED`.

## Daily research check (E2c3)

With the local stack running (`http://127.0.0.1:5173`):

```powershell
.venv\Scripts\python -m trading_platform_api.research daily-check
# or: powershell -ExecutionPolicy Bypass -File scripts\daily-research-check.ps1
```

It explicitly refreshes 4h (501 candles) and 1d (501 candles; daily refreshes
are bounded by candle count, not by the 90-day window used below 1d) for BTC, ETH, BNB, SOL and XRP through the same local web
endpoint and headers the browser uses, then checks that each snapshot's quality
is `VALID` and `CURRENT`, that EMA 20/50/500, ATR 14, Bollinger 20 and RSI 14
are `AVAILABLE` on both timeframes (501 candles warm up EMA 500 and give
Strategy A's SMA200 enough history), and that the decision-journal and strategy-signal
reads return 200. It writes `research-output/daily-check-<UTC date>.md` with
READY/PROBLEM per check and exits `1` on any PROBLEM. It refreshes and reads,
then runs the signal engine (below), and last runs the signal-outcome job
(LM1a, below); it never records a decision, journal entry or owner outcome.

**Database backup.** With `--backup-dir <backup root>` and `--backup-log <log file>`
the check adds one line on the nightly database backup. Without them the line says
`NOT CHECKED`.

- **PROBLEM when** no backup is there, the last one is over 24 hours old, empty or
  above 800 MB (above 1 GiB the backup program refuses to make one), or the last
  attempt in the log failed.
- **It only looks:** at the names and sizes of `daily/YYYY/MM/DD/daily-<UTC time>Z.zip`
  under the backup root, and at the log. It opens no backup, needs no key, and never
  prints a folder name.
- **The log:** one line per attempt, with `status=OK exit=0` when it was good. The last
  attempt counts, so a retry that worked clears the failure before it. Lines with
  `status=SKIP...` are no attempt; other fields are ignored.
- **Google Drive copy:** `drive=OK` or `drive=FAILED` in a line, from the last good
  backup on, is shown too. Any word other than `OK` is a PROBLEM; no field, or
  `drive=SKIP...`, shows as "not in the log".
- **The record files backup has its own line:** `--records-log <its own log>` checks
  the newest `record-files/YYYY/MM/DD/records-<UTC time>Z.zip` under the same backup
  root in the same way, with 100 MB as its limit. `status=WARNING exit=3` means that a
  file was made but something needs a look; that is a PROBLEM too. The two backups never
  share a folder or a log, so one cannot hide or blame the other. See
  [the guide](../operations/windows-docker-local-backup.md#record-files-backup).

**Desk Futures data (#675).** Before the signal engine runs, the daily check
also refreshes the desk's Futures research data in
`research-data/futures/um-futures` (`--desk-futures-data`; the folder that
contains `um-futures/`). Without this the desk's Futures funding, basis and
"on research data" indicators are only as fresh as your last manual fetch.

- **What:** the 14 research perpetuals (BTC, ETH, BNB, SOL, XRP, DOGE, ADA,
  AVAX, LINK, LTC, DOT, TRX, BCH and XAUUSDT) at 1h, 4h and 1d: perpetual,
  premium and mark candles plus funding. It uses the existing validated fetch,
  perpetual only, with no Spot leg.
- **Start dates:** each interval starts at the first candle its stored file
  already starts at, so the desk's own start dates are kept. Fetch a symbol
  and interval by hand once; until then the daily check reports it as a
  problem and fetches nothing for that symbol.
- **Fails closed per symbol:** every interval of a symbol is fetched and
  checked before any of its files is written. A failure leaves that symbol's
  files unchanged and is one PROBLEM line; the other symbols still refresh.
- **Never shortens a file:** a new candle file must start where the stored
  one starts and end no earlier, or nothing of that symbol is written. The
  shared funding file keeps the #671 rule (the longer file is kept).
- **Report:** one line per symbol with its last 1h candle and last funding
  time. Expect a few minutes: each run fetches the full range again.

### Signal outcomes (LM1a, #650)

The daily check's last step is `POST /api/research/signal-outcomes/run`. It appends a C-111 outcome for every stored signal whose deciding candles have closed: research and failed-strategy signals included, one outcome per signal, never edited.
- **BUY:** the trade from the next open to the strategy's own exit, found by replaying the frozen rule. The net return is after the signal's costs, plus funding on USD-M. The record also holds the maximum adverse and favourable excursion.
- **NO_TRADE / EXIT:** what the next 1, 5 and 20 bars did.
- **Every outcome:** tagged with BTC above or below its 200-day average and the instrument's volatility tercile from its own trailing year (`owner-answer:lm1-design`).

The check line reports how many outcomes were stored, are pending (open trades, horizons not reached) and are unresolvable. Pending is normal; an unresolvable signal, whose inputs contradict it, is a PROBLEM.

Read the outcomes with `GET /api/research/signal-outcomes` (`?strategy_id=&symbol=&timeframe=`). Every item is labelled "research — not proven". An outcome never makes a signal actionable.

**Scoreboard (LM1b):** `GET /api/research/signal-outcomes/scoreboard` (`?strategy_id=&symbol=&timeframe=`) groups the stored outcomes by strategy version × market × instrument × timeframe. Nothing is recomputed.
- **Signals:** the count, by side, and the date range.
- **Trades:** the BUY and SELL (Futures only) outcomes, all after costs and funding. Count, win rate, average win, average loss, expectancy, profit factor, and the max drawdown of the trades compounded in exit order.
- **By regime:** the same trade figures split by the BTC 200-day trend and by the volatility tercile.
- **No-trade horizons:** the mean 1-, 5- and 20-bar returns after NO_TRADE and EXIT signals.

Every group is labelled "research — not proven" unless its latest signal was at FORWARD_PASS. The scoreboard is for learning and for proposing pre-registered studies; it never makes a signal actionable.

**Futures decisions (C-107v3, #673):** record a decision on the Futures research data shown with `POST /api/research/decision-journal`. Send `market: "usdm"`, `symbol`, `interval`, `limit` (the window shown), `viewed_files` (dataset → the `file_sha256` the Futures API served), `declared_action`, `direction` (`LONG`/`SHORT` for `EXTERNAL_TRADE_INTENT`, none for `ABSTAIN`) and `declared_at`.
- **Refusals:** a file that changed since viewing (`JOURNAL_FUTURES_DATA_CHANGED`), and research data whose last candle closed more than 26 hours before recording (`JOURNAL_FUTURES_DATA_STALE`).
- **Live candles** after the research data are never recorded.
- **Spot** is long only: `direction: SHORT` on a Spot snapshot request is refused (`JOURNAL_SPOT_SHORT_REFUSED`).
- **Linking:** a link from a directional decision classifies SHORT on SELL and LONG on BUY as FOLLOWED, the opposite as ACTED_AGAINST. It must name a signal on the decision's own market, symbol and interval (`SIGNAL_SCOPE_MISMATCH` otherwise).

**Decision links (LM1c):** link a journal decision to the signal it considered with `POST /api/research/decision-journal/{entry_id}/signal-links` and body `{"signal_id": "<C-110 id>"}`. `GET` on the same path lists the decision's current links. A signal created after the decision was recorded is refused. To correct a link, send `supersedes_link_id` and `correction_reason`.
- **Classification:**
  - BUY: ABSTAIN is SKIPPED, a trade intent is FOLLOWED.
  - NO_TRADE / EXIT: ABSTAIN is FOLLOWED, a trade intent is ACTED_AGAINST.
  - Futures SELL: ABSTAIN is SKIPPED, a trade intent is DIRECTION_NOT_RECORDED, because the journal records no direction.
- **On the scoreboard:** each group gains `owner_decisions`, with each class's count and the mean outcome of the signals concerned (net return for trades, 1/5/20-bar returns for horizons). The response adds `decision_links` (`current`, and `pending_outcome` for linked signals without an outcome yet).

**Learning API additions (LM1d, #676).** These are read-side and additive. No C-111 value or C-112 classification changes, and nothing stored is rewritten.
- **When an outcome is known:** a trade's outcome is known at its replayed exit (`exit_time`, the open of the exit bar). A NO_TRADE / EXIT horizon is known when its 20th bar closes (signal close + 20 bars). The outcome job's `computed_at` is never used.
- **`linked_after_outcome`:** a link recorded at or after that time is `true`. The value is served on the link GET and POST responses with `outcome_known_at`, and computed on read from the stored C-111. It is `null` while no outcome is stored.
  - The scoreboard leaves such links out of `owner_decisions`. Each class serves `excluded_after_outcome`, and `decision_links` serves the total.
- **Replayed exit vs stored EXIT:** every outcome in `GET /api/research/signal-outcomes` serves `replay_exit_differs` and `stored_exit_time`.
  - The comparison uses the first stored EXIT signal after a BUY/SELL signal. They agree when that EXIT's close equals the replayed `exit_time`.
  - Both fields are `null` for a horizon outcome, or when no EXIT is stored. `stored_exit_lookup` says which: `FOUND`, `NONE_STORED`, `NOT_APPLICABLE` (a horizon), or `NOT_SCANNED`.
  - Only signals created after the page's oldest trade signal are read, oldest first, up to 5,000. If that scan stops before an EXIT is found, the lookup is `NOT_SCANNED`, never "none stored".
- **Pending signals:** `?include_pending=true` adds `pending` (signals with no outcome yet, `status: "pending"`, with `signal_created_at`) and `pending_total`. Without the option, the response is as before.
  - The newest 2,000 signals without an outcome are scanned. `pending_total` counts the matches among them, and `pending_scan_complete` is `false` when the scan was capped.
- **Link candidates:** `GET /api/research/decision-journal/{entry_id}/signal-candidates?limit=` (default 50, at most 200) lists the signals the link POST accepts, newest first.
  - Candidates were created at or before the decision was recorded, on the decision's instrument and timeframe (C-107v2). A signal whose link was corrected away is not listed. The newest 2,000 signals before the decision are read.
  - Each candidate serves its `created_at`, `outcome_status` and `outcome_known_at`, `linked_after_outcome_if_linked_now`, and `already_linked`.
  - `outcome_status` is `settled` when an outcome is stored, `open` for a BUY/SELL signal without one, and `pending` for a NO_TRADE/EXIT signal without one.

### Signal engine (SE2)

```powershell
.venv\Scripts\python -m trading_platform_api.research signal-engine
```

Runs `POST /api/research/signal-engine/run` once (the daily check also calls it
last). For each entry of the engine registry (below) and each approved Spot
pair it evaluates the latest closed candle of the persisted snapshot and appends one C-110
SIMULATED signal record (signal at the close, simulated fill at the next open).
It prints one READY/PROBLEM line per evaluation and exits `1` on any PROBLEM.

- **Freshness rule:** data is fresh only when the snapshot's last candle is the
  most recent closed candle for that timeframe at run time. Otherwise the
  record is `NO_TRADE` with `DATA_STALE` and
  `FRESHNESS_RULE_LAST_CANDLE_IS_LATEST_CLOSED`, so refresh first.
- **Fail closed:** quality not `VALID` → `NO_TRADE` / `DATA_INVALID`; too few
  candles → `WARMUP`; a strategy whose stage is `FAIL` carries
  `STRATEGY_FAILED_VALIDATION`; any stage other than `FORWARD_PASS` is research
  only (`RESEARCH_ONLY_STAGE_<stage>`). Only `FORWARD_PASS` with `VALID`, fresh
  data is `actionable`. Spot never gives `SELL` (a long closes with `EXIT`).
- **Position state** is the backtest engine's replay of the frozen rules over
  the snapshot window; the BUY entry level is the signal close plus modelled
  slippage (reference only; the simulated fill is the next open).
- A rerun for the same candle shows `ALREADY_RECORDED`; a rerun on different
  data for the same candle shows `CONFLICT` and nothing is overwritten. A pair
  without a readable snapshot shows `UNAVAILABLE` and nothing is recorded.
- Only the latest closed candle is evaluated per run; candles missed between
  runs are not backfilled.

### Engine registry (SE2c)

`research/engine_registry.py` is the one list of what the engine evaluates;
`GET /api/research/signal-engine/registry` shows each entry's strategy id,
version, sha256, market, pairs, timeframe and current stage:

- **`PROTOCOL_V2`:** `trend-daily-regime` v1 (1d) and `range-reversion-4h` v1
  (4h). Stage from the imported study verdict and the forward tracker.
- **`TOURNAMENT_V1_SHADOW`:** tournament v1 candidates C1–C8 (1d) on the five
  approved pairs, as shadow research so forward evidence keeps accruing. Stage
  is the recorded tournament v1 verdict, `FAIL` for all (operator run, #516
  comment 7213649154), so these records carry `STRATEGY_FAILED_VALIDATION`
  and `TOURNAMENT_V1_RECORDED_FAIL` and are never actionable. C9 is
  `trend-daily-regime` v1 and is evaluated once, under its protocol v2 entry.
- **`PAXG_FORWARD_E2V`** (SE-G1): C2 `ema-cross-1d` v1 on PAXGUSDT (1d,
  Spot). Stage from the E2v forward tracker run on the persisted PAXG 1d
  snapshots: `FORWARD_TESTING` until its pre-registered review point (6 months
  and 10 closed trades), so its records are research and never actionable
  before `FORWARD_PASS`. If that history cannot be verified through the latest
  closed day, the stage is `NOT_VALIDATED`. The scheduler refreshes PAXGUSDT
  at each 1d close; the daily check's PAXG tracker is unchanged.

Each snapshot is read once per run and shared by the entries that use it.

### Candle-close scheduler (SE2b)

Opt-in, local research mode only. Set this before starting the API:

```powershell
$env:TRADING_PLATFORM_SIGNAL_SCHEDULER = "enabled"
```

Docker-local stack: set `TRADING_PLATFORM_SIGNAL_SCHEDULER=enabled` in `.env`
(default `disabled`) and run `docker compose up -d` again; `compose.yaml`
passes it to the api service. Refresh also needs
`TRADING_PLATFORM_BINANCE_SPOT_ENABLED=true` with its three review references.

While the API runs, at each close of every timeframe the registered strategies
use (from the registry; today 4h and 1d) plus a 30-second delay for the exchange to publish the
candle, the scheduler refreshes each pair the registry evaluates at that
timeframe (the approved Spot pairs; PAXGUSDT too at 1d) through the same validated refresh path as the browser (501-candle window
ending at the close), then runs the signal engine for exactly the pairs that
refreshed. Public candle data only; SIMULATED research records; no order path.

- **Retries:** a busy/rate-limited (409/429) or server-side (5xx) refresh is
  retried after 30 s and 120 s (3 attempts). Other refusals (e.g. collection
  not enabled) are not retried. A pair still failing is a `REFRESH_FAILED` gap
  and is not evaluated; an engine error is an `ENGINE_FAILED` gap.
- **Missed closes:** a close the scheduler reaches more than 15 minutes late
  (for example after the computer slept) is a `MISSED_CLOSE` gap. It is never
  run late or back-filled as if it had run on time. Closes before the API
  started are not gaps; the daily check still covers them.
- **Sleep and wake (SCH1):** the scheduler sleeps in chunks of at most 30 s
  and re-checks the wall clock each time, so a PC or Docker VM suspend delays
  a run by at most one chunk instead of stalling it for days. After a wake
  that missed closes, it refreshes the latest closed candle of each engine
  timeframe once (`CATCH_UP_REFRESH` in the run log). That refresh only makes
  stored data current; it runs no engine and creates no late signal.
- **Idempotent with the daily check:** the signal store keeps one record per
  strategy, version, market, symbol, timeframe and candle close.
- **Status for the desk:** `GET /api/research/signal-engine/schedule` returns
  `enabled` (or the reason it is off), `status` (`RUNNING`, or `STALLED` with
  a `status_reason` when `next_due_close` is overdue by more than 15 minutes),
  timeframes, `next_due_close`, `last_wake_check_at`, `last_run` (`kind`
  `CLOSE` or `CATCH_UP_REFRESH`; status `OK` / `PARTIAL` / `FAILED`), the last 50 runs and the
  last 200 gaps, newest first. The log is in memory and resets when the API
  restarts (`log_scope: IN_MEMORY_SINCE_API_START`).

### Practice signals v1 (#516)

Rule-defined setups on ten USD-M perpetuals, tracked live. **Not validated, and
separate from the signal engine above.** The exact rules are in
`docs/research/practice-signals-v1.md`. **New signals follow
`docs/research/practice-signals-v2.md`** (v1 with rule C targets, chosen for
comfort and not shown to earn more than v1); v1 signals already open finish
under v1, and each version keeps its own track record
(`GET .../track-record?rules_version=practice-signals-v1`). Off by default. To run them, set this in
`.env` and restart the API:

```
TRADING_PLATFORM_PRACTICE_SIGNALS=enabled
```

- **Data:** Binance's public klines only. No key, no account, no orders.
- **When:** after each 15m, 1h and 4h close. A close missed by more than 10
  minutes is recorded and never evaluated late. Open signals are tracked every
  5 minutes and catch up after downtime.
- **Storage:** migration `0024_practice_signals` adds three append-only tables
  and changes no existing one. Take the usual verified backup first.
- **API:** `GET /api/research/practice-signals` (filters `coin`, `timeframe`,
  `setup`, `status`, `min_stars`), `GET .../{signal_id}` (sizing with
  `account_size` and `risk_percent`; `sizing.loss_at_stop_usdt` is the loss at the
  stop with costs counted 1.5 times, from the planned entry). The list takes
  `account_size` and `risk_percent` too, both or neither: then each signal that has
  not ended has the same `loss_at_stop_usdt`, and every signal `size_usdt`, its
  position size as on its page. Without them too, `latest_exit_at` is the latest end
  by the time limit: from the entry, or before it from `expires_at` (the last moment
  it can still enter); null once ended. `POST .../{signal_id}/decisions`
  (`FOLLOW`, `PAPER_ONLY` or `SKIP`, refused once the outcome is known),
  `GET .../track-record` (each row also counts `wins`, `losses` and `zeros` after
  costs, from the first closed signal on; the win share, its range and the average
  only from 30 closed signals on), `GET .../watching` (levels near the price; display
  only, not signals) and `GET .../levels` (below).
- **Key levels** (`owner-answer:key-levels-overlay`): `GET .../levels?coin=` gives
  the twelve levels the engine itself got after the last 15m close: prior-day and
  prior-week high, low, POC, VAH and VAL, and the 48-hour high and low. Each has its
  price, group, calculation, UTC period and the setups that use it. It reads memory
  only. A period with missing data is under `left_out` with the reason. There are no
  numbers when the engine is off, has not run since the API started, or last ran
  before the current UTC day or more than 30 minutes ago. `today_forming` is today's
  high, low and POC so far: "still forming — information only, never used by
  signals". It is read after the signals, from today's 1m candles, every 15 minutes.
  A signal uses the levels of its own setup candle's open, so its 48-hour high or low
  can be an earlier one than the one shown.

### Phone notifications (Telegram, #690)

One-way messages from the API to your phone, so you don't miss earned signals
while away from the chart (`owner-answer:notifications` on #516). **Off by
default.** They need the candle-close scheduler above to be enabled.

**What is sent.** Every message starts with a line that says it is not an order
("RESEARCH — not an order", or the practice label below).

- **Earned signals:** a stored signal with side BUY, SELL or EXIT from a
  strategy at FORWARD_TESTING or FORWARD_PASS. NO_TRADE and signals from
  NOT_VALIDATED or FAIL strategies are never sent. The message gives the coin,
  market, timeframe, side, candle close (UTC), close price, strategy and
  version, stage, and a Charts link (`?instrument=…&timeframe=…#charts` on
  your desk address). The link works on the PC; it does not open on the phone
  away from home. Each signal is sent once. After every scheduler run, signals
  stored in the last 26 hours are checked, so one from the daily check or a
  manual engine run is sent too.
- **Alerts**, once per incident plus a "recovered" message: missed closes
  (scheduler gap), a failed engine run, stale or unavailable data at a run.
- **Daily summary** at `TELEGRAM_DAILY_SUMMARY_UTC` (default `03:00` UTC). **No
  summary means the PC or the API was down**: a stopped process cannot report
  itself. Once the API is back, the latest missed summary is sent once, marked
  "late". With practice signals running it also counts their events in 24 hours.
- **Practice signals** (`owner-answer:practice-signal-telegram`), while the practice
  engine runs: one message each when a signal is **new**, **entered**, **closed** (R
  after costs) or **cancelled** (and why), with coin, timeframe, side, setup, stars,
  entry, stop, target, reward to risk and cost share. Labelled "Practice — not
  validated · not an order".
  - `TELEGRAM_PRACTICE_MIN_STARS` in `.env`: the fewest stars to send, `1` to `5`.
    Empty sends all; `off` sends none. An unusable value turns only these off, and
    the status in step 7 says so.
  - **S4 (gold)** has no stars and ignores that setting. Its entry is already sent as
    an earned signal; its result is added here once the daily check has computed it.
  - **After downtime** everything found more than 15 minutes late comes as one
    "CATCH-UP" message. The first start after an update does the same for the last
    26 hours.
  - **Groups** (`owner-answer:signal-groups-design`): when 3 or more NEW signals
    share side, timeframe and candle close (any coins), they come as one "NEW
    GROUP" message, one line each (coin, setup, stars, entry, stop, target, R:R),
    ending "⚠ Group: … they move together; treat as one trade." The star setting
    applies to each signal first. Entered, closed and cancelled stay one message
    each. A group too long for one Telegram message is split into parts.
  - **Conflicts:** a NEW signal says "⚠ Conflict: <coin> <timeframe> also has an
    open <side>." when that coin and timeframe has an ACTIVE or TRIGGERED signal
    the other way (whatever its stars).
  - Each event is sent once, also across restarts. After a crash while sending, that
    message comes once more, marked "(possible repeat)".

- **Three levels** (`telegram_levels.py`), by the kind of a message and the clock alone,
  never by a price or a result. The first line says the level, the list, the coin, the
  side and what happened; the second one that it is no order; the long part is under a fold.
  - **🔴 act now**: a new paper signal that the record can take, before its planned entry.
    The only message with a sound.
  - **🟡 good to know**, silent: every other message.
  - **⚪ only for the record**: not sent alone, but in the evening summary. Practice
    signals entered, closed, cancelled or found late; paper signals outside 08:30 to
    22:30, or found late, that were not taken; an alert that is over. Without an evening
    summary nothing is held back: these come as 🟡.
  - ⬆️ BUY and ⬇️ SELL, and one 🏁 for every end, with no time or result beside it.

- **The paper lists** (`owner-answer` in issuecomment-8246155254 on #516), all 24 hours,
  only those that `TELEGRAM_SIGNAL_LISTS` names. Empty: none, and every message above
  stays as it is. They only read the records and never delay a check, a record or the API.
  - **`paper`** (T1, R2 and T3 of `hand-paper-record-v1`): **NEW** some minutes after the
    close, with "about" figures, costs, signal points, event risk and the other open
    signals in the coin. The record has not decided yet. Half an hour after the close a
    second message says **ENTERED** with the exact figures, or **NOT TAKEN** and why.
    While your note is missing, NEW and ENTERED also say why the rule spoke, with its own
    values at the close, and the rule's old result, word for word as on the desk.
    **ENDED** gives the result after 1.5 times the costs. If the daily record differs
    from it later, one **CORRECTION** follows. NEW and ENTERED never carry a result or a
    sum, only the number of finished trades. Between 22:00 and 08:30 Colombo a second
    check of the same kind looks; the record takes no trade then, and the message says so.
  - **`all-hours`**, only together with `paper`: the 24-hour record `all-hours-paper-record-v1`
    joins the messages of `paper`, one message a signal for both (see its own section).
  - **`vt-ema`** and **`gold`**: a first look some minutes after 05:30 Colombo, by the
    records' own rules. The daily check decides. VT-EMA's ENTERED and ENDED come from its
    record, about a day later. A gold signal whose first look was sent is not sent again
    as an earned signal.
  - **Figures after your note.** While an open paper trade waits for your note, a later
    signal, an end or a VT-EMA message in the same coin shows no price, no figure made
    from one and no signal points. The same when the notes cannot be read.
  - **Late stays late.** NEW is sent only before the planned entry. A signal found later,
    or whose first message failed or came after the entry, says LATE in its next message.
    Three or more late signals that were not taken come together.
  - **Times.** The line of a message in `notification_dispatches` holds when the signal was
    found (`detail`) and saved; the line `SENT` when Telegram accepted it. Accepted does
    not mean seen.
  - **Switch-on.** The API writes when a list is switched on or off into the same table
    (`mark:<list>:on:<time>`). Only signals after the last switch-on are sent. The first
    mark of `paper` divides your notes: `marks.phone_messages` in the Paper record's
    answer has the finished trades by note `before` and `after` it (`status`: `NEVER_ON`,
    `ON_SINCE`, `NOT_KNOWN`).
  - `TELEGRAM_NOT_TAKEN`: signals the record did not take: `each` and `evening` (both: in the
    evening summary, or one message each when that is off) or `off` (neither). After a
    NEW message the answer always comes.
  - `TELEGRAM_QUIET_HOURS_UTC`, for example `17:30-00:30`: every message in these hours
    arrives without a sound, a 🔴 one too. None is dropped.
  - `TELEGRAM_EVENING_SUMMARY_UTC`, for example `17:00` (22:30 Colombo): a second sign that
    the PC and the API run, with the number of messages sent and failed, and everything
    held back since the last summary that Telegram confirmed, in up to three messages.
    It waits up to ten minutes for the signal check of its own half hour.
  - A setting that cannot be read turns only its own part off. `notifications.paper_lists`
    in the status of step 7 says which, and what does not work now.

**Safety.** The bot never reads messages and has no commands: nothing on the
phone can place, approve or change anything. There are no exchange keys, and
live trading stays disabled. The token is never logged, printed, stored or
returned. A send that surely did not arrive is retried after 10 s and 60 s, then
recorded as failed; it never fails or delays an engine run.

**Sent-once record.** Each message is recorded in the database
(`notification_dispatches`, append-only) before it is sent. When it is not
certain that it arrived (no answer from Telegram, or a crash), it is sent once
more, marked "possible repeat", then never again. Before the planned entry such a
copy of a 🔴 message is 🔴 again; from then on it is 🟡 and says LATE.

**Owner setup (once):**

1. In Telegram, open **@BotFather**, send `/newbot`, choose a name and a
   username ending in `bot`. BotFather replies with the bot token
   (`123456789:AA…`). Keep it private, like a password.
2. Open a chat with your new bot and send it any message (for example `hi`).
   This lets the bot send to you.
3. Find your chat id. In a browser on your PC, open
   `https://api.telegram.org/bot<token>/getUpdates` (paste your token in place
   of `<token>`). In the reply, the number after `"chat":{"id":` is your chat id.
   Close the tab afterwards; never share that address.
4. In `.env` (never in a committed file), set:

   ```text
   TRADING_PLATFORM_SIGNAL_SCHEDULER=enabled
   TELEGRAM_NOTIFICATIONS=enabled
   TELEGRAM_BOT_TOKEN=<token from BotFather>
   TELEGRAM_CHAT_ID=<your chat id>
   TELEGRAM_DAILY_SUMMARY_UTC=03:00
   TELEGRAM_PRACTICE_MIN_STARS=
   TELEGRAM_SIGNAL_LISTS=
   TELEGRAM_NOT_TAKEN=each
   TELEGRAM_QUIET_HOURS_UTC=
   TELEGRAM_EVENING_SUMMARY_UTC=
   ```

5. Restart the stack: `docker compose up -d`.
6. Send a test message:

   ```powershell
   docker compose exec api python -m trading_platform_api.research notify-test
   ```

   It prints `SENT`, or `NOT_SENT` with the reason (for example
   `TELEGRAM_CHAT_ID_MISSING` or `HTTP_401`). It never prints the token.
7. Check the status: `GET /api/research/signal-engine/schedule` now has a
   `notifications` block: `enabled`, or the reason it is off.

**Keep the PC awake (always-on settings,** `owner-answer:hosting` **on #516).**
Without these, scheduler runs and alerts stop while the PC sleeps:

- Windows: **Settings → System → Power & battery → Screen and sleep**: "When
  plugged in, put my device to sleep after" = **Never**. The screen may still
  turn off.
- Docker Desktop: **Settings → General → Start Docker Desktop when you sign
  in to your computer** = on.

### Candle intervals (TF1)

The validated Spot snapshot path (refresh, quality, store, read, indicators,
journal snapshot references) serves 14 Binance kline intervals: 1m, 3m, 5m,
15m, 30m, 1h, 2h, 4h, 6h, 8h, 12h, 1d, 3d, 1w. They are defined once in
`apps/api/src/trading_platform_api/timeframes.py`.

- **Fixed lengths:** every interval has a fixed length, so the same
  fail-closed checks apply unchanged: aligned windows, no gaps, closed
  candles only, exact close_time.
- **Candle grid:** each interval follows Binance's own grid. Most align to the
  Unix epoch. `3d` opens one day after an epoch 3-day boundary (e.g.
  2026-12-04 00:00 UTC), and `1w` opens Monday 00:00 UTC. Both were checked
  against Binance public klines on 2026-12-05.
- **Limits:** refreshes below 1d keep the 90-day window bound; 1d, 3d and 1w
  are bounded by candle count. Reads keep the 501-candle limit.

`GET /api/research/readiness` lists them in `served_intervals.spot`.

- **Not served yet:** `1M` (calendar months, variable length) returns 422.
  That is TF1 part 3.
- **Signal engine:** still uses only each strategy's pre-registered timeframe.
- **Migrations:** `0018` and `0019` widen the snapshot timeframe allowlist
  (additive).

### Research symbols (EX1)

`apps/api/src/trading_platform_api/spot_symbols.py` is the one registry of
Spot symbols. **APPROVED:** BTCUSDT, ETHUSDT, BNBUSDT, SOLUSDT, XRPUSDT.
**RESEARCH:** ADAUSDT, DOGEUSDT, LTCUSDT, LINKUSDT, AVAXUSDT, DOTUSDT, TRXUSDT,
BCHUSDT, PAXGUSDT.

- Research symbols go through exactly the same refresh, quality, snapshot and
  indicator path (`/api/research/spot/{instrument}/...`), with the same
  fail-closed checks.
- `GET /api/research/spot/symbols?include=all` and `GET /api/research/readiness`
  (`spot_symbols`) list every symbol with its `status`, for the desk's picker.
  Without `include=all` the symbols endpoint still returns only the five
  APPROVED pairs, so no picker shows a research coin without its badge.
- Decisions, outcomes, the forward tracker and the signal engine stay on the
  APPROVED pairs. A research symbol gets signals only through its own
  per-symbol stage (first: C2 on PAXGUSDT from the E2v tracker), and they stay
  research-labelled until that symbol's own FORWARD_PASS. A strategy's result
  never transfers to another symbol.
- Migration `0017_research_symbols` widens the two instrument allowlists
  (market payloads, snapshots); existing rows are unchanged.

### Data readiness (OF1)

`GET /api/research/readiness` (optional `market=spot|futures`; 422
`READINESS_MARKET_INVALID` otherwise) is the single source for the Order-flow
desk's badges. Each tool and market has one status: `LIVE` (validated data the
API serves), `CANDLE_PROXY` (an approximation from validated candles),
`RESEARCH_DATA` (validated research data not yet served, e.g. E11a Futures until
OF2), `NEEDS_TRADES`, `NEEDS_BOOK`, `NEEDS_LIQUIDATIONS` or `TO_BUILD`, plus the
data it needs and the issue that tracks it (`usable` is true only for `LIVE`
and `CANDLE_PROXY`). `served_intervals` lists the validated candle intervals
the API serves per market. The browser live view is display only and never
changes a status. Read-only, local research mode only.

### Futures research data API (OF2)

Read-only, local research mode only. Set the folder that holds the E11a files
(the `--data` folder of `research fetch --market um-futures`, which contains
`um-futures/`) before starting the API:

```powershell
$env:TRADING_PLATFORM_FUTURES_RESEARCH_ROOT = "C:\path\to\research-data"
```

- `GET /api/research/futures/symbols`: the Futures research symbols and
  intervals (EX2, EX5).
- `GET /api/research/futures/{symbol}?limit=500` (2–1000): the latest `limit`
  perpetual 1h candles, the premium index (the exchange's basis measure) and
  mark candles for the same hours, and the funding settlements in that window,
  all as exact decimal strings. `provenance` lists each file's SHA-256,
  `fetched_at`, first/last time, row count and the accepted exchange events
  (E11b Amendments 2–3).
- Every read re-validates each file in full (recorded digest, provenance
  header, grid and amendment rules). Fail closed: root not set → 503
  `FUTURES_DATA_NOT_CONFIGURED`; a required file missing → 404
  `FUTURES_DATA_NOT_FOUND`; a file failing validation → 422
  `FUTURES_DATA_INVALID`; a non-research symbol → 404. A missing mark file is
  reported in `mark_unavailable_reason`, never invented.
- This is historical research data as of each file's fetch time
  (`temporal_context: RESEARCH_SNAPSHOT`), not current market data.
- Docker-local stack: `compose.yaml` mounts the host folder
  `TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR` (default `./research-data`,
  where `research fetch` writes) read-only at `/futures-research` in the api
  container and sets the root to it. Run `docker compose up -d` again after
  changing it.
- Study reports (#516 `owner-answer:signal-boxes-api`): `compose.yaml` also
  mounts the host folder `TRADING_PLATFORM_RESEARCH_REPORTS_HOST_DIR` (default
  `./research-output`, where the study commands write their JSON reports)
  read-only at `/research-reports` and sets
  `TRADING_PLATFORM_RESEARCH_REPORTS_DIR` to it. The signal position view reads
  tested expectations from there; a missing folder only makes them
  `UNAVAILABLE`.
- **XAUUSDT (#713):** read from `<root>/xau-forward/um-futures/`, the files
  the daily check's XAU forward step validates and stores, when that folder
  holds them (otherwise from `<root>/um-futures/` like the other perpetuals;
  `data_folder` in the response says which). From the forward folder it is
  served at `1h`
  (with mark) and `1d` (no mark is stored at 1d, so `mark_unavailable_reason`
  is `MARK_NOT_STORED_AT_1D`). Any other interval → 422
  `FUTURES_INTERVAL_NOT_VALIDATED`. `/symbols` lists this in
  `symbol_intervals`.
- Every response carries `order_flow`: `recorded: true` for BTCUSDT and
  ETHUSDT only (the OF5 recorder); otherwise `recorded: false` with the
  reason, so the desk can say so instead of showing empty panels.

### Gold research candles API (PAXGUSDT, #713)

Read-only, local research mode only, same root as OF2.

- `GET /api/research/gold/PAXGUSDT?interval=4h&limit=500` (`1h` or `4h`;
  2–1000): the latest `limit` candles from `<root>/gold/PAXGUSDT_<interval>.csv`
  (the validated gold-study files), as exact decimal strings, with the file's
  SHA-256, `fetched_at`, first/last time, row count and the candles the
  exchange closed early (`accepted_exchange_events`, Gold Amendment 1).
- Every read re-validates the whole file with the gold study's reader. Fail
  closed: root not set → 503 `GOLD_DATA_NOT_CONFIGURED`; file missing → 404
  `GOLD_DATA_NOT_FOUND`; file failing validation → 422 `GOLD_DATA_INVALID`;
  other interval → 422 `GOLD_INTERVAL_NOT_VALIDATED`; other symbol → 404.
- The files are not refreshed daily: the series ends at the file's
  `fetched_at` (`temporal_context: RESEARCH_SNAPSHOT`). Never live data.

### Gold study v1 (EX3)

Pre-registered in `claude-question:EX3` on #516 and approved in
`owner-answer:EX3`. Built exactly; run **once** by the operator. Research only.

1. Scan first (Amendment 1; writes nothing, lists every anomaly in one pass):

```powershell
.venv\Scripts\python -m trading_platform_api.research fetch --research-only --scan-only `
  --accept-exchange-short --symbols PAXGUSDT --timeframe 4h --start 2020-08-28
.venv\Scripts\python -m trading_platform_api.research fetch --research-only --scan-only `
  --accept-exchange-short --symbols PAXGUSDT --timeframe 1h --start 2026-01-01
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --scan-only `
  --symbols XAUUSDT --timeframe 1h --start 2026-01-01 --include-mark
```

   If any `RESULT` line says "would FAIL closed" inside GU, stop and report it:
   any further acceptance needs a separate amendment, and no date moves.

2. Fetch the data (public Binance; fail closed):

```powershell
.venv\Scripts\python -m trading_platform_api.research fetch --research-only `
  --accept-exchange-short --symbols PAXGUSDT --timeframe 4h --start 2020-08-28 `
  --data research-data/gold
.venv\Scripts\python -m trading_platform_api.research fetch --research-only `
  --accept-exchange-short --symbols PAXGUSDT --timeframe 1h --start 2026-01-01 `
  --data research-data/gold
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures `
  --symbols XAUUSDT --timeframe 1h --start 2026-01-01 --include-mark --data research-data/gold
```

3. Run the study once:

```powershell
.venv\Scripts\python -m trading_platform_api.research gold-study --protocol gold-study-v1
```

It writes `research-output/gold/gold-study-v1-4h-<stamp>.{json,md}`.

- **Candidates (k = 3, PAXGUSDT 4h, long-only, next-open fills, no stop):**
  - G1 `ema-cross-4h` (EMA20/EMA50 cross);
  - G2 `donchian-4h-120-60`;
  - G3 `tsmom-4h-180`.
- **Costs:** 10 bps fee + 5 bps slippage per side.
- **Sets:**
  - **GU (judged, unseen):** 2020-08-28 12:00 to the candle opening 2021-09-29 20:00.
  - **GD (sanity, seen):** 2021-09-30 to the candle opening 2026-11-26 20:00.
  - Each set warms up from its own first candle.
  - If GU fails its data checks it is UNAVAILABLE and nothing passes; no date is moved.
- **Hurdles on GU:**
  - expectancy > 0, with a Bonferroni bootstrap lower bound > 0 (5%/3; 20,000 resamples, seed 20261205);
  - return/DD ≥ PAXG buy-and-hold;
  - max DD ≤ 15%;
  - ≥ 20 trades.
- **Hurdles on GD:** expectancy > 0 and max DD ≤ 20%.
- **Verdicts:** `GOLD_HIST_PASS`, `INCONCLUSIVE` (fewer than 20 GU trades) or `FAIL`. Every candidate is reported, with a weekend/weekday entry split.
- **GI (informational, never judged):** XAUUSDT funding statistics at the interval Binance reports, basis vs the PAXGUSDT 1h close, and weekend vs weekday behaviour. Missing GI files make GI UNAVAILABLE without affecting any verdict.
- **Amendment 1 (`owner-answer:gold-amendment-1`, data acceptance only):**
  - Spot `--scan-only` lists every anomaly per symbol and timeframe and writes nothing.
  - `--accept-exchange-short` (only `--research-only` PAXGUSDT 4h/1h) accepts a
    candle the exchange closed early when it opens on schedule, closes at or
    after its open, and the next candle opens on the next boundary. Its OHLCV is
    used as published; the report lists it under `exchange_events` and in Limitations.
  - Missing candles, duplicates, out-of-order rows and bad OHLC still fail closed.
    Candidates, sets, costs, hurdles and verdicts are unchanged.
- **Forward tracking:** passing candidates and R1 (C2 `ema-cross-1d`) go to forward paper tracking on PAXGUSDT and XAUUSDT. That forward-stage item follows this run.

### Gold perpetual data (EX2)

`XAUUSDT` (Binance USDⓈ-M gold perpetual) is a research data symbol of the
Futures fetch and the OF2 API. It is **not** a `funding-carry-8h` symbol.

```powershell
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures `
  --symbols XAUUSDT --timeframe 1h --start 2025-12-01 --include-mark
```

- **Listing check first:** `exchangeInfo` must show a TRADING USDT perpetual.
  The accepted `contractType` is an explicit per-symbol list
  (`ACCEPTED_CONTRACT_TYPES`): Binance lists XAUUSDT as `TRADIFI_PERPETUAL`,
  which is accepted for XAUUSDT only; every other symbol must be `PERPETUAL`.
  A failed check names the exact reason (it is never masked).
  Data starts at the first full hour after its `onboardDate` (any earlier
  `--start` is moved there). The files record `listed_at` and `first_candle`.
- **Funding interval as Binance reports it:** taken from
  `/fapi/v1/fundingInfo` (`funding_interval_source=binance-fundingInfo`) and
  used for the settlement grid and the file name (`XAUUSDT_funding_<N>h.csv`).
  If Binance does not report one, the fetch fails closed (8h is never
  assumed); `--scan-only` says so and lists the settlement gaps.
- **No Spot leg:** there is no Binance Spot XAUUSDT. Klines, premium index,
  mark and funding pass the same fail-closed checks as the E11a symbols,
  except for the funding-gap rule below.
- **Funding-gap rule** (XAUUSDT only; `owner-answer:xauusdt-funding-gap` on
  #516, #629): Binance's XAUUSDT funding history lacks some regular
  settlements (e.g. 2026-06-24 04:00 UTC).
  - A regular settlement missing before a later on-grid one is accepted as an
    exchange event, "missing funding settlement", with its time.
  - It means **no funding paid or received** at that time, because Binance
    published none. Nothing is interpolated or copied, and the file holds no
    row for it.
  - The fetch fails closed if more than 3 are missing in the whole range, or
    2 in a row. A settlement missing at the very end of the range also still
    fails closed.
  - Klines, premium and mark checks are unchanged. The events are listed in
    the API's `accepted_exchange_events`. Every forward report lists them in
    `exchange_events` and Limitations.
  - No gold-study verdict changes; GI stays informational. GI lists the
    events (`funding_events`) and counts each missing settlement as a zero
    slot in its annualised funding mean.
- `GET /api/research/futures/XAUUSDT` serves it with the recorded interval
  (`funding_interval_ms`) and the listing fields in `provenance`.

### Desk perpetuals: DOGE, ADA, LINK and AVAX (owner request 2026-12-18)

`GET /api/research/futures/desk-perps` tells the desk's symbol picker which of
`DOGEUSDT`, `ADAUSDT`, `LINKUSDT` and `AVAXUSDT` to list under Binance USDⓈ-M
Perp, besides the five approved pairs' perpetuals. Public keyless data only; no
existing response changes.

- **Listed (`instruments`):** every stored 1h, 4h and 1d perpetual and premium
  file, the funding file, and any mark file pass the same validation as the
  existing perpetuals. `fetched_at` is the oldest file's.
- **Hidden (`hidden`):** a file is missing (`FUTURES_DATA_NOT_FOUND`) or fails
  validation (`FUTURES_DATA_INVALID`). `reason` names the dataset and interval.
- **Order flow:** the recorder does not record these four; each entry says so.
- **Data:** the daily check already refreshes them once each interval has been
  fetched by hand. Fetch only the intervals reported missing:

  ```powershell
  .venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --perp-only `
    --symbols DOGEUSDT,ADAUSDT,LINKUSDT,AVAXUSDT `
    --timeframe 4h --start 2019-01-01 --include-mark --data research-data/futures
  ```

### Futures data refresh, freshness and timeframes (`owner-answer:desk-live-updates`)

The API keeps the desk's Futures research data current. 40 seconds after each
15m, 1h, 4h and 1d close it fetches the missing perpetual, premium and mark candles
and funding settlements for BTC, ETH, BNB, SOL, XRP, DOGE, ADA, LINK, AVAX and
XAUUSDT, from Binance's public endpoints (no key).

- **Setting:** `TRADING_PLATFORM_FUTURES_REFRESH` in `.env`; on unless it is
  `disabled`. It runs in local research mode only.
- **Your research folder is never written.** It stays mounted read-only.
  Validated copies (the newest 1,500 candles and all funding) live inside the API
  container, are served when they are newer, and are rebuilt after a container is
  recreated. Studies, the daily check, the signal engine and the order-flow tools
  do not read them.
- **Fails closed:** a new file is read back through the same complete validation
  before it replaces anything. A failed download or check publishes nothing;
  retries wait 1 to 15 minutes, and a 418 or 429 answer pauses all of them for at
  least 10 minutes.
- **Chart timeframes the API keeps by itself** (`owner-answer:xau-4h-15m`): 15m for
  the nine other perpetuals, and 15m and 4h for XAUUSDT. The research folder needs no
  file for them. The first copy is the newest 1,500 closed candles (about 15 days at
  15m, 250 days at 4h); after that only new candles are asked for. The gold forward
  check keeps its own files and its 1h/1d rule, and never reads these copies.
- **Needs one manual fetch:** any other symbol or interval with no file in the
  research folder stays "not found".

`GET /api/research/futures/{symbol}` and `.../desk-perps` carry added fields:

| Field | Meaning |
|---|---|
| `as_of` | Close of the last candle every candle dataset has (not the download time) |
| `next_update_expected_at` | When the next refresh is expected; `null` when none is coming |
| `stale`, `stale_reason` | Older than expected by more than 5 minutes, and why |
| `served_from` | `api-refresh` or `research-folder` (`{symbol}` only) |

`provenance` describes the file served, so a refreshed copy shows its own first
candle, row count and SHA-256. A Futures decision is checked against the same
files: after a refresh, use "Read again" before recording one.

`GET /api/research/futures/timeframes` (optional `?symbol=`) lists, per perpetual,
the `timeframes` with validated data, each with the fields above, and those whose
files fail validation under `invalid`. Timeframes the API refuses for XAUUSDT
(all but 1h, 1d, and 15m and 4h once their copies are published) are also under `invalid`, with the refusal's code and reason.
Any other timeframe without files is in neither.

The list is kept in memory. Every 30 seconds the refresher looks at the size and
time of the files, and reads a symbol's files again only when one changed; how
current they are is judged at each request. A file changed by hand therefore
shows in the list within about 30 seconds.

### Spot 15m and 1h data refresh (`owner-answer:e2-spot-refresh`)

While the candle-close scheduler runs, the API also keeps 15m and 1h Spot data
current for BTC, ETH, BNB, SOL and XRP. From 30 seconds after each close it
refreshes one pair at a time, through the same validation as the 4h/1d refresh.

- **Setting:** `TRADING_PLATFORM_SPOT_DATA_REFRESH` in `.env`; on unless it is
  `disabled`. It needs `TRADING_PLATFORM_SIGNAL_SCHEDULER=enabled`.
- **Data only:** no signal engine run, no signal, no notification. The 4h/1d runs
  go first, and nothing starts within two minutes of the next one.
- **Only new candles are stored** (`owner-answer:e2-spot-storage`). The last stored
  candle is fetched again and compared; if it changed, the whole window is fetched.
- **Fails closed:** a failed download or check stores nothing. Retries wait 1 to 15
  minutes; a 418 or 429 answer pauses them for at least 10 minutes.
- **Status:** `GET /api/research/signal-engine/schedule`, field `spot_data_refresh`:
  per pair `as_of`, `stale`, `stale_reason`, `failures` and `retry_at`.
- **Database growth:** about 0.33 MB per refresh, 200 MB a day (measured on
  synthetic data). `GET /api/research/readiness` shows the size now, under
  `database`.

**4h and 1d refreshes** (the scheduler, the daily check and the desk's own refresh;
`owner-answer:reuse-candles-4h-1d`) also store only new candles, in a different way.
They still fetch the whole window, so a candle the exchange corrected is stored again
and used. Every candle equal to the one in the latest stored snapshot keeps its
stored record, with its ids and first download time. If that snapshot does not verify,
all candles are stored, as before, and the log says `stored_candles_not_reused`. One
refresh adds about 0.34 MB instead of 1.9 MB (synthetic data).

### Desk reads kept in memory (E3)

`/api/signals`, `/api/research/forward/verdicts` and
`/api/research/forward/{strategy_id}` keep verified records and Spot snapshots in
memory, so a repeat read takes well under a second. A background reader picks up
new ones about every 10 seconds. Right after the API starts, and for a few seconds
after a 4h or 1d close, a read can still be slow. Stored signals and verdicts are
hashed again by PostgreSQL on every read. Candles are trusted by snapshot id after
the first full verification, because the database refuses changes to them.

### Research perpetuals and Futures intervals (EX5)

The eight research coins' USDⓈ-M perpetuals (`DOGEUSDT`, `ADAUSDT`,
`AVAXUSDT`, `LINKUSDT`, `LTCUSDT`, `DOTUSDT`, `TRXUSDT`, `BCHUSDT`) are research
data symbols of the Futures fetch and the OF2 API, like XAUUSDT. They are not
`funding-carry-8h` symbols, and nothing here enables trading. Their Spot
candles come through the EX1/TF1 snapshot path.

```powershell
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures `
  --symbols DOGEUSDT,ADAUSDT,AVAXUSDT,LINKUSDT,LTCUSDT,DOTUSDT,TRXUSDT,BCHUSDT `
  --timeframe 1h --start 2019-01-01 --include-mark
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures `
  --symbols DOGEUSDT,ADAUSDT,AVAXUSDT,LINKUSDT,LTCUSDT,DOTUSDT,TRXUSDT,BCHUSDT `
  --timeframe 15m --start 2023-01-01 --include-mark
```

- **Chunked fetch and row cap (IF1, claude-correction:futures-fetch-memory):**
  a long range is requested in consecutive chunks of at most 200,000 candles
  (about 22 years at 1h, 5.7 years at 15m, 139 days at 1m). The cap applies
  per chunk, so IF1's 15m range from the 2020-06-01 warm-up start (about
  228,000 rows per symbol) fits. Chunks meet exactly at their edges, and one
  validator sees every row of the whole range in order, so a gap, duplicate
  or overlap at a chunk edge fails closed exactly as it would inside a chunk;
  the file and its `content_sha256` are identical to an unchunked fetch. Every
  dataset (klines, premium, mark, funding, and the carry Spot leg) is
  stream-parsed without whole-text copies; `--scan-only` uses the same path.
  For IF1 data (15m and 1h, into the folder the study reads), always with
  `--perp-only`:

  ```powershell
  .venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --perp-only `
    --symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,AVAXUSDT,LINKUSDT,LTCUSDT,DOTUSDT,TRXUSDT,BCHUSDT `
    --timeframe 15m --start 2020-06-01 --include-mark --data research-data/futures
  .venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --perp-only `
    --symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,AVAXUSDT,LINKUSDT,LTCUSDT,DOTUSDT,TRXUSDT,BCHUSDT `
    --timeframe 1h --start 2020-06-01 --include-mark --data research-data/futures
  ```

- **`--perp-only` (IF1, claude-correction:if1-perp-only-fetch):** IF1 reads
  only perpetual klines, mark and funding, never Spot. Without the flag, a
  carry symbol (BTC, ETH, BNB, SOL, XRP) at 1h also fetches the carry Spot
  leg and applies the carry cross-market halt rule, so a Spot-only event
  (for example the 2020-12-21 Spot halt) would fail a perpetual that IF1
  never reads. With the flag no Spot leg is fetched, written or checked, and
  every perpetual, premium, mark and funding check is unchanged: the five
  carry symbols are then fetched exactly like the eight research perpetuals.
  Without the flag the carry fetch is unchanged. Use it with `--scan-only`
  too. `--perp-only` requires `--market um-futures`.

  The eight listed research perpetuals start at their first full candle after
  listing automatically. The five carry symbols do not: a carry symbol whose
  perpetual was listed after 2020-06-01 (SOLUSDT) fails closed from that
  start, so run `--scan-only` first and fetch it on its own with `--start` at
  the first full month the scan shows data for (IF1: "If a symbol's first full
  month starts later, it starts there").

- **Every TF1 interval:** `--timeframe` takes any of the 14 fixed intervals
  (1m … 1w), for every Futures data symbol. The perpetual, premium-index and
  mark candles use that interval on Binance's grid (3d and 1w on Binance's
  anchors), and the file name carries it (`<SYMBOL>_klines_15m.csv`). Funding
  is always the settlement history. Only candles closed before fetch time are
  requested. A trading halt is accepted only up to 3 hours, counted in candles
  of the interval (12 at 15m; none at 4h and longer).
- **Listing check and first candle:** as for XAUUSDT. Data starts at the first
  full candle after `onboardDate` (an earlier `--start` is moved there). The
  files record `listed_at` (Binance's `onboardDate`) and `first_candle` (the
  first candle in the file: the later of `--start` and the listing); no date
  is assumed. For the true first available candle, fetch from a `--start`
  before the listing (at 1h this fits within the row cap).
- **Funding interval** (`owner-answer:EX5-funding-default` on #516): taken from
  `/fapi/v1/fundingInfo` when Binance lists the symbol there. Binance lists
  only perpetuals whose interval was changed from the default, so an unlisted
  research perpetual is validated on Binance's documented default 8h and the
  file records `funding_interval_source=binance-default-unlisted`. Only E11b
  Amendment 2 extra settlements exactly on the hour are accepted; any other
  history fails closed (`--scan-only` lists off-grid settlements). XAUUSDT
  keeps its strict EX2 rule.
- **Carry symbols off 1h:** BTC, ETH, BNB, SOL and XRP can be fetched at any
  interval too. The carry Spot leg and the common-halt rule apply at 1h only,
  so at other intervals the perpetual files are fetched alone.
- **API:** `GET /api/research/futures/symbols` lists `intervals`.
  `GET /api/research/futures/{symbol}?interval=15m` serves that interval's
  files (default `1h`); an unsupported interval returns 422
  `FUTURES_INTERVAL_UNSUPPORTED`, and an interval that was not fetched returns
  404 `FUTURES_DATA_NOT_FOUND`.

### Signals API (SE3)

Read-only, local research mode only (the desk reads it same-origin):

- `GET /api/signals` — the latest stored signal per strategy version, market,
  symbol and timeframe (by candle close), over the 5,000 most recently created
  records (`scanned` / `scan_limit` in the response). When the scan limit is
  reached the response has `complete: false`, because a key whose latest signal
  is older may be missing; the desk then shows "list may be incomplete". Filters: `market`
  (`spot` | `usdm`), `symbol` (e.g. `BTCUSDT`), `timeframe`, `stage`
  (`NOT_VALIDATED`, `HISTORICAL_PASS`, `FORWARD_TESTING`, `FORWARD_PASS`,
  `FAIL`) and `actionable` (`true` | `false`); an unknown value returns 422
  `SIGNALS_FILTER_INVALID`. List items omit the indicator values.
- `GET /api/signals/{signal_id}` — one record with its full evidence; 404
  `SIGNAL_NOT_FOUND` when unknown.
- `GET /api/signals/{signal_id}/position` — the fields for the signal
  position boxes (#516 `owner-answer:signal-boxes-api`), computed on read from
  the stored C-110 signal, the stored C-111 outcome and the validated candles
  C-111 uses; nothing is stored and no contract changes. Labelled SIMULATED,
  "RESEARCH — not an order"; no order path.
  - `strategy`: `stopless`, `trailing_stop`, `max_bars_held`, `target_defined`
    (false for every engine strategy), `exit_rule_text` (built from the
    strategy's parameters; it does not change `strategy_sha256`).
  - `position.status`: `AWAITING_ENTRY` (the candle after the signal is not in
    the validated candles yet), `OPEN`, `CLOSED` (outcome and exit from the
    stored C-111 only) or `UNAVAILABLE` with a `reason`. BUY only: a SELL is
    `NO_SHORT_ENTRIES_IN_ENGINE`, EXIT / NO_TRADE are `NOT_AN_ENTRY_SIGNAL`.
    Stale, missing or invalid candles, or a replay that disagrees with the
    signal, give `UNAVAILABLE` (e.g. `DATA_STALE`); a replay that has exited
    before C-111 stores the outcome is `EXITED_OUTCOME_NOT_STORED`.
  - `position.entry`: entry time and fill (next open × (1 + slippage), the
    backtest's fill), the stop at fill (fill − the strategy's stop distance
    at the signal bar; none when stopless) and 1R/2R levels labelled
    "reference, not a target".
  - `position.open`: bars held, unrealised return marked to the latest closed
    candle net of entry costs only, the trailed stop (trend-daily-regime), and
    the live rule-exit level where the exit is "the close crosses one price
    level" (C1/C8 SMA200, C3 prior 10-bar low, C6 SMA5, C7 and range
    reversion middle band); otherwise `rule_exit_reason: NOT_A_PRICE_LEVEL`
    with the rule's indicator values now (EMA20/EMA50, momentum).
  - `tested_expectations`: trades, win rate, average win and loss and
    expectancy from the study report whose sha256 the latest trial-ledger row
    for the same `strategy_sha256`, market and timeframe records, read from
    the reports folder `TRADING_PLATFORM_RESEARCH_REPORTS_DIR` and verified by
    hashing the file; the candidate is matched by its `content_sha256` and the
    judged set (S1, S2, S3, S5) that contains the signal's symbol. Never
    computed here; otherwise `UNAVAILABLE` (`NO_RECORDED_REPORT`,
    `REPORTS_FOLDER_NOT_CONFIGURED`, `REPORTS_FOLDER_NOT_FOUND`,
    `REPORT_FILE_NOT_FOUND`, `REPORT_SHA256_MISMATCH`,
    `CANDIDATE_NOT_IN_REPORT`, `SYMBOL_NOT_IN_REPORT`).

Every item has a `label`: `ACTIONABLE_SIMULATED` only when C-110 derives it as
actionable (FORWARD_PASS, VALID and fresh data, not NO_TRADE), otherwise
`RESEARCH_NOT_ACTIONABLE`. Levels are SIMULATED; nothing here is an order.

**Windows Task Scheduler** (daily, after the 00:00 UTC daily close, e.g.
06:00 Asia/Colombo):

1. Task Scheduler → *Create Task…* → name `Daily research check`; *Run only
   when user is logged on* (the Docker stack runs in your session).
2. *Triggers* → *New…* → Daily, 06:00.
3. *Actions* → *New…* → Program `powershell.exe`, arguments
   `-NoProfile -ExecutionPolicy Bypass -File "<repo>\scripts\daily-research-check.ps1"`,
   start in `<repo>`.
4. *Settings* → *Run task as soon as possible after a scheduled start is
   missed*.

The task's *Last Run Result* is `0x0` when everything is READY and `0x1` when
the report lists a PROBLEM.

`strategy=trend-daily-regime&version=1` replays Strategy A instead, on `1d`
snapshots only (other timeframes return `TIMEFRAME_NOT_PRE_REGISTERED` and no
markers). BUY markers show the trend-state transition (EMA20, EMA50, close and
SMA200 at the signal and the previous close); STOP exits show the trailing
stop in effect and the initial stop; an open position reports `current_stop`
for the next candle. SMA200 is recomputed from the snapshot's validated
candles. Any other strategy/version pair is refused with `422
STRATEGY_NOT_REGISTERED`. SMA200 needs a stored 1d snapshot of at least 202
candles (the daily check stores 501).

## V2 validation framework (#659)

Approved in `owner-answer:V2-design` on #516 (1A, 2 OK, 3A, 4A, 5A, target Sharpe 1.0). It applies to studies pre-registered from F-XS on. Existing studies keep their own code (`evaluation.py`, `report.py`, `tournament.py`, `carry.py`, `intraday_futures.py` and `gold_study.py` are unchanged).

- **Verdicts** (`research/statistics_v2.py`, `v2_verdict`): `PASS_TO_FORWARD`, `FAIL` or `UNDERPOWERED`, checked in this order:
  - a missed sample minimum is UNDERPOWERED;
  - every hurdle met is PASS_TO_FORWARD;
  - a mean daily net return ≤ 0 (also at the stressed costs) or a missed risk hurdle is FAIL;
  - with step 5 (studies after F-XS, and F-XS by its Amendment 1), missing only edge gates is UNDERPOWERED when MDS80 > the target Sharpe, else FAIL.

  UNDERPOWERED is never actionable. MDS80 = (z_gate + z(0.80)) × sqrt(365 / T) uses design numbers only.
- **Stationary block bootstrap** on daily portfolio net returns (Politis–Romano, circular, seeded integer draws, exact `Decimal` means):
  - the one-sided lower bound is the `int(q × B)`-th sorted mean;
  - the mean block length is `max(10, spacing, ceil(T^(1/3)))` and the resample count is `max(20,000, ceil(100 / q))`;
  - a study's pre-registration fixes both, and F-XS uses its own numbers.
- **Deflated Sharpe (5A):** PSR against `sqrt(1/(T−1)) × E[max of N]`. The normal-distribution steps are rounded to 6 decimals.
- **Trial ledger** (`research/data/trial-ledger.jsonl`, `research/trial_ledger.py`):
  - one canonical, hash-chained line per candidate per study run, changed only by a pull request;
  - N counts distinct strategy versions with any result: **44** today (Track A's six ideas added after it closed, `claude-note:orderflow-a-close`). C9, C2 on PAXG and R1 on XAUUSDT are rows that do not count again;
  - full digests not on record are `null`, never guessed;
  - a V2 runner calls `trial_ledger.require(path, expected_n)` and fails closed on a broken chain or a lower N;
  - studies after F-XS use the global Bonferroni gate q = 5% / N.
- **Provenance (4A)** (`research/provenance.py`): every V2 report records `code_commit` (40-hex), `dirty: false`, the protocol and strategy digests, every input file's sha256, and the ledger's sha256 and N.
  - The run stops before any computation on a modified tracked file, an untracked file under `apps/api/src`, or missing git. There is no override.
  - `check_report_provenance` refuses a V2 report without them.

## F-XS cross-sectional Futures study: `futures-xs-trend-v1` (#662, simulation only)

Implements the [owner-approved pre-registration](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7577006244) (`owner-answer:F-XS`), with [Amendment 1](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7613307595) and the build details in `claude-question:fxs-build-details`. It runs on the V2 framework above.
- **Candidates:** XS-28, XS-84 and XS-28v on the 13 USDⓈ-M perpetuals.
- **Amendment 2 ([owner-answer:fxs-sol-start](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7645149932), #685):** SOLUSDT's candle and mark files are accepted from **2020-10-01**. Its file records no listing, so it needs this recorded late start.
  - The preflight accepts the late start only when the file's first row is exactly that date and the date is no later than the earliest timestamp the study reads: **2020-10-10 00:00 UTC**. That is the first rebalance (Monday 2021-01-04) minus the skipped day and the day before it, minus XS-84's 84-day lookback.
  - A later start is refused with both timestamps.
  - The report records the late start under `input_late_starts`.
  - Every other symbol keeps the warm-up or listing rule.
- **Rebalance:** every Monday 00:00 UTC, long the top 3 and short the bottom 3, 50% of equity per leg, at 1x isolated, with 1,000 USDT.
- **Costs:** taker fee 5 bps; slippage 3 bps (BTC, ETH) or 5 bps; funding as settled; maintenance-tier liquidation. Every result is also reported at 1.5x fees and slippage.

No parameter can be changed; a change is a new version. Research only: no trading, promotion or live authority, and no verdict is actionable.

**Data (its own folder, so IF1's frozen inputs are never rewritten):** the 13 perpetuals from the 2020-06-01 warm-up start: 1h klines and 1h mark, the funding file, and 1d klines (for the scores). Fetch the 1h set first, then the 1d klines:

```powershell
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --perp-only `
  --symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,AVAXUSDT,LINKUSDT,LTCUSDT,DOTUSDT,TRXUSDT,BCHUSDT `
  --timeframe 1h --start 2020-06-01 --include-mark --data research-data/futures-xs
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --perp-only `
  --symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT,XRPUSDT,DOGEUSDT,ADAUSDT,AVAXUSDT,LINKUSDT,LTCUSDT,DOTUSDT,TRXUSDT,BCHUSDT `
  --timeframe 1d --start 2020-06-01 --data research-data/futures-xs
.venv\Scripts\python -m trading_platform_api.research if1-margin-tiers `
  --carry-margin-tiers research-data/futures/margin-tiers.json `
  --out research-data/futures-xs/if1-margin-tiers.json
```

**Before running (owner-answer:fxs-build-details):** F-XS is **not run until IF1's result (its 6 strategy versions) has been recorded in the trial ledger** (`apps/api/src/trading_platform_api/research/data/trial-ledger.jsonl`) by a merged pull request. Until then the runner refuses with "intraday-futures-v1 is not recorded in the trial ledger". The deflated-Sharpe N is read from the ledger at run time plus F-XS's 3 (24 once IF1 is recorded), never hard-coded. The runner prints the N it used and records it in the report (`provenance.ledger_n`, `deflated_sharpe_trials`).

**Run** from a clean checkout of the commit to be recorded, with the package installed editable from that checkout (`pip install -e .`). The run refuses an installed copy that is not this checkout.

```powershell
.venv\Scripts\python -m trading_platform_api.research futures-xs `
  --protocol futures-xs-trend-v1 --data research-data/futures-xs `
  --margin-tiers research-data/futures-xs/if1-margin-tiers.json `
  --out research-output/futures-xs --stage development
# Review the development report; then, once, on the same commit:
.venv\Scripts\python -m trading_platform_api.research futures-xs `
  --protocol futures-xs-trend-v1 --data research-data/futures-xs `
  --margin-tiers research-data/futures-xs/if1-margin-tiers.json `
  --out research-output/futures-xs --stage holdout
```

- **Fails closed before any computation**, with nothing written:
  - a missing, short, truncated or changed input file;
  - a settlement without a 1h bar and a mark;
  - margin tiers not covering 0 → 4 × capital;
  - provenance: a modified tracked file, an untracked file under `apps/api/src`, missing git, or a commit that is not a full 40-hex SHA;
  - the trial ledger: a broken chain or edited line, N below 15, or no IF1 result recorded in it.
- **Holdout lock and claim file:**
  - Development (2021-01-01 → 2024-12-31) reads no candle at or after 2025-01-01. `--stage development` writes `futures-xs-trend-v1.json` and `.md` once; a second development run is refused.
  - `--stage holdout` re-checks the commit, ledger, protocol, margin file, every input digest and the frozen development result. Any difference: refused, nothing claimed.
  - It then creates the exclusive claim file `research-data/futures-xs/.futures-xs-trend-v1-holdout.claim.json`, and only then evaluates the holdout (2025-01-01 → 2026-12-04), once.
  - A second holdout run is refused, even from another output folder. An interrupted run consumes the claim; there is no retry and no claim deletion.
- **Report:**
  - `provenance` (code commit, `dirty: false`, protocol and strategy digests, the sha256 of every input file and of the margin file, the ledger's sha256 and N), the deflated-Sharpe trial count (ledger versions at run time plus F-XS's three) and the design numbers (T, z_gate, MDS80, target Sharpe 1.0);
  - per candidate and set, at 1x and 1.5x costs: daily equity, net return, mean daily net return, annualised Sharpe, max drawdown (daily 00:00 equity: the hurdle), the max drawdown on every 1h mark (information only, never a hurdle), yearly returns, liquidations, contributions (long/short legs, per coin, funding, fees), turnover and BTC 200-day regime splits. On D also the block-bootstrap lower bound and the deflated Sharpe;
  - the equal-weight basket and cash (information only), the build details, the Limitations, and after the holdout the verdicts with every hurdle.
- **Verdicts** (Amendment 1 order):
  - **UNDERPOWERED** if D has fewer than 500 days or 150 rebalances.
  - **PASS_TO_FORWARD** if every D and H hurdle is met.
  - **UNDERPOWERED** (`EDGE_GATE_NOT_MET_DESIGN_UNDERPOWERED`) if, on D, only the edge test is missed, the mean daily net return is > 0 at 1x and 1.5x costs, every other D hurdle is met, there was no liquidation and MDS80 > 1.0.
  - **FAIL** otherwise.
  - **UNAVAILABLE** (`MARK_GAP_WHILE_HELD`, `owner-answer:fxs-mark-gaps`) instead of any of these when a candidate held a coin in an hour without a mark, in any of its D or H runs (1x or 1.5x). This is no verdict (V2 step 1: required data missing): it can never pass and is not a FAIL. The gap count stays in the report (`liquidation_unchecked_bars`). Other candidates are judged normally.
- **Import:** `python -m trading_platform_api.research record-verdict research-output/futures-xs/futures-xs-trend-v1.json` stores it as **C-109 schema 4** (code commit, ledger sha256 and N, deflated-Sharpe trials, V2 statuses), with its hurdle rows (C-109 schema 3).
  - The import refuses a report without valid provenance, with a protocol or strategy digest that is not the approved one, whose own `report_sha256` does not match, or with no holdout.
  - `GET /api/research/forward/verdicts` serves these under `v2_verdicts`; the older lists are unchanged.
- **After a result exists:** the three F-XS versions are added to the trial ledger by pull request.

## F-VT vol-targeted trend study: `futures-vt-trend-v1` (#679, simulation only)

Pre-registered in `claude-note:F-VT-final` on #516 and approved in
`owner-answer:F-VT`, `owner-answer:F-VT-risk` (per-coin volatility target
0.10) and `owner-answer:F-VT-holdout-data`. Research only, with no trading
authority. Built in two parts: the data fetch and the validate stage
(check (a)) in #695, and the rules, stages, selectivity tests and verdict
import in the second #679 PR.

**Data (two folders, #671).** Fetches into one folder with different
`--start` dates are refused, so each folder has its own funding file. Both
fetch BTCUSDT and ETHUSDT with `--perp-only --no-premium`. The 1h run goes
last.

```powershell
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --perp-only --no-premium `
  --symbols BTCUSDT,ETHUSDT --timeframe 1d --start 2019-12-01 --data research-data/futures/fvt/daily
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --perp-only --no-premium `
  --include-mark --symbols BTCUSDT,ETHUSDT --timeframe 1h --start 2019-12-24 --data research-data/futures/fvt/hourly
```

- **`daily`** holds 1d klines for signals and warm-up. Its funding file is
  not used.
- **`hourly`** holds 1h klines, 1h mark and funding, for fills, liquidation
  and funding.
- **`--no-premium`** skips the premium-index download and its checks. F-VT
  never reads the premium index, whose history starts later than F-VT needs.
  - It is allowed only with `--market um-futures --perp-only`; otherwise the
    fetch refuses it.
  - Every file it writes records `premium=skipped` in its provenance header,
    and the fetch prints the skip.
  - Every other perpetual check is unchanged. Without the flag the fetch
    behaves as before.

**Check (a): validate, before the holdout locks.**

```powershell
.venv\Scripts\python -m trading_platform_api.research futures-vt --protocol futures-vt-trend-v1 --stage validate
```

It computes no return and reads no strategy code. For both coins it checks:

- every file passes the E11b validation;
- in `daily`, the first 1d candle opens on or before **2019-12-07**, giving
  the 85 daily closes before 2020-03-01 that an 84-day return needs, and the
  1d candles cover every holdout day;
- in `hourly`, the 1h klines, 1h mark and funding cover **2020-03-01 →
  2020-12-31**, and the 1h mark has **no gap** in that range, whether or not
  a coin would be held.

A missing folder or any failed check stops it with every reason, and nothing
is written. On success it writes
`research-output/futures-vt/futures-vt-trend-v1-validate.json`. The record
holds the code commit (a clean tree is required, as in V2 4A) and the SHA256
of every file it checked. Post the outcome on #516: **the holdout locks from
that comment.** If check (a) fails, the pre-registration goes back to the
owner, and no date moves on its own.

The holdout stage refuses to claim H unless a passing validate record
exists for exactly the same files. Any file changed in either folder means
validate must run again.

**Run order: validate, development, then holdout only if allowed.**

```powershell
.venv\Scripts\python -m trading_platform_api.research futures-vt --protocol futures-vt-trend-v1 --stage development `
  --margin-tiers research-data/futures/if1-margin-tiers.json --fxs-report research-output/futures-xs/futures-xs-trend-v1.json
.venv\Scripts\python -m trading_platform_api.research futures-vt --protocol futures-vt-trend-v1 --stage holdout `
  --margin-tiers research-data/futures/if1-margin-tiers.json --fxs-report research-output/futures-xs/futures-xs-trend-v1.json
```

- **Before any computation:**
  - a clean tree at a full commit (V2 4A);
  - every input valid and covering the set, with the warm-up;
  - the margin file covering both coins;
  - the trial ledger with N ≥ 24, including F-XS's three versions.

  N is read from the ledger at run time and F-VT adds its four versions, so
  it is expected to be 28. The edge test uses q = 5% / N.
- **Candidates:**
  - **VT-EMA:** long while EMA20 > EMA50, short while below.
  - **VT-TS84:** the sign of the 84-day return.
  - **VT-EMA-S and VT-TS84-S:** the base rule, flat in weeks where a coin's
    Monday score is in the weak development tercile.
- **Sizing:** per coin, 50% of equity × min(1, 0.10 ÷ 30-day volatility).
  It trades on a direction change and at every Monday 00:00 UTC reset, the
  difference only.
- **Costs:** 5 bps taker fee, 3 bps slippage, funding as settled, and
  liquidation on the 1h mark. The 1.5× run is judged.
- **`development`** (2021-01-01 → 2026-12-04, written once):
  - each candidate at 1× and 1.5× costs, plus the vol-matched always-long
    benchmark and cash;
  - the D hurdles and each candidate's development status;
  - the strength tiers, fixed from development scores before the holdout;
  - for a filter variant whose base is positive: the paired edge test, the
    random-filter control and the side-by-side figures. When the base is not
    positive, the variant is not tested.
- **Conditional holdout:** the holdout runs only if a base candidate meets
  every D hurdle or is step-5 UNDERPOWERED. Otherwise development marks it
  `NOT_ALLOWED`, its statuses are final, and the report can be imported as
  it is. H stays unseen.
- **`holdout`** (2020-03-01 → 2020-12-31, claimed once):
  - it needs the frozen development result and a passing validate record for
    the same files;
  - it writes the exclusive claim file in the `hourly` folder, then runs H
    once;
  - the report adds the H hurdles, check (b) (each candidate against the
    benchmark, information only), the tier test for each tested filter, the
    F-XS correlation table (information only) and the final verdicts.
- **Verdicts, in order:**
  1. UNAVAILABLE: a mark gap while a coin is held.
  2. UNDERPOWERED: a sample minimum is missed.
  3. PASS_TO_FORWARD: every D and H hurdle is met. A filter must also pass
     its tests and improve both net profit and Sharpe.
  4. FAIL: a non-positive mean at 1× or 1.5× costs, or a risk hurdle missed.
  5. UNDERPOWERED: only the edge test is missed and MDS80 is above 1.0;
     otherwise FAIL.

  No verdict is actionable.
- **Import:** `record-verdict` stores the report as C-109 schema 4
  (`FUTURES_VT_TREND`), the same as F-XS.
- **Build details:** the report lists the mechanics the approved text left
  open (`vt_trend.BUILD_DETAILS`), for example how coin-weeks, tiers and the
  random-filter control are measured.

### VT-EMA paper record (`vt-ema-paper-record-v1`, paper only)

**Paper record — not proven.** VT-EMA (F-VT, version 1) followed on paper from **2026-12-28 00:00 UTC**, as a record only: text `claude-question:vt-ema-paper-record-v1` (#516, issuecomment-8112794138), approved in `owner-answer:vt-ema-paper-record-v1` (issuecomment-8113412955). It is not a test: no forward place, no counted trial, no unseen data, and VT-EMA's verdict stays `UNDERPOWERED`. No order path, no keys, no size advice.

- **The rule, unchanged.** `research/vt_paper_record.py` replays the study's own book (`vt_trend.run_set`, VT-EMA): BTCUSDT and ETHUSDT perpetuals, long while EMA20 > EMA50 of daily closes and short while below, 50% of the book x min(1, 0.10 / yearly volatility) per coin, trades at 00:00 UTC on a direction change and every Monday, 5 bps fee and 3 bps slippage a side, funding as settled, the study's liquidation check. The rule digest (`eee18b5a…`, trial-ledger row 28) and the protocol digest are pinned; a changed digest refuses to compute. Daily closes start 2019-12-01, as in the study (the EMA depends on it).
- **Daily check.** `daily-check` fetches, validates and stores the files in `research-data/vt-ema-paper-record/um-futures/` (`--vt-record-data`): 1d klines from 2019-12-01, and 1h klines, 1h marks and funding from 2026-12-28. It builds the record's own margin file `vt-margin-tiers.json` from F-VT's margin file (`--vt-margin-tiers`, default `research-data/futures/if1-margin-tiers.json`; `owner-answer:vt-record-margin-dates`, issuecomment-8114694998): the same BTCUSDT and ETHUSDT tier-1 values, effective 2026-12-28 to 2028-01-01 (end exclusive), with a provenance block naming the source file, its sha256 and that answer. The source file is not changed and does not need to cover dates from 2026-12-28. If it is missing or has no tier-1 row for BTCUSDT or ETHUSDT, the check says so and writes nothing. From 2028-01-01 the record shows `DATA_FAULT` (margin tier unavailable) until the values are looked at anew. It also writes `first-run.json` once. If `TRADING_PLATFORM_FUTURES_RESEARCH_HOST_DIR` points elsewhere, pass `--vt-record-data <that folder>/vt-ema-paper-record`.
- **API.** `GET /api/research/vt-ema-paper-record` (read-only, local research mode) computes the record from those files on each read: per coin the position (long, short, flat), its size, the date and price of the present direction's entry, the open result after costs and funding; for the book the total result after costs since the start beside holding both coins long at the same volatility (the study's benchmark), the largest fall, the next review date, the last data update and any stop; one row per day. Beside the record's figures each coin has `page` for its full signal page: EMA20 and EMA50 of the newest daily close, the next daily close at which they would be equal (`turning_price`), yearly volatility, the rule's part of the account, the next reset, costs, event risk of the next 12 hours, and the finished positions. The record and its file for the daily check do not have it. Beside it stands `size_at_entry_usdt`, the size at the average entry price. **While a paper trade in the coin waits for the owner's note** (`hidden_coins.py`, `owner-answer:common-signal-card-build`) an open position has no running figure: null are `open_result_usdt`, `open_result_pct`, `funding_while_open_usdt`, `last_close` (also in `page`), `size_notional_usdt` and `share_of_book` (both counted at the last close) and `result_since_start_usdt`. `running_after_note_on` names the trade to mark; `running_hidden` is `AFTER_YOUR_NOTE`, or `NOT_SHOWN_NOW` when it is not known whether a trade waits (no check finished since the API started, or unreadable files), else null. Notes that are off or damaged count as not saved; an old check alone closes nothing. Gold (S4) in `GET /api/research/practice-signals` has the same `page` without the last ones, and the funding of an open signal so far (`gold_signal_page.py`).
- **Present fields and the direction now.** Each coin's position, size and open result are under `at_last_daily_close`: the book at the last daily close covered, before the rule's signal at that close is applied. `direction_now` gives the rule's direction in force since the last 00:00 UTC (from the study's own `signals` on closed daily candles), the time it applies from, whether it differs from the figures, and the target share of the book (set at the start, each Monday and on a change). It is given from the first morning, 2026-12-28. When the daily close before the last 00:00 is missing it says "data missing"; on a change day `status_reason` says the figures follow after the next close.
- **Days.** Days whose close came before the first daily run are marked "computed later from closed candles". The record ends at the last 00:00 UTC that every file covers; later days are "data missing", never guessed. A gap inside the record (for example a held hour without a mark) is `DATA_FAULT`: the figures stop at the day before it until the operator repairs the files.
- **Stops (final).** A 25% fall from the highest daily value; any liquidation; the owner's word or a data fault that cannot be repaired, each added to `RECORDED_STOPS` by a reviewed PR. A restart needs a new text.
- **Reviews.** 12 months after the start and at least 10 direction changes, whichever is later; then every 12 months (start anniversaries). Each reports `CONSISTENT`, `NOT_CONSISTENT` or `STOPPED`; none changes the verdict.
- **Not done here:** the non-counting trial-ledger row the text mentions (left for a later PR; only one open PR may change the ledger) and the app panel (Lane U, after a design the owner has seen).

### Hand paper record (`hand-paper-record-v1`, paper only)

**Lead — followed on paper, nothing passed.** Step 2 of `all-weather-plan-v2` (#516, issuecomment-8140887302), approved with two additions (issuecomment-8141122448); addition 1, section 5 (issuecomment-8141289282, approved in issuecomment-8141342174). The texts are those Lane R pinned in PR #850 (`broad_approved.HAND_TEXTS`, `data/broad-signal-hand-*.md`). Four readings answered by the owner in `owner-answer:hand-paper-record-readings` (issuecomment-8141463938). It replaces `near-miss-paper-record-v1`, which is never started. No order path, no keys, no size advice. Code: `research/hand_paper_record.py`, which imports the study's engine and Lane R's hand view (`broad_hand`, `broad_hand_study`) and changes neither.

- **Members:** T1 on 4h with its own exit and stop (stop 2x ATR), R2 on 1h for 24 hours, T3 on 4h for 48 hours; the seven design coins; new days only, a flat start.
- **Main result: the hand view** (`broad_hand.HandView(..., open_at_end=True).run(members)`): the owner's hours, 0.5% of the 1,000 USDT book at risk a trade, 2% a side and 100% of the book in open positions for the whole group, the exchange's minimums (rounded down, skipped if under), day-by-day booking at the day's last price. An open trade carries the 1.5x entry cost it paid; its exit cost comes when it closes. Every skipped signal is counted with its reason. **The days and the 75% stop are judged on it.**
- **Trend and volume (addition 1, section 5):** each T1 and T3 trade is marked at entry with `broad_hand.b_marks` (trend, volume, both), and the result per trade of the two sets is shown. Never judged; R2 gets no mark.
- **Lines, for information, never judged, each a hand-view book of its own:** T5 on 4h at the hold the final-hold rule gives on data before 2025 (reading 1); the group with no new trades while BTC is falling (Lane R's form `NOT_FALLING`: BTC's close more than 10% below its close 28 days before, on the last complete UTC day before the signal; reading 3); each member's sells alone, one line per member (reading 2). A line follows its members: a member that does not start takes its sells line with it, the BTC line holds only the members that started, and if none starts the record does not start (listed in the freeze record). T5's line does not depend on the check. The all-hours view with the study's sizing stands beside, for information.
- **1. Freeze record (once, on the owner's PC, after this code is merged and the API rebuilt).** It reads the screen's data before 2025 (the seven design coins), works out T5's hold and each member's own hand-view result on 2020-2024 after 1.5x costs (reading 4; Lane R's `Study.hand`), names the start (the next 00:00 UTC), lists the readings and writes `research-data/hand-paper-record/freeze.json`. **A member at or below zero does not start and is not replaced; if none is above zero it refuses (`NO_MEMBER_STARTS`).** It refuses a second run.

```powershell
.venv\Scripts\python -m trading_platform_api.research hand-record-freeze `
  --approval https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-8141122448 `
  --files-sha256 <sha256 of research-output/broad-signal-study-v1/broad-signal-files.json, as posted> `
  --rules-sha256 <sha256 of research-output/broad-signal-study-v1/binance-usdm-rules.json, as posted>
```

  Defaults: `--data research-data/futures`, `--files research-output/broad-signal-study-v1/broad-signal-files.json`, `--rules research-output/broad-signal-study-v1/binance-usdm-rules.json`, `--texts docs/research/data`, `--out research-data/hand-paper-record`. It prints the start, T5's hold, the members that start and the file's sha256. **Post the sha256 on #516 before the start**, and enter the record's counted trial in the ledger when it starts.
- **2. Daily check.** Once `freeze.json` exists, `daily-check` fetches and validates the seven perpetuals' 15m and 1h klines and funding from 150 days before the start (`--hand-record-data`, default `research-data/hand-paper-record`), stores them in `um-futures/` there and adds a line to `runs.jsonl`. The 150 days are read for the indicators only: no trade, no stored result, nothing shown from them.
- **API.** `GET /api/research/hand-paper-record` (read-only, local research mode): the hand view of the group, each member's part, the mark and the lines (present positions, result after 1.5x and 1x costs, above the market, largest fall, largest position and risk a side, skipped signals by reason); the all-hours view beside; the freeze record's sha256; missing 15m prices; one row per day with the group's hand-view value and "recorded by the daily run" or "not running".
- **Stop (final):** at a day end at or below 75% of the highest day end (the start, 1,000 USDT, included); open trades are closed at the next 15m open with 1.5x costs. The owner's word to end it is added to `DISCONTINUED` by a reviewed PR. A stopped or discontinued group cannot pass.
- **Reviews:** a report after 12 months, for information only. The one judgement after 24 months (above zero in total and in at least 4 of 7 coins, score at least 1.0, 1.5x costs) is a counted trial; it is not computed by this version.
- **For the screen.** `GET /api/research/hand-paper-record/desk` (read-only; the approved `paper-record-screen-design`, issuecomment-8149765277). Code: `research/hand_record_desk.py`, `hand_signal_check.py`. The record, its files and its own answer are unchanged.
  - **`record`:** the whole answer above, as it is; only open positions that wait for a note have no figures ("The older note first"). Beside it: a short `reason_code`; `finished_trades` and `open_trades` one by one with their stop prices; `safety_stop` in USDT.
  - **`signals_not_taken`** (`owner-answer:practice-signals-lists-panel`, issuecomment-8220575912): every signal the record left out, up to its last day end, newest first: `signal_id`, `member_key`, `coin`, `side`, `signal_at`, `reason`. They are the ones counted in `main_result.group.skipped`. No result, on purpose. `null` when the trades cannot be worked out. Later ones are in `today.signals`.
  - **`page`** (`owner-answer:full-signal-pages`, issuecomment-8231644724; `research/signal_page_fields.py`): on every trade and signal, for its full page. It holds the close of the signal's candle; the rule's own values at it (T1 EMA20, EMA50, ATR; R2 the day's average, distance in ATR, slope of EMA200; T3 ADX before and now, +DI, -DI); the trend-and-volume mark (T1 and T3 only); costs in percent of the position and of the risk, and in USDT for a trade that was taken (`costs_usdt`; while it is open the way out is counted at the entry price, because a cost that moved with the last price would show how a hidden trade is doing); the practice signals' levels known at the signal; and event risk. The values are read from the rule itself while it runs, so there is no second copy of a rule. Yesterday's POC, VAH and VAL stand under `not_known`: the record keeps no 1-minute candles. Event risk is read by the calendar that counted at the signal (see "Economic event calendar"), and is `NOT_KNOWN` for a signal older than the first one. `strength` (form B of the signal strength rules, issuecomment-8244769187) counts three practice points at the signal: costs (from its own close), trend 4h and 1D (from the record's 1h candles) and event risk, each by the practice function itself, "x of 3", never stars; level and order flow do not count here. It is a display count: part of no rule, no result and no practice count. VT-EMA and gold are `NOT_SCORED`. A signal not taken also has an entry (its own close) and stop "for information", never a result. The signal strength rests only on what was known at the signal; later prices and the real entry do not change it. Limit one: a part that is not known ("?") can become known later, when a missing candle or the calendar file can be read again. Limit two: if Binance corrects an old candle, the strength is counted with the corrected one.
  - **`page.loss_at_stop_usdt`** (loss at the stop with costs): on every trade and signal of this record: `planned`, `costs`, `total` (two decimals), `cost_multiple` "1.5", `about_entry`, `funding_included` false. `planned` is quantity x |entry - stop|, rounded; `costs` is 1.5 times fee and slippage of one side x quantity x (entry + stop), rounded up; `total` is their sum. Funding and a price jump past the stop are not in it, so the real loss can be larger. While a signal waits it comes from the figures under `about` (`about_entry` true). From the entry on it stays the same, also after the end, because it is made from entry, stop, size and the fixed cost rate alone; the screen stops showing it when the trade's exit is in the answer. `null` for a signal without a trade; not there with `AFTER_YOUR_NOTE`. VT-EMA, gold and the 24-hour record do not have it.
  - **Hidden until the note:** while a trade in a coin is open and its note is not saved, `page` of every later signal in that coin, taken or not, holds only `AFTER_YOUR_NOTE` and the trade that waits (`signal_id_to_mark`, the oldest). Its prices would show how that trade is doing. If the notes cannot be saved or read, every open trade counts as waiting.
  - **The older note first** (additions 2 and 3 to the mark-card rules; `hand_paper_marks.closed`): such a later signal also has no figure in any row (entry, stop, size, risk, `about`, last price, result, funding, exit price, reason and time; also in `today.exits`, `differences` and the open positions under `record`), `can_mark` is false and a note on it is refused. It opens with the older note or the older trade's end, as soon as the record or a check knows that end. At the same signal time neither is the later one. **The other way round:** an open trade that has its note keeps back what moves with the price (`last_price`, `open_result_after_entry_cost_usdt`, funding) while another trade in its coin is entered without a note, from that one's planned entry on; `running_after_note_on` names it, otherwise null. The sums and the account's curve stay: they hold every ended trade. The record's own answer (`GET /api/research/hand-paper-record`) is not changed; no screen reads it.
  - **`today`:** the signals since the record's last day end. The API works them out by itself after each full hour from 03:00 to 16:00 UTC (08:30 to 21:30 Colombo) and 30 minutes later, with the record's own code, from the record's stored candles and the newer copies the chart refresh keeps (`TRADING_PLATFORM_FUTURES_REFRESH`). It makes no request of its own and writes nothing.
  - **Estimated or exact:** until the entry candle has closed (`exact_at`), a signal is `WAITING_FOR_ENTRY` and its estimates stand under `about` alone, as if the last price stood still; `likely_reason` says that the record would probably leave it out. `entry_price`, `stop_price`, `size_usdt` and `risk_usdt` are exact or null.
  - **Never "no signals" without a check:** `status` is `CHECKED`, `CHECKING` (under 10 minutes after a close), `NOT_CHECKED` with the reason, `ENDED` or `OFF`. A 15m or 1h candle missing after the record's last stored one gives `NOT_CHECKED` with the coin and the time. Each check is a process of its own with a time limit.
  - **`differences`:** trades on which the last check and the record do not agree, with both versions. The record counts.
- **The owner's notes** (`owner-answer:paper-record-screen-notes-and-about-figures`, issuecomment-8149991224). Code: `hand_paper_marks.py`. `POST /api/research/hand-paper-record/marks` with `signal_id`, `seen_in_time`, `would_take`; the server sets the time. A note is never an order and never changes the record.
  - **Files:** `marks.jsonl` (one line a note) and `checks.jsonl` (what each check showed) in `research-data/hand-paper-marks`, only ever added to. Not in the database; the nightly record files backup takes the folder along (`--hand-paper-marks`).
  - **Before it saves**, the API checks again if a newer 15m candle has closed. Refused, with nothing stored: `ALREADY_MARKED`, `TRADE_ENDED`, `SIGNAL_NOT_TAKEN`, `RECORD_ENDED`, `UNKNOWN_SIGNAL`, `OLDER_NOTE_FIRST` with `signal_id_to_mark` (an older open trade in the coin has no note), and `NOT_CHECKED` when the prices are too old to know.
  - **`mark`** on each trade and signal, with `counts`. A note counts only if it was saved before the trade ended. A stop's time is the start of its 15m candle, so a note saved inside that candle is kept but reads `ended_before_saved`, and the trade counts under "No mark". `channel` is `page` or `telegram` (older notes: `page`). `before_entry` is true when it was saved before the planned entry; exactly at it is not before it.
  - **One note a signal, one way to save** (`hand_paper_marks.decide`), under a lock of the operating system on `notes.lock` in that folder (`notes_lock.py`). It also holds between two processes and is let go when a process dies. Where a folder knows no such lock, it holds inside the API's one process, as before.
  - **`marks.by_channel`** (`telegram-answers-v1`, issuecomment-8260374891): the finished trades by `page` and `telegram`, and in each by the time of the decision: `before_entry_would_take`, `before_entry_would_leave`, `after_entry_would_take`, `after_entry_would_leave`, `seen_too_late`, `after_later_card` (see below), `saved_not_counted`, `all`; beside them `no_answer`. A description only: it does not say whether your judgement is better. For a note from the page the stored figures are those of the newest check, not always what the page showed.
  - **`marks.summary`:** the finished trades by note (seen and would take, seen and would not take, missed, written after a later card, no mark, all). **`mark.after_later_card`:** the note was saved when a later signal of its coin, expected or taken, was already known (from `checks.jsonl`, else from the signal's time), and before the older note came first: he may have seen how the trade was going. Such a trade stands in the row `after_later_card` and in no other but all; null: not known, and then it stays in its usual row. `marks.older_note_first` says since when; written once with `python -m trading_platform_api.hand_paper_marks older-note-first-is-live` (`older-note-first.json` beside the notes). **`marks.phone_messages`:** the same apart for signals before and after the phone messages were first switched on. **`marks.with_reasons`:** the same apart for signals before and since the note cards show their reasons; the moment is written once, on the day the screen goes live, with `python -m trading_platform_api.hand_paper_marks new-cards-are-live` in the API's container (`new-cards.json` beside the notes; no setting). **`rule_sentences_on_old_years`** (top of the answer): the fixed sentence on the old result of T1, R2 and T3, from `all_hours_record.SENTENCES`; the screen keeps no copy. **`marks.without_trade`:** notes on signals that are no trade in the record, with the reason.
  - **For the live result of open trades** (the screen works it out, on the coin of the chart only; it is never saved): an open trade has `funding_so_far_usdt` (below zero: cost) and `funding_counted_to`, the last payment in it (null with 0.00 when none came since the entry); both null until its note is saved. `protected_coins` names the coins in which **no list** may show a live result: from the planned entry on of a signal without a note until its trade has ended. It is `"all"` when the notes are off or cannot be read, or when an entry could have come that no check has seen. `protected_next` names coins that are protected from a coming entry on (`coin`, `from`). From `protected_good_until` on, the screen itself treats an answer it still holds as `"all"`.
- **Not done here:** the 24-month judgement, the record's ledger row (at the start) and the app panel (Lane U, after a design the owner has seen).

### Results so far of all open signals (`owner-answer:common-signal-card-build`)

**Not a result of any list, never counted, not evidence.** `GET /api/results-so-far` gives one row for each open signal of every list: the way from the entry to the last futures price, less the costs of both sides as that list counts them (1.5 times in the paper lists and order flow, once in the others) and the funding it knows. `results_so_far.py` checks each full hour while the API runs, and every five minutes after a failure. It runs only where the API already refreshes public futures candles; it has no setting of its own.

- **Requests:** keyless `GET`s to `fapi.binance.com`: one for the last prices of all coins, and the candles of each coin with an open stop or target, which only tell whether one was touched since the last look. No key, no account, no order path.
- **Kept in memory only.** After a restart the first check comes at once and reads the candles again from the entry on.
- **`POST /api/results-so-far`** from the app's own page: `{}` when the desk is opened (a check, unless the last good one is younger than five minutes), or `{"list", "signal_id"}` for one card (a pause of 30 seconds a coin). Both take `account_size` and `risk_percent`, as `GET` does; without them practice signals have only a percentage.
- **Hidden results win.** The rows are worked out when asked, after the newest notes and check of the paper record (`open_signals.py`). In a coin whose paper trade waits for a note a row is `AFTER_YOUR_NOTE` and nothing else, the trade itself has no row, and a request for it is refused with the same words each time. When it is not known, every row but gold is `NOT_SHOWN_NOW`. The head never names a coin.

### Live order-flow paper signals (`order-flow-paper-v1`): live program and desk

**Research paper, unvalidated. A record without a verdict.** The rules are the third issue of `order-flow-paper-v1` on #516 (issuecomment-8229277993, approval of the rules 8229890276); this build is `owner-answer:order-flow-paper-v1-build` (issuecomment-8230016581), with made-up data only. **Not approved by that:** any run on real data, the band check, the rehearsal, the freeze and the start. No order path, no key, no account.

- **The rules are not here.** `order_flow_live/` hands public market data to the rule code in `research/flow_paper_*`, which the daily check uses too, and writes down what comes out and when.
- **Off by default.** The service `order-flow-live` is not part of the normal stack (Compose profile `order-flow`). It connects to nothing until `TRADING_PLATFORM_ORDER_FLOW_LIVE=enabled` **and** its folder holds `start.json`, the owner's recorded start: `mode` (`REHEARSAL` or `RECORD`), `from`, `until` (not included), `approval`, `rules_sha256`, `of3` (whether OF3 and its twin start). A start for other rules than the program holds is refused, and one that touches a day the text never uses (14 to 23 December 2026, 4 to 10 January 2027), also with its two lead-in days. The first day is the first UTC midnight after the owner's yes; the program does not check when the yes was given. For 13 January 2027 the yes must come on 12 January UTC (from 05:30 Colombo on the 12th to 05:30 on the 13th). Until then it only writes what it waits for. **The program is to run on the UTC day before the first day:** the exchange's order rules can only be asked for at the time. Without those of that day the record still begins, but no signal is formed until the first ones are known, and the daily check lists that time as `order_rules_not_known`.
- **What it asks:** BTCUSDT and ETHUSDT trades and book changes over its own public connection, and the public time, order rules, book picture, candles and funding. The recorder is unchanged and not used.
- **Lost messages:** the numbers of trades and book changes show every gap. After a break it connects again with growing waits (1 to 60 seconds) and changes the connection every 22 hours with an overlap. Minutes with lost trades are filled from public 1-minute candles, after a start and while running; the book cannot be filled. A signal that uses a filled minute anywhere stays "provisional" for good.
- **After a restart** it goes on where it stood. A signal found late in this way is kept as "not alerted". A trade that was open meanwhile has no live result; the daily check settles it.
- **Time:** the exchange's time is asked every ten minutes. If it is not known, or the computer's clock jumped, a signal is never called timely. If the computer slept and its clocks stood still, that shows only afterwards: a line `clock_wrong` then takes the time from every signal that rested on the last answer ("time not known").
- **"Published"** is the moment the signal stands in the program's own log. The desk asks every 5 seconds, so a card can appear up to about 5 seconds later.
- **Rehearsal:** counts only. No side, price, stop or result, in the log and on the desk alike.
- **The owner's stop:** `stop.json` (`at_ms`) is read while the program runs. No signal and no entry from that moment; open trades run on. A stop file that does not read stops every decision until it does.
- **Levels and event risk** of a signal (`page`) are only shown; no rule reads them. After the alert the program asks for the public candles of yesterday, last week and the 48 hours before the signal's quarter of an hour, works the levels out by the practice signals' rules and writes them into its log. If the candles do not come within about eight hours, the levels stay "not known".
- **Files** in `research-data/order-flow-paper-v1` (`TRADING_PLATFORM_ORDER_FLOW_HOST_DIR`): `live/YYYY-MM-DD.jsonl` (only added to; `run` on each line names the run and its first day, and nothing of another run is shown), `live/health.json`, `live/state-<COIN>.json`, `exchange/YYYY-MM-DD.json` (that day's order rules, funding and candles, written once after the day; see the next point), `exchange/lead-in-<from>.json` (900 4h candles a coin and BTC's 40 daily closes, for the check's first day; if one of these is missing no file is written, and the health file and the daily check line name it) and `check/` (the daily check's). In the nightly record files backup: `--order-flow-paper-v1`. The API looks for the folder under the Futures research root; if one of the two settings is moved, the other must move too, or the list stays empty.
- **The day's public figures must be whole** (readings note 1, issuecomment-8232084375, approval 8243116933). A payment without its mark price, a missing regular payment time (00:00, 08:00, 16:00 UTC, and those of a shorter interval if the exchange's list names one) or a missing daily close: no file, asked again. `funding_interval_hours` is null for a coin that is not in the exchange's list; `funding_interval_asked_at` says when the list was asked. The first list asked for a day is kept in the live log and counts for that day for good; if it was first asked more than a day after the day's end, only the three times of the note are asked for. Only a 4h candle can be marked as missing (`{"start", "missing": true}`), one day after the day's end at the earliest and only if the exchange answered without it. If it comes later, it stands once under `late_candles_4h` in a later day's file, with the time it was received (`known_at`); a saved file never changes.
- **`candle_taken`** in the live log: each public 4h candle the live program took in place of its own, and when (null if the exchange's time was not known). A candle the exchange does not give is named once (`candle_not_given`); it holds up neither the other coin nor the payments.
- **API.** `GET /api/research/order-flow-paper` (local research mode): the feed's health, one row a signal with both stops at 2, 30, 60 and 120 seconds, live figures under `about` and the daily check's under `final`, the exchange's candles a signal used and whether the live program had them (`replacement_candles`, null until checked), the lost stretches that wait for a repair, the days whose payment interval is not certain, counts for each group, the monthly table. Win and loss exist only when both stops are final. While a paper trade in the coin waits for the owner's note, `about` is null on each open trade of a signal, with the same `running_after_note_on` and `running_hidden` as VT-EMA; trades that have ended keep theirs. `POST /api/research/order-flow-paper/seen` with `signal_id` saves once when "Seen" was tapped, in `order-flow-seen.jsonl` beside the owner's notes; it changes no record.
- **Daily check:** one line once `start.json` is there, no line before: `--order-flow-data`.

## Order-flow Track A, part 1: the aggregate-trades reducer (`futures-orderflow-a-v1`)

The rules come from `owner-answer:orderflow-a-prereg`, with the build answers in `owner-answer:orderflow-a-build-rows` and the storage plan in direction comment 7699224077 on #516. This is research data only. Part 1 reduces data; it gives no verdict.

**What it does, per coin and UTC day.** The coins are BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT and DOGEUSDT. The window is 2020-12-31 to 2023-12-31.
1. It checks free space on the data drive. If it is below **20 GB**, the day is refused and the free bytes and the floor are printed. The floor is shared with the OF5 raw archive on the same drive.
2. It downloads `<SYMBOL>-aggTrades-<day>.zip` and its `.CHECKSUM` from the public archive into `tmp/`, and checks the sha256.
3. It reduces the CSV straight from the zip. Line 1 is skipped only when it starts with `agg_trade_id`.
4. It writes `footprints/<SYMBOL>/<day>.jsonl.gz` and adds a line to `footprints/manifest.jsonl`. The line holds the source URL and sha256, the row, the previous close it came from, the first and last aggregate-trade ids, the counts and the output sha256.
5. It deletes the zip. Only the current day is ever held.

**Output, one line per minute (1440):**
- **GAP minutes** carry a reason. An aggregate-trade id jump marks the minutes it spans.
- **OK minutes** carry:
  - for each price row: buy and sell base, buy and sell exact USDT value, and buy and sell underlying trades;
  - for each side: totals; value in size buckets `<10k`, `10–50k`, `50–250k`, `250k–1M` and `≥1M` USDT (a value exactly on an edge goes in the upper bucket); and the count and value of the sweeps that start in that minute.

**Price rows:**
- BTCUSDT 1 and ETHUSDT 0.1 USDT.
- The other four coins: each UTC day, the largest value of the form 1, 2 or 5 × 10^k that is ≤ 0.02% of the previous day's close. The close comes from validated 1d perpetual klines. No tick size is used.

**Sweeps:**
- A run is a greedy chain of same-side aggregate trades. It ends at the first trade on the other side, at a better price for the aggressor, or more than 1,000 ms after the run's first trade.
- A run is a sweep when it has at least 5 aggregate trades, its last price is at least 0.05% beyond its first, and its value is at least 250,000 USDT (BTC/ETH) or 50,000 USDT (others).
- A sweep counts once, in the minute of its first trade.

**Live data:** the same reducer reads the recorder's raw usdm `aggTrade` messages (`recorder_day`), so a forward confirmation computes identical features. For live data, recorder gaps, restarts included, also mark GAP.

**Never 2024+:** no file dated 2024-01-01 or later is fetched until a graduation record whose sha256 matches the posted one is given.

**Owner steps:**
1. Put `ORDERFLOW_A_DATA_DIR=D:/orderflow-a` in `.env`. The folder, with `tmp/` and `footprints/`, is created on the first run if it does not exist.
2. Fetch validated 1d perpetual klines **from 2020-12-30** for the four coins that use per-day rows, into a separate folder:

   ```powershell
   .venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --timeframe 1d --start 2020-12-30 --symbols SOLUSDT,XRPUSDT,BNBUSDT,DOGEUSDT --data research-data/recorder-ticks
   ```

3. Reduce a few days first, then check the storage per coin-day before starting the full run:

   ```powershell
   .venv\Scripts\python -m trading_platform_api.research orderflow-reduce --start 2020-12-31 --end 2021-01-02 --klines-root research-data/recorder-ticks
   .venv\Scripts\python -m trading_platform_api.research orderflow-storage
   ```

   Post the storage report on #516. The full sandbox run is the same command with `--end 2023-12-31`, which is the default. It stops at the first refusal, and days already reduced (output sha256 matching the manifest) are skipped. A transient network error (no connection or DNS, a timeout, a broken response, or a 5xx) is retried 3 times, after 10 s, 60 s and 300 s, with any partial file removed first. If it still fails, that day is refused with `REFUSED <coin> <day>: NETWORK_UNAVAILABLE …` and nothing is recorded for it. Run the same command again to resume.

**Provenance per day.** Each manifest line records `reducer` (`orderflow-a-reducer-v1`). Since #730 it also records `code_commit`, the checked-out commit. The command refuses to start when the commit cannot be read or a tracked file is modified. Lines written before #730 (the full run at `4019ed5`) have no `code_commit`.

**Consistency gate (before Part 2 screening).** Part 2 must run this gate first and stop if it refuses:

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-gate
```

- **What it checks.** It re-fetches and re-reduces a fixed sample of days with the current code. The sample is the 15th of the window's first, middle and last month (2021-01-15, 2022-06-15 and 2023-12-15) for each of the six coins: 18 coin-days, fixed before looking at any data. Each footprint's sha256 must equal its manifest line.
- **Where it writes.** It works in `tmp/gate/`, removed afterwards. `footprints/` and the manifest are never changed.
- **When it refuses.** It prints `REFUSED: CONSISTENCY_GATE_FAILED` and lists every coin-day with one of these reasons: `NOT_REDUCED`, `SOURCE_ZIP_CHANGED`, `ROW_CHANGED` or `OUTPUT_SHA256_MISMATCH`.
- **Why the file name matters.** The gzip header records the file name, so the gate writes each footprint under the same base name as `footprints/<SYMBOL>/<day>.jsonl.gz`.

### Track A part 2: sandbox screening

Part 2 screens ideas on 2021-01-01 → 2023-12-31 only (`orderflow_screen.py`). Every output is labelled `RESEARCH_SIMULATION_ONLY - sandbox screen, no verdict, never actionable`. There is no order path and no verdict. The sealed stage (part 3) is not built; nothing here reads a 2024+ footprint or a 2024+ row of the cut copies.

**Order of a sandbox run.** Each step fails closed before the next:
1. **The consistency gate** (`orderflow-gate` above) runs first. If it refuses, the run stops and prints the listed coin-days.
2. **Preflight.** It checks:
   - a clean code commit;
   - the idea file;
   - that no graduation record exists;
   - that the trial ledger holds exactly 38 trials outside this study and no row of it;
   - the 12-idea cap.
3. **The identity check** (#711's, on all six coins). The per-coin I1-1h replay must reproduce IF1's own per-symbol trade count and expectancy exactly, for both IF1 windows and both cost levels. The IF1 report must be the recorded one (sha256 `473227ba…e004`). This step reads IF1's full validated 1h files, the only step that reads rows after 2023. It outputs only the counts and expectancies already in IF1's report.
4. **Cut copies.** It cuts copies of the six coins' 1h klines, 1h mark and funding at 2024-01-01 into `<out>/sandbox-inputs/`, then validates them. A 2024+ row is refused. Taker-buy columns are not needed.
5. **Base trades, label and features.** The base trades are IF1's I1-1h trades, replayed per coin (strategy digest `1192c1ec…36dd`), longs and shorts. Costs are IF1's: a 5 bps taker fee, with 3 bps slippage for BTC and ETH and 5 bps for the others. The screens use the 1× lists.
6. **Screens and log.** It writes the screens, the screened-ideas log and its checks, as for #711.

**Definitions** (longs shown; shorts mirror, with the sell side and the rows below L):
- **L** is the signal bar's breakout level as the I1 rule used it: the highest high (long) or lowest low (short) of the 48 bars before the signal bar. The run refuses if a signal bar's close is not beyond L. **ATR14** is the signal bar's Wilder ATR, half the 2×ATR stop distance.
- **`holds_6h`** is true when no 1h low is at or below L in the 6 bars starting with the entry bar.
- **The feature window** is the signal bar's 60 minutes and the 1,440 minutes before it.
- **The features** are computed from exact Decimal sums of the footprint rows:
  - `delta_level`: rows whose whole range lies in L × (1 ± 0.001);
  - `large_share`: from the size buckets (BTC/ETH: the 250k–1M and ≥ 1M buckets; others: 50–250k and up);
  - `absorption`: from the row containing L and every row above it, divided by max((close − L) ÷ ATR14, 0.1);
  - `burst`: the largest one-minute (buy − sell) value, divided by the median one-minute total value;
  - `sweeps`: buy sweeps minus sell sweeps;
  - `trade_size`: value per underlying trade, divided by the same ratio over the 1,440 minutes before.

**Exclusions** (one common event set for every idea):
- **GAP.** An event with any GAP minute in its window is excluded. This includes a day-boundary id jump: the next day's first aggregate-trade id is not the previous day's last + 1. It marks GAP from the last minute with trades before midnight through the first minute with trades after it.
- **Label incomplete.** An event with fewer than 6 bars from its entry bar to the end of 2023 is excluded.
- **Where they are listed.** Excluded events are counted and listed per coin and year in every screen, with no verdict.
- **Missing footprints.** A footprint day the events need that is not reduced, or whose sha256 differs from its manifest line, refuses the run.

**Ideas, the cap and screens:**
- **An idea** is one feature plus one exit, `base` or `level-1atr` (#711's level stop).
- **The cap** is 12 distinct ideas in all. N = 38 + ideas screened; no ledger row is added here. Track A is closed and its six screened ideas are now ledger rows (N = 44), so a new sandbox screen on the shipped ledger is refused.
- **The first idea file**, the six features at `base`, is the default: `docs/research/data/orderflow-a-ideas-1.json`. Each later idea file is posted on #516 for approval first.
- **Tiers** are terciles per coin, with the cut values fixed on the sandbox trades at that idea's exit.
- **Each screen** shows, per tier and in all, the trades, hold rate, net per trade at 1× and win rate. It gives them overall, per year, per coin group (BTC+ETH; the other four), per year × group and per coin.
- **Re-screening.** A logged idea may be screened again only as #711 allows: at the same commit, or with an identical screen at a new commit.

**Owner steps:**
1. Reduce the full sandbox window (Part 1 above), then run `orderflow-gate`. Post the result on #516.
2. Run the first screen. `--data` is IF1's data folder, holding `um-futures/` 1h klines, 1h mark and funding for the six coins:

   ```powershell
   .venv\Scripts\python -m trading_platform_api.research orderflow-screen --stage sandbox `
     --data research-data/futures --margin-tiers research-data/futures/if1-margin-tiers.json `
     --if1-report research-output/intraday-futures/intraday-futures-v1.json `
     --out research-output/orderflow-a
   ```

   The sandbox run re-runs the gate itself first. The outputs in `research-output/orderflow-a/` are:
   - `screens/<name>-<sha256 prefix>.json`, which are never overwritten;
   - `screened-ideas.jsonl`, the hash-chained log;
   - `base-trades-2021-2023.json`, which holds the base trades, the gate result, the identity rows and the inputs fingerprint;
   - `events-2021-2023.json`, which holds every event's level, ATR, label and features, and the excluded events;
   - `sandbox-inputs/`.
3. Post the printed counts and the screen files' sha256 on #516. Do not run `graduate` until the reserve slots are settled.

**Graduate: once.**
- **Score.** The score is the idea with the largest pooled strong-minus-weak hold-rate difference. It must meet two conditions:
  - the difference has the same sign (> 0) in all six year × coin-group cells;
  - the strong tier's pooled net per trade at 1× is above zero.
- **Strong end.** The strong end is T1 or T3, whichever has the higher pooled hold rate on the sandbox. It is then frozen.
- **Filters.** At most two filters are chosen, the two largest improvements. Each must come from another feature at the same exit. Dropping its worst tier (lowest net per trade) must raise pooled net per trade on all trades at that exit in each of 2021, 2022 and 2023.
- **Nothing graduates** when no idea qualifies.

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-screen --stage graduate --out research-output/orderflow-a
```

It writes `graduation-record.json` exclusively and prints its sha256. The record holds the frozen cuts per coin, the strong end, the filters and N. Post the sha256 on #516. Part 1 fetches no 2024+ file without a graduating record matching that sha256 (`check_sealed`). If nothing graduates, the sealed set stays unspent.

**Absorption diagnostic: read-only, descriptive, not an idea.** Specified in `claude-note:orderflow-a-sealed-tests` (section 3) and approved in `owner-answer:orderflow-a-screen-review`.
- **Reads, each verified first:**
  - `events-2021-2023.json`, `base-trades-2021-2023.json` and `graduation-record.json`, each checked against the sha256 posted on #516;
  - the run's cut 2021–2023 1h klines in `sandbox-inputs/`, for the signal-bar close. Each event's level and ATR14 must match.
- **Never reads or writes:** no footprints, no download, no `screened-ideas.jsonl` entry and no ledger row. N stays 44, and any 2024+ row refuses the run.
- **Writes:** `diagnostics/absorption-diagnostic-<sha16>.json` and `.md`, and never overwrites them. The JSON contains:
  - absorption split into distance beyond the level (`progress`) and the share of buy value at L and beyond (`share`);
  - each part alone by tercile;
  - the nine share-within-progress cells, pooled and by year;
  - the overlap with the record's frozen tiers;
  - the 0.1 floor counts;
  - a power check of the frozen book (strong tier after both filters) on the 2021–2023 sandbox trades. Its daily one-book series is an approximation: each trade's net is realised on its exit day on one sixth of equity, with no mark-to-market and no liquidation check.

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-screen --stage diagnose-absorption --out research-output/orderflow-a
```

## Sweep and reclaim, step 1: 1m klines and event counts (`futures-sweep-reclaim-v1`)

This is step 1 of the [approved pre-registration](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7764391935) (`owner-answer:sweep-reclaim-prereg`: ideas A, B and C; N = 47). It produces **counts only: no returns and no outcomes.** Nothing else is built until the counts are posted on #516. The 2024-01-01 → 2026-12-04 holdout is never fetched or read.

**Fetch** (owner PC, public archive, no key): BTCUSDT and ETHUSDT USD-M 1m klines, monthly files from 2020-12 (warm-up) to 2023-12.

```powershell
.venv\Scripts\python -m trading_platform_api.research sweep-fetch --data research-data/futures/sweep-1m
```

- Each zip's sha256 must match its `.CHECKSUM`. It is kept with a `manifest.jsonl` line (URL, sha256, rows, first and last open).
- A month fails closed on any of these: a missing minute (GAP), a duplicate, a row outside the month, a close time other than open + 59,999 ms, or a high/low that does not bound open and close. A refused month leaves no file.
- No month from 2024-01 on is fetched, and a 2024+ row is refused.

**Count** (reads the fetched months and the Track A footprints, both sha256-checked):

```powershell
.venv\Scripts\python -m trading_platform_api.research sweep-count --data research-data/futures/sweep-1m
```

It writes `research-output/sweep-reclaim/counts-<sha>.json` and `.md`: events per year (2021–2023) and coin for A and B, and fills for C.

**Rules as coded (long side; shorts mirror):**
- **L** is the lowest 1m low of the 48 completed hours before the run's hour.
- **Run-through:** a minute's low is ≤ L × 0.9995.
- **Reclaim:** the first close above L from the run-through minute through the 29 minutes after it. Entry is at the next minute's open.
- **Limits:** one event per coin, direction and clock hour. With no reclaim, the scan resumes after the 30-minute window.
- **B:** a `sell` sweep (a `buy` sweep for a high run) in a footprint minute from the run-through to the reclaim. A GAP minute there makes the event "unknown", which is counted apart.
- **C:** a fill in the 30 minutes after the reclaim needs volume in a footprint row wholly beyond L. A GAP minute before a fill makes it "unknown".
- **Position exclusion:** "no event while a position is open" needs exits, which are outcomes. So each count is given twice: without exclusion, and as a lower bound (`min`) in which every position is held for the full 12-hour time exit.
- **Count check:** the pre-registered threshold (≥ 100 events a year) is printed but not applied.

### Step 2: the development run (2021-01-01 → 2023-12-31)

Step 1 passed (`claude-note:step1-count-checks`, with GO for A, B and C). This run follows the pre-registration's trade, cost and gate rules and that note's reporting list. It runs once and writes one report. No 2024+ row is requested or opened, there is no holdout test or freeze record, and the trial ledger is unchanged.

```powershell
.venv\Scripts\python -m trading_platform_api.research sweep-develop --data research-data/futures/sweep-1m --inputs research-output/orderflow-a/sandbox-inputs --margin-tiers research-data/futures/if1-margin-tiers.json --counts research-output/sweep-reclaim/counts-2223fd10a260f1a0.json
```

**Inputs:**
- the step-1 1m klines;
- the Track A footprints (`$ORDERFLOW_A_DATA_DIR`), for B's sweep and C's fill;
- the Track A cut copies of the 1h mark and 8h funding files, which hold no 2024 row (a file with one is refused);
- IF1's margin tiers;
- the step-1 counts file, which must match its posted sha256.

It writes `research-output/sweep-reclaim/development-<sha>.json` and `.md`, plus `development-run.json`, so a second run is refused.

**The report:**
- For A, B and C, every trade: entry, stop, target, R %, exit and type, gross, costs, funding and net at 1× and 1.5×.
- The book: daily equity at both cost levels, and the gate with its deciding condition.
- Tables by year, then by coin and by side.
- Sweep-specific counts:
  - for B: the events in A but not in B, and the gap exclusions;
  - for C: fills, unfilled events and stops in the fill minute;
  - bars touching both stop and target.

**Rules as coded:**
- **Stop and target:**
  - ATR14 is Wilder's on 1h bars made from the 1m klines, as of the last hour completed at entry.
  - Levels come from the raw entry price, so costs do not move them.
  - A bar opening beyond the target exits at the target.
- **C's resting order:**
  - C's notional is set when the order is placed.
  - An event is skipped while a C order rests.
  - C's 12-hour exit counts from the fill minute.
- **Book:** the open-position value at each day end includes the exit costs.

## Level-1 order-flow imbalance: `futures-ofi-l1-v1` (H1-L1)

Implements the [approved pre-registration](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7768230947) (`owner-answer:h1-l1-prereg`). Its text is committed as `docs/research/data/ofi-l1-v1-prereg.md`, and the freeze record holds that file's sha256. Research only: there is **no PASS and nothing is actionable**. No aggregate trades are read.

**1. Development download** (owner PC, public archive, no key). One raw bookTicker day at a time is downloaded, checksum-verified, reduced to a per-minute feature file and deleted. The 1m kline days (volume and taker-buy volume) are kept because they are small.

```powershell
.venv\Scripts\python -m trading_platform_api.research ofi-l1-reduce --data research-data/futures/ofi-l1
```

- **Defaults:** BTCUSDT and ETHUSDT, 2023-05-16 → 2023-12-31. It is resumable, and **no 2024 day is ever downloaded here.**
- **Header:** a file must start with its header line, and the manifest records `timestamp_field` (`transaction_time`, else `event_time`).
- **Archive problems:** a day whose checksum fails, or that is not in the archive, is recorded and later dropped. A network failure stops the run; run it again.

**2. Develop** (calibration features only, then one development run):

```powershell
.venv\Scripts\python -m trading_platform_api.research ofi-l1 --stage develop --data research-data/futures/ofi-l1
```

It writes `research-output/ofi-l1/develop-<sha>.json` and `.md`:
- calibration means, standard deviations (population) and nOFI 10th/90th percentiles (nearest rank);
- the section 5 fit with per-coin intercepts, the R and R+TFI baselines and the explained shares;
- b2's one-sided lower bound from the day-block stationary bootstrap (seed 20261216, mean block 3 days, 98,000 resamples, index int(5 % / 49 × 98,000) = 100, 0-based);
- results by coin and month, the section 6 events and the dropped grid points by reason;
- the development gate (b2 > 0, else `NOT_CONFIRMED`).

**3. Freeze**, after the development report is posted:

```powershell
.venv\Scripts\python -m trading_platform_api.research ofi-l1 --stage freeze --report research-output/ofi-l1/develop-<sha>.json
```

It writes `freeze-record.json` (code commit, calibration statistics and thresholds, the pre-registration text's sha256, the development report's sha256 and gate) once, and prints its sha256 to post on #516.

**4. Sealed** (once):

```powershell
.venv\Scripts\python -m trading_platform_api.research ofi-l1 --stage sealed --freeze-record research-output/ofi-l1/freeze-record.json --freeze-sha256 <posted sha256>
```

- **It refuses** without the record, on a sha256 mismatch, on a changed commit or pre-registration text, when the development gate was missed, and on any run after its result is written (`sealed-claim.json`).
- **Interrupted download:** a run stopped before any result (for example a network failure) resumes under the same freeze record.
- **Only then** does it download 2024-01-01 → 2024-03-30 and give the section 8 outcome.

**Rules as coded:**
- **Minutes:** minute *t* covers (t − 60 s, t].
- **Gap check:** a grid point drops when any stretch of more than 60 s inside its feature or outcome window has no row, or when a minute is missing, has a state not known from its start, or is touched by another day's out-of-day rows.
- **TFI** is the ratio of sums over the klines opening at t − 300 s … t − 60 s.
- **Windows:** grid points belong to the UTC date of *t*. No outcome reaches past the window's end, so development never reads 2024.
- **Valid sealed day:** a sealed day counts as valid when both its bookTicker and kline files were verified.

## Full order flow, step 0: data validation (`futures-orderflow-full-v1`)

Implements section 11 of the [approved pre-registration](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7828959113), committed as `docs/research/data/orderflow-full-v1-prereg.md`, and its [build list](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7830246637). It checks two free sources: A, Binance's public archive, and B, CryptoHFTData. **Data checks only: no return, score, signal or outcome.** The run refuses if a threshold or the approved text has changed.

**1. Set-up** (once). In the local `.env`, set the data folder to a full path on a drive with space. There is no default, and raw files, results and reports go only there. The vendor key is optional; without it the vendor allows 60 requests a minute.

```
TRADING_PLATFORM_ORDERFLOW_DATA_DIR=D:\orderflow
TRADING_PLATFORM_CRYPTOHFTDATA_API_KEY=
```

```powershell
.venv\Scripts\python -m pip install "pyarrow>=18,<27"
```

**2. Licence, then coverage.** Read <https://www.cryptohftdata.com/terms> first and state in one line what it allows. If it does not allow personal research, stop.

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage coverage --licence-read "<one line>"
```

**3. Measure first:** two days a coin, then the report's projection.

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage run --source A --max-days 2
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage run --source B --max-days 2
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage report
```

**4. The full pass,** one window per worker (`--worker 1` to `5`, two coins each), then the recorder check and the report:

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage run --source A --worker 1
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage run --source B --worker 1
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage run --source D
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage run --source R
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage report
```

- **Resumable:** a finished day is never downloaded again. A network failure stops the worker; run the same command again. Do not run two workers on the same coin and source.
- **Storage:** one raw file at a time, deleted once read. A day is not started with less than 20 GB free.
- **Recorder check (D):** reads `RECORDER_RAW_ARCHIVE_DIR` and the pulled summaries, and never writes to them. It needs 3 days from 2026-12-10 that pass the recorder's own check for BTC, ETH, SOL and BNB.
- **Labels:** PASS, LIMITED or FAIL per source and coin. `STOP` means a check could not be run or the approved text gives no outcome for the result: post the report for review and change nothing. `INCOMPLETE` means days are still to do.
- **Report:** `report/step0-<sha>.json` and `.md` in the data folder. Post only the `.md`: it holds aggregate figures. Raw and per-day files stay local.

**Clarification 1 (2026-12-18)**, [approved](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7831800237) and appended to the committed text; its numbers are pinned constants like the others.

- **Source A, excluded by rule:** 2025-04-19 to 2025-05-19 (31 days), all coins. The days are still read, so the report can show what the fault looks like, but they are in no window's day count and are listed as invalid.
- **Implied price (step 0 a):** on every other source A day, at least 99.5% of `bookDepth` snapshots must have `notional ÷ depth` inside each band, with the minute's low and high allowed for; otherwise the day is invalid (`IMPLIED_PRICE`). The bands checked are ±1% to ±5%; where a 0.2% band is present its pass share is reported for information and changes no label.
- **Check c), restated:** a band at a `bookDepth` timestamp is compared only when source B's latest snapshot reached that band; otherwise it is skipped and counted. A day counts only if at least 50% of its ±1% timestamps are comparable. Only a comparable day can make a day invalid for source A.
- **NOT_COMPARABLE:** a coin with fewer than 20% of its sampled days comparable. Check c) can then neither fail nor corroborate source A, and A is at best `LIMITED` ("band depth not cross-checked against a second source") unless the recorder check below runs.
- **Source B's own label for c):** `LIMITED` ("near-price only; far book not cross-checked") when no band is comparable on any sampled day (owner answer on PR #761's reading 3). Check c) never fails source B.
- **Recorder as second source (R):** for BTC, ETH, SOL and BNB, `bookDepth`'s ±1% bands against our recorder's book on recorder days that pass their own check, read in date order until 3 count. It uses the same thresholds as check c) and is used only where source B is NOT_COMPARABLE: more than 20% of counted days disagreeing fails source A for that coin; otherwise A is corroborated. It reads `RECORDER_RAW_ARCHIVE_DIR` and never writes to it. **The recorder's days are in December 2026: a pass says nothing about the 2024–2026 files,** and the report says so beside the label.
- **Near-price liquidity (B2):** a second is valid only when source B's latest snapshot reached 0.05% on both sides; step 0 reports the share.
- **Results from before this clarification** lack the new fields and give `STOP`: delete the `results` folder (or use a new data folder) and run the pass again.

**Clarification 2 (2026-12-18)**, [approved](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7836525574) and appended to the committed text; the sample rule is a pinned constant and the tool refuses to run if it is changed.

- **Source B, check a), on a dated sample:** every 5th UTC day counted from 2025-07-01, every coin (XAUUSDT: the same dates in its later windows). That is 104 days a coin: 19 in calibration, 36 in development, 49 in the sealed window. The 1st and 15th of each month are read as well, for checks b) and c) only. `--source B` now reads these 132 days a coin instead of 518.
- **Labels from the sample:** the approved thresholds are applied to the sample days of each window. A `FAIL` is final. `PASS` and `LIMITED` are shown as `provisional (sample)`, with the sample size per window; step 1 applies the same check to every calibration and development day and writes the final label before any outcome and before the freeze.
- **Source A is unchanged:** every day, the same constants. Its running pass need not restart. The report states the code commit of each source's results.
- **Resume:** a finished source B day is never read again. One that is a sample day (or a 1st / 15th) counts; any other finished day is kept on disk, reported as a count ("other days done") and used for nothing.

**Restarting only the source B workers** (source A keeps running; do not touch its windows):

1. In each source B window press `Ctrl+C` once and wait for the prompt. A day in progress is dropped and read again; finished days stay.
2. Update the checkout to the merged commit (`git pull`). The running source A workers keep the code they started with.
3. Start the five source B workers again, one per window:

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage run --source B --worker 1 --pairs balanced
```

**Clarification 3 (2026-12-22)**, [approved](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7952853426) with source B option 1 and appended to the committed text (hash re-pinned; the earlier bytes are unchanged). It was written after step 0's validation data was seen and changes no missed threshold. Its rules are pinned constants in `orderflow0_rules.py`:

- A backward file makes that day invalid for that coin and source; it is no longer a coin-level STOP.
- Check b): the minute-level check of aggTrades against klines is withdrawn (its counts are still shown). Day totals of volume and taker-buy volume, each within 0.1%, replace it. Step 0's stored results hold no day totals, so the check first applies in step 1, on every day of source A's windows before any outcome: step 1's day validation calls `orderflow0_jobs.step1_day_check`.
- Check d): source B's book against our recorder's at the same exchange update id (thresholds unchanged). The report judges only such comparisons: `--source D` day results from this code, or else diagnostic check 4's stored result. Day results matched by the second are shown and not judged. A size threshold missed gives LIMITED; a coin with no such day is not checked; with no coin checked, d) has not run.
- Check c): the ±1% results stand; a far band missed with source B the higher one is information only.
- Source B is dropped from this study: its nine cells are not run in steps 1 to 4 (`rules.sources_for_step`). It stays the reference of step 0's checks c) and d), and its open labels no longer hold the report back.

Re-run only the report on the results already stored (no download, no data read again):

```
.venv\Scripts\python -m trading_platform_api.research orderflow-step0 --stage report
```

The report's section "Final labels after Clarification 3" gives source A's label per coin and the usable-coin count.

Repeat for workers 2 to 5. Then run `--source D`, `--source R` and `--stage report` as before, once source A and source B have finished.

**Which coins a worker reads (`--pairs`)** changes the workload only: results are stored per source, coin and day, and no rule, day list or label reads the assignment.

- **Step 0's default is unchanged** (`step0`): 1 BTC+ETH, 2 SOL+BNB, 3 XRP+DOGE, 4 ADA+LINK, 5 AVAX+XAU. The running source A workers stay on it.
- **`--pairs balanced`**, the default from step 1 onward: 1 BTC+AVAX, 2 ETH+XAU, 3 SOL+DOGE, 4 BNB+ADA, 5 XRP+LINK, so no worker holds both BTC and ETH. The restarted source B workers can use it, as above: source B and source A never share files, so the two sources may run on different pairs.
- **Custom:** five `+`-joined groups separated by commas, naming every coin exactly once.
- **One rule:** never run two workers on the same source and coin at once. Use the same `--pairs` value for all five workers of a source.

## Short-term Futures signal quality: `futures-short-term-quality-v1` (#711, simulation only)

The study was pre-registered in `claude-question:short-term-prereg` on #516 and approved in `owner-answer:short-term-prereg`. The working rule is `owner-answer:exploration-sandbox`, and the build details are in `owner-answer:711-ambiguities` on #711. It is research only: no verdict here is actionable, and a pass would still need forward confirmation in the signal lab. It is built in two parts. Part 1 (this section) covers the base replay, the features, the sandbox screens and the graduation record. Part 2 covers the sealed test.

**Base trades.** These are IF1's I1-1h breakout trades, unchanged, replayed on BTCUSDT and ETHUSDT separately with IF1's own replay code.
- The runner refuses to run unless IF1's protocol digest is `1192c1ec…36dd`, the digest at IF1's run commit `e879cfa`.
- It runs at IF1's 40-digit Decimal precision.
- There is one list per cost level: 0.16 % round trip, and 0.24 % at 1.5×. IF1 replays each level as its own book, and the slippage moves the stop, so the two lists differ (BTCUSDT: 713 against 715 in IF1's development run).
- The sandbox screens use the 1× list.

**Data: its own folder, so IF1's inputs are never rewritten.** The features need the taker-buy columns that perpetual klines carry since #698. Re-fetch BTCUSDT and ETHUSDT 1h klines, 1h mark and funding from IF1's 2020-06-01 warm-up start. `--no-premium` skips the premium index, which the study does not read. The study reuses IF1's margin file.

```powershell
.venv\Scripts\python -m trading_platform_api.research fetch --market um-futures --perp-only --no-premium `
  --symbols BTCUSDT,ETHUSDT --timeframe 1h --start 2020-06-01 --include-mark `
  --data research-data/futures/short-term
```

**Sandbox: 2021-01-01 → 2023-12-31 only.**
- **Cut copies.** Each run first writes copies of the six input files into `<out>/sandbox-inputs/`, cut at 2024-01-01.
  - Only each row's timestamp is read to find the cut, and the source files are never modified.
  - Each copy keeps its provenance fields, gets its own `content_sha256`, and the record keeps the source file's sha256.
  - The screens then validate and read only those copies. An input holding a 2024+ row is refused.
- **Trades in the window.** No entry is filled at or after 2024-01-01. A position still open closes at the last close before 2024.
- **Ideas.** An idea is one feature variant plus one exit (`base`, `24h`, `48h`, `trail-3atr`, `be-2atr` or `level-1atr`). The 24h and 48h exits keep the 2×ATR14 stop and exit at the open 24h or 48h after entry, skipping overlapping base entries.
  - **Managed stops** (`owner-answer:711-exit-ideas`, definitions in `claude-question:711-exit-ideas`). Both keep the base list's entries, the initial stop S0 = E − 2A, the base signal exit, liquidation before stops and exits at the open when a bar opens through the stop. E is the entry fill and A the ATR14 at the signal bar. Shorts mirror.
    - `trail-3atr`: for each bar the stop is max(S0, H − 3A), where H is the highest high from the entry bar through the previous bar (H = E on the entry bar).
    - `be-2atr`: once a bar's high reaches E + 2A (the entry bar counts), the stop is B = E × 1.0016 from the next bar's open. In the trigger bar only S0 applies.
    - `level-1atr` (`owner-answer:711-levelstop`): the stop is max(S0, L − 1A) from the entry bar on, where L is the signal bar's breakout level (IF1's: the highest high of the 48 bars before the signal bar). It only ever tightens the 2×ATR stop. If the fill is already at or below L − 1A, only S0 applies.
    - When one bar touches both the stop and a favourable level, the stop is taken (the worse outcome). Costs and fills are IF1's: 5 bps taker fee and 3 bps slippage per side.
  - **The seven feature variants:** `taker_1`, `taker_4`, `taker_24`, `funding`, `vol_regime`, `htf_trend` and `session`. Each uses only bars closed at or before the signal bar's close.
  - **The idea file** is written by the owner's session and posted on #711 before the first screen:

    ```json
    {"study": "futures-short-term-quality-v1",
     "ideas": [{"name": "taker-1h-base", "feature": "taker_1", "exit": "base",
                "description": "Taker-buy share of the signal bar, signed by side, at the base exit"}]}
    ```

- **The screened-ideas log.** The runner keeps an append-only, hash-chained log in `<out>/screened-ideas.jsonl` across all runs.
  - It refuses before reading any data once 12 distinct ideas (feature + exit) would be passed.
  - A changed variant is a new idea and needs a new name.
  - A logged idea may be screened again at the same code commit. At a **new** commit it is accepted only if its new screen is identical to its latest logged screen in everything but the `code_commit` field (same inputs, same trade lists, same results). It is then not a new idea, and its log row carries `rescreen_of` with the earlier commit and screen. Any difference refuses the whole run before anything is written: a changed variant is a new idea.
  - `graduate` refuses unless every idea's latest screen and the base trades come from one commit.

```powershell
.venv\Scripts\python -m trading_platform_api.research short-term `
  --protocol futures-short-term-quality-v1 --stage sandbox `
  --data research-data/futures/short-term --margin-tiers research-data/futures/if1-margin-tiers.json `
  --ideas research-output/short-term-ideas.json --out research-output/short-term
```

Each screen writes `<out>/screens/<name>-<sha256 prefix>.json`, which is never overwritten: a re-screen writes a new file. Each log row records the run's inputs fingerprint (every source and cut-copy sha256, plus the margin file). `graduate` refuses unless the screens and the base trades share one commit and one fingerprint. It lists trades, net return per trade at 1× and win rate by tier, overall, per year, per coin and per year×coin. There are no verdicts. The base trade lists and their digests are in `<out>/base-trades-2021-2023.json`.

**Operator steps after the exit-types changes (#711, `owner-answer:711-exit-ideas`, `owner-answer:711-levelstop`): one sandbox run. Do not run `graduate`.**
1. Pull `dev` at the commit that adds the exits, with a clean tree.
2. Re-screen the 7 logged ideas with the same idea file and the same data and margin file (the sandbox command above, `--ideas research-output/short-term-ideas.json`). Each must reproduce its logged screen; the log then shows 7 re-screen rows with both commits and still 7 distinct ideas. A refusal means something changed: stop and post the message on #711.
3. At the same commit, screen the 3 new ideas once, from a second idea file (for example `research-output/short-term-ideas-exits.json`; the entries are those in `claude-question:711-exit-ideas` and `claude-question:711-levelstop`):

   ```json
   {"study": "futures-short-term-quality-v1", "ideas": [
     {"name": "taker-4-trail-3atr", "feature": "taker_4", "exit": "trail-3atr", "description": "Taker-buy share over 4 bars, with a stop trailing 3 ATR below the highest high since entry"},
     {"name": "taker-4-be-2atr", "feature": "taker_4", "exit": "be-2atr", "description": "Taker-buy share over 4 bars, with the stop moved to break-even after costs once price has gained 2 ATR"},
     {"name": "taker-4-levelstop", "feature": "taker_4", "exit": "level-1atr", "description": "Taker-buy share over 4 bars, with the stop tightened to 1 ATR beyond the 48-bar breakout level"}
   ]}
   ```

4. The run reports 10 of 12 distinct ideas. Post the printed digests and the new screen files' sha256 on #711. `graduate` waits until the reserve slots are settled.

**Graduate: once.** The selection rule is fixed in `owner-answer:711-ambiguities` 3–6.
- **Score.** The score is the idea whose strong-minus-weak net return per trade is above zero in all six year×coin cells, with the largest pooled difference. The strong end is the better end, chosen on 2021–2023:
  - continuous features: T1 or T3, with tercile cuts pooled across both coins;
  - `htf_trend`: always with (fixed in advance; answer 4);
  - `session`: ranked by net return per trade.
- **Filters.** At most two filters are chosen. Each must be an idea screened at the score's exit, from a different feature family; the three taker variants are one family. Dropping its worst tier must raise net return per trade in each of 2021, 2022 and 2023, coins pooled, on all base trades at that exit. At most one filter is taken per feature family: the best of each family, then the two largest improvements of those.
- **Nothing graduates** when no idea qualifies.

```powershell
.venv\Scripts\python -m trading_platform_api.research short-term `
  --protocol futures-short-term-quality-v1 --stage graduate --out research-output/short-term
```

It writes `<out>/graduation-record.json` exclusively and prints its sha256. **Post that sha256 on #516 before any 2024+ row is read.** The sealed stage (part 2) refuses without a matching record. Both stages record the clean code commit and refuse a modified tree.

**Sealed test (part 2): once, 2024-01-01 → 2026-12-04** (`owner-answer:711-sealed`).

```powershell
.venv\Scripts\python -m trading_platform_api.research short-term `
  --protocol futures-short-term-quality-v1 --stage sealed `
  --data research-data/futures/short-term --margin-tiers research-data/futures/if1-margin-tiers.json `
  --graduation-record research-output/short-term/graduation-record.json `
  --graduation-sha256 <the sha256 posted on #516> `
  --if1-report research-output/intraday-futures/intraday-futures-v1.json `
  --out research-output/short-term
```

- **Preflight, before the claim.** Nothing is claimed if any of these fails:
  - a clean commit;
  - the record matching the posted sha256, with `graduates: true`;
  - the trial N = ledger rows outside this study + the record's screened ideas (any rows of this study already in the ledger must equal that count);
  - the full files through 2026-12-05, with taker columns, settlements and margin coverage;
  - the identity check (below);
  - the base book check: the unfiltered base trades at the score's exit, run in the sealed book at both cost levels, must reproduce every replayed trade with no mark gap. No feature, score or filter is used, and the two runs are reused after the claim.
- **The claim.** `.futures-short-term-quality-v1-sealed.claim.json` in the data folder; a second run is refused. If anything fails after the claim, the report is still written, with verdict UNAVAILABLE, the reason, the inputs and `actionable: false`, and the command exits non-zero.
- **The tested strategy.** It trades the base trades at the score's exit whose score is in the frozen strong tier and that are in no filter's dropped tier.
  - It runs in one book: 50 % of equity per coin, 1× isolated, 1,000 USDT, funding as settled, liquidation on the 1h mark.
  - Every simulated trade must reproduce its replayed net return.
  - It runs at 1× and at 1.5× from each level's own list.
  - The first scored signal closes at 2024-01-01 01:00.
- **Hurdles.**
  - At least 100 strong-tier trades and 500 days.
  - Mean daily net return and expectancy above zero at 1× and at 1.5×.
  - Annualised Sharpe of at least 0.5.
  - Maximum drawdown of at most 25 %, and no liquidation.
  - Edge: a stationary block bootstrap on daily net returns (mean block 10, seed 20261213) with a lower bound above zero at quantile 0.05/N.
- **Selectivity tests.** All three run on every sealed base trade at the score's exit, at 1×:
  - **Tier test:** per-trade net return, quantile 0.05/N, mean block 2, at least 30 trades per tier.
  - **Random-filter control:** 1,000 equal-weight random drops of the same count; the filter must beat at least 95 % of them.
  - **Paired edge test:** daily filtered minus base, in the same book, quantile 0.05/N.
- **Verdict, in this order.**
  1. UNAVAILABLE: a held bar or settlement without a mark.
  2. UNDERPOWERED: a sample minimum missed.
  3. FAIL, on any of:
     - net at or below zero at 1× or 1.5×;
     - a drawdown or liquidation breach;
     - Sharpe below 0.5;
     - the random-filter control or the paired test failing;
     - a tier-test point estimate at or below zero.
  4. UNDERPOWERED: the edge test missed, the tier test INCONCLUSIVE, or its lower bound at or below zero.
  5. Otherwise PASS_TO_FORWARD. It is never actionable; forward confirmation in the signal lab comes first.
- **The report.** `futures-short-term-quality-v1-sealed.json` holds:
  - the side-by-side base and filtered figures;
  - descriptive results by volatility regime (the sandbox cuts), year, coin and side;
  - whether the aggTrades condition is met.

**Identity check (part 2's preflight).** Before the sealed claim, the per-coin replay must reproduce IF1's own per-symbol I1-1h trade count and expectancy exactly: every coin, both of IF1's windows and both cost levels. IF1 skipped no I1-1h entry for margin (`claude-note:711-if1-identity-figures`). The IF1 report must be the recorded one (sha256 `473227ba…e004`). A mismatch refuses, with no claim spent.

## Economic event calendar (#516, `owner-answer:event-calendar-defaults`)

`apps/api/src/trading_platform_api/research/data/event-calendar-v1.jsonl` is the
committed calendar for 2026-12-15 to 2027-12-31: BLS CPI, Employment Situation
(NFP) and PPI at 08:30 ET (official BLS schedule pages), and FOMC policy decisions
(14:00 ET) and press conferences (14:30 ET) on the Fed's 2027 meeting dates. The
Fed publishes dates only, so FOMC times are labelled "Fed practice, not official
schedule". Each line carries its UTC time explicitly; the loader only checks it
against the US Eastern local time. Changes go through a PR; events are never
deleted (a moved or cancelled event keeps its line with `status: cancelled`).

A look back at an old signal uses the calendar that counted then (`IN_USE` in
`event_calendar.py`). A pull request with a new file therefore keeps the old file
beside it under a name with its day, points the old line of `IN_USE` to it, and gives
the new file a day on which the program will already run with it. Its text says
"rebuild before <day>".

`GET /api/research/events/upcoming[?at=<ISO time with offset>&limit=N]` serves the
upcoming events, the next high-impact event, and the high-impact events within
24 h (amber) and 60 min (red) for the "Record my decision" warning (never
blocking), with the file's sha256. `at` derives a past decision's event context
from its recorded time without changing the C-107 record. A moment outside the
coverage is `422 EVENT_CALENDAR_NOT_COVERED`; a file that does not validate is
`503 EVENT_CALENDAR_INVALID`. News — not evidence.

### Binance announcements (best-effort, PR 2)

`GET /api/research/events/announcements[?limit=N]` lists recent Binance
announcements (listing, news, maintenance and delisting catalogs: title, publish
time, link). Binance's only documented announcement feed needs an API key, so this
reads the **undocumented** binance.com website list, accepted by the owner as
best-effort (`best_effort: true`). It is public, keyless and read-only, cached in
memory for 10 minutes, and always answers 200: any problem gives
`status: UNAVAILABLE` with a reason ("Announcements unavailable — …") and an empty
list, never a partial one. Each item is tagged (`announcement-tags-v2`) with the
markets it names by ticker, pair or coin name (Bitcoin, Ethereum, Solana,
Dogecoin, gold) out of BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT, DOGEUSDT and
XAUUSDT; `all USDⓈ-M` for a futures maintenance notice naming no ticker;
`USDⓈ-M — coins not named, open to check` (`usdm_unnamed`) for a futures contract
change (tick size, margin tiers, leverage, funding, settlement, contract
specifications, delisting or launch of contracts) that names no pair; else
`none of yours`. `TRADING_PLATFORM_ANNOUNCEMENTS=disabled` turns the read off.
News — not evidence.

### Fear & Greed Index today (desk display, information only)

`owner-answer:fear-greed`. `GET /api/research/events/fear-greed` serves today's
alternative.me Crypto Fear & Greed value (0–100) and the vendor's label, plus
yesterday's, from the public keyless API (`/fng/?limit=2`). It is cached in memory
for 10 minutes (2 after a failure) and always answers 200. `status` is
`AVAILABLE` with `today` (value, label, UTC day), or no value and a reason:
`STALE` (`FEAR_GREED_STALE`) once the newest value's UTC day ended more than an
hour ago (the study's 01:00 UTC cut-over, `stale_after_hours: 25`), or
`UNAVAILABLE` (unreachable, timeout, HTTP error, vendor error, or an answer that
does not check: a value outside 0–100 or not whole, an unknown label, a future
time, two values for one day). `TRADING_PLATFORM_FEAR_GREED=disabled` turns the
read off. Not a signal: `practice-signal-feargreed-v1` has no verdict.
`recent` (label `vendor history — display only`) lists the vendor's last 7 daily
values (value, label, UTC day), newest first, from the same cached request
(`limit=7`), with the same checks: one value that does not check refuses the
whole answer, and a `STALE` or `UNAVAILABLE` answer has an empty list. The daily
record and the study never use it.

**Daily record for the study** (`owner-answer:fear-greed-prereg` follow-on,
`owner-answer:fear-greed-own-record-mount`). Once per UTC day, from 01:00 UTC,
the API appends one line to `research-data/fear-greed/own-record/desk-daily.jsonl`
— the folder `--stage own-record` reads — with `fetched_at` (UTC), `latest_day`,
`value`, the vendor's `label` and `vendor_timestamp`, and `source: api-daily`.
It is the API's only writable mount (`compose.yaml`:
`TRADING_PLATFORM_FEAR_GREED_OWN_RECORD_HOST_DIR`, default
`./research-data/fear-greed/own-record`, seen inside as `/fear-greed-own-record`;
the rest of `research-data` stays read-only). Append-only: a day already stored is
skipped, a line is never changed or deleted, and a file that does not read back as
the study reads it is never appended to. Only today's value, fetched today, is
stored: after downtime past days are never back-filled. A failed read is tried
again every 15 minutes that day; the log says why with a code, never a value. It
runs only in the local dev research stack with `TRADING_PLATFORM_FEAR_GREED_OWN_RECORD_DIR`
set and the read not disabled. The endpoint's `own_record` gives `status`
(`RECORDING`, `NOT_RECORDING` with the reason, `OFF`, or `INVALID`), `days_stored`
as the study counts them, `first_day` and `last_day`. If the API cannot write the
folder (a Linux host where Docker created it as root), the log says
`WRITE_FAILED`: create the folder yourself before `docker compose up`.

### Forward event-reaction log (PR 3, descriptive only)

`owner-answer:event-impact-analysis`. The daily check (`daily-check`, folder
`--events-data`, default `research-data/events`) adds two lines: the Binance
announcement capture and the event reactions. Nothing here is evidence for a
strategy: no trial-ledger entry, no trading rule, nothing feeds the signal engine.

- **Announcement capture.** Every announcement read is appended once (by code) to
  `announcements.jsonl` with its tags and `tag_rule_version`, so items that scroll
  off Binance's newest-20 lists stay logged. Each run adds a line to
  `announcement-runs.jsonl`; an unavailable reader is recorded with its reason
  (best-effort, never a PROBLEM) and no item is invented.
- **Events.** Every active calendar event, and every captured announcement tagged
  `markets`, `all_usdm` or `usdm_unnamed`, once its time + 24 h + 15 min has
  passed. **Binance announcements use the publish time as the event time; v1 does
  not read maintenance windows out of titles.** T is the event time floored to the
  minute.
- **Prices.** Public Binance USDⓈ-M klines (no key) for BTCUSDT, ETHUSDT, SOLUSDT,
  XRPUSDT, BNBUSDT, DOGEUSDT and XAUUSDT: 1m from T − 60 m to T + 24 h (1,500
  candles, one request per market) and 1h for the baseline. Each raw response is
  stored gzip-compressed under `raw/<event id>/` with the sha256 of the raw bytes.
- **Windows** (Decimal; the anchor is the open of the candle at T): `-60m` return
  anchor / open(T − 60 m) − 1 and range over [T − 60 m, T); `+5m`, `+15m`, `+1h`,
  `+4h`, `+24h` return close(T + k − 1 m) / anchor − 1 and range over [T, T + k).
  Ranges are (high − low) / anchor. A window with any missing candle is
  `INCOMPLETE` with the reason; nothing is filled or estimated.
- **Baseline ("normal hour").** The median (high − low) / open of the 1h candles at
  the same weekday and UTC hour in the previous 8 weeks, leaving out hours within
  ± 2 h of a calendar event. Hours before the calendar's coverage (2026-12-15)
  cannot be checked for events; they are used and counted as `hours_unchecked`.
- **Idempotent, catch-up.** One line per event in `reactions.jsonl`; a rerun never
  duplicates. A fetch failure writes nothing for that event (retried next run) and
  never stops the others. At most 25 events per run; the rest stay pending.
  The report line gives done, pending, incomplete and failed.
- **Summary.** `GET /api/research/events/reactions[?event_type=&limit=]`: per event
  type and market, n (events with a complete +1h window), the average +1h range,
  the median of the per-event baselines, and "too few to conclude (need N)" below
  the minimums: 12 for `cpi`, `nfp`, `ppi` and each Binance category; 8 for
  `fomc_decision` and `fomc_press`. Averages always come with n; there is no
  verdict. A log line that does not validate fails closed (422).

## Crowded positioning, step 1: universe and counts (`futures-crowded-positioning-v1`, Lane R)

The rules are the pre-registration `claude-question:crowded-positioning-prereg` on #516, as fixed by `owner-answer:crowded-positioning-prereg`: one variant, **CP-F** (funding). The readings of the open points are in `claude-analysis:crowded-positioning-step1`. This is research only. **Step 1 computes no return and no outcome, and reads nothing from the holdout (2024 onwards).** Nothing else is built until both outputs are posted on #516.

**Stage 1, the universe.** It needs internet and takes a few minutes (one small file per listed USDT contract).

```powershell
.venv\Scripts\python -m trading_platform_api.research crowded-positioning --stage universe
```

- **Rule:** the 20 USDT-margined perpetuals with the highest total quote volume in December 2020, from the public archive's daily klines (`data.binance.vision`, each zip checked against its `.CHECKSUM`). A contract counts only if its December 2020 file starts on 2020-12-01. Delisted coins stay in. Index contracts (`DEFIUSDT`, `BTCDOMUSDT`, `FOOTBALLUSDT`, `BLUEBIRDUSDT`) are excluded by name.
- **Availability per coin:** 1d klines, 1h klines, 1h mark price and funding. First and last month come from the archive's file list. The exact first day is read from the first file's timestamps; the exact last day only when the last file is 2023-12 or earlier. A 2024+ file is never opened, and no funding value is read.
- **Unavailable:** a coin with no file for any of the four is listed as unavailable and not replaced. More than 3 unavailable prints `STOP_RETURN_TO_OWNER` (exit code 1) and the counts stage refuses to run.
- **Output:** `research-output/crowded-positioning/crowded-positioning-universe.json` and `.md`. Post the Markdown on #516.

**Stage 2, the counts** (after the universe is posted).

```powershell
.venv\Scripts\python -m trading_platform_api.research crowded-positioning --stage counts
```

- **Data:** each available coin's funding files from 2020-01 to 2023-12. A 2024+ file is never requested, and a 2024+ row stops the run.
- **Signal, at 00:00 UTC each day:** `f7` is the sum of the settlements in the 7 days strictly before, divided by 21. It is undefined when those 7 days are not fully covered (a gap of more than 8h between settlements). Short: at least 95% of the previous 365 days' `f7` values are strictly below today's and `f7` > 0. Long: at least 95% strictly above and `f7` < 0. At least 180 earlier values are required.
- **Two counts**, because an early stop exit needs prices and cannot be known here:
  - `fresh_signals`: the condition holds today, and yesterday was evaluated without it (upper bound on entries);
  - `entries_full_hold`: fresh signals with no earlier position in that coin, every position held the full 5 days (lower bound).
- **Reported for 2021–2023**, per year and in total, for longs, shorts and both, coins pooled: entries, distinct signal dates and distinct ISO weeks. Also per coin, year and side.
- **Go/no-go** (both sides pooled): a three-year average of at least 100 entries, 40 distinct dates and 30 distinct weeks a year, and no single year below half of any. `GO` or `UNDERPOWERED_BY_DESIGN` when both counts agree; `OWNER_DECISION` when they differ.
- **Output:** `crowded-positioning-counts.json` and `.md` in the same folder, bound to the universe file's sha256, every funding zip's sha256 and the code commit. Post the Markdown on #516.

Both stages refuse to start from a modified checkout. A network failure is retried 3 times (10 s, 60 s, 300 s); run the same command again to resume from the start.

**Stage 3, the development run (step 2)**, after the step-1 GO in `claude-note:step1-count-checks`. It reads 2021-01-01..2023-12-31 only, runs once, and needs internet (about 6,700 small files; allow 30–60 minutes).

```powershell
.venv\Scripts\python -m trading_platform_api.research crowded-positioning --stage development
```

- **Inputs:** the universe and counts files from stages 1 and 2 in the same folder (the counts must be a GO for that universe, and this run's fresh signals must equal them, or it refuses). Per coin: funding 2020-01..2023-12, 1d klines 2020-01..2023-12, 1h klines and 1h mark 2021-01..2023-12. **A 2024+ file is never requested and a 2024+ row stops the run.**
- **Trade:** entry at the 00:00 UTC 1h open. Exit at the 00:00 open 5 days later, or at a stop 2.5 × ATR14 (daily) from the entry, checked on 1h bars; a bar that opens beyond the stop exits at its open. A position still open at the end of 2023 is closed at the last 2023 1h close.
- **Size:** slot = equity ÷ 20; notional = slot × min(1, 0.60 ÷ 30-day realised volatility); 1× isolated, 1,000 USDT.
- **Costs and funding:** taker fee 5 bps a side; slippage 3 bps (BTC, ETH) or 5 bps a side; judged at 1× and at 1.5×. Funding is paid or received at each settlement after the entry, up to the exit bar, at the 1h mark open.
- **Liquidation:** checked each hour on the 1h mark, before the stop. Maintenance rate: the recorded tier-1 rate in `docs/research/data/if1-research-perp-tier1.json` where the coin is listed, otherwise 2.5%.
- **Development gate** (not a verdict): at least 250 trades; net per trade at 1× above zero in 2022 and in 2023 separately (both as a mean % of notional and in USDT); pooled net above zero at 1.5×; max drawdown at most 25% on daily equity; no liquidation. The report gives PASS or FAIL and the deciding condition. A 1h kline or mark hour missing while a position was held gives UNAVAILABLE.
- **Report:** every trade; tables by year, then by coin, each for long, short and both, with price move, funding and costs separately; cells under 30 trades are marked ⚠; net by signal week; a line when one side has 80% or more of a year's trades; cash and the volatility-matched buy-and-hold; the random-entry control (1,000 versions, seed 20261216), **for information only**.
- **Not done here:** no holdout test, no freeze record, no trial-ledger row.
- **Output**, in `research-output/crowded-positioning/`: `crowded-positioning-development.json` and `.md`, `-trades.csv`, `-equity.csv`. Post the Markdown on #516.

## Level failed aggression, step 1: counts only (`futures-level-failed-aggression-v1`, Lane R)

The rules are the approved text `claude-question:level-failed-aggression-prereg` on #516 with `owner-answer:level-failed-aggression-prereg` (the owner's baseline, with the two marked clarifications: a minute with no trade counts as zero; a weekday is Monday to Friday in UTC, holidays included). This step builds section 10 and the descriptive counts of section 14. **It computes no return, no outcome and no cost, and reads nothing dated 2024-01-01 or later.** Nothing else is built until the counts are posted on #516.

```powershell
.venv\Scripts\python -m trading_platform_api.research lfa-count
```

- **Inputs (already on the PC, nothing is fetched):** the sweep study's validated BTCUSDT and ETHUSDT 1m klines (`research-data/futures/sweep-1m`, from `sweep-fetch`) and the Track A per-minute footprints (`$ORDERFLOW_A_DATA_DIR`). Development is 2022-01-01..2023-12-31; footprints from 2021-12-21 are read for levels and the baseline only.
- **Levels per coin and UTC day, from the day before and earlier:** the volume profile's POC and 70% value area (VAH, VAL), the naked prior POC from the 2nd to 10th day back, the prior day's high and low; levels within 0.1% merge in the order PDH, PDL, VAH, VAL, POC, naked POC.
- **Window:** 13:30–16:30 UTC, Monday to Friday. The touch bar and the entry bar must both be inside it.
- **Trigger:** the first touch of a level; buy (or sell) value at least 3 × the baseline with a delta of at least 30%; then, within 3 bars, a close beyond the big trade's price row with the delta flipped, unless price ran more than 0.05% past the touch bar's extreme. The baseline is the median total value of the 900 window minutes of the previous 5 weekdays. OHLC comes from the 1m klines; value, delta and price rows from the footprints.
- **Entries:** counted only when a level lies between 1R and 4R beyond the entry (no trade otherwise); at most 2 per coin per day. `entries` is the lower bound (no entry while a position could still be open, every position held 6 hours); `entries_max` applies only the 2-a-day limit.
- **Two readings of "first touch per day":** the go/no-go is judged on the first touch since 00:00 UTC (a level touched earlier in the day is used up). The counts when only window bars are looked at are shown beside it, and the report says whether the two agree.
- **Also counted:** B0 events (the same touch, then a close beyond the touch bar's open within 3 bars), levels marked, days skipped, and the imbalance-fill rate (section 14, descriptive only).
- **Skipped, never guessed:** a day whose previous day's footprint has a GAP minute, or whose baseline has one; a touch whose trigger minute is a GAP is counted as unknown.
- **Go/no-go:** at least 100 entries and 60 distinct entry dates in each of 2022 and 2023, both coins together. It prints `GO` or `UNDERPOWERED`.
- **Output:** `research-output/level-failed-aggression/lfa-counts-<hash>.json` and `.md`. Post both on #516.

## Practice-signal targets: `practice-signal-targets-v1` (Lane R, simulation only)

The owner's question: the targets on practice signals feel too far. This study replays **v1's own signal list** on past candles and compares three nearer-target rules with v1's target, after costs, with 2025-01-01 → 2026-11-30 kept unseen until the end. The approved text, and how the build reads the points it leaves open, is [`practice-signal-targets-v1.md`](practice-signal-targets-v1.md) (`claude-question:signal-targets-prereg`, approved as written in `owner-answer:signal-targets-prereg` on #516). The code pins that file's sha256 and refuses to run if it changes. No order path, no key, no account; the signals stay "Practice — not validated".

**Run it only after the order-flow step 0 has finished on the PC** (owner answer). One stage at a time, in this order; each refuses to start unless the one before is on disk and matches. The code must be a clean checkout of `dev`, and the same commit from the freeze to the sealed test.

```powershell
.venv\Scripts\python -m trading_platform_api.research signal-targets --stage fetch
.venv\Scripts\python -m trading_platform_api.research signal-targets --stage counts
.venv\Scripts\python -m trading_platform_api.research signal-targets --stage bands
.venv\Scripts\python -m trading_platform_api.research signal-targets --stage development
.venv\Scripts\python -m trading_platform_api.research signal-targets --stage freeze
.venv\Scripts\python -m trading_platform_api.research signal-targets --stage sealed --freeze-sha256 <the sha256 the freeze stage printed>
```

| Stage | What it does | Writes (`research-output/signal-targets/`) | Then |
|---|---|---|---|
| `fetch` | Downloads the monthly 1m, 15m, 1h and 4h klines of the ten coins from Binance's public archive (no key) into `research-data/signal-targets/`, checks each file against its `.CHECKSUM`, stores today's price ticks, then checks every candle and lists every gap (a candle the exchange did not publish) per coin and interval. A stopped download continues where it stopped | `signal-targets-data.json`, `.md` | Post the `.md` on #516 (it lists the gaps). If it says **UNAVAILABLE**, stop |
| `counts` | Builds v1's signal list for both windows and counts signals created and entered per setup, timeframe, coin and year. **No trade result is computed or kept.** Finished coins are not redone | `signal-targets-counts.json`, `.md`, `signals/<coin>.json` | Post the `.md` on #516. If it says **UNDERPOWERED** (under 300 entered signals in either window), the study stops |
| `bands` | **Addendum 1.** Builds the signals of the two cost bands (costs above 10% up to 20%, and above 20% up to 30%, of risk; every other v1 rule unchanged) for both windows, in files of their own. **No trade result is computed or kept**, and the study's own list and counts are not touched. About as long as `counts`; finished coins are not redone | `signal-targets-bands.json`, `.md`, `signals/bands/<coin>.json` | Post the `.md` on #516. `development` will not start without it |
| `development` | v1, A, the five B options and the five C options on 2022–2024 only; chooses `k` and the percentile by the fixed recipe; the reach table. Opens no candle from 2025-01-01 on | `signal-targets-development.json`, `.md` | Post the `.md` on #516 |
| `freeze` | Records `k`, the percentile, every `d`, the code commit and the protocol text's hash, and prints the record's sha256 | `signal-targets-freeze.json` | **Post the sha256 on #516 before the next stage** |
| `sealed` | v1, A, B and C on the sealed window, **once**: the verdict per rule (BETTER, NOT_WORSE, NOT_SHOWN) | `signal-targets-sealed.json`, `.md`, `signal-targets-sealed.started` | Post the `.md` on #516 |

- **The signals are exactly v1's.** Setups, levels, plan, cost rule, cancel rules, fills and v1's own outcome come from the `practice_signals` code (`rules.find`, `make_plan`, `levels_from`, `volume_profile`, `track`); nothing is re-implemented. The study adds the archive reader, v1's evaluation run over history (setups S1, S2, S3, each long then short, the last 200 closed candles, one open signal per coin, timeframe and side), and one exit walker for the three rules. Given v1's own target, that walker must give exactly the exit, price and R of v1's tracker; every stage checks this on every signal and stops if it ever differs.
- **Rules.** A: half is closed at the first in-the-way level at least 0.5R from the entry (else at 1R), the stop moves to the entry price, the rest runs to the v1 target. B: the v1 target, but no farther than `k` × ATR. C: entry + `d` × R, `d` being a percentile of how far price went in past signals of the same setup and timeframe. Every rule is applied to the same signals, so each signal gives a matched pair.
- **Verdicts (sealed window only).** Bootstrap over ISO weeks of entry, seed 20261220. BETTER: lower bound of the average difference above zero at 5% / 65, average difference above zero at 1.5× costs, and deepest run-down at most 1.25× v1's. NOT_WORSE: lower bound above −0.10R at 5% / 3 and average difference at 1.5× costs above −0.10R. Otherwise NOT_SHOWN.
- **Gaps follow v1's own rules** (`claude-note:pr785-readings` on #516). A candle the exchange did not publish does not stop the study: a setup whose own candle or 200-candle history has a gap is not evaluated at that close; an incomplete prior day, week or 48 hours gives no level of that kind; a missing minute is skipped by the tracker and counted. `fetch` lists every gap before any outcome is read; `counts` gives the closes not evaluated; the development and sealed reports give the signals with skipped minutes, the entries already past a rule's target, and the main figures without each, for information.
- **A 1m row that fails the candle check** (clarification of 2026-12-22, `owner-answer:signal-targets-impossible-row` on #516) is treated as a missing minute, never repaired: the 15m, 1h and 4h candles holding it are treated as missing, a prior day, week or 48 hours holding it gives no level of that kind, and in tracking it is skipped and counted. `fetch` lists every such row and writes `failed-rows.json` in the data folder; `counts` gives the closes not evaluated because of it; the development and sealed reports give the signals with such a skipped minute. After this change, run `fetch` again (nothing is downloaded again), then go on with `counts`.
- **Fail closed.** A file that is missing or fails its checksum after a second download, a file changed after the download, a row out of place, a 15m, 1h or 4h row that fails the candle check itself, or more than 0.01% of a coin's 1m rows failing it makes the study **UNAVAILABLE**: no later stage starts and nothing is computed. A sample minimum that is missed makes it **UNDERPOWERED**.
- **The sealed test is read once.** It needs the freeze record, the sha256 that was posted and the frozen commit, writes `signal-targets-sealed.started` before it reads any sealed outcome, and refuses to start again while that file exists. **If it is interrupted, do not delete that file: report on #516.**
- **Trial ledger.** No stage changes it. Rows A, B and C are added by a separate PR when the sealed result exists (or when the study stops UNDERPOWERED).
- **Size and time (estimates, not measured on real data).** About 2,240 small files and 1.5–2 GB on disk. `fetch` is mostly download time; `counts` is the long stage, probably one to three hours; the others take minutes. One coin is held at a time (its 15m, 1h and 4h candles, and at most three months of 1m candles), which should stay well under 1 GB of memory.
- **After any change to the protocol text, run `fetch` and `counts` again.** Each report carries the protocol text's sha256, and every stage refuses an earlier report made under another hash. So after a change such as addendum 1, run `fetch` (a data check; nothing is downloaded again), then `counts` (every coin is redone), then `bands` and the stages after it.
- **Addendum 1 (information only).** Approved in `owner-answer:signal-targets-addendum-1` on #516; the text is in the protocol file and its sha256 is carried in the freeze record. `development` and `sealed` also report (a) the same signals with limit orders (a limit at the entry price after v1's trigger, filled only on a trade-through of one tick inside v1's 4-candle window; limit targets with the same rule; stops and time exits as market orders; maker fee 0.02% a side, an assumption), with the share of limits that never filled and what those missed trades earned with market orders; and (b) the two cost bands under both cost models. No verdict, no choice of `k` or percentile, no v2 decision and no ledger row uses any of it; B and C use the `k` and percentile chosen under the approved market-order model.
- **v1 results for other studies.** `development` and `sealed` also write each entered signal's v1 result (R after costs at 1× and 1.5× costs) to `signal-targets-v1-outcomes-development.json` and `signal-targets-v1-outcomes-sealed.json`, and record each file's sha256 in their report. `practice-signal-feargreed-v1` reads them.
- **Reports** open with a plain-words summary. The reach table describes 2022–2024 only: on a card it must read "in past data", and a cell with fewer than 30 signals reads "too few".

## Fear & Greed at extremes: `practice-signal-feargreed-v1` (Lane R, no simulation)

The question: when the Crypto Fear & Greed Index (alternative.me, `api.alternative.me/fng/`, public, no key) is at an extreme, do practice signals do better or worse? Two skip rules are tested on **v1's own signals and results**, taken unchanged from `practice-signal-targets-v1`: **F1** skips trades that go with the crowd (longs in extreme greed, shorts in extreme fear), **F2** skips trades that go against it. The approved text, and how the build reads the points it leaves open, is [`practice-signal-feargreed-v1.md`](practice-signal-feargreed-v1.md) (`claude-question:fear-greed-prereg`, approved as written in `owner-answer:fear-greed-prereg` on #516). The code pins that file's sha256. This study simulates nothing: it labels each signal with the index value known when its setup candle closed. No order path, no key, no account.

**Run it only after the order-flow step 0 has finished on the PC.** The three checks need no result and can run first; `counts` needs the targets study's `counts`, `development` its `development`, and `sealed` its `freeze` and `sealed`. A clean checkout of `dev`.

```powershell
.venv\Scripts\python -m trading_platform_api.research fear-greed --stage poll
.venv\Scripts\python -m trading_platform_api.research fear-greed --stage history
.venv\Scripts\python -m trading_platform_api.research fear-greed --stage revisions
.venv\Scripts\python -m trading_platform_api.research fear-greed --stage counts
.venv\Scripts\python -m trading_platform_api.research fear-greed --stage development
.venv\Scripts\python -m trading_platform_api.research fear-greed --stage sealed
```

| Stage | What it does | Writes (`research-output/fear-greed/`) | Then |
|---|---|---|---|
| `poll` | **Check 1, publication time.** Looks at the API once a minute from 23:45 to 01:05 UTC, every night, and stores each look with its time in `research-data/fear-greed/fng-polls.jsonl`. It runs for about a week: until 7 midnights showed the new value by 01:00 UTC (PASS) or one did not (FAIL). It can be stopped and started again; a night it did not watch counts for nothing | `fear-greed-publication.json`, `.md` | Post the `.md`. On FAIL every signal uses the value of the day before |
| `history` | **Check 2.** Downloads the vendor's full history once (kept as downloaded) and lists days with no value and the method changes entered in `method-changes.json` | `fear-greed-history.json`, `.md` | **UNAVAILABLE** (no download, or over 5% of a window's days missing): stop |
| `revisions` | **Check 3.** Compares the history with independent dated copies: web-archive captures of the API, fetched into `research-data/fear-greed/copies/`, and any dated copy put there by hand (`<YYYY-MM-DD>-<name>.json` in the API's format, or `.csv` with `date,value`). `--no-web-archive` uses only the files already there | `fear-greed-revisions.json`, `.md` | PASS, REVISED or NOT_ESTABLISHED. The last two do not stop the study; a HELPS then reads HELPS_ON_VENDOR_HISTORY and changes nothing |
| `counts` | Go/no-go per rule, counts only: at least 50 entered sealed signals the rule would skip, from at least 6 separate spells. Reads the targets study's signal list, which holds no result | `fear-greed-counts.json`, `.md` | A rule that is UNDERPOWERED is not run |
| `development` | First look and gate on 2022–2024: a rule goes on only if kept-minus-skipped is above zero | `fear-greed-development.json`, `.md` | A rule stopped here is NO_EFFECT_SHOWN; its sealed figure is not computed |
| `sealed` | The verdict per rule from the targets study's sealed v1 results: HELPS, HELPS_ON_VENDOR_HISTORY, NO_EFFECT_SHOWN or UNDERPOWERED | `fear-greed-sealed.json`, `.md` | Post the `.md` on #516 |

- **The checks come first.** `counts`, `development` and `sealed` refuse to start until all three checks have finished and reported, and stop if a check report or the history file changes afterwards (run `counts` again in that case).
- **Which value a signal uses.** A setup candle that closes at 01:00 UTC or later uses that day's value; an earlier one uses the day before's. Extremes are by number: 25 or less is extreme fear, 75 or more is extreme greed. A day with no value leaves its signals out, counted.
- **Verdict.** Bootstrap over calendar months of entry, seed 20261220, level 5% / 67. HELPS needs the lower bound of kept-minus-skipped above zero, also at 1.5× costs, and the skipped signals' own average R at or below zero. Nine crypto coins; XAUUSDT is left out of the test and shown separately.
- **Section 8, the 180-day rule.** `--stage own-record` compares the values we stored day by day (the poll log, and any `own-record/*.jsonl` in the same format) with the vendor's history as it then is: USABLE with at least 180 days stored and at least 99% matching. Only then can a HELPS_ON_VENDOR_HISTORY be used.
- **Data hygiene.** The history, the poll log and the copies stay in `research-data/fear-greed/` (not committed). Reports hold dates, counts and averages, and name the source. Post only the reports.
- **Trial ledger.** No stage changes it. Rows F1 and F2 are added by a separate PR when a result exists.

## Order-flow step 0: four read-only diagnostic checks (Lane R, data validation only)

Approved in `owner-answer:step0-diagnostic-checks` on #516, from the review of the step 0 report. They compute **no outcome, score or signal**, and change no step 0 threshold, label, result or report. Each looks at a few days of BTCUSDT and ETHUSDT, downloads those days again into a temporary folder of its own (step 0 deleted its raw files), deletes each raw file as soon as it is read, and writes one `.md` and one `.json` under `report/diagnostics/` in the step 0 data folder. Step 1 stays held until the results are posted.

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step0-diagnostics --check 1
.venv\Scripts\python -m trading_platform_api.research orderflow-step0-diagnostics --check 2
.venv\Scripts\python -m trading_platform_api.research orderflow-step0-diagnostics --check 3
.venv\Scripts\python -m trading_platform_api.research orderflow-step0-diagnostics --check 4
```

| Check | What it reads | What it reports | Default days (from step 0's own results) |
|---|---|---|---|
| 1 | Source A: `aggTrades` and 1m `klines` | Per minute, the kline's trade count and taker-buy and taker-sell volume against what the aggTrades rows cover (first to last trade id). The timestamp unit of every row (ms or µs) and the minute alignment are checked. Share of minutes matching exactly, and the pattern of each mismatch: edge of minute, skipped trade ids, kline or aggTrades with more trades, volume or taker side only | The first 2 sampled days a coin where step 0's aggTrades-against-klines check did not pass |
| 2 | Source B: the 24 hourly order-book files | Every backward step of event time: date, hour file, row, the times before and after, the size of the step, the message types, and whether the update ids are still in order | Up to 5 days a coin that step 0 counted a backward file on |
| 3 | Source B: the 24 hourly order-book files | Per file: when checkpoints and exchange snapshots occur and how many levels they hold, whether the first update follows the file before, whether step 0's reader loses the book at the file boundary, and the share of time the book is known by step 0's reader and if the book carried across files | The first 2 days a coin with every hourly file and the book not known all day |
| 4 | Source B and our recorder's raw archive (read only) | The two books compared **at the same exchange update id**: best bid and ask, the best 10 levels a side (every price and size), and the totals inside the recorder's ±0.5% band | The recorder days step 0's check d) used |

- The data folder is step 0's (`TRADING_PLATFORM_ORDERFLOW_DATA_DIR`, or `--data`); check 4 reads the recorder archive (`RECORDER_RAW_ARCHIVE_DIR`, or `--recorder-archive`), which must be a separate folder and is never written.
- `--coins BTCUSDT,ETHUSDT` (the default), `--days 2025-10-09,2025-10-10` to name the days, `--max-days N` to take more or fewer of step 0's days, `--every-ms 1000` (check 4: compare at most once in that many milliseconds).
- Check 2 lists source B only. A source A backward file (SOLUSDT has one) is not part of these checks.
- Post each `.md` on #516. The `.json` holds every row; the `.md` shows the first 60 of a long list.

## Full order flow, step 1: reduce and counts (`futures-orderflow-full-v1`, Lane R)

Built from the ten-point list of the [go note](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7978267092): source A only, the seven usable coins (BTC, ETH, SOL, BNB, XRP, DOGE, XAU), Clarification 3 applied. **No outcome is computed:** no next-bar return, regression, trade or equity, and nothing after a signal is read. No sealed-window day is downloaded; one is refused before any request. Every number is a pinned constant in `orderflow1.py`; a change stops the run.

What it does:

- **Reduce** reads the calibration and development days only (2024-04-01 to 2025-06-30; XAUUSDT 2026-01-05 to 2026-07-31), one raw day at a time: download, checksum, reduce, manifest line, delete. Each day gets the day-total check (aggTrades against summed 1m klines, volume and taker-buy volume, each within 0.1%) and step 0's size and implied-price checks. A day is also invalid when it is excluded by rule (2025-04-19 to 2025-05-19; only its klines are read) or when the reviewed step 0 report lists it. The report is found by its sha256 in the data folder's `report` folder and must be there.
- **Valid bar ([Clarification 4](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7981141688), 2026-12-23, appended to the committed text):** not on an invalid day; at least 80% of the snapshots expected at 30 seconds are present; and at least 99.5% of those present pass both step 0 checks (size and implied price). Failing snapshots are left out of the bar's scores: `A1` and the averages of `Bid1` and `Ask1` are over the passing snapshots, and `A2` uses the first and last passing snapshot. A full 15m or 1h bar still loses to one failing snapshot; a full 4h bar allows 2 and a 1d bar 14. The counts report gives, per coin and timeframe, the bars lost to invalid days, to presence and to quality (size and implied price separately), and the valid bars with snapshots left out and how many.
- **Days reduced by the first step 1 code are refused** (`REDUCED_BEFORE_CLARIFICATION_4`), because their sums include failing snapshots. If the two-day measure was run before this change, remove the `results\S1` folder in the data folder and reduce again.
- **Counts** reads the reduced days only: bar scores `A1`, `A2` and `TFI` per coin and timeframe (15m, 1h, 4h, 1d); calibration mean, standard deviation and nearest-rank percentiles; development signal counts for the 12 cells, long and short, by coin; the cost-rule counts (2 x ATR14 at least 1.6% of price for BTC and ETH, 2.0% for the others) and their dates; the trading cells (at least 200 passing signals on at least 60 dates), `k`, and the test level 5% / (50 + `k`).

Commands (operator, on the owner's PC; the data folder is step 0's, `TRADING_PLATFORM_ORDERFLOW_DATA_DIR` or `--data`):

**1. Measure first:** two days of one coin, to see seconds and memory a day.

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step1 --stage reduce --coins BTCUSDT --max-days 2
```

**2. The full pass,** four workers, each in its own window. A stopped worker resumes where it stopped when the same command is run again.

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step1 --stage reduce --worker 1
.venv\Scripts\python -m trading_platform_api.research orderflow-step1 --stage reduce --worker 2
.venv\Scripts\python -m trading_platform_api.research orderflow-step1 --stage reduce --worker 3
.venv\Scripts\python -m trading_platform_api.research orderflow-step1 --stage reduce --worker 4
```

Workers: 1 BTC+XAU, 2 ETH+DOGE, 3 SOL+XRP, 4 BNB. The pairing splits the workload only; `--coins` can name coins instead.

**3. The counts,** once every worker has finished (it refuses while a day is missing):

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step1 --stage counts
```

It writes `report/step1-<sha>.json` and `.md` in the data folder and prints the trading cells, `k` and the report's sha256. Post the `.md` on #516. The reduced per-day files stay on the PC.

Expected run time and memory:

- **Time:** about 4 to 5 hours on four workers by the go note's arithmetic from step 0's measured seconds a coin-day (2,944 coin-days in all); allow half a day. The counts stage reads local files only and should take minutes.
- **Memory:** one day of one coin at a time, read as step 0's source A job read it, so about what a step 0 source A worker used. Neither figure has been measured for step 1: the two-day run above gives the real seconds, and Task Manager the memory.

Stop conditions:

- **The run stops itself (fail closed)** on: a changed rule or approved text; the reviewed step 0 report missing or different; less than 20 GB free; a raw file left in the temporary folder; a file layout it does not expect; repeated throttling by the archive. Fix the cause and run the same command again.
- **A missing or failed file is not a stop:** after one re-download the day is recorded invalid and the run goes on.
- **Stop it by hand and report** if it is still running after one day, or if memory keeps growing.
- **The counts stage refuses** while any calibration or development day of any of the seven coins is not reduced.

## Full order flow, steps 2 and 3: the freeze and the development run (`futures-orderflow-full-v1`, Lane R)

Built from the [final build list](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7993308847) under the owner's freeze approval; the pre-registration with Clarifications 1 to 4 and the [freeze note](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7992636817) govern. Source A only, seven coins, `k` = 11, level 5% / 61. **No sealed-window day is read:** every download is refused unless its day is a development day (2024-07-01 to 2025-06-30; XAUUSDT 2026-04-01 to 2026-07-31). Code: `orderflow23.py`, command `orderflow-step23`.

- **Freeze (step 2).** Writes the freeze record to the data folder's `report` folder and prints its sha256. It refuses a modified source tree, a different text hash, a missing or different step 1 report, or reduced days whose calibration figures are not the report's. It holds no outcome.
- **Development, per worker (step 3).** Refuses without `--freeze-sha256` (the value posted on #516), and when the code, the text or a pinned number changed since the freeze. For each coin of the pair it first downloads the development prices one day at a time (1m klines, 1h mark, open interest; download, checksum, reduce, manifest line, delete), then the funding rates, then computes that coin's 12 cells and writes `report/step3-<coin>.md`. A coin's tables are per USDT of notional and are not a verdict.
- **Report (step 3).** Only when all seven coins are in: each trading cell's 1,000 USDT book and its development gate (at least 100 trades; pooled net per trade above zero at 1x and 1.5x costs), every figure by coin, side and month, the signals skipped, the predictive part of all 12 cells, the open-interest change at signals, and A3 1d's table under "information only — no verdict, not counted in k, cannot be promoted". The report opens with the coverage section.
- **How the text was read** is listed in the freeze record and in the report (`READINGS` in the code).

Commands (operator, on the owner's PC; the data folder is the one of steps 0 and 1):

**1. Freeze.** Post the printed sha256 on #516 before anything else runs.

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step23 --stage freeze
```

**2. Workers,** each in its own window, with the posted sha256. A stopped worker resumes on the same command.

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step23 --stage development --freeze-sha256 <sha256> --worker 1
.venv\Scripts\python -m trading_platform_api.research orderflow-step23 --stage development --freeze-sha256 <sha256> --worker 2
.venv\Scripts\python -m trading_platform_api.research orderflow-step23 --stage development --freeze-sha256 <sha256> --worker 3
.venv\Scripts\python -m trading_platform_api.research orderflow-step23 --stage development --freeze-sha256 <sha256> --worker 4
```

Workers: 1 BTC+ETH, 2 SOL+BNB, 3 XRP+DOGE, 4 XAU. Adding `--max-days 2` downloads two days a coin and stops, to measure; no trade is computed on part of a window.

**3. The pooled report,** once all four workers have finished:

```powershell
.venv\Scripts\python -m trading_platform_api.research orderflow-step23 --stage report --freeze-sha256 <sha256>
```

It writes `report/step3-<sha>.json` and `.md` and prints each trading cell's gate result and the report's sha256. Post the `.md` on #516. Per-day and per-coin result files stay on the PC.

Expected run time and memory (estimates; nothing has been run):

- **Workers:** three small files a coin-day (2,312 coin-days), so about one to two hours a worker, set by the downloads. Memory is one coin at a time: its 15 months of reduced days and a year of 1m prices, an estimated 0.5 GB a worker.
- **Report:** about one to one and a half hours on one core, almost all of it the 122,000 bootstrap resamples of each of the 12 regressions (timed at about 7 minutes a cell, 3 for the daily cells, on synthetic data of the study's size). Memory well under 1 GB.

Rules from the first development result on: no change of rule, threshold, date, coin or cost; no coin dropped or added; no worker stopped because of what another showed. A failed worker is re-run on the same frozen rules.

## Signal runners (`practice-signal-runners-v1`, Lane R)

Approved text with the build's readings: [`practice-signal-runners-v1.md`](practice-signal-runners-v1.md) (hash pinned in `signal_runners.py`). Question: can the v1 trades that run to the far target be told apart when the signal appears? Research only; no order path. One counted trial; no ledger row is written by the code.

It reuses the targets study as it stands: its data folder (the klines), its stored v1 signal list, and its code for each trade's exit and R after costs, which must equal the v1 result that study stored.

Stages (`signal-runners --stage ...`; `--data` is the targets study's data folder, `--targets-out` its output folder, `--out` this study's):

1. **`fetch`:** the funding-rate month files of the ten coins, and the trend history: 4h candles from 2021-10-01 and the exchange's 1D candles from 2020-08-01, so the trend and Bitcoin-direction features rest on up to 500 closed candles, as v1's do. A coin listed later uses all it has. Each file is checked against its checksum; these files have manifests of their own. The earlier candles are indicator history only: no signal, trade or outcome exists before 2022. The stage checks that the targets study's manifest, signal lists and v1 results have the same sha256 after as before, and lists them in its report.
2. **`explore`** (2022-01-01 to 2024-12-31; no 2025+ candle or funding row is opened): the eight fixed features of every v1 signal; per feature and bin, by year and overall: entered trades, runner, stop and time-out shares, average R after costs with a plain 95% range. Then the recipe of section 4: which features qualify, their order, and the one score. Information only.
3. **`freeze`:** the chosen features and bins, the text's hash, the code commit and the sha256 of the code files that make signals, features, outcomes and tests. It prints the record's sha256. **Post it on #516 at once:** the forward test counts only data after the day it is posted. If nothing qualified, the record says so and the study stops (NOT_SHOWN).
4. **`gate --freeze-sha256 <sha256>`** (2025-01-01 to 2026-11-30, once): the frozen score on a window that has been seen before. It can only stop the study.

```powershell
.venv\Scripts\python -m trading_platform_api.research signal-runners --stage fetch
.venv\Scripts\python -m trading_platform_api.research signal-runners --stage explore
.venv\Scripts\python -m trading_platform_api.research signal-runners --stage freeze
.venv\Scripts\python -m trading_platform_api.research signal-runners --stage gate --freeze-sha256 <sha256>
```

Add `--data`, `--targets-out` and `--out` if the targets study was not run with its default folders. Reports are `signal-runners-<stage>.json` and `.md` in `--out`.

The rules of the forward test (section 6: the start day, when the one test may run, T1 to T3 and the verdict) are functions in the same frozen file, with tests. Not built yet, and to be separate files so the frozen ones are not touched: the reader that downloads and replays the months after the freeze, part 2's three tables, and the rule C figures.

## Seventh design coin (`design-coin`, Lane R)

Rule 6 of `claude-note:statistics-rules-v3` on #516, with the data source approved in `owner-answer:plan-review-approved`: the median daily USDT volume of ADA, AVAX, LINK, LTC, DOT, TRX and BCH (USD-M perpetuals) over 2022-01-01 to 2024-12-31. Not a study: no trial, no ledger row.

- **Input:** Binance's public, keyless monthly 1d archive, 252 small files, each checked against its `.CHECKSUM`, in a new folder of its own. Only the open time and the quote-volume field are read. No price, return, volatility, signal or result is computed or shown.
- **Valid day:** exactly one row on the daily grid, with a finite quote volume of zero or more (`valid_volume` in `design_coin.py`). Other days are left out and counted, never filled. Zero-volume days are valid and their number is shown. A coin needs 1,090 valid days of 1,096.
- **Output:** `design-coin-volume.json` and `.md`: the seven medians, days used, manifest sha256, code commit. It names no pick.

```powershell
.venv\Scripts\python -m trading_platform_api.research design-coin --stage fetch
.venv\Scripts\python -m trading_platform_api.research design-coin --stage measure
```

Defaults: `--data research-data/design-coin-1d`, `--out research-output/design-coin`. A stopped fetch resumes on the same command. Expected time (estimate): fetch about 5 to 10 minutes (504 small requests), measure a few seconds.

## Execution counts and cost measurement (6a and 6b, Lane R)

Build text: `claude-note:execution-counts-and-cost-measure` on #516 (issuecomment-8022975529, second issue). Two read-only commands. Neither is a trial, writes a ledger row, re-costs a past study or changes the tracker, the engine or the recorder.

**`execution-counts` (6a), BTC and ETH:** how often the practice tracker books a stop and an entry in one minute, or ignores a target reached in the entry minute, and how many trades had a missing 1m candle (practice signals, and the development window of `futures-orderflow-full-v1`). It stops unless the posted counts, data manifest and freeze records are reproduced. It gives counts, shares and two rough scales, no average and no trade result. Under 1% everywhere is reported as "infrequent; financial effect unresolved".

**`execution-costs` (6b), BTC and ETH:** the spread and the displayed cost of a 100, 500, 2,000 and 10,000 USDT market order, from the recorder's daily USD-M book summaries of 2026-12-10 to 2026-12-23, by calm and fast minutes. It opens each day's `manifest.json` and the two book files only. The result is provisional: a quote benchmark, not a fill.

```powershell
.venv\Scripts\python -m trading_platform_api.research execution-counts
.venv\Scripts\python -m trading_platform_api.research execution-costs
```

- **6a reads:** `--data` (default `research-data/signal-targets`), `--targets-out` (default `research-output/signal-targets`) and `--orderflow-data` (default: `TRADING_PLATFORM_ORDERFLOW_DATA_DIR`, environment or `.env`).
- **6b reads:** `--data`, the folder holding the pulled `<day>/` summaries (default: where `recorder-pull` puts them). Pull first, so that 2026-12-23 is there; a day that is absent or fails its check is not used and is reported.
- **Output:** `research-output/execution-counts` and `research-output/execution-costs`, one `.json` and one `.md` each, with the code commit and the json's sha256.

## Free L2 pilot, stage 0 (`l2-free-pilot-v1`, Lane R)

Approved text: [`data/l2-free-pilot-v1-prereg.md`](data/l2-free-pilot-v1-prereg.md) (hash pinned in `l2_pilot0.py`). A pilot: information only, no verdict, no ledger row. **Only stage 0 is built:** the terms gate, two BTCUSDT days, and a size projection. No detector, event count or price move is computed.

1. **Terms first.** The operator reads Tardis.dev's terms (<https://docs.tardis.dev/legal/terms-of-service>), posts one line on #516 confirming personal research use, and passes that comment's address. Without it the command requests nothing.
2. **Run.** It reads the status and size of every first-of-month file of the seven coins from headers only, then downloads BTCUSDT's earliest and latest pilot days, one raw day at a time: sha256, read, manifest line, delete.
3. **Result.** `research-output/l2-free-pilot-v1/l2-free-pilot-v1-stage0.md` and `.json`: columns, the reach of the 1,000 levels nearest the mid at every snapshot, update gap, vendor's delay, grouped trades, sizes, time, memory, and the projection.
4. **Missing files** (issuecomment-8030261518, section 1). A client error (4xx, not 429) before a coin's first sized file is "not offered": listed, and in no total. Any other file without a size stays in the plan at the size of the larger probe file, and is counted.

The corrected report replaces the first one (issuecomment-8029880979). Results of other code are not reused: a rerun reads every status again and downloads the two probe days again.

```powershell
.venv\Scripts\python -m trading_platform_api.research l2-pilot-stage0 --terms-comment <address of the terms comment>
```

- **Data folder:** `l2-free-pilot-v1` inside `TRADING_PLATFORM_ORDERFLOW_DATA_DIR` (environment or `.env`), or `--data <full path>`. At least 20 GB must stay free.
- **Exit 0:** within the limits. **Exit 1:** back to the owner before stage 1, because the projection is over 500 GB or 10 days, or a file's format or size is not as documented. **Exit 2:** refused.
- A stopped run resumes on the same command, with the same code. No account, key or payment is used.

## Free L2 pilot, stage 1 (`l2-free-pilot-v1`, Lane R)

Built from fixed texts, each pinned by hash in `l2_pilot1.py`: [the approved text](data/l2-free-pilot-v1-prereg.md), clarifications [1](data/l2-free-pilot-v1-clarification-1.md), [2](data/l2-free-pilot-v1-clarification-2.md) and [3](data/l2-free-pilot-v1-clarification-3.md). Changes [1](data/l2-free-pilot-v1-change-1.md) ([approval](data/l2-free-pilot-v1-change-1-approval.md)) and [2](data/l2-free-pilot-v1-change-2.md) ([approval](data/l2-free-pilot-v1-change-2-approval.md)) to its checks are pinned too, and so are change [3](data/l2-free-pilot-v1-change-3.md) ([approval](data/l2-free-pilot-v1-change-3-approval.md)) and [2025 and 2026 first](data/l2-free-pilot-v1-2025-2026-first.md) ([approval](data/l2-free-pilot-v1-2025-2026-first-approval.md)). Counts and labels about measurement only: no price move, ranking, verdict or ledger row. **The run needs its own yes from the owner** (`--run-approval`).

**Its own checkout.** The shared `.venv` is an editable install: Python imports the package from the *normal* checkout, even when the command is started in another folder. `PYTHONPATH` puts the run's own checkout first, and the run refuses if any part of the package came from elsewhere, if the checkout is not at `--commit`, or if a file in it was changed. This is checked again before every coin-day.

```powershell
# once, from the normal checkout
$commit = "<the full merge commit>"
$run = "<full path of a new folder for the run>"
git worktree add --detach $run $commit

# once on this PC: checks code, texts, lock and priority, and the new checks on synthetic
# data. Contacts nobody, needs no yes
$env:PYTHONPATH = "$run\apps\api\src"
.venv\Scripts\python -m trading_platform_api.research l2-pilot-stage1 --self-check --checkout $run --commit $commit

# start, and also continue after a stop, a sleep, a power cut or a block
$env:PYTHONPATH = "$run\apps\api\src"
.venv\Scripts\python -m trading_platform_api.research l2-pilot-stage1 `
  --checkout $run --commit $commit --env-file .env --plan 16-days `
  --run-approval <address of the yes> --download-again <address of the yes to that>

# how far it is, and ask it to stop: from a second window
.venv\Scripts\python -m trading_platform_api.research l2-pilot-stage1 --progress --commit $commit
.venv\Scripts\python -m trading_platform_api.research l2-pilot-stage1 --stop
```

- **Order:** BTCUSDT 2026-10-01 twice (the files must be the same), ETHUSDT 2026-10-01, then only the timings and the projection. Over 10 days it stops (exit 1); to go on after the owner's choice, add `--owner-choice <address>`.
- **Plans.** `16-days`, the default: BTC and ETH on the first of January, April, July and October of 2025 and 2026, newest day first, BTC before ETH. `48-days` adds the other 32 monthly days of these two years, `88-days` then the older quarterly days. Every plan but the first needs `--owner-choice`. On the same commit a longer plan repeats nothing. Sizes are asked for the plan's own days only. `all` and `quarterly`, the earlier plans of all seven coins, are refused in this round: they would show every count at the end without the one-read mark.
- **No count at the end.** A fixed plan only says "complete" and names any day the vendor does not offer (HTTP 404 or 410). Any other error answer ends the run and the day stays open. `l2-pilot-read` below makes the one read.
- **The two finished days** (BTC and ETH, 2026-10-01). A run deletes raw files after each coin-day. If they were kept elsewhere, `--raw-files <folder>` uses them, when their hashes are the ones in the manifest. If not, the run refuses before any request, unless `--download-again <address>` names the owner's yes to downloading these two again.
- **The vendor's block, exit 5.** At a 429 with a wait of over 10 minutes, or one that lasts without a date, the run ends at once, names the date and asks nothing more. Finished days stay; start the same command on that date.
- **Dates.** No request before 2027-01-15 09:55 UTC, unless `--vendor-permission <address>` names the recorded written permission. From 2027-03-02 UTC nothing is downloaded while one of the first 16 is not done. That date is for the first 16 only: an extension may go on until the owner decides on 2027-03-15.
- **Far too slow?** During the first pass of the first day it stops with exit 1 as soon as the time already spent, by itself, puts the whole plan over 10 days; or, from 5% of the file on, when its pace means more than 20 days.
- **`--progress`** shows how many coin-days are done and, for a running one, how much of the book file is read and the time so far. Timings only.
- **Until every coin-day is done** it prints progress only. Do not open the folder `stage1` in the data folder: the counts and the saved mids are there.
- **Stopping:** `--stop` or Ctrl+C. The same command goes on; only the coin-day in work is done again. A finished coin-day of the same commit is never repeated.
- **Guards:** one run at a time (the lock ends with the process), below-normal priority, one raw day on disk, 20 GB kept free. Six hours without the vendor end the run; the same command goes on.
- **The two timed days** are also checked for sizes, by a simple second reader (stop check 10: "pass", or the first failing file, row and field), and by check 3 as changed: good seconds and W at least 95%, M at least 90%, F at 100 ms at most 5%, and at least 50,000 used orders and 10% of all orders. BTCUSDT 2026-10-01 must also give the diagnostic's figures again.
- **Paused, exit 4: "price alignment unresolved".** Only M is low on a timed day. The run measures the match at 15 shifts, prints it, deletes the raw files and ends. The same command says the same again and downloads nothing. If the owner chooses to go on, add `--continue-alignment COIN-2026-10-01 --alignment-choice <address of the choice>`. It is refused if the match is highest beyond 20 ms from no shift or the other side's share is 5% or more, and it holds for this commit, that day and the same files only. `--accept-day` does not cover it.
- **Automatic stops** (clarification 2, section 7) end the run with exit 2 and name the check, the coin-day and its value. After a person has looked at a day that is honestly bad (checks 4 and 5): `--accept-day COIN-YYYY-MM-DD`.
- **Exit 0:** complete. **1:** back to the owner. **2:** refused or an automatic stop. **3:** stopped on request. **4:** paused, above. **5:** the vendor's block.

### The one read (`l2-pilot-read`)

It reads the 16 finished coin-days once. **The read needs its own yes from the owner** (`--read-approval`).

```powershell
$env:PYTHONPATH = "$run\apps\api\src"
# on synthetic data only: opens nothing real
.venv\Scripts\python -m trading_platform_api.research l2-pilot-read --self-check --checkout $run --commit $commit
# the read, once
.venv\Scripts\python -m trading_platform_api.research l2-pilot-read --checkout $run --commit $commit `
  --env-file .env --read-approval <address of the yes to the read>
```

- **Read-only.** It writes, locks and renames nothing in the run's checkout or output. It copies counts, timings and the size list to `research-output/l2-free-pilot-v1`, checks each count file against the hash the run wrote, and works on the copies. The saved mids are never opened.
- **Once.** Not complete, or an output folder that cannot be written: it refuses, and the read is not used up. Otherwise a mark goes into `.l2-free-pilot-v1-reads` in the user's home folder before the first count is opened, and the read never starts again, also after a crash. **Never delete that folder.**
- **Result,** from detector B on BTC and ETH in 2025 and 2026. *Closed:* a coin-year with enough orders and events is not `RELIABLE`; this wins over Thin. *Thin:* a coin-year has under 1,000 used orders or under 100 events; it gets no label. *Open:* all four are `RELIABLE`. *Insufficient evidence:* one of the 16 is not offered, or they were not complete by the end of 2027-03-01 UTC; no count is opened then. Flags are shown beside the result.
- **After Thin only:** when the `48-days` plan is complete on the same commit, `--second <sha256 of the first report's json>` makes the second and final read. A coin-year that is still thin makes it Insufficient evidence.
- **Not built:** the read of days added after Open. It belongs to the text of stage 2.

## Free L2 pilot, trade-check diagnostic (`l2-free-pilot-v1`, finished)

Stage 1 stopped on BTCUSDT 2026-10-01 because 55.85% of the trade rows passed the old trade check. One approved run ([the text](data/l2-free-pilot-v1-trade-check.md), [the approval](data/l2-free-pilot-v1-trade-check-approval.md)) at commit `94be1b9f` found the rule too strict (issuecomment-8099427163 on #516). It must not run again: `l2-pilot-trade-check` only refuses. Its measuring code stays in `l2_trade_check.py`, for the pause of stage 1.

## Broad signal study, step 0: the file check (`broad-signal-study-v1`, Lane R)

Approved text: [`data/broad-signal-study-v1-prereg.md`](data/broad-signal-study-v1-prereg.md) and [the approval](data/broad-signal-study-v1-approval.md) (hashes pinned in `broad_files.py`). This command only says which files are held: 15m and 1h candles with volume and taker-buy columns, and funding, for the 13 coins. It shows dates, row counts, gaps and hashes, and names every missing or faulty file. No price, signal or result; nothing is downloaded or changed; no trial, no ledger row.

```powershell
.venv\Scripts\python -m trading_platform_api.research broad-files
```

- **Reads:** `--data` (default `research-data/futures`, the folder of `intraday-futures-v1`). **Writes:** `broad-signal-files.md` and `.json` in `--out` (default `research-output/broad-signal-study-v1`).
- **Beside another run:** one line of a file in memory at a time, one core, below-normal priority. About 15 seconds here on files of full size and 50 MB of memory; allow a minute or two on the PC.
- **Two hashes per file:** the whole file, and only its rows before 2025-01-01. The screen will check the second one, so it never has to open a row from 2025 on, and a later refresh of the file does not disturb it.
- **A design coin's file is also faulty** when it holds nothing before 2025, starts in 2021 or later, or lacks over 1% of its rows before 2025.
- **Exit 0:** all files present and whole. **1:** see the list of missing or faulty files. **2:** refused.

## Broad signal study: the screen (`broad-signal-study-v1`, Lane R)

One method for every signal of one library, on the seven design coins, 2020-07 to 2024-12. Every row is kept, good or bad; nothing here is called good. Built from [the study text](data/broad-signal-study-v1-prereg.md) and the approved library, [part 1](data/broad-signal-library-v1-part-1.md) and [part 2](data/broad-signal-library-v1-part-2.md) ([approval](data/broad-signal-library-v1-approval.md)), all pinned by hash in `broad_approved.py`. [Addendum 1](data/broad-signal-library-v1-addendum-1.md) ([approval](data/broad-signal-library-v1-addendum-1-approval.md)) is pinned too. **Built: all 56 entries, 126 signal-and-timeframe units.** [Addendum 2](data/broad-signal-study-v1-addendum-2.md) ([approval](data/broad-signal-study-v1-addendum-2-approval.md)), [the final hold](data/broad-signal-study-v1-final-hold.md) and [the owner's answer to it](data/broad-signal-study-v1-final-hold-approval.md) are pinned as well. Only part 1 may run now. The run of part 2 with addendum 1, the pick and the unseen read each need their own yes.

```powershell
.venv\Scripts\python -m trading_platform_api.research broad-study `
  --data <the if1-study data folder> `
  --files <the broad-signal-files.json made from that folder> `
  --files-sha256 6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00
```

- **The rest of the library, after its own yes:** add `--parts all --run-approval <address of the yes on #516>`, and for U3 and U5 `--perp-sha256` and `--spot-sha256` (of each download's `manifest.json`). A signal without its data is `UNAVAILABLE`; the others run.
- **Small account:** add `--rules-sha256 <sha256 of binance-usdm-rules.json>`. Without it the mark says "not known".
- **The pick:** `--pick-approval <address>`, over all parts only. The report then shows for every pick its hold in each test year, the final hold for the unseen test with its 2022-2024 figures "for information", and the marks "large fall" (over 25% of the book) and "no better than being in the market". The marks change no pick rule.
- **"Above the market"** (`above_the_market`): the result before costs less the coin's average move per hour, in each hour's own calendar year, times the hours open; for M1 and M2 the coin's less BTC's. X0, a signal at every 15m close, is in the table as a visible control.
- **Family books** ([addendum 3](data/broad-signal-study-v1-addendum-3.md), [approval](data/broad-signal-study-v1-addendum-3-approval.md)): one family on one timeframe, 31 in all, each member at its default hold with an equal share, nothing fitted. A run with `--parts all` gives each its row (`BOOK T` and so on). Their ranking, at most three and one a family, is shown only with `--pick-approval`. A book with a member that is `UNAVAILABLE` is `UNAVAILABLE` itself. The code is in `broad_books.py`.
- **Long trend:** its rows carry the remark that 2024 holds entries to 2024-10-02 only.
- **To add a signal:** one class and one `Signal` line in `broad_signals.py` (part 1), `broad_signals_2.py` (part 2) or `broad_signals_3.py` (addendum 1), and its test. `broad_library.py` shows how. A formula is handed each candle once, when it is complete, so it cannot look ahead. Holds, stops, sizes, costs, funding, hours and market types come from the engine.
- **The rest:** `broad_data.py` loads the files, `broad_trades.py` makes the trades, `broad_market.py` holds X0 and the market's average move, `broad_table.py` the table, the score, the luck line and the pick, `broad_study.py` runs them. How the texts were read where they leave room is listed in `broad_study.READINGS` and printed in every report.
- **Two readings corrected before the first run** (Fable's note issuecomment-8114727313, `owner-answer:broad-study-readings` issuecomment-8116745206): the own-exit column of M1 and M2 ends at their own stop or else at their own hold (M1 4 hours, 8 on 4h; M2 2 days), and calm or wild compares BTC's daily ATR as a share of the day's close. The library texts are unchanged.
- **Guards:** no row from 2025 on (only the bytes before it are read, checked against the file check), no check-coin file, no result unless the approved texts are the pinned ones, no signal outside the library.
- **Output,** in `research-output/broad-signal-study-v1`: `broad-signal-table.csv` (one line per signal, timeframe, side, hold, stop and hours view), the same by coin, year, market type and session, and the report with every hash. Controls and coin-bound signals are marked; no pick is named without `--pick-approval`.
- **Data:** read only. Each file is checked against its hash of the rows before 2025. A coin counts for a signal from when its files have begun and every input is warm; the report has the table.
- **Beside another run:** one core, below-normal priority, about 600 MB at most. On the PC: part 1 took 12 minutes, the whole library about 40 to 60 minutes (estimate; 28 minutes on synthetic data of full size on the build machine). The breakdown table of the whole library is about 25 MB.

## Broad signal study: the sealed read (`broad-sealed`, Lane R)

One read of a frozen candidate on 2025-01-01 to 2026-11-30, all 13 coins. Two candidates: `book-l-4h` ([the choice](data/broad-signal-sealed-choice.md), [approval](data/broad-signal-sealed-book-l-approval.md)) and `m6-4h-buys` ([section 4](data/broad-signal-confirmation-study-v1.md), [approval](data/broad-signal-sealed-m6-approval.md)). Each is read only with the address of its own approval. Limits of `PASS_TO_FORWARD` and the nine readings: [answers](data/broad-signal-sealed-readings.md), [approval](data/broad-signal-sealed-limits-approval.md). Paper research only; no order path.

```powershell
# 1. Which rows are held. Names, dates, rows, gaps and hashes; no price, no result.
.venv\Scripts\python -m trading_platform_api.research broad-sealed --stage files --data <the if1-study data folder>
# 2. The freeze record. Opens no candle. Post its sha256 on #516.
.venv\Scripts\python -m trading_platform_api.research broad-sealed --stage freeze `
  --candidate m6-4h-buys --approval <address of the owner's yes> `
  --files-sha256 <of broad-sealed-files.json> --rules-sha256 <of the stored minimums>
# 3. The read, once.
.venv\Scripts\python -m trading_platform_api.research broad-sealed --stage read --data <the if1-study data folder> `
  --candidate m6-4h-buys --approval <the same address> `
  --files-sha256 <the same> --rules-sha256 <the same> --freeze-sha256 <as posted>
```

- **Freeze and read run on the same code commit.** The read is refused if the code, a text, a file check, the minimums or the ledger differs from the freeze record.
- **Once:** `.broad-signal-sealed-reads` in the user's home folder keeps what was read, so another output folder or checkout does not open a second read. Do not delete it. The register says "read" before any figure is written or shown, and nothing opens a repeat after that. A run that broke off before that mark may be run again with the same freeze record; the report shows the break and the repeat with their times. The ledger row that follows the read must name the candidate as the command does (`m6-4h-buys`, `book-l-4h`); from then on the ledger refuses it too.
- **Rows opened:** 2024-12-01 to 2026-11-30, the first month to warm up only, with no trade and no figure before 2025-01-01. `BOOK L` needs 10 days and 4 hours of it, M6 needs 9 days.
- **Output,** in `research-output/broad-signal-sealed`: the freeze record, and `<candidate>-result.md` and `.json`. For the book only its own figures, never a member's. How the texts were read is listed in `broad_sealed.READINGS` and printed in the report.
- **The screen is unchanged:** it still refuses every row from 2025 on and every check coin (`broad_data.SCREEN`).

## Confirmation study, stages 1 and 2 (`confirmation-study`, Lane R)

Does a second signal's agreement add anything? [Approved text](data/broad-signal-confirmation-study-v1.md), sections 1 to 3 and 5 to 9 ([approval](data/broad-signal-sealed-m6-approval.md)). B1, T5 and L4 on 4h, each with company (A), trend and volume (B) and both, on the seven design coins, 2020-07 to 2024-12. Data already seen: no counted trial, no ledger row. Paper research only.

```powershell
.venv\Scripts\python -m trading_platform_api.research confirmation-study `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 <of that json> --rules-sha256 <of the stored minimums>
```

- **Stage 1:** each entry runs once unfiltered and its trades are divided by the mark of their signal; each filter also runs as a book of its own; 1,000 random draws of whole days for description. Every hold and side.
- **Stage 2:** `BOOK KA`, `KB` and `KAB` with their two controls. At most two go on; nothing replaces one that fails.
- **Not here:** the sealed read of a chosen book. Each needs the owner's own yes and a pull request of its own.
- **It refuses** every row from 2025 on, every check coin, a changed text and a changed file.
- **Output,** in `research-output/confirmation-study-v1`: `confirmation-report.md` and `.json`, and six csv tables with their hashes in the report: every row, the same by coin, year, market type and session, confirmed against other trades, the correlations, every signal with its marks, and every trade for a recount. How the text was read is listed in `broad_confirm.NOTES`.

## The hand view and the old-years table (`hand-table`, Lane R)

Steps 1, 3 and 4 of [`all-weather-plan-v2`](data/broad-signal-hand-plan-v2.md) ([approval](data/broad-signal-hand-plan-v2-approval.md)) with [addition 1](data/broad-signal-hand-plan-v2-addition-1.md) ([approval](data/broad-signal-hand-plan-v2-addition-1-approval.md)) and [the 15 answers](data/broad-signal-hand-answers.md) fixed before any result. Seven design coins, 2020-07 to 2024-12, data already seen: no counted trial, no ledger row. Paper research only.

```powershell
# The pool and its count alone. Opens no data file.
.venv\Scripts\python -m trading_platform_api.research hand-table --pool-only
.venv\Scripts\python -m trading_platform_api.research hand-table `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 <of that json> --rules-sha256 <of the stored minimums> `
  --perp-sha256 <of its manifest> --spot-sha256 <of its manifest>
```

- **The hand view** is `broad_hand.py`, on its own so that others can import it: his hours, 0.5% of 1,000 USDT at risk a trade, 2% a side, 100% of the book in open positions, the exchange's minimums, day-by-day booking. How to call it stands at its top. `HandView(tools, baseline, open_at_end=True)` keeps trades that are still open, for a record on new days.
- **The mark "with trend and volume":** `b_marks(market, "4h")[coin, signal_time, side].b`, with `.trend` and `.volume` apart. It is the confirmation study's own condition.
- **The table:** every library unit not on 15m, at its default hold, as it is, with no new trades while BTC is falling, and with trend and volume; each in the hand view and beside it in the all-hours view with the old sizing. Then `BOOK DOWN` with its two controls, the three leads of the paper record alone and as one group, and trend and volume apart.
- **The choosing rule** is applied by the program. If a unit's data are missing it refuses: the choice is made over the whole pool.
- **It refuses** every row from 2025 on, every check coin, a changed text and a changed file.
- **Output,** in `research-output/all-weather-plan-v2`: `hand-report.md` and `.json`, four csv tables and three packed ones (`.csv.gz`): every trade, every signal with what became of it, and every day's booking. In `hand-table-by.csv` a year's result is by the day booked, its trade count by the day of entry.

## The chosen book on the six check coins, once (`check-coins-read`, Lane R)

Step 5, layer 1, of [`all-weather-plan-v2`](data/broad-signal-hand-plan-v2.md) ([approval](data/broad-signal-hand-plan-v2-approval.md)). The book that step 4 chose (issuecomment-8144827853): U1, B3 and C1 on 4h, each with no new trades while BTC is falling, as one book in the hand view. AVAX, LINK, LTC, DOT, TRX and BCH, 2020-07 to 2024-12. BTC only tells whether BTC is falling. One counted trial. Paper research only.

```powershell
# The self-check on synthetic data alone. Opens no data file; can be repeated.
.venv\Scripts\python -m trading_platform_api.research check-coins-read --stage self-check
# 1. Are the files whole? No signal, trade or figure. Post the freeze record's sha256 on #516.
.venv\Scripts\python -m trading_platform_api.research check-coins-read --stage freeze `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00 `
  --rules-sha256 afc613328b758003f6f3b27338f75c028cf89f31ccab56232e4f2017ceca5b0d
# 2. The read, once: the same command with --stage read --freeze-sha256 <as posted>
```

- **It says `PASSED` or `NOT_SHOWN` by itself.** Passed: after 1.5x costs above zero in total, in 4 of 6 coins and in 3 of the 4 years 2021 to 2024, with a score of at least 1.0.
- **Once:** `.all-weather-plan-v2-reads` in the user's home folder keeps that the read began, before the first data file is opened. From then on every read is refused, also after a crash, from another checkout or for another output folder. Do not delete it. The ledger row must name study `all-weather-plan-v2` and candidate `layer-1`; the ledger then refuses it too. It is entered only after the T1 read below is done as well.
- **The self-check comes first in every stage:** the whole way from candles to the report on synthetic data, recounted from its lists, and the refusals.
- **It refuses** every row from 2025 on, every other coin, a changed text or file, and a commit, file or ledger that differs from the freeze record.
- **Output,** in `research-output/all-weather-plan-v2-layer-1`: the freeze record, `check-coins-result.md` and `.json`, two csv tables, and every trade, signal and day packed (`.csv.gz`). Signals left out while BTC was falling are listed too. What was already known about these coins, and how the text was read, stand in the report (`broad_check_coins.KNOWN` and `READINGS`).

## T1 on the six check coins, once (`t1-check-coins-read`, Lane R)

[`t1-check-coins-v1`](data/broad-signal-t1-check-coins.md) ([approval](data/broad-signal-t1-check-coins-approval.md)). T1 on 4h (EMA20 crosses EMA50, buys and sells) with its own exit: the opposite cross, a stop of 2 ATR, or 10 days at the latest. Alone, in the hand view, on AVAX, LINK, LTC, DOT, TRX and BCH, 2020-07 to 2024-12. One counted trial. Paper research only. The way is that of `check-coins-read` above.

```powershell
# The self-check on synthetic data alone. Opens no data file; can be repeated.
.venv\Scripts\python -m trading_platform_api.research t1-check-coins-read --stage self-check
# 1. Are the files whole? No signal, trade or figure. Post the freeze record's sha256 on #516.
.venv\Scripts\python -m trading_platform_api.research t1-check-coins-read --stage freeze `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00 `
  --rules-sha256 afc613328b758003f6f3b27338f75c028cf89f31ccab56232e4f2017ceca5b0d
# 2. The read, once: the same command with --stage read --freeze-sha256 <as posted>
```

- **It says `PASSED` or `NOT_SHOWN` by itself.** All seven lines are needed after 1.5x costs: the four of layer 1, and 2023 with 2024 above zero, still above zero without the five best trades, and no coin with more than half of the total.
- **A mark of its own** beside layer 1's in `.all-weather-plan-v2-reads`: neither read blocks the other, and each is refused a second time. Do not delete it. The ledger row must name study `t1-check-coins-v1` and candidate `t1-4h`.
- **Both programs are frozen from the same commit and ledger,** and both ledger rows are entered only after both reads. A merge or a ledger row between a freeze and its read means a new freeze.
- **BTC only labels** the market type of a trade. No signal is left out while BTC is falling.
- **The last days of 2024:** a signal whose 10-day limit falls outside the data is skipped and counted. The entry time alone decides it, before any cross or stop is looked at.
- **To be read by 2027-01-31.** The text says that T1 is not read on these coins afterwards. The program does not check the date.
- **Output,** in `research-output/t1-check-coins-v1`: the freeze record, `t1-check-coins-result.md` and `.json`, two csv tables, and every trade, signal and day packed (`.csv.gz`).

## Four changed versions of T1 on the old years (`t1-ideas-old-years`, Lane R)

[`t1-ideas-old-years-v1`](data/broad-signal-t1-ideas-old-years.md) with its [addition 1](data/broad-signal-t1-ideas-old-years-addition-1.md) ([approval](data/broad-signal-t1-ideas-old-years-approval.md), for the build only). A search on years already seen, 2020-07 to 2024-12: it proves nothing by itself and is no counted trial. At most three versions come through; they may then ride along in the one read of 2025 to 2026. Paper research only.

- **1a** no new trades while BTC's market is wild. **2a** a time limit of 30 days. **2b** at 10 days a trade that is not ahead is closed; for one ahead the stop moves to the entry price, up to 30 days. **3a** only coins in the upper half by efficiency ratio, beside 1,000 random accounts.

```powershell
# The self-check on synthetic data alone. Opens no data file; can be repeated.
.venv\Scripts\python -m trading_platform_api.research t1-ideas-old-years --stage self-check
# The run. It needs the owner's own yes to this command, recorded on #516.
.venv\Scripts\python -m trading_platform_api.research t1-ideas-old-years --stage run `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00 `
  --rules <the stored binance-usdm-rules.json> `
  --rules-sha256 afc613328b758003f6f3b27338f75c028cf89f31ccab56232e4f2017ceca5b0d `
  --seven-lists <the folder all-weather-plan-v2 of the hand table> `
  --six-lists <the folder t1-check-coins-v1 of the T1 read> `
  --run-approval <address of the owner's yes on #516>
```

- **The first check comes before any version:** T1 is replayed on both groups by the rules of its two earlier runs and compared with their saved lists, every trade, signal, day and figure (+1,163.45 with 759 trades, +494.61 with 692). The two folders are only read, and their reports must have the posted sha256. One difference stops the run and names the field.
- **Two T1 lines are shown.** "T1 as in the earlier run" is for the first check alone: on the seven coins that run took a signal after 2024-12-21 only if an opposite cross followed in time, which uses the future. The "judged T1", every version and every random account settle by the entry time alone whether a signal is too late: 10 days (30 for 2a, 2b and the T1 beside them) must end before 2025. The report shows the trades in which the two T1 lines differ.
- **`INPUT_FAULT`:** a signal admitted that way has no price for its time exit. The run stops before anything is judged.
- **Stage A** on the seven design coins, lines A1 to A6; **stage B** on the six check coins, only for what came through. Rows not run say `NOT RUN`. No version is made by deleting trades: each is a full replay.
- **The random accounts** are fixed in the code: seed 20261229, one stream for each account and replica, the drawing routine and a synthetic example with its draws (`broad_t1_ideas.GENERATOR`).
- **It refuses** every row from 2025 on, a changed text, file or list, and a second run into the same folder.
- **Output,** in `research-output/t1-ideas-old-years-v1`: `t1-ideas-result.md` and `.json`; for each account every trade, signal and day (`.csv.gz`); the decisions of 2b at day 10; and the ranking at each moment and the 1,000 random totals. How the text was read stands in the report (`broad_t1_ideas_study.READINGS`).

## What happened inside winning and losing trades (`trade-anatomy`, Lane R)

[`trade-anatomy-v1`](data/broad-signal-trade-anatomy.md), issue 4 ([approval of the text](data/broad-signal-trade-anatomy-approval.md), [approval to build](data/broad-signal-trade-anatomy-build-approval.md), made-up data only). For every trade of T1 and of the shared book (U1, B3, C1) from 2020-07 to 2024-12 it measures the path between entry and exit. It tests no change, gives no pass word, counts no trial and opens nothing from 2025 on.

```powershell
# The self-check on synthetic data alone. Opens no data file; can be repeated.
.venv\Scripts\python -m trading_platform_api.research trade-anatomy --stage self-check
# The one run. It needs the owner's own yes to this command, recorded on #516. That yes
# names the remaking of the missing all-hours lists and fields.
.venv\Scripts\python -m trading_platform_api.research trade-anatomy --stage run `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00 `
  --rules <the stored binance-usdm-rules.json> `
  --rules-sha256 afc613328b758003f6f3b27338f75c028cf89f31ccab56232e4f2017ceca5b0d `
  --seven-lists <the folder all-weather-plan-v2 of the hand table> `
  --t1-six-lists <the folder t1-check-coins-v1 of the T1 read> `
  --book-six-lists <the folder all-weather-plan-v2-layer-1 of the book's read> `
  --run-approval <address of the owner's yes on #516>
```

- **Eight lists:** T1 and the book, on the seven design and the six check coins, each in the hand view and in the all-hours view with the older sizing. The hand lists are the saved ones. The all-hours lists are made again by the unchanged old programs: on the seven coins no list survives, so they are only an "aggregate-checked reconstruction"; on the six the saved list lacks the entry price, exit price and quantity, which are "reconstructed, not verified".
- **The checks come before any path:** every figure of the old reports by year, coin, market and day, every field of every saved trade, and every result once more from the candles, costs and funding. If one fails, that account and view alone is "not available". Without both T1 accounts in the hand view no direction can advance.
- **It is refused before a price file is opened** if a folder or list is wrong, a text or an old program has changed, or the output folder has a report. If an old list is lost for good, `--go-on-without-lists` runs the others.
- **The values are observed profit:** a price seen at a candle's close is not a sale at that price. Missing rows are never read as "no": each share stands there for certain and with everything that could still fit.
- **The four lines** say whether a later text is worth writing, and nothing more.
- **Output,** in `research-output/trade-anatomy-v1`: `trade-anatomy-result.md` and `.json`, the tables (`anatomy-tables.csv`, `anatomy-hours.csv`), every trade's path and the remade lists (`.csv.gz`). How the text was read stands in the report (`broad_anatomy_report.READINGS`); three readings marked (*) are to be named in the run question.

## Unchanged T1 on 2025 and 2026, once (`t1-new-years`, Lane R)

[`t1-new-years-v1`](data/broad-signal-t1-new-years.md), issue 3 ([approval of the text](data/broad-signal-t1-new-years-approval.md), [approval to build](data/broad-signal-t1-new-years-build-approval.md)), with [readings note 1](data/broad-signal-t1-new-years-readings.md) on missing input ([approval](data/broad-signal-t1-new-years-readings-approval.md)). T1 on 4h exactly as in its two reads on the old years, on 2025-01-01 to 2026-11-30, all 13 coins, in two accounts of 1,000 USDT: seven design coins and six check coins. No changed version rides along, because none came through the old years. One counted trial. Paper research only.

**The approvals so far cover the text, the readings note and the build. The file check, any look at the archive, the freeze and the read each need the owner's own yes to that command.** The file check opens rows of 2025 and 2026 too, though it shows no price.

```powershell
# The self-check on synthetic data alone. Opens no data file; can be repeated.
.venv\Scripts\python -m trading_platform_api.research t1-new-years --stage self-check
# 1. Are the files whole, and could the read begin and end? No price, signal or figure.
#    It shows what is missing in each file and the longest gap; the freeze record keeps that.
.venv\Scripts\python -m trading_platform_api.research t1-new-years --stage files `
  --data <the if1-study data folder> --old-files <its broad-signal-files.json> `
  --approval <address of the owner's yes to this step>
# 2. The freeze record. Opens no candle. Post its sha256 on #516.
.venv\Scripts\python -m trading_platform_api.research t1-new-years --stage freeze `
  --files-sha256 <as step 1 printed> `
  --rules <the stored binance-usdm-rules.json> `
  --rules-sha256 afc613328b758003f6f3b27338f75c028cf89f31ccab56232e4f2017ceca5b0d `
  --approval <address of the owner's yes to this step>
# 3. The text of the owner's yes to the read, saved as a file. It begins with
#    <!-- owner-answer:t1-new-years-v1-read --> and holds the freeze record's sha256.
gh api repos/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/comments/<number> --jq .body > <yes.md>
# 4. The read, once.
.venv\Scripts\python -m trading_platform_api.research t1-new-years --stage read `
  --data <the same folder> --files-sha256 <as in step 2> --rules <as in step 2> `
  --rules-sha256 afc613328b758003f6f3b27338f75c028cf89f31ccab56232e4f2017ceca5b0d `
  --freeze-sha256 <as posted> --approval <address of that yes> --approval-text <yes.md>
```

- **It says one of three words by itself:** `PASSED` (all eight lines hold), `ABOVE_ZERO_NOT_PROVEN` (lines 1, 2, 3 and 7 hold and another fails) or `NOT_SHOWN`. The lines stand in section 3 of the text.
- **What the program checks of a yes:** the address is a comment on #516 and none of the five known ones (the text, the note, their approvals, the approval to build); for the read, the saved text begins with the marker and names this freeze record.
- **What a person must check, because the program cannot,** before each step:
  1. The comment at that address is the owner's own yes, in his words, to this very command, and the saved file is its text.
  2. For the read, that the freeze record's sha256 was posted on #516 before it.
  3. The checkout is the reviewed commit, and one operator works on one computer.
  4. No earlier start exists anywhere: no `t1-4h-new-years.json` in `.broad-signal-sealed-reads` in the home folder of any computer that was used, no result in any output folder, and no result on #516. The mark is kept on one computer only; another computer does not know of it.
- **The word for the funding,** in the file check and the freeze record:
  - `FUNDING_VERIFIED`: a payment stands at every regular time of every file (00:00, 08:00 and 16:00 UTC for an 8-hour file), and none lies in between.
  - `FUNDING_COVERAGE_UNVERIFIED`: a coin was also paid in between. Its file cannot show that every such payment is there. **The way stops before the freeze.** The only way on is step 1 again with `--funding-archive <folder>`, on the owner's own yes. The folder holds, for that coin and the 23 months 2025-01 to 2026-11, Binance's public `<COIN>-fundingRate-<YYYY-MM>.zip` with its `.CHECKSUM` (or the `funding` folder of the signal-runners study with its manifest). The program downloads nothing. It compares times alone, taken at the hour if they are within one second of it, and shows no rate.
  - `FUNDING_MATCHES_THE_ARCHIVE`: every such coin has exactly the archive's payment times. The archive is a second publication of the same exchange, not an independent source.
  - `FUNDING_REFUSED`: a file is faulty.
- **Missing candles** within the 1% stop nothing, but they can favour T1, as a stop cannot be seen in a candle that is not there. The report then says under its word how many were missing.
- **The mark** `t1-4h-new-years.json` has three states. Never delete or edit it.
  - `opened`: a read began, or broke off. Nothing was saved or shown. It is written after the files' hashes were compared and before the first row is worked through. A repeat is possible under the same freeze record only, with a new yes at a new address. Every start is kept in the mark and listed in the report. **After a start that broke off: stop, send the mark's text, and ask.**
  - `used`: written before the first list is saved. The read is used up for good, also if it then breaks off. Lists that are whole are kept, missing ones are named, nothing is repeated.
  - `read`: done, with the report's sha256.
- **Refused before the read begins, so nothing is used up:** a missing or changed file, other rows before 2025 than in the two old reads, a formula or BTC label not known on the first day, no price for the end of the last possible trade, a file that does not match the hash in its own header, over 1% of the window's candles missing, a regular funding time without its payment, payments in between that the archive does not confirm, a changed text, commit, ledger or freeze record, and any date after 2027-02-28 (Colombo).
- **The last entry** is on 2026-11-20, 16:15 UTC. The entry time alone decides that; no later cross, stop or price lets a later signal in. Rows from 2026-12-01 on only pass through the hash of the file as bytes: none is read, used or shown.
- **Between the freeze and the read the checkout and the ledger stay as they are;** another commit or a new ledger row needs a new freeze. The ledger row (study `t1-new-years-v1`, candidate `t1-4h`) is entered only after the read, and then refuses every other one.
- **Output,** in `research-output/t1-new-years-v1`: the file check, the freeze record, `t1-new-years-result.md` and `.json`, and for each account every trade, signal and day (`.csv.gz`). How the text was read stands in the report (`broad_t1_new_years.READINGS`).

## T1 with a 10-day against a 30-day limit on paper (`t1-paper`, Lane R)

[`t1-10-against-30-paper-v1`](data/broad-signal-t1-paper.md), issue 3 ([approval of the text](data/broad-signal-t1-paper-approval.md), [approval to build](data/broad-signal-t1-paper-build-approval.md)), with [readings note 1](data/broad-signal-t1-paper-readings.md), issue 3 ([approval](data/broad-signal-t1-paper-readings-approval.md)). T1 on 4h, unchanged, on two separate paper accounts of 1,000 USDT with the seven design coins: one ends a trade after 10 days at the latest, the other after 30. New days only, for 24 months. One counted trial. It is simulated: no order path, no key, nothing passed, no advice. It changes nothing in the running paper record `hand-paper-record-v1`.

**Approved so far: the text, the readings note, and the build on synthetic data.** The check on the old years, the freeze and the start each need the owner's own yes.

```powershell
# The self-check on synthetic data alone. Opens no data file; can be repeated.
.venv\Scripts\python -m trading_platform_api.research t1-paper --stage self-check
# The comment with the owner's yes to a step, saved whole. Every step below needs its own.
gh api repos/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/comments/<number> > <yes.json>
# Does it count as the closed old-years study did? Prints "same", or where not. No figure.
.venv\Scripts\python -m trading_platform_api.research t1-paper --stage old-years `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00 `
  --rules <the stored binance-usdm-rules.json> `
  --rules-sha256 afc613328b758003f6f3b27338f75c028cf89f31ccab56232e4f2017ceca5b0d `
  --old-lists <the folder t1-ideas-old-years-v1 of the closed study> --yes <yes.json>
# 1. The freeze record. Opens no candle. Post its sha256 on #516.
.venv\Scripts\python -m trading_platform_api.research t1-paper --stage freeze `
  --rules <as above> --rules-sha256 <as above> --yes <yes.json>
# 2. The start record, before S. Post S, E and its sha256 on #516 before S.
.venv\Scripts\python -m trading_platform_api.research t1-paper --stage start `
  --freeze-sha256 <as posted> --warm-up <the running paper record's folder> --yes <yes.json>
# 3. Every day, after the running record's own step. One line, and status.json.
.venv\Scripts\python -m trading_platform_api.research t1-paper --stage day --start-sha256 <as posted>
# 4. Once after 12 months, for information; and once when a daily run says DECIDED.
.venv\Scripts\python -m trading_platform_api.research t1-paper --stage report --start-sha256 <as posted> --yes <yes.json>
.venv\Scripts\python -m trading_platform_api.research t1-paper --stage judge --start-sha256 <as posted> --yes <yes.json>
# Only if it happens: a coin that Binance took off for good, or the owner ends the record.
.venv\Scripts\python -m trading_platform_api.research t1-paper --stage gone --coin <COIN> `
  --ended "<YYYY-MM-DD HH:MM, UTC>" --start-sha256 <as posted> --yes <yes.json>
.venv\Scripts\python -m trading_platform_api.research t1-paper --stage discontinue --start-sha256 <as posted> --yes <yes.json>
```

- **It says one of four words by itself:** `LONGER_BETTER`, `AHEAD_NOT_PROVEN`, `NOT_SHOWN` or `NOT_JUDGED`, by the seven lines and the fixed order in section 5 of the text.
- **What a yes must look like:** the comment on #516 begins with `<!-- owner-answer:t1-10-against-30-paper-v1-<stage> -->`. It names: for `old-years` the sha256 of the old result, for `start` that of the freeze record, for `discontinue`, `report` and `judge` that of the start record, for `gone` the coin and the time as given to the command. **That the words are the owner's, and that each sha256 was posted in time, a person checks.** The program cannot.
- **Its own checkout.** The record runs from a second checkout at the frozen commit, for the whole 24 months, and refuses any other commit. The main folder can be updated freely.
- **S** is the first 00:00 UTC after the time of the comment with the yes to the start, and not before 2027-01-01. **E** is 24 calendar months later. If S has begun before `start` ran, a new yes is needed.
- **The daily step** asks Binance for what is missing (about 28 requests a day, no key) and writes new files under `runs/`, one for each round of questions. For the payment lists see below; they add requests. Every page of an answer is kept with the time at which it was received, so a run that goes on over 00:00 UTC counts each answer for its own date. Nothing that is stored is ever changed. Both accounts are then replayed from S, so a missed day changes nothing: the next run fetches it. **Do not leave it off for four weeks or more:** what was not received by the date of a check cannot be used for it, and the word can become `NOT_JUDGED`.
- **Checking days.** A safety stop is provisional until its checking day, 30 days after it; the last checking day is 30 days after the last day before E. After a stop only an account that hit it is closed; the other is valued at the end of that day. Every daily step asks for every missing row by itself, and the daily line names both days as soon as they are known; a stop that a late candle reveals can leave less than a day. **If any candle or payment is missing at the exchange, the computer must run on that UTC date** (in Colombo 05:30 to 05:30 the next day) and the fetch must succeed: only an answer of that very date counts. If the line says that a fetch failed, or if a run began before 05:30 Colombo on that day and went on after it, run the step again before the date ends: an answer from before 00:00 UTC does not count for the new date. Without that answer the word is `NOT_JUDGED` for good. **The same holds for a gap in the warm-up, and if a coin was paid between the regular times** (it then stands under `payments_not_verified`): for such a payment the archive must answer on that very date. If no row is missing and no coin was paid between the regular times, the stored rows are enough. If the check still shows an end, the first run after the date writes `DECIDED`; from there on nothing is fetched. If a late row took the stop away, the record goes on.
- **A payment that Binance publishes late.** A payment between the regular times leaves no hole that can be seen. So the daily step asks for Binance's whole list of payments again, from the warm-up on, for every coin: every four weeks, on every day it runs while a stop waits for its check, and on every checking day. A payment found so is a late row with its own time of receipt. This adds 3 requests a coin at first and 5 at the end of the record, so 21 to 35 for all seven coins, with the pauses of the project's own fetch. If a list cannot be had, the line names the coin, unless a later round of the same run asked other coins only (then it stands in `runs/`); the next run asks again if a list is still due. **On a checking day a missing list changes no word by itself** (part A4), but a payment that was published late can then be missing. The report names the coin and its last complete list, if one can be shown, and says plainly if none can be shown after the deciding day.
- **`gone`** asks Binance once more. It refuses if a later candle exists, or while a gap up to the given end time is open: two answers 24 hours apart settle it. **A coin's end must be entered before the next checking day is over** (UTC), or it does not count for that check.
- **What Binance answers for a coin after its end is not in its documents.** The record goes on asking for all seven coins, traded or not. If Binance gives the old candles and an empty answer after them, the end can be entered. If it refuses the question, that is no "not there": the end can be entered only if no gap up to it is open: every candle and payment is stored, or was twice "not there", 24 hours apart. Otherwise `gone` says `OPEN_GAP`, the daily line says `BEHIND` and "fetch failed" for the coin, and the word on the next checking day is `NOT_JUDGED` if the day that is checked lies after the end. **So when Binance announces the end of one of the seven coins, run the daily step once more on that day, at least one hour after the end time,** and see that the line names no failed fetch. If Binance goes on giving candles after the end, `gone` says `NOT_GONE`. In these cases stop and ask; do not work around it.
- **Open payments.** If a regular payment is missing, or a coin was paid between the regular times, the daily step also asks Binance's public archive (`data.binance.vision`, `<COIN>-fundingRate-<YYYY-MM>.zip` and its `.CHECKSUM`) for that coin: once when the month is over, to show it, and again on a checking day, which alone counts. Only times are compared. Until the record is decided the line says that a stop is not excluded. Binance publishes a month on the first Monday of the next one, so for a deciding day in the first eight days of a month the file can be too late: then the word is `NOT_JUDGED`. The daily step reaches two hosts and no other: `fapi.binance.com` and `data.binance.vision`.

### The record's folder and the status file (for the nightly backup and the daily check)

The folder is `research-data/t1-10-against-30-paper`. It holds `freeze.json`, `start.json`, `runs/000000.json.gz`, `runs/000001.json.gz` and so on, `status.json` and `record.lock`. **`freeze.json`, `start.json` and all of `runs/` must be backed up:** the rows with their times of receipt cannot be made again. `status.json` is written anew by every run; `record.lock` need not be kept. Reports go to `research-output/t1-10-against-30-paper-v1`.

`status.json` is one JSON object. Times are UTC, `YYYY-MM-DDTHH:MM:SSZ`; days are `YYYY-MM-DD`.

| Field | Value |
|---|---|
| `record_id` | `t1-10-against-30-paper-v1` |
| `label` | text: simulated, nothing passed, no advice |
| `status` | `WAITING_FOR_START`; `RECORDING`; `BEHIND` (an open gap or a failed fetch holds it up); `STOPPED_PROVISIONAL` (a safety stop waits for its check); `ENDED` (E has passed, its check is still to come); `DECIDED` (`judge` can run); `DISCONTINUED` |
| `ran_at`, `start`, `end` | time of this run, S and E |
| `complete_to` | the day end up to which both accounts are reckoned, or null |
| `fetch_failed` | list of coins whose question for missing rows failed in this run |
| `missing_rows` | number of rows missing up to `complete_to` |
| `payments_not_verified` | list of `{"coin", "payments_missing", "archive"}`; `archive` is `the same times`, `other times` or `months without an answer`. Not empty: a stop is not excluded |
| `archive_refused` | object: which archive file gave no answer in this run, and why; the daily line says it too |
| `payment_list_failed` | list of coins whose whole list of payments could not be had in the last such round of this run; earlier rounds stand in `runs/` |
| `changed_rows` | number of rows that Binance changed later; not used |
| `coins_gone` | list of coins |
| `open_trades` | `{"10 days": n, "30 days": n}`, or null |
| `safety_stop` | null, or `{"day", "accounts", "checked_on"}` |
| `checking_days` | list of UTC days on which the step must run if a row is missing (warm-up included) or a coin was paid between the regular times |
| `decided` | null, or `{"day", "by"}` |
| `result_usdt` | only if the owner chose money figures before the freeze: `{"10 days": "0.00", "30 days": "0.00"}` |

A `ran_at` older than about 26 hours means that the step did not run. The daily check says so if it gets the folder: `daily-check --t1-paper-data <folder>`. It shows the record's own daily line, reads the status file only, and reports a problem when the step did not run, when the record is `BEHIND`, or when a file is missing or cannot be read. The place is a setting of the operator, because the record has its own checkout. The backup's setting is `--t1-10-against-30-paper` ([backup](../operations/windows-docker-local-backup.md)). How the text was read stands in every report (`broad_t1_paper.READINGS`).

## Three order-flow strategies on paper (`order-flow-paper-v1`, Lane R)

[`order-flow-paper-v1`](data/order-flow-paper-v1.md), issue 3 ([approval of the rules](data/order-flow-paper-v1-approval.md), [approval to build](data/order-flow-paper-v1-build-approval.md), made-up data only). OF1, OF2 and OF3 on BTC and ETH, live market, new days only. A record without a verdict: no pass word, no counted trial, no order, no key.

**The rules are written once** and used by the live program and by the daily check, so a difference between the two can only come from different messages:

| Module in `research/` | What it does |
|---|---|
| `flow_paper_events.py`, `flow_paper_feed.py` | the recorder's raw messages of one coin as one ordered list of events; every lost number is a gap |
| `flow_paper_book.py` | the book as far as it is known, the 0.10% band, the price of a size |
| `flow_paper_rules.py` | minutes, OF1 to OF3 on both sides, the order-flow flags |
| `flow_paper_trades.py` | entries at 2, 30, 60 and 120 seconds, the close and the wide stop, size, costs, ends |
| `flow_paper_engine.py` | takes one event at a time and answers with facts; saves and loads its whole state |

They read no clock, no file and no network, and never see a later event.

### The daily check and the commands (`order-flow-paper`)

```powershell
# The self-check on made-up data alone. Opens no market file; can be repeated.
.venv\Scripts\python -m trading_platform_api.research order-flow-paper --stage self-check
# 1. Once: is the 0.10% band known at 1,296 of 1,440 minute ends? If not, OF3 does not start.
.venv\Scripts\python -m trading_platform_api.research order-flow-paper --stage band-check --raw <raw copy> --yes <yes.json>
# 2. The 14 days with counts only. After a technical fault again, with --fault "<what broke>" and the same yes.
.venv\Scripts\python -m trading_platform_api.research order-flow-paper --stage rehearsal --yes <yes.json>
# 3. Opens no market file. Post the printed sha256 on #516.
.venv\Scripts\python -m trading_platform_api.research order-flow-paper --stage freeze --yes <yes.json>
# 4. Before S. Post S, E and the printed sha256 on #516 before S.
.venv\Scripts\python -m trading_platform_api.research order-flow-paper --stage start --freeze-sha256 <as posted> --yes <yes.json>
# 5. Every day, after the raw files are copied; in the rehearsal and in the record.
#    In the record it then looks after the repairs and, at the end, the final table.
.venv\Scripts\python -m trading_platform_api.research order-flow-paper --stage day --raw <raw copy> --start-sha256 <as printed>
# Only if the owner ends the record early.
.venv\Scripts\python -m trading_platform_api.research order-flow-paper --stage stop --start-sha256 <as printed> --yes <yes.json>
```

- **Each step but `day` needs the owner's own yes:** a comment on #516, saved whole with `gh api`, that begins with `<!-- owner-answer:order-flow-paper-v1-<stage> -->`. It must name: for `freeze` `order-flow-paper-v1`; for `start` the sha256 of the freeze record, the words "daily public files", and **exactly one of "repairs are tried, always" or "no repairs"**, for the whole record; for `stop` the sha256 of the start record. That the words are the owner's, a person checks.
- **The freeze refuses** without the band check, the 14 checked days of the rehearsal, and the same rule files as in both. [Readings note 1](data/order-flow-paper-v1-readings-note-1.md) and [its approval](data/order-flow-paper-v1-readings-note-1-approval.md) are pinned beside the text.
- **Protected days** (raw days 14 to 23 December 2026 and 4 to 10 January 2027, the pilot's free days) are never opened, also not as the two days before a start. The start moves to the next free day.
- **The check itself asks the network for nothing.** It reads the local copy of the recorder's raw days, each file checked by sha256, and the live program's `exchange/<day>.json` (order rules, payments, 4h candles, BTC's close); it waits if that file, or a regular payment in it, is missing. A 4h candle that the exchange did not give is marked there; OF2 is then silent until it comes, or until 900 candles stand after it. **The live program must run on the day before the first day,** or the time until it has asked for the exchange's order rules is a data gap without signals. A missing or damaged raw file stops it; if it is lost for good, `--lost <name>` makes its hours a named data fault. It carries its state from day to day, does every archived day that is due, and stops at the first that is not there yet.
- **A day's folder never changes:** `check/<day>/` holds the facts (`rows.jsonl`), the minute figures, the trades and book states around every signal, entry and end, the state, the accounts, once a month the comparison (`month.json`), and `manifest.json` with the sha256 of each, of the raw files and of the day before. **It must be backed up; it is the record.** A repair has its own folder `check/repair-...`, the final table `check/final-table/`. `check/now.json` is what the desk reads, and is made anew each time.
- **Repairs, if the owner chose them,** are the only download of this program: Binance's daily file of grouped trades of the lost day with its checksum (`data.binance.vision`, no key). The first sound file is read once and that answer is final. Not published yet, damaged or no network: no attempt, the accounts wait, and `check/repair-looks.jsonl` says why. "There is no such file" after 7 whole days, or trades that do not join: the accounts end at the lost stretch.
- **`check/keep-raw.json` lists the raw days that nobody may delete yet,** because a repair needs the recorder's own book. If they are gone, the repair waits until they are restored from the backup.
- **How the text is read** stands in `flow_paper_readings.READINGS`, and later in the freeze record.

## T1, R2 and T3 on paper at every hour (`all-hours-paper-record-v1`, Lane R)

[`all-hours-paper-record-v1`](data/broad-signal-all-hours.md), issue 3 ([approval of the rules](data/broad-signal-all-hours-approval.md), [approval to build](data/broad-signal-all-hours-build-approval.md), made-up data only), with [readings note 1](data/broad-signal-all-hours-readings.md) ([approval](data/broad-signal-all-hours-readings-approval.md)) and its [addition 1](data/broad-signal-all-hours-readings-addition-1.md) ([approval](data/broad-signal-all-hours-readings-addition-1-approval.md); it wins over the note). The three strategies of `hand-paper-record-v1` on the same seven coins, new days only, for 24 months. **A record without a verdict:** no pass word, no counted trial, no order, no key, no advice. It changes nothing in a running record, and nothing in it may be used to change or judge one.

| Account of 1,000 USDT | Holds | Hours |
|---|---|---|
| A | T1, R2 and T3 as one group | all |
| B | the same | his hours, exactly as in the running record |
| C | T1 alone, 10-day limit | all |
| D | T1 alone, 30-day limit | all |

**Built: the accounts and their comparison; the fetch, the rounds, the time marks, the freeze, the start and the stop; the filter for hidden results.** The API, the messages and the service lines stand below, under "On the desk and the phone". Nothing is run, frozen or started; each needs the owner's own yes.

- **`all_hours_paper.py`:** `state_of` counts all four accounts again from the start S up to a finished 15m candle. It reads no file, no clock and no network. Size, costs, funding and stops are those of `broad_hand.HandView`, and with his hours it gives the same trades and the same reasons (a test compares them). New are the clock, the last entry before the end E (in C and D 30 days before it, for both), "no new trades" after a day's end at zero or below, the 75% mark as a warning, and the flag "above the owner's own money". What is still open at E is `unresolved` and never counted as zero.
- **`all_hours_compare.py`:** `rows_of` puts every signal in one row of A against B, books results by the trade's exit, and refuses if an account does not add up. `more_less` compares D with C signal by signal. `windows` gives the UTC months; after an account takes no new trades, `parts` splits the signals by their close, and a trade keeps its part with its whole result.
- **`all_hours_data.py`:** the record's own journal and its fetch. Every step is one line of `days/<UTC day>.jsonl`, on disk before the next step; a line is only added and names the sha256 of the one before, back to the start record. A day that is over is packed. The record asks Binance's public `klines` (15m, 1h), `fundingRate`, `fundingInfo` (the hours between payments) and `time` itself, only for what it does not hold. A payment more than one second beside its full hour is not used and not moved: its regular time stays open and is named. A candle that is missing is asked for again for 7 days; one that comes after them is logged and not used. A coin that is taken off the exchange keeps its last known price; its open trades are unresolved at E.
- **`all_hours_rounds.py`:** two rounds an hour. A round saves new signals from the rules alone, with "about" figures, then their marks (in time, late, rebuilt, unknown), then the figures each rule looked at, and then counts all four accounts again from S. The accounts' exact answers come in the round after the entry candle, about 31 minutes after the close. A mark is written once. If a late candle changes an answer, the new one counts and the first one stays beside it. On two made-up years a round took about 20 seconds and 640 MB.
- **`all_hours_record.py`:** freeze, start, stop, and the program that runs all day (`python -m trading_platform_api.research.all_hours_record`, for a service of its own). It does nothing unless `TRADING_PLATFORM_ALL_HOURS_PAPER=enabled` and its folder holds the start record. It proves its code by one hash over the research package and the five files outside it that it uses, because an image holds no git: after the freeze it runs from the image built at the frozen commit, and any other code is refused. `status.json` is for the daily check and holds no figure in USDT and no number of trades or signals; if the program refuses to go on it says `REFUSED` and why, and `ran_at` no longer moves.
- **`all_hours_counted.py`:** after each round the program writes all it knows into `counted.json.gz`, so that the API counts nothing again. The file is unfiltered.
- **`all_hours_shown.py`:** the one way from that file to a screen, a list or a message. While a trade of the running record is open without the owner's note, every account's answer in that coin from its entry on reads "after your note", and so do the figures of later signals there and every total that could give the trade away. What is hidden follows from public facts alone (the coin, the entry, the signals heard), so nothing changes on the screen when the hidden trade rises, falls, ends or is followed by another; a test compares every byte. No number of held-back trades is given.

| Step, each with its own yes on #516 | Command, from the repository's folder |
|---|---|
| Freeze (opens no price) | `python -m trading_platform_api.research all-hours-paper --stage freeze --yes <comment.json> --hand-freeze-sha256 <of the running record>` |
| Start, before the midnight S | `… --stage start --yes <comment.json> --freeze-sha256 <as posted>`; copies the 150 days before S once |
| Stop early | `… --stage stop --yes <comment.json> --start-sha256 <as posted>`; what was taken stays |

The comment for a step begins with `<!-- owner-answer:all-hours-paper-record-v1-freeze -->` (or `-start`, `-stop`) and names the sha256 that the command is given.

- **How the texts are read** where they leave a point open stands in `all_hours_paper.READINGS` (twelve points, each with the sentence it makes exact). The owner sees them with the freeze question.
- **The difference between A and B is not the profit of the night trades.** "Displaced by a night trade" is said only where A's own reason and the trades it held at that moment show it.
- **Holds, costs and the exchange's minimums** come from the running record's freeze record, for all 24 months.

### On the desk and the phone (`all-hours-paper-record-v1`, Lane E)

Built on made-up data only, **off by default**. The freeze, the start, the switch-on of the messages and the first run each need their own yes.

- **Service:** `all-hours-paper` in `compose.yaml` (Compose profile `all-hours-paper`, not in the normal stack). It does nothing until `TRADING_PLATFORM_ALL_HOURS_PAPER=enabled` **and** its folder holds the start record. Folder: `TRADING_PLATFORM_ALL_HOURS_PAPER_HOST_DIR` (`research-data/all-hours-paper-record-v1`); the image's user has to be able to write there. Build its image once, from the commit of the freeze record, and start it with `--no-build`: any other code is refused.
- **API** (local research mode, reads only): `GET /api/research/all-hours-paper-record` gives `status`, `program` (last run, last and next round, `stands_still` after 45 minutes without a run), `head`, `accounts`, `months`, `d_less_c` and the `signals` of the last 45 days; `GET /api/research/all-hours-paper-record/signals?month=2027-03` gives those of one month. It looks for the folder under the Futures research root. `status` is the program's own (`NOT_STARTED`, `RECORDING`, `ENDED`, …), or `NOT_COUNTED`, `UNREADABLE`, or `NOT_CHECKED`: until the API has checked the running record once after its start, it is not known which trades wait for a note, and no figure is served.
- **Hidden results:** everything goes through `research/all_hours_shown.py` with the running record's open trades without a note, from the API's newest check. If the notes cannot be read, every open trade counts. At the hours at which the Paper record page's own check stands still, a second one runs while this record is on. `counted.json.gz` is never served or logged, and an error is told by its type alone.
- **Four times a signal** (`times`), never mixed: saved by the program; first given to the desk (`all-hours-on-desk.jsonl` beside the owner's notes, only added to); accepted by Telegram (`telegram_known` false: the database did not answer); seen by him before the entry, from his own note alone (`YES`, `NO`, `NOT_KNOWN`). `months` counts them too.
- **Messages:** `all-hours` in `TELEGRAM_SIGNAL_LISTS`, only together with `paper`. **One message a signal for both records:** NEW once, also at night; one answer that says what each record did, and why; one ENDED for each different exit time. A message waits for the other record: an answer until 25 minutes after the planned entry, an end until 75 minutes after the exit. What is still missing is named, and comes later by itself. If a recount turns "taken" into "not taken" or back, one CORRECTION follows.
  - A message that must be held back is remembered without its text, and stands in no list, count or evening message. When it may go out later it begins with "Held back until it could be shown". No end is told in a coin in which a paper trade waits for a note.
  - What was worked out more than 24 hours late comes as one message with the number of signals.
  - `TELEGRAM_NOT_TAKEN` counts only for signals that every account can be seen to have left out.
- **For the live result** (worked out by the screen, never saved): an account's open trade that may be shown has `costs_usdt` and `time_limit_at`; `head.counted_to` says how far the record has looked. A trade that is held back has no figure, only its coin in `head.held_back_coins`.
- **07:40 daily check:** one line once the start record is there (`--all-hours-data`), from `status.json` alone: a program that refuses, fails or has not run for 45 minutes is a fault. **Nightly record files backup:** `--all-hours-paper-record-v1 <folder>`, from the start on.

## Broad signal study: two downloads and Binance's minimums (`broad-extra`, Lane R)

Two approved free downloads for the seven design coins, each into a new folder, every file checked against its `.CHECKSUM`, and a stop at 500 MB each. No key, no check coin, nothing from 2025 on. A stopped download goes on with the same command.

```powershell
# perpetual candles with taker-buy volume, 15m and 1h, 2020-06 to 2024-12 (for U3 and U5)
.venv\Scripts\python -m trading_platform_api.research broad-extra --stage fetch-perp
# spot candles with taker-buy volume, 1h, 2020-07 to 2024-12 (for U5)
.venv\Scripts\python -m trading_platform_api.research broad-extra --stage fetch-spot
# counts only: do the prices agree with the study's own candles?
.venv\Scripts\python -m trading_platform_api.research broad-extra --stage compare `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00
# Binance's minimum order values and quantity steps, once, stored with the date
.venv\Scripts\python -m trading_platform_api.research broad-extra --stage rules
```

- **Folders:** `research-data/broad-perp-taker` and `research-data/broad-spot` (`--perp`, `--spot`). The if1-study folder is only read.
- **A few differing candles** are left out, not the whole set (`owner-answer:broad-taker-few-candles`): a candle whose price or volume differs has no taker-buy value. The set is refused if over 0.1% of a coin's candles on one timeframe have other prices, or over 1% are missing. The report lists them by date.
- **The operator's downloads of 2026-12-27:** perpetual 762 files, 63.5 MB; spot 377 files, 14.2 MB. Their hashes are in the command for the full run below.
- **Exit 0:** done. **1:** compare found something that makes the data unusable, and names it. **2:** refused.

## Broad signal study: the count for F2 (`broad-f2-count`, Lane R)

Of the daily 14:00 moments at which the 28-day condition holds, the share at which F2's funding condition holds too, buys and sells apart (asked for in issuecomment-8120727303). Counts only, no outcome; to be read before part 2 runs. Above half, F2 is a near twin of the 28-day rule by the library's own definition. It needs neither download and takes about a minute.

```powershell
.venv\Scripts\python -m trading_platform_api.research broad-f2-count `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00
```

**`WRONG_LIBRARY` on Windows.** `.gitattributes` now keeps the approved texts with LF line endings. Files that an older checkout already changed are put right once, after the pull:

```powershell
Remove-Item docs\research\data\broad-signal-*.md
git checkout -- docs/research/data
```

## Broad signal study: the full run (after the owner's yes to it)

```powershell
.venv\Scripts\python -m trading_platform_api.research broad-study --parts all `
  --run-approval <address of the owner's yes on #516> `
  --data <the if1-study data folder> --files <its broad-signal-files.json> `
  --files-sha256 6aad24169a4293a8a6bf5568bb374c659e20effd8c1e71d310da3b01fe891d00 `
  --perp-sha256 7defff146dc5a5e53869e9521e878ad730990b4b9eba6dcb905ccd8adf37492b `
  --spot-sha256 d0284e1935479880b08933e6054bdf87dc6c146ecf76bff453265fbd798a52fa `
  --rules-sha256 afc613328b758003f6f3b27338f75c028cf89f31ccab56232e4f2017ceca5b0d `
  --out research-output/broad-signal-study-v1-full
```

`--rules` defaults to `research-output/broad-signal-study-v1/binance-usdm-rules.json`, `--perp` and `--spot` to the download folders. A folder of its own for `--out` keeps the first run's files.

**Only the family books,** when the other rows exist already: the same command with `--books-only`, and a folder of its own, `--out research-output/broad-signal-study-v1-books`. Their rows are the same as in a whole run.

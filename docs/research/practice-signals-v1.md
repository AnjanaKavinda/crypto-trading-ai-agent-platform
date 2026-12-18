# Practice signals: `practice-signals-v1`

**Status: for review before merge.** Basis: [`owner-answer:beginner-signals-design`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7831896876).

Practice signals are rule-defined setups tracked live. **They are not validated and not evidence of an edge.** Every payload for S1 to S3 is labelled "Practice — not validated". They are kept apart from the research-signal engine, its gate and the trial ledger. There is no order path, no exchange key and no account access; live trading stays disabled.

**The rules are fixed for this version.** Any change to a number or rule below is a new version with its own signals and its own track record. No number here was fitted to data: they are my starting choices, for the reviewer to accept or change.

## 1. Data

- **Coins (USD-M perpetuals):** BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, XRPUSDT, DOGEUSDT, ADAUSDT, LINKUSDT, AVAXUSDT, XAUUSDT.
- **Source:** Binance's public, keyless `GET /fapi/v1/klines` (1m, 15m, 1h, 4h, 1d) and `GET /fapi/v1/exchangeInfo` (price tick size). Nothing else is read.
- **Order flow:** every kline carries the volume bought by takers. `delta = 2 × taker-buy volume − volume`, and `delta share = delta ÷ volume` (−1 to +1).
- **No trade-level or order-book data is used, for any coin.** Stacked imbalances need trade-level data, which is not available live for all ten coins, so **S3 is absorption only**. The design text also mentions a stacked zone; that part is not in v1.
- **Closed candles only.** Candles must be complete, in order and without a gap, or that coin and timeframe is not evaluated.

## 2. When it runs

- A setup timeframe (15m, 1h, 4h) is evaluated once, after its candle closes, on the newest closed candle.
- A close that cannot be evaluated within 10 minutes (the computer slept, the data was not ready) is recorded as missed. **It is never evaluated late**, so no signal is created with hindsight.
- Tracking of open signals is not affected by downtime: it is computed from the public 1m candles when the engine runs again.

## 3. Levels

All levels belong to the UTC day and week of the **setup candle's open** (S1: the aggression candle's open).

| Level | How it is computed |
|---|---|
| Prior-day high, low | highest high and lowest low of the previous UTC day's 1m candles (all 1,440 needed) |
| Prior-day POC, VAH, VAL | volume profile of the same 1m candles |
| 48-hour high, low | highest high and lowest low of the 192 closed 15m candles before the setup candle opens |
| Prior-week high, low, POC, VAH, VAL | the previous UTC week (Monday to Sunday), from its 672 15m candles. Used only as a second level and as a target |

**Volume profile.** Price rows have a fixed size: the largest 1, 2 or 5 × 10^k that is at most 0.02% of the period's last close. Each candle's volume is split evenly over every row its low-to-high range touches.
- **POC:** the middle of the row with the most volume (a tie takes the lower row).
- **Value area:** starts at the POC row and adds the larger of the two neighbouring rows, one at a time (a tie takes the upper), until it holds at least 70% of the volume. **VAH** is its top edge, **VAL** its bottom edge.

## 4. Setups

Written for a **long**; a short is the exact mirror image (highs for lows, selling for buying). `ATR` is Wilder's 14-candle average true range and `base volume` the mean volume of 20 candles, both ending just before the setup candle (for S1, just before the **aggression** candle). The history read is always the timeframe's last 200 closed candles, so the ATR is reproducible. `L` is the level.

**Common to all three:** the candle before the setup candle closed above `L`.

### S1 Failed aggression at a level (two candles; the five prior-day levels)
1. **Aggression candle:** its low is at most 0.10 ATR above `L` and at most 0.5 ATR below it; delta share ≤ −0.20; volume ≥ 1.5 × base volume.
2. **Failure, on the very next candle:** its low is not below the aggression candle's low; it closes above `L` and above the middle of the aggression candle; its delta is above zero.

### S2 Sweep and reclaim (one candle; prior-day low or 48-hour low)
Its low is below `L`, by at most 1.0 ATR, and it closes back above `L`.

### S3 Absorption at a level (one candle; the five prior-day levels)
Its low is at most 0.10 ATR above `L` and at most 0.5 ATR below it; volume ≥ 2.0 × base volume; delta share ≤ −0.10; its whole range is at most 0.75 ATR; it closes at or above `L`.

**Several levels fit:** the one closest to the candle's low is used (S1: the aggression candle's low). **One at a time:** while a signal is open, no second one is created for the same coin, timeframe, setup and direction.

### S4 EMA cross on gold
The existing `ema-cross-1d` v1 signal on the XAUUSDT perpetual, read from the research-signal store and shown alongside, unchanged, while it is at FORWARD_TESTING. Label: "Forward testing". Nothing here computes, scores or alters it.
- **No stars:** it has no level or order-flow part, so scoring it on these five parts would mislead. It is shown whatever the minimum-star filter is.
- **Decisions on S4** stay in the existing "Record my decision" flow.

## 5. The plan

| Part | Rule (long) |
|---|---|
| Entry | a buy at the highest high of the setup's candles; it counts only when price reaches it |
| Stop | the lowest low of the setup's candles minus 0.10 ATR, rounded down to the price tick |
| Target | the nearest level in section 3, above entry, that gives a reward-to-risk of at least 1.5 and at most 5. Nearer levels are listed as "in the way". If there is none, there is no signal |
| Cancelled before entry | a candle of the signal's timeframe closes more than 0.10 ATR below `L`; or price touches the stop first; or 4 candles of the timeframe pass without entry (15m: 1 hour, 1h: 4 hours, 4h: 16 hours); or price opens beyond the target |
| Time exit | 24 candles of the timeframe after entry (15m: 6 hours, 1h: 1 day, 4h: 4 days) |

`reward-to-risk = |target − entry| ÷ |entry − stop|`, before costs.

## 6. Cost rule

**A signal exists only if the round-trip cost is at most 10% of the risk:** `round-trip cost % ÷ stop distance % ≤ 10%`.

| Coins | Fee a side | Slippage a side | Round trip | Smallest stop distance allowed |
|---|---|---|---|---|
| BTCUSDT, ETHUSDT | 0.05% | 0.03% | 0.16% | 1.6% |
| the other eight | 0.05% | 0.05% | 0.20% | 2.0% |

These are the costs used in the recent futures studies (taker both sides). For XAUUSDT they are an assumption. Stops are never widened to pass.

## 7. Strength: points, then stars

| Part | Points | Given when |
|---|---|---|
| Level | 2 | 1 for the setup's level. 1 more when a prior-week level lies within 0.25 ATR of it (a level at exactly the same price does not count: it is the same extreme) |
| Order flow | 2 | see below |
| Trend (4h / 1D) | 1 | the 4h trend points in the signal's direction and the 1D trend does not point against it |
| Costs | 1 | cost is at most 10% of risk |
| Event risk | 1 | the event calendar lists no high-impact event in the next 12 hours. If the calendar does not cover those hours, no point |

**Order flow, one point each:**

| Setup | First point | Second point |
|---|---|---|
| S1 | aggression delta share ≤ −0.30 and volume ≥ 2.0 × base | the next candle's delta share ≥ +0.10 |
| S2 | volume ≥ 1.5 × base | delta share ≥ +0.05 |
| S3 | volume ≥ 3.0 × base | delta share ≤ −0.20 |

**Trend:** on the last 500 closed candles (all of them for a newer coin), up when the close is above EMA50 and EMA20 is above EMA50; down when both are below; otherwise flat. A timeframe with too little history gives no point.

**Points to stars:** 7 → ★5, 6 → ★4, 5 → ★3, 4 → ★2, 3 or fewer → ★1. The design shows 6 of 7 points as ★4.

Stars count quality checks. **They are not a win chance.**

## 8. States and outcome

`ACTIVE` (waiting for entry) → `TRIGGERED` → `CLOSED` (target, stop or time exit), or `ACTIVE` → `CANCELLED`. Every signal is tracked, whether it was followed or not.

- **Tracking starts** at the first full minute after the signal was recorded, so an entry that could not have been taken does not count.
- **Entry fill:** the entry price, or the minute's open if price opened beyond it.
- **Time exit:** filled at the open of the first 1m candle at or after the exit time.
- **Stop:** filled at the stop, or at the minute's open if price opened beyond it. **Target:** filled at the target, never better.
- **Worse case assumed:** a minute that touches both stop and target is a stop, and in the entry minute only the stop can be hit.
- **Outcome in R after costs:** `(direction × (exit − fill) − half the round trip × (fill + exit)) ÷ |entry − stop|`. A loss at the stop is therefore about −1.1R at the cost limit, not −1R.
- **Funding is not included.** A 4h signal can be held up to 4 days, about 12 settlements.
- A minute the exchange did not publish is skipped and counted on the outcome.

## 9. Sizing inputs

`position size = risk amount ÷ (stop distance % + round-trip cost %)`. A loss at the stop, costs included, then equals the risk amount. It leaves out funding and a gap through the stop. The platform never places an order.

## 10. Decisions

Follow, Paper only or Skip, with an optional reason, stamped with the server's time.
- The signal is brought up to date first. If that fails, nothing is recorded.
- A decision is refused once the signal is CLOSED or CANCELLED.
- It can be changed until then. Every entry is kept and the latest one counts.
- A decision made in or after the minute that decided the outcome is marked and never counted.

## 11. Track record

For each setup and each star level: signals closed after entry (`n`), win share (R after costs above zero) and average R after costs. **Below 30 the two figures are withheld and the row reads "too few to judge".** Cancelled signals are counted separately. Only signals of this rules version are counted.

## 12. Points for the reviewer

1. **The cost rule will remove almost every 15m signal.** It needs a stop at least 1.6% away (2.0% for most coins), while the stop here is the size of one or two candles. Most signals will be 4h, some 1h. S3 is hit hardest: its stop is at most about 0.85 ATR away, so it needs an ATR of about 1.9% or more.
2. **The design's example numbers use a lower cost.** Its BTC card shows a 1.6% stop costing 4.4% of risk, a round trip of about 0.07%. With the study costs above it is 10%.
3. **The costs point is always earned**, because a signal over 10% is never created. The design shows it this way; it means the lowest possible score is 2 of 7.
4. **S4 without stars** differs from the design, which shows ★3.
5. **All thresholds are mine** and untested.

## 13. Thresholds (checked against the code)

| Name | Value |
|---|---|
| timeframes | 15m, 1h, 4h |
| late_minutes | 10 |
| atr_candles | 14 |
| volume_candles | 20 |
| history_candles | 200 |
| trend_candles | 500 |
| row_fraction | 0.0002 |
| value_area | 0.70 |
| hours48_candles | 192 |
| touch_atr | 0.10 |
| pierce_atr | 0.5 |
| s1_delta_share | 0.20 |
| s1_volume | 1.5 |
| s2_depth_atr | 1.0 |
| s3_volume | 2.0 |
| s3_delta_share | 0.10 |
| s3_range_atr | 0.75 |
| stop_buffer_atr | 0.10 |
| cancel_atr | 0.10 |
| target_min_r | 1.5 |
| target_max_r | 5 |
| entry_candles | 4 |
| hold_candles | 24 |
| cost_share_max | 0.10 |
| fee_side | 0.0005 |
| slippage_side_major | 0.0003 |
| slippage_side_other | 0.0005 |
| confluence_atr | 0.25 |
| s1_strong_delta_share | 0.30 |
| s1_strong_volume | 2.0 |
| s1_flip_delta_share | 0.10 |
| s2_strong_volume | 1.5 |
| s2_strong_delta_share | 0.05 |
| s3_strong_volume | 3.0 |
| s3_strong_delta_share | 0.20 |
| ema_fast | 20 |
| ema_slow | 50 |
| event_hours | 12 |
| stars_by_points | 7:5, 6:4, 5:3, 4:2 |
| judge_from | 30 |

---
_Prepared by Claude under owner direction (ADR-0032). Research only: no order path, nothing here is validated._

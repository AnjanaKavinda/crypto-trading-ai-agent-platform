# Practice signals: `practice-signals-v2`

**Status: owner-approved, 2026-12-23.** Basis: [`owner-answer:targets-followups-and-runners-study`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7978227930) (item 4), [`owner-answer:runners-study-and-v2`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7978266793), [`owner-answer:practice-v2-cancel-beyond-target`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7978562913) and the distances note ([`claude-note:practice-signals-v2-rule-c-distances`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7978305542)), under section 8 case 2 of [`practice-signal-targets-v1`](practice-signal-targets-v1.md).

**Experimental: lost money on average in past data. Target rule chosen for comfort. Not shown to earn more than v1.** The "Experimental" sentence was added on 2026-12-24 ([`owner-answer:signal-engine-investigation-approved`](https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-8022669934), decision 3); it changes no rule, so `rules_sha256` is unchanged, and a v2 signal stored before then keeps the line it was made with. In the targets study's sealed window (2025–2026) rule C was NOT_WORSE than v1, not BETTER. **A target about 0.4R away needs roughly three wins in four to break even after costs; rule C won 69.8% in the 2025–2026 test.** Practice signals stay "Practice — not validated": they are not evidence of an edge, under v1 or v2. There is no order path, no exchange key and no account access; live trading stays disabled.

## 1. What changes

v2 is [`practice-signals-v1`](practice-signals-v1.md) in every rule and number, with **one change: the target.**

| Part | v1 | v2 |
|---|---|---|
| Target (long) | the nearest level above entry giving 1.5R to 5R | **entry + `d` × risk**, rounded to the price tick towards the entry. `risk = entry − stop` |
| Target (short) | mirror | mirror: entry − `d` × risk, rounded towards the entry |

Unchanged: the data, when it runs, the levels, the setups S1 to S3, the entry, the stop, the cancel rules, the 4-candle entry window, the 24-candle time exit, the costs and the cost cap, the stars, the one-open-signal rule, sizing and decisions.

**Cancel before entry at the v2 target** (`owner-answer:practice-v2-cancel-beyond-target`). A signal not yet entered is cancelled, with reason `OPENED_BEYOND_TARGET`, when a candle opens at or beyond its **v2** target. This is v1's own rule ("price opens beyond the target") applied to the v2 target, which the stored plan holds. The targets study booked this case as a loss instead (3 times in 3,631 trades): a negligible difference from what was tested.

**Which signals exist is unchanged.** A v2 signal is made exactly when v1 would make one: v1's plan, including its need for a 1.5R–5R level ("no target level, no signal"), is built first, and only its target is replaced. The levels v1 lists as "in the way" are listed as before.

## 2. `d` per setup and timeframe

The 30th percentile of how far price went in the trade's favour (in R) in past signals of the same setup and timeframe, exactly as frozen by the targets study: freeze record sha256 `e1a49fddf432badd15a2f8ada44e67c1a2d81e0351951310d8482672f0f3ca59` (#516, issuecomment-7964369298). The values are copied from the freeze record unchanged; the study's section 1 says how a cell with few development signals was filled.

| cell | d |
|---|---|
| S1 15m | 0.4238618524332810047095761381 |
| S1 1h | 0.4238618524332810047095761381 |
| S1 4h | 0.4238618524332810047095761381 |
| S2 15m | 0.382080078125 |
| S2 1h | 0.4312238493723849372384937238 |
| S2 4h | 0.4408602150537634408602150538 |
| S3 15m | 0.4238618524332810047095761381 |
| S3 1h | 0.4238618524332810047095761381 |
| S3 4h | 0.4238618524332810047095761381 |

So a v2 target sits at roughly 0.4R: wins come more often, and each is smaller than a loss.

## 3. Switch-over and track record

- **From the switch-over, every new signal is v2.** A v1 signal already open finishes under v1, tracked from its own stored plan. While it is open, no v2 signal is made on the same coin, timeframe and direction (the one-open-signal rule, across versions).
- **Every signal records its rules version** (`rules_version`, `rules_sha256`). A v2 signal also records its rule (`plan.target_rule`: rule C, its `d`, the percentile and the freeze record's sha256) and the two notes above (`target_note`, `break_even_note`).
- **Each version has its own track record.** v1's record is kept as it is and never mixed with v2's. `GET /api/research/practice-signals/track-record` serves the current version by default; `rules_version=practice-signals-v1` serves v1's.
- **Telegram** names the version on every practice message ("v1", "v2"), and a v2 message carries the two notes above.

## 4. Rules sha256

The code holds v2's rules as v1's threshold table plus the entries below, and records their sha256 on every v2 signal (`practice_signals/rules_v2.py`). A test checks the table in section 2 against the code.

| entry | value |
|---|---|
| based_on | practice-signals-v1 |
| target_rule | C: entry + d x risk, rounded to the tick towards the entry |
| target_percentile | 30 |
| targets_freeze_sha256 | e1a49fddf432badd15a2f8ada44e67c1a2d81e0351951310d8482672f0f3ca59 |

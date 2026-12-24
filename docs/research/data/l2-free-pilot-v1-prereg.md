<!-- claude-question:l2-free-pilot-prereg -->
## Pre-registration: `l2-free-pilot-v1` (approved by the owner with one change, 2026-12-23)

**Status: APPROVED TEXT. The owner approved it with one change, to the buying guide in section 9; see `owner-answer:l2-free-pilot-prereg`. This comment was updated in place and is now fixed. Lane R builds only after the `futures-orderflow-full-v1` steps 2–3 pull request is merged. No data had been read when it was approved.** Basis: `owner-answer:l2-free-pilot` (issuecomment-7993217516). **A pilot: information only, no verdict on any trading idea, no ledger row.** Research only; no order path. **Every number I chose is marked †.** No data was read.

### Plain-words summary for the owner
- **What it is for.** Our bookDepth study cannot see individual price levels, so it cannot test absorption, icebergs or spoof-like walls. Tardis.dev gives away one full day of level-by-level data per month. This pilot uses those days to answer four practical questions before any money is spent.
- **The four questions:** can the three patterns be detected at all in this kind of data; how often they occur; how big the price move after them is compared with trading costs; and how large and slow the data is to process.
- **What it cannot do.** It cannot prove a pattern makes money. About 84 scattered days are too few, and nothing in a pilot counts as evidence. It can only say "worth buying data to test properly" or "not worth it".
- **An honest limit of the data itself.** The files show the total size resting at each price, not individual orders. So an "iceberg" or a "spoof" is inferred from how that total changes; nobody's intent or identity is visible. The detectors below are the best available stand-ins, and the pilot measures how fragile they are.
- **What to expect.** The patterns will be found, probably often. The moves after them at short horizons will mostly be smaller than a 0.16% round trip. That would match everything we have measured so far, and it would be a useful answer.
- **No tuning.** Every threshold is fixed in this text. The pilot days may never be used as test days in a later paid-data or recorder study.

### 1. Data
- **Source:** Tardis.dev free CSV files, exchange `binance-futures`, data types `incremental_book_L2` and `trades`. No account, no key, no payment.
- **Days:** the first UTC day of each month from 2020-01-01† to 2026-12-01, per coin from its first available file. At most 84 days a coin.
- **Coins:** BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, XRPUSDT, DOGEUSDT, XAUUSDT.
- **What I checked, from Tardis's documentation:** first-of-month files need no key; order-book snapshots are provided at 00:00 UTC and again whenever its recording connection restarted; times are microseconds, UTC; a file may hold updates before its first snapshot row, which must be skipped.
- **Not verified by me, measured in stage 0:** the exact columns; how deep the opening snapshot is for this exchange (the documentation suggests 1,000 levels) and how often updates arrive (it suggests every 100 ms); file sizes; whether XAUUSDT exists there.
- **Before any download the operator reads Tardis's terms for the free files** and posts one line confirming personal research use. Raw files and per-day files never go to GitHub; only aggregate results are posted.

### 2. The book and common definitions
- **Book:** rebuilt per coin-day from the first snapshot row; a later snapshot row resets it. Time is the exchange timestamp. The book is **known** from a snapshot onward.
- **Mid:** halfway between best bid and best ask. **Near book:** every occupied price within 0.25†% of the mid on one side.
- **Typical level size `m`:** the median size of the occupied near-book levels on that side at that moment.
- **Large level:** size at least **10†× `m`**.
- **Aggressive volume at a price:** trades in the `trades` file at exactly that price, on the taking side that hits it (buys at an ask, sells at a bid).
- Shorts and longs mirror throughout; the text below describes the **ask** side.

### 3. The three detectors (fixed in advance)
**A. Absorption: large resting size holds against repeated aggressive trades.**
- A price `p` is the best ask and a large level; call its size then `S0` and that time `t0`.
- Within **60† seconds** of `t0`, while `p` stays the best ask: at least **20†** aggressive buys at `p`, totalling at least **50†% of `S0`**.
- **Event time:** the first moment both counts are met. Expected direction for the move: **down** (the buying failed).

**B. Iceberg-like refill: more traded at a price than was ever shown there.**
- `p` stays the best ask for a window of up to **60† seconds**.
- In that window the aggressive buy volume at `p` is at least **2†× the largest size displayed at `p`** during the window, and the displayed size at `p` went **up within 1† second after a trade at `p`** at least **3†** times.
- **Event time:** the first moment both are met. Expected direction: **down** (a hidden seller).

**C. Spoof-like wall: large size placed, then pulled before price reaches it.**
- At a price at least **3† occupied levels** behind the best ask and inside the near book, the size rises from below **2†× `m`** to a large level within **1† second**.
- Within **60† seconds** it falls back below 2× `m`, the best ask never reached it, and the aggressive volume at that price during its life is at most **5†%** of its peak size (so it was cancelled, not filled).
- **Event time:** the moment it falls back. Expected direction after removal: **up** (the pressure it showed was not real). The move while the wall stood is reported as well.

**For all three:** at most one event per coin, side, detector and price in any **10† minutes**. Events that satisfy both A and B are counted in each and their overlap is reported. "Spoof-like" and "iceberg-like" describe the pattern; they say nothing about anyone's intent.

### 4. Question 1: can they be detected reliably?
There is no ground truth, so "reliably" is judged by three checks, each per coin and per year:
| Check | Reliable when |
|---|---|
| **Book integrity:** share of seconds with a known, uncrossed book; and share of trades whose price lies between the best bid and best ask of the rebuilt book within ±1† second | at least 95†% each |
| **Timing fragility:** the detector is re-run with the trades shifted by +100 ms and by −100 ms† against the book | the event count changes by at most 20†% either way |
| **Resolution:** the median gap between book updates | reported; detectors B and C need changes "within 1 second", so a gap above 250† ms is flagged |

**Label per detector, coin and year:** `RELIABLE` (all three), `FRAGILE` (book integrity met, another missed) or `NOT_DETECTABLE` (book integrity missed). These are labels about measurement, not about trading.

### 5. Question 2: how often
Events per coin-day, by detector, side and year, with the median and the range across days. **One fixed sensitivity table, counts only:** the same counts with the "large level" multiple at 5× and 20×†. No price move is computed for those.

### 6. Question 3: the move after each event against costs
- **Move:** from the mid at the event time to the mid at **10 seconds, 1 minute, 5 minutes and 15 minutes†**, in basis points, signed in the expected direction. An event without a known book at a horizon is left out of that horizon and counted.
- **Costs to compare with:** 16 bps round trip (BTC, ETH) and 20 bps (others), and 1.5× those (24 and 30 bps).
- **Reported per detector, coin and horizon** (and all coins together): events; mean and median signed move with a 95% range from a bootstrap over days (seed 20261223†); the share of events whose signed move is at least the round-trip cost, at 1× and 1.5×; the share that moved the wrong way.
- **Comparison set:** for each event, one random second† on the same coin-day with a known book. Its absolute move at the same horizons shows how far price travels anyway.
- **No selection of any kind:** no "best" detector, coin, horizon or year may be named as a finding.

### 7. Question 4: size and time
Per coin-day and per year: compressed and uncompressed bytes of each file, rows, download time, processing time, peak memory. Then a projection: what a full year of every day would need, per coin.

### 8. Stages
| Stage | What | Price move computed? |
|---|---|---|
| 0 | Terms read. Two days of BTCUSDT (the earliest and the latest): columns, snapshot depth, update gap, sizes, time. A projection for all days | no |
| 1 | All days: rebuild the book, the integrity and fragility checks, event counts, the sensitivity counts, size and time | no |
| 2 | The moves after events and the comparison set | yes |

- **Stop rule after stage 0:** if the projection exceeds **10† days** of wall time or **500† GB** of download, the owner chooses before stage 1 between going ahead and the fixed subset "January, April, July and October only†".
- **One raw day at a time:** download, record the sha256, process, write the manifest line, delete the raw file.
- **No threshold is changed after stage 0.** If a column or a format differs from what this text assumes, Lane R stops and asks before stage 1.

### 9. What the result may be used for
- **A report with labels and descriptions.** No verdict, no ledger row, no counted trial, on the condition that nothing in it is used to choose a trading rule or to support a claim that one works.
- **It may inform one decision only:** whether to pay for a full dataset, or to wait for the OF5 recorder, and for which coins and detectors. That decision is the owner's, with a new pre-registration.
- **A guide for that decision, fixed now so it is not bent later (owner's change):** a detector is worth a paid test only if it is `RELIABLE` on that coin in the most recent two years† **and, at one and the same horizon,** its mean signed move is at least the 1× round-trip cost **and** the lower end of its 95% bootstrap range (over days, seed 20261223) is above zero. Anything less is "not worth buying data for".

### 10. Exclusions and overlaps
- **Pilot days are excluded from the test windows of any later study on paid level-by-level data or on OF5 recorder data.** They may serve there only as development days.
- **Overlap with `futures-orderflow-full-v1`:** some pilot days fall inside that study's windows, including its unread sealed window. The pilot computes none of that study's scores, signals or outcomes; it measures price moves after different events on single days. I judge that acceptable and state it here.
- **The OF5 recorder** started on 2026-12-10, after the last pilot day.

### 11. Reasons a fair answer is limited, stated now
1. **Totals per price, not orders.** A refill and a new order from someone else look the same. A cancelled order and a filled one are told apart only by matching trades at that price.
2. **Two separate feeds.** Book updates and trades arrive on different streams, and updates may come in 100 ms batches. Their true order inside a fraction of a second is unknown; the timing check in section 4 measures how much that matters.
3. **About 84 scattered days,** one a month, always the 1st. They are not a random sample of days (month starts carry scheduled events) and they span very different markets from 2020 to 2026.
4. **Thresholds from reasoning alone.** Other equally reasonable numbers would find other events. The single sensitivity table shows how much the counts depend on one of them.
5. **Mid-to-mid moves flatter everything:** a real trade pays the spread and may not be filled.
6. **The opening snapshot may not reach 0.25%** on the finest-tick coins, so the near book can be incomplete early in a day. Stage 0 measures this.

### Decisions (answered 2026-12-23)
1. Approved, with the one change to the buying guide now written into section 9.
2. The buying guide, as changed, is the fixed rule for reading the result.
3. The overlap in section 10 is accepted.

---
_Prepared by Claude (research and statistics review). No code, no data read, no run, no ledger rows. The approval is the owner's, recorded in `owner-answer:l2-free-pilot-prereg`._

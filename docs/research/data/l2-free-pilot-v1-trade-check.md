<!-- claude-question:l2-free-pilot-trade-check-diagnostic-2 -->
## `l2-free-pilot-v1`: trade-check diagnostic, second issue (the one text to approve)

**This replaces the diagnostic in issuecomment-8096777276.** Project control showed on synthetic data that my first version would have called a correct book "wrong" when several orders arrive between two book updates. The fix is theirs and I agree with it. **Every limit below is fixed before any real data is read.** I read posted notes only; no code, no run, no data.

**What the owner's approval covers:** one new download of the two files of BTCUSDT 2026-10-01 (the book file is about 820 MB, the trades file far smaller), one run on that one coin-day, the tables below, and deletion of both files afterwards. Nothing else. The stage 1 run is not restarted. No threshold, label rule, detector or buying guide changes, and the 95% limit and the trade rule stay as they are.

Not part of what is approved, and unchanged: the analysis in section 1 of the replaced note and the list of what must be recorded in its section 6.

### 1. What is read, and the units
- **Data:** the `incremental_book_L2` and `trades` files of BTCUSDT 2026-10-01. The operator confirms both were deleted when the run stopped, so they are downloaded again under the vendor's free terms already confirmed. Each is checked against its checksum, and deleted after the run.
- **The book** is rebuilt by the same code as the stopped run (commit `d5d3196c`), since that is what is under test. **No detector runs. No event exists. No mid is saved.**
- **Raw trade rows.** Every "row" below is one row of the trades file as it stands. **Rows are not merged under clarification 1, A2.** That merging belongs to the recorder-like view only. The integrity check of the approved text and of clarification 2, section 4, has always meant raw rows, and the stopped run counted them that way. So 55.85% can and must be reproduced from raw rows.
- **Orders,** the diagnostic's own unit: consecutive raw rows (by id) with the same exchange time and the same side are one order. Its **first price** is the price of its first row. Its rows at that price are "first-price rows"; its rows at any other price are "later-price rows".
- **Used orders.** For each book update, the first order whose time is after that update and not after the next one. On a tie with an update the trade comes first, as in clarification 2, so such an order belongs to the stretch before it. **All verdict figures are taken on used orders.** The same figures on all orders are shown beside them, for information only.
- **"Just before" a used order** is the book as left by the update it follows. **"Right after"** is the book as left by the next update. Orders at moments when the book is not known are left out and their share is given.
- **Shifts.** Trade times are moved by −2,000, −1,000, −500, −200, −100, −50, −20, 0, +20, +50, +100, +200, +500, +1,000 and +2,000 ms† against the book. Plus means the trade is placed later. **The used orders are chosen again at each shift.**

### 2. What is reported, as shares only, buys and sells together
| | Table |
|---|---|
| T1 | Raw trade rows and orders in the file; the share of orders with more than one price; the share of rows that are later-price rows; orders by number of prices (1, 2 to 5, 6 to 20, more); book updates in the file; orders per update interval (none, 1, 2 to 5, more) |
| T2 | The approved rule's share at no shift on raw rows: all rows; first-price rows of all orders; later-price rows; **first-price rows of used orders**. **The all-rows figure must come out at 55.85%. If it does not, the diagnostic stops, because it is not measuring what the run measured** |
| T3 | For each shift, on used orders: **the match**, the share whose first price equals the best price on the side it hits, just before or right after. Beside it, the distance in ticks between the first price and that best price just before: 0, 1, 2, 3 to 5, 6 to 20, more. The same for all orders, for information |
| T4 | At no shift, on used orders: the share whose first price equals the best price on the **other** side just before. The same for all orders, for information |
| T5 | The share of trades outside the span in which the book is known; the median and 95th percentile of the time from a trade to the nearest book update |
| T6 | **How many orders are used:** at each shift, the number of used orders and their share of all orders |
| T7 | For information only: the match at no shift among used orders that come within 5† ms after their update. A quote has had less time to move there, so a correct book should score higher on it and a stuck book should not. **No verdict uses it.** This table is my one addition beyond project control's list |

### 3. What each result means, fixed now
All figures are on used orders unless stated.

| Verdict | When |
|---|---|
| **Rule too strict** | **All of:** the highest match is at a shift within ±100 ms† (a tie goes to the shift nearest zero); the match at no shift is at least 90%†; the match at −2,000 and at +2,000 ms is each at least 30† points below the highest; the approved rule gives at least 95% on the first-price rows of used orders; T4 is below the match at no shift; under 1%† of trades lie outside the book's span |
| **Build wrong, or book and trades out of step** | **Any of:** the highest match is at a shift beyond ±100 ms; the highest match is under 70%†; T4 is at or above the match at no shift; 1% or more of trades lie outside the book's span |
| **Unclear** | Anything else |

- **Enough orders, or no verdict.** A verdict needs, at no shift and at the shift with the highest match, at least 50,000† used orders that are at least 10%† of all orders. With fewer the result is "unclear", whatever the other figures say.
- **A warning fixed in advance.** Project control's synthetic books moved the quote only through orders or at an update. On the real day a quote can move in between, so a correct book may score under 90% and land in "unclear". That would not be a finding against the build. T7 is there to help read such a case.
- **Where the highest match sits is reported in every case.** A peak at +20 or +50 ms with a high match means the book runs that far behind the trades.

**What follows, also fixed now:**
- **Rule too strict:** nothing changes by itself. I would then put one proposal to the owner: judge the trade check on the first-price rows of the first order after each book update, with the 95% limit unchanged. It would be a change to an approved check, made after its value was seen on one day, and would be labelled so.
- **Build wrong or out of step:** Lane R finds and fixes the fault. That is a new commit, a new self-check, a new yes from the owner, and every coin-day from the start.
- **Unclear:** nothing changes. The tables go to the owner. The next step would be to compare our best bid and ask with a second, independent source for the same day; I have not checked which exists.
- **In no case** does the diagnostic change the 95% limit, a label rule, a detector or the buying guide.

### 4. What it must not show
- **No event count and nothing from detectors A, B or C.** They are not run.
- **No price and no mid.** Distances are in ticks from the best price; times are in ms.
- **No direction and no move.** Buys and sells are never shown apart, there is no table by hour, and nothing compares a price with a later one.
- One run, one commit, the report posted complete with its sha256. It is not a counted trial and has no ledger row. The read is entered in the data-exposure log.

### Decision for the owner
**Approve this diagnostic: one new download of BTCUSDT 2026-10-01 (about 820 MB, deleted afterwards), one run, shares only, no detector, no price?**

**Owner: reply "l2-free-pilot trade-check diagnostic, second issue, approved", or give changes.**

---
_Prepared by Claude (research and statistics review). A proposed measurement: no code, no data read, no run. No threshold, label rule, detector or buying guide is changed, and the stage 1 run is not restarted._


---
_Generated by [Claude Code](https://claude.ai/code)_
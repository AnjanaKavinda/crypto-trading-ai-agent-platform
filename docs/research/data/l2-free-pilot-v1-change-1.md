<!-- claude-question:l2-free-pilot-trade-check-change -->
## `l2-free-pilot-v1`: change 1, the trade check (the one text to approve)

**What this is.** A change to an approved check. It is made **after one value was seen on one day**: the 55.85% of the stopped run and the diagnostic's tables, both for BTCUSDT 2026-10-01 (issuecomment-8099427163). **ETHUSDT 2026-10-01 and every other coin-day are unseen, so every limit below is fixed now.** The approved text and clarifications 1 to 3 are not edited; this text replaces them only in the four places of section 2. I read posted notes only: no code, no run, no data.

**Why.** The approved rule counts every trade row. An order that takes several prices leaves rows at prices the book never shows as its best, so a correct book fails. On the one day seen, later prices were 42.52% of the rows. The repair is to judge each order by its first price, on the first order after each book update. Project control's synthetic tests show that this alone would still pass a book 100 to 500 ms late and a book with half its time missing. Two more figures close those gaps.

### 1. The changed check: four figures, all at no shift
The words mean what they mean in section 1 of the diagnostic text (issuecomment-8096960906): raw trade rows, orders, **used orders** (the first order after each book update), "just before", "right after", the tie rule, and orders left out while the book is not known.

| | Figure | What it is |
|---|---|---|
| W | **Window share** | The approved rule itself (inside best bid to best ask, ends included, within 1 second either side), on the first-price rows of used orders |
| M | **Exact match** | The share of used orders whose first price equals the best price on the side it hits, just before or right after |
| F | **Far trades** | The share of raw trade rows further than a stated time from the nearest book update, measured as in table T5 |
| N | **Used orders** | Their number, and their share of all orders |

### 2. The four places that change
| Place | Before | Now |
|---|---|---|
| **The label** (approved text, section 4; per coin and year, over its days together) | Share of good trades at least 95% | **All of:** W at least 95%; F at 1,000† ms at most 5%†; N at least 1,000†; and, where the coin-year's median update gap is at most 50† ms, M at least 90%† |
| **Stop check 3** (BTCUSDT and ETHUSDT on 2026-10-01) | Either integrity share under 95% | On either day: good seconds under 95% (unchanged); **or** W under 95%; **or** M under 90%; **or** F at 100 ms above 5%; **or** N under 50,000 or under 10% of all orders. No allowance for a slow book: these are the best days |
| **Stop check 5** (any day) | Share of good trades under 50% | W under 50%, on a day with at least 1,000† used orders. **M and F never stop the run on other days;** they are reported and count in the label |
| **The sentence** in check 3 | "If the best data fail, the build is wrong" | "If the best days fail, the run stops and someone looks. The cause may be the build, the data or this check" |

"Book integrity met" in the label rule now means: good seconds at least 95%, as before, and the trade part above. The three labels and what they lead to are unchanged.

### 3. Older, slower days
Stage 0 found the BTCUSDT book updating about every 120 ms on 2020-01-01 and every 26 ms on 2026-12-01.
- **W is not hurt by a slower book.** Its window of 1 second holds about eight updates even at 120 ms.
- **F uses 1,000 ms** outside the two best days, eight times the old gap.
- **M does depend on speed.** On the day seen, moving the trades by 100 ms cost 10 to 17 points. So M is judged only where the median update gap is at most 50 ms. On a slower coin-year M is printed and the row carries the words "slow book: exact match not judged".
- **The plain limit of this:** on a slow coin-year this check cannot tell a book up to about half a second late from a correct one (synthetic result). The timing check of the approved text (trades shifted by 100 ms) still applies there.

### 4. Too few used orders
- **A coin-year with under 1,000 used orders:** the trade part is not met, so the label is `NOT_DETECTABLE`, with the words "too few orders to check the book". The label is never withheld.
- **A day with under 1,000:** check 5 does not judge it. Its figures are printed and it counts in its coin-year.
- **The two best days:** the run stops, as in section 2.

### 5. What is printed
- Beside every label, per coin and year: W, M, F at 1,000 ms, the used orders and their share of all orders, the median update gap, and the words that apply.
- **The old share on all raw rows is still printed, marked "for information".** Nothing uses it.
- On a stop: the check's name, the coin-day and that check's own values, as before.

### 6. What does not change
- **Detectors A, B and C and every one of their thresholds.** The recorder-like view, the timing check, the resolution check, the share of good seconds, the other stop checks, the buying guide and stage 2.
- The 95% and 50% limits keep their values; only the rows they are counted on change.
- **Stage 1 stays stopped.** A restart needs a new commit, its self-check and the owner's new yes, and processes every coin-day from the start.
- No ledger row: the pilot is not a counted trial.

### 7. Honest limits
- **BTCUSDT 2026-10-01 is no longer a blind test of this check.** Its values are known (W 99.15%, M 98.81%, 95% of trades within 12 ms of an update, 424,118 used orders) and it passes. ETHUSDT 2026-10-01 is the only blind best day.
- **Where the limits come from.** 90%, 100 ms, 50,000 and 10% are the limits fixed for the diagnostic before it ran (its text and the owner's reading rule, issuecomment-8098720643). 1,000 ms, 1,000 orders and 50 ms are new and are my choices.
- **These limits are blind for every other day, and my first blind rule failed on the best day.** If one of them stops the run or fails a coin-year, that is reported as it is. Nothing is changed after seeing it without the owner.

### Decision for the owner
**Approve change 1 to the trade check of `l2-free-pilot-v1` as written above?** It changes how the book is checked against trades in four places. It starts no run.

**Owner: reply "l2-free-pilot trade-check change 1 approved", or give changes.**

---
_Prepared by Claude (research and statistics review). A proposed change to an approved check: no code, no data read, no run. No detector or detector threshold is changed, and the stage 1 run is not restarted._


---
_Generated by [Claude Code](https://claude.ai/code)_
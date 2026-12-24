<!-- claude-note:l2-free-pilot-clarification-1 -->
## `l2-free-pilot-v1`, clarification 1

**This is the second fixed text for stage 1. The approved text (issuecomment-7993440803) is not edited and stays as pinned.** Lane R builds from the two together and pins this comment's sha256 beside the first.

- **Lines marked [A]** are new and were approved by the owner (owner-answer:l2-free-pilot-clarification-1, issuecomment-8030354215): the counts-only recorder-like view.
- **Lines marked [B]** are within the approved text, written down from my stage 0 review (issuecomment-8030261518).
- Fixed before any count exists. No threshold, label, detector or buying guide of the approved text changes. Numbers I chose here are marked †.
- **Stage 1 is not started or approved by this text.** The corrected stage 0 reports first.

"Full view" below means the book and trades exactly as the approved text uses them.

---

### Part A. The recorder-like view (detectors B and C, counts only)

**A1. The book on a 100 ms grid**
- [A] Grid times are every 100 ms of **exchange time**, counted from 00:00:00.000 UTC of the day.
- [A] **The recorder-like book at a grid time G is the full-view book after every book row whose exchange time is before G.** It is taken from the full-view book; it is never rebuilt on its own.
- [A] Between grid times it does not change. At any moment it is the state of the last grid time at or before that moment.
- [A] **A snapshot inside a window** needs no rule of its own: the state at the window's end is whatever the full-view book is then, reset included. Before the day's first snapshot the book is not known, as in the full view.
- [B] **A size change that comes from a snapshot reset is not a rise or a fall, in either view.** A reset corrects what we know; it is not something the market did. A detector B window or a detector C wall that is open when a snapshot arrives ends there with no event, and a level first seen at a snapshot has not "risen". This is my reading of the approved text where it is silent; it can only remove events, never add them.

**A2. Trades, merged**
- [A] Trade rows are taken in id order. **Consecutive rows with the same exchange time, the same side and the same price are merged into one trade.**
- [A] The merged trade keeps that exchange time, side and price. **Its size is the sum.**
- [A] Rows that differ in any of the three are not merged, even when one order caused them.
- [A] Merging changes how many trades there are, not how much was traded. Every volume condition gives the same figure in both views.

**A3. A trade against the book of its own window**
A trade at exchange time T lies in one 100 ms window. The book state at that window's end holds the net result of everything in the window, and the order inside it is unknown. Two rules are fixed, and both counts are reported.
- [A] **Main rule, "certain": the trade is ordered after everything in its own window.** An increase seen at the end of the trade's own window does **not** count as following that trade. An increase counts if it is seen at a later grid time that is no more than 1 second after T.
- [A] **Second rule, "possible": the trade is ordered before everything in its own window.** An increase seen at the end of the trade's own window counts as well.
- [A] **What our recorder could really tell lies between the two.** Ratios and matching use the main rule. The second rule is shown as a count only.
- [A] **"An increase"** means the displayed size at the price is larger at one grid time than at the grid time before. Increases are counted toward detector B's "at least 3 times" in the same way the full-view build counts them, with grid steps in place of book rows.

**A4. Detectors B and C on this view**
- [A] **Detector B:** "stays the best ask" and "the largest size displayed" are judged at grid times only. The event time is the first moment both conditions hold: a trade's exchange time, or a grid time.
- [A] **Detector C:** sizes, the typical level size, "large level", "3 occupied levels behind" and the near book all come from the recorder-like book at grid times. A rise "within 1 second" is between two grid times no more than 1 second apart. The wall's life runs from the grid time at which the rise is first seen to the grid time at which it is first seen back below 2× the typical size. Trades count toward its traded volume if their exchange time is in that span.
- [A] **Only the main thresholds are used.** No 5× or 20× sensitivity count and no shifted repeat is run on this view.
- [A] Detector A is not run on this view.

**A5. Matching the two views**
- [A] Each view is first reduced by the approved text's own rule: at most one event per coin, side, detector and price in any 10 minutes.
- [A] **A full-view event and a recorder-like event match if they have the same coin, side, detector and price, and their event times are no more than 10 minutes apart.**
- [A] **Time apart is what counts, not fixed 10-minute slots.** Two events a few seconds apart match. Two events on either side of a slot boundary match if they are within 10 minutes. Events further apart do not.
- [A] **One to one.** Full-view events are taken in time order; each takes the nearest recorder-like event not yet taken, within 10 minutes; a tie goes to the earlier one.

**A6. What is reported**
[A] For each detector, coin and year, and for all coins together:
- the full-view count;
- the recorder-like count under the main rule, and under the second rule;
- the number of matched pairs, the share of full-view events matched, and the share of recorder-like events matched;
- of the matched pairs, how many are within 1 second of each other, and the median time apart.

**A7. Zero or very few events**
- [A] **A ratio or a share is printed only when the count it is divided by is at least 30†.** Below that the cell shows the counts and the words "too few to compare".
- [A] Zero is shown as 0 and "none". No ratio is ever computed from zero.
- [A] No range and no test is attached to any figure in this view.

**A8. Use**
- [A] **No price move is computed for this view,** in stage 1 or in stage 2.
- [A] No threshold, label or buying guide uses it.
- [A] It may be used for one thing: to tell the refill plan how many of detector B's events are still found at our recorder's resolution.

---

### Part B. Within the approved text

**B1. Files that are not offered**
- [B] **A coin's first day** is the earliest first-of-month day on which both its book file and its trades file are offered: the server answers with success and a size.
- [B] **A day before a coin's first day whose file returns a client error (4xx other than 429) is "not offered".** It is not in the plan. It is listed with its status and is not counted in any projection.
- [B] **Any other file without a size keeps the cautious filler** in the projection, the size of the larger probe file: a 429, a server error, a timeout, or a hole after the coin's first day.
- [B] In stage 1 such a coin-day is reported as missing, with its status. It is never filled.

**B2. Timing, projection and the stop at 10 days**
- [B] **Stage 1 begins with BTCUSDT on 2026-10-01, then ETHUSDT on 2026-10-01,** each processed in full: the book, the three detectors, both shifted repeats, the sensitivity counts and the recorder-like pass.
- [B] Recorded for each: download seconds, processing seconds for each pass, compressed and uncompressed bytes, and peak memory.
- [B] **The rate** is processing seconds per uncompressed GB, the slower of the two coin-days.
- [B] **The projection** for every remaining coin-day: its stated compressed size, times the larger of the two measured uncompressed-to-compressed ratios, times the rate; plus download at the slower of the two measured speeds; one file at a time. The two timed days are added.
- [B] **If the projected total passes 10 days, stage 1 stops there.** Only the timings and the projection are posted, no counts. The owner chooses between going ahead and the fixed subset "January, April, July and October only", as the approved text says.
- [B] Both timed days are in the full plan and in the subset, so their results are kept whichever is chosen.

**B3. Order, and nothing early**
- [B] **BTCUSDT and ETHUSDT are processed first,** then the other coins. Every coin in the plan is processed. Nothing is dropped.
- [B] **No stage 1 table is posted, and none is read for any decision, until stage 1 is complete for all coins.**
- [B] If the run is interrupted, nothing is reported until it has been finished or the owner has decided.
- [B] Stage 2 does not begin for any coin before stage 1 is complete and reviewed.

**B4. Near-book coverage**
- [B] **At every snapshot:** how far the 1,000 levels nearest the mid reach on each side, in percent of the mid. A side with fewer than 1,000 levels is fully known.
- [B] **Through the day, per coin and year:** the share of seconds in which the whole band of 0.25% either side of the mid lies inside the range known from the last snapshot.
- [B] **That share is printed beside every detector A and detector C row.** Where it is under 95%† the row also carries the words "near book incomplete".
- [B] **The reliability label does not change.** It rests on the three checks of the approved text, and coverage is not one of them.
- [B] Detector B does not use the near book and carries no such note.

---
_Prepared by Claude (research and statistics review). Clarification text only: no code, no data read, no run. Stage 1 is not started or approved here._

<!-- claude-note:l2-free-pilot-clarification-2 -->
## `l2-free-pilot-v1`, clarification 2: answers to Lane R's ten questions

**This is the third fixed text for stage 1.** The approved text (issuecomment-7993440803) and clarification 1 (issuecomment-8030445432) are not edited. Lane R builds from the three together and pins this comment's sha256 beside the others. The questions are in issuecomment-8031705905.

- **Every answer below is within the approved text. Nothing here needs the owner's approval.** No threshold, label rule, detector or buying guide changes.
- **Two of Lane R's defaults are changed** (part of Q7, and Q9). **One sentence of clarification 1 is replaced** (Q9), because I cannot show it is safe.
- Fixed before any count exists. Numbers I chose here are marked †; all of them are for running the work safely, none decides a result.
- **Stage 1 is not started or approved by this text.**

### The ten answers
| | Answer | Reason |
|---|---|---|
| **Q1** Saved prices | **Confirmed, on the conditions in section 1 below.** Within the approved text | Saving a mid is not computing a move. The text already keeps per-day files on the PC and puts the moves in stage 2. The alternative is downloading about 150 GB twice |
| **Q2** One update, and ties | **Confirmed.** Within the approved text | Rows that share an exchange time are one update. A trade happens and then the book shows it, so on a tie the trade comes first. Holding the clock at the latest time seen is the only safe way to treat a time that goes back. The two shifted repeats measure how much any tie rule matters |
| **Q3** Detector A's window | **Confirmed.** Within the approved text | The text says "call … that time `t0`", which names one moment: when `p` becomes both the best ask and a large level. Restarting every 60 seconds with a new `S0`, with no overlap, is the plain and the less generous reading. The window does not end if `p` merely stops being large |
| **Q4** Detector B's windows | **Confirmed: it is the plain reading.** Within the approved text | Section 2 below |
| **Q5** How refills are counted | **Confirmed: one trade supports at most one refill.** Within the approved text | A refill answers a fill. Three rises after a single trade is someone adding orders, which is not the pattern. This is also the stricter reading. Section 3 below gives the exact rule for both views |
| **Q6** Detector C | **All five defaults confirmed, with one line added.** Within the approved text | The text says "the size rises", so the size itself must grow. **By the same words the fall must be a fall of the size itself;** a change in the typical size alone is neither a rise nor a fall. "At least 3 occupied levels behind" means the wall is at least the third occupied price beyond the best, so at least two lie between |
| **Q7** Integrity and labels | **Three defaults confirmed, one changed.** Within the approved text | Section 4 below |
| **Q8** Overlap of A and B | **Confirmed:** same coin, side and price, event times at most 60 seconds apart. Within the approved text | 60 seconds is both detectors' own window. Report the A events that have such a B event, and the B events that have such an A event |
| **Q9** A side with fewer than 1,000 levels | **Changed. It is not treated as fully known.** Within the approved text; it replaces one sentence of clarification 1 | Section 5 below |
| **Q10** A day with only one of its two files | **Confirmed: follow clarification 1, B1.** Within the approved text | The detectors need both files. Before the coin's first day such a day is not in the plan; after it, it is a missing coin-day |

### 1. Q1: what stage 1 may save for stage 2
- **Which events:** only the main run of detectors A, B and C on the full view, after the 10-minute rule. Not the shifted repeats, not the 5× and 20× counts, not the recorder-like view.
- **Which moments:** the event time, and 10 seconds, 1 minute, 5 minutes and 15 minutes after it. For the comparison: the start of the random second, and the same four spans after it. Nothing else.
- **"The mid at a moment"** is the mid of the full-view book after every update whose exchange time is at or before that moment. For the event time it is the book in which the event was detected.
- **A moment is saved as "unknown"** if the book is not known or is crossed there, or if the moment lies after the end of the day's file. Nothing is filled in.
- **The random second, chosen without looking at any price:**
  - Take the SHA-256 of the text `20261223|coin|day|detector|side|price|event time in microseconds|n`, read as a whole number, and take its remainder on division by 86,400. That is a second of the day.
  - `detector` is A, B or C; `side` is ask or bid; `price` is written as a plain decimal without trailing zeros; `n` starts at 0.
  - **The random second is the first one, for n = 0, 1, 2, …, whose book is known and uncrossed at its start.** After 1,000† tries with none, the event has no comparison second, and that is counted.
  - The same inputs always give the same second, in any order of processing and on any rerun.
- **The file:** one per coin-day, on the PC only. Each line holds the coin, day, detector, side, price, event time, the five mids, the random second and its five mids.
- **Stage 1 writes it and never reads it back.** It computes no move, prints no value from it, and reports only that the files exist and one sha256 taken over the list of their hashes.
- **Nobody opens these files** until stage 1 is complete for all coins, reviewed, and the owner has said stage 2 may start.

### 2. Q4: is "any window of up to 60 seconds" the plain reading?
**Yes.** I am answering from the words, not from which reading finds more.
- Detector A's text fixes a starting moment: "call its size then `S0` and that time `t0`". Detector B's text does not. It says "`p` stays the best ask for a window of up to 60 seconds" and "in that window". That asks whether some stretch of at most 60 seconds exists in which both conditions hold. Fixed windows would add a starting rule that B's words do not contain.
- **It is the more generous reading, and the report must say so** in one line beside detector B's counts.
- **Exactly:** at any moment, consider every stretch of at most 60 seconds ending then, throughout which `p` was the best ask. An event exists if at least one such stretch meets both conditions. **Each counted rise and the trade that supports it must both lie inside that stretch,** and "the largest size displayed at `p`" is the largest inside that stretch.
- The event time is the first moment at which such a stretch exists. The 10-minute rule then applies.

### 3. Q5: the refill count, in both views
- **Full view:** an update that raises the displayed size at `p` counts once if a trade at `p` came in the 1 second before it and after the previous counted rise. A trade with the same exchange time as the previous counted rise is ordered before it (Q2) and cannot support the next one.
- **Recorder-like view: the same rule, with grid steps.** A step up in the size at `p` from one grid time to the next counts once if a merged trade at `p` came in the 1 second before that grid time and after the previous counted step. Whether a trade in the step's own window counts as "before" it is decided by clarification 1, A3: no under the main rule, yes under the second rule.

### 4. Q7: integrity, labels and few events
- **Confirmed:** a second is good if the book is known and uncrossed at its start, out of all 86,400. The time before the first snapshot therefore counts against the day.
- **Confirmed:** a trade is good if its price was inside best bid to best ask, ends included, at some moment within 1 second either side. Trades happen at the best prices, so the ends must be included.
- **Confirmed:** a median gap above 250 ms can cost detectors B and C the `RELIABLE` label and cannot cost A. The text flags it for B and C only.
- **Changed: the label is never withheld.** The approved rule gives every detector, coin and year one of three labels, and that stays. With no event in any of the three runs, the timing check is met (the count did not change), so the label is whatever the checks give; **the row also carries the words "no events".** With none in the main run and some in a shifted run, the timing check is missed, as Lane R says.
- **The change in the count** is the difference between a shifted run and the main run, divided by the main run's count.
- **The three counts are printed beside every label:** main, trades shifted by +100 ms, trades shifted by −100 ms. A reader can then see when a label rests on a handful.
- **Where the main count is under 30† the row also says "few events".** Words only; the label is still the rule's.

### 5. Q9: a side with fewer than 1,000 levels is "coverage unknown"
**I do not confirm the sentence in clarification 1 ("A side with fewer than 1,000 levels is fully known"), and this text replaces it.**
- **Why it is not safe.** It is true only if the vendor's snapshot holds up to 1,000 levels a side on every day. Stage 0 saw that on two days. If on some day the snapshot holds fewer, say 500, a side with 500 levels would be the top of the book and I would have called it the whole book. A stray order far away makes the same mistake look even safer.
- **The rule for stage 1.** The range known from a snapshot is the reach of its nearest 1,000 levels on each side, held at those prices until the next snapshot, as Lane R says. **If either side has fewer than 1,000 levels at the last snapshot, coverage is "unknown" until the next one.**
- **What is printed** beside every detector A and C row, per coin and year: the share of seconds covered, the share not covered, and the share unknown.
- **The words "near book incomplete" appear where the covered share is under 95%.** Unknown does not count as covered.
- **Also reported, per coin and year:** how many snapshots had fewer than 1,000 levels on a side, and the smallest number of levels seen. That will show whether the vendor's limit really is 1,000.
- This errs toward caution. It affects a printed note only; no label or guide uses it.

### 6. Speed: any method that gives exactly the same value
- **Confirmed.** The typical level size may be kept in any way that gives exactly the value of the plain calculation, for example a sorted list updated step by step. It may also be worked out only when a comparison needs it, since that changes no result.
- **No approximation, and no update skipped.** Every decision uses the exact value for its own moment.
- **The median, exactly:** with an even number of levels it is the mean of the two middle sizes, in decimal arithmetic.
- **Checked two ways.** Before the run, on synthetic books, the fast value must equal the plain one at every step. During the run, at every 100,000th† update per coin-day the plain value is computed as well and must be equal.

### 7. Checks that stop the run at once
A week of running must not be lost to a mistake found at the end. **Each check below stops the whole run with a non-zero exit. It prints only the check's name, the coin-day and that check's own value. No event count and no table is shown.**

| | Check | Stops when |
|---|---|---|
| 1 | Files | a checksum does not match, a column or format differs, a row cannot be read, or the rows read differ from the rows in the file |
| 2 | The same answer twice | BTCUSDT on 2026-10-01 is processed twice at the very start; the two sets of output files do not have the same sha256. The first pass gives the timing |
| 3 | The best days must be good | on BTCUSDT or ETHUSDT on 2026-10-01, either integrity share is under 95%. If the best data fail, the build is wrong |
| 4 | Book integrity, any day | the share of good seconds is under 50%† |
| 5 | Trades against the book, any day | the share of good trades is under 50%† |
| 6 | The typical level size | the fast value and the plain value differ at a checked update |
| 7 | Every event, re-derived | each event is worked out again by a plain, slow method from the rows of its own window before it is written; the two disagree |
| 8 | Things that cannot happen | a negative or unreadable size or price; more detector A events than one twentieth of the day's trades; more detector B events than one third of them |
| 9 | Time | more than 1%† of a file's rows have an exchange time earlier than the latest seen |

- **Checks 4 and 5 can stop on a day that is honestly bad.** That is intended: someone looks, and if the data are at fault the day goes on as it is, with its label.
- **One code commit for all of stage 1.** If a stop leads to a change in the code, every coin-day is processed again with the changed code. A fault in one file alone needs only that coin-day again.
- **Before the run, on synthetic books:** each detector must fire exactly once on a book made to trigger it and not at all on one made not to, on both sides.

---
_Prepared by Claude (research and statistics review). Clarification text only: no code, no data read, no run. Stage 1 is not started or approved here._

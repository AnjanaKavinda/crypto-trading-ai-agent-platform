<!-- claude-question:l2-free-pilot-change-2 -->
## `l2-free-pilot-v1`: change 2, after the independent review (the one text to approve)

**What this is.** Eight additions that follow the independent review of 2026-12-26 and the owner's sorting of it. Change 1 (issuecomment-8099721376, approved in issuecomment-8099836973) is not built yet, so both go into one build. **No limit of change 1 moves.** Each section says whether it needs code or is a rule only. I read posted notes and the reviewed code; no code written, no run, no data.

**The review's main point, which I accept:** change 1 checks prices. A book with right prices and wrong sizes would pass it, and detector B rests on sizes.

### 1. Size check on real data — code, new stop check 10
- **When:** on BTCUSDT and ETHUSDT on 2026-10-01, inside the passes already planned, before any other coin-day.
- **How:** a second, simple reader that shares no code with the main one turns the CSV text into decimals and keeps a plain map of price to size. It reads the opening snapshot and the next 60 seconds, and the same after every later snapshot.
- **Compared with the main reader:** the best bid and ask and their sizes at the end of every update (all rows sharing one exchange time); and the traded quantity by price and side over each stretch.
- **Any difference stops the run.** It prints "pass", or the first failing file, row number and field name. No value, no price.
- **Self-check first, on synthetic rows:** a size replaced and not added, a level removed by zero, a reset by snapshot, repeated rows, two messages with one exchange time, tied trades, and a size wrong by ten times, which must be caught.
- **What it finds:** software errors, in about ten minutes of each of two days. **It cannot find a vendor error**, since both readers read the same file, nor an error that builds up over hours between snapshots.

### 2. Check 3 when only M fails — code for the pause, rule for the decision
- **Only M under 90%** on a timed day: the run pauses with the words **"price alignment unresolved"**. It prints, for that coin-day only: W, M, M against the quote before, F at 100 ms, N, and the share of used orders whose first price equals the best price on the other side.
- **What is then looked at:** (1) file names and checksums; (2) the sides, by the other-side share; (3) snapshots and seconds not known; (4) rows out of time order and F; (5) the size check of section 1; (6) where the match peaks when the trades are shifted, which is table T3 of the diagnostic on that day and needs its own yes from the owner.
- **The owner may let the run continue on the same commit** only if the peak is within 20 ms of no shift and the other-side share is under 5%†. Otherwise it is a full stop.
- **The failing value stays in the coin-year's figures.** The 90% is never lowered after it is seen.
- **Any other failure of check 3 stays a full stop.**
- **†My addition, one line:** BTCUSDT 2026-10-01 must give again the diagnostic's figures (all rows 55.85%, W 99.15%, M 98.81%, 424,118 used orders). If not, full stop: the build has changed something.

### 3. Detector B under the two shifts, event by event — code, read only at completion
- Each shifted run (+100 and −100 ms) is matched one-to-one with the main run: same coin, day, side and price, nearest in time within 1 second, the earlier one on a tie.
- **Reported per coin, year and shift:** the share of main events with a partner, and the share of shifted events with a partner.
- **Descriptive only.** The 20% count rule and every label stay as they are.
- A row with no events in all three runs also carries the words **"timing untested"**.
- The identities stay inside the sealed output until every coin-day is complete.

### 4. Flags on the years the decision rests on — code for the flags, rule for the rest
For BTCUSDT and ETHUSDT in 2025 and 2026 (48 coin-days):
- **A day is flagged** if F at 100 ms is above 5%.
- **A coin-year is flagged** "exact alignment unverified" if its median update gap is above 50 ms.
- **The run goes on.** Flagged days stay in every figure, and no other day or year is chosen.
- **No positive decision until each flag is explained.** Explained means a written comparison with a second, independent record of the best prices for that time. Which record is used is proposed then and needs the owner's yes. A second calculation from the same file does not clear a flag.

### 5. The decision rule, fixed before any count is read — rule only
BTCUSDT and ETHUSDT are **one** candidate: detector B at 15 minutes.
1. **After stage 1:** B must be `RELIABLE` on both coins in both 2025 and 2026. If not, stage 2 is not requested for it.
2. **After stage 2, if the owner approves one:** each coin by itself must meet the unchanged guide at 15 minutes, on all its days.
3. **Older years.** Each coin must also meet the guide on its 2025 and 2026 days alone. This second figure can only hold a result back; it never rescues one that fails on all days. So a pass that rests on older years, whose alignment change 1 cannot judge, does not count.
4. **No picking a winner.** If only one coin passes, the candidate stops.

| Result | When | What follows |
|---|---|---|
| **Alive** | 1 to 3 hold, no flag is open, no required coin-day is missing | The next approved step |
| **Closed** | With the data complete, a required label is not `RELIABLE`, or a coin misses the guide | The route ends for this round |
| **Insufficient evidence** | A required coin-day is missing; a flag is not explained; or a required coin-year says "too few orders" or "no events" | No positive decision and no forward place used. It is not called a failure |

### 6. The exact wording of W, M, F and N — code, it pins the build of change 1
- **Orders:** consecutive rows in file order with the same side and the same exchange time. On a tie the trade comes before the update. The used order is the first one in each interval in which the book is known. This is a way of grouping rows; the file does not show that a group is one customer's order.
- **W** counts every raw row of a used order that is at its first price. **M and N** count each used order once. **F** counts every raw trade row, also those outside known intervals.
- **A coin-year's share** is the sum of what is counted over its days divided by the sum of what could be counted. Limits are tested on unrounded values. A figure with nothing to count is "not available" and its condition is not met.
- **Also printed, for information:** M against the quote before the order alone. A quote published after a trade helps to judge alignment, but nobody could have traded on it.
- **Self-check:** a synthetic case with unequal numbers of first-price rows per order, so that a W counted once per order cannot pass.

### 7. What was known when change 1 was chosen — record only
Change 1 says it was made "after one value was seen on one day". **That understated it.** In full:
- The 55.85% was known before the diagnostic was designed.
- The diagnostic, the owner's "under 70%" change and the 100 ms reading rule were fixed before it ran.
- **Change 1 was chosen after all of tables T1 to T7 for BTCUSDT 2026-10-01 were known**, and after the synthetic results of project control and Lane R.
- New choices made then: 1,000 ms, 1,000 used orders, 50 ms, the 5% limit on F for a year, and M as a condition of the label. 90%, 100 ms, 50,000 and 10% had been used in the diagnostic.
- BTCUSDT 2026-10-01 is a regression check. ETHUSDT 2026-10-01 is the only unseen timed day.
- Stage 0 had already read BTCUSDT 2020-01-01 and 2026-12-01 for file and timing facts, and file names and sizes were known for the whole plan. The two timed days were picked for their size. Nothing had shown them to be the cleanest; "the best days" was my assumption.
- **What the diagnostic supports, exactly:** on BTCUSDT on 2026-10-01 the old all-rows check was too strict, and the used orders agree well with the best prices. Sizes, missed updates, the exact order of events and the deeper book remain unverified.

### 8. A speed test by hand — no pilot code; a rule
- **Before the first alert the owner names:** his watch hours, the days (at least three†), the order form he would really use, and the size he would type.
- **Exactly 20 practice alerts,** each at a random second inside those hours, drawn by the machine and not shown to him. Each names BTC or ETH and a side, both drawn at random. **No market signal, no account connected, no order sent.**
- **Start of the clock:** the moment the alert is sent, logged to the second.
- **End of the clock:** the form is filled in for that coin, side and size, one tap from sending. He takes a **screenshot** of it; the phone stamps the screenshot to the second. Nothing is sent.
- **Missed:** no screenshot within 120 seconds counts as over 120 seconds.
- **The rule:** sort the 20 times. **If the 15th fastest is above 118 seconds, the route by hand is closed.** 118 is the approved limit of 120 seconds less the 2 seconds for sending, with detection taken as zero.
- **One way only.** A pass fixes nothing: the full delay of the approved text (issuecomment-8028748339, section 8) is still measured later.
- **Timing.** It can run while Lane R builds. It must be finished before the long run is restarted. If it fails, the owner decides whether the pilot still runs as description only; no automated route replaces it.
- The PC and the phone both keep network time; a second or two between them is the limit of the measurement. Sending the alerts may need a small sender. It reads no market data.

### What does not change
- **Detectors A, B and C and all their thresholds.** The 95% and 90% limits and every other limit of change 1. One candidate. 15 March and 30 June 2027.
- **Stage 1 stays stopped; stage 2 is not approved.** No count is read before every coin-day is complete.
- **Left for later texts:** the tables after costs and the rule for the first tradable quote (stage 2 text); the run-time projection; the 5 ms statistic.

### Decision for the owner
**Approve change 2 to `l2-free-pilot-v1` as written above?** It adds checks, flags, a decision rule and a speed test by hand. It starts no pilot run and no download.

**Owner: reply "l2-free-pilot change 2 approved", or give changes.**

---
_Prepared by Claude (research and statistics review). A proposed change: no code, no data read, no run. No detector or detector threshold is changed, and the stage 1 run is not restarted._


---
_Generated by [Claude Code](https://claude.ai/code)_
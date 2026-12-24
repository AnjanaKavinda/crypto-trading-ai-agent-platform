<!-- claude-note:l2-free-pilot-clarification-3 -->
## `l2-free-pilot-v1`, clarification 3: Lane R's five open points

**This is the fourth fixed text for stage 1.** The approved text (issuecomment-7993440803), clarification 1 (issuecomment-8030445432) and clarification 2 (issuecomment-8031859485) are not edited. The five points are in issuecomment-8033049282.

- **Every answer below is within the approved text. Nothing here needs the owner's approval.** No threshold, label rule, detector or buying guide changes.
- **P3 replaces words I confirmed in clarification 2** (the first of the five defaults under Q6). **P5 changes Lane R's default.** Section 2 states one general rule that P4 and P5 both need; it goes one step beyond what was asked.
- Fixed before any count exists. No real data has been read.
- **The stage 1 run is not started or approved by this text.**

### 1. The five points
| | Answer | Reason |
|---|---|---|
| **P1** After an event (A and B) | **Default confirmed: evidence is used once.** Within the approved text | After any event, kept or dropped, detector A starts a new window at the event time if `p` is still the best ask and large, with a new `S0`. For detector B a new stretch must begin after the event time. Letting the same trades count again would let one burst of trading make two events |
| **P2** Detector C's fall | **Default confirmed: smaller than the wall's peak size.** Within the approved text | The same sentence of the approved text already measures the wall by "its peak size". A wall that grew and then shrank has fallen |
| **P3** A wall that appears after a quiet moment | **The alternative. It replaces the confirmed words.** Within the approved text | Below |
| **P4** After the last book row of a file | **Default confirmed: the book is not known, everywhere.** Within the approved text | A book that has stopped arriving cannot be told from a quiet one. Counting it as known until midnight would score a broken file as good. Section 2 gives the general rule |
| **P5** Detector A's window at a snapshot | **Changed: the window ends there with no event.** Within the approved text | Below |

**P3, exactly.** The approved text says the size "rises from below 2× `m` to a large level within 1 second". That is about time, not about how many updates happened to arrive.
- **A size, and the typical size, hold from one update until the next.**
- At an update where the level's size is at least 10× `m`, the rise counts if, **at some moment in the 1 second before that update**, the size then in force was below 2× the `m` then in force, and smaller than the size now. The moment just before the update counts.
- So a wall that appears in one step counts, however long the book had been quiet before it. In the full view this adds events only after a silence of more than 1 second.
- **The recorder-like view follows the same words** with grid times. The two views now use one rule.
- **This replaces, in clarification 2, the first default confirmed under Q6:** "the size is below 2× `m` at one update and at least 10× `m` at a later one, at most 1 second apart". The other four defaults under Q6, and the added line about the fall, stand.
- Only moments at which the book is known count (section 2). A level first seen at a snapshot has still not "risen" (clarification 1).

**P5, exactly.** A snapshot after the day's first one means the vendor's connection restarted. Nobody saw whether `p` stayed the best ask in between, and trades may be missing.
- **A detector A window that is open when such a snapshot arrives ends there with no event.** This is the rule clarification 1 already gives for detector B's windows and detector C's walls.
- **A new window may start at the snapshot** if `p` is then the best ask and a large level. Its `t0` is the snapshot's time and its `S0` the size then. No trade from before the snapshot counts toward it.

### 2. One rule for "the book is known"
P4 and P5 are the same question: when did we really see the book? The approved text says the book is known from a snapshot onward. This reading only narrows that, and can only remove events and good seconds, never add them.
- **The book is known from a snapshot up to the last book row before the next snapshot, or before the end of the file.**
- **It is not known:** before the day's first snapshot; from the last book row before a later snapshot until that snapshot; and after the last book row of the file.
- **Between two book rows with no snapshot between them, it is known,** and every size holds (P3).
- **This applies everywhere:** the share of good seconds, the trade check, the random second, the saved mids, and the coverage shares, which are taken over seconds whose book is known at their start.
- **No event can have its time at a moment when the book is not known.** An event completed by a trade after the last book row before a snapshot, or after the last book row of the file, is void. A void event is not kept, is not saved, and does not start the 10 minutes.
- **Reported per coin and year, beside the integrity share:** the number of snapshots after the first, and the seconds not known for each of the three reasons.
- **Why I add it:** without it, a trade arriving while the connection was down could complete a detector A event on a book that was no longer true, just before the snapshot that ends the window. In the corrected stage 0 the longest silence on 2026-12-01 was 1.6 seconds across ten snapshots, so the cost should be small.

### 3. Lane R's two readings
| Reading | Answer |
|---|---|
| Under the 10-minute rule an event is kept if it comes at least 10 minutes after the last **kept** one | **Correct.** Within the approved text. It gives exactly "at most one in any 10 minutes". Counting from dropped events would silence a price for as long as it stayed busy |
| The median update gap for a coin and year is taken over all its gaps pooled | **Correct.** Within the approved text, which asks for "the median gap between book updates" per coin and year. It must be the exact median, not an estimate |

---
_Prepared by Claude (research and statistics review). Clarification text only: no code, no data read, no run. The stage 1 run is not started or approved here._

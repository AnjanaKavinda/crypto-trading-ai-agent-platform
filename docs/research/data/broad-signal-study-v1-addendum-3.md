<!-- claude-question:broad-signal-study-addendum-3 -->
## `broad-signal-study-v1`, addendum 3: a middle shelf for modest signals (the one text to approve)

**Written on the owner's direction of 2026-12-27 (issuecomment-8120765495), after part 1's results were seen and before any result of part 2.** It adds a third outcome between "picked" and "not picked", and a way to follow modest signals on paper as one group. It changes no signal and no rule for the three picks. No code written, no data read.

### 1. My plain view
- **The owner has a point.** As approved, a real but modest signal (a Sharpe of 0.8 a year after costs) ends up followed about 1 time in 11. The plan was built to avoid false hopes, and it throws away most modest truth to do so.
- **Lowering the bar for single rules is the expensive way to fix it.** There are about 100 of them, so a lower bar lets in many lucky ones.
- **A better way: judge whole families as well as single rules.** A family is, for example, "all trend signals on 4h", taken together with nothing chosen inside it. There are only about 30 families, nothing is fitted, and no best member is picked, so luck has far less room. A family is also closer to what the owner asked for: steady, and not resting on one clever rule.
- **No rule can tell a modest signal from luck quickly.** That is the price of the middle, and section 5 states it in numbers.

### 2. Three shelves after the unseen test
| Shelf | Who can reach it | What it needs on the unseen data (all 13 coins, 1.5× costs) | What it allows |
|---|---|---|---|
| `PASS_TO_FORWARD` | A single pick | Unchanged: statistics rules v3 | A forward test |
| `PROMISING, NOT PROVEN` | A pick, the group of picks, a family book | Unchanged | Paper following |
| **`GOOD CASE`** (new) | A pick that missed the label; a family book | Above zero in total and in at least 7 of 13 coins, with a score of at least 1.0† | Paper following, in the group of section 4 |

A score of 1.0 is reached by about one worthless candidate in six. **No shelf below `PASS_TO_FORWARD` is a claim of an edge, and none allows live use.**

### 3. Family books
- **A book** is one family of the library (the letter of the ID: T, B, P, R, U, L, D, F, M, C) on one timeframe. Its members are all units of that family and timeframe that can be picked, except one bound to a single coin. It needs at least two members; by my count that gives 31† books.
- **Nothing is fitted.** Each member trades at its default hold, with the standard stop, both sides, all hours, and has an equal share of the book.
- **Every book gets its rows in the table,** good or bad.
- **Up to three† books go to the unseen test,** highest score on 2022–2024 first, at most one per family. A book qualifies only if, at 1.5× costs on those years: its score is at least 1.0†; it is above zero in at least two of the three years and in at least 4 of 7 coins; it is above the market by the approved measure; and half or more of its trades keep to the cost cap.
- **One read, one counted trial for each book.** Only the book's own figures are opened on the unseen data, not its members' rows. With three picks that is at most six trials in this round (65 → 71 of 100).
- **What I knew when writing this:** part 1's results. Ten of the units in these books have been seen, and the 4h breakout and pullback books each start with a member that did well. The rule is mechanical and I did not shape it around them, but the reader should know.

### 4. Following on paper, as one group
- **Members:** everything on the two lower shelves after the unseen test, picks and books alike, each with an equal share. This widens the group of addendum 2.
- **New days only,** from the day after the unseen report. Nothing is filled in backwards.
- **Shown to the owner:** for each member and for the group: present positions, the result after costs, the figure "above the market", the largest fall and the next review date. Every screen says **"Followed on paper — not proven"**.
- **Reviewed every 12 months.** A member leaves if its result on the new days is below zero and its score on the unseen data and the new days together is under 0.5†. Nobody joins except through a later round.
- **The group stops** at a fall of 25% from its highest value, or on the owner's word.
- **It is a record, like VT-EMA:** no forward place, no claim. Its start needs the owner's yes after the unseen report.
- **Live use is not opened by this text.** Whether the group is ever traded, and how small, is a later decision of the owner alone, with the record and the odds below in front of him.

### 5. What each choice costs in false hopes
From a simple model of my own; rough figures.

| Way | A real, modest signal ends up followed | Worthless ones followed in a round, if nothing at all is real |
|---|---|---|
| The plan as approved | About 1 time in 11 | About 0.15 |
| A longer list of single rules (eight, bar at 1.0) | About 1 in 4 | About 1.2 |
| **This text: family books, with `GOOD CASE` for picks** | About 3 in 10, and 4 in 10 if the family works as a whole | About 0.7 |

- **In plain words:** with this text, in about two rounds of three something worthless will sit on the list, if nothing is real. With the longer list of single rules it would be more than one every round.
- **What the group is likely worth.** If half of its members are real, a Sharpe of about 0.5: steady when it works, with a losing year about 3 years in 10. If a third are real, about 0.35.
- **What a year on paper will say.** A worthless group is up after a year half the time; this group, if half real, about 7 times in 10. One good year is weak evidence, and the review rule is written with that in mind.
- **A family dilutes.** If only one member of a family is real, the book hides it, and the single-rule picks are there for that case.

### 6. What does not change
- The three picks and every rule for them; the label and its level; the group of picks at 0.05.
- Statistics rules v3 for any claim: 0.5%, 1%, five forward places.
- Every signal, hold, stop and cost; the unseen window; the final hold; the marks.
- No live trading, no key, no order path.

### 7. What Lane R builds
1. The books: members at their default holds, equal shares, their rows in the table.
2. The ranking of books and the sealed read of up to three on the unseen data.
3. The `GOOD CASE` shelf in the unseen report.
4. Later, with its own yes: the paper record of the group.

### Decision for the owner
**Approve addendum 3 to `broad-signal-study-v1` as written above: the `GOOD CASE` shelf, family books with up to three read on the unseen data, and the rules for following the group on paper?**

**Owner: reply "broad-signal-study-v1 addendum 3 approved", or give changes** (for example a bar of 1.28 for fewer false hopes, or fewer books).

---
_Prepared by Claude (research and statistics review). A proposed addition: no code, no market data read, no run._


---
_Generated by [Claude Code](https://claude.ai/code)_
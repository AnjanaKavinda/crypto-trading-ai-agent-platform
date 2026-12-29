<!-- claude-question:t1-ideas-old-years-v1-addition-1 -->
**PROPOSED, NOT APPROVED**

## `t1-ideas-old-years-v1`, issue 4: addition 1 (corrections of wording and a build checklist; no rule changed)

**2026-12-29.** This addition belongs to the fourth issue of `t1-ideas-old-years-v1` (issuecomment-8173929972, body sha256 `7cc891b6cb75bc9733e3aba36acbfec7b3fcc5fdf0529a145e1506dc0e58c031`). That text is not edited. It follows the outside reviewer's second review, which approves the fourth issue for the build as written. **No version, line, number or stage changes.** Where this addition and the fourth issue differ in wording, this addition holds.

No code, no run, no market data read, nothing from 2025 on opened.

### 1. Two sentences about version 2b are corrected
- The table of section 3 says a winner kept past day 10 "should give back little", and the text below it says the moved stop "only makes that rare". **Neither is known.** They are replaced by: **"The stop moves to the entry price. The trade can give back all of its open profit, and it can end below zero after costs, funding or a gap."**
- Example: a buy at 100 that stands at 130 on day 10 and then falls back to 100 has given back the whole 30, and after costs and funding it ends a little below zero, without any gap.
- How often this happens is exactly what the study shows. The rule of 2b itself is unchanged.

### 2. Chance figures of sections 4 and 6
- **Section 6, "with half that gain, about 20 in 100" is wrong. It is about 16 in 100** in the model given there. The outside reviewer and project control each calculated 15.6.
- **Section 6, "from about 16 in 100 to about 17 in 100" is withdrawn.** A correlation of 0.9 between each version and T1 does not say how the versions move with each other, so the figure cannot be repeated. What stands: more candidates mean more chances of a `PASSED` by luck, and that is the reason for 1.5.
- **Section 6, the example "loses 50 where T1 loses 300 is Better":** it should read "can be called Better, if it is also ahead in each account and reaches the difference score". The point stands: such a version is still a loser, and its own word decides that.
- **Section 4, "1 in 20 to 1 in 40" and "1 in 6 to 1 in 11":** the outside reviewer repeated the model and found the same scale (about 2.3 to 4.7 in 100 for one version). **They are illustrations.** They leave out the real daily score, line A6 and the choice between 2a and 2b. The figure for "at least one of four" assumes independent versions and is rough.
- **All of these are estimates beside the rules. None of them is a line, and none changes a line.**

### 3. The reference to the T1 plan
Section 6 says the rules for the versions and T1's own lines "are fixed in the second issue of `t1-new-years-v1`". **It now reads: in the issue of `t1-new-years-v1` that the owner approves,** which is to be the third issue or a later one. That approval still comes before the old-years run of this study.

### 4. Build checklist for Lane R (clarifications of what the fourth issue already fixes)
**Version 2b at day 10**
- For a checkpoint at 12:15 UTC, the decision uses the 15-minute candle that closes at 12:00.
- If the old stop is touched between 12:00 and 12:15, the trade ends at the stop and nothing is extended.
- If the trade is extended, the new stop is checked from the candle that opens at 12:15.
- When an exit at the checkpoint and a new signal fall on the same moment, the freed place and the order of events are handled as the hand view handles any exit at that moment. Nothing new is defined.
- Tested for buys and for sells, including a plain stop at the entry price that ends below zero after costs.

**Version 3a and the random accounts**
- For a signal candle that closes at time t, the 31 closes are the scheduled 4h closes from t minus 124 hours to t minus 4 hours. **A gap is not bridged by reaching further back.**
- "Not listed long enough" and "a candle is missing" are reported as two different reasons.
- The same rule of who is ranked holds for 3a and for every random account.
- This is for the ranking only. It loosens no existing check of the files, and a missing candle while a trade is open stays under the hand view's existing rules.
- The generator, its version, the order of the moments, the drawing routine and a small synthetic example with its expected draws are fixed before any real data.
- Line A6 holds when exactly 900 or more of the 1,000 totals are below the version's total. A tie with a random total is not "below".
- A6 is judged for each account by itself, in its stage. There is no random line for both accounts added. Where a figure for both accounts is shown, replica number n of one account is paired with replica number n of the other.

**What is reported**
- Unchanged T1 in full, and unchanged T1 with the cut last entry date, are two different lines of the report and are named apart.
- For 2a and 2b, "the ten best trades" and "what was given up" are measured against the T1 with the cut last entry date.
- Trades are matched by coin, side and signal time. The difference is: the changed results of trades both took, plus the trades only the version took, minus the trades only T1 took.
- Where stage B is not run for a version, its figures for both accounts added are "not available".
- The "smaller T1" of section 5 is a description. It cannot separate every effect of trading less.

### 5. What stays exactly as in the fourth issue
The four versions; lines A1 to A6; the two stages; "at most one per idea"; no fallback after stage B; the exception for the six check coins; the first check against the saved lists; no counted trial; one round only.

---
_Prepared by Claude (research and statistics review). A text only: no code, no market data read, no run, nothing from 2025-2026 opened. Not financial advice._


---
_Generated by [Claude Code](https://claude.ai/code)_

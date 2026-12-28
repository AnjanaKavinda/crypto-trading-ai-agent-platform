<!-- claude-question:all-weather-plan-v2-addition-1 -->
## `all-weather-plan-v2`, addition 1: the form "with trend and volume" (for the owner to approve)

**In one line:** yes to one more fixed form in the step 3 table, yes to two information lines in the paper record, and one small description that separates trend from volume without creating anything that can be chosen. The approved text (issuecomment-8140887302) is not edited. No code, no run, nothing from 2025–2026 opened. I read the posted result note (issuecomment-8141218459) only. **Every number I chose is marked †.**

### 1. My plain view of the result
- **It is worth one form, and no more than that.** Trend and volume (B) is simple, the owner can check it by hand, and it cuts the number of trades.
- **It is not evidence yet.** It was found on these same years. The 17 cases share entries and dates. B on the 48-candle break is C1, whose result was known when the idea was written. In 2024 it helped in 8 of 17 cases only, and the filtered trades still lose in wild markets.
- **It was tested on three entries that trade with the move, on 4h.** Nothing is known about it elsewhere.
- **Company is dropped for this round.**

### 2. The new form in the step 3 table
- **Definition:** B exactly as run in `confirmation-study-v1` (commit `7b2c5b2e`), on the unit's own timeframe, at the unit's signal candle.
- **Where:** every pool unit whose signal is a candle of one coin on 1h, 4h or 1D. Weekly, fixed-time and pair units get no such form. A unit that already contains the condition is marked so.
- **Only B as a whole.** No form "B and no new trades while BTC is falling", and no half of B.

### 3. The choosing rule with three forms
- **Order:** a unit is taken as it is if that qualifies; if not, in the form "no new trades while BTC is falling"; if not, in the form "with trend and volume". The simplest form that qualifies is the one it keeps.
- **A filter may not remove a requirement.** A market type in which the unit as it is has 10 days with a signal counts as failed for the B form if the B form has fewer.
- Everything else in step 4 is unchanged.

### 4. What it costs in luck
- **At most half as many chances again:** three forms a unit where there were two. The forms share trades, so it is less than that.
- **For B the cost is higher than the count says.** We already know B helped on these years for three 4h entries, so B forms of such units will tend to qualify on the old years. **A B form that qualifies there has shown nothing.**
- **The layers are the protection.** If the chosen book holds a B form, the read on the six check coins also reports one separate sentence: did the trades with B earn more per trade after costs than the same unit's other trades? That is the first look at B on coins where it has never been read. It uses the same single read and no further trial.
- **For a later read of new years,** note that C1's buys on 4h belong to the group for which M6's failed read stands (issuecomment-8136189251, section 4). That read needs the owner's own yes anyway.

### 5. The paper record: two more information lines
- **T1 on 4h and T3 on 4h:** each trade is marked at its entry as "with B" or "without B", and the record shows the result per trade of both sets. It is a mark on the member's own trades, not a second book.
- **Never judged, never promoted from the record.** Only the group of three is judged.
- **No such line for R2.** B was tested on entries that trade with the move, where volume shows that others join. R2 trades against the short move, so high volume there supports the move R2 bets against. The reason does not carry over, and R2 has its own trend condition already.

### 6. Trend and volume apart: one description, nothing to choose from
- **One table from the trade list the confirmation study already produced:** the trades of B1, T5 and L4 on 4h divided four ways, by trend yes or no and volume yes or no, with the result per trade after 1.5× costs, by year and in the owner's hours. Data already seen; no counted trial.
- **Why it is worth it:** if the trend half does all the work, B is close to "trade with the trend", which the units and the falling-market form partly hold already. If volume does it, that is new.
- **Fixed now: whatever it shows, neither half becomes a form.** A half that looks good needs a new text. Separating them inside the step 3 table would be one search too many.

### Who does what
- **Lane R:** adds the B form to the step 3 table and to the choosing rule; adds the sentence of section 4 to the read on the six check coins; makes the four-way table of section 6.
- **Queue chat:** adds the two marks to `hand-paper-record-v1` in PR #849 and records the owner's answer.

### Decision for the owner
**Approve addition 1 to `all-weather-plan-v2`: the form "with trend and volume" in the old-years table and the choosing rule, the two information lines for T1 and T3 in the paper record, and the four-way table for information only?**

**Owner: reply "all-weather-plan-v2 addition 1 approved", or give changes.**

---
_Prepared by Claude (research and statistics review). A proposed addition: no code, no market data read, no run, nothing from 2025–2026 opened._


---
_Generated by [Claude Code](https://claude.ai/code)_

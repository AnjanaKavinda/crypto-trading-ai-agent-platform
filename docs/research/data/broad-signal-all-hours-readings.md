<!-- claude-note:all-hours-paper-record-v1-readings-note-1 -->
**PROPOSED, NOT APPROVED.** For the owner's and Astra's review. No approval is recorded by this comment.

### Readings note 1 of `all-hours-paper-record-v1`

Statistics lead, 31 December 2026. It answers the builders' 16 questions before the build (Lane R's project file, sha256 `2568f0dad74d5d6526db64250a883cba16a2d31583368bf1117e1965a7dd6669`) from the approved text: issuecomment-8244978460, third issue, body sha256 `a401b401b498987c2a644eb50f713ce3405f313f63014bf8b5dbf86ebc676e1e`, approved as rules only in issuecomment-8246405113. The approved text is not edited. No market data was opened. No account, trading rule or member changes. Every number chosen here is marked †. Not financial advice.

**Each reading says what it is:** "explains" (the text already says it, this is its exact form) or "adds" (the text is silent and this fills the gap; these need the owner's yes).

### In short

- **All 16 proposals of the builder are taken, four of them made stricter** (1, 3, 4 and 9).
- **Seven readings add something:** 5 (the border between "late" and "rebuilt", a clock limit), 6 (one message for one signal across both records), 8 (the first candle), 10 (when the own-money flag is looked at), 13 (how long a missing candle is asked for), 14 (a corrected answer), 16 (the fixed sentences).
- **One limit to know:** the exchange's order minimums stay those of the running record's freeze for all 24 months (reading 12). That follows from the text; it is named so that nobody is surprised.

### A. Hidden results

**Words used here.** A "protected trade" is a trade of the running record that is open and has no saved note. A "protected coin" is its coin. A trade of this record is "held back" while reading 2 says so.

**1. An account's answer in a protected coin. Explains, with one small addition.**
- For a signal in a protected coin, each account's answer (taken, or left out and why) reads "after your note", in the second message, on the screen and in every list. Reason: "taken" would show that the account's earlier trade in that coin has ended, and the text holds back every exit in that coin.
- For other coins the answers are shown. While anything is protected, a refusal by the risk limit or the value limit reads only "a limit was reached", without amounts and without naming which limit. (Addition: the text does not name this case. The running record's own screen shows such answers, so this is stricter than it must be, on purpose.)
- Stricter than proposed: the count of open trades of an account is not shown while one of them is held back.

**2. Which trades of this record are held back. Explains.**
- Held back: every trade in the protected coin, in any of the four accounts, that was open at the protected trade's entry or was entered after it.
- Not held back: a trade in that coin that ended before the protected trade's entry. It cannot show how the protected trade is doing, and its result was already visible.
- The text's words "no exit and no result of a trade in that coin" are read by their stated purpose in the same sentence: "nothing of this record may show how it is doing".

**3. Partial result, or not shown. Explains, made stricter.**
- Shown as "partial result": the sum of the ended trades without the held-back ones, with the number of held-back trades. **That number counts open and ended held-back trades together and never says which are which.**
- Not shown at all while a held-back trade counts in it: the account's value, its largest fall, the difference between A and B, the date of a 75% mark, the own-money flag and its ratio, D less C and its five largest differences, and the monthly descriptions that hold such a trade.
- Daily values of days before the protected trade's entry stay visible.
- A partial result never changes while the trades it leaves out are held back, so its movement gives nothing away.

**4. A result set free later. Explains, made stricter.**
- It is set free only by the running record's own rule: his note is saved, or that record's trade has ended and it shows the result itself.
- The ENDED message goes out then. It begins with "held back until it could be shown" and gives the real exit time. It is not "late": the program was in time.
- Stricter than proposed: all held-back messages of one protected trade go out together and in time order, the totals are shown in full only after the last of them, so that no half-released total stands in between.

### B. Times and marks

**5. "Late", "rebuilt", "unknown". Adds the border and one number.**
- "In time": saved strictly before the planned entry (the text).
- "Late": the round of its own close ran, but the signal was saved at or after the planned entry.
- "Rebuilt": the round of its own close never ran; a later round worked the signal out.
- "Unknown": the proof of the saving time is missing, **or the computer's clock was more than 60 seconds† away from the exchange's at that round.**
- A mark is written once and never changed, as the text says.

**6. "Calculated" and "published", and one message for one signal. Explains; the last three points add.**
- Calculated: saved in this record's own file. "In time" follows this alone.
- Published by the program: first given out by the API, to the message job or to the screen.
- Accepted by the phone service: that service's own answer.
- The three are kept apart, as the text demands.
- **One message for one signal.** The running record and this record hear the same T1, R2 and T3 signals. So NEW is sent once for a signal, and ENTERED or NOT TAKEN once, each with one line for the running record and one for this record with its accounts. This fits the text's "two short messages for every signal". A line that must stay hidden reads "after your note"; the other line stays as its own record's rule allows.
- **ENDED:** one message for each different exit time of a signal's trades; accounts that end at the same time stand in one message. The message's name is the signal's name, the stage and the exit time. The text names "the account and the exit"; this serves the same purpose (C and D can end at different times, and nothing is sent twice) with fewer messages.
- Switching on any message of the running record is not approved by this note or by the text.

**7. "Seen by him before the planned entry". Explains.**
- Only his own saved note for the same signal in the running record counts: his answer "seen in time: yes". The moment he saved it is shown beside it.
- His answer "no" reads "not seen in time". No note, and every signal the running record did not take: "not known".
- It is his own statement, not a measurement. Notes saved before and after the phone messages are switched on are shown apart.

**8. The first candle. Adds a border.**
- A signal counts if its candle closes at S or later. The candle that closes exactly at S counts; its planned entry is S plus 15 minutes. This is what the running record's program does, and the text says "as in the running record".
- The second list starts one candle later by its own approved text. That difference stays.

**11. Months. Explains.** UTC months, for signals and for results. S and E are UTC.

### C. The comparison and the flags

**9. "Displaced by a night trade". Explains, made stricter.**
- Yes only in two cases: (a) A's reason is "the same member already has a trade on this coin" and that trade came from a night signal; (b) A's reason is the risk limit or the value limit, and with the same open trades less those from night signals the signal would have fitted.
- **This is a check of that one moment.** No account is counted again without the night trades, and the word says nothing about what A would have earned.
- Stricter than proposed: where both a night trade and a day trade that B does not hold were needed to reach the limit, it stays "a day trade taken only by B".
- The list of A's open trades is saved with every refusal.

**10. When the own-money flag is looked at. Adds the moments.**
- The account's value is taken at every planned entry and at every UTC day's end, at the last finished 15-minute close, open trades included.
- If the open entry value is above it then, the account and all trades open at that moment are flagged. A flag once set on a trade stays.
- The highest ratio is the highest of these moments. Between them nothing is looked at; the report says so.

**12. The exchange's minimums. Explains.**
- Those of the running record's freeze record, for all 24 months, in all four accounts. The text says the rules "are those in the running record's freeze record, taken over and not chosen again", and account B is "the running record's rule, exactly".
- **Known limit:** if the exchange changes a minimum or a step during the 24 months, a paper trade can have a size that could not be placed then. The report names the date of the frozen minimums on every issue. Nothing is recalculated.
- The second list uses the version valid at each entry, by its own text. That difference stays.

**13. A missing candle. Adds one number.**
- A candle is missing when the exchange answers with a later candle of that coin and step but not with this one.
- The record goes on by the running record's fault rules: the last known price; no entry without the entry candle. What follows is marked provisional.
- The candle is asked for again for 7† days. If it comes, the accounts are counted again in time order. After the 7 days the state is final, and a candle that comes later is logged and not used.

**14. A recount that changes an answer already sent. Adds.**
- The recount counts. The first answer stays saved beside it and the screen says "changed after it was sent".
- One correction message goes out only if "taken" and "left out" changed places, and only as far as the hidden-results rule allows.
- The time marks of reading 5 are never changed by a recount.

**15. "Every look is entered in the exposure log". Explains.**
- One entry at the start: the owner sees this record's results as they come, on the screen and the phone, for 24 months.
- An own entry for every other use: each monthly report, each look by a thread or by the outside reviewer, each time a figure of this record is named in another text.

### D. The fixed sentences in NEW messages (reading 16). Adds.

The text asks for "the strategy's result on old years in the hand view with its number of trades, and 'nothing passed'". The sentences are fixed here and go into the freeze record word for word. **All figures are his hours, seven coins, 1,000 USDT, costs at 1.5 times. None is an all-hours figure: in this form the night was never tested.** The only look at night signals is the one the plan names: T1 on the six check coins, older sizing, 365 trades, −9.82 USDT.

| For | Sentence | Source on #516 |
|---|---|---|
| T1 (accounts A and B) | "T1 on old years (2020-07 to 2024-12, his hours, seven coins): +1,182.74 USDT on 749 trades. On 2025-2026 it was not shown: −292.45 USDT on 687 trades, 13 coins. Night signals never tested (one look, six other coins: 365 trades, −9.82 USDT). Not proven." | issuecomment-8182430766 (old years); issuecomment-8219308594 (2025-2026); the plan, "In short" (the look) |
| R2 | "R2 on old years (2020 to 2024, his hours, seven coins): +263 USDT on [N] trades, largest fall 132. Never tested on new years. Night signals never tested. Not proven." | issuecomment-8140887302, step 2; [N] from the running record's freeze record |
| T3 | "T3 on old years (2020 to 2024, his hours, seven coins): +317 USDT on [N] trades, largest fall 275. Never tested on new years. Night signals never tested. Not proven." | issuecomment-8140887302, step 2; [N] from the running record's freeze record |
| C (T1, 10 days) | "T1 at all hours was never tested. In his hours on old years: +1,182.74 USDT on 749 trades. Not proven." | issuecomment-8182430766 |
| D (T1, 30 days) | "T1 with 30 days at all hours was never tested. In his hours on old years: +2,578.08 USDT on 716 trades, a figure picked after it was seen; it failed one fixed line. Not proven." | issuecomment-8182430766; issuecomment-8182842079, section 1 |

- **Two numbers are open, and I do not fill them by guessing:** the number of trades [N] of R2 and of T3. The approved plan gives their sums but not their trades. The running record's freeze record holds each member's own hand-view result on 2020 to 2024; Lane R reads [N] from that file at this record's freeze and names the file's sha256. If the sums there differ from +263 and +317, the freeze record's exact figures stand and the difference is named at the freeze question.
- "Nothing passed" is not used for T1 as it stands, because it would be wrong: T1 passed its check on six other coins (+494.61 USDT on 692 trades) and then was not shown on 2025-2026. The sentence gives the later, stronger result and says "not proven".
- **Which sentence a message carries:** a T1 message carries the T1 sentence and, as a second line, the sentence for D. The sentence for C says nothing the T1 sentence does not, so it is not repeated in the message; it stands on the screen beside account C. R2 and T3 messages carry their own sentence.
- The sentences are never changed after the freeze, whatever the record shows.

### What the owner is asked

One question: **approve readings note 1 of `all-hours-paper-record-v1`?** It adds seven small things (readings 5, 6, 8, 10, 13, 14 and the sentences of part D) and changes no rule of trading. It does not approve the build.


---
_Generated by [Claude Code](https://claude.ai/code)_

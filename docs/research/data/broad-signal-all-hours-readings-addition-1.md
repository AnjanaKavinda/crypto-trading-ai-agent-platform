<!-- claude-note:all-hours-paper-record-v1-readings-note-1-addition-1 -->
**PROPOSED, NOT APPROVED.** For the owner's review. No approval is recorded by this comment.

### Addition 1 to readings note 1 of `all-hours-paper-record-v1`

Statistics lead, 31 December 2026. It corrects part D (the fixed sentences) and one point of reading 3 of readings note 1 (issuecomment-8246539176, body sha256 `468d243c5b38a1bc2f91d596ffa24cdc3d6a892e2ae6d949d9bd36193c255431`, approved in issuecomment-8247090784). The approved note is not edited; where this addition differs, this addition holds, once the owner has approved it. No rule of trading, account or member changes. No new market data was opened: I read summary rows of one saved report of old years, results that were already seen. The figures and sources were checked by the reviewer. Not financial advice.

### In short

- **My mistake:** the note's sentences for R2 and T3 carry +263 and +317 USDT. Those are rounded figures from the plan of 27 December (issuecomment-8140887302, step 2), written before the final count existed. **In the record's own sizing the results are +78.99 and +53.35 USDT.** The sentences as approved would overstate both strategies.
- **The trade counts are found:** 329 for R2 and 680 for T3. So nothing in the sentences stays open.
- **T1's sentence is corrected too:** all three strategies now take their figure from one count, +1,163.45 USDT on 759 trades for T1. The figure +1,182.74 on 749 trades belongs only beside the 30-day figure.
- **The wording on the night is corrected:** all hours was counted once on old years with an older sizing. It is a look, not a test, and it cannot be set beside the day-hours figures.
- No sentence with +263 or +317 was sent or frozen anywhere.
- **A second correction, to reading 3:** the number of held-back trades is not shown, only the coin. The number itself could give an exit away (section 5).

### 1. The source

The saved report of `all-weather-plan-v2` on the old years: `hand-report.json`, sha256 `f29c4b81ac21f487af3f597eda06805d20cc43eefb87b333ebde207683e9d450`, code commit `153c8606`, labelled by itself "Data already seen. Nothing here has passed anything". Seven design coins, 2020 to 2024, costs at 1.5 times. Its rows "lead":

| Lead | Hand view (his hours, 5 USDT risk a trade, the limits) | Trades | Largest fall | All hours, older sizing | Trades | Largest fall |
|---|---|---|---|---|---|---|
| T1 on 4h, own exit | +1,163.45 | 759 | 236.63 | +1,564.92 | 1,243 | 398.70 |
| R2 on 1h, 24 hours | +78.99 | 329 | 31.30 | +597.85 | 865 | 146.51 |
| T3 on 4h, 48 hours | +53.35 | 680 | 73.05 | +585.35 | 1,131 | 285.77 |

- **First posted on #516** in issuecomment-8144827853 with the trades and the falls (rounded). The sums with three decimals stand in the freeze report of the running record, issuecomment-8148354851 (28 December 2026): 1,163.446, 78.990 and 53.346. Checked by the builder and the reviewer, reading only.

**The two T1 figures, and which stands where.**

| Count | Result | Trades | Used for |
|---|---|---|---|
| T1, whole window | +1,163.45 | 759 | the sentence for T1 |
| T1, last entry 1 December 2024 | +1,182.74 | 749 | only beside the 30-day figure +2,578.08 on 716 trades, which has the same last entry |

- **They are the same count, cut at two dates** (issuecomment-8182430766, rows "judged T1" and "judged T1, last entry 2024-12-01"). The second leaves out 10 trades entered from 9 to 20 December 2024, together −19.29 USDT; the other 749 trades are identical (the reviewer's check of the saved list, recount in issuecomment-8182431356). The cut was made so that the 10-day and the 30-day version stand side by side: both stop taking entries on 1 December 2024.
- **A reason I gave earlier in the project conversation was wrong,** and it is not used here: the two figures do not differ by a rule about late signals. Deciding by the entry time alone changed no trade (that result says so itself: "They differ in 0 trades").
- **So all three sentences come from one count,** the hand calculation of the report above, T1, R2 and T3 alike. Nothing needs to be said about R2 and T3 being counted another way.

### 2. What the report says about the night, and what it does not

- **The two columns cannot be subtracted.** They differ in the hours and also in the sizing and the limits. The report has no row "his hours, older sizing" for these three leads, so the pair that would show what the night did on the seven coins is not in it.
- What can be said: at all hours with the older sizing all three were above zero on the old years, with about 1.6 to 2.6 times as many trades and a much larger fall. Whether the extra trades at night added or took away is not shown.
- **So the seven coins show neither the same nor another picture than the six check coins** (T1 outside his hours: 365 trades, −9.82 USDT, older sizing; the plan, "In short"). That look split the trades by hour; this report does not.
- Such a split on the seven coins could be counted from the saved trade list of the same report. It would be a new look at old results and is not done here; it needs its own word.
- All of it is a look at data already seen. None of it is a test.

### 3. The corrected sentences

They replace the rows for R2 and T3 and the line above the table in part D. The row for T1 takes the whole-window figure; the rows for C and D name their last entry.

**The line above the table now reads:** "All figures are his hours, seven coins, 1,000 USDT, costs at 1.5 times. At all hours these strategies were counted once on old years with an older sizing (section 1 of addition 1); that is a look, not a test, and it does not show what the night adds."

| For | Sentence | Source |
|---|---|---|
| T1 (accounts A and B) | "T1 on old years (2020 to 2024, his hours, seven coins): +1,163.45 USDT on 759 trades, largest fall 236.63. On 2025-2026 it was not shown: −292.45 USDT on 687 trades, 13 coins. All hours: looked at on old years, never tested. Not proven." | issuecomment-8148354851 (sum); issuecomment-8144827853 (trades, fall); issuecomment-8219308594 (2025-2026) |
| R2 | "R2 on old years (2020 to 2024, his hours, seven coins): +78.99 USDT on 329 trades, largest fall 31.30. Never tested on new years. All hours: looked at on old years, never tested. Not proven." | issuecomment-8148354851 (sum); issuecomment-8144827853 (trades, fall) |
| T3 | "T3 on old years (2020 to 2024, his hours, seven coins): +53.35 USDT on 680 trades, largest fall 73.05. Never tested on new years. All hours: looked at on old years, never tested. Not proven." | issuecomment-8148354851 (sum); issuecomment-8144827853 (trades, fall) |
| C (T1, 10 days) | "T1 at all hours: looked at on old years, never tested. In his hours on old years, last entry 1 December 2024: +1,182.74 USDT on 749 trades. Not proven." | issuecomment-8182430766 |
| D (T1, 30 days) | "T1 with 30 days at all hours was never counted. In his hours on old years, last entry 1 December 2024: +2,578.08 USDT on 716 trades, against +1,182.74 on 749 with 10 days; a figure picked after it was seen; it failed one fixed line. Not proven." | issuecomment-8182430766; issuecomment-8182842079, section 1 |

- The running record's freeze report shows these sums for R2 and T3, so nothing is left open for the freeze.
- Which sentence a message carries stays as in the note.
- **Other places with +1,182.74:** the approved plan (issuecomment-8244978460, section 6) names the pair "+2,578.08 against +1,182.74". That pair is right as it stands and is not touched. In the approved note the figure stands only in the rows for T1 and C, both corrected here.

### 4. Where +263 and +317 stand today

| Place | What it is | Changed by this addition? |
|---|---|---|
| issuecomment-8140887302, step 2 (also in the repository as `docs/research/data/broad-signal-hand-plan-v2.md`) | The approved plan `all-weather-plan-v2`: "+263, largest fall 132" and "+317, largest fall 275" as what was known then | No. An approved text. It also says there that each member's hand-view result goes into the freeze record before the start |
| issuecomment-8246539176, part D | My readings note 1 | Not edited; corrected by this addition |
| The project's hand-over note of 28 December | A project file | No. For the Documents thread to know |
| The drawing of the 24-hour screen of 31 December (board AllHoursRecord, "What old years say") | A drawing, not built | No. The design thread corrects it after the approval |

- Not found: in the program code, in the screen's code, in the design's rules file, or in the phone-message drafts I searched. The desk was not looked at live.
- **Where the plan's figures came from could not be traced.** The hand-over note calls them "in the owner's hours, 2020-2024". No comment and no file that the reviewer or I could read holds them with their sizing, costs and trades. They are not to be quoted further, and nothing about the night is drawn from them.

### 5. Reading 3: no number of held-back trades, only the coin

- **The leak, found by the design thread:** accounts C and D hold at most one T1 trade in a coin at a time. If the screen says "1 trade held back" and later "2 trades held back", the first trade must have ended. That exit has to stay hidden. My reading 3 counted open and ended trades together; that does not help, because the step from 1 to 2 still shows it.
- **The corrected reading:** a partial result names only the coins whose trades are held back, for example "DOGE trades are held back". No number, per coin or in total. The coin gives nothing away: he knows which of his running record's trades wait for his note.
- **Does the approved plan allow it?** Yes. Section 5 of the plan says totals without protected trades "say how many trades are held back". The same section opens with: the hidden-results rule "wins over every other rule of this text about messages, screens, lists and reports". Here the two meet, and the plan itself says which one wins. So this is a reading under the plan's own order of rules, not a change of the plan.
- **It does change my approved note,** which said the number is shown. That is why it stands here openly for the owner's yes.
- The same holds for reading 1: no count of an account's open trades while one is held back. That stays as approved.

### What the owner is asked

One question: **approve addition 1 to readings note 1 of `all-hours-paper-record-v1`?** It does three things: it replaces the figures of R2 and T3 in the fixed sentences with the smaller, correct ones and gives T1 the figure of the same count; it corrects the words on the night; and it shows only the coin, not the number, of held-back trades. Nothing else changes.


---
_Generated by [Claude Code](https://claude.ai/code)_

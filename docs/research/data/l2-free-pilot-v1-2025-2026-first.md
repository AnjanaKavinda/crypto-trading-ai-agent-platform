<!-- claude-question:l2-free-pilot-download-block -->
## `l2-free-pilot-v1`: the download block, and the way forward (second issue: 2025 and 2026 first)

**Second issue, 2026-12-28, edited in place before any approval.** It takes up project control's idea and Astra's point; the list of what changed is at the foot. The first issue's approval sentence no longer applies.

**In one line:** pause now and open nothing. When the block ends on 15 January, do BTC and ETH on the first days of January, April, July and October of **2025 and 2026 only: 16 coin-days, 2 of them done.** Read them once when all 16 are complete. Older years follow only if the route is still open. No new data source and no purchase.

I read the posted texts and the vendors' public pages. No code, no run, no market data. Nobody opens the `stage1` folder. **Every number I chose is marked †.**

### 1. My plain view
- **The pilot informs one decision only:** buy data, or wait for our recorder (approved text, section 9). No purchase is approved and the recorder is running, so its answer is worth less today than when it was approved.
- **I still expect "stop".** My judgement, not a measurement: well under 1 in 10 that the refill candidate is alive after stage 2.
- **So the pilot should take as little build time as possible.**
- **The block is respected.** No other address, account, key or trial is used to get around it.

### 2. Do I agree with "2025 and 2026 first"? Yes
- **Step 1 of the decision rule uses only these two years** (change 2, section 5). The older years cannot change it.
- **It asks for 14 more coin-days, not 47.** By my estimate that is 13 to 15† GB, which is near the guessed limit, so it may fit one month or need two.
- **If the result is "Closed", the older years are never downloaded.**
- **Nothing is bent:** no count has been read, the four days a year are the subset named in the approved text, and every rule is fixed before the read.
- **What it costs:** four days a coin-year in place of twelve. Astra is right that this is thin. Section 4 gives the thin cases their own rule, and Astra's 48 days come in wherever the answer would rest on them.

### 3. The steps
1. **Now: pause.** Nothing is downloaded, opened or read. The recorder goes on.
2. **One small PR:** the read-only report tool of change 3 and the new order of days. The built program cannot do this order, so it needs a new commit and its self-check.
3. **On or after 15 January, 09:55 UTC: one restart.** BTC and ETH on 2026-10-01 come first, as the approved checks require; then the other 14 in a fixed order written in the PR.
4. **If the block returns,** the run waits for the next date it is given. No count is read meanwhile.
5. **The one read,** when all 16 are complete: everything stage 1 gives for them, no price move, the saved mids unopened. Step 1 is applied as written.
6. **Not complete by 2027-03-01†:** the result is "Insufficient evidence" and nothing is opened.

| Result of the read | What follows |
|---|---|
| **Closed** (a required label is not `RELIABLE`, with enough orders and events) | The round ends. Nothing more is downloaded |
| **Thin** (section 4) | One extension, then a second and final read |
| **Open** (detector B `RELIABLE` on both coins in both years) | The days for stage 2 are completed in a fixed order: the other 32 monthly days of 2025 and 2026 first, then the older days of the smaller plan. Stage 2 still needs its own text and its own yes |

- **Why the 32 come first when the route is open:** step 3 of the rule rests on 2025 and 2026 alone, and eight days a coin are too few for a range taken over days.
- **Added days can close the route and cannot reopen it:** it counts as open only if the labels on the 16 days and on all the days both say so. This is the rule of change 3, section 4, used for added days.

### 4. If a coin-year has too few orders
- **Unchanged:** a required coin-year with under 1,000 used orders on its days is "too few orders to check the book", and the result is "Insufficient evidence", not "Closed". The 1,000 is not lowered.
- **On these coins it should not come from thinness:** one BTC day alone had 424,118 used orders. If it happens, a fault is more likely than a small sample.
- **What follows, fixed now: one extension.** The other eight monthly days of 2025 and of 2026 are added for both coins: 32 coin-days, which with the 16 are Astra's 48. Step 1 is applied once more, on all of them. That second read is final. Still too few: the round ends as "Insufficient evidence".
- **The same extension where detector B has too few events, my addition†:** a required coin-year with no event, or with fewer than 100† events in the main run. The timing rule compares event counts at 20%, and on a small count it measures chance. Such a coin-year is not called `RELIABLE` or `FRAGILE` on four days.
- **Never extended:** a "Closed" result with enough orders and events. **Older years never repair a coin-year of 2025 or 2026.**
- **Time:** the extension would probably not be complete by 15 March. The owner decides on that date whether it goes on.

### 5. The other options
| Option | First answer | Main problem | My view |
|---|---|---|---|
| Wait, then the full plan (85.1 GB) | Mid-May to mid-June 2027, if the limit is 15 to 20 GB a month | After the go or stop date of 2027-03-15 | No |
| Change the source to CryptoHFTData | Not sooner | A second reader and new alignment checks. Project control reports its BTC and ETH order books missing from 30 March to 9 April 2026, which takes out the April day | No |
| Close the pilot now, recorder only | Never | Gives up the built checks without an answer | Second choice |
| Buy data | Days | Buying data to learn whether data is worth buying; not approved | No |

**The size of the limit is a guess.** I found no published limit for the free files. The operator may ask the vendor by email what it is; that costs nothing.

### 6. What this changes in the approved texts
- **Change 3, section 1, "When":** "all 168 BTC and ETH coin-days" becomes "the 16 coin-days of BTC and ETH on the first days of January, April, July and October of 2025 and 2026". The read stays one read.
- **The days and their order,** as in section 3. The five other coins are not run in this round; they were information only.
- **The two finished days** may be processed again by the new commit. That is allowed because no count has been read. BTCUSDT 2026-10-01 must give the diagnostic's figures again, as change 2 requires.
- **Output of the old commit** (BTC 2020-01 to 2021-09) is kept, unread, and never mixed with the new commit's output.
- **New:** the rule of section 4, the fixed order after an open result, and the last date 2027-03-01†.
- **Unchanged:** the detectors and every threshold, changes 1 and 2, the labels and the 1,000, the decision rule, one candidate, no stage 2 without its own yes, 15 March and 30 June 2027.

### Decision for the owner
**Approve pausing the pilot now and, once the block ends, one restart for the 16 BTC and ETH coin-days of 2025 and 2026, with one read when they are complete and the rule of section 4 for thin coin-years?**

**Owner: reply "l2-free-pilot 2025-2026 first approved", say "close the pilot now", or give changes.**

---
_Prepared by Claude (research and statistics review). A proposal: no code, no data read, no run. The stage 1 output is not touched._

_Changed in the second issue: the first read is on the 16 coin-days of 2025 and 2026 (first issue: all 56 of the smaller plan); older years only after an open result; the rule for thin coin-years and the extension to Astra's 48 days; the fixed order after an open result; the new commit and the two finished days; the gap reported in CryptoHFTData; the approval sentence. Not changed: the pause, BTC and ETH only, no other source, no purchase, the last date._


---
_Generated by [Claude Code](https://claude.ai/code)_

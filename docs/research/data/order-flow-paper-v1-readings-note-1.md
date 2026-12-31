<!-- claude-question:order-flow-paper-v1-readings-note-1 -->
**PROPOSED, NOT APPROVED**

## `order-flow-paper-v1`: readings note 1, before the freeze

Statistics lead, 31 December 2026. **Second issue, a proposal.** It replaces the first issue (this comment's earlier body, sha256 `049a045b23630475d945bcb742d2a9bb49b278699bbd8ca5a59c55b1beb83e54`), after the outside reviewer's review of it ("approve with changes"). All his points are taken. Changed: a replacement candle and what was available live are kept apart (A1); a way back for OF2 if a candle never comes (new point B2); the source and completeness of the daily public figures (A2); a repaired account is replayed in time order (A3); the repair's deadline and file checks (B1); the order of events at midnight (C2); the final table (C4); raw book files of an unresolved trade are kept (C9); two conditions in words (C6, C7). **Edited once within the second issue** (body before: sha256 `f5b532f60d4cd23c0691359e51c60834ec5adefea2ed0f5751e8ec003fae1d44`): four wordings made exact after the builder's reading, marked "exact:" below; no rule is changed. It belongs to the approved plan (issuecomment-8229277993, third issue, body sha256 `fb220cbc55718cc4d2a94fe505028671b33ac3ba549e72f73d265f709b531f8a`, approval issuecomment-8229890276). **The plan is not edited.** The program was built on made-up data only; while building, places came up where the plan's words do not decide. This note settles them before anything is frozen. **No market data was opened for it, and no result exists.** The numbers I chose are marked †. Not financial advice.

## In short

- **Three additions need the owner's yes,** because they bring in a data source or a decision that the plan does not name (part A).
- **Two points change or add a rule and stand by themselves (part B).** B1: whether a lost stretch is repaired must be decided once, at the start, and not case by case. Case by case, the choice would be made after later results are known. B2: if a 4h candle never comes, OF2 starts its averages afresh and is silent for 150 days, not for the rest of the record.
- **Nine further readings only make the plan's words exact (part C).** None changes a rule. None uses information from after the moment it decides.
- The program's full list of 34 readings is shown again at the freeze.

## A. Three additions

| | Addition | Why | What it can do to a result | Later information? |
|---|---|---|---|---|
| A1 | **A 4h candle is built from our own trades. If a minute inside it is lost, the exchange's own public 4h candle is used in its place.** The previous day's low and high have no such replacement: a day with lost trades gives no OF1 or OF3 the next day | OF2 looks back 42 candles (7 days) and its averages run on without end. Without this, one lost minute would silence OF2 for 7 days and break the averages | It keeps OF2's signals coming after a short gap. The public candle holds the same trades, so a signal changes only where our file and the exchange disagree | No, with the three rules under the table |
| A2 | **Funding payments come from a daily file of the exchange's public figures** (payment time, rate, mark price). **BTC's daily close comes from the exchange's completed daily candle of the BTCUSDT contract,** not from a mark price. The daily check waits until that day's figures are there and complete | The plan says "funding as really paid" but names no source. The recorder saves the rate shown before a payment, not the payment | Funding enters an account's value, and so what it may take next. The rule makes those figures the exchange's own; a wait makes a day final later | No, with the rules under the table |
| A3 | **An account that holds an unresolved trade stands still from the lost stretch on** and shows "waiting for the repair". **After the repair the account is set back to its state just before the stretch, and every later event is replayed in time order from the saved records:** what it may take, its open risk, its value, its limits, funding, held coins and the 750 USDT stop | The plan says the trade is "unresolved until it is repaired", but not what the account does meanwhile. Only a full replay gives what an unbroken run would have given: a repaired loss can, for example, bring the account to 750 USDT and stop every later entry | During the wait the account shows no new trades. After the replay its later path can differ from anything shown before; figures shown before the repair stay marked as such | No. Every replayed decision uses the rows saved at its own time, with sizes from its own entry |

**Rules for A1, so that a later candle never looks like one that was there in time.**
- A replacement candle counts only for decisions at or after its closing time.
- Every signal that used one says so, and says whether the live program had that candle at the decision time D. **Exact:** "used one" means a replacement candle among OF2's 42. The averages carry every older candle for ever, so each signal also shows how many replacement candles since the start are in its averages. Candles of the lead-in are not replacements.
- **A candle that arrives later never changes the live record:** what was published, and when, stays as it was. Such a signal is in the list as what the market showed, with the alert state "not alerted" unless the live program itself had the candle before D.
- **If the public candle is missing too** when that day is checked, OF2 gives no signal while one of its 42 candles or its averages is not known; the stretch is a data gap. **This case is never decided afterwards,** also not if the candle appears later: OF2 goes on only from the day the candle is known (or by B2).

**Rules for A2.**
- **A missing payment, a missing mark price or an incomplete daily candle is never taken as zero and never silently replaced.** What depends on it waits.
- A downloaded file is not enough: for each coin every regular payment time of the day must be there with its rate and mark price. **Exact:** the regular times are 00:00, 08:00 and 16:00 UTC, unless the exchange's own list gives that coin a shorter interval on that day; the daily file then names the interval.
- Only payments whose time has passed count in an account's value at that moment.

**For A3:** while an account waits, every later signal and every input needed for its replay is kept.

**The daily public files of A1 and A2 are small daily downloads from the exchange's public pages, with no key.** They must be named in words in the start question.

## B. Two points that change or add a rule

### B1. Repair or not is decided once, at the start

**The plan says** (section 7): fetching public trades for a repair "is done only if the owner's yes to the start names it in words; otherwise each repair needs its own yes." And: "If the repair is impossible, the continuous record of every account that held the trade ends at that moment."

**The weakness.** With a yes for each single repair, the decision would be taken when the signals after the lost stretch and their results are already visible. Repairing lets the account go on; not repairing ends it. That is a choice with later knowledge, even if nobody means it so.

**The change, for the owner's yes.**
1. **At the start the owner chooses one of two ways for the whole record:** "repairs are tried, always" or "no repairs".
2. **"repairs are tried, always":** every lost stretch in an open trade is repaired by the plan's fixed rule, without a further question. **A repair is "impossible" only when an attempt has failed by the rule's own test:** the public trades do not join the saved ones without a missing trade number, or the exchange does not offer those hours. The failed attempt is saved with its reason, and that proof is enough; no further yes is asked.
   - **When and how often, fixed now:** the daily check looks each morning for the exchange's public trade file of the lost hours. **The file must first pass its checksum and its format check.** The first time such a sound file is read, the join is tested once, and that answer is final. A damaged file is no attempt.
   - **The deadline is the end of the 7th† UTC day after the lost UTC day.** "The exchange does not offer those hours" needs a clear answer from the exchange, at or after that moment, that the file does not exist. **A failure of our own computer or network proves nothing:** the account stays waiting, and the reason is recorded, for as long as that lasts.
3. **"no repairs":** every such account ends at the lost stretch. No single case is decided later.
4. **My advice, and the outside reviewer's: "repairs are tried, always".** Otherwise one short outage can end several accounts in the first months.

Nothing else of section 7 changes.

### B2. A way back for OF2 if a 4h candle never comes

**The gap in the plan.** OF2's averages run on from candle to candle. If one 4h candle is lost in our files and the exchange never gives it either, the averages can never be computed again, and OF2 would be silent to the end of the record.

**The new rule, for the owner's yes.** From the first known candle after the missing one, the averages are started afresh, exactly as at the record's start, with the plan's own lead-in of 150 days of whole 4h candles. OF2 may signal again when those 150 days are complete. If the missing candle becomes known earlier, OF2 goes on from that day, as A1 says. **Exact:** the 150 days are 900 candles in an unbroken row after the last missing one, so a further missing candle starts the count again. A missing candle that becomes known only after the fresh averages are in use is not used any more.

**What it does:** after such a case OF2 is silent for 150 days, not for good. No number is new: the 150 days are the plan's lead-in. OF1 and OF3 are not touched. Nothing is decided afterwards for the silent time.

## C. Nine readings that make the plan exact

| | Reading | Judgement | What it can do to a result | Later information? |
|---|---|---|---|---|
| C1 | An open trade in an account's value carries the exit's slippage as it was estimated at its entry | Clarification of "after costs ... with the exits' costs" | Usually small, in the limits and in the 750 USDT rule | No |
| C2 | The last minute of a day, the decisions at midnight and the day-end value come with the next day's check. **The day-end value uses only events strictly before 00:00 UTC. Its 750 USDT decision is made before any entry of the new day. An event at 00:00 belongs to the new day,** also when both are worked through together | Clarification of "final, field by field" and of the plan's clock | Those rows are final a day later. A payment or price at 00:00 can never touch the day before | No |
| C3 | In the comparison, "his hours" is decided by D and the planned entry time, so that signals without an entry stand in the same view. **In an account of his hours a trade is taken only if the entry trade itself is before 17:00:00 UTC** | Fits section 6. The second sentence is mine, so that the planned and the real entry cannot fall on two sides of 17:00. In the program this holds by itself: the last planned time that passes is 16:59:00 and the entry must come within 10 seconds | A signal in the last seconds before 17:00 is counted in the view; its trade is taken only if it really entered in time | No |
| C4 | The comparison table is made on the first of each month over everything known before it, once at the record's end and once more when the last trade has ended. It is not made again in between, also not after a repair. **The final table is made when every trade has ended or is unresolved for good, every repair has reached its final state, and all funding payments have been checked** | Clarification of "once a month" | A repaired trade enters the next table. The final table never lacks a result that could still come | No |
| C5 | One of OF3's four combinations shows figures only if the whole comparison may (100 trades, 40 in each group) and the combination itself has 40 trades. Each test of OF2 follows the 100 and 40 alone | Clarification, on the careful side | Fewer small groups are shown with figures | No |
| C6 | The band check takes the latest recorder day that has a file for each of its 24 hours, is no first of a month and no protected day, and whose day before is not protected either. It counts the 1,440 minute ends from 00:00 to 23:59, **each by the plan's rule that the book state may be at most 5 seconds old** | Fits section 9 | Fixes the one day by the files' names alone, before a row is read | No |
| C7 | After more than 10% of a month's seconds are lost: if the band's part ends, OF3's flag on that side is "not known" from then on; if the trades' or the book's part ends, that coin's signals are still listed but taken by no account and in no comparison | Clarification of "the rows that need it end" **The ending holds from the end of the month in which the limit was passed, and only forward; nothing before it changes** | One bad month can end a coin's part of the record. That is the plan's rule; this says what remains visible | No |
| C8 | The start also moves on if one of the two days before it is protected, because the last hour of the earlier one is read | Fits section 7: protected days are never used, also not as lead-in | The start can fall a day later | No |
| C9 | The end of a repaired trade takes its cost from the recorder's own book of that moment. **The raw book files that cover an unresolved trade are kept until its repair has reached its final state,** so that the cost does not depend on when files were cleaned up. Only where the recorder never had that book: "exit cost assumed", and that mark stays for good. **Exact:** kept are whole UTC days, from the day before the loss to the day it ended, because the book is rebuilt from the day before. If such files are gone all the same, the repair stops and says so; it never quietly takes "assumed". The files are then restored from the backup, and the account waits until they are | Fits section 7. The keeping rule is new | On repaired trades only. In a fast market the difference can be more than small | No |

**Already settled by the plan's own words, for the record:** the 10% cap of the wide stop is reckoned with rates on the entry price, as the practice engine does, and exactly 10% is taken. A first test of OF2 that is still waiting at 00:00 of a month's first day ends there; only the 240 minutes of rest after a signal run on.

**A duty for whoever cleans up raw files on the owner's computer (C9):** the program writes a list of the hours that must be kept for open repairs. Nothing on that list may be deleted. No deletion is approved by this note.

## What the start question must name in words

1. "daily public files" (A1, A2): needed for the record to run. They come from the exchange's two public addresses, fapi.binance.com (candles, payments, order rules) and data.binance.vision (daily trade files for repairs), with no key.
2. Exactly one of the two fixed wordings "repairs are tried, always" or "no repairs" (part B). The start is refused without it.

### The one question

Do you approve readings note 1 of `order-flow-paper-v1`, second issue: the three additions of part A, the two points of part B (the way of repairs is chosen once, at the start; OF2 starts afresh after a candle that never comes), and the nine readings of part C? It approves no check of the book band, rehearsal, download, freeze or start.


---
_Generated by [Claude Code](https://claude.ai/code)_

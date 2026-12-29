<!-- claude-question:t1-new-years-v1-readings-1 -->
**PROPOSED, NOT APPROVED**

# Readings note 1 for `t1-new-years-v1`, second issue: what "bad or missing input" means

Statistics lead, 29 December 2026. **Second issue.** Posted as a proposal under the owner's standing rule that plans are written on GitHub and reviewed by the outside reviewer. Posting is not approval. **Edited once on 29 December 2026, before anyone was asked to approve it:** one sentence was added to reading 2 on how archive times are rounded (the body before had sha256 `23c26a8d27c34983bbdc9d0bbc82fd9ff48a58f29472e72223363984f7665561`). It replaces the first issue, which stood in this same comment (last body sha256 `c5775507e54d42c148283983723f1036de8da1cf144a0e6e882ffb0d626d5a94`) and was never approved. It belongs to the approved text issuecomment-8174084196 (body sha256 `9a12b6a13b81306cf19c51a8a1705e564f4dd3fe7e152861d3ea40195e0ba58d`, approval issuecomment-8174259515). **It changes no line, no number of a line, no word and no date of that text.**

**Changed after the outside reviewer's review of the first issue:** the funding check is now a check of every payment time, with a fixed way to stop (reading 2); the sentence that missing funding matters only "within about one USDT" is taken back; the counts are defined (reading 1); a missing candle is no longer described as harmless; reading 3 says exactly what the file check reads and what a hash can show. Numbers marked † are my own choices.

**Written before any real count is seen.** No file of 2025-2026 has been checked, frozen or read for this test. No new T1 outcome has been examined for this read. What was known about these years before is listed in section 8 of the approved text.

## Why a note

Section 3 of the text says: "A bad or missing input is different: the program refuses and gives no word." It gives no number and no method. That is a gap in my text. It is closed here, before anyone sees how much is missing.

## Reading 1: candles (15m and 1h)

- **A file must pass every existing check first:** whole file, right start, rows before 2025 the same as in the two old reads, warm-up, and a price for the end of the last possible trade. The 1% below is one more ceiling. It never allows the last needed candle to be missing.
- **The 1% ceiling:** a file is refused if more than 1% of its candles between 2025-01-01 00:00 UTC and before 2026-12-01 00:00 UTC are missing. This is the limit of the sealed-read program, which the text names, and of both old reads.
- **How the count is made:** expected candles are all steps of the window. Missing is expected less present. A gap at the very start or the very end of the window counts too. For every file the check shows: expected, present, missing, and the longest run of missing candles with its start time.
- **What a missing candle does, as the imported code always did:**
  - no entry candle: no trade for that signal;
  - a missing exit candle: the exit at the next candle inside his hours;
  - **a stop cannot be seen in a candle that is not there. This can favour T1:** a trade that would have been stopped in that candle stays open;
  - a missing 1h candle: its 4h candle is left out and never patched, so there is no signal at that close, and EMA20, EMA50 and ATR go on with the next whole 4h candle. For BTC the whole day is left out of the two labels; a trade whose label would come from that day is "not known", and so is BTC's direction 28 days later;
  - day values: an open trade is valued at the last price known at the day's end;
  - market comparison: a coin's average hourly move is the mean of the 1h candles that are there;
  - score: all 699 days count, whatever is missing.
- **A percentage does not limit the effect.** Missing candles can lie together: 671 missing 15m candles could be almost seven days in a row. So the owner sees the counts and the longest gaps of every file before his yes to the freeze. If any candle is missing in the window, the result later says under its word: "with N missing candles, handled as readings note 1 says". Nothing is patched, tuned or run again after a result.

## Reading 2: funding

**What the files are** (from the code and the file format; no real file was opened): a funding file holds one time and one rate for each payment, and states one payment interval for the whole file, in its name and its header. The source is Binance's own list of past payments. The project's downloader wrote a file only if a payment stood at every step of that interval; extra payments on a full hour in between were kept as rows.

**What is compared with what.** For each of the 13 coins, every payment time of the window is checked, not blocks of hours:

1. **The regular times:** every step of the file's stated interval, counted from 00:00 UTC, from 2025-01-01 00:00 to before 2026-12-01 00:00. For an 8-hour file: 00:00, 08:00 and 16:00 UTC of every day.
2. **The times that are there:** the funding rows of the window, as stored.
3. **The header:** it must name the project's downloader as its source, and state the interval.

**The check shows, for each coin, without any rate or price:** the interval, the regular times expected, how many of them have a row, how many are missing, how many rows lie in between, and every stretch of rows in between with its first time, last time and spacing.

| What the check finds | Result |
|---|---|
| A regular time without a row; a row that is not on a full hour; a header that does not name the downloader or the interval | **Refused.** The file is not what the downloader would have written |
| Every regular time has a row, and no row lies in between, for all 13 coins | `FUNDING_VERIFIED`. The freeze may be asked for |
| Every regular time has a row, and one coin or more has rows in between | `FUNDING_COVERAGE_UNVERIFIED` for those coins. **The way stops before the freeze.** Nothing is frozen or read |
| Fewer than 99% of the 8-hour blocks hold a row | refused at once, as the program already does. A coarse first gate only. It proves nothing about single payments |

**Why rows in between stop the way.** They mean the coin paid more often for a while. The file does not say from when to when. So nobody can tell from the file alone whether every one of those extra payments is there.

**The only way on from `FUNDING_COVERAGE_UNVERIFIED`** is a comparison with a second publication of the exchange. It needs the owner's own yes, because it opens or downloads files:

- **The record:** Binance's public archive of funding payments, one file a coin and month: `https://data.binance.vision/data/futures/um/monthly/fundingRate/<COIN>/<COIN>-fundingRate-<YYYY-MM>.zip`, checked against Binance's own checksums, for each coin concerned and the 23 months 2025-01 to 2026-11. No account, no key. For nine of the 13 coins an older study may already have saved these files on the owner's computer; that is not confirmed. For LTC, DOT, TRX and BCH they would have to be downloaded (23 files a coin).
- **It is a second publication of the same exchange, not an independent source.** It is the best record there is. What it can show is a difference between the two.
- **The comparison:** the payment times of the archive against the payment times of our file, coin by coin. Only times are compared and shown, never a rate. Archive times within one second of a full hour are taken at that hour, as the downloader did with our file; any other time is a difference.
- **A coin that paid at extra times for some days:** if the archive has exactly the same payment times as our file, there is no difference and it passes. All its payments are then counted in the costs, the extra ones too.
- **It passes only with no difference at all.** A time that the archive has and our file lacks means our file is incomplete. A time that our file has and the archive lacks is not explained. In both cases the read cannot go on with that file. Getting a new file is a new download and needs its own yes; its rows before 2025 must still be the very rows of the two old reads.
- **If the archive cannot be had, cannot be read as expected, or does not cover a month:** it stays `FUNDING_COVERAGE_UNVERIFIED`, and there is no read under this note. A later read needs a new text.

**What `FUNDING_VERIFIED` cannot see:** a payment that the exchange made at an extra time and that its own list of payments lacks. Then the file has no row in between, and the check is clean. I judge that small enough not to demand the archive in every case, and I say so openly. If the owner wants the archive comparison for every coin in every case, that can be written in before approval; it costs one more yes and a download of up to 299† small files.

**Limits, said plainly:**
- A missing payment is left out of the simulation. That can improve or worsen the result. **No bound in USDT is justified,** and the "about one USDT" of the first issue is taken back: the share of missing times says nothing about the share of money, and a small amount can turn a coin from above zero to below.
- The six-coin read of T1 used a threshold on the number of rows. The check here is stricter and not the same calculation.

## Reading 3: whole files and what the check reads

- **Each file must match the hash written in its own header.** A changed row is noticed. The hash can show that the file is what its header says. **It cannot show that the source held every event of the exchange;** that is what readings 1 and 2 are for.
- **What the file check reads:** it reads the rows of the window in memory to test them (numbers valid, times in order, readiness). **It shows no market price, no signal and no result to anyone.** It reads the time of the first row after the window to find the border. Rows after 2026-11-30 go through the hash as bytes; their prices enter no signal, trade or figure.
- **The whole-file hash is checked at the file check. The read checks again the frozen bytes that it uses.**

## For information, not a new rule: a repeat

Section 6 of the text allows a repeat only for a start that broke off before the mark "used", with nothing saved or shown, **under the same freeze record**. A mark "opened" alone does not prove that a repeat is safe: it also needs proof that nothing was saved or shown, and a new yes of the owner. If that is not certain, there is no repeat. The freeze record holds the code commit, so a repaired program cannot repeat a start under this text. That would need a new short text and the owner's yes.

## What the freeze record holds

The final approved issue of this note with its hash, the owner's yes, the code commit, and for every file the counts of readings 1 and 2. A person checks that the comment of the yes is really the owner's.

## The one question

**Do you approve readings 1 to 3 of this second issue as the meaning of "bad or missing input" in `t1-new-years-v1`?** With yes, they are fixed before the file check. Nothing is run or downloaded by this yes.

---
_Generated by [Claude Code](https://claude.ai/code)_

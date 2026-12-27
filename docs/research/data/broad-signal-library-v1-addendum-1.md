<!-- claude-question:signal-library-v1-addendum-1 -->
## Signal library version 1, addendum 1 (the one text to approve)

It adds 13 entries, a session view, three corrections and a small-account mark to library version 1 (issuecomment-8112656566 and issuecomment-8112688179, frozen in issuecomment-8112758100). **Those two texts are not edited.** It may run together with version 1 only because no result has been opened. Everything in part 1, section A, applies unless changed here. I read posted notes and Binance's public rules page; no market data.

**Totals with this addendum:** 56 entries, 126 signal-and-timeframe units; 99 can be picked, 27 are comparison or control. **Still at most three picks in total.**

### A. New entries
All times that name a city are that city's local time, with summer and winter time (time zones Europe/London, America/New_York, Asia/Tokyo).

| ID | Entry for a long (the short is the mirror) | Timeframes | Own exit | Why it could work | Read in the window? |
|---|---|---|---|---|---|
| **T6** Steady path | Mondays 14:00 UTC, on the last 15 finished daily closes: the latest is above the one 14 days earlier, and at least 10 of the 14 daily changes were rises. The signal is the Monday this first holds | Weekly. Default 5 days | The first Monday it no longer holds | A trend made of many small steps is noticed late and lasts (Da, Gurun and Warachka 2014; Kim 2026, which I have not seen) | **Related.** The count removes most signals of the plain rule |
| **T7** Plain 14-day direction | T6 without the count | Weekly | As T6 | It shows what the count adds | **Control, cannot be picked.** Near twin of the 28-day rule |
| **T8** Two-speed trend | Daily close: EMA20 above EMA50 and EMA40 above EMA100. The signal is the day both first hold; otherwise flat | 1D | The first day they no longer both hold | Two speeds agreeing filters out false turns | **Comparison.** Near twin of the daily EMA20/50 rule (F-VT on BTC and ETH; tournament) |
| **U5** Spot-led move | The perpetual's candle rises by at least 1× ATR before, and the taker-buy share is 0.55 or more on the perpetual candle and on the spot candle of the same coin and time. Short: a fall, and 0.45 or less on both | 1h, 4h. Data: C, T, and spot candles with taker-buy volume | None | A rise bought on the spot market is real demand, not borrowed | **New** |
| **U5c** The same rise, weak spot | U5's perpetual conditions, with the spot share under 0.50 (short: over 0.50). Same direction as U5 | 1h, 4h | None | It shows what the spot condition adds | **Control, cannot be picked** |
| **R7** Reclaim in an uptrend | R4's long, only if EMA20(1D) is above EMA50(1D) at the last finished day | 15m, 1h, 4h | None | The baseline for a later absorption test | **Comparison.** Near twin of R4 (practice v1) |
| **D4c** Quiet opening hour, true New York open | As D4a, with the hour 09:30–10:30 New York | 15m, once a day. Default 8h | As D4a | As D4a | **New** |
| **D5** London open drive | Weekdays at 08:30 London: the move since the 08:00 open is at least +0.25 × ATR(1D) ÷ close | 15m. Default 8h | None | The first half hour of European trading sets the morning's direction | **New** |
| **D6** New York open drive | The same from 09:30 to 10:00 New York | 15m. Default 8h | None | The US stock open brings the day's largest flows | **New** |
| **D7** US data minute | Weekdays: the 15m candle that starts at 08:30 New York rises by at least 0.25 × ATR(1D) ÷ close | 15m. Default 8h | None | A large move in that minute is a data surprise, and surprises are absorbed over hours | **New** |
| **D8** BTC options expiry | BTCUSDT only, Fridays: m is the move from the 07:30 UTC open to the 08:00 UTC close. If m is at or below −0.2%†, long; at or above +0.2%, short | 15m. Entry 08:15 UTC | One hour after entry | Hedging pressure into the 08:00 expiry ends when the options expire | **New** |
| **D8c** The same on Thursdays | As D8 | 15m | As D8 | Control for D8 | **Control, cannot be picked** |
| **M7** Trend score from price and volume | Mondays 14:00 UTC, six measures per coin: the returns over 7, 14 and 28 days; close ÷ SMA20(1D) − 1; close ÷ SMA50(1D) − 1; mean daily volume of 7 days ÷ 28 days. Rank the coins on each and average the ranks. Long the two best, short the two worst; the signal is the Monday a coin enters a group | Weekly. Default 5 days | The first Monday it has left the group | Several weak trend measures together are steadier than one (the CTREND idea, in a fixed and much simpler form) | **New** in the window. Shares inputs with M3, M4 and U4 |

- **Session opens, checked.** Version 1 had only fixed UTC windows near them (D1, D2, D4b). D4c, D5, D6 and D7 add the true London open, the true New York open and 08:30 New York.
- **Only the direction written here can be picked.** The table shows every result before costs, so a first move that fails is visible; trading the failure would be a version 2 entry.
- **D8 is bound to one coin.** In the pick, "at least 4 of 7 coins" becomes "on its coin". On unseen data it is read on BTC and can earn the label only; there is no check coin for it.
- **U5 needs a download, which needs the owner's own yes:** Binance's public spot candles with taker-buy volume, 1h, for the seven design coins, 2020-07 to 2024-12: `data/spot/monthly/klines/<COIN>USDT/1h/<COIN>USDT-1h-<year>-<month>.zip`, each with its `.CHECKSUM`, about 378 files, into a new folder. Without them U5 and U5c are `UNAVAILABLE`. The perpetual side uses the download already approved for U3.

### B. A session view for every result
| Session | From | To |
|---|---|---|
| Asia | 09:00 Tokyo | 08:00 London |
| Europe | 08:00 London | 09:30 New York |
| London and New York overlap | 09:30 New York | 16:30 London |
| US, with the hours after the New York close | 16:30 London | 09:00 Tokyo |
| Weekend | Saturday 00:00 UTC | Monday 09:00 Tokyo |

- A trade belongs to the session of its entry time.
- **It is a view, like the owner's hours. The pick does not use it.**
- A session with under 20 days with a signal is marked "too few to judge".
- **Using a session as a filter later, without choosing a lucky slot:** it is a new version 2 signal, marked as written after results. It must be one whole session from this table, never a hand-cut range of hours. It is allowed only if that session beat the rest in each of the three test years and in at least 4 of 7 coins, with at least 60† days with a signal. It then counts within that round's three picks and is tested on unseen data like any other. The report says it was the best of five.

### C. Three corrections
1. **Long trends.** For T1, T2, T6, T7, T8, U4, M3, M4 and M7, one more column: the trade runs until its own exit, with a far limit of 90† days and the standard stop of the 10-day hold. It can be chosen like any other hold.
2. **Portfolio limit: 100% of the book.** Each trade is one seventh of the book on the seven design coins and on the six check coins, and **one thirteenth on the 13-coin set.** With one trade per coin the limit cannot be passed, so no trade is chosen over another. The program stops if a book ever exceeds 100%.
3. **D4b** stays as written and is named "fixed 13:30 UTC window" in every table. It is the US stock open in summer only. D4c is the true open.

### D. Small account
- **The mark:** for an account of 1,000 USDT, a trade is "too small" if its size is under Binance's published minimum order value for that coin, or if rounding to the coin's quantity step changes it by more than 10%†. Each row shows its share of such trades and is marked "small account: no" at a quarter† or more.
- **The theoretical result is kept beside it.**
- Lane R reads the minimums once from Binance's public rules, with the date. Binance's own pages give 100 USDT for BTCUSDT and 20 USDT for ETHUSDT ([announcement](`` https://www.binance.com/en/support/announcement/updates-on-minimum-notional-value-for-btcusdt-and-ethusdt-perpetual-contracts-2023-11-02-e4384cba297a4bd2a154be644d5d76f9)) `` and say they can change.
- **What I expect:** a plain trade is 143 USDT and passes. The BTC leg of a hedged trade is 71 USDT, under BTC's minimum, so M1 and M2 would be marked.

### E. What this changes in the chances
- **Nothing that matters.** Units that can be picked go from 90 to 99. The study's table was worked out for about 125 units and still holds.
- The session view and the small-account mark do not enter the pick. The long-trend column is one more hold, chosen on earlier years only.
- Three picks a round, so the risk of a false label stays at up to 27%.

### F. What Lane R builds
1. The 13 entries, with local-time handling for London, New York and Tokyo.
2. A reader for spot candles, once their download is approved.
3. The long-trend column, the size rule with its 100% stop, and the new name for D4b.
4. The session view with its "too few" mark, and the small-account mark.
5. Controls and coin-bound signals kept out of, or handled by, the pick as written above.

### Decision for the owner
**Approve addendum 1 to signal library version 1 as written above, to run together with version 1?** The spot download for U5 is not covered and needs its own yes.

**Owner: reply "signal-library-v1 addendum 1 approved", or give changes.**

---
_Prepared by Claude (research and statistics review). Definitions only: no code, no market data read, no run._


---
_Generated by [Claude Code](https://claude.ai/code)_
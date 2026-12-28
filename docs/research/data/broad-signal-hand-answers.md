<!-- owner-answer:hand-view-build-answers -->
**Owner answers for the hand-view build (`all-weather-plan-v2` and its addition 1), fixed before any result**

Texts: issuecomment-8140887302 with its approval 8141122448, and addition 1, issuecomment-8141289282 with its approval 8141342174. Lane R listed 15 points that can be read two ways and asked them together. The points stand below as answered.

**The answer, in the Lane R chat (2026-12-28, 11:51 Colombo):**

> "All as recommended, except 7 and 12. The two changes were chosen before any result.
>
> 7. Add a limit: the entry value of all open positions together, buys and sells added up, may be at most 100% of the starting book (1,000 USDT). A signal that would go over it is skipped and counted with its own reason. Do not shrink the trade to fit. Still show the largest total position.
>
> 12. "Short while falling" as you describe it. For step 6, BOOK DOWN must be above zero after costs and above "short while falling" in BOTH views: the hand view and the all-hours view. Reason: in the hand view the control sells mostly the first coins in the list, so it may be a weak comparison. Also show the control's trades by coin.
>
> Your readings under "How I read the rest" are fine."

Asked whether this covers points 13 to 15 too, the answer was: "Yes, all 15".

| # | Point | Fixed |
|---|---|---|
| 1 | Pool | All 90 library units not on 15m are shown. The 70 ordinary ones can be chosen; the 17 "comparison" units and the 3 controls cannot |
| 2 | L3, L4 and M6 on 4h | Shown, not chosen: their rules have already used a read of 2025-2026 |
| 3 | "Fails only with BTC falling" | The unit as it is meets every other condition, the total and each year included. The form "no new trades while BTC is falling" must then meet them all itself |
| 4 | Year and market type | The year is that of the day a result is booked. The market type is the one at the signal, for the whole trade |
| 5 | The 0.5% stop-out | The price distance to the stop only: 5 USDT divided by the stop distance. Costs come on top |
| 6 | A group or a book | 0.5% of the whole book for every trade, and one 2% limit a side shared by all members. "Equal shares" means equal risk per trade |
| 7 | **Position size (changed)** | The entry value of all open positions, buys and sells added up, is at most 100% of the starting book. A signal that would go over it is skipped with its own reason; no trade is shrunk. The largest total position is shown |
| 8 | Under the minimum | The quantity is rounded down to the coin's step. The trade is skipped if it is then under the minimum order value or quantity. Results use the rounded size |
| 9 | Several signals at one moment | Members in the listed order, then coins in the study's order: BTC, ETH, BNB, SOL, XRP, DOGE, ADA |
| 10 | M1 and M2 | The pair's stop is checked only inside his hours; if it is hit outside them, both legs close at the first open inside. The pair counts on the side of its first coin and is skipped if either leg is too small |
| 11 | M3 | Entered at 03:15 UTC like the 1D signals. For all of these the stop distance uses the ATR at the signal |
| 12 | **"Short while falling" (changed)** | The 9 members on 4h and 6 on 1D without their signals: each sells every coin at each of its candle closes while BTC is falling, with the same holds and sizes. For step 6 `BOOK DOWN` must be above zero after costs and above this control in **both** views, the hand view and the all-hours view. The control's trades are shown by coin |
| 13 | M6 and the form "with trend and volume" | M6 on 1h and 4h get the form in the table. Pairs, weekly and fixed-time units get none |
| 14 | "Already contains the condition" | Only C1 is marked, and it gets no separate form |
| 15 | The four-way table | The confirmation study's own unfiltered trades with its old sizing, every hold, both sides; "in the owner's hours" is that study's own run on signals inside those hours |

**The readings that were confirmed**
- Both the signal's close and the entry lie between 03:00 and 17:00 UTC, so the last 1h or 4h signal is the one at 16:00.
- An exit due outside his hours is done at the next 03:00 UTC open.
- The 10 days with a signal count signals inside his hours, skipped ones too.
- The 2% limit allows exactly 2.0%: four full-size trades a side.
- The score uses the day-by-day booking. T1 keeps its own stop. Nothing is compounded.
- The form with trend and volume can rescue a unit that failed for any reason, and must then meet every condition of step 4 itself.
- A signal before EMA200 has its 200 candles counts as "without trend and volume" (on 1D about mid-December 2020, SOL April 2021). In the four-way table trend is then "no".
- A signal that a form leaves out is dropped before the one-trade-per-coin rule and before the limits.

No code of this build has been run on any data, and nothing from 2025-2026 is opened. No counted trial. Live trading stays disabled.

Recorded by Claude under owner direction (ADR-0032).


---
_Generated by [Claude Code](https://claude.ai/code)_
"""``order-flow-paper-v1``: how this program reads the places of the text that can be
read in more than one way. The owner approved those that change or add something in
readings note 1 on 31 December 2026 (issuecomment-8232084375, 8243116933). The freeze
record repeats them all, and the owner sees them before the freeze. None was chosen by
looking at a result: no market data had been opened.
"""

from __future__ import annotations

READINGS = (
    "1. The 10% cap of the wide stop: fees and slippage of both sides as rates on the"
    " entry price, divided by the stop distance as a share of the entry price. Exactly"
    " 10% is taken.",
    "2. Slippage is the distance, to our disadvantage, between the paper price and the"
    " average price of the whole size in the book, at least 3 bps of the paper price.",
    "3. 'Not priced' if the size that fits the budget at 3 bps is larger than the known"
    " book on either side. The size is not made smaller to fit the book.",
    "4. A size below the exchange's smallest order gives no trade: 'too small'.",
    "5. Trades lost anywhere from D to the entry trade: 'missing data'.",
    "6. Note 1, A1: a 4h candle is built from our own trades. If a minute in it is"
    " lost, the exchange's own public 4h candle is used, only for decisions at or"
    " after its close. The previous day's high and low have no such replacement. A"
    " signal of OF2 names each such candle among its 42 and whether the live program"
    " had it at D; every signal shows how many are in the averages. Candles of the"
    " lead-in are no replacements.",
    "7. Note 1, A2: payments and BTC's daily close come from the daily public"
    " files, the close from the finished daily candle. The day waits until each"
    " regular payment of each coin is there with its rate and mark price: 00:00,"
    " 08:00 and 16:00 UTC, and more if the exchange's own list names a shorter"
    " interval.",
    "8. If one part of a flag is 'no' and the other 'not known', the flag is"
    " 'not known'.",
    "9. Whether a coin is free is decided at D. Held or waiting on the same side:"
    " 'agrees'; on the other side, or two opposite signals at one D: 'conflicts'. An"
    " account with an unresolved trade stands still, so 'coin busy' is never used."
    " 'Limit' and 'over the cap' are decided at the entry.",
    "10. Note 1, A3 and B1: an unresolved trade stops its accounts at the lost"
    " stretch. After the repair they are calculated again from the first saved row,"
    " the stop at 750 included, and say so. Whether repairs are tried is chosen"
    " once, at the start.",
    "11. The 10% of lost seconds is judged at the end of each calendar month and of the"
    " part month at the start, for each coin apart: trades, book, and the band of each"
    " side. A second is lost for trades if a gap touches it, for the book if at its end"
    " no valid state of the last 5 seconds exists.",
    "12. A pattern whose D is 00:00 of the first of a month gives no signal. A signal"
    " at 23:58 or 23:59 before it stays, and each delay that falls on the first is"
    " 'closed day'. OF2's 240 minutes of rest run on over the first; a waiting first"
    " test ends there.",
    "13. A minute proven to have no trade ends a break pattern, cannot be a test and"
    " does not turn. For the average range it is a flat bar at the last price.",
    "14. The exchange's time T sets the order. At the same T a trade stands before a"
    " change of the book.",
    "15. A missing average range stops OF1 only; OF3 does not use it.",
    "16. OF2's first test must be lower than the 59 minutes before it; the second may"
    " tie with the 14 before it. A lost minute in either window: no first test, or the"
    " first test ends.",
    "17. If the price passes H or falls below the first test in the minute that would"
    " turn, there is no signal. If only the trend is gone at D, the first test stays.",
    "18. An entry that is cancelled for one delay does not touch the others. A trade"
    " that touches the stop and is beyond the level counts as 'stop touched'.",
    "19. 'Same trade' with the wide stop over the cap: the close one stands, the wide"
    " one is refused.",
    "20. A payment falls on a position entered before its time and ended at or after"
    " it: size x mark price x rate. A long pays a positive rate, a short receives it.",
    "21. For the limits an account is valued just before the entry trade, at each"
    " coin's last trade price. A trade's planned loss is its own, at 1.5 times costs.",
    "22. An alert is 'time not known' if the laptop's clock was not compared with the"
    " exchange in the 60 minutes before. The 60 minutes are the builder's number.",
    "23. The place of the total volume is the share of the known minutes at or below"
    " it.",
    "24. The trend shown with a signal uses the 4h candles completed by D; 'none' if"
    " both averages are equal.",
    "25. A live signal is provisional if a filled-in candle minute is anywhere in what"
    " it used.",
    "26. An open trade in an account's value has the end's slippage as it was estimated"
    " at the entry, not a new look at the book.",
    "27. A day's check ends at the last moment that both streams have passed. The last"
    " minute, the decisions at midnight and the value at the day's end come with the"
    " next day's check.",
    "28. A signal's view 'his hours' in the comparison is decided by D and the planned"
    " entry, so that signals without an entry are counted in the same view.",
    "29. Note 1, C4: the comparison is made on the first of each month over"
    " everything known before it and once at the end of the record, not again in"
    " between, also not after a repair. The final table stands apart: it is made"
    " when every trade has ended or is unresolved for good, no repair is open and all"
    " funding payments have been checked. No day is checked without its payments.",
    "30. One of OF3's four combinations shows figures only if the whole comparison may"
    " and the combination itself has 40 trades. OF2's tests each follow the rule of 100"
    " and 40 alone.",
    "31. The band check uses the latest archived day with a file for each of its 24"
    " hours that is no first of a month and no protected day, and counts its 1,440"
    " minute ends from 00:00 to 23:59.",
    "32. After the band's part has ended for lost data, OF3's flag on that side is"
    " 'not known'. After the trades' or the book's part has ended, the coin's signals"
    " are listed, taken by no account and in no comparison.",
    "33. S also moves on if one of the two days before it is protected, because the"
    " last hour of the second is read for a whole first minute.",
    "34. Note 1, C9: the end of a repaired trade takes its cost from the recorder's"
    " own book of that moment. The raw days from the day before the loss to its last"
    " day are on a list of days to keep. If they are gone, the repair waits until"
    " they are restored.",
    "35. Note 1, B2: if a missing 4h candle never comes, the averages start afresh"
    " with the first candle after the last missing one, once 900 stand there in an"
    " unbroken row. OF2 is silent until then. A missing candle that comes earlier is"
    " used from that moment on, and nothing is decided afterwards; one that comes"
    " later is not used.",
    "36. A public 4h candle counts as not given only if the exchange answered"
    " correctly without it at least 24 hours after the day's end. The 24 hours are"
    " the builder's number.",
    "37. If the payments of a day show other hours than the known interval"
    " explains, the day is listed as 'payment interval not certain'. The same if the"
    " interval was asked for more than a day after the day's end; then only 00:00,"
    " 08:00 and 16:00 UTC are demanded. The comparison counts such days. A payment may"
    " stand up to 60 seconds after its hour. The one day and the 60 seconds are the"
    " builder's numbers.",
    "38. The public trades of a repair are Binance's daily file of grouped trades,"
    " whole UTC days, with its checksum. For a stretch over midnight, or within a"
    " second of it, both files must be sound before the one test. The trades join if"
    " no number is missing; their times are held between the two saved trades. 'Not offered' needs the clear answer that there"
    " is no such file, after the end of the 7th UTC day after the lost one; a file"
    " found on a later look is still used.",
    "39. A raw file that a day's check had already named as lost for good is one"
    " that the recorder's copy never had: the end's cost is then 'assumed' if the"
    " book cannot be rebuilt without it.",
    "40. Whether the live program had a replacement candle at D is 'yes' if it"
    " found the signal itself or logged all of them by D, 'no' if it logged one"
    " later, and otherwise 'not known'.",
    "41. If the exchange's order rules were not asked for on the day before S, the"
    " record still begins at S. Until the first order rules have been asked for, no"
    " signal is formed and no entry is made; that time is listed as a data gap, 'order"
    " rules not known'. From the moment they were asked for, they are used, until the"
    " next ones. The record names this once, with that time. Nothing is decided"
    " afterwards for the time before.",
)

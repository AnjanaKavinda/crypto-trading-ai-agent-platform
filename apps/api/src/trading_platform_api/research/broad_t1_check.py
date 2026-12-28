"""`t1-check-coins-v1`: T1 on 4h with its own exit on the six check coins, once.

The approved text is issuecomment-8145708162. The way is that of ``broad_check_coins``
(layer 1 of `all-weather-plan-v2`): ``freeze``, then ``read``, once, each after a
self-check on synthetic data. What differs is section 1b of the text, and nothing else:

1. the unit is T1 alone, both sides, and no signal is left out while BTC is falling;
2. BTC only labels the market type of a trade;
3. the verdict has three lines more: 2023 with 2024, without the five best trades, and
   no coin with more than half of the total;
4. more is shown beside, all of it from the same trades;
5. the read has a mark of its own, so neither read blocks the other;
6. signals of one moment go by the coins as ``CHECK_COINS`` lists them.

T1 and the hand view are imported as they stand. This read and layer 1's are frozen from
one commit and one ledger, and both ledger rows are entered only after both reads.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_check_coins as first
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research.broad_check_coins import (
    CHECK,
    NOT_SHOWN,
    PASSED,
    CheckStudy,
    _need,
)
from trading_platform_api.research.broad_data import Market, Tape
from trading_platform_api.research.broad_files import CHECK_COINS, SCREEN_END, stamp
from trading_platform_api.research.broad_hand import (
    TOO_LATE,
    HandTrade,
    HandView,
    Member,
    column_of,
    entry_time,
    first_inside,
)
from trading_platform_api.research.broad_library import LONG, SHORT, Enter
from trading_platform_api.research.broad_table import END_DAY, FIRST_DAY, score, series
from trading_platform_api.research.broad_times import year
from trading_platform_api.research.broad_trades import (
    STRESS,
    Minimums,
    in_owner_hours,
    listen,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
STUDY, KEY = "t1-check-coins-v1", "t1-4h"  # the ledger row of this read names both
REPORT, FREEZE = "t1-check-coins-result", "t1-check-coins-freeze.json"
TEXT, APPROVAL = "issuecomment-8145708162", "issuecomment-8145755054"
UNIT, FRAME, LONGEST = "T1 4h", "4h", 240  # hours: the 10-day limit
THE_UNIT = "T1 4h own exit"
LATE_YEARS, BEST = (2023, 2024), 5
MOST_FROM_ONE = D("0.5")
SHOWN_BEST = 10
ENDS = {"own exit": "opposite cross", "stop": "stop", "time": "10-day limit"}
SIDES = {"all": (LONG, SHORT), "buys": (LONG,), "sells": (SHORT,)}

READINGS = (
    "The rules of the hand view are the 15 answers of issuecomment-8141490245, unchanged."
    " An exit due outside his hours is done at the next open inside them; the stop works"
    " at any hour.",
    "A signal is skipped and counted when its 10-day limit falls outside the data. That"
    " is decided from the entry time alone, before any cross or stop is looked at. The hand view alone would still trade such a signal if the opposite"
    " cross came in time; here it is skipped, as sections 1b and 2 say and the owner chose"
    " (issuecomment-8146139170). The all-hours view leaves these signals out too.",
    "Signals of one moment go by the coins as the study lists them: AVAX, LINK, LTC, DOT,"
    " TRX, BCH. The limits bind, so this order matters.",
    "Judged on the hand view at 1.5x costs, on exact values. A coin's result is the sum"
    " of its trades. A year's result is what was booked on its days. Zero is not above"
    " zero. 2020 is shown and not judged by itself; it counts in the total and in the"
    " score.",
    "The score is that of the old-years table: every day from 2020-07-01 to 2024-12-31,"
    " days without a result included, also before AVAX and DOT were listed.",
    "The best trades are those with the largest result after 1.5x costs. The five are"
    " taken off the total: no trade is replayed, and no freed limit is used again. A coin's share"
    " is its result divided by the total; exactly half is allowed. There is no share, and"
    " the line is not met, when the total is not above zero.",
    "In what is shown by year beside the verdict, a trade belongs to the year of its"
    " entry, as in section 9 of the text. The ten best trades are those of the whole"
    " period. The longest losing run counts trades in the order of their entry that did"
    " not end above zero after 1.5x costs.",
    "BTC only labels each trade: its last complete day against the close 28 days before"
    " (falling, flat, rising), and its daily range against its last year (wild, calm). It"
    " gives no signal, no trade and no judged figure.",
    "Rows of June 2020 warm up the formulas. DOT begins on 2020-08-22 and AVAX on"
    " 2020-09-23; each counts once its formulas are warm.",
    "The all-hours view has the old sizing, one seventh a coin, also on six coins. It is"
    " not judged.",
    "A read that broke off is used up: it cannot be repeated, and there is no verdict.",
)
KNOWN = (
    "T1 on 4h has never been read on these six coins, on any date. The coins are not"
    " unseen.",
    "IF1, six rules on 15m and 1h (trials 19 to 24): all six coins, 2021 to 2026. All"
    " failed.",
    "F-XS, trend ranking on daily candles (trials 25 to 27): all six, 2021 to 2024. All"
    " failed.",
    "The spot tournament, nine daily rules (trials 4 to 12, issuecomment-7203109547): all"
    " six, 2021-09-30 to 2025-05-11. None passed.",
    "One of the nine, C2 `ema-cross-1d`, is the same cross on daily candles, buys only. On"
    " ADA, DOGE, LTC, LINK, AVAX, DOT, TRX and BCH it made +5.46% a trade over 98 trades"
    " and +26.8% in total, while holding lost 20.4%; it failed that study's bar"
    " (issuecomment-7213649154). So a near relative was above zero on a group that holds"
    " these six coins, in most of these years. A pass here is a little less surprising"
    " for it.",
    "CP-F, funding and positioning (trial 51, issuecomment-7777838081), by coin: LINK,"
    " LTC, DOT, TRX and BCH, 2021 to 2023. DOT was above zero, the other four below.",
    "The practice signals (trials 54 to 56 and 68), by coin: AVAX and LINK, 2022 to 2024."
    " Both lost after costs.",
    "The two sealed reads (issuecomment-8139854538): December 2024 of all six to warm up"
    " only; 2025 to 2026 read. Both rules lost. Neither was T1.",
    "Also seen: traded value 2022 to 2024, and dates, gaps and hashes of the files.",
    "T1 on the seven design coins, 2020-07 to 2024-12, hand view: +1,163, every year above"
    " zero, 6 of 7 coins, largest fall 237, score 2.34, 759 trades, 28.6% won, longest"
    " losing run 24 (issuecomment-8144827853). Buys +1,085, sells +79. Its ten best trades"
    " are all buys and gave 937. Per trade by year of entry, 2020 to 2024: 1.59, 2.34,"
    " 2.39, 0.82, 0.61; without the ten best trades -0.84, 1.20, 1.06, -0.24, -0.16. With"
    " the default 48 hours: +19.",
    "A close relative on new years: `ema-trend-atr-stop` v1 (trial 1,"
    " issuecomment-7172876701), the same cross and stop, buys only, spot, five coins, no"
    " 10-day limit, 2025-05-12 to 2026-11-25: 159 trades, -10.8% in total while holding"
    " lost 44.9%. FAIL. T1's sells on new years have never been read.",
    "T1 was found by searching results already seen, and pass lines 5 to 7 were chosen"
    " knowing its figures on the design coins.",
    "The chosen book of `all-weather-plan-v2` is read on the same six coins and years."
    " That is two chances to pass, and their results move together (0.45 by month on the"
    " design coins). One pass is weaker evidence than it looks; two are closer to one"
    " piece of evidence than to two. Neither result changes the other.",
)
MEANING = {
    PASSED: "T1's result does not belong only to the seven coins it was found on. This"
    " does not test a new market: these six coins rose and fell with the others in the"
    " same years. It allows nothing by itself: no read of 2025-2026 and no use beyond"
    " paper.",
    NOT_SHOWN: "T1 is not proposed for any read of new years.",
}


# ---- the read ------------------------------------------------------------------------------


def too_late(member: Member, now: int, end: int) -> bool:
    """Whether the 10-day limit falls outside the data, from the entry time alone. The
    last limit that can be kept is the open of the last 15m candle."""
    return entry_time(now, member.timeframe) + member.column.hours * HOUR_MS >= end


class _WholeHold(HandView):
    """The hand view, without the trades whose 10-day limit falls outside the data. That
    is settled before any cross or stop is looked at."""

    def trade(self, member: Member, now: int, enter: Enter) -> HandTrade | str:
        his = in_owner_hours(now) and in_owner_hours(entry_time(now, member.timeframe))
        if his and too_late(member, now, self.tools.end):
            return TOO_LATE
        return super().trade(member, now, enter)


class T1Study(CheckStudy):
    def __init__(
        self,
        market: Market,
        minimums: Mapping[str, Minimums],
        say: Callable[[str], None],
    ) -> None:
        super().__init__(market, minimums, say)
        self.view = _WholeHold(self.tools, self.baseline)

    def in_time(self, member: Member, now: int, enter: Enter) -> bool:
        return not too_late(member, now, self.tools.end)


def verdict(
    nets: Sequence[Decimal],
    coins: Mapping[str, Decimal],
    years: Mapping[int, Decimal],
    found_score: Decimal | None,
) -> tuple[str, list[dict[str, Any]]]:
    """Layer 1's four lines and three more, all on exact values. ``nets``: the result of
    every trade after 1.5x costs."""
    total = sum(nets, D(0))
    said, conditions = first.verdict(total, coins, years, found_score)
    late = sum((years[y] for y in LATE_YEARS), D(0))
    rest = sum(sorted(nets, reverse=True)[BEST:], D(0))
    top = max(CHECK_COINS, key=lambda coin: coins[coin])
    share = coins[top] / total if total > 0 else None
    more = [
        (
            f"{LATE_YEARS[0]} and {LATE_YEARS[1]} together above zero",
            str(hs._show(late, 3)),
            late > 0,
        ),
        (
            f"above zero without its {BEST} best trades",
            str(hs._show(rest, 3)),
            rest > 0,
        ),
        (
            "no single coin gives more than half of the total",
            "no share" if share is None else f"{top} {hs._show(100 * share, 2)}%",
            total > 0 and coins[top] <= MOST_FROM_ONE * total,
        ),
    ]
    conditions += [{"what": w, "found": f, "met": met} for w, f, met in more]
    passed = said == PASSED and all(met for _, _, met in more)
    return PASSED if passed else NOT_SHOWN, conditions


def the_unit(market: Market) -> Member:
    one = next(unit for unit in hs.pool() if unit.name == UNIT)
    column = column_of(one.signal, FRAME, own_exit=True)
    if column.hours != LONGEST or not column.own or not column.own_stop:
        raise ReadOnlyError("NOT_THE_UNIT: not T1 with its own exit, stop and 10 days")
    heard = listen(market, [one.signal], FRAME)
    return Member(THE_UNIT, one.signal, FRAME, column, heard[one.signal.code])


def _part(trades: Sequence[HandTrade]) -> dict[str, Any]:
    """Trades, their sum, and the average and the middle trade, in USDT."""
    nets = [t.net() for t in trades]
    total = sum(nets, D(0))
    return {
        "trades": len(nets),
        "usdt": hs._show(total, 3),
        "average": hs._show(total / len(nets), 3) if nets else None,
        "middle": hs._show(median(nets), 3) if nets else None,
    }


def losing_run(trades: Sequence[HandTrade]) -> int:
    longest = run = 0
    for t in trades:
        run = 0 if t.net() > 0 else run + 1
        longest = max(longest, run)
    return longest


def shown_beside(trades: Sequence[HandTrade]) -> dict[str, Any]:
    """All from the one trade list, and none of it judged."""
    best = sorted(trades, key=HandTrade.net, reverse=True)[:SHOWN_BEST]
    rest = [t for t in trades if t not in best]

    def by_year(part: Sequence[HandTrade]) -> dict[str, dict[str, Any]]:
        return {"all years": _part(part)} | {
            str(y): _part([t for t in part if year(t.entry) == y])
            for y in range(2020, 2025)
        }

    return {
        "sides_by_year": {
            name: by_year([t for t in trades if t.side in sides])
            for name, sides in SIDES.items()
        },
        "without_the_ten_best_by_year": by_year(rest),
        "how_trades_ended": {
            name: _part([t for t in trades if t.why == why])
            for why, name in ENDS.items()
        },
        "ten_best_trades": [
            {
                "coin": t.coin,
                "side": "buy" if t.side == LONG else "sell",
                "entry_time": stamp(t.entry),
                "exit_time": stamp(t.out),
                "ended": ENDS[t.why],
                "usdt": hs._show(t.net(), 3),
            }
            for t in best
        ],
        "longest_losing_run": losing_run(trades),
    }


def run(
    market: Market,
    minimums: Mapping[str, Minimums],
    say: Callable[[str], None] = lambda text: None,
) -> tuple[CheckStudy, dict[str, Any]]:
    if not isinstance(market, first.CheckMarket) or market.limits != CHECK:
        raise ReadOnlyError("NOT_THE_CHECK: this read is on the six check coins")
    if not set(CHECK_COINS) <= set(minimums):
        raise ReadOnlyError("WRONG_RULES: a coin is missing")
    study, unit = T1Study(market, minimums, say), the_unit(market)
    row = study.hand(THE_UNIT, "comparison", hs.AS_IS, [unit])
    found = study.found
    study.old(THE_UNIT, "comparison", hs.AS_IS, [unit], study.in_time)
    for one in study.rows:  # there is one member, and nothing is left out
        one.by = [part for part in one.by if not part["by"].startswith("member ")]
        one.figures.pop("signals_left_out_while_btc_falls", None)
    coins = dict.fromkeys(CHECK_COINS, D(0))
    for t in found.trades:
        coins[t.coin] += t.net()
    days = series(found.days(STRESS), FIRST_DAY, END_DAY)
    nets = [t.net() for t in found.trades]
    said, conditions = verdict(nets, coins, row.years, score(days))
    beside = {
        "verdict": said,
        "conditions": conditions,
        "beside": shown_beside(found.trades),
    }
    return study, beside


# ---- the record and the report ----------------------------------------------------------------


def texts(folder: Path) -> None:
    hs.require(folder)
    library.require(folder, library.T1_TEXTS)


def facts_of(
    commit: str, check: Mapping[str, Any], files_sha256: str, rules_sha256: str
) -> dict[str, Any]:
    """Layer 1's record, with what this read has of its own in place of the book."""
    facts = first.facts_of(commit, check, files_sha256, rules_sha256)
    for name in ("chosen_in", "chosen_in_report_sha256", "members", "holds_in_hours"):
        del facts[name]
    own = {f"{n} ({at})": sha for n, (at, sha) in library.T1_TEXTS.items()}
    return facts | {
        "study": STUDY,
        "candidate": KEY,
        "text": TEXT,
        "approval": APPROVAL,
        "unit": THE_UNIT,
        "form": hs.AS_IS,
        "longest_hold_in_hours": LONGEST,
        "btc": "only to label the market type of each trade",
        "passes_if": facts["passes_if"]
        | {
            "2023_and_2024_together": "above zero",
            f"without_the_{BEST}_best_trades": "above zero",
            "largest_share_of_one_coin": f"at most {MOST_FROM_ONE} of the total",
        },
        "readings": list(READINGS),
        "known_before": list(KNOWN),
        "texts_sha256": facts["texts_sha256"] | own,
    }


def write(*given: Any) -> tuple[str, str]:
    return first.write(*given, name=(STUDY, KEY, REPORT), text=to_markdown)


def _table(first_column: str, parts: Mapping[str, Mapping[str, Any]]) -> Iterator[str]:
    yield f"| {first_column} | Trades | USDT | Average trade | Middle trade |"
    yield "|---|---:|---:|---:|---:|"
    for name, one in parts.items():
        cells = (hs._cell(one[key]) for key in ("trades", "usdt", "average", "middle"))
        yield f"| {name} | " + " | ".join(cells) + " |"
    yield ""


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    rows, more = report["rows"], report["beside"]
    unit = rows[0]["figures"]
    skipped = "; ".join(f"{why}: {n:,}" for why, n in unit["skipped"].items())
    sides = {
        f"{name}, {when}": one
        for name, years in more["sides_by_year"].items()
        for when, one in years.items()
    }
    lines = [
        f"# `{STUDY}`: T1 on 4h on the six check coins",
        "",
        *first._verdict_lines(report),
        MEANING[report["verdict"]],
        "",
        "T1 on 4h: EMA20 crosses EMA50, buys and sells, a stop of 2 ATR, and an end at the"
        " opposite cross, the stop or after 10 days. USDT on a starting book of 1,000,"
        " after 1.5x costs. AVAX, LINK, LTC, DOT, TRX and BCH, 2020-07 to 2024-12. Read"
        " once; one counted trial.",
        "",
        "Only the seven lines above are judged. The rest is for information.",
        "",
        *hs._row_lines(rows),
        "",
        *first._by_lines(rows[0]),
        *first._by_lines(rows[1]),
        f"Signals: {unit['signals']:,}. Without a trade: {skipped or 'none'}.",
        "",
        f"Before costs {unit['before_costs']}, after 1x costs {unit['after_costs_1x']},"
        f" share won {unit['win_rate_1x']} (1x), above the market before costs"
        f" {unit['above_the_market']}, largest fall {unit['largest_fall_1_5x']}, longest"
        f" losing run {more['longest_losing_run']} trades, largest total position"
        f" {unit['largest_position']}, largest risk on a side"
        f" {unit['largest_risk_on_a_side']}.",
        "",
        "In the tables of parts a year's result is by the day booked in the hand view and"
        " by the entry in the all-hours view. In the tables below a trade belongs to the"
        " year of its entry.",
        "",
        "**Buys and sells by year, hand view**",
        "",
        *_table("Part", sides),
        "**Without the ten best trades, hand view**",
        "",
        *_table("Year", more["without_the_ten_best_by_year"]),
        "**How the trades ended, hand view**",
        "",
        *_table("End", more["how_trades_ended"]),
        "**The ten best trades, hand view**",
        "",
        "| Coin | Side | Entry (UTC) | Exit (UTC) | End | USDT |",
        "|---|---|---|---|---|---:|",
        *(f"| {' | '.join(one.values())} |" for one in more["ten_best_trades"]),
        "",
        *first._last_lines(report, digest),
    ]
    return "\n".join(lines)


# ---- the self-check, on synthetic data ---------------------------------------------------------


def _said(
    nets: Sequence[str], coins: Sequence[str], years: Sequence[str], of: str = "1.0"
) -> str:
    by_coin = dict(zip(CHECK_COINS, map(D, coins), strict=True))
    by_year = dict(zip(hs.YEARS, map(D, years), strict=True))
    return verdict([D(one) for one in nets], by_coin, by_year, D(of))[0]


def _check_the_lines() -> None:
    """The three new lines at their edges, each failing alone."""
    nets = ["3"] * 5 + ["1"]  # 16 in total, 1 without the five best
    coins, years = ["8", "4", "3", "1", "0", "0"], ["9", "6", "-2", "3"]
    _need(_said(nets, coins, years) == PASSED, "the verdict at its edge")
    for what, given in (
        ("line 5", (nets, coins, ["9", "6", "-3", "3"])),
        ("line 6", (["3.2"] * 5 + ["0"], coins, years)),
        ("line 7", (nets, ["8.01", "4", "3", "0.99", "0", "0"], years)),
    ):
        _need(_said(*given) == NOT_SHOWN, f"the verdict under {what}")
    _need(_said(nets, coins, years, "0.9999") == NOT_SHOWN, "the verdict under line 4")


def self_check() -> str:
    """As layer 1's: from candles to the report on synthetic data, recounted from its
    lists, and the refusals. Raises if anything is not as it should."""
    market = first.synthetic_market()
    study, beside = run(market, first.SYNTHETIC_MINIMUMS)
    row, trades = study.rows[0], study.found.trades
    again = first.recount(market, first.tables(study), THE_UNIT, leaves_out=False)
    small = D("0.001")
    by = {one["by"]: D(one["after_costs_1_5x"]) for one in row.by}
    _need(again["trades"] == row.figures["trades"] >= 20, "too few trades to check")
    _need(again["left_out"] == 0, "a signal was left out")
    _need({t.why for t in trades} == set(ENDS), "an end without a trade")
    for t in trades:
        limit = t.entry + LONGEST * HOUR_MS
        _need(t.out <= first_inside(limit) < study.tools.end, "the 10-day limit")
    _need(abs(again["total"] - row.total) < small, "the total")
    _need(
        all(abs(again["years"][y] - row.years[y]) < small for y in row.years),
        "a year's result",
    )
    _need(
        all(abs(again["coins"][c] - by[f"coin {c}"]) < small for c in CHECK_COINS),
        "a coin's result",
    )
    _need(abs(by["buys"] + by["sells"] - row.total) < 2 * small, "buys and sells")
    nets, total = sorted(again["nets"]), again["total"]
    met = [one["met"] for one in beside["conditions"]]
    _need(
        [*met[:3], *met[4:]]
        == [
            total > 0,
            sum(value > 0 for value in again["coins"].values()) >= first.LEAST_COINS,
            sum(again["years"][y] > 0 for y in hs.YEARS) >= first.LEAST_YEARS,
            again["years"][2023] + again["years"][2024] > 0,
            sum(nets[:-5]) > 0,
            total > 0 and 2 * max(again["coins"].values()) <= total,
        ],
        "the conditions",
    )
    _check_the_lines()
    try:
        Tape(CHECK_COINS[0], "15m", CHECK).add(SCREEN_END, (1, 1, 1, 1, 1, -1))
    except ReadOnlyError:
        pass
    else:
        raise ReadOnlyError("SELF_CHECK_FAILED: a row from 2025 was taken")
    with tempfile.TemporaryDirectory() as folder:
        frozen = {
            "known_before": KNOWN, "readings": READINGS, "file_check_sha256": "",
            "order_minimums_sha256": "", "code_commit": "", "ledger_trials_before": 0,
        }  # fmt: skip
        _, text = write(Path(folder), study, beside, frozen, "", "")
        _need("SYNTHETIC" in text and beside["verdict"] in text, "the report")
    return (
        f"self-check on synthetic data passed: {again['trades']} trades recounted, with"
        " all three ends"
    )


# ---- the command -----------------------------------------------------------------------------


READ = first.OneRead(
    study=STUDY,
    key=KEY,
    report=REPORT,
    freeze=FREEZE,
    lock=f"{KEY}.lock",
    texts=texts,
    self_check=lambda: self_check(),
    facts=facts_of,
    run=run,
    write=write,
)


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "t1-check-coins-read",
        help=f"{STUDY} (#516): the one read of T1 on 4h with its own exit on the six"
        " check coins before 2025. Refuses a second one, also after a crash.",
    )
    first.add_options(command, Path(f"research-output/{STUDY}"))


def run_command(args: Any) -> int:
    return first.run_command(args, READ)

"""`t1-ideas-old-years-v1`: the run of the four versions of T1 on 2020-07 to 2024-12.

In this order: the self-check on synthetic data; the seven design coins and the six check
coins are loaded; T1 is replayed on both by the rules of its two earlier runs and compared
with their saved lists. If one field differs, the run stops there and shows no version.
Then the judged T1, which decides by the entry time alone whether a signal is too late.
Then stage A on the seven coins, stage B on the six for what came through, and the
report with its lists. No counted trial, nothing from 2025 on.

The versions, the random accounts and the lines are in ``broad_t1_ideas``.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import platform
import sys
import tempfile
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_check_coins as check
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import broad_t1_check as t1
from trading_platform_api.research import trial_ledger
from trading_platform_api.research.broad_check_coins import CHECK, _need
from trading_platform_api.research.broad_data import (
    DAY_MS,
    SCREEN,
    Market,
    Tape,
    coin_data,
    load,
)
from trading_platform_api.research.broad_extra import RULES_FILE, read_rules
from trading_platform_api.research.broad_files import (
    CHECK_COINS,
    DESIGN_COINS,
    SCREEN_END,
    ms,
    stamp,
)
from trading_platform_api.research.broad_files import REPORT as FILES_REPORT
from trading_platform_api.research.broad_files import STUDY as BROAD
from trading_platform_api.research.broad_hand import (
    LEFT_OUT,
    OVER_RISK,
    SIDE_RISK,
    Found,
    HandTrade,
    HandView,
    Member,
)
from trading_platform_api.research.broad_library import LONG, Enter
from trading_platform_api.research.broad_t1_check import (
    LONGEST,
    THE_UNIT,
    _WholeHold,
    the_unit,
)
from trading_platform_api.research.broad_t1_ideas import (
    ACCOUNTS,
    AT_ENTRY,
    AT_NIGHT,
    BEHIND,
    DELAYED,
    EXAMPLE_MOMENTS,
    GENERATOR,
    LONG_LIMIT,
    MET,
    NOT_MET,
    REPLICAS,
    SEED,
    STAGE_A,
    STAGE_B,
    SUBSTITUTED,
    THROUGH,
    VERSIONS,
    CutView,
    Judged,
    Moment,
    MovedStopView,
    Result,
    check_time_exits,
    drawn,
    example,
    go_on,
    his_hours,
    judge,
    moments,
)
from trading_platform_api.research.broad_table import END_DAY, FIRST_DAY, score, series
from trading_platform_api.research.broad_trades import STRESS, Minimums
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.long_run import low_priority, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

D = Decimal
ZERO = D(0)
STUDY, REPORT = "t1-ideas-old-years-v1", "t1-ideas-result"
APPROVAL = "issuecomment-8174259734"
IDEAS_TEXTS = {
    "broad-signal-t1-ideas-old-years.md": (
        "issuecomment-8173929972",
        "7cc891b6cb75bc9733e3aba36acbfec7b3fcc5fdf0529a145e1506dc0e58c031",  # pragma: allowlist secret
    ),
    "broad-signal-t1-ideas-old-years-addition-1.md": (
        "issuecomment-8174084593",
        "ad4416339250e449a2bc4dce6b89a996035d1555d637874dbd6b7c48ee12353c",  # pragma: allowlist secret
    ),
    "broad-signal-t1-ideas-old-years-approval.md": (
        APPROVAL,
        "b0cf09e499b68c207d0ea08d2e5b4bf858233c20d30ea97d0fff609e0405b423",  # pragma: allowlist secret
    ),
}
# By the rule of each earlier run, for the first check. Nothing that is judged uses it.
FIRST = "T1 as in the earlier run"
T1, CUT = "judged T1", "judged T1, last entry 2024-12-01"
ROWS = (FIRST, T1, CUT, *VERSIONS)
SAID = {
    FIRST: "as its earlier run",
    T1: "as it is",
    CUT: "as it is, with the last entry date of 2a and 2b",
    "1a": "no new trades while BTC's market is wild",
    "2a": "time limit 30 days",
    "2b": "at 10 days the losers are closed; for the others the stop moves to entry",
    "3a": "only coins in the upper half by efficiency ratio",
}
WILD = "the market is wild"
SEVEN, SIX, BOTH = "seven", "six", "both"
NAMES = {
    SEVEN: "the seven design coins",
    SIX: "the six check coins",
    BOTH: "both accounts added",
}
AFTER_THE_LIMIT = ms("2024-12-22")  # T1's 10 days end inside the data before it
LATE_STEPS = 12
MARKS = (DELAYED, SUBSTITUTED, AT_NIGHT)
ENDS = {
    "stop": "stop",
    "own exit": "opposite cross",
    "time": "time limit",
    BEHIND: BEHIND,
    THROUGH: THROUGH,
    AT_ENTRY: AT_ENTRY,
}

READINGS = (
    "End of the window. The first check repeats each earlier account with its own entry"
    " rule, and its T1 stands apart. In everything that is judged, in both accounts, the"
    " entry time alone settles whether a signal is too late: for unchanged T1, 1a, 3a and"
    " every random account the entry plus 240 hours must be before 2025-01-01 00:00 UTC;"
    " for 2a, 2b and the T1 beside them the entry plus 720 hours. That T1 still ends by"
    " day 10. No later cross, stop or price makes a late entry count, and a later cross"
    " still ends an open trade. Every comparison uses the judged T1.",
    "Input fault. If a signal that the entry time admits has no price for its time exit"
    " before the end of the data, the run stops before anything is judged.",
    "First check. The rows of T1, which the two older programs name differently, are"
    " matched first. Then every column of the saved trade, signal and day lists and every"
    " figure of the saved row is compared as written. Both older programs are used as they"
    " stand, so no difference in the wording of a skipped signal is expected and none is"
    " allowed.",
    "2b. The checkpoint is the open at which unchanged T1 closes the trade by time. If that"
    " open is missing, it is the next one inside his hours. The decision uses only what is"
    " known 15 minutes before it; if the deciding candle is missing, the last known price"
    " decides. Delayed checkpoints, last known prices and decisions outside his hours are"
    " counted apart. A decision outside his hours is an exception of the simulation, not"
    " something he could do by hand. A gap in the data cannot show at what price a real"
    " stop would have been filled.",
    "2b. A checkpoint open at or beyond the entry price is an exit at that open, handled"
    " like the planned exit there: the place in the account is free at that open. A"
    " stop hit inside a later candle frees it at the next open, as for any stop.",
    "1a and 3a leave out signals inside his hours only. A signal outside them gives no"
    " trade in any row and keeps that reason.",
    "3a. The coins are ranked, and the random accounts draw, once at every moment at which"
    " T1 gives a signal on a coin of the account, in order of time, also outside his hours"
    " and after the last entry date. Such a moment places no trade, but its draw is taken"
    " from the stream, so it can change later draws and line A6. The order is fixed.",
    "3a. A coin that lacks an early close because it is new, and a later one because a"
    " candle is missing, is reported as not listed long enough.",
    "Totals, coins and sides are sums of trades after 1.5x costs. Years, months, the"
    " largest fall, the longest wait and the score are from what was booked day by day.",
    "The share won is given after 1.5x costs and, as in the older tables, after 1x costs."
    " 'Before costs' is the price result alone, without funding, as in the older tables.",
    "The longest wait for a new high is counted in days from the day of the last high (at"
    " first the day before 2020-07-01) to the last day without a new one.",
    "Hours open run from the entry to the exit time in the list. A stop has the open of"
    " its 15m candle there.",
    "'Given up' of the ten best trades: their results in unchanged T1 less the results"
    " of the same trades in the version, where a trade not taken counts zero.",
    "Refusals of the 2% limit. Of the signals refused by the 2% limit of their side, the"
    " number that would clear that limit alone if the trades of that side open for more"
    " than ten days were taken away. Other limits may still have refused them.",
    "'Was the cross late?': the ATR at the signal is that of the 4h candles, half of T1's"
    " stop distance. A trade without one of the two closes is counted apart.",
    "The 'smaller T1' of both accounts together is the sum of each account's own, each"
    " with its own ratio.",
)
KNOWN = (
    "All 13 coins, 2020-07 to 2024-12, are seen for T1: +1,163.45 on the seven design"
    " coins, found by search, and +494.61 on the six check coins, PASSED"
    " (issuecomment-8172553861).",
    "T1 in calm, wild and not known markets, by adding up trades: +889.70, -82.81, +356.55"
    " on the seven coins and +303.79, -105.52, +296.35 on the six.",
    "A longer time limit is already known to have earned more on the design coins, mostly"
    " in 2021. The ten best trades on both groups are buys that reached 10 days.",
    "Never computed before: the efficiency ratio in any form, a 30-day limit in the hand"
    " view, the stop moved to entry, and any full replay of a changed T1.",
)
STOP_SENTENCE = (
    "The stop moves to the entry price. The trade can give back all of its open profit,"
    " and it can end below zero after costs, funding or a gap."
)


# ---- one account -------------------------------------------------------------------------------


Key = tuple[str, int, int]  # coin, side, signal time


def key_of(trade: HandTrade) -> Key:
    return trade.coin, trade.side, trade.now


def _added(
    one: Mapping[int, Decimal], other: Mapping[int, Decimal]
) -> dict[int, Decimal]:
    return {d: one.get(d, ZERO) + other.get(d, ZERO) for d in one.keys() | other.keys()}


@dataclass
class Replay:
    """One row of one account, or of both added."""

    name: str
    trades: list[HandTrade]
    days: dict[int, Decimal]  # after 1.5x costs
    left: dict[Key, str] = field(default_factory=dict)  # by the version's own rule
    refused: Counter[str] = field(default_factory=Counter)
    signals: int = 0
    # Refusals of the 2% limit that clear it alone without trades open over 10 days.
    for_an_old_one: int = 0
    # Of the trades of 2b: the decisions at day 10, and those that were not normal.
    at_day_10: dict[Key, tuple[str, ...]] = field(default_factory=dict)

    @property
    def result(self) -> Result:
        return Result(sum((t.net() for t in self.trades), ZERO), self.days)

    def by_key(self) -> dict[Key, HandTrade]:
        return {key_of(t): t for t in self.trades}

    def position_hours(self) -> Decimal:
        return position_hours(self.trades)

    def with_(self, other: Replay) -> Replay:
        return Replay(
            self.name,
            self.trades + other.trades,
            _added(self.days, other.days),
            self.left | other.left,
            self.refused + other.refused,
            self.signals + other.signals,
            self.for_an_old_one + other.for_an_old_one,
            self.at_day_10 | other.at_day_10,
        )


def position_hours(trades: Sequence[HandTrade]) -> Decimal:
    """Entry value times the hours open, added over the trades."""
    return sum((t.size * (t.out - t.entry) for t in trades), ZERO) / HOUR_MS


@dataclass(frozen=True)
class RandomAccount:
    total: Decimal
    trades: int
    position_hours: Decimal


class Account(hs.Study):
    """One group of coins. Its rows and lists are those of the old-years table."""

    def __init__(
        self,
        key: str,
        market: Market,
        minimums: Mapping[str, Minimums],
        say: Callable[[str], None],
    ) -> None:
        super().__init__(market, minimums, say)
        self.key, self.unit = key, the_unit(market)
        # Everything that is judged settles by the entry time alone whether a signal is
        # too late. The first check has the rule of its earlier run, in a view apart.
        self.judged = _WholeHold(self.tools, self.baseline)
        whole = _WholeHold if key == SIX else HandView
        self.as_earlier: HandView = whole(self.tools, self.baseline)
        self.found = Found()
        self.replays: dict[str, Replay] = {}
        self._moments: dict[int, Moment] | None = None

    @property
    def moments(self) -> dict[int, Moment]:
        if self._moments is None:
            self._moments = moments(self.market, self.unit)
        return self._moments

    def _hand_row(self, name: str, kind: str, form: str, found: Found) -> hs.Row:
        self.found = found
        return super()._hand_row(name, kind, form, found)

    def reason(self, name: str, now: int, enter: Enter) -> str | None:
        """Why the version leaves this signal out, or None."""
        if name == "1a":
            return WILD if self.type_at(now)[1] == "wild" else None
        if name == "3a":
            return self.moments[now].reason(enter.coin)
        return None

    def _way(self, name: str) -> tuple[HandView, Member]:
        """Every exit rule has its own view, and so its own stored trades."""
        longer = replace(self.unit.column, hours=LONG_LIMIT)
        if name == CUT:
            return CutView(self.tools, self.baseline), self.unit
        if name == "2a":
            member = replace(self.unit, name="T1 4h, 30 days", column=longer)
            return CutView(self.tools, self.baseline), member
        if name == "2b":
            member = replace(self.unit, name="T1 4h, moved stop", column=longer)
            return MovedStopView(self.tools, self.baseline), member
        if name == FIRST:
            return self.as_earlier, self.unit
        return self.judged, self.unit

    def replay(self, name: str) -> Replay:
        """A full replay of the account, with its limits working as they would have."""
        self.view, member = self._way(name)

        def rule(one: Member, now: int, enter: Enter) -> bool:
            return not his_hours(one, now) or self.reason(name, now, enter) is None

        kind = "version" if name in VERSIONS else "unchanged"
        self.hand(name, kind, SAID[name], [member], rule)
        found = self.found
        left = {}
        same = {"row": name, "form": SAID[name], "view": hs.HAND}
        for one in found.outcomes:
            if one.what == LEFT_OUT:
                why = self.reason(name, one.now, one.enter) or LEFT_OUT
                left[one.enter.coin, one.enter.side, one.now] = why
                self._signal_line(same, one.member, [member], one.now, one.enter, why)
        made = Replay(
            name, found.trades, found.days(STRESS), left, signals=len(found.outcomes)
        )
        made.refused = Counter(one.what for one in found.skipped)
        made.for_an_old_one = self._refused_by_old(member, found)
        if isinstance(self.view, MovedStopView):
            made.at_day_10 = self.view.at_day_10(found.trades)
        self.replays[name] = made
        self.say(f"{NAMES[self.key]}, {name}: {len(found.trades)} trades")
        return made

    def _refused_by_old(self, member: Member, found: Found) -> int:
        """Of the signals refused by the 2% limit, those that would clear that limit alone
        without the trades of that side open for over 10 days. The 100% limit is not
        looked at."""
        count, taken, still = 0, iter(found.trades), list[HandTrade]()
        for one in found.outcomes:
            if one.what not in ("trade", OVER_RISK):
                continue
            made = self.view.trade(member, one.now, one.enter)
            assert isinstance(made, HandTrade)
            if one.what == "trade":
                still.append(next(taken))
                continue
            limit = made.entry - LONGEST * HOUR_MS
            young = (
                t.risk
                for t in still
                if t.side == made.side and t.free > made.entry and t.entry >= limit
            )
            count += made.risk + sum(young, ZERO) <= SIDE_RISK
        return count

    def randoms(self) -> list[RandomAccount]:
        """1,000 full replays beside 3a, which take the coins they draw."""
        found = []
        for replica in range(1, REPLICAS + 1):
            may = drawn(self.key, replica, self.moments)

            def rule(
                one: Member,
                now: int,
                enter: Enter,
                may: Mapping[int, frozenset[str]] = may,
            ) -> bool:
                return enter.coin in may[now]

            one = self.judged.run([self.unit], rule)
            total = sum((t.net() for t in one.trades), ZERO)
            found.append(
                RandomAccount(total, len(one.trades), position_hours(one.trades))
            )
        return found


# ---- the first check ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Earlier:
    """An earlier run of unchanged T1, as its files were saved."""

    report: str
    sha256: str  # of the report; the report names the hashes of its lists
    row: str
    lists: str  # how the names of its lists begin
    total: str
    trades: int


EARLIER = {
    SEVEN: Earlier(
        "hand-report.json",
        "f29c4b81ac21f487af3f597eda06805d20cc43eefb87b333ebde207683e9d450",  # pragma: allowlist secret
        f"lead: {THE_UNIT}",
        "hand-",
        "1163.45",
        759,
    ),
    SIX: Earlier(
        "t1-check-coins-result.json",
        "dbb9127ab00a1e2fa89d403298d58416d853b20402b36428547d4ddfd29cd2b8",  # pragma: allowlist secret
        THE_UNIT,
        "check-coins-",
        "494.61",
        692,
    ),
}
LISTS = {
    "trades": ("coin", "side", "signal_time"),
    "signals": ("coin", "side", "signal_time"),
    "days": ("costs", "day"),
}
_NAMING = ("row", "form", "view")


def _lines(data: bytes, row: str, form: str) -> Iterator[dict[str, str]]:
    with gzip.open(io.BytesIO(data), "rt", encoding="utf-8", newline="") as text:
        for one in csv.DictReader(text):
            if (one["row"], one["form"], one["view"]) == (row, form, hs.HAND):
                yield {k: v for k, v in one.items() if k not in _NAMING}


def differences(
    mine: Sequence[Mapping[str, str]],
    theirs: Sequence[Mapping[str, str]],
    key: Sequence[str],
) -> dict[str, int]:
    """Field -> in how many lines it differs."""
    here, there = (
        {tuple(one[k] for k in key): one for one in lines} for lines in (mine, theirs)
    )
    found: Counter[str] = Counter()
    if len(here) != len(mine) or len(there) != len(theirs):
        found["a line twice"] += 1
    found["only in this replay"] = len(here.keys() - there.keys())
    found["only in the saved list"] = len(there.keys() - here.keys())
    for at in here.keys() & there.keys():
        one, other = here[at], there[at]
        for name in one.keys() | other.keys():
            found[name] += one.get(name) != other.get(name)
    return {name: count for name, count in sorted(found.items()) if count}


def first_check(account: Account, folder: Path, old: Earlier) -> dict[str, Any]:
    """T1 by the rule of its earlier run against the saved lists, at their own precision.
    Raises, and names the fields, if anything differs."""
    where = NAMES[account.key]
    raw = (folder / old.report).read_bytes()
    if hashlib.sha256(raw).hexdigest() != old.sha256:
        raise ReadOnlyError(f"WRONG_LISTS: {old.report} is not the posted report")
    report = json.loads(raw)
    row = next(one for one in account.rows if one.name == FIRST)
    saved = [
        one
        for one in report["rows"]
        if (one["row"], one["form"], one["view"]) == (old.row, hs.AS_IS, hs.HAND)
    ]
    if len(saved) != 1:
        raise ReadOnlyError(f"WRONG_LISTS: {old.report} has not one row of T1")
    wrong: list[str] = []
    figures = json.loads(json.dumps(row.figures))
    figures["years"] = {str(y): hs._show(value, 3) for y, value in row.years.items()}
    known = saved[0]["figures"] | {"years": saved[0]["years"]}
    wrong += [
        f"figure {name}"
        for name in sorted(figures.keys() | known.keys())
        if figures.get(name) != known.get(name)
    ]
    if abs(row.total - D(old.total)) >= D("0.01"):
        wrong.append("the posted total")
    if row.figures["trades"] != old.trades:
        wrong.append("the posted number of trades")
    counts = {}
    ours = {
        "trades": account.trades, "signals": account.signals, "days": account.days
    }  # fmt: skip
    for name, key in LISTS.items():
        file = f"{old.lists}{name}.csv.gz"
        data = (folder / file).read_bytes()
        if hashlib.sha256(data).hexdigest() != report["tables"][file]:
            raise ReadOnlyError(f"WRONG_LISTS: {file} is not the list of its report")
        mine = list(_lines(ours[name].data(), FIRST, SAID[FIRST]))
        theirs = list(_lines(data, old.row, hs.AS_IS))
        counts[name] = len(theirs)
        wrong += [
            f"{name}: {field} ({count})"
            for field, count in differences(mine, theirs, key).items()
        ]
    if wrong:
        raise ReadOnlyError(
            f"FIRST_CHECK_FAILED on {where}: {'; '.join(wrong)}. No version was run"
        )
    return {
        "account": where,
        "report": old.report,
        "report_sha256": old.sha256,
        "lines_compared": counts,
        "total": hs._show(row.total, 3),
        "largest_fall": row.figures["largest_fall_1_5x"],
        "differences": "none",
    }


# ---- what is shown -----------------------------------------------------------------------------------


def _sum(trades: Sequence[HandTrade]) -> Decimal:
    return sum((t.net() for t in trades), ZERO)


def _part(trades: Sequence[HandTrade]) -> dict[str, Any]:
    return {"trades": len(trades), "usdt": hs._show(_sum(trades), 3)}


def longest_wait(days: Mapping[int, Decimal]) -> int:
    value = peak = ZERO
    high, longest = FIRST_DAY - 1, 0
    for day, booked in enumerate(series(days, FIRST_DAY, END_DAY), FIRST_DAY):
        value += booked
        if value > peak:
            peak, high = value, day
        longest = max(longest, day - high)
    return longest


def figures(one: Replay, coins: Sequence[str]) -> dict[str, Any]:
    trades, count, result = one.trades, len(one.trades), one.result
    booked = {y: result.year(y) for y in range(2020, 2025)}
    return {
        "total": hs._show(result.total, 3),
        "trades": count,
        "share_won": hs._show(D(sum(t.net() > 0 for t in trades)) / count, 4)
        if count
        else None,
        "share_won_1x": hs._show(D(sum(t.net(D(1)) > 0 for t in trades)) / count, 4)
        if count
        else None,
        "usdt_a_trade": hs._show(result.total / count, 3) if count else None,
        "largest_fall": hs._show(result.fall, 3),
        "longest_wait_in_days": longest_wait(one.days),
        "score": hs._show(score(series(one.days, FIRST_DAY, END_DAY)), 4),
        "after_costs_1x": hs._show(sum((t.net(D(1)) for t in trades), ZERO), 3),
        "before_costs": hs._show(sum((t.gross for t in trades), ZERO), 3),
        "position_hours": hs._show(one.position_hours(), 0),
        "signals": one.signals,
        "without_a_trade": dict(sorted(one.refused.items())),
        "years": {str(y): hs._show(value, 3) for y, value in booked.items()},
        "coins": {coin: _part([t for t in trades if t.coin == coin]) for coin in coins},
        "buys": _part([t for t in trades if t.side == LONG]),
        "sells": _part([t for t in trades if t.side != LONG]),
        "entered_after_2024-12-21": _part(
            [t for t in trades if t.entry >= AFTER_THE_LIMIT]
        ),
    }


def split(mine: Replay, base: Replay) -> tuple[Decimal, Decimal, Decimal]:
    """The difference in three parts that add up to it: the changed results of trades
    both took, the trades only the version took, and less the trades only T1 took."""
    here, there = mine.by_key(), base.by_key()
    both = here.keys() & there.keys()
    changed = sum((here[k].net() - there[k].net() for k in both), ZERO)
    only = _sum([t for k, t in here.items() if k not in there])
    lost = _sum([t for k, t in there.items() if k not in here])
    return changed, only, -lost


def describe(
    mine: Replay, base: Replay, apart: Sequence[tuple[Replay, Replay]]
) -> dict[str, Any]:
    """The version beside its T1. For information; none of it is judged. ``apart``: the
    same two for each account by itself."""
    here, there = mine.by_key(), base.by_key()
    changed, only, lost = split(mine, base)
    best = sorted(base.trades, key=HandTrade.net, reverse=True)[:10]
    kept = [here[key_of(t)] for t in best if key_of(t) in here]
    reasons: dict[str, list[Key]] = defaultdict(list)
    for key, why in mine.left.items():
        reasons[why].append(key)
    found: dict[str, Any] = {
        "beside": base.name,
        "difference": hs._show(mine.result.total - base.result.total, 3),
        "difference_in_parts": {
            "trades_both_took": hs._show(changed, 3),
            "trades_only_the_version_took": hs._show(only, 3),
            "less_trades_only_t1_took": hs._show(lost, 3),
        },
        "trades_both_took": len(here.keys() & there.keys()),
        "only_the_version": _part([t for k, t in here.items() if k not in there]),
        "only_t1": _part([t for k, t in there.items() if k not in here]),
        "signals_left_out": {
            why: {"signals": len(keys)}
            | {
                f"in_{name}": value
                for name, value in _part([there[k] for k in keys if k in there]).items()
            }
            for why, keys in sorted(reasons.items())
        },
        "ten_best_of_t1": {
            "in_t1": hs._show(_sum(best), 3),
            "still_taken": len(kept),
            "in_the_version": hs._show(_sum(kept), 3),
            "given_up": hs._show(_sum(best) - _sum(kept), 3),
        },
    }
    if mine.name == "1a":
        found["smaller_t1"] = smaller(apart)
    if mine.name in ("2a", "2b"):
        found["exits"] = {"version": exits(mine), "t1": exits(base)}
    if mine.name == "2b":
        marks = Counter(mark for marks in mine.at_day_10.values() for mark in marks)
        found["at_day_10"] = {"decisions at day 10": len(mine.at_day_10)} | {
            mark: marks[mark] for mark in MARKS
        }
    return found


def smaller(apart: Sequence[tuple[Replay, Replay]]) -> dict[str, Any] | str:
    """A calculation, not an account that could be traded. Each account has its own
    ratio; both together are the sum of the two smaller accounts."""
    ratios, total = [], ZERO
    days: dict[int, Decimal] = {}
    for mine, base in apart:
        whole = base.position_hours()
        if not whole:
            return "not calculable: unchanged T1 has no position-hours"
        ratio = mine.position_hours() / whole
        ratios.append(str(hs._show(ratio, 4)))
        total += base.result.total * ratio
        days = _added(days, {day: value * ratio for day, value in base.days.items()})
    return {
        "ratio": " and ".join(ratios),
        "total": hs._show(total, 3),
        "largest_fall": hs._show(hs._fall(days), 3),
        "score": hs._show(score(series(days, FIRST_DAY, END_DAY)), 4),
    }


def both_t1(earlier: Replay, judged: Replay) -> dict[str, Any]:
    """The trades that only one of the two T1 lines has: together and apart."""
    old, now = earlier.by_key(), judged.by_key()
    only_old = [t for k, t in old.items() if k not in now]
    only_now = [t for k, t in now.items() if k not in old]
    return _part([*only_old, *only_now]) | {
        "only_as_in_the_earlier_run": _part(only_old),
        "only_judged": _part(only_now),
    }


def exits(one: Replay) -> dict[str, Any]:
    trades = one.trades
    hours = sum(t.out - t.entry for t in trades)
    return {
        "how_trades_ended": {
            name: _part([t for t in trades if t.why == why])
            for why, name in ENDS.items()
            if any(t.why == why for t in trades)
        },
        "average_days_held": hs._show(D(hours) / DAY_MS / len(trades), 2)
        if trades
        else None,
        "funding": hs._show(sum((t.funding for t in trades), ZERO), 3),
        "refused_by_the_2_percent_limit": one.refused[OVER_RISK],
        "of_these_clear_that_limit_without_trades_open_over_10_days": (
            one.for_an_old_one
        ),
    }


def beside_random(mine: Replay, randoms: Sequence[RandomAccount]) -> dict[str, Any]:
    def spread(values: Sequence[Decimal], digits: int) -> dict[str, Any]:
        return {
            "lowest": hs._show(min(values), digits),
            "middle": hs._show(median(values), digits),
            "highest": hs._show(max(values), digits),
        }

    total = mine.result.total
    return {
        "random_totals_below": sum(one.total < total for one in randoms),
        "random_totals_equal": sum(one.total == total for one in randoms),
        "of": len(randoms),
        "total": hs._show(total, 3),
        "random_total": spread([one.total for one in randoms], 3),
        "trades": len(mine.trades),
        "random_trades": spread([D(one.trades) for one in randoms], 1),
        "position_hours": hs._show(mine.position_hours(), 0),
        "random_position_hours": spread([one.position_hours for one in randoms], 0),
    }


def was_the_cross_late(
    account: Account, trades: Sequence[HandTrade]
) -> dict[str, list[Decimal | None]]:
    """How far the price had moved the trade's way before the signal candle, in ATR."""
    stops = {(e.coin, e.side, now): e for now, e in account.unit.said.enters}
    found: dict[str, list[Decimal | None]] = {
        ENDS[why]: [] for why in ("stop", "own exit", "time")
    }
    for t in trades:
        tape = account.market.tape(t.coin, "4h")
        last = tape.index(t.now) - 2  # the candle before the signal candle
        first = last - LATE_STEPS
        moved = None
        if tape.held(last) and tape.held(first):
            stop = stops[key_of(t)].stop_distance
            assert stop is not None
            change = D(tape.close[last] - tape.close[first]).scaleb(-8)
            moved = t.side * change / (stop / 2)
        found[ENDS[t.why]].append(moved)
    return found


def _late(found: Mapping[str, Sequence[Decimal | None]]) -> dict[str, dict[str, Any]]:
    shown = {}
    for name, values in found.items():
        known = [value for value in values if value is not None]
        shown[name] = {
            "trades": len(known),
            "average_atr": hs._show(sum(known, ZERO) / len(known), 3)
            if known
            else None,
            "middle_atr": hs._show(median(known), 3) if known else None,
            "above_zero": sum(value > 0 for value in known),
            "a_close_is_missing": len(values) - len(known),
        }
    return shown


def _judged(one: Judged) -> list[dict[str, Any]]:
    def show(value: Decimal | int | None) -> str:
        if value is None:
            return "not calculable"
        return str(value if isinstance(value, int) else hs._show(value, 4))

    return [
        {
            "line": line.name,
            "what": line.what,
            "found": show(line.found),
            "against": show(line.against),
            "met": line.met,
        }
        for line in one.lines
    ]


# ---- the run -------------------------------------------------------------------------------------------


NOT_RUN = "NOT RUN"
NOT_AVAILABLE = "not available"


@dataclass
class Study:
    accounts: dict[str, Account]
    randoms: dict[str, list[RandomAccount]]
    report: dict[str, Any]


def run(
    markets: Mapping[str, Market],
    minimums: Mapping[str, Minimums],
    folders: Mapping[str, Path],
    earlier: Mapping[str, Earlier] = EARLIER,
    say: Callable[[str], None] = lambda text: None,
    choose: Callable[[Mapping[str, Judged]], dict[str, str | None]] = go_on,
) -> Study:
    """``choose`` is the rule of section 4; only the self-check and the tests give
    another one, to walk through stage B on synthetic data."""
    for key, limits in ((SEVEN, SCREEN), (SIX, CHECK)):
        if markets[key].limits != limits or tuple(markets[key].coins) != limits.coins:
            raise ReadOnlyError(f"NOT_THE_COINS: not {NAMES[key]}")
    if not {*DESIGN_COINS, *CHECK_COINS} <= set(minimums):
        raise ReadOnlyError("WRONG_RULES: a coin is missing")
    accounts, checked = {}, []
    for key in ACCOUNTS:  # both checks come before the first version
        account = accounts[key] = Account(key, markets[key], minimums, say)
        account.replay(FIRST)
        checked.append(first_check(account, folders[key], earlier[key]))
        say(f"first check on {NAMES[key]}: no difference")
    seven, six = accounts[SEVEN], accounts[SIX]
    randoms: dict[str, list[RandomAccount]] = {}

    def stage(account: Account, names: Sequence[str], lines: Sequence[str]) -> Any:
        found = {}
        for name in names:
            mine = account.replay(name)
            totals: list[Decimal] = []
            if name == "3a":
                randoms[account.key] = account.randoms()
                totals = [one.total for one in randoms[account.key]]
            base = account.replays[base_of(name)]
            found[name] = judge(name, mine.result, base.result, lines, totals)
        return found

    for account in (seven, six):  # both, before anything is judged
        if not account.market.synthetic and account.tools.end != SCREEN_END:
            raise ReadOnlyError("INPUT_FAULT: the candles do not reach the end of 2024")
        check_time_exits(account.tools, account.unit)
    for account in (seven, six):
        account.replay(T1)
        account.replay(CUT)
    a: dict[str, Judged] = stage(seven, VERSIONS, STAGE_A)
    chosen = choose(a)
    b: dict[str, Judged] = stage(six, [n for n in chosen.values() if n], STAGE_B)
    through = [name for name in VERSIONS if name in b and b[name].passed]
    report = {
        "first_check": checked,
        "stage_a": {
            name: {"passed": one.passed, "lines": _judged(one)}
            for name, one in a.items()
        },
        "goes_to_stage_b": chosen,
        "stage_b": {
            name: {"passed": b[name].passed, "lines": _judged(b[name])}
            if name in b
            else NOT_RUN
            for name in VERSIONS
        },
        "came_through": through,
        **_shown(accounts, randoms),
    }
    return Study(accounts, randoms, report)


def base_of(name: str) -> str:
    return CUT if name in ("2a", "2b") else T1


def _shown(
    accounts: Mapping[str, Account], randoms: Mapping[str, list[RandomAccount]]
) -> dict[str, Any]:
    seven, six = accounts[SEVEN].replays, accounts[SIX].replays
    replays = {
        SEVEN: seven,
        SIX: six,
        BOTH: {
            name: one.with_(six[name]) for name, one in seven.items() if name in six
        },
    }
    coins = {SEVEN: DESIGN_COINS, SIX: CHECK_COINS, BOTH: (*DESIGN_COINS, *CHECK_COINS)}
    missing = {SEVEN: NOT_RUN, SIX: NOT_RUN, BOTH: NOT_AVAILABLE}
    late = {
        key: was_the_cross_late(one, one.replays[T1].trades)
        for key, one in accounts.items()
    }
    late[BOTH] = {end: late[SEVEN][end] + late[SIX][end] for end in late[SEVEN]}
    names = ("figures", "beside_t1", "beside_random", "first_check_beside_judged_t1")
    found: dict[str, Any] = {name: {} for name in names}
    for key, rows in replays.items():
        found["figures"][key] = {
            name: figures(rows[name], coins[key]) if name in rows else missing[key]
            for name in ROWS
        }
        found["beside_t1"][key] = {
            name: describe(
                rows[name],
                rows[base_of(name)],
                [
                    (one[name], one[base_of(name)])
                    for one in ((seven, six) if key == BOTH else (rows,))
                ],
            )
            if name in rows
            else missing[key]
            for name in VERSIONS
        }
        found["first_check_beside_judged_t1"][key] = both_t1(rows[FIRST], rows[T1])
        found["beside_random"][key] = missing[key]
        if "3a" in rows:
            drawn_ = randoms.get(key) or [
                RandomAccount(
                    one.total + other.total,
                    one.trades + other.trades,
                    one.position_hours + other.position_hours,
                )
                for one, other in zip(randoms[SEVEN], randoms[SIX], strict=True)
            ]
            found["beside_random"][key] = beside_random(rows["3a"], drawn_)
    found["was_the_cross_late"] = {key: _late(one) for key, one in late.items()}
    return found


# ---- the files ----------------------------------------------------------------------------------------------


def tables(study: Study) -> dict[str, bytes]:
    made = {}
    for key, account in study.accounts.items():
        for name, lines in (
            ("trades", account.trades),
            ("signals", account.signals),
            ("days", account.days),
        ):
            made[f"t1-ideas-{key}-{name}.csv.gz"] = lines.data()
        if "2b" in account.replays:
            made[f"t1-ideas-{key}-day-10.csv"] = hs._csv(
                [
                    {"coin": coin, "side": side, "signal_time": stamp(now)}
                    | {mark: int(mark in marks) for mark in MARKS}
                    for (coin, side, now), marks in account.replays[
                        "2b"
                    ].at_day_10.items()
                ]
            )
        if "3a" in account.replays:
            made[f"t1-ideas-{key}-ranking.csv"] = hs._csv(
                [
                    {"moment": stamp(one.now)}
                    | {
                        coin: hs._show(D(r.numerator) / r.denominator, 9)
                        if not isinstance(r, str)
                        else r
                        for coin, r in one.ratios.items()
                    }
                    | {"allowed": " ".join(c for c in one.ratios if c in one.allowed)}
                    for one in account.moments.values()
                ]
            )
            made[f"t1-ideas-{key}-random.csv"] = hs._csv(
                [
                    {
                        "replica": n,
                        "total": str(one.total),
                        "trades": one.trades,
                        "position_hours": hs._show(one.position_hours, 6),
                    }
                    for n, one in enumerate(study.randoms[key], 1)
                ]
            )
    return made


def write(out: Path, study: Study, facts: Mapping[str, Any]) -> tuple[str, str]:
    made = tables(study)
    for name, data in made.items():
        write_whole(out / name, data)
    synthetic = any(one.market.synthetic for one in study.accounts.values())
    report = {
        "study": STUDY,
        "label": "SYNTHETIC DATA: no result about any market"
        if synthetic
        else "A search on years already seen. It proves nothing by itself",
        **study.report,
        "random_accounts": {
            "seed": SEED,
            "replicas": REPLICAS,
            "generator": GENERATOR,
            "python": platform.python_version(),
            "synthetic_example": {
                "ranked": ["".join(one) for one in EXAMPLE_MOMENTS],
                **{f"replica 1, {key}": example(key) for key in ACCOUNTS},
            },
        },
        "readings": list(READINGS),
        "known_before": list(KNOWN),
        "facts": dict(facts),
        "tables": {
            name: hashlib.sha256(data).hexdigest() for name, data in made.items()
        },
    }
    return write_pair(out, REPORT, json.loads(json.dumps(report)), to_markdown)


def _table(head: Sequence[str], rows: Iterator[Sequence[Any]]) -> list[str]:
    return [
        f"| {' | '.join(head)} |",
        "|---|" + "---:|" * (len(head) - 1),
        *(f"| {' | '.join(hs._cell(cell) for cell in row)} |" for row in rows),
        "",
    ]


def _stage_lines(report: Mapping[str, Any], key: str) -> Iterator[Sequence[Any]]:
    for name, one in report[key].items():
        if isinstance(one, str):
            yield name, "all", "-", "-", one
            continue
        for line in one["lines"]:
            met = MET if line["met"] else NOT_MET
            yield (
                name,
                f"{line['line']}: {line['what']}",
                line["found"],
                line["against"],
                met,
            )


FIGURES = {
    "total": "Total", "trades": "Trades", "share_won": "Won",
    "share_won_1x": "Won at 1x", "usdt_a_trade": "Per trade",
    "largest_fall": "Largest fall", "longest_wait_in_days": "Longest wait, days",
    "score": "Score", "after_costs_1x": "At 1x costs", "before_costs": "Before costs",
}  # fmt: skip


def _account_lines(report: Mapping[str, Any], key: str) -> Iterator[str]:
    rows = report["figures"][key]
    ran = {name: one for name, one in rows.items() if not isinstance(one, str)}
    yield f"## {NAMES[key].capitalize()}"
    yield ""
    yield from _table(
        ("Row", *FIGURES.values()),
        (
            (name, *(one[field] for field in FIGURES))
            if name in ran
            else (name, one, *["-"] * (len(FIGURES) - 1))
            for name, one in rows.items()
        ),
    )
    parts = {f"{y}": lambda one, y=y: one["years"][str(y)] for y in range(2020, 2025)}  # type: ignore[misc]
    parts |= {
        coin: lambda one, coin=coin: one["coins"][coin]["usdt"]  # type: ignore[misc]
        for coin in ran[T1]["coins"]
    }
    parts |= {side: lambda one, side=side: one[side]["usdt"] for side in SIDES}  # type: ignore[misc]
    yield from _table(
        ("Part", *ran),
        ((part, *(get(one) for one in ran.values())) for part, get in parts.items()),
    )
    beside = {
        name: one
        for name, one in report["beside_t1"][key].items()
        if not isinstance(one, str)
    }
    if beside:
        yield "Beside unchanged T1. 2a and 2b stand beside the T1 with their last entry date."
        yield ""
        yield from _table(
            (
                "Version",
                "Difference",
                "Trades both took",
                "Only the version",
                "Less only T1",
                "Ten best still taken",
                "Given up of them",
            ),
            (
                (
                    name,
                    one["difference"],
                    one["difference_in_parts"]["trades_both_took"],
                    one["difference_in_parts"]["trades_only_the_version_took"],
                    one["difference_in_parts"]["less_trades_only_t1_took"],
                    one["ten_best_of_t1"]["still_taken"],
                    one["ten_best_of_t1"]["given_up"],
                )
                for name, one in beside.items()
            ),
        )
    for name, one in beside.items():
        yield from _version_lines(name, one)
    chance = report["beside_random"][key]
    if not isinstance(chance, str):
        yield (
            f"- **3a** beside the random accounts: {chance['random_totals_below']} of"
            f" {chance['of']} totals are below its own {chance['total']}"
            f" ({chance['random_totals_equal']} equal). Random totals"
            f" {_spread(chance['random_total'])}. Trades {chance['trades']}, random"
            f" {_spread(chance['random_trades'])}. Position-hours"
            f" {chance['position_hours']}, random"
            f" {_spread(chance['random_position_hours'])}."
        )
    late = rows[FIRST]["entered_after_2024-12-21"]
    apart = report["first_check_beside_judged_t1"][key]
    yield (
        f"- **T1 as in the earlier run** beside the judged T1: {rows[FIRST]['total']} and"
        f" {rows[T1]['total']} USDT. They differ in {apart['trades']} trades, {apart['usdt']}"
        " USDT together. Only as in the earlier run:"
        f" {apart['only_as_in_the_earlier_run']['trades']}, {apart['only_as_in_the_earlier_run']['usdt']} USDT;"
        f" only judged: {apart['only_judged']['trades']},"
        f" {apart['only_judged']['usdt']} USDT. Entered after 2024-12-21 in the"
        f" earlier way: {late['trades']}, {late['usdt']} USDT. No version is compared with"
        " the T1 as in the earlier run."
    )
    yield ""


SIDES = ("buys", "sells")


def _spread(one: Mapping[str, Any]) -> str:
    return f"{one['lowest']} to {one['highest']}, middle {one['middle']}"


def _version_lines(name: str, one: Mapping[str, Any]) -> Iterator[str]:
    for why, left in one["signals_left_out"].items():
        yield (
            f"- **{name}** left out {left['signals']} signals, {why}. Unchanged T1 made"
            f" {left['in_trades']} trades of them: {left['in_usdt']} USDT."
        )
    if one["signals_left_out"]:
        new = one["only_the_version"]
        yield (
            f"- **{name}** took {new['trades']} trades in their place: {new['usdt']} USDT."
        )
    if "smaller_t1" in one:
        small = one["smaller_t1"]
        yield "- **1a** beside a smaller T1: " + (
            small
            if isinstance(small, str)
            else f"unchanged T1 times {small['ratio']} gives {small['total']}, largest"
            f" fall {small['largest_fall']}, score {small['score']}."
        )
    for who, end in one.get("exits", {}).items():
        ends = "; ".join(
            f"{how}: {part['trades']}, {part['usdt']} USDT"
            for how, part in end["how_trades_ended"].items()
        )
        yield (
            f"- **{name}**, {'its T1' if who == 't1' else 'the version'}: {ends}. Average"
            f" days held {hs._cell(end['average_days_held'])}, funding {end['funding']}. The"
            f" 2% limit of their side refused {end['refused_by_the_2_percent_limit']}"
            " signals; of these,"
            f" {end['of_these_clear_that_limit_without_trades_open_over_10_days']} would"
            " clear that limit alone if the trades of that side open for more than ten"
            " days were taken away. Other limits may still have refused them."
        )
    if "at_day_10" in one:
        counts = "; ".join(f"{what}: {n}" for what, n in one["at_day_10"].items())
        yield (
            f"- **{name}**, {counts}. One trade can count in more than one way. A decision"
            " outside his hours is an exception of the simulation, not something he could"
            " do by hand."
        )


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    through, facts = report["came_through"], report["facts"]
    lines = [
        f"# `{STUDY}`: four changed versions of T1 on 2020-07 to 2024-12",
        "",
        f"_{report['label']}_",
        "",
        f"**Came through both stages: {', '.join(through) if through else 'none'}.**"
        " Unchanged T1's own read stays as planned.",
        "",
        "USDT on a starting book of 1,000 for each account, after 1.5x costs, hand view."
        " No counted trial.",
        "",
        *(f"- **{name}:** {SAID[name]}" for name in VERSIONS),
        "- **Unchanged T1** in the lines and tables below is the judged T1: the entry time"
        " alone settles whether a signal is too late. For 2a and 2b its last entry is"
        " 2024-12-01.",
        "",
        f"2b: {STOP_SENTENCE}",
        "",
        "## The first check",
        "",
        *_table(
            ("Account", "Trades", "Signals", "Day values", "Total", "Largest fall", "Differences"),
            (
                (
                    one["account"],
                    *(one["lines_compared"][name] for name in LISTS),
                    one["total"],
                    one["largest_fall"],
                    one["differences"],
                )
                for one in report["first_check"]
            ),
        ),
        "## Stage A, the seven design coins",
        "",
        *_table(
            ("Version", "Line", "Found", "Against", "Result"), _stage_lines(report, "stage_a")
        ),
        "Goes to stage B: "
        + "; ".join(
            f"{idea}: {name or 'none'}"
            for idea, name in report["goes_to_stage_b"].items()
        )
        + ".",
        "",
        "## Stage B, the six check coins",
        "",
        *_table(
            ("Version", "Line", "Found", "Against", "Result"), _stage_lines(report, "stage_b")
        ),
    ]  # fmt: skip
    for key in (SEVEN, SIX, BOTH):
        lines += _account_lines(report, key)
    lines += [
        "## Was the cross late?",
        "",
        "Unchanged T1's trades: how far the price had moved the trade's way in the 12"
        " candles before the signal candle, in ATR. Nothing is judged.",
        "",
        *_table(
            ("Account and end", "Trades", "Average", "Middle", "Above zero", "Not known"),
            (
                (f"{NAMES[key]}, {end}", *one.values())
                for key, ends in report["was_the_cross_late"].items()
                for end, one in ends.items()
            ),
        ),
        "## The random accounts",
        "",
        f"{report['random_accounts']['generator']} Python"
        f" {report['random_accounts']['python']}. SYNTHETIC example:"
        f" {report['random_accounts']['synthetic_example']}.",
        "",
        "## What was known before",
        "",
        *(f"- {one}" for one in report["known_before"]),
        "",
        "## How the text was read",
        "",
        *(f"- {one}" for one in report["readings"]),
        "",
        "## Hashes (sha256)",
        "",
        *(f"- `{name}`: `{sha}`" for name, sha in report["tables"].items()),
        f"- Report json: `{digest}`",
        *(f"- {name}: `{value}`" for name, value in facts.items() if name != "files_sha256"),
        "",
    ]  # fmt: skip
    return "\n".join(lines)


# ---- the self-check, on synthetic data -----------------------------------------------------------------------


def synthetic_markets(days: int = 440, start: str = "2021-06-01") -> dict[str, Market]:
    """SYNTHETIC: the made-up prices of the check coins' self-check, once under the names
    of the check coins and once, in the other order, under those of the design coins."""
    rows = check.synthetic_rows(days, start)
    made = {
        coin: coin_data(coin, *one, limits=SCREEN if coin == check.BTC else CHECK)
        for coin, one in rows.items()
    }
    six = check.check_market(
        {c: made[c] for c in CHECK_COINS}, made[check.BTC], True, {}
    )
    seven = {
        coin: coin_data(coin, *one)
        for coin, one in zip(DESIGN_COINS, reversed(rows.values()), strict=True)
    }
    return {SEVEN: Market(seven, True, {}), SIX: six}


SYNTHETIC_MINIMUMS = {
    coin: Minimums(D(5), D("0.0001"), D("0.0001"))
    for coin in (*DESIGN_COINS, *CHECK_COINS)
}


def synthetic_earlier(
    markets: Mapping[str, Market], folder: Path
) -> tuple[dict[str, Path], dict[str, Earlier]]:
    """What the two older programs save about unchanged T1 on these made-up prices."""
    old, unit = (
        hs.Study(markets[SEVEN], SYNTHETIC_MINIMUMS, lambda text: None),
        the_unit(markets[SEVEN]),
    )
    old.hand(f"lead: {unit.name}", "lead", hs.AS_IS, [unit])
    folders = {SEVEN: folder / SEVEN, SIX: folder / SIX}
    lists = hs.tables(old, {"choice": (), "four_way": ()})
    for name, data in lists.items():
        write_whole(folders[SEVEN] / name, data)
    row = old.rows[0]
    saved = {
        "tables": {n: hashlib.sha256(d).hexdigest() for n, d in lists.items()},
        "rows": [
            {
                "row": row.name,
                "form": row.form,
                "view": row.view,
                "figures": row.figures,
                "years": {str(y): hs._show(value, 3) for y, value in row.years.items()},
            }
        ],
    }
    write_whole(folders[SEVEN] / "hand-report.json", json.dumps(saved).encode())
    study, beside = t1.run(markets[SIX], SYNTHETIC_MINIMUMS)
    nothing = {
        "known_before": (), "readings": (), "file_check_sha256": "",
        "order_minimums_sha256": "", "code_commit": "", "ledger_trials_before": 0,
    }  # fmt: skip
    t1.write(folders[SIX], study, beside, nothing, "", "")
    known = {}
    for key, one in ((SEVEN, old.rows[0]), (SIX, study.rows[0])):
        raw = (folders[key] / EARLIER[key].report).read_bytes()
        known[key] = replace(
            EARLIER[key],
            sha256=hashlib.sha256(raw).hexdigest(),
            total=str(one.total.quantize(D("0.01"))),
            trades=one.figures["trades"],
        )
    return folders, known


def self_check() -> str:
    """The whole way on synthetic data, before any data file is opened: the first check
    against what the older programs save, both stages, and the report, recounted from
    its lists. Raises if anything is not as it should."""
    _need(
        (example(SEVEN), example(SIX)) == (["GEBD", "ABE", "C"], ["CAFB", "BFC", "C"]),
        "the example draws",
    )
    markets, small = synthetic_markets(), D("0.0001")
    with tempfile.TemporaryDirectory() as name:
        folders, earlier = synthetic_earlier(markets, Path(name))
        every: dict[str, str | None] = {"idea 1": "1a", "idea 2": "2b", "idea 3": "3a"}
        study = run(
            markets, SYNTHETIC_MINIMUMS, folders, earlier, choose=lambda judged: every
        )
        _need(study.report["stage_b"]["2a"] == NOT_RUN, "a version not sent to stage B")
        wrong = earlier | {SIX: replace(earlier[SIX], trades=earlier[SIX].trades + 1)}
        try:
            run(markets, SYNTHETIC_MINIMUMS, folders, wrong)
        except ReadOnlyError as exc:
            _need("FIRST_CHECK_FAILED" in str(exc), "the first check")
        else:
            _need(False, "the first check let a difference through")
        _, text = write(Path(name) / "out", study, {})
    _need("SYNTHETIC" in text and "Came through" in text, "the report")
    count = 0
    for key, account in study.accounts.items():
        for row, one in account.replays.items():
            lines = list(_lines(account.trades.data(), row, SAID[row]))
            days = [
                D(line["usdt"])
                for line in _lines(account.days.data(), row, SAID[row])
                if line["costs"] == "1.5x"
            ]
            total = sum((_net(line) for line in lines), ZERO)
            _need(len(lines) == len(one.trades) > 20, f"{key}, {row}: too few trades")
            _need(abs(total - one.result.total) < small, f"{key}, {row}: the total")
            _need(abs(sum(days, ZERO) - total) < small, f"{key}, {row}: the days")
            count += len(lines)
            if row in VERSIONS:
                base = account.replays[base_of(row)]
                whole = one.result.total - base.result.total
                parts = sum(split(one, base), ZERO)
                _need(abs(parts - whole) < small, f"{key}, {row}: the three parts")
    try:
        Tape(DESIGN_COINS[0], "15m").add(SCREEN_END, (1, 1, 1, 1, 1, -1))
    except ReadOnlyError:
        pass
    else:
        _need(False, "a row from 2025 was taken")
    return f"self-check on synthetic data passed: {count} trades recounted"


def _net(line: Mapping[str, str]) -> Decimal:
    """A trade's result once more, from the prices in the list."""
    paid, got, quantity = (D(line[k]) for k in ("price_in", "price_out", "quantity"))
    rate = D("0.0008") if line["coin"] in ("BTCUSDT", "ETHUSDT") else D("0.0010")
    gross = int(line["side"]) * quantity * (got - paid)
    return gross + D(line["funding"]) - D("1.5") * rate * quantity * (paid + got)


# ---- the command --------------------------------------------------------------------------------------------------


def texts(folder: Path) -> None:
    hs.require(folder)
    library.require(folder, library.T1_TEXTS)
    library.require(folder, IDEAS_TEXTS)


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "t1-ideas-old-years",
        help=f"{STUDY} (#516): four changed versions of T1 on 2020-07 to 2024-12, on the"
        " seven design coins and then the six check coins. A search on seen years.",
    )
    command.add_argument("--stage", choices=("self-check", "run"), required=True)
    broad = Path(f"research-output/{BROAD}")
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    command.add_argument("--files", type=Path, default=broad / f"{FILES_REPORT}.json")
    command.add_argument("--files-sha256", help="Of the file check's json, as posted")
    command.add_argument("--rules", type=Path, default=broad / RULES_FILE)
    command.add_argument("--rules-sha256", help="Of Binance's order minimums as stored")
    command.add_argument(
        "--seven-lists",
        type=Path,
        default=Path(f"research-output/{hs.STUDY}"),
        help="The folder with the saved lists of T1 on the seven coins",
    )
    command.add_argument(
        "--six-lists",
        type=Path,
        default=Path(f"research-output/{t1.STUDY}"),
        help="The folder with the saved lists of T1 on the six coins",
    )
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--out", type=Path, default=Path(f"research-output/{STUDY}"))
    command.add_argument(
        "--run-approval", help="Address of the owner's yes to this run on #516"
    )


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        texts(args.texts)
        if args.stage == "run":
            library.require_yes(args.run_approval, "the run on the old years")
            if not args.files_sha256 or not args.rules_sha256:
                raise ReadOnlyError(
                    "NEEDS_HASHES: give --files-sha256 and --rules-sha256"
                )
            if (args.out / f"{REPORT}.json").exists():
                raise ReadOnlyError("RUN_BEFORE: the output folder has a report")
        low_priority()
        started = time.monotonic()
        print(self_check(), flush=True)
        if args.stage == "self-check":
            return
        minimums, read_on = read_rules(args.rules, args.rules_sha256)
        rows, ledger_sha256 = trial_ledger.load()
        held = check.read_check(args.files, args.files_sha256)
        markets: dict[str, Market] = {
            SEVEN: load(args.data, args.files, args.files_sha256),
            SIX: check.load(args.data, held),
        }
        print(f"files read: {time.monotonic() - started:.0f} s", flush=True)
        study = run(
            markets,
            minimums,
            {SEVEN: args.seven_lists, SIX: args.six_lists},
            say=lambda text: print(text, flush=True),
        )
        pinned = library.T1_TEXTS | IDEAS_TEXTS
        facts = {
            "code_commit": commit,
            "run_approval": args.run_approval,
            "file_check_sha256": args.files_sha256,
            "order_minimums_sha256": args.rules_sha256,
            "order_minimums_read_on": read_on,
            "ledger_sha256": ledger_sha256,
            "ledger_trials_before": trial_ledger.trial_count(rows),
            "files_sha256": dict(markets[SEVEN].files) | dict(markets[SIX].files),
        } | {f"{name} ({at})": sha for name, (at, sha) in pinned.items()}
        digest, _ = write(args.out, study, facts)
        through = ", ".join(study.report["came_through"]) or "none"
        sys.stdout.write(
            f"Came through both stages: {through}. {time.monotonic() - started:.0f} s."
            f" Wrote {REPORT}.md, {REPORT}.json (sha256 {digest}) and"
            f" {len(tables(study))} lists in the output folder.\n"
        )

    folders = (args.data, args.files, args.rules, args.seven_lists, args.six_lists)
    return guarded(work, (*folders, args.texts, args.out))

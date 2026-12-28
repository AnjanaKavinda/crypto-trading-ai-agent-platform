"""`broad-signal-study-v1`: the one sealed read of a frozen candidate, 2025-01-01 to
2026-11-30, on all 13 coins.

Two candidates exist: ``BOOK L`` on 4h (issuecomment-8127493360; approved in
issuecomment-8138656825) and M6 on 4h, buys only (issuecomment-8136189251, section 4;
approved in issuecomment-8136922521). Three stages, in this order:

- ``files``: which rows of the window are held. No price, no result.
- ``freeze``: the record of everything that is fixed. Opens no candle file. Its hash is
  posted on #516 before the read.
- ``read``: once for each candidate, with the hash of its freeze record. Refused if the
  code, a text, a file or the ledger differs from that record.

That a candidate has been read is kept in the user's own folder, whatever output folder
or checkout is used, and later in the trial ledger.
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_window as window
from trading_platform_api.research import trial_ledger
from trading_platform_api.research.broad_data import DAY_MS, STEP, Candle, Market
from trading_platform_api.research.broad_extra import RULES_FILE, read_rules
from trading_platform_api.research.broad_files import CHECK_COINS, STUDY, stamp
from trading_platform_api.research.broad_library import (
    LONG,
    Enter,
    ManyCoins,
    Say,
    Signal,
)
from trading_platform_api.research.broad_market import Baseline
from trading_platform_api.research.broad_signals import B1
from trading_platform_api.research.broad_signals_2 import enters
from trading_platform_api.research.broad_table import (
    Bench,
    _show,
    block_draws,
    compact,
    daily,
    drawdown,
    measures,
    score,
    series,
)
from trading_platform_api.research.broad_times import year
from trading_platform_api.research.broad_trades import (
    ENTRY_DELAY,
    Minimums,
    Tools,
    Trade,
    _closes,
    cell,
    check_book,
    counts_from,
    listen,
)
from trading_platform_api.research.long_run import low_priority, only_one, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)
from trading_platform_api.research.statistics_v2 import StatisticsError, moments

D = Decimal
FRAME = "4h"
RESAMPLES, SEED = 200_000, 20261228  # statistics rules v3: a first check
LEAST_DAYS, LEAST_COINS = 10, 7
PROMISING_P, GOOD_SCORE = D("0.10"), D("1.0")
# PASS_TO_FORWARD, on the six check coins (issuecomment-8138505183)
CLAIM_P, CLAIM_SHARPE, CLAIM_FALL = D("0.005"), D("0.3"), D("0.25")
CLAIM_TRADES, CLAIM_DAYS = 50, 20
SIX_PLACES = 7  # addendum 1, section C: one seventh on the six check coins
FIRST, END = window.WINDOW.start // DAY_MS, window.WINDOW.end // DAY_MS


# ---- M6, buys only -----------------------------------------------------------------------


class Company:
    """Who else broke the same way, at this candle or in the five before it."""

    def __init__(self, coins: tuple[str, ...], timeframe: str) -> None:
        self.coins, self.step = coins, STEP[timeframe]
        # Two thirds of the others, rounded up. The coins are the fixed list, so the
        # number does not fall when one of them has no candle.
        self.needed = -(-2 * (len(coins) - 1) // 3)
        self.breaks = {coin: B1(coin, timeframe) for coin in coins}
        self.last: dict[tuple[str, int], int] = {}
        self.seen = dict.fromkeys(coins, 0)
        self.judged: dict[str, deque[int]] = {coin: deque(maxlen=6) for coin in coins}

    def moment(
        self, now: int, candles: Mapping[str, Candle]
    ) -> list[tuple[Enter, int, int]]:
        """Every break with how many of the others keep it company, and of how many
        more nobody can say: history is missing."""
        broke: list[Enter] = []
        for coin, c in candles.items():
            if self.seen[coin] >= 48:
                self.judged[coin].append(now)
            self.seen[coin] += 1
            for say in enters(self.breaks[coin].candle(c)):
                self.last[coin, say.side] = now
                broke.append(say)
        since, found = now - 5 * self.step, []
        for say in broke:
            others = [coin for coin in self.coins if coin != say.coin]
            alone = [c for c in others if self.last.get((c, say.side), -1) < since]
            blind = sum(sum(at >= since for at in self.judged[c]) < 6 for c in alone)
            found.append((say, len(others) - len(alone), blind))
        return found


class BreakWithCompany(ManyCoins):
    """M6 as section 4 of issuecomment-8136189251 has it: the buys alone."""

    def __init__(self, coins: tuple[str, ...], timeframe: str) -> None:
        super().__init__(coins, timeframe)
        self.company = Company(coins, timeframe)

    def moment(self, now: int, candles: Mapping[str, Candle]) -> Iterable[Say]:
        for say, company, _ in self.company.moment(now, candles):
            if say.side == LONG and company >= self.company.needed:
                yield say


def lost_to_history(market: Market) -> list[tuple[int, str]]:
    """The buys that company did not confirm, but might have if no history was
    missing."""
    company = Company(tuple(market.coins), FRAME)
    counts = counts_from(market, M6_BUYS, FRAME)
    return [
        (now, say.coin)
        for now, candles in _closes(market, FRAME)
        for say, others, blind in company.moment(now, candles)
        if say.side == LONG
        and now >= counts[say.coin]
        and now + ENTRY_DELAY < market.limits.end
        and others < company.needed <= others + blind
    ]


# ---- the candidates ----------------------------------------------------------------------

_ISSUE = (
    "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516"
    "#issuecomment-"
)


@dataclass(frozen=True)
class Candidate:
    key: str  # its name in the command, the files, the register and the ledger
    name: str
    rule: str
    signals: tuple[Signal, ...]
    side: int | None
    approval: str  # the address of the owner's yes to this very read
    single: bool  # a single rule can reach PASS_TO_FORWARD, a book cannot
    market_guard: bool

    @property
    def members(self) -> dict[str, int]:
        return {one.code: one.default_hold(FRAME) for one in self.signals}


def _entry(code: str) -> Signal:
    return next(one for one in library.LIBRARY if one.code == code)


M6_BUYS = Signal(
    "M6",
    "Break with company, buys only",
    (FRAME,),
    BreakWithCompany,
    defaults={FRAME: 240},
    warm_up=_entry("M6").warm_up,
    part=2,
)
CANDIDATES = {
    one.key: one
    for one in (
        Candidate(
            "book-l-4h",
            "BOOK L on 4h",
            "L3 (break of last week's high or low) and L4 (break and retest), each at"
            " its default hold with an equal share; standard stop; both sides; all hours",
            (_entry("L3"), _entry("L4")),
            None,
            _ISSUE + "8138656825",
            single=False,
            market_guard=False,
        ),
        Candidate(
            "m6-4h-buys",
            "M6 on 4h, buys only",
            "The coin closes above the highest high of the 48 candles before, and at"
            " least 8 of the other 12 coins had such a break at that candle or in the"
            " five before; hold 10 days; standard stop; buys only; all hours",
            (M6_BUYS,),
            LONG,
            _ISSUE + "8136922521",
            single=True,
            market_guard=True,
        ),
    )
}

READINGS = (  # answered in issuecomment-8138265103, approved in issuecomment-8138505183
    "WARM-UP: rows are opened from 2024-12-01 00:00 UTC for all 13 coins, to warm up the"
    " formulas and the ATR only. No trade and no figure before 2025-01-01 00:00 UTC.",
    "START: the first signal that counts is the one of the 4h candle that is complete"
    " at 2025-01-01 00:00; its entry is at 00:15. L4 may retest a level that broke, and"
    " company may count a break, in the last days of 2024.",
    "END: a trade is opened only if its whole hold ends inside the window. The last entry"
    " is 2026-11-28 20:15 for a hold of 48 hours and 2026-11-20 20:15 for 10 days. Later"
    " signals count as signals and are listed without a trade.",
    "PASS_TO_FORWARD for M6 is judged on the six check coins alone: p at or below 0.005,"
    " above zero at 1x and 1.5x costs, at least 50 trades and 20 days with a signal, a"
    " yearly Sharpe of at least 0.3 and a largest fall of at most 25% of the book (daily"
    " account value), both at 1x costs, and the market guard.",
    "The market guard is judged on all 13 coins for GOOD CASE and PROMISING, and on the"
    " six check coins for PASS_TO_FORWARD, with the 13-coin figure beside it.",
    "GOOD CASE is open to M6.",
    "'In 2025' and 'in 2026' go by the year of the entry.",
    "'Above the market' uses each coin's average hourly move of 2025, and of 2026 up to"
    " the window's end.",
    "On the six check coins a trade is one seventh of the book. It does not change p or"
    " the Sharpe; it sets the scale of the 25% limit.",
    "p: 200,000 resamples, mean block 10 days, seed 20261228, on the daily results at"
    " 1.5x costs, for the claim too. The level is 0.10 for the book as for a single rule.",
    "A run that broke off may be repeated with the same freeze record only if no figure"
    " was written or shown. The break and the repeat stand in this report.",
    "The owner's hours: the same rule run on the signals of those hours alone, as on"
    " the screen.",
)


# ---- the figures -------------------------------------------------------------------------


def p_values(
    rows: Sequence[Sequence[Decimal]], resamples: int = RESAMPLES, seed: int = SEED
) -> list[Decimal]:
    """Statistics rules v3: p = (1 + resamples with m* - m >= m) / (resamples + 1).
    All rows get the same resampled days."""
    doubled = []
    for row in rows:
        sums = [0]
        whole = compact(row)
        for value in (*whole, *whole):
            sums.append(sums[-1] + value)
        doubled.append(sums)
    n, count = len(rows[0]), [0] * len(rows)
    for begin, finish in block_draws(n, resamples, random.Random(seed)):
        for k, sums in enumerate(doubled):
            count[k] += sum(finish(sums)) - sum(begin(sums)) >= 2 * sums[n]
    return [D(1 + found) / (resamples + 1) for found in count]


Heard = Sequence[tuple[int, str]]  # when, and of which coin


def _sum(values: Iterable[Decimal], places: int) -> Decimal:
    return sum(values, D(0)) / places


def days_of(trades: Iterable[Trade], places: int) -> list[Decimal]:
    return series(daily(trades, places), FIRST, END)


def sharpe_1x(trades: Iterable[Trade], places: int) -> Decimal | None:
    """A year's Sharpe ratio of the daily results at 1x costs, days without any kept."""
    found: dict[int, Decimal] = defaultdict(Decimal)
    for t in trades:
        found[t.out // DAY_MS] += t.net_1x / places
    try:
        return moments(series(found, FIRST, END)).annualised_sharpe
    except StatisticsError:
        return None


def figures(
    trades: Sequence[Trade], signals: Heard, places: int, *, whole: bool = True
) -> dict[str, Any]:
    """``whole``: over the whole window, the only length with a score."""
    days = len({now // DAY_MS for now, _ in signals})
    found = measures(trades, len(signals), days, places)
    if not trades:
        return found
    if whole:
        values = days_of(trades, places)
        try:
            sharpe = moments(values).annualised_sharpe
        except StatisticsError:
            sharpe = None
        found["score_1_5x"] = _show(score(values), 3)
        found["sharpe_a_year_1_5x"] = _show(sharpe, 3)
        found["sharpe_a_year_1x"] = _show(sharpe_1x(trades, places), 3)
    return found | {
        "after_costs_1x_less_market": _show(
            _sum((t.net_1x - t.market for t in trades), places)
        ),
        "after_costs_1_5x_less_market": _show(
            _sum((t.net_stress - t.market for t in trades), places)
        ),
    }


@dataclass(frozen=True)
class Condition:
    what: str
    found: str
    met: bool


def _above(what: str, value: Decimal) -> Condition:
    return Condition(f"above zero {what}", str(_show(value)), value > 0)


def _at_most(what: str, value: Decimal, limit: Decimal, digits: int) -> Condition:
    return Condition(
        f"{what} at or below {limit}", str(_show(value, digits)), value <= limit
    )


def claim(
    *,
    p: Decimal,
    net_1x: Decimal,
    net_1_5x: Decimal,
    trades: int,
    days: int,
    sharpe: Decimal | None,
    fall: Decimal,
    guard: Decimal,
    guard_13: Decimal,
) -> list[Condition]:
    """PASS_TO_FORWARD: every figure but the last is that of the six check coins."""
    market = _above("against the market after 1.5x costs, six", guard)
    return [
        _at_most("six check coins: p", p, CLAIM_P, 5),
        _above("at 1x costs, six", net_1x),
        _above("at 1.5x costs, six", net_1_5x),
        Condition(
            f"at least {CLAIM_TRADES} trades, six", str(trades), trades >= CLAIM_TRADES
        ),
        Condition(
            f"at least {CLAIM_DAYS} days with a signal, six",
            str(days),
            days >= CLAIM_DAYS,
        ),
        Condition(
            f"Sharpe a year at 1x costs at least {CLAIM_SHARPE}, six",
            str(_show(sharpe, 3)),
            sharpe is not None and sharpe >= CLAIM_SHARPE,
        ),
        _at_most("six: largest fall at 1x costs", fall, CLAIM_FALL, 6),
        Condition(
            market.what, f"{market.found} (13 coins: {_show(guard_13)})", market.met
        ),
    ]


def shelves(
    candidate: Candidate,
    trades: Sequence[Trade],
    signals: Heard,
    places: int,
    p_all: Decimal,
    p_six: Decimal | None,
) -> tuple[str, dict[str, list[Condition]]]:
    """The first shelf whose every condition is met, and all conditions."""

    coins: dict[str, Decimal] = defaultdict(Decimal)
    years: dict[int, Decimal] = defaultdict(Decimal)
    for t in trades:
        coins[t.coin] += t.net_stress / places
        years[year(t.entry)] += t.net_stress / places
    many = sum(value > 0 for value in coins.values())
    total = _above(
        "in total at 1.5x costs", _sum((t.net_stress for t in trades), places)
    )
    in_coins = Condition(
        f"above zero in at least {LEAST_COINS} of 13 coins",
        str(many),
        many >= LEAST_COINS,
    )
    guard = []
    less = _sum((t.net_stress - t.market for t in trades), places)
    if candidate.market_guard:
        guard = [_above("against the market after 1.5x costs, 13 coins", less)]
    found_score = score(days_of(trades, places))
    found: dict[str, list[Condition]] = {}
    if candidate.single:
        assert p_six is not None
        six = [t for t in trades if t.coin in CHECK_COINS]
        found["PASS_TO_FORWARD"] = claim(
            p=p_six,
            net_1x=_sum((t.net_1x for t in six), SIX_PLACES),
            net_1_5x=_sum((t.net_stress for t in six), SIX_PLACES),
            trades=len(six),
            days=len({now // DAY_MS for now, coin in signals if coin in CHECK_COINS}),
            sharpe=sharpe_1x(six, SIX_PLACES),
            fall=drawdown(six, D(1), SIX_PLACES),
            guard=_sum((t.net_stress - t.market for t in six), SIX_PLACES),
            guard_13=less,
        )
    found["PROMISING, NOT PROVEN"] = [
        total,
        _above("in 2025", years[2025]),
        _above("in 2026", years[2026]),
        in_coins,
        _at_most("13 coins: p", p_all, PROMISING_P, 5),
        *guard,
    ]
    found["GOOD CASE"] = [
        total,
        in_coins,
        Condition(
            f"score at least {GOOD_SCORE}",
            str(_show(found_score, 3)),
            found_score is not None and found_score >= GOOD_SCORE,
        ),
        *guard,
    ]
    days = len({now // DAY_MS for now, _ in signals})
    if days < LEAST_DAYS:
        return f"TOO_FEW: {days} days with a signal, {LEAST_DAYS} needed", found
    for name, conditions in found.items():
        if all(one.met for one in conditions):
            return name, found
    return "NOT_SHOWN", found


def result(
    market: Market,
    candidate: Candidate,
    minimums: Mapping[str, Minimums] | None = None,
    resamples: int = RESAMPLES,
) -> dict[str, Any]:
    """Everything the read shows. Of a book: the book alone, never a member."""
    if tuple(market.coins) != window.COINS or market.limits != window.WINDOW:
        raise ReadOnlyError("NOT_THE_WINDOW: the sealed read is on all 13 coins")
    tools, baseline = Tools(market, minimums), Baseline(market)
    tools.members = len(candidate.signals)
    places = tools.slots * tools.members
    trades: dict[bool, list[Trade]] = {False: [], True: []}
    heard: dict[bool, list[tuple[int, str]]] = {False: [], True: []}
    why: dict[str, int] = defaultdict(int)
    for signal in candidate.signals:
        said = listen(market, [signal], FRAME)[signal.code]
        # The candle that ends with the window speaks for an entry after it.
        said.enters = [
            one for one in said.enters if one[0] + ENTRY_DELAY < market.limits.end
        ]
        bench = Bench(tools, signal, FRAME, said, baseline)
        make = bench.maker(bench.default, True)
        for owner_hours in trades:
            made, not_traded, signals = cell(
                said, make, side=candidate.side, owner_hours=owner_hours
            )
            trades[owner_hours] += made
            heard[owner_hours] += [(now, enter.coin) for now, enter in signals]
            for reason, count in () if owner_hours else not_traded.items():
                why[reason] += count
    every, signals_all = trades[False], heard[False]
    check_book(every, places)
    rows = [days_of(every, places)]
    six = [t for t in every if t.coin in CHECK_COINS]
    if candidate.single:
        rows.append(days_of(six, SIX_PLACES))
    p = p_values(rows, resamples)
    shelf, conditions = shelves(
        candidate, every, signals_all, places, p[0], p[1] if candidate.single else None
    )
    found: dict[str, Any] = {
        "shelf": shelf,
        "conditions": {
            name: [
                {"what": one.what, "found": one.found, "met": one.met} for one in part
            ]
            for name, part in conditions.items()
        },
        "all_13_coins": figures(every, signals_all, places)
        | {"p": _show(p[0], 5), "part_of_the_book_per_trade": f"1/{places}"},
        "by_year": {
            str(y): figures(
                [t for t in every if year(t.entry) == y],
                [s for s in signals_all if year(s[0] + ENTRY_DELAY) == y],
                places,
                whole=False,
            )
            for y in (2025, 2026)
        },
        "by_coin": {
            coin: figures(
                [t for t in every if t.coin == coin],
                [s for s in signals_all if s[1] == coin],
                places,
            )
            for coin in market.coins
        },
        "owners_hours": figures(trades[True], heard[True], places),
        "signals_without_a_trade": dict(sorted(why.items())),
        "daily_1_5x": {
            stamp(day * DAY_MS)[:10]: _show(value, 12)
            for day, value in sorted(daily(every, places).items())
        },
        "resamples": resamples,
        "seed": SEED,
    }
    if candidate.single:
        found["six_check_coins"] = figures(
            six, [s for s in signals_all if s[1] in CHECK_COINS], SIX_PLACES
        ) | {"p": _show(p[1], 5), "part_of_the_book_per_trade": f"1/{SIX_PLACES}"}
        lost = lost_to_history(market)
        found["signals_lost_to_missing_history"] = {
            "count": len(lost),
            "first": [f"{coin} {stamp(now)}" for now, coin in lost[:20]],
        }
    return found


# ---- once, and frozen before ---------------------------------------------------------------


def register() -> Path:
    """One for the user, not for a folder: another checkout or output folder does not
    open a second read."""
    return Path.home() / ".broad-signal-sealed-reads"


def require_approval(candidate: Candidate, address: str | None) -> str:
    library.require_yes(address, f"the sealed read of {candidate.name}")
    if address != candidate.approval:
        raise ReadOnlyError(
            f"WRONG_APPROVAL: that is not the owner's yes to {candidate.name}"
        )
    return candidate.approval


def read_before(candidate: Candidate) -> dict[str, Any] | None:
    """What the register says. Refuses if this candidate's result exists already."""
    try:
        rows, _ = trial_ledger.load()
    except trial_ledger.LedgerError as exc:
        raise ReadOnlyError(f"LEDGER: {exc}") from exc
    if any(row.study_id == STUDY and row.candidate == candidate.key for row in rows):
        raise ReadOnlyError(f"READ_BEFORE: {candidate.key} is in the trial ledger")
    path = register() / f"{candidate.key}.json"
    if not path.is_file():
        return None
    try:
        found: dict[str, Any] = json.loads(path.read_bytes())
        state = found["state"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ReadOnlyError("READ_BEFORE: the register cannot be understood") from exc
    if state != "opened":
        raise ReadOnlyError(
            f"READ_BEFORE: {candidate.key}, result sha256 {found.get('result_sha256')}."
            " Another run needs the owner's own yes"
        )
    return found


def frozen_facts(
    candidate: Candidate,
    approval: str,
    commit: str,
    check: Mapping[str, Any],
    check_sha256: str,
    rules_sha256: str,
) -> dict[str, Any]:
    rows, ledger_sha256 = trial_ledger.load()  # whole: ``read_before`` has read it
    return {
        "study": STUDY,
        "candidate": candidate.key,
        "name": candidate.name,
        "rule": candidate.rule,
        "timeframe": FRAME,
        "holds_in_hours": candidate.members,
        "side": "buys" if candidate.side == LONG else "both",
        "stop": "standard",
        "costs": ["1x", "1.5x"],
        "coins": list(window.COINS),
        "window": [stamp(window.WINDOW.start), stamp(window.WINDOW.end)],
        "warm_up_from": stamp(window.WARM_UP),
        "resamples": RESAMPLES,
        "seed": SEED,
        "approval": approval,
        "code_commit": commit,
        "file_check_sha256": check_sha256,
        "files_sha256": window.file_hashes(check),
        "order_minimums_sha256": rules_sha256,
        "texts_sha256": {
            f"{name} ({comment})": sha
            for name, (comment, sha) in (library.TEXTS | library.SEALED_TEXTS).items()
        },
        "ledger_sha256": ledger_sha256,
        "ledger_trials_before": trial_ledger.trial_count(rows),
        "readings": list(READINGS),
    }


def _bytes(record: Mapping[str, Any]) -> bytes:
    return (json.dumps(record, indent=1, sort_keys=True) + "\n").encode()


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def freeze(candidate: Candidate, facts: Mapping[str, Any], out: Path) -> str:
    if read_before(candidate) is not None:
        raise ReadOnlyError(
            "OPENED_BEFORE: a read of this candidate began under an earlier freeze"
            " record. Finish it with that record"
        )
    data = _bytes(dict(facts) | {"written_at": _now()})
    write_whole(out / f"{candidate.key}-freeze.json", data)
    return hashlib.sha256(data).hexdigest()


def open_read(
    candidate: Candidate, facts: Mapping[str, Any], out: Path, freeze_sha256: str
) -> dict[str, Any]:
    """The last step before the first row of the window is opened. Returns the register's
    entry, with every run so far."""
    path = out / f"{candidate.key}-freeze.json"
    if not path.is_file():
        raise ReadOnlyError("NO_FREEZE: the freeze record comes before the read")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != freeze_sha256:
        raise ReadOnlyError("WRONG_FREEZE: not the record whose sha256 was given")
    record = json.loads(raw)
    record.pop("written_at", None)
    now = json.loads(_bytes(facts))
    if record != now:
        differs = sorted(
            key for key in {*record, *now} if record.get(key) != now.get(key)
        )
        raise ReadOnlyError(f"NOT_AS_FROZEN: {', '.join(differs)}")
    before = read_before(candidate)
    if before is not None and before.get("freeze_sha256") != freeze_sha256:
        raise ReadOnlyError("READ_BEFORE: it was opened under another freeze record")
    # A run that broke off while the register says "opened" has written and shown no
    # figure. It may be run again with the same record, so the same code and data.
    runs = before["runs"] if before else []
    if runs and "broke_off" not in runs[-1]:
        runs[-1] |= {
            "broke_off": "at a time not known",
            "cause": "not known: the program was stopped from outside",
        }
    entry = {
        "candidate": candidate.key,
        "state": "opened",
        "freeze_sha256": freeze_sha256,
        "runs": [*runs, {"began": _now()}],
    }
    _mark(candidate, entry)
    return entry


def _mark(candidate: Candidate, entry: Mapping[str, Any]) -> None:
    write_whole(register() / f"{candidate.key}.json", _bytes(entry))


def read_once(
    candidate: Candidate,
    entry: dict[str, Any],
    work: Callable[[], dict[str, Any]],
    out: Path,
) -> str:
    """Work out the report, and only then write it. The register says "read" before the
    first figure leaves the program; from there on nothing opens a repeat."""
    try:
        report = work() | {"runs": entry["runs"]}
        digest = hashlib.sha256(_bytes(report)).hexdigest()
        to_markdown(report, digest)  # a report that cannot be made is no read yet
    except BaseException as exc:
        # Neither a figure nor a path stands in what is kept.
        cause = str(exc) if isinstance(exc, ReadOnlyError) else type(exc).__name__
        entry["runs"][-1] |= {"broke_off": _now(), "cause": cause}
        _mark(candidate, entry)
        raise
    _mark(
        candidate,
        entry | {"state": "read", "result_sha256": digest, "read_at": _now()},
    )
    return write_pair(out, f"{candidate.key}-result", report, to_markdown)[1]


# ---- the report ----------------------------------------------------------------------------

_LINES = {
    "score_1_5x": "Score (1.5x)",
    "p": "p",
    "after_costs_1_5x": "Total after costs, 1.5x",
    "after_costs_1x": "Total after costs, 1x",
    "before_costs": "Total before costs",
    "above_the_market": "Above the market, before costs",
    "after_costs_1x_less_market": "Above the market, after costs, 1x",
    "after_costs_1_5x_less_market": "Above the market, after costs, 1.5x",
    "drawdown_1x": "Largest fall, 1x",
    "drawdown_1_5x": "Largest fall, 1.5x",
    "sharpe_a_year_1x": "Sharpe a year (1x)",
    "sharpe_a_year_1_5x": "Sharpe a year (1.5x)",
    "signals": "Signals",
    "days_with_a_signal": "Days with a signal",
    "trades": "Trades",
    "win_rate": "Win rate (1x)",
    "average_win": "Average win, share of the trade",
    "average_loss": "Average loss, share of the trade",
    "trades_within_cost_cap": "Trades within the cost cap",
    "too_small_share": "Trades too small for a 1,000 USDT book",
    "small_account": "Small account",
    "part_of_the_book_per_trade": "Each trade, part of the book",
}


def _table(columns: Mapping[str, Mapping[str, Any]]) -> Iterator[str]:
    yield "| | " + " | ".join(columns) + " |"
    yield "|---|" + "---:|" * len(columns)
    for key, name in _LINES.items():
        if any(key in one for one in columns.values()):
            cells = (one.get(key) for one in columns.values())
            shown = ("-" if value is None else str(value) for value in cells)
            yield f"| {name} | " + " | ".join(shown) + " |"
    yield ""


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    found, frozen = report["result"], report["frozen"]
    met = {True: "met", False: "NOT met"}
    main = {"All 13 coins": found["all_13_coins"]}
    main |= {y: one for y, one in found["by_year"].items()}
    main["Owner's hours"] = found["owners_hours"]
    if "six_check_coins" in found:
        main["Six check coins"] = found["six_check_coins"]
    lines = [
        f"# `{STUDY}`: the sealed read of {frozen['name']}",
        "",
        f"**Shelf: {found['shelf']}.** No shelf below `PASS_TO_FORWARD` is a claim of an"
        " edge, and none allows live use.",
        "",
        f"{frozen['rule']}. Window {frozen['window'][0]} to {frozen['window'][1]} (UTC,"
        f" end not included). Rows from {frozen['warm_up_from']} on were read to warm up"
        " only: no trade and no figure before the window. Results are shares of the"
        " starting book.",
        "",
        "| Shelf | Condition | Found | |",
        "|---|---|---:|---|",
        *(
            f"| {name} | {one['what']} | {one['found']} | {met[one['met']]} |"
            for name, part in found["conditions"].items()
            for one in part
        ),
        "",
        *_table(main),
        "**By coin**",
        "",
        "| Coin | Signals | Trades | Win rate | After costs, 1x | 1.5x |"
        " Above the market, before costs | After 1.5x costs |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    names = (
        "signals",
        "trades",
        "win_rate",
        "after_costs_1x",
        "after_costs_1_5x",
        "above_the_market",
        "after_costs_1_5x_less_market",
    )
    for coin, one in found["by_coin"].items():
        cells = " | ".join(str(one.get(name, "-")) for name in names)
        lines.append(f"| {coin} | {cells} |")
    why = found["signals_without_a_trade"]
    said = "; ".join(f"{name}: {count:,}" for name, count in why.items()) or "none"
    lines += ["", f"Signals without a trade: {said}."]
    if "signals_lost_to_missing_history" in found:
        lost = found["signals_lost_to_missing_history"]
        listed = f" ({', '.join(lost['first'])})" if lost["first"] else ""
        lines.append(
            f"Signals lost because a peer's history is missing: {lost['count']:,}{listed}."
        )
    lines += ["", "**Runs of this read**", ""]
    for run in report["runs"]:
        end = "gave this report"
        if "broke_off" in run:
            end = (
                f"broke off {run['broke_off']} ({run['cause']}); no figure was written"
                " or shown"
            )
        lines.append(f"- Began {run['began']}: {end}.")
    lines += [
        "",
        "**How the texts were read**",
        "",
        *(f"- {reading}" for reading in frozen["readings"]),
        "",
        f"- Approval: {frozen['approval']}",
        f"- Freeze record sha256: `{report['freeze_sha256']}`",
        f"- Code commit: `{frozen['code_commit']}`",
        f"- Order minimums read on {report['order_minimums_read_on']}",
        f"- Trials in the ledger before this read: {frozen['ledger_trials_before']}",
        f"- Report json sha256: `{digest}`",
        "",
    ]
    return "\n".join(lines)


# ---- the command ----------------------------------------------------------------------------


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "broad-sealed",
        help=f"{STUDY} (#516): the one sealed read of a frozen candidate on 2025-01-01"
        " to 2026-11-30. Needs the owner's yes to that read; refuses a second one.",
    )
    command.add_argument("--stage", choices=("files", "freeze", "read"), required=True)
    command.add_argument("--candidate", choices=tuple(CANDIDATES))
    command.add_argument("--approval", help="Address of the owner's yes to this read")
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    out = Path("research-output/broad-signal-sealed")
    command.add_argument("--out", type=Path, default=out)
    command.add_argument("--files", type=Path, default=out / f"{window.REPORT}.json")
    command.add_argument("--files-sha256", help="Of the json of --stage files")
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    rules = Path(f"research-output/{STUDY}") / RULES_FILE
    command.add_argument("--rules", type=Path, default=rules)
    command.add_argument("--rules-sha256", help="Of Binance's order minimums as stored")
    command.add_argument("--freeze-sha256", help="Of the freeze record, as posted")


def _files(args: Any, commit: str) -> None:
    low_priority()
    report = window.check(args.data, commit)
    digest, text = write_pair(args.out, window.REPORT, report, window.to_markdown)
    sys.stdout.write(text.encode("ascii", "replace").decode() + "\n")
    if not report["ready"]:
        raise ReadOnlyError("FILES_NOT_READY: see the list above")
    print(f"wrote {window.REPORT}.json, sha256 {digest}")


def _candidate(args: Any, commit: str) -> None:
    if args.candidate is None:
        raise ReadOnlyError("NEEDS_A_CANDIDATE: give --candidate")
    candidate = CANDIDATES[args.candidate]
    approval = require_approval(candidate, args.approval)
    library.require(args.texts)
    library.require(args.texts, library.SEALED_TEXTS)
    if not args.files_sha256 or not args.rules_sha256:
        raise ReadOnlyError("NEEDS_HASHES: give --files-sha256 and --rules-sha256")
    with only_one(register() / "lock"):
        read_before(candidate)
        check = window.read_check(args.files, args.files_sha256)
        minimums, read_on = read_rules(args.rules, args.rules_sha256)
        if not set(window.COINS) <= set(minimums):
            raise ReadOnlyError("WRONG_RULES: a coin is missing")
        facts = frozen_facts(
            candidate, approval, commit, check, args.files_sha256, args.rules_sha256
        )
        if args.stage == "freeze":
            digest = freeze(candidate, facts, args.out)
            print(f"wrote {candidate.key}-freeze.json, sha256 {digest}")
            print("Post this sha256 on #516 before the read. No candle was opened.")
            return
        if not args.freeze_sha256:
            raise ReadOnlyError("NEEDS_THE_FREEZE: give --freeze-sha256")
        low_priority()
        entry = open_read(candidate, facts, args.out, args.freeze_sha256)

        def work() -> dict[str, Any]:
            return {
                "study": STUDY,
                "frozen": facts,
                "freeze_sha256": args.freeze_sha256,
                "order_minimums_read_on": read_on,
                "result": result(window.load(args.data, check), candidate, minimums),
            }

        text = read_once(candidate, entry, work, args.out)
    sys.stdout.write(text.encode("ascii", "replace").decode() + "\n")
    print(f"wrote {candidate.key}-result.json and .md in the output folder")


def run_command(args: Any) -> int:
    def work(commit: str) -> None:
        (_files if args.stage == "files" else _candidate)(args, commit)

    folders = (args.data, args.out, args.files, args.texts, args.rules, register())
    return guarded(work, folders)

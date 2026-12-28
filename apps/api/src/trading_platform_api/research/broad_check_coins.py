"""`all-weather-plan-v2`, step 5, layer 1: the chosen book on the six check coins, once.

The book that step 4 chose (issuecomment-8144827853): U1, B3 and C1 on 4h, each with no
new trades while BTC is falling, at the default hold, as one book in the hand view. Six
check coins, 2020-07 to 2024-12. BTC only tells whether BTC is falling. The hand view,
the signals and the figures are those of ``broad_hand`` and ``broad_hand_study``.

Two stages, and each begins with a self-check on synthetic data, before any data file is
opened:

- ``freeze``: are the files whole, and can every row be loaded? No signal, no trade, no
  figure. Then the record of everything that is fixed. Its sha256 is posted on #516.
- ``read``: once. That it began is kept in the user's own folder before the first data
  file is opened, and from there on every other read is refused, also after a crash.

``broad_t1_check`` makes the other approved read of these coins with the parts of this
module. ``OneRead`` holds what differs; each read has a mark of its own.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import random
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_approved as library
from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research import trial_ledger
from trading_platform_api.research.broad_data import (
    DAY_MS,
    PRICE_DIGITS,
    QUARTER,
    SCREEN,
    SCREEN_START,
    CoinData,
    Limits,
    Market,
    Tape,
    coin_data,
    rows_before_2025,
)
from trading_platform_api.research.broad_extra import RULES_FILE, read_rules
from trading_platform_api.research.broad_files import (
    CHECK_COINS,
    SCREEN_END,
    ms,
    stamp,
    too_few,
)
from trading_platform_api.research.broad_files import REPORT as FILES_REPORT
from trading_platform_api.research.broad_files import STUDY as BROAD
from trading_platform_api.research.broad_hand import (
    BOOK,
    LEFT_OUT,
    SIDE_RISK,
    Found,
    HandTrade,
    Member,
)
from trading_platform_api.research.broad_library import LONG, SHORT, Enter
from trading_platform_api.research.broad_sealed import _bytes, _now
from trading_platform_api.research.broad_table import END_DAY, FIRST_DAY, score, series
from trading_platform_api.research.broad_trades import (
    STRESS,
    Minimums,
    Trade,
    in_owner_hours,
    listen,
)
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.long_run import low_priority, only_one, write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    guarded,
    write_pair,
)

D = Decimal
STUDY, KEY = hs.STUDY, "layer-1"  # the ledger row of this read names both
REPORT = "check-coins-result"
FREEZE = "check-coins-freeze.json"
BTC, FRAME = "BTCUSDT", "4h"
MEMBERS = ("U1 4h", "B3 4h", "C1 4h")  # in the order of the choice
FORM = hs.NOT_FALLING
THE_BOOK = "the chosen book"
CHECK = Limits(CHECK_COINS, SCREEN_START, SCREEN_END)
LEAST_COINS, LEAST_YEARS, LEAST_SCORE = 4, 3, D("1.0")
PASSED, NOT_SHOWN = "PASSED", "NOT_SHOWN"
Rule = Callable[[Member, int, Enter], bool]
CHOICE = (
    "issuecomment-8144827853",
    "f29c4b81ac21f487af3f597eda06805d20cc43eefb87b333ebde207683e9d450",  # pragma: allowlist secret
)
APPROVAL = "issuecomment-8141122448"

READINGS = (
    "The rules of the hand view are the 15 answers of issuecomment-8141490245, unchanged.",
    "Signals of one moment go by the members in the order of the choice (U1, B3, C1),"
    " then by the coins as the study lists them: AVAX, LINK, LTC, DOT, TRX, BCH. The"
    " limits bind, so this order matters.",
    "Judged on the hand view at 1.5x costs. A coin's result is the sum of its trades. A"
    " year's result is what was booked on its days. Zero is not above zero. 2020 is"
    " shown and not judged by itself; it counts in the total and in the score.",
    "The score is that of the old-years table: every day from 2020-07-01 to 2024-12-31,"
    " days without a result included, also before AVAX and DOT were listed.",
    "BTC is falling when its last complete day closed over 10% below the close 28 days"
    " before. BTC gives no signal, no trade and no figure.",
    "Rows of June 2020 warm up the formulas. DOT begins on 2020-08-22 and AVAX on"
    " 2020-09-23; each counts once its formulas are warm.",
    "'Alone' is a member with a book and limits of its own. Its part in the common book"
    " stands beside it.",
    "The all-hours view has the old sizing: equal shares of the members, one seventh a"
    " coin, also on six coins. It is not judged.",
    "A read that broke off is used up: it cannot be repeated, and there is no verdict.",
)
KNOWN = (
    "U1, B3 and C1 on 4h have never been run on these six coins, in any year.",
    "The coins are not unseen. IF1 (trials 19 to 24) read all six on 15m and 1h, 2021-01"
    " to 2026-12, under six rules, and all failed. One was the break of the last 48"
    " candles; C1 is that break on 4h with trend and volume added. On 1h it lost 0.11% a"
    " trade over all 13 coins.",
    "F-XS (trials 25 to 27) read their daily candles, 2021 to 2024, under three rules"
    " that rank the coins by trend. All failed.",
    "The spot tournament (trials 4 to 12) read their daily spot candles, 2021-09-30 to"
    " 2025-05-11, under nine rules, a 20-day break among them. None passed.",
    "CP-F (trial 51) read LINK, LTC, DOT, TRX and BCH, 2021 to 2023, under a funding"
    " and positioning rule, by coin: DOT was above zero, the other four below.",
    "The practice-signal studies (trials 54 to 56 and 68) read AVAX and LINK, 2022 to"
    " 2024, under the sweep signals, by coin. Both lost after costs.",
    "The two sealed reads used December 2024 of all six coins to warm up only. On 2025"
    " and 2026 both rules, which also follow strong moves on 4h, lost on these coins.",
    "Also seen: traded value 2022 to 2024 (to pick the seventh design coin), and dates,"
    " gaps and hashes of the files.",
    "The six coins move with the seven on the same days, and most of these years rose."
    " This read asks whether the result belongs only to the coins it was found on. It"
    " does not test a new market.",
)


# ---- the market: six coins, and BTC's days ------------------------------------------------


@dataclass(frozen=True)
class CheckMarket(Market):
    """The six check coins. Of BTC only the daily candles can be asked for, and BTC is
    no coin of this market, so nothing can trade it."""

    btc_days: Tape | None = None

    def tape(self, coin: str, timeframe: str) -> Tape:
        if (coin, timeframe) == (BTC, "1d") and self.btc_days is not None:
            return self.btc_days
        return super().tape(coin, timeframe)


def check_market(
    coins: Mapping[str, CoinData], btc: CoinData, synthetic: bool, files: dict[str, str]
) -> CheckMarket:
    if tuple(coins) != CHECK_COINS:
        raise ReadOnlyError(
            "NOT_THE_CHECK: all six check coins, and no other, are read"
        )
    return CheckMarket(coins, synthetic, files, limits=CHECK, btc_days=btc.tapes["1d"])


def read_check(files: Path, files_sha256: str) -> dict[str, Any]:
    """The file check whose hash was given: the names and hashes of the seven coins."""
    raw = files.read_bytes()
    if hashlib.sha256(raw).hexdigest() != files_sha256:
        raise ReadOnlyError("WRONG_FILE_CHECK: not the report whose sha256 was given")
    report = json.loads(raw)
    if report.get("study") != BROAD:
        raise ReadOnlyError("WRONG_FILE_CHECK: not the file check of the study")
    found: dict[str, Any] = {}
    for coin in (*CHECK_COINS, BTC):
        held = report["coins"][coin]["files"]
        if set(held) != {"candles_15m", "candles_1h", "funding"}:
            raise ReadOnlyError(f"WRONG_FILE_CHECK: {coin} lacks a file")
        for facts in held.values():
            name = facts["name"]
            if not name.startswith(f"{coin}_") or Path(name).name != name:
                raise ReadOnlyError("WRONG_FILE_CHECK: a file name of another coin")
            if facts["faults"]:
                raise ReadOnlyError(f"FILES_NOT_READY: {name}")
        found[coin] = held
    return found


def file_hashes(check: Mapping[str, Any]) -> dict[str, str]:
    return {
        facts["name"]: facts["sha256_rows_before_2025"]
        for held in check.values()
        for facts in held.values()
    }


def load(data: Path, check: Mapping[str, Any]) -> CheckMarket:
    """Exactly the bytes before 2025 that the file check hashed."""
    made = {}
    for coin, held in check.items():
        rows = {
            kind: rows_before_2025(data / "um-futures" / facts["name"], facts)
            for kind, facts in held.items()
        }
        one = made[coin] = coin_data(
            coin,
            rows["candles_15m"],
            rows["candles_1h"],
            ((int(at), D(rate)) for at, rate in rows["funding"]),
            limits=SCREEN if coin == BTC else CHECK,
        )
        for tape in (one.tapes["15m"], one.tapes["1h"]):
            count = sum(price > 0 for price in tape.open)
            if few := too_few(tape.first, count, tape.step):
                raise ReadOnlyError(f"{coin} {tape.timeframe}: {few}")
        first = one.funding[0][0] if one.funding else 0
        if few := too_few(first, len(one.funding), 8 * HOUR_MS):
            raise ReadOnlyError(f"{coin} funding: {few}")
    btc = made.pop(BTC)
    return check_market(made, btc, False, file_hashes(check))


# ---- the read -----------------------------------------------------------------------------


class CheckStudy(hs.Study):
    """The old-years table's own rows and lists, and three things more: each row by side
    and by member, and the signals that were left out while BTC was falling."""

    found: Found
    seen: list[_Named]

    def _hand_row(self, name: str, kind: str, form: str, found: Found) -> hs.Row:
        self.found = found
        return super()._hand_row(name, kind, form, found)

    def hand(
        self,
        name: str,
        kind: str,
        form: str,
        members: Sequence[Member],
        rule: Rule | None = None,
    ) -> hs.Row:
        row = super().hand(name, kind, form, members, rule)
        row.by += _more(self.found.trades, members, HandTrade.net, D(1))
        left = [one for one in self.found.outcomes if one.what == LEFT_OUT]
        row.figures["signals_left_out_while_btc_falls"] = len(left)
        same = {"row": name, "form": form, "view": hs.HAND}
        for one in left:
            self._signal_line(same, one.member, members, one.now, one.enter, one.what)
        return row

    def old(
        self,
        name: str,
        kind: str,
        form: str,
        members: Sequence[Member],
        rule: Rule | None = None,
        *,
        keep: bool = True,
    ) -> hs.Row:
        self.seen = []
        row = super().old(name, kind, form, members, rule, keep=True)
        per = BOOK / (self.tools.slots * len(members))
        row.by += _more(self.seen, members, lambda one: one.trade.net_stress, per)
        return row

    def _old_line(
        self, same: Mapping[str, Any], member: Member, t: Trade, places: int
    ) -> None:
        self.seen.append(_Named(member.name, t.side, t))
        super()._old_line(same, member, t, places)


@dataclass(frozen=True)
class _Named:
    member: str
    side: int
    trade: Trade


def _more(
    trades: Sequence[Any],
    members: Sequence[Member],
    net: Callable[[Any], Decimal],
    per: Decimal,
) -> list[dict[str, Any]]:
    parts = {
        "buys": [t for t in trades if t.side == LONG],
        "sells": [t for t in trades if t.side == SHORT],
    } | {
        f"member {one.name}": [t for t in trades if t.member == one.name]
        for one in members
    }
    return [
        {
            "by": by,
            "trades": len(part),
            "after_costs_1_5x": hs._show(per * sum(map(net, part), D(0)), 3),
        }
        for by, part in parts.items()
    ]


def verdict(
    total: Decimal,
    coins: Mapping[str, Decimal],
    years: Mapping[int, Decimal],
    found_score: Decimal | None,
) -> tuple[str, list[dict[str, Any]]]:
    """All four conditions, on exact values. What is shown is rounded."""
    many = sum(coins[coin] > 0 for coin in CHECK_COINS)
    good = sum(years[y] > 0 for y in hs.YEARS)
    conditions = [
        ("above zero in total", str(hs._show(total, 3)), total > 0),
        (
            f"above zero in at least {LEAST_COINS} of {len(CHECK_COINS)} coins",
            str(many),
            many >= LEAST_COINS,
        ),
        (
            f"above zero in at least {LEAST_YEARS} of the {len(hs.YEARS)} years"
            f" {hs.YEARS[0]} to {hs.YEARS[-1]}",
            str(good),
            good >= LEAST_YEARS,
        ),
        (
            f"score at least {LEAST_SCORE}",
            str(hs._show(found_score, 4)),
            found_score is not None and found_score >= LEAST_SCORE,
        ),
    ]
    listed = [{"what": w, "found": f, "met": met} for w, f, met in conditions]
    return PASSED if all(met for _, _, met in conditions) else NOT_SHOWN, listed


def the_members(market: Market) -> list[Member]:
    units = {one.name: one for one in hs.pool()}
    chosen = [units[name] for name in MEMBERS]
    if any(one.not_choosable or one.timeframe != FRAME for one in chosen):
        raise ReadOnlyError("NOT_THE_BOOK: a member could not have been chosen")
    heard = listen(market, [one.signal for one in chosen], FRAME)
    return [one.member(heard[one.signal.code]) for one in chosen]


def run(
    market: Market,
    minimums: Mapping[str, Minimums],
    say: Callable[[str], None] = lambda text: None,
) -> tuple[CheckStudy, dict[str, Any]]:
    if not isinstance(market, CheckMarket) or market.limits != CHECK:
        raise ReadOnlyError("NOT_THE_CHECK: this read is on the six check coins")
    if not set(CHECK_COINS) <= set(minimums):
        raise ReadOnlyError("WRONG_RULES: a coin is missing")
    study = CheckStudy(market, minimums, say)
    members = the_members(market)
    book = study.hand(THE_BOOK, "chosen", FORM, members)
    found = study.found
    coins = dict.fromkeys(CHECK_COINS, D(0))
    for t in found.trades:
        coins[t.coin] += t.net()
    days = series(found.days(STRESS), FIRST_DAY, END_DAY)
    said, conditions = verdict(book.total, coins, book.years, score(days))
    study.old(THE_BOOK, "chosen", FORM, members)
    for member in members:
        study.both(f"{member.name} alone", "member", FORM, [member])
    return study, {"verdict": said, "conditions": conditions}


# ---- once -----------------------------------------------------------------------------------


def register() -> Path:
    """One for the user, not for a folder: another checkout or output folder does not
    open a second read."""
    return Path.home() / ".all-weather-plan-v2-reads"


def _entry(key: str = KEY) -> Path:
    return register() / f"{key}.json"


def refuse_a_second(study: str = STUDY, key: str = KEY) -> None:
    """Whatever the register's file says, and even if it cannot be understood."""
    try:
        rows, _ = trial_ledger.load()
    except trial_ledger.LedgerError as exc:
        raise ReadOnlyError(f"LEDGER: {exc}") from exc
    if any(row.study_id == study and row.candidate == key for row in rows):
        raise ReadOnlyError(f"READ_BEFORE: {key} is in the trial ledger")
    if _entry(key).exists():
        raise ReadOnlyError(
            "READ_BEFORE: this read has begun once. It is not repeated, also if it"
            " broke off"
        )


def read_once(
    freeze_sha256: str, work: Callable[[], str], study: str = STUDY, key: str = KEY
) -> str:
    """``work`` opens the data, writes the report and returns its sha256. The register
    has its entry before that, and keeps it however ``work`` ends."""
    refuse_a_second(study, key)
    entry = {
        "study": study,
        "candidate": key,
        "state": "opened",
        "freeze_sha256": freeze_sha256,
        "began": _now(),
    }
    write_whole(_entry(key), _bytes(entry))
    try:
        digest = work()
    except BaseException as exc:
        # Neither a figure nor a path stands in what is kept.
        entry |= {"state": "broke off", "ended": _now(), "cause": type(exc).__name__}
        write_whole(_entry(key), _bytes(entry))
        raise
    entry |= {"state": "read", "ended": _now(), "result_sha256": digest}
    write_whole(_entry(key), _bytes(entry))
    return digest


def facts_of(
    commit: str, check: Mapping[str, Any], files_sha256: str, rules_sha256: str
) -> dict[str, Any]:
    rows, ledger_sha256 = trial_ledger.load()
    texts = library.TEXTS | library.SEALED_TEXTS | library.HAND_TEXTS
    return {
        "study": STUDY,
        "candidate": KEY,
        "chosen_in": CHOICE[0],
        "chosen_in_report_sha256": CHOICE[1],
        "approval": APPROVAL,
        "members": list(MEMBERS),
        "form": FORM,
        "holds_in_hours": {
            one.name: one.signal.default_hold(FRAME)
            for one in hs.pool()
            if one.name in MEMBERS
        },
        "view": hs.HAND,
        "coins": list(CHECK_COINS),
        "btc": "only to tell whether BTC is falling",
        "window": [stamp(SCREEN_START), stamp(SCREEN_END)],
        "judged_at_costs": "1.5x",
        "passes_if": {
            "total": "above zero",
            "coins_above_zero": LEAST_COINS,
            "years_above_zero": LEAST_YEARS,
            "years": list(hs.YEARS),
            "score": str(LEAST_SCORE),
        },
        "readings": list(READINGS),
        "known_before": list(KNOWN),
        "code_commit": commit,
        "file_check_sha256": files_sha256,
        "files_sha256": file_hashes(check),
        "order_minimums_sha256": rules_sha256,
        "texts_sha256": {f"{n} ({at})": sha for n, (at, sha) in texts.items()},
        "ledger_sha256": ledger_sha256,
        "ledger_trials_before": trial_ledger.trial_count(rows),
    }


def as_frozen(path: Path, sha256: str, facts: Mapping[str, Any]) -> None:
    if not path.is_file():
        raise ReadOnlyError("NO_FREEZE: the freeze record comes before the read")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ReadOnlyError("WRONG_FREEZE: not the record whose sha256 was given")
    record, now = json.loads(raw), json.loads(_bytes(facts))
    record.pop("written_at", None)
    if record != now:
        differs = sorted(
            key for key in {*record, *now} if record.get(key) != now.get(key)
        )
        raise ReadOnlyError(f"NOT_AS_FROZEN: {', '.join(differs)}")


# ---- the files -----------------------------------------------------------------------------


def tables(study: hs.Study) -> dict[str, bytes]:
    made = hs.tables(study, {"choice": (), "four_way": ()})
    return {
        name.replace("hand-", "check-coins-"): data
        for name, data in made.items()
        if name not in ("hand-choice.csv", "hand-four-way.csv")
    }


def write(
    out: Path,
    study: hs.Study,
    beside: Mapping[str, Any],
    frozen: Mapping[str, Any],
    freeze_sha256: str,
    minimums_read_on: str,
    *,
    name: tuple[str, str, str] = (STUDY, KEY, REPORT),
    text: Callable[[Mapping[str, Any], str], str] | None = None,
) -> tuple[str, str]:
    """The report's sha256 and text. ``name``: the study, the candidate, the file."""
    made = tables(study)
    for file, data in made.items():
        write_whole(out / file, data)
    report = {
        "study": name[0],
        "candidate": name[1],
        "label": "SYNTHETIC DATA: no result about any market"
        if study.market.synthetic
        else "One read of coins not used to choose, on old years. No claim of an edge",
        **beside,
        "rows": [
            {
                "row": r.name,
                "kind": r.kind,
                "form": r.form,
                "view": r.view,
                "years": {str(y): hs._show(value, 3) for y, value in r.years.items()},
                "types": {one: hs._show(value, 3) for one, value in r.types.items()},
                "days_with_a_signal_by_type": r.type_days,
                "figures": r.figures,
                "by": r.by,
            }
            for r in study.rows
        ],
        "lines": {
            "trades": study.trades.count,
            "signals": study.signals.count,
            "days": study.days.count,
        },
        "frozen": frozen,
        "freeze_sha256": freeze_sha256,
        "minimums_read_on": minimums_read_on,
        "tables": {
            file: hashlib.sha256(data).hexdigest() for file, data in made.items()
        },
    }
    whole = json.loads(json.dumps(report))
    return write_pair(out, name[2], whole, text or to_markdown)


def _by_lines(row: Mapping[str, Any]) -> Iterator[str]:
    yield f"**{row['row']}, {row['view']}, by part**"
    yield ""
    yield "| Part | Trades | After 1.5x costs |"
    yield "|---|---:|---:|"
    for one in row["by"]:
        yield (
            f"| {one['by']} | {hs._cell(one.get('trades'))} | {one['after_costs_1_5x']} |"
        )
    yield ""


def _verdict_lines(report: Mapping[str, Any]) -> list[str]:
    return [
        f"_{report['label']}_",
        "",
        f"**Verdict: {report['verdict']}**",
        "",
        "| Condition | Found | |",
        "|---|---:|---|",
        *(
            f"| {one['what']} | {one['found']} | {'met' if one['met'] else 'NOT met'} |"
            for one in report["conditions"]
        ),
        "",
    ]


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    rows = report["rows"]
    book = rows[0]["figures"]
    skipped = "; ".join(f"{why}: {n:,}" for why, n in book["skipped"].items())
    lines = [
        f"# `{STUDY}`, step 5, layer 1: the chosen book on the six check coins",
        "",
        *_verdict_lines(report),
        f"The book: {', '.join(MEMBERS)}, each with {FORM}. USDT on a starting book of"
        " 1,000, after 1.5x costs. AVAX, LINK, LTC, DOT, TRX and BCH, 2020-07 to"
        " 2024-12. Read once; one counted trial.",
        "",
        "Only the first row is judged. The rest is for information.",
        "",
        *hs._row_lines(rows),
        "",
        *_by_lines(rows[0]),
        *_by_lines(rows[1]),
        f"The book's signals: {book['signals']:,}, and"
        f" {book['signals_left_out_while_btc_falls']:,} more left out while BTC was"
        f" falling. Without a trade: {skipped or 'none'}.",
        "",
        f"Before costs {book['before_costs']}, after 1x costs {book['after_costs_1x']},"
        f" share won {book['win_rate_1x']} (1x), above the market before costs"
        f" {book['above_the_market']}, largest risk on a side"
        f" {book['largest_risk_on_a_side']}.",
        "",
        "In the tables of parts a year's result is by the day booked in the hand view and"
        " by the entry in the all-hours view. Each member's parts stand in"
        " `check-coins-table-by.csv`.",
        "",
        *_last_lines(report, digest),
    ]
    return "\n".join(lines)


def _last_lines(report: Mapping[str, Any], digest: str) -> list[str]:
    frozen = report["frozen"]
    return [
        "**What was known about these coins in these years**",
        "",
        *(f"- {one}" for one in frozen["known_before"]),
        "",
        "**How the text was read**",
        "",
        *(f"- {one}" for one in frozen["readings"]),
        "",
        "**Hashes (sha256):**",
        "",
        *(f"- `{name}`: `{sha}`" for name, sha in report["tables"].items()),
        f"- Freeze record: `{report['freeze_sha256']}`",
        f"- File check: `{frozen['file_check_sha256']}`",
        f"- Order minimums: `{frozen['order_minimums_sha256']}`, read on"
        f" {report['minimums_read_on']}",
        f"- Report json: `{digest}`",
        f"- Code commit: `{frozen['code_commit']}`",
        f"- Counted trials before this read: {frozen['ledger_trials_before']}",
        "",
    ]


# ---- the self-check, on synthetic data ---------------------------------------------------------


Rows = tuple[list[list[str]], list[list[str]], list[tuple[int, Decimal]]]


def synthetic_rows(days: int = 240, start: str = "2022-09-01") -> dict[str, Rows]:
    """SYNTHETIC: random prices of seven coins that partly move together, with a busy
    push now and then. 15m candles, 1h candles and funding, as they stand in files."""
    shared, count, moves = random.Random(516), days * 96, []
    for i in range(count):
        if i % 16 == 0:
            push = shared.choice((-90, 90)) if shared.random() < 0.03 else 0
        busy = shared.lognormvariate(0, 0.9) * (6 if push else 1)
        moves.append((push + shared.gauss(0, 100), busy))
    first, made = ms(start), {}
    for k, coin in enumerate((*CHECK_COINS, BTC)):
        rng, price = random.Random(k), 40_000 + 3_000 * k
        quarters: list[list[int]] = []
        for i, (move, busy) in enumerate(moves):
            opened, price = price, max(9_000, price + int(move + rng.gauss(0, 70)))
            high, low = max(opened, price) + 25, min(opened, price) - 25
            volume = 1 + int(100 * busy * rng.lognormvariate(0, 0.3))
            quarters.append([first + i * QUARTER, opened, high, low, price, volume])
        hours = []
        for i in range(0, count, 4):
            four = quarters[i : i + 4]
            ends = (max(r[2] for r in four), min(r[3] for r in four), four[-1][4])
            hours.append([*four[0][:2], *ends, sum(r[5] for r in four)])
        settled = range(first, first + days * DAY_MS, 8 * HOUR_MS)
        made[coin] = (
            [[str(cell) for cell in row] for row in quarters],
            [[str(cell) for cell in row] for row in hours],
            [(at, D("0.0001")) for at in settled],
        )
    return made


def synthetic_market() -> CheckMarket:
    made = {
        coin: coin_data(coin, *rows, limits=SCREEN if coin == BTC else CHECK)
        for coin, rows in synthetic_rows().items()
    }
    btc = made.pop(BTC)
    return check_market(made, btc, True, {})


SYNTHETIC_MINIMUMS = {
    coin: Minimums(D(5), D("0.0001"), D("0.0001")) for coin in CHECK_COINS
}


def _lines_of(data: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(gzip.decompress(data).decode())))


def _need(held: bool, what: str) -> None:
    if not held:
        raise ReadOnlyError(f"SELF_CHECK_FAILED: {what}")


def _at(text: str) -> int:
    return ms(text.replace(" ", "T"))


def recount(
    market: Market,
    made: Mapping[str, bytes],
    row: str = THE_BOOK,
    *,
    leaves_out: bool = True,
) -> dict[str, Any]:
    """The book once more from the written lists and the candles, with its own
    arithmetic. Refuses at the first trade that breaks a rule. ``leaves_out``: no new
    trades while BTC is falling."""
    lists = {
        name: [
            one
            for one in _lines_of(made[f"check-coins-{name}.csv.gz"])
            if (one["row"], one["view"]) == (row, hs.HAND)
        ]
        for name in ("trades", "signals", "days")
    }
    days = market.tape(BTC, "1d")

    def falling(now: int) -> bool:
        day = days.index(now) - 1
        return (
            leaves_out
            and day >= 28
            and D(days.close[day]) / days.close[day - 28] < D("0.9")
        )

    coins: dict[str, Decimal] = defaultdict(Decimal)
    nets: list[Decimal] = []
    still: list[dict[str, Any]] = []
    for one in lists["trades"]:
        now, entry, out = (
            _at(one[name]) for name in ("signal_time", "entry_time", "exit_time")
        )
        coin, side = one["coin"], int(one["side"])
        quantity, paid, got = (
            D(one[name]) for name in ("quantity", "price_in", "price_out")
        )
        _need(coin in CHECK_COINS, "a trade on another coin")
        _need(entry == now + QUARTER, "the entry is not 15 minutes after the signal")
        _need(
            in_owner_hours(now) and in_owner_hours(entry), "a trade outside his hours"
        )
        _need(not falling(now), "a new trade while BTC was falling")
        tape = market.tape(coin, "15m")
        opened = D(tape.open[tape.index(entry)]).scaleb(-PRICE_DIGITS)
        _need(paid == opened, "the entry is not at the open")
        gross = side * quantity * (got - paid)
        costs = D("1.5") * D("0.0010") * quantity * (paid + got)
        net = gross - costs + D(one["funding"])
        _need(abs(net - D(one["after_costs_1_5x"])) < D("1e-5"), "a trade's result")
        still = [t for t in still if t["free"] > entry]
        _need(
            all((t["member"], t["coin"]) != (one["member"], coin) for t in still),
            "two trades of one member on one coin",
        )
        # A stop ends its trade at the end of its candle.
        free = out + (QUARTER if one["exit"] == "stop" else 0)
        risk, size = D(one["risk"]), quantity * paid
        still.append(
            {"member": one["member"], "coin": coin, "side": side, "free": free}
            | {"risk": risk, "size": size}
        )
        a_side = sum(t["risk"] for t in still if t["side"] == side)
        _need(a_side <= SIDE_RISK + D("1e-4"), "over 2% at risk on a side")
        _need(sum(t["size"] for t in still) <= BOOK, "over 100% of the book")
        coins[coin] += net
        nets.append(net)
    for one in lists["signals"]:
        left = one["what"] == LEFT_OUT
        _need(
            falling(_at(one["signal_time"])) is left,
            "a signal wrongly left out or kept",
        )
    booked = [one for one in lists["days"] if one["costs"] == "1.5x"]
    years = {
        y: sum((D(o["usdt"]) for o in booked if o["day"][:4] == str(y)), D(0))
        for y in range(2020, 2025)
    }
    return {
        "total": sum(coins.values(), D(0)),
        "coins": coins,
        "years": years,
        "nets": nets,
        "trades": len(lists["trades"]),
        "left_out": sum(one["what"] == LEFT_OUT for one in lists["signals"]),
    }


def self_check() -> str:
    """Before any data file: the whole way from candles to the report on synthetic data,
    recounted from its lists, and the refusals. Raises if anything is not as it should."""
    market = synthetic_market()
    study, beside = run(market, SYNTHETIC_MINIMUMS)
    again, row = recount(market, tables(study)), study.rows[0]
    small = D("0.001")
    by = {one["by"]: D(one["after_costs_1_5x"]) for one in row.by}
    _need(again["trades"] == row.figures["trades"] >= 20, "too few trades to check")
    _need(all(by[f"member {name}"] for name in MEMBERS), "a member without a trade")
    left = row.figures["signals_left_out_while_btc_falls"]
    _need(again["left_out"] == left > 0, "the falling days")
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
    met = [one["met"] for one in beside["conditions"]][:3]
    _need(
        met
        == [
            again["total"] > 0,
            sum(value > 0 for value in again["coins"].values()) >= LEAST_COINS,
            sum(again["years"][y] > 0 for y in hs.YEARS) >= LEAST_YEARS,
        ],
        "the conditions",
    )

    def said(coins: int, years: int, total: str = "1", of: str = "1.0") -> str:
        return verdict(
            D(total),
            {c: D(k < coins) for k, c in enumerate(CHECK_COINS)},
            {y: D(k < years) for k, y in enumerate(hs.YEARS)},
            D(of),
        )[0]

    _need(said(4, 3) == PASSED, "the verdict at its edge")
    _need(
        {said(3, 4), said(6, 2), said(6, 4, "0"), said(6, 4, "1", "0.9999")}
        == {NOT_SHOWN},
        "the verdict under its edge",
    )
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
        f"self-check on synthetic data passed: {again['trades']} trades recounted,"
        f" {again['left_out']} signals left out while BTC was falling"
    )


# ---- the command -----------------------------------------------------------------------------


@dataclass(frozen=True)
class OneRead:
    """What one read of these coins has of its own. The way to it is the same."""

    study: str
    key: str  # its mark, and its candidate in the ledger
    report: str
    freeze: str
    lock: str
    texts: Callable[[Path], None]
    self_check: Callable[[], str]
    facts: Callable[[str, Mapping[str, Any], str, str], dict[str, Any]]
    run: Callable[[Market, Mapping[str, Minimums]], tuple[CheckStudy, dict[str, Any]]]
    write: Callable[..., tuple[str, str]]


LAYER_1 = OneRead(
    study=STUDY,
    key=KEY,
    report=REPORT,
    freeze=FREEZE,
    lock="lock",
    texts=hs.require,
    self_check=lambda: self_check(),
    facts=facts_of,
    run=run,
    write=write,
)


def add_command(commands: Any) -> None:
    command = commands.add_parser(
        "check-coins-read",
        help=f"{STUDY} (#516), step 5, layer 1: the one read of the chosen book on the"
        " six check coins before 2025. Refuses a second one, also after a crash.",
    )
    add_options(command, Path(f"research-output/{STUDY}-layer-1"))


def add_options(command: Any, out: Path) -> None:
    command.add_argument(
        "--stage", choices=("self-check", "freeze", "read"), required=True
    )
    broad = Path(f"research-output/{BROAD}")
    command.add_argument("--data", type=Path, default=Path("research-data/futures"))
    command.add_argument("--files", type=Path, default=broad / f"{FILES_REPORT}.json")
    command.add_argument("--files-sha256", help="Of the file check's json, as posted")
    command.add_argument("--texts", type=Path, default=library.TEXTS_FOLDER)
    command.add_argument("--out", type=Path, default=out)
    command.add_argument("--rules", type=Path, default=broad / RULES_FILE)
    command.add_argument("--rules-sha256", help="Of Binance's order minimums as stored")
    command.add_argument("--freeze-sha256", help="Of the freeze record, as posted")


def run_command(args: Any, one: OneRead = LAYER_1) -> int:
    def work(commit: str) -> None:
        one.texts(args.texts)
        if args.stage != "self-check":
            if not args.files_sha256 or not args.rules_sha256:
                raise ReadOnlyError(
                    "NEEDS_HASHES: give --files-sha256 and --rules-sha256"
                )
            if args.stage == "read" and not args.freeze_sha256:
                raise ReadOnlyError("NEEDS_THE_FREEZE: give --freeze-sha256")
            refuse_a_second(one.study, one.key)
        low_priority()
        started = time.monotonic()
        print(one.self_check(), flush=True)
        if args.stage == "self-check":
            return
        with only_one(register() / one.lock):
            refuse_a_second(one.study, one.key)
            check = read_check(args.files, args.files_sha256)
            minimums, read_on = read_rules(args.rules, args.rules_sha256)
            if not set(CHECK_COINS) <= set(minimums):
                raise ReadOnlyError("WRONG_RULES: a coin is missing")
            facts = one.facts(commit, check, args.files_sha256, args.rules_sha256)
            if args.stage == "freeze":
                load(args.data, check)
                print("the files are whole and every row can be loaded", flush=True)
                data = _bytes(facts | {"written_at": _now()})
                write_whole(args.out / one.freeze, data)
                print(f"wrote {one.freeze}, sha256 {hashlib.sha256(data).hexdigest()}")
                print(
                    "Post this sha256 on #516 before the read. No signal, trade or"
                    " figure was worked out."
                )
                return
            as_frozen(args.out / one.freeze, args.freeze_sha256, facts)

            def read() -> str:
                study, beside = one.run(load(args.data, check), minimums)
                digest, _ = one.write(
                    args.out, study, beside, facts, args.freeze_sha256, read_on
                )
                print(f"Verdict: {beside['verdict']}")
                return digest

            digest = read_once(args.freeze_sha256, read, one.study, one.key)
        sys.stdout.write(
            f"Read once, in {time.monotonic() - started:.0f} s. Wrote {one.report}.md,"
            f" {one.report}.json (sha256 {digest}) and five tables in the output folder.\n"
        )

    folders = (args.data, args.files, args.texts, args.out, args.rules, register())
    return guarded(work, folders)

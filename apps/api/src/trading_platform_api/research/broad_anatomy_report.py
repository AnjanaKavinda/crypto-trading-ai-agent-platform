"""`trade-anatomy-v1`, section 5: the fixed tables, the lists of paths and the report.
What is not judged says so. Shares are decided on exact money, and only shown rounded."""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from trading_platform_api.research import broad_hand_study as hs
from trading_platform_api.research.broad_anatomy import (
    ADVANCES,
    AFTER_HOURS,
    CLOCKS,
    CLOSED,
    HIS_HOURS,
    KIND_NAMES,
    KINDS,
    MISSING,
    NO,
    NOTHING_HOLDS,
    OPEN,
    OUTSIDE,
    STOP,
    UNKNOWN,
    YES,
    Condition,
    Extreme,
    Measured,
    conditions,
    directions,
    figures,
    hour_parts,
    in_r,
    largest_winners,
    lost,
    won,
)
from trading_platform_api.research.broad_anatomy_lists import (
    DECIDING,
    VIEW_NAMES,
    VIEWS,
    View,
)
from trading_platform_api.research.broad_files import stamp
from trading_platform_api.research.long_run import write_whole
from trading_platform_api.research.read_only_report import (
    ReadOnlyError,
    write_pair,
)

D = Decimal
ZERO = D(0)
STUDY, REPORT = "trade-anatomy-v1", "trade-anatomy-result"

READINGS = (
    "All twelve readings below were settled with the statistics lead on 30 December 2026,"
    " before the program was built. Those marked (*) add something that the text does not"
    " say in so many words.",
    "(*) P0 also takes a trade with a missing funding payment: a regular payment time of"
    " the coin after the entry and up to the exit without a row in the file. No value from"
    " that moment on is known. The report counts P0 for a missing candle and for a missing"
    " payment apart. The regular times are those of the interval that the coin's file"
    " states; where its rows stand closer together on both sides of a pause, the times"
    " inside the pause that keep their distance count too. A payment missing at the edge"
    " of such a stretch cannot be seen.",
    "P0, candles: those that open from the entry up to, not including, the saved exit"
    " time. The last one closes at the exit and gives no mark, but its absence still makes"
    " P0. P0 is the same under both clocks. In the four lines each measure goes by its own"
    " rows: a trade that the table shows as P0 counts there for certain if its known marks"
    " already decide it.",
    "A price that stood at a payment's moment is the open of that candle, or the last known"
    " close if the candle is missing, as in the older programs.",
    "'Reach zero' means above zero; 'reach +1R' means at least +1R.",
    "A money base of zero leaves its condition unresolved. If the line's other condition"
    " has failed for certain, the line has failed.",
    "Value after 4, 24 and 48 hours: already closed comes first, then outside his hours,"
    " then row missing.",
    "Dip: 'yes' if the known marks show it; 'no' only if every mark of the clock is known."
    " 'Rose above that peak' is strictly above, at a later mark or at the End. With a gap"
    " before the dip it is unknown, because the old peak may have been higher.",
    "Best and worst price: up to the stop the path is known, so a stopped trade's worst"
    " price is its exit price. Its best price is a range, because the stop candle's best"
    " may have come after the stop, unless it ended at that candle's open. These two and"
    " 'near the stop' have no clock. With a missing candle they are unknown; 'near the"
    " stop' is still 'yes' if the known candles show it. It is counted for winners.",
    "(*) 1R as a price distance is the saved risk divided by the quantity, because no list"
    " holds the stop price. The saved risk has six decimals, so the distance is known to"
    " within 0.0000005 USDT divided by the quantity: at the smallest risk of the lists,"
    " under one part in a million. A touch inside that width is 'unknown'.",
    "Saved results have nine decimals and the reports three. Their sum is compared after"
    " rounding; if the lines' own rounding could turn the last digit, both neighbours"
    " count as equal.",
    "(*) Before any path is measured, every trade's result is calculated again from its"
    " prices, quantity, costs and the funding file, and its entry and exit price are looked"
    " up in the candles. The hand lists' daily bookings are calculated again as well. One"
    " difference makes that account and view 'not available'.",
    "The all-hours lists have a share of the book per trade and no quantity: 1,000 ÷ 7 for"
    " T1 and 1,000 ÷ 21 for the book. The quantity is that share divided by the entry"
    " price, not rounded to an order step.",
    "The hours table is for the all-hours lists only. 'In R' is the End divided by the"
    " trade's own risk: number, sum and average.",
    "Fewer than ten winners: all of them are taken. A trade's row number is its place in"
    " the list of its own account and view.",
)


# ---- the tables of section 5 --------------------------------------------------------------------------


Groups = dict[str, list[Measured]]


def _split(trades: Sequence[Measured], by: Callable[[Measured], str]) -> Groups:
    found: Groups = {}
    for t in trades:
        found.setdefault(by(t), []).append(t)
    return found


def _in_order(groups: Groups, order: Sequence[str]) -> Groups:
    return {name: groups.get(name, []) for name in order}


def only_outside(t: Measured, level: Decimal, *, above: bool) -> str:
    """Whether the trade stood at ``level`` only at marks outside his hours."""
    his, every = (t.clocks[c].reached(level, above=above) for c in CLOCKS)
    if his == YES or every == NO:
        return NO
    return YES if (his, every) == (NO, YES) else UNKNOWN


SAID = (YES, UNKNOWN, NO)


def clock_tables(trades: Sequence[Measured], clock: str) -> dict[str, Groups]:
    """Table -> part -> trades. Every table holds each trade of its base once."""

    def kinds(part: Sequence[Measured]) -> Groups:
        return _in_order(_split(part, lambda t: t.clocks[clock].kind), KINDS)

    found = {"path kind": kinds(trades)}
    for name, by in (
        ("side", lambda t: "buy" if t.case.side > 0 else "sell"),
        ("way of ending", lambda t: t.case.why),
        ("member", lambda t: t.case.member),
    ):
        parts = _split(trades, by)
        if name == "member" and len(parts) < 2:
            continue
        for part, of_it in sorted(parts.items()):
            found[f"path kind, {name}: {part}"] = kinds(of_it)
    found["Best above zero at all"] = _in_order(
        _split(trades, lambda t: t.clocks[clock].reached(ZERO, above=True)), SAID
    )
    found["dip"] = _in_order(_split(trades, lambda t: t.clocks[clock].dip.state), SAID)
    dipped = found["dip"][YES]
    found["after a dip: rose above the old peak"] = _in_order(
        _split(dipped, lambda t: t.clocks[clock].dip.passed or UNKNOWN), SAID
    )
    found["24-hour snapshot"] = _in_order(
        _split(trades, lambda t: t.clocks[clock].snapshot), SAID
    )
    for hours in AFTER_HOURS:

        def state(t: Measured, hours: int = hours) -> str:
            said, value = t.clocks[clock].later[hours]
            if value is None:
                return said
            return f"{OPEN}, {'above zero' if value > 0 else 'zero or below'}"

        order = (
            f"{OPEN}, above zero",
            f"{OPEN}, zero or below",
            CLOSED,
            OUTSIDE,
            MISSING,
        )
        found[f"after {hours} hours"] = _in_order(_split(trades, state), order)
    return found


def lone_tables(trades: Sequence[Measured]) -> dict[str, Groups]:
    """What has no clock, and the same trades under both."""

    def gap(t: Measured) -> str:
        if t.candles_missing:
            return (
                "candle and payment missing" if t.payment_missing else "candle missing"
            )
        return "payment missing" if t.payment_missing else "all rows there"

    his, every = CLOCKS
    winners = [t for t in trades if t.end > 0]
    stopped = [t for t in trades if t.case.why == STOP]
    changed = _split(
        [t for t in trades if t.clocks[his].kind != t.clocks[every].kind],
        lambda t: (
            f"{t.clocks[his].kind} by his hours, {t.clocks[every].kind} by every hour"
        ),
    )
    same = [t for t in trades if t.clocks[his].kind == t.clocks[every].kind]
    gaps = (
        "all rows there",
        "candle missing",
        "payment missing",
        "candle and payment missing",
    )
    return {
        "rows inside the trade": _in_order(_split(trades, gap), gaps),
        "winners near the stop": _in_order(
            _split(winners, lambda t: t.near_stop), SAID
        ),
        "stopped trades, rebound": _in_order(
            _split(stopped, lambda t: t.rebound or NO), SAID
        ),
        "path kind under both clocks": {"the same": same}
        | dict(sorted(changed.items())),
        "above zero only outside his hours": _in_order(
            _split(trades, lambda t: only_outside(t, ZERO, above=True)), SAID
        ),
        "at +1R only outside his hours": _in_order(
            _split(trades, lambda t: only_outside(t, t.case.risk, above=False)), SAID
        ),
    }


def _money(value: Decimal | None, digits: int = 3) -> str | None:
    return hs._show(value, digits)


def _figures(trades: Sequence[Measured], top: Sequence[Measured]) -> dict[str, Any]:
    found = figures(trades, top)
    return {k: _money(v) if isinstance(v, Decimal) else v for k, v in found.items()}


def _condition(one: Condition) -> dict[str, Any]:
    def percent(part: Decimal | None) -> str | None:
        return None if part is None else _money(100 * part, 2)

    return {
        "what": one.what,
        "asks": f"{one.sign} {(100 * one.limit).normalize():f}%",
        "base": _money(one.found.base),
        "certain": _money(one.found.certain),
        "possible": _money(one.found.possible),
        "lower": percent(one.found.lower),
        "upper": percent(one.found.upper),
        "state": one.state,
    }


BASES: dict[str, Callable[[Measured], bool]] = {
    "winners near the stop": lambda t: t.end > 0,
    "stopped trades, rebound": lambda t: t.case.why == STOP,
}


def _adds_up(view: View, name: str, groups: Groups, base: Sequence[Measured]) -> None:
    parts = [t for part in groups.values() for t in part]
    if len(parts) != len(base) or (won(parts), lost(parts)) != (won(base), lost(base)):
        raise ReadOnlyError(f"DOES_NOT_ADD_UP: {view.name}, {name}")


def _of_top(t: Measured) -> dict[str, Any]:
    return {
        "row": t.case.row,
        "member": t.case.member,
        "coin": t.case.coin,
        "side": "buy" if t.case.side > 0 else "sell",
        "entry_time": stamp(t.case.entry),
        "exit_time": stamp(t.case.out),
        "end": _money(t.end),
        "near_stop": t.near_stop,
        **{
            f"{name}, {clock}": value
            for clock in CLOCKS
            for name, value in (
                ("kind", t.clocks[clock].kind),
                ("dip", t.clocks[clock].dip.state),
                ("later above the old peak", t.clocks[clock].dip.passed),
                ("in the snapshot", t.clocks[clock].snapshot),
            )
        },
    }


def _hour_kinds(trades: Sequence[Measured], clock: str) -> dict[str, Any]:
    kinds = _in_order(_split(trades, lambda t: t.clocks[clock].kind), KINDS)
    return {
        kind: {
            k: _money(v, 4) if isinstance(v, Decimal) else v
            for k, v in in_r(part).items()
        }
        for kind, part in ({"all": list(trades)} | kinds).items()
    }


def summary(view: View) -> dict[str, Any]:
    trades = view.trades
    found: dict[str, Any] = {
        "account": view.account,
        "view": view.view,
        "list": view.label,
        "available": view.why_not is None,
    }
    if view.why_not:
        return found | {"why_not_available": view.why_not}
    top = largest_winners(trades)
    lone = lone_tables(trades)
    found |= {
        "checked": view.checked,
        "not_checked": list(view.not_checked),
        "bases": {
            "L, lost money": _money(lost(trades)),
            "W, won money": _money(won(trades)),
            "S, lost money of stopped losers": _money(
                lost(t for t in trades if t.case.why == STOP)
            ),
            "net": _money(won(trades) - lost(trades)),
            "trades": len(trades),
            "trades that ended at exactly zero": sum(t.end == 0 for t in trades),
        },
        "clocks": {},
        "ten_largest_winners": [_of_top(t) for t in top],
    }
    for name, groups in lone.items():
        base = [t for t in trades if name not in BASES or BASES[name](t)]
        _adds_up(view, name, groups, base)
    found["tables"] = {
        name: {part: _figures(of_it, top) for part, of_it in groups.items()}
        for name, groups in lone.items()
    }
    for clock in CLOCKS:
        tables = clock_tables(trades, clock)
        for name, groups in tables.items():
            if ": " in name:
                continue  # a part of the account; its sum is asked below
            part = tables["dip"][YES] if name.startswith("after a dip") else trades
            _adds_up(view, name, groups, part)
        for name in ("side", "way of ending", "member"):
            parts = {
                f"{table}, {kind}": of_it
                for table, groups in tables.items()
                if table.startswith(f"path kind, {name}: ")
                for kind, of_it in groups.items()
            }
            if parts:
                _adds_up(view, name, parts, trades)
        found["clocks"][clock] = {
            "tables": {
                name: {part: _figures(of_it, top) for part, of_it in groups.items()}
                for name, groups in tables.items()
            },
            "lines": {
                name: [_condition(one) for one in asked]
                for name, asked in conditions(trades, clock).items()
            },
        }
    if view.view == hs.ALL_HOURS:
        parts = hour_parts(trades)
        found["hours"] = {
            clock: {part: _hour_kinds(mine, clock) for part, mine in parts.items()}
            for clock in CLOCKS
        }
    return found


# ---- the files --------------------------------------------------------------------------------------------


def _packed(lines: Sequence[Mapping[str, Any]]) -> bytes:
    return gzip.compress(hs._csv(lines), 6, mtime=0)


def _extreme(name: str, one: Extreme) -> dict[str, Any]:
    return {
        f"{name}_price_r_least": _money(one.least, 6),
        f"{name}_price_r_most": _money(one.most, 6),
        f"{name}_price_time": None if one.at is None else stamp(one.at),
    }


def _path_line(view: View, t: Measured) -> dict[str, Any]:
    case = t.case
    line: dict[str, Any] = {
        "account": view.account,
        "view": view.view,
        "row": case.row,
        "member": case.member,
        "coin": case.coin,
        "side": case.side,
        "signal_time": stamp(case.signal),
        "entry_time": stamp(case.entry),
        "exit_time": stamp(case.out),
        "exit": case.why,
        "risk": _money(case.risk, 6),
        "end": _money(case.end, 9),
        "candles_missing": t.candles_missing,
        "payment_missing": "yes" if t.payment_missing else "no",
        **_extreme("best", t.best_price),
        **_extreme("worst", t.worst_price),
        "near_stop": t.near_stop,
        "rebound": t.rebound,
        "above_zero_only_outside": only_outside(t, ZERO, above=True),
        "at_1r_only_outside": only_outside(t, case.risk, above=False),
    }
    for clock in CLOCKS:
        one, name = t.clocks[clock], clock.replace(" ", "_")
        cells: dict[str, Any] = {
            "marks": one.marks,
            "marks_known": one.known,
            "best": _money(one.best, 9),
            "low": _money(one.low, 9),
            "kind": one.kind,
            "kinds_left_open": " ".join(sorted(one.could_be)),
            "dip": one.dip.state,
            "dip_time": None if one.dip.at is None else stamp(one.dip.at),
            "dip_value": _money(one.dip.value, 9),
            "dip_peak": _money(one.dip.peak, 9),
            "dip_peak_passed": one.dip.passed,
            "snapshot": one.snapshot,
        }
        for hours, (state, value) in one.later.items():
            cells |= {
                f"after_{hours}h_state": state,
                f"after_{hours}h_value": _money(value, 9),
            }
        line |= {f"{name}: {key}": value for key, value in cells.items()}
    return line


def _table_lines(views: Sequence[Mapping[str, Any]]) -> Iterator[dict[str, Any]]:
    for one in views:
        if not one["available"]:
            continue
        same = {"account": one["account"], "view": one["view"]}
        given = [("no clock", one["tables"])]
        given += [(c, one["clocks"][c]["tables"]) for c in CLOCKS]
        for clock, tables in given:
            for name, parts in tables.items():
                for part, cells in parts.items():
                    yield same | {"clock": clock, "table": name, "part": part} | cells


def _hour_lines(views: Sequence[Mapping[str, Any]]) -> Iterator[dict[str, Any]]:
    for one in views:
        for clock, parts in one.get("hours", {}).items():
            for part, kinds in parts.items():
                for kind, cells in kinds.items():
                    yield {
                        "account": one["account"], "view": one["view"], "clock": clock,
                        "signal_candle_closes": part, "path_kind": kind,
                    } | cells  # fmt: skip


def _remade_lines(views: Sequence[View]) -> Iterator[dict[str, Any]]:
    for view in views:
        if view.view != hs.ALL_HOURS or view.why_not:
            continue
        for line, t in zip(view.lines, view.trades, strict=True):
            yield {
                "account": view.account, "list": view.label, **line,
                "quantity": _money(t.case.quantity, 12),
                "price_in": _money(t.case.price_in, 9),
                "price_out": _money(t.case.price_out, 9),
            }  # fmt: skip


def tables(
    views: Sequence[View], found: Sequence[Mapping[str, Any]]
) -> dict[str, bytes]:
    return {
        "anatomy-tables.csv": hs._csv(list(_table_lines(found))),
        "anatomy-hours.csv": hs._csv(list(_hour_lines(found))),
        "anatomy-trades.csv.gz": _packed(
            [_path_line(view, t) for view in views for t in view.trades]
        ),
        "anatomy-all-hours-lists.csv.gz": _packed(list(_remade_lines(views))),
    }


def decide(views: Sequence[View]) -> dict[str, str]:
    """Both T1 accounts, in the hand view, under the his-hours clock."""
    by = {(v.account, v.view): v for v in views}
    deciding = [by[name, hs.HAND] for name in DECIDING]
    return directions(
        [None if v.why_not else conditions(v.trades, HIS_HOURS) for v in deciding]
    )


def write(
    out: Path, views: Sequence[View], facts: Mapping[str, Any], synthetic: bool
) -> tuple[str, str]:
    """The report's sha256 and text."""
    found = [summary(view) for view in views]
    said = decide(views)
    made = tables(views, found)
    for name, data in made.items():
        write_whole(out / name, data)
    report = {
        "study": STUDY,
        "label": "SYNTHETIC DATA: no result about any market"
        if synthetic
        else "Old trades, data already seen. It measures, it tests no change, and nothing"
        " here has passed anything",
        "directions": said,
        "nothing_holds": NOTHING_HOLDS if ADVANCES not in said.values() else None,
        "views": found,
        "readings": list(READINGS),
        "tables": {
            name: hashlib.sha256(data).hexdigest() for name, data in made.items()
        },
        **facts,
    }
    return write_pair(out, REPORT, json.loads(json.dumps(report)), to_markdown)


# ---- the report -------------------------------------------------------------------------------------------------


def _range(one: Mapping[str, Any]) -> str:
    if one["lower"] is None:
        return "not enough information"
    if one["lower"] == one["upper"]:
        return f"{one['lower']}%"
    return f"{one['lower']}% to {one['upper']}%"


def _line_rows(views: Sequence[Mapping[str, Any]], clock: str) -> Iterator[str]:
    yield (
        "| Direction | It asks | "
        + " | ".join(f"{one['account']}, {VIEW_NAMES[one['view']]}" for one in views)
        + " |"
    )
    yield "|---|---|" + "---|" * len(views)
    known = next((one for one in views if one["available"]), None)
    if known is None:
        return
    for name, asked in known["clocks"][clock]["lines"].items():
        for place, one in enumerate(asked):
            cells = []
            for view in views:
                if not view["available"]:
                    cells.append("not available")
                    continue
                mine = view["clocks"][clock]["lines"][name][place]
                cells.append(f"{_range(mine)}: {mine['state']}")
            yield (
                f"| {name} | {one['what']}: {one['asks']} | " + " | ".join(cells) + " |"
            )


def _table_rows(first: str, parts: Mapping[str, Mapping[str, Any]]) -> Iterator[str]:
    yield (
        f"| {first} | Trades | Losers | Lost money | Winners | Won money | Ended at zero |"
        " Of the ten largest winners |"
    )
    yield "|---|" + "---:|" * 7
    for name, one in parts.items():
        cells = (hs._cell(value) for value in one.values())
        yield f"| {name} | " + " | ".join(cells) + " |"
    yield ""


SHOWN = (
    "Best above zero at all",
    "dip",
    "after a dip: rose above the old peak",
    "24-hour snapshot",
)


def _view_lines(one: Mapping[str, Any]) -> Iterator[str]:
    yield f"## {one['account']}, {VIEW_NAMES[one['view']]}"
    yield ""
    if not one["available"]:
        yield f"**NOT AVAILABLE:** {one['why_not_available']}."
        yield ""
        return
    yield f"The list: {one['list']}. {len(one['checked'])} checks passed."
    if one["not_checked"]:
        yield f"Not checked: {'; '.join(one['not_checked'])}."
    yield ""
    yield ". ".join(f"{name}: {value}" for name, value in one["bases"].items()) + "."
    yield ""
    for clock in CLOCKS:
        tables = one["clocks"][clock]["tables"]
        named = {f"{k} {KIND_NAMES[k]}": v for k, v in tables["path kind"].items()}
        yield from _table_rows(f"Path kind, {clock}", named)
        for name in SHOWN:
            yield from _table_rows(f"{name}, {clock}", tables[name])
    for name, parts in one["tables"].items():
        yield from _table_rows(name[0].upper() + name[1:], parts)
    yield "**The ten largest winners**"
    yield ""
    yield (
        "| Coin | Side | Entry (UTC) | End | Kind, his hours | Dip | Later above the old"
        " peak | In the snapshot | Near the stop |"
    )
    yield "|---|---|---|---:|---|---|---|---|---|"
    for t in one["ten_largest_winners"]:
        cells = (
            t["coin"], t["side"], t["entry_time"], t["end"], t[f"kind, {HIS_HOURS}"],
            t[f"dip, {HIS_HOURS}"], t[f"later above the old peak, {HIS_HOURS}"],
            t[f"in the snapshot, {HIS_HOURS}"], t["near_stop"],
        )  # fmt: skip
        yield "| " + " | ".join(hs._cell(cell) for cell in cells) + " |"
    yield ""
    if "hours" in one:
        yield "**By the close of the signal candle. A description: no hour is ranked.**"
        yield ""
        yield f"| Signal candle closes | Trades | Sum in R | Average in R | {' | '.join(KINDS)} |"
        yield "|---|---:|---:|---:|" + "---:|" * len(KINDS)
        for part, kinds in one["hours"][HIS_HOURS].items():
            whole = kinds["all"]
            numbers = [whole["trades"], whole["sum_r"], whole["average_r"]]
            numbers += [kinds[kind]["trades"] for kind in KINDS]
            yield f"| {part} | " + " | ".join(hs._cell(n) for n in numbers) + " |"
        yield ""
        yield "The path kinds here are those of his hours; both clocks, with R by kind,"
        yield "stand in `anatomy-hours.csv`."
        yield ""


def to_markdown(report: Mapping[str, Any], digest: str) -> str:
    views = report["views"]
    deciding = [
        one for one in views if one["account"] in DECIDING and one["view"] == hs.HAND
    ]
    lines = [
        f"# `{STUDY}`: what happened inside winning and losing trades",
        "",
        f"_{report['label']}_",
        "",
        "Trades of 2020-07 to 2024-12, in USDT after 1.5x costs. Values on the way are"
        " **observed profit**: a price seen at a candle's close is not a sale at that"
        " price. Nothing is added across accounts, and the difference between two views is"
        " not the value of night trading: they size trades differently.",
        "",
        "## The four lines",
        "",
        "They are limits on research effort, not chances of success. They are decided on"
        " the two T1 accounts in the hand view, under the his-hours clock. Two shares"
        " mean: for certain, and with everything that could still fit.",
        "",
        *_line_rows(deciding, HIS_HOURS),
        "",
        "| Direction | Result |",
        "|---|---|",
        *(f"| {name} | **{said}** |" for name, said in report["directions"].items()),
        "",
        "'Worth a later text' means only that: a text may be written. Whether acting on it"
        " gains anything, only a separately approved replay of the whole account can say.",
        "",
    ]
    if report["nothing_holds"]:
        lines += [f"**{report['nothing_holds']}**", ""]
    for clock in CLOCKS:
        lines += [f"**The same shares everywhere, {clock}** (shown only)", ""]
        for view in VIEWS:
            part = [one for one in views if one["view"] == view]
            lines += [*_line_rows(part, clock), ""]
    for one in views:
        lines += _view_lines(one)
    lines += [
        "The path kinds by side, by way of ending and by member, the values after 4, 24"
        " and 48 hours, and every trade's own path stand in the lists beside this report.",
        "",
        "**The readings**",
        "",
        *(f"- {one}" for one in report["readings"]),
        "",
        "**Hashes (sha256)**",
        "",
        *(f"- `{name}`: `{sha}`" for name, sha in report["tables"].items()),
        f"- Report json: `{digest}`",
        *(
            f"- {name}: `{report[name]}`"
            for name in ("file_check_sha256", "order_minimums_sha256", "code_commit")
            if name in report
        ),
        "",
    ]
    return "\n".join(lines)

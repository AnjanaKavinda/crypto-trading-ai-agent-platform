"""``practice-signal-feargreed-v1`` (#516, Lane R).

Every index value, poll, copy, signal and result in this file is SYNTHETIC:
written by hand for the test. No real market or index data is read, and
nothing here says anything about any strategy.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import fear_greed as fg
from trading_platform_api.research import signal_targets as st
from trading_platform_api.research import signal_targets_run as targets

D = Decimal
REPO = Path(__file__).resolve().parents[2]
COMMIT = "c" * 40
M = timedelta(minutes=1)
DAY = timedelta(days=1)


def utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)  # type: ignore[misc]


# ---- SYNTHETIC building blocks --------------------------------------------------------


def index_json(values: Mapping[date, int]) -> bytes:
    """SYNTHETIC answer in the API's shape, newest first."""
    data = [
        {
            "value": str(value),
            "value_classification": "synthetic",
            "timestamp": str(int(utc(day.year, day.month, day.day).timestamp())),
        }
        for day, value in sorted(values.items(), reverse=True)
    ]
    return json.dumps(
        {"name": "Fear and Greed Index", "data": data, "metadata": {"error": None}}
    ).encode()


def calm(
    first: date = date(2021, 12, 1), last: date = date(2026, 12, 10)
) -> dict[date, int]:
    """SYNTHETIC history: 50 every day."""
    return {day: 50 for day in fg.days_between(first, last)}


def monthly_fear(
    values: dict[date, int], years: Sequence[int] = (2024, 2025)
) -> dict[date, int]:
    """SYNTHETIC: extreme fear (10) on the 10th to 14th of every month."""
    for year in years:
        for month in range(1, 13):
            for day in range(10, 15):
                values[date(year, month, day)] = 10
    return values


def signal(
    coin: str, side: str, closed_at: datetime, window: str, state: str = "TRIGGERED"
) -> st.Signal:
    return st.Signal(
        kind="v1",
        coin=coin,
        timeframe="1h",
        setup="S1",
        side=side,
        closed_at=closed_at,
        level_name="prior_day_low",
        atr=D(2),
        entry=D(101),
        stop=D(99),
        target=D(105),
        target_name="prior_day_high",
        in_the_way=(),
        cancel_price=D("98.5"),
        round_trip=D("0.002"),
        window=window,
        state=state,
        reason="ENTRY_REACHED" if state == "TRIGGERED" else "NOT_ENTERED_IN_TIME",
        entry_at=closed_at + M if state == "TRIGGERED" else None,
        fill=D(101) if state == "TRIGGERED" else None,
    )


Trade = tuple[st.Signal, str]  # the signal and its SYNTHETIC v1 result in R


def pattern(
    year: int, window: str, fear_short: str = "-1", calm_long: str = "1"
) -> list[Trade]:
    """SYNTHETIC trades: each month, five shorts in extreme fear (one a day,
    10th to 14th, 12:00) and five longs on calm days (20th to 24th)."""
    trades: list[Trade] = []
    for month in range(1, 13):
        for i in range(5):
            coin = fg.COINS[i % len(fg.COINS)]
            trades.append(
                (
                    signal(coin, "SHORT", utc(year, month, 10 + i, 12), window),
                    fear_short,
                )
            )
            trades.append(
                (signal(coin, "LONG", utc(year, month, 20 + i, 12), window), calm_long)
            )
    return trades


def write_targets(
    folder: Path, trades: Sequence[Trade], *, counts: str = "OK", freeze: bool = True
) -> Path:
    """SYNTHETIC stand-in for the targets study's output folder, in the files
    and shapes that study writes."""
    files = {}
    for coin in st.COINS:
        path = folder / "signals" / f"{coin}.json"
        found = [s.to_json() for s, _ in trades if s.coin == coin]
        targets.write_json(path, {"coin": coin, "signals": found})
        files[coin] = hashlib.sha256(path.read_bytes()).hexdigest()
    head = {"study": st.STUDY_ID, "code_commit": COMMIT}
    targets.write_json(
        folder / "signal-targets-counts.json",
        head | {"status": counts, "signal_files": files},
    )
    for stage in ("development", "sealed"):
        rows = [
            {
                "coin": s.coin,
                "timeframe": s.timeframe,
                "setup": s.setup,
                "side": s.side,
                "closed_at": s.closed_at.isoformat(),
                "entry_at": s.entry_at.isoformat(),
                "r": r,
                "r_1_5x": str(D(r) - D("0.05")),
                "skipped_minutes": 0,
            }
            for s, r in trades
            if s.window == stage and s.entry_at is not None
        ]
        digest = targets.write_json(
            folder / f"signal-targets-v1-outcomes-{stage}.json",
            head | {"signals": rows},
        )
        targets.write_json(
            folder / f"signal-targets-{stage}.json",
            head | {"status": "OK", "v1_outcomes_sha256": digest},
        )
    if freeze:
        targets.write_json(
            folder / "signal-targets-freeze.json", head | {"status": "OK"}
        )
    return folder


def polls_for(
    first: date, nights: int, appears: timedelta = 5 * M, late_on: int | None = None
) -> list[dict[str, Any]]:
    """SYNTHETIC looks, one a minute from 23:45 to 01:05, for ``nights``
    midnights; the new value appears ``appears`` after midnight."""
    lines = []
    for n in range(nights):
        day = first + n * DAY
        midnight = utc(day.year, day.month, day.day)
        shows = timedelta(minutes=70) if n == late_on else appears
        for minute in range(-15, 66):
            at = midnight + minute * M
            latest = day if at >= midnight + shows else day - DAY
            lines.append(
                {
                    "fetched_at": at.isoformat(),
                    "server_date": at.isoformat(),
                    "latest_day": str(latest),
                    "value": 50,
                }
            )
    return lines


def write_polls(data: Path, lines: Sequence[Mapping[str, Any]]) -> None:
    data.mkdir(parents=True, exist_ok=True)
    (data / "fng-polls.jsonl").write_text(
        "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8"
    )


def write_copies(
    data: Path,
    values: Mapping[date, int],
    dates: Sequence[str] = ("2026-12-01", "2026-12-02"),
) -> None:
    (data / "copies").mkdir(parents=True, exist_ok=True)
    for made in dates:
        text = "date,value\n" + "".join(
            f"{day},{value}\n" for day, value in sorted(values.items())
        )
        (data / "copies" / f"{made}-synthetic.csv").write_text(text, encoding="utf-8")


def checked(
    tmp_path: Path,
    values: Mapping[date, int],
    *,
    copies: bool = True,
    late_on: int | None = None,
) -> tuple[Path, Path]:
    """The three pre-outcome checks run on SYNTHETIC inputs."""
    data, out = tmp_path / "data", tmp_path / "out"
    write_polls(data, polls_for(date(2026, 12, 21), 7, late_on=late_on))
    fg.run_poll(
        data, out, COMMIT, clock=lambda: utc(2026, 12, 28, 6), sleep=lambda _: None
    )
    fg.run_history(
        data,
        out,
        COMMIT,
        lambda url: index_json(values),
        clock=lambda: utc(2026, 12, 28),
    )
    if copies:
        write_copies(data, values)
    fg.run_revisions(data, out, COMMIT, None)
    return data, out


# ---- the pinned protocol ----------------------------------------------------------------


def test_the_approved_text_is_pinned_and_the_numbers_are_its_numbers(tmp_path) -> None:
    fg.check_protocol(REPO)
    text = (REPO / fg.PROTOCOL_PATH).read_text("utf-8")
    assert "<!-- claude-question:fear-greed-prereg -->" in text
    for words in (
        "extreme fear is a value of 25† or less; extreme greed is 75† or more",
        "if `t` is 01:00† UTC or later",
        "across at least 7† midnights",
        "at least 2† independent dated copies",
        "on at least 200† days spread over 2022–2026",
        "at most 1†% of compared days differ",
        "bootstrap over calendar months†",
        "seed 20261220†",
        "**5% / 67.**",
        "with gaps of up to 3† days joined",
        "at least 50† triggered skipped signals **and** at least 6† separate spells",
        "more than 5†% of days missing",
        "cover at least 180† days and match the vendor's history for those days on at least 99†%",
        "0–25, 26–45, 46–54, 55–74, 75–100†",
    ):
        assert words in text, words
    assert (fg.FEAR_AT_MOST, fg.GREED_AT_LEAST, fg.CUTOVER) == (
        25,
        75,
        timedelta(hours=1),
    )
    assert (fg.MIDNIGHTS, fg.COPIES, fg.COMPARED_DAYS, fg.REVISED_SHARE) == (
        7,
        2,
        200,
        D("0.01"),
    )
    assert (fg.MIN_SKIPPED, fg.MIN_SPELLS, fg.SPELL_GAP) == (50, 6, 3)
    assert (fg.SEED, fg.TRIALS, fg.MISSING_SHARE) == (20261220, 67, D("0.05"))
    assert (fg.OWN_DAYS, fg.OWN_MATCH) == (180, D("0.99"))
    assert fg.BANDS == ((0, 25), (26, 45), (46, 54), (55, 74), (75, 100))
    assert len(fg.COINS) == 9 and "XAUUSDT" not in fg.COINS and "BTCUSDT" in fg.COINS
    assert fg.SKIPS == {
        "F1": {("LONG", "greed"), ("SHORT", "fear")},
        "F2": {("LONG", "fear"), ("SHORT", "greed")},
    }
    assert fg.API == "https://api.alternative.me/fng/"
    copy = tmp_path / fg.PROTOCOL_PATH
    copy.parent.mkdir(parents=True)
    copy.write_text(text.replace("75† or more", "80† or more"), encoding="utf-8")
    with pytest.raises(fg.FearGreedError, match="PROTOCOL_CHANGED"):
        fg.check_protocol(tmp_path)


# ---- the index, the value a signal uses, extremes and spells ----------------------------


def test_a_signal_uses_the_days_value_only_from_0100_utc() -> None:
    day, before = date(2025, 3, 10), date(2025, 3, 9)
    assert fg.known_day(utc(2025, 3, 10, 0, 59, 59), True) == before
    assert fg.known_day(utc(2025, 3, 10, 1), True) == day
    assert fg.known_day(utc(2025, 3, 10, 23, 45), True) == day
    assert fg.known_day(utc(2025, 3, 10, 0, 0), True) == before
    # A 4h candle closing at midnight belongs to the new day and uses the old value.
    assert fg.known_day(utc(2025, 1, 1), True) == date(2024, 12, 31)
    # The publication check failed: the day before, for every signal.
    assert fg.known_day(utc(2025, 3, 10, 12), False) == before
    assert fg.known_day(utc(2025, 3, 10, 0, 30), False) == before


def test_extremes_are_by_number_and_bands_cover_every_value() -> None:
    assert [fg.kind_of(v) for v in (0, 25, 26, 50, 74, 75, 100, None)] == [
        "fear",
        "fear",
        None,
        None,
        None,
        "greed",
        "greed",
        None,
    ]
    assert [fg.band_of(v) for v in (0, 25, 26, 45, 46, 54, 55, 74, 75, 100)] == [
        "0-25",
        "0-25",
        "26-45",
        "26-45",
        "46-54",
        "46-54",
        "55-74",
        "55-74",
        "75-100",
        "75-100",
    ]
    assert fg.skips("F1", "LONG", "greed") and fg.skips("F1", "SHORT", "fear")
    assert fg.skips("F2", "LONG", "fear") and fg.skips("F2", "SHORT", "greed")
    assert not any(
        fg.skips(rule, side, None) for rule in fg.RULES for side in ("LONG", "SHORT")
    )
    assert not fg.skips("F1", "LONG", "fear") and not fg.skips("F2", "LONG", "greed")


def test_spells_join_extreme_days_up_to_three_days_apart() -> None:
    values = calm(date(2025, 1, 1), date(2025, 3, 1))
    for day in (2, 3, 7, 12, 20, 21):  # SYNTHETIC fear days in January
        values[date(2025, 1, day)] = 20
    values[date(2025, 1, 5)] = 80  # a greed day between fear days
    del values[date(2025, 1, 9)]  # a day with no value inside a gap
    found = fg.spells(values)
    first = ("fear", date(2025, 1, 2))
    # 3 -> 7: three other days between (4, 5, 6): joined.
    assert (
        found[date(2025, 1, 2)]
        == found[date(2025, 1, 3)]
        == found[date(2025, 1, 7)]
        == first
    )
    # 7 -> 12: four days between: a new spell.
    assert found[date(2025, 1, 12)] == ("fear", date(2025, 1, 12))
    assert (
        found[date(2025, 1, 20)]
        == found[date(2025, 1, 21)]
        == ("fear", date(2025, 1, 20))
    )
    assert found[date(2025, 1, 5)] == ("greed", date(2025, 1, 5))  # its own kind
    assert date(2025, 1, 4) not in found
    assert len({spell for spell in found.values()}) == 4


def test_the_index_is_read_by_utc_day_and_a_dated_copy_ignores_later_days(
    tmp_path,
) -> None:
    values, notes = fg.parse_index(
        index_json({date(2025, 1, 1): 30, date(2025, 1, 2): 40})
    )
    assert values == {date(2025, 1, 1): 30, date(2025, 1, 2): 40}
    assert notes["stamps_not_at_midnight_utc"] == 0
    twice = json.loads(index_json({date(2025, 1, 1): 30}))
    twice["data"].append(twice["data"][0] | {"value": "31"})
    values, notes = fg.parse_index(json.dumps(twice).encode())
    assert values == {} and notes["days_with_two_values"] == ["2025-01-01"]
    for broken in (
        b"<html>",
        b'{"data": [{"value": "101", "timestamp": "0"}]}',
        b'{"metadata": {"error": "x"}, "data": []}',
    ):
        with pytest.raises(fg.FearGreedError):
            fg.parse_index(broken)
    copy = tmp_path / "2025-01-02-capture.json"
    copy.write_bytes(index_json({date(2025, 1, d): 30 + d for d in (1, 2, 3)}))
    assert fg.parse_copy(copy) == (
        date(2025, 1, 2),
        {date(2025, 1, 1): 31, date(2025, 1, 2): 32},
    )
    sheet = tmp_path / "2025-01-05-thirdparty.csv"
    sheet.write_text("date,value\n2025-01-04,44\n2025-01-06,46\n", encoding="utf-8")
    assert fg.parse_copy(sheet) == (date(2025, 1, 5), {date(2025, 1, 4): 44})
    with pytest.raises(fg.FearGreedError, match="not a dated copy"):
        fg.parse_copy(tmp_path / "undated.json")


# ---- check 1: publication time ------------------------------------------------------


def test_a_midnight_is_on_time_late_or_not_observed() -> None:
    lines = polls_for(date(2026, 12, 21), 3, appears=7 * M, late_on=1)
    # The third night nobody looked after 00:05, before the value appeared.
    third = utc(2026, 12, 23)
    lines = [
        p
        for p in lines
        if not third + 5 * M < datetime.fromisoformat(p["fetched_at"]) <= third + 65 * M
    ]
    lines.append(
        {"fetched_at": (third + 30 * M).isoformat(), "error": "SYNTHETIC timeout"}
    )
    found = fg.midnights(lines)
    assert [m["state"] for m in found.values()] == ["ON_TIME", "LATE", "NOT_OBSERVED"]
    first = found["2026-12-21"]
    assert first["first_seen"] == (utc(2026, 12, 21) + 7 * M).isoformat()
    assert (
        first["last_look_with_older_value"] == (utc(2026, 12, 21) + 6 * M).isoformat()
    )
    assert (
        first["looks"] == 61
    )  # 00:00 to 01:00 inclusive; earlier looks are not counted
    assert found["2026-12-22"]["first_seen"] is None
    # Exactly at 01:00 is on time; a first look at 01:01 proves nothing.
    edge = utc(2026, 12, 25)
    at_one = [{"fetched_at": (edge + 60 * M).isoformat(), "latest_day": "2026-12-25"}]
    assert fg.midnights(at_one)["2026-12-25"]["state"] == "ON_TIME"
    assert (
        fg.midnights(
            [{"fetched_at": (edge + 61 * M).isoformat(), "latest_day": "2026-12-25"}]
        )
        == {}
    )
    # Late needs a look in the last two minutes of the hour.

    def old(minute: int) -> dict[str, str]:
        return {
            "fetched_at": (edge + minute * M).isoformat(),
            "latest_day": "2026-12-24",
        }

    assert fg.midnights([old(57)])["2026-12-25"]["state"] == "NOT_OBSERVED"
    assert fg.midnights([old(58)])["2026-12-25"]["state"] == "LATE"


def test_the_publication_check_needs_seven_midnights_and_one_late_fails(
    tmp_path,
) -> None:
    data = tmp_path / "data"
    write_polls(data, polls_for(date(2026, 12, 21), 6))
    assert fg.publication_report(data, COMMIT)["status"] == "INCOMPLETE"
    write_polls(data, polls_for(date(2026, 12, 21), 7))
    report = fg.publication_report(data, COMMIT)
    assert (report["status"], report["value_rule"], report["on_time"]) == (
        "PASS",
        "DAY_FROM_0100_UTC",
        7,
    )
    write_polls(data, polls_for(date(2026, 12, 21), 7, late_on=2))
    report = fg.publication_report(data, COMMIT)
    assert (report["status"], report["value_rule"], report["late"]) == (
        "FAIL",
        "PREVIOUS_DAY",
        1,
    )
    words = fg.publication_markdown(report)
    assert "every signal now uses the value of the day before" in words
    assert words.index("## In plain words") < words.index("| midnight (UTC) |")


def test_the_poll_looks_each_minute_around_midnight_until_seven_are_seen(
    tmp_path,
) -> None:
    data, out = tmp_path / "data", tmp_path / "out"
    now = [utc(2026, 12, 20, 22)]
    asked: list[datetime] = []

    def poll(url: str) -> tuple[bytes, str | None]:
        assert url == "https://api.alternative.me/fng/?limit=2"
        asked.append(now[0])
        if now[0] == utc(2026, 12, 22, 0, 10):
            raise TimeoutError("SYNTHETIC")
        newest = (now[0] - 4 * M).date()  # SYNTHETIC: the value appears at 00:04
        return index_json({newest: 50, newest - DAY: 50}), now[0].isoformat()

    def sleep(seconds: float) -> None:
        now[0] += timedelta(seconds=seconds)

    report = fg.run_poll(data, out, COMMIT, poll, lambda: now[0], sleep)
    assert (
        report["status"] == "PASS"
        and report["on_time"] == 7
        and report["failed_polls"] == 1
    )
    assert list(report["midnights"]) == [f"2026-12-{d}" for d in range(21, 28)]
    assert (
        report["midnights"]["2026-12-21"]["first_seen"]
        == utc(2026, 12, 21, 0, 4).isoformat()
    )
    # Looks only between 23:45 and 01:05, one a minute.
    assert all(
        (at + timedelta(minutes=15)).hour == 0 or (at + timedelta(minutes=15)).hour == 1
        for at in asked
    )
    assert len(asked) == 7 * 81 and asked[1] - asked[0] == M
    assert now[0] > utc(2026, 12, 27, 1, 5)  # the last night's looks were finished
    stored = (out / "fear-greed-publication.md").read_text("utf-8")
    assert "**PASS.**" in stored and len(fg.read_polls(data)) == 7 * 81
    # Started again: nothing more to do, and nothing is asked.
    again = fg.run_poll(data, out, COMMIT, poll, lambda: now[0], sleep)
    assert again == report and len(asked) == 7 * 81


# ---- check 2: history and gaps ------------------------------------------------------


def test_the_history_is_downloaded_once_and_its_gaps_are_reported(tmp_path) -> None:
    data, out = tmp_path / "data", tmp_path / "out"
    values = calm()
    for day in (date(2023, 5, 1), date(2023, 5, 2), date(2025, 7, 9)):
        del values[day]
    asked: list[str] = []
    (data).mkdir()
    (data / "method-changes.json").write_text(
        json.dumps(
            [
                {
                    "date": "2023-08-01",
                    "change": "SYNTHETIC change",
                    "source": "synthetic",
                }
            ]
        ),
        encoding="utf-8",
    )

    def get(url: str) -> bytes:
        asked.append(url)
        return index_json(values)

    report = fg.run_history(data, out, COMMIT, get, clock=lambda: utc(2026, 12, 28))
    assert asked == ["https://api.alternative.me/fng/?limit=0&format=json"]
    assert report["status"] == "OK"
    assert report["windows"]["development"]["missing_days"] == [
        "2023-05-01",
        "2023-05-02",
    ]
    assert report["windows"]["sealed"]["missing_days"] == ["2025-07-09"]
    assert (
        report["windows"]["development"]["days"] == 1096
        and report["windows"]["sealed"]["days"] == 699
    )
    assert report["method_changes"][0]["change"] == "SYNTHETIC change"
    assert report["history_sha256"] == hashlib.sha256(index_json(values)).hexdigest()
    again = fg.run_history(data, out, COMMIT, get, clock=lambda: utc(2027, 1, 1))
    assert len(asked) == 1 and again == report  # the stored file is the history
    words = (out / "fear-greed-history.md").read_text("utf-8")
    assert "2 of 1,096 days have no value" in words and "SYNTHETIC change" in words


def test_too_many_missing_days_or_no_download_is_unavailable(tmp_path) -> None:
    values = calm()
    sealed_days = fg.days_between(*st.SEALED)
    for day in sealed_days[:35]:  # 35 of 699 is 5.007 %
        del values[day]
    report = fg.run_history(
        tmp_path / "a", tmp_path / "a-out", COMMIT, lambda url: index_json(values)
    )
    assert report["status"] == "UNAVAILABLE" and report["windows"]["sealed"]["too_many"]
    assert not report["windows"]["development"]["too_many"]
    values[sealed_days[0]] = 50  # 34 of 699 is 4.86 %: allowed
    assert (
        fg.run_history(
            tmp_path / "b", tmp_path / "b-out", COMMIT, lambda url: index_json(values)
        )["status"]
        == "OK"
    )
    for broken in (lambda url: None, lambda url: b"<html>"):
        out = tmp_path / f"c{id(broken)}"
        report = fg.run_history(out, out, COMMIT, broken)
        assert (
            report["status"] == "UNAVAILABLE"
            and "could not be downloaded" in report["problem"]
        )
        assert not (out / "fng-history.json").exists()
        with pytest.raises(fg.FearGreedError, match="UNAVAILABLE"):
            fg.run_revisions(out, out, COMMIT, None)


# ---- check 3: revisions -------------------------------------------------------------


def copies_of(
    values: Mapping[date, int], *made: str
) -> list[tuple[date, dict[date, int]]]:
    return [
        (
            date.fromisoformat(m),
            {d: v for d, v in values.items() if d <= date.fromisoformat(m)},
        )
        for m in made
    ]


def test_the_revision_check_at_its_limits() -> None:
    history = calm()
    same = copies_of(history, "2026-12-01", "2026-12-02")
    found = fg.compare_copies(history, same)
    assert (found["status"], found["differing_days"]) == ("PASS", 0)
    assert found["compared_days"] == 1795  # 2022-01-01 to 2026-11-30 only
    assert found["compared_days_by_year"]["2026"] == 334
    # One copy, or two made on the same date: cannot be run.
    assert fg.compare_copies(history, same[:1])["status"] == "NOT_ESTABLISHED"
    assert fg.compare_copies(history, [same[0], same[0]])["status"] == "NOT_ESTABLISHED"
    # 199 compared days is too few; 200 with a year missing is not "spread".
    days = sorted(history)

    def part(start: int, count: int, made: date) -> tuple[date, dict[date, int]]:
        return made, {
            d: 50 for d in [x for x in days if x >= fg.FIRST_DAY][start : start + count]
        }

    few = [part(0, 100, date(2026, 12, 1)), part(100, 99, date(2026, 12, 2))]
    assert fg.compare_copies(history, few)["status"] == "NOT_ESTABLISHED"
    one_year = [part(0, 100, date(2026, 12, 1)), part(100, 100, date(2026, 12, 2))]
    found = fg.compare_copies(history, one_year)
    assert (found["status"], found["compared_days"]) == ("NOT_ESTABLISHED", 200)
    spread = [
        (
            date(2026, 12, 1),
            {date(y, 6, 1) + i * DAY: 50 for y in fg.YEARS for i in range(40)},
        ),
        part(0, 5, date(2026, 12, 2)),
    ]
    assert fg.compare_copies(history, spread)["status"] == "PASS"

    # At most 1 % may differ: 17 of 1,795 passes, 18 does not.
    def changed(count: int) -> list[tuple[date, dict[date, int]]]:
        other = dict(same[1][1])
        for day in [d for d in days if d >= fg.FIRST_DAY][:count]:
            other[day] = 51
        return [same[0], (same[1][0], other)]

    assert fg.compare_copies(history, changed(17))["status"] == "PASS"
    found = fg.compare_copies(history, changed(18))
    assert (found["status"], found["differing_days"]) == ("REVISED", 18)
    assert found["differing_dates"][0] == "2022-01-01"


def test_the_revision_stage_reads_dated_copies_and_web_archive_captures(
    tmp_path,
) -> None:
    data, out = tmp_path / "data", tmp_path / "out"
    values = calm()
    fg.run_history(data, out, COMMIT, lambda url: index_json(values))
    # No copies at all: the check cannot be run, and says what that means.
    report = fg.run_revisions(data, out, COMMIT, None)
    assert report["status"] == "NOT_ESTABLISHED" and report["copies_used"] == 0
    assert "HELPS_ON_VENDOR_HISTORY" in (out / "fear-greed-revisions.md").read_text(
        "utf-8"
    )
    # SYNTHETIC web archive: a capture list, then one capture per listed day.
    listing = [
        [
            "urlkey",
            "timestamp",
            "original",
            "mimetype",
            "statuscode",
            "digest",
            "length",
        ]
    ]
    captured = {}
    for year in fg.YEARS:
        for n in range(45):
            day = date(year, 2, 1) + n * 3 * DAY
            stamp = day.strftime("%Y%m%d") + "120000"
            listing.append(
                [
                    "x",
                    stamp,
                    "https://api.alternative.me/fng/?limit=10",
                    "application/json",
                    "200",
                    "d",
                    "1",
                ]
            )
            captured[stamp] = index_json(
                {day - i * DAY: 50 for i in range(10)} | {day + DAY: 99}
            )
    listing.append(
        [
            "x",
            "20240101000000",
            "https://api.alternative.me/fng/",
            "text/html",
            "200",
            "d",
            "1",
        ]
    )
    asked: list[str] = []

    def get(url: str) -> bytes | None:
        asked.append(url)
        if url == fg.CDX:
            return json.dumps(listing).encode()
        stamp = url.split("/web/")[1][:14]
        assert (
            url
            == f"https://web.archive.org/web/{stamp}id_/https://api.alternative.me/fng/?limit=10"
            or stamp == "20240101000000"
        )
        return captured.get(stamp, b"<html>not the index</html>")

    report = fg.run_revisions(data, out, COMMIT, get, sleep=lambda _: None)
    assert report["web_archive"] == {
        "read": True,
        "saved": 225,
        "captures_not_the_index": 1,
    }
    assert report["status"] == "PASS" and report["copies_used"] == 225
    assert report["compared_days"] >= 200 and all(
        report["compared_days_by_year"].values()
    )
    # The day after each capture (99) was ignored: stamped after the copy was made.
    assert report["differing_days"] == 0
    # Run again: captures already on disk are not fetched again.
    before = len(asked)
    fg.run_revisions(data, out, COMMIT, get, sleep=lambda _: None)
    assert len(asked) == before + 2  # the list, and the one that is not the index

    # A web archive that cannot be read is reported; copies on disk still count.
    def down(url: str) -> bytes | None:
        raise RuntimeError("SYNTHETIC: blocked")

    report = fg.run_revisions(data, out, COMMIT, down)
    assert report["web_archive"]["read"] is False and report["status"] == "PASS"
    # A revised history is found, and no index value is written to the report.
    (data / "copies" / "2026-12-05-synthetic.csv").write_text(
        "date,value\n"
        + "".join(
            f"{d},63\n" for d in fg.days_between(date(2023, 1, 1), date(2023, 3, 1))
        ),
        encoding="utf-8",
    )
    report = fg.run_revisions(data, out, COMMIT, None)
    assert report["status"] == "REVISED" and report["differing_days"] == 60
    stored = (out / "fear-greed-revisions.json").read_text("utf-8")
    assert '"value"' not in stored and ": 63" not in stored


# ---- counts: go/no-go, no outcome ---------------------------------------------------


def test_the_checks_come_first_and_no_outcome_is_read_by_the_counts(tmp_path) -> None:
    values = monthly_fear(calm())
    data, out = tmp_path / "data", tmp_path / "out"
    folder = write_targets(tmp_path / "targets", pattern(2025, "sealed"))
    # Before the checks have run and reported, nothing starts.
    for stage in (fg.run_counts, fg.run_development, fg.run_sealed):
        with pytest.raises(fg.FearGreedError, match="publication report"):
            stage(data, out, folder, COMMIT)
    assert not out.exists() and values


def test_an_unfinished_publication_check_blocks_every_later_stage(tmp_path) -> None:
    data, out = tmp_path / "data", tmp_path / "out"
    folder = write_targets(tmp_path / "targets", pattern(2025, "sealed"))
    write_polls(data, polls_for(date(2026, 12, 21), 6))
    targets.write_json(
        out / "fear-greed-publication.json", fg.publication_report(data, COMMIT)
    )
    with pytest.raises(fg.FearGreedError, match="INCOMPLETE"):
        fg.run_counts(data, out, folder, COMMIT)
    write_polls(data, polls_for(date(2026, 12, 21), 7))
    targets.write_json(
        out / "fear-greed-publication.json", fg.publication_report(data, COMMIT)
    )
    with pytest.raises(fg.FearGreedError, match="history report"):
        fg.run_counts(data, out, folder, COMMIT)
    fg.run_history(data, out, COMMIT, lambda url: index_json(calm()))
    with pytest.raises(fg.FearGreedError, match="revisions report"):
        fg.run_counts(data, out, folder, COMMIT)


def test_go_needs_fifty_skipped_sealed_signals_from_six_spells(tmp_path) -> None:
    values = monthly_fear(calm())
    data, out = checked(tmp_path, values)
    trades = pattern(2025, "sealed")  # 60 shorts in fear, from 12 spells
    # Not counted: gold, a signal that was not entered, development signals.
    trades.append((signal("XAUUSDT", "SHORT", utc(2025, 3, 11, 12), "sealed"), "-1"))
    trades.append(
        (signal("BTCUSDT", "SHORT", utc(2025, 3, 12, 12), "sealed", "CANCELLED"), "0")
    )
    trades += pattern(2024, "development")
    # Before the outcome files exist, the counts still run: they need no outcome.
    folder = write_targets(tmp_path / "targets", trades)
    for name in (
        "signal-targets-v1-outcomes-sealed.json",
        "signal-targets-v1-outcomes-development.json",
        "signal-targets-sealed.json",
        "signal-targets-development.json",
    ):
        (folder / name).unlink()
    report = fg.run_counts(data, out, folder, COMMIT)
    assert report["status"] == "OK"
    assert report["rules"]["F1"] == {"skipped": 60, "spells": 12, "result": "GO"}
    assert report["rules"]["F2"] == {
        "skipped": 0,
        "spells": 0,
        "result": "UNDERPOWERED",
    }
    sealed = report["windows"]["sealed"]
    assert (
        sealed["triggered"],
        sealed["in_extreme_fear"],
        sealed["in_extreme_greed"],
    ) == (120, 60, 0)
    assert report["windows"]["development"]["rules"]["F1"]["skipped"] == 60
    words = (out / "fear-greed-counts.md").read_text("utf-8")
    assert "**Rule F1: GO.**" in words and "**Rule F2: UNDERPOWERED.**" in words
    assert "No result of any trade was read" in words

    def result(kept: Sequence[Trade], name: str) -> dict[str, Any]:
        where = write_targets(tmp_path / name, kept)
        return fg.run_counts(data, out, where, COMMIT)["rules"]["F1"]

    shorts = [t for t in pattern(2025, "sealed") if t[0].side == "SHORT"]
    # 50 from 10 spells is enough; 49 is not.
    assert result(shorts[:50], "t50") == {"skipped": 50, "spells": 10, "result": "GO"}
    assert result(shorts[:49], "t49")["result"] == "UNDERPOWERED"
    # 60 signals but all inside 5 spells: not enough separate cases.
    crowded = [
        (signal(s.coin, "SHORT", s.closed_at.replace(month=1 + i % 5), "sealed"), r)
        for i, (s, r) in enumerate(shorts)
    ]
    assert result(crowded, "t5") == {
        "skipped": 60,
        "spells": 5,
        "result": "UNDERPOWERED",
    }
    six = [
        (signal(s.coin, "SHORT", s.closed_at.replace(month=1 + i % 6), "sealed"), r)
        for i, (s, r) in enumerate(shorts)
    ]
    assert result(six, "t6") == {"skipped": 60, "spells": 6, "result": "GO"}
    # The targets study stopped for too few signals: this study stops too.
    stopped = fg.run_counts(
        data,
        out,
        write_targets(tmp_path / "stopped", trades, counts="UNDERPOWERED"),
        COMMIT,
    )
    assert stopped["status"] == "STOPPED"
    assert {r["result"] for r in stopped["rules"].values()} == {"UNDERPOWERED"}


def test_the_value_known_at_the_close_decides_and_missing_days_are_left_out(
    tmp_path,
) -> None:
    values = calm()
    values[date(2025, 3, 10)] = 10  # SYNTHETIC: one day of extreme fear
    values[date(2025, 5, 5)] = 90  # one of extreme greed
    del values[date(2025, 6, 1)]
    trades = [
        (
            signal("BTCUSDT", "SHORT", utc(2025, 3, 10, 0, 45), "sealed"),
            "1",
        ),  # still the 9th's value
        (signal("BTCUSDT", "SHORT", utc(2025, 3, 10, 1), "sealed"), "1"),  # fear
        (
            signal("ETHUSDT", "LONG", utc(2025, 3, 11, 0, 30), "sealed"),
            "1",
        ),  # fear (the 10th's)
        (
            signal("ETHUSDT", "LONG", utc(2025, 3, 11, 1), "sealed"),
            "1",
        ),  # the 11th: calm
        (signal("SOLUSDT", "LONG", utc(2025, 5, 5, 12), "sealed"), "1"),  # greed
        (signal("SOLUSDT", "SHORT", utc(2025, 6, 1, 12), "sealed"), "1"),  # no value
    ]
    folder = write_targets(tmp_path / "targets", trades)
    data, out = checked(tmp_path / "on-time", values)
    sealed = fg.run_counts(data, out, folder, COMMIT)["windows"]["sealed"]
    assert (
        sealed["in_extreme_fear"],
        sealed["in_extreme_greed"],
        sealed["left_out_no_value"],
    ) == (2, 1, 1)
    assert sealed["rules"]["F1"] == {
        "skipped": 2,
        "spells": 2,
    }  # the 01:00 short, the greed long
    assert sealed["rules"]["F2"] == {"skipped": 1, "spells": 1}  # the 00:30 long
    # The publication check failed: every signal uses the day before.
    data, out = checked(tmp_path / "late", values, late_on=3)
    report = fg.run_counts(data, out, folder, COMMIT)
    assert report["value_rule"] == "PREVIOUS_DAY"
    sealed = report["windows"]["sealed"]
    # Only the two closes on the 11th now see the 10th; the greed day is seen by nobody.
    assert (
        sealed["in_extreme_fear"],
        sealed["in_extreme_greed"],
        sealed["left_out_no_value"],
    ) == (2, 0, 0)
    assert (
        sealed["rules"]["F2"]["skipped"] == 2 and sealed["rules"]["F1"]["skipped"] == 0
    )


# ---- development gate and sealed test -----------------------------------------------


def run_all(
    tmp_path: Path, trades: Sequence[Trade], values: Mapping[date, int], **how: Any
) -> tuple[dict, dict, Path, Path, Path]:
    data, out = checked(tmp_path, values, **how)
    folder = write_targets(tmp_path / "targets", trades)
    fg.run_counts(data, out, folder, COMMIT)
    development = fg.run_development(data, out, folder, COMMIT)
    sealed = fg.run_sealed(data, out, folder, COMMIT)
    return development, sealed, data, out, folder


def test_a_rule_that_skips_the_losing_trades_helps_and_the_other_is_not_run(
    tmp_path,
) -> None:
    values = monthly_fear(calm())
    trades = pattern(2024, "development") + pattern(2025, "sealed")
    trades.append((signal("XAUUSDT", "SHORT", utc(2025, 3, 11, 12), "sealed"), "2"))
    development, sealed, data, out, folder = run_all(tmp_path, trades, values)
    assert development["rules"]["F1"]["result"] == "GO"
    assert development["rules"]["F1"]["kept_minus_skipped"] == "2.0000"
    assert development["rules"]["F2"] == {
        "result": "UNDERPOWERED",
        "note": "not run (count step)",
    }
    f1 = sealed["rules"]["F1"]
    assert f1["result"] == "HELPS" and all(f1["conditions"].values())
    assert (f1["kept"]["n"], f1["skipped"]["n"]) == (60, 60)  # gold is not in the test
    assert (f1["kept"]["average_r"], f1["skipped"]["average_r"]) == (
        "1.0000",
        "-1.0000",
    )
    assert (
        f1["bootstrap"]["lower_bound"] == "2.0000" and f1["bootstrap"]["months"] == 12
    )
    assert f1["bootstrap"]["resamples"] == 134_000  # 100 / (5 % / 67)
    assert f1["bootstrap_at_1_5x_costs"]["lower_bound"] == "2.0000"
    assert f1["spells_with_a_skipped_signal"] == 12
    assert f1["pooled_2022_2026"]["kept"]["n"] == 120
    assert (
        sealed["rules"]["F2"]["result"] == "UNDERPOWERED"
        and "kept" not in sealed["rules"]["F2"]
    )
    assert sealed["level"] == "5% / 67" and sealed["revisions"] == "PASS"
    assert sealed["xauusdt_shown_separately"]["all"] == {
        "n": 1,
        "average_r": "2.0000",
        "average_r_range": None,
        "win_percent": "100.0",
    }
    info = sealed["information"]
    assert (
        info["bands"]["0-25"]["short"]["n"] == 60
        and info["bands"]["46-54"]["long"]["n"] == 60
    )
    assert info["bands"]["75-100"]["all"] == {"n": 0}
    assert set(info["groups"]) == {"setup", "timeframe", "side", "coin", "year"}
    assert info["spells"] == {"fear": 12, "greed": 0}
    # F2 was not run: nothing of its own is computed from the sealed window.
    assert info["rules_split"] == ["F1"]
    assert set(info["groups"]["side"]["SHORT"]) == {"all", "F1"}
    assert set(sealed["xauusdt_shown_separately"]) == {"all", "F1"}
    assert "Not changed by this run" in sealed["ledger_note"]
    words = (out / "fear-greed-sealed.md").read_text("utf-8")
    assert words.index("## In plain words") < words.index("## Verdict per rule")
    assert "**HELPS: on unseen data" in words and "TOO LITTLE DATA (not run)" in words
    assert (
        "Gold (XAUUSDT), shown separately" in words
        and "Practice — not validated" in words
    )
    dev_words = (out / "fear-greed-development.md").read_text("utf-8")
    assert "This is not a verdict" in dev_words and "Nothing was simulated" in dev_words
    # Run again from the same inputs: the same report.
    assert fg.run_sealed(data, out, folder, COMMIT) == sealed


def test_a_help_on_a_history_that_cannot_be_shown_unchanged_changes_nothing(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(fg, "TRIALS", 1)  # fewer resamples; the level is tested above
    values = monthly_fear(calm())
    trades = pattern(2024, "development") + pattern(2025, "sealed")
    _, sealed, _, out, _ = run_all(tmp_path, trades, values, copies=False)
    assert sealed["revisions"] == "NOT_ESTABLISHED"
    assert sealed["rules"]["F1"]["result"] == "HELPS_ON_VENDOR_HISTORY"
    assert "this changes nothing yet (section 8)" in (
        out / "fear-greed-sealed.md"
    ).read_text("utf-8")


def test_the_development_gate_and_the_three_sealed_conditions(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(fg, "TRIALS", 1)
    values = monthly_fear(calm())
    # Development: the skipped trades were the better ones. The gate stops the rule.
    trades = pattern(2024, "development", fear_short="1", calm_long="-1") + pattern(
        2025, "sealed"
    )
    development, sealed, *_ = run_all(tmp_path / "gate", trades, values)
    assert development["rules"]["F1"]["result"] == "NO_EFFECT_SHOWN"
    assert sealed["rules"]["F1"]["result"] == "NO_EFFECT_SHOWN"
    assert (
        "kept" not in sealed["rules"]["F1"]
        and "sealed not read" in sealed["rules"]["F1"]["note"]
    )
    assert sealed["information"]["rules_split"] == []
    assert sealed["information"]["bands"]["0-25"]["short"]["n"] == 60
    # A point estimate of exactly zero does not pass the gate either.
    flat = pattern(2024, "development", fear_short="1", calm_long="1") + pattern(
        2025, "sealed"
    )
    assert (
        run_all(tmp_path / "flat", flat, values)[0]["rules"]["F1"]["result"]
        == "NO_EFFECT_SHOWN"
    )
    # Sealed: kept beat skipped, but the skipped trades made money: not a help.
    trades = pattern(2024, "development") + pattern(
        2025, "sealed", fear_short="0.5", calm_long="2"
    )
    f1 = run_all(tmp_path / "paid", trades, values)[1]["rules"]["F1"]
    assert f1["result"] == "NO_EFFECT_SHOWN"
    assert list(f1["conditions"].values()) == [True, True, False]
    # Skipped exactly at zero is allowed.
    trades = pattern(2024, "development") + pattern(
        2025, "sealed", fear_short="0", calm_long="2"
    )
    assert (
        run_all(tmp_path / "zero", trades, values)[1]["rules"]["F1"]["result"]
        == "HELPS"
    )
    # Sealed: no difference at all.
    trades = pattern(2024, "development") + pattern(
        2025, "sealed", fear_short="-1", calm_long="-1"
    )
    f1 = run_all(tmp_path / "same", trades, values)[1]["rules"]["F1"]
    assert (
        f1["result"] == "NO_EFFECT_SHOWN"
        and f1["conditions"]["lower bound of kept-minus-skipped above zero at 5% / 67"]
        is False
    )


def seen(side: str, month: int, r: str, value: int) -> fg.Seen:
    at = utc(2025, month, 15, 12)
    spell = ("fear", at.date()) if value <= 25 else None
    return fg.Seen(
        "BTCUSDT", "1h", "S1", side, at, (2025, month), value, spell, D(r), D(r)
    )


def test_the_bootstrap_keeps_months_together_and_too_few_months_cannot_pass() -> None:
    q = D("0.05")
    # SYNTHETIC: every month holds kept (+1) and skipped (-1): every resample is 2.
    rows = [
        seen(side, m, r, v)
        for m in range(1, 13)
        for side, r, v in (("LONG", "1", 50), ("SHORT", "-1", 10))
    ]
    found = fg.month_lower_bound(rows, "F1", q)
    assert found == {
        "lower_bound": "2.0000",
        "months": 12,
        "resamples": 20_000,
        "resamples_without_a_value": 0,
    }
    assert fg.month_lower_bound(rows, "F1", q) == found  # the same every run
    # All skipped signals in one month of twelve: about a third of the
    # resamples hold none. They count against the rule, so there is no bound.
    lonely = [seen("LONG", m, "1", 50) for m in range(1, 13)] + [
        seen("SHORT", 1, "-1", 10)
    ] * 60
    found = fg.month_lower_bound(lonely, "F1", q)
    assert (
        found["lower_bound"] is None
        and 6_000 < found["resamples_without_a_value"] < 8_000
    )
    # A rule that skips nothing here has no value at all.
    assert fg.month_lower_bound(rows, "F2", q)["lower_bound"] is None
    assert fg.month_lower_bound([], "F1", q)["months"] == 0
    assert fg.split(rows, "F2")["kept_minus_skipped"] is None
    # Months differ: the bound is below the plain estimate.
    mixed = [seen("LONG", m, "1", 50) for m in range(1, 13)] + [
        seen("SHORT", m, "-1" if m % 2 else "3", 10) for m in range(1, 13)
    ]
    assert fg.split(mixed, "F1")["kept_minus_skipped"] == "0.0000"
    assert D(fg.month_lower_bound(mixed, "F1", q)["lower_bound"]) < 0


def test_the_sealed_stage_needs_the_targets_freeze_and_its_own_unchanged_inputs(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(fg, "TRIALS", 1)
    values = monthly_fear(calm())
    trades = pattern(2024, "development") + pattern(2025, "sealed")
    data, out = checked(tmp_path, values)
    folder = write_targets(tmp_path / "targets", trades, freeze=False)
    with pytest.raises(fg.FearGreedError, match="counts report"):
        fg.run_development(data, out, folder, COMMIT)
    fg.run_counts(data, out, folder, COMMIT)
    with pytest.raises(fg.FearGreedError, match="development report"):
        fg.run_sealed(data, out, folder, COMMIT)
    fg.run_development(data, out, folder, COMMIT)
    with pytest.raises(fg.FearGreedError, match="freeze record does not exist"):
        fg.run_sealed(data, out, folder, COMMIT)
    write_targets(folder, trades)
    # The v1 results must be the file the targets study wrote.
    path = folder / "signal-targets-v1-outcomes-sealed.json"
    kept = path.read_bytes()
    path.write_bytes(kept.replace(b'"r": "-1"', b'"r": "-2"'))
    with pytest.raises(fg.FearGreedError, match="not the v1 results the targets study"):
        fg.run_sealed(data, out, folder, COMMIT)
    path.write_bytes(kept)
    (folder / "signal-targets-sealed.json").unlink()
    with pytest.raises(fg.FearGreedError, match="sealed report"):
        fg.run_sealed(data, out, folder, COMMIT)
    write_targets(folder, trades)
    # A check that changed after the counts (a new copy was added) stops the run.
    (data / "copies" / "2026-12-09-synthetic.csv").write_text(
        "date,value\n2025-01-01,50\n", encoding="utf-8"
    )
    fg.run_revisions(data, out, COMMIT, None)
    with pytest.raises(fg.FearGreedError, match="run the counts stage again"):
        fg.run_sealed(data, out, folder, COMMIT)
    # Another history file than the one the checks were made on is refused.
    (data / "fng-history.json").write_bytes(index_json(calm()))
    with pytest.raises(fg.FearGreedError, match="another history file"):
        fg.run_counts(data, out, folder, COMMIT)


# ---- section 8: our own record ------------------------------------------------------


def test_the_180_day_rule(tmp_path) -> None:
    history = {date(2027, 1, 1) + i * DAY: 40 + i % 20 for i in range(200)}

    def stored(days: int, wrong: int = 0) -> dict[date, int]:
        own = {day: history[day] for day in sorted(history)[:days]}
        for day in sorted(own)[:wrong]:
            own[day] += 1
        return own

    assert fg.own_record_check(stored(180), history)["status"] == "USABLE"
    assert fg.own_record_check(stored(179), history)["status"] == "NOT_YET"
    assert (
        fg.own_record_check(stored(200, wrong=2), history)["status"] == "USABLE"
    )  # 99.0 %
    found = fg.own_record_check(stored(200, wrong=3), history)
    assert (found["status"], found["days_matching"], found["matching_percent"]) == (
        "NOT_YET",
        197,
        "98.5",
    )
    # Our record is the value first seen on its own day; later looks do not replace it.
    day = utc(2027, 1, 1)
    looks = [
        {
            "fetched_at": (day + 5 * M).isoformat(),
            "latest_day": "2027-01-01",
            "value": 40,
        },
        {
            "fetched_at": (day + 9 * M).isoformat(),
            "latest_day": "2027-01-01",
            "value": 41,
        },
        {
            "fetched_at": (day + 2 * M).isoformat(),
            "latest_day": "2026-12-31",
            "value": 55,
        },  # seen a day late
        {"fetched_at": (day + 3 * M).isoformat(), "error": "SYNTHETIC"},
    ]
    assert fg.own_record(looks) == {date(2027, 1, 1): 40}
    data, out = tmp_path / "data", tmp_path / "out"
    write_polls(data, looks)
    (data / "own-record").mkdir()
    report = fg.run_own_record(data, out, COMMIT, lambda url: index_json(history))
    assert (report["status"], report["days_stored"], report["days_matching"]) == (
        "NOT_YET",
        1,
        1,
    )
    assert "**NOT_YET.**" in (out / "fear-greed-own-record.md").read_text("utf-8")


def test_no_order_path_key_or_ledger_write_and_nothing_is_simulated() -> None:
    text = (
        REPO / "apps/api/src/trading_platform_api/research/fear_greed.py"
    ).read_text("utf-8")
    low = text.lower().replace("allowlist secret", "")
    for word in (
        "api_key",
        "apikey",
        "secret",
        "x-mbx",
        "/order",
        "trial_ledger",
        "trial-ledger",
    ):
        assert word not in low, word
    # It reads the targets study's results; it calls no tracker, walker or candle reader.
    for word in (
        "rules.track",
        "st.walk",
        "coin_signals",
        "Archive(",
        "practice_signals",
    ):
        assert word not in text, word

"""futures-orderflow-full-v1 step 0: the four read-only diagnostic checks (#516).

Every file, book, trade, update id and recorder day here is SYNTHETIC and every
HTTP call is mocked: nothing reaches Binance or the vendor, and no figure is
real. The helpers come from the step 0 tests.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import test_orderflow0_516 as s0
from trading_platform_api.research import orderflow0_book as book
from trading_platform_api.research import orderflow0_diagnostics as diag
from trading_platform_api.research import orderflow0_jobs as jobs
from trading_platform_api.research import orderflow0_rules as rules
from trading_platform_api.research import orderflow0_sources as sources

COIN, DAY, START, COMMIT = s0.COIN, s0.DAY, s0.START, s0.COMMIT
MIN = 60_000


def run(fake: s0.Fake, root: Path, check: int, **more: Any) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    context = s0.context(fake, root)
    more.setdefault("coins", [COIN])
    more.setdefault("days", [DAY])
    return diag.run_check(
        check, root, COMMIT, http=context.http, vendor=context.vendor, floor=0, **more
    )


def written(root: Path, check: int) -> tuple[dict[str, Any], str]:
    stem = root / "report" / "diagnostics" / f"check{check}-{diag.NAMES[check]}"
    report = json.loads(stem.with_suffix(".json").read_text("utf-8"))
    return report, stem.with_suffix(".md").read_text("utf-8")


# ---- check 1: aggTrades against klines ------------------------------------------------

AGG_HEAD = "agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker"
KLINE_HEAD = (
    "open_time,open,high,low,close,volume,close_time,quote_volume,count,"
    "taker_buy_volume,taker_buy_quote_volume,ignore"
)


def agg_day(change: Mapping[int, list[tuple[Any, ...]]], unit: int = 1) -> str:
    """SYNTHETIC aggTrades: each minute one trade bought (size 2) and one sold
    (size 1), unless ``change`` gives the minute's rows as (offset ms, size,
    trades covered, skipped ids before, seller)."""
    lines, agg, raw = [AGG_HEAD], 0, 9000
    for minute in range(1440):
        rows = change.get(minute, [(0, "2", 1, 0, False), (5, "1", 1, 0, True)])
        for offset, size, covered, skipped, seller in rows:
            agg += 1
            first = raw + skipped + 1
            raw = first + covered - 1
            at = (START + minute * MIN + offset) * unit
            lines.append(f"{agg},100.5,{size},{first},{raw},{at},{str(seller).lower()}")
    return "\n".join(lines) + "\n"


def kline_day(change: Mapping[int, tuple[int, str, str] | None], unit: int = 1) -> str:
    """SYNTHETIC klines: 2 trades, volume 3, taker buy 2 a minute, unless
    ``change`` gives (count, volume, taker buy) or None for no row."""
    lines = [KLINE_HEAD]
    for minute in range(1440):
        found = change.get(minute, (2, "3", "2"))
        if found is None:
            continue
        count, volume, buy = found
        at = (START + minute * MIN) * unit
        lines.append(
            f"{at},100,101,100,100,{volume},{at + 59_999 * unit},300,{count},{buy},200,0"
        )
    return "\n".join(lines) + "\n"


def archive_files(fake: s0.Fake, agg: str, kline: str, day: date = DAY) -> None:
    fake.files[sources.archive_name("aggTrades", COIN, day)] = s0.zipped(agg)
    fake.files[sources.archive_name("klines", COIN, day)] = s0.zipped(kline)


def test_check_1_a_clean_day_matches_in_every_minute(tmp_path: Path) -> None:
    fake = s0.Fake()
    archive_files(fake, agg_day({}), kline_day({}))
    (day,) = run(fake, tmp_path, 1)["days"]
    assert (day["status"], day["exact"], day["exact_share"]) == ("OK", 1440, "100.00%")
    assert day["patterns"] == {} and day["mismatches"] == []
    assert day["timestamp_units"] == {"aggTrades": {"ms": 2880}, "klines": {"ms": 1440}}
    assert day["day_totals"] == {
        "kline_trades": 2880,
        "covered_trades": 2880,
        "kline_volume": "4320",
        "covered_volume": "4320",
        "kline_taker_buy": "2880",
        "covered_taker_buy": "2880",
        "equal": True,
    }
    assert day["aggtrades"]["first_and_last_trade_id"] == (9001, 11880)
    assert day["aggtrades"]["rows_exactly_on_a_minute"] == 1440
    assert day["klines"]["rows_not_on_a_whole_minute"] == 0
    # Step 0's own reader on the same files agrees with it.
    assert day["step0_reading"]["minutes_within_tolerance"] == 1440
    report, words = written(tmp_path, 1)
    assert report["check"] == 1 and report["code_commit"] == COMMIT
    assert words.index("## In plain words") < words.index(f"## {COIN} {DAY}")
    assert "**1,440 of 1,440 minutes (100.00%) match exactly**" in words
    assert "Every timestamp in both files is in milliseconds" in words


def test_check_1_names_the_pattern_of_every_mismatch(tmp_path: Path) -> None:
    fake = s0.Fake()
    agg = agg_day(
        {
            # The sold trade of minute 10 is stamped in minute 11's first ms.
            10: [(0, "2", 1, 0, False), (MIN, "1", 1, 0, True)],
            # One row covering three trades: counted as three.
            20: [(0, "2", 3, 0, False), (5, "1", 1, 0, True)],
            # Five trade ids skipped between the rows; the kline has them.
            30: [(0, "2", 1, 0, False), (5, "1", 1, 5, True)],
            # The last millisecond of a minute still belongs to that minute.
            70: [(0, "2", 1, 0, False), (MIN - 1, "1", 1, 0, True)],
        }
    )
    kline = kline_day(
        {
            20: (4, "3", "2"),
            30: (7, "8", "4"),
            40: (3, "3.5", "2"),  # one more trade, no id skipped
            45: (1, "2", "2"),  # one trade fewer
            50: (2, "3", "1.5"),  # only the taker-buy part differs
            55: (2, "3.25", "2"),  # only the volume differs
            60: None,
        }
    )
    archive_files(fake, agg, kline)
    (day,) = run(fake, tmp_path, 1)["days"]
    found = {m["minute"]: m["pattern"] for m in day["mismatches"]}
    assert found == {
        "00:10": "EDGE_OF_MINUTE",
        "00:11": "EDGE_OF_MINUTE",
        "00:30": "MISSING_IDS",
        "00:40": "KLINE_HAS_MORE_TRADES",
        "00:45": "AGGTRADES_HAS_MORE_TRADES",
        "00:50": "TAKER_SIDE_ONLY",
        "00:55": "VOLUME_ONLY",
        "01:00": "NO_KLINE",
    }
    assert day["exact"] == 1440 - 8 and day["patterns"]["EDGE_OF_MINUTE"] == 2
    edge = next(m for m in day["mismatches"] if m["minute"] == "00:10")
    assert (edge["kline_trades"], edge["covered_trades"]) == (2, 1)
    assert (edge["kline_taker_sell"], edge["covered_taker_sell"]) == ("1", "0")
    skipped = next(m for m in day["mismatches"] if m["minute"] == "00:30")
    assert (
        skipped["kline_trades"],
        skipped["covered_trades"],
        skipped["skipped_trade_ids"],
    ) == (7, 2, 5)
    assert day["aggtrades"]["skipped_trade_ids"] == 5
    assert day["aggtrades"]["rows_in_a_minutes_last_millisecond"] == 1
    assert day["day_totals"]["equal"] is False
    assert day["kline_volume_never_smaller"] is False  # minute 45: the kline is smaller
    _, words = written(tmp_path, 1)
    assert (
        "2 mismatching minutes: the difference is cancelled exactly by the minute beside it"
        in words
    )
    assert "| 00:30 | MISSING_IDS | 7 | 2 | 5 |" in words
    assert "## What each pattern means" in words


def test_check_1_finds_a_file_in_microseconds_and_still_aligns_it(
    tmp_path: Path,
) -> None:
    fake = s0.Fake()
    archive_files(fake, agg_day({}, unit=1000), kline_day({}, unit=1000))
    (day,) = run(fake, tmp_path, 1)["days"]
    assert day["timestamp_units"] == {"aggTrades": {"us": 2880}, "klines": {"us": 1440}}
    assert day["exact"] == 1440  # after converting, every minute matches
    # Step 0 reads milliseconds: on these files its own reader stops.
    assert "a minute outside the day" in day["step0_reading"]["stopped"]
    _, words = written(tmp_path, 1)
    assert "**Timestamp units found: us.**" in words
    assert diag.time_unit(START // 1000) == "s" and diag.time_unit(START) == "ms"
    assert (
        diag.time_unit(START * 1000) == "us" and diag.time_unit(START * 10**6) == "ns"
    )
    assert diag.to_ms(START * 1000 + 999, "us") == START
    # Only the trades in microseconds: step 0 would put every row outside the day.
    archive_files(fake, agg_day({}, unit=1000), kline_day({}))
    (day,) = run(fake, tmp_path / "mixed", 1)["days"]
    assert day["exact"] == 1440 and day["step0_reading"]["rows_outside_the_day"] == 2880
    assert day["step0_reading"]["minutes_within_tolerance"] == 0


def test_check_1_a_missing_file_is_said_not_guessed(tmp_path: Path) -> None:
    fake = s0.Fake()
    fake.files[sources.archive_name("klines", COIN, DAY)] = 404
    (day,) = run(fake, tmp_path, 1)["days"]
    assert day == {"coin": COIN, "day": str(DAY), "status": "NOT_AVAILABLE klines"}
    assert "nothing is concluded" in written(tmp_path, 1)[1]


# ---- source B hours ---------------------------------------------------------------------


def set_hour(
    fake: s0.Fake, hour: int, rows: list[tuple[Any, ...]], day: date = DAY
) -> None:
    name = sources.vendor_name("orderbook", COIN, day, hour)
    fake.files[name] = s0.parquet(rows, s0.BOOK_TYPES)


def with_time(row: tuple[Any, ...], at: int) -> tuple[Any, ...]:
    return (at * 10**6 + 3, at, at, *row[3:])


# ---- check 2: backward files ----------------------------------------------------------


def test_check_2_lists_every_backward_step_with_its_row_and_ids(tmp_path: Path) -> None:
    fake = s0.Fake()
    # Hour 3: the fourth update is stamped 500 ms before the third; ids in order.
    rows = s0.book_hour(3)
    third, fourth = rows[12], rows[13]  # 10 checkpoint rows, then the updates
    rows[13] = with_time(fourth, third[1] - 500)
    set_hour(fake, 3, rows)
    # Hour 5: an exchange snapshot stamped before the update above it.
    rows = s0.book_hour(5)
    at = rows[11][1] - 2_000
    snapshot = [
        (
            at * 10**6 + 7,
            at,
            at,
            COIN,
            "snapshot",
            None,
            1502,
            None,
            1502,
            side,
            price,
            "10",
            None,
        )
        for side, price in (("bid", "99.6"), ("ask", "101.4"))
    ]
    set_hour(fake, 5, rows[:12] + snapshot + rows[12:])
    (day,) = run(fake, tmp_path, 2)["days"]
    assert day["backward_files"] == 1
    assert [f["hour"] for f in day["files"] if f["backward_by_step0_rule"]] == [3]
    counted, other = day["steps"]
    assert counted == {
        "coin": COIN,
        "day": str(DAY),
        "hour": 3,
        "file": "binance_futures/2025-07-01/03/BTCUSDT_orderbook.parquet",
        "message_number": 4,
        "row": 13,
        "rows_in_file": 17,
        "message_type": "update",
        "type_before": "update",
        "event_time_before": "2025-07-01 03:20:00.001",
        "event_time_after": "2025-07-01 03:19:59.501",
        "step_back_ms": 500,
        "counted_by_step0": True,
        "update_before_final_id": 1303,
        "first_id": 1304,
        "final_id": 1304,
        "previous_final_id": 1303,
        "ids_in_order": True,
        "chains_to_the_update_before": True,
    }
    assert (other["hour"], other["message_type"], other["type_before"]) == (
        5,
        "exchange snapshot",
        "update",
    )
    assert (other["step_back_ms"], other["counted_by_step0"], other["row"]) == (
        2_000,
        False,
        12,
    )
    assert day["files"][5]["backward_steps_involving_a_snapshot"] == 1
    # Step 0's own count on the same SYNTHETIC files is the same.
    theirs = jobs.run_book(
        s0.context(fake, tmp_path).vendor, tmp_path, COIN, DAY, lambda *_: None
    )
    assert theirs.backward_files == day["backward_files"] == 1
    _, words = written(tmp_path, 2)
    assert "**1 hourly files are backward by step 0's rule**" in words
    assert "By date: 2025-07-01 (1 files)." in words
    assert "smallest 500 ms, middle 500 ms, largest 500 ms" in words
    assert "In 1 of 1 steps the update ids are still in order" in words
    assert (
        "| BTCUSDT 2025-07-01 | 03 | 13 | 17 | update | update | 2025-07-01 03:20:00.001 |"
        in words
    )


def test_check_2_ids_out_of_order_and_a_clean_day(tmp_path: Path) -> None:
    fake = s0.Fake()
    assert run(fake, tmp_path / "clean", 2)["days"][0]["steps"] == []
    assert "**0 hourly files are backward" in written(tmp_path / "clean", 2)[1]
    # Two updates swapped in the file: the time and the ids both step back.
    rows = s0.book_hour(7)
    rows[12], rows[13] = rows[13], rows[12]
    set_hour(fake, 7, rows)
    (step,) = [
        s
        for s in run(fake, tmp_path / "swapped", 2)["days"][0]["steps"]
        if s["counted_by_step0"]
    ]
    assert (step["ids_in_order"], step["chains_to_the_update_before"]) == (False, False)
    assert step["step_back_ms"] == 600_000


# ---- check 3: when the book is known --------------------------------------------------


def test_check_3_a_book_that_continues_across_files_is_not_dropped(
    tmp_path: Path,
) -> None:
    fake = s0.Fake()
    (day,) = run(fake, tmp_path, 3)["days"]
    theirs = jobs.run_book(
        s0.context(fake, tmp_path).vendor, tmp_path, COIN, DAY, lambda *_: None
    )
    assert (
        day["known_seconds_step0"] == theirs.known_seconds
    )  # step 0's reader, exactly
    assert day["known_seconds_if_carried"] == day["known_seconds_step0"] >= 86_398
    hours = day["hours"]
    assert [h["book_known_before_the_file"] for h in hours] == [False] + [True] * 23
    assert not any(h["dropped_at_the_file_boundary"] for h in hours)
    assert not any(h["first_snapshot_replaced_a_known_book"] for h in hours)
    assert [h["first_update_follows_the_file_before"] for h in hours] == [None] + [
        True
    ] * 23
    first = hours[4]["snapshots"][0]
    assert first == {
        "kind": "checkpoint snapshot",
        "at": "2025-07-01 04:00:00.000",
        "second_of_hour": 0.0,
        "bid_levels": 5,
        "ask_levels": 5,
        "book_known_before": True,
        "continues_the_book": True,
        "id_minus_the_books_id": 0,
        "next_update": "CHAINS",
        "book_known_after_next_update": True,
    }
    assert hours[4]["losses"] == [] and hours[4]["first_known_second_step0"] == 0
    assert hours[4]["known_seconds_step0"] == 3600


def stale_checkpoints(fake: s0.Fake) -> None:
    """SYNTHETIC: from hour 1 on, each hourly checkpoint carries an update id
    50 behind the book, while the updates still follow one another across the
    file boundary."""
    for hour in range(1, 24):
        rows = s0.book_hour(hour)
        base = hour * 100 + 1000
        rows[:10] = [(*r[:6], base - 50, r[7], base - 50, *r[9:]) for r in rows[:10]]
        set_hour(fake, hour, rows)


def test_check_3_shows_a_reader_that_drops_the_book_at_each_file_boundary(
    tmp_path: Path,
) -> None:
    fake = s0.Fake()
    stale_checkpoints(fake)
    (day,) = run(fake, tmp_path, 3)["days"]
    theirs = jobs.run_book(
        s0.context(fake, tmp_path).vendor, tmp_path, COIN, DAY, lambda *_: None
    )
    assert day["known_seconds_step0"] == theirs.known_seconds == 3600  # hour 0 only
    assert day["known_seconds_if_carried"] >= 86_398
    hours = day["hours"]
    # Hour 1 begins with the book known and loses it; later hours begin without it.
    assert (
        hours[1]["book_known_before_the_file"]
        and hours[1]["dropped_at_the_file_boundary"]
    )
    assert hours[1]["first_snapshot_replaced_a_known_book"]
    first = hours[1]["snapshots"][0]
    assert (first["continues_the_book"], first["id_minus_the_books_id"]) == (False, -50)
    assert (first["next_update"], first["book_known_after_next_update"]) == (
        "GAP",
        False,
    )
    assert [x["reason"] for x in hours[1]["losses"]] == [
        "SNAPSHOT_NOT_CONTINUOUS",
        "SEQUENCE_GAP",
    ]
    assert hours[1]["losses"][1]["message_type"] == "update"
    assert (hours[1]["known_seconds_step0"], hours[1]["known_seconds_if_carried"]) == (
        0,
        3600,
    )
    assert hours[1]["first_known_second_step0"] is None
    assert hours[1]["first_known_second_if_carried"] == 0
    assert (
        not hours[2]["book_known_before_the_file"]
        and not hours[2]["dropped_at_the_file_boundary"]
    )
    # The updates themselves never broke: each file's first follows the last of the one before.
    assert all(h["first_update_follows_the_file_before"] for h in hours[1:])
    assert {g["reason"] for g in day["gaps_step0"]} == {
        "SNAPSHOT_NOT_CONTINUOUS",
        "SEQUENCE_GAP",
    }
    _, words = written(tmp_path, 3)
    assert (
        "knows the book for 4.17% of the time" in words
        and "it would be 100.00%" in words
    )
    assert "**lost the book at the file boundary in 1**" in words
    assert (
        "follows directly from the last update of the file before in 23 of 23 files"
        in words
    )
    assert "next update GAP" in words


def test_check_3_an_exchange_snapshot_inside_the_hour_and_a_missing_file(
    tmp_path: Path,
) -> None:
    fake = s0.Fake()
    stale_checkpoints(fake)
    # Hour 2: the exchange's own snapshot at minute 42, and the update after it chains.
    rows = s0.book_hour(2)
    rows[:10] = [(*r[:6], 1150, r[7], 1150, *r[9:]) for r in rows[:10]]
    at = START + 2 * book.HOUR_MS + 42 * MIN
    snapshot = [
        (
            at * 10**6 + 7,
            at,
            at,
            COIN,
            "snapshot",
            None,
            1205,
            None,
            1205,
            side,
            price,
            "10",
            None,
        )
        for side, price in (
            *((("bid", p)) for p in s0.BIDS),
            *((("ask", p)) for p in s0.ASKS),
        )
    ]
    set_hour(fake, 2, rows[:15] + snapshot + rows[15:])
    fake.files[sources.vendor_name("orderbook", COIN, DAY, 9)] = 404
    (day,) = run(fake, tmp_path, 3)["days"]
    two = day["hours"][2]
    assert [s["kind"] for s in two["snapshots"]] == [
        "checkpoint snapshot",
        "exchange snapshot",
    ]
    exchange = two["snapshots"][1]
    assert (exchange["second_of_hour"], exchange["book_known_before"]) == (
        2520.0,
        False,
    )
    assert (exchange["next_update"], exchange["book_known_after_next_update"]) == (
        "CHAINS",
        True,
    )
    # Known from minute 42 to the end of the hour, by step 0's reader.
    assert (
        two["first_known_second_step0"] == 2520 and two["known_seconds_step0"] == 1080
    )
    assert (
        day["hours"][9]["status"] == "NOT_AVAILABLE"
        and day["hours"][9]["snapshots"] == []
    )
    assert day["hours"][10]["first_update_follows_the_file_before"] is None
    assert "09 (NOT_AVAILABLE)" in written(tmp_path, 3)[1]


# ---- check 4: source B against our recorder at the same update id ---------------------

REC_DAY, REC_START = s0.REC_DAY, s0.REC_START
REC_BIDS = {str(Decimal("100") - i * Decimal("0.1")): "1" for i in range(12)}
REC_ASKS = {str(Decimal("100.1") + i * Decimal("0.1")): "1" for i in range(12)}


def id_hours(fake: s0.Fake, bids: Mapping[str, str] = REC_BIDS, shift: int = 0) -> None:
    """SYNTHETIC source B day whose update ids are the SYNTHETIC recorder's:
    one update every 10 minutes, ids 11, 12, ... (plus ``shift``)."""
    last = 10 + shift
    for hour in range(24):
        at = REC_START + hour * book.HOUR_MS
        rows: list[tuple[Any, ...]] = [
            (
                at * 10**6,
                at,
                None,
                COIN,
                "snapshot",
                None,
                last,
                None,
                last,
                side,
                price,
                size,
                None,
            )
            for side, levels in (("bid", bids), ("ask", REC_ASKS))
            for price, size in levels.items()
        ]
        for i in range(6):
            moment = at + 10 * MIN * i
            rows.append(
                (
                    moment * 10**6 + 3,
                    moment,
                    moment,
                    COIN,
                    "update",
                    last + 1,
                    last + 1,
                    last,
                    None,
                )
                + (None, "0", "0", None)
            )
            last += 1
        set_hour(fake, hour, rows, REC_DAY)


def run4(fake: s0.Fake, root: Path, archive: Path, **more: Any) -> dict[str, Any]:
    return run(fake, root, 4, archive=archive, days=[REC_DAY], **more)["days"][0]


def test_check_4_two_books_identical_at_the_same_update_id(tmp_path: Path) -> None:
    archive = s0.recorder_archive(tmp_path / "rec")
    before = s0.files_of(archive)
    fake = s0.Fake()
    id_hours(fake)
    day = run4(fake, tmp_path / "data", archive)
    assert (day["recorder_states"], day["source_b_states"]) == (
        144,
        145,
    )  # B: and its first snapshot
    assert day["same_update_id"] == day["compared"] == 144
    for name in ("best", "top10 bid", "top10 ask", "band bid sum", "band ask sum"):
        assert day["identical"][name] == {
            "equal": 144,
            "compared": 144,
            "share": "100.00%",
        }, name
    assert day["size_differences"]["top10 bid sum"]["median_difference"] == "0"
    assert day["examples"] == []
    assert s0.files_of(archive) == before  # the recorder archive is only read
    _, words = written(tmp_path / "data", 4)
    assert (
        "**best 10 bid levels identical (every price and size): 144 of 144 (100.00%).**"
        in words
    )
    assert "stood at the same exchange update id 144 times" in words
    # At most one comparison per --every-ms of event time.
    assert (
        run4(fake, tmp_path / "hourly", archive, every_ms=book.HOUR_MS)["compared"]
        == 24
    )


def test_check_4_a_real_difference_is_shown_level_by_level(tmp_path: Path) -> None:
    archive = s0.recorder_archive(tmp_path / "rec")
    fake = s0.Fake()
    id_hours(fake, bids=REC_BIDS | {"99.8": "3"})  # SYNTHETIC: one size differs
    day = run4(fake, tmp_path / "data", archive)
    assert day["identical"]["best"]["share"] == "100.00%"
    assert day["identical"]["top10 bid"] == {
        "equal": 0,
        "compared": 144,
        "share": "0.00%",
    }
    assert day["identical"]["top10 ask"]["equal"] == 144
    assert (
        day["identical"]["band bid sum"]["equal"] == 0
        and day["identical"]["band ask sum"]["equal"] == 144
    )
    assert len(day["examples"]) == 20
    assert day["examples"][0] == {
        "update_id": 11,
        "recorder_event_time": "2026-12-10 00:00:00.000",
        "source_b_event_time": "2026-12-10 00:00:00.000",
        "best_equal": True,
        "top10 bid": {
            "level": 3,
            "recorder": ["99.8", "1"],
            "source_b": ["99.8", "3"],
            "kind": "same price, other size",
        },
    }
    # Step 0's size measure on the same pairs: 12 against 10, a 20 % difference.
    assert day["size_differences"]["top10 bid sum"]["median_difference"] == "0.2"
    assert (
        f"| {COIN} | {REC_DAY} | top10 bid sum | 144 | 20% | 0% |"
        in written(tmp_path / "data", 4)[1]
    )
    assert "## First differences found" in written(tmp_path / "data", 4)[1]


def test_check_4_ids_that_never_coincide_are_said_plainly(tmp_path: Path) -> None:
    archive = s0.recorder_archive(tmp_path / "rec")
    fake = s0.Fake()
    id_hours(fake, shift=5_000)
    day = run4(fake, tmp_path / "data", archive)
    assert (day["same_update_id"], day["compared"]) == (0, 0)
    assert day["recorder_states"] == 144 and day["source_b_states"] == 145
    _, words = written(tmp_path / "data", 4)
    assert "**The two books never stood at the same exchange update id**" in words
    assert "nothing is concluded about source B's book" in words


# ---- days, files and the command -------------------------------------------------------


def test_days_come_from_step_0s_results_and_nothing_of_step_0_is_changed(
    tmp_path: Path,
) -> None:
    root = tmp_path / "data"
    sample = rules.sample_days(COIN)
    failing = {
        "minutes": 1440,
        "volume_agrees": 1400,
        "price_inside": 1440,
        "passes": False,
    }
    for n, day in enumerate(sample[:4]):
        s0.stored(
            root, "A", COIN, day, **({"agg_kline": failing} if n in (1, 2, 3) else {})
        )
        s0.stored(
            root,
            "B",
            COIN,
            day,
            backward_files=24 if n == 2 else 0,
            known_seconds=26_000 if n else 86_400,
        )
    s0.stored(root, "D", COIN, s0.REC_DAY)
    (root / "report").mkdir()
    (root / "report" / "step0-synthetic.md").write_text(
        "SYNTHETIC step 0 report", "utf-8"
    )
    assert diag.affected_days(1, root, COIN) == sample[1:4]
    assert diag.affected_days(2, root, COIN) == [sample[2]]
    assert diag.affected_days(3, root, COIN) == sample[1:4]
    assert diag.affected_days(4, root, COIN) == [s0.REC_DAY]
    assert diag.choose_days(1, root, COIN, [], 2) == (
        sample[1:3],
        "the first 2 of 3 days step 0 points to",
    )
    assert diag.choose_days(1, root, COIN, [DAY], 2) == ([DAY], "given with --days")
    with pytest.raises(rules.Step0Error, match="NO_AFFECTED_DAY"):
        diag.choose_days(2, root, "ETHUSDT", [], 5)
    before = s0.files_of(root)
    fake = s0.Fake()
    report = run(fake, root, 1, days=[])  # the days step 0 points to, at most 2
    assert report["chosen"] == {
        COIN: ([str(d) for d in sample[1:3]], "the first 2 of 3 days step 0 points to")
    }
    assert [d["day"] for d in report["days"]] == [str(d) for d in sample[1:3]]
    run(fake, root, 2, days=[])
    run(fake, root, 3, days=[], max_days=1)
    after = s0.files_of(root)
    new = {name for name in after if name not in before}
    assert new == {
        str(Path("report") / "diagnostics" / f"check{n}-{diag.NAMES[n]}{end}")
        for n in (1, 2, 3)
        for end in (".json", ".md")
    }
    assert {name: after[name] for name in before} == before  # no step 0 file touched
    assert not list((root / "tmp").rglob("*.*"))  # no raw file left behind
    assert not (root / "manifest").exists()


def command(monkeypatch: Any, fake: s0.Fake, *argv: str) -> int:
    from trading_platform_api.research import __main__ as cli

    monkeypatch.chdir(s0.REPO)
    monkeypatch.setattr(diag, "code_commit", lambda git: COMMIT)
    monkeypatch.setattr(sources.Http, "__init__", s0._http_init(fake))
    args = cli._parser().parse_args(["orderflow-step0-diagnostics", *argv])
    return diag.run_command(args)


def test_the_command_runs_one_check_and_refuses_what_it_cannot_do(
    monkeypatch: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake, data = s0.Fake(), tmp_path / "data"
    env = ["--data", str(data), "--env-file", str(tmp_path / ".env")]
    assert command(monkeypatch, fake, "--check", "2", *env) == 2
    assert "NO_AFFECTED_DAY" in capsys.readouterr().err and fake.requests == []
    assert command(monkeypatch, fake, "--check", "2", "--days", "1 July", *env) == 2
    assert "YYYY-MM-DD" in capsys.readouterr().err
    assert command(monkeypatch, fake, "--check", "1", "--coins", "PEPEUSDT", *env) == 2
    assert (
        command(monkeypatch, fake, "--check", "4", "--days", str(s0.REC_DAY), *env) == 2
    )
    assert "raw archive" in capsys.readouterr().err
    inside = ["--recorder-archive", str(data / "rec")]
    (data / "rec").mkdir(parents=True)
    assert (
        command(
            monkeypatch, fake, "--check", "4", "--days", str(s0.REC_DAY), *inside, *env
        )
        == 2
    )
    assert "separate" in capsys.readouterr().err
    done = command(
        monkeypatch, fake, "--check", "2", "--coins", COIN, "--days", str(DAY), *env
    )
    out = capsys.readouterr().out
    assert done == 0 and "check 2: BTCUSDT 2025-07-01" in out
    assert "wrote report/diagnostics/check2-backward-files.md and .json" in out
    assert s0.KEY not in out
    archive = s0.recorder_archive(tmp_path / "rec")
    id_hours(fake)
    four = [
        "--check",
        "4",
        "--coins",
        COIN,
        "--days",
        str(s0.REC_DAY),
        "--recorder-archive",
        str(archive),
    ]
    assert command(monkeypatch, fake, *four, *env) == 0
    assert "144 of 144 (100.00%)" in capsys.readouterr().out


def test_the_diagnostics_compute_no_outcome_and_write_no_step_0_file() -> None:
    source = Path(diag.__file__ or "").read_text("utf-8")
    for name in ("def pnl", "equity", "sharpe", "z_score", "bootstrap(", "/fapi/"):
        assert name not in source.lower(), name
    # It never writes a step 0 result, manifest or report, and changes no rule.
    for name in (
        "append_manifest",
        "result_path",
        "write_report",
        "_finish(",
        "run_days",
        "T[",
    ):
        if name == "T[":
            assert source.count("T[") == 1  # read once, to show step 0's own tolerance
            continue
        assert name not in source, name

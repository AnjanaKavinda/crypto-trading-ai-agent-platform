"""Focused tests for futures-crowded-positioning-v1 step 1 (universe, counts).

Every symbol, volume, funding rate, file, listing and checksum here is
SYNTHETIC: invented values served from memory, not Binance data.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from trading_platform_api.research import crowded_positioning as cp

D = Decimal
HOUR = 3_600_000


def ms(day: date, hour: int = 0) -> int:
    return (
        int(datetime(day.year, day.month, day.day, hour, tzinfo=UTC).timestamp()) * 1000
    )


def zipped(rows: list[list[object]], header: str | None = None) -> bytes:
    body = "".join(",".join(str(cell) for cell in row) + "\n" for row in rows)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("data.csv", (header + "\n" if header else "") + body)
    return buffer.getvalue()


class FakeArchive:
    """A synthetic in-memory copy of the archive and its listing."""

    def __init__(self, page: int = 1000) -> None:
        self.files: dict[str, bytes] = {}
        self.page = page
        self.requested: list[str] = []

    def add(
        self, path: str, rows: list[list[object]], header: str | None = None
    ) -> None:
        self.files[path] = zipped(rows, header)

    def fetch(self, url: str) -> bytes | None:
        self.requested.append(url)
        if url.startswith(cp.LISTING):
            return self._listing(parse_qs(urlsplit(url).query))
        path = url.removeprefix(cp.ARCHIVE + "/")
        if path.endswith(".CHECKSUM"):
            body = self.files.get(path.removesuffix(".CHECKSUM"))
            return None if body is None else hashlib.sha256(body).hexdigest().encode()
        return self.files.get(path)

    def _listing(self, query: dict[str, list[str]]) -> bytes:
        prefix = query["prefix"][0]
        marker = query.get("marker", [""])[0]
        entries: set[tuple[str, bool]] = set()
        for path in self.files:
            for key in (path, path + ".CHECKSUM"):
                full = f"{cp.LISTING_PREFIX}/{key}"
                if not full.startswith(prefix):
                    continue
                rest = full[len(prefix) :]
                if "/" in rest:
                    entries.add((prefix + rest.split("/")[0] + "/", True))
                else:
                    entries.add((full, False))
        ordered = sorted(entry for entry in entries if entry[0] > marker)
        shown, more = ordered[: self.page], len(ordered) > self.page
        xml = f"<ListBucketResult><Prefix>{prefix}</Prefix>"
        if more:
            xml += f"<NextMarker>{shown[-1][0]}</NextMarker>"
        xml += f"<IsTruncated>{'true' if more else 'false'}</IsTruncated>"
        for name, folder in shown:
            xml += (
                f"<CommonPrefixes><Prefix>{name}</Prefix></CommonPrefixes>"
                if folder
                else f"<Contents><Key>{name}</Key></Contents>"
            )
        return (xml + "</ListBucketResult>").encode()


# ---- part 1: the universe ---------------------------------------------------


def kline(day: date, quote: str = "0", hour: int = 0) -> list[object]:
    return [ms(day, hour), 1, 1, 1, 1, 1, ms(day, hour) + HOUR - 1, quote, 1, 1, 1, 0]


def december(archive: FakeArchive, symbol: str, quote: int, first: int = 1) -> None:
    archive.add(
        f"klines/{symbol}/1d/{symbol}-1d-2020-12.zip",
        [kline(date(2020, 12, d), str(quote)) for d in range(first, 32)],
    )


def coin_data(
    archive: FakeArchive, symbol: str, last: str = "2026-11", skip: str = ""
) -> None:
    """First files from 2020-11 and a last file; a 2024+ file holds bytes that
    cannot be opened, so a test fails if step 1 ever reads it."""
    for name, (folder, file) in cp.DATASETS.items():
        if name == skip:
            continue
        base = f"{folder}/{file}"
        row = (
            [ms(date(2020, 11, 3)), 8, "0.0001"]
            if name == "funding"
            else kline(date(2020, 11, 3))
        )
        archive.add(base.format(s=symbol, m="2020-11"), [row])
        if last >= cp.HOLDOUT_MONTH:
            archive.files[base.format(s=symbol, m=last)] = b"SYNTHETIC HOLDOUT FILE"
        else:
            end = date(int(last[:4]), int(last[5:]), 20)
            ending = [ms(end), 8, "0.0001"] if name == "funding" else kline(end)
            archive.add(base.format(s=symbol, m=last), [ending])


def universe_archive(page: int = 1000) -> FakeArchive:
    archive = FakeArchive(page)
    for index in range(22):  # C00USDT has the highest volume
        symbol = f"C{index:02d}USDT"
        december(archive, symbol, 1000 - index)
        if index < 20:
            coin_data(archive, symbol)
    december(archive, "DEFIUSDT", 10**9)  # an index contract: excluded
    december(archive, "LATEUSDT", 10**9, first=5)  # listed after 2020-12-01
    december(archive, "BTCUSDT_210326", 10**9)  # a dated delivery contract
    december(archive, "C00BUSD", 10**9)  # not USDT-margined
    archive.add("klines/NEWUSDT/1d/NEWUSDT-1d-2021-06.zip", [kline(date(2021, 6, 1))])
    return archive


def test_universe_ranks_december_2020_volume_and_keeps_the_rule() -> None:
    archive = universe_archive(page=7)  # small pages: the listing is paged
    report = cp.build_universe(archive.fetch)
    assert [coin["symbol"] for coin in report["universe"]] == [
        f"C{index:02d}USDT" for index in range(20)
    ]
    first = report["universe"][0]
    assert first["quote_volume_2020_12"] == "31000" and first["days_2020_12"] == 31
    assert report["status"] == "OK" and report["unavailable"] == []
    assert report["excluded_index_contracts_listed"] == ["DEFIUSDT"]
    assert report["listed_after_2020_12_01"] == ["LATEUSDT"]
    ranked = [c["symbol"] for c in report["candidates_ranked"]]
    assert ranked[20:] == ["C20USDT", "C21USDT"] and "NEWUSDT" not in ranked
    assert not any(
        "BTCUSDT_210326" in url or "BUSD" in url for url in archive.requested
    )


def test_availability_never_opens_a_holdout_file() -> None:
    archive = universe_archive()
    coin_data(archive, "C03USDT", last="2022-05")  # delisted in development
    for folder, file in cp.DATASETS.values():
        archive.files.pop(f"{folder}/{file}".format(s="C03USDT", m="2026-11"), None)
    report = cp.build_universe(archive.fetch)
    live = report["universe"][0]["data"]["funding"]
    assert live["first_day"] == "2020-11-03" and live["last_day"] is None
    assert live["last_month"] == "2026-11" and len(live["missing_months"]) == 71
    gone = report["universe"][3]["data"]["klines_1d"]
    assert (gone["first_day"], gone["last_day"]) == ("2020-11-03", "2022-05-20")
    files = [url for url in archive.requested if url.startswith(cp.ARCHIVE)]
    assert files and not any("-2026-" in url or "-2024-" in url for url in files)
    assert "2026-11 (month, file not opened)" in cp.universe_markdown(
        {**report, "code_commit": "0" * 40}
    )


def test_unavailable_coins_are_listed_not_replaced_and_four_stop() -> None:
    archive = universe_archive()
    for symbol in ("C01USDT", "C02USDT", "C05USDT"):
        for path in [
            p for p in archive.files if p.startswith(f"fundingRate/{symbol}/")
        ]:
            del archive.files[path]
    report = cp.build_universe(archive.fetch)
    assert report["unavailable"] == ["C01USDT", "C02USDT", "C05USDT"]
    assert report["universe"][1]["without"] == ["funding"]
    assert len(report["universe"]) == 20 and report["status"] == "OK"
    for path in [p for p in archive.files if p.startswith("markPriceKlines/C09USDT/")]:
        del archive.files[path]
    assert cp.build_universe(archive.fetch)["status"] == "STOP_RETURN_TO_OWNER"


def test_a_file_that_fails_its_checksum_or_too_few_candidates_is_refused() -> None:
    archive = universe_archive()
    real = archive.fetch

    def tampered(url: str) -> bytes | None:
        return (
            b"0" * 64 if url.endswith("C07USDT-1d-2020-12.zip.CHECKSUM") else real(url)
        )

    with pytest.raises(cp.CrowdedError, match="CHECKSUM"):
        cp.build_universe(tampered)
    for index in range(3):
        del archive.files[f"klines/C{index:02d}USDT/1d/C{index:02d}USDT-1d-2020-12.zip"]
    with pytest.raises(cp.CrowdedError, match="only 19 candidates"):
        cp.build_universe(archive.fetch)


# ---- part 2: the counts -----------------------------------------------------


def test_f7_uses_settlements_strictly_before_midnight_and_needs_full_cover() -> None:
    start = date(2021, 1, 1)
    times = [ms(start) + 5 + i * 8 * HOUR for i in range(30)]  # stamped 5 ms late
    rates = [D(i) for i in range(30)]
    days = [date(2021, 1, 8), date(2021, 1, 9), date(2021, 1, 12)]
    values = cp.daily_f7(times, rates, days)
    assert values[0] == D(sum(range(21))) / 21  # 01-01 00:00 .. 01-07 16:00
    assert values[1] == D(sum(range(3, 24))) / 21
    assert values[2] is None  # the settlements stop on 01-10: not covered
    assert cp.daily_f7(times[1:], rates[1:], days)[0] is None  # starts too late
    holed = times[:10] + times[11:]
    assert cp.daily_f7(holed, rates[:10] + rates[11:], days)[:2] == [None, None]


def test_condition_is_extreme_against_the_previous_year_and_ties_do_not_count() -> None:
    flat = [D("0.0001")] * 200
    assert cp.conditions([*flat, D("0.0002")])[-1] == "short"
    assert cp.conditions([*flat, D("0.0001")])[-1] == ""  # a tie is not extreme
    assert cp.conditions([*flat, D("-0.0001")])[-1] == "long"
    assert cp.conditions([*[D("-1")] * 200, D("-0.5")])[-1] == ""  # high but f7 < 0
    assert cp.conditions([*flat[:179], D("0.0002")])[-1] is None  # 179 days only
    assert cp.conditions([*flat[:179], None, D("0.0002")])[-1] is None
    mixed = [*flat[:189], *[D("0.0003")] * 11, D("0.0002")]  # 94.5 % below
    assert cp.conditions(mixed)[-1] == ""
    exact = [*flat[:190], *[D("0.0003")] * 10, D("0.0002")]  # exactly 95 % below
    assert cp.conditions(exact)[-1] == "short"
    old = [D(9)] * 300 + flat + [D("0.0001")] * 165 + [D("0.0002")]
    assert cp.conditions(old)[-1] == "short"  # only the previous 365 days count


def test_fresh_signals_and_full_hold_entries() -> None:
    days = [date(2020, 12, 30) + timedelta(days=i) for i in range(14)]
    # 12-30 .. 01-08
    states = ["", "short", "short", "", "short", None, "short", "", "long", "long"]
    states += ["", "short", "", "short"]  # 01-09 .. 01-12
    found = cp.coin_signals(days, states)
    assert found == [
        (date(2021, 1, 3), "short", True),  # 01-01 is not fresh (true on 12-31)
        # 01-05: yesterday was not evaluated, so not fresh
        (date(2021, 1, 7), "long", False),  # fresh, but 01-03's position is open
        (date(2021, 1, 10), "short", True),  # 01-08 was the last blocked day
        (date(2021, 1, 12), "short", False),
    ]
    late = [date(2023, 12, 30) + timedelta(days=i) for i in range(4)]
    assert cp.coin_signals(late, ["", "short", "", "short"]) == [
        (date(2023, 12, 31), "short", True)  # 2024 is never a signal date
    ]


def funding_files(
    archive: FakeArchive, symbol: str, spikes: dict[date, str], until: date
) -> None:
    """8-hourly SYNTHETIC funding of 0.0001 from 2020-01-01, three settlements
    of ``spikes[day]`` on each spike day; one file a month, with a header."""
    months: dict[str, list[list[object]]] = {}
    day = date(2020, 1, 1)
    while day <= until:
        for hour in (0, 8, 16):
            rate = spikes.get(day, "0.0001")
            months.setdefault(day.isoformat()[:7], []).append(
                [ms(day, hour) + 3, 8, rate]
            )
        day += timedelta(days=1)
    for month, rows in months.items():
        archive.add(
            f"fundingRate/{symbol}/{symbol}-fundingRate-{month}.zip",
            rows,
            header="calc_time,funding_interval_hours,last_funding_rate",
        )


def universe_file(*coins: tuple[str, bool]) -> dict:
    return {
        "study_id": cp.STUDY_ID,
        "step": "step-1-universe",
        "status": "OK",
        "universe": [{"symbol": s, "available": ok} for s, ok in coins],
        "unavailable": [s for s, ok in coins if not ok],
    }


def test_counts_pool_coins_into_dates_and_weeks_without_touching_2024() -> None:
    archive = FakeArchive()
    end = date(2023, 12, 31)
    funding_files(
        archive, "AAAUSDT", {date(2021, 3, 1): "0.001", date(2022, 6, 10): "0.001"}, end
    )
    funding_files(
        archive, "BBBUSDT", {date(2021, 3, 1): "0.001", date(2023, 1, 2): "-0.01"}, end
    )
    funding_files(archive, "GONEUSDT", {}, date(2021, 5, 31))  # delisted: no signal
    archive.files["fundingRate/AAAUSDT/AAAUSDT-fundingRate-2024-01.zip"] = b"HOLDOUT"
    report = cp.count_signals(
        archive.fetch,
        universe_file(
            ("AAAUSDT", True), ("BBBUSDT", True), ("GONEUSDT", True), ("NOUSDT", False)
        ),
    )
    assert not any("2024" in url.split("?")[0] for url in archive.requested)
    assert report["coins"] == ["AAAUSDT", "BBBUSDT", "GONEUSDT"]
    assert report["returns_computed"] is False and report["holdout_read"] is False
    # Each spike day X raises f7 on X+1..X+7: one fresh signal, on X+1.
    for measure in cp.MEASURES:
        table = report["pooled"][measure]
        assert table["2021"]["both"] == {"entries": 2, "dates": 1, "weeks": 1}
        assert table["2022"]["short"] == {"entries": 1, "dates": 1, "weeks": 1}
        assert table["2023"]["long"] == {"entries": 1, "dates": 1, "weeks": 1}
        assert table["2023"]["short"] == {"entries": 0, "dates": 0, "weeks": 0}
        assert table["total"]["both"] == {"entries": 4, "dates": 3, "weeks": 3}
    coin = report["per_coin"]["BBBUSDT"]
    assert coin["by_year"]["2023"]["long"] == {
        "fresh_signals": 1,
        "entries_full_hold": 1,
    }
    assert coin["development_days_evaluated"] == 1095
    assert report["per_coin"]["GONEUSDT"]["last_settlement_day"] == "2021-05-31"
    assert report["go_no_go"]["status"] == "UNDERPOWERED_BY_DESIGN"
    assert set(report["funding_zip_sha256"]["AAAUSDT"]) == {
        f"{year}-{month:02d}" for year in range(2020, 2024) for month in range(1, 13)
    }
    text = cp.counts_markdown(
        {**report, "code_commit": "0" * 40, "universe_sha256": "x"}
    )
    assert "| total | 1 / 1 / 1 | 3 / 2 / 2 | 4 / 3 / 3 |" in text


def test_a_holdout_row_or_a_bad_universe_file_stops_the_counts() -> None:
    archive = FakeArchive()
    archive.add(
        "fundingRate/AAAUSDT/AAAUSDT-fundingRate-2023-12.zip",
        [
            [ms(date(2023, 12, 31), 16), 8, "0.0001"],
            [ms(date(2024, 1, 1)), 8, "0.0001"],
        ],
    )
    with pytest.raises(cp.CrowdedError, match="holdout row"):
        cp.count_signals(archive.fetch, universe_file(("AAAUSDT", True)))
    stopped = {**universe_file(("AAAUSDT", True)), "status": "STOP_RETURN_TO_OWNER"}
    with pytest.raises(cp.CrowdedError, match="STOP_RETURN_TO_OWNER"):
        cp.count_signals(archive.fetch, stopped)
    with pytest.raises(cp.CrowdedError, match="not this study"):
        cp.count_signals(archive.fetch, {"study_id": "other"})


def pooled(entries: int, dates: int, weeks: int, worst: tuple[int, int, int]) -> dict:
    """A SYNTHETIC pooled table: two equal years and one ``worst`` year."""

    def cell(e: int, d: int, w: int) -> dict:
        return {"both": {"entries": e, "dates": d, "weeks": w}}

    rest = [(total - low) // 2 for total, low in zip((entries, dates, weeks), worst)]
    return {
        "2021": cell(*rest),
        "2022": cell(*rest),
        "2023": cell(*worst),
        "total": cell(entries, dates, weeks),
    }


def test_go_no_go_needs_the_three_year_average_and_no_year_below_half() -> None:
    assert cp.go_no_go(pooled(300, 120, 90, (100, 40, 30)))["status"] == "GO"
    under = cp.go_no_go(pooled(300, 120, 89, (100, 40, 29)))
    assert under["status"] == "UNDERPOWERED_BY_DESIGN"
    assert under["checks"]["weeks"]["average_met"] is False
    assert under["checks"]["entries"]["average_met"] is True
    half = cp.go_no_go(pooled(300, 120, 90, (100, 40, 14)))  # 14 weeks < 15
    assert half["status"] == "UNDERPOWERED_BY_DESIGN"
    assert half["checks"]["weeks"]["no_year_below_half"] is False
    assert cp.go_no_go(pooled(300, 120, 90, (50, 20, 15)))["status"] == "GO"


def test_commands_write_json_and_markdown_and_bind_the_universe(tmp_path: Path) -> None:
    archive = universe_archive()
    commit = "a" * 40
    report = cp.run_universe(tmp_path, commit, archive.fetch)
    target = tmp_path / "crowded-positioning-universe.json"
    assert json.loads(target.read_text("utf-8")) == report
    assert (
        (tmp_path / "crowded-positioning-universe.md")
        .read_text("utf-8")
        .startswith("**`futures-crowded-positioning-v1` step 1, universe**")
    )
    for index in range(20):
        funding_files(archive, f"C{index:02d}USDT", {}, date(2020, 3, 31))
    counts = cp.run_counts(target, tmp_path, commit, archive.fetch)
    assert counts["universe_sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert counts["code_commit"] == commit and len(counts["coins"]) == 20
    assert counts["pooled"]["fresh_signals"]["total"]["both"]["entries"] == 0
    with pytest.raises(cp.CrowdedError, match="cannot be read"):
        cp.run_counts(tmp_path / "missing.json", tmp_path, commit, archive.fetch)


# ---- step 2: the development run (all prices, rates and files SYNTHETIC) ----

DAY0 = date(2021, 3, 2)
T0 = ms(DAY0)
FLAT = (D(100), D("100.5"), D("99.5"), D(100))  # open, high, low, close


def flat_hours(start: date, days: int, bar: tuple = FLAT) -> dict:
    return {ms(start) + i * HOUR: bar for i in range(days * 24)}


def trade(
    side: str = "short",
    hours: dict | None = None,
    marks: dict | None = None,
    settlements: list[int] | None = None,
    rates: list[D] | None = None,
    atr: str = "3",
    vol: str = "0.5",
    maintenance: str = "0.025",
    symbol: str = "AAAUSDT",
) -> cp.Unit:
    hours = flat_hours(DAY0, 10) if hours is None else hours
    unit = cp.simulate(
        symbol,
        side,
        T0,
        hours,
        hours if marks is None else marks,
        settlements or [],
        rates or [],
        D(atr),
        D(vol),
        D(maintenance),
    )
    assert unit is not None
    return unit


def test_time_exit_is_the_open_five_days_later_and_sizing_follows_volatility() -> None:
    unit = trade()
    assert unit.exit_type == "time exit" and unit.exit_price == D(100)
    assert unit.exit_bar_ms == unit.booked_ms == T0 + 5 * cp.DAY_MS
    assert unit.stop == D("107.5")  # short: entry + 2.5 x ATR
    assert [at for at, _ in unit.marks] == [T0 + i * cp.DAY_MS for i in range(1, 5)]
    assert unit.factor == D(1)  # 0.60 / 0.5 is capped at 1
    assert trade(vol="1.2").factor == D("0.5")
    assert trade(side="long").stop == D("92.5")
    assert (
        cp.simulate(
            "AAAUSDT",
            "long",
            T0 - cp.DAY_MS,
            flat_hours(DAY0, 10),
            {},
            [],
            [],
            D(3),
            D(1),
            D("0.025"),
        )
        is None
    )  # no 1h bar at the entry


def test_stop_inside_a_bar_exits_at_the_stop_and_a_gap_exits_at_the_open() -> None:
    hours = flat_hours(DAY0, 10)
    hit = T0 + 30 * HOUR
    hours[hit] = (D(100), D(108), D("99.5"), D(107))  # high crosses 107.5
    stopped = trade(hours=hours)
    assert (stopped.exit_type, stopped.exit_price) == ("stop", D("107.5"))
    assert stopped.exit_bar_ms == hit and stopped.booked_ms == hit + HOUR
    assert trade(side="long", hours=hours).exit_type == "time exit"  # stop is 92.5
    hours[hit] = (D(110), D(111), D(109), D(110))  # opens beyond the stop
    gapped = trade(hours=hours)
    assert (gapped.exit_type, gapped.exit_price) == ("gap", D(110))
    assert gapped.exit_bar_ms == gapped.booked_ms == hit
    hours[hit] = (D(90), D(91), D(89), D(90))
    assert trade(side="long", hours=hours).exit_price == D(90)  # long gap down


def test_funding_is_settled_after_entry_up_to_the_exit_bar_at_the_mark_open() -> None:
    marks = flat_hours(DAY0, 10, (D(101), D(102), D(100), D(101)))  # mark != last
    every8 = [T0 + i * 8 * HOUR + 4 for i in range(-1, 20)]  # stamped 4 ms late
    rates = [D("0.0001")] * len(every8)
    unit = trade(marks=marks, settlements=cp.snap_settlements(every8), rates=rates)
    # Not the 00:00 at the entry; 08:00 on day 0 through 00:00 on day 5: 15.
    assert [at for at, _ in unit.funding] == [T0 + i * 8 * HOUR for i in range(1, 16)]
    assert all(amount == D("0.0101") for _, amount in unit.funding)  # short receives
    assert unit.result(D(1))["funding"] == D("0.1515")
    paid = trade(
        side="long", marks=marks, settlements=cp.snap_settlements(every8), rates=rates
    )
    assert paid.result(D(1))["funding"] == D("-0.1515")  # long pays
    hours = flat_hours(DAY0, 10)
    hours[T0 + 12 * HOUR] = (D(100), D(108), D("99.5"), D(107))
    early = trade(
        hours=hours, marks=marks, settlements=cp.snap_settlements(every8), rates=rates
    )
    assert [at for at, _ in early.funding] == [T0 + 8 * HOUR]  # stopped at 12:00
    assert cp.snap_settlements([T0 + 999, T0 + 1500, T0 - 3]) == [T0, T0 + 1500, T0]


def test_costs_at_one_and_one_and_a_half_times() -> None:
    unit = trade()  # short, 100 -> 100, slippage 5 bps (not BTC or ETH)
    one = unit.result(D(1))
    # slippage 0.0005 x (100 + 100); fee 0.0005 x (99.95 + 100.05)
    assert one == {"price": D(0), "funding": D(0), "costs": D("0.2"), "net": D("-0.2")}
    half = unit.result(D("1.5"))
    # slippage 0.00075 x 200; fee 0.00075 x (99.925 + 100.075)
    assert half["costs"] == D("0.3") and half["net"] == D("-0.3")
    major = trade(symbol="BTCUSDT").result(D(1))  # slippage 3 bps
    assert major["costs"] == D("0.0003") * 200 + D("0.0005") * (
        D("99.97") + D("100.03")
    )
    hours = flat_hours(DAY0, 10)
    hours[T0 + 5 * cp.DAY_MS] = (D(90), D(91), D(89), D(90))
    won = trade(hours=hours).result(D(1))  # short from 100, time exit at 90
    assert won["price"] == D(10)
    assert won["costs"] == D("0.0005") * 190 + D("0.0005") * (D("99.95") + D("90.045"))
    assert won["net"] == won["price"] - won["costs"]


def test_liquidation_on_the_mark_comes_before_the_stop_and_loses_the_margin() -> None:
    hours = flat_hours(DAY0, 10)
    marks = dict(hours)
    hit = T0 + 7 * HOUR
    hours[hit] = (D(100), D(250), D("99.5"), D(240))  # the stop is touched too
    marks[hit] = (D(100), D(250), D(100), D(240))
    unit = trade(hours=hours, marks=marks)
    # short, margin 99.95 a unit: 99.95 - (250 - 99.95) < 2.5 % x 250
    assert unit.exit_type == "liquidation" and unit.booked_ms == hit + HOUR
    result = unit.result(D(1))
    assert result["net"] == -(D("99.95") * D("1.0005")) and result["funding"] == D(0)
    marks[hit] = FLAT  # the mark did not move: only the stop
    assert trade(hours=hours, marks=marks).exit_type == "stop"


def test_development_ends_at_the_last_2023_bar_and_a_delisting_closes_at_the_last_close() -> (
    None
):
    late = date(2023, 12, 29)
    hours = flat_hours(late, 3)
    hours[cp.HOLDOUT_MS - HOUR] = (D(100), D(104), D("99.5"), D(103))
    hours[cp.HOLDOUT_MS] = (D(999), D(999), D(999), D(999))  # must never be read
    unit = cp.simulate(
        "AAAUSDT",
        "short",
        ms(late),
        hours,
        hours,
        [cp.HOLDOUT_MS],
        [D(1)],
        D(3),
        D(1),
        D("0.025"),
    )
    assert unit is not None and unit.exit_type == "end of development"
    assert unit.exit_price == D(103) and unit.booked_ms == cp.HOLDOUT_MS
    assert unit.exit_bar_ms == cp.HOLDOUT_MS - HOUR and unit.funding == ()
    gone = flat_hours(DAY0, 2)  # the coin's bars stop after two days
    gone[T0 + 47 * HOUR] = (D(100), D("100.5"), D("99.5"), D(98))
    delisted = trade(hours=gone)
    assert (delisted.exit_type, delisted.exit_price) == ("delisting close", D(98))
    holed = flat_hours(DAY0, 10)
    del holed[T0 + 3 * HOUR]
    marks = flat_hours(DAY0, 10)
    del marks[T0 + 5 * HOUR], marks[T0 + 6 * HOUR]
    gaps = trade(hours=holed, marks=marks)
    assert (gaps.kline_gaps, gaps.mark_gaps) == (1, 2)


def unit_at(
    day: date,
    symbol: str,
    side: str = "short",
    exit_price: str = "100",
    vol: str = "0.5",
) -> cp.Unit:
    hours = flat_hours(day, 10)
    hours[ms(day) + 5 * cp.DAY_MS] = (D(exit_price),) * 4
    unit = cp.simulate(
        symbol, side, ms(day), hours, hours, [], [], D(30), D(vol), D("0.025")
    )
    assert unit is not None
    return unit


def test_book_sizes_a_twentieth_of_equity_by_volatility_and_adds_up() -> None:
    first = unit_at(date(2021, 1, 4), "AAAUSDT", exit_price="80")  # short wins 20 %
    half = unit_at(date(2021, 1, 4), "BBBUSDT", vol="1.2")  # factor 0.5
    later = unit_at(date(2021, 2, 1), "AAAUSDT")
    units = [later, first, half]
    rows, equity = cp.run_book(units, D(1))
    assert len(equity) == 1096  # every 00:00 of 2021-2023 and the end
    assert rows[1]["slot_usdt"] == D(50) and rows[1]["notional_usdt"] == D(50)
    assert rows[2]["notional_usdt"] == D(25) and rows[2]["quantity"] == D("0.25")
    gain = rows[1]["net_usdt"]
    assert gain == D("0.5") * (
        D(20) - D("0.0005") * 180 - D("0.0005") * (D("99.95") + D("80.04"))
    )
    # The third trade's slot is a twentieth of the equity after the first two.
    assert rows[0]["slot_usdt"] == (1000 + gain + rows[2]["net_usdt"]) / 20
    assert equity[-1] == 1000 + sum(row["net_usdt"] for row in rows.values())
    # Day of entry: equity is down by the entry fee and the entry slippage.
    entry_cost = D("0.75") * D("0.0005") * D("99.95") + D("0.75") * D("0.05")
    assert equity[3] == 1000 - entry_cost and equity[2] == 1000
    dearer_rows, dearer = cp.run_book(units, D("1.5"))
    assert dearer[-1] < equity[-1] and dearer_rows[2]["net_usdt"] == D("0.25") * D(
        "-0.3"
    )
    assert cp.max_drawdown([D(100), D(120), D(90), D(130), D(117)]) == D("0.25")


def stub_cell(trades: int, percent: str, usdt: str, liquidations: int = 0) -> dict:
    block = {
        "net_per_trade_percent": percent,
        "net_per_trade_usdt": usdt,
        "net_usdt": usdt,
    }
    return {
        "both": {
            "trades": trades,
            "liquidations": liquidations,
            "x1": block,
            "x1_5": block,
        }
    }


def test_gate_names_the_deciding_condition() -> None:
    good = stub_cell(300, "0.2", "1")
    years = {"2022": good, "2023": good}
    none = {"kline_hours": 0, "mark_hours": 0}
    passed = cp.development_gate(years, good, D("0.25"), none)
    assert passed["status"] == "PASS" and len(passed["conditions"]) == 6
    lost_2022 = {"2022": stub_cell(120, "-0.01", "1"), "2023": good}  # % below zero
    failed = cp.development_gate(lost_2022, good, D("0.1"), none)
    assert failed["status"] == "FAIL"
    assert failed["deciding_condition"] == "net per trade at 1x above zero in 2022"
    lost_2023 = {
        "2022": good,
        "2023": stub_cell(120, "0.3", "0"),
    }  # USDT not above zero
    assert cp.development_gate(lost_2023, good, D("0.1"), none)[
        "conditions_missed"
    ] == ["net per trade at 1x above zero in 2023"]
    few = cp.development_gate(years, stub_cell(249, "0.2", "1"), D("0.2501"), none)
    assert few["deciding_condition"] == "at least 250 trades"
    assert few["conditions_missed"][1].startswith("max drawdown")
    liquidated = cp.development_gate(years, stub_cell(300, "0.2", "1", 1), D(0), none)
    assert liquidated["deciding_condition"] == "no liquidation"
    gap = cp.development_gate(years, good, D(0), {"kline_hours": 0, "mark_hours": 2})
    assert (
        gap["status"] == "UNAVAILABLE"
        and "2 1h mark hours" in gap["deciding_condition"]
    )


def price_files(archive: FakeArchive, symbol: str) -> None:
    """SYNTHETIC prices: daily closes alternate 100 / 101 (ATR 3, volatility
    about 0.19); every 1h and mark bar is 100 with a 99.5-100.5 range, so no
    stop is ever touched. 2024-01 files hold bytes that cannot be opened."""
    daily: dict[str, list[list[object]]] = {}
    hourly: dict[str, list[list[object]]] = {}
    day = date(2020, 1, 1)
    while day <= date(2023, 12, 31):
        close = 100 + (day.toordinal() % 2)
        month = day.isoformat()[:7]
        daily.setdefault(month, []).append(
            [ms(day), 100, 102, 99, close, 1, 0, 1, 1, 1, 1, 0]
        )
        if day.year >= 2021:
            hourly.setdefault(month, []).extend(
                [ms(day, hour), 100, "100.5", "99.5", 100, 1, 0, 1, 1, 1, 1, 0]
                for hour in range(24)
            )
        day += timedelta(days=1)
    for name, months in (
        ("klines_1d", daily),
        ("klines_1h", hourly),
        ("mark_1h", hourly),
    ):
        folder, file = cp.DATASETS[name]
        for month, rows in months.items():
            archive.add(f"{folder}/{file}".format(s=symbol, m=month), rows)
        archive.files[f"{folder}/{file}".format(s=symbol, m="2024-01")] = (
            b"SYNTHETIC HOLDOUT"
        )


@pytest.fixture(scope="module")
def development(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[dict, FakeArchive, Path]:
    out = tmp_path_factory.mktemp("crowded")
    archive = FakeArchive()
    end = date(2023, 12, 31)
    funding_files(
        archive, "AAAUSDT", {date(2021, 3, 1): "0.001", date(2022, 6, 10): "0.001"}, end
    )
    funding_files(
        archive, "BBBUSDT", {date(2021, 3, 1): "0.001", date(2023, 1, 2): "-0.01"}, end
    )
    for symbol in ("AAAUSDT", "BBBUSDT"):
        archive.files[f"fundingRate/{symbol}/{symbol}-fundingRate-2024-01.zip"] = (
            b"HOLDOUT"
        )
        price_files(archive, symbol)
    universe = out / "crowded-positioning-universe.json"
    universe.write_text(json.dumps(universe_file(("AAAUSDT", True), ("BBBUSDT", True))))
    counts = cp.run_counts(universe, out, "c" * 40, archive.fetch)
    counts_path = out / "crowded-positioning-counts.json"
    go = {**counts, "go_no_go": {**counts["go_no_go"], "status": "GO"}}  # SYNTHETIC GO
    counts_path.write_text(json.dumps(go))
    tiers = out / "tiers.json"
    tiers.write_text(
        json.dumps({"tier_1": [{"symbol": "AAAUSDT", "maintenance_rate": "0.005"}]})
    )
    archive.requested.clear()
    report = cp.run_development(
        universe, counts_path, tiers, out, "d" * 40, archive.fetch, versions=5
    )
    return report, archive, out


def test_development_run_never_requests_a_2024_file(development: tuple) -> None:
    report, archive, _ = development
    files = [url for url in archive.requested if url.startswith(cp.ARCHIVE)]
    assert len(files) > 600 and not any("-2024-" in url for url in files)
    assert report["holdout_read"] is False and report["holdout_tests_run"] is False
    assert max(point["day"] for point in report["daily_equity"][:-1]) == "2023-12-31"
    assert all(t["exit_time"] < "2024" for t in report["trades"])


def test_a_2024_row_in_a_price_file_stops_the_run() -> None:
    archive = FakeArchive()
    folder, file = cp.DATASETS["klines_1h"]
    archive.add(
        f"{folder}/{file}".format(s="AAAUSDT", m="2023-12"),
        [[cp.HOLDOUT_MS - HOUR, 1, 1, 1, 1], [cp.HOLDOUT_MS, 1, 1, 1, 1]],
    )
    archive.files[f"{folder}/{file}".format(s="AAAUSDT", m="2024-01")] = b"HOLDOUT"
    with pytest.raises(cp.CrowdedError, match="holdout row"):
        cp.load_bars(archive.fetch, "AAAUSDT", "klines_1h", "2021-01")
    assert not any("2024" in url.split("?")[0] for url in archive.requested)
    archive.add(
        f"{folder}/{file}".format(s="AAAUSDT", m="2023-12"), [[ms(DAY0), 5, 4, 3, 4]]
    )
    with pytest.raises(cp.CrowdedError, match="impossible bar"):
        cp.load_bars(archive.fetch, "AAAUSDT", "klines_1h", "2021-01")


def test_development_report_trades_tables_gate_and_files(development: tuple) -> None:
    report, _, out = development
    trades = report["trades"]
    assert [(t["symbol"], t["side"], t["signal_date"]) for t in trades] == [
        ("AAAUSDT", "short", "2021-03-02"),
        ("BBBUSDT", "short", "2021-03-02"),
        ("AAAUSDT", "short", "2022-06-11"),
        ("BBBUSDT", "long", "2023-01-03"),
    ]
    first = trades[0]
    assert (
        first["exit_type"] == "time exit" and first["exit_time"] == "2021-03-07T00:00Z"
    )
    assert first["entry_price"] == "100" and first["stop_price"] == "107.5"
    assert first["extreme_percent"] == "100.00" and first["funding_settlements"] == 15
    assert first["volatility_factor"] == "1.000000"
    # Price 0; funding 15 x 0.0001 received; costs 0.2 %: net -0.05 % of 50 USDT.
    assert first["x1"] == {
        "slot_usdt": "50.0000",
        "notional_usdt": "50.0000",
        "price_usdt": "0.0000",
        "quantity": "0.50000000",
        "funding_usdt": "0.0750",
        "costs_usdt": "0.1000",
        "net_usdt": "-0.0250",
        "net_return_percent": "-0.0500",
    }
    assert (
        first["x1_5"]["costs_usdt"] == "0.1500"
        and first["x1_5"]["net_usdt"] == "-0.0750"
    )
    assert trades[3]["x1"]["net_return_percent"] == "-0.3500"  # the long pays funding
    gate = report["gate"]
    assert (
        gate["status"] == "FAIL" and gate["deciding_condition"] == "at least 250 trades"
    )
    assert gate["conditions_missed"][1] == "net per trade at 1x above zero in 2022"
    cell = report["by_year"]["2021"]["short"]
    assert (cell["trades"], cell["dates"], cell["weeks"], cell["small"]) == (
        2,
        1,
        1,
        True,
    )
    assert (cell["funding_usdt"], cell["costs_usdt"], cell["price_usdt"]) == (
        "0.1500",
        "0.2000",
        "0.0000",
    )
    assert cell["win_rate_percent"] == "0.0000" and cell["stop_outs"] == 0
    assert report["total"]["both"]["trades"] == 4
    assert report["side_statements"][0].startswith("2021: 2 of 2 trades are shorts")
    assert any(
        line.startswith("2023: 1 of 1 trades are longs")
        for line in report["side_statements"]
    )
    assert [w["week"] for w in report["by_week"]] == [
        "2021-W09",
        "2022-W23",
        "2023-W01",
    ]
    assert report["weeks"] == {"count": 3, "positive": 0, "positive_percent": "0.0000"}
    assert report["exits_by_type"] == {"time exit": 4}
    total = sum(D(t["x1"]["net_usdt"]) for t in trades)
    assert abs(D(report["book"]["x1"]["final_equity_usdt"]) - (1000 + total)) < D(
        "0.001"
    )
    assert D(report["book"]["x1_5"]["final_equity_usdt"]) < D(
        report["book"]["x1"]["final_equity_usdt"]
    )
    assert report["maintenance"]["rates"] == {"AAAUSDT": "0.005", "BBBUSDT": "0.025"}
    assert report["by_coin"]["AAAUSDT"]["stopped_trading"] is False
    assert report["benchmarks"]["cash"]["return_percent"] == "0.0000"
    hold = report["benchmarks"]["volatility_matched_buy_and_hold"]
    assert hold["information_only"] is True and D(hold["final_equity_usdt"]) < 1000
    control = report["random_entry_control"]
    assert control["information_only"] is True and control["versions"] == 5
    assert control["rule_net_usdt"] == _money_sum(trades)
    assert report["dirty"] is False and len(report["ledger_sha256"]) == 64
    assert set(report["input_zip_sha256"]["AAAUSDT"]) == {
        "funding",
        "klines_1d",
        "klines_1h",
        "mark_1h",
    }
    text = (out / "crowded-positioning-development.md").read_text("utf-8")
    assert (
        "**Development gate: FAIL.** Deciding condition: at least 250 trades." in text
    )
    assert "| 2021 | short | 2 ⚠ |" in text and "No holdout test was run" in text
    rows = (
        (out / "crowded-positioning-development-trades.csv")
        .read_text("utf-8")
        .splitlines()
    )
    assert len(rows) == 5 and rows[0].startswith("symbol,side,signal_date,f7,")
    equity = (out / "crowded-positioning-development-equity.csv").read_text("utf-8")
    assert (
        equity.splitlines()[0] == "day,x1,x1_5,buy_and_hold"
        and len(equity.splitlines()) == 1097
    )
    assert (
        json.loads((out / "crowded-positioning-development.json").read_text("utf-8"))
        == report
    )


def _money_sum(trades: list[dict]) -> str:
    """Realised-equity sizing: each trade here is a twentieth of ~1,000."""
    equity, pending = D(1000), []
    for t in sorted(trades, key=lambda t: t["entry_time"]):
        equity += sum(net for done, net in pending if done <= t["entry_time"])
        pending = [(done, net) for done, net in pending if done > t["entry_time"]]
        pending.append(
            (t["exit_time"], equity / 20 * D(t["x1"]["net_return_percent"]) / 100)
        )
    return str((equity + sum(net for _, net in pending) - 1000).quantize(D("0.0001")))


def test_development_refuses_counts_that_are_not_a_go_or_do_not_match(
    development: tuple, tmp_path: Path
) -> None:
    _, archive, out = development
    universe = out / "crowded-positioning-universe.json"
    counts = json.loads((out / "crowded-positioning-counts.json").read_text("utf-8"))
    tiers = out / "tiers.json"

    def run(changed: dict) -> None:
        path = tmp_path / "counts.json"
        path.write_text(json.dumps(changed))
        cp.run_development(universe, path, tiers, tmp_path, "d" * 40, archive.fetch, 1)

    stopped = {**counts, "go_no_go": {"status": "UNDERPOWERED_BY_DESIGN"}}
    with pytest.raises(cp.CrowdedError, match="not a GO"):
        run(stopped)
    with pytest.raises(cp.CrowdedError, match="not for this universe"):
        run({**counts, "universe_sha256": "0" * 64})
    other = json.loads(json.dumps(counts))
    other["per_coin"]["AAAUSDT"]["by_year"]["2021"]["short"]["fresh_signals"] = 9
    with pytest.raises(cp.CrowdedError, match="1 fresh signals, but step 1 counted 9"):
        run(other)
    assert not list(tmp_path.glob("crowded-positioning-development*"))

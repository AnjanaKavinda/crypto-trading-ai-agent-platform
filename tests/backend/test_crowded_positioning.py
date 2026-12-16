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

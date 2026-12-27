"""`broad-signal-study-v1`: the two downloads and Binance's order minimums.

ALL DATA SYNTHETIC: a made-up archive in memory. Nothing is requested from anyone.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import broad_data as bd
from trading_platform_api.research import broad_extra as be
from trading_platform_api.research import broad_files as bf
from trading_platform_api.research.__main__ import _parser
from trading_platform_api.research.read_only_report import ReadOnlyError

D = Decimal
Q, HOUR, DAY = bd.QUARTER, bd.HOUR_MS, bd.DAY_MS
FIRST = bf.ms("2024-12-30")
PERP, SPOT = be.SOURCES["perp"], be.SOURCES["spot"]


def zipped(text: str, name: str = "rows.csv") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(zipfile.ZipInfo(name), text)
    return out.getvalue()


def line(at: int, step: int, price: str = "10.5", volume: str = "7") -> str:
    values = [at, price, price, price, price, volume, at + step - 1, 70, 5, 3, 30, 0]
    return ",".join(map(str, values)) + "\n"


class Archive:
    """Every approved file: two days of candles in 2024-12, one row in other months."""

    def __init__(self, change: Callable[[str, str], str] | None = None) -> None:
        self.asked: list[str] = []
        self.absent: set[str] = set()
        self.bad: set[str] = set()
        self.change = change or (lambda name, text: text)

    def __call__(self, url: str) -> bytes | None:
        self.asked.append(url)
        name = url.removesuffix(".CHECKSUM").rsplit("/", 1)[1]
        if name in self.absent:
            return None
        coin, frame, year, month = name.removesuffix(".zip").split("-")
        first = bf.ms(f"{year}-{month}-01")
        step = bd.STEP[frame]
        times = [first]
        if (year, month) == ("2024", "12"):
            times = list(range(FIRST, bf.SCREEN_END, step))
        text = "open_time,open\n" + "".join(line(at, step) for at in times)
        body = zipped(self.change(name, text))
        if not url.endswith(".CHECKSUM"):
            return body
        digest = "0" * 64 if name in self.bad else hashlib.sha256(body).hexdigest()
        return f"{digest}  {name}\n".encode()


def test_only_the_approved_files_are_asked_for(tmp_path: Path) -> None:
    for source, months in ((PERP, 2 * 55), (SPOT, 54)):
        archive = Archive()
        folder = tmp_path / source.name
        found = be.fetch_set(source, folder, archive)
        names = set(found["files"])
        assert len(names) == 7 * months and found["complete"]
        assert {name.split("-")[0] for name in names} == set(bf.DESIGN_COINS)
        assert not any(coin in " ".join(archive.asked) for coin in bf.CHECK_COINS)
        assert not any("-2025-" in url or "-2026-" in url for url in archive.asked)
        held = {path.name for path in folder.iterdir()} - {be.MANIFEST}
        assert held == names
    assert min(n for n in names if n.startswith("BTC")).endswith("2020-07.zip")
    assert SPOT.url("BTCUSDT", "1h", "x.zip") == (
        "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1h/x.zip"
    )
    assert PERP.url("BTCUSDT", "15m", "x.zip") == (
        "https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT/15m/x.zip"
    )


def test_a_stopped_download_goes_on_and_keeps_what_it_has(tmp_path: Path) -> None:
    folder, archive = tmp_path / "spot", Archive()

    def stops(url: str) -> bytes | None:
        if len(archive.asked) >= 40:
            raise KeyboardInterrupt
        return archive(url)

    with pytest.raises(KeyboardInterrupt):
        be.fetch_set(SPOT, folder, stops)
    with pytest.raises(ReadOnlyError, match="NOT_COMPLETE"):
        raw = (folder / be.MANIFEST).read_bytes()
        be.Folder(SPOT, folder, hashlib.sha256(raw).hexdigest())
    archive.asked.clear()
    found = be.fetch_set(SPOT, folder, archive)
    assert len(found["files"]) == 7 * 54
    assert len(archive.asked) == 2 * (7 * 54 - 20)


def test_what_stops_the_download(tmp_path: Path) -> None:
    archive = Archive()
    with pytest.raises(ReadOnlyError, match="OVER_THE_LIMIT.*Back to the owner"):
        be.fetch_set(SPOT, tmp_path / "a", archive, limit=2_000)
    held = [p.stat().st_size for p in (tmp_path / "a").glob("*.zip")]
    assert held and sum(held) <= 2_000
    assert be.LIMIT == 500_000_000

    archive.bad = {"ETHUSDT-1h-2021-03.zip"}
    with pytest.raises(ReadOnlyError, match="CHECKSUM_FAILED: ETHUSDT-1h-2021-03"):
        be.fetch_set(SPOT, tmp_path / "b", archive)
    assert not (tmp_path / "b" / "ETHUSDT-1h-2021-03.zip").exists()

    # Absent before a coin's first file: not listed yet. Absent later: refused.
    archive = Archive()
    archive.absent = {"SOLUSDT-1h-2020-07.zip"}
    found = be.fetch_set(SPOT, tmp_path / "c", archive)
    assert found["not_offered"] == ["SOLUSDT-1h-2020-07.zip"] and found["complete"]
    archive.absent = {"SOLUSDT-1h-2022-07.zip"}
    with pytest.raises(ReadOnlyError, match="MISSING: SOLUSDT-1h-2022-07"):
        be.fetch_set(SPOT, tmp_path / "d", archive)

    (tmp_path / "e").mkdir()
    (tmp_path / "e" / "mine.txt").write_text("x")
    with pytest.raises(ReadOnlyError, match="NOT_A_NEW_FOLDER"):
        be.fetch_set(SPOT, tmp_path / "e", archive)
    with pytest.raises(ReadOnlyError, match="WRONG_FOLDER"):
        be.fetch_set(PERP, tmp_path / "c", archive)


@pytest.mark.parametrize(
    "text",
    [
        line(bf.SCREEN_END, HOUR),  # from 2025
        line(FIRST - 40 * DAY, HOUR),  # another month
        line(FIRST + 60_000, HOUR),
        line(FIRST, HOUR) * 2,
        line(FIRST, HOUR, price="x"),
        line(FIRST, HOUR, volume="2"),  # 3 bought of 2
        f"{FIRST},1,2\n",
    ],
)
def test_a_row_that_does_not_belong_is_refused(text: str) -> None:
    with pytest.raises(ReadOnlyError, match="BAD_FILE"):
        be._rows(zipped(text), "f.zip", "2024-12", HOUR)
    with pytest.raises(ReadOnlyError, match="BAD_FILE"):
        be._rows(b"no zip", "f.zip", "2024-12", HOUR)


def own(price: str = "10.5", volume: str = "7", step: int = HOUR) -> list[list[str]]:
    times = range(FIRST, bf.SCREEN_END, step)
    return [[str(at), *[price] * 4, volume, "0"] for at in times]


def test_the_taker_volume_is_taken_only_where_the_candles_agree() -> None:
    archive = be._rows(
        zipped("".join(line(at, HOUR) for at in range(FIRST, bf.SCREEN_END, HOUR))),
        "f.zip",
        "2024-12",
        HOUR,
    )
    same = be.match(own(), archive)
    assert same.fault is None and len(same.taker) == same.candles == 48
    assert set(same.taker.values()) == {3 * 10**bd.VOLUME_DIGITS}
    # Written another way it is the same number.
    assert be.match(own("10.50000", "7.000"), archive).fault is None
    rows = own()
    rows[5][5] = "7.001"
    found = be.match(rows, archive)
    assert found.fault is None and found.other_volume == [int(rows[5][0])]
    assert int(rows[5][0]) not in found.taker and len(found.taker) == 47


def quarters(count: int) -> tuple[list[list[str]], be.Bars]:
    """15m candles before 2025, and the same in the archive."""
    first = bf.SCREEN_END - count * Q
    rows = [[str(first + k * Q), *["10.5"] * 4, "7", "0"] for k in range(count)]
    prices = (105 * 10**7,) * 4
    volume = 10**bd.VOLUME_DIGITS
    return rows, {int(r[0]): (*prices, 7 * volume, 3 * volume) for r in rows}


def test_a_few_differing_candles_are_left_out_and_too_many_refuse_the_set() -> None:
    rows, archive = quarters(3_000)
    for k in (10, 11, 500):  # 0.1% exactly: not more than 0.1%
        rows[k][2] = "10.51"
    found = be.match(rows, archive)
    assert found.fault is None and len(found.taker) == 2_997
    assert not {int(rows[k][0]) for k in (10, 11, 500)} & set(found.taker)
    days = [bf.stamp(int(rows[k][0]))[:10] for k in (10, 500)]
    assert found.report()["other_prices"] == {days[0]: 2, days[1]: 1}
    rows[900][4] = "10.49"
    fault = be.match(rows, archive).fault
    assert fault is not None and fault.startswith(
        "4 of 3,000 candles with other prices"
    )
    # Missing ones have their own limit, 1%.
    rows, archive = quarters(3_000)
    for row in rows[:30]:
        del archive[int(row[0])]
    assert be.match(rows, archive).fault is None
    del archive[int(rows[30][0])]
    assert be.match(rows, archive).fault == "31 of 3,000 candles are not in it"


def study(tmp_path: Path) -> tuple[Path, str]:
    """The study's own files and their file check, two days long."""
    folder = tmp_path / "um-futures"
    folder.mkdir()
    coins: dict[str, Any] = {}
    for coin in bf.DESIGN_COINS:
        files = {}
        for kind, name, step in (
            ("candles_15m", f"{coin}_klines_15m.csv", Q),
            ("candles_1h", f"{coin}_klines_1h.csv", HOUR),
            ("funding", f"{coin}_funding_8h.csv", 8 * HOUR),
        ):
            rows = own(step=step)
            if kind == "funding":
                rows = [[row[0], "0.0001"] for row in rows]
            part = ("columns\n" + "".join(",".join(r) + "\n" for r in rows)).encode()
            (folder / name).write_bytes(b"# header\n" + part)
            files[kind] = {
                "name": name,
                "bytes_before_2025": len(part),
                "sha256_rows_before_2025": hashlib.sha256(part).hexdigest(),
            }
        coins[coin] = {"files": files}
    raw = json.dumps({"study": bf.STUDY, "part_1_files_ready": True, "coins": coins})
    (tmp_path / "files.json").write_text(raw)
    return tmp_path / "files.json", hashlib.sha256(raw.encode()).hexdigest()


def folder_of(source: be.Source, path: Path, archive: Archive) -> be.Folder:
    be.fetch_set(source, path, archive)
    return be.Folder(source, path, be.sha_of(path / be.MANIFEST))


@pytest.fixture(autouse=True)
def short(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bf, "LATEST_START", bf.SCREEN_END)


def test_the_engine_gets_both_kinds_of_data(tmp_path: Path) -> None:
    files, sha = study(tmp_path)
    before = {p: p.read_bytes() for p in (tmp_path / "um-futures").iterdir()}
    extras = be.Extras(
        folder_of(PERP, tmp_path / "perp", Archive()),
        folder_of(SPOT, tmp_path / "spot", Archive()),
    )
    market, counts = be.load_all(tmp_path, files, sha, extras)
    assert market.has == {bd.TAKER, bd.SPOT} and not market.missing
    for timeframe, times in (("15m", 1), ("1h", 1), ("4h", 4)):
        c = market.tape("ADAUSDT", timeframe).candle(0)
        assert (c.volume, c.taker_buy) == (7 * times, 3 * times)
        share = None if timeframe == "15m" else D(3) / 7
        assert c.spot_share == share
    assert counts["ADAUSDT"]["perp 15m"]["candles"] == 192
    # The study's own folder is only read.
    assert {p: p.read_bytes() for p in (tmp_path / "um-futures").iterdir()} == before


def test_what_is_missing_is_named_and_stops_nothing(tmp_path: Path) -> None:
    files, sha = study(tmp_path)
    market, _ = be.load_all(tmp_path, files, sha)
    assert not market.has and set(market.missing) == {bd.TAKER, bd.SPOT}
    assert market.tape("BTCUSDT", "1h").candle(0).taker_buy is None

    def other(name: str, text: str) -> str:
        return text.replace("10.5", "10.6", 1) if name.startswith("XRP") else text

    perp = folder_of(PERP, tmp_path / "perp", Archive(other))
    market, _ = be.load_all(tmp_path, files, sha, be.Extras(perp, None))
    assert bd.TAKER not in market.has
    assert "XRPUSDT 1h: 1 of 48 candles with other" in market.missing[bd.TAKER]

    def far(name: str, text: str) -> str:
        return text.replace("10.5", "12") if name.startswith("BNB") else text

    spot = folder_of(SPOT, tmp_path / "spot", Archive(far))
    market, _ = be.load_all(tmp_path, files, sha, be.Extras(None, spot))
    assert market.missing[bd.SPOT].startswith("BNBUSDT: the prices do not fit")


def test_a_candle_without_a_value_stays_silent_up_to_4h(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One 1h candle of XRP differs: it, and the 4h candle that holds it, have no
    taker-buy value; every other coin and candle keeps its own."""
    monkeypatch.setattr(be, "MOST_OTHER_PRICES", D("0.05"))
    files, sha = study(tmp_path)
    at = FIRST + 5 * HOUR

    def other(name: str, text: str) -> str:
        if name == "XRPUSDT-1h-2024-12.zip":
            return text.replace(line(at, HOUR), line(at, HOUR, price="10.6"))
        if name == "ADAUSDT-15m-2024-12.zip":
            return text.replace(
                line(at, Q), line(at, Q, volume="0").replace(",3,30", ",0,0")
            )
        return text

    perp = folder_of(PERP, tmp_path / "perp", Archive(other))
    market, counts = be.load_all(tmp_path, files, sha, be.Extras(perp, None))
    assert bd.TAKER in market.has
    assert counts["XRPUSDT"]["perp 1h"]["other_prices"] == {"2024-12-30": 1}
    # A candle that the archive shows without volume has another volume: no value.
    assert counts["ADAUSDT"]["perp 15m"]["other_volume_only"] == {"2024-12-30": 1}

    def values(coin: str, timeframe: str) -> dict[int, bool]:
        tape = market.tape(coin, timeframe)
        return {
            tape.time(k): tape.candle(k).taker_buy is not None for k in range(len(tape))
        }

    assert [t for t, known in values("XRPUSDT", "1h").items() if not known] == [at]
    four = [t for t, known in values("XRPUSDT", "4h").items() if not known]
    assert four == [FIRST + 4 * HOUR]
    day = [t for t, known in values("XRPUSDT", "1d").items() if not known]
    assert day == [FIRST]
    assert all(values("XRPUSDT", "15m").values())
    assert [t for t, known in values("ADAUSDT", "15m").items() if not known] == [at]
    assert all(values("ADAUSDT", "1h").values())
    assert all(values("BTCUSDT", "4h").values())


def test_a_changed_download_is_refused(tmp_path: Path) -> None:
    folder = folder_of(SPOT, tmp_path / "spot", Archive())
    with pytest.raises(ReadOnlyError, match="WRONG_MANIFEST"):
        be.Folder(SPOT, tmp_path / "spot", "0" * 64)
    (tmp_path / "spot" / "BTCUSDT-1h-2024-12.zip").write_bytes(b"x")
    with pytest.raises(ReadOnlyError, match="CHANGED: BTCUSDT-1h-2024-12.zip"):
        folder.bars("BTCUSDT", "1h")


def rules_page() -> bytes:
    def coin(name: str) -> dict[str, Any]:
        return {
            "symbol": name,
            "filters": [
                {"filterType": "PRICE_FILTER", "tickSize": "0.1"},
                {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.002"},
                {
                    "filterType": "MARKET_LOT_SIZE",
                    "stepSize": "0.01",
                    "minQty": "0.001",
                },
                {"filterType": "MIN_NOTIONAL", "notional": "100"},
            ],
        }

    names = (*bf.DESIGN_COINS, *bf.CHECK_COINS, "OTHERUSDT")
    return json.dumps({"symbols": [coin(name) for name in names]}).encode()


def test_binances_minimums_are_stored_with_their_date(tmp_path: Path) -> None:
    rules = be.parse_rules(rules_page(), "2026-12-27")
    assert set(rules["coins"]) == {*bf.DESIGN_COINS, *bf.CHECK_COINS}
    path = tmp_path / be.RULES_FILE
    path.write_text(json.dumps(rules))
    found, read_on = be.read_rules(path, be.sha_of(path))
    assert read_on == "2026-12-27"
    # The larger of the two steps and of the two least quantities.
    assert found["BTCUSDT"] == be.Minimums(D(100), D("0.01"), D("0.002"))
    with pytest.raises(ReadOnlyError, match="WRONG_RULES"):
        be.read_rules(path, "0" * 64)


def test_the_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    files, sha = study(tmp_path)
    archive = Archive()

    def get(url: str) -> bytes | None:
        return rules_page() if url == be.RULES_URL else archive(url)

    monkeypatch.setattr(be, "low_priority", lambda: "unchanged")
    monkeypatch.setattr(
        "trading_platform_api.research.crowded_positioning.http_get", get
    )
    monkeypatch.setattr(
        "trading_platform_api.research.provenance.code_commit", lambda _: "c" * 40
    )

    def run(stage: str, *more: str) -> tuple[int, str]:
        places = ["--perp", str(tmp_path / "perp"), "--spot", str(tmp_path / "spot")]
        args = _parser().parse_args(
            ["broad-extra", "--stage", stage, *places]
            + ["--out", str(tmp_path / "out"), *more]
        )
        code = be.run_command(args)
        said = capsys.readouterr()
        assert str(tmp_path) not in said.out + said.err
        return code, said.out + said.err

    own_files = ("--data", str(tmp_path), "--files", str(files), "--files-sha256", sha)
    code, text = run("compare", *own_files)
    assert code == 1 and "taker-buy volume: NOT USABLE" in text
    code, text = run("fetch-perp")
    assert code == 0 and "770 files" in text and "manifest.json sha256" in text
    code, text = run("fetch-spot")
    assert code == 0 and "378 files" in text
    code, text = run("compare", *own_files)
    assert code == 0 and "taker-buy volume: usable" in text and "10.5" not in text
    code, text = run("rules")
    digest = be.sha_of(tmp_path / "out" / be.RULES_FILE)
    assert code == 0 and digest in text
    assert run("compare")[0] == 2

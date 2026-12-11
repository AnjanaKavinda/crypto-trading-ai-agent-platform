"""#671: a coarser-interval fetch never shortens the shared funding file.

Every row here is SYNTHETIC (fake fetch results); no network, no owner data.
"""

from datetime import UTC, datetime

import pytest
from trading_platform_api.research import __main__ as cli
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    format_dataset,
    keep_stored_funding,
)

START = datetime(2024, 1, 1, tzinfo=UTC)  # SYNTHETIC
BASE = int(START.timestamp() * 1000)
FETCHED = datetime(2024, 1, 3, 5, tzinfo=UTC)  # SYNTHETIC


def funding(settlements: int, *, first: int = 0, rate: str = "0.0001") -> str:
    """SYNTHETIC funding document: 8h settlements from BASE + first * 8h."""
    rows = [
        [str(BASE + k * 8 * HOUR_MS), rate] for k in range(first, first + settlements)
    ]
    return format_dataset(rows, symbol="BTCUSDT", dataset="funding", fetched_at=FETCHED)


def klines(interval: str) -> str:
    """SYNTHETIC kline document (the writer never reads its rows)."""
    row = [str(BASE), "1", "1", "1", "1", "1", str(BASE + 1)]
    return format_dataset(
        [row], symbol="BTCUSDT", dataset="klines", fetched_at=FETCHED, interval=interval
    )


def run(monkeypatch, tmp_path, interval: str, documents: dict[str, str]) -> int:
    monkeypatch.setattr(cli, "fetch_futures_data", lambda **kwargs: documents)
    return cli.main(
        [
            "fetch",
            "--market",
            "um-futures",
            "--timeframe",
            interval,
            "--start",
            "2024-01-01",
            "--symbols",
            "BTCUSDT",
            "--data",
            str(tmp_path),
        ]
    )


def test_a_1d_fetch_after_a_1h_fetch_keeps_the_longer_funding_file(
    monkeypatch, tmp_path, capsys
) -> None:
    path = tmp_path / "um-futures" / "BTCUSDT_funding_8h.csv"
    longer = funding(7)  # 1h fetch: settlements up to day 3 00:00
    assert (
        run(monkeypatch, tmp_path, "1h", {"klines": klines("1h"), "funding": longer})
        == 0
    )
    shorter = funding(6)  # 1d fetch: ends at the last closed daily candle
    assert (
        run(monkeypatch, tmp_path, "1d", {"klines": klines("1d"), "funding": shorter})
        == 0
    )
    assert path.read_text(encoding="utf-8") == longer
    assert (tmp_path / "um-futures" / "BTCUSDT_klines_1d.csv").exists()
    assert "kept" in capsys.readouterr().out
    # A later fetch that holds every stored settlement (and more) replaces it.
    newest = funding(8)
    assert (
        run(monkeypatch, tmp_path, "1h", {"klines": klines("1h"), "funding": newest})
        == 0
    )
    assert path.read_text(encoding="utf-8") == newest


def test_disagreeing_rows_fail_closed_and_write_nothing(
    monkeypatch, tmp_path, capsys
) -> None:
    path = tmp_path / "um-futures" / "BTCUSDT_funding_8h.csv"
    stored = funding(7)
    assert (
        run(monkeypatch, tmp_path, "1h", {"klines": klines("1h"), "funding": stored})
        == 0
    )
    other = funding(8, rate="0.0002")
    assert (
        run(monkeypatch, tmp_path, "1d", {"klines": klines("1d"), "funding": other})
        == 1
    )
    assert "nothing written" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == stored
    assert not (tmp_path / "um-futures" / "BTCUSDT_klines_1d.csv").exists()


def test_a_fetch_that_would_drop_earlier_settlements_fails_closed(tmp_path) -> None:
    path = tmp_path / "BTCUSDT_funding_8h.csv"
    path.write_text(funding(7), encoding="utf-8")
    with pytest.raises(CandleDataError, match="would drop 2 stored funding") as exc:
        keep_stored_funding(path, funding(7, first=2))  # a later --start
    assert "Use the same --start as the stored files" in str(exc.value)
    assert "or a separate --data folder" in str(exc.value)
    with pytest.raises(CandleDataError, match="would drop 2 stored funding"):
        keep_stored_funding(path, funding(6, first=-1))  # earlier start, ends earlier
    assert keep_stored_funding(tmp_path / "absent.csv", funding(3)) is False
    assert keep_stored_funding(path, funding(7)) is False  # identical: rewrite

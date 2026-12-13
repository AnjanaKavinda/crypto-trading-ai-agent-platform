"""F-VT (#679) part 1: the ``--no-premium`` fetch and the validate stage.

Every file, row and response here is SYNTHETIC (invented, labelled); the
fetch uses a mock transport and git is faked. No network, no real data.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from trading_platform_api.research import __main__ as cli
from trading_platform_api.research import vt_study
from trading_platform_api.research.candles import CandleDataError
from trading_platform_api.research.futures_data import (
    HOUR_MS,
    dataset_document,
    fetch_futures_data,
)
from trading_platform_api.research.intraday_futures import check_file
from trading_platform_api.research.report import StudyError
from trading_platform_api.research.vt_study import (
    VALIDATE_NAME,
    require_validated,
    run_validate,
)

DAY_MS = 24 * HOUR_MS
FETCHED = datetime(2026, 12, 5, tzinfo=UTC)
COMMIT = "a" * 40


def fake_git(arguments):
    return COMMIT + "\n" if arguments[0] == "rev-parse" else ""


def _ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


# --------------------------------------------------------------------------
# --no-premium fetch


START = datetime(2024, 1, 1, tzinfo=UTC)
BASE = int(START.timestamp() * 1000)
NOW = START + timedelta(hours=16, minutes=30)


def client(requested: list[str]) -> httpx.Client:
    """SYNTHETIC public responses for one perpetual (every hour traded)."""

    def response(request):
        requested.append(request.url.path)
        cursor = int(request.url.params["startTime"])
        if request.url.path.endswith("fundingRate"):
            rows = [
                {
                    "symbol": request.url.params["symbol"],
                    "fundingTime": BASE + i * 8 * HOUR_MS,
                    "fundingRate": "0.0001",
                }
                for i in range(2)
            ]
            return httpx.Response(
                200, json=[r for r in rows if r["fundingTime"] >= cursor]
            )
        rows = [
            [
                str(BASE + i * HOUR_MS),
                "100",
                "101",
                "99",
                "100",
                "1",
                str(BASE + (i + 1) * HOUR_MS - 1),
            ]
            for i in range(16)
        ]
        return httpx.Response(200, json=[r for r in rows if int(r[0]) >= cursor])

    return httpx.Client(transport=httpx.MockTransport(response))


def fetch(requested: list[str], **kwargs) -> dict[str, str]:
    with client(requested) as http:
        return fetch_futures_data(
            symbol="BTCUSDT",
            start=START,
            now=NOW,
            client=http,
            pause_seconds=0,
            include_mark=True,
            **kwargs,
        )


def test_no_premium_skips_the_premium_index_and_records_it(tmp_path):
    requested: list[str] = []
    documents = fetch(requested, perp_only=True, no_premium=True)
    assert set(documents) == {"klines", "mark", "funding"}
    assert not any("premiumIndex" in path for path in requested)
    for dataset, document in documents.items():
        assert " premium=skipped " in document.split("\n", 1)[0]
        # The E11b reader accepts the recorded skip on every non-premium file.
        path = tmp_path / f"{dataset}.csv"
        path.write_text(document, encoding="utf-8", newline="\n")
        check_file(path, "BTCUSDT", dataset, "1h", "8h")


def test_without_the_flag_the_fetch_is_unchanged():
    requested: list[str] = []
    documents = fetch(requested, perp_only=True)
    assert set(documents) == {"klines", "premium", "mark", "funding"}
    assert any("premiumIndex" in path for path in requested)
    assert all("premium=skipped" not in d for d in documents.values())


def test_no_premium_needs_perp_only():
    with pytest.raises(CandleDataError, match="only with perp_only"):
        fetch([], no_premium=True)


def test_premium_file_cannot_claim_a_skip(tmp_path):
    body = "".join(
        f"{BASE + i * HOUR_MS},-0.001,0,-0.002,-0.001,0,{BASE + (i + 1) * HOUR_MS - 1}\n"
        for i in range(3)
    )
    document = dataset_document(
        body,
        symbol="BTCUSDT",
        dataset="premium",
        fetched_at=FETCHED,
        extra={"premium": "skipped"},
    )
    path = tmp_path / "premium.csv"
    path.write_text(document, encoding="utf-8", newline="\n")
    with pytest.raises(StudyError, match="provenance mismatch"):
        check_file(path, "BTCUSDT", "premium", "1h")


def test_cli_no_premium_requires_um_futures_and_perp_only(
    monkeypatch, tmp_path, capsys
):
    seen: list[dict] = []

    def fake_fetch(**kwargs):
        seen.append(kwargs)
        return {}

    monkeypatch.setattr(cli, "fetch_futures_data", fake_fetch)
    base = [
        "fetch",
        "--timeframe",
        "1d",
        "--start",
        "2019-12-01",
        "--symbols",
        "BTCUSDT",
    ]
    base += ["--data", str(tmp_path)]
    futures = [*base, "--market", "um-futures"]
    assert cli.main([*futures, "--no-premium"]) == 2
    assert "--no-premium requires --perp-only" in capsys.readouterr().err
    assert cli.main([*base, "--no-premium"]) == 2
    assert (
        "--no-premium requires --market um-futures --perp-only"
        in capsys.readouterr().err
    )
    assert seen == []
    assert cli.main([*futures, "--perp-only", "--no-premium"]) == 0
    assert "premium index skipped (--no-premium)" in capsys.readouterr().out
    assert seen[-1]["no_premium"] is True and seen[-1]["perp_only"] is True
    assert cli.main([*futures, "--perp-only"]) == 0
    assert seen[-1]["no_premium"] is False


# --------------------------------------------------------------------------
# validate (check (a))


def candles(
    first: int, last: int, step: int, skip: frozenset[int] = frozenset()
) -> str:
    """SYNTHETIC OHLCV rows opening first..last (inclusive) every ``step``."""
    return "".join(
        f"{at},100,101,99,100.5,1,{at + step - 1}\n"
        for at in range(first, last + step, step)
        if at not in skip
    )


def write(folder: Path, name: str, body: str, dataset: str, interval: str, symbol: str):
    folder.mkdir(parents=True, exist_ok=True)
    document = dataset_document(
        body,
        symbol=symbol,
        dataset=dataset,
        fetched_at=FETCHED,
        extra={"premium": "skipped"},
        interval=interval,
    )
    (folder / name).write_text(document, encoding="utf-8", newline="\n")


def fvt_folders(
    root: Path,
    *,
    daily_first: str = "2019-12-01",
    hourly_first: str = "2020-02-28",
    mark_skip: frozenset[int] = frozenset(),
    funding: bool = True,
) -> tuple[Path, Path]:
    """A complete SYNTHETIC F-VT data set in two folders (#679)."""
    daily, hourly = root / "fvt" / "daily", root / "fvt" / "hourly"
    end_day, end_hour = _ms("2021-01-03"), _ms("2021-01-02") + 23 * HOUR_MS
    for symbol in ("BTCUSDT", "ETHUSDT"):
        write(
            daily / "um-futures",
            f"{symbol}_klines_1d.csv",
            candles(_ms(daily_first), end_day, DAY_MS),
            "klines",
            "1d",
            symbol,
        )
        first = _ms(hourly_first)
        write(
            hourly / "um-futures",
            f"{symbol}_klines_1h.csv",
            candles(first, end_hour, HOUR_MS),
            "klines",
            "1h",
            symbol,
        )
        write(
            hourly / "um-futures",
            f"{symbol}_mark_1h.csv",
            candles(
                first,
                end_hour,
                HOUR_MS,
                mark_skip if symbol == "ETHUSDT" else frozenset(),
            ),
            "mark",
            "1h",
            symbol,
        )
        if funding:
            body = "".join(
                f"{at},0.0001\n" for at in range(first, end_hour, 8 * HOUR_MS)
            )
            folder = hourly / "um-futures"
            folder.mkdir(parents=True, exist_ok=True)
            text = dataset_document(
                body,
                symbol=symbol,
                dataset="funding",
                fetched_at=FETCHED,
                extra={"premium": "skipped"},
            )
            (folder / f"{symbol}_funding_8h.csv").write_text(
                text, encoding="utf-8", newline="\n"
            )
    return daily, hourly


def validate(daily: Path, hourly: Path, out: Path) -> dict:
    return run_validate(daily, hourly, out, repo=Path("."), git=fake_git, now=FETCHED)


def test_validate_passes_on_a_complete_set_and_computes_no_return(tmp_path):
    daily, hourly = fvt_folders(tmp_path)
    record = validate(daily, hourly, tmp_path / "out")
    assert record["status"] == "PASS" and record["code_commit"] == COMMIT
    assert record["returns_computed"] is False
    assert sorted(record["inputs"]) == sorted(
        f"{folder}/{symbol}/{name}"
        for symbol in ("BTCUSDT", "ETHUSDT")
        for folder, name in (
            ("daily", "klines_1d"),
            ("hourly", "klines_1h"),
            ("hourly", "mark_1h"),
            ("hourly", "funding"),
        )
    ), "the daily funding file is not an input"
    written = json.loads((tmp_path / "out" / VALIDATE_NAME).read_text())
    assert written == record
    text = json.dumps(record)
    for word in ("net_return", "sharpe", "expectancy", "equity", "verdict"):
        assert word not in text


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        (
            {"mark_skip": frozenset({_ms("2020-06-01") + 5 * HOUR_MS})},
            "hourly/ETHUSDT/mark_1h",
        ),
        ({"daily_first": "2019-12-08"}, "is after 2019-12-07"),
        ({"hourly_first": "2020-03-02"}, "not 2020-03-01 to the end of 2020-12-31"),
        ({"funding": False}, "need exactly one funding file"),
    ],
)
def test_validate_fails_closed_with_the_reason_and_writes_nothing(
    tmp_path, setup, reason
):
    daily, hourly = fvt_folders(tmp_path, **setup)
    with pytest.raises(StudyError, match="F-VT validate failed") as failed:
        validate(daily, hourly, tmp_path / "out")
    assert reason in str(failed.value)
    assert not (tmp_path / "out" / VALIDATE_NAME).exists()


def test_validate_fails_closed_on_a_missing_folder(tmp_path):
    daily, hourly = fvt_folders(tmp_path)
    with pytest.raises(StudyError, match="the hourly folder"):
        validate(daily, tmp_path / "nowhere", tmp_path / "out")
    with pytest.raises(StudyError, match="the daily folder"):
        validate(tmp_path / "nowhere", hourly, tmp_path / "out")


def test_validate_refuses_a_modified_tree(tmp_path):
    daily, hourly = fvt_folders(tmp_path)

    def dirty(arguments):
        return COMMIT if arguments[0] == "rev-parse" else " M apps/api/src/x.py\n"

    with pytest.raises(Exception, match="A tracked file is modified"):
        run_validate(daily, hourly, tmp_path / "out", repo=Path("."), git=dirty)


def test_the_holdout_needs_a_passing_record_for_the_same_files(tmp_path):
    daily, hourly = fvt_folders(tmp_path)
    out = tmp_path / "out"
    with pytest.raises(StudyError, match="run --stage validate first"):
        require_validated(out, daily, hourly)
    validate(daily, hourly, out)
    assert require_validated(out, daily, hourly)["status"] == "PASS"
    changed = hourly / "um-futures" / "BTCUSDT_mark_1h.csv"
    changed.write_text(changed.read_text() + "\n")
    with pytest.raises(StudyError, match="hourly/BTCUSDT/mark_1h"):
        require_validated(out, daily, hourly)


def test_cli_futures_vt_validate(monkeypatch, tmp_path, capsys):
    def refuse(*args, **kwargs):
        raise StudyError("F-VT validate failed (nothing written): SYNTHETIC")

    monkeypatch.setattr(vt_study, "run_validate", refuse)
    command = ["futures-vt", "--protocol", "futures-vt-trend-v1", "--stage", "validate"]
    assert cli.main([*command, "--out", str(tmp_path)]) == 1
    assert "F-VT validate FAILED (fail closed)" in capsys.readouterr().err
    monkeypatch.setattr(
        vt_study,
        "run_validate",
        lambda *a, **k: {"code_commit": COMMIT, "inputs": {"x": "y"}},
    )
    assert cli.main([*command, "--out", str(tmp_path)]) == 0
    assert "F-VT validate PASS" in capsys.readouterr().out

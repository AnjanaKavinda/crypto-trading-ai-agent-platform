"""futures-ofi-l1-v1 (H1-L1): reducer, grid points, stages and bootstrap.

Every row, kline, report, checksum and file here is SYNTHETIC (invented
prices, sizes and times), not Binance data.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from trading_platform_api.research import ofi_l1 as ofi

S8 = ofi.SCALE
DAY = date(2023, 6, 1)
START = ofi.ms_of(DAY)
M = ofi.MINUTE_MS


def row(t: int, pb: str, qb: str, pa: str, qa: str) -> ofi.Row:
    return ofi.Row(t, ofi.scaled(pb), ofi.scaled(qb), ofi.scaled(pa), ofi.scaled(qa))


# ---- e_n and the per-minute reducer ----------------------------------------------


def test_e_n_on_hand_worked_rows() -> None:
    prev = row(0, "100", "5", "101", "7")
    same = row(1, "100", "6", "101", "4")  # ties: both indicators on each side
    assert ofi.e_n(same, prev) == (6 - 5 - 4 + 7) * S8
    up = row(2, "101", "2", "102", "3")  # bid and ask move up
    assert ofi.e_n(up, prev) == (2 - 0 - 0 + 7) * S8
    down = row(3, "99", "8", "100", "1")  # bid and ask move down
    assert ofi.e_n(down, prev) == (0 - 5 - 1 + 0) * S8
    mixed = row(4, "100.5", "1", "100.9", "2")  # bid up, ask down
    assert ofi.e_n(mixed, prev) == (1 - 0 - 2 + 0) * S8


def test_time_weighted_size_imbalance_mid_and_gaps() -> None:
    rows = [
        row(START + 10_000, "100", "2", "101", "2"),  # imbalance 0, size 4
        row(START + 40_000, "100", "3", "101", "1"),  # imbalance 0.5, size 4
        row(START + 130_000, "100", "3", "101", "1"),
    ]
    day = ofi.reduce_rows(rows, DAY, None)
    first, second, third = day.minutes[:3]
    assert first["t"] == START + M and not first["complete"]  # unknown before 00:00:10
    assert first["area_ms"] == 50_000
    assert first["size_area"] == 4 * S8 * 50_000
    assert Decimal(first["imb_area"]) == Decimal("0.5") * 20_000
    assert first["ofi"] == ofi.e_n(rows[1], rows[0]) and first["max_gap_ms"] is None
    assert second["complete"] and second["area_ms"] == 60_000
    assert Decimal(second["imb_area"]) / second["area_ms"] == Decimal("0.5")
    assert second["size_area"] // (2 * second["area_ms"]) == 2 * S8  # mean (qb+qa)/2
    assert second["mid2"] == (100 + 101) * S8 and second["rows"] == 0
    assert second["max_gap_ms"] == 80_000  # 00:00:40 to 00:02:00 with no row
    assert third["max_gap_ms"] == 90_000  # the pair 00:00:40 -> 00:02:10
    assert day.rows == 3 and day.last == rows[-1]


def test_seed_from_the_previous_day_and_rows_outside_the_day() -> None:
    seed = row(START - 5_000, "100", "1", "101", "1")
    rows = [
        row(START, "100", "2", "101", "1"),  # at the day's start: previous day's minute
        row(START + 30_000, "101", "1", "102", "1"),
        row(START + ofi.DAY_MS + 1, "101", "1", "102", "1"),  # after the day
    ]
    day = ofi.reduce_rows(rows, DAY, seed)
    assert day.seeded and day.rows_before == 1 and day.rows_after == 1
    assert day.minutes[0]["complete"] and day.minutes[0]["area_ms"] == 60_000
    assert day.minutes[0]["ofi"] == ofi.e_n(rows[1], rows[0])
    late = row(START + 10, "100", "1", "101", "1")
    assert not ofi.reduce_rows([late], DAY, row(START + 20, "1", "1", "2", "1")).seeded


def _zip(text: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("x.csv", text)
    return buffer.getvalue()


def test_rows_are_ordered_by_transaction_time_with_ties_in_file_order() -> None:
    header = "update_id,best_bid_price,best_bid_qty,best_ask_price,best_ask_qty,transaction_time,event_time\n"
    body = header + "1,100,1,101,1,30,10\n2,100,2,101,1,20,20\n3,100,3,101,1,20,30\n"
    rows, field, in_order = ofi.book_rows(
        lambda: iter(io.StringIO(body)), "BTCUSDT", DAY
    )
    assert field == "transaction_time" and not in_order
    assert [(r.t, r.qb // S8) for r in rows] == [(20, 2), (20, 3), (30, 1)]
    plain = "update_id,best_bid_price,best_bid_qty,best_ask_price,best_ask_qty,event_time\n1,100,1,101,1,5\n"
    rows, field, in_order = ofi.book_rows(lambda: iter(io.StringIO(plain)), "X", DAY)
    assert field == "event_time" and in_order and [r.t for r in rows] == [5]
    with pytest.raises(ofi.OfiError, match="no bookTicker header"):
        ofi.book_rows(lambda: iter(io.StringIO("1,100,1,101,1,5,5\n")), "X", DAY)


def test_a_day_is_verified_reduced_recorded_and_the_raw_file_deleted(
    tmp_path: Path,
) -> None:
    text = "update_id,best_bid_price,best_bid_qty,best_ask_price,best_ask_qty,transaction_time,event_time\n"
    text += f"1,100,1,101,1,{START + 1000},{START + 1000}\n"
    body = _zip(text)
    digest = hashlib.sha256(body).hexdigest()

    def fetch(url: str, target: Path) -> None:
        assert len(list((tmp_path / "tmp").iterdir())) <= 1  # one raw day at most
        target.write_bytes(digest.encode() if url.endswith(".CHECKSUM") else body)

    result = ofi.reduce_book_day(
        tmp_path, "BTCUSDT", DAY, fetch=fetch, code_commit="c" * 40
    )
    assert result["status"] == "REDUCED" and result["zip_sha256"] == digest
    assert result["timestamp_field"] == "transaction_time" and result["rows"] == 1
    assert not list((tmp_path / "tmp").iterdir())  # raw deleted
    assert (
        ofi.reduce_book_day(tmp_path, "BTCUSDT", DAY, fetch=_never)["result"]
        == "ALREADY_REDUCED"
    )

    def bad(url: str, target: Path) -> None:
        target.write_bytes(b"0" * 64 if url.endswith(".CHECKSUM") else body)

    failed = ofi.reduce_book_day(tmp_path, "ETHUSDT", DAY, fetch=bad)
    assert failed["status"] == "CHECKSUM_FAILED" and not list(
        (tmp_path / "tmp").iterdir()
    )


def _never(url: str, target: Path) -> None:
    raise AssertionError(f"nothing may be fetched: {url}")


def test_date_guard_refuses_2024_days_without_sealed_access(tmp_path: Path) -> None:
    for call in (ofi.reduce_book_day, ofi.fetch_kline_day):
        with pytest.raises(ofi.OfiError, match="sealed window"):
            call(tmp_path, "BTCUSDT", date(2024, 1, 1), fetch=_never)
    with pytest.raises(ofi.OfiError, match="sealed window"):
        ofi.reduce_range(
            tmp_path,
            ["BTCUSDT"],
            date(2023, 12, 31),
            date(2024, 1, 2),
            code_commit="c" * 40,
        )
    with pytest.raises(ofi.OfiError, match="outside the study"):
        ofi.guard(date(2024, 3, 31), ofi.SealedAccess("x"))
    ofi.guard(date(2024, 3, 30), ofi.SealedAccess("x"))  # allowed only with access


# ---- grid points ---------------------------------------------------------------------


def coin_data(t: int) -> ofi.CoinData:
    """SYNTHETIC complete minutes around ``t`` and five klines before it."""
    minutes = {}
    for m in range(t - 10 * M, t + 20 * M, M):
        minutes[m] = {
            "t": m,
            "rows": 5,
            "ofi": 1 * S8,
            "size_area": 4 * S8 * 60_000,
            "imb_area": str(Decimal("0.25") * 60_000),
            "area_ms": 60_000,
            "mid2": 200 * S8 + (m - t) // M,
            "max_gap_ms": 1_000,
            "complete": True,
        }
    volumes = [("1", "1"), ("1", "1"), ("1", "1"), ("1", "1"), ("6", "0")]
    klines = {
        t - 300_000 + i * M: (Decimal(v), Decimal(b))
        for i, (v, b) in enumerate(volumes)
    }
    return ofi.CoinData(minutes, klines, set(), {})


def test_features_tfi_is_a_ratio_of_sums() -> None:
    t = START + 600 * M
    x, problem = ofi.features_at(coin_data(t), t)
    assert problem is None and x is not None
    assert x["TFI"] == Decimal(
        "-0.2"
    )  # (2 x 4 - 10) / 10, not the mean of ratios (0.6)
    assert x["I1"] == Decimal("0.25")
    assert x["OFI"] == Decimal(5 * S8) / (2 * S8)  # sum of e_n / mean (qb + qa) / 2
    expected = (Decimal(200 * S8) / Decimal(200 * S8 - 5)).ln()  # ln(mid_t / mid_t-300)
    assert abs(x["R"] - expected) < Decimal("1E-25")


def test_a_gap_over_60_seconds_drops_the_grid_point() -> None:
    t = START + 600 * M
    data = coin_data(t)
    data.minutes[t - 2 * M]["max_gap_ms"] = 60_000
    assert ofi.features_at(data, t)[1] is None  # 60 s exactly is kept
    data.minutes[t - 2 * M]["max_gap_ms"] = 60_001
    assert ofi.features_at(data, t) == (None, "BOOK_GAP_OVER_60S")
    data = coin_data(t)
    data.minutes[t + 10 * M]["max_gap_ms"] = 61_000
    assert (
        ofi.outcome_at(data, t, ofi.OUTCOME_MS, t + ofi.OUTCOME_MS)[1]
        == "OUTCOME_BOOK_GAP_OVER_60S"
    )
    data = coin_data(t)
    del data.klines[t - 120_000]
    assert ofi.features_at(data, t) == (None, "KLINE_MISSING")
    assert (
        ofi.outcome_at(coin_data(t), t, ofi.OUTCOME_MS, t)[1] == "OUTCOME_PAST_WINDOW"
    )


# ---- regression and bootstrap ------------------------------------------------------


def synthetic_sums(days: int = 12) -> list[dict[str, list[int]]]:
    """SYNTHETIC day sums: y = 2 zOFI + 0.5 zR + coin offset + a day wobble."""
    out = []
    for d in range(days):
        cell = {}
        for c, offset in zip(ofi.COINS, (3, -1), strict=True):
            acc = [0] * ofi.WIDTH
            for k in range(6):
                x = [
                    ((d * 7 + k * 3) % 11 - 5),
                    ((d + k) % 5 - 2),
                    ((d * 3 + k * 5) % 9 - 4),
                    ((k * 2 + d) % 7 - 3),
                ]
                y = (
                    2 * x[2]
                    + Decimal("0.5") * x[0]
                    + offset
                    + ((d * k) % 3 - 1) * Decimal("0.1")
                )
                acc = ofi.add(
                    acc, ofi.point_sums([v * ofi.FIX for v in x], int(y * ofi.FIX))
                )
            cell[c] = acc
        out.append(cell)
    return out


def test_fit_and_bootstrap_are_exact_and_deterministic() -> None:
    sums = synthetic_sums()
    totals = {c: [0] * ofi.WIDTH for c in ofi.COINS}
    for day in sums:
        for c in ofi.COINS:
            totals[c] = ofi.add(totals[c], day[c])
    slopes, share = ofi.fit(totals)
    assert abs(slopes[2] - 2) < Decimal("0.05") and Decimal(0) < share <= 1
    first = ofi.bootstrap_b2(sums, resamples=40, seed=ofi.SEED)
    assert first == ofi.bootstrap_b2(sums, resamples=40, seed=ofi.SEED)
    assert first == sorted(first) and len(first) == 40
    assert first != ofi.bootstrap_b2(sums, resamples=40, seed=ofi.SEED + 1)
    assert ofi.bound_index() == 100  # int(5 % / 49 x 98,000), 0-based


# ---- freeze and sealed stages -------------------------------------------------------


def write_develop(tmp_path: Path, passed: bool, commit: str = "c" * 40) -> Path:
    report = {
        "study": ofi.STUDY_ID,
        "stage": "develop",
        "code_commit": commit,
        "calibration": {"BTCUSDT": {"points": 2}, "ETHUSDT": {"points": 2}},
        "development_gate": {"b2": "0.1" if passed else "-0.1", "passed": passed},
    }
    path = tmp_path / "develop.json"
    path.write_text(json.dumps(report))
    return path


def test_sealed_refuses_without_freeze_on_a_missed_gate_and_on_a_second_run(
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    commit = "c" * 40
    with pytest.raises(ofi.OfiError, match="no freeze record"):
        ofi.sealed(
            tmp_path,
            out,
            out / "freeze-record.json",
            "0" * 64,
            code_commit=commit,
            fetch=_never,
        )
    missed = tmp_path / "missed"
    record, digest = ofi.freeze(
        write_develop(tmp_path, False), missed, code_commit=commit
    )
    with pytest.raises(ofi.OfiError, match="development gate was missed"):
        ofi.sealed(tmp_path, missed, record, digest, code_commit=commit, fetch=_never)
    assert not (missed / "sealed-claim.json").exists()
    record, digest = ofi.freeze(write_develop(tmp_path, True), out, code_commit=commit)
    with pytest.raises(ofi.OfiError, match="written once"):
        ofi.freeze(write_develop(tmp_path, True), out, code_commit=commit)
    with pytest.raises(ofi.OfiError, match="posted sha256"):
        ofi.sealed(tmp_path, out, record, "0" * 64, code_commit=commit, fetch=_never)
    with pytest.raises(ofi.OfiError, match="code changed"):
        ofi.sealed(tmp_path, out, record, digest, code_commit="d" * 40, fetch=_never)
    calls: list[str] = []

    def first_fetch(url: str, target: Path) -> None:
        calls.append(url)
        raise RuntimeError("SYNTHETIC stop after the claim")

    with pytest.raises(RuntimeError, match="SYNTHETIC"):
        ofi.sealed(tmp_path, out, record, digest, code_commit=commit, fetch=first_fetch)
    assert calls and "2024-01-01" in calls[0]  # only now may a 2024 file be fetched
    # interrupted before any result: the same freeze record may resume
    with pytest.raises(RuntimeError, match="SYNTHETIC"):
        ofi.sealed(tmp_path, out, record, digest, code_commit=commit, fetch=first_fetch)
    ofi.complete_claim(out, "r" * 64)  # a result was written: never again
    with pytest.raises(ofi.OfiError, match="already ran"):
        ofi.sealed(tmp_path, out, record, digest, code_commit=commit, fetch=_never)
    with pytest.raises(ofi.OfiError, match="another commit"):
        ofi.freeze(
            write_develop(tmp_path, True, "e" * 40), tmp_path / "x", code_commit=commit
        )


def test_events_need_percentile_sign_agreement_imbalance_and_spacing() -> None:
    stats: dict[str, Any] = {c: {"nofi_p90": "2", "nofi_p10": "-2"} for c in ofi.COINS}

    def point(t: int, nofi: str, signs: tuple[int, ...], i1: str) -> ofi.Point:
        x = {
            "R": Decimal(0),
            "TFI": Decimal(0),
            "OFI": Decimal(nofi),
            "I1": Decimal(i1),
        }
        return ofi.Point("BTCUSDT", t, x, Decimal("5"), {}, signs)

    up = (1,) * 5
    found = ofi.events(
        [
            point(START, "2", up, "0.1"),  # long
            point(START + 10 * M, "3", up, "0.1"),  # within 15 minutes: skipped
            point(START + 15 * M, "-2", (-1,) * 5, "-0.1"),  # short
            point(START + 40 * M, "3", (1, 1, 0, 1, 1), "0.1"),  # a flat minute: no
            point(START + 60 * M, "3", up, "-0.1"),  # imbalance against: no
        ],
        stats,
    )
    assert [(e["side"], e["move_bps"]) for e in found] == [
        ("long", Decimal(5)),
        ("short", Decimal(-5)),
    ]


# ---- develop end to end on a tiny SYNTHETIC window ------------------------------


def _write_day(root: Path, coin: str, day: date, seed: int) -> None:
    """A SYNTHETIC reduced day (rows every 10 s) and its 1m klines."""
    start = ofi.ms_of(day)
    rows = []
    bid = 1000 + seed
    for k in range(8640):
        step = (k * k * 31 + seed * 17) % 7 - 3
        bid = max(900, bid + step)
        rows.append(
            ofi.Row(
                start + 1 + k * 10_000,
                bid * S8,
                (1 + k % 4) * S8,
                (bid + 1) * S8,
                (1 + (k + seed) % 3) * S8,
            )
        )
    features = ofi.reduce_rows(rows, day, None)
    path = root / "features" / coin / f"{day}.jsonl.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    import gzip

    with gzip.GzipFile(path, "wb", mtime=0) as handle:
        for line in features.minutes:
            handle.write((json.dumps(line) + "\n").encode())
    lines = [
        f"{start + i * M},1,1,1,1,{2 + i % 3},{start + i * M + M - 1},0,0,{1 + i % 2},0,0"
        for i in range(1440)
    ]
    kpath = root / "klines" / coin / f"{coin}-1m-{day}.zip"
    kpath.parent.mkdir(parents=True, exist_ok=True)
    kpath.write_bytes(_zip("\n".join(lines)))
    sha = hashlib.sha256
    for entry in (
        {
            "kind": "bookTicker",
            "coin": coin,
            "date": day.isoformat(),
            "status": "REDUCED",
            "features": f"features/{coin}/{day}.jsonl.gz",
            "features_sha256": sha(path.read_bytes()).hexdigest(),
            "rows_at_or_before_day_start": 0,
            "rows_after_day_end": 0,
        },
        {
            "kind": "klines",
            "coin": coin,
            "date": day.isoformat(),
            "status": "REDUCED",
            "file": f"klines/{coin}/{coin}-1m-{day}.zip",
            "zip_sha256": sha(kpath.read_bytes()).hexdigest(),
        },
    ):
        ofi._append(root, entry)


def test_develop_runs_end_to_end_and_reports_no_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cal, dev = (
        (date(2023, 6, 1), date(2023, 6, 1)),
        (date(2023, 6, 2), date(2023, 6, 3)),
    )
    monkeypatch.setattr(ofi, "CALIBRATION", cal)
    monkeypatch.setattr(ofi, "DEVELOPMENT", dev)
    monkeypatch.setattr(ofi, "RESAMPLES", 50)
    real = ofi.bootstrap_b2
    monkeypatch.setattr(ofi, "bootstrap_b2", lambda sums: real(sums, resamples=50))
    for coin, seed in zip(ofi.COINS, (1, 2), strict=True):
        for day in ofi.days(cal[0], dev[1]):
            _write_day(tmp_path, coin, day, seed + day.day)
    path, digest, document = ofi.develop(
        tmp_path, tmp_path / "out", code_commit="c" * 40
    )
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert document["development"]["grid_points"] > 0
    assert set(document["development"]["coefficients"]) == {
        "b0_R",
        "b1_TFI",
        "b2_OFI",
        "b3_I1bar",
    }
    assert "b2_lower_bound" in document["development"]["bootstrap"]
    assert document["development_gate"]["passed"] == (
        Decimal(document["development_gate"]["b2"]) > 0
    )
    assert document["evidence"] is False and "verdict" not in document
    assert document["development_gate"]["result"] in (
        "NOT_CONFIRMED",
        "GATE_PASSED (sealed window may be read once, after the freeze record)",
    )
    # the last 15 minutes of the window have no outcome (never read past it)
    dropped = document["development_grid"]["BTCUSDT"]["dropped"]
    assert dropped.get("OUTCOME_PAST_WINDOW", 0) >= 14

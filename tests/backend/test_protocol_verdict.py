"""Focused tests for C-109v2 carry / gold study verdict import (RV1, #621).

Every report here is a SYNTHETIC fixture built from the frozen definitions;
no real study result is represented.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from test_gold_study import paxg_csv
from trading_platform_api.forward_api import ForwardService, view
from trading_platform_api.lineage.codec import decode, encode, key_for
from trading_platform_api.research.__main__ import record_verdict
from trading_platform_api.research.candles import parse_candle_csv
from trading_platform_api.research.carry import (
    PROTOCOL,
    STRATEGY,
    _write_json,
    digest,
)
from trading_platform_api.research.gold_study import run_gold_study
from trading_platform_api.research.protocol_verdict import (
    FUTURES_CARRY,
    GOLD_STUDY,
    ProtocolStudyVerdictRecord,
    protocol_verdict_from_report,
    report_kind,
)
from trading_platform_api.research.report import to_json
from trading_platform_api.strategy_api import StrategySignalApiError

NOW = datetime(2026, 12, 9, tzinfo=UTC)


def files(*symbols: str) -> dict[str, dict[str, str]]:
    return {
        symbol: {
            kind: f"{index:x}" * 64 for index, kind in enumerate(("spot", "klines"), 1)
        }
        for symbol in symbols
    }


def carry_report(tmp_path: Path, **changes: object) -> dict:
    """A SYNTHETIC carry report, written and re-read exactly like the runner's."""

    def summary(*symbols: str) -> dict:
        return {
            "status": "AVAILABLE",
            "datasets": files(*symbols),
            "portfolio": {"total_return": Decimal("0.05")},
            "period": {"start": datetime(2021, 9, 30, tzinfo=UTC)},
        }

    report: dict = {
        "strategy": STRATEGY,
        "protocol": asdict(PROTOCOL),
        "binding": {
            "strategy_sha256": digest(STRATEGY),
            "protocol_sha256": digest(PROTOCOL),
            "margin_sha256": "d" * 64,
            "capital_usdt": Decimal(1000),
        },
        "development": summary("BTCUSDT", "ETHUSDT"),
        "holdout": summary("BTCUSDT", "ETHUSDT"),
        "unseen": summary("BNBUSDT", "SOLUSDT", "XRPUSDT"),
        "margin_retrieved_at": NOW,
        "label": "RESEARCH_SIMULATION_ONLY",
        "verdict": {"status": "FAIL", "reasons": ["development:RETURN_DD_BELOW_NAIVE"]},
    }
    report.update(changes)
    report["report_sha256"] = digest(report)
    path = tmp_path / "futures-carry-v1.json"
    _write_json(path, report)
    loaded: dict = json.loads(path.read_text("utf-8"))
    return loaded


def gold_report() -> dict:
    """A SYNTHETIC gold report from the real protocol (short data: GU UNAVAILABLE)."""
    text = paxg_csv(
        datetime(2020, 8, 28, 12, tzinfo=UTC), datetime(2020, 12, 31, 20, tzinfo=UTC)
    )
    report = run_gold_study(parse_candle_csv(text, research_only=True), created_at=NOW)
    loaded: dict = json.loads(to_json(report))
    return loaded


def record(report: dict, sha: str = "e" * 64) -> ProtocolStudyVerdictRecord:
    return protocol_verdict_from_report(report, report_sha256=sha, recorded_at=NOW)


def test_carry_report_becomes_a_c109_v2_record(tmp_path: Path) -> None:
    report = carry_report(tmp_path)
    assert report_kind(report) == FUTURES_CARRY
    saved = record(report)
    assert (saved.contract_id, saved.schema_version) == ("C-109", "2")
    assert key_for(saved).version == "2"
    assert (saved.protocol_id, saved.protocol_version) == ("futures-carry-holdout", "1")
    assert saved.protocol_sha256 == digest(PROTOCOL)
    assert saved.report_self_sha256 == report["report_sha256"]
    assert saved.report_created_at is None
    (candidate,) = saved.candidates
    assert (candidate.strategy_id, candidate.status) == ("funding-carry-8h", "FAIL")
    assert candidate.strategy_sha256 == digest(STRATEGY)
    # 2 + 2 + 3 symbols x 2 files, plus the margin-tier file.
    assert len(saved.files) == 15
    assert {item.data_set for item in saved.files} == {
        "development",
        "holdout",
        "unseen",
        "binding",
    }
    assert not (
        saved.qualification_authorized
        or saved.approval_authorized
        or saved.execution_authorized
    )
    # Closed codec round trip; identity follows the report bytes only.
    assert decode(encode(saved)) == saved
    later = protocol_verdict_from_report(
        report, report_sha256="e" * 64, recorded_at=datetime(2027, 1, 1, tzinfo=UTC)
    )
    assert later.verdict_id == saved.verdict_id
    assert view(saved)["candidates"][0]["status"] == "FAIL"


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda r: r["strategy"].update(basis_stop_fraction="0.03"), "strategy digest"),
        (lambda r: r["protocol"].update(windows=5), "protocol digest"),
        (lambda r: r["verdict"].update(status="FAIL "), "own report_sha256"),
        (lambda r: r["binding"].update(protocol_sha256="0" * 64), "protocol digest"),
        (lambda r: r.pop("unseen"), "own report_sha256"),
    ],
)
def test_carry_report_mismatch_fails_closed(
    tmp_path: Path, mutate: object, match: str
) -> None:
    report = carry_report(tmp_path)
    mutate(report)  # type: ignore[operator]
    with pytest.raises(ValueError, match=match):
        record(report)


def test_carry_unknown_status_and_missing_set_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="verdict status"):
        record(carry_report(tmp_path, verdict={"status": "GREAT", "reasons": []}))
    with pytest.raises(ValueError, match="unseen set"):
        record(carry_report(tmp_path, unseen=None))


def test_gold_report_becomes_a_c109_v2_record() -> None:
    report = gold_report()
    assert report_kind(report) == GOLD_STUDY
    saved = record(report)
    assert saved.protocol_id == "gold-study"
    assert [c.candidate_id for c in saved.candidates] == ["G1", "G2", "G3"]
    assert {c.status for c in saved.candidates} == {"FAIL"}
    assert saved.report_created_at == NOW
    assert [(f.symbol, f.dataset) for f in saved.files] == [("PAXGUSDT", "spot_4h")]
    assert saved.files[0].content_sha256 == report["dataset"]["content_sha256"]
    assert decode(encode(saved)) == saved


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda r: r["protocol"].update(content_sha256="0" * 64), "protocol digest"),
        (
            lambda r: r["candidates"][0]["strategy"].update(content_sha256="0" * 64),
            "not the pre-registered rule",
        ),
        (
            lambda r: r["candidates"][2]["strategy"].update(lookback=90),
            "not the pre-registered rule",
        ),
        (
            lambda r: r["candidates"][0]["strategy"].update(version=2),
            "not the pre-registered rule",
        ),
        (lambda r: r["candidates"].pop(), "exactly once"),
        (
            lambda r: r["candidates"][1]["verdict"].update(status="PASS"),
            "verdict status",
        ),
        (lambda r: r["dataset"].update(timeframe="1h"), "PAXGUSDT 4h"),
        (lambda r: r.pop("created_at"), "creation time"),
        (lambda r: r.pop("dataset"), "lacks its dataset"),
    ],
)
def test_gold_report_mismatch_fails_closed(mutate: object, match: str) -> None:
    report = gold_report()
    mutate(report)  # type: ignore[operator]
    with pytest.raises(ValueError, match=match):
        record(report)


def test_unknown_report_types_are_refused_with_a_specific_reason() -> None:
    """IF1 has no runner or report format yet, so its report is unknown here."""
    service = ForwardService(lambda: None)  # type: ignore[arg-type, return-value]
    for document in (
        {"report_type": "INTRADAY_FUTURES_STUDY", "protocol": {}},
        {"report_type": "SOMETHING_ELSE"},
        {},
    ):
        assert report_kind(document) is None
        with pytest.raises(StrategySignalApiError) as refused:
            asyncio.run(service.import_report(json.dumps(document).encode()))
        assert refused.value.code == "FORWARD_REPORT_UNKNOWN_TYPE"
    broken = gold_report()
    broken["candidates"][0].pop("verdict")
    with pytest.raises(StrategySignalApiError) as malformed:
        asyncio.run(service.import_report(json.dumps(broken).encode()))
    assert malformed.value.code == "FORWARD_REPORT_REJECTED"
    assert "GOLD_STUDY report is incomplete" in str(malformed.value.detail)


def test_record_verdict_cli_prints_every_candidate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "gold.json"
    path.write_text(to_json(gold_report()), encoding="utf-8")
    saved = record(gold_report())

    def transport(method, url, headers, body):  # type: ignore[no-untyped-def]
        return 200, json.dumps(view(saved)).encode()

    assert (
        record_verdict(path, base_url="http://127.0.0.1:5173", transport=transport) == 0
    )
    out = capsys.readouterr().out
    for cid, name in (("G1", "ema-cross-4h"), ("G2", "donchian-4h-120-60")):
        assert f"Recorded gold-study v1 {cid} {name}: FAIL" in out


def tournament_report(tmp_path: Path) -> dict:
    """SYNTHETIC tournament v1 report: the real report shape, built on short
    synthetic data, with the frozen v1 protocol block (fields only)."""
    from test_research_tournament import SHORT, write_sets
    from trading_platform_api.research.report import _jsonable
    from trading_platform_api.research.tournament import (
        TournamentProtocol,
        load_tournament_data,
        run_tournament,
    )

    write_sets(tmp_path)
    data = load_tournament_data(tmp_path / "data", tmp_path / "early", SHORT)
    report: dict = json.loads(
        to_json(run_tournament(data, protocol=SHORT, created_at=NOW))
    )
    frozen = TournamentProtocol()
    report["protocol"] = _jsonable(
        {**frozen.describe(), "content_sha256": frozen.content_sha256}
    )
    return report


def test_tournament_report_becomes_a_c109_v2_record(tmp_path: Path) -> None:
    """FW1 item 5 (#638): C1-C9 overall verdicts with each set's hurdle, plus
    the S5 gold check per candidate; protocol, candidate and data digests."""
    from trading_platform_api.research.protocol_verdict import TOURNAMENT
    from trading_platform_api.research.strategy import TOURNAMENT_CANDIDATES

    report = tournament_report(tmp_path)
    saved = record(report)
    assert saved.report_kind == TOURNAMENT and saved.schema_version == "2"
    ids = [item.candidate_id for item in saved.candidates]
    assert ids == [x for cid, _ in TOURNAMENT_CANDIDATES for x in (cid, f"{cid}-S5")]
    c2 = next(item for item in saved.candidates if item.candidate_id == "C2")
    assert any(reason.startswith("S1 H1 ") for reason in c2.reasons)
    gold = next(item for item in saved.candidates if item.candidate_id == "C2-S5")
    assert gold.status in {"GOLD_PASS", "GOLD_FAIL", "GOLD_INCONCLUSIVE", "UNAVAILABLE"}
    assert {item.data_set for item in saved.files} >= {"S1", "S2", "S5"}
    assert all(item.dataset == "spot_1d" for item in saved.files)
    assert saved.report_created_at == NOW


def test_tournament_report_mismatch_fails_closed(tmp_path: Path) -> None:
    report = tournament_report(tmp_path)
    changed = json.loads(json.dumps(report))
    changed["protocol"]["min_trades"] = 1
    with pytest.raises(ValueError, match="pre-registered v1"):
        record(changed)
    tuned = json.loads(json.dumps(report))
    tuned["candidates"][1]["strategy"]["fast_period"] = 21
    with pytest.raises(ValueError, match="'C2' is not the pre-registered rule"):
        record(tuned)
    # Codex review on #640: a status of the wrong row's role is refused.
    swapped = json.loads(json.dumps(report))
    swapped["candidates"][0]["verdict"]["status"] = "GOLD_PASS"
    with pytest.raises(ValueError, match="verdict status 'GOLD_PASS'"):
        record(swapped)
    swapped = json.loads(json.dumps(report))
    swapped["candidates"][0]["gold_verdict"]["status"] = "TOURNAMENT_PASS"
    with pytest.raises(ValueError, match="verdict status 'TOURNAMENT_PASS'"):
        record(swapped)
    short = json.loads(json.dumps(report))
    short["candidates"].pop()
    with pytest.raises(ValueError, match="C1 to C9 exactly once"):
        record(short)


def test_served_scope_never_lists_all_and_states_the_timeframe(tmp_path: Path) -> None:
    """FW1 item 6 (#638): carry is 1h with its real symbols; never 'ALL'."""
    from trading_platform_api.research.protocol_verdict import served_scope

    carry = served_scope(record(carry_report(tmp_path)))
    assert carry["timeframe"] == "1h"
    assert "ALL" not in carry["instruments"] and carry["instruments"]
    assert set(carry["instruments_by_set"]) <= {"development", "holdout", "unseen"}
    gold = served_scope(record(gold_report()))
    assert gold == {
        "timeframe": "4h",
        "instruments": ["PAXGUSDT"],
        "instruments_by_set": {"GU+GD": ["PAXGUSDT"]},
    }

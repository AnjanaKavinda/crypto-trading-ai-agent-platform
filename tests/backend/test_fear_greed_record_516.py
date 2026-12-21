"""Focused tests for the daily Fear & Greed record (#516, owner-answer:fear-greed-prereg
follow-on and owner-answer:fear-greed-own-record-mount).

Every vendor response and record line here is SYNTHETIC, in the shape of the
alternative.me ``/fng/`` answer; no network is used.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from trading_platform_api import events_api, fear_greed_record
from trading_platform_api.config import (
    AppSettings,
    DeploymentEnvironment,
    OperatingMode,
)
from trading_platform_api.fear_greed_record import FILE_NAME, FearGreedRecorder
from trading_platform_api.main import create_app
from trading_platform_api.research import fear_greed

DAY = 86_400
TODAY = datetime(2026, 12, 21, tzinfo=UTC)
STAMP = int(TODAY.timestamp())


def answer(*entries: tuple[int, str, int]) -> dict:
    """SYNTHETIC vendor answer: (value, label, timestamp), newest first."""
    return {
        "name": "Fear and Greed Index",
        "data": [
            {"value": str(v), "value_classification": label, "timestamp": str(t)}
            for v, label, t in entries
        ],
        "metadata": {"error": None},
    }


TODAY_AND_YESTERDAY = answer((23, "Extreme Fear", STAMP), (41, "Fear", STAMP - DAY))
YESTERDAY_ONLY = answer((41, "Fear", STAMP - DAY), (44, "Fear", STAMP - 2 * DAY))


def vendor(monkeypatch, *responses) -> list[httpx.Request]:
    """Serve the SYNTHETIC responses in order (an Exception is raised)."""
    seen: list[httpx.Request] = []
    queue = list(responses)

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return httpx.Response(200, json=item)

    monkeypatch.setattr(
        fear_greed_record,
        "client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )
    return seen


def recorder(root: Path, moment: datetime) -> FearGreedRecorder:
    return FearGreedRecorder(root, clock=lambda: moment)


def run(coro):
    return asyncio.run(coro)


def test_stores_todays_value_in_the_format_the_study_reads(monkeypatch, tmp_path):
    data = tmp_path / "fear-greed"
    root = data / "own-record"
    seen = vendor(monkeypatch, TODAY_AND_YESTERDAY)
    moment = TODAY.replace(hour=1, minute=5)
    assert run(recorder(root, moment).store_today()) == "STORED"
    assert (
        seen[0].url.params["limit"] == "2"
    )  # the desk's 7-day list is not the writer's
    lines = (root / FILE_NAME).read_text("utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [
        {
            "fetched_at": "2026-12-21T01:05:00+00:00",
            "latest_day": "2026-12-21",
            "value": 23,
            "label": "Extreme Fear",
            "vendor_timestamp": STAMP,
            "source": "api-daily",
        }
    ]
    stored = (root / FILE_NAME).read_bytes()
    # The study's own-record stage reads the stored file unchanged.
    history = json.dumps(answer((23, "Extreme Fear", STAMP))).encode()
    report = fear_greed.run_own_record(
        data, tmp_path / "out", "SYNTHETIC", lambda url: history
    )
    assert (report["days_stored"], report["days_matching"]) == (1, 1)
    assert fear_greed.own_record([json.loads(lines[0])]) == {TODAY.date(): 23}
    assert (root / FILE_NAME).read_bytes() == stored


def test_nothing_before_the_cutover(monkeypatch, tmp_path):
    seen = vendor(monkeypatch)
    moment = TODAY.replace(hour=0, minute=59)
    assert run(recorder(tmp_path, moment).store_today()) == "BEFORE_CUTOVER"
    assert seen == [] and not (tmp_path / FILE_NAME).exists()


def test_one_line_per_day_and_existing_lines_never_change(monkeypatch, tmp_path):
    vendor(monkeypatch, TODAY_AND_YESTERDAY)
    earlier = json.dumps(  # SYNTHETIC line from yesterday
        {
            "fetched_at": "2026-12-20T01:02:00+00:00",
            "latest_day": "2026-12-20",
            "value": 41,
        }
    )
    (tmp_path / FILE_NAME).write_text(earlier + "\n", encoding="utf-8")
    first = recorder(tmp_path, TODAY.replace(hour=2))
    assert run(first.store_today()) == "STORED"
    after = (tmp_path / FILE_NAME).read_bytes()
    assert after.startswith((earlier + "\n").encode())
    seen = vendor(monkeypatch)
    assert run(first.store_today()) == "ALREADY_STORED"
    assert seen == [] and (tmp_path / FILE_NAME).read_bytes() == after


def test_a_last_line_without_newline_stays_its_own_line(monkeypatch, tmp_path):
    vendor(monkeypatch, TODAY_AND_YESTERDAY)
    earlier = json.dumps(  # SYNTHETIC line, saved by hand without a final newline
        {
            "fetched_at": "2026-12-20T01:02:00+00:00",
            "latest_day": "2026-12-20",
            "value": 41,
        }
    )
    (tmp_path / FILE_NAME).write_text(earlier, encoding="utf-8")
    assert run(recorder(tmp_path, TODAY.replace(hour=2)).store_today()) == "STORED"
    lines = (tmp_path / FILE_NAME).read_text("utf-8").splitlines()
    assert lines[0] == earlier and len(lines) == 2
    assert fear_greed_record.summary(tmp_path)["days_stored"] == 2


def test_after_downtime_past_days_are_never_back_filled(monkeypatch, tmp_path):
    # Today's value is not out yet: yesterday's is not stored on a later day.
    vendor(monkeypatch, YESTERDAY_ONLY)
    outcome = run(recorder(tmp_path, TODAY.replace(hour=1, minute=30)).store_today())
    assert outcome == "TODAY_NOT_PUBLISHED"
    assert not (tmp_path / FILE_NAME).exists()


def test_a_failed_read_retries_later_that_day(monkeypatch, tmp_path):
    vendor(
        monkeypatch,
        httpx.ConnectError("SYNTHETIC: no route"),
        TODAY_AND_YESTERDAY,
    )
    assert run(recorder(tmp_path, TODAY.replace(hour=1)).store_today()) == (
        "FEAR_GREED_UNREACHABLE"
    )
    assert not (tmp_path / FILE_NAME).exists()
    later = recorder(tmp_path, TODAY.replace(hour=1, minute=15))
    assert run(later.store_today()) == "STORED"
    line = json.loads((tmp_path / FILE_NAME).read_text("utf-8"))
    assert line["fetched_at"] == "2026-12-21T01:15:00+00:00"


def test_an_unreadable_file_is_never_appended_to(monkeypatch, tmp_path):
    seen = vendor(monkeypatch)
    (tmp_path / FILE_NAME).write_text("SYNTHETIC not json\n", encoding="utf-8")
    before = (tmp_path / FILE_NAME).read_bytes()
    outcome = run(recorder(tmp_path, TODAY.replace(hour=3)).store_today())
    assert outcome.startswith("RECORD_UNREADABLE")
    assert seen == [] and (tmp_path / FILE_NAME).read_bytes() == before
    assert fear_greed_record.summary(tmp_path)["status"] == "INVALID"


def test_log_lines_carry_a_reason_code_never_a_value(monkeypatch, tmp_path, caplog):
    vendor(monkeypatch, YESTERDAY_ONLY, TODAY_AND_YESTERDAY)
    ticks: list[float] = []

    async def stop_after_two(seconds: float) -> None:
        ticks.append(seconds)
        if len(ticks) == 2:
            raise asyncio.CancelledError

    # Migration tests run alembic's fileConfig, which disables loggers that already
    # exist; this test reads the lines, so the module's logger is on for it.
    monkeypatch.setattr(fear_greed_record.LOGGER, "disabled", False)
    moment = TODAY.replace(hour=4)
    loop = FearGreedRecorder(tmp_path, clock=lambda: moment, sleep=stop_after_two)
    with caplog.at_level(logging.INFO, logger=fear_greed_record.__name__):
        with pytest.raises(asyncio.CancelledError):
            run(loop.run_forever())
    messages = [record.getMessage() for record in caplog.records]
    assert messages == [
        "fear_greed_record_not_stored TODAY_NOT_PUBLISHED",
        "fear_greed_record_stored",
    ]
    assert not any(str(n) in m for m in messages for n in (23, 41, 44))
    assert ticks == [fear_greed_record.RETRY_SECONDS] * 2


def client() -> TestClient:
    app = create_app(
        settings=AppSettings(
            environment=DeploymentEnvironment.TEST, mode=OperatingMode.RESEARCH
        )
    )
    return TestClient(app, base_url="http://127.0.0.1")


@pytest.fixture
def desk_read(monkeypatch):
    async def idle(self) -> None:  # the app's own daily loop is not under test here
        return None

    monkeypatch.setattr(FearGreedRecorder, "run_forever", idle)
    events_api._FEAR_GREED_CACHE.clear()
    monkeypatch.setenv(
        events_api.FEAR_GREED_ENV, "disabled"
    )  # the desk read is not under test
    yield
    events_api._FEAR_GREED_CACHE.clear()


def test_endpoint_shows_the_record_length(monkeypatch, tmp_path, desk_read):
    lines = [  # SYNTHETIC lines; the last was fetched a day late, so the study skips it
        {
            "fetched_at": "2026-12-19T01:03:00+00:00",
            "latest_day": "2026-12-19",
            "value": 30,
        },
        {
            "fetched_at": "2026-12-20T01:04:00+00:00",
            "latest_day": "2026-12-20",
            "value": 41,
        },
        {
            "fetched_at": "2026-12-22T01:04:00+00:00",
            "latest_day": "2026-12-21",
            "value": 23,
        },
    ]
    (tmp_path / FILE_NAME).write_text(
        "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8"
    )
    monkeypatch.setenv(fear_greed_record.FOLDER_ENV, str(tmp_path))
    monkeypatch.delenv(events_api.FEAR_GREED_ENV)
    monkeypatch.setattr(
        events_api,
        "fear_greed_client",
        lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(503))
        ),
    )
    with client() as api:
        body = api.get("/api/research/events/fear-greed").json()
    # The test app is not the local dev stack, so it shows the record without adding to it.
    assert body["own_record"] == {
        "status": "NOT_RECORDING",
        "reason": "LOCAL_RESEARCH_REQUIRED",
        "days_stored": 2,
        "first_day": "2026-12-19",
        "last_day": "2026-12-20",
    }
    assert body["status"] == "UNAVAILABLE"  # the desk read itself is unchanged


def test_without_the_folder_nothing_is_stored_and_the_endpoint_says_so(
    monkeypatch, desk_read
):
    monkeypatch.delenv(fear_greed_record.FOLDER_ENV, raising=False)
    with client() as api:
        body = api.get("/api/research/events/fear-greed").json()
        assert api.app.state.fear_greed_recorder is None  # type: ignore[attr-defined]
    assert body["own_record"]["status"] == "OFF"
    assert body["own_record"]["days_stored"] is None


def test_attached_in_the_local_dev_stack(monkeypatch, tmp_path):
    monkeypatch.setenv(fear_greed_record.FOLDER_ENV, str(tmp_path))
    monkeypatch.delenv(fear_greed_record.READ_ENV, raising=False)
    app = type("App", (), {})()
    app.state = type("State", (), {})()
    app.state.settings = AppSettings(
        environment=DeploymentEnvironment.DEV, mode=OperatingMode.RESEARCH
    )
    fear_greed_record.attach_fear_greed_record(app)
    assert app.state.fear_greed_record_disabled_reason is None
    assert app.state.fear_greed_recorder.root == tmp_path
    assert fear_greed_record.summary(tmp_path)["status"] == "RECORDING"


def test_off_outside_local_research_or_when_the_read_is_disabled(monkeypatch, tmp_path):
    monkeypatch.setenv(fear_greed_record.FOLDER_ENV, str(tmp_path))
    paper = AppSettings(environment=DeploymentEnvironment.DEV, mode=OperatingMode.PAPER)
    assert fear_greed_record.disabled_reason(paper) == "LOCAL_RESEARCH_REQUIRED"
    monkeypatch.setenv(fear_greed_record.READ_ENV, "disabled")
    research = AppSettings(
        environment=DeploymentEnvironment.DEV, mode=OperatingMode.RESEARCH
    )
    assert "disabled" in str(fear_greed_record.disabled_reason(research))

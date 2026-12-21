"""Today's Crypto Fear & Greed Index for the desk (#516 ``owner-answer:fear-greed``).

Reads the keyless public alternative.me API (``/fng/?limit=N``) and checks it:
each value is a whole number 0-100 with one of the vendor's five labels, and
its time is a UTC date. Anything else is refused as a whole (no partial answer).

Information only: not a signal, not a rule, no order path. The study
``practice-signal-feargreed-v1`` (``research/fear_greed.py``) has no verdict.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import httpx

SOURCE_LABEL = "alternative.me Crypto Fear & Greed Index"
BASE_URL = "https://api.alternative.me"
PATH = "/fng/"
TIMEOUT_SECONDS = 10.0
MAX_BYTES = 100_000
USER_AGENT = "trading-platform-research/1 (read-only fear-greed)"
LABELS = ("Extreme Fear", "Fear", "Neutral", "Greed", "Extreme Greed")
# A value belongs to the UTC day of its time stamp. It is stale once the next
# UTC day is an hour old (the study's 01:00 UTC cut-over) without a newer value,
# whatever time of day the vendor stamped it.
STALE_AFTER = timedelta(hours=25)
FUTURE_SLACK = timedelta(hours=1)


class FearGreedUnavailable(Exception):
    """The index could not be read in the expected form; nothing is served."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Reading:
    value: int
    label: str
    stamped_at: datetime

    @property
    def day(self) -> date:
        return self.stamped_at.date()


def _shape(detail: str) -> FearGreedUnavailable:
    return FearGreedUnavailable("FEAR_GREED_UNEXPECTED_SHAPE", detail)


def parse_readings(payload: object, now: datetime) -> list[Reading]:
    """Newest first. Refuses the whole answer if any entry does not check."""
    if not isinstance(payload, dict):
        raise _shape("not a JSON object")
    metadata = payload.get("metadata")
    if isinstance(metadata, dict) and metadata.get("error"):
        raise FearGreedUnavailable(
            "FEAR_GREED_VENDOR_ERROR", f"the vendor reports: {metadata['error']}"
        )
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        raise _shape("no data list")
    readings = []
    for item in data:
        if not isinstance(item, dict):
            raise _shape("an entry is not an object")
        raw_value, label, raw_stamp = (
            item.get("value"),
            item.get("value_classification"),
            item.get("timestamp"),
        )
        if not (isinstance(raw_value, str | int) and str(raw_value).isdigit()):
            raise _shape(f"value {raw_value!r} is not a whole number")
        value = int(raw_value)
        if not 0 <= value <= 100:
            raise _shape(f"value {value} is outside 0 to 100")
        if label not in LABELS:
            raise _shape(f"label {label!r} is not one of {list(LABELS)}")
        if not (isinstance(raw_stamp, str | int) and str(raw_stamp).isdigit()):
            raise _shape(f"timestamp {raw_stamp!r} is not a number")
        try:
            stamped_at = datetime.fromtimestamp(int(raw_stamp), UTC)
        except (OverflowError, OSError, ValueError) as exc:
            raise _shape(f"timestamp {raw_stamp!r} is out of range") from exc
        if stamped_at > now + FUTURE_SLACK:
            raise _shape(f"timestamp {stamped_at.isoformat()} is in the future")
        readings.append(Reading(value, label, stamped_at))
    readings.sort(key=lambda reading: reading.stamped_at, reverse=True)
    if len({reading.day for reading in readings}) != len(readings):
        raise _shape("two values for one UTC day")
    return readings


async def fetch_readings(
    client: httpx.AsyncClient, now: datetime, limit: int = 2
) -> list[Reading]:
    try:
        response = await client.get(
            BASE_URL + PATH,
            params={"limit": limit, "format": "json"},
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
    except httpx.TimeoutException as exc:
        raise FearGreedUnavailable("FEAR_GREED_TIMEOUT", "no answer in time") from exc
    except httpx.RequestError as exc:
        raise FearGreedUnavailable(
            "FEAR_GREED_UNREACHABLE", type(exc).__name__
        ) from exc
    if response.status_code != 200:
        raise FearGreedUnavailable(
            "FEAR_GREED_HTTP_ERROR", f"HTTP {response.status_code}"
        )
    if len(response.content) > MAX_BYTES:
        raise _shape(f"response larger than {MAX_BYTES} bytes")
    try:
        payload = response.json()
    except ValueError as exc:
        raise _shape("not JSON") from exc
    return parse_readings(payload, now)


def stale_reason(latest: Reading, now: datetime) -> str | None:
    day_start = datetime.combine(latest.day, datetime.min.time(), UTC)
    if now - day_start >= STALE_AFTER:
        return (
            f"the newest value is for {latest.day.isoformat()} UTC; "
            f"today's value has not appeared by {now.strftime('%Y-%m-%d %H:%M')} UTC"
        )
    return None

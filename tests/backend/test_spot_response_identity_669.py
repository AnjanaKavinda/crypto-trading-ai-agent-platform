"""#669: the saturation fix must not change a single byte of any result.

SYNTHETIC data only (the Spot API tests' fake provider). Every random
identifier is replaced by a counter, so a 501-candle refresh and the read
that follows are fully deterministic. Their JSON digests were computed on the
code before the fix (origin/dev at dad0a60) and must stay identical after it:
quality, regime, indicators, analysis and every identifier in the response.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import uuid
from typing import Any

import pytest
from fastapi.encoders import jsonable_encoder
from test_spot_research_api import (
    INSTRUMENT,
    NOW,
    policy_template,
    refresh_body,
    service,
)
from trading_platform_api.spot_research import RefreshRequest

# Digests of the responses on the pre-fix code (see the module docstring).
GOLDEN_REFRESH = "2caf4aa0f1481c671ce4bdd9a01cc3ee54654fec9958db0bb037dc6968befa4f"  # pragma: allowlist secret
GOLDEN_READ = "9f9890906a0e4eef36d3185f5a5b176e758ab21d1015ec6ac04310a728d80437"  # pragma: allowlist secret


def _digest(value: Any) -> str:
    text = json.dumps(jsonable_encoder(value), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def counted_uuids(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every ``uuid4`` (module-level imports included) becomes a counter."""
    original = uuid.uuid4
    counter = iter(range(1, 1_000_000))

    def fake() -> uuid.UUID:
        return uuid.UUID(int=next(counter))

    monkeypatch.setattr(uuid, "uuid4", fake)
    for name, module in list(sys.modules.items()):
        if (
            name.startswith(("trading_platform_api", "test_"))
            and getattr(module, "uuid4", None) is original
        ):
            monkeypatch.setattr(module, "uuid4", fake)


async def _responses() -> tuple[str, str]:
    research, _, _ = service(quality_policy=policy_template())

    async def not_disconnected() -> bool:
        return False

    refreshed = await research.refresh(
        instrument_id=INSTRUMENT,
        body=RefreshRequest.model_validate(
            refresh_body(limit=501, timeframe="4h", now=NOW)
        ),
        correlation_id="identity-669",
        is_disconnected=not_disconnected,
    )
    read = await research.read(
        instrument_id=INSTRUMENT,
        timeframe="4h",
        as_of=None,
        limit=501,
        correlation_id="identity-669",
    )
    return _digest(refreshed), _digest(read)


def test_501_candle_refresh_and_read_are_byte_identical(counted_uuids) -> None:
    refreshed, read = asyncio.run(_responses())
    assert (refreshed, read) == (GOLDEN_REFRESH, GOLDEN_READ)

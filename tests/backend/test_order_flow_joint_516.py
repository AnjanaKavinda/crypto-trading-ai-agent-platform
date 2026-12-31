"""The live program and the daily check on one made-up market (#516): the check reads
the live program's own log and day files, and a made-up recorder's files. SYNTHETIC."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from order_flow_exchange import CHANGE_MS, MINUTE, Exchange
from test_order_flow_program_516 import BTC, at, failed_break, kind, play, write_start
from trading_platform_api import order_flow_paper_api as api
from trading_platform_api.recorder.storage import RecorderStore
from trading_platform_api.research import flow_paper_day


def recorded(root: Path, exchange: Exchange, since: int, until: int) -> None:
    """What the recorder would have saved of the same market."""
    last = until + 9 * MINUTE
    store = RecorderStore(root, lambda: datetime.fromtimestamp(last / 1000, UTC))
    for minute in range(since, until, MINUTE):
        rows = []
        for coin in exchange.MIDS:
            low = coin.lower()
            # The made-up book moves by its pictures alone, so there is one a minute.
            picture = exchange.book(coin, minute)
            body = {"stream": f"{low}@depthSnapshot", "data": picture}
            rows.append((minute + 100, "rest-snapshot", body))
            for one in exchange.trades(coin, minute):
                body = {"stream": f"{low}@aggTrade", "data": one}
                rows.append((one["T"], "usdm-market", body))
            for moment in range(minute, minute + MINUTE, CHANGE_MS):
                one = exchange.change(coin, moment)
                body = {"stream": f"{low}@depth@100ms", "data": one}
                rows.append((moment, "usdm-public", body))
        for moment, conn, body in sorted(rows, key=lambda row: row[0]):
            store.write("usdm", conn, json.dumps(body), moment + 40)
    store.close_all()


def test_the_check_confirms_what_the_live_program_said(tmp_path) -> None:
    run, raw = tmp_path / "run", tmp_path / "raw"
    write_start(run)
    broken, midnight = at("2027-02-10", "21:00"), at("2027-02-11")
    exchange = Exchange(broken - 60 * MINUTE, failed_break(broken))
    # On the lead-in day for a few minutes only, so that its order rules are asked.
    evening = Exchange(at("2027-02-09", "23:50"), exchange.shapes)
    play(run, evening, evening.start + 5 * MINUTE)
    log = play(run, exchange, midnight + 16 * MINUTE)
    (live,) = kind(log, "signal")
    recorded(raw, exchange, at("2027-02-08", "23:00"), midnight + 5 * MINUTE)

    settings = flow_paper_day.Settings(at("2027-02-10"), at("2027-03-10"))
    source = flow_paper_day.Source(raw)
    for _ in ("2027-02-09", "2027-02-10"):
        flow_paper_day.check_day(run, source, settings, "0" * 40, "s" * 64)
    flow_paper_day.write_now(run, source, settings)

    now = json.loads((run / "live" / "health.json").read_text())["wall_at"]
    body = api.answer(run, None, now)
    assert (body["status"], body["reason"]) == ("RUNNING", None)
    assert body["last_check"] == "2027-02-10"
    assert body["repairs_waiting"] == body["payment_interval_not_certain"] == []
    (signal,) = body["signals"]
    assert (signal["id"], signal["coin"]) == (live["id"], BTC)
    assert signal["confirmed"] and signal["alert"] == "published within 30 seconds"
    assert signal["flag"] == signal["live_flag"]
    ended = [one for one in signal["trades"] if one["is_final"] and one["final"]]
    assert ended
    for one in ended:  # the live result, counted from other files, is the same
        assert one["about"] == one["final"], (one["delay_seconds"], one["stop_kind"])

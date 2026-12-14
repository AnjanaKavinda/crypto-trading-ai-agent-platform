"""Focused tests for the #711 managed exits and identical re-screens.

owner-answer:711-exit-ideas (definitions in claude-question:711-exit-ideas).
All market data here is SYNTHETIC; nothing is a real price or result.
"""

from __future__ import annotations

import json
from decimal import Decimal, localcontext
from pathlib import Path

import pytest
from test_intraday_futures import PROTOCOL as TEST_IF1
from test_intraday_futures import write_margins
from test_short_term_711 import COMMIT, _setup, cells, fake_screen, git
from trading_platform_api.research import intraday_futures as if1
from trading_platform_api.research import short_term as st
from trading_platform_api.research.carry_inputs import load_margin_schedule
from trading_platform_api.research.futures_data import HOUR_MS
from trading_platform_api.research.report import StudyError

D = Decimal
NEW = "d" * 40
T0 = if1._ms("2025-06-02")


def _bar(n: int, o: str, h: str, low: str, c: str) -> if1.Bar:
    return if1.Bar(T0 + n * HOUR_MS, D(o), D(h), D(low), D(c), D(1))


def _book(tmp_path: Path) -> if1.Book:
    margins = load_margin_schedule(write_margins(tmp_path / "m.json"), TEST_IF1.symbols)
    protocol = st.coin_protocol("BTCUSDT")
    return if1.Book("I1", D(1), protocol, margins, protocol.capital_usdt)


def _step(
    book: if1.Book, state: dict, rule: dict, bar: if1.Bar
) -> if1.TradeRecord | None:
    """One bar of the managed replay (no mark: liquidation is not in play)."""
    held = book.positions["BTCUSDT"]
    held.stop = st.managed_stop(held.side, state, rule)
    book.intrabar("BTCUSDT", bar, None, HOUR_MS)
    if "BTCUSDT" in book.positions:
        st.after_bar(held.side, state, rule, bar)
        return None
    return book.trades[-1]


def _enter(book: if1.Book, bar: if1.Bar, side: int = 1) -> dict:
    book.enter("BTCUSDT", bar, side, D(2))  # 2 x ATR14 = 2, so A = 1
    held = book.positions["BTCUSDT"]
    return st.new_state(held.fill, D(2), held.stop)


def test_be_2atr_same_bar_takes_the_stop_and_moves_from_the_next_open(
    tmp_path: Path,
) -> None:
    rule = st.MANAGED_EXITS["be-2atr"]
    with localcontext() as context:
        context.prec = st.PRECISION
        # Trigger bar also touches S0: the worse outcome, out at S0.
        book = _book(tmp_path)
        state = _enter(book, _bar(0, "100", "100", "100", "100"))
        fill = state["fill"]  # 100 + 3 bps slippage
        s0 = book.positions["BTCUSDT"].stop
        assert s0 == fill - 2 and state["atr"] == 1
        expected = if1.Book.value(book.positions["BTCUSDT"], s0)
        out = _step(
            book, state, rule, _bar(0, "100", str(fill + 3), str(s0 - 1), "100")
        )
        assert out is not None and out.reason == "STOP" and out.net_return == expected
        # Trigger without touching S0: only S0 applies in the trigger bar ...
        book = _book(tmp_path)
        state = _enter(book, _bar(0, "100", "100", "100", "100"))
        level = state["fill"] + 2
        assert _step(book, state, rule, _bar(0, "100", str(level), "99", "100")) is None
        assert state["armed"]
        # ... and B = E x 1.0016 from the next bar's open: a gap below B exits
        # at the open.
        break_even = state["fill"] * D("1.0016")
        assert st.managed_stop(1, state, rule) == break_even
        out = _step(book, state, rule, _bar(1, "100", "100.1", "99.9", "100"))
        assert out is not None and out.reason == "STOP_GAP"
        # Just below the trigger never arms.
        book = _book(tmp_path)
        state = _enter(book, _bar(0, "100", "100", "100", "100"))
        below = str(state["fill"] + 2 - D("0.01"))
        assert _step(book, state, rule, _bar(0, "100", below, "99", "100")) is None
        assert not state["armed"] and st.managed_stop(1, state, rule) == state["s0"]


def test_trail_3atr_uses_highs_through_the_previous_bar(tmp_path: Path) -> None:
    rule = st.MANAGED_EXITS["trail-3atr"]
    with localcontext() as context:
        context.prec = st.PRECISION
        book = _book(tmp_path)
        state = _enter(book, _bar(0, "100", "100", "100", "100"))
        s0 = state["s0"]
        assert st.managed_stop(1, state, rule) == s0  # entry bar: H = E, S0 binds
        assert _step(book, state, rule, _bar(0, "100", "105", "99", "104")) is None
        assert st.managed_stop(1, state, rule) == D(102)  # 105 - 3A
        # A new high and the trail in one bar: the trail from bar t-1 is hit.
        out = _step(book, state, rule, _bar(1, "104", "108", "101.5", "107"))
        assert out is not None and out.reason == "STOP"
        assert out.net_return == if1.Book.value(
            if1.Position(
                1,
                D(1),
                D(1) / state["fill"],
                state["fill"],
                D(102),
                T0,
                D("0.0005"),
                D("0.0003"),
            ),
            D(102),
        )
        # Shorts mirror: L + 3A, never looser than S0.
        book = _book(tmp_path)
        state = _enter(book, _bar(0, "100", "100", "100", "100"), side=-1)
        assert _step(book, state, rule, _bar(0, "100", "101", "95", "96")) is None
        assert st.managed_stop(-1, state, rule) == D(98)


def test_a_stop_that_never_moves_reproduces_the_base_list(tmp_path: Path) -> None:
    """The managed replay keeps IF1's entries, signal exit, funding, stops and
    END_OF_SET: with the stop pinned at S0 it equals IF1's base list exactly."""
    checks, margins, window = _setup(tmp_path)
    files = checks["BTCUSDT"]
    base = st.base_trades(tmp_path, "BTCUSDT", files, window, margins)["1x"]
    assert base
    for rule in (
        {"trail_atr": D(10) ** 9},
        {"trigger_atr": D(10) ** 9, "break_even": D("0.0016")},
        {"level_atr": D(10) ** 9},
    ):
        pinned = st.managed_exit_trades(
            tmp_path, "BTCUSDT", files, window, margins, base, "x", rule=rule
        )
        assert st.trades_sha256(pinned) == st.trades_sha256(base)
    for name in st.MANAGED_EXITS:
        managed = st.exit_trades(
            tmp_path, "BTCUSDT", files, window, margins, base, name
        )
        by_entry = {t.entry_ms: t for t in base}
        assert managed and all(t.entry_ms in by_entry for t in managed)
        assert all(t.exit_ms <= by_entry[t.entry_ms].exit_ms for t in managed)
    # The existing exits are untouched by the dispatcher.
    assert (
        st.exit_trades(tmp_path, "BTCUSDT", files, window, margins, base, "base")
        is base
    )
    assert st.trades_sha256(
        st.exit_trades(tmp_path, "BTCUSDT", files, window, margins, base, "24h")
    ) == st.trades_sha256(
        st.time_exit_trades(
            tmp_path, "BTCUSDT", files, window, margins, base, 24 * HOUR_MS
        )
    )


def test_idea_file_accepts_the_two_approved_exits_only(tmp_path: Path) -> None:
    path = tmp_path / "ideas.json"
    ideas = [
        {
            "name": "taker-4-be-2atr",
            "feature": "taker_4",
            "exit": "be-2atr",
            "description": "SYNTHETIC",
        },
        {
            "name": "taker-4-trail-3atr",
            "feature": "taker_4",
            "exit": "trail-3atr",
            "description": "SYNTHETIC",
        },
    ]
    path.write_text(json.dumps({"study": st.STUDY_ID, "ideas": ideas}))
    assert [i.key for i in st.load_ideas(path)] == [
        "taker_4@be-2atr",
        "taker_4@trail-3atr",
    ]
    ideas.append(
        {
            "name": "taker-4-half",
            "feature": "taker_4",
            "exit": "half-2atr-be",
            "description": "not approved",
        }
    )
    path.write_text(json.dumps({"study": st.STUDY_ID, "ideas": ideas}))
    with pytest.raises(StudyError, match="unknown exit"):
        st.load_ideas(path)


# ------------------------------------------------------- re-screen at a commit


def _logged(tmp_path: Path) -> tuple[Path, st.Idea, dict]:
    out = tmp_path / "out"
    (out / "screens").mkdir(parents=True)
    body = {
        **fake_screen(
            "taker_1",
            "base",
            {"T1": cells("-0.001"), "T2": cells("0"), "T3": cells("0.002")},
        ),
        "idea": {"name": "t"},
        "code_commit": COMMIT,
    }
    path, digest = st.write_screen(out / "screens", "t", st._dump(body))
    st.append_log(
        out,
        {
            "name": "t",
            "key": "taker_1@base",
            "code_commit": COMMIT,
            "inputs_sha256": "i" * 64,
            "description": "SYNTHETIC",
            "screen_file": f"screens/{path.name}",
            "screen_sha256": digest,
        },
    )
    return out, st.Idea("t", "taker_1", "base", "SYNTHETIC"), body


def test_identical_rescreen_at_a_new_commit_is_accepted_and_graduates(
    tmp_path: Path,
) -> None:
    out, idea, body = _logged(tmp_path)
    log = st.read_log(out)
    st.check_cap(log, [idea], NEW)  # no longer refused before screening
    text = st._dump({**body, "code_commit": NEW})
    found = st.check_rescreens(out, log, [(idea, text)], NEW)
    assert found["t"]["code_commit"] == COMMIT
    assert found["t"]["screen_sha256"] == log[0]["screen_sha256"]
    assert st.check_rescreens(out, log, [(idea, st._dump(body))], COMMIT) == {}
    # Logged with both commits; graduate then reads the re-screen, one commit.
    path, digest = st.write_screen(out / "screens", "t", text)
    st.append_log(
        out,
        {
            **{k: v for k, v in log[0].items() if k != "prev_sha256"},
            "code_commit": NEW,
            "screen_file": f"screens/{path.name}",
            "screen_sha256": digest,
            "rescreen_of": found["t"],
        },
    )
    (out / st.BASE_TRADES_NAME).write_text(
        json.dumps({"code_commit": NEW, "inputs_sha256": "i" * 64})
    )
    record, _digest = st.run_graduate(out, repo=tmp_path, git=git)
    assert record["ideas_screened"] == 1 and record["graduates"] is True
    assert record["ideas"][0]["screen_sha256"] == digest


def test_changed_rescreen_at_a_new_commit_is_refused(tmp_path: Path) -> None:
    out, idea, body = _logged(tmp_path)
    changed = {**body, "code_commit": NEW, "cuts": ["0", "2"]}
    with pytest.raises(StudyError, match="a changed variant is a new idea"):
        st.check_rescreens(out, st.read_log(out), [(idea, st._dump(changed))], NEW)
    assert len(st.read_log(out)) == 1  # nothing written
    edited = out / st.read_log(out)[0]["screen_file"]
    edited.write_text(edited.read_text().replace('"t"', '"u"'))
    with pytest.raises(StudyError, match="changed after it was logged"):
        st.check_rescreens(
            out, st.read_log(out), [(idea, st._dump({**body, "code_commit": NEW}))], NEW
        )

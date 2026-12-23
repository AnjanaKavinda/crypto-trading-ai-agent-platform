"""practice-signal-runners-v1: features, recipe, freeze, gate and forward rules (#516).

Every candle, funding rate, signal, trade and report here is SYNTHETIC, and
the public archive is a dictionary: nothing is downloaded and no figure is
real. The synthetic market and the targets study's stages come from that
study's own tests.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import test_signal_targets_516 as tt
from trading_platform_api.practice_signals import rules
from trading_platform_api.practice_signals.rules import Bar
from trading_platform_api.research import signal_runners as sr
from trading_platform_api.research import signal_targets as st
from trading_platform_api.research import signal_targets_run as run

D = Decimal
COMMIT = tt.COMMIT
REPO = tt.REPO
H4 = timedelta(hours=4)
T0 = datetime(2024, 3, 5, 12, tzinfo=UTC)  # a SYNTHETIC setup close


# ---- the pinned text and numbers ------------------------------------------------------


def test_the_approved_text_and_its_numbers_are_pinned(monkeypatch: Any) -> None:
    sr.check_protocol(REPO)
    text = (REPO / sr.PROTOCOL_PATH).read_text("utf-8")
    assert "<!-- claude-question:signal-runners-prereg -->" in text
    assert "### 4. Step 2: one score, by this recipe" in text
    assert "## How the build reads the text" in text
    # The numbers the text marks with a dagger.
    assert (
        sr.C["qualify_difference_r"] == "0.05" and sr.C["qualify_bin_trades"] == "300"
    )
    assert sr.C["qualify_years"] == "2" and sr.YEARS == (2022, 2023, 2024)
    assert sr.C["selected_share_min"] == "0.10" and sr.C["score_features_max"] == "2"
    assert sr.C["gate_selected_min"] == "300" and sr.C["forward_selected_min"] == "400"
    assert (sr.SEED, sr.RESAMPLES) == (20261223, 140_000)
    assert sr.LEVEL == D("0.05") / 70
    assert [name for name, _ in sr.FEATURES.values()] == [
        "Higher-timeframe trend",
        "Bitcoin's direction",
        "Volatility regime",
        "Path to the target",
        "Setup-candle delta",
        "Funding",
        "Session",
        "Group size",
    ]
    monkeypatch.setitem(sr.CONSTANTS, "qualify_bin_trades", "100")
    with pytest.raises(sr.RunnersError, match="RULES_CHANGED"):
        sr.check_protocol(REPO)


def test_a_changed_text_is_refused(tmp_path: Path) -> None:
    target = tmp_path / sr.PROTOCOL_PATH
    target.parent.mkdir(parents=True)
    target.write_text((REPO / sr.PROTOCOL_PATH).read_text("utf-8") + "\nA new rule.\n")
    with pytest.raises(sr.RunnersError, match="PROTOCOL_CHANGED"):
        sr.check_protocol(tmp_path)
    with pytest.raises(sr.RunnersError, match="cannot be read"):
        sr.check_protocol(tmp_path / "nowhere")


def test_the_frozen_files_are_the_code_that_makes_signals_features_and_tests() -> None:
    found = sr.frozen_files(REPO)
    assert set(found) == set(sr.FROZEN_FILES)
    names = {Path(name).name for name in found}
    assert names == {
        "rules.py",
        "indicators.py",
        "signal_targets.py",
        "signal_targets_run.py",
        "signal_runners.py",
    }
    assert all(len(digest) == 64 for digest in found.values())


# ---- the features ---------------------------------------------------------------------


def candles(
    closes: list[Any], start: datetime, step: timedelta, spread: Any = 1, **change: Any
) -> list[Bar]:
    """SYNTHETIC candles, one after another, closing at ``closes``."""
    out = []
    for i, close in enumerate(closes):
        c = D(str(close))
        out.append(
            Bar(
                start + i * step,
                c,
                c + D(str(spread)),
                c - D(str(spread)),
                c,
                D(100),
                D(50),
            )
        )
    return [tt.replace(b, **change) for b in out] if change else out


def test_simple_bins() -> None:
    def hour(value: int) -> str:
        return sr.session(datetime(2024, 1, 1, value, tzinfo=UTC))

    assert [hour(h) for h in (0, 7, 8, 12, 13, 20, 21, 23)] == [
        "00-08",
        "00-08",
        "08-13",
        "08-13",
        "13-21",
        "13-21",
        "21-24",
        "21-24",
    ]
    assert [sr.path_bin(n) for n in (0, 1, 2, 5)] == [
        "none",
        "one",
        "two or more",
        "two or more",
    ]
    assert [sr.group_bin(n) for n in (0, 1, 2, 3, 9)] == [
        "none",
        "one or two",
        "one or two",
        "three or more",
        "three or more",
    ]


def test_group_size_counts_other_coins_at_the_same_close_timeframe_and_side() -> None:
    def made(coin: str, **change: Any) -> st.Signal:
        return tt.sig(coin=coin, **change)

    later = tt.T0 + timedelta(minutes=15)
    signals = [
        made("BTCUSDT"),
        made("ETHUSDT"),
        made("SOLUSDT", state="CANCELLED"),  # created, never entered: it counts
        made("BNBUSDT", timeframe="1h"),  # another timeframe
        made("XRPUSDT", closed_at=later),  # another close
        tt.sig("SHORT", coin="DOGEUSDT"),  # the other direction
    ]
    sizes = sr.group_sizes(signals)
    assert [sizes[s.key] for s in signals] == [2, 2, 2, 0, 0, 0]


def test_the_volatility_figure_and_its_top_third() -> None:
    step = rules.STEP["1h"]
    bars = candles([100 + i for i in range(40)], T0, step, spread=2)
    series = sr.volatility_series(bars, step)
    # Every range is 4 (high - low); 14 ranges are needed: the 15th candle.
    assert series[:14] == [None] * 14
    assert series[14] == D(4) / bars[14].close and series[39] == D(4) / bars[39].close
    # A missing candle restarts it.
    holed = bars[:20] + bars[21:]
    again = sr.volatility_series(holed, step)
    assert (
        again[19] is not None and again[20:34] == [None] * 14 and again[34] is not None
    )
    # Top third: fewer than one third of the 200 before are at or above.
    before = [D(i) for i in range(200)]  # 0 .. 199
    assert sr.top_third(D("133.5"), before)  # 66 of 200 at or above
    assert not sr.top_third(D("132.5"), before)  # 67 of 200
    assert not sr.top_third(D(133), before)  # a tie counts against: 67 at or above


def test_the_run_of_closed_candles() -> None:
    day = datetime(2024, 3, 1, tzinfo=UTC)
    four = candles(list(range(100, 118)), day, H4)  # three days
    opens = [bar.open_time for bar in four]
    at = day + timedelta(
        hours=30
    )  # 06:00 on the second day: last closed opens at 00:00
    found = sr.closed_run(four, opens, H4, at)
    assert found[-1].open_time == day + timedelta(hours=24) and len(found) == 7
    # A gap: only the unbroken run that ends at the last closed candle.
    holed = four[:3] + four[4:]
    found = sr.closed_run(holed, [b.open_time for b in holed], H4, at)
    assert [b.open_time for b in found] == [day + n * H4 for n in (4, 5, 6)]
    # The last closed candle itself is missing: nothing can be said.
    missing = four[:6] + four[7:]
    assert sr.closed_run(missing, [b.open_time for b in missing], H4, at) == []


def test_a_trend_on_2022_01_01_uses_500_candles_of_indicator_history(
    monkeypatch: Any,
) -> None:
    # SYNTHETIC: the study's own 4h candles start on 2021-11-01 (366 by the
    # new year); the earlier ones, from 2021-10-01, are indicator history. The
    # 1D candles start on 2020-08-01.
    new_year = datetime(2022, 1, 1, tzinfo=UTC)
    own_start = datetime(2021, 11, 1, tzinfo=UTC)
    own = candles([100] * 400, own_start, H4)
    earlier = candles([100] * 186, datetime(2021, 10, 1, tzinfo=UTC), H4)
    daily = candles([100] * 530, datetime(2020, 8, 1, tzinfo=UTC), timedelta(days=1))
    quarter = candles([100] * 4, new_year, rules.STEP["15m"])
    hourly = candles([100] * 4, new_year, rules.STEP["1h"])
    held = Held({"15m": quarter, "1h": hourly, "4h": own})
    seen: list[list[Bar]] = []
    monkeypatch.setattr(rules, "trend", lambda bars: seen.append(list(bars)) or "FLAT")

    full = sr.CoinData(held, [], [], earlier, daily)  # type: ignore[arg-type]
    full.trend("4h", new_year)
    full.trend("1d", new_year)
    four, days = seen
    assert len(four) == 500 == int(rules.T["trend_candles"])
    assert four[0].open_time == datetime(2021, 10, 9, 16, tzinfo=UTC)
    assert four[-1].open_time == new_year - H4  # the last candle closed by then
    assert len(days) == 500 and days[0].open_time == datetime(2020, 8, 19, tzinfo=UTC)
    assert days[-1].open_time == datetime(2021, 12, 31, tzinfo=UTC)
    # Without the earlier candles the 4h trend would rest on 366.
    seen.clear()
    sr.CoinData(held, [], [], (), daily).trend("4h", new_year)  # type: ignore[arg-type]
    assert len(seen[0]) == 366
    # A coin listed later uses all it has, as v1 does: 40 daily candles here.
    seen.clear()
    listed_late = daily[478:518]  # 2021-11-22 to 2021-12-31
    sr.CoinData(held, [], [], earlier[-10:], listed_late).trend("1d", new_year)  # type: ignore[arg-type]
    assert len(seen[0]) == 40
    # The earlier candles are history only: the study's own series is unchanged,
    # and they may not overlap it.
    assert full.bars["4h"] == own and "1d" not in full.bars
    with pytest.raises(sr.RunnersError, match="overlap"):
        sr.with_earlier(own[:3], own)
    # Bitcoin's direction gets the same history: 500 candles for its EMA 50.
    bitcoin = sr.with_earlier(earlier, own)
    run = sr.closed_run(bitcoin, [b.open_time for b in bitcoin], H4, new_year)
    assert len(run) == 500 and run[0].open_time == datetime(2021, 10, 9, 16, tzinfo=UTC)


class Held:
    """A SYNTHETIC stand-in for the targets study's archive: its candles."""

    def __init__(self, series: dict[str, list[Bar]]) -> None:
        self._series, self.coin = series, "SOLUSDT"

    def series(self, interval: str) -> list[Bar]:
        return self._series[interval]


def coin_data(
    hourly: list[Bar] | None = None,
    four: list[Bar] | None = None,
    bitcoin: list[Bar] | None = None,
    funding: list[tuple[datetime, Decimal]] | None = None,
    daily: list[Bar] | None = None,
) -> sr.CoinData:
    """SYNTHETIC: 300 rising 1h candles ending at T0, 600 rising 4h candles and
    600 rising 1D candles, so both trends are UP, unless given otherwise."""
    step, day = rules.STEP["1h"], timedelta(days=1)
    hourly = hourly or candles(
        [100 + i * D("0.1") for i in range(300)], T0 - 300 * step, step
    )
    four = four or candles([50 + i * D("0.1") for i in range(600)], T0 - 600 * H4, H4)
    if daily is None:
        daily = candles(
            [50 + i * D("0.1") for i in range(600)], T0.replace(hour=0) - 600 * day, day
        )
    quarter = candles([100] * 4, T0 - timedelta(hours=1), rules.STEP["15m"])
    held = Held({"15m": quarter, "1h": hourly, "4h": four})
    return sr.CoinData(  # type: ignore[arg-type]
        held, bitcoin if bitcoin is not None else four, funding or [], (), daily
    )


def signal(side: str = "LONG", **change: Any) -> st.Signal:
    return tt.sig(side, timeframe="1h", setup="S2", closed_at=T0, **change)


def test_feature_1_is_v1s_own_trend_point() -> None:
    rising = coin_data()
    assert rising.trend("4h", T0) == "UP" and rising.trend("1d", T0) == "UP"
    assert rising.features(signal())[1] == "earned"
    assert rising.features(signal("SHORT"))[1] == "not"  # trading against the 4h trend
    # Too little history for the 1D trend (under 50 daily candles): no point.
    day, midnight = timedelta(days=1), T0.replace(hour=0)
    short = coin_data(
        daily=candles([50 + i for i in range(40)], midnight - 40 * day, day)
    )
    assert short.trend("4h", T0) == "UP" and short.trend("1d", T0) == "UNKNOWN"
    assert short.features(signal())[1] == "not"
    # The 1D trend against the trade: no point, though the 4h trend is with it.
    falling = candles([900 - i for i in range(600)], midnight - 600 * day, day)
    turned = coin_data(daily=falling)
    assert (turned.trend("4h", T0), turned.trend("1d", T0)) == ("UP", "DOWN")
    assert turned.features(signal())[1] == "not"
    # Today's 1D candle has not closed: it is not used.
    assert turned.trend_bars["1d"][-1].open_time == midnight - day


def test_feature_2_is_bitcoins_last_closed_4h_candle_against_its_ema_50() -> None:
    above = coin_data()  # Bitcoin rising: its close is above its EMA 50
    assert above.bitcoin_side(T0) == 1
    assert above.features(signal())[2] == "agrees"
    assert above.features(signal("SHORT"))[2] == "does not"
    falling = candles([900 - i for i in range(600)], T0 - 600 * H4, H4)
    below = coin_data(bitcoin=falling)
    assert below.features(signal("SHORT"))[2] == "agrees"
    assert below.features(signal())[2] == "does not"
    level = coin_data(bitcoin=candles([100] * 600, T0 - 600 * H4, H4))
    assert level.features(signal())[2] == "does not"  # on the EMA: no direction
    assert level.features(signal("SHORT"))[2] == "does not"
    few = coin_data(bitcoin=candles([100 + i for i in range(40)], T0 - 40 * H4, H4))
    assert few.features(signal())[2] == sr.UNKNOWN  # under 50 candles
    # Only candles closed by the setup close are used.
    late = [*falling[:-1], tt.replace(falling[-1], open_time=T0)]  # not closed yet
    assert (
        coin_data(bitcoin=late).bitcoin_side(T0) is None
    )  # the last closed is missing


def test_feature_3_ranks_the_signal_candle_among_the_200_before() -> None:
    step = rules.STEP["1h"]
    start = T0 - 300 * step
    calm = candles([100] * 300, start, step, spread=1)
    wild = [*calm[:-20], *candles([100] * 20, start + 280 * step, step, spread=5)]
    assert coin_data(hourly=wild).features(signal())[3] == "top third"
    quiet = [
        *candles([100] * 280, start, step, spread=5),
        *candles([100] * 20, start + 280 * step, step, spread=1),
    ]
    assert coin_data(hourly=quiet).features(signal())[3] == "not"
    # A candle missing inside the 201 needed: unknown.
    holed = calm[:200] + calm[201:]
    assert coin_data(hourly=holed).features(signal())[3] == sr.UNKNOWN
    # The setup candle itself must be there.
    with pytest.raises(sr.RunnersError, match="setup candle"):
        coin_data(hourly=calm[:-1]).features(signal())


def test_feature_5_is_v1s_second_order_flow_point_on_the_setup_candle() -> None:
    step = rules.STEP["1h"]
    base = candles([100] * 300, T0 - 300 * step, step)

    def with_last(taker: Any, before: Any = 50) -> sr.CoinData:
        bars = [
            *base[:-2],
            tt.replace(base[-2], taker_buy=D(str(before))),
            tt.replace(base[-1], taker_buy=D(str(taker))),
        ]
        return coin_data(hourly=bars)

    # S2: the delta share of the sweep candle, in the signal's direction, at
    # least +0.05. Volume 100: 52.5 bought is +0.05; 52.4 is +0.048.
    assert with_last("52.5").features(signal())[5] == "earned"
    assert with_last("52.4").features(signal())[5] == "not"
    assert with_last("47.5").features(signal("SHORT"))[5] == "earned"  # mirrored
    assert with_last("52.5").features(signal("SHORT"))[5] == "not"
    # S1: the candle after the aggression turned at least +0.10 the other way.
    s1 = tt.sig(timeframe="1h", setup="S1", closed_at=T0)
    assert with_last("55", before=20).features(s1)[5] == "earned"
    assert with_last("54.9", before=20).features(s1)[5] == "not"
    # S3: at least 0.20 one-sided pressure against, absorbed.
    s3 = tt.sig(timeframe="1h", setup="S3", closed_at=T0)
    assert with_last("40").features(s3)[5] == "earned"
    assert with_last("40.1").features(s3)[5] == "not"
    assert with_last("52.5").features(signal())[5] == (
        "earned"
        if rules._flow("S2", [with_last("52.5").bars["1h"][-1]], D(1))[1][0]
        else "not"
    )


def test_feature_6_is_the_last_funding_rate_settled_before_the_close() -> None:
    def data(*rows: tuple[datetime, str]) -> sr.CoinData:
        return coin_data(funding=[(at, D(rate)) for at, rate in rows])

    earlier, eight = T0 - timedelta(hours=8), timedelta(hours=8)
    negative = data((earlier - eight, "0.0003"), (earlier, "-0.0001"))
    assert negative.features(signal())[6] == "crowd on the other side"
    assert negative.features(signal("SHORT"))[6] == "otherwise"
    positive = data((earlier, "0.0001"))
    assert positive.features(signal("SHORT"))[6] == "crowd on the other side"
    assert positive.features(signal())[6] == "otherwise"
    assert data((earlier, "0")).features(signal())[6] == "otherwise"
    # A settlement at the close itself is not before it.
    at_close = data((earlier, "0.0001"), (T0, "-0.0001"))
    assert at_close.features(signal())[6] == "otherwise"
    assert data().features(signal())[6] == sr.UNKNOWN  # none settled yet
    assert data((T0 + eight, "-0.0001")).features(signal())[6] == sr.UNKNOWN


def test_features_4_and_7_come_from_the_signal_itself() -> None:
    held = coin_data()
    two = (("prior_day_high", D(103)), ("hours48_high", D(104)))
    assert held.features(signal(in_the_way=two))[4] == "two or more"
    assert held.features(signal(in_the_way=two[:1]))[4] == "one"
    found = held.features(signal())
    assert found[4] == "none" and found[7] == "08-13"  # the close is at 12:00 UTC
    assert set(found) == {1, 2, 3, 4, 5, 6, 7}  # 8 needs every coin's list


# ---- exploration and the recipe --------------------------------------------------------


def trade(
    year: int,
    r: Any,
    reason: str = "STOP",
    number: int = 0,
    selected_bins: dict[int, str] | None = None,
    **features: str,
) -> sr.Trade:
    """One SYNTHETIC entered trade. Features not named take their last bin."""
    held = {n: bins[-1] for n, (_, bins) in sr.FEATURES.items()}
    held.update({int(key[1:]): value for key, value in features.items()})
    held.update(selected_bins or {})
    at = datetime(year, 1, 1, tzinfo=UTC) + timedelta(hours=number)
    value = D(str(r))
    return sr.Trade(
        "BTCUSDT",
        "1h",
        "S2",
        "LONG",
        at,
        held,
        True,
        at,
        reason,
        value,
        value - D("0.05"),
    )


def block(
    count: int, r: Any, years: tuple[int, ...] = (2022, 2023, 2024), **features: str
) -> list[sr.Trade]:
    """``count`` SYNTHETIC trades with the same R, spread over the years."""
    return [trade(years[i % len(years)], r, number=i, **features) for i in range(count)]


def test_the_exploration_figures_of_a_bin() -> None:
    trades = [
        trade(2022, "3", "TARGET"),
        trade(2022, "-1", "STOP"),
        trade(2023, "-1", "STOP"),
        trade(2024, "0.2", "TIME_EXIT"),
    ]
    found = sr.cell(trades)
    assert found["entered"] == 4
    assert (found["runner_share"], found["stop_share"], found["time_out_share"]) == (
        "25.0",
        "50.0",
        "25.0",
    )
    assert found["average_r"] == "0.3000"
    low, high = (D(x) for x in found["average_r_range"])
    assert low < D("0.3") < high
    assert sr.cell([])["average_r"] is None and sr.cell([])["entered"] == 0
    table = sr.feature_table([*trades, trade(2023, "1", f1="earned")], 1)
    assert table["bins"]["not"]["overall"]["entered"] == 4
    assert table["bins"]["earned"]["by_year"]["2023"]["entered"] == 1
    assert table["bins"]["not"]["by_year"]["2022"]["entered"] == 2
    assert table["bins"]["unknown"]["overall"]["entered"] == 0
    not_entered = sr.Trade("BTCUSDT", "1h", "S2", "LONG", T0, trades[0].features, False)
    assert sr.feature_table([not_entered], 1)["bins"]["not"]["overall"]["entered"] == 0


def test_a_feature_qualifies_at_the_three_limits() -> None:
    # SYNTHETIC: 300 trades in each bin of feature 1; the best is 0.05R ahead.
    good = block(300, "0.05", f1="earned") + block(300, "0", f1="not")
    found = sr.qualify(good, 1)
    assert (
        found["qualifies"]
        and found["best_bin"] == "earned"
        and found["worst_bin"] == "not"
    )
    assert (
        D(found["difference_r"]) == D("0.05") and found["years_best_beats_worst"] == 3
    )
    assert (found["trades_best"], found["trades_worst"]) == (300, 300)
    # A difference just under 0.05R does not qualify.
    near = block(300, "0.0499", f1="earned") + block(300, "0", f1="not")
    assert not sr.qualify(near, 1)["qualifies"]
    assert "under 0.05R" in sr.qualify(near, 1)["why"]
    # 299 trades in a bin do not qualify.
    thin = block(299, "0.5", f1="earned") + block(300, "0", f1="not")
    assert "fewer than 300" in sr.qualify(thin, 1)["why"]
    # The best bin must beat the worst in two of the three years.
    two = (
        block(200, "1", (2022, 2023), f1="earned")
        + block(100, "-0.5", (2024,), f1="earned")
        + block(300, "0", f1="not")
    )
    assert (
        sr.qualify(two, 1)["qualifies"]
        and sr.qualify(two, 1)["years_best_beats_worst"] == 2
    )
    one = (
        block(100, "3", (2022,), f1="earned")
        + block(200, "-0.5", (2023, 2024), f1="earned")
        + block(300, "0", f1="not")
    )
    found = sr.qualify(one, 1)
    assert D(found["difference_r"]) > D("0.05") and found["years_best_beats_worst"] == 1
    assert not found["qualifies"] and "fewer than two years" in found["why"]
    # Unknown values are in no bin; a feature with one bin in use cannot qualify.
    alone = block(600, "1", f1="earned") + block(300, "5", f1=sr.UNKNOWN)
    assert sr.qualify(alone, 1)["why"] == "fewer than two bins hold a trade"


def test_best_and_worst_are_taken_over_all_of_a_features_bins() -> None:
    # SYNTHETIC: feature 7 has four bins. The best ("00-08") is small, so the
    # feature does not qualify, although two large bins differ by 0.3R.
    trades = (
        block(50, "2", f7="00-08")
        + block(400, "0.3", f7="08-13")
        + block(400, "0", f7="13-21")
        + block(400, "0.1", f7="21-24")
    )
    found = sr.qualify(trades, 7)
    assert (found["best_bin"], found["worst_bin"]) == ("00-08", "13-21")
    assert not found["qualifies"] and "fewer than 300" in found["why"]


def scored(count: int, r: Any, f1: str, f2: str, f3: str = "not") -> list[sr.Trade]:
    return block(count, r, f1=f1, f2=f2, f3=f3)


def test_the_recipe_orders_by_difference_and_selects_the_best_bins() -> None:
    # SYNTHETIC: feature 2 separates by 0.4R, feature 1 by 0.2R; nothing else.
    trades = (
        scored(400, "0.5", "earned", "agrees")
        + scored(400, "0.1", "not", "agrees")
        + scored(400, "-0.1", "earned", "does not")
        + scored(400, "-0.1", "not", "does not")
    )
    found = sr.recipe(trades)
    assert found["status"] == "SCORE" and found["qualifying"] == [2, 1]
    assert found["score"] == [
        {"feature": 2, "name": "Bitcoin's direction", "best_bin": "agrees"},
        {"feature": 1, "name": "Higher-timeframe trend", "best_bin": "earned"},
    ]
    assert found["development_selected"] == 400 and found["development_entered"] == 1600
    chosen = [t for t in trades if sr.selected(t, found["score"])]
    assert {(t.features[1], t.features[2]) for t in chosen} == {("earned", "agrees")}
    # An unknown value in a score feature is never selected.
    unknown = trade(2022, "1", f1="earned", f2=sr.UNKNOWN)
    assert not sr.selected(unknown, found["score"])


def test_the_recipe_uses_at_most_two_features_and_breaks_ties_by_number() -> None:
    # SYNTHETIC: features 1, 2 and 3 each separate by exactly 0.2R.
    trades = []
    for f1 in ("earned", "not"):
        for f2 in ("agrees", "does not"):
            for f3 in ("top third", "not"):
                good = (f1 == "earned") + (f2 == "agrees") + (f3 == "top third")
                trades += scored(300, D("0.2") * good, f1, f2, f3)
    found = sr.recipe(trades)
    assert found["qualifying"] == [1, 2, 3]  # equal differences: the lower number first
    assert [part["feature"] for part in found["score"]] == [1, 2]


def test_the_recipe_falls_back_to_the_first_feature_under_ten_percent() -> None:
    # SYNTHETIC: both qualify, but only 300 of 3,300 trades are in both best bins.
    trades = (
        scored(300, "1", "earned", "agrees")
        + scored(1500, "0.4", "earned", "does not")
        + scored(1500, "0", "not", "does not")
        + scored(300, "0.5", "not", "agrees")
    )
    # Feature 1: 0.5 against 0.083. Feature 2: 0.75 against 0.2.
    found = sr.recipe(trades)
    assert found["qualifying"] == [2, 1]
    assert [part["feature"] for part in found["score"]] == [2]
    assert "under 10%" in found["note"] and found["development_selected"] == 600
    # Exactly 10% keeps both.
    exact = trades[:300] + trades[300:3000]  # 300 of 3,000
    assert len(sr.recipe(exact)["score"]) == 2


def test_the_recipe_stops_the_study_when_nothing_qualifies() -> None:
    found = sr.recipe(block(900, "0.1"))
    assert found["status"] == "NOT_SHOWN" and found["score"] == []
    assert found["why"] == "nothing separates on development"
    only = sr.recipe(block(400, "0.5", f4="none") + block(400, "0", f4="one"))
    assert [part["feature"] for part in only["score"]] == [4]  # one qualifies: it alone


# ---- the gate ---------------------------------------------------------------------------

SCORE = [{"feature": 1, "name": "Higher-timeframe trend", "best_bin": "earned"}]


def gate_trades(count: int, r: Any, rest: Any = "-0.2") -> list[sr.Trade]:
    return block(count, r, (2025, 2026), f1="earned") + block(500, rest, (2025, 2026))


def test_the_gate_can_only_stop_the_study() -> None:
    found = sr.gate(gate_trades(300, "0.2"), SCORE)
    assert found["result"] == "CONTINUE" and found["selected"] == 300
    assert all(found["checks"].values())
    # 299 selected trades.
    found = sr.gate(gate_trades(299, "0.2"), SCORE)
    assert found["result"] == "NOT_SHOWN"
    assert not found["checks"]["at least 300 selected entered trades"]
    # Above zero at 1x but not at 1.5x costs (a SYNTHETIC trade loses 0.05R more).
    found = sr.gate(gate_trades(300, "0.05"), SCORE)
    assert found["checks"]["selected average R above zero at x1"]
    assert not found["checks"]["selected average R above zero at x1_5"]
    assert found["result"] == "NOT_SHOWN"
    # Exactly zero is not above zero.
    assert sr.gate(gate_trades(300, "0"), SCORE)["result"] == "NOT_SHOWN"
    # Positive, but not above the unselected trades.
    found = sr.gate(gate_trades(300, "0.2", rest="0.3"), SCORE)
    assert not found["checks"]["selected average above the unselected at x1"]
    assert found["result"] == "NOT_SHOWN"
    # Trades that did not enter are not counted.
    waiting = [tt.replace(t, entered=False) for t in gate_trades(300, "0.2")[:10]]
    assert sr.gate([*waiting, *gate_trades(290, "0.2")], SCORE)["selected"] == 290


# ---- the forward test's rules ---------------------------------------------------------


def test_the_forward_window_and_when_the_one_test_may_run() -> None:
    posted = date(2026, 12, 24)
    assert sr.forward_start(posted) == date(2026, 12, 25)  # the first UTC day after
    assert sr.forward_deadline(posted) == date(2028, 12, 24)  # 24 months
    assert sr.forward_ready(399, date(2027, 9, 30), posted) == "WAIT"
    assert sr.forward_ready(400, date(2027, 9, 30), posted) == "RUN"
    assert sr.forward_ready(399, date(2028, 12, 31), posted) == "UNDERPOWERED"
    assert sr.forward_ready(400, date(2028, 12, 31), posted) == "RUN"


def forward(
    selected_r: list[str], rest_r: list[str], weeks: int = 40
) -> list[sr.Trade]:
    """SYNTHETIC forward trades: the R values cycle; entries spread over weeks."""
    start = datetime(2027, 1, 4, tzinfo=UTC)
    out = []
    for group, values, count in (("earned", selected_r, 400), ("not", rest_r, 800)):
        for i in range(count):
            at = start + timedelta(days=7 * (i % weeks), hours=i % 100)
            value = D(values[i % len(values)])
            out.append(
                sr.Trade(
                    "BTCUSDT",
                    "1h",
                    "S2",
                    "LONG",
                    at,
                    trade(2027, 0, f1=group).features,
                    True,
                    at,
                    "STOP",
                    value,
                    value - D("0.05"),
                )
            )
    return out


def test_the_forward_verdicts() -> None:
    # SYNTHETIC: selected trades clearly profitable and clearly better.
    found = sr.judge_forward(
        forward(["1.5", "-1", "1"], ["-1", "0.5", "-0.5"]), SCORE, 400
    )
    assert found["verdict"] == "SELECTS_PROFITABLY" and all(found["tests"].values())
    assert (found["selected"], found["unselected"]) == (400, 800)
    assert found["level"] == "5% / 70" and found["seed"] == 20261223
    # Better than the rest, but losing money: SEPARATES_ONLY.
    found = sr.judge_forward(forward(["-0.1"], ["-1", "-0.9"]), SCORE, 400)
    assert found["tests"] == {
        "T1 Profitable": False,
        "T2 Separates": True,
        "T3 Not luck of the draw": True,
    }
    assert found["verdict"] == "SEPARATES_ONLY"
    # Profitable only before the dearer costs: T1 fails on its second half.
    found = sr.judge_forward(forward(["0.04"], ["-1"]), SCORE, 400)
    assert (
        not found["tests"]["T1 Profitable"]
        and D(found["lower_bound_selected_average"]) > 0
    )
    # No difference from the rest: NOT_SHOWN.
    same = ["1", "-1", "0.5", "-0.6"]
    found = sr.judge_forward(forward(same, same), SCORE, 400)
    assert found["verdict"] == "NOT_SHOWN" and not found["tests"]["T2 Separates"]
    # The test is run only at 400 selected trades.
    with pytest.raises(sr.RunnersError, match="only at 400"):
        sr.judge_forward(forward(same, same)[:399], SCORE, 400)


def test_the_week_bootstrap_and_the_random_selections_are_fixed_by_the_seed() -> None:
    trades = forward(["1.5", "-1", "1"], ["-1", "0.5", "-0.5"])
    weeks = sr._weeks(trades, SCORE)
    assert len(weeks) == 40 and sum(w[1] for w in weeks) == 400
    assert sum(w[3] for w in weeks) == 800
    first = sr.week_bounds(weeks, 700)
    assert first == sr.week_bounds(weeks, 700)  # the same seed, the same bounds
    mean = sum((w[0] for w in weeks), D(0)) / 400
    assert first[0] < mean  # a lower bound
    # The bound is the draw at int(5% / 70 x resamples): the lowest of 700.
    assert int(sr.LEVEL * 700) == 0 and int(sr.LEVEL * sr.RESAMPLES) == 100
    values = [D(i % 7) for i in range(1200)]
    bar = sr.random_percentile(values, 400)
    assert bar == sr.random_percentile(values, 400) and D(2) < bar < D(4)


# ---- the stages, on the targets study's SYNTHETIC archive ------------------------------


def funding_zip(rows: list[tuple[datetime, str]]) -> bytes:
    text = "calc_time,funding_interval_hours,last_funding_rate\n" + "".join(
        f"{int(at.timestamp()) * 1000},8,{rate}\n" for at, rate in rows
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("funding.csv", text)
    return buffer.getvalue()


def served_history() -> dict[str, bytes]:
    """SYNTHETIC trend history: the 4h candles of the month before the study's
    own, and the 1D candles of its month. Earlier months are not published."""
    served: dict[str, bytes] = {}
    november = tt.steady("4h", datetime(2026, 11, 1, tzinfo=UTC), tt.START, 100, 110)
    december = [bar for bar in tt.market()["1d"] if bar.open_time >= tt.START]
    for interval, month, bars in (
        ("4h", "2026-11", november),
        ("1d", "2026-12", december),
    ):
        body = tt.zipped("BTCUSDT", interval, month, bars)
        url = f"{sr.HISTORY_ARCHIVE}/BTCUSDT/{interval}/BTCUSDT-{interval}-{month}.zip"
        served[url] = body
        served[url + ".CHECKSUM"] = (
            f"{hashlib.sha256(body).hexdigest()}  x.zip\n".encode()
        )
    return served


def served_all() -> dict[str, bytes]:
    return served_funding() | served_history()


def served_funding() -> dict[str, bytes]:
    start = datetime(2026, 12, 1, tzinfo=UTC)
    rows = [(start + timedelta(hours=8 * i), "-0.0001") for i in range(93)]
    body = funding_zip(rows)
    url = f"{sr.FUNDING_ARCHIVE}/BTCUSDT/BTCUSDT-fundingRate-2026-12.zip"
    check = f"{hashlib.sha256(body).hexdigest()}  x.zip\n".encode()
    return {url: body, url + ".CHECKSUM": check}


@pytest.fixture(scope="module")
def study(tmp_path_factory: Any, published: dict[str, bytes]) -> Iterator[Path]:
    """The targets study run to its end on its SYNTHETIC archive (one coin,
    one month: one v1 signal in "development", one in "sealed"), and the
    funding files fetched."""
    root = tmp_path_factory.mktemp("runners")
    patch = pytest.MonkeyPatch()
    tt.shrink(patch)
    data, out = root / "data", root / "targets"
    run.run_fetch(data, out, COMMIT, published.get, lambda: tt.TICKS)
    run.run_counts(data, out, COMMIT)
    run.run_bands(data, out, COMMIT)
    run.run_development(data, out, COMMIT)
    _, posted = run.run_freeze(data, out, COMMIT)
    run.run_sealed(data, out, COMMIT, posted)
    sr.run_fetch(data, root / "out", out, COMMIT, served_all().get)
    yield root
    patch.undo()


published = tt.published


def copy_of(study: Path, tmp_path: Path) -> tuple[Path, Path, Path]:
    shutil.copytree(study, tmp_path / "copy")
    return (
        tmp_path / "copy" / "data",
        tmp_path / "copy" / "out",
        tmp_path / "copy" / "targets",
    )


def test_funding_files_are_checked_kept_apart_and_not_fetched_twice(
    study: Path, tmp_path: Path
) -> None:
    data = study / "data"
    assert list(sr.read_funding_manifest(data)) == ["BTCUSDT-fundingRate-2026-12.zip"]
    before = st.read_manifest(data)
    assert not any(
        "funding" in name for name in before
    )  # the targets manifest is untouched
    asked: list[str] = []

    def none(url: str) -> bytes | None:
        asked.append(url)
        return None

    sr.download_funding(data, none, ("BTCUSDT",))
    assert asked == []  # already there
    rates = sr.read_funding(data, "BTCUSDT")
    assert len(rates) == 93 and rates[0] == (
        datetime(2026, 12, 1, tzinfo=UTC),
        D("-0.0001"),
    )
    # No file of a month at or after the limit is opened.
    assert sr.read_funding(data, "BTCUSDT", datetime(2026, 12, 1, tzinfo=UTC)) == []
    # A file that does not match its checksum, twice: UNAVAILABLE.
    served = served_funding()
    wrong = {
        url: (b"0  x\n" if url.endswith("CHECKSUM") else body)
        for url, body in served.items()
    }
    with pytest.raises(st.Unavailable, match="does not match"):
        sr.download_funding(tmp_path / "new", wrong.get, ("BTCUSDT",))
    with pytest.raises(st.Unavailable, match="not in the public archive"):
        sr.download_funding(tmp_path / "none", none, ("BTCUSDT",))
    # A stored file that was changed is refused.
    copy = tmp_path / "data"
    shutil.copytree(data, copy)
    (copy / sr.FUNDING_FOLDER / "BTCUSDT-fundingRate-2026-12.zip").write_bytes(b"x")
    with pytest.raises(st.Unavailable, match="not the file the fetch stage stored"):
        sr.read_funding(copy, "BTCUSDT")


def test_the_trend_history_is_fetched_and_the_targets_files_stay_unchanged(
    study: Path, tmp_path: Path
) -> None:
    data, out, targets = copy_of(study, tmp_path)
    report = json.loads((out / "signal-runners-fetch.json").read_text("utf-8"))
    kept = sr.kept_files(data, targets)
    # The signal list, the v1 results and the targets manifest: the same
    # sha256 after the fetch as before it.
    assert report["targets_files_unchanged"] == kept
    assert set(kept) == {
        "manifest.json",
        "BTCUSDT.json",
        "signal-targets-v1-outcomes-development.json",
        "signal-targets-v1-outcomes-sealed.json",
    }
    assert not any("1d" in name or "2026-11" in name for name in st.read_manifest(data))
    assert report["trend_history_files"] == 2
    manifest = sr.read_history_manifest(data)
    assert manifest["BTCUSDT-4h-2021-10.zip"] == sr.NOT_LISTED  # before its first file
    assert manifest["BTCUSDT-1d-2020-08.zip"] == sr.NOT_LISTED
    four = sr.read_history(data, "BTCUSDT", "4h")
    assert len(four) == 180 and four[-1].open_time == tt.START - H4  # November only
    daily = sr.read_history(data, "BTCUSDT", "1d")
    assert daily[0].open_time == tt.START and len(daily) == 31
    # No history file of a month at or after a stage's limit is opened.
    assert sr.read_history(data, "BTCUSDT", "1d", tt.START) == []
    assert (
        len(sr.read_history(data, "BTCUSDT", "1d", tt.START + timedelta(days=20))) == 20
    )
    # Fetched once: a second fetch asks for nothing, not even the absent months.
    asked: list[str] = []

    def none(url: str) -> bytes | None:
        asked.append(url)
        return None

    sr.download_history(data, none, ("BTCUSDT",))
    assert asked == []
    # A month missing after the coin's first file is a fault.
    served = served_history()
    del served[next(url for url in served if url.endswith("1d-2026-12.zip"))]
    fresh = tmp_path / "fresh"
    with pytest.raises(
        st.Unavailable, match="1d-2026-12.zip: not in the public archive"
    ):
        sr.download_history(fresh, {**served, **later_month()}.get, ("BTCUSDT",))

    # A targets-study file that changes during the fetch stops the run.
    def tampering(url: str) -> bytes | None:
        (targets / "signals" / "BTCUSDT.json").write_text("{}")
        return served_all().get(url)

    shutil.rmtree(data / sr.HISTORY_FOLDER)
    with pytest.raises(sr.RunnersError, match="targets-study file changed"):
        sr.run_fetch(data, out, targets, COMMIT, tampering)


def later_month() -> dict[str, bytes]:
    """SYNTHETIC: a 1D file for 2026-11, so that 2026-12 is after the first."""
    bars = tt.steady("1d", datetime(2026, 11, 1, tzinfo=UTC), tt.START, 100, 110)
    body = tt.zipped("BTCUSDT", "1d", "2026-11", bars)
    url = f"{sr.HISTORY_ARCHIVE}/BTCUSDT/1d/BTCUSDT-1d-2026-11.zip"
    return {
        url: body,
        url + ".CHECKSUM": f"{hashlib.sha256(body).hexdigest()}  x\n".encode(),
    }


def test_exploration_reads_development_only_and_uses_the_targets_results(
    study: Path, tmp_path: Path
) -> None:
    data, out, targets = copy_of(study, tmp_path)
    read: list[datetime] = []
    original = st.Archive.minutes_from

    def watched(self: Any, start: datetime, end: datetime) -> Iterator[Bar]:
        for candle in original(self, start, end):
            read.append(candle.open_time)
            yield candle

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(st.Archive, "minutes_from", watched)
        report = sr.run_explore(data, out, targets, COMMIT, REPO, lambda _: None)
    assert read and max(read) < datetime(2026, 12, 21, tzinfo=UTC)  # no "sealed" candle
    assert (report["signals"], report["entered"]) == (1, 1)
    assert report["status"] == "OK" and "no verdict" in report["note"]
    trades = json.loads((out / "signal-runners-development-trades.json").read_text())[
        "trades"
    ]
    made = sr.Trade.from_json(trades[0])
    assert made.to_json() == trades[0]
    stored = sr.stored_outcomes(targets, "development")
    key = (trades[0]["closed_at"], "BTCUSDT", "1h", "S2", "LONG")
    assert stored[key] == (
        trades[0]["r"],
        trades[0]["r_1_5x"],
    )  # the targets study's own
    assert trades[0]["features"] == {
        "1": "not",  # SYNTHETIC flat market: no trend to follow
        "2": "does not",
        "3": "top third",  # the sweep candle is the widest of the 200 before it
        "4": "none",
        "5": "earned",  # the sweep candle: 120 of 200 bought, +0.20
        "6": "crowd on the other side",  # the last rate before the close is negative
        "7": "08-13",
        "8": "none",
    }
    assert report["features"]["5"]["bins"]["earned"]["overall"]["entered"] == 1
    assert report["recipe"]["status"] == "NOT_SHOWN"  # one trade: nothing can qualify
    assert report["frozen_files"] == sr.frozen_files(REPO)
    text = (out / "signal-runners-exploration.md").read_text("utf-8")
    assert "No feature qualifies" in text and str(tmp_path) not in text
    # A v1 result that is not the targets study's stops the run.
    path = targets / "signal-targets-v1-outcomes-development.json"
    document = json.loads(path.read_text())
    document["signals"][0]["r"] = "9.99"
    path.write_text(json.dumps(document))
    with pytest.raises(sr.RunnersError, match="not the one the targets study stored"):
        sr.run_explore(data, out, targets, COMMIT, REPO, lambda _: None)


def with_score(out: Path) -> None:
    """SYNTHETIC: put a score into the exploration report, as if feature 5 had
    qualified (one trade cannot make the recipe choose one)."""
    path = out / "signal-runners-exploration.json"
    report = json.loads(path.read_text("utf-8"))
    part = {"feature": 5, "name": "Setup-candle delta", "best_bin": "earned"}
    report["recipe"] |= {
        "status": "SCORE",
        "score": [part],
        "qualifying": [5],
        "development_selected": 1,
        "note": "",
    }
    run.write_json(path, report)


def test_the_freeze_the_gate_once_and_their_refusals(
    study: Path, tmp_path: Path
) -> None:
    data, out, targets = copy_of(study, tmp_path)
    quiet = lambda _: None  # noqa: E731
    with pytest.raises(st.TargetsError, match="exploration report"):
        sr.run_freeze(data, out, COMMIT, REPO)
    sr.run_explore(data, out, targets, COMMIT, REPO, quiet)
    # Nothing qualified: the freeze records the stop, and there is no gate.
    record, digest = sr.run_freeze(data, out, COMMIT, REPO)
    assert record["status"] == "NOT_SHOWN" and record["score"] == []
    assert "nothing separates on development" in record["verdict_if_stopped"]
    with pytest.raises(sr.RunnersError, match="stopped at step 2"):
        sr.run_gate(data, out, targets, COMMIT, REPO, digest, quiet)
    assert not (out / sr.MARKER).exists()
    (out / "signal-runners-freeze.json").unlink()

    with_score(out)
    record, posted = sr.run_freeze(data, out, COMMIT, REPO)
    assert record["status"] == "FROZEN" and record["score"][0]["best_bin"] == "earned"
    assert record["protocol_sha256"] == sr.PROTOCOL_SHA256
    assert (
        record["frozen_files"] == sr.frozen_files(REPO)
        and record["code_commit"] == COMMIT
    )
    assert record["constants"] == sr.CONSTANTS
    assert "first UTC day after" in record["forward_test"]["data_from"]
    assert "live signals are not used" in record["forward_test"]["signals"]
    assert sr.run_freeze(data, out, COMMIT, REPO)[1] == posted  # the same record again
    with pytest.raises(sr.RunnersError, match="different freeze record"):
        sr.run_freeze(data, out, "b" * 40, REPO)

    # The gate needs the posted sha256, the frozen code and the frozen text.
    with pytest.raises(sr.RunnersError, match="needs --freeze-sha256"):
        sr.run_gate(data, out, targets, COMMIT, REPO, "", quiet)
    with pytest.raises(sr.RunnersError, match="does not have that sha256"):
        sr.run_gate(data, out, targets, COMMIT, REPO, "0" * 64, quiet)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sr, "PROTOCOL_SHA256", "0" * 64)
        with pytest.raises(sr.RunnersError, match="text changed since the freeze"):
            sr.run_gate(data, out, targets, COMMIT, REPO, posted, quiet)
    with pytest.MonkeyPatch.context() as patch:
        other = dict(sr.frozen_files(REPO)) | {sr.FROZEN_FILES[0]: "0" * 64}
        patch.setattr(sr, "frozen_files", lambda repo: other)
        with pytest.raises(sr.RunnersError, match="frozen code file changed"):
            sr.run_gate(data, out, targets, COMMIT, REPO, posted, quiet)
    assert not (out / sr.MARKER).exists()  # a refusal reads nothing

    # Once.
    report = sr.run_gate(data, out, targets, COMMIT, REPO, posted, quiet)
    assert report["gate"]["selected"] == 1 and report["gate"]["unselected"] == 0
    assert report["gate"]["result"] == "NOT_SHOWN"  # one trade is not 300
    assert report["next"] == "NOT_SHOWN: no forward test is started"
    assert "cannot pass anything" in report["note"]
    text = (out / "signal-runners-gate.md").read_text("utf-8")
    assert "Result: NOT_SHOWN" in text and posted in text
    with pytest.raises(sr.RunnersError, match="already been started; it is run once"):
        sr.run_gate(data, out, targets, COMMIT, REPO, posted, quiet)
    # After the gate, neither the exploration nor the freeze is redone.
    with pytest.raises(sr.RunnersError, match="gate has already been started"):
        sr.run_explore(data, out, targets, COMMIT, REPO, quiet)
    with pytest.raises(sr.RunnersError, match="gate has already been started"):
        sr.run_freeze(data, out, COMMIT, REPO)


def test_the_freeze_refuses_an_exploration_made_by_other_code_or_text(
    study: Path, tmp_path: Path
) -> None:
    data, out, targets = copy_of(study, tmp_path)
    sr.run_explore(data, out, targets, COMMIT, REPO, lambda _: None)
    with pytest.MonkeyPatch.context() as patch:
        other = dict(sr.frozen_files(REPO)) | {sr.FROZEN_FILES[-1]: "1" * 64}
        patch.setattr(sr, "frozen_files", lambda repo: other)
        with pytest.raises(sr.RunnersError, match="other code, text or data"):
            sr.run_freeze(data, out, COMMIT, REPO)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sr, "PROTOCOL_SHA256", "2" * 64)
        with pytest.raises(sr.RunnersError, match="other code, text or data"):
            sr.run_freeze(data, out, COMMIT, REPO)


def test_the_command_refuses_a_modified_tree(monkeypatch: Any, capsys: Any) -> None:
    from trading_platform_api.research import __main__ as cli
    from trading_platform_api.research import provenance

    def modified(git: Any) -> str:
        raise provenance.ProvenanceError("A tracked file is modified: x.py")

    monkeypatch.setattr(provenance, "code_commit", modified)
    assert cli.main(["signal-runners", "--stage", "freeze"]) == 2
    assert "A tracked file is modified" in capsys.readouterr().err

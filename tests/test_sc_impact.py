"""Unit tests for Issue #215: Safety Car / VSC Strategy Impact Analyzer (synthetic laps and messages)."""
import pandas as pd

from src.data.loader import _sc_restarts

T0 = pd.Timestamp("2025-07-06 14:00:00")


def _at(s):
    """UTC moment `s` seconds after T0."""
    return T0 + pd.Timedelta(seconds=s)


def test_cancelled_safety_car_call_is_not_a_restart():
    laps = pd.DataFrame({"LapStartDate": [_at(100 * n) for n in range(10)]})
    rc = pd.DataFrame({"Time": [_at(250), _at(350), _at(358), _at(550)],
                       "Message": ["SAFETY CAR DEPLOYED", "SAFETY CAR IN THIS LAP", "SAFETY CAR DEPLOYED",
                                   "SAFETY CAR IN THIS LAP"]})
    assert _sc_restarts(rc, laps, T0) == [_at(600)]


# ── Synthetic race: four cars, ten 100 s laps, Safety Car from lap 4 to the lap-7 restart ──
from src.charts.plotly import build_sc_slope_fig
from src.data.loader import (
    BATTLE_VSC_END_S, _build_sc_impact, _lap_at, _lap_starts, _merge_periods, _neutral_periods, _period_laps,
)

ORDER = {n: "ABCD" for n in range(1, 4)} | {n: "ABDC" for n in range(4, 7)} | {n: "ADBC" for n in range(7, 11)}
# (driver, in-lap): PitInTime in session seconds. D stops under green, C under the Safety Car
PITS = {("D", 2): 190.0, ("C", 4): 380.0}
SLOW = {("D", 2): 12, ("D", 3): 12, ("C", 4): 3, ("C", 5): 3}     # seconds added to a 100 s lap


def _race(order=ORDER, pits=PITS, slow=SLOW, laps=10):
    """Lap rows for cars A-D; LapStartDate / Time follow the order, 1 s apart."""
    rows = []
    for n in range(1, laps + 1):
        for drv in "ABCD":
            prev = order.get(n - 1, order[n]).index(drv)
            pos = order[n].index(drv) + 1
            start = 100.0 * (n - 1) + prev
            rows.append({"Driver": drv, "DriverNumber": str("ABCD".index(drv) + 1), "LapNumber": float(n), "Position": float(pos),
                         "LapStartDate": _at(start), "LapStartTime": pd.Timedelta(seconds=start),
                         "LapTime": pd.Timedelta(seconds=100 + slow.get((drv, n), 0)),
                         "Time": pd.Timedelta(seconds=100.0 * n + pos - 1), "SpeedST": 300.0 + pos,
                         "PitInTime": pd.Timedelta(seconds=pits[(drv, n)]) if (drv, n) in pits else pd.NaT,
                         "PitOutTime": pd.Timedelta(seconds=pits[(drv, n - 1)] + 20) if (drv, n - 1) in pits else pd.NaT})
    return pd.DataFrame(rows)


def _rc(*msgs):
    """Race control rows from (seconds after T0, message)."""
    return pd.DataFrame({"Time": [pd.Timedelta(seconds=t) for t, _ in msgs], "Message": [m for _, m in msgs]})


SC = _rc((350, "SAFETY CAR DEPLOYED"), (520, "SAFETY CAR IN THIS LAP"))


def _period(rc=SC, laps=None):
    out = _build_sc_impact(_race() if laps is None else laps, rc, T0)
    return out, out["periods"][0] if out["periods"] else None


def test_safety_car_window_and_laps():
    out, p = _period()
    assert len(out["periods"]) == 1 and p["kind"] == "SC"
    assert p["start"] == _at(350) and p["end"] == _at(600)          # the leader's next lap start after the call
    assert (p["before_lap"], p["start_lap"], p["pre_lap"], p["restart_lap"], p["after_lap"]) == (3, 4, 6, 7, 7)
    assert p["label"] == "Safety Car, lap 4–6" and p["duration_s"] == 250.0


def test_stop_under_the_safety_car_against_a_green_stop():
    out, p = _period()
    t = p["table"].set_index("Driver")
    assert out["green_loss"] == 24.0                    # D's green stop: +12 s on both laps
    assert t.loc["C", "Pitted"] and t.loc["C", "PitLap"] == 4
    assert t.loc["C", "LossS"] == 6.0 and t.loc["C", "SavedS"] == 18.0
    assert not t.loc["D", "Pitted"] and p["stops"] == 1 and p["saved_s"] == 18.0


def test_a_stop_just_before_the_call_is_not_under_it():
    _, p = _period(laps=_race(pits={("D", 2): 190.0, ("C", 4): 345.0}))
    assert p["stops"] == 0


def test_position_swing_split_into_pits_and_track():
    t = _period()[1]["table"].set_index("Driver")
    assert t.loc["C", ["Before", "Restart", "After", "GainPits", "GainTrack"]].tolist() == [3, 4, 4, -1, 0]
    assert t.loc["D", ["GainPits", "GainTrack", "Gain"]].tolist() == [1, 1, 2]
    assert t.loc["B", ["GainPits", "GainTrack", "Gain"]].tolist() == [0, -1, -1]


def test_restart_gaps_lap_time_and_speed():
    t = _period()[1]["table"].set_index("Driver")
    assert t.loc["B", "GapStartS"] == 1.0 and t.loc["B", "GapEndS"] == 1.0
    assert pd.isna(t.loc["A", "GapStartS"])
    assert t.loc["A", "RestartLapS"] == 100.0 and t.loc["A", "SpeedST"] == 301.0


def test_race_finishing_behind_the_safety_car_has_no_restart():
    _, p = _period(_rc((850, "SAFETY CAR DEPLOYED"), (950, "SAFETY CAR IN THIS LAP")))
    assert p["restart_lap"] is None and p["after_lap"] is None and p["pre_lap"] == 10 and p["duration_s"] is None
    assert p["table"]["After"].isna().all()


def test_vsc_counts_until_the_ending_call_plus_margin():
    periods = _neutral_periods(_rc((410, "VSC DEPLOYED"), (450, "VSC ENDING")), _race(), T0)
    assert periods == [{"kind": "VSC", "start": _at(410), "end": _at(450 + BATTLE_VSC_END_S)}]
    p = _period_laps(periods[0], _lap_starts(_race(), T0), 10)
    assert (p["before_lap"], p["start_lap"], p["pre_lap"], p["after_lap"]) == (4, 5, 5, 6)


def test_vsc_turned_into_a_safety_car_is_one_period():
    merged = _merge_periods(_neutral_periods(_rc((330, "VSC DEPLOYED"), (350, "SAFETY CAR DEPLOYED"),
                                                 (520, "SAFETY CAR IN THIS LAP")), _race(), T0))
    assert len(merged) == 1 and merged[0]["kind"] == "SC" and merged[0]["kinds"] == ["VSC", "SC"]
    assert _build_sc_impact(_race(), _rc((330, "VSC DEPLOYED"), (350, "SAFETY CAR DEPLOYED"),
                                         (520, "SAFETY CAR IN THIS LAP")), T0)["periods"][0]["label"] == \
        "Virtual Safety Car → Safety Car, lap 4–6"


def test_red_flag_stops_have_no_time_lost():
    rc = pd.DataFrame({"Time": [pd.Timedelta(seconds=360), pd.Timedelta(seconds=560)], "Message": ["RED FLAG", "PIT EXIT OPEN"],
                       "Flag": ["RED", None]})
    _, p = _period(rc)
    assert p["kind"] == "RED" and p["stops"] == 1 and pd.isna(p["table"].set_index("Driver").loc["C", "LossS"])


def test_no_periods_or_no_laps():
    assert _build_sc_impact(_race(), _rc((100, "TRACK LIMITS")), T0) == {"periods": [], "green_loss": None}
    assert _build_sc_impact(pd.DataFrame(), SC, T0)["periods"] == []
    assert _build_sc_impact(_race(), None, T0)["periods"] == []


def test_lap_at():
    starts = _lap_starts(_race(), T0)
    assert _lap_at(starts, _at(0)) == 1 and _lap_at(starts, _at(350)) == 4 and _lap_at(starts, _at(-5)) is None


def test_slope_figure():
    _, p = _period()
    fig = build_sc_slope_fig(p, {"C": "#ff8700"}, ["C"])
    assert len(fig.data) == 4 and len(fig.data[0].x) == 3
    c = next(tr for tr in fig.data if tr.name == "C")
    assert list(c.y) == [3, 4, 4] and c.line.dash == "solid" and c.line.width == 3.5
    assert next(tr for tr in fig.data if tr.name == "A").line.dash == "dot"
    assert fig.layout.yaxis.range[0] > fig.layout.yaxis.range[1]      # P1 at the top
    assert build_sc_slope_fig(None, {}) is None

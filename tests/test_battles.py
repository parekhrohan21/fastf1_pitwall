"""Unit tests for Issue #213: Battle & DRS Train Detector (synthetic gaps)."""
from types import SimpleNamespace

import pandas as pd
import plotly.graph_objects as go
import pytest

import src.data.loader as loader
from src.charts.plotly import add_battle_windows, build_battle_gantt_fig, build_close_time_fig, build_drs_train_fig
from src.data.loader import (
    BATTLE_FIRST_LAP, _battle_leaderboard, _car_ahead_by_lap, _close_laps_from_intervals,
    _close_laps_from_lap_ends, _detect_battles, _detect_trains, _neutral_windows,
)

T0 = pd.Timestamp("2025-07-06 14:00:00")
LAP_S = 100.0
N_LAPS = 10
CARS = (("AAA", "1"), ("BBB", "2"), ("CCC", "3"))


def _at(s):
    """UTC moment `s` seconds after T0."""
    return T0 + pd.Timedelta(seconds=s)


def _laps(order=None, pits=()):
    """
    Ten 100 s laps for three cars. `order` maps lap -> [drivers front to back]
    (default AAA, BBB, CCC every lap); `pits` lists (driver, lap) pit stops at the
    end of that lap. Lap end times (Time) follow the order, 0.5 s apart.
    """
    rows = []
    for n in range(1, N_LAPS + 1):
        front = (order or {}).get(n, [c for c, _ in CARS])
        for drv, num in CARS:
            start = (n - 1) * LAP_S
            p = front.index(drv) + 1
            rows.append({"Driver": drv, "DriverNumber": num, "LapNumber": float(n), "Position": float(p),
                         "LapStartDate": _at(start), "LapStartTime": pd.Timedelta(seconds=start),
                         "LapTime": pd.Timedelta(seconds=LAP_S),
                         "Time": pd.Timedelta(seconds=start + LAP_S + 0.5 * (p - 1))})
    df = pd.DataFrame(rows)
    df["PitInTime"] = df["PitOutTime"] = pd.Series(pd.NaT, index=df.index, dtype="timedelta64[ns]")
    for drv, lap in pits:
        end = lap * LAP_S
        df.loc[(df.Driver == drv) & (df.LapNumber == lap), "PitInTime"] = pd.Timedelta(seconds=end - 10)
        df.loc[(df.Driver == drv) & (df.LapNumber == lap + 1), "PitOutTime"] = pd.Timedelta(seconds=end + 15)
    return df


def _feed(gaps, default=3.0):
    """
    OpenF1-style interval samples every 4 s for BBB (#2) and CCC (#3).
    `gaps` maps (driver, lap) -> interval in seconds (float, or a string like "+1 LAP").
    """
    rows = []
    for drv, num in CARS[1:]:
        for n in range(1, N_LAPS + 1):
            for k in range(0, int(LAP_S), 4):
                t = (n - 1) * LAP_S + k + 1
                rows.append({"driver_number": int(num), "date": _at(t).isoformat() + "+00:00",
                             "interval": gaps.get((drv, n), default), "gap_to_leader": None})
    return rows


def _rc(*msgs):
    """Race control messages as (seconds after T0, message)."""
    return pd.DataFrame({"Time": [_at(s) for s, _ in msgs], "Message": [m for _, m in msgs],
                         "Flag": [None] * len(msgs)})


# ── Close laps ───────────────────────────────────────────────────────────────

def test_car_ahead_follows_lap_end_order():
    ahead = _car_ahead_by_lap(_laps(order={4: ["BBB", "AAA", "CCC"]}))
    assert ahead[("BBB", 3)] == "AAA" and ahead[("CCC", 3)] == "BBB"
    assert ahead[("AAA", 4)] == "BBB" and ("BBB", 4) not in ahead   # the leader has no car ahead


def test_close_lap_needs_half_the_samples_within_one_second():
    gaps = {("BBB", 3): 0.6}
    raw = _feed(gaps)
    # lap 4: only the first 40% of samples within 1 s
    for r in raw:
        t = (pd.Timestamp(r["date"]).tz_localize(None) - T0).total_seconds()
        if r["driver_number"] == 2 and 300 <= t < 340:
            r["interval"] = 0.5
    c = _close_laps_from_intervals(raw, _laps(), T0).set_index(["Driver", "Lap"])
    assert bool(c.loc[("BBB", 3), "Close"]) and c.loc[("BBB", 3), "Share"] == 1.0
    assert c.loc[("BBB", 3), "Ahead"] == "AAA"
    assert not bool(c.loc[("BBB", 4), "Close"]) and 0.3 < c.loc[("BBB", 4), "Share"] < 0.5
    assert c.loc[("BBB", 3), "CloseS"] == pytest.approx(LAP_S, rel=0.05)


def test_lap_one_and_text_intervals_are_ignored():
    raw = _feed({("BBB", 1): 0.2, ("BBB", 2): "+1 LAP"})
    c = _close_laps_from_intervals(raw, _laps(), T0)
    assert c["Lap"].min() >= BATTLE_FIRST_LAP
    assert not ((c["Driver"] == "BBB") & (c["Lap"] == 2)).any()   # no numeric samples on that lap


def test_pit_window_samples_are_dropped():
    # BBB pits at the end of lap 4: the pit-lane samples (and those just before) are dropped
    raw = _feed({("BBB", 5): 0.4})
    c = _close_laps_from_intervals(raw, _laps(pits=[("BBB", 4)]), T0).set_index(["Driver", "Lap"])
    full = _close_laps_from_intervals(raw, _laps(), T0).set_index(["Driver", "Lap"])
    assert c.loc[("BBB", 5), "GreenS"] < full.loc[("BBB", 5), "GreenS"]


def test_safety_car_and_vsc_are_neutral():
    rc = _rc((250, "SAFETY CAR DEPLOYED"), (480, "SAFETY CAR IN THIS LAP"),
             (720, "VSC DEPLOYED"), (760, "VSC ENDING"))
    spans = _neutral_windows(rc, _laps(), T0)
    assert spans[0] == (_at(250), _at(500))                    # until the next lap start (restart)
    assert spans[1] == (_at(720), _at(760 + loader.BATTLE_VSC_END_S))
    raw = _feed({("BBB", n): 0.3 for n in range(2, 11)})
    c = _close_laps_from_intervals(raw, _laps(), T0, rc)
    laps_seen = set(c.loc[c["Driver"] == "BBB", "Lap"])
    assert 4 not in laps_seen                                   # whole lap under the Safety Car
    assert {3, 6, 9} <= laps_seen


def test_red_flag_lasts_until_the_lap_after_pit_exit_opens():
    rc = pd.DataFrame({"Time": [_at(250), _at(420)], "Message": ["RED FLAG", "PIT EXIT OPEN"], "Flag": ["RED", None]})
    assert _neutral_windows(rc, _laps(), T0) == [(_at(250), _at(500))]


def test_lap_end_fallback_uses_gap_at_the_line():
    c = _close_laps_from_lap_ends(_laps(), T0).set_index(["Driver", "Lap"])
    assert c.loc[("BBB", 3), "Interval"] == pytest.approx(0.5) and bool(c.loc[("BBB", 3), "Close"])
    assert c.loc[("CCC", 3), "Ahead"] == "BBB"
    assert ("AAA", 3) not in c.index and ("BBB", 1) not in c.index


# ── Battles ──────────────────────────────────────────────────────────────────

def _battles(gaps, **kw):
    laps = _laps(**kw)
    return _detect_battles(_close_laps_from_intervals(_feed(gaps), laps, T0), laps, T0)


def test_battle_start_end_and_gap_opened():
    b = _battles({("BBB", n): 0.6 for n in range(3, 7)})
    assert len(b) == 1
    r = b.iloc[0]
    assert (r.Pair, r.Start, r.End, r.Laps) == (("AAA", "BBB"), 3, 6, 4)
    assert (r.Ahead, r.Behind, r.Outcome) == ("AAA", "BBB", "Gap opened")


def test_one_close_lap_is_not_a_battle_and_a_gap_splits_battles():
    assert _battles({("BBB", 5): 0.6}).empty
    b = _battles({("BBB", 2): 0.6, ("BBB", 3): 0.6, ("BBB", 5): 0.6, ("BBB", 6): 0.6})
    assert list(zip(b["Start"], b["End"])) == [(2, 3), (5, 6)]


def test_pass_outcome_when_order_swaps_after_the_battle():
    b = _battles({("BBB", n): 0.6 for n in range(3, 6)},
                 order={n: ["BBB", "AAA", "CCC"] for n in range(6, N_LAPS + 1)})
    assert b.iloc[0]["Outcome"] == "Pass" and b.iloc[0]["Behind"] == "BBB"


def test_pit_stop_outcome():
    b = _battles({("BBB", n): 0.6 for n in range(3, 6)}, pits=[("BBB", 5)])
    assert b.iloc[0]["Outcome"] == "Pit stop"


def test_battle_to_the_flag_is_finish():
    b = _battles({("BBB", n): 0.6 for n in range(7, N_LAPS + 1)})
    assert (b.iloc[0]["End"], b.iloc[0]["Outcome"]) == (N_LAPS, "Finish")


def test_safety_car_outcome():
    laps = _laps()
    rc = _rc((620, "SAFETY CAR DEPLOYED"))
    close = _close_laps_from_intervals(_feed({("BBB", n): 0.6 for n in range(3, 7)}), laps, T0, rc)
    b = _detect_battles(close, laps, T0, rc)
    assert (b.iloc[0]["End"], b.iloc[0]["Outcome"]) == (6, "Safety Car")


# ── DRS trains & leaderboard ────────────────────────────────────────────────

def _close(links):
    """Close-lap rows from (lap, driver, ahead) links."""
    return pd.DataFrame([{"Driver": d, "Lap": lap, "Ahead": a, "Share": 1.0, "Interval": 0.5,
                          "CloseS": 90.0, "GreenS": 90.0, "Close": True} for lap, d, a in links])


def test_train_chaining():
    t = _detect_trains(_close([(5, "B", "A"), (5, "C", "B"), (5, "D", "C"),     # A-B-C-D
                               (5, "F", "E"),                                  # a pair is not a train
                               (6, "B", "A"), (6, "D", "C")]))                 # broken chain
    assert len(t) == 1
    assert (t.iloc[0]["Lap"], t.iloc[0]["Leader"], t.iloc[0]["Cars"], t.iloc[0]["Length"]) == (5, "A", ["A", "B", "C", "D"], 4)


def test_two_trains_on_one_lap():
    t = _detect_trains(_close([(3, "B", "A"), (3, "C", "B"), (3, "F", "E"), (3, "G", "F")]))
    assert sorted(t["Leader"]) == ["A", "E"] and set(t["Length"]) == {3}


def test_leaderboard_counts():
    close = _close([(n, "B", "A") for n in (3, 4)] + [(n, "C", "B") for n in (3, 4)])
    battles = pd.DataFrame([{"Pair": ("A", "B"), "Start": 3, "End": 4, "Laps": 2, "Ahead": "A", "Behind": "B",
                             "Swaps": 0, "Outcome": "Pass"}])
    lb = _battle_leaderboard(close, battles, _detect_trains(close)).set_index("Driver")
    assert lb.loc["B", "CloseS"] == 180 and lb.loc["A", "CloseS"] == 0
    assert lb.loc["B", "Passes"] == 1 and lb.loc["A", "Passes"] == 0
    assert lb.loc["A", "TrainLeads"] == 2 and lb.loc["C", "TrainLaps"] == 2 and lb.loc["A", "TrainLaps"] == 0


def test_load_battles_falls_back_to_lap_ends(monkeypatch):
    monkeypatch.setattr(loader, "_fetch_intervals", lambda k, s: [])
    out = loader._load_battles("battle-fallback-test", SimpleNamespace(t0_utc=T0), _laps())
    assert out["source"] == "lap ends"
    # every car is 0.5 s behind the next at each line: one long battle per pair and a 3-car train every lap
    assert set(map(tuple, out["battles"]["Pair"])) == {("AAA", "BBB"), ("BBB", "CCC")}
    assert out["trains"]["Lap"].tolist() == list(range(BATTLE_FIRST_LAP, N_LAPS + 1))


# ── Charts ───────────────────────────────────────────────────────────────────

def test_charts():
    battles = _battles({("BBB", n): 0.6 for n in range(3, 7)})
    g = build_battle_gantt_fig(battles)
    assert isinstance(g, go.Figure) and sum(len(t.y) for t in g.data) == 2   # on both drivers' rows
    assert build_battle_gantt_fig(battles.iloc[0:0]) is None
    t = _detect_trains(_close([(5, "B", "A"), (5, "C", "B")]))
    assert list(build_drs_train_fig(t, 10).data[0].y) == [3]
    assert build_drs_train_fig(t.iloc[0:0]) is None
    lb = _battle_leaderboard(_close([(5, "B", "A")]), battles, t)
    assert list(build_close_time_fig(lb).data[0].y) == ["B"]
    fig = go.Figure()
    assert add_battle_windows(fig, battles, ["BBB"]) == 1 and add_battle_windows(fig, battles, ["CCC"]) == 0

"""Unit tests for Issue #212: Official Overtake Map & Per-Corner Overtaking Hotspots."""
from types import SimpleNamespace

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

import src.data.loader as loader
from src.charts.plotly import build_overtake_hotspots_fig, build_overtake_map_fig
from src.data.loader import (
    _classify_overtakes, _drs_open, _fetch_overtakes, _locate_overtakes, _nearest_corner,
    _overtake_tables, _position_at, _project_to_trace, _retirement_starts, _sc_restarts,
)

T0 = pd.Timestamp("2025-07-06 14:00:00")
LAP_S = 100.0


def _at(s):
    """UTC moment `s` seconds after T0."""
    return T0 + pd.Timedelta(seconds=s)


def _iso(s):
    return _at(s).isoformat() + "Z"


@pytest.fixture
def laps():
    """Ten 100 s laps for AAA (#1) and BBB (#2), three for CCC (#3, retires); BBB pits at the end of lap 2."""
    rows = []
    for drv, num, n_laps in (("AAA", "1", 10), ("BBB", "2", 10), ("CCC", "3", 3)):
        for n in range(1, n_laps + 1):
            start = (n - 1) * LAP_S
            rows.append({"Driver": drv, "DriverNumber": num, "LapNumber": float(n),
                         "LapStartDate": _at(start), "LapStartTime": pd.Timedelta(seconds=start),
                         "LapTime": pd.Timedelta(seconds=LAP_S)})
    df = pd.DataFrame(rows)
    df["PitInTime"] = df["PitOutTime"] = pd.Series(pd.NaT, index=df.index, dtype="timedelta64[ns]")
    # BBB: pit entry at 190 s (end of lap 2), pit exit at 215 s (lap 3)
    df.loc[(df.Driver == "BBB") & (df.LapNumber == 2), "PitInTime"] = pd.Timedelta(seconds=190)
    df.loc[(df.Driver == "BBB") & (df.LapNumber == 3), "PitOutTime"] = pd.Timedelta(seconds=215)
    return df


def _ot(att, dfn, s, pos=1):
    return {"overtaking_driver_number": att, "overtaken_driver_number": dfn, "date": _iso(s), "position": pos}


@pytest.fixture
def circle():
    """A 1000 m circular reference lap (radius 1000/2pi) taking 100 s, starting at (r, 0)."""
    d = np.linspace(0, 1000, 401)
    r = 1000 / (2 * np.pi)
    a = d / r
    return pd.DataFrame({"Time": pd.to_timedelta(d / 10.0, unit="s"), "Distance": d,
                         "X": r * np.cos(a), "Y": r * np.sin(a)})


def test_classification_pit_retirement_on_track(laps):
    """Swaps while BBB is in the pit lane are pit stops; passing CCC on its last lap is a retirement."""
    ot = _classify_overtakes([
        _ot(1, 2, 50),     # on track, lap 1
        _ot(1, 2, 200),    # BBB in the pit lane (190-215 s)
        _ot(2, 1, 222),    # 7 s after BBB's pit exit: still inside the +10 s margin
        _ot(2, 1, 230),    # after the margin: on track
        _ot(1, 3, 250),    # CCC is on its last lap (starts 200 s) and never finishes
        _ot(3, 1, 150),    # CCC on an earlier lap: on track
    ], laps, T0)
    assert ot["Kind"].tolist() == ["On track", "On track", "Pit stop", "Pit stop", "On track", "Retirement"]
    assert ot["Lap1"].tolist() == [True, False, False, False, False, False]


def test_unknown_or_bad_rows_are_dropped(laps):
    """Unknown car numbers, a car passing itself, missing dates and junk rows are skipped."""
    ot = _classify_overtakes([_ot(9, 1, 50), _ot(1, 1, 50), {**_ot(1, 2, 50), "date": None}, "x", _ot(1, 2, 60)],
                             laps, T0)
    assert len(ot) == 1 and ot["utc"].iloc[0] == _at(60)


@pytest.mark.parametrize("raw", [None, [], {"detail": "No results found."}])
def test_empty_responses(laps, raw):
    """No results give an empty table and no figures, never an error."""
    ot = _classify_overtakes(raw, laps, T0)
    assert ot.empty
    assert build_overtake_map_fig(None, ot) is None
    assert build_overtake_hotspots_fig(None) is None
    assert _classify_overtakes([_ot(1, 2, 50)], pd.DataFrame(), T0).empty


def test_lapped_finisher_is_not_a_retirement(laps):
    """A car whose last lap ends within 5 minutes of the final lap is a finisher, even if laps down."""
    assert set(_retirement_starts(laps, T0)) == {"CCC"}
    short = laps[~((laps.Driver == "AAA") & (laps.LapNumber == 10))]   # AAA one lap down, finished
    assert "AAA" not in _retirement_starts(short, T0)


def test_sc_restart_tagging(laps):
    """Passes on the restart lap (first lap start after 'SAFETY CAR IN THIS LAP') and the next lap are tagged."""
    rc = pd.DataFrame({"Time": [pd.Timedelta(seconds=150), pd.Timedelta(seconds=160)],
                       "Message": ["SAFETY CAR IN THIS LAP", "VIRTUAL SAFETY CAR ENDING"]})
    assert _sc_restarts(rc, laps, T0) == [_at(200)]
    ot = _classify_overtakes([_ot(1, 2, 120), _ot(1, 2, 250), _ot(1, 2, 350), _ot(1, 2, 450)], laps, T0, rc)
    assert ot["Restart"].tolist() == [False, True, True, False]   # laps 2, 3, 4, 5


def test_timestamp_to_position_matching():
    """X/Y is interpolated between GPS samples; nothing is returned without a sample within 2 s."""
    pos = pd.DataFrame({"Date": [_at(0), _at(1), _at(10)], "X": [0.0, 10.0, 100.0], "Y": [0.0, 0.0, 0.0]})
    assert _position_at(pos, _at(0.5)) == pytest.approx((5.0, 0.0))
    assert _position_at(pos, _at(5.5)) is None          # nearest sample 4.5 s away
    assert _position_at(pos, _at(30)) is None
    assert _position_at(pd.DataFrame(), _at(0)) is None


def test_projection_and_corner_clustering_wraps_the_line(circle):
    """Points snap to the nearest trace distance; the nearest corner wraps round the start/finish line."""
    r = 1000 / (2 * np.pi)
    d = _project_to_trace(circle, [r, 0.0], [0.0, r])
    assert d == pytest.approx([0.0, 250.0], abs=3)
    corners = pd.DataFrame({"Label": ["T1", "T2", "T3"], "Distance": [100.0, 500.0, 950.0]})
    assert _nearest_corner(20.0, corners, 1000.0) == ("T3", pytest.approx(70.0))   # 950 is 70 m back over the line
    assert _nearest_corner(320.0, corners, 1000.0)[0] == "T2"
    assert _nearest_corner(np.nan, corners, 1000.0) == (None, None)


def test_locate_with_gps_and_with_lap_estimate(laps, circle):
    """GPS is used when available; otherwise the lap share maps onto the reference lap (0.25 of a lap -> 250 m)."""
    ot = _classify_overtakes([_ot(1, 2, 125)], laps, T0)      # AAA is 25 s (a quarter) into lap 2
    r = 1000 / (2 * np.pi)
    corners = pd.DataFrame({"Number": [1, 2], "Letter": ["", "A"], "X": [0.0, -r], "Y": [r, 0.0]})
    est = _locate_overtakes(ot, circle, corners)
    row = est["overtakes"].iloc[0]
    assert row["Located"] == "Estimated" and row["Distance"] == pytest.approx(250, abs=3)
    assert row["Corner"] == "T1" and est["corners"]["Label"].tolist() == ["T1", "T2A"]
    gps = {"1": pd.DataFrame({"Date": [_at(124), _at(126)], "X": [-r, -r], "Y": [0.0, 0.0]})}
    row = _locate_overtakes(ot, circle, corners, pos_data=gps, num_of={"AAA": "1"})["overtakes"].iloc[0]
    assert row["Located"] == "GPS" and row["Corner"] == "T2A" and row["Distance"] == pytest.approx(500, abs=3)


def test_non_track_passes_and_missing_reference_are_not_located(laps, circle):
    """Pit swaps get no position; without a reference lap nothing is located."""
    ot = _classify_overtakes([_ot(1, 2, 200), _ot(1, 2, 50)], laps, T0)
    out = _locate_overtakes(ot, circle)["overtakes"]
    assert out["Located"].tolist() == ["Estimated", ""]   # sorted by time: 50 s, then 200 s
    assert _locate_overtakes(ot, None)["trace"] is None


def test_drs_flag():
    """DRS counts if open in the 3 s before; None when the car never opened it (e.g. 2026)."""
    car = pd.DataFrame({"Date": [_at(0), _at(1), _at(2), _at(10)], "DRS": [0, 12, 12, 8]})
    assert _drs_open(car, _at(2.5)) is True
    assert _drs_open(car, _at(9)) is False
    assert _drs_open(car.assign(DRS=8), _at(2)) is None
    assert _drs_open(None, _at(2)) is None


def test_tables(laps, circle):
    """Tally counts only on-track passes; hotspots rank corners by passes."""
    raw = [_ot(1, 2, 125), _ot(1, 2, 126), _ot(2, 1, 150), _ot(1, 2, 200)]
    r = 1000 / (2 * np.pi)
    corners = pd.DataFrame({"Number": [1], "Letter": [""], "X": [0.0], "Y": [r]})
    ot = _locate_overtakes(_classify_overtakes(raw, laps, T0), circle, corners)["overtakes"]
    t = _overtake_tables(ot)
    a = t["drivers"].set_index("Driver").loc["AAA"]
    assert (a["Made"], a["Suffered"], a["Net"], a["PitSwapsGained"], a["TopCorner"]) == (2, 1, 1, 1, "T1")
    assert t["hotspots"].iloc[0].to_dict() == {"Corner": "T1", "Passes": 3, "Drivers": 2}


def test_figures(laps, circle):
    """The map has the outline plus one trace per passing driver; corner labels carry counts."""
    r = 1000 / (2 * np.pi)
    corners = pd.DataFrame({"Number": [1], "Letter": [""], "X": [0.0], "Y": [r]})
    loc = _locate_overtakes(_classify_overtakes([_ot(1, 2, 125), _ot(2, 1, 150)], laps, T0), circle, corners)
    on = loc["overtakes"]
    fig = build_overtake_map_fig(loc["trace"], on, loc["corners"], {"AAA": "AAA · A"}, {"AAA": "#123456"}, ["AAA"])
    assert isinstance(fig, go.Figure) and len(fig.data) == 3
    assert fig.data[1].name == "AAA · A" and fig.data[1].marker.size == 13
    assert fig.layout.annotations[0].text == "T1 · 2"   # the only corner, so both passes
    hot = build_overtake_hotspots_fig(_overtake_tables(on)["hotspots"])
    assert list(hot.data[0].y) == ["T1"]


@pytest.mark.parametrize("age_h,expect_cache", [(1, False), (48, True)])
def test_fetch_saves_to_disk_only_when_settled(monkeypatch, age_h, expect_cache):
    """A list fetched soon after the start is not saved to disk; a 404 (None) becomes []."""
    seen = {}

    def fake(url, **kw):
        seen.update(kw, url=url)
        return None
    monkeypatch.setattr(loader, "_free_api_get_json", fake)
    _fetch_overtakes.clear()
    start = pd.Timestamp.now(tz="UTC").tz_localize(None) - pd.Timedelta(hours=age_h)
    assert _fetch_overtakes(f"k{age_h}", SimpleNamespace(session_key=5, t0_utc=start)) == []
    assert seen["use_cache"] is expect_cache and seen["url"].endswith("/overtakes?session_key=5")

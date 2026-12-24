"""Unit tests for Ghost Lap Head-to-Head time alignment and circuit animation (#216)."""
import numpy as np
import pandas as pd
import pytest

from src.charts.plotly import build_ghost_lap_fig
from src.data.loader import (
    GHOST_TRACK_MAX_PTS,
    _build_ghost_lap_data,
)


def _synthetic_lap_tel(
    lap_time_s: float = 80.0,
    lap_len_m: float = 5000.0,
    n_pts: int = 320,
    speed_offset: float = 0.0,
    source: str | None = None,
) -> pd.DataFrame:
    """Create a smooth circular-circuit telemetry trace spanning `[0, lap_time_s]`."""
    t = np.linspace(0.0, lap_time_s, n_pts)
    dist = np.linspace(0.0, lap_len_m, n_pts)
    theta = np.linspace(0.0, 2.0 * np.pi, n_pts)
    x = 800.0 * np.cos(theta)
    y = 500.0 * np.sin(theta)
    speed = np.full(n_pts, (lap_len_m / lap_time_s) * 3.6 + speed_offset)
    gear = np.clip((speed // 40).astype(int), 1, 8)
    df = pd.DataFrame({
        "Time": pd.to_timedelta(t, unit="s"),
        "Distance": dist,
        "X": x,
        "Y": y,
        "Speed": speed,
        "nGear": gear,
    })
    if source is not None:
        df["Source"] = source
    return df


def test_ghost_lap_final_gap_matches_official_lap_time_difference():
    """Final running gap and summary `final_gap_s` must match `lt2 - lt1` exactly."""
    tel1 = _synthetic_lap_tel(lap_time_s=80.0)
    tel2 = _synthetic_lap_tel(lap_time_s=80.425)

    res = _build_ghost_lap_data(tel1, tel2, lap_times_s=(80.0, 80.425), step_s=0.5)
    assert res is not None
    assert res["dur1"] == pytest.approx(80.0, abs=1e-6)
    assert res["dur2"] == pytest.approx(80.425, abs=1e-6)
    assert res["final_gap_s"] == pytest.approx(0.425, abs=1e-6)
    assert res["gap_s"][0] == pytest.approx(0.0, abs=1e-6)
    assert res["gap_s"][-1] == pytest.approx(0.425, abs=1e-6)
    assert res["t_grid"][-1] == pytest.approx(80.425, abs=1e-6)


def test_ghost_lap_sign_convention_when_driver2_is_faster():
    """When Driver 2 is faster, `final_gap_s` and running `gap_s` are negative."""
    tel1 = _synthetic_lap_tel(lap_time_s=81.2)
    tel2 = _synthetic_lap_tel(lap_time_s=80.0)

    res = _build_ghost_lap_data(tel1, tel2, lap_times_s=(81.2, 80.0), step_s=0.5)
    assert res is not None
    assert res["final_gap_s"] == pytest.approx(-1.2, abs=1e-6)
    assert res["gap_s"][-1] == pytest.approx(-1.2, abs=1e-6)
    # Mid-lap Driver 2 is ahead -> negative gap
    assert res["gap_s"][len(res["gap_s"]) // 2] < 0.0
    # Once Driver 2 finishes at t=80.0, Car 2 rests at the finish line until t=81.2
    assert res["car2"]["dist"][-1] == pytest.approx(res["car1"]["dist"][-1], rel=1e-4)


def test_ghost_lap_sector_knot_alignment_preserves_sector_delta():
    """With all 4 sector times supplied, Driver 2's distance knots align at S1/S2."""
    # Driver 1: S1=25s, S2=30s, S3=25s (80s total)
    # Driver 2: S1=26s, S2=29s, S3=26s (81s total) -> Driver 1 +1.0s ahead at S1
    tel1 = _synthetic_lap_tel(lap_time_s=80.0, lap_len_m=5000.0)
    tel2 = _synthetic_lap_tel(lap_time_s=81.0, lap_len_m=5080.0)  # slightly different GPS length

    res = _build_ghost_lap_data(
        tel1, tel2,
        lap_times_s=(80.0, 81.0),
        sector_times_s=(25.0, 30.0, 26.0, 29.0),
        step_s=0.5,
    )
    assert res is not None
    # At t = 25.0 s (Driver 1 crossing S1), Driver 2 crosses S1 at 26.0 s -> gap == +1.0 s
    idx_s1 = int(np.argmin(np.abs(res["t_grid"] - 25.0)))
    assert res["gap_s"][idx_s1] == pytest.approx(1.0, abs=0.02)
    assert res["gap_s"][-1] == pytest.approx(1.0, abs=1e-6)


def test_ghost_lap_caps_frames_and_thins_track_outline():
    """Long laps respect `max_frames` and thin the static track outline."""
    tel1 = _synthetic_lap_tel(lap_time_s=150.0, n_pts=2000)
    tel2 = _synthetic_lap_tel(lap_time_s=151.0, n_pts=2000)

    res = _build_ghost_lap_data(tel1, tel2, step_s=0.1, max_frames=120)
    assert res is not None
    assert len(res["t_grid"]) <= 121
    assert len(res["track_x"]) <= GHOST_TRACK_MAX_PTS + 2


def test_ghost_lap_returns_none_on_missing_xy_or_short_lap():
    """Missing coordinates or partial (< 500 m) laps cleanly return None."""
    tel1 = _synthetic_lap_tel(lap_time_s=80.0)
    tel_no_xy = tel1.drop(columns=["X", "Y"])
    assert _build_ghost_lap_data(tel_no_xy, tel1) is None

    tel_short = _synthetic_lap_tel(lap_time_s=10.0, lap_len_m=300.0)
    assert _build_ghost_lap_data(tel_short, tel1) is None


def test_ghost_lap_flags_synthetic_source():
    """Synthetic GPS traces are detected and flagged in `synthetic`."""
    tel1 = _synthetic_lap_tel(lap_time_s=80.0, source="Synthetic")
    tel2 = _synthetic_lap_tel(lap_time_s=80.5)
    res = _build_ghost_lap_data(tel1, tel2)
    assert res is not None
    assert res["synthetic"] is True


def test_build_ghost_lap_fig_structure_and_speed_scaling():
    """Plotly figure has 4 base traces, car-only frames, HUD text, and 1x-8x speed scaling."""
    tel1 = _synthetic_lap_tel(lap_time_s=80.0)
    tel2 = _synthetic_lap_tel(lap_time_s=80.6)
    gdata = _build_ghost_lap_data(tel1, tel2, lap_times_s=(80.0, 80.6), step_s=2.0)

    fig_1x = build_ghost_lap_fig(gdata, "VER · Verstappen", "NOR · Norris", "#3671C6", "#FF8000", speed_mult=1.0)
    fig_4x = build_ghost_lap_fig(gdata, "VER · Verstappen", "NOR · Norris", "#3671C6", "#FF8000", speed_mult=4.0)
    assert fig_1x is not None and fig_4x is not None
    # 4 base traces: track outline (0), S/F marker (1), Car 1 (2), Car 2 (3)
    assert len(fig_1x.data) == 4
    assert len(fig_1x.frames) == len(gdata["t_grid"])
    # Each frame updates only the 2 car markers (never duplicating the static track outline)
    assert list(fig_1x.frames[0].traces) == [2, 3]
    assert len(fig_1x.frames[0].data) == 2
    # Final frame HUD displays the official 0.600s gap and speed/gear
    final_hud = fig_1x.frames[-1].layout.annotations[0].text
    assert "VER" in final_hud and "+0.600s" in final_hud and "km/h" in final_hud
    # 4x playback duration is strictly shorter than 1x
    dur_1x = fig_1x.layout.updatemenus[0].buttons[0].args[1]["frame"]["duration"]
    dur_4x = fig_4x.layout.updatemenus[0].buttons[0].args[1]["frame"]["duration"]
    assert dur_4x < dur_1x
    assert len(fig_1x.layout.sliders[0].steps) == len(gdata["t_grid"])
    assert build_ghost_lap_fig(None, "VER", "NOR", "#3671C6", "#FF8000") is None

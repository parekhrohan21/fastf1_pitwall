"""Unit tests for Issue #211: Team Radio Timeline & Playback."""
from types import SimpleNamespace

import pandas as pd
import plotly.graph_objects as go
import pytest

import src.data.loader as loader
from src.charts.plotly import build_team_radio_fig
from src.data.loader import (
    _build_team_radio, _driver_lap_windows, _fetch_team_radio, _map_utc_to_lap,
    _radio_event_kind, _radio_recording_times, _resolve_radio_session_key,
)

T0 = pd.Timestamp("2025-07-06 14:00:00")
BASE = "https://livetiming.formula1.com/static/x/TeamRadio/"


@pytest.fixture
def laps():
    """VER: three 90 s laps from 14:00:00. HAM: the same, starting 10 s later."""
    rows = []
    for drv, num, off in (("VER", "1", 0), ("HAM", "44", 10)):
        for n in (1, 2, 3):
            start = T0 + pd.Timedelta(seconds=off + 90 * (n - 1))
            rows.append({"Driver": drv, "DriverNumber": num, "LapNumber": float(n), "LapStartDate": start,
                         "LapStartTime": start - T0, "LapTime": pd.Timedelta(seconds=90)})
    return pd.DataFrame(rows)


def _clip(num, date, stamp, name="AAA"):
    return {"driver_number": num, "date": date, "recording_url": f"{BASE}{name}_{num}_{stamp}.mp3"}


@pytest.mark.parametrize("secs,label,phase", [
    (-5, "Before lap 1", "pre"), (0, "Lap 1", "lap"), (89.9, "Lap 1", "lap"), (90, "Lap 2", "lap"),
    (200, "Lap 3", "lap"), (271, "After lap 3", "post"),
])
def test_date_to_lap_mapping(laps, secs, label, phase):
    """Moments before, on each side of a lap line, and after the finish map to the right label."""
    pos = _map_utc_to_lap(_driver_lap_windows(laps, "VER"), T0 + pd.Timedelta(seconds=secs))
    assert (pos["label"], pos["phase"]) == (label, phase)


def test_lap_fraction_and_unreadable_dates(laps):
    """x carries the fraction of the lap completed; a missing date or driver maps to None."""
    win = _driver_lap_windows(laps, "VER")
    assert _map_utc_to_lap(win, T0 + pd.Timedelta(seconds=135))["x"] == pytest.approx(2.5)
    assert _map_utc_to_lap(win, None) is None
    assert _map_utc_to_lap(_driver_lap_windows(laps, "ZZZ"), T0) is None


def test_lap_starts_fall_back_to_session_clock(laps):
    """Without LapStartDate, lap starts come from the session start plus LapStartTime."""
    no_dates = laps.assign(LapStartDate=pd.NaT)
    assert _driver_lap_windows(no_dates, "VER") is None
    win = _driver_lap_windows(no_dates, "VER", T0)
    assert win["start"].tolist() == [T0 + pd.Timedelta(seconds=s) for s in (0, 90, 180)]


def test_recording_time_uses_file_name_only_when_believable():
    """File-name local time (UTC+1) replaces `date` for a 0-120 s lag, not when it is later or far earlier."""
    got = _radio_recording_times([
        _clip(1, "2025-07-06T14:01:40+00:00", "20250706_150110"),   # 30 s lag
        _clip(1, "2025-07-06T14:02:40+00:00", "20250706_150220"),   # 20 s lag
        _clip(1, "2025-07-06T14:03:00+00:00", "20250706_150800"),   # file name 5 min too late
        _clip(1, "2025-07-06T14:30:00+00:00", "20250706_150500"),   # 25 min too early
        {"date": "2025-07-06T14:04:00+00:00", "recording_url": "no-time.mp3"},
    ])
    assert [t.strftime("%H:%M:%S") for t in got] == ["14:01:10", "14:02:20", "14:03:00", "14:30:00", "14:04:00"]


def test_lag_correction_moves_clip_to_the_right_lap(laps):
    """A clip recorded late on lap 1 but published on lap 2 is shown on lap 1."""
    out = _build_team_radio([_clip(1, "2025-07-06T14:01:40+00:00", "20250706_150110")], laps)
    assert out["clips"]["label"].tolist() == ["Lap 1"]


def test_each_clip_uses_its_own_drivers_laps(laps):
    """At 14:01:35 VER is on lap 2 while HAM, 10 s behind, is still on lap 1."""
    out = _build_team_radio([_clip(1, "2025-07-06T14:01:35Z", "x"), _clip(44, "2025-07-06T14:01:35Z", "x")], laps)
    assert dict(zip(out["clips"]["Driver"], out["clips"]["lap"])) == {"VER": 2, "HAM": 1}


def test_bad_clips_are_dropped_and_urls_encoded(laps):
    """Other hosts, unknown drivers, duplicates and dateless clips are skipped; accents are encoded."""
    good = {"driver_number": 1, "date": "2025-07-06T14:00:30Z", "recording_url": BASE + "São_Paulo.mp3"}
    out = _build_team_radio([
        good, good, _clip(99, "2025-07-06T14:00:30Z", "x"), _clip(44, None, "x"), "junk",
        {**good, "recording_url": "https://example.com/a.mp3"},
    ], laps)
    assert out["clips"]["url"].tolist() == [BASE + "S%C3%A3o_Paulo.mp3"]


@pytest.mark.parametrize("clips", [None, [], {"detail": "No results found."}])
def test_empty_responses(laps, clips):
    """No results give empty data and no figure, never an error."""
    out = _build_team_radio(clips, laps, None, None, "VER")
    assert out["clips"].empty and out["events"] == []
    assert build_team_radio_fig(out["clips"]) is None
    assert _build_team_radio([], pd.DataFrame())["clips"].empty


@pytest.mark.parametrize("msg,flag,kind", [
    ("SAFETY CAR DEPLOYED", "", "SAFETY CAR"), ("VIRTUAL SAFETY CAR DEPLOYED", "", "VIRTUAL SAFETY CAR"),
    ("VSC DEPLOYED", None, "VIRTUAL SAFETY CAR"), ("RED FLAG", "RED", "RED FLAG"),
    ("VSC ENDING", "", None), ("SAFETY CAR IN THIS LAP", "", None),
    ("CAR 55 NOTED - SAFETY CAR INFRINGEMENT", "", None), ("GREEN LIGHT", "GREEN", None),
])
def test_event_kinds(msg, flag, kind):
    """Only the start of SC / VSC / red flag periods counts, in both the old and 2026 wording."""
    assert _radio_event_kind(msg, flag) == kind


@pytest.mark.parametrize("time", [pd.Timedelta(seconds=100), T0 + pd.Timedelta(seconds=100)])
def test_events_and_context(laps, time):
    """Events work with both clock styles; a clip 20 s later is tagged, earlier and much later ones are not."""
    rc = pd.DataFrame({"Time": [time], "Message": ["SAFETY CAR DEPLOYED"], "Flag": [""]})
    clips = [_clip(1, f"2025-07-06T14:{m}Z", "x", n) for n, m in (("A", "01:30"), ("B", "02:00"), ("C", "04:45"))]
    out = _build_team_radio(clips, laps, rc, T0, "VER")
    assert [e["label"] for e in out["events"]] == ["Lap 2"]
    assert out["clips"]["context"].tolist() == ["", "20 s after SAFETY CAR", ""]


def test_session_key_resolution(monkeypatch):
    """Free sessions carry a key; FastF1 ones match on start time; pre-2023 makes no request."""
    calls = []

    def fake(url, **kw):
        calls.append(url)
        return [{"session_key": 1, "date_start": "2025-07-05T14:00:00+00:00"},
                {"session_key": 2, "date_start": "2025-07-06T14:00:00+00:00"}]
    monkeypatch.setattr(loader, "_free_api_get_json", fake)
    assert _resolve_radio_session_key(SimpleNamespace(session_key=77)) == 77
    assert _resolve_radio_session_key(SimpleNamespace(date=pd.Timestamp("2021-07-18 14:00"))) is None
    assert calls == []
    assert _resolve_radio_session_key(SimpleNamespace(date=T0)) == 2
    assert _resolve_radio_session_key(SimpleNamespace(date=T0 + pd.Timedelta(days=3))) is None


@pytest.mark.parametrize("age_h,expect_cache", [(1, False), (48, True)])
def test_fetch_saves_to_disk_only_when_settled(monkeypatch, age_h, expect_cache):
    """A list fetched soon after the start is not saved to disk; a 404 (None) becomes []."""
    seen = {}

    def fake(url, **kw):
        seen.update(kw)
        return None
    monkeypatch.setattr(loader, "_free_api_get_json", fake)
    _fetch_team_radio.clear()
    start = pd.Timestamp.now(tz="UTC").tz_localize(None) - pd.Timedelta(hours=age_h)
    assert _fetch_team_radio(f"k{age_h}", SimpleNamespace(session_key=5, t0_utc=start)) == []
    assert seen["use_cache"] is expect_cache


def test_figure(laps):
    """One trace per driver and one line plus label per event."""
    rc = pd.DataFrame({"Time": [pd.Timedelta(seconds=100)], "Message": ["VSC DEPLOYED"], "Flag": [""]})
    out = _build_team_radio([_clip(1, "2025-07-06T14:01:30Z", "x"), _clip(44, "2025-07-06T14:02:30Z", "x")],
                            laps, rc, T0, "VER")
    df = out["clips"].assign(no=[1, 2])
    fig = build_team_radio_fig(df, out["events"], {"VER": "VER · Verstappen"}, {"VER": "#123456"})
    assert isinstance(fig, go.Figure) and len(fig.data) == 2
    assert fig.data[0].y[0] == "VER · Verstappen" and len(fig.layout.shapes) == 1
    assert fig.layout.annotations[0].text == "VSC"
    # an event up to 180 s before the first clip stays on screen
    late = out["clips"].assign(no=[1, 2], x=[23.9, 26.6])
    assert len(build_team_radio_fig(late, [{"kind": "SAFETY CAR", "x": 22.2}]).layout.shapes) == 1

"""Tests for the compact race replay files behind the GitHub Pages app and the dashboard (#224)."""
import numpy as np
import pandas as pd
import pytest
import requests

from src.data import replay
from src.data.replay import EMPTY, STEP_S


def test_encode_round_trip_keeps_big_jumps_and_empty_samples():
    grid = np.array([[[EMPTY, EMPTY, -30000, 30000, 5], [EMPTY, 0, 1, 2, 3]]], dtype=np.int16)
    head, back = replay.decode(replay.encode({"drivers": [{"code": "VER"}], "name": "São Paulo"}, grid))
    assert (back == grid).all()
    assert head["name"] == "São Paulo" and head["n"] == 5 and head["dt"] == STEP_S and head["v"] == replay.VERSION


def test_resample_interpolates_but_leaves_long_holes_empty():
    t = np.array([0.0, 1.0, 2.0, 20.0, 21.0])
    out = replay.resample(t, t * 10 + 1, t * 0 + 7, np.arange(-1, 22, 0.5))
    at = lambda s: out[0][int((s + 1) / 0.5)]
    assert at(0.5) == 6 and at(2) == 21 and at(20.5) == 206
    assert at(-1) == EMPTY and at(10) == EMPTY and at(21.5) == EMPTY


def test_resample_ignores_the_no_signal_position():
    out = replay.resample(np.array([0.0, 1.0, 2.0]), np.array([100.0, 0.0, 300.0]), np.array([5.0, 0.0, 5.0]), np.array([1.0]))
    assert out[0][0] == 200


def test_retired_car_is_found_and_a_running_one_is_not():
    n = 800
    moving = np.stack([np.arange(n) * 40 % 30000, np.zeros(n)]).astype(np.int16)
    parked = moving.copy()
    parked[:, 200:] = parked[:, [200]]
    assert replay.stopped_at(moving, 0.0) is None
    assert replay.stopped_at(parked, 0.0) == pytest.approx(200 * STEP_S, abs=1)
    assert replay.stopped_at(np.full((2, n), EMPTY, dtype=np.int16), -15.0) == -15.0


def test_flag_periods():
    msgs = [(10, "VSC DEPLOYED", ""), (30, "VSC ENDING", ""), (50, "VSC DEPLOYED", ""), (60, "SAFETY CAR DEPLOYED", ""),
            (90, "SAFETY CAR IN THIS LAP", ""), (100, "RED FLAG", "RED"), (150, "PIT EXIT OPEN", ""), (200, "SAFETY CAR DEPLOYED", "")]
    assert replay.flag_periods(msgs, 300) == [
        [10, 30, "VSC"], [50, 60, "VSC"], [60, 90, "SC"], [100, 150, "RED"], [200, 300, "SC"]]
    assert replay.flag_periods([(5, "TRACK LIMITS", "")], 300) == []


def test_order_starts_with_the_grid():
    rows = [(-500, 0, 2), (-400, 0, 1), (-400, 1, 2), (12.34, 1, 1), (12.34, 0, 2)]
    assert replay.order_events(rows, 0.0) == [[0.0, 0, 1], [0.0, 1, 2], [12.3, 0, 2], [12.3, 1, 1]]


def _fake_openf1():
    """Two cars, three 60 s laps of a circle; car 2 is lapped and never pits."""
    t0 = pd.Timestamp("2026-03-01T14:00:00Z")
    iso = lambda s: (t0 + pd.Timedelta(seconds=s)).isoformat()
    def loc(q):
        a, b = (pd.Timestamp(p.split("=")[-1].split("<")[-1], tz="UTC") for p in q.split("&")[1:])
        times = np.arange((a - t0).total_seconds(), (b - t0).total_seconds(), 0.25)
        return [{"date": iso(t), "driver_number": d, "x": 5000 * np.cos((t - d) * np.pi / 30), "y": 5000 * np.sin((t - d) * np.pi / 30)}
                for t in times if t < 185 for d in (1, 2)]
    data = {
        "laps": [{"driver_number": d, "lap_number": n, "date_start": iso(60 * (n - 1) + (d - 1)), "lap_duration": 60.0 + n / 10,
                  "is_pit_out_lap": False} for d in (1, 2) for n in (1, 2, 3)],
        "drivers": [{"driver_number": d, "name_acronym": c, "first_name": "A", "last_name": c, "team_name": "T", "team_colour": "FF8000"}
                    for d, c in ((1, "AAA"), (2, "BBB"))],
        "race_control": [{"date": iso(70), "message": "SAFETY CAR DEPLOYED", "flag": None}],
        "position": [{"date": iso(-60), "driver_number": d, "position": d} for d in (1, 2)],
        "stints": [{"driver_number": 1, "lap_start": 1, "compound": "SOFT", "tyre_age_at_start": 3}],
        "pit": [{"date": iso(65), "driver_number": 1, "lane_duration": 22.04}],
        "intervals": [{"date": iso(8), "driver_number": 1, "gap_to_leader": 0.0}, {"date": iso(8), "driver_number": 2, "gap_to_leader": "+1 LAP"}],
    }
    return lambda endpoint, q: loc(q) if endpoint == "location" else data[endpoint]


def test_from_openf1():
    session = {"session_key": 9, "year": 2026, "session_name": "Race", "circuit_short_name": "Ring", "date_start": "2026-03-01T14:00:00+00:00"}
    head, grid = replay.from_openf1(session, _fake_openf1(), "Test Grand Prix")
    assert [d["code"] for d in head["drivers"]] == ["AAA", "BBB"] and head["drivers"][0]["colour"] == "#FF8000"
    assert grid.shape == (2, 2, int((head["end"] + replay.LEAD_S) / STEP_S + 0.999))
    assert head["drivers"][0]["laps"][0] == [1, 0.0, 60.1] and head["drivers"][0]["stints"] == [[1, "S", 3]]
    assert head["order"][:2] == [[0.0, 0, 1], [0.0, 1, 2]] and head["pits"] == [[65.0, 0, 22.0]]
    assert head["flags"][0][:1] + head["flags"][0][2:] == [70.0, "SC"]
    assert head["gaps"]["v"][0][2] == 0 and head["gaps"]["v"][1][2] == -1
    assert len(head["track"]) > 120
    assert all(abs(np.hypot(*p) - 5000) < 5 for p in head["track"])


def test_from_openf1_without_laps():
    with pytest.raises(ValueError):
        replay.from_openf1({"session_key": 1}, lambda e, q: [], "x")


# ── from_session: replays built from a loaded dashboard session ──────────────

class _Session:
    """Two cars on a circle: AAA starts second and wins, BBB stops on lap 2."""
    drivers = ["1", "2"]

    def __init__(self):
        t = np.arange(980.0, 1400.0, 0.25)
        self.pos_data = {}
        for num, lag, stop in (("1", 0.0, None), ("2", 5.0, 1150.0)):
            a = 2 * np.pi * (np.minimum(t, stop or t[-1]) - 1000 - lag) / 100
            self.pos_data[num] = pd.DataFrame({"SessionTime": pd.to_timedelta(t, unit="s"), "X": 5000 * np.cos(a), "Y": 5000 * np.sin(a)})

    def get_driver(self, num):
        return pd.Series({"Abbreviation": {"1": "AAA", "2": "BBB"}[num], "FullName": num, "TeamName": "T", "GridPosition": {"1": 2.0, "2": 1.0}[num]})


def _session_laps():
    rows = [("1", 1, 1000, 100, 1), ("1", 2, 1100, 100, 1), ("1", 3, 1200, 100, 1), ("2", 1, 1000, 105, 2)]
    laps = pd.DataFrame(rows, columns=["DriverNumber", "LapNumber", "s", "d", "Position"])
    laps["LapStartTime"] = pd.to_timedelta(laps["s"], unit="s")
    laps["LapTime"] = pd.to_timedelta(laps["d"], unit="s")
    laps["Time"] = laps["LapStartTime"] + laps["LapTime"]
    laps["Driver"], laps["Stint"], laps["Compound"], laps["TyreLife"] = laps["DriverNumber"], 1, "SOFT", laps["LapNumber"]
    return laps


def test_from_session_race():
    header, grid = replay.from_session(_Session(), _session_laps(), [(1120.0, "SAFETY CAR DEPLOYED", ""), (1180.0, "SAFETY CAR IN THIS LAP", "")])
    assert [d["code"] for d in header["drivers"]] == ["AAA", "BBB"]
    assert [e[1:] for e in header["order"] if e[0] <= 0] == [[1, 1], [0, 2]]        # the real grid, not lap 1's finish
    assert {k: pos for _, k, pos in header["order"]} == {0: 1, 1: 2}               # the last known places
    assert header["drivers"][0]["out"] is None and header["drivers"][1]["out"] is not None
    assert header["flags"] and header["flags"][0][2] == "SC"
    assert header["gaps"]["v"][1][int(120 / replay.GAP_STEP_S)] == 500             # 5.00 s behind after lap 1
    assert grid.shape[0] == 2 and len(header["track"]) > 20


def test_from_session_ranks_other_sessions_by_best_lap():
    header, _ = replay.from_session(_Session(), _session_laps(), race=False)
    assert header["race"] is False and all(d["out"] is None for d in header["drivers"])
    assert header["order"][0][1:] == [0, 1] and header["order"][-1][1:] == [1, 2]


def test_from_session_without_positions():
    session = _Session()
    session.pos_data = {}
    with pytest.raises(ValueError):
        replay.from_session(session, _session_laps())


# ── Corners for the corner camera (#221) ─────────────────────────────────────

class _Answer:
    def __init__(self, status, body=None):
        self.status_code, self.body = status, body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self.body


def test_corners_for_the_web_app(monkeypatch):
    from scripts import build_replays

    found = {"corners": [{"number": 1, "trackPosition": {"x": 10.6, "y": -3.2}}, {"number": 9, "letter": "A", "trackPosition": {"x": 0, "y": 5}}]}
    for answer, want in ((_Answer(200, found), [[1, "", 11, -3], [9, "A", 0, 5]]), (_Answer(404), []), (_Answer(500), None)):
        monkeypatch.setattr(build_replays.requests, "get", lambda *a, answer=answer, **k: answer)
        assert build_replays.corners(70, 2026) == want         # None: ask again on the next run


def test_corners_for_the_dashboard():
    from src.data import loader
    from src.ui import components

    class Session:
        def get_circuit_info(self):
            return type("Info", (), {"corners": pd.DataFrame({"X": [10.6], "Y": [-3.2], "Number": [4], "Letter": ["B"], "Angle": [0.0]})})

    assert loader._replay_corners.__wrapped__("k", Session()) == [[4, "B", 11, -3]]
    assert loader._replay_corners.__wrapped__("k", object()) == []         # no circuit information
    assert 'corners: [[4, "B", 11, -3]]' in components._replay_html(b"x", True, [[4, "B", 11, -3]])

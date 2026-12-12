"""Regression tests: a session code must resolve to the OpenF1 session of that name (found during #214)."""
import pandas as pd
import pytest

import src.data.loader as loader

# Qatar 2025 as OpenF1 lists it: the Sprint has session_type "Race", Sprint Qualifying "Qualifying"
SESSIONS = [
    {"session_key": k, "session_name": name, "session_type": kind, "date_start": start,
     "location": "Lusail", "country_name": "Qatar", "circuit_short_name": "Lusail"}
    for k, name, kind, start in (
        (9841, "Sprint Qualifying", "Qualifying", "2025-11-28T17:30:00+00:00"),
        (9845, "Sprint", "Race", "2025-11-29T14:00:00+00:00"),
        (9846, "Qualifying", "Qualifying", "2025-11-29T18:00:00+00:00"),
        (9850, "Race", "Race", "2025-11-30T16:00:00+00:00"),
    )
]
EVENT = {"EventDate": pd.Timestamp("2025-11-30"), "Location": "Lusail", "Country": "Qatar"}


@pytest.mark.parametrize("code, key", [("R", 9850), ("S", 9845), ("Q", 9846), ("SQ", 9841)])
def test_sprint_weekend_sessions_are_not_mixed_up(monkeypatch, code, key):
    monkeypatch.setattr(loader, "_free_api_get_json", lambda *a, **k: SESSIONS)
    assert loader._resolve_openf1_session_meta(2025, "Qatar Grand Prix", code, EVENT)["session_key"] == key


def test_session_type_is_used_when_no_name_matches(monkeypatch):
    renamed = [{**SESSIONS[3], "session_name": "Grand Prix"}]
    monkeypatch.setattr(loader, "_free_api_get_json", lambda *a, **k: renamed)
    assert loader._resolve_openf1_session_meta(2025, "Qatar Grand Prix", "R", EVENT)["session_key"] == 9850

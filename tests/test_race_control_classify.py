"""Regression tests: race control messages are classified and keep their lap (found during #215)."""
from types import SimpleNamespace

import pandas as pd

from src.data.loader import _build_race_control_messages

MESSAGES = [
    ("SAFETY CAR DEPLOYED", 7), ("SAFETY CAR IN THIS LAP", 10), ("VSC DEPLOYED", 22), ("VSC ENDING", 22),
    ("VIRTUAL SAFETY CAR DEPLOYED", 30), ("VIRTUAL SAFETY CAR ENDING", 31), ("RED FLAG", 40),
    ("FIA STEWARDS: SAFETY CAR INFRINGEMENT WILL BE INVESTIGATED", 41),
]


def _classify(key):
    rc = pd.DataFrame({"Message": [m for m, _ in MESSAGES], "Lap": [lap for _, lap in MESSAGES], "Flag": None})
    return _build_race_control_messages(key, SimpleNamespace(race_control_messages=rc))


def test_vsc_and_safety_car_calls():
    df = _classify("rc-1")
    assert df["FlagType"].tolist() == ["SAFETY CAR", "CLEAR", "VIRTUAL SAFETY CAR", "CLEAR",
                                       "VIRTUAL SAFETY CAR", "CLEAR", "RED FLAG", "INVESTIGATION"]


def test_lap_column_is_kept_as_lap_number():
    assert _classify("rc-2")["LapNumber"].tolist() == [lap for _, lap in MESSAGES]

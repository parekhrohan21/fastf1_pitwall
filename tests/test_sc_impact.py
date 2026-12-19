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

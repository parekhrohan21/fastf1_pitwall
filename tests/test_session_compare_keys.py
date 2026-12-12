"""Regression test: app.py must not store state under a widget's own key (Streamlit raises; broke session compare, #214)."""
import re
from pathlib import Path

APP = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")


def test_widget_keys_are_not_written_to_in_session_state():
    widgets = set(re.findall(r'\bkey="([^"]+)"', APP))
    written = set(re.findall(r'st\.session_state\["([^"]+)"\]\s*=[^=]', APP))
    assert {"session2", "year2"} <= written and "session2_select" in widgets   # the patterns still find something
    assert widgets & written == set()

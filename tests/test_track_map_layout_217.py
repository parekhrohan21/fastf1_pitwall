"""Regression tests for Issue #217: Track Map placement near top of page after initial charts."""
import ast
from pathlib import Path

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"


def test_track_map_renders_after_opening_pace_charts_and_before_stints():
    """_frag_track_map() must run after ensure_session_telemetry & Fuel-Adjusted Pace, before Tyre Stints."""
    src = APP_PATH.read_text(encoding="utf-8")

    idx_tel = src.index("ensure_session_telemetry(sess)")
    idx_lap_hist = src.index("# ── Lap Time History")
    idx_fuel = src.index("# ── Fuel-Adjusted Pace Analysis")
    idx_track_map = src.index("_frag_track_map()")
    idx_ghost_lap = src.index("_frag_ghost_lap()")
    idx_stints = src.index("# ── Tyre Stint Timeline")
    idx_tel_stop = src.index("if tel1 is None:")
    idx_champ = src.index("# ── Championship Standings & Classification")

    assert idx_tel < idx_lap_hist < idx_fuel < idx_track_map < idx_ghost_lap < idx_stints < idx_tel_stop < idx_champ


def test_track_map_fragment_preserves_unique_key_suffixes():
    """_frag_track_map must stay decorated with @st.fragment and pass distinct key_suffixes (#208)."""
    src = APP_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(APP_PATH))

    frag_fn = next(
        n for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "_frag_track_map"
    )
    dec_names = [
        d.attr if isinstance(d, ast.Attribute) else getattr(d, "id", "")
        for d in frag_fn.decorator_list
    ]
    assert "fragment" in dec_names

    fn_src = ast.get_source_segment(src, frag_fn) or ""
    assert '"sess1"' in fn_src
    assert '"sess2"' in fn_src
    assert '"single"' in fn_src


def test_render_maps_block_degrades_gracefully_without_session_or_lap():
    """render_maps_block must handle missing session/lap cleanly without raising."""
    from unittest.mock import MagicMock
    import src.ui.components as comp

    # Patch st.tabs and st.info so render_maps_block can run headless with lap=None
    orig_tabs, orig_info = comp.st.tabs, comp.st.info
    fake_tabs = [MagicMock() for _ in range(5)]
    for t in fake_tabs:
        t.__enter__.return_value = t
        t.__exit__.return_value = False
    info_msgs = []
    comp.st.tabs = lambda labels: fake_tabs
    comp.st.info = lambda msg: info_msgs.append(msg)
    try:
        comp.render_maps_block(None, "2026_Test_R", "VER", "#3671C6", None, key_suffix="single")
    finally:
        comp.st.tabs = orig_tabs
        comp.st.info = orig_info

    assert len(info_msgs) >= 4

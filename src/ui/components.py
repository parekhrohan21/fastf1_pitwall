"""
Reusable Streamlit UI section renderers, KPI card blocks, HTML leaderboards, and export controls.

Rendering Guardrails:
  1. Unindented HTML Blocks (`4704403` / ADR-036): Multi-line HTML markup passed to
     `st.markdown(..., unsafe_allow_html=True)` must use flush-left concatenated strings
     with zero whitespace-only blank lines or 4-space indentation so CommonMark never
     terminates an HTML block early and renders rows as raw code blocks.
  2. Light/Dark Adaptive Colours: Pure-white constructor hexes (`#ffffff`, e.g. Audi or
     Cadillac) must adapt to `var(--text-color)` in table text so labels stay readable
     on light backgrounds.
  3. Unique Chart Keys (`#208`): Every `st.plotly_chart` rendered inside reusable tabs or
     Session-Compare views must carry a unique `key=` scoped by `sess_k` and `key_suffix`.
  4. Compound Palette: Always read `COMPOUND_COLOURS[name]["fill"]` / `["text"]` / `["letter"]`
     from `src/ui/styles.py` rather than hard-coding tyre hexes.
"""

import base64
import json
from functools import lru_cache
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from src.ui.styles import TEAM_COLOURS, COMPOUND_COLOURS, TRACK_STATUS_MAP
# Explicit cross-module helper imports: _fmt_sec (#205), _build_gap_data (#206),
# and _build_position_data (#207) are called directly by their section renderers below.
from src.data.loader import (
    hex_to_rgb, _team_logo, _team_colour, format_laptime, _fmt_sec, driver_colour,
    _build_driver_labels, _format_classification_time, _map_driver_id_to_number,
    _get_session_winner, _get_default_gp_index, get_constructor_colour,
    is_same_team, _build_constructor_standings, get_driver_standings_points,
    _build_driver_standings, _build_final_classification, _get_telemetry_for_map,
    _build_gap_data, _build_position_data,
    _build_grid_heatmap_data, _build_consistency_analysis,
    _build_weather_correlation_data, _build_track_evolution_data,
    _build_multi_year_comparison, _build_weekend_progression_data, _build_dirty_air_analysis,
    _build_telemetry_latent_manifold, _extract_brag_worthy_moments,
    _build_export_csv, _build_export_parquet, _build_export_json,
    _calculate_braking_metrics, _calculate_traction_metrics, _calculate_gear_shift_metrics,
    _calculate_speed_trap_metrics, _build_teammate_battle_data, _build_strategy_simulation,
    DNA_AXES, _calculate_driving_style_dna,
    _build_corner_geometry_cached, _compare_corner_lines, _build_microsector_delta_cached,
    _build_launch_analysis_data, _load_team_radio,
    _load_overtakes, _overtake_tables,
    _load_battles, BATTLE_CLOSE_GAP_S, BATTLE_MIN_LAPS, BATTLE_TRAIN_MIN,
    CHAMP_NO_POINTS, ChampFetchError, _build_points_progression, _champ_contention, _champ_fl_point,
    _champ_max_left, _champ_points, _earliest_clinch, _leader_requirement, _load_championship_state,
    _load_session_swing, _magic_number, _next_event_scenarios,
    BATTLE_VSC_END_S, SCI_KINDS, SCI_REF_WINDOW_S, _load_sc_impact, _load_replay, _replay_corners,
    _build_ghost_lap_cached
)
from src.charts.plotly import (
    _lap_history_fig, _fuel_pace_fig, _stint_fig, _gap_chart_fig,
    _speed_map_fig, _input_map_fig, build_corner_fig,
    build_grid_heatmap_fig, build_stint_consistency_fig, build_weather_correlation_fig,
    build_track_evolution_fig,
    build_multi_year_comparison_fig, build_braking_efficiency_fig, build_traction_exit_fig, build_gear_shift_fig,
    build_speed_trap_radar_fig, build_speed_trap_bar_fig, build_teammate_matrix_fig,
    build_pit_loss_fig, build_weekend_progression_fig, build_dirty_air_fig,
    build_latent_space_projection_fig, build_strategy_timeline_fig, build_deg_matrix_fig,
    build_driving_style_dna_fig, build_corner_geometry_fig, build_microsector_streamgraph_fig,
    build_launch_analysis_fig, build_team_radio_fig,
    build_overtake_map_fig, build_overtake_hotspots_fig,
    build_battle_gantt_fig, build_drs_train_fig, build_close_time_fig, build_points_progression_fig,
    build_sc_slope_fig, build_ghost_lap_fig
)
# CHANGE (#203): Defer importing src.charts.video (Pillow / imageio) until _render_brag_video_section runs.

def _render_constructor_standings(standings_list, highlight_teams: list, highlight_colours: list):
    """Render constructor standings as a styled HTML table."""
    if not standings_list:
        st.info("ℹ️ Constructors' Championship standings are not available for this session.")
        return

    # Build a map of highlighted teams to their colors
    hl_map = {}
    for team, col in zip(highlight_teams, highlight_colours):
        if team:
            hl_map[team] = col

    rows_html = ""
    for item in standings_list:
        pos = item.get("position", "")
        points = item.get("points", "0")
        wins = item.get("wins", "0")
        constructor = item.get("Constructor", {})
        c_name = constructor.get("name", "")

        # Find matching team highlight color
        is_hl = False
        accent = "transparent"
        for hl_team, col in hl_map.items():
            if is_same_team(hl_team, c_name):
                is_hl = True
                accent = col
                break

        row_bg = f"{accent}18" if is_hl else "transparent"
        border_css = f"border-left: 3px solid {accent};" if is_hl else "border-left: 3px solid transparent;"
        pos_col = f"<span style='color:{accent}; font-weight:700;'>{pos}</span>" if is_hl else str(pos)

        # Get team color for the indicator block
        team_color_hex = get_constructor_colour(c_name)
        team_indicator = ""
        if team_color_hex:
            team_indicator = (
                f"<span style='display:inline-block; width:4px; height:12px; "
                f"background:{team_color_hex}; margin-right:6px; vertical-align:middle;'></span>"
            )

        team_html = f"{team_indicator}{c_name}"

        rows_html += (
            f"<tr style='background:{row_bg}; {border_css}'>"
            f"<td style='padding:7px 10px; text-align:center;'>{pos_col}</td>"
            f"<td style='padding:7px 10px; font-weight:{'600' if is_hl else '400'};'>{team_html}</td>"
            f"<td style='padding:7px 10px; text-align:center;'>{wins}</td>"
            f"<td style='padding:7px 10px; text-align:center;'><b>{points}</b></td>"
            f"</tr>"
        )

    headers = ["Pos", "Constructor", "Wins", "Points"]
    alignments = ["center", "left", "center", "center"]

    th_html = ""
    for h, align in zip(headers, alignments):
        th_html += f"<th style='padding:8px 10px; text-align:{align};'>{h}</th>"

    # Keep HTML unindented with no blank lines so CommonMark never splits the table into a <pre><code> block.
    table_html = (
        "<div style='overflow-x:auto; border-radius:12px; border:1px solid rgba(128,128,128,0.15); margin-bottom:16px;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); opacity:0.6; font-size:10px; "
        f"letter-spacing:1.5px; text-transform:uppercase;'>{th_html}</tr></thead>"
        f"<tbody>{rows_html}</tbody></table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)


def _render_final_classification(df, highlight_drivers: list, highlight_colours: list, fmt_func=None, standings_list=None, laps_df=None):
    """Render official classification results as a styled HTML table."""
    if isinstance(df, str) and df == "PRACTICE":
        st.info("ℹ️ Official classification results are not available for Practice sessions. Please refer to the Fastest Laps Leaderboard above.")
        return

    if df is None or df.empty:
        st.info("Leaderboard not available for this session.")
        return

    # Check if Q1 column exists and has non-nulls (Qualifying)
    is_qualifying = "Q1" in df.columns and df["Q1"].notna().any()
    
    colour_map = dict(zip(highlight_drivers, highlight_colours))
    rows_html = ""
    
    for i, row in df.iterrows():
        drv = str(row["DriverNumber"])
        abbr = str(row.get("Abbreviation", "")).strip()
        last_name = str(row.get("LastName", "")).strip()
        if abbr and abbr != "nan":
            if last_name and last_name != "nan":
                display_drv = f"{drv} · {abbr} · {last_name}"
            else:
                display_drv = f"{drv} · {abbr}"
        else:
            display_drv = drv
            
        is_hl = drv in colour_map
        accent = colour_map.get(drv, "transparent")
        row_bg = f"{accent}18" if is_hl else "transparent"
        border_css = f"border-left: 3px solid {accent};" if is_hl else "border-left: 3px solid transparent;"
        pos_col = f"<span style='color:{accent}; font-weight:700;'>{row['Pos']}</span>" if is_hl else str(row["Pos"])
        
        # Get driver standing details
        drv_abbr = str(row.get("Abbreviation", ""))
        drv_lastname = str(row.get("LastName", ""))
        tot_points = get_driver_standings_points(standings_list, drv_abbr, drv, drv_lastname) if standings_list else "—"

        # Format team name with team color strip / indicator if available
        team_name = str(row.get("TeamName", ""))
        team_color = str(row.get("TeamColor", ""))
        team_html = team_name
        if team_color and team_color != "nan":
            # Add a small team color block before team name
            team_html = (
                f"<span style='display:inline-block; width:4px; height:12px; "
                f"background:#{team_color.lstrip('#')}; margin-right:6px; vertical-align:middle;'></span>"
                f"{team_name}"
            )

        # Count stops for Race/Sprint
        stops_str = "0"
        if not is_qualifying and laps_df is not None and not laps_df.empty:
            if drv_abbr:
                drv_laps = laps_df[laps_df["Driver"] == drv_abbr]
                if not drv_laps.empty:
                    stops_count = drv_laps[drv_laps["PitInTime"].notna() & drv_laps["PitOutTime"].notna()].shape[0]
                    if stops_count == 0 and "PitInTime" in drv_laps.columns:
                        stops_count = int(drv_laps["PitInTime"].notna().sum())
                    stops_str = str(stops_count)

        if is_qualifying:
            # Show Q1, Q2, Q3
            q1_t = format_laptime(row.get("Q1"))
            q2_t = format_laptime(row.get("Q2"))
            q3_t = format_laptime(row.get("Q3"))
            
            rows_html += (
                f"<tr style='background:{row_bg}; {border_css}'>"
                f"<td style='padding:7px 10px; text-align:center;'>{pos_col}</td>"
                f"<td style='padding:7px 10px; font-weight:{'600' if is_hl else '400'};'>{display_drv}</td>"
                f"<td style='padding:7px 10px;'>{team_html}</td>"
                f"<td style='padding:7px 10px; font-family:monospace; font-size:13px;'>{q1_t}</td>"
                f"<td style='padding:7px 10px; font-family:monospace; font-size:13px;'>{q2_t}</td>"
                f"<td style='padding:7px 10px; font-family:monospace; font-size:13px;'>{q3_t}</td>"
                f"<td style='padding:7px 10px; text-align:center; font-family:monospace;'>{tot_points}</td>"
                f"</tr>"
            )
        else:
            # Show Race/Sprint results
            is_first = (i == 0)
            time_status = _format_classification_time(row, is_first=is_first)
            
            points_val = row.get("Points", 0.0)
            points_str = f"{int(points_val)}" if pd.notna(points_val) and points_val % 1 == 0 else f"{points_val}"
            if float(points_val) == 0.0:
                points_str = "0"
            points_str = f"<b>{points_str}</b>" if float(points_val) > 0.0 else points_str
            
            grid_pos = row.get("GridPosition")
            grid_str = f"{int(grid_pos)}" if pd.notna(grid_pos) else "—"
            
            laps_val = row.get("Laps")
            laps_str = f"{int(laps_val)}" if pd.notna(laps_val) else "—"

            rows_html += (
                f"<tr style='background:{row_bg}; {border_css}'>"
                f"<td style='padding:7px 10px; text-align:center;'>{pos_col}</td>"
                f"<td style='padding:7px 10px; font-weight:{'600' if is_hl else '400'};'>{display_drv}</td>"
                f"<td style='padding:7px 10px;'>{team_html}</td>"
                f"<td style='padding:7px 10px; text-align:center;'>{grid_str}</td>"
                f"<td style='padding:7px 10px; font-family:monospace; font-size:13px;'>{time_status}</td>"
                f"<td style='padding:7px 10px; text-align:center;'>{laps_str}</td>"
                f"<td style='padding:7px 10px; text-align:center;'>{stops_str}</td>"
                f"<td style='padding:7px 10px; text-align:center;'>{points_str}</td>"
                f"<td style='padding:7px 10px; text-align:center; font-family:monospace;'>{tot_points}</td>"
                f"</tr>"
            )

    if is_qualifying:
        headers = ["Pos", "Driver", "Team", "Q1", "Q2", "Q3", "CH Points"]
        alignments = ["center", "left", "left", "left", "left", "left", "center"]
    else:
        headers = ["Pos", "Driver", "Team", "Grid", "Time/Status", "Laps", "Stops", "Points", "CH Points"]
        alignments = ["center", "left", "left", "center", "left", "center", "center", "center", "center"]

    th_html = ""
    for h, align in zip(headers, alignments):
        th_html += f"<th style='padding:8px 10px; text-align:{align};'>{h}</th>"

    table_html = (
        "<div style='overflow-x:auto; border-radius:12px; border:1px solid rgba(128,128,128,0.15); margin-bottom:8px;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); opacity:0.6; font-size:10px; "
        f"letter-spacing:1.5px; text-transform:uppercase;'>{th_html}</tr></thead>"
        f"<tbody>{rows_html}</tbody></table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)


def _render_footer() -> None:
    """Render a styled bottom footer indicating design origin."""
    st.markdown(
        "<div style='text-align: center; margin-top: 60px; margin-bottom: 30px; "
        "font-size: 13px; opacity: 0.5; font-family: var(--font-family); color: var(--text-color);'>"
        "Made proudly in Great Britain 🇬🇧"
        "</div>",
        unsafe_allow_html=True
    )


def _session_info_header(session, sess_type_code: str) -> None:
    """Render a slim banner summarising the loaded session."""
    try:
        ev = session.event

        # Human-readable session type
        _type_labels = {
            "R": "Race", "Q": "Qualifying", "SQ": "Sprint Qualifying",
            "SS": "Sprint Shootout", "S": "Sprint",
            "FP1": "Practice 1", "FP2": "Practice 2", "FP3": "Practice 3",
        }
        session_label = _type_labels.get(str(sess_type_code).upper(), str(sess_type_code))

        # Basic event fields — safe fallback for each
        circuit  = str(ev.get("Location",   ev.get("EventName", "—")))
        country  = str(ev.get("Country",    "—"))
        round_no = ev.get("RoundNumber",  "—")
        raw_date = ev.get("EventDate",    None)

        # Format date nicely
        try:
            date_str = pd.Timestamp(raw_date).strftime("%-d %B %Y")
        except Exception:
            date_str = str(raw_date)[:10] if raw_date else "—"

        # Country → flag emoji lookup
        _flags = {
            "United Kingdom": "🇬🇧", "United States": "🇺🇸", "Italy": "🇮🇹",
            "Monaco": "🇲🇨", "Spain": "🇪🇸", "France": "🇫🇷", "Germany": "🇩🇪",
            "Belgium": "🇧🇪", "Netherlands": "🇳🇱", "Hungary": "🇭🇺",
            "Austria": "🇦🇹", "Canada": "🇨🇦", "Australia": "🇦🇺",
            "Japan": "🇯🇵", "China": "🇨🇳", "Bahrain": "🇧🇭",
            "Saudi Arabia": "🇸🇦", "Azerbaijan": "🇦🇿", "Singapore": "🇸🇬",
            "Mexico": "🇲🇽", "Brazil": "🇧🇷", "Abu Dhabi": "🇦🇪",
            "United Arab Emirates": "🇦🇪", "Qatar": "🇶🇦", "Miami": "🇺🇸",
            "Las Vegas": "🇺🇸",
        }
        flag = _flags.get(country, "🏁")

        # Session type → icon
        _type_icons = {
            "Race": "🏆", "Qualifying": "⏱", "Sprint": "⚡",
            "Sprint Qualifying": "⚡", "Sprint Shootout": "⚡",
            "Practice 1": "🔧", "Practice 2": "🔧", "Practice 3": "🔧",
        }
        sess_icon = _type_icons.get(session_label, "🏎")

        st.markdown(
            "<div class='session-info-header' style='"
            "background: linear-gradient(135deg, rgba(var(--primary-rgb), 0.08) 0%, var(--secondary-background-color) 60%); "
            "border: 1px solid rgba(var(--primary-rgb), 0.25); border-left: 4px solid var(--primary-color); "
            "border-radius: 14px; padding: 14px 20px; margin-bottom: 18px; "
            "display: flex; align-items: center; gap: 24px; flex-wrap: wrap;'>"
            f"<div style='font-size: 36px; line-height: 1;'>{flag}</div>"
            "<div style='flex: 1; min-width: 200px;'>"
            f"<div style='font-size: 18px; font-weight: 700; letter-spacing: -0.3px; margin-bottom: 3px;'>{circuit}</div>"
            f"<div style='font-size: 12px; opacity: 0.55; letter-spacing: 0.5px;'>{country} &nbsp;·&nbsp; Round {round_no}</div>"
            "</div>"
            "<div style='display:flex; gap:28px; flex-wrap:wrap;'>"
            "<div style='text-align:center;'>"
            f"<div style='font-size:20px;'>{sess_icon}</div>"
            f"<div style='font-size:11px; opacity:0.6; margin-top:2px;'>{session_label}</div>"
            "</div>"
            "<div style='text-align:center;'>"
            f"<div style='font-size:13px; font-weight:600; color:var(--primary-color); white-space:nowrap;'>{date_str}</div>"
            "<div style='font-size:11px; opacity:0.6; margin-top:2px;'>Event Date</div>"
            "</div></div></div>",
            unsafe_allow_html=True,
        )
    except Exception:
        pass   # Never crash the page for a cosmetic header


def lap_selector(session_obj, driver: str, suffix: str = "", fmt_func=None):
    """
    Render a `'Fastest'` + lap-number dropdown for `driver` and return `(selected_lap, dlaps)`.

    Prefers representative quicklaps (`pick_quicklaps()`) so in/out laps do not skew default
    options, falling back to all timed laps if no quicklap passes FastF1's 107% filter.
    """
    dlaps = session_obj.laps.pick_drivers(driver).pick_quicklaps().reset_index(drop=True)
    if dlaps.empty:
        # Wet or disrupted sessions may have zero quicklaps; fall back to any lap with a valid LapTime
        dlaps = session_obj.laps.pick_drivers(driver).dropna(subset=["LapTime"]).reset_index(drop=True)
    if dlaps.empty:
        st.warning(f"No valid laps for {fmt_func(driver) if fmt_func else driver}.")
        return None, None
    opts   = ["Fastest"] + [str(int(ln)) for ln in dlaps["LapNumber"].tolist()]
    choice = st.selectbox(f"Lap — {fmt_func(driver) if fmt_func else driver}", opts, key=f"lap_{driver}{suffix}")
    lap    = dlaps.loc[dlaps["LapTime"].idxmin()] if choice == "Fastest" \
        else dlaps[dlaps["LapNumber"] == int(choice)].iloc[0]
    return lap, dlaps


def tyre_badge_html(compound: str, age_str: str, fresh: bool) -> str:
    """Build an inline HTML tyre compound pill using canonical `COMPOUND_COLOURS` and tyre age."""
    raw    = str(compound).upper() if compound and compound != "?" else "UNKNOWN"
    pal    = COMPOUND_COLOURS.get(raw, COMPOUND_COLOURS["UNKNOWN"])
    col    = pal["fill"]
    letter = pal["letter"]
    text_col = pal["text"]
    worn_label = "fresh" if fresh else f"{age_str} laps"
    return (
        f"<span class='tyre-badge'>"
        f"<span class='tyre-dot' style='background:{col}; color:{text_col};'>{letter}</span>"
        f"<span style='color:#ccc;'>{raw.title()}</span>"
        f"<span style='color:#555; font-size:11px;'>· {worn_label}</span>"
        f"</span>"
    )


def weather_strip_html(lap) -> str:
    """Build the compact weather and track-status HTML strip (air/track temp, humidity, rain, flag) for `lap`."""
    try:
        w = lap.get_weather_data()
        air = f"{w['AirTemp']:.1f}°C" if not pd.isna(w.get("AirTemp")) else "—"
        trk = f"{w['TrackTemp']:.1f}°C" if not pd.isna(w.get("TrackTemp")) else "—"
        hum = f"{w['Humidity']:.0f}%" if not pd.isna(w.get("Humidity")) else "—"
        rain = "Yes" if w.get("Rainfall") else "No"

        # FastF1 concatenates multiple status codes (e.g. '12') when a flag changes mid-lap
        ts = str(lap.get("TrackStatus", "1"))
        if len(ts) > 1:
            status_str = "Multiple"
        else:
            ico, lbl = TRACK_STATUS_MAP.get(ts, ("🟢", "Clear"))
            status_str = f"{ico} {lbl}"

        return (
            f"<div class='weather-strip'>"
            f"<div class='weather-item'>🌡 <strong>{air}</strong> air</div>"
            f"<div class='weather-item'>☀️ <strong>{trk}</strong> track</div>"
            f"<div class='weather-item'>💧 <strong>{hum}</strong> humidity</div>"
            f"<div class='weather-item'>🌧 Rain: <strong>{rain}</strong></div>"
            f"<div class='weather-item' style='margin-left:auto;'>Track: <strong>{status_str}</strong></div>"
            f"</div>"
        )
    except Exception:
        return ""


def render_live_status_banner(status_info: dict, auto_refresh: bool = False, interval_sec: int = 10):
    """Render broadcast-grade live timing status header banner."""
    active = status_info.get("active", False)
    exists = status_info.get("exists", False)
    size_kb = status_info.get("size_bytes", 0) / 1024.0
    line_count = status_info.get("line_count", 0)
    last_mod = status_info.get("last_modified", "N/A")
    
    badge_color = "#e53e3e" if active else ("#319795" if exists else "#718096")
    badge_text = "LIVE STREAMING" if active else ("LIVE FILE LOADED" if exists else "LIVE MODE IDLE")
    pulse_dot = "<span style='display:inline-block; width:8px; height:8px; border-radius:50%; background:#fff; margin-right:6px;'></span>" if active else ""
    refresh_str = f"ON ({interval_sec}s)" if auto_refresh else "OFF"
    
    st.markdown(
        f"<div style='background: rgba(26, 26, 26, 0.85); border: 1px solid rgba(255,255,255,0.1); "
        f"border-left: 4px solid {badge_color}; border-radius: 8px; padding: 12px 16px; "
        "margin-bottom: 16px; display: flex; align-items: center; justify-content: space-between; "
        "backdrop-filter: blur(10px);'>"
        "<div style='display: flex; align-items: center; gap: 12px;'>"
        f"<div style='background: {badge_color}; color: #ffffff; font-size: 11px; font-weight: 700; "
        "letter-spacing: 1px; padding: 4px 8px; border-radius: 4px; display: flex; align-items: center;'>"
        f"{pulse_dot}{badge_text}</div>"
        f"<div style='color: #ccc; font-size: 13px;'>Packets: <strong>{line_count:,}</strong> | "
        f"Size: <strong>{size_kb:.1f} KB</strong> | Last Update: <strong>{last_mod}</strong></div>"
        "</div>"
        f"<div style='color: #888; font-size: 12px;'>Auto-Refresh: <strong>{refresh_str}</strong></div>"
        "</div>",
        unsafe_allow_html=True,
    )


def render_summary(lap, driver: str, colour: str = "#FF8700", session_obj=None, session_year=None):
    """
    Render the selected-lap summary block for `driver`.

    Displays the driver headshot + constructor banner, 4 lap/sector timing KPI cards,
    4 speed-trap cards (`I1`, `I2`, `FL`, `ST`), the tyre compound/age pill, and the
    ambient weather strip.
    """
    if lap is None:
        return
    try:
        lap_num_str = f"Lap {int(lap.get('LapNumber', '?'))}"
    except Exception:
        lap_num_str = ""

    active_sess = session_obj if session_obj is not None else sess
    active_year = session_year if session_year is not None else year

    try:
        driver_info = active_sess.get_driver(driver)
        raw_team    = driver_info.get("TeamName", "")
        logo_url    = _team_logo(raw_team, int(active_year), st.session_state.get("dark_mode", True))
        headshot_url = driver_info.get("HeadshotUrl", "") or ""
    except Exception:
        raw_team     = ""
        logo_url     = ""
        headshot_url = ""

    # The logo is a background image, not <img>: if F1 moves the file, nothing is drawn and the
    # team name still shows (st.markdown strips onerror handlers, so an <img> would look broken).
    logo_html = f"<div class='team-logo' style=\"background-image:url('{logo_url}');\"></div>" if logo_url else ""
    team_badge_html = (
        f"<div class='team-badge'>{logo_html}<span class='team-name-label'>{raw_team}</span></div>"
        if raw_team else ""
    )

    headshot_html = (
        f"<img src='{headshot_url}' class='driver-headshot' "
        f"onerror=\"this.style.display='none'\" alt='{driver}'>"
        if headshot_url else ""
    )

    st.markdown(
        f"<div class='driver-banner' style='--colour:{colour}; --colour-dim:{colour}18;'>"
        f"{headshot_html}"
        f"<div style='display:flex; flex-direction:column; gap:3px; min-width:0;'>"
        f"<div class='driver-code'>{driver}</div>"
        f"<div class='driver-meta'>{lap_num_str}</div>"
        f"</div>"
        f"{team_badge_html}"
        f"</div>",
        unsafe_allow_html=True,
    )

    # ── Lap time + sectors
    c1, c2, c3, c4 = st.columns(4)

    def mc(col_obj, label, value):
        col_obj.markdown(
            f"<div class='metric-card' style='--accent:{colour};'>"
            f"<div class='metric-label'>{label}</div>"
            f"<div class='metric-value'>{value}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )

    mc(c1, "Lap Time",  format_laptime(lap.get("LapTime")))
    mc(c2, "Sector 1",  format_laptime(lap.get("Sector1Time")))
    mc(c3, "Sector 2",  format_laptime(lap.get("Sector2Time")))
    mc(c4, "Sector 3",  format_laptime(lap.get("Sector3Time")))

    # ── Speed traps (if available)
    si1 = lap.get("SpeedI1"); si2 = lap.get("SpeedI2")
    sfl = lap.get("SpeedFL"); sst = lap.get("SpeedST")
    speed_cols = [
        ("I1  Speed",  f"{si1:.0f} km/h"  if si1 and not pd.isna(si1) else "—"),
        ("I2  Speed",  f"{si2:.0f} km/h"  if si2 and not pd.isna(si2) else "—"),
        ("FL  Speed",  f"{sfl:.0f} km/h"  if sfl and not pd.isna(sfl) else "—"),
        ("ST  Speed",  f"{sst:.0f} km/h"  if sst and not pd.isna(sst) else "—"),
    ]
    sc1, sc2, sc3, sc4 = st.columns(4)
    for col_obj, (lbl, val) in zip([sc1, sc2, sc3, sc4], speed_cols):
        col_obj.markdown(
            f"<div class='metric-card' style='--accent:#333;'>"
            f"<div class='metric-label'>{lbl}</div>"
            f"<div class='metric-value' style='font-size:16px; color:#aaa;'>{val}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )

    # ── Tyre badge + weather
    compound = lap.get("Compound", "?")
    tyre_age = lap.get("TyreLife", "?")
    try:
        tyre_age_str = str(int(tyre_age)) if tyre_age != "?" and not pd.isna(tyre_age) else "?"
    except Exception:
        tyre_age_str = "?"
    fresh = lap.get("FreshTyre", False)

    st.markdown(
        f"<div style='margin-top:10px; display:flex; align-items:center; gap:10px;'>"
        f"{tyre_badge_html(compound, tyre_age_str, fresh)}"
        f"</div>",
        unsafe_allow_html=True,
    )
    st.markdown(weather_strip_html(lap), unsafe_allow_html=True)


def render_session_stats(driver: str, colour: str, session_obj=None, all_laps=None):
    """
    Render 6 whole-session KPI cards for `driver`: Grid Position, Finish Position,
    Classification Status, Best Lap, Race Pace (107%-filtered median), and Top Speed (`SpeedST`).
    """
    try:
        active_sess = session_obj if session_obj is not None else sess
        active_laps = all_laps if all_laps is not None else _all_laps1
        
        drv_info = active_sess.get_driver(driver)
        grid = drv_info.get("GridPosition", "N/A")
        pos = drv_info.get("Position", "N/A")
        status = str(drv_info.get("Status", "N/A"))
        try:
            grid_str = f"P{int(grid)}" if pd.notna(grid) else "N/A"
        except Exception:
            grid_str = str(grid)
        try:
            pos_str = f"P{int(pos)}" if pd.notna(pos) else "N/A"
        except Exception:
            pos_str = str(pos)

        dlaps = active_laps[active_laps["Driver"] == driver].copy()
        
        # Best Lap
        if not dlaps.empty and "LapTime" in dlaps.columns:
            best_lap = format_laptime(dlaps["LapTime"].min())
        else:
            best_lap = "N/A"
            
        # Top Speed
        if not dlaps.empty and "SpeedST" in dlaps.columns:
            max_speed = dlaps["SpeedST"].max()
            speed_str = f"{max_speed:.0f} km/h" if pd.notna(max_speed) else "N/A"
        else:
            speed_str = "N/A"
            
        # Avg Pace (Median of valid laps)
        if not dlaps.empty and "LapTime" in dlaps.columns:
            valid_laps = dlaps.dropna(subset=["LapTime"])
            if not valid_laps.empty:
                min_t = valid_laps["LapTime"].dt.total_seconds().min()
                valid_secs = valid_laps["LapTime"].dt.total_seconds()
                valid_secs = valid_secs[valid_secs < min_t * 1.07]
                avg_pace = pd.to_timedelta(valid_secs.median(), unit="s")
                avg_pace_str = format_laptime(avg_pace)
            else:
                avg_pace_str = "N/A"
        else:
            avg_pace_str = "N/A"

        c1, c2, c3 = st.columns(3)
        c4, c5, c6 = st.columns(3)

        def mc(col_obj, label, value):
            col_obj.markdown(
                f"<div class='metric-card' style='--accent:{colour}; margin-bottom: 14px;'>"
                f"<div class='metric-label'>{label}</div>"
                f"<div class='metric-value' style='font-size: clamp(16px, 2vw, 22px);'>{value}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

        mc(c1, "Grid Position", grid_str)
        mc(c2, "Finish Position", pos_str)
        mc(c3, "Status", status)
        mc(c4, "Best Lap", best_lap)
        mc(c5, "Race Pace (Avg)", avg_pace_str)
        mc(c6, "Top Speed (ST)", speed_str)
    except Exception as e:
        st.warning(f"Session data unavailable for {driver}.")


def _render_fuel_sim_leaderboard(sim_df, highlight_drivers: list, highlight_colours: list, fmt_func=None):
    """Render fuel-corrected simulated qualifying leaderboard as a styled HTML table."""
    colour_map = dict(zip(highlight_drivers, highlight_colours))
    rows_html = ""
    for _, row in sim_df.iterrows():
        drv        = str(row["Driver"])
        is_hl      = drv in colour_map
        accent     = colour_map.get(drv, "transparent")
        row_bg     = f"{accent}18" if is_hl else "transparent"
        border_css = f"border-left: 3px solid {accent};" if is_hl else "border-left: 3px solid transparent;"
        pos_col    = f"<span style='color:{accent}; font-weight:700;'>{row['Pos']}</span>" if is_hl else str(row["Pos"])
        
        med_time = row["MedianAdjSec"]
        med_time_str = f"{int(med_time//60)}:{med_time%60:06.3f}"
        
        best_time = row["BestAdjSec"]
        best_time_str = f"{int(best_time//60)}:{best_time%60:06.3f}"
        
        gap = row["GapToLeader"]
        gap_str = "—" if row["Pos"] == 1 else f"+{gap:.3f}s"
        
        # Compound color dot helper for best lap compound
        best_comp = str(row.get("BestCompound", "UNKNOWN")).upper()
        dot_col = COMPOUND_COLOURS.get(best_comp, COMPOUND_COLOURS["UNKNOWN"])["fill"]
        cmp_html = (
            f"<span style='display:inline-block; width:8px; height:8px; "
            f"border-radius:50%; background:{dot_col}; margin-right:5px; vertical-align:middle;'></span>"
            f"{best_comp.title()}"
        )
        
        rows_html += (
            f"<tr style='background:{row_bg}; {border_css}'>"
            f"<td style='padding:7px 10px; text-align:center;'>{pos_col}</td>"
            f"<td style='padding:7px 10px; font-weight:{'600' if is_hl else '400'};'>{fmt_func(drv) if fmt_func else drv}</td>"
            f"<td style='padding:7px 10px; font-family:monospace; font-size:13px;'>{med_time_str}</td>"
            f"<td style='padding:7px 10px; font-family:monospace; font-size:12px; opacity:0.7;'>{gap_str}</td>"
            f"<td style='padding:7px 10px; font-family:monospace; font-size:13px;'>{best_time_str}</td>"
            f"<td style='padding:7px 10px;'>{cmp_html}</td>"
            f"<td style='padding:7px 10px; text-align:center;'>{row['Laps']}</td>"
            "</tr>"
        )

    table_html = (
        "<div style='overflow-x:auto; border-radius:12px; border:1px solid rgba(128,128,128,0.15); margin-bottom:8px;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); opacity:0.6; font-size:10px; "
        "letter-spacing:1.5px; text-transform:uppercase;'>"
        "<th style='padding:8px 10px;'>Pos</th>"
        "<th style='padding:8px 10px; text-align:left;'>Driver</th>"
        "<th style='padding:8px 10px; text-align:left;'>Median Fuel-Adj Time</th>"
        "<th style='padding:8px 10px; text-align:left;'>Gap</th>"
        "<th style='padding:8px 10px; text-align:left;'>Best Fuel-Adj Lap</th>"
        "<th style='padding:8px 10px; text-align:left;'>Tyre (Best)</th>"
        "<th style='padding:8px 10px;'>Laps Run</th>"
        f"</tr></thead><tbody>{rows_html}</tbody></table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)


def _render_pit_table(stops: list[dict], colour: str, driver_label: str) -> str:
    """Build an HTML pit stop table for one driver."""
    def _cmp_dot(cmp: str) -> str:
        pal = COMPOUND_COLOURS.get(cmp.upper(), COMPOUND_COLOURS["UNKNOWN"])
        return (
            f"<span style='display:inline-block; width:8px; height:8px; border-radius:50%; "
            f"background:{pal['fill']}; margin-right:5px; vertical-align:middle;'></span>"
        )

    rows_html = ""
    for idx, s in enumerate(stops):
        row_bg = "rgba(255,255,255,0.03)" if idx % 2 == 0 else "transparent"
        dur    = f"{s['duration']:.1f}s" if s["duration"] is not None else "—"
        rows_html += (
            f"<tr style='background:{row_bg};'>"
            f"<td style='padding:7px 10px; color:#aaa;'>#{idx+1}</td>"
            f"<td style='padding:7px 10px;'>Lap {s['lap']}</td>"
            f"<td style='padding:7px 10px; font-weight:600; color:{colour};'>{dur}</td>"
            f"<td style='padding:7px 10px;'>{_cmp_dot(s['old_cmp'])}{s['old_cmp']}</td>"
            f"<td style='padding:7px 10px;'>{_cmp_dot(s['new_cmp'])}{s['new_cmp']}</td>"
            f"</tr>"
        )

    return (
        f"<div style='margin-bottom:16px;'>"
        f"<div style='font-size:12px; font-weight:600; color:{colour}; "
        f"letter-spacing:0.5px; margin-bottom:6px;'>{driver_label}</div>"
        f"<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        f"<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); "
        f"font-size:11px; opacity:0.55; text-transform:uppercase; letter-spacing:0.5px;'>"
        f"<th style='padding:5px 10px; text-align:left;'>Stop</th>"
        f"<th style='padding:5px 10px; text-align:left;'>Lap</th>"
        f"<th style='padding:5px 10px; text-align:left;'>Duration</th>"
        f"<th style='padding:5px 10px; text-align:left;'>From</th>"
        f"<th style='padding:5px 10px; text-align:left;'>To</th>"
        f"</tr></thead>"
        f"<tbody>{rows_html}</tbody>"
        f"</table></div>"
    )


def _render_leaderboard(lb_df, highlight_drivers: list, highlight_colours: list, fmt_func=None):
    """Render leaderboard as a styled HTML table."""
    colour_map = dict(zip(highlight_drivers, highlight_colours))
    rows_html = ""
    for _, row in lb_df.iterrows():
        drv        = str(row["Driver"])
        is_hl      = drv in colour_map
        accent     = colour_map.get(drv, "transparent")
        row_bg     = f"{accent}18" if is_hl else "transparent"
        border_css = f"border-left: 3px solid {accent};" if is_hl else "border-left: 3px solid transparent;"
        pos_col    = f"<span style='color:{accent}; font-weight:700;'>{row['Pos']}</span>" if is_hl else str(row["Pos"])

        # Compound colour dot — derived from canonical COMPOUND_COLOURS
        cmp     = str(row["Compound"])
        dot_col = COMPOUND_COLOURS.get(cmp.upper(), COMPOUND_COLOURS["UNKNOWN"])["fill"]
        cmp_html = (
            f"<span style='display:inline-block; width:8px; height:8px; "
            f"border-radius:50%; background:{dot_col}; margin-right:5px; vertical-align:middle;'></span>"
            f"{cmp}"
        )

        rows_html += (
            f"<tr style='background:{row_bg}; {border_css}'>"
            f"<td style='padding:7px 10px; text-align:center;'>{pos_col}</td>"
            f"<td style='padding:7px 10px; font-weight:{'600' if is_hl else '400'};'>{fmt_func(drv) if fmt_func else drv}</td>"
            f"<td style='padding:7px 10px; font-family:monospace; font-size:13px;'>{row['Time']}</td>"
            f"<td style='padding:7px 10px; font-family:monospace; font-size:12px; opacity:0.7;'>{row['Gap']}</td>"
            f"<td style='padding:7px 10px;'>{cmp_html}</td>"
            f"<td style='padding:7px 10px; text-align:center;'>{row['Lap']}</td>"
            f"<td style='padding:7px 10px; text-align:center;'>{row['Top Speed (km/h)']}</td>"
            "</tr>"
        )

    table_html = (
        "<div style='overflow-x:auto; border-radius:12px; border:1px solid rgba(128,128,128,0.15); margin-bottom:8px;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); opacity:0.6; font-size:10px; "
        "letter-spacing:1.5px; text-transform:uppercase;'>"
        "<th style='padding:8px 10px;'>Pos</th>"
        "<th style='padding:8px 10px; text-align:left;'>Driver</th>"
        "<th style='padding:8px 10px; text-align:left;'>Time</th>"
        "<th style='padding:8px 10px; text-align:left;'>Gap</th>"
        "<th style='padding:8px 10px; text-align:left;'>Compound</th>"
        "<th style='padding:8px 10px;'>Lap</th>"
        "<th style='padding:8px 10px;'>Top Speed</th>"
        f"</tr></thead><tbody>{rows_html}</tbody></table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)


def _render_ideal_lap_section(ideal_df, highlight_drivers: list, highlight_colours: list, fmt_func=None):
    """Render per-driver Theoretical Best vs Actual Best cards and the full-grid Ideal Lap table."""
    if ideal_df is None or ideal_df.empty:
        st.info("Ideal lap analysis not available for this session.")
        return

    # Build top KPI cards for selected driver(s): Delta = ActualBest - TheoreticalBest
    # ("Time Left on Table"). Deltas <= 0.05 s are shaded green (hooked-up lap); larger gaps are red.
    _delta_cards_html = ""
    for _cd, _cc in zip(highlight_drivers, highlight_colours):
        _row = ideal_df[ideal_df["Driver"] == _cd]
        if _row.empty:
            continue
        _r = _row.iloc[0]
        _sign = "+" if _r["Delta"] >= 0 else "-"
        _delta_str = f"{_sign}{abs(_r['Delta']):.3f}s"
        _delta_col  = "#ff6b6b" if _r["Delta"] > 0.05 else "#51cf66"
        _delta_cards_html += (
            f"<div style='background:var(--secondary-background-color);"
            f" border:1px solid rgba(128,128,128,0.15); border-radius:12px;"
            f" padding:14px 18px; flex:1; min-width:220px;'>"
            f"<div style='font-size:11px; font-weight:600; letter-spacing:1px;"
            f" text-transform:uppercase; color:{_cc}; margin-bottom:8px;'>"
            f"{fmt_func(_cd) if fmt_func else _cd}</div>"
            f"<div style='display:grid; grid-template-columns:1fr 1fr 1fr; gap:6px;"
            f" margin-bottom:10px;'>"
            f"<div style='font-size:11px; opacity:0.6;'>S1</div>"
            f"<div style='font-size:11px; opacity:0.6;'>S2</div>"
            f"<div style='font-size:11px; opacity:0.6;'>S3</div>"
            f"<div style='font-size:13px; font-weight:600;'>{_r['BestS1']:.3f}s</div>"
            f"<div style='font-size:13px; font-weight:600;'>{_r['BestS2']:.3f}s</div>"
            f"<div style='font-size:13px; font-weight:600;'>{_r['BestS3']:.3f}s</div>"
            f"<div style='font-size:10px; opacity:0.45;'>Lap {int(_r['BestS1Lap'])}</div>"
            f"<div style='font-size:10px; opacity:0.45;'>Lap {int(_r['BestS2Lap'])}</div>"
            f"<div style='font-size:10px; opacity:0.45;'>Lap {int(_r['BestS3Lap'])}</div>"
            f"</div>"
            f"<div style='border-top:1px solid rgba(128,128,128,0.15);"
            f" padding-top:8px; display:flex; justify-content:space-between;"
            f" align-items:center;'>"
            f"<div><div style='font-size:10px; opacity:0.5;'>Theoretical Best</div>"
            f"<div style='font-size:15px; font-weight:700;'>"
            f"{_fmt_sec(_r['TheoreticalBest'])}</div></div>"
            f"<div style='text-align:right;'>"
            f"<div style='font-size:10px; opacity:0.5;'>Time Left on Table</div>"
            f"<div style='font-size:15px; font-weight:700; color:{_delta_col};'>"
            f"{_delta_str}</div></div>"
            f"</div></div>"
        )

    if _delta_cards_html:
        st.markdown(
            f"<div style='display:flex; gap:12px; flex-wrap:wrap; margin-bottom:16px;'>"
            f"{_delta_cards_html}</div>",
            unsafe_allow_html=True,
        )

    # ── Full-field ideal lap table ─────────────────────────────────────────────
    _hl_set = set(highlight_drivers)
    _tbl_rows = ""
    for _, _r in ideal_df.iterrows():
        _is_hl  = _r["Driver"] in _hl_set
        _hl_col = highlight_colours[highlight_drivers.index(_r["Driver"])] if _is_hl else None
        _row_style = (
            f"border-left: 3px solid {_hl_col};"
            f" background: rgba({hex_to_rgb(_hl_col) if _hl_col else '0,0,0'},0.06);"
        ) if _is_hl and _hl_col else ""

        _gap_str  = "—" if _r["GapToPole"] < 0.001 else f"+{_r['GapToPole']:.3f}s"
        _sign     = "+" if _r["Delta"] >= 0 else "-"
        _d_str    = f"{_sign}{abs(_r['Delta']):.3f}s"
        _d_col    = "#ff6b6b" if _r["Delta"] > 0.05 else "#51cf66"
        _name     = fmt_func(_r["Driver"]) if fmt_func else _r["Driver"]

        _tbl_rows += (
            f"<tr style='{_row_style}'>"
            f"<td style='padding:7px 10px; opacity:0.5;'>{int(_r['Pos'])}</td>"
            f"<td style='padding:7px 10px; font-weight:{'700' if _is_hl else '400'};'>"
            f"{_name}</td>"
            f"<td style='padding:7px 10px;'>{_r['BestS1']:.3f}s</td>"
            f"<td style='padding:7px 10px;'>{_r['BestS2']:.3f}s</td>"
            f"<td style='padding:7px 10px;'>{_r['BestS3']:.3f}s</td>"
            f"<td style='padding:7px 10px; font-weight:600;'>"
            f"{_fmt_sec(_r['TheoreticalBest'])}</td>"
            f"<td style='padding:7px 10px; opacity:0.6;'>{_gap_str}</td>"
            f"<td style='padding:7px 10px; font-weight:600; color:{_d_col};'>{_d_str}</td>"
            f"</tr>"
        )

    _ideal_tbl = (
        "<div style='background:var(--secondary-background-color); "
        "border:1px solid rgba(128,128,128,0.15); border-radius:12px; "
        "padding:16px 20px; overflow-x:auto;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); "
        "font-size:11px; opacity:0.55; text-transform:uppercase; letter-spacing:0.5px;'>"
        "<th style='padding:5px 10px; text-align:left;'>Pos</th>"
        "<th style='padding:5px 10px; text-align:left;'>Driver</th>"
        "<th style='padding:5px 10px; text-align:left;'>Best S1</th>"
        "<th style='padding:5px 10px; text-align:left;'>Best S2</th>"
        "<th style='padding:5px 10px; text-align:left;'>Best S3</th>"
        "<th style='padding:5px 10px; text-align:left;'>Theoretical Best</th>"
        "<th style='padding:5px 10px; text-align:left;'>Gap to Pole</th>"
        "<th style='padding:5px 10px; text-align:left;'>Time on Table</th>"
        f"</tr></thead><tbody>{_tbl_rows}</tbody></table></div>"
    )
    st.markdown(_ideal_tbl, unsafe_allow_html=True)


def _render_gap_to_leader_section(sess_k, laps_df, session_obj, highlight_drivers, highlight_colours, fmt_func=None, rc_messages=None):
    """
    Render the Gap-to-Leader evolution chart with flag-zone overlays and Final/Peak Gap KPI cards.

    Returns the Plotly `Figure` so `app.py` can include it in the Post-Race Debrief PDF export.
    """
    gtl_data, ts_data = _build_gap_data(sess_k, laps_df, session_obj)
    if gtl_data is None:
        st.info("Gap to Leader data is not available for this session.")
        return None

    # Check highlight drivers are actually in the dataset
    highlight = [d for d in highlight_drivers if d in gtl_data]
    colours = [highlight_colours[highlight_drivers.index(d)] for d in highlight]

    gtl_fig = _gap_chart_fig(gtl_data, highlight, colours, session_obj.laps, rc_messages=rc_messages)
    # CHANGE (#208): unique key prevents StreamlitDuplicateElementId in Session-Compare Mode tabs
    st.plotly_chart(gtl_fig, width="stretch", key=f"gap_to_leader_{sess_k}", config={"displayModeBar": False})

    # Show quick stats below the chart
    stat_cols = st.columns(len(highlight))
    for col, drv, col_colour in zip(stat_cols, highlight, colours):
        gap_s = gtl_data[drv]
        final_gap = gap_s.iloc[-1]
        max_gap   = gap_s.max()
        drv_lbl = fmt_func(drv) if fmt_func else drv
        col.markdown(
            f"<div class='metric-card'>"
            f"<div class='metric-label'>{drv_lbl} — Final Gap</div>"
            f"<div class='metric-value' style='color:{col_colour};'>+{final_gap:.1f}s</div>"
            f"<div class='metric-sub'>Peak: +{max_gap:.1f} s behind leader</div>"
            f"</div>",
            unsafe_allow_html=True,
        )
    return gtl_fig


def _render_position_section(sess_k, laps_df, highlight_drivers, highlight_colours, fmt_func=None):
    """
    Render the lap-by-lap Race Position chart (`P1` at top) with faint field context lines
    and vivid team-coloured traces for the selected driver(s). Returns the Plotly `Figure`.
    """
    pos_data = _build_position_data(sess_k, laps_df)
    if pos_data is None or not pos_data:
        st.info("Race position data is not available for this session type "
                "(only Race and Sprint sessions carry lap-by-lap position data).")
        return None

    highlight = {}
    for drv, col in zip(highlight_drivers, highlight_colours):
        highlight[drv] = col

    pos_fig = go.Figure()

    # ── All drivers — faint grey background lines
    for _drv, _series in pos_data.items():
        if _drv in highlight:
            continue   # drawn as highlighted traces below
        drv_lbl = fmt_func(_drv) if fmt_func else _drv
        pos_fig.add_trace(go.Scatter(
            x=_series.index.tolist(),
            y=_series.tolist(),
            mode="lines",
            name=drv_lbl,
            line=dict(color="rgba(160,160,160,0.18)", width=1),
            hovertemplate=(
                f"<b>{drv_lbl}</b><br>"
                "Lap %{x}<br>P%{y}<extra></extra>"
            ),
            showlegend=False,
        ))

    # ── Selected driver(s) — vivid team-coloured lines with markers
    for _drv, _col in highlight.items():
        if _drv not in pos_data:
            continue
        _series = pos_data[_drv]
        drv_lbl = fmt_func(_drv) if fmt_func else _drv
        pos_fig.add_trace(go.Scatter(
            x=_series.index.tolist(),
            y=_series.tolist(),
            mode="lines+markers",
            name=drv_lbl,
            line=dict(color=_col, width=2.5),
            marker=dict(size=4, color=_col),
            hovertemplate=(
                f"<b>{drv_lbl}</b><br>"
                "Lap %{x}<br>P%{y}<extra></extra>"
            ),
            showlegend=True,
        ))

    # Max lap for x range
    _max_lap = max(
        (s.index.max() for s in pos_data.values() if not s.empty),
        default=1,
    )

    pos_fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=0, r=0, t=12, b=0),
        height=360,
        xaxis=dict(
            title="Lap",
            range=[1, _max_lap],
            gridcolor="rgba(128,128,128,0.12)",
            zeroline=False,
        ),
        yaxis=dict(
            title="Position",
            autorange="reversed",   # P1 at top
            tickmode="linear",
            tick0=1,
            dtick=1,
            gridcolor="rgba(128,128,128,0.12)",
            zeroline=False,
        ),
        legend=dict(
            orientation="h",
            yanchor="bottom", y=1.02,
            xanchor="right",  x=1,
            font=dict(size=11),
        ),
        font=dict(color="#888888", size=11),
        hoverlabel=dict(bgcolor="rgba(20,20,20,0.85)", font_size=12),
    )

    # CHANGE (#208): unique key prevents StreamlitDuplicateElementId in Session-Compare Mode tabs
    st.plotly_chart(pos_fig, width="stretch", key=f"race_position_{sess_k}", config={"displayModeBar": False})
    return pos_fig



@lru_cache(maxsize=1)
def _replay_player() -> tuple[str, str]:
    """The player's CSS and JavaScript (onboard.js must come first), shared with the GitHub Pages app (web/)."""
    web = Path(__file__).resolve().parents[2] / "web"
    return (web / "replay.css").read_text(encoding="utf-8"), "\n".join((web / f).read_text(encoding="utf-8") for f in ("onboard.js", "replay.js"))


def _replay_html(blob: bytes, dark: bool, corners: list[list] = ()) -> str:
    """A self-contained page with the replay player and one session's data, for components.html."""
    css, js = _replay_player()
    return (
        f"<!DOCTYPE html><html lang='en-GB' data-theme='{'dark' if dark else 'light'}'><meta name='viewport' content='width=device-width'>"
        f"<style>{css} html, body {{ margin: 0; height: 100%; background: transparent; }}\n@media (max-width: 840px) {{ .rp {{ grid-template-rows: 380px auto auto; }} }}</style><div id='replay' style='height:100%'></div>"
        f"<script>{js}\nconst bytes = Uint8Array.from(atob('{base64.b64encode(blob).decode()}'), c => c.charCodeAt(0));"
        "PitWallReplay.decode(bytes.buffer).then(d => {"
        "const el = document.getElementById('replay'), frame = window.frameElement; "
        f"PitWallReplay.mount(el, d, {{ corners: {json.dumps(list(corners))} }});"
        # Narrow screens stack the race order under the map: grow the frame so only the page scrolls
        "const fit = () => { if (!frame) return; frame.style.setProperty('height', (innerWidth <= 840 ? el.firstElementChild.offsetHeight : 760) + 'px', 'important');"
        # Streamlit's own wrappers keep the height passed to components.html, so let them grow too
        "for (let box = frame.parentElement, i = 0; box && i < 3 && !box.matches('[data-testid=stVerticalBlock]'); box = box.parentElement, i++) box.style.setProperty('height', 'auto', 'important'); };"
        "new ResizeObserver(fit).observe(el.firstElementChild); addEventListener('resize', fit); });</script></html>"
    )


def render_maps_block(session_obj, sess_k: str, driver: str, colour: str, lap, key_suffix: str = "single",
                      other_driver: str | None = None, other_colour: str | None = None, other_lap=None,
                      fmt_func=None, **kwargs):
    """
    Render the 5-tab interactive circuit analysis suite:
      1. Track Map (single-driver circuit trace or 25-mini-sector speed dominance)
      2. Driver Inputs (full-throttle / braking / coasting GPS overlay)
      3. Race Replay (canvas player from web/replay.js, shared with the GitHub Pages app, #224)
      4. Corner Analysis (apex speed, braking distance, steering angle, DRS)
      5. Traction & Exit (throttle pick-up dynamics with unique `maptab_{key_suffix}` keys)
    """
    compare = bool(other_driver and other_lap is not None)
    map_tab1, map_tab2, map_tab3, map_tab4, map_tab5 = st.tabs([
        "🎨  Track Map",
        "🕹️  Driver Inputs",
        "🎬  Race Replay",
        "🔍  Corner Analysis",
        "⚡  Traction & Exit"
    ])
    
    with map_tab1:
        if session_obj is not None and lap is not None:
            l_obj = lap
            l_obj2 = other_lap if compare else None
            fig, warning_msg = _speed_map_fig(l_obj, driver, colour, sess_k, l_obj2, other_driver, other_colour)
            if warning_msg:
                st.warning(warning_msg)
            if fig:
                # unique key (#208): session key + key_suffix ("single" / "sess1" / "sess2")
                # keeps each Track Map's charts distinct when two sessions are shown in tabs
                st.plotly_chart(fig, width="stretch", key=f"speed_map_{sess_k}_{key_suffix}", config={"displayModeBar": False})
        else:
            st.info("Load a session to view track dominance map.")
            
    with map_tab2:
        if session_obj is not None and lap is not None:
            if compare and other_lap is not None:
                col_inp1, col_inp2 = st.columns(2)
                with col_inp1:
                    st.markdown(f"<div style='font-size: 14px; font-weight: bold; color: {colour}; margin-bottom: 8px;'>{fmt_func(driver) if fmt_func else driver}</div>", unsafe_allow_html=True)
                    fig1, w1 = _input_map_fig(lap, driver, colour, sess_k)
                    if w1: st.warning(w1)
                    # d1 / d2 in the key: the two drivers' input maps sit side by side
                    if fig1: st.plotly_chart(fig1, width="stretch", key=f"input_map_d1_{sess_k}_{key_suffix}", config={"displayModeBar": False})
                with col_inp2:
                    st.markdown(f"<div style='font-size: 14px; font-weight: bold; color: {other_colour}; margin-bottom: 8px;'>{fmt_func(other_driver) if fmt_func else other_driver}</div>", unsafe_allow_html=True)
                    fig2, w2 = _input_map_fig(other_lap, other_driver, other_colour, sess_k)
                    if w2: st.warning(w2)
                    if fig2: st.plotly_chart(fig2, width="stretch", key=f"input_map_d2_{sess_k}_{key_suffix}", config={"displayModeBar": False})
            else:
                fig1, w1 = _input_map_fig(lap, driver, colour, sess_k)
                if w1: st.warning(w1)
                if fig1: st.plotly_chart(fig1, width="stretch", key=f"input_map_single_{sess_k}_{key_suffix}", config={"displayModeBar": False})
        else:
            st.info("Load a session to view driver inputs map.")
            
    with map_tab3:
        if session_obj is not None:
            with st.spinner("Preparing the replay..."):
                race = str(getattr(session_obj, "name", "")) in ("Race", "Sprint")
                blob = _load_replay(sess_k, session_obj, race)
            if blob is None:
                st.info("No replay for this session: there are no recorded car positions for it. "
                        "Races and Sprints from 2023 on have one.")
            else:
                components.html(_replay_html(blob, st.session_state.get("dark_mode", True),
                                             _replay_corners(sess_k, session_obj)), height=760)
                st.caption("Tap a car or a name to follow a driver, and switch cameras under the picture: on board, a battle between two cars, or one corner. Drag to move the map or look around.")
        else:
            st.info("Load a session to view animated replay.")
            
    with map_tab4:
        st.markdown("<h4 style='margin-top:0;'>Corner-by-Corner Performance Analysis</h4>", unsafe_allow_html=True)
        if lap is not None and session_obj is not None:
            try:
                circuit_info = session_obj.get_circuit_info()
            except Exception:
                st.warning("Circuit geometry info is not available for this track.")
                return

            if circuit_info is None or not hasattr(circuit_info, "corners") or circuit_info.corners is None or circuit_info.corners.empty:
                st.warning("Track layout or corner data is not available for this session.")
                return

            corners = circuit_info.corners
            corners_clean = corners.copy()
            corners_clean["Number"] = corners_clean["Number"].astype(str)
            corner_labels = [f"Turn {row['Number']}{row['Letter'] or ''}" for _, row in corners_clean.iterrows()]
            selected_corner_label = st.selectbox("Select Corner", corner_labels, key=f"corner_selector_{key_suffix}")
            
            idx = corner_labels.index(selected_corner_label)
            selected_corner = corners_clean.iloc[idx]
            apex_dist = selected_corner["Distance"]

            try:
                tel1_all = _get_telemetry_for_map(lap, driver, sess_k)
                tel2_all = _get_telemetry_for_map(other_lap, other_driver, sess_k) if compare else None
            except Exception:
                st.warning("Could not load telemetry for corner analysis.")
                return

            if tel1_all is None or tel1_all.empty:
                st.warning(f"No telemetry available for {driver}.")
                return

            win1 = tel1_all[(tel1_all["Distance"] >= apex_dist - 200) & (tel1_all["Distance"] <= apex_dist + 100)]
            win2 = tel2_all[(tel2_all["Distance"] >= apex_dist - 200) & (tel2_all["Distance"] <= apex_dist + 100)] if compare and tel2_all is not None and not tel2_all.empty else None

            fig_corner, stats1, stats2 = build_corner_fig(win1, win2, driver, other_driver, colour, other_colour, apex_dist, fmt_func)
            
            col_st1, col_st2 = st.columns(2)
            with col_st1:
                st.markdown(f"<div style='border-left: 4px solid {colour}; padding-left: 12px; margin-bottom: 16px;'><div style='font-size: 13px; opacity: 0.7;'>Driver 1</div><div style='font-size: 18px; font-weight: bold; color: {colour};'>{fmt_func(driver) if fmt_func else driver}</div></div>", unsafe_allow_html=True)
                if stats1:
                    st.write(f"Apex Speed: **{stats1['apex_speed']:.1f} km/h**")
                    st.write(f"Braking Distance to Apex: **{stats1['dist_to_apex']:.1f} m**" if stats1["braking_dist"] is not None else "Braking Distance to Apex: **—**")
                    if stats1.get("max_steering") is not None:
                        st.write(f"Max Steering Angle: **{stats1['max_steering']:.1f}°**")
                    st.write(f"DRS Activated: **{'Yes' if stats1.get('drs_active') else 'No'}**")
            with col_st2:
                if compare and stats2:
                    st.markdown(f"<div style='border-left: 4px solid {other_colour}; padding-left: 12px; margin-bottom: 16px;'><div style='font-size: 13px; opacity: 0.7;'>Driver 2</div><div style='font-size: 18px; font-weight: bold; color: {other_colour};'>{fmt_func(other_driver) if fmt_func else other_driver}</div></div>", unsafe_allow_html=True)
                    st.write(f"Apex Speed: **{stats2['apex_speed']:.1f} km/h**")
                    st.write(f"Braking Distance to Apex: **{stats2['dist_to_apex']:.1f} m**" if stats2["braking_dist"] is not None else "Braking Distance to Apex: **—**")
                    if stats2.get("max_steering") is not None:
                        st.write(f"Max Steering Angle: **{stats2['max_steering']:.1f}°**")
                    st.write(f"DRS Activated: **{'Yes' if stats2.get('drs_active') else 'No'}**")

            if fig_corner:
                # unique key (#208), same scheme as the other Track Map tabs
                st.plotly_chart(fig_corner, width="stretch", key=f"corner_chart_{sess_k}_{key_suffix}", config={"displayModeBar": False})
        else:
            st.info("Load a session to view corner analysis.")

    with map_tab5:
        st.markdown("<h4 style='margin-top:0;'>Corner Exit Traction & Throttle Pick-Up Analysis</h4>", unsafe_allow_html=True)
        if lap is not None and session_obj is not None:
            _render_traction_exit_section(
                sess_k, session_obj, lap, other_lap if compare else None,
                driver, other_driver if compare else None,
                colour, other_colour if compare else None,
                compare=compare, fmt_func1=fmt_func, fmt_func2=fmt_func,
                key_suffix=f"maptab_{key_suffix}"
            )
        else:
            st.info("Load a session to view corner exit traction analysis.")


def _render_grid_heatmap_section(sess, laps_df: pd.DataFrame, all_drivers: list[str], sess_key: str, fmt_func=None):
    """Render the Multi-Driver Grid Analysis & Heatmaps section in app.py."""
    if sess is None or laps_df is None or laps_df.empty or not all_drivers:
        st.info("ℹ️ Multi-driver grid analysis is unavailable for this session.")
        return

    col_ctrl1, col_ctrl2 = st.columns([2, 1])

    with col_ctrl1:
        default_drvs = all_drivers[:10] if len(all_drivers) >= 10 else all_drivers
        selected_drvs = st.multiselect(
            "Select Grid Drivers (3 to 20 drivers)",
            options=all_drivers,
            default=default_drvs,
            key="grid_heatmap_drivers_select",
            format_func=fmt_func if fmt_func is not None else str,
            help="Select drivers across the grid to compare split times, pace deltas, and top speeds.",
        )

    with col_ctrl2:
        mode_label = st.radio(
            "Analysis View",
            options=["Sector Split Deltas", "Lap-by-Lap Pace Heatmap", "Top Speed Matrix"],
            horizontal=False,
            key="grid_heatmap_mode_radio",
        )

    if not selected_drvs or len(selected_drvs) < 2:
        st.warning("⚠️ Please select at least 2 drivers to generate the grid analysis heatmap.")
        return

    mode_map = {
        "Sector Split Deltas": "Sectors",
        "Lap-by-Lap Pace Heatmap": "Laps",
        "Top Speed Matrix": "Speed",
    }

    mode = mode_map.get(mode_label, "Sectors")
    heatmap_data = _build_grid_heatmap_data(sess_key, laps_df, selected_drvs, mode=mode)

    if not heatmap_data:
        st.warning("⚠️ Unable to calculate grid heatmap data for the selected drivers and mode.")
        return

    fig = build_grid_heatmap_fig(heatmap_data, mode=mode)

    # Metric Cards Summary
    best_vals = heatmap_data.get("best_values", [])
    cols_list = heatmap_data.get("columns", [])

    if mode == "Sectors" and len(best_vals) >= 5:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Grid Best S1", f"{best_vals[0]:.3f}s")
        m2.metric("Grid Best S2", f"{best_vals[1]:.3f}s")
        m3.metric("Grid Best S3", f"{best_vals[2]:.3f}s")
        m4.metric("Grid Best Theoretical", f"{best_vals[3]:.3f}s")
    elif mode == "Speed" and len(best_vals) >= 1:
        m_cols = st.columns(min(len(best_vals), 4))
        for idx, (mc_obj, val) in enumerate(zip(m_cols, best_vals)):
            lbl = cols_list[idx] if idx < len(cols_list) else f"Speed {idx+1}"
            mc_obj.metric(f"Top {lbl}", f"{val:.0f} km/h" if pd.notna(val) else "—")

    if fig:
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": True})
    else:
        st.info("No heatmap figure generated.")


# ── Debrief Report Export ─────────────────────────────────────────────────────
def _build_pdf_report(session_name: str, driver1: str, driver2: str, figs: dict) -> bytearray:
    """Rasterise registered Plotly figures via Kaleido and assemble a multi-page FPDF debrief byte buffer."""
    from fpdf import FPDF
    import tempfile
    
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    
    # Title
    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(w=0, h=15, text=f"Post-Race Debrief: {session_name}", new_x="LMARGIN", new_y="NEXT", align="C")
    
    pdf.set_font("Helvetica", "", 12)
    driver_str = f"Drivers: {driver1}"
    if driver2:
        driver_str += f" vs {driver2}"
    pdf.cell(w=0, h=10, text=driver_str, new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.ln(5)
    
    # Render each figure to a high-DPI temporary PNG and embed it across PDF pages
    for title, fig in figs.items():
        if fig is None: continue
        
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(w=0, h=10, text=title, new_x="LMARGIN", new_y="NEXT")
        
        try:
            img_bytes = fig.to_image(format="png", width=1200, height=600, scale=2)
            with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmpfile:
                tmpfile.write(img_bytes)
                tmpfile_path = tmpfile.name
                
            pdf.image(tmpfile_path, w=190)
            pdf.ln(10)
        except Exception as e:
            pdf.set_font("Helvetica", "I", 10)
            pdf.cell(w=0, h=10, text=f"[Error rendering chart: {e}]", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(10)
            
    return pdf.output()

def render_export_section(session_name: str, driver1: str, driver2: str, figs: dict):
    """Render the sidebar Post-Race Debrief PDF generation button and file download trigger."""
    import streamlit as st
    st.markdown("---")
    st.subheader("📥 Export Post-Race Debrief")
    st.write("Generate a printable PDF report containing all the charts above.")
    
    if st.button("Generate PDF Report", use_container_width=True):
        with st.spinner("Generating PDF... This may take a minute."):
            try:
                pdf_bytes = _build_pdf_report(session_name, driver1, driver2, figs)
                st.download_button(
                    label="📄 Download PDF",
                    data=pdf_bytes,
                    file_name=f"Debrief_{session_name.replace(' ', '_')}.pdf",
                    mime="application/pdf",
                    use_container_width=True
                )
                st.success("PDF generated! Click above to download.")
            except Exception as e:
                st.error(f"Error generating PDF: {e}")


def render_telemetry_export_panel(
    driver1: str,
    tel1: pd.DataFrame | None,
    lap1: dict | pd.Series | None,
    driver2: str | None = None,
    tel2: pd.DataFrame | None = None,
    lap2: dict | pd.Series | None = None,
    compare: bool = False,
):
    """Render the Telemetry Export expander panel with CSV, Parquet, and JSON download formats."""
    with st.expander("⬇️  Export Telemetry Data", expanded=False):
        st.markdown(
            "<div style='font-size:12px; opacity:0.65; margin-bottom:12px;'>"
            "Export high-frequency telemetry channels (Distance, Speed, Throttle, Brake, RPM, Gear, DRS, coordinates) "
            "and lap metadata for the selected lap(s)."
            "</div>",
            unsafe_allow_html=True,
        )

        export_format = st.radio(
            "Select Export Format:",
            options=["CSV", "Parquet", "JSON"],
            index=0,
            horizontal=True,
            key="telemetry_export_format_radio",
        )

        fmt_meta = {
            "CSV": {
                "mime": "text/csv",
                "ext": "csv",
                "desc": "Universal table format compatible with Excel, Google Sheets, and data tools.",
            },
            "Parquet": {
                "mime": "application/octet-stream",
                "ext": "parquet",
                "desc": "High-performance columnar binary format with Snappy compression for Pandas, Polars, and PyArrow.",
            },
            "JSON": {
                "mime": "application/json",
                "ext": "json",
                "desc": "Structured records format ideal for web applications, APIs, and custom dashboards.",
            },
        }

        meta = fmt_meta.get(export_format, fmt_meta["CSV"])
        st.caption(f"ℹ️ **{export_format}**: {meta['desc']}")

        def _get_export_bytes(drv: str, tel: pd.DataFrame | None, lap: dict | pd.Series | None) -> bytes:
            if export_format == "Parquet":
                return _build_export_parquet(drv, tel, lap)
            elif export_format == "JSON":
                return _build_export_json(drv, tel, lap)
            else:
                return _build_export_csv(drv, tel, lap)

        exp_cols = [st.columns(2)[0]]
        if compare and driver2 and tel2 is not None:
            exp_cols = list(st.columns(2))

        # ── Driver 1 download
        with exp_cols[0]:
            data1 = _get_export_bytes(driver1, tel1, lap1)
            lap_num1 = int(lap1.get("LapNumber", 0)) if (lap1 is not None and hasattr(lap1, "get") and pd.notna(lap1.get("LapNumber", 0))) else "X"
            fname1 = f"pitwall_{driver1}_lap{lap_num1}.{meta['ext']}"
            st.download_button(
                label=f"📥  {driver1} — Download {export_format}",
                data=data1,
                file_name=fname1,
                mime=meta["mime"],
                disabled=(data1 == b"" or data1 is None),
                width="stretch",
                key=f"dl_btn_d1_{driver1}_{meta['ext']}",
            )

        # ── Driver 2 download (comparison mode only)
        if compare and driver2 and tel2 is not None and len(exp_cols) > 1:
            with exp_cols[1]:
                data2 = _get_export_bytes(driver2, tel2, lap2)
                lap_num2 = int(lap2.get("LapNumber", 0)) if (lap2 is not None and hasattr(lap2, "get") and pd.notna(lap2.get("LapNumber", 0))) else "X"
                fname2 = f"pitwall_{driver2}_lap{lap_num2}.{meta['ext']}"
                st.download_button(
                    label=f"📥  {driver2} — Download {export_format}",
                    data=data2,
                    file_name=fname2,
                    mime=meta["mime"],
                    disabled=(data2 == b"" or data2 is None),
                    width="stretch",
                    key=f"dl_btn_d2_{driver2}_{meta['ext']}",
                )


def _render_consistency_section(laps_df: pd.DataFrame, highlight_drivers: list, highlight_colours: list, fmt_func=None):
    """Render Consistency Score, Clean Air vs Traffic Deficit metric cards, and Violin plot."""
    if laps_df is None or laps_df.empty:
        st.info("ℹ️ Lap time data unavailable for consistency analysis.")
        return

    analysis_data = _build_consistency_analysis("", laps_df, highlight_drivers)
    if not analysis_data or "drivers" not in analysis_data or not analysis_data["drivers"]:
        st.info("ℹ️ Insufficient clean laps available to compute consistency metrics.")
        return

    drivers_data = analysis_data["drivers"]

    for drv, col in zip(highlight_drivers, highlight_colours):
        if drv not in drivers_data:
            continue
        d_info = drivers_data[drv]
        drv_label = fmt_func(drv) if fmt_func else drv

        st.markdown(
            f"<div style='border-left: 4px solid {col}; padding-left: 12px; margin-bottom: 12px; font-weight: bold; font-size: 16px; color: {col};'>"
            f"{drv_label} — Pace Consistency Summary"
            f"</div>",
            unsafe_allow_html=True
        )

        c1, c2, c3, c4 = st.columns(4)

        score_str = f"{d_info['overall_score']:.1f}%"
        std_str = f"±{d_info['overall_std']:.3f} s"
        clean_air_str = format_laptime(pd.to_timedelta(d_info["clean_air_pace"], unit="s"))
        deficit_val = d_info["traffic_deficit"]
        deficit_str = f"+{deficit_val:.3f} s / lap" if deficit_val > 0 else "0.000 s (Clean Air)"

        def _card(column, label, main_val, sub_val=""):
            sub_html = f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub_val}</div>" if sub_val else ""
            column.markdown(
                f"<div class='metric-card' style='--accent:{col}; margin-bottom: 14px;'>"
                f"<div class='metric-label'>{label}</div>"
                f"<div class='metric-value' style='font-size: clamp(16px, 2vw, 22px);'>{main_val}</div>"
                f"{sub_html}"
                f"</div>",
                unsafe_allow_html=True,
            )

        _card(c1, "Consistency Index", score_str, f"Std Dev: {std_str}")
        _card(c2, "Lap Time Std Dev", std_str, f"Over {d_info['clean_laps_count']} clean laps")
        _card(c3, "Clean Air Pace (Median)", clean_air_str, "Optimal clear track pace")
        _card(c4, "Traffic Deficit", deficit_str, "Pace lost following car ahead")

    fig = build_stint_consistency_fig(analysis_data, highlight_drivers, highlight_colours)
    if fig is not None:
        st.plotly_chart(fig, width="stretch")

    table_rows = []
    for drv, col in zip(highlight_drivers, highlight_colours):
        if drv not in drivers_data:
            continue
        d_info = drivers_data[drv]
        for s in d_info["stints"]:
            med_str = format_laptime(pd.to_timedelta(s["median"], unit="s"))
            table_rows.append({
                "Driver": fmt_func(drv) if fmt_func else drv,
                "Stint": s["stint"],
                "Compound": s["compound"],
                "Valid Laps": s["count"],
                "Median Pace": med_str,
                "Std Dev (s)": f"±{s['std']:.3f} s",
                "Consistency Score": f"{s['score']:.1f}%"
            })

    if table_rows:
        df_table = pd.DataFrame(table_rows)
        st.markdown("<div style='font-size:13px; font-weight:700; margin-top:8px; margin-bottom:6px; opacity:0.85;'>📊 Stint-by-Stint Consistency Breakdown</div>", unsafe_allow_html=True)
        st.dataframe(df_table, width="stretch", hide_index=True)


def _render_weather_correlation_section(
    sess_k: str,
    laps_df: pd.DataFrame,
    session_obj=None,
    highlight_drivers: list[str] = None,
    highlight_colours: list[str] = None,
    fmt_func=None
):
    """Render track temperature and weather correlation metrics and dual-axis chart."""
    if laps_df is None or laps_df.empty or not highlight_drivers:
        return

    weather_data = _build_weather_correlation_data(sess_k, laps_df, session_obj, highlight_drivers)
    if not weather_data or "stats" not in weather_data:
        return

    stats = weather_data["stats"]

    st.markdown("<div class='section-title'>🌡 Track Temperature & Weather Impact Correlation</div>", unsafe_allow_html=True)

    c1, c2, c3, c4 = st.columns(4)

    def _wcard(column, label, main_val, sub_val=""):
        sub_html = f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub_val}</div>" if sub_val else ""
        column.markdown(
            f"<div class='metric-card' style='--accent:#FF5722; margin-bottom: 14px;'>"
            f"<div class='metric-label'>{label}</div>"
            f"<div class='metric-value' style='font-size: clamp(16px, 2vw, 22px);'>{main_val}</div>"
            f"{sub_html}"
            f"</div>",
            unsafe_allow_html=True,
        )

    t_min = stats.get("track_temp_min")
    t_max = stats.get("track_temp_max")
    t_avg = stats.get("track_temp_avg")
    if t_min is not None and t_max is not None:
        range_str = f"{t_min:.1f}°C – {t_max:.1f}°C"
        sub_t = f"Avg {t_avg:.1f}°C track"
    else:
        range_str = "—"
        sub_t = "Track temp unavailable"
    _wcard(c1, "Track Temp Range", range_str, sub_t)

    corr = stats.get("temp_correlation")
    if corr is not None:
        corr_str = f"{corr:+.3f}"
        if corr > 0.3:
            sens_str = "High Heat Sensitivity"
        elif corr < -0.3:
            sens_str = "Pace Improves with Heat"
        else:
            sens_str = "Neutral Heat Impact"
    else:
        corr_str = "—"
        sens_str = "Insufficient clean laps"
    _wcard(c2, "Pace-Temp Correlation", corr_str, sens_str)

    rain_det = stats.get("rainfall_detected", False)
    wet_laps = stats.get("wet_laps_count", 0)
    if rain_det or wet_laps > 0:
        rain_str = f"☔ Wet ({wet_laps} Laps)"
        rain_sub = "Rainfall recorded during session"
    else:
        rain_str = "☀️ Dry Session"
        rain_sub = "Zero rainfall recorded"
    _wcard(c3, "Weather Condition", rain_str, rain_sub)

    crossover = stats.get("crossover_laps", [])
    if crossover:
        cross_str = f"Lap {crossover[0]}"
        cross_sub = f"{len(crossover)} crossover transitions"
    else:
        cross_str = "None"
        cross_sub = "No Slick/Wet crossover"
    _wcard(c4, "Rain Crossover", cross_str, cross_sub)

    colors_map = dict(zip(highlight_drivers, highlight_colours)) if highlight_colours else {}
    labels_map = {d: (fmt_func(d) if fmt_func else d) for d in highlight_drivers}

    fig = build_weather_correlation_fig(weather_data, colors_map, labels_map)
    if fig is not None:
        st.plotly_chart(fig, width="stretch", key=f"weather_corr_{sess_k}")
        # CHANGE (#210): no track temperature (t_min / t_max unset), e.g. 2018-2022
        # sessions from Jolpica-F1 which carry no weather data. The chart still
        # shows lap pace, so say why the temperature line is missing.
        if t_min is None or t_max is None:
            st.info("ℹ️ Track temperature telemetry is unavailable for this session (e.g. 2018–2022 Jolpica-F1 historical data); showing driver lap pace only.")
    else:
        # neither weather nor lap times: explain the gap instead of leaving it blank
        st.info("ℹ️ Weather and lap pace correlation data is not available for this session.")


# Review notes (#154), merged from the former code_review_issue_154.md:
#  - Session gating lives here: FP1-FP3, Q, SQ and SS (with raw-label fallbacks) render, Race
#    and Sprint do not. Driver identifiers go through fmt_func into labels_map; driver colours
#    come from the caller (nothing here colours by compound).
#  - The section caption explains the driver-fixed-effects adjustment behind the plotted pace.
def _render_track_evolution_section(
    sess_k: str,
    laps_df: pd.DataFrame,
    session_obj=None,
    session_type: str = "",
    highlight_drivers: list[str] = None,
    highlight_colours: list[str] = None,
    fmt_func=None
):
    """Render track evolution ramp metric cards, condition banner and grip trend chart."""
    if laps_df is None or laps_df.empty:
        return

    # Rubbering-in is only meaningful across Practice and Qualifying running.
    # Race and Sprint pace is dominated by fuel burn and tyre stint phases.
    # Codes come from app.py's _session_code_map, which falls back to the raw
    # label when a schedule names a session it does not map.
    st_code = str(session_type).upper()
    _is_practice_or_quali = (
        st_code.startswith("FP")
        or st_code in {"Q", "SQ", "SS"}
        or "PRACTICE" in st_code
        or "QUALIFYING" in st_code
        or "SHOOTOUT" in st_code
    )
    if not _is_practice_or_quali:
        return

    st.markdown("<div class='section-title'>🛞 Track Evolution & Grip Improvement Ramp</div>", unsafe_allow_html=True)

    evo_data = _build_track_evolution_data(sess_k, laps_df, session_obj)
    if not evo_data or "stats" not in evo_data:
        st.info(
            "ℹ️ Insufficient green-flag flyer laps (minimum 10 within 107% of the "
            "session best, from drivers with 2+ flyers) to model track evolution for this session."
        )
        return

    stats = evo_data["stats"]

    c1, c2, c3 = st.columns(3)

    def _tcard(column, label, main_val, sub_val="", accent="#00E676"):
        sub_html = f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub_val}</div>" if sub_val else ""
        column.markdown(
            f"<div class='metric-card' style='--accent:{accent}; margin-bottom: 14px;'>"
            f"<div class='metric-label'>{label}</div>"
            f"<div class='metric-value' style='font-size: clamp(16px, 2vw, 22px);'>{main_val}</div>"
            f"{sub_html}"
            f"</div>",
            unsafe_allow_html=True,
        )

    ramp = stats.get("ramp_rate_ms_per_min")
    r_sq = stats.get("r_squared")
    ramp_str = f"{ramp:+.0f} ms/min" if ramp is not None else "—"
    ramp_sub = f"R² {r_sq:.3f} across {stats.get('driver_count', 0)} cars" if r_sq is not None else "Robust multi-car fit"
    _tcard(c1, "Track Ramp Rate", ramp_str, ramp_sub)

    gain = stats.get("total_grip_gain_s")
    span = stats.get("session_span_min")
    gain_str = f"{gain:+.2f}s" if gain is not None else "—"
    gain_sub = f"Over {span:.0f} min of running" if span is not None else ""
    _tcard(c2, "Total Track Grip Gain", gain_str, gain_sub, accent="#00E5FF")

    t_start = stats.get("track_temp_start")
    t_end = stats.get("track_temp_end")
    if t_start is not None and t_end is not None:
        temp_str = f"{t_start:.1f}°C → {t_end:.1f}°C"
        temp_sub = f"{t_end - t_start:+.1f}°C surface change"
    else:
        temp_str = "—"
        temp_sub = "Track temp unavailable"
    _tcard(c3, "Track Temperature", temp_str, temp_sub, accent="#FF5722")

    # ── Track condition status banner ───────────────────────────────────────
    condition = stats.get("condition", "Stable Track")
    _banner_styles = {
        "Rapidly Rubbering In": ("#00E676", "🟢", "Large lap time gains are coming from the circuit, not the cars — expect late-session improvement."),
        "Gripping Up":          ("#8BC34A", "🟢", "The circuit is steadily gaining grip as rubber is laid into the racing line."),
        "Stable Track":         ("#00E5FF", "🔵", "Track conditions are steady — lap time gains reflect genuine driver and setup performance."),
        "Track Degrading":      ("#FF9800", "🟠", "Lap times are trending slower — rising surface temperature, wind or moisture is costing grip."),
    }
    accent, icon, blurb = _banner_styles.get(condition, _banner_styles["Stable Track"])
    st.markdown(
        f"<div style='border-left:4px solid {accent}; background:rgba(255,255,255,0.04); "
        f"padding:10px 14px; border-radius:6px; margin:4px 0 14px 0;'>"
        f"<span style='color:{accent}; font-weight:700;'>{icon} {condition}</span>"
        f"<span style='opacity:0.8;'> — {blurb}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    hl = highlight_drivers or []
    colors_map = dict(zip(hl, highlight_colours)) if highlight_colours else {}
    labels_map = {d: (fmt_func(d) if fmt_func else d) for d in hl}

    fig = build_track_evolution_fig(evo_data, colors_map, labels_map)
    if fig is not None:
        st.plotly_chart(fig, width="stretch")

    st.caption(
        f"Fitted on {stats.get('inlier_count', 0)} of {stats.get('flyer_lap_count', 0)} valid flyer laps "
        f"(session best {stats.get('session_best_s', 0):.3f}s). Lap times are pace-adjusted: each driver's "
        f"median flyer is removed so the trend reflects the track, not which cars were still running late "
        f"in the session. Negative ramp rate means the circuit is gaining grip."
    )

def _render_multi_year_comparison_section(
    tel1: pd.DataFrame,
    tel2: pd.DataFrame,
    label1: str = "Era 1",
    label2: str = "Era 2",
    lap1_sec: float = None,
    lap2_sec: float = None,
    color1: str = "#FF8700",
    color2: str = "#00E5FF"
):
    """Render multi-year historical lap telemetry comparison and metric cards."""
    if tel1 is None or tel2 is None or tel1.empty or tel2.empty:
        return

    data = _build_multi_year_comparison(tel1, tel2, label1, label2, lap1_sec, lap2_sec)
    if not data or "stats" not in data:
        return

    stats = data["stats"]

    st.markdown("<div class='section-title'>🏛 Multi-Year Historical Lap Comparison</div>", unsafe_allow_html=True)

    c1, c2, c3, c4 = st.columns(4)

    def _mcard(column, label, main_val, sub_val="", accent_col="#FF8700"):
        sub_html = f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub_val}</div>" if sub_val else ""
        column.markdown(
            f"<div class='metric-card' style='--accent:{accent_col}; margin-bottom: 14px;'>"
            f"<div class='metric-label'>{label}</div>"
            f"<div class='metric-value' style='font-size: clamp(16px, 2vw, 22px);'>{main_val}</div>"
            f"{sub_html}"
            f"</div>",
            unsafe_allow_html=True,
        )

    delta_s = stats.get("lap_delta_s")
    if delta_s is not None:
        delta_str = f"{delta_s:+.3f} s"
        faster_era = label1 if delta_s < 0 else label2
        delta_sub = f"{faster_era} faster"
    else:
        delta_str = "—"
        delta_sub = "Lap time delta unavailable"
    _mcard(c1, "Era Lap Time Delta", delta_str, delta_sub, color1)

    ts1 = stats.get("top_speed1", 0)
    ts2 = stats.get("top_speed2", 0)
    _mcard(c2, "Top Speed (ST)", f"{ts1} / {ts2} km/h", f"{label1} vs {label2}", color2)

    ap1 = stats.get("apex_speed1", 0)
    ap2 = stats.get("apex_speed2", 0)
    _mcard(c3, "Min Apex Speed", f"{ap1} / {ap2} km/h", f"{label1} vs {label2}", color1)

    th1 = stats.get("throttle_pct1")
    th2 = stats.get("throttle_pct2")
    if th1 is not None and th2 is not None:
        th_str = f"{th1:.1f}% / {th2:.1f}%"
        th_sub = "Full throttle lap ratio"
    else:
        th_str = "—"
        th_sub = "Throttle telemetry unavailable"
    _mcard(c4, "Full Throttle %", th_str, th_sub, color2)

    fig = build_multi_year_comparison_fig(data, color1, color2)
    if fig is not None:
        st.plotly_chart(fig, width="stretch")


def render_fuel_decoupled_deg_metrics(
    table_rows: list[dict],
    fuel_effect: float = 0.035,
    driver1: str = "",
    driver2: str | None = None,
    fmt_driver1=None,
    fmt_driver2=None,
    colour1: str = "#FF8700",
    colour2: str = "#00D2BE",
) -> None:
    """Render high-level metric cards for fuel-decoupled tyre degradation."""
    if not table_rows:
        return

    rows_d1 = [r for r in table_rows if r.get("driver") == driver1]
    rows_d2 = [r for r in table_rows if r.get("driver") == driver2] if driver2 else []

    def _calc_driver_summary(rows):
        """Average true (fuel-corrected) and raw deg rates over a driver's stints, and how much fuel burn masks (true - raw)."""
        if not rows:
            return None
        true_degs = [r.get("true_deg_rate", r.get("deg_rate", 0.0)) for r in rows]
        raw_degs = [r.get("raw_deg_rate", r.get("deg_rate", 0.0)) for r in rows]
        mean_true = float(np.mean(true_degs)) if true_degs else 0.0
        mean_raw = float(np.mean(raw_degs)) if raw_degs else 0.0
        masking_offset = mean_true - mean_raw
        return {
            "mean_true": mean_true,
            "mean_raw": mean_raw,
            "masking_offset": masking_offset,
            "stints_count": len(rows),
        }

    sum1 = _calc_driver_summary(rows_d1)
    sum2 = _calc_driver_summary(rows_d2)

    st.markdown("<div style='margin-top: 14px; margin-bottom: 8px;'>", unsafe_allow_html=True)
    if driver2 and sum2:
        col1, col2, col3, col4 = st.columns(4)
        name1 = fmt_driver1(driver1) if fmt_driver1 else driver1
        name2 = fmt_driver2(driver2) if fmt_driver2 else driver2

        with col1:
            st.metric(
                label=f"🏎️ True Deg ({name1})",
                value=f"{sum1['mean_true']:+.3f} s/lap" if sum1 else "N/A",
                delta=f"Raw: {sum1['mean_raw']:+.3f} s/lap" if sum1 else None,
                delta_color="inverse"
            )
        with col2:
            st.metric(
                label=f"🏎️ True Deg ({name2})",
                value=f"{sum2['mean_true']:+.3f} s/lap" if sum2 else "N/A",
                delta=f"Raw: {sum2['mean_raw']:+.3f} s/lap" if sum2 else None,
                delta_color="inverse"
            )
        with col3:
            st.metric(
                label="⛽ Fuel Burn Effect",
                value=f"-{fuel_effect:.3f} s/lap",
                help="Lap time gained per lap due to fuel mass reduction"
            )
        with col4:
            if sum1 and sum2:
                delta_true = sum1["mean_true"] - sum2["mean_true"]
                advantage_drv = name2 if delta_true > 0 else name1
                st.metric(
                    label="🏆 Tyre Wear Advantage",
                    value=advantage_drv,
                    delta=f"{abs(delta_true):.3f} s/lap lower wear",
                    delta_color="normal"
                )
            else:
                st.metric(label="🏆 Tyre Wear Advantage", value="N/A")
    elif sum1:
        col1, col2, col3, col4 = st.columns(4)
        name1 = fmt_driver1(driver1) if fmt_driver1 else driver1
        with col1:
            st.metric(
                label="🏎️ True Tyre Deg Rate",
                value=f"{sum1['mean_true']:+.3f} s/lap",
                help="Pace lost per lap purely to tyre degradation (fuel burn decoupled)"
            )
        with col2:
            st.metric(
                label="⏱️ Timing Screen (Raw) Deg",
                value=f"{sum1['mean_raw']:+.3f} s/lap",
                help="Apparent degradation slope including fuel burn-off gains"
            )
        with col3:
            st.metric(
                label="⛽ Fuel Burn Effect",
                value=f"-{fuel_effect:.3f} s/lap",
                help="Pace gained per lap from burning ~0.3 kg fuel"
            )
        with col4:
            st.metric(
                label="🎭 Fuel Masking Offset",
                value=f"+{sum1['masking_offset']:+.3f} s/lap",
                help="Amount of tyre degradation hidden by fuel mass loss"
            )
    st.markdown("</div>", unsafe_allow_html=True)


def render_tyre_crossover_matrix(
    table_rows: list[dict],
    fmt_driver1,
    fmt_driver2,
    driver1: str,
    driver2: str | None = None,
    colour1: str = "#FF8700",
    colour2: str = "#00D2BE",
) -> None:
    """Render the Tyre Life & Predictive Crossover Matrix table.

    Displays a full-field breakdown per driver and per stint with:
    - Compound (with coloured dot)
    - Degradation Rate (s/lap, with True / Raw distinction if fuel decoupled)
    - Model type used (Quadratic / Linear)
    - Predicted Cliff Lap (TyreLife at +1.5 s pace drop)
    - Remaining Laps to cliff
    - Pit Window recommendation (cliff ± 3 laps)
    - Urgency badge (🟢 Safe / 🟡 Soon / 🔴 Critical / ✅ Past Cliff)
    """
    if not table_rows:
        return

    rows_with_cliff = [r for r in table_rows if r.get("cliff_lap") is not None]
    if not rows_with_cliff:
        st.info(
            "ℹ️ Insufficient stint length or tyre degradation slope to generate "
            "predictive cliff estimates (minimum 5 laps required for quadratic model, "
            "or positive degradation slope for linear fallback)."
        )
        return

    is_decoupled = any(r.get("is_fuel_decoupled") for r in table_rows)
    deg_col_title = "True Deg Rate (Raw)" if is_decoupled else "Deg Rate"

    st.markdown(
        "<div class='section-title'>🔮 Tyre Life & Crossover Prediction Matrix</div>",
        unsafe_allow_html=True,
    )
    subtitle_fuel = (
        "with fuel burn decoupled (True Mechanical Tyre Wear). "
        if is_decoupled else ""
    )
    st.markdown(
        f"<div style='font-size:13px; opacity:0.65; margin-bottom:14px;'>"
        f"Predicted lap at which tyre pace degrades by ≥ 1.5 s above stint base pace {subtitle_fuel}"
        f"using quadratic thermal modelling (with linear fallback). "
        f"Remaining laps are calculated from last observed tyre age in the stint. "
        f"Pit window = cliff lap ± 3 laps."
        f"</div>",
        unsafe_allow_html=True,
    )

    def _urgency(remaining: int | None) -> tuple[str, str]:
        """Return (badge_text, row_tint) based on remaining laps to cliff."""
        if remaining is None:
            return "—", "transparent"
        if remaining <= 0:
            return "✅ Past Cliff", "rgba(255,255,255,0.04)"
        if remaining <= 3:
            return "🔴 Critical", "rgba(255,50,50,0.07)"
        if remaining <= 8:
            return "🟡 Soon", "rgba(255,200,50,0.07)"
        return "🟢 Safe", "rgba(80,200,80,0.05)"

    header_html = (
        f"<div style='background:var(--secondary-background-color); "
        f"border:1px solid rgba(128,128,128,0.15); border-radius:12px; "
        f"padding:16px 20px; margin-top:16px;'>"
        f"<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        f"<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); "
        f"font-size:11px; opacity:0.55; text-transform:uppercase; letter-spacing:0.5px;'>"
        f"<th style='padding:5px 10px; text-align:left;'>Driver</th>"
        f"<th style='padding:5px 10px; text-align:left;'>Stint</th>"
        f"<th style='padding:5px 10px; text-align:left;'>Compound</th>"
        f"<th style='padding:5px 10px; text-align:left;'>{deg_col_title}</th>"
        f"<th style='padding:5px 10px; text-align:left;'>Model</th>"
        f"<th style='padding:5px 10px; text-align:left;'>Cliff Lap (TyreLife)</th>"
        f"<th style='padding:5px 10px; text-align:left;'>Remaining</th>"
        f"<th style='padding:5px 10px; text-align:left;'>Pit Window</th>"
        f"<th style='padding:5px 10px; text-align:left;'>Status</th>"
        f"</tr></thead><tbody>"
    )

    body_html = ""
    for idx, row in enumerate(table_rows):
        cliff_lap = row.get("cliff_lap")
        if cliff_lap is None:
            continue

        drv_name = row["driver"]
        drv_colour = row.get("colour", "#888888")
        fmt_name = fmt_driver1(drv_name) if drv_name == driver1 else (
            fmt_driver2(drv_name) if fmt_driver2 else drv_name
        )

        comp = str(row.get("compound", "")).upper()
        comp_pal = COMPOUND_COLOURS.get(comp, COMPOUND_COLOURS["UNKNOWN"])
        comp_dot = (
            f"<span style='display:inline-block; width:8px; height:8px; border-radius:50%; "
            f"background:{comp_pal['fill']}; margin-right:5px; vertical-align:middle;'></span>"
        )

        remaining = row.get("remaining_laps")
        pit_low = row.get("pit_window_low")
        pit_high = row.get("pit_window_high")
        pit_str = f"Lap {pit_low}–{pit_high}" if (pit_low is not None and pit_high is not None) else "—"
        rem_str = f"{remaining} laps" if remaining is not None else "—"

        model_badge = "Quadratic" if (remaining is not None and remaining >= 0) else "Linear"

        deg_rate = row.get("deg_rate", 0.0)
        raw_deg = row.get("raw_deg_rate", deg_rate)
        deg_color = "#00e400" if deg_rate <= 0 else "#ff2200"

        if is_decoupled and row.get("is_fuel_decoupled"):
            deg_str = (
                f"<span style='font-weight:600; color:{deg_color};'>{deg_rate:+.3f}</span> "
                f"<span style='font-size:11px; opacity:0.6;'>({raw_deg:+.3f})</span> s/lap"
            )
        else:
            deg_str = f"<span style='font-weight:600; color:{deg_color};'>{deg_rate:+.3f} s/lap</span>"

        urgency_text, row_tint = _urgency(remaining)
        row_bg = row_tint if row_tint != "transparent" else (
            "rgba(255,255,255,0.03)" if idx % 2 == 0 else "transparent"
        )

        body_html += (
            f"<tr style='background:{row_bg};'>"
            f"<td style='padding:7px 10px; font-weight:600; color:{drv_colour};'>{fmt_name}</td>"
            f"<td style='padding:7px 10px;'>Stint {row.get('stint', '—')}</td>"
            f"<td style='padding:7px 10px;'>{comp_dot}{comp.title()}</td>"
            f"<td style='padding:7px 10px;'>{deg_str}</td>"
            f"<td style='padding:7px 10px; font-size:11px; opacity:0.7;'>{model_badge}</td>"
            f"<td style='padding:7px 10px; font-weight:700;'>~{cliff_lap}</td>"
            f"<td style='padding:7px 10px;'>{rem_str}</td>"
            f"<td style='padding:7px 10px; font-size:12px;'>{pit_str}</td>"
            f"<td style='padding:7px 10px; font-weight:600;'>{urgency_text}</td>"
            f"</tr>"
        )

    st.markdown(
        header_html + body_html + "</tbody></table></div>",
        unsafe_allow_html=True,
    )

def _render_braking_analysis_section(
    sess_k: str, session_obj, l1, l2, driver1: str, driver2: str | None,
    colour1: str, colour2: str | None, compare: bool,
    fmt_func1=None, fmt_func2=None
):
    """Render the Braking Efficiency & Trail-Braking Zone Analysis section."""
    if session_obj is None:
        st.warning("Session object not available. Cannot load circuit geometry.")
        return

    try:
        circuit_info = session_obj.get_circuit_info()
    except Exception:
        st.warning("Circuit geometry info is not available for this track.")
        return

    corners = circuit_info.corners
    if corners.empty:
        st.warning("No corner data available in circuit info.")
        return

    # Corner selectbox
    corners_clean = corners.copy()
    corners_clean["Number"] = corners_clean["Number"].astype(str)
    corner_labels = [f"Turn {row['Number']}{row['Letter'] or ''}" for _, row in corners_clean.iterrows()]
    
    col1, col2 = st.columns([1, 2])
    with col1:
        selected_corner_label = st.selectbox("Select Corner for Braking Analysis", corner_labels, key="braking_corner_selector")
    
    idx = corner_labels.index(selected_corner_label)
    selected_corner = corners_clean.iloc[idx]
    apex_dist = selected_corner["Distance"]

    try:
        tel1_all = _get_telemetry_for_map(l1, driver1, sess_k)
        tel2_all = _get_telemetry_for_map(l2, driver2, sess_k) if (compare and driver2) else None
    except Exception:
        st.warning("Could not load telemetry for braking analysis.")
        return

    if tel1_all is None or tel1_all.empty:
        st.warning(f"No telemetry available for {fmt_func1(driver1) if fmt_func1 else driver1}.")
        return

    # Wider window for braking (up to 350m before apex, 100m after)
    win1 = tel1_all[(tel1_all["Distance"] >= apex_dist - 350) & (tel1_all["Distance"] <= apex_dist + 100)].copy()
    win2 = tel2_all[(tel2_all["Distance"] >= apex_dist - 350) & (tel2_all["Distance"] <= apex_dist + 100)].copy() if (compare and tel2_all is not None and not tel2_all.empty) else None

    if win1.empty:
        st.warning("Insufficient telemetry around this corner.")
        return

    m1 = _calculate_braking_metrics(win1, apex_dist)
    m2 = _calculate_braking_metrics(win2, apex_dist) if win2 is not None else None

    drv1_name = fmt_func1(driver1) if fmt_func1 else driver1
    drv2_name = fmt_func2(driver2) if (fmt_func2 and driver2) else driver2

    # Render Metrics
    st.markdown("##### Braking Metrics")
    c1, c2, c3, c4 = st.columns(4)
    
    def render_metric(col, title, val1, val2, unit=""):
        """Braking metric card: Driver 1's value, plus Driver 2's below it in compare mode."""
        v1_str = f"{val1:.1f}{unit}" if val1 is not None else "—"
        v2_str = f"{val2:.1f}{unit}" if val2 is not None else "—"
        
        html = f"<div style='font-size:13px; color:#aaa; margin-bottom:4px;'>{title}</div>"
        html += f"<div style='font-size:16px; font-weight:bold; color:{colour1};'>{v1_str} <span style='font-size:12px; font-weight:normal; color:#888;'>({drv1_name})</span></div>"
        if compare and driver2:
            html += f"<div style='font-size:16px; font-weight:bold; color:{colour2}; margin-top:2px;'>{v2_str} <span style='font-size:12px; font-weight:normal; color:#888;'>({drv2_name})</span></div>"
        
        col.markdown(html, unsafe_allow_html=True)

    render_metric(c1, "Initial Braking (m before apex)", m1["initial_brake_dist"], m2["initial_brake_dist"] if m2 else None, "m")
    render_metric(c2, "Peak Deceleration", abs(m1["peak_decel"]) if m1["peak_decel"] else None, abs(m2["peak_decel"]) if (m2 and m2["peak_decel"]) else None, "G")
    render_metric(c3, "Trail-Brake Release (m to apex)", m1["trail_brake_release"], m2["trail_brake_release"] if m2 else None, "m")
    render_metric(c4, "Brake ➔ Throttle Transition", m1["brake_to_throttle_ms"], m2["brake_to_throttle_ms"] if m2 else None, "ms")

    if compare and m1 and m2 and m1["initial_brake_dist"] is not None and m2["initial_brake_dist"] is not None:
        delta_m = m1["initial_brake_dist"] - m2["initial_brake_dist"]
        # If delta_m < 0, driver1 braked closer to the apex (braked later)
        if delta_m < -1.0:
            later_drv = drv1_name
            later_col = colour1
            adv_m = abs(delta_m)
            summary_txt = f"<b>{later_drv}</b> initiated braking <b>{adv_m:.1f} m later</b> into {selected_corner_label} than {drv2_name}."
        elif delta_m > 1.0:
            later_drv = drv2_name
            later_col = colour2
            adv_m = abs(delta_m)
            summary_txt = f"<b>{later_drv}</b> initiated braking <b>{adv_m:.1f} m later</b> into {selected_corner_label} than {drv1_name}."
        else:
            later_col = "rgba(255,255,255,0.2)"
            summary_txt = f"Both drivers initiated braking within <b>1.0 m</b> of each other into {selected_corner_label}."

        st.markdown(
            f"<div style='background:rgba(255,255,255,0.03); border-left:4px solid {later_col}; "
            f"padding:10px 14px; border-radius:6px; margin:12px 0 16px 0; font-size:13px;'>"
            f"{summary_txt}</div>",
            unsafe_allow_html=True
        )
    else:
        st.markdown("<br>", unsafe_allow_html=True)
    
    fig = build_braking_efficiency_fig(
        win1, win2, driver1, driver2, colour1, colour2, apex_dist,
        fmt_func1=fmt_func1, fmt_func2=fmt_func2
    )
    if fig:
        # unique key (#208): stops this chart clashing with another plotly_chart of the same shape
        st.plotly_chart(fig, width="stretch", key=f"braking_efficiency_chart_{sess_k}", config={"displayModeBar": False})


# Review notes (#155), merged from the former code_review_issue_155.md:
#  - This section renders twice (page section "main" and the map tab "maptab_<suffix>"), so
#    widget keys must stay suffix-specific or Streamlit raises duplicate-key errors.
#  - The original full-throttle comparison only runs when BOTH drivers have a pick-up; flat-out
#    corners get their own "Flat out" cards, comparison summary and single-driver note.
#  - Verified with AppTest on real 2024 Bahrain data (compare and single mode, flat corners
#    T3/T5/T15 and normal T4): no exceptions, "Flat out" shown only for flat corners.
def _render_traction_exit_section(
    sess_k: str, session_obj, l1, l2, driver1: str, driver2: str | None,
    colour1: str, colour2: str | None, compare: bool,
    fmt_func1=None, fmt_func2=None, key_suffix: str = "main"
):
    """Render the Corner Exit Traction & Throttle Pick-Up Aggression Analysis section."""
    if session_obj is None:
        st.warning("Session object not available. Cannot load circuit geometry.")
        return

    try:
        circuit_info = session_obj.get_circuit_info()
    except Exception:
        st.warning("Circuit geometry info is not available for this track.")
        return

    if circuit_info is None or not hasattr(circuit_info, "corners") or circuit_info.corners is None or circuit_info.corners.empty:
        st.warning("No corner data available in circuit info.")
        return

    corners = circuit_info.corners
    corners_clean = corners.copy()
    corners_clean["Number"] = corners_clean["Number"].astype(str)
    corner_labels = [f"Turn {row['Number']}{row['Letter'] or ''}" for _, row in corners_clean.iterrows()]

    col1, col2 = st.columns([1, 2])
    with col1:
        selected_corner_label = st.selectbox("Select Corner for Traction Analysis", corner_labels, key=f"traction_corner_selector_{key_suffix}")

    idx = corner_labels.index(selected_corner_label)
    selected_corner = corners_clean.iloc[idx]
    apex_dist = selected_corner["Distance"]

    try:
        tel1_all = _get_telemetry_for_map(l1, driver1, sess_k)
        tel2_all = _get_telemetry_for_map(l2, driver2, sess_k) if (compare and driver2) else None
    except Exception:
        st.warning("Could not load telemetry for traction analysis.")
        return

    if tel1_all is None or tel1_all.empty:
        st.warning(f"No telemetry available for {fmt_func1(driver1) if fmt_func1 else driver1}.")
        return

    # Window for corner exit (from 60m before apex to 260m after apex)
    win1 = tel1_all[(tel1_all["Distance"] >= apex_dist - 60) & (tel1_all["Distance"] <= apex_dist + 260)].copy()
    win2 = tel2_all[(tel2_all["Distance"] >= apex_dist - 60) & (tel2_all["Distance"] <= apex_dist + 260)].copy() if (compare and tel2_all is not None and not tel2_all.empty) else None

    if win1.empty:
        st.warning("Insufficient telemetry around this corner exit.")
        return

    m1 = _calculate_traction_metrics(win1, apex_dist)
    m2 = _calculate_traction_metrics(win2, apex_dist) if win2 is not None else None

    drv1_name = fmt_func1(driver1) if fmt_func1 else driver1
    drv2_name = fmt_func2(driver2) if (fmt_func2 and driver2) else driver2

    # Render Metrics
    st.markdown("##### Corner Exit Traction & Throttle Metrics")
    c1, c2, c3, c4 = st.columns(4)

    def _fmt_val(m, key, unit, fmt_str):
        # Flat-out corners have no pick-up phase, so say so rather than showing "—"
        if m is None:
            return "—"
        if m.get("flat_out"):
            return "Flat out"
        val = m[key]
        return f"{fmt_str.format(val)}{unit}" if val is not None else "—"

    def render_metric(col, title, key, unit="", fmt_str="{:.1f}"):
        """Traction metric card for ``key`` from both drivers' metrics ("Flat out" when the corner has no pick-up phase)."""
        v1_str = _fmt_val(m1, key, unit, fmt_str)
        v2_str = _fmt_val(m2, key, unit, fmt_str)

        html = f"<div style='font-size:13px; color:#aaa; margin-bottom:4px;'>{title}</div>"
        html += f"<div style='font-size:16px; font-weight:bold; color:{colour1};'>{v1_str} <span style='font-size:12px; font-weight:normal; color:#888;'>({drv1_name})</span></div>"
        if compare and driver2:
            html += f"<div style='font-size:16px; font-weight:bold; color:{colour2}; margin-top:2px;'>{v2_str} <span style='font-size:12px; font-weight:normal; color:#888;'>({drv2_name})</span></div>"

        col.markdown(html, unsafe_allow_html=True)

    render_metric(c1, "Distance to 100% Throttle", "dist_to_full_throttle", " m")
    render_metric(c2, "Throttle Ramp Rate", "throttle_ramp_rate", " %/m", fmt_str="{:.2f}")
    render_metric(c3, "Throttle Hesitations / Lifts", "hesitation_count", "", fmt_str="{:d}")
    render_metric(c4, "Traction Aggression Score", "traction_aggression_score", " / 100", fmt_str="{:.0f}")

    flat1 = bool(m1.get("flat_out"))
    flat2 = bool(m2.get("flat_out")) if m2 else False
    if compare and m2 and (flat1 or flat2):
        if flat1 and flat2:
            summary_txt = f"Both drivers took {selected_corner_label} <b>flat out</b>, so there is no throttle pick-up to compare."
            border_col = "rgba(255,255,255,0.2)"
        else:
            flat_drv, lift_drv = (drv1_name, drv2_name) if flat1 else (drv2_name, drv1_name)
            border_col = colour1 if flat1 else colour2
            summary_txt = f"<b>{flat_drv}</b> took {selected_corner_label} <b>flat out</b>, while {lift_drv} lifted and picked the throttle back up."
        st.markdown(
            f"<div style='background:rgba(255,255,255,0.03); border-left:4px solid {border_col}; "
            f"padding:10px 14px; border-radius:6px; margin:12px 0 16px 0; font-size:13px;'>"
            f"{summary_txt}</div>",
            unsafe_allow_html=True
        )
    elif not compare and flat1:
        st.info(f"{drv1_name} took {selected_corner_label} flat out, so there is no throttle pick-up phase to measure.")
    elif compare and m1 and m2 and m1["dist_to_full_throttle"] is not None and m2["dist_to_full_throttle"] is not None:
        delta_m = m1["dist_to_full_throttle"] - m2["dist_to_full_throttle"]
        # If delta_m < 0, driver1 reached full throttle closer to the apex (earlier full throttle)
        if delta_m < -1.0:
            earlier_drv = drv1_name
            earlier_col = colour1
            adv_m = abs(delta_m)
            summary_txt = (
                f"<b>{earlier_drv}</b> reached 100% full throttle <b>{adv_m:.1f} m earlier</b> out of {selected_corner_label} than {drv2_name}, "
                f"applying power at <b>{m1['throttle_ramp_rate']:.2f} %/m</b> with {m1['hesitation_count']} hesitation lift(s) "
                f"(Traction Score: <b>{m1['traction_aggression_score']:.0f}</b> vs <b>{m2['traction_aggression_score']:.0f}</b>)."
            )
        elif delta_m > 1.0:
            earlier_drv = drv2_name
            earlier_col = colour2
            adv_m = abs(delta_m)
            summary_txt = (
                f"<b>{earlier_drv}</b> reached 100% full throttle <b>{adv_m:.1f} m earlier</b> out of {selected_corner_label} than {drv1_name}, "
                f"applying power at <b>{m2['throttle_ramp_rate']:.2f} %/m</b> with {m2['hesitation_count']} hesitation lift(s) "
                f"(Traction Score: <b>{m2['traction_aggression_score']:.0f}</b> vs <b>{m1['traction_aggression_score']:.0f}</b>)."
            )
        else:
            earlier_col = "rgba(255,255,255,0.2)"
            summary_txt = f"Both drivers reached full throttle within <b>1.0 m</b> of each other out of {selected_corner_label}."

        st.markdown(
            f"<div style='background:rgba(255,255,255,0.03); border-left:4px solid {earlier_col}; "
            f"padding:10px 14px; border-radius:6px; margin:12px 0 16px 0; font-size:13px;'>"
            f"{summary_txt}</div>",
            unsafe_allow_html=True
        )
    else:
        st.markdown("<br>", unsafe_allow_html=True)

    fig = build_traction_exit_fig(
        win1, win2, driver1, driver2, colour1, colour2, apex_dist,
        fmt_func1=fmt_func1, fmt_func2=fmt_func2
    )
    if fig:
        # CHANGE (#208): key_suffix scopes the standalone section vs Track Map Tab 5 chart IDs
        st.plotly_chart(fig, width="stretch", key=f"traction_exit_chart_{sess_k}_{key_suffix}", config={"displayModeBar": False})


def _render_gear_analysis_section(
    sess_k: str, tel1: pd.DataFrame | None, tel2: pd.DataFrame | None,
    driver1: str, driver2: str | None,
    colour1: str, colour2: str | None, compare: bool,
    fmt_func1=None, fmt_func2=None
):
    """Render the Gear Shift Strategy & RPM Power Band Optimization section."""
    if tel1 is None or tel1.empty:
        st.warning(f"No telemetry available for {fmt_func1(driver1) if fmt_func1 else driver1}.")
        return

    gear_data1 = _calculate_gear_shift_metrics(tel1)
    gear_data2 = _calculate_gear_shift_metrics(tel2) if (compare and driver2 and tel2 is not None and not tel2.empty) else None

    if gear_data1["df_processed"] is None or gear_data1["df_processed"].empty:
        st.warning("Insufficient telemetry (RPM / Gear / Distance) for gear shift strategy analysis.")
        return

    drv1_name = fmt_func1(driver1) if fmt_func1 else driver1
    drv2_name = fmt_func2(driver2) if (fmt_func2 and driver2) else driver2

    # Render 4 Metric Cards
    st.markdown("##### Powertrain & Gear Strategy Metrics")
    c1, c2, c3, c4 = st.columns(4)

    def render_metric(col, title, val1_str, val2_str=None):
        """Gear-shift metric card from pre-formatted values (Driver 2's line only in compare mode)."""
        html = f"<div style='font-size:13px; color:#aaa; margin-bottom:4px;'>{title}</div>"
        html += f"<div style='font-size:16px; font-weight:bold; color:{colour1};'>{val1_str} <span style='font-size:12px; font-weight:normal; color:#888;'>({drv1_name})</span></div>"
        if compare and driver2 and val2_str is not None:
            html += f"<div style='font-size:16px; font-weight:bold; color:{colour2}; margin-top:2px;'>{val2_str} <span style='font-size:12px; font-weight:normal; color:#888;'>({drv2_name})</span></div>"
        col.markdown(html, unsafe_allow_html=True)

    # Card 1: Total Shifts
    val1_shifts = f"{gear_data1['total_shifts']} ({gear_data1['total_upshifts']}↑ / {gear_data1['total_downshifts']}↓)"
    val2_shifts = f"{gear_data2['total_shifts']} ({gear_data2['total_upshifts']}↑ / {gear_data2['total_downshifts']}↓)" if gear_data2 else None
    render_metric(c1, "Total Shifts (↑ / ↓)", val1_shifts, val2_shifts)

    # Card 2: Average RPM
    val1_rpm = f"{gear_data1['avg_rpm']:.0f} RPM" if gear_data1["avg_rpm"] is not None else "—"
    val2_rpm = f"{gear_data2['avg_rpm']:.0f} RPM" if (gear_data2 and gear_data2["avg_rpm"] is not None) else None
    render_metric(c2, "Average Engine RPM", val1_rpm, val2_rpm)

    # Card 3: Short-Shifts
    val1_short = f"{gear_data1['short_shifts_count']} shifts"
    val2_short = f"{gear_data2['short_shifts_count']} shifts" if gear_data2 else None
    render_metric(c3, "Tactical Short-Shifts", val1_short, val2_short)

    # Card 4: Mean Upshift RPM
    val1_up_rpm = f"{gear_data1['upshift_rpm_mean']:.0f} RPM" if gear_data1["upshift_rpm_mean"] is not None else "—"
    val2_up_rpm = f"{gear_data2['upshift_rpm_mean']:.0f} RPM" if (gear_data2 and gear_data2["upshift_rpm_mean"] is not None) else None
    render_metric(c4, "Mean Upshift RPM", val1_up_rpm, val2_up_rpm)

    # Comparative Summary Banner
    if compare and gear_data2 and gear_data1["avg_rpm"] and gear_data2["avg_rpm"]:
        s1 = gear_data1["short_shifts_count"]
        s2 = gear_data2["short_shifts_count"]
        r1 = gear_data1["avg_rpm"]
        r2 = gear_data2["avg_rpm"]

        parts = []
        if s1 > s2:
            parts.append(f"<b>{drv1_name}</b> executed <b>{s1 - s2} more short-shifts</b> ({s1} vs {s2}), prioritizing rear traction and torque management.")
        elif s2 > s1:
            parts.append(f"<b>{drv2_name}</b> executed <b>{s2 - s1} more short-shifts</b> ({s2} vs {s1}), prioritizing rear traction and torque management.")
        else:
            parts.append(f"Both drivers executed an identical short-shift strategy (<b>{s1}</b> short-shifts each).")

        rpm_diff = abs(r1 - r2)
        if rpm_diff >= 50:
            higher_drv = drv1_name if r1 > r2 else drv2_name
            parts.append(f"<b>{higher_drv}</b> operated at an average of <b>{rpm_diff:.0f} higher RPM</b> across the lap.")

        summary_txt = " ".join(parts)
        border_col = colour1 if s1 >= s2 else colour2
        st.markdown(
            f"<div style='background:rgba(255,255,255,0.03); border-left:4px solid {border_col}; "
            f"padding:10px 14px; border-radius:6px; margin:12px 0 16px 0; font-size:13px;'>"
            f"{summary_txt}</div>",
            unsafe_allow_html=True
        )
    else:
        st.markdown("<br>", unsafe_allow_html=True)

    fig = build_gear_shift_fig(
        gear_data1, gear_data2, driver1, driver2, colour1, colour2,
        fmt_func1=fmt_func1, fmt_func2=fmt_func2
    )
    if fig:
        # unique key (#208), see the braking chart above
        st.plotly_chart(fig, width="stretch", key=f"gear_shift_chart_{sess_k}", config={"displayModeBar": False})


# ── Speed Trap & Intermediate Velocity Radar Breakdown ─────────────────────

def _render_speed_trap_section(
    sess_k: str, laps_df: pd.DataFrame | None,
    driver1: str, driver2: str | None,
    colour1: str, colour2: str | None, compare: bool,
    fmt_func1=None, fmt_func2=None
):
    """Render the Speed Trap & Intermediate Velocity Radar Breakdown section."""
    if laps_df is None or laps_df.empty:
        st.warning("No lap data available for Speed Trap & Intermediate Velocity breakdown.")
        return

    speed_data = _calculate_speed_trap_metrics(sess_k, laps_df)
    if not speed_data or not speed_data.get("has_data"):
        st.info("ℹ️ Speed trap sensor data (SpeedST, SpeedI1, SpeedI2, SpeedFL) is not available for this session.")
        return

    drivers_df = speed_data["drivers_df"]
    leaders = speed_data.get("leaders", {})

    # Top Metric Cards (5 Columns)
    st.markdown("##### Grid Speed Trap & Micro-Sector Leaders")
    col1, col2, col3, col4, col5 = st.columns(5)

    def render_leader_card(col, title, leader_info, is_delta: bool = False):
        """Speed-trap leader card in the leader's team colour: top speed, or the margin over P2 when ``is_delta``."""
        if not leader_info:
            col.markdown(f"<div style='font-size:12px; color:#aaa;'>{title}</div><div style='font-size:16px; color:#666;'>—</div>", unsafe_allow_html=True)
            return
        drv = leader_info.get("Driver", "")
        drv_display = fmt_func1(drv) if fmt_func1 else drv
        if is_delta:
            val_str = f"+{leader_info.get('Delta', 0.0):.1f} km/h"
        else:
            val_str = f"{leader_info.get('Speed', 0.0):.1f} km/h"
        team = leader_info.get("Team", "")
        t_col = _team_colour(team) if team else "#00E5FF"
        t_txt_col = "var(--text-color)" if str(t_col).strip().lower() in ("#ffffff", "#fff", "white") else t_col

        html = (
            "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:8px 12px;'>"
            f"<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>{title}</div>"
            f"<div style='font-size:18px; font-weight:700; color:{t_txt_col}; margin:2px 0;'>{val_str}</div>"
            f"<div style='font-size:12px; color:#ccc; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>{drv_display}</div>"
            "</div>"
        )
        col.markdown(html, unsafe_allow_html=True)

    render_leader_card(col1, "Speed Trap (ST)", leaders.get("SpeedST"))
    render_leader_card(col2, "Intermediate 1 (I1)", leaders.get("SpeedI1"))
    render_leader_card(col3, "Intermediate 2 (I2)", leaders.get("SpeedI2"))
    render_leader_card(col4, "Finish Line (FL)", leaders.get("SpeedFL"))

    # Card 5: Top PU or Max DRS Delta
    if leaders.get("MaxDRSDelta"):
        render_leader_card(col5, "Max DRS Delta", leaders.get("MaxDRSDelta"), is_delta=True)
    elif leaders.get("TopPU"):
        top_pu = leaders.get("TopPU")
        pu_name = top_pu.get("PowerUnit", "")
        pu_speed = top_pu.get("SpeedMean", 0.0)
        html_pu = (
            "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:8px 12px;'>"
            "<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>Top Power Unit</div>"
            f"<div style='font-size:18px; font-weight:700; color:#FFD600; margin:2px 0;'>{pu_speed:.1f} km/h</div>"
            f"<div style='font-size:12px; color:#ccc; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>{pu_name}</div>"
            "</div>"
        )
        col5.markdown(html_pu, unsafe_allow_html=True)
    else:
        render_leader_card(col5, "Overall Top Speed", leaders.get("Overall"))

    st.markdown("<br>", unsafe_allow_html=True)

    # Visualizations Tabs
    tab_radar, tab_benchmark = st.tabs([
        "🎯 Velocity Radar Profile",
        "📊 Constructor & Power Unit Hierarchy"
    ])

    with tab_radar:
        selected_drivers = [str(driver1)]
        colours_list = [colour1]
        if compare and driver2:
            selected_drivers.append(str(driver2))
            colours_list.append(colour2)

        # Optional driver overlay selector
        all_grid_drivers = drivers_df["Driver"].tolist()
        extra_options = [d for d in all_grid_drivers if d not in selected_drivers]
        with st.expander("➕ Add additional drivers to radar profile", expanded=False):
            extra_sel = st.multiselect(
                "Overlay drivers:",
                options=extra_options,
                format_func=fmt_func1 or str,
                key=f"speed_radar_extra_{sess_k}"
            )
            for d in extra_sel:
                selected_drivers.append(d)
                team = drivers_df.loc[drivers_df["Driver"] == d, "Team"].iloc[0] if "Team" in drivers_df.columns else ""
                colours_list.append(_team_colour(team) if team else "#999999")

        fig_radar = build_speed_trap_radar_fig(
            speed_data,
            selected_drivers=selected_drivers,
            driver_colours=colours_list,
            fmt_func=fmt_func1,
            include_grid_max=True
        )
        if fig_radar:
            st.plotly_chart(fig_radar, width="stretch", config={"displayModeBar": False})

    with tab_benchmark:
        c_mode, c_metric = st.columns(2)
        group_by = c_mode.radio(
            "Group Benchmark By:",
            ["Constructor", "Power Unit"],
            horizontal=True,
            key=f"st_group_by_{sess_k}"
        )
        group_key = "PowerUnit" if group_by == "Power Unit" else "Constructor"

        metric_type = c_metric.radio(
            "Velocity Metric:",
            ["Max", "Mean"],
            horizontal=True,
            key=f"st_metric_type_{sess_k}"
        )

        fig_bar = build_speed_trap_bar_fig(speed_data, group_by=group_key, metric_type=metric_type)
        if fig_bar:
            st.plotly_chart(fig_bar, width="stretch", config={"displayModeBar": False})

    # Speed Trap Leaderboard Table
    st.markdown("##### Speed Trap & Intermediate Sensor Classification")

    colour_map = {str(driver1): colour1}
    if compare and driver2:
        colour_map[str(driver2)] = colour2

    rows_html = ""
    for _, row in drivers_df.iterrows():
        drv = str(row["Driver"])
        is_hl = drv in colour_map
        accent = colour_map.get(drv, "transparent")
        row_bg = f"{accent}18" if is_hl else "transparent"
        border_css = f"border-left: 3px solid {accent};" if is_hl else "border-left: 3px solid transparent;"
        pos_col = f"<span style='color:{accent}; font-weight:700;'>{row['Pos']}</span>" if is_hl else str(row["Pos"])
        drv_label = fmt_func1(drv) if fmt_func1 else drv

        def fmt_speed(val):
            return f"{val:.1f}" if pd.notna(val) else "—"

        st_val = fmt_speed(row.get("SpeedST"))
        i1_val = fmt_speed(row.get("SpeedI1"))
        i2_val = fmt_speed(row.get("SpeedI2"))
        fl_val = fmt_speed(row.get("SpeedFL"))
        max_val = fmt_speed(row.get("OverallMax"))

        drs_d = row.get("DRS_Delta")
        drs_str = f"+{drs_d:.1f} km/h" if pd.notna(drs_d) else "—"

        team = str(row.get("Team", "Unknown"))
        pu = str(row.get("PowerUnit", "Unknown"))
        t_col = _team_colour(team) if team else "#888"
        t_txt_col = "var(--text-color)" if str(t_col).strip().lower() in ("#ffffff", "#fff", "white") else t_col

        # Keep table rows unindented without blank lines so CommonMark never renders rows 2+ as a code block.
        rows_html += (
            f"<tr style='background:{row_bg}; {border_css}'>"
            f"<td style='padding:7px 10px; text-align:center;'>{pos_col}</td>"
            f"<td style='padding:7px 10px; font-weight:{'600' if is_hl else '400'};'>{drv_label}</td>"
            f"<td style='padding:7px 10px; color:{t_txt_col};'>{team}</td>"
            f"<td style='padding:7px 10px; opacity:0.8;'>{pu}</td>"
            f"<td style='padding:7px 10px; text-align:center; font-family:monospace;'>{st_val}</td>"
            f"<td style='padding:7px 10px; text-align:center; font-family:monospace;'>{i1_val}</td>"
            f"<td style='padding:7px 10px; text-align:center; font-family:monospace;'>{i2_val}</td>"
            f"<td style='padding:7px 10px; text-align:center; font-family:monospace;'>{fl_val}</td>"
            f"<td style='padding:7px 10px; text-align:center; font-weight:700; font-family:monospace;'>{max_val}</td>"
            f"<td style='padding:7px 10px; text-align:center; font-family:monospace; color:#00E5FF;'>{drs_str}</td>"
            "</tr>"
        )

    table_html = (
        "<div style='overflow-x:auto; border-radius:12px; border:1px solid rgba(128,128,128,0.15); margin-bottom:16px;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); opacity:0.6; font-size:10px; "
        "letter-spacing:1.5px; text-transform:uppercase;'>"
        "<th style='padding:8px 10px;'>Pos</th>"
        "<th style='padding:8px 10px; text-align:left;'>Driver</th>"
        "<th style='padding:8px 10px; text-align:left;'>Constructor</th>"
        "<th style='padding:8px 10px; text-align:left;'>Power Unit</th>"
        "<th style='padding:8px 10px;'>ST (km/h)</th>"
        "<th style='padding:8px 10px;'>I1 (km/h)</th>"
        "<th style='padding:8px 10px;'>I2 (km/h)</th>"
        "<th style='padding:8px 10px;'>FL (km/h)</th>"
        "<th style='padding:8px 10px;'>Max (km/h)</th>"
        "<th style='padding:8px 10px;'>DRS Boost</th>"
        f"</tr></thead><tbody>{rows_html}</tbody></table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)


# ── Intra-Team Teammate Battle & Qualifying Delta Matrix ───────────────────

def _render_teammate_battle_section(
    sess_k: str,
    laps_df: pd.DataFrame | None,
    _sess_obj=None,
    highlight_driver1: str | None = None,
    highlight_driver2: str | None = None,
    colour1: str = "#00E5FF",
    colour2: str = "#FF8000",
    compare: bool = False,
    fmt_func=None
):
    """Render the Teammate Head-to-Head Battle & Qualifying Delta Matrix section."""
    if laps_df is None or laps_df.empty:
        st.warning("No lap data available for Teammate Battle breakdown.")
        return

    battle_data = _build_teammate_battle_data(sess_k, laps_df, _sess_obj)
    if not battle_data or not battle_data.get("has_data") or not battle_data.get("pairs"):
        st.info("ℹ️ Teammate battle data is not available for this session.")
        return

    pairs = battle_data["pairs"]
    summary = battle_data.get("summary", {})

    # Top KPI Cards (4 Columns)
    st.markdown("##### Intra-Team Grid Benchmarks & Battle Summary")
    c1, c2, c3, c4 = st.columns(4)

    # 1. Closest Battle
    cb = summary.get("closest_battle")
    if cb:
        cb_team = cb.get("team", "—")
        cb_d1 = cb.get("faster_driver", "")
        cb_d2 = cb.get("trailing_driver", "")
        cb_val = cb.get("qual_delta_s", 0.0)
        cb_pct = cb.get("qual_delta_pct", 0.0)
        c1.markdown(
            "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:10px 14px;'>"
            "<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>🎯 Closest Teammate Gap</div>"
            f"<div style='font-size:18px; font-weight:700; color:#51cf66; margin:2px 0;'>+{cb_val:.3f}s <span style='font-size:12px; opacity:0.8;'>({cb_pct:.2f}%)</span></div>"
            f"<div style='font-size:12px; color:#ddd; font-weight:600;'>{cb_team}</div>"
            f"<div style='font-size:11px; color:#aaa;'>{cb_d1} vs {cb_d2}</div>"
            "</div>",
            unsafe_allow_html=True,
        )
    else:
        c1.markdown("<div style='font-size:12px; color:#aaa;'>Closest Gap: —</div>", unsafe_allow_html=True)

    # 2. Largest Delta
    ld = summary.get("largest_delta")
    if ld:
        ld_team = ld.get("team", "—")
        ld_d1 = ld.get("faster_driver", "")
        ld_d2 = ld.get("trailing_driver", "")
        ld_val = ld.get("qual_delta_s", 0.0)
        ld_pct = ld.get("qual_delta_pct", 0.0)
        c2.markdown(
            "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:10px 14px;'>"
            "<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>🚀 Largest Teammate Gap</div>"
            f"<div style='font-size:18px; font-weight:700; color:#ff6b6b; margin:2px 0;'>+{ld_val:.3f}s <span style='font-size:12px; opacity:0.8;'>({ld_pct:.2f}%)</span></div>"
            f"<div style='font-size:12px; color:#ddd; font-weight:600;'>{ld_team}</div>"
            f"<div style='font-size:11px; color:#aaa;'>{ld_d1} over {ld_d2}</div>"
            "</div>",
            unsafe_allow_html=True,
        )
    else:
        c2.markdown("<div style='font-size:12px; color:#aaa;'>Largest Gap: —</div>", unsafe_allow_html=True)

    # 3. Grid Median Delta
    med_s = summary.get("median_delta_s", 0.0)
    med_pct = summary.get("median_delta_pct", 0.0)
    tot_teams = summary.get("total_teams", len(pairs))
    c3.markdown(
        "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:10px 14px;'>"
        "<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>⏱️ Grid Median Gap</div>"
        f"<div style='font-size:18px; font-weight:700; color:#00E5FF; margin:2px 0;'>{med_s:.3f}s <span style='font-size:12px; opacity:0.8;'>({med_pct:.2f}%)</span></div>"
        f"<div style='font-size:12px; color:#ddd;'>Across {tot_teams} Constructors</div>"
        "<div style='font-size:11px; color:#aaa;'>Average Intra-Team Spread</div>"
        "</div>",
        unsafe_allow_html=True,
    )

    # 4. Sector Dominance Leader
    md = summary.get("most_dominant_driver")
    if md:
        md_team = md.get("team", "")
        md_d1 = md.get("faster_driver", "")
        md_wins = md.get("d1_sector_wins", 0)
        c4.markdown(
            "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:10px 14px;'>"
            "<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>⚡ Sector Dominance Leader</div>"
            f"<div style='font-size:18px; font-weight:700; color:#ffd700; margin:2px 0;'>{md_d1} <span style='font-size:13px;'>({md_wins}/3 Sectors)</span></div>"
            f"<div style='font-size:12px; color:#ddd; font-weight:600;'>{md_team}</div>"
            "<div style='font-size:11px; color:#aaa;'>Full Sector Superiority</div>"
            "</div>",
            unsafe_allow_html=True,
        )
    else:
        c4.markdown("<div style='font-size:12px; color:#aaa;'>Dominance Leader: —</div>", unsafe_allow_html=True)

    st.write("")

    # Mode Toggle
    has_race = any(p.get("has_race_data") for p in pairs)
    has_qual = any(p.get("has_qual_data") for p in pairs)

    mode_options = []
    if has_qual:
        mode_options.append("Qualifying Lap Delta")
    if has_race:
        mode_options.append("Race Pace Delta")
    if not mode_options:
        mode_options = ["Qualifying Lap Delta"]

    col_toggle, col_spacer = st.columns([2, 4])
    with col_toggle:
        mode_sel = st.radio(
            "Comparison Mode:",
            mode_options,
            horizontal=True,
            key=f"teammate_battle_mode_{sess_k}"
        )

    # Diverging Bar Chart
    chart_mode = "Race Pace" if "Race" in mode_sel else "Qualifying"
    fig = build_teammate_matrix_fig(battle_data, mode=chart_mode)
    if fig:
        # unique key (#208): session compare draws one matrix per session tab
        st.plotly_chart(fig, width="stretch", key=f"teammate_matrix_{sess_k}", config={"displayModeBar": False})

    # Intra-Team Head-to-Head Classified Matrix Table
    st.markdown("##### Intra-Team Head-to-Head Classified Matrix")

    hl_drivers = [d for d in [highlight_driver1, highlight_driver2] if d]
    rows_html = ""

    for p in pairs:
        team = p.get("team", "Unknown")
        t_col = p.get("team_colour", "#00E5FF")
        d1 = p.get("driver1", {})
        d2 = p.get("driver2", {})

        c1_code = d1.get("code", "")
        c2_code = d2.get("code", "")
        c1_name = d1.get("name", c1_code)
        c2_name = d2.get("name", c2_code)

        is_hl = (c1_code in hl_drivers or c2_code in hl_drivers)
        hl_border = f"border-left: 4px solid {t_col};" if is_hl else "border-left: 4px solid transparent;"
        bg_col = f"background:rgba({hex_to_rgb(t_col)}, 0.12);" if is_hl else ""

        # Format times and deltas
        q_gap_s = p.get("qual_delta_s")
        q_gap_pct = p.get("qual_delta_pct")

        if q_gap_s is not None:
            gap_str = f"+{q_gap_s:.3f}s"
            pct_str = f"+{q_gap_pct:.2f}%" if q_gap_pct is not None else "—"
        else:
            gap_str = "—"
            pct_str = "—"

        # Sector indicators
        def _sector_badge(sector_num: int) -> str:
            """Badge naming the teammate faster in this sector (green: first driver, red: second) or "TIE"."""
            adv = p.get(f"s{sector_num}_advantage")
            delta = p.get(f"s{sector_num}_delta")
            if adv == c1_code:
                return f"<span style='background:rgba(81,207,102,0.18); color:#51cf66; padding:2px 6px; border-radius:4px; font-weight:600;'>{c1_code} (-{delta:.3f}s)</span>"
            elif adv == c2_code:
                return f"<span style='background:rgba(255,107,107,0.18); color:#ff6b6b; padding:2px 6px; border-radius:4px; font-weight:600;'>{c2_code} (-{delta:.3f}s)</span>"
            return "<span style='opacity:0.5;'>TIE</span>"

        s1_html = _sector_badge(1)
        s2_html = _sector_badge(2)
        s3_html = _sector_badge(3)

        # Race pace & Pos
        race_pace_s = p.get("race_pace_delta_s")
        if race_pace_s is not None:
            if race_pace_s >= 0:
                race_str = f"<span style='color:#51cf66;'>{c1_code} (-{race_pace_s:.3f} s/lap)</span>"
            else:
                race_str = f"<span style='color:#ff6b6b;'>{c2_code} (-{abs(race_pace_s):.3f} s/lap)</span>"
        else:
            race_str = "<span style='opacity:0.4;'>—</span>"

        pos1_str = f"P{d1.get('pos')}" if d1.get("pos") is not None else "—"
        pos2_str = f"P{d2.get('pos')}" if d2.get("pos") is not None else "—"
        t_is_white = str(t_col).strip().lower() in ("#ffffff", "#fff", "white")
        t_txt_col = "var(--text-color)" if t_is_white else t_col
        swatch_border = " border:1px solid rgba(128,128,128,0.4);" if t_is_white else ""

        # Keep table rows unindented without blank lines so CommonMark never renders rows 2+ as a code block.
        rows_html += (
            f"<tr style='border-bottom:1px solid rgba(128,128,128,0.12); {bg_col} {hl_border}'>"
            f"<td style='padding:9px 12px; font-weight:600; color:{t_txt_col};'>"
            f"<span style='display:inline-block; width:10px; height:10px; border-radius:2px; background:{t_col};{swatch_border} margin-right:6px;'></span>"
            f"{team}</td>"
            f"<td style='padding:9px 12px;'><b>{c1_code}</b> <span style='opacity:0.6; font-size:11px;'>({d1.get('best_lap_str', '—')})</span></td>"
            f"<td style='padding:9px 12px;'><b>{c2_code}</b> <span style='opacity:0.6; font-size:11px;'>({d2.get('best_lap_str', '—')})</span></td>"
            f"<td style='padding:9px 12px; text-align:center; font-family:monospace; font-weight:700; color:#51cf66;'>{gap_str}</td>"
            f"<td style='padding:9px 12px; text-align:center; font-family:monospace; color:#aaa;'>{pct_str}</td>"
            f"<td style='padding:9px 12px; font-size:11px;'>{s1_html} {s2_html} {s3_html}</td>"
            f"<td style='padding:9px 12px; font-size:12px; text-align:center;'>{pos1_str} vs {pos2_str}</td>"
            f"<td style='padding:9px 12px; font-size:12px;'>{race_str}</td>"
            "</tr>"
        )

    tbl_html = (
        "<div style='overflow-x:auto; border-radius:12px; border:1px solid rgba(128,128,128,0.15); margin-bottom:20px;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); opacity:0.6; font-size:10px; "
        "letter-spacing:1.5px; text-transform:uppercase;'>"
        "<th style='padding:9px 12px; text-align:left;'>Constructor</th>"
        "<th style='padding:9px 12px; text-align:left;'>Teammate 1 (Advantage)</th>"
        "<th style='padding:9px 12px; text-align:left;'>Teammate 2</th>"
        "<th style='padding:9px 12px; text-align:center;'>Delta (s)</th>"
        "<th style='padding:9px 12px; text-align:center;'>Delta (%)</th>"
        "<th style='padding:9px 12px; text-align:left;'>Sector Advantage (S1 / S2 / S3)</th>"
        "<th style='padding:9px 12px; text-align:center;'>Finish Pos</th>"
        "<th style='padding:9px 12px; text-align:left;'>Race Pace Edge</th>"
        f"</tr></thead><tbody>{rows_html}</tbody></table></div>"
    )
    st.markdown(tbl_html, unsafe_allow_html=True)


# Review notes (#189), merged from the former code_review_issue_189.md (PR #191). Leaderboard fixes:
#  - Added a Rank (#) column with podium colours (gold #FFD700, silver #C0C0C0, bronze #CD7F32).
#  - Net Pit Loss no longer uses hardcoded white text; #51cf66 monospace reads on dark and light.
#  - Driver labels go through fmt_func (_fmt_driver1), e.g. "NOR · Norris" (AGENT.md decision #3).
#  - The pit_loss_view_mode_selector value in st.session_state is sanitised before st.radio is
#    built; a stale value after switching drivers or toggling compare used to raise
#    StreamlitAPIException.
#  - _is_match() compares abbreviation and car number via driver_meta so row highlighting and
#    head-to-head deep dives work with either identifier.
#  - Deltas use f"{delta:+.2f}s" (the old f"+{delta:.2f}s" printed "+-X.XXs" for negatives).
def _render_pit_loss_section(
    transit_data: dict,
    driver1: str | None = None,
    driver2: str | None = None,
    compare: bool = False,
    colour1: str = "#E8002D",
    colour2: str = "#FF8700",
    label1: str = "Driver 1",
    label2: str = "Driver 2",
    fmt_func=None,
) -> None:
    """
    Render deep-dive breakdown of pit lane time losses, in-lap push deltas,
    and out-lap cold tyre warm-up performance, along with the full-field
    ranked efficiency leaderboard.
    """
    st.markdown("<div class='section-title'>Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown</div>", unsafe_allow_html=True)
    st.markdown(
        "<div style='font-size:11px; opacity:0.55; margin:-6px 0 14px; letter-spacing:0.3px;'>"
        "Quantifies time lost during pit stops by isolating pit lane speed-limiter transit duration (t_pit_lane = PitOutTime - PitInTime), "
        "in-lap push/entry delta against clean-air baseline pace (Δt_in = t_in - t_baseline), and out-lap cold tyre warm-up performance "
        "(Δt_out = t_out - t_baseline), including sector-by-sector (S1, S2, S3) warm-up deltas."
        "</div>",
        unsafe_allow_html=True,
    )

    if not transit_data or not transit_data.get("has_data") or not transit_data.get("all_stops"):
        st.info("Pit lane transit and in-lap/out-lap timing data is not available for this session.")
        return

    summary = transit_data.get("summary", {})
    all_stops = transit_data.get("all_stops", [])
    driver_stops = transit_data.get("driver_stops", {})
    driver_meta = transit_data.get("driver_meta", {})

    # Helper for robust driver matching between selection state and stop records
    def _is_match(candidate: str | None, target: str | None) -> bool:
        if not candidate or not target:
            return False
        c_str = str(candidate).strip()
        t_str = str(target).strip()
        if c_str == t_str:
            return True
        m_c = driver_meta.get(c_str, {})
        if m_c.get("abbr") == t_str or m_c.get("num") == t_str:
            return True
        m_t = driver_meta.get(t_str, {})
        if m_t.get("abbr") == c_str or m_t.get("num") == c_str:
            return True
        return False

    # Helper to resolve display name with format_func
    def _disp_driver(drv_code: str) -> str:
        if fmt_func is not None:
            try:
                res = fmt_func(drv_code)
                if res:
                    return res
            except Exception:
                pass
        m = driver_meta.get(drv_code, {})
        return m.get("full_name") or drv_code

    # ── Summary KPI Cards ─────────────────────────────────────────────────────────
    f_stop = summary.get("fastest_pit_lane")
    b_in = summary.get("best_in_lap")
    b_out = summary.get("best_out_lap")
    med_loss = summary.get("grid_median_pit_loss")
    med_lane = summary.get("grid_median_pit_lane")

    c1, c2, c3, c4 = st.columns(4)

    with c1:
        if f_stop:
            t_val = f"{f_stop['time_s']:.2f}s"
            t_drv = f"{_disp_driver(f_stop['driver'])} (Lap {f_stop['lap']})"
            raw_tc = f_stop.get("team_color") or "#06B6D4"
            t_col = "var(--text-color)" if str(raw_tc).strip().lower() in ("#ffffff", "#fff", "white") else raw_tc
        else:
            t_val, t_drv, t_col = "—", "N/A", "#888888"
        st.markdown(
            "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:10px 14px;'>"
            "<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>Fastest Pit Lane Transit</div>"
            f"<div style='font-size:20px; font-weight:700; color:{t_col}; margin:2px 0;'>{t_val}</div>"
            f"<div style='font-size:12px; color:#ccc; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>{t_drv}</div>"
            "</div>",
            unsafe_allow_html=True,
        )

    with c2:
        if b_in:
            in_val = f"{b_in['delta_s']:+.2f}s"
            in_drv = f"{_disp_driver(b_in['driver'])} (Lap {b_in['lap']})"
            raw_ic = b_in.get("team_color") or "#F59E0B"
            in_col = "var(--text-color)" if str(raw_ic).strip().lower() in ("#ffffff", "#fff", "white") else raw_ic
        else:
            in_val, in_drv, in_col = "—", "N/A", "#888888"
        st.markdown(
            "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:10px 14px;'>"
            "<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>Best In-Lap Push Delta</div>"
            f"<div style='font-size:20px; font-weight:700; color:{in_col}; margin:2px 0;'>{in_val}</div>"
            f"<div style='font-size:12px; color:#ccc; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>{in_drv}</div>"
            "</div>",
            unsafe_allow_html=True,
        )

    with c3:
        if b_out:
            out_val = f"{b_out['delta_s']:+.2f}s"
            out_drv = f"{_disp_driver(b_out['driver'])} (Lap {b_out['lap']})"
            raw_oc = b_out.get("team_color") or "#8B5CF6"
            out_col = "var(--text-color)" if str(raw_oc).strip().lower() in ("#ffffff", "#fff", "white") else raw_oc
        else:
            out_val, out_drv, out_col = "—", "N/A", "#888888"
        st.markdown(
            "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:10px 14px;'>"
            "<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>Best Out-Lap Warm-up</div>"
            f"<div style='font-size:20px; font-weight:700; color:{out_col}; margin:2px 0;'>{out_val}</div>"
            f"<div style='font-size:12px; color:#ccc; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>{out_drv}</div>"
            "</div>",
            unsafe_allow_html=True,
        )

    with c4:
        loss_val = f"{med_loss:.2f}s" if med_loss is not None else "—"
        lane_sub = f"Transit: {med_lane:.2f}s" if med_lane is not None else f"{summary.get('total_stops', len(all_stops))} stops analysed"
        st.markdown(
            "<div style='background:rgba(255,255,255,0.03); border:1px solid rgba(128,128,128,0.15); border-radius:8px; padding:10px 14px;'>"
            "<div style='font-size:11px; text-transform:uppercase; letter-spacing:1px; color:#888;'>Grid Median Pit Loss</div>"
            f"<div style='font-size:20px; font-weight:700; color:#51cf66; margin:2px 0;'>{loss_val}</div>"
            f"<div style='font-size:12px; color:#ccc; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;'>{lane_sub}</div>"
            "</div>",
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)

    # ── Display Controls ──────────────────────────────────────────────────────────
    has_d1_stops = bool(driver1 and (driver_stops.get(driver1) or any(_is_match(s.get("driver"), driver1) for s in all_stops)))
    has_d2_stops = bool(driver2 and (driver_stops.get(driver2) or any(_is_match(s.get("driver"), driver2) for s in all_stops)))
    has_focus_driver = has_d1_stops or (compare and has_d2_stops)

    if compare and driver2:
        mode_options = ["Selected Drivers Head-to-Head", "Full Grid Overview"]
    elif has_d1_stops:
        mode_options = ["Selected Driver Deep-Dive", "Full Grid Overview"]
    else:
        mode_options = ["Full Grid Overview"]

    # Defensive session_state sanitization to prevent StreamlitAPIException on driver switch
    radio_key = "pit_loss_view_mode_selector"
    if radio_key in st.session_state and st.session_state[radio_key] not in mode_options:
        st.session_state[radio_key] = mode_options[0]

    if len(mode_options) > 1:
        view_mode = st.radio(
            "Pit Loss View Mode",
            mode_options,
            horizontal=True,
            label_visibility="collapsed",
            key=radio_key,
        )
    else:
        view_mode = mode_options[0]

    is_compare_view = (view_mode != "Full Grid Overview") and has_focus_driver

    # ── Plotly Breakdown Figure ──────────────────────────────────────────────────
    fig = build_pit_loss_fig(
        transit_data,
        driver1=driver1,
        driver2=driver2 if compare else None,
        compare=is_compare_view
    )
    if fig:
        # unique key (#208) built from the drivers and view mode, since this
        # renderer is not given the session key
        st.plotly_chart(fig, width="stretch", key=f"pit_loss_chart_{driver1}_{driver2 or 'single'}_{int(is_compare_view)}", config={"displayModeBar": False})

    # Helper for compound badge
    def _comp_badge_html(cmp_code: str) -> str:
        # COMPOUND_COLOURS maps each compound to {"fill", "text", "letter"} — extract the hex fill, not the dict.
        pal = COMPOUND_COLOURS.get(str(cmp_code).upper(), COMPOUND_COLOURS["UNKNOWN"])
        col = pal["fill"]
        letter = pal.get("letter") or (str(cmp_code)[:1].upper() if cmp_code else "?")
        return (
            f"<span style='display:inline-block; padding:1px 5px; border-radius:3px; "
            f"font-size:11px; font-weight:700; background:{col}22; color:{col}; "
            f"border:1px solid {col}55;'>{letter}</span>"
        )

    # ── Head-to-Head Sector Warm-up Cards ─────────────────────────────────────────
    if is_compare_view:
        sel_drivers = []
        for d in [driver1, driver2 if compare else None]:
            if d:
                d_stops_list = driver_stops.get(d) or [s for s in all_stops if _is_match(s.get("driver"), d)]
                if d_stops_list:
                    sel_drivers.append((d, d_stops_list))

        if sel_drivers:
            cols = st.columns(len(sel_drivers))
            for col, (drv_key, d_stops) in zip(cols, sel_drivers):
                with col:
                    is_lead = _is_match(drv_key, driver1)
                    accent = colour1 if is_lead else colour2
                    d_label = label1 if is_lead else label2
                    team_name = d_stops[0].get("team", "") if d_stops else ""
                    driver_disp_name = _disp_driver(drv_key)

                    stops_detail_html = ""
                    for s in d_stops:
                        s_num = s.get("stop_num", 1)
                        in_l = s.get("in_lap", 0)
                        old_c = s.get("old_compound", "?")
                        new_c = s.get("new_compound", "?")
                        old_badge = _comp_badge_html(old_c)
                        new_badge = _comp_badge_html(new_c)

                        t_transit = f"{s['pit_lane_time_s']:.2f}s" if s.get("pit_lane_time_s") is not None else "—"
                        t_in_d = f"{s['in_lap_delta_s']:+.2f}s" if s.get("in_lap_delta_s") is not None else "—"
                        t_out_d = f"{s['out_lap_delta_s']:+.2f}s" if s.get("out_lap_delta_s") is not None else "—"
                        t_net = f"{s['net_pit_loss_s']:.2f}s" if s.get("net_pit_loss_s") is not None else "—"

                        # Sector badges
                        def _s_badge(name, val):
                            """Out-lap sector badge: green when the sector was no slower than normal (delta <= 0), amber when it was slower."""
                            if val is None or pd.isna(val):
                                return f"<span style='opacity:0.4;'>{name}: —</span>"
                            col_s = "#51cf66" if val <= 0 else "#f59e0b"
                            bg_s = "rgba(81,207,102,0.18)" if val <= 0 else "rgba(245,158,11,0.15)"
                            return f"<span style='background:{bg_s}; color:{col_s}; padding:2px 6px; border-radius:4px; font-weight:600; font-size:11px;'>{name}: {val:+.2f}s</span>"

                        s1_b = _s_badge("S1", s.get("out_lap_s1_delta_s"))
                        s2_b = _s_badge("S2", s.get("out_lap_s2_delta_s"))
                        s3_b = _s_badge("S3", s.get("out_lap_s3_delta_s"))

                        # Keep HTML unindented (no >= 4-space leading whitespace after newlines) so
                        # Streamlit's CommonMark parser never renders the stop card as a raw code block.
                        stops_detail_html += (
                            "<div style='background:rgba(255,255,255,0.02); border:1px solid rgba(128,128,128,0.12); "
                            "border-radius:6px; padding:8px 10px; margin-top:8px;'>"
                            "<div style='display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;'>"
                            f"<span style='font-weight:600; font-size:12px;'>Stop {s_num} (Lap {in_l})</span>"
                            f"<span>{old_badge} → {new_badge}</span>"
                            "</div>"
                            "<div style='font-size:12px; opacity:0.85; margin-bottom:4px;'>"
                            f"Pit Lane Transit: <b>{t_transit}</b> | Net Loss: <b>{t_net}</b>"
                            "</div>"
                            "<div style='font-size:11px; opacity:0.75; margin-bottom:6px;'>"
                            f"In-Lap Push: <b>{t_in_d}</b> | Out-Lap Warm-up: <b>{t_out_d}</b>"
                            "</div>"
                            f"<div style='display:flex; gap:6px;'>{s1_b} {s2_b} {s3_b}</div>"
                            "</div>"
                        )

                    st.markdown(
                        f"<div style='background:rgba(255,255,255,0.03); border-left:4px solid {accent}; "
                        "border-radius:8px; padding:12px 14px; margin-bottom:14px;'>"
                        f"<div style='font-size:15px; font-weight:700; color:{accent};'>{d_label} ({driver_disp_name})</div>"
                        f"<div style='font-size:11px; opacity:0.6; margin-bottom:4px;'>{team_name} • {len(d_stops)} Pit Stop(s)</div>"
                        f"{stops_detail_html}"
                        "</div>",
                        unsafe_allow_html=True,
                    )

    # ── Full-Grid Pit Stop Efficiency Leaderboard Table ───────────────────────────
    st.markdown("<div style='font-size:13px; font-weight:600; margin:16px 0 8px;'>Full-Field Pit Stop Efficiency Leaderboard</div>", unsafe_allow_html=True)

    table_rows_html = ""
    for idx, s in enumerate(all_stops):
        drv = s.get("driver", "UNK")
        team = s.get("team", "")
        t_col = s.get("team_color") or "#888888"
        s_num = s.get("stop_num", 1)
        in_lap = s.get("in_lap", 0)
        rank_num = s.get("rank", idx + 1)

        # Highlight if matching driver1 or driver2
        is_d1 = _is_match(drv, driver1)
        is_d2 = compare and _is_match(drv, driver2)
        accent = colour1 if is_d1 else (colour2 if is_d2 else "transparent")
        bg_col = f"background:{accent}15;" if (is_d1 or is_d2) else ""
        border_col = f"border-left:3px solid {accent};" if (is_d1 or is_d2) else "border-left:3px solid transparent;"

        # Rank badge with podium styling
        if rank_num == 1:
            rank_badge = "<span style='color:#FFD700; font-weight:700;'>1</span>"
        elif rank_num == 2:
            rank_badge = "<span style='color:#C0C0C0; font-weight:700;'>2</span>"
        elif rank_num == 3:
            rank_badge = "<span style='color:#CD7F32; font-weight:700;'>3</span>"
        else:
            rank_badge = f"<span style='opacity:0.75; font-weight:600;'>{rank_num}</span>"

        # Formatted driver display name
        drv_display = _disp_driver(drv)
        drv_cell = f"<span style='color:{accent}; font-weight:700;'>{drv_display}</span>" if (is_d1 or is_d2) else f"<span style='font-weight:600;'>{drv_display}</span>"

        old_c_badge = _comp_badge_html(s.get("old_compound", "?"))
        new_c_badge = _comp_badge_html(s.get("new_compound", "?"))

        in_delta_str = f"{s['in_lap_delta_s']:+.2f}s" if s.get("in_lap_delta_s") is not None else "—"
        transit_str = f"{s['pit_lane_time_s']:.2f}s" if s.get("pit_lane_time_s") is not None else "—"
        out_delta_str = f"{s['out_lap_delta_s']:+.2f}s" if s.get("out_lap_delta_s") is not None else "—"
        net_loss_str = f"{s['net_pit_loss_s']:.2f}s" if s.get("net_pit_loss_s") is not None else "—"

        def _cell_sec_badge(sec_val):
            if sec_val is None or pd.isna(sec_val):
                return "<span style='opacity:0.35;'>—</span>"
            scol = "#51cf66" if sec_val <= 0 else "#f59e0b"
            return f"<span style='color:{scol}; font-weight:600;'>{sec_val:+.2f}s</span>"

        s1_c = _cell_sec_badge(s.get("out_lap_s1_delta_s"))
        s2_c = _cell_sec_badge(s.get("out_lap_s2_delta_s"))
        s3_c = _cell_sec_badge(s.get("out_lap_s3_delta_s"))

        # Adapt white livery hexes (e.g. Audi / Cadillac #ffffff) to var(--text-color) so
        # team names stay readable in Light Mode while keeping a bordered colour swatch.
        t_is_white = str(t_col).strip().lower() in ("#ffffff", "#fff", "white")
        t_txt_col = "var(--text-color)" if t_is_white else t_col
        swatch_border = " border:1px solid rgba(128,128,128,0.4);" if t_is_white else ""

        # Keep table rows and wrapper HTML strictly unindented with zero blank lines so
        # Streamlit's CommonMark parser never terminates the <table> block at row 1 and
        # renders rows 2..N + </tbody> as a raw <pre><code> block.
        table_rows_html += (
            f"<tr style='border-bottom:1px solid rgba(128,128,128,0.12); {bg_col} {border_col}'>"
            f"<td style='padding:8px 10px; text-align:center;'>{rank_badge}</td>"
            f"<td style='padding:8px 10px;'>{drv_cell}</td>"
            f"<td style='padding:8px 10px; color:{t_txt_col}; font-size:12px;'>"
            f"<span style='display:inline-block; width:8px; height:8px; border-radius:2px; background:{t_col};{swatch_border} margin-right:4px;'></span>"
            f"{team}</td>"
            f"<td style='padding:8px 10px; text-align:center;'>S{s_num} (L{in_lap})</td>"
            f"<td style='padding:8px 10px; text-align:center;'>{old_c_badge} → {new_c_badge}</td>"
            f"<td style='padding:8px 10px; text-align:center; font-family:monospace; color:#f59e0b;'>{in_delta_str}</td>"
            f"<td style='padding:8px 10px; text-align:center; font-family:monospace; color:#06b6d4; font-weight:600;'>{transit_str}</td>"
            f"<td style='padding:8px 10px; text-align:center; font-family:monospace; color:#8b5cf6;'>{out_delta_str}</td>"
            f"<td style='padding:8px 10px; text-align:center; font-family:monospace; font-size:11px;'>{s1_c} / {s2_c} / {s3_c}</td>"
            f"<td style='padding:8px 10px; text-align:center; font-family:monospace; font-weight:700; color:#51cf66;'>{net_loss_str}</td>"
            "</tr>"
        )

    table_html = (
        "<div style='overflow-x:auto; border-radius:12px; border:1px solid rgba(128,128,128,0.15); margin-bottom:20px;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); opacity:0.6; font-size:10px; "
        "letter-spacing:1.5px; text-transform:uppercase;'>"
        "<th style='padding:8px 10px; text-align:center;'>#</th>"
        "<th style='padding:8px 10px; text-align:left;'>Driver</th>"
        "<th style='padding:8px 10px; text-align:left;'>Constructor</th>"
        "<th style='padding:8px 10px; text-align:center;'>Stop (Lap)</th>"
        "<th style='padding:8px 10px; text-align:center;'>Tyres</th>"
        "<th style='padding:8px 10px; text-align:center;'>In-Lap Push Δ</th>"
        "<th style='padding:8px 10px; text-align:center;'>Pit Lane Transit</th>"
        "<th style='padding:8px 10px; text-align:center;'>Out-Lap Warm-up Δ</th>"
        "<th style='padding:8px 10px; text-align:center;'>Sector Deltas (S1 / S2 / S3)</th>"
        "<th style='padding:8px 10px; text-align:center;'>Net Pit Loss</th>"
        f"</tr></thead><tbody>{table_rows_html}</tbody></table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)






# ── Weekend Multi-Session Progression Tracker (Issue #156) ────────────────────
# CHANGE (#156): new section. Loading every session of a weekend is slow on a cold
# cache, so it sits behind a button; the result is cached by _build_weekend_progression_data.

def _render_weekend_progression_section(
    year: int,
    gp: str,
    driver: str,
    colour: str = "#E8002D",
    fmt_func=None,
    circuit_length_km: float | None = None,
) -> None:
    """Render the weekend progression: pace chart, mileage / improvement cards and tyre matrix."""
    st.markdown("<div class='section-title'>🗓️ Weekend Progression Tracker</div>", unsafe_allow_html=True)
    label = fmt_func(driver) if fmt_func else driver
    st.markdown(
        "<div style='font-size:11px; opacity:0.55; margin:-6px 0 14px;'>"
        f"Follows {label} through every session of the {year} {gp} — fastest lap, speed trap, "
        "mileage and tyre usage from Friday practice to the race.</div>",
        unsafe_allow_html=True,
    )

    # Button state is stored per driver/event so switching driver asks again.
    flag = f"weekend_prog_{year}_{gp}_{driver}"
    if st.button("Load weekend progression", key=f"btn_{flag}"):
        st.session_state[flag] = True
    if not st.session_state.get(flag):
        return

    with st.spinner("Loading all weekend sessions…"):
        data = _build_weekend_progression_data(year, gp, driver, circuit_length_km)
    if not data:
        st.info("ℹ️ No weekend session data is available for this driver.")
        return

    # Only offer the chart when at least two sessions give a comparison.
    if data.get("skipped"):
        st.caption("No data for: " + ", ".join(data["skipped"]))

    imp = data.get("improvement")
    c1, c2, c3 = st.columns(3)

    def _card(col, title, value, sub=""):
        sub_html = f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub}</div>" if sub else ""
        col.markdown(
            f"<div class='metric-card' style='--accent:{colour}; margin-bottom:14px;'>"
            f"<div class='metric-label'>{title}</div>"
            f"<div class='metric-value' style='font-size: clamp(16px, 2vw, 22px);'>{value}</div>{sub_html}</div>",
            unsafe_allow_html=True,
        )

    km = data.get("total_km")
    _card(c1, "Total Mileage", f"{data['total_laps']} laps", f"≈ {km:,.0f} km" if km else "circuit length unavailable")
    if imp:
        _card(c2, f"{imp['from_label']} → {imp['to_label']}", f"{imp['delta_s']:+.3f} s",
              f"{imp['delta_pct']:+.2f}% vs best practice lap")
        fg = imp.get("field_gap_change_s")
        _card(c3, "Gap-to-Field Change", f"{fg:+.3f} s" if fg is not None else "—",
              "positive = closed on the field (track evolution removed)")
    else:
        _card(c2, "Practice → Qualifying", "—", "needs a practice and a qualifying lap")
        _card(c3, "Top Speed Trap", f"{data['max_top_speed']:.0f} km/h" if data.get("max_top_speed") else "—")

    fig = build_weekend_progression_fig(data, colour, f"{label} — {year} {gp}")
    if fig is not None:
        st.plotly_chart(fig, width="stretch")

    # Tyre allocation matrix: laps run per compound per session.
    matrix = data.get("tyre_matrix", {})
    if matrix:
        codes = [s["code"] for s in data["sessions"]]
        heads = "".join(f"<th style='padding:4px 10px;'>{s['label']}</th>" for s in data["sessions"])
        rows = ""
        for cmp, per in matrix.items():
            pal = COMPOUND_COLOURS.get(cmp, COMPOUND_COLOURS["UNKNOWN"])
            cells = "".join(f"<td style='padding:4px 10px; text-align:center;'>{per.get(c, '—')}</td>" for c in codes)
            rows += (f"<tr><td style='padding:4px 10px;'><span style='color:{pal['fill']}; font-weight:700;'>"
                     f"● {cmp.title()}</span></td>{cells}</tr>")
        st.markdown("<div style='font-size:12px; opacity:0.7; margin:6px 0;'>Tyre allocation — laps per compound</div>"
                    f"<table style='font-size:13px; border-collapse:collapse;'><tr><th></th>{heads}</tr>{rows}</table>",
                    unsafe_allow_html=True)


# ── Clean Air vs Dirty Air Pace Impact & Overtaking (Issue #157) ──────────────
# CHANGE (#157): new section, Race / Sprint only (traffic is meaningless in Practice
# and Qualifying). One block of metric cards + pace chart per selected driver.

def _render_dirty_air_section(
    sess_k: str,
    laps_df: pd.DataFrame,
    session_type: str = "",
    highlight_drivers: list[str] | None = None,
    highlight_colours: list[str] | None = None,
    fmt_func=None,
) -> None:
    """Render clean-air share, time lost in traffic, overtaking success and the zone pace chart."""
    if laps_df is None or laps_df.empty:
        return
    # Codes come from app.py's _session_code_map: "R" (Race) and "S" (Sprint).
    code = str(session_type).upper()
    if code not in {"R", "S", "RACE", "SPRINT"}:
        return

    st.markdown("<div class='section-title'>💨 Clean Air vs Dirty Air Pace Impact & Overtaking</div>", unsafe_allow_html=True)
    st.markdown(
        "<div style='font-size:11px; opacity:0.55; margin:-6px 0 14px;'>"
        "Laps are filed by the gap to the car ahead: Clean Air (&gt; 2.5 s), Dirty Air (0.8–2.5 s) and "
        "DRS / Battle (&lt; 0.8 s). Pace is corrected for fuel burn and tyre wear before zones are compared.</div>",
        unsafe_allow_html=True,
    )

    drivers = highlight_drivers or []
    colours = highlight_colours or []
    data = _build_dirty_air_analysis(sess_k, laps_df, drivers or None)
    if not data:
        st.info("ℹ️ Not enough green-flag race laps with position and timing data to analyse traffic for this session.")
        return

    for i, drv in enumerate(drivers):
        res = data["drivers"].get(str(drv))
        if res is None:
            continue
        colour = colours[i] if i < len(colours) else "#E8002D"
        label = fmt_func(drv) if fmt_func else drv
        st.markdown(f"**{label}**")

        def _card(col, title, value, sub=""):
            sub_html = f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub}</div>" if sub else ""
            col.markdown(
                f"<div class='metric-card' style='--accent:{colour}; margin-bottom:14px;'>"
                f"<div class='metric-label'>{title}</div>"
                f"<div class='metric-value' style='font-size: clamp(16px, 2vw, 22px);'>{value}</div>{sub_html}</div>",
                unsafe_allow_html=True,
            )

        c1, c2, c3, c4 = st.columns(4)
        zc = res["zone_counts"]
        _card(c1, "Clean Air % of Race", f"{res['clean_pct']:.0f}%", f"{zc['Clean Air']} of {sum(zc.values())} laps")
        tl = res["time_lost_s"]
        _card(c2, "Time Lost in Traffic", f"{tl:+.1f} s" if tl is not None else "—", "dirty air + battle laps vs clean pace")
        dd = res["dirty_deficit_s"]
        _card(c3, "Dirty Air Deficit", f"{dd:+.3f} s/lap" if dd is not None else "—", "positive = slower than clean air")
        rate = res["overtake_rate_pct"]
        _card(c4, "Overtaking Success", f"{rate:.0f}%" if rate is not None else "—",
              f"{res['overtakes']} of {res['overtake_attempts']} battles" if res["overtake_attempts"] else "no battles in DRS range")

        fig = build_dirty_air_fig(res, f"{label} — lap pace by traffic zone")
        if fig is not None:
            st.plotly_chart(fig, width="stretch", key=f"dirty_air_{sess_k}_{drv}")


# ── Automated Session Brag Video (Issue #171) ─────────────────────────────────
# CHANGE (#171): new section. Rendering a clip takes seconds to a minute, so it runs only
# when the user presses Generate; the result is kept in st.session_state so the video,
# download button and latent-space inspector survive Streamlit reruns.

_BRAG_MODES = ["Fastest Lap", "Peak Moments Reel", "Pole Position Duel", "Full Lap Replay"]


def _brag_lap_latent(sess_obj, driver: str, lap_row, sess_k: str):
    """Latent manifold for one lap: position-merged telemetry when available, else car data only."""
    tel = None
    for getter in (lambda: lap_row.get_telemetry(), lambda: lap_row.get_car_data().add_distance()):
        try:
            tel = getter()
            if tel is not None and not tel.empty:
                break
        except Exception:
            tel = None
    if tel is None:
        return None
    return _build_telemetry_latent_manifold(sess_k, driver, int(lap_row["LapNumber"]), pd.DataFrame(tel))


def _reel_clips(moments: list[dict], pad: float = 2.5) -> list[tuple[float, float]]:
    """Merge ±``pad`` s windows around each moment into non-overlapping clips."""
    clips: list[list[float]] = []
    for m in sorted(moments, key=lambda m: m["t_s"]):
        a, b = m["t_s"] - pad, m["t_s"] + pad
        if clips and a <= clips[-1][1]:
            clips[-1][1] = max(clips[-1][1], b)
        else:
            clips.append([a, b])
    return [(a, b) for a, b in clips]


def _render_brag_video_section(
    sess_obj,
    laps_df: pd.DataFrame,
    driver: str,
    lap_num: int | None,
    sess_k: str,
    colour: str = "#E8002D",
    fmt_func=None,
    driver2: str | None = None,
    colour2: str = "#FF8700",
    fmt_func2=None,
) -> None:
    """Render the Brag Video controls, generated clip, download button and latent-space inspector."""
    from src.charts.video import generate_brag_video_frames, RESOLUTIONS
    st.markdown("<div class='section-title'>🎬 Brag Video — Telemetry Latent Space Highlights</div>", unsafe_allow_html=True)
    st.markdown(
        "<div style='font-size:11px; opacity:0.55; margin:-6px 0 14px;'>"
        "Projects the lap's telemetry onto a PCA latent manifold, finds the standout moments "
        "(top speed, peak braking, fastest apex, purple / personal-best sectors) and renders a "
        "shareable clip with a live HUD.</div>",
        unsafe_allow_html=True,
    )
    label = fmt_func(driver) if fmt_func else driver
    label2 = (fmt_func2 or fmt_func)(driver2) if driver2 and (fmt_func2 or fmt_func) else (driver2 or "")

    c1, c2, c3, c4 = st.columns(4)
    mode = c1.selectbox("Highlight mode", _BRAG_MODES, key=f"brag_mode_{sess_k}")
    aspect = c2.radio("Aspect ratio", ["16:9", "9:16"], horizontal=True, key=f"brag_ar_{sess_k}",
                      help="16:9 broadcast landscape, 9:16 social reel / mobile")
    res = c3.selectbox("Resolution", list(RESOLUTIONS), index=1, key=f"brag_res_{sess_k}")
    fps = c4.radio("Frame rate", [30, 60], horizontal=True, key=f"brag_fps_{sess_k}")
    speed = st.select_slider("Playback speed (full-lap modes)", [1, 2, 4, 8], value=4, key=f"brag_speed_{sess_k}",
                             help="Higher = shorter, faster to render. The reel always plays at 1×.")

    if mode == "Pole Position Duel" and not driver2:
        st.info("ℹ️ Tick **Compare with Driver 2** (same session) to use the Pole Position Duel.")
        return

    state_key = f"brag_{sess_k}_{driver}_{driver2}_{lap_num}_{mode}_{aspect}_{res}_{fps}_{speed}"
    if st.button("🎬 Generate Brag Video", key=f"brag_btn_{sess_k}"):
        with st.spinner("Building latent manifold and rendering frames…"):
            result = _generate_brag_result(sess_obj, laps_df, driver, lap_num, sess_k, mode, aspect, res, fps,
                                           speed, colour, colour2, label, label2, driver2)
        st.session_state[state_key] = result

    result = st.session_state.get(state_key)
    if not result:
        return
    if result.get("error"):
        st.warning(f"⚠️ {result['error']}")
        return

    data, mime = result["video"], result["mime"]
    if mime == "video/mp4":
        st.video(data, format="video/mp4")
    else:
        st.image(data)
        st.caption("imageio-ffmpeg is not installed, so this is an animated GIF (360p, ≤ 15 FPS). "
                   "`pip install imageio imageio-ffmpeg` for full-quality MP4.")
    ext = "mp4" if mime == "video/mp4" else "gif"
    st.download_button(f"⬇️ Download {ext.upper()}", data, file_name=f"brag_{driver}_{sess_k}.{ext}", mime=mime,
                       key=f"brag_dl_{state_key}")

    if result["moments"]:
        st.markdown("**Highlights detected:** " + " · ".join(m["label"] for m in result["moments"]))
    with st.expander("🧬 Latent Space Manifold inspector"):
        fig = build_latent_space_projection_fig(result["latent"], result["moments"])
        if fig is not None:
            st.plotly_chart(fig, width="stretch", key=f"brag_latent_{state_key}")
        ev = result["latent"]["explained_variance"]
        st.caption(f"Channels: {', '.join(result['latent']['channels'])} · "
                   + " · ".join(f"z{i + 1}: {v * 100:.1f}%" for i, v in enumerate(ev)) + " of variance")


def _generate_brag_result(sess_obj, laps_df, driver, lap_num, sess_k, mode, aspect, res, fps, speed,
                          colour, colour2, label, label2, driver2) -> dict:
    """Pick the lap(s) for ``mode``, build latent data + moments and render the clip."""
    try:
        from src.charts.video import generate_brag_video_frames
        all_laps = sess_obj.laps
        def fastest(drv):
            return all_laps.pick_drivers(drv).pick_fastest()
        def selected(drv):
            rows = all_laps[(all_laps["Driver"] == drv) & (all_laps["LapNumber"] == lap_num)]
            return rows.iloc[0] if not rows.empty else fastest(drv)

        use_fastest = mode in ("Fastest Lap", "Pole Position Duel")
        lap1 = fastest(driver) if use_fastest else selected(driver)
        latent = _brag_lap_latent(sess_obj, driver, lap1, sess_k)
        if latent is None:
            return {"error": "Telemetry for this lap is too incomplete to build a latent manifold."}
        moments = _extract_brag_worthy_moments(sess_k, driver, laps_df, latent)

        latent2, clips, play = None, None, float(speed)
        if mode == "Pole Position Duel":
            latent2 = _brag_lap_latent(sess_obj, driver2, fastest(driver2), sess_k)
            if latent2 is None:
                return {"error": f"No usable telemetry for {label2 or driver2}."}
        if mode == "Peak Moments Reel":
            clips, play = _reel_clips(moments), 1.0
            if not clips:
                return {"error": "No highlight moments were detected on this lap."}

        data, mime = generate_brag_video_frames(
            latent, moments, fps=fps, aspect_ratio=aspect, resolution=res, speed=play, clips=clips,
            latent_data2=latent2, colour=colour, colour2=colour2, label=label, label2=label2 if latent2 else "")
        if not data:
            return {"error": "The video could not be rendered."}
        return {"video": data, "mime": mime, "latent": latent, "moments": moments}
    except Exception as exc:
        return {"error": f"Brag video generation failed: {exc}"}


# ── Tyre Stint Pace Degradation Matrix & Pit Window Re-optimisation (#196) ────
# CHANGE (#196): new section, Race / Sprint only. Builds a field-wide zero-fuel pace
# model per dry compound, exhaustively solves 1-stop vs 2-stop plans for the circuit's
# measured pit loss, compares them with the driver's actual race, re-optimises the
# remainder of the race from any lap, and scores undercut / rejoin risk ±3 laps
# around the optimal first stop.

def _strategy_cmp_chips(compounds: list[str]) -> str:
    """Inline compound badges for a stint plan, coloured from COMPOUND_COLOURS."""
    chips = []
    for c in compounds:
        pal = COMPOUND_COLOURS.get(str(c).upper(), COMPOUND_COLOURS["UNKNOWN"])
        chips.append(
            f"<span style='display:inline-block; min-width:18px; padding:1px 6px; border-radius:10px; "
            f"background:{pal['fill']}; color:{pal['text']}; font-weight:700; font-size:11px; "
            f"text-align:center;'>{pal['letter']}</span>"
        )
    return " → ".join(chips)


def _fmt_windows(plan: dict) -> str:
    """Pit windows as 'L18–22, L39–41'."""
    wins = plan.get("windows") or []
    return ", ".join(f"L{a}" if a == b else f"L{a}–{b}" for a, b in wins) or "—"


def _render_strategy_simulator_section(
    sess_k: str,
    laps_df: pd.DataFrame,
    session_type: str,
    driver: str,
    colour: str = "#FF8700",
    fmt_func=None,
    default_pit_loss: float | None = None,
    fuel_effect: float = 0.035,
) -> None:
    """Render the degradation matrix, optimal pit windows, strategy timeline, re-optimisation and undercut risk."""
    if laps_df is None or laps_df.empty or not driver:
        return
    code = str(session_type).upper()
    if code not in {"R", "S", "RACE", "SPRINT"}:
        return

    label = fmt_func(driver) if fmt_func else driver
    st.markdown("<div class='section-title'>🧮 Tyre Stint Pace Degradation Matrix & Pit Window Simulator</div>",
                unsafe_allow_html=True)
    st.markdown(
        "<div style='font-size:11px; opacity:0.55; margin:-6px 0 14px;'>"
        "Pools every driver's fuel-decoupled stint fits into one zero-fuel pace model per dry compound "
        "(linear + quadratic wear, with a cliff penalty), then exhaustively solves every 1-stop and 2-stop plan "
        "for the circuit's measured pit loss. Two different dry compounds are required. "
        "Risk scores are heuristics (0–100), not probabilities.</div>",
        unsafe_allow_html=True,
    )

    try:
        total_laps = int(laps_df["LapNumber"].max())
    except Exception:
        return
    if total_laps < 12:
        st.info("ℹ️ This session is too short to simulate pit strategies.")
        return

    measured = default_pit_loss is not None and default_pit_loss > 0
    pit_default = float(np.clip(default_pit_loss if measured else 22.0, 10.0, 40.0))
    c1, c2 = st.columns(2)
    with c1:
        pit_loss = st.slider(
            "Pit stop time loss (s)", min_value=10.0, max_value=40.0, value=round(pit_default * 2) / 2, step=0.5,
            key=f"strat_pit_loss_{sess_k}",
            help=("Defaults to this circuit's grid median net pit loss (in-lap + out-lap − 2 racing laps)."
                  if measured else "No measured pit loss for this session — using a typical 22 s."),
        )
    with c2:
        reopt_lap = st.slider(
            f"Re-optimise {label}'s race from lap", min_value=1, max_value=total_laps - 2,
            value=max(1, min(total_laps - 2, total_laps // 3)), key=f"strat_reopt_{sess_k}_{driver}",
            help="Takes the driver's compound and tyre age at this lap and re-solves the rest of the race.",
        )

    with st.spinner("Solving pit strategies…"):
        data = _build_strategy_simulation(sess_k, laps_df, driver, float(pit_loss), float(fuel_effect), int(reopt_lap))
    if not data:
        st.info("ℹ️ Not enough green-flag stints (≥ 4 laps on a dry compound) to model degradation for this race.")
        return

    opt = data["optimisation"]
    best = opt["best"]
    by_stops = opt["best_by_stops"]

    def _card(col, title, value, sub=""):
        sub_html = f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub}</div>" if sub else ""
        col.markdown(
            f"<div class='metric-card' style='--accent:{colour}; margin-bottom:14px;'>"
            f"<div class='metric-label'>{title}</div>"
            f"<div class='metric-value' style='font-size: clamp(15px, 1.8vw, 20px);'>{value}</div>{sub_html}</div>",
            unsafe_allow_html=True,
        )

    k1, k2, k3, k4 = st.columns(4)
    _card(k1, "Optimal Strategy", f"{best['stops']}-stop · {best['label']}",
          "Pit " + (", ".join(f"L{p}" for p in best["pit_laps"]) or "—"))
    one, two = by_stops.get(1), by_stops.get(2)
    _card(k2, "Best 1-Stop Window", _fmt_windows(one) if one else "—",
          f"{one['label']} · {one['delta_s']:+.1f} s vs optimal" if one else "no legal 1-stop")
    _card(k3, "Best 2-Stop Windows", _fmt_windows(two) if two else "—",
          f"{two['label']} · {two['delta_s']:+.1f} s vs optimal" if two else "no legal 2-stop")
    ad = data.get("actual_delta_s")
    _card(k4, f"{label} Actual vs Optimal", f"{ad:+.1f} s" if ad is not None else "—",
          "modelled race time lost to strategy" if ad is not None else "actual plan not simulable (wet / partial race)")

    # Degradation matrix.
    rows = ""
    for cmp in ("SOFT", "MEDIUM", "HARD"):
        m = data["models"].get(cmp)
        if not m:
            continue
        pal = COMPOUND_COLOURS.get(cmp, COMPOUND_COLOURS["UNKNOWN"])
        src = "observed" if m["source"] == "observed" else "<i>estimated</i>"
        rows += (
            f"<tr><td style='padding:6px 10px;'><span style='color:{pal['fill']}; font-weight:700;'>● {cmp.title()}</span></td>"
            f"<td style='padding:6px 10px;'>{m['base']:.3f} s</td>"
            f"<td style='padding:6px 10px;'>{m['lin']:+.3f} s/lap</td>"
            f"<td style='padding:6px 10px;'>{m['quad']:.4f}</td>"
            f"<td style='padding:6px 10px;'>{m['cliff']} laps</td>"
            f"<td style='padding:6px 10px;'>{m['n_stints']}</td>"
            f"<td style='padding:6px 10px;'>{src}</td></tr>"
        )
    st.markdown(
        "<div style='background:var(--secondary-background-color); border:1px solid rgba(128,128,128,0.15); "
        "border-radius:12px; padding:14px 18px; margin:4px 0 12px;'>"
        "<div style='font-size:12px; font-weight:600; margin-bottom:8px; opacity:0.8;'>Compound Degradation Matrix (zero-fuel)</div>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='font-size:11px; opacity:0.55; text-transform:uppercase; text-align:left;'>"
        "<th style='padding:4px 10px;'>Compound</th><th style='padding:4px 10px;'>Base pace</th>"
        "<th style='padding:4px 10px;'>Linear deg</th><th style='padding:4px 10px;'>Quad term</th>"
        "<th style='padding:4px 10px;'>Cliff age</th><th style='padding:4px 10px;'>Stints</th>"
        "<th style='padding:4px 10px;'>Source</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>",
        unsafe_allow_html=True,
    )
    deg_fig = build_deg_matrix_fig(data["models"], max_age=min(total_laps, 50))
    if deg_fig is not None:
        st.plotly_chart(deg_fig, width="stretch", key=f"strat_deg_{sess_k}", config={"displayModeBar": False})

    # Multi-strategy timeline.
    ref_name = next((n for n in data["sims"] if n.startswith(f"Optimal {best['stops']}-stop")), None)
    tl_fig = build_strategy_timeline_fig(data["sims"], reference=ref_name)
    if tl_fig is not None:
        st.plotly_chart(tl_fig, width="stretch", key=f"strat_tl_{sess_k}_{driver}")

    # Re-optimisation.
    ro = data.get("reopt")
    if ro:
        rb = ro["best"]
        gain = ro.get("gain_vs_actual_s")
        gain_txt = (f"<b style='color:{'#00E676' if gain > 0 else '#FF5252'};'>{gain:+.1f} s</b> vs what {label} actually did"
                    if gain is not None else "")
        st.markdown(
            f"<div style='border-left:3px solid {colour}; padding:10px 14px; margin:8px 0 14px; "
            f"background:var(--secondary-background-color); border-radius:8px; font-size:13px;'>"
            f"<b>Re-optimised from lap {ro['lap']}</b> — on {ro['current_compound'].title()} aged "
            f"{ro['current_tyre_age']} laps: {_strategy_cmp_chips(rb['compounds'])} "
            f"· {rb['stops']} more stop(s) at {', '.join(f'L{p}' for p in rb['pit_laps']) or '— (run to the flag)'} "
            f"· windows {_fmt_windows(rb)}. {gain_txt}</div>",
            unsafe_allow_html=True,
        )

    # Ranked strategies.
    risk_col = {"Low": "#00E676", "Medium": "#FFB300", "High": "#FF5252"}
    trs = ""
    for i, plan in enumerate(opt["ranked"][:8], 1):
        r = plan["risk"]
        trs += (
            f"<tr style='background:{'rgba(128,128,128,0.06)' if i % 2 else 'transparent'};'>"
            f"<td style='padding:6px 10px;'>{i}</td>"
            f"<td style='padding:6px 10px;'>{_strategy_cmp_chips(plan['compounds'])}</td>"
            f"<td style='padding:6px 10px;'>{plan['stops']}</td>"
            f"<td style='padding:6px 10px;'>{', '.join(f'L{p}' for p in plan['pit_laps']) or '—'}</td>"
            f"<td style='padding:6px 10px;'>{_fmt_windows(plan)}</td>"
            f"<td style='padding:6px 10px; font-weight:600;'>{plan['delta_s']:+.2f} s</td>"
            f"<td style='padding:6px 10px; color:{risk_col[r['level']]}; font-weight:600;'>{r['score']} · {r['level']}</td></tr>"
        )
    st.markdown(
        "<div style='background:var(--secondary-background-color); border:1px solid rgba(128,128,128,0.15); "
        "border-radius:12px; padding:14px 18px; margin:4px 0 12px;'>"
        f"<div style='font-size:12px; font-weight:600; margin-bottom:8px; opacity:0.8;'>Strategy Ranking "
        f"(pit loss {pit_loss:.1f} s · {opt['n_candidates']:,} plans evaluated)</div>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='font-size:11px; opacity:0.55; text-transform:uppercase; text-align:left;'>"
        "<th style='padding:4px 10px;'>#</th><th style='padding:4px 10px;'>Plan</th><th style='padding:4px 10px;'>Stops</th>"
        "<th style='padding:4px 10px;'>Optimal pit laps</th><th style='padding:4px 10px;'>Window (±1 s)</th>"
        "<th style='padding:4px 10px;'>Race time Δ</th><th style='padding:4px 10px;'>Risk</th></tr></thead>"
        f"<tbody>{trs}</tbody></table></div>",
        unsafe_allow_html=True,
    )

    # Undercut vulnerability & rejoin position.
    uc = data.get("undercut") or []
    if uc:
        urows = ""
        for r in uc:
            ga = f"{r['gap_ahead_on_rejoin_s']:.1f} s" if r["gap_ahead_on_rejoin_s"] is not None else "—"
            gb = f"{r['gap_behind_on_rejoin_s']:.1f} s" if r["gap_behind_on_rejoin_s"] is not None else "—"
            flag = " *" if r["after_actual_stop"] else ""
            bold = "font-weight:700;" if r["is_plan_lap"] else ""
            urows += (
                f"<tr style='{bold}'><td style='padding:5px 10px;'>L{r['lap']}{flag}</td>"
                f"<td style='padding:5px 10px;'>P{r['running_pos']}</td>"
                f"<td style='padding:5px 10px;'>P{r['rejoin_pos']} ({r['positions_lost']:+d})</td>"
                f"<td style='padding:5px 10px;'>{ga} / {gb}</td>"
                f"<td style='padding:5px 10px;'>{r['rejoin_traffic']}</td>"
                f"<td style='padding:5px 10px;'>{r['undercut_gain_s']:.2f} s</td>"
                f"<td style='padding:5px 10px;'>{r['undercut_threats']}</td>"
                f"<td style='padding:5px 10px; color:{risk_col[r['risk_level']]}; font-weight:600;'>{r['risk']} · {r['risk_level']}</td></tr>"
            )
        note = ("<div style='font-size:11px; opacity:0.6; margin-top:6px;'>* after the driver's real stop — "
                "the timing already contains that stop, so read as indicative only.</div>"
                if any(r["after_actual_stop"] for r in uc) else "")
        st.markdown(
            "<div style='background:var(--secondary-background-color); border:1px solid rgba(128,128,128,0.15); "
            "border-radius:12px; padding:14px 18px; margin:4px 0 12px;'>"
            f"<div style='font-size:12px; font-weight:600; margin-bottom:8px; opacity:0.8;'>Undercut Vulnerability & "
            f"Rejoin Position — {label}, optimal first stop ±3 laps</div>"
            "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
            "<thead><tr style='font-size:11px; opacity:0.55; text-transform:uppercase; text-align:left;'>"
            "<th style='padding:4px 10px;'>Pit lap</th><th style='padding:4px 10px;'>Running</th>"
            "<th style='padding:4px 10px;'>Rejoin</th><th style='padding:4px 10px;'>Gap ahead / behind</th>"
            "<th style='padding:4px 10px;'>Traffic (±1 s)</th><th style='padding:4px 10px;'>Fresh-tyre gain (3 laps)</th>"
            "<th style='padding:4px 10px;'>Undercut threats</th><th style='padding:4px 10px;'>Risk</th></tr></thead>"
            f"<tbody>{urows}</tbody></table>{note}</div>",
            unsafe_allow_html=True,
        )


# ── Driver Driving Style DNA & Apex Aggression Spider Radar (#197) ───────────
# ── Review notes (#197) ──
# Renders the 6-axis polar spider radar, driving style archetype classification badges,
# and physical telemetry breakdown table (trail-braking depth, throttle ramp rate,
# steering/trajectory smoothness, redline shift exploitation, apex speed retention,
# and high-speed aerodynamic confidence).

def _render_driving_style_dna_section(
    sess_k: str,
    sess_obj,
    tel1: pd.DataFrame | None,
    tel2: pd.DataFrame | None,
    driver1: str,
    driver2: str | None = None,
    colour1: str = "#FF8700",
    colour2: str = "#00D2BE",
    compare: bool = False,
    fmt_func1=None,
    fmt_func2=None,
) -> None:
    """Render the Driver Driving Style DNA & Apex Aggression Spider Radar section."""
    if tel1 is None or tel1.empty:
        st.info("ℹ️ Telemetry is required to compute the Driver Driving Style DNA profile.")
        return

    st.markdown(
        "<div style='font-size:11px; opacity:0.6; margin:-6px 0 14px;'>"
        "Multi-dimensional driving style fingerprint extracted from high-frequency lap telemetry across six "
        "normalised (0–100) axes: Trail-Braking Modulation, Throttle Pick-Up Aggression, Steering/Trajectory Smoothness, "
        "Gear Shift RPM Exploitation, Apex Speed Commitment, and High-Speed Corner Aerodynamic Confidence.</div>",
        unsafe_allow_html=True,
    )

    corner_distances: list[float] | None = None
    if sess_obj is not None:
        try:
            c_info = sess_obj.get_circuit_info()
            if c_info is not None and hasattr(c_info, "corners") and c_info.corners is not None and "Distance" in c_info.corners.columns:
                corner_distances = c_info.corners["Distance"].dropna().astype(float).tolist()
        except Exception:
            corner_distances = None

    dna1 = _calculate_driving_style_dna(tel1, corner_distances)
    if not dna1:
        st.info("ℹ️ Insufficient telemetry channels to compute Driving Style DNA for this lap.")
        return

    dna2 = _calculate_driving_style_dna(tel2, corner_distances) if (compare and driver2 and tel2 is not None and not tel2.empty) else None

    label1 = fmt_func1(driver1) if callable(fmt_func1) else str(driver1)
    label2 = (
        fmt_func2(driver2)
        if (driver2 and callable(fmt_func2))
        else (fmt_func1(driver2) if (driver2 and callable(fmt_func1)) else str(driver2 or ""))
    )

    def _archetype_card_html(label: str, col: str, dna: dict) -> str:
        """HTML card with a driver's driving-style archetype, its description, overall DNA score and data sources."""
        arch = dna.get("archetype", "Balanced All-Rounder")
        desc = dna.get("archetype_description", "")
        overall = dna.get("overall_dna_score", 0.0)
        raw = dna.get("raw_metrics", {})
        steer_src = "Direct Steering Sensor" if raw.get("steering_source") == "steering" else "X/Y Yaw Trajectory"
        corners_n = raw.get("corners_analysed", 0)
        return (
            f"<div style='background:var(--secondary-background-color); border:1px solid rgba(128,128,128,0.18); "
            f"border-left:4px solid {col}; border-radius:12px; padding:14px 16px; margin-bottom:12px;'>"
            f"<div style='display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;'>"
            f"<div>"
            f"<span style='font-size:13px; font-weight:700; color:{col};'>{label}</span>"
            f"<span style='display:inline-block; margin-left:10px; padding:3px 10px; border-radius:999px; "
            f"font-size:11px; font-weight:700; letter-spacing:0.4px; background:{col}22; color:{col}; "
            f"border:1px solid {col}55;'>🧬 {arch}</span>"
            f"</div>"
            f"<div style='font-size:12px; font-family:monospace; font-weight:700;'>"
            f"DNA Index: <span style='color:{col}; font-size:15px;'>{overall:.1f}</span> / 100"
            f"</div>"
            f"</div>"
            f"<div style='font-size:12px; opacity:0.82; margin-top:6px;'>{desc}</div>"
            f"<div style='font-size:10px; opacity:0.55; margin-top:6px;'>"
            f"{corners_n} corner zones analysed · Smoothness channel: {steer_src}"
            f"</div>"
            f"</div>"
        )

    if dna2 and driver2:
        c_arch1, c_arch2 = st.columns(2)
        with c_arch1:
            st.markdown(_archetype_card_html(label1, colour1, dna1), unsafe_allow_html=True)
        with c_arch2:
            st.markdown(_archetype_card_html(label2, colour2, dna2), unsafe_allow_html=True)
    else:
        st.markdown(_archetype_card_html(label1, colour1, dna1), unsafe_allow_html=True)

    col_radar, col_table = st.columns([1.05, 1.15])
    with col_radar:
        fig = build_driving_style_dna_fig(
            dna1,
            dna2=dna2,
            driver1=driver1,
            driver2=driver2 if dna2 else None,
            colour1=colour1,
            colour2=colour2,
            fmt_func1=fmt_func1,
            fmt_func2=fmt_func2,
        )
        if fig is not None:
            st.plotly_chart(fig, width="stretch", key=f"dna_radar_{sess_k}_{driver1}_{driver2}", config={"displayModeBar": False})

    with col_table:
        r1 = dna1.get("raw_metrics", {})
        r2 = dna2.get("raw_metrics", {}) if dna2 else {}
        a1 = dna1.get("axes", {})
        a2 = dna2.get("axes", {}) if dna2 else {}

        def _raw_summary(axis_key: str, raw: dict) -> str:
            """Short text with the raw measurements behind one DNA axis (e.g. trail-brake depth and smoothness)."""
            if not raw:
                return "—"
            if axis_key == "trail_braking":
                return f"{raw.get('mean_trail_brake_dist_m', 0.0):.1f} m depth · {raw.get('decel_decay_smoothness', 0.0):.0f}% smooth"
            if axis_key == "throttle_aggression":
                return f"{raw.get('mean_throttle_ramp_pct_m', 0.0):.2f} %/m · +{raw.get('mean_init_throttle_dist_m', 0.0):.0f} m pick-up"
            if axis_key == "steering_smoothness":
                return f"σ={raw.get('steering_vel_std', 0.0):.1f} °/s · {raw.get('micro_corrections', 0)} corr."
            if axis_key == "rpm_exploitation":
                return f"{raw.get('mean_upshift_rpm', 0.0):.0f} RPM · {raw.get('redline_upshift_pct', 0.0):.0f}% redline"
            if axis_key == "apex_commitment":
                return f"{raw.get('mean_apex_retention_pct', 0.0):.1f}% ret. · {raw.get('mean_apex_speed_kmh', 0.0):.0f} km/h"
            if axis_key == "aero_confidence":
                return f"{raw.get('high_speed_peak_lat_g', 0.0):.2f} G · {raw.get('high_speed_apex_kmh', 0.0):.0f} km/h"
            return "—"

        rows_html = ""
        for idx, (k, lbl) in enumerate(DNA_AXES):
            s1 = float(a1.get(k, 0.0))
            raw1_str = _raw_summary(k, r1)
            bg_row = "rgba(128,128,128,0.05)" if idx % 2 else "transparent"
            if dna2:
                s2 = float(a2.get(k, 0.0))
                raw2_str = _raw_summary(k, r2)
                delta = s1 - s2
                if abs(delta) < 1.0:
                    edge_html = "<span style='opacity:0.55;'>Even</span>"
                elif delta > 0:
                    edge_html = f"<span style='color:{colour1}; font-weight:700;'>{label1.split('·')[0].strip()} +{delta:.1f}</span>"
                else:
                    edge_html = f"<span style='color:{colour2}; font-weight:700;'>{label2.split('·')[0].strip()} +{abs(delta):.1f}</span>"
                rows_html += (
                    f"<tr style='background:{bg_row}; border-bottom:1px solid rgba(128,128,128,0.12);'>"
                    f"<td style='padding:8px 10px; font-weight:600;'>{lbl}</td>"
                    f"<td style='padding:8px 10px; text-align:center; font-family:monospace; font-weight:700; color:{colour1};'>{s1:.1f}</td>"
                    f"<td style='padding:8px 10px; font-size:11px; opacity:0.8;'>{raw1_str}</td>"
                    f"<td style='padding:8px 10px; text-align:center; font-family:monospace; font-weight:700; color:{colour2};'>{s2:.1f}</td>"
                    f"<td style='padding:8px 10px; font-size:11px; opacity:0.8;'>{raw2_str}</td>"
                    f"<td style='padding:8px 10px; text-align:center; font-size:11px;'>{edge_html}</td>"
                    f"</tr>"
                )
            else:
                rows_html += (
                    f"<tr style='background:{bg_row}; border-bottom:1px solid rgba(128,128,128,0.12);'>"
                    f"<td style='padding:8px 10px; font-weight:600;'>{lbl}</td>"
                    f"<td style='padding:8px 10px; text-align:center; font-family:monospace; font-weight:700; color:{colour1};'>{s1:.1f} / 100</td>"
                    f"<td style='padding:8px 10px; font-size:12px; opacity:0.85;'>{raw1_str}</td>"
                    f"</tr>"
                )

        if dna2:
            headers_html = (
                f"<th style='padding:8px 10px; text-align:left;'>DNA Axis</th>"
                f"<th style='padding:8px 10px; text-align:center;'>{label1.split('·')[0].strip()}</th>"
                f"<th style='padding:8px 10px; text-align:left;'>Telemetry Signature</th>"
                f"<th style='padding:8px 10px; text-align:center;'>{label2.split('·')[0].strip()}</th>"
                f"<th style='padding:8px 10px; text-align:left;'>Telemetry Signature</th>"
                f"<th style='padding:8px 10px; text-align:center;'>Trait Edge</th>"
            )
        else:
            headers_html = (
                "<th style='padding:8px 10px; text-align:left;'>DNA Axis</th>"
                "<th style='padding:8px 10px; text-align:center;'>Score (0–100)</th>"
                "<th style='padding:8px 10px; text-align:left;'>Physical Telemetry Signature</th>"
            )

        st.markdown(
            "<div style='background:var(--secondary-background-color); border:1px solid rgba(128,128,128,0.15); "
            "border-radius:12px; padding:14px 16px; margin-top:8px; overflow-x:auto;'>"
            "<div style='font-size:12px; font-weight:600; margin-bottom:8px; opacity:0.82;'>"
            "6-Axis Driving Style DNA & Physical Telemetry Breakdown</div>"
            "<table style='width:100%; border-collapse:collapse; font-size:12.5px;'>"
            "<thead><tr style='font-size:10px; opacity:0.6; text-transform:uppercase; letter-spacing:1px; "
            f"border-bottom:1px solid rgba(128,128,128,0.2);'>{headers_html}</tr></thead>"
            f"<tbody>{rows_html}</tbody></table></div>",
            unsafe_allow_html=True,
        )



# ── Corner Geometry & Minimum-Radius Apex Trajectory Curvature (#198) ────────
# ── Review notes (#198) ──
# Builds the radius-of-curvature racing line map, KPI cards, a per-corner apex
# table and, in Compare Mode, apex-delta callout cards for the corners where the
# two lines differ most. Compare Mode needs both laps on the same circuit, so it
# is skipped when Session 2 is a different Grand Prix.

def _render_corner_geometry_section(
    sess_k: str,
    sess_obj,
    lap1,
    lap2=None,
    driver1: str = "",
    driver2: str | None = None,
    colour1: str = "#FF8700",
    colour2: str = "#00D2BE",
    compare: bool = False,
    same_circuit: bool = True,
    fmt_func1=None,
    fmt_func2=None,
) -> None:
    """Render the Corner Geometry & Minimum-Radius Apex Trajectory Curvature section."""
    st.markdown(
        "<div style='font-size:11px; opacity:0.6; margin:-6px 0 14px;'>"
        "Instantaneous radius of curvature R = 1/κ computed from the car's X/Y position trace, "
        "κ = |ẋÿ − ẏẍ| / (ẋ² + ẏ²)<sup>3/2</sup>. The geometric apex is the tightest point of each "
        "corner, compared with the official corner marker. Early/late apex is measured along the lap.</div>",
        unsafe_allow_html=True,
    )
    if lap1 is None:
        st.info("ℹ️ Select a lap to analyse corner geometry.")
        return

    corners_df = None
    if sess_obj is not None:
        try:
            c_info = sess_obj.get_circuit_info()
            if c_info is not None and c_info.corners is not None and not c_info.corners.empty:
                corners_df = pd.DataFrame(c_info.corners[[c for c in ("X", "Y", "Number", "Letter") if c in c_info.corners.columns]])
        except Exception:
            corners_df = None

    def _geo(lap, drv, key):
        # Geometry for one lap: None if no X/Y, "synthetic" if the data source
        # only has an estimated trace, else the cached _build_corner_geometry result.
        try:
            lap_num = int(lap["LapNumber"])
        except Exception:
            lap_num = -1
        tel = _get_telemetry_for_map(lap, drv, key)
        if tel is None or tel.empty:
            return None
        if "Synthetic" in tel.columns and bool(tel["Synthetic"].any()):
            return "synthetic"
        cols = [c for c in ("X", "Y", "Speed", "Distance") if c in tel.columns]
        # plain DataFrame: st.cache_data cannot hash FastF1's Telemetry subclass
        return _build_corner_geometry_cached(key, drv, lap_num, pd.DataFrame(tel[cols]), corners_df)

    geo1 = _geo(lap1, driver1, sess_k)
    if geo1 == "synthetic":
        st.info("ℹ️ Real car position data is not available for this lap right now (the zero-auth data "
                "source fell back to an estimated trace), so corner geometry cannot be measured. "
                "Try again later or sign in with an F1 account.")
        return
    if not geo1 or not geo1["corners"]:
        st.info("ℹ️ Position (X/Y) data is not available for this lap, so corner geometry cannot be computed.")
        return

    # Driver 2 only when comparing laps on the same circuit (line deltas are
    # meaningless across tracks)
    show_cmp = bool(compare and driver2 and lap2 is not None and same_circuit)
    geo2 = _geo(lap2, driver2, f"{sess_k}_cmp") if show_cmp else None
    if geo2 == "synthetic":
        st.caption("Driver 2 has no real position data for this lap, so only Driver 1 is shown.")
        geo2 = None
    if compare and driver2 and lap2 is not None and not same_circuit:
        st.caption("Compare Mode line deltas need both laps on the same circuit, so only Driver 1 is shown.")

    label1 = fmt_func1(driver1) if callable(fmt_func1) else str(driver1)
    label2 = ""
    if driver2:
        label2 = fmt_func2(driver2) if callable(fmt_func2) else (fmt_func1(driver2) if callable(fmt_func1) else str(driver2))
    short1, short2 = label1.split("·")[0].strip(), label2.split("·")[0].strip()

    summ = geo1["summary"]
    k1, k2, k3 = st.columns(3)
    k1.metric("Corners analysed", summ["corners_analysed"],
              help="Matched to official corner markers" if summ["marker_source"] == "circuit" else "Detected from the radius profile")
    if summ["tightest_radius_m"] is not None:
        k2.metric("Tightest corner", f"{summ['tightest_corner']} · {summ['tightest_radius_m']:.0f} m")
    if summ["mean_apex_offset_m"] is not None:
        k3.metric("Mean apex-to-marker offset", f"{summ['mean_apex_offset_m']:.1f} m",
                  help="Distance between the geometric apex and the official corner marker. "
                       "Markers sit near the racing line, so read this relatively.")

    fig = build_corner_geometry_fig(geo1, geo2, short1, short2 or None, colour1, colour2)
    if fig is not None:
        st.plotly_chart(fig, width="stretch", key=f"corner_geom_{sess_k}_{driver1}_{driver2}",
                        config={"displayModeBar": False})

    # per-corner line deltas keyed by corner label, plus Driver 2's own corners
    cmp_rows = {r["corner"]: r for r in _compare_corner_lines(geo1, geo2)} if geo2 else {}
    by2 = {c["corner"]: c for c in geo2["corners"]} if geo2 else {}

    # callout cards: the three corners where the two apexes are furthest apart
    if cmp_rows:
        top = sorted(cmp_rows.values(), key=lambda r: r["apex_distance_m"], reverse=True)[:3]
        cols = st.columns(len(top))
        for col, r in zip(cols, top):
            inside = r["apex_lateral_m"]
            who = short2 if inside > 0 else short1
            who_col = colour2 if inside > 0 else colour1
            col.markdown(
                "<div style='background:var(--secondary-background-color); border:1px solid rgba(128,128,128,0.18); "
                "border-radius:12px; padding:12px 14px; margin-bottom:10px;'>"
                f"<div style='font-size:11px; opacity:0.6; text-transform:uppercase; letter-spacing:1px;'>{r['corner']} · apex Δ</div>"
                f"<div style='font-size:22px; font-weight:800; font-family:monospace;'>{r['apex_distance_m']:.1f} m</div>"
                f"<div style='font-size:12px; opacity:0.85;'><span style='color:{who_col}; font-weight:700;'>{who}</span> "
                f"{abs(inside):.1f} m further inside at the apex · ΔR {r['radius_delta_m']:+.0f} m</div></div>",
                unsafe_allow_html=True,
            )

    def _shift_txt(c):
        # early / late apex text; within 5 m of the marker counts as "on marker"
        if c.get("apex_shift_m") is None:
            return "—"
        sh = c["apex_shift_m"]
        if abs(sh) < 5:
            return "on marker"
        return f"{abs(sh):.0f} m {'late' if sh > 0 else 'early'}"

    th = "padding:8px 10px; text-align:{a};"
    td = "padding:7px 10px; text-align:{a};"
    if cmp_rows:
        headers = ["Corner", "Dir", f"{short1} R min", f"{short1} apex", f"{short2} R min", f"{short2} apex",
                   "Apex Δ", "Entry / Apex / Exit inside Δ"]
    else:
        headers = ["Corner", "Dir", "R min", "Apex speed", "Apex vs marker", "Marker offset"]
    head_html = "".join(f"<th style='{th.format(a='left' if i < 2 else 'center')}'>{h}</th>" for i, h in enumerate(headers))

    # Per-corner table. Compare Mode shows both drivers side by side and only
    # corners both laps have; single mode shows speed and marker offset.
    rows_html = ""
    for i, c in enumerate(geo1["corners"]):
        bg = "rgba(128,128,128,0.05)" if i % 2 else "transparent"
        spd = f"{c['apex_speed_kmh']:.0f} km/h" if c.get("apex_speed_kmh") is not None else "—"
        cells = [c["corner"] + (" ⚠" if c.get("low_confidence") else ""),
                 "Left" if c["direction"] == "L" else "Right"]
        if cmp_rows:
            r = cmp_rows.get(c["corner"])
            c2 = by2.get(c["corner"])
            if r is None or c2 is None:
                continue
            cells += [f"{c['min_radius_m']:.0f} m", _shift_txt(c), f"{c2['min_radius_m']:.0f} m", _shift_txt(c2),
                      f"{r['apex_distance_m']:.1f} m",
                      f"{r['entry_lateral_m']:+.1f} / {r['apex_lateral_m']:+.1f} / {r['exit_lateral_m']:+.1f} m"]
        else:
            off = f"{c['apex_offset_m']:.1f} m" if c.get("apex_offset_m") is not None else "—"
            cells += [f"{c['min_radius_m']:.0f} m", spd, _shift_txt(c), off]
        rows_html += (f"<tr style='background:{bg}; border-bottom:1px solid rgba(128,128,128,0.12);'>"
                      + "".join(f"<td style='{td.format(a='left' if j < 2 else 'center')}'>{v}</td>" for j, v in enumerate(cells))
                      + "</tr>")

    note = (f"<div style='font-size:10px; opacity:0.55; margin-top:8px;'>Inside Δ: lateral gap between the lines, "
            f"positive = {short2} is further to the inside of the corner. Measured 60 m before the apex, "
            "the apex, and 60 m after.</div>") if cmp_rows else ""
    if summ.get("low_confidence_corners"):
        note += ("<div style='font-size:10px; opacity:0.55; margin-top:4px;'>⚠ Low confidence: the radius implies "
                 "more cornering load than an F1 car can pull, so the ~4 Hz position data could not resolve this "
                 "fast direction change. Treat its radius as a lower bound.</div>")
    st.markdown(
        "<div style='background:var(--secondary-background-color); border:1px solid rgba(128,128,128,0.15); "
        "border-radius:12px; padding:14px 16px; margin-top:8px; overflow-x:auto;'>"
        "<div style='font-size:12px; font-weight:600; margin-bottom:8px; opacity:0.82;'>Per-Corner Apex Geometry</div>"
        "<table style='width:100%; border-collapse:collapse; font-size:12.5px;'>"
        "<thead><tr style='font-size:10px; opacity:0.6; text-transform:uppercase; letter-spacing:1px; "
        f"border-bottom:1px solid rgba(128,128,128,0.2);'>{head_html}</tr></thead>"
        f"<tbody>{rows_html}</tbody></table>{note}</div>",
        unsafe_allow_html=True,
    )



def _render_microsector_section(
    sess_k: str,
    sess_obj,
    lap1,
    lap2,
    tel1,
    tel2,
    driver1: str = "",
    driver2: str | None = None,
    colour1: str = "#FF8700",
    colour2: str = "#00D2BE",
    same_circuit: bool = True,
    fmt_func1=None,
    fmt_func2=None,
) -> None:
    """Render the Micro-Sector Speed Delta & Dominance Streamgraph section (#199)."""
    st.markdown(
        "<div style='font-size:11px; opacity:0.6; margin:-6px 0 14px;'>"
        "Both laps on one distance axis. Top: speed difference at every metre. Middle: running gap. "
        "Bottom: time gained in each 50 m micro-sector — the driver who crossed it faster wins those metres. "
        "Grey bands are corner zones, green bands DRS zones.</div>",
        unsafe_allow_html=True,
    )
    # Guards, in order: need two laps with telemetry, on the same circuit, and
    # real (not estimated) car data.
    if not driver2 or lap2 is None or tel1 is None or tel2 is None:
        st.info("ℹ️ Turn on Compare Mode and pick a second driver to see the micro-sector comparison.")
        return
    if not same_circuit:
        st.info("ℹ️ Micro-sector deltas need both laps on the same circuit.")
        return
    if any("Synthetic" in t.columns and bool(t["Synthetic"].any()) for t in (tel1, tel2)):
        st.info("ℹ️ Real telemetry is not available for one of these laps right now (the zero-auth data "
                "source fell back to an estimated trace), so a metre-by-metre comparison would be misleading. "
                "Try again after the live session ends.")
        return

    # Official corner markers (number, letter, distance along the lap) label the
    # corner zones; without them the data layer falls back to throttle.
    corners_df = None
    if sess_obj is not None:
        try:
            c_info = sess_obj.get_circuit_info()
            if c_info is not None and c_info.corners is not None and not c_info.corners.empty:
                corners_df = pd.DataFrame(c_info.corners[[c for c in ("Number", "Letter", "Distance") if c in c_info.corners.columns]])
        except Exception:
            corners_df = None

    def _sec(lap, col):
        # a lap's timedelta field (LapTime, Sector1Time, ...) as seconds, or None
        try:
            v = lap[col]
            return float(v.total_seconds()) if pd.notna(v) else None
        except Exception:
            return None

    # Only the channels the analysis uses, as plain DataFrames: st.cache_data
    # cannot hash FastF1's Telemetry subclass. The key names the cache entry.
    cols = ["Distance", "Time", "Speed", "nGear", "Throttle", "DRS"]
    t1 = pd.DataFrame(tel1[[c for c in cols if c in tel1.columns]])
    t2 = pd.DataFrame(tel2[[c for c in cols if c in tel2.columns]])
    try:
        key = f"{sess_k}_{driver1}_{int(lap1['LapNumber'])}_{driver2}_{int(lap2['LapNumber'])}"
    except Exception:
        key = f"{sess_k}_{driver1}_{driver2}"
    # Sector times of both laps align distances at the sector lines; lap times
    # anchor the trace ends so the gaps match official timing.
    md = _build_microsector_delta_cached(key, t1, t2, corners_df,
                                         (_sec(lap1, "Sector1Time"), _sec(lap1, "Sector2Time"),
                                          _sec(lap2, "Sector1Time"), _sec(lap2, "Sector2Time")),
                                         (_sec(lap1, "LapTime"), _sec(lap2, "LapTime")))
    if not md:
        st.info("ℹ️ Distance-aligned speed data is not available for both laps, so micro-sectors cannot be computed.")
        return

    label1 = fmt_func1(driver1) if callable(fmt_func1) else str(driver1)
    label2 = fmt_func2(driver2) if callable(fmt_func2) else (fmt_func1(driver2) if callable(fmt_func1) else str(driver2))
    # short names ("VER" from "VER · 1 · Max Verstappen"); a driver compared with
    # themselves (session compare) gets (1)/(2) so the legend stays readable
    short1, short2 = label1.split("·")[0].strip(), label2.split("·")[0].strip()
    if short1 == short2:
        short1, short2 = f"{short1} (1)", f"{short2} (2)"
    summ = md["summary"]

    # Plain HTML cards: st.metric deltas render as unreadable pills under the app theme.
    def _kpi(title, value, sub, sub_col=None):
        sc = f"color:{sub_col}; font-weight:700;" if sub_col else "opacity:0.7;"
        return ("<div style='background:var(--secondary-background-color); border:1px solid rgba(128,128,128,0.18); "
                "border-radius:12px; padding:12px 14px; margin-bottom:12px;'>"
                f"<div style='font-size:11px; opacity:0.6; text-transform:uppercase; letter-spacing:1px;'>{title}</div>"
                f"<div style='font-size:24px; font-weight:800; font-family:monospace; margin:2px 0;'>{value}</div>"
                f"<div style='font-size:12px; {sc}'>{sub}</div></div>")

    # KPI row: lap gap, metres won by each driver, and the largest single-bin
    # swing for either driver.
    gap = summ["final_delta_ms"]
    lead, lead_col = (short1, colour1) if gap >= 0 else (short2, colour2)
    b1, b2 = summ["biggest_gain1"], summ["biggest_gain2"]
    best = max([b for b in (b1, b2) if b], key=lambda b: abs(b["gain_ms"]), default=None)
    cards_html = [
        _kpi("Lap gap", f"{abs(gap) / 1000:.3f} s", f"{lead} faster", lead_col),
        _kpi(f"{short1} dominates", f"{summ['metres1']:,.0f} m", f"{summ['pct1']:.0f}% of the lap", colour1),
        _kpi(f"{short2} dominates", f"{summ['metres2']:,.0f} m", f"{summ['pct2']:.0f}% of the lap", colour2),
    ]
    if best:
        who, wcol = (short1, colour1) if best["gain_ms"] > 0 else (short2, colour2)
        where = best["label"] or f"{best['start']:.0f}–{best['end']:.0f} m"
        cards_html.append(_kpi("Biggest 50 m swing", f"{abs(best['gain_ms']):.0f} ms", f"{who} · {where}", wcol))
    for col, html in zip(st.columns(len(cards_html)), cards_html):
        col.markdown(html, unsafe_allow_html=True)

    fig = build_microsector_streamgraph_fig(md, short1, short2, colour1, colour2)
    if fig is not None:
        st.plotly_chart(fig, width="stretch", key=f"microsector_{key}", config={"displayModeBar": False})

    # One card per sector: net time gained, the winner, and a split bar showing
    # the share of the sector each driver won (grey = even bins).
    cards = st.columns(3)
    for col, sec in zip(cards, md["sectors"]):
        span = max(sec["end"] - sec["start"], 1.0)
        p1, pe = 100 * sec["metres1"] / span, 100 * sec["metres_even"] / span
        p2 = max(0.0, 100.0 - p1 - pe)
        g = sec["gain_ms"]
        winner, wcol = (short1, colour1) if g > 0 else (short2, colour2)
        col.markdown(
            "<div style='background:var(--secondary-background-color); border:1px solid rgba(128,128,128,0.18); "
            "border-radius:12px; padding:12px 14px; margin-bottom:10px;'>"
            f"<div style='font-size:11px; opacity:0.6; text-transform:uppercase; letter-spacing:1px;'>"
            f"{sec['sector']} · {sec['start']:.0f}–{sec['end']:.0f} m</div>"
            f"<div style='font-size:20px; font-weight:800; font-family:monospace;'>{abs(g):.0f} ms "
            f"<b style='font-size:12px; color:{wcol};'>{winner}</b></div>"
            "<div style='display:flex; height:8px; border-radius:4px; overflow:hidden; margin:8px 0 6px;'>"
            f"<div style='width:{p1:.1f}%; background:{colour1};'></div>"
            f"<div style='width:{pe:.1f}%; background:rgba(150,150,150,0.5);'></div>"
            f"<div style='width:{p2:.1f}%; background:{colour2};'></div></div>"
            f"<div style='font-size:11.5px; opacity:0.85; display:flex; justify-content:space-between;'>"
            f"<span><b style='color:{colour1};'>{short1}</b> {sec['metres1']:.0f} m</span>"
            f"<span><b style='color:{colour2};'>{short2}</b> {sec['metres2']:.0f} m</span></div></div>",
            unsafe_allow_html=True,
        )
    st.caption(
        f"{summ['n_bins']} micro-sectors of 50 m. Sector boundaries come from {short1}'s sector times. "
        f"{short2}'s distance is aligned to {short1}'s at the sector lines (lap length {summ['lap_length_m']:,.0f} m) so corners line up. "
        "Bins within 1 ms count as even."
    )


# CHANGE (#200): Race / Sprint standing-start launch KPI cards, 3-panel chart, and Lap 1 leaderboard.
def _render_launch_analysis_section(
    sess_k: str,
    session_obj,
    laps_df: pd.DataFrame | None,
    session_type: str,
    driver1: str,
    driver2: str | None = None,
    colour1: str = "#FF8700",
    colour2: str = "#00D2BE",
    compare: bool = False,
    fmt_func1=None,
    fmt_func2=None,
    session_obj2=None,
    laps_df2: pd.DataFrame | None = None,
    sess_k2: str | None = None,
):
    """Render Start Line Reaction Time & Launch Telemetry Acceleration Analyzer (#200, Race / Sprint only)."""
    # Practice and Qualifying have no standing start; gate on both short codes and full session names.
    if str(session_type).strip() not in ("R", "S", "Race", "Sprint"):
        return

    st.markdown(
        "<div class='section-title'>🚦 Start Line Reaction Time & Launch Telemetry Acceleration Analyzer</div>",
        unsafe_allow_html=True,
    )

    if laps_df is None or (hasattr(laps_df, "empty") and laps_df.empty):
        st.info("ℹ️ Lap 1 standing-start telemetry is not available for this session.")
        return

    plain_laps1 = pd.DataFrame(laps_df)
    same_sess_compare = bool(compare and driver2 and session_obj2 is None)
    data = _build_launch_analysis_data(
        sess_k,
        plain_laps1,
        _sess_obj=session_obj,
        driver1=driver1,
        driver2=driver2 if same_sess_compare else None,
        compare=same_sess_compare,
    )
    if not data:
        st.info("ℹ️ Standing-start launch telemetry is not available for this session (e.g. rolling start or historical summary-only data).")
        return

    l1 = data.get("driver1_launch")
    l2 = data.get("driver2_launch")

    # Support cross-session comparison when Session 2 is also a Race/Sprint
    if compare and driver2 and session_obj2 is not None and l2 is None:
        try:
            plain_laps2 = pd.DataFrame(laps_df2) if laps_df2 is not None else plain_laps1
            data2 = _build_launch_analysis_data(
                sess_k2 or f"{sess_k}_s2",
                plain_laps2,
                _sess_obj=session_obj2,
                driver1=driver2,
                driver2=None,
                compare=False,
            )
            if data2:
                l2 = data2.get("driver1_launch")
        except Exception:
            l2 = None

    label1 = fmt_func1(driver1) if callable(fmt_func1) else str(driver1)
    label2 = (
        (fmt_func2(driver2) if callable(fmt_func2) else (fmt_func1(driver2) if callable(fmt_func1) else str(driver2)))
        if (compare and driver2)
        else ""
    )
    short1 = label1.split("·")[0].strip() if "·" in label1 else str(driver1)
    short2 = label2.split("·")[0].strip() if (label2 and "·" in label2) else (str(driver2) if driver2 else "")
    if compare and short1 == short2 and short2:
        short1, short2 = f"{short1} (1)", f"{short2} (2)"

    eff_col2 = "#9AA0A6" if (compare and str(colour1).strip().lower() == str(colour2).strip().lower()) else colour2

    def _card_html(title: str, val: str, sub: str, accent: str = colour1) -> str:
        return (
            f"<div class='metric-card' style='border-top: 3px solid {accent}; padding: 12px 14px;'>"
            f"<div class='metric-label'>{title}</div>"
            f"<div class='metric-value' style='font-size: 21px;'>{val}</div>"
            f"<div class='metric-sub'>{sub}</div>"
            f"</div>"
        )

    # 1. KPI Metric Cards for Driver 1 (with head-to-head deltas when l2 is present)
    if l1 is not None:
        c1, c2, c3, c4, c5 = st.columns(5)

        rt1 = l1.get("reaction_time_ms")
        rt_val = f"{rt1:.0f} ms" if rt1 is not None else "N/A"
        if l2 and rt1 is not None and l2.get("reaction_time_ms") is not None:
            rt_diff = rt1 - l2["reaction_time_ms"]
            rt_col = "#00d2be" if rt_diff <= 0 else "#ff4b4b"
            rt_sub = f"<span style='color:{rt_col}; font-weight:700;'>{rt_diff:+.0f} ms vs {short2}</span> · {l1.get('pre_launch_rpm', 0):.0f} RPM"
        else:
            rt_sub = f"Pre-launch: {l1.get('pre_launch_rpm', 0):.0f} RPM"
        c1.markdown(_card_html(f"Reaction Time ({short1})", rt_val, rt_sub, colour1), unsafe_allow_html=True)

        t100 = l1.get("t_0_100_s")
        d100 = l1.get("d_0_100_m")
        t100_val = f"{t100:.2f} s" if t100 is not None else "N/A"
        if l2 and t100 is not None and l2.get("t_0_100_s") is not None:
            d_t100 = t100 - l2["t_0_100_s"]
            col_100 = "#00d2be" if d_t100 <= 0 else "#ff4b4b"
            t100_sub = f"<span style='color:{col_100}; font-weight:700;'>{d_t100:+.2f} s vs {short2}</span> · {d100 or 0:.1f} m"
        else:
            t100_sub = f"Dist: {d100:.1f} m · Mean {l1.get('mean_0_100_g', 0):.2f} G" if d100 is not None else "Initial traction phase"
        c2.markdown(_card_html("0 → 100 km/h Launch", t100_val, t100_sub, colour1), unsafe_allow_html=True)

        t200 = l1.get("t_0_200_s")
        d200 = l1.get("d_0_200_m")
        t200_val = f"{t200:.2f} s" if t200 is not None else "N/A"
        if l2 and t200 is not None and l2.get("t_0_200_s") is not None:
            d_t200 = t200 - l2["t_0_200_s"]
            col_200 = "#00d2be" if d_t200 <= 0 else "#ff4b4b"
            t200_sub = f"<span style='color:{col_200}; font-weight:700;'>{d_t200:+.2f} s vs {short2}</span> · {d200 or 0:.1f} m"
        else:
            s_100_200 = f" · 100–200: {l1['t_100_200_s']:.2f} s" if l1.get("t_100_200_s") is not None else ""
            t200_sub = f"Dist: {d200:.1f} m{s_100_200}" if d200 is not None else "Reached T1 before 200 km/h"
        c3.markdown(_card_html("0 → 200 km/h Pull", t200_val, t200_sub, colour1), unsafe_allow_html=True)

        teff = l1.get("traction_efficiency_pct", 0.0)
        teff_val = f"{teff:.1f}%"
        teff_sub = (
            f"Bite Thr: {l1.get('bite_point_throttle_pct', 0):.0f}% · "
            f"RPM Drop: -{l1.get('rpm_drop', 0):.0f} · Peak {l1.get('peak_accel_g', 0):.2f} G"
        )
        c4.markdown(_card_html("Traction & Clutch Bite", teff_val, teff_sub, colour1), unsafe_allow_html=True)

        pg = l1.get("positions_gained")
        gp_p = l1.get("grid_position")
        l1_p = l1.get("lap1_position")
        if pg is not None:
            pg_val = f"+{pg} Pos" if pg > 0 else (f"{pg} Pos" if pg < 0 else f"0 (Held P{l1_p})")
        elif l1_p is not None:
            pg_val = f"L1 P{l1_p}"
        else:
            pg_val = f"{l1.get('t1_peak_speed_kmh', 0):.0f} km/h"
        pos_str = f"Grid P{gp_p} → L1 P{l1_p} · " if (gp_p is not None and l1_p is not None) else ""
        t1_sub = f"{pos_str}T1 Brake: {l1.get('t1_brake_dist_m', 0):.0f} m ({l1.get('t1_peak_speed_kmh', 0):.0f} km/h)"
        c5.markdown(_card_html("Lap 1 Gain & T1 Brake", pg_val, t1_sub, colour1), unsafe_allow_html=True)

    # 2. Head-to-Head Launch Comparison Callout Banner
    #    Sign convention: (Driver 2 metric - Driver 1 metric) >= 0 means Driver 1 was quicker.
    if compare and l1 is not None and l2 is not None:
        bullets = []
        if l1.get("reaction_time_ms") is not None and l2.get("reaction_time_ms") is not None:
            rt_gap = l2["reaction_time_ms"] - l1["reaction_time_ms"]
            w_rt = short1 if rt_gap >= 0 else short2
            w_col = colour1 if rt_gap >= 0 else eff_col2
            bullets.append(
                f"<b>Reaction off the line:</b> <span style='color:{w_col}; font-weight:700;'>{w_rt}</span> "
                f"reacted <b>{abs(rt_gap):.0f} ms</b> quicker ({l1['reaction_time_ms']:.0f} ms vs {l2['reaction_time_ms']:.0f} ms)"
            )
        if l1.get("t_0_100_s") is not None and l2.get("t_0_100_s") is not None:
            g100 = l2["t_0_100_s"] - l1["t_0_100_s"]
            w100 = short1 if g100 >= 0 else short2
            wcol100 = colour1 if g100 >= 0 else eff_col2
            bullets.append(
                f"<b>0–100 km/h traction phase:</b> <span style='color:{wcol100}; font-weight:700;'>{w100}</span> "
                f"by <b>{abs(g100):.2f} s</b> ({l1['t_0_100_s']:.2f} s vs {l2['t_0_100_s']:.2f} s)"
            )
        if l1.get("t_0_200_s") is not None and l2.get("t_0_200_s") is not None:
            g200 = l2["t_0_200_s"] - l1["t_0_200_s"]
            w200 = short1 if g200 >= 0 else short2
            wcol200 = colour1 if g200 >= 0 else eff_col2
            bullets.append(
                f"<b>0–200 km/h acceleration:</b> <span style='color:{wcol200}; font-weight:700;'>{w200}</span> "
                f"by <b>{abs(g200):.2f} s</b> ({l1['t_0_200_s']:.2f} s vs {l2['t_0_200_s']:.2f} s)"
            )
        if bullets:
            st.markdown(
                "<div style='background:var(--secondary-background-color); border-left:4px solid "
                f"{colour1}; border-radius:8px; padding:10px 14px; margin:8px 0 12px; font-size:13px;'>"
                + " &nbsp;·&nbsp; ".join(bullets)
                + "</div>",
                unsafe_allow_html=True,
            )

    # 3. Interactive 3-Subplot Launch Telemetry Chart
    if l1 is not None:
        fig = build_launch_analysis_fig(
            l1,
            l2 if (compare and l2 is not None) else None,
            driver1=short1,
            driver2=short2 if (compare and l2 is not None) else None,
            colour1=colour1,
            colour2=eff_col2,
        )
        if fig is not None:
            st.plotly_chart(
                fig,
                width="stretch",
                key=f"launch_analysis_fig_{sess_k}_{driver1}_{driver2 if compare else 'single'}",
                config={"displayModeBar": False},
            )
    else:
        st.info(f"ℹ️ High-frequency Lap 1 launch telemetry is not available for {label1}; showing Opening-Lap Grid Leaderboard below.")

    # 4. Field-Wide Standing Start & Opening-Lap Leaderboard Table
    lb_rows = data.get("leaderboard") or []
    if lb_rows:
        summ = data.get("summary") or {}
        caption_parts = []
        if summ.get("best_rt_driver") and summ.get("best_rt_ms") is not None:
            b_rt_lbl = fmt_func1(summ["best_rt_driver"]) if callable(fmt_func1) else summ["best_rt_driver"]
            caption_parts.append(f"⚡ Fastest Reaction: **{b_rt_lbl}** ({summ['best_rt_ms']:.0f} ms)")
        if summ.get("best_0_100_driver") and summ.get("best_0_100_s") is not None:
            b_100_lbl = fmt_func1(summ["best_0_100_driver"]) if callable(fmt_func1) else summ["best_0_100_driver"]
            caption_parts.append(f"🚀 Fastest 0–100 km/h: **{b_100_lbl}** ({summ['best_0_100_s']:.2f} s)")
        if summ.get("best_0_200_driver") and summ.get("best_0_200_s") is not None:
            b_200_lbl = fmt_func1(summ["best_0_200_driver"]) if callable(fmt_func1) else summ["best_0_200_driver"]
            caption_parts.append(f"🏁 Fastest 0–200 km/h: **{b_200_lbl}** ({summ['best_0_200_s']:.2f} s)")
        if summ.get("biggest_gainer_driver") and summ.get("biggest_gain_pos", 0) > 0:
            b_gain_lbl = fmt_func1(summ["biggest_gainer_driver"]) if callable(fmt_func1) else summ["biggest_gainer_driver"]
            caption_parts.append(f"📈 Top Lap 1 Mover: **{b_gain_lbl}** (+{summ['biggest_gain_pos']} pos)")
        if caption_parts:
            st.caption("  ·  ".join(caption_parts))

        with st.expander("📋 Standing Start & Lap 1 Acceleration Leaderboard (Full Grid)", expanded=True):
            rows_html = ""
            for r in lb_rows:
                drv_code = r["driver"]
                drv_display = fmt_func1(drv_code) if callable(fmt_func1) else drv_code
                is_d1 = (drv_code == driver1)
                # Only highlight Driver 2 in Session 1's grid table when comparing within the same session
                is_d2 = bool(compare and driver2 and session_obj2 is None and drv_code == driver2)
                accent = colour1 if is_d1 else (eff_col2 if is_d2 else "transparent")
                row_bg = f"{accent}1a" if (is_d1 or is_d2) else "transparent"
                border_l = f"border-left: 3px solid {accent};" if (is_d1 or is_d2) else "border-left: 3px solid transparent;"

                l1_p_str = f"P{r['lap1_pos']}" if r.get("lap1_pos") is not None else "—"
                gp_str = f"P{r['grid_pos']}" if r.get("grid_pos") is not None else "—"
                p_delta = r.get("pos_delta")
                if p_delta is not None:
                    if p_delta > 0:
                        delta_html = f"<span style='color:#00d2be; font-weight:700;'>▲ +{p_delta}</span>"
                    elif p_delta < 0:
                        delta_html = f"<span style='color:#ff4b4b; font-weight:700;'>▼ {p_delta}</span>"
                    else:
                        delta_html = "<span style='opacity:0.6;'>— 0</span>"
                else:
                    delta_html = "<span style='opacity:0.5;'>—</span>"

                cmp_name = str(r.get("compound") or "UNKNOWN").upper()
                cmp_pal = COMPOUND_COLOURS.get(cmp_name, COMPOUND_COLOURS["UNKNOWN"])
                cmp_col = cmp_pal["fill"]
                cmp_txt = cmp_pal["text"]
                cmp_short = cmp_pal.get("letter") or "—"
                tyre_html = (
                    f"<span style='display:inline-block; width:18px; height:18px; line-height:18px; "
                    f"border-radius:50%; background:{cmp_col}; color:{cmp_txt}; font-weight:800; font-size:10px; "
                    f"text-align:center;'>{cmp_short}</span>"
                )

                rt_str = f"{r['reaction_time_ms']:.0f} ms" if r.get("reaction_time_ms") is not None else "—"
                t100_str = (
                    f"{r['t_0_100_s']:.2f} s <span style='opacity:0.6; font-size:11px;'>({r['d_0_100_m']:.0f}m)</span>"
                    if (r.get("t_0_100_s") is not None and r.get("d_0_100_m") is not None)
                    else "—"
                )
                t200_str = (
                    f"{r['t_0_200_s']:.2f} s <span style='opacity:0.6; font-size:11px;'>({r['d_0_200_m']:.0f}m)</span>"
                    if (r.get("t_0_200_s") is not None and r.get("d_0_200_m") is not None)
                    else "—"
                )
                bite_str = (
                    f"{r['bite_point_throttle_pct']:.0f}% / -{r['rpm_drop']:.0f}"
                    if (r.get("bite_point_throttle_pct") is not None and r.get("rpm_drop") is not None)
                    else "—"
                )
                teff_str = f"{r['traction_efficiency_pct']:.1f}%" if r.get("traction_efficiency_pct") is not None else "—"
                t1b_str = (
                    f"{r['t1_brake_dist_m']:.0f} m ({r['t1_peak_speed_kmh']:.0f} km/h)"
                    if (r.get("t1_brake_dist_m") is not None and r.get("t1_peak_speed_kmh") is not None)
                    else "—"
                )
                if r.get("lap1_time_s") is not None:
                    gap_s = r.get("gap_l1_s")
                    gap_txt = "Leader" if (gap_s is not None and gap_s <= 0.001) else (f"+{gap_s:.2f}s" if gap_s is not None else "")
                    l1_time_str = f"{r['lap1_time_s']:.3f}s <span style='opacity:0.65; font-size:11px;'>({gap_txt})</span>"
                else:
                    l1_time_str = "—"

                rows_html += (
                    f"<tr style='background:{row_bg}; {border_l} border-bottom:1px solid rgba(128,128,128,0.12);'>"
                    f"<td style='padding:7px 8px; font-weight:700; font-family:monospace;'>{l1_p_str}</td>"
                    f"<td style='padding:7px 8px; font-weight:700;'>{drv_display}</td>"
                    f"<td style='padding:7px 8px; font-family:monospace;'>{gp_str}</td>"
                    f"<td style='padding:7px 8px; font-family:monospace;'>{delta_html}</td>"
                    f"<td style='padding:7px 8px; text-align:center;'>{tyre_html}</td>"
                    f"<td style='padding:7px 8px; font-family:monospace;'>{rt_str}</td>"
                    f"<td style='padding:7px 8px; font-family:monospace;'>{t100_str}</td>"
                    f"<td style='padding:7px 8px; font-family:monospace;'>{t200_str}</td>"
                    f"<td style='padding:7px 8px; font-family:monospace;'>{bite_str}</td>"
                    f"<td style='padding:7px 8px; font-family:monospace;'>{teff_str}</td>"
                    f"<td style='padding:7px 8px; font-family:monospace;'>{t1b_str}</td>"
                    f"<td style='padding:7px 8px; font-family:monospace;'>{l1_time_str}</td>"
                    "</tr>"
                )

            table_html = (
                "<div style='overflow-x:auto;'>"
                "<table style='width:100%; border-collapse:collapse; font-size:12.5px;'>"
                "<thead><tr style='border-bottom:2px solid rgba(128,128,128,0.25); text-transform:uppercase; font-size:10.5px; opacity:0.75; text-align:left;'>"
                "<th style='padding:7px 8px;'>L1 Pos</th>"
                "<th style='padding:7px 8px;'>Driver</th>"
                "<th style='padding:7px 8px;'>Grid</th>"
                "<th style='padding:7px 8px;'>Net +/-</th>"
                "<th style='padding:7px 8px; text-align:center;'>Tyre</th>"
                "<th style='padding:7px 8px;'>Reaction</th>"
                "<th style='padding:7px 8px;'>0–100 km/h</th>"
                "<th style='padding:7px 8px;'>0–200 km/h</th>"
                "<th style='padding:7px 8px;'>Bite Thr / RPM Drop</th>"
                "<th style='padding:7px 8px;'>Traction Eff.</th>"
                "<th style='padding:7px 8px;'>T1 Brake</th>"
                "<th style='padding:7px 8px;'>Lap 1 Time</th>"
                "</tr></thead>"
                f"<tbody>{rows_html}</tbody></table></div>"
            )
            st.markdown(table_html, unsafe_allow_html=True)



# CHANGE (#211): team radio timeline, filters and audio players.
RADIO_PAGE_SIZE = 8   # players per page; every player makes the browser open an audio file


def _render_team_radio_section(sess_k: str, sess_obj, laps_df: pd.DataFrame,
                               highlight_drivers: list, fmt_func=None) -> None:
    """Render radio clips on a lap axis beside SC / VSC / red flag starts, with a player per clip (#211)."""
    # 1. Load cached Team Radio clips and race-control flag events for this session
    ref = next((d for d in highlight_drivers if d), None)
    data = _load_team_radio(sess_k, sess_obj, laps_df, ref)
    clips, events = data["clips"], data["events"]
    if clips.empty:
        st.info("ℹ️ No team radio clips are available for this session. Clips start in 2023, many practice "
                "and qualifying sessions have none, and the feed can be closed while a session is live.")
        return

    # In-app guide (collapsed): what the timeline shows and its limits
    with st.expander("ℹ️ How to read this"):
        st.markdown(
            "- Each dot is a radio clip F1 broadcast, placed on the lap it was recorded and coloured by driver. "
            "Hover for the time; the number matches the player below.\n"
            "- Vertical lines mark Safety Car, VSC and red flag starts, so you can hear what teams said around them.\n"
            "- Players are shown 8 at a time; use **Clips page** to move through the rest.\n"
            "- Only broadcast clips exist (2023 onwards), and a clip recorded near the line can be one lap out."
        )

    # 2. Build driver multiselect + lap-range slider (defaults to selected drivers, or everyone if silent)
    fmt = fmt_func if callable(fmt_func) else str
    drivers = sorted(clips["Driver"].unique().tolist())
    picked = [d for d in highlight_drivers if d in drivers]
    col_d, col_l = st.columns([2, 1])
    with col_d:
        # The key includes the selection so changing Driver 1/2 resets the filter
        chosen = st.multiselect("Drivers", drivers, default=picked or drivers, format_func=fmt,
                                key=f"radio_drv_{sess_k}_{'_'.join(map(str, highlight_drivers))}",
                                help="Drivers whose clips appear on the timeline and in the players. "
                                     "Starts with the selected driver(s), or everyone if they have no clips.")
    lap_lo, lap_hi = int(clips["lap"].min()), int(clips["lap"].max())
    lap_range = (lap_lo, lap_hi)
    with col_l:
        if lap_lo < lap_hi:   # a slider needs two different ends
            lap_range = st.slider("Lap range", lap_lo, lap_hi, (lap_lo, lap_hi), key=f"radio_laps_{sess_k}",
                                  help="Only clips recorded on these laps (estimated from each clip's time stamp).")
    if highlight_drivers and not picked:
        st.caption("The selected driver has no clips in this session, so all drivers are shown.")

    # 3. Filter clips, number them sequentially to match the chart tooltips, and plot the timeline
    view = clips[clips["Driver"].isin(chosen) & clips["lap"].between(*lap_range)].reset_index(drop=True)
    if view.empty:
        st.info("ℹ️ No clips match these filters. Add a driver or widen the lap range.")
        return
    view["no"] = range(1, len(view) + 1)   # number shown on both the chart and the player

    colours = {d: driver_colour(sess_obj, d) for d in view["Driver"].unique()}
    fig = build_team_radio_fig(view, events, {d: fmt(d) for d in colours}, colours)
    st.plotly_chart(fig, width="stretch", key=f"team_radio_{sess_k}", config={"displayModeBar": False})

    # 4. Paginate audio players (8 per page) so browsers do not open dozens of MP3 streams at once
    page = 1
    n_pages = -(-len(view) // RADIO_PAGE_SIZE)   # integer ceiling division
    if n_pages > 1:
        page = st.selectbox("Clips page", range(1, n_pages + 1), key=f"radio_page_{sess_k}_{n_pages}",
                            format_func=lambda p: f"Clips {(p - 1) * RADIO_PAGE_SIZE + 1}–{min(p * RADIO_PAGE_SIZE, len(view))} of {len(view)}")
    cols = st.columns(2)
    for i, row in enumerate(view.iloc[(page - 1) * RADIO_PAGE_SIZE: page * RADIO_PAGE_SIZE].itertuples()):
        ctx = f" · <b>{row.context}</b>" if row.context else ""
        with cols[i % 2]:
            st.markdown(
                f"<div style='border-left:4px solid {colours[row.Driver]}; padding:2px 0 2px 10px; margin-top:6px;'>"
                f"<b>{row.no}. {fmt(row.Driver)}</b> · {row.label}"
                f"<div style='font-size:12px; opacity:0.75;'>{row.utc:%H:%M:%S} UTC{ctx}</div></div>",
                unsafe_allow_html=True,
            )
            st.audio(row.url, format="audio/mpeg")   # the browser streams it straight from F1's server
    note = f" Safety Car, VSC and red flag lines are placed on {fmt(ref)}'s laps." if ref and events else ""
    st.caption("Clips are the ones F1 chose to broadcast, not every message. Lap numbers are estimated from each "
               f"clip's time stamp and can be one lap out near the line.{note}")


# CHANGE (#212): official overtake map, corner hotspots, per-driver tally and cross-check.
def _render_overtakes_section(sess_k: str, sess_obj, laps_df: pd.DataFrame, session_type: str = "",
                              highlight_drivers: list | None = None, fmt_func=None) -> None:
    """Render OpenF1's official overtakes on the circuit map, by corner and by driver (Race / Sprint only)."""
    code = str(session_type).upper()
    if code not in {"R", "S", "RACE", "SPRINT"}:
        st.info("ℹ️ The official overtake log covers Races and Sprints only.")
        return
    fmt = fmt_func if callable(fmt_func) else str
    highlight = [d for d in (highlight_drivers or []) if d]

    # Reference lap for the circuit outline and distances: the session's fastest lap
    ref_tel, ref_id, corners_df = None, "none", None
    try:
        fl = sess_obj.laps.pick_fastest()
        ref_tel = pd.DataFrame(fl.get_telemetry())
        ref_id = f"{fl['Driver']}_{int(fl['LapNumber'])}"
    except Exception:
        ref_tel = None
    try:
        c = sess_obj.get_circuit_info().corners
        corners_df = pd.DataFrame(c) if c is not None else None
    except Exception:
        corners_df = None
    data = _load_overtakes(f"{sess_k}|{ref_id}", sess_obj, laps_df, ref_tel, corners_df)
    ot = data["overtakes"]
    if ot.empty:
        st.info("ℹ️ No official overtake data for this session. OpenF1 publishes it for 2023 onwards, "
                "and the feed can be closed while a session is live.")
        return

    on = ot[ot["Kind"] == "On track"]
    drs_known = on["DRS"].notna().any()
    cards = [
        ("On-track passes", f"{len(on)}", f"{int(on['Lap1'].sum())} on lap 1"),
        ("Not counted", f"{len(ot) - len(on)}",
         f"{int((ot['Kind'] == 'Pit stop').sum())} pit stop · {int((ot['Kind'] == 'Retirement').sum())} retiring car"),
        ("After SC restarts", f"{int(on['Restart'].sum())}", "on the restart lap or the next one"),
        ("With DRS open", f"{int((on['DRS'] == True).sum())}" if drs_known else "—",  # noqa: E712 (column holds None)
         "DRS open in the 3 s before the pass" if drs_known else "no DRS data (none in 2026, or no car data)"),
    ]
    for col, (title, value, sub) in zip(st.columns(4), cards):
        col.markdown(
            f"<div class='metric-card' style='margin-bottom:14px;'><div class='metric-label'>{title}</div>"
            f"<div class='metric-value' style='font-size: clamp(16px, 2vw, 22px);'>{value}</div>"
            f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub}</div></div>",
            unsafe_allow_html=True,
        )

    # In-app guide (collapsed): what counts as a pass and how it is placed
    with st.expander("ℹ️ How to read this"):
        st.markdown(
            "- Each dot is an on-track pass from F1's official log, coloured by the driver who made it. "
            "Hover for who was passed, the lap and the corner.\n"
            "- Places swapped while a car was in the pit lane, or passing a car that was retiring, are not passes; "
            "the cards count them separately.\n"
            "- Passes are logged when cars cross a timing loop, so they bunch near the loops; each one is given "
            "the nearest official corner.\n"
            "- **Best overtaking spots** ranks corners by passes for the current filters; the table below covers "
            "the whole race."
        )

    # Filters for the map and corner ranking
    attackers = sorted(on["Attacker"].unique().tolist())
    col_d, col_l = st.columns([2, 1])
    with col_d:
        # Empty means everyone, so the box does not start with 20 tags in it
        chosen = st.multiselect("Passes made by", attackers, default=[], format_func=fmt,
                                placeholder="All drivers", key=f"ot_drv_{sess_k}",
                                help="Show only passes made by these drivers. Leave empty for everyone.") or attackers
    laps_known = on["Lap"].dropna()
    lap_range = (int(laps_known.min()), int(laps_known.max())) if not laps_known.empty else (0, 0)
    with col_l:
        if lap_range[0] < lap_range[1]:
            lap_range = st.slider("Laps", lap_range[0], lap_range[1], lap_range, key=f"ot_laps_{sess_k}",
                                  help="Only passes made on these laps. The map and the corner ranking both follow it.")
    view = on[on["Attacker"].isin(chosen) & on["Lap"].between(*lap_range)]

    colours = {d: driver_colour(sess_obj, d) for d in attackers}
    col_map, col_hot = st.columns([3, 2])
    with col_map:
        fig = build_overtake_map_fig(data["trace"], view, data["corners"], {d: fmt(d) for d in colours},
                                     colours, highlight)
        if fig is not None:
            st.plotly_chart(fig, width="stretch", key=f"overtake_map_{sess_k}", config={"displayModeBar": False})
        else:
            st.info("ℹ️ The circuit outline or the pass locations are not available, so the map cannot be drawn.")
    with col_hot:
        st.markdown("**Best overtaking spots**")
        hot = _overtake_tables(view)["hotspots"] if not view.empty else None
        hfig = build_overtake_hotspots_fig(hot)
        if hfig is not None:
            st.plotly_chart(hfig, width="stretch", key=f"overtake_hot_{sess_k}", config={"displayModeBar": False})
        else:
            st.caption("No located passes for these filters.")

    # Per-driver tally (whole race, not filtered)
    tally = data["drivers"].copy()
    tally["Driver"] = tally["Driver"].map(fmt)
    tally = tally.rename(columns={"Made": "Passes made", "Suffered": "Passed by", "Net": "Net on track",
                                  "Lap1Made": "Made on lap 1", "PitSwapsGained": "Places gained in pit swaps",
                                  "TopCorner": "Favourite corner"})
    st.markdown("**Passes per driver** (on track only; pit-stop swaps shown separately)")
    st.dataframe(tally, width="stretch", hide_index=True)

    # Cross-check against the lap-position estimate in the Clean Air vs Dirty Air section
    if highlight:
        da = _build_dirty_air_analysis(sess_k, laps_df, highlight) or {"drivers": {}}
        lines = []
        for d in highlight:
            res = da["drivers"].get(str(d))
            made = int((on["Attacker"] == d).sum())
            if res is None:
                continue
            est = res["overtakes"]
            note = "matches" if est == made else ("fewer than the official log" if est < made else "more than the official log")
            passes = "pass" if made == 1 else "passes"
            battles = "battle" if est == 1 else "battles"
            lines.append(f"- **{fmt(d)}**: {made} official on-track {passes}; the Clean Air vs Dirty Air section "
                         f"counts {est} {battles} won from lap-end positions ({note}).")
        if lines:
            st.markdown("**Cross-check with the lap-position estimate**\n" + "\n".join(lines))
            st.caption("The lap-position estimate only sees the order at the end of each lap, so it misses passes "
                       "that are undone within a lap and counts at most one gain per battle.")

    estimated = (on["Located"] == "Estimated").any()
    st.caption(
        "Source: OpenF1 overtakes. Passes are logged when cars cross a timing loop, so they cluster at the loops "
        "and each is given the nearest official corner. "
        + ("Positions here are estimated from lap timing (no GPS in this data source) and are usually within "
           "about 50 m, more in wet or Safety Car laps. " if estimated else "Positions come from the car's GPS at the moment of the pass. ")
        + "A pass is left out when either car was in the pit lane or the car passed was retiring."
    )


# CHANGE (#213): Battle & DRS Train Detector. Cards, a battle Gantt (upper half of
# each row: chasing the car ahead; lower half: defending), the longest DRS train
# per lap, minutes within 1 s, a battle table and the leaderboard. The data comes
# from _load_battles (OpenF1 intervals, or lap-end gaps before 2023); the caption
# names the source so a fallback result is never mistaken for the 4 s feed.
def _render_battles_section(sess_k: str, sess_obj, laps_df: pd.DataFrame, session_type: str = "",
                            highlight_drivers: list | None = None, fmt_func=None) -> None:
    """Render battles (two cars within 1 s for 2+ laps), DRS trains and time within 1 s (Race / Sprint only)."""
    code = str(session_type).upper()
    if code not in {"R", "S", "RACE", "SPRINT"}:
        st.info("ℹ️ Battles and DRS trains are detected for Races and Sprints only.")
        return
    fmt = fmt_func if callable(fmt_func) else str
    data = _load_battles(sess_k, sess_obj, laps_df)
    battles, trains, board = data["battles"], data["trains"], data["leaderboard"]
    if not data["source"]:
        st.info("ℹ️ No gap data for this session: OpenF1 intervals are missing and the lap times have no "
                "positions to fall back on.")
        return

    n_pass = int((battles["Outcome"] == "Pass").sum()) if not battles.empty else 0
    top = board.iloc[0] if not board.empty and board["CloseS"].iloc[0] > 0 else None
    longest = trains.loc[trains["Length"].idxmax()] if not trains.empty else None
    cards = [
        ("Battles", f"{len(battles)}", f"{n_pass} ended in a pass"),
        ("Longest battle", f"{int(battles['Laps'].max())} laps" if not battles.empty else "—",
         (lambda b: f"{fmt(b.Pair[0])} vs {fmt(b.Pair[1])}, laps {b.Start}–{b.End}")(
             battles.loc[battles["Laps"].idxmax()]) if not battles.empty else "no battles"),
        ("Most time within 1 s", fmt(top["Driver"]) if top is not None else "—",
         f"{top['CloseS'] / 60:.1f} min" if top is not None else ""),
        ("DRS trains", f"{trains['Lap'].nunique()} laps" if not trains.empty else "none",
         f"longest {int(longest['Length'])} cars behind {fmt(longest['Leader'])} (lap {int(longest['Lap'])})"
         if longest is not None else f"no {BATTLE_TRAIN_MIN}+ car chains"),
    ]
    for col, (title, value, sub) in zip(st.columns(4), cards):
        col.markdown(
            f"<div class='metric-card' style='margin-bottom:14px;'><div class='metric-label'>{title}</div>"
            f"<div class='metric-value' style='font-size: clamp(16px, 2vw, 22px);'>{value}</div>"
            f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub}</div></div>",
            unsafe_allow_html=True,
        )

    # In-app guide (collapsed): the definitions behind every chart in this section
    with st.expander("ℹ️ How to read this"):
        st.markdown(
            f"- A lap is **close** when a car spent at least half of it within {BATTLE_CLOSE_GAP_S:.0f} s of the "
            "car directly ahead (DRS range).\n"
            f"- A **battle** is the same two cars close for {BATTLE_MIN_LAPS} or more laps in a row. In the Gantt "
            "chart each battle is on both drivers' rows: the upper half of a row is chasing the car ahead, the "
            "lower half is defending.\n"
            "- The colour is how it ended, judged on the next lap: **Pass** (order swapped), **Pit stop**, "
            "**Safety Car**, **Finish**, **Retirement** or **Gap opened**.\n"
            f"- A **DRS train** is {BATTLE_TRAIN_MIN} or more cars each within 1 s of the next; the car at the "
            "front leads it.\n"
            "- Lap 1, Safety Car, VSC and red flag periods and pit stops are left out. Tick **Mark battles** "
            "under Lap Time History to see a driver's battles on their lap times."
        )

    # Battle Gantt: empty filter = every driver with a battle; the selected drivers come first
    in_battles = sorted({d for p in battles["Pair"] for d in p}) if not battles.empty else []
    if in_battles:
        st.markdown("**Battles per driver** (each battle appears on both drivers' rows: upper half chasing "
                    "the car ahead, lower half defending)")
        chosen = st.multiselect("Drivers", in_battles, default=[], format_func=fmt, placeholder="All drivers",
                                key=f"bt_drv_{sess_k}",
                                help="Rows to show in the Gantt chart, in this order. Leave empty for every "
                                     "driver who had a battle (the selected driver(s) first).")
        rows = chosen or ([d for d in (highlight_drivers or []) if d in in_battles]
                          + [d for d in board["Driver"] if d in in_battles and d not in (highlight_drivers or [])])
        gfig = build_battle_gantt_fig(battles, rows)
        if gfig is not None:
            st.plotly_chart(gfig, width="stretch", key=f"battle_gantt_{sess_k}", config={"displayModeBar": False})
    else:
        st.caption(f"No two cars stayed within {BATTLE_CLOSE_GAP_S:.0f} s of each other for {BATTLE_MIN_LAPS} laps in a row.")

    col_t, col_c = st.columns([3, 2])
    with col_t:
        st.markdown("**DRS trains** (longest chain of cars each within 1 s of the next)")
        laps_known = pd.to_numeric(laps_df.get("LapNumber"), errors="coerce").dropna()
        tfig = build_drs_train_fig(trains, int(laps_known.max()) if not laps_known.empty else None)
        if tfig is not None:
            st.plotly_chart(tfig, width="stretch", key=f"drs_train_{sess_k}", config={"displayModeBar": False})
        else:
            st.caption(f"No chains of {BATTLE_TRAIN_MIN} or more close cars on any lap.")
    with col_c:
        st.markdown("**Time within 1 s of the car ahead**")
        cfig = build_close_time_fig(board)
        if cfig is not None:
            st.plotly_chart(cfig, width="stretch", key=f"close_time_{sess_k}", config={"displayModeBar": False})

    if not battles.empty:
        with st.expander(f"All {len(battles)} battles"):
            tbl = battles.assign(
                Battle=[f"{fmt(b)} behind {fmt(a)}" for a, b in zip(battles["Ahead"], battles["Behind"])],
                Lapspan=[f"{s}–{e}" for s, e in zip(battles["Start"], battles["End"])],
            )[["Battle", "Lapspan", "Laps", "Swaps", "Outcome"]].rename(
                columns={"Lapspan": "Laps (from–to)", "Laps": "Close laps", "Swaps": "Order changes during it"})
            st.dataframe(tbl, width="stretch", hide_index=True)
    lb = board.assign(Driver=board["Driver"].map(fmt), CloseS=(board["CloseS"] / 60).round(1)).rename(columns={
        "CloseS": "Minutes within 1 s", "Passes": "Battles won by passing", "TrainLaps": "Laps stuck in a train",
        "TrainLeads": "Laps leading a train"})
    st.markdown("**Leaderboard**")
    st.dataframe(lb, width="stretch", hide_index=True)

    if data["source"] == "intervals":
        src = ("Source: OpenF1 intervals (a gap to the car ahead about every 4 s). A lap is close when at least "
               f"half of its samples are within {BATTLE_CLOSE_GAP_S:.0f} s.")
    else:
        src = ("Source: lap end times (no OpenF1 intervals for this session, e.g. before 2023), so each lap is "
               "judged on one gap, taken at the finish line.")
    st.caption(src + f" A battle is {BATTLE_MIN_LAPS}+ close laps in a row between the same two cars; its outcome "
               "comes from the order on the lap after. Lap 1, Safety Car, VSC and red-flag periods and pit stops "
               "are left out.")


# ── Championship Progression & Title Scenarios (Issue #214) ───────────────────
CHAMP_STATUS_TEXT = {
    "champion": "Champion", "leader": "Leader", "alive": "In contention",
    "countback": "Needs a points tie", "out": "Out",
}
CHAMP_NEXT_RIVALS = 4   # rivals shown as columns in the next-event table


def _champ_table_html(heads: list[str], rows: list[tuple[list[str], str, float]]) -> str:
    """HTML table in the standings style. Each row is (cells, accent colour or "", opacity); the second column is left-aligned."""
    th = "".join(f"<th style='padding:8px 10px; text-align:{'left' if i == 1 else 'center'};'>{h}</th>" for i, h in enumerate(heads))
    body = ""
    for cells, accent, opacity in rows:
        tds = "".join(f"<td style='padding:7px 10px; text-align:{'left' if i == 1 else 'center'};'>{c}</td>" for i, c in enumerate(cells))
        style = f"background:{accent}18; border-left:3px solid {accent};" if accent else "border-left:3px solid transparent;"
        body += f"<tr style='{style} opacity:{opacity};'>{tds}</tr>"
    return (
        "<div style='overflow-x:auto; border-radius:12px; border:1px solid rgba(128,128,128,0.15); margin-bottom:16px;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='border-bottom:1px solid rgba(128,128,128,0.2); opacity:0.6; font-size:10px; "
        f"letter-spacing:1.5px; text-transform:uppercase;'>{th}</tr></thead><tbody>{body}</tbody></table></div>"
    )


def _champ_event_name(event: dict) -> str:
    """"Qatar Grand Prix sprint" / "Qatar Grand Prix" for an event-left record."""
    return event["event"] + (" sprint" if event["kind"] == "Sprint" else "")


def _champ_count_text(left: list[dict]) -> str:
    """"3 races + 1 sprint" for the events left."""
    races = sum(e["kind"] == "Race" for e in left)
    sprints = len(left) - races
    text = f"{races} race{'' if races == 1 else 's'}"
    return text + (f" + {sprints} sprint{'' if sprints == 1 else 's'}" if sprints else "")


def _champ_requirement_text(req: dict | None, leader: str) -> str:
    """One sentence saying what the leading driver needs to be champion whatever the rivals do."""
    if not req:
        return ""
    if "impossible" in req:
        return (f"**{leader}** cannot be sure of the title on their own results: even winning everything left, "
                "a rival finishing second each time would still be level or ahead.")
    if req.get("finish") == 1:
        return f"**{leader}** is sure of the title by winning everything left, whatever the rivals do."
    if "finish" in req:
        return f"**{leader}** is sure of the title by finishing **P{req['finish']} or better** in everything left, whatever the rivals do."
    wins = []
    if req["race_wins"]:
        wins.append(f"{req['race_wins']} race win{'' if req['race_wins'] == 1 else 's'}")
    if req["sprint_wins"]:
        wins.append(f"{req['sprint_wins']} sprint win{'' if req['sprint_wins'] == 1 else 's'}")
    return f"**{leader}** is sure of the title with **{' and '.join(wins)}**, plus second place in everything else left, whatever the rivals do."


def _champ_limit_text(limit: int, kind: str, year: int) -> str:
    """A rival's best allowed finish as text: "any finish", "P5 or lower" or "no points"."""
    if limit == 1:
        return "any finish"
    return "no points" if limit >= CHAMP_NO_POINTS or not _champ_points(year, kind, limit) else f"P{limit} or lower"


def _render_championship_section(
    sess_k: str,
    sess,
    year: int,
    round_no: int | None,
    session_name: str,
    driver_codes: list[str],
    teams: list[str],
    colours: list[str],
) -> None:
    """
    Render title contention, the leader's requirement, next-event scenarios, the loaded
    session's points swing and the points-by-round chart, for drivers or constructors.
    """
    # CHANGE (#214): scenarios load straight away (a few cached standings requests);
    # the points-by-round chart needs the whole season's results, so it has a button.
    try:
        state = _load_championship_state(year, round_no, session_name) if round_no else None
    except ChampFetchError:
        st.info("ℹ️ The standings service (Jolpica) did not answer or is limiting requests. Try again in a minute.")
        return
    if state is None:
        st.info("ℹ️ No championship standings for this session (testing, or no round number).")
        return
    if not state["drivers"]:
        st.info(f"ℹ️ No points have been scored yet going into round {round_no}, so every driver is still in contention.")
        return

    table = "constructors" if st.radio(
        "Championship", ["Drivers", "Constructors"], horizontal=True, key=f"champ_table_{sess_k}",
        help="Which championship the cards, tables and chart below describe.") == "Constructors" else "drivers"
    left = state["left"]
    rows = _champ_contention(state[table], left, year, table)

    def _accent(row):
        """Selected-driver (or their team's) colour for a row, "" when it is not selected."""
        keys = zip(driver_codes if table == "drivers" else teams, colours)
        return next((c for k, c in keys if k and (k == row["label"] if table == "drivers" else is_same_team(k, row["label"]))), "")

    def _who(row, bold=False):
        """Name cell with the team colour bar."""
        bar = (f"<span style='display:inline-block; width:4px; height:12px; background:{get_constructor_colour(row['team'])}; "
               "margin-right:6px; vertical-align:middle;'></span>")
        return f"{bar}<span style='font-weight:{600 if bold else 400};'>{row['name']}</span>"

    st.caption(f"Standings {state['label']}." + (
        " The result of the loaded session is not published yet, so it still counts as to come." if state["pending"] else ""))

    # ── Cards ──
    lead, alive = rows[0], [r for r in rows if r["status"] != "out"]
    decided = lead["status"] == "champion"
    most = _champ_max_left(year, left, table)
    accent = get_constructor_colour(lead["team"])
    magic = _magic_number(rows, left, year, table)
    second = rows[1] if len(rows) > 1 else None
    cards = [
        ("Champion" if decided else "Leader", lead["name"], f"{lead['points']:g} pts"
         + (f" · {lead['points'] - second['points']:g} ahead of {second['label']}" if second else ""), "Points lead over second place."),
        ("Still Available", f"{most:g} pts", _champ_count_text(left) if left else "season over",
         "The most one " + ("driver can score: first place in every race and sprint left." if table == "drivers"
                            else "team can score: first and second in every race and sprint left.")),
        ("In Contention", str(len(alive)), "title decided" if decided else "can still win the title",
         "Entries whose best possible total still reaches everyone else's points today."),
        ("Points to Clinch", f"{magic['points']:g}" if magic else "—",
         f"scored by {lead['label']} or dropped by {magic['rival']['label']}" if magic else "nothing left to clinch" if decided else "",
         "The title is safe once the points the leader scores plus the points the closest rival fails to take "
         "from their maximum add up to this number."),
    ]
    for col, (title, value, sub, tip) in zip(st.columns(4), cards):
        col.markdown(
            f"<div class='metric-card' title=\"{tip}\" style='--accent:{accent}; margin-bottom:14px;'>"
            f"<div class='metric-label'>{title}</div>"
            f"<div class='metric-value' style='font-size: clamp(15px, 1.7vw, 21px);'>{value}</div>"
            f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub}</div></div>", unsafe_allow_html=True)

    # ── What the leader needs ──
    if not decided and left:
        if table == "drivers":
            st.markdown(_champ_requirement_text(_leader_requirement(rows, left, year), lead["name"]))
        earliest = _earliest_clinch(rows, left, year, table)
        scenarios = _next_event_scenarios(rows, left, year) if table == "drivers" else []
        if scenarios:
            st.markdown(f"**How {lead['name']} can win the title at the next event, the {_champ_event_name(left[0])}**")
            rivals = sorted((r for r in alive if r is not lead), key=lambda r: -r["points"])
            # Show the closest rivals, and any other rival who would not be out with any finish
            shown = [r for i, r in enumerate(rivals) if i < CHAMP_NEXT_RIVALS or any(s["rivals"][r["id"]] > 1 for s in scenarios)]
            body = []
            for s in scenarios:
                finish = f"P{s['finish']}" if s["finish"] < CHAMP_NO_POINTS else "No points"
                body.append(([finish, ", ".join(
                    f"{r['label']}: {_champ_limit_text(s['rivals'][r['id']], left[0]['kind'], year)}" for r in shown)], "", 1.0))
            st.markdown(_champ_table_html([f"{lead['label']} finishes", "and the rivals finish"], body), unsafe_allow_html=True)
        elif earliest is not None:
            st.markdown(f"The title can be won at the **{_champ_event_name(earliest)}** (round {earliest['round']}) at the earliest, "
                        f"if {lead['label']} takes maximum points until then and the rivals score nothing.")

    # ── Contention table ──
    body = []
    for pos, r in enumerate(rows, 1):
        body.append(([str(pos), _who(r, bool(_accent(r))), f"<b>{r['points']:g}</b>", f"−{r['gap']:g}" if r["gap"] else "—",
                      str(r["wins"]), f"{r['max']:g}", CHAMP_STATUS_TEXT[r["status"]]],
                     _accent(r), 0.55 if r["status"] == "out" and not _accent(r) else 1.0))
    st.markdown("**Who can still win it**" if not decided else "**Standings (title decided)**")
    st.markdown(_champ_table_html(["Pos", "Driver" if table == "drivers" else "Constructor", "Points", "Gap", "Wins", "Max possible", "Status"],
                                  body), unsafe_allow_html=True)

    # ── This session's swing ──
    try:
        swing = _load_session_swing(sess_k, sess, year, round_no, session_name)
    except ChampFetchError:
        swing = None
        st.caption("This session's points swing is unavailable: the standings service did not answer.")
    if swing and swing[table]:
        body, names = [], {r["label"]: r["name"] for r in rows}
        for r in swing[table]:
            r = {**r, "name": names.get(r["label"], r["name"])}   # OpenF1 writes surnames in capitals
            if not r["gained"] and not _accent(r) and r["pos_start"] == r["pos_current"]:
                continue   # nothing happened to them in this session
            move = (r["pos_start"] - r["pos_current"]) if r["pos_start"] and r["pos_current"] else 0
            arrow = (f"<span style='color:#22a565;'>▲ {move}</span>" if move > 0
                     else f"<span style='color:#e0483e;'>▼ {-move}</span>" if move < 0 else "—")
            body.append(([str(r["pos_current"] or "—"), _who(r, bool(_accent(r))), f"{r['start']:g}", f"<b>{r['gained']:+g}</b>" if r["gained"] else "0",
                          f"{r['current']:g}", arrow], _accent(r), 1.0))
        st.markdown("**What this session changed**")
        st.markdown(_champ_table_html(["Pos", "Driver" if table == "drivers" else "Constructor", "Before", "Change", "After", "Places"], body),
                    unsafe_allow_html=True)
        st.caption(f"Source: {swing['source']}. Entries who neither scored nor changed place are left out.")

    # ── Points by round (button-gated) ──
    st.markdown("**Points by round**")
    flag, slot = f"champ_prog_{sess_k}", st.empty()
    if st.session_state.get(flag):
        try:
            with st.spinner("Loading the season's results…"):
                prog = _build_points_progression(year, state["full_round"], tuple(k for k in state["done"] if k == "Sprint"))
        except ChampFetchError:
            prog = None
            st.session_state[flag] = False   # brings the button back so it can be retried
            st.info("ℹ️ The standings service (Jolpica) is limiting requests. Wait a minute and load again; "
                    "finished seasons carry on from what was already downloaded.")
        if prog:
            data = prog[table]
            highlight = {r["id"]: _accent(r) for r in rows if _accent(r) and r["id"] in data["points"].columns}
            fig = build_points_progression_fig(data["points"], data["labels"], prog["events"], highlight, data["adjustments"])
            st.plotly_chart(fig, width="stretch", key=f"champ_prog_fig_{sess_k}_{table}")
            for a in data["adjustments"]:
                st.caption(f"{data['labels'].get(a['id'], a['id'])}: {a['points']:+g} points at round {a['round']}, "
                           "from the official standings (a penalty or correction outside the race results).")
    if not st.session_state.get(flag):
        # A callback sets the flag before the rerun, so the button is gone once the chart shows
        slot.button("Load points by round", key=f"btn_{flag}", on_click=st.session_state.__setitem__, args=(flag, True),
                    help="Downloads every race and sprint result of the season (about 8 requests).")

    with st.expander("ℹ️ How to read this"):
        fl = _champ_fl_point(year, "Race")
        st.markdown(
            "- **Max possible** is today's points plus everything still available. Someone is **Out** when a rival already "
            "has more than that.\n"
            "- **Needs a points tie** means their best total only equals a rival's points, so the title would go to "
            "whoever has more wins (then more second places, and so on). Sprint wins do not count for this.\n"
            f"- A race win pays {_champ_points(year, 'Race', 1)} points and a sprint win {_champ_points(year, 'Sprint', 1)} this season"
            + (", plus 1 for the fastest lap in a race when finishing in the top ten.\n" if fl else ".\n")
            + "- What the leader needs assumes the worst: the same rival takes the best place left every time"
            + (", with the fastest lap" if fl else "") + ". In practice the title is often settled earlier.\n"
            "- The scenarios start from the moment the loaded session ended, so loading an older race shows the title fight "
            "as it stood that day. Practice and qualifying use the standings going into the race.\n"
            "- Ties that would depend on second places are treated as still open."
        )


# ── Safety Car / VSC Strategy Impact (Issue #215) ─────────────────────────────
def _sc_fmt(v, fmt: str = "{:+.1f}", none: str = "—") -> str:
    """Format a number for the impact table, or `none` when missing."""
    return none if v is None or pd.isna(v) else fmt.format(v)


def _sc_places(v) -> str:
    """Places gained (green ▲) or lost (red ▼), "—" for none or missing."""
    if v is None or pd.isna(v) or v == 0:
        return "—"
    return f"<span style='color:#22a565;'>▲ {int(v)}</span>" if v > 0 else f"<span style='color:#e0483e;'>▼ {int(-v)}</span>"


def _render_sc_impact_section(sess_k: str, sess, laps_df: pd.DataFrame, session_type: str = "",
                              highlight_drivers: list[str] | None = None, fmt_func=None) -> None:
    """
    Render, for one Safety Car / VSC / red flag period at a time: summary cards, the
    positions slope chart and a per-car table of stops, time saved and restart gains.
    """
    # CHANGE (#215): Race / Sprint only; built from race control, lap positions and
    # pit entries already loaded, so it needs no extra request
    if str(session_type).upper() not in {"R", "S", "RACE", "SPRINT"} or laps_df is None or laps_df.empty:
        return
    st.markdown("<div class='section-title'>🚨 Safety Car & VSC Strategy Impact</div>", unsafe_allow_html=True)
    # 1. Load cached neutralisation periods and map selected driver IDs to 3-letter codes
    data = _load_sc_impact(sess_k, sess, laps_df)
    periods, green = data["periods"], data["green_loss"]
    if not periods:
        st.info("ℹ️ No Safety Car, Virtual Safety Car or red flag in this session (or no race control messages).")
        return
    hl = [str(d) for d in (highlight_drivers or [])]
    codes = {}
    for d in hl:
        try:
            codes[str(sess.get_driver(d).get("Abbreviation", d))] = d
        except Exception:
            codes[d] = d

    # 2. Let the user pick one neutralisation period (radio shown only when there are 2+)
    labels = [p["label"] for p in periods]
    choice = st.radio("Period", labels, horizontal=True, key=f"sci_period_{sess_k}",
                      help="Each Safety Car, Virtual Safety Car or red flag in the session, in order.") if len(labels) > 1 else labels[0]
    p = periods[labels.index(choice)]
    t = p["table"]
    running = t[t["Status"] == "Running"]
    pitted = t[t["Pitted"]]
    # Match FIA flag colours: orange for SC, yellow for VSC, red for Red Flag
    accent = "#FF8C00" if p["kind"] == "SC" else "#FFD700" if p["kind"] == "VSC" else "#DC0000"

    # ── Cards ──
    gains = running.dropna(subset=["Gain"])
    best = gains.sort_values("Gain", ascending=False).iloc[0] if not gains.empty else None
    worst = gains.sort_values("Gain").iloc[0] if not gains.empty else None
    dur = f"{p['duration_s'] / 60:.1f} min" if p["duration_s"] else "until the flag"
    cards = [
        (SCI_KINDS[p["kind"]], f"Lap {p['start_lap']}" + (f"–{p['pre_lap']}" if p["pre_lap"] > p["start_lap"] else ""), dur,
         "Laps under it and how long it lasted, from the deployment call to the restart."),
        ("Stops Under It", f"{p['stops']} of {len(t)}", "cars pitted while it was out",
         "Cars whose pit entry fell inside the period."),
        ("Saved vs Green Stop", _sc_fmt(p["saved_s"], "{:+.1f} s", "—"),
         f"green-flag stop costs {green:.1f} s" if green is not None else "no green-flag stop to compare",
         "Median over the stops under it: green-flag pit loss minus the time this stop cost."),
        ("Biggest Gain / Loss",
         f"{best['Driver']} {_sc_fmt(best['Gain'], '{:+.0f}')}" if best is not None and best["Gain"] > 0 else "—",
         f"{worst['Driver']} {_sc_fmt(worst['Gain'], '{:+.0f}')} places" if worst is not None and worst["Gain"] < 0 else "no places lost",
         "Places from before the call to one lap after the restart (or the finish)."),
    ]
    for col, (title, value, sub, tip) in zip(st.columns(4), cards):
        col.markdown(
            f"<div class='metric-card' title=\"{tip}\" style='--accent:{accent}; margin-bottom:14px;'>"
            f"<div class='metric-label'>{title}</div>"
            f"<div class='metric-value' style='font-size: clamp(15px, 1.7vw, 21px);'>{value}</div>"
            f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub}</div></div>", unsafe_allow_html=True)
    if not p["after_lap"]:
        st.caption("The race finished behind it, so there was no restart; the last column is the final lap.")

    # ── Slope chart ──
    colours = {r.Driver: driver_colour(sess, r.Driver) for r in t.itertuples(index=False)}
    fig = build_sc_slope_fig(p, colours, list(codes))
    if fig is not None:
        st.plotly_chart(fig, width="stretch", key=f"sci_slope_{sess_k}_{labels.index(choice)}", config={"displayModeBar": False})

    # ── Per-car table ──
    heads = ["Before → After", "Driver", "Stop", "Time Lost", "Saved", "From Pits", "On Track",
             "Gap at Restart", "Gap After 1 Lap", "Restart Lap"]
    body = []
    for r in t.itertuples(index=False):
        accent_r = colours.get(r.Driver, "") if r.Driver in codes else ""
        end = r.After if pd.notna(r.After) and r.After is not None else r.Restart
        moved = f"P{r.Before} → " + (f"P{int(end)}" if end is not None and pd.notna(end) else "out")
        bar = (f"<span style='display:inline-block; width:4px; height:12px; background:{colours.get(r.Driver, '#888')}; "
               "margin-right:6px; vertical-align:middle;'></span>")
        name = f"<b>{r.Driver}</b>" if r.Driver in codes else r.Driver
        cells = [moved, f"{bar}{name}", f"lap {int(r.PitLap)}" if r.Pitted else "—",
                 _sc_fmt(r.LossS, "{:.1f} s"), _sc_fmt(r.SavedS, "{:+.1f} s"), _sc_places(r.GainPits), _sc_places(r.GainTrack),
                 _sc_fmt(r.GapStartS, "{:.2f} s"), _sc_fmt(r.GapEndS, "{:.2f} s"), _sc_fmt(r.RestartLapS, "{:.3f} s")]
        body.append((cells, accent_r, 0.55 if r.Status == "Retired" else 1.0))
    st.markdown(_champ_table_html(heads, body), unsafe_allow_html=True)

    with st.expander("ℹ️ How to read this"):
        st.markdown(
            "- **Before** is each car's position at the end of the last lap completed before the call; **Restart** at "
            "the end of the last neutralised lap (the order at the restart line); **After** at the end of the first "
            "racing lap.\n"
            "- Cars cannot overtake behind a Safety Car or under a VSC, so places changed between Before and Restart "
            "are counted as **From Pits**; places changed on the first racing lap are **On Track**.\n"
            "- A stop counts when the car entered the pit lane while the period was out. **Time Lost** is its in-lap "
            f"plus out-lap minus the laps other cars began within {SCI_REF_WINDOW_S:.0f} s of them without pitting, so "
            "a slow lap behind the Safety Car is compared with other slow laps; below zero, the stop cost less than "
            "staying out did. **Saved** is the green-flag stop cost "
            "(the median of the same measure over stops with both laps green) minus this one.\n"
            f"- A VSC counts until {BATTLE_VSC_END_S:.0f} s after the \"VSC ending\" call. A Safety Car ends at the "
            "leader's next lap start after \"Safety Car in this lap\". Under a red flag tyres can be changed for free, "
            "so no time lost is given.\n"
            "- **Gap at Restart / After 1 Lap** are seconds behind the car one place ahead at the line."
        )


# ── Ghost Lap Head-to-Head Animation (Issue #216) ─────────────────────────────
def _render_ghost_lap_section(
    sess_k1: str,
    sess_k2: str | None,
    lap1,
    lap2,
    driver1: str,
    driver2: str,
    colour1: str,
    colour2: str,
    same_circuit: bool = True,
    fmt_func1=None,
    fmt_func2=None,
    key_suffix: str = "ghost",
) -> None:
    """Render the on-demand Ghost Lap Head-to-Head circuit animation (#216).

    Works in both Driver Compare and Session Compare when both laps are on the same
    circuit (refuses different circuits). Builds the Plotly animation only on button
    press and caches it in `st.session_state` keyed by laps and playback speed.
    """
    # CHANGE (#216): Refuse cross-circuit session comparisons where X/Y outlines differ
    if not same_circuit:
        st.info("ℹ️ Ghost Lap animation compares two laps on the same circuit. Select two sessions from the same Grand Prix to race them head-to-head.")
        return
    if lap1 is None or lap2 is None or not driver1 or not driver2:
        st.info("ℹ️ Select two laps in Compare Mode to launch the Ghost Lap animation.")
        return

    lbl1 = fmt_func1(driver1) if callable(fmt_func1) else str(driver1)
    lbl2 = fmt_func2(driver2) if callable(fmt_func2) else str(driver2)
    sk2 = sess_k2 or sess_k1
    try:
        ln1 = int(lap1.get("LapNumber", -1))
    except Exception:
        ln1 = -1
    try:
        ln2 = int(lap2.get("LapNumber", -1))
    except Exception:
        ln2 = -1
    base_key = f"ghost_{sess_k1}_{driver1}_{ln1}_vs_{sk2}_{driver2}_{ln2}_{key_suffix}"

    # 1. Playback speed picker (1x-8x) + on-demand Build button so frames are never built eagerly
    col_spd, col_btn = st.columns([1.4, 1.6])
    with col_spd:
        speed_label = st.radio(
            "Playback speed",
            ["1×", "2×", "4×", "8×"],
            index=1,
            horizontal=True,
            key=f"ghost_spd_{base_key}",
            help="Controls animation frame speed (1× real-time up to 8× fast-forward).",
        )
    speed_mult = float(speed_label.replace("×", ""))
    fig_state_key = f"ghost_fig_{base_key}_{speed_mult:g}"
    data_state_key = f"ghost_data_{base_key}"

    with col_btn:
        st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
        build_clicked = st.button(
            "🎬 Build Ghost Lap Animation" if fig_state_key not in st.session_state else "🔄 Rebuild Ghost Lap Animation",
            key=f"ghost_btn_{base_key}",
            width="stretch",
        )

    # 2. Fetch merged X/Y + car telemetry and compile animation frames only on button press
    if build_clicked or (data_state_key in st.session_state and fig_state_key not in st.session_state):
        with st.spinner("Aligning laps and building Ghost Lap animation..."):
            if data_state_key not in st.session_state or build_clicked:
                tel1 = _get_telemetry_for_map(lap1, driver1, sess_k1)
                tel2 = _get_telemetry_for_map(lap2, driver2, sk2)
                if tel1 is None or tel1.empty or tel2 is None or tel2.empty:
                    st.warning("⚠️ Merged position and car telemetry is not available for one or both selected laps.")
                    return

                def _td_sec(val):
                    try:
                        td = pd.to_timedelta(val)
                        s = float(td.total_seconds())
                        return s if pd.notna(td) and s > 0 else None
                    except Exception:
                        return None

                lap_times = (_td_sec(lap1.get("LapTime")), _td_sec(lap2.get("LapTime")))
                sec_times = (
                    _td_sec(lap1.get("Sector1Time")), _td_sec(lap1.get("Sector2Time")),
                    _td_sec(lap2.get("Sector1Time")), _td_sec(lap2.get("Sector2Time")),
                )
                gdata = _build_ghost_lap_cached(base_key, tel1, tel2, lap_times_s=lap_times, sector_times_s=sec_times)
                if not gdata:
                    st.warning("⚠️ Could not align GPS position coordinates (X/Y) for these two laps.")
                    return
                st.session_state[data_state_key] = gdata

            gdata = st.session_state[data_state_key]
            fig_ghost = build_ghost_lap_fig(gdata, lbl1, lbl2, colour1, colour2, speed_mult=speed_mult)
            if fig_ghost is None:
                st.warning("⚠️ Unable to build the Ghost Lap animation figure.")
                return
            st.session_state[fig_state_key] = fig_ghost

    if fig_state_key not in st.session_state:
        st.caption(
            f"Click **🎬 Build Ghost Lap Animation** to race **{lbl1}** (Lap {ln1}) against **{lbl2}** (Lap {ln2}) "
            "on a shared clock. Built on demand and cached for instant replay."
        )
        return

    # 3. Render summary KPI cards (lap times & official finish gap) + animated circuit figure
    gdata = st.session_state.get(data_state_key)
    if gdata:
        final_gap = gdata["final_gap_s"]
        if abs(final_gap) < 0.0005:
            gap_str, gap_sub, gap_col = "0.000 s", "Dead heat at the line", "#888888"
        elif final_gap > 0:
            gap_str, gap_sub, gap_col = f"+{final_gap:.3f} s", f"{lbl1} faster at the line", colour1
        else:
            gap_str, gap_sub, gap_col = f"+{abs(final_gap):.3f} s", f"{lbl2} faster at the line", colour2

        c1, c2, c3 = st.columns(3)
        cards = [
            (f"{lbl1} · Lap {ln1}", format_laptime(pd.to_timedelta(gdata["dur1"], unit="s")), "Reference trace", colour1),
            (f"{lbl2} · Lap {ln2}", format_laptime(pd.to_timedelta(gdata["dur2"], unit="s")), "Ghost trace", colour2),
            ("Final Gap at Line", gap_str, gap_sub, gap_col),
        ]
        for col, (title, val, sub, acc) in zip((c1, c2, c3), cards):
            col.markdown(
                f"<div class='metric-card' style='--accent:{acc}; margin-bottom:12px;'>"
                f"<div class='metric-label'>{title}</div>"
                f"<div class='metric-value' style='font-size: clamp(15px, 1.8vw, 21px);'>{val}</div>"
                f"<div style='font-size:11px; opacity:0.7; margin-top:2px;'>{sub}</div></div>",
                unsafe_allow_html=True,
            )
        if gdata.get("synthetic"):
            st.caption("ℹ️ One or both laps use estimated corner-interpolated coordinates because live GPS was unavailable.")

    # CHANGE (#208): unique key scoped to both laps and speed prevents StreamlitDuplicateElementId
    st.plotly_chart(
        st.session_state[fig_state_key],
        width="stretch",
        key=f"ghost_chart_{base_key}_{speed_mult:g}",
        config={"displayModeBar": False},
    )

    with st.expander("ℹ️ How to read this"):
        st.markdown(
            "- Both cars leave the start/finish square at **0:00.0** on a shared clock, using the same "
            "distance and sector-line alignment as the **Micro-Sector** section so the final gap matches the "
            "official lap time difference.\n"
            "- The live HUD above the circuit shows elapsed time, who is ahead at that exact moment (in seconds), "
            "and each car's instantaneous **speed (km/h)** and **gear**.\n"
            "- Use **▶ Play** / **⏸ Pause**, switch playback speed (**1×–8×**), or drag the scrubber bar to "
            "inspect braking zones and corner exits frame by frame."
        )

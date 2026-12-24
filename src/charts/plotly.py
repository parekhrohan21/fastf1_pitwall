"""
Interactive Plotly figure builders for race pace, strategy, circuit maps, and telemetry analytics.

Design Conventions:
  - Transparent `paper_bgcolor` / `plot_bgcolor` (`rgba(0,0,0,0)`) so figures adapt cleanly
    to both Dark Mode and Light Mode surfaces.
  - Canonical `COMPOUND_COLOURS` imported from `src/ui/styles.py` as the single source of
    truth for Soft/Medium/Hard/Intermediate/Wet markers and bars.
  - `_add_flag_zones()` overlays Safety Car, VSC, Red Flag, and Yellow Flag lap windows
    onto lap-indexed race charts.
"""

import plotly.graph_objects as go
import numpy as np
import pandas as pd
import streamlit as st
from plotly.subplots import make_subplots
from src.ui.styles import COMPOUND_COLOURS
from src.data.loader import (
    _get_telemetry_for_map, _team_colour, _compound_lap_time,
    DNA_AXES, _build_dna_benchmark_envelope
)

# ── Flag zone colour map ──────────────────────────────────────────────────────
_FLAG_COLOURS = {
    "SAFETY CAR":         "rgba(255,140,0,0.15)",
    "VIRTUAL SAFETY CAR": "rgba(255,223,0,0.12)",
    "RED FLAG":           "rgba(220,0,0,0.15)",
    "YELLOW FLAG":        "rgba(255,200,0,0.10)",
}


def _add_flag_zones(fig: go.Figure, rc_messages, max_lap: int = 70) -> None:
    """Add semi-transparent flag zone rectangles to a Plotly figure that uses LapNumber on x-axis."""
    if rc_messages is None or rc_messages.empty:
        return
    if "LapNumber" not in rc_messages.columns or "FlagType" not in rc_messages.columns:
        return

    df = rc_messages.dropna(subset=["LapNumber"]).copy()
    df["LapNumber"] = df["LapNumber"].astype(int)

    flag_types = ["SAFETY CAR", "VIRTUAL SAFETY CAR", "RED FLAG", "YELLOW FLAG"]
    for _, row in df.iterrows():
        ftype = row["FlagType"]
        if ftype not in flag_types:
            continue
        start_lap = int(row["LapNumber"])
        # Find next CLEAR after this flag
        clears = df[(df["FlagType"] == "CLEAR") & (df["LapNumber"] > start_lap)]
        end_lap = int(clears["LapNumber"].iloc[0]) if not clears.empty else start_lap + 4
        end_lap = min(end_lap, max_lap)
        fig.add_vrect(
            x0=start_lap - 0.5, x1=end_lap + 0.5,
            fillcolor=_FLAG_COLOURS[ftype],
            layer="below", line_width=0,
            annotation_text=ftype.replace(" FLAG", ""),
            annotation_position="top left",
            annotation_font_size=9,
            annotation_font_color="rgba(255,255,255,0.6)",
        )


def _lap_history_fig(drivers_data: list, highlight_laps: list, rc_messages=None) -> go.Figure:
    """
    drivers_data : list of (driver, colour, laps_df)
    highlight_laps: list of selected LapNumber per driver (same order)
    """
    fig = go.Figure()

    for (driver, colour, laps), sel_lap in zip(drivers_data, highlight_laps):
        if laps is None or laps.empty:
            continue

        # ── Compound-coloured marker colours
        cmp_colours = {
            "SOFT": "#FF3333", "MEDIUM": "#FFD700", "HARD": "#CCCCCC",
            "INTERMEDIATE": "#39B54A", "WET": "#0067FF",
        }
        marker_colors = [
            cmp_colours.get(str(c).upper(), "#888888")
            for c in laps.get("Compound", ["?"] * len(laps))
        ]

        # ── Pit-out lap markers (first lap after a pit stop)
        pit_mask = laps["PitOutTime"].notna() if "PitOutTime" in laps.columns else pd.Series(False, index=laps.index)
        pit_laps  = laps[pit_mask]

        # ── Main line trace
        fig.add_trace(go.Scatter(
            x=laps["LapNumber"],
            y=laps["LapTimeSec"],
            mode="lines+markers",
            name=driver,
            line=dict(color=colour, width=2),
            marker=dict(
                color=marker_colors,
                size=7,
                line=dict(color=colour, width=1.2),
                symbol="circle",
            ),
            hovertemplate=(
                f"<b>{driver}</b><br>"
                "Lap %{x}<br>"
                "Time: %{customdata}<br>"
                "<extra></extra>"
            ),
            customdata=[
                f"{int(t//60)}:{t%60:06.3f}"
                for t in laps["LapTimeSec"]
            ],
        ))

        # ── Pit-stop triangles
        if not pit_laps.empty:
            fig.add_trace(go.Scatter(
                x=pit_laps["LapNumber"],
                y=pit_laps["LapTimeSec"],
                mode="markers",
                marker=dict(symbol="triangle-up", size=11, color=colour,
                            line=dict(color="white", width=1.2)),
                name=f"{driver} pit-out",
                hovertemplate=f"<b>{driver}</b> PIT OUT<br>Lap %{{x}}<extra></extra>",
                showlegend=True,
            ))

        # ── Highlight selected lap
        if sel_lap is not None:
            try:
                sel_row = laps[laps["LapNumber"] == int(sel_lap.get("LapNumber", -1))]
                if not sel_row.empty:
                    fig.add_vline(
                        x=int(sel_row["LapNumber"].iloc[0]),
                        line=dict(color=colour, width=1.5, dash="dot"),
                        opacity=0.6,
                        annotation_text=driver,
                        annotation_position="top",
                        annotation_font_size=10,
                    )
            except Exception:
                pass

    fig.update_layout(
        margin=dict(l=0, r=0, t=16, b=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(
            title="Lap", gridcolor="rgba(128,128,128,0.15)",
            tickmode="linear", dtick=5, zeroline=False,
        ),
        yaxis=dict(
            title="Lap Time (s)", gridcolor="rgba(128,128,128,0.15)",
            zeroline=False,
            tickformat=".1f",
        ),
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
            bgcolor="rgba(0,0,0,0)",
        ),
        hovermode="x unified",
        height=280,
    )
    # Overlay flag zones
    if rc_messages is not None:
        try:
            all_laps = []
            for _, _, laps in drivers_data:
                if laps is not None and not laps.empty and "LapNumber" in laps.columns:
                    all_laps.extend(laps["LapNumber"].tolist())
            max_lap = int(max(all_laps)) if all_laps else 70
        except Exception:
            max_lap = 70
        _add_flag_zones(fig, rc_messages, max_lap)
    return fig


def _fuel_pace_fig(drivers_data: list) -> go.Figure:
    """
    drivers_data: list of (driver, colour, df_with_raw_and_adj)
    Plots raw (solid) and fuel-adjusted (dashed) traces side-by-side.
    """
    fig = go.Figure()

    for driver, colour, df in drivers_data:
        if df is None or df.empty:
            continue

        marker_colors = [
            COMPOUND_COLOURS.get(str(c).upper(), COMPOUND_COLOURS["UNKNOWN"])["fill"]
            for c in df["Compound"]
        ]

        # ── Raw pace (solid line, semi-transparent)
        fig.add_trace(go.Scatter(
            x=df["LapNumber"], y=df["LapTimeSec"],
            mode="lines",
            name=f"{driver} raw",
            line=dict(color=colour, width=1.5, dash="dot"),
            opacity=0.45,
            hovertemplate=(
                f"<b>{driver} — Raw</b><br>Lap %{{x}}<br>"
                "Time: %{customdata}<extra></extra>"
            ),
            customdata=[f"{int(t//60)}:{t%60:06.3f}" for t in df["LapTimeSec"]],
        ))

        # ── Fuel-adjusted pace (solid, full opacity with compound markers)
        fig.add_trace(go.Scatter(
            x=df["LapNumber"], y=df["FuelAdjSec"],
            mode="lines+markers",
            name=f"{driver} fuel-adj",
            line=dict(color=colour, width=2.2),
            marker=dict(
                color=marker_colors, size=6,
                line=dict(color=colour, width=1),
            ),
            hovertemplate=(
                f"<b>{driver} — Fuel-Adj</b><br>Lap %{{x}}<br>"
                "Adj Time: %{customdata[0]}<br>"
                "Correction: −%{customdata[1]:.3f} s"
                "<extra></extra>"
            ),
            customdata=[
                [f"{int(t//60)}:{t%60:06.3f}", c]
                for t, c in zip(df["FuelAdjSec"], df["FuelCorrection"])
            ],
        ))

    # ── Annotation for how to read the chart
    fig.add_annotation(
        text="— · — Raw pace  ——  Fuel-adjusted pace",
        xref="paper", yref="paper", x=0.01, y=1.06,
        showarrow=False, font=dict(size=10), opacity=0.5,
        xanchor="left",
    )

    fig.update_layout(
        margin=dict(l=0, r=0, t=32, b=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(
            title="Lap", gridcolor="rgba(128,128,128,0.15)",
            tickmode="linear", dtick=5, zeroline=False,
        ),
        yaxis=dict(
            title="Lap Time (s)", gridcolor="rgba(128,128,128,0.15)",
            zeroline=False, tickformat=".1f",
        ),
        legend=dict(
            orientation="h", yanchor="bottom", y=1.04,
            xanchor="left", x=0, bgcolor="rgba(0,0,0,0)",
        ),
        hovermode="x unified",
        height=300,
    )
    return fig


def _stint_fig(drivers_stints: list) -> go.Figure:
    """
    drivers_stints: list of (driver_label, stints_list)
    Draws a horizontal Gantt-style bar per driver, coloured by compound.
    """
    fig = go.Figure()

    for driver, stints in drivers_stints:
        for s in stints:
            palette = COMPOUND_COLOURS.get(s["compound"], COMPOUND_COLOURS["UNKNOWN"])
            width   = s["end_lap"] - s["start_lap"] + 1
            fresh_marker = " ★" if s.get("fresh") else ""

            fig.add_trace(go.Bar(
                x=[width],
                y=[driver],
                base=[s["start_lap"] - 1],   # base = left-edge of bar
                orientation="h",
                name=s["compound"].title(),
                marker=dict(
                    color=palette["fill"],
                    line=dict(color="rgba(255,255,255,0.25)", width=1),
                ),
                text=f"{s['compound'].title()}{fresh_marker} · {s['laps']}L",
                textposition="inside",
                insidetextfont=dict(color=palette["text"], size=10),
                hovertemplate=(
                    f"<b>{driver}</b><br>"
                    f"Compound: {s['compound'].title()}{fresh_marker}<br>"
                    f"Laps {s['start_lap']}–{s['end_lap']} "
                    f"({s['laps']} laps)<extra></extra>"
                ),
                showlegend=False,
            ))

    # ── Compound legend swatches (manual)
    for cmp, pal in COMPOUND_COLOURS.items():
        if cmp == "UNKNOWN":
            continue
        fig.add_trace(go.Bar(
            x=[0], y=[""], orientation="h",
            marker=dict(color=pal["fill"]),
            name=cmp.title(),
            showlegend=True,
        ))

    fig.update_layout(
        barmode="stack",
        margin=dict(l=0, r=0, t=8, b=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(
            title="Lap", gridcolor="rgba(128,128,128,0.15)",
            tickmode="linear", dtick=5, zeroline=False,
        ),
        yaxis=dict(
            gridcolor="rgba(0,0,0,0)", zeroline=False,
            categoryorder="array",
            categoryarray=[d for d, _ in reversed(drivers_stints)],
        ),
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02,
            xanchor="left", x=0, bgcolor="rgba(0,0,0,0)",
            title_text="Compound:",
        ),
        height=max(120, 100 + 70 * len(drivers_stints)),
    )
    return fig


def _gap_chart_fig(gap_to_leader, highlight_drivers, highlight_colours, session_laps, rc_messages=None):
    """Build and return a Plotly figure of gap to leader with optional flag zone overlays."""
    fig = go.Figure()

    # Grey background traces for all other drivers
    for drv, gap in gap_to_leader.items():
        if drv in highlight_drivers:
            continue
        fig.add_trace(go.Scatter(
            x=list(gap.index), y=list(gap.values),
            mode="lines",
            line=dict(color="rgba(180,180,180,0.18)", width=1),
            showlegend=False,
            hoverinfo="skip",
        ))

    # Mark pit laps for highlighted drivers
    try:
        pit_laps_all = session_laps[session_laps["PitOutTime"].notna()]["LapNumber"].tolist()
    except Exception:
        pit_laps_all = []

    # Highlighted driver traces
    for drv, col in zip(highlight_drivers, highlight_colours):
        if drv not in gap_to_leader:
            continue
        gap = gap_to_leader[drv]
        # Pit lap markers
        pit_x = [ln for ln in pit_laps_all
                 if ln in gap.index and
                 session_laps[(session_laps["Driver"] == drv) &
                              (session_laps["LapNumber"] == ln)].shape[0] > 0]
        fig.add_trace(go.Scatter(
            x=list(gap.index), y=list(gap.values),
            mode="lines",
            line=dict(color=col, width=2.5),
            name=drv,
            hovertemplate=f"<b>{drv}</b><br>Lap %{{x}}<br>Gap: +%{{y:.1f}} s<extra></extra>",
        ))
        if pit_x:
            fig.add_trace(go.Scatter(
                x=pit_x,
                y=[gap.get(ln) for ln in pit_x],
                mode="markers",
                marker=dict(symbol="triangle-down", size=10, color=col,
                            line=dict(color="white", width=1)),
                name=f"{drv} pit",
                hovertemplate=f"<b>{drv}</b> PIT<br>Lap %{{x}}<extra></extra>",
                showlegend=True,
            ))

    # Leader line at 0
    fig.add_hline(y=0, line=dict(color="rgba(255,135,0,0.5)", width=1.5, dash="dot"),
                  annotation_text="Leader", annotation_position="right")

    fig.update_layout(
        margin=dict(l=0, r=0, t=16, b=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(title="Lap", gridcolor="rgba(128,128,128,0.15)",
                   tickmode="linear", dtick=5, zeroline=False),
        yaxis=dict(title="Gap to Leader (s)", gridcolor="rgba(128,128,128,0.15)",
                   zeroline=False),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
                    bgcolor="rgba(0,0,0,0)"),
        hovermode="x unified",
        height=420,
    )

    # Overlay flag zones if available
    if rc_messages is not None:
        try:
            all_laps = [ln for gap in gap_to_leader.values() for ln in gap.index]
            max_lap = int(max(all_laps)) if all_laps else 70
        except Exception:
            max_lap = 70
        _add_flag_zones(fig, rc_messages, max_lap)

    return fig



def _speed_map_fig(l_obj, drv: str, col: str, sess_key: str, l_obj2=None, drv2=None, col2=None):
    """
    Build the GPS Track Map figure (`(fig, warning_msg)`).

    In single-driver mode, plots the full circuit outline in `col`. In Compare Mode
    (when both laps carry `Speed` and `Distance`), partitions the lap into 25 equal
    mini-sectors and colours each segment by the driver with the higher mean speed,
    appending `next_idx` at each boundary so adjacent segments join without visual gaps.
    """
    tel = _get_telemetry_for_map(l_obj, drv, sess_key)
    if tel is None or tel.empty:
        return None, "GPS position telemetry is not available for this lap."

    # We strictly need coordinate columns
    if not {"X", "Y"}.issubset(tel.columns) or tel["X"].dropna().empty or tel["Y"].dropna().empty:
        return None, "GPS position coordinates (X/Y) are not available for this lap."

    fig = go.Figure()
    has_speed = "Speed" in tel.columns and tel["Speed"].notna().any()
    warning_msg = None if has_speed else "Speed telemetry is not available; showing track outline only."

    if l_obj2 is not None and drv2:
        # ── Compare mode: AWS-Style Mini-Sector Speed Dominance Map
        tel2 = _get_telemetry_for_map(l_obj2, drv2, sess_key)
        has_speed2 = tel2 is not None and "Speed" in tel2.columns and tel2["Speed"].notna().any()
        has_distance = "Distance" in tel.columns and tel2 is not None and "Distance" in tel2.columns

        if has_speed and has_speed2 and has_distance:
            NUM_MINISECTORS = 25
            max_dist = max(tel["Distance"].max(), tel2["Distance"].max())
            bin_edges = np.linspace(0, max_dist, NUM_MINISECTORS + 1)

            for i in range(NUM_MINISECTORS):
                d_start = bin_edges[i]
                d_end = bin_edges[i+1]
                
                mask1 = (tel["Distance"] >= d_start) & (tel["Distance"] <= d_end)
                mask2 = (tel2["Distance"] >= d_start) & (tel2["Distance"] <= d_end)
                
                if not mask1.any():
                    continue
                    
                s1_mean = tel.loc[mask1, "Speed"].mean() if not tel.loc[mask1, "Speed"].empty else 0
                s2_mean = tel2.loc[mask2, "Speed"].mean() if not tel2.loc[mask2, "Speed"].empty else 0
                
                fastest_color = col if s1_mean >= s2_mean else col2
                fastest_drv = drv if s1_mean >= s2_mean else drv2
                
                # Grab the segment and include the next point to prevent visual gaps
                idx = tel[mask1].index
                if len(idx) > 0:
                    last_idx = idx[-1]
                    next_idx = last_idx + 1 if (last_idx + 1) in tel.index else last_idx
                    seg_indices = list(idx)
                    if next_idx not in seg_indices:
                        seg_indices.append(next_idx)
                        
                    seg = tel.loc[seg_indices]
                    
                    fig.add_trace(go.Scatter(
                        x=seg["X"], y=seg["Y"],
                        mode="lines",
                        line=dict(color=fastest_color, width=16),
                        name=f"Sector {i+1}",
                        hovertemplate=f"<b>Mini-Sector {i+1}</b><br>Fastest: {fastest_drv} ({max(s1_mean, s2_mean):.0f} km/h)<extra></extra>"
                    ))
            
            fig.update_layout(
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                xaxis=dict(visible=False, scaleanchor="y", scaleratio=1),
                yaxis=dict(visible=False),
                margin=dict(l=0, r=0, t=10, b=10),
                height=560,
                showlegend=False
            )
            return fig, warning_msg
            
    # Fallback to single driver outline or outline-only
    fig.add_trace(go.Scatter(
        x=tel["X"], y=tel["Y"],
        mode="lines",
        line=dict(color=col, width=16),
        name=drv,
        hovertemplate=f"<b>{drv}</b><extra></extra>"
    ))
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(visible=False, scaleanchor="y", scaleratio=1),
        yaxis=dict(visible=False),
        margin=dict(l=0, r=0, t=10, b=10),
        height=560,
        showlegend=False
    )
    return fig, warning_msg


def _input_map_fig(l_obj, drv: str, col: str, sess_key: str):
    """
    Build the GPS Driver Inputs circuit map (`(fig, warning_msg)`).

    Overlays colour-coded pedal states onto a grey track outline: Red (`Brake > 0`),
    Green (`Throttle >= 99%`), and Yellow (partial throttle / coasting modulation).
    """
    tel = _get_telemetry_for_map(l_obj, drv, sess_key)
    if tel is None or tel.empty:
        return None, "GPS position telemetry is not available for this lap."

    # We strictly need coordinate columns
    if not {"X", "Y"}.issubset(tel.columns) or tel["X"].dropna().empty or tel["Y"].dropna().empty:
        return None, "GPS position coordinates (X/Y) are not available for this lap."

    fig = go.Figure()

    # Track outline
    fig.add_trace(go.Scatter(
        x=tel["X"], y=tel["Y"], mode="lines",
        line=dict(color="gray", width=16), showlegend=False, hoverinfo="skip"
    ))

    # Check if inputs exist (Throttle and Brake)
    has_inputs = {"Throttle", "Brake"}.issubset(tel.columns) and tel["Throttle"].notna().any() and tel["Brake"].notna().any()
    warning_msg = None if has_inputs else "Throttle/Brake inputs telemetry is not available; showing track outline only."

    if has_inputs:
        def get_input_color(row):
            if row["Brake"] > 0:
                return "#ff2200"  # Red for braking
            elif row["Throttle"] >= 99:
                return "#00e400"  # Green for full throttle
            else:
                return "#ffd700"  # Yellow for coasting/modulating

        colors = tel.apply(get_input_color, axis=1)

        fig.add_trace(go.Scatter(
            x=tel["X"], y=tel["Y"],
            mode="markers",
            marker=dict(color=colors, size=4),
            name=drv,
            hovertemplate=(
                f"<b>{drv} Inputs</b><br>"
                "Throttle: %{customdata[0]:.0f}%<br>"
                "Brake: %{customdata[1]}<extra></extra>"
            ),
            customdata=np.column_stack((tel["Throttle"], tel["Brake"]))
        ))

    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(visible=False, scaleanchor="y", scaleratio=1),
        yaxis=dict(visible=False),
        margin=dict(l=0, r=0, t=10, b=10),
        height=560,
        showlegend=False
    )
    return fig, warning_msg


def build_replay_fig(session_obj):
    """
    Build an animated multi-car circuit replay figure (`(replay_fig, err_msg)`).

    Resamples every driver's `session_obj.pos_data` (`X`, `Y`) onto a uniform 5-second
    `SessionTime` grid (capped at `MAX_FRAMES = 500`), masks cars with `NaN` once they
    retire (`t_grid > retired_at + T_STEP`), thins the static circuit outline to ~1,000
    points, and attaches interactive Play/Pause buttons plus a scrubbed time slider.
    """
    # ── Build driver number → abbr + colour map
    drv_meta = {}
    for drv_num in session_obj.drivers:
        try:
            info = session_obj.get_driver(drv_num)
            abbr   = info.get("Abbreviation", drv_num)
            colour_val = _team_colour(info.get("TeamName", ""))
            drv_meta[drv_num] = {"abbr": abbr, "colour": colour_val}
        except Exception:
            drv_meta[drv_num] = {"abbr": drv_num, "colour": "#888"}

    # ── Extract position time series for each driver
    T_STEP   = 5          # seconds between animation frames
    MAX_SECS = 7200       # cap at 2 hours
    MAX_FRAMES = 500

    all_data = {}         # drv_num -> {t, x, y}
    for drv_num in session_obj.drivers:
        try:
            pdf = session_obj.pos_data[drv_num]
            if pdf is None or pdf.empty:
                continue
            t_s = pdf["SessionTime"].dt.total_seconds().values
            all_data[drv_num] = {
                "t": t_s,
                "x": pdf["X"].values,
                "y": pdf["Y"].values,
            }
        except Exception:
            pass

    if not all_data:
        return None, "No position data available for this session."

    # ── Build common time grid
    t_min = min(d["t"][0]  for d in all_data.values())
    t_max = min(max(d["t"][-1] for d in all_data.values()), t_min + MAX_SECS)
    t_grid = np.arange(t_min, t_max, T_STEP)
    if len(t_grid) > MAX_FRAMES:
        t_grid = t_grid[:MAX_FRAMES]

    # ── Pre-interpolate positions for every driver onto t_grid
    grids = {}
    valid_drvs = []
    for drv_num, d in all_data.items():
        if len(d["t"]) < 10:
            continue
        xi = np.interp(t_grid, d["t"], d["x"], left=np.nan, right=np.nan)
        yi = np.interp(t_grid, d["t"], d["y"], left=np.nan, right=np.nan)
        retired_at = d["t"][-1]
        xi[t_grid > retired_at + T_STEP] = np.nan
        yi[t_grid > retired_at + T_STEP] = np.nan
        grids[drv_num] = (xi, yi)
        valid_drvs.append(drv_num)

    if not valid_drvs:
        return None, "Insufficient position data for animation."

    # ── Track outline from the driver with most data points
    longest = max(all_data, key=lambda k: len(all_data[k]["t"]))
    track_x = all_data[longest]["x"]
    track_y = all_data[longest]["y"]

    # Thin track to ~1000 pts for display
    thin = max(1, len(track_x) // 1000)
    track_x = track_x[::thin]
    track_y = track_y[::thin]

    def _fmt(sec: float) -> str:
        m, s = int(sec // 60), int(sec % 60)
        return f"{m:02d}:{s:02d}"

    # ── Build initial traces
    init_traces = [
        go.Scatter(
            x=track_x, y=track_y,
            mode="lines",
            line=dict(color="gray", width=14),
            showlegend=False, hoverinfo="skip",
        )
    ]
    for drv_num in valid_drvs:
        meta  = drv_meta.get(drv_num, {"abbr": drv_num, "colour": "#888"})
        xi, yi = grids[drv_num]
        px, py = xi[0], yi[0]
        init_traces.append(go.Scatter(
            x=[px] if not np.isnan(px) else [],
            y=[py] if not np.isnan(py) else [],
            mode="markers+text",
            marker=dict(
                color=meta["colour"], size=14,
                line=dict(color="black", width=1.5),
            ),
            text=[meta["abbr"]],
            textposition="top center",
            textfont=dict(size=8, color=meta["colour"]),
            name=meta["abbr"],
            hovertemplate=f"<b>{meta['abbr']}</b><extra></extra>",
        ))

    # ── Build animation frames
    frames = []
    slider_steps = []
    for f_i, t_val in enumerate(t_grid):
        label = _fmt(t_val)
        fdata = [
            go.Scatter(
                x=track_x, y=track_y,
                mode="lines",
                line=dict(color="gray", width=14),
                showlegend=False, hoverinfo="skip",
            )
        ]
        for drv_num in valid_drvs:
            meta  = drv_meta.get(drv_num, {"abbr": drv_num, "colour": "#888"})
            xi, yi = grids[drv_num]
            px, py = xi[f_i], yi[f_i]
            fdata.append(go.Scatter(
                x=[px] if not np.isnan(px) else [],
                y=[py] if not np.isnan(py) else [],
                mode="markers+text",
                marker=dict(
                    color=meta["colour"], size=14,
                    line=dict(color="black", width=1.5),
                ),
                text=[meta["abbr"]],
                textposition="top center",
                textfont=dict(size=8, color=meta["colour"]),
                name=meta["abbr"],
                hovertemplate=f"<b>{meta['abbr']}</b><extra></extra>",
            ))

        frames.append(go.Frame(data=fdata, name=label))
        # Add slider step only every ~12 frames to reduce clutter
        slider_steps.append(dict(
            args=[[label], dict(
                frame=dict(duration=150, redraw=False),
                transition=dict(duration=0),
                mode="immediate",
            )],
            label=label if f_i % 12 == 0 else "",
            method="animate",
        ))

    # ── Compose layout
    layout = go.Layout(
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        showlegend=True,
        legend=dict(
            bordercolor="gray", borderwidth=0.5,
            orientation="v", x=1.01, y=0.5,
            yanchor="middle",
            itemsizing="constant",
        ),
        xaxis=dict(visible=False, scaleanchor="y", scaleratio=1),
        yaxis=dict(visible=False),
        height=560,
        margin=dict(l=0, r=130, t=20, b=70),
        hoverlabel=dict(bgcolor="#111", font_color="#eee", bordercolor="#333"),
        updatemenus=[dict(
            type="buttons", showactive=False,
            x=0.04, y=-0.10, xanchor="left",
            buttons=[
                dict(
                    label="▶  Play",
                    method="animate",
                    args=[None, dict(
                        frame=dict(duration=150, redraw=False),
                        transition=dict(duration=0),
                        fromcurrent=True, mode="immediate",
                    )],
                ),
                dict(
                    label="⏸  Pause",
                    method="animate",
                    args=[[None], dict(
                        frame=dict(duration=0, redraw=False),
                        transition=dict(duration=0),
                        mode="immediate",
                    )],
                ),
            ],
            font=dict(color="#ccc", size=12),
            bgcolor="#1a1a1a", bordercolor="#333",
            pad=dict(r=10, t=8),
        )],
        sliders=[dict(
            active=0,
            steps=slider_steps,
            currentvalue=dict(
                prefix="Session time  ",
                font=dict(color="#777", size=11),
                visible=True, xanchor="center",
            ),
            pad=dict(t=45, b=8),
            font=dict(color="#444", size=8),
            bgcolor="#111", bordercolor="#1e1e1e",
            tickcolor="#2a2a2a",
            len=0.88, x=0.06,
        )],
    )

    replay_fig = go.Figure(data=init_traces, layout=layout, frames=frames)
    return replay_fig, None


def build_corner_fig(win1, win2, driver, other_driver, colour, other_colour, apex_dist, fmt_func=None):
    """
    Build a 4-row corner performance subplot (`(fig, stats1, stats2)`) around `apex_dist`.

    Subplots:
      1. 2D Racing Line (`X`/`Y`) annotated with minimum-speed apex stars and braking-onset crosses
      2. Speed profile vs distance relative to apex (`[-200 m, +100 m]`)
      3. Steering wheel angle (`Steering`, in degrees)
      4. Binary DRS activation state (`OFF` / `ON`)
    """
    def compute_stats(df):
        """Corner summary for one driver's trace: apex (minimum speed) position and speed, braking point
        (first brake sample before the apex, else the first speed drop of over 1 km/h), braking distance
        to the apex, peak steering angle and whether DRS was open. ``None`` for an empty trace.
        """
        if df is None or df.empty:
            return None
        
        # Locate minimum cornering speed as the true dynamic apex inside the corner window
        apex_speed = df["Speed"].min()
        apex_rows = df[df["Speed"] == apex_speed]
        if apex_rows.empty:
            return None
        
        apex_row_data = apex_rows.iloc[0]
        apex_d = apex_row_data["Distance"]
        apex_x = apex_row_data["X"]
        apex_y = apex_row_data["Y"]
        
        braking_d = None
        braking_x = None
        braking_y = None
        
        pre_apex_df = df[df["Distance"] <= apex_d]
        
        # Detect initial braking point from Brake channel, falling back to sharp speed drop (dSpeed < -1 km/h)
        if "Brake" in df.columns and (pre_apex_df["Brake"] > 0).any():
            brk_row = pre_apex_df[pre_apex_df["Brake"] > 0].iloc[0]
            braking_d = brk_row["Distance"]
            braking_x = brk_row["X"]
            braking_y = brk_row["Y"]
        else:
            if len(pre_apex_df) > 1:
                ds = pre_apex_df["Speed"].diff()
                decel_mask = ds < -1
                if decel_mask.any():
                    brk_row = pre_apex_df[decel_mask].iloc[0]
                    braking_d = brk_row["Distance"]
                    braking_x = brk_row["X"]
                    braking_y = brk_row["Y"]
        
        dist_to_apex = None
        if braking_d is not None:
            dist_to_apex = apex_d - braking_d

        max_steering = None
        if "Steering" in df.columns and pd.notna(df["Steering"]).any():
            steering_num = pd.to_numeric(df["Steering"], errors="coerce")
            if not steering_num.isna().all():
                max_steering = float(steering_num.abs().max())

        drs_active = False
        if "DRS" in df.columns and pd.notna(df["DRS"]).any():
            drs_num = pd.to_numeric(df["DRS"], errors="coerce")
            drs_active = bool((drs_num > 0).any())

        return {
            "apex_speed": apex_speed,
            "apex_dist": apex_d,
            "apex_x": apex_x,
            "apex_y": apex_y,
            "braking_dist": braking_d,
            "braking_x": braking_x,
            "braking_y": braking_y,
            "dist_to_apex": dist_to_apex,
            "max_steering": max_steering,
            "drs_active": drs_active
        }

    stats1 = compute_stats(win1)
    stats2 = compute_stats(win2) if win2 is not None else None

    fig = make_subplots(
        rows=4, cols=1,
        subplot_titles=(
            "<b>Racing Line Overlay</b>",
            "<b>Speed Profile</b>",
            "<b>Steering Angle (° degrees)</b>",
            "<b>DRS Activation Status</b>"
        ),
        vertical_spacing=0.06,
        row_heights=[0.34, 0.24, 0.22, 0.20]
    )

    fig.add_trace(go.Scatter(
        x=win1["X"], y=win1["Y"],
        mode="lines",
        line=dict(color=colour, width=4),
        name=driver,
        legendgroup=driver,
        hovertemplate=f"<b>{driver}</b><br>X: %{{x:.0f}}<br>Y: %{{y:.0f}}<extra></extra>"
    ), row=1, col=1)

    if win2 is not None:
        fig.add_trace(go.Scatter(
            x=win2["X"], y=win2["Y"],
            mode="lines",
            line=dict(color=other_colour, width=4),
            name=other_driver,
            legendgroup=other_driver,
            hovertemplate=f"<b>{other_driver}</b><br>X: %{{x:.0f}}<br>Y: %{{y:.0f}}<extra></extra>"
        ), row=1, col=1)

    if stats1:
        fig.add_trace(go.Scatter(
            x=[stats1["apex_x"]], y=[stats1["apex_y"]],
            mode="markers",
            marker=dict(symbol="star", size=12, color=colour, line=dict(color="white", width=1)),
            name=f"{driver} Apex",
            legendgroup=driver,
            hovertemplate=f"<b>{driver} Apex</b><br>Speed: {stats1['apex_speed']:.0f} km/h<extra></extra>",
            showlegend=False
        ), row=1, col=1)
    if stats2:
        fig.add_trace(go.Scatter(
            x=[stats2["apex_x"]], y=[stats2["apex_y"]],
            mode="markers",
            marker=dict(symbol="star", size=12, color=other_colour, line=dict(color="white", width=1)),
            name=f"{other_driver} Apex",
            legendgroup=other_driver,
            hovertemplate=f"<b>{other_driver} Apex</b><br>Speed: {stats2['apex_speed']:.0f} km/h<extra></extra>",
            showlegend=False
        ), row=1, col=1)

    if stats1 and stats1["braking_x"] is not None:
        fig.add_trace(go.Scatter(
            x=[stats1["braking_x"]], y=[stats1["braking_y"]],
            mode="markers",
            marker=dict(symbol="x", size=10, color=colour, line=dict(color="white", width=1)),
            name=f"{driver} Braking Point",
            legendgroup=driver,
            hovertemplate=f"<b>{driver} Braking</b><br>Dist to Apex: {stats1['dist_to_apex']:.0f} m<extra></extra>",
            showlegend=False
        ), row=1, col=1)
    if stats2 and stats2["braking_x"] is not None:
        fig.add_trace(go.Scatter(
            x=[stats2["braking_x"]], y=[stats2["braking_y"]],
            mode="markers",
            marker=dict(symbol="x", size=10, color=other_colour, line=dict(color="white", width=1)),
            name=f"{other_driver} Braking Point",
            legendgroup=other_driver,
            hovertemplate=f"<b>{other_driver} Braking</b><br>Dist to Apex: {stats2['dist_to_apex']:.0f} m<extra></extra>",
            showlegend=False
        ), row=1, col=1)

    fig.add_trace(go.Scatter(
        x=win1["Distance"] - apex_dist, y=win1["Speed"],
        mode="lines",
        line=dict(color=colour, width=3),
        name=driver,
        legendgroup=driver,
        showlegend=False,
        hovertemplate=f"<b>{driver}</b><br>Dist: %{{x:.1f}} m from apex<br>Speed: %{{y:.0f}} km/h<extra></extra>"
    ), row=2, col=1)

    if win2 is not None:
        fig.add_trace(go.Scatter(
            x=win2["Distance"] - apex_dist, y=win2["Speed"],
            mode="lines",
            line=dict(color=other_colour, width=3),
            name=other_driver,
            legendgroup=other_driver,
            showlegend=False,
            hovertemplate=f"<b>{other_driver}</b><br>Dist: %{{x:.1f}} m from apex<br>Speed: %{{y:.0f}} km/h<extra></extra>"
        ), row=2, col=1)

    if "Steering" in win1.columns:
        fig.add_trace(go.Scatter(
            x=win1["Distance"] - apex_dist, y=pd.to_numeric(win1["Steering"], errors="coerce"),
            mode="lines",
            line=dict(color=colour, width=2.5),
            name=driver,
            legendgroup=driver,
            showlegend=False,
            hovertemplate=f"<b>{driver}</b><br>Dist: %{{x:.1f}} m from apex<br>Steering: %{{y:.1f}}°<extra></extra>"
        ), row=3, col=1)

    if win2 is not None and "Steering" in win2.columns:
        fig.add_trace(go.Scatter(
            x=win2["Distance"] - apex_dist, y=pd.to_numeric(win2["Steering"], errors="coerce"),
            mode="lines",
            line=dict(color=other_colour, width=2.5, dash="dash"),
            name=other_driver,
            legendgroup=other_driver,
            showlegend=False,
            hovertemplate=f"<b>{other_driver}</b><br>Dist: %{{x:.1f}} m from apex<br>Steering: %{{y:.1f}}°<extra></extra>"
        ), row=3, col=1)

    if "DRS" in win1.columns:
        drs1_val = (pd.to_numeric(win1["DRS"], errors="coerce") > 0).astype(int)
        fig.add_trace(go.Scatter(
            x=win1["Distance"] - apex_dist, y=drs1_val,
            mode="lines",
            line=dict(color=colour, width=2.5),
            name=driver,
            legendgroup=driver,
            showlegend=False,
            hovertemplate=f"<b>{driver}</b><br>Dist: %{{x:.1f}} m from apex<br>DRS: %{{y}}<extra></extra>"
        ), row=4, col=1)

    if win2 is not None and "DRS" in win2.columns:
        drs2_val = (pd.to_numeric(win2["DRS"], errors="coerce") > 0).astype(int)
        fig.add_trace(go.Scatter(
            x=win2["Distance"] - apex_dist, y=drs2_val,
            mode="lines",
            line=dict(color=other_colour, width=2.5, dash="dash"),
            name=other_driver,
            legendgroup=other_driver,
            showlegend=False,
            hovertemplate=f"<b>{other_driver}</b><br>Dist: %{{x:.1f}} m from apex<br>DRS: %{{y}}<extra></extra>"
        ), row=4, col=1)

    fig.update_xaxes(visible=False, scaleanchor="y", scaleratio=1, row=1, col=1)
    fig.update_yaxes(visible=False, row=1, col=1)

    fig.update_xaxes(gridcolor="rgba(128,128,128,0.2)", row=2, col=1)
    fig.update_yaxes(title_text="Speed (km/h)", gridcolor="rgba(128,128,128,0.2)", row=2, col=1)

    fig.update_xaxes(gridcolor="rgba(128,128,128,0.2)", row=3, col=1)
    fig.update_yaxes(title_text="Steering (°)", gridcolor="rgba(128,128,128,0.2)", row=3, col=1)

    fig.update_xaxes(title_text="Distance relative to apex (m)", gridcolor="rgba(128,128,128,0.2)", row=4, col=1)
    fig.update_yaxes(title_text="DRS Active", tickvals=[0, 1], ticktext=["OFF", "ON"], gridcolor="rgba(128,128,128,0.2)", row=4, col=1)

    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(15,15,20,0.6)",
        font=dict(color="#e8e8e8", family="Inter, sans-serif"),
        height=820,
        margin=dict(l=60, r=40, t=40, b=40),
        showlegend=True,
    )
    return fig, stats1, stats2


def build_tyre_deg_fig(
    _deg_d1,
    _deg_d2,
    driver1: str,
    driver2: str | None,
    colour1: str,
    colour2: str | None,
    compare: bool,
    show_fuel_corrected: bool = True
):
    """
    Build the Tyre Degradation Curves figure and summary table rows (`(fig_deg, table_rows)`).

    Plots per-stint `TyreLife` scatter points, OLS linear degradation trendlines (`s/lap`),
    quadratic thermal degradation curves, and predicted tyre-cliff vertical markers,
    toggling between fuel-decoupled true compound wear and raw timing slopes.
    """
    fig_deg = go.Figure()
    table_rows = []
    has_decoupled = False

    def process_driver_deg(deg_data, drv_name, drv_colour, is_primary):
        """Add one driver's stints to the degradation figure and summary table.

        Plots lap time against tyre age per stint with its regression line, using the
        fuel-corrected times and slope when decoupled data is present (and flagging
        ``has_decoupled``). Driver 1 uses circles and solid lines, Driver 2 squares and dashes.
        """
        nonlocal has_decoupled
        if not deg_data:
            return
        marker_symbol = "circle" if is_primary else "square"
        line_dash = "solid" if is_primary else "dash"

        for s in deg_data:
            stint_num = s["stint"]
            compound = s["compound"]
            laps_list = s["laps"]
            is_decoupled = s.get("is_fuel_decoupled", False) and show_fuel_corrected
            if is_decoupled:
                has_decoupled = True

            x_vals = np.array([l["TyreLife"] for l in laps_list], dtype=float)
            if is_decoupled and "LapTime_s_fuel_corr" in laps_list[0]:
                y_vals = np.array([l["LapTime_s_fuel_corr"] for l in laps_list], dtype=float)
                y_raw = np.array([l.get("LapTime_s_raw", l.get("LapTime_s")) for l in laps_list], dtype=float)
            else:
                y_vals = np.array([l.get("LapTime_s_raw", l["LapTime_s"]) for l in laps_list], dtype=float)
                y_raw = y_vals

            # Regression slope and intercept
            if is_decoupled:
                slope = s.get("fuel_corrected_slope", s.get("slope"))
                intercept = s.get("fuel_corrected_base_pace", s.get("base_pace"))
            else:
                slope = s.get("raw_slope", s.get("slope"))
                intercept = s.get("raw_base_pace", s.get("base_pace"))

            if slope is None:
                slope = float(np.polyfit(x_vals, y_vals, 1)[0])
            if intercept is None:
                intercept = float(np.polyfit(x_vals, y_vals, 1)[1])

            raw_slope = s.get("raw_slope", slope)
            fuel_effect = s.get("fuel_effect", 0.0)

            label_str = f"{drv_name} - Stint {stint_num} ({compound})"
            if is_decoupled:
                label_str += " [Fuel Decoupled]"

            # ── Scatter points ──────────────────────────────────────────────
            if is_decoupled:
                custom_data = np.stack((y_vals, y_raw), axis=-1)
                hover_template = (
                    f"<b>{drv_name}</b> (Stint {stint_num} - {compound})<br>"
                    "Tyre Age: %{x} laps<br>"
                    "True Pace: %{customdata[0]:.3f} s<br>"
                    "Raw Lap Time: %{customdata[1]:.3f} s<br>"
                    f"True Deg Rate: {slope:+.3f} s/lap<br>"
                    f"Raw Timing Deg: {raw_slope:+.3f} s/lap<br>"
                    f"Fuel Offset: -{fuel_effect:.3f} s/lap<extra></extra>"
                )
            else:
                custom_data = y_vals
                hover_template = (
                    f"<b>{drv_name}</b> (Stint {stint_num} - {compound})<br>"
                    "Tyre Age: %{x} laps<br>"
                    "Lap Time: %{customdata:.3f} s<br>"
                    f"Deg Rate: {slope:+.3f} s/lap<extra></extra>"
                )

            fig_deg.add_trace(go.Scatter(
                x=x_vals, y=y_vals,
                mode="markers",
                marker=dict(
                    color=drv_colour,
                    symbol=marker_symbol,
                    size=8,
                    line=dict(color="rgba(255,255,255,0.4)", width=1)
                ),
                name=label_str,
                legendgroup=label_str,
                hovertemplate=hover_template,
                customdata=custom_data
            ))

            # ── Linear regression trendline ─────────────────────────────────
            x_extend = np.linspace(x_vals.min(), x_vals.max() + 5, 150)
            y_line = slope * x_extend + intercept
            fig_deg.add_trace(go.Scatter(
                x=x_extend, y=y_line,
                mode="lines",
                line=dict(color=drv_colour, width=1.5, dash=line_dash),
                name=f"{label_str} Linear Trend",
                legendgroup=label_str,
                showlegend=False,
                hoverinfo="skip"
            ))

            # ── Quadratic degradation curve overlay ─────────────────────────
            quad_coeffs = s.get("quad_coeffs") if is_decoupled else s.get("raw_quad_coeffs", s.get("quad_coeffs"))
            if quad_coeffs is not None:
                a, b, c = quad_coeffs
                x_quad = np.linspace(x_vals.min(), x_vals.max() + 8, 200)
                y_quad = np.polyval([a, b, c], x_quad)
                fig_deg.add_trace(go.Scatter(
                    x=x_quad, y=y_quad,
                    mode="lines",
                    line=dict(
                        color=drv_colour,
                        width=2.5,
                        dash="solid" if is_primary else "longdash"
                    ),
                    name=f"{label_str} Thermal Curve",
                    legendgroup=label_str,
                    showlegend=False,
                    opacity=0.55,
                    hoverinfo="skip"
                ))

            # ── Cliff lap vertical marker ────────────────────────────────────
            cliff_lap = s.get("cliff_lap") if is_decoupled else s.get("raw_cliff_lap", s.get("cliff_lap"))
            if cliff_lap is not None:
                fig_deg.add_vline(
                    x=cliff_lap,
                    line_width=1.5,
                    line_dash="dot",
                    line_color=drv_colour,
                    annotation_text=f"⚠ Cliff ~Lap {cliff_lap}" + (" (True)" if is_decoupled else ""),
                    annotation_position="top right",
                    annotation_font_size=10,
                    annotation_font_color=drv_colour,
                )

            # ── Store stats for summary table ────────────────────────────────
            table_rows.append({
                "driver": drv_name,
                "colour": drv_colour,
                "stint": stint_num,
                "compound": compound,
                "laps": len(x_vals),
                "deg_rate": slope,
                "raw_deg_rate": raw_slope,
                "true_deg_rate": s.get("true_deg_rate", slope),
                "base_pace": intercept,
                "fuel_effect": fuel_effect,
                "is_fuel_decoupled": is_decoupled,
                "cliff_lap": cliff_lap,
                "raw_cliff_lap": s.get("raw_cliff_lap"),
                "remaining_laps": s.get("remaining_laps"),
                "pit_window_low": s.get("pit_window_low"),
                "pit_window_high": s.get("pit_window_high"),
                "last_tyre_life": s.get("last_tyre_life"),
            })

    process_driver_deg(_deg_d1, driver1, colour1, is_primary=True)
    if compare and _deg_d2:
        process_driver_deg(_deg_d2, driver2, colour2, is_primary=False)

    y_title = "Fuel-Corrected Pace (s) [0-Fuel Ref]" if has_decoupled else "Lap Time (Seconds)"

    fig_deg.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(
            title="Tyre Age (Laps)",
            gridcolor="rgba(128,128,128,0.15)",
            zeroline=False,
        ),
        yaxis=dict(
            title=y_title,
            gridcolor="rgba(128,128,128,0.15)",
            zeroline=False
        ),
        height=450,
        margin=dict(l=0, r=40, t=20, b=10),
        showlegend=True,
        legend=dict(
            bgcolor="rgba(0,0,0,0)",
            font=dict(size=11),
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1
        )
    )
    return fig_deg, table_rows


def build_grid_heatmap_fig(heatmap_data: dict, mode: str = "Sectors") -> go.Figure | None:
    """Build an interactive Plotly Heatmap for multi-driver grid analysis."""
    if not heatmap_data or "deltas" not in heatmap_data or "drivers" not in heatmap_data:
        return None

    drivers = heatmap_data["drivers"]
    columns = heatmap_data["columns"]
    deltas = heatmap_data["deltas"]
    values = heatmap_data.get("values", [])

    if mode == "Speed":
        # Deficit in km/h: 0 (top speed) -> Emerald Green, larger deficit -> Dark Red
        colorscale = [
            [0.0, "#00E676"],   # Top speed (0 km/h deficit)
            [0.2, "#66BB6A"],
            [0.5, "#FFD54F"],   # Moderate deficit
            [0.8, "#FF7043"],
            [1.0, "#FF5252"],   # Highest speed deficit
        ]
        unit_label = "km/h deficit"
        hover_fmt = "<b>%{y} · %{x}</b><br>Value: %{customdata}<br>Deficit: -%{z:.1f} km/h<extra></extra>"
    else:
        # Time delta in seconds: 0s (P1) -> Emerald Green, larger delta -> Coral Red
        colorscale = [
            [0.0, "#00E676"],   # 0.000s delta (P1 / Best)
            [0.15, "#81C784"],  # +0.1s - +0.3s
            [0.4, "#FFD54F"],   # +0.5s
            [0.7, "#FF7043"],   # +1.0s
            [1.0, "#FF5252"],   # +2.0s+ deficit
        ]
        unit_label = "seconds delta"
        hover_fmt = "<b>%{y} · %{x}</b><br>Lap/Split: %{customdata}<br>Delta: +%{z:.3f}s<extra></extra>"

    fig = go.Figure(data=go.Heatmap(
        z=deltas,
        x=columns,
        y=drivers,
        customdata=values,
        colorscale=colorscale,
        colorbar=dict(
            title=dict(text=unit_label, font=dict(size=12)),
            thickness=14,
            len=0.85,
        ),
        hovertemplate=hover_fmt,
        showscale=True,
    ))

    calc_height = max(420, len(drivers) * 32 + 100)

    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(
            title="Sector / Lap / Speed Metric",
            gridcolor="rgba(128,128,128,0.15)",
            zeroline=False,
            side="top" if len(columns) > 15 else "bottom",
        ),
        yaxis=dict(
            title="Driver",
            autorange="reversed",  # P1 at top
            gridcolor="rgba(128,128,128,0.15)",
            zeroline=False,
        ),
        height=calc_height,
        margin=dict(l=60, r=40, t=40, b=40),
    )

    return fig

def build_undercut_chart(l1_df, l2_df, d1_label, d2_label, color1, color2, start_lap, end_lap, p1_lap, p2_lap):
    """
    Plots the gap (Driver 1 - Driver 2) over a specific pit window.
    """
    laps_range = list(range(int(start_lap), int(end_lap) + 1))
    
    gaps = []
    plot_laps = []
    
    for l in laps_range:
        try:
            t1 = l1_df[l1_df['LapNumber'] == l]['Time'].iloc[0]
            t2 = l2_df[l2_df['LapNumber'] == l]['Time'].iloc[0]
            if pd.notna(t1) and pd.notna(t2):
                gaps.append((t1 - t2).total_seconds())
                plot_laps.append(l)
        except Exception:
            continue
            
    fig = go.Figure()
    if not plot_laps:
        return fig
        
    fig.add_trace(go.Scatter(
        x=plot_laps, y=gaps, mode="lines+markers",
        line=dict(color="#ffffff", width=2),
        marker=dict(size=8, color="#ffffff"),
        name="Time Gap (D1 - D2)"
    ))
    
    # Add vertical lines for pit laps
    if p1_lap in plot_laps:
        fig.add_vline(x=p1_lap, line_width=1, line_dash="dash", line_color=color1,
                      annotation_text=f"{d1_label} Pits", annotation_position="top right")
    if p2_lap in plot_laps:
        fig.add_vline(x=p2_lap, line_width=1, line_dash="dash", line_color=color2,
                      annotation_text=f"{d2_label} Pits", annotation_position="top left")
                      
    fig.update_layout(
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=40, r=40, t=30, b=40),
        xaxis=dict(title="Lap Number", tickmode="linear", tick0=start_lap, dtick=1, showgrid=False, zeroline=False),
        yaxis=dict(title="Gap (s) [Negative: D1 Ahead]", zeroline=True, zerolinecolor="rgba(255,255,255,0.2)", showgrid=True, gridcolor="rgba(255,255,255,0.1)"),
        showlegend=False,
        height=350
    )
    return fig


def build_stint_consistency_fig(consistency_data: dict, highlight_drivers: list, highlight_colours: list) -> go.Figure | None:
    """
    Build Plotly Violin/Boxplot chart comparing driver pace distributions per stint.
    """
    if not consistency_data or "drivers" not in consistency_data:
        return None

    drivers_dict = consistency_data["drivers"]
    fig = go.Figure()

    driver_color_map = {}
    for drv, col in zip(highlight_drivers, highlight_colours):
        if drv:
            driver_color_map[drv] = col

    has_traces = False
    for drv in highlight_drivers:
        if drv not in drivers_dict:
            continue
        drv_info = drivers_dict[drv]
        colour = driver_color_map.get(drv, "#FF8700")

        for s_info in drv_info["stints"]:
            stint_num = s_info["stint"]
            compound = s_info["compound"]
            laps_df = s_info["laps_df"]
            if laps_df.empty:
                continue

            trace_name = f"{drv} - Stint {stint_num} ({compound})"

            hover_text = [
                f"<b>{drv}</b> (Stint {stint_num} - {compound})<br>"
                f"Lap {row['LapNumber']}<br>"
                f"Lap Time: {int(row['LapTime_s']//60)}:{row['LapTime_s']%60:06.3f}<br>"
                f"Tyre Age: {row.get('TyreLife', 'N/A')}"
                for _, row in laps_df.iterrows()
            ]

            fig.add_trace(go.Violin(
                y=laps_df["LapTime_s"],
                x=[trace_name] * len(laps_df),
                name=trace_name,
                box_visible=True,
                meanline_visible=True,
                points="all",
                jitter=0.25,
                marker=dict(size=5, color=colour),
                line=dict(color=colour, width=1.5),
                text=hover_text,
                hoverinfo="text",
            ))
            has_traces = True

    if not has_traces:
        return None

    fig.update_layout(
        title=dict(
            text="Stint Pace Distribution & Driver Consistency (Violin / Boxplot)",
            font=dict(size=15, color="#e8e8e8")
        ),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#e8e8e8", family="Inter, sans-serif"),
        yaxis=dict(
            title="Lap Time (seconds)",
            gridcolor="rgba(128,128,128,0.2)",
            zerolinecolor="rgba(128,128,128,0.2)",
            autorange="reversed",
        ),
        xaxis=dict(
            title="Driver & Stint",
            gridcolor="rgba(128,128,128,0.2)",
            tickangle=-15,
        ),
        margin=dict(l=50, r=40, t=60, b=60),
        showlegend=True,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1
        )
    )

    return fig


def build_weather_correlation_fig(
    weather_data: dict,
    driver_colors: dict[str, str] = None,
    driver_labels: dict[str, str] = None
) -> go.Figure | None:
    """
    Build dual-axis Plotly chart overlaying Track Temperature (°C) and Driver Lap Times.
    Highlights rain crossover windows and rain intensity.
    """
    if not weather_data or "laps_weather_df" not in weather_data:
        return None

    laps_w_df = weather_data["laps_weather_df"]
    driver_laps = weather_data.get("driver_laps", {})
    stats = weather_data.get("stats", {})

    # CHANGE (#210): Still plot driver lap-time pace traces when TrackTemp weather
    # data is empty (e.g. 2018-2022 Jolpica-F1 sessions); only return None if both
    # weather and driver lap pace are absent.
    has_weather = laps_w_df is not None and not laps_w_df.empty
    has_driver_laps = any(df is not None and not df.empty for df in driver_laps.values())
    if not has_weather and not has_driver_laps:
        return None

    # Dual-axis layout: primary y-axis holds driver lap times (s); secondary y-axis
    # holds Track Temperature (°C) when weather sensors exist (omitted cleanly on
    # 2018-2022 Jolpica-F1 sessions where TrackTemp is empty, #210).
    fig = make_subplots(specs=[[{"secondary_y": True}]])

    # 1. Plot Track Temperature on Secondary Y-axis (only when non-null sensor samples exist)
    if has_weather and "TrackTemp" in laps_w_df.columns and not laps_w_df["TrackTemp"].isna().all():
        fig.add_trace(
            go.Scatter(
                x=laps_w_df["LapNumber"],
                y=laps_w_df["TrackTemp"],
                mode="lines",
                name="Track Temp (°C)",
                line=dict(color="#FF5722", width=3),
                fill="tozeroy",
                fillcolor="rgba(255, 87, 34, 0.08)",
                hovertemplate="<b>Lap %{x}</b><br>Track Temp: %{y:.1f}°C<extra></extra>",
            ),
            secondary_y=True,
        )

    # 2. Plot Driver Lap Times on Primary Y-axis
    colors = driver_colors or {}
    labels = driver_labels or {}

    for drv, df_drv in driver_laps.items():
        if df_drv.empty:
            continue

        clr = colors.get(drv, "#00E5FF")
        lbl = labels.get(drv, drv)

        fig.add_trace(
            go.Scatter(
                x=df_drv["LapNumber"],
                y=df_drv["LapTime_s"],
                mode="lines+markers",
                name=f"{lbl} Pace",
                line=dict(color=clr, width=2),
                marker=dict(size=6, color=clr),
                hovertemplate=f"<b>{lbl}</b><br>Lap %{{x}}<br>Lap Time: %{{y:.3f}}s<extra></extra>",
            ),
            secondary_y=False,
        )

    # 3. Add Rain Crossover Vlines
    crossover_laps = stats.get("crossover_laps", [])
    for lap_crossover in crossover_laps:
        fig.add_vline(
            x=lap_crossover,
            line=dict(color="#00E5FF", width=2, dash="dash"),
            annotation_text=f"☔ Rain Crossover L{lap_crossover}",
            annotation_position="top left",
            annotation_font=dict(color="#00E5FF", size=11),
        )

    # 4. Highlight wet laps shading if rainfall was detected
    if has_weather and "Rainfall" in laps_w_df.columns:
        wet_df = laps_w_df[laps_w_df["Rainfall"] == True]
        if not wet_df.empty:
            for _, r_row in wet_df.iterrows():
                l_num = r_row["LapNumber"]
                fig.add_vrect(
                    x0=l_num - 0.5,
                    x1=l_num + 0.5,
                    fillcolor="rgba(0, 191, 255, 0.12)",
                    layer="below",
                    line_width=0,
                )

    fig.update_layout(
        title=dict(
            text="<b>Track Temperature & Weather Impact Correlation</b>",
            font=dict(size=16, color="#ffffff", family="Inter, sans-serif"),
        ),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(15,15,20,0.6)",
        font=dict(color="#e8e8e8", family="Inter, sans-serif"),
        margin=dict(l=60, r=60, t=60, b=50),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
            bgcolor="rgba(0,0,0,0.5)",
        ),
        hovermode="x unified",
    )

    fig.update_xaxes(
        title_text="Lap Number",
        gridcolor="rgba(128,128,128,0.2)",
        zerolinecolor="rgba(128,128,128,0.2)",
    )

    fig.update_yaxes(
        title_text="Lap Time (seconds)",
        gridcolor="rgba(128,128,128,0.2)",
        zerolinecolor="rgba(128,128,128,0.2)",
        secondary_y=False,
    )

    fig.update_yaxes(
        title_text="Track Temperature (°C)",
        gridcolor="rgba(255, 87, 34, 0.15)",
        secondary_y=True,
    )

    return fig


# Review notes (#154), merged from the former code_review_issue_154.md:
#  - The horizontal legend (5 entries once drivers are highlighted) used to draw over the chart
#    title when rendered to PNG; it now sits centred below the plot with a larger bottom margin.
#    build_weather_correlation_fig uses the same placement with fewer entries and was left as is.
#  - The scatter plots PaceAdjusted_s (falling back to LapTime_s) on a "Pace-Adjusted Lap Time
#    (s)" axis so points and trend curve share one scale; the raw lap time stays in the hover.
def build_track_evolution_fig(
    evolution_data: dict,
    driver_colors: dict[str, str] = None,
    driver_labels: dict[str, str] = None
) -> go.Figure | None:
    """
    Build dual-axis Plotly chart scattering every car's flyer lap over elapsed
    session time, overlaid with the track evolution trend curve and the track
    temperature profile.
    """
    if not evolution_data or "laps" not in evolution_data:
        return None

    laps = evolution_data["laps"]
    trend = evolution_data.get("trend", {})
    temp_profile = evolution_data.get("temp_profile")
    stats = evolution_data.get("stats", {})

    if laps is None or laps.empty:
        return None

    colors = driver_colors or {}
    labels = driver_labels or {}

    fig = make_subplots(specs=[[{"secondary_y": True}]])

    # 1. Track temperature profile on the secondary axis (drawn first, sits behind)
    if temp_profile is not None and not temp_profile.empty:
        fig.add_trace(
            go.Scatter(
                x=temp_profile["SessionMinutes"],
                y=temp_profile["TrackTemp"],
                mode="lines",
                name="Track Temp (°C)",
                line=dict(color="#FF5722", width=2, dash="dot"),
                fill="tozeroy",
                fillcolor="rgba(255, 87, 34, 0.06)",
                hovertemplate="<b>%{x:.1f} min</b><br>Track Temp: %{y:.1f}°C<extra></extra>",
            ),
            secondary_y=True,
        )

    # 2. Field-wide flyer lap scatter — highlighted drivers keep their team colour,
    #    everyone else is muted so the evolution trend stays readable. Laps are
    #    plotted pace-adjusted (driver fixed effects removed) so the scatter is on
    #    the same scale the trend was fitted on; the raw lap time is in the hover.
    y_col = "PaceAdjusted_s" if "PaceAdjusted_s" in laps.columns else "LapTime_s"
    highlighted = [d for d in labels.keys() if d in set(laps["Driver"].unique())]
    field = laps[~laps["Driver"].isin(highlighted)]

    if not field.empty:
        fig.add_trace(
            go.Scatter(
                x=field["SessionMinutes"],
                y=field[y_col],
                mode="markers",
                name="Field Flyers",
                marker=dict(size=5, color="rgba(160,160,170,0.45)"),
                text=field["Driver"],
                customdata=field["LapTime_s"],
                hovertemplate="<b>%{text}</b><br>%{x:.1f} min<br>Adjusted: %{y:.3f}s<br>Actual: %{customdata:.3f}s<extra></extra>",
            ),
            secondary_y=False,
        )

    for drv in highlighted:
        df_drv = laps[laps["Driver"] == drv]
        if df_drv.empty:
            continue
        clr = colors.get(drv, "#00E5FF")
        lbl = labels.get(drv, drv)
        fig.add_trace(
            go.Scatter(
                x=df_drv["SessionMinutes"],
                y=df_drv[y_col],
                mode="markers",
                name=f"{lbl} Flyers",
                marker=dict(size=9, color=clr, line=dict(color="#ffffff", width=1)),
                customdata=df_drv["LapTime_s"],
                hovertemplate=f"<b>{lbl}</b><br>%{{x:.1f}} min<br>Adjusted: %{{y:.3f}}s<br>Actual: %{{customdata:.3f}}s<extra></extra>",
            ),
            secondary_y=False,
        )

    # 3. Track evolution trend curve
    curve_x = trend.get("curve_x")
    curve_y = trend.get("curve_y")
    if curve_x is not None and curve_y is not None and len(curve_x) > 0:
        ramp = stats.get("ramp_rate_ms_per_min")
        ramp_lbl = f"Track Evolution ({ramp:+.0f} ms/min)" if ramp is not None else "Track Evolution"
        fig.add_trace(
            go.Scatter(
                x=curve_x,
                y=curve_y,
                mode="lines",
                name=ramp_lbl,
                line=dict(color="#00E676", width=4),
                hovertemplate="<b>%{x:.1f} min</b><br>Trend pace: %{y:.3f}s<extra></extra>",
            ),
            secondary_y=False,
        )

    fig.update_layout(
        title=dict(
            text="<b>Track Evolution & Grip Improvement Ramp</b>",
            font=dict(size=16, color="#ffffff", family="Inter, sans-serif"),
        ),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(15,15,20,0.6)",
        font=dict(color="#e8e8e8", family="Inter, sans-serif"),
        margin=dict(l=60, r=60, t=60, b=100),
        # Legend sits below the plot: with up to five entries it is wide enough
        # to collide with the title when placed above the chart.
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.18,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(0,0,0,0.5)",
        ),
        hovermode="closest",
    )

    fig.update_xaxes(
        title_text="Elapsed Session Time (minutes)",
        gridcolor="rgba(128,128,128,0.2)",
        zerolinecolor="rgba(128,128,128,0.2)",
    )

    fig.update_yaxes(
        title_text="Pace-Adjusted Lap Time (s)",
        gridcolor="rgba(128,128,128,0.2)",
        zerolinecolor="rgba(128,128,128,0.2)",
        secondary_y=False,
    )

    fig.update_yaxes(
        title_text="Track Temperature (°C)",
        gridcolor="rgba(255, 87, 34, 0.15)",
        showgrid=False,
        secondary_y=True,
    )

    return fig

def build_multi_year_comparison_fig(
    multi_year_data: dict,
    color1: str = "#FF8700",
    color2: str = "#00E5FF"
) -> go.Figure | None:
    """
    Build dual-subplot Plotly figure comparing speed profiles (km/h) and continuous time delta (s)
    across two different seasons / technical regulation eras.
    """
    if not multi_year_data or "grid" not in multi_year_data:
        return None

    grid = multi_year_data["grid"]
    speed1 = multi_year_data["speed1"]
    speed2 = multi_year_data["speed2"]
    time_delta = multi_year_data.get("time_delta")
    stats = multi_year_data.get("stats", {})

    lbl1 = stats.get("label1", "Era 1")
    lbl2 = stats.get("label2", "Era 2")

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.1,
        subplot_titles=(
            f"<b>Speed Telemetry Profile ({lbl1} vs {lbl2})</b>",
            f"<b>Continuous Time Delta (Δ s per meter)</b>"
        )
    )

    # 1. Speed Traces (Subplot 1)
    fig.add_trace(
        go.Scatter(
            x=grid,
            y=speed1,
            mode="lines",
            name=lbl1,
            line=dict(color=color1, width=2.5),
            hovertemplate=f"<b>{lbl1}</b><br>Dist: %{{x:.0f}}m<br>Speed: %{{y:.1f}} km/h<extra></extra>",
        ),
        row=1, col=1
    )

    fig.add_trace(
        go.Scatter(
            x=grid,
            y=speed2,
            mode="lines",
            name=lbl2,
            line=dict(color=color2, width=2.5, dash="dash"),
            hovertemplate=f"<b>{lbl2}</b><br>Dist: %{{x:.0f}}m<br>Speed: %{{y:.1f}} km/h<extra></extra>",
        ),
        row=1, col=1
    )

    # 2. Time Delta Trace (Subplot 2)
    if time_delta is not None:
        fig.add_trace(
            go.Scatter(
                x=grid,
                y=time_delta,
                mode="lines",
                name=f"Δ Time ({lbl1} - {lbl2})",
                line=dict(color="#00E676", width=2),
                fill="tozeroy",
                fillcolor="rgba(0, 230, 118, 0.12)",
                hovertemplate=f"<b>Δ Time</b><br>Dist: %{{x:.0f}}m<br>Delta: %{{y:+.3f}}s<extra></extra>",
            ),
            row=2, col=1
        )

    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(15,15,20,0.6)",
        font=dict(color="#e8e8e8", family="Inter, sans-serif"),
        margin=dict(l=60, r=40, t=50, b=50),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
            bgcolor="rgba(0,0,0,0.5)",
        ),
        hovermode="x unified",
        height=520,
    )

    fig.update_xaxes(
        gridcolor="rgba(128,128,128,0.2)",
        zerolinecolor="rgba(128,128,128,0.2)",
        row=1, col=1
    )
    fig.update_xaxes(
        title_text="Track Distance (meters)",
        gridcolor="rgba(128,128,128,0.2)",
        zerolinecolor="rgba(128,128,128,0.2)",
        row=2, col=1
    )

    fig.update_yaxes(
        title_text="Speed (km/h)",
        gridcolor="rgba(128,128,128,0.2)",
        zerolinecolor="rgba(128,128,128,0.2)",
        row=1, col=1
    )
    fig.update_yaxes(
        title_text="Delta (seconds)",
        gridcolor="rgba(128,128,128,0.2)",
        zerolinecolor="rgba(128,128,128,0.2)",
        row=2, col=1
    )

    return fig


def build_braking_efficiency_fig(
    win1, win2, driver1: str, driver2: str | None, colour1: str, colour2: str | None,
    apex_dist: float, fmt_func1=None, fmt_func2=None
):
    """
    Build a 3-row Plotly figure comparing braking efficiency:
    1. Speed vs Distance to Apex
    2. Brake % vs Distance to Apex
    3. Longitudinal Deceleration (G) vs Distance to Apex
    """
    fig = make_subplots(
        rows=3, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        subplot_titles=("<b>Speed (km/h)</b>", "<b>Brake Pressure (%)</b>", "<b>Longitudinal Deceleration (G)</b>")
    )

    def _add_traces(df, drv: str, col: str, drv_label: str):
        """Add one driver's speed, brake % (with the initial braking point) and longitudinal G, all against distance to the apex."""
        if df is None or df.empty or not {"Distance", "Speed", "Time"}.issubset(df.columns):
            return
        
        df = df.copy()
        df["DistToApex"] = df["Distance"] - apex_dist
        
        # Calculate deceleration (G)
        if pd.api.types.is_timedelta64_dtype(df["Time"]):
            dt = df["Time"].dt.total_seconds().diff()
        else:
            dt = pd.to_numeric(df["Time"], errors="coerce").diff()
            
        dv = df["Speed"].diff() / 3.6
        dt = dt.replace(0, np.nan)
        accel_ms2 = dv / dt
        df["G_Force"] = (accel_ms2 / 9.81).rolling(window=3, min_periods=1, center=True).mean().clip(-6.0, 2.5)

        # 1. Speed
        fig.add_trace(go.Scatter(
            x=df["DistToApex"], y=df["Speed"],
            mode="lines", line=dict(color=col, width=2.5),
            name=drv_label, legendgroup=drv,
            hovertemplate=f"<b>{drv_label}</b><br>Dist to Apex: %{{x:.0f}} m<br>Speed: %{{y:.0f}} km/h<extra></extra>"
        ), row=1, col=1)

        # 2. Brake %
        if "Brake" in df.columns:
            brake_thresh = 0 if df["Brake"].max() <= 1.0 else 5
            brake_vals = df["Brake"] * 100 if df["Brake"].max() <= 1.0 else df["Brake"]
                
            fig.add_trace(go.Scatter(
                x=df["DistToApex"], y=brake_vals,
                mode="lines", line=dict(color=col, width=2.5),
                name=drv_label, legendgroup=drv, showlegend=False,
                hovertemplate=f"<b>{drv_label}</b><br>Dist to Apex: %{{x:.0f}} m<br>Brake: %{{y:.0f}}%<extra></extra>"
            ), row=2, col=1)

            # Initial braking point marker on brake chart
            pre_apex = df[df["DistToApex"] <= 0]
            brake_active = pre_apex[pre_apex["Brake"] > brake_thresh]
            if not brake_active.empty:
                init_pt = brake_active.iloc[0]
                init_val = init_pt["Brake"] * 100 if df["Brake"].max() <= 1.0 else init_pt["Brake"]
                fig.add_trace(go.Scatter(
                    x=[init_pt["DistToApex"]], y=[init_val],
                    mode="markers", marker=dict(symbol="x", size=9, color=col, line=dict(color="white", width=1)),
                    name=f"{drv_label} Brake Point", legendgroup=drv, showlegend=False,
                    hovertemplate=f"<b>{drv_label} Initial Brake</b><br>Dist to Apex: %{{x:.0f}} m<extra></extra>"
                ), row=2, col=1)

        # 3. Deceleration
        fig.add_trace(go.Scatter(
            x=df["DistToApex"], y=df["G_Force"],
            mode="lines", line=dict(color=col, width=2.5),
            name=drv_label, legendgroup=drv, showlegend=False,
            hovertemplate=f"<b>{drv_label}</b><br>Dist to Apex: %{{x:.0f}} m<br>Decel: %{{y:.2f}} G<extra></extra>"
        ), row=3, col=1)

    label1 = fmt_func1(driver1) if fmt_func1 else driver1
    _add_traces(win1, driver1, colour1, label1)

    if win2 is not None and driver2 and colour2:
        label2 = fmt_func2(driver2) if fmt_func2 else driver2
        _add_traces(win2, driver2, colour2, label2)

    fig.update_layout(
        height=620,
        margin=dict(l=40, r=40, t=60, b=40),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.05, xanchor="right", x=1)
    )

    # Add a vertical line at apex (DistToApex = 0)
    for i in range(1, 4):
        fig.add_vline(x=0, line_dash="dash", line_color="rgba(255,255,255,0.4)", row=i, col=1)
        fig.update_xaxes(
            gridcolor="rgba(128,128,128,0.2)",
            zerolinecolor="rgba(128,128,128,0.4)",
            row=i, col=1
        )
        if i == 3:
            fig.update_xaxes(title_text="Distance relative to Apex (m)", row=i, col=1)

    fig.update_yaxes(gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.2)", row=1, col=1)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.2)", range=[0, 105], row=2, col=1)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.4)", range=[-6, 2.5], row=3, col=1)

    return fig


def build_traction_exit_fig(
    win1: pd.DataFrame | None,
    win2: pd.DataFrame | None,
    driver1: str,
    driver2: str | None,
    colour1: str,
    colour2: str | None,
    apex_dist: float,
    fmt_func1=None,
    fmt_func2=None
) -> go.Figure | None:
    """
    Build a 3-row Plotly figure comparing corner exit traction & throttle pick-up dynamics:
    1. Throttle Application (%) vs Distance from Apex (with marked full throttle and hesitation points)
    2. Speed (km/h) vs Distance from Apex
    3. Longitudinal Acceleration (G) vs Distance from Apex
    """
    if win1 is None or win1.empty or not {"Distance", "Speed", "Time"}.issubset(win1.columns):
        return None

    fig = make_subplots(
        rows=3, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        subplot_titles=(
            "<b>Throttle Position (%) & Modulation Events</b>",
            "<b>Exit Speed Profile (km/h)</b>",
            "<b>Longitudinal Acceleration (G) — Traction Drive</b>"
        )
    )

    from src.data.loader import _calculate_traction_metrics

    def _add_traces(df: pd.DataFrame, drv: str, col: str, drv_label: str):
        """Add one driver's throttle curve (with first-throttle, full-throttle and lift markers), speed and longitudinal G after the apex."""
        if df is None or df.empty or not {"Distance", "Speed", "Time"}.issubset(df.columns):
            return

        m = _calculate_traction_metrics(df, apex_dist)
        df_proc = m.get("df_processed")
        if df_proc is None or df_proc.empty:
            return

        # 1. Throttle curve
        if "Throttle_Pct" in df_proc.columns:
            fig.add_trace(go.Scatter(
                x=df_proc["DistToApex"], y=df_proc["Throttle_Pct"],
                mode="lines", line=dict(color=col, width=2.5),
                name=drv_label, legendgroup=drv,
                hovertemplate=f"<b>{drv_label}</b><br>Dist from Apex: %{{x:.0f}} m<br>Throttle: %{{y:.1f}}%<extra></extra>"
            ), row=1, col=1)

            # Initial throttle marker
            if m.get("dist_to_initial_throttle") is not None:
                fig.add_trace(go.Scatter(
                    x=[m["dist_to_initial_throttle"]], y=[5.0],
                    mode="markers",
                    marker=dict(symbol="circle", size=8, color=col, line=dict(color="white", width=1.5)),
                    name=f"{drv_label} Initial Throttle", legendgroup=drv, showlegend=False,
                    hovertemplate=f"<b>{drv_label} Initial Throttle</b><br>Dist: %{{x:.1f}} m post-apex<extra></extra>"
                ), row=1, col=1)

            # Full throttle marker
            if m.get("dist_to_full_throttle") is not None:
                fig.add_trace(go.Scatter(
                    x=[m["dist_to_full_throttle"]], y=[100.0],
                    mode="markers+text",
                    marker=dict(symbol="star", size=12, color=col, line=dict(color="white", width=1)),
                    text=[f"{drv_label} 100%"],
                    textposition="top center",
                    textfont=dict(size=10, color=col),
                    name=f"{drv_label} 100% Throttle", legendgroup=drv, showlegend=False,
                    hovertemplate=f"<b>{drv_label} 100% Full Throttle</b><br>Dist: %{{x:.1f}} m post-apex<br>Speed: {m.get('full_throttle_speed', 0):.0f} km/h<extra></extra>"
                ), row=1, col=1)

            # Hesitation / lift markers
            hesitations = m.get("hesitations", [])
            if hesitations:
                h_x = [h["dist_to_apex"] for h in hesitations]
                h_y = [h["throttle_before"] - h["throttle_drop"] for h in hesitations]
                h_text = [f"Lift -{h['throttle_drop']:.1f}%" for h in hesitations]
                fig.add_trace(go.Scatter(
                    x=h_x, y=h_y,
                    mode="markers",
                    marker=dict(symbol="x", size=11, color="#FF5252", line=dict(width=2.5, color="#FF5252")),
                    name=f"{drv_label} Hesitation", legendgroup=drv, showlegend=False,
                    hovertemplate=f"<b>{drv_label} Hesitation / Modulation</b><br>Dist: %{{x:.1f}} m<br>Drop: %{{text}}<extra></extra>",
                    text=h_text
                ), row=1, col=1)

        # 2. Speed profile
        fig.add_trace(go.Scatter(
            x=df_proc["DistToApex"], y=df_proc["Speed"],
            mode="lines", line=dict(color=col, width=2.5),
            name=drv_label, legendgroup=drv, showlegend=False,
            hovertemplate=f"<b>{drv_label}</b><br>Dist from Apex: %{{x:.0f}} m<br>Speed: %{{y:.0f}} km/h<extra></extra>"
        ), row=2, col=1)

        # 3. Longitudinal Acceleration (G)
        if "G_Force" in df_proc.columns:
            fig.add_trace(go.Scatter(
                x=df_proc["DistToApex"], y=df_proc["G_Force"],
                mode="lines", line=dict(color=col, width=2.5),
                name=drv_label, legendgroup=drv, showlegend=False,
                hovertemplate=f"<b>{drv_label}</b><br>Dist from Apex: %{{x:.0f}} m<br>Accel: %{{y:.2f}} G<extra></extra>"
            ), row=3, col=1)

    label1 = fmt_func1(driver1) if fmt_func1 else driver1
    _add_traces(win1, driver1, colour1, label1)

    if win2 is not None and driver2 and colour2:
        label2 = fmt_func2(driver2) if fmt_func2 else driver2
        _add_traces(win2, driver2, colour2, label2)

    fig.update_layout(
        height=620,
        margin=dict(l=40, r=40, t=60, b=40),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.05, xanchor="right", x=1)
    )

    for i in range(1, 4):
        fig.add_vline(x=0, line_dash="dash", line_color="rgba(255,255,255,0.4)", row=i, col=1)
        fig.update_xaxes(
            gridcolor="rgba(128,128,128,0.2)",
            zerolinecolor="rgba(128,128,128,0.4)",
            row=i, col=1
        )
        if i == 3:
            fig.update_xaxes(title_text="Distance relative to Apex (m)", row=i, col=1)

    fig.update_yaxes(gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.2)", range=[0, 108], row=1, col=1)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.2)", row=2, col=1)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.4)", range=[-1.5, 3.0], row=3, col=1)

    return fig


def build_gear_shift_fig(
    gear_data1: dict, gear_data2: dict | None,
    driver1: str, driver2: str | None,
    colour1: str, colour2: str | None,
    fmt_func1=None, fmt_func2=None
) -> go.Figure:
    """
    Build a 2-row Plotly figure comparing gear shift strategies:
    1. Engine RPM vs Track Distance with Shift Event Markers
    2. Gear Usage Distribution (% of Lap Distance in Gears 1-8)
    """
    label1 = fmt_func1(driver1) if fmt_func1 else driver1
    label2 = fmt_func2(driver2) if (fmt_func2 and driver2) else (driver2 if driver2 else "")

    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=False,
        vertical_spacing=0.14,
        subplot_titles=(
            "<b>Engine RPM Operating Curve & Shift Points</b>",
            "<b>Gear Usage Distribution (% of Lap Distance)</b>"
        ),
        row_heights=[0.58, 0.42]
    )

    # 1. RPM traces on Row 1
    df1 = gear_data1.get("df_processed") if gear_data1 else None
    if df1 is not None and not df1.empty and {"Distance", "RPM"}.issubset(df1.columns):
        fig.add_trace(go.Scatter(
            x=df1["Distance"], y=df1["RPM"],
            mode="lines", line=dict(color=colour1, width=2.2),
            name=f"{label1} RPM", legendgroup=driver1,
            hovertemplate=f"<b>{label1}</b><br>Distance: %{{x:.0f}} m<br>RPM: %{{y:.0f}}<extra></extra>"
        ), row=1, col=1)

        # Upshift markers
        shifts1 = gear_data1.get("shifts_df")
        if shifts1 is not None and not shifts1.empty:
            upshifts1 = shifts1[shifts1["type"] == "upshift"]
            if not upshifts1.empty:
                normal1 = upshifts1[~upshifts1["is_short_shift"]]
                if not normal1.empty:
                    fig.add_trace(go.Scatter(
                        x=normal1["Distance"], y=normal1["RPM"],
                        mode="markers",
                        marker=dict(symbol="circle", size=6, color=colour1, line=dict(color="#ffffff", width=1)),
                        name=f"{label1} Upshifts", legendgroup=driver1,
                        hovertemplate=f"<b>{label1} Upshift</b><br>Dist: %{{x:.0f}} m<br>RPM: %{{y:.0f}}<br>Gear: %{{customdata[0]}} ➔ %{{customdata[1]}}<extra></extra>",
                        customdata=np.stack((normal1["from_gear"], normal1["to_gear"]), axis=-1)
                    ), row=1, col=1)

                short1 = upshifts1[upshifts1["is_short_shift"]]
                if not short1.empty:
                    fig.add_trace(go.Scatter(
                        x=short1["Distance"], y=short1["RPM"],
                        mode="markers",
                        marker=dict(symbol="diamond", size=9, color="#ffd700", line=dict(color=colour1, width=1.5)),
                        name=f"{label1} Short-Shift", legendgroup=driver1,
                        hovertemplate=f"<b>{label1} Short-Shift (Traction)</b><br>Dist: %{{x:.0f}} m<br>RPM: %{{y:.0f}}<br>Gear: %{{customdata[0]}} ➔ %{{customdata[1]}}<extra></extra>",
                        customdata=np.stack((short1["from_gear"], short1["to_gear"]), axis=-1)
                    ), row=1, col=1)

    # Driver 2 on Row 1
    if gear_data2 is not None and driver2 and colour2:
        df2 = gear_data2.get("df_processed")
        if df2 is not None and not df2.empty and {"Distance", "RPM"}.issubset(df2.columns):
            fig.add_trace(go.Scatter(
                x=df2["Distance"], y=df2["RPM"],
                mode="lines", line=dict(color=colour2, width=2.2),
                name=f"{label2} RPM", legendgroup=driver2,
                hovertemplate=f"<b>{label2}</b><br>Distance: %{{x:.0f}} m<br>RPM: %{{y:.0f}}<extra></extra>"
            ), row=1, col=1)

            shifts2 = gear_data2.get("shifts_df")
            if shifts2 is not None and not shifts2.empty:
                upshifts2 = shifts2[shifts2["type"] == "upshift"]
                if not upshifts2.empty:
                    normal2 = upshifts2[~upshifts2["is_short_shift"]]
                    if not normal2.empty:
                        fig.add_trace(go.Scatter(
                            x=normal2["Distance"], y=normal2["RPM"],
                            mode="markers",
                            marker=dict(symbol="circle", size=6, color=colour2, line=dict(color="#ffffff", width=1)),
                            name=f"{label2} Upshifts", legendgroup=driver2,
                            hovertemplate=f"<b>{label2} Upshift</b><br>Dist: %{{x:.0f}} m<br>RPM: %{{y:.0f}}<br>Gear: %{{customdata[0]}} ➔ %{{customdata[1]}}<extra></extra>",
                            customdata=np.stack((normal2["from_gear"], normal2["to_gear"]), axis=-1)
                        ), row=1, col=1)

                    short2 = upshifts2[upshifts2["is_short_shift"]]
                    if not short2.empty:
                        fig.add_trace(go.Scatter(
                            x=short2["Distance"], y=short2["RPM"],
                            mode="markers",
                            marker=dict(symbol="diamond", size=9, color="#ffd700", line=dict(color=colour2, width=1.5)),
                            name=f"{label2} Short-Shift", legendgroup=driver2,
                            hovertemplate=f"<b>{label2} Short-Shift (Traction)</b><br>Dist: %{{x:.0f}} m<br>RPM: %{{y:.0f}}<br>Gear: %{{customdata[0]}} ➔ %{{customdata[1]}}<extra></extra>",
                            customdata=np.stack((short2["from_gear"], short2["to_gear"]), axis=-1)
                        ), row=1, col=1)

    # 2. Gear Usage Distribution on Row 2 (Gears 1 to 8)
    gears = [f"Gear {g}" for g in range(1, 9)]
    dist1 = [gear_data1.get("gear_distribution", {}).get(g, 0.0) for g in range(1, 9)] if gear_data1 else [0.0] * 8
    
    fig.add_trace(go.Bar(
        y=gears, x=dist1,
        orientation="h",
        name=label1,
        marker=dict(color=colour1),
        legendgroup=driver1,
        showlegend=False,
        hovertemplate=f"<b>{label1}</b><br>%{{y}}: %{{x:.1f}}% of lap<extra></extra>"
    ), row=2, col=1)

    if gear_data2 is not None and driver2 and colour2:
        dist2 = [gear_data2.get("gear_distribution", {}).get(g, 0.0) for g in range(1, 9)]
        fig.add_trace(go.Bar(
            y=gears, x=dist2,
            orientation="h",
            name=label2,
            marker=dict(color=colour2),
            legendgroup=driver2,
            showlegend=False,
            hovertemplate=f"<b>{label2}</b><br>%{{y}}: %{{x:.1f}}% of lap<extra></extra>"
        ), row=2, col=1)

    fig.update_layout(
        height=680,
        barmode="group",
        margin=dict(l=50, r=40, t=60, b=40),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="right", x=1)
    )

    fig.update_xaxes(title_text="Track Distance (m)", gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.2)", row=1, col=1)
    fig.update_yaxes(title_text="Engine RPM", gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.2)", row=1, col=1)

    fig.update_xaxes(title_text="% of Lap Distance", gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.2)", range=[0, 100], row=2, col=1)
    fig.update_yaxes(title_text="Gear Ratio", gridcolor="rgba(128,128,128,0.2)", zerolinecolor="rgba(128,128,128,0.2)", row=2, col=1)

    return fig


# ── Speed Trap & Intermediate Velocity Radar Breakdown ─────────────────────

def build_speed_trap_radar_fig(
    speed_data: dict,
    selected_drivers: list[str],
    driver_colours: list[str] | dict[str, str],
    fmt_func=None,
    include_grid_max: bool = True
) -> go.Figure | None:
    """
    Construct a 4-axis polar radar chart comparing drivers across SpeedST, SpeedI1, SpeedI2, and SpeedFL.
    """
    if not speed_data or not speed_data.get("has_data"):
        return None

    df = speed_data.get("drivers_df")
    if df is None or df.empty:
        return None

    sensor_keys = ["SpeedST", "SpeedI1", "SpeedI2", "SpeedFL"]
    sensor_labels = ["Speed Trap (ST)", "Intermediate 1 (I1)", "Intermediate 2 (I2)", "Finish Line (FL)"]
    categories = sensor_labels + [sensor_labels[0]]

    fig = go.Figure()

    all_speeds = []
    for s in sensor_keys:
        if s in df.columns:
            vals = df[s].dropna()
            if not vals.empty:
                all_speeds.extend(vals.tolist())

    if not all_speeds:
        return None

    min_speed = max(0, float(np.floor(min(all_speeds) / 10) * 10) - 10)
    max_speed = float(np.ceil(max(all_speeds) / 10) * 10) + 10

    # Grid max benchmark
    if include_grid_max:
        grid_max_vals = []
        for s in sensor_keys:
            if s in df.columns and df[s].notna().any():
                grid_max_vals.append(float(df[s].max()))
            else:
                grid_max_vals.append(min_speed)
        grid_max_closed = grid_max_vals + [grid_max_vals[0]]

        fig.add_trace(go.Scatterpolar(
            r=grid_max_closed,
            theta=categories,
            fill="none",
            name="Grid Maximum",
            line=dict(color="rgba(255,215,0,0.5)", width=2, dash="dash"),
            hovertemplate="<b>Grid Maximum</b><br>%{theta}: %{r:.1f} km/h<extra></extra>",
        ))

    # Convert colours to dict if list
    if isinstance(driver_colours, list):
        col_map = dict(zip(selected_drivers, driver_colours))
    else:
        col_map = driver_colours or {}

    for drv in selected_drivers:
        drv_str = str(drv)
        drv_row = df[df["Driver"] == drv_str]
        if drv_row.empty:
            continue

        row = drv_row.iloc[0]
        speeds = []
        for s in sensor_keys:
            val = row[s] if s in row and pd.notna(row[s]) else min_speed
            speeds.append(float(val))

        speeds_closed = speeds + [speeds[0]]
        drv_col = col_map.get(drv_str, "#00E5FF")
        drv_label = fmt_func(drv_str) if fmt_func else drv_str

        # Hex to rgba fill
        fill_col = drv_col
        if fill_col.startswith("#") and len(fill_col) == 7:
            r_c = int(fill_col[1:3], 16)
            g_c = int(fill_col[3:5], 16)
            b_c = int(fill_col[5:7], 16)
            fill_col = f"rgba({r_c},{g_c},{b_c},0.2)"

        fig.add_trace(go.Scatterpolar(
            r=speeds_closed,
            theta=categories,
            fill="toself",
            fillcolor=fill_col,
            name=drv_label,
            line=dict(color=drv_col, width=2.5),
            hovertemplate=f"<b>{drv_label}</b><br>%{{theta}}: %{{r:.1f}} km/h<extra></extra>",
        ))

    fig.update_layout(
        polar=dict(
            radialaxis=dict(
                visible=True,
                range=[min_speed, max_speed],
                gridcolor="rgba(128,128,128,0.2)",
                linecolor="rgba(128,128,128,0.2)",
                tickfont=dict(size=10, color="rgba(255,255,255,0.6)"),
                angle=45,
            ),
            angularaxis=dict(
                gridcolor="rgba(128,128,128,0.2)",
                linecolor="rgba(128,128,128,0.2)",
                tickfont=dict(size=12, color="rgba(255,255,255,0.85)"),
            ),
            bgcolor="rgba(0,0,0,0)",
        ),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=480,
        margin=dict(l=40, r=40, t=40, b=40),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.05,
            xanchor="center",
            x=0.5,
            font=dict(size=11)
        ),
    )

    return fig


def build_speed_trap_bar_fig(
    speed_data: dict,
    group_by: str = "Constructor",
    metric_type: str = "Max"
) -> go.Figure | None:
    """
    Construct a grouped bar chart comparing timing trap velocities across constructors or power units.
    """
    if not speed_data or not speed_data.get("has_data"):
        return None

    if group_by == "PowerUnit":
        df = speed_data.get("power_unit_summary")
        x_col = "PowerUnit"
        title_text = "Power Unit Speed Trap Comparison"
    else:
        df = speed_data.get("constructor_summary")
        x_col = "Team"
        title_text = "Constructor Speed Trap Comparison"

    if df is None or df.empty or x_col not in df.columns:
        return None

    sensor_map = [
        ("SpeedST", "Speed Trap (ST)", "#FF1744"),
        ("SpeedI1", "Intermediate 1 (I1)", "#00E5FF"),
        ("SpeedI2", "Intermediate 2 (I2)", "#76FF03"),
        ("SpeedFL", "Finish Line (FL)", "#FFD600"),
    ]

    suffix = "_Max" if metric_type == "Max" else "_Mean"
    fig = go.Figure()

    all_vals = []
    for s_key, s_label, col in sensor_map:
        col_name = f"{s_key}{suffix}"
        if col_name in df.columns and df[col_name].notna().any():
            vals = df[col_name].dropna().tolist()
            all_vals.extend(vals)
            fig.add_trace(go.Bar(
                x=df[x_col],
                y=df[col_name],
                name=s_label,
                marker=dict(color=col),
                hovertemplate=f"<b>%{{x}}</b><br>{s_label} ({metric_type}): %{{y:.1f}} km/h<extra></extra>",
            ))

    if not all_vals:
        return None

    y_min = max(0, float(np.floor(min(all_vals) / 10) * 10) - 20)
    y_max = float(np.ceil(max(all_vals) / 10) * 10) + 10

    fig.update_layout(
        barmode="group",
        height=450,
        margin=dict(l=50, r=30, t=50, b=50),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.04,
            xanchor="right",
            x=1,
            font=dict(size=11),
        ),
        xaxis=dict(
            gridcolor="rgba(128,128,128,0.2)",
            tickangle=-25 if len(df) > 5 else 0,
        ),
        yaxis=dict(
            title_text=f"Velocity ({metric_type} km/h)",
            range=[y_min, y_max],
            gridcolor="rgba(128,128,128,0.2)",
            zerolinecolor="rgba(128,128,128,0.2)",
        ),
    )

    return fig


# ── Intra-Team Teammate Battle & Qualifying Delta Matrix ───────────────────

def build_teammate_matrix_fig(
    teammate_data: dict,
    mode: str = "Qualifying"
) -> go.Figure | None:
    """
    Construct a horizontal diverging bar chart of intra-team teammate deltas across constructors.
    Supports mode='Qualifying' (single-lap gap) and mode='Race Pace' (median clean-air pace delta).
    """
    if not teammate_data or not teammate_data.get("has_data"):
        return None

    pairs = teammate_data.get("pairs", [])
    if not pairs:
        return None

    teams = []
    deltas = []
    colours = []
    text_labels = []
    customdata = []

    for p in pairs:
        t_name = p.get("team", "Unknown")
        t_col = p.get("team_colour", "#00E5FF")
        d1 = p.get("driver1", {})
        d2 = p.get("driver2", {})

        if mode == "Race Pace":
            val = p.get("race_pace_delta_s")
            if val is None:
                continue
            faster_drv = d1.get("code") if val >= 0 else d2.get("code")
            trailing_drv = d2.get("code") if val >= 0 else d1.get("code")
            val_abs = abs(val)
            pct_str = "—"
            bar_text = f"{faster_drv} (-{val_abs:.3f} s/lap)"
        else:
            val = p.get("qual_delta_s")
            if val is None:
                continue
            faster_drv = p.get("faster_driver", d1.get("code", "D1"))
            trailing_drv = p.get("trailing_driver", d2.get("code", "D2"))
            val_abs = abs(val)
            pct = p.get("qual_delta_pct")
            pct_str = f"{pct:.2f}" if pct is not None else "0.0"
            bar_text = f"{faster_drv} (-{val_abs:.3f}s | -{pct_str}%)"

        teams.append(t_name)
        deltas.append(val_abs)
        colours.append(t_col)
        text_labels.append(bar_text)

        customdata.append([
            faster_drv,
            trailing_drv,
            pct_str,
            f"{p.get('s1_advantage')} (+{p.get('s1_delta', 0.0):.3f}s)",
            f"{p.get('s2_advantage')} (+{p.get('s2_delta', 0.0):.3f}s)",
            f"{p.get('s3_advantage')} (+{p.get('s3_delta', 0.0):.3f}s)",
            p.get("sector_dominance", "—"),
            d1.get("median_race_pace_str", "—"),
            d2.get("median_race_pace_str", "—"),
            d1.get("pos", "—"),
            d2.get("pos", "—"),
            d1.get("best_lap_str", "—"),
            d2.get("best_lap_str", "—"),
        ])

    if not teams:
        return None

    # Reverse list so top constructor appears at top of Y axis
    teams.reverse()
    deltas.reverse()
    colours.reverse()
    text_labels.reverse()
    customdata.reverse()

    fig = go.Figure()

    if mode == "Race Pace":
        htemplate = (
            "<b>%{y}</b><br>"
            "Faster Race Pace: <b>%{customdata[0]}</b> (%{customdata[7]})<br>"
            "Trailing Pace: %{customdata[1]} (%{customdata[8]})<br>"
            "Pace Advantage: <b>-%{x:.3f} s/lap</b><br>"
            "Race Positions: P%{customdata[9]} vs P%{customdata[10]}<extra></extra>"
        )
        x_title = "Median Race Pace Advantage (s/lap)"
    else:
        htemplate = (
            "<b>%{y}</b><br>"
            "Faster Teammate: <b>%{customdata[0]}</b> (%{customdata[11]})<br>"
            "Trailing Teammate: %{customdata[1]} (%{customdata[12]})<br>"
            "Qualifying Gap: <b>-%{x:.3f}s</b> (-%{customdata[2]}%)<br>"
            "Sector Dominance: %{customdata[6]}<br>"
            "S1: %{customdata[3]} | S2: %{customdata[4]} | S3: %{customdata[5]}<extra></extra>"
        )
        x_title = "Qualifying Lap Time Advantage (Seconds)"

    fig.add_trace(go.Bar(
        y=teams,
        x=deltas,
        orientation="h",
        marker=dict(
            color=colours,
            line=dict(color="rgba(255,255,255,0.2)", width=1),
        ),
        text=text_labels,
        textposition="outside",
        textfont=dict(size=11, color="#ffffff"),
        cliponaxis=False,
        customdata=customdata,
        hovertemplate=htemplate,
    ))

    max_delta = max(deltas) if deltas else 1.0
    x_max = max_delta * 1.35 if max_delta > 0 else 1.0

    chart_height = max(360, len(teams) * 40 + 60)

    fig.update_layout(
        height=chart_height,
        margin=dict(l=140, r=90, t=30, b=40),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(
            title_text=x_title,
            range=[0, x_max],
            gridcolor="rgba(128,128,128,0.2)",
            zeroline=True,
            zerolinecolor="rgba(128,128,128,0.5)",
            zerolinewidth=1.5,
        ),
        yaxis=dict(
            tickfont=dict(size=12, color="#ffffff"),
            gridcolor="rgba(128,128,128,0.1)",
        ),
        showlegend=False,
    )

    return fig


# Review notes (#189), merged from the former code_review_issue_189.md: active_drivers
# filtering recognises driver aliases (abbreviation or car number) and stops are sorted
# NaN-safely, matching the ranking in _build_pit_transit_data.
def build_pit_loss_fig(
    transit_data: dict,
    driver1: str | None = None,
    driver2: str | None = None,
    compare: bool = False,
) -> go.Figure | None:
    """
    Construct an interactive stacked horizontal bar chart visualising the breakdown
    of pit loss into:
      1. In-Lap Push Delta (Amber)
      2. Pit Lane Transit Duration (Cyan)
      3. Out-Lap Cold Tyre Warm-up Delta (Purple)
    Supports driver comparison or full-grid pit stop analysis.
    """
    if not transit_data or not transit_data.get("has_data"):
        return None

    all_stops = transit_data.get("all_stops", [])
    if not all_stops:
        return None

    if compare and (driver1 or driver2):
        active_drivers = {str(d).strip() for d in [driver1, driver2] if d}
        driver_meta = transit_data.get("driver_meta", {})
        for d in list(active_drivers):
            m = driver_meta.get(d, {})
            if m.get("abbr"):
                active_drivers.add(m["abbr"])
            if m.get("num"):
                active_drivers.add(m["num"])
        stops = [s for s in all_stops if str(s.get("driver", "")).strip() in active_drivers]
        if not stops:
            stops = all_stops
    else:
        stops = all_stops

    if not stops:
        return None

    # Sort stops so the most efficient / lowest net pit loss is at the top
    def _chart_stop_sort_key(s):
        """Sort key: lowest net pit loss, then shortest pit-lane time, then earliest lap (missing values last)."""
        loss = s.get("net_pit_loss_s")
        lane = s.get("pit_lane_time_s")
        v_loss = float(loss) if (loss is not None and not pd.isna(loss)) else 9999.0
        v_lane = float(lane) if (lane is not None and not pd.isna(lane)) else 9999.0
        return (v_loss, v_lane, s.get("in_lap", 0))

    sorted_stops = sorted(stops, key=_chart_stop_sort_key)

    labels = []
    in_deltas = []
    transit_times = []
    out_deltas = []
    custom_in = []
    custom_transit = []
    custom_out = []

    for s in sorted_stops:
        drv = s.get("driver", "UNK")
        stop_num = s.get("stop_num", 1)
        in_lap = s.get("in_lap", 0)
        out_lap = s.get("out_lap", in_lap + 1)
        lbl = f"{drv} S{stop_num} (L{in_lap})"
        labels.append(lbl)

        in_delta = max(0.0, s["in_lap_delta_s"]) if s.get("in_lap_delta_s") is not None else 0.0
        transit = max(0.0, s["pit_lane_time_s"]) if s.get("pit_lane_time_s") is not None else (s.get("pit_duration_s") or 0.0)
        out_delta = max(0.0, s["out_lap_delta_s"]) if s.get("out_lap_delta_s") is not None else 0.0

        in_deltas.append(in_delta)
        transit_times.append(transit)
        out_deltas.append(out_delta)

        in_time_str = f"{s['in_lap_time_s']:.2f}s" if s.get("in_lap_time_s") is not None else "N/A"
        base_time_str = f"{s['baseline_lap_s']:.2f}s" if s.get("baseline_lap_s") is not None else "N/A"
        old_cmp = s.get("old_compound", "?")
        new_cmp = s.get("new_compound", "?")
        pit_dur_str = f"{s['pit_duration_s']:.2f}s" if s.get("pit_duration_s") is not None else "N/A"
        out_time_str = f"{s['out_lap_time_s']:.2f}s" if s.get("out_lap_time_s") is not None else "N/A"
        s1_str = f"{s['out_lap_s1_delta_s']:+.2f}s" if s.get("out_lap_s1_delta_s") is not None else "N/A"
        s2_str = f"{s['out_lap_s2_delta_s']:+.2f}s" if s.get("out_lap_s2_delta_s") is not None else "N/A"
        s3_str = f"{s['out_lap_s3_delta_s']:+.2f}s" if s.get("out_lap_s3_delta_s") is not None else "N/A"
        net_loss_str = f"{s['net_pit_loss_s']:.2f}s" if s.get("net_pit_loss_s") is not None else "N/A"

        custom_in.append([in_time_str, base_time_str, old_cmp, new_cmp])
        custom_transit.append([pit_dur_str, f"L{in_lap}", f"L{out_lap}"])
        custom_out.append([out_time_str, base_time_str, s1_str, s2_str, s3_str, net_loss_str])

    fig = go.Figure()

    # 1. In-Lap Push Delta (Amber)
    fig.add_trace(go.Bar(
        y=labels,
        x=in_deltas,
        name="In-Lap Push Delta",
        orientation="h",
        marker=dict(
            color="#F59E0B",
            line=dict(color="rgba(255,255,255,0.15)", width=1),
        ),
        customdata=custom_in,
        hovertemplate=(
            "<b>%{y}</b><br>"
            "Phase: In-Lap Push / Entry Delta<br>"
            "In-Lap Time: %{customdata[0]}<br>"
            "Baseline Pace: %{customdata[1]}<br>"
            "In-Lap Push Delta: <b>+%{x:.2f}s</b><br>"
            "Compound Change: %{customdata[2]} → %{customdata[3]}<extra></extra>"
        ),
    ))

    # 2. Pit Lane Transit Duration (Cyan)
    fig.add_trace(go.Bar(
        y=labels,
        x=transit_times,
        name="Pit Lane Transit",
        orientation="h",
        marker=dict(
            color="#06B6D4",
            line=dict(color="rgba(255,255,255,0.15)", width=1),
        ),
        customdata=custom_transit,
        hovertemplate=(
            "<b>%{y}</b><br>"
            "Phase: Pit Lane Transit Duration<br>"
            "Transit Time (In→Out): <b>%{x:.2f}s</b><br>"
            "Stationary Stop Duration: %{customdata[0]}<br>"
            "Laps: %{customdata[1]} → %{customdata[2]}<extra></extra>"
        ),
    ))

    # 3. Out-Lap Cold Tyre Warm-up Delta (Purple)
    fig.add_trace(go.Bar(
        y=labels,
        x=out_deltas,
        name="Out-Lap Warm-up Delta",
        orientation="h",
        marker=dict(
            color="#8B5CF6",
            line=dict(color="rgba(255,255,255,0.15)", width=1),
        ),
        customdata=custom_out,
        hovertemplate=(
            "<b>%{y}</b><br>"
            "Phase: Out-Lap Cold Tyre Warm-up Delta<br>"
            "Out-Lap Time: %{customdata[0]}<br>"
            "Baseline Pace: %{customdata[1]}<br>"
            "Warm-up Delta: <b>+%{x:.2f}s</b><br>"
            "Sector Deltas: S1 %{customdata[2]} | S2 %{customdata[3]} | S3 %{customdata[4]}<br>"
            "Net Total Pit Loss: <b>%{customdata[5]}</b><extra></extra>"
        ),
    ))

    chart_height = max(380, len(labels) * 38 + 90)

    fig.update_layout(
        barmode="stack",
        height=chart_height,
        margin=dict(l=140, r=40, t=50, b=40),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(
            title_text="Cumulative Pit Loss Duration (Seconds)",
            gridcolor="rgba(128,128,128,0.2)",
            zeroline=True,
            zerolinecolor="rgba(128,128,128,0.5)",
        ),
        yaxis=dict(
            autorange="reversed",
            tickfont=dict(size=12, color="#ffffff"),
            gridcolor="rgba(128,128,128,0.1)",
        ),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
            font=dict(color="#ffffff", size=11),
            bgcolor="rgba(0,0,0,0)",
        ),
    )

    return fig






# ── Weekend Multi-Session Progression Chart (Issue #156) ──────────────────────
# CHANGE (#156): new figure builder. Two stacked rows share the session axis:
#   row 1 — fastest lap per session, marker coloured by the compound it was set on
#   row 2 — step chart of the change vs the previous session (green = quicker)

def build_weekend_progression_fig(
    progression: dict,
    colour: str = "#E8002D",
    title: str = "",
) -> go.Figure | None:
    """Build the lap-time evolution + session-delta step chart for a race weekend."""
    if not progression or not progression.get("sessions"):
        return None
    sessions = [s for s in progression["sessions"] if s.get("fastest_s") is not None]
    if not sessions:
        return None

    labels = [s["label"] for s in sessions]
    times = [s["fastest_s"] for s in sessions]
    # Compound colours come from the single canonical dict (never a new inline one).
    marker_cols = [
        COMPOUND_COLOURS.get(s["fastest_compound"], COMPOUND_COLOURS["UNKNOWN"])["fill"] for s in sessions
    ]
    hover = [
        f"{s['label']}<br>{int(t // 60)}:{t % 60:06.3f}<br>{s['fastest_compound']}"
        + (f"<br>+{s['gap_to_field_s']:.3f}s to session best" if s.get("gap_to_field_s") is not None else "")
        for s, t in zip(sessions, times)
    ]

    fig = make_subplots(
        rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.1, row_heights=[0.62, 0.38],
        subplot_titles=("Fastest lap per session", "Change vs previous session"),
    )
    fig.add_trace(
        go.Scatter(
            x=labels, y=times, mode="lines+markers", name="Fastest lap",
            line=dict(color=colour, width=2),
            marker=dict(size=13, color=marker_cols, line=dict(color=colour, width=2)),
            hovertext=hover, hoverinfo="text",
        ),
        row=1, col=1,
    )

    # Step chart: hv shape holds each delta flat until the next session.
    deltas = [s.get("delta_prev_s") for s in sessions]
    step_x = [l for l, d in zip(labels, deltas) if d is not None]
    step_y = [d for d in deltas if d is not None]
    if step_y:
        fig.add_trace(
            go.Scatter(
                x=step_x, y=step_y, mode="lines+markers", name="Δ vs previous",
                line=dict(color=colour, width=2, shape="hv"),
                marker=dict(size=9, color=["#00E676" if d < 0 else "#FF5252" for d in step_y]),
                hovertemplate="%{x}<br>%{y:+.3f} s<extra></extra>",
            ),
            row=2, col=1,
        )
        fig.add_hline(y=0, line=dict(color="rgba(150,150,150,0.5)", dash="dot"), row=2, col=1)

    fig.update_yaxes(title_text="Lap time (s)", row=1, col=1)
    fig.update_yaxes(title_text="Δ (s)", row=2, col=1)
    fig.update_layout(
        title=title, height=520, showlegend=False,
        margin=dict(l=50, r=20, t=60, b=40),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


# ── Clean Air vs Dirty Air Pace Chart (Issue #157) ────────────────────────────
# CHANGE (#157): new figure builder. One trace per traffic zone so the legend doubles as
# a zone key; DRS / Battle laps use diamonds as the "DRS zone" markers, and a dotted
# line marks the driver's clean-air median pace.

_TRAFFIC_ZONE_STYLE = {
    "Clean Air":    dict(colour="#00E676", symbol="circle"),
    "Dirty Air":    dict(colour="#FFB300", symbol="circle"),
    "DRS / Battle": dict(colour="#FF5252", symbol="diamond"),
}


def build_dirty_air_fig(driver_result: dict, title: str = "") -> go.Figure | None:
    """Scatter lap pace (trend-corrected) by lap number, coloured by traffic zone."""
    if not driver_result or driver_result.get("laps") is None or driver_result["laps"].empty:
        return None
    laps = driver_result["laps"]

    fig = go.Figure()
    for zone, style in _TRAFFIC_ZONE_STYLE.items():
        z = laps[laps["Zone"] == zone]
        if z.empty:
            continue
        fig.add_trace(go.Scatter(
            x=z["LapNumber"], y=z["adj"], mode="markers", name=zone,
            marker=dict(size=10 if zone == "DRS / Battle" else 8, color=style["colour"], symbol=style["symbol"]),
            customdata=np.column_stack([z["t"], z["GapUsed"].fillna(-1)]),
            hovertemplate=(f"Lap %{{x}}<br>{zone}<br>Adj. pace %{{y:.3f}} s<br>"
                           "Raw %{customdata[0]:.3f} s<br>Gap ahead %{customdata[1]:.2f} s<extra></extra>"),
        ))

    clean_med = driver_result.get("clean_median_s")
    if clean_med is not None:
        fig.add_hline(y=clean_med, line=dict(color="#00E676", dash="dot", width=1),
                      annotation_text="Clean-air median", annotation_position="top left")

    fig.update_layout(
        title=title, height=380, margin=dict(l=50, r=20, t=50, b=40),
        xaxis_title="Lap", yaxis_title="Trend-corrected lap time (s)",
        legend=dict(orientation="h", y=-0.2),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


# ── Telemetry Latent Space 3D Projection (Issue #171) ─────────────────────────
# CHANGE (#171): new figure builder for the Brag Video section's "Latent Space Manifold
# inspector". The lap's latent trajectory z(t) is drawn in 3-D, coloured by speed, with the
# highlight moments as labelled markers, so the PCA structure behind the video can be inspected.

def build_latent_space_projection_fig(latent_data: dict, moments: list[dict] | None = None) -> go.Figure | None:
    """3-D Plotly view of the PCA latent trajectory (z1, z2, z3), coloured by speed."""
    if not latent_data or latent_data.get("z") is None:
        return None
    z = latent_data["z"]
    # With fewer than 3 components pad with zeros so the 3-D scene still renders.
    z3 = np.column_stack([z, np.zeros((len(z), max(0, 3 - z.shape[1])))])[:, :3]
    var = latent_data.get("explained_variance", [])
    axis_names = [f"z{i + 1} ({v * 100:.0f}%)" for i, v in enumerate(var[:3])] + ["z", "z", "z"]

    fig = go.Figure(go.Scatter3d(
        x=z3[:, 0], y=z3[:, 1], z=z3[:, 2], mode="lines+markers", name="Latent trajectory",
        line=dict(color=latent_data["speed"], colorscale="Turbo", width=5),
        marker=dict(size=2, color=latent_data["speed"], colorscale="Turbo",
                    colorbar=dict(title="km/h", thickness=12)),
        customdata=np.column_stack([latent_data["distance"], latent_data["speed"]]),
        hovertemplate="%{customdata[0]:.0f} m<br>%{customdata[1]:.0f} km/h<extra></extra>",
    ))
    if moments:
        idx = [int(np.clip(np.searchsorted(latent_data["t"], m["t_s"]), 0, len(z3) - 1)) for m in moments]
        fig.add_trace(go.Scatter3d(
            x=z3[idx, 0], y=z3[idx, 1], z=z3[idx, 2], mode="markers+text", name="Brag moments",
            text=[m["label"] for m in moments], textposition="top center",
            marker=dict(size=7, color="#FFD700", symbol="diamond"),
        ))
    fig.update_layout(
        height=480, margin=dict(l=0, r=0, t=30, b=0), showlegend=False,
        scene=dict(xaxis_title=axis_names[0], yaxis_title=axis_names[1], zaxis_title=axis_names[2]),
        paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


# ── Multi-Strategy Race Timeline Comparison (Issue #196) ──────────────────────
# CHANGE (#196): new figure builder for the strategy simulator. Top: cumulative race
# time delta of every simulated plan against the reference (fastest) plan, with pit
# markers. Bottom: a stint Gantt per plan in the canonical compound colours.

_STRATEGY_LINE_COLOURS = ["#FF8700", "#00D2BE", "#E8002D", "#9B59B6", "#FFD700", "#64C4FF"]


def build_strategy_timeline_fig(sims: dict, reference: str | None = None, title: str = "") -> go.Figure | None:
    """Cumulative race-time delta vs the reference plan plus a per-plan stint Gantt."""
    if not sims:
        return None
    names = list(sims.keys())
    ref_name = reference if reference in sims else min(names, key=lambda n: sims[n]["total_time_s"])
    ref = sims[ref_name]
    ref_cum = dict(zip(ref["lap_numbers"], ref["cumulative"]))

    fig = make_subplots(
        rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.12, row_heights=[0.65, 0.35],
        subplot_titles=(f"Cumulative race time Δ vs {ref_name}  (positive = behind)", "Stint plan"),
    )
    for i, name in enumerate(names):
        sim = sims[name]
        col = _STRATEGY_LINE_COLOURS[i % len(_STRATEGY_LINE_COLOURS)]
        xs = [l for l in sim["lap_numbers"] if l in ref_cum]
        ys = [c - ref_cum[l] for l, c in zip(sim["lap_numbers"], sim["cumulative"]) if l in ref_cum]
        dash = "dot" if name.startswith("Actual") else ("dash" if name.startswith("Re-opt") else "solid")
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode="lines", name=name, legendgroup=name,
            line=dict(color=col, width=2.4, dash=dash),
            customdata=np.column_stack([sim["compound"][:len(xs)], sim["tyre_age"][:len(xs)]]) if xs else None,
            hovertemplate=(f"{name}<br>Lap %{{x}}<br>Δ %{{y:+.2f}} s"
                           "<br>%{customdata[0]} · age %{customdata[1]}<extra></extra>"),
        ), row=1, col=1)
        pit_y = [y for x, y in zip(xs, ys) if x in sim["pit_laps"]]
        pit_x = [x for x in xs if x in sim["pit_laps"]]
        if pit_x:
            fig.add_trace(go.Scatter(
                x=pit_x, y=pit_y, mode="markers", showlegend=False, legendgroup=name,
                marker=dict(symbol="triangle-down", size=11, color=col, line=dict(color="#ffffff", width=1)),
                hovertemplate=f"{name}<br>Pit lap %{{x}}<extra></extra>",
            ), row=1, col=1)

        # Gantt row: one bar per stint.
        lap0 = sim["lap_numbers"][0] - 1 if sim["lap_numbers"] else 0
        for cmp, n in zip(sim["compounds"], sim["stint_lengths"]):
            pal = COMPOUND_COLOURS.get(str(cmp).upper(), COMPOUND_COLOURS["UNKNOWN"])
            fig.add_trace(go.Bar(
                y=[name], x=[n], base=[lap0 + 0.5], orientation="h", showlegend=False,
                marker=dict(color=pal["fill"], line=dict(color="rgba(0,0,0,0.35)", width=1)),
                text=[f"{pal['letter']} {n}"], textposition="inside", insidetextanchor="middle",
                textfont=dict(color=pal["text"], size=11),
                hovertemplate=f"{name}<br>{str(cmp).title()}: laps {lap0 + 1}–{lap0 + n}<extra></extra>",
            ), row=2, col=1)
            lap0 += n

    fig.add_hline(y=0, line=dict(color="rgba(150,150,150,0.5)", dash="dot"), row=1, col=1)
    fig.update_yaxes(title_text="Δ race time (s)", row=1, col=1)
    fig.update_yaxes(autorange="reversed", row=2, col=1)
    fig.update_xaxes(title_text="Lap", row=2, col=1)
    fig.update_layout(
        title=title, height=560 + 18 * max(len(names) - 3, 0), barmode="overlay",
        margin=dict(l=50, r=20, t=70, b=40),
        legend=dict(orientation="h", y=1.12, x=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def build_deg_matrix_fig(models: dict, max_age: int = 40) -> go.Figure | None:
    """Modelled zero-fuel lap time vs tyre age for each dry compound (cliff marked)."""
    if not models:
        return None
    fig = go.Figure()
    ages = np.arange(1, max_age + 1)
    for cmp, m in models.items():
        pal = COMPOUND_COLOURS.get(cmp, COMPOUND_COLOURS["UNKNOWN"])
        y = _compound_lap_time(m, ages)
        fig.add_trace(go.Scatter(
            x=ages, y=y, mode="lines", name=f"{cmp.title()}" + (" (est.)" if m["source"] == "estimated" else ""),
            line=dict(color=pal["fill"], width=2.4, dash="dash" if m["source"] == "estimated" else "solid"),
            hovertemplate=f"{cmp.title()}<br>Age %{{x}}<br>%{{y:.3f}} s<extra></extra>",
        ))
        if m["cliff"] <= max_age:
            fig.add_vline(x=m["cliff"], line=dict(color=pal["fill"], dash="dot", width=1))
    fig.update_layout(
        height=340, margin=dict(l=50, r=20, t=30, b=40),
        xaxis_title="Tyre age (laps)", yaxis_title="Zero-fuel lap time (s)",
        legend=dict(orientation="h", y=1.12, x=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


# ── Driver Driving Style DNA & Apex Aggression Spider Radar (#197) ───────────
# ── Review notes (#197) ──
# 6-axis polar spider radar comparing Driver 1 (and optionally Driver 2) against a
# session reference benchmark envelope on a 0–100 normalised scale.

def build_driving_style_dna_fig(
    dna1: dict | None,
    dna2: dict | None = None,
    driver1: str = "Driver 1",
    driver2: str | None = None,
    colour1: str = "#FF8700",
    colour2: str | None = "#00D2BE",
    fmt_func1=None,
    fmt_func2=None,
    benchmark: list[float] | None = None,
) -> go.Figure | None:
    """Construct a 6-axis polar spider radar figure for Driver Driving Style DNA."""
    if not dna1 or not dna1.get("scores"):
        return None

    axis_labels = dna1.get("axis_labels") or [lbl for _, lbl in DNA_AXES]
    if len(axis_labels) != 6:
        return None
    categories = list(axis_labels) + [axis_labels[0]]

    fig = go.Figure()

    # Reference benchmark envelope trace
    bench_vals = benchmark if (benchmark and len(benchmark) == 6) else _build_dna_benchmark_envelope(dna1, dna2)
    bench_closed = list(bench_vals) + [bench_vals[0]]
    fig.add_trace(go.Scatterpolar(
        r=bench_closed,
        theta=categories,
        fill="none",
        name="Reference Benchmark",
        line=dict(color="rgba(255,215,0,0.55)", width=1.8, dash="dash"),
        hovertemplate="<b>Reference Benchmark</b><br>%{theta}: %{r:.1f} / 100<extra></extra>",
    ))

    def _rgba_fill(hex_col: str, alpha: float = 0.22) -> str:
        if isinstance(hex_col, str) and hex_col.startswith("#") and len(hex_col) == 7:
            try:
                r_c = int(hex_col[1:3], 16)
                g_c = int(hex_col[3:5], 16)
                b_c = int(hex_col[5:7], 16)
                return f"rgba({r_c},{g_c},{b_c},{alpha})"
            except ValueError:
                pass
        return f"rgba(255,135,0,{alpha})"

    drv1_label = fmt_func1(driver1) if callable(fmt_func1) else str(driver1)
    scores1 = list(dna1["scores"])[:6]
    scores1_closed = scores1 + [scores1[0]]
    col1 = colour1 or "#FF8700"
    fig.add_trace(go.Scatterpolar(
        r=scores1_closed,
        theta=categories,
        fill="toself",
        fillcolor=_rgba_fill(col1, 0.24),
        name=f"{drv1_label} ({dna1.get('archetype', 'DNA')})",
        line=dict(color=col1, width=2.8),
        marker=dict(size=7, color=col1),
        hovertemplate=f"<b>{drv1_label}</b><br>%{{theta}}: <b>%{{r:.1f}}</b> / 100<extra></extra>",
    ))

    if dna2 and dna2.get("scores") and driver2:
        drv2_label = fmt_func2(driver2) if callable(fmt_func2) else (fmt_func1(driver2) if callable(fmt_func1) else str(driver2))
        scores2 = list(dna2["scores"])[:6]
        if len(scores2) == 6:
            scores2_closed = scores2 + [scores2[0]]
            col2 = colour2 or "#00D2BE"
            fig.add_trace(go.Scatterpolar(
                r=scores2_closed,
                theta=categories,
                fill="toself",
                fillcolor=_rgba_fill(col2, 0.20),
                name=f"{drv2_label} ({dna2.get('archetype', 'DNA')})",
                line=dict(color=col2, width=2.6, dash="solid"),
                marker=dict(size=7, color=col2, symbol="diamond"),
                hovertemplate=f"<b>{drv2_label}</b><br>%{{theta}}: <b>%{{r:.1f}}</b> / 100<extra></extra>",
            ))

    fig.update_layout(
        polar=dict(
            radialaxis=dict(
                visible=True,
                range=[0, 100],
                tickvals=[20, 40, 60, 80, 100],
                gridcolor="rgba(128,128,128,0.22)",
                linecolor="rgba(128,128,128,0.25)",
                tickfont=dict(size=10),
                angle=30,
            ),
            angularaxis=dict(
                gridcolor="rgba(128,128,128,0.22)",
                linecolor="rgba(128,128,128,0.28)",
                tickfont=dict(size=12),
                direction="clockwise",
            ),
            bgcolor="rgba(0,0,0,0)",
        ),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        height=490,
        margin=dict(l=55, r=55, t=45, b=40),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.06,
            xanchor="center",
            x=0.5,
            font=dict(size=11),
        ),
    )
    return fig



# ── Corner Geometry & Minimum-Radius Apex Trajectory Curvature (#198) ────────
# CHANGE (#198): racing line drawn as markers coloured by instantaneous radius of
# curvature (log scale: tight hairpins red/orange, open sweepers blue), with the
# official corner markers and each driver's geometric apex (min-R point).
# ── Review notes (#198) ──
# The colour axis uses log10(R) because radii span ~15 m hairpins to the 1000 m
# straight cap; a linear scale paints every corner the same colour. Equal axis
# scaling keeps the track shape true, so apex offsets read correctly by eye.

_GEOM_RADIUS_TICKS = [20, 50, 100, 200, 500, 1000]


def build_corner_geometry_fig(
    geo1: dict | None,
    geo2: dict | None = None,
    driver1: str = "Driver 1",
    driver2: str | None = None,
    colour1: str = "#FF8700",
    colour2: str = "#00D2BE",
) -> go.Figure | None:
    """2D racing line coloured by radius of curvature, with corner markers and apexes."""
    if not geo1 or len(geo1.get("x", [])) < 2:
        return None

    fig = go.Figure()
    # Driver 1's line: one dot per 2 m sample, coloured by log10(radius) with
    # Turbo reversed (red = tight). The colourbar ticks are relabelled in metres.
    log_r = np.log10(np.asarray(geo1["radius"], dtype=float))
    speed = np.asarray(geo1.get("speed"), dtype=float)
    fig.add_trace(go.Scatter(
        x=geo1["x"], y=geo1["y"], mode="markers",
        marker=dict(
            size=4, color=log_r, colorscale="Turbo", reversescale=True,
            cmin=np.log10(_GEOM_RADIUS_TICKS[0]), cmax=np.log10(_GEOM_RADIUS_TICKS[-1]),
            colorbar=dict(
                title=dict(text="Radius (m)", side="right"),
                tickvals=[np.log10(t) for t in _GEOM_RADIUS_TICKS],
                ticktext=[str(t) for t in _GEOM_RADIUS_TICKS],
                thickness=12, len=0.75,
            ),
        ),
        customdata=np.column_stack([geo1["radius"], speed, geo1["s"]]),
        name=f"{driver1} line (R)",
        hovertemplate=(f"<b>{driver1}</b><br>R = %{{customdata[0]:.0f}} m"
                       "<br>Speed = %{customdata[1]:.0f} km/h<br>s = %{customdata[2]:.0f} m<extra></extra>"),
    ))

    # Driver 2 (Compare Mode): plain dotted line in their colour, for comparison
    if geo2 and len(geo2.get("x", [])) > 1:
        fig.add_trace(go.Scatter(
            x=geo2["x"], y=geo2["y"], mode="lines",
            line=dict(color=colour2, width=1.6, dash="dot"),
            name=f"{driver2 or 'Driver 2'} line", hoverinfo="skip",
        ))

    # official corner markers (open grey circles), labelled T1, T2, ...
    markers = [c for c in geo1["corners"] if c.get("marker_x") is not None]
    if markers:
        fig.add_trace(go.Scatter(
            x=[c["marker_x"] for c in markers], y=[c["marker_y"] for c in markers],
            mode="markers+text", text=[c["corner"] for c in markers], textposition="top center",
            textfont=dict(size=10),
            marker=dict(size=9, symbol="circle-open", color="rgba(128,128,128,0.9)", line=dict(width=2)),
            name="Official corner marker",
            hovertemplate="<b>%{text}</b> marker<extra></extra>",
        ))

    # each driver's geometric apex (tightest point of each corner) as a star
    for geo, col, drv in ((geo1, colour1, driver1), (geo2, colour2, driver2)):
        if not geo or not geo.get("corners"):
            continue
        cs = geo["corners"]
        fig.add_trace(go.Scatter(
            x=[c["apex_x"] for c in cs], y=[c["apex_y"] for c in cs], mode="markers",
            marker=dict(size=11, symbol="star", color=col, line=dict(width=1, color="white")),
            customdata=[[c["corner"], c["min_radius_m"], c["apex_speed_kmh"] or 0.0] for c in cs],
            name=f"{drv or 'Driver'} geometric apex",
            hovertemplate=(f"<b>{drv}</b> · %{{customdata[0]}} apex<br>R min = %{{customdata[1]:.0f}} m"
                           "<br>Apex speed = %{customdata[2]:.0f} km/h<extra></extra>"),
        ))

    fig.update_layout(
        height=560,
        margin=dict(l=10, r=10, t=40, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="center", x=0.5, font=dict(size=11)),
        xaxis=dict(visible=False),
        yaxis=dict(visible=False, scaleanchor="x", scaleratio=1),  # 1 m on x == 1 m on y
        hovermode="closest",
    )
    return fig


# ── Micro-Sector Speed Delta & Dominance Streamgraph (#199) ─────────────────
def _hex_rgba(hex_col: str, alpha: float) -> str:
    """'#RRGGBB' -> 'rgba(r,g,b,alpha)' for translucent fills; grey if unparsable."""
    h = str(hex_col).lstrip("#")
    if len(h) != 6:
        return f"rgba(128,128,128,{alpha})"
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"


def build_microsector_streamgraph_fig(md: dict | None, driver1: str, driver2: str,
                                      colour1: str = "#FF8700", colour2: str = "#00D2BE") -> go.Figure | None:
    """Three stacked panels on one distance axis.

    1. Speed delta ribbon (km/h): filled above zero in Driver 1's colour, below
       zero in Driver 2's.
    2. Cumulative time delta (ms): the same diverging fill; positive = Driver 1 ahead.
    3. 50 m micro-sector dominance bars: time gained in each bin, coloured by winner.
    Corner zones are shaded grey and labelled, DRS zones green, sector lines dashed.
    The hover on panel 1 shows gear, throttle, speed delta and time gained at that metre.
    """
    if not md or not md.get("bins"):
        return None
    g = md["grid"]
    x = g["dist"]
    # teammates share a team colour: give Driver 2 grey so the ribbon still diverges
    if colour1.lower() == colour2.lower():
        colour2 = "#9AA0A6"
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.05,
                        row_heights=[0.42, 0.34, 0.24])

    def _ribbon(y, row):
        # split one signed series into two filled areas: above zero (Driver 1
        # ahead/faster) and below zero (Driver 2), each in that driver's colour
        pos, neg = np.where(y > 0, y, 0.0), np.where(y < 0, y, 0.0)
        for arr, col, name in ((pos, colour1, driver1), (neg, colour2, driver2)):
            fig.add_trace(go.Scatter(
                x=x, y=arr, mode="lines", line=dict(width=0.6, color=col),
                fill="tozeroy", fillcolor=_hex_rgba(col, 0.45), name=f"{name} faster",
                legendgroup=name, showlegend=(row == 1), hoverinfo="skip",
            ), row=row, col=1)

    _ribbon(g["speed_delta"], 1)
    _ribbon(g["time_delta_ms"], 2)

    # Invisible line over panel 1 that carries all hover data, so the visible
    # fills can stay hover-free and one tooltip shows everything at that metre.
    def _fmt(a, nd=0):
        return np.where(np.isfinite(a), np.round(a, nd), np.nan)

    custom = np.column_stack([
        _fmt(g["speed1"]), _fmt(g["speed2"]), _fmt(g["gear1"]), _fmt(g["gear2"]),
        _fmt(g["throttle1"]), _fmt(g["throttle2"]), _fmt(g["time_delta_ms"]), _fmt(g["bin_gain_ms"], 1),
    ])
    fig.add_trace(go.Scatter(
        x=x, y=g["speed_delta"], mode="lines", line=dict(width=0, color="rgba(0,0,0,0)"),
        showlegend=False, customdata=custom, name="",
        hovertemplate=(
            "<b>%{x:.0f} m</b><br>"
            f"Speed Δ: %{{y:+.1f}} km/h<br>"
            f"{driver1}: %{{customdata[0]:.0f}} km/h · gear %{{customdata[2]:.0f}} · throttle %{{customdata[4]:.0f}}%<br>"
            f"{driver2}: %{{customdata[1]:.0f}} km/h · gear %{{customdata[3]:.0f}} · throttle %{{customdata[5]:.0f}}%<br>"
            f"Gap: %{{customdata[6]:+.0f}} ms ({driver1} ahead if +)<br>"
            "This 50 m: %{customdata[7]:+.1f} ms<extra></extra>"
        ),
    ), row=1, col=1)

    # panel 3: one bar per micro-sector, bar width = bin length, height = ms gained
    bins = md["bins"]
    fig.add_trace(go.Bar(
        x=[b["mid"] for b in bins], y=[b["gain_ms"] for b in bins],
        width=[(b["end"] - b["start"]) * 0.92 for b in bins],
        marker_color=[colour1 if b["dominant"] == 1 else colour2 if b["dominant"] == 2 else "rgba(150,150,150,0.6)" for b in bins],
        customdata=[[b["idx"], b["start"], b["end"], b["speed_delta"], (b["label"] or b["zone"]).upper()] for b in bins],
        hovertemplate=("<b>Micro-sector %{customdata[0]}</b> (%{customdata[1]:.0f}–%{customdata[2]:.0f} m, %{customdata[4]})<br>"
                       f"Time gained: %{{y:+.1f}} ms (+ = {driver1})<br>"
                       "Mean speed Δ: %{customdata[3]:+.1f} km/h<extra></extra>"),
        showlegend=False, name="",
    ), row=3, col=1)

    # background bands on all three panels: grey = corner zone, green = DRS zone
    for z in md.get("zones", []):
        fill = "rgba(46,204,113,0.13)" if z["kind"] == "drs" else "rgba(128,128,128,0.12)"
        for r in (1, 2, 3):
            fig.add_vrect(x0=z["start"], x1=z["end"], fillcolor=fill, line_width=0, layer="below", row=r, col=1)
        if z["label"]:
            fig.add_annotation(x=0.5 * (z["start"] + z["end"]), y=1.0, yref="y domain", xref="x",
                               text=z["label"], showarrow=False, yanchor="bottom",
                               font=dict(size=9, color="#2ecc71" if z["kind"] == "drs" else None), opacity=0.8)
    # dashed sector lines, labelled S2 / S3 on the bottom panel
    for k, sb in enumerate(md.get("sector_bounds", [])):
        for r in (1, 2, 3):
            fig.add_vline(x=sb, line=dict(dash="dash", width=1, color="rgba(160,160,160,0.7)"), row=r, col=1)
        fig.add_annotation(x=sb, y=1.0, yref="y3 domain", xref="x", text=f"S{k + 2}",
                           showarrow=False, xanchor="left", yanchor="top", font=dict(size=10), opacity=0.75)

    # Transparent backgrounds and no fixed font colour so the chart follows the
    # app's dark/light theme.
    grid_col = "rgba(128,128,128,0.18)"
    fig.update_xaxes(gridcolor=grid_col, zeroline=False)
    fig.update_xaxes(title_text="Lap distance (m)", row=3, col=1)
    fig.update_yaxes(gridcolor=grid_col, zerolinecolor="rgba(128,128,128,0.55)", zerolinewidth=1)
    fig.update_yaxes(title_text="Speed Δ (km/h)", row=1, col=1)
    fig.update_yaxes(title_text="Gap (ms)", row=2, col=1)
    fig.update_yaxes(title_text="Per 50 m (ms)", row=3, col=1)
    fig.update_layout(
        height=640, margin=dict(l=60, r=20, t=40, b=40),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        hovermode="closest", bargap=0,
        legend=dict(orientation="h", yanchor="bottom", y=1.03, xanchor="right", x=1),
    )
    return fig


# CHANGE (#200): 3-panel standing-start launch telemetry chart on a 0-10 s lights-out clock.
def build_launch_analysis_fig(
    launch1: dict | None,
    launch2: dict | None = None,
    driver1: str = "Driver 1",
    driver2: str | None = None,
    colour1: str = "#FF8700",
    colour2: str = "#00D2BE",
) -> go.Figure | None:
    """Build 3-panel standing-start launch telemetry chart (Speed, Throttle/Brake, RPM/Clutch Drop vs Time, #200)."""
    if not launch1 or "trace" not in launch1:
        return None

    tr1 = launch1["trace"]
    t1 = np.asarray(tr1.get("t_s", []), dtype=float)
    spd1 = np.asarray(tr1.get("speed_kmh", []), dtype=float)
    thr1 = np.asarray(tr1.get("throttle_pct", []), dtype=float)
    rpm1 = np.asarray(tr1.get("rpm", []), dtype=float)
    gear1 = np.asarray(tr1.get("gear", []), dtype=int)
    dist1 = np.asarray(tr1.get("dist_m", []), dtype=float)
    acc1 = np.asarray(tr1.get("accel_g", []), dtype=float)
    if len(t1) < 4 or len(spd1) != len(t1):
        return None

    # 1. Disambiguate teammate colours: teammates share a team hex, so fall back to
    #    neutral grey for Driver 2 to keep both launch traces visually distinct.
    has_d2 = bool(launch2 and "trace" in launch2 and driver2)
    if has_d2 and str(colour1).strip().lower() == str(colour2).strip().lower():
        colour2 = "#9AA0A6"

    # 2. Build 3-row shared-time layout on a common 0-10 s lights-out clock.
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.06,
        row_heights=[0.42, 0.28, 0.30],
        subplot_titles=(
            "Launch Speed Profile (km/h) & 100 / 200 km/h Milestones",
            "Dual-Clutch Bite-Point & Throttle Modulation (%)",
            "Engine RPM, Clutch Drop & Gear Shifts",
        ),
    )

    # 3. Resample Driver 2's speed and grid distance onto Driver 1's sample timestamps
    #    so hovering Driver 1 shows the instantaneous speed delta and metres lead (positive = D1 ahead).
    if has_d2:
        tr2 = launch2["trace"]
        t2 = np.asarray(tr2.get("t_s", []), dtype=float)
        spd2 = np.asarray(tr2.get("speed_kmh", []), dtype=float)
        thr2 = np.asarray(tr2.get("throttle_pct", []), dtype=float)
        rpm2 = np.asarray(tr2.get("rpm", []), dtype=float)
        gear2 = np.asarray(tr2.get("gear", []), dtype=int)
        dist2 = np.asarray(tr2.get("dist_m", []), dtype=float)
        acc2 = np.asarray(tr2.get("accel_g", []), dtype=float)
        spd2_on_1 = np.interp(t1, t2, spd2) if len(t2) else np.zeros_like(t1)
        dist2_on_1 = np.interp(t1, t2, dist2) if len(t2) else np.zeros_like(t1)
        custom1 = np.column_stack([dist1, gear1, acc1, spd1 - spd2_on_1, dist1 - dist2_on_1])
        hover1 = (
            f"<b>{driver1}</b> · t = %{{x:.2f}} s<br>"
            "Speed: <b>%{y:.1f} km/h</b> (Δ %{customdata[3]:+.1f} km/h)<br>"
            "Distance from grid: %{customdata[0]:.1f} m (Lead: %{customdata[4]:+.1f} m)<br>"
            "Gear: %{customdata[1]:.0f} · Long. Accel: %{customdata[2]:+.2f} G<extra></extra>"
        )
    else:
        custom1 = np.column_stack([dist1, gear1, acc1])
        hover1 = (
            f"<b>{driver1}</b> · t = %{{x:.2f}} s<br>"
            "Speed: <b>%{y:.1f} km/h</b><br>"
            "Distance from grid: %{customdata[0]:.1f} m<br>"
            "Gear: %{customdata[1]:.0f} · Long. Accel: %{customdata[2]:+.2f} G<extra></extra>"
        )

    # Row 1: Speed vs Time
    fig.add_trace(
        go.Scatter(
            x=t1,
            y=spd1,
            mode="lines",
            name=driver1,
            line=dict(color=colour1, width=2.8),
            customdata=custom1,
            hovertemplate=hover1,
        ),
        row=1,
        col=1,
    )

    # Row 2: Throttle vs Time
    fig.add_trace(
        go.Scatter(
            x=t1,
            y=thr1,
            mode="lines",
            name=f"{driver1} Throttle",
            showlegend=False,
            line=dict(color=colour1, width=2.3),
            customdata=np.column_stack([spd1, gear1]),
            hovertemplate=(
                f"<b>{driver1}</b> · t = %{{x:.2f}} s<br>"
                "Throttle: <b>%{y:.0f}%</b> · Speed: %{customdata[0]:.0f} km/h · Gear %{customdata[1]:.0f}<extra></extra>"
            ),
        ),
        row=2,
        col=1,
    )

    # Row 3: RPM vs Time
    fig.add_trace(
        go.Scatter(
            x=t1,
            y=rpm1,
            mode="lines",
            name=f"{driver1} RPM",
            showlegend=False,
            line=dict(color=colour1, width=2.3),
            customdata=np.column_stack([gear1, acc1, spd1]),
            hovertemplate=(
                f"<b>{driver1}</b> · t = %{{x:.2f}} s<br>"
                "RPM: <b>%{y:.0f}</b> · Gear %{customdata[0]:.0f}<br>"
                "Speed: %{customdata[2]:.0f} km/h · Long. Accel: %{customdata[1]:+.2f} G<extra></extra>"
            ),
        ),
        row=3,
        col=1,
    )

    # Secondary driver traces in Compare Mode
    if has_d2 and len(t2) >= 4:
        spd1_on_2 = np.interp(t2, t1, spd1)
        dist1_on_2 = np.interp(t2, t1, dist1)
        custom2 = np.column_stack([dist2, gear2, acc2, spd2 - spd1_on_2, dist2 - dist1_on_2])
        fig.add_trace(
            go.Scatter(
                x=t2,
                y=spd2,
                mode="lines",
                name=driver2,
                line=dict(color=colour2, width=2.5, dash="dash"),
                customdata=custom2,
                hovertemplate=(
                    f"<b>{driver2}</b> · t = %{{x:.2f}} s<br>"
                    "Speed: <b>%{y:.1f} km/h</b> (Δ %{customdata[3]:+.1f} km/h)<br>"
                    "Distance from grid: %{customdata[0]:.1f} m (Lead: %{customdata[4]:+.1f} m)<br>"
                    "Gear: %{customdata[1]:.0f} · Long. Accel: %{customdata[2]:+.2f} G<extra></extra>"
                ),
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=t2,
                y=thr2,
                mode="lines",
                name=f"{driver2} Throttle",
                showlegend=False,
                line=dict(color=colour2, width=2.1, dash="dash"),
                customdata=np.column_stack([spd2, gear2]),
                hovertemplate=(
                    f"<b>{driver2}</b> · t = %{{x:.2f}} s<br>"
                    "Throttle: <b>%{y:.0f}%</b> · Speed: %{customdata[0]:.0f} km/h · Gear %{customdata[1]:.0f}<extra></extra>"
                ),
            ),
            row=2,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=t2,
                y=rpm2,
                mode="lines",
                name=f"{driver2} RPM",
                showlegend=False,
                line=dict(color=colour2, width=2.1, dash="dash"),
                customdata=np.column_stack([gear2, acc2, spd2]),
                hovertemplate=(
                    f"<b>{driver2}</b> · t = %{{x:.2f}} s<br>"
                    "RPM: <b>%{y:.0f}</b> · Gear %{customdata[0]:.0f}<br>"
                    "Speed: %{customdata[2]:.0f} km/h · Long. Accel: %{customdata[1]:+.2f} G<extra></extra>"
                ),
            ),
            row=3,
            col=1,
        )

    # 4. Reference milestone lines at 100 km/h and 200 km/h on Panel 1
    for target_v, lbl in ((100.0, "100 km/h"), (200.0, "200 km/h")):
        fig.add_hline(
            y=target_v,
            line=dict(color="rgba(160,160,160,0.45)", width=1, dash="dot"),
            row=1,
            col=1,
        )

    # 5. Milestone diamond markers for 100 km/h and 200 km/h first crossings.
    #    Split times (t_0_100_s, t_0_200_s) are measured from car movement onset (t_move_s),
    #    so we add t_move_s to place each diamond on the lights-out (t = 0) x-axis.
    for l_dict, drv_lbl, col_hex in (
        [(launch1, driver1, colour1)] + ([(launch2, driver2, colour2)] if has_d2 else [])
    ):
        t_mv = float(l_dict.get("t_move_s") or 0.0)
        pts_x, pts_y, pts_txt = [], [], []
        if l_dict.get("t_0_100_s") is not None:
            pts_x.append(t_mv + float(l_dict["t_0_100_s"]))
            pts_y.append(100.0)
            pts_txt.append(f"{drv_lbl} 0–100: {l_dict['t_0_100_s']:.2f}s ({l_dict.get('d_0_100_m', 0):.1f}m)")
        if l_dict.get("t_0_200_s") is not None:
            pts_x.append(t_mv + float(l_dict["t_0_200_s"]))
            pts_y.append(200.0)
            pts_txt.append(f"{drv_lbl} 0–200: {l_dict['t_0_200_s']:.2f}s ({l_dict.get('d_0_200_m', 0):.1f}m)")
        if pts_x:
            fig.add_trace(
                go.Scatter(
                    x=pts_x,
                    y=pts_y,
                    mode="markers",
                    name=f"{drv_lbl} Milestones",
                    showlegend=False,
                    marker=dict(symbol="diamond", size=9, color=col_hex, line=dict(width=1.5, color="#ffffff")),
                    text=pts_txt,
                    hovertemplate="<b>%{text}</b><extra></extra>",
                ),
                row=1,
                col=1,
            )

    # 6. Turn 1 braking vertical reference line (Driver 1), drawn across all 3 panels
    #    when braking occurs within the 1.5-10.0 s launch window.
    t1_brk_s = launch1.get("t1_brake_time_s")
    t1_mv_s = float(launch1.get("t_move_s") or 0.0)
    if t1_brk_s is not None and 1.5 <= (t1_mv_s + float(t1_brk_s)) <= 10.0:
        x_brk = t1_mv_s + float(t1_brk_s)
        for r_idx in (1, 2, 3):
            fig.add_vline(
                x=x_brk,
                line=dict(color="rgba(231, 76, 60, 0.65)", width=1.3, dash="dashdot"),
                row=r_idx,
                col=1,
            )
        fig.add_annotation(
            x=x_brk,
            y=1.0,
            xref="x",
            yref="y domain",
            text=f"T1 Brake ({launch1.get('t1_brake_dist_m', 0):.0f} m)",
            showarrow=False,
            xanchor="right",
            yanchor="top",
            font=dict(size=10, color="#e74c3c"),
            bgcolor="rgba(0,0,0,0.35)",
        )

    grid_col = "rgba(128,128,128,0.18)"
    fig.update_xaxes(gridcolor=grid_col, zeroline=False, range=[0.0, 10.0])
    fig.update_xaxes(title_text="Elapsed Time from Lights Out (s)", row=3, col=1)
    fig.update_yaxes(gridcolor=grid_col, zeroline=False)
    fig.update_yaxes(title_text="Speed (km/h)", row=1, col=1)
    fig.update_yaxes(title_text="Throttle (%)", range=[-5, 106], row=2, col=1)
    fig.update_yaxes(title_text="Engine RPM", row=3, col=1)
    fig.update_layout(
        height=660,
        margin=dict(l=60, r=20, t=45, b=40),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.03, xanchor="right", x=1),
    )
    return fig


# ── Team Radio Timeline (#211) ────────────────────────────────────────────────
# Line colours for the race control events drawn behind the radio markers
_RADIO_EVENT_COLOURS = {
    "SAFETY CAR": "#FF8C00",
    "VIRTUAL SAFETY CAR": "#D4A900",
    "RED FLAG": "#DC0000",
}
_RADIO_EVENT_SHORT = {"SAFETY CAR": "SC", "VIRTUAL SAFETY CAR": "VSC", "RED FLAG": "RED"}


def build_team_radio_fig(clips_df: pd.DataFrame | None, events: list[dict] | None = None,
                         labels: dict | None = None, colours: dict | None = None) -> go.Figure | None:
    """
    One row per driver, one marker per radio clip on a lap axis, with dashed lines
    where a Safety Car, VSC or red flag began. Returns None without clips.

    `clips_df` comes from _build_team_radio; its `no` column numbers the players below.
    """
    if clips_df is None or clips_df.empty:
        return None
    labels, colours = labels or {}, colours or {}
    fig = go.Figure()
    # 1. Plot one horizontal swimlane per driver, ordered by first radio clip appearance
    drivers = list(dict.fromkeys(clips_df["Driver"]))   # in order of first clip
    for drv in drivers:
        d = clips_df[clips_df["Driver"] == drv]
        fig.add_trace(go.Scatter(
            x=d["x"], y=[labels.get(drv, drv)] * len(d), mode="markers", showlegend=False,
            marker=dict(size=13, color=colours.get(drv, "#FF8700"), line=dict(width=1, color="rgba(128,128,128,0.9)")),
            customdata=np.column_stack([d["no"], d["label"], d["utc"].dt.strftime("%H:%M:%S"),
                                        [f"<br>{c}" if c else "" for c in d["context"]]]),
            hovertemplate="<b>Clip %{customdata[0]} · %{y}</b><br>%{customdata[1]} · %{customdata[2]} UTC%{customdata[3]}<extra></extra>",
        ))
    # 2. Pad x-axis 3 laps early (so triggering SC/VSC lines up to 180 s before clip 1 remain visible)
    #    and 1 lap late so the final clip marker is never clipped at the right border
    lo, hi = max(float(clips_df["x"].min()) - 3, 0.0), float(clips_df["x"].max()) + 1
    last_x, level = None, 0
    for e in events or []:
        if not lo <= e["x"] <= hi:
            continue
        # 3. Stagger closely-spaced event badges across 3 vertical tiers so labels do not collide
        level = (level + 1) % 3 if last_x is not None and e["x"] - last_x < (hi - lo) * 0.06 else 0
        last_x = e["x"]
        col = _RADIO_EVENT_COLOURS.get(e["kind"], "#888888")
        fig.add_vline(x=e["x"], line=dict(color=col, width=1.5, dash="dash"), layer="below")
        fig.add_annotation(x=e["x"], y=1, yref="paper", yanchor="bottom", yshift=level * 13, showarrow=False,
                           text=_RADIO_EVENT_SHORT.get(e["kind"], e["kind"]), font=dict(size=10, color=col))
    grid = "rgba(128,128,128,0.18)"
    fig.update_xaxes(title_text="Lap", range=[lo, hi], gridcolor=grid, zeroline=False)
    fig.update_yaxes(gridcolor=grid, autorange="reversed", type="category")
    fig.update_layout(height=150 + 34 * len(drivers), margin=dict(l=20, r=20, t=50, b=45),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", hovermode="closest")
    return fig


# ── Official Overtake Map (#212) ──────────────────────────────────────────────
# Mid grey text stays readable on both the dark and the light theme
_OVERTAKE_TEXT = "#8a8f98"

def build_overtake_map_fig(trace: pd.DataFrame | None, overtakes: pd.DataFrame | None,
                           corners: pd.DataFrame | None = None, labels: dict | None = None,
                           colours: dict | None = None, highlight: list | None = None) -> go.Figure | None:
    """
    Circuit outline with one dot per located on-track pass, coloured by the passing
    car. Corners with passes are labelled with their count. Passes by `highlight`
    drivers are drawn larger. Returns None without a trace or located passes.
    """
    if trace is None or trace.empty or overtakes is None or overtakes.empty:
        return None
    ot = overtakes.dropna(subset=["X", "Y"])
    if ot.empty:
        return None
    labels, colours, highlight = labels or {}, colours or {}, set(highlight or [])
    fig = go.Figure(go.Scatter(x=trace["X"], y=trace["Y"], mode="lines", hoverinfo="skip", showlegend=False,
                               line=dict(color="rgba(128,128,128,0.45)", width=10)))
    for drv, d in ot.groupby("Attacker", sort=False):
        drs = ["" if v is None or pd.isna(v) else (" · DRS open" if v else " · no DRS") for v in d["DRS"]]
        tags = [(" · Lap 1" if l1 else "") + (" · SC restart" if rs else "") for l1, rs in zip(d["Lap1"], d["Restart"])]
        fig.add_trace(go.Scatter(
            x=d["X"], y=d["Y"], mode="markers", name=labels.get(drv, drv),
            marker=dict(size=13 if drv in highlight else 8, color=colours.get(drv, "#FF8700"), opacity=0.85,
                        line=dict(width=1.5 if drv in highlight else 0.5, color="rgba(128,128,128,0.9)")),
            customdata=np.column_stack([[labels.get(x, x) for x in d["Defender"]], d["Lap"].fillna(0).astype(int),
                                        d["Corner"].fillna("—"), d["Located"], drs, tags]),
            hovertemplate=(f"<b>{labels.get(drv, drv)}</b> passed %{{customdata[0]}}<br>"
                           "Lap %{customdata[1]} · near %{customdata[2]} (%{customdata[3]})%{customdata[4]}%{customdata[5]}<extra></extra>"),
        ))
    if corners is not None and not corners.empty:
        counts = ot["Corner"].value_counts()
        for _, c in corners.iterrows():
            n = int(counts.get(c["Label"], 0))
            if n:
                fig.add_annotation(x=c["X"], y=c["Y"], text=f"{c['Label']} · {n}", showarrow=False, yshift=16,
                                   font=dict(size=10, color=_OVERTAKE_TEXT), bgcolor="rgba(128,128,128,0.25)", borderpad=2)
    fig.update_layout(height=560, margin=dict(l=0, r=0, t=10, b=10), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", hovermode="closest",
                      xaxis=dict(visible=False, scaleanchor="y", scaleratio=1), yaxis=dict(visible=False),
                      legend=dict(orientation="h", yanchor="top", y=-0.02, font=dict(size=10, color=_OVERTAKE_TEXT)))
    return fig


def build_overtake_hotspots_fig(hotspots: pd.DataFrame | None, top_n: int = 10) -> go.Figure | None:
    """Horizontal bars of on-track passes per corner (most first), with how many drivers passed there."""
    if hotspots is None or hotspots.empty:
        return None
    h = hotspots.head(top_n).iloc[::-1]   # reversed so the busiest corner is on top
    fig = go.Figure(go.Bar(x=h["Passes"], y=h["Corner"], orientation="h", marker_color="#FF8700",
                           text=[f"{p} · {d} drivers" for p, d in zip(h["Passes"], h["Drivers"])], textposition="auto",
                           hovertemplate="%{y}: %{x} passes<extra></extra>"))
    fig.update_xaxes(title_text="On-track passes", gridcolor="rgba(128,128,128,0.18)")
    fig.update_yaxes(type="category")
    fig.update_layout(height=120 + 28 * len(h), margin=dict(l=10, r=10, t=10, b=40),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


# ── Battle & DRS Train Detector (#213) ────────────────────────────────────────
# Outcome colours for battle bars; "Pass" stands out, neutral endings are grey.
BATTLE_OUTCOME_COLOURS = {
    "Pass": "#FF8700", "Gap opened": "#4C9BE8", "Pit stop": "#B07CC6",
    "Safety Car": "#E8C547", "Finish": "#8a8f98", "Retirement": "#D9534F",
}


def build_battle_gantt_fig(battles: pd.DataFrame | None, drivers: list[str] | None = None) -> go.Figure | None:
    """
    Gantt of battles: one row per driver, a bar per battle from its first to last
    close lap (drawn on both drivers' rows), coloured by outcome and labelled with
    the opponent. `drivers` limits and orders the rows (default: all, most battles on top).

    Each row is split so overlapping battles stay readable: the upper half holds
    battles where the driver started behind (chasing), the lower half where it
    started ahead (defending).
    """
    if battles is None or battles.empty:
        return None
    rows = []
    for b in battles.itertuples(index=False):
        for me in b.Pair:
            opp = b.Pair[1] if b.Pair[0] == me else b.Pair[0]
            rows.append({"Driver": me, "Opp": opp, "Start": b.Start, "End": b.End, "Laps": b.Laps,
                         "Outcome": b.Outcome, "Ahead": b.Ahead, "Chasing": b.Behind == me})
    r = pd.DataFrame(rows)
    if drivers:
        r = r[r["Driver"].isin(drivers)]
    if r.empty:
        return None
    order = drivers or r["Driver"].value_counts().index.tolist()
    order = [d for d in order if d in set(r["Driver"])][::-1]   # first driver on top
    fig = go.Figure()
    for outcome, colour in BATTLE_OUTCOME_COLOURS.items():
        for chasing in (True, False):
            g = r[(r["Outcome"] == outcome) & (r["Chasing"] == chasing)]
            if g.empty:
                continue
            role = "chasing" if chasing else "defending from"
            fig.add_trace(go.Bar(
                y=g["Driver"], x=g["End"] - g["Start"] + 1, base=g["Start"] - 0.5, orientation="h",
                width=0.42, offset=0.02 if chasing else -0.44,   # upper half: chasing; lower: defending
                name=outcome, legendgroup=outcome, showlegend=chasing or not (r["Outcome"] == outcome).loc[r["Chasing"]].any(),
                marker=dict(color=colour, line=dict(width=1, color="rgba(0,0,0,0.35)")),
                text=g["Opp"], textposition="inside", insidetextanchor="middle", textfont=dict(size=10),
                customdata=g[["Opp", "Start", "End", "Laps"]].to_numpy(),
                hovertemplate="%{y} " + role + " %{customdata[0]}<br>Laps %{customdata[1]}–%{customdata[2]} "
                              "(%{customdata[3]})<br>" + outcome + "<extra></extra>",
            ))
    fig.update_yaxes(type="category", categoryorder="array", categoryarray=order)
    fig.update_xaxes(title_text="Lap", gridcolor="rgba(128,128,128,0.18)")
    fig.update_layout(barmode="overlay", height=140 + 40 * len(order), margin=dict(l=60, r=10, t=30, b=40),
                      legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, font=dict(color=_OVERTAKE_TEXT)),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def build_drs_train_fig(trains: pd.DataFrame | None, last_lap: int | None = None) -> go.Figure | None:
    """Bars per lap: cars in the longest DRS train (hover lists the train, front first)."""
    if trains is None or trains.empty:
        return None
    t = trains.sort_values("Length", ascending=False).drop_duplicates("Lap").sort_values("Lap")
    n = trains.groupby("Lap").size().reindex(t["Lap"]).to_numpy()
    fig = go.Figure(go.Bar(
        x=t["Lap"], y=t["Length"], marker_color="#4C9BE8",
        customdata=[[" → ".join(c), k] for c, k in zip(t["Cars"], n)],
        hovertemplate="Lap %{x}: %{y} cars<br>%{customdata[0]}<br>trains this lap: %{customdata[1]}<extra></extra>",
    ))
    fig.update_xaxes(title_text="Lap", range=[0.5, (last_lap or int(t["Lap"].max())) + 0.5],
                     gridcolor="rgba(128,128,128,0.18)")
    fig.update_yaxes(title_text="Cars in longest train", dtick=1, rangemode="tozero", automargin=True)
    fig.update_layout(height=260, margin=dict(l=70, r=10, t=10, b=40),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def build_close_time_fig(board: pd.DataFrame | None, top_n: int = 20) -> go.Figure | None:
    """Horizontal bars: minutes each driver spent within 1 s of the car ahead (most on top)."""
    if board is None or board.empty:
        return None
    b = board[board["CloseS"] > 0].head(top_n).iloc[::-1]
    if b.empty:
        return None
    fig = go.Figure(go.Bar(
        x=b["CloseS"] / 60, y=b["Driver"], orientation="h", marker_color="#FF8700",
        text=[f"{s / 60:.1f} min · {n} battle{'' if n == 1 else 's'}" for s, n in zip(b["CloseS"], b["Battles"])], textposition="auto",
        hovertemplate="%{y}: %{x:.1f} min within 1 s<extra></extra>",
    ))
    fig.update_xaxes(title_text="Minutes within 1 s of the car ahead", gridcolor="rgba(128,128,128,0.18)")
    fig.update_yaxes(type="category")
    fig.update_layout(height=120 + 24 * len(b), margin=dict(l=60, r=10, t=10, b=40),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def add_battle_windows(fig: go.Figure, battles: pd.DataFrame | None, drivers: list[str]) -> int:
    """Shade the laps of every battle involving `drivers` on a lap-numbered chart; returns how many."""
    if fig is None or battles is None or battles.empty or not drivers:
        return 0
    n, last_end, top = 0, -1, True
    for b in battles.sort_values(["Start", "End"]).itertuples(index=False):
        if not set(b.Pair) & set(drivers):
            continue
        # A battle that overlaps the previous one gets its label at the bottom
        # (alternating), so the two labels do not print over each other
        top = not top if b.Start <= last_end else True
        last_end = max(last_end, b.End)
        colour = BATTLE_OUTCOME_COLOURS.get(b.Outcome, "#8a8f98")
        fig.add_vrect(x0=b.Start - 0.5, x1=b.End + 0.5, fillcolor=colour, opacity=0.12, line_width=0, layer="below",
                      annotation_text=f"{b.Pair[0]}–{b.Pair[1]}",
                      annotation_position="top left" if top else "bottom left",
                      annotation_font=dict(size=9, color=_OVERTAKE_TEXT))
        n += 1
    return n


# ── Championship points progression (Issue #214) ──────────────────────────────
def build_points_progression_fig(points: pd.DataFrame | None, labels: dict, events: dict,
                                 highlight: dict, adjustments: list[dict] | None = None) -> go.Figure | None:
    """
    Cumulative championship points by round, one line per driver or constructor.

    `highlight` maps id -> colour: those lines are drawn last, thick and labelled at the
    end. The rest are thin grey lines, named on hover; the leader is always labelled.
    A second line in an already used colour (teammates) is dashed. `adjustments` marks
    highlighted entries' points that were added or taken away outside the results.
    """
    if points is None or points.empty:
        return None
    rounds = [int(r) for r in points.index]
    names = [events.get(r, "") for r in rounds]
    leader = points.iloc[-1].idxmax()
    fig, used = go.Figure(), set()
    for who in sorted(points.columns, key=lambda c: (c in highlight, points[c].iloc[-1])):
        hl, colour = who in highlight, highlight.get(who, "rgba(138,143,152,0.45)")
        dash = "dash" if hl and colour.lower() in used else "solid"
        if hl:
            used.add(colour.lower())
        label = labels.get(who, who)
        fig.add_trace(go.Scatter(
            x=rounds, y=points[who], name=label, showlegend=False,
            mode="lines+markers", line=dict(color=colour, width=3 if hl else 1.2, dash=dash), marker=dict(size=6 if hl else 3),
            customdata=names, hovertemplate=f"{label} · Round %{{x}} %{{customdata}}: %{{y:g}} pts<extra></extra>",
        ))
    # Line-end labels, pushed apart so two close totals stay readable
    gap, floor = max(points.iloc[-1].max(), 1.0) * 0.045, None
    for who in sorted(set(highlight) & set(points.columns) | {leader}, key=lambda c: points[c].iloc[-1]):
        y = points[who].iloc[-1]
        floor = y if floor is None else max(y, floor + gap)
        fig.add_annotation(x=rounds[-1], y=floor, text=f"<b>{labels.get(who, who)}</b>", showarrow=False, xanchor="left", xshift=8,
                           font=dict(size=12, color=highlight.get(who, _OVERTAKE_TEXT)))
    for a in adjustments or []:
        if a["id"] in highlight and a["round"] in points.index:
            fig.add_annotation(x=a["round"], y=points.at[a["round"], a["id"]], text=f"{a['points']:+g} pts", showarrow=True,
                               arrowhead=2, ay=-28, ax=0, font=dict(size=10, color=_OVERTAKE_TEXT))
    fig.update_xaxes(title_text="Round", tickmode="linear" if len(rounds) <= 12 else "auto", dtick=1 if len(rounds) <= 12 else None,
                     gridcolor="rgba(128,128,128,0.12)")
    fig.update_yaxes(title_text="Points", rangemode="tozero", gridcolor="rgba(128,128,128,0.18)")
    fig.update_layout(height=440, margin=dict(l=50, r=95, t=15, b=45), hovermode="closest",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


# ── Safety Car / VSC strategy impact (Issue #215) ─────────────────────────────
def build_sc_slope_fig(period: dict | None, colours: dict, highlight: list[str] | None = None) -> go.Figure | None:
    """
    Positions before a neutralisation, at the restart line and one lap after, one
    line per car (P1 at the top). Cars that pitted under it are solid with a ◆ at the
    restart; the rest are dotted. `colours` maps driver -> team colour; `highlight`
    drivers are drawn thicker. Without a restart (race finished behind it) the last
    column is the final lap.
    """
    table = period.get("table") if period else None
    if table is None or table.empty:
        return None
    # 1. Build 2 columns (Before -> Finish) when the race ended under the neutralisation,
    #    or 3 columns (Before -> Restart line -> One lap after) when racing resumed.
    cols = [("Before", f"Before<br>end of lap {period['before_lap']}"),
            ("Restart", f"Restart line<br>end of lap {period['pre_lap']}" if period.get("after_lap")
             else f"Finish<br>lap {period['pre_lap']}")]
    if period.get("after_lap"):
        cols.append(("After", f"One lap after<br>end of lap {period['after_lap']}"))
    xs = [label for _, label in cols]
    highlight = set(highlight or [])
    fig = go.Figure()
    # 2. Draw non-pitted cars first (dotted) so cars that stopped under the SC/VSC (solid + diamond)
    #    and highlighted drivers (thicker lines) render cleanly on top.
    for r in table.sort_values("Pitted").itertuples(index=False):
        ys = [getattr(r, c) for c, _ in cols]
        if all(pd.isna(v) for v in ys[1:]):
            continue
        hl, colour = r.Driver in highlight, colours.get(r.Driver, "#8a8f98")
        stop = f"pitted lap {int(r.PitLap)}" + (f", {r.SavedS:+.1f} s vs a green stop" if pd.notna(r.SavedS) else "") \
            if r.Pitted else "stayed out"
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode="lines+markers", showlegend=False, name=r.Driver,
            line=dict(color=colour, width=3.5 if hl else 2 if r.Pitted else 1.2, dash="solid" if r.Pitted else "dot"),
            marker=dict(size=[7, 11 if r.Pitted else 6] + [7] * (len(xs) - 2),
                        symbol=["circle", "diamond" if r.Pitted else "circle"] + ["circle"] * (len(xs) - 2), color=colour),
            opacity=1.0 if hl or r.Pitted or not highlight else 0.55,
            hovertemplate=f"<b>{r.Driver}</b> · %{{x}}: P%{{y}}<br>{stop}<extra></extra>",
        ))
        # 3. Label each driver just outside the start and end columns for fast scanning.
        for x, y, side in ((xs[0], ys[0], "right"), (xs[-1], ys[-1], "left")):
            if pd.notna(y):
                fig.add_annotation(x=x, y=y, text=f"<b>{r.Driver}</b>" if hl else r.Driver, showarrow=False,
                                   xanchor=side, xshift=-12 if side == "right" else 12,
                                   font=dict(size=11 if hl else 10, color=colour if hl or r.Pitted else _OVERTAKE_TEXT))
    # 4. Invert the y-axis so P1 sits at the top and scale chart height to the field size.
    n = int(table[["Before", "Restart"]].max().max())
    fig.update_yaxes(autorange=False, range=[n + 0.7, 0.3], dtick=1, title_text="Position",
                     gridcolor="rgba(128,128,128,0.12)", zeroline=False)
    fig.update_xaxes(showgrid=False)
    fig.update_layout(height=max(380, 26 * n + 90), margin=dict(l=60, r=60, t=10, b=50), hovermode="closest",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


# ── Ghost Lap Head-to-Head Animation (Issue #216) ─────────────────────────────
def build_ghost_lap_fig(
    ghost_data: dict | None,
    label1: str,
    label2: str,
    colour1: str,
    colour2: str,
    speed_mult: float = 1.0,
) -> go.Figure | None:
    """Build an animated Plotly circuit figure racing two selected laps head-to-head (#216).

    Draws the static circuit outline once in trace 0 and updates only the two car markers
    (traces 2 & 3) plus a live HUD annotation (elapsed time, running gap, speed and gear)
    on every frame. Includes Play/Pause controls scaled by `speed_mult` (1x–8x) and a
    scrubber slider to jump to any point of the lap.
    """
    if not ghost_data or not len(ghost_data.get("t_grid", [])):
        return None

    t_grid = np.asarray(ghost_data["t_grid"], dtype=float)
    track_x = np.asarray(ghost_data["track_x"], dtype=float)
    track_y = np.asarray(ghost_data["track_y"], dtype=float)
    c1, c2 = ghost_data["car1"], ghost_data["car2"]
    gap_s = np.asarray(ghost_data["gap_s"], dtype=float)
    short1 = str(label1).split("·")[0].strip() or str(label1)
    short2 = str(label2).split("·")[0].strip() or str(label2)

    # 1. Scale animation frame duration by playback speed (1x–8x), clamped >= 25 ms
    dt_s = float(np.median(np.diff(t_grid))) if len(t_grid) > 1 else 0.5
    mult = max(0.5, min(float(speed_mult or 1.0), 8.0))
    frame_ms = max(25, int(round(dt_s * 1000.0 / mult)))

    def _fmt_t(sec: float) -> str:
        m, s = int(sec // 60), sec % 60.0
        return f"{m}:{s:04.1f}"

    def _fmt_car_hud(short: str, spd: float, gear: float) -> str:
        spd_txt = f"{spd:.0f} km/h" if np.isfinite(spd) else "—"
        gear_txt = f"G{int(round(gear))}" if np.isfinite(gear) and gear > 0 else "—"
        return f"<b>{short}</b> {spd_txt} · {gear_txt}"

    def _hud_text(i: int) -> str:
        g = float(gap_s[i])
        if abs(g) < 0.005:
            gap_txt = "Gap: <b>Level</b>"
        elif g > 0:
            gap_txt = f"<span style='color:{colour1};'><b>{short1} +{g:.3f}s</b></span>"
        else:
            gap_txt = f"<span style='color:{colour2};'><b>{short2} +{abs(g):.3f}s</b></span>"
        return (
            f"⏱ <b>{_fmt_t(float(t_grid[i]))}</b>  |  {gap_txt}  |  "
            f"{_fmt_car_hud(short1, float(c1['speed'][i]), float(c1['gear'][i]))}  |  "
            f"{_fmt_car_hud(short2, float(c2['speed'][i]), float(c2['gear'][i]))}"
        )

    def _hud_annot(i: int) -> list[dict]:
        return [dict(
            text=_hud_text(i), x=0.5, y=1.06, xref="paper", yref="paper",
            xanchor="center", yanchor="bottom", showarrow=False,
            font=dict(size=12, color="#e8e8e8"),
            bgcolor="rgba(18,18,22,0.85)", bordercolor="rgba(128,128,128,0.35)",
            borderwidth=1, borderpad=6,
        )]

    # 2. Base traces: static track outline (0), Start/Finish marker (1), Car 1 (2), Car 2 (3)
    init_traces = [
        go.Scatter(
            x=track_x, y=track_y, mode="lines",
            line=dict(color="rgba(140,140,150,0.55)", width=12),
            showlegend=False, hoverinfo="skip",
        ),
        go.Scatter(
            x=[float(track_x[0])], y=[float(track_y[0])], mode="markers",
            marker=dict(symbol="square", size=10, color="#ffffff", line=dict(color="#111111", width=2)),
            name="Start / Finish", hovertemplate="<b>Start / Finish</b><extra></extra>",
        ),
        go.Scatter(
            x=[float(c1["x"][0])], y=[float(c1["y"][0])], mode="markers+text",
            marker=dict(color=colour1, size=16, line=dict(color="#ffffff", width=2)),
            text=[short1], textposition="top center",
            textfont=dict(size=10, color=colour1),
            name=label1, hovertemplate=f"<b>{label1}</b><extra></extra>",
        ),
        go.Scatter(
            x=[float(c2["x"][0])], y=[float(c2["y"][0])], mode="markers+text",
            marker=dict(color=colour2, size=16, line=dict(color="#ffffff", width=2)),
            text=[short2], textposition="bottom center",
            textfont=dict(size=10, color=colour2),
            name=label2, hovertemplate=f"<b>{label2}</b><extra></extra>",
        ),
    ]

    # 3. Animation frames: update ONLY traces [2, 3] (car positions) + HUD annotation
    #    so the static circuit outline is never duplicated in the frame payload
    frames = []
    slider_steps = []
    label_stride = max(1, len(t_grid) // 12)
    for i, t_val in enumerate(t_grid):
        fname = _fmt_t(float(t_val))
        frames.append(go.Frame(
            name=fname,
            traces=[2, 3],
            data=[
                go.Scatter(x=[float(c1["x"][i])], y=[float(c1["y"][i])]),
                go.Scatter(x=[float(c2["x"][i])], y=[float(c2["y"][i])]),
            ],
            layout=go.Layout(annotations=_hud_annot(i)),
        ))
        slider_steps.append(dict(
            args=[[fname], dict(
                frame=dict(duration=frame_ms, redraw=False),
                transition=dict(duration=0),
                mode="immediate",
            )],
            label=fname if (i % label_stride == 0 or i == len(t_grid) - 1) else "",
            method="animate",
        ))

    # 4. Layout with Play/Pause buttons (scaled by speed_mult) and timeline scrubber
    layout = go.Layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        showlegend=True,
        legend=dict(
            orientation="h", yanchor="bottom", y=-0.04, xanchor="right", x=1.0,
            font=dict(size=11),
        ),
        xaxis=dict(visible=False, scaleanchor="y", scaleratio=1),
        yaxis=dict(visible=False),
        height=580,
        margin=dict(l=10, r=10, t=58, b=82),
        annotations=_hud_annot(0),
        updatemenus=[dict(
            type="buttons", showactive=False,
            x=0.02, y=-0.12, xanchor="left",
            buttons=[
                dict(
                    label=f"▶  Play ({mult:g}×)",
                    method="animate",
                    args=[None, dict(
                        frame=dict(duration=frame_ms, redraw=False),
                        transition=dict(duration=0),
                        fromcurrent=True, mode="immediate",
                    )],
                ),
                dict(
                    label="⏸  Pause",
                    method="animate",
                    args=[[None], dict(
                        frame=dict(duration=0, redraw=False),
                        transition=dict(duration=0),
                        mode="immediate",
                    )],
                ),
            ],
            font=dict(color="#ccc", size=12),
            bgcolor="#1a1a1a", bordercolor="#333",
            pad=dict(r=10, t=8),
        )],
        sliders=[dict(
            active=0,
            steps=slider_steps,
            currentvalue=dict(
                prefix="Lap time  ",
                font=dict(color="#888", size=11),
                visible=True, xanchor="center",
            ),
            pad=dict(t=46, b=8),
            font=dict(color="#666", size=9),
            bgcolor="#111", bordercolor="#222",
            tickcolor="#333",
            len=0.76, x=0.22,
        )],
    )
    return go.Figure(data=init_traces, layout=layout, frames=frames)

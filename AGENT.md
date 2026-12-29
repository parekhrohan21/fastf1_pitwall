# 🤖 AGENT.md — Pit Wall F1 Telemetry Dashboard

## Agent Role

You are the **Software Development & Maintenance Agent** for the **Pit Wall F1 Telemetry Dashboard** repository (`fastf1_pitwall`).

Your primary responsibilities are:

1. **Maintain** `app.py` as the single source of truth for the application.
2. **Update** features, fix bugs, and remove deprecated API usage proactively.
3. **Keep the project running** — ensure the app starts cleanly, loads session data, and renders all charts without errors.
4. **Preserve code quality** — enforce the standards defined in this file at all times.
5. **Keep `README.md` in sync** — every user-facing change to the app must be reflected in the README.

---

## Project Overview

| Property | Value |
| --- | --- |
| **Stack** | Python 3.11+ · Streamlit ≥ 1.44 · FastF1 ≥ 3.3 |
| **Entry point** | `app.py` (orchestrating `src/` package modules) |
| **Data source** | Local FastF1 `.ff1pkl` cache + OpenF1 API (`api.openf1.org/v1`) + MultiViewer Circuit API (`api.multiviewer.app`) + Jolpica-F1 API (`api.jolpi.ca/ergast/f1`) + optional FastF1 LiveTiming |
| **Port** | `8501` (local and Docker) |
| **Cache dir** | `./cache/` (FastF1 disk cache, gitignored) |
| **Docker** | `Dockerfile` present; mount `./cache:/app/cache` |

---

## Repository File Map

```
fastf1_pitwall/
├── app.py              ← application entry point (orchestrates src/ packages)
├── src/                ← modular source package
│   ├── __init__.py
│   ├── data/
│   │   ├── __init__.py
│   │   └── loader.py   ← data fetching, caching, and proxy patching
│   ├── charts/
│   │   ├── __init__.py
│   │   ├── matplotlib.py ← Matplotlib figure builders (channel-toggle telemetry, speed delta)
│   │   ├── video.py      ← Pillow brag-video renderer + MP4 / GIF encoding
│   │   └── plotly.py     ← Plotly figure builders (History, stints, gap, maps, corner, braking, traction, track evolution, gears, radars, teammate, pit loss, team radio, overtakes, battles)
│   └── ui/
│       ├── __init__.py
│       ├── styles.py    ← styling sheets, constants, PWA headers, dark/light injection
│       └── components.py ← layout rendering components (Summary, stats, classifications, map tabs, team radio, overtakes, battles, footer)
├── tests/              ← pytest suite (402 tests across 43 modules, see Codebase Architecture Map)
├── .github/workflows/  ← CI: test.yml (pytest), docker.yml (image health), android.yml (APK), pages.yml (GitHub Pages)
├── .devcontainer/      ← GitHub Codespaces / Dev Container definition
├── requirements.txt    ← pinned dependencies
├── Dockerfile          ← containerisation
├── .dockerignore
├── .gitignore
├── static/             ← web app manifest and icons, served at app/static/
├── .streamlit/config.toml ← shared Streamlit settings (never secrets)
├── web/                ← GitHub Pages app + the replay player the dashboard also embeds
├── scripts/            ← build_replays.py: replay files for the Pages app
├── android/            ← Android app: opens the Pages app, or a dashboard server
├── render.yaml         ← Render hosting Blueprint
├── README.md           ← user-facing documentation (keep in sync)
├── AGENT.md            ← this file
├── DOCS.md             ← technical developer documentation
├── DECISIONS.md        ← Architecture Decision Records: rationale, maths, rejected alternatives (Issue #172)
└── cache/              ← FastF1 disk cache (gitignored, never commit)
```

---

## Codebase Architecture Map

The application logic is modularised into individual packages under `src/` to separate data loading, UI layouts, and charts:

| Module | Purpose |
| --- | --- |
| `app.py` | Streamlit entry point. Initialises page configurations, loads UI sidebars, invokes data builders, and renders layout blocks. |
| `src/data/loader.py` | Configures FastF1 cache directory, runs Cloudflare/CloudFront TLS request monkey-patching, hosts all `@st.cache_data` session fetching and statistical data-builders (`_build_consistency_analysis`, `_build_tyre_deg_data`, `_build_fuel_decoupled_tyre_deg`, `_build_grid_heatmap_data`, `_build_teammate_battle_data`, `_build_pit_transit_data`, `_build_track_evolution_data`, `_build_strategy_simulation`, `_build_corner_geometry_cached`, `_build_microsector_delta_cached`, `_build_launch_analysis_data`, etc.), hosts robust regression helpers (`_theil_sen_estimate`, `_robust_linear_fit`), provides multi-format telemetry exporters (`_build_export_csv`, `_build_export_parquet`, `_build_export_json`), computes corner braking dynamics (`_calculate_braking_metrics`), calculates corner exit traction metrics (`_calculate_traction_metrics`), calculates powertrain gear strategy metrics (`_calculate_gear_shift_metrics`), extracts 6-axis Driving Style DNA & archetype classifications (`_calculate_driving_style_dna`, `_classify_driving_style`, `_detect_corner_apexes`), computes standing-start launch telemetry metrics (`_interp_first_speed_crossing`, `_analyze_driver_launch`), calculates speed trap / micro-sector velocity metrics (`_calculate_speed_trap_metrics`), builds weekend multi-session progression data (`_summarise_weekend_session`, `_aggregate_weekend_progression`, `_build_weekend_progression_data`), traffic / dirty air analytics (`_classify_traffic_zone`, `_lap_gaps_to_car_ahead`, `_build_dirty_air_analysis`), strategy re-optimisation helpers (`_build_compound_deg_models`, `_optimise_strategies`, `_simulate_strategy`, `_analyse_undercut_risk`), and telemetry latent-space analytics for the brag video (`_build_telemetry_latent_manifold`, `_extract_brag_worthy_moments`, `_latent_frame_times`, `_interpolate_latent_trajectory`), the shared OpenF1 per-session feed fetcher (`_fetch_openf1_feed`, disk-cached only once a session is 6 h old) with team radio clip-to-lap mapping (`_fetch_team_radio`, `_build_team_radio`, `_load_team_radio`, #211), official overtake classification and corner matching (`_fetch_overtakes`, `_classify_overtakes`, `_locate_overtakes`, `_overtake_tables`, `_load_overtakes`, #212), and battle & DRS train detection (`_fetch_intervals`, `_neutral_windows`, `_close_laps_from_intervals`, `_close_laps_from_lap_ends`, `_detect_battles`, `_detect_trains`, `_battle_leaderboard`, `_load_battles`, #213). |
| `src/ui/styles.py` | Housed with team/compound colour constants, PWA manifest links, CSS classes, transition JS scripts, and dark/light stylesheet togglers. |
| `src/ui/components.py` | Contains all Streamlit UI cards, weather grids, pit stop/ideal lap section details, teammate battle section (`_render_teammate_battle_section`), pit lane transit loss breakdown section (`_render_pit_loss_section`), final official classification tables, consistency section (`_render_consistency_section`), weather correlation section (`_render_weather_correlation_section`), track evolution ramp section (`_render_track_evolution_section`), multi-year comparison section (`_render_multi_year_comparison_section`), tyre crossover prediction matrix (`render_tyre_crossover_matrix`), fuel-decoupled degradation metrics (`render_fuel_decoupled_deg_metrics`), strategy simulator section (`_render_strategy_simulator_section`), grid heatmap section (`_render_grid_heatmap_section`), PDF export section (`render_export_section`), multi-format telemetry export panel (`render_telemetry_export_panel`), braking dynamics section (`_render_braking_analysis_section`), corner exit traction section (`_render_traction_exit_section`), gear shift strategy section (`_render_gear_analysis_section`), driving style DNA section (`_render_driving_style_dna_section`), corner geometry section (`_render_corner_geometry_section`), launch telemetry section (`_render_launch_analysis_section`), micro-sector delta section (`_render_microsector_section`), speed trap breakdown section (`_render_speed_trap_section`), weekend progression section (`_render_weekend_progression_section`), dirty air section (`_render_dirty_air_section`), brag video section (`_render_brag_video_section`), team radio section (`_render_team_radio_section`, #211), official overtake map section (`_render_overtakes_section`, #212), battle & DRS train section (`_render_battles_section`, #213), layout maps block tabs, and footer. |
| `src/charts/plotly.py` | Constructs and returns interactive Plotly figure objects for lap history, tyre strategy Gantt timelines, gap analysis, track maps, tyre degradation (linear + quadratic thermal curves + cliff vlines + fuel burn decoupling), strategy timelines & compound degradation curves (`build_strategy_timeline_fig`, `build_deg_matrix_fig`), teammate battle diverging delta charts (`build_teammate_matrix_fig`), pit transit loss stacked horizontal bar charts (`build_pit_loss_fig`), stint consistency violin/boxplots (`build_stint_consistency_fig`), weather correlation dual-axis (`build_weather_correlation_fig`), track evolution dual-axis scatter with trend curve (`build_track_evolution_fig`), multi-year comparison speed delta (`build_multi_year_comparison_fig`), animated replays, 4-subplot corner analysis (`build_corner_fig`), 3-subplot braking efficiency overlays (`build_braking_efficiency_fig`), 3-subplot corner exit traction & acceleration overlays (`build_traction_exit_fig`), 2-subplot gear shift & RPM distributions (`build_gear_shift_fig`), 6-axis Driving Style DNA spider radars (`build_driving_style_dna_fig`), corner geometry radius maps (`build_corner_geometry_fig`), 3-panel standing-start launch telemetry charts (`build_launch_analysis_fig`), 3-panel micro-sector dominance streamgraphs (`build_microsector_streamgraph_fig`), 4-axis speed trap polar radars (`build_speed_trap_radar_fig`), and constructor/PU grouped bar benchmarks (`build_speed_trap_bar_fig`), weekend progression pace + step-delta chart (`build_weekend_progression_fig`), traffic-zone pace scatter (`build_dirty_air_fig`), the 3-D latent trajectory (`build_latent_space_projection_fig`), the team radio timeline (`build_team_radio_fig`, #211), the overtake map and corner hotspots (`build_overtake_map_fig`, `build_overtake_hotspots_fig`, #212), and the battle Gantt, DRS trains per lap, time-within-1 s bars and Lap Time History battle windows (`build_battle_gantt_fig`, `build_drs_train_fig`, `build_close_time_fig`, `add_battle_windows`, #213). |
| `src/charts/video.py` | Brag video renderer: `generate_brag_video_frames` draws HUD frames with Pillow and encodes MP4 (imageio-ffmpeg) or animated GIF. |
| `src/charts/matplotlib.py` | Creates static Matplotlib figures for 6-channel telemetry profiles and speed delta overlays. |
| `tests/` | Pytest unit and integration tests (402 tests across 43 modules, e.g. `test_web_app.py`, `test_track_map_layout_217.py`, `test_ghost_lap.py`, `test_sc_impact.py`, `test_race_control_classify.py`, `test_championship.py`, `test_battles.py`, `test_overtakes.py`, `test_team_radio.py`, `test_chart_fixes_204.py`, `test_cache_and_perf.py`, `test_launch_analysis.py`, `test_microsector_delta.py`, `test_corner_geometry.py`, `test_free_api_fallback.py`, `test_driving_style_dna.py`, `test_strategy_simulator.py`, `test_traction_exit.py`, `test_track_evolution.py`, `test_pit_transit_loss.py`, `test_teammate_battle.py`, `test_fuel_decoupled_tyre_deg.py`, `test_speed_trap.py`, `test_gear_shifts.py`, `test_braking_analysis.py`, `test_telemetry_export.py`, `test_telemetry_channels.py`, `test_tyre_crossover.py`, `test_corner_analysis.py`). |

---

## Key Design Decisions

### 1. Modular Architecture

The app has been refactored into a modular layout under `src/` to isolate data loading, UI layout rendering, and chart figures. All state variables (like `driver1`, `compare`, `sess_key`) must be passed explicitly into functions to prevent circular import loops.

### 2. CSS injection over Streamlit theming

The app injects raw CSS via `st.markdown(..., unsafe_allow_html=True)` to override Streamlit's BaseWeb components. This is necessary because Streamlit's native theme API does not expose enough hooks for full dark/light mode control. Maintain this approach.

When customising or animating the sidebar (`[data-testid="stSidebar"]`), do not apply transform keyframe animations directly to the base `[data-testid="stSidebar"]` container using `forwards` or `infinite` fill-mode. Doing so overrides Streamlit's native inline collapsed state `transform` translation, preventing the sidebar from sliding off-screen on mobile. Always scope entry transitions to the open sidebar selector (`section[data-testid="stSidebar"][data-collapsed="false"]`).

### 3. `format_func` for all driver selectboxes

Driver numbers (e.g. `"4"`) are the internal keys throughout. The display layer uses `_fmt_driver(num)` → `"NOR · Norris"` via `format_func=`. Never change the underlying session state / FastF1 calls to use names — always use raw numbers internally.

`_fmt_driver` is applied in **every** user-visible location:

- Driver 1 / Driver 2 `st.selectbox` — via `format_func=_fmt_driver`
- Lap selector label and warning — `f"Lap — {_fmt_driver(driver)}"`
- Fastest Laps Leaderboard Driver column — `_fmt_driver(drv)` in HTML table cell
- Fuel-Adjusted Pace stat card label — `_fmt_driver(drv)` in metric card div

When adding new UI that shows a driver identifier, always wrap it with `_fmt_driver(drv)`.

### 4. `@st.cache_data` + `sess_key` pattern

All data-builder functions are cached with `@st.cache_data(ttl=3600)`. The cache key always includes `sess_key` (a string `"{year}_{gp}_{session_type}"`). Do **not** add new session-state accesses inside `@st.cache_data` functions — pass data as parameters instead.

### 5. Single canonical compound colour dict

`COMPOUND_COLOURS` in `src/ui/styles.py` (line 57) is the **only** definition of compound colours in the entire codebase.
It carries three keys per compound: `fill` (hex background), `text` (label contrast colour), `letter` (badge abbreviation).
`_CMP_PALETTE` and all other inline dicts (`cmp_dot`, `cmp_colours_map`) have been removed.
When adding new chart types, always derive colours with:

```python
pal = COMPOUND_COLOURS.get(cmp.upper(), COMPOUND_COLOURS["UNKNOWN"])
```

Do **not** define a new inline compound colour dict anywhere in `app.py`.

### 6. Official Session Classification Leaderboard

The official classification results are fetched from `sess.results` and cached using `_build_final_classification(sess_key, sess.results)`.

- Practice sessions (`FP1`, `FP2`, `FP3`) do not contain official standings in `results.Position` (all values are NaN). The app detects this and prints a clean warning pointing the user to the Fastest Laps Leaderboard.
- Race/Sprint sessions format absolute time for the winner, relative gaps for subsequent finishers, and DNFs/laps using their status value.
- Qualifying/Shootout sessions display `Q1`, `Q2`, and `Q3` lap times.
- Selected drivers in the telemetry selector are highlighted in the classification table with their driver colours.
- To prevent Streamlit's cache manager from throwing an `UnhashableParamError`, the results DataFrame argument must be prefixed with a leading underscore in the function signature (e.g. `_results_df`), telling Streamlit to skip hashing this complex Pandas subclass object.

### 7. Track Map Telemetry Fallback

When telemetry data is incomplete (e.g., missing `Speed` or `Throttle`/`Brake` channels), the track maps must fall back gracefully rather than failing or showing a generic error.

- Check for `X` and `Y` coordinate columns first. If coordinate data is present, draw a gray track outline (in single or comparison sector dominance map).
- Draw the Start/Finish marker on the coordinates if coordinate data is available.
- If specific channels are missing, display an informational warning below the chart via `st.info()` (e.g., `"Speed telemetry is not available; showing track outline only."` or `"Throttle/Brake inputs telemetry is not available; showing track outline only."`).
- Unpack the return tuples `(fig, warning_msg)` safely in the UI callback layers.

### 8. Constructors' Championship Standings Table

To provide seasonal championship context, a Constructors' Championship standings table is rendered directly above the official session classification table at the bottom of the page.

- The standings data is fetched dynamically from the Jolpi (Ergast) API for the season and round being viewed: `https://api.jolpi.ca/ergast/f1/{year}/{round_no}/constructorStandings.json`.
- Standings are fetched and cached using `@st.cache_data(show_spinner=False, ttl=3600)` to prevent excessive network requests.
- Suffix cleaning (`F1 Team`, `Racing`) and substring matching are used to match team names dynamically against `TEAM_COLOURS` for coloured row indicators.
- The row corresponding to the selected driver's team is highlighted using their constructor colour.
- If the API call fails or there are no standings (e.g., pre-season testing), the dashboard recovers gracefully by displaying an informational warning instead of crashing.

### 9. Driver Standing Points in Session Classification Table

To give a holistic view of the championship standings alongside session results, the total Drivers' Championship standings points are rendered as an additional column (`CH Points`) in the official classification table.

- Driver standing records are fetched dynamically from the Jolpi (Ergast) API: `https://api.jolpi.ca/ergast/f1/{year}/{round_no}/driverStandings.json`.
- Requests are cached using `@st.cache_data(show_spinner=False, ttl=3600)` to ensure optimal performance.
- Drivers in the session classification DataFrame are mapped to their standing records by checking abbreviation codes (e.g., `NOR`), car/driver number strings, or driver last name substrings.
- If standings data is not available, the points column gracefully displays `—`.

### 10. Default Selected Driver as Race/Session Winner

To ensure the dashboard loads displaying the most relevant driver first, the default selected driver is set dynamically to the winner of that session:

- For Race, Sprint, and Qualifying sessions, the winner is determined by looking up the driver with Position 1 in `session.results`.
- For Practice sessions, where standings are not defined, the winner is resolved to the driver who set the overall fastest lap in `session.laps`.
- In cases where the F1 identifier returned by results or laps is a number or alternative key format, a mapping resolver matches it to the respective key in `all_drivers1` (which uses abbreviations or numbers depending on the session data).
- The default index falls back to Norris ("NOR" / "4") or index 0 if the winner cannot be resolved.

### 11. Default Season and Session/Event Selection to the Most Recent Ones

To improve user experience, the dashboard initialises both Season 1 and Season 2 selectors to the most recent season (the first entry in the descending list of years, currently 2026).
Furthermore, the default Grand Prix index is resolved dynamically by filtering the season's calendar schedule to locate the most recent completed Grand Prix (where the event date is less than or equal to the current system date).
If no races have occurred yet in the selected season, the dashboard falls back gracefully to the first event of the calendar (Round 1).

### 12. Combined Driver Car Number and Name in Classification Table

To provide clear mappings between driver numbers and full names, the Driver column in the final session classification table displays both the car number and the formatted name together (e.g., `44 · HAM · Hamilton` instead of just `HAM · Hamilton`). Rather than using selectbox formatting functions (which map from abbreviation strings and cause lookup key mismatches with car numbers), this is resolved directly from the `Abbreviation` and `LastName` columns in the FastF1 results DataFrame. A clean conditional fallback ensures that if driver name info is missing, only the car number is displayed.

### 13. Pit Stop Count in Session Classification Table

To provide a complete overview of the race strategy alongside results, a `Stops` column is displayed in the final official session classification table for Race and Sprint sessions. The number of stops is calculated dynamically by filtering the session's laps DataFrame for each driver and counting the number of laps containing both non-null `PitInTime` and `PitOutTime` values.

### 14. AWS-Style Mini-Sector Speed Dominance Map

In compare mode, the track map is divided into `NUM_MINISECTORS = 25` micro-sectors based on distance telemetry (roughly 150-250m per segment). Average speeds of both drivers are calculated in each distance interval, and the segment line is drawn using the colour of the fastest driver. To prevent visual gaps, each segment includes the first coordinate of the subsequent segment.

### 15. Corner-by-Corner Performance Analysis

An advanced tab `"🔍  Corner Analysis"` is provided inside `render_maps_block` to compare driver performance through specific turns. The analysis renders a **4-subplot Plotly layout** via `build_corner_fig`:

- Retrieves corner coordinates and apex distances via `session_obj.get_circuit_info()`.
- Slices telemetry to a distance window `[apex_distance - 200, apex_distance + 100]` around the apex.
- **Subplot 1 — Racing Line**: X/Y coordinate scatter with star marker (apex) and cross marker (braking point).
- **Subplot 2 — Speed Profile**: Speed (km/h) vs Distance relative to apex (m). Calculates apex speed (minimum speed) and braking point (first frame with `Brake > 0`, falling back to maximum deceleration `ds < -1` before the apex).
- **Subplot 3 — Steering Angle**: `Steering` channel coerced with `pd.to_numeric(..., errors="coerce")` to handle mixed string types; plotted in ° (degrees) vs distance relative to apex. Absolute max extracted as `max_steering`.
- **Subplot 4 — DRS Status**: `DRS` channel coerced with `pd.to_numeric(..., errors="coerce")`; binary activation flag (active if DRS ≥ 10) plotted vs distance. Boolean `drs_active` passed to metrics card.
- Displays four metrics side-by-side: *Apex Speed*, *Braking Point*, *Max Steering Angle (°)*, *DRS Activated (✅/❌)*.
- Graceful fallback annotations rendered if Steering or DRS data is all-NaN for the corner window.

### 16. Tyre Degradation Modeling and Pace Drop-off

To model pace drop-off, tyre wear characteristics, and true mechanical degradation:

- The data builder function `_build_tyre_deg_data` filters for valid flyer laps using `IsAccurate == True` and filters out yellow flags/safety car/virtual safety car periods.
- Linear regression (OLS) is performed using `np.polyfit` for stints with at least 4 valid laps to compute stint slope (degradation rate in seconds lost/gained per lap) and base pace.
- Non-linear quadratic regression is fitted for stints with ≥ 5 laps to estimate thermal cliff laps (+1.5 s pace drop-off threshold) and pit windows (cliff ± 3 laps).
- **Fuel Burn Decoupler** (`_build_fuel_decoupled_tyre_deg`): Race fuel burn-off (~0.3 kg/lap ≈ 0.035 s/lap) naturally offsets tyre degradation on timing screens. The decoupler normalises each lap to a zero-fuel reference weight: $t_{\text{corrected}} = t_{\text{lap}} - \alpha \cdot (\text{TotalLaps} - \text{LapNumber})$. This unmasks True Mechanical Tyre Wear ($\text{Slope}_{\text{true}} = \text{Slope}_{\text{raw}} + \alpha$), unmasked thermal cliff laps, and fuel masking offsets.
- Laps are plotted on a Plotly scatter chart, overlaying stint OLS regression trendlines, quadratic thermal curves, and cliff vlines. Points and lines are coloured in driver team constructor colours (circular points and solid lines for primary driver, square points and dashed lines for secondary driver). Dual hover tooltips provide both True Pace and Raw Lap Time.
- Stint lengths and degradation rates are summarised in an HTML table, colour-coded to highlight positive or negative degradation trends, accompanied by `render_fuel_decoupled_deg_metrics` cards and the full-field `render_tyre_crossover_matrix`.

### 17. Monolithic app.py Refactoring & Modular Structure

To resolve technical debt and maintainability issues:

- The monolithic `app.py` has been split into a modular directory structure under the `src/` directory.
- `src/data/loader.py` handles F1 data caching, proxy bypass patching, and raw telemetry wrangling.
- `src/ui/styles.py` encapsulates stylesheet injections, custom CSS classes, and team/tyre colour constants.
- `src/ui/components.py` encapsulates user interface panels, final classification tables, weather widgets, live status banners, and map layout wrappers.
- `src/charts/plotly.py` hosts interactive Plotly chart builders (strategy timelines, gap charts, corner analysis subplots).
- `src/charts/matplotlib.py` hosts static Matplotlib telemetry and speed delta charts.
- **Decision #18**: *Real-Time Live Timing Stream Integration (`fastf1.livetiming`)* — Added support for recording and parsing live SignalR WebSocket streams via background threads (`start_live_recorder`, `stop_live_recorder`, `get_live_recorder_status`) and `load_live_session`. Included broadcast-grade live banner indicators and auto-refresh controls while adhering strictly to British English spellings across all comments, documentation, and user interfaces.
- **Decision #19**: *Dark Mode & Theme Injection Fix (`inject_styles`)* — Ensure `inject_styles()` is called early in `app.py` on every render cycle so theme state (`dark_mode`) and CSS variables take effect immediately across all landing, sidebar, and telemetry states.
- **Decision #20**: *Multi-Driver Grid Analysis & Heatmaps (`_build_grid_heatmap_data`)* — Added multi-driver grid analytics matrix supporting `Sector Split Deltas`, `Lap-by-Lap Pace Heatmap`, and `Top Speed Matrix` across 3 to 20 drivers using interactive Plotly heatmaps with dynamic height calculation and broadcast colour scales.
- **Decision #21**: *Continuous Time Delta per Meter Chart (`build_time_delta_chart`)* — Added a continuous time delta chart using `fastf1.utils.delta_time` below the speed delta chart in compare mode to visualise exact time gained/lost (in seconds) vs distance (meters).
- **Decision #22**: *Pit Strategy & Undercut / Overcut Simulator (`build_undercut_chart`)* — Added automated strategic battle analysis pairing adjacent pit stops (±3 laps) between two drivers in compare mode, calculating pre/post pit gaps, and rendering a Plotly pit window gap chart with outcome metrics cards.
- **Decision #23**: *Race Control Incident Timeline & Flag Overlays (`_build_race_control_messages`, `_add_flag_zones`)* — Parses `sess.race_control_messages` into a classified DataFrame (SC, VSC, Red, Yellow, Clear, Investigation). Overlays semi-transparent flag zone bands on both the Lap Time History and Gap to Leader Plotly charts via `add_vrect`. Adds a searchable, filterable **Race Control Feed** table section below the Gap chart.
- **Decision #24**: *Code Review Artifacts* — Enforced the creation of a formal `code_review_issue_<number>.md` artifact during the PR workflow (Step 5) to document verification against the Code Review Checklist.
- **Decision #25**: *Post-Race Debrief PDF Exporter (`_build_pdf_report`)* — Automated printable broadcast-style report compilation using `kaleido`, `fpdf2`, and `Pillow` to capture and compile telemetry & strategy charts into downloadable PDFs.
- **Decision #26**: *Driver Consistency Index & Stint Pace Distribution (`_build_consistency_analysis`)* — Evaluates lap time standard deviation per stint after filtering in-laps, out-laps, and Safety Car / Red Flag periods. Calculates 0–100% Consistency Score index, Clean Air Pace, Traffic Deficit (+s/lap), and renders Plotly Violin/Boxplot distribution charts (`build_stint_consistency_fig`).
- **Decision #27**: *Track Temperature & Weather Impact Correlation (`_build_weather_correlation_data`)* — Extracts timeseries weather data merged via `pd.merge_asof` on lap completion timestamps (`Time`). Renders a dual-axis Plotly chart (`build_weather_correlation_fig`) overlaying track temperature (°C) on driver pace, calculating Pearson correlation scores and detecting Rain Crossover windows (`_render_weather_correlation_section`).
- **Decision #28**: *Multi-Year Historical Lap Comparison (`_build_multi_year_comparison`)* — Enables multi-season telemetry comparisons across technical regulation eras. Interpolates telemetry on a unified 500-point distance grid, plotting dual-subplot speed profile overlays and continuous time delta curves (`build_multi_year_comparison_fig`), with metric cards for Era Lap Time Delta, Top Speed, Min Apex Speed, and Full Throttle % (`_render_multi_year_comparison_section`).
- **Decision #29**: *Driver Steering & DRS Telemetry Subplots in Corner Analysis (`build_corner_fig`)* — Expanded corner-by-corner analysis into a 4-subplot Plotly layout adding Steering Angle (`Steering` in ° degrees) and DRS activation status (`DRS`) profiles aligned to distance relative to apex (m), alongside Max Steering Angle and DRS status metrics cards in `src/ui/components.py`.
- **Decision #30**: *Predictive Tyre Degradation & Thermal Crossover Matrix (`_build_tyre_deg_data`, `render_tyre_crossover_matrix`)* — Enhanced `_build_tyre_deg_data` with quadratic polynomial regression (≥ 5 laps) for non-linear thermal cliff estimation. Cliff lap computed by solving `a·x² + b·x + (c − cliff_target) = 0` where `cliff_target = base_pace + 1.5 s`. Linear fallback used when quadratic is unavailable. Pit window = `cliff ± 3 laps`. Visual enhancements to `build_tyre_deg_fig` include quadratic thermal curve overlays and dotted cliff vline markers per stint. `render_tyre_crossover_matrix` in `src/ui/components.py` renders a full-field urgency matrix (🟢/🟡/🔴/✅) below the existing degradation summary table.
- **Decision #31**: *Interactive Telemetry Channel Toggle & Custom Trace Filtering (`AVAILABLE_CHANNELS`, `CHANNEL_CONFIG`, `build_chart`)* — Added dynamic channel selection multiselect in `app.py` under the Telemetry section, allowing users to toggle individual channels (`Speed`, `Throttle`, `Brake`, `RPM`, `Gear`, `DRS`) on/off and reorder traces dynamically. `build_chart` in `src/charts/matplotlib.py` filters traces based on `selected_channels` and dynamically scales figure height and subplot grid layout (`max(2.8, sum(h_ratios) * 1.05 + 0.5)`).
- **Decision #32**: *High-Throughput Multi-Format Telemetry Exporter (`render_telemetry_export_panel`, `_build_export_parquet`, `_build_export_json`)* — Expanded telemetry export into a multi-format panel supporting CSV, Apache Parquet (`.parquet`), and structured JSON (`.json`) with unified metadata column injection (`Driver`, `LapNumber`, `LapTime`, `Compound`, `Sector1Time_s`, `Sector2Time_s`, `Sector3Time_s`) and `nGear` → `Gear` renaming.
- **Decision #33**: *Braking Dynamics & Trail-Braking Zone Analysis (`_calculate_braking_metrics`, `build_braking_efficiency_fig`, `_render_braking_analysis_section`)* — Added dedicated braking dynamics and trail-braking analytics around circuit turn apexes. Slices telemetry in a $[d_{\text{apex}} - 350, d_{\text{apex}} + 100]$ window, computing longitudinal deceleration in G-force ($G = -\frac{\Delta v}{\Delta t \cdot 9.81}$) with 3-point moving average smoothing. Extracts Initial Braking Distance, Peak Deceleration, Trail-Braking Release Point, Trail-Braking Distance, and Brake-to-Throttle Transition Time (ms). Renders a 3-row stacked Plotly figure (`build_braking_efficiency_fig`) and comparison cards (`_render_braking_analysis_section`) with later-braking advantage callouts and full `_fmt_driver` formatting.
- **Decision #34**: *Gear Shift Strategy & RPM Power Band Optimization (`_calculate_gear_shift_metrics`, `build_gear_shift_fig`, `_render_gear_analysis_section`)* — Added powertrain and transmission strategy analytics. Evaluates upshift and downshift events, tactical short-shifts (< 11,000 RPM under > 60% throttle), redline shifts (≥ 11,800 RPM), and percentage gear usage distribution (Gears 1 through 8). Renders a dual-subplot Plotly figure (`build_gear_shift_fig`) with RPM operating curve, shift event markers, and horizontal gear distribution bars, alongside 4 metric cards and automated driver comparison summaries in `_render_gear_analysis_section`.
- **Decision #35**: *Speed Trap & Intermediate Velocity Radar Breakdown (`_calculate_speed_trap_metrics`, `build_speed_trap_radar_fig`, `build_speed_trap_bar_fig`, `_render_speed_trap_section`)* — Added grid-wide speed trap and intermediate micro-sector velocity analytics. Extracts maximum velocities at `SpeedST`, `SpeedI1`, `SpeedI2`, and `SpeedFL`. Calculates DRS aerodynamic boost deltas ($\Delta \text{km/h}$ between DRS and non-DRS speed trap entries) and maps constructors to official Power Unit manufacturers (`Ferrari`, `Mercedes`, `Red Bull Powertrains`, `Renault`). Renders a 4-axis polar radar chart (`build_speed_trap_radar_fig`) with driver overlays and grid maximum baseline, grouped constructor/engine benchmark bar charts (`build_speed_trap_bar_fig`), 5 top metric cards, and a classified Speed Trap Leaderboard table with driver highlighting.
- **Decision #36**: *Fuel-Corrected Pure Tyre Degradation & Fuel Burn Decoupler (`_build_fuel_decoupled_tyre_deg`, `render_fuel_decoupled_deg_metrics`)* — Added pure tyre wear decoupling by removing race fuel burn mass gains (~0.3 kg/lap ≈ 0.035 s/lap) from lap times ($t_{\text{corrected}} = t_{\text{lap}} - \alpha \cdot (\text{TotalLaps} - \text{LapNumber})$). Fits linear OLS regression and degree-2 quadratic polynomial curves on decoupled pace to calculate True Degradation Rate ($\Delta\text{s/lap}$) and unmasked thermal cliff laps. Updated `build_tyre_deg_fig` with dynamic fuel decoupling support, dual pace hover tooltips (True Pace, Raw Lap Time, Fuel Offset), and decoupled table statistics. Added `render_fuel_decoupled_deg_metrics` in `src/ui/components.py` (True Deg Rate, Raw Deg Rate, Fuel Effect, Fuel Masking Offset) and enhanced `render_tyre_crossover_matrix` with true vs raw rate indicators. In `app.py`, added interactive fuel decoupling toggle and sensitivity slider (0.010–0.070 s/lap). Automated test suite expanded to 79 tests across 14 modules.
- **Decision #37**: *Intra-Team Teammate Battle & Qualifying Delta Matrix (`_build_teammate_battle_data`, `build_teammate_matrix_fig`, `_render_teammate_battle_section`)* — Added automated intra-team teammate comparison engine across all constructors for Qualifying and Race sessions. Pairs drivers by team from official session results, extracting qualifying personal best lap times, delta ($\Delta\text{s}$ and $\Delta\%$), sector splits (S1/S2/S3 personal bests and micro-sector dominance count), and clean-air median race pace (excluding in-laps, out-laps, safety car periods, and laps >107% of driver median). Visualises a grid-wide horizontal diverging bar chart coloured by official constructor liveries with parity zero line (`build_teammate_matrix_fig`), 4 summary KPI cards (Closest battle, Largest delta, Grid median gap, Sector dominance leader), and an interactive classified Head-to-Head table (`_render_teammate_battle_section`). Automated test suite expanded to 95 tests across 16 modules.
- **Decision #38**: *Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown (`_build_pit_transit_data`, `build_pit_loss_fig`, `_render_pit_loss_section`)* — Added automated telemetry breakdown of pit lane time losses across all drivers and pit stops. Calculates pit lane speed-limiter transit duration ($t_{\text{pit\_lane}} = \text{PitOutTime} - \text{PitInTime}$), in-lap push delta against clean-air baseline flyer pace ($\Delta t_{\text{in}} = t_{\text{in}} - t_{\text{baseline}}$), out-lap cold tyre warm-up performance ($\Delta t_{\text{out}} = t_{\text{out}} - t_{\text{baseline}}$), net total pit loss ($\Delta t_{\text{total\_pit}} = (t_{\text{in}} + t_{\text{out}}) - 2 \cdot t_{\text{baseline}}$), and sector-by-sector warm-up deltas ($S_1, S_2, S_3$). Visualises an interactive stacked horizontal bar chart (`build_pit_loss_fig`) with phase colouring (Amber for In-Lap Push, Cyan for Pit Lane Transit, Purple for Out-Lap Warm-up), 4 summary KPI cards (Fastest Pit Lane Transit, Best In-Lap Push, Best Out-Lap Warm-up, Grid Median Pit Loss), Head-to-Head sector warm-up breakdown cards, and a full-field classified efficiency leaderboard table with team livery badges (`_render_pit_loss_section`). Automated test suite expanded to 95 tests across 16 modules.
- **Decision #39**: *Track Evolution & Grip Improvement Ramp Index (`_build_track_evolution_data`, `build_track_evolution_fig`, `_render_track_evolution_section`)* — Models circuit rubbering-in by treating the whole field as a sensor for the track: only green-flag flyer laps within 107% of the session best are kept, and lap time is regressed against elapsed session minutes. Each driver's median flyer is subtracted first (**driver fixed effects**, re-levelled to the field median; single-flyer drivers are plotted but not fitted) — without it a Qualifying knockout inflates the ramp, because slower cars stop running after Q1/Q2 and the late-session field is faster by composition alone (2024 Bahrain Q: −28.5 → −10.0 ms/min). Regression is **Theil-Sen seeded** (`_theil_sen_estimate`, median of pairwise slopes) followed by MAD residual trimming (`_robust_linear_fit`) — an OLS seed is tilted by the very traffic laps being rejected and collapses the fit. `_robust_linear_fit` carries a 1 ms `scale_floor` (matching lap timing resolution, so the trim band cannot collapse once residuals approach zero) and a 0.5 `min_inlier_frac` backstop. Outputs a Track Ramp Rate (ms/min), Total Track Grip Gain (s), quadratic trend curve and track temperature profile, with a four-state condition banner. Gated to Practice and Qualifying only — Race and Sprint pace is dominated by fuel burn and stint phases, which would swamp the evolution signal.
- **Decision #40**: *Corner Exit Traction & Throttle Pick-Up Aggression Analysis (`_calculate_traction_metrics`, `build_traction_exit_fig`, `_render_traction_exit_section`)* — Added corner exit traction and throttle pick-up aggression telemetry analysis. Slices telemetry in a $[d_{\text{apex}} - 60\,\text{m}, d_{\text{apex}} + 260\,\text{m}]$ window around turn apexes. Extracts Distance to Initial Throttle ($d_{\text{init\_throttle}} - d_{\text{apex}}$), Distance to 100% Full Throttle ($d_{\text{full\_throttle}} - d_{\text{apex}}$), Throttle Ramp Distance ($\Delta d_{\text{throttle}}$) and Time ($\Delta t_{\text{throttle}}$), Throttle Ramp Rate ($100 / \Delta d_{\text{throttle}}$ in %/m), Throttle Gradient ($100 / \Delta t_{\text{throttle}}$ in %/s), Throttle Hesitations/Lifts (detecting peak throttle envelope drops $\ge 3.5\%$), Oversteer Corrections Count (detecting counter-steer reversals $d(\text{Steering})/dt \cdot \text{sign}(\text{TurnDirection}) < -2.5^\circ$), Peak Exit Acceleration in G-force ($G = \frac{\Delta v}{\Delta t \cdot 9.81}$ with 3-point moving average), Exit Speed at 100m post-apex, and an overall composite Traction Aggression Score (0–100) weighting ramp rate, commitment distance, and penalizing hesitations/corrections. Visualised via a 3-row stacked Plotly figure (`build_traction_exit_fig`) displaying Throttle Position (%) with initial, full-throttle, and hesitation markers, Speed profile (km/h), and Longitudinal Acceleration ($G$) traction drive. Integrated as a dedicated comparison section (`_render_traction_exit_section`) in `app.py` after Braking Analysis with 4 KPI cards and comparative advantage callouts, and as a 5th tab (`⚡ Traction & Exit`) in `render_maps_block`. Added 8 comprehensive unit tests in `tests/test_traction_exit.py` (113 total suite tests passing across 18 modules).
- **Decision #41**: *Flat-out corners & snap pick-ups in traction analysis (`FLAT_OUT_THROTTLE_PCT`)* — Real-data validation (2024 Bahrain) showed corners taken at full throttle (T3, T5, T12, T15) were scored as traction events with a 0.00 %/m ramp and a fabricated score of ~75. `_calculate_traction_metrics` now sets `flat_out` when throttle within ±10 m of the apex (or the nearest sample) stays ≥ 85%, leaving pick-up metrics and the score `None`; the window is deliberately tight so a lift for the next corner is not attributed to this one. When throttle goes closed-to-full between two samples, the ramp is measured from the preceding sample instead of collapsing to 0 %/m. Exit speed, peak exit G and oversteer corrections no longer depend on a pick-up being found. `_render_traction_exit_section` shows "Flat out" on the cards and a flat-out comparison summary.
- **Decision #42**: *Weekend Multi-Session Progression Tracker (`_build_weekend_progression_data`, `build_weekend_progression_fig`, `_render_weekend_progression_section`)* — Traces one driver across every session of the loaded Grand Prix. The summary and aggregation maths are pure functions (`_summarise_weekend_session`, `_aggregate_weekend_progression`) so they are testable offline; only `_build_weekend_progression_data` does I/O. Sessions are loaded laps-only (`telemetry=False`) and a failing session is listed under `skipped` instead of aborting. The section sits behind a button because a cold-cache batch load is slow. Improvement is reported both as raw practice → qualifying delta and as a gap-to-session-best change, the latter removing track evolution. Event name comes from the loaded session (`sess.event`), not the sidebar.
- **Decision #43**: *Clean Air vs Dirty Air Pace Impact & Overtaking Analysis (`_build_dirty_air_analysis`, `build_dirty_air_fig`, `_render_dirty_air_section`)* — Laps are filed into Clean Air (> 2.5 s), Dirty Air (0.8–2.5 s) and DRS / Battle (< 0.8 s) by the gap to the car immediately ahead, taken from the session clock (`Time`) at lap completion and averaged with the lap-start gap; non-adjacent positions yield no gap. The fuel / tyre trend slope is fitted on **clean-air laps only** — fitting every lap lets the model absorb the traffic effect it is trying to measure (traffic clusters early/late). Deficit is `dirty − clean` (positive = slower). Overtaking success = share of battle runs (consecutive DRS-range laps, plus the following lap) in which the driver gained a place without pitting. The section is Race / Sprint only and reads the session type from the loaded session (`sess.name`), not the sidebar.
- **Decision #44**: *Code review notes live in the code, not in separate files* — Supersedes Decision #24. The per-issue `code_review_issue_<n>.md` artifacts (#154, #155, #156, #157, #177, #183, #185, #187, #189) were merged into `# ── Review notes (#<n>) ──` comment blocks beside the code they describe, and the files were deleted. Review findings now travel with the code and cannot drift out of sync with it. Docs-only reviews (#183, #185, #187) had no code to attach to and were dropped; their substance is in the `DOCS.md` changelog.
- **Decision #45**: *Brag Video via PCA latent space, Pillow frames and optional MP4 (`_build_telemetry_latent_manifold`, `src/charts/video.py`)* — The latent manifold is a numpy-SVD PCA over standardised telemetry channels (no scikit-learn). Frames are drawn with Pillow (already a dependency) and streamed into the encoder one at a time. MP4 needs `imageio` + `imageio-ffmpeg`; when they are missing, or encoding fails, the clip falls back to a 360p ≤ 15 FPS animated GIF so the feature never hard-fails. Cost is bounded by `MAX_FRAMES` / `GIF_MAX_FRAMES` and a playback-speed control, and generation only runs on button press with the result kept in `st.session_state`. `generate_brag_video_frames` returns `(bytes, mime)` rather than bytes because the container can change. Review findings for this feature live as comments in `loader.py` (Decision #44).
- **Decision #46**: *Dedicated `DECISIONS.md`* — Long-form Architecture Decision Records (context, decision, maths, rejected alternatives, consequences) live in `DECISIONS.md`; this file keeps only the short rule. Append the next `ADR-0nn` and update its index when a change involves an architectural choice or algorithmic trade-off (Code Review checklist). Older ADRs are marked *(reconstructed)* because their rationale was inferred from code and history.
- **Decision #47**: *Tyre Stint Pace Degradation Matrix & Pit Window Re-optimisation Simulator (`_build_compound_deg_models`, `_optimise_strategies`, `_build_strategy_simulation`, `_render_strategy_simulator_section`)* — Pools fuel-decoupled stint fits across all drivers into one zero-fuel pace model per dry compound (`SOFT`, `MEDIUM`, `HARD`) with a floor on linear wear (`STRAT_MIN_DEG_S`) and a quadratic penalty beyond the cliff (`STRAT_CLIFF_K`) so the solver cannot extrapolate unrealistically long stints; unobserved compounds are estimated from a reference compound (`STRAT_COMPOUND_OFFSETS`) and marked `source="estimated"`. The solver evaluates every legal 0/1/2-stop compound sequence and pit lap exhaustively using $O(1)$ prefix sums and enforces the two-dry-compound rule. Pit loss is seeded from the circuit's measured grid median net pit loss (`_build_pit_transit_data`). Gated to Race and Sprint sessions.
- **Decision #48**: *Driver Driving Style DNA & Apex Aggression Spider Radar (`_calculate_driving_style_dna`, `_classify_driving_style`, `build_driving_style_dna_fig`, `_render_driving_style_dna_section`)* — Extracts a 6-axis normalised (0–100) driving style profile from a lap's telemetry (`Trail-Braking Modulation`, `Throttle Aggression`, `Steering Smoothness`, `RPM Exploitation`, `Apex Speed Commitment`, `High-Speed Aero Confidence`) and classifies the driver into an archetype badge (`Aggressive Trail-Braker`, `Early Throttle Committer`, `Smooth Momentum Driver`, `High-Speed Aero Specialist`, `Rev-Band Exploiter`, `Balanced All-Rounder`). Because standard FastF1 live-timing feeds omit the `Steering` channel, Axis 3 (`Steering Smoothness`) supports both direct `Steering` rotational velocity variance (`steering_source="steering"`) and an automatic `X/Y` trajectory yaw-rate / lateral-jerk fallback (`steering_source="trajectory"`), while corner apexes (`_detect_corner_apexes`) accept either `session.get_circuit_info().corners["Distance"]` or auto-detected local speed minima so all 6 axes are pure, deterministic, and always populated.
- **Decision #49**: *Corner Geometry & Minimum-Radius Apex Analysis (`_build_corner_geometry`, `_compare_corner_lines`, `build_corner_geometry_fig`, `_render_corner_geometry_section`)* — Curvature comes from X/Y position resampled on a 2 m arc-length grid and differentiated with a Savitzky-Golay filter whose window scales with speed (~1.1 s of travel, ≥ 30 m), because ~4 Hz position samples are ~20 m apart at top speed. Corners implying > 6.5 g are flagged `low_confidence`. The section refuses synthesised fallback traces (`Synthetic` column) rather than report curvature that was never driven. See `DECISIONS.md` ADR-032.
- **Decision #50**: *Micro-Sector Speed Delta & Dominance Timeline (`_build_microsector_delta`, `build_microsector_streamgraph_fig`, `_render_microsector_section`)* — Compares two laps on a 5 m grid and in 50 m micro-sectors that restart at each sector line. Each trace's ends are extended to t = 0 and t = official lap time, and Driver 2's distance is mapped piecewise onto Driver 1's at both drivers' sector lines, so lap and sector gaps equal official timing. Micro-sector winner = less time across the bin (not higher mean speed). Compare Mode only; same circuit only; declines `Synthetic` fallback traces. See `DECISIONS.md` ADR-033.
- **Decision #51**: *Start Line Reaction Time & Launch Telemetry Acceleration Analyzer (`_analyze_driver_launch`, `_build_launch_analysis_data`, `build_launch_analysis_fig`, `_render_launch_analysis_section`)* — Gated to Race and Sprint sessions (`R`, `S`, `Race`, `Sprint`). Isolates the initial standing-start acceleration pull on Lap 1 from lights out to Turn 1 braking (`[idx_move, idx_pull_end]`) before interpolating first-crossing 0–60, 0–100 and 0–200 km/h split times and distances (since whole-lap `Speed` is non-monotonic after Turn 1 braking). Combines clutch-drop RPM decay back-projection and initial speed ramp back-projection to recover sub-sample reaction latency (`reaction_time_ms`), evaluates cumulative wheelspin / throttle-feather slip (`wheelspin_index`, `traction_efficiency_pct`), wraps `sess.get_circuit_info()` in `try/except` so offline runs detect Turn 1 braking directly from telemetry, and declines `Synthetic` fallback or rolling-start (`min_speed > 25 km/h`) traces. See `DECISIONS.md` ADR-034.
- **Decision #52**: *Unified `./cache`, Shared `@st.cache_resource` Sessions, Lazy Telemetry & `@st.fragment` Isolation (`CACHE_DIR`, `load_session`, `ensure_session_telemetry`)* — `CACHE_DIR` defaults to repo-root `./cache` (matching `README.md`, `AGENT.md`, and `Dockerfile`'s `/app/cache` mount) with `FASTF1_CACHE_DIR` env override and read-only fallback to `LEGACY_CACHE_DIR` (`src/data/cache`). `load_session` is wrapped in `@st.cache_resource(max_entries=8, ttl=3600)` so browser sessions share parsed `Session` objects, `load_schedule` uses `@st.cache_data`, `app.py` loads laps-first (`load_telemetry=False`) and calls thread-safe `ensure_session_telemetry()` before telemetry sections, `matplotlib` and `src.charts.video` are lazy-imported, and 6 interactive heavy sections (`Teammate Battle`, `Grid Heatmap`, `Race Control Feed`, `Track Map`, `Brag Video`, `Weekend Progression`) are isolated in `@st.fragment`. See `DECISIONS.md` ADR-035.
- **Decision #53**: *Unique `st.plotly_chart` Keys, Unindented Markdown HTML, Same-Session Telemetry Key Fallback & Historical Weather Pace Fallback (#204, #205–#210, `0fe0e6a`)* — Every `st.plotly_chart` rendered inside reusable components, `st.tabs`, or sections shown more than once (e.g. standalone Corner Exit Traction vs Track Map Tab 5, or Multi-Session Compare tabs) must pass a deterministic unique `key=` (`sess_k` + `key_suffix`) to prevent `StreamlitDuplicateElementId` (#208). Multi-line HTML strings passed to `st.markdown(..., unsafe_allow_html=True)` must not contain ≥ 4 leading spaces after a blank line (CommonMark parses them as `<pre><code>` blocks), and `COMPOUND_COLOURS` lookups must extract `pal["fill"]` (`0fe0e6a`). In single-session Compare Mode where `sess_key2` is `None`, Driver 2 telemetry uses `sess_key2 or sess_key` (#209). On 2018–2022 Jolpica-F1 sessions where `TrackTemp` is absent, `build_weather_correlation_fig` still plots driver lap-pace traces accompanied by an explanatory `st.info` banner (#210). See `DECISIONS.md` ADR-036.
- **Decision #54**: *Team Radio Timeline (`_load_team_radio`, `_build_team_radio`, `build_team_radio_fig`, `_render_team_radio_section`, #211)* — A clip's time is the one in its MP3 file name when that is 0–120 s before OpenF1's `date`, otherwise `date`. Each clip is placed on its own driver's laps. Only `livetiming.formula1.com` links are played. Clip lists are saved to disk only when the session is over 6 h old. `_radio_event_kind` is separate from `_build_race_control_messages`, which missed the 2026 wording "VSC DEPLOYED" until #215.
- **Decision #55**: *Official Overtake Map (`_classify_overtakes`, `_locate_overtakes`, `_overtake_tables`, `build_overtake_map_fig`, `_render_overtakes_section`, #212)* — OpenF1 `overtakes` entries are on-track passes only when neither car was in the pit lane (pit entry − 5 s to pit exit + 10 s) and the car passed was not on the last lap of a retirement (last lap ending over 5 min before the race's final lap). Position: FastF1 GPS within 2 s of the pass, else the same share of the lap on the session's fastest lap. Corner = nearest official corner by distance, wrapping the line; corners are projected onto the same reference lap. Passes cluster at timing loops, so hotspots name the corner nearest the loop.
- **Decision #56**: *Battle & DRS Train Detector (`_close_laps_from_intervals`, `_detect_battles`, `_detect_trains`, `_load_battles`, `_render_battles_section`, #213)* — A lap is close when ≥ 50% of a driver's OpenF1 `intervals` samples on it are within `BATTLE_CLOSE_GAP_S` (1.0 s) of the car a place ahead at the end of that lap; samples during SC (deployed → restart lap), VSC (deployed → ending + 15 s), red flag (→ first lap start after the pit exit opens) or either car's pit window are dropped, and lap 1 is skipped. A battle is the same pair close on ≥ 2 consecutive laps; its outcome comes from the order on the lap after. A DRS train is a chain of ≥ 3 cars each close behind the next. Without `intervals` (pre-2023), each lap is judged on its lap-end gap. Keep `BATTLE_CLOSE_GAP_S` distinct from #157's 0.8 s `BATTLE_GAP_S`: the module is one namespace, so reusing the name silently changes the Clean / Dirty Air zones.
- **Decision #57**: *Championship Progression & Title Scenarios (`_load_championship_state`, `_champ_contention`, `_leader_requirement`, `_next_event_scenarios`, `_build_points_progression`, `_render_championship_section`, #214)* — Jolpica is the authority for points and wins; OpenF1 `championship_*` only feeds the session swing. The baseline follows the loaded session: Race → standings after round N; Sprint, or anything after it that weekend → round N−1 plus the sprint; earlier sessions → round N−1. Progression is summed from paged `results.json` / `sprint.json` (Jolpica returns HTTP 429 after a short burst, so never loop over per-round standings) and corrected by bisecting any difference from the official totals. Ties are decided on Grand Prix wins only; equal wins count as still open. Cached fetchers raise `ChampFetchError` instead of returning `None`, so a failure is never cached.
- **Decision #58**: *OpenF1 sessions are matched by `session_name` first (`_resolve_openf1_session_meta`, #214)* — OpenF1 gives a Sprint `session_type: "Race"` and a Sprint Shootout `"Qualifying"`. `session_type` is only a fallback when no name matches. In `app.py`, never write `st.session_state[x]` where `x` is also a widget key (`tests/test_session_compare_keys.py`).
- **Decision #59**: *Safety Car / VSC Strategy Impact (`_neutral_periods`, `_merge_periods`, `_build_sc_impact`, `_load_sc_impact`, `build_sc_slope_fig`, `_render_sc_impact_section`, #215)* — Periods come from race control: SC deployed → the leader's next lap start after "in this lap" (a new deployment before that lap start cancels the restart); VSC deployed → "ending" + `BATTLE_VSC_END_S`, or the moment a Safety Car or red flag takes over; red flag → first lap start after the pit exit opens. Overlaps merge to the most severe kind. Use the **leader's** lap starts (`groupby(LapNumber).min()`) for restarts and lap numbers, never any car's: a lapped car crossing the line is not a restart. Time lost by a stop is measured against other cars' clean laps that started within `SCI_REF_WINDOW_S` (60 s), not the same lap number, and needs `SCI_MIN_REF_CARS`; red flag stops get none. Race control from the free APIs names its lap column `Lap`; `_build_race_control_messages` renames it to `LapNumber` and classifies messages starting "VSC" before the Safety Car checks. See `DECISIONS.md` ADR-041.
- **Decision #60**: *Ghost Lap Head-to-Head Animation (`_build_ghost_lap_data`, `_build_ghost_lap_cached`, `build_ghost_lap_fig`, `_render_ghost_lap_section`, `_frag_ghost_lap`, #216)* — Reuses `_monotone_trace` and `_sector_distances` (#199) so both laps are anchored to official lap times and aligned at sector lines (`gap_s[-1] == dur2 - dur1`). Animation frames update only car traces `[2, 3]` plus the live HUD annotation (never duplicating static track coordinates), scaled by `1×`–`8×` playback speed. Built strictly on button press using `_get_telemetry_for_map` and cached in `st.session_state` inside `_frag_ghost_lap`; works for Driver Compare and same-circuit Session Compare (refuses different circuits). See `DECISIONS.md` ADR-042.
- **Decision #61**: *Web app and Android app (`static/`, `.streamlit/config.toml`, `render.yaml`, `android/`, #223)* — The analysis always runs on a Python server; the Android app is a WebView shell with no libraries and no analysis code, so features are added only in the Streamlit app. The manifest and icons are files in `static/` (needs `enableStaticServing`); never embed them in the page again, and keep `start_url` relative to `app/static/`. `theme.base` stays `dark`, because the app draws its own light mode. `ServerAddress.java` is the only place that decides which addresses are allowed: `http` for local networks only, and other sites open in the browser. Signing keys come from environment variables or GitHub secrets, never the repository. The sidebar closes after **Load Session(s)** on screens up to 768 px; the handler in `inject_styles` finds the button by its label, so change both together. See `DECISIONS.md` ADR-043.
- **Decision #62**: *Pages app, shared replay player, Material theme (`web/`, `src/data/replay.py`, `src/ui/styles.py`, #224)* — `web/onboard.js` (loaded first), `web/replay.js` and `web/replay.css` are used by both the Pages app and the dashboard (`_replay_html` inlines them), so check both after a change. The file format is written by `encode` and read by `PitWallReplay.decode`; raise `VERSION` if it changes and rebuild the `replay-data` branch. Generated replays never go on `main`. The Pages app loads nothing from other sites (strict CSP) and must work offline. Never animate the synthetic positions of `FreeF1Session`: `_load_replay` uses the published OpenF1 file or returns None. Theme colours are the `--md-*` tokens, kept the same in `styles.py`, `web/replay.css` and `.streamlit/config.toml`; new controls use them instead of fixed colours. Official corner numbers are passed to `mount` as `corners` (from `index.json` on Pages, `_replay_corners` in the dashboard); without them the Corner camera is hidden, never guessed. In the on-board view show only readings that are in the data (no invented gear, throttle or revs). Do not add a CSS rule that sizes `iframe`, it crops the player. See `DECISIONS.md` ADR-044.

---

## Running the Project

### Local (development)

```bash
python3.11 -m streamlit run app.py
# Access at http://localhost:8501
```

### Docker

```bash
docker build -t pitwall .
docker run -p 8501:8501 -v $(pwd)/cache:/app/cache pitwall
```

### Health check

The app is healthy when:

- The sidebar loads with year / GP / session selectors
- Clicking **⬇️ Load Session** loads data without a Python traceback
- The driver banner, lap summary metrics, Lap Time History, Stint Timeline, and Telemetry charts all render

---

## Maintenance Responsibilities

### 🔁 Routine Checks

- [ ] **Streamlit deprecation warnings** — check the console after each run. Replace any deprecated parameters immediately (e.g. `use_container_width` → `width`).
- [ ] **FastF1 version compatibility** — after `fastf1` upgrades, verify `pick_drivers`, `pick_quicklaps`, `get_driver`, `laps["Compound"]` still work as expected.
- [ ] **Team colour accuracy** — update `TEAM_COLOURS` in the Constants block each season when constructors change liveries or names.
- [ ] **Team logo URLs** — `_team_logo()` references `media.formula1.com` URLs. Validate annually; update filenames if F1 restructures their CDN.

### 🐛 Bug Fix Protocol

1. Reproduce the bug locally with `python3.11 -m streamlit run app.py`.
2. Identify the responsible section using the Architecture Map above.
3. Fix with the minimal change — do not refactor surrounding code unnecessarily.
4. Run `python3 -m py_compile app.py` to confirm no syntax errors.
5. Reload the browser and validate the affected chart/feature.
6. Commit with a descriptive message: `fix: <what was broken and how it was fixed>`.

### ➕ Adding New Features

1. Identify the correct insertion point using the Architecture Map.
2. Follow the section pattern: `# ── Section Name ──────` header comment.
3. Use `@st.cache_data(show_spinner=False, ttl=3600)` for any data-loading function.
4. Use `st.plotly_chart(fig, width="stretch")` for all Plotly charts (never `use_container_width`).
5. Use `st.pyplot(fig, width="stretch")` for all Matplotlib charts. Do not use hardcoded `min-width` CSS on `stImage` containers; allow Streamlit's native responsive scaling to fit mobile viewports dynamically without clipping.
6. Update `README.md` Key Features and How to Use sections.
7. Commit code and README separately or together — always keep them in sync.

### 🗑️ Dead Code Policy

- Do not leave unused variables, computed values, or imports in `app.py`.
- Before removing, verify with `grep` that the variable name has no other usages.
- Known past cleanups:
  - `n_drivers`, `y_pos`, `label` — removed from `_stint_fig` (were assigned but never read).
  - `_CMP_PALETTE`, `cmp_dot`, `cmp_colours_map` — removed when compound colours were consolidated into `COMPOUND_COLOURS`.

---

## Coding Standards

| Standard | Rule |
| --- | --- |
| **Python version** | 3.11+ syntax only |
| **Streamlit API** | Use `width='stretch'` / `width='content'` — never `use_container_width`; pass a unique `key=` to `st.plotly_chart` in tabs and reusable sections (#208) |
| **HTML injection** | Always include `unsafe_allow_html=True`; always sanitise user-derived values; never indent multi-line HTML by ≥ 4 spaces after a blank line (`0fe0e6a`) |
| **f-strings** | Preferred for all string formatting |
| **Type hints** | Required on all new function signatures |
| **Docstrings** | One-line summary on all `@st.cache_data` and data-builder functions |
| **Comments** | Section headers with `# ── Name ──────` (80-char line) |
| **`plt.close()`** | Always call `plt.close(fig)` immediately after `st.pyplot(fig)` |
| **Error handling** | Wrap FastF1 data access in `try/except Exception`; never let a chart crash the whole page |
| **`_all_laps` pattern** | Extract as `_all_laps: pd.DataFrame = pd.DataFrame(sess.laps.copy())`. The `pd.DataFrame()` cast is **required** — `fastf1.core.Laps` is a subclass that raises `UnhashableParamError` in `@st.cache_data`. Inside builders, filter by `laps_df[laps_df["Driver"] == driver].copy()` — **never** `.pick_drivers()` on a plain DataFrame |

---

## Dependency Versions (as of last update)

```
fastf1>=3.3.0
streamlit>=1.44.0
matplotlib>=3.8.0
pandas>=2.2.0
numpy>=1.26.0
plotly>=5.18.0
curl-cffi>=0.5.10
kaleido>=0.2.1
fpdf2>=2.7.5
Pillow>=10.0.0
pyarrow>=14.0.0
pytest>=8.0.0
pytest-mock>=3.12.0
imageio>=2.34.0
imageio-ffmpeg>=0.5.1
```

When upgrading any dependency:

1. Test locally with the new version.
2. Update `requirements.txt`.
3. Rebuild the Docker image and verify.
4. Note any breaking API changes in a commit message.

---

## Known Limitations

| Limitation | Notes |
| --- | --- |
| Active & ongoing sessions | Live sessions can be streamed in real-time via the sidebar **🔴 Real-Time Live Timing Mode** (SignalR client). For historical analysis, static timing databases become available on F1's CDN typically 2–24h after the session concludes. |
| Very recent sessions | FastF1 may not have timing data for sessions less than ~24h old. Show a clear `st.error` message. |
| Safety Car / Red Flag laps | Filtered out of Lap Time History and Fuel-Adjusted Pace using `> 2.5× median` outlier removal. |
| ~~`@st.cache_data` + `session_state`~~ | ✅ **Resolved** — All 7 data-builder functions now receive `laps_df` as an explicit parameter. `_all_laps` extracted once after session load. No cached function accesses `st.session_state["session"]` internally. |
| `fastf1.core.Laps` hashing | `sess.laps` is a pandas subclass with custom state. Streamlit's `@st.cache_data` hasher raises `UnhashableParamError` on it. Always cast: `pd.DataFrame(sess.laps.copy())`. Inside builders use `laps_df[laps_df["Driver"] == driver]` not `.pick_drivers()`. |
| Headshot availability | Older sessions (pre-2021) may not have `HeadshotUrl` in FastF1. The `onerror` JS attribute hides broken images silently. |
| Theme toggle first-click | Due to Streamlit's execution order, the first theme toggle click may not visually update the top bar. A second click always works. |
| ~~Pit Stop Efficiency Leaderboard~~ | ✅ **Resolved in #189 / PR #191** — Full-field efficiency leaderboard with rank numbering (#), theme-adaptive styling, format_func driver labels, and robust driver alias matching. |
| Weekend Progression load time | `_build_weekend_progression_data` loads every session of the event (laps-only). Slow on a cold cache, so the section is behind a button (Decision #42). |
| Overtaking success rate | Counts any place gained during a DRS-range run (own pit laps excluded). A place gained because the car ahead pitted or retired is not filtered out, so the rate can be slightly optimistic. |
| Brag video MP4 encoding | Needs `imageio` + `imageio-ffmpeg`. Without them (or if encoding fails) the output is a lower-quality GIF. The MP4 path has not been exercised in this repo's test environment (no ffmpeg), only the GIF path and the fallback logic. |

---

## GitHub Workflow

This section defines the mandatory git procedure for all changes to this repository. Whenever a code change (bug fix or feature request) is requested, follow these steps — no exceptions.

### Step-by-step procedure

```
1. Create a GitHub Issue describing the bug or feature request:
   gh issue create --title "<type>: <short summary>" --body "<description>" --label "<bug/enhancement>"

2. Pull latest changes and checkout a dedicated feature/fix branch:
   git checkout main
   git pull
   git checkout -b <prefix>/<short-description>  # e.g., fix/session-data-unavailable

3. Implement your code changes in app.py following the Coding Standards (including safety validation and state clearing: see below).

4. Verify syntax before staging:
   python3 -c "import ast; ast.parse(open('app.py').read()); print('Syntax OK')"

5. Stage, commit, and push your changes to origin:
   git add app.py
   git commit -m "<type>: <short summary>

   Closes #<issue_number>"
   git push -u origin <branch-name>

6. Open a GitHub Pull Request:
   gh pr create --title "<type>: <short summary>" --body "Closes #<issue_number>"

7. Merge the PR and delete the branch:
   gh pr merge --merge --delete-branch

8. Clean up local repository:
   git checkout main
   git pull
   git fetch -p
```

### Safety & Robustness Standards

When modifying session loading or accessing session attributes, you must implement the following safeguards:

- **Validate Lap Data on Load**: Immediately after loading a session using `load_session()`, verify that the laps data is available and not empty. Accessing `.laps` throws a `ValueError` if the session is cancelled or too recent.

  ```python
  sess = load_session(year, gp, session_type)
  if not hasattr(sess, "laps") or sess.laps is None or sess.laps.empty:
      raise ValueError("No lap data available for this session.")
  ```

- **Prevent Stuck UI Lockups**: When loading or validating data fails and raises an exception, clear any invalid session objects from `st.session_state` inside the `except` handler before calling `st.stop()`. This ensures that subsequent Streamlit reruns return the user to a clean landing page rather than locking them in a broken state loop.

  ```python
  st.session_state["session"] = None
  st.session_state["session2"] = None
  st.session_state["sess_key"] = None
  st.session_state["sess_key2"] = None
  ```

- **Requests Monkey-Patching Caching Compatibility**: When monkey-patching `requests` (e.g., to bypass CloudFront blocks via `curl_cffi`), the returned custom `Response` objects must mock the `raw` attribute using a local `MockRaw` class. If `resp.raw` is `None` or lacks essential properties, `requests_cache` will crash during serialization with `AttributeError: 'NoneType' object has no attribute '_request_url'`.

- **Explain New Sections In The App**: A new analysis section opens with a collapsed `st.expander("ℹ️ How to read this")` (what the chart shows, what is counted or left out, the data's limits), and its filters carry `help=` tooltips, as in the Team Radio, Overtake Map, Battle & DRS Train, Championship and Safety Car & VSC Impact sections (#211–#215). Build numbers in that text from the module constants (e.g. `BATTLE_CLOSE_GAP_S`) rather than typing them, and add a landing-page tile when the section is a headline feature.

---

### Commit message convention

| Prefix | When to use | Example |
| --- | --- | --- |
| `feat:` | New user-visible feature added | `feat: add Ideal Lap vs Actual Lap section` |
| `fix:` | Bug or runtime error corrected | `fix: _all_laps cast to plain DataFrame to avoid UnhashableParamError` |
| `refactor:` | Internal code restructure, no behaviour change | `refactor: fix cache isolation — pass laps_df to all builder functions` |
| `docs:` | Documentation-only change | `docs: update DOCS.md caching table and AGENT.md roadmap` |
| `chore:` | Dependency update, config tweak | `chore: pin fastf1==3.4.1 in requirements.txt` |
| `style:` | CSS or UI-only visual change | `style: update leaderboard table row highlight colour` |

Keep the summary under 72 characters. Add a body after a blank line for complex changes.

---

### What must be committed together

| Change made | Must also commit |
| --- | --- |
| New feature in `app.py` | `README.md` (feature bullet) + `DOCS.md` (pipeline, chart inventory, roadmap) + `AGENT.md` (architecture map if lines shifted) |
| Bug fix in `app.py` | `DOCS.md` and `AGENT.md` if the fix changes documented behaviour or known limitations |
| Architecture change (e.g. caching pattern) | `DOCS.md` §5 caching section + `AGENT.md` coding standards + known limitations |
| `requirements.txt` update | Rebuild Docker image locally; note version change in commit message |
| Docs-only update | No code commit required |

> **Never commit `cache/`** — it is gitignored. Never force-add it.

---

### Syncing with remote (daily start-of-session)

Always pull before starting any work session:

```bash
git pull
```

If there are conflicts in `app.py`, resolve manually. The file is a linear script — conflicts are usually in disjoint sections and can be resolved without context loss.

---

### Branch policy

This project enforces a strict **branch-and-PR policy** for all non-trivial changes (fixes or feature requests). Direct pushes to `main` are restricted to documentation-only updates or minor copy changes. All code modifications must be developed in a separate branch and merged via Pull Request (PR) to ensure code quality and stability.

---

### Issues

GitHub Issues track bugs, feature requests, and technical debt items.

**When to raise an issue:**

| Situation | Type | Label |
| --- | --- | --- |
| Chart crashes or shows wrong data | Bug report | `bug` |
| New analytical feature request | Feature request | `enhancement` |
| FastF1 API deprecation / breaking change | Maintenance | `chore` |
| Slow load or cache problems | Performance | `performance` |
| Documentation gap or error | Docs | `documentation` |

**Managing via GitHub CLI (`gh`):**

```bash
gh issue list                    # View all open issues
gh issue view 1                  # View details for issue #1
gh issue close 1                 # Close issue #1
gh issue create --title "..." --body "..." --label "bug"  # Create new issue
```

**Issue body template:**

```
## Description
What is happening / what is needed?

## Steps to reproduce (bugs only)
1. Load session: [year, GP, session type]
2. Select driver: [driver number]
3. Observe: [what went wrong]

## Expected behaviour
[what should happen]

## Environment
- Python: 3.11.x  |  Streamlit: x.x.x  |  FastF1: x.x.x  |  OS: macOS / Linux
```

**Auto-closing via commit message:**

```
fix: correct lap outlier filter for sprint sessions

Closes #12
```

---

### Pull Requests

Opening a PR before merging significant changes creates a reviewable diff and documents intent — recommended even for solo work. Whenever there is a separate branch merging into the main branch, follow the pull request steps to make sure everything is stable and working correctly.

**Open a PR for:**

- Any change adding more than ~50 lines to `app.py`
- New sections in the rendering pipeline
- Architectural changes (caching, state, helper functions)
- Changes touching more than one file

**Direct push to `main` is acceptable for:**

- One-line bug fixes
- Documentation-only changes
- Trivial copy / wording updates

**PR title** — same format as commit messages:

```
feat: add Sector Heatmap section
fix: resolve UnhashableParamError on fastf1.core.Laps
docs: sync DOCS.md with Ideal Lap implementation
```

**Managing via GitHub CLI (`gh`):**

```bash
gh pr create --title "feat: ..." --body "Closes #1"  # Push branch and open PR
gh pr list                                           # View open PRs
gh pr checkout 5                                     # Checkout PR #5 locally to test
gh pr merge                                          # Merge current PR into main interactively
```

**PR body template:**

```markdown
## What changed
Brief description of what was added / changed / fixed.

## Why
Motivation or context for the change.

## Files changed
- `app.py` — [describe changes]
- `README.md` — [if applicable]
- `DOCS.md` — [if applicable]

## Testing done
- [ ] Pytest unit tests pass (`python3.11 -m pytest tests/`)
- [ ] Syntax check passes
- [ ] App starts without error
- [ ] Affected section renders correctly
- [ ] Compare mode tested (if applicable)
- [ ] Dark mode and light mode verified

## Related issues
Closes #[issue number]
```

---

### Code Review

Before merging any PR or pushing a significant change directly to `main`, you **MUST** perform a formal code review against the checklist below. Record the findings as a `# ── Review notes (#<number>) ──` comment block directly above the code they cover (the function, constant or section header): defects found and how they were fixed, the reasoning behind non-obvious choices, known limitations, and what was and was not verified. Do **not** create separate `code_review_issue_<n>.md` files; existing notes live in `src/data/loader.py`, `src/charts/plotly.py`, `src/ui/components.py` and the `app.py` module docstring.

Checklist:

**Correctness**

- [ ] No `st.session_state["session"].laps` accessed inside a `@st.cache_data` function
- [ ] `laps_df` passed as `pd.DataFrame(sess.laps.copy())` — not raw `fastf1.core.Laps`
- [ ] Driver filtering uses `laps_df[laps_df["Driver"] == driver]` — not `.pick_drivers()`
- [ ] All new `@st.cache_data` functions include `sess_k: str` in their signature
- [ ] All new UI showing driver identifiers wraps them in `_fmt_driver(drv)`
- [ ] No new inline compound colour dicts — `COMPOUND_COLOURS` is the only source of truth

**Code quality**

- [ ] Type hints on all new functions
- [ ] One-line docstring on all new `@st.cache_data` and data-builder functions
- [ ] Section headers follow `# ── Name ────────────────────────────` format
- [ ] `plt.close(fig)` called immediately after every `st.pyplot(fig)`
- [ ] All FastF1 data access wrapped in `try/except Exception`

**Documentation**

- [ ] `README.md` updated if user-visible behaviour changed
- [ ] `DOCS.md` rendering pipeline updated if a new section was added
- [ ] `DOCS.md` chart inventory updated if a new chart was added
- [ ] `AGENT.md` architecture map line ranges updated if sections shifted
- [ ] `DOCS.md` roadmap item marked ✅ Done if it was implemented
- [ ] `DECISIONS.md` updated with new ADR entry if architectural choices or algorithmic trade-offs were made (Issue #172)

**Syntax & Testing**

- [ ] Pytest unit tests pass (`python3.11 -m pytest tests/`)
- [ ] Codebase compile check passes (`python3 -m py_compile app.py src/data/loader.py src/ui/styles.py src/ui/components.py src/charts/matplotlib.py src/charts/plotly.py src/charts/video.py`)

---

## Escalation & Out-of-Scope Rules

The agent must **not** autonomously:

- Change the project's modular `src/` architecture or introduce unauthorized third-party framework layers.
- Switch from Streamlit to any other framework.
- Add paid API keys or external data sources beyond FastF1 + Ergast.
- Modify or delete the `cache/` directory contents.
- Push directly to `main` without a descriptive commit message.

These require explicit approval from the project owner before implementation.

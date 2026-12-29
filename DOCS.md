# 📖 Developer Documentation — Pit Wall F1 Telemetry Dashboard

> **Audience:** Software engineers contributing to, extending, or debugging this project.
> **Companion files:** `README.md` (user-facing), `AGENT.md` (AI maintenance agent spec), `DECISIONS.md` (architecture decision records: why the code is the way it is).



---

## Table of Contents

1. [Quick Docker Commands](#quick-docker-commands)
2. [Project Philosophy](#1-project-philosophy)
3. [Technology Stack](#2-technology-stack)
4. [Application Lifecycle](#3-application-lifecycle)
5. [Data Layer — FastF1](#4-data-layer--fastf1)
6. [Caching Strategy](#5-caching-strategy)
7. [State Management](#6-state-management)
8. [Helper Function Reference](#7-helper-function-reference)
9. [CSS Architecture](#8-css-architecture)
10. [Rendering Pipeline](#9-rendering-pipeline)
11. [Chart Inventory](#10-chart-inventory)
12. [Theme System](#11-theme-system)
13. [Driver Name Mapping](#12-driver-name-mapping)
14. [Extending the Dashboard — How to Add a New Feature](#13-extending-the-dashboard--how-to-add-a-new-feature)
15. [Common Pitfalls & Gotchas](#14-common-pitfalls--gotchas)
16. [Performance Notes](#15-performance-notes)
17. [Testing](#16-testing)
18. [Future Roadmap](#17-future-roadmap)
19. [Solved Issues & Changelog](#18-solved-issues--changelog)
20. [Multi-Driver Grid Analysis & Heatmaps Architecture](#19-multi-driver-grid-analysis--heatmaps-architecture)
21. [Post-Race Debrief Exporter (PDF)](#20-post-race-debrief-exporter-pdf)
22. [Driver Consistency Index & Stint Pace Distribution Architecture](#21-driver-consistency-index--stint-pace-distribution-architecture)
23. [Track Temperature & Weather Impact Correlation Architecture](#22-track-temperature--weather-impact-correlation-architecture)
24. [Multi-Year Historical Lap Comparison Architecture](#23-multi-year-historical-lap-comparison-architecture)
25. [Corner Analysis — Steering & DRS Telemetry Subplots Architecture](#24-corner-analysis--steering--drs-telemetry-subplots-architecture)
26. [Predictive Tyre Degradation & Thermal Crossover Matrix Architecture](#25-predictive-tyre-degradation--thermal-crossover-matrix-architecture)
27. [Interactive Telemetry Channel Toggle & Custom Trace Filtering Architecture](#26-interactive-telemetry-channel-toggle--custom-trace-filtering-architecture)
28. [High-Throughput Multi-Format Telemetry Exporter Architecture](#27-high-throughput-multi-format-telemetry-exporter-architecture)
29. [Braking Efficiency & Trail-Braking Zone Analysis Architecture](#28-braking-efficiency--trail-braking-zone-analysis-architecture)
30. [Gear Shift Strategy & RPM Power Band Optimization Architecture](#29-gear-shift-strategy--rpm-power-band-optimization-architecture)
31. [Speed Trap & Intermediate Velocity Radar Breakdown Architecture](#30-speed-trap--intermediate-velocity-radar-breakdown-architecture)
32. [Fuel-Corrected Pure Tyre Degradation & Fuel Burn Decoupler Architecture](#31-fuel-corrected-pure-tyre-degradation--fuel-burn-decoupler-architecture)
33. [Intra-Team Teammate Battle & Qualifying Delta Matrix Architecture](#32-intra-team-teammate-battle--qualifying-delta-matrix-architecture)
34. [Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown Architecture](#33-pit-lane-transit-loss--in-lap--out-lap-performance-breakdown-architecture)
35. [Track Evolution & Grip Improvement Ramp Index Architecture](#34-track-evolution--grip-improvement-ramp-index-architecture)
36. [Corner Exit Traction & Throttle Pick-Up Aggression Analysis Architecture](#35-corner-exit-traction--throttle-pick-up-aggression-analysis-architecture)
37. [Architecture Decision Records](DECISIONS.md) — why each design choice was made (separate file)

---

## Quick Docker Commands

From the project root:

```bash
docker build -t fastf1_pitwall .
```

```bash
docker run --rm -p 8501:8501 \
  -v "$PWD/cache:/app/cache" \
  --name fastf1-pitwall \
  fastf1_pitwall
```

The application runs on port `8501` and uses `/app/cache` for FastF1 session caching. This is the standard local Docker workflow for the dashboard.

---

## 1. Project Philosophy

The Pit Wall dashboard is built around three principles:

| Principle | What it means in practice |
|---|---|
| **Modular Architecture** | Monolithic `app.py` has been refactored into a modular layout under `src/` to separate data loading, UI widgets, and plotting logic. |
| **Data first** | All UI derives from FastF1 data — no hardcoded lap times, driver stats, or team info. |
| **Zero backend** | Streamlit *is* the server. No Flask, no REST API, no database. FastF1 caching replaces a database. |



---

## 2. Technology Stack

| Layer | Library | Version | Role |
|---|---|---|---|
| Web framework | Streamlit | ≥ 1.44 | UI, routing, state, server |
| F1 data | FastF1 + OpenF1 + MultiViewer + Jolpica-F1 | ≥ 3.3 | Multi-tier zero-auth session loading, 6-channel telemetry, circuit corners, weather, race control, and historical lap timings |
| Static charts | Matplotlib | ≥ 3.8 | 6-channel telemetry, speed delta (transparent overlay) |
| Interactive charts | Plotly | ≥ 5.18 | Track map, lap history, stint timeline, gap chart |
| Data wrangling | Pandas | ≥ 2.2 | All lap/telemetry DataFrames |
| Numerics | NumPy | ≥ 1.26 | Interpolation for speed delta, position replay |
| HTTP request engine | curl-cffi | ≥ 0.5.10 | TLS fingerprint impersonation to bypass anti-bot / CloudFront filters |



---

## 3. Application Lifecycle

Streamlit re-runs the **entire script** from top to bottom on every user interaction. Understanding this is essential for working on this codebase.

```
Browser interaction
        │
        ▼
  Streamlit reruns app.py top → bottom
        │
        ├─ 1. PWA manifest link, meta tags & phone sidebar handler (components.html, height=0, silent)
        ├─ 2. Page-transition JS injected (MutationObserver)
        ├─ 3. CSS injected (design system + theme override)
        ├─ 4. Constants & helpers defined
        ├─ 5. Sidebar rendered (year/GP/session selectors, load button)
        ├─ 6. Session state checked → load session if Load button pressed
        ├─ 7. Landing screen shown if session not loaded (welcome card, 6 feature tiles) → st.stop()
        ├─ 8. Session Info Header rendered (_session_info_header)
        ├─ 9. Driver & lap selectors rendered
        ├─ 10. Telemetry fetched (session_state cache)
        ├─ 11. Driver banner + metrics rendered
        ├─ 12. Charts rendered in sequence (Lap History → Fuel-Adj → Stints → Telemetry → Export → Leaderboard → Gap → Map)
        └─ End of script
```

> **Key implication:** Every variable is re-evaluated every rerun. Only `st.session_state` and `@st.cache_data` persist across reruns.



---

## 4. Data Layer — FastF1

### Session Loading

```python
sess = fastf1.get_session(year, gp, session_type)
sess.load(telemetry=True, laps=True, weather=True, messages=True)
```

`sess.load()` downloads and caches to `./cache/`. First call per session takes 10–30 seconds; subsequent calls return in milliseconds from disk.

> [!NOTE]
> **Active/Ongoing Sessions:** Completed sessions load directly via FastF1's static timing cache. For ongoing active race weekends, the dashboard also supports real-time live timing via SignalR WebSocket stream recording and parsing (`start_live_recorder`, `stop_live_recorder`, `get_live_recorder_status`, and `load_live_session` in `src/data/loader.py`, Issue #84).

### Key FastF1 Objects

| Object | Type | How accessed | Contains |
|---|---|---|---|
| `sess.laps` | `Laps` (DataFrame subclass) | Direct | All laps for all drivers — LapTime, Compound, TyreLife, Position, SpeedST, Sector times, etc. |
| `sess.laps.pick_drivers(drv)` | `Laps` | Method | Filtered to one driver |
| `sess.laps.pick_quicklaps()` | `Laps` | Method | Removes laps with anomalous times (pit laps, SC laps) |
| `lap.get_car_data().add_distance()` | `Telemetry` | Method on a single lap row | Speed, Throttle, Brake, RPM, nGear, DRS + Distance column |
| `sess.get_driver(drv_num)` | `dict` | Method | Abbreviation, LastName, TeamName, HeadshotUrl, TeamColour |
| `sess.weather_data` | DataFrame | Attribute | Air/track temp, humidity, rainfall per timestamp |
| `sess.race_control_messages` | DataFrame | Attribute | Track status flags |
| `sess.event` | `Event` (Series) | Attribute | Circuit name, country, round number, date |

### Driver Numbers vs Names

FastF1 identifies drivers by **number strings** (`"4"`, `"81"`), not names. Always use numbers as the internal key. Convert to display names only at render time via `_fmt_driver1()` / `_fmt_driver2()`.



---

## 5. Caching Strategy

Three distinct cache layers are in use:

### Layer 1 — Unified FastF1 & Free API disk cache (`./cache`)
```python
CACHE_DIR = os.environ.get("FASTF1_CACHE_DIR") or ROOT_CACHE_DIR   # ./cache
fastf1.Cache.enable_cache(CACHE_DIR)
```
Persists raw FastF1 `.ff1pkl` archives and zero-auth OpenF1 / MultiViewer / Jolpica-F1 JSON responses (`./cache/free_api_cache/`) to disk. Lives in `./cache/` (gitignored, matching Docker's `-v "$PWD/cache:/app/cache"` volume mount) and survives app restarts. Legacy entries in `./src/data/cache/` (`LEGACY_CACHE_DIR`) are checked automatically as a read-only fallback (#203).

### Layer 1b — Real-Time Live Timing Stream Data (`fastf1.livetiming`)
```python
start_live_recorder(filename="live_timing.txt")
load_live_session(year, gp, session_type, live_filename="live_timing.txt")
```
Streams and records active SignalR WebSocket packets directly from F1's live timing server. Uses `fastf1.livetiming.client.SignalRClient` in a background thread to record raw text messages, and parses saved `.txt` streams into structured FastF1 session objects via `fastf1.livetiming.data.LiveTimingData`.

While Live Timing Mode is on, `render_live_status_banner(status, auto_refresh, interval_sec)` (in `src/ui/components.py`) draws the header bar from `get_live_recorder_status`: red when the recorder is streaming, teal when a recording file exists but is idle, grey otherwise, with the file size, line count and last update.

### Layer 1c — Free-API session loaders (OpenF1 / Jolpica-F1)
When `load_session` uses the free pipeline it builds a `FreeF1Session` with one of two loaders in `src/data/loader.py`:
- `_load_openf1_session` (2023 onwards): laps, drivers, stints, pit stops, weather and race control from OpenF1, with results from OpenF1 `session_result` / `position`.
- `_load_jolpica_session` (2018–2022): laps, pit stops and results from Jolpica-F1 only; it falls back to the race results when a session has none of its own.
Both take grid positions, status, points and Q1/Q2/Q3 times from `_fetch_jolpica_round_results(year, round, session_type)`, which reads the round's `results`, `sprint` or `qualifying` endpoint and keys each driver by number and code.

#### Monkey-Patch Caching Compatibility (`requests_cache` serialization)
FastF1 uses `requests_cache` to cache raw API calls. Because we monkey-patched `requests.adapters.HTTPAdapter.send` using `curl_cffi` (to rotate proxies and bypass CloudFront blocks), we bypass the standard `requests` response instantiation.
If the mock response object returned by our patch does not have a properly populated `response.raw` attribute, the `requests_cache` SQLite serializer crashes with an `AttributeError: 'NoneType' object has no attribute '_request_url'`.

To prevent this:
1. Define a `MockRaw` helper class inside the patch:
   ```python
   class MockRaw:
       def __init__(self, url, headers=None, reason=None, status=None):
           self._request_url = url
           self.decode_content = True
           self.headers = headers
           self.reason = reason
           self.status = status
           self.version = 11
           self.closed = True
   ```
2. Construct and assign `resp.raw` inside the patch function:
   ```python
   resp.raw = MockRaw(
       url=str(curl_resp.url),
       headers=CaseInsensitiveDict(dict(curl_resp.headers)),
       reason=resp.reason,
       status=curl_resp.status_code
   )
   ```


### Layer 2 — `@st.cache_resource` (Shared Sessions) & `@st.cache_data` (Pure Builders)
```python
@st.cache_resource(show_spinner=False, ttl=3600, max_entries=8)
def load_session(year, gp, session_type, load_telemetry=True): ...
```
`load_session` uses `@st.cache_resource(max_entries=8, ttl=3600)` so parsed `Session` objects are shared across browser sessions without pickling overhead; `app.py` loads laps first (`load_telemetry=False`) and calls thread-safe `ensure_session_telemetry(sess)` only when reaching high-frequency telemetry sections (#203). Season calendars and statistical data-builders use `@st.cache_data(show_spinner=False, ttl=3600)`:

| Function | Cache key inputs |
|---|---|
| `load_schedule(year)` | `year` |
| `load_session(year, gp, session_type, load_telemetry)` | `year, gp, session_type, load_telemetry` (`@st.cache_resource`) |
| `_build_lap_history(driver, sess_k, laps_df)` | `driver, sess_key, laps_df` |
| `_build_fuel_adjusted(driver, sess_k, fuel_effect, laps_df)` | `driver, sess_key, fuel_effect, laps_df` |
| `_build_fuel_sim_leaderboard(sess_k, fuel_effect, laps_df)` | `sess_key, fuel_effect, laps_df` |
| `_build_stints(driver, sess_k, laps_df)` | `driver, sess_key, laps_df` |
| `_build_pit_stops(driver, sess_k, laps_df)` | `driver, sess_key, laps_df` |
| `_build_tyre_deg_data(driver, laps_df)` | `driver, laps_df` |
| `_build_fuel_decoupled_tyre_deg(driver, laps_df, fuel_effect, ...)` | `driver, laps_df, fuel_effect, compare, driver2` |
| `_build_strategy_simulation(sess_k, laps_df, driver1, ...)` | `sess_key, laps_df, driver1, driver2, total_laps, pit_loss_s, fuel_effect, current_lap` |
| `_build_consistency_analysis(sess_k, laps_df, drivers)` | `sess_key, laps_df, drivers` |
| `_build_weather_correlation_data(sess_k, laps_df, sess_obj, drivers)` | `sess_key, laps_df, sess_obj, drivers` |
| `_build_track_evolution_data(sess_k, laps_df, _sess_obj)` | `sess_key, laps_df` |
| `_build_multi_year_comparison(tel1, tel2, label1, label2, ...)` | `tel1, tel2, label1, label2, lap1_time_s, lap2_time_s` |
| `_calculate_braking_metrics(df, apex_dist)` | `df, apex_dist` |
| `_calculate_traction_metrics(df, apex_dist, turn_dir)` | `df, apex_dist, turn_dir` |
| `_calculate_gear_shift_metrics(tel_df)` | `tel_df` |
| `_calculate_driving_style_dna(tel_df, _corners_df)` | `tel_df` |
| `_build_corner_geometry_cached(sess_k, driver, lap_num, ...)` | `sess_key, driver, lap_num` |
| `_build_microsector_delta_cached(sess_k, d1, l1, d2, l2, ...)` | `sess_key, d1, l1, d2, l2` |
| `_build_launch_analysis_data(sess_k, laps_df, _sess_obj, ...)` | `sess_key, laps_df, driver1, driver2, compare` |
| `_calculate_speed_trap_metrics(sess_k, laps_df)` | `sess_key, laps_df` |
| `_build_grid_heatmap_data(sess_k, laps_df, drivers, mode)` | `sess_key, laps_df, drivers, mode` |
| `_build_race_control_messages(sess_k, sess_obj)` | `sess_key, sess_obj` |
| `_build_export_csv(driver, tel_df, lap_obj)` | `driver, tel_df, lap_obj` |
| `_build_export_parquet(driver, tel_df, lap_obj)` | `driver, tel_df, lap_obj` |
| `_build_export_json(driver, tel_df, lap_obj)` | `driver, tel_df, lap_obj` |
| `_build_leaderboard(sess_k, laps_df)` | `sess_key, laps_df` |
| `_build_ideal_lap(sess_k, laps_df)` | `sess_key, laps_df` |
| `_build_teammate_battle_data(sess_k, laps_df, sess_obj)` | `sess_key, laps_df, sess_obj` |
| `_build_pit_transit_data(sess_k, laps_df, sess_obj, driver)` | `sess_key, laps_df, sess_obj, driver` |
| `_build_dirty_air_analysis(sess_k, laps_df, driver)` | `sess_key, laps_df, driver` |
| `_build_gap_data(sess_k, laps_df)` | `sess_key, laps_df` |
| `_build_position_data(sess_k, laps_df)` | `sess_key, laps_df` |
| `_fetch_team_radio(sess_k, _sess_obj)` · `_fetch_overtakes(sess_k, _sess_obj)` · `_fetch_intervals(sess_k, _sess_obj)` | `sess_key` (`ttl=600`; raw OpenF1 feed via `_fetch_openf1_feed`) |
| `_fetch_champ_table(year, round_no, table, settled)` · `_fetch_champ_results(year, round_no, kind, settled)` · `_load_session_swing(sess_k, _sess_obj, year, round_no, session_name)` | Arguments (`ttl=600`); Jolpica replies go to the disk cache once the event is `CHAMP_SETTLED_D` (7) days old. A failed request raises `ChampFetchError`, so it is not cached (#214) |
| `_fetch_season_points(year, settled)` · `_build_points_progression(year, full_round, partial_kinds)` | Arguments (`ttl=3600`); on disk once the season's last event is 7 days old (#214) |
| `_load_sc_impact(sess_k, _sess_obj, laps_df)` | `sess_key, laps_df` (`ttl=3600`; returns no periods on any error, #215) |
| `_load_overtakes(sess_k, _sess_obj, laps_df, ref_tel, corners_df)` | `"{sess_key}\|{reference lap}", laps_df, ref_tel, corners_df` |
| `_load_battles(sess_k, _sess_obj, laps_df)` | `sess_key, laps_df` |
| `_get_telemetry_for_map(lap, driver, sess_k)` | `driver, lap_num, sess_key` |

`sess_key` is a string formatted as `"{year}_{gp}_{session_type}"` (e.g. `"2025_British Grand Prix_R"`).

**Per-session OpenF1 feeds (#211–#214):** `team_radio`, `overtakes`, `intervals` and `championship_*` are fetched by one helper, `_fetch_openf1_feed(endpoint, sess_k, sess_obj)`. It finds the OpenF1 `session_key` (directly on free-API sessions; FastF1 sessions are matched by start time within 3 h) and requests `/{endpoint}?session_key=…`. The response is written to the `./cache` disk cache only when the session started more than `RADIO_SETTLED_H` (6) hours ago, so a feed read during a live session (which may be partial, or HTTP 401) is never frozen on disk; the `@st.cache_data(ttl=600)` wrappers re-fetch it every 10 minutes meanwhile. Any failure returns `[]`, and each section shows its own "no data" message. `_load_team_radio` is not cached itself: building the timeline from the cached feed is cheap.

**`_all_laps` pattern (cache isolation fix):**
`_all_laps` is extracted immediately after session validation and passed to every data-builder as `laps_df: pd.DataFrame`.

**Critical implementation detail — always cast to plain `pd.DataFrame`:**
```python
_all_laps: pd.DataFrame = pd.DataFrame(sess.laps.copy())
```
`sess.laps` is a `fastf1.core.Laps` object (a pandas subclass with custom internal state). Streamlit's `@st.cache_data` hasher cannot serialise it and raises `UnhashableParamError`. Wrapping in `pd.DataFrame()` strips the subclass identity and produces a hashable, standard DataFrame.

**Consequence — no `.pick_drivers()` inside builders:**
Because `laps_df` is now a plain `pd.DataFrame`, the FastF1 `.pick_drivers(driver)` method is unavailable. All 4 per-driver builders filter using standard pandas:
```python
# ✅ correct — plain DataFrame filter
laps = laps_df[laps_df["Driver"] == driver].copy()

# ❌ wrong — pick_drivers() is a fastf1.core.Laps method only
laps = laps_df.pick_drivers(driver)
```
Functions affected: `_build_lap_history`, `_build_fuel_adjusted`, `_build_stints`, `_build_pit_stops`.

### Layer 3 — `st.session_state` for telemetry
```python
def get_telemetry_cached(driver, lap, sess_key):
    key = f"tel_{sess_key}_{driver}_{lap_num}"
    if key not in st.session_state:
        st.session_state[key] = lap.get_car_data().add_distance()
    return st.session_state[key]
```
Telemetry DataFrames are large (~3000 rows) and can't be efficiently cached with `@st.cache_data` (unhashable types). They are stored directly in `session_state` under a compound key. In single-session head-to-head Compare Mode (`sess_key2 is None`), always pass `sess_key2 or sess_key` for Driver 2 so keys never collide under `"tel_None_..."` (#209).



---

## 6. State Management

All persistent state lives in `st.session_state`. Key entries:

| Key | Type | Set by | Purpose |
|---|---|---|---|
| `"dark_mode"` | `bool` | `_toggle_theme()` callback | Current theme state |
| `"session"` | FastF1 Session | Load button handler | The loaded session object |
| `"session_key"` | `str` | Load button handler | `"{year}_{gp}_{type}"` cache key |
| `"d1"`, `"d2"` | `str` | `st.selectbox` | Selected driver numbers |
| `"lap_<drv>_<suffix>"` | `str` | `st.selectbox` | Selected lap for each driver |
| `"tel_{key}_{drv}_{lap}"` | DataFrame or None | `get_telemetry_cached` | Cached telemetry per lap |
| `"fuel_effect_slider"` | `float` | `st.slider` | Fuel effect assumption |

### Theme Toggle Pattern

The theme toggle uses an `on_click` callback to update state *before* the next rerender:

```python
def _toggle_theme():
    st.session_state["dark_mode"] = not st.session_state["dark_mode"]

st.button("Toggle Theme", on_click=_toggle_theme)
```

This ensures the CSS injection block reads the updated value on the same rerun rather than one rerun behind.



---

## 6b. Compound Colour System

`COMPOUND_COLOURS` in `src/ui/styles.py` is the **single source of truth** for all compound colours. Every consumer in the codebase derives from it — no inline dicts anywhere.

```python
COMPOUND_COLOURS = {
    "SOFT":         {"fill": "#FF3333", "text": "#ffffff", "letter": "S"},
    "MEDIUM":       {"fill": "#FFD700", "text": "#111111", "letter": "M"},
    "HARD":         {"fill": "#CCCCCC", "text": "#111111", "letter": "H"},
    "INTERMEDIATE": {"fill": "#39B54A", "text": "#ffffff", "letter": "I"},
    "WET":          {"fill": "#0067FF", "text": "#ffffff", "letter": "W"},
    "UNKNOWN":      {"fill": "#888888", "text": "#ffffff", "letter": "?"},
}
```

| Key | Used by |
|---|---|
| `fill` | Chart markers (lap history, fuel pace), stint timeline bars, leaderboard dot |
| `text` | Stint bar label contrast colour, tyre badge letter |
| `letter` | Tyre badge abbreviation (`S`, `M`, `H`, `I`, `W`) |

**Rule:** Always look up with `.get(cmp.upper(), COMPOUND_COLOURS["UNKNOWN"])`. Never define a new inline compound colour dict — extend `COMPOUND_COLOURS` instead.



---

## 7. Helper Function Reference

### `_session_info_header(session, sess_type_code: str) -> None`
Renders a slim contextual banner immediately before Driver Selection. Reads `session.event` for:
- `Location` → circuit name (falls back to `EventName`)
- `Country` → country name + flag emoji (27 countries mapped; `🏁` fallback)
- `RoundNumber` → round number
- `EventDate` → formatted as `"%-d %B %Y"` (e.g. `"27 April 2025"`)
- `sess_type_code` → human-readable label (`R` → `Race`, `Q` → `Qualifying`, etc.) + icon

Styled with team-colour left border (`var(--primary-color)`) and a subtle gradient tint.
Wrapped in `try/except` — never crashes the page if `sess.event` fields are missing.

### `hex_to_rgb(hex_col: str) -> str`
Converts `"#FF8700"` → `"255,135,0"`. Used for CSS `rgba()` variables.
Falls back to `"255,135,0"` (McLaren orange) on malformed input.

### `_team_logo(team: str) -> str`
Maps a FastF1 team name string to an F1 Media CDN URL for the constructor logo PNG.
Partial-match based — `"Red Bull Racing"` matches `"red bull"`.
Returns `""` if no match (silently hides the logo in the banner).

### `_team_colour(team: str) -> str`
Maps a team name to its hex brand colour via `TEAM_COLOURS` dict.
Returns `"#FF8700"` (orange) as fallback.

### `load_schedule(year: int) -> pd.DataFrame`
Returns the full event schedule for a season via `fastf1.get_event_schedule`.
Cached per year.

### `load_session(year, gp, session_type) -> fastf1.core.Session`
Loads and fully hydrates a FastF1 session (telemetry + laps + weather + messages).
Cached per `(year, gp, session_type)` tuple.

### `format_laptime(td) -> str`
Converts a `pd.Timedelta` to `"M:SS.mmm"` string (e.g. `"1:26.543"`).
Returns `"N/A"` for null/invalid input.

### `driver_colour(sess, driver: str) -> str`
Returns the hex team colour for a driver number in a given session.
Calls `sess.get_driver(driver)` → `TeamName` → `_team_colour()`.

### `_build_driver_labels(session) -> dict`
Builds `{"4": "NOR · Norris", "81": "PIA · Piastri", ...}` from live FastF1 driver info.
Safe — individual driver failures don't break the whole dict.

### `_make_fmt_driver(drv_labels, fallback=None)` → `_fmt_driver1` / `_fmt_driver2`
`app.py` builds one labels dict per session (`_drv_labels1 = _build_driver_labels(sess)`, `_drv_labels2` for the compare session or `None`) and turns each into a formatting closure with `_make_fmt_driver`:
`_fmt_driver1 = _make_fmt_driver(_drv_labels1)` and `_fmt_driver2 = _make_fmt_driver(_drv_labels2 or _drv_labels1, fallback=_drv_labels1)`.
Each closure returns the label for the driver (`"NOR · Norris"`), then the fallback dict's label if one was given, then the raw identifier. The closures hold their own dict, so there is no module-level label state.
Use these everywhere a driver number is displayed to a user. **Never use raw driver numbers directly in the UI.**

### `_build_constructor_standings(year: int, round_no: int = None) -> list`
Fetches season Constructors' Championship standings from Jolpi (Ergast) API. Returns `None` on failure. Not cached: it runs on every full page rerun.

### `_render_constructor_standings(standings_list, highlight_teams: list, highlight_colours: list)`
Renders Constructors' Championship standings as a styled HTML table. Highlighted rows indicate constructor teams associated with the selected driver(s).

### `_build_driver_standings(year: int, round_no: int = None) -> list`
Fetches season Drivers' Championship standings from Jolpi (Ergast) API. Returns `None` on failure. Not cached: it runs on every full page rerun. Used to append total standings points to the classification table.

### `get_telemetry_cached(driver, lap, sess_key) -> pd.DataFrame | None`
Fetches and caches raw telemetry for one lap via `lap.get_car_data().add_distance()`.
Stores result in `st.session_state` under a compound key.
Returns `None` if telemetry is unavailable (shows a warning).

### `style_ax(ax, ylabel, special="")`
Applies consistent Matplotlib axis styling (grey grid, spine opacity, label sizes).
`special="brake"` → binary Y axis (Off/On).
`special="drs"` → DRS states (0/8/12).
`special="gear"` → integer Y ticks.

### `_build_race_control_messages(sess_k: str, _sess_obj) -> pd.DataFrame | None`
Parses `sess.race_control_messages` into a classified DataFrame with a `Category` column (SC, VSC, Red, Yellow, Clear, Investigation). Returns `None` if unavailable. Used to populate the Race Control Feed table and overlay flag zones on Lap History and Gap charts.

### `_build_grid_heatmap_data(sess_k, laps_df, selected_drivers, mode) -> dict | None`
Builds grid-wide analytical data matrices for multi-driver heatmap analysis. Supports three modes: `"Sectors"` (S1/S2/S3/Theoretical delta from P1), `"Laps"` (lap-by-lap pace heatmap), `"Speed"` (ST/I1/I2/FL top speed deficit matrix). Returns `None` if fewer than 3 drivers selected.

### `render_tyre_crossover_matrix(table_rows, fmt_driver1, fmt_driver2, driver1, ...)`
Renders the full-field **Tyre Life & Crossover Prediction Matrix** HTML table after the degradation summary. Reads `cliff_lap`, `remaining_laps`, `pit_window_low/high` from `table_rows` (produced by `build_tyre_deg_fig`). Applies urgency colour-coding per row (🟢/🟡/🔴/✅). Returns early silently if no cliff estimates are available.

### `_build_export_telemetry_df(tel_df, lap_obj, driver_code: str) -> pd.DataFrame`
Prepares high-resolution telemetry data for export by injecting contextual metadata columns (`Driver`, `LapNumber`, `LapTime`, `Compound`, `Sector1Time_s`, `Sector2Time_s`, `Sector3Time_s`) and normalizing column names (`nGear` → `Gear`).

### `_build_export_csv(tel_df, lap_obj, driver_code: str) -> bytes` / `_build_export_parquet(...)` / `_build_export_json(...)`
Serializes normalized telemetry DataFrames into downloadable binary buffers for CSV, Apache Parquet (compressed with snappy/gzip), and formatted JSON (records orientation).

### `render_telemetry_export_panel(tel1, lap1, driver1, tel2=None, lap2=None, driver2=None, compare=False, ...)`
Renders the interactive multi-format export UI beneath the telemetry traces, featuring format toggle buttons (`CSV`, `Parquet`, `JSON`) and dynamic Streamlit download buttons for Driver 1 and Driver 2.

### `_calculate_braking_metrics(corner_df: pd.DataFrame, apex_dist: float) -> dict`
Evaluates longitudinal deceleration and corner entry braking dynamics:
- Calculates deceleration $G$-force ($G = -\frac{\Delta v}{\Delta t \cdot 9.81}$) smoothed with a 3-point rolling average.
- Slices telemetry in an entry window $[d_{\text{apex}} - 350, d_{\text{apex}} + 100]$.
- Extracts `initial_brake_dist` (meters before apex where brake is first applied), `peak_decel` (maximum negative $G$), `trail_brake_release` (distance from apex where brake releases below 5%), `trail_brake_dist` (length of trail-braking phase), and `brake_to_throttle_ms` (time delay between full brake release and initial throttle re-application).

### `_render_braking_analysis_section(sess_k, session_obj, l1, l2, driver1, driver2, ...)`
Renders the Braking Efficiency & Trail-Braking Zone Analysis section with an interactive corner selectbox, 4 high-density metric cards, comparative later-braking advantage callouts, and the 3-subplot Plotly figure (`build_braking_efficiency_fig`).

### `_calculate_gear_shift_metrics(tel_df: pd.DataFrame | None) -> dict`
Calculates powertrain and transmission operating metrics:
- Normalizes `Gear` and `nGear` channels, computing average and peak RPM across the active operating band (`RPM > 2000`).
- Slices distance intervals to compute distance-weighted percentage gear distribution across Gears 1 through 8.
- Extracts individual shift events (`Gear.diff() != 0`), detecting tactical short-shifts (`RPM < 11,000`, `Throttle > 60%`, `from_gear >= 2`) and redline shifts (`RPM >= 11,800`).
- Calculates `upshift_rpm_mean` across all upshifts.

### `_render_gear_analysis_section(sess_k, tel1, tel2, driver1, driver2, colour1, colour2, compare, ...)`
Renders the Gear Shift Strategy & RPM Power Band Optimization section with 4 metric cards (Total Shifts with upshift/downshift breakdown, Average RPM, Tactical Short-Shifts, Mean Upshift RPM), comparative traction/RPM strategy callout banners, and the 2-subplot Plotly figure (`build_gear_shift_fig`).

### `_calculate_speed_trap_metrics(sess_k: str, laps_df: pd.DataFrame) -> dict`
Extracts and calculates timing sensor velocities across the grid:
- Extracts maximum speeds recorded at `SpeedST` (Speed Trap), `SpeedI1` (Sector 1 Intermediate), `SpeedI2` (Sector 2 Intermediate), and `SpeedFL` (Finish Line).
- Separates DRS-assisted vs non-DRS speed trap entries to compute DRS aerodynamic boost delta ($\Delta \text{km/h}$).
- Maps constructors to Power Unit manufacturers (`Ferrari`, `Mercedes`, `Red Bull Powertrains`, `Renault`) via `get_power_unit_supplier`.
- Aggregates mean and peak speeds by Constructor and Power Unit manufacturer.
- Returns driver rankings, constructor summaries, power unit summaries, and sensor leader benchmarks.

### `_render_speed_trap_section(sess_k, laps_df, driver1, driver2, colour1, colour2, compare, ...)`
Renders the Speed Trap & Intermediate Velocity Radar Breakdown section with 5 top metric cards (ST, I1, I2, FL, Top PU/DRS Delta), tabbed 4-axis polar radar comparisons (`build_speed_trap_radar_fig`), grouped constructor/PU bar charts (`build_speed_trap_bar_fig`), and a classified Speed Trap Leaderboard table with driver highlighting.

### `render_summary(lap, driver, colour)`
Renders the full driver banner section:
- Circular headshot (`HeadshotUrl`) with team-coloured ring
- Driver code + lap number
- Team logo + team name badge (top-right)
- 4-column metric cards (Lap Time, S1, S2, S3)
- 4-column speed trap cards (I1, I2, FL, ST)
- Tyre badge (compound, age, fresh flag)
- Weather strip



---

## 8. CSS Architecture

All CSS is injected via `st.markdown(..., unsafe_allow_html=True)` in two blocks:

### Block 1 — Design System (lines 451–1071)
Static, loaded once. Defines:

| Component | CSS class / selector |
|---|---|
| Page & sidebar background | `[data-testid="stAppViewContainer"]`, `[data-testid="stSidebar"]` |
| Entry animations | `@keyframes pageEnter`, `@keyframes slideInLeft` |
| Metric cards | `.metric-card`, `.metric-label`, `.metric-value`, `.metric-sub` |
| Driver banner | `.driver-banner`, `.driver-headshot`, `.team-badge`, `.team-logo` |
| Tyre badge | `.tyre-badge` |
| Weather strip | `.weather-strip`, `.weather-item` |
| Section titles | `.section-title` |
| Buttons | `[data-testid="stSidebar"] .stButton > button` |

### Block 2 — Theme Override (lines 1072–1241)
Dynamic, re-injected on every rerender based on `st.session_state["dark_mode"]`.

**Dark mode** variables:
```css
--background-color: #0d0d0d;
--secondary-background-color: #161616;
--text-color: #f5f5f5;
```

**Light mode** variables:
```css
--background-color: #f5f5f7;
--secondary-background-color: #ffffff;
--text-color: #1a1a1a;
```

The theme CSS also overrides Streamlit's internal BaseWeb selectors for:
- `[data-baseweb="select"]` (dropdowns)
- `[data-testid="stHeader"]` (top toolbar)
- Radio buttons, checkboxes, expanders

### CSS Variables for Team Colour

At session load the primary CSS variable is set dynamically:
```css
:root {
  --primary-color: #FF8700;   /* team hex colour */
  --primary-rgb: 255, 135, 0; /* rgb triplet for rgba() */
}
```
This flows to button glows, card accents, banner borders, and chart highlights automatically.

### Sidebar Collapsed Control Compatibility

When customising sidebar styles or adding transitions (like the slide-in entry animation), do not target the base `[data-testid="stSidebar"]` selector directly with keyframe animations using `forwards` or `infinite` fill-modes. 

Streamlit hides the sidebar natively when collapsed by applying a dynamic `transform` translation (e.g., `translate3d(-336px, 0px, 0px)`). An overriding keyframe animation with `forwards` forces `transform: translateX(0)` (or the final frame state), which overrides Streamlit's collapsed state translation. This leaves the sidebar stuck on the screen or squished in mobile viewports.

To prevent this layout break:
- Target `section[data-testid="stSidebar"][data-collapsed="false"]` for expanded-state animations.
- Let Streamlit's native `transform` handle the collapsed state (`data-collapsed="true"`).

### Page Transition JS

A `MutationObserver` (injected via `components.html`) watches for Streamlit's `data-stale="false"` flip (which signals a rerender completed) and resets the `animation` property on `.block-container` to replay `pageEnter` every time. This makes every button click feel like a smooth page transition.



---

## 9. Rendering Pipeline

After data is loaded, the script renders sections in this fixed order:

```
_session_info_header()           ← Session banner (circuit, country, round, session type, date)
        │
render_summary()                 ← Driver banner, metrics, tyre, weather
        │
render_session_stats()           ← Session Statistics (Grid, Finish, Pace, Speed)
        │
_lap_history_fig()               ← Lap Time History (Plotly) + compound multiselect filter
                                   + optional "Mark battles" shading via add_battle_windows (#213,
                                   single Race / Sprint only)
        │
_fuel_pace_fig()                 ← Fuel-Adjusted Pace (Plotly, dual traces)
        │
_stint_fig()                     ← Tyre Stint Timeline (Plotly Gantt bars)
        │
_render_pit_stops()              ← Pit Stop Summary (HTML table)
        │
build_undercut_chart()           ← Pit Strategy & Undercut Analysis (Plotly gap line chart + metrics)
        │
_render_pit_loss_section()       ← Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown (Stacked bar, sector warm-up, efficiency leaderboard)
        │
build_tyre_deg_fig()             ← Tyre Degradation, Fuel Burn Decoupler & Predictive Thermal Crossover Matrix
        │
_render_strategy_simulator_section() ← Tyre Stint Pace Degradation Matrix & Pit Window Re-optimisation Simulator (Race / Sprint only)
        │
_render_consistency_section()    ← Driver Consistency Index & Stint Pace Distribution
        │
_render_weather_correlation_section() ← Track Temperature & Weather Impact Correlation
        │
_render_track_evolution_section() ← Track Evolution & Grip Improvement Ramp Index (Practice / Qualifying only)
        │
_render_braking_analysis_section() ← Braking Efficiency & Trail-Braking Zone Analysis
        │
_render_traction_exit_section()  ← Corner Exit Traction & Throttle Pick-Up Aggression Analysis
        │
_render_gear_analysis_section()  ← Gear Shift Strategy & RPM Power Band Optimization
        │
_render_driving_style_dna_section() ← Driver Driving Style DNA & Apex Aggression Spider Radar (6-axis polar radar + archetype badges)
        │
_render_corner_geometry_section() ← Corner Geometry & Minimum-Radius Apex Analysis
        │
_render_launch_analysis_section() ← Start Line Reaction Time & Launch Telemetry Acceleration Analyzer (Race / Sprint only)
        │
_render_multi_year_comparison_section() ← Multi-Year Historical Lap Comparison (compare mode only)
        │
build_chart()                    ← Telemetry with Dynamic Channel Filter (Matplotlib)
        │
render_telemetry_export_panel()  ← Multi-Format Export panel — CSV, Apache Parquet (.parquet), JSON (.json)
        │
Speed Delta                      ← Matplotlib fill-between (compare mode only)
Time Delta (Continuous)          ← Matplotlib fill-between (compare mode only)
        │
_render_leaderboard()            ← Fastest Laps Leaderboard (HTML table)
        │
_render_speed_trap_section()     ← Speed Trap & Intermediate Velocity Radar Breakdown (Radar, PU/Constructor Benchmarks, Table)
        │
_render_ideal_lap_section()      ← Ideal Lap vs Actual Lap — best S1+S2+S3 per driver, delta cards + full table
        │
_render_teammate_battle_section() ← Intra-Team Teammate Battle & Qualifying Delta Matrix (KPI cards, diverging bar chart, classified table)
        │
_render_grid_heatmap_section()   ← Multi-Driver Grid Analysis & Heatmaps (Sectors, Laps, Speed)
        │
_render_gap_to_leader_section()  ← Gap to Leader (Plotly line chart)
        │
Race Control Feed                ← Filterable st.dataframe of flag events + flag zones overlaid on charts
        │
_render_sc_impact_section()      ← Safety Car & VSC Impact: period cards, positions slope chart & per-car table (#215, Race/Sprint)
        │
_render_team_radio_section()     ← Team Radio timeline by lap + audio players (#211)
        │
_render_overtakes_section()      ← Official Overtake Map, corner hotspots & per-driver tally (#212, after Clean Air vs Dirty Air)
        │
_render_battles_section()        ← Battle & DRS Train Detector: battle Gantt, DRS trains & time within 1 s (#213, after the Overtake Map)
        │
_render_position_section()       ← Race Position (Plotly line chart)
        │
render_maps_block()              ← Track Map (Speed Map, Inputs Map, Corner Analysis 4-subplot, Race Replay, Traction & Exit 3-subplot)
        │
_render_constructor_standings()  ← Constructors' Championship Standings (HTML table)
        │
_render_final_classification()   ← Official Session Classification (HTML table)
        │
_render_championship_section()   ← Championship Progression & Title Scenarios: contention, clinch scenarios, session swing & points by round (#214)
```

Each chart section follows the same pattern:
1. `@st.cache_data` function builds the data
2. A figure-builder function creates the Plotly/Matplotlib figure
3. `st.plotly_chart(fig, width="stretch")` or `st.pyplot(fig, width="stretch")` renders it



---

## 10. Chart Inventory

| Chart / Table | Library | Builder function | Figure/Render function | Key data source |
|---|---|---|---|---|
| Session Statistics | HTML | — (inline) | `render_session_stats` | `sess.get_driver()`, `laps_df` |
| Lap Time History | Plotly | `_build_lap_history` (+ `_load_battles` when **Mark battles** is ticked) | `_lap_history_fig` + `add_battle_windows` | `laps_df` filtered by driver — compound multiselect filter applied before render; battle windows of the selected driver(s) shaded by outcome (#213) |
| Fuel-Adjusted Pace | Plotly | `_build_fuel_adjusted` | `_fuel_pace_fig` | `laps_df` filtered by driver |
| Fuel-Corrected Qualifying Sim | HTML | `_build_fuel_sim_leaderboard` | `_render_fuel_sim_leaderboard` | `laps_df` |
| Tyre Stint Timeline | Plotly | `_build_stints` | `_stint_fig` | `laps_df` filtered by driver |
| Pit Stop Summary | HTML | `_build_pit_stops` | `_render_pit_table` | `laps_df` filtered by driver (relying on `PitInTime` and `PitOutTime`) |
| Pit Strategy & Undercut | Plotly | — (inline logic) | `build_undercut_chart` | `_all_laps1`, `_all_laps2` |
| Pit Lane Transit Loss Breakdown | Plotly + HTML | `_build_pit_transit_data` | `build_pit_loss_fig` + `_render_pit_loss_section` | `sess.laps` (isolating transit $t_{\text{pit\_lane}}$, in-lap push $\Delta t_{\text{in}}$, out-lap warm-up $\Delta t_{\text{out}}$, and sector deltas $S_1/S_2/S_3$). |
| Tyre Degradation, Fuel Burn Decoupler & Crossover Matrix | Plotly + HTML | `_build_tyre_deg_data`, `_build_fuel_decoupled_tyre_deg` | `build_tyre_deg_fig` + `render_tyre_crossover_matrix` + `render_fuel_decoupled_deg_metrics` | `laps_df` filtered by driver; linear & quadratic OLS + fuel burn decoupling (~0.035 s/lap) + unmasked cliff prediction. |
| Driver Consistency | Plotly | `_build_consistency_analysis` | `build_stint_consistency_fig` | `laps_df` filtered by driver; std dev, clean air vs traffic, violin/boxplot stint distribution. |
| 6-Channel Telemetry | Matplotlib | `get_telemetry_cached` | `build_chart` | `lap.get_car_data()` |
| Export Telemetry (CSV, Parquet, JSON) | CSV/Parquet/JSON | `_build_export_csv`, `_build_export_parquet`, `_build_export_json` | `render_telemetry_export_panel` | `tel_df` + `lap_obj` metadata & sector times |
| Speed Delta | Matplotlib | — (Driver 2 speed interpolated onto Driver 1's distance) | `build_delta_chart` (`src/charts/matplotlib.py`) | `tel1`, `tel2` DataFrames |
| Time Delta | Matplotlib | `build_time_delta_chart` | `src/charts/matplotlib.py` | `lap1`, `lap2` Laps |
| Fastest Laps Leaderboard | HTML | `_build_leaderboard` | `_render_leaderboard` | `laps_df` grouped by driver |
| Ideal Lap vs Actual Lap | HTML | `_build_ideal_lap` | `_render_ideal_lap_section` | `laps_df` sector times per driver |
| Intra-Team Teammate Battle Matrix | Plotly + HTML | `_build_teammate_battle_data` | `build_teammate_matrix_fig` + `_render_teammate_battle_section` | `sess_obj.results` and `laps_df`; teammate pairing, qualifying $\Delta\text{s}$ and $\Delta\%$, S1/S2/S3 splits, clean-air race pace. |
| Gap to Leader | Plotly | `_build_gap_data` | `_render_gap_to_leader_section` | `laps_df` cumulative time |
| Race Control Feed | st.dataframe + vrect | `_build_race_control_messages` | inline | `sess.race_control_messages` |
| Team Radio | Plotly + st.audio | `_load_team_radio` | `build_team_radio_fig` + `_render_team_radio_section` | OpenF1 `team_radio`, lap start times, `sess.race_control_messages` |
| Official Overtake Map | Plotly | `_load_overtakes` | `build_overtake_map_fig` + `build_overtake_hotspots_fig` + `_render_overtakes_section` | OpenF1 `overtakes`, laps (pit times, lap starts), `pos_data` / `car_data` (FastF1), circuit corners, race control |
| Battle & DRS Train Detector | Plotly | `_load_battles` | `build_battle_gantt_fig` + `build_drs_train_fig` + `build_close_time_fig` + `add_battle_windows` + `_render_battles_section` | OpenF1 `intervals` (lap-end `Time` / `Position` as fallback), laps (pit times, lap starts), race control |
| Race Position | Plotly | `_build_position_data` | `_render_position_section` | `laps_df["Position"]` per driver |
| Track Speed Map | Plotly | `_get_telemetry_for_map` | `_speed_map_fig` | `lap.get_car_data()`. In compare mode, colours mini-sectors by dominance. |
| Driver Inputs Map | Plotly | `_get_telemetry_for_map` | `_input_map_fig` | `lap.get_car_data()`. Colours markers by Throttle/Brake state. |
| Corner Analysis (4-subplot) | Plotly subplots | `_get_telemetry_for_map` | `build_corner_fig` (`with map_tab4`) | `lap.get_car_data()`. 4 subplots: Racing Line, Speed Profile, Steering Angle (°), DRS Activation Status. |
| Braking Efficiency & Trail-Braking (3-subplot) | Plotly subplots | `_calculate_braking_metrics` | `build_braking_efficiency_fig` | `_render_braking_analysis_section`. 3 subplots: Speed, Brake Pressure (%), Deceleration (G) vs distance to apex. |
| Corner Exit Traction & Throttle Pick-Up (3-subplot) | Plotly subplots | `_calculate_traction_metrics` | `build_traction_exit_fig` | `_render_traction_exit_section` and `render_maps_block` (`with map_tab5`). 3 subplots: Throttle (%) with pick-up/full/hesitation markers, Speed (km/h), Longitudinal Acceleration ($G$) vs distance relative to apex. |
| Gear Shift Strategy & RPM Power Band (2-subplot) | Plotly subplots | `_calculate_gear_shift_metrics` | `build_gear_shift_fig` | `_render_gear_analysis_section`. 2 subplots: Engine RPM vs Track Distance with shift markers & Horizontal gear distribution (% distance in gears 1-8). |
| Driver Driving Style DNA Spider Radar (6-axis) | Plotly polar radar + HTML | `_calculate_driving_style_dna`, `_classify_driving_style` | `build_driving_style_dna_fig` + `_render_driving_style_dna_section` | `tel1`, `tel2` DataFrames + `sess.get_circuit_info()`. 6 normalised (0–100) axes (Trail-Braking, Throttle Aggression, Steering/Trajectory Smoothness, RPM Exploitation, Apex Commitment, High-Speed Aero Confidence) + archetype badges. |
| Corner Geometry & Minimum-Radius Apex Analysis | Plotly scatter + HTML | `_build_corner_geometry`, `_compare_corner_lines`, `_build_corner_geometry_cached` | `build_corner_geometry_fig` + `_render_corner_geometry_section` | `tel1`, `tel2` X/Y traces + `sess.get_circuit_info()`. 2 m arc-length resampled curvature radius, geometric vs official apex offset, Compare Mode lateral offsets, and > 6.5 g low-confidence flags. |
| Start Line Reaction Time & Launch Telemetry Acceleration Analyzer | Plotly 3-subplot + HTML | `_analyze_driver_launch`, `_build_launch_analysis_data` | `build_launch_analysis_fig` + `_render_launch_analysis_section` | Lap 1 car telemetry + `sess.results` (`GridPosition`) + `sess.laps` (`Position`) (Race / Sprint only). Sub-sample reaction latency, 0–100/200 km/h splits, clutch RPM drop, wheelspin efficiency, Turn 1 braking, and full-grid Opening-Lap Launch Leaderboard. |
| Micro-Sector Speed Delta & Dominance Timeline | Plotly 3-subplot + HTML | `_build_microsector_delta`, `_build_microsector_delta_cached` | `build_microsector_streamgraph_fig` + `_render_microsector_section` | `tel1`, `tel2` DataFrames + official `LapTime` / `Sector*Time` + `corners_df` (Compare Mode, same circuit). Speed-delta ribbon, running gap (ms), and 50 m micro-sector gains with corner/DRS bands. |
| Tyre Stint Strategy & Pit Window Simulator | Plotly subplots + HTML | `_build_strategy_simulation`, `_build_compound_deg_models`, `_optimise_strategies` | `build_strategy_timeline_fig`, `build_deg_matrix_fig` + `_render_strategy_simulator_section` | `sess.laps` (Race / Sprint only). Zero-fuel compound pace curves, exhaustive 1/2-stop solver, re-optimisation from any lap, and ±3-lap undercut risk table. |
| Speed Trap Radar Profile (4-axis) | Plotly polar radar | `_calculate_speed_trap_metrics` | `build_speed_trap_radar_fig` | `_render_speed_trap_section`. 4 polar axes (ST, I1, I2, FL) with driver overlays and grid maximum baseline. |
| Speed Trap / PU Benchmarks (Grouped Bars) | Plotly grouped bar | `_calculate_speed_trap_metrics` | `build_speed_trap_bar_fig` | `_render_speed_trap_section`. Compares timing trap velocities across constructors or power units (Max vs Mean). |
| Race Replay | Canvas player in an iframe (`web/replay.js`, on-board view and car shapes in `web/onboard.js`) | — (0.5 s position grid, whole session) | `_load_replay` → `_replay_html` (`src/ui/components.py`, called from `render_maps_block`) | `sess.pos_data`, laps, race control; for free-API races the file published on GitHub Pages |
| Weather Correlation | Plotly dual-axis | `_build_weather_correlation_data` | `build_weather_correlation_fig` | `sess.weather_data` merged on `Time` via `pd.merge_asof`. Pearson pace-temp correlation, rain crossover detection. |
| Multi-Year Comparison | Plotly dual-subplot | `_build_multi_year_comparison` | `build_multi_year_comparison_fig` | Interpolated telemetry on 500-pt distance grid. Speed overlay + continuous time delta. |
| Constructors' Championship Standings | HTML | `_build_constructor_standings` | `_render_constructor_standings` | Jolpi (Ergast) API constructor standings |
| Official Session Classification | HTML | `_build_final_classification` | `_render_final_classification` | `sess.results` (Q1/Q2/Q3 or Time/Status/Grid/Points), `laps_df` (for pit stop counts), and Jolpi (Ergast) API driver standings (for championship points) |
| Safety Car & VSC Impact | HTML + Plotly slope | `_build_sc_impact` (via `_load_sc_impact`) | `build_sc_slope_fig` + `_render_sc_impact_section` | Race control messages (periods), lap start times, pit in/out times, lap times and `SpeedST` |
| Championship Progression & Title Scenarios | HTML + Plotly | `_load_championship_state` + `_champ_contention` + `_load_session_swing` + `_build_points_progression` | `build_points_progression_fig` + `_render_championship_section` | Jolpica standings, race and sprint results, season schedule; OpenF1 `championship_drivers` / `championship_teams` |



---

## 11. Theme System

### How it works end-to-end

```
User clicks theme toggle
        │
_toggle_theme() callback fires (BEFORE rerun)
        │
st.session_state["dark_mode"] flips
        │
Streamlit reruns app.py
        │
Theme CSS block reads dark_mode → injects correct variable set
        │
CSS transitions (0.35s ease) animate background/colour change
        │
MutationObserver replays pageEnter animation
```

### Adding new components to the theme

When you add a new Streamlit component that doesn't respond to theme changes, add a CSS override to the **Theme CSS block** (lines 1072–1241):

```python
# Inside the dark/light mode conditional CSS string:
f"""
[data-testid="yourNewComponent"] {{
    background: {bg} !important;
    color: {text} !important;
}}
"""
```



---

## 12. Driver Name Mapping

Driver identification flows through three layers:

```
FastF1 raw number ("4")
        │
_drv_labels1 / _drv_labels2 dicts {"4": "NOR · Norris"}   ← _build_driver_labels(sess)
        │
_fmt_driver1("4") → "NOR · Norris"                        ← _make_fmt_driver(labels, fallback)
        │
st.selectbox(..., format_func=_fmt_driver1)
```

`_drv_labels1` / `_drv_labels2` are rebuilt by `_build_driver_labels(sess)` on every script run (it only reads the loaded session's driver info, so it is cheap and not cached). In this section `_fmt_driver` stands for whichever of `_fmt_driver1` / `_fmt_driver2` matches the session being displayed.
**All internal logic uses raw numbers.** Only the final display layer uses names.

### Coverage — every location `_fmt_driver` is applied

| UI Location | How it's applied |
|---|---|
| Driver 1 / Driver 2 selectboxes | `format_func=_fmt_driver` on `st.selectbox` |
| Lap selector label | `f"Lap — {_fmt_driver(driver)}"` passed as `st.selectbox` label |
| Lap selector warning | `f"No valid laps for {_fmt_driver(driver)}."` in `st.warning` |
| Fastest Laps Leaderboard Driver column | `_fmt_driver(drv)` in `_render_leaderboard` HTML table cell |
| Fuel-Adjusted Pace stat card label | `_fmt_driver(drv)` in metric card `metric-label` div |

To extend this to any new component, call `_fmt_driver(driver_num)` on the display value:

```python
# Example: rendering a driver label in any HTML context
f"<td>{_fmt_driver(drv)}</td>"
```



---

## 13. Extending the Dashboard — How to Add a New Feature

### Step 1 — Identify the insertion point

Add your data loading / data processing function to `src/data/loader.py`, chart builders to `src/charts/` (either `plotly.py` or `matplotlib.py`), and the UI rendering widgets to `src/ui/components.py`. Import and coordinate them in the main entry point `app.py`.

### Step 2 — Add a section header

In the UI components module, use the standard section title format:

```python
st.markdown("<div class='section-title'>My New Section</div>", unsafe_allow_html=True)
```

### Step 3 — Write a cached data builder

```python
@st.cache_data(show_spinner=False, ttl=3600)
def _build_my_data(driver: str, sess_k: str, laps_df: pd.DataFrame) -> pd.DataFrame | None:
    """One-line docstring describing what this returns."""
    try:
        drv_laps = laps_df[laps_df["Driver"] == driver].copy()
        # ... transform data ...
        return drv_laps
    except Exception:
        return None
```

> Note: pass `sess_k` as a string parameter (not the session object) and `laps_df` as a casted plain `pd.DataFrame` (never raw `fastf1.core.Laps`) to prevent Streamlit from throwing `UnhashableParamError`. Inside the builder, use boolean filtering (never `.pick_drivers()`).

### Step 4 — Write a figure builder

**For Plotly:**
```python
def _my_fig(data: pd.DataFrame, colour: str) -> go.Figure:
    fig = go.Figure()
    # ... add traces ...
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=0, r=0, t=16, b=0),
        height=300,
    )
    return fig
```

Always set `paper_bgcolor` and `plot_bgcolor` to transparent so charts adapt to dark/light theme.

**For Matplotlib:**
```python
def _my_matplotlib_fig(tel_df, colour):
    fig, ax = plt.subplots(figsize=(14, 3), facecolor="none")
    ax.set_facecolor("none")
    # ... plot ...
    style_ax(ax, "Y Label")
    fig.tight_layout()
    return fig
```

Always call `plt.close(fig)` immediately after `st.pyplot(fig)`.

### Step 5 — Render it

```python
_my_data = _build_my_data(driver1, sess_key, _all_laps1)
if _my_data is None or _my_data.empty:
    st.info("Data not available for this session.")
else:
    st.plotly_chart(_my_fig(_my_data, colour1), width="stretch")
```

### Step 6 — Handle comparison mode

```python
_my_data_pairs = [(driver1, colour1, _build_my_data(driver1, sess_key))]
if compare and driver2:
    _my_data_pairs.append((driver2, colour2, _build_my_data(driver2, sess_key)))
```

### Step 7 — Update `README.md`

Add a bullet to **Key Features** and a numbered step to **How to Use**.



---

## 14. Common Pitfalls & Gotchas

### ① `pick_drivers()` expects a string
```python
# Wrong — FastF1 may not match integer
sess.laps.pick_drivers(4)

# Correct
sess.laps.pick_drivers("4")
```

### ② `pd.isna()` on Timedelta
```python
# Wrong — raises TypeError for Timedelta
if lap["LapTime"] is None: ...

# Correct
if pd.isna(lap["LapTime"]): ...
```

### ③ Matplotlib + Streamlit memory leak
Always close figures after rendering:
```python
st.pyplot(fig, width="stretch")
plt.close(fig)   # ← essential
```

### ④ `st.cache_data` cannot hash complex objects
Pass a string `sess_key` (not the session object) to cached functions.

### ⑤ `on_click` vs inline state mutation
For toggles and buttons that affect CSS injection, always use `on_click=callback` — not inline `if st.button(...)` — to ensure state updates before CSS is re-evaluated on the same rerender.

### ⑥ Streamlit re-runs on every widget interaction
Do not put expensive operations (FastF1 API calls, large DataFrame operations) outside of `@st.cache_data` functions or `st.session_state` checks.

### ⑦ `width='stretch'` not `use_container_width`
Since Streamlit 1.44, `use_container_width=True` is deprecated. Always use:
```python
st.plotly_chart(fig, width="stretch")
st.pyplot(fig, width="stretch")
st.button("Label", width="stretch")
```

### ⑧ Monkey-Patched requests Compatibility with `requests_cache`
When wrapping requests or custom adapters in FastF1, never return a `requests.Response()` object with `response.raw` left as `None`. Doing so causes `requests_cache`'s serializer to throw an `AttributeError` when trying to save timing data. Always mock the `raw` attribute using a helper class (e.g. `MockRaw`) providing `_request_url`, `decode_content`, `headers`, `status`, `reason`, `version`, and `closed`.

### ⑨ Custom Sidebar Animations and Collapsed State Overrides
If you apply a custom CSS keyframe animation to `[data-testid="stSidebar"]` directly with `forwards` or `infinite` fill-mode, it will block Streamlit's native sidebar hiding translation on mobile. You must scope the animation to the open sidebar selector (`section[data-testid="stSidebar"][data-collapsed="false"]`) so that the collapsed sidebar can transition and translate off-screen cleanly.

### ⑩ Empty Official Standings in Practice Sessions
Do not assume `sess.results` contains official standings or non-NaN `Position` column entries for practice sessions (`FP1`, `FP2`, `FP3`). They are unordered and `results.Position` is fully null/NaN. For practice sessions, intercept the results check and display an informational note pointing users to the `Fastest Laps Leaderboard` instead of rendering a table of NaNs.

### ⑪ Unhashable Session Results Object in st.cache_data
FastF1's results DataFrame (`SessionResults`) is a custom pandas DataFrame subclass with extra attributes. Passing it to an `@st.cache_data` cached function throws an `UnhashableParamError` because Streamlit's hash engine doesn't support custom subclassed DataFrames. To fix this, prefix the parameter name in the cached function signature with a leading underscore (e.g., `_results_df`) to exclude it from the hash key calculation.

### ⑫ GPS Coordinates vs Telemetry Channels in Track Maps
Do not assume all telemetry channels (like `Speed`, `Throttle`, `Brake`, or Sector timing session data) are present just because a lap's telemetry is successfully retrieved. Always check for the presence of the required coordinate columns `X` and `Y` to render the basic track outline first. If speed or input data is missing, draw a gray track outline (or sector-dominance fallback) and display an informational warning banner instead of failing/crashing the entire map component.

### ⑬ External Championship Standings API Caching and Matching
Championship standings data is loaded from the external Jolpi (Ergast) API. Because network requests can introduce latency or potentially fail, always wrap standings fetching inside `@st.cache_data` with a reasonable TTL (e.g., 3600 seconds) and handle exceptions gracefully. When matching constructors from the standings list to the local `TEAM_COLOURS` dictionary, apply name normalization (stripping suffixes like 'F1 Team' and 'Racing') to avoid mismatching due to minor variations between FastF1 naming and the Ergast database.

### ⑭ Multi-Key Matching for Standings Drivers
Drivers in the standings database (Ergast) may have minor record variations compared to FastF1 results (such as Verstappen's number mapping, name spelling, or temporary replacement drivers). To ensure robust mapping between the session classification results DataFrame and the standings API, resolve drivers using a fallback multi-key matching function check checking driver three-letter abbreviation codes, car number strings, and last/family name substrings before defaulting to a missing value indicator (`—`).

### ⑮ Normalising Winner Lookup Identifiers
FastF1 session results and lap telemetry might store driver identifiers as driver numbers (e.g., '4', '1') or abbreviation strings (e.g., 'NOR', 'VER') depending on the session data and year. When resolving the winner to set selectbox default selection indices, always run resolved winners through a mapping resolver checking abbreviation codes and driver numbers against the session's driver labels to translate them safely to the exact key format present in the list of selectbox options.

### ⑯ Safely Comparing Dates and Timezones for Default Event Selection
When resolving the default Grand Prix index dynamically by comparing event dates with the current time `pd.Timestamp.now()`, mismatching timezone properties (offset-aware vs. offset-naive timestamps) can trigger a `TypeError`. To ensure safe comparisons, normalize both datetimes to timezone-naive by stripping timezone info (e.g. via `dt.tz_localize(None)`) before filtering events in the schedule.

### ⑰ Accurately Counting Pit Stops from Laps Data
When counting a driver's pit stops in F1 sessions, rely on identifying laps containing both non-null `PitInTime` and `PitOutTime` columns. Do not count `PitInTime` alone, as this will also count retirements that occurred in the pit lane (which are not completed pit stops).

### ⑱ Unique `key=` on `st.plotly_chart` in Tabs and Reusable Sections (#208)
Streamlit ≥ 1.44 derives automatic element IDs for `st.plotly_chart` from figure contents and arguments when `key=` is omitted. Rendering the same component twice on one page (e.g. `_render_traction_exit_section` standalone and inside `render_maps_block` Tab 5, or per-session tabs in Multi-Session Compare Mode) raises `StreamlitDuplicateElementId`. Always pass a deterministic `key=f"..._{sess_k}_{key_suffix}"`.

### ⑲ Unindented Multi-Line HTML in `st.markdown` & `COMPOUND_COLOURS["fill"]` (`0fe0e6a`)
CommonMark treats any line indented by ≥ 4 spaces following a blank line inside an HTML block as a `<pre><code>` fenced code block. Concatenate multi-line HTML strings without leading 4-space indentation, and always index `COMPOUND_COLOURS.get(cmp.upper(), COMPOUND_COLOURS["UNKNOWN"])["fill"]` rather than interpolating the palette dict into CSS styles.




---

## 15. Performance Notes

| Bottleneck | Mitigation |
|---|---|
| Cold startup import latency | Lazy-import `matplotlib` / `src.charts.matplotlib` and `src.charts.video` only inside rendering functions (#203) |
| Session first load (10–60s) | `@st.cache_resource(max_entries=8)` shares parsed `Session` across users + `./cache` disk persistence — subsequent loads in <1s (#203) |
| Initial lap-section render | Laps-first `load_session(..., load_telemetry=False)` + lazy thread-safe `ensure_session_telemetry(sess)` before telemetry charts (#203) |
| Interactive widget reruns | 12 heavy interactive sections (`Teammate Battle`, `Grid Heatmap`, `Race Control Feed`, `SC Impact`, `Team Radio`, `Overtake Map`, `Battles & DRS Trains`, `Championship`, `Track Map`, `Ghost Lap Animation`, `Brag Video`, `Weekend Progression`) isolated via `@st.fragment` (#203, #216) |
| Race replay | `_load_replay` is `@st.cache_data` (4 sessions, about 0.6 MB each) and takes about 0.1 s |
| Ghost Lap build | Cached in `st.session_state`; Ghost Lap (`#216`) builds merged telemetry & frames only on button click |
| Telemetry per lap | Cached in `st.session_state` under compound key (`sess_key2 or sess_key` for Driver 2, #209) |
| Leaderboard (all drivers) | `@st.cache_data` per session key |
| Gap to Leader (all drivers) | `@st.cache_data` per session key |
| Driver name labels | `_build_driver_labels(sess)` on each run (cheap, reads loaded driver info), wrapped per session by `_make_fmt_driver` into `_fmt_driver1` / `_fmt_driver2` closures |
| Standings & schedule fetches | `@st.cache_data(show_spinner=False, ttl=3600)` on `load_schedule`; the championship section caches its own standings (#214). The two standings tables above it are fetched on each full rerun |

The heaviest single operation is `sess.load()` on first call. Everything else is sub-second once the session is cached.



---

## 16. Testing

The dashboard contains an automated unit testing suite targeting data-wrangling functions to prevent regressions when dependencies or the upstream FastF1 library update.

### Unit Tests (`pytest`)

The tests reside in the `tests/` directory (407 tests across 44 modules):
- `tests/__init__.py`: Package initialisation.
- `tests/conftest.py`: Reusable `pytest` fixtures providing static mock `results` and `laps` DataFrames.
- `tests/test_team_logo.py`: Every 2026 team has a white and a black logo address, 2024 and 2019–2023 use their own paths and names, and a team without a logo returns an empty string.
- `tests/test_replay.py`: The replay file format, resampling, retirements, flag periods, race order and gaps, and replays built from a loaded session (real grid order, best-lap order outside races, no positions) (#224).
- `tests/test_replay_cameras.py`: Runs `web/onboard.js` in Node: the battle camera keeps both cars in the picture at any gap up to 300 m, the corner camera stands outside the bend and sees it, and cars without a position are not drawn (#221). Skipped without Node.
- `tests/test_pages_app.py`: The GitHub Pages app's files, manifest, offline file list and publishing workflow (#224).
- `tests/test_web_app.py`: The manifest can be installed and its icons exist at their declared sizes, the maskable icon has no white corners, the Streamlit hosting settings, the page links to files instead of embedding them, and the Docker image uses `$PORT` and has a health check.
- `tests/test_track_map_layout_217.py`: Verifies `_frag_track_map()` and `_frag_ghost_lap()` render in Stage 8 directly after `ensure_session_telemetry()`, Lap Time History, and Fuel-Adjusted Pace, preserve `@st.fragment` + distinct `key_suffix` values (`"sess1"`, `"sess2"`, `"single"`), and degrade gracefully when session/lap data is absent (#217).
- `tests/test_ghost_lap.py`: Ghost Lap Head-to-Head time alignment, official lap-gap equality, sign convention, sector-knot delta preservation, frame cap & track thinning, missing/short-lap fallbacks, synthetic detection, and Plotly frame/speed-scaling structure (#216).
- `tests/test_chart_fixes_204.py`: Regression tests for `#204` / `#205`–`#210` (`_fmt_sec`, `_build_gap_data`, and `_build_position_data` imports in `components.py`, unique `st.plotly_chart` keys across Track Map / Traction / Session-Compare tabs, `get_telemetry_cached` lap & session isolation, and `build_weather_correlation_fig` pace-only fallback when `TrackTemp` is absent).
- `tests/test_cache_and_perf.py`: Unified `./cache` directory (`FASTF1_CACHE_DIR` override and `src/data/cache` fallback), `@st.cache_resource` session sharing (`load_session`) and `.clear()`, lazy `ensure_session_telemetry()`, and `@st.cache_data` on `load_schedule`.
- `tests/test_launch_analysis.py`: Standing-start reaction time latency, first-crossing 0–100 km/h and 0–200 km/h interpolation (ignoring later-lap deceleration), clutch bite-point throttle hold and RPM drop, wheelspin and throttle-feather slip detection, Turn 1 braking point fallback, synthetic and rolling-start rejection, Lap 1 leaderboard construction, and the 3-panel Plotly launch figure.
- `tests/test_corner_geometry.py`: Curvature of a known circle/ellipse, hairpin minimum radius and apex-on-marker, late-apex sign, X/Y unit calibration from `Distance`, auto-detected corners, Compare Mode lateral offsets, low-confidence (> 6.5 g) flagging, and the radius map figure.
- `tests/test_championship.py`: Race, sprint (2021 and 2022+) and fastest-lap points, contention with sprint points and ties on wins, the leader's requirement, next-event scenarios checked against every pair of results, earliest clinch, baseline by session type, unpublished results, the Jolpica swing fallback, cumulative points and pinning a deduction to its round (#214).
- `tests/test_openf1_session_match.py`: Race, Sprint, Qualifying and Sprint Qualifying of one weekend resolve to the right OpenF1 session.
- `tests/test_session_compare_keys.py`: No widget key in `app.py` is also written to session state.
- `tests/test_sc_impact.py`: Safety Car window and lap numbers on a synthetic four-car race, a stop under the Safety Car against a green-flag stop, a stop just before the call, places gained through the pits vs on track, restart gaps, a race finishing behind the Safety Car, the VSC end margin, a VSC upgraded to a Safety Car, red flag stops, empty inputs, the slope chart, and a cancelled restart call.
- `tests/test_race_control_classify.py`: Race control's `Lap` column becomes `LapNumber`; VSC messages are not counted as Safety Cars; stewards' "INVESTIGATED" messages are found.
- `tests/test_battles.py`: Close-lap share, lap 1 / text intervals / pit samples ignored, SC, VSC and red flag windows, the lap-end fallback, battle start/end and splitting, Pass / Pit stop / Finish / Safety Car / Gap opened outcomes, DRS train chaining, leaderboard counts, the `_load_battles` fallback and the figures (#213).
- `tests/test_overtakes.py`: Pit-stop and retirement classification, lapped finishers, SC restart tagging, GPS timestamp matching, trace projection, corner clustering across the start/finish line, lap-share location estimate, DRS flag, tallies, figures, empty feeds and the disk-cache rule (#212).
- `tests/test_team_radio.py`: Date-to-lap mapping, recording-time correction, per-driver laps, rejected clips, empty responses, SC/VSC/red flag wording, session matching, disk-cache rule and the timeline figure (#211).
- `tests/test_microsector_delta.py`: Identical laps read even, uniform and local speed differences show only where they happen, lap-gap anchoring when car data starts after the timing line, sector gains matching official sector deltas, 50 m bins that never straddle a sector line, corner/DRS zone detection, missing-data handling, and the streamgraph figure (incl. same-team colours).
- `tests/test_driving_style_dna.py`: 6-axis Driving Style DNA extraction (`_calculate_driving_style_dna`), direct `Steering` vs `X/Y` trajectory yaw-rate smoothness fallback, corner apex detection (`_detect_corner_apexes`), driving style archetype classification (`_classify_driving_style`), and 6-axis polar spider radar figures (`build_driving_style_dna_fig`).
- `tests/test_strategy_simulator.py`: Field-pooled zero-fuel compound degradation models (`_build_compound_deg_models`), exhaustive prefix-sum 0/1/2-stop strategy solver (`_optimise_strategies`), mid-race re-optimisation splicing, ±3-lap undercut vulnerability & rejoin traffic (`_analyse_undercut_risk`), and strategy timeline / compound deg figures.
- `tests/test_brag_video_latent.py`: 3D PCA telemetry latent manifold (`_build_telemetry_latent_manifold`), highlight moment extraction, spline frame timing, and Pillow HUD frame / MP4 / GIF encoding.
- `tests/test_dirty_air.py`: Traffic zone classification (Clean Air, Dirty Air, DRS / Battle), clean-air detrending, dirty-air deficit, time lost in traffic, and overtaking success rate.
- `tests/test_weekend_progression.py`: Multi-session weekend summaries, session-to-session deltas, total mileage, practice-to-qualifying improvement, and compound allocation matrix.
- `tests/test_traction_exit.py`: Corner exit traction dynamics, distance to initial and 100% full throttle, throttle ramp rate (%/m), throttle gradient (%/s), hesitation/modulation detection, oversteer corrections, peak exit acceleration ($G$), exit speed at 100m, composite Traction Aggression Score, flat-out corner detection (including the 85% threshold boundary), snap closed-to-full pick-ups, and 3-row stacked Plotly traction exit profile.
- `tests/test_track_evolution.py`: Theil-Sen seeded robust regression with MAD trimming, flyer lap filtering (107%, pit in/out, track status), ramp rate and grip gain recovery on synthetic sessions with known ramps, Qualifying knockout bias removal via driver fixed effects, condition classification, track temperature merging, and dual-axis figure rendering.
- `tests/test_pit_transit_loss.py`: Pit lane speed-limiter transit duration ($t_{\text{pit\_lane}}$), in-lap push delta vs clean-air baseline ($\Delta t_{\text{in}}$), out-lap cold tyre warm-up performance ($\Delta t_{\text{out}}$), net total pit loss, sector-by-sector ($S_1, S_2, S_3$) warm-up deltas, multi-stop sequencing, edge cases, and stacked horizontal bar figures.
- `tests/test_teammate_battle.py`: Automated intra-team teammate comparison engine, qualifying deltas ($\Delta\text{s}$ and $\Delta\%$), sector dominance resolution, clean-air race pace filtering, summary KPIs, single-driver edge cases, and diverging matrix figures.
- `tests/test_fuel_decoupled_tyre_deg.py`: Pure mechanical tyre wear modeling, race fuel burn decoupling ($t_{\text{corrected}} = t_{\text{lap}} - \alpha \cdot (\text{TotalLaps} - \text{LapNumber})$), True Degradation Rate ($\Delta\text{s/lap}$), fuel masking offsets, unmasked thermal cliff lap prediction, and compare mode overlays.
- `tests/test_speed_trap.py`: Speed trap extraction (`SpeedST`, `SpeedI1`, `SpeedI2`, `SpeedFL`), DRS delta calculation, constructor and power unit velocity benchmarks, polar radar profile, and classified leaderboard generation.
- `tests/test_gear_shifts.py`: Powertrain dynamics, shift detection (upshifts/downshifts), tactical short-shift and redline identification, distance-weighted gear distributions, and 2-subplot figure generation.
- `tests/test_braking_analysis.py`: Braking dynamics, longitudinal deceleration $G$-force, initial braking point, peak decel, trail-braking release, and 3-subplot figure generation.
- `tests/test_telemetry_export.py`: Telemetry serialization across CSV, Apache Parquet (`.parquet`), and structured JSON (`.json`) with metadata injection.
- `tests/test_telemetry_channels.py`: Dynamic channel multiselect toggles, channel configuration maps, and proportional layout height scaling.
- `tests/test_tyre_crossover.py`: Quadratic polynomial regression, cliff lap estimation (+1.5 s pace threshold), pit window prediction, and urgency matrices.
- `tests/test_consistency.py`: Lap time standard deviation per stint, Consistency Score (0–100%), Clean Air Pace vs Traffic Deficit, and violin/boxplot distributions.
- `tests/test_weather_correlation.py`: Timeseries weather data merging (`pd.merge_asof`), Pearson pace-heat correlation, and rain crossover window detection.
- `tests/test_multi_year_comparison.py`: Cross-era telemetry interpolation on 500-pt distance grids and continuous time delta profiles.
- `tests/test_corner_analysis.py`: Corner telemetry slicing, apex speed, braking points, steering angle (°), and DRS activation profiles.
- `tests/test_grid_heatmap.py`: Grid-wide analytical matrices for Sector Deltas, Lap-by-Lap Pace, and Top Speed.
- `tests/test_live_timing.py`: SignalR live timing stream recorder status, process management, and live session hydration.
- `tests/test_data_wrangling.py`: Core data wrangling, official session classifications, and fuel-load pace corrections.

To run the automated tests locally:
```bash
python3.11 -m pytest tests/
```

### CI/CD Integration

Automated tests are integrated via GitHub Actions in `.github/workflows/test.yml`. The test suite runs automatically on Python 3.11 for every push or pull request targeting the `main` branch.

`pages.yml` (#224) builds missing replays every Monday and publishes `web/` to GitHub Pages. Two more workflows cover the web and Android builds (#223): `docker.yml` builds the image and waits until it is healthy on a host-supplied port, and `android.yml` runs the Android unit tests and lint and builds the APK. Run the Android checks locally with `cd android && ./gradlew testDebugUnitTest lintDebug`.

### Manual smoke test checklist

Run this after any significant change:

- [ ] App loads at `http://localhost:8501` without error
- [ ] Load Session button downloads and displays data
- [ ] Driver 1 selectbox shows formatted names (`NOR · Norris`)
- [ ] Driver banner shows headshot, team logo, and metrics
- [ ] Lap Time History chart renders with compound markers
- [ ] Compound multiselect filter shows/hides laps correctly
- [ ] Fuel-Adjusted Pace slider updates the chart
- [ ] Tyre Stint Timeline shows coloured bars
- [ ] Tyre Degradation chart renders with regression trendlines and cliff vlines
- [ ] Tyre Life & Crossover Prediction Matrix renders with urgency badges
- [ ] Driver Consistency section renders violin/boxplot with stat cards
- [ ] Weather Impact Correlation chart renders with dual axis
- [ ] Track Evolution section renders ramp rate, grip gain and temperature cards, condition banner, and dual-axis flyer scatter with trend curve (Practice / Qualifying sessions only; hidden on Race and Sprint)
- [ ] Braking Efficiency section renders 3-subplot Plotly figure, corner selector, and 4 metric cards with advantage callouts
- [ ] Corner Exit Traction section renders 3-subplot Plotly figure, corner selector, 4 metric cards, and comparative advantage callouts
- [ ] Gear Shift Strategy section renders 2-subplot Plotly figure (RPM curve + shift markers, gear distribution) and 4 metric cards
- [ ] Speed Trap & Intermediate Velocity section renders 4-axis polar radar, constructor benchmarks, and classified leaderboard
- [ ] Fuel-Decoupled Tyre Wear toggle unmasks pure degradation rate and thermal cliff laps
- [ ] Intra-Team Teammate Battle section renders diverging delta bar chart, sector splits, and classified matrix
- [ ] Pit Lane Transit Loss section renders stacked horizontal bar chart, 4 KPI cards, and pit loss efficiency leaderboard
- [ ] Multi-Year Comparison section renders dual-subplot figure and era metrics in compare mode
- [ ] Telemetry chart renders selected channels with dynamic toggle and proportional height scaling
- [ ] Export Telemetry panel switches between CSV, Apache Parquet, and JSON formats with working downloads
- [ ] Fastest Laps Leaderboard shows all drivers
- [ ] Ideal Lap table renders with correct S1/S2/S3 and theoretical times
- [ ] Delta card shows green (≤0.05s) or red (>0.05s) colour correctly
- [ ] Gap to Leader chart renders
- [ ] Race Position chart renders (Race/Sprint sessions only)
- [ ] Lap Time History **Mark battles** checkbox (single Race/Sprint) shades the selected drivers' battles with staggered labels
- [ ] Official Overtake Map shows passes on the circuit, the corner ranking and the per-driver table (Race/Sprint, 2023+)
- [ ] Battle & DRS Train Detector shows 4 cards, the chasing/defending Gantt, DRS trains per lap, minutes within 1 s and the leaderboard; its caption names the source (intervals or lap ends)
- [ ] Championship Progression & Title Scenarios shows 4 cards, the contention table and the session swing for both Drivers and Constructors; **Load points by round** draws the chart
- [ ] Safety Car & VSC Impact shows a period picker, 4 cards, the positions slope chart and the per-car table on a race with a Safety Car (e.g. 2025 Qatar); a race without one shows a short message
- [ ] Team Radio timeline and audio players render for a 2023+ session with radio
- [ ] Track Map renders with speed colours, inputs map, corner analysis (4 subplots), race replay, and traction & exit profiles
- [ ] Race Replay plays smoothly, follows a tapped car, and on a phone-width window shows the race order under the map without its own scroll bar
- [ ] GitHub Pages app: opens a race, plays, and reopens it offline
- [ ] Replay cameras: Map, On board, Battle and Corner open from the switch and with M, O, B and C; dragging looks around; Escape returns to the map at the earlier speed
- [ ] Battle camera: tapping a driver changes the rival, **Closest** finds the tightest pair, and two cars far apart are shown on the map; Corner camera: the list and arrows change the corner
- [ ] Ghost Lap Head-to-Head Animation builds on button press in Compare Mode (Driver Compare and same-circuit Session Compare), plays at 1×–8× with live gap/speed/gear HUD, and refuses cross-circuit comparisons
- [ ] On a phone-width window (412 px), the sidebar closes after **Load Session(s)** and nothing scrolls sideways
- [ ] Android app: connects to a server address, loads a race, downloads a CSV, keeps the page on rotation, opens other sites in the browser, and shows **Try again** when the server is stopped
- [ ] Dark mode toggle switches all backgrounds including top bar
- [ ] Light mode toggle reverses all backgrounds
- [ ] Landing page (nothing loaded) shows six feature tiles in a 2×3 grid, including overtakes, battles & title scenarios and team radio
- [ ] Safety Car & VSC Impact, Team Radio, Overtake Map, Battle & DRS Train, Championship and Ghost Lap sections each have a collapsed **ℹ️ How to read this** guide, and their filters show tooltips



---

## 17. Future Roadmap

Items agreed by the project owner as desirable but not yet implemented:

| Priority | Feature | Technical notes |
|---|---|---|
| High | **Ultra-Light On-Demand Data & Cache Loader for 2D/3D Race Replays** ([#222](https://github.com/parekhrohan21/fastf1_pitwall/issues/222)) | Fetch only `SessionTime`, `X`, `Y`, `Z` and selected drivers/windows for replay, store pre-resampled `float32` grids under `./cache/replay_cache/`, avoid duplicating static track geometry per frame, and bound `st.session_state` memory. |
| Medium | **Slick Modern Broadcast-Grade UI Polish** ([#220](https://github.com/parekhrohan21/fastf1_pitwall/issues/220)) | Broadcast-style dark/light visual refresh, tabular-nums alignment, sleek HUD cards, compact above-the-fold replay controls, and mobile polish in `src/ui/styles.py` / `components.py`. |
| High | **Interactive 3D Race Replay with Elevation (`X/Y/Z`)** ([#219](https://github.com/parekhrohan21/fastf1_pitwall/issues/219)) | 3D circuit ribbon using OpenF1/FastF1 `X/Y/Z` coordinates (flat `Z=0` fallback), 2D/3D toggle, and switchable 3D camera presets (*Isometric*, *Helicopter*, *Driver Follow 3D*, *Free Orbit*). |
| High | **Minimal Interactive Race Replay-First Layout with Menu-Driven Niche Datasets** ([#218](https://github.com/parekhrohan21/fastf1_pitwall/issues/218)) | Promote the Animated Race Replay & Circuit Map to the default hero stage and group specialist telemetry, strategy, corner-dynamics, and grid-matrix sections behind a categorised navigation menu rendered lazily on demand. |
| ~~Medium~~ | ~~**Move Track Map Section Near Top of Page**~~ ([#217](https://github.com/parekhrohan21/fastf1_pitwall/issues/217)) | ✅ **Done** — Relocated `_frag_track_map()` (`render_maps_block`) and `_frag_ghost_lap()` from Stage 10 up to Stage 8 right after Lap Time History and Fuel-Adjusted Pace while preserving `key_suffix` separation (`#208`) and partial-telemetry fallbacks (`tests/test_track_map_layout_217.py`). |
| ~~Medium~~ | ~~**Ghost Lap Head-to-Head Animation on Circuit Map**~~ ([#216](https://github.com/parekhrohan21/fastf1_pitwall/issues/216)) | ✅ **Done** — `_build_ghost_lap_data` / `_build_ghost_lap_cached` align both laps via `#199` distance/sector anchoring (`gap_s[-1] == dur2 - dur1`), `build_ghost_lap_fig` draws car-only frames with live gap/speed/gear HUD and `1×`–`8×` Play/Pause + scrubber, and `_render_ghost_lap_section` / `_frag_ghost_lap` build on button press for Driver Compare and same-circuit Session Compare (ADR-042). |
| ~~High~~ | ~~**Session info header**~~ | ✅ **Done** — `_session_info_header()` renders circuit, flag, round, session type + icon, and date in a team-colour-accented banner above Driver Selection. |
| ~~High~~ | ~~**Race position chart**~~ | ✅ **Done** — `_build_position_data()` reads `sess.laps["Position"]`; all drivers shown as faint grey lines, selected driver(s) overlaid in team colour. Y-axis inverted (P1 at top). Gracefully hidden on non-race sessions. |
| ~~Medium~~ | ~~**Pit stop summary table**~~ | ✅ **Done** — `_build_pit_stops()` reads `PitInTime`/`PitOutTime`; renders stop #, lap, duration, From/To compound per driver. |
| ~~Low~~ | ~~**Ideal Lap vs Actual Lap**~~ | ✅ **Done** — `_build_ideal_lap()` finds best S1+S2+S3 across all laps per driver. Per-driver delta card shows time left on table in red/green. Full-field ranked table ordered by TheoreticalBest. Gracefully hidden when sector data absent. |
| ~~Medium~~ | ~~**Sector mini-map colouring**~~ | ✅ **Done** — Track map converted to Sector Dominance Map in Compare Mode. Track is divided into 3 zones based on `Sector1SessionTime` and `Sector2SessionTime`. Coloured automatically using the team colour of the driver who was fastest in each sector. |
| ~~Medium~~ | ~~**Compound filter on lap history**~~ | ✅ **Done** — `st.multiselect` above `_lap_history_fig` filters by compound. Options derived live from session data. All compounds selected by default; uses `COMPOUND_COLOURS` letter badges in labels. |
| ~~Low~~ | ~~**Export adds sector times**~~ | ✅ **Done** — `_build_export_csv` now inserts `Sector1Time_s`, `Sector2Time_s`, `Sector3Time_s` (float seconds, 3 dp) after `Compound` column. Empty string fallback if sector time is null. |
| ~~Medium~~ | ~~**Driver Input Track Map**~~ | ✅ **Done** — `_input_map_fig()` visualises throttle/brake/coasting telemetry as coloured markers on the track path. Supports side-by-side comparison. |
| ~~Medium~~ | ~~**Tyre Degradation Modeling**~~ | ✅ **Done** — `_build_tyre_deg_data()` and OLS regression plots track pace drop-off vs tyre age per stint. |
| ~~Low~~ | ~~**Multi-session comparison**~~ ([#8](https://github.com/parekhrohan21/fastf1_pitwall/issues/8)) | ✅ **Done** — Sidebar `Compare with another session` loads `sess2` alongside `sess` and renders head-to-head telemetry or per-session tabs across field-wide sections. |
| ~~Low~~ | ~~**Fuel-corrected qualifying sim**~~ | ✅ **Done** — Use fuel-adjusted pace median as a synthetic "single-lap pace" to simulate qualification order |
| ~~Tech debt~~ | ~~**Fix cache isolation**~~ | ✅ **Done** — All 7 data-builder functions (`_build_lap_history`, `_build_fuel_adjusted`, `_build_stints`, `_build_pit_stops`, `_build_leaderboard`, `_build_gap_data`, `_build_position_data`) now receive `laps_df: pd.DataFrame` as an explicit argument. `_all_laps = sess.laps.copy()` is extracted once after session load and passed to every builder. |
| ~~Tech debt~~ | ~~**Consolidate compound colour dicts**~~ | ✅ **Done** — `COMPOUND_COLOURS` is now the single canonical dict. `_CMP_PALETTE`, `cmp_dot`, and `cmp_colours_map` have all been removed. |
| ~~Medium~~ | ~~**Constructors' Championship Standings**~~ | ✅ **Done** — Added `_build_constructor_standings` and `_render_constructor_standings` to render the constructor standings table dynamically using Ergast API. |
| ~~Medium~~ | ~~**Driver points in classification table**~~ | ✅ **Done** — Integrated Ergast driver standings API to display total Drivers' Championship standings points in a `CH Points` column in the final classification table. |
| ~~Low~~ | ~~**Winner-based default selection**~~ | ✅ **Done** — Set default selected driver dynamically to the session winner (or driver with fastest lap in practice) on first load. |
| ~~Medium~~ | ~~**Dynamic calendar default GP/season**~~ | ✅ **Done** — Automatically resolve the default season to the most recent calendar year and default Grand Prix index to the most recently completed race using system date comparison. |
| ~~Medium~~ | ~~**Driver name/number classification columns**~~ | ✅ **Done** — Combined driver number, abbreviation, and lastName in the official session classification table, resolving it safely directly from results DataFrame columns. |
| ~~High~~ | ~~**Pit stop counts in classification**~~ | ✅ **Done** — Renders a `Stops` column in the session classification table, calculated by counting laps with both non-null `PitInTime` and `PitOutTime`. |
| ~~Low~~ | ~~**Design origin footer**~~ | ✅ **Done** — Renders a styled, theme-friendly footer displaying `Made proudly in Great Britain 🇬🇧` at the bottom of the page and welcome states. |
| ~~Medium~~ | ~~**Responsive mobile telemetry**~~ | ✅ **Done** — Matplotlib telemetry charts scale dynamically to fit mobile viewports without horizontal scrolling or clipping. |
| ~~High~~ | ~~**Mini-Sector Dominance Map**~~ | ✅ **Done** — AWS-style micro-sector track map colouring based on interpolated telemetry distance/speed arrays. |
| ~~Medium~~ | ~~**Corner-by-Corner Analysis**~~ | ✅ **Done** — Extracts corner coordinates via `get_circuit_info()`, detects braking point and apex speed, and renders racing line and speed profile comparisons. |
| ~~High~~ | ~~**Driver Consistency Index & Stint Pace Distribution**~~ | ✅ **Done** — `_build_consistency_analysis` evaluates std dev, Consistency Score, Clean Air Pace, and Traffic Deficit. Renders Violin/Boxplot distributions (`build_stint_consistency_fig`). |
| ~~High~~ | ~~**Track Temperature & Weather Impact Correlation**~~ | ✅ **Done** — `_build_weather_correlation_data` merges weather timeseries via `pd.merge_asof`. Dual-axis chart overlaying Track Temp (°C) on driver pace (`build_weather_correlation_fig`). |
| ~~Medium~~ | ~~**Multi-Year Historical Lap Comparison**~~ | ✅ **Done** — `_build_multi_year_comparison` aligns two telemetry traces to a 500-pt distance grid. Plots speed profile overlays and continuous time delta curves (`build_multi_year_comparison_fig`). |
| ~~Medium~~ | ~~**Driver Steering & DRS Subplots in Corner Analysis**~~ | ✅ **Done** — `build_corner_fig` expanded to 4 subplots: Racing Line, Speed, Steering Angle (°), DRS Activation. Metrics include Max Steering Angle and DRS Activated status. |
| ~~Medium~~ | ~~**Interactive Telemetry Channel Toggle & Custom Trace Filtering**~~ | ✅ **Done** — Added dynamic multiselect channel filter in `app.py` and updated `build_chart` in `src/charts/matplotlib.py` with custom channel filtering and proportional layout height scaling. |
| ~~Low~~ | ~~**High-Throughput Telemetry Data Exporter (Parquet & JSON)**~~ | ✅ **Done** — Added dynamic format selector (CSV, Parquet, JSON) in `render_telemetry_export_panel`, with `_build_export_parquet` and `_build_export_json` in `src/data/loader.py`. |
| ~~High~~ | ~~**Braking Efficiency & Trail-Braking Zone Analysis**~~ | ✅ **Done** — Added dedicated braking dynamics and trail-braking analytics in `_calculate_braking_metrics`, `build_braking_efficiency_fig`, and `_render_braking_analysis_section`. |
| ~~High~~ | ~~**Gear Shift Strategy & RPM Power Band Optimization**~~ | ✅ **Done** — Added powertrain telemetry analytics in `_calculate_gear_shift_metrics`, `build_gear_shift_fig`, and `_render_gear_analysis_section`. Detects tactical short-shifts, redline shifts, and gear distributions with Plotly dual-subplot visualizations. |
| ~~High~~ | ~~**Speed Trap & Intermediate Velocity Radar Breakdown**~~ | ✅ **Done** — Added grid-wide speed trap and intermediate velocity analytics in `_calculate_speed_trap_metrics`, `build_speed_trap_radar_fig`, `build_speed_trap_bar_fig`, and `_render_speed_trap_section`. Evaluates ST, I1, I2, FL, DRS deltas, and constructor/PU hierarchies with polar radars and grouped bars. |
| ~~High~~ | ~~**Fuel-Corrected Pure Tyre Degradation & Fuel Burn Decoupler**~~ | ✅ **Done** — Added pure mechanical tyre wear decoupling in `_build_fuel_decoupled_tyre_deg`, `build_tyre_deg_fig`, and `render_fuel_decoupled_deg_metrics`. Removes race fuel mass burn gains (~0.035 s/lap) to isolate true degradation rate, fuel masking offsets, and unmasked thermal cliff laps. |
| ~~High~~ | ~~**Architecture Decision Records (DECISIONS.md)**~~ ([#172](https://github.com/parekhrohan21/fastf1_pitwall/issues/172)) | ✅ **Done** — `DECISIONS.md` holds 43 ADRs (`ADR-001`–`ADR-043`) in a fixed format (context, decision, maths, alternatives, consequences) covering the TLS bypass, cache safety, modular split, tyre and fuel models, track evolution, traction, dirty air, the brag video, zero-auth OpenF1/MultiViewer/Jolpica pipeline, corner geometry, micro-sector deltas, standing-start launch telemetry, shared `@st.cache_resource` lazy telemetry, widget-key / Markdown HTML / historical weather guardrails, race-story sections (`#211`–`#215`), and Ghost Lap animation (`#216`). Older records are marked *(reconstructed)*. |
| ~~High~~ | ~~**Tire Stint Pace Degradation Matrix & Pit Window Re-optimisation Simulator**~~ ([#196](https://github.com/parekhrohan21/fastf1_pitwall/issues/196)) | ✅ **Done** — `_build_compound_deg_models` pools fuel-decoupled stint regressions across the field into zero-fuel pace models per dry compound (`SOFT`, `MEDIUM`, `HARD`) with a quadratic cliff penalty; `_optimise_strategies` exhaustively solves 0/1/2-stop plans via prefix sums and computes ±1 s pit windows; `_analyse_undercut_risk` evaluates ±3-lap undercut threats and rejoin traffic; `build_strategy_timeline_fig`, `build_deg_matrix_fig`, and `_render_strategy_simulator_section` render the UI (Race / Sprint only). |
| ~~High~~ | ~~**Driver Driving Style DNA & Apex Aggression Spider Radar**~~ ([#197](https://github.com/parekhrohan21/fastf1_pitwall/issues/197)) | ✅ **Done** — `_calculate_driving_style_dna` extracts 6 normalised (0–100) driving style dimensions (trail-braking modulation, throttle ramp aggression, steering/trajectory smoothness, gear shift RPM exploitation, apex speed commitment, and high-speed aero confidence), `_classify_driving_style` assigns an archetype badge (`Aggressive Trail-Braker`, `Early Throttle Committer`, `Smooth Momentum Driver`, `High-Speed Aero Specialist`, `Rev-Band Exploiter`, `Balanced All-Rounder`), `build_driving_style_dna_fig` renders the 6-axis `go.Scatterpolar` spider radar with a reference benchmark envelope, and `_render_driving_style_dna_section` renders the archetype cards and telemetry signature table. |
| ~~Medium~~ | ~~**Corner Geometry & Minimum Radius Apex Trajectory Curvature Analysis**~~ ([#198](https://github.com/parekhrohan21/fastf1_pitwall/issues/198)) | ✅ **Done** — `_build_corner_geometry` computes the radius-of-curvature profile and per-corner geometric apex vs the official marker; `build_corner_geometry_fig` draws the radius-coloured racing line; Compare Mode adds apex deltas and entry/apex/exit lateral offsets. |
| ~~Medium~~ | ~~**Safety Car / VSC Strategy Impact Analyzer**~~ ([#215](https://github.com/parekhrohan21/fastf1_pitwall/issues/215)) | ✅ **Done** — `_neutral_periods` / `_merge_periods` find Safety Car, VSC and red flag periods; `_build_sc_impact` compares stops made during them with the race's green-flag pit loss (other cars' laps started within 60 s as the reference), splits places gained into pits and track, and measures restart gaps; `build_sc_slope_fig` and `_render_sc_impact_section` show it (ADR-041). |
| ~~Medium~~ | ~~**Championship Points Progression & Title Scenario Calculator**~~ ([#214](https://github.com/parekhrohan21/fastf1_pitwall/issues/214)) | ✅ **Done** — Contention table, leader's requirement, next-event scenarios, earliest clinch, session points swing and points by round for drivers and constructors (`_render_championship_section`). |
| ~~Medium~~ | ~~**Battle & DRS Train Detector**~~ ([#213](https://github.com/parekhrohan21/fastf1_pitwall/issues/213)) | ✅ **Done** — `_close_laps_from_intervals` marks laps within 1.0 s of the car ahead from OpenF1 `intervals` (lap-end gaps as a fallback); `_detect_battles` and `_detect_trains` find battles with outcomes and 3+ car DRS trains; `_render_battles_section` shows a Gantt, trains per lap and a time-within-1 s leaderboard, and Lap Time History can shade battle windows. |
| ~~Medium~~ | ~~**Official Overtake Map & Per-Corner Hotspots**~~ ([#212](https://github.com/parekhrohan21/fastf1_pitwall/issues/212)) | ✅ **Done** — `_classify_overtakes` separates on-track passes from pit-stop and retiring-car swaps; `_locate_overtakes` places them by GPS or lap timing at the nearest corner; `_render_overtakes_section` shows the map, corner ranking, per-driver tally and a cross-check with the lap-position estimate. |
| ~~Low~~ | ~~**Team Radio Timeline & Playback**~~ ([#211](https://github.com/parekhrohan21/fastf1_pitwall/issues/211)) | ✅ **Done** — `_build_team_radio` places OpenF1 `team_radio` clips on laps; `build_team_radio_fig` draws them beside SC, VSC and red flag starts; `_render_team_radio_section` adds filters and audio players. |
| ~~Medium~~ | ~~**Micro-Sector Speed Delta & Dominance Streamgraph Timeline**~~ ([#199](https://github.com/parekhrohan21/fastf1_pitwall/issues/199)) | ✅ **Done** — `_build_microsector_delta` aligns both laps (official lap/sector time anchoring) and scores 50 m micro-sectors; `build_microsector_streamgraph_fig` draws the speed-delta ribbon, running gap and per-bin gains with corner/DRS zones; `_render_microsector_section` adds KPI and S1/S2/S3 dominance cards. |
| ~~Medium~~ | ~~**Start Line Reaction Time & Launch Telemetry Acceleration Analyzer**~~ ([#200](https://github.com/parekhrohan21/fastf1_pitwall/issues/200)) | ✅ **Done** — `_analyze_driver_launch` and `_build_launch_analysis_data` dissect Lap 1 standing starts (sub-sample reaction time from lights out, first-crossing 0–100 / 0–200 km/h splits, clutch bite-point RPM drop, wheelspin / traction efficiency, Turn 1 braking distance, and Lap 1 position gain/loss); `build_launch_analysis_fig` and `_render_launch_analysis_section` render the 3-panel time-aligned telemetry chart, KPI cards, and full-grid Opening-Lap Launch Leaderboard (Race / Sprint only). |
| ~~Medium~~ | ~~**Automated Session Brag Video via Telemetry Latent Spaces**~~ ([#171](https://github.com/parekhrohan21/fastf1_pitwall/issues/171)) | ✅ **Done** — `_build_telemetry_latent_manifold` (numpy-SVD PCA over standardised channels), `_extract_brag_worthy_moments`, `_interpolate_latent_trajectory`; `generate_brag_video_frames` in `src/charts/video.py` renders HUD frames with Pillow and encodes MP4 (imageio-ffmpeg) or GIF; `_render_brag_video_section` and `build_latent_space_projection_fig` complete the UI. |
| ~~High~~ | ~~**Clean Air vs Dirty Air Pace Impact & Overtaking Analysis**~~ ([#157](https://github.com/parekhrohan21/fastf1_pitwall/issues/157)) | ✅ **Done** — `_build_dirty_air_analysis` derives the gap to the car ahead (`_lap_gaps_to_car_ahead`, session clock at lap end, averaged with the lap-start gap), classifies laps with `_classify_traffic_zone` (Clean > 2.5 s, Dirty 0.8–2.5 s, DRS / Battle < 0.8 s) and compares trend-corrected medians. `build_dirty_air_fig` and `_render_dirty_air_section` (Race / Sprint only) render the zone chart and four metric cards. |
| ~~Medium~~ | ~~**Full Grand Prix Weekend Multi-Session Progression Tracker**~~ ([#156](https://github.com/parekhrohan21/fastf1_pitwall/issues/156)) | ✅ **Done** — `_build_weekend_progression_data` loads each session of the event laps-only and reduces it with `_summarise_weekend_session`; `_aggregate_weekend_progression` derives session deltas, mileage, the tyre matrix and the practice-to-qualifying improvement. `build_weekend_progression_fig` renders the pace and step-delta chart; `_render_weekend_progression_section` adds the cards and matrix behind a load button. |
| ~~Medium~~ | ~~**Corner Exit Traction & Throttle Pick-Up Aggression Analysis**~~ ([#155](https://github.com/parekhrohan21/fastf1_pitwall/issues/155)) | ✅ **Done** — `_calculate_traction_metrics` extracts distance to initial and full throttle, throttle ramp rate (%/m), throttle gradient (%/s), hesitation/modulation count, oversteer corrections, peak exit acceleration ($G$), and Traction Aggression Score (0–100). `build_traction_exit_fig` renders the 3-row stacked Plotly figure with hesitation markers, and `_render_traction_exit_section` provides 4 KPI cards and comparative advantage summaries. Integrated into `app.py` and `render_maps_block`. |
| ~~Medium~~ | ~~**Track Evolution & Grip Improvement Ramp Index**~~ ([#154](https://github.com/parekhrohan21/fastf1_pitwall/issues/154)) | ✅ **Done** — `_build_track_evolution_data` normalises each driver's pace (driver fixed effects) and fits the multi-car flyer distribution against elapsed session time using a Theil-Sen seed with MAD trimming (`_robust_linear_fit`), yielding a ramp rate in ms/min and total grip gain in seconds. `build_track_evolution_fig` renders the dual-axis scatter, quadratic trend curve and track temperature profile; `_render_track_evolution_section` adds the metric cards and condition banner. |
| ~~High~~ | ~~**Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown**~~ ([#153](https://github.com/parekhrohan21/fastf1_pitwall/issues/153)) | ✅ **Done** — Deep-dive breakdown of pit lane transit duration ($t_{\text{pit\_lane}} = \text{PitOutTime} - \text{PitInTime}$), in-lap push delta, out-lap cold tyre warm-up delta, sector splits, stacked horizontal bar chart (`build_pit_loss_fig`), and efficiency leaderboard table (`_render_pit_loss_section`). |
| ~~Medium~~ | ~~**Repository Cleanup & Code Hygiene**~~ ([#164](https://github.com/parekhrohan21/fastf1_pitwall/issues/164)) | ✅ **Done** — Streamlined repository file tree, purged 2,021 lines of redundant duplicate functions from `app.py`, removed tracked bytecode and temporary scratch files, and strengthened `.gitignore` and `.dockerignore` for optimal container build and Streamlit caching. |

---

## 18. Solved Issues & Changelog

Every resolved GitHub issue and pull request in the repository is logged below in strict reverse-chronological order:

> [!NOTE]
> **GitHub ID Numbering**: GitHub utilizes a single, unified auto-incrementing ID counter for both **Issues** and **Pull Requests**. IDs between #85 and #100 (e.g. #86–#99) represent feature and documentation Pull Requests opened during development.

- **Issue #221** (`feat: multi-perspective driver camera views for interactive Race Replay`): `VIEWS` in `web/replay.js` (map, on board, battle, corner) drawn by `web/onboard.js`: `battleEye` and `cornerEye` place the camera, `closest` picks the pair. Corner numbers come from MultiViewer: `scripts/build_replays.py` stores them in `index.json`, and `_replay_corners` supplies them to the dashboard.
- **Issue #224** (`feat: Material Design web app on GitHub Pages with a smooth race replay, and an APK release`): `src/data/replay.py` packs a race into about 650 KB, from OpenF1 (`scripts/build_replays.py`) or a loaded session (`from_session`). `web/` holds the Pages app and the canvas player, which the dashboard embeds in place of `build_replay_fig` (5 s steps, first 42 minutes only). `src/ui/styles.py` gained a Material Design 3 layer (`_MD_DARK`, `_MD_LIGHT`, `_MD_RULES`, `_MD_LIGHT_FIXES`). `web/onboard.js` adds the on-board view and draws the cars. The Android app opens the Pages app by default and is released as `android-v1.0.0`. ADR-044, AGENT Decision #62.
- **Commit `6827bf4`** (`fix: broken team logo in the driver banner`): `_team_logo(team, year, dark)` uses F1's current media path from 2024 (white or black logo by theme from 2025) and the old path for 2019–2023, from the `_TEAM_LOGOS` table. The banner draws the logo as a background image, so a missing file leaves only the team name.
- **Issue #223, in progress** (`feat: Pit Wall as a hosted, installable web app and an Android app (APK)`): Manifest and icons served from `static/`, `.streamlit/config.toml`, `$PORT` and a health check in the Docker image, `render.yaml`, the phone sidebar closing after a load, the Android app in `android/`, and the `docker.yml` and `android.yml` workflows (commits `027fe53`, `c201f43`, `802d2bd`, `6e347c6`, `cf65e23`, `46ffe0a`, `fdde144`, `ba71578`). ADR-043, AGENT Decision #61.
- **Issue #217** (`enhancement: move Track Map section near the top of the page after initial charts`): Relocated `_frag_track_map()` (`render_maps_block`) and `_frag_ghost_lap()` from Stage 10 up to Stage 8 immediately after **Lap Time History** and **Fuel-Adjusted Pace Analysis** in `app.py` (with `ensure_session_telemetry()` already run in Stage 7), preserving `@st.fragment` isolation, `key_suffix` separation (`#208`), and partial-telemetry fallbacks; added 3 regression tests in `tests/test_track_map_layout_217.py` (363 tests across 39 modules; commits `82f7e86`, `479068b`).
- **Issue #216** (`feat: Ghost Lap Head-to-Head Animation on the circuit map`): Added `GHOST_LAP_STEP_S`, `GHOST_LAP_MAX_FRAMES`, `GHOST_TRACK_MAX_PTS`, `_build_ghost_lap_data`, and `_build_ghost_lap_cached` to `src/data/loader.py`; `build_ghost_lap_fig` (4 base traces, car-only frame updates, live gap/speed/gear HUD, `1×`–`8×` Play/Pause, scrubber) to `src/charts/plotly.py`; `_render_ghost_lap_section` (on-demand build button, KPI cards, `ℹ️ How to read this` guide) to `src/ui/components.py`; `_frag_ghost_lap` to `app.py` for Driver Compare and same-circuit Session Compare; and 7 unit tests in `tests/test_ghost_lap.py` (360 tests across 38 modules; commits `4ff8b75`, `b435414`, `a91da07`, `8793369`, `c9ca4a2`, `d6203e1`, `4ad2395`, `c0506bd`). ADR-042, AGENT Decision #60.
- **Issue #215** (`feat: Safety Car / VSC Strategy Impact Analyzer (cheap stops, restart gains)`): Added `_neutral_periods` (now behind `_neutral_windows`), `_merge_periods`, `_period_laps`, `_ref_lap_time`, `_stop_loss`, `_green_pit_loss`, `_build_sc_impact` and the cached `_load_sc_impact` in `src/data/loader.py`; `build_sc_slope_fig` in `src/charts/plotly.py`; `_render_sc_impact_section` in `src/ui/components.py`; and `_frag_sc_impact` in `app.py`, after the Race Control Feed (commits `9c84571`, `2b06adb`, `06f8931`, `83e2e56`, `3c605d3`, `4a62cb9`, `879d76f`). ADR-041, AGENT Decision #59.
- **Fixes found during #215** (commits `a0776d6`, `6982643`, `fb5dd8a`): `_build_race_control_messages` renames the free APIs' `Lap` column to `LapNumber` (flag bands and message laps were missing), classifies VSC messages before Safety Car ones, and matches "INVESTIGAT"; `_sc_restarts` ignores a "Safety Car in this lap" call cancelled by a new deployment and uses the leader's lap starts.
- **Issue #214** (`feat: Championship Points Progression & Title Scenario Calculator`): Added the `CHAMP_*` points tables, `_load_championship_state`, `_champ_contention`, `_leader_requirement`, `_next_event_scenarios`, `_earliest_clinch`, `_magic_number`, `_load_session_swing` and `_build_points_progression` to `src/data/loader.py`; `build_points_progression_fig` to `src/charts/plotly.py`; `_render_championship_section` to `src/ui/components.py`; the `_frag_championship` fragment to `app.py`; and 42 tests in `tests/test_championship.py`.
- **Fixes found during #214** (commits `4051935`, `2a78ee0`, `686d981`): `_resolve_openf1_session_meta` matches by session name before `session_type`, which had loaded the Sprint for the Race on 17 sprint weekends and the Sprint Shootout for Qualifying on the six 2023 ones; the Session 2 sidebar widgets use `year2_select` / `session2_select`, as their old keys clashed with the stored session and crashed session compare; export buttons and highlighted drivers no longer repeat when the same driver is on both sides.
- **In-app help for #211–#213** (commits `c5f2e26`, `9fdabdb`): The landing welcome card gained two tiles (overtake map & battles; team radio & race control). `_render_team_radio_section`, `_render_overtakes_section` and `_render_battles_section` each open with a collapsed `st.expander("ℹ️ How to read this")` (the battle guide reads its thresholds from `BATTLE_CLOSE_GAP_S`, `BATTLE_MIN_LAPS` and `BATTLE_TRAIN_MIN`, so it stays correct if they change), and their filters plus Lap Time History's **Mark battles** checkbox carry `help=` tooltips.
- **Issue #213** (`feat: Battle & DRS Train Detector from car-to-car intervals`): Added a shared `_fetch_openf1_feed`, plus `_fetch_intervals`, `_neutral_windows`, `_car_ahead_by_lap`, `_close_laps_from_intervals`, `_close_laps_from_lap_ends`, `_detect_battles`, `_detect_trains`, `_battle_leaderboard` and `_load_battles` to `src/data/loader.py`; `build_battle_gantt_fig`, `build_drs_train_fig`, `build_close_time_fig` and `add_battle_windows` to `src/charts/plotly.py`; `_render_battles_section` to `src/ui/components.py`; the `_frag_battles` fragment and a **Mark battles** option on Lap Time History to `app.py`; and 18 tests in `tests/test_battles.py`.
- **Issue #212** (`feat: Official Overtake Map & Per-Corner Overtaking Hotspots`): Added `_fetch_overtakes`, `_classify_overtakes`, `_locate_overtakes`, `_overtake_tables` and `_load_overtakes` (plus shared `_session_t0_utc` / `_session_rc_df`) to `src/data/loader.py`, `build_overtake_map_fig` and `build_overtake_hotspots_fig` to `src/charts/plotly.py`, `_render_overtakes_section` to `src/ui/components.py`, the `_frag_overtakes` fragment to `app.py`, and 16 tests in `tests/test_overtakes.py`.
- **Issue #211** (`feat: Team Radio Timeline & Playback`): Added the radio helpers (`_fetch_team_radio`, `_build_team_radio`, `_map_utc_to_lap`, `_radio_events`, `_load_team_radio`) to `src/data/loader.py`, `build_team_radio_fig` to `src/charts/plotly.py`, `_render_team_radio_section` to `src/ui/components.py`, the `_frag_team_radio` fragment to `app.py`, and 29 tests in `tests/test_team_radio.py`.
- **Commits `ebd39d3`, `b9faf31`, `d26c73f`, `c1ac6f4`** (`docs(app): function-level commentary & updated render-flow header`), **Commit `48e7d77`** (`docs(readme): open feature issues #211-#216`), & **Commit `4704403`** (`fix(ui): unindent leaderboard/card HTML in components.py`): Updated `app.py`'s architecture docstring, documented all 75+ imported helpers/builders/renderers in `app.py`'s import index, added full docstrings to all six `@st.fragment` functions (`_frag_brag_video`, `_frag_weekend_progression`, `_frag_teammate_battle`, `_frag_grid_heatmap`, `_frag_race_control`, `_frag_track_map`), eliminated triple-quoted indented HTML strings across `src/ui/components.py` (with `#ffffff` constructor text adapted to `var(--text-color)` and guarded by an AST + CommonMark regression test in `tests/test_pit_transit_loss.py`), and listed planned roadmap issues `#211`–`#218` (256 tests across 30 modules).
- **Issue #204 / #205–#210** (`fix(charts): resolve all website chart rendering bugs`, commits `1438372`, `2b5fea5`), **Commit `0fe0e6a`**, & **Plain-Language Commentary Pass** (`6280183`–`42b8368`, `fa11dff`, `9d4b7d2`, `e51091f`): Imported `_fmt_sec` (#205), `_build_gap_data` (#206), and `_build_position_data` (#207) into `src/ui/components.py`; added unique `key=` parameters to `st.plotly_chart` calls across `_render_traction_exit_section`, `render_maps_block`, `_render_gap_to_leader_section`, `_render_position_section`, `_render_braking_analysis_section`, `_render_gear_analysis_section`, `_render_teammate_battle_section`, and `_render_pit_loss_section` (#208); passed `sess_key2 or sess_key` for Driver 2 in `get_telemetry_cached` (#209); enabled `build_weather_correlation_fig` to plot driver pace traces with an info notice when `TrackTemp` is unavailable on 2018–2022 Jolpica-F1 sessions (#210); fixed `COMPOUND_COLOURS` hex `fill` extraction and unindented pit-stop card HTML (`0fe0e6a`); recorded ADR-036 / Decision #53; and added plain-language inline comments across `app.py`, `src/ui/components.py`, `src/charts/plotly.py`, and regression tests. Added 4 regression tests in `tests/test_chart_fixes_204.py` (226 total across 29 modules).
- **Issue #203** (`perf: speed up app load time on Streamlit`): Unified `CACHE_DIR` to repo-root `./cache` (with `FASTF1_CACHE_DIR` env override and read-only fallback to `src/data/cache`), wrapped `load_session` in `@st.cache_resource(max_entries=8, ttl=3600)` and `load_schedule` in `@st.cache_data`, added laps-first loading (`load_telemetry=False`) with thread-safe `ensure_session_telemetry()`, lazy-imported `matplotlib` and `src.charts.video`, and isolated 6 interactive sections in `@st.fragment`. Added 6 unit tests in `tests/test_cache_and_perf.py` (222 total across 28 modules).
- **Issue #200** (`feat: Start Line Reaction Time & Launch Telemetry Acceleration Analyzer`): Added `_interp_first_speed_crossing`, `_analyze_driver_launch`, `_extract_driver_lap1_telemetry`, and `_build_launch_analysis_data` to `src/data/loader.py`; `build_launch_analysis_fig` to `src/charts/plotly.py`; `_render_launch_analysis_section` to `src/ui/components.py`; wired into `app.py` after the Corner Geometry section (gated to Race and Sprint sessions). Combines clutch-drop RPM decay and speed-ramp back-projection for sub-sample reaction time latency (ms from lights out), interpolates first-crossing 0–100 km/h and 0–200 km/h split times and distances within the initial launch pull prior to Turn 1 braking, and builds a full-grid Standing Start & Lap 1 Acceleration Leaderboard. Added 8 unit tests in `tests/test_launch_analysis.py` (216 total across 27 modules).
- **Issue #199** (`feat: Micro-Sector Speed Delta & Dominance Streamgraph Timeline`): Added `_monotone_trace`, `_sector_distances`, `_build_microsector_delta` and `_build_microsector_delta_cached` to `src/data/loader.py`; `build_microsector_streamgraph_fig` to `src/charts/plotly.py`; `_render_microsector_section` to `src/ui/components.py`; wired after the Time Delta (Continuous) chart in `app.py` (Compare Mode). On cached 2025 and 2026 British GP and 2026 Miami GP race laps the computed lap and S1/S2/S3 gaps match official timing to the millisecond. 9 tests in `tests/test_microsector_delta.py` (208 total across 26 modules).
- **Issue #198** (`feat: Corner Geometry & Minimum Radius Apex Trajectory Curvature Analysis`): Added `_resample_xy_path`, `_path_curvature`, `_adaptive_curvature`, `_build_corner_geometry`, `_compare_corner_lines` and `_build_corner_geometry_cached` to `src/data/loader.py`; `build_corner_geometry_fig` to `src/charts/plotly.py`; `_render_corner_geometry_section` to `src/ui/components.py`; wired after the Driving Style DNA section in `app.py`. Synthesised zero-auth traces now carry a `Synthetic` column so the section can decline them. 10 tests in `tests/test_corner_geometry.py`.
- **Issue #197** (`feat: Driver Driving Style DNA & Apex Aggression Spider Radar`): Added `DNA_AXES`, `_detect_corner_apexes`, `_classify_driving_style`, `_build_dna_benchmark_envelope`, and `_calculate_driving_style_dna` to `src/data/loader.py`; `build_driving_style_dna_fig` to `src/charts/plotly.py`; and `_render_driving_style_dna_section` to `src/ui/components.py`, wired into `app.py` directly after the Gear Shift Strategy section. Profiles 6 normalised (0–100) driving DNA axes (Trail-Braking Modulation, Throttle Aggression, Steering/Trajectory Smoothness with automatic `X/Y` yaw-rate fallback when `Steering` is absent, RPM Exploitation, Apex Speed Commitment, and High-Speed Aero Confidence) and assigns a driving style archetype badge. Added 14 unit tests in `tests/test_driving_style_dna.py` (183 total across 23 modules).
- **Issue #196** (`feat: Tire Stint Pace Degradation Matrix & Pit Window Re-optimisation Simulator`): Added `_build_compound_deg_models`, `_compound_lap_time`, `_optimise_strategies`, `_simulate_strategy`, `_extract_actual_strategy`, `_splice_reoptimised_sim`, `_undercut_gain`, `_analyse_undercut_risk`, and the cached `_build_strategy_simulation` to `src/data/loader.py`; `build_strategy_timeline_fig` and `build_deg_matrix_fig` to `src/charts/plotly.py`; `_render_strategy_simulator_section` to `src/ui/components.py`, wired into `app.py` directly after the Tyre Life & Crossover Prediction Matrix (Race / Sprint only, seeded with the circuit's measured grid median net pit loss from `_build_pit_transit_data` and the active fuel burn sensitivity). Added 18 unit tests in `tests/test_strategy_simulator.py` (169 total across 22 modules).
- **Commit `abc2b87`** (`fix: show clear error when F1 livetiming server rejects requests (401/403)`): Added `livetiming_rejects_requests()` in `src/data/loader.py` using `curl_requests` with Chrome impersonation (`chrome124`) to probe `livetiming.formula1.com/static/2024/Index.json`. When FastF1 raises session load exceptions in `app.py`, checks for HTTP 401/403 responses and renders an explicit, actionable error explaining upstream F1 server rejection/outage instead of misleading generic "no lap data" errors.
- **PR #191** / **Issue #189** (`fix: Full-Field Pit Stop Efficiency Leaderboard is not working`): Fixed critical defects in the Full-Field Pit Stop Efficiency Leaderboard in `_render_pit_loss_section` (`src/ui/components.py`) and `_build_pit_transit_data` (`src/data/loader.py`). (1) Added a numbered Rank (`#`) column in the leaderboard table with podium styling (gold `#FFD700` for 1st, silver `#C0C0C0` for 2nd, bronze `#CD7F32` for 3rd) and assigned sequential `rank` to `all_stops` sorted by net pit loss. (2) Removed hardcoded white text (`color:#ffffff;`) on the Net Pit Loss column, replacing with theme-adaptive vibrant styling (`#51cf66`) readable in both Dark Mode and Light Mode. (3) Added `fmt_func` parameter support to `_render_pit_loss_section` and passed `_fmt_driver1` from `app.py` for clean driver labels (`NOR · Norris`). (4) Added bidirectional driver abbreviation and number mapping in `driver_meta` and `driver_stops` so selection highlighting and head-to-head matching work seamlessly regardless of whether numeric or alphanumeric driver keys are passed. (5) Added defensive session state sanitisation for `pit_loss_view_mode_selector` in `st.session_state` to prevent `StreamlitAPIException` when toggling between compare mode or drivers with zero stops. (6) Corrected delta formatting (`{delta:+.2f}s`) preventing `+-X.XXs` strings. Added 4 unit tests in `tests/test_pit_transit_loss.py` (127 total suite tests passing across 19 modules).
<!-- Issue #187: changelog entry added to sync Section 18 with PR #186, commit a37295d and Decision #41 -->
- **PR #188** / **Issue #187** (`docs: sync DOCS.md and documentation with recent updates (#185, PR #186, flat-out traction fix)`): Synchronised `DOCS.md` Section 18 changelog and Section 35 architecture with PR #186, commit `a37295d`, and Decision #41 (`FLAT_OUT_THROTTLE_PCT`).
- **PR #186** / **Issue #185** (`docs: sync README with recent updates (#184, README restructure, #155 flat-out fix)`): Synchronised project tree (PWA icons, cache directory, code review artifacts) in `README.md` and `AGENT.md`, updated the Resolved Issues Index with PR #184 and onboarding restructure commits, and added `code_review_issue_185.md`.
- **Commit `a37295d`** (`docs: restructure README for faster onboarding`): Reorganised README layout to surface Quick Start, Prerequisites, and Configuration immediately above grouped Key Features and 28-step dashboard usage guide.
- **PR #184** / **Issue #183** (`docs: update README with recent features, architecture updates, and full resolved issues index`): Comprehensive synchronization of user documentation covering all recent features (#148–#155, #164, #177), 116 tests across 18 modules, and Docker setup.
- **Review notes moved into the code** (`docs: merge code review files into code comments`): The eight `code_review_issue_<n>.md` files (#154, #155, #156, #157, #177, #183, #185, #189) were merged into `# ── Review notes (#<n>) ──` comment blocks in `src/data/loader.py`, `src/charts/plotly.py`, `src/ui/components.py` and the `app.py` module docstring, then deleted. #177's four out-of-scope defects are recorded in the `app.py` docstring with their current (fixed) status. The review process text in `README.md` Step 5 and `AGENT.md` (Code Review, Decision #44 superseding #24) now asks for comment blocks instead of separate files. Docs-only reviews (#183, #185) had no code to attach to. No behaviour change; 135 tests pass.
- **Issue #172** (`docs: add DECISIONS.md`): Added `DECISIONS.md` with 28 Architecture Decision Records and an index. Where an issue's text disagreed with the code (the tyre cliff threshold is 1.5 s, not 0.5 s) the record follows the code, and the `merge_asof` direction for weather is documented as `nearest`. Cross-referenced from `README.md`, `AGENT.md` (Decision #46) and this file. Documentation only; no code change.
- **Issue #171** (`feat: Automated Session Brag Video via Telemetry Latent Spaces`): Added the latent-space data layer to `src/data/loader.py`, the new module `src/charts/video.py` (Pillow renderer, `generate_brag_video_frames`, MP4 via imageio with GIF fallback), `build_latent_space_projection_fig` to `src/charts/plotly.py` and `_render_brag_video_section` to `src/ui/components.py`, wired into `app.py` before the Weekend Progression section. `imageio` and `imageio-ffmpeg` were added to `requirements.txt` (optional at runtime). The first apex detector never fired on shallow corners (found by a test) and was replaced by `scipy.signal.find_peaks`. Deviations from the issue: the data builder takes the lap telemetry DataFrame, and the generator returns `(bytes, mime)`. The MP4 encode path was not exercised locally (no ffmpeg). Added 16 tests in `tests/test_brag_video_latent.py` (151 total across 21 modules).
- **Issue #157** (`feat: Clean Air vs Dirty Air Pace Impact & Overtaking Analysis`): Added `_classify_traffic_zone`, `_lap_gaps_to_car_ahead` and the cached `_build_dirty_air_analysis` to `src/data/loader.py`; `build_dirty_air_fig` to `src/charts/plotly.py`; `_render_dirty_air_section` to `src/ui/components.py`, wired into `app.py` before the Weekend Progression section. The fuel / tyre trend slope is fitted on clean-air laps only, because fitting all laps absorbed the traffic effect (caught by a failing test). Overtaking success counts runs of consecutive laps within DRS range that end in a gained position (own pit laps excluded) — a pass caused by the car ahead pitting is not filtered out. The deficit is reported as dirty − clean (positive = slower), the opposite sign to the issue text. Added 8 tests in `tests/test_dirty_air.py` (135 total across 20 modules).
- **Issue #156** (`feat: Full Grand Prix Weekend Multi-Session Progression Tracker`): Added `_summarise_weekend_session`, `_aggregate_weekend_progression` and the cached `_build_weekend_progression_data` to `src/data/loader.py`; `build_weekend_progression_fig` to `src/charts/plotly.py` (fastest lap per session with compound markers plus an `hv` step chart of the delta vs the previous session); `_render_weekend_progression_section` to `src/ui/components.py` (Total Mileage, Practice → Qualifying and Gap-to-Field Change cards, tyre allocation matrix), wired into `app.py` after Speed Trap behind a load button. Sessions load laps-only (no telemetry); km mileage uses the circuit length read from the loaded telemetry. Added 7 tests in `tests/test_weekend_progression.py` (123 total across 19 modules).
- **Issue #155 follow-up** (`fix: flat-out corners and snap pick-ups in traction analysis`): Validating `_calculate_traction_metrics` against 2024 Bahrain Race telemetry (VER, LEC fastest laps) showed two defects. (1) Corners taken flat out (T3, T5, T12, T15) were scored as traction events with a 0.00 %/m ramp and a Traction Aggression Score of ~75. A new `flat_out` flag is set when throttle within ±10 m of the apex (nearest sample if none) stays ≥ `FLAT_OUT_THROTTLE_PCT` (85%); pick-up metrics and the score are then `None`. (2) A closed-to-full pick-up between two samples made the initial and full-throttle points the same sample, giving a 0 %/m ramp; the ramp is now measured from the preceding sample. Exit speed at 100 m, peak exit G and oversteer corrections are computed independently of the pick-up, and the score is computed last so it sees the oversteer count. `_render_traction_exit_section` shows "Flat out" on the KPI cards and a flat-out comparison summary. Added 3 tests (116 total across 18 modules).
- **PR #182** / **Issue #155** (`feat: Corner Exit Traction & Throttle Pick-Up Aggression Analysis`): Added high-precision corner exit telemetry evaluating throttle pick-up dynamics, driver wheelspin modulation, and traction aggression out of corner apexes. Implemented `_calculate_traction_metrics` in `src/data/loader.py`, slicing telemetry across a $[d_{\text{apex}} - 60\,\text{m}, d_{\text{apex}} + 260\,\text{m}]$ distance window. Extracts Distance to Initial Throttle, Distance to 100% Full Throttle, Throttle Application Ramp Distance and Duration, Throttle Ramp Rate ($100 / \Delta d$ %/m), Throttle Gradient ($100 / \Delta t$ %/s), Throttle Hesitations/Lifts ($\ge 3.5\%$ drop from running maximum envelope), Oversteer Corrections Count ($d(\text{Steering})/dt \cdot \text{sign}(\text{TurnDirection}) < -2.5^\circ$), Peak Exit Acceleration ($G$), Exit Speed at 100m post-apex, and composite Traction Aggression Score (0–100). Implemented `build_traction_exit_fig` in `src/charts/plotly.py` with 3 stacked subplots (Throttle % with pick-up/full/hesitation markers, Speed profile, Longitudinal Acceleration $G$). Implemented `_render_traction_exit_section` in `src/ui/components.py` with 4 summary KPI cards (*Distance to 100% Throttle*, *Throttle Ramp Rate*, *Throttle Hesitations / Lifts*, *Traction Aggression Score*), automated comparative advantage callouts, and integrated both as a standalone section in `app.py` (following Braking Analysis) and as a 5th tab (`⚡ Traction & Exit`) in `render_maps_block`. Added 8 comprehensive unit tests in `tests/test_traction_exit.py` (113 total suite tests passing across 18 modules).
- **PR #181** (`docs: synchronize README documentation and resolve runtime pipeline defects`): Synchronized README documentation, fixed sidebar diagnostic button labels, and resolved runtime layout rendering edge-cases.
- **PR #180** / **Issue #177** (`docs: add app.py architecture commentary and close README gaps`): Added a module docstring to `app.py` covering the `src/` package map, the Streamlit rerun execution model (`st.session_state` plus `@st.cache_data` keyed on `sess_key`), the 11-stage top-to-bottom render flow and the two comparison modes, plus an explanatory block under all 46 section dividers. Comment-only: the AST is unchanged apart from the docstring. README gained GitHub Codespaces and CI documentation, a complete project tree, PR #175, PR #176 / #164 in the Resolved Issues Index, and correct chronological ordering.
- **PR #179** / **Issue #154** (`feat: Track Evolution & Grip Improvement Ramp Index`): Implemented `_theil_sen_estimate` and `_robust_linear_fit` (robust regression helpers), `_build_track_evolution_data` (multi-car flyer filtering, driver fixed-effects pace normalisation, ramp rate, grip gain, quadratic trend, track temperature profile), `build_track_evolution_fig` (dual-axis field scatter + evolution curve + temperature overlay), and `_render_track_evolution_section` (Track Ramp Rate, Total Track Grip Gain, Track Temperature cards plus condition banner, gated to Practice and Qualifying sessions).
- **Issue #164** (`refactor: repository cleanup, remove redundant code and AI slop, and streamline file tree`): Comprehensive repository cleanup and cache optimisation audit. Removed 26 redundant top-level function definitions from `app.py` (-2,021 lines) that were previously duplicated during modularisation into `src/` packages, unifying all caching on canonical `@st.cache_data` entry points in `src/data/loader.py` and reducing Streamlit memory pressure. Removed tracked bytecode (`__pycache__/app.cpython-311.pyc`) and temporary scratch files (`scratch.py`, `test_cf.py`) from git index. Strengthened `.gitignore` and `.dockerignore` to exclude cache directories, bytecode, test cache, and extraneous files to optimise Docker layer caching and prevent cache pollution. Verified all 95 unit tests in `tests/` pass with zero regressions.
- **PR #174** (`docs: sync README, DOCS.md, and AGENT.md with active roadmap issues (#171, #172)`): Synchronized active roadmap documentation in `README.md` and `DOCS.md` with recently opened issues #172 (Architecture Decision Records in `DECISIONS.md`) and #171 (Latent Space Telemetry Video Generation), updated `AGENT.md` file tree and code review checklist, and verified test suite integrity (95 tests passing across 16 modules).
- **PR #173** / **Issue #153** (`feat: Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown`): Implemented deep-dive analysis of pit lane time losses across all drivers and pit stops in `_build_pit_transit_data` (`src/data/loader.py`). Isolates pit lane speed-limiter transit duration ($t_{\text{pit\_lane}} = \text{PitOutTime} - \text{PitInTime}$), in-lap push / entry delta vs clean-air baseline flyer pace ($\Delta t_{\text{in}} = t_{\text{in}} - t_{\text{baseline}}$), and out-lap cold tyre warm-up performance ($\Delta t_{\text{out}} = t_{\text{out}} - t_{\text{baseline}}$), plus net total pit loss ($\Delta t_{\text{total\_pit}} = (t_{\text{in}} + t_{\text{out}}) - 2 \cdot t_{\text{baseline}}$) and sector-by-sector ($S_1, S_2, S_3$) warm-up deltas. Implemented `build_pit_loss_fig` in `src/charts/plotly.py`, rendering an interactive horizontal stacked bar chart with phase colouring (Amber for In-Lap Push, Cyan for Pit Lane Transit, Purple for Out-Lap Warm-up) and rich custom hover tooltips. Implemented `_render_pit_loss_section` in `src/ui/components.py` with 4 top KPI cards (*Fastest Pit Lane Transit*, *Best In-Lap Push Delta*, *Best Out-Lap Warm-up*, *Grid Median Pit Loss*), Head-to-Head sector warm-up breakdown cards, and a full-field classified efficiency leaderboard table with constructor badge highlights. Integrated into `app.py` directly following the Pit Strategy & Undercut Analysis section. Added 8 unit tests in `tests/test_pit_transit_loss.py` (95 total suite tests passing across 16 modules).
- **PR #169** / **Issue #152** (`feat: Intra-Team Teammate Battle & Qualifying Delta Matrix`): Added automated intra-team teammate comparison engine across all 10 constructors for Qualifying and Race sessions. Implemented `_build_teammate_battle_data` in `src/data/loader.py`, extracting driver pairings from `sess.results`, qualifying best lap deltas ($\Delta\text{s}$ and $\Delta\%$), sector-by-sector personal best splits (S1/S2/S3), sector dominance tallies, and clean-air median race pace (filtering in/out laps, SC/VSC periods, and >107% outliers). Implemented `build_teammate_matrix_fig` in `src/charts/plotly.py`, rendering a horizontal diverging bar chart coloured by constructor livery with a zero parity baseline and custom hovercards. Added `_render_teammate_battle_section` to `src/ui/components.py` with 4 top KPI cards (Closest battle, Largest delta, Grid median gap, Sector dominance leader), an interactive mode toggle (`Qualifying` vs `Race Pace`), and an Intra-Team Head-to-Head Classified Matrix table with sector badges and constructor badge highlights. Integrated into `app.py` after the Ideal Lap section. Added 8 unit tests in `tests/test_teammate_battle.py` (87 total suite tests passing across 15 modules).
- **PR #168** (`docs: synchronize README, AGENT.md, and DOCS.md documentation`): Comprehensive documentation and agentic guidelines audit synchronizing test suite counts (87 tests across 15 modules), active roadmap alignments, and Architecture Decision #37.
- **PR #167** / **Issue #151** (`feat: Fuel-Corrected Pure Tyre Degradation & Fuel Burn Decoupler`): Added mechanical tyre wear decoupling by removing race fuel burn mass gains (~0.3 kg/lap ≈ 0.035 s/lap) from lap times. Implemented `_build_fuel_decoupled_tyre_deg` in `src/data/loader.py`, calculating $t_{\text{corrected}} = t_{\text{lap}} - \alpha \cdot (\text{TotalLaps} - \text{LapNumber})$ (normalized to zero-fuel qualifying weight). Fits both linear OLS regression and degree-2 quadratic polynomial curves on decoupled pace to calculate True Degradation Rate ($\Delta\text{s/lap}$) and unmasked thermal cliff laps. Updated `build_tyre_deg_fig` in `src/charts/plotly.py` with dynamic fuel decoupling support, dual pace hover tooltips (True Pace, Raw Lap Time, Fuel Offset), and decoupled table statistics. Added `render_fuel_decoupled_deg_metrics` to `src/ui/components.py` (True Deg Rate, Raw Deg Rate, Fuel Effect, Fuel Masking Offset) and enhanced `render_tyre_crossover_matrix` with true vs raw rate indicators. In `app.py`, added interactive fuel decoupling toggle and sensitivity slider (0.010–0.070 s/lap). Added comprehensive automated test suite (8 unit tests in `tests/test_fuel_decoupled_tyre_deg.py`; 79 total suite tests passing across 14 modules at time of release; now 87 tests across 15 modules).
- **PR #166** / **Issue #150** (`feat: Speed Trap & Intermediate Velocity Radar Breakdown (ST, I1, I2, FL)`): Added grid-wide speed trap and intermediate micro-sector velocity analytics. Extracts maximum speeds at `SpeedST` (Speed Trap), `SpeedI1` (Sector 1 Intermediate), `SpeedI2` (Sector 2 Intermediate), and `SpeedFL` (Finish Line) from `sess.laps`. Detects DRS-assisted vs non-DRS speed trap entries to compute DRS aerodynamic boost delta ($\Delta \text{km/h}$). Maps constructors to official Power Unit manufacturers (`Ferrari`, `Mercedes`, `Red Bull Powertrains`, `Renault`) and aggregates top speeds. Renders a 4-axis polar radar chart (`build_speed_trap_radar_fig`), grouped constructor/engine benchmark bar charts (`build_speed_trap_bar_fig`), 5 top metric cards, and a classified Speed Trap Leaderboard table in `_render_speed_trap_section`. 7/7 unit tests pass in `tests/test_speed_trap.py` (71 total suite tests passing at time of release; now 87 tests across 15 modules).
- **PR #163** / **Issue #149** (`feat: Gear Shift Strategy & RPM Power Band Optimization`): Added powertrain dynamics and gear shift strategy telemetry analytics. Extracts engine RPM, gear selection (`nGear` / `Gear`), speed, and throttle application across lap distance to detect every individual upshift and downshift event. Detects tactical short-shifts (< 11,000 RPM under > 60% throttle) used for rear traction / tyre management and redline shifts (≥ 11,800 RPM), and computes distance-weighted gear usage distributions (% in gears 1 through 8). Renders a dual-subplot Plotly figure (`build_gear_shift_fig` for Engine RPM vs Track Distance with shift markers & horizontal gear distribution bar chart) and an interactive comparison section (`_render_gear_analysis_section`) with 4 metric cards (Total Shifts with upshift/downshift breakdown, Average RPM in operating band > 2000 RPM, Tactical Short-Shifts, and Mean Upshift RPM) and automated comparative driver advantage summaries. 6/6 unit tests pass in `tests/test_gear_shifts.py`.
- **PR #162** / **Issue #148** (`feat: Braking Efficiency & Trail-Braking Zone Analysis`): Added dedicated braking dynamics and trail-braking telemetry analytics. Slices corner telemetry around circuit apexes, calculating longitudinal Deceleration (G-force = $\Delta v / (\Delta t \cdot 9.81)$) with 3-point moving average smoothing. Automatically detects Initial Braking Distance (m before apex), Peak Deceleration (G), Trail-Brake Release Point (m to apex), Trail-Braking Zone Length, and Brake-to-Throttle Transition Time (ms). Renders a stacked 3-subplot Plotly figure (`build_braking_efficiency_fig` for Speed, Brake %, and Deceleration G) and interactive comparison section (`_render_braking_analysis_section`) with driver formatting and later-braking strategic advantage callouts. 6/6 unit tests pass in `tests/test_braking_analysis.py`.
- **PR #158** / **Issue #139** (`feat: High-Throughput Telemetry Data Exporter (Parquet & JSON)`): Added multi-format export support under the Telemetry section for Apache Parquet (`.parquet`) and structured JSON (`.json`) alongside CSV. Refactored telemetry export panel into `render_telemetry_export_panel` in `src/ui/components.py`, implemented `_build_export_telemetry_df`, `_build_export_parquet`, and `_build_export_json` in `src/data/loader.py`, added `pyarrow>=14.0.0` to requirements, and added full test suite (9 unit tests in `tests/test_telemetry_export.py`).
- **PR #147** / **Issue #138** (`feat: Interactive Telemetry Channel Toggle & Custom Trace Filtering`): Added dynamic channel selection multiselect in `app.py` under the Telemetry section, updated `build_chart` in `src/charts/matplotlib.py` to support dynamic channel subset filtering (`Speed`, `Throttle`, `Brake`, `RPM`, `Gear`, `DRS`) with proportional figure height scaling (`max(2.8, sum(h_ratios) * 1.05 + 0.5)`), restored missing `CHANNEL_CONFIG` and `mpatches` definitions, and added comprehensive pytest suite (9 new unit tests).
- **Commit `3741b0d`** (`fix: resolve NameError for hex_to_rgb in app.py`): Fixed a crash in the Ideal Lap vs Actual Lap leaderboard by adding the missing `hex_to_rgb` import in `app.py` after recent file refactoring.

- **PR #143** / **Issue #137** (`feat: Predictive Tyre Degradation & Thermal Crossover Matrix`): Enhanced `_build_tyre_deg_data` with quadratic polynomial regression, cliff lap estimation (pace +1.5 s threshold), remaining laps to cliff, and pit window (±3 laps). Updated `build_tyre_deg_fig` with quadratic thermal curve overlay and dotted cliff vline markers. Added `render_tyre_crossover_matrix` to `src/ui/components.py` with urgency colour-coding (🟢/🟡/🔴/✅). 13/13 new unit tests pass.


- **PR #141** / **Issue #136** (`feat: Driver Steering & DRS Telemetry Subplots in Corner Analysis`): Expanded `build_corner_fig` in `src/charts/plotly.py` into a 4-subplot layout adding Steering Angle (`Steering` in ° degrees) and DRS activation (`DRS` status) profiles alongside Racing Line and Speed. Updated `compute_stats` to extract `max_steering` and `drs_active`. Metric cards display Max Steering Angle and DRS Activated status.
- **PR #140** / **Issue #121** (`feat: Multi-Year Historical Lap Comparison`): Implemented `_build_multi_year_comparison` (500-pt distance grid interpolation, speed delta, continuous time delta), `build_multi_year_comparison_fig` (dual-subplot Plotly), and `_render_multi_year_comparison_section` (metric cards: Era Lap Time Delta, Top Speed ST, Min Apex Speed, Full Throttle %).
- **PR #135** / **Issue #120** (`feat: Track Temperature & Weather Impact Correlation`): Implemented `_build_weather_correlation_data` (timeseries weather merge via `pd.merge_asof`), `build_weather_correlation_fig` (dual-axis Plotly), and `_render_weather_correlation_section` (metric cards: Track Temp Range, Pace-Temp Correlation, Weather Condition, Rain Crossover).
- **PR #132** / **Issue #119** (`feat: Driver Consistency Index & Stint Pace Distribution`): Implemented `_build_consistency_analysis` (std dev, Consistency Score, Clean Air Pace, Traffic Deficit per stint), `build_stint_consistency_fig` (Plotly Violin/Boxplot), and `_render_consistency_section` (metric cards and stint breakdown table).
- **PR #127** / **Issue #123** (`docs: document code review artifact process in README and AGENT.md`): Updated `README.md` and `AGENT.md` to formalize the code review process by mandating the creation of a `code_review_issue_<number>.md` artifact.
- **PR #126** (`docs: update changelog for issues 116, 117, and 118`): Updated Section 18 of `DOCS.md` to properly document recent completed features in reverse chronological order.
- **PR #125** / **Issue #118** (`feat: Race Control Incident Timeline & Flag Overlays`): Parses `sess.race_control_messages` into a classified DataFrame (SC, VSC, Red, Yellow, Clear, Investigation). Overlays semi-transparent flag zone bands on both the Lap Time History and Gap to Leader Plotly charts. Adds a searchable, filterable **Race Control Feed** table section below the Gap chart.
- **Issue #117** (`feat: Pit Strategy Simulator`): Added automated strategic battle analysis pairing adjacent pit stops (±3 laps) between two drivers in compare mode, calculating pre/post pit gaps, and rendering a Plotly pit window gap chart with outcome metrics cards.
- **Issue #116** (`feat: Continuous Time Delta per Meter Chart`): Added a continuous time delta chart using `fastf1.utils.delta_time` below the speed delta chart in compare mode to visualise exact time gained/lost (in seconds) vs distance (meters).
- **PR #115** (`docs: update README user guide & DOCS manual for grid heatmaps feature`): Updated README.md and DOCS.md to reflect the grid heatmaps feature.
- **PR #114** / **Issue #85** (`feat: Multi-Driver Grid Analysis & Heatmaps`): Introduced multi-driver grid analysis matrix supporting `Sector Split Deltas`, `Lap-by-Lap Pace Heatmap`, and `Top Speed Matrix` across 3 to 20 drivers using custom interactive Plotly heatmaps.
- **PR #113** / **Issue #112** (`fix: Dark mode functionality & theme injection in app.py`): Invoked `inject_styles()` early in `app.py` on every render cycle to ensure dark/light mode state and constructor team themes are applied immediately.
- **PR #111** (`docs: update Section 18 changelog for Issue #109`): Updated Section 18 of `DOCS.md` with PR #110 / Issue #109 entry.
- **PR #110** / **Issue #109** (`fix: double period & session state reset on Session Loading Error`): Cleans up session state variables and formats exception error messages without trailing double periods (`servers..`) when session loading fails.
- **PR #108** / **Issue #107** (`docs: update issue list chronology in developer manual`): Updated Section 18 of `DOCS.md` to prepend PR #106 / Issue #105 and PR #104.
- **PR #106** / **Issue #105** (`docs: update README documentation for Live Timing Mode and troubleshooting fixes`): Updated `README.md` Troubleshooting section to document Real-Time Live Timing Mode and enforced British English spellings.
- **PR #104** (`docs: clarify GitHub ID sequence & list PRs/Issues chronologically`): Added explanatory note on GitHub's unified ID sequence and formatted Section 18 of `DOCS.md` in strict reverse-chronological order.
- **PR #103** / **Issue #102** (`docs: Add Solved Issues Changelog & Summary List to Documentation`): Added Section 18 to `DOCS.md` and anchor link in `README.md` logging all historical closed issues with 1-line explanations.
- **PR #101** / **Issue #100** (`fix: NameError _PATCH_STATUS is not defined in app.py`): Imported `_PATCH_STATUS` and `test_curl_cffi_request` into `app.py` to fix NameError in sidebar diagnostics.
- **PR #99** (`docs: expand user guide & developer manual for Live Timing Mode`): Expanded `README.md` How to Use section and `DOCS.md` testing documentation for Live Timing Mode.
- **PR #98** / **Issue #84** (`feat: Real-Time Live Timing Mode via FastF1 SignalR client`): Added background WebSocket stream recording via `SignalRClient`, `LiveTimingData` session parsing, broadcast status banner, and auto-refresh controls.
- **PR #97** (`docs: update manuals for pytest automated tests`): Updated `README.md`, `DOCS.md`, and `AGENT.md` guidelines to require running pytest before code commits.
- **PR #96** / **Issue #83** (`test: Introduce pytest automated testing suite for data wrangling`): Implemented a `pytest` unit test suite in `tests/` with mock fixtures and GitHub Actions CI workflow integration.
- **PR #95** (`docs: refine README guidelines for modular structure`): Updated contributing guidelines in `README.md` to reference `src/` package modules.
- **PR #94** (`docs: update documentation for issue 82 modular structure`): Synchronised `README.md`, `DOCS.md`, and `AGENT.md` for codebase modularisation.
- **PR #93** / **Issue #82** (`tech-debt: Refactor monolithic app.py into modular directory structure`): Modularised `app.py` into `src/data/loader.py`, `src/ui/styles.py`, `src/ui/components.py`, `src/charts/plotly.py`, and `src/charts/matplotlib.py`.
- **PR #91** / **Issue #81** (`feat: Tyre Degradation Modeling and Pace Drop-off`): Added OLS linear regression stint degradation scatter charts and pace drop-off summary tables.
- **PR #90** / **Issue #80** (`feat: Corner-by-Corner Analysis (Braking & Apex telemetry)`): Introduced interactive corner telemetry subplots mapping minimum speed, apex throttle, and braking points.
- **PR #89** / **Issue #78** (`feat: AWS-Style Mini-Sector Speed Dominance Map`): Divided track maps into 25 micro-sectors coloured by the fastest driver's pace dominance.
- **PR #88** / **Issue #76** (`docs: update all documentation files for recent features and footer sync`): Synchronised `README.md`, `DOCS.md`, and `AGENT.md` to cover latest telemetry features and footer rules.
- **PR #87** / **Issue #75** (`fix: sync bottom footer across all early exit states and pages`): Ensured `_render_footer()` is called across all error boundaries and early exit states.
- **PR #86** / **Issue #73** (`style: adjust telemetry graphs to fit mobile screens dynamically`): Removed static minimum width CSS bounds from Matplotlib images to enable responsive scaling on mobile viewports.
- **Issue #72** (`feat: add bottom footer with made proudly in great britain`): Added a styled footer displaying "Made proudly in Great Britain 🇬🇧" at the bottom of all pages.
- **Issue #68** (`chore: clean up unused helper functions and redundant code comments`): Removed dead code, unused helper variables, and consolidated compound colour definitions.
- **Issue #66** (`bug: driver name and abbreviation missing in official classification table`): Resolved driver name and team abbreviation lookup gaps in official session results.
- **Issue #64** (`feature: add number of pit stops to the official session classification table`): Added cumulative pit stop counts (`Stops`) to the session classification table.
- **Issue #60** (`feature: show driver's name alongside driver number in official classification table`): Formatted driver numbers into `ABR · Full Name` display labels in classification tables.
- **Issue #56** (`feature: add constructors championship standings table`): Integrated Ergast API constructor standings tables with team-colour accent highlighting.
- **Issue #55** (`feature: add drivers championship points column to official classification table`): Added cumulative Drivers' Championship points (`CH Points`) to session classification tables.
- **Issue #54** (`feature: set default selected driver to the race/session winner`): Automatically selected the session winner (or fastest flyer) as the default driver on page load.
- **Issue #53** (`feature: set default season and session to the most recent ones`): Automatically defaulted season, Grand Prix, and session selectors to the latest completed event.
- **Issue #49** (`Bug: Track map fails to display when telemetry/position data is missing`): Handled missing position telemetry gracefully without crashing track map renders.
- **Issue #48** (`Bug: UnhashableParamError on 'results_df' in _build_final_classification`): Cast `FastF1` custom DataFrame subclasses to standard `pd.DataFrame` to prevent `@st.cache_data` hashing errors.
- **Issue #46** (`Feature: Add a final classification leaderboard at the end of the session`): Rendered complete official session standings tables covering Race, Sprint, Qualifying, and Practice.
- **Issue #44** (`bug: side navigation is not perfectly hidden in mobile view`): Fixed CSS transform rules to allow the Streamlit sidebar to collapse completely on mobile viewports.
- **Issue #42** (`bug: FastF1 live timing stream is not supported for active sessions`): Added live timing CDN data stream fallback handling.
- **Issue #40** (`bug: graphs fail to load due to requests_cache AttributeError`): Added `MockRaw` transport wrappers to fix `requests_cache` SQLite serialization during proxy requests.
- **Issue #38** (`style: optimize mobile responsive layout for vertical screens`): Applied responsive CSS styles and media queries for vertical mobile viewports.
- **Issue #36** (`bug: FastF1 data loading fails due to CloudFront 403 blocks`): Implemented `curl_cffi` TLS impersonation to bypass CloudFront and Cloudflare anti-bot blocks on datacenter IPs.
- **Issue #33** (`fix: curl_cffi patch inactive on Streamlit Cloud due to IS_CLOUD detection failure`): Made the `curl_cffi` HTTPAdapter patch unconditional for all F1 domain requests.
- **Issue #30** (`fix: curl_cffi monkey-patch intercepts wrong requests layer`): Intercepted `requests.adapters.HTTPAdapter.send` at the lowest transport level so all FastF1 requests bypass bot blocks.
- **Issue #28** (`fix: UnhashableParamError on session_obj in _build_gap_data`): Replaced direct session object parameter passing with string session keys to fix cache hashing.
- **Issue #26** (`fix: resolve F1 Timing API Cloudflare block on Streamlit Cloud`): Added fallback user-agent headers and mirror URL rotation.
- **Issue #25** (`fix: bypass anti-bot filters on mirror by setting browser headers`): Injected Chrome 124 browser headers into outbound request sessions.
- **Issue #23** (`fix: override fastf1._api.base_url to point to livetiming mirror`): Added automatic fallback to FastF1 livetiming mirror endpoints.
- **Issue #21** (`fix: bypass Cloudflare bot-block on Streamlit Cloud`): Configured mirror URL fallback for live timing requests.
- **Issue #19** (`fix: implement progressive fallback loading inside load_session`): Added multi-stage fallback attempts (full → no-messages → no-weather → laps-only) in `load_session`.
- **Issue #17** (`fix: auto-clear cache when FastF1 session load raises data not loaded yet`): Implemented automatic local cache clearing when loading an incomplete or corrupt session.
- **Issue #15** (`Session Data Unavailable: FastF1 could not load lap data`): Added user-friendly error banners and automatic cache reset buttons.
- **Issue #13** (`feat: dynamically populate session selection dropdown based on event schedule`): Dynamically populated session dropdowns (FP, Quali, Sprint, Race) based on official event schedules.
- **Issue #11** (`Improve mobile and vertical phone layout compatibility`): Added mobile viewport meta tags and responsive container styling.
- **Issue #10** (`fix(pwa): Replace blob URL manifest with proper installable PWA manifest`): Embedded base64 PNG icons and W3C Web Manifest for installable PWA support.
- **Issue #9** (`Fuel-corrected qualifying sim`): Built the fuel-adjusted pace calculation model and simulated qualifying leaderboard.
- **Issue #8** (`Multi-session comparison`): Added Session 2 selector and head-to-head comparison mode.
- **Issue #6** (`Driver Input Track Map`): Created driver pedal telemetry map tabs (Throttle, Brake, Gear).
- **Issue #4** (`Sector Mini-map Colouring`): Added track map speed heatmap rendering.
- **Issue #1** (`Adding historical team colours`): Configured historical constructor team colours from 2018 to present.




---

## 19. Multi-Driver Grid Analysis & Heatmaps Architecture

The **Multi-Driver Grid Analysis & Heatmaps** module (`src/data/loader.py`, `src/charts/plotly.py`, `src/ui/components.py`) expands driver comparison from 1v1 to full grid-wide matrix analysis.

### Data Layer (`_build_grid_heatmap_data`)
- **Cached Builder**: Annotated with `@st.cache_data(show_spinner=False, ttl=3600)` to ensure fast rerenders.
- **Data Structuring**:
  - `Sector Split Deltas`: Calculates `Sector 1`, `Sector 2`, `Sector 3`, `Theoretical Best`, and `Actual Best` for selected drivers, returning delta matrices (+seconds) relative to the overall grid-best split times.
  - `Lap-by-Lap Pace Heatmap`: Computes a `Drivers × Laps` matrix calculating pace deltas relative to the fastest lap time of each lap.
  - `Top Speed Matrix`: Extracts maximum speeds for `SpeedST`, `SpeedI1`, `SpeedI2`, and `SpeedFL` across drivers, returning speed deficits (km/h) relative to the top speed.

### Visualisation Layer (`build_grid_heatmap_fig`)
- **Plotly Heatmap**: Renders `go.Heatmap` with high-contrast broadcast color scales (`#00E676` green for 0.0s / top speed, scaling to `#FF5252` red for deficits).
- **Interactive Tooltips**: Formats `customdata` values to show absolute times alongside relative deltas.
- **Responsive Layout**: Dynamically computes figure height based on driver selection count (`max(420, len(drivers) * 32 + 100)`).



## 20. Post-Race Debrief Exporter (PDF)

The **Post-Race Debrief Exporter** (`src/ui/components.py`, `app.py`) enables the automated generation of printable broadcast-style reports.

### Architecture Overview
- **Chart Collection (`_export_figs`)**: Key Plotly figures (Lap Time History, Tyre Stints, Gap to Leader, Position History) are saved to an `_export_figs` dictionary within `app.py` after being rendered. Lap Time History is stored after the optional battle shading (#213), so the PDF shows battle windows when **Mark battles** is ticked.
- **Image Conversion (`kaleido`)**: In the `_build_pdf_report` function, each captured Plotly figure is rasterized into a high-resolution PNG using the `fig.to_image()` method powered by the `kaleido` engine.
- **PDF Generation (`fpdf2`)**: The `FPDF` class is used to compile these static PNGs into a paginated document layout, featuring custom title headers and automatic page breaking.
- **User Interface**: `render_export_section` surfaces a Streamlit `st.download_button` in the sidebar allowing the user to seamlessly generate and download the report client-side.


## 21. Driver Consistency Index & Stint Pace Distribution Architecture

The **Driver Consistency Index & Stint Pace Distribution** module (`src/data/loader.py`, `src/charts/plotly.py`, `src/ui/components.py`, `app.py`) evaluates lap time variance per stint to measure race pace consistency and visualises pace distributions.

### Data Layer (`_build_consistency_analysis`)
- **Filtering**: Excludes in-laps (`PitInTime`), out-laps (`PitOutTime`), inaccurate laps (`IsAccurate == False`), safety car / red flag periods (`TrackStatus` containing `"4|5|6|7"`), and extreme pace outliers (> 1.20x median).
- **Metric Computation**:
  - `Overall Std Dev`: Standard deviation of lap times across clean flyer laps in seconds.
  - `Consistency Index`: 0–100% normalized score calculated as `max(0, min(100, 100 - std * 30))`.
  - `Clean Air vs. Traffic Deficit`: Categorizes laps based on track position and time gap (gap <= 1.5s = traffic). Calculates median clean air pace vs traffic pace to evaluate seconds lost per lap in traffic.

### Visualisation Layer (`build_stint_consistency_fig`)
- **Plotly Violin & Boxplot**: Renders `go.Violin` per stint with `box_visible=True`, `meanline_visible=True`, and `points="all"` jittered lap data points.
- **Custom Color Coding**: Matched to constructor team colors (`driver_color_map`).

### UI Layer (`_render_consistency_section`)
- **Metric Cards**: Renders 4 high-level stat cards per selected driver (*Consistency Index*, *Lap Time Std Dev*, *Clean Air Pace*, *Traffic Deficit*).
- **Stint Breakdown Table**: Displays structured table summarizing Stint #, Compound, Valid Laps count, Median Pace, Std Dev (±s), and Stint Consistency Score.


## 22. Track Temperature & Weather Impact Correlation Architecture

The **Track Temperature & Weather Impact Correlation** module (`src/data/loader.py`, `src/charts/plotly.py`, `src/ui/components.py`, `app.py`) evaluates track and air temperature shifts, rainfall intensity, and weather transitions against driver lap times.

### Data Layer (`_build_weather_correlation_data`)
- **Timeseries Weather Merging**: Uses `pd.merge_asof` on lap completion timestamps (`Time`) to align `_session_obj.weather_data` (`TrackTemp`, `AirTemp`, `Rainfall`, `Humidity`, `WindSpeed`) with each driver's lap record.
- **Statistical Analytics**:
  - `Track Temp Range`: Minimum, maximum, and average track temperature (°C) across the session.
  - `Rain Crossover Laps`: Detects exact lap numbers where compound usage transitions between Slicks (Soft, Medium, Hard) and Wet Tyres (Intermediate, Wet).
  - `Pace-Temp Correlation`: Pearson correlation coefficient ($r$) between `TrackTemp` (°C) and lap time (s) across clean flyer laps.

### Visualisation Layer (`build_weather_correlation_fig`)
- **Plotly Dual-Axis Layout**:
  - Primary Y-axis (left): Driver lap time traces (colored by constructor team color).
  - Secondary Y-axis (right): Track temperature curve (°C) rendered with a filled area gradient.
- **Annotations & Shading**:
  - Shaded vertical bands (`rgba(0,191,255,0.12)`) highlighting rainfall laps.
  - Dashed vertical lines with annotations indicating Slick ↔ Wet crossover lap numbers.

### UI Layer (`_render_weather_correlation_section`)
- **Top Metric Cards**: Renders 4 high-level cards (*Track Temp Range*, *Pace-Temp Correlation*, *Weather Condition*, *Rain Crossover*).
- **Interactive Chart**: Displays the dual-axis Plotly figure.


## 23. Multi-Year Historical Lap Comparison Architecture

The **Multi-Year Historical Lap Comparison** module (`src/data/loader.py`, `src/charts/plotly.py`, `src/ui/components.py`, `app.py`) enables multi-season telemetry comparisons across different technical regulation eras.

### Data Layer (`_build_multi_year_comparison`)
- **Distance-Grid Alignment**: Interpolates speed, time, throttle, and distance arrays onto a unified distance grid (`np.linspace(0, max_dist, 500)`).
- **Metric Computation**:
  - `Era Lap Time Delta`: Computes exact lap time difference (s) between eras.
  - `Top Speed & Apex Speed`: Extracts maximum straight-line speed and minimum cornering speed per era.
  - `Full Throttle Ratio`: Calculates percentage of track distance driven at 100% throttle.
  - `Continuous Time Delta`: Integrates speed delta array over distance to compute time gained or lost per meter.

### Visualisation Layer (`build_multi_year_comparison_fig`)
- **Dual-Subplot Layout**:
  - Subplot 1 (top): Speed telemetry profile overlays (km/h) for Era 1 (solid line) vs Era 2 (dashed line).
  - Subplot 2 (bottom): Continuous time delta trace (Δ seconds) with filled area styling.

### UI Layer (`_render_multi_year_comparison_section`)
- **Metric Cards**: Displays 4 stat cards (*Era Lap Time Delta*, *Top Speed*, *Min Apex Speed*, *Full Throttle %*).
- **Chart Render**: Renders the Plotly dual-subplot figure.

---

## 24. Corner Analysis — Steering & DRS Telemetry Subplots Architecture

The **Corner-by-Corner Analysis** module (`src/charts/plotly.py` → `build_corner_fig`, `src/ui/components.py` → `render_maps_block`, `compute_stats`) was expanded from a 2-subplot layout (Racing Line, Speed) to a full **4-subplot telemetry layout** adding Steering Angle and DRS activation traces.

### Data Layer (`compute_stats` + `get_telemetry_cached`)
- **Telemetry Slice**: Telemetry is sliced to a distance window `[apex_distance − 200, apex_distance + 100]` around the detected corner apex.
- **Steering Angle**: `tel["Steering"]` is coerced with `pd.to_numeric(..., errors="coerce")` and the absolute max is extracted as `max_steering` (°).
- **DRS Status**: `tel["DRS"]` is coerced with `pd.to_numeric(..., errors="coerce")`; DRS is considered **active** if any sample in the corner window records a DRS value ≥ 10.
- **Existing Metrics**: Apex Speed (min Speed in window), Braking Point (first frame with `Brake > 0`, falling back to max deceleration `ds < −1`).

### Visualisation Layer (`build_corner_fig`)
Utilises `plotly.subplots.make_subplots` with 4 rows and `row_heights=[0.35, 0.28, 0.22, 0.15]`:

| Row | Subplot | Content |
|---|---|---|
| 1 | Racing Line | X/Y coordinate scatter with star marker for apex, cross marker for braking point |
| 2 | Speed Profile | Speed (km/h) vs Distance relative to apex (m) |
| 3 | Steering Angle | Steering (°) vs Distance relative to apex (m) — absolute value displayed for clarity |
| 4 | DRS Status | DRS activation bar/line vs Distance — 0 = inactive, 1 = active |

- All distance arrays are shifted so that `d = 0` aligns to the apex point.
- Missing or all-NaN Steering/DRS columns are handled gracefully — subplots display "No data" annotations rather than crashing.

### UI Layer (`render_maps_block`)
- **Metrics Row**: Four metric cards displayed side-by-side: *Apex Speed*, *Braking Point*, *Max Steering (°)*, *DRS Activated*.
- **DRS Card**: Rendered as `"✅ Yes"` or `"❌ No"` based on the boolean `drs_active` flag from `compute_stats`.

### Robustness Notes
- **Type Safety**: Both `Steering` and `DRS` FastF1 channels can be returned as strings or mixed types; `pd.to_numeric(..., errors="coerce")` is mandatory before any numeric operation.
- **Graceful Fallback**: If `Steering` or `DRS` is unavailable (fully NaN), subplots render a centered annotation: `"No steering / DRS data available for this corner window."`.


---

## 25. Predictive Tyre Degradation & Thermal Crossover Matrix Architecture

The **Predictive Tyre Degradation & Thermal Crossover Matrix** module extends the existing OLS-based tyre degradation section with a non-linear thermal model that estimates when a tyre compound will reach a critical pace drop-off, enabling pit strategy window recommendations.

### Data Layer (`_build_tyre_deg_data` — `src/data/loader.py`)

**Existing behaviour (preserved):** Filters laps by `IsAccurate == True`, excludes TrackStatus `4/5/6/7`, and groups by `(Stint, Compound)` requiring ≥ 4 laps.

**New behaviour:**

| Step | Logic |
|---|---|
| **Linear regression** | `np.polyfit(x_vals, y_vals, 1)` → `slope`, `intercept`. Identical to previous behaviour; now stored as `slope` and `base_pace` keys. |
| **Quadratic regression** | `np.polyfit(x_vals, y_vals, 2)` → `(a, b, c)` only when stint has ≥ 5 laps. Stored as `quad_coeffs`. |
| **Cliff lap (quadratic)** | Solves `a·x² + b·x + (c − cliff_target) = 0` where `cliff_target = quad_base + 1.5`. Takes the larger root. Guards: `a > 1e-9`, `discriminant >= 0`, `x_cliff > x_vals.min()`. |
| **Cliff lap (linear fallback)** | When quadratic unavailable, solves `x_cliff = (base_pace + 1.5 − intercept) / slope`. Guard: `slope > 1e-6`. |
| **Remaining laps** | `max(cliff_lap − last_tyre_life, 0)` |
| **Pit window** | `[max(cliff_lap − 3, 1), cliff_lap + 3]` |

**New dict keys per stint:**
```python
{
    "slope": float,           # linear degradation rate (s/lap)
    "base_pace": float,       # linear intercept (base pace s)
    "quad_coeffs": tuple | None,  # (a, b, c) or None
    "last_tyre_life": int,    # last observed TyreLife
    "cliff_lap": int | None,  # predicted TyreLife cliff lap
    "remaining_laps": int | None,
    "pit_window_low": int | None,
    "pit_window_high": int | None,
    "cliff_threshold_s": float,  # always 1.5
}
```

### Visualisation Layer (`build_tyre_deg_fig` — `src/charts/plotly.py`)

| Addition | Description |
|---|---|
| Linear trendline extension | Extended 5 laps beyond `x_vals.max()` to show extrapolated trend |
| Quadratic thermal curve | `np.polyval([a, b, c], x_quad)` extending 8 laps beyond data; drawn at 55% opacity with team colour |
| Cliff vline | `fig.add_vline(x=cliff_lap, line_dash="dot", ...)` with `"⚠ Cliff ~Lap N"` annotation per stint |
| `table_rows` extended | New fields `cliff_lap`, `remaining_laps`, `pit_window_low`, `pit_window_high`, `last_tyre_life` included |

### UI Layer (`render_tyre_crossover_matrix` — `src/ui/components.py`)

Rendered immediately after the Degradation Rates Summary table. Columns:
- **Driver** (team colour) · **Stint** · **Compound** (coloured dot) · **Deg Rate** · **Model** (Quadratic/Linear) · **Cliff Lap (TyreLife)** · **Remaining** · **Pit Window** · **Status**

**Urgency logic (`_urgency`):**

| `remaining_laps` | Badge | Row tint |
|---|---|---|
| `None` | — | transparent |
| `<= 0` | ✅ Past Cliff | subtle white |
| `<= 3` | 🔴 Critical | red tint |
| `<= 8` | 🟡 Soon | amber tint |
| `> 8` | 🟢 Safe | green tint |

Early return with info message if no cliff estimates are available (insufficient laps or flat slope).

### Robustness Notes
- `try/except Exception` wraps the entire quadratic block; failures fall through to linear fallback.
- `try/except Exception: return None` at the outer function level prevents app crashes on any unexpected data shape.
- All new `table_rows` fields accessed with `.get()` in the figure builder for backward compatibility.


---

## 26. Interactive Telemetry Channel Toggle & Custom Trace Filtering Architecture

The **Interactive Telemetry Channel Toggle & Custom Trace Filtering** module enhances the static 6-channel telemetry view by allowing users to dynamically select, filter, and reorder specific telemetry channels on the fly via a Streamlit multiselect widget.

### Configuration Layer (`AVAILABLE_CHANNELS` & `CHANNEL_CONFIG` — `src/charts/matplotlib.py`)
- Defines the canonical configuration for all possible telemetry channels.
- `AVAILABLE_CHANNELS`: Ordered list of keys `["Speed", "Throttle", "Brake", "RPM", "Gear", "DRS"]`.
- `CHANNEL_CONFIG`: Dictionary mapping each channel to a tuple containing `(Label, DataFrame Column, Y-Axis Label, Height Ratio, Special Flag)`.

### Visualisation Layer (`build_chart` — `src/charts/matplotlib.py`)
- Accepts a `selected_channels` list (defaults to `AVAILABLE_CHANNELS`).
- Filters `CHANNEL_CONFIG` based on user selection.
- **Dynamic Layout Scaling**: Calculates the optimal figure height using `max(2.8, sum(h_ratios) * 1.05 + 0.5)` to ensure that charts don't compress vertically when multiple traces are disabled, maintaining aspect ratios for remaining traces.
- Renders `matplotlib` subplots dynamically using `GridSpec` with calculated `height_ratios`.
- Hides X-axis labels on all subplots except the bottom-most active trace.
- Fails safely (returns `None`) if `selected_channels` is empty or all selections are invalid.

### UI Layer (`app.py`)
- Uses `st.multiselect` in the Telemetry section, allowing users to toggle and reorder channels.
- Passes the selected list to `build_chart`.

### Robustness Notes
- Invalid channel selections in the array are ignored gracefully.
- Maintains the legacy method signature for backward compatibility, automatically falling back to rendering all 6 channels if `selected_channels` is omitted.

---

## 27. High-Throughput Multi-Format Telemetry Exporter Architecture

The **High-Throughput Multi-Format Telemetry Exporter** module allows engineers and data scientists to export lap-level high-frequency telemetry across three industry-standard formats: **CSV**, **Apache Parquet (`.parquet`)**, and **structured JSON (`.json`)**.

### Data Transformation Layer (`_build_export_telemetry_df` — `src/data/loader.py`)
- Takes raw lap telemetry (`tel_df`), the lap metadata object (`lap_obj`), and the driver code string (`driver_code`).
- Injects contextual metadata columns to provide self-contained datasets:
  - `Driver`: Three-letter driver abbreviation (e.g. `"VER"`, `"NOR"`).
  - `LapNumber`: Integer lap number.
  - `LapTime`: Timedelta string formatted as `M:SS.mmm`.
  - `Compound`: Tyre compound name (e.g. `"SOFT"`, `"MEDIUM"`).
  - `Sector1Time_s`, `Sector2Time_s`, `Sector3Time_s`: Floating-point duration of each sector in seconds (3 decimal places).
- Column Normalization: Renames FastF1 internal `"nGear"` to canonical `"Gear"`.
- Drops index columns to produce clean, export-ready tabular DataFrames.

### Serialization Engines (`src/data/loader.py`)
- **CSV Exporter (`_build_export_csv`)**: Formats floating-point numerical columns, formats timestamps, and writes UTF-8 encoded text buffers.
- **Apache Parquet Exporter (`_build_export_parquet`)**: Utilizes `pyarrow` (`pyarrow.Table.from_pandas`) to serialize DataFrames into high-efficiency columnar binary buffers. Supports compressed columnar scans and rapid ingestion into DuckDB, Polars, and pandas. Falls back safely to empty bytes if `pyarrow` is unavailable or data is corrupted.
- **JSON Exporter (`_build_export_json`)**: Serializes DataFrames using `records` orientation with ISO-8601 timedelta/datetime serialization for REST APIs and browser visualization engines.

### UI Layer (`render_telemetry_export_panel` — `src/ui/components.py`)
- Renders as an expandable container (`st.expander("📥 Export Telemetry Data")`) located directly below the Matplotlib telemetry charts.
- Provides a dynamic format selector widget (`st.radio` with options `"CSV"`, `"Parquet (.parquet)"`, `"JSON (.json)"`).
- Renders primary and secondary driver download buttons with dynamic MIME types (`text/csv`, `application/octet-stream`, `application/json`) and standardized filenames:
  `{year}_{gp}_{session}_{driver}_lap_{lap_num}.{ext}`.

---

## 28. Braking Efficiency & Trail-Braking Zone Analysis Architecture

The **Braking Efficiency & Trail-Braking Zone Analysis** module analyzes longitudinal deceleration physics and driver corner-entry technique around circuit turn apexes.

### Mathematical & Physical Model (`_calculate_braking_metrics` — `src/data/loader.py`)
- Circuit Geometry Alignment: Queries `session.get_circuit_info().corners` to locate precise apex coordinates ($d_{\text{apex}}$).
- Window Slicing: Telemetry is sliced in an entry window $[d_{\text{apex}} - 350\text{ m}, d_{\text{apex}} + 100\text{ m}]$.
- Longitudinal Deceleration Physics:
  $$\Delta v = (v_i - v_{i-1}) \cdot \frac{1000}{3600}\text{ (m/s)}$$
  $$\Delta t = t_i - t_{i-1}\text{ (seconds)}$$
  $$a_{\text{long}} = \frac{\Delta v}{\Delta t}\text{ (m/s}^2)$$
  $$\text{Decel } (G) = \frac{a_{\text{long}}}{9.81}$$
- Smoothing: Deceleration values are smoothed using a 3-point rolling moving average to suppress sensor quantization spikes.
- Extracted Corner Metrics:
  - **Initial Braking Distance (`initial_brake_dist`)**: Distance (meters before apex) where brake application first exceeds 5%.
  - **Peak Deceleration (`peak_decel`)**: Maximum longitudinal deceleration experienced during corner entry ($G$-force).
  - **Trail-Brake Release Point (`trail_brake_release`)**: Distance to apex where brake pressure drops below 5% after initial peak.
  - **Trail-Braking Distance (`trail_brake_dist`)**: Spatial length of the modulated brake release zone.
  - **Brake-to-Throttle Transition Time (`brake_to_throttle_ms`)**: Latency (milliseconds) between brake release and initial throttle application ($>5\%$).

### Visualisation Layer (`build_braking_efficiency_fig` — `src/charts/plotly.py`)
- Stacked 3-row Plotly subplots sharing the X-axis (Distance to Apex in meters, ranging from $-350\text{ m}$ to $+100\text{ m}$):
  1. **Speed Profile (km/h)**: Entry deceleration, minimum apex speed, and exit acceleration.
  2. **Brake Pressure (%)**: Initial hit and trail-braking pressure decay curve.
  3. **Deceleration ($G$)**: Continuous longitudinal $G$-force curve.
- Vertical dashed reference line at apex ($x = 0\text{ m}$) and scatter markers at detected initial braking points.

### UI Layer (`_render_braking_analysis_section` — `src/ui/components.py`)
- Corner selectbox dynamically populated from `corners["Number"]` and `corners["Letter"]`.
- 4 high-density metric cards displaying Initial Braking, Peak Deceleration, Trail-Brake Release, and Brake ➔ Throttle Transition.
- Automated later-braking advantage callout banner: calculates $\Delta d_{\text{brake}}$ between drivers and announces who braked later into the turn.

---

## 29. Gear Shift Strategy & RPM Power Band Optimization Architecture

The **Gear Shift Strategy & RPM Power Band Optimization** module provides powertrain and transmission telemetry analysis for individual laps and head-to-head driver comparisons.

### Computational Layer (`_calculate_gear_shift_metrics` — `src/data/loader.py`)
- Accepts a lap telemetry DataFrame (`tel_df`). Supports both `"nGear"` and `"Gear"` channels dynamically.
- Drops invalid or missing RPM and Distance records.
- Computes average RPM across the internal combustion engine (ICE) active operating band (`RPM > 2000`) and peak RPM.
- Calculates distance-weighted gear usage distribution (% of lap distance spent in Gears 1 through 8) using forward distance deltas (`Dist_Delta = Distance.diff().fillna(0).clip(lower=0)`).
- Identifies shift points via non-zero diffs in `Gear`. For each shift event:
  - Records track `Distance`, `Speed`, pre-shift `RPM`, post-shift `RPM_Post`, `from_gear`, `to_gear`, and shift `type` (`upshift` or `downshift`).
  - Flags tactical **Short-Shifts**: defined as upshifts where `RPM < 11,000`, `Throttle > 60%`, and `from_gear >= 2`. These signify intentional early upshifts out of traction-limited low/medium-speed corners to mitigate wheelspin and preserve rear tyres.
  - Flags **Redline Shifts**: defined as upshifts where pre-shift `RPM >= 11,800`, representing maximum power-band extraction.
  - Computes `upshift_rpm_mean` across all upshifts.
- Returns a structured dictionary containing all scalar metrics, gear distributions, and the shift events DataFrame (`shifts_df`).

### Visualisation Layer (`build_gear_shift_fig` — `src/charts/plotly.py`)
- Constructs a 2-row stacked Plotly figure:
  1. **Engine RPM Operating Curve & Shift Points**: Continuous RPM trace vs track distance (m). Includes circular markers for normal upshifts and distinct gold diamond markers (`#ffd700`) for tactical short-shifts, complete with hover tooltips detailing gear transitions (e.g. `2 ➔ 3`) and pre-shift RPM.
  2. **Gear Usage Distribution (% of Lap Distance)**: Grouped horizontal bar chart showing the percentage of lap distance spent in Gears 1 through 8, colour-coded by driver/team colours.
- Fully formats driver names using `fmt_func1` and `fmt_func2` per AGENT.md guidelines.

### UI Layer (`_render_gear_analysis_section` — `src/ui/components.py`)
- Renders 4 high-density metric cards:
  - **Total Shifts**: Total count with `(N↑ / M↓)` breakdown.
  - **Average Engine RPM**: Mean RPM in active operating range.
  - **Tactical Short-Shifts**: Count of early traction upshifts.
  - **Mean Upshift RPM**: Average RPM at upshift execution.
- Generates an automated comparative summary banner comparing short-shift counts and average RPM between drivers.
- Renders the interactive 2-row Plotly figure via `st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})`.

---

## 30. Speed Trap & Intermediate Velocity Radar Breakdown Architecture

The **Speed Trap & Intermediate Velocity Radar Breakdown** module provides grid-wide maximum velocity tracking and aerodynamic efficiency benchmarking using official timing sensors.

### Computational Layer (`_calculate_speed_trap_metrics` — `src/data/loader.py`)
- Ingests `laps_df` for the current session.
- Extracts official speed trap channels:
  - `SpeedST`: Dedicated circuit speed trap.
  - `SpeedI1`: Intermediate 1 sector timing split.
  - `SpeedI2`: Intermediate 2 sector timing split.
  - `SpeedFL`: Start/Finish line timing split.
- Determines the overall maximum speed (`OverallMax`) across all available sensor channels per driver.
- Calculates the **DRS Aerodynamic Efficiency Delta**:
  - Compares driver speed trap records with DRS open (`DRS in [10, 12, 14]` or `True`) vs DRS closed (`DRS in [0, 1, 8]` or `False`).
  - Evaluates the speed gain ($\Delta \text{km/h}$) directly attributable to drag reduction.
- Power Unit Mapping:
  - Maps constructors to official engine/power unit manufacturers (`Ferrari`, `Mercedes`, `Red Bull Powertrains`, `Renault`).
  - Aggregates maximum and mean velocities across constructor teams and engine suppliers.
- Returns structured leader benchmarks, driver rankings DataFrame, constructor metrics, and power unit hierarchies.

### Visualisation Layer (`src/charts/plotly.py`)
- **Velocity Radar Profile (`build_speed_trap_radar_fig`)**:
  - Constructs a 4-axis polar radar chart across `Speed Trap (ST)`, `Intermediate 1 (I1)`, `Intermediate 2 (I2)`, and `Finish Line (FL)`.
  - Overlays selected drivers in their team colours with filled area transparencies.
  - Includes a dashed reference polygon marking the session-wide grid maximum (`Grid Max`) across all four sensors.
  - Formats driver labels using `fmt_func`.
- **Constructor & Power Unit Benchmarks (`build_speed_trap_bar_fig`)**:
  - Constructs grouped horizontal/vertical bar charts benchmarking velocities across constructors or power unit manufacturers.
  - Supports dynamic toggling between `Max` (peak velocity) and `Mean` (average trap speed).

### UI Layer (`_render_speed_trap_section` — `src/ui/components.py`)
- Displays 5 high-level metric cards:
  - `Speed Trap (ST)` leader.
  - `Intermediate 1 (I1)` leader.
  - `Intermediate 2 (I2)` leader.
  - `Finish Line (FL)` leader.
  - `Max DRS Delta` (or `Top Power Unit` / `Overall Top Speed`).
- Tabbed interactive container:
  - **Tab 1: 🎯 Velocity Radar Profile**: Interactive polar radar with an expander allowing users to overlay any additional drivers from the grid.
  - **Tab 2: 📊 Constructor & Power Unit Hierarchy**: Grouped benchmark bar charts with interactive radio selectors for grouping (`Constructor` vs `Power Unit`) and metric (`Max` vs `Mean`).
- **Classified Speed Trap Leaderboard Table**:
  - Renders a ranked table with `Pos`, `Driver`, `Team`, `Power Unit`, `Speed Trap (ST)`, `Intermediate 1 (I1)`, `Intermediate 2 (I2)`, `Finish Line (FL)`, `Max Speed`, and `DRS Boost Delta`.
  - Highlights selected primary and comparison drivers in team colours.


## 31. Fuel-Corrected Pure Tyre Degradation & Fuel Burn Decoupler Architecture

The **Fuel-Corrected Pure Tyre Degradation & Fuel Burn Decoupler** module (`src/data/loader.py`, `src/charts/plotly.py`, `src/ui/components.py`, `app.py`) isolates true mechanical tyre degradation from the artificial lap time gains caused by fuel burn-off.

### Mathematical Formulation
As a Formula 1 car consumes fuel during a Grand Prix (~0.3 kg burned per lap), the vehicle's mass drops continuously, producing an acceleration effect of approximately $\alpha \approx 0.030\text{--}0.040\text{ s/lap}$. On durable compounds (e.g. Hard), this natural mass gain often masks tyre wear completely, resulting in flat or negative regression slopes on timing screens.

To decouple this effect, each clean flyer lap is normalized to zero-fuel reference weight:
$$t_{\text{corrected}} = t_{\text{lap}} - \alpha \cdot (\text{TotalLaps} - \text{LapNumber})$$

Taking the first derivative with respect to lap number yields:
$$\text{Slope}_{\text{true}} = \text{Slope}_{\text{raw}} + \alpha$$

### Data Layer (`_build_fuel_decoupled_tyre_deg` — `src/data/loader.py`)
- **Filtering**: Filters for valid flyer laps (`IsAccurate == True`), excluding in-laps, out-laps, and safety car/VSC periods (`TrackStatus` containing `"4|5|6|7"`).
- **Dual Regression Modeling**:
  - `Raw Linear OLS`: Computes observed timing-screen slope (`raw_slope`).
  - `Fuel-Corrected Linear OLS`: Computes decoupled mechanical wear rate (`fuel_corrected_slope` / `true_deg_rate`).
  - `Quadratic Polynomial Fit`: Fits $a x^2 + b x + c$ on decoupled pace to model thermal cliff degradation without fuel masking.
  - `Cliff Lap Estimation`: Evaluates the tyre age at which pace degrades by $\ge 1.5\text{ s}$ above fresh-tyre baseline pace.

### Visualisation Layer (`build_tyre_deg_fig` — `src/charts/plotly.py`)
- Supports dynamic toggling between Raw Lap Times and Fuel-Corrected Pure Tyre Wear (`show_fuel_corrected`).
- Renders fuel-corrected scatter points, linear trendlines, and quadratic thermal degradation curves.
- Multi-dimensional hover tooltips display:
  - True Pace (Fuel Decoupled)
  - Raw Lap Time
  - True Deg Rate ($\Delta$ s/lap)
  - Raw Timing Deg Rate ($\Delta$ s/lap)
  - Fuel Burn Offset ($-0.035\text{ s/lap}$)
- Dynamically updates Y-axis title based on active mode (`"Fuel-Corrected Pace (s) [0-Fuel Ref]"` vs `"Lap Time (Seconds)"`).

### UI Layer (`render_fuel_decoupled_deg_metrics`, `render_tyre_crossover_matrix` — `src/ui/components.py`)
- **Metric Cards**:
  - `🏎️ True Tyre Deg Rate`: Mean fuel-corrected pace loss per lap.
  - `⏱️ Timing Screen (Raw) Deg`: Apparent pace slope.
  - `⛽ Fuel Burn Effect`: Rate of pace gain from fuel mass reduction.
  - `🎭 Fuel Masking Offset`: Amount of tyre degradation hidden by fuel mass burn.
  - In head-to-head compare mode, displays comparative driver cards and net tyre wear advantage callouts.
- **Enhanced Tables**:
  - Degradation summary table displays True Deg Rate with Raw timing values in subtext.
  - Crossover Prediction Matrix reflects true thermal cliff lap numbers and pit window recommendations.

---

## 32. Intra-Team Teammate Battle & Qualifying Delta Matrix Architecture

The **Intra-Team Teammate Battle & Qualifying Delta Matrix** module (`src/data/loader.py`, `src/charts/plotly.py`, `src/ui/components.py`, `app.py`) provides an automated head-to-head comparison engine across all Formula 1 constructors for Qualifying and Race sessions.

### Mathematical Formulation & Analytics

1. **Intra-Team Driver Pairing**:
   - Drivers are grouped by constructor (`TeamName` or fallback mapping) from official session classification (`sess_obj.results`) or session laps (`laps_df`).
   - If a constructor fields more than 2 drivers (e.g. reserve driver FP1 substitutions), drivers are ordered by total laps completed or classified finishing position to select the primary pair. Teams with only 1 driver are preserved with informative single-driver status.

2. **Qualifying Delta**:
   - For drivers $A$ and $B$ with best qualifying lap times $t_A$ and $t_B$ (where $t_A \le t_B$):
     $$\Delta t = t_B - t_A \quad (\text{seconds})$$
     $$\Delta\% = \left(\frac{t_B - t_A}{t_A}\right) \times 100 \quad (\%)$$
   - The faster teammate ($A$) serves as the benchmark ($0.000\text{ s}$), and the teammate deficit is recorded as $+\Delta t$.

3. **Sector Dominance Resolution**:
   - Personal best micro-sector times ($S_{1, \text{min}}, S_{2, \text{min}}, S_{3, \text{min}}$) are computed for each driver.
   - For each sector $i \in \{1, 2, 3\}$, driver $A$ wins the sector if $S_{i, A} < S_{i, B}$.
   - The sector tally is formatted as $W_A \text{–} W_B$ (e.g. `3-0`, `2-1`), identifying single-lap sector mastery.

4. **Clean-Air Race Pace Calculation**:
   - In Race sessions, raw lap averages are distorted by pit stops, tyre degradation offsets, and traffic.
   - The engine filters laps where:
     - `IsAccurate == True`
     - Neither `PitInTime` nor `PitOutTime` is present
     - `TrackStatus` is clear (excluding safety car / VSC / red flag codes `"4|5|6|7"`)
     - $t_{\text{lap}} \le 1.07 \times \text{Median}(t_{\text{laps, driver}})$ (filtering incidents or spins)
   - Median clean-air lap pace is evaluated for both drivers, and the net pace delta is computed.

5. **Edge Cases Handled**:
   - Incomplete sessions or DNFs where a driver set no valid lap time (delta marked as `N/A`).
   - Sessions where sector times are unavailable (sector split columns omitted gracefully).
   - Sprint or practice sessions without standard Q1/Q2/Q3 cutoffs (uses fastest personal lap).

### Data Layer (`_build_teammate_battle_data` — `src/data/loader.py`)

- Decorated with `@st.cache_data(show_spinner=False, ttl=3600)`.
- **Signature**: `_build_teammate_battle_data(sess_k: str, laps_df: pd.DataFrame, sess_obj=None) -> Dict[str, Any]`
- Returns a structured dictionary containing:
  - `pairings`: List of team matchup objects containing constructor name, team colour, driver identifiers, lap times, gap in seconds and percentage, sector personal bests, and race pace medians.
  - `summary`: High-level KPI metrics dictionary:
    - `closest_battle`: Constructor and delta for the narrowest gap on the grid.
    - `largest_delta`: Constructor and delta for the biggest intra-team advantage.
    - `grid_median_gap`: Median intra-team qualifying gap across all paired teams.
    - `sector_dominance_leader`: Driver with the most comprehensive sector sweep.

### Visualisation Layer (`build_teammate_matrix_fig` — `src/charts/plotly.py`)

- Renders a grid-wide horizontal diverging bar chart via `build_teammate_matrix_fig(battle_data: Dict[str, Any], mode: str = "Qualifying")`.
- **Diverging Axis**:
  - Center line ($x = 0$) represents teammate parity.
  - Bars diverge towards the driver holding the lap time or race pace advantage.
  - Coloured using constructor livery colours from `TEAM_COLORS` (with dark/light theme adjustments).
- **Interactive Tooltips**:
  - Displays Driver 1 vs Driver 2 comparison, lap times, delta ($\Delta\text{s}$ and $\Delta\%$), and sector head-to-head score.
- **Graceful Fallback**:
  - Displays clean centered placeholder text if no valid teammate pairings exist for the session.

### UI Layer (`_render_teammate_battle_section` — `src/ui/components.py`)

- **Top KPI Cards**:
  - `🎯 Closest Battle`: Team name, driver codes, and millisecond margin.
  - `⚡ Largest Advantage`: Outperforming driver and gap.
  - `📊 Grid Median Delta`: Average benchmark gap between teammates.
  - `🏆 Sector Dominance`: Driver with clean sweeps across S1, S2, and S3.
- **Interactive Mode Selector**:
  - Radio buttons to toggle between `"Qualifying"` (single-lap delta) and `"Race Pace"` (clean-air median pace).
- **Classified Head-to-Head Table**:
  - Custom styled HTML table with constructor accent borders.
  - Driver names formatted via `_fmt_driver(drv)`.
  - Sector badges with colour-coded pills (`#22c55e` for sweeps, `#eab308` for tight splits).
  - Delta callouts with colour highlights indicating advantage size.

---

## 33. Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown Architecture

### Motivation & Background

A Formula 1 pit stop penalty is not limited to the 2.0–3.5s stationary tyre swap. The total pit loss encompasses:
1. **In-Lap Push / Entry Time**: The driver braking from racing speeds down to the 60 or 80 km/h pit speed-limiter line, where aggressive braking and pit commitment can gain tenths of a second.
2. **Pit Lane Speed-Limiter Transit Duration**: The time spent traversing the pit lane under the speed-limiter:
   $$t_{\text{pit\_lane}} = \text{PitOutTime} - \text{PitInTime}$$
   Typically 18–35 seconds depending on circuit pit straight topology and limiter limits.
3. **Out-Lap Cold Tyre Warm-up Performance**: The driver accelerating from the pit exit line and fighting reduced initial mechanical grip on brand-new cold rubber:
   $$\Delta t_{\text{out}} = t_{\text{out}} - t_{\text{baseline}}$$
   with sector-by-sector warm-up deltas ($\Delta S_1, \Delta S_2, \Delta S_3$).
4. **Net Total Pit Loss**: The combined lap time penalty against clean-air baseline flyer pace:
   $$\Delta t_{\text{total\_pit}} = (t_{\text{in}} + t_{\text{out}}) - 2 \cdot t_{\text{baseline}}$$

### Data Layer (`_build_pit_transit_data` — `src/data/loader.py`)

- **Cache Decorator**: `@st.cache_data(show_spinner=False, ttl=3600)`
- **Signature**: `_build_pit_transit_data(sess_k: str, laps_df: pd.DataFrame, sess_obj=None, driver: str | None = None) -> dict`
- **Algorithm**:
  1. **Clean-Air Baseline Extraction**: Filters driver laps for `PitInTime.isna()`, `PitOutTime.isna()`, `IsAccurate == True`, and `TrackStatus == "1"`. Calculates representative clean-air lap pace ($t_{\text{baseline}}$) and sector baselines ($S_{1,\text{base}}, S_{2,\text{base}}, S_{3,\text{base}}$) using median lap times filtered to $\le 107\%$ of median.
  2. **Pit Sequence Detection**: Iterates driver laps in chronological order, detecting in-lap ($L$) marked by `PitInTime` and out-lap ($L+1$) marked by `PitOutTime`. Accurately handles out-lap skipping to prevent duplicate stops.
  3. **Metric Calculation**:
     - $t_{\text{pit\_lane}} = (\text{PitOutTime}_{L+1} - \text{PitInTime}_L).\text{total\_seconds()}$
     - $\Delta t_{\text{in}} = t_{\text{in}} - t_{\text{baseline}}$
     - $\Delta t_{\text{out}} = t_{\text{out}} - t_{\text{baseline}}$
     - $\Delta t_{\text{total\_pit}} = \Delta t_{\text{in}} + \Delta t_{\text{out}}$
     - $\Delta S_i = S_{i, \text{out}} - S_{i, \text{base}}$ for $i \in \{1, 2, 3\}$
     - Tyre compound transition (`old_compound` $\to$ `new_compound`).
  4. **KPI Aggregation**:
     - `fastest_pit_lane`: Driver with the lowest $t_{\text{pit\_lane}}$.
     - `best_in_lap`: Driver with the lowest in-lap delta $\Delta t_{\text{in}}$.
     - `best_out_lap`: Driver with the lowest out-lap delta $\Delta t_{\text{out}}$.
     - `lowest_net_pit_loss`: Driver with lowest net total pit loss.
     - `grid_median_pit_loss` & `grid_median_pit_lane`.

### Visualisation Layer (`build_pit_loss_fig` — `src/charts/plotly.py`)

- **Signature**: `build_pit_loss_fig(transit_data: dict, driver1: str | None = None, driver2: str | None = None, compare: bool = False) -> go.Figure | None`
- **Stacked Horizontal Bar**:
  - Horizontal bar layout (`barmode="stack"`) sorted by net pit loss efficiency.
  - **Trace 1 (Amber `#F59E0B`)**: In-Lap Push Delta ($\Delta t_{\text{in}}$).
  - **Trace 2 (Cyan `#06B6D4`)**: Pit Lane Speed-Limiter Transit ($t_{\text{pit\_lane}}$).
  - **Trace 3 (Purple `#8B5CF6`)**: Out-Lap Cold Tyre Warm-up Delta ($\Delta t_{\text{out}}$).
  - Custom hover tooltips detailing tyre compound transitions, stationary stop duration, in/out lap numbers, sector deltas, and net total loss.
  - Supports both Driver Comparison Head-to-Head mode and Full Grid Overview mode.

### UI Layer (`_render_pit_loss_section` — `src/ui/components.py`)

- **4 Summary KPI Metric Cards**:
  - `Fastest Pit Lane Transit`: Driver, lap, time ($t_{\text{pit\_lane}}$), and team livery colour.
  - `Best In-Lap Push Delta`: Driver, lap, push delta ($\Delta t_{\text{in}}$).
  - `Best Out-Lap Warm-up`: Driver, lap, warm-up delta ($\Delta t_{\text{out}}$).
  - `Grid Median Pit Loss`: Median net pit loss duration and median transit time.
- **View Mode Switcher**:
  - Radio toggle between Selected Driver(s) Deep-Dive / Head-to-Head and Full Grid Overview.
- **Head-to-Head Sector Warm-up Cards**:
  - Driver summary card with team border accent and stop count.
  - Per-stop details: Lap, compound transition badge, transit time, in-lap push, and $S_1, S_2, S_3$ cold tyre warm-up badges.
- **Full-Field Pit Stop Efficiency Leaderboard**:
  - Ranked HTML table showing Driver, Constructor with team badge, Stop/Lap, Tyre Transition, In-Lap Push $\Delta$, Pit Lane Transit, Out-Lap Warm-up $\Delta$, Sector Splits, and Net Pit Loss. Selected drivers are highlighted with team accent borders.


---

## 34. Track Evolution & Grip Improvement Ramp Index Architecture

### Motivation & Background

Across a Practice or Qualifying session the circuit itself gets faster. Every car that runs deposits rubber into the racing line, raising the available grip for everyone. A driver who improves by 0.8s between their first and last run has not necessarily found 0.8s of pace — a large share of it may simply be the track coming to them.

This module separates the two. It treats the **whole field** as a sensor for the circuit: individual driver skill, setup changes and fuel loads vary car to car, but the common downward drift shared by all of them is track evolution.

> **Why driver pace is normalised first**: pooling raw lap times across the field is biased in Qualifying. The knockout removes the slowest cars after Q1 and Q2, so late-session laps come only from the fastest cars and the field looks faster by composition alone. On 2024 Bahrain Qualifying a pooled fit read −28.5 ms/min (1.64 s of grip gain); with driver fixed effects it reads −10.0 ms/min (0.58 s). Practice has the same problem in milder form, as cars run different programmes at different times.

1. **Flyer isolation** — only accurate, green-flag laps with no pit in/out are considered, and laps slower than 107% of the session best are discarded. The 107% cutoff mirrors the qualifying rule and reliably separates push laps from cool-down, traffic and race-simulation running.
2. **Driver pace normalisation** — each driver's median flyer is subtracted and the field median added back:
   $$t_{\text{adj}} = t_{\text{lap}} - \tilde{t}_{\text{driver}} + \tilde{t}_{\text{field}}$$
   This leaves only within-driver improvement across the session. Drivers with a single flyer carry no within-driver information and are plotted but excluded from the fit.
3. **Ramp rate** — a robust linear fit of pace-adjusted lap time against elapsed session minutes:
   $$\text{RampRate} = 1000 \cdot \frac{dt_{\text{lap}}}{dt_{\text{session}}} \quad [\text{ms/min}]$$
   A negative value means the circuit is gaining grip.
4. **Total grip gain** — the ramp integrated over the session's running window:
   $$\Delta t_{\text{grip}} = \text{slope} \cdot (t_{\max} - t_{\min})$$
5. **Trend curve** — a degree-2 polynomial, since rubbering-in typically saturates late in a session rather than continuing linearly.

### Robust Regression (`_theil_sen_estimate`, `_robust_linear_fit` — `src/data/loader.py`)

Ordinary least squares is the wrong estimator here. The flyer set still contains traffic-compromised laps and lift-and-coast runs that sit well above the evolving track limit, and OLS is dragged upward by them.

- **`_theil_sen_estimate`** — computes the median of all pairwise slopes, tolerating roughly 29% contamination. Pair enumeration is $O(n^2)$, so above `max_pairs` (200,000) a deterministic seeded subsample is used instead of the full triangular index.
- **`_robust_linear_fit`** — seeds from Theil-Sen, then iteratively trims points whose residual exceeds `sigma` (default 2.0) robust standard deviations, where $\sigma_{\text{robust}} = 1.4826 \cdot \text{MAD}$, refitting on the survivors.

Two guards matter, and both were added after the tests caught the failure modes:

| Guard | Why it exists |
| --- | --- |
| `scale_floor` (1 ms) | Once the gross outliers are trimmed, a near-linear field has residuals of ~0, so MAD collapses and an unfloored band would reject almost every remaining point. The floor matches F1 lap timing resolution, so the band can never shrink below the precision of the measurement. |
| `min_inlier_frac` (0.5) | Refuses any trim discarding more than half the sample, preventing a degenerate fit on an unusual distribution. |

> **Why the Theil-Sen seed is required**: an OLS seed is itself tilted by the outliers being rejected. Measuring residuals against that tilted line rejects the *clean* laps at both ends of the session while keeping the outliers near the crossing point — the fit then collapses to a handful of points and returns a slope roughly double the true value.

### Data Layer (`_build_track_evolution_data` — `src/data/loader.py`)

- **Cache Decorator**: `@st.cache_data(show_spinner=False, ttl=3600)`
- **Signature**: `(sess_k: str, laps_df: pd.DataFrame, _session_obj=None, reference_percent: float = 1.07)`
- `_session_obj` is underscore-prefixed so Streamlit does not attempt to hash the FastF1 session; it is read only for `weather_data`.
- **Filtering chain**: `IsAccurate == True` → `PitInTime` / `PitOutTime` null → `TrackStatus` excludes `2|4|5|6|7` (yellow, SC, red, VSC) → lap time within `reference_percent` of session best.
- **Driver fixed effects**: adds a `PaceAdjusted_s` column (`LapTime_s − driver median + field median`); only drivers with 2+ flyers enter the fit, and `IsTrendInlier` is `False` for single-flyer drivers.
- **Minimum sample**: 10 fittable flyer laps (from drivers with 2+ flyers), otherwise returns `None` and the UI shows an informational message.
- **Session clock**: `SessionMinutes = Time.dt.total_seconds() / 60`, the elapsed time at which each lap was set.
- **Track temperature**: read from `_session_obj.weather_data` via `getattr` inside a `try` — FastF1 raises when a session was loaded with `weather=False`, and a non-`AttributeError` escaping here would otherwise sink the whole model over a missing temperature trace.
- **Condition classification** (from the ramp rate in ms/min):

| Ramp rate | Condition |
| --- | --- |
| $\le -30$ | Rapidly Rubbering In |
| $-30$ to $-8$ | Gripping Up |
| $-8$ to $+8$ | Stable Track |
| $\ge +8$ | Track Degrading |

- **Returns**: `{"laps": DataFrame, "trend": {curve_x, curve_y, slope_s_per_min, intercept_s, quad_coeffs}, "temp_profile": DataFrame | None, "stats": {...}}`

### Chart Layer (`build_track_evolution_fig` — `src/charts/plotly.py`)

Dual-axis `make_subplots(specs=[[{"secondary_y": True}]])`:

- **Secondary axis** — track temperature profile as a dotted filled line (`#FF5722`), drawn first so it sits behind the lap data.
- **Primary axis** — the field's pace-adjusted flyer laps (`PaceAdjusted_s`, falling back to `LapTime_s`) as muted grey markers, with the actual lap time in the hover, with the selected drivers' laps redrawn in their team colours at larger size so they stand out against the field.
- **Evolution trend curve** — the quadratic fit in green (`#00E676`), legend-labelled with the ramp rate (e.g. `Track Evolution (-18 ms/min)`).
- **Legend** — horizontal, centred below the plot area. With up to five entries it is wide enough to collide with the title when placed above the chart.

### UI Layer (`_render_track_evolution_section` — `src/ui/components.py`)

- **Session gate**: renders only for Practice and Qualifying (`FP1`–`FP3`, `Q`, `SQ`, `SS`, plus raw-label fallbacks). Race and Sprint pace is dominated by fuel burn and tyre stint phases, which would swamp the evolution signal.
- **Metric cards**: Track Ramp Rate (ms/min, with $R^2$ and car count), Total Track Grip Gain (s, with session span), and Track Temperature (start → end, with delta).
- **Condition banner**: colour-coded left-border callout with a plain-language reading of what the ramp rate means for the session.
- **Caption**: reports inliers vs total flyer laps and the session best, so the size of the fitted sample is always visible, and explains that lap times are pace-adjusted.

---

## 35. Corner Exit Traction & Throttle Pick-Up Aggression Analysis Architecture

### Motivation & Background

Corner exits are where lap time is made in Formula 1. How early and aggressively a driver can roll into the throttle and achieve 100% wide-open throttle (WOT) out of a corner determines not only their minimum apex recovery, but their terminal velocity down the subsequent straight.

However, throttle application is constrained by rear tyre traction. Over-aggressive throttle pick-up breaks rear traction, causing wheelspin, snap oversteer, and micro-lifts or hesitations that bleed momentum and overheat tyre surfaces. Conversely, overly cautious throttle application leaves performance on the table.

This module provides high-precision telemetry analytics isolating the corner exit acceleration phase:
1. **Initial Throttle Pick-up Point** — Distance relative to the apex where positive throttle application begins ($> 5\%$).
2. **Commitment to Full Throttle** — Distance and elapsed time required to achieve continuous 100% throttle.
3. **Throttle Ramp Rate & Gradient** — Spatial ramp rate ($\%/\text{m}$) and temporal gradient ($\%/\text{s}$) capturing the driver's throttle application profile.
4. **Hesitations & Modulation Events** — Wheelspin management detection tracking dips in throttle ($\ge 3.5\%$) before reaching full throttle.
5. **Oversteer Corrections** — Steering wheel counter-steer reversals in the direction opposing the turn.
6. **Exit Traction Acceleration ($G$)** — Longitudinal forward acceleration drive achieved post-apex.
7. **Traction Aggression Score (0–100)** — Composite index scoring commitment, smoothness, and traction efficiency.

### Data Layer (`_calculate_traction_metrics` — `src/data/loader.py`)

- **Distance Window**: Telemetry is sliced in a $[d_{\text{apex}} - 60\,\text{m}, d_{\text{apex}} + 260\,\text{m}]$ window around turn apexes. This safely captures the apex minimum speed, the initial throttle pick-up, the ramp to full throttle, and the initial straight-line acceleration without bleeding into the braking zone of the subsequent turn.
- **Normalization**: Handles both percentage ($0\dots 100$) and fractional ($0\dots 1$) telemetry representations safely (`Throttle = Throttle * 100` if max $\le 1.5$).
- **Key Metrics Extracted**:
  - `dist_to_initial_throttle`: $d_{\text{init\_throttle}} - d_{\text{apex}}$ (m). Negative indicates pick-up prior to apex (early commitment); positive indicates post-apex pick-up.
  - `dist_to_full_throttle`: $d_{\text{full\_throttle}} - d_{\text{apex}}$ (m). Distance from apex where $100\%$ throttle is achieved.
  - `throttle_ramp_dist`: $d_{\text{full\_throttle}} - d_{\text{init\_throttle}}$ (m).
  - `throttle_ramp_time`: $t_{\text{full\_throttle}} - t_{\text{init\_throttle}}$ (s).
  - `throttle_ramp_rate`: $\frac{100}{\max(1.0, \Delta d)}$ ($\%/\text{m}$).
  - `throttle_gradient`: $\frac{100}{\max(0.05, \Delta t)}$ ($\%/\text{s}$).
  - `hesitation_count` & `hesitation_events`: Detects drops $\ge 3.5\%$ from the running maximum envelope during the ramp-up phase ($5\% \le \text{Throttle} < 98\%$), isolating driver lifts due to rear wheelspin.
  - `oversteer_corrections`: Detects counter-steer reversals in the steering channel ($d(\text{Steering})/dt \cdot \text{sign}(\text{TurnDirection}) < -2.5^\circ$), falling back gracefully if steering is unavailable.
  - `peak_exit_accel`: Peak positive longitudinal acceleration in $G$-force ($a = \frac{\Delta v}{\Delta t \cdot 9.81}$) with 3-point moving average smoothing.
  - `exit_speed_100m`: Speed (km/h) achieved at exactly 100m post-apex.
  <!-- Issue #187: flat_out description synced with Decision #41 (FLAT_OUT_THROTTLE_PCT = 85%) -->
  - `flat_out`: Boolean flag identifying corners where throttle stays $\ge \text{FLAT\_OUT\_THROTTLE\_PCT}$ ($85\%$) within $\pm 10\text{ m}$ of apex. For flat-out turns, throttle ramp metrics and aggression scores are set to `None` to prevent spurious zero-distance scoring (Decision #41).
  - `traction_aggression_score`: Normalized 0–100 score:
    $$\text{Score} = \text{clip}\left(50 + 20 \cdot \left(\frac{\text{RampRate} - 1.5}{1.5}\right) - 15 \cdot \left(\frac{\text{DistToFull} - 45}{35}\right) - 8 \cdot \text{Hesitations} - 10 \cdot \text{Oversteer}, 0, 100\right)$$

### Chart Layer (`build_traction_exit_fig` — `src/charts/plotly.py`)

Constructs a stacked 3-row Plotly figure sharing an aligned X-axis (Track Distance relative to apex in meters):
1. **Row 1 — Throttle Position (%)**: Full throttle trace with annotated markers:
   - Green / team-coloured marker at initial throttle application.
   - Gold star marker at 100% full throttle attainment.
   - Red cross markers marking hesitation/lift dips.
2. **Row 2 — Speed Profile (km/h)**: Continuous vehicle speed showing minimum apex speed and post-apex velocity ramp.
3. **Row 3 — Longitudinal Acceleration ($G$)**: Forward traction drive acceleration curve with a zero parity baseline, highlighting traction grip limit.

### UI Layer (`_render_traction_exit_section` — `src/ui/components.py`)

- **Interactive Corner Selector**: Populated dynamically from circuit corner coordinates (`session_obj.get_circuit_info()`), with `key_suffix` scoping to avoid Streamlit duplicate widget key collisions.
- **4 Primary Metric KPI Cards**:
  - *Distance to 100% Throttle*: Distance (m) to achieve wide-open throttle with delta comparison.
  - *Throttle Ramp Rate*: Application intensity ($\%/\text{m}$) and temporal gradient ($\%/\text{s}$).
  - *Throttle Hesitations / Lifts*: Count of wheelspin modulation dips and oversteer corrections.
  - *Traction Aggression Score*: 0–100 rating with commitment classifications (Aggressive, Moderate, Progressive, Cautious).
- **Automated Comparative Advantage Callouts**: Highlights earlier throttle pick-up, superior ramp rate, and cleaner traction drive between drivers.
- **Dual Placement**: Available both as a standalone analytical block in `app.py` directly following Braking Efficiency, and as Tab 5 (`⚡ Traction & Exit`) inside `render_maps_block`.

---

## 36. Start Line Reaction Time & Launch Telemetry Acceleration Analyzer Architecture

### Motivation & Background

Race starts frequently decide track position into Turn 1 before aerodynamic pace even settles. Dissecting a Formula 1 standing start requires isolating the initial acceleration pull on Lap 1 from lights out to Turn 1 braking (`0` to `200+ km/h`) while accounting for ~4 Hz car telemetry sampling intervals and non-monotonic post-Turn 1 speeds.

### Data Layer (`_interp_first_speed_crossing`, `_analyze_driver_launch`, `_build_launch_analysis_data` — `src/data/loader.py`)

- **Cache Decorator**: `@st.cache_data(show_spinner=False, ttl=3600)` on `_build_launch_analysis_data(sess_k, laps_df, _sess_obj=None, driver1="", driver2=None, compare=False)`.
- **Standing-Start & Synthetic Guardrails**: Rejects traces flagged `Synthetic == True` and rolling/Safety Car starts where early minimum speed exceeds `25 km/h`.
- **Sub-Sample Reaction Time & Launch Onset**: Detects motion onset `idx_move` (`Speed > 1.5 km/h` building to `>= 40 km/h`) and back-projects both the initial speed ramp `dv/dt` to `v = 0` and the clutch-engagement RPM drop slope `d(RPM)/dt` to the pre-launch limiter plateau relative to the Lap 1 lights-out reference (`Time == 0`).
- **First-Crossing Interpolation**: Detects Turn 1 braking onset `idx_t1_brake` (`Brake == True` or `accel_g < -1.15 g` after reaching `>= 110 km/h`) and calls `_interp_first_speed_crossing` strictly within `[idx_move, idx_pull_end]` for `60`, `100`, and `200 km/h` times and distances.
- **Clutch Bite-Point & Wheelspin Efficiency**: Computes `pre_launch_rpm`, `clutch_dip_rpm`, `rpm_drop`, `bite_point_throttle_pct`, `peak_accel_g`, and cumulative `wheelspin_index` / `traction_efficiency_pct` across 1st–4th gear.

### Chart & UI Layers (`build_launch_analysis_fig` — `src/charts/plotly.py`, `_render_launch_analysis_section` — `src/ui/components.py`)

- **3-Subplot Time-Aligned Figure**: Shared `0.0–10.0 s` elapsed time axis from lights out showing Speed (with `100 / 200 km/h` milestone diamonds and Turn 1 braking vline), Throttle (%), and Engine RPM, with `#9AA0A6` fallback when teammates share a livery colour.
- **UI**: Gated to Race and Sprint sessions (`R`, `S`, `Race`, `Sprint`); renders 5 KPI cards, Compare Mode launch advantage callouts, the Plotly figure, and a full-grid **Standing Start & Lap 1 Acceleration Leaderboard**.

---

*Last updated: November 2026. Keep this document in sync when adding new sections, helpers, or architectural patterns.*




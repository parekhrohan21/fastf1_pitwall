# 🏎 Pit Wall — F1 Telemetry Dashboard

A professional-grade **Streamlit + FastF1** dashboard with a dynamic, data-driven styling engine for exploring lap telemetry, strategic pacing, and performance analytics from any Formula 1 session since 2018.

Select a season, Grand Prix, session, driver and lap, then explore:

- **Telemetry & head-to-head:** 6-channel high-frequency telemetry, speed and continuous time deltas, the **micro-sector dominance timeline** (50 m speed/time gains matched to official sector times), and multi-year lap comparisons.
- **Corners & driving style:** braking dynamics, corner exit traction, gear shift strategy, **standing-start launch telemetry** (reaction time, 0–100/200 km/h & clutch bite), **corner geometry** (radius-coloured racing line and early/late apex) and the Driving Style DNA radar.
- **Pace, tyres & strategy:** lap time history, fuel-adjusted pace, tyre stint timelines and degradation, the pit window and strategy re-optimisation simulator, pit lane transit loss, clean vs dirty air pace, the **official overtake map** (every on-track pass by corner), and **battles & DRS trains** (who spent the race within 1 s of whom).
- **Drivers & teams:** driver headshots and summaries, intra-team teammate battles, speed trap radars, fastest laps leaderboards and full race-weekend progression.
- **Track & race overview:** interactive track maps, full animated race replays, **team radio clips** placed on the lap they were recorded, weather correlation, track evolution, classifications and championship standings, and the **title fight** (who can still win it, what the leader needs, and points by round).
- **Share & export:** telemetry export (CSV / Parquet / JSON), Post-Race Debrief PDFs and telemetry latent-space brag videos.

**Quick Navigation:** [🚀 Quick Start](#-quick-start) · [🛠 Prerequisites & Requirements](#-prerequisites--system-requirements) · [⚙️ Configuration](#%EF%B8%8F-configuration) · [✨ Key Features](#-key-features) · [📚 How to Use the Dashboard](#-how-to-use-the-dashboard) · [📁 Project Structure](#-project-structure) · [🧑‍💻 Development Workflow](#-contributing--development-workflow) · [⚠️ Troubleshooting](#%EF%B8%8F-known-limitations--troubleshooting) · [📜 Roadmap & Changelog](#-solved-issues--changelog)

---

## 🚀 Quick Start

You need **Python 3.11+** (Python 3.11 recommended, tested up to 3.12) or Docker.

### 1. Run Locally (Without Docker)

```bash
# Clone the repository
git clone https://github.com/parekhrohan21/fastf1_pitwall.git
cd fastf1_pitwall

# Create and activate a virtual environment
python3.11 -m venv .venv
source .venv/bin/activate        # macOS / Linux
# .venv\Scripts\activate         # Windows

# Install pinned dependencies
pip install -r requirements.txt

# Launch the Streamlit dashboard
streamlit run app.py
```

Open **http://localhost:8501** in your browser.

---

### 2. Run with Docker

The repository includes a production-ready [Dockerfile](Dockerfile) pre-configured with Python 3.11-slim, system build tools (`gcc`), and persistent FastF1 disk caching. Detailed build and execution commands are also documented directly inside the `Dockerfile`.

```bash
# Build the container image from the repository root
docker build -t fastf1_pitwall .

# Run the container with local cache volume mounting
docker run --rm -p 8501:8501 \
  -v "$PWD/cache:/app/cache" \
  --name fastf1-pitwall \
  fastf1_pitwall
```

Open **http://localhost:8501** in your browser. Mounting `./cache` preserves downloaded telemetry across container restarts, preventing redundant network requests.

---

### 3. Run in GitHub Codespaces (Zero Local Install)

Click **Code → Codespaces → Create codespace on main** on GitHub. The pre-configured Dev Container ([.devcontainer/devcontainer.json](.devcontainer/devcontainer.json)) installs all system and Python dependencies, mounts persistent storage, and forwards port `8501` to an in-browser live preview. The identical container configuration also works locally via VS Code's **Dev Containers: Reopen in Container**.

---

### 4. Install as a Mobile App (PWA)

Host the dashboard on Streamlit Community Cloud or any cloud VM to install it as a standalone Progressive Web App (PWA) on your mobile device:

- **iOS Safari**: Tap the **Share** icon → scroll down and tap **Add to Home Screen**.
- **Android Chrome**: Tap the **Triple Dot (⋮)** menu → tap **Add to Home screen** (or **Install app**).

The dashboard launches in standalone app display mode with a custom 🏎 Pit Wall icon and responsive mobile-optimized layouts.

---

## 🛠 Prerequisites & System Requirements

### System & Environment Requirements

| Requirement | Local Execution | Docker Container |
|---|---|---|
| **Operating System** | macOS (Apple Silicon / Intel), Linux (Ubuntu/Debian/Fedora), Windows (WSL2 recommended) | Docker-supported host OS |
| **Runtime** | **Python 3.11+** (3.11 recommended, tested up to 3.12) | **Docker Desktop** (macOS/Windows) or **Docker Engine ≥ 20.10** |
| **Package Manager** | `pip` (or `venv`, `uv`, `conda`) | Pre-packaged in container image |
| **Memory (RAM)** | **4 GB minimum**, **8 GB+ recommended** for multi-driver animated replays | 4 GB memory allocated to Docker daemon |
| **Disk Space** | ~500 MB for Python environment + ~50–100 MB per cached Grand Prix session | ~1.5 GB for Docker image + local `./cache` volume |
| **Network** | Outbound HTTPS access to `api.openf1.org:443`, `api.multiviewer.app:443`, `api.jolpi.ca:443`, and `livetiming.formula1.com:443` | Outbound HTTPS access to F1 timing APIs |

### Core Python Dependencies Matrix

The application is built on a modern, high-performance telemetry analytics stack:

| Package | Minimum Version | Purpose & Architectural Role |
|---|---|---|
| **`streamlit`** | `≥ 1.44.0` | Frontend dashboard framework using modern `width='stretch'` responsive layout API and custom theme injection. |
| **`fastf1`** | `≥ 3.3.0` | Core F1 timing, local `.ff1pkl` cache engine, and SignalR live stream parser (augmented with zero-auth OpenF1, MultiViewer & Jolpica-F1 adapters). |
| **`pandas`** | `≥ 2.2.0` | High-frequency telemetry dataframe wrangling, lap filtering, and timeseries aggregation. |
| **`numpy`** | `≥ 1.26.0` | Deceleration ($G$), polynomial regressions, distance grids, and statistical operations. |
| **`plotly`** | `≥ 5.18.0` | Interactive charts (lap time histories, stint Gantt bars, delta graphs, corner analysis, radar profiles). |
| **`matplotlib`** | `≥ 3.8.0` | Static 6-channel high-frequency telemetry waveform visualizations and speed delta overlays. |
| **`curl-cffi`** | `≥ 0.5.10` | TLS handshake browser impersonation (`chrome124`) to bypass F1 CloudFront / Cloudflare anti-bot blocks. |
| **`pyarrow`** | `≥ 14.0.0` | High-throughput columnar Apache Parquet (`.parquet`) telemetry file exporter. |
| **`fpdf2`** & **`Pillow`** | `≥ 2.7.5` / `≥ 10.0.0` | Broadcast-quality Post-Race Debrief PDF generation engine with high-DPI figure captures. |
| **`kaleido`** | `≥ 0.2.1` | Static image rendering engine for Plotly figures during report compilation. |
| **`imageio`** & **`imageio-ffmpeg`** | `≥ 2.34.0` / `≥ 0.5.1` | H.264 MP4 encoding for the Brag Video (optional: without them the clip falls back to an animated GIF built with Pillow). |
| **`pytest`** & **`pytest-mock`** | `≥ 8.0.0` / `≥ 3.12.0` | Automated test suite execution (**338 unit/integration tests across 35 dedicated modules**). |

> [!IMPORTANT]
> **Streamlit Version Warning**: The dashboard strictly utilizes Streamlit's modern `width='stretch'` / `width='content'` parameterization. Running on older Streamlit versions (< 1.44.0) will cause deprecation warnings or layout rendering errors. Always use the pinned dependencies in `requirements.txt`.

---

## ⚙️ Configuration

**No account or sign-in is required.** Pit Wall works out of the box using a multi-source, zero-authentication data pipeline (`src/data/loader.py`):

1. **Local FastF1 Cache (`./cache` — overridable via `FASTF1_CACHE_DIR`, with read-only fallback to `./src/data/cache`)**: Instant offline loading (< 1 s) for any previously cached session, aligned with Docker's `-v "$PWD/cache:/app/cache"` volume mount. If you have an older local cache in `src/data/cache/`, you can optionally consolidate it with `mv src/data/cache/* cache/`.
2. **OpenF1 API (`https://api.openf1.org/v1`) + MultiViewer Circuit API (`https://api.multiviewer.app/api/v1/circuits`) + Jolpica-F1 (`https://api.jolpi.ca/ergast/f1`)**: 100% free, no-sign-in primary engine for **2023–present** sessions — serving full 6-channel car telemetry (`Speed`, `RPM`, `nGear`, `Throttle`, `Brake`, `DRS`), 3D track coordinates (`X`, `Y`, `Z`), corner numbers/angles, tyre stints, pit stops, weather, race control messages, and classifications. Three per-session OpenF1 feeds are also read for 2023+ sessions, whichever source loaded the session (FastF1 sessions are matched to OpenF1 by start time): `team_radio` for any session (Team Radio, #211), and `overtakes` (Overtake Map, #212) and `intervals` (Battle & DRS Train Detector, #213) and `championship_drivers` / `championship_teams` (the points swing in Championship Progression, #214) for Races and Sprints. Each is held in memory for 10 minutes and written to `./cache` only once the session is more than 6 hours old, so a live session is never frozen in the disk cache.
3. **Jolpica-F1 Historical Engine (`https://api.jolpi.ca/ergast/f1`)**: 100% free, no-sign-in fallback for **2018–2022** historical seasons (schedules, classifications, lap-by-lap timings, pit stops, and championship standings). For every season, Jolpica-F1 also supplies the standings, race and sprint results behind Championship Progression & Title Scenarios (#214), which are kept on disk once an event is 7 days old.
4. **Optional FastF1 Direct Live-Timing Auth (`F1_USERNAME` / `F1_PASSWORD`)**: If you optionally have an F1TV Access subscription and configure credentials in `.streamlit/secrets.toml` or environment variables, FastF1 can also authenticate directly against `livetiming.formula1.com`.

| Setting | Configuration Location | Purpose & Practical Usage |
|---|---|---|
| `FASTF1_CACHE_DIR` | Environment variable | **Optional.** Overrides the default `./cache` directory for FastF1 `.ff1pkl` and free API disk caches (defaults to `./cache`, matching Docker's `/app/cache` volume). |
| `F1_USERNAME` / `F1_PASSWORD` | `.streamlit/secrets.toml`, Streamlit Cloud secrets or environment variables | **Optional.** F1 account credentials if you wish to use authenticated `livetiming.formula1.com` alongside the default free OpenF1/Jolpica APIs. |
| `F1_PROXY` | Environment variable or `.streamlit/secrets.toml` (`http://user:pass@proxy:port`) | **Optional.** Routes HTTP/HTTPS requests through an external proxy behind restrictive corporate firewalls. |

Session telemetry and free API responses are automatically cached in `./cache` (matching Docker's `/app/cache` mount; override with `FASTF1_CACHE_DIR`), which is created on first run and gitignored. Older entries in `./src/data/cache` are still read automatically as a fallback. Delete these folders to force a fresh re-download.

---

## ✨ Key Features

Issue numbers link directly to the corresponding GitHub issue and Pull Request. Technical implementation details are documented in [DOCS.md](DOCS.md); the reasoning behind each design choice is in [DECISIONS.md](DECISIONS.md).

### 🏎 Lap Telemetry & Head-to-Head Dynamics

- **6-Channel High-Frequency Telemetry & Filtering** ([Issue #138](https://github.com/parekhrohan21/fastf1_pitwall/issues/138)): View synchronized or separated traces for Speed (km/h), Throttle (%), Brake (On/Off), RPM, Gear, and DRS, with an interactive multiselect toggle to filter and reorder channels on the fly with dynamic height scaling.
- **Head-to-Head Speed & Continuous Time Delta per Meter** ([Issue #116](https://github.com/parekhrohan21/fastf1_pitwall/issues/116)): In compare mode, overlays primary and secondary drivers alongside a Speed Delta (Δ km/h) chart and a distance-aligned Continuous Time Delta (Δ seconds vs Distance) chart showing exactly where time is gained or lost across every meter of the lap.
- **Micro-Sector Speed Delta & Dominance Timeline** ([Issue #199](https://github.com/parekhrohan21/fastf1_pitwall/issues/199)): In Compare Mode, puts both laps on one distance axis and stacks three panels: a diverging speed-delta ribbon (km/h), the running gap (ms) and the time gained in each 50 m micro-sector, coloured by the faster driver. Corner zones (from the official corner markers) are shaded and labelled, DRS zones are shaded green, and sector lines are marked. Hovering shows both drivers' speed, gear and throttle, the gap and the time gained in that 50 m. KPI cards give the lap gap, metres dominated by each driver and the biggest 50 m swing; sector cards tally metres dominated and time gained in S1, S2 and S3. Trace ends are anchored to the official lap times and Driver 2's distance is aligned at the sector lines, so the lap and sector gaps match official timing (checked on cached 2025–2026 races).
- **High-Throughput Telemetry Data Exporter (CSV, Parquet, JSON)** ([Issue #139](https://github.com/parekhrohan21/fastf1_pitwall/issues/139)): A collapsible export panel beneath the telemetry charts with a dynamic format selector for **CSV**, **Apache Parquet (`.parquet`)**, and **structured JSON (`.json`)**. The exported file includes high-frequency channels, X/Y/Z circuit coordinates, Sector 1/2/3 split times (seconds), and lap metadata.
- **Ideal Lap vs Actual Lap (Theoretical Best)**: Independent Sector 1, 2, and 3 theoretical best extraction with Time Left on Table indicator cards and a ranked grid-wide theoretical best leaderboard.
- **Multi-Year Historical Lap Comparison** ([Issue #121](https://github.com/parekhrohan21/fastf1_pitwall/issues/121)): Compare laps for the same circuit across different technical regulation eras (e.g. 2024 ground-effect vs 2020 high-downforce era) on an interpolated 500-point distance grid, displaying speed profile overlays, continuous time delta curves, and era performance metrics.

### 🎯 Corner Dynamics & Powertrain Strategy

- **Start Line Reaction Time & Launch Telemetry Acceleration Analyzer** ([Issue #200](https://github.com/parekhrohan21/fastf1_pitwall/issues/200)): Race and Sprint only. Dissects the standing-start launch phase on Lap 1 from lights out to Turn 1 braking (`_analyze_driver_launch`, `_build_launch_analysis_data`). Combines clutch-drop RPM decay and initial speed ramp back-projection to recover sub-sample Reaction Time (ms from lights out), interpolates first-crossing **0 → 100 km/h** and **0 → 200 km/h** split times (s) and distances (m) strictly within the initial launch pull, and measures pre-launch RPM, clutch-engagement RPM drop, bite-point throttle hold (%), cumulative wheelspin / traction efficiency (%), Turn 1 braking distance (m), and Lap 1 position gain/loss (`GridPosition - Position`). Renders 5 KPI cards, a head-to-head launch advantage banner, a 3-panel time-aligned Plotly figure (`build_launch_analysis_fig`: Speed with 100/200 km/h milestone markers and T1 brake line, Throttle modulation, and Engine RPM), and a full-grid **Standing Start & Lap 1 Acceleration Leaderboard** (`_render_launch_analysis_section`).
- **Corner Geometry & Minimum-Radius Apex Analysis** ([Issue #198](https://github.com/parekhrohan21/fastf1_pitwall/issues/198)): Computes the instantaneous radius of curvature $R = 1/\kappa$, $\kappa = |\dot{x}\ddot{y} - \dot{y}\ddot{x}| / (\dot{x}^2 + \dot{y}^2)^{3/2}$, from the car's X/Y position trace (2 m arc-length grid, Savitzky-Golay derivatives with a speed-scaled ~1.1 s window). Locates each corner's geometric apex (tightest point) and compares it with the official corner marker (offset in metres, early/late apex along the lap). Draws a 2D racing line coloured by radius. In Compare Mode it adds apex-delta callout cards and the lateral gap between the two lines at entry, apex and exit. Corners whose radius implies more than 6.5 g are flagged as low confidence.
- **Driver Driving Style DNA & Apex Aggression Spider Radar** ([Issue #197](https://github.com/parekhrohan21/fastf1_pitwall/issues/197)): Multi-dimensional driver driving style profiling extracting six normalised (0–100) qualitative DNA metrics from high-frequency lap telemetry: **Trail-Braking Modulation Index** (brake-to-apex overlap depth & deceleration decay smoothness), **Throttle Pick-Up Aggression** (`%/m` ramp rate & initial commitment distance), **Steering Smoothness Index** (direct `Steering` rotational velocity variance and counter-steer micro-corrections when present, with graceful fallback to `X/Y` trajectory yaw-rate smoothness), **Gear Shift RPM Exploitation** (mean upshift RPM & redline shift percentage vs short-shifts), **Apex Minimum Speed Commitment** ($v_{\text{apex}} / v_{\text{entry}}$ speed retention & minimum carry speed), and **High-Speed Corner Aerodynamic Confidence** (lateral/combined $G$-force and speed retention in $>180\text{ km/h}$ turns). Renders an interactive 6-axis `go.Scatterpolar` spider radar (`build_driving_style_dna_fig`) with a reference benchmark envelope, categorises each driver with an archetype badge (`Aggressive Trail-Braker`, `Early Throttle Committer`, `Smooth Momentum Driver`, `High-Speed Aero Specialist`, `Rev-Band Exploiter`, `Balanced All-Rounder`), and displays a physical telemetry breakdown table (`_render_driving_style_dna_section`).
- **Corner Exit Traction & Throttle Pick-Up Aggression Analysis** ([Issue #155](https://github.com/parekhrohan21/fastf1_pitwall/issues/155)): High-precision corner exit acceleration telemetry slicing a $[d_{\text{apex}} - 60\,\text{m}, d_{\text{apex}} + 260\,\text{m}]$ window around circuit turns. Extracts Distance to Initial Throttle ($d_{\text{init}}$), Distance to 100% Full Throttle ($d_{\text{full}}$), Spatial Throttle Ramp Rate (%/m), Temporal Throttle Gradient (%/s), Throttle Hesitations/Lifts ($\ge 3.5\%$ drops from running maximum envelope indicating wheelspin management), Oversteer Corrections Count ($d(\text{Steering})/dt \cdot \text{sign} < -2.5^\circ$), Peak Exit Acceleration ($G$), Exit Speed at 100m post-apex, and composite Traction Aggression Score (0–100). Flat-out corners (throttle $\ge 85\%$ within $\pm 10$m of apex) are automatically flagged as "Flat out" rather than erroneously scored. Visualised across a stacked 3-row Plotly figure and 4 KPI cards with automated driver advantage callouts.
- **Track Evolution & Grip Improvement Ramp Index** ([Issue #154](https://github.com/parekhrohan21/fastf1_pitwall/issues/154)): Models circuit rubbering-in across Practice and Qualifying by treating the entire field as an evolving sensor. Applies driver fixed-effects pace normalisation ($t_{\text{adj}} = t_{\text{lap}} - \tilde{t}_{\text{driver}} + \tilde{t}_{\text{field}}$) to eliminate qualifying knockout composition bias. Employs Theil-Sen seeded robust regression (`_theil_sen_estimate`) with MAD residual trimming (`_robust_linear_fit`, 1 ms scale floor, 0.5 minimum inlier fraction) to compute Track Ramp Rate (ms/min), Total Track Grip Gain (s), degree-2 quadratic saturation curves, and track temperature correlation profiles, accompanied by a 4-state condition classification banner.
- **Braking Efficiency & Trail-Braking Zone Analysis** ([Issue #148](https://github.com/parekhrohan21/fastf1_pitwall/issues/148)): High-precision braking telemetry around circuit turn apexes. Extracts longitudinal deceleration ($G$-force = $-\Delta v / (\Delta t \cdot 9.81)$), initial braking distance (m before apex), peak deceleration ($G$), trail-braking release point, trail-braking zone length, and brake-to-throttle transition time (ms), rendered across a stacked 3-subplot Plotly figure with comparative advantage callouts.
- **Gear Shift Strategy & RPM Power Band Optimization** ([Issue #149](https://github.com/parekhrohan21/fastf1_pitwall/issues/149)): Extracts engine RPM, gear selection, throttle application, and track distance to detect every upshift and downshift. Identifies tactical short-shifts (< 11,000 RPM under > 60% throttle) and redline shift events (≥ 11,800 RPM). Renders a dual-subplot Plotly figure with an RPM operating curve, interactive shift event markers, and horizontal percentage gear usage breakdown (Gears 1 through 8), accompanied by comparative shift count and RPM metrics cards.
- **Speed Trap & Intermediate Velocity Radar Breakdown** ([Issue #150](https://github.com/parekhrohan21/fastf1_pitwall/issues/150)): Grid-wide speed trap and intermediate velocity analytics using official timing sensors (`SpeedST`, `SpeedI1`, `SpeedI2`, `SpeedFL`). Extracts maximum velocities, calculates DRS aerodynamic efficiency deltas, and aggregates top speeds by constructor and Power Unit manufacturer (Ferrari, Mercedes, Red Bull Powertrains, Renault). Renders an interactive 4-axis polar radar profile (`build_speed_trap_radar_fig`), grouped constructor/engine benchmark bar charts (`build_speed_trap_bar_fig`), and a classified Speed Trap Leaderboard table with top-speed advantage metric cards.
- **Corner-by-Corner Analysis with Steering & DRS Telemetry** ([Issue #80](https://github.com/parekhrohan21/fastf1_pitwall/issues/80), [Issue #136](https://github.com/parekhrohan21/fastf1_pitwall/issues/136)): An advanced performance tab that fetches track layout coordinates via FastF1 to let you select a corner (e.g. Turn 1). Automatically calculates apex speed, braking points, max steering angle (°), and DRS activation status, plotting racing line overlays, speed profiles, steering wheel input curves, and DRS channel subplots in a 4-trace layout.

### ⏱ Pace, Tyres & Race Strategy

- **Weekend Multi-Session Progression Tracker** ([Issue #156](https://github.com/parekhrohan21/fastf1_pitwall/issues/156)): Traces a driver through every session of a Grand Prix (FP1 → FP2 → FP3 → Qualifying / Sprint → Race). Shows a fastest-lap evolution chart with compound-coloured markers and a session-to-session delta step chart, total weekend mileage (laps and km), a practice-to-qualifying improvement card with a gap-to-field change that removes track evolution, and a tyre allocation matrix (laps per compound per session). Sessions load on demand, laps-only, so the extra load stays cheap.
- **Clean Air vs Dirty Air Pace Impact & Overtaking Analysis** ([Issue #157](https://github.com/parekhrohan21/fastf1_pitwall/issues/157)): Race and Sprint only. Files every lap by the gap to the car ahead — Clean Air (> 2.5 s), Dirty Air (0.8–2.5 s) and DRS / Battle (< 0.8 s) — using the session clock at lap completion. Pace is corrected for fuel burn and tyre wear (trend fitted on clean-air laps only, so traffic is not absorbed into it) and limited to green-flag, accurate, non-pit laps. Shows Clean Air % of Race, Time Lost in Traffic, the Dirty Air Deficit (s/lap, positive = slower) and an Overtaking Success rate, with a lap-pace chart coloured by zone and diamond markers for DRS / Battle laps.
- **Automated Session Brag Video via Telemetry Latent Space** ([Issue #171](https://github.com/parekhrohan21/fastf1_pitwall/issues/171)): Standardises a lap's channels (speed, throttle, brake, RPM, gear, DRS, longitudinal and lateral G) and projects them onto a 3-component PCA latent manifold (numpy SVD, no extra ML dependency). Detects the standout moments — top speed (with DRS), peak braking G, fastest corner apex, purple and personal-best sectors — and renders a shareable clip with a live HUD (speedometer, gear, DRS, 15-segment rev lights, pedal meters, friction circle, latent mini-plot) and `BRAG` badges. Modes: Fastest Lap, Peak Moments Reel, Pole Position Duel and Full Lap Replay; 16:9 or 9:16; 360p–720p; 30 or 60 FPS; playback speed 1–8×. Previews with `st.video`, downloads as MP4 (or GIF when `imageio-ffmpeg` is absent) and includes a 3D Latent Space Manifold inspector.
- **Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown** ([Issue #153](https://github.com/parekhrohan21/fastf1_pitwall/issues/153)): Deep-dive telemetry breakdown of pit lane time losses isolating pit lane speed-limiter transit duration ($t_{\text{pit\_lane}} = \text{PitOutTime} - \text{PitInTime}$), in-lap push delta against clean-air baseline flyer pace ($\Delta t_{\text{in}} = t_{\text{in}} - t_{\text{baseline}}$), out-lap cold tyre warm-up performance ($\Delta t_{\text{out}} = t_{\text{out}} - t_{\text{baseline}}$), net pit loss, and sector-by-sector warm-up deltas ($S_1, S_2, S_3$). Visualised via an interactive stacked horizontal bar chart (`build_pit_loss_fig`), 4 summary KPI cards (*Fastest Pit Lane Transit*, *Best In-Lap Push Delta*, *Best Out-Lap Warm-up*, *Grid Median Pit Loss*), Head-to-Head sector warm-up cards, and a full-field classified efficiency leaderboard table.
- **Intra-Team Teammate Battle & Qualifying Delta Matrix** ([Issue #152](https://github.com/parekhrohan21/fastf1_pitwall/issues/152)): Automated teammate head-to-head comparison analytics across all constructors for Qualifying and Race sessions. Renders a grid-wide horizontal diverging bar chart of teammate gaps, sector split advantages (S1, S2, S3), clean-air median race pace deltas, and an interactive classified matrix with top KPI cards for closest battle, largest delta, and grid median gap.
- **Fuel-Corrected Pure Tyre Degradation & Fuel Burn Decoupler** ([Issue #81](https://github.com/parekhrohan21/fastf1_pitwall/issues/81), [Issue #137](https://github.com/parekhrohan21/fastf1_pitwall/issues/137), [Issue #151](https://github.com/parekhrohan21/fastf1_pitwall/issues/151)): Calculates OLS linear and quadratic regressions on valid flyer laps per stint. Features an interactive **Fuel Burn Decoupler** that removes artificial lap time gains from fuel mass reduction (~0.035 s/lap) to compute True Mechanical Tyre Wear ($t_{\text{corrected}} = t_{\text{lap}} - \alpha \cdot (\text{TotalLaps} - \text{LapNumber})$). Plots scatter points of tyre age vs lap time with regression trendlines and dashed quadratic thermal curves. Automatically estimates a **Cliff Lap** (pace degrades ≥ 1.5 s above baseline) and a **Pit Window** (cliff ± 3 laps), displayed in a full-field **Tyre Life & Crossover Prediction Matrix** table with urgency badges (🟢 Safe / 🟡 Soon / 🔴 Critical / ✅ Past Cliff).
- **Tyre Stint Pace Degradation Matrix & Pit Window Re-optimisation Simulator** ([Issue #196](https://github.com/parekhrohan21/fastf1_pitwall/issues/196)): Race and Sprint only. Pools every driver's fuel-decoupled stint fits into one zero-fuel pace model per dry compound (`SOFT`, `MEDIUM`, `HARD`), with a quadratic cliff penalty beyond the observed tyre life. Exhaustively solves every legal 1-stop and 2-stop strategy for the circuit's measured net pit loss (two dry compounds required), compares them with the driver's actual race plan, dynamically re-optimises the remainder of the race from any lap, and evaluates ±3-lap undercut vulnerability and expected track position on rejoin, accompanied by a multi-strategy race timeline and stint Gantt chart.
- **Pit Strategy & Undercut / Overcut Simulator** ([Issue #117](https://github.com/parekhrohan21/fastf1_pitwall/issues/117)): An automated strategic analysis engine in compare mode that identifies adjacent pit stops (within ±3 laps) between two drivers, isolates the pit window, calculates the time gap before and after the pit cycle, and plots a lap-by-lap gap chart with vertical pit markers and outcome status (Successful / Failed undercut/overcut).
- **Driver Consistency Index & Stint Pace Distribution** ([Issue #119](https://github.com/parekhrohan21/fastf1_pitwall/issues/119)): Calculates driver lap time variance per stint after filtering out in-laps, out-laps, and Safety Car / Red Flag periods. Evaluates a **Consistency Score** (0–100%), Lap Time Std Dev (±s), Clean Air Pace vs. **Traffic Deficit** (+s/lap), and renders interactive Plotly Violin and Boxplot distributions with raw lap points alongside a stint breakdown table.
- **Fuel-Adjusted Pace Analysis**: Removes fuel penalty per lap to reveal true single-lap pace with an interactive sensitivity slider and Simulated Qualifying Leaderboard.
- **Tyre Stint Timeline & Pit Stop Summary**: Gantt-style horizontal bar chart showing each driver's complete tyre strategy at a glance with compound-coloured bars, fresh/used indicators, and detailed pit stop tables.

### 🗺 Track Maps, Replays & Race Overview

- **Interactive Speed & Mini-Sector Dominance Track Maps** ([Issue #4](https://github.com/parekhrohan21/fastf1_pitwall/issues/4), [Issue #78](https://github.com/parekhrohan21/fastf1_pitwall/issues/78)): A Plotly track map coloured by speed with secondary driver path overlays. In Compare Mode, the track is dynamically divided into 25 micro-sectors coloured by the driver who carried the highest average speed through that exact section.
- **Driver Input Track Map** ([Issue #6](https://github.com/parekhrohan21/fastf1_pitwall/issues/6)): Visualises driver foot pedal telemetry directly onto the circuit layout (Green for 100% Throttle, Red for Braking, Yellow for Coasting), with side-by-side comparison support.
- **Animated Race Replay**: Watch a full animated replay of the session plotting all cars on track with a scrubbable timeline.
- **Track Temperature & Weather Impact Correlation** ([Issue #120](https://github.com/parekhrohan21/fastf1_pitwall/issues/120), [Issue #210](https://github.com/parekhrohan21/fastf1_pitwall/issues/210)): Correlates track/air temperatures, rainfall intensity, and humidity with lap time drop-offs. Renders a dual-axis chart overlaying Track Temperature (°C) on driver pace with auto-detected **Rain Crossover Windows** and Pearson pace-heat sensitivity scores, and gracefully falls back to plotting driver lap pace with an explanatory banner on historical 2018–2022 Jolpica-F1 sessions where track temperature sensors are unavailable.
- **Multi-Driver Grid Analysis & Heatmaps** ([Issue #85](https://github.com/parekhrohan21/fastf1_pitwall/issues/85)): Grid-wide analytical matrix allowing users to select 3 to 20 drivers across the field. Renders interactive Plotly heatmaps for **Sector Split Deltas**, **Lap-by-Lap Pace Heatmap**, and **Top Speed Matrix**.
- **Race Control Incident Timeline & Flag Overlays** ([Issue #118](https://github.com/parekhrohan21/fastf1_pitwall/issues/118)): Overlays semi-transparent Safety Car 🟠, VSC 🟡, Red Flag 🔴, and Yellow Flag 🟡 zone bands on pace and gap charts, accompanied by a searchable and filterable **Race Control Feed** table.
- **Team Radio Timeline & Playback** ([Issue #211](https://github.com/parekhrohan21/fastf1_pitwall/issues/211)): Play the driver radio clips F1 broadcast (2023 onwards), each placed on the lap it was recorded. Safety Car, VSC and red flag starts are drawn on the same axis, clips within 3 minutes of one are tagged, and you can filter by driver and lap range. Sessions without clips show a short message.
- **Official Overtake Map & Corner Hotspots** ([Issue #212](https://github.com/parekhrohan21/fastf1_pitwall/issues/212)): Race and Sprint only, 2023 onwards. Places every pass from OpenF1's official overtake log on the circuit map, ranks the busiest overtaking corners, and tallies passes made, passes suffered and net places per driver. Pit-stop swaps and cars passed while retiring are left out and counted separately. Passes are tagged for lap 1, Safety Car restarts and DRS (when car data has it), and cross-checked against the Clean Air vs Dirty Air estimate.
- **Battle & DRS Train Detector** ([#213](https://github.com/parekhrohan21/fastf1_pitwall/issues/213)): Race and Sprint only. From OpenF1's car-to-car `intervals` (a gap to the car ahead about every 4 s; lap-end gaps before 2023), finds battles (two cars within 1.0 s for 2+ laps in a row) with their start lap, end lap and outcome (pass, pit stop, gap opened, Safety Car, finish or retirement), DRS trains of 3+ cars on each lap with their leader, and a leaderboard of time spent within 1 s. Lap 1, Safety Car, VSC and red flag periods and pit stops are left out. Battle windows can also be shaded on Lap Time History.
- **Gap to Leader & Race Position Charts**: Lap-by-lap time gap chart to race leader with pit markers (▼) and an inverted Y-axis position tracking chart.
- **Official Classification & Championship Standings**: Complete official session classifications (with points, retirements, and pit stop counts) with each driver's championship points, plus the constructors' standings after that round, loaded from Jolpica-F1 (the Ergast successor).
- **Championship Progression & Title Scenarios** ([#214](https://github.com/parekhrohan21/fastf1_pitwall/issues/214)): For drivers and constructors, as of the loaded session: who can still win the title, the points still available, what the leader needs to be sure of it, which finishes would settle it at the next event, the points and places this race or sprint changed (OpenF1 from 2023, Jolpica standings before), and a points-by-round chart checked against the official standings. Sprint points, the 2019–2024 fastest-lap point and ties on wins are all counted.
- **Driver Headshots in Summary Banner**: The driver banner automatically fetches official F1 portrait photos as circular headshots with team-coloured ring borders.

### 📱 Application Platform & Infrastructure

- **Zero-Auth Multi-Source F1 Data Pipeline (`OpenF1` + `MultiViewer` + `Jolpica-F1` + Local `.ff1pkl` Cache)** ([Commit `5e3aed1`](https://github.com/parekhrohan21/fastf1_pitwall/commit/5e3aed1), [ADR-031](DECISIONS.md#adr-031--zero-auth-multi-source-f1-data-pipeline-openf1--multiviewer--jolpica-f1)): Resolves the October 2026 `livetiming.formula1.com` HTTP 401/403 authentication barrier without requiring an F1TV subscription or account sign-in. Implements a 4-tier session and schedule loader (`FreeF1Session`, `FreeF1Laps`, `FreeF1Lap`, `FreeF1Telemetry`, `FreeF1CircuitInfo`, `_free_api_get_json`) with rate-limited disk caching (`0.36 s` pacing, up to 4 attempts with 1–4 s waits on HTTP 429/5xx) that seamlessly serves 2023–present 6-channel telemetry, 3D track coordinates, FIA corner geometry, stints, pit stops, weather, and race control from OpenF1 + MultiViewer + Jolpica-F1, and 2018–2022 historical sessions from Jolpica-F1.
- **Shared Session Caching, Lazy Telemetry & Fragment Isolation** ([Issue #203](https://github.com/parekhrohan21/fastf1_pitwall/issues/203), [Commit `528ff88`](https://github.com/parekhrohan21/fastf1_pitwall/commit/528ff88), [ADR-035](DECISIONS.md#adr-035--unified-disk-cache-shared-session-resource-and-lazy-telemetry)): Unifies the disk cache on `./cache` (matching Docker's `/app/cache` mount, with `FASTF1_CACHE_DIR` override and read-only fallback to `./src/data/cache`), shares parsed `Session` objects across browser sessions via `@st.cache_resource(max_entries=8)` (`load_session`), caches season schedules (`load_schedule`), loads laps-first with thread-safe `ensure_session_telemetry()`, lazy-imports `matplotlib` and `src.charts.video`, and isolates the interactive sections inside `@st.fragment` (ten today: `Teammate Battle`, `Grid Heatmap`, `Race Control Feed`, `Team Radio`, `Overtake Map`, `Battles & DRS Trains`, `Track Map`, `Brag Video`, `Weekend Progression` and `Championship`).
- **Real-Time Live Timing Mode** ([Issue #84](https://github.com/parekhrohan21/fastf1_pitwall/issues/84)): Stream live timing and telemetry via FastF1 SignalR WebSocket client with disk packet recording and auto-refresh intervals during active F1 race weekends.
- **Post-Race Debrief PDF Exporter** ([Issue #122](https://github.com/parekhrohan21/fastf1_pitwall/issues/122)): Capture the entire visual state of your analysis (Lap Time History, Tyre Stints, Gap to Leader, Position History) and export it as a clean, broadcast-style PDF report for easy offline sharing.
- **Dynamic Constructor Theming & Light/Dark Mode** ([Issue #112](https://github.com/parekhrohan21/fastf1_pitwall/issues/112), Commits `dbe8b59`, `a669c45`, `32160d7`): Automatically recolours cards, banners, and charts to match team liveries, with an instant toggle between midnight dark mode and light mode and full light-mode contrast overrides for BaseWeb selectboxes, virtualised dropdown popovers, checkboxes, toggles, and expanders.
- **Connection Diagnostics & Anti-Bot Bypass** ([Issue #100](https://github.com/parekhrohan21/fastf1_pitwall/issues/100), [Issue #105](https://github.com/parekhrohan21/fastf1_pitwall/issues/105), Commit `abc2b87`): TLS impersonation (`curl_cffi`) and sidebar diagnostics to bypass CloudFront/Cloudflare 403 blocks. Displays the active data source in the sidebar diagnostics panel and probes both free APIs and upstream servers (`livetiming_rejects_requests`).
- **Modular Architecture, Plain-Language Commentary & ADRs** ([Issue #82](https://github.com/parekhrohan21/fastf1_pitwall/issues/82), [Issue #164](https://github.com/parekhrohan21/fastf1_pitwall/issues/164), [Issue #172](https://github.com/parekhrohan21/fastf1_pitwall/issues/172), [Issue #177](https://github.com/parekhrohan21/fastf1_pitwall/issues/177)): Refactored into clean `src/` modules (`src/data/`, `src/charts/`, `src/ui/`), purged duplicate code from `app.py`, documented **40 Architecture Decision Records** in [DECISIONS.md](DECISIONS.md), and added a complete imported-function reference index, `@st.fragment` docstrings, and plain-language commentary across `app.py`'s 11-stage render pipeline, chart builders, and UI components.
- **Automated Pytest Test Suite** ([Issue #83](https://github.com/parekhrohan21/fastf1_pitwall/issues/83)): Comprehensive test coverage with **338 automated pytest unit and integration tests** across 35 dedicated modules.

---

## 📚 How to Use the Dashboard

> **Note:** On first load, the dashboard automatically defaults to the most recent completed Grand Prix of the current season and selects the session winner (or fastest driver in practice) as Driver 1.

> **In-app help:** Before a session is loaded, the welcome card shows six tiles summarising what Pit Wall covers (telemetry, laps & tyres, head-to-head, weather, overtakes, battles & title scenarios, team radio & race control). Once loaded, the Team Radio, Overtake Map, Battle & DRS Train and Championship Progression sections each have a collapsed **ℹ️ How to read this** guide, and their filters show a tooltip when you hover the **?** icon.

1. **Sidebar → Season, Grand Prix & Session**: Pick a year (2018 – present), Grand Prix event, and session type (Race, Qualifying, Sprint, Sprint Qualifying / Sprint Shootout, FP1, FP2, or FP3). To put two sessions side by side (another year, Grand Prix or session), tick **Compare with another session** and choose **Season 2**, **Grand Prix 2** and **Session 2**; sections that depend on the session then show one tab per session.
2. **Click ⬇️ Load Session(s)**: The first load of a session downloads it from the free OpenF1 / MultiViewer / Jolpica-F1 APIs (or F1 live timing when F1TV credentials are configured); expect roughly 10–60 seconds, since OpenF1 requests are paced at 0.36 s. Subsequent loads are instantaneous from the local disk cache.
3. **Session Info Banner**: Inspect the circuit name, country flag, round number, session type icon (🏆 Race, ⏱ Qualifying, ⚡ Sprint, 🔧 Practice), and event date.
4. **Select Drivers and Laps**: Pick a primary driver and select *Fastest* or a specific lap number. Tick **Compare with Driver 2** to enable head-to-head comparison mode across all charts.
5. **Driver Summary Banner & Session Statistics**: Review official driver headshots, team logo badges, tyre status, weather strip, and session statistics (Grid, Finish, Status, Best Lap, Race Pace, Top Speed).
6. **Lap Time History & Compound Filter**: Inspect race pace with compound-coloured markers, pit-out flags, and flag bands. Use the multiselect compound filter above the chart to isolate tyre stints. In a Race or Sprint, tick **Mark battles** to shade the laps the selected driver(s) spent within 1 s of the same car, coloured by how each battle ended.
7. **Fuel-Adjusted Pace Analysis**: Remove fuel load penalties with the interactive sensitivity slider and expand the **Simulated Qualifying Leaderboard** for true pace rankings.
8. **Tyre Stints & Pit Stop Summary**: View Gantt-style horizontal stint timelines and pit stop durations.
9. **Pit Strategy & Undercut / Overcut Simulator**: In compare mode, automatically detect adjacent pit cycles (±3 laps), calculate pre/post pit gaps, and evaluate strategy outcomes.
10. **Pit Lane Transit Loss Breakdown**: Analyze speed-limiter transit duration, in-lap entry push deltas, out-lap cold tyre warm-up deltas, and sector splits on stacked bar charts and classified leaderboards.
11. **Tyre Degradation Modeling, Fuel Burn Decoupler & Strategy Simulator**: Review OLS and quadratic regressions. Toggle the **Fuel Burn Decoupler** to isolate True Mechanical Tyre Wear from car weight loss, inspect true vs raw degradation rates, check thermal cliff predictions in the full-field urgency matrix, and use the **Tyre Stint Pace Degradation Matrix & Pit Window Simulator** (Race/Sprint) to compare optimal 1-stop vs 2-stop plans, re-optimise from any lap, and inspect ±3-lap undercut risk.
12. **Driver Consistency Index**: Inspect driver lap time variance per stint, Consistency Score (0–100%), Clean Air Pace vs. Traffic Deficit (+s/lap), and violin/boxplots.
13. **Track Temperature & Weather Correlation**: Overlay track temperature on driver pace with auto-detected rain crossover windows (on 2018–2022 historical Jolpica-F1 sessions without track temperature sensors, driver lap pace is plotted on its own with an info banner).
14. **Track Evolution & Grip Improvement Ramp Index**: In Practice and Qualifying sessions, review driver fixed-effects pace normalisation, Track Ramp Rate (ms/min), Total Track Grip Gain (s), and track condition classification banners.
15. **Braking Efficiency & Trail-Braking Analysis**: Select any turn from the corner dropdown to analyze braking distance before apex, peak deceleration ($G$), trail-braking release points, and brake-to-throttle transition times (ms) on stacked telemetry subplots.
16. **Corner Exit Traction & Throttle Aggression Analysis**: Select any corner to evaluate throttle pick-up points, distance to 100% full throttle, throttle ramp rate (%/m), hesitation wheelspin lifts, exit acceleration ($G$), and Traction Aggression Score (0–100), with automatic flat-out corner detection.
17. **Gear Shift Strategy & RPM Power Bands**: Inspect engine RPM curves with annotated shift markers, tactical short-shifts (< 11,000 RPM at > 60% throttle), redline shifts, and percentage gear usage distributions (Gears 1 to 8).
18. **Driver Driving Style DNA & Apex Aggression Spider Radar**: Compare drivers across 6 normalised (0–100) driving style dimensions (Trail-Braking Modulation, Throttle Aggression, Steering Smoothness, RPM Exploitation, Apex Speed Commitment, and High-Speed Aero Confidence) on an interactive polar spider radar alongside archetype classification badges and physical telemetry breakdown tables. Below it, **📐 Corner Geometry & Minimum-Radius Apex Analysis** maps the racing line by radius of curvature and lists each corner's minimum radius, apex speed and early/late apex; in Compare Mode it shows where the two lines differ most. In Race and Sprint sessions, **🚦 Start Line Reaction Time & Launch Telemetry Acceleration Analyzer** dissects the Lap 1 standing start (reaction time, 0–100 / 0–200 km/h splits, clutch bite-point RPM drop, traction efficiency, Turn 1 braking, and the full-grid Lap 1 launch leaderboard).
19. **Multi-Year Historical Lap Comparison**: In compare mode, select a second season and Grand Prix to compare cars across technical regulation eras on a 500-point distance grid.
20. **High-Resolution Telemetry & Dynamic Channel Filter**: Inspect telemetry waveforms. Use the **Telemetry Channels** multiselect to toggle channels (`Speed`, `Throttle`, `Brake`, `RPM`, `Gear`, `DRS`) on/off and reorder them with dynamic figure scaling.
21. **Export Telemetry Data (CSV, Parquet, JSON)**: Expand the export panel beneath the telemetry charts to download high-frequency data with sector splits and lap metadata.
22. **Speed Delta & Continuous Time Delta per Meter**: In compare mode, identify exact track coordinates where time is gained or lost along the lap. Below them, **🧩 Micro-Sector Speed Delta & Dominance Timeline** breaks the lap into 50 m micro-sectors: hover the ribbon for gear, throttle and time gained at any metre, and read the S1/S2/S3 cards for who dominated each sector.
23. **Speed Trap & Intermediate Velocity Radar Breakdown**: Inspect the 4-axis polar radar comparing speeds across ST, I1, I2, and FL, benchmark constructor and power unit aerodynamic efficiency, and review the classified speed trap table.
24. **Intra-Team Teammate Battle & Qualifying Delta Matrix**: Toggle between Qualifying Lap Delta and Race Pace Delta to review diverging teammate gap bars, sector dominance tallies, and classified matrix tables.
25. **Multi-Driver Grid Analysis & Heatmaps**: Select 3 to 20 drivers across the field to render colour-coded heatmaps for Sector Split Deltas, Lap-by-Lap Pace, and Top Speed.
26. **Track Maps, Corner Analysis & Animated Race Replay**: Switch between speed heat-maps, AWS-style mini-sector dominance maps, driver input pedal traces, 4-subplot corner analysis, or run the multi-car animated race replay.
27. **Brag Video**: Below the Battle & DRS Train Detector, choose a highlight mode, aspect ratio, resolution, frame rate and playback speed, then click **Generate Brag Video**. Preview it, download it, and open **Latent Space Manifold inspector** for the 3D PCA trajectory.
28. **Clean Air vs Dirty Air Impact**: In Race and Sprint sessions, review the traffic section for your selected driver(s): Clean Air %, Time Lost in Traffic, Dirty Air Deficit, Overtaking Success rate and the zone-coloured pace chart.
29. **🏁 Official Overtake Map & Corner Hotspots**: In Race and Sprint sessions, below Clean Air vs Dirty Air. Each dot is an on-track pass, coloured by the driver who made it; hover for who was passed, the lap and the corner. Filter by driver and lap range, read the busiest corners on the right, and the per-driver table below. Pit-stop swaps and retiring cars are not counted as passes. Open **ℹ️ How to read this** for what counts as a pass and why dots cluster near timing loops.
30. **⚔️ Battle & DRS Train Detector**: In Race and Sprint sessions, below the Overtake Map. The Gantt chart has a row per driver and a bar per battle (upper half: chasing the car ahead; lower half: defending), coloured by outcome and labelled with the opponent. Below it: the longest DRS train on each lap (hover for the cars), minutes each driver spent within 1 s of the car ahead, a table of every battle and the leaderboard. Leave the driver filter empty to see everyone. **ℹ️ How to read this** defines a close lap, a battle, each outcome colour and a DRS train.
31. **Weekend Progression Tracker**: Below the Brag Video, click **Load weekend progression** to load every session of the loaded Grand Prix for Driver 1 and review pace evolution, mileage, practice-to-qualifying improvement and tyre usage.
32. **📻 Team Radio**: Below the Race Control Feed, play the radio clips F1 broadcast (2023 onwards). Each dot on the timeline is a clip on the lap it was recorded; dashed lines mark where a Safety Car, VSC or red flag began. Pick drivers and a lap range, then use the numbered players (eight per page). It starts on your selected driver(s), or on everyone if they have no clips. **ℹ️ How to read this** explains the dots, the flag lines and why a clip can be one lap out.
33. **Official Classification & Championship Standings**: Review complete official session classifications and seasonal drivers' and constructors' championship standings.
34. **🏆 Championship Progression & Title Scenarios**: At the bottom of the page. Switch between **Drivers** and **Constructors**; the cards, the contention table and what the leader needs load by themselves. Load an older race to see the title fight as it stood that day. Click **Load points by round** for the season chart, with your selected driver(s) or their teams highlighted.
35. **Real-Time Live Timing Mode**: Toggle live timing in the sidebar during active race weekends to record WebSocket packets and stream live timing.
36. **Post-Race Debrief PDF Exporter**: Click **Generate PDF Report** in the sidebar to export a broadcast-quality printable PDF debrief.

---

## 📁 Project Structure

```
fastf1_pitwall/
├── app.py                      # Main Streamlit entry point, 75+ function import index, laps-first + lazy-telemetry
│                               # 11-stage render pipeline & 10 documented @st.fragment wrappers
├── src/                        # Modular source package (each folder has an __init__.py with a docstring describing it)
│   ├── data/
│   │   └── loader.py           # 4-tier zero-auth F1 data pipeline (OpenF1, MultiViewer, Jolpica-F1 & FastF1 ./cache),
│   │                           # @st.cache_resource session sharing, lazy ensure_session_telemetry(), proxy/TLS bypass,
│   │                           # statistical builders, robust regression, 6-axis Driving Style DNA, corner geometry,
│   │                           # 50 m micro-sector deltas, standing-start launch analyzer, team radio clip-to-lap mapping,
│   │                           # official overtake classification & corner matching, battle & DRS train detection
│   │                           # from OpenF1 intervals (lap-end gap fallback), championship contention, clinch
│   │                           # scenarios & points progression (Jolpica-F1), and multi-format exporters
│   ├── charts/
│   │   ├── plotly.py           # Interactive Plotly figures (History, stints, strategy timelines, compound deg curves,
│   │   │                       # maps, replays, corners, braking, traction exits, track evolution, gears, DNA & speed radars,
│   │   │                       # corner geometry, micro-sector streamgraphs, standing-start launch telemetry, teammate matrix,
│   │   │                       # pit loss, weekend progression, dirty air, latent space, team radio timeline,
│   │   │                       # overtake map & corner hotspot bars, battle Gantt, DRS trains per lap,
│   │   │                       # time-within-1 s bars, battle windows for Lap Time History & championship points by round)
│   │   ├── matplotlib.py       # Static Matplotlib telemetry charts & dynamic channel filtering (lazy-imported)
│   │   └── video.py            # Pillow brag-video frame renderer + MP4 / GIF encoding (lazy-imported)
│   └── ui/
│       ├── styles.py           # CSS design system, team/compound constants, PWA manifest & dark/light toggler
│       └── components.py       # Reusable UI sections, KPI metric cards, map tabs, strategy simulator, driving style DNA,
│                               # corner geometry, micro-sector delta, standing-start launch leaderboard, team radio players,
│                               # overtake map & tally, battle & DRS train section, teammate matrix, pit loss breakdown,
│                               # weekend progression, dirty air, brag video, championship & title scenarios,
│                               # traction & export panels
├── tests/                      # Automated Pytest suite (338 tests across 35 dedicated modules)
│   ├── conftest.py                     # Shared fixtures: mock Race / Qualifying / Practice results and laps tables
│   ├── test_chart_fixes_204.py         # Regression tests for #204/#205-#210 (imports, chart keys, tel cache, weather fallback)
│   ├── test_cache_and_perf.py          # Unified ./cache dir, @st.cache_resource session sharing & lazy telemetry
│   ├── test_launch_analysis.py         # Standing-start reaction time, 0-100/200 km/h, clutch RPM drop & launch chart
│   ├── test_free_api_fallback.py       # Zero-auth OpenF1 / MultiViewer / Jolpica-F1 session & telemetry adapters
│   ├── test_corner_geometry.py         # Curvature radius, geometric apex vs marker, line deltas & radius map
│   ├── test_championship.py            # Points tables, contention & ties, clinch scenarios, baseline by session, progression
│   ├── test_openf1_session_match.py    # Race / Sprint / Qualifying resolve to the right OpenF1 session
│   ├── test_session_compare_keys.py    # Widget keys never clash with stored session state
│   ├── test_battles.py                 # Battle start/end & outcomes, DRS train chaining, neutral windows on synthetic gaps
│   ├── test_overtakes.py               # Overtake pit/retirement classification, GPS matching, corner clustering & SC restarts
│   ├── test_team_radio.py              # Clip-to-lap mapping, recording times, SC/VSC/red events, empty feeds & timeline
│   ├── test_microsector_delta.py       # 50 m micro-sector gains, official lap/sector gap anchoring, zones & streamgraph
│   ├── test_driving_style_dna.py       # 6-axis Driving Style DNA, trajectory yaw fallback, archetypes & spider radar
│   ├── test_strategy_simulator.py      # Compound deg models, exhaustive 1/2-stop solver, re-opt & undercut risk
│   ├── test_brag_video_latent.py       # Latent manifold, highlight moments, spline frames & video encoding fallbacks
│   ├── test_dirty_air.py               # Traffic zones, dirty air deficit, time lost & overtaking success rate
│   ├── test_weekend_progression.py     # Weekend session summaries, deltas, mileage, tyre matrix & progression chart
│   ├── test_traction_exit.py           # Corner exit traction, throttle ramp rate, flat-out corners & aggression score
│   ├── test_track_evolution.py         # Theil-Sen ramp rate, grip gain, flyer filtering & knockout bias removal
│   ├── test_pit_transit_loss.py        # Pit lane transit duration, in-lap/out-lap deltas & sector warm-up
│   ├── test_teammate_battle.py         # Teammate head-to-head battle, qualifying & race pace deltas
│   ├── test_fuel_decoupled_tyre_deg.py # Pure mechanical tyre degradation & fuel burn decoupler
│   ├── test_speed_trap.py              # Speed trap, intermediate velocity & polar radar metrics
│   ├── test_gear_shifts.py             # Powertrain dynamics, shift detection & gear distributions
│   ├── test_braking_analysis.py        # Braking dynamics, trail-braking & deceleration G-force metrics
│   ├── test_telemetry_export.py        # CSV, Apache Parquet & JSON export serialization
│   ├── test_telemetry_channels.py      # Dynamic channel toggle configuration & figure scaling
│   ├── test_tyre_crossover.py          # Quadratic degradation regression & cliff lap prediction
│   ├── test_consistency.py             # Driver Consistency Index & stint pace distributions
│   ├── test_weather_correlation.py     # Track temperature correlation & rain crossover detection
│   ├── test_multi_year_comparison.py   # 500-pt distance grid cross-era telemetry comparisons
│   ├── test_corner_analysis.py         # Corner telemetry (braking, apex, steering angle, DRS)
│   ├── test_grid_heatmap.py            # Multi-driver heatmap matrix data wrangling
│   ├── test_live_timing.py             # SignalR live timing stream recorder
│   └── test_data_wrangling.py          # Session lap filtering & summary statistics
├── .github/workflows/test.yml  # GitHub Actions CI workflow running pytest on every push / PR to main
├── .devcontainer/              # GitHub Codespaces & VS Code Dev Container definitions
│   └── devcontainer.json
├── requirements.txt            # Pinned Python package dependencies
├── icon-192.png / icon-512.png # PWA home-screen icons referenced by the web app manifest
├── cache/                      # FastF1 disk cache (gitignored, never commit)
├── Dockerfile                  # Containerisation definition with inline build and execution comments
├── .dockerignore               # Docker build context exclusions
├── .gitignore                  # Git repository exclusions (cache, bytecode, test artifacts)
├── README.md                   # User documentation, feature guide & architecture index
├── AGENT.md                    # AI developer guidelines, architectural decisions & review checklist
├── DOCS.md                     # Comprehensive technical developer manual & pipeline architecture
└── DECISIONS.md                # 40 Architecture Decision Records (ADR-001–ADR-040): rationale, maths & rejected alternatives
```

---

## 🧑‍💻 Contributing & Development Workflow

To ensure code stability and maintain a clean git history, all code changes (fixes or feature requests) must follow this systematic branch-and-PR development workflow:

### Step 1 — Create a GitHub Issue
Document the bug or feature request in a GitHub Issue:
```bash
gh issue create --title "<type>: <short summary>" --body "<description and details>" --label "<bug/enhancement/documentation>"
```

### Step 2 — Create a Feature or Fix Branch
Switch to a clean `main` branch, pull remote changes, and checkout a dedicated feature/fix branch:
```bash
git checkout main
git pull
git checkout -b <prefix>/<short-description>  # e.g., feat/issue-155-corner-exit-traction or fix/session-error
```

### Step 3 — Implementation Guidelines
When modifying modules in `src/` or `app.py`, adhere to the following safety patterns:
- **Immediate Data Validation**: When loading F1 session data via `load_session()`, always check that the loaded session object contains valid lap data immediately after loading:
  ```python
  sess = load_session(year, gp, session_type)
  if not hasattr(sess, "laps") or sess.laps is None or sess.laps.empty:
      raise ValueError("No lap data available for this session.")
  ```
- **UI Lockup Prevention**: If a session fails to load or fails validation later in the rendering cycle, clear any invalid session objects from `st.session_state` inside the `except` block to prevent the app from getting stuck in an infinite crash loop:
  ```python
  st.session_state["session"] = None
  st.session_state["session2"] = None
  st.session_state["sess_key"] = None
  st.session_state["sess_key2"] = None
  ```
- **Laps-First Loading & Lazy Telemetry Upgrade** ([Issue #203](https://github.com/parekhrohan21/fastf1_pitwall/issues/203)): Load sessions with `load_session(year, gp, session_type, load_telemetry=False)` so lap-level sections render without waiting on heavy `.ff1pkl` car/position archives, then call `ensure_session_telemetry(sess)` immediately before the first high-frequency telemetry section.
- **Unique `key=` on `st.plotly_chart`** ([Issue #208](https://github.com/parekhrohan21/fastf1_pitwall/issues/208)): Every `st.plotly_chart(...)` inside reusable components, `st.tabs`, or sections rendered more than once on the page (e.g. standalone Corner Exit Traction vs the Track Map tab, or Session 1 vs Session 2 in Multi-Session Compare Mode) must pass a deterministic unique `key=f"..._{sess_k}_{key_suffix}"` so Streamlit never raises `StreamlitDuplicateElementId`.
- **Unindented HTML, Theme-Adaptive Team Text & Canonical `COMPOUND_COLOURS` Hex Extraction** ([Commit `0fe0e6a`](https://github.com/parekhrohan21/fastf1_pitwall/commit/0fe0e6a), [Commit `4704403`](https://github.com/parekhrohan21/fastf1_pitwall/commit/4704403)): When passing multi-line HTML to `st.markdown(..., unsafe_allow_html=True)`, concatenate parenthesised `f"..."` strings without triple-quoted blank lines or 4+ leading spaces (CommonMark treats them as `<pre><code>` blocks; enforced by an AST test in `tests/test_pit_transit_loss.py`). Adapt `#ffffff` constructor colours (e.g. Audi, Cadillac) to `var(--text-color)` for Light Mode legibility, and always read `COMPOUND_COLOURS.get(cmp.upper(), COMPOUND_COLOURS["UNKNOWN"])["fill"]` rather than interpolating the palette dictionary directly into CSS styles.
- **Comment the code you add**: Open each feature with a `# CHANGE (#<issue>)` block that says what it does and why. Inside longer functions, number the steps (`# 1. Clean both traces`, `# 2. ...`). Explain the reason behind any non-obvious line: units, sign conventions such as "positive = Driver 1 ahead", thresholds, and fallbacks. Recent examples are `_build_microsector_delta`, `_build_corner_geometry`, and `_analyze_driver_launch` in `src/data/loader.py`.

### Step 4 — Run Unit Tests & Verify Syntax
Before staging or committing any code, always run the pytest automated test suite to ensure that all data wrangling, telemetry export, channel filtering, and model fitting functions pass cleanly without regression:
```bash
python3.11 -m pytest tests/
```
All **338 unit and integration tests** across 35 test modules must pass cleanly.

Then run a python syntax compilation check across all source modules:
```bash
python3 -m py_compile app.py src/data/loader.py src/ui/styles.py src/ui/components.py src/charts/matplotlib.py src/charts/plotly.py src/charts/video.py
```

### Step 5 — Perform Code Review
Before committing, document a formal code review evaluating the changes against the `AGENT.md` Code Review Checklist. Summarise the verification of correctness, code quality, documentation updates, and testing results. Record the findings as a `# ── Review notes (#<number>) ──` comment block directly above the code they cover (the function, constant or section header): defects found and how they were fixed, the reasoning behind non-obvious choices, known limitations, and what was and was not verified. Do **not** create separate `code_review_issue_<n>.md` files; existing notes live in `src/data/loader.py`, `src/charts/plotly.py`, `src/ui/components.py` and the `app.py` module docstring.

### Step 6 — Commit, Push and Open a PR
1. Stage and commit your changes referencing the issue number:
   ```bash
   git add .
   git commit -m "<type>: <short summary>

   Closes #<issue_number>"
   ```
2. Push your branch to the remote repository:
   ```bash
   git push -u origin <branch-name>
   ```
3. Open a Pull Request (PR) on GitHub:
   ```bash
   gh pr create --title "<type>: <short summary>" --body "Closes #<issue_number>"
   ```

### Step 7 — Merge the PR & Clean Up
Once the PR is verified, merge it and delete the remote branch using:
```bash
gh pr merge --merge --delete-branch
```
Clean up your local workspace by switching back to `main`, pulling, and pruning remote tracking branches:
```bash
git checkout main
git pull
git fetch -p
```

---

## ⚠️ Known Limitations & Troubleshooting

| Problem | Cause & Diagnostic | Solution / Fix |
|---|---|---|
| **First load is slow** | Uncached sessions are fetched from OpenF1 / MultiViewer / Jolpica-F1, with requests paced at 0.36 s to respect OpenF1 rate limits (or ~50–100 MB from the F1 CDN when F1TV credentials are configured). | Expected behaviour on a cold cache. Subsequent loads hit `./cache`, parsed sessions are shared across users via `@st.cache_resource`, and car/position telemetry loads lazily. |
| **Active / Ongoing Sessions** | Static timing data is only finalized by F1 after session completion. | Toggle **🔴 Real-Time Live Timing Mode** in the sidebar to stream live SignalR WebSocket packets during live sessions. |
| **"Session data unavailable"** | Recent or newly announced sessions may not have finalized timing files yet. | Try an older completed race, or click **Load Session(s)** again (bad cache entries are cleared automatically). |
| **Port 8501 already in use** | A previous Streamlit instance is still bound to the port. | Run `lsof -i :8501` and kill the process, or run Streamlit on a different port using `streamlit run app.py --server.port 8502`. |
| **Docker daemon not reachable** | Docker Desktop is not running on your host. | Launch Docker Desktop (`open -a Docker` on macOS), wait 30 seconds for the engine to initialize, and retry. |
| **F1 API HTTP 403 blocks (CloudFront/Cloudflare)** | F1 CDN anti-bot blocks on cloud hosting providers. | Handled automatically via TLS impersonation (`curl_cffi`). If blocks persist, set the `F1_PROXY` environment variable or Streamlit secret to route requests through a proxy. |
| **F1 `livetiming.formula1.com` HTTP 401/403** | Since October 2026 `livetiming.formula1.com` requires a paid F1TV login for unauthenticated requests. | ✅ **Handled automatically with zero sign-in required.** `load_session()` transparently routes 2023–present sessions through the free **OpenF1 API + MultiViewer Circuit API + Jolpica-F1** and 2018–2022 sessions through **Jolpica-F1**, while preserving local `.ff1pkl` caches. |
| **Track maps / Corner Geometry show estimated data during a live session** | While any F1 session is live, OpenF1 returns HTTP 401 to unauthenticated users until the session ends. Pit Wall then falls back to estimated lap traces interpolated between the circuit's corner markers (tagged `Synthetic`). | Expected. The 📐 Corner Geometry section shows an info message instead of corner shapes. Reload the session after the live session finishes, or configure `F1_USERNAME` / `F1_PASSWORD` for direct live timing. |
| **Team Radio shows no clips, or a clip looks one lap out** | OpenF1 has radio only from 2023, and many practice and qualifying sessions have none. During a live session the feed can return HTTP 401. Lap numbers come from each clip's recording time, so a clip near the line can land one lap out ([#211](https://github.com/parekhrohan21/fastf1_pitwall/issues/211)). | Expected. Try a 2023+ race. A live session's list is re-fetched every 10 minutes and only saved to disk once the session is 6 hours old. Check the time shown under each clip if the lap matters. |
| **Overtake Map shows no passes, or dots bunch up in a few places** | OpenF1 publishes overtakes for Races and Sprints from 2023 only, and the feed can return HTTP 401 during a live session. Passes are logged when cars cross a timing loop, so they cluster at the loops ([#212](https://github.com/parekhrohan21/fastf1_pitwall/issues/212)). Sessions from the free OpenF1 source have no GPS here, so positions are estimated from lap timing. | Expected. Try a 2023+ race. A hotspot is the corner nearest the loop that logged the pass; estimated positions are usually within about 50 m, more in wet or Safety Car laps. |
| **Battle & DRS Train Detector looks different on old races, or shows no battles late in a race** | OpenF1 `intervals` exist from 2023; older races fall back to the gap at each lap's finish line, which sees one moment per lap ([#213](https://github.com/parekhrohan21/fastf1_pitwall/issues/213)). Lap 1, Safety Car, VSC and red flag laps and pit stops are left out, so a race that ends behind the Safety Car has no battles at the end. | Expected. The caption under the section names the data source. A battle needs at least half of a lap's samples within 1.0 s on 2 laps in a row. |
| **Championship section says the standings service is limiting requests** | Jolpica-F1 allows a limited number of requests per minute ([#214](https://github.com/parekhrohan21/fastf1_pitwall/issues/214)). | Wait a minute and load again. Finished seasons are kept on disk, so a second try continues from what was already downloaded. |
| **Corner Geometry rows marked ⚠ low confidence** | Car position is sampled at ~4 Hz (~20 m apart at top speed), so very fast direction changes (e.g. Jeddah T7–T8) cannot be resolved; their radius would imply more than 6.5 g. | Treat those rows as indicative only. Apex-to-marker offsets are most meaningful when compared between drivers or laps, and the lateral gap between two lines is a relative comparison only (track edges are not available). |
| **2018–2022 Weather Correlation shows driver pace without a temperature line** | Historical 2018–2022 sessions loaded via Jolpica-F1 do not include track temperature or rainfall sensor feeds (`TrackTemp` is empty). | Expected for pre-2023 zero-auth sessions ([#210](https://github.com/parekhrohan21/fastf1_pitwall/issues/210)). `build_weather_correlation_fig` still plots driver lap-pace traces and displays an informational banner explaining why the temperature curve is omitted. |
| **Gap to Leader, Race Position or later sections missing** | Formerly open bugs [#204](https://github.com/parekhrohan21/fastf1_pitwall/issues/204)–[#210](https://github.com/parekhrohan21/fastf1_pitwall/issues/210). | ✅ **Resolved** — Imported `_fmt_sec`, `_build_gap_data`, and `_build_position_data` in `components.py`, added unique `key=` arguments to all `st.plotly_chart` calls across Track Map / Traction / Session-Compare tabs, fixed `sess_key2 or sess_key` in `get_telemetry_cached`, and allowed `build_weather_correlation_fig` to plot pace when `TrackTemp` is absent. |
| **Verify API connectivity or TLS status** | Network firewall or CDN blocking. | Expand **🛠️ Diagnostics & Debug Info** in the sidebar (below the theme and Live Timing toggles) and click **Run Connection Test** to verify connectivity. |
| **Plotly deprecation warning on `use_container_width`** | Running an older codebase version. | The codebase uses `width='stretch'` / `width='content'` throughout. Update to the latest version of the repository. |
| **Top bar keeps the old theme** | Browser cached stylesheet edge case. | Toggle the dark/light mode button in the sidebar once more — CSS injection re-applies on every rerun. |
| **Pit Stop Efficiency Leaderboard** | Formerly open bug ([#189](https://github.com/parekhrohan21/fastf1_pitwall/issues/189)). | ✅ **Resolved in #189 / PR #191** — Full-field efficiency leaderboard with rank numbering, theme-adaptive styling, and robust driver alias matching. |

---

## 📜 Solved Issues & Changelog

All development on FastF1 Pit Wall is tracked transparently via GitHub Issues and Pull Requests following a rigorous branch-and-PR workflow. Below is the complete chronological index of active roadmap issues and resolved issues.

### 🔮 Active Roadmap & Open Issues

Planned layout/UX improvements and new analytical features (backed by data the app already loads or verified OpenF1 / Jolpica-F1 feeds):

| Issue | Title | Category | Scope & Planned Capability | Status |
|:---:|---|---|---|:---:|
| **[#218](https://github.com/parekhrohan21/fastf1_pitwall/issues/218)** | `enhancement: minimal interactive Race Replay-first layout with menu-driven niche datasets` | UX & Layout Architecture | Redesign the default view around an **Interactive Race Replay & Circuit Map** hero stage with minimal headline context, while tucking specialist telemetry, strategy, corner-dynamics, and grid-matrix sections inside a categorised navigation menu rendered lazily on demand. | Open |
| **[#217](https://github.com/parekhrohan21/fastf1_pitwall/issues/217)** | `enhancement: move Track Map section near the top of the page after initial charts` | UX & Layout | Relocate `_frag_track_map()` (`render_maps_block`) from the bottom of Stage 10 up to Stage 8 right after the opening pace charts (**Lap Time History** / **Fuel-Adjusted Pace**) while preserving unique `key_suffix` chart IDs (#208) and partial-telemetry fallbacks. | Open |
| **[#216](https://github.com/parekhrohan21/fastf1_pitwall/issues/216)** | `feat: Ghost Lap Head-to-Head Animation on the circuit map` | Telemetry & Visualisation | Two selected laps animated against each other on the circuit outline with a live gap, speed and gear readout, play/pause, 1–8× speed and a scrubber; same-circuit only, built on button press and cached. | Open |
| **[#215](https://github.com/parekhrohan21/fastf1_pitwall/issues/215)** | `feat: Safety Car / VSC Strategy Impact Analyzer (cheap stops, restart gains)` | Strategy Analytics | Finds Safety Car, VSC and red flag windows, classifies stops made inside them against the green-flag pit loss, and shows positions before vs after each restart. | Open |

---

### ✅ Resolved Issues Index

| Issue / PR | Title | Category | Key Capability Delivered |
|:---:|---|---|---|
| **[#214](https://github.com/parekhrohan21/fastf1_pitwall/issues/214)** ([`13325b9`](https://github.com/parekhrohan21/fastf1_pitwall/commit/13325b9) / [`e8f54c5`](https://github.com/parekhrohan21/fastf1_pitwall/commit/e8f54c5) / [`b4fc0ad`](https://github.com/parekhrohan21/fastf1_pitwall/commit/b4fc0ad) / [`8de531e`](https://github.com/parekhrohan21/fastf1_pitwall/commit/8de531e) / [`a030990`](https://github.com/parekhrohan21/fastf1_pitwall/commit/a030990)) | `feat: Championship Points Progression & Title Scenario Calculator` | Championship & Season Analytics | Title contention, leader's requirement, next-event scenarios, earliest clinch and points to clinch (`_champ_contention`, `_leader_requirement`, `_next_event_scenarios`, `_earliest_clinch`, `_magic_number`), the session's points swing (`_load_session_swing`) and points by round reconciled with official standings (`_build_points_progression`), in `_render_championship_section`. |
| [`4051935`](https://github.com/parekhrohan21/fastf1_pitwall/commit/4051935) / [`2a78ee0`](https://github.com/parekhrohan21/fastf1_pitwall/commit/2a78ee0) / [`686d981`](https://github.com/parekhrohan21/fastf1_pitwall/commit/686d981) | `fix: wrong session on sprint weekends and session compare crashes` | Bugfix | Found while testing [#214](https://github.com/parekhrohan21/fastf1_pitwall/issues/214). Loading a **Race** through OpenF1 on 17 sprint weekends (2023–2026) returned the **Sprint**, and 2023 sprint-weekend Qualifying returned the Sprint Shootout; sessions are now matched by name first. Comparing two sessions no longer crashes on load, including with the same driver on both sides. |
| **[c5f2e26](https://github.com/parekhrohan21/fastf1_pitwall/commit/c5f2e26)** / **[9fdabdb](https://github.com/parekhrohan21/fastf1_pitwall/commit/9fdabdb)** | `feat: landing tiles and in-app help for the race-story sections (#211-#213)` | UX & Documentation | Two new welcome-card tiles (overtakes & battles, team radio & race control), a collapsed **ℹ️ How to read this** guide in the Team Radio, Overtake Map and Battle & DRS Train sections, and tooltips on their filters and on Lap Time History's **Mark battles** checkbox (outcome colours included). |
| **[#213](https://github.com/parekhrohan21/fastf1_pitwall/issues/213)** ([`215781c`](https://github.com/parekhrohan21/fastf1_pitwall/commit/215781c) / [`7ffda30`](https://github.com/parekhrohan21/fastf1_pitwall/commit/7ffda30) / [`0bb5159`](https://github.com/parekhrohan21/fastf1_pitwall/commit/0bb5159) / [`2921e3d`](https://github.com/parekhrohan21/fastf1_pitwall/commit/2921e3d) / [`6289f84`](https://github.com/parekhrohan21/fastf1_pitwall/commit/6289f84) / [`d829b68`](https://github.com/parekhrohan21/fastf1_pitwall/commit/d829b68) / [`d86c0a6`](https://github.com/parekhrohan21/fastf1_pitwall/commit/d86c0a6) / [`fbcbe12`](https://github.com/parekhrohan21/fastf1_pitwall/commit/fbcbe12) / [`d5ebbf0`](https://github.com/parekhrohan21/fastf1_pitwall/commit/d5ebbf0) / [`afa0c1d`](https://github.com/parekhrohan21/fastf1_pitwall/commit/afa0c1d) / [`ec76053`](https://github.com/parekhrohan21/fastf1_pitwall/commit/ec76053) / [`1a8352a`](https://github.com/parekhrohan21/fastf1_pitwall/commit/1a8352a)) | `feat: Battle & DRS Train Detector from car-to-car intervals` | Race Analytics · Traffic | Close laps from OpenF1 `intervals` with SC/VSC/red flag and pit samples removed (`_close_laps_from_intervals`, lap-end fallback `_close_laps_from_lap_ends`), battles with outcomes (`_detect_battles`), DRS train chaining (`_detect_trains`) and a time-within-1 s leaderboard, drawn as a chasing/defending Gantt, trains-per-lap and leaderboard charts (`_render_battles_section`) plus optional battle windows on Lap Time History (`add_battle_windows`). |
| **[#212](https://github.com/parekhrohan21/fastf1_pitwall/issues/212)** ([`5f7e17d`](https://github.com/parekhrohan21/fastf1_pitwall/commit/5f7e17d) / [`a50d010`](https://github.com/parekhrohan21/fastf1_pitwall/commit/a50d010) / [`368200c`](https://github.com/parekhrohan21/fastf1_pitwall/commit/368200c) / [`90878c9`](https://github.com/parekhrohan21/fastf1_pitwall/commit/90878c9) / [`0786418`](https://github.com/parekhrohan21/fastf1_pitwall/commit/0786418) / [`eeabc2a`](https://github.com/parekhrohan21/fastf1_pitwall/commit/eeabc2a) / [`46edc0e`](https://github.com/parekhrohan21/fastf1_pitwall/commit/46edc0e) / [`85467b9`](https://github.com/parekhrohan21/fastf1_pitwall/commit/85467b9) / [`dd0117e`](https://github.com/parekhrohan21/fastf1_pitwall/commit/dd0117e)) | `feat: Official Overtake Map & Per-Corner Overtaking Hotspots (OpenF1 overtakes)` | Race Analytics · Overtaking | OpenF1 `overtakes` classified as on-track, pit-stop or retiring-car swaps (`_classify_overtakes`), placed by GPS or lap timing and matched to the nearest corner (`_locate_overtakes`), drawn on the circuit (`build_overtake_map_fig`) with a corner ranking, per-driver tally and lap-position cross-check (`_render_overtakes_section`). |
| **[ba59c86](https://github.com/parekhrohan21/fastf1_pitwall/commit/ba59c86)** | `test: find app.py relative to the test file so CI passes` | Testing & CI | Replaced a machine-specific absolute path in `tests/test_chart_fixes_204.py` (`test_get_telemetry_cached_isolates_lap_and_session`) with `Path(__file__).resolve().parent.parent / "app.py"` so GitHub Actions CI resolves `app.py` portably across runners. |
| **[#211](https://github.com/parekhrohan21/fastf1_pitwall/issues/211)** ([`a015352`](https://github.com/parekhrohan21/fastf1_pitwall/commit/a015352) / [`5e32d25`](https://github.com/parekhrohan21/fastf1_pitwall/commit/5e32d25) / [`6cd8059`](https://github.com/parekhrohan21/fastf1_pitwall/commit/6cd8059) / [`760f1f8`](https://github.com/parekhrohan21/fastf1_pitwall/commit/760f1f8) / [`b48563f`](https://github.com/parekhrohan21/fastf1_pitwall/commit/b48563f) / [`d0c3055`](https://github.com/parekhrohan21/fastf1_pitwall/commit/d0c3055) / [`b98c6b8`](https://github.com/parekhrohan21/fastf1_pitwall/commit/b98c6b8) / [`abf1ae3`](https://github.com/parekhrohan21/fastf1_pitwall/commit/abf1ae3)) | `feat: Team Radio Timeline & Playback synced to laps and race control events` | Race Narrative & Media | Playable radio clips from OpenF1 `team_radio` on a lap axis (`build_team_radio_fig`), with Safety Car, VSC and red flag starts, driver and lap filters, paged `st.audio` players (`_render_team_radio_section`), `_frag_team_radio` fragment isolation, ADR-037, and 29 new tests in `tests/test_team_radio.py` (expanding the suite to **256 tests across 30 modules**). |
| **[a0b38bc](https://github.com/parekhrohan21/fastf1_pitwall/commit/a0b38bc)** / **[c1ac6f4](https://github.com/parekhrohan21/fastf1_pitwall/commit/c1ac6f4)** / **[d26c73f](https://github.com/parekhrohan21/fastf1_pitwall/commit/d26c73f)** / **[b9faf31](https://github.com/parekhrohan21/fastf1_pitwall/commit/b9faf31)** / **[ebd39d3](https://github.com/parekhrohan21/fastf1_pitwall/commit/ebd39d3)** / **[42b8368](https://github.com/parekhrohan21/fastf1_pitwall/commit/42b8368)** / **[fa11dff](https://github.com/parekhrohan21/fastf1_pitwall/commit/fa11dff)** / **[b138845](https://github.com/parekhrohan21/fastf1_pitwall/commit/b138845)** / **[5fa8b77](https://github.com/parekhrohan21/fastf1_pitwall/commit/5fa8b77)** / **[27a0828](https://github.com/parekhrohan21/fastf1_pitwall/commit/27a0828)** / **[499b6d5](https://github.com/parekhrohan21/fastf1_pitwall/commit/499b6d5)** / **[dd4a842](https://github.com/parekhrohan21/fastf1_pitwall/commit/dd4a842)** / **[6280183](https://github.com/parekhrohan21/fastf1_pitwall/commit/6280183)** | `docs(app, src): module & function docstrings and plain-language comments across app.py, src/ & tests` | Code Hygiene & Docs | Added module-level architecture/guardrail docstrings and 100% top-level function docstring coverage across `app.py`, `src/data/loader.py`, `src/ui/components.py`, `src/ui/styles.py`, `src/charts/plotly.py`, `src/charts/matplotlib.py`, and `src/charts/video.py`, alongside `app.py`'s import index, all six `@st.fragment` wrappers, the 11-stage render flow, #208 unique chart keys, #209 telemetry key fallback, #210 weather fallback messages, and #200/#203/#204 test assertions (comment-only; all 227 tests pass). |
| **[48e7d77](https://github.com/parekhrohan21/fastf1_pitwall/commit/48e7d77)** | `docs(readme): list open feature issues #211-#216 and link recent commits` | Documentation | Added Active Roadmap table entries for planned feature issues `#211`–`#216` (Team Radio, Official Overtake Map, Battle/DRS Train Detector, Championship Scenario Calculator, SC/VSC Strategy Impact, Ghost Lap Animation) and linked `4704403`, `d2d3c9f`, and `8b0ed74`. |
| **[4704403](https://github.com/parekhrohan21/fastf1_pitwall/commit/4704403)** / **[0fe0e6a](https://github.com/parekhrohan21/fastf1_pitwall/commit/0fe0e6a)** | `fix(ui): unindent multiline table/card HTML across components.py, adapt #ffffff constructor text & extract COMPOUND_COLOURS fill hex` | Bug Fix · UI & Tables | Eliminated triple-quoted indented `<tr>` / `<table>` / `<div>` HTML strings across `_render_pit_loss_section`, `_render_speed_trap_section`, `_render_teammate_battle_section`, and classification tables in `src/ui/components.py` so CommonMark never terminates `<table>` at a whitespace blank line and renders rows 2..N + `</tbody>` as raw `<pre><code>` blocks; adapted `#ffffff` constructor colours (Audi, Cadillac) to `var(--text-color)` with bordered swatches for Light Mode readability; extracted `COMPOUND_COLOURS[...]["fill"]`; guarded by an AST + CommonMark regression test in `tests/test_pit_transit_loss.py` (227 tests across 29 modules). |
| **[8b0ed74](https://github.com/parekhrohan21/fastf1_pitwall/commit/8b0ed74)** / **[d2d3c9f](https://github.com/parekhrohan21/fastf1_pitwall/commit/d2d3c9f)** / **[e51091f](https://github.com/parekhrohan21/fastf1_pitwall/commit/e51091f)** / **[9d4b7d2](https://github.com/parekhrohan21/fastf1_pitwall/commit/9d4b7d2)** | `docs: sync README, DOCS.md, AGENT.md & DECISIONS.md (ADR-036) with #204-#210 chart fixes, guardrails & 226 tests` | Documentation | Synchronised `README.md`, `DOCS.md`, `AGENT.md` (Decision #53), and `DECISIONS.md` (ADR-036) with the `#204`–`#210` chart fixes, `0fe0e6a` HTML/colour guardrails, `#203` caching & lazy-telemetry architecture, 2018–2022 weather fallback troubleshooting, and inline commentary across chart builders, UI renderers, and regression tests. |
| **[#204](https://github.com/parekhrohan21/fastf1_pitwall/issues/204)** / **[#206](https://github.com/parekhrohan21/fastf1_pitwall/issues/206)**–**[#210](https://github.com/parekhrohan21/fastf1_pitwall/issues/210)** ([`2b5fea5`](https://github.com/parekhrohan21/fastf1_pitwall/commit/2b5fea5)) | `fix(charts): resolve all website chart rendering bugs (#204, #206-#210)` | Bug Fix · Charts | Imported `_build_gap_data` (#206) and `_build_position_data` (#207) in `src/ui/components.py`; added unique `key=` parameters to `st.plotly_chart` in `_render_traction_exit_section`, `render_maps_block`, `_render_gap_to_leader_section`, `_render_position_section`, `_render_teammate_battle_section`, `_render_pit_loss_section`, `_render_braking_analysis_section`, and `_render_gear_analysis_section` (#208); fixed `sess_key2 or sess_key` for Driver 2 in `get_telemetry_cached` (#209); enabled `build_weather_correlation_fig` to render driver pace traces with an info notice when `TrackTemp` is unavailable on 2018–2022 Jolpica-F1 sessions (#210); added 4 regression tests in `tests/test_chart_fixes_204.py` (226 tests across 29 modules). |
| **[#205](https://github.com/parekhrohan21/fastf1_pitwall/issues/205)** ([`1438372`](https://github.com/parekhrohan21/fastf1_pitwall/commit/1438372) / [`ec0e1f5`](https://github.com/parekhrohan21/fastf1_pitwall/commit/ec0e1f5)) | `bug: Ideal Lap vs Actual Lap crashes with NameError ('_fmt_sec') and blocks all downstream charts from rendering` | Bug Fix · Ideal Lap | Imported the `_fmt_sec` time formatter from `src.data.loader` into `src/ui/components.py`, so the Ideal Lap vs Actual Lap section renders again and no longer stops every section below it. |
| **[#203](https://github.com/parekhrohan21/fastf1_pitwall/issues/203)** ([`528ff88`](https://github.com/parekhrohan21/fastf1_pitwall/commit/528ff88) / [`c8ea869`](https://github.com/parekhrohan21/fastf1_pitwall/commit/c8ea869)) | `perf: speed up app load time on Streamlit (fix cache location, lazy loading, shared session cache)` | Performance | Unified `CACHE_DIR` to `./cache` (matching Docker `/app/cache`, with `FASTF1_CACHE_DIR` override and `src/data/cache` read fallback), shared parsed sessions across users via `@st.cache_resource(max_entries=8)` (`load_session`), cached `load_schedule`, added laps-first loading + `ensure_session_telemetry()`, lazy-imported `matplotlib` and `src.charts.video`, and isolated 6 interactive heavy sections in `@st.fragment` (ADR-035, 6 tests in `tests/test_cache_and_perf.py`). |
| **[#200](https://github.com/parekhrohan21/fastf1_pitwall/issues/200)** ([`64fe1d5`](https://github.com/parekhrohan21/fastf1_pitwall/commit/64fe1d5) / [`4e6c459`](https://github.com/parekhrohan21/fastf1_pitwall/commit/4e6c459) / [`bcc0455`](https://github.com/parekhrohan21/fastf1_pitwall/commit/bcc0455)) | `feat: Start Line Reaction Time & Launch Telemetry Acceleration Analyzer` | Race Start Dynamics | Standing-start Lap 1 analyzer (`_analyze_driver_launch`, `_build_launch_analysis_data`, `build_launch_analysis_fig`, `_render_launch_analysis_section`): sub-sample reaction time latency (ms from lights out), first-crossing 0–100 km/h and 0–200 km/h times and distances, clutch bite-point throttle hold and RPM drop, wheelspin / traction efficiency, Turn 1 braking distance, 3-panel time-aligned launch telemetry chart, full-grid Opening-Lap Launch Leaderboard, inline `# CHANGE (#200)` comments, and ADR-034 / DOCS Section 36 sync. |
| **[c4c6e3d](https://github.com/parekhrohan21/fastf1_pitwall/commit/c4c6e3d)** / **[fe4b215](https://github.com/parekhrohan21/fastf1_pitwall/commit/fe4b215)** / **[64980df](https://github.com/parekhrohan21/fastf1_pitwall/commit/64980df)** | `docs(readme): open bugs, live-session estimated traces and inline code comments` | Documentation | Listed open bugs #204–#210 and perf issue #203 in the roadmap and troubleshooting table; documented estimated traces during live sessions, low-confidence corner geometry rows and the first-load data source; added step-by-step comments to the corner geometry (#198) and micro-sector (#199) code in `loader.py`, `plotly.py` and `components.py`, and explained the optional F1 sign-in helpers, the curl_cffi request patch, `livetiming_rejects_requests`, the session-load error handling in `app.py`, the light-mode CSS selectors in `styles.py`, and every test in `test_corner_geometry.py` / `test_microsector_delta.py`. |
| **[#199](https://github.com/parekhrohan21/fastf1_pitwall/issues/199)** | `feat: Micro-Sector Speed Delta & Dominance Streamgraph Timeline` | Track Analytics | Three-panel distance-aligned streamgraph (`build_microsector_streamgraph_fig`): speed-delta ribbon, running gap and 50 m micro-sector time gains with corner/DRS zone shading; per-sector dominance tallies and KPI cards (`_build_microsector_delta`, `_render_microsector_section`), anchored to official lap and sector times. |
| **[#198](https://github.com/parekhrohan21/fastf1_pitwall/issues/198)** | `feat: Corner Geometry & Minimum Radius Apex Trajectory Curvature Analysis` | Corner Dynamics | Radius-of-curvature racing line map (`build_corner_geometry_fig`), geometric apex vs official marker, early/late apex, Compare Mode apex deltas and entry/apex/exit lateral offsets (`_build_corner_geometry`, `_compare_corner_lines`). |
| **[5e3aed1](https://github.com/parekhrohan21/fastf1_pitwall/commit/5e3aed1)** | `feat(data): implement zero-auth multi-source F1 API pipeline (OpenF1 + MultiViewer + Jolpica-F1)` | Data Architecture & Reliability | 4-tier zero-sign-in session and schedule loader (`FreeF1Session`, `FreeF1Laps`, `FreeF1Lap`, `FreeF1Telemetry`, `FreeF1CircuitInfo`, `_load_openf1_session`, `_load_jolpica_session`, `_free_api_get_json`) resolving the October 2026 `livetiming.formula1.com` HTTP 401/403 authentication barrier without requiring an F1TV account, plus two-row pit stop pairing and 6 unit tests in `tests/test_free_api_fallback.py` (ADR-031). |
| **[e0b2e30](https://github.com/parekhrohan21/fastf1_pitwall/commit/e0b2e30)** | `docs: sync README, DOCS.md, and AGENT.md with Driving Style DNA (#197) and Strategy Simulator (#196)` | Documentation | Synchronised `README.md`, `DOCS.md`, `AGENT.md`, and `DECISIONS.md` (ADR-029, ADR-030) with the Strategy Simulator (#196) and 6-axis Driving Style DNA (#197) features. |
| **[#197](https://github.com/parekhrohan21/fastf1_pitwall/issues/197)** | `feat: Driver Driving Style DNA & Apex Aggression Spider Radar` | Driver Analytics | 6-axis polar spider radar (`build_driving_style_dna_fig`) and telemetry profiler (`_calculate_driving_style_dna`, `_classify_driving_style`, `_render_driving_style_dna_section`) evaluating trail-braking modulation, throttle ramp aggression, steering/trajectory smoothness, gear shift RPM exploitation, apex speed commitment, and high-speed aero confidence with driver archetype classification badges. |
| **[#196](https://github.com/parekhrohan21/fastf1_pitwall/issues/196)** | `feat: Tire Stint Pace Degradation Matrix & Pit Window Re-optimisation Simulator` | Strategy Simulation | Field-pooled zero-fuel compound pace models (`_build_compound_deg_models`), exhaustive prefix-sum 0/1/2-stop strategy solver (`_optimise_strategies`), mid-race re-optimisation, ±3-lap undercut & rejoin traffic analysis (`_analyse_undercut_risk`), and multi-strategy race timeline (`build_strategy_timeline_fig`, `build_deg_matrix_fig`, `_render_strategy_simulator_section`). |
| **[32160d7](https://github.com/parekhrohan21/fastf1_pitwall/commit/32160d7)** / **[a669c45](https://github.com/parekhrohan21/fastf1_pitwall/commit/a669c45)** / **[dbe8b59](https://github.com/parekhrohan21/fastf1_pitwall/commit/dbe8b59)** | `fix(ui): light-mode dropdown control, popup menu, checkbox, toggle, and expander visibility` | UI & Theming | Forced explicit light-mode colour-scheme and high-contrast `#111111` text / `#ffffff`–`#f0f0f0` surface rules across BaseWeb selectbox controls, portal-mounted virtualised dropdown menus (`stSelectboxVirtualDropdown`), multiselect tags, checkboxes, toggles, and expander headers (`src/ui/styles.py`). |
| **[#202](https://github.com/parekhrohan21/fastf1_pitwall/pull/202)** / **[#201](https://github.com/parekhrohan21/fastf1_pitwall/issues/201)** | `docs: sync README and DOCS.md active roadmap with newly created feature issues (#196-#200)` | Documentation | Synchronised Active Roadmap in `README.md` and Future Roadmap in `DOCS.md` with newly defined feature issues spanning strategy simulation, driving style DNA, corner curvature, streamgraphs, and start launch analysis. |
| **[#195](https://github.com/parekhrohan21/fastf1_pitwall/pull/195)** / **[#194](https://github.com/parekhrohan21/fastf1_pitwall/issues/194)** | `docs: sync README with PR #193 and Issue #192` | Documentation | Synchronised README Resolved Issues Index with PR #193 and Issue #192 entries in reverse-chronological order. |
| **[#193](https://github.com/parekhrohan21/fastf1_pitwall/pull/193)** / **[#192](https://github.com/parekhrohan21/fastf1_pitwall/issues/192)** | `docs: sync README with recent updates (brag video, code review consolidation, dirty air)` | Documentation | Synchronised README documentation with Brag Video (#171), inline code review consolidation (`40a7b15`), and Dirty Air (#157) updates. |
| **[#172](https://github.com/parekhrohan21/fastf1_pitwall/issues/172)** | `docs: add DECISIONS.md to document Architecture Decision Records (ADRs) and AI problem-solving rationales` | Architecture & Governance | New `DECISIONS.md` (created with 29 ADRs, now **37 ADRs**: `ADR-001`–`ADR-037`) with context, decision, maths, rejected alternatives and consequences; cross-referenced from README, AGENT.md and DOCS.md. |
| **[#171](https://github.com/parekhrohan21/fastf1_pitwall/issues/171)** | `feat: Automated Session Brag Video Generation via Telemetry Latent Spaces` | Telemetry & Video | Standardised 9D telemetry projected onto 3D PCA manifold via SVD; detected highlight moments (peak G, top speed with DRS, apexes via `scipy.signal.find_peaks`); spline frame clock, Pillow renderer (`src/charts/video.py`) with H.264 MP4 / fallback GIF encoding and `_render_brag_video_section`. |
| **[40a7b15](https://github.com/parekhrohan21/fastf1_pitwall/commit/40a7b15)** | `docs: merge code review files into code comments` | Code Hygiene & Docs | Consolidated standalone `code_review_issue_<n>.md` review artifacts into inline `# ── Review notes (#n) ──` comment blocks directly above their respective source code across `loader.py`, `plotly.py`, `components.py`, and `app.py` (Decision #44). |
| **[#157](https://github.com/parekhrohan21/fastf1_pitwall/issues/157)** | `feat: Clean Air vs Dirty Air Pace Impact & Overtaking Analysis` | Race Strategy | Traffic-zone pace analysis: `_build_dirty_air_analysis`, `build_dirty_air_fig`, `_render_dirty_air_section`; Clean Air %, time lost in traffic, dirty air deficit and overtaking success rate. |
| **[abc2b87](https://github.com/parekhrohan21/fastf1_pitwall/commit/abc2b87)** | `fix: show clear error when F1 livetiming server rejects requests (401/403)` | Reliability & Error Handling | Added `livetiming_rejects_requests()` in `src/data/loader.py` to probe F1's live timing CDN; detects upstream HTTP 401/403 auth rejections and displays clear upstream outage messaging instead of misleading "no lap data" errors. |
| **[#191](https://github.com/parekhrohan21/fastf1_pitwall/pull/191)** / **[#189](https://github.com/parekhrohan21/fastf1_pitwall/issues/189)** | `bug: Full-Field Pit Stop Efficiency Leaderboard is not working` | Bug · Pit Strategy | Fixed full-field pit stop efficiency leaderboard rendering: added Rank (#) column with podium styling, theme-adaptive text color for Net Pit Loss, format_func driver labeling, session state sanitization for view mode selector, and bidirectional driver alias matching. |
| **[#156](https://github.com/parekhrohan21/fastf1_pitwall/issues/156)** | `feat: Full Grand Prix Weekend Multi-Session Progression Tracker` | Weekend Analytics | Multi-session driver progression: `_build_weekend_progression_data`, `build_weekend_progression_fig`, `_render_weekend_progression_section`; mileage, practice-to-qualifying improvement and tyre allocation matrix. |
| **[#187](https://github.com/parekhrohan21/fastf1_pitwall/issues/187)** | `docs: sync DOCS.md and documentation with recent updates (#185, PR #186, flat-out traction fix)` | Documentation | Synchronised `DOCS.md` Section 18 changelog and Section 35 architecture with PR #186, commit `a37295d`, and Decision #41 (`FLAT_OUT_THROTTLE_PCT`). Documentation-only (no runtime code changes); kept British English and reverse-chronological ordering. Verified: 116 tests passed across 18 modules and `py_compile` clean on `app.py` and `src/`. |
| **[#186](https://github.com/parekhrohan21/fastf1_pitwall/pull/186)** / **[#185](https://github.com/parekhrohan21/fastf1_pitwall/issues/185)** | `docs: sync README with recent updates (#184, README restructure, #155 flat-out fix)` | Documentation | Synchronised project tree (PWA icons, cache dir, review artifacts) in `README.md` & `AGENT.md` and updated the Resolved Issues Index with PR #184 and onboarding restructure commits. |
| **[#184](https://github.com/parekhrohan21/fastf1_pitwall/pull/184)** / **[#183](https://github.com/parekhrohan21/fastf1_pitwall/issues/183)** | `docs: update README with recent features, architecture updates, and full resolved issues index` | Documentation | Comprehensive synchronization of README documentation covering all recent features (#148–#155, #164, #177), 116 tests across 18 modules, and Docker setup. |
| **[#155 Follow-up](https://github.com/parekhrohan21/fastf1_pitwall/commit/3a0b5f3)** | `fix: flat-out corners and snap pick-ups in traction analysis` | Corner Dynamics | Added `FLAT_OUT_THROTTLE_PCT` (85%) within $\pm 10$m of apex to identify flat-out corners without computing spurious traction scores; measured snap pick-up ramps from preceding sample (Decision #41). |
| **[a37295d](https://github.com/parekhrohan21/fastf1_pitwall/commit/a37295d)** | `docs: restructure README for faster onboarding` | Documentation | Reorganised README layout to surface Quick Start, Prerequisites, and Configuration immediately above grouped Key Features and 28-step walkthrough. |
| **[#182](https://github.com/parekhrohan21/fastf1_pitwall/pull/182)** / **[#155](https://github.com/parekhrohan21/fastf1_pitwall/issues/155)** | `feat: Corner Exit Traction & Throttle Pick-Up Aggression Analysis` | Corner Dynamics | Corner exit throttle pick-up points, distance to 100% throttle, spatial ramp rate (%/m), temporal gradient (%/s), hesitation lifts ($\ge 3.5\%$), oversteer corrections, exit acceleration ($G$), and 0–100 Traction Aggression Score. |
| **[#181](https://github.com/parekhrohan21/fastf1_pitwall/pull/181)** | `docs: synchronize README documentation and resolve runtime pipeline defects` | Documentation & UI | Synchronized README documentation, fixed sidebar diagnostic button labels, and resolved runtime layout rendering edge-cases. |
| **[#180](https://github.com/parekhrohan21/fastf1_pitwall/pull/180)** / **[#177](https://github.com/parekhrohan21/fastf1_pitwall/issues/177)** | `docs: add app.py architecture commentary and close README gaps` | Architecture & Docs | Added comprehensive module docstring to `app.py` detailing the 11-stage render pipeline, rerun execution model, caching rules, and inline commentary across all 46 section dividers. |
| **[#179](https://github.com/parekhrohan21/fastf1_pitwall/pull/179)** / **[#154](https://github.com/parekhrohan21/fastf1_pitwall/issues/154)** | `feat: Track Evolution & Grip Improvement Ramp Index` | Track Analytics | Whole-field sensor modeling for Practice & Qualifying; driver fixed-effects pace normalisation removing knockout bias; Theil-Sen seeded robust regression (`_robust_linear_fit`); Track Ramp Rate (ms/min) and Total Track Grip Gain (s). |
| **[#176](https://github.com/parekhrohan21/fastf1_pitwall/pull/176)** / **[#164](https://github.com/parekhrohan21/fastf1_pitwall/issues/164)** | `refactor: repository cleanup, remove redundant code and AI slop, and streamline file tree` | Maintenance / Refactor | Purged 2,021 lines of duplicate functions from `app.py`, removed tracked bytecode and scratch files, and strengthened `.gitignore` and `.dockerignore` for optimal Docker builds and Streamlit memory efficiency. |
| **[#175](https://github.com/parekhrohan21/fastf1_pitwall/pull/175)** | `docs: update README, DOCS.md, and AGENT.md manual documentation` | Documentation | Synchronized user manual, developer documentation, and agent instructions. |
| **[#174](https://github.com/parekhrohan21/fastf1_pitwall/pull/174)** | `docs: sync README, DOCS.md, and AGENT.md with active roadmap issues (#171, #172)` | Documentation | Synchronized active roadmap tables, developer manual roadmap, and agent guidelines with newly opened GitHub issues (#171, #172). |
| **[#173](https://github.com/parekhrohan21/fastf1_pitwall/pull/173)** / **[#153](https://github.com/parekhrohan21/fastf1_pitwall/issues/153)** | `feat: Pit Lane Transit Loss & In-Lap / Out-Lap Performance Breakdown` | Strategy & Pit Stops | Micro-sector decomposition of pit lane transit duration ($t_{\text{pit\_lane}}$), in-lap push delta ($\Delta t_{\text{in}}$), out-lap cold tyre warm-up ($\Delta t_{\text{out}}$), net pit loss, sector warm-up splits, and full-field efficiency leaderboard. |
| **[#170](https://github.com/parekhrohan21/fastf1_pitwall/pull/170)** | `docs: update README and documentation files sync` | Documentation | Synchronized test counts and PR indices across user and developer documentation. |
| **[#169](https://github.com/parekhrohan21/fastf1_pitwall/pull/169)** / **[#152](https://github.com/parekhrohan21/fastf1_pitwall/issues/152)** | `feat: Intra-Team Teammate Battle & Qualifying Delta Matrix` | Leaderboards & Analytics | Grid-wide teammate comparison across all 10 constructors with diverging qualifying & race pace delta bars, sector dominance (S1/S2/S3), and classified matrix table. |
| **[#168](https://github.com/parekhrohan21/fastf1_pitwall/pull/168)** | `docs: synchronize README, AGENT.md, and DOCS.md documentation` | Documentation | Comprehensive documentation and agentic guidelines audit synchronizing test counts, roadmap items, and architecture decision records. |
| **[#167](https://github.com/parekhrohan21/fastf1_pitwall/pull/167)** / **[#151](https://github.com/parekhrohan21/fastf1_pitwall/issues/151)** | `feat: Fuel-Corrected Pure Tyre Degradation & Fuel Burn Decoupler` | Tyre Modeling & Strategy | Decoupling fuel mass burn-off (lap-by-lap weight reduction) from compound wear to isolate pure tyre degradation curves, unmasked thermal cliff laps, and fuel masking offsets. |
| **[#166](https://github.com/parekhrohan21/fastf1_pitwall/pull/166)** / **[#150](https://github.com/parekhrohan21/fastf1_pitwall/issues/150)** | `feat: Speed Trap & Intermediate Velocity Radar Breakdown` | Telemetry / Radar | 4-axis polar velocity radar (`ST`, `I1`, `I2`, `FL`), constructor/engine benchmarks, classified Speed Trap Leaderboard, and DRS gain deltas. |
| **[#163](https://github.com/parekhrohan21/fastf1_pitwall/pull/163)** / **[#149](https://github.com/parekhrohan21/fastf1_pitwall/issues/149)** | `feat: Gear Shift Strategy & RPM Power Band Optimization` | Powertrain Dynamics | Dual-subplot engine RPM curve with shift markers, gear usage distribution (Gears 1–8), and tactical short-shift detection. |
| **[#162](https://github.com/parekhrohan21/fastf1_pitwall/pull/162)** / **[#148](https://github.com/parekhrohan21/fastf1_pitwall/issues/148)** | `feat: Braking Efficiency & Trail-Braking Zone Analysis` | Corner Dynamics | Longitudinal deceleration ($G$), braking distance, trail-braking release point, and 3-subplot braking dynamics profile. |
| **[#145](https://github.com/parekhrohan21/fastf1_pitwall/issues/145)** | `Fix NameError: _drv_labels1 is not defined on session load` | Bugfix & Reliability | Initialized driver dropdown label variables safely to prevent crashes during initial session loading. |
| **[#139](https://github.com/parekhrohan21/fastf1_pitwall/issues/139)** | `High-Throughput Telemetry Data Exporter (Parquet & JSON)` | Data Architecture | High-speed telemetry export supporting Apache Parquet (`.parquet`), structured JSON (`.json`), and CSV. |
| **[#138](https://github.com/parekhrohan21/fastf1_pitwall/issues/138)** | `Interactive Telemetry Channel Toggle & Custom Trace Filtering` | Telemetry Waveforms | Dynamic channel selector (`Speed`, `Throttle`, `Brake`, `RPM`, `Gear`, `DRS`) with proportional chart height scaling. |
| **[#137](https://github.com/parekhrohan21/fastf1_pitwall/issues/137)** | `Predictive Tyre Degradation & Thermal Crossover Matrix` | Tyre Modeling | Quadratic polynomial regression, thermal cliff lap prediction (+1.5s), and full-field urgency matrix (🟢/🟡/🔴/✅). |
| **[#136](https://github.com/parekhrohan21/fastf1_pitwall/issues/136)** | `Driver Steering & DRS Telemetry Subplots in Corner Analysis` | Corner Analytics | Expanded corner figure into 4 subplots adding Steering Angle (°) and DRS status profiles alongside Racing Line and Speed. |
| **[#130](https://github.com/parekhrohan21/fastf1_pitwall/issues/130)** | `Fix style command showing up as raw text in UI` | Bugfix & UI | Patched CSS style injection strings escaping into visible raw text in Streamlit frontend. |
| **[#124](https://github.com/parekhrohan21/fastf1_pitwall/issues/124)** | `Fix NameError: components is not defined in styles.py` | Bugfix & Reliability | Resolved undefined module reference in the stylesheet generator. |
| **[#123](https://github.com/parekhrohan21/fastf1_pitwall/issues/123)** | `Document code review artifact process in README and AGENT.md` | Documentation | Standardized formal code review checklist and artifact documentation workflow (`code_review_issue_<num>.md`). |
| **[#122](https://github.com/parekhrohan21/fastf1_pitwall/issues/122)** | `Printable PDF / High-Resolution PNG Post-Race Debrief Exporter` | Reporting & PDF | Broadcast-quality PDF debrief exporter using `fpdf2` and `kaleido` static figure rasterization. |
| **[#121](https://github.com/parekhrohan21/fastf1_pitwall/issues/121)** | `Multi-Year Historical Lap Comparison (e.g. 2024 vs 2020)` | Historical Telemetry | Multi-regulation era comparison on 500-point distance grid with speed overlay and era delta metrics. |
| **[#120](https://github.com/parekhrohan21/fastf1_pitwall/issues/120)** | `Track Temperature & Weather Impact Correlation` | Weather Analytics | Dual-axis weather correlation chart, rain crossover lap detection, and Pearson pace-heat sensitivity ($r$). |
| **[#119](https://github.com/parekhrohan21/fastf1_pitwall/issues/119)** | `Driver Consistency Index & Stint Pace Distribution` | Pace Distribution | Consistency score (0–100%), lap time std dev, clean air vs traffic deficit, and Plotly violin/boxplots. |
| **[#118](https://github.com/parekhrohan21/fastf1_pitwall/issues/118)** | `Race Control Incident Timeline & Flag Overlays` | Race Control | Safety car and flag period overlays on pace charts and filterable Race Control Feed table. |
| **[#117](https://github.com/parekhrohan21/fastf1_pitwall/issues/117)** | `Pit Strategy & Undercut / Overcut Simulator` | Strategy Simulation | Undercut/overcut detector for adjacent pit cycles (±3 laps) with pre/post gap tracking. |
| **[#116](https://github.com/parekhrohan21/fastf1_pitwall/issues/116)** | `Continuous Time Delta per Meter Chart (Delta t vs Distance)` | Telemetry Comparison | Distance-based continuous time delta curve ($\Delta t$ vs distance) using `fastf1.utils.delta_time`. |
| **[#112](https://github.com/parekhrohan21/fastf1_pitwall/issues/112)** | `Dark mode functionality & theme injection in app.py` | UI & Theming | Seamless toggle between midnight dark mode and light mode with early CSS injection. |
| **[#109](https://github.com/parekhrohan21/fastf1_pitwall/issues/109)** | `Fix double period and state reset in Session Loading Error` | Bugfix & Reliability | Clean session state clearing and formatted error banners on failed session downloads. |
| **[#107](https://github.com/parekhrohan21/fastf1_pitwall/issues/107)** | `Update issue list chronology in developer manual` | Documentation | Chronological synchronization of developer documentation and changelog entries. |
| **[#105](https://github.com/parekhrohan21/fastf1_pitwall/issues/105)** | `Update README documentation for Live Timing Mode & troubleshooting` | Documentation | Live timing documentation, connection diagnostics guidance, and British English localization. |
| **[#102](https://github.com/parekhrohan21/fastf1_pitwall/issues/102)** | `Add Solved Issues Changelog & Summary List to Documentation` | Documentation | Added Section 18 to DOCS.md logging all historical closed issues with 1-line explanations. |
| **[#100](https://github.com/parekhrohan21/fastf1_pitwall/issues/100)** | `Fix NameError _PATCH_STATUS is not defined in app.py` | Bugfix & Reliability | Restored missing connection diagnostics status variables in sidebar. |
| **[#85](https://github.com/parekhrohan21/fastf1_pitwall/issues/85)** | `Multi-Driver Grid Analysis & Heatmaps` | Grid Analytics | Full grid matrix (3–20 drivers) with Sector Split Deltas, Lap-by-Lap Pace, and Top Speed heatmaps. |
| **[#84](https://github.com/parekhrohan21/fastf1_pitwall/issues/84)** | `Real-Time Live Timing Mode via FastF1 SignalR client` | Live Timing | Real-time SignalR WebSocket streaming, live packet recording, and auto-refreshing timing tables. |
| **[#83](https://github.com/parekhrohan21/fastf1_pitwall/issues/83)** | `Introduce pytest automated testing suite for data wrangling` | Automated Testing | Comprehensive automated test suite with mock fixtures and CI pipeline validation. |
| **[#82](https://github.com/parekhrohan21/fastf1_pitwall/issues/82)** | `Refactor monolithic app.py into modular directory structure` | Architecture | Modularized monolith into `src/data/`, `src/charts/`, and `src/ui/`. |
| **[#81](https://github.com/parekhrohan21/fastf1_pitwall/issues/81)** | `Tyre Degradation Modeling and Pace Drop-off` | Tyre Modeling | OLS linear regression stint degradation scatter plots and pace drop-off metrics. |
| **[#80](https://github.com/parekhrohan21/fastf1_pitwall/issues/80)** | `Corner-by-Corner Analysis (Braking & Apex telemetry)` | Corner Analytics | Interactive apex corner analysis with minimum speed and braking points. |
| **[#78](https://github.com/parekhrohan21/fastf1_pitwall/issues/78)** | `AWS-Style Mini-Sector Speed Dominance Map` | Track Analytics | Track segmented into 25 micro-sectors coloured by fastest driver pace dominance. |
| **[#76](https://github.com/parekhrohan21/fastf1_pitwall/issues/76)** | `Update documentation files for recent features and footer sync` | Documentation | Documentation synchronization across README.md, DOCS.md, and AGENT.md. |
| **[#75](https://github.com/parekhrohan21/fastf1_pitwall/issues/75)** | `Sync bottom footer across all early exit states and pages` | Bugfix & UI | Bottom footer synchronization across all error boundaries and early exit branches. |
| **[#73](https://github.com/parekhrohan21/fastf1_pitwall/issues/73)** | `Adjust telemetry graphs to fit mobile screens dynamically` | Responsive UI | Dynamic mobile viewport scaling for Matplotlib telemetry charts. |
| **[#72](https://github.com/parekhrohan21/fastf1_pitwall/issues/72)** | `Add bottom footer with made proudly in great britain` | Branding & UI | Added styled footer displaying "Made proudly in Great Britain 🇬🇧". |
| **[#68](https://github.com/parekhrohan21/fastf1_pitwall/issues/68)** | `Clean up unused helper functions and redundant code comments` | Code Hygiene | Cleaned dead code, unused helpers, and consolidated compound colour definitions. |
| **[#66](https://github.com/parekhrohan21/fastf1_pitwall/issues/66)** | `Driver name and abbreviation missing in official classification table` | Bugfix & Leaderboards | Resolved missing driver names and constructor lookups in session classification. |
| **[#64](https://github.com/parekhrohan21/fastf1_pitwall/issues/64)** | `Add number of pit stops to the official session classification table` | Leaderboards | Added cumulative pit stop counts (`Stops`) to official classification table. |
| **[#60](https://github.com/parekhrohan21/fastf1_pitwall/issues/60)** | `Show driver's name alongside driver number in official classification table` | Leaderboards & UI | Formatted driver numbers into `ABR · Full Name` display labels. |
| **[#56](https://github.com/parekhrohan21/fastf1_pitwall/issues/56)** | `Add constructors championship standings table` | Leaderboards | Ergast API constructors' championship standings table with team-colour accents. |
| **[#55](https://github.com/parekhrohan21/fastf1_pitwall/issues/55)** | `Add drivers championship points column to official classification table` | Leaderboards | Added season championship points (`CH Points`) to session classification. |
| **[#54](https://github.com/parekhrohan21/fastf1_pitwall/issues/54)** | `Set default selected driver to the race/session winner` | UX Defaults | Automatically selects session winner (or fastest driver) as default driver. |
| **[#53](https://github.com/parekhrohan21/fastf1_pitwall/issues/53)** | `Set default season and session to the most recent ones` | UX Defaults | Automatically defaults season, event, and session to most recent completed Grand Prix. |
| **[#49](https://github.com/parekhrohan21/fastf1_pitwall/issues/49)** | `Track map fails to display when telemetry/position data is missing` | Bugfix & Reliability | Graceful fallback handling for missing car position coordinates in track maps. |
| **[#48](https://github.com/parekhrohan21/fastf1_pitwall/issues/48)** | `UnhashableParamError on results_df in _build_final_classification` | Bugfix & Caching | Standardized FastF1 DataFrame caching to prevent `@st.cache_data` unhashable errors. |
| **[#46](https://github.com/parekhrohan21/fastf1_pitwall/issues/46)** | `Add a final classification leaderboard at the end of the session` | Leaderboards | Complete official session classification covering Race, Sprint, Qualifying, and Practice. |
| **[#44](https://github.com/parekhrohan21/fastf1_pitwall/issues/44)** | `Side navigation is not perfectly hidden in mobile view` | Bugfix & Mobile | Fixed CSS transform rules to allow sidebar to collapse cleanly on mobile. |
| **[#42](https://github.com/parekhrohan21/fastf1_pitwall/issues/42)** | `FastF1 live timing stream is not supported for active sessions` | Bugfix & Reliability | Added fallback handling for ongoing/unfinalized sessions. |
| **[#40](https://github.com/parekhrohan21/fastf1_pitwall/issues/40)** | `Graphs fail to load due to requests_cache AttributeError` | Bugfix & Networking | Added MockRaw transport wrappers to fix requests_cache SQLite serialization under proxy. |
| **[#38](https://github.com/parekhrohan21/fastf1_pitwall/issues/38)** | `Optimize mobile responsive layout for vertical screens` | UI & Mobile | Responsive CSS layout optimization for vertical mobile screens. |
| **[#36](https://github.com/parekhrohan21/fastf1_pitwall/issues/36)** | `FastF1 data loading fails due to CloudFront 403 blocks` | Networking & Bypass | Implemented `curl_cffi` TLS impersonation to bypass CloudFront bot blocks. |
| **[#33](https://github.com/parekhrohan21/fastf1_pitwall/issues/33)** | `curl_cffi patch inactive on Streamlit Cloud due to IS_CLOUD failure` | Networking & Bypass | Made `curl_cffi` HTTPAdapter patch unconditional for all F1 domains. |
| **[#30](https://github.com/parekhrohan21/fastf1_pitwall/issues/30)** | `curl_cffi monkey-patch intercepts wrong requests layer` | Networking & Bypass | Low-level `HTTPAdapter.send` interceptor to guarantee bypass across all session requests. |
| **[#28](https://github.com/parekhrohan21/fastf1_pitwall/issues/28)** | `UnhashableParamError on session_obj in _build_gap_data` | Bugfix & Caching | Replaced session object cache keys with immutable string identifiers. |
| **[#26](https://github.com/parekhrohan21/fastf1_pitwall/issues/26)** | `Resolve F1 Timing API Cloudflare block on Streamlit Cloud` | Networking & Bypass | Added fallback user-agent headers and mirror URL rotation. |
| **[#25](https://github.com/parekhrohan21/fastf1_pitwall/issues/25)** | `Bypass anti-bot filters on mirror by setting browser headers` | Networking & Bypass | Chrome 124 browser header injection for mirror endpoints. |
| **[#23](https://github.com/parekhrohan21/fastf1_pitwall/issues/23)** | `Override fastf1._api.base_url to point to livetiming mirror` | Networking & Bypass | Automatic failover to FastF1 livetiming mirror URLs. |
| **[#21](https://github.com/parekhrohan21/fastf1_pitwall/issues/21)** | `Bypass Cloudflare bot-block on Streamlit Cloud` | Networking & Bypass | Configured mirror endpoints for live timing data requests. |
| **[#19](https://github.com/parekhrohan21/fastf1_pitwall/issues/19)** | `Implement progressive fallback loading inside load_session` | Reliability & Data | Multi-stage fallback loading (full → no messages → no weather → laps only). |
| **[#17](https://github.com/parekhrohan21/fastf1_pitwall/issues/17)** | `Auto-clear cache when FastF1 session load raises data not loaded yet` | Bugfix & Caching | Auto-clearing corrupt cache entries when FastF1 raises data load exceptions. |
| **[#15](https://github.com/parekhrohan21/fastf1_pitwall/issues/15)** | `Session Data Unavailable: FastF1 could not load lap data` | UX & Reliability | User-friendly error messaging and automatic cache reset controls. |
| **[#13](https://github.com/parekhrohan21/fastf1_pitwall/issues/13)** | `Dynamically populate session dropdown based on event schedule` | UX & Data | Dynamic session list populated from official Grand Prix weekend schedules. |
| **[#11](https://github.com/parekhrohan21/fastf1_pitwall/issues/11)** | `Improve mobile and vertical phone layout compatibility` | UI & Mobile | Mobile viewport meta tags and flexible container styling. |
| **[#10](https://github.com/parekhrohan21/fastf1_pitwall/issues/10)** | `Replace blob URL manifest with proper installable PWA manifest` | PWA & Mobile | Embedded base64 icons and installable W3C Web Manifest. |
| **[#9](https://github.com/parekhrohan21/fastf1_pitwall/issues/9)** | `Fuel-corrected qualifying sim` | Pace Modeling | Interactive fuel-adjusted pace slider and Simulated Qualifying Leaderboard. |
| **[#8](https://github.com/parekhrohan21/fastf1_pitwall/issues/8)** | `Multi-session comparison` | Telemetry & Comparison | Multi-session comparison mode enabling head-to-head driver telemetry. |
| **[#6](https://github.com/parekhrohan21/fastf1_pitwall/issues/6)** | `Driver Input Track Map` | Track Analytics | Track map overlays for driver pedal inputs (Throttle, Brake, Gear). |
| **[#4](https://github.com/parekhrohan21/fastf1_pitwall/issues/4)** | `Sector Mini-map Colouring` | Track Analytics | Interactive track map with speed heat-map coloring. |
| **[#1](https://github.com/parekhrohan21/fastf1_pitwall/issues/1)** | `Adding historical team colours` | Branding & Theming | Accurate historical team hex colours spanning 2018 to the present. |

For detailed architectural specifications, code deep-dives, and technical changelogs for every pull request, consult the developer manual:
👉 **[DOCS.md — Section 18: Solved Issues & Changelog](DOCS.md#18-solved-issues--changelog)**

---

## ⚖️ Data & Licensing

Telemetry, circuit geometry, and historical timing data are sourced via [OpenF1](https://openf1.org), [MultiViewer](https://multiviewer.app), the Ergast-compatible [Jolpica F1 API](https://github.com/jolpica/jolpica-f1), and [FastF1](https://docs.fastf1.dev). Pit Wall is an independent community project and is not affiliated with Formula 1 or the FIA.

**For educational and non-commercial use only.**
